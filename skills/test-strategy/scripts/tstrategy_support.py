"""Shared constants, upstream copy readers, context, and markdown rendering for test-strategy."""
import fnmatch
import json
from pathlib import Path
import re
import sys
import types

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
_CHANGE = str(SKILL.parent / 'change' / 'scripts')
if _CHANGE not in sys.path:
    sys.path.insert(0, _CHANGE)
import links as L  # noqa: E402
import stage_contract as SC  # noqa: E402
from prd_scope_model import UseCases, parse_uc_ref  # noqa: E402

STAGE = 'test-strategy'
SCHEMA_PATH = SKILL / 'references' / 'test-strategy.schema.json'
SOURCE_NAME = 'skills/test-strategy/references/test-strategy.schema.json'
AUTHORED = 'test-strategy-v1-[0-9]*.json'
REQUIRED = ('requirements', 'use-cases', 'fmea', 'decision-network', 'n2')
OPTIONAL = ('interface-matrix', 'coding-guidelines', 'api-design')
INPUT_NAMES = ('tooling',)
ID_KEYS = types.MappingProxyType({'interface-matrix': ('id', 'interface_id')})
ID_PATTERN = r'^(TG-\d+|TL-\d+|TF-\d+|TD-\d+|TP-\d+|EFF\.test-strategy\..+)$'
LISTS = (
    ('gates', 'gate'), ('levels', 'level'), ('flows', 'flow'),
    ('dispositions', 'disposition'), ('placements', 'placement'),
)
KINDS = types.MappingProxyType({
    'TG': 'gate', 'TL': 'level', 'TF': 'flow', 'TD': 'disposition', 'TP': 'placement',
})
SECONDS = types.MappingProxyType({'ms': 0.001, 's': 1, 'min': 60})
STAMP = re.compile(r'^\d{8}T\d{6}Z$')
SECTIONS = (
    ('gate', 'Gates', 'gates', ('ID', 'Moment', 'Levels', 'Time budget', 'Cites', 'Enforces')),
    ('level', 'Levels', 'levels', ('ID', 'Name', 'Command', 'Needs a stack', 'Measured', 'Cites')),
    ('flow', 'Acceptance flows', 'flows', ('ID', 'Command', 'Expected result', 'Level', 'Cites')),
    ('disposition', 'Dispositions', 'dispositions', ('ID', 'Cites', 'Reason')),
    ('placement', 'Placements', 'placements', ('ID', 'Test', 'Level', 'Gate')),
)
LABEL = types.MappingProxyType({
    'gate': 'gate', 'level': 'level', 'flow': 'flow', 'disposition': 'disposition', 'placement': 'placement',
})
HELD = types.MappingProxyType({
    'gate': (('moment', 'moment'),),
    'level': (('command', 'command'),),
    'flow': (('command', 'command'), ('expect', 'expected result')),
    'disposition': (('reason', 'reason'),),
    'placement': (('test', 'test'),),
})
_MISSING = object()


class Absent(str):
    """A cite or value whose upstream copy or project input was not given."""


def short(text, size=300):
    text = str(text)
    return text if len(text) <= size else text[:size] + '...'


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def blank(v):
    return not (isinstance(v, str) and v.strip())


def schema():
    return SC.zod_view(json.loads(SCHEMA_PATH.read_text()))


def records(doc):
    """(kind, ID, element) for each record of the file, in the order of LISTS."""
    out = []
    for key, kind in LISTS:
        items = doc.get(key) if isinstance(doc, dict) else None
        for i, e in enumerate(items if isinstance(items, list) else []):
            if isinstance(e, dict):
                rid = e.get('id')
                out.append((kind, rid if isinstance(rid, str) and rid else f'/{key}/{i}', e))
    return out


def cites_of(e):
    cites = e.get('cites')
    return [c for c in cites if isinstance(c, dict)] if isinstance(cites, list) else []


def enforces_of(e):
    enforces = e.get('enforces')
    return [c for c in enforces if isinstance(c, dict)] if isinstance(enforces, list) else []


def budget_of(e):
    return e.get('time_budget') if isinstance(e.get('time_budget'), dict) else None


