"""Upstream copies, built inventory, schema checks, and shared constants for prd:class-model."""
import collections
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
from rule_engine import NotRun  # noqa: E402

STAGE = 'class-model'
MODEL_SCHEMA = 'prd.class-model.v1'
SPEC_SCHEMA = 'prd.class-model-spec.v1'
ARTIFACT = 'class-model-v1*.json'
SCHEMA = HERE.parent / 'references' / 'class-model.schema.json'
SCHEMA_PATH = 'skills/class-model/references/class-model.schema.json'
UPSTREAM = types.MappingProxyType({
    'data-flows': 'data-flows-v1-*.json',
    'decomposition': 'decomposition-functions-v1-*.json',
    'ffbd': 'ffbd-v1-*.json',
    'use-cases': None,
    'use-case-behavior': 'use-case-behaviors-*.json',
})
ID_PATTERN = r'^(CL\.\d+|AS\.\d+|EN\.[a-z][a-z0-9_]*|VO\.\d+|WD\.\d+|NR\.\d+|EFF\.class-model\..+)$'

# A kind that selects more content shapes than this is a type switch. 9 is the upper bound prd already sets for the parts
# one parent holds, the subsystems of one N2 chart (N2.R49). It is an Estimate: no ruling sets it for classes.
KIND_SHAPE_LIMIT = 9

SQL_TYPES = frozenset({
    'text', 'varchar', 'char', 'character', 'integer', 'int', 'int2', 'int4', 'int8', 'bigint', 'smallint',
    'serial', 'bigserial', 'smallserial', 'numeric', 'decimal', 'real', 'double', 'float', 'float4', 'float8',
    'boolean', 'bool', 'date', 'time', 'timetz', 'timestamp', 'timestamptz', 'interval', 'jsonb', 'json',
    'uuid', 'bytea', 'inet', 'cidr', 'money', 'citext', 'tsvector',
})
PII_RANK = types.MappingProxyType({'none': 0, 'indirect': 1, 'direct': 2, 'sensitive': 3})
MULTIPLICITY = re.compile(r'^(\*|\d+|\d+\.\.(\d+|\*))$')
REF = re.compile(r'^ref<([A-Za-z0-9_]+)>$')
LISTS = ('classes', 'associations', 'enums', 'value_objects', 'vocabulary', 'naming_rules')

# Each rule and its class. record: the evidence belongs to one class, association, enum, value object or word.
RULES = types.MappingProxyType({
    'CM.R1': 'record', 'CM.R2': 'record', 'CM.R3': 'record', 'CM.R4': 'record', 'CM.R5': 'record',
    'CM.R6': 'record', 'CM.R7': 'stage', 'CM.R8': 'stage', 'CM.R9': 'record', 'CM.R10': 'record',
    'CM.R11': 'record', 'CM.R12': 'record', 'CM.R13': 'record', 'CM.R14': 'record', 'CM.R15': 'record',
    'CM.R16': 'stage', 'CM.R17': 'record', 'CM.R18': 'record', 'CM.R19': 'record', 'CM.R20': 'record',
    'CM.R21': 'stage', 'CM.R22': 'record', 'CM.R23': 'stage', 'CM.R24': 'record', 'CM.R25': 'stage',
    'CM.R26': 'record', 'CM.R27': 'record', 'CM.R28': 'record', 'CM.R29': 'record', 'CM.R30': 'record',
    'CM.R31': 'record', 'CM.R32': 'stage', 'CM.R33': 'stage',
})


