#!/usr/bin/env python3
"""Tests for the G-1 rules and fold path of n2.py.

Run: python3 test_n2_g1.py
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SKILLS = SKILL.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import n2  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_n2_contract import (  # noqa: E402
    REPORT_SCHEMA, SCRIPT, STAMP, Project, dump, is_g1, load, rules_of, run,
)


def g1_upstream():
    functions = [{'id': i, 'name': 'Function ' + i} for i in ('F.1', 'F.2', 'F.3', 'F.4', 'F.5', 'F.1.1', 'F.2.1')]
    arrows = [{'from': 'F.1.1', 'to': 'F.2.1'}, {'from': 'F.2', 'to': 'F.3'}, {'from': 'F.3', 'to': 'F.4'}, {'from': 'F.4', 'to': 'F.2'},
              {'from': 'F.1', 'to': 'F.3'}, {'from': 'F.4', 'to': 'F.5'}]
    return {'ffbd': {'_schema': 'module-3.ffbd.v1', 'functions': functions, 'arrows': arrows, 'logic_gates': []},
            'flows': {'entries': [{'id': 'DE.01', 'criticality': 'high'}, {'id': 'DE.02', 'criticality': 'medium'},
                                  {'id': 'DE.03', 'criticality': 'low'}]},
            'functions': {}, 'decomposition': {}}


def _g1_row(spec, **more):
    n, producer, consumer, payload, ref, protocol, sync, criticality = spec
    return {'id': f'IF.{n:02d}', 'producer': producer, 'consumer': consumer, 'payload_name': payload,
            'data_flow_ref': ref, 'protocol': protocol, 'sync_style': sync, 'criticality': criticality, **more}


def g1_chart():
    rows = [
        _g1_row((1, 'F.1', 'F.2', 'Order', 'DE.01', 'http-json', 'sync', 'high')),
        _g1_row((2, 'F.2', 'F.3', 'Quote', 'DE.02', 'in-process', 'async', 'medium')),
        _g1_row((3, 'F.3', 'F.4', 'Plan', None, 'event-bus', 'batch', 'low')),
        _g1_row((4, 'F.4', 'F.2', 'Result', 'DE.03', 'sse', 'streaming', 'critical'),
                criticality_override_rationale='A failure stops billing.'),
    ]
    return {'_schema': 'module-7.n2-matrix.v1', '_output_path': 'plans/n2.json',
            '_upstream_refs': {'ffbd': 'plans/ffbd.json', 'data_flows': 'plans/data-flows.json'},
            'produced_at': '2026-11-15T00:00:00Z', 'produced_by': 'test', 'system_name': 'Parcel shop',
            'functions_axis': ['F.1', 'F.2', 'F.3', 'F.4'], 'rows': rows,
            'project': {'interface_type': 'operational', 'qfd_target_endpoints': 8},
            'subsystems': [{'id': f'F.{n}', 'name': name, 'description': 'It does one job.', 'category': 'platform'}
                           for n, name in enumerate(['Take orders', 'Quote', 'Plan', 'Report'], 1)],
            'interfaces': [{'id': f'IF-0{n}', 'from': a, 'to': b, 'name': name, 'data': 'The ' + name, 'endpoints_count': 2}
                           for n, (a, b, name) in enumerate([('F.1', 'F.2', 'Order'), ('F.2', 'F.3', 'Quote'),
                                                             ('F.3', 'F.4', 'Plan'), ('F.4', 'F.2', 'Result')], 1)],
            'external_interfaces': [{'id': 'EXT-01', 'from': 'Customer', 'to': 'F.1', 'data': 'An order request'}],
            'system_flows': [{'id': 'SF-1', 'name': 'Order to plan', 'path': ['F.1', 'F.2', 'F.3'], 'hops': ['IF-01', 'IF-02'],
                              'description': 'A parcel is ordered.'}],
            'control_loops': [{'id': 'CL-1', 'name': 'Retry', 'path': ['F.2', 'F.3', 'F.4', 'F.2'], 'hops': ['IF-02', 'IF-03', 'IF-04'],
                               'description': 'A failed plan is retried.'}]}


def run_g1(chart, data=None, changed=()):
    """Run the G-1 rules alone and return the report entries by rule ID."""
    with tempfile.TemporaryDirectory() as tmp:
        dump(Path(tmp) / 'merge-provenance.json', {'_schema': 'prd.change-merge.v1', 'stage': 'n2', 'change_records': list(changed)})
        report = SC.Report('n2', str(SCRIPT), tmp)
        n2.g1_rules(report, chart, data or g1_upstream())
    return {r['rule_id']: r for r in report.rules}


RULE_IDS = [f'N2.R{n:02d}' for n in list(range(1, 20)) + [21, 22, 24, 25, 36, 37, 39, 40, 41, 42, 44, 45, 46, 47, 49, 51, 53]]
NO_RULE = [f'N2.R{n:02d}' for n in [20, 23, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 38, 43, 48, 50, 52]]
DELETE = object()


def set_key(path, value):
    """A mutation of the chart: set a nested key, or delete it when the value is DELETE."""
    def mutate(chart, data):
        node = chart
        for part in path[:-1]:
            node = node[part]
        if value is DELETE:
            del node[path[-1]]
        else:
            node[path[-1]] = value
    return mutate


def drop_arrows(chart, data):
    data['ffbd']['arrows'] = []


def no_top_function(chart, data):
    data['ffbd']['functions'] = [f for f in data['ffbd']['functions'] if f['id'].count('.') > 1 or f['id'] == 'F.1.1']


def no_row(chart, data):
    chart['rows'] = []


def two_pair_dupes(chart, data):
    chart['interfaces'][1].update({'from': 'F.1', 'to': 'F.2'})


MUTATIONS = [
    ('N2.R01', 'hyphen id', set_key(['rows', 0, 'id'], 'IF-01'), ['IF-01']),
    ('N2.R01', 'one digit', set_key(['rows', 1, 'id'], 'IF.2'), ['IF.2']),
    ('N2.R02', 'no producer', set_key(['rows', 1, 'producer'], DELETE), ['IF.02']),
    ('N2.R03', 'consumer not a string', set_key(['rows', 1, 'consumer'], 5), ['IF.02']),
    ('N2.R04', 'no payload_name', set_key(['rows', 2, 'payload_name'], DELETE), ['IF.03']),
    ('N2.R05', 'no data_flow_ref key', set_key(['rows', 0, 'data_flow_ref'], DELETE), ['IF.01']),
    ('N2.R05', 'ref in the wrong shape', set_key(['rows', 0, 'data_flow_ref'], 'DE-01'), ['IF.01']),
    ('N2.R06', 'protocol not a string', set_key(['rows', 0, 'protocol'], 7), ['IF.01']),
    ('N2.R06', 'no protocol', set_key(['rows', 0, 'protocol'], DELETE), ['IF.01']),
    ('N2.R07', 'sync_style outside the enum', set_key(['rows', 0, 'sync_style'], 'push'), ['IF.01']),
    ('N2.R07', 'no sync_style', set_key(['rows', 1, 'sync_style'], DELETE), ['IF.02']),
    ('N2.R08', 'criticality outside the enum', set_key(['rows', 0, 'criticality'], 'urgent'), ['IF.01']),
    ('N2.R09', 'criticality differs and no rationale', set_key(['rows', 3, 'criticality_override_rationale'], DELETE), ['IF.04']),
    ('N2.R10', 'criticality differs and a blank rationale', set_key(['rows', 3, 'criticality_override_rationale'], '  '), ['IF.04']),
    ('N2.R11', 'mermaid_path not a string', set_key(['mermaid_path'], 5), ['/mermaid_path']),
    ('N2.R12', 'the literal of the unmerged chart', set_key(['_schema'], 'n2_chart.v1'), ['/_schema']),
    ('N2.R13', 'no _output_path', set_key(['_output_path'], DELETE), ['/_output_path']),
    ('N2.R14', 'no data_flows reference', set_key(['_upstream_refs'], {'ffbd': 'plans/ffbd.json'}), ['/_upstream_refs']),
    ('N2.R15', 'no produced_at', set_key(['produced_at'], DELETE), ['/produced_at']),
    ('N2.R16', 'produced_by not a string', set_key(['produced_by'], 5), ['/produced_by']),
    ('N2.R17', 'no system_name', set_key(['system_name'], DELETE), ['/system_name']),
    ('N2.R18', 'one function on the axis', set_key(['functions_axis'], ['F.1']), ['/functions_axis']),
    ('N2.R18', 'axis of objects', set_key(['functions_axis'], [{'id': 'F.1'}, {'id': 'F.2'}]), ['/functions_axis']),
    ('N2.R19', 'no rows', set_key(['rows'], []), ['/rows']),
    ('N2.R19', 'rows is not an array', set_key(['rows'], {}), ['/rows']),
    ('N2.R21', 'consumer is not an FFBD function', set_key(['rows', 0, 'consumer'], 'F.9'), ['IF.01']),
    ('N2.R22', 'ref is not a data flow', set_key(['rows', 0, 'data_flow_ref'], 'DE.99'), ['IF.01']),
    ('N2.R24', 'two functions no arrow joins', set_key(['rows', 0, 'consumer'], 'F.4'), ['IF.01']),
    ('N2.R24', 'one function on both ends', set_key(['rows', 1, 'consumer'], 'F.2'), ['IF.02']),
    ('N2.R25', 'the FFBD has no arrows', drop_arrows, ['/ffbd/arrows: no edge joins two top-level functions']),
    ('N2.R25', 'the FFBD has no top-level function', no_top_function, ['/ffbd/functions: no top-level F.N function']),
    ('N2.R25', 'the matrix is empty', no_row, ['/rows: the matrix is empty']),
    ('N2.R36', 'one pair twice', two_pair_dupes, ['IF-01', 'IF-02']),
    ('N2.R37', 'a self-join', set_key(['interfaces', 0, 'to'], 'F.1'), ['IF-01']),
    ('N2.R37', 'an end that is not a subsystem', set_key(['interfaces', 0, 'to'], 'F.9'), ['IF-01']),
    ('N2.R37', 'a repeated id', set_key(['interfaces', 1, 'id'], 'IF-01'), ['IF-01']),
    ('N2.R39', 'a mixed type', set_key(['project', 'interface_type'], 'mixed'), ['/project/interface_type']),
    ('N2.R40', 'no system flow', set_key(['system_flows'], []), ['/system_flows']),
    ('N2.R41', 'a hop with no interface', set_key(['system_flows', 0, 'path'], ['F.1', 'F.4']), ['SF-1']),
    ('N2.R41', 'a flow with no path', set_key(['system_flows', 0, 'path'], DELETE), ['SF-1']),
    ('N2.R42', 'a loop that does not close', set_key(['control_loops', 0, 'path'], ['F.2', 'F.3', 'F.4']), ['CL-1']),
    ('N2.R42', 'a loop of two nodes', set_key(['control_loops', 0, 'path'], ['F.2', 'F.2']), ['CL-1']),
    ('N2.R42', 'a hop with no interface', set_key(['control_loops', 0, 'path'], ['F.2', 'F.4', 'F.2']), ['CL-1']),
    ('N2.R44', 'drift above 25 percent', set_key(['project', 'qfd_target_endpoints'], 4),
     ['/project/qfd_target_endpoints: 8 declared against 4, drift +100 percent']),
    ('N2.R44', 'no target', set_key(['project', 'qfd_target_endpoints'], DELETE), ['/project/qfd_target_endpoints']),
    ('N2.R44', 'no count on an interface', set_key(['interfaces', 0, 'endpoints_count'], DELETE),
     ['/interfaces/*/endpoints_count: 1 of 4 interfaces lack a count']),
    ('N2.R45', 'a label of 26 characters', set_key(['interfaces', 0, 'name'], 'x' * 26), ['IF-01']),
    ('N2.R46', 'no boundary table', set_key(['external_interfaces'], DELETE), ['/external_interfaces']),
    ('N2.R46', 'a matrix interface that ends outside', set_key(['interfaces', 0, 'from'], 'Customer'), ['IF-01']),
    ('N2.R47', 'an external interface with no to', set_key(['external_interfaces', 0, 'to'], DELETE), ['EXT-01']),
    ('N2.R47', 'an external interface with a blank data', set_key(['external_interfaces', 0, 'data'], ' '), ['EXT-01']),
    ('N2.R49', 'three subsystems', lambda c, d: c['subsystems'].pop(), ['/subsystems: 3 subsystems']),
    ('N2.R49', 'ten subsystems', lambda c, d: c['subsystems'].extend({**c['subsystems'][0], 'id': f'X.{n}'} for n in range(6)),
     ['/subsystems: 10 subsystems']),
    ('N2.R51', 'three sentences', set_key(['subsystems', 0, 'description'], 'It takes orders. It checks them. It files them.'), ['F.1']),
    ('N2.R51', 'no description', set_key(['subsystems', 0, 'description'], DELETE), ['F.1']),
    ('N2.R53', 'a blank label', set_key(['interfaces', 0, 'name'], '  '), ['IF-01']),
]


class G1Fixture(unittest.TestCase):
    def test_the_clean_fixture_passes_every_g1_rule(self):
        report = run_g1(g1_chart())
        self.assertEqual(sorted(i for i in report if not i.endswith('.baseline')), sorted(RULE_IDS))
        self.assertEqual({i: r['evidence'] for i, r in report.items() if r['status'] == 'fail'}, {})

    def test_unknown_keys_are_ignored_at_the_root_and_on_a_row(self):
        chart = g1_chart()
        chart['extra'] = 1
        chart['rows'][2]['note'] = 'x'
        self.assertEqual([i for i, r in run_g1(chart).items() if r['status'] == 'fail'], [])

    def test_every_rule_reports_under_its_own_row_id_with_the_class_of_the_row(self):
        report = run_g1(g1_chart())
        for rule_id in RULE_IDS:
            self.assertIn(rule_id, report)
            self.assertEqual(report[rule_id]['class'], 'stage' if rule_id + '.baseline' not in report else 'record', rule_id)
        for rule_id in NO_RULE:
            self.assertNotIn(rule_id, report)
            self.assertNotIn(rule_id + '.baseline', report)

    def test_every_guide_row_is_the_rule_id(self):
        for rule_id, rule in run_g1(g1_chart()).items():
            self.assertEqual(rule['guide_row'], rule_id.removesuffix('.baseline'))

    def test_the_rules_read_the_pinned_schema_beside_the_script(self):
        pinned = SKILL / 'references' / 'n2-matrix.schema.json'
        self.assertEqual(hashlib.sha256(pinned.read_bytes()).hexdigest(), '1490d299dd0db272fd7af55dae22c56d8e66bc28909a0072aa216a2671f220f8')
        self.assertEqual(json.loads(pinned.read_text())['properties']['_schema']['const'], 'module-7.n2-matrix.v1')


class G1Mutations(unittest.TestCase):
    def test_each_rule_fails_when_the_fixture_breaks_the_one_way_it_forbids(self):
        self.assertEqual({m[0] for m in MUTATIONS}, set(RULE_IDS))
        for rule_id, what, mutate, evidence in MUTATIONS:
            with self.subTest(rule_id=rule_id, what=what):
                chart, data = g1_chart(), g1_upstream()
                mutate(chart, data)
                report = run_g1(chart, data)
                entry = report.get(rule_id + '.baseline') or report[rule_id]
                self.assertEqual((entry['class'], entry['status']), ('stage', 'fail'))
                self.assertNotIn('not_run', entry)
                self.assertEqual(sorted(entry['evidence']), sorted(evidence))

    def test_a_mutation_leaves_the_rule_of_another_row_passing(self):
        chart = g1_chart()
        chart['rows'][0]['sync_style'] = 'push'
        report = run_g1(chart)
        self.assertEqual([i for i, r in report.items() if r['status'] == 'fail'], ['N2.R07.baseline'])


class G1RecordClass(unittest.TestCase):
    def test_a_row_of_the_open_change_fails_the_record_rule_and_an_old_row_the_baseline_rule(self):
        chart = g1_chart()
        chart['rows'][0]['sync_style'] = 'push'
        mine = run_g1(chart, changed=['IF.01'])
        self.assertEqual((mine['N2.R07']['class'], mine['N2.R07']['status'], mine['N2.R07']['evidence']), ('record', 'fail', ['IF.01']))
        self.assertEqual(mine['N2.R07.baseline']['status'], 'pass')
        theirs = run_g1(chart, changed=['IF.02'])
        self.assertEqual(theirs['N2.R07']['status'], 'pass')
        self.assertEqual((theirs['N2.R07.baseline']['class'], theirs['N2.R07.baseline']['evidence']), ('stage', ['IF.01']))

    def test_the_real_shape_is_judged_on_the_interfaces_array_by_the_module_7_names(self):
        chart = g1_chart()
        chart['interfaces'] = [{'id': f'IF-0{n}', 'from': 'F.1', 'to': 'F.2', 'name': f'Order {n}', 'data': 'x', 'protocol': 'Functional exchange.',
                                'criticality': 'medium'} for n in range(1, 4)]
        del chart['rows']
        report = run_g1(chart, changed=['IF-02'])
        ids = ['IF-01', 'IF-02', 'IF-03']
        self.assertEqual(report['N2.R07']['evidence'], ['IF-02'])
        self.assertEqual(report['N2.R07.baseline']['evidence'], ['IF-01', 'IF-03'])
        for rule_id in ('N2.R01', 'N2.R02', 'N2.R03', 'N2.R04', 'N2.R05', 'N2.R21', 'N2.R24'):
            both = report[rule_id]['evidence'] + report[rule_id + '.baseline']['evidence'] if rule_id + '.baseline' in report else report[rule_id]['evidence']
            self.assertEqual(sorted(both), ids, rule_id)
        self.assertEqual(report['N2.R19']['evidence'], ['/rows'])
        self.assertEqual(report['N2.R06.baseline']['status'], 'pass')
        self.assertEqual(report['N2.R08.baseline']['status'], 'pass')

    def test_a_chart_with_only_rows_is_read_through_the_module_7_names_by_the_template_rules(self):
        chart = g1_chart()
        del chart['interfaces']
        chart['rows'][1].update({'producer': 'F.1', 'consumer': 'F.2'})
        chart['rows'][2]['payload_name'] = 'x' * 26
        report = run_g1(chart)
        self.assertEqual(sorted(report['N2.R36.baseline']['evidence']), ['IF.01', 'IF.02'])
        self.assertEqual(report['N2.R45.baseline']['evidence'], ['IF.03'])

    def test_r09_and_r10_judge_only_a_row_whose_reference_resolves(self):
        chart = g1_chart()
        chart['rows'][0].update(data_flow_ref=None, criticality='low')
        chart['rows'][1].update(data_flow_ref='DE.99', criticality='low')
        report = run_g1(chart)
        for rule_id in ('N2.R09', 'N2.R10'):
            self.assertEqual(report[rule_id + '.baseline']['status'], 'pass', rule_id)
        self.assertEqual(report['N2.R22.baseline']['evidence'], ['IF.02'])

    def test_a_rule_with_a_rationale_passes_r09_and_r10(self):
        chart = g1_chart()
        chart['rows'][0].update(criticality='low', criticality_override_rationale='Rare path.')
        report = run_g1(chart)
        self.assertEqual((report['N2.R09.baseline']['status'], report['N2.R10.baseline']['status']), ('pass', 'pass'))


class G1NotRun(unittest.TestCase):
    def test_a_missing_input_makes_the_rule_not_run_and_never_a_pass(self):
        data = g1_upstream()
        del data['ffbd']['functions']
        del data['flows']['entries']
        report = run_g1(g1_chart(), data)
        for rule_id in ('N2.R09', 'N2.R10', 'N2.R21', 'N2.R22'):
            entry = report[rule_id + '.baseline']
            self.assertEqual((entry['class'], entry['status'], entry.get('not_run')), ('stage', 'fail', True), rule_id)
            self.assertEqual(report[rule_id]['status'], 'pass')
        self.assertEqual(report['N2.R21.baseline']['evidence'], ['the ffbd file has no functions list'])
        self.assertEqual(report['N2.R22.baseline']['evidence'], ['the data-flows file has no entries list'])
        self.assertEqual((report['N2.R25']['status'], report['N2.R25']['evidence']), ('fail', ['/ffbd/functions: no top-level F.N function']))
        self.assertNotIn('not_run', report['N2.R25'])
        self.assertNotIn('not_run', report['N2.R24'])

    def test_an_ffbd_with_no_edge_list_fails_r24_and_r25_as_the_engine_refuses_it(self):
        data = g1_upstream()
        del data['ffbd']['arrows']
        report = run_g1(g1_chart(), data)
        self.assertEqual(report['N2.R25']['evidence'], ['/ffbd/arrows: no edge joins two top-level functions'])
        self.assertEqual(sorted(report['N2.R24']['evidence']), ['IF.01', 'IF.02', 'IF.03', 'IF.04'])
        for rule_id in ('N2.R24', 'N2.R25'):
            self.assertEqual(report[rule_id]['status'], 'fail')
            self.assertNotIn('not_run', report[rule_id])

    def test_a_legacy_connections_list_is_read_before_arrows(self):
        data = g1_upstream()
        data['ffbd']['connections'] = [{'from': 'F.1', 'to': 'F.4'}]
        report = run_g1(g1_chart(), data)
        self.assertEqual(sorted(report['N2.R24']['evidence']), ['IF.01', 'IF.02', 'IF.03', 'IF.04'])

    def test_an_edge_through_a_gate_is_not_adjacency_as_the_engine_derives_it(self):
        data = g1_upstream()
        data['ffbd']['arrows'] = [{'from': 'F.1', 'to': 'OR.1'}, {'from': 'OR.1', 'to': 'F.2'}] + data['ffbd']['arrows'][1:]
        self.assertEqual(run_g1(g1_chart(), data)['N2.R24']['evidence'], ['IF.01'])


class G1DirtyData(unittest.TestCase):
    def test_garbage_in_every_array_fails_rules_and_never_raises(self):
        for name, junk in (('numbers', [1, None, 'x']), ('empty objects', [{}, {}]), ('nested', [[], {'id': []}])):
            with self.subTest(name):
                chart = g1_chart()
                for key in ('rows', 'interfaces', 'subsystems', 'external_interfaces', 'system_flows', 'control_loops'):
                    chart[key] = list(junk)
                chart['project'] = 'x'
                chart['functions_axis'] = junk
                report = run_g1(chart)
                self.assertEqual(sorted(i for i in report if not i.endswith('.baseline')), sorted(RULE_IDS))
                for rule_id, rule in report.items():
                    self.assertFalse(any('check raised' in e for e in rule['evidence']), (rule_id, rule['evidence']))

    def test_a_chart_with_no_arrays_at_all_fails_the_stage_rules_that_name_them(self):
        report = run_g1({'_schema': 'module-7.n2-matrix.v1'})
        for rule_id, evidence in (('N2.R19', ['/rows']), ('N2.R39', ['/project/interface_type']), ('N2.R40', ['/system_flows']),
                                  ('N2.R46', ['/external_interfaces']), ('N2.R49', ['/subsystems'])):
            self.assertEqual(report[rule_id]['evidence'], evidence, rule_id)

    def test_r44_with_no_interface_names_that(self):
        chart = g1_chart()
        chart['interfaces'] = []
        self.assertEqual(run_g1(chart)['N2.R44']['evidence'], ['/interfaces: no interface to count'])

    def test_a_rule_that_raises_fails_itself_only(self):
        from unittest import mock
        with mock.patch.object(n2, 'build_rules', return_value=[('N2.R98', 'record', lambda ctx: 1 / 0),
                                                               ('N2.R99', 'stage', lambda ctx: [])]):
            report = run_g1(g1_chart())
        self.assertEqual(report['N2.R98.baseline']['status'], 'fail')
        self.assertIn('ZeroDivisionError', report['N2.R98.baseline']['evidence'][0])
        self.assertEqual(report['N2.R99']['status'], 'pass')


class G1ThroughTheCommand(unittest.TestCase):
    def test_check_reports_every_g1_rule_beside_the_older_rules(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        proc, report = Project(tmp).check()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(SC.report_problems(report), [])
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(report)
        rules = rules_of(report)
        self.assertEqual(sorted(i for i in rules if is_g1(i) and not i.endswith('.baseline')), sorted(RULE_IDS))
        for key in ['S1', 'S1.root', 'BLOCKED', 'BLOCKED.snapshot'] + [f'K{n}' for n in range(1, 17)]:
            self.assertIn('N2.' + key, rules)
        chart = load(Path(tmp) / 'copy' / f'n2-chart-{STAMP}.json')
        self.assertEqual(rules['N2.R07.baseline']['evidence'], [x['id'] for x in chart['interfaces']])
        self.assertEqual(rules['N2.R12']['evidence'], ['/_schema'])
        self.assertEqual(rules['N2.R19']['evidence'], ['/rows'])


TARGETS_FILE = HERE / 'fixtures' / 'n2-merge-targets.json'
STAGES_FILE = SKILLS / 'change' / 'stages.json'
CHART_NAME = f'n2-chart-{STAMP}.json'


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith('_')}


def fold_check(root, chart, changed):
    """Lay the merged chart out as a copy, with upstream copies, and run the contract check. Return the report."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    data = g1_upstream()
    copy = root / 'copy'
    copy.mkdir()
    dump(copy / CHART_NAME, chart)
    dump(copy / f'n2-spec-{STAMP}.json', {'_schema': 'prd.n2-spec.v1'})
    dump(copy / 'merge-provenance.json', {'_schema': 'prd.change-merge.v1', 'stage': 'n2', 'change_records': list(changed)})
    flags = []
    for stage, files in (('decomposition', {'decomposition-functions-v1-2026-11-12.json': {}, 'decomposition-plane-v1-2026-11-12.json': {}}),
                         ('ffbd', {'ffbd-v1-2026-11-12.json': data['ffbd']}), ('data-flows', {'data-flows-v1-2026-11-12.json': data['flows']})):
        (root / ('up-' + stage)).mkdir()
        for name, doc in files.items():
            dump(root / ('up-' + stage) / name, doc)
        flags += ['--upstream', f'{stage}={root / ("up-" + stage)}']
    proc = run('check', '--copy', str(copy), '--report', str(root / 'report.json'), *flags)
    assert proc.returncode in (0, 1), proc.stdout + proc.stderr
    return load(root / 'report.json')


