#!/usr/bin/env python3
"""Build a functional N² from the PRD handoff. No model calls or upstream edits."""
import argparse
import collections
import datetime
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402

SCHEMA = Path(__file__).resolve().parents[1] / 'references/n2-chart.schema.json'
INPUTS = ('functions', 'flows', 'ffbd', 'decomposition')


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


Inputs = collections.namedtuple('Inputs', 'hand flows ffbd plane groups funcs native homes entries owner direct')


def index_inputs(spec, data, hashes):
    """Validate the four inputs against each other and the spec, and index them by id."""
    hand, flows, ffbd, plane = (data[k] for k in INPUTS)
    require(not spec.get('source_hashes') or spec['source_hashes'] == hashes, 'Source snapshot changed. Review the upstream change before updating the spec hashes.')
    named_paths = spec['system_flows'] + spec['control_loops']
    indexed(named_paths, 'named path')
    require(all(p['id'] and p['name'] and isinstance(p['route'], list) and len(p['route']) >= 2 for p in named_paths), 'Named paths need a name and at least two route entries')
    require(hand['_schema'] == 'prd.decomposition-functions.v1', 'Missing decomposition functions handoff')
    require(ffbd['_schema'] == 'module-3.ffbd.v1', 'Expected native module-3.ffbd.v1, not viewer defaults')
    require(flows['_schema'] == 'module-1.phase-2-5-data-flows.v1', 'Wrong data-flow schema')
    require(plane['_schema'] == 'module-3.decomposition-plane.v1', 'Wrong decomposition schema')
    require(not hand['cut_approved'] or bool(hand.get('cut_approval_quote')), 'Cut approval needs a verbatim quote')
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
    entries = indexed(flows['entries'], 'flow')
    owners = collections.defaultdict(list)
    for k, f in funcs.items():
        for flow in f['flows']:
            owners[flow].append(k)
    require(set(owners) == set(entries) and all(len(v) == 1 for v in owners.values()), 'Every flow needs exactly one owner')
    owner = {k: v[0] for k, v in owners.items()}
    refs = {f: {r['ref'] for side in ('inputs', 'outputs') for r in native[f][side] if r['kind'] == 'data_flow'} for f in funcs}
    for f, ids in refs.items():
        require(ids <= set(entries), f'Unknown FFBD flow at {f}')
        require(set(funcs[f]['flows']) <= ids, f'FFBD omits owned flow at {f}')
    direct = {x['flow']: x for x in hand.get('direct_flows', [])}
    require(len(direct) == len(hand.get('direct_flows', [])), 'Duplicate direct-flow declaration')
    for flow, d in direct.items():
        a, b = fid(d['from']), fid(d['to'])
        require(flow in owner and a in funcs and b in funcs, f'Unknown direct-flow reference: {flow}')
        require(owner[flow] in (a, b), f'Direct flow owner is not an endpoint: {flow}')
        require(flow in {r['ref'] for r in native[a]['outputs']} and flow in {r['ref'] for r in native[b]['inputs']}, f'Direct flow absent from FFBD ports: {flow}')
    return Inputs(hand, flows, ffbd, plane, groups, funcs, native, homes, entries, owner, direct)