def budget_text(tb):
    return f"{tb['value']:g} {tb['unit']}"


def _lookup_pointer(doc, pointer):
    cur = doc
    for raw in pointer.split('/')[1:]:
        part = raw.replace('~1', '/').replace('~0', '~')
        if isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


def at_pointer(doc, pointer):
    val = _lookup_pointer(doc, pointer)
    if val is _MISSING:
        raise KeyError(pointer)
    return val


def pointer_hits(docs, pointer):
    return [val for d in docs.values() if (val := _lookup_pointer(d, pointer)) is not _MISSING]


def walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for x in value.values():
            yield from walk_dicts(x)
    elif isinstance(value, list):
        for x in value:
            yield from walk_dicts(x)


def copy_ids(docs, keys=('id',)):
    """Record IDs of a copy: values under ID keys, and map keys shaped like an ID."""
    out = set()
    for d in walk_dicts(docs):
        for k, x in d.items():
            if k in keys and isinstance(x, (str, int)) and not isinstance(x, bool):
                out.add(str(x))
            if L.ID_KEY.match(k):
                out.add(k)
    return out


def _extract_list_ids(doc, keys, id_keys):
    lists = [doc] if isinstance(doc, list) else ([doc.get(k) for k in keys] if isinstance(doc, dict) else [])
    out = []
    for items in lists:
        for x in items if isinstance(items, list) else []:
            rid = next((x[k] for k in id_keys if isinstance(x, dict) and isinstance(x.get(k), str)), None)
            if rid:
                out.append(rid)
    return out


def listed(docs, pattern, spec):
    """IDs of list elements under keys in files matching pattern. spec is keys or (keys, id_keys)."""
    keys, id_keys = spec if (len(spec) == 2 and isinstance(spec[0], tuple)) else (spec, ('id',))
    out = []
    for name in sorted(docs):
        if fnmatch.fnmatch(name, pattern):
            out.extend(_extract_list_ids(docs[name], keys, id_keys))
    return list(dict.fromkeys(out))


def parsed(value):
    if isinstance(value, str) and value.strip()[:1] in ('{', '['):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _find_by_id(name, stage, docs):
    found = []
    if stage == 'requirements':
        found = [
            p for n, d in docs.items() if fnmatch.fnmatch(n, 'constants-*.json') and isinstance(d, dict)
            for p in d.get('parameters') or [] if isinstance(p, dict) and name in (str(p.get('id')), str(p.get('name')))
        ]
    if not found:
        keys = ID_KEYS.get(stage, ('id',))
        found = [x for x in walk_dicts(docs) if any(str(x.get(k)) == name for k in keys if k in x)]
    return found


def _resolve_source_entry(v, stage, docs):
    if 'pointer' in v:
        hits = pointer_hits(docs, v['pointer'])
        if len(hits) != 1:
            return None, f"{stage} holds {len(hits)} values at {v['pointer']}, and one is needed"
        return (f"{stage} {v['pointer']}", hits[0]), None
    name = str(v.get('id'))
    found = _find_by_id(name, stage, docs)
    if len(found) != 1:
        return None, f'{stage} holds {len(found)} records {name}, and one is needed'
    return (name, found[0]['value'] if 'value' in found[0] else found[0]), None


def _walk_key_path(name, value, key_path):
    cur = parsed(value)
    for part in str(key_path).split('/'):
        cur = parsed(cur)
        if not isinstance(cur, dict) or part not in cur:
            return None, f'{name} has no key {key_path}'
        cur = cur[part]
    return cur, None


def source_number(v, stage, docs):
    """The number at the source of a value entry, or the reason there is none."""
    resolved, err = _resolve_source_entry(v, stage, docs)
    if err is not None:
        return err
    name, value = resolved
    value = parsed(value)
    if 'key' in v:
        value, err = _walk_key_path(name, value, v['key'])
        if err is not None:
            return err
    return value if is_number(value) else f'{name} holds no number'


