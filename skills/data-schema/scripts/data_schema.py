#!/usr/bin/env python3
"""prd:data-schema. Build the data schema of a design from a spec, the class model and four more upstream copies,
then check and draw it.

  data_schema.py build --spec <spec.json> --upstream <stage>=<copy>... --tooling <file> [--built-inventory <file>] --out-dir <dir>
  data_schema.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                       [--built-inventory <file>] [--tooling <file>] [--dbml <file>] [--markdown <file>] [--drawing <file>]
  data_schema.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  data_schema.py draw  --copy <copy> --out data-schema-<YYYYMMDDTHHMMSSZ>.openflow.json

The upstream stages are class-model, requirements, fmea, decision-network and form-function. The store engine comes from
the project input tooling. build writes data-schema-v1-<stamp>.json, then data-schema-<stamp>.md and data-schema-<stamp>.dbml
from that JSON. When a step fails it writes nothing and names the failing rule. The rules are in ../references/checks.md.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with a Python that has jsonschema.
"""
import argparse
import collections
import datetime
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402

STAGE = 'data-schema'
MODEL_SCHEMA = 'prd.data-schema.v1'
SPEC_SCHEMA = 'prd.data-schema-spec.v1'
ARTIFACT = 'data-schema-v1*.json'
SCHEMA = HERE.parent / 'references' / 'data-schema.schema.json'
SCHEMA_PATH = 'skills/data-schema/references/data-schema.schema.json'
PARSER = HERE / 'dbml_parse.js'
DBML_PACKAGE = '@dbml/core@12.1.0'
UPSTREAM = {'class-model': 'class-model-v1*.json', 'requirements': 'requirements-[0-9]*.json', 'fmea': 'fmea-spec-*.json',
            'decision-network': 'decision-network-[0-9]*.json', 'form-function': None}
# ffbd holds DB.<name> records too (a data block), and check.py T6 allows a record ID once in a change. So the change record
# of a database carries PREFIX, as DS.DB.main. The element in the file keeps DB.main.
PREFIX = 'DS.'
SHARED_ID = re.compile(r'^DB\.[a-z][a-z0-9_]*$')
ID_PATTERN = r'^(DS\.DB\.[a-z][a-z0-9_]*|SR\.[A-Za-z0-9]+|KA\.\d+|EV\.[a-z][a-z0-9_]*|TB\.\d+|XL\.\d+|DL\.\d+|NS\.\d+|EFF\.data-schema\..+)$'
LISTS = ('databases', 'standard_rules', 'key_aliases', 'enums', 'tables', 'cross_store_links', 'derived_links', 'not_stored')
KINDS = {'DB.': 'database', 'SR.': 'standard_rule', 'KA.': 'key_alias', 'EV.': 'enum', 'TB.': 'table', 'XL.': 'cross_store_link',
         'DL.': 'derived_link', 'NS.': 'not_stored'}

SQL_ENGINES = {'postgres', 'postgresql', 'mysql', 'mariadb', 'mssql', 'sqlserver', 'oracle', 'sqlite'}
POSTGRES_TYPES = re.compile(
    r'^(text|varchar\(\d+\)|char\(\d+\)|character varying\(\d+\)|smallint|integer|int|bigint|numeric|numeric\(\d+, ?\d+\)|'
    r'decimal|decimal\(\d+, ?\d+\)|real|double precision|boolean|date|time|timetz|timestamp|timestamptz|interval|json|jsonb|'
    r'uuid|bytea|inet|cidr|citext|serial|bigserial|smallserial|tsvector)(\[\])?$')
ENGINE_TYPES = {'postgres': POSTGRES_TYPES, 'postgresql': POSTGRES_TYPES}
SERIAL = {'serial': 'integer', 'bigserial': 'bigint', 'smallserial': 'smallint'}
PERSONAL = ('indirect', 'direct', 'sensitive')
MANY = ('*', '1..*')
KEYWORDS = {'null', 'true', 'false', 'and', 'or', 'not', 'is', 'in', 'desc', 'asc', 'between', 'case', 'when', 'then', 'else',
            'end', 'like', 'ilike', 'any', 'all', 'distinct', 'from', 'as', 'interval'}

# Each rule and its class. record: the evidence belongs to one table or one record of the root lists.
RULES = collections.OrderedDict(
    [(f'DS.R{n}', 'stage' if n in (7, 9, 15, 16, 18, 25, 29, 30, 31, 35) else 'record') for n in range(1, 40)])


class BuildError(Exception):
    """A build step cannot resolve what the spec names. Nothing is written. rule names the rule the step serves."""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule


class NotRun:
    """A rule that could not be judged, with the reason. The report marks it not_run."""

    def __init__(self, reason):
        self.reason = reason


class _NotRun(Exception):
    pass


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


# SQL text of the built inventory. Read here with brackets and quotes counted, never by a fixed position.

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


# Upstream copies and project inputs.

def ids_of(items):
    return {str(x['id']) for x in lst(items) if isinstance(x, dict) and x.get('id')}


