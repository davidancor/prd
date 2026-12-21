"""Tests for the G-1 rules of fmea.py check. Run from the skill directory: python3 scripts/test_fmea_g1.py

The clean fixture of test_fmea_contract.Project passes every rule. Each case breaks it in the one way a rule forbids and asserts that rule fails.
The tests read no file outside this repository.
"""
import copy
import json
import re
import unittest
from pathlib import Path

from test_fmea_contract import CHANGE_SCRIPTS, Project, failing, not_run, rule, rule_ids  # noqa: F401  (importing it puts the change scripts on the path)
import fmea as F
import merge as MG

SKILL = Path(__file__).resolve().parent.parent
PROPOSAL = SKILL / 'scripts' / 'fixtures' / 'fmea-merge-targets.json'
STAGES = SKILL.parent / 'change' / 'stages.json'
SCRIPT = (SKILL / 'scripts' / 'fmea.py').read_text()
# Rule ID: class. 49 rules. The other 59 rows of the section have no rule, and checks.md says why. The guide_row of a rule is its ID.
G1 = {
    'R001': 'record', 'R002': 'record', 'R003': 'record', 'R004': 'record',
    'R005': 'record', 'R006': 'record', 'R007': 'record', 'R008': 'record',
    'R009': 'record', 'R010': 'record', 'R011': 'record', 'R012': 'record',
    'R016': 'stage', 'R018': 'stage', 'R019': 'stage',
    'R021': 'record', 'R022': 'record', 'R023': 'record', 'R024': 'record',
    'R025': 'record', 'R026': 'record', 'R027': 'record', 'R028': 'record',
    'R029': 'record', 'R030': 'record', 'R031': 'record', 'R032': 'record',
    'R033': 'record', 'R034': 'record', 'R035': 'stage', 'R036': 'stage',
    'R037': 'stage', 'R038': 'stage', 'R039': 'stage',
    'R087': 'stage', 'R088': 'record',
    'R089': 'record', 'R090': 'record',
    'R092': 'stage',
    'R094': 'stage',
    'R095': 'record', 'R096': 'stage',
    'R097': 'record', 'R098': 'record',
    'R099': 'record', 'R100': 'record',
    'R101': 'stage', 'R102': 'stage',
    'R103': 'record',
}
RESIDUAL_RULES = [f'R{n:03}' for n in range(21, 40)]
NEEDS_SCALES = {'R011', 'R018', 'R092', 'R094', 'R096', 'R098', 'R102'}


def g1_ids(report):
    return {r['rule_id'] for r in report['rules'] if re.fullmatch(r'FMEA\.R\d{3}(\.baseline)?', r['rule_id'])}


def first(spec, kind=None):
    return next(r for r in spec['rows'] if kind is None or r['target']['kind'] == kind)


def set_row(**fields):
    """A spec mutation: change fields of the first row. Returns the IDs of the rows the open change touches."""
    def go(spec):
        first(spec).update(fields)
        return [first(spec)['id']]
    return go


def set_target(**fields):
    def go(spec):
        row = first(spec, 'function')
        row['target'] = {**row['target'], **fields}
        return [row['id']]
    return go


def set_scales(path, value=None, delete=False):
    """A scales mutation: set or delete a nested key. path is a list of keys and list indexes."""
    def go(scales):
        node = scales
        for key in path[:-1]:
            node = node[key]
        if delete:
            del node[path[-1]]
        else:
            node[path[-1]] = value
    return go


def set_residual(row=0, **fields):
    def go(doc):
        doc['failure_modes'][row].update(fields)
    return go


def set_doc(**fields):
    def go(doc):
        doc.update(fields)
    return go


def block_scores(spec):
    for row in spec['rows']:
        row.update(severity=3, likelihood=3, detectability=3)
    return [r['id'] for r in spec['rows']]


def no_loops(spec):
    spec['rows'] = [r for r in spec['rows'] if r['target']['kind'] != 'loop']


def retire_all(spec):
    for row in spec['rows']:
        row['status'] = 'retired'