def derive(spec, data, hashes):
    hand, flows, ffbd, plane, groups, funcs, native, homes, entries, owner, direct = index_inputs(spec, data, hashes)
    cells = collections.defaultdict(lambda: {'direct': [], 'control': [], 'records': []})
    external, ledger, conflicts = [], [], []
    writers, readers = collections.defaultdict(list), collections.defaultdict(list)
    prefix = hand.get('flow_rules', {}).get('external_prefix', 'EXT')
    for key, e in entries.items():
        note = json.loads(e['notes']) if isinstance(e['notes'], str) else e['notes']
        require(all(isinstance(note.get(k), list) and all(isinstance(r, str) for r in note[k]) for k in ('reads', 'writes')), f'Invalid record notes: {key}')
        f = owner[key]
        for record in dict.fromkeys(note['writes']):
            writers[record].append((f, key))
        for record in dict.fromkeys(note['reads']):
            readers[record].append((f, key))
        ends = [x for x in (e['source'], e['sink']) if x.startswith(prefix)]
        classification = 'within_function_or_platform_record'
        if ends:
            require(len(ends) == 1, f'External-to-external flow has no internal endpoint: {key}')
            require(ends[0] in flows['externals'], f'Unknown external actor: {ends[0]}')
            classification = 'external'
            direction = 'inbound' if e['source'] == ends[0] else 'outbound'
            side = 'inputs' if direction == 'inbound' else 'outputs'
            endpoints = [fn for fn in funcs if key in {r['ref'] for r in native[fn][side] if r['kind'] == 'data_flow'}]
            endpoint = endpoints[0] if len(endpoints) == 1 else f
            if len(endpoints) != 1:
                conflicts.append(f'{key}: external {side} endpoint is not unique: {endpoints}')
            actor, home = flows['externals'][ends[0]], homes[endpoint]
            external.append({'id': f'EXT-{len(external)+1:02d}', 'subsystem': home, 'external_actor': actor,
                             'direction': direction, 'from': actor if direction == 'inbound' else home,
                             'to': home if direction == 'inbound' else actor, 'name': e['name'], 'function': endpoint, 'decomposition_owner': f,
                             'criticality': e['criticality'], 'payload_shape': e.get('payload_shape'),
                             'data': e['description'], 'protocol': 'Transport not specified.', 'source_flow_id': key, 'source_actor_id': ends[0]})
            if key in direct:
                conflicts.append(f'{key}: direct assignment conflicts with the source external boundary')
        elif key in direct:
            a, b = fid(direct[key]['from']), fid(direct[key]['to'])
            classification = 'within_group_direct' if homes[a] == homes[b] else 'cross_group_direct'
            if homes[a] != homes[b]:
                cells[homes[a], homes[b]]['direct'].append({'id': key, 'name': e['name'], 'from_function': a, 'to_function': b})
        ledger.append({'id': key, 'owner': f, 'owner_role': 'decomposition assignment, not necessarily the sender',
                       'classification': classification, 'source': e['source'], 'sink': e['sink'], **{k: note[k] for k in ('reads', 'writes')}})
    exclusions = {(x['record'], x['writer_flow'], x['reader_flow']): x for x in spec.get('excluded_record_matches', [])}
    require(len(exclusions) == len(spec.get('excluded_record_matches', [])), 'Duplicate record exclusion')
    rejected = []
    for record in sorted(writers.keys() & readers.keys()):
        pairs = collections.defaultdict(list)
        for a, ae in writers[record]:
            for b, be in readers[record]:
                if homes[a] != homes[b]:
                    exclusion = exclusions.get((record, ae, be))
                    if exclusion:
                        require(bool(exclusion['reason']), 'Record exclusion needs source reasoning')
                        rejected.append({**exclusion, 'from': homes[a], 'to': homes[b]})
                        continue
                    pairs[homes[a], homes[b]].append({'writer': a, 'reader': b, 'flow_ids': [ae, be]})
        for pair, evidence in pairs.items():
            cells[pair]['records'].append({'record': record, 'evidence': evidence, 'status': 'candidate, matching record names do not prove matching payloads'})
    require(len(rejected) == len(exclusions), 'Record exclusion does not match a current writer-reader pair')
    gates = indexed(ffbd['logic_gates'], 'gate')
    gate_nodes = {node: g for k, g in gates.items() for node in (k, k + '.close')}
    opened = {k + '.open': k for k in gates}
    require(not set(gate_nodes) & set(native), 'Gate and function ids collide')
    adj, arrows = collections.defaultdict(list), []
    for n, a in enumerate(ffbd['arrows'], 1):
        source, sink = opened.get(a['from'], a['from']), opened.get(a['to'], a['to'])
        require(source in native or source in gate_nodes, f'Unknown arrow source: {a}')
        require(sink in native or sink in gate_nodes, f'Unknown arrow sink: {a}')
        key = f'A{n:03d}'
        adj[source].append((sink, key, a.get('label', '')))
        kind = 'gate_link' if source in gate_nodes or sink in gate_nodes else 'function_link'
        arrows.append({'id': key, **a, 'from': source, 'to': sink, 'classification': kind, 'path_refs': []})
    # Both hierarchy levels retain evidence. Summary-only paths never prove a leaf-level execution route.
    for start in native:
        todo = [(start, [], [], [])]
        while todo:
            node, aids, labels, visited = todo.pop()
            for end, aid, label in adj[node]:
                path, words = aids + [aid], labels + ([label] if label else [])
                if end in native:
                    a, b = homes.get(start, start), homes.get(end, end)
                    for arrow in path:
                        arrows[int(arrow[1:])-1]['path_refs'].append([start, end])
                    if a != b:
                        cells[a, b]['control'].append({'from_function': start, 'to_function': end, 'arrow_ids': path, 'labels': words,
                            'level': 'leaf' if start in funcs and end in funcs else 'summary',
                            'gate_conditions': list(dict.fromkeys(gate_nodes[g].get('guard') or gate_nodes[g].get('termination') or gate_nodes[g].get('purpose', '') for g in visited))})
                elif end not in visited:
                    todo.append((end, path, words, visited + [end]))
    interfaces = []
    rank = {'low': 0, 'medium': 1, 'high': 2, 'critical': 3}
    for n, ((a, b), evidence) in enumerate(sorted(cells.items()), 1):
        names = list(dict.fromkeys([x['name'] for x in evidence['direct']] + [label for x in evidence['control'] for label in x['labels']] + [x['record'] for x in evidence['records']]))
        refs = sorted({x['id'] for x in evidence['direct']} | {r for x in evidence['records'] for e in x['evidence'] for r in e['flow_ids']})
        require(all(entries[r]['criticality'] in rank for r in refs), 'Unknown flow criticality')
        functions = sorted({f for x in evidence['direct'] + evidence['control'] for f in (x['from_function'], x['to_function'])} | {f for x in evidence['records'] for e in x['evidence'] for f in (e['writer'], e['reader'])})
        kind = 'direct' if evidence['direct'] else 'control' if evidence['control'] else 'candidate'
        direct_refs = [x['id'] for x in evidence['direct']]
        interfaces.append({'id': f'IF-{n:02d}', 'from': a, 'to': b, 'name': names[0] if names else 'Control transfer',
            'data': ' | '.join(names) or 'Control transfer', 'protocol': 'Functional exchange. Transport not specified.',
            'criticality': max([entries[r]['criticality'] for r in direct_refs] or ['medium'], key=rank.get),
            'criticality_basis': {'status': 'source_flow_maximum' if direct_refs else 'unassessed_placeholder', 'source_flow_ids': direct_refs},
            'candidate_criticality_max': max([entries[r]['criticality'] for r in refs] or ['medium'], key=rank.get) if evidence['records'] else None,
            'driven_by_ec': [], 'driven_by_function': functions, 'source_flow_ids': refs, 'evidence_kind': kind, **evidence})
    lookup = {(x['from'], x['to']): x['id'] for x in interfaces}
    def paths(key):
        return [{**p, 'hops': [lookup.get((a, b), f'MISSING:{a}->{b}') for a, b in zip(p['route'], p['route'][1:])],
                 'function_walk': audit_walk(p, ffbd, homes, key == 'control_loops')} for p in spec[key]]
    for e in ledger:
        e['direct_cells'] = [i['id'] for i in interfaces if any(d['id'] == e['id'] for d in i['direct'])]
        e['candidate_cells'] = [i['id'] for i in interfaces if any(e['id'] in pair['flow_ids'] for r in i['records'] for pair in r['evidence'])]
        e['boundary_rows'] = [x['id'] for x in external if x['source_flow_id'] == e['id']]
        if e['classification'] == 'within_function_or_platform_record':
            e['classification'] = 'record_candidate_only' if e['candidate_cells'] else 'unresolved_placement'
    for a in arrows:
        a['cells'] = [i['id'] for i in interfaces if any(a['id'] in c['arrow_ids'] for c in i['control'])]
        boundary = not any(x['to'] == a['from'] for x in arrows) or not adj[a['to']]
        a['placement'] = 'cell' if a['cells'] else 'within_group' if a['path_refs'] else 'diagram_entry_exit' if boundary else 'gate_boundary_unresolved'
    fan = []
    for g in groups:
        confirmed = [x for x in interfaces if x['evidence_kind'] != 'candidate']
        incoming, outgoing = ({x['from'] for x in confirmed if x['to'] == g}, {x['to'] for x in confirmed if x['from'] == g})
        all_in = len({x['from'] for x in interfaces if x['to'] == g})
        all_out = len({x['to'] for x in interfaces if x['from'] == g})
        fan.append({'id': g, 'in': len(incoming), 'out': len(outgoing), 'hub': max(len(incoming), len(outgoing)) >= (len(groups)-1)/2,
                    'including_candidates_in': all_in, 'including_candidates_out': all_out,
                    'including_candidates_hub': max(all_in, all_out) >= (len(groups)-1)/2})
    return {'_schema': 'n2_chart.v1', 'project_id': spec['project_id'], 'project_name': hand['system_name'],
        'synthesized_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'inputs_hash': hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(), 'source_hashes': hashes,
        'schema_source_sha256': hashlib.sha256(SCHEMA.read_bytes()).hexdigest(),
        'generator_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'renderer_style_sha256': hashlib.sha256((SCHEMA.parent/'report.css').read_bytes()).hexdigest(),
        'provenance': {'ffbd_sha': hashes['ffbd'], 'data_flows_sha': hashes['flows'], 'form_function_sha': None, 'qfd_sha': None,
            'kb_context_hash': None, 'model': 'deterministic PRD N2 builder',
            'finish_reason': 'complete', 'inputs': ['Functional operational model only. QFD, transport and endpoint targets not supplied.']},
        'interface_type': 'operational', 'subsystems': [{'id': g, 'name': v['name'], 'description': v['name'] + ' functional group',
            'category': 'platform', 'implements': [g] + [f for f in funcs if homes[f] == g]} for g, v in groups.items()],
        'interfaces': interfaces, 'external_interfaces': external, 'system_flows': paths('system_flows'), 'control_loops': paths('control_loops'),
        'fan_counts': fan, 'flow_ledger': ledger, 'arrow_ledger': arrows, 'source_conflicts': conflicts,
        'rejected_record_matches': rejected, 'open_points': spec['open_points']}


def audit_walk(path, ffbd, homes, closed):
    gates = {g['id']: g for g in ffbd['logic_gates']}
    opened = {k + '.open': k for k in gates}
    by_id = {f'A{n:03d}': {**a, 'from': opened.get(a['from'], a['from']), 'to': opened.get(a['to'], a['to'])} for n, a in enumerate(ffbd['arrows'], 1)}
    ids = path.get('witness_arrows', [])
    result = {'status': 'GAP', 'scope': 'Structural function walk only. Guard feasibility and AND synchronization are not proved.', 'arrow_ids': ids}
    if not ids or any(x not in by_id for x in ids):
        return {**result, 'reason': 'Missing or unknown witness arrows'}
    chain = [by_id[x] for x in ids]
    nodes = [chain[0]['from']] + [a['to'] for a in chain]
    route = []
    for node in nodes:
        if node in homes and (not route or route[-1] != homes[node]):
            route.append(homes[node])
    valid = all(a['to'] == b['from'] for a, b in zip(chain, chain[1:]))
    valid = valid and nodes[0] in homes and nodes[-1] in homes and route == path['route']
    valid = valid and all(node in homes or node not in {f['id'] for f in ffbd['functions']} for node in nodes)
    valid = valid and (not closed or nodes[0] == nodes[-1])
    branches = [{'arrow': key, 'gate': a['from'], 'branch': a.get('label', ''),
                 'condition': gates[a['from']].get('guard') or gates[a['from']].get('termination')} for key, a in zip(ids, chain) if a['from'] in gates]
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


EQUALITY = [('K1', ['subsystems']), ('K2', ['interfaces', 'rejected_record_matches']), ('K3', ['external_interfaces', 'flow_ledger']),
            ('K4', ['arrow_ledger']), ('K5', ['source_hashes', 'inputs_hash', 'schema_source_sha256', 'generator_sha256', 'renderer_style_sha256', 'provenance']), ('K6', ['fan_counts'])]


