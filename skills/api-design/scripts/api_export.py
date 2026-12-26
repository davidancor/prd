"""OpenAPI 3.1 export, markdown export, and JSON Schema / OpenAPI validators for prd:api-design."""
import collections
import functools
import json
import os
import re
import types

from api_upstream import (
    BuildError, LISTS, OAS_PATH, OAS_SCHEMA, OAS_SHA256, SC, SCHEMA,
    dct, load_jsonschema, lst, pointer, strs,
)

MD_SECTIONS = types.MappingProxyType({
    '## Operations': ('operations', re.compile(r'^API\.\d+$')),
    '## Schemas': ('schemas', re.compile(r'^SC\.\d+$')),
    '## Errors': ('errors', re.compile(r'^ERR\.\d+$')),
})


def field_json(f):
    base = {k: f[k] for k in ('format', 'enum') if k in f}
    if f.get('type'):
        base = {'type': f['type'], **base}
    out = {'type': 'array', 'items': base} if f.get('array') else dict(base)
    for k, x in (('attribute', 'x-prd-attribute'), ('association', 'x-prd-association'), ('transport', 'x-prd-transport')):
        if f.get(k):
            out[x] = f[k]
    return out


def object_schema(fields):
    fs = [f for f in lst(fields) if isinstance(f, dict) and f.get('name')]
    return {'type': 'object', 'properties': {f['name']: field_json(f) for f in fs},
            'required': [f['name'] for f in fs if f.get('required')]}


def scheme_key(a):
    return re.sub(r'\W+', '_', str(a.get('name', ''))).strip('_') or str(a.get('id'))


def _oas_components(doc, schemes, errors):
    sec = {}
    for a in schemes.values():
        if a.get('type') == 'http':
            sec[scheme_key(a)] = {'type': 'http', 'scheme': a.get('scheme') or 'bearer', 'description': a.get('who', '')}
        else:
            sec[scheme_key(a)] = {'type': 'apiKey', 'in': 'header', 'name': str(a.get('header', '')).split(':')[0].strip(),
                                  'description': a.get('who', '')}
    error_name = doc.get('error_schema') or 'Error'
    comps = {'schemas': {}, 'responses': {}, 'securitySchemes': sec}
    for s in lst(doc.get('schemas')):
        if isinstance(s, dict):
            comps['schemas'][s.get('name')] = {**object_schema(s.get('fields')), 'description': s.get('description', ''), 'x-prd-id': s.get('id')}
    for e in errors.values():
        comps['responses'][e.get('code')] = {
            'description': f"{e.get('code')}: {e.get('meaning')}", 'x-prd-id': e.get('id'),
            'content': {'application/json': {'schema': {'$ref': f'#/components/schemas/{error_name}'}}},
        }
    return comps


def _oas_responses(o, errors):
    resp = {}
    for r in lst(o.get('responses')):
        if not isinstance(r, dict):
            continue
        status = r.get('status')
        if status == 204:
            resp['204'] = {'description': r.get('reason') or 'No content'}
            continue
        body = {'$ref': f"#/components/schemas/{r['schema']}"} if r.get('schema') else object_schema(r.get('fields'))
        if r.get('list'):
            nxt = dct(o.get('pagination')).get('next') or 'next_cursor'
            body = {'type': 'object', 'properties': {'items': {'type': 'array', 'items': body}, nxt: {'type': ['string', 'null']}},
                    'required': ['items', nxt]}
        resp[str(status)] = {'description': r.get('reason') or ('Created' if status == 201 else 'OK'),
                             'content': {'application/json': {'schema': body}}}
    for eid in strs(o.get('errors')):
        e = errors.get(eid)
        if e and str(e.get('http_status')) not in resp:
            resp[str(e.get('http_status'))] = {'$ref': f"#/components/responses/{e.get('code')}"}
    return resp


def _oas_operation(o, schemes, errors):
    params = [{'name': p.get('name'), 'in': 'path', 'required': True, 'schema': {'type': p.get('type') or 'string'}}
              for p in lst(o.get('path_params')) if isinstance(p, dict)]
    params += [{'name': p.get('name'), 'in': 'query', 'required': False, 'schema': {'type': p.get('type') or 'string'}}
               for p in lst(o.get('query_params')) if isinstance(p, dict)]
    entry = {
        'operationId': o.get('operation_id'), 'summary': o.get('summary'),
        'tags': [o.get('resource_name') or 'none'],
        'security': [{scheme_key(schemes[a]): []} for a in strs(o.get('auth')) if a in schemes],
    }
    if params:
        entry['parameters'] = params
    req = o.get('request')
    if isinstance(req, dict) and lst(req.get('fields')):
        entry['requestBody'] = {'required': True, 'content': {'application/json': {'schema': object_schema(req['fields'])}}}
    entry['responses'] = _oas_responses(o, errors)
    entry['x-prd-id'] = o.get('id')
    return entry