def drop_system_name(spec):
    del spec['system_name']


def make_high_without_action(spec):
    row = first(spec)
    row.update(severity=4, likelihood=5, candidate_mitigation=[])
    return [row['id']]


# Each case: (rule ID, where the mutation applies, mutation). A spec mutation may return the IDs of the changed rows.
CASES = [
    ('R001', 'spec', set_row(id='FM.5')),
    ('R002', 'spec', set_target(kind='bogus')),
    ('R003', 'spec', set_target(ref='F.99.99')),
    ('R004', 'spec', set_row(failure_mode='')),
    ('R005', 'spec', set_row(potential_cause='')),
    ('R006', 'spec', set_row(potential_effect='')),
    ('R007', 'spec', set_row(severity=9)),
    ('R008', 'spec', set_row(likelihood=9)),
    ('R009', 'spec', set_row(detectability=9)),
    ('R010', 'spec', set_row(rpn=99)),
    ('R011', 'spec', set_row(criticality_category='HIGH')),
    ('R012', 'spec', set_row(candidate_mitigation=[{'summary': 5}])),
    ('R016', 'spec', drop_system_name),
    ('R018', 'scales', set_scales(['version'], delete=True)),
    ('R019', 'spec', retire_all),
    ('R021', 'residual', set_residual(id='FM.5')),
    ('R022', 'residual', set_residual(predecessor_ref='old')),
    ('R023', 'residual', set_residual(form_refs=[])),
    ('R024', 'residual', lambda doc: doc['failure_modes'][0]['form_refs'][0].update(role='lead')),
    ('R025', 'residual', lambda doc: doc['failure_modes'][0].pop('decision_anchor')),
    ('R026', 'residual', set_residual(severity=9)),
    ('R027', 'residual', set_residual(recoverability=9)),
    ('R028', 'residual', set_residual(rpn=99)),
    ('R029', 'residual', set_residual(weighted_rpn=1.0)),
    ('R030', 'residual', set_residual(criticality_category='SEVERE')),
    ('R031', 'residual', set_residual(flagged_high_rpn=False)),
    ('R032', 'residual', set_residual(mitigation_status='maybe')),
    ('R033', 'residual', set_residual(landed_controls=[{'kind': 'memo', 'ref': 'FR.01'}])),
    ('R034', 'residual', set_residual(open_residual_risk='')),
    ('R035', 'residual', set_doc(_schema='module-8.fmea-early.v1')),
    ('R036', 'residual', set_doc(selected_architecture_id='AV1')),
    ('R037', 'residual', set_doc(high_rpn_flag_threshold=0)),
    ('R038', 'residual', set_doc(failure_modes=[])),
    ('R039', 'residual', lambda doc: doc['summary'].pop('total')),
    ('R087', 'spec', no_loops),
    ('R088', 'spec', set_row(failure_effects=[])),
    ('R089', 'spec', set_row(potential_cause=['a first cause', 'a second cause'])),
    ('R090', 'spec', set_row(mmmme='Software')),
    ('R092', 'scales', set_scales(['severity', 'assignment_rule'], delete=True)),
    ('R094', 'scales', lambda scales: scales['criticality_ranges'].pop()),
    ('R095', 'spec', block_scores),
    ('R096', 'scales', lambda scales: scales['detectability_scale']['levels'].pop()),
    ('R097', 'spec', set_row(detectability=None)),
    ('R098', 'spec', make_high_without_action),
    ('R099', 'spec', set_row(adjusted_severity=None)),
    ('R100', 'spec', set_row(corrective_action_effort='a lot of work')),
    ('R101', 'spec', set_row(adjusted_likelihood=None)),
    ('R102', 'spec', set_row(adjusted_likelihood=None)),
    ('R103', 'spec', set_row(troubleshooting='')),
]


