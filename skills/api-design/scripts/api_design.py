#!/usr/bin/env python3
"""prd:api-design. Build the API design of one service from a spec and nine upstream copies, then export and check it.

  api_design.py build  --spec <spec.json> --upstream <stage>=<copy>... [--built-handlers <file>] [--tooling <file>]
                       --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
  api_design.py export --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
  api_design.py check  --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                       [--openapi <file>] [--markdown <file>] [--built-handlers <file>] [--tooling <file>]
  api_design.py apply  --manifest <m> --cr <id> --records <records.json> --out-dir <plans>

The upstream stages are interface-matrix, class-model, use-cases, data-flows, decomposition, n2, fmea, requirements
and decision-network. build writes api-design-v1-<stamp>.json, then openapi-<stamp>.json and api-design-<stamp>.md
from that JSON alone. When a step fails it writes nothing and names the failing rule. draw is not built: the
OpenAPI file and the markdown are the views. The rules are listed in ../references/checks.md.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with a Python that has jsonschema.
"""
import argparse
import collections
import copy
import datetime
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402

STAGE = 'api-design'
DOC_SCHEMA = 'prd.api-design.v1'
SPEC_SCHEMA = 'prd.api-design-spec.v1'
ARTIFACT = 'api-design-v1*.json'
SCHEMA = HERE.parent / 'references' / 'api-design.schema.json'
SCHEMA_PATH = 'skills/api-design/references/api-design.schema.json'
OAS_SCHEMA = HERE.parent / 'references' / 'oas-3.1-schema-2022-10-07.json'
OAS_PATH = 'skills/api-design/references/oas-3.1-schema-2022-10-07.json'
OAS_URL = 'https://spec.openapis.org/oas/3.1/schema/2022-10-07'
OAS_SHA256 = 'da01ba28852cac0de53893797cb8d1942bc3b05084f526dcc216717dec314ed0'
UPSTREAM = collections.OrderedDict([
    ('interface-matrix', 'interface-specs-v1*.json'), ('class-model', 'class-model-v1*.json'), ('use-cases', None),
    ('data-flows', 'data-flows-v1-*.json'), ('decomposition', 'decomposition-functions-v1-*.json'),
    ('n2', 'n2-chart-*.json'), ('fmea', 'fmea-spec-*.json'), ('requirements', None), ('decision-network', None)])
ID_PATTERN = r'^(API\.\d+|SC\.\d+|ERR\.\d+|AUTH\.\d+|AC\.\d+|EX\.\d+|NA\.\d+|RN\.CL\.\d+|EFF\.api-design\..+)$'
STAMP = re.compile(r'^\d{8}T\d{6}Z$')
LISTS = ('operations', 'schemas', 'errors', 'auth_schemes', 'adapter_calls', 'exclusions', 'non_api_interfaces')
WRITES = ('POST', 'PUT', 'PATCH', 'DELETE')
BODY = ('POST', 'PUT', 'PATCH')
SUCCESS = {'GET': {200}, 'POST': {200, 201}, 'PUT': {200}, 'PATCH': {200}, 'DELETE': {204}}
PERSONAL = ('direct', 'sensitive')
WHEN_KEYS = ('methods', 'auth', 'path_param', 'callers', 'classes', 'payloads')

# The JSON type of each class model domain type. A type outside this table stays empty and is marked Estimate.
DOMAIN = {'Text': ('string', None), 'Number': ('number', None), 'Integer': ('integer', None), 'Money': ('number', None),
          'Currency': ('string', None), 'Date': ('string', 'date'), 'Timestamp': ('string', 'date-time'),
          'Boolean': ('boolean', None), 'Url': ('string', 'uri'), 'Email': ('string', 'email'),
          'Identifier': ('string', None), 'Digest': ('string', None), 'Secret name': ('string', None),
          'Time of day': ('string', None), 'Time zone': ('string', None)}
FLOW_TYPES = {'string': ('string', None), 'number': ('number', None), 'integer': ('integer', None),
              'date': ('string', 'date'), 'timestamp': ('string', 'date-time'), 'boolean': ('boolean', None),
              'json': ('object', None)}
REF = re.compile(r'^ref<([A-Za-z0-9_]+)>$')
PARAM = re.compile(r'\{(\w+)\}')

# Each rule and its class. record: the evidence names one record of the file. stage: an upstream ID or the file.
RULES = collections.OrderedDict([
    ('API.S1', 'record'), ('API.S1.root', 'stage'),
    ('API.R1', 'record'), ('API.R2', 'record'), ('API.R3', 'record'), ('API.R4', 'stage'), ('API.R5', 'stage'),
    ('API.R6', 'stage'), ('API.R7', 'record'), ('API.R8', 'record'), ('API.R9', 'stage'), ('API.R10', 'stage'),
    ('API.R11', 'stage'), ('API.R12', 'record'), ('API.R13', 'record'), ('API.R14', 'record'), ('API.R15', 'record'),
    ('API.R16', 'record'), ('API.R17', 'record'), ('API.R18', 'record'), ('API.R19', 'record'), ('API.R20', 'record'),
    ('API.R21', 'record'), ('API.R22', 'record'), ('API.R23', 'stage'), ('API.R24', 'stage'), ('API.R25', 'record'),
    ('API.R26', 'stage'), ('API.R27', 'record'), ('API.R28', 'record'), ('API.R29', 'record'), ('API.R30', 'record'),
    ('API.R31', 'stage'), ('API.R32', 'record'), ('API.R33', 'record'), ('API.R34', 'record'), ('API.R35', 'record'),
    ('API.R36', 'record'), ('API.R37', 'record'), ('API.R38', 'record'), ('API.R39', 'stage'), ('API.R40', 'record'),
    ('API.R41', 'stage'), ('API.R42', 'stage'), ('API.R43', 'record'), ('API.R44', 'record'), ('API.R45', 'record')])