class Upstream:
    """The five upstream copies, read once. docs is {stage: {file name: document}}, as stage_contract.copy_docs gives."""

    def __init__(self, docs):
        missing = [s for s in UPSTREAM if s not in docs]
        if missing:
            raise SC.BadInput('the data schema needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        self.docs = docs
        cm = self.one('class-model')
        self.classes = collections.OrderedDict((c['id'], c) for c in lst(cm.get('classes')) if isinstance(c, dict) and c.get('id'))
        self.attrs = {}
        for cid, c in self.classes.items():
            for a in lst(c.get('attributes')):
                if isinstance(a, dict) and a.get('id'):
                    self.attrs[a['id']] = (cid, a)
        self.assocs = collections.OrderedDict((a['id'], a) for a in lst(cm.get('associations')) if isinstance(a, dict) and a.get('id'))
        self.enums = {e['id']: e for e in lst(cm.get('enums')) if isinstance(e, dict) and e.get('id')}
        self.value_objects = {str(v[k]) for v in lst(cm.get('value_objects')) if isinstance(v, dict) for k in ('id', 'name') if v.get(k)}
        self.flows = set()
        for c in self.classes.values():
            self.flows |= set(self.writes(c['id'])) | set(self.reads(c['id']))
            for a in lst(c.get('attributes')):
                self.flows |= {str(f) for f in lst(dct(a).get('de_ids'))}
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
    """The built-inventory project input: {head, tables: {name: {db, file, line, columns: [{name, sql_type, rest, line}],
    constraints: [{text, line}], alters: [{text, at}], indexes: [{name, def, unique, at}]}}}. alters and indexes are optional."""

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
        dropped = set()
        for a in lst(b.get('alters')):
            for m in re.finditer(r'drop constraint (?:if exists )?(\w+)', a.get('text', ''), re.I):
                dropped.add(m.group(1))
        for c in lst(b.get('columns')):
            if f"{t}_{c['name']}_check" in dropped:
                continue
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


# The build: spec plus upstream into one data schema.

APPLIES = ('all', 'key', 'scoped', 'changes', 'command', 'soft_delete')


def derive(spec, up, inv, tooling, stamp):
    """The data schema of the spec. Raises BuildError when the spec names something the inputs do not hold."""
    if not isinstance(spec, dict) or spec.get('_schema') != SPEC_SCHEMA:
        raise BuildError('DS.S1', f'the spec _schema is not {SPEC_SCHEMA}')
    used = collections.defaultdict(set)

    rules = []
    for r in spec.get('standard_rules', []):
        cites = {k: list(r.get(k, [])) for k in ('requirements', 'decisions', 'forms', 'failure_modes', 'built')}
        out = {'id': r['id'], 'name': r['name'], 'rule': r['rule'], 'role': r.get('role'), **cites,
               'estimate': [] if any(cites.values()) else ['cite']}
        for k in ('on_delete', 'stems', 'column', 'index'):
            if k in r:
                out[k] = r[k]
        if 'column' in r and r['column'].get('applies') not in APPLIES:
            raise BuildError('DS.R4', f"{r['id']} column applies to {r['column'].get('applies')}, which is not one of {', '.join(APPLIES)}")
        rules.append(out)
    RID = {r['id']: r for r in rules}

    def role(name, rule, why):
        hits = [r['id'] for r in rules if r['role'] == name]
        if len(hits) != 1:
            raise BuildError(rule, f'{why} needs one standard rule of role {name}, and the spec has {len(hits)}')
        return hits[0]

    stems = dict(RID[role('key_column', 'DS.R22', 'a key column')].get('stems') or {}) if any(r['role'] == 'key_column' for r in rules) else {}

    def stem(table_name):
        if table_name in stems:
            used['stems'].add(table_name)
            return stems[table_name]
        return singular(table_name)

    databases = []
    for d in spec.get('databases', []):
        engine = tooling.engine(d.get('tooling', []))
        databases.append({'id': f"DB.{d['name']}", 'name': d['name'], 'engine': engine, 'personal_data': d.get('personal_data', True),
                          'note': d.get('note'), 'tooling': list(d.get('tooling', [])), 'decisions': list(d.get('decisions', [])),
                          'forms': list(d.get('forms', [])), 'estimate': [] if engine else ['engine']})
    DBS = {d['name'] for d in databases}
    sql_types = spec.get('sql_types', {})
    suffix = spec.get('money_minor_suffix')
    optional_columns = {(o['table'], o['column']): o['why'] for o in spec.get('optional_columns', [])}
    optional_keys = {(o['table'], o['association']): o['why'] for o in spec.get('optional_keys', [])}
    column_names = spec.get('column_names', {})
    shared = {(o['table'], o['column']) for o in spec.get('shared_columns', [])}
    pii_by_type = spec.get('pii_by_domain_type', {})
    aliases = {(k['table'], k['role']): k for k in spec.get('key_aliases', [])}
    alias_of = {}
    derived_spec = {x['association']: x for x in spec.get('derived_links', [])}
    cross_spec = {x['association']: x for x in spec.get('cross_store_links', [])}

    by_table = collections.OrderedDict()
    for row in spec.get('tables', []):
        if row['class'] not in up.classes:
            raise BuildError('DS.R2', f"spec table {row['table']} names class {row['class']}, which the class model lacks")
        if row['db'] not in DBS:
            raise BuildError('DS.R36', f"spec table {row['table']} names database {row['db']}, which the spec lacks")
        by_table.setdefault(row['table'], []).append(row)

    tables, T = [], {}

    class Tab:
        """One table being built: its record, and the counters of its record IDs."""

        def __init__(self, rec):
            self.rec, self.cols = rec, collections.OrderedDict()
            self.num = rec['id'].split('.')[1]
            self.n = collections.Counter()

        def next_id(self, prefix):
            self.n[prefix] += 1
            return f'{prefix}.{self.num}.{self.n[prefix]:02d}'

        def add(self, col):
            name = col['name']
            if name in self.cols:
                prev = self.cols[name]
                if col.get('attribute_ref') and prev.get('attribute_ref') and col['attribute_ref'] != prev['attribute_ref']:
                    if (self.rec['name'], name) not in shared:
                        raise BuildError('DS.R5', f"{self.rec['name']}.{name} is named by {prev['attribute_ref']} and {col['attribute_ref']}, "
                                                  'and the spec names no shared column')
                    used['shared'].add((self.rec['name'], name))
                    prev.setdefault('also_attribute_refs', []).append(col['attribute_ref'])
                    return prev
                if col.get('attribute_ref') and not prev.get('attribute_ref'):
                    for k in ('attribute_ref', 'pii_class', 'pii_reason', 'value_object_ref', 'estimate'):
                        if k in col:
                            prev[k] = col[k]
                    prev['standard_rule'] = col.get('standard_rule')
                    if col.get('check') and not prev.get('check'):
                        prev['check'] = col['check']
                    elif col.get('check') and prev.get('check'):
                        prev['check']['enum'] = col['check'].get('enum')
                return prev
            base = {'id': self.next_id('CO'), 'name': name, 'sql_type': None, 'nullable': True, 'default': None, 'status': None,
                    'attribute_ref': None, 'association_ref': None, 'standard_rule': None, 'pii_class': None, 'estimate': []}
            self.cols[name] = {**base, **col, 'id': base['id']}
            return self.cols[name]

    def new_table(name, db, status, **fields):
        rec = {'id': f'TB.{len(tables) + 1:02d}', 'name': name, 'db': db, 'class_refs': [], 'junction_of': [], 'serves': [],
               'status': status, 'at': None, 'scoped': False, 'primary_key': [], 'discriminator': None, 'write_once': False,
               'columns': [], 'checks': [], 'foreign_keys': [], 'indexes': [],
               'retention': {'rule': None, 'requirements': [], 'failure_modes': []}, 'personal_data': None, 'estimate': [], **fields}
        tab = Tab(rec)
        tables.append(tab)
        T[name] = tab
        return tab

    def applies(rule_column, rows, key):
        how = rule_column['applies']
        if how == 'all':
            return bool(rows)
        if how == 'key':
            return rule_column['name'] in key
        if how == 'scoped':
            return any(r.get('scoped') for r in rows)
        if how == 'changes':
            return any(r.get('changes') for r in rows)
        return any(r.get(how) for r in rows)

    def std_column(rule, status):
        c = rule['column']
        return {'name': c['name'], 'sql_type': c['sql_type'], 'nullable': bool(c['nullable']), 'default': c.get('default'),
                'identity': bool(c.get('identity')), 'standard_rule': rule['id'], 'status': status}

    def built_columns(tab, name, classes, rows, key):
        b = inv.tables[name]
        disc = next((r['discriminator']['column'] for r in rows if r.get('discriminator')), None)
        for bc in lst(b.get('columns')):
            rest = bc.get('rest') or ''
            col = {'name': bc['name'], 'sql_type': str(bc['sql_type']).lower(),
                   'nullable': not re.search(r'\bnot null\b|\bprimary key\b', rest, re.I), 'default': default_of(rest),
                   'status': 'built', 'at': inv.at(name, bc.get('line'))}
            if re.search(r'\bgenerated\b.*\bas identity\b', rest, re.I):
                col['identity'] = True
            if inline_unique(rest):
                col['unique'] = True
            named = [a for c in classes for a in lst(up.classes[c].get('attributes')) if a.get('built_column') == f"{name}.{bc['name']}"]
            attr = named[0] if named else None
            if len(named) > 1:
                if (name, bc['name']) not in shared:
                    raise BuildError('DS.R5', f"built column {name}.{bc['name']} is named by {', '.join(a['id'] for a in named)}, "
                                              'and the spec names no shared column')
                used['shared'].add((name, bc['name']))
                col['also_attribute_refs'] = [a['id'] for a in named[1:]]
            if attr:
                col.update(column_cites(attr, classes, rows))
            elif bc['name'] == disc:
                col['standard_rule'] = role('discriminator', 'DS.R4', f"the kind column {name}.{disc}")
            else:
                std = next((r for r in rules if 'column' in r and r['column']['name'] == bc['name'] and applies(r['column'], rows, key)), None)
                col['standard_rule'] = std['id'] if std else role('built_column', 'DS.R4', f"built column {name}.{bc['name']}")
            tab.add(col)
        for column_name, expr, place in inv.checks(name):
            hit = in_list(expr)
            if hit and hit[0] in tab.cols:
                tab.cols[hit[0]]['check'] = {**tab.cols[hit[0]].get('check', {}), 'values': hit[1], 'at': place}
                tab.cols[hit[0]]['check'].setdefault('enum', None)
            elif column_name and column_name in tab.cols:
                prev = tab.cols[column_name].get('check_expr')
                tab.cols[column_name]['check_expr'] = f'{prev} and {expr}' if prev else expr
            else:
                tab.rec['checks'].append({'id': tab.next_id('CK'), 'expr': expr, 'status': 'built', 'at': place, 'standard_rule': None,
                                          'attribute_refs': [], 'requirements': []})

    def column_cites(a, classes, rows):
        """The cite fields of the column that holds attribute a: the attribute, its personal-data class, its rule."""
        t = str(a.get('domain_type'))
        out = {'attribute_ref': a['id'], 'standard_rule': None}
        if t in pii_by_type:
            used['pii'].add(t)
            out['pii_class'], out['pii_reason'] = pii_by_type[t]['pii_class'], pii_by_type[t].get('why')
        else:
            out['pii_class'] = a.get('pii_class')
        out['estimate'] = [] if out['pii_class'] is not None else ['pii_class']
        if t.startswith('Enum:'):
            out['standard_rule'] = role('enum_check', 'DS.R4', f"enum attribute {a['id']}")
            enum = up.enums.get(t[5:])
            if enum is None:
                raise BuildError('DS.R36', f"{a['id']} names {t[5:]}, which the class model lacks")
            out['check'] = {'values': list(enum.get('values') or []), 'enum': 'EV.' + t[8:], 'at': None}
        elif t.startswith('VO:'):
            out['standard_rule'] = role('value_object', 'DS.R10', f"value object attribute {a['id']}")
            out['value_object_ref'] = t[3:]
        elif t == 'Money':
            out['standard_rule'] = role('money_unit', 'DS.R39', f"money attribute {a['id']}")
        return out

    def sql_type_of(a):
        t = str(a.get('domain_type'))
        if t.startswith('Enum:'):
            base = 'text'
        elif t.startswith('VO:'):
            if 'VO' not in sql_types:
                raise BuildError('DS.R12', f"{a['id']} has value object {t[3:]}, and the spec sql_types name no SQL type under VO for it")
            return sql_types['VO']
        elif t in sql_types:
            base = sql_types[t]
        else:
            raise BuildError('DS.R12', f"{a['id']} has domain type {t}, and the spec sql_types name no SQL type for it")
        return base + '[]' if a.get('multiplicity') in MANY else base

    # Tables of the spec.
    for name, rows in by_table.items():
        classes = [r['class'] for r in rows]
        built = inv is not None and name in inv.tables
        status = 'built' if built else 'proposed'
        key = list(rows[0].get('key') or (inv.primary_key(name) if built else []))
        if not key:
            raise BuildError('DS.R21', f'spec table {name} names no key, and no built table gives one')
        tab = new_table(name, rows[0]['db'], status, class_refs=classes, scoped=any(r.get('scoped') for r in rows),
                        at=inv.at(name, inv.tables[name].get('line')) if built else None, primary_key=key,
                        write_once=not any(r.get('changes') for r in rows))
        new_status = 'addition' if built else 'proposed'
        if built:
            built_columns(tab, name, classes, rows, key)
        for r in rules:
            if 'column' in r and r['column']['applies'] in ('key', 'scoped') and applies(r['column'], rows, key):
                tab.add(std_column(r, new_status))
        disc = [r['discriminator'] for r in rows if r.get('discriminator')]
        if disc:
            tab.rec['discriminator'] = disc[0]['column']
            tab.add({'name': disc[0]['column'], 'sql_type': 'text', 'nullable': False, 'status': new_status,
                     'standard_rule': role('discriminator', 'DS.R4', f'the kind column of {name}'),
                     'check': {'values': [d['value'] for d in disc], 'enum': None, 'at': None}})
        for c in classes:
            for x in spec.get('extra_columns', {}).get(c, []):
                if x.get('standard_rule') not in RID:
                    raise BuildError('DS.R4', f"extra column {name}.{x['name']} cites standard rule {x.get('standard_rule')}, which the spec lacks")
                tab.add({k: v for k, v in x.items() if k != 'why'} | {'status': new_status, 'rule': x.get('why')})
                used['extra'].add((c, x['name']))
        for c in classes:
            row = next(r for r in rows if r['class'] == c)
            for a in lst(up.classes[c].get('attributes')):
                if a.get('derived') or (a.get('built_column') and str(a['built_column']).split('.')[0] == name and built):
                    continue
                cname = column_names.get(c, {}).get(a['name'], a['name'])
                if cname != a['name']:
                    used['names'].add((c, a['name']))
                if a.get('domain_type') == 'Money' and suffix and not cname.endswith(suffix):
                    cname += suffix
                why = optional_columns.get((name, cname))
                if why:
                    used['optional_columns'].add((name, cname))
                col = {'name': cname, 'sql_type': sql_type_of(a), 'status': new_status,
                       'nullable': not a.get('required') or len(classes) > 1 or bool(why) or built, **column_cites(a, classes, rows)}
                if built and a.get('required') and len(classes) == 1 and not why:
                    col['backfill'] = (f"The class model says {a['id']} is required. Built rows hold no value, so the column is added "
                                       'nullable. Add not null only after every row is backfilled.')
                if why:
                    col['optional_because'] = why
                if len(classes) > 1 and a.get('required'):
                    col['rule'] = f"Required when {disc[0]['column']} is {row['discriminator']['value']}" if disc and row.get('discriminator') \
                        else f"Required for {up.classes[c].get('name')}"
                tab.add(col)
        for r in rules:
            if 'column' in r and r['column']['applies'] not in ('key', 'scoped') and applies(r['column'], rows, key):
                col = std_column(r, new_status)
                if built and not col['nullable'] and not col['default']:
                    col.update(nullable=True, backfill=f"{r['id']} makes {col['name']} not null. Built rows hold no value, so the column "
                                                       'is added nullable. Add not null only after every row is backfilled.')
                tab.add(col)
        for k in key:
            if k not in tab.cols:
                raise BuildError('DS.R21', f'the key of {name} names {k}, and no attribute, standard rule or built column gives it')
        first = next((r for r in rows if r.get('retention')), {})
        if first:
            tab.rec['retention'] = {'rule': first['retention'].get('rule'), 'requirements': list(first['retention'].get('requirements', [])),
                                    'failure_modes': list(first['retention'].get('failure_modes', []))}
        mark = next((r['personal_data'] for r in rows if r.get('personal_data')), None)
        if mark:
            tab.rec['personal_data'] = {'handling': mark.get('handling'), 'requirements': list(mark.get('requirements', [])),
                                        'failure_modes': list(mark.get('failure_modes', []))}

    # Built tables that serve classes and hold no class of their own.
    for name, info in spec.get('built_only_tables', {}).items():
        if inv is None or name not in inv.tables:
            raise BuildError('DS.R38', f'built_only_tables names {name}, which the built inventory lacks')
        db = info.get('db') or inv.tables[name].get('db')
        if db not in DBS:
            raise BuildError('DS.R36', f'built table {name} sits in database {db}, which the spec lacks')
        tab = new_table(name, db, 'built', serves=list(info['serves']), at=inv.at(name, inv.tables[name].get('line')),
                        primary_key=inv.primary_key(name), why=info.get('why'))
        built_columns(tab, name, list(info['serves']), [], tab.rec['primary_key'])

    # Keys, junction tables and links, one per association of the class model.
    home = {}
    for tab in tables:
        for c in tab.rec['class_refs']:
            home.setdefault(c, tab)
    links, derived = [], []

    def place(a):
        """(holder, target, multiplicity of the target end) of an association, or a junction, or None."""
        src, dst = home.get(a.get('from')), home.get(a.get('to'))
        if src is None or dst is None or a['id'] in derived_spec:
            return None
        many_to, many_from = a.get('to_mult') in MANY, a.get('from_mult') in MANY
        if many_to and many_from:
            return ('junction', src, dst, None)
        if many_to:
            return ('key', dst, src, a.get('from_mult'))
        return ('key', src, dst, a.get('to_mult'))

    placed = {aid: place(a) for aid, a in up.assocs.items()}

    def role_of(a):
        return role_word(a['roles'][-1]) if a.get('roles') else None

    roles_between = collections.defaultdict(set)
    for aid, p in placed.items():
        if p and p[0] == 'key':
            roles_between[(p[1].rec['name'], p[2].rec['name'])].add(role_of(up.assocs[aid]) or aid)
    on_delete = None

    def key_columns(holder, target, a, mult, use_role):
        """The key columns on holder for target, added when holder lacks them."""
        rw = role_of(a)
        names = []
        for part in target.rec['primary_key']:
            alias = aliases.get((holder.rec['name'], rw))
            if alias:
                used['aliases'].add((holder.rec['name'], rw))
                cname = alias['column']
                if cname not in holder.cols:
                    raise BuildError('DS.R21', f"key alias {holder.rec['name']}.{rw} names {cname}, which {holder.rec['name']} lacks")
                rule_id = role('fk_alias', 'DS.R37', 'a key alias')
                alias_of[(holder.rec['name'], rw)] = a['id']
            else:
                if part == 'id' and use_role and rw is None:
                    raise BuildError('DS.R22', f"{a['id']} needs its role to name its key on {holder.rec['name']}, and the class model gives it no role")
                cname = (f'{rw}_id' if use_role else f"{stem(target.rec['name'])}_id") if part == 'id' else part
                rule_id = role('key_column', 'DS.R22', 'a key column')
            if cname in holder.cols:
                col = holder.cols[cname]
                if col.get('association_ref') is None:
                    col['association_ref'] = a['id']
                if not col.get('attribute_ref') and (alias or col.get('standard_rule') in (None, *[r['id'] for r in rules if r['role'] == 'built_column'])):
                    col['standard_rule'] = rule_id
            else:
                tcol = target.cols.get(part)
                if tcol is None:
                    raise BuildError('DS.R21', f"{target.rec['name']} has no key column {part}")
                why = optional_keys.get((holder.rec['name'], a['id']))
                if why:
                    used['optional_keys'].add((holder.rec['name'], a['id']))
                by_mult = str(mult or '').startswith('0') or len(holder.rec['class_refs']) > 1
                built = holder.rec['status'] == 'built'
                col = {'name': cname, 'sql_type': SERIAL.get(tcol['sql_type'], tcol['sql_type']), 'nullable': by_mult or bool(why) or built,
                       'association_ref': a['id'], 'standard_rule': rule_id, 'status': 'addition' if built else 'proposed'}
                if why:
                    col['optional_because'] = why
                if built and not by_mult and not why:
                    col['backfill'] = (f"The class model says {a['id']} gives exactly one {target.rec['name']} row. Built rows hold no value, "
                                       'so the column is added nullable. Add not null only after every row is backfilled.')
                holder.add(col)
            names.append(cname)
        return names

    def connect(holder, target, a, cols, ref_cols, mult_from):
        nonlocal on_delete
        if holder.rec['db'] != target.rec['db']:
            spec_link = cross_spec.get(a['id'])
            if spec_link:
                used['cross'].add(a['id'])
            replaced = spec_link.get('replaced_by') if spec_link else None
            links.append({'id': f'XL.{len(links) + 1:02d}', 'association_ref': a['id'], 'table': holder.rec['name'], 'database': holder.rec['db'],
                          'columns': cols, 'references': {'table': target.rec['name'], 'database': target.rec['db'], 'columns': ref_cols},
                          'replaced_by': replaced, 'estimate': [] if replaced else ['replaced_by']})
            return
        if any(fk['columns'] == cols and fk['references']['table'] == target.rec['name'] for fk in holder.rec['foreign_keys']):
            return
        on_delete = on_delete or role('on_delete', 'DS.R6', 'a foreign key')
        if not RID[on_delete].get('on_delete'):
            raise BuildError('DS.R6', f'standard rule {on_delete} of role on_delete names no on_delete action')
        built_fk = holder.rec['status'] == 'built' and any(c == cols and t == target.rec['name'] for c, t, _ in inv.foreign_keys(holder.rec['name']))
        fk = {'id': holder.next_id('FK'), 'association_ref': a['id'], 'columns': cols, 'references': {'table': target.rec['name'], 'columns': ref_cols},
              'on_delete': RID[on_delete]['on_delete'], 'on_delete_reason': on_delete,
              'one_to_one': mult_from in ('0..1', '1'), 'status': 'built' if built_fk else ('addition' if holder.rec['status'] == 'built' else 'proposed')}
        if holder.rec['status'] == 'built' and not built_fk and target.rec['status'] == 'proposed' \
                and all(holder.cols[c]['status'] == 'built' for c in cols):
            fk['needs_backfill'] = (f"{target.rec['name']} is a new empty table and {holder.rec['name']} already holds rows. Before this key, insert one "
                                    f"{target.rec['name']} row for each distinct ({', '.join(cols)}) of {holder.rec['name']}.")
        holder.rec['foreign_keys'].append(fk)

    for aid, a in up.assocs.items():
        if aid in derived_spec:
            used['derived'].add(aid)
            holder = home.get(a.get('from'))
            derived.append({'id': f'DL.{len(derived) + 1:02d}', 'association_ref': aid, 'table': holder.rec['name'] if holder else None,
                            'why': derived_spec[aid]['why']})
            continue
        p = placed[aid]
        if p is None:
            continue
        if p[0] == 'junction':
            src, dst = p[1], p[2]
            if src is dst:
                continue
            name = f"{src.rec['name']}_{dst.rec['name']}"
            if name in T:
                continue
            j = new_table(name, src.rec['db'], 'proposed', junction_of=[aid], estimate=['retention'])
            sides = []
            for side in (src, dst):
                cols = []
                for part in side.rec['primary_key']:
                    cname = f"{stem(side.rec['name'])}_id" if part == 'id' else part
                    tcol = side.cols[part]
                    j.add({'name': cname, 'sql_type': SERIAL.get(tcol['sql_type'], tcol['sql_type']), 'nullable': False, 'association_ref': aid,
                           'standard_rule': role('key_column', 'DS.R22', 'a junction key'), 'status': 'proposed'})
                    cols.append(cname)
                sides.append((side, cols))
            j.rec['primary_key'] = [c for _, cols in sides for c in cols]
            for side, cols in sides:
                connect(j, side, a, cols, list(side.rec['primary_key']), None)
            continue
        _, holder, target, mult = p
        use_role = len(roles_between[(holder.rec['name'], target.rec['name'])]) > 1 or holder is target
        cols = key_columns(holder, target, a, mult, use_role)
        mult_from = a.get('from_mult') if holder is home.get(a.get('from')) else a.get('to_mult')
        connect(holder, target, a, cols, list(target.rec['primary_key']), mult_from)

    # Indexes.
    def serves_of(tab, kind):
        cl = tab.rec['class_refs'] or tab.rec['serves']
        flows = [f for c in cl for f in (up.writes(c) if kind == 'w' else up.reads(c))]
        return flow_sort(flows)[:4]

    def add_index(tab, have, **ix):
        definition = (tuple(ix['columns']), bool(ix['unique']), ix.get('where'))
        if definition in have and not ix.get('_keep'):
            return
        ix.pop('_keep', None)
        names = {i['name'] for i in tab.rec['indexes']}
        base, n = ix['name'], 2
        while ix['name'] in names:
            ix['name'], n = f'{base}_{n}', n + 1
        rec = {'id': tab.next_id('IX'), 'name': ix['name'], 'columns': ix['columns'], 'unique': ix['unique'], 'where': ix.get('where'),
               'serves': ix['serves'], 'status': ix['status']}
        for k in ('expressions', 'order', 'at', 'inline', 'standard_rule', 'why'):
            if k in ix:
                rec[k] = ix[k]
        tab.rec['indexes'].append(rec)
        have.add(definition)

    def derive_indexes(tab):
        name, have = tab.rec['name'], set()
        new_status = 'addition' if tab.rec['status'] == 'built' else 'proposed'
        built_rule = [r['id'] for r in rules if r['role'] == 'built_column']
        if tab.rec['status'] == 'built':
            b = inv.tables[name]
            for ix in lst(b.get('indexes')):
                cols, exprs, order, where = parse_index_def(ix['def'])
                extra = {'expressions': exprs} if exprs else {}
                if order:
                    extra['order'] = order
                add_index(tab, have, name=ix['name'], columns=cols, unique=bool(ix.get('unique')), where=where,
                          serves=serves_of(tab, 'w') or built_rule, status='built', at=ix.get('at'), _keep=True, **extra)
            for k in lst(b.get('constraints')):
                m = re.match(r'(?:constraint \w+ )?unique \(([^)]*)\)', norm(k.get('text', '')), re.I)
                if m:
                    cols = [c.strip() for c in m.group(1).split(',')]
                    add_index(tab, have, name=f"{name}_{'_'.join(cols)}_key", columns=cols, unique=True, where=None,
                              serves=serves_of(tab, 'w') or built_rule, status='built', at=inv.at(name, k.get('line')))
            for c in tab.cols.values():
                if c.get('unique') and c['status'] == 'built':
                    add_index(tab, have, name=f"{name}_{c['name']}_key", columns=[c['name']], unique=True, where=None,
                              serves=serves_of(tab, 'w') or built_rule, status='built', at=c.get('at'), inline=True)
        rows = by_table.get(name, [])
        for r in rules:
            ix = r.get('index')
            if ix and rows and ix['applies'] in APPLIES and applies({**ix, 'name': ''}, rows, tab.rec['primary_key']):
                missing = [c for c in ix['columns'] if c not in tab.cols]
                if missing:
                    raise BuildError('DS.R21', f"{r['id']} indexes {', '.join(missing)} on {name}, which {name} lacks")
                cols = list(ix['columns'])
                add_index(tab, have, name=f"{name}_{'_'.join(cols)}_key" if ix['unique'] else f"{name}_by_{'_'.join(cols)}", columns=cols,
                          unique=bool(ix['unique']), where=ix.get('where'), serves=r['requirements'] or [r['id']], status=new_status,
                          standard_rule=r['id'])
        for row in rows:
            for kind in ('unique', 'index'):
                for u in row.get(kind, []):
                    missing = [c for c in u['columns'] if c not in tab.cols]
                    if missing:
                        raise BuildError('DS.R21', f"the spec {kind} on {name} names {', '.join(missing)}, which {name} lacks")
                    add_index(tab, have, name=f"{name}_{'_'.join(u['columns'])}_key" if kind == 'unique' else f"{name}_by_{'_'.join(u['columns'])}",
                              columns=list(u['columns']), unique=kind == 'unique', where=u.get('where'), serves=[u['serves']],
                              status=new_status, why=u.get('why'), standard_rule=None)
        for fk in tab.rec['foreign_keys']:
            lead = fk['columns']
            covered = tab.rec['primary_key'][:len(lead)] == lead or any(i['columns'][:len(lead)] == lead for i in tab.rec['indexes'])
            if not covered:
                rule_id = role('fk_index', 'DS.R14', 'a foreign key index')
                add_index(tab, have, name=f'{name}_by_{lead[-1]}', columns=list(lead), unique=False, where=None,
                          serves=serves_of(tab, 'r') or serves_of(tab, 'w') or RID[rule_id]['requirements'] or [rule_id],
                          status=new_status, standard_rule=rule_id)

    for tab in tables:
        derive_indexes(tab)

    # Marks, enums and the records of the root lists.
    enums, seen_enums = [], set()
    for tab in tables:
        rec = tab.rec
        rec['columns'] = list(tab.cols.values())
        personal = [c['name'] for c in rec['columns'] if c.get('pii_class') in PERSONAL]
        if rec['retention']['rule'] is None and not rec['retention']['requirements'] and not rec['retention']['failure_modes']:
            rec['estimate'] = sorted(set(rec['estimate']) | {'retention'})
        if personal and rec['personal_data'] is None:
            rec['personal_data'] = {'handling': None, 'requirements': [], 'failure_modes': []}
            rec['estimate'] = sorted(set(rec['estimate']) | {'personal_data'})
        for c in rec['columns']:
            e = (c.get('check') or {}).get('enum')
            if e and e not in seen_enums:
                seen_enums.add(e)
                enum = up.enums['EN.' + e[3:]]
                enums.append({'id': e, 'enum_ref': enum['id'], 'values': list(enum.get('values') or []),
                              'standard_rule': role('enum_check', 'DS.R4', f'enum {e}')})
    key_aliases = []
    for k in spec.get('key_aliases', []):
        if (k['table'], k['role']) not in used['aliases']:
            raise BuildError('DS.B1', f"key alias {k['table']}.{k['role']} matches no association of the class model")
        key_aliases.append({'id': f'KA.{len(key_aliases) + 1:02d}', 'table': k['table'], 'role': k['role'], 'column': k['column'],
                            'association_ref': alias_of[(k['table'], k['role'])], 'reason': k['reason'], 'standard_rule': role('fk_alias', 'DS.R37', 'a key alias')})
    fk_alias = {}
    for k in key_aliases:
        fk_alias.setdefault(k['table'], {})[k['role']] = k['column']
    not_stored = []
    for x in spec.get('not_stored', []):
        if x['class'] not in up.classes:
            raise BuildError('DS.B1', f"not_stored names {x['class']}, which the class model lacks")
        not_stored.append({'id': f'NS.{len(not_stored) + 1:02d}', 'class_ref': x['class'], 'why': x['why']})

    unused = [f'optional_columns entry {k}' for k in optional_columns if k not in used['optional_columns']]
    unused += [f'optional_keys entry {k}' for k in optional_keys if k not in used['optional_keys']]
    unused += [f'column_names entry {(c, a)}' for c, m in column_names.items() for a in m if (c, a) not in used['names']]
    unused += [f'shared_columns entry {k}' for k in shared if k not in used['shared']]
    unused += [f'pii_by_domain_type entry {k}' for k in pii_by_type if k not in used['pii']]
    unused += [f'derived_links entry {k}' for k in derived_spec if k not in used['derived']]
    unused += [f'cross_store_links entry {k}: it is no link between two databases' for k in cross_spec if k not in used['cross']]
    unused += [f'key stem of {k}' for k in stems if k not in used['stems'] and k not in T]
    unused += [f'extra_columns entry {(c, x["name"])}' for c, xs in spec.get('extra_columns', {}).items() for x in xs if (c, x['name']) not in used['extra']]
    if unused:
        raise BuildError('DS.B1', 'a spec entry matches nothing: ' + '; '.join(unused[:5]))

    model = {'_schema': MODEL_SCHEMA, 'produced_by': 'skills/data-schema/scripts/data_schema.py build', 'produced_at': stamp,
             'requested_by': spec.get('requested_by'), 'spec_sha256': SC.sha256_canonical(spec),
             'upstream': {s: up.pin(s) for s in UPSTREAM},
             'built_inventory': {'sha256': SC.sha256_canonical(inv.doc), 'head': inv.head} if inv else None,
             'tooling': {'sha256': SC.sha256_canonical(tooling.doc)}, 'databases': databases, 'standard_rules': rules,
             'money_minor_suffix': suffix, 'fk_alias': fk_alias, 'key_aliases': key_aliases, 'enums': enums,
             'tables': [tab.rec for tab in tables], 'cross_store_links': links, 'derived_links': derived, 'not_stored': not_stored}
    errors = schema_errors(model)
    if errors:
        raise BuildError('DS.S1', f'{errors[0][0]}: {errors[0][1]}')
    return model


# The schema rule.

def load_schema():
    with open(SCHEMA) as f:
        return SC.zod_view(json.load(f))


def schema_errors(model):
    """[(JSON pointer, message)] of the data schema against the stage schema."""
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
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


# The check rules. Each reads the data schema, the upstream copies and the project inputs, never the spec.

def xid(x, *keys):
    for k in ('id',) + keys:
        if isinstance(x, dict) and x.get(k):
            return str(x[k])
    return '?'


class Ctx:
    def __init__(self, model, up, inv, tooling, dbml=None, markdown=None, drawing=None, copy_hash=None):
        self.m, self.up, self.inv, self.tooling = model, up, inv, tooling
        self.dbml, self.markdown, self.drawing, self.copy_hash = dbml, markdown, drawing, copy_hash
        self.by_name = {}
        for t in self.tables():
            self.by_name.setdefault(t.get('name'), t)

    def tables(self):
        return [t for t in lst(self.m.get('tables')) if isinstance(t, dict)]

    def cols(self, t):
        return [c for c in lst(t.get('columns')) if isinstance(c, dict)]

    def fks(self, t):
        return [f for f in lst(t.get('foreign_keys')) if isinstance(f, dict)]

    def idxs(self, t):
        return [i for i in lst(t.get('indexes')) if isinstance(i, dict)]

    def checks(self, t):
        return [k for k in lst(t.get('checks')) if isinstance(k, dict)]

    def dbs(self):
        return [d for d in lst(self.m.get('databases')) if isinstance(d, dict)]

    def db(self, name):
        return next((d for d in self.dbs() if d.get('name') == name), None)

    def rules(self):
        return [r for r in lst(self.m.get('standard_rules')) if isinstance(r, dict)]

    def rule_ids(self):
        return {str(r.get('id')) for r in self.rules() if r.get('id')}

    def links(self):
        return [x for x in lst(self.m.get('cross_store_links')) if isinstance(x, dict)]

    def aliases(self):
        return [k for k in lst(self.m.get('key_aliases')) if isinstance(k, dict)]

    def enums(self):
        return [e for e in lst(self.m.get('enums')) if isinstance(e, dict)]

    def cname(self, t, c):
        name = f"{t.get('name')}.{c.get('name')}"
        return f"{c['id']} {name}" if c.get('id') else name

    def fk_name(self, t, f):
        return str(f['id']) if f.get('id') else f"{t.get('name')} key ({', '.join(map(str, lst(f.get('columns'))))})"

    def key_label(self, t, f):
        return f"{t.get('name')} key {f['id']}" if f.get('id') else self.fk_name(t, f)

    def colnames(self, t):
        return {c.get('name') for c in self.cols(t)}

    def drawn_in_dbml(self, t):
        """True unless the table's database names an engine that DBML does not hold, such as a warehouse."""
        d = self.db(t.get('db'))
        return not (d and d.get('engine') and str(d['engine']).lower() not in SQL_ENGINES)


def record_cites_upstream(x):
    out = []
    for d in x.dbs():
        if not (d.get('tooling') or d.get('decisions') or d.get('forms')):
            out.append((xid(d), f'{xid(d)} cites nothing in a cite field'))
    for r in x.rules():
        cited = any(r.get(k) for k in ('requirements', 'decisions', 'forms', 'failure_modes', 'built'))
        marked = 'cite' in lst(r.get('estimate'))
        if not cited and not marked:
            out.append((xid(r), f'{xid(r)} cites nothing in a cite field and is not marked Estimate'))
        if cited and marked:
            out.append((xid(r), f'{xid(r)} is marked Estimate and holds a cite'))
    for rec, field in [(k, 'association_ref') for k in x.aliases()] + [(e, 'enum_ref') for e in x.enums()] + \
            [(k, 'association_ref') for k in x.links()] + [(k, 'association_ref') for k in lst(x.m.get('derived_links')) if isinstance(k, dict)] + \
            [(k, 'class_ref') for k in lst(x.m.get('not_stored')) if isinstance(k, dict)]:
        if not rec.get(field):
            out.append((xid(rec), f'{xid(rec)} cites nothing in a cite field'))
    for t in x.tables():
        tid = xid(t, 'name')
        if not (t.get('class_refs') or t.get('junction_of') or t.get('serves')):
            out.append((tid, f"{tid} {t.get('name')} cites nothing in a cite field"))
        for c in x.cols(t):
            if not (c.get('attribute_ref') or c.get('association_ref') or c.get('standard_rule')):
                out.append((tid, f'{x.cname(t, c)} cites nothing in a cite field'))
        for f in x.fks(t):
            if not f.get('association_ref'):
                out.append((tid, f"{x.fk_name(t, f)} of {t.get('name')} cites nothing in a cite field"))
        for i in x.idxs(t):
            if not i.get('serves'):
                out.append((tid, f"{xid(i, 'name')} of {t.get('name')} cites nothing in a cite field"))
        for k in x.checks(t):
            if not (k.get('standard_rule') or k.get('attribute_refs') or k.get('requirements') or (k.get('status') == 'built' and k.get('at'))):
                out.append((tid, f"{xid(k, 'expr')} of {t.get('name')} cites nothing in a cite field"))
    return out


def junction_ok(x, refs):
    assocs = [x.up.assocs.get(a) for a in refs]
    if len(refs) == 2:
        return True
    return len(refs) == 1 and assocs[0] is not None and assocs[0].get('from_mult') in MANY and assocs[0].get('to_mult') in MANY


def table_cites_class(x):
    out = []
    for t in x.tables():
        tid, name = xid(t, 'name'), t.get('name')
        if t.get('class_refs'):
            out += [(tid, f'{tid} {name} cites class {c}, which the class model lacks') for c in lst(t['class_refs']) if c not in x.up.classes]
        elif t.get('junction_of'):
            refs = [str(a) for a in lst(t['junction_of'])]
            missing = [a for a in refs if a not in x.up.assocs]
            if missing:
                out += [(tid, f'{tid} {name} cites association {a}, which the class model lacks') for a in missing]
            elif not junction_ok(x, refs):
                out.append((tid, f"{tid} {name} is a junction of {', '.join(refs)}, which is not two associations or one association "
                                 'with a many end on both sides'))
        elif t.get('serves'):
            out += [(tid, f'{tid} {name} serves class {c}, which the class model lacks') for c in lst(t['serves']) if c not in x.up.classes]
        else:
            out.append((tid, f'{tid} {name} cites no class and no association'))
    return out


def junction_has_two_keys(x):
    out = []
    for t in x.tables():
        if t.get('junction_of'):
            n = len(x.fks(t)) + sum(1 for k in x.links() if k.get('table') == t.get('name'))
            if n != 2:
                out.append((xid(t, 'name'), f"{xid(t, 'name')} {t.get('name')} is a junction with {n} keys"))
    return out


def column_cites_attribute(x):
    out, rules = [], x.rule_ids()
    for t in x.tables():
        tid = xid(t, 'name')
        for c in x.cols(t):
            a, s, k = c.get('attribute_ref'), c.get('standard_rule'), c.get('association_ref')
            if a and a not in x.up.attrs:
                out.append((tid, f'{x.cname(t, c)} cites attribute {a}, which the class model lacks'))
            if s and s not in rules:
                out.append((tid, f'{x.cname(t, c)} cites standard rule {s}, which the file lacks'))
            if k and k not in x.up.assocs:
                out.append((tid, f'{x.cname(t, c)} cites association {k}, which the class model lacks'))
            out += [(tid, f'{x.cname(t, c)} cites attribute {b}, which the class model lacks') for b in lst(c.get('also_attribute_refs'))
                    if b not in x.up.attrs]
            if not a and not s:
                out.append((tid, f'{x.cname(t, c)} cites no attribute and no standard rule'))
    return out


def attribute_has_column(x):
    held = {a for t in x.tables() for c in x.cols(t) for a in [c.get('attribute_ref')] + lst(c.get('also_attribute_refs')) if a}
    homes = collections.OrderedDict()
    for t in x.tables():
        for cid in lst(t.get('class_refs')):
            homes.setdefault(cid, xid(t, 'name'))
    out = []
    for cid, tid in homes.items():
        for a in lst(dct(x.up.classes.get(cid)).get('attributes')):
            if isinstance(a, dict) and a.get('id') and not a.get('derived') and a['id'] not in held:
                out.append((tid, f"{a['id']} {a.get('name')} of {cid} has no column that cites it"))
    return out


def foreign_key_has_on_delete(x):
    out, rules = [], x.rule_ids()
    for t in x.tables():
        for f in x.fks(t):
            if not f.get('on_delete'):
                out.append((xid(t, 'name'), f"{x.fk_name(t, f)} has no on_delete"))
            if f.get('on_delete_reason') not in rules:
                out.append((xid(t, 'name'), f"{x.fk_name(t, f)} on_delete reason {f.get('on_delete_reason')} is not a standard rule of the file"))
    return out


def association_has_link(x):
    done = {f.get('association_ref') for t in x.tables() for f in x.fks(t)} | {a for t in x.tables() for a in lst(t.get('junction_of'))}
    done |= {k.get('association_ref') for k in x.links()} | {k.get('association_ref') for k in lst(x.m.get('derived_links')) if isinstance(k, dict)}
    homes = {c for t in x.tables() for c in lst(t.get('class_refs'))}
    out = []
    for aid, a in x.up.assocs.items():
        if aid in done:
            continue
        gone = next((e for e in (a.get('from'), a.get('to')) if e not in homes), None)
        if gone:
            out.append((None, f"{aid} {a.get('from')} to {a.get('to')} yields no key: {gone} has no table"))
        else:
            out.append((None, f"{aid} {a.get('from')} to {a.get('to')} yields no key, junction, cross-store link or derived link"))
    return out


def index_serves_a_flow(x):
    known = x.up.flows | x.up.requirements | x.rule_ids()
    out = []
    for t in x.tables():
        for i in x.idxs(t):
            if not i.get('serves'):
                out.append((xid(t, 'name'), f"{xid(i, 'name')} {i.get('name')} serves nothing"))
            out += [(xid(t, 'name'), f"{xid(i, 'name')} {i.get('name')} serves {s}, which is no flow, requirement or standard rule")
                    for s in lst(i.get('serves')) if str(s) not in known]
    return out


def enums_hold_distinct_values(x):
    seen, out = {}, []
    for e in x.enums():
        key = tuple(sorted(str(v) for v in lst(e.get('values'))))
        if key in seen:
            out.append((None, f'{seen[key]} and {xid(e)} share one value list'))
        seen.setdefault(key, xid(e))
    return out


def json_column_names_value_object(x):
    out = []
    for t in x.tables():
        for c in x.cols(t):
            base = str(c.get('sql_type', '')).lower().removesuffix('[]')
            if base in ('json', 'jsonb'):
                v = c.get('value_object_ref')
                if not v:
                    out.append((xid(t, 'name'), f"{x.cname(t, c)} is {c.get('sql_type')} and names no value object"))
                elif str(v) not in x.up.value_objects:
                    out.append((xid(t, 'name'), f'{x.cname(t, c)} names value object {v}, which the class model lacks'))
    return out


def unique_on(x, t, cols):
    if any(i.get('unique') and lst(i.get('columns')) == cols and not i.get('where') for i in x.idxs(t)):
        return True
    return len(cols) == 1 and any(c.get('name') == cols[0] and c.get('unique') for c in x.cols(t))


def one_to_one_key_is_unique(x):
    out = []
    for t in x.tables():
        for f in x.fks(t):
            cols = lst(f.get('columns'))
            if cols and unique_on(x, t, cols) and not f.get('one_to_one'):
                out.append((xid(t, 'name'), f"{x.fk_name(t, f)} columns {', '.join(cols)} are unique, so {f.get('association_ref')} must be one to one"))
    return out


def sql_type_fits_engine(x):
    engines = {d.get('name'): str(d.get('engine') or '').lower() for d in x.dbs()}
    if not any(engines.values()):
        raise _NotRun('no database of the file names an engine: ' + (', '.join(f'{k} none' for k in engines) or 'the file lists no databases'))
    out = []
    for t in x.tables():
        engine = engines.get(t.get('db'))
        if engine and engine not in ENGINE_TYPES:
            out.append((xid(t, 'name'), f"{t.get('name')} is in database {t.get('db')}, whose engine {engine} has no type list to check against"))
        if engine not in ENGINE_TYPES:
            continue
        out += [(xid(t, 'name'), f"{x.cname(t, c)} type {c.get('sql_type')} is not a {engine} type")
                for c in x.cols(t) if not ENGINE_TYPES[engine].match(str(c.get('sql_type')))]
    return out


def personal_data_sits_in_personal_database(x):
    closed = {d.get('name') for d in x.dbs() if d.get('personal_data') is False}
    return [(xid(t, 'name'), f"{x.cname(t, c)} holds {c.get('pii_class')} personal data in database {t.get('db')}, which holds none")
            for t in x.tables() if t.get('db') in closed for c in x.cols(t) if c.get('pii_class') in ('direct', 'sensitive')]


def leads(x, t, cols):
    n = len(cols)
    return lst(t.get('primary_key'))[:n] == cols or any(lst(i.get('columns'))[:n] == cols for i in x.idxs(t))


def foreign_key_leads_an_index(x):
    return [(xid(t, 'name'), f"{x.fk_name(t, f)} columns {', '.join(lst(f.get('columns')))} lead no index")
            for t in x.tables() for f in x.fks(t) if lst(f.get('columns')) and not leads(x, t, lst(f.get('columns')))]


def dbml_model(x):
    """The parsed DBML, or a reason it is not there. Rules 15, 16 and 29 run only on a DBML that parses."""
    if x.dbml is None:
        raise _NotRun('check needs --dbml <the DBML built from this JSON>')
    if not x.dbml.get('ok'):
        raise _NotRun(x.dbml.get('reason') or 'the DBML does not parse, see DS.R18')
    tables, refs, groups_of, indexes, defaults = collections.OrderedDict(), [], {}, 0, 0
    for s in lst(dct(x.dbml.get('model')).get('schemas')):
        for t in lst(s.get('tables')):
            tables[t['name']] = [f['name'] for f in lst(t.get('fields'))]
            indexes += len(lst(t.get('indexes')))
            defaults += sum(1 for f in lst(t.get('fields')) if f.get('dbdefault'))
        for r in lst(s.get('refs')):
            ends = lst(r.get('endpoints'))
            many = next((e for e in ends if e.get('relation') == '*'), ends[0] if ends else {})
            one = next((e for e in ends if e is not many), {})
            refs.append((many.get('tableName'), tuple(many.get('fieldNames') or []), one.get('tableName'), tuple(one.get('fieldNames') or [])))
        for g in lst(s.get('tableGroups')):
            for m in lst(g.get('tables')):
                groups_of[m.get('tableName')] = g.get('name')
    return {'tables': tables, 'refs': refs, 'groups': groups_of, 'indexes': indexes, 'defaults': defaults}


def json_view(x):
    """What the DBML built from this JSON must hold."""
    tables = [t for t in x.tables() if x.drawn_in_dbml(t)]
    names = {t.get('name') for t in tables}
    refs = [(t.get('name'), tuple(lst(f.get('columns'))), dct(f.get('references')).get('table'), tuple(lst(dct(f.get('references')).get('columns'))))
            for t in tables for f in x.fks(t)
            if dct(f.get('references')).get('table') in names and dct(x.by_name.get(dct(f.get('references')).get('table'))).get('db') == t.get('db')]
    indexes = sum(sum(1 for i in x.idxs(t) if not i.get('inline')) + (1 if len(lst(t.get('primary_key'))) > 1 else 0) for t in tables)
    defaults = sum(1 for t in tables for c in x.cols(t) if c.get('default'))
    return {'tables': tables, 'refs': refs, 'indexes': indexes, 'defaults': defaults}


def dbml_holds_json_tables(x):
    d, j = dbml_model(x), json_view(x)
    want = [t.get('name') for t in j['tables']]
    out = [(None, f'table {n} is in the JSON and not in the DBML') for n in want if n not in d['tables']]
    return out + [(None, f'table {n} is in the DBML and not in the JSON') for n in d['tables'] if n not in want]


def table_sits_in_its_table_group(x):
    d, j = dbml_model(x), json_view(x)
    out = []
    for t in j['tables']:
        n = t.get('name')
        if n in d['tables'] and d['groups'].get(n) != t.get('db'):
            out.append((None, f"table {n} is in TableGroup {d['groups'].get(n) or 'none'} of the DBML and in database {t.get('db')} of the JSON"))
    return out


def check_list_equals_enum(x):
    out = []
    for t in x.tables():
        for c in x.cols(t):
            check = dct(c.get('check'))
            if c.get('status') != 'built' or not check.get('values') or not c.get('attribute_ref'):
                continue
            dt = str(x.up.attr(c['attribute_ref']).get('domain_type', ''))
            enum = x.up.enums.get(dt[5:]) if dt.startswith('Enum:') else None
            if enum is None:
                continue
            want, have = set(map(str, lst(enum.get('values')))), set(map(str, lst(check['values'])))
            if want != have:
                out.append((xid(t, 'name'), f"{x.cname(t, c)} built check {sorted(have)} differs from {enum['id']}: add {sorted(want - have)}, drop {sorted(have - want)}"))
    return out


def dbml_parses(x):
    if x.dbml is None:
        raise _NotRun('check needs --dbml <the DBML built from this JSON>')
    if x.dbml.get('ok'):
        return []
    if not x.dbml.get('loaded'):
        raise _NotRun(x.dbml.get('reason') or 'the DBML parser did not load')
    return [(None, f"line {e.get('line')}: {e.get('message')}") for e in lst(x.dbml.get('errors'))] or [(None, 'line ?: the parser refused the DBML')]


def added_column_has_default(x):
    return [(xid(t, 'name'), f"{x.cname(t, c)} is a not-null addition to built table {t.get('name')} with no default")
            for t in x.tables() if t.get('status') == 'built' for c in x.cols(t)
            if c.get('status') == 'addition' and c.get('nullable') is False and not c.get('default')]


def has_built(x):
    """True when the file marks a table built, or the class model names a built table of a class."""
    return any(t.get('status') == 'built' for t in x.tables()) or any(lst(c.get('built_tables')) for c in x.up.classes.values())


def built_constraints_are_kept(x):
    if x.inv is None:
        if has_built(x):
            raise _NotRun('check needs --built-inventory <the built code>, because the file or the class model marks tables built')
        return []
    out = []
    for name, b in x.inv.tables.items():
        t = x.by_name.get(name)
        if t is None:
            out.append((None, f'built table {name} is not in the design'))
            continue
        tid, cols = xid(t, 'name'), {c.get('name'): c for c in x.cols(t)}
        for bc in lst(b.get('columns')):
            rest, c = bc.get('rest') or '', cols.get(bc['name'])
            if c is None:
                out.append((tid, f"{name}.{bc['name']} is built and not in the design"))
                continue
            if re.search(r'\bnot null\b|\bprimary key\b', rest, re.I) and c.get('nullable') is not False:
                out.append((tid, f"{name}.{bc['name']} is not null in the built SQL and nullable in the design"))
            if inline_unique(rest) and not unique_on(x, t, [bc['name']]):
                out.append((tid, f"{name}.{bc['name']} is unique in the built SQL and not in the design"))
        for k in lst(b.get('constraints')):
            m = re.match(r'(?:constraint \w+ )?unique \(([^)]*)\)', norm(k.get('text', '')), re.I)
            if m and not unique_on(x, t, [s.strip() for s in m.group(1).split(',')]):
                out.append((tid, f'{name} unique ({m.group(1).strip()}) is in the built SQL and not in the design'))
        for ix in lst(b.get('indexes')):
            if ix.get('unique') and not any(i.get('name') == ix.get('name') and i.get('unique') for i in x.idxs(t)):
                out.append((tid, f"{name} unique index {ix.get('name')} is in the built SQL and not in the design"))
        pk = x.inv.primary_key(name)
        if pk and lst(t.get('primary_key')) != pk:
            out.append((tid, f"{name} primary key ({', '.join(pk)}) is built and the design holds ({', '.join(map(str, lst(t.get('primary_key'))))})"))
        kept = [norm(c.get('check_expr') or '') for c in x.cols(t)] + [norm(k.get('expr') or '') for k in x.checks(t)]
        for col, expr, _ in x.inv.checks(name):
            hit = in_list(expr)
            if hit and (dct(dct(cols.get(hit[0])).get('check')).get('values') or any(norm(expr) == k for k in kept)):
                continue
            if not hit and any(f' and {norm(expr)} and ' in f' and {k} and ' for k in kept if k):
                continue  # a column check may join several built checks with 'and', so match whole parts only
            out.append((tid, f'{name} check ({expr}) is in the built SQL and not in the design'))
        for kcols, target, _ in x.inv.foreign_keys(name):
            if not any(lst(f.get('columns')) == kcols and dct(f.get('references')).get('table') == target for f in x.fks(t)) and \
                    not any(k.get('table') == name and lst(k.get('columns')) == kcols for k in x.links()):
                out.append((tid, f"{name} key ({', '.join(kcols)}) to {target} is built and not in the design"))
    return out


def key_columns_exist(x):
    out = []
    for t in x.tables():
        name, tid, mine = t.get('name'), xid(t, 'name'), x.colnames(t)
        out += [(tid, f'{name} primary key names column {c}, which {name} does not have') for c in lst(t.get('primary_key')) if c not in mine]
        for f in x.fks(t):
            fid, ref = x.key_label(t, f), dct(f.get('references'))
            tgt, cols, rcols = ref.get('table'), lst(f.get('columns')), lst(ref.get('columns'))
            if not cols or not rcols:
                out.append((tid, f'{fid} to {tgt} has an empty column list'))
            elif len(cols) != len(rcols):
                out.append((tid, f'{fid} to {tgt} has {len(cols)} columns and {len(rcols)} target columns'))
            out += [(tid, f'{fid} to {tgt} names column {c}, which {name} does not have') for c in cols if c not in mine]
            if tgt not in x.by_name:
                out.append((tid, f'{fid} names table {tgt}, which the file does not have'))
            else:
                theirs = x.colnames(x.by_name[tgt])
                out += [(tid, f'{fid} to {tgt} names target column {c}, which {tgt} does not have') for c in rcols if c not in theirs]
        for i in x.idxs(t):
            iid, exprs = xid(i, 'name'), set(lst(i.get('expressions')))
            for c in lst(i.get('columns')):
                if c in exprs:
                    out += [(tid, f'{name} index {iid} expression ({c}) uses {w}, which {name} does not have') for w in expr_names(c) if w not in mine]
                elif c not in mine:
                    out.append((tid, f'{name} index {iid} names column {c}, which {name} does not have'))
            out += [(tid, f'{name} index {iid} orders column {c}, which it does not list') for c in dct(i.get('order')) if c not in lst(i.get('columns'))]
    return out


def key_rule_name(x, target, part):
    stems = {}
    for r in x.rules():
        if r.get('role') == 'key_column':
            stems = dct(r.get('stems'))
    if part != 'id':
        return part
    return f"{stems.get(target) or singular(str(target))}_id"


def key_column_follows_target_name(x):
    aliased = {(k.get('table'), k.get('column')) for k in x.aliases()}
    aliased |= {(t, c) for t, m in dct(x.m.get('fk_alias')).items() if not str(t).startswith('_') for c in dct(m).values()}
    out = []
    for t in x.tables():
        name = t.get('name')
        keys = [(f.get('association_ref'), dct(f.get('references')).get('table'), lst(f.get('columns')), lst(dct(f.get('references')).get('columns')))
                for f in x.fks(t)]
        keys += [(k.get('association_ref'), dct(k.get('references')).get('table'), lst(k.get('columns')), lst(dct(k.get('references')).get('columns')))
                 for k in x.links() if k.get('table') == name]
        per_target = collections.Counter(k[1] for k in keys)
        for aid, tgt, cols, rcols in keys:
            for col, part in zip(cols, rcols):
                want = key_rule_name(x, tgt, part)
                if col == want or (name, col) in aliased:
                    continue
                if part == 'id' and (per_target[tgt] > 1 or tgt == name) and str(col).endswith('_id'):
                    continue
                out.append((xid(t, 'name'), f'{name}.{col} is the key of {aid} to {tgt}, and the key column rule names it {want}'))
    return out


def no_two_tables_hold_mutual_keys(x):
    out, tables = [], x.tables()
    for n, a in enumerate(tables):
        for b in tables[n + 1:]:
            ab = [f for f in x.fks(a) if dct(f.get('references')).get('table') == b.get('name')]
            ba = [f for f in x.fks(b) if dct(f.get('references')).get('table') == a.get('name')]
            if ab and ba and a is not b:
                out.append((xid(a, 'name'), f"{a.get('name')} and {b.get('name')} hold keys to each other: {x.fk_name(a, ab[0])} and {x.fk_name(b, ba[0])}"))
    return out


def no_key_repeats_parent_key(x):
    key_rules = {str(r.get('id')) for r in x.rules() if r.get('role') in ('key_column', 'fk_alias')}
    out = []
    for t in x.tables():
        fks, cols = x.fks(t), {c.get('name'): c for c in x.cols(t)}
        for fx in fks:
            target = dct(fx.get('references')).get('table')
            if target == t.get('name'):
                continue  # a key to its own table is no copy
            rules = [dct(cols.get(c)).get('standard_rule') for c in lst(fx.get('columns'))]
            if rules and all(r and r not in key_rules for r in rules):
                continue  # a standard rule puts these columns on every table, as with a tenant key
            for fp in fks:
                parent = dct(fp.get('references')).get('table')
                if fp is fx or parent in (target, t.get('name')) or parent not in x.by_name:
                    continue
                if set(lst(fx.get('columns'))) <= set(lst(fp.get('columns'))):
                    continue
                if any(dct(f.get('references')).get('table') == target for f in x.fks(x.by_name[parent])):
                    out.append((xid(t, 'name'), f"{x.key_label(t, fx)} to {target} copies the key that its parent {parent} holds"))
                    break
    return out


def attribute_is_stored_once(x):
    where, tables = collections.defaultdict(list), collections.defaultdict(set)
    for t in x.tables():
        for c in x.cols(t):
            for a in [c.get('attribute_ref')] + lst(c.get('also_attribute_refs')):
                if a:
                    where[a].append(c['id'] if c.get('id') else f"{t.get('name')}.{c.get('name')}")
                    tables[a].add(t.get('name'))
    return [(None, f"{a} is stored in {len(ids)} columns: {', '.join(sorted(ids))}") for a, ids in where.items() if len(tables[a]) > 1]


def generated(c):
    d = str(c.get('default') or '').lower()
    return bool(c.get('identity')) or str(c.get('sql_type', '')).lower() in SERIAL or 'nextval(' in d or 'gen_random_uuid(' in d or 'uuid_generate' in d


def write_path_has_duplicate_guard(x):
    out = []
    for t in x.tables():
        writes = flow_sort(f for c in lst(t.get('class_refs')) for f in x.up.writes(c))
        if not writes:
            continue
        cols = {c.get('name'): c for c in x.cols(t)}
        if not any(generated(cols.get(k, {})) for k in lst(t.get('primary_key'))):
            continue
        if any(i.get('unique') for i in x.idxs(t)) or any(c.get('unique') for c in cols.values()):
            continue
        out.append((xid(t, 'name'), f"{t.get('name')} has the write path {', '.join(writes[:4])} and no duplicate guard: its primary key is made "
                                    'by the database and no unique index holds'))
    return out


def no_key_crosses_databases(x):
    out = []
    for t in x.tables():
        for f in x.fks(t):
            tgt = dct(f.get('references')).get('table')
            other = x.by_name.get(tgt)
            if other is not None and other.get('db') != t.get('db'):
                out.append((xid(t, 'name'), f"{x.fk_name(t, f)} of {t.get('name')} in {t.get('db')} references {tgt} in {other.get('db')}"))
    return out


def cross_store_link_is_complete(x):
    out = []
    for k in x.links():
        kid, ref = xid(k), dct(k.get('references'))
        a, b = x.by_name.get(k.get('table')), x.by_name.get(ref.get('table'))
        if a is None or b is None:
            out.append((kid, f"{kid} names table {k.get('table') if a is None else ref.get('table')}, which the file lacks"))
            continue
        if a.get('db') == b.get('db') or k.get('database') != a.get('db') or ref.get('database') != b.get('db'):
            out.append((kid, f'{kid} does not join two tables of two databases as it names them'))
        out += [(kid, f"{kid} names column {c}, which {a.get('name')} does not have") for c in lst(k.get('columns')) if c not in x.colnames(a)]
        out += [(kid, f"{kid} names target column {c}, which {b.get('name')} does not have") for c in lst(ref.get('columns')) if c not in x.colnames(b)]
        marked = 'replaced_by' in lst(k.get('estimate'))
        if not k.get('replaced_by') and not marked:
            out.append((kid, f'{kid} names no check that replaces the key and is not marked Estimate'))
        if k.get('replaced_by') and marked:
            out.append((kid, f'{kid} is marked Estimate and names a check'))
    return out


def dbml_counts_match_json(x):
    d, j = dbml_model(x), json_view(x)
    pairs = (('table', len(d['tables']), len(j['tables'])),
             ('column', sum(len(v) for v in d['tables'].values()), sum(len(x.cols(t)) for t in j['tables'])),
             ('Ref', len(d['refs']), len(j['refs'])), ('index', d['indexes'], j['indexes']), ('default', d['defaults'], j['defaults']))
    out = [(None, f'DBML {label} count {a} differs from JSON {b}') for label, a, b in pairs if a != b]
    have, want = collections.Counter(d['refs']), collections.Counter(j['refs'])
    show = lambda r: f'{r[0]} ({", ".join(r[1])}) > {r[2]} ({", ".join(r[3])})'  # noqa: E731
    out += [(None, f'Ref {show(r)} is in the JSON and not in the DBML') for r in want if have[r] < want[r]]
    return out + [(None, f'Ref {show(r)} is in the DBML and not in the JSON') for r in have if want[r] < have[r]]


ID = re.compile(r'(TB|CO|FK|IX|CK|XL)\.[0-9.]*[0-9]')


def model_ids(model):
    """Table, column, key, index, check and link IDs of the JSON, in order, with repeats."""
    ids = []
    for t in lst(model.get('tables')):
        ids.append(t.get('id'))
        for key in ('columns', 'foreign_keys', 'indexes', 'checks'):
            ids += [r.get('id') for r in lst(t.get(key)) if isinstance(r, dict)]
    ids += [k.get('id') for k in lst(model.get('cross_store_links')) if isinstance(k, dict)]
    return [str(i) for i in ids if i]


def compare_ids(want_ids, found, where):
    want, have = collections.Counter(want_ids), collections.Counter(found)
    order = list(dict.fromkeys(list(want_ids) + list(found)))
    return [f'{i} is in the JSON {want[i]} times and in the {where} {have[i]} times' for i in order if want[i] != have[i]]


def md_rows(text):
    for line in text.splitlines():
        if line.startswith('|'):
            cells = [c.strip() for c in re.split(r'(?<!\\)\|', line)[1:-1]]
            if cells and ID.fullmatch(cells[0]):
                yield cells


def markdown_ids(text):
    return [cells[0] for cells in md_rows(text)]


def markdown_matches_json(x):
    if x.markdown is None:
        raise _NotRun('check needs --markdown <the markdown built from this JSON>')
    out = [(None, p) for p in compare_ids(model_ids(x.m), markdown_ids(x.markdown), 'markdown')]
    shown = sum(1 for cells in md_rows(x.markdown) if cells[0].startswith('CO.') and len(cells) > 4 and cells[4])
    held = sum(1 for t in x.tables() for c in x.cols(t) if c.get('default'))
    return out + ([(None, f'the markdown shows {shown} defaults and the JSON holds {held}')] if shown != held else [])


def drawn_ids(model):
    """Table, column, key and link IDs that the drawing must hold."""
    ids = []
    for t in lst(model.get('tables')):
        ids += [t.get('id')] + [c.get('id') for c in lst(t.get('columns'))] + [f.get('id') for f in lst(t.get('foreign_keys'))]
    return [str(i) for i in ids + [k.get('id') for k in lst(model.get('cross_store_links'))] if i]


def scene_ids(scene):
    ids = []
    for page in lst(dct(scene).get('pages')):
        for n in lst(page.get('nodes')):
            if n.get('kind') != 'er_entity':
                continue
            content = dct(n.get('content'))
            ids.append(str(content.get('label', '')).split(' ')[0])
            ids += [str(dct(f).get('name', '')).split(' ')[0] for f in lst(content.get('erFields'))]
        for e in lst(page.get('connectors')):
            labels = lst(e.get('labels'))
            if labels:
                ids.append(str(dct(labels[0]).get('text', '')).split(' ')[0])
    return [i for i in ids if ID.fullmatch(i)]


def drawing_matches_json(x):
    if x.drawing is None:
        raise _NotRun('check needs --drawing <the drawing of this JSON>')
    out = []
    if x.copy_hash is not None and x.drawing.get('source_sha256') != x.copy_hash:
        out.append((None, f"the drawing source_sha256 {x.drawing.get('source_sha256')} is not the copy hash {x.copy_hash}"))
    return out + [(None, p) for p in compare_ids(drawn_ids(x.m), scene_ids(x.drawing), 'drawing')]


def marks_cite_requirement_or_failure_mode(x):
    out = []
    for t in x.tables():
        tid, name, est = xid(t, 'name'), t.get('name'), lst(t.get('estimate'))
        for mark, text_key in (('retention', 'rule'), ('personal_data', 'handling')):
            m = t.get(mark)
            if mark == 'personal_data' and m is None:
                continue
            m = dct(m)
            reqs, fms = lst(m.get('requirements')), lst(m.get('failure_modes'))
            cited, value, marked = bool(reqs or fms), bool(m.get(text_key) or reqs or fms), mark in est
            if value and not cited:
                out.append((tid, f'{tid} {name} {mark} cites no requirement or failure mode'))
            if value and marked:
                out.append((tid, f'{tid} {name} {mark} is marked Estimate and holds a value'))
            if not value and not marked:
                out.append((tid, f'{tid} {name} {mark} is empty and not marked Estimate'))
            if x.up is not None:
                out += [(tid, f'{tid} {name} {mark} cites requirement {r}, which the requirements lack') for r in reqs if r not in x.up.requirements]
                out += [(tid, f'{tid} {name} {mark} cites failure mode {f}, which the FMEA lacks') for f in fms if f not in x.up.failure_modes]
    return out


def personal_data_table_has_mark(x):
    out = []
    for t in x.tables():
        personal = [c.get('name') for c in x.cols(t) if c.get('pii_class') in PERSONAL]
        if personal and not isinstance(t.get('personal_data'), dict) and 'personal_data' not in lst(t.get('estimate')):
            out.append((xid(t, 'name'), f"{xid(t, 'name')} {t.get('name')} holds personal data in {', '.join(personal)} and has no personal-data mark"))
    return out


def column_personal_class_matches_attribute(x):
    out = []
    for t in x.tables():
        for c in x.cols(t):
            a = c.get('attribute_ref')
            if a in x.up.attrs and c.get('pii_class') != x.up.attr(a).get('pii_class') and not c.get('pii_reason'):
                out.append((xid(t, 'name'), f"{x.cname(t, c)} pii {c.get('pii_class')} differs from {a} pii {x.up.attr(a).get('pii_class')} and gives no reason"))
    return out


def ids_are_unique(x):
    ids = [xid(r) for key in ('databases', 'standard_rules', 'key_aliases', 'enums', 'cross_store_links', 'derived_links', 'not_stored')
           for r in lst(x.m.get(key)) if isinstance(r, dict) and r.get('id')]
    for t in x.tables():
        ids += [xid(t)] + [xid(r) for key in ('columns', 'foreign_keys', 'indexes', 'checks') for r in lst(t.get(key)) if isinstance(r, dict) and r.get('id')]
    out = [(None, f'{i} is used {k} times') for i, k in collections.Counter(i for i in ids if i != '?').items() if k > 1]
    for t in x.tables():
        out += [(None, f"table {t.get('name')} declares column {n} {k} times") for n, k in collections.Counter(c.get('name') for c in x.cols(t)).items() if k > 1]
    return out + [(None, f'table name {n} is used {k} times') for n, k in collections.Counter(t.get('name') for t in x.tables()).items() if k > 1]


def other_cites_resolve(x):
    out, rules, attrs = [], x.rule_ids(), x.up.attrs
    for d in x.dbs():
        did = xid(d)
        if x.tooling is not None:
            out += [(did, f'{did} cites tooling row {r}, which the tooling input lacks') for r in lst(d.get('tooling')) if r not in x.tooling.rows]
        out += [(did, f'{did} cites decision {r}, which the decision network lacks') for r in lst(d.get('decisions')) if r not in x.up.decisions]
        out += [(did, f'{did} cites form {r}, which the form-function stage lacks') for r in lst(d.get('forms')) if r not in x.up.forms]
    for r in x.rules():
        rid = xid(r)
        out += [(rid, f'{rid} cites requirement {v}, which the requirements lack') for v in lst(r.get('requirements')) if v not in x.up.requirements]
        out += [(rid, f'{rid} cites decision {v}, which the decision network lacks') for v in lst(r.get('decisions')) if v not in x.up.decisions]
        out += [(rid, f'{rid} cites form {v}, which the form-function stage lacks') for v in lst(r.get('forms')) if v not in x.up.forms]
        out += [(rid, f'{rid} cites failure mode {v}, which the FMEA lacks') for v in lst(r.get('failure_modes')) if v not in x.up.failure_modes]
        if x.inv is not None:
            out += [(rid, f'{rid} cites built code {v}, which the built inventory lacks') for v in lst(r.get('built')) if not x.inv.has(v)]
    for k in x.aliases():
        kid = xid(k)
        if k.get('association_ref') not in x.up.assocs:
            out.append((kid, f"{kid} cites association {k.get('association_ref')}, which the class model lacks"))
        if k.get('standard_rule') not in rules:
            out.append((kid, f"{kid} cites standard rule {k.get('standard_rule')}, which the file lacks"))
    for e in x.enums():
        if e.get('enum_ref') not in x.up.enums:
            out.append((xid(e), f"{xid(e)} cites enum {e.get('enum_ref')}, which the class model lacks"))
        if e.get('standard_rule') not in rules:
            out.append((xid(e), f"{xid(e)} cites standard rule {e.get('standard_rule')}, which the file lacks"))
    names = {d.get('name') for d in x.dbs()}
    for t in x.tables():
        tid = xid(t, 'name')
        if t.get('db') not in names:
            out.append((tid, f"{tid} {t.get('name')} names database {t.get('db')}, which the file lacks"))
        for k in x.checks(t):
            if k.get('standard_rule') and k['standard_rule'] not in rules:
                out.append((tid, f"{xid(k)} cites standard rule {k['standard_rule']}, which the file lacks"))
            out += [(tid, f'{xid(k)} cites attribute {a}, which the class model lacks') for a in lst(k.get('attribute_refs')) if a not in attrs]
            out += [(tid, f'{xid(k)} cites requirement {r}, which the requirements lack') for r in lst(k.get('requirements')) if r not in x.up.requirements]
        for i in x.idxs(t):
            if i.get('standard_rule') and i['standard_rule'] not in rules:
                out.append((tid, f"{xid(i, 'name')} cites standard rule {i['standard_rule']}, which the file lacks"))
        for f in x.fks(t):
            if f.get('association_ref') and f['association_ref'] not in x.up.assocs:
                out.append((tid, f"{x.fk_name(t, f)} cites association {f['association_ref']}, which the class model lacks"))
    for k in x.links() + [d for d in lst(x.m.get('derived_links')) if isinstance(d, dict)]:
        if k.get('association_ref') not in x.up.assocs:
            out.append((xid(k), f"{xid(k)} cites association {k.get('association_ref')}, which the class model lacks"))
    for k in [d for d in lst(x.m.get('not_stored')) if isinstance(d, dict)]:
        if k.get('class_ref') not in x.up.classes:
            out.append((xid(k), f"{xid(k)} cites class {k.get('class_ref')}, which the class model lacks"))
    return out


def fk_alias_matches_key_aliases(x):
    named = {(t, r): c for t, m in dct(x.m.get('fk_alias')).items() if not str(t).startswith('_') for r, c in dct(m).items()}
    held = {(k.get('table'), k.get('role')): k.get('column') for k in x.aliases()}
    out = []
    for key in list(dict.fromkeys(list(named) + list(held))):
        a, b = named.get(key), held.get(key)
        if a == b:
            continue
        if a and b:
            out.append((None, f'fk_alias names {key[0]}.{key[1]} as {a}, and the key aliases name {b}'))
        elif a:
            out.append((None, f'fk_alias names {key[0]}.{key[1]} as {a}, and no key alias names it'))
        else:
            out.append((None, f'the key aliases name {key[0]}.{key[1]} as {b}, and fk_alias lacks it'))
    for k in x.aliases():
        t = x.by_name.get(k.get('table'))
        keys = (x.fks(t) if t else []) + [l for l in x.links() if l.get('table') == k.get('table')]
        if not any(f.get('association_ref') == k.get('association_ref') and k.get('column') in lst(f.get('columns')) for f in keys):
            out.append((xid(k), f"{xid(k)} column {k.get('column')} is not the key of {k.get('association_ref')} on {k.get('table')}"))
    return out


def built_tables_match_inventory(x):
    if x.inv is None:
        if has_built(x):
            raise _NotRun('check needs --built-inventory <the built code>, because the file or the class model marks tables built')
        return []
    out = []
    for t in x.tables():
        tid, name = xid(t, 'name'), t.get('name')
        if t.get('status') == 'built' and name not in x.inv.tables:
            out.append((tid, f'{tid} {name} is marked built, and the built inventory lacks it'))
            continue
        if t.get('status') != 'built' and name in x.inv.tables:
            out.append((tid, f'{tid} {name} is {t.get("status")}, and the built inventory holds it'))
        out += [(tid, f'{x.cname(t, c)} is marked built, and the built inventory lacks it') for c in x.cols(t)
                if c.get('status') == 'built' and not x.inv.has(f"{name}.{c.get('name')}")]
    for cid, c in x.up.classes.items():
        homes = [t.get('name') for t in x.tables() if cid in lst(t.get('class_refs')) or cid in lst(t.get('serves'))]
        for b in lst(c.get('built_tables')):
            if homes and b not in homes:
                owner = next((xid(t, 'name') for t in x.tables() if cid in lst(t.get('class_refs'))), None)
                out.append((owner, f"{cid} has built table {b}, and the design puts it in {', '.join(homes)}"))
    return out


def money_column_has_suffix(x):
    money = [(t, c) for t in x.tables() for c in x.cols(t)
             if c.get('attribute_ref') and x.up.attr(c['attribute_ref']).get('domain_type') == 'Money']
    suffix = x.m.get('money_minor_suffix')
    if money and not suffix:
        return [(None, f'the file sets no money_minor_suffix, and {len(money)} columns hold money')]
    return [(xid(t, 'name'), f"{x.cname(t, c)} holds money attribute {c['attribute_ref']} and does not end in {suffix}")
            for t, c in money if not str(c.get('name')).endswith(suffix)]


CHECKS = {
    'DS.R1': record_cites_upstream,
    'DS.R2': table_cites_class,
    'DS.R3': junction_has_two_keys,
    'DS.R4': column_cites_attribute,
    'DS.R5': attribute_has_column,
    'DS.R6': foreign_key_has_on_delete,
    'DS.R7': association_has_link,
    'DS.R8': index_serves_a_flow,
    'DS.R9': enums_hold_distinct_values,
    'DS.R10': json_column_names_value_object,
    'DS.R11': one_to_one_key_is_unique,
    'DS.R12': sql_type_fits_engine,
    'DS.R13': personal_data_sits_in_personal_database,
    'DS.R14': foreign_key_leads_an_index,
    'DS.R15': dbml_holds_json_tables,
    'DS.R16': table_sits_in_its_table_group,
    'DS.R17': check_list_equals_enum,
    'DS.R18': dbml_parses,
    'DS.R19': added_column_has_default,
    'DS.R20': built_constraints_are_kept,
    'DS.R21': key_columns_exist,
    'DS.R22': key_column_follows_target_name,
    'DS.R23': no_two_tables_hold_mutual_keys,
    'DS.R24': no_key_repeats_parent_key,
    'DS.R25': attribute_is_stored_once,
    'DS.R26': write_path_has_duplicate_guard,
    'DS.R27': no_key_crosses_databases,
    'DS.R28': cross_store_link_is_complete,
    'DS.R29': dbml_counts_match_json,
    'DS.R30': markdown_matches_json,
    'DS.R31': drawing_matches_json,
    'DS.R32': marks_cite_requirement_or_failure_mode,
    'DS.R33': personal_data_table_has_mark,
    'DS.R34': column_personal_class_matches_attribute,
    'DS.R35': ids_are_unique,
    'DS.R36': other_cites_resolve,
    'DS.R37': fk_alias_matches_key_aliases,
    'DS.R38': built_tables_match_inventory,
    'DS.R39': money_column_has_suffix,
}


def evaluate(model, up, inv, tooling, dbml=None, markdown=None, drawing=None, copy_hash=None, rules=None):
    """{rule ID: [(owner record ID or None, evidence text)] or NotRun}. A rule that raises on bad data fails itself."""
    x, out = Ctx(model, up, inv, tooling, dbml, markdown, drawing, copy_hash), collections.OrderedDict()
    for rid in rules or RULES:
        try:
            out[rid] = [(None if o is None else str(o), t) for o, t in CHECKS[rid](x)]
        except _NotRun as e:
            out[rid] = NotRun(str(e))
        except Exception as e:  # noqa: BLE001 - a rule that cannot read the file fails, it is never skipped.
            out[rid] = [(None, f'the rule could not read the file: {type(e).__name__}: {e}')]
    return out


# The DBML parser. A real parser, run through npx. When it cannot run, the rules that need it do not run.

def parse_dbml(text, timeout=300):
    """{'ok': True, 'model': ...}, {'ok': False, 'loaded': True, 'errors': [...]}, or {'ok': False, 'loaded': False, 'reason': ...}."""
    npx = shutil.which('npx')
    if not npx:
        return {'ok': False, 'loaded': False, 'reason': 'npx is not installed, so the DBML parser cannot run'}
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'schema.dbml')
        with open(src, 'w') as f:
            f.write(text)
        command = 'node ' + shlex.quote(str(PARSER)) + ' ' + shlex.quote(src)
        try:
            r = subprocess.run([npx, '-y', '-p', DBML_PACKAGE, '-c', command], capture_output=True, text=True, timeout=timeout, cwd=tmp)
        except (OSError, subprocess.TimeoutExpired) as e:
            return {'ok': False, 'loaded': False, 'reason': f'the DBML parser did not run: {e}'}
    line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith('{')), None)
    try:
        doc = json.loads(line) if line else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        return {'ok': False, 'loaded': False, 'reason': f'the DBML parser {DBML_PACKAGE} gave no result: ' + (r.stderr.strip()[-300:] or 'no output')}
    if doc.get('loaded') is False:
        doc['reason'] = f'the DBML parser {DBML_PACKAGE} did not load'
    return doc


