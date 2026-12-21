#!/usr/bin/env python3
"""prd:class-model. Build the class model of a design from a spec and five upstream copies, then check and draw it.

  class_model.py build --spec <spec.json> --upstream <stage>=<copy>... [--built-inventory <file>] --out-dir <dir>
  class_model.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                       [--built-inventory <file>] [--markdown <file>] [--drawing <file>]
  class_model.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  class_model.py draw  --copy <copy> --out class-model-<YYYYMMDDTHHMMSSZ>.openflow.json

The upstream stages are data-flows, decomposition, ffbd, use-cases and use-case-behavior.
build writes class-model-v1-<stamp>.json, then class-model-<stamp>.md from that JSON. When a step fails it
writes nothing and names the failing rule. The rules are listed in ../references/checks.md.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with a Python that has jsonschema.
"""
import argparse
import collections
import datetime
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402

STAGE = 'class-model'
MODEL_SCHEMA = 'prd.class-model.v1'
SPEC_SCHEMA = 'prd.class-model-spec.v1'
ARTIFACT = 'class-model-v1*.json'
SCHEMA = HERE.parent / 'references' / 'class-model.schema.json'
SCHEMA_PATH = 'skills/class-model/references/class-model.schema.json'
UPSTREAM = {'data-flows': 'data-flows-v1-*.json', 'decomposition': 'decomposition-functions-v1-*.json',
            'ffbd': 'ffbd-v1-*.json', 'use-cases': None, 'use-case-behavior': 'use-case-behaviors-*.json'}
ID_PATTERN = r'^(CL\.\d+|AS\.\d+|EN\.[a-z][a-z0-9_]*|VO\.\d+|WD\.\d+|NR\.\d+|EFF\.class-model\..+)$'

# A kind that selects more content shapes than this is a type switch. 9 is the upper bound prd already sets for the parts
# one parent holds, the subsystems of one N2 chart (N2.R49). It is an Estimate: no ruling sets it for classes.
KIND_SHAPE_LIMIT = 9

SQL_TYPES = {'text', 'varchar', 'char', 'character', 'integer', 'int', 'int2', 'int4', 'int8', 'bigint', 'smallint',
             'serial', 'bigserial', 'smallserial', 'numeric', 'decimal', 'real', 'double', 'float', 'float4', 'float8',
             'boolean', 'bool', 'date', 'time', 'timetz', 'timestamp', 'timestamptz', 'interval', 'jsonb', 'json',
             'uuid', 'bytea', 'inet', 'cidr', 'money', 'citext', 'tsvector'}
PII_RANK = {'none': 0, 'indirect': 1, 'direct': 2, 'sensitive': 3}
MULTIPLICITY = re.compile(r'^(\*|\d+|\d+\.\.(\d+|\*))$')
REF = re.compile(r'^ref<([A-Za-z0-9_]+)>$')

# Each rule and its class. record: the evidence belongs to one class, association, enum, value object or word.
RULES = collections.OrderedDict([
    ('CM.R1', 'record'), ('CM.R2', 'record'), ('CM.R3', 'record'), ('CM.R4', 'record'), ('CM.R5', 'record'),
    ('CM.R6', 'record'), ('CM.R7', 'stage'), ('CM.R8', 'stage'), ('CM.R9', 'record'), ('CM.R10', 'record'),
    ('CM.R11', 'record'), ('CM.R12', 'record'), ('CM.R13', 'record'), ('CM.R14', 'record'), ('CM.R15', 'record'),
    ('CM.R16', 'stage'), ('CM.R17', 'record'), ('CM.R18', 'record'), ('CM.R19', 'record'), ('CM.R20', 'record'),
    ('CM.R21', 'stage'), ('CM.R22', 'record'), ('CM.R23', 'stage'), ('CM.R24', 'record'), ('CM.R25', 'stage'),
    ('CM.R26', 'record'), ('CM.R27', 'record'), ('CM.R28', 'record'), ('CM.R29', 'record'), ('CM.R30', 'record'),
    ('CM.R31', 'record'), ('CM.R32', 'stage'), ('CM.R33', 'stage')])


