"""Check rules CM.R1..CM.R33 and evaluation context for prd:class-model."""
import collections
from dataclasses import dataclass
import re
import types
from typing import Any

from cm_export import compare_ids, markdown_ids, scene_ids
from cm_upstream import (
    Inventory, KIND_SHAPE_LIMIT, MULTIPLICITY, NotRun, REF, RULES, SQL_TYPES,
    as_list, uc_key, words_snake,
)


@dataclass(frozen=True)
class CheckInputs:
    inv: Any = None
    markdown: Any = None
    drawing: Any = None
    copy_hash: Any = None
    rules: Any = None


class Ctx:
    def __init__(self, model, up, inputs=None):
        opts = inputs if isinstance(inputs, CheckInputs) else CheckInputs(inv=inputs)
        self.m, self.up, self.inv = model, up, opts.inv
        self.markdown, self.drawing, self.copy_hash = opts.markdown, opts.drawing, opts.copy_hash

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


def _class_cite_problems(x):
    out = []
    for c in x.classes():
        cid = c['id']
        if not (c.get('records') or c.get('use_cases') or x.flows(c, 'writes') or x.flows(c, 'reads')):
            out.append((cid, f'{cid} cites no record, use case or flow'))
        out += [(cid, f"{a.get('id')} cites no flow and no built column")
                for a in x.attrs(c) if not (a.get('de_ids') or a.get('built_column'))]
        out += [(cid, f"{o.get('id')} cites no function") for o in x.ops(c) if not o.get('function')]
    return out


def _naming_cite_problems(x):
    out = []
    for r in x.naming():
        cited = bool(r.get('flows') or r.get('use_cases') or r.get('built_columns'))
        marked = 'cite' in (r.get('estimate') or [])
        if cited and marked:
            out.append((r.get('id'), f"{r.get('id')} is marked Estimate and holds a cite"))
        elif not cited and not marked:
            out.append((r.get('id'), f"{r.get('id')} cites no flow, use case or built column and is not marked Estimate"))
    return out


def record_cites_upstream(x):
    out = _class_cite_problems(x)
    out += [(a.get('id'), f"{a.get('id')} cites no flow, built column or use case")
            for a in x.assocs() if not (a.get('flows') or a.get('built_columns') or a.get('use_cases'))]
    out += [(e.get('id'), f"{e.get('id')} cites no flow and no built column")
            for e in x.enums() if not (e.get('flows') or e.get('built_column'))]
    out += [(vid(v), f'{vid(v)} cites no flow and no built column')
            for v in x.vos() if not (v.get('flows') or v.get('built_column'))]
    out += [(wid(w), f'{wid(w)} cites no use case and no flow')
            for w in x.words() if not (w.get('use_cases') or w.get('flows'))]
    return out + _naming_cite_problems(x)


def flow_cite_problem(x, rid, ref):
    fid, _, field = str(ref).partition('#')
    if fid not in x.up.flows:
        return f'{rid} cites {ref}, which the data flows lack'
    if field and field not in {f.get('name') for f in x.up.fields(fid)}:
        return f'{rid} cites {ref}, a field {fid} lacks'
    return None


def _class_flow_cites(x):
    found = []
    for c in x.classes():
        cid = c['id']
        found += [(cid, cid, f) for f in x.flows(c, 'writes') + x.flows(c, 'reads')]
        for a in x.attrs(c):
            found += [(cid, a.get('id'), f) for f in as_list(a.get('de_ids'), f"{a.get('id')} de_ids")]
        for o in x.ops(c):
            found += [(cid, o.get('id'), f) for f in as_list(o.get('writes'), 'writes') + as_list(o.get('reads'), 'reads')]
        found += [(cid, cid, k.get('from_flow')) for k in as_list(c.get('content_kinds'), f'{cid} content_kinds')]
    return found


def cited_flow_exists(x):
    found = _class_flow_cites(x)
    for items, id_fn in (
        (x.assocs(), lambda i: i.get('id')), (x.enums(), lambda i: i.get('id')),
        (x.vos(), vid), (x.words(), wid), (x.naming(), lambda i: i.get('id')),
    ):
        for item in items:
            iid = id_fn(item)
            found += [(iid, iid, f) for f in as_list(item.get('flows'), 'flows')]
    return [(owner, p) for owner, rid, ref in found for p in [flow_cite_problem(x, rid, ref)] if p]


