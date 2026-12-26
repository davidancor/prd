"""Constants, small readers, upstream loaders, and project input parsers for prd:api-design."""
import collections
import datetime
import json
import os
from pathlib import Path
import re
import sys
import types

HERE = Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / 'change' / 'scripts')
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import stage_contract as SC  # noqa: E402
from prd_scope_model import UcRef, UseCases, parse_uc_ref  # noqa: E402
from rule_engine import NotRun as NotRun  # noqa: E402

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
UPSTREAM = types.MappingProxyType({
    'interface-matrix': 'interface-specs-v1*.json',
    'class-model': 'class-model-v1*.json',
    'use-cases': None,
    'data-flows': 'data-flows-v1-*.json',
    'decomposition': 'decomposition-functions-v1-*.json',
    'n2': 'n2-chart-*.json',
    'fmea': 'fmea-spec-*.json',
    'requirements': None,
    'decision-network': None,
})
ID_PATTERN = r'^(API\.\d+|SC\.\d+|ERR\.\d+|AUTH\.\d+|AC\.\d+|EX\.\d+|NA\.\d+|RN\.CL\.\d+|EFF\.api-design\..+)$'
STAMP = re.compile(r'^\d{8}T\d{6}Z$')
LISTS = ('operations', 'schemas', 'errors', 'auth_schemes', 'adapter_calls', 'exclusions', 'non_api_interfaces')
WRITES = ('POST', 'PUT', 'PATCH', 'DELETE')
BODY = ('POST', 'PUT', 'PATCH')
SUCCESS = types.MappingProxyType({
    'GET': frozenset({200}),
    'POST': frozenset({200, 201}),
    'PUT': frozenset({200}),
    'PATCH': frozenset({200}),
    'DELETE': frozenset({204}),
})
PERSONAL = ('direct', 'sensitive')
WHEN_KEYS = ('methods', 'auth', 'path_param', 'callers', 'classes', 'payloads')

DOMAIN = types.MappingProxyType({
    'Text': ('string', None), 'Number': ('number', None), 'Integer': ('integer', None), 'Money': ('number', None),
    'Currency': ('string', None), 'Date': ('string', 'date'), 'Timestamp': ('string', 'date-time'),
    'Boolean': ('boolean', None), 'Url': ('string', 'uri'), 'Email': ('string', 'email'),
    'Identifier': ('string', None), 'Digest': ('string', None), 'Secret name': ('string', None),
    'Time of day': ('string', None), 'Time zone': ('string', None),
})
FLOW_TYPES = types.MappingProxyType({
    'string': ('string', None), 'number': ('number', None), 'integer': ('integer', None),
    'date': ('string', 'date'), 'timestamp': ('string', 'date-time'), 'boolean': ('boolean', None),
    'json': ('object', None),
})
REF = re.compile(r'^ref<([A-Za-z0-9_]+)>$')
PARAM = re.compile(r'\{(\w+)\}')

RULES = types.MappingProxyType({
    'API.S1': 'record', 'API.S1.root': 'stage',
    'API.R1': 'record', 'API.R2': 'record', 'API.R3': 'record', 'API.R4': 'stage', 'API.R5': 'stage',
    'API.R6': 'stage', 'API.R7': 'record', 'API.R8': 'record', 'API.R9': 'stage', 'API.R10': 'stage',
    'API.R11': 'stage', 'API.R12': 'record', 'API.R13': 'record', 'API.R14': 'record', 'API.R15': 'record',
    'API.R16': 'record', 'API.R17': 'record', 'API.R18': 'record', 'API.R19': 'record', 'API.R20': 'record',
    'API.R21': 'record', 'API.R22': 'record', 'API.R23': 'stage', 'API.R24': 'stage', 'API.R25': 'record',
    'API.R26': 'stage', 'API.R27': 'record', 'API.R28': 'record', 'API.R29': 'record', 'API.R30': 'record',
    'API.R31': 'stage', 'API.R32': 'record', 'API.R33': 'record', 'API.R34': 'record', 'API.R35': 'record',
    'API.R36': 'record', 'API.R37': 'record', 'API.R38': 'record', 'API.R39': 'stage', 'API.R40': 'record',
    'API.R41': 'stage', 'API.R42': 'stage', 'API.R43': 'record', 'API.R44': 'record', 'API.R45': 'record',
})