# Exports: the markdown, the DBML and the drawing, all from the JSON.

def cell(value):
    if value is None or value == '':
        return ''
    if isinstance(value, list):
        value = ', '.join(str(v) for v in value)
    return str(value).replace('|', '\\|').replace('\n', ' ')


def table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    return out + ['| ' + ' | '.join(cell(c) for c in r) + ' |' for r in rows]


def column_cites(c):
    return c.get('attribute_ref') or c.get('association_ref') or c.get('standard_rule') or ''


def render_markdown(m):
    tables = m['tables']
    L = ['# Data schema', '', f"Built by `data_schema.py build` at {m['produced_at']} from this JSON. "
         f"Requested by: {m.get('requested_by') or 'not stated'}.", '',
         'SQL comes from the JSON, never from the DBML. A value with no source is empty and shows Estimate.', '', '## Counts', '']
    L += table(['Item', 'Count'], [['tables', len(tables)], ['columns', sum(len(t['columns']) for t in tables)],
                                   ['foreign keys', sum(len(t['foreign_keys']) for t in tables)],
                                   ['indexes', sum(len(t['indexes']) for t in tables)], ['table checks', sum(len(t['checks']) for t in tables)],
                                   ['cross-store links', len(m['cross_store_links'])], ['enums', len(m['enums'])],
                                   ['defaults', sum(1 for t in tables for c in t['columns'] if c.get('default'))]])
    L += ['', '## Inputs', '']
    L += table(['Stage', 'Copy sha256'], [[s, f'`{h}`'] for s, h in m['upstream'].items()])
    inv = m.get('built_inventory')
    L += ['', f"Built inventory: {'`' + inv['sha256'] + '`' if inv else 'none given, so no table is marked built'}. "
          f"Tooling: `{m['tooling']['sha256']}`.", '', '## Databases', '']
    L += table(['Database', 'Engine', 'Personal data', 'Note', 'Cites'],
               [[d['id'], d['engine'] or 'Estimate', 'yes' if d['personal_data'] else 'no', d.get('note') or '',
                 d['tooling'] + d['decisions'] + d['forms']] for d in m['databases']])
    L += ['', '## Standard rules', '', f"Money columns end in `{m.get('money_minor_suffix') or 'no suffix set'}`.", '']
    L += table(['Rule', 'Name', 'Role', 'Text', 'Cites'],
               [[r['id'], r['name'], r.get('role') or '', r['rule'],
                 r['requirements'] + r['decisions'] + r['forms'] + r['failure_modes'] + r['built'] or 'Estimate'] for r in m['standard_rules']])
    L += ['', '## Tables', '']
    L += table(['ID', 'Table', 'Database', 'Status', 'Cites', 'Primary key', 'Columns', 'Additions', 'Keys out'],
               [[t['id'], t['name'], t['db'], t['status'], t['class_refs'] or t['junction_of'] or t['serves'], t['primary_key'],
                 len(t['columns']), sum(1 for c in t['columns'] if c['status'] == 'addition'), len(t['foreign_keys'])] for t in tables])
    L += ['', '## Each table', '']
    for t in tables:
        ret, pd = t['retention'], t.get('personal_data')
        L += [f"### {t['id']} {t['name']}", '',
              f"- Database {t['db']}, status {t['status']}" + (f", built at `{t['at']}`" if t.get('at') else '') +
              (', write once' if t.get('write_once') else '') + (f", kind column `{t['discriminator']}`" if t.get('discriminator') else '') + '.',
              f"- Retention: {ret.get('rule') or 'Estimate'}" + (f" Cites {cell(ret['requirements'] + ret['failure_modes'])}." if ret['requirements'] + ret['failure_modes'] else ''),
              f"- Personal data: {'none' if pd is None else (pd.get('handling') or 'Estimate')}" +
              (f" Cites {cell(pd['requirements'] + pd['failure_modes'])}." if pd and pd['requirements'] + pd['failure_modes'] else ''), '']
        L += table(['ID', 'Column', 'Type', 'Null', 'Default', 'Cites', 'Check or value object', 'PII', 'Status'],
                   [[c['id'], c['name'], c['sql_type'], 'yes' if c['nullable'] else 'no', c.get('default') or '', column_cites(c),
                     '; '.join(v for v in [('unique' if c.get('unique') else ''),
                                           ('in (' + ', '.join(c['check']['values']) + ')') if c.get('check') else '',
                                           ('check ' + c['check_expr']) if c.get('check_expr') else '', c.get('value_object_ref') or ''] if v),
                     c.get('pii_class') or 'Estimate', c['status'] + (' backfill' if c.get('backfill') else '')] for c in t['columns']])
        if t['checks']:
            L += ['']
            L += table(['ID', 'Table check', 'Status', 'Cites'],
                       [[k['id'], k['expr'], k['status'], k.get('at') or k.get('standard_rule') or k['attribute_refs'] + k['requirements']]
                        for k in t['checks']])
        if t['foreign_keys']:
            L += ['']
            L += table(['ID', 'Key', 'References', 'On delete', 'Association', 'Status'],
                       [[f['id'], f['columns'], f"{f['references']['table']} ({', '.join(f['references']['columns'])})",
                         f"{f['on_delete']}, {f['on_delete_reason']}", f['association_ref'], f['status']] for f in t['foreign_keys']])
        if t['indexes']:
            L += ['']
            L += table(['ID', 'Index', 'Columns', 'Unique', 'Where', 'Serves', 'Status'],
                       [[i['id'], i['name'], i['columns'], 'yes' if i['unique'] else 'no', i.get('where') or '', i['serves'], i['status']]
                        for i in t['indexes']])
        L.append('')
    L += ['## Links between two databases', '', 'No database can hold a key across two databases. Each link is a checked ID.', '']
    L += table(['ID', 'Table', 'Columns', 'Points at', 'Association', 'Replaced by'],
               [[k['id'], f"{k['table']} ({k['database']})", k['columns'],
                 f"{k['references']['table']} ({k['references']['database']}): {', '.join(k['references']['columns'])}", k['association_ref'],
                 k.get('replaced_by') or 'Estimate'] for k in m['cross_store_links']])
    L += ['', '## Key aliases', '']
    L += table(['Alias', 'Table', 'Role', 'Column', 'Association', 'Reason'],
               [[k['id'], k['table'], k['role'], k['column'], k['association_ref'], k['reason']] for k in m['key_aliases']])
    L += ['', '## Enums', '']
    L += table(['Enum', 'Class model enum', 'Values', 'Rule'], [[e['id'], e['enum_ref'], e['values'], e['standard_rule']] for e in m['enums']])
    L += ['', '## Associations with no column', '']
    L += table(['Link', 'Association', 'Table', 'Why'], [[d['id'], d['association_ref'], d.get('table') or '', d['why']] for d in m['derived_links']])
    L += ['', '## Classes with no table', '']
    L += table(['Record', 'Class', 'Why'], [[n['id'], n['class_ref'], n['why']] for n in m['not_stored']])
    return '\n'.join(L) + '\n'