def cited_use_case_exists(x):
    if not x.up.use_cases:
        raise NotRun('the use-cases copy names no use case' + ''.join('. ' + p for p in x.up.use_case_problems))
    found = []
    for c in x.classes():
        found += [(c['id'], c['id'], u) for u in as_list(c.get('use_cases'), 'use_cases')]
        for o in x.ops(c):
            found += [(c['id'], o.get('id'), u) for u in as_list(o.get('use_cases'), 'use_cases')]
    for items, id_fn in ((x.assocs(), lambda i: i.get('id')), (x.words(), wid), (x.naming(), lambda i: i.get('id'))):
        for item in items:
            iid = id_fn(item)
            found += [(iid, iid, u) for u in as_list(item.get('use_cases'), 'use_cases')]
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


def _op_owner_problems(x, cid, takes_and_on):
    takes, on = takes_and_on
    out = []
    for o in x.ops(cid):
        g, oid = o.get('function'), o.get('id')
        if len(on[g]) > 1:
            out.append((cid['id'], f"{oid} is one of {len(on[g])} operations of function {g}, on {', '.join(sorted(set(on[g])))}"))
        writes = as_list(o.get('writes'), f'{oid} writes')
        if not writes:
            out.append((cid['id'], f'{oid} writes no flow of its class'))
        held = x.up.function_flows(g)
        for f in writes:
            if f not in takes:
                out.append((cid['id'], f'{oid} writes {f}, which its class does not take'))
            if held is not None and f not in held:
                out.append((cid['id'], f'{oid} writes {f}, which function {g} does not hold'))
    return out


def function_has_one_owner_operation(x):
    on = collections.defaultdict(list)
    for c in x.classes():
        for o in x.ops(c):
            on[o.get('function')].append(c['id'])
    return [item for c in x.classes() for item in _op_owner_problems(x, c, (set(x.flows(c, 'writes')), on))]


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
    types_list = x.m.get('domain_types')
    if not isinstance(types_list, list):
        raise NotRun('the model lists no domain types')
    return [(c['id'], f"{a.get('id')} domain type {a.get('domain_type')} is not a domain type of the model")
            for c in x.classes() for a in x.attrs(c)
            if not (a.get('domain_type') in types_list or str(a.get('domain_type')).startswith(('Enum:', 'VO:')))]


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


def _distinct_class_names(x):
    out, defs, names = [], {}, {}
    for c in x.classes():
        d = c.get('definition')
        if d and d in defs:
            out.append((c['id'], f"{c['id']} has the definition of {defs[d]}"))
        defs.setdefault(d, c['id'])
        n = str(c.get('name', '')).lower()
        if n in names:
            out.append((c['id'], f"{c['id']} has the name of {names[n]}"))
        names.setdefault(n, c['id'])
    return out, names


def names_and_definitions_are_distinct(x):
    out, names = _distinct_class_names(x)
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


def _flow_reach(x, f, taken_f):
    mapped = x.m.get('ref_classes') if isinstance(x.m.get('ref_classes'), dict) else {}
    reach = set(taken_f)
    for field in x.up.fields(f):
        m = REF.match(str(field.get('type', '')))
        if m:
            reach |= set(x.holders(m.group(1))) | ({mapped[m.group(1)]} if m.group(1) in mapped else set())
    for a in x.assocs():
        if any(str(ref).partition('#')[0] == f for ref in a.get('flows') or []):
            reach |= {b for end, b in ((a.get('from'), a.get('to')), (a.get('to'), a.get('from'))) if end in taken_f}
    return reach


def personal_data_flow_reaches_class(x):
    pii_classes = {c['id'] for c in x.classes() if any(a.get('pii_class') not in (None, 'none') for a in x.attrs(c))}
    taken = collections.defaultdict(set)
    for c in x.classes():
        for f in x.flows(c, 'writes'):
            taken[f].add(c['id'])
    out = []
    for f, e in x.up.flows.items():
        if e.get('pii_class') in (None, 'none') or not e['_notes'].get('writes'):
            continue
        if not _flow_reach(x, f, taken[f]) & pii_classes:
            out.append((None, f"{f} is {e['pii_class']}, and no class it writes or refers to holds a PII attribute"))
    return out


def class_has_association_or_flow(x):
    linked = {a.get('from') for a in x.assocs()} | {a.get('to') for a in x.assocs()}
    return [(c['id'], f"{c['id']} has no association and no flow") for c in x.classes()
            if c['id'] not in linked and not x.flows(c, 'writes') and not x.flows(c, 'reads')]


def value_object_has_fields(x):
    return [(vid(v), f"{vid(v)} {v.get('name')} has no designed fields") for v in x.vos() if not v.get('fields') or v.get('open')]