def openapi_doc(doc):
    """The OpenAPI 3.1 document of the design. Every operation, schema and error comes from the JSON."""
    schemes = {a.get('id'): a for a in lst(doc.get('auth_schemes')) if isinstance(a, dict)}
    errors = {e.get('id'): e for e in lst(doc.get('errors')) if isinstance(e, dict)}
    comps = _oas_components(doc, schemes, errors)
    paths = collections.OrderedDict()
    for o in lst(doc.get('operations')):
        if isinstance(o, dict):
            paths.setdefault(o.get('path'), {})[str(o.get('method', '')).lower()] = _oas_operation(o, schemes, errors)
    svc = dct(doc.get('service'))
    return {
        'openapi': '3.1.0',
        'info': {'title': svc.get('name') or 'API', 'version': str(doc.get('version') or ''), 'description': svc.get('definition') or ''},
        'paths': paths, 'components': comps,
    }


def md_cell(v):
    if isinstance(v, list):
        v = ', '.join(str(x) for x in v) or 'none'
    if v is None or v == '':
        v = 'none'
    return str(v).replace('|', '\\|').replace('\n', ' ')


def md_table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    return '\n'.join(out + ['| ' + ' | '.join(md_cell(c) for c in r) + ' |' for r in rows])


def idem_text(i):
    i = dct(i)
    if i.get('kind') in ('key', 'natural_key'):
        return f"{i['kind'].replace('_', ' ')} {', '.join(strs(i.get('fields')))}"
    return f"none, {i.get('reason') or 'no reason'}" if i else 'none'


def _md_counts(doc, ops):
    svc = dct(doc.get('service'))
    return [
        f"# API design: {svc.get('name')}", '',
        f"Built by `{doc.get('produced_by')}` at {doc.get('produced_at')}. Every table below comes from the JSON file of the stage.", '',
        f"{svc.get('definition', '')}", '', '## Counts', '',
        md_table(['Item', 'Count'], [
            ['operations', len(ops)], ['built operations', sum(1 for o in ops if o.get('status') == 'built')],
            ['schemas', len(lst(doc.get('schemas')))], ['errors', len(lst(doc.get('errors')))],
            ['auth schemes', len(lst(doc.get('auth_schemes')))], ['interfaces with no operation', len(lst(doc.get('non_api_interfaces')))],
            ['adapter calls', len(lst(doc.get('adapter_calls')))], ['flows that do not pass the API', len(lst(doc.get('exclusions')))],
            ['operations with transport marked Estimate', sum(1 for o in ops if 'transport' in strs(o.get('estimate')))]]),
    ]


def _md_ops(ops):
    return [
        '', '## Operations', '',
        md_table(['ID', 'Method', 'Path', 'Class', 'Kind', 'Auth', 'Transport', 'Errors', 'Idempotency', 'Pagination',
                  'Interfaces', 'Use cases', 'Flows', 'Status'],
                 [[o.get('id'), o.get('method'), f"`{o.get('path')}`", o.get('resource'), o.get('kind'),
                   strs(o.get('auth')) or (o.get('auth_reason') or 'none'), o.get('transport') or 'Estimate',
                   strs(o.get('errors')), idem_text(o.get('idempotency')),
                   'cursor' if dct(o.get('pagination')).get('kind') == 'cursor' else dct(o.get('pagination')).get('kind'),
                   strs(dct(o.get('trace')).get('n2_interfaces')) or (o.get('no_interface_reason') or 'none'),
                   strs(dct(o.get('trace')).get('use_cases')), strs(dct(o.get('trace')).get('flows')),
                   o.get('status') + (f" `{o.get('built_at')}`" if o.get('built_at') else '')] for o in ops]),
    ]


def _md_schemas_errors_auth(doc):
    return [
        '', '## Schemas', '',
        md_table(['ID', 'Name', 'Class', 'Fields'],
                 [[s.get('id'), s.get('name'), s.get('class'),
                   [f"{f.get('name')} {f.get('attribute') or f.get('association') or 'transport'}" for f in lst(s.get('fields')) if isinstance(f, dict)]]
                  for s in lst(doc.get('schemas')) if isinstance(s, dict)]),
        '', '## Errors', '',
        md_table(['ID', 'Status', 'Code', 'Meaning', 'Failure modes'],
                 [[e.get('id'), e.get('http_status'), e.get('code'), e.get('meaning'), strs(e.get('failure_modes'))]
                  for e in lst(doc.get('errors')) if isinstance(e, dict)]),
        '', '## Auth schemes', '',
        md_table(['Scheme', 'Name', 'Type', 'Header', 'Who'],
                 [[a.get('id'), a.get('name'), a.get('type'), f"`{a.get('header')}`", a.get('who')]
                  for a in lst(doc.get('auth_schemes')) if isinstance(a, dict)]),
    ]


