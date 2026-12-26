"""Build the api-design-v1 JSON document from a spec, nine upstream copies, and project inputs."""
import collections
import copy
from dataclasses import dataclass
import json
import re
from typing import Any

from api_export import oas_problems, openapi_doc, schema_problems
from api_rules_core import Ctx, method_and_path_are_unique
from api_upstream import (
    BODY, BuildError, DOC_SCHEMA, DOMAIN, FLOW_TYPES, PARAM, REF, SC, SPEC_SCHEMA,
    UPSTREAM, WHEN_KEYS, WRITES, camel, dct, id_key, is_process, lst, pascal,
    read_built, slug, stamp_now, strs, uc_key, uc_sort,
)


@dataclass(frozen=True)
class BuildOptions:
    built: Any = None
    tooling: Any = None
    stamp: Any = None


def _when_holds(k, v, o_payload):
    o, payload = o_payload
    checks = {
        'methods': lambda: o['method'] in v,
        'auth': lambda: bool(o['auth']) == bool(v),
        'path_param': lambda: bool(PARAM.search(o['path'])) == bool(v),
        'callers': lambda: any((is_process(c) and v == 'process') or (not is_process(c) and v == 'external') for c in o['callers']),
        'classes': lambda: o['resource'] in v,
        'payloads': lambda: payload in v,
    }
    return checks[k]() if k in checks else True


def applies(when, o, payload):
    """True when the error's when rule holds for the operation. Every key present must hold."""
    return all(_when_holds(k, v, (o, payload)) for k, v in when.items())


def type_of_attribute(up, a):
    t = str(a.get('domain_type', ''))
    if t.startswith('Enum:'):
        out = {'type': 'string', 'enum': strs(dct(up.enums.get(t[5:])).get('values'))}
    elif t.startswith('VO:'):
        out = {'type': 'object'}
    elif t in DOMAIN:
        jt, fmt = DOMAIN[t]
        out = {'type': jt, **({'format': fmt} if fmt else {})}
    else:
        out = {'type': None, 'estimate': ['type']}
    if a.get('multiplicity') in ('1..*', '*', '0..*'):
        out['array'] = True
    return out


def type_of_flow_field(x):
    t = str(x.get('type', ''))
    if REF.match(t):
        return {'type': 'string'}
    if t in FLOW_TYPES:
        jt, fmt = FLOW_TYPES[t]
        return {'type': jt, **({'format': fmt} if fmt else {})}
    return {'type': None, 'estimate': ['type']}


def make_field(name, required_flag, meta=None):
    info = meta or {}
    typed = info.get('typed') or {'type': 'string'}
    f = {'name': name, 'type': typed.get('type')}
    for k in ('format', 'enum', 'array'):
        if k in typed:
            f[k] = typed[k]
    f.update({
        'required': bool(required_flag), 'attribute': info.get('attribute'), 'association': info.get('association'),
        'flow_fields': list(info.get('flow_fields', ())), 'transport': info.get('transport'),
    })
    if typed.get('estimate'):
        f['estimate'] = list(typed['estimate'])
    return f


def flow_fields(up, flows, classes):
    """One field per payload field name of the flows."""
    out = collections.OrderedDict()
    for fid in flows:
        for x in up.fields(fid):
            name = x['name']
            attr = next((a for c in classes for a in lst(up.classes.get(c, {}).get('attributes'))
                         if isinstance(a, dict) and a.get('name') == name and fid in strs(a.get('de_ids'))), None)
            assoc = (up.assoc_by_field.get(f'{fid}#{name}') or [None])[0]
            if name not in out:
                typed = type_of_attribute(up, attr) if attr else type_of_flow_field(x)
                out[name] = make_field(name, not x.get('optional'), {'attribute': attr['id'] if attr else None, 'association': assoc, 'typed': typed})
            f = out[name]
            f['flow_fields'].append(f'{fid}#{name}')
            f['required'] = f['required'] and not x.get('optional')
            f['attribute'] = f['attribute'] or (attr['id'] if attr else None)
            f['association'] = f['association'] or assoc
    for f in out.values():
        if len(f['flow_fields']) < len(flows):
            f['required'] = False
    return list(out.values())