class G1Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project()

    @classmethod
    def tearDownClass(cls):
        cls.p.cleanup()

    def run_case(self, where, mutation):
        """Apply one mutation to a fresh copy of the fixture and run check. Returns the report."""
        spec, residual, scales = copy.deepcopy(self.p.spec), copy.deepcopy(self.p.residual), json.loads(self.p.scales.read_text())
        changed = []
        if where == 'spec':
            changed = mutation(spec) or []
        elif where == 'residual':
            mutation(residual)
        else:
            mutation(scales)
        original = self.p.scales.read_text()
        try:
            self.p.scales.write_text(json.dumps(scales))
            result, report = self.p.check(spec, changed=changed, residual=residual)
        finally:
            self.p.scales.write_text(original)
        self.assertIsNotNone(report, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        return result, report, changed

    def test_the_table_covers_the_forty_nine_rules(self):
        self.assertEqual(len(G1), 49)
        self.assertEqual({rid for rid, _, _ in CASES}, set(G1))
        self.assertEqual(len(CASES), 49)

    def test_clean_fixture_passes_every_rule_and_each_rule_reports_its_guide_row(self):
        result, report = self.p.check()
        self.assertEqual((result.returncode, failing(report), not_run(report)), (0, set(), {}), result.stdout + result.stderr)
        found = {r['rule_id']: r for r in report['rules']}
        for rid, rule_class in G1.items():
            with self.subTest(rid):
                r = found[f'FMEA.{rid}']
                self.assertEqual((r['guide_row'], r['class'], r['status']), (f'FMEA.{rid}', rule_class, 'pass'))
                if rule_class == 'record':
                    self.assertEqual(found[f'FMEA.{rid}.baseline']['guide_row'], f'FMEA.{rid}')
        self.assertEqual({i.split('.baseline')[0] for i in g1_ids(report)}, {f'FMEA.{rid}' for rid in G1})
        self.assertNotIn('FMEA.R1', rule_ids(report))
        self.assertIn('FMEA.K6B', rule_ids(report))

    def test_each_rule_fails_on_the_one_thing_it_forbids(self):
        for rid, where, mutation in CASES:
            with self.subTest(rid):
                result, report, changed = self.run_case(where, mutation)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                rule_class = G1[rid]
                self.assertEqual(not_run(report), {}, f'{rid} must run, not be marked not run')
                if rule_class == 'record':
                    # A changed spec row fails the record rule. A residual row of the open change would too, but this fixture changes none, so it counts under the baseline rule.
                    name = f'FMEA.{rid}' if where == 'spec' else f'FMEA.{rid}.baseline'
                    got = rule(report, name)
                    self.assertEqual(got['status'], 'fail', (rid, got))
                    self.assertTrue(got['evidence'], (rid, got))
                    if where == 'spec':
                        self.assertTrue(set(got['evidence']) <= set(changed), (rid, got['evidence'], changed))
                    else:
                        self.assertTrue(all(e.startswith('RES.FM.') for e in got['evidence']), got['evidence'])
                else:
                    self.assertEqual(rule(report, f'FMEA.{rid}')['status'], 'fail', rid)
                    self.assertTrue(rule(report, f'FMEA.{rid}')['evidence'], rid)
                if where != 'spec':
                    self.assertEqual(rule(report, f'FMEA.{rid}')['class'], rule_class)

    def test_a_rule_fails_only_the_rows_it_names(self):
        spec = copy.deepcopy(self.p.spec)
        victim = first(spec)
        victim['troubleshooting'] = ''
        result, report = self.p.check(spec, changed=[victim['id']])
        self.assertEqual(rule(report, 'FMEA.R103')['evidence'], [victim['id']])
        self.assertEqual(rule(report, 'FMEA.R103.baseline')['evidence'], [])
        other = copy.deepcopy(self.p.spec)
        other['rows'][1]['troubleshooting'] = ''
        result, report = self.p.check(other, changed=[victim['id']])
        self.assertEqual(rule(report, 'FMEA.R103')['evidence'], [])
        self.assertEqual(rule(report, 'FMEA.R103.baseline')['evidence'], [other['rows'][1]['id']])

    def test_a_checklist_row_is_not_judged_as_a_register_row(self):
        spec = copy.deepcopy(self.p.spec)
        row = first(spec)
        row.update(status='checklist', severity=None, likelihood=None, detectability=None, troubleshooting='', adjusted_severity=None, local_effect='', failure_mode='')
        result, report = self.p.check(spec, changed=[row['id']])
        for r in report['rules']:
            if re.fullmatch(r'FMEA\.R\d{3}(\.baseline)?', r['rule_id']):
                self.assertNotIn(row['id'], r['evidence'], r['rule_id'])

    def test_the_unrated_active_row_fails_the_rating_rules(self):
        spec = copy.deepcopy(self.p.spec)
        row = first(spec)
        row.update(severity=None, likelihood=None)
        result, report = self.p.check(spec, changed=[row['id']])
        for rid in ['R007', 'R008', 'R010', 'R011']:
            self.assertEqual(rule(report, f'FMEA.{rid}')['evidence'], [row['id']], rid)
        self.assertEqual(rule(report, 'FMEA.R101')['evidence'], [row['id']])

    def test_without_scales_exactly_the_rules_that_read_them_are_not_run(self):
        result, report = self.p.check(scales=False)
        marked = {r['rule_id'] for r in not_run(report).values()}
        wanted = {f'FMEA.{rid}' + ('.baseline' if G1[rid] == 'record' else '') for rid in NEEDS_SCALES}
        self.assertEqual({m for m in marked if re.fullmatch(r'FMEA\.R\d{3}(\.baseline)?', m)}, wanted)
        self.assertEqual(marked - wanted, {'FMEA.S1.baseline', 'FMEA.S1.root', 'FMEA.K12.baseline'})
        for rid in NEEDS_SCALES:
            if G1[rid] == 'record':
                self.assertEqual((rule(report, f'FMEA.{rid}')['status'], 'not_run' in rule(report, f'FMEA.{rid}')), ('pass', False))
        for r in not_run(report).values():
            self.assertEqual((r['class'], r['status'], len(r['evidence'])), ('stage', 'fail', 1))
            self.assertIn('--scales', r['evidence'][0])
        self.assertEqual(rule_ids(report), rule_ids(self.p.check()[1]))

    def test_without_a_residual_file_the_nineteen_residual_rules_are_not_run(self):
        result, report = self.p.check(residual=None)
        self.assertEqual(result.returncode, 1)
        marked = {r['rule_id'] for r in not_run(report).values()}
        wanted = {f'FMEA.{rid}' + ('.baseline' if G1[rid] == 'record' else '') for rid in RESIDUAL_RULES}
        self.assertEqual(marked, wanted)
        for r in not_run(report).values():
            self.assertIn('fmea-residual-risks', r['evidence'][0])
        self.assertEqual(rule_ids(report), rule_ids(self.p.check()[1]))

    def test_an_early_shaped_file_in_the_residual_slot_fails_the_schema_rule_and_every_field_rule_still_runs(self):
        early = {'_schema': 'module-8.fmea-early.v1', '_output_path': 'fmea-early-v1.json', 'failure_modes': [{'id': 'FM.01', 'severity': 2, 'likelihood': 2, 'rpn': 4}]}
        result, report = self.p.check(residual=early)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(not_run(report), {})
        self.assertEqual(rule(report, 'FMEA.R035')['status'], 'fail')
        self.assertEqual(rule(report, 'FMEA.R022.baseline')['evidence'], ['RES.FM.01'])
        self.assertEqual(rule(report, 'FMEA.R021.baseline')['evidence'], [])

    def test_the_residual_fixture_is_valid_under_the_pinned_schema_and_the_rules_agree_with_it(self):
        import jsonschema
        schema = json.loads((SKILL / 'references' / 'fmea-residual.schema.json').read_text())
        jsonschema.Draft7Validator(schema).validate(self.p.residual)
        doc = copy.deepcopy(self.p.residual)
        doc['failure_modes'][0]['severity'] = 9
        self.assertTrue(list(jsonschema.Draft7Validator(schema).iter_errors(doc)))
        _, report = self.p.check(residual=doc)
        self.assertEqual(rule(report, 'FMEA.R026.baseline')['status'], 'fail')

    def test_the_flag_and_the_weighted_rpn_follow_the_code_of_the_schema_file(self):
        doc = copy.deepcopy(self.p.residual)
        row = doc['failure_modes'][1]
        row.update(severity=2, likelihood=1, detectability=1, rpn=2, weighted_rpn=200.0, criticality_category='LOW', flagged_high_rpn=True)
        _, report = self.p.check(residual=doc)
        self.assertEqual(failing(report) & {f'FMEA.R0{n}.baseline' for n in range(21, 40)}, set())
        row['flagged_high_rpn'] = False
        _, report = self.p.check(residual=doc)
        self.assertEqual(rule(report, 'FMEA.R031.baseline')['evidence'], ['RES.FM.02'])
        doc['high_rpn_flag_threshold'] = 250
        doc['failure_modes'][0]['flagged_high_rpn'] = False
        _, report = self.p.check(residual=doc)
        self.assertEqual(rule(report, 'FMEA.R031.baseline')['evidence'], [])

    def test_a_residual_file_that_is_not_an_object_is_bad_input(self):
        folder = self.p.copy_of(copy.deepcopy(self.p.spec), residual=['not', 'an', 'object'])
        result, report = self.p.check(folder=folder)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIsNone(report)

    def test_a_residual_row_that_is_not_an_object_fails_its_rules_and_never_raises(self):
        doc = copy.deepcopy(self.p.residual)
        doc['failure_modes'].append('loose text')
        result, report = self.p.check(residual=doc)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        for rid in ['R021', 'R023', 'R026', 'R032']:
            self.assertIn('RES.#2', rule(report, f'FMEA.{rid}.baseline')['evidence'], rid)

    def test_scales_in_the_flat_shape_fail_the_c1v_shape_rules_and_still_band_the_rows(self):
        flat = {'_schema': 'fmea_rating_scales.v1', 'version': 'flat', 'severity': {'1': 'a', '2': 'b', '3': 'c', '4': 'd'},
                'likelihood': {str(n): 'x' for n in range(1, 6)}, 'detectability': {str(n): 'y' for n in range(1, 6)}, 'rpn': 'severity times likelihood',
                'criticality_ranges': {'HIGH': [15, 20], 'MEDIUM HIGH': [9, 14], 'MEDIUM': [5, 8], 'MEDIUM LOW': [3, 4], 'LOW': [1, 2]}}
        original = self.p.scales.read_text()
        try:
            self.p.scales.write_text(json.dumps(flat))
            result, report = self.p.check()
        finally:
            self.p.scales.write_text(original)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual({r for r in failing(report) if re.fullmatch(r'FMEA\.R\d{3}', r)}, {'FMEA.R092', 'FMEA.R094', 'FMEA.R096'})
        self.assertEqual(rule(report, 'FMEA.S1')['status'], 'pass')
        self.assertEqual(rule(report, 'FMEA.R011')['status'], 'pass')

    def test_the_rule_ids_are_unique_and_a_strict_schema_row_has_no_rule(self):
        _, report = self.p.check()
        ids = [r['rule_id'] for r in report['rules']]
        self.assertEqual(len(ids), len(set(ids)))
        # Rows that say the schema rejects unknown keys contradict the contract's schema rule, which ignores them.
        self.assertFalse({'FMEA.R020', 'FMEA.R040'} & {i.split('.baseline')[0] for i in ids})

    def test_an_unknown_key_in_the_residual_file_is_ignored_as_the_schema_rule_of_the_contract_says(self):
        doc = copy.deepcopy(self.p.residual)
        doc['extra_key'] = 'x'
        doc['failure_modes'][0]['extra_key'] = 'y'
        result, report = self.p.check(residual=doc)
        self.assertEqual((result.returncode, failing(report), not_run(report)), (0, set(), {}), result.stdout + result.stderr)

    def test_the_tests_name_no_file_outside_the_repository(self):
        home = '/' + 'Users' + '/' + 'david' + 'ancor' + '/Projects/'
        for path in [Path(__file__), SKILL / 'scripts' / 'test_fmea_contract.py']:
            self.assertNotIn(home + 'c1v', path.read_text(), path.name)
            self.assertNotIn(home + 'omni' + '-agent-factory', path.read_text(), path.name)

    def test_apply_leaves_the_high_rpn_flag_to_check_because_the_threshold_is_the_artifacts_to_set(self):
        doc = copy.deepcopy(self.p.residual)
        doc['high_rpn_flag_threshold'] = 200
        row = doc['failure_modes'][0]
        row.update(severity=3, likelihood=2, detectability=4, rpn=6, weighted_rpn=150.0, criticality_category='MEDIUM', flagged_high_rpn=False)
        _, report = self.p.check(residual=doc)
        self.assertEqual(rule(report, 'FMEA.R031.baseline')['evidence'], [])
        record = {'id': 'RES.FM.01', 'action': 'add', 'kind': 'failure_mode', 'up': ['CR-1'], 'body': {k: v for k, v in row.items() if k != 'id'}}
        self.assertEqual(F.contract_apply([record], None), [])


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith('_')}


