"""Deterministic N² derivation, input validation, and legacy check rules."""
from __future__ import annotations

import collections
from dataclasses import dataclass
import datetime
import hashlib
import json
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / 'references/n2-chart.schema.json'
INPUTS = ('functions', 'flows', 'ffbd', 'decomposition')
_RANK_ORDER = (('low', 0), ('medium', 1), ('high', 2), ('critical', 3))
EQUALITY = (
    ('K1', ('subsystems',)),
    ('K2', ('interfaces', 'rejected_record_matches')),
    ('K3', ('external_interfaces', 'flow_ledger')),
    ('K4', ('arrow_ledger',)),
    ('K5', ('source_hashes', 'inputs_hash', 'schema_source_sha256', 'generator_sha256', 'renderer_style_sha256', 'provenance')),
    ('K6', ('fan_counts',)),
)


@dataclass(frozen=True)
class CheckBundle:
    """Inputs for evaluating legacy N² K1..K16 checks."""

    chart: dict
    expected: dict | None
    spec: dict
    data: dict


@dataclass(frozen=True)
class WalkSpec:
    """Inputs for auditing one named-path function walk."""

    path: dict
    ffbd: dict
    homes: dict
    closed: bool = False


Inputs = collections.namedtuple('Inputs', 'hand flows ffbd plane groups funcs native homes entries owner direct')


def read(path):
    return json.loads(Path(path).read_text())


def write(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def indexed(items, label):
    result = {x['id']: x for x in items}
    require(len(result) == len(items), f'Duplicate {label} id')
    return result


def fid(cid):
    require(cid.startswith('C') and all(x.isdigit() for x in cid[1:].split('.')), f'Invalid C id: {cid}')
    return 'F.' + cid[1:]


def sources(spec, base):
    paths = {k: (base / spec['inputs'][k]).resolve() for k in INPUTS}
    data = {k: read(p) for k, p in paths.items()}
    hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}
    return data, hashes


def _check_spec_and_schemas(spec, data, hashes):
    hand, flows, ffbd, plane = (data[k] for k in INPUTS)
    require(not spec.get('source_hashes') or spec['source_hashes'] == hashes,
            'Source snapshot changed. Review the upstream change before updating the spec hashes.')
    named_paths = spec['system_flows'] + spec['control_loops']
    indexed(named_paths, 'named path')
    require(all(p['id'] and p['name'] and isinstance(p['route'], list) and len(p['route']) >= 2 for p in named_paths),
            'Named paths need a name and at least two route entries')
    require(hand['_schema'] == 'prd.decomposition-functions.v1', 'Missing decomposition functions handoff')
    require(ffbd['_schema'] == 'module-3.ffbd.v1', 'Expected native module-3.ffbd.v1, not viewer defaults')
    require(flows['_schema'] == 'module-1.phase-2-5-data-flows.v1', 'Wrong data-flow schema')
    require(plane['_schema'] == 'module-3.decomposition-plane.v1', 'Wrong decomposition schema')
    require(not hand['cut_approved'] or bool(hand.get('cut_approval_quote')), 'Cut approval needs a verbatim quote')
    return hand, flows, ffbd, plane


def _index_hierarchy(hand, ffbd, plane):
    groups = {fid(k): v for k, v in indexed(hand['groups'], 'group').items()}
    funcs = {fid(k): v for k, v in indexed(hand['functions'], 'function').items()}
    native = indexed(ffbd['functions'], 'FFBD function')
    require(set(native) == set(groups) | set(funcs), 'Handoff and FFBD function sets differ, including isolated functions')
    require(len(groups) >= 2, 'N² requires at least two groups')
    homes = {k: fid(v['group']) for k, v in funcs.items()}
    require(set(homes.values()) <= set(groups), 'Function has unknown group')
    for k, v in {**groups, **funcs}.items():
        require(native[k]['name'] == v['name'], f'Name drift at {k}')
        require(bool(native[k].get('delves_to')) == (k in groups), f'FFBD hierarchy drift at {k}')
    require({x['cluster_id'] for x in plane['level_1_clusters']} == {x['id'] for x in groups.values()}, 'Plane groups differ')
    for cluster in plane['level_1_clusters']:
        actual = {x.split(' ', 1)[0] for x in cluster['entities']}
        expected = {x['id'] for x in funcs.values() if x['group'] == cluster['cluster_id']}
        require(actual == expected, f'Plane membership drift at {cluster["cluster_id"]}')
    return groups, funcs, native, homes