def _classify_flow(up, fid, ctx):
    classes_on, svc, people, op_src = ctx
    e, kind = up.flows[fid], up.flow_class(fid, svc.get('process'), people)
    src, sink, pay = e.get('source'), e.get('sink'), up.payload(fid)
    if kind == 'request':
        cs = classes_on(fid, 'writes') or classes_on(fid, 'reads')
        if cs:
            hook = str(src).startswith('EXT.') and src not in people
            return 'group', (('POST', cs[0], pay, hook, src == op_src), fid)
        return 'exclusion', (fid, 'request', 'It names no record it reads or writes, so no class is its resource.')
    if kind == 'read':
        cs = classes_on(fid, 'reads')
        if cs:
            return 'group', (('GET', cs[0], pay, False, sink == op_src), fid)
        return 'exclusion', (fid, 'read', 'It names no record it reads, so no class is its resource.')
    if kind == 'adapter':
        return 'adapter', {'flow': fid, 'to': sink, 'payload': pay or None, 'classes': classes_on(fid, 'writes'),
                           'reason': f"{svc.get('name')} calls an outside system. An adapter call is not an operation of this API."}
    return 'exclusion', (fid, 'outside', f'{src} to {sink} does not pass {svc.get("name")}.')


def group_flows(up, classes_on, spec):
    """Classify the flows and group them, one group per method, class, payload shape, hook and operator."""
    svc = dct(spec.get('service'))
    ctx = (classes_on, svc, set(strs(spec.get('people'))), dct(spec.get('paths')).get('operator_source'))
    groups, adapters, exclusions = collections.OrderedDict(), [], []
    for fid in sorted(up.flows, key=id_key):
        tag, item = _classify_flow(up, fid, ctx)
        if tag == 'group':
            groups.setdefault(item[0], []).append(item[1])
        elif tag == 'adapter':
            adapters.append(item)
        else:
            exclusions.append(item)
    return groups, adapters, exclusions


def check_spec_types(spec):
    """Raises BadInput for a spec that is not an object or holds a field of a type the build reads as text or as a record."""
    if not isinstance(spec, dict):
        raise SC.BadInput('the --spec file must be a JSON object')
    for section, key in (('service', 'base_path'), ('paths', 'hook_prefix'), ('paths', 'tenant_prefix')):
        value = dct(spec.get(section)).get(key, '')
        if not isinstance(value, str):
            raise SC.BadInput(f'--spec {section}.{key} must be a string, got {json.dumps(value)}')
    for key in ('errors', 'auth_schemes'):
        for i, entry in enumerate(lst(spec.get(key))):
            if not isinstance(entry, dict):
                raise SC.BadInput(f'--spec {key} entry {i} must be an object')