def same(fields):
    def unit(chart, expected, spec, data):
        return all(chart.get(f) == expected[f] for f in fields), 'Source-derived equality: ' + ', '.join(fields)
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
            if any(a['to'] != b['from'] for a, b in zip(chain, chain[1:])):
                problems.append(p['id'] + ': disconnected hops')
            if key == 'control_loops' and chain[-1]['to'] != chain[0]['from']:
                problems.append(p['id'] + ': loop does not close')
            if any(x['evidence_kind'] == 'candidate' for x in chain):
                problems.append(p['id'] + ': candidate hop')
            if any(not x['direct'] and not any(c['level'] == 'leaf' for c in x['control']) for x in chain):
                problems.append(p['id'] + ': no leaf or direct evidence for a hop')
            route = [chain[0]['from']] + [x['to'] for x in chain]
            if p.get('route') != route:
                problems.append(p['id'] + ': route differs from hops')
    return problems


def k7(chart, expected, spec, data):
    problems = path_problems(chart)
    return not problems and all(chart[k] == expected[k] for k in ('system_flows', 'control_loops')), problems


def k8(chart, expected, spec, data):
    return bool(chart['system_flows']), 'At least one named end-to-end system flow'


def k9(chart, expected, spec, data):
    cyclic = has_cycle(data['ffbd']['arrows'])
    return bool(chart['control_loops']) or (bool(spec.get('no_loops_reason')) and not cyclic), \
        {'loops': len(chart['control_loops']), 'no_loops_reason': spec.get('no_loops_reason'), 'ffbd_has_cycle': cyclic}


def k10(chart, expected, spec, data):
    hand, plane = data['functions'], data['decomposition']
    return hand['cut_approved'] and plane['plane_alignment_score'] >= .5 and plane['_phase_status'] != 'in_progress', \
        {'approved': hand['cut_approved'], 'quote': hand.get('cut_approval_quote'), 'score': plane['plane_alignment_score']}


def k11(chart, expected, spec, data):
    return not chart['source_conflicts'] and chart['source_conflicts'] == expected['source_conflicts'], expected['source_conflicts']


def k12(chart, expected, spec, data):
    candidates = [x['id'] for x in chart['interfaces'] if x['evidence_kind'] == 'candidate']
    return not candidates, {'candidate_only_cells': candidates}


def k13(chart, expected, spec, data):
    return not spec['open_points'] and chart['open_points'] == spec['open_points'], spec['open_points']


def k14(chart, expected, spec, data):
    walks = {p['id']: p['function_walk']['status'] for p in chart['system_flows'] + chart['control_loops']}
    return all(s == 'PASS' for s in walks.values()), walks


def k15(chart, expected, spec, data):
    unresolved = [x['id'] for x in chart['flow_ledger'] if x['classification'] == 'unresolved_placement']
    unresolved += [x['id'] for x in chart['arrow_ledger'] if x['placement'] == 'gate_boundary_unresolved']
    return not unresolved, {'unresolved_source_placement': unresolved}


def k16(chart, expected, spec, data):
    labels = {k: chart.get(k) for k in ('ready', 'status', 'project_id', 'project_name')}
    return labels['ready'] in (None, False) and labels['status'] in (None, 'provisional', 'data_checked') \
        and all(labels[k] == expected[k] for k in ('project_id', 'project_name')), labels


# Each older check as one unit: (id, a gap when it fails, unit). A unit returns (ok, detail).
CHECKS = [(key, False, same(fields)) for key, fields in EQUALITY] + [
    ('K7', False, k7), ('K8', False, k8), ('K9', False, k9), ('K10', False, k10), ('K11', False, k11), ('K12', True, k12),
    ('K13', True, k13), ('K14', False, k14), ('K15', True, k15), ('K16', False, k16)]


def check(chart, expected, spec, data):
    checks = []
    def row(key, ok, detail, gap=False):
        checks.append({'id': key, 'status': 'PASS' if ok else 'GAP' if gap else 'FAIL', 'detail': detail})
    try:
        import jsonschema
        errors = list(jsonschema.Draft7Validator(read(SCHEMA)).iter_errors(chart))
        row('S1', not errors, [e.message for e in errors])
    except Exception as error:
        row('S1', False, f'jsonschema unavailable ({error}). Run the source Zod schema before claiming schema validity.', True)
    for key, gap, unit in CHECKS:
        row(key, *unit(chart, expected, spec, data), gap)
    return {'verdict': 'PASS' if all(x['status'] == 'PASS' for x in checks) else 'ISSUES', 'checks': checks,
        'counts': {k: len(chart[k]) for k in ('subsystems', 'interfaces', 'external_interfaces', 'flow_ledger', 'arrow_ledger', 'system_flows', 'control_loops')},
        'render_checks': 'UNVERIFIED: R1 browser screenshot and DOM, R2 every canvas frame, R3 saved-file roundtrip'}


def matrix_dsl(chart):
    """The OpenFlow DSL of the matrix, and the HTML table rows of the same cells."""
    esc = html.escape
    groups = chart['subsystems']
    lookup = {(x['from'], x['to']): x for x in chart['interfaces']}
    colors = {'direct': '#d7eee7', 'control': '#dce9f7', 'candidate': '#fff0ce', 'blank': '#f3f5f8', 'diagonal': '#ccd6e5'}
    dsl = ['flowchart right', 'icons: off', 'appearance: paper']
    def node(key, text, x, y, w, h, kind):
        dsl.append(f'{key} = {json.dumps(text, ensure_ascii=False)} [rect, {colors[kind]}, pin: {x},{y}, width: {w}, height: {h}]')
    node('n2key', chart['status'].upper()+', ready false. Row sends → column receives. Green direct, blue control, amber candidate. Evidence in HTML.', 0, 60, 650, 90, 'blank')
    rows = ['<tr><th scope="col">Provider ↓ / consumer →</th>' + ''.join('<th scope="col">'+esc(s['id']+' '+s['name'])+'</th>' for s in groups) + '</tr>']
    for c, s in enumerate(groups):
        node(f'col{c}', s['id']+' '+s['name'], (c+1)*245, 170, 239, 80, 'diagonal')
    for r, a in enumerate(groups):
        node(f'row{r}', a['id']+' '+a['name'], 0, 260+r*165, 239, 159, 'diagonal')
        cells = []
        for c, b in enumerate(groups):
            item = lookup.get((a['id'], b['id']))
            kind = 'diagonal' if a == b else item['evidence_kind'] if item else 'blank'
            scope = 'summary control' if item and not item['direct'] and item['control'] and all(x['level']=='summary' for x in item['control']) else kind
            rejected = any(x['from']==a['id'] and x['to']==b['id'] for x in chart['rejected_record_matches'])
            label = a['id']+' '+a['name'] if a == b else item['id']+' | '+item['name'][:70]+' | '+scope if item else 'Rejected record match' if rejected else 'No exchange recorded'
            content = f'<a href="#{item["id"]}">{esc(label)}</a>' if item and a != b else esc(label)
            cells.append(f'<td class="{kind}">{content}</td>')
            node(f'cell{r}x{c}', label, (c+1)*245, 260+r*165, 239, 159, kind)
        rows.append('<tr><th scope="row">'+esc(a['id']+' '+a['name'])+'</th>'+''.join(cells)+'</tr>')
    return '\n'.join(dsl)+'\n', rows