class BuildError(Exception):
    """A build step cannot resolve what the spec names. Nothing is written. rule names the rule the step serves."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


class NotRun:
    """A rule that could not be judged, with the reason. The report marks it not_run."""

    def __init__(self, reason):
        self.reason = reason

    def __repr__(self):
        return f'NotRun({self.reason!r})'


# Small readers that never raise on a wrong type: a rule judges what it can read.

def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def strs(v):
    return [x for x in lst(v) if isinstance(x, str)]


def uc_key(value):
    """The number of a use case reference: UC06, uc6, '6' and 6 are all 6. None when it holds no number."""
    m = re.search(r'(\d+)', str(value))
    return int(m.group(1)) if m else None


def id_key(value):
    """Sort key of an ID such as DE.12 or C1.10: its numbers in order."""
    return [int(n) for n in re.findall(r'\d+', str(value))] or [0]


def is_process(x):
    return isinstance(x, str) and x.startswith('P.')


def slug(s):
    s = str(s)
    s = s.lower() if s.isupper() or ' ' in s else re.sub(r'(?<!^)(?=[A-Z])', '-', s).lower()
    return re.sub(r'[^a-z0-9]+', '-', s).strip('-')


def camel(*parts):
    words = [w for p in parts for w in re.split(r'[^A-Za-z0-9]+', re.sub(r'(?<!^)(?=[A-Z])', ' ', str(p))) if w]
    return words[0].lower() + ''.join(w.capitalize() for w in words[1:]) if words else 'op'


def pascal(name):
    words = [w for w in re.split(r'[^A-Za-z0-9]+', str(name)) if w]
    return ''.join(w[:1].upper() + w[1:] for w in words) or 'Schema'


def pointer(parts):
    return '/' + '/'.join(str(p).replace('~', '~0').replace('/', '~1') for p in parts) if parts else '/'


def load_jsonschema():
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing. Run with /usr/local/bin/python3')
    return jsonschema


# Upstream copies and project inputs.

def use_case_ids(docs):
    """{number: use case ID} from a use-cases copy: canvas nodes uc<N> on the listed pages, use_case records of
    stage-files.json, and the use_cases list of any data file."""
    found = []
    files = dct(docs.get('stage-files.json'))
    for a in lst(files.get('artifacts')):
        path = str(dct(a).get('path', ''))
        if not path.endswith('.openflow.json'):
            continue
        try:
            with open(path) as f:
                canvas = json.load(f)
        except (OSError, ValueError):
            continue
        for page in lst(dct(canvas).get('pages')):
            if a.get('pages') is None or page.get('id') in a['pages']:
                found += [n['id'] for n in lst(page.get('nodes')) if re.fullmatch(r'uc\d+', str(dct(n).get('id')))]
    for r in lst(files.get('records')):
        if dct(r).get('kind') == 'use_case' and r.get('id'):
            found = [i for i in found if i != r['id']] if r.get('action') == 'retire' else found + [r['id']]
    for name, doc in docs.items():
        if name != 'stage-files.json' and isinstance(doc, dict) and isinstance(doc.get('use_cases'), list):
            found += [u['id'] for u in doc['use_cases'] if isinstance(u, dict) and u.get('id')]
    out = {}
    for i in found:
        k = uc_key(i)
        if k is not None:
            out.setdefault(k, str(i))
    return out


def walk_ids(value, keys=('id', 'interface_id', 'nfr_id', 'chain_id'), out=None):
    """Every string held under an ID key anywhere in value."""
    out = set() if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            if k in keys and isinstance(v, str):
                out.add(v)
            walk_ids(v, keys, out)
    elif isinstance(value, list):
        for v in value:
            walk_ids(v, keys, out)
    return out


class Upstream:
    """The nine upstream copies, read once. docs is {stage: {file name: document}}, as stage_contract.copy_docs gives."""

    def __init__(self, docs):
        missing = [s for s in UPSTREAM if s not in docs]
        if missing:
            raise SC.BadInput('the API design needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        self.docs = docs
        df = self.one('data-flows')
        self.flows = collections.OrderedDict()
        for e in lst(df.get('entries')):
            notes = e.get('notes') or {}
            if isinstance(notes, str):
                try:
                    notes = json.loads(notes) if notes.strip() else {}
                except ValueError:
                    raise SC.BadInput(f"data flow {e.get('id')} has notes that are not JSON")
            self.flows[e['id']] = {**e, '_notes': dct(notes)}
        self.names = {**dct(df.get('processes')), **dct(df.get('externals'))}
        self.functions = {f['id']: f for f in lst(self.one('decomposition').get('functions')) if isinstance(f, dict)}
        self.fn_by_flow = collections.defaultdict(list)
        for f in self.functions.values():
            for d in strs(f.get('flows')):
                self.fn_by_flow[d].append(f['id'])
        n2 = self.one('n2')
        self.ledger = {x.get('id'): x for x in lst(n2.get('flow_ledger')) if isinstance(x, dict)}
        im = self.one('interface-matrix')
        self.interfaces = collections.OrderedDict((x.get('interface_id'), x) for x in lst(im.get('interfaces')) if isinstance(x, dict))
        self.externals = collections.OrderedDict((x.get('id'), x) for x in lst(im.get('external_interfaces')) if isinstance(x, dict))
        cm = self.one('class-model')
        self.classes = collections.OrderedDict((c['id'], c) for c in lst(cm.get('classes')) if isinstance(c, dict))
        self.attributes = {a['id']: (cid, a) for cid, c in self.classes.items() for a in lst(c.get('attributes')) if isinstance(a, dict)}
        self.associations = {a['id']: a for a in lst(cm.get('associations')) if isinstance(a, dict) and a.get('id')}
        self.enums = {e['id']: e for e in lst(cm.get('enums')) if isinstance(e, dict) and e.get('id')}
        self.class_ops = {o['id']: (cid, o) for cid, c in self.classes.items() for o in lst(c.get('operations')) if isinstance(o, dict)}
        self.op_of_fn = {o.get('function'): (cid, o) for cid, o in self.class_ops.values()}
        self.assoc_by_field = collections.defaultdict(list)
        for a in self.associations.values():
            for ref in strs(a.get('flows')):
                self.assoc_by_field[ref].append(a['id'])
        self.fmea_rows = [r for r in lst(self.one('fmea').get('rows')) if isinstance(r, dict)]
        self.use_cases = use_case_ids(docs['use-cases'])
        self._ids = {}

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

    def ids(self, stage):
        """Every ID a cite of stage may name."""
        if stage not in self._ids:
            if stage == 'use-cases':
                out = set(self.use_cases.values())
            elif stage == 'data-flows':
                out = set(self.flows)
            elif stage == 'interface-matrix':
                out = set(self.interfaces) | set(self.externals)
            elif stage == 'class-model':
                out = set(self.classes) | set(self.attributes) | set(self.associations) | set(self.class_ops) | set(self.enums)
            else:
                out = walk_ids(self.docs.get(stage, {}))
            self._ids[stage] = out
        return self._ids[stage]

    def flow_class(self, fid, process, people):
        """request, read, adapter or outside: how a flow meets the service process."""
        e = self.flows.get(fid, {})
        s, k = e.get('source'), e.get('sink')
        if k == process and s != process:
            return 'request'
        if s == process and k != process and (is_process(k) or k in people):
            return 'read'
        if s == process and k != process:
            return 'adapter'
        return 'outside'

    def fields(self, fid):
        shape = dct(self.flows.get(fid, {}).get('payload_shape'))
        return [x for x in lst(shape.get('fields')) if isinstance(x, dict) and x.get('name')]

    def payload(self, fid):
        return dct(self.flows.get(fid, {}).get('payload_shape')).get('name') or ''

    def uc_id(self, number):
        return self.use_cases.get(number, str(number))

    def interfaces_of(self, flows):
        """The interfaces of the matrix that carry one of the flows, internal ones first."""
        fl = set(flows)
        out = [i for i, x in self.interfaces.items() if set(strs(dct(x.get('payload')).get('flows'))) & fl]
        return out + [i for i, x in self.externals.items() if x.get('flow') in fl]

    def ledger_cells(self, flows):
        out = []
        for f in flows:
            e = dct(self.ledger.get(f))
            out += strs(e.get('direct_cells')) + strs(e.get('candidate_cells')) + strs(e.get('boundary_rows'))
        return out


def read_built(raw):
    """The built-handlers project input: a list of routes, or an object with a routes list. Each route names its
    command, method and path, the path in OpenAPI form."""
    routes = raw.get('routes') if isinstance(raw, dict) else raw
    if not isinstance(routes, list):
        raise SC.BadInput('the built-handlers input holds no list of routes')
    for i, r in enumerate(routes):
        if not isinstance(r, dict) or not all(isinstance(r.get(k), str) and r.get(k) for k in ('command', 'method', 'path')):
            raise SC.BadInput(f'built route {i} needs command, method and path. Add the route path in OpenAPI form')
    return routes


def tooling_ids(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('rows'), list):
        raise SC.BadInput('the tooling input holds no rows list')
    return {str(r.get('id')) for r in raw['rows'] if isinstance(r, dict)}


# The build: spec plus upstream into one API design.

def applies(when, o, payload):
    """True when the error's when rule holds for the operation. Every key present must hold."""
    for k, v in when.items():
        if k == 'methods' and o['method'] not in v:
            return False
        if k == 'auth' and bool(o['auth']) != bool(v):
            return False
        if k == 'path_param' and bool(PARAM.search(o['path'])) != bool(v):
            return False
        if k == 'callers' and not any((is_process(c) and v == 'process') or (not is_process(c) and v == 'external') for c in o['callers']):
            return False
        if k == 'classes' and o['resource'] not in v:
            return False
        if k == 'payloads' and payload not in v:
            return False
    return True