def _index_direct_flows(hand, owner, hier):
    funcs, native = hier
    direct = {x['flow']: x for x in hand.get('direct_flows', [])}
    require(len(direct) == len(hand.get('direct_flows', [])), 'Duplicate direct-flow declaration')
    for flow, d in direct.items():
        a, b = fid(d['from']), fid(d['to'])
        require(flow in owner and a in funcs and b in funcs, f'Unknown direct-flow reference: {flow}')
        require(owner[flow] in (a, b), f'Direct flow owner is not an endpoint: {flow}')
        require(flow in {r['ref'] for r in native[a]['outputs']} and flow in {r['ref'] for r in native[b]['inputs']},
                f'Direct flow absent from FFBD ports: {flow}')
    return direct


def _index_flows_and_direct(hand, flows, hier):
    funcs, native = hier
    entries = indexed(flows['entries'], 'flow')
    owners = collections.defaultdict(list)
    for k, f in funcs.items():
        for flow in f['flows']:
            owners[flow].append(k)
    require(set(owners) == set(entries) and all(len(v) == 1 for v in owners.values()), 'Every flow needs exactly one owner')
    owner = {k: v[0] for k, v in owners.items()}
    for f in funcs:
        ids = {r['ref'] for side in ('inputs', 'outputs') for r in native[f][side] if r['kind'] == 'data_flow'}
        require(ids <= set(entries), f'Unknown FFBD flow at {f}')
        require(set(funcs[f]['flows']) <= ids, f'FFBD omits owned flow at {f}')
    return entries, owner, _index_direct_flows(hand, owner, hier)


def index_inputs(spec, data, hashes):
    """Validate the four inputs against each other and the spec, and index them by id."""
    hand, flows, ffbd, plane = _check_spec_and_schemas(spec, data, hashes)
    groups, funcs, native, homes = _index_hierarchy(hand, ffbd, plane)
    entries, owner, direct = _index_flows_and_direct(hand, flows, (funcs, native))
    return Inputs(hand, flows, ffbd, plane, groups, funcs, native, homes, entries, owner, direct)


def _external_entry(inp, key_ends, next_idx):
    key, ends = key_ends
    e, f = inp.entries[key], inp.owner[key]
    require(len(ends) == 1, f'External-to-external flow has no internal endpoint: {key}')
    require(ends[0] in inp.flows['externals'], f'Unknown external actor: {ends[0]}')
    direction = 'inbound' if e['source'] == ends[0] else 'outbound'
    side = 'inputs' if direction == 'inbound' else 'outputs'
    endpoints = [fn for fn in inp.funcs if key in {r['ref'] for r in inp.native[fn][side] if r['kind'] == 'data_flow'}]
    endpoint = endpoints[0] if len(endpoints) == 1 else f
    actor, home = inp.flows['externals'][ends[0]], inp.homes[endpoint]
    row = {'id': f'EXT-{next_idx:02d}', 'subsystem': home, 'external_actor': actor,
           'direction': direction, 'from': actor if direction == 'inbound' else home,
           'to': home if direction == 'inbound' else actor, 'name': e['name'], 'function': endpoint, 'decomposition_owner': f,
           'criticality': e['criticality'], 'payload_shape': e.get('payload_shape'),
           'data': e['description'], 'protocol': 'Transport not specified.', 'source_flow_id': key, 'source_actor_id': ends[0]}
    notes = ([f'{key}: external {side} endpoint is not unique: {endpoints}'] if len(endpoints) != 1 else [])
    if key in inp.direct:
        notes.append(f'{key}: direct assignment conflicts with the source external boundary')
    return row, notes


