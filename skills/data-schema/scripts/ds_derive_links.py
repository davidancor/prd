"""Association, foreign-key, cross-store link, and index derivation helpers for prd:data-schema."""
import collections
import re

from ds_upstream import APPLIES, BuildError, MANY, SERIAL, flow_sort, lst, norm, parse_index_def, role_word


def applies_rule(rule_column, rows, key):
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


def add_index(tab, have, ix):
    definition = (tuple(ix['columns']), bool(ix['unique']), ix.get('where'))
    if definition in have and not ix.get('_keep'):
        return
    names = {i['name'] for i in tab.rec['indexes']}
    base, name, n = ix['name'], ix['name'], 2
    while name in names:
        name, n = f'{base}_{n}', n + 1
    rec = {
        'id': tab.next_id('IX'), 'name': name, 'columns': ix['columns'], 'unique': ix['unique'],
        'where': ix.get('where'), 'serves': ix['serves'], 'status': ix['status'],
    }
    for k in ('expressions', 'order', 'at', 'inline', 'standard_rule', 'why'):
        if k in ix:
            rec[k] = ix[k]
    tab.rec['indexes'].append(rec)
    have.add(definition)


def _resolve_key_part(d, holder_target, part_meta):
    holder, target = holder_target
    part, a, use_role = part_meta
    rw = role_word(a['roles'][-1]) if a.get('roles') else None
    alias = d.aliases.get((holder.rec['name'], rw))
    if alias:
        d.used['aliases'].add((holder.rec['name'], rw))
        cname = alias['column']
        if cname not in holder.cols:
            raise BuildError('DS.R21', f"key alias {holder.rec['name']}.{rw} names {cname}, which {holder.rec['name']} lacks")
        d.alias_of[(holder.rec['name'], rw)] = a['id']
        return cname, d._role('fk_alias', ('DS.R37', 'a key alias')), True
    if part == 'id' and use_role and rw is None:
        raise BuildError('DS.R22', f"{a['id']} needs its role to name its key on {holder.rec['name']}, and the class model gives it no role")
    cname = (f'{rw}_id' if use_role else f"{d._stem(target.rec['name'])}_id") if part == 'id' else part
    return cname, d._role('key_column', ('DS.R22', 'a key column')), False


def _update_existing_key_col(d, col, meta):
    a, rule_id, is_alias = meta
    if col.get('association_ref') is None:
        col['association_ref'] = a['id']
    built_rules = [r['id'] for r in d.rules if r['role'] == 'built_column']
    if not col.get('attribute_ref') and (is_alias or col.get('standard_rule') in (None, *built_rules)):
        col['standard_rule'] = rule_id


def _ensure_key_col(d, holder_target, col_meta):
    holder, target = holder_target
    part, cname, rule_id, is_alias, a, mult = col_meta
    if cname in holder.cols:
        _update_existing_key_col(d, holder.cols[cname], (a, rule_id, is_alias))
        return
    tcol = target.cols.get(part)
    if tcol is None:
        raise BuildError('DS.R21', f"{target.rec['name']} has no key column {part}")
    why = d.optional_keys.get((holder.rec['name'], a['id']))
    if why:
        d.used['optional_keys'].add((holder.rec['name'], a['id']))
    by_mult = str(mult or '').startswith('0') or len(holder.rec['class_refs']) > 1
    built = holder.rec['status'] == 'built'
    col = {'name': cname, 'sql_type': SERIAL.get(tcol['sql_type'], tcol['sql_type']),
           'nullable': by_mult or bool(why) or built, 'association_ref': a['id'],
           'standard_rule': rule_id, 'status': 'addition' if built else 'proposed',
           **({'optional_because': why} if why else {})}
    if built and not by_mult and not why:
        col['backfill'] = f"The class model says {a['id']} gives exactly one {target.rec['name']} row. Built rows hold no value, so the column is added nullable. Add not null only after every row is backfilled."
    holder.add(col)


def _key_columns(d, holder_target, key_meta):
    a, mult, use_role = key_meta
    names = []
    for part in holder_target[1].rec['primary_key']:
        cname, rule_id, is_alias = _resolve_key_part(d, holder_target, (part, a, use_role))
        _ensure_key_col(d, holder_target, (part, cname, rule_id, is_alias, a, mult))
        names.append(cname)
    return names


def _add_cross_store_link(d, holder_target, a_cols):
    holder, target = holder_target
    a, cols, ref_cols = a_cols
    spec_link = d.cross_spec.get(a['id'])
    if spec_link:
        d.used['cross'].add(a['id'])
    replaced = spec_link.get('replaced_by') if spec_link else None
    d.links.append({
        'id': f'XL.{len(d.links) + 1:02d}', 'association_ref': a['id'], 'table': holder.rec['name'],
        'database': holder.rec['db'], 'columns': cols,
        'references': {'table': target.rec['name'], 'database': target.rec['db'], 'columns': ref_cols},
        'replaced_by': replaced, 'estimate': [] if replaced else ['replaced_by'],
    })