def type_of_attribute(up, a):
    t = str(a.get('domain_type', ''))
    out = {}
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


def field(name, required, attribute=None, association=None, flow_fields=(), transport=None, typed=None):
    typed = typed or {'type': 'string'}
    f = {'name': name, 'type': typed.get('type')}
    for k in ('format', 'enum', 'array'):
        if k in typed:
            f[k] = typed[k]
    f.update({'required': bool(required), 'attribute': attribute, 'association': association,
              'flow_fields': list(flow_fields), 'transport': transport})
    if typed.get('estimate'):
        f['estimate'] = list(typed['estimate'])
    return f


def flow_fields(up, flows, classes):
    """One field per payload field name of the flows. Each cites the attribute of one of the classes that the flow
    carries, or the association that the flow field ends, or neither."""
    out = collections.OrderedDict()
    for fid in flows:
        for x in up.fields(fid):
            name = x['name']
            attr = next((a for c in classes for a in lst(up.classes.get(c, {}).get('attributes'))
                         if isinstance(a, dict) and a.get('name') == name and fid in strs(a.get('de_ids'))), None)
            assoc = (up.assoc_by_field.get(f'{fid}#{name}') or [None])[0]
            if name not in out:
                typed = type_of_attribute(up, attr) if attr else type_of_flow_field(x)
                out[name] = field(name, not x.get('optional'), attr['id'] if attr else None, assoc, (), None, typed)
            f = out[name]
            f['flow_fields'].append(f'{fid}#{name}')
            f['required'] = f['required'] and not x.get('optional')
            if f['attribute'] is None and attr:
                f['attribute'] = attr['id']
            if f['association'] is None and assoc:
                f['association'] = assoc
    for name, f in out.items():
        if len(f['flow_fields']) < len(flows):
            f['required'] = False
    return list(out.values())


def group_flows(up, classes_on, spec):
    """Classify the flows and group them, one group per method, class, payload shape, hook and operator.
    Returns the groups, the adapter calls and the exclusions."""
    svc = dct(spec.get('service'))
    process, people = svc.get('process'), set(strs(spec.get('people')))
    operator_source = dct(spec.get('paths')).get('operator_source')
    groups, adapters, exclusions = collections.OrderedDict(), [], []
    for fid in sorted(up.flows, key=id_key):
        e, kind = up.flows[fid], up.flow_class(fid, process, people)
        src, sink, pay = e.get('source'), e.get('sink'), up.payload(fid)
        hook = kind == 'request' and str(src).startswith('EXT.') and src not in people
        if kind == 'request':
            cs = classes_on(fid, 'writes') or classes_on(fid, 'reads')
            if cs:
                groups.setdefault(('POST', cs[0], pay, hook, src == operator_source), []).append(fid)
            else:
                exclusions.append((fid, 'request', 'It names no record it reads or writes, so no class is its resource.'))
        elif kind == 'read':
            cs = classes_on(fid, 'reads')
            if cs:
                groups.setdefault(('GET', cs[0], pay, False, sink == operator_source), []).append(fid)
            else:
                exclusions.append((fid, 'read', 'It names no record it reads, so no class is its resource.'))
        elif kind == 'adapter':
            adapters.append({'flow': fid, 'to': sink, 'payload': pay or None, 'classes': classes_on(fid, 'writes'),
                             'reason': f"{svc.get('name')} calls an outside system. An adapter call is not an operation of this API."})
        else:
            exclusions.append((fid, 'outside', f'{src} to {sink} does not pass {svc.get("name")}.'))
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