def stage_weights(report):
    """The weight of each failing stage rule, as the gate counts it."""
    return {r['rule_id']: max(1, len(r['evidence'])) for r in report['rules'] if r['class'] == 'stage' and r['status'] == 'fail'}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind can get through the fold: apply accepts it, the stage targets land it where the rules read it,
    and the check on the merged copy shows no record failure and no rise in stage failures."""

    SPEC, RES = 'fmea-spec-20261113T000000Z.json', 'fmea-residual-risks-20261113T000000Z.json'

    @classmethod
    def setUpClass(cls):
        cls.p = Project()
        cls.proposal = json.loads(PROPOSAL.read_text())
        cls.targets = [bare(t) for t in cls.proposal]
        cls.live = json.loads(STAGES.read_text())['merge_targets']['fmea']
        cls.example = {t['_example']['id']: t['_example'] for t in cls.proposal}
        cls.revise = {t['_revise_example']['id']: t['_revise_example'] for t in cls.proposal if '_revise_example' in t}
        _, cls.clean = cls.p.check()

    @classmethod
    def tearDownClass(cls):
        cls.p.cleanup()

    def fold(self, records, targets):
        """Merge the records into the clean fixture as merge.py does. Returns the merged documents, the changed IDs, where each landed and the errors."""
        docs = {self.SPEC: copy.deepcopy(self.p.spec), self.RES: copy.deepcopy(self.p.residual)}
        changed, landed, errors = [], {}, []
        for r in records:
            hits = MG.targets_for(targets, docs, r['id'])
            if not hits and r.get('kind') == 'stage_effect' and targets:
                hits = [(MG.EFFECTS_TARGET, MG.EFFECTS)]
            for t, name in hits:
                landed.setdefault(r['id'], []).append(t['pointer'])
                if name == MG.EFFECTS:
                    docs.setdefault(MG.EFFECTS, {'records': []})['records'].append({'id': r['id'], 'kind': r.get('kind'), 'action': r.get('action'), 'body': r.get('body', {})})
                else:
                    MG.apply_record(docs[name], name, t, r, errors)
            for i in [r['id']] + [MG.element_id(t, r['id']) for t, name in hits if name != MG.EFFECTS]:
                if i not in changed:
                    changed.append(i)
        return docs, changed, landed, errors

    def through(self, records, targets, accepted=True):
        """Apply, merge and check. Returns the merged documents, where the records landed and the report."""
        if accepted:
            self.assertEqual(F.contract_apply(records, None), [], 'apply must accept the records')
        docs, changed, landed, errors = self.fold(records, targets)
        self.assertEqual(errors, [])
        result, report = self.p.check(docs[self.SPEC], changed=changed, residual=docs[self.RES])
        self.assertIsNotNone(report, result.stdout + result.stderr)
        return docs, landed, report

    def rises(self, report):
        """The stage rules whose failure count is higher than on the clean fixture. A rule not run on either side is left out, as the gate does."""
        skip = set(not_run(self.clean)) | set(not_run(report))
        before = {k: v for k, v in stage_weights(self.clean).items() if k not in skip}
        after = {k: v for k, v in stage_weights(report).items() if k not in skip}
        return sorted(k for k, v in after.items() if v > before.get(k, 0))

    def folds(self, report):
        self.assertEqual(report['counts']['record_failures'], 0, [r for r in report['rules'] if r['class'] == 'record' and r['status'] == 'fail'])
        self.assertEqual(self.rises(report), [])

    def new_row(self):
        return copy.deepcopy(self.example['FM.90'])

    def test_a_new_early_row_with_the_review_that_names_it_folds(self):
        records = [self.example['FM.90'], self.example['REV.1']]
        docs, landed, report = self.through(records, self.targets)
        self.assertEqual(landed, {'FM.90': ['/rows'], 'REV.1': ['/reviews']})
        self.assertEqual(docs[self.SPEC]['rows'][-1]['id'], 'FM.90')
        self.assertEqual(docs[self.SPEC]['reviews'][-1]['row_ids'], ['FM.90'])
        self.folds(report)

    def test_a_new_early_row_alone_lands_by_the_live_target_and_raises_only_the_review_rule(self):
        docs, landed, report = self.through([self.example['FM.90']], self.live)
        self.assertEqual(landed, {'FM.90': ['/rows']})
        self.assertEqual(report['counts']['record_failures'], 0)
        # In a design where every row has an independent review, an unreviewed row raises FMEA.K11 by one. The author cannot review it.
        self.assertEqual(self.rises(report), ['FMEA.K11'])

    def test_a_revised_early_row_folds_by_the_live_target(self):
        docs, landed, report = self.through([self.revise['FM.01']], self.live)
        self.assertEqual(landed, {'FM.01': ['/rows']})
        self.assertIn('note the run in the log', docs[self.SPEC]['rows'][0]['troubleshooting'])
        self.folds(report)

    def test_a_retired_row_folds_when_another_row_still_covers_its_target(self):
        retire = {'id': 'FM.01', 'action': 'retire', 'kind': 'failure_mode', 'up': ['CR-1']}
        docs, landed, report = self.through([self.example['FM.90'], self.example['REV.1'], retire], self.targets)
        self.assertEqual(landed['FM.01'], ['/rows'])
        self.assertNotIn('FM.01', [r['id'] for r in docs[self.SPEC]['rows']])
        self.folds(report)

    def test_a_retired_row_that_was_the_only_row_of_its_target_raises_the_coverage_rule(self):
        retire = {'id': 'FM.01', 'action': 'retire', 'kind': 'failure_mode', 'up': ['CR-1']}
        _, _, report = self.through([retire], self.live)
        self.assertEqual(self.rises(report), ['FMEA.K3', 'FMEA.R087'])  # R087 is the pair of K3

    def test_a_stage_effect_lands_in_the_effects_file_and_changes_nothing(self):
        effect = {'id': 'EFF.fmea.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'No FMEA record changes.'}}
        docs, landed, report = self.through([effect], self.live)
        self.assertEqual(landed, {'EFF.fmea.CR-1': ['/records']})
        self.assertEqual(docs[MG.EFFECTS]['records'][0]['id'], 'EFF.fmea.CR-1')
        self.folds(report)

    def test_a_new_residual_row_folds_by_the_proposed_target_under_an_id_that_does_not_clash(self):
        row = self.example['RES.FM.03']
        self.assertEqual(MG.targets_for(self.targets, {self.SPEC: {}, self.RES: {}}, 'FM.03')[0][0]['pointer'], '/rows')  # the bare ID is an early row
        docs, landed, report = self.through([row], self.targets)
        self.assertEqual(landed, {'RES.FM.03': ['/failure_modes']})
        landed_row = docs[self.RES]['failure_modes'][-1]
        self.assertEqual((landed_row['id'], len(docs[self.SPEC]['rows'])), ('FM.03', len(self.p.spec['rows'])))
        self.folds(report)

    def test_a_revised_residual_row_folds_by_the_proposed_target(self):
        docs, landed, report = self.through([self.revise['RES.FM.01']], self.targets)
        self.assertEqual(landed, {'RES.FM.01': ['/failure_modes']})
        self.assertIn('operator sees it', docs[self.RES]['failure_modes'][0]['open_residual_risk'])
        self.folds(report)

    def test_a_residual_row_that_breaks_a_residual_rule_is_a_record_failure_named_by_its_record_id(self):
        row = copy.deepcopy(self.example['RES.FM.03'])
        row['body']['severity'] = 9
        docs, changed, _, errors = self.fold([row], self.targets)
        self.assertEqual(errors, [])
        _, report = self.p.check(docs[self.SPEC], changed=changed, residual=docs[self.RES])
        self.assertEqual(rule(report, 'FMEA.R026')['evidence'], ['RES.FM.03'])
        self.assertEqual(rule(report, 'FMEA.R026.baseline')['evidence'], [])
        self.assertTrue(F.contract_apply([row], None))

    def test_the_live_targets_read_a_residual_id_and_a_review_id(self):
        docs = {self.SPEC: {}, self.RES: {}}
        self.assertEqual([t['pointer'] for t, _ in MG.targets_for(self.live, docs, 'RES.FM.03')], ['/failure_modes'])
        self.assertEqual([t['pointer'] for t, _ in MG.targets_for(self.live, docs, 'REV.1')], ['/reviews'])

    def test_the_proposal_keeps_the_live_targets_in_order(self):
        self.assertEqual([t for t in self.targets if t in self.live], self.live)

    def test_the_live_list_equals_the_proposal(self):
        self.assertEqual(self.live, self.targets)

    def test_apply_refuses_each_row_that_a_record_rule_refuses(self):
        broken = {'R088': {'failure_effects': []}, 'R089': {'potential_cause': ['a first cause', 'a second cause']}, 'R090': {'mmmme': 'Software'},
                  'R099': {'adjusted_severity': None}, 'R100': {'corrective_action_effort': 'a lot of work'}, 'R103': {'troubleshooting': ''},
                  'R004': {'failure_mode': ''}, 'R097': {'detectability': 9}, 'R010': {'rpn': 99}}
        for rid, change in broken.items():
            with self.subTest(rid):
                record = self.new_row()
                record['body'].update(change)
                problems = F.contract_apply([record], None)
                if rid in ('R089', 'R097'):  # the pinned schema element refuses these first, and names the field
                    self.assertTrue(problems, rid)
                else:
                    self.assertTrue(any(f'FMEA.{rid}' in p for p in problems), (rid, problems))
        for name, change in {'K6 basis': {'likelihood_basis': 'Likely.'}, 'K14 effort': {'corrective_action_effort': ''}, 'K15 source': {'cause_source': 'Software'}}.items():
            with self.subTest(name):
                record = self.new_row()
                record['body'].update(change)
                self.assertTrue(F.contract_apply([record], None), name)

    def test_apply_accepts_what_the_rules_accept(self):
        for record in list(self.example.values()) + list(self.revise.values()):
            with self.subTest(record['id']):
                self.assertEqual(F.contract_apply([record], None), [])

    def test_a_row_in_the_shape_of_an_older_spec_is_refused_with_three_missing_fields(self):
        record = self.new_row()
        for field in ('failure_effects', 'mmmme', 'troubleshooting'):
            del record['body'][field]
        problems = ' '.join(F.contract_apply([record], None))
        for rid in ('R088', 'R090', 'R103'):
            self.assertIn(f'FMEA.{rid}', problems)
        self.assertEqual([r for r in ('R004', 'R005', 'R006', 'R007', 'R099', 'R100') if f'FMEA.{r}' in problems], [])


if __name__ == '__main__':
    unittest.main()
