"""Audit check rules API.R25..API.R45 and rule evaluator for prd:api-design."""
import collections
import types

from api_export import markdown_ids, ref_problems
from api_rules_core import (
    CheckInputs, Ctx, auth_operation_returns_401, auth_operation_returns_403,
    auth_schemes_are_declared, collection_read_is_paginated, compare, create_answers_201,
    errors_are_listed, exclusion_holds_no_service_flow, flow_maps_to_operation,
    internal_flow_cites_interface, method_and_path_are_unique, openapi_matches_json,
    openapi_validates, operation_cites_flow, operation_cites_use_case,
    operation_id_is_camel_case, operation_id_is_unique, path_parameters_are_declared,
    paths_match_no_common_url, r_s1, r_s1_root, response_names_fields,
    service_use_case_has_operation, static_depth_is_bounded, success_status_follows_method,
    unclassed, use_case_is_cited_by_flow, write_has_request_fields,
)
from api_upstream import (
    BODY, NotRun, PERSONAL, UPSTREAM, UcRef, WRITES,
    dct, id_key, lst, strs, uc_key,
)


def resource_is_a_class(x):
    out = []
    for o in x.ops:
        c = x.up.classes.get(o.get('resource'))
        if not c or not (strs(c.get('records')) or strs(c.get('built_tables'))):
            out.append(x.name(o))
    return out


def class_is_reached_by_operation(x):
    blocked = unclassed(x)
    if blocked:
        return blocked
    reached = {f for o in x.ops for f in x.trace(o, 'flows')}
    out = []
    for cid, c in x.up.classes.items():
        fl = dct(c.get('flows'))
        service = [f for f in strs(fl.get('writes')) + strs(fl.get('reads')) if x.flow_class(f) in ('request', 'read')]
        if service and not set(service) & reached:
            out.append(cid)
    return out


def get_hides_personal_data(x):
    out = []
    for o in x.ops:
        if o.get('method') != 'GET' or not any(x.is_agent(c) for c in lst(o.get('callers'))):
            continue
        fields = x.response_fields(o)
        if fields is None or any(dct(x.up.attributes.get(f.get('attribute'), (None, {}))[1]).get('pii_class') in PERSONAL for f in fields):
            out.append(x.name(o))
    return out


def outbound_flow_hides_personal_data(x):
    return [x.name(o) for o in x.ops
            if any(x.is_agent(x.up.flows.get(f, {}).get('sink')) and x.up.flows.get(f, {}).get('pii_class') in PERSONAL
                   for f in x.trace(o, 'flows'))]


def get_writes_no_record(x):
    return [x.name(o) for o in x.ops
            if o.get('method') == 'GET' and any(strs(x.up.flows.get(f, {}).get('_notes', {}).get('writes')) for f in x.trace(o, 'flows'))]


def built_operation_has_route(x):
    built = [o for o in x.ops if str(o.get('status', '')).startswith('built')]
    if not built:
        return []
    if x.built is None:
        return NotRun(f"no --built-handlers input, and {len(built)} operations are marked built")
    routes = {r['command']: r for r in x.built}
    uses = collections.Counter(o.get('built_command') for o in built)
    out = []
    for o in built:
        r = routes.get(o.get('built_command'))
        if r is None or uses[o.get('built_command')] > 1 or r['method'] != o.get('method') or r['path'] != o.get('path'):
            out.append(x.name(o))
    return out


def interface_is_cited(x):
    served = {i for o in x.ops for i in x.trace(o, 'n2_interfaces')}
    named = {dct(n).get('interface') for n in lst(x.doc.get('non_api_interfaces'))
             if dct(n).get('transport') and dct(n).get('reason')}
    return [i for i in list(x.up.interfaces) + list(x.up.externals) if i not in served and i not in named]


def operation_cites_interface(x):
    out = []
    for o in x.ops:
        if x.trace(o, 'n2_interfaces'):
            continue
        fl = x.trace(o, 'flows')
        if not o.get('no_interface_reason') or x.up.interfaces_of(fl) or x.up.ledger_cells(fl):
            out.append(x.name(o))
    return out


def use_case_cite_exists(x):
    known = {k for k in x.up.use_cases if isinstance(k, UcRef) and k.kind == 'uc'}
    known |= {uc_key(u) for u in x.up.use_cases.values()} - {None}
    return [x.name(o) for o in x.ops if any(uc_key(u) not in known for u in x.trace(o, 'use_cases'))]


def flow_cite_exists(x):
    return [x.name(o) for o in x.ops if any(f not in x.up.flows for f in x.trace(o, 'flows'))]