def build_doc(spec, up, built=None, tooling=None, stamp=None):
    """The API design of the spec. Raises BuildError when the spec names something upstream does not hold."""
    check_spec_types(spec)
    if spec.get('_schema') != SPEC_SCHEMA:
        raise BuildError('API.S1', f'the spec _schema is not {SPEC_SCHEMA}')
    stamp = stamp or stamp_now()
    svc = dct(spec.get('service'))
    process, base = svc.get('process'), svc.get('base_path', '')
    paths_rule = {k: v for k, v in dct(spec.get('paths')).items() if not k.startswith('_')}
    hook_prefix = paths_rule.get('hook_prefix', '')
    tenant = paths_rule.get('tenant_prefix', '').strip('/')
    res_names = {k: v for k, v in dct(spec.get('resource_names')).items() if not k.startswith('_')}
    schemes = lst(spec.get('auth_schemes'))
    scheme_ids = {a.get('id') for a in schemes}
    auth_map = dct(spec.get('auth_by_source'))
    idem_default = dct(spec.get('idempotency'))
    idem_by_flow = dct(spec.get('idempotency_by_flow'))
    page = dct(spec.get('pagination'))
    page_params = [p for p in lst(page.get('params')) if isinstance(p, dict)]
    update_words = [w.lower() for w in strs(spec.get('update_words'))]
    overrides = {k: v for k, v in dct(spec.get('path_overrides')).items() if not k.startswith('_')}
    reasons = {k: v for k, v in dct(spec.get('no_interface_reasons')).items() if not k.startswith('_')}
    built_match = {k: v for k, v in dct(spec.get('built_match')).items() if not k.startswith('_')}
    built_routes = {k: v for k, v in dct(spec.get('built_routes')).items() if not k.startswith('_')}
    routes = read_built(built) if built is not None else []
    transport = dct(svc.get('transport'))
    t_sources = [s for s in lst(transport.get('sources')) if isinstance(s, dict)]
    t_value = transport.get('value') if t_sources else None
    err_schema = dct(spec.get('error_schema'))
    row_id = dct(spec.get('row_id'))

    for e in lst(spec.get('errors')):
        bad = [k for k in dct(e.get('when')) if k not in WHEN_KEYS]
        if bad:
            raise BuildError('API.S1', f"{e.get('id')} when names {', '.join(bad)}, which is not one of {', '.join(WHEN_KEYS)}")

    def auth_of(src):
        a = auth_map.get(src) or (auth_map.get('P.*') if is_process(src) else auth_map.get('EXT.*'))
        if a and a not in scheme_ids:
            raise BuildError('API.R20', f'auth_by_source gives {src} the scheme {a}, which auth_schemes lacks')
        return a

    built_class_of_flow = {fid: built_routes[cmd] for cmd, fid in built_match.items() if fid and built_routes.get(cmd)}

    def ordered(fid, out):
        """A built command that serves the flow keeps its class. Else the owner class of the function's operation, so one
        function writes through one owner class."""
        picks = [built_class_of_flow.get(fid)] + [up.op_of_fn[g][0] for g in up.fn_by_flow.get(fid, []) if g in up.op_of_fn]
        for pick in picks:
            if pick in out:
                return [pick] + [c for c in out if c != pick]
        return out

    def classes_on(fid, side):
        recs = strs(up.flows.get(fid, {}).get('_notes', {}).get(side))
        out = []
        for r in recs:
            for cid, c in up.classes.items():
                if fid in strs(dct(c.get('flows')).get(side)) and r in strs(c.get('records')) and cid not in out:
                    out.append(cid)
        out += [cid for cid, c in up.classes.items() if fid in strs(dct(c.get('flows')).get(side)) and cid not in out]
        return ordered(fid, out) if side == 'writes' else out

    def resource_word(cid):
        if cid not in res_names:
            raise BuildError('API.R40', f'{cid} is the resource of an operation and has no word in resource_names')
        return res_names[cid]

    groups, adapters, exclusions = group_flows(up, classes_on, spec)

    schemas = collections.OrderedDict()

    def class_schema(cid):
        c = up.classes[cid]
        name = pascal(c.get('name') or cid)
        if cid not in schemas:
            fs = [field(row_id['name'], True, transport=row_id.get('reason'))] if row_id.get('name') else []
            for a in lst(c.get('attributes')):
                if isinstance(a, dict):
                    fs.append(field(a.get('name'), a.get('required', True), a.get('id'), typed=type_of_attribute(up, a)))
            schemas[cid] = {'name': name, 'class': cid, 'description': c.get('definition') or '', 'fields': fs}
        return schemas[cid]['name']

    used, ops = set(), []

    def mk_path(method, cid, pay, hook, operator, src):
        res = resource_word(cid)
        if hook:
            return f"{hook_prefix}/{slug(up.names.get(src, src))}/{slug(pay)}"
        start = f'{base}/{tenant}' if operator and tenant else base
        p0 = start if operator and tenant and tenant.split('/')[0] == res else f'{start}/{res}'
        if (method, p0) not in used:
            return p0
        sub = slug(pay)
        for w in res.split('-'):
            sub = re.sub(rf"(^|-){re.escape(w.rstrip('s'))}s?(-|$)", r'\1', sub).strip('-')
        sub = sub or slug(pay)
        p, k = f'{p0}/{sub}', 2
        while (method, p) in used:
            p, k = f'{p0}/{sub}-{k}', k + 1
        return p

    def errors_of(o, pay):
        return [e['id'] for e in lst(spec.get('errors')) if applies(dct(e.get('when')), o, pay)]

    def idempotency_of(method, first):
        if method not in WRITES:
            return {'kind': 'none', 'fields': [], 'reason': 'A read changes nothing.'}
        i = dct(idem_by_flow.get(first)) or idem_default
        return {'kind': i.get('kind', 'none'), 'fields': strs(i.get('fields')), 'reason': i.get('reason')}

    for (method, cid, pay, hook, operator), fl in groups.items():
        es = [up.flows[f] for f in fl]
        srcs = sorted({e.get('source') for e in es})
        sinks = sorted({e.get('sink') for e in es})
        callers = srcs if method == 'POST' else sinks
        path = overrides.get(fl[0]) or mk_path(method, cid, pay, hook, operator, srcs[0])
        used.add((method, path))
        res = resource_word(cid)
        writers = sorted({c for f in fl for c in classes_on(f, 'writes')}, key=id_key)
        readers = sorted({c for f in fl for c in classes_on(f, 'reads')}, key=id_key)
        if method == 'GET':
            kind = 'query'
        else:
            kind = 'create' if classes_on(fl[0], 'writes') else 'action'
            names = ' '.join(str(e.get('name', '')).lower() for e in es)
            if kind == 'create' and up.classes[cid].get('kind') != 'event' and any(w in names for w in update_words):
                kind = 'update'
        idem = idempotency_of(method, fl[0])
        auth = sorted({a for a in (auth_of(c) for c in callers) if a})
        fns = sorted({g for f in fl for g in up.fn_by_flow.get(f, [])}, key=id_key)
        n2 = up.interfaces_of(fl)
        want = {cid} | set(writers if method == 'POST' else readers)
        cops = []
        for g in fns:
            if g in up.op_of_fn:
                owner, co = up.op_of_fn[g]
                writes = set(strs(co.get('writes'))) | {w for x in lst(co.get('other_classes')) for w in strs(dct(x).get('writes'))}
                if ({owner} | {dct(x).get('class') for x in lst(co.get('other_classes'))}) & want and (method == 'GET' or writes & set(fl)):
                    cops.append(co['id'])
        o = {'id': None, 'operation_id': None, 'method': method, 'path': path, 'version': svc.get('version'),
             'resource': cid, 'resource_name': up.classes[cid].get('name'), 'kind': kind,
             'summary': es[0].get('name') if len(es) == 1 else f"{es[0].get('name')}, and {len(es) - 1} more flows with the {pay} shape",
             'callers': callers, 'auth': auth, 'auth_reason': None, 'transport': t_value, 'transport_sources': t_sources if t_value else [],
             'path_params': [{'name': x, 'type': 'string'} for x in PARAM.findall(path)],
             'query_params': [{'name': p.get('name'), 'type': p.get('type')} for p in page_params] if method == 'GET' else [],
             'request': None, 'responses': [], 'errors': [], 'error_schema': err_schema.get('name'),
             'idempotency': idem, 'pagination': None, 'status': 'proposed', 'built_at': None, 'built_command': None,
             'also_writes': [c for c in writers if c != cid] if method == 'POST' else [],
             'also_reads': [c for c in readers if c != cid],
             'trace': {'use_cases': [up.uc_id(n) for n in sorted({uc_key(u) for e in es for u in lst(e['_notes'].get('use_cases'))} - {None})],
                       'flows': list(fl), 'functions': fns, 'n2_interfaces': n2, 'class_operations': sorted(set(cops), key=id_key),
                       'failure_modes': [r['id'] for r in up.fmea_rows if dct(r.get('target')).get('ref') in n2]},
             'no_interface_reason': None if n2 else reasons.get(fl[0]), 'estimate': [] if t_value else ['transport'],
             '_payload': pay}
        if method == 'GET':
            o['responses'] = [{'status': 200, 'schema': None, 'list': True, 'fields': flow_fields(up, fl, [cid] + readers), 'reason': None}]
            o['pagination'] = {'kind': 'cursor', 'params': [p.get('name') for p in page_params], 'next': page.get('next'), 'reason': None}
        else:
            fields = flow_fields(up, fl, [cid] + writers)
            if idem['kind'] == 'key':
                fields += [field(k, True, transport=idem.get('reason')) for k in idem['fields'] if k not in {f['name'] for f in fields}]
            o['request'] = {'fields': fields}
            name = class_schema(cid)
            if kind == 'create':
                o['responses'] = [{'status': 201, 'schema': name, 'list': False, 'fields': None, 'reason': None}]
                if idem['kind'] == 'key':
                    o['responses'].append({'status': 200, 'schema': name, 'list': False, 'fields': None,
                                           'reason': f"Replay of the same {', '.join(idem['fields'])}."})
            else:
                o['responses'] = [{'status': 200, 'schema': name, 'list': False, 'fields': None, 'reason': None}]
        ops.append(o)

    # Built routes: a paired route marks its operation built and keeps its path. Every other route is a built operation.
    matched = {}
    for r in routes:
        fid = built_match.get(r['command'])
        if not fid:
            continue
        target = next((o for o in ops if fid in o['trace']['flows']), None)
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
    for r in routes:
        if built_match.get(r['command']):
            continue
        cid, m = built_routes.get(r['command']), r['method']
        if cid is not None and cid not in up.classes:
            raise BuildError('API.R25', f"built_routes gives {r['command']} the class {cid}, which the class model lacks")
        scanned = sorted({str(x).split()[0] for x in strs(r.get('route_auth')) + strs(r.get('handler_checks')) if str(x).split()[0] in scheme_ids})
        body = strs(r.get('body_fields'))
        idem = idempotency_of(m, None)
        if m in WRITES and not (idem['kind'] == 'key' and set(idem['fields']) <= set(body)):
            idem = {'kind': 'none', 'fields': [], 'reason': None}
        attrs = {a.get('name'): a.get('id') for a in lst(up.classes.get(cid, {}).get('attributes')) if isinstance(a, dict)}
        o = {'id': None, 'operation_id': camel(*r['command'].split('.')), 'method': m, 'path': r['path'], 'version': svc.get('version'),
             'resource': cid, 'resource_name': up.classes[cid].get('name') if cid else None,
             'kind': 'query' if m == 'GET' else ('delete' if m == 'DELETE' else 'action'), 'summary': f"Built command {r['command']}",
             'callers': [], 'auth': scanned, 'auth_reason': None, 'transport': t_value, 'transport_sources': t_sources if t_value else [],
             'path_params': [{'name': x, 'type': 'string'} for x in PARAM.findall(r['path'])], 'query_params': [],
             'request': {'fields': [field(b, False, attrs.get(b)) for b in body]} if m in BODY else None,
             'responses': ([{'status': 204, 'schema': None, 'list': False, 'fields': None, 'reason': f"The built route {r['command']} answers no body."}]
                           if m == 'DELETE' else [{'status': 200, 'schema': class_schema(cid) if cid else None, 'list': False, 'fields': None, 'reason': None}]),
             'errors': [], 'error_schema': err_schema.get('name'), 'idempotency': idem, 'pagination': None, 'status': 'built',
             'built_at': r.get('route_at'), 'built_command': r['command'], 'also_writes': [], 'also_reads': [],
             'trace': {'use_cases': [], 'flows': [], 'functions': [], 'n2_interfaces': [], 'class_operations': [], 'failure_modes': []},
             'no_interface_reason': None, 'estimate': [] if t_value else ['transport'], '_payload': None}
        ops.append(o)

    # IDs, operation IDs and paths, after the built paths land.
    built_paths = {(o['method'], o['path']) for o in ops if o['status'] == 'built'}
    seen = collections.Counter()
    for n, o in enumerate(ops, 1):
        o['id'] = f'API.{n:03d}'
        if o['status'] != 'built' and (o['method'], o['path']) in built_paths:
            o['path'] = o['path'].rstrip('/') + '/' + slug(o['summary'].split(',')[0])[:40].strip('-')
            o['path_params'] = [{'name': x, 'type': 'string'} for x in PARAM.findall(o['path'])]
        if o['operation_id'] is None:
            res = res_names.get(o['resource'], 'items')
            hook = bool(hook_prefix) and o['path'].startswith(hook_prefix + '/')
            o['operation_id'] = (camel('post', 'hook' if hook else '', res, o['_payload'] or 'list') if o['method'] == 'POST'
                                 else camel(o['method'].lower(), res, o['_payload'] or ''))
        seen[o['operation_id']] += 1
        if seen[o['operation_id']] > 1:
            o['operation_id'] += str(seen[o['operation_id']])
        o['errors'] = errors_of(o, o['_payload'])
        o.pop('_payload')

    errors = []
    for e in lst(spec.get('errors')):
        words = [w.lower() for w in strs(e.get('fm_words'))]
        fms = [r['id'] for r in up.fmea_rows
               if any(w in (str(r.get('failure_mode', '')) + ' ' + str(r.get('potential_cause', ''))).lower() for w in words)]
        srcs = [s for s in lst(e.get('sources')) if isinstance(s, dict)]
        errors.append({'id': e.get('id'), 'http_status': e.get('http_status'), 'code': e.get('code'), 'meaning': e.get('meaning'),
                       'failure_modes': fms, 'sources': srcs, 'when': dct(e.get('when')), 'estimate': [] if fms or srcs else ['cite']})
    schema_list = [{'id': f'SC.{n:02d}', **s} for n, s in enumerate(schemas.values(), 1)]
    schema_list.append({'id': f'SC.{len(schema_list) + 1:02d}', 'name': err_schema.get('name') or 'Error', 'class': None,
                        'description': err_schema.get('description') or '',
                        'fields': [field(f.get('name'), f.get('required', True), transport=f.get('reason'))
                                   for f in lst(err_schema.get('fields')) if isinstance(f, dict)]})
    doc = collections.OrderedDict([
        ('_schema', DOC_SCHEMA), ('produced_by', 'skills/api-design/scripts/api_design.py build'), ('produced_at', stamp),
        ('requested_by', spec.get('requested_by')), ('spec_sha256', SC.sha256_canonical(spec)),
        ('upstream', {s: up.pin(s) for s in UPSTREAM}),
        ('built_handlers', {'sha256': SC.sha256_canonical(built)} if built is not None else None),
        ('tooling', {'sha256': SC.sha256_canonical(tooling)} if tooling is not None else None),
        ('service', {'name': svc.get('name'), 'process': process, 'definition': svc.get('definition', ''),
                     'transport': {'value': transport.get('value'), 'sources': t_sources}}),
        ('scope', spec.get('scope')), ('version', svc.get('version')), ('base_path', base), ('people', strs(spec.get('people'))),
        ('auth_schemes', [{**copy.deepcopy(a), 'estimate': [] if lst(dct(a).get('sources')) else ['cite']} for a in schemes]), ('errors', errors), ('error_schema', err_schema.get('name') or 'Error'),
        ('paths', paths_rule), ('resource_names', res_names), ('max_static_depth', spec.get('max_static_depth')),
        ('pagination', {'rule': page.get('rule'), 'params': [p.get('name') for p in page_params], 'next': page.get('next')}),
        ('operations', ops), ('schemas', schema_list),
        ('adapter_calls', [{'id': f'AC.{n:02d}', **a} for n, a in enumerate(adapters, 1)]),
        ('exclusions', [{'id': f'EX.{n:02d}', 'flow': f, 'class': k, 'reason': why} for n, (f, k, why) in enumerate(exclusions, 1)]),
        ('non_api_interfaces', [{'id': f'NA.{n:02d}', 'interface': x.get('interface'), 'transport': x.get('transport'), 'reason': x.get('reason'),
                                 **({'contract': x['contract']} if 'contract' in x else {})}
                                for n, x in enumerate(lst(spec.get('non_api_interfaces')), 1) if isinstance(x, dict)])])
    doc = json.loads(json.dumps(doc))
    problems = schema_problems(doc)
    if problems:
        raise BuildError('API.S1', 'the design breaks the stage schema: ' + '; '.join(problems[:5]))
    clashes = method_and_path_are_unique(Ctx(doc, up))
    if clashes:
        raise BuildError('API.R10', 'two operations share one method and path: ' + '; '.join(clashes))
    for o in ops:
        statuses = [e['http_status'] for e in errors if e['id'] in o['errors']]
        if len(statuses) != len(set(statuses)):
            raise BuildError('API.R17', f"{o['id']} lists two errors with one status, which one OpenAPI response cannot hold")
    oas_errors = oas_problems(openapi_doc(doc))
    if oas_errors:
        raise BuildError('API.R23', 'the OpenAPI file built from the design breaks the OpenAPI 3.1 schema: ' + '; '.join(oas_errors[:3]))
    return doc


