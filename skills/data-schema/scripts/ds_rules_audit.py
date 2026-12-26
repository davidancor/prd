"""Export, DBML, retention/PII, cite, inventory rules (DS.R15, R16, R18, R29..R39) and rule evaluator for prd:data-schema."""
import collections
import types

from ds_export import compare_ids, drawn_ids, markdown_ids, md_rows, model_ids, scene_ids
from ds_rules_model import (
    CheckInputs, Ctx, added_column_has_default, association_has_link, attribute_has_column,
    attribute_is_stored_once, built_constraints_are_kept, check_list_equals_enum,
    column_cites_attribute, cross_store_link_is_complete, enums_hold_distinct_values,
    foreign_key_has_on_delete, foreign_key_leads_an_index, has_built, index_serves_a_flow,
    json_column_names_value_object, junction_has_two_keys, key_column_follows_target_name,
    key_columns_exist, no_key_crosses_databases, no_key_repeats_parent_key,
    no_two_tables_hold_mutual_keys, one_to_one_key_is_unique, personal_data_sits_in_personal_database,
    record_cites_upstream, sql_type_fits_engine, table_cites_class, write_path_has_duplicate_guard,
)
from ds_upstream import NotRun, PERSONAL, RULES, dct, lst, xid


def dbml_model(x):
    """The parsed DBML, or a reason it is not there. Rules 15, 16 and 29 run only on a DBML that parses."""
    if x.dbml is None:
        raise NotRun('check needs --dbml <the DBML built from this JSON>')
    if not x.dbml.get('ok'):
        raise NotRun(x.dbml.get('reason') or 'the DBML does not parse, see DS.R18')
    tables, refs, groups_of, indexes, defaults = collections.OrderedDict(), [], {}, 0, 0
    for s in lst(dct(x.dbml.get('model')).get('schemas')):
        for t in lst(s.get('tables')):
            tables[t['name']] = [f['name'] for f in lst(t.get('fields'))]
            indexes += len(lst(t.get('indexes')))
            defaults += sum(1 for f in lst(t.get('fields')) if f.get('dbdefault'))
        for r in lst(s.get('refs')):
            ends = lst(r.get('endpoints'))
            many = next((e for e in ends if e.get('relation') == '*'), ends[0] if ends else {})
            one = next((e for e in ends if e is not many), {})
            refs.append((many.get('tableName'), tuple(many.get('fieldNames') or []), one.get('tableName'), tuple(one.get('fieldNames') or [])))
        for g in lst(s.get('tableGroups')):
            for m in lst(g.get('tables')):
                groups_of[m.get('tableName')] = g.get('name')
    return {'tables': tables, 'refs': refs, 'groups': groups_of, 'indexes': indexes, 'defaults': defaults}


def json_view(x):
    """What the DBML built from this JSON must hold."""
    tables = [t for t in x.tables() if x.drawn_in_dbml(t)]
    names = {t.get('name') for t in tables}
    refs = [(t.get('name'), tuple(lst(f.get('columns'))), dct(f.get('references')).get('table'), tuple(lst(dct(f.get('references')).get('columns'))))
            for t in tables for f in x.fks(t)
            if dct(f.get('references')).get('table') in names and dct(x.by_name.get(dct(f.get('references')).get('table'))).get('db') == t.get('db')]
    indexes = sum(sum(1 for i in x.idxs(t) if not i.get('inline')) + (1 if len(lst(t.get('primary_key'))) > 1 else 0) for t in tables)
    defaults = sum(1 for t in tables for c in x.cols(t) if c.get('default'))
    return {'tables': tables, 'refs': refs, 'indexes': indexes, 'defaults': defaults}


def dbml_holds_json_tables(x):
    d, j = dbml_model(x), json_view(x)
    want = [t.get('name') for t in j['tables']]
    out = [(None, f'table {n} is in the JSON and not in the DBML') for n in want if n not in d['tables']]
    return out + [(None, f'table {n} is in the DBML and not in the JSON') for n in d['tables'] if n not in want]


