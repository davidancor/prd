"""Tests for the stage contract form of fmea.py: check, apply and draw.

Run from the skill directory: python3 scripts/test_fmea_contract.py
The proof that the older commands did not change reads the private example. It is in test_private_fmea.py.
"""
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = str(SKILL / 'scripts' / 'fmea.py')
PARCEL = SKILL / 'evals' / 'files' / 'parcel'
CHANGE_SCRIPTS = SKILL.parent / 'change' / 'scripts'
REPORT_SCHEMA = SKILL.parent / 'change' / 'references' / 'stage-report.schema.json'
PYTHON = sys.executable
sys.path.insert(0, str(SKILL / 'scripts'))
sys.path.insert(0, str(CHANGE_SCRIPTS))
import stage_contract as SC  # noqa: E402
import fmea as F  # noqa: E402
from test_fmea import fill  # noqa: E402


def run_old(*args):
    result = subprocess.run([PYTHON, SCRIPT, *map(str, args)], capture_output=True, text=True)
    return result.returncode, result.stdout


def c1v_scales(flat):
    """The parcel scales in the shape of the c1v rating scales file: levels with conditions, a list of criticality ranges and a detectability scale."""
    levels = lambda scale: [{'rating': int(k), 'label': f'Level {k}', 'conditions': [text]} for k, text in sorted(scale.items())]
    return {'_schema': flat['_schema'], 'version': flat['version'], 'baseline': flat['baseline'],
            'severity': {'scale_range': [1, 4], 'assignment_rule': 'Take the highest level that the effect meets one condition of.', 'levels': levels(flat['severity'])},
            'likelihood': {'scale_range': [1, 5], 'levels': levels(flat['likelihood'])},
            'rpn_matrix': {'formula': 'rpn = severity * likelihood', 'axes': {'x': 'severity', 'y': 'likelihood'}, 'cells': {f'L{l}_S{s}': s * l for l in range(1, 6) for s in range(1, 5)}},
            'criticality_ranges': [{'rpn_min': lo, 'rpn_max': hi, 'category': name} for name, (lo, hi) in flat['criticality_ranges'].items()],
            'detectability_scale': {'scale_range': [1, 5], 'direction': 'higher = harder to detect', 'levels': levels(flat['detectability'])}}


def residual_fixture():
    """A small fmea-residual.v1 artifact that holds every field of the pinned schema. Two rows: one new mode and one that survived."""
    row = {'id': 'FM.01', 'predecessor_ref': 'new', 'target_ref': {'kind': 'function', 'ref': 'F.1.1'},
           'form_refs': [{'form_id': 'FR.01', 'role': 'primary'}], 'decision_anchor': {'decision_node_id': 'DN.01', 'alternative_id': 'alt-a', 'architecture_vector_id': 'AV.01'},
           'failure_mode': 'The queue drops a parcel event.', 'potential_cause': 'The consumer acknowledges before it writes.', 'potential_effect': 'A parcel has no scan.',
           'severity': 3, 'likelihood': 2, 'detectability': 3, 'recoverability': 2, 'rpn': 6, 'weighted_rpn': 200.0, 'criticality_category': 'MEDIUM', 'flagged_high_rpn': True,
           'mitigation_status': 'partial', 'landed_controls': [{'kind': 'form', 'ref': 'FR.01', 'summary': 'The consumer writes first.'}], 'open_residual_risk': 'A crash between write and acknowledge repeats an event.'}
    survived = {**row, 'id': 'FM.02', 'predecessor_ref': 'FM.02', 'severity': 1, 'likelihood': 1, 'detectability': 1, 'rpn': 1, 'weighted_rpn': 100.0, 'criticality_category': 'LOW',
                'flagged_high_rpn': False, 'mitigation_status': 'none', 'landed_controls': []}
    del survived['decision_anchor'], survived['open_residual_risk']
    return {'_schema': 'module-8.fmea-residual.v1', '_output_path': 'fmea-residual-v1.json',
            '_upstream_refs': {'fmea_early': 'fmea-early-v1.json', 'decision_network': 'decision-network.json', 'form_function_map': 'form-function-map.json',
                               'interface_specs': 'interface-specs.json', 'rating_scales': 'rating-scales.json'},
            'produced_at': '2026-11-15T00:00:00Z', 'produced_by': 'test', 'system_name': 'Parcel', 'rating_scales_version': 'parcel-2026-01',
            'selected_architecture_id': 'AV.01', 'high_rpn_flag_threshold': 100, 'failure_modes': [row, survived],
            'summary': {'total': 2, 'new_modes': 1, 'surviving_modes': 1, 'flagged_high_rpn': 1,
                        'by_criticality': {'LOW': 1, 'MEDIUM LOW': 0, 'MEDIUM': 1, 'MEDIUM HIGH': 0, 'HIGH': 0}}}


