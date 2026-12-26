"""Model, key, constraint, and relational integrity check rules (DS.R1..DS.R14, DS.R17, DS.R19..DS.R28) for prd:data-schema."""
import collections
from dataclasses import dataclass
import re
from typing import Any

from ds_upstream import (
    ENGINE_TYPES, MANY, NotRun, SERIAL, SQL_ENGINES,
    dct, expr_names, flow_sort, in_list, inline_unique, lst, norm, singular, xid,
)


@dataclass(frozen=True)
class CheckInputs:
    inv: Any = None
    tooling: Any = None
    dbml: Any = None
    markdown: Any = None
    drawing: Any = None
    copy_hash: Any = None
    rules: Any = None


class Ctx:
    def __init__(self, model, up, inputs=None):
        opts = inputs if isinstance(inputs, CheckInputs) else CheckInputs()
        self.m, self.up, self.inv, self.tooling = model, up, opts.inv, opts.tooling
        self.dbml, self.markdown, self.drawing, self.copy_hash = opts.dbml, opts.markdown, opts.drawing, opts.copy_hash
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


def _root_cites_problems(x):
    out = [(xid(d), f'{xid(d)} cites nothing in a cite field') for d in x.dbs() if not (d.get('tooling') or d.get('decisions') or d.get('forms'))]
    for r in x.rules():
        cited = any(r.get(k) for k in ('requirements', 'decisions', 'forms', 'failure_modes', 'built'))
        marked = 'cite' in lst(r.get('estimate'))
        if not cited and not marked:
            out.append((xid(r), f'{xid(r)} cites nothing in a cite field and is not marked Estimate'))
        if cited and marked:
            out.append((xid(r), f'{xid(r)} is marked Estimate and holds a cite'))
    pairs = [(k, 'association_ref') for k in x.aliases()] + [(e, 'enum_ref') for e in x.enums()] + \
            [(k, 'association_ref') for k in x.links()] + [(k, 'association_ref') for k in lst(x.m.get('derived_links')) if isinstance(k, dict)] + \
            [(k, 'class_ref') for k in lst(x.m.get('not_stored')) if isinstance(k, dict)]
    return out + [(xid(rec), f'{xid(rec)} cites nothing in a cite field') for rec, field in pairs if not rec.get(field)]


def record_cites_upstream(x):
    out = _root_cites_problems(x)
    for t in x.tables():
        tid = xid(t, 'name')
        if not (t.get('class_refs') or t.get('junction_of') or t.get('serves')):
            out.append((tid, f"{tid} {t.get('name')} cites nothing in a cite field"))
        out += [(tid, f'{x.cname(t, c)} cites nothing in a cite field') for c in x.cols(t)
                if not (c.get('attribute_ref') or c.get('association_ref') or c.get('standard_rule'))]
        out += [(tid, f"{x.fk_name(t, f)} of {t.get('name')} cites nothing in a cite field") for f in x.fks(t) if not f.get('association_ref')]
        out += [(tid, f"{xid(i, 'name')} of {t.get('name')} cites nothing in a cite field") for i in x.idxs(t) if not i.get('serves')]
        out += [(tid, f"{xid(k, 'expr')} of {t.get('name')} cites nothing in a cite field") for k in x.checks(t)
                if not (k.get('standard_rule') or k.get('attribute_refs') or k.get('requirements') or (k.get('status') == 'built' and k.get('at')))]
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
                out.append((tid, f"{tid} {name} is a junction of {', '.join(refs)}, which is not two associations or one association with a many end on both sides"))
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
    return [(tid, f"{a['id']} {a.get('name')} of {cid} has no column that cites it")
            for cid, tid in homes.items() for a in lst(dct(x.up.classes.get(cid)).get('attributes'))
            if isinstance(a, dict) and a.get('id') and not a.get('derived') and a['id'] not in held]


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
            if str(c.get('sql_type', '')).lower().removesuffix('[]') in ('json', 'jsonb'):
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
    return [(xid(t, 'name'), f"{x.fk_name(t, f)} columns {', '.join(lst(f.get('columns')))} are unique, so {f.get('association_ref')} must be one to one")
            for t in x.tables() for f in x.fks(t) if lst(f.get('columns')) and unique_on(x, t, lst(f.get('columns'))) and not f.get('one_to_one')]


def sql_type_fits_engine(x):
    engines = {d.get('name'): str(d.get('engine') or '').lower() for d in x.dbs()}
    if not any(engines.values()):
        raise NotRun('no database of the file names an engine: ' + (', '.join(f'{k} none' for k in engines) or 'the file lists no databases'))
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


def added_column_has_default(x):
    return [(xid(t, 'name'), f"{x.cname(t, c)} is a not-null addition to built table {t.get('name')} with no default")
            for t in x.tables() if t.get('status') == 'built' for c in x.cols(t)
            if c.get('status') == 'addition' and c.get('nullable') is False and not c.get('default')]


def has_built(x):
    """True when the file marks a table built, or the class model names a built table of a class."""
    return any(t.get('status') == 'built' for t in x.tables()) or any(lst(c.get('built_tables')) for c in x.up.classes.values())