def render(chart, out):
    esc = html.escape
    groups = chart['subsystems']
    dsl, rows = matrix_dsl(chart)
    (out/'n2.ofk').write_text(dsl)
    def text(value):
        return esc(', '.join(map(str, value)) if isinstance(value, list) else str(value))
    def table(headers, data):
        return '<div class="scroll"><table><thead><tr>'+''.join('<th scope="col">'+esc(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+text(v)+'</td>' for v in row)+'</tr>' for row in data)+'</tbody></table></div>'
    candidates = sum(i['evidence_kind']=='candidate' for i in chart['interfaces'])
    counts = f'{len(groups)} groups · {len(chart["interfaces"])} occupied cells · {candidates} candidate-only cells · {len(chart["external_interfaces"])} external flows'
    issues = '<aside><h2>Open evidence and decisions</h2>'+''.join('<p>'+esc(x)+'</p>' for x in chart['source_conflicts']+chart['open_points'])+'</aside>'
    legend = '<p class="key">'+''.join('<span class="'+kind+'">'+label+'</span> ' for kind,label in [('direct','Direct flow'),('control','Control, leaf or summary'),('candidate','Unconfirmed record match')])+'</p>'
    evidence = ''
    for x in chart['interfaces']:
        direct_rows = [[d['id'],d['from_function'],d['to_function'],d['name']] for d in x['direct']]
        control_rows = [[c['level'],c['from_function'],c['to_function'],c['arrow_ids'],c['labels'],c['gate_conditions']] for c in x['control']]
        record_rows = [[r['record'],p['writer'],p['reader'],p['flow_ids'],'Candidate only'] for r in x['records'] for p in r['evidence']]
        evidence += f'<section id="{x["id"]}"><h2>{x["id"]} {esc(x["from"])} → {esc(x["to"])}</h2><p>{esc(x["name"])}</p>'
        evidence += '<p>Criticality: '+esc(x['criticality'])+' · '+esc(x['criticality_basis']['status'])+'. Candidate-source maximum: '+esc(str(x['candidate_criticality_max']))+'.</p>'
        if direct_rows:
            evidence += table(['Flow','Provider function','Consumer function','Operand'],direct_rows)
        if control_rows:
            evidence += table(['Level','From','To','Arrows','Labels','Conditions'],control_rows)
        if record_rows:
            evidence += '<details><summary>Record hypotheses, '+str(len(record_rows))+' writer-reader matches</summary>'+table(['Record','Writer','Reader','Flows','Status'],record_rows)+'</details>'
        evidence += '</section>'
    paths = '<h2 id="paths">System paths and feedback walks</h2><p>Structural walks only. Guard feasibility, AND synchronization and runtime execution remain unproved.</p>'
    for p in chart['system_flows']+chart['control_loops']:
        w = p['function_walk']
        paths += '<h3>'+esc(p['id']+' '+p['name'])+'</h3><p>'+esc(' → '.join(p['route']))+'</p><p>Function-walk check: '+esc(w['status'])+'</p>'
        paths += '<details><summary>Function walk, arrow evidence and branch conditions</summary><p>'+esc(' → '.join(w.get('nodes', [])))+'</p>'
        paths += table(['Arrow','Gate','Selected branch','Condition'], [[b['arrow'],b['gate'],b['branch'],b['condition']] for b in w.get('branches',[])])+'<p>'+esc(' → '.join(w['arrow_ids']))+'</p></details>'
    boundary = '<h2 id="boundary">External boundary</h2>'+table(['Id','Flow','Actor','Direction','Group / function','Owner','Criticality','Payload'], [[e['id'],e['source_flow_id'],e['external_actor'],e['direction'],e['subsystem']+' / '+e['function'],e['decomposition_owner'],e['criticality'],json.dumps(e['payload_shape'],ensure_ascii=False)] for e in chart['external_interfaces']])
    fan = '<h2>Coupling counts</h2><p>Distinct neighbours. Main counts exclude candidate-only cells. The second view includes them as a sensitivity check.</p>'+table(['Group','In','Out','Hub','In with candidates','Out with candidates','Hub with candidates'], [[f[k] for k in ['id','in','out','hub','including_candidates_in','including_candidates_out','including_candidates_hub']] for f in chart['fan_counts']])
    ledgers = '<h2 id="ledgers">Source accounting</h2><p>Every source id is listed. Cell placement and unresolved items are explicit below.</p><details><summary>Flow ledger</summary>'+table(['Flow','Owner','Classification','Direct cells','Candidate cells','Boundary rows'], [[f[k] for k in ['id','owner','classification','direct_cells','candidate_cells','boundary_rows']] for f in chart['flow_ledger']])+'</details>'
    ledgers += '<details><summary>Arrow ledger</summary>'+table(['Arrow','From','To','Placement','Cells','Function pairs'], [[a['id'],a['from'],a['to'],a['placement'],a['cells'],[' → '.join(p) for p in a['path_refs']]] for a in chart['arrow_ledger']])+'</details>'
    rejected_table = '<h2 id="rejected">Rejected record matches</h2>'+table(['Record','Writer flow','Reader flow','Reason'], [[x[k] for k in ['record','writer_flow','reader_flow','reason']] for x in chart['rejected_record_matches']])
    css = (SCHEMA.parent/'report.css').read_text() + 'body{font-family:system-ui}#matrix th,#matrix td{min-width:130px;white-space:normal}a:focus{outline:2px solid #7cb7ff}.scroll{overflow:auto}section:target{outline:2px solid #7cb7ff}aside{border:1px solid #a77d31;padding:8px}.direct{background:#173e35!important;color:#b8ead9}.control{background:#1c334d!important;color:#c4ddff}.candidate{background:#493c1e!important;color:#ffe3a1}.diagonal{background:#303a4d!important}.blank{background:#191c24!important}.key span{display:inline-block;border:1px solid #596474;padding:3px 7px}details{margin:8px 0}summary{cursor:pointer}h3{font-size:1em}'
    page = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>N² '+esc(chart['project_name'])+'</title><style>'+css+'</style><h1>N² '+esc(chart['project_name'])+'</h1><p><strong>'+esc(chart['status'])+' · ready: false</strong></p><p>'+counts+'</p><p>Row sends → column receives. Functional groups, not deployment units.</p>'+legend+issues+'<p><a href="#paths">Paths</a> · <a href="#boundary">External boundary</a> · <a href="#ledgers">Ledgers</a> · <a href="#rejected">Rejected matches</a> · <a href="n2-chart-v1.json">Full JSON</a></p><div class="scroll"><table id="matrix">'+''.join(rows)+'</table></div>'+paths+fan+evidence+boundary+ledgers+rejected_table+'</html>'
    (out/'n2.html').write_text(page)


# The stage contract form: apply, check --copy and draw. See skills/change/references/stage-contract.md.

COMMIT = '1f8088524671d8ca2f049e28d72a332907cec4a3'
SCHEMA_PATH = 'skills/n2/references/n2-chart.schema.json'
ID_PATTERN = r'^(IF-\d+|IF\.\d{2,}|EXT-\d+|SUB\..+|SF-\d+|CL-\d+|PROJECT\.(interface_type|qfd_target_endpoints)|AXIS\.F\.\d+(\.\d+)*|EFF\.n2\..+)$'
UPSTREAM_FILES = {'functions': ('decomposition', 'decomposition-functions-v1-*.json'), 'flows': ('data-flows', 'data-flows-v1-*.json'),
                  'ffbd': ('ffbd', 'ffbd-v1-*.json'), 'decomposition': ('decomposition', 'decomposition-plane-v1-*.json')}
NEEDS_EXPECTED = ('K1', 'K2', 'K3', 'K4', 'K5', 'K6', 'K11', 'K16')
MATRIX_SCHEMA = Path(__file__).resolve().parents[1] / 'references/n2-matrix.schema.json'
MATRIX_SOURCE = 'skills/n2/references/n2-matrix.schema.json'
MATRIX_COMMIT = 'cfa37cd7'


def short(value, size=300):
    text = str(value)
    return text if len(text) <= size else text[:size] + '...'


def pointer(path):
    return '/' + '/'.join(str(p) for p in path)


def reason(error):
    return str(error) if isinstance(error, ValueError) else f'{type(error).__name__}: {error}'


def upstream_inputs(args):
    """The four inputs of the chart, read from the upstream copies. A hash is the sha256 of the copy file, as `sources` hashes a path."""
    data, hashes, copies = {}, {}, {}
    for key in INPUTS:
        stage, pattern = UPSTREAM_FILES[key]
        path = args.upstream.get(stage)
        if not path:
            raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
        if stage not in copies:
            copies[stage] = SC.copy_docs(path)
        docs = copies[stage]
        data[key] = SC.one_doc(docs, pattern)
        if not isinstance(data[key], dict):
            raise SC.BadInput(f'the {stage} file {pattern} is not a JSON object')
        name = next(n for n, doc in docs.items() if doc is data[key])
        hashes[key] = SC.sha256_bytes(path if os.path.isfile(path) else os.path.join(path, name))
    return data, hashes