def table_sits_in_its_table_group(x):
    d, j = dbml_model(x), json_view(x)
    return [(None, f"table {t.get('name')} is in TableGroup {d['groups'].get(t.get('name')) or 'none'} of the DBML and in database {t.get('db')} of the JSON")
            for t in j['tables'] if t.get('name') in d['tables'] and d['groups'].get(t.get('name')) != t.get('db')]


def dbml_parses(x):
    if x.dbml is None:
        raise NotRun('check needs --dbml <the DBML built from this JSON>')
    if x.dbml.get('ok'):
        return []
    if not x.dbml.get('loaded'):
        raise NotRun(x.dbml.get('reason') or 'the DBML parser did not load')
    return [(None, f"line {e.get('line')}: {e.get('message')}") for e in lst(x.dbml.get('errors'))] or [(None, 'line ?: the parser refused the DBML')]


def _format_ref(r):
    return f'{r[0]} ({", ".join(r[1])}) > {r[2]} ({", ".join(r[3])})'


def dbml_counts_match_json(x):
    d, j = dbml_model(x), json_view(x)
    pairs = (
        ('table', len(d['tables']), len(j['tables'])),
        ('column', sum(len(v) for v in d['tables'].values()), sum(len(x.cols(t)) for t in j['tables'])),
        ('Ref', len(d['refs']), len(j['refs'])), ('index', d['indexes'], j['indexes']), ('default', d['defaults'], j['defaults']),
    )
    out = [(None, f'DBML {label} count {a} differs from JSON {b}') for label, a, b in pairs if a != b]
    have, want = collections.Counter(d['refs']), collections.Counter(j['refs'])
    out += [(None, f'Ref {_format_ref(r)} is in the JSON and not in the DBML') for r in want if have[r] < want[r]]
    return out + [(None, f'Ref {_format_ref(r)} is in the DBML and not in the JSON') for r in have if want[r] < have[r]]


def markdown_matches_json(x):
    if x.markdown is None:
        raise NotRun('check needs --markdown <the markdown built from this JSON>')
    out = [(None, p) for p in compare_ids(model_ids(x.m), markdown_ids(x.markdown), 'markdown')]
    shown = sum(1 for cells in md_rows(x.markdown) if cells[0].startswith('CO.') and len(cells) > 4 and cells[4])
    held = sum(1 for t in x.tables() for c in x.cols(t) if c.get('default'))
    return out + ([(None, f'the markdown shows {shown} defaults and the JSON holds {held}')] if shown != held else [])


def drawing_matches_json(x):
    if x.drawing is None:
        raise NotRun('check needs --drawing <the drawing of this JSON>')
    out = []
    if x.copy_hash is not None and x.drawing.get('source_sha256') != x.copy_hash:
        out.append((None, f"the drawing source_sha256 {x.drawing.get('source_sha256')} is not the copy hash {x.copy_hash}"))
    return out + [(None, p) for p in compare_ids(drawn_ids(x.m), scene_ids(x.drawing), 'drawing')]


def marks_cite_requirement_or_failure_mode(x):
    out = []
    for t in x.tables():
        tid, name, est = xid(t, 'name'), t.get('name'), lst(t.get('estimate'))
        for mark, text_key in (('retention', 'rule'), ('personal_data', 'handling')):
            m = t.get(mark)
            if mark == 'personal_data' and m is None:
                continue
            m = dct(m)
            reqs, fms = lst(m.get('requirements')), lst(m.get('failure_modes'))
            cited, value, marked = bool(reqs or fms), bool(m.get(text_key) or reqs or fms), mark in est
            if value and not cited:
                out.append((tid, f'{tid} {name} {mark} cites no requirement or failure mode'))
            if value and marked:
                out.append((tid, f'{tid} {name} {mark} is marked Estimate and holds a value'))
            if not value and not marked:
                out.append((tid, f'{tid} {name} {mark} is empty and not marked Estimate'))
            if x.up is not None:
                out += [(tid, f'{tid} {name} {mark} cites requirement {r}, which the requirements lack') for r in reqs if r not in x.up.requirements]
                out += [(tid, f'{tid} {name} {mark} cites failure mode {f}, which the FMEA lacks') for f in fms if f not in x.up.failure_modes]
    return out