class _Builder:
    def __init__(self, spec, up, opts):
        check_spec_types(spec)
        if spec.get('_schema') != SPEC_SCHEMA:
            raise BuildError('API.S1', f'the spec _schema is not {SPEC_SCHEMA}')
        self.spec, self.up, self.built, self.tooling = spec, up, opts.built, opts.tooling
        self.stamp = opts.stamp or stamp_now()
        self._load_config()
        self._validate_errors_when()
        self.schemas, self.used, self.ops = collections.OrderedDict(), set(), []

    def _load_config(self):
        s = self.spec
        self.svc = dct(s.get('service'))
        self.process, self.base = self.svc.get('process'), self.svc.get('base_path', '')
        self.paths_rule = {k: v for k, v in dct(s.get('paths')).items() if not k.startswith('_')}
        self.hook_prefix, self.tenant = self.paths_rule.get('hook_prefix', ''), self.paths_rule.get('tenant_prefix', '').strip('/')
        self.res_names = {k: v for k, v in dct(s.get('resource_names')).items() if not k.startswith('_')}
        self.schemes = lst(s.get('auth_schemes'))
        self.scheme_ids, self.auth_map = {a.get('id') for a in self.schemes}, dct(s.get('auth_by_source'))
        self.idem_default, self.idem_by_flow = dct(s.get('idempotency')), dct(s.get('idempotency_by_flow'))
        self.page = dct(s.get('pagination'))
        self.page_params = [p for p in lst(self.page.get('params')) if isinstance(p, dict)]
        self.update_words = [w.lower() for w in strs(s.get('update_words'))]
        self._load_route_and_transport_config(s)

    def _load_route_and_transport_config(self, s):
        self.overrides = {k: v for k, v in dct(s.get('path_overrides')).items() if not k.startswith('_')}
        self.reasons = {k: v for k, v in dct(s.get('no_interface_reasons')).items() if not k.startswith('_')}
        self.built_match = {k: v for k, v in dct(s.get('built_match')).items() if not k.startswith('_')}
        self.built_routes = {k: v for k, v in dct(s.get('built_routes')).items() if not k.startswith('_')}
        self.routes = read_built(self.built) if self.built is not None else []
        self.transport = dct(self.svc.get('transport'))
        self.t_sources = [x for x in lst(self.transport.get('sources')) if isinstance(x, dict)]
        self.t_value = self.transport.get('value') if self.t_sources else None
        self.err_schema, self.row_id = dct(s.get('error_schema')), dct(s.get('row_id'))
        self.built_class_of_flow = {fid: self.built_routes[cmd] for cmd, fid in self.built_match.items() if fid and self.built_routes.get(cmd)}

    def _validate_errors_when(self):
        for e in lst(self.spec.get('errors')):
            bad = [k for k in dct(e.get('when')) if k not in WHEN_KEYS]
            if bad:
                raise BuildError('API.S1', f"{e.get('id')} when names {', '.join(bad)}, which is not one of {', '.join(WHEN_KEYS)}")

    def _auth_of(self, src):
        a = self.auth_map.get(src) or (self.auth_map.get('P.*') if is_process(src) else self.auth_map.get('EXT.*'))
        if a and a not in self.scheme_ids:
            raise BuildError('API.R20', f'auth_by_source gives {src} the scheme {a}, which auth_schemes lacks')
        return a

    def _ordered(self, fid, out):
        picks = [self.built_class_of_flow.get(fid)] + [self.up.op_of_fn[g][0] for g in self.up.fn_by_flow.get(fid, []) if g in self.up.op_of_fn]
        for pick in picks:
            if pick in out:
                return [pick] + [c for c in out if c != pick]
        return out

    def _classes_on(self, fid, side):
        recs = strs(self.up.flows.get(fid, {}).get('_notes', {}).get(side))
        out = []
        for r in recs:
            for cid, c in self.up.classes.items():
                if fid in strs(dct(c.get('flows')).get(side)) and r in strs(c.get('records')) and cid not in out:
                    out.append(cid)
        out += [cid for cid, c in self.up.classes.items() if fid in strs(dct(c.get('flows')).get(side)) and cid not in out]
        return self._ordered(fid, out) if side == 'writes' else out

    def _resource_word(self, cid):
        if cid not in self.res_names:
            raise BuildError('API.R40', f'{cid} is the resource of an operation and has no word in resource_names')
        return self.res_names[cid]

    def _class_schema(self, cid):
        c = self.up.classes[cid]
        if cid not in self.schemas:
            fs = [make_field(self.row_id['name'], True, {'transport': self.row_id.get('reason')})] if self.row_id.get('name') else []
            for a in lst(c.get('attributes')):
                if isinstance(a, dict):
                    fs.append(make_field(a.get('name'), a.get('required', True), {'attribute': a.get('id'), 'typed': type_of_attribute(self.up, a)}))
            self.schemas[cid] = {'name': pascal(c.get('name') or cid), 'class': cid, 'description': c.get('definition') or '', 'fields': fs}
        return self.schemas[cid]['name']

    def _mk_path(self, key, src):
        method, cid, pay, hook, operator = key
        res = self._resource_word(cid)
        if hook:
            return f"{self.hook_prefix}/{slug(self.up.names.get(src, src))}/{slug(pay)}"
        start = f'{self.base}/{self.tenant}' if operator and self.tenant else self.base
        p0 = start if operator and self.tenant and self.tenant.split('/')[0] == res else f'{start}/{res}'
        if (method, p0) not in self.used:
            return p0
        sub = slug(pay)
        for w in res.split('-'):
            sub = re.sub(rf"(^|-){re.escape(w.rstrip('s'))}s?(-|$)", r'\1', sub).strip('-')
        sub = sub or slug(pay)
        p, k = f'{p0}/{sub}', 2
        while (method, p) in self.used:
            p, k = f'{p0}/{sub}-{k}', k + 1
        return p

    def _idempotency_of(self, method, first):
        if method not in WRITES:
            return {'kind': 'none', 'fields': [], 'reason': 'A read changes nothing.'}
        i = dct(self.idem_by_flow.get(first)) or self.idem_default
        return {'kind': i.get('kind', 'none'), 'fields': strs(i.get('fields')), 'reason': i.get('reason')}

    def _op_kind(self, method, cid, fl_es):
        fl, es = fl_es
        if method == 'GET':
            return 'query'
        kind = 'create' if self._classes_on(fl[0], 'writes') else 'action'
        names = ' '.join(str(e.get('name', '')).lower() for e in es)
        if kind == 'create' and self.up.classes[cid].get('kind') != 'event' and any(w in names for w in self.update_words):
            return 'update'
        return kind

    def _class_ops_for(self, method, fns, target_fl):
        want, fl = target_fl
        cops = []
        for g in fns:
            if g in self.up.op_of_fn:
                owner, co = self.up.op_of_fn[g]
                writes = set(strs(co.get('writes'))) | {w for x in lst(co.get('other_classes')) for w in strs(dct(x).get('writes'))}
                if ({owner} | {dct(x).get('class') for x in lst(co.get('other_classes'))}) & want and (method == 'GET' or writes & set(fl)):
                    cops.append(co['id'])
        return sorted(set(cops), key=id_key)

    def _attach_body_and_responses(self, o, meta):
        method, cid, kind, fl, writers, readers, idem = meta
        if method == 'GET':
            o['responses'] = [{'status': 200, 'schema': None, 'list': True, 'fields': flow_fields(self.up, fl, [cid] + readers), 'reason': None}]
            o['pagination'] = {'kind': 'cursor', 'params': [p.get('name') for p in self.page_params], 'next': self.page.get('next'), 'reason': None}
            return
        fields = flow_fields(self.up, fl, [cid] + writers)
        if idem['kind'] == 'key':
            fields += [make_field(k, True, {'transport': idem.get('reason')}) for k in idem['fields'] if k not in {f['name'] for f in fields}]
        o['request'] = {'fields': fields}
        name = self._class_schema(cid)
        if kind == 'create':
            o['responses'] = [{'status': 201, 'schema': name, 'list': False, 'fields': None, 'reason': None}]
            if idem['kind'] == 'key':
                o['responses'].append({'status': 200, 'schema': name, 'list': False, 'fields': None,
                                       'reason': f"Replay of the same {', '.join(idem['fields'])}."})
        else:
            o['responses'] = [{'status': 200, 'schema': name, 'list': False, 'fields': None, 'reason': None}]

    def _build_group_op(self, key, fl):
        method, cid, pay, _, _ = key
        es = [self.up.flows[f] for f in fl]
        srcs, sinks = sorted({e.get('source') for e in es}), sorted({e.get('sink') for e in es})
        callers = srcs if method == 'POST' else sinks
        path = self.overrides.get(fl[0]) or self._mk_path(key, srcs[0])
        self.used.add((method, path))
        self._resource_word(cid)
        writers = sorted({c for f in fl for c in self._classes_on(f, 'writes')}, key=id_key)
        readers = sorted({c for f in fl for c in self._classes_on(f, 'reads')}, key=id_key)
        kind, idem = self._op_kind(method, cid, (fl, es)), self._idempotency_of(method, fl[0])
        fns, n2 = sorted({g for f in fl for g in self.up.fn_by_flow.get(f, [])}, key=id_key), self.up.interfaces_of(fl)
        cops = self._class_ops_for(method, fns, ({cid} | set(writers if method == 'POST' else readers), fl))
        o = self._new_group_op_dict((method, cid, pay, path, kind, callers, writers, readers, idem, es, fl, fns, n2, cops))
        self._attach_body_and_responses(o, (method, cid, kind, fl, writers, readers, idem))
        return o

    def _new_group_op_dict(self, m):
        method, cid, pay, path, kind, callers, writers, readers, idem, es, fl, fns, n2, cops = m
        ucs = [self.up.uc_id(n) for n in uc_sort({uc_key(u) for e in es for u in lst(e['_notes'].get('use_cases'))} - {None})]
        return {
            'id': None, 'operation_id': None, 'method': method, 'path': path, 'version': self.svc.get('version'),
            'resource': cid, 'resource_name': self.up.classes[cid].get('name'), 'kind': kind,
            'summary': es[0].get('name') if len(es) == 1 else f"{es[0].get('name')}, and {len(es) - 1} more flows with the {pay} shape",
            'callers': callers, 'auth': sorted({a for a in (self._auth_of(c) for c in callers) if a}), 'auth_reason': None,
            'transport': self.t_value, 'transport_sources': self.t_sources if self.t_value else [],
            'path_params': [{'name': x, 'type': 'string'} for x in PARAM.findall(path)],
            'query_params': [{'name': p.get('name'), 'type': p.get('type')} for p in self.page_params] if method == 'GET' else [],
            'request': None, 'responses': [], 'errors': [], 'error_schema': self.err_schema.get('name'),
            'idempotency': idem, 'pagination': None, 'status': 'proposed', 'built_at': None, 'built_command': None,
            'also_writes': [c for c in writers if c != cid] if method == 'POST' else [],
            'also_reads': [c for c in readers if c != cid],
            'trace': {'use_cases': ucs, 'flows': list(fl), 'functions': fns, 'n2_interfaces': n2,
                      'class_operations': cops, 'failure_modes': [r['id'] for r in self.up.fmea_rows if dct(r.get('target')).get('ref') in n2]},
            'no_interface_reason': None if n2 else self.reasons.get(fl[0]), 'estimate': [] if self.t_value else ['transport'], '_payload': pay,
        }

    def _pair_built_routes(self):
        matched = {}
        for r in self.routes:
            fid = self.built_match.get(r['command'])
            if not fid:
                continue
            target = next((o for o in self.ops if fid in o['trace']['flows']), None)
            if target is None:
                raise BuildError('API.R30', f"built {r['command']} names {fid}, which no operation holds")
            if id(target) in matched:
                raise BuildError('API.R30', f"built {r['command']} names {fid}, whose operation already has the built route {matched[id(target)]}")
            matched[id(target)] = r['command']
            target.update({'status': 'built', 'built_at': r.get('route_at'), 'built_command': r['command']})
            if r['path'] != target['path']:
                target['designed_path'], target['path'] = target['path'], r['path']
                target['path_params'] = [{'name': x, 'type': 'string'} for x in PARAM.findall(r['path'])]
            if r['method'] != target['method']:
                target['designed_method'], target['method'] = target['method'], r['method']

    def _add_unpaired_built_routes(self):
        for r in self.routes:
            if self.built_match.get(r['command']):
                continue
            cid, m = self.built_routes.get(r['command']), r['method']
            if cid is not None and cid not in self.up.classes:
                raise BuildError('API.R25', f"built_routes gives {r['command']} the class {cid}, which the class model lacks")
            self.ops.append(self._unpaired_op(r, cid, m))

    def _unpaired_op(self, r, cid, m):
        scanned = sorted({str(x).split()[0] for x in strs(r.get('route_auth')) + strs(r.get('handler_checks')) if str(x).split()[0] in self.scheme_ids})
        body, idem = strs(r.get('body_fields')), self._idempotency_of(m, None)
        if m in WRITES and not (idem['kind'] == 'key' and set(idem['fields']) <= set(body)):
            idem = {'kind': 'none', 'fields': [], 'reason': None}
        attrs = {a.get('name'): a.get('id') for a in lst(self.up.classes.get(cid, {}).get('attributes')) if isinstance(a, dict)}
        resps = ([{'status': 204, 'schema': None, 'list': False, 'fields': None, 'reason': f"The built route {r['command']} answers no body."}]
                 if m == 'DELETE' else [{'status': 200, 'schema': self._class_schema(cid) if cid else None, 'list': False, 'fields': None, 'reason': None}])
        return {
            'id': None, 'operation_id': camel(*r['command'].split('.')), 'method': m, 'path': r['path'], 'version': self.svc.get('version'),
            'resource': cid, 'resource_name': self.up.classes[cid].get('name') if cid else None,
            'kind': 'query' if m == 'GET' else ('delete' if m == 'DELETE' else 'action'), 'summary': f"Built command {r['command']}",
            'callers': [], 'auth': scanned, 'auth_reason': None, 'transport': self.t_value, 'transport_sources': self.t_sources if self.t_value else [],
            'path_params': [{'name': x, 'type': 'string'} for x in PARAM.findall(r['path'])], 'query_params': [],
            'request': {'fields': [make_field(b, False, {'attribute': attrs.get(b)}) for b in body]} if m in BODY else None,
            'responses': resps, 'errors': [], 'error_schema': self.err_schema.get('name'), 'idempotency': idem, 'pagination': None,
            'status': 'built', 'built_at': r.get('route_at'), 'built_command': r['command'], 'also_writes': [], 'also_reads': [],
            'trace': {'use_cases': [], 'flows': [], 'functions': [], 'n2_interfaces': [], 'class_operations': [], 'failure_modes': []},
            'no_interface_reason': None, 'estimate': [] if self.t_value else ['transport'], '_payload': None,
        }

    def _finalize_ops(self):
        built_paths = {(o['method'], o['path']) for o in self.ops if o['status'] == 'built'}
        seen = collections.Counter()
        for n, o in enumerate(self.ops, 1):
            o['id'] = f'API.{n:03d}'
            if o['status'] != 'built' and (o['method'], o['path']) in built_paths:
                o['path'] = o['path'].rstrip('/') + '/' + slug(o['summary'].split(',')[0])[:40].strip('-')
                o['path_params'] = [{'name': x, 'type': 'string'} for x in PARAM.findall(o['path'])]
            if o['operation_id'] is None:
                res = self.res_names.get(o['resource'], 'items')
                hook = bool(self.hook_prefix) and o['path'].startswith(self.hook_prefix + '/')
                o['operation_id'] = (camel('post', 'hook' if hook else '', res, o['_payload'] or 'list') if o['method'] == 'POST'
                                     else camel(o['method'].lower(), res, o['_payload'] or ''))
            seen[o['operation_id']] += 1
            if seen[o['operation_id']] > 1:
                o['operation_id'] += str(seen[o['operation_id']])
            o['errors'] = [e['id'] for e in lst(self.spec.get('errors')) if applies(dct(e.get('when')), o, o['_payload'])]
            o.pop('_payload')

    def _build_errors_and_schemas(self):
        errors = []
        for e in lst(self.spec.get('errors')):
            words = [w.lower() for w in strs(e.get('fm_words'))]
            fms = [r['id'] for r in self.up.fmea_rows
                   if any(w in (str(r.get('failure_mode', '')) + ' ' + str(r.get('potential_cause', ''))).lower() for w in words)]
            srcs = [x for x in lst(e.get('sources')) if isinstance(x, dict)]
            errors.append({'id': e.get('id'), 'http_status': e.get('http_status'), 'code': e.get('code'), 'meaning': e.get('meaning'),
                           'failure_modes': fms, 'sources': srcs, 'when': dct(e.get('when')), 'estimate': [] if fms or srcs else ['cite']})
        schema_list = [{'id': f'SC.{n:02d}', **s} for n, s in enumerate(self.schemas.values(), 1)]
        schema_list.append({
            'id': f'SC.{len(schema_list) + 1:02d}', 'name': self.err_schema.get('name') or 'Error', 'class': None,
            'description': self.err_schema.get('description') or '',
            'fields': [make_field(f.get('name'), f.get('required', True), {'transport': f.get('reason')})
                       for f in lst(self.err_schema.get('fields')) if isinstance(f, dict)],
        })
        return errors, schema_list

    def _doc_header(self):
        return {
            '_schema': DOC_SCHEMA, 'produced_by': 'skills/api-design/scripts/api_design.py build', 'produced_at': self.stamp,
            'requested_by': self.spec.get('requested_by'), 'spec_sha256': SC.sha256_canonical(self.spec),
            'upstream': {s: self.up.pin(s) for s in UPSTREAM},
            'built_handlers': {'sha256': SC.sha256_canonical(self.built)} if self.built is not None else None,
            'tooling': {'sha256': SC.sha256_canonical(self.tooling)} if self.tooling is not None else None,
            'service': {'name': self.svc.get('name'), 'process': self.process, 'definition': self.svc.get('definition', ''),
                        'transport': {'value': self.transport.get('value'), 'sources': self.t_sources}},
            'scope': self.spec.get('scope'), 'version': self.svc.get('version'), 'base_path': self.base, 'people': strs(self.spec.get('people')),
        }

    def _assemble_doc(self, errors, schema_list, adapters_exclusions):
        adapters, exclusions = adapters_exclusions
        return json.loads(json.dumps({
            **self._doc_header(),
            'auth_schemes': [{**copy.deepcopy(a), 'estimate': [] if lst(dct(a).get('sources')) else ['cite']} for a in self.schemes],
            'errors': errors, 'error_schema': self.err_schema.get('name') or 'Error', 'paths': self.paths_rule,
            'resource_names': self.res_names, 'max_static_depth': self.spec.get('max_static_depth'),
            'pagination': {'rule': self.page.get('rule'), 'params': [p.get('name') for p in self.page_params], 'next': self.page.get('next')},
            'operations': self.ops, 'schemas': schema_list,
            'adapter_calls': [{'id': f'AC.{n:02d}', **a} for n, a in enumerate(adapters, 1)],
            'exclusions': [{'id': f'EX.{n:02d}', 'flow': f, 'class': k, 'reason': why} for n, (f, k, why) in enumerate(exclusions, 1)],
            'non_api_interfaces': [
                {'id': f'NA.{n:02d}', 'interface': x.get('interface'), 'transport': x.get('transport'), 'reason': x.get('reason'),
                 **({'contract': x['contract']} if 'contract' in x else {})}
                for n, x in enumerate(lst(self.spec.get('non_api_interfaces')), 1) if isinstance(x, dict)
            ],
        }))

    def build(self):
        groups, adapters, exclusions = group_flows(self.up, self._classes_on, self.spec)
        self.ops = [self._build_group_op(key, fl) for key, fl in groups.items()]
        self._pair_built_routes()
        self._add_unpaired_built_routes()
        self._finalize_ops()
        errors, schema_list = self._build_errors_and_schemas()
        doc = self._assemble_doc(errors, schema_list, (adapters, exclusions))
        self._verify_built(doc, errors)
        return doc

    def _verify_built(self, doc, errors):
        problems = schema_problems(doc)
        if problems:
            raise BuildError('API.S1', 'the design breaks the stage schema: ' + '; '.join(problems[:5]))
        clashes = method_and_path_are_unique(Ctx(doc, self.up))
        if clashes:
            raise BuildError('API.R10', 'two operations share one method and path: ' + '; '.join(clashes))
        for o in self.ops:
            statuses = [e['http_status'] for e in errors if e['id'] in o['errors']]
            if len(statuses) != len(set(statuses)):
                raise BuildError('API.R17', f"{o['id']} lists two errors with one status, which one OpenAPI response cannot hold")
        oas_errors = oas_problems(openapi_doc(doc))
        if oas_errors:
            raise BuildError('API.R23', 'the OpenAPI file built from the design breaks the OpenAPI 3.1 schema: ' + '; '.join(oas_errors[:3]))


def build_doc(spec, up, options=None):
    """The API design of the spec. Raises BuildError when the spec names something upstream does not hold."""
    opts = options if isinstance(options, BuildOptions) else BuildOptions()
    return _Builder(spec, up, opts).build()