def element_diff(found, derived, field):
    """Compare a list of elements by ID. Return the IDs of found elements that differ from the derived one or have none,
    the pointers of derived elements that are absent, and a pointer for what is left."""
    if not isinstance(found, list) or not all(isinstance(x, dict) and isinstance(x.get('id'), str) for x in found):
        return [], [], [f'/{field}']
    want, seen, bad = {x['id']: x for x in derived}, set(), []
    for x in found:
        if x['id'] in seen or want.get(x['id']) != x:
            bad.append(x['id'])
        seen.add(x['id'])
    missing = [f'/{field}/{i}' for i in want if i not in seen]
    return list(dict.fromkeys(bad)), missing, [f'/{field}'] if not bad and not missing and found != derived else []


def pointers(field, found, derived):
    bad, missing, other = element_diff(found, derived, field)
    return [f'/{field}/{i}' for i in bad] + missing + other


def pin_diffs(chart, expected):
    out = []
    for field in dict(EQUALITY)['K5']:
        have, want = chart.get(field), expected[field]
        if have == want:
            continue
        keys = sorted(set(have) | set(want)) if isinstance(have, dict) and isinstance(want, dict) else []
        out += [f'/{field}/{k}' for k in keys if have.get(k) != want.get(k)] or [f'/{field}']
    return out


def evidence(key, chart, expected, spec, data, detail):
    """What a failed older check names. Returns the IDs of interface or external elements and the other evidence."""
    if key in ('K2', 'K3'):
        field, rest = ('interfaces', 'rejected_record_matches') if key == 'K2' else ('external_interfaces', 'flow_ledger')
        bad, missing, other = element_diff(chart.get(field), expected[field], field)
        if key == 'K2':
            more = [f'/{rest}'] if chart.get(rest) != expected[rest] else []
        else:
            more = pointers(rest, chart.get(rest), expected[rest])
        return bad, missing + other + more
    if key == 'K5':
        return [], pin_diffs(chart, expected)
    if key in ('K1', 'K4', 'K6'):
        field = dict(EQUALITY)[key][0]
        return [], pointers(field, chart.get(field), expected[field])
    if key == 'K7':
        return [], detail + pointers('system_flows', chart.get('system_flows'), expected['system_flows']) \
            + pointers('control_loops', chart.get('control_loops'), expected['control_loops'])
    if key == 'K8':
        return [], ['/system_flows']
    if key == 'K9':
        return [], (['/control_loops is empty and the spec gives no no_loops_reason'] if not detail['no_loops_reason'] else []) \
            + (['/control_loops is empty but the FFBD arrows hold a cycle'] if detail['ffbd_has_cycle'] else [])
    if key == 'K10':
        hand, plane = data['functions'], data['decomposition']
        return [], (['cut_approved is false in the decomposition handoff'] if not hand['cut_approved'] else []) \
            + ([f"plane_alignment_score {plane['plane_alignment_score']} is below 0.5"] if not plane['plane_alignment_score'] >= .5 else []) \
            + (['the decomposition plane is in_progress'] if plane['_phase_status'] == 'in_progress' else [])
    if key == 'K11':
        return [], [short(x) for x in chart['source_conflicts']] + (['/source_conflicts differs from the source derivation'] if chart['source_conflicts'] != expected['source_conflicts'] else [])
    if key == 'K12':
        return [], list(detail['candidate_only_cells'])
    if key == 'K13':
        return [], [short(x) for x in spec['open_points']] + (['/open_points differs from the spec'] if chart['open_points'] != spec['open_points'] else [])
    if key == 'K14':
        return [], [f'{k} {v}' for k, v in detail.items() if v != 'PASS']
    if key == 'K15':
        return [], list(detail['unresolved_source_placement'])
    labels = detail
    return [], [f'/{k}' for k in ('ready', 'status') if labels[k] not in ((None, False) if k == 'ready' else (None, 'provisional', 'data_checked'))] \
        + [f'/{k}' for k in ('project_id', 'project_name') if labels[k] != expected[k]]


def outcome(key, unit, chart, expected, spec, data, blocked):
    """Run one older check alone. Return (ok, element IDs, other evidence, reason).
    The reason is set when the check could not be judged. An exception fails this check only."""
    try:
        if expected is None and key in NEEDS_EXPECTED:
            return False, [], [], f'not evaluated: {blocked}'
        if expected is None and key == 'K7':
            problems = path_problems(chart)
            if problems:
                return False, [], problems, None
            return False, [], [], f'not evaluated: system_flows and control_loops against the derived paths, {blocked}'
        ok, detail = unit(chart, expected, spec, data)
        return (True, [], [], None) if ok else (False, *evidence(key, chart, expected, spec, data, detail), None)
    except Exception as error:
        return False, [], [short(f'check raised {type(error).__name__}: {error}')], None


def schema_rules(report, chart, jsonschema):
    ids, root = [], []
    for e in sorted(jsonschema.Draft7Validator(read(SCHEMA)).iter_errors(chart), key=lambda e: [str(p) for p in e.absolute_path]):
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] in ('interfaces', 'external_interfaces') and isinstance(path[1], int) and path[1] < len(chart[path[0]]):
            item = chart[path[0]][path[1]]
            ids.append(item['id'] if isinstance(item, dict) and isinstance(item.get('id'), str) else pointer(path[:2]))
        else:
            root.append(short(pointer(path) + ' ' + e.message))
    report.per_record('N2.S1', 'N2.S1', list(dict.fromkeys(ids)))
    report.rule('N2.S1.root', 'N2.S1.root', 'stage', root)


# The G-1 rules. One row of the G-1 recon of the pinned standard is one rule, reported under its own ID, N2.Rnn.
#
# Which names a rule reads. A rule reads the field names of its own cited source and nothing else.
#   Schema and agent rows (R01 to R22), and the two engine rows R24 and R25, read the module-7 names: rows, producer,
#   consumer, payload_name, data_flow_ref. The records of the stage are the elements of `rows`. When the chart has no
#   `rows`, they are the elements of `interfaces`, the array that stages.json merges IF- records into.
#   The rows of the later phases read the names of the c1v chart template and its converter script: interfaces (from, to, name, data,
#   endpoints_count), subsystems, external_interfaces, system_flows and control_loops (path), project. A chart with only
#   `rows` is read through the module-7 names of the same concepts.
# A field a source names and the chart lacks makes the rule fail. Only a source guard excuses it, such as `if (row.data_flow_ref)`.
# Rows with no rule: R20, R23, R26 to R34, R35, R38, R43, R48, R50 and R52. references/checks.md gives the reason of each.

TOP_FUNCTION = re.compile(r'^F\.\d+$')   # TOP_LEVEL_FN_ID_RE of the c1v form function engine
TOP_PREFIX = re.compile(r'^F\.\d+')      # TOP_LEVEL_ANCESTOR_RE of the c1v n2 engine


class NotRun(Exception):
    """A rule cannot be judged because an input it reads is absent. The message is the reason."""


def text(value):
    return isinstance(value, str) and value.strip() != ''


def element_id(item, key, index):
    value = item.get('id') if isinstance(item, dict) else None
    return value if isinstance(value, str) and value else f'/{key}/{index}'


def top_function(function_id):
    found = TOP_PREFIX.match(function_id) if isinstance(function_id, str) else None
    return found.group(0) if found else None