def _bad_stage_cite(up, c):
    return 'stage' in c and (c.get('stage') not in UPSTREAM or c.get('id') not in up.ids(c.get('stage')))


def _op_has_bad_cite(x, o, fm):
    up = x.up
    return (o.get('resource') is not None and o.get('resource') not in up.classes) \
        or any(g not in up.functions for g in x.trace(o, 'functions')) \
        or any(i not in up.ids('interface-matrix') for i in x.trace(o, 'n2_interfaces')) \
        or any(c not in up.class_ops for c in x.trace(o, 'class_operations')) \
        or any(f not in fm for f in x.trace(o, 'failure_modes')) \
        or any(_bad_stage_cite(up, dct(c)) for c in lst(o.get('transport_sources')))


def other_cites_exist(x):
    up, fm = x.up, x.up.ids('fmea')
    out = [x.name(o) for o in x.ops if _op_has_bad_cite(x, o, fm)]
    out += [x.name(e) for e in lst(x.doc.get('errors')) if isinstance(e, dict) and any(f not in fm for f in strs(e.get('failure_modes')))]
    for owner, c in x.cites():
        if owner != 'service' and not str(owner).startswith('API.') and _bad_stage_cite(up, c) and owner not in out:
            out.append(owner)
    if any(_bad_stage_cite(up, c) for owner, c in x.cites() if owner == 'service'):
        out.append('service')
    out += [x.name(n) for n in lst(x.doc.get('non_api_interfaces')) if dct(n).get('interface') not in up.ids('interface-matrix')]
    out += [x.name(a) for key in ('adapter_calls', 'exclusions') for a in lst(x.doc.get(key)) if dct(a).get('flow') not in up.flows]
    return out


def field_ok(x, f):
    a, s = f.get('attribute'), f.get('association')
    if a is not None:
        return a in x.up.attributes
    if s is not None:
        return s in x.up.associations
    return bool(f.get('transport'))


def field_cites_class_model(x):
    out = []
    for o in x.ops:
        req, inline = x.request_fields(o), []
        for r in lst(o.get('responses')):
            r = dct(r)
            if isinstance(r.get('fields'), list):
                inline += [f for f in r['fields'] if isinstance(f, dict)]
            elif r.get('status') != 204 and not isinstance(r.get('schema'), str):
                inline = None
                break
        if req is None or inline is None or any(not field_ok(x, f) for f in req + inline):
            out.append(x.name(o))
    return out + [x.name(s) for s in x.schemas.values() if any(not field_ok(x, dct(f)) for f in lst(s.get('fields')))]


def error_is_returned(x):
    used = {e for o in x.ops for e in strs(o.get('errors'))}
    return [e for e in x.errors if e not in used]


def write_states_idempotency(x):
    out = []
    for o in x.ops:
        if o.get('method') not in WRITES:
            continue
        i = o.get('idempotency')
        names = {dct(f).get('name') for f in lst(dct(o.get('request')).get('fields'))}
        ok = isinstance(i, dict) and (
            (i.get('kind') in ('key', 'natural_key') and strs(i.get('fields'))
             and (o.get('method') not in BODY or set(strs(i.get('fields'))) <= names))
            or (i.get('kind') == 'none' and bool(i.get('reason'))))
        if not ok:
            out.append(x.name(o))
    return out


def no_names(x):
    return None if isinstance(x.doc.get('resource_names'), dict) else NotRun('the file holds no resource_names map')


def classes_share_no_resource_word(x):
    if no_names(x):
        return no_names(x)
    by = collections.defaultdict(list)
    for cid, w in x.res_names.items():
        by[w].append(cid)
    return [f"{w}: {', '.join(sorted(cs, key=id_key))}" for w, cs in by.items() if len(cs) > 1]


def operation_uses_resource_word(x):
    if no_names(x):
        return no_names(x)
    out = []
    tenant = [s for s in str(x.paths_rule.get('tenant_prefix', '')).split('/') if s]
    for o in x.ops:
        if x.is_hook(o.get('path')):
            continue
        segs, word = x.segments(o.get('path')), x.res_names.get(o.get('resource'))
        if tenant and segs[:len(tenant)] == tenant and len(segs) > len(tenant) and word != tenant[0]:
            segs = segs[len(tenant):]
        static = [s for s in segs if not s.startswith('{')]
        if not word or not static or static[0] != word:
            out.append(x.name(o))
    return out