def personal_data_table_has_mark(x):
    out = []
    for t in x.tables():
        personal = [c.get('name') for c in x.cols(t) if c.get('pii_class') in PERSONAL]
        if personal and not isinstance(t.get('personal_data'), dict) and 'personal_data' not in lst(t.get('estimate')):
            out.append((xid(t, 'name'), f"{xid(t, 'name')} {t.get('name')} holds personal data in {', '.join(personal)} and has no personal-data mark"))
    return out


def column_personal_class_matches_attribute(x):
    return [(xid(t, 'name'), f"{x.cname(t, c)} pii {c.get('pii_class')} differs from {c.get('attribute_ref')} pii {x.up.attr(c.get('attribute_ref')).get('pii_class')} and gives no reason")
            for t in x.tables() for c in x.cols(t)
            if c.get('attribute_ref') in x.up.attrs and c.get('pii_class') != x.up.attr(c['attribute_ref']).get('pii_class') and not c.get('pii_reason')]


def ids_are_unique(x):
    ids = [xid(r) for key in ('databases', 'standard_rules', 'key_aliases', 'enums', 'cross_store_links', 'derived_links', 'not_stored')
           for r in lst(x.m.get(key)) if isinstance(r, dict) and r.get('id')]
    for t in x.tables():
        ids += [xid(t)] + [xid(r) for key in ('columns', 'foreign_keys', 'indexes', 'checks') for r in lst(t.get(key)) if isinstance(r, dict) and r.get('id')]
    out = [(None, f'{i} is used {k} times') for i, k in collections.Counter(i for i in ids if i != '?').items() if k > 1]
    for t in x.tables():
        out += [(None, f"table {t.get('name')} declares column {n} {k} times") for n, k in collections.Counter(c.get('name') for c in x.cols(t)).items() if k > 1]
    return out + [(None, f'table name {n} is used {k} times') for n, k in collections.Counter(t.get('name') for t in x.tables()).items() if k > 1]


def _resolve_db_and_rule_cites(x):
    out = []
    for d in x.dbs():
        did = xid(d)
        if x.tooling is not None:
            out += [(did, f'{did} cites tooling row {r}, which the tooling input lacks') for r in lst(d.get('tooling')) if r not in x.tooling.rows]
        out += [(did, f'{did} cites decision {r}, which the decision network lacks') for r in lst(d.get('decisions')) if r not in x.up.decisions]
        out += [(did, f'{did} cites form {r}, which the form-function stage lacks') for r in lst(d.get('forms')) if r not in x.up.forms]
    for r in x.rules():
        rid = xid(r)
        out += [(rid, f'{rid} cites requirement {v}, which the requirements lack') for v in lst(r.get('requirements')) if v not in x.up.requirements]
        out += [(rid, f'{rid} cites decision {v}, which the decision network lacks') for v in lst(r.get('decisions')) if v not in x.up.decisions]
        out += [(rid, f'{rid} cites form {v}, which the form-function stage lacks') for v in lst(r.get('forms')) if v not in x.up.forms]
        out += [(rid, f'{rid} cites failure mode {v}, which the FMEA lacks') for v in lst(r.get('failure_modes')) if v not in x.up.failure_modes]
        if x.inv is not None:
            out += [(rid, f'{rid} cites built code {v}, which the built inventory lacks') for v in lst(r.get('built')) if not x.inv.has(v)]
    return out