def _classify_flow(inp, key, state):
    cells, external, conflicts = state
    e = inp.entries[key]
    prefix = inp.hand.get('flow_rules', {}).get('external_prefix', 'EXT')
    ends = [x for x in (e['source'], e['sink']) if x.startswith(prefix)]
    if ends:
        row, notes = _external_entry(inp, (key, ends), len(external) + 1)
        external.append(row)
        conflicts.extend(notes)
        return 'external'
    if key in inp.direct:
        a, b = fid(inp.direct[key]['from']), fid(inp.direct[key]['to'])
        if inp.homes[a] != inp.homes[b]:
            cells[inp.homes[a], inp.homes[b]]['direct'].append({'id': key, 'name': e['name'], 'from_function': a, 'to_function': b})
            return 'cross_group_direct'
        return 'within_group_direct'
    return 'within_function_or_platform_record'


def _collect_flows(inp, cells):
    external, ledger, conflicts = [], [], []
    writers, readers = collections.defaultdict(list), collections.defaultdict(list)
    for key, e in inp.entries.items():
        note = json.loads(e['notes']) if isinstance(e['notes'], str) else e['notes']
        require(all(isinstance(note.get(k), list) and all(isinstance(r, str) for r in note[k]) for k in ('reads', 'writes')),
                f'Invalid record notes: {key}')
        f = inp.owner[key]
        for rec in dict.fromkeys(note['writes']):
            writers[rec].append((f, key))
        for rec in dict.fromkeys(note['reads']):
            readers[rec].append((f, key))
        classification = _classify_flow(inp, key, (cells, external, conflicts))
        ledger.append({'id': key, 'owner': f, 'owner_role': 'decomposition assignment, not necessarily the sender',
                       'classification': classification, 'source': e['source'], 'sink': e['sink'],
                       'reads': note['reads'], 'writes': note['writes']})
    return external, ledger, conflicts, writers, readers


def _match_one_record(inp, record_io, exclusions):
    record, w_list, r_list = record_io
    pairs, rejected = collections.defaultdict(list), []
    for a, ae in w_list:
        for b, be in r_list:
            if inp.homes[a] == inp.homes[b]:
                continue
            exclusion = exclusions.get((record, ae, be))
            if exclusion:
                require(bool(exclusion['reason']), 'Record exclusion needs source reasoning')
                rejected.append({**exclusion, 'from': inp.homes[a], 'to': inp.homes[b]})
            else:
                pairs[inp.homes[a], inp.homes[b]].append({'writer': a, 'reader': b, 'flow_ids': [ae, be]})
    return pairs, rejected


def _match_records(spec, inp, state):
    cells, writers, readers = state
    exclusions = {(x['record'], x['writer_flow'], x['reader_flow']): x for x in spec.get('excluded_record_matches', [])}
    require(len(exclusions) == len(spec.get('excluded_record_matches', [])), 'Duplicate record exclusion')
    rejected = []
    for record in sorted(writers.keys() & readers.keys()):
        pairs, rej = _match_one_record(inp, (record, writers[record], readers[record]), exclusions)
        rejected.extend(rej)
        for pair, ev in pairs.items():
            cells[pair]['records'].append({'record': record, 'evidence': ev,
                                           'status': 'candidate, matching record names do not prove matching payloads'})
    require(len(rejected) == len(exclusions), 'Record exclusion does not match a current writer-reader pair')
    return rejected


def _build_ffbd_graph(inp):
    gates = indexed(inp.ffbd['logic_gates'], 'gate')
    gate_nodes = {node: g for k, g in gates.items() for node in (k, k + '.close')}
    opened = {k + '.open': k for k in gates}
    require(not set(gate_nodes) & set(inp.native), 'Gate and function ids collide')
    adj, arrows = collections.defaultdict(list), []
    for n, a in enumerate(inp.ffbd['arrows'], 1):
        source, sink = opened.get(a['from'], a['from']), opened.get(a['to'], a['to'])
        require(source in inp.native or source in gate_nodes, f'Unknown arrow source: {a}')
        require(sink in inp.native or sink in gate_nodes, f'Unknown arrow sink: {a}')
        key = f'A{n:03d}'
        adj[source].append((sink, key, a.get('label', '')))
        kind = 'gate_link' if source in gate_nodes or sink in gate_nodes else 'function_link'
        arrows.append({'id': key, **a, 'from': source, 'to': sink, 'classification': kind, 'path_refs': []})
    return gate_nodes, adj, arrows


