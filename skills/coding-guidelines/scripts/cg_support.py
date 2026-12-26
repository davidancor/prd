"""Shared constants, tokenizers, upstream copy readers, and context for coding-guidelines."""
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

STAGE = 'coding-guidelines'
SCHEMA_PATH = SKILL / 'references' / 'coding-guidelines.schema.json'
CONVENTIONS_PATH = SKILL / 'references' / 'conventions.md'
SOURCE_NAMES = (
    'skills/coding-guidelines/references/coding-guidelines.schema.json',
    'skills/coding-guidelines/references/conventions.md',
)
AUTHORED = 'coding-guidelines-v1-[0-9]*.json'
REQUIRED = ('requirements', 'fmea', 'decision-network', 'data-flows', 'form-function', 'n2')
OPTIONAL = ('class-model', 'data-schema', 'api-design')
INPUT_NAMES = ('tooling',)
NAMING_FIELDS = types.MappingProxyType({
    'class-model': ('naming_rules',),
    'data-schema': ('standard_rules', 'money_minor_suffix', 'fk_alias'),
    'api-design': ('paths', 'resource_names', 'errors'),
})
ID_PATTERN = r'^(CG-\d+|CGD-\d+|TOOL\.(linter|formatter|test_framework)|EFF\.coding-guidelines\..+)$'
LISTS = (('tooling', 'tool'), ('rules', 'rule'), ('dispositions', 'disposition'))
STAMP = re.compile(r'^\d{8}T\d{6}Z$')
CODE = re.compile(r'`[^`]*`')
NUMBER = re.compile(r'(?<![\w.\-/,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w\-/]|[.,]\d)')
WORD = re.compile(r'[A-Za-z0-9_]+')
PATH = re.compile(r'(?<![\w.])/[\w{}<>.~-]+(?:/[\w{}<>.~-]*)*')
CASE_WORDS = frozenset({
    'snake_case', 'camelcase', 'pascalcase', 'constant_case', 'screaming_snake_case', 'kebab-case',
})
_MISSING = object()


class Absent(str):
    """A cite or value whose upstream copy or project input was not given."""


def short(text, size=300):
    text = str(text)
    return text if len(text) <= size else text[:size] + '...'


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def number(text):
    return float(text) if '.' in text else int(text)


def schema():
    return SC.zod_view(json.loads(SCHEMA_PATH.read_text()))


def records(doc):
    """(kind, ID, element) for each record of the file: tooling, then rules, then dispositions."""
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


def enforcement(e):
    return e.get('enforcement') if isinstance(e.get('enforcement'), dict) else {}


def tool_entry(doc, slot):
    return next((t for t in doc.get('tooling') or [] if isinstance(t, dict) and t.get('id') == f'TOOL.{slot}'), None)


def number_tokens(text):
    """The numbers of a text outside code spans."""
    return [number(m.group(1).replace(',', '') + (m.group(2) or '')) for m in NUMBER.finditer(CODE.sub(' ', str(text)))]


def option_numbers(value):
    """Every number in a linter options value, in order. Booleans are not numbers."""
    if is_number(value):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [n for v in value for n in option_numbers(v)] if isinstance(value, list) else []


def name_tokens(text):
    """Names in text: code spans, slash paths, and underscore words (excluding case-style names)."""
    text = str(text)
    out = {s[1:-1].strip() for s in CODE.findall(text)}
    rest = CODE.sub(' ', text)
    out |= {m.group(0).rstrip('.') for m in PATH.finditer(rest)}
    out |= {w for w in WORD.findall(PATH.sub(' ', rest)) if '_' in w and w.strip('_')}
    return {t for t in out if t and t.lower() not in CASE_WORDS}


def path_prefix(path):
    """The literal start of a path pattern: /v2/<resource> gives /v2."""
    return re.split(r'[<{]', path, 1)[0].rstrip('/')


def conventions(path=CONVENTIONS_PATH):
    return set(re.findall(r'^\| (CV-\d+) \|', Path(path).read_text(), re.M))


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


def copy_ids(docs):
    """Record IDs of a copy: values under 'id', and map keys shaped like an ID."""
    out = set()
    for d in walk_dicts(docs):
        for k, x in d.items():
            if k == 'id' and isinstance(x, (str, int)) and not isinstance(x, bool):
                out.add(str(x))
            if L.ID_KEY.match(k):
                out.add(k)
    return out


def listed_ids(docs, pattern, keys):
    out = []
    for n, d in docs.items():
        if fnmatch.fnmatch(n, pattern) and isinstance(d, dict):
            for key in keys:
                out += [str(x['id']) for x in d.get(key) or [] if isinstance(x, dict) and 'id' in x]
    return list(dict.fromkeys(out))


def read_input(path, name):
    if path is None:
        return None
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f'--{name} {path} cannot be read: {e}') from e
    if not isinstance(doc, dict):
        raise SC.BadInput(f'--{name} {path} is not a JSON object')
    return doc


