#!/usr/bin/env python3
"""Small independent fixtures plus mutations of historical N² failure modes."""
import copy
import datetime
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import n2

WORK = None


def fixture():
    groups = [{'id': f'C{i}', 'name': name} for i, name in enumerate(['Accept', 'Dispatch', 'Audit'], 1)]
    functions = [{'id': f'C{i}.1', 'name': name, 'group': f'C{i}', 'flows': flows} for i, name, flows in
                 [(1, 'Accept parcel', ['DE.01', 'DE.03']), (2, 'Dispatch parcel', ['DE.02']), (3, 'Audit parcel', [])]]
    hand = {'_schema': 'prd.decomposition-functions.v1', 'system_name': 'Parcel service', 'cut_approved': True,
            'cut_approval_quote': 'Use these three groups.', 'groups': groups, 'functions': functions,
            'direct_flows': [{'flow': 'DE.01', 'from': 'C1.1', 'to': 'C2.1'}, {'flow': 'DE.02', 'from': 'C2.1', 'to': 'C1.1'}]}
    def entry(key, source, sink):
        return {'id': key, 'name': 'Parcel ' + key, 'description': 'Parcel label', 'source': source, 'sink': sink,
                'criticality': 'high', 'notes': {'reads': [], 'writes': []}}
    flows = {'_schema': 'module-1.phase-2-5-data-flows.v1', 'entries': [entry('DE.01', 'P.1', 'P.2'),
             entry('DE.02', 'P.2', 'P.1'), entry('DE.03', 'EXT.01', 'P.1')], 'externals': {'EXT.01': 'Sender'}}
    def port(key):
        return {'kind': 'data_flow', 'ref': key}
    native = [{'id': n2.fid(g['id']), 'name': g['name'], 'delves_to': n2.fid(g['id']), 'inputs': [], 'outputs': []} for g in groups]
    for f in functions:
        native.append({'id': n2.fid(f['id']), 'name': f['name'], 'delves_to': None,
                       'inputs': [port(k) for k in f['flows'] if k != 'DE.01'],
                       'outputs': [port('DE.01')] if f['id'] == 'C1.1' else []})
    native[4]['inputs'].append(port('DE.01'))
    native[4]['outputs'].append(port('DE.02'))
    native[3]['inputs'].append(port('DE.02'))
    ffbd = {'_schema': 'module-3.ffbd.v1', 'functions': native,
            'logic_gates': [{'id': 'OR.1', 'kind': 'OR', 'guard': 'Label is valid'}],
            'arrows': [{'from': a, 'to': b, 'kind': 'trigger'} for a,b in [('F.1.1','OR.1'),('OR.1','F.2.1'),('F.2.1','F.1.1')]]}
    plane = {'_schema': 'module-3.decomposition-plane.v1', '_phase_status': 'complete', 'plane_alignment_score': .75,
             'level_1_clusters': [{'cluster_id': g['id'], 'entities': [f['id']+' '+f['name'] for f in functions if f['group'] == g['id']]} for g in groups]}
    spec = {'_schema': 'prd.n2-spec.v1', 'project_id': 'parcel', 'system_flows': [{'id': 'SF-1', 'name': 'Ship', 'route': ['F.1','F.2']}],
            'control_loops': [{'id': 'CL-1', 'name': 'Correct', 'route': ['F.1','F.2','F.1']}], 'open_points': [], 'no_loops_reason': None}
    spec['system_flows'][0]['witness_arrows'] = ['A001', 'A002']
    spec['control_loops'][0]['witness_arrows'] = ['A001', 'A002', 'A003']
    data = dict(zip(n2.INPUTS, [hand, flows, ffbd, plane]))
    return spec, data, {key: key+'-fixture-hash' for key in n2.INPUTS}