def q(s):
    return str(s).replace('\\', '\\\\').replace("'", "\\'")


def qi(s):
    return '"' + str(s) + '"'


def render_dbml(m):
    x = Ctx(m, None, None, None)
    drawn = [t for t in x.tables() if x.drawn_in_dbml(t)]
    D = ['// Data schema. Built by data_schema.py from the data schema JSON. Never edited by hand.',
         '// SQL comes from the JSON, never from this file. A partial index and a check constraint are notes here.',
         '// A link between two databases is not a Ref. Each one is listed below the TableGroups and in cross_store_links.', '']
    for t in drawn:
        D.append(f"Table {qi(t['name'])} {{")
        for c in t['columns']:
            opts = []
            if c['name'] in t['primary_key'] and len(t['primary_key']) == 1:
                opts.append('pk')
            if c.get('identity'):
                opts.append('increment')
            if c.get('unique'):
                opts.append('unique')
            if not c['nullable']:
                opts.append('not null')
            if c.get('default'):
                opts.append(f"default: `{c['default']}`")
            note = [c['id']]
            if c.get('check'):
                note.append('in (' + ', '.join(c['check']['values']) + ')')
            if c.get('check_expr'):
                note.append('check ' + c['check_expr'])
            if c.get('value_object_ref'):
                note.append(f"value object {c['value_object_ref']}")
            if c.get('pii_class') in PERSONAL:
                note.append(f"pii {c['pii_class']}")
            note.append(c['status'] + (', nullable until the rows are backfilled' if c.get('backfill') else ''))
            opts.append(f"note: '{q('; '.join(note))}'")
            D.append(f"  {qi(c['name'])} {qi(c['sql_type'])} [{', '.join(opts)}]")
        entries = []
        if len(t['primary_key']) > 1:
            entries.append(f"    ({', '.join(qi(c) for c in t['primary_key'])}) [pk]")
        for i in t['indexes']:
            if i.get('inline'):
                continue
            items = [f'`{c}`' if c in i.get('expressions', []) else qi(c) for c in i['columns']]
            opts = (['unique'] if i['unique'] else []) + [f"name: '{q(i['name'])}'"]
            note = ([f"where {i['where']}"] if i.get('where') else []) + [f'{c} descending' for c, o in i.get('order', {}).items() if o == 'desc']
            if note:
                opts.append(f"note: '{q('; '.join(note))}'")
            entries.append(f"    {items[0] if len(items) == 1 else '(' + ', '.join(items) + ')'} [{', '.join(opts)}]")
        if entries:
            D += ['  indexes {'] + entries + ['  }']
        note = f"{t['id']}. {t['db']} database, {t['status']}."
        if t['checks']:
            note += ' Checks: ' + '; '.join(f"{k['id']} {k['expr']}" for k in t['checks']) + '.'
        D += [f"  Note: '{q(note)}'", '}', '']
    by_db = collections.OrderedDict()
    for t in drawn:
        by_db.setdefault(t['db'], []).append(t['name'])
    notes = {d['name']: d.get('note') or '' for d in m['databases']}
    for db, names in by_db.items():
        D.append(f"TableGroup {qi(db)} [note: '{q(notes.get(db, ''))}'] {{")
        D += [f'  {qi(n)}' for n in names] + ['}', '']
    D += [f"// Cross-store link {k['id']}: {k['table']} ({', '.join(k['columns'])}) to {k['references']['table']} "
          f"({', '.join(k['references']['columns'])}), {k['database']} to {k['references']['database']}" for k in m['cross_store_links']]
    D.append('')
    names = {t['name']: t['db'] for t in drawn}

    def side(tn, cols):
        return f'{qi(tn)}.{qi(cols[0])}' if len(cols) == 1 else f"{qi(tn)}.({', '.join(qi(c) for c in cols)})"
    for t in drawn:
        for f in t['foreign_keys']:
            ref = f['references']
            if names.get(ref['table']) != t['db'] or not f['columns'] or not ref['columns']:
                continue
            D.append(f"Ref: {side(t['name'], f['columns'])} > {side(ref['table'], ref['columns'])} [delete: {f['on_delete']}]")
    return '\n'.join(D) + '\n'


