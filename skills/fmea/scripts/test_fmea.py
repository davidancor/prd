"""Regression tests for fmea.py. Each mutation is one fault a hand-built register has shipped with.

Run from the skill directory: python3 scripts/test_fmea.py
"""
import argparse
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
FIXTURES = SKILL / 'evals' / 'files' / 'parcel'
SCRIPT = str(SKILL / 'scripts' / 'fmea.py')
TEMPLATE = SKILL / 'references' / 'FMEA-template.xlsx'  # a workbook template that the public repo does not carry


def run(*args):
    result = subprocess.run([sys.executable, SCRIPT, *map(str, args)], capture_output=True, text=True)
    return result.returncode, json.loads(result.stdout)


def fill(spec):
    """Give every empty row distinct text and scores, the way an analyst would."""
    for n, row in enumerate(spec['rows']):
        if row['failure_mode']:
            continue
        s, l, d = 1 + n % 4, 1 + n % 3, 2 + n % 3
        row.update({'failure_mode': f'Failure {n} of {row["target"]["ref"]}.', 'potential_cause': f'Cause number {n} for this target.', 'cause_source': ['Man', 'Machine', 'Method', 'Material', 'Environment'][n % 5], 'local_effect': f'Local effect {n}.',
                    'potential_effect': f'Business effect {n}.', 'detection_method': f'Compare record {n} with its source.',
                    'candidate_mitigation': [{'summary': f'Mitigation {n}.'}], 'severity': s, 'likelihood': l, 'detectability': d,
                    'severity_basis': f'S{s} because effect {n} matches that band of the scale.', 'likelihood_basis': f'L{l} because trigger {n} needs a defect in step {n}.',
                    'detectability_basis': f'D{d} because the daily review of record {n} shows it.',
                    'adjusted_severity': s, 'adjusted_likelihood': max(1, l - 1), 'adjusted_basis': f'Mitigation {n} removes one of the two conditions the failure needs.', 'corrective_action_effort': f'{4 + n} hrs, estimate'})
    return spec