def _md_non_api(doc):
    return [
        '', '## Interfaces with no operation', '',
        md_table(['Record', 'Interface', 'Transport', 'Reason'],
                 [[x.get('id'), x.get('interface'), x.get('transport'), x.get('reason')] for x in lst(doc.get('non_api_interfaces')) if isinstance(x, dict)]),
        '', '## Adapter calls', '',
        md_table(['Record', 'Flow', 'To', 'Payload', 'Reason'],
                 [[x.get('id'), x.get('flow'), x.get('to'), x.get('payload'), x.get('reason')] for x in lst(doc.get('adapter_calls')) if isinstance(x, dict)]),
        '', '## Flows that do not pass the API', '',
        md_table(['Record', 'Flow', 'Class', 'Reason'],
                 [[x.get('id'), x.get('flow'), x.get('class'), x.get('reason')] for x in lst(doc.get('exclusions')) if isinstance(x, dict)]),
    ]


def markdown(doc):
    """The markdown view of the design. Each operation, schema and error is one table row, keyed by its ID."""
    ops = [o for o in lst(doc.get('operations')) if isinstance(o, dict)]
    lines = _md_counts(doc, ops) + _md_ops(ops) + _md_schemas_errors_auth(doc) + _md_non_api(doc)
    return '\n'.join(lines) + '\n'


def markdown_ids(text):
    """{operations, schemas, errors: [IDs]}: the first cell of each table row under the three headings."""
    out, kind = {'operations': [], 'schemas': [], 'errors': []}, None
    for line in str(text).splitlines():
        if line.startswith('#'):
            hit = MD_SECTIONS.get(line.strip())
            kind = hit if hit else (kind if line.startswith('####') else None)
            continue
        if kind and line.startswith('|'):
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            if cells and kind[1].match(cells[0]):
                out[kind[0]].append(cells[0])
    return out


def export(doc, out_dir, stamp):
    """Write openapi-<stamp>.json and api-design-<stamp>.md from the JSON. Refuses to overwrite."""
    oas = openapi_doc(doc)
    problems = oas_problems(oas)
    if problems:
        raise BuildError('API.R23', 'the OpenAPI file breaks the OpenAPI 3.1 schema: ' + '; '.join(problems[:3]))
    paths = (os.path.join(out_dir, f'openapi-{stamp}.json'), os.path.join(out_dir, f'api-design-{stamp}.md'))
    for p in paths:
        if os.path.exists(p):
            raise SC.BadInput(f'refusing to overwrite {p}')
    SC.write_new(paths[0], json.dumps(oas, indent=1, ensure_ascii=False) + '\n')
    SC.write_new(paths[1], markdown(doc))
    return paths


@functools.lru_cache(maxsize=1)
def oas_validator():
    js = load_jsonschema()
    if SC.sha256_bytes(OAS_SCHEMA) != OAS_SHA256:
        raise SC.BadInput(f'{OAS_PATH} does not have its pinned sha256 {OAS_SHA256}')
    with open(OAS_SCHEMA) as f:
        return js.Draft202012Validator(json.load(f))


def oas_problems(oas):
    """Every way the OpenAPI document breaks the pinned OpenAPI 3.1 schema, as read by jsonschema."""
    errs = sorted(oas_validator().iter_errors(oas), key=lambda e: [str(p) for p in e.absolute_path])
    return [f'{pointer(list(e.absolute_path))}: {e.message[:300]}' for e in errs]


@functools.lru_cache(maxsize=1)
def doc_validator():
    js = load_jsonschema()
    with open(SCHEMA) as f:
        return js.Draft7Validator(SC.zod_view(json.load(f)))


def schema_items(doc):
    """(owner, text) of each schema error. An error inside a record of a list names the record."""
    out = []
    for e in sorted(doc_validator().iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path]):
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] in LISTS and isinstance(path[1], int):
            rec = doc[path[0]][path[1]]
            owner = rec.get('id') if isinstance(rec, dict) and isinstance(rec.get('id'), str) else f'{path[0]}/{path[1]}'
            inner = pointer(path[2:]) if len(path) > 2 else ''
            out.append((owner, f"{owner}: {inner + ': ' if inner else ''}{e.message[:200]}"))
        else:
            out.append(('/', f'{pointer(path)}: {e.message[:200]}'))
    return out


def schema_problems(doc):
    return [t for _, t in schema_items(doc)]


def _resolve_ref(oas, ref):
    node = oas
    for part in ref[2:].split('/'):
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return False
    return True


def ref_problems(oas):
    out = []

    def walk(v, path):
        if isinstance(v, dict):
            ref = v.get('$ref')
            if isinstance(ref, str) and not (ref.startswith('#/') and _resolve_ref(oas, ref)):
                out.append(f'{pointer(path)}: {ref}')
            for k, x in v.items():
                walk(x, path + [k])
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, path + [i])

    walk(oas, [])
    return out