def label(text):
    return re.sub(r'\s+', ' ', str(text)).replace('"', "'").replace('{', '(').replace('}', ')').strip()


def node(tid):
    return re.sub(r'[^0-9a-z]+', '_', str(tid).lower()).strip('_')


def er_dsl(m):
    """OpenFlow ER family DSL: one entity per table inside one group per database, one edge per key and per link."""
    L = ['%% ofk 1', 'erd', 'title: Data schema']
    by_db = collections.OrderedDict()
    for t in m['tables']:
        by_db.setdefault(t['db'], []).append(t)
    for db, tables in by_db.items():
        L.append(f'group "{label("DB." + db)}" {{')
        for t in tables:
            keyed = {c for f in t['foreign_keys'] for c in f['columns']} | {c for k in m['cross_store_links'] if k['table'] == t['name'] for c in k['columns']}
            L.append(f"{node(t['id'])} = \"{label(t['id'] + ' ' + t['name'])}\" {{")
            for c in t['columns']:
                flags = (['pk'] if c['name'] in t['primary_key'] else []) + (['fk'] if c['name'] in keyed else []) + \
                        (['unique'] if c.get('unique') else []) + (['null'] if c['nullable'] else ['not-null'])
                L.append(f"  \"{label(c['id'] + ' ' + c['name'])}\" \"{label(c['sql_type'])}\" {' '.join(flags)}")
            L.append('}')
        L.append('}')
    ids = {t['name']: node(t['id']) for t in m['tables']}
    for t in m['tables']:
        for f in t['foreign_keys']:
            if f['references']['table'] in ids:
                end = 'o|' if any(c['nullable'] for c in t['columns'] if c['name'] in f['columns']) else '||'
                L.append(f"{node(t['id'])} }}o--{end} {ids[f['references']['table']]} : \"{label(f['id'] + ' ' + ', '.join(f['columns']))}\"")
    for k in m['cross_store_links']:
        if k['table'] in ids and k['references']['table'] in ids:
            L.append(f"{ids[k['table']]} }}o..o| {ids[k['references']['table']]} : \"{label(k['id'] + ' ' + ', '.join(k['columns']) + ' across databases')}\"")
    return '\n'.join(L) + '\n'


