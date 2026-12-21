#!/usr/bin/env python3
"""Tests for the stage contract form of n2.py.

Run: python3 test_n2_contract.py
The proof that the older commands did not change reads the private example. It is in test_private_n2.py.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SKILLS = SKILL.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import diagram_geometry as G  # noqa: E402
import n2  # noqa: E402
import stage_contract as SC  # noqa: E402
import test_n2  # noqa: E402
SCRIPT = HERE / 'n2.py'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
STAMP = '20261113T000000Z'


def run(*args, env=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env)


def dump(path, doc):
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + '\n')


def load(path):
    return json.loads(Path(path).read_text())


UPSTREAM_FILES = {'functions': ('decomposition', 'decomposition-functions-v1-2026-11-12.json'),
                  'decomposition': ('decomposition', 'decomposition-plane-v1-2026-11-12.json'),
                  'ffbd': ('ffbd', 'ffbd-v1-2026-11-12.json'),
                  'flows': ('data-flows', 'data-flows-v1-2026-11-12.json')}


class Project:
    """A small n2 design in a temp folder: the upstream copies, a chart made by the older build command, and the n2 copy."""

    def __init__(self, root, tweak=None, pin=False):
        self.root = Path(root)
        spec, data, _ = test_n2.fixture()
        if tweak:
            tweak(spec, data)
        self.up = {stage: self.root / ('up-' + stage) for stage in ('decomposition', 'ffbd', 'data-flows')}
        spec['inputs'] = {}
        for key, (stage, name) in UPSTREAM_FILES.items():
            self.up[stage].mkdir(exist_ok=True)
            dump(self.up[stage] / name, data[key])
            spec['inputs'][key] = str(self.up[stage] / name)
        if pin:
            spec['source_hashes'] = {k: hashlib.sha256(Path(p).read_bytes()).hexdigest() for k, p in spec['inputs'].items()}
        dump(self.root / 'spec.json', spec)
        built = run('build', '--spec', str(self.root / 'spec.json'), '--out', str(self.root / 'out'))
        assert built.returncode in (0, 1), built.stdout + built.stderr
        self.copy = self.root / 'copy'
        self.copy.mkdir()
        shutil.copy(self.root / 'out' / 'n2-chart-v1.json', self.chart_path)
        shutil.copy(self.root / 'out' / 'n2-spec.json', self.spec_path)
        self.set_changed([])
        self.runs = 0

    chart_path = property(lambda self: self.copy / f'n2-chart-{STAMP}.json')
    spec_path = property(lambda self: self.copy / f'n2-spec-{STAMP}.json')
    chart = property(lambda self: load(self.chart_path))
    spec = property(lambda self: load(self.spec_path))

    def edit_chart(self, fn):
        chart = self.chart
        fn(chart)
        dump(self.chart_path, chart)

    def edit_spec(self, fn):
        spec = self.spec
        fn(spec)
        dump(self.spec_path, spec)

    def edit_upstream(self, key, fn):
        stage, name = UPSTREAM_FILES[key]
        doc = load(self.up[stage] / name)
        fn(doc)
        dump(self.up[stage] / name, doc)

    def set_changed(self, ids):
        dump(self.copy / 'merge-provenance.json', {'_schema': 'prd.change-merge.v1', 'stage': 'n2', 'change_records': ids})

    def upstream_args(self, skip=()):
        return [a for stage, path in self.up.items() if stage not in skip for a in ('--upstream', f'{stage}={path}')]

    def check(self, env=None, skip=(), report=None):
        self.runs += 1
        report = report or self.root / f'report-{self.runs}.json'
        proc = run('check', '--copy', str(self.copy), '--report', str(report), *self.upstream_args(skip), env=env)
        return proc, (load(report) if report.exists() else None)


def add_candidate_cell(spec, data):
    """Upstream gains a candidate cell from F.1 to F.3, which sorts between the two cells of the fixture."""
    data['flows']['entries'][0]['notes']['writes'] = ['parcels']
    extra = {**data['flows']['entries'][1], 'id': 'DE.04', 'notes': {'reads': ['parcels'], 'writes': []}}
    data['flows']['entries'].append(extra)
    data['functions']['functions'][2]['flows'] = ['DE.04']
    data['ffbd']['functions'][-1]['inputs'] = [{'kind': 'data_flow', 'ref': 'DE.04'}]


def rules_of(report):
    return {r['rule_id']: r for r in report['rules']}


def is_g1(rule_id):
    return rule_id.startswith('N2.R')


def older_counts(report):
    """The counts of the rules that existed before the G-1 rules, with the same one-per-evidence-item sum as the report."""
    out = {'record': 0, 'stage': 0}
    for r in report['rules']:
        if r['status'] == 'fail' and not is_g1(r['rule_id']):
            out[r['class']] += max(1, len(r['evidence']))
    return out


class ContractCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def project(self, **kw):
        return Project(self.tmp, **kw)

    def failing(self, report):
        return {r['rule_id'] for r in report['rules'] if r['status'] == 'fail'}

    def test_clean_copy_passes_and_the_report_follows_the_stage_report_schema(self):
        proc, report = self.project().check()
        # A copy built by the older builder is an n2_chart.v1 chart. The G-1 rules judge the n2-matrix names, so only they fail.
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(report)
        self.assertEqual([r['rule_id'] for r in report['rules'] if r['status'] == 'fail' and not is_g1(r['rule_id'])], [])
        self.assertEqual(older_counts(report), {'record': 0, 'stage': 0})
        self.assertEqual(report['stage'], 'n2')
        self.assertEqual(report['check_id'], hashlib.sha256(SCRIPT.read_bytes()).hexdigest())
        self.assertEqual(report['copy']['sha256'], SC.copy_sha256(str(self.tmp + '/copy')))
        ids = set(rules_of(report))
        for key in ['S1', 'S1.root', 'BLOCKED', 'BLOCKED.snapshot'] + [f'K{n}' for n in range(1, 17)]:
            self.assertIn('N2.' + key, ids)
        for rule in report['rules']:
            if not is_g1(rule['rule_id']):
                self.assertEqual(rule['guide_row'], rule['rule_id'].removesuffix('.baseline'), rule)

    def test_the_report_names_the_pinned_schema_file_with_its_commit_and_hash(self):
        _, report = self.project().check()
        schema = SKILL / 'references' / 'n2-chart.schema.json'
        matrix = SKILL / 'references' / 'n2-matrix.schema.json'
        self.assertEqual(report['sources'], [
            {'path': 'skills/n2/references/n2-chart.schema.json', 'commit': '1f8088524671d8ca2f049e28d72a332907cec4a3',
             'sha256': hashlib.sha256(schema.read_bytes()).hexdigest()},
            {'path': 'skills/n2/references/n2-matrix.schema.json',
             'commit': 'cfa37cd7', 'sha256': hashlib.sha256(matrix.read_bytes()).hexdigest()}])

    def test_a_bad_old_record_is_a_stage_failure_until_the_change_lists_it(self):
        project = self.project()
        project.edit_chart(lambda c: c['interfaces'][0].update(criticality='urgent'))
        project.set_changed(['IF-02'])
        proc, report = project.check()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(older_counts(report)['record'], 0)
        self.assertGreater(older_counts(report)['stage'], 0)
        rules = rules_of(report)
        self.assertEqual((rules['N2.S1']['class'], rules['N2.S1']['status']), ('record', 'pass'))
        self.assertEqual((rules['N2.S1.baseline']['class'], rules['N2.S1.baseline']['evidence']), ('stage', ['IF-01']))
        project.set_changed(['IF-01'])
        proc, report = project.check()
        self.assertEqual(proc.returncode, 1)
        self.assertGreater(older_counts(report)['record'], 0)
        rules = rules_of(report)
        self.assertEqual((rules['N2.S1']['class'], rules['N2.S1']['evidence']), ('record', ['IF-01']))
        self.assertEqual(rules['N2.K2']['evidence'], ['IF-01'])
        self.assertEqual(rules['N2.S1.baseline']['status'], 'pass')

    def test_each_older_check_still_fails_its_rule(self):
        cases = [
            ('missing cell', lambda c: c['interfaces'].pop(), {'N2.K2.other': ['/interfaces/IF-02'], 'N2.K7': None}),
            ('reversed external', lambda c: c['external_interfaces'][0].update(direction='outbound'), {'N2.K3.baseline': ['EXT-01']}),
            ('tampered gate condition', lambda c: c['interfaces'][0]['control'][0].update(gate_conditions=['Always']), {'N2.K2.baseline': ['IF-01']}),
            ('short arrow ledger', lambda c: c['arrow_ledger'].pop(), {'N2.K4': ['/arrow_ledger/A003']}),
            ('isolated function omitted', lambda c: c['subsystems'][2]['implements'].remove('F.3.1'), {'N2.K1': ['/subsystems/F.3']}),
            ('changed pin', lambda c: c['source_hashes'].update(ffbd='stale'), {'N2.K5': ['/source_hashes/ffbd']}),
            ('wrong fan count', lambda c: c['fan_counts'][0].update(out=9), {'N2.K6': ['/fan_counts/F.1']}),
            ('disconnected hops', lambda c: c['system_flows'][0].update(hops=['IF-01', 'IF-01']), {'N2.K7': None}),
            ('no system flow', lambda c: c.update(system_flows=[]), {'N2.K8': None}),
            ('no loop and no reason', lambda c: c.update(control_loops=[]), {'N2.K9': None}),
            ('forged ready', lambda c: c.update(ready=True), {'N2.K16': ['/ready']}),
            ('malformed interface id', lambda c: c['interfaces'][0].update(id='IF-1'),
             {'N2.S1.baseline': ['IF-1'], 'N2.K2.baseline': ['IF-1']}),
            ('field missing at the root', lambda c: c.pop('project_name'), {'N2.S1.root': None}),
        ]
        for name, mutate, expected in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                project = Project(tmp)
                project.edit_chart(mutate)
                proc, report = project.check()
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                rules = rules_of(report)
                for rule_id, evidence in expected.items():
                    self.assertEqual(rules[rule_id]['status'], 'fail', rule_id)
                    self.assertNotIn('not_run', rules[rule_id], rule_id)
                    if evidence is not None:
                        self.assertEqual(rules[rule_id]['evidence'], evidence, rule_id)

    def test_older_checks_that_read_the_spec_or_the_upstream_copies_still_fail_their_rules(self):
        def conflict(spec, data):
            data['flows']['entries'][0]['source'] = 'EXT.01'

        def unplaced(spec, data):
            data['functions']['direct_flows'].pop()

        def open_point(spec, data):
            spec['open_points'] = ['Decide the cut']

        def bad_witness(spec, data):
            spec['control_loops'][0]['witness_arrows'] = ['A001', 'A003']

        def unapproved(spec, data):
            data['functions']['cut_approved'] = False

        cases = [('candidate-only cell', add_candidate_cell, {'N2.K12': ['IF-02']}),
                 ('source conflict', conflict, {'N2.K11': None}),
                 ('unresolved placement', unplaced, {'N2.K15': ['DE.02']}),
                 ('open point', open_point, {'N2.K13': None}),
                 ('broken witness', bad_witness, {'N2.K14': ['CL-1 FAIL']}),
                 ('cut not approved', unapproved, {'N2.K10': None})]
        for name, tweak, expected in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                proc, report = Project(tmp, tweak=tweak).check()
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                rules = rules_of(report)
                for rule_id, evidence in expected.items():
                    self.assertEqual((rules[rule_id]['class'], rules[rule_id]['status']), ('stage', 'fail'), rule_id)
                    self.assertNotIn('not_run', rules[rule_id], rule_id)
                    if evidence is not None:
                        self.assertEqual(rules[rule_id]['evidence'], evidence, rule_id)

    def test_an_old_gap_is_a_failing_stage_rule_with_its_reason(self):
        project = self.project()
        project.edit_spec(lambda s: s.update(open_points=['Decide the cut']))
        _, report = project.check()
        rule = rules_of(report)['N2.K13']
        self.assertEqual((rule['class'], rule['status']), ('stage', 'fail'))
        self.assertNotIn('not_run', rule)
        self.assertIn('Decide the cut', ' '.join(rule['evidence']))

    def refused_upstream(self):
        project = self.project()
        project.edit_upstream('ffbd', lambda d: d['functions'].append(
            {'id': 'F.9.9', 'name': 'Extra', 'delves_to': None, 'inputs': [], 'outputs': []}))
        return project

    def test_a_derive_refusal_is_a_failing_rule_and_the_rules_that_need_it_are_not_run(self):
        proc, report = self.refused_upstream().check()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(report)
        rules = rules_of(report)
        self.assertEqual(rules['N2.BLOCKED']['status'], 'fail')
        self.assertNotIn('not_run', rules['N2.BLOCKED'])
        self.assertIn('Handoff and FFBD function sets differ', rules['N2.BLOCKED']['evidence'][0])
        reason = 'not evaluated: ' + rules['N2.BLOCKED']['evidence'][0]
        for key in ('K1', 'K2.baseline', 'K2.other', 'K3.baseline', 'K3.other', 'K4', 'K5', 'K6', 'K11', 'K16'):
            rule = rules['N2.' + key]
            self.assertEqual((rule['class'], rule['status'], rule.get('not_run'), rule['evidence']), ('stage', 'fail', True, [reason]), key)
        k7 = rules['N2.K7']
        self.assertEqual((k7['status'], k7.get('not_run')), ('fail', True))
        self.assertTrue(k7['evidence'][0].startswith('not evaluated: system_flows and control_loops'), k7)
        self.assertEqual(len(k7['evidence']), 1)
        for key in ('K2', 'K3'):
            self.assertEqual((rules['N2.' + key]['class'], rules['N2.' + key]['status']), ('record', 'pass'))
        for rule_id in ('N2.S1', 'N2.K8', 'N2.K9', 'N2.K10', 'N2.K14'):
            self.assertEqual(rules[rule_id]['status'], 'pass', rule_id)

    def test_a_hop_problem_found_while_derive_is_refused_is_a_normal_failure(self):
        project = self.refused_upstream()
        project.edit_chart(lambda c: c['system_flows'][0].update(hops=['IF-01', 'IF-01']))
        _, report = project.check()
        k7 = rules_of(report)['N2.K7']
        self.assertEqual(k7['status'], 'fail')
        self.assertNotIn('not_run', k7)
        self.assertEqual(k7['evidence'], ['SF-1: disconnected hops', 'SF-1: route differs from hops'])

    def test_only_rules_that_could_not_run_carry_the_not_run_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project(tmp, pin=True)
            project.edit_chart(lambda c: (c['interfaces'][0].update(criticality='urgent'), c.update(ready=True)))
            project.edit_spec(lambda s: s.update(open_points=['Decide the cut']))
            project.edit_upstream('flows', lambda d: d['entries'][0].update(description='Parcel label, changed'))
            _, report = project.check()
        failing = {r['rule_id'] for r in report['rules'] if r['status'] == 'fail'}
        self.assertGreaterEqual(len(failing), 6, failing)
        self.assertEqual([r['rule_id'] for r in report['rules'] if 'not_run' in r], [])

    def test_a_spec_pin_that_differs_from_the_upstream_copy_fails_a_rule_and_the_other_rules_still_run(self):
        project = self.project(pin=True)
        project.edit_upstream('flows', lambda d: d['entries'][0].update(description='Parcel label, changed'))
        proc, report = project.check()
        self.assertEqual(proc.returncode, 1)
        rules = rules_of(report)
        self.assertEqual(rules['N2.BLOCKED.snapshot']['evidence'], ['/source_hashes/flows'])
        self.assertEqual(rules['N2.BLOCKED']['status'], 'pass')
        self.assertIn('/source_hashes/flows', rules['N2.K5']['evidence'])
        self.assertEqual(rules['N2.K1']['status'], 'pass')

    def test_a_new_cell_under_the_next_free_id_fails_k2_with_every_shifted_id(self):
        # K2 compares interface IDs with the numbers derive gives in sorted pair order, so a cell a change adds
        # under the next free ID never equals the derived one, and every ID after its sorted place shifts.
        root = Path(self.tmp)
        (root / 'a').mkdir()
        (root / 'b').mkdir()
        old, new = Project(root / 'a'), Project(root / 'b', tweak=add_candidate_cell)
        cell = next(x for x in new.chart['interfaces'] if (x['from'], x['to']) == ('F.1', 'F.3'))
        old.edit_chart(lambda c: c['interfaces'].append({**cell, 'id': 'IF-03'}))
        old.up = new.up
        old.set_changed(['IF-03'])
        proc, report = old.check()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        rules = rules_of(report)
        self.assertEqual(rules['N2.K2']['evidence'], ['IF-03'])
        self.assertEqual(rules['N2.K2.baseline']['evidence'], ['IF-02'])
        self.assertGreater(report['counts']['record_failures'], 0)

    def test_a_check_that_raises_on_dirty_data_fails_its_own_rule_only(self):
        project = self.project()
        project.edit_chart(lambda c: c['interfaces'][0].pop('direct'))
        proc, report = project.check()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn('Traceback', proc.stderr)
        rules = rules_of(report)
        self.assertIn('KeyError', rules['N2.K7']['evidence'][0])
        self.assertNotIn('not_run', rules['N2.K7'])
        self.assertEqual(rules['N2.K8']['status'], 'pass')
        self.assertEqual(rules['N2.K2.baseline']['evidence'], ['IF-01'])

    def test_a_chart_that_is_not_a_chart_is_bad_input(self):
        project = self.project()
        dump(project.chart_path, [1, 2])
        proc, report = project.check()
        self.assertEqual((proc.returncode, report), (2, None))

    def test_a_missing_upstream_copy_is_bad_input_and_writes_no_report(self):
        for skip in ('decomposition', 'ffbd', 'data-flows'):
            with self.subTest(skip), tempfile.TemporaryDirectory() as tmp:
                proc, report = Project(tmp).check(skip=(skip,))
                self.assertEqual((proc.returncode, report), (2, None))
                self.assertIn(skip, proc.stderr)

    def test_a_missing_spec_in_the_copy_is_bad_input(self):
        project = self.project()
        project.spec_path.unlink()
        self.assertEqual(project.check()[0].returncode, 2)

    def test_a_missing_jsonschema_module_is_bad_input_not_a_gap(self):
        fake = Path(self.tmp) / 'fake'
        fake.mkdir()
        (fake / 'jsonschema.py').write_text('raise ImportError("the test removed jsonschema")\n')
        env = {**os.environ, 'PYTHONPATH': str(fake)}
        project = self.project()
        proc, report = project.check(env=env)
        self.assertEqual((proc.returncode, report), (2, None), proc.stdout + proc.stderr)
        self.assertIn('jsonschema module is missing', proc.stderr)
        old = run('check', '--spec', str(project.root / 'out' / 'n2-spec.json'), '--chart', str(project.root / 'out' / 'n2-chart-v1.json'), env=env)
        self.assertEqual(old.returncode, 1)
        self.assertEqual(json.loads(old.stdout)['checks'][0]['status'], 'GAP')

    def test_the_report_is_never_overwritten(self):
        project = self.project()
        report = project.root / 'fixed-report.json'
        self.assertEqual(project.check(report=report)[0].returncode, 1)
        before = report.read_bytes()
        self.assertEqual(project.check(report=report)[0].returncode, 2)
        self.assertEqual(report.read_bytes(), before)


class ContractApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        chart = Project(self.tmp).chart
        self.interface = {**{k: v for k, v in chart['interfaces'][0].items() if k != 'id'}, 'endpoints_count': 1}
        self.external = {**{k: v for k, v in chart['external_interfaces'][0].items() if k != 'id'}, 'from': 'Sender', 'to': 'F.1'}

    def record(self, rid, body, action='add', kind=None):
        return {'id': rid, 'action': action, 'kind': kind or ('interface' if rid.startswith('IF') else 'external_interface'),
                'up': ['CR-1', 'DE.01'], 'body': body}

    def test_good_records_pass(self):
        records = [self.record('IF-03', self.interface), self.record('EXT-02', self.external),
                   self.record('IF-01', self.interface, 'revise'),
                   {'id': 'EFF.n2.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'none'}},
                   {'id': 'IF-02', 'action': 'retire', 'up': ['CR-1']}]
        self.assertEqual(n2.contract_apply(records, None), [])

    def test_a_missing_required_field_is_named_with_its_record(self):
        body = {k: v for k, v in self.external.items() if k != 'data'}
        problems = n2.contract_apply([self.record('EXT-90', body)], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn('EXT-90', problems[0])
        self.assertIn("'data'", problems[0])

    def test_a_wrong_type_and_a_wrong_enum_name_the_field(self):
        problems = n2.contract_apply([self.record('IF-03', {**self.interface, 'criticality': 'urgent'}),
                                      self.record('EXT-02', {**self.external, 'direction': 'sideways'})], None)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(problems[0].startswith('IF-03:') and 'criticality' in problems[0], problems)
        self.assertTrue(problems[1].startswith('EXT-02:') and 'direction' in problems[1], problems)

    def test_the_record_id_is_checked_against_the_element_pattern_and_extra_fields_are_ignored(self):
        problems = n2.contract_apply([self.record('IF-3', {**self.interface, 'invented': 1}),
                                      self.record('IF-04', {**self.interface, 'invented': 1})], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('IF-3:') and 'id' in problems[0], problems)

    def test_the_element_schema_follows_the_id_prefix_not_the_kind(self):
        problems = n2.contract_apply([self.record('EXT-90', {k: v for k, v in self.external.items() if k != 'data'}, kind='interface')], None)
        self.assertEqual(len(problems), 1, problems)

    def test_shape_problems_come_first(self):
        problems = n2.contract_apply([{'id': 'F.1', 'action': 'add', 'up': ['CR-1'], 'body': {}},
                                      {'id': 'IF-03', 'action': 'add', 'body': self.interface}], None)
        self.assertTrue(any('F.1' in p and 'does not match' in p for p in problems), problems)
        self.assertTrue(any('IF-03' in p and 'up-links' in p for p in problems), problems)

    def test_a_missing_jsonschema_module_is_bad_input(self):
        from unittest import mock
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            with self.assertRaisesRegex(SC.BadInput, 'jsonschema module is missing'):
                n2.contract_apply([self.record('IF-03', self.interface)], None)

    def test_a_record_that_is_not_an_object_is_a_problem_not_a_crash(self):
        self.assertEqual(n2.contract_apply([1, self.record('IF-03', self.interface)], None), ['records/0 is not an object'])

    def test_stage_effect_and_retire_records_get_the_shape_check_only(self):
        self.assertEqual(n2.contract_apply([{'id': 'EFF.n2.CR-9', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None), [])
        self.assertEqual(n2.contract_apply([{'id': 'EFF.n2.CR-9', 'action': 'add', 'up': ['CR-1']}], None), ['EFF.n2.CR-9: no body'])

    def test_the_command_writes_a_delta_for_good_records_and_nothing_for_bad_ones(self):
        from test_change import Fixture, ORDER, CR_ID
        import links as L
        root = Path(self.tmp) / 'plans'
        root.mkdir()
        fixture = Fixture(str(root))
        for stage in ORDER[:ORDER.index('n2')]:
            fixture.write_delta(stage, [fixture.chain_record(stage)])
        manifest = root / 'change-links-fix-20261114T000000Z.json'
        fixture.manifest['project'] = 'fix'
        dump(manifest, fixture.manifest)
        dump(root / f'change-request-{CR_ID}-20261114T000000Z.json', fixture.cr)
        good, bad = root / 'good.json', root / 'bad.json'
        dump(good, [self.record('IF-03', self.interface)])
        dump(bad, [self.record('EXT-90', {k: v for k, v in self.external.items() if k != 'data'})])
        refused = run('apply', '--manifest', str(manifest), '--cr', CR_ID, '--records', str(bad), '--out-dir', str(root))
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertIn('EXT-90', refused.stdout)
        self.assertEqual(list(root.glob('change-delta-n2-*')), [])
        done = run('apply', '--manifest', str(manifest), '--cr', CR_ID, '--records', str(good), '--out-dir', str(root))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        deltas = list(root.glob('change-delta-n2-*'))
        self.assertEqual(len(deltas), 1)
        self.assertEqual(load(deltas[0])['records'][0]['id'], 'IF-03')


class ContractDraw(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    @unittest.skipUnless(shutil.which('npx'), 'draw needs npx for openflowkit')
    def test_the_drawing_carries_the_copy_hash(self):
        project = Project(self.tmp)
        out = project.root / 'n2-20261115T000000Z.openflow.json'
        proc = run('draw', '--copy', str(project.copy), '--out', str(out))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        doc = load(out)
        self.assertEqual(doc['source_sha256'], SC.copy_sha256(str(project.copy)))
        self.assertEqual(len(doc['pages']), 1)
        ids = {n['id'] for n in doc['pages'][0]['nodes']}
        self.assertTrue({'cell0x1', 'cell1x0', 'row0', 'col0'} <= ids, sorted(ids))

    def test_a_chart_that_cannot_be_drawn_is_bad_input_and_writes_nothing(self):
        project = Project(self.tmp)
        project.edit_chart(lambda c: c['interfaces'][0].pop('evidence_kind'))
        out = project.root / 'n2-20261115T000000Z.openflow.json'
        proc = run('draw', '--copy', str(project.copy), '--out', str(out))
        self.assertEqual(proc.returncode, 2)
        self.assertIn('cannot be drawn', proc.stderr)
        self.assertFalse(out.exists())


class UpstreamFileNames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.project = Project(self.tmp)
        self.ffbd_dir = self.project.up['ffbd']

    def test_an_upstream_file_with_no_stamp_in_its_name_is_read(self):
        os.replace(self.ffbd_dir / UPSTREAM_FILES['ffbd'][1], self.ffbd_dir / 'ffbd-v1.json')
        proc, report = self.project.check()
        self.assertNotIn('Traceback', proc.stderr)
        self.assertIsNotNone(report, proc.stdout + proc.stderr)

    def test_two_upstream_files_that_match_are_bad_input_naming_both(self):
        shutil.copy(self.ffbd_dir / UPSTREAM_FILES['ffbd'][1], self.ffbd_dir / 'ffbd-v1-2026-11-13.json')
        proc, report = self.project.check()
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn('Traceback', proc.stderr)
        self.assertIn('ffbd-v1-2026-11-12.json', proc.stderr)
        self.assertIn('ffbd-v1-2026-11-13.json', proc.stderr)


def drawn(project, name='n2-20261115T000000Z.openflow.json'):
    out = project.root / name
    proc = run('draw', '--copy', str(project.copy), '--out', str(out), '--viewer', 'excalidraw')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return load(out)


class DrawMatrix(unittest.TestCase):
    """The matrix drawing is the n2.ofk grid. These run without Node, with the Python scene builder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.scene = drawn(Project(self.tmp))

    def nodes(self):
        return self.scene['pages'][0]['nodes']

    def test_the_frame_title_area_is_empty(self):
        self.assertEqual(self.nodes()[0]['content']['label'], '')

    def test_a_drawing_of_the_chart_has_no_matrix_problem(self):
        self.assertEqual(n2.matrix_problems(self.scene, 3), [])

    def test_a_missing_matrix_cell_is_reported_by_id(self):
        self.scene['pages'][0]['nodes'] = [n for n in self.nodes() if n['id'] != 'cell1x0']
        problems = n2.matrix_problems(self.scene, 3)
        self.assertEqual(len(problems), 1)
        self.assertIn('cell1x0', problems[0])

    def test_a_cell_off_its_row_is_reported_by_id(self):
        cell = next(n for n in self.nodes() if n['id'] == 'cell1x2')
        cell['transform']['translation']['y'] += 165
        problems = n2.matrix_problems(self.scene, 3)
        self.assertEqual(len(problems), 1)
        self.assertIn('cell1x2', problems[0])

    def test_a_drawing_with_a_different_group_count_is_reported(self):
        self.assertNotEqual(n2.matrix_problems(self.scene, 4), [])

    def test_a_drawing_with_no_matrix_cells_is_reported(self):
        self.scene['pages'][0]['nodes'] = [n for n in self.nodes() if not n['id'].startswith('cell')]
        self.assertNotEqual(n2.matrix_problems(self.scene, 3), [])