def read_input(path, name):
    if path is None:
        return None
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f'--{name} {path} cannot be read: {e}') from e
    if not isinstance(doc, dict) or not isinstance(doc.get('rows'), list):
        raise SC.BadInput(f'--{name} {path} holds no rows list')
    return [r for r in doc['rows'] if isinstance(r, dict)]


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


def _legacy_base_uc_refs(docs):
    files = docs.get('stage-files.json') if isinstance(docs.get('stage-files.json'), dict) else {}
    ids = []
    for r in files.get('records') or []:
        if isinstance(r, dict) and r.get('kind') == 'use_case' and r.get('id') is not None:
            rid = str(r['id'])
            ids = [i for i in ids if i != rid] if r.get('action') == 'retire' else ids + [rid]
    refs = {ref for item in ids if (ref := parse_uc_ref(item)) is not None and ref.kind == 'uc'}
    return frozenset(refs)


def _read_use_cases(path):
    if not _has_use_case_model(path):
        return None
    try:
        return UseCases.read(path)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f'--upstream use-cases={path} cannot be read: {e}') from e


class Ctx:
    """What one check reads: the file, the upstream copies, the project inputs and the markdown."""

    def __init__(self, args, doc):
        self.doc, self.copy = doc, args.copy
        self._load_upstreams(args)
        self.inputs = {'tooling': read_input(args.tooling, 'tooling')}
        self.markdown = self._read_markdown(args.markdown)
        self.recs = records(doc)
        self.levels = {rid for kind, rid, _ in self.recs if kind == 'level'}
        self.details, self._ids = [], {}
        self._index_requirements()

    def _load_upstreams(self, args):
        self.ups = {}
        for stage in REQUIRED:
            if not args.upstream.get(stage):
                raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
            self.ups[stage] = SC.copy_docs(args.upstream[stage])
        for stage in OPTIONAL:
            self.ups[stage] = SC.copy_docs(args.upstream[stage]) if args.upstream.get(stage) else None
        self.use_cases = _read_use_cases(args.upstream['use-cases'])
        self.use_case_refs = (
            self.use_cases.base_refs() if self.use_cases is not None else _legacy_base_uc_refs(self.ups['use-cases'])
        )

    def has_base_uc(self, val):
        if self.use_cases is not None:
            return self.use_cases.has_base_uc(val)
        ref = parse_uc_ref(val)
        return ref is not None and ref.kind == 'uc' and ref in self.use_case_refs

    def _read_markdown(self, path):
        if path is None:
            return None
        try:
            return Path(path).read_text()
        except (OSError, UnicodeDecodeError) as e:
            raise SC.BadInput(f'--markdown {path} cannot be read: {e}') from e

    def _index_requirements(self):
        req = self.ups['requirements']
        self.frs = listed(req, 'requirements-[0-9]*.json', ('functional_requirements', 'rows'))
        self.nfrs = listed(req, 'requirements-[0-9]*.json', ('nonfunctional_requirements', 'nfrs'))
        self.budgets = set(listed(req, 'constants-*.json', ('parameters',)) + listed(req, 'budgets-*.json', ('budgets',)))
        self.decisions = set(listed(req, 'decisions-*.json', ('decisions',))) | set(
            listed(self.ups['decision-network'], 'decision-network-*.json', ('decisions',))
        )

    def of(self, kind):
        return [(rid, e) for k, rid, e in self.recs if k == kind]

    def ids(self, stage):
        if stage not in self._ids:
            if stage == 'use-cases':
                self._ids[stage] = {a for ref in self.use_case_refs for a in ref.cite_aliases()}
            else:
                self._ids[stage] = copy_ids(self.ups[stage], ID_KEYS.get(stage, ('id',)))
        return self._ids[stage]

    def note(self, rule_id, rid, text):
        self.details.append(f'{rule_id} {rid}: {short(text)}')


def cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def cite_text(c):
    if 'level' in c:
        return f"level {c['level']}"
    if 'input' in c:
        return f"{c['input']} {c.get('id', '')}"
    return ' '.join(str(x) for x in (c.get('stage'), c.get('id'), c.get('pointer')) if x)