def _record_control_hit(inp, hit, state):
    start, end, path, words, visited = hit
    cells, arrows, gate_nodes = state
    a, b = inp.homes.get(start, start), inp.homes.get(end, end)
    for arrow in path:
        arrows[int(arrow[1:]) - 1]['path_refs'].append([start, end])
    if a != b:
        conds = list(dict.fromkeys(
            gate_nodes[g].get('guard') or gate_nodes[g].get('termination') or gate_nodes[g].get('purpose', '')
            for g in visited
        ))
        cells[a, b]['control'].append({
            'from_function': start, 'to_function': end, 'arrow_ids': path, 'labels': words,
            'level': 'leaf' if start in inp.funcs and end in inp.funcs else 'summary', 'gate_conditions': conds,
        })


def _trace_control(inp, cells):
    gate_nodes, adj, arrows = _build_ffbd_graph(inp)
    for start in inp.native:
        todo = [(start, [], [], [])]
        while todo:
            node, aids, labels, visited = todo.pop()
            for end, aid, label in adj[node]:
                path, words = aids + [aid], labels + ([label] if label else [])
                if end in inp.native:
                    _record_control_hit(inp, (start, end, path, words, visited), (cells, arrows, gate_nodes))
                elif end not in visited:
                    todo.append((end, path, words, visited + [end]))
    return adj, arrows


def _build_interfaces(inp, cells):
    rank = dict(_RANK_ORDER)
    interfaces = []
    for n, ((a, b), ev) in enumerate(sorted(cells.items()), 1):
        names = list(dict.fromkeys([x['name'] for x in ev['direct']] + [lbl for x in ev['control'] for lbl in x['labels']]
                                   + [x['record'] for x in ev['records']]))
        refs = sorted({x['id'] for x in ev['direct']} | {r for x in ev['records'] for e in x['evidence'] for r in e['flow_ids']})
        require(all(inp.entries[r]['criticality'] in rank for r in refs), 'Unknown flow criticality')
        functions = sorted({f for x in ev['direct'] + ev['control'] for f in (x['from_function'], x['to_function'])}
                           | {f for x in ev['records'] for e in x['evidence'] for f in (e['writer'], e['reader'])})
        kind = 'direct' if ev['direct'] else 'control' if ev['control'] else 'candidate'
        direct_refs = [x['id'] for x in ev['direct']]
        interfaces.append({
            'id': f'IF-{n:02d}', 'from': a, 'to': b, 'name': names[0] if names else 'Control transfer',
            'data': ' | '.join(names) or 'Control transfer', 'protocol': 'Functional exchange. Transport not specified.',
            'criticality': max([inp.entries[r]['criticality'] for r in direct_refs] or ['medium'], key=rank.get),
            'criticality_basis': {'status': 'source_flow_maximum' if direct_refs else 'unassessed_placeholder', 'source_flow_ids': direct_refs},
            'candidate_criticality_max': max([inp.entries[r]['criticality'] for r in refs] or ['medium'], key=rank.get) if ev['records'] else None,
            'driven_by_ec': [], 'driven_by_function': functions, 'source_flow_ids': refs, 'evidence_kind': kind, **ev,
        })
    return interfaces