# The stage contract form.

def report_rules(report, results):
    for rid, out in results.items():
        if isinstance(out, NotRun):
            report.not_run(rid, rid, RULES[rid], out.reason)
        elif RULES[rid] == 'record':
            per_owner(report, rid, out)
        else:
            report.rule(rid, rid, 'stage', [t for _, t in out])


def per_owner(report, rid, items):
    """Report.per_record with the owner of each evidence text: a table or a record of a root list.
    An item of a record the open change touches fails the record rule. Every other item counts under <rid>.baseline."""
    changed = set(report.changed)
    report.rule(rid, rid, 'record', [t for o, t in items if o in changed])
    report.rule(rid + '.baseline', rid, 'stage', [t for o, t in items if o not in changed])


def schema_rule(report, model):
    errors = schema_errors(model)
    items = [(schema_owner(model, p), f'{schema_owner(model, p)} {p}: {msg}') for p, msg in errors]
    per_owner(report, 'DS.S1', [(o, t) for o, t in items if o is not None])
    report.rule('DS.S1.root', 'DS.S1.root', 'stage', [f'{p}: {msg}' for (p, msg), (o, _) in zip(errors, items) if o is None])


def read_text(path, what):
    try:
        return Path(path).read_text()
    except OSError as e:
        raise SC.BadInput(f'{what} {path} cannot be read: {e.strerror}')