class Parcel(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='fmea-test-'))
        for path in FIXTURES.iterdir():
            shutil.copy(path, self.dir / path.name)
        self.inputs = ['--n2', self.dir / 'n2-chart-v1.json', '--ffbd', self.dir / 'ffbd-v1.json', '--flows', self.dir / 'data-flows-v1.json', '--scales', self.dir / 'rating-scales.json', '--project-id', 'parcel']
        code, _ = run('init', *self.inputs, '--rulings', self.dir / 'RULINGS.md', '--out', self.dir / 'spec.json')
        self.assertEqual(code, 0)
        self.spec = fill(json.loads((self.dir / 'spec.json').read_text()))
        self.count = 0

    def save(self, spec=None, name=None):
        self.count += 1
        path = self.dir / (name or f'spec-{self.count}.json')
        path.write_text(json.dumps(spec or self.spec))
        return path

    def reviewed(self, spec=None):
        spec = spec or self.spec
        review = self.save({'kind': 'independent', 'reviewer': 'fresh reader', 'date': '2026-01-12', 'row_ids': [r['id'] for r in spec['rows']], 'changes': []}, f'review-{self.count}.json')
        out = self.dir / f'reviewed-{self.count}.json'
        self.assertEqual(run('review', '--spec', self.save(spec), '--review', review, '--out', out)[0], 0)
        return out

    def failing(self, spec_path):
        code, report = run('check', '--spec', spec_path)
        return code, {c['id'] for c in report.get('not_passing', [])}, report

    def test_filled_and_reviewed_spec_passes_and_builds_a_valid_register(self):
        spec_path = self.reviewed()
        code, report = run('build', '--spec', spec_path, '--out', self.dir / 'out')
        self.assertEqual((code, report['verdict']), (0, 'PASS'), report)
        register = json.loads((self.dir / 'out' / 'fmea-early-v1.json').read_text())
        self.assertEqual(len(register['failure_modes']), 20)
        self.assertEqual({r['target_ref']['kind'] for r in register['failure_modes']}, {'function', 'interface', 'data_flow'})
        self.assertTrue(all('Source: ' in r['notes'] for r in register['failure_modes']))
        page = (self.dir / 'out' / 'fmea.html').read_text()
        self.assertEqual(page.count('<tr id="FM.'), 20)
        for header in ['ID', 'Subsystem', 'Effect', 'Cause', 'Likelihood', 'Risk band', 'Fix effort', 'How to find it']:
            self.assertIn('<th>' + header + '</th>', page)
        self.assertIn('Before any fix', page)
        self.assertIn('After the planned fixes', page)
        if TEMPLATE.exists():
            import openpyxl
            sheet = openpyxl.load_workbook(self.dir / 'out' / 'fmea.xlsx')
            self.assertEqual(sheet.sheetnames, ['Template'])
            ws = sheet['Template']
            self.assertEqual((ws['A2'].value[:3], ws['H2'].value, ws.max_row, ws.max_column), ('FM.', '=IF(COUNT(F2:G2)=2,F2*G2,"")', 21, 17))
            self.assertEqual(ws['A1'].value, 'Failure ID')
            self.assertEqual(ws['Q1'].value, 'Effort estimate')
            self.assertEqual(sheet.properties.creator or '', '')
        else:
            self.assertFalse((self.dir / 'out' / 'fmea.xlsx').exists())
        code, report = run('check', '--spec', self.dir / 'out' / 'fmea-spec.json', '--register', self.dir / 'out' / 'fmea-early-v1.json')
        self.assertEqual(code, 0, report)

    def test_build_without_the_workbook_template_writes_no_workbook_and_claims_none(self):
        import fmea
        args = argparse.Namespace(spec=self.reviewed(), out=self.dir / 'out')
        with mock.patch.object(fmea, 'TEMPLATE', self.dir / 'no-such-template.xlsx'), contextlib.redirect_stdout(io.StringIO()):
            code = fmea.cmd_build(args)
        self.assertEqual(code, 0)
        self.assertFalse((self.dir / 'out' / 'fmea.xlsx').exists())
        page = (self.dir / 'out' / 'fmea.html').read_text()
        self.assertEqual(page.count('<tr id="FM.'), 20)
        self.assertNotIn('fmea.xlsx', page)

    def test_unreviewed_rows_are_a_gap_not_a_pass(self):
        code, failing, _ = self.failing(self.save())
        self.assertEqual((code, failing), (1, {'K11'}))

    def test_cell_label_with_no_row_fails_coverage(self):
        self.spec['rows'] = [r for r in self.spec['rows'] if r.get('exchanges') != ['damaged, return to sender']]
        _, failing, report = self.failing(self.reviewed())
        self.assertIn('K3', failing)
        self.assertEqual(report['counts']['uncovered'], 1)

    def test_recorded_gap_is_reported_and_never_passes(self):
        self.spec['rows'] = [r for r in self.spec['rows'] if r['target']['ref'] != 'CL-1']
        self.spec['gaps'] = [{'kind': 'loop', 'ref': 'CL-1', 'reason': 'Waiting for the re-route rule.'}]
        code, failing, _ = self.failing(self.reviewed())
        self.assertEqual((code, failing), (1, {'K4'}))

    def test_changed_n2_blocks_reuse_of_the_pin(self):
        shutil.copy(self.dir / 'n2-chart-v1-newer.json', self.dir / 'n2-chart-v1.json')
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K1', failing)

    def test_stale_cell_number_is_caught_by_add_not_carried(self):
        code, report = run('add', '--spec', self.reviewed(), '--n2', self.dir / 'n2-chart-v1-newer.json', '--ffbd', self.dir / 'ffbd-v1-newer.json', '--out', self.dir / 'spec-newer.json')
        self.assertEqual(code, 0, report)
        moved = {(m['from'], m['to']) for m in report['rows_moved_to_a_new_cell_number']}
        self.assertEqual(moved, {('IF-02', 'IF-03'), ('IF-03', 'IF-04'), ('IF-04', 'IF-05'), ('IF-05', 'IF-06')})
        added = {(s['ref'], s['exchange']) for s in report['empty_rows_added_for_uncovered_targets']}
        self.assertEqual(added, {('IF-02', 'parcel accepted, open account'), ('IF-05', 'signature refused')})
        newer = json.loads((self.dir / 'spec-newer.json').read_text())
        old = {r['id']: r for r in json.loads(self.reviewed().read_text())['rows']}
        for row in newer['rows']:
            if row['id'] in old:
                self.assertEqual({k: v for k, v in row.items() if k not in ('target', 'previous_ref')}, {k: v for k, v in old[row['id']].items() if k != 'target'})
        _, failing, _ = self.failing(self.dir / 'spec-newer.json')
        self.assertTrue({'K3', 'K5'} <= failing)

    def test_block_scoring_fails(self):
        for row in self.spec['rows']:
            row.update({'severity': 3, 'likelihood': 3, 'detectability': 3})
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K9', failing)

    def test_missing_basis_fails(self):
        self.spec['rows'][0]['likelihood_basis'] = 'Likely.'
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K6', failing)

    def test_customer_report_cannot_score_easy_detection(self):
        self.spec['rows'][0].update({'detectability': 2, 'detectability_basis': 'The sender complains when the invoice arrives twice.'})
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K6', failing)

    def test_row_without_adjusted_risk_fails(self):
        self.spec['rows'][0].update({'adjusted_severity': None, 'adjusted_likelihood': None})
        self.spec['rows'][1]['corrective_action_effort'] = ''
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K14', failing)

    def test_corrective_action_cannot_raise_the_risk(self):
        row = self.spec['rows'][0]
        row['adjusted_likelihood'] = row['likelihood'] + 1
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K14', failing)

    def test_cause_without_a_source_fails(self):
        self.spec['rows'][0]['cause_source'] = 'Software'
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K15', failing)

    def test_triage_moves_code_causes_to_a_checklist_and_keeps_coverage(self):
        code, report = run('triage', '--spec', self.reviewed(), '--words', 'get rid of the ones where the source is bad code', '--date', '2026-01-12', '--out', self.dir / 'triaged.json')
        self.assertEqual((code, report['moved_to_build_checklist'], set(report['kept_on_fmea'])), (0, 4, {'Man', 'Machine', 'Material', 'Environment'}))
        code, built = run('build', '--spec', self.dir / 'triaged.json', '--out', self.dir / 'out-triaged')
        self.assertEqual((code, built['counts']['active'], built['counts']['build_checklist'], built['counts']['uncovered']), (0, 16, 4, 0), built)
        self.assertEqual(len(json.loads((self.dir / 'out-triaged' / 'fmea-early-v1.json').read_text())['failure_modes']), 16)
        self.assertEqual((self.dir / 'out-triaged' / 'build-checklist.html').read_text().count('<tr><td><b>FM.'), 4)

    def test_missing_baseline_fails(self):
        self.spec['baseline'] = ''
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K7', failing)

    def test_duplicate_cause_on_one_target_fails(self):
        twin = dict(self.spec['rows'][0], id='FM.99')
        self.spec['rows'].append(twin)
        _, failing, _ = self.failing(self.reviewed())
        self.assertIn('K8', failing)

    def test_invented_exchange_fails(self):
        row = next(r for r in self.spec['rows'] if r['target']['kind'] == 'interface')
        row['exchanges'] = ['an exchange the chart does not hold']
        _, failing, _ = self.failing(self.reviewed())
        self.assertTrue({'K2', 'K3'} <= failing)

    def test_owner_review_records_words_and_needs_them_in_the_rulings_file(self):
        words = 'this is unlikely in a pilot. max we need is the driver app showing the number'
        row = self.spec['rows'][2]
        review = self.save({'kind': 'owner', 'reviewer': 'owner', 'date': '2026-01-12', 'changes': [{'id': row['id'], 'words': words, 'set': {'likelihood': 1, 'likelihood_basis': 'L1 by the owner review, with the app showing the number first.'}}]}, 'owner.json')
        base = self.reviewed()
        self.assertEqual(run('review', '--spec', base, '--review', review, '--out', self.dir / 'owned.json')[0], 0)
        owned = json.loads((self.dir / 'owned.json').read_text())
        changed = next(r for r in owned['rows'] if r['id'] == row['id'])
        self.assertEqual((changed['likelihood'], changed['owner_review']['words'], next(h['before'] for h in changed['history'] if h['field'] == 'likelihood')), (1, words, 3))
        before = {r['id']: r for r in json.loads(base.read_text())['rows']}
        self.assertTrue(all(r == before[r['id']] for r in owned['rows'] if r['id'] != row['id']))
        _, failing, _ = self.failing(self.dir / 'owned.json')
        self.assertIn('K10', failing)
        with open(self.dir / 'RULINGS.md', 'a') as rulings:
            rulings.write(f'| D-2 | Notice risk | RULED | 2026-01-12: "{words}" |\n')
        _, failing, _ = self.failing(self.dir / 'owned.json')
        self.assertNotIn('K10', failing)

    def test_owner_change_without_words_is_blocked(self):
        review = self.save({'kind': 'owner', 'reviewer': 'owner', 'date': '2026-01-12', 'changes': [{'id': 'FM.01', 'set': {'likelihood': 1}}]}, 'owner.json')
        code, report = run('review', '--spec', self.save(), '--review', review, '--out', self.dir / 'x.json')
        self.assertEqual((code, report['verdict']), (2, 'BLOCKED'))

    def test_import_of_a_register_flags_every_uncovered_exchange(self):
        code, report = run('init', *self.inputs, '--from-register', self.dir / 'fmea-early-v1-on-older-n2.json', '--out', self.dir / 'imported.json')
        self.assertEqual(code, 0)
        self.assertIn({'kind': 'interface', 'ref': 'IF-03', 'exchange': 'damaged, return to sender'}, report['uncovered'])
        self.assertIn({'kind': 'loop', 'ref': 'CL-1', 'exchange': None}, report['uncovered'])

    def test_wrong_input_file_is_blocked(self):
        code, report = run('init', '--n2', self.dir / 'ffbd-v1.json', '--ffbd', self.dir / 'ffbd-v1.json', '--flows', self.dir / 'data-flows-v1.json', '--scales', self.dir / 'rating-scales.json', '--project-id', 'p', '--out', self.dir / 'bad.json')
        self.assertEqual((code, report['verdict']), (2, 'BLOCKED'))

    def test_build_never_overwrites(self):
        spec_path = self.reviewed()
        run('build', '--spec', spec_path, '--out', self.dir / 'out')
        code, report = run('build', '--spec', spec_path, '--out', self.dir / 'out')
        self.assertEqual((code, report['verdict']), (2, 'BLOCKED'))


if __name__ == '__main__':
    unittest.main()