def _finalize_ledgers_and_fan(inp, interfaces, state):
    external, ledger, arrows, adj = state
    for e in ledger:
        e['direct_cells'] = [i['id'] for i in interfaces if any(d['id'] == e['id'] for d in i['direct'])]
        e['candidate_cells'] = [i['id'] for i in interfaces if any(e['id'] in p['flow_ids'] for r in i['records'] for p in r['evidence'])]
        e['boundary_rows'] = [x['id'] for x in external if x['source_flow_id'] == e['id']]
        if e['classification'] == 'within_function_or_platform_record':
            e['classification'] = 'record_candidate_only' if e['candidate_cells'] else 'unresolved_placement'
    for a in arrows:
        a['cells'] = [i['id'] for i in interfaces if any(a['id'] in c['arrow_ids'] for c in i['control'])]
        boundary = not any(x['to'] == a['from'] for x in arrows) or not adj[a['to']]
        a['placement'] = 'cell' if a['cells'] else 'within_group' if a['path_refs'] else 'diagram_entry_exit' if boundary else 'gate_boundary_unresolved'
    confirmed = [x for x in interfaces if x['evidence_kind'] != 'candidate']
    thresh = (len(inp.groups) - 1) / 2
    return [{
        'id': g, 'in': len({x['from'] for x in confirmed if x['to'] == g}), 'out': len({x['to'] for x in confirmed if x['from'] == g}),
        'hub': max(len({x['from'] for x in confirmed if x['to'] == g}), len({x['to'] for x in confirmed if x['from'] == g})) >= thresh,
        'including_candidates_in': len({x['from'] for x in interfaces if x['to'] == g}),
        'including_candidates_out': len({x['to'] for x in interfaces if x['from'] == g}),
        'including_candidates_hub': max(len({x['from'] for x in interfaces if x['to'] == g}), len({x['to'] for x in interfaces if x['from'] == g})) >= thresh,
    } for g in inp.groups]


def _named_paths(spec, inp, lookup_key):
    lookup, key = lookup_key
    return [{**p, 'hops': [lookup.get((a, b), f'MISSING:{a}->{b}') for a, b in zip(p['route'], p['route'][1:])],
             'function_walk': audit_walk(WalkSpec(p, inp.ffbd, inp.homes, key == 'control_loops'))} for p in spec[key]]


def _chart_header(spec, inp, hashes):
    entry_script = Path(__file__).with_name('n2.py')
    return {
        '_schema': 'n2_chart.v1', 'project_id': spec['project_id'], 'project_name': inp.hand['system_name'],
        'synthesized_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'inputs_hash': hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(), 'source_hashes': hashes,
        'schema_source_sha256': hashlib.sha256(SCHEMA.read_bytes()).hexdigest(),
        'generator_sha256': hashlib.sha256(entry_script.read_bytes()).hexdigest(),
        'renderer_style_sha256': hashlib.sha256((SCHEMA.parent / 'report.css').read_bytes()).hexdigest(),
        'provenance': {'ffbd_sha': hashes['ffbd'], 'data_flows_sha': hashes['flows'], 'form_function_sha': None, 'qfd_sha': None,
                       'kb_context_hash': None, 'model': 'deterministic PRD N2 builder', 'finish_reason': 'complete',
                       'inputs': ['Functional operational model only. QFD, transport and endpoint targets not supplied.']},
        'interface_type': 'operational',
        'subsystems': [{'id': g, 'name': v['name'], 'description': v['name'] + ' functional group',
                        'category': 'platform', 'implements': [g] + [f for f in inp.funcs if inp.homes[f] == g]}
                       for g, v in inp.groups.items()],
    }


def derive(spec, data, hashes):
    inp = index_inputs(spec, data, hashes)
    cells = collections.defaultdict(lambda: {'direct': [], 'control': [], 'records': []})
    external, ledger, conflicts, writers, readers = _collect_flows(inp, cells)
    rejected = _match_records(spec, inp, (cells, writers, readers))
    adj, arrows = _trace_control(inp, cells)
    interfaces = _build_interfaces(inp, cells)
    fan = _finalize_ledgers_and_fan(inp, interfaces, (external, ledger, arrows, adj))
    lookup = {(x['from'], x['to']): x['id'] for x in interfaces}
    return {
        **_chart_header(spec, inp, hashes),
        'interfaces': interfaces, 'external_interfaces': external,
        'system_flows': _named_paths(spec, inp, (lookup, 'system_flows')),
        'control_loops': _named_paths(spec, inp, (lookup, 'control_loops')),
        'fan_counts': fan, 'flow_ledger': ledger, 'arrow_ledger': arrows, 'source_conflicts': conflicts,
        'rejected_record_matches': rejected, 'open_points': spec['open_points'],
    }