def contract_check(args, report):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a JSON object')
    up = Upstream.from_copies({s: args.upstream[s] for s in UPSTREAM if s in args.upstream})
    inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
    tooling = Tooling(SC.read_json(args.tooling, 'the tooling input')) if args.tooling else None
    markdown = read_text(args.markdown, 'the markdown') if args.markdown else None
    dbml = parse_dbml(read_text(args.dbml, 'the DBML')) if args.dbml else None
    drawing = SC.read_json(args.drawing, 'the drawing') if args.drawing else None
    report.source(SCHEMA_PATH, '', SC.sha256_bytes(SCHEMA))
    schema_rule(report, model)
    report_rules(report, evaluate(model, up, inv, tooling, dbml, markdown, drawing, SC.copy_sha256(args.copy)))


APPLY_RULES = ('DS.R1', 'DS.R14', 'DS.R19', 'DS.R32')


def element_id(rid):
    """The ID of the element a change record lands on: the record ID without PREFIX. Only a database carries it."""
    return rid[len(PREFIX):] if rid.startswith(PREFIX) and SHARED_ID.match(rid[len(PREFIX):]) else rid


def bare_id_problems(records, problems):
    """The ID pattern line of a bare DB.<name> record, as a line that names the prefixed ID to write."""
    for r in records:
        rid = r.get('id') if isinstance(r, dict) else None
        if isinstance(rid, str) and SHARED_ID.match(rid):
            line = f'{rid}: the ID does not match {ID_PATTERN}'
            say = f'{rid}: write the record ID as {PREFIX}{rid}. The prefix keeps it apart from the ffbd data block {rid} in check T6'
            problems = [say if p == line else p for p in problems]
    return problems