def value_text(v):
    if v.get('value') is None:
        return 'Estimate'
    if v.get('basis') == 'Measured':
        return f"{v['value']:g} {v.get('unit', '')} measured"
    unit = f" {v['unit']}" if v.get('unit') else ''
    key = f" {v['key']}" if v.get('key') else ''
    return f"{v['value']:g}{unit} from {cite_text(v)}{key}" if is_number(v['value']) else str(v['value'])


def counts(doc):
    n = {kind: sum(1 for k, _, _ in records(doc) if k == kind) for _, kind in LISTS}
    return ', '.join(
        f'{n[kind]} {LABEL[kind] if n[kind] == 1 else plural}'
        for kind, _, plural, _ in SECTIONS if n[kind] or kind != 'placement'
    )


def _gate_cells(e, cites):
    levels = e.get('levels') if isinstance(e.get('levels'), list) else []
    tb = budget_of(e)
    return [
        e.get('moment', ''), ', '.join(str(x) for x in levels),
        value_text(tb) if tb else '', cites, ', '.join(cite_text(c) for c in enforces_of(e)),
    ]


def _level_cells(e, cites):
    m = e.get('measured') if isinstance(e.get('measured'), dict) else None
    measured = (
        f"{m.get('value'):g} {m.get('unit')} on {m.get('machine')}, {m.get('date')}"
        if m and is_number(m.get('value')) else ''
    )
    return [e.get('name', ''), e.get('command', ''), 'yes' if e.get('needs_stack') is True else 'no', measured, cites]


def row_cells(kind, e):
    cites = ', '.join(cite_text(c) for c in cites_of(e))
    if kind == 'gate':
        return _gate_cells(e, cites)
    if kind == 'level':
        return _level_cells(e, cites)
    if kind == 'flow':
        return [e.get('command', ''), e.get('expect', ''), e.get('level', ''), cites]
    if kind == 'placement':
        return [e.get('test', ''), e.get('level', ''), e.get('gate', '')]
    return [cites, e.get('reason', '')]


def markdown(doc):
    out = [
        f"# Test strategy, {doc.get('project', '') if isinstance(doc, dict) else ''}", '',
        'Built from the authored JSON file by `test_strategy.py build`. Edit the JSON and build again.', '',
        f'Counts: {counts(doc)}.',
    ]
    for kind, title, _, header in SECTIONS:
        if kind == 'placement' and not any(k == kind for k, _, _ in records(doc)):
            continue
        out += ['', f'## {title}', '', '| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
        for k, rid, e in records(doc):
            if k == kind:
                out.append('| ' + ' | '.join(cell(x) for x in [rid] + row_cells(kind, e)) + ' |')
    return '\n'.join(out) + '\n'


def _parse_markdown_rows(text):
    titles = {title: kind for kind, title, _, _ in SECTIONS}
    found, section = {kind: [] for _, kind in LISTS}, None
    for line in text.splitlines():
        if line.startswith('## '):
            section = titles.get(line[3:].strip())
        elif section and line.startswith('| ') and not line.startswith('| ID |'):
            found[section].append((line.split('|')[1].strip(), line))
    return found


def _section_row_problems(kind, want, got):
    out = []
    for (rid, e), (_, line) in zip(want, got):
        for field, name in HELD[kind]:
            if cell(e.get(field, '')) not in line:
                out.append(f'{rid}: the row does not hold the {name}')
    return out


def markdown_problems(text, doc):
    """Read the markdown back: counts line, then per section the record rows in order, each holding its fields."""
    found = _parse_markdown_rows(text)
    out = []
    if f'Counts: {counts(doc)}.' not in text.splitlines():
        out.append(f'the counts line is missing or differs from {counts(doc)}')
    for kind, _, plural, _ in SECTIONS:
        want = [(rid, e) for k, rid, e in records(doc) if k == kind]
        got = found[kind]
        if [g for g, _ in got] != [rid for rid, _ in want]:
            names = ', '.join(g for g, _ in got) or 'none'
            out.append(f'the {LABEL[kind]} rows are {names}, not the {len(want)} {plural} of the file in order')
            continue
        out.extend(_section_row_problems(kind, want, got))
    return out