def _connect(d, holder_target, link_meta):
    holder, target = holder_target
    a, cols, ref_cols, mult_from = link_meta
    if holder.rec['db'] != target.rec['db']:
        _add_cross_store_link(d, holder_target, (a, cols, ref_cols))
        return
    if any(fk['columns'] == cols and fk['references']['table'] == target.rec['name'] for fk in holder.rec['foreign_keys']):
        return
    d.on_delete = d.on_delete or d._role('on_delete', ('DS.R6', 'a foreign key'))
    if not d.rid[d.on_delete].get('on_delete'):
        raise BuildError('DS.R6', f'standard rule {d.on_delete} of role on_delete names no on_delete action')
    built_fk = holder.rec['status'] == 'built' and any(c == cols and t == target.rec['name'] for c, t, _ in d.inv.foreign_keys(holder.rec['name']))
    fk = {'id': holder.next_id('FK'), 'association_ref': a['id'], 'columns': cols,
          'references': {'table': target.rec['name'], 'columns': ref_cols}, 'on_delete': d.rid[d.on_delete]['on_delete'],
          'on_delete_reason': d.on_delete, 'one_to_one': mult_from in ('0..1', '1'),
          'status': 'built' if built_fk else ('addition' if holder.rec['status'] == 'built' else 'proposed')}
    if holder.rec['status'] == 'built' and not built_fk and target.rec['status'] == 'proposed' and all(holder.cols[c]['status'] == 'built' for c in cols):
        fk['needs_backfill'] = f"{target.rec['name']} is a new empty table and {holder.rec['name']} already holds rows. Before this key, insert one {target.rec['name']} row for each distinct ({', '.join(cols)}) of {holder.rec['name']}."
    holder.rec['foreign_keys'].append(fk)


def _build_junction(d, aid_a, ends):
    aid, a = aid_a
    src, dst = ends
    name = f"{src.rec['name']}_{dst.rec['name']}"
    if src is dst or name in d.by_name:
        return
    j = d._new_table((name, src.rec['db'], 'proposed'), {'junction_of': [aid], 'estimate': ['retention']})
    sides = []
    for side in (src, dst):
        cols = []
        for part in side.rec['primary_key']:
            cname = f"{d._stem(side.rec['name'])}_id" if part == 'id' else part
            tcol = side.cols[part]
            j.add({'name': cname, 'sql_type': SERIAL.get(tcol['sql_type'], tcol['sql_type']), 'nullable': False,
                   'association_ref': aid, 'standard_rule': d._role('key_column', ('DS.R22', 'a junction key')), 'status': 'proposed'})
            cols.append(cname)
        sides.append((side, cols))
    j.rec['primary_key'] = [c for _, cols in sides for c in cols]
    for side, cols in sides:
        _connect(d, (j, side), (a, cols, list(side.rec['primary_key']), None))


def _place_associations(d, home):
    placed, roles_between = {}, collections.defaultdict(set)
    for aid, a in d.up.assocs.items():
        src, dst = home.get(a.get('from')), home.get(a.get('to'))
        if src is None or dst is None or aid in d.derived_spec:
            placed[aid] = None
        elif a.get('to_mult') in MANY and a.get('from_mult') in MANY:
            placed[aid] = ('junction', src, dst, None)
        elif a.get('to_mult') in MANY:
            placed[aid] = ('key', dst, src, a.get('from_mult'))
        else:
            placed[aid] = ('key', src, dst, a.get('to_mult'))
        if placed[aid] and placed[aid][0] == 'key':
            rw = role_word(a['roles'][-1]) if a.get('roles') else None
            roles_between[(placed[aid][1].rec['name'], placed[aid][2].rec['name'])].add(rw or aid)
    return placed, roles_between


def _apply_one_assoc(d, aid_a, state):
    aid, a = aid_a
    home, placed, roles_between = state
    if aid in d.derived_spec:
        d.used['derived'].add(aid)
        holder = home.get(a.get('from'))
        d.derived.append({'id': f'DL.{len(d.derived) + 1:02d}', 'association_ref': aid,
                          'table': holder.rec['name'] if holder else None, 'why': d.derived_spec[aid]['why']})
        return
    p = placed[aid]
    if p is None:
        return
    if p[0] == 'junction':
        _build_junction(d, (aid, a), (p[1], p[2]))
        return
    _, holder, target, mult = p
    use_role = len(roles_between[(holder.rec['name'], target.rec['name'])]) > 1 or holder is target
    cols = _key_columns(d, (holder, target), (a, mult, use_role))
    mult_from = a.get('from_mult') if holder is home.get(a.get('from')) else a.get('to_mult')
    _connect(d, (holder, target), (a, cols, list(target.rec['primary_key']), mult_from))