class Ctx:
    def __init__(self, chart, data, jsonschema):
        self.chart, self.data, self.jsonschema = chart, data, jsonschema
        self.root = read(MATRIX_SCHEMA)
        self.row_schema = self.root['properties']['rows']['items']
        self._validators = {}
        self._pairs = None

    def valid(self, sub_schema, value):
        """Validate a value against a property of the pinned schema. Unknown keys inside it are ignored, as in Zod."""
        key = json.dumps(sub_schema, sort_keys=True)
        if key not in self._validators:
            self._validators[key] = self.jsonschema.Draft7Validator(SC.zod_view(sub_schema))
        return self._validators[key].is_valid(value)

    def matrix_rows(self):
        """(array name, elements) of the records the module-7 rules judge."""
        key = 'rows' if isinstance(self.chart.get('rows'), list) else 'interfaces'
        value = self.chart.get(key)
        return key, value if isinstance(value, list) else []

    def interfaces(self):
        """(id, sender, receiver, label, element) of each interface a later phase rule judges, by the names of its array."""
        key, names = ('interfaces', ('from', 'to', 'name')) if isinstance(self.chart.get('interfaces'), list) \
            else ('rows', ('producer', 'consumer', 'payload_name'))
        value = self.chart.get(key)
        out = []
        for i, item in enumerate(value if isinstance(value, list) else []):
            item = item if isinstance(item, dict) else {}
            out.append((element_id(item, key, i), item.get(names[0]), item.get(names[1]), item.get(names[2]), item))
        return out

    def functions(self):
        value = self.data['ffbd'].get('functions')
        if not isinstance(value, list):
            raise NotRun('the ffbd file has no functions list')
        return value

    def flow_entries(self):
        value = self.data['flows'].get('entries')
        if not isinstance(value, list):
            raise NotRun('the data-flows file has no entries list')
        return {e['id']: e for e in value if isinstance(e, dict) and isinstance(e.get('id'), str)}

    def derived_pairs(self):
        """Ordered top-level function pairs that an FFBD edge joins, same-function pairs dropped."""
        if self._pairs is None:
            ffbd = self.data['ffbd']
            raw = ffbd['connections'] if isinstance(ffbd.get('connections'), list) else ffbd.get('arrows')  # extractRawEdges
            pairs = set()
            for edge in raw if isinstance(raw, list) else []:
                if not isinstance(edge, dict) or not isinstance(edge.get('from'), str) or not isinstance(edge.get('to'), str):
                    continue
                if edge['from'] == edge['to']:
                    continue
                a, b = top_function(edge['from']), top_function(edge['to'])
                if a and b and a != b:
                    pairs.add((a, b))
            self._pairs = pairs
        return self._pairs


def row_field(field):
    """R01 to R08. The field of every row is present, as the pinned schema requires, and fits its property schema."""
    def run(ctx):
        sub, required = ctx.row_schema['properties'][field], field in ctx.row_schema['required']
        key, rows = ctx.matrix_rows()
        bad = []
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or (field not in row and required) or (field in row and not ctx.valid(sub, row[field])):
                bad.append(element_id(row, key, i))
        return SC.uniq(bad)
    return run


def root_field(field, drop=()):
    """R11 to R19. A root field fits its property schema. Keys named in drop are left out of that schema."""
    def run(ctx):
        sub = {k: v for k, v in ctx.root['properties'][field].items() if k not in drop}
        if field not in ctx.chart:
            return [f'/{field}'] if field in ctx.root['required'] else []
        return [] if ctx.valid(sub, ctx.chart[field]) else [f'/{field}']
    return run


def deviating_criticality():
    """R09 and R10 share one predicate in the source. It holds for a row with a data_flow_ref that
    resolves, so a row with no reference is never judged, and a reference that does not resolve is R22's finding."""
    def run(ctx):
        entries = ctx.flow_entries()
        key, rows = ctx.matrix_rows()
        bad = []
        for i, row in enumerate(rows):
            ref = row.get('data_flow_ref') if isinstance(row, dict) else None
            if not ref or not isinstance(ref, str) or ref not in entries:
                continue
            if entries[ref].get('criticality') != row.get('criticality') and not text(row.get('criticality_override_rationale')):
                bad.append(element_id(row, key, i))
        return SC.uniq(bad)
    return run


def endpoints_in_ffbd(ctx):
    """R21. The producer and the consumer of each row are function IDs of the FFBD."""
    ids = {f['id'] for f in ctx.functions() if isinstance(f, dict) and isinstance(f.get('id'), str)}
    key, rows = ctx.matrix_rows()
    return SC.uniq(element_id(row, key, i) for i, row in enumerate(rows)
                   if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k] in ids for k in ('producer', 'consumer')))


def flow_ref_resolves(ctx):
    """R22. A data_flow_ref that is set resolves to an entry of the data flows."""
    entries = ctx.flow_entries()
    key, rows = ctx.matrix_rows()
    return SC.uniq(element_id(row, key, i) for i, row in enumerate(rows)
                   if isinstance(row, dict) and row.get('data_flow_ref') and not (isinstance(row['data_flow_ref'], str) and row['data_flow_ref'] in entries))


def adjacency_from_ffbd(ctx):
    """R24. Each row joins two different top-level functions that an FFBD edge joins."""
    pairs = ctx.derived_pairs()
    key, rows = ctx.matrix_rows()
    return SC.uniq(element_id(row, key, i) for i, row in enumerate(rows)
                   if not isinstance(row, dict) or (top_function(row.get('producer')), top_function(row.get('consumer'))) not in pairs)


def not_shipped_empty(ctx):
    """R25. The engine refuses an FFBD with no top-level function and one with no
    cross-function edge, and ships no empty matrix. A missing list reads as empty, as in the engine."""
    functions = ctx.data['ffbd'].get('functions')
    out = []
    if not any(isinstance(f, dict) and isinstance(f.get('id'), str) and TOP_FUNCTION.match(f['id']) and text(f.get('name'))
               for f in (functions if isinstance(functions, list) else [])):
        out.append('/ffbd/functions: no top-level F.N function')
    if not ctx.derived_pairs():
        out.append('/ffbd/arrows: no edge joins two top-level functions')
    key, rows = ctx.matrix_rows()
    if not rows:
        out.append(f'/{key}: the matrix is empty')
    return out


def pair_once(ctx):
    """R36. Each (from, to) pair has one interface. Every member of a repeated pair fails."""
    rows = [r for r in ctx.interfaces() if isinstance(r[1], str) and isinstance(r[2], str)]
    seen = {}
    for r in rows:
        seen.setdefault((r[1], r[2]), []).append(r[0])
    return SC.uniq(i for r in rows for i in seen[(r[1], r[2])] if len(seen[(r[1], r[2])]) > 1)


def listed_ids(chart):
    """The IDs of the listed subsystems: the subsystems of the template, or the functions axis of the standard."""
    ids = {s['id'] for s in chart['subsystems'] if isinstance(s, dict) and isinstance(s.get('id'), str)} if isinstance(chart.get('subsystems'), list) else set()
    return ids | ({x for x in chart['functions_axis'] if isinstance(x, str)} if isinstance(chart.get('functions_axis'), list) else set())


def outside_list(ctx):
    """IDs of the interfaces with an end that is not a listed subsystem."""
    listed = listed_ids(ctx.chart)
    return [r[0] for r in ctx.interfaces() if not (isinstance(r[1], str) and r[1] in listed and isinstance(r[2], str) and r[2] in listed)]


def listed_endpoints(ctx):
    """R37. Interface IDs are unique, from and to are listed subsystems, and no interface joins a subsystem to itself."""
    rows = ctx.interfaces()
    named = [r[4]['id'] for r in rows if isinstance(r[4].get('id'), str)]
    repeated = [r[0] for r in rows if isinstance(r[4].get('id'), str) and named.count(r[4]['id']) > 1]
    loops = [r[0] for r in rows if isinstance(r[1], str) and r[1] == r[2]]
    return SC.uniq(repeated + outside_list(ctx) + loops)


def interface_type(ctx):
    """R39. The chart declares one interface type, operational or design."""
    project = ctx.chart.get('project')
    return [] if isinstance(project, dict) and project.get('interface_type') in ('operational', 'design') else ['/project/interface_type']


def has_system_flow(ctx):
    """R40. At least one system flow is identified."""
    flows = ctx.chart.get('system_flows')
    return [] if isinstance(flows, list) and flows else ['/system_flows']


def hop_problem(path, pairs, least):
    if not isinstance(path, list) or len(path) < least or not all(isinstance(n, str) for n in path):
        return True
    return any((a, b) not in pairs for a, b in zip(path, path[1:]))


def flow_hops(key, closed):
    """R41 and R42. Each hop of a path has an interface. A loop starts and ends at one subsystem and has 3 nodes."""
    def run(ctx):
        pairs = {(r[1], r[2]) for r in ctx.interfaces() if isinstance(r[1], str) and isinstance(r[2], str)}
        flows = ctx.chart.get(key)
        bad = []
        for i, flow in enumerate(flows if isinstance(flows, list) else []):
            path = flow.get('path') if isinstance(flow, dict) else None
            name = flow.get('id') if isinstance(flow, dict) and text(flow.get('id')) else flow.get('name') if isinstance(flow, dict) and text(flow.get('name')) else f'/{key}/{i}'
            if hop_problem(path, pairs, 3 if closed else 2) or (closed and path[0] != path[-1]):
                bad.append(name)
        return SC.uniq(bad)
    return run