def _resolve_table_cites(x, rules, names):
    out, attrs = [], x.up.attrs
    for t in x.tables():
        tid = xid(t, 'name')
        if t.get('db') not in names:
            out.append((tid, f"{tid} {t.get('name')} names database {t.get('db')}, which the file lacks"))
        for k in x.checks(t):
            if k.get('standard_rule') and k['standard_rule'] not in rules:
                out.append((tid, f"{xid(k)} cites standard rule {k['standard_rule']}, which the file lacks"))
            out += [(tid, f'{xid(k)} cites attribute {a}, which the class model lacks') for a in lst(k.get('attribute_refs')) if a not in attrs]
            out += [(tid, f'{xid(k)} cites requirement {r}, which the requirements lack') for r in lst(k.get('requirements')) if r not in x.up.requirements]
        out += [(tid, f"{xid(i, 'name')} cites standard rule {i['standard_rule']}, which the file lacks") for i in x.idxs(t)
                if i.get('standard_rule') and i['standard_rule'] not in rules]
        out += [(tid, f"{x.fk_name(t, f)} cites association {f['association_ref']}, which the class model lacks") for f in x.fks(t)
                if f.get('association_ref') and f['association_ref'] not in x.up.assocs]
    return out


def other_cites_resolve(x):
    rules = x.rule_ids()
    out = _resolve_db_and_rule_cites(x)
    for k in x.aliases():
        if k.get('association_ref') not in x.up.assocs:
            out.append((xid(k), f"{xid(k)} cites association {k.get('association_ref')}, which the class model lacks"))
        if k.get('standard_rule') not in rules:
            out.append((xid(k), f"{xid(k)} cites standard rule {k.get('standard_rule')}, which the file lacks"))
    for e in x.enums():
        if e.get('enum_ref') not in x.up.enums:
            out.append((xid(e), f"{xid(e)} cites enum {e.get('enum_ref')}, which the class model lacks"))
        if e.get('standard_rule') not in rules:
            out.append((xid(e), f"{xid(e)} cites standard rule {e.get('standard_rule')}, which the file lacks"))
    out += _resolve_table_cites(x, rules, {d.get('name') for d in x.dbs()})
    out += [(xid(k), f"{xid(k)} cites association {k.get('association_ref')}, which the class model lacks")
            for k in x.links() + [d for d in lst(x.m.get('derived_links')) if isinstance(d, dict)] if k.get('association_ref') not in x.up.assocs]
    out += [(xid(k), f"{xid(k)} cites class {k.get('class_ref')}, which the class model lacks")
            for k in [d for d in lst(x.m.get('not_stored')) if isinstance(d, dict)] if k.get('class_ref') not in x.up.classes]
    return out


def fk_alias_matches_key_aliases(x):
    named = {(t, r): c for t, m in dct(x.m.get('fk_alias')).items() if not str(t).startswith('_') for r, c in dct(m).items()}
    held = {(k.get('table'), k.get('role')): k.get('column') for k in x.aliases()}
    out = []
    for key in list(dict.fromkeys(list(named) + list(held))):
        a, b = named.get(key), held.get(key)
        if a == b:
            continue
        if a and b:
            out.append((None, f'fk_alias names {key[0]}.{key[1]} as {a}, and the key aliases name {b}'))
        elif a:
            out.append((None, f'fk_alias names {key[0]}.{key[1]} as {a}, and no key alias names it'))
        else:
            out.append((None, f'the key aliases name {key[0]}.{key[1]} as {b}, and fk_alias lacks it'))
    for k in x.aliases():
        t = x.by_name.get(k.get('table'))
        keys = (x.fks(t) if t else []) + [lnk for lnk in x.links() if lnk.get('table') == k.get('table')]
        if not any(f.get('association_ref') == k.get('association_ref') and k.get('column') in lst(f.get('columns')) for f in keys):
            out.append((xid(k), f"{xid(k)} column {k.get('column')} is not the key of {k.get('association_ref')} on {k.get('table')}"))
    return out


def _built_class_homes(x):
    out = []
    for cid, c in x.up.classes.items():
        homes = [t.get('name') for t in x.tables() if cid in lst(t.get('class_refs')) or cid in lst(t.get('serves'))]
        for b in lst(c.get('built_tables')):
            if homes and b not in homes:
                owner = next((xid(t, 'name') for t in x.tables() if cid in lst(t.get('class_refs'))), None)
                out.append((owner, f"{cid} has built table {b}, and the design puts it in {', '.join(homes)}"))
    return out