def _parsed_json_str(value):
    if isinstance(value, str) and value.strip()[:1] in ('{', '['):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _find_constant_entries(stage, docs, name):
    if stage == 'requirements':
        params = [
            p for n, d in docs.items() if fnmatch.fnmatch(n, 'constants-*.json') and isinstance(d, dict)
            for p in d.get('parameters') or [] if isinstance(p, dict)
        ]
        return [p for p in params if name in (str(p.get('id')), str(p.get('name')))]
    return [d for d in walk_dicts(docs) if str(d.get('id')) == name]


def _resolve_source_value(v, stage, docs):
    if 'pointer' in v:
        hits = pointer_hits(docs, v['pointer'])
        if len(hits) != 1:
            return None, f"{stage} holds {len(hits)} values at {v['pointer']}, and one is needed"
        return (f"{stage} {v['pointer']}", hits[0]), None
    name = str(v.get('id'))
    found = _find_constant_entries(stage, docs, name)
    if len(found) != 1:
        return None, f'{stage} holds {len(found)} constants named {name}, and one is needed'
    return (name, found[0].get('value')), None


def source_number(v, ctx):
    """The number at the source of a values entry, an Absent, or the reason there is none."""
    stage = v.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    docs = ctx.ups[stage]
    if docs is None:
        return Absent(stage)
    resolved, err = _resolve_source_value(v, stage, docs)
    if err is not None:
        return err
    name, value = resolved[0], _parsed_json_str(resolved[1])
    if 'key' in v:
        if not isinstance(value, dict) or v['key'] not in value:
            return f"{name} has no key {v['key']}"
        value = value[v['key']]
    return value if is_number(value) else f'{name} holds no number'


def _class_model_names(doc, add):
    for i, rule in enumerate(doc.get('naming_rules') or []):
        text = rule if isinstance(rule, str) else (
            (rule.get('rule') or rule.get('text') or '') if isinstance(rule, dict) else ''
        )
        add(name_tokens(text), f'/naming_rules/{i}')


def _data_schema_names(doc, add):
    for i, rule in enumerate(doc.get('standard_rules') or []):
        if isinstance(rule, dict):
            add(name_tokens(str(rule.get('rule', ''))), f"standard rule {rule.get('id', i)}")
    if isinstance(doc.get('money_minor_suffix'), str):
        add({doc['money_minor_suffix']}, '/money_minor_suffix')
    for table, roles in (doc.get('fk_alias') or {}).items():
        if not table.startswith('_') and isinstance(roles, dict):
            add({c for c in roles.values() if isinstance(c, str)}, f'/fk_alias/{table}')


def _api_design_names(doc, add):
    for key, value in (doc.get('paths') or {}).items():
        if isinstance(value, str):
            add({path_prefix(m.group(0)) for m in PATH.finditer(value)} - {''}, f'/paths/{key}')
    for key, value in (doc.get('resource_names') or {}).items():
        if isinstance(value, str):
            add({value}, f'/resource_names/{key}')
    for e in doc.get('errors') or []:
        if isinstance(e, dict) and isinstance(e.get('code'), str):
            add({e['code']}, f"error {e.get('id')}")


_NAME_EXTRACTORS = types.MappingProxyType({
    'class-model': _class_model_names,
    'data-schema': _data_schema_names,
    'api-design': _api_design_names,
})


def upstream_names(stage, docs):
    """{name: where} for the names that the naming rules of one optional upstream copy set."""
    names = {}
    extractor = _NAME_EXTRACTORS.get(stage)
    if extractor is None:
        return names

    def add(tokens, where):
        for t in tokens:
            names.setdefault(t, where)

    for doc in docs.values():
        if isinstance(doc, dict):
            extractor(doc, add)
    return names


class Ctx:
    """What one check reads: the file, the upstream copies, the project inputs and the convention list."""

    def __init__(self, args, doc):
        self.doc, self.copy, self.docs = doc, args.copy, args.docs
        self.ups = self._load_upstreams(args.upstream)
        tooling = read_input(args.tooling, 'tooling')
        if tooling is not None and not isinstance(tooling.get('rows'), list):
            raise SC.BadInput(f'--tooling {args.tooling} holds no rows list')
        self.inputs = {'tooling': [r for r in tooling['rows'] if isinstance(r, dict)] if tooling else None}
        self.catalog = read_input(args.rule_catalog, 'rule-catalog')
        self.conventions = conventions()
        self.recs = records(doc)
        self.rules = [(rid, e) for kind, rid, e in self.recs if kind == 'rule']
        self.details, self._ids = [], {}

    def _load_upstreams(self, upstream_map):
        ups = {}
        for stage in REQUIRED:
            if not upstream_map.get(stage):
                raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
            ups[stage] = SC.copy_docs(upstream_map[stage])
        for stage in OPTIONAL:
            ups[stage] = SC.copy_docs(upstream_map[stage]) if upstream_map.get(stage) else None
        return ups

    def ids(self, stage):
        if stage not in self._ids:
            self._ids[stage] = copy_ids(self.ups[stage])
        return self._ids[stage]

    def tool(self, slot):
        entry = tool_entry(self.doc, slot)
        return entry.get('tool') if entry else None

    def note(self, rule_id, rid, text):
        self.details.append(f'{rule_id} {rid}: {short(text)}')
