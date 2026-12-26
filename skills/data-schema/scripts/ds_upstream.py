"""Constants, SQL inventory parsing, upstream copies, schema loading, and check context for prd:data-schema."""
import collections
import json
from pathlib import Path
import re
import sys
import types

HERE = Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / 'change' / 'scripts')
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import stage_contract as SC  # noqa: E402
from rule_engine import NotRun  # noqa: E402

STAGE = 'data-schema'
MODEL_SCHEMA = 'prd.data-schema.v1'
SPEC_SCHEMA = 'prd.data-schema-spec.v1'
ARTIFACT = 'data-schema-v1*.json'
SCHEMA = HERE.parent / 'references' / 'data-schema.schema.json'
SCHEMA_PATH = 'skills/data-schema/references/data-schema.schema.json'
PARSER = HERE / 'dbml_parse.js'
DBML_PACKAGE = '@dbml/core@12.1.0'
UPSTREAM = types.MappingProxyType({
    'class-model': 'class-model-v1*.json',
    'requirements': 'requirements-[0-9]*.json',
    'fmea': 'fmea-spec-*.json',
    'decision-network': 'decision-network-[0-9]*.json',
    'form-function': None,
})
PREFIX = 'DS.'
SHARED_ID = re.compile(r'^DB\.[a-z][a-z0-9_]*$')
ID_PATTERN = r'^(DS\.DB\.[a-z][a-z0-9_]*|SR\.[A-Za-z0-9]+|KA\.\d+|EV\.[a-z][a-z0-9_]*|TB\.\d+|XL\.\d+|DL\.\d+|NS\.\d+|EFF\.data-schema\..+)$'
LISTS = ('databases', 'standard_rules', 'key_aliases', 'enums', 'tables', 'cross_store_links', 'derived_links', 'not_stored')
KINDS = types.MappingProxyType({
    'DB.': 'database', 'SR.': 'standard_rule', 'KA.': 'key_alias', 'EV.': 'enum',
    'TB.': 'table', 'XL.': 'cross_store_link', 'DL.': 'derived_link', 'NS.': 'not_stored',
})
KIND_LIST = types.MappingProxyType({
    'database': 'databases', 'standard_rule': 'standard_rules', 'key_alias': 'key_aliases',
    'enum': 'enums', 'table': 'tables', 'cross_store_link': 'cross_store_links',
    'derived_link': 'derived_links', 'not_stored': 'not_stored',
})

SQL_ENGINES = frozenset({'postgres', 'postgresql', 'mysql', 'mariadb', 'mssql', 'sqlserver', 'oracle', 'sqlite'})
POSTGRES_TYPES = re.compile(
    r'^(text|varchar\(\d+\)|char\(\d+\)|character varying\(\d+\)|smallint|integer|int|bigint|numeric|numeric\(\d+, ?\d+\)|'
    r'decimal|decimal\(\d+, ?\d+\)|real|double precision|boolean|date|time|timetz|timestamp|timestamptz|interval|json|jsonb|'
    r'uuid|bytea|inet|cidr|citext|serial|bigserial|smallserial|tsvector)(\[\])?$'
)
ENGINE_TYPES = types.MappingProxyType({'postgres': POSTGRES_TYPES, 'postgresql': POSTGRES_TYPES})
SERIAL = types.MappingProxyType({'serial': 'integer', 'bigserial': 'bigint', 'smallserial': 'smallint'})
PERSONAL = ('indirect', 'direct', 'sensitive')
MANY = ('*', '1..*')
APPLIES = ('all', 'key', 'scoped', 'changes', 'command', 'soft_delete')
KEYWORDS = frozenset({
    'null', 'true', 'false', 'and', 'or', 'not', 'is', 'in', 'desc', 'asc', 'between',
    'case', 'when', 'then', 'else', 'end', 'like', 'ilike', 'any', 'all', 'distinct', 'from', 'as', 'interval',
})
RULES = types.MappingProxyType({
    f'DS.R{n}': 'stage' if n in (7, 9, 15, 16, 18, 25, 29, 30, 31, 35) else 'record'
    for n in range(1, 40)
})
ID = re.compile(r'(TB|CO|FK|IX|CK|XL)\.[0-9.]*[0-9]')