def markdown_matches_json(x):
    if x.markdown is None:
        return NotRun('no --markdown input, so the markdown is not compared')
    ids = markdown_ids(x.markdown)
    out = compare([x.name(o) for o in x.ops], ids['operations'], (str, 'the markdown'))
    out += compare([s.get('id') for s in x.schemas.values()], ids['schemas'], (str, 'the markdown'))
    return out + compare(list(x.errors), ids['errors'], (str, 'the markdown'))


def openapi_refs_resolve(x):
    if x.openapi is None:
        return NotRun('no --openapi input, so its references are not resolved')
    return ref_problems(x.openapi)


def transport_has_source(x):
    out = []
    for o in x.ops:
        has, src = bool(o.get('transport')), bool(lst(o.get('transport_sources')))
        if not ((has and src) or (not has and 'transport' in strs(o.get('estimate')))):
            out.append(x.name(o))
    return out


def tooling_cite_resolves(x):
    tooled = [(owner, c) for owner, c in x.cites() if c.get('input') == 'tooling']
    if not tooled:
        return []
    if x.tooling is None:
        return NotRun('no --tooling input, cited by ' + ', '.join(sorted({str(o) for o, _ in tooled})))
    out = []
    for owner, c in tooled:
        if str(c.get('id')) not in x.tooling and owner not in out:
            out.append(owner)
    return out


def error_and_auth_cite_source(x):
    out = [x.name(e) for e in lst(x.doc.get('errors'))
           if isinstance(e, dict) and not strs(e.get('failure_modes')) and not lst(e.get('sources')) and 'cite' not in strs(e.get('estimate'))]
    return out + [x.name(a) for a in lst(x.doc.get('auth_schemes'))
                  if isinstance(a, dict) and not lst(a.get('sources')) and 'cite' not in strs(a.get('estimate'))]


CHECKS = types.MappingProxyType({
    'API.S1': r_s1, 'API.S1.root': r_s1_root,
    'API.R1': operation_cites_use_case, 'API.R2': operation_cites_flow, 'API.R3': internal_flow_cites_interface,
    'API.R4': service_use_case_has_operation, 'API.R5': use_case_is_cited_by_flow, 'API.R6': flow_maps_to_operation,
    'API.R7': exclusion_holds_no_service_flow, 'API.R8': operation_id_is_camel_case, 'API.R9': operation_id_is_unique,
    'API.R10': method_and_path_are_unique, 'API.R11': paths_match_no_common_url, 'API.R12': path_parameters_are_declared,
    'API.R13': write_has_request_fields, 'API.R14': response_names_fields, 'API.R15': success_status_follows_method,
    'API.R16': create_answers_201, 'API.R17': errors_are_listed, 'API.R18': auth_operation_returns_401,
    'API.R19': auth_operation_returns_403, 'API.R20': auth_schemes_are_declared, 'API.R21': collection_read_is_paginated,
    'API.R22': static_depth_is_bounded, 'API.R23': openapi_validates, 'API.R24': openapi_matches_json,
    'API.R25': resource_is_a_class, 'API.R26': class_is_reached_by_operation, 'API.R27': get_hides_personal_data,
    'API.R28': outbound_flow_hides_personal_data, 'API.R29': get_writes_no_record, 'API.R30': built_operation_has_route,
    'API.R31': interface_is_cited, 'API.R32': operation_cites_interface, 'API.R33': use_case_cite_exists,
    'API.R34': flow_cite_exists, 'API.R35': other_cites_exist, 'API.R36': field_cites_class_model,
    'API.R37': error_is_returned, 'API.R38': write_states_idempotency, 'API.R39': classes_share_no_resource_word,
    'API.R40': operation_uses_resource_word, 'API.R41': markdown_matches_json, 'API.R42': openapi_refs_resolve,
    'API.R43': transport_has_source, 'API.R44': tooling_cite_resolves, 'API.R45': error_and_auth_cite_source,
})


def evaluate(doc, up, inputs=None):
    """{rule ID: failing evidence or NotRun} for every rule. A rule that cannot read the file fails itself."""
    opts = inputs if isinstance(inputs, CheckInputs) else CheckInputs()
    x, out = Ctx(doc, up, opts), collections.OrderedDict()
    for rid, fn in CHECKS.items():
        if opts.rules and rid not in opts.rules:
            continue
        try:
            out[rid] = fn(x)
        except Exception as e:  # noqa: BLE001 - a malformed record fails the rule that reads it, the others still run
            out[rid] = [f'the rule cannot read the file: {e.__class__.__name__}: {e}']
    return out
