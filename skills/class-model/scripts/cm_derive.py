"""Derive a class model document from a spec and the five upstream copies."""
import collections
from dataclasses import dataclass
import re
from typing import Any

from cm_upstream import (
    BuildError, MODEL_SCHEMA, PII_RANK, REF, SC, SPEC_SCHEMA, UPSTREAM,
    de_sort, id_key, schema_errors, snake, uc_key, uc_sort,
)


@dataclass(frozen=True)
class BuildOptions:
    inv: Any = None
    stamp: str = ''


class _Deriver:
    def __init__(self, spec, up, opts):
        if spec.get('_schema') != SPEC_SCHEMA:
            raise BuildError('CM.S1', f'the spec _schema is not {SPEC_SCHEMA}')
        self.spec, self.up, self.inv, self.stamp = spec, up, opts.inv, opts.stamp
        self.classes = spec['classes']
        self.by_id = collections.OrderedDict((c['id'], c) for c in self.classes)
        self.taken = self._collect_taken()
        self.reads_takes = spec.get('reads_takes', {})
        self.ref_classes = self._validate_ref_classes()
        self.ops_spec = self._validate_ops_spec()
        self.hand = list(spec.get('associations', []))
        self.out_assocs, self.seen_assocs = [], set()
        self.kinds_of, self.auto = {}, collections.OrderedDict()

    def _built_table(self, owner, ref):
        if self.inv is None:
            raise BuildError('CM.R28', f'{owner} cites built code {ref}, and no built inventory was given')
        if ref not in self.inv.tables:
            raise BuildError('CM.R28', f'{owner} cites built table {ref}, which the inventory lacks')
        return ref

    def _built_column(self, owner, ref):
        if self.inv is None:
            raise BuildError('CM.R28', f'{owner} cites built code {ref}, and no built inventory was given')
        if not self.inv.has_column(ref):
            raise BuildError('CM.R28', f'{owner} cites built column {ref}, which the inventory lacks')
        return ref

    def _collect_taken(self):
        taken = collections.defaultdict(list)
        for c in self.classes:
            for r in c.get('records', []):
                self._take_record_flows(c, r, taken[c['id']])
        return taken

    def _take_record_flows(self, c, r, bucket):
        takes = c.get('takes', {}).get(r)
        gone = c.get('takes_except', {}).get(r, [])
        writers = self.up.writers.get(r, [])
        for f in list(gone) + list(takes or []):
            if f not in writers:
                raise BuildError('CM.R6', f"{c['id']} takes {f} for record {r}, but {f} does not write {r}")
        selected = takes if takes is not None else [f for f in writers if f not in gone]
        for f in selected:
            if f not in bucket:
                bucket.append(f)

    def _reader_flows(self, c):
        out = []
        for r in c.get('records', []):
            readers = self.up.readers.get(r, [])
            if r not in self.reads_takes:
                out += readers
                continue
            mine = self.reads_takes[r].get(c['id'])
            picked = readers if mine == 'all' else list(mine or [])
            for f in picked:
                if f not in readers:
                    raise BuildError('CM.R6', f"{c['id']} takes reader flow {f} for record {r}, but {f} does not read {r}")
            out += picked
        return de_sort(out)

    def _validate_ref_classes(self):
        ref_classes = dict(self.spec.get('ref_classes', {}))
        for name, cid in ref_classes.items():
            if cid not in self.by_id:
                raise BuildError('CM.R11', f'ref_classes sends ref<{name}> to {cid}, which is no class')
        return ref_classes

    def _whole_holders(self, r):
        return [i for i, c in self.by_id.items() if r in c.get('records', []) and r not in c.get('takes', {})]

    def _ref_class(self, r, where):
        if r in self.ref_classes:
            return self.ref_classes[r]
        holders = self._whole_holders(r)
        if len(holders) > 1 or (not holders and any(r in c.get('records', []) for c in self.classes)):
            raise BuildError(
                'CM.R11',
                f'ref<{r}> of {where} has no single class: '
                f'{", ".join(holders) or "only part takes"} hold record {r}, and ref_classes names none',
            )
        return holders[0] if holders else None

    def _validate_ops_spec(self):
        ops_spec = {g: e for g, e in self.spec.get('operations', {}).items() if not g.startswith('_')}
        for g, e in ops_spec.items():
            if g not in self.up.functions:
                raise BuildError('CM.R14', f'spec operations names {g}, which the decomposition lacks')
            if e.get('owner') not in self.by_id:
                raise BuildError('CM.R15', f"function {g} names owner {e.get('owner')}, which is no class")
            if not set(self.up.functions[g].get('flows', [])) & set(self.taken[e['owner']]):
                raise BuildError('CM.R15', f"function {g} names owner {e['owner']}, which takes none of its flows")
        return ops_spec

    def _add_assoc(self, a):
        key = (a['from'], a['to'], tuple(a.get('roles') or []))
        if key in self.seen_assocs:
            return
        self.seen_assocs.add(key)
        self.out_assocs.append({'id': f'AS.{len(self.out_assocs) + 1:02d}', **a})

    def _add_hand_assocs(self):
        for a in self.hand:
            for ref in a.get('built_columns', []):
                self._built_column(f"association {a['from']} to {a['to']}", ref)
            self._add_assoc({
                'from': a['from'], 'to': a['to'], 'from_mult': a['from_mult'], 'to_mult': a['to_mult'],
                'kind': a['kind'], 'roles': list(a.get('roles', [])), 'flows': list(a.get('flows', [])),
                'built_columns': list(a.get('built_columns', [])), 'use_cases': list(a.get('use_cases', [])),
                'source': a.get('source'), 'distinct_reason': a.get('distinct_reason'),
            })

    def _role_of(self, field):
        if field in self.spec.get('role_names', {}):
            return self.spec['role_names'][field]
        for end, plural in (('_ids', True), ('_refs', True), ('_id', False), ('_ref', False)):
            if field.endswith(end):
                return field[:-len(end)] + ('s' if plural else '')
        return field

    def _collect_refs(self, c, wflows):
        cid = c['id']
        if cid in self.spec.get('ref_skip_classes', []):
            return
        holds_whole = any(cid in self._whole_holders(r) for r in c.get('records', []))
        for f in wflows:
            sharing = [i for i in self.by_id if f in self.taken[i]]
            if len(sharing) > 1 and not holds_whole:
                continue
            self._collect_flow_refs(cid, f)

    def _collect_flow_refs(self, cid, f):
        for x in self.up.fields(f):
            m = REF.match(str(x.get('type', '')))
            if not m:
                continue
            to = self._ref_class(m.group(1), f"{f}#{x.get('name')}")
            if to is None or (to == cid and cid not in self.spec.get('self_ref_roles', {})):
                continue
            if any({h['from'], h['to']} == {cid, to} for h in self.hand):
                continue
            self.auto.setdefault((cid, to), []).append((x.get('name'), f, bool(x.get('optional'))))

    def _add_inferred_assocs(self):
        for (frm, to), refs in self.auto.items():
            per_flow = collections.Counter(r[1] for r in refs)
            many = any(k > 1 for k in per_flow.values()) or any(r[0].endswith(('_ids', '_refs')) for r in refs)
            roles = sorted({self._role_of(r[0]) for r in refs}, key=lambda r: (len(r), r))
            if frm == to:
                roles, many = [self.spec['self_ref_roles'][frm]], False
            optional = any(o.get('from') == frm and o.get('to') == to for o in self.spec.get('optional_refs', []))
            partial = bool(self.by_id[frm].get('content_from_payloads')) and bool(set(self.taken[frm]) - set(per_flow))
            to_mult = '*' if many else ('0..1' if optional or all(r[2] for r in refs) or partial else '1')
            flows = sorted({f'{r[1]}#{r[0]}' for r in refs}, key=id_key)
            ucs = uc_sort({uc_key(u) for r in refs for u in self.up.flows[r[1]]['_notes'].get('use_cases', []) or []} - {None})
            self._add_assoc({
                'from': frm, 'to': to, 'from_mult': '*', 'to_mult': to_mult, 'kind': 'association',
                'roles': roles, 'flows': flows, 'built_columns': [],
                'use_cases': [self.up.uc_id(u) for u in ucs], 'source': None, 'distinct_reason': None,
            })

    def _build_one_attr(self, meta, k, a):
        cid, num, wflows, fields_by_flow = meta
        names = [a['n']] + list(a.get('alias', []))
        de_ids = [f for f in wflows if any(n in fields_by_flow[f] for n in names)]
        built = self._built_column(f"{cid}.{a['n']}", a['built']) if a.get('built') else None
        flow_pii = sorted(
            {self.up.flows[f]['pii_class'] for f in de_ids if self.up.flows[f].get('pii_class')},
            key=lambda p: (PII_RANK.get(p, 9), p),
        )
        pii = a['pii'] if 'pii' in a else (flow_pii[-1] if flow_pii else None)
        return {
            'id': a.get('id') or f'AT.{num}.{k:02d}', 'name': a['n'], 'domain_type': a['t'],
            'multiplicity': a.get('mult') or ('1' if a.get('req') else '0..1'),
            'required': bool(a.get('req')), 'derived': bool(a.get('derived')), 'de_ids': de_ids,
            'pii_class': pii, 'built_column': built, 'rule': a.get('rule'), 'source': a.get('source'),
            'estimate': [] if pii is not None else ['pii_class'],
        }

    def _build_attrs(self, c, wflows):
        cid = c['id']
        num = '.'.join(re.findall(r'\d+', cid)) or cid
        fields_by_flow = {f: {x.get('name') for x in self.up.fields(f)} for f in wflows}
        meta = (cid, num, wflows, fields_by_flow)
        return [self._build_one_attr(meta, k, a) for k, a in enumerate(c.get('attrs', []), 1)]

    def _build_content_kinds(self, c, wflows):
        if not c.get('content_from_payloads'):
            return []
        cid = c['id']
        self.kinds_of[cid] = collections.OrderedDict()
        content = []
        for f in wflows:
            shape = self.up.flows[f].get('payload_shape') or {}
            kind = self.spec.get('content_kind_by_flow', {}).get(f) or snake(shape.get('name', f))
            self.kinds_of[cid].setdefault(kind, []).append(f)
            content.append({
                'kind': kind, 'from_flow': f, 'value_object': shape.get('name'),
                'fields': [{'name': x.get('name'), 'type': x.get('type'), 'optional': bool(x.get('optional'))}
                           for x in self.up.fields(f)],
            })
        return content

    def _pick_behavior(self, common):
        cands = [b for u in common for b in self.up.behaviors_by_uc.get(u, [])]
        both = [b for b in cands if b.get('preconditions') and b.get('postconditions')]
        either = [b for b in cands if b.get('preconditions') or b.get('postconditions')]
        return (both or either or [None])[0]

    def _build_one_op(self, meta, g, writes_for_g):
        cid, num, idx, rflows = meta
        fn = self.up.functions[g]
        fn_flows = list(fn.get('flows', []) or [])
        f_ucs = {uc_key(u) for u in fn.get('use_cases', []) or []} - {None}
        d_ucs = {uc_key(u) for d in writes_for_g for u in self.up.flows[d]['_notes'].get('use_cases', []) or []} - {None}
        common = uc_sort(f_ucs & d_ucs) or uc_sort(f_ucs)
        b = self._pick_behavior(common)
        pre = b['preconditions'][0].get('clause') if b and b.get('preconditions') else None
        post = b['postconditions'][0].get('clause') if b and b.get('postconditions') else None
        others = [
            {'class': i, 'writes': de_sort(d for d in fn_flows if d in self.taken[i])}
            for i in self.by_id if i != cid and set(fn_flows) & set(self.taken[i])
        ]
        return {
            'id': f'OP.{num}.{idx:02d}', 'name': self.ops_spec[g]['name'], 'function': g,
            'function_name': fn.get('name'), 'writes': de_sort(writes_for_g), 'other_classes': others,
            'reads': de_sort(d for d in fn_flows if d in rflows), 'use_cases': [self.up.uc_id(u) for u in common],
            'precondition': pre, 'postcondition': post, 'behavior': (b.get('id') or b['uc_id']) if b else None,
            'estimate': [k for k, v in (('precondition', pre), ('postcondition', post)) if v is None],
        }

    def _build_ops(self, c, wflows, rflows):
        cid = c['id']
        num = '.'.join(re.findall(r'\d+', cid)) or cid
        by_fn, open_flows = collections.defaultdict(list), []
        for f in wflows:
            if not self.up.fn_by_flow.get(f):
                open_flows.append(f)
            for g in self.up.fn_by_flow.get(f, []):
                by_fn[g].append(f)
        owned = sorted((g for g in by_fn if self.ops_spec.get(g, {}).get('owner') == cid), key=id_key)
        ops = [self._build_one_op((cid, num, idx, rflows), g, by_fn[g]) for idx, g in enumerate(owned, 1)]
        return ops, sorted(by_fn, key=id_key), open_flows

    def _class_status(self, c, attrs, tables):
        if not tables:
            return 'proposed'
        whole = all(a['built_column'] for a in attrs if a['required'])
        return 'built' if whole and not c.get('design_gap') else 'partly built'

    def _build_class(self, c):
        cid = c['id']
        wflows, rflows = de_sort(self.taken[cid]), self._reader_flows(c)
        flow_ucs = uc_sort(
            {uc_key(u) for f in wflows + rflows for u in self.up.flows[f]['_notes'].get('use_cases', []) or []} - {None}
        )
        attrs = self._build_attrs(c, wflows)
        content = self._build_content_kinds(c, wflows)
        self._collect_refs(c, wflows)
        ops, fn_ids, open_flows = self._build_ops(c, wflows, rflows)
        tables = [self._built_table(cid, t) for t in c.get('built', [])]
        return {
            'id': cid, 'name': c['name'], 'name_source': c.get('name_source'), 'definition': c.get('definition'),
            'kind': c.get('kind'), 'identity': c.get('identity'), 'lifecycle': c.get('lifecycle'),
            'status': self._class_status(c, attrs, tables), 'built_tables': tables, 'records': list(c.get('records', [])),
            'use_cases': [self.up.uc_id(u) for u in flow_ucs], 'flows': {'writes': wflows, 'reads': rflows},
            'functions': fn_ids, 'attributes': attrs, 'content_kinds': content,
            'operations': ops, 'open_writer_flows': open_flows, 'design_gap': c.get('design_gap'),
        }

    def _build_enums(self, out_classes):
        enums = []
        for e in self.spec.get('enums', []):
            if e.get('values') == 'derived':
                src = e.get('derived_from')
                if src not in self.kinds_of:
                    raise BuildError('CM.R13', f"enum {e['id']} is derived from {src}, which holds no content kinds")
                values = sorted(self.kinds_of[src])
                flows = de_sort(f for fl in self.kinds_of[src].values() for f in fl)
            else:
                values, flows = list(e.get('values') or []), list(e.get('flows', []))
            users = [c['id'] for c in out_classes if any(a['domain_type'] == f"Enum:{e['id']}" for a in c['attributes'])]
            owner = e.get('owner') or (users[0] if len(users) == 1 else None)
            if owner is None and len(users) > 1:
                raise BuildError('CM.R13', f"enum {e['id']} is used by {', '.join(users)}, and the spec names no owner")
            built = self._built_column(f"enum {e['id']}", e['built_column']) if e.get('built_column') else None
            enums.append({
                'id': e['id'], 'owner': owner, 'values': values, 'flows': flows,
                'built_column': built, 'source': e.get('source'),
            })
        return enums

    def _build_vos(self, out_classes):
        vos = []
        for v in self.spec.get('value_objects', []):
            built = self._built_column(f"value object {v['name']}", v['built_column']) if v.get('built_column') else None
            vos.append({
                'id': f'VO.{len(vos) + 1:02d}', 'name': v['name'], 'owner': v.get('owner'),
                'fields': list(v.get('fields', [])), 'flows': list(v.get('flows', [])),
                'built_column': built, 'open': v.get('open'), 'rule': v.get('rule'),
            })
        self._append_attr_vos(out_classes, vos)
        self._append_content_vos(out_classes, vos)
        return vos

    def _append_attr_vos(self, out_classes, vos):
        for c in out_classes:
            for a in c['attributes']:
                name = a['domain_type'][3:] if a['domain_type'].startswith('VO:') else None
                if name and not any(v['name'] == name for v in vos):
                    vos.append({
                        'id': f'VO.{len(vos) + 1:02d}', 'name': name, 'owner': c['id'], 'fields': [],
                        'flows': list(a['de_ids']), 'built_column': a['built_column'],
                        'open': 'Its fields are not designed yet.', 'rule': None,
                    })

    def _append_content_vos(self, out_classes, vos):
        for c in out_classes:
            for k in c['content_kinds']:
                if not any(v['name'] == k['kind'] + ' content' for v in vos):
                    vos.append({
                        'id': f'VO.{len(vos) + 1:02d}', 'name': k['kind'] + ' content', 'owner': c['id'],
                        'fields': [x['name'] for x in k['fields']], 'flows': [k['from_flow']],
                        'built_column': None, 'open': None, 'rule': None,
                    })

    def _build_naming(self):
        naming = []
        for n, r in enumerate(self.spec.get('naming_rules', []), 1):
            r = {'rule': r} if isinstance(r, str) else r
            nid = r.get('id') or f'NR.{n:02d}'
            cites = {k: list(r.get(k, [])) for k in ('flows', 'use_cases', 'built_columns')}
            for ref in cites['built_columns']:
                self._built_column(f'naming rule {nid}', ref)
            naming.append({
                'id': nid, 'rule': r['rule'], **cites, 'source': r.get('source'),
                'estimate': [] if any(cites.values()) else ['cite'],
            })
        return naming

    def _build_words(self):
        return [
            {'id': w.get('id') or f'WD.{n:02d}', 'word': w['word'], 'meaning': w.get('meaning'),
             'rejected_meanings': list(w.get('rejected_meanings', [])), 'basis': w.get('basis'),
             'use_cases': list(w.get('use_cases', [])), 'flows': list(w.get('flows', []))}
            for n, w in enumerate(self.spec.get('vocabulary', []), 1)
        ]

    def build(self):
        self._add_hand_assocs()
        out_classes = [self._build_class(c) for c in self.classes]
        self._add_inferred_assocs()
        model = {
            '_schema': MODEL_SCHEMA, 'produced_by': 'skills/class-model/scripts/class_model.py build',
            'produced_at': self.stamp, 'requested_by': self.spec.get('requested_by'),
            'spec_sha256': SC.sha256_canonical(self.spec), 'upstream': {s: self.up.pin(s) for s in UPSTREAM},
            'built_inventory': {'sha256': SC.sha256_canonical(self.inv.doc), 'head': self.inv.head} if self.inv else None,
            'domain_types': list(self.spec.get('domain_types', [])), 'ref_classes': self.ref_classes,
            'classes': out_classes, 'associations': self.out_assocs, 'enums': self._build_enums(out_classes),
            'value_objects': self._build_vos(out_classes), 'vocabulary': self._build_words(), 'naming_rules': self._build_naming(),
        }
        errors = schema_errors(model)
        if errors:
            raise BuildError('CM.S1', f'{errors[0][0]}: {errors[0][1]}')
        return model


def derive(spec, up, options=None):
    """The class model of the spec. Raises BuildError when the spec names something upstream does not hold."""
    opts = options if isinstance(options, BuildOptions) else BuildOptions()
    return _Deriver(spec, up, opts).build()