def endpoint_reconciliation(ctx):
    """R44. The endpoint counts of the interfaces stay within 25 percent of the QFD target."""
    project = ctx.chart.get('project')
    target = project.get('qfd_target_endpoints') if isinstance(project, dict) else None
    out = []
    ok_target = isinstance(target, (int, float)) and not isinstance(target, bool) and target > 0
    if not ok_target:
        out.append('/project/qfd_target_endpoints')
    counts = [r[4].get('endpoints_count') for r in ctx.interfaces()]
    missing = [c for c in counts if not (isinstance(c, (int, float)) and not isinstance(c, bool) and c >= 0)]
    if not counts:
        out.append('/interfaces: no interface to count')
    elif missing:
        out.append(f'/interfaces/*/endpoints_count: {len(missing)} of {len(counts)} interfaces lack a count')
    elif ok_target and abs((sum(counts) - target) / target * 100) > 25:
        out.append(f'/project/qfd_target_endpoints: {sum(counts)} declared against {target}, drift {(sum(counts) - target) / target * 100:+.0f} percent')
    return out


def label_length(ctx):
    """R45. A matrix cell label stays under about 25 characters."""
    return SC.uniq(r[0] for r in ctx.interfaces() if isinstance(r[3], str) and len(r[3]) > 25)


def boundary_table(ctx):
    """R46. Boundary interfaces sit in a separate table. No matrix interface ends outside the listed subsystems."""
    return SC.uniq(([] if isinstance(ctx.chart.get('external_interfaces'), list) else ['/external_interfaces']) + outside_list(ctx))


def external_fields(ctx):
    """R47. Each external interface lists its id, from, to and data."""
    value = ctx.chart.get('external_interfaces')
    return SC.uniq(element_id(x, 'external_interfaces', i) for i, x in enumerate(value if isinstance(value, list) else [])
                   if not isinstance(x, dict) or not all(text(x.get(k)) for k in ('id', 'from', 'to', 'data')))


def subsystem_count(ctx):
    """R49. A chart has 4 to 9 subsystems."""
    chart = ctx.chart
    value = chart['subsystems'] if isinstance(chart.get('subsystems'), list) else chart.get('functions_axis')
    if not isinstance(value, list):
        return ['/subsystems']
    return [] if 4 <= len(value) <= 9 else [f'/subsystems: {len(value)} subsystems']


def sentence_count(value):
    return len([x for x in re.split(r'(?<=[.!?])\s+', value.strip()) if x])


def responsibility(ctx):
    """R51. Each subsystem has a statement of one or two sentences."""
    value = ctx.chart.get('subsystems')
    bad = []
    for i, s in enumerate(value if isinstance(value, list) else []):
        d = s.get('description') if isinstance(s, dict) else None
        if not text(d) or sentence_count(d) > 2:
            bad.append(element_id(s, 'subsystems', i))
    return SC.uniq(bad)


def operand_named(ctx):
    """R53. Each interface names what crosses it."""
    return SC.uniq(r[0] for r in ctx.interfaces() if not text(r[3]))


def build_rules():
    rows = [(f'N2.R0{n}', 'record', row_field(f)) for n, f in
            [(1, 'id'), (2, 'producer'), (3, 'consumer'), (4, 'payload_name'), (5, 'data_flow_ref'),
             (6, 'protocol'), (7, 'sync_style'), (8, 'criticality')]]
    rows += [('N2.R09', 'record', deviating_criticality()), ('N2.R10', 'record', deviating_criticality())]
    roots = [(11, 'mermaid_path', ()), (12, '_schema', ()), (13, '_output_path', ()), (14, '_upstream_refs', ()),
             (15, 'produced_at', ()), (16, 'produced_by', ()), (17, 'system_name', ()), (18, 'functions_axis', ()),
             (19, 'rows', ('items',))]
    rows += [(f'N2.R{n}', 'stage', root_field(f, drop)) for n, f, drop in roots]
    rows += [('N2.R21', 'record', endpoints_in_ffbd), ('N2.R22', 'record', flow_ref_resolves),
             ('N2.R24', 'stage', adjacency_from_ffbd), ('N2.R25', 'stage', not_shipped_empty)]
    rows += [('N2.R36', 'record', pair_once), ('N2.R37', 'record', listed_endpoints),
             ('N2.R39', 'stage', interface_type), ('N2.R40', 'stage', has_system_flow),
             ('N2.R41', 'record', flow_hops('system_flows', False)),
             ('N2.R42', 'record', flow_hops('control_loops', True)),
             ('N2.R44', 'stage', endpoint_reconciliation), ('N2.R45', 'record', label_length),
             ('N2.R46', 'stage', boundary_table), ('N2.R47', 'record', external_fields),
             ('N2.R49', 'stage', subsystem_count),
             ('N2.R51', 'record', responsibility),
             ('N2.R53', 'record', operand_named)]
    return rows


def g1_rules(report, chart, data, jsonschema):
    """Add the G-1 rules. A rule that raises on dirty data fails itself only. A rule whose input is absent is not_run."""
    ctx = Ctx(chart, data, jsonschema)
    for rule_id, rule_class, run in build_rules():
        try:
            failing = run(ctx)
        except NotRun as why:
            report.not_run(rule_id, rule_id, rule_class, str(why))
            continue
        except Exception as error:
            failing = [short(f'check raised {type(error).__name__}: {error}')]
        if rule_class == 'record':
            report.per_record(rule_id, rule_id, failing)
        else:
            report.rule(rule_id, rule_id, 'stage', failing)



def contract_check(args, report):
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    chart, spec = SC.one_doc(args.docs, 'n2-chart-*.json'), SC.one_doc(args.docs, 'n2-spec-*.json')
    if not isinstance(chart, dict) or not isinstance(spec, dict):
        raise SC.BadInput('the n2 chart and the n2 spec in the copy must be JSON objects')
    data, hashes = upstream_inputs(args)
    report.source(SCHEMA_PATH, COMMIT, SC.sha256_bytes(SCHEMA))
    report.source(MATRIX_SOURCE, MATRIX_COMMIT, SC.sha256_bytes(MATRIX_SCHEMA))
    schema_rules(report, chart, jsonschema)
    pins = spec.get('source_hashes')
    stale = [f'/source_hashes/{k}' for k in sorted(set(pins) | set(hashes)) if pins.get(k) != hashes.get(k)] if isinstance(pins, dict) and pins else [] if not pins else ['/source_hashes']
    expected = blocked = None
    try:
        require(spec.get('_schema') == 'prd.n2-spec.v1', 'Wrong spec schema')
        expected = derive({**spec, 'source_hashes': None}, data, hashes)  # The pin is its own rule below, so the other checks still run.
    except Exception as error:
        blocked = reason(error)
    report.rule('N2.BLOCKED', 'N2.BLOCKED', 'stage', [short(blocked)] if blocked else [])
    report.rule('N2.BLOCKED.snapshot', 'N2.BLOCKED.snapshot', 'stage', stale)
    for key, gap, unit in CHECKS:
        ok, ids, other, unjudged = outcome(key, unit, chart, expected, spec, data, blocked)
        if unjudged and key in ('K2', 'K3'):
            report.not_run(f'N2.{key}', f'N2.{key}', 'record', unjudged)
            report.not_run(f'N2.{key}.other', f'N2.{key}.other', 'stage', unjudged)
        elif unjudged:
            report.not_run(f'N2.{key}', f'N2.{key}', 'stage', unjudged)
        elif key in ('K2', 'K3'):
            report.per_record(f'N2.{key}', f'N2.{key}', ids)
            report.rule(f'N2.{key}.other', f'N2.{key}.other', 'stage', other if ok or ids or other else True)
        else:
            report.rule(f'N2.{key}', f'N2.{key}', 'stage', other if ok or other else True)
    g1_rules(report, chart, data, jsonschema)