class BuildError(Exception):
    """A build step cannot resolve what the spec names. Nothing is written. rule names the rule the step serves."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def strs(v):
    return [x for x in lst(v) if isinstance(x, str)]


def uc_key(value):
    """Base UcRef for a base use-case reference, or None for non-base tokens such as I1, E1, or actor1."""
    ref = parse_uc_ref(value)
    return ref if ref is not None and ref.kind == 'uc' else None


def uc_sort(refs):
    """Sort base UcRef values by numeric ID."""
    return sorted(refs, key=lambda r: (r.kind, r.num))


def uc_item_key(item):
    k = item[0]
    return (k.kind, k.num) if isinstance(k, UcRef) else ('uc', int(k))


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


def stamp_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def stamp_of(value):
    if value is None:
        return stamp_now()
    if not STAMP.match(value):
        raise SC.BadInput(f'--stamp wants YYYYMMDDTHHMMSSZ, got {value}')
    return value


def _canvas_use_cases(files):
    found, problems = [], []
    for a in lst(files.get('artifacts')):
        path = str(dct(a).get('path', ''))
        if not path.endswith('.openflow.json'):
            continue
        try:
            with open(path) as f:
                canvas = json.load(f)
        except (OSError, ValueError) as e:
            problems.append(f'canvas {os.path.basename(path)} cannot be read: {e.__class__.__name__}')
            continue
        for page in lst(dct(canvas).get('pages')):
            if a.get('pages') is None or page.get('id') in a['pages']:
                found += [n['id'] for n in lst(page.get('nodes')) if re.fullmatch(r'uc-?\d+', str(dct(n).get('id')), re.I)]
    return found, problems


def _doc_use_cases(docs):
    files = dct(docs.get('stage-files.json'))
    found, problems = _canvas_use_cases(files)
    for r in lst(files.get('records')):
        if dct(r).get('kind') == 'use_case' and r.get('id') is not None:
            found = [i for i in found if i != r['id']] if r.get('action') == 'retire' else found + [r['id']]
    for name, doc in docs.items():
        if name != 'stage-files.json' and isinstance(doc, dict) and isinstance(doc.get('use_cases'), list):
            found += [u['id'] for u in doc['use_cases'] if isinstance(u, dict) and u.get('id') is not None]
    return found, problems


def use_case_ids(docs, uc_model=None):
    """{UcRef: display ID} from UseCases.read(...) when given, else from docs['use-cases']."""
    raw, _ = _doc_use_cases(docs)
    labels = {}
    for item in raw:
        ref = uc_key(item)
        if ref is not None:
            labels.setdefault(ref, str(item))
    if uc_model is None:
        return labels
    out = {}
    for u in uc_model.use_cases:
        ref = uc_key(u.get('id')) if isinstance(u, dict) else None
        if ref is not None:
            out.setdefault(ref, labels.get(ref, str(u['id'])))
    for ref in uc_sort(uc_model.base_refs()):
        out.setdefault(ref, labels.get(ref, ref.canonical_id()))
    return out


def _has_use_case_model(path):
    p = Path(path)
    if p.is_file():
        return p.name != 'stage-files.json'
    if not p.is_dir():
        return False
    if (p / 'use-case-model.json').is_file() or any(p.glob('use-case-model-*.json')):
        return True
    if (p / 'stage-files.json').is_file():
        return False
    return any(isinstance(d, dict) and isinstance(d.get('use_cases'), list) for d in SC.copy_docs(str(p)).values())


def _read_use_cases_model(path):
    if not _has_use_case_model(path):
        return None
    try:
        return UseCases.read(path)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f'--upstream use-cases={path} cannot be read: {e}')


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

    def __init__(self, docs, uc_model=None):
        missing = [s for s in UPSTREAM if s not in docs]
        if missing:
            raise SC.BadInput('the API design needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        self.docs = docs
        self.use_cases_model = uc_model
        self._load_flows_and_functions()
        self._load_interfaces_and_classes()
        self.fmea_rows = [r for r in lst(self.one('fmea').get('rows')) if isinstance(r, dict)]
        self.use_cases = use_case_ids(docs['use-cases'], uc_model)
        self._ids = {}

    def _load_flows_and_functions(self):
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

    def _load_interfaces_and_classes(self):
        self.ledger = {x.get('id'): x for x in lst(self.one('n2').get('flow_ledger')) if isinstance(x, dict)}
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

    @classmethod
    def from_copies(cls, paths):
        docs = {stage: SC.copy_docs(path) for stage, path in paths.items()}
        uc_model = _read_use_cases_model(paths['use-cases']) if 'use-cases' in paths else None
        return cls(docs, uc_model=uc_model)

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
                out = set(self.use_cases.values()) | {a for ref in self.use_cases if isinstance(ref, UcRef) for a in ref.cite_aliases()}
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

    def uc_id(self, ref):
        if isinstance(ref, UcRef):
            return self.use_cases.get(ref, str(ref.num))
        parsed = uc_key(ref)
        return self.use_cases.get(parsed, str(ref)) if parsed is not None else str(ref)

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
    """The built-handlers project input: a list of routes, or an object with a routes list."""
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
