"""Core check context and rules API.S1, API.R1..API.R24 for prd:api-design."""
import collections
from dataclasses import dataclass
import re
from typing import Any

from api_export import oas_problems, schema_items
from api_upstream import (
    BODY, LISTS, NotRun, PARAM, SUCCESS, UcRef,
    dct, is_process, lst, read_built, strs, tooling_ids, uc_item_key, uc_key,
)


@dataclass(frozen=True)
class CheckInputs:
    openapi: Any = None
    markdown: Any = None
    built: Any = None
    tooling: Any = None
    rules: Any = None


class Ctx:
    """The design, its upstream and its project inputs, read once for every rule."""

    def __init__(self, doc, up, inputs=None):
        opts = inputs if isinstance(inputs, CheckInputs) else CheckInputs()
        self.doc, self.up, self.openapi, self.markdown, self.tooling_raw = doc, up, opts.openapi, opts.markdown, opts.tooling
        self.built = read_built(opts.built) if opts.built is not None else None
        self.tooling = tooling_ids(opts.tooling) if opts.tooling is not None else None
        self.ops = [o for o in lst(doc.get('operations')) if isinstance(o, dict)]
        self._names = {
            id(rec): (rec['id'] if isinstance(rec.get('id'), str) else f'{key}/{i}')
            for key in LISTS for i, rec in enumerate(lst(doc.get(key))) if isinstance(rec, dict)
        }
        self.schemas = {s.get('name'): s for s in lst(doc.get('schemas')) if isinstance(s, dict)}
        self.errors = {e.get('id'): e for e in lst(doc.get('errors')) if isinstance(e, dict)}
        self.schemes = {a.get('id') for a in lst(doc.get('auth_schemes')) if isinstance(a, dict)}
        svc = dct(doc.get('service'))
        self.process, self.people = svc.get('process'), set(strs(doc.get('people')))
        self.base = doc.get('base_path') if isinstance(doc.get('base_path'), str) else ''
        self.paths_rule, self.res_names = dct(doc.get('paths')), dct(doc.get('resource_names'))

    def name(self, rec):
        """The ID of a record, or its place in the file when it holds none."""
        return self._names.get(id(rec), str(dct(rec).get('id')))

    def trace(self, o, key):
        return strs(dct(o.get('trace')).get(key))

    def flow_class(self, fid):
        return self.up.flow_class(fid, self.process, self.people)

    def is_agent(self, x):
        return is_process(x) and x != self.process

    def response_fields(self, o):
        """The fields of every answer body of the operation, or None when a body is in a shape this stage cannot read."""
        out = []
        for r in lst(o.get('responses')):
            r = dct(r)
            if r.get('status') == 204:
                continue
            if isinstance(r.get('schema'), str):
                out += [f for f in lst(dct(self.schemas.get(r['schema'])).get('fields')) if isinstance(f, dict)]
            elif isinstance(r.get('fields'), list):
                out += [f for f in r['fields'] if isinstance(f, dict)]
            elif r.get('schema') is not None or 'fields' not in r:
                return None
        return out

    def request_fields(self, o):
        """The request fields, an empty list for no request, or None when the request is in a shape this stage cannot read."""
        req = o.get('request')
        if req is None:
            return []
        fields = dct(req).get('fields')
        return [f for f in fields if isinstance(f, dict)] if isinstance(fields, list) else None

    def statuses(self, o):
        return [dct(r).get('status') for r in lst(o.get('responses'))]

    def error_statuses(self, o):
        return {dct(self.errors.get(e)).get('http_status') for e in strs(o.get('errors'))}

    def segments(self, path):
        p = str(path)
        if self.base and p.startswith(self.base + '/'):
            p = p[len(self.base):]
        elif self.base and p == self.base:
            p = ''
        return [s for s in p.split('/') if s]

    def is_hook(self, path):
        hp = self.paths_rule.get('hook_prefix')
        return isinstance(hp, str) and bool(hp) and (str(path) == hp or str(path).startswith(hp + '/'))

    def cites(self):
        """(owner, cite) of every upstream and tooling cite of the file outside the operation trace."""
        out = [('service', c) for c in lst(dct(dct(self.doc.get('service')).get('transport')).get('sources'))]
        for a in lst(self.doc.get('auth_schemes')):
            out += [(self.name(a), c) for c in lst(dct(a).get('sources'))]
        for e in lst(self.doc.get('errors')):
            out += [(self.name(e), c) for c in lst(dct(e).get('sources'))]
        for o in self.ops:
            out += [(o.get('id'), c) for c in lst(o.get('transport_sources'))]
        return [(owner, dct(c)) for owner, c in out]