# Each record kind of the stage. A record of the older kinds is checked against the element schema that S1 reads, and then
# against the fields the G-1 rules read, so that apply refuses what a record rule or a rising stage rule would refuse at the gate.
OLDER_KINDS = {'IF-': 'interfaces', 'EXT-': 'external_interfaces', 'SUB.': 'subsystems', 'SF-': 'system_flows', 'CL-': 'control_loops'}


def count(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def record_rule_problems(prefix, rid, body):
    """What the record rules and the stage rules read in a record of an older kind, beyond what S1 reads."""
    def missing(*fields):
        return [f"{rid}: missing required field '{f}'" for f in fields if f not in body]
    out = []
    if prefix == 'IF-':  # R44 counts endpoints, R45 and R53 read the label, R37 reads both ends
        out += missing('endpoints_count')
        if 'endpoints_count' in body and not (count(body['endpoints_count']) and body['endpoints_count'] >= 0):
            out.append(f'{rid}: field endpoints_count: must be a number of 0 or more')
        if isinstance(body.get('name'), str) and (not text(body['name']) or len(body['name']) > 25):
            out.append(f'{rid}: field name: must be 1 to 25 characters, as R45 and R53 read it')
        if isinstance(body.get('from'), str) and body['from'] == body.get('to'):
            out.append(f'{rid}: field to: an interface cannot join a subsystem to itself')
    elif prefix == 'EXT-':  # R47
        out += missing('from', 'to')
        out += [f'{rid}: field {k}: must not be blank' for k in ('from', 'to', 'data') if isinstance(body.get(k), str) and not text(body[k])]
    elif prefix == 'SUB.':  # R51
        if isinstance(body.get('description'), str) and (not text(body['description']) or sentence_count(body['description']) > 2):
            out.append(f'{rid}: field description: must be one or two sentences, as R51 reads it')
    else:  # SF- and CL-, R41 and R42
        out += missing('path')
        path, closed = body.get('path'), prefix == 'CL-'
        if 'path' in body and (not isinstance(path, list) or not all(isinstance(n, str) for n in path) or len(path) < (3 if closed else 2)
                               or (closed and path[0] != path[-1])):
            out.append(f"{rid}: field path: must list {'3 or more subsystem IDs that end where they start' if closed else '2 or more subsystem IDs'}")
    return out


def project_problems(rid, body):
    if 'value' not in body:
        return [f"{rid}: missing required field 'value'"]
    value = body['value']
    if rid == 'PROJECT.interface_type':  # R39
        return [] if value in ('operational', 'design') else [f"{rid}: field value: must be operational or design"]
    return [] if count(value) and value > 0 else [f'{rid}: field value: must be a number above 0, as R44 reads it']  # R44


def contract_apply(records, args):
    problems = SC.record_shape_problems(records, ID_PATTERN)
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    root = read(SCHEMA)
    props = root['definitions']['n2_chart.v1']['properties']
    row = {**SC.zod_view(read(MATRIX_SCHEMA)['properties']['rows']['items'])}
    for r in records:
        if not isinstance(r, dict):
            continue
        rid, body = r.get('id'), r.get('body')
        if not isinstance(rid, str) or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
            continue
        prefix = next((p for p in OLDER_KINDS if rid.startswith(p)), None)
        if rid.startswith('IF.'):  # the row of the module 7 matrix schema
            schema, element, extra = row, {**body, 'id': rid}, []
        elif prefix:
            schema = {**props[OLDER_KINDS[prefix]]['items'], 'definitions': root['definitions']}
            element, extra = {**body, 'id': rid[len(prefix):] if prefix == 'SUB.' else rid}, record_rule_problems(prefix, rid, body)
        elif rid.startswith('PROJECT.'):
            problems += project_problems(rid, body)
            continue
        elif rid.startswith('AXIS.'):  # one plain value of functions_axis, so only an add or a retire
            if r.get('action', 'add') != 'add':
                problems.append(f'{rid}: an axis entry can be added or retired, not revised')
            continue
        else:
            continue
        found = []
        for e in sorted(jsonschema.Draft7Validator(schema).iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path]):
            missing = re.match(r"'(.+)' is a required property$", e.message)
            found.append(f"{rid}: missing required field '{missing.group(1)}'" if missing
                         else short(f"{rid}: field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message}", 400))
        problems += found + [x for x in extra if x not in found]
    return problems


def matrix_problems(scene, n):
    """What is wrong with the first page as an n by n matrix: a missing or stray header or cell, or a cell off its row or column."""
    at = {x['id']: x['transform']['translation'] for x in scene['pages'][0]['nodes']}
    heads = [f'{kind}{i}' for kind in ('row', 'col') for i in range(n)]
    cells = [f'cell{r}x{c}' for r in range(n) for c in range(n)]
    problems = [f'{x} is missing' for x in heads + cells if x not in at]
    problems += [f'{x} is not part of a {n} by {n} matrix' for x in at if x.startswith('cell') and x not in cells]
    for r in range(n):
        for c in range(n):
            cell, row, col = at.get(f'cell{r}x{c}'), at.get(f'row{r}'), at.get(f'col{c}')
            if cell and row and col and (cell['x'] != col['x'] or cell['y'] != row['y']):
                problems.append(f'cell{r}x{c} is not at the position of row {r} and column {c}')
    return problems


def contract_draw(args):
    chart = SC.one_doc(args.docs, 'n2-chart-*.json')
    if not isinstance(chart, dict):
        raise SC.BadInput('the n2 chart in the copy must be a JSON object')
    try:
        dsl, _ = matrix_dsl(chart)
    except Exception as error:
        raise SC.BadInput(f'the chart cannot be drawn: {type(error).__name__}: {error}')
    scene = SC.scene_from_ofk([('N² matrix', dsl)], 'N² ' + str(chart.get('project_name', '')))
    problems = matrix_problems(scene, len(chart['subsystems']))
    if problems:
        raise SC.BadInput('the drawing is not the N by N matrix: ' + '; '.join(problems))
    return scene


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init')
    for k in INPUTS:
        init.add_argument('--'+k, required=True)
    init.add_argument('--project-id', required=True)
    init.add_argument('--out', type=Path, required=True)
    for name in ('build', 'check'):
        sub = commands.add_parser(name)
        sub.add_argument('--spec', type=Path, required=True)
        sub.add_argument('--out' if name == 'build' else '--chart', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            require(not args.out.exists(), 'Refusing to overwrite spec')
            spec = {'_schema': 'prd.n2-spec.v1', 'project_id': args.project_id,
                    'inputs': {k: str(Path(getattr(args,k)).resolve()) for k in INPUTS},
                    'system_flows': [], 'control_loops': [], 'no_loops_reason': None, 'open_points': []}
            data, hashes = sources(spec, args.out.parent)
            spec['source_hashes'] = hashes
            derive(spec, data, hashes)
            write(args.out, spec)
            print(args.out)
            return 0
        spec = read(args.spec)
        require(spec['_schema'] == 'prd.n2-spec.v1', 'Wrong spec schema')
        data, hashes = sources(spec, args.spec.parent)
        expected = derive(spec, data, hashes)
        chart = read(args.chart) if args.command == 'check' else expected
        report = check(chart, expected, spec, data)
        if args.command == 'build':
            require(not args.out.exists(), 'Refusing to overwrite output folder')
            chart['status'] = 'data_checked' if report['verdict'] == 'PASS' else 'provisional'
            chart['ready'] = False
            spec['inputs'] = {k: str((args.spec.parent / p).resolve()) for k,p in spec['inputs'].items()}
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=args.out.parent) as staged:
                os.chmod(staged, 0o755)
                write(Path(staged)/'n2-chart-v1.json', chart)
                write(Path(staged)/'check-report.json', report)
                write(Path(staged)/'n2-spec.json', spec)
                render(chart, Path(staged))
                shutil.copytree(staged, args.out)
        print(json.dumps(report, indent=2))
        return 0 if report['verdict'] == 'PASS' else 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(json.dumps({'verdict': 'BLOCKED', 'reason': str(error)}))
        return 2


if __name__ == '__main__':
    raise SystemExit(SC.main('n2', sys.argv[1:], main, apply=contract_apply, check=contract_check, draw=contract_draw))
