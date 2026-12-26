#!/usr/bin/env python3
"""Tests for the stage contract form of n2.py (check, apply, draw).

Run: python3 test_n2_contract.py
G-1 rules and fold tests live in test_n2_g1.py.
The proof that the older commands did not change reads the private example. It is in test_private_n2.py.
"""
import hashlib
import json
import os
from pathlib import Path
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
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(report)
        self.assertEqual([r['rule_id'] for r in report['rules'] if r['status'] == 'fail' and not is_g1(r['rule_id'])], [])
        self.assertEqual(older_counts(report), {'record': 0, 'stage': 0})
        self.assertEqual(report['stage'], 'n2')
        self.assertEqual(report['check_id'], SC.compute_check_id(str(SCRIPT), n2.SPEC.schema_files))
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

    def record(self, rid, body, **opts):
        action = opts.get('action', 'add')
        kind = opts.get('kind') or ('interface' if rid.startswith('IF') else 'external_interface')
        return {'id': rid, 'action': action, 'kind': kind, 'up': ['CR-1', 'DE.01'], 'body': body}

    def test_good_records_pass(self):
        records = [self.record('IF-03', self.interface), self.record('EXT-02', self.external),
                   self.record('IF-01', self.interface, action='revise'),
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