# The two exports, built from the JSON alone.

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


def openapi_doc(doc):
    """The OpenAPI 3.1 document of the design. Every operation, schema and error comes from the JSON."""
    schemes = {a.get('id'): a for a in lst(doc.get('auth_schemes')) if isinstance(a, dict)}
    sec = {}
    for a in schemes.values():
        if a.get('type') == 'http':
            sec[scheme_key(a)] = {'type': 'http', 'scheme': a.get('scheme') or 'bearer', 'description': a.get('who', '')}
        else:
            sec[scheme_key(a)] = {'type': 'apiKey', 'in': 'header', 'name': str(a.get('header', '')).split(':')[0].strip(),
                                  'description': a.get('who', '')}
    errors = {e.get('id'): e for e in lst(doc.get('errors')) if isinstance(e, dict)}
    error_name = doc.get('error_schema') or 'Error'
    comps = {'schemas': {}, 'responses': {}, 'securitySchemes': sec}
    for s in lst(doc.get('schemas')):
        if isinstance(s, dict):
            comps['schemas'][s.get('name')] = {**object_schema(s.get('fields')), 'description': s.get('description', ''), 'x-prd-id': s.get('id')}
    for e in errors.values():
        comps['responses'][e.get('code')] = {'description': f"{e.get('code')}: {e.get('meaning')}", 'x-prd-id': e.get('id'),
                                             'content': {'application/json': {'schema': {'$ref': f'#/components/schemas/{error_name}'}}}}
    paths = collections.OrderedDict()
    for o in lst(doc.get('operations')):
        if not isinstance(o, dict):
            continue
        item = paths.setdefault(o.get('path'), {})
        params = [{'name': p.get('name'), 'in': 'path', 'required': True, 'schema': {'type': p.get('type') or 'string'}}
                  for p in lst(o.get('path_params')) if isinstance(p, dict)]
        params += [{'name': p.get('name'), 'in': 'query', 'required': False, 'schema': {'type': p.get('type') or 'string'}}
                   for p in lst(o.get('query_params')) if isinstance(p, dict)]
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
        entry = {'operationId': o.get('operation_id'), 'summary': o.get('summary'), 'tags': [o.get('resource_name') or 'none'],
                 'security': [{scheme_key(schemes[a]): []} for a in strs(o.get('auth')) if a in schemes]}
        if params:
            entry['parameters'] = params
        req = o.get('request')
        if isinstance(req, dict) and lst(req.get('fields')):
            entry['requestBody'] = {'required': True, 'content': {'application/json': {'schema': object_schema(req['fields'])}}}
        entry['responses'] = resp
        entry['x-prd-id'] = o.get('id')
        item[str(o.get('method', '')).lower()] = entry
    svc = dct(doc.get('service'))
    return {'openapi': '3.1.0', 'info': {'title': svc.get('name') or 'API', 'version': str(doc.get('version') or ''),
                                         'description': svc.get('definition') or ''},
            'paths': paths, 'components': comps}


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