class Project:
    """A small clean project built with the older commands: a copy of the stage, three upstream copies and a scales file.

    The spec is filled and reviewed, so every contract rule passes. Each test changes one thing and runs check.
    """

    UPSTREAM = {'n2': ('up-n2', 'n2-chart-fixture.json', 'n2-chart-v1.json'),
                'ffbd': ('up-ffbd', 'ffbd-v1-fixture.json', 'ffbd-v1.json'),
                'data-flows': ('up-flows', 'data-flows-v1-fixture.json', 'data-flows-v1.json')}

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix='fmea-contract-'))
        parcel = self.dir / 'parcel'
        shutil.copytree(PARCEL, parcel)
        inputs = ['--n2', parcel / 'n2-chart-v1.json', '--ffbd', parcel / 'ffbd-v1.json', '--flows', parcel / 'data-flows-v1.json',
                  '--scales', parcel / 'rating-scales.json', '--project-id', 'parcel']
        code, _ = run_old('init', *inputs, '--rulings', parcel / 'RULINGS.md', '--out', parcel / 'spec.json')
        assert code == 0
        self.spec = fill(json.loads((parcel / 'spec.json').read_text()))
        for row in self.spec['rows']:
            row['troubleshooting'] = f'Open the record of {row["id"]}, compare it with its source and rerun the step by hand.'
            row['failure_effects'] = [row['local_effect'], row['potential_effect']]  # the c1v name of the effects
            row['mmmme'] = row['cause_source']  # the c1v name of the cause source
        self.spec['reviews'] = [{'kind': 'independent', 'reviewer': 'fresh reader', 'date': '2026-01-12', 'row_ids': [r['id'] for r in self.spec['rows']], 'changed': [], 'summary': 'Read every row.'}]
        self.scales = self.dir / 'scales.json'
        self.scales.write_text(json.dumps(c1v_scales(json.loads((parcel / 'rating-scales.json').read_text()))))
        self.residual = residual_fixture()
        self.rulings = parcel / 'RULINGS.md'
        self.up = {}
        for stage, (folder, name, source) in self.UPSTREAM.items():
            (self.dir / folder).mkdir()
            shutil.copy(parcel / source, self.dir / folder / name)
            self.up[stage] = self.dir / folder
        self.count = 0

    def pin(self, spec):
        first = lambda stage: sorted(self.up[stage].glob('*.json'))[0]
        spec['source_hashes'] = {'n2': SC.sha256_bytes(first('n2')), 'ffbd': SC.sha256_bytes(first('ffbd')),
                                 'flows': SC.sha256_bytes(first('data-flows')), 'scales': SC.sha256_bytes(self.scales)}

    def copy_of(self, spec, changed=(), residual=True):
        """A new copy folder holding the spec and the residual file. changed lists the record IDs the open change touches.

        residual is True for the fixture file, a dict for another file, or None for a copy that holds no residual file."""
        self.count += 1
        folder = self.dir / f'copy-{self.count}'
        folder.mkdir()
        self.pin(spec)
        (folder / 'fmea-spec-20261113T000000Z.json').write_text(json.dumps(spec))
        if residual is not None:
            (folder / 'fmea-residual-risks-20261113T000000Z.json').write_text(json.dumps(self.residual if residual is True else residual))
        (folder / 'merge-provenance.json').write_text(json.dumps({'_schema': 'prd.change-merge.v1', 'stage': 'fmea', 'change_records': list(changed), 'applied': [], 'sources': []}))
        return folder

    def check(self, spec=None, changed=(), **opts):
        scales = opts.get('scales', True)
        rulings = opts.get('rulings')
        upstream = opts.get('upstream', True)
        python = opts.get('python')
        flags = opts.get('flags', ())
        folder = opts.get('folder')
        residual = opts.get('residual', True)
        spec = copy.deepcopy(self.spec) if spec is None else spec
        folder = folder or self.copy_of(spec, changed, residual)
        self.count += 1
        report = self.dir / f'report-{self.count}.json'
        cmd = [PYTHON, '-I', '-S'] if python == 'isolated' else [PYTHON]
        cmd += [SCRIPT, 'check', '--copy', folder, '--report', report]
        if upstream:
            for stage, path in self.up.items():
                cmd += ['--upstream', f'{stage}={path}']
        if scales:
            cmd += ['--scales', self.scales]
        if rulings:
            cmd += ['--rulings', rulings]
        result = subprocess.run([str(c) for c in cmd + list(flags)], capture_output=True, text=True)
        return result, (json.loads(report.read_text()) if report.exists() else None)

    def draw(self, spec=None):
        spec = copy.deepcopy(self.spec) if spec is None else spec
        folder = self.copy_of(spec)
        out = self.dir / 'fmea-20261115T000000Z.openflow.json'
        cmd = [PYTHON, SCRIPT, 'draw', '--copy', folder, '--out', out, '--scales', self.scales]
        for stage, path in self.up.items():
            cmd += ['--upstream', f'{stage}={path}']
        return subprocess.run([str(c) for c in cmd], capture_output=True, text=True), out, folder

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def failing(report):
    return {r['rule_id'] for r in report['rules'] if r['status'] == 'fail'}