class BuildError(Exception):
    """A build step cannot resolve what the spec names. Nothing is written. rule names the rule the step serves."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


def uc_key(value):
    """Base UcRef for a base use-case reference, or None for non-base tokens such as I1, E1, or actor1."""
    ref = parse_uc_ref(value)
    return ref if ref is not None and ref.kind == 'uc' else None


def uc_sort(refs):
    """Sort base UcRef values by numeric ID."""
    return sorted(refs, key=lambda r: (r.kind, r.num))


def id_key(value):
    """Sort key of an ID such as DE.12 or C1.10: its numbers in order."""
    return [int(n) for n in re.findall(r'\d+', str(value))] or [0]


def de_sort(ids):
    return sorted(set(ids), key=id_key)


def snake(name):
    return re.sub(r'(?<!^)(?=[A-Z])', '_', str(name)).lower()


def words_snake(name):
    return re.sub(r'\W+', '_', str(name).strip().lower()).strip('_')


def _canvas_use_cases(files):
    found, problems = [], []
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
                found += [n['id'] for n in page.get('nodes', []) if re.fullmatch(r'uc-?\d+', str(n.get('id')), re.I)]
    return found, problems


def _doc_use_cases(docs):
    files = docs.get('stage-files.json') if isinstance(docs.get('stage-files.json'), dict) else {}
    found, problems = _canvas_use_cases(files)
    for r in files.get('records', []) or []:
        if r.get('kind') == 'use_case' and r.get('id') is not None:
            found = [i for i in found if i != r['id']] if r.get('action') == 'retire' else found + [r['id']]
    for name, doc in docs.items():
        if name != 'stage-files.json' and isinstance(doc, dict) and isinstance(doc.get('use_cases'), list):
            found += [u['id'] for u in doc['use_cases'] if isinstance(u, dict) and u.get('id') is not None]
    return found, problems


def use_case_ids(docs, uc_model=None):
    """{UcRef: display ID} from UseCases.read(...) when given, else from docs['use-cases']."""
    raw, problems = _doc_use_cases(docs)
    labels = {}
    for item in raw:
        ref = uc_key(item)
        if ref is not None:
            labels.setdefault(ref, str(item))
    if uc_model is None:
        return labels, problems
    out = {}
    for u in uc_model.use_cases:
        ref = uc_key(u.get('id')) if isinstance(u, dict) else None
        if ref is not None:
            out.setdefault(ref, labels.get(ref, str(u['id'])))
    for ref in uc_sort(uc_model.base_refs()):
        out.setdefault(ref, labels.get(ref, ref.canonical_id()))
    return out, problems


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
        return None, []
    try:
        return UseCases.read(path), []
    except (OSError, ValueError) as e:
        return None, [f'use-cases copy cannot be read: {e}']


class Upstream:
    """The five upstream copies, read once. docs is {stage: {file name: document}}, as stage_contract.copy_docs gives."""

    def __init__(self, docs, uc_model=None):
        missing = [s for s in UPSTREAM if s not in docs]
        if missing:
            raise SC.BadInput('the class model needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        self.docs = docs
        self.use_cases_model = uc_model
        self._load_flows()
        self._load_functions()
        self._load_behaviors()
        self.use_cases, self.use_case_problems = use_case_ids(docs['use-cases'], uc_model)

    def _load_flows(self):
        self.flows = {}
        self.writers, self.readers = collections.defaultdict(list), collections.defaultdict(list)
        self.ref_targets = collections.OrderedDict()
        for e in self.one('data-flows').get('entries', []):
            notes = self._parse_notes(e)
            self.flows[e['id']] = {**e, '_notes': notes}
            self._index_flow(e['id'], notes)

    def _parse_notes(self, entry):
        notes = entry.get('notes') or {}
        if isinstance(notes, str):
            try:
                notes = json.loads(notes) if notes.strip() else {}
            except ValueError:
                raise SC.BadInput(f"data flow {entry.get('id')} has notes that are not JSON")
        return notes if isinstance(notes, dict) else {}

    def _index_flow(self, fid, notes):
        for r in notes.get('writes') or []:
            self.writers[r].append(fid)
        for r in notes.get('reads') or []:
            self.readers[r].append(fid)
        for x in self.fields(fid):
            m = REF.match(str(x.get('type', '')))
            if m:
                self.ref_targets.setdefault(m.group(1), []).append(f"{fid}#{x.get('name')}")

    def _load_functions(self):
        self.functions = {f['id']: f for f in self.one('decomposition').get('functions', [])}
        self.ffbd = {f['id']: f for f in self.one('ffbd').get('functions', [])}
        self.fn_by_flow = collections.defaultdict(list)
        for f in self.functions.values():
            for d in f.get('flows', []) or []:
                self.fn_by_flow[d].append(f['id'])

    def _load_behaviors(self):
        behaviors = self.one('use-case-behavior')
        rows = behaviors['ucbds'] if isinstance(behaviors.get('ucbds'), list) else behaviors.get('records', [])
        self.behaviors = collections.OrderedDict((b.get('id') or b['uc_id'], b) for b in rows)
        self.behaviors_by_uc = collections.defaultdict(list)
        for b in self.behaviors.values():
            ref = uc_key(b.get('uc_id'))
            if ref is not None:
                self.behaviors_by_uc[ref].append(b)

    @classmethod
    def from_copies(cls, paths):
        docs = {stage: SC.copy_docs(path) for stage, path in paths.items()}
        uc_model, uc_problems = _read_use_cases_model(paths['use-cases']) if 'use-cases' in paths else (None, [])
        up = cls(docs, uc_model=uc_model)
        up.use_case_problems = up.use_case_problems + [p for p in uc_problems if p not in up.use_case_problems]
        return up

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

    def uc_id(self, ref):
        """The upstream ID of a base UcRef. A ref with no upstream use case stays its number, never a made-up ID."""
        if isinstance(ref, UcRef):
            return self.use_cases.get(ref, str(ref.num))
        parsed = uc_key(ref)
        return self.use_cases.get(parsed, str(ref)) if parsed is not None else str(ref)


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


def load_schema():
    with open(SCHEMA) as f:
        return SC.zod_view(json.load(f))


def schema_errors(model):
    """[(JSON pointer, message)] of the model against the stage schema."""
    jsonschema = SC.load_jsonschema()
    errors = jsonschema.Draft7Validator(load_schema()).iter_errors(model)
    return [('/' + '/'.join(str(p) for p in e.absolute_path), e.message[:300])
            for e in sorted(errors, key=lambda e: [str(p) for p in e.absolute_path])]


def schema_owner(model, pointer):
    """The record a schema error sits in: the ID of the class, association, enum, value object or word. None for the root."""
    parts = pointer.strip('/').split('/')
    if len(parts) >= 2 and parts[0] in LISTS and parts[1].isdigit():
        items = model.get(parts[0])
        if isinstance(items, list) and int(parts[1]) < len(items) and isinstance(items[int(parts[1])], dict):
            rec = items[int(parts[1])]
            return str(rec.get('id') or rec.get('name') or rec.get('word') or rec.get('rule') or pointer)
    return None


def as_list(value, what):
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError(f'{what} is not a list')
    for v in value:  # A number is a use case reference. The schema rule reports its type, and the rules still read it.
        if not isinstance(v, (dict, str, int)) or isinstance(v, bool):
            raise TypeError(f'{what} holds a {type(v).__name__}')
    return value


__all__ = (
    'ARTIFACT', 'BuildError', 'HERE', 'ID_PATTERN', 'Inventory', 'KIND_SHAPE_LIMIT',
    'LISTS', 'MODEL_SCHEMA', 'MULTIPLICITY', 'NotRun', 'PII_RANK', 'REF', 'RULES', 'SC',
    'SCHEMA', 'SCHEMA_PATH', 'SPEC_SCHEMA', 'SQL_TYPES', 'STAGE', 'UPSTREAM', 'UcRef',
    'Upstream', 'UseCases', 'as_list', 'de_sort', 'id_key', 'load_schema', 'parse_uc_ref',
    'schema_errors', 'schema_owner', 'snake', 'uc_key', 'uc_sort', 'use_case_ids', 'words_snake',
)