def _walk_group_route(nodes, homes):
    route = []
    for node in nodes:
        if node in homes and (not route or route[-1] != homes[node]):
            route.append(homes[node])
    return route


def audit_walk(walk: WalkSpec):
    gates = {g['id']: g for g in walk.ffbd['logic_gates']}
    opened = {k + '.open': k for k in gates}
    by_id = {f'A{n:03d}': {**a, 'from': opened.get(a['from'], a['from']), 'to': opened.get(a['to'], a['to'])}
             for n, a in enumerate(walk.ffbd['arrows'], 1)}
    ids = walk.path.get('witness_arrows', [])
    result = {'status': 'GAP', 'scope': 'Structural function walk only. Guard feasibility and AND synchronization are not proved.', 'arrow_ids': ids}
    if not ids or any(x not in by_id for x in ids):
        return {**result, 'reason': 'Missing or unknown witness arrows'}
    chain = [by_id[x] for x in ids]
    nodes = [chain[0]['from']] + [a['to'] for a in chain]
    route, fn_ids = _walk_group_route(nodes, walk.homes), {f['id'] for f in walk.ffbd['functions']}
    valid = (all(a['to'] == b['from'] for a, b in zip(chain, chain[1:]))
             and nodes[0] in walk.homes and nodes[-1] in walk.homes and route == walk.path['route']
             and all(node in walk.homes or node not in fn_ids for node in nodes)
             and (not walk.closed or nodes[0] == nodes[-1]))
    branches = [{'arrow': key, 'gate': a['from'], 'branch': a.get('label', ''),
                 'condition': gates[a['from']].get('guard') or gates[a['from']].get('termination')}
                for key, a in zip(ids, chain) if a['from'] in gates]
    return {**result, 'status': 'PASS' if valid else 'FAIL', 'nodes': nodes, 'group_route': route, 'branches': branches}


def has_cycle(arrows):
    after = {}
    for a in arrows:
        after.setdefault(a['from'], []).append(a['to'])
    done, open_ = set(), set()

    def visit(node):
        if node in open_:
            return True
        if node in done:
            return False
        open_.add(node)
        found = any(visit(n) for n in after.get(node, []))
        open_.discard(node)
        done.add(node)
        return found

    return any(visit(n) for n in list(after))


def same(fields):
    def unit(bundle: CheckBundle):
        return all(bundle.chart.get(f) == bundle.expected[f] for f in fields), 'Source-derived equality: ' + ', '.join(fields)
    return unit


def path_problems(chart):
    by_id = indexed(chart['interfaces'], 'chart interface')
    problems = []
    for key in ('system_flows', 'control_loops'):
        for p in chart[key]:
            chain = [by_id[h] for h in p['hops'] if h in by_id]
            if not chain or len(chain) != len(p['hops']):
                problems.append(p['id'] + ': missing or unknown hops')
                continue
            checks = (
                (any(a['to'] != b['from'] for a, b in zip(chain, chain[1:])), ': disconnected hops'),
                (key == 'control_loops' and chain[-1]['to'] != chain[0]['from'], ': loop does not close'),
                (any(x['evidence_kind'] == 'candidate' for x in chain), ': candidate hop'),
                (any(not x['direct'] and not any(c['level'] == 'leaf' for c in x['control']) for x in chain), ': no leaf or direct evidence for a hop'),
                (p.get('route') != [chain[0]['from']] + [x['to'] for x in chain], ': route differs from hops'),
            )
            problems.extend(p['id'] + msg for bad, msg in checks if bad)
    return problems


def k7(bundle: CheckBundle):
    problems = path_problems(bundle.chart)
    return not problems and all(bundle.chart[k] == bundle.expected[k] for k in ('system_flows', 'control_loops')), problems