def _built_cites(x):
    cites = []
    for c in x.classes():
        cites += [(c['id'], c['id'], t, True) for t in as_list(c.get('built_tables'), 'built_tables')]
        cites += [(c['id'], a.get('id'), a['built_column'], False) for a in x.attrs(c) if a.get('built_column')]
    cites += [(a.get('id'), a.get('id'), b, False) for a in x.assocs() for b in a.get('built_columns') or []]
    cites += [(e.get('id'), e.get('id'), e['built_column'], False) for e in x.enums() if e.get('built_column')]
    cites += [(vid(v), vid(v), v['built_column'], False) for v in x.vos() if v.get('built_column')]
    cites += [(r.get('id'), r.get('id'), b, False) for r in x.naming() for b in r.get('built_columns') or []]
    return cites


def built_cites_are_in_inventory(x):
    cites = _built_cites(x)
    marked = [c for c in x.classes() if c.get('status') not in (None, 'proposed')]
    if x.inv is None:
        if cites or marked:
            raise NotRun('the model cites built code and no built inventory was given')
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


def _merge_op_groups(at, ops):
    groups = []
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
    return groups


def operation_writes_join_up(x):
    out = []
    for c in x.classes():
        at, ops = x.attrs(c), x.ops(c)
        if len(ops) < 2 or not at or not all(a.get('de_ids') for a in at):
            continue
        groups = _merge_op_groups(at, ops)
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


def markdown_matches_json(x):
    if x.markdown is None:
        raise NotRun('check needs --markdown <the markdown built from this JSON>')
    return [(None, p) for p in compare_ids(x.m, markdown_ids(x.markdown), 'markdown')]


def drawing_matches_json(x):
    if x.drawing is None:
        raise NotRun('check needs --drawing <the drawing of this JSON>')
    out = []
    if x.copy_hash is not None and x.drawing.get('source_sha256') != x.copy_hash:
        out.append((None, f"the drawing source_sha256 {x.drawing.get('source_sha256')} is not the copy hash {x.copy_hash}"))
    return out + [(None, p) for p in compare_ids(x.m, scene_ids(x.drawing), 'drawing')]


CHECKS = types.MappingProxyType({
    'CM.R1': record_cites_upstream, 'CM.R2': cited_flow_exists, 'CM.R3': cited_use_case_exists,
    'CM.R4': class_cites_use_case, 'CM.R5': class_holds_data_flow, 'CM.R6': taken_flow_matches_record,
    'CM.R7': record_flows_have_a_class, 'CM.R8': record_belongs_to_class, 'CM.R9': record_class_has_writer,
    'CM.R10': record_class_has_reader, 'CM.R11': association_ends_are_classes, 'CM.R12': no_association_is_an_inverse,
    'CM.R13': enum_is_used_and_has_values, 'CM.R14': operation_cites_function, 'CM.R15': function_has_one_owner_operation,
    'CM.R16': decomposition_writer_has_operation, 'CM.R17': writer_flow_has_function, 'CM.R18': operation_cites_behavior,
    'CM.R19': attribute_type_is_domain_type, 'CM.R20': attribute_type_is_not_sql, 'CM.R21': ids_are_unique,
    'CM.R22': names_and_definitions_are_distinct, 'CM.R23': rule_text_is_not_repeated,
    'CM.R24': personal_data_attribute_has_flow, 'CM.R25': personal_data_flow_reaches_class,
    'CM.R26': class_has_association_or_flow, 'CM.R27': value_object_has_fields, 'CM.R28': built_cites_are_in_inventory,
    'CM.R29': class_kind_shapes_are_bounded, 'CM.R30': operation_writes_join_up, 'CM.R31': text_attribute_names_no_fixed_set,
    'CM.R32': markdown_matches_json, 'CM.R33': drawing_matches_json,
})


def evaluate(model, up, inputs=None):
    """{rule ID: [(owner record ID or None, evidence text)] or NotRun}. A rule that raises on bad data fails itself."""
    opts = inputs if isinstance(inputs, CheckInputs) else CheckInputs(inv=inputs if isinstance(inputs, Inventory) or inputs is None else None)
    x, out = Ctx(model, up, opts), collections.OrderedDict()
    for rid in opts.rules or RULES:
        try:
            out[rid] = [(None if o is None else str(o), t) for o, t in CHECKS[rid](x)]
        except NotRun as e:
            out[rid] = e
        except Exception as e:  # noqa: BLE001 - a rule that cannot read the model fails, it is never skipped.
            out[rid] = [(None, f'the rule could not read the model: {type(e).__name__}: {e}')]
    return out