class BuildError(Exception):
    """A build step cannot resolve what the spec names. Nothing is written. rule names the rule the step serves."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


class NotRun:
    """A rule that could not be judged, with the reason. The report marks it not_run."""

    def __init__(self, reason):
        self.reason = reason


class _NotRun(Exception):
    pass


def uc_key(value):
    """The number of a use case reference: UC06, uc6, '6' and 6 are all 6. None when it holds no number."""
    m = re.search(r'(\d+)', str(value))
    return int(m.group(1)) if m else None


def id_key(value):
    """Sort key of an ID such as DE.12 or C1.10: its numbers in order."""
    return [int(n) for n in re.findall(r'\d+', str(value))] or [0]


def de_sort(ids):
    return sorted(set(ids), key=id_key)


def snake(name):
    return re.sub(r'(?<!^)(?=[A-Z])', '_', str(name)).lower()


def words_snake(name):
    return re.sub(r'\W+', '_', str(name).strip().lower()).strip('_')


# Upstream copies and the built inventory.

def use_case_ids(docs):
    """{number: use case ID} from a use-cases copy: canvas nodes uc<N> on the listed pages, use_case records of
    stage-files.json, and the use_cases list of any data file. Also the problems met on the way."""
    found, problems = [], []
    files = docs.get('stage-files.json') if isinstance(docs.get('stage-files.json'), dict) else {}
    for a in files.get('artifacts', []) or []:
        path = str(a.get('path', ''))
        if not path.endswith('.openflow.json'):
            continue
        try:
            with open(path) as f:
                canvas = json.load(f)
        except (OSError, ValueError) as e:
            problems.append(f'canvas {os.path.basename(path)} cannot be read: {e.__class__.__name__}')
            continue
        for page in canvas.get('pages', []):
            if a.get('pages') is None or page.get('id') in a['pages']:
                found += [n['id'] for n in page.get('nodes', []) if re.fullmatch(r'uc\d+', str(n.get('id')))]
    for r in files.get('records', []) or []:
        if r.get('kind') == 'use_case' and r.get('id'):
            found = [i for i in found if i != r['id']] if r.get('action') == 'retire' else found + [r['id']]
    for name, doc in docs.items():
        if name != 'stage-files.json' and isinstance(doc, dict) and isinstance(doc.get('use_cases'), list):
            found += [u['id'] for u in doc['use_cases'] if isinstance(u, dict) and u.get('id')]
    out = {}
    for i in found:
        k = uc_key(i)
        if k is not None:
            out.setdefault(k, str(i))
    return out, problems


class Upstream:
    """The five upstream copies, read once. docs is {stage: {file name: document}}, as stage_contract.copy_docs gives."""

    def __init__(self, docs):
        missing = [s for s in UPSTREAM if s not in docs]
        if missing:
            raise SC.BadInput('the class model needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        self.docs = docs
        self.flows = {}
        for e in self.one('data-flows').get('entries', []):
            notes = e.get('notes') or {}
            if isinstance(notes, str):
                try:
                    notes = json.loads(notes) if notes.strip() else {}
                except ValueError:
                    raise SC.BadInput(f"data flow {e.get('id')} has notes that are not JSON")
            self.flows[e['id']] = {**e, '_notes': notes if isinstance(notes, dict) else {}}
        self.writers, self.readers = collections.defaultdict(list), collections.defaultdict(list)
        self.ref_targets = collections.OrderedDict()
        for fid, e in self.flows.items():
            for r in e['_notes'].get('writes') or []:
                self.writers[r].append(fid)
            for r in e['_notes'].get('reads') or []:
                self.readers[r].append(fid)
            for x in self.fields(fid):
                m = REF.match(str(x.get('type', '')))
                if m:
                    self.ref_targets.setdefault(m.group(1), []).append(f"{fid}#{x.get('name')}")
        self.functions = {f['id']: f for f in self.one('decomposition').get('functions', [])}
        self.ffbd = {f['id']: f for f in self.one('ffbd').get('functions', [])}
        self.fn_by_flow = collections.defaultdict(list)
        for f in self.functions.values():
            for d in f.get('flows', []) or []:
                self.fn_by_flow[d].append(f['id'])
        # The activity-diagram file keeps its behaviors at /ucbds, as stages.json merge_targets says. A file with no /ucbds list keeps them at /records.
        behaviors = self.one('use-case-behavior')
        rows = behaviors['ucbds'] if isinstance(behaviors.get('ucbds'), list) else behaviors.get('records', [])
        self.behaviors = collections.OrderedDict((b.get('id') or b['uc_id'], b) for b in rows)
        self.behaviors_by_uc = collections.defaultdict(list)
        for b in self.behaviors.values():
            self.behaviors_by_uc[uc_key(b.get('uc_id'))].append(b)
        self.use_cases, self.use_case_problems = use_case_ids(docs['use-cases'])

    @classmethod
    def from_copies(cls, paths):
        return cls({stage: SC.copy_docs(path) for stage, path in paths.items()})

    def one(self, stage):
        doc = SC.one_doc(self.docs[stage], UPSTREAM[stage])
        if not isinstance(doc, dict):
            raise SC.BadInput(f'the {stage} file {UPSTREAM[stage]} is not a JSON object')
        return doc

    def pin(self, stage):
        return SC.sha256_canonical(self.docs[stage])

    def records(self):
        return list(dict.fromkeys(list(self.writers) + list(self.readers) + list(self.ref_targets)))

    def fields(self, fid):
        shape = self.flows.get(fid, {}).get('payload_shape') or {}
        return [x for x in shape.get('fields', []) or [] if isinstance(x, dict)]

    def function_flows(self, g):
        """The flows of a decomposition or FFBD function, or None when neither holds it."""
        if g in self.functions:
            return list(self.functions[g].get('flows', []) or [])
        if g in self.ffbd:
            f = self.ffbd[g]
            return [p.get('ref') for p in (f.get('inputs') or []) + (f.get('outputs') or []) if p.get('kind') == 'data_flow']
        return None

    def uc_id(self, number):
        """The upstream ID of a use case number. A number with no upstream use case stays a number, never a made-up ID."""
        return self.use_cases.get(number, str(number))


class Inventory:
    """The built-inventory project input: {tables: {name: {columns: [{name, rest}], constraints: [{text}]}}}."""

    def __init__(self, doc):
        tables = doc.get('tables') if isinstance(doc, dict) else None
        if not isinstance(tables, dict):
            raise SC.BadInput('the built inventory holds no tables map')
        self.doc, self.head = doc, doc.get('head')
        self.tables = set(tables)
        self.columns = {(t, c.get('name')) for t, v in tables.items() for c in v.get('columns', []) or []}
        self.fixed = {}
        for t, v in tables.items():
            texts = [(c.get('name'), c.get('rest') or '') for c in v.get('columns', []) or []]
            texts += [(None, k.get('text') or '') for k in v.get('constraints', []) or []]
            for col, text in texts:
                for m in re.finditer(r"check\s*\(\s*(\w+)\s+in\s*\(([^)]*)\)", text, re.I):
                    if col is None or m.group(1) == col:
                        self.fixed[(t, m.group(1))] = [x.strip().strip("'\"") for x in m.group(2).split(',') if x.strip()]

    def has_column(self, ref):
        t, _, c = str(ref).partition('.')
        return (t, c) in self.columns


# The build: spec plus upstream into one model.

def derive(spec, up, inv, stamp):
    """The class model of the spec. Raises BuildError when the spec names something upstream does not hold."""
    if spec.get('_schema') != SPEC_SCHEMA:
        raise BuildError('CM.S1', f'the spec _schema is not {SPEC_SCHEMA}')
    classes = spec['classes']
    C = collections.OrderedDict((c['id'], c) for c in classes)

    def built_cite(owner, ref, table_only=False):
        if inv is None:
            raise BuildError('CM.R28', f'{owner} cites built code {ref}, and no built inventory was given')
        if not (ref in inv.tables if table_only else inv.has_column(ref)):
            raise BuildError('CM.R28', f'{owner} cites built {"table" if table_only else "column"} {ref}, which the inventory lacks')
        return ref

    taken = collections.defaultdict(list)
    for c in classes:
        for r in c.get('records', []):
            takes = c.get('takes', {}).get(r)
            gone = c.get('takes_except', {}).get(r, [])
            for f in list(gone) + list(takes or []):
                if f not in up.writers.get(r, []):
                    raise BuildError('CM.R6', f"{c['id']} takes {f} for record {r}, but {f} does not write {r}")
            for f in takes if takes is not None else [f for f in up.writers.get(r, []) if f not in gone]:
                if f not in taken[c['id']]:
                    taken[c['id']].append(f)
    reads_takes = spec.get('reads_takes', {})

    def reader_flows(c):
        out = []
        for r in c.get('records', []):
            if r not in reads_takes:
                out += up.readers.get(r, [])
                continue
            mine = reads_takes[r].get(c['id'])
            picked = up.readers.get(r, []) if mine == 'all' else list(mine or [])
            for f in picked:
                if f not in up.readers.get(r, []):
                    raise BuildError('CM.R6', f"{c['id']} takes reader flow {f} for record {r}, but {f} does not read {r}")
            out += picked
        return de_sort(out)

    ref_classes = dict(spec.get('ref_classes', {}))
    for name, cid in ref_classes.items():
        if cid not in C:
            raise BuildError('CM.R11', f'ref_classes sends ref<{name}> to {cid}, which is no class')

    def whole_holders(r):
        return [i for i, c in C.items() if r in c.get('records', []) and r not in c.get('takes', {})]

    def ref_class(r, where):
        if r in ref_classes:
            return ref_classes[r]
        holders = whole_holders(r)
        if len(holders) > 1 or (not holders and any(r in c.get('records', []) for c in classes)):
            raise BuildError('CM.R11', f'ref<{r}> of {where} has no single class: '
                             f'{", ".join(holders) or "only part takes"} hold record {r}, and ref_classes names none')
        return holders[0] if holders else None

    ops_spec = {g: e for g, e in spec.get('operations', {}).items() if not g.startswith('_')}
    for g, e in ops_spec.items():
        if g not in up.functions:
            raise BuildError('CM.R14', f'spec operations names {g}, which the decomposition lacks')
        if e.get('owner') not in C:
            raise BuildError('CM.R15', f"function {g} names owner {e.get('owner')}, which is no class")
        if not set(up.functions[g].get('flows', [])) & set(taken[e['owner']]):
            raise BuildError('CM.R15', f"function {g} names owner {e['owner']}, which takes none of its flows")

    hand = list(spec.get('associations', []))
    out_assocs, seen_assocs = [], set()

    def add_assoc(a):
        key = (a['from'], a['to'], tuple(a.get('roles') or []))
        if key in seen_assocs:
            return
        seen_assocs.add(key)
        out_assocs.append({'id': f'AS.{len(out_assocs) + 1:02d}', **a})

    for a in hand:
        for ref in a.get('built_columns', []):
            built_cite(f"association {a['from']} to {a['to']}", ref)
        add_assoc({'from': a['from'], 'to': a['to'], 'from_mult': a['from_mult'], 'to_mult': a['to_mult'], 'kind': a['kind'],
                   'roles': list(a.get('roles', [])), 'flows': list(a.get('flows', [])),
                   'built_columns': list(a.get('built_columns', [])), 'use_cases': list(a.get('use_cases', [])),
                   'source': a.get('source'), 'distinct_reason': a.get('distinct_reason')})

    def role_of(field):
        if field in spec.get('role_names', {}):
            return spec['role_names'][field]
        for end, plural in (('_ids', True), ('_refs', True), ('_id', False), ('_ref', False)):
            if field.endswith(end):
                return field[:-len(end)] + ('s' if plural else '')
        return field

    out_classes, kinds_of, auto = [], {}, collections.OrderedDict()

    def collect_refs(c, wflows):
        cid = c['id']
        sharing = lambda f: [i for i in C if f in taken[i]]  # noqa: E731
        for f in wflows:
            if len(sharing(f)) > 1 and not any(cid in whole_holders(r) for r in c.get('records', [])):
                continue
            if cid in spec.get('ref_skip_classes', []):
                continue
            for x in up.fields(f):
                m = REF.match(str(x.get('type', '')))
                if not m:
                    continue
                to = ref_class(m.group(1), f"{f}#{x.get('name')}")
                if to is None or (to == cid and cid not in spec.get('self_ref_roles', {})):
                    continue
                if any({h['from'], h['to']} == {cid, to} for h in hand):
                    continue
                auto.setdefault((cid, to), []).append((x.get('name'), f, bool(x.get('optional'))))

    def add_inferred_assocs():
        for (frm, to), refs in auto.items():
            per_flow = collections.Counter(r[1] for r in refs)
            many = any(k > 1 for k in per_flow.values()) or any(r[0].endswith(('_ids', '_refs')) for r in refs)
            roles = sorted({role_of(r[0]) for r in refs}, key=lambda r: (len(r), r))
            if frm == to:
                roles, many = [spec['self_ref_roles'][frm]], False
            optional = any(o.get('from') == frm and o.get('to') == to for o in spec.get('optional_refs', []))
            partial = bool(C[frm].get('content_from_payloads')) and bool(set(taken[frm]) - set(per_flow))
            flows = sorted({f'{r[1]}#{r[0]}' for r in refs}, key=id_key)
            ucs = sorted({uc_key(u) for r in refs for u in up.flows[r[1]]['_notes'].get('use_cases', []) or []} - {None})
            add_assoc({'from': frm, 'to': to, 'from_mult': '*',
                       'to_mult': '*' if many else ('0..1' if optional or all(r[2] for r in refs) or partial else '1'),
                       'kind': 'association', 'roles': roles, 'flows': flows, 'built_columns': [],
                       'use_cases': [up.uc_id(u) for u in ucs], 'source': None, 'distinct_reason': None})

    for c in classes:
        cid = c['id']
        num = '.'.join(re.findall(r'\d+', cid)) or cid
        wflows, rflows = de_sort(taken[cid]), reader_flows(c)
        flow_ucs = sorted({uc_key(u) for f in wflows + rflows for u in up.flows[f]['_notes'].get('use_cases', []) or []}
                          - {None})
        fields_by_flow = {f: {x.get('name') for x in up.fields(f)} for f in wflows}
        attrs = []
        for k, a in enumerate(c.get('attrs', []), 1):
            names = [a['n']] + list(a.get('alias', []))
            de_ids = [f for f in wflows if any(n in fields_by_flow[f] for n in names)]
            built = built_cite(f"{cid}.{a['n']}", a['built']) if a.get('built') else None
            flow_pii = sorted({up.flows[f]['pii_class'] for f in de_ids if up.flows[f].get('pii_class')},
                              key=lambda p: (PII_RANK.get(p, 9), p))
            pii = a['pii'] if 'pii' in a else (flow_pii[-1] if flow_pii else None)
            attrs.append({'id': a.get('id') or f'AT.{num}.{k:02d}', 'name': a['n'], 'domain_type': a['t'],
                          'multiplicity': a.get('mult') or ('1' if a.get('req') else '0..1'),
                          'required': bool(a.get('req')), 'derived': bool(a.get('derived')), 'de_ids': de_ids,
                          'pii_class': pii, 'built_column': built, 'rule': a.get('rule'), 'source': a.get('source'),
                          'estimate': [] if pii is not None else ['pii_class']})
        content = []
        if c.get('content_from_payloads'):
            kinds_of[cid] = collections.OrderedDict()
            for f in wflows:
                shape = up.flows[f].get('payload_shape') or {}
                kind = spec.get('content_kind_by_flow', {}).get(f) or snake(shape.get('name', f))
                kinds_of[cid].setdefault(kind, []).append(f)
                content.append({'kind': kind, 'from_flow': f, 'value_object': shape.get('name'),
                                'fields': [{'name': x.get('name'), 'type': x.get('type'), 'optional': bool(x.get('optional'))}
                                           for x in up.fields(f)]})
        collect_refs(c, wflows)
        by_fn = collections.defaultdict(list)
        open_flows = []
        for f in wflows:
            if not up.fn_by_flow.get(f):
                open_flows.append(f)
            for g in up.fn_by_flow.get(f, []):
                by_fn[g].append(f)
        ops = []
        for g in sorted((g for g in by_fn if ops_spec.get(g, {}).get('owner') == cid), key=id_key):
            fn = up.functions[g]
            fn_flows = list(fn.get('flows', []) or [])
            f_ucs = {uc_key(u) for u in fn.get('use_cases', []) or []} - {None}
            d_ucs = {uc_key(u) for d in by_fn[g] for u in up.flows[d]['_notes'].get('use_cases', []) or []} - {None}
            common = sorted(f_ucs & d_ucs) or sorted(f_ucs)
            cands = [b for u in common for b in up.behaviors_by_uc.get(u, [])]
            both = [b for b in cands if b.get('preconditions') and b.get('postconditions')]
            either = [b for b in cands if b.get('preconditions') or b.get('postconditions')]
            b = (both or either or [None])[0]
            pre = b['preconditions'][0].get('clause') if b and b.get('preconditions') else None
            post = b['postconditions'][0].get('clause') if b and b.get('postconditions') else None
            others = [{'class': i, 'writes': de_sort(d for d in fn_flows if d in taken[i])}
                      for i in C if i != cid and set(fn_flows) & set(taken[i])]
            ops.append({'id': f'OP.{num}.{len(ops) + 1:02d}', 'name': ops_spec[g]['name'], 'function': g,
                        'function_name': fn.get('name'), 'writes': de_sort(by_fn[g]), 'other_classes': others,
                        'reads': de_sort(d for d in fn_flows if d in rflows), 'use_cases': [up.uc_id(u) for u in common],
                        'precondition': pre, 'postcondition': post, 'behavior': (b.get('id') or b['uc_id']) if b else None,
                        'estimate': [k for k, v in (('precondition', pre), ('postcondition', post)) if v is None]})
        tables = [built_cite(cid, t, table_only=True) for t in c.get('built', [])]
        status = 'proposed'
        if tables:
            whole = all(a['built_column'] for a in attrs if a['required'])
            status = 'built' if whole and not c.get('design_gap') else 'partly built'
        out_classes.append({'id': cid, 'name': c['name'], 'name_source': c.get('name_source'), 'definition': c.get('definition'),
                            'kind': c.get('kind'), 'identity': c.get('identity'), 'lifecycle': c.get('lifecycle'),
                            'status': status, 'built_tables': tables, 'records': list(c.get('records', [])),
                            'use_cases': [up.uc_id(u) for u in flow_ucs], 'flows': {'writes': wflows, 'reads': rflows},
                            'functions': sorted(by_fn, key=id_key), 'attributes': attrs, 'content_kinds': content,
                            'operations': ops, 'open_writer_flows': open_flows, 'design_gap': c.get('design_gap')})

    add_inferred_assocs()

    enums = []
    for e in spec.get('enums', []):
        if e.get('values') == 'derived':
            src = e.get('derived_from')
            if src not in kinds_of:
                raise BuildError('CM.R13', f"enum {e['id']} is derived from {src}, which holds no content kinds")
            values, flows = sorted(kinds_of[src]), de_sort(f for fl in kinds_of[src].values() for f in fl)
        else:
            values, flows = list(e.get('values') or []), list(e.get('flows', []))
        users = [c['id'] for c in out_classes if any(a['domain_type'] == f"Enum:{e['id']}" for a in c['attributes'])]
        owner = e.get('owner') or (users[0] if len(users) == 1 else None)
        if owner is None and len(users) > 1:
            raise BuildError('CM.R13', f"enum {e['id']} is used by {', '.join(users)}, and the spec names no owner")
        built = built_cite(f"enum {e['id']}", e['built_column']) if e.get('built_column') else None
        enums.append({'id': e['id'], 'owner': owner, 'values': values, 'flows': flows, 'built_column': built,
                      'source': e.get('source')})

    vos = []

    def add_vo(v):
        vos.append({'id': f'VO.{len(vos) + 1:02d}', **v})

    for v in spec.get('value_objects', []):
        built = built_cite(f"value object {v['name']}", v['built_column']) if v.get('built_column') else None
        add_vo({'name': v['name'], 'owner': v.get('owner'), 'fields': list(v.get('fields', [])), 'flows': list(v.get('flows', [])),
                'built_column': built, 'open': v.get('open'), 'rule': v.get('rule')})
    for c in out_classes:
        for a in c['attributes']:
            name = a['domain_type'][3:] if a['domain_type'].startswith('VO:') else None
            if name and not any(v['name'] == name for v in vos):
                add_vo({'name': name, 'owner': c['id'], 'fields': [], 'flows': list(a['de_ids']), 'built_column': a['built_column'],
                        'open': 'Its fields are not designed yet.', 'rule': None})
    for c in out_classes:
        for k in c['content_kinds']:
            if not any(v['name'] == k['kind'] + ' content' for v in vos):
                add_vo({'name': k['kind'] + ' content', 'owner': c['id'], 'fields': [x['name'] for x in k['fields']],
                        'flows': [k['from_flow']], 'built_column': None, 'open': None, 'rule': None})

    words = [{'id': w.get('id') or f'WD.{n:02d}', 'word': w['word'], 'meaning': w.get('meaning'),
              'rejected_meanings': list(w.get('rejected_meanings', [])), 'basis': w.get('basis'),
              'use_cases': list(w.get('use_cases', [])), 'flows': list(w.get('flows', []))}
             for n, w in enumerate(spec.get('vocabulary', []), 1)]
    naming = []
    for n, r in enumerate(spec.get('naming_rules', []), 1):
        r = {'rule': r} if isinstance(r, str) else r
        nid = r.get('id') or f'NR.{n:02d}'
        cites = {k: list(r.get(k, [])) for k in ('flows', 'use_cases', 'built_columns')}
        for ref in cites['built_columns']:
            built_cite(f'naming rule {nid}', ref)
        naming.append({'id': nid, 'rule': r['rule'], **cites, 'source': r.get('source'),
                       'estimate': [] if any(cites.values()) else ['cite']})
    model = {'_schema': MODEL_SCHEMA, 'produced_by': 'skills/class-model/scripts/class_model.py build', 'produced_at': stamp,
             'requested_by': spec.get('requested_by'), 'spec_sha256': SC.sha256_canonical(spec),
             'upstream': {s: up.pin(s) for s in UPSTREAM},
             'built_inventory': {'sha256': SC.sha256_canonical(inv.doc), 'head': inv.head} if inv else None,
             'domain_types': list(spec.get('domain_types', [])), 'ref_classes': ref_classes,
             'classes': out_classes, 'associations': out_assocs, 'enums': enums, 'value_objects': vos, 'vocabulary': words,
             'naming_rules': naming}
    errors = schema_errors(model)
    if errors:
        raise BuildError('CM.S1', f'{errors[0][0]}: {errors[0][1]}')
    return model


# The schema rule.

def load_schema():
    with open(SCHEMA) as f:
        return SC.zod_view(json.load(f))


def schema_errors(model):
    """[(JSON pointer, message)] of the model against the stage schema."""
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    errors = jsonschema.Draft7Validator(load_schema()).iter_errors(model)
    return [('/' + '/'.join(str(p) for p in e.absolute_path), e.message[:300])
            for e in sorted(errors, key=lambda e: [str(p) for p in e.absolute_path])]


LISTS = ('classes', 'associations', 'enums', 'value_objects', 'vocabulary', 'naming_rules')


def schema_owner(model, pointer):
    """The record a schema error sits in: the ID of the class, association, enum, value object or word. None for the root."""
    parts = pointer.strip('/').split('/')
    if len(parts) >= 2 and parts[0] in LISTS and parts[1].isdigit():
        items = model.get(parts[0])
        if isinstance(items, list) and int(parts[1]) < len(items) and isinstance(items[int(parts[1])], dict):
            rec = items[int(parts[1])]
            return str(rec.get('id') or rec.get('name') or rec.get('word') or rec.get('rule') or pointer)
    return None


# The check rules. Each reads the model and the upstream copies, never the spec.

def as_list(value, what):
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError(f'{what} is not a list')
    for v in value:  # A number is a use case reference. The schema rule reports its type, and the rules still read it.
        if not isinstance(v, (dict, str, int)) or isinstance(v, bool):
            raise TypeError(f'{what} holds a {type(v).__name__}')
    return value


class Ctx:
    def __init__(self, model, up, inv, markdown=None, drawing=None, copy_hash=None):
        self.m, self.up, self.inv = model, up, inv
        self.markdown, self.drawing, self.copy_hash = markdown, drawing, copy_hash

    def classes(self):
        return [c for c in as_list(self.m.get('classes'), 'classes') if isinstance(c, dict)]

    def attrs(self, c):
        return as_list(c.get('attributes'), f"{c.get('id')} attributes")

    def ops(self, c):
        return as_list(c.get('operations'), f"{c.get('id')} operations")

    def flows(self, c, side):
        flows = c.get('flows') if isinstance(c.get('flows'), dict) else {}
        return as_list(flows.get(side), f"{c.get('id')} flows/{side}")

    def assocs(self):
        return as_list(self.m.get('associations'), 'associations')

    def enums(self):
        return as_list(self.m.get('enums'), 'enums')

    def vos(self):
        return as_list(self.m.get('value_objects'), 'value_objects')

    def words(self):
        return as_list(self.m.get('vocabulary'), 'vocabulary')

    def naming(self):
        return [r for r in as_list(self.m.get('naming_rules'), 'naming_rules') if isinstance(r, dict)]

    def holders(self, record):
        return [c['id'] for c in self.classes() if record in (c.get('records') or [])]


def vid(v):
    return str(v.get('id') or v.get('name'))


def wid(w):
    return str(w.get('id') or w.get('word'))


def record_cites_upstream(x):
    out = []
    for c in x.classes():
        cid = c['id']
        if not (c.get('records') or c.get('use_cases') or x.flows(c, 'writes') or x.flows(c, 'reads')):
            out.append((cid, f'{cid} cites no record, use case or flow'))
        for a in x.attrs(c):
            if not (a.get('de_ids') or a.get('built_column')):
                out.append((cid, f"{a.get('id')} cites no flow and no built column"))
        for o in x.ops(c):
            if not o.get('function'):
                out.append((cid, f"{o.get('id')} cites no function"))
    for a in x.assocs():
        if not (a.get('flows') or a.get('built_columns') or a.get('use_cases')):
            out.append((a.get('id'), f"{a.get('id')} cites no flow, built column or use case"))
    for e in x.enums():
        if not (e.get('flows') or e.get('built_column')):
            out.append((e.get('id'), f"{e.get('id')} cites no flow and no built column"))
    for v in x.vos():
        if not (v.get('flows') or v.get('built_column')):
            out.append((vid(v), f'{vid(v)} cites no flow and no built column'))
    for w in x.words():
        if not (w.get('use_cases') or w.get('flows')):
            out.append((wid(w), f'{wid(w)} cites no use case and no flow'))
    for r in x.naming():
        cited, marked = bool(r.get('flows') or r.get('use_cases') or r.get('built_columns')), 'cite' in (r.get('estimate') or [])
        if cited and marked:
            out.append((r.get('id'), f"{r.get('id')} is marked Estimate and holds a cite"))
        elif not cited and not marked:
            out.append((r.get('id'), f"{r.get('id')} cites no flow, use case or built column and is not marked Estimate"))
    return out


def flow_cite_problem(x, rid, ref):
    fid, _, field = str(ref).partition('#')
    if fid not in x.up.flows:
        return f'{rid} cites {ref}, which the data flows lack'
    if field and field not in {f.get('name') for f in x.up.fields(fid)}:
        return f'{rid} cites {ref}, a field {fid} lacks'
    return None


def cited_flow_exists(x):
    found = []
    for c in x.classes():
        cid = c['id']
        found += [(cid, cid, f) for f in x.flows(c, 'writes') + x.flows(c, 'reads')]
        for a in x.attrs(c):
            found += [(cid, a.get('id'), f) for f in as_list(a.get('de_ids'), f"{a.get('id')} de_ids")]
        for o in x.ops(c):
            found += [(cid, o.get('id'), f) for f in as_list(o.get('writes'), 'writes') + as_list(o.get('reads'), 'reads')]
        for k in as_list(c.get('content_kinds'), f'{cid} content_kinds'):
            found.append((cid, cid, k.get('from_flow')))
    for a in x.assocs():
        found += [(a.get('id'), a.get('id'), f) for f in as_list(a.get('flows'), 'flows')]
    for e in x.enums():
        found += [(e.get('id'), e.get('id'), f) for f in as_list(e.get('flows'), 'flows')]
    for v in x.vos():
        found += [(vid(v), vid(v), f) for f in as_list(v.get('flows'), 'flows')]
    for w in x.words():
        found += [(wid(w), wid(w), f) for f in as_list(w.get('flows'), 'flows')]
    for r in x.naming():
        found += [(r.get('id'), r.get('id'), f) for f in as_list(r.get('flows'), 'flows')]
    return [(owner, p) for owner, rid, ref in found for p in [flow_cite_problem(x, rid, ref)] if p]


def cited_use_case_exists(x):
    if not x.up.use_cases:
        raise _NotRun('the use-cases copy names no use case' + ''.join('. ' + p for p in x.up.use_case_problems))
    found = []
    for c in x.classes():
        found += [(c['id'], c['id'], u) for u in as_list(c.get('use_cases'), 'use_cases')]
        for o in x.ops(c):
            found += [(c['id'], o.get('id'), u) for u in as_list(o.get('use_cases'), 'use_cases')]
    for a in x.assocs():
        found += [(a.get('id'), a.get('id'), u) for u in as_list(a.get('use_cases'), 'use_cases')]
    for w in x.words():
        found += [(wid(w), wid(w), u) for u in as_list(w.get('use_cases'), 'use_cases')]
    for r in x.naming():
        found += [(r.get('id'), r.get('id'), u) for u in as_list(r.get('use_cases'), 'use_cases')]
    return [(o, f'{rid} cites use case {u}, which the use cases lack') for o, rid, u in found if uc_key(u) not in x.up.use_cases]


def class_cites_use_case(x):
    return [(c['id'], f"{c['id']} cites no use case") for c in x.classes() if not c.get('use_cases')]


def class_holds_data_flow(x):
    return [(c['id'], f"{c['id']} holds no data flow record") for c in x.classes() if not c.get('records')]


def taken_flow_matches_record(x):
    out = []
    for c in x.classes():
        mine = set(c.get('records') or [])
        for f in x.flows(c, 'writes'):
            if f in x.up.flows and not mine & set(x.up.flows[f]['_notes'].get('writes') or []):
                out.append((c['id'], f"{c['id']} takes writer flow {f}, which writes none of its records"))
        for f in x.flows(c, 'reads'):
            if f in x.up.flows and not mine & set(x.up.flows[f]['_notes'].get('reads') or []):
                out.append((c['id'], f"{c['id']} takes reader flow {f}, which reads none of its records"))
    return out


def record_flows_have_a_class(x):
    out = []
    for r in sorted(set(x.up.writers) | set(x.up.readers)):
        holders = [c for c in x.classes() if r in (c.get('records') or [])]
        for side, flows in (('writer', x.up.writers.get(r, [])), ('reader', x.up.readers.get(r, []))):
            key = 'writes' if side == 'writer' else 'reads'
            for f in flows:
                if not any(f in x.flows(c, key) for c in holders):
                    out.append((None, f'{side} flow {f} of record {r} is taken by no class'))
    return out


def record_belongs_to_class(x):
    held = {r for c in x.classes() for r in (c.get('records') or [])}
    mapped = x.m.get('ref_classes') if isinstance(x.m.get('ref_classes'), dict) else {}
    classes = {c['id'] for c in x.classes()}
    return [(None, f'record {r} belongs to no class') for r in sorted(x.up.records())
            if r not in held and not (r in x.up.ref_targets and mapped.get(r) in classes)]


def record_class_has_writer(x):
    return [(c['id'], f"{c['id']} has no writer flow") for c in x.classes()
            if c.get('records') and c.get('kind') != 'reference' and not x.flows(c, 'writes')]


def record_class_has_reader(x):
    return [(c['id'], f"{c['id']} has no reader flow") for c in x.classes() if c.get('records') and not x.flows(c, 'reads')]


def association_ends_are_classes(x):
    classes, out = {c['id'] for c in x.classes()}, []
    for a in x.assocs():
        aid = a.get('id')
        out += [(aid, f'{aid} end {a.get(k)} is no class') for k in ('from', 'to') if a.get(k) not in classes]
        out += [(aid, f'{aid} multiplicity {a.get(k)} does not parse') for k in ('from_mult', 'to_mult')
                if not MULTIPLICITY.match(str(a.get(k)))]
    return out


def no_association_is_an_inverse(x):
    out, earlier = [], []
    for a in x.assocs():
        for b in earlier:
            if (b.get('from'), b.get('to')) == (a.get('to'), a.get('from')) and a.get('from') != a.get('to') \
                    and not (a.get('distinct_reason') or b.get('distinct_reason')):
                out.append((a.get('id'), f"{a.get('id')} links {a.get('from')} and {a.get('to')}, the inverse of {b.get('id')}"))
                break
        earlier.append(a)
    return out


def enum_is_used_and_has_values(x):
    enums, used, out = {e.get('id') for e in x.enums()}, set(), []
    for c in x.classes():
        for a in x.attrs(c):
            t = str(a.get('domain_type'))
            if t.startswith('Enum:'):
                used.add(t[5:])
                if t[5:] not in enums:
                    out.append((c['id'], f"{a.get('id')} names enum {t[5:]}, which the model lacks"))
    for e in x.enums():
        if e.get('id') not in used:
            out.append((e.get('id'), f"{e.get('id')} is used by no attribute"))
        if not e.get('values'):
            out.append((e.get('id'), f"{e.get('id')} has no values"))
    return out


def operation_cites_function(x):
    return [(c['id'], f"{o.get('id')} cites function {o.get('function')}, which the decomposition and the FFBD lack")
            for c in x.classes() for o in x.ops(c) if o.get('function') and x.up.function_flows(o['function']) is None]


def function_has_one_owner_operation(x):
    on = collections.defaultdict(list)
    for c in x.classes():
        for o in x.ops(c):
            on[o.get('function')].append(c['id'])
    out = []
    for c in x.classes():
        takes = set(x.flows(c, 'writes'))
        for o in x.ops(c):
            g, oid = o.get('function'), o.get('id')
            if len(on[g]) > 1:
                out.append((c['id'], f"{oid} is one of {len(on[g])} operations of function {g}, on {', '.join(sorted(set(on[g])))}"))
            writes = as_list(o.get('writes'), f'{oid} writes')
            if not writes:
                out.append((c['id'], f'{oid} writes no flow of its class'))
            held = x.up.function_flows(g)
            for f in writes:
                if f not in takes:
                    out.append((c['id'], f'{oid} writes {f}, which its class does not take'))
                if held is not None and f not in held:
                    out.append((c['id'], f'{oid} writes {f}, which function {g} does not hold'))
    return out


def decomposition_writer_has_operation(x):
    cited = {o.get('function') for c in x.classes() for o in x.ops(c)}
    out = []
    for g, fn in x.up.functions.items():
        writes = any(x.up.flows[d]['_notes'].get('writes') for d in fn.get('flows', []) or [] if d in x.up.flows)
        if writes and g not in cited:
            out.append((None, f'function {g} writes a record and has no operation'))
    return out


def writer_flow_has_function(x):
    return [(c['id'], f"{c['id']} writer flow {f} has no decomposition function")
            for c in x.classes() for f in x.flows(c, 'writes') if not x.up.fn_by_flow.get(f)]


def operation_cites_behavior(x):
    out = []
    for c in x.classes():
        for o in x.ops(c):
            oid, b, est = o.get('id'), o.get('behavior'), o.get('estimate') or []
            if not b:
                out.append((c['id'], f'{oid} cites no behavior'))
            elif b not in x.up.behaviors:
                out.append((c['id'], f'{oid} cites behavior {b}, which the use case behaviors lack'))
            for k in ('precondition', 'postcondition'):
                if not o.get(k):
                    out.append((c['id'], f'{oid} has no {k}'))
                elif k in est:
                    out.append((c['id'], f'{oid} marks {k} Estimate and holds a value'))
    return out


def attribute_type_is_domain_type(x):
    types = x.m.get('domain_types')
    if not isinstance(types, list):
        raise _NotRun('the model lists no domain types')
    return [(c['id'], f"{a.get('id')} domain type {a.get('domain_type')} is not a domain type of the model")
            for c in x.classes() for a in x.attrs(c)
            if not (a.get('domain_type') in types or str(a.get('domain_type')).startswith(('Enum:', 'VO:')))]


def sql_type(t):
    """True when a domain type is an SQL column type: an SQL name in lower or upper case, or with a size or array suffix."""
    if not isinstance(t, str) or not t.strip():
        return False
    s = t.strip()
    base = re.sub(r'\s*\(.*\)\s*$', '', s)
    array = base.endswith('[]')
    base = base[:-2] if array else base
    word = base.split()[0] if base.split() else ''
    if word.lower() not in SQL_TYPES:
        return False
    return array or base != s or word == word.lower() or word == word.upper()


def attribute_type_is_not_sql(x):
    return [(c['id'], f"{a.get('id')} domain type {a.get('domain_type')} is an SQL type")
            for c in x.classes() for a in x.attrs(c) if sql_type(a.get('domain_type'))]


def all_ids(x):
    ids = []
    for c in x.classes():
        ids += [c.get('id')] + [a.get('id') for a in x.attrs(c)] + [o.get('id') for o in x.ops(c)]
    ids += [a.get('id') for a in x.assocs()] + [e.get('id') for e in x.enums()]
    ids += [v.get('id') for v in x.vos()] + [w.get('id') for w in x.words()] + [r.get('id') for r in x.naming()]
    return [i for i in ids if i]


def ids_are_unique(x):
    counts = collections.Counter(all_ids(x))
    return [(None, f'{i} is used {k} times') for i, k in counts.items() if k > 1]


def names_and_definitions_are_distinct(x):
    out, defs, names = [], {}, {}
    for c in x.classes():
        d = c.get('definition')
        if d and d in defs:
            out.append((c['id'], f"{c['id']} has the definition of {defs[d]}"))
        defs.setdefault(d, c['id'])
    for c in x.classes():
        n = str(c.get('name', '')).lower()
        if n in names:
            out.append((c['id'], f"{c['id']} has the name of {names[n]}"))
        names.setdefault(n, c['id'])
    seen = {}
    for w in x.words():
        word = str(w.get('word', '')).lower()
        if word in seen:
            out.append((wid(w), f"{wid(w)} repeats the word {w.get('word')} of {seen[word]}"))
        seen.setdefault(word, wid(w))
        if word in names:
            out.append((wid(w), f"{wid(w)} word {w.get('word')} is also a class name"))
    for c in x.classes():
        for n, k in collections.Counter(o.get('name') for o in x.ops(c)).items():
            if k > 1:
                out.append((c['id'], f"{c['id']} has {k} operations named {n}"))
    return out


def rule_text_is_not_repeated(x):
    rules = collections.Counter(a.get('rule') for c in x.classes() for a in x.attrs(c) if a.get('rule'))
    return [(None, f'rule text on {k} attributes: {r}') for r, k in rules.items() if k > 2]


def personal_data_attribute_has_flow(x):
    out = []
    for c in x.classes():
        for a in x.attrs(c):
            aid, pii, est = a.get('id'), a.get('pii_class'), a.get('estimate') or []
            if not pii and 'pii_class' not in est:
                out.append((c['id'], f'{aid} has no pii class and is not marked Estimate'))
            if pii and 'pii_class' in est:
                out.append((c['id'], f'{aid} marks pii_class Estimate and holds {pii}'))
            carried = [x.up.flows[f].get('pii_class') for f in a.get('de_ids') or [] if f in x.up.flows]
            if pii and pii != 'none' and carried and all(p == 'none' for p in carried):
                out.append((c['id'], f'{aid} is marked {pii}, and every flow that carries it says none'))
    return out


def personal_data_flow_reaches_class(x):
    pii_classes = {c['id'] for c in x.classes() if any(a.get('pii_class') not in (None, 'none') for a in x.attrs(c))}
    taken = collections.defaultdict(set)
    for c in x.classes():
        for f in x.flows(c, 'writes'):
            taken[f].add(c['id'])
    mapped = x.m.get('ref_classes') if isinstance(x.m.get('ref_classes'), dict) else {}
    out = []
    for f, e in x.up.flows.items():
        if e.get('pii_class') in (None, 'none') or not e['_notes'].get('writes'):
            continue
        reach = set(taken[f])
        for field in x.up.fields(f):
            m = REF.match(str(field.get('type', '')))
            if m:
                reach |= set(x.holders(m.group(1))) | ({mapped[m.group(1)]} if m.group(1) in mapped else set())
        for a in x.assocs():
            if any(str(ref).partition('#')[0] == f for ref in a.get('flows') or []):
                reach |= {b for end, b in ((a.get('from'), a.get('to')), (a.get('to'), a.get('from'))) if end in taken[f]}
        if not reach & pii_classes:
            out.append((None, f"{f} is {e['pii_class']}, and no class it writes or refers to holds a PII attribute"))
    return out


def class_has_association_or_flow(x):
    linked = {a.get('from') for a in x.assocs()} | {a.get('to') for a in x.assocs()}
    return [(c['id'], f"{c['id']} has no association and no flow") for c in x.classes()
            if c['id'] not in linked and not x.flows(c, 'writes') and not x.flows(c, 'reads')]


def value_object_has_fields(x):
    return [(vid(v), f"{vid(v)} {v.get('name')} has no designed fields") for v in x.vos() if not v.get('fields') or v.get('open')]


def built_cites_are_in_inventory(x):
    cites = []
    for c in x.classes():
        cites += [(c['id'], c['id'], t, True) for t in as_list(c.get('built_tables'), 'built_tables')]
        cites += [(c['id'], a.get('id'), a['built_column'], False) for a in x.attrs(c) if a.get('built_column')]
    cites += [(a.get('id'), a.get('id'), b, False) for a in x.assocs() for b in a.get('built_columns') or []]
    cites += [(e.get('id'), e.get('id'), e['built_column'], False) for e in x.enums() if e.get('built_column')]
    cites += [(vid(v), vid(v), v['built_column'], False) for v in x.vos() if v.get('built_column')]
    cites += [(r.get('id'), r.get('id'), b, False) for r in x.naming() for b in r.get('built_columns') or []]
    marked = [c for c in x.classes() if c.get('status') not in (None, 'proposed')]
    if x.inv is None:
        if cites or marked:
            raise _NotRun('the model cites built code and no built inventory was given')
        return []
    out = [(o, f"{rid} cites built {'table' if table else 'column'} {ref}, which the inventory lacks")
           for o, rid, ref, table in cites if not (ref in x.inv.tables if table else x.inv.has_column(ref))]
    out += [(c['id'], f"{c['id']} is marked {c.get('status')} and names no built table") for c in marked if not c.get('built_tables')]
    return out


def class_kind_shapes_are_bounded(x):
    out = []
    for c in x.classes():
        n = len(as_list(c.get('content_kinds'), f"{c['id']} content_kinds"))
        if n > KIND_SHAPE_LIMIT:
            out.append((c['id'], f"{c['id']} kind selects {n} content shapes, above the limit of {KIND_SHAPE_LIMIT}"))
    return out


def operation_writes_join_up(x):
    out = []
    for c in x.classes():
        at, ops = x.attrs(c), x.ops(c)
        if len(ops) < 2 or not at or not all(a.get('de_ids') for a in at):
            continue
        groups = []  # [op IDs, attribute IDs]
        for o in ops:
            mine = [a.get('id') for a in at if set(a.get('de_ids') or []) & set(o.get('writes') or [])]
            if not mine:
                continue
            joined = [g for g in groups if set(g[1]) & set(mine)]
            new = [[o.get('id')], list(mine)]
            for g in joined:
                new = [g[0] + new[0], g[1] + new[1]]
                groups.remove(g)
            groups.append(new)
        if len(groups) > 1:
            order = {a.get('id'): n for n, a in enumerate(at)}
            opn = {o.get('id'): n for n, o in enumerate(ops)}
            groups.sort(key=lambda g: min(opn[i] for i in g[0]))
            text = ', '.join(' '.join(sorted(set(g[0]), key=opn.get) + sorted(set(g[1]), key=order.get)) for g in groups)
            out.append((c['id'], f"{c['id']} operations write {len(groups)} attribute sets that share no attribute: {text}"))
    return out


def text_attribute_names_no_fixed_set(x):
    enums, out = {e.get('id') for e in x.enums()}, []
    for c in x.classes():
        for a in x.attrs(c):
            if a.get('domain_type') != 'Text':
                continue
            name = a.get('name')
            hit = next((e for e in (f'EN.{name}', f"EN.{words_snake(c.get('name'))}_{name}") if e in enums), None)
            if hit:
                out.append((c['id'], f"{a.get('id')} {name} is Text, and should be Enum:{hit}"))
            if x.inv is not None and a.get('built_column'):
                t, _, col = a['built_column'].partition('.')
                if (t, col) in x.inv.fixed:
                    out.append((c['id'], f"{a.get('id')} {name} is Text, and its built column {a['built_column']} holds a fixed set: "
                                + ', '.join(x.inv.fixed[(t, col)])))
    return out


def model_ids(model):
    """Class, attribute, operation and association IDs of the JSON, in order, with repeats."""
    ids = []
    for c in model.get('classes') or []:
        ids += [c.get('id')] + [a.get('id') for a in c.get('attributes') or []] + [o.get('id') for o in c.get('operations') or []]
    return [i for i in ids + [a.get('id') for a in model.get('associations') or []] if i]


def compare_ids(model, found, where):
    want, have = collections.Counter(model_ids(model)), collections.Counter(found)
    order = list(dict.fromkeys(model_ids(model) + list(found)))
    return [f'{i} is in the JSON {want[i]} times and in the {where} {have[i]} times' for i in order if want[i] != have[i]]


MD_ROW = re.compile(r'^\|\s*((?:CL|AT|OP|AS)\.[0-9.]*[0-9])\s*\|')


def markdown_ids(text):
    return [m.group(1) for line in text.splitlines() for m in [MD_ROW.match(line)] if m]


def scene_ids(scene):
    ids = []
    for page in scene.get('pages', []) or []:
        for n in page.get('nodes', []) or []:
            if n.get('kind') != 'class':
                continue
            content = n.get('content') or {}
            ids += [str(content.get('label', '')).split(' ')[0]]
            for line in (content.get('classAttributes') or []) + (content.get('classMethods') or []):
                ids.append(str(line).lstrip('+-#~ ').split(' ')[0])
        for e in page.get('connectors', []) or []:
            labels = e.get('labels') or []
            if labels:
                ids.append(str(labels[0].get('text', '')).split(' ')[0])
    return [i for i in ids if re.fullmatch(r'(CL|AT|OP|AS)\.[0-9.]*[0-9]', i)]


def markdown_matches_json(x):
    if x.markdown is None:
        raise _NotRun('check needs --markdown <the markdown built from this JSON>')
    return [(None, p) for p in compare_ids(x.m, markdown_ids(x.markdown), 'markdown')]


def drawing_matches_json(x):
    if x.drawing is None:
        raise _NotRun('check needs --drawing <the drawing of this JSON>')
    out = []
    if x.copy_hash is not None and x.drawing.get('source_sha256') != x.copy_hash:
        out.append((None, f"the drawing source_sha256 {x.drawing.get('source_sha256')} is not the copy hash {x.copy_hash}"))
    return out + [(None, p) for p in compare_ids(x.m, scene_ids(x.drawing), 'drawing')]


CHECKS = {
    'CM.R1': record_cites_upstream,
    'CM.R2': cited_flow_exists,
    'CM.R3': cited_use_case_exists,
    'CM.R4': class_cites_use_case,
    'CM.R5': class_holds_data_flow,
    'CM.R6': taken_flow_matches_record,
    'CM.R7': record_flows_have_a_class,
    'CM.R8': record_belongs_to_class,
    'CM.R9': record_class_has_writer,
    'CM.R10': record_class_has_reader,
    'CM.R11': association_ends_are_classes,
    'CM.R12': no_association_is_an_inverse,
    'CM.R13': enum_is_used_and_has_values,
    'CM.R14': operation_cites_function,
    'CM.R15': function_has_one_owner_operation,
    'CM.R16': decomposition_writer_has_operation,
    'CM.R17': writer_flow_has_function,
    'CM.R18': operation_cites_behavior,
    'CM.R19': attribute_type_is_domain_type,
    'CM.R20': attribute_type_is_not_sql,
    'CM.R21': ids_are_unique,
    'CM.R22': names_and_definitions_are_distinct,
    'CM.R23': rule_text_is_not_repeated,
    'CM.R24': personal_data_attribute_has_flow,
    'CM.R25': personal_data_flow_reaches_class,
    'CM.R26': class_has_association_or_flow,
    'CM.R27': value_object_has_fields,
    'CM.R28': built_cites_are_in_inventory,
    'CM.R29': class_kind_shapes_are_bounded,
    'CM.R30': operation_writes_join_up,
    'CM.R31': text_attribute_names_no_fixed_set,
    'CM.R32': markdown_matches_json,
    'CM.R33': drawing_matches_json,
}


def evaluate(model, up, inv, markdown=None, drawing=None, copy_hash=None, rules=None):
    """{rule ID: [(owner record ID or None, evidence text)] or NotRun}. A rule that raises on bad data fails itself."""
    x, out = Ctx(model, up, inv, markdown, drawing, copy_hash), collections.OrderedDict()
    for rid in rules or RULES:
        try:
            out[rid] = [(None if o is None else str(o), t) for o, t in CHECKS[rid](x)]
        except _NotRun as e:
            out[rid] = NotRun(str(e))
        except Exception as e:  # noqa: BLE001 - a rule that cannot read the model fails, it is never skipped.
            out[rid] = [(None, f'the rule could not read the model: {type(e).__name__}: {e}')]
    return out


# Exports: the markdown and the drawing, both from the JSON.

def cell(value):
    if value is None or value == '':
        return ''
    if isinstance(value, list):
        value = ', '.join(str(v) for v in value)
    return str(value).replace('|', '\\|').replace('\n', ' ')


def table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    return out + ['| ' + ' | '.join(cell(c) for c in r) + ' |' for r in rows]


def render_markdown(m):
    classes = m['classes']
    n_attr = sum(len(c['attributes']) for c in classes)
    n_ops = sum(len(c['operations']) for c in classes)
    L = ['# Class model', '', f"Built by `class_model.py build` at {m['produced_at']} from this JSON. "
         f"Requested by: {m.get('requested_by') or 'not stated'}.", '',
         'A value with no source is empty and shows Estimate. The physical data model is not here.', '', '## Counts', '']
    L += table(['Item', 'Count'], [['classes', len(classes)], ['attributes', n_attr], ['operations', n_ops],
                                   ['associations', len(m['associations'])], ['enums', len(m['enums'])],
                                   ['value objects', len(m['value_objects'])], ['words', len(m['vocabulary'])]])
    L += ['', '## Inputs', '']
    L += table(['Stage', 'Copy sha256'], [[s, f'`{h}`'] for s, h in m['upstream'].items()])
    inv = m.get('built_inventory')
    L += ['', f"Built inventory: {'`' + inv['sha256'] + '`' if inv else 'none given, so no class is marked built'}.", '',
          '## Classes', '']
    L += table(['ID', 'Class', 'Kind', 'Status', 'Records', 'Use cases', 'Operations'],
               [[c['id'], c['name'], c['kind'], c['status'], c['records'] or 'none', c['use_cases'] or 'none', len(c['operations'])]
                for c in classes])
    L += ['', '## Each class', '']
    for c in classes:
        L += [f"### {c['id']} {c['name']}", '', c.get('definition') or '', '',
              f"- Kind {c['kind']}, status {c['status']}. Name from {c.get('name_source') or 'not stated'}.",
              f"- Identity: {c.get('identity') or 'not stated'} Lifecycle: {c.get('lifecycle') or 'not stated'}",
              f"- Writer flows: {cell(c['flows']['writes']) or 'none'}. Reader flows: {cell(c['flows']['reads']) or 'none'}."]
        if c.get('design_gap'):
            L.append(f"- Design gap: {c['design_gap']}")
        L.append('')
        L += table(['ID', 'Attribute', 'Domain type', 'Mult', 'PII', 'Flow fields', 'Built column', 'Rule or source'],
                   [[a['id'], a['name'], a['domain_type'], a['multiplicity'], a['pii_class'] or 'Estimate', a['de_ids'] or 'none',
                     a['built_column'] or 'none', a.get('rule') or a.get('source') or ''] for a in c['attributes']])
        if c['content_kinds']:
            L += ['', 'Content shapes the kind selects, one per writer flow:', '']
            L += table(['Kind', 'Flow', 'Fields'], [[k['kind'], k['from_flow'], [f['name'] for f in k['fields']]] for k in c['content_kinds']])
        if c['operations']:
            L.append('')
            L += table(['ID', 'Operation', 'Function', 'Writes', 'Use cases', 'Precondition', 'Postcondition', 'Behavior'],
                       [[o['id'], o['name'], o['function'], o['writes'], o['use_cases'], o['precondition'] or 'Estimate',
                         o['postcondition'] or 'Estimate', o['behavior'] or 'Estimate'] for o in c['operations']])
        L.append('')
    names = {c['id']: c['name'] for c in classes}
    L += ['## Associations', '']
    L += table(['ID', 'From', 'To', 'Mult', 'Kind', 'Roles', 'Cites'],
               [[a['id'], f"{a['from']} {names.get(a['from'], '')}", f"{a['to']} {names.get(a['to'], '')}",
                 f"{a['from_mult']} to {a['to_mult']}", a['kind'], a['roles'],
                 a['flows'] + a['built_columns'] + a['use_cases'] or a.get('source') or ''] for a in m['associations']])
    L += ['', '## Enums', '']
    L += table(['ID', 'Owner', 'Values', 'Cites'],
               [[e['id'], e['owner'] or 'none', e['values'], e['flows'] + ([e['built_column']] if e['built_column'] else [])]
                for e in m['enums']])
    L += ['', '## Value objects', '']
    L += table(['ID', 'Value object', 'Owner', 'Fields', 'Cites', 'Open'],
               [[v['id'], v['name'], v['owner'], v['fields'] or 'none', v['flows'] + ([v['built_column']] if v['built_column'] else []),
                 v.get('open') or ''] for v in m['value_objects']])
    L += ['', '## Words with one meaning', '']
    L += table(['ID', 'Word', 'Meaning', 'Not', 'Basis'],
               [[w['id'], w['word'], w['meaning'], w['rejected_meanings'], w['basis']] for w in m['vocabulary']])
    L += ['', '## Naming rules', '']
    L += table(['ID', 'Rule', 'Cites', 'Source'],
               [[r['id'], r['rule'], r['flows'] + r['use_cases'] + r['built_columns'] or 'Estimate', r.get('source') or '']
                for r in m.get('naming_rules', [])])
    return '\n'.join(L) + '\n'


def label(text):
    return re.sub(r'\s+', ' ', str(text)).replace('{', '(').replace('}', ')').replace('"', "'").strip()


def node(cid):
    return re.sub(r'[^0-9a-z]+', '_', str(cid).lower()).strip('_')


ARROWS = {'association': '-->', 'composition': '*--', 'aggregation': 'o--', 'generalization': '<|--'}


def class_dsl(m):
    """OpenFlow class family DSL: one class node per class, its attributes and operations, one edge per association."""
    L = ['%% ofk 1', 'class', 'title: Class model']
    for c in m['classes']:
        L.append(f"{node(c['id'])} = {label(c['id'] + ' ' + c['name'])} {{")
        L += [f"  +{label(a['id'] + ' ' + a['name'] + ': ' + a['domain_type'])}" for a in c['attributes']]
        if c['operations']:
            L.append('  ---')
            L += [f"  +{label(o['id'] + ' ' + o['name'])}(): {label(o['function'])}" for o in c['operations']]
        L.append('}')
    for a in m['associations']:
        role = label(a['id'] + (' ' + a['roles'][-1] if a.get('roles') else ''))
        q = lambda v: f' "{label(v)}"' if v else ''  # noqa: E731
        if a['kind'] in ('composition', 'aggregation', 'generalization'):
            L.append(f"{node(a['to'])}{q(a['to_mult'])} {ARROWS[a['kind']]}{q(a['from_mult'])} {node(a['from'])} : {role}")
        else:
            L.append(f"{node(a['from'])}{q(a['from_mult'])} -->{q(a['to_mult'])} {node(a['to'])} : {role}")
    return '\n'.join(L) + '\n'


# The stage contract form.

def report_rules(report, results):
    for rid, out in results.items():
        if isinstance(out, NotRun):
            report.not_run(rid, rid, RULES[rid], out.reason)
        elif RULES[rid] == 'record':
            per_owner(report, rid, out)
        else:
            report.rule(rid, rid, 'stage', [t for _, t in out])


def per_owner(report, rid, items):
    """Report.per_record with the owner of each evidence text: the class, association, enum, value object or word it sits in.
    An item of a record the open change touches fails the record rule. Every other item counts under <rid>.baseline."""
    changed = set(report.changed)
    report.rule(rid, rid, 'record', [t for o, t in items if o in changed])
    report.rule(rid + '.baseline', rid, 'stage', [t for o, t in items if o not in changed])


def schema_rule(report, model):
    errors = schema_errors(model)
    items = [(schema_owner(model, p), f'{schema_owner(model, p)} {p}: {msg}') for p, msg in errors]
    per_owner(report, 'CM.S1', [(o, t) for o, t in items if o is not None])
    report.rule('CM.S1.root', 'CM.S1.root', 'stage', [f'{p}: {msg}' for (p, msg), (o, _) in zip(errors, items) if o is None])


def contract_check(args, report):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a JSON object')
    up = Upstream.from_copies({s: args.upstream[s] for s in UPSTREAM if s in args.upstream})
    inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
    markdown = None
    if args.markdown:
        try:
            markdown = Path(args.markdown).read_text()
        except OSError as e:
            raise SC.BadInput(f'the markdown {args.markdown} cannot be read: {e.strerror}')
    drawing = SC.read_json(args.drawing, 'the drawing') if args.drawing else None
    report.source(SCHEMA_PATH, '', SC.sha256_bytes(SCHEMA))
    schema_rule(report, model)
    report_rules(report, evaluate(model, up, inv, markdown, drawing, SC.copy_sha256(args.copy)))


KINDS = {'CL.': 'class', 'AS.': 'association', 'EN.': 'enum', 'VO.': 'value_object', 'WD.': 'word', 'NR.': 'naming_rule'}
APPLY_RULES = ('CM.R1', 'CM.R20', 'CM.R27', 'CM.R29', 'CM.R30')


def contract_apply(records, args):
    """Shape, schema and the record rules that read one record alone. check runs the rest on the merged copy."""
    problems = SC.record_shape_problems(records, ID_PATTERN)
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    root = load_schema()
    for r in records:
        if not isinstance(r, dict) or r.get('action', 'add') == 'retire' or not isinstance(r.get('body'), dict):
            continue
        rid = str(r.get('id'))
        kind = next((k for p, k in KINDS.items() if rid.startswith(p)), None)
        if kind is None:
            continue
        element = {**r['body'], 'id': rid}
        sub = {**root['definitions'][kind], 'definitions': root['definitions']}
        for e in sorted(jsonschema.Draft7Validator(sub).iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path]):
            problems.append(f"{rid}: field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message[:300]}")
        if kind == 'association':
            problems += [f'{rid}: CM.R11 multiplicity {element.get(k)} does not parse' for k in ('from_mult', 'to_mult')
                         if not MULTIPLICITY.match(str(element.get(k)))]
        mini = {k: [] for k in LISTS}
        mini[{'class': 'classes', 'association': 'associations', 'enum': 'enums', 'value_object': 'value_objects',
              'word': 'vocabulary', 'naming_rule': 'naming_rules'}[kind]].append(element)
        for rule, out in evaluate(mini, None, None, rules=APPLY_RULES).items():
            problems += [f'{rid}: {rule} {t}' for _, t in out] if isinstance(out, list) else []
    return problems


def contract_draw(args):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict) or not isinstance(model.get('classes'), list):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a class model')
    try:
        dsl = class_dsl(model)
    except (KeyError, TypeError) as e:
        raise SC.BadInput(f'the class model cannot be drawn: {type(e).__name__}: {e}')
    scene = SC.scene_from_ofk([('Class model', dsl)], 'Class model')
    lost = compare_ids(model, scene_ids(scene), 'drawing')
    if lost:
        raise SC.BadInput('CM.R33: the drawing does not hold the IDs of the JSON: ' + '; '.join(lost[:5]))
    return scene


# The build command.

def stamp_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def build(argv):
    ap = argparse.ArgumentParser(prog='class_model.py build')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--upstream', action='append', default=[], help='<stage>=<copy>, once for each of the five stages')
    ap.add_argument('--built-inventory')
    ap.add_argument('--out-dir', required=True)
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        paths = SC.upstream_paths(args.upstream)
        missing = [s for s in UPSTREAM if s not in paths]
        if missing:
            raise SC.BadInput('build needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        spec = SC.read_json(args.spec, 'the spec')
        up = Upstream.from_copies(paths)
        inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
        stamp = stamp_now()
        out_json = Path(args.out_dir) / f'class-model-v1-{stamp}.json'
        out_md = Path(args.out_dir) / f'class-model-{stamp}.md'
        for p in (out_json, out_md):
            if p.exists():
                raise SC.BadInput(f'refusing to overwrite {p}')
        try:
            model = derive(spec, up, inv, stamp)
        except (KeyError, TypeError, AttributeError) as e:
            raise SC.BadInput(f'the spec does not have the spec format: {type(e).__name__}: {e}')
        text = json.dumps(model, indent=1, ensure_ascii=False) + '\n'
        written = json.loads(text)
        markdown = render_markdown(written)
        lost = compare_ids(written, markdown_ids(markdown), 'markdown')
        if lost:
            raise BuildError('CM.R32', '; '.join(lost[:5]))
        SC.write_new(str(out_json), text)
        SC.write_new(str(out_md), markdown)
    except BuildError as e:
        print(f'FAIL {STAGE} build: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    counts = (len(model['classes']), sum(len(c['attributes']) for c in model['classes']),
              sum(len(c['operations']) for c in model['classes']), len(model['associations']))
    print(f'PASS {STAGE} build: {counts[0]} classes, {counts[1]} attributes, {counts[2]} operations, '
          f'{counts[3]} associations. {out_json} {out_md}')
    print(f'Next: class_model.py check --copy {out_json} --report <report.json> --upstream <stage>=<copy>... '
          f'--markdown {out_md}')
    return SC.PASS


def other_commands(argv):
    if argv and argv[0] == 'build':
        return build(argv[1:])
    print('class_model.py commands: build, check --copy, apply, draw. See the docstring.', file=sys.stderr)
    return SC.BAD_INPUT


CHECK_FLAGS = (('--built-inventory', {}), ('--markdown', {}), ('--drawing', {}))

if __name__ == '__main__':
    raise SystemExit(SC.main(STAGE, sys.argv[1:], other_commands, apply=contract_apply, check=contract_check, draw=contract_draw,
                             check_flags=CHECK_FLAGS, script=__file__))