class BuildError(Exception):
    """A build step cannot resolve what the spec names. Nothing is written. rule names the rule the step serves."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


def id_key(value):
    return [int(n) for n in re.findall(r'\d+', str(value))] or [0]


def flow_sort(ids):
    return sorted(set(ids), key=id_key)


def lst(value):
    return value if isinstance(value, list) else []


def dct(value):
    return value if isinstance(value, dict) else {}


def singular(name):
    if name.endswith('ies'):
        return name[:-3] + 'y'
    if name.endswith('sses'):
        return name[:-2]
    if name.endswith('s') and not name.endswith('ss'):
        return name[:-1]
    return name


def role_word(role):
    return re.sub(r'_(ids?|refs?)$', '', str(role))


def strip_quoted(s):
    """s with the text inside single quotes blanked. Each position in the result is a position in s."""
    return re.sub(r"'(?:[^']|'')*'", lambda m: "'" + ' ' * (len(m.group(0)) - 2) + "'", s)


def norm(s):
    return re.sub(r'\s+', ' ', str(s)).strip()


def groups(s, keyword):
    """The inner text of each `keyword ( ... )` in s, with nested brackets, outside quotes."""
    out, plain = [], strip_quoted(s)
    for m in re.finditer(rf'\b{keyword}\s*\(', plain, re.I):
        depth, i = 1, m.end()
        while i < len(plain) and depth:
            depth += {'(': 1, ')': -1}.get(plain[i], 0)
            i += 1
        if depth == 0:
            out.append(norm(s[m.end():i - 1]))
    return out


def inline_unique(rest):
    plain = strip_quoted(rest)
    while True:
        shorter = re.sub(r'\([^()]*\)', '', plain)
        if shorter == plain:
            break
        plain = shorter
    return bool(re.search(r'\bunique\b', plain, re.I))


def default_of(rest):
    m = re.search(r"\bdefault\s+('(?:[^']|'')*'|[^\s,]+(?:\([^)]*\))?)", rest, re.I)
    return m.group(1) if m else None


def in_list(expr):
    m = re.fullmatch(r"(\w+) in \(([^()]*)\)", norm(expr), re.I)
    if not m:
        return None
    return m.group(1), [v.strip().strip("'\"") for v in m.group(2).split(',') if v.strip()]


def split_top(s):
    out, depth, cur, quoted = [], 0, [], False
    for ch in s:
        if ch == "'":
            quoted = not quoted
        if not quoted and ch in '([':
            depth += 1
        if not quoted and ch in ')]':
            depth -= 1
        if not quoted and depth == 0 and ch == ',':
            out.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    out.append(''.join(cur).strip())
    return [x for x in out if x]


def parse_index_def(d):
    """'(a, b desc) where x' gives columns, expressions, order and where. An expression keeps its text as a column."""
    start = d.index('(')
    depth, i = 0, start
    while i < len(d):
        depth += {'(': 1, ')': -1}.get(d[i], 0)
        if depth == 0:
            break
        i += 1
    cols, exprs, order = [], [], {}
    for item in split_top(d[start + 1:i]):
        m = re.fullmatch(r'(\w+)(?:\s+(asc|desc))?', item, re.I)
        if m:
            cols.append(m.group(1))
            if m.group(2) and m.group(2).lower() == 'desc':
                order[m.group(1)] = 'desc'
        else:
            cols.append(item)
            exprs.append(item)
    where = re.search(r'\bwhere\b (.*)$', d[i + 1:], re.I)
    return cols, exprs, order, (where.group(1).strip() if where else None)


def expr_names(expr):
    return [w for w in re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*)\b(?!\s*\()', strip_quoted(expr)) if w.lower() not in KEYWORDS]


def ids_of(items):
    return {str(x['id']) for x in lst(items) if isinstance(x, dict) and x.get('id')}


class Upstream:
    """The five upstream copies, read once. docs is {stage: {file name: document}}, as stage_contract.copy_docs gives."""

    def __init__(self, docs):
        missing = [s for s in UPSTREAM if s not in docs]
        if missing:
            raise SC.BadInput('the data schema needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        self.docs = docs
        self._load_class_model()
        self._load_other_stages(docs)

    def _load_class_model(self):
        cm = self.one('class-model')
        self.classes = collections.OrderedDict((c['id'], c) for c in lst(cm.get('classes')) if isinstance(c, dict) and c.get('id'))
        self.attrs = {
            a['id']: (cid, a) for cid, c in self.classes.items()
            for a in lst(c.get('attributes')) if isinstance(a, dict) and a.get('id')
        }
        self.assocs = collections.OrderedDict((a['id'], a) for a in lst(cm.get('associations')) if isinstance(a, dict) and a.get('id'))
        self.enums = {e['id']: e for e in lst(cm.get('enums')) if isinstance(e, dict) and e.get('id')}
        self.value_objects = {str(v[k]) for v in lst(cm.get('value_objects')) if isinstance(v, dict) for k in ('id', 'name') if v.get(k)}
        self.flows = set()
        for c in self.classes.values():
            self.flows |= set(self.writes(c['id'])) | set(self.reads(c['id']))
            for a in lst(c.get('attributes')):
                self.flows |= {str(f) for f in lst(dct(a).get('de_ids'))}

    def _load_other_stages(self, docs):
        req = self.one('requirements')
        self.requirements = set()
        for key in ('functional_requirements', 'nonfunctional_requirements', 'rows', 'nfrs'):
            self.requirements |= ids_of(req.get(key))
        self.failure_modes = ids_of(self.one('fmea').get('rows'))
        self.decisions = ids_of(self.one('decision-network').get('decisions'))
        self.forms = set()
        for doc in docs['form-function'].values():
            if isinstance(doc, dict):
                self.forms |= ids_of(doc.get('forms')) | ids_of(dct(doc.get('phase_1_form_inventory')).get('forms'))

    @classmethod
    def from_copies(cls, paths):
        return cls({stage: SC.copy_docs(path) for stage, path in paths.items()})

    def one(self, stage):
        doc = SC.one_doc(self.docs[stage], UPSTREAM[stage]) if UPSTREAM[stage] else {}
        if not isinstance(doc, dict):
            raise SC.BadInput(f'the {stage} file {UPSTREAM[stage]} is not a JSON object')
        return doc

    def pin(self, stage):
        return SC.sha256_canonical(self.docs[stage])

    def writes(self, cid):
        return [str(f) for f in lst(dct(dct(self.classes.get(cid)).get('flows')).get('writes'))]

    def reads(self, cid):
        return [str(f) for f in lst(dct(dct(self.classes.get(cid)).get('flows')).get('reads'))]

    def attr(self, aid):
        return (self.attrs.get(aid) or (None, {}))[1]


class Inventory:
    """The built-inventory project input: {head, tables: {name: {db, file, line, columns, constraints, alters, indexes}}}."""

    def __init__(self, doc):
        tables = doc.get('tables') if isinstance(doc, dict) else None
        if not isinstance(tables, dict):
            raise SC.BadInput('the built inventory holds no tables map')
        self.doc, self.head, self.tables = doc, doc.get('head'), tables

    def has(self, ref):
        t, _, c = str(ref).partition('.')
        if t not in self.tables:
            return False
        return not c or any(x.get('name') == c for x in lst(self.tables[t].get('columns')))

    def at(self, t, line):
        return f"{self.tables[t].get('file')}:{line}" if line is not None else None

    def primary_key(self, t):
        b = self.tables[t]
        for k in lst(b.get('constraints')):
            m = re.match(r'primary key \(([^)]*)\)', norm(k.get('text', '')), re.I)
            if m:
                return [c.strip() for c in m.group(1).split(',')]
        return [c['name'] for c in lst(b.get('columns')) if re.search(r'\bprimary key\b', c.get('rest', ''), re.I)]

    def foreign_keys(self, t):
        """[(columns, target table, target columns)] of the built table."""
        out, b = [], self.tables[t]
        for k in lst(b.get('constraints')):
            m = re.match(r'foreign key \(([^)]*)\) references (\w+) ?\(([^)]*)\)', norm(k.get('text', '')), re.I)
            if m:
                out.append(([c.strip() for c in m.group(1).split(',')], m.group(2), [c.strip() for c in m.group(3).split(',')]))
        for c in lst(b.get('columns')):
            m = re.search(r'\breferences (\w+) ?\((\w+)\)', c.get('rest', ''), re.I)
            if m:
                out.append(([c['name']], m.group(1), [m.group(2)]))
        return out

    def checks(self, t):
        """[(column or None, expression, place)] of every check of the built table, after the checks an alter drops."""
        b, out = self.tables[t], []
        dropped = {
            m.group(1) for a in lst(b.get('alters'))
            for m in re.finditer(r'drop constraint (?:if exists )?(\w+)', a.get('text', ''), re.I)
        }
        for c in lst(b.get('columns')):
            if f"{t}_{c['name']}_check" not in dropped:
                out += [(c['name'], e, self.at(t, c.get('line'))) for e in groups(c.get('rest', ''), 'check')]
        for k in lst(b.get('constraints')):
            if re.match(r'(constraint \w+ )?check\b', norm(k.get('text', '')), re.I):
                out += [(None, e, self.at(t, k.get('line'))) for e in groups(k['text'], 'check')]
        for a in lst(b.get('alters')):
            m = re.search(r'add constraint (\w+) check', a.get('text', ''), re.I)
            if m and m.group(1) not in dropped:
                out += [(None, e, a.get('at')) for e in groups(a['text'], 'check')]
        return out


class Tooling:
    """The tooling project input: {rows: [{id, category, product, version}]}. It stands in for a tech stack stage."""

    def __init__(self, doc):
        rows = doc.get('rows') if isinstance(doc, dict) else None
        if not isinstance(rows, list):
            raise SC.BadInput('the tooling input holds no rows list')
        self.doc = doc
        self.rows = collections.OrderedDict((str(r['id']), r) for r in rows if isinstance(r, dict) and r.get('id'))

    def engine(self, ids):
        hit = next((self.rows[i] for i in ids if i in self.rows and self.rows[i].get('category') in ('database', 'store')), None)
        return str(hit['product']).lower() if hit and hit.get('product') else None


def load_schema():
    with open(SCHEMA) as f:
        return SC.zod_view(json.load(f))


def schema_errors(model):
    """[(JSON pointer, message)] of the data schema against the stage schema."""
    jsonschema = SC.load_jsonschema()
    errors = jsonschema.Draft7Validator(load_schema()).iter_errors(model)
    return [('/' + '/'.join(str(p) for p in e.absolute_path), e.message[:300])
            for e in sorted(errors, key=lambda e: [str(p) for p in e.absolute_path])]


def schema_owner(model, pointer):
    """The record a schema error sits in: a table or a record of a root list. None for the root."""
    parts = pointer.strip('/').split('/')
    if len(parts) >= 2 and parts[0] in LISTS and parts[1].isdigit():
        items = model.get(parts[0])
        if isinstance(items, list) and int(parts[1]) < len(items) and isinstance(items[int(parts[1])], dict):
            rec = items[int(parts[1])]
            return str(rec.get('id') or rec.get('name') or pointer)
    return None


def xid(x, *keys):
    for k in ('id',) + keys:
        if isinstance(x, dict) and x.get(k):
            return str(x[k])
    return '?'


__all__ = (
    'APPLIES', 'ARTIFACT', 'BuildError', 'DBML_PACKAGE', 'ENGINE_TYPES', 'HERE', 'ID',
    'ID_PATTERN', 'Inventory', 'KEYWORDS', 'KINDS', 'KIND_LIST', 'LISTS', 'MANY',
    'MODEL_SCHEMA', 'NotRun', 'PARSER', 'PERSONAL', 'POSTGRES_TYPES', 'PREFIX', 'RULES',
    'SC', 'SCHEMA', 'SCHEMA_PATH', 'SERIAL', 'SHARED_ID', 'SPEC_SCHEMA', 'SQL_ENGINES',
    'STAGE', 'Tooling', 'UPSTREAM', 'Upstream', 'dct', 'default_of', 'expr_names',
    'flow_sort', 'groups', 'id_key', 'ids_of', 'in_list', 'inline_unique', 'load_schema',
    'lst', 'norm', 'parse_index_def', 'role_word', 'schema_errors', 'schema_owner',
    'singular', 'split_top', 'strip_quoted', 'xid',
)