def gate_view(old, new):
    """What gate.py measures. Stage rules weigh one per evidence item, and a rule that did not run on either side is left out."""
    skip = {r['rule_id'] for rep in (old, new) for r in rep['rules'] if r.get('not_run')}

    def weight(rep):
        return sum(max(1, len(r['evidence'])) for r in rep['rules'] if r['class'] == 'stage' and r['status'] == 'fail' and r['rule_id'] not in skip)

    blocked = sorted({r['rule_id'] for r in new['rules'] if r.get('not_run')} - {r['rule_id'] for r in old['rules'] if r.get('not_run')})
    record = [(r['rule_id'], r['evidence']) for r in new['rules'] if r['class'] == 'record' and r['status'] == 'fail']
    return weight(old), weight(new), blocked, record


def full_row(**more):
    return {'producer': 'F.1', 'consumer': 'F.2', 'payload_name': 'Order placed', 'data_flow_ref': 'DE.01', 'protocol': 'http-json',
            'sync_style': 'sync', 'criticality': 'high', **more}


REVISIONS = [
    {'id': 'IF.01', 'action': 'revise', 'up': ['CR-1', 'DE.01'], 'body': full_row()},
    {'id': 'IF-01', 'action': 'revise', 'up': ['CR-1', 'DE.01'], 'body': {'from': 'F.1', 'to': 'F.2', 'name': 'Order placed', 'data': 'An order',
                                                                       'protocol': 'http-json', 'criticality': 'high', 'endpoints_count': 2}},
    {'id': 'EXT-01', 'action': 'revise', 'up': ['CR-1', 'DE.03'], 'body': {'subsystem': 'F.1', 'external_actor': 'Customer', 'direction': 'inbound',
                                                                         'name': 'Order request', 'data': 'An order request', 'protocol': 'https',
                                                                         'from': 'Customer', 'to': 'F.1'}},
    {'id': 'SUB.F.1', 'action': 'revise', 'up': ['CR-1', 'F.1'], 'body': {'name': 'Take orders', 'description': 'It takes and checks each order.',
                                                                         'category': 'platform'}},
    {'id': 'SF-1', 'action': 'revise', 'up': ['CR-1', 'IF.01'], 'body': {'name': 'Order to plan', 'path': ['F.1', 'F.2', 'F.3'],
                                                                        'hops': ['IF-01', 'IF-02'], 'description': 'A parcel is ordered and planned.'}},
    {'id': 'CL-1', 'action': 'revise', 'up': ['CR-1', 'IF.04'], 'body': {'name': 'Retry', 'path': ['F.2', 'F.3', 'F.4', 'F.2'],
                                                                        'hops': ['IF-02', 'IF-03', 'IF-04'], 'description': 'A failed plan is retried twice.'}},
    {'id': 'PROJECT.interface_type', 'action': 'revise', 'up': ['CR-1'], 'body': {'value': 'design'}},
]
LANDS = {'IF-05': ('/interfaces', 'IF-05'), 'EXT-02': ('/external_interfaces', 'EXT-02'), 'IF.05': ('/rows', 'IF.05'),
         'SUB.F.5': ('/subsystems', 'F.5'), 'SF-2': ('/system_flows', 'SF-2'), 'CL-4': ('/control_loops', 'CL-4'),
         'PROJECT.qfd_target_endpoints': ('/project', 'qfd_target_endpoints'), 'IF.01': ('/rows', 'IF.01'), 'IF-01': ('/interfaces', 'IF-01'),
         'EXT-01': ('/external_interfaces', 'EXT-01'), 'SUB.F.1': ('/subsystems', 'F.1'), 'SF-1': ('/system_flows', 'SF-1'),
         'CL-1': ('/control_loops', 'CL-1'), 'PROJECT.interface_type': ('/project', 'interface_type'),
         'AXIS.F.5': ('/functions_axis', 'F.5')}


class FoldPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.examples = [t['_example'] for t in cls.proposal]

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runs = 0

    def merged(self, targets, record):
        chart = g1_chart()
        files = {CHART_NAME: chart}
        errors, changed, landed = [], [], []
        for t, name in self.MG.targets_for(targets, files, record['id']):
            landed.append(t['pointer'])
            self.MG.apply_record(files[name], name, t, record, errors)
            changed += [i for i in (record['id'], self.MG.element_id(t, record['id'])) if i not in changed]
        return chart, changed, landed, errors

    def report(self, chart, changed):
        self.runs += 1
        return fold_check(Path(self.tmp) / f'run{self.runs}', chart, changed)

    def test_every_example_is_accepted_by_apply(self):
        for record in self.examples + REVISIONS:
            with self.subTest(record['id'], action=record['action']):
                self.assertEqual(n2.contract_apply([record], None), [])

    def test_each_record_lands_where_the_rules_read_it_and_raises_no_failure(self):
        clean = self.report(g1_chart(), [])
        self.assertEqual([r['rule_id'] for r in clean['rules'] if r['class'] == 'record' and r['status'] == 'fail'], [])
        for record in self.examples + REVISIONS:
            with self.subTest(record['id'], action=record['action']):
                chart, changed, landed, errors = self.merged(self.targets, record)
                pointer, element = LANDS[record['id']]
                self.assertEqual((errors, landed), ([], [pointer]))
                held = chart[pointer[1:]]
                if isinstance(held, dict) or all(isinstance(e, str) for e in held):
                    self.assertIn(element, held)
                else:
                    self.assertEqual([e['id'] for e in held].count(element), 1)
                self.assertIn(record['id'], changed)
                self.assertIn(element, changed)
                before, after, blocked, record_failures = gate_view(clean, self.report(chart, changed))
                self.assertEqual(record_failures, [])
                self.assertEqual(blocked, [])
                self.assertLessEqual(after, before)

    def test_a_record_that_breaks_a_rule_is_caught_so_the_proof_can_fail(self):
        record = {**self.examples[2], 'body': {**self.examples[2]['body'], 'sync_style': 'push'}}
        chart, changed, _, errors = self.merged(self.targets, record)
        self.assertEqual(errors, [])
        record_failures = gate_view(self.report(g1_chart(), []), self.report(chart, changed))[3]
        self.assertEqual(record_failures, [('N2.R07', ['IF.05'])])
        record = {**self.examples[0], 'body': {k: v for k, v in self.examples[0]['body'].items() if k != 'endpoints_count'}}
        chart, changed, _, _ = self.merged(self.targets, record)
        before, after, _, _ = gate_view(self.report(g1_chart(), []), self.report(chart, changed))
        self.assertGreater(after, before)

    def test_the_stage_targets_are_kept_in_order(self):
        existing = load(STAGES_FILE)['merge_targets']['n2']
        self.assertEqual([t for t in self.targets if t in existing], existing)
        self.assertEqual(self.targets[:len(existing)], existing)

    def test_the_stage_list_holds_the_targets_that_land_every_example_record(self):
        live = load(STAGES_FILE)['merge_targets']['n2']
        self.assertEqual(live, self.targets)
        files = {CHART_NAME: g1_chart()}
        landed = {r['id']: [t['pointer'] for t, _ in self.MG.targets_for(live, files, r['id'])] for r in self.examples + REVISIONS}
        self.assertEqual(landed, {i: [LANDS[i][0]] for i in landed})

    def test_a_function_added_to_the_axis_and_a_row_that_uses_it_fold_together(self):
        live = load(STAGES_FILE)['merge_targets']['n2']
        axis = next(r for r in self.examples if r['id'] == 'AXIS.F.5')
        row = {'id': 'IF.06', 'action': 'add', 'up': ['CR-1', 'DE.03'], 'body': full_row(producer='F.4', consumer='F.5', payload_name='Plan done',
                                                                                          data_flow_ref='DE.03', criticality='low')}
        self.assertEqual(n2.contract_apply([axis, row], None), [])

        def fold(records):
            chart = g1_chart()
            del chart['interfaces']
            files, errors, changed = {CHART_NAME: chart}, [], []
            for r in records:
                for t, name in self.MG.targets_for(live, files, r['id']):
                    self.MG.apply_record(files[name], name, t, r, errors)
                    changed += [i for i in (r['id'], self.MG.element_id(t, r['id'])) if i not in changed]
            self.assertEqual(errors, [])
            return chart, changed

        clean = g1_chart()
        del clean['interfaces']
        base = self.report(clean, [])
        chart, changed = fold([axis, row])
        self.assertEqual(chart['functions_axis'], ['F.1', 'F.2', 'F.3', 'F.4', 'F.5'])
        self.assertEqual(chart['rows'][-1]['id'], 'IF.06')
        before, after, blocked, record_failures = gate_view(base, self.report(chart, changed))
        self.assertEqual((record_failures, blocked), ([], []))
        self.assertLessEqual(after, before)
        chart, changed = fold([row])
        before, after, _, record_failures = gate_view(base, self.report(chart, changed))
        self.assertEqual(record_failures, [('N2.R37', ['IF.06'])])
        self.assertGreater(after, before)

    def test_no_record_id_of_this_stage_belongs_to_another_stage(self):
        others = {stage: targets for stage, targets in load(STAGES_FILE)['merge_targets'].items() if stage != 'n2'}
        for record in self.examples + REVISIONS:
            for stage, targets in others.items():
                self.assertEqual([t['ids'] for t in targets if re.match(t['ids'], record['id'])], [], (record['id'], stage))

    def test_a_record_in_the_shape_of_a_chart_without_rows_cannot_fold(self):
        chart = g1_chart()
        del chart['rows']
        chart['interfaces'] = [{k: v for k, v in x.items() if k != 'endpoints_count'} for x in chart['interfaces']]
        record = self.examples[0]
        files = {CHART_NAME: chart}
        errors = []
        for t, name in self.MG.targets_for(self.targets, files, record['id']):
            self.MG.apply_record(files[name], name, t, record, errors)
        report = self.report(chart, ['IF-05'])
        failing = sorted(r['rule_id'] for r in report['rules'] if r['class'] == 'record' and r['status'] == 'fail')
        self.assertEqual(failing, ['N2.R01', 'N2.R02', 'N2.R03', 'N2.R04', 'N2.R05', 'N2.R07', 'N2.R21'])
        self.assertTrue(all(r['evidence'] == ['IF-05'] for r in report['rules'] if r['rule_id'] in failing))
        errors = []
        row = self.examples[2]
        for t, name in self.MG.targets_for(self.targets, files, row['id']):
            self.MG.apply_record(files[name], name, t, row, errors)
        self.assertEqual(len(errors), 1)
        self.assertIn('/rows, which the file lacks', errors[0])


