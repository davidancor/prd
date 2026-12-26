"""Derive the data schema JSON document from a spec, five upstream copies, built inventory, and tooling."""
import collections
from dataclasses import dataclass
import re
from typing import Any

from ds_derive_links import applies_rule, build_associations, derive_indexes
from ds_upstream import (
    APPLIES, BuildError, MANY, MODEL_SCHEMA, PERSONAL, SC, SPEC_SCHEMA, UPSTREAM,
    default_of, in_list, inline_unique, lst, schema_errors, singular,
)


@dataclass(frozen=True)
class BuildOptions:
    inv: Any = None
    tooling: Any = None
    stamp: str = ''


class _Tab:
    """One table being built: its record, and the counters of its record IDs."""

    def __init__(self, rec, shared, used):
        self.rec, self.cols = rec, collections.OrderedDict()
        self.num, self.n = rec['id'].split('.')[1], collections.Counter()
        self._shared, self._used = shared, used

    def next_id(self, prefix):
        self.n[prefix] += 1
        return f'{prefix}.{self.num}.{self.n[prefix]:02d}'

    def _merge_existing(self, prev, col):
        name = col['name']
        if col.get('attribute_ref') and prev.get('attribute_ref') and col['attribute_ref'] != prev['attribute_ref']:
            if (self.rec['name'], name) not in self._shared:
                raise BuildError('DS.R5', f"{self.rec['name']}.{name} is named by {prev['attribute_ref']} and {col['attribute_ref']}, "
                                          'and the spec names no shared column')
            self._used['shared'].add((self.rec['name'], name))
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

    def add(self, col):
        name = col['name']
        if name in self.cols:
            return self._merge_existing(self.cols[name], col)
        base = {
            'id': self.next_id('CO'), 'name': name, 'sql_type': None, 'nullable': True, 'default': None,
            'status': None, 'attribute_ref': None, 'association_ref': None, 'standard_rule': None,
            'pii_class': None, 'estimate': [],
        }
        self.cols[name] = {**base, **col, 'id': base['id']}
        return self.cols[name]


def _std_column(rule, status):
    c = rule['column']
    return {
        'name': c['name'], 'sql_type': c['sql_type'], 'nullable': bool(c['nullable']),
        'default': c.get('default'), 'identity': bool(c.get('identity')),
        'standard_rule': rule['id'], 'status': status,
    }