def markdown(doc):
    """The markdown view of the design. Each operation, schema and error is one table row, keyed by its ID."""
    ops = [o for o in lst(doc.get('operations')) if isinstance(o, dict)]
    svc = dct(doc.get('service'))
    L = [f"# API design: {svc.get('name')}", '',
         f"Built by `{doc.get('produced_by')}` at {doc.get('produced_at')}. Every table below comes from the JSON file of the stage.", '',
         f"{svc.get('definition', '')}", '', '## Counts', '',
         md_table(['Item', 'Count'], [
             ['operations', len(ops)], ['built operations', sum(1 for o in ops if o.get('status') == 'built')],
             ['schemas', len(lst(doc.get('schemas')))], ['errors', len(lst(doc.get('errors')))],
             ['auth schemes', len(lst(doc.get('auth_schemes')))], ['interfaces with no operation', len(lst(doc.get('non_api_interfaces')))],
             ['adapter calls', len(lst(doc.get('adapter_calls')))], ['flows that do not pass the API', len(lst(doc.get('exclusions')))],
             ['operations with transport marked Estimate', sum(1 for o in ops if 'transport' in strs(o.get('estimate')))]]),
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
         '', '## Interfaces with no operation', '',
         md_table(['Record', 'Interface', 'Transport', 'Reason'],
                  [[x.get('id'), x.get('interface'), x.get('transport'), x.get('reason')] for x in lst(doc.get('non_api_interfaces')) if isinstance(x, dict)]),
         '', '## Adapter calls', '',
         md_table(['Record', 'Flow', 'To', 'Payload', 'Reason'],
                  [[x.get('id'), x.get('flow'), x.get('to'), x.get('payload'), x.get('reason')] for x in lst(doc.get('adapter_calls')) if isinstance(x, dict)]),
         '', '## Flows that do not pass the API', '',
         md_table(['Record', 'Flow', 'Class', 'Reason'],
                  [[x.get('id'), x.get('flow'), x.get('class'), x.get('reason')] for x in lst(doc.get('exclusions')) if isinstance(x, dict)])]
    return '\n'.join(L) + '\n'


MD_SECTIONS = {'## Operations': ('operations', re.compile(r'^API\.\d+$')), '## Schemas': ('schemas', re.compile(r'^SC\.\d+$')),
               '## Errors': ('errors', re.compile(r'^ERR\.\d+$'))}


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


# The checks.

_VALIDATORS = {}


def oas_validator():
    if 'oas' not in _VALIDATORS:
        js = load_jsonschema()
        if SC.sha256_bytes(OAS_SCHEMA) != OAS_SHA256:
            raise SC.BadInput(f'{OAS_PATH} does not have its pinned sha256 {OAS_SHA256}')
        with open(OAS_SCHEMA) as f:
            _VALIDATORS['oas'] = js.Draft202012Validator(json.load(f))
    return _VALIDATORS['oas']


def oas_problems(oas):
    """Every way the OpenAPI document breaks the pinned OpenAPI 3.1 schema, as read by jsonschema."""
    errs = sorted(oas_validator().iter_errors(oas), key=lambda e: [str(p) for p in e.absolute_path])
    return [f'{pointer(list(e.absolute_path))}: {e.message[:300]}' for e in errs]


def doc_validator():
    if 'doc' not in _VALIDATORS:
        js = load_jsonschema()
        with open(SCHEMA) as f:
            _VALIDATORS['doc'] = js.Draft7Validator(SC.zod_view(json.load(f)))
    return _VALIDATORS['doc']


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


def ref_problems(oas):
    out = []

    def resolve(ref):
        node = oas
        for part in ref[2:].split('/'):
            part = part.replace('~1', '/').replace('~0', '~')
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return False
        return True

    def walk(v, path):
        if isinstance(v, dict):
            ref = v.get('$ref')
            if isinstance(ref, str) and not (ref.startswith('#/') and resolve(ref)):
                out.append(f'{pointer(path)}: {ref}')
            for k, x in v.items():
                walk(x, path + [k])
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, path + [i])
    walk(oas, [])
    return out


class Ctx:
    """The design, its upstream and its project inputs, read once for every rule."""

    def __init__(self, doc, up, openapi=None, markdown_text=None, built=None, tooling=None):
        self.doc, self.up, self.openapi, self.markdown, self.tooling_raw = doc, up, openapi, markdown_text, tooling
        self.built = read_built(built) if built is not None else None
        self.tooling = tooling_ids(tooling) if tooling is not None else None
        self.ops = [o for o in lst(doc.get('operations')) if isinstance(o, dict)]
        self._names = {}
        for key in LISTS:
            for i, rec in enumerate(lst(doc.get(key))):
                if isinstance(rec, dict):
                    self._names[id(rec)] = rec['id'] if isinstance(rec.get('id'), str) else f'{key}/{i}'
        self.schemas = {s.get('name'): s for s in lst(doc.get('schemas')) if isinstance(s, dict)}
        self.errors = {e.get('id'): e for e in lst(doc.get('errors')) if isinstance(e, dict)}
        self.schemes = {a.get('id') for a in lst(doc.get('auth_schemes')) if isinstance(a, dict)}
        svc = dct(doc.get('service'))
        self.process = svc.get('process')
        self.people = set(strs(doc.get('people')))
        self.base = doc.get('base_path') if isinstance(doc.get('base_path'), str) else ''
        self.paths_rule = dct(doc.get('paths'))
        self.res_names = dct(doc.get('resource_names'))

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
            by[uc_key(u)].append(fid)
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
    by, cited = use_case_flows(x), {uc_key(u) for o in x.ops for u in x.trace(o, 'use_cases')}
    return [uid for n, uid in sorted(x.up.use_cases.items())
            if any(x.flow_class(f) in ('request', 'read') for f in by.get(n, [])) and n not in cited]