def contract_apply(records, args):
    """Shape, schema and the record rules that read one record alone. check runs the rest on the merged copy.

    A problem line names the record ID as the delta holds it. The element is built and judged under its own ID."""
    problems = bare_id_problems(records, SC.record_shape_problems(records, ID_PATTERN))
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    root = load_schema()
    for r in records:
        if not isinstance(r, dict) or r.get('action', 'add') == 'retire' or not isinstance(r.get('body'), dict):
            continue
        rid = str(r.get('id'))
        eid = element_id(rid)
        kind = next((k for p, k in KINDS.items() if eid.startswith(p)), None)
        if kind is None:
            continue
        element = {**r['body'], 'id': eid}
        sub = {**root['definitions'][kind], 'definitions': root['definitions']}
        for e in sorted(jsonschema.Draft7Validator(sub).iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path]):
            problems.append(f"{rid}: field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message[:300]}")
        mini = {k: [] for k in LISTS}
        mini[{'database': 'databases', 'standard_rule': 'standard_rules', 'key_alias': 'key_aliases', 'enum': 'enums', 'table': 'tables',
              'cross_store_link': 'cross_store_links', 'derived_link': 'derived_links', 'not_stored': 'not_stored'}[kind]].append(element)
        for rule, out in evaluate(mini, None, None, None, rules=APPLY_RULES).items():
            problems += [f'{rid}: {rule} {t}' for _, t in out] if isinstance(out, list) else []
    return problems


def contract_draw(args):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict) or not isinstance(model.get('tables'), list):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a data schema')
    try:
        dsl = er_dsl(model)
    except (KeyError, TypeError) as e:
        raise SC.BadInput(f'the data schema cannot be drawn: {type(e).__name__}: {e}')
    scene = SC.scene_from_ofk([('Data schema', dsl)], 'Data schema')
    lost = compare_ids(drawn_ids(model), scene_ids(scene), 'drawing')
    if lost:
        raise SC.BadInput('DS.R31: the drawing does not hold the IDs of the JSON: ' + '; '.join(lost[:5]))
    return scene


# The build command.

def stamp_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def build(argv):
    ap = argparse.ArgumentParser(prog='data_schema.py build')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--upstream', action='append', default=[], help='<stage>=<copy>, once for each of the five stages')
    ap.add_argument('--built-inventory')
    ap.add_argument('--tooling')
    ap.add_argument('--out-dir', required=True)
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        paths = SC.upstream_paths(args.upstream)
        missing = [s for s in UPSTREAM if s not in paths]
        if missing:
            raise SC.BadInput('build needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
        if not args.tooling:
            raise SC.BadInput('build needs --tooling <the tooling input>, because the store engine comes from it')
        spec = SC.read_json(args.spec, 'the spec')
        up = Upstream.from_copies(paths)
        inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
        tooling = Tooling(SC.read_json(args.tooling, 'the tooling input'))
        stamp = stamp_now()
        out_json = Path(args.out_dir) / f'data-schema-v1-{stamp}.json'
        out_md = Path(args.out_dir) / f'data-schema-{stamp}.md'
        out_dbml = Path(args.out_dir) / f'data-schema-{stamp}.dbml'
        for p in (out_json, out_md, out_dbml):
            if p.exists():
                raise SC.BadInput(f'refusing to overwrite {p}')
        try:
            model = derive(spec, up, inv, tooling, stamp)
        except (KeyError, TypeError, AttributeError) as e:
            raise SC.BadInput(f'the spec does not have the spec format: {type(e).__name__}: {e}')
        text = json.dumps(model, indent=1, ensure_ascii=False) + '\n'
        written = json.loads(text)
        markdown, dbml = render_markdown(written), render_dbml(written)
        parsed = parse_dbml(dbml)
        export = evaluate(written, up, inv, tooling, dbml=parsed, markdown=markdown, rules=('DS.R18', 'DS.R29', 'DS.R30'))
        for rule, out in export.items():
            if isinstance(out, list) and out:
                raise BuildError(rule, '; '.join(t for _, t in out[:5]))
        SC.write_new(str(out_json), text)
        SC.write_new(str(out_md), markdown)
        SC.write_new(str(out_dbml), dbml)
    except BuildError as e:
        print(f'FAIL {STAGE} build: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    tables = model['tables']
    print(f"PASS {STAGE} build: {len(tables)} tables, {sum(len(t['columns']) for t in tables)} columns, "
          f"{sum(len(t['foreign_keys']) for t in tables)} keys, {sum(len(t['indexes']) for t in tables)} indexes, "
          f"{len(model['cross_store_links'])} cross-store links. {out_json} {out_md} {out_dbml}")
    if isinstance(export['DS.R18'], NotRun):
        print(f"DS.R18 not run: {export['DS.R18'].reason}. The DBML is written unparsed, and check reports the rule as not run.")
    print(f'Next: data_schema.py check --copy {out_json} --report <report.json> --upstream <stage>=<copy>... '
          f'--markdown {out_md} --dbml {out_dbml}')
    return SC.PASS


def other_commands(argv):
    if argv and argv[0] == 'build':
        return build(argv[1:])
    print('data_schema.py commands: build, check --copy, apply, draw. See the docstring.', file=sys.stderr)
    return SC.BAD_INPUT


CHECK_FLAGS = (('--built-inventory', {}), ('--tooling', {}), ('--dbml', {}), ('--markdown', {}), ('--drawing', {}))

if __name__ == '__main__':
    raise SystemExit(SC.main(STAGE, sys.argv[1:], other_commands, apply=contract_apply, check=contract_check, draw=contract_draw,
                             check_flags=CHECK_FLAGS, script=__file__))