class _Deriver:
    def __init__(self, spec, up, opts):
        if not isinstance(spec, dict) or spec.get('_schema') != SPEC_SCHEMA:
            raise BuildError('DS.S1', f'the spec _schema is not {SPEC_SCHEMA}')
        self.spec, self.up, self.inv, self.tooling, self.stamp = spec, up, opts.inv, opts.tooling, opts.stamp
        self.used = collections.defaultdict(set)
        self.rules = self._load_rules()
        self.rid = {r['id']: r for r in self.rules}
        self.stems = dict(self.rid[self._role('key_column', ('DS.R22', 'a key column'))].get('stems') or {}) if any(r['role'] == 'key_column' for r in self.rules) else {}
        self.databases = self._load_databases()
        self.dbs = {d['name'] for d in self.databases}
        self._load_spec_maps()
        self.tables, self.by_name, self.alias_of, self.on_delete = [], {}, {}, None
        self.links, self.derived = [], []

    def _load_rules(self):
        rules = []
        for r in self.spec.get('standard_rules', []):
            cites = {k: list(r.get(k, [])) for k in ('requirements', 'decisions', 'forms', 'failure_modes', 'built')}
            out = {'id': r['id'], 'name': r['name'], 'rule': r['rule'], 'role': r.get('role'), **cites,
                   'estimate': [] if any(cites.values()) else ['cite']}
            for k in ('on_delete', 'stems', 'column', 'index'):
                if k in r:
                    out[k] = r[k]
            if 'column' in r and r['column'].get('applies') not in APPLIES:
                raise BuildError('DS.R4', f"{r['id']} column applies to {r['column'].get('applies')}, which is not one of {', '.join(APPLIES)}")
            rules.append(out)
        return rules

    def _load_databases(self):
        out = []
        for d in self.spec.get('databases', []):
            engine = self.tooling.engine(d.get('tooling', []))
            out.append({
                'id': f"DB.{d['name']}", 'name': d['name'], 'engine': engine, 'personal_data': d.get('personal_data', True),
                'note': d.get('note'), 'tooling': list(d.get('tooling', [])), 'decisions': list(d.get('decisions', [])),
                'forms': list(d.get('forms', [])), 'estimate': [] if engine else ['engine'],
            })
        return out

    def _load_spec_maps(self):
        s = self.spec
        self.sql_types, self.suffix = s.get('sql_types', {}), s.get('money_minor_suffix')
        self.optional_columns = {(o['table'], o['column']): o['why'] for o in s.get('optional_columns', [])}
        self.optional_keys = {(o['table'], o['association']): o['why'] for o in s.get('optional_keys', [])}
        self.column_names = s.get('column_names', {})
        self.shared = {(o['table'], o['column']) for o in s.get('shared_columns', [])}
        self.pii_by_type = s.get('pii_by_domain_type', {})
        self.aliases = {(k['table'], k['role']): k for k in s.get('key_aliases', [])}
        self.derived_spec = {x['association']: x for x in s.get('derived_links', [])}
        self.cross_spec = {x['association']: x for x in s.get('cross_store_links', [])}
        self.by_table = collections.OrderedDict()
        for row in s.get('tables', []):
            if row['class'] not in self.up.classes:
                raise BuildError('DS.R2', f"spec table {row['table']} names class {row['class']}, which the class model lacks")
            if row['db'] not in self.dbs:
                raise BuildError('DS.R36', f"spec table {row['table']} names database {row['db']}, which the spec lacks")
            self.by_table.setdefault(row['table'], []).append(row)

    def _role(self, name, rule_why):
        rule, why = rule_why
        hits = [r['id'] for r in self.rules if r['role'] == name]
        if len(hits) != 1:
            raise BuildError(rule, f'{why} needs one standard rule of role {name}, and the spec has {len(hits)}')
        return hits[0]

    def _stem(self, table_name):
        if table_name in self.stems:
            self.used['stems'].add(table_name)
            return self.stems[table_name]
        return singular(table_name)

    def _new_table(self, head, fields):
        name, db, status = head
        rec = {
            'id': f'TB.{len(self.tables) + 1:02d}', 'name': name, 'db': db, 'class_refs': [], 'junction_of': [],
            'serves': [], 'status': status, 'at': None, 'scoped': False, 'primary_key': [], 'discriminator': None,
            'write_once': False, 'columns': [], 'checks': [], 'foreign_keys': [], 'indexes': [],
            'retention': {'rule': None, 'requirements': [], 'failure_modes': []}, 'personal_data': None, 'estimate': [],
            **fields,
        }
        tab = _Tab(rec, self.shared, self.used)
        self.tables.append(tab)
        self.by_name[name] = tab
        return tab

    def _column_cites(self, a):
        t = str(a.get('domain_type'))
        out = {'attribute_ref': a['id'], 'standard_rule': None}
        if t in self.pii_by_type:
            self.used['pii'].add(t)
            out['pii_class'], out['pii_reason'] = self.pii_by_type[t]['pii_class'], self.pii_by_type[t].get('why')
        else:
            out['pii_class'] = a.get('pii_class')
        out['estimate'] = [] if out['pii_class'] is not None else ['pii_class']
        if t.startswith('Enum:'):
            out['standard_rule'] = self._role('enum_check', ('DS.R4', f"enum attribute {a['id']}"))
            enum = self.up.enums.get(t[5:])
            if enum is None:
                raise BuildError('DS.R36', f"{a['id']} names {t[5:]}, which the class model lacks")
            out['check'] = {'values': list(enum.get('values') or []), 'enum': 'EV.' + t[8:], 'at': None}
        elif t.startswith('VO:'):
            out['standard_rule'] = self._role('value_object', ('DS.R10', f"value object attribute {a['id']}"))
            out['value_object_ref'] = t[3:]
        elif t == 'Money':
            out['standard_rule'] = self._role('money_unit', ('DS.R39', f"money attribute {a['id']}"))
        return out

    def _sql_type_of(self, a):
        t = str(a.get('domain_type'))
        if t.startswith('Enum:'):
            base = 'text'
        elif t.startswith('VO:'):
            if 'VO' not in self.sql_types:
                raise BuildError('DS.R12', f"{a['id']} has value object {t[3:]}, and the spec sql_types name no SQL type under VO for it")
            return self.sql_types['VO']
        elif t in self.sql_types:
            base = self.sql_types[t]
        else:
            raise BuildError('DS.R12', f"{a['id']} has domain type {t}, and the spec sql_types name no SQL type for it")
        return base + '[]' if a.get('multiplicity') in MANY else base

    def _built_col_rule(self, name, bc_name, meta):
        rows, key, disc = meta
        if bc_name == disc:
            return self._role('discriminator', ('DS.R4', f"the kind column {name}.{disc}"))
        std = next((r for r in self.rules if 'column' in r and r['column']['name'] == bc_name and applies_rule(r['column'], rows, key)), None)
        return std['id'] if std else self._role('built_column', ('DS.R4', f"built column {name}.{bc_name}"))

    def _built_col_entry(self, name, bc, meta):
        classes, rows, key, disc = meta
        rest = bc.get('rest') or ''
        col = {'name': bc['name'], 'sql_type': str(bc['sql_type']).lower(),
               'nullable': not re.search(r'\bnot null\b|\bprimary key\b', rest, re.I),
               'default': default_of(rest), 'status': 'built', 'at': self.inv.at(name, bc.get('line'))}
        if re.search(r'\bgenerated\b.*\bas identity\b', rest, re.I):
            col['identity'] = True
        if inline_unique(rest):
            col['unique'] = True
        named = [a for c in classes for a in lst(self.up.classes[c].get('attributes')) if a.get('built_column') == f"{name}.{bc['name']}"]
        if len(named) > 1:
            if (name, bc['name']) not in self.shared:
                raise BuildError('DS.R5', f"built column {name}.{bc['name']} is named by {', '.join(a['id'] for a in named)}, and the spec names no shared column")
            self.used['shared'].add((name, bc['name']))
            col['also_attribute_refs'] = [a['id'] for a in named[1:]]
        if named:
            col.update(self._column_cites(named[0]))
        else:
            col['standard_rule'] = self._built_col_rule(name, bc['name'], (rows, key, disc))
        return col

    def _built_columns(self, tab, name, meta):
        classes, rows, key = meta
        b = self.inv.tables[name]
        disc = next((r['discriminator']['column'] for r in rows if r.get('discriminator')), None)
        for bc in lst(b.get('columns')):
            tab.add(self._built_col_entry(name, bc, (classes, rows, key, disc)))
        for column_name, expr, place in self.inv.checks(name):
            hit = in_list(expr)
            if hit and hit[0] in tab.cols:
                tab.cols[hit[0]]['check'] = {**tab.cols[hit[0]].get('check', {}), 'values': hit[1], 'at': place}
                tab.cols[hit[0]]['check'].setdefault('enum', None)
            elif column_name and column_name in tab.cols:
                prev = tab.cols[column_name].get('check_expr')
                tab.cols[column_name]['check_expr'] = f'{prev} and {expr}' if prev else expr
            else:
                tab.rec['checks'].append({'id': tab.next_id('CK'), 'expr': expr, 'status': 'built', 'at': place,
                                          'standard_rule': None, 'attribute_refs': [], 'requirements': []})

    def _add_attr_column(self, tab, a, meta):
        name, c, row, classes, built, disc = meta
        cname = self.column_names.get(c, {}).get(a['name'], a['name'])
        if cname != a['name']:
            self.used['names'].add((c, a['name']))
        if a.get('domain_type') == 'Money' and self.suffix and not cname.endswith(self.suffix):
            cname += self.suffix
        why = self.optional_columns.get((name, cname))
        if why:
            self.used['optional_columns'].add((name, cname))
        col = {'name': cname, 'sql_type': self._sql_type_of(a), 'status': 'addition' if built else 'proposed',
               'nullable': not a.get('required') or len(classes) > 1 or bool(why) or built, **self._column_cites(a)}
        if built and a.get('required') and len(classes) == 1 and not why:
            col['backfill'] = (f"The class model says {a['id']} is required. Built rows hold no value, so the column is added "
                               'nullable. Add not null only after every row is backfilled.')
        if why:
            col['optional_because'] = why
        if len(classes) > 1 and a.get('required'):
            col['rule'] = (f"Required when {disc[0]['column']} is {row['discriminator']['value']}"
                           if disc and row.get('discriminator') else f"Required for {self.up.classes[c].get('name')}")
        tab.add(col)

    def _add_table_columns(self, tab, name, rows_meta):
        rows, classes, key, built = rows_meta
        new_status = 'addition' if built else 'proposed'
        for r in self.rules:
            if 'column' in r and r['column']['applies'] in ('key', 'scoped') and applies_rule(r['column'], rows, key):
                tab.add(_std_column(r, new_status))
        disc = [r['discriminator'] for r in rows if r.get('discriminator')]
        if disc:
            tab.rec['discriminator'] = disc[0]['column']
            tab.add({'name': disc[0]['column'], 'sql_type': 'text', 'nullable': False, 'status': new_status,
                     'standard_rule': self._role('discriminator', ('DS.R4', f'the kind column of {name}')),
                     'check': {'values': [d['value'] for d in disc], 'enum': None, 'at': None}})
        self._add_extra_and_attr_columns(tab, name, (rows, classes, built, disc, new_status))

    def _add_extra_and_attr_columns(self, tab, name, meta):
        rows, classes, built, disc, new_status = meta
        for c in classes:
            for x in self.spec.get('extra_columns', {}).get(c, []):
                if x.get('standard_rule') not in self.rid:
                    raise BuildError('DS.R4', f"extra column {name}.{x['name']} cites standard rule {x.get('standard_rule')}, which the spec lacks")
                tab.add({k: v for k, v in x.items() if k != 'why'} | {'status': new_status, 'rule': x.get('why')})
                self.used['extra'].add((c, x['name']))
        for c in classes:
            row = next(r for r in rows if r['class'] == c)
            for a in lst(self.up.classes[c].get('attributes')):
                if not (a.get('derived') or (a.get('built_column') and str(a['built_column']).split('.')[0] == name and built)):
                    self._add_attr_column(tab, a, (name, c, row, classes, built, disc))

    def _add_tail_columns_and_marks(self, tab, name, rows_meta):
        rows, key, built = rows_meta
        new_status = 'addition' if built else 'proposed'
        for r in self.rules:
            if 'column' in r and r['column']['applies'] not in ('key', 'scoped') and applies_rule(r['column'], rows, key):
                col = _std_column(r, new_status)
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

    def _build_spec_tables(self):
        for name, rows in self.by_table.items():
            classes = [r['class'] for r in rows]
            built = self.inv is not None and name in self.inv.tables
            key = list(rows[0].get('key') or (self.inv.primary_key(name) if built else []))
            if not key:
                raise BuildError('DS.R21', f'spec table {name} names no key, and no built table gives one')
            tab = self._new_table((name, rows[0]['db'], 'built' if built else 'proposed'), {
                'class_refs': classes, 'scoped': any(r.get('scoped') for r in rows),
                'at': self.inv.at(name, self.inv.tables[name].get('line')) if built else None,
                'primary_key': key, 'write_once': not any(r.get('changes') for r in rows),
            })
            if built:
                self._built_columns(tab, name, (classes, rows, key))
            self._add_table_columns(tab, name, (rows, classes, key, built))
            self._add_tail_columns_and_marks(tab, name, (rows, key, built))

    def _build_built_only_tables(self):
        for name, info in self.spec.get('built_only_tables', {}).items():
            if self.inv is None or name not in self.inv.tables:
                raise BuildError('DS.R38', f'built_only_tables names {name}, which the built inventory lacks')
            db = info.get('db') or self.inv.tables[name].get('db')
            if db not in self.dbs:
                raise BuildError('DS.R36', f'built table {name} sits in database {db}, which the spec lacks')
            tab = self._new_table((name, db, 'built'), {
                'serves': list(info['serves']), 'at': self.inv.at(name, self.inv.tables[name].get('line')),
                'primary_key': self.inv.primary_key(name), 'why': info.get('why'),
            })
            self._built_columns(tab, name, (list(info['serves']), [], tab.rec['primary_key']))

    def _finalize_tables_and_enums(self):
        enums, seen_enums = [], set()
        for tab in self.tables:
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
                    enum = self.up.enums['EN.' + e[3:]]
                    enums.append({'id': e, 'enum_ref': enum['id'], 'values': list(enum.get('values') or []),
                                  'standard_rule': self._role('enum_check', ('DS.R4', f'enum {e}'))})
        return enums

    def _build_aliases_and_not_stored(self):
        key_aliases, fk_alias, not_stored = [], {}, []
        for k in self.spec.get('key_aliases', []):
            if (k['table'], k['role']) not in self.used['aliases']:
                raise BuildError('DS.B1', f"key alias {k['table']}.{k['role']} matches no association of the class model")
            key_aliases.append({'id': f'KA.{len(key_aliases) + 1:02d}', 'table': k['table'], 'role': k['role'], 'column': k['column'],
                                'association_ref': self.alias_of[(k['table'], k['role'])], 'reason': k['reason'],
                                'standard_rule': self._role('fk_alias', ('DS.R37', 'a key alias'))})
        for k in key_aliases:
            fk_alias.setdefault(k['table'], {})[k['role']] = k['column']
        for x in self.spec.get('not_stored', []):
            if x['class'] not in self.up.classes:
                raise BuildError('DS.B1', f"not_stored names {x['class']}, which the class model lacks")
            not_stored.append({'id': f'NS.{len(not_stored) + 1:02d}', 'class_ref': x['class'], 'why': x['why']})
        return key_aliases, fk_alias, not_stored

    def _check_unused(self):
        u = self.used
        unused = [f'optional_columns entry {k}' for k in self.optional_columns if k not in u['optional_columns']]
        unused += [f'optional_keys entry {k}' for k in self.optional_keys if k not in u['optional_keys']]
        unused += [f'column_names entry {(c, a)}' for c, m in self.column_names.items() for a in m if (c, a) not in u['names']]
        unused += [f'shared_columns entry {k}' for k in self.shared if k not in u['shared']]
        unused += [f'pii_by_domain_type entry {k}' for k in self.pii_by_type if k not in u['pii']]
        unused += [f'derived_links entry {k}' for k in self.derived_spec if k not in u['derived']]
        unused += [f'cross_store_links entry {k}: it is no link between two databases' for k in self.cross_spec if k not in u['cross']]
        unused += [f'key stem of {k}' for k in self.stems if k not in u['stems'] and k not in self.by_name]
        unused += [f'extra_columns entry {(c, x["name"])}' for c, xs in self.spec.get('extra_columns', {}).items() for x in xs if (c, x['name']) not in u['extra']]
        if unused:
            raise BuildError('DS.B1', 'a spec entry matches nothing: ' + '; '.join(unused[:5]))

    def build(self):
        self._build_spec_tables()
        self._build_built_only_tables()
        build_associations(self)
        for tab in self.tables:
            derive_indexes(self, tab)
        enums = self._finalize_tables_and_enums()
        key_aliases, fk_alias, not_stored = self._build_aliases_and_not_stored()
        self._check_unused()
        model = self._assemble_model(enums, (key_aliases, fk_alias, not_stored))
        errors = schema_errors(model)
        if errors:
            raise BuildError('DS.S1', f'{errors[0][0]}: {errors[0][1]}')
        return model

    def _assemble_model(self, enums, extras):
        key_aliases, fk_alias, not_stored = extras
        return {
            '_schema': MODEL_SCHEMA, 'produced_by': 'skills/data-schema/scripts/data_schema.py build', 'produced_at': self.stamp,
            'requested_by': self.spec.get('requested_by'), 'spec_sha256': SC.sha256_canonical(self.spec),
            'upstream': {s: self.up.pin(s) for s in UPSTREAM},
            'built_inventory': {'sha256': SC.sha256_canonical(self.inv.doc), 'head': self.inv.head} if self.inv else None,
            'tooling': {'sha256': SC.sha256_canonical(self.tooling.doc)}, 'databases': self.databases, 'standard_rules': self.rules,
            'money_minor_suffix': self.suffix, 'fk_alias': fk_alias, 'key_aliases': key_aliases, 'enums': enums,
            'tables': [tab.rec for tab in self.tables], 'cross_store_links': self.links, 'derived_links': self.derived,
            'not_stored': not_stored,
        }


def derive(spec, up, options=None):
    """The data schema of the spec. Raises BuildError when the spec names something the inputs do not hold."""
    opts = options if isinstance(options, BuildOptions) else BuildOptions()
    return _Deriver(spec, up, opts).build()