def use_case_is_cited_by_flow(x):
    blocked = no_use_cases(x)
    if blocked:
        return blocked
    by = use_case_flows(x)
    return [uid for n, uid in sorted(x.up.use_cases.items()) if not by.get(n)]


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
                if len(sa) != len(sb):
                    continue
                if all(p == q or p.startswith('{') or q.startswith('{') for p, q in zip(sa, sb)) \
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
            if not {s for s in x.statuses(o) if isinstance(s, int) and 200 <= s < 300} & SUCCESS.get(o.get('method'), set())]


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


def compare(json_items, file_items, what, where):
    a, b = collections.Counter(json_items), collections.Counter(file_items)
    return [f'{what(k)} is in the JSON {a[k]} times and in {where} {b[k]} times' for k in sorted(set(a) | set(b), key=str) if a[k] != b[k]]


def openapi_matches_json(x):
    if x.openapi is None:
        return NotRun('no --openapi input, so its operations are not compared')
    oas = dct(x.openapi)
    out = compare([(o.get('method'), o.get('path')) for o in x.ops],
                  [(str(m).upper(), p) for p, item in dct(oas.get('paths')).items() for m in dct(item)
                   if str(m).lower() in ('get', 'put', 'post', 'delete', 'patch', 'options', 'head', 'trace')],
                  lambda k: f'{k[0]} {k[1]}', 'the OpenAPI file')
    comps = dct(oas.get('components'))
    out += compare(list(x.schemas), list(dct(comps.get('schemas'))), lambda k: f'schema {k}', 'the OpenAPI file')
    out += compare([e.get('code') for e in x.errors.values()], list(dct(comps.get('responses'))), lambda k: f'error {k}', 'the OpenAPI file')
    return out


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
    known = {uc_key(u) for u in x.up.use_cases.values()}
    return [x.name(o) for o in x.ops if any(uc_key(u) not in known for u in x.trace(o, 'use_cases'))]


def flow_cite_exists(x):
    return [x.name(o) for o in x.ops if any(f not in x.up.flows for f in x.trace(o, 'flows'))]


def other_cites_exist(x):
    up, out = x.up, []
    fm = up.ids('fmea')

    def bad_cite(c):
        return 'stage' in c and (c.get('stage') not in UPSTREAM or c.get('id') not in up.ids(c.get('stage')))

    for o in x.ops:
        bad = (o.get('resource') is not None and o.get('resource') not in up.classes) \
            or any(g not in up.functions for g in x.trace(o, 'functions')) \
            or any(i not in up.ids('interface-matrix') for i in x.trace(o, 'n2_interfaces')) \
            or any(c not in up.class_ops for c in x.trace(o, 'class_operations')) \
            or any(f not in fm for f in x.trace(o, 'failure_modes')) \
            or any(bad_cite(dct(c)) for c in lst(o.get('transport_sources')))
        if bad:
            out.append(x.name(o))
    for e in lst(x.doc.get('errors')):
        if isinstance(e, dict) and any(f not in fm for f in strs(e.get('failure_modes'))):
            out.append(x.name(e))
    for owner, c in x.cites():
        if owner != 'service' and not str(owner).startswith('API.') and bad_cite(c) and owner not in out:
            out.append(owner)
    if any(bad_cite(c) for owner, c in x.cites() if owner == 'service'):
        out.append('service')
    for n in lst(x.doc.get('non_api_interfaces')):
        if dct(n).get('interface') not in up.ids('interface-matrix'):
            out.append(x.name(n))
    for key in ('adapter_calls', 'exclusions'):
        for a in lst(x.doc.get(key)):
            if dct(a).get('flow') not in up.flows:
                out.append(x.name(a))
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
        req = x.request_fields(o)
        inline = []
        for r in lst(o.get('responses')):
            r = dct(r)
            if isinstance(r.get('fields'), list):
                inline += [f for f in r['fields'] if isinstance(f, dict)]
            elif r.get('status') != 204 and not isinstance(r.get('schema'), str):
                inline = None
                break
        if req is None or inline is None or any(not field_ok(x, f) for f in req + inline):
            out.append(x.name(o))
    for s in x.schemas.values():
        if any(not field_ok(x, dct(f)) for f in lst(s.get('fields'))):
            out.append(x.name(s))
    return out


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
        segs = x.segments(o.get('path'))
        word = x.res_names.get(o.get('resource'))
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
    out = compare([x.name(o) for o in x.ops], ids['operations'], str, 'the markdown')
    out += compare([s.get('id') for s in x.schemas.values()], ids['schemas'], str, 'the markdown')
    out += compare(list(x.errors), ids['errors'], str, 'the markdown')
    return out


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
    out = []
    for e in lst(x.doc.get('errors')):
        if isinstance(e, dict) and not strs(e.get('failure_modes')) and not lst(e.get('sources')) and 'cite' not in strs(e.get('estimate')):
            out.append(x.name(e))
    for a in lst(x.doc.get('auth_schemes')):
        if isinstance(a, dict) and not lst(a.get('sources')) and 'cite' not in strs(a.get('estimate')):
            out.append(x.name(a))
    return out


CHECKS = collections.OrderedDict([('API.S1', r_s1), ('API.S1.root', r_s1_root)] + [
    ('API.R1', operation_cites_use_case),
    ('API.R2', operation_cites_flow),
    ('API.R3', internal_flow_cites_interface),
    ('API.R4', service_use_case_has_operation),
    ('API.R5', use_case_is_cited_by_flow),
    ('API.R6', flow_maps_to_operation),
    ('API.R7', exclusion_holds_no_service_flow),
    ('API.R8', operation_id_is_camel_case),
    ('API.R9', operation_id_is_unique),
    ('API.R10', method_and_path_are_unique),
    ('API.R11', paths_match_no_common_url),
    ('API.R12', path_parameters_are_declared),
    ('API.R13', write_has_request_fields),
    ('API.R14', response_names_fields),
    ('API.R15', success_status_follows_method),
    ('API.R16', create_answers_201),
    ('API.R17', errors_are_listed),
    ('API.R18', auth_operation_returns_401),
    ('API.R19', auth_operation_returns_403),
    ('API.R20', auth_schemes_are_declared),
    ('API.R21', collection_read_is_paginated),
    ('API.R22', static_depth_is_bounded),
    ('API.R23', openapi_validates),
    ('API.R24', openapi_matches_json),
    ('API.R25', resource_is_a_class),
    ('API.R26', class_is_reached_by_operation),
    ('API.R27', get_hides_personal_data),
    ('API.R28', outbound_flow_hides_personal_data),
    ('API.R29', get_writes_no_record),
    ('API.R30', built_operation_has_route),
    ('API.R31', interface_is_cited),
    ('API.R32', operation_cites_interface),
    ('API.R33', use_case_cite_exists),
    ('API.R34', flow_cite_exists),
    ('API.R35', other_cites_exist),
    ('API.R36', field_cites_class_model),
    ('API.R37', error_is_returned),
    ('API.R38', write_states_idempotency),
    ('API.R39', classes_share_no_resource_word),
    ('API.R40', operation_uses_resource_word),
    ('API.R41', markdown_matches_json),
    ('API.R42', openapi_refs_resolve),
    ('API.R43', transport_has_source),
    ('API.R44', tooling_cite_resolves),
    ('API.R45', error_and_auth_cite_source)])