class N2Tests(unittest.TestCase):
    def setUp(self):
        self.spec, self.data, self.hashes = fixture()
        self.expected = n2.derive(self.spec, self.data, self.hashes)
        self.chart = copy.deepcopy(self.expected)

    def result(self):
        return n2.check(n2.CheckBundle(self.chart, self.expected, self.spec, self.data))

    def failed(self, key):
        self.assertEqual(next(c['status'] for c in self.result()['checks'] if c['id'] == key), 'FAIL')

    def test_clean_parcel_with_isolated_function(self):
        self.assertEqual(self.result()['verdict'], 'PASS')
        self.assertEqual([(x['from'], x['to']) for x in self.chart['interfaces']], [('F.1','F.2'),('F.2','F.1')])
        self.assertEqual(self.chart['subsystems'][2]['implements'], ['F.3','F.3.1'])
        self.assertEqual(self.chart['interfaces'][0]['control'][0]['arrow_ids'], ['A001','A002'])
        self.assertEqual(self.chart['interfaces'][0]['control'][0]['gate_conditions'], ['Label is valid'])
        self.assertEqual(len(self.chart['flow_ledger']), 3)
        self.assertEqual(len(self.chart['arrow_ledger']), 3)

    def test_no_loops_reason_rejected_when_ffbd_cycles(self):
        self.spec['control_loops'], self.spec['no_loops_reason'] = [], 'n/a'
        self.expected = n2.derive(self.spec, self.data, self.hashes)
        self.chart = copy.deepcopy(self.expected)
        self.failed('K9')

    def test_forged_ready_status_and_project(self):
        for key, value in [('ready', True), ('status', 'verified'), ('project_id', 'FORGED')]:
            self.chart = copy.deepcopy(self.expected)
            self.chart[key] = value
            self.failed('K16')

    def test_missing_cell(self):
        self.chart['interfaces'].pop()
        self.failed('K2')
        self.failed('K7')

    def test_disconnected_system_flow(self):
        self.chart['system_flows'][0]['hops'] = ['IF-01', 'IF-01']
        self.failed('K7')

    def test_loop_does_not_close(self):
        self.chart['control_loops'][0]['hops'] = ['IF-01']
        self.failed('K7')

    def test_unknown_hop(self):
        self.chart['system_flows'][0]['hops'] = ['IF-999']
        self.failed('K7')

    def test_isolated_function_omitted(self):
        self.chart['subsystems'][2]['implements'].remove('F.3.1')
        self.failed('K1')

    def test_reversed_external(self):
        self.chart['external_interfaces'][0]['direction'] = 'outbound'
        self.failed('K3')

    def test_tampered_gate_condition_and_arrow(self):
        self.chart['interfaces'][0]['control'][0]['gate_conditions'] = ['Always']
        self.chart['arrow_ledger'].pop()
        self.failed('K2')
        self.failed('K4')

    def test_duplicate_pair(self):
        self.chart['interfaces'].append({**self.chart['interfaces'][0], 'id': 'IF-99'})
        self.failed('K2')

    def test_source_hash_change(self):
        self.chart['source_hashes']['ffbd'] = 'stale'
        self.failed('K5')

    def test_retargeted_source_rejected_against_snapshot(self):
        self.spec['source_hashes'] = dict(self.hashes)
        self.data['ffbd']['arrows'][1]['to'] = 'F.3.1'
        self.hashes['ffbd'] = 'changed-by-retarget'
        with self.assertRaisesRegex(ValueError, 'Source snapshot changed'):
            n2.derive(self.spec, self.data, self.hashes)

    def test_wrong_cell_placement(self):
        self.chart['interfaces'][0]['to'] = 'F.3'
        self.failed('K2')

    def test_disconnected_function_witness(self):
        self.spec['control_loops'][0]['witness_arrows'] = ['A001','A003']
        self.expected = n2.derive(self.spec, self.data, self.hashes)
        self.chart = copy.deepcopy(self.expected)
        self.failed('K14')

    def test_candidate_cannot_raise_confirmed_criticality(self):
        self.data['flows']['entries'][0]['notes']['writes'] = ['parcels']
        self.data['flows']['entries'][1]['notes']['reads'] = ['parcels']
        self.data['flows']['entries'][1]['criticality'] = 'critical'
        chart = n2.derive(self.spec, self.data, self.hashes)
        cell = chart['interfaces'][0]
        self.assertEqual(cell['criticality'], 'high')
        self.assertEqual(cell['candidate_criticality_max'], 'critical')

    def test_explicit_rejected_record_match(self):
        self.data['flows']['entries'][0]['notes']['writes'] = ['parcels']
        self.data['flows']['entries'][1]['notes']['reads'] = ['parcels']
        self.spec['excluded_record_matches'] = [{'record':'parcels','writer_flow':'DE.01','reader_flow':'DE.02','reason':'Different record variants'}]
        chart = n2.derive(self.spec, self.data, self.hashes)
        self.assertEqual(chart['interfaces'][0]['records'], [])
        self.assertEqual(len(chart['rejected_record_matches']), 1)

    def test_a_record_name_repeated_in_one_flow_note_counts_one_excluded_match(self):
        self.data['flows']['entries'][0]['notes']['writes'] = ['parcels', 'parcels']
        self.data['flows']['entries'][1]['notes']['reads'] = ['parcels']
        self.spec['excluded_record_matches'] = [{'record':'parcels','writer_flow':'DE.01','reader_flow':'DE.02','reason':'Different record variants'}]
        chart = n2.derive(self.spec, self.data, self.hashes)
        self.assertEqual(len(chart['rejected_record_matches']), 1)
        self.assertEqual(chart['interfaces'][0]['records'], [])

    def test_a_record_name_repeated_in_a_reader_note_counts_one_excluded_match(self):
        self.data['flows']['entries'][0]['notes']['writes'] = ['parcels']
        self.data['flows']['entries'][1]['notes']['reads'] = ['parcels', 'parcels']
        self.spec['excluded_record_matches'] = [{'record':'parcels','writer_flow':'DE.01','reader_flow':'DE.02','reason':'Different record variants'}]
        chart = n2.derive(self.spec, self.data, self.hashes)
        self.assertEqual(len(chart['rejected_record_matches']), 1)

    def test_a_gate_opened_at_its_dot_open_node_derives_the_same_interfaces(self):
        self.data['ffbd']['arrows'] = [{'from': 'F.1.1', 'to': 'OR.1.open', 'kind': 'trigger'},
                                       {'from': 'OR.1.open', 'to': 'F.2.1', 'kind': 'trigger'},
                                       {'from': 'F.2.1', 'to': 'F.1.1', 'kind': 'trigger'}]
        chart = n2.derive(self.spec, self.data, self.hashes)
        self.assertEqual(chart['interfaces'], self.expected['interfaces'])
        self.assertEqual(chart['interfaces'][0]['control'][0]['gate_conditions'], ['Label is valid'])

    def test_a_named_path_witnessed_through_a_dot_open_node_passes_its_walk(self):
        self.data['ffbd']['arrows'] = [{'from': 'F.1.1', 'to': 'OR.1.open', 'kind': 'trigger'},
                                       {'from': 'OR.1.open', 'to': 'F.2.1', 'kind': 'trigger'},
                                       {'from': 'F.2.1', 'to': 'F.1.1', 'kind': 'trigger'}]
        chart = n2.derive(self.spec, self.data, self.hashes)
        self.assertEqual([p['function_walk']['status'] for p in chart['system_flows'] + chart['control_loops']], ['PASS', 'PASS'])
        self.assertEqual(n2.check(n2.CheckBundle(chart, chart, self.spec, self.data))['verdict'], 'PASS')

    def test_schema_rejects_malformed_interface_id(self):
        self.chart['interfaces'][0]['id'] = 'IF-1'
        self.failed('S1')

    def test_duplicate_named_path_blocks(self):
        self.spec['control_loops'][0]['id'] = 'SF-1'
        with self.assertRaisesRegex(ValueError, 'Duplicate named path'):
            n2.derive(self.spec, self.data, self.hashes)

    def test_unowned_flow_blocks(self):
        self.data['functions']['functions'][0]['flows'].remove('DE.03')
        with self.assertRaisesRegex(ValueError, 'exactly one owner'):
            n2.derive(self.spec, self.data, self.hashes)

    def test_missing_isolated_upstream_function_blocks(self):
        self.data['ffbd']['functions'].pop()
        with self.assertRaisesRegex(ValueError, 'including isolated'):
            n2.derive(self.spec, self.data, self.hashes)

    def test_record_match_is_candidate(self):
        self.data['flows']['entries'][0]['notes']['writes'] = ['parcels']
        extra = {**self.data['flows']['entries'][1], 'id': 'DE.04', 'notes': {'reads': ['parcels'], 'writes': []}}
        self.data['flows']['entries'].append(extra)
        self.data['functions']['functions'][2]['flows'] = ['DE.04']
        self.data['ffbd']['functions'][-1]['inputs'] = [{'kind': 'data_flow', 'ref': 'DE.04'}]
        chart = n2.derive(self.spec, self.data, self.hashes)
        candidate = next(x for x in chart['interfaces'] if x['to'] == 'F.3')
        self.assertEqual(candidate['evidence_kind'], 'candidate')
        self.assertEqual(candidate['records'][0]['evidence'][0]['flow_ids'], ['DE.01','DE.04'])
        self.assertEqual(n2.check(n2.CheckBundle(chart, chart, self.spec, self.data))['verdict'], 'ISSUES')

    def test_summary_only_hop_cannot_prove_route(self):
        self.data['ffbd']['arrows'].append({'from':'F.2','to':'F.3','kind':'trigger'})
        self.spec['system_flows'][0]['route'] = ['F.1','F.2','F.3']
        self.expected = n2.derive(self.spec, self.data, self.hashes)
        self.chart = copy.deepcopy(self.expected)
        self.failed('K7')

    def test_external_boundary_wins_over_direct_claim(self):
        self.data['flows']['entries'][0]['source'] = 'EXT.01'
        chart = n2.derive(self.spec, self.data, self.hashes)
        self.assertEqual(len(chart['external_interfaces']), 2)
        self.assertEqual(chart['interfaces'][0]['direct'], [])
        self.assertEqual(len(chart['source_conflicts']), 1)

    def test_a_derived_external_row_names_its_two_ends(self):
        chart = n2.derive(self.spec, self.data, self.hashes)
        for row in chart['external_interfaces']:
            ends = (row['external_actor'], row['subsystem'])
            self.assertEqual((row['from'], row['to']), ends if row['direction'] == 'inbound' else ends[::-1])

    def test_cli_build_check_and_overwrite_refusal(self):
        work = (WORK or Path(tempfile.mkdtemp(prefix='n2-tests-'))) / 'parcel'
        work.mkdir()
        for key, value in self.data.items():
            n2.write(work/(key+'.json'), value)
        self.spec['inputs'] = {k: k+'.json' for k in n2.INPUTS}
        n2.write(work/'spec.json', self.spec)
        script = str(Path(n2.__file__))
        def run(*args):
            return subprocess.run([sys.executable,script,*args], capture_output=True, text=True)
        args = ['build','--spec',str(work/'spec.json'),'--out',str(work/'output')]
        self.assertEqual(run(*args).returncode, 0)
        before = (work/'output/n2-chart-v1.json').read_bytes()
        self.assertEqual(run(*args).returncode, 2)
        self.assertEqual(before, (work/'output/n2-chart-v1.json').read_bytes())
        result = run('check','--spec',str(work/'output/n2-spec.json'),'--chart',str(work/'output/n2-chart-v1.json'))
        self.assertEqual(result.returncode, 0, result.stdout)
        missing = run('build','--spec',str(work/'absent.json'),'--out',str(work/'missing'))
        self.assertEqual(missing.returncode, 2)
        self.assertFalse((work/'missing').exists())
        page = (work/'output/n2.html').read_text()
        self.assertEqual(page.count('<td '), 9)
        self.assertEqual(page.count('<a href="#IF-'), 2)

    def test_a_build_that_fails_while_rendering_can_be_retried_into_the_same_folder(self):
        work = (WORK or Path(tempfile.mkdtemp(prefix='n2-tests-'))) / 'retry'
        work.mkdir()
        for key, value in self.data.items():
            n2.write(work/(key+'.json'), value)
        self.spec['inputs'] = {k: k+'.json' for k in n2.INPUTS}
        self.spec['open_points'] = [123]
        n2.write(work/'spec.json', self.spec)
        script = str(Path(n2.__file__))
        def run():
            return subprocess.run([sys.executable, script, 'build', '--spec', str(work/'spec.json'), '--out', str(work/'output')],
                                  capture_output=True, text=True)
        self.assertEqual(run().returncode, 2)
        self.spec['open_points'] = []
        n2.write(work/'spec.json', self.spec)
        retry = run()
        self.assertEqual(retry.returncode, 0, retry.stdout)
        self.assertTrue((work/'output/n2.html').exists())

    def test_a_build_that_fails_while_rendering_leaves_no_chart_behind(self):
        work = (WORK or Path(tempfile.mkdtemp(prefix='n2-tests-'))) / 'nochart'
        work.mkdir()
        for key, value in self.data.items():
            n2.write(work/(key+'.json'), value)
        self.spec['inputs'] = {k: k+'.json' for k in n2.INPUTS}
        self.spec['open_points'] = [123]
        n2.write(work/'spec.json', self.spec)
        run = subprocess.run([sys.executable, str(Path(n2.__file__)), 'build', '--spec', str(work/'spec.json'), '--out', str(work/'output')],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertFalse((work/'output/n2-chart-v1.json').exists())


if __name__ == '__main__':
    WORK = Path.cwd()/'ffbd-workspace'/('n2-tests-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    WORK.mkdir(parents=True)
    print('Retained test artifacts:', WORK, flush=True)
    unittest.main(verbosity=2)
