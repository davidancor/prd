"""G-1 rules (N2.R01..N2.R53) for the N² stage check."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

_CHANGE_SCRIPTS = str(Path(__file__).resolve().parents[2] / 'change' / 'scripts')
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402

MATRIX_SCHEMA = Path(__file__).resolve().parents[1] / 'references/n2-matrix.schema.json'
MATRIX_SOURCE = 'skills/n2/references/n2-matrix.schema.json'
MATRIX_COMMIT = 'cfa37cd7'
TOP_FUNCTION = re.compile(r'^F\.\d+$')
TOP_PREFIX = re.compile(r'^F\.\d+')
NotRun = RE.NotRun


def short(value, size=300):
    text_val = str(value)
    return text_val if len(text_val) <= size else text_val[:size] + '...'


def text(value):
    return isinstance(value, str) and value.strip() != ''


def element_id(item, key, index):
    value = item.get('id') if isinstance(item, dict) else None
    return value if isinstance(value, str) and value else f'/{key}/{index}'


def top_function(function_id):
    found = TOP_PREFIX.match(function_id) if isinstance(function_id, str) else None
    return found.group(0) if found else None


def sentence_count(value):
    return len([x for x in re.split(r'(?<=[.!?])\s+', value.strip()) if x])


class Ctx:
    def __init__(self, chart, data, jsonschema=None):
        self.chart, self.data = chart, data
        self.jsonschema = jsonschema or SC.load_jsonschema()
        self.root = json.loads(MATRIX_SCHEMA.read_text())
        self.row_schema = self.root['properties']['rows']['items']
        self._validators = {}
        self._pairs = None

    def valid(self, sub_schema, value):
        """Validate a value against a property of the pinned schema. Unknown keys inside it are ignored, as in Zod."""
        key = json.dumps(sub_schema, sort_keys=True)
        if key not in self._validators:
            self._validators[key] = self.jsonschema.Draft7Validator(SC.zod_view(sub_schema))
        return self._validators[key].is_valid(value)

    def matrix_rows(self):
        """(array name, elements) of the records the module-7 rules judge."""
        key = 'rows' if isinstance(self.chart.get('rows'), list) else 'interfaces'
        value = self.chart.get(key)
        return key, value if isinstance(value, list) else []

    def interfaces(self):
        """(id, sender, receiver, label, element) of each interface a later phase rule judges, by the names of its array."""
        key, names = ('interfaces', ('from', 'to', 'name')) if isinstance(self.chart.get('interfaces'), list) \
            else ('rows', ('producer', 'consumer', 'payload_name'))
        value = self.chart.get(key)
        out = []
        for i, item in enumerate(value if isinstance(value, list) else []):
            obj = item if isinstance(item, dict) else {}
            out.append((element_id(obj, key, i), obj.get(names[0]), obj.get(names[1]), obj.get(names[2]), obj))
        return out

    def functions(self):
        value = self.data['ffbd'].get('functions')
        if not isinstance(value, list):
            raise NotRun('the ffbd file has no functions list')
        return value

    def flow_entries(self):
        value = self.data['flows'].get('entries')
        if not isinstance(value, list):
            raise NotRun('the data-flows file has no entries list')
        return {e['id']: e for e in value if isinstance(e, dict) and isinstance(e.get('id'), str)}

    def derived_pairs(self):
        """Ordered top-level function pairs that an FFBD edge joins, same-function pairs dropped."""
        if self._pairs is None:
            ffbd = self.data['ffbd']
            raw = ffbd['connections'] if isinstance(ffbd.get('connections'), list) else ffbd.get('arrows')
            pairs = set()
            for edge in raw if isinstance(raw, list) else []:
                if not isinstance(edge, dict) or not isinstance(edge.get('from'), str) or not isinstance(edge.get('to'), str):
                    continue
                if edge['from'] == edge['to']:
                    continue
                a, b = top_function(edge['from']), top_function(edge['to'])
                if a and b and a != b:
                    pairs.add((a, b))
            self._pairs = pairs
        return self._pairs


def row_field(field):
    """R01 to R08. The field of every row is present, as the pinned schema requires, and fits its property schema."""
    def run(ctx):
        sub, required = ctx.row_schema['properties'][field], field in ctx.row_schema['required']
        key, rows = ctx.matrix_rows()
        return SC.uniq(
            element_id(row, key, i) for i, row in enumerate(rows)
            if not isinstance(row, dict) or (field not in row and required) or (field in row and not ctx.valid(sub, row[field]))
        )
    return run


def root_field(field, drop=()):
    """R11 to R19. A root field fits its property schema. Keys named in drop are left out of that schema."""
    def run(ctx):
        sub = {k: v for k, v in ctx.root['properties'][field].items() if k not in drop}
        if field not in ctx.chart:
            return [f'/{field}'] if field in ctx.root['required'] else []
        return [] if ctx.valid(sub, ctx.chart[field]) else [f'/{field}']
    return run


def deviating_criticality():
    """R09 and R10 share one predicate in the source. It holds for a row with a data_flow_ref that resolves."""
    def run(ctx):
        entries = ctx.flow_entries()
        key, rows = ctx.matrix_rows()
        bad = []
        for i, row in enumerate(rows):
            ref = row.get('data_flow_ref') if isinstance(row, dict) else None
            if not ref or not isinstance(ref, str) or ref not in entries:
                continue
            if entries[ref].get('criticality') != row.get('criticality') and not text(row.get('criticality_override_rationale')):
                bad.append(element_id(row, key, i))
        return SC.uniq(bad)
    return run


def endpoints_in_ffbd(ctx):
    """R21. The producer and the consumer of each row are function IDs of the FFBD."""
    ids = {f['id'] for f in ctx.functions() if isinstance(f, dict) and isinstance(f.get('id'), str)}
    key, rows = ctx.matrix_rows()
    return SC.uniq(element_id(row, key, i) for i, row in enumerate(rows)
                   if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k] in ids for k in ('producer', 'consumer')))


def flow_ref_resolves(ctx):
    """R22. A data_flow_ref that is set resolves to an entry of the data flows."""
    entries = ctx.flow_entries()
    key, rows = ctx.matrix_rows()
    return SC.uniq(element_id(row, key, i) for i, row in enumerate(rows)
                   if isinstance(row, dict) and row.get('data_flow_ref') and not (isinstance(row['data_flow_ref'], str) and row['data_flow_ref'] in entries))


def adjacency_from_ffbd(ctx):
    """R24. Each row joins two different top-level functions that an FFBD edge joins."""
    pairs = ctx.derived_pairs()
    key, rows = ctx.matrix_rows()
    return SC.uniq(element_id(row, key, i) for i, row in enumerate(rows)
                   if not isinstance(row, dict) or (top_function(row.get('producer')), top_function(row.get('consumer'))) not in pairs)


def not_shipped_empty(ctx):
    """R25. The engine refuses an FFBD with no top-level function and one with no cross-function edge, and ships no empty matrix."""
    functions = ctx.data['ffbd'].get('functions')
    out = []
    if not any(isinstance(f, dict) and isinstance(f.get('id'), str) and TOP_FUNCTION.match(f['id']) and text(f.get('name'))
               for f in (functions if isinstance(functions, list) else [])):
        out.append('/ffbd/functions: no top-level F.N function')
    if not ctx.derived_pairs():
        out.append('/ffbd/arrows: no edge joins two top-level functions')
    key, rows = ctx.matrix_rows()
    if not rows:
        out.append(f'/{key}: the matrix is empty')
    return out


def pair_once(ctx):
    """R36. Each (from, to) pair has one interface. Every member of a repeated pair fails."""
    rows = [r for r in ctx.interfaces() if isinstance(r[1], str) and isinstance(r[2], str)]
    seen = {}
    for r in rows:
        seen.setdefault((r[1], r[2]), []).append(r[0])
    return SC.uniq(i for r in rows for i in seen[(r[1], r[2])] if len(seen[(r[1], r[2])]) > 1)


def listed_ids(chart):
    """The IDs of the listed subsystems: the subsystems of the template, or the functions axis of the standard."""
    ids = {s['id'] for s in chart['subsystems'] if isinstance(s, dict) and isinstance(s.get('id'), str)} if isinstance(chart.get('subsystems'), list) else set()
    return ids | ({x for x in chart['functions_axis'] if isinstance(x, str)} if isinstance(chart.get('functions_axis'), list) else set())


def outside_list(ctx):
    """IDs of the interfaces with an end that is not a listed subsystem."""
    listed = listed_ids(ctx.chart)
    return [r[0] for r in ctx.interfaces() if not (isinstance(r[1], str) and r[1] in listed and isinstance(r[2], str) and r[2] in listed)]


def listed_endpoints(ctx):
    """R37. Interface IDs are unique, from and to are listed subsystems, and no interface joins a subsystem to itself."""
    rows = ctx.interfaces()
    named = [r[4]['id'] for r in rows if isinstance(r[4].get('id'), str)]
    repeated = [r[0] for r in rows if isinstance(r[4].get('id'), str) and named.count(r[4]['id']) > 1]
    loops = [r[0] for r in rows if isinstance(r[1], str) and r[1] == r[2]]
    return SC.uniq(repeated + outside_list(ctx) + loops)


def interface_type(ctx):
    """R39. The chart declares one interface type, operational or design."""
    project = ctx.chart.get('project')
    return [] if isinstance(project, dict) and project.get('interface_type') in ('operational', 'design') else ['/project/interface_type']


def has_system_flow(ctx):
    """R40. At least one system flow is identified."""
    flows = ctx.chart.get('system_flows')
    return [] if isinstance(flows, list) and flows else ['/system_flows']


def hop_problem(path, pairs, least):
    if not isinstance(path, list) or len(path) < least or not all(isinstance(n, str) for n in path):
        return True
    return any((a, b) not in pairs for a, b in zip(path, path[1:]))


def flow_hops(key, closed_mode):
    """R41 and R42. Each hop of a path has an interface. A loop starts and ends at one subsystem and has 3 nodes."""
    closed = closed_mode == 'closed'

    def run(ctx):
        pairs = {(r[1], r[2]) for r in ctx.interfaces() if isinstance(r[1], str) and isinstance(r[2], str)}
        flows = ctx.chart.get(key)
        bad = []
        for i, flow in enumerate(flows if isinstance(flows, list) else []):
            path = flow.get('path') if isinstance(flow, dict) else None
            name = (flow.get('id') if isinstance(flow, dict) and text(flow.get('id'))
                    else flow.get('name') if isinstance(flow, dict) and text(flow.get('name')) else f'/{key}/{i}')
            if hop_problem(path, pairs, 3 if closed else 2) or (closed and path[0] != path[-1]):
                bad.append(name)
        return SC.uniq(bad)
    return run


def endpoint_reconciliation(ctx):
    """R44. The endpoint counts of the interfaces stay within 25 percent of the QFD target."""
    project = ctx.chart.get('project')
    target = project.get('qfd_target_endpoints') if isinstance(project, dict) else None
    out = []
    ok_target = isinstance(target, (int, float)) and not isinstance(target, bool) and target > 0
    if not ok_target:
        out.append('/project/qfd_target_endpoints')
    counts = [r[4].get('endpoints_count') for r in ctx.interfaces()]
    missing = [c for c in counts if not (isinstance(c, (int, float)) and not isinstance(c, bool) and c >= 0)]
    if not counts:
        out.append('/interfaces: no interface to count')
    elif missing:
        out.append(f'/interfaces/*/endpoints_count: {len(missing)} of {len(counts)} interfaces lack a count')
    elif ok_target and abs((sum(counts) - target) / target * 100) > 25:
        out.append(f'/project/qfd_target_endpoints: {sum(counts)} declared against {target}, drift {(sum(counts) - target) / target * 100:+.0f} percent')
    return out


def label_length(ctx):
    """R45. A matrix cell label stays under about 25 characters."""
    return SC.uniq(r[0] for r in ctx.interfaces() if isinstance(r[3], str) and len(r[3]) > 25)


def boundary_table(ctx):
    """R46. Boundary interfaces sit in a separate table. No matrix interface ends outside the listed subsystems."""
    return SC.uniq(([] if isinstance(ctx.chart.get('external_interfaces'), list) else ['/external_interfaces']) + outside_list(ctx))


def external_fields(ctx):
    """R47. Each external interface lists its id, from, to and data."""
    value = ctx.chart.get('external_interfaces')
    return SC.uniq(element_id(x, 'external_interfaces', i) for i, x in enumerate(value if isinstance(value, list) else [])
                   if not isinstance(x, dict) or not all(text(x.get(k)) for k in ('id', 'from', 'to', 'data')))


def subsystem_count(ctx):
    """R49. A chart has 4 to 9 subsystems."""
    chart = ctx.chart
    value = chart['subsystems'] if isinstance(chart.get('subsystems'), list) else chart.get('functions_axis')
    if not isinstance(value, list):
        return ['/subsystems']
    return [] if 4 <= len(value) <= 9 else [f'/subsystems: {len(value)} subsystems']


def responsibility(ctx):
    """R51. Each subsystem has a statement of one or two sentences."""
    value = ctx.chart.get('subsystems')
    return SC.uniq(
        element_id(s, 'subsystems', i) for i, s in enumerate(value if isinstance(value, list) else [])
        if not text(s.get('description') if isinstance(s, dict) else None) or sentence_count(s['description']) > 2
    )


def operand_named(ctx):
    """R53. Each interface names what crosses it."""
    return SC.uniq(r[0] for r in ctx.interfaces() if not text(r[3]))


def build_rules():
    rows = [(f'N2.R0{n}', 'record', row_field(f)) for n, f in
            ((1, 'id'), (2, 'producer'), (3, 'consumer'), (4, 'payload_name'), (5, 'data_flow_ref'),
             (6, 'protocol'), (7, 'sync_style'), (8, 'criticality'))]
    rows += [('N2.R09', 'record', deviating_criticality()), ('N2.R10', 'record', deviating_criticality())]
    roots = ((11, 'mermaid_path', ()), (12, '_schema', ()), (13, '_output_path', ()), (14, '_upstream_refs', ()),
             (15, 'produced_at', ()), (16, 'produced_by', ()), (17, 'system_name', ()), (18, 'functions_axis', ()),
             (19, 'rows', ('items',)))
    rows += [(f'N2.R{n}', 'stage', root_field(f, drop)) for n, f, drop in roots]
    rows += [('N2.R21', 'record', endpoints_in_ffbd), ('N2.R22', 'record', flow_ref_resolves),
             ('N2.R24', 'stage', adjacency_from_ffbd), ('N2.R25', 'stage', not_shipped_empty),
             ('N2.R36', 'record', pair_once), ('N2.R37', 'record', listed_endpoints),
             ('N2.R39', 'stage', interface_type), ('N2.R40', 'stage', has_system_flow),
             ('N2.R41', 'record', flow_hops('system_flows', 'open')),
             ('N2.R42', 'record', flow_hops('control_loops', 'closed')),
             ('N2.R44', 'stage', endpoint_reconciliation), ('N2.R45', 'record', label_length),
             ('N2.R46', 'stage', boundary_table), ('N2.R47', 'record', external_fields),
             ('N2.R49', 'stage', subsystem_count), ('N2.R51', 'record', responsibility),
             ('N2.R53', 'record', operand_named)]
    return rows


def _guarded(run):
    def check(ctx):
        try:
            return run(ctx)
        except NotRun:
            raise
        except Exception as error:
            return [short(f'check raised {type(error).__name__}: {error}')]
    return check


def run_g1_specs(report, ctx, raw_rules):
    specs = [RE.RuleSpec(rule_id=rid, scope=scope, guide_row=rid, check=_guarded(fn)) for rid, scope, fn in raw_rules]
    RE.run_rules(report, specs, ctx)