def k8(bundle: CheckBundle):
    return bool(bundle.chart['system_flows']), 'At least one named end-to-end system flow'


def k9(bundle: CheckBundle):
    cyclic = has_cycle(bundle.data['ffbd']['arrows'])
    return bool(bundle.chart['control_loops']) or (bool(bundle.spec.get('no_loops_reason')) and not cyclic), \
        {'loops': len(bundle.chart['control_loops']), 'no_loops_reason': bundle.spec.get('no_loops_reason'), 'ffbd_has_cycle': cyclic}


def k10(bundle: CheckBundle):
    hand, plane = bundle.data['functions'], bundle.data['decomposition']
    return hand['cut_approved'] and plane['plane_alignment_score'] >= .5 and plane['_phase_status'] != 'in_progress', \
        {'approved': hand['cut_approved'], 'quote': hand.get('cut_approval_quote'), 'score': plane['plane_alignment_score']}


def k11(bundle: CheckBundle):
    return not bundle.chart['source_conflicts'] and bundle.chart['source_conflicts'] == bundle.expected['source_conflicts'], bundle.expected['source_conflicts']


def k12(bundle: CheckBundle):
    candidates = [x['id'] for x in bundle.chart['interfaces'] if x['evidence_kind'] == 'candidate']
    return not candidates, {'candidate_only_cells': candidates}


def k13(bundle: CheckBundle):
    return not bundle.spec['open_points'] and bundle.chart['open_points'] == bundle.spec['open_points'], bundle.spec['open_points']


def k14(bundle: CheckBundle):
    walks = {p['id']: p['function_walk']['status'] for p in bundle.chart['system_flows'] + bundle.chart['control_loops']}
    return all(s == 'PASS' for s in walks.values()), walks


def k15(bundle: CheckBundle):
    unresolved = [x['id'] for x in bundle.chart['flow_ledger'] if x['classification'] == 'unresolved_placement']
    unresolved += [x['id'] for x in bundle.chart['arrow_ledger'] if x['placement'] == 'gate_boundary_unresolved']
    return not unresolved, {'unresolved_source_placement': unresolved}


def k16(bundle: CheckBundle):
    labels = {k: bundle.chart.get(k) for k in ('ready', 'status', 'project_id', 'project_name')}
    return labels['ready'] in (None, False) and labels['status'] in (None, 'provisional', 'data_checked') \
        and all(labels[k] == bundle.expected[k] for k in ('project_id', 'project_name')), labels


CHECKS = tuple((key, False, same(fields)) for key, fields in EQUALITY) + (
    ('K7', False, k7), ('K8', False, k8), ('K9', False, k9), ('K10', False, k10), ('K11', False, k11), ('K12', True, k12),
    ('K13', True, k13), ('K14', False, k14), ('K15', True, k15), ('K16', False, k16),
)


def _check_row(key, outcome_pair, status_gap):
    ok, detail = outcome_pair
    return {'id': key, 'status': 'PASS' if ok else 'GAP' if status_gap else 'FAIL', 'detail': detail}


def check(bundle: CheckBundle):
    checks = []
    try:
        import jsonschema
        errors = list(jsonschema.Draft7Validator(read(SCHEMA)).iter_errors(bundle.chart))
        checks.append(_check_row('S1', (not errors, [e.message for e in errors]), False))
    except Exception as error:
        checks.append(_check_row('S1', (False, f'jsonschema unavailable ({error}). Run the source Zod schema before claiming schema validity.'), True))
    for key, gap, unit in CHECKS:
        checks.append(_check_row(key, unit(bundle), gap))
    return {
        'verdict': 'PASS' if all(x['status'] == 'PASS' for x in checks) else 'ISSUES',
        'checks': checks,
        'counts': {k: len(bundle.chart[k]) for k in ('subsystems', 'interfaces', 'external_interfaces', 'flow_ledger', 'arrow_ledger', 'system_flows', 'control_loops')},
        'render_checks': 'UNVERIFIED: R1 browser screenshot and DOM, R2 every canvas frame, R3 saved-file roundtrip',
    }