def _built_cols_and_uniques_kept(x, name, b_and_t):
    b, t = b_and_t
    tid, cols, out = xid(t, 'name'), {c.get('name'): c for c in x.cols(t)}, []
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
    return out, cols


def _built_pk_checks_fks_kept(x, name, t_and_cols):
    t, cols = t_and_cols
    tid, out = xid(t, 'name'), []
    pk = x.inv.primary_key(name)
    if pk and lst(t.get('primary_key')) != pk:
        out.append((tid, f"{name} primary key ({', '.join(pk)}) is built and the design holds ({', '.join(map(str, lst(t.get('primary_key'))))})"))
    kept = [norm(c.get('check_expr') or '') for c in x.cols(t)] + [norm(k.get('expr') or '') for k in x.checks(t)]
    for _, expr, _ in x.inv.checks(name):
        hit = in_list(expr)
        if hit and (dct(dct(cols.get(hit[0])).get('check')).get('values') or any(norm(expr) == k for k in kept)):
            continue
        if not hit and any(f' and {norm(expr)} and ' in f' and {k} and ' for k in kept if k):
            continue
        out.append((tid, f'{name} check ({expr}) is in the built SQL and not in the design'))
    for kcols, target, _ in x.inv.foreign_keys(name):
        if not any(lst(f.get('columns')) == kcols and dct(f.get('references')).get('table') == target for f in x.fks(t)) and \
                not any(k.get('table') == name and lst(k.get('columns')) == kcols for k in x.links()):
            out.append((tid, f"{name} key ({', '.join(kcols)}) to {target} is built and not in the design"))
    return out


def built_constraints_are_kept(x):
    if x.inv is None:
        if has_built(x):
            raise NotRun('check needs --built-inventory <the built code>, because the file or the class model marks tables built')
        return []
    out = []
    for name, b in x.inv.tables.items():
        t = x.by_name.get(name)
        if t is None:
            out.append((None, f'built table {name} is not in the design'))
            continue
        part, cols = _built_cols_and_uniques_kept(x, name, (b, t))
        out += part + _built_pk_checks_fks_kept(x, name, (t, cols))
    return out


def _fk_columns_exist(x, t, mine):
    name, tid, out = t.get('name'), xid(t, 'name'), []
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
    return out


def key_columns_exist(x):
    out = []
    for t in x.tables():
        name, tid, mine = t.get('name'), xid(t, 'name'), x.colnames(t)
        out += [(tid, f'{name} primary key names column {c}, which {name} does not have') for c in lst(t.get('primary_key')) if c not in mine]
        out += _fk_columns_exist(x, t, mine)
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
        keys = [(f.get('association_ref'), dct(f.get('references')).get('table'), lst(f.get('columns')), lst(dct(f.get('references')).get('columns'))) for f in x.fks(t)]
        keys += [(k.get('association_ref'), dct(k.get('references')).get('table'), lst(k.get('columns')), lst(dct(k.get('references')).get('columns')))
                 for k in x.links() if k.get('table') == name]
        per_target = collections.Counter(k[1] for k in keys)
        for aid, tgt, cols, rcols in keys:
            for col, part in zip(cols, rcols):
                want = key_rule_name(x, tgt, part)
                if col == want or (name, col) in aliased or (part == 'id' and (per_target[tgt] > 1 or tgt == name) and str(col).endswith('_id')):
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


def _repeats_parent(x, t, fx):
    target = dct(fx.get('references')).get('table')
    for fp in x.fks(t):
        parent = dct(fp.get('references')).get('table')
        if fp is fx or parent in (target, t.get('name')) or parent not in x.by_name:
            continue
        if set(lst(fx.get('columns'))) <= set(lst(fp.get('columns'))):
            continue
        if any(dct(f.get('references')).get('table') == target for f in x.fks(x.by_name[parent])):
            return f"{x.key_label(t, fx)} to {target} copies the key that its parent {parent} holds"
    return None


def no_key_repeats_parent_key(x):
    key_rules = {str(r.get('id')) for r in x.rules() if r.get('role') in ('key_column', 'fk_alias')}
    out = []
    for t in x.tables():
        cols = {c.get('name'): c for c in x.cols(t)}
        for fx in x.fks(t):
            if dct(fx.get('references')).get('table') == t.get('name'):
                continue
            rules = [dct(cols.get(c)).get('standard_rule') for c in lst(fx.get('columns'))]
            if rules and all(r and r not in key_rules for r in rules):
                continue
            msg = _repeats_parent(x, t, fx)
            if msg:
                out.append((xid(t, 'name'), msg))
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
        cols = {c.get('name'): c for c in x.cols(t)}
        if not writes or not any(generated(cols.get(k, {})) for k in lst(t.get('primary_key'))):
            continue
        if any(i.get('unique') for i in x.idxs(t)) or any(c.get('unique') for c in cols.values()):
            continue
        out.append((xid(t, 'name'), f"{t.get('name')} has the write path {', '.join(writes[:4])} and no duplicate guard: its primary key is made by the database and no unique index holds"))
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