def r_s1(x):
    return [t for owner, t in schema_items(x.doc) if owner != '/']


def r_s1_root(x):
    return [t for owner, t in schema_items(x.doc) if owner == '/']


def operation_cites_use_case(x):
    return [x.name(o) for o in x.ops if not x.trace(o, 'use_cases')]


def operation_cites_flow(x):
    return [x.name(o) for o in x.ops if not x.trace(o, 'flows')]


def internal_flow_cites_interface(x):
    out = []
    for o in x.ops:
        agent = [f for f in x.trace(o, 'flows') if f in x.up.flows
                 and (x.is_agent(x.up.flows[f].get('source')) or x.is_agent(x.up.flows[f].get('sink')))]
        if agent and not any(i.startswith('IF-') for i in x.trace(o, 'n2_interfaces')):
            out.append(x.name(o))
    return out


def use_case_flows(x):
    by = collections.defaultdict(list)
    for fid, e in x.up.flows.items():
        for u in lst(e['_notes'].get('use_cases')):
            ref = uc_key(u)
            if ref is not None:
                by[ref].append(fid)
    return by


def unclassed(x):
    if not isinstance(x.doc.get('people'), list) or not isinstance(x.process, str):
        return NotRun('the file holds no people list or service process, so the flows of the service cannot be classed')
    return None


def no_use_cases(x):
    return NotRun('the use-cases copy names no use case') if not x.up.use_cases else None


def service_use_case_has_operation(x):
    blocked = unclassed(x) or no_use_cases(x)
    if blocked:
        return blocked
    by = use_case_flows(x)
    cited = {uc_key(u) for o in x.ops for u in x.trace(o, 'use_cases')} - {None}
    return [uid for n, uid in sorted(x.up.use_cases.items(), key=uc_item_key)
            if any(x.flow_class(f) in ('request', 'read') for f in by.get(n, [])) and n not in cited]


def use_case_is_cited_by_flow(x):
    blocked = no_use_cases(x)
    if blocked:
        return blocked
    by = use_case_flows(x)
    return [uid for n, uid in sorted(x.up.use_cases.items(), key=uc_item_key) if not by.get(n)]


def flow_maps_to_operation(x):
    mapped = {f for o in x.ops for f in x.trace(o, 'flows')}
    mapped |= {dct(a).get('flow') for a in lst(x.doc.get('adapter_calls'))} | {dct(a).get('flow') for a in lst(x.doc.get('exclusions'))}
    return [f for f in x.up.flows if f not in mapped]


def exclusion_holds_no_service_flow(x):
    blocked = unclassed(x)
    if blocked:
        return blocked
    return [x.name(e) for e in lst(x.doc.get('exclusions')) if x.flow_class(dct(e).get('flow')) in ('request', 'read')]


def operation_id_is_camel_case(x):
    return [x.name(o) for o in x.ops if not re.fullmatch(r'[a-z][A-Za-z0-9]*', str(o.get('operation_id')))]


def operation_id_is_unique(x):
    c = collections.Counter(str(o.get('operation_id')) for o in x.ops)
    return [i for i, n in c.items() if n > 1]


def method_and_path_are_unique(x):
    c, first = collections.Counter(), {}
    for o in x.ops:
        k = (o.get('method'), PARAM.sub('{}', str(o.get('path'))))
        c[k] += 1
        first.setdefault(k, o.get('path'))
    return [f'{k[0]} {first[k]}' for k, n in c.items() if n > 1]


def paths_match_no_common_url(x):
    out, by = [], collections.defaultdict(list)
    for o in x.ops:
        by[o.get('method')].append(str(o.get('path')))
    for m, paths in by.items():
        for i, a in enumerate(paths):
            for b in paths[i + 1:]:
                sa, sb = a.split('/'), b.split('/')
                if len(sa) == len(sb) and all(p == q or p.startswith('{') or q.startswith('{') for p, q in zip(sa, sb)) \
                        and any(p.startswith('{') != q.startswith('{') for p, q in zip(sa, sb)):
                    out.append(f'{m} {a} and {b}')
    return out


def path_parameters_are_declared(x):
    out = []
    for o in x.ops:
        params = [dct(p) for p in lst(o.get('path_params'))]
        if set(PARAM.findall(str(o.get('path')))) != {p.get('name') for p in params} or any(not p.get('type') for p in params):
            out.append(x.name(o))
    return out


def write_has_request_fields(x):
    return [x.name(o) for o in x.ops if o.get('method') in BODY and not lst(dct(o.get('request')).get('fields'))]