@unittest.skipUnless(shutil.which('npx'), 'the real OpenFlowKit tool needs npx')
class DrawMatrixOnOpenFlowKit(unittest.TestCase):
    """The same drawing, laid out by the OpenFlowKit command line that a user's draw runs by default."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.project = Project(self.tmp)
        out = self.project.root / 'n2-20261115T000000Z.openflow.json'
        proc = run('draw', '--copy', str(self.project.copy), '--out', str(out), '--viewer', 'openflowkit')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.scene = load(out)
        self.nodes = self.scene['pages'][0]['nodes']

    def test_the_drawing_has_no_geometry_problem(self):
        self.assertEqual(G.check_geometry(self.scene), [])

    def test_the_drawing_has_no_matrix_problem(self):
        self.assertEqual(n2.matrix_problems(self.scene, 3), [])

    def test_the_frame_title_area_is_empty(self):
        self.assertEqual(self.nodes[0]['content']['label'], '')

    def test_the_frame_ends_within_a_margin_of_the_last_matrix_row(self):
        frame = self.nodes[0]
        bottom = max(n['transform']['translation']['y'] + n['size']['height'] for n in self.nodes[1:])
        self.assertLessEqual(frame['size']['height'], bottom + 100)

    def test_the_frame_ends_within_a_margin_of_the_last_matrix_column(self):
        frame = self.nodes[0]
        right = max(n['transform']['translation']['x'] + n['size']['width'] for n in self.nodes[1:])
        self.assertLessEqual(frame['size']['width'], right + 100)

    def test_openflowkit_validates_the_dsl_with_no_warning(self):
        dsl = self.project.root / 'out' / 'n2.ofk'
        proc = subprocess.run(['npx', '-y', 'openflowkit', 'validate', str(dsl)], capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotRegex(proc.stdout + proc.stderr, r'(?i)warn|last wins')


# The G-1 rules. The fixture is an n2-matrix document, with the keys the later phase rows read added beside it.

def g1_upstream():
    functions = [{'id': i, 'name': 'Function ' + i} for i in ('F.1', 'F.2', 'F.3', 'F.4', 'F.5', 'F.1.1', 'F.2.1')]
    arrows = [{'from': 'F.1.1', 'to': 'F.2.1'}, {'from': 'F.2', 'to': 'F.3'}, {'from': 'F.3', 'to': 'F.4'}, {'from': 'F.4', 'to': 'F.2'},
              {'from': 'F.1', 'to': 'F.3'}, {'from': 'F.4', 'to': 'F.5'}]
    return {'ffbd': {'_schema': 'module-3.ffbd.v1', 'functions': functions, 'arrows': arrows, 'logic_gates': []},
            'flows': {'entries': [{'id': 'DE.01', 'criticality': 'high'}, {'id': 'DE.02', 'criticality': 'medium'},
                                  {'id': 'DE.03', 'criticality': 'low'}]},
            'functions': {}, 'decomposition': {}}


def g1_chart():
    def row(n, producer, consumer, payload, ref, protocol, sync, criticality, **more):
        return {'id': f'IF.{n:02d}', 'producer': producer, 'consumer': consumer, 'payload_name': payload, 'data_flow_ref': ref,
                'protocol': protocol, 'sync_style': sync, 'criticality': criticality, **more}
    rows = [row(1, 'F.1', 'F.2', 'Order', 'DE.01', 'http-json', 'sync', 'high'),
            row(2, 'F.2', 'F.3', 'Quote', 'DE.02', 'in-process', 'async', 'medium'),
            row(3, 'F.3', 'F.4', 'Plan', None, 'event-bus', 'batch', 'low'),
            row(4, 'F.4', 'F.2', 'Result', 'DE.03', 'sse', 'streaming', 'critical', criticality_override_rationale='A failure stops billing.')]
    return {'_schema': 'module-7.n2-matrix.v1', '_output_path': 'plans/n2.json',
            '_upstream_refs': {'ffbd': 'plans/ffbd.json', 'data_flows': 'plans/data-flows.json'},
            'produced_at': '2026-11-15T00:00:00Z', 'produced_by': 'test', 'system_name': 'Parcel shop',
            'functions_axis': ['F.1', 'F.2', 'F.3', 'F.4'], 'rows': rows,
            # Keys of the c1v chart template. The module 7 matrix schema has no place for them, and the stage schema ignores unknown keys.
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
        n2.g1_rules(report, chart, data or g1_upstream(), jsonschema)
    return {r['rule_id']: r for r in report.rules}


RULE_IDS = [f'N2.R{n:02d}' for n in list(range(1, 20)) + [21, 22, 24, 25, 36, 37, 39, 40, 41, 42, 44, 45, 46, 47, 49, 51, 53]]
NO_RULE = [f'N2.R{n:02d}' for n in [20, 23, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 38, 43, 48, 50, 52]]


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


DELETE = object()


def drop_arrows(chart, data):
    data['ffbd']['arrows'] = []


def no_top_function(chart, data):
    data['ffbd']['functions'] = [f for f in data['ffbd']['functions'] if f['id'].count('.') > 1 or f['id'] == 'F.1.1']


def no_row(chart, data):
    chart['rows'] = []


def two_pair_dupes(chart, data):
    chart['interfaces'][1].update({'from': 'F.1', 'to': 'F.2'})


# (rule ID, what the mutation does, mutation, the evidence the rule must give)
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
        """The chart of the first design has no rows. Its IF- elements are the records of the stage, and they lack the module-7 fields."""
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
        # The older builder writes n2_chart.v1, so it has no module-7 fields. R07 names every interface.
        chart = load(Path(tmp) / 'copy' / f'n2-chart-{STAMP}.json')
        self.assertEqual(rules['N2.R07.baseline']['evidence'], [x['id'] for x in chart['interfaces']])
        self.assertEqual(rules['N2.R12']['evidence'], ['/_schema'])
        self.assertEqual(rules['N2.R19']['evidence'], ['/rows'])


# The fold path. One well-formed record of each kind is accepted by apply, lands where the rules read it in the merged
# chart, and raises no failure at the gate. scripts/fixtures/n2-merge-targets.json holds the targets that make it so.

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


# A revision carries a whole body. Each revises an element of the clean fixture.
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
# Where each record lands, and the element ID the merge reports it under.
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
        """The row reads F.5 as a listed subsystem only through the axis, because this chart has no interfaces list and no F.5 subsystem."""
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
        # The row alone ends outside the listed subsystems. The record rule R37 refuses it, and the stage rule R46 rises.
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
        """The chart has no rows. An IF- record lands in interfaces and is judged by the module-7 rules, and an IF. row has no list to land in."""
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
