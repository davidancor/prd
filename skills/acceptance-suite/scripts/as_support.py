"""Shared constants, upstream copy readers, context, and markdown rendering for acceptance-suite."""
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

STAGE = 'acceptance-suite'
SCHEMA_PATH = SKILL / 'references' / 'acceptance-suite.schema.json'
SOURCE_NAME = 'skills/acceptance-suite/references/acceptance-suite.schema.json'
AUTHORED = 'acceptance-suite-v1-[0-9]*.json'
REQUIRED = ('requirements', 'n2', 'test-strategy')
OPTIONAL = ('interface-matrix', 'api-design')
ID_KEYS = types.MappingProxyType({'interface-matrix': ('id', 'interface_id')})
# The test strategy holds TD-<n> too, and check.py T6 allows a record ID once in a change. So the change record of a disposition
# carries PREFIX, as ACC.TD-5. The element in the file keeps TD-5. A test row keeps TR-<n>.
PREFIX = 'ACC.'
SHARED_ID = re.compile(r'^TD-\d+$')
PREFIXED_ID = re.compile(r'^(TD|RV)-\d+$')
ID_PATTERN = r'^(TR-\d+|ACC\.(TD|RV)-\d+|EFF\.acceptance-suite\..+)$'
LISTS = (('test_rows', 'test_row'), ('dispositions', 'disposition'))
KINDS = types.MappingProxyType({'TR': 'test_row', 'TD': 'disposition', 'RV': 'review'})
STAMP = re.compile(r'^\d{8}T\d{6}Z$')
CODE = re.compile(r'`[^`]*`')
NUMBER = re.compile(r'(?<![\w.\-/,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w\-/]|[.,]\d)')
SECTIONS = (
    ('test_row', 'Test rows', 'test rows', ('ID', 'Cites', 'Level', 'Pass condition', 'Values')),
    ('disposition', 'Dispositions', 'dispositions', ('ID', 'Cites', 'Reason')),
)
LABEL = types.MappingProxyType({'test_row': 'test row', 'disposition': 'disposition'})
HELD = types.MappingProxyType({'test_row': (None, 'pass condition'), 'disposition': ('reason', 'reason')})
_MISSING = object()


class Absent(str):
    """A cite or value whose upstream copy was not given. The text is the stage name."""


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


def pass_values(e):
    pc = e.get('pass_condition') if isinstance(e.get('pass_condition'), dict) else {}
    values = pc.get('values') if isinstance(pc.get('values'), dict) else {}
    return {k: v for k, v in values.items() if isinstance(v, dict)}


def pass_text(e):
    pc = e.get('pass_condition') if isinstance(e.get('pass_condition'), dict) else {}
    return str(pc.get('text', ''))


def number_tokens(text):
    out = []
    for m in NUMBER.finditer(CODE.sub(' ', str(text))):
        digits = m.group(1).replace(',', '') + (m.group(2) or '')
        out.append(float(digits) if '.' in digits else int(digits))
    return out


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


def _load_upstreams(upstream_map):
    ups = {}
    for stage in REQUIRED:
        if not upstream_map.get(stage):
            raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
        ups[stage] = SC.copy_docs(upstream_map[stage])
    for stage in OPTIONAL:
        ups[stage] = SC.copy_docs(upstream_map[stage]) if upstream_map.get(stage) else None
    return ups


def _read_optional_markdown(path):
    if path is None:
        return None
    try:
        return Path(path).read_text()
    except (OSError, UnicodeDecodeError) as e:
        raise SC.BadInput(f'--markdown {path} cannot be read: {e}') from e


class Ctx:
    """What one check reads: the file, the upstream copies and the markdown."""

    def __init__(self, args, doc):
        self.doc, self.copy = doc, args.copy
        self.ups = _load_upstreams(args.upstream)
        self.markdown = _read_optional_markdown(args.markdown)
        self.recs, self.details, self._ids = records(doc), [], {}
        req = self.ups['requirements']
        self.frs = listed(req, 'requirements-[0-9]*.json', ('functional_requirements', 'rows'))
        self.nfrs = listed(req, 'requirements-[0-9]*.json', ('nonfunctional_requirements', 'nfrs'))
        self.levels = set(listed(self.ups['test-strategy'], 'test-strategy-v1-[0-9]*.json', ('levels',)))
        im = self.ups['interface-matrix']
        self.interfaces = None if im is None else (
            listed(im, '*.json', (('interfaces',), ('interface_id', 'id')))
            + listed(im, '*.json', ('external_interfaces',))
        )

    def of(self, kind):
        return [(rid, e) for k, rid, e in self.recs if k == kind]

    def ids(self, stage):
        if stage not in self._ids:
            self._ids[stage] = copy_ids(self.ups[stage], ID_KEYS.get(stage, ('id',)))
        return self._ids[stage]

    def note(self, rule_id, rid, text):
        self.details.append(f'{rule_id} {rid}: {short(text)}')


def cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def cite_text(c):
    return ' '.join(str(x) for x in (c.get('stage'), c.get('id'), c.get('pointer')) if x)


def value_text(v):
    if v.get('value') is None:
        return 'Estimate'
    key = f" {v['key']}" if v.get('key') else ''
    return f"{v['value']:g} from {cite_text(v)}{key}" if is_number(v['value']) else str(v['value'])


def counts(doc):
    n = {kind: sum(1 for k, _, _ in records(doc) if k == kind) for _, kind in LISTS}
    return ', '.join(f'{n[kind]} {LABEL[kind] if n[kind] == 1 else plural}' for kind, _, plural, _ in SECTIONS)


def row_cells(kind, e):
    cites = ', '.join(cite_text(c) for c in cites_of(e))
    if kind == 'test_row':
        values = ', '.join(f'{k} {value_text(v)}' for k, v in pass_values(e).items())
        return [cites, e.get('level', ''), pass_text(e), values]
    return [cites, e.get('reason', '')]


def markdown(doc):
    out = [
        f"# Acceptance suite, {doc.get('project', '') if isinstance(doc, dict) else ''}", '',
        'Built from the authored JSON file by `acceptance_suite.py build`. Edit the JSON and build again.', '',
        f'Counts: {counts(doc)}.',
    ]
    for kind, title, _, header in SECTIONS:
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
    field, name = HELD[kind]
    out = []
    for (rid, e), (_, line) in zip(want, got):
        value = pass_text(e) if field is None else e.get(field, '')
        if cell(value) not in line:
            out.append(f'{rid}: the row does not hold the {name}')
    return out


def markdown_problems(text, doc):
    """Read the markdown back: counts line, then per section the record rows in order, each holding its field."""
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