def build_associations(d):
    home = {}
    for tab in d.tables:
        for c in tab.rec['class_refs']:
            home.setdefault(c, tab)
    placed, roles_between = _place_associations(d, home)
    for aid, a in d.up.assocs.items():
        _apply_one_assoc(d, (aid, a), (home, placed, roles_between))


def _serves_of(d, tab, kind):
    cl = tab.rec['class_refs'] or tab.rec['serves']
    flows = [f for c in cl for f in (d.up.writes(c) if kind == 'w' else d.up.reads(c))]
    return flow_sort(flows)[:4]


def _derive_built_indexes(d, tab, have_rule):
    have, built_rule = have_rule
    name, b = tab.rec['name'], d.inv.tables[tab.rec['name']]
    serves = _serves_of(d, tab, 'w') or built_rule
    for ix in lst(b.get('indexes')):
        cols, exprs, order, where = parse_index_def(ix['def'])
        entry = {'name': ix['name'], 'columns': cols, 'unique': bool(ix.get('unique')), 'where': where,
                 'serves': serves, 'status': 'built', 'at': ix.get('at'), '_keep': True,
                 **({'expressions': exprs} if exprs else {}), **({'order': order} if order else {})}
        add_index(tab, have, entry)
    for k in lst(b.get('constraints')):
        m = re.match(r'(?:constraint \w+ )?unique \(([^)]*)\)', norm(k.get('text', '')), re.I)
        if m:
            cols = [c.strip() for c in m.group(1).split(',')]
            add_index(tab, have, {'name': f"{name}_{'_'.join(cols)}_key", 'columns': cols, 'unique': True, 'where': None,
                                  'serves': serves, 'status': 'built', 'at': d.inv.at(name, k.get('line'))})
    for c in tab.cols.values():
        if c.get('unique') and c['status'] == 'built':
            add_index(tab, have, {'name': f"{name}_{c['name']}_key", 'columns': [c['name']], 'unique': True, 'where': None,
                                  'serves': serves, 'status': 'built', 'at': c.get('at'), 'inline': True})


def _derive_rule_indexes(d, tab, have_status):
    have, new_status = have_status
    name, rows = tab.rec['name'], d.by_table.get(tab.rec['name'], [])
    for r in d.rules:
        ix = r.get('index')
        if ix and rows and ix['applies'] in APPLIES and applies_rule({**ix, 'name': ''}, rows, tab.rec['primary_key']):
            missing = [c for c in ix['columns'] if c not in tab.cols]
            if missing:
                raise BuildError('DS.R21', f"{r['id']} indexes {', '.join(missing)} on {name}, which {name} lacks")
            cols = list(ix['columns'])
            add_index(tab, have, {'name': f"{name}_{'_'.join(cols)}_key" if ix['unique'] else f"{name}_by_{'_'.join(cols)}",
                                  'columns': cols, 'unique': bool(ix['unique']), 'where': ix.get('where'),
                                  'serves': r['requirements'] or [r['id']], 'status': new_status, 'standard_rule': r['id']})


def _derive_spec_indexes(d, tab, have_status):
    have, new_status = have_status
    name, rows = tab.rec['name'], d.by_table.get(tab.rec['name'], [])
    for row in rows:
        for kind in ('unique', 'index'):
            for u in row.get(kind, []):
                missing = [c for c in u['columns'] if c not in tab.cols]
                if missing:
                    raise BuildError('DS.R21', f"the spec {kind} on {name} names {', '.join(missing)}, which {name} lacks")
                add_index(tab, have, {'name': f"{name}_{'_'.join(u['columns'])}_key" if kind == 'unique' else f"{name}_by_{'_'.join(u['columns'])}",
                                      'columns': list(u['columns']), 'unique': kind == 'unique', 'where': u.get('where'),
                                      'serves': [u['serves']], 'status': new_status, 'why': u.get('why'), 'standard_rule': None})


def derive_indexes(d, tab):
    name, have = tab.rec['name'], set()
    new_status = 'addition' if tab.rec['status'] == 'built' else 'proposed'
    built_rule = [r['id'] for r in d.rules if r['role'] == 'built_column']
    if tab.rec['status'] == 'built':
        _derive_built_indexes(d, tab, (have, built_rule))
    _derive_rule_indexes(d, tab, (have, new_status))
    _derive_spec_indexes(d, tab, (have, new_status))
    for fk in tab.rec['foreign_keys']:
        lead = fk['columns']
        covered = tab.rec['primary_key'][:len(lead)] == lead or any(i['columns'][:len(lead)] == lead for i in tab.rec['indexes'])
        if not covered:
            rule_id = d._role('fk_index', ('DS.R14', 'a foreign key index'))
            add_index(tab, have, {'name': f'{name}_by_{lead[-1]}', 'columns': list(lead), 'unique': False, 'where': None,
                                  'serves': _serves_of(d, tab, 'r') or _serves_of(d, tab, 'w') or d.rid[rule_id]['requirements'] or [rule_id],
                                  'status': new_status, 'standard_rule': rule_id})