def built_tables_match_inventory(x):
    if x.inv is None:
        if has_built(x):
            raise NotRun('check needs --built-inventory <the built code>, because the file or the class model marks tables built')
        return []
    out = []
    for t in x.tables():
        tid, name = xid(t, 'name'), t.get('name')
        if t.get('status') == 'built' and name not in x.inv.tables:
            out.append((tid, f'{tid} {name} is marked built, and the built inventory lacks it'))
            continue
        if t.get('status') != 'built' and name in x.inv.tables:
            out.append((tid, f'{tid} {name} is {t.get("status")}, and the built inventory holds it'))
        out += [(tid, f'{x.cname(t, c)} is marked built, and the built inventory lacks it') for c in x.cols(t)
                if c.get('status') == 'built' and not x.inv.has(f"{name}.{c.get('name')}")]
    return out + _built_class_homes(x)


def money_column_has_suffix(x):
    money = [(t, c) for t in x.tables() for c in x.cols(t)
             if c.get('attribute_ref') and x.up.attr(c['attribute_ref']).get('domain_type') == 'Money']
    suffix = x.m.get('money_minor_suffix')
    if money and not suffix:
        return [(None, f'the file sets no money_minor_suffix, and {len(money)} columns hold money')]
    return [(xid(t, 'name'), f"{x.cname(t, c)} holds money attribute {c['attribute_ref']} and does not end in {suffix}")
            for t, c in money if not str(c.get('name')).endswith(suffix)]


CHECKS = types.MappingProxyType({
    'DS.R1': record_cites_upstream, 'DS.R2': table_cites_class, 'DS.R3': junction_has_two_keys,
    'DS.R4': column_cites_attribute, 'DS.R5': attribute_has_column, 'DS.R6': foreign_key_has_on_delete,
    'DS.R7': association_has_link, 'DS.R8': index_serves_a_flow, 'DS.R9': enums_hold_distinct_values,
    'DS.R10': json_column_names_value_object, 'DS.R11': one_to_one_key_is_unique, 'DS.R12': sql_type_fits_engine,
    'DS.R13': personal_data_sits_in_personal_database, 'DS.R14': foreign_key_leads_an_index,
    'DS.R15': dbml_holds_json_tables, 'DS.R16': table_sits_in_its_table_group, 'DS.R17': check_list_equals_enum,
    'DS.R18': dbml_parses, 'DS.R19': added_column_has_default, 'DS.R20': built_constraints_are_kept,
    'DS.R21': key_columns_exist, 'DS.R22': key_column_follows_target_name, 'DS.R23': no_two_tables_hold_mutual_keys,
    'DS.R24': no_key_repeats_parent_key, 'DS.R25': attribute_is_stored_once, 'DS.R26': write_path_has_duplicate_guard,
    'DS.R27': no_key_crosses_databases, 'DS.R28': cross_store_link_is_complete, 'DS.R29': dbml_counts_match_json,
    'DS.R30': markdown_matches_json, 'DS.R31': drawing_matches_json, 'DS.R32': marks_cite_requirement_or_failure_mode,
    'DS.R33': personal_data_table_has_mark, 'DS.R34': column_personal_class_matches_attribute, 'DS.R35': ids_are_unique,
    'DS.R36': other_cites_resolve, 'DS.R37': fk_alias_matches_key_aliases, 'DS.R38': built_tables_match_inventory,
    'DS.R39': money_column_has_suffix,
})


def evaluate(model, up, inputs=None):
    """{rule ID: [(owner record ID or None, evidence text)] or NotRun}. A rule that raises on bad data fails itself."""
    opts = inputs if isinstance(inputs, CheckInputs) else CheckInputs()
    x, out = Ctx(model, up, opts), collections.OrderedDict()
    for rid in opts.rules or RULES:
        try:
            out[rid] = [(None if o is None else str(o), t) for o, t in CHECKS[rid](x)]
        except NotRun as e:
            out[rid] = e
        except Exception as e:  # noqa: BLE001 - a rule that cannot read the file fails, it is never skipped.
            out[rid] = [(None, f'the rule could not read the file: {type(e).__name__}: {e}')]
    return out