class ApplyAgreesWithTheRules(unittest.TestCase):
    """apply refuses what a record rule or a rising stage rule would refuse at the gate, on the fields the stage owns."""

    def problems(self, example, **change):
        record = json.loads(json.dumps(example))
        for key, value in change.items():
            if value is DELETE:
                record['body'].pop(key, None)
            else:
                record['body'][key] = value
        return n2.contract_apply([record], None)

    @classmethod
    def setUpClass(cls):
        cls.example = {e['id']: e for e in (t['_example'] for t in load(TARGETS_FILE))}

    def test_a_module_7_row_is_checked_against_the_pinned_row_schema(self):
        row = self.example['IF.05']
        for field in ('producer', 'consumer', 'payload_name', 'data_flow_ref', 'protocol', 'sync_style', 'criticality'):
            problems = self.problems(row, **{field: DELETE})
            self.assertEqual(len(problems), 1, (field, problems))
            self.assertIn(f"IF.05: missing required field '{field}'", problems[0])
        self.assertTrue(self.problems(row, sync_style='push')[0].startswith('IF.05: field sync_style'))
        self.assertTrue(self.problems(row, criticality='urgent')[0].startswith('IF.05: field criticality'))
        self.assertEqual(self.problems(row, data_flow_ref=None), [])
        self.assertEqual(self.problems(row, invented=1), [])
        self.assertTrue(n2.contract_apply([{**row, 'id': 'IF.5'}], None))

    def test_an_interface_of_the_older_shape_needs_a_count_and_a_short_name_and_two_ends(self):
        interface = self.example['IF-05']
        self.assertIn("IF-05: missing required field 'endpoints_count'", self.problems(interface, endpoints_count=DELETE))
        self.assertTrue(self.problems(interface, endpoints_count='3'))
        self.assertTrue(self.problems(interface, name='x' * 26))
        self.assertTrue(self.problems(interface, name='  '))
        self.assertTrue(self.problems(interface, to='F.1'))
        self.assertEqual(self.problems(interface, name='x' * 25), [])

    def test_an_external_interface_needs_from_to_and_data(self):
        external = self.example['EXT-02']
        for field in ('from', 'to'):
            self.assertIn(f"EXT-02: missing required field '{field}'", self.problems(external, **{field: DELETE}))
        self.assertTrue(self.problems(external, data=' '))

    def test_a_subsystem_needs_a_statement_of_one_or_two_sentences(self):
        sub = self.example['SUB.F.5']
        self.assertEqual(self.problems(sub, description='It audits. It reports.'), [])
        self.assertTrue(self.problems(sub, description='It audits. It reports. It files.'))
        self.assertTrue(self.problems(sub, description=' '))
        self.assertTrue(self.problems(sub, category='planet'))

    def test_a_system_flow_and_a_control_loop_need_a_path_the_rules_can_walk(self):
        flow, loop = self.example['SF-2'], self.example['CL-4']
        self.assertIn("SF-2: missing required field 'path'", self.problems(flow, path=DELETE))
        self.assertTrue(self.problems(flow, path=['F.2']))
        self.assertTrue(self.problems(flow, hops=DELETE))
        self.assertTrue(self.problems(loop, path=['F.2', 'F.3', 'F.4']))
        self.assertTrue(self.problems(loop, path=['F.2', 'F.2']))
        self.assertTrue(self.problems(loop, path=DELETE))

    def test_a_project_value_has_the_type_the_rules_read(self):
        qfd = self.example['PROJECT.qfd_target_endpoints']
        self.assertEqual(self.problems(qfd, value=12), [])
        for bad in (0, -1, '10', True, None):
            self.assertTrue(self.problems(qfd, value=bad), bad)
        kind = {**qfd, 'id': 'PROJECT.interface_type'}
        self.assertEqual(self.problems(kind, value='design'), [])
        self.assertTrue(self.problems(kind, value='mixed'))
        self.assertTrue(n2.contract_apply([{**qfd, 'id': 'PROJECT.version'}], None))

    def test_an_axis_entry_is_added_or_retired_and_names_a_function(self):
        axis = self.example['AXIS.F.5']
        self.assertEqual(n2.contract_apply([axis], None), [])
        self.assertEqual(n2.contract_apply([{**axis, 'id': 'AXIS.F.5.2'}], None), [])
        self.assertEqual(n2.contract_apply([{'id': 'AXIS.F.5', 'action': 'retire', 'up': ['CR-1']}], None), [])
        self.assertEqual(n2.contract_apply([{**axis, 'action': 'revise'}], None), ['AXIS.F.5: an axis entry can be added or retired, not revised'])
        for bad in ('AXIS.5', 'AXIS.G.5', 'AXIS.F.x', 'AXIS.'):
            self.assertTrue(n2.contract_apply([{**axis, 'id': bad}], None), bad)
        self.assertTrue(n2.contract_apply([{k: v for k, v in axis.items() if k != 'body'}], None))

    def test_retire_records_of_every_new_kind_need_no_body(self):
        for rid in ('IF.05', 'SUB.F.5', 'SF-2', 'CL-4', 'PROJECT.qfd_target_endpoints', 'AXIS.F.5'):
            self.assertEqual(n2.contract_apply([{'id': rid, 'action': 'retire', 'up': ['CR-1']}], None), [], rid)


if __name__ == '__main__':
    unittest.main(verbosity=2)