def rule(report, rule_id):
    return next(r for r in report['rules'] if r['rule_id'] == rule_id)


def not_run(report):
    """The rules the report marks as not judged, by rule ID."""
    return {r['rule_id']: r for r in report['rules'] if r.get('not_run')}


def rule_ids(report):
    return {r['rule_id'] for r in report['rules']}


class ContractCheck(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.cleanup)

    def test_clean_project_passes_and_the_report_follows_the_schema(self):
        import jsonschema
        result, report = self.p.check()
        self.assertEqual((result.returncode, failing(report)), (0, set()), result.stdout + result.stderr)
        self.assertEqual((report['verdict'], report['counts']), ('pass', {'record_failures': 0, 'stage_failures': 0}))
        jsonschema.validate(report, json.loads(REPORT_SCHEMA.read_text()))
        ids = {r['rule_id'] for r in report['rules']}
        self.assertTrue({'FMEA.PINS', 'FMEA.K2', 'FMEA.K3', 'FMEA.K4', 'FMEA.K5', 'FMEA.K6', 'FMEA.K7', 'FMEA.K8', 'FMEA.K9', 'FMEA.K10', 'FMEA.K11', 'FMEA.K12',
                         'FMEA.K13', 'FMEA.K14', 'FMEA.K15', 'FMEA.K16', 'FMEA.K6B', 'FMEA.S1'} <= ids, ids)
        self.assertEqual(report['sources'][0]['path'], 'skills/fmea/references/fmea-early.schema.json')
        self.assertEqual(report['sources'][0]['commit'], 'cfa37cd79d778854d2f3af6edaef6958569cffed')
        self.assertEqual(report['sources'][0]['sha256'], '9022d4c9cd523dee3229956f01c21956a4ffbaddd1e5285445c50b2b33b2ca55')
        self.assertEqual(report['check_id'], SC.compute_check_id(SCRIPT, F.SPEC.schema_files))

    def test_check_opens_no_path_pinned_in_the_spec(self):
        spec = copy.deepcopy(self.p.spec)
        spec['inputs'] = {k: f'/nonexistent/{k}.json' for k in spec['inputs']}
        spec['rulings_file'] = '/nonexistent/REGISTER.md'
        result, report = self.p.check(spec)
        self.assertEqual((result.returncode, failing(report)), (0, set()), result.stdout + result.stderr)

    def test_a_bad_old_row_is_a_baseline_failure_and_a_bad_changed_row_is_a_record_failure(self):
        spec = copy.deepcopy(self.p.spec)
        spec['rows'][0]['likelihood_basis'] = 'Likely.'
        row_id = spec['rows'][0]['id']
        result, report = self.p.check(spec, changed=[spec['rows'][1]['id']])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(report['counts']['record_failures'], 0)
        self.assertGreater(report['counts']['stage_failures'], 0)
        self.assertIn(row_id, rule(report, 'FMEA.K6.baseline')['evidence'])
        self.assertEqual(rule(report, 'FMEA.K6')['evidence'], [])
        result, report = self.p.check(spec, changed=[row_id])
        self.assertEqual(result.returncode, 1)
        self.assertGreater(report['counts']['record_failures'], 0)
        self.assertEqual(rule(report, 'FMEA.K6')['evidence'], [row_id])
        self.assertEqual(rule(report, 'FMEA.K6B')['evidence'], [row_id])

    def test_each_older_check_still_fails_its_own_rule(self):
        base = self.p.spec
        mutations = {}

        def mutation(name, expected, change):
            spec = copy.deepcopy(base)
            change(spec)
            mutations[name] = (expected, spec)

        interface = next(r for r in base['rows'] if r['target']['kind'] == 'interface')
        mutation('K2 invented exchange', {'FMEA.K2.baseline', 'FMEA.K3'}, lambda s: s['rows'][s['rows'].index(next(r for r in s['rows'] if r['id'] == interface['id']))].update(exchanges=['an exchange the chart does not hold']))
        mutation('K3 row removed', {'FMEA.K3'}, lambda s: s.update(rows=[r for r in s['rows'] if r['target']['kind'] != 'loop']))
        mutation('K4 parked gap', {'FMEA.K4'}, lambda s: s.update(rows=[r for r in s['rows'] if r['target']['ref'] != 'CL-1'], gaps=[{'kind': 'loop', 'ref': 'CL-1', 'reason': 'Waiting for the re-route rule.'}]))
        mutation('K5 severity out of range', {'FMEA.K5.baseline', 'FMEA.R007.baseline'}, lambda s: s['rows'][0].update(severity=9))
        mutation('K6 short basis', {'FMEA.K6.baseline', 'FMEA.K6B.baseline'}, lambda s: s['rows'][0].update(likelihood_basis='Likely.'))
        mutation('K7 baseline missing', {'FMEA.K7'}, lambda s: s.update(baseline=''))
        mutation('K8 repeated cause', {'FMEA.K8.baseline'}, lambda s: s['rows'].append(dict(s['rows'][0], id='FM.99')))
        mutation('K9 block scoring', {'FMEA.K9'}, lambda s: [r.update(severity=3, likelihood=3, detectability=3) for r in s['rows']])
        mutation('K10 owner words without a rulings file', {'FMEA.K10.baseline'}, lambda s: (s['rows'][0].update(owner_review={'date': '2026-01-12', 'words': 'unlikely'}), s.update(rulings_file=None)))
        mutation('K11 no independent review', {'FMEA.K11'}, lambda s: s.update(reviews=[]))
        mutation('K14 no adjusted risk', {'FMEA.K14.baseline'}, lambda s: s['rows'][0].update(adjusted_severity=None, adjusted_likelihood=None))
        mutation('K15 unknown cause source', {'FMEA.K15.baseline'}, lambda s: s['rows'][0].update(cause_source='Software'))
        for name, (expected, spec) in mutations.items():
            with self.subTest(name):
                result, report = self.p.check(spec)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertTrue(expected <= failing(report), (expected, failing(report)))

    def test_k16_fails_a_checklist_item_with_no_test(self):
        spec = copy.deepcopy(self.p.spec)
        row = next(r for r in spec['rows'] if r['cause_source'] == 'Method')
        row['status'] = 'checklist'
        row['candidate_mitigation'] = []
        result, report = self.p.check(spec, changed=[row['id']])
        self.assertEqual(rule(report, 'FMEA.K16')['evidence'], [row['id']])
        self.assertEqual(result.returncode, 1)

    def test_a_changed_input_is_one_pins_failure_naming_the_input(self):
        n2 = self.p.up['n2'] / 'n2-chart-fixture.json'
        doc = json.loads(n2.read_text())
        doc['project_name'] = 'renamed'
        spec = copy.deepcopy(self.p.spec)
        folder = self.p.copy_of(spec)
        n2.write_text(json.dumps(doc))
        result, report = self.p.check(folder=folder)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(rule(report, 'FMEA.PINS'), {**rule(report, 'FMEA.PINS'), 'class': 'stage', 'status': 'fail', 'evidence': ['n2']})
        self.assertEqual(failing(report), {'FMEA.PINS'})

    def test_a_pin_stays_current_when_the_provenance_shows_no_record_touched_the_file(self):
        n2 = self.p.up['n2'] / 'n2-chart-fixture.json'
        pinned = SC.sha256_bytes(n2)
        n2.write_text(json.dumps(json.loads(n2.read_text()), indent=1) + '\n')
        spec = copy.deepcopy(self.p.spec)
        folder = self.p.copy_of(spec)
        prov = {'sources': [{'path': '/baseline/n2-chart-fixture.json', 'sha256': pinned}], 'applied': []}
        (self.p.up['n2'] / 'merge-provenance.json').write_text(json.dumps(prov))
        spec_file = next(folder.glob('fmea-spec-*.json'))
        doc = json.loads(spec_file.read_text())
        doc['source_hashes']['n2'] = pinned
        spec_file.write_text(json.dumps(doc))
        result, report = self.p.check(folder=folder)
        self.assertEqual((result.returncode, failing(report)), (0, set()), result.stdout)
        prov['applied'] = [{'id': 'IF-9', 'action': 'add', 'artifact': 'n2-chart-fixture.json'}]
        (self.p.up['n2'] / 'merge-provenance.json').write_text(json.dumps(prov))
        result, report = self.p.check(folder=folder)
        self.assertEqual(rule(report, 'FMEA.PINS')['evidence'], ['n2'])

    def test_a_row_the_register_cannot_hold_is_a_failing_rule_and_no_crash(self):
        spec = copy.deepcopy(self.p.spec)
        row = spec['rows'][0]
        row['candidate_mitigation'] = [{'id': 'M1'}]
        result, report = self.p.check(spec, changed=[row['id']])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(rule(report, 'FMEA.K13')['evidence'], [row['id']])
        self.assertNotIn('FMEA.S1', failing(report))

    def test_a_schema_error_at_the_root_is_its_own_stage_rule(self):
        spec = copy.deepcopy(self.p.spec)
        for row in spec['rows']:
            row.update(severity=None)
        result, report = self.p.check(spec)
        self.assertEqual(result.returncode, 1)
        root = rule(report, 'FMEA.S1.root')
        self.assertEqual((root['class'], root['status']), ('stage', 'fail'))
        self.assertTrue(any('failure_modes' in e for e in root['evidence']), root)

    def test_missing_scales_leave_the_banded_rules_not_run(self):
        result, report = self.p.check(scales=False)
        self.assertEqual(result.returncode, 1)
        # The G-1 rules that read the scales file or the bands are not run beside the three older ones.
        self.assertEqual(set(not_run(report)), {'FMEA.S1.baseline', 'FMEA.S1.root', 'FMEA.K12.baseline', 'FMEA.R011.baseline', 'FMEA.R018', 'FMEA.R092', 'FMEA.R094',
                                                'FMEA.R096', 'FMEA.R098.baseline', 'FMEA.R102'})
        for r in not_run(report).values():
            self.assertEqual((r['class'], r['status'], len(r['evidence'])), ('stage', 'fail', 1))
            self.assertIn('--scales', r['evidence'][0])
        for rule_id in ['FMEA.S1', 'FMEA.K12', 'FMEA.R011', 'FMEA.R098']:
            r = rule(report, rule_id)
            self.assertEqual((r['class'], r['status'], r['evidence'], 'not_run' in r), ('record', 'pass', [], False))
        self.assertEqual(report['counts'], {'record_failures': 0, 'stage_failures': 10})
        _, full = self.p.check()
        self.assertEqual(rule_ids(report), rule_ids(full))

    def test_a_rule_that_ran_and_failed_is_never_marked_not_run(self):
        result, report = self.p.check()
        self.assertEqual(not_run(report), {})
        spec = copy.deepcopy(self.p.spec)
        spec['reviews'] = []
        spec['gaps'] = [{'kind': 'loop', 'ref': 'CL-1', 'reason': 'Waiting for the re-route rule.'}]
        spec['rows'][0]['likelihood_basis'] = 'Likely.'
        spec['rows'][0]['severity'] = 9
        result, report = self.p.check(spec, changed=[spec['rows'][0]['id']])
        self.assertTrue({'FMEA.K4', 'FMEA.K11', 'FMEA.K6', 'FMEA.R007', 'FMEA.K5'} <= failing(report), failing(report))
        self.assertEqual(not_run(report), {})

    def test_owner_words_need_the_rulings_file_and_are_not_run_without_the_flag(self):
        spec = copy.deepcopy(self.p.spec)
        words = 'this is unlikely in a pilot'
        spec['rows'][2]['owner_review'] = {'date': '2026-01-12', 'words': words}
        result, report = self.p.check(spec)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(set(not_run(report)), {'FMEA.K10.baseline'})
        r = rule(report, 'FMEA.K10.baseline')
        self.assertEqual((r['class'], r['status'], len(r['evidence'])), ('stage', 'fail', 1))
        self.assertIn('--rulings', r['evidence'][0])
        self.assertIn(spec['rows'][2]['id'], r['evidence'][0])
        record = rule(report, 'FMEA.K10')
        self.assertEqual((record['class'], record['status'], 'not_run' in record), ('record', 'pass', False))
        spec['rows'][3]['owner_review'] = {'date': '2026-01-12', 'words': ''}
        _, with_empty = self.p.check(spec)
        self.assertEqual(set(not_run(with_empty)), {'FMEA.K10.baseline'})
        result, report = self.p.check(spec, rulings=self.p.rulings)
        self.assertEqual(not_run(report), {})
        self.assertEqual(rule_ids(report), rule_ids(with_empty))
        spec['rows'][3].pop('owner_review')
        result, report = self.p.check(spec, rulings=self.p.rulings)
        self.assertIn(spec['rows'][2]['id'], rule(report, 'FMEA.K10.baseline')['evidence'])
        with open(self.p.rulings, 'a') as f:
            f.write(f'| D-2 | Risk | RULED | "{words}" |\n')
        result, report = self.p.check(spec, rulings=self.p.rulings)
        self.assertEqual((result.returncode, failing(report)), (0, set()), result.stdout)

    def test_a_row_aimed_at_an_external_the_upstream_lacks_names_that_row(self):
        spec = copy.deepcopy(self.p.spec)
        row = next(r for r in spec['rows'] if r['target']['kind'] == 'external')
        row['target']['ref'] = 'EXT-84'
        result, report = self.p.check(spec, changed=[row['id']])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(rule(report, 'FMEA.K2')['evidence'], [row['id']])

    def test_k6b_fails_a_rated_row_without_a_basis_and_leaves_an_unrated_row_to_k5(self):
        spec = copy.deepcopy(self.p.spec)
        spec['rows'][0]['detectability_basis'] = ''
        spec['rows'][1]['detectability'] = None
        result, report = self.p.check(spec, changed=[r['id'] for r in spec['rows'][:2]])
        self.assertEqual(rule(report, 'FMEA.K6B')['evidence'], [spec['rows'][0]['id']])
        self.assertIn(spec['rows'][1]['id'], rule(report, 'FMEA.K5')['evidence'])

    def test_a_spec_with_keys_missing_fails_its_rules_and_never_raises(self):
        spec = copy.deepcopy(self.p.spec)
        del spec['rows'][0]['target']
        del spec['rows'][1]['potential_cause']
        del spec['rows'][1]['likelihood_basis']
        del spec['rows'][1]['failure_mode']
        spec['rows'][2]['owner_review'] = 'owner said so'
        spec['rows'][3]['exchanges'] = None
        spec['rows'][4]['candidate_mitigation'] = None
        spec['gaps'] = ['loose text']
        spec['reviews'] = ['loose text']
        spec['baseline'] = None
        del spec['system_name']
        result, report = self.p.check(spec, changed=[r['id'] for r in spec['rows']])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertIn(spec['rows'][0]['id'], rule(report, 'FMEA.K2')['evidence'])
        self.assertIn(spec['rows'][1]['id'], rule(report, 'FMEA.K6')['evidence'])
        self.assertIn(spec['rows'][2]['id'], rule(report, 'FMEA.K10')['evidence'])
        self.assertIn('FMEA.K7', failing(report))

    def test_missing_jsonschema_is_bad_input_and_writes_no_report(self):
        result, report = self.p.check(python='isolated')
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('the jsonschema module is missing', result.stderr)
        self.assertIsNone(report)

    def test_a_missing_upstream_copy_is_bad_input(self):
        result, report = self.p.check(upstream=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn('n2', result.stderr)
        self.assertIsNone(report)

    def rename_upstream(self, stage, name):
        folder = self.p.up[stage]
        source = next(folder.glob('*.json'))
        renamed = folder.parent / f'{folder.name}-renamed'
        renamed.mkdir()
        shutil.copy(source, renamed / name)
        self.p.up[stage] = renamed

    def test_check_reads_an_ffbd_copy_that_holds_the_unstamped_name(self):
        self.rename_upstream('ffbd', 'ffbd-v1.json')
        result, report = self.p.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(failing(report), set())

    def test_check_reads_a_data_flows_copy_that_holds_the_unstamped_name(self):
        self.rename_upstream('data-flows', 'data-flows-v1.json')
        result, report = self.p.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(failing(report), set())

    def test_check_names_both_files_when_an_ffbd_copy_holds_an_unstamped_and_a_stamped_file(self):
        shutil.copy(self.p.up['ffbd'] / 'ffbd-v1-fixture.json', self.p.up['ffbd'] / 'ffbd-v1.json')
        result, report = self.p.check()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ffbd-v1.json', result.stderr)
        self.assertIn('ffbd-v1-fixture.json', result.stderr)
        self.assertIsNone(report)

    def test_check_names_both_files_when_a_data_flows_copy_holds_two_stamped_files(self):
        shutil.copy(self.p.up['data-flows'] / 'data-flows-v1-fixture.json', self.p.up['data-flows'] / 'data-flows-v1-other.json')
        result, report = self.p.check()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('data-flows-v1-fixture.json', result.stderr)
        self.assertIn('data-flows-v1-other.json', result.stderr)
        self.assertIsNone(report)

    def test_a_report_is_never_overwritten(self):
        folder = self.p.copy_of(copy.deepcopy(self.p.spec))
        result, report = self.p.check(folder=folder)
        self.assertEqual(result.returncode, 0)
        name = self.p.dir / f'report-{self.p.count}.json'
        cmd = [PYTHON, SCRIPT, 'check', '--copy', folder, '--report', name, '--scales', self.p.scales] + [x for s, p in self.p.up.items() for x in ('--upstream', f'{s}={p}')]
        again = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
        self.assertEqual(again.returncode, 2)
        self.assertIn('refusing to overwrite', again.stderr)

    def test_a_blocked_input_becomes_bad_input_never_a_traceback(self):
        (self.p.up['ffbd'] / 'ffbd-v1-fixture.json').write_text(json.dumps({'_schema': 'x'}))
        result, report = self.p.check()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertIn('functions', result.stderr)

    def test_a_null_text_field_fails_its_row_and_does_not_end_the_check(self):
        spec = copy.deepcopy(self.p.spec)
        row = next(r for r in spec['rows'] if r['detectability'] < 4)
        row['detectability_basis'] = None
        row['detection_method'] = None
        result, report = self.p.check(spec, changed=[row['id']])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(rule(report, 'FMEA.K6')['evidence'], [row['id']])
        self.assertEqual(rule(report, 'FMEA.K6B')['evidence'], [row['id']])

    def test_a_scales_file_with_a_hole_fails_the_schema_rule_on_the_rows_it_leaves_without_a_band(self):
        scales = json.loads(self.p.scales.read_text())
        scales['criticality_ranges'] = [r for r in scales['criticality_ranges'] if r['category'] != 'LOW']
        self.p.scales.write_text(json.dumps(scales))
        result, report = self.p.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        # The hole fails the schema rule on the rows without a band. The G-1 rules that read the bands or the ranges fail beside it.
        self.assertEqual(failing(report), {'FMEA.S1.baseline', 'FMEA.R011.baseline', 'FMEA.R094', 'FMEA.R102'})
        self.assertEqual(rule(report, 'FMEA.K12')['status'], 'pass')

    def test_an_upstream_cell_with_a_key_missing_is_bad_input_never_a_traceback(self):
        n2 = self.p.up['n2'] / 'n2-chart-fixture.json'
        doc = json.loads(n2.read_text())
        del doc['interfaces'][0]['from']
        n2.write_text(json.dumps(doc))
        result, report = self.p.check()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertIn('from', result.stderr)
        self.assertIsNone(report)

    def test_the_older_check_command_is_still_the_older_command(self):
        spec_path = self.p.dir / 'parcel' / 'spec-filled.json'
        spec_path.write_text(json.dumps(self.p.spec))
        code, out = run_old('check', '--spec', spec_path)
        self.assertEqual((code, json.loads(out)['verdict']), (0, 'PASS'))
        unreviewed = copy.deepcopy(self.p.spec)
        unreviewed['reviews'] = []
        spec_path.write_text(json.dumps(unreviewed))
        code, out = run_old('check', '--spec', spec_path)
        self.assertEqual((code, [c['id'] for c in json.loads(out)['not_passing']]), (1, ['K11']))


class ContractApply(unittest.TestCase):
    """apply needs a manifest and a change request, so these tests borrow the project fixture of the change tests."""

    def setUp(self):
        from test_change import Fixture
        self.tmp = Path(tempfile.mkdtemp(prefix='fmea-apply-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        f = Fixture(str(self.tmp))
        f.manifest['project'] = 'fix'
        f.cr['entry_stages'] = ['fmea']
        self.manifest = self.tmp / 'change-links-fix-20261114T000000Z.json'
        self.manifest.write_text(json.dumps(f.manifest))
        (self.tmp / 'change-request-CR-1-20261114T000000Z.json').write_text(json.dumps(f.cr))
        self.out = self.tmp / 'plans'
        self.out.mkdir()
        shutil.copy(self.tmp / 'change-request-CR-1-20261114T000000Z.json', self.out)
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        row = {k: v for k, v in self.project.spec['rows'][0].items() if k != 'id'}
        self.good = {'id': 'FM.50', 'action': 'add', 'kind': 'failure_mode', 'up': ['CR-1'], 'body': row}
        self.count = 0

    def apply(self, records):
        self.count += 1
        path = self.tmp / f'records-{self.count}.json'
        path.write_text(json.dumps(records))
        result = subprocess.run([PYTHON, SCRIPT, 'apply', '--manifest', str(self.manifest), '--cr', 'CR-1', '--records', str(path), '--out-dir', str(self.out)], capture_output=True, text=True)
        return result, sorted(self.out.glob('change-delta-fmea-*.json'))

    def test_a_good_record_is_accepted_and_the_delta_is_written(self):
        result, deltas = self.apply([self.good])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(deltas), 1)
        self.assertEqual(json.loads(deltas[0].read_text())['records'][0]['id'], 'FM.50')

    def test_extra_fields_are_ignored_as_zod_ignores_them(self):
        good = copy.deepcopy(self.good)
        good['body'].update(legacy_id='FM-E-001', cause_source_why='A provider retries.')
        result, _ = self.apply([good])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_missing_required_field_is_named_with_the_record_id(self):
        bad = copy.deepcopy(self.good)
        del bad['body']['severity']
        result, deltas = self.apply([bad])
        self.assertEqual(result.returncode, 1)
        self.assertIn('FM.50', result.stdout)
        self.assertIn('severity', result.stdout)
        self.assertEqual(deltas, [])

    def test_a_score_out_of_range_and_a_bad_target_kind_are_named(self):
        high = copy.deepcopy(self.good)
        high['body']['severity'] = 9
        odd = dict(copy.deepcopy(self.good), id='FM.51')
        odd['body']['target'] = {'kind': 'bogus', 'ref': 'F.1'}
        result, deltas = self.apply([high, odd])
        self.assertEqual(result.returncode, 1)
        self.assertIn('FM.50: severity', result.stdout)
        self.assertIn('FM.51: target/kind', result.stdout)
        self.assertEqual(deltas, [])

    def test_a_score_that_is_not_an_integer_is_named(self):
        bad = copy.deepcopy(self.good)
        bad['body']['likelihood'] = 'often'
        result, _ = self.apply([bad])
        self.assertEqual(result.returncode, 1)
        self.assertIn('FM.50: likelihood is not an integer', result.stdout)

    def test_an_id_below_two_digits_breaks_the_pinned_pattern(self):
        bad = dict(self.good, id='FM.5')
        result, _ = self.apply([bad])
        self.assertEqual(result.returncode, 1)
        self.assertIn('FM.5', result.stdout)

    def test_a_stage_effect_record_gets_only_the_shape_check(self):
        effect = {'id': 'EFF.fmea.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'No FMEA record changes.'}}
        result, deltas = self.apply([effect])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(deltas), 1)

    def test_the_old_effect_id_shape_is_refused(self):
        effect = {'id': 'FME.CR-8', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-8'], 'body': {'effect': 'No FMEA record changes.'}}
        result, _ = self.apply([effect])
        self.assertEqual(result.returncode, 1)
        self.assertIn('FME.CR-8', result.stdout)

    def test_a_retire_record_needs_no_body(self):
        result, _ = self.apply([{'id': 'FM.50', 'action': 'retire', 'kind': 'failure_mode', 'up': ['CR-1']}])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_jsonschema_is_bad_input(self):
        path = self.tmp / 'r.json'
        path.write_text(json.dumps([self.good]))
        result = subprocess.run([PYTHON, '-I', '-S', SCRIPT, 'apply', '--manifest', str(self.manifest), '--cr', 'CR-1', '--records', str(path), '--out-dir', str(self.out)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('the jsonschema module is missing', result.stderr)


@unittest.skipUnless(shutil.which('npx'), 'draw converts DSL with npx')
class ContractDraw(unittest.TestCase):
    def test_draw_writes_one_page_per_frame_and_stamps_the_copy_hash(self):
        p = Project()
        self.addCleanup(p.cleanup)
        result, out, folder = p.draw()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        scene = json.loads(out.read_text())
        self.assertEqual(scene['source_sha256'], SC.copy_sha256(folder))
        groups = json.loads((p.up['n2'] / 'n2-chart-fixture.json').read_text())['subsystems']
        self.assertEqual(len(scene['pages']), len(groups) + 1)
        self.assertEqual(len({page['name'] for page in scene['pages']}), len(scene['pages']))
        self.assertTrue(all(page['nodes'] for page in scene['pages']))

    def test_draw_without_scales_is_bad_input(self):
        p = Project()
        self.addCleanup(p.cleanup)
        folder = p.copy_of(copy.deepcopy(p.spec))
        cmd = [PYTHON, SCRIPT, 'draw', '--copy', str(folder), '--out', str(p.dir / 'fmea-20261115T000000Z.openflow.json')] + [x for s, q in p.up.items() for x in ('--upstream', f'{s}={q}')]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--scales', result.stderr)


if __name__ == '__main__':
    unittest.main()