def evaluate(doc, up, openapi=None, markdown=None, built=None, tooling=None, rules=None):
    """{rule ID: failing evidence or NotRun} for every rule. A rule that cannot read the file fails itself."""
    x = Ctx(doc, up, openapi, markdown, built, tooling)
    out = collections.OrderedDict()
    for rid, fn in CHECKS.items():
        if rules and rid not in rules:
            continue
        try:
            out[rid] = fn(x)
        except Exception as e:  # noqa: BLE001 - a malformed record fails the rule that reads it, the others still run
            out[rid] = [f'the rule cannot read the file: {e.__class__.__name__}: {e}']
    return out


def owner(evidence):
    m = re.match(r'[^:\s]+', str(evidence))
    return m.group(0) if m else str(evidence)


def report_rules(report, results):
    changed = set(report.changed)
    for rid, v in results.items():
        cls = RULES[rid]
        if isinstance(v, NotRun):
            report.not_run(rid, rid, cls, v.reason)
        elif cls == 'record':
            report.rule(rid, rid, 'record', [e for e in v if owner(e) in changed])
            report.rule(rid + '.baseline', rid, 'stage', [e for e in v if owner(e) not in changed])
        else:
            report.rule(rid, rid, 'stage', v)


def contract_check(args, report):
    load_jsonschema()
    doc = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(doc, dict):
        raise SC.BadInput('the API design file must be a JSON object')
    up = Upstream.from_copies(args.upstream)
    oas = SC.read_json(args.openapi, '--openapi') if args.openapi else None
    md = None
    if args.markdown:
        try:
            md = Path(args.markdown).read_text()
        except OSError as e:
            raise SC.BadInput(f'--markdown {args.markdown} cannot be read: {e.strerror}')
    built = SC.read_json(args.built_handlers, '--built-handlers') if args.built_handlers else None
    tooling = SC.read_json(args.tooling, '--tooling') if args.tooling else None
    report.source(SCHEMA_PATH, '', SC.sha256_bytes(SCHEMA))
    report.source(OAS_PATH, OAS_URL, OAS_SHA256)
    results = evaluate(doc, up, oas, md, built, tooling)
    report_rules(report, results)
    for rid, v in results.items():
        if not isinstance(v, NotRun):
            for e in v[:8]:
                print(f'{rid} {e}')


KINDS = {'API.': 'operation', 'SC.': 'schema', 'ERR.': 'error', 'AUTH.': 'auth_scheme', 'AC.': 'adapter_call',
         'EX.': 'exclusion', 'NA.': 'non_api_interface'}


def contract_apply(records, args):
    """Problems of the records of one change. Each record meets its schema and the rules that read no other record."""
    js = load_jsonschema()
    with open(SCHEMA) as f:
        schema = SC.zod_view(json.load(f))
    problems = SC.record_shape_problems(records, ID_PATTERN)
    for r in records:
        if not isinstance(r, dict) or r.get('action') == 'retire' or r.get('kind') == 'stage_effect':
            continue
        rid = str(r.get('id', ''))
        if rid.startswith('EFF.'):
            continue
        body = {**dct(r.get('body')), 'id': rid}
        if rid.startswith('RN.'):
            if not re.fullmatch(r'[a-z][a-z0-9-]*', str(body.get('word', ''))):
                problems.append(f'{rid}: a resource name record holds word, lower case words joined by hyphens')
            continue
        kind = next((k for p, k in KINDS.items() if rid.startswith(p)), None)
        if kind is None:
            continue
        v = js.Draft7Validator({**schema['definitions'][kind], 'definitions': schema['definitions']})
        for e in sorted(v.iter_errors(body), key=lambda e: [str(p) for p in e.absolute_path]):
            problems.append(f"{rid}: field {pointer(list(e.absolute_path))}: {e.message[:200]}")
        if kind == 'operation':
            one = {'operations': [body], 'schemas': [], 'errors': [], 'auth_schemes': []}
            x = Ctx(one, None)
            for rule, fn in (('API.R8', operation_id_is_camel_case), ('API.R12', path_parameters_are_declared), ('API.R13', write_has_request_fields), ('API.R15', success_status_follows_method), ('API.R16', create_answers_201),
                             ('API.R38', write_states_idempotency), ('API.R43', transport_has_source)):
                try:
                    if fn(x):
                        problems.append(f'{rid}: {rule} fails')
                except Exception as e:  # noqa: BLE001
                    problems.append(f'{rid}: {rule} cannot read the record: {e.__class__.__name__}')
        if kind == 'schema' and any(not (dct(f).get('attribute') or dct(f).get('association') or dct(f).get('transport'))
                                    for f in lst(body.get('fields'))):
            problems.append(f'{rid}: API.R36 a field cites no attribute or association and gives no transport reason')
    return problems


# Commands.

def stamp_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def stamp_of(value):
    if value is None:
        return stamp_now()
    if not STAMP.match(value):
        raise SC.BadInput(f'--stamp wants YYYYMMDDTHHMMSSZ, got {value}')
    return value


def build(argv):
    ap = argparse.ArgumentParser(prog='api_design.py build')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--upstream', action='append', default=[])
    ap.add_argument('--built-handlers')
    ap.add_argument('--tooling')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        load_jsonschema()
        stamp = stamp_of(a.stamp)
        spec = SC.read_json(a.spec, '--spec')
        up = Upstream.from_copies(SC.upstream_paths(a.upstream))
        built = SC.read_json(a.built_handlers, '--built-handlers') if a.built_handlers else None
        tooling = SC.read_json(a.tooling, '--tooling') if a.tooling else None
        if tooling is not None:
            tooling_ids(tooling)
        out = os.path.join(a.out_dir, f'api-design-v1-{stamp}.json')
        targets = (out, os.path.join(a.out_dir, f'openapi-{stamp}.json'), os.path.join(a.out_dir, f'api-design-{stamp}.md'))
        for p in targets:
            if os.path.exists(p):
                raise SC.BadInput(f'refusing to overwrite {p}')
        try:
            doc = build_doc(spec, up, built, tooling, stamp)
        except BuildError as e:
            print(f'FAIL {STAGE} build: {e.rule} {e}. Nothing written.')
            return SC.FAIL
        SC.write_new(out, json.dumps(doc, indent=1, ensure_ascii=False) + '\n')
        export(doc, a.out_dir, stamp)
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    print(f"PASS {STAGE} build: {len(doc['operations'])} operations, {len(doc['schemas'])} schemas, {len(doc['errors'])} errors. "
          + ' '.join(targets))
    return SC.PASS


def cmd_export(argv):
    ap = argparse.ArgumentParser(prog='api_design.py export')
    ap.add_argument('--copy', required=True)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        load_jsonschema()
        doc = SC.one_doc(SC.copy_docs(a.copy), ARTIFACT)
        paths = export(doc, a.out_dir, stamp_of(a.stamp))
    except BuildError as e:
        print(f'FAIL {STAGE} export: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} export: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    print(f'PASS {STAGE} export: ' + ' '.join(paths))
    return SC.PASS


def other_commands(argv):
    if argv and argv[0] == 'build':
        return build(argv[1:])
    if argv and argv[0] == 'export':
        return cmd_export(argv[1:])
    print(__doc__, file=sys.stderr)
    return SC.BAD_INPUT


CHECK_FLAGS = (('--openapi', {}), ('--markdown', {}), ('--built-handlers', {}), ('--tooling', {}))


def main(argv):
    return SC.main(STAGE, argv, other_commands, apply=contract_apply, check=contract_check, draw=None,
                   check_flags=CHECK_FLAGS, script=str(Path(__file__).resolve()))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