def response_names_fields(x):
    out = []
    for o in x.ops:
        rs = [dct(r) for r in lst(o.get('responses'))]
        ok = bool(rs)
        for r in rs:
            if r.get('status') == 204:
                ok = ok and bool(r.get('reason'))
            elif isinstance(r.get('schema'), str):
                ok = ok and bool(lst(dct(x.schemas.get(r['schema'])).get('fields')))
            else:
                ok = ok and bool(lst(r.get('fields')))
        if not ok:
            out.append(x.name(o))
    return out


def success_status_follows_method(x):
    return [x.name(o) for o in x.ops
            if not {s for s in x.statuses(o) if isinstance(s, int) and 200 <= s < 300} & SUCCESS.get(o.get('method'), frozenset())]


def create_answers_201(x):
    return [x.name(o) for o in x.ops if o.get('kind') == 'create' and 201 not in x.statuses(o)]


def errors_are_listed(x):
    return [x.name(o) for o in x.ops if any(e not in x.errors for e in lst(o.get('errors')))]


def auth_operation_returns_401(x):
    return [x.name(o) for o in x.ops if lst(o.get('auth')) and 401 not in x.error_statuses(o)]


def auth_operation_returns_403(x):
    return [x.name(o) for o in x.ops if lst(o.get('auth')) and 403 not in x.error_statuses(o)]


def auth_schemes_are_declared(x):
    return [x.name(o) for o in x.ops
            if (not lst(o.get('auth')) and not o.get('auth_reason')) or any(a not in x.schemes for a in lst(o.get('auth')))]


def is_collection(x, o):
    if o.get('method') != 'GET':
        return False
    return any(dct(r).get('list') for r in lst(o.get('responses'))) or not PARAM.search(str(o.get('path')))


def collection_read_is_paginated(x):
    out = []
    for o in x.ops:
        if not is_collection(x, o):
            continue
        p = o.get('pagination')
        ok = isinstance(p, dict) and ((p.get('kind') == 'cursor' and strs(p.get('params'))) or (p.get('kind') == 'bounded' and p.get('reason')))
        if not ok:
            out.append(x.name(o))
    return out


def static_depth_is_bounded(x):
    limit = x.doc.get('max_static_depth')
    if not isinstance(limit, int) or isinstance(limit, bool):
        return NotRun('the file holds no max_static_depth number')
    return [x.name(o) for o in x.ops if len([s for s in x.segments(o.get('path')) if not s.startswith('{')]) > limit]


def openapi_validates(x):
    if x.openapi is None:
        return NotRun('no --openapi input, so the OpenAPI file is not validated')
    return oas_problems(x.openapi)


def compare(json_items, file_items, fmt_where):
    what, where = fmt_where
    a, b = collections.Counter(json_items), collections.Counter(file_items)
    return [f'{what(k)} is in the JSON {a[k]} times and in {where} {b[k]} times'
            for k in sorted(set(a) | set(b), key=str) if a[k] != b[k]]


def openapi_matches_json(x):
    if x.openapi is None:
        return NotRun('no --openapi input, so its operations are not compared')
    oas = dct(x.openapi)
    out = compare([(o.get('method'), o.get('path')) for o in x.ops],
                  [(str(m).upper(), p) for p, item in dct(oas.get('paths')).items() for m in dct(item)
                   if str(m).lower() in ('get', 'put', 'post', 'delete', 'patch', 'options', 'head', 'trace')],
                  (lambda k: f'{k[0]} {k[1]}', 'the OpenAPI file'))
    comps = dct(oas.get('components'))
    out += compare(list(x.schemas), list(dct(comps.get('schemas'))), (lambda k: f'schema {k}', 'the OpenAPI file'))
    out += compare([e.get('code') for e in x.errors.values()], list(dct(comps.get('responses'))), (lambda k: f'error {k}', 'the OpenAPI file'))
    return out


__all__ = (
    'CheckInputs', 'Ctx', 'UcRef', 'auth_operation_returns_401', 'auth_operation_returns_403',
    'auth_schemes_are_declared', 'collection_read_is_paginated', 'compare', 'create_answers_201',
    'errors_are_listed', 'exclusion_holds_no_service_flow', 'flow_maps_to_operation',
    'internal_flow_cites_interface', 'is_collection', 'method_and_path_are_unique', 'no_use_cases',
    'openapi_matches_json', 'openapi_validates', 'operation_cites_flow', 'operation_cites_use_case',
    'operation_id_is_camel_case', 'operation_id_is_unique', 'path_parameters_are_declared',
    'paths_match_no_common_url', 'r_s1', 'r_s1_root', 'response_names_fields',
    'service_use_case_has_operation', 'static_depth_is_bounded', 'success_status_follows_method',
    'unclassed', 'use_case_flows', 'use_case_is_cited_by_flow', 'write_has_request_fields',
)
