"""Tests for the fresh-build grader of the FMEA evals. Run from the skill directory: python3 scripts/test_fmea_grade.py

Each case writes the outputs of one run into a new folder, grades it with evals/grade.py and reads grading.json.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
GRADER = SKILL / 'evals' / 'grade.py'
BASIS_ASSERTION = 'Each score has a basis sentence stored in an output JSON file'
BASES = {'severity_basis': 'S3 because a parcel goes to the wrong place under the scale.',
         'likelihood_basis': 'L2 because about one parcel in 300 is damaged on a day.',
         'detectability_basis': 'D3 because the loading log shows the mismatch the next day.'}


def grade(bases):
    """The grading of a fresh build whose one row has these basis fields in the evidence file. Returns the basis assertion."""
    run = Path(tempfile.mkdtemp(prefix='fmea-grade-'))
    outputs = run / 'outputs'
    outputs.mkdir()
    row = {'id': 'FM.01', 'target_ref': {'kind': 'function', 'ref': 'F.1.1'}, 'failure_mode': 'A label prints with the wrong address.', 'potential_cause': 'The address is read before the check.',
           'potential_effect': 'A parcel goes to the wrong place.', 'severity': 3, 'likelihood': 2, 'detectability': 3, 'rpn': 6, 'criticality_category': 'MEDIUM'}
    (outputs / 'fmea-early-v1.json').write_text(json.dumps({'failure_modes': [row]}))
    (outputs / 'fmea-evidence.json').write_text(json.dumps({'rows': {'FM.01': bases}}))
    result = subprocess.run([sys.executable, str(GRADER), 'fresh-build', str(run)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return next(e for e in json.loads((run / 'grading.json').read_text())['expectations'] if e['text'] == BASIS_ASSERTION)


class FreshBuildBasis(unittest.TestCase):
    def test_a_row_with_all_three_basis_sentences_passes(self):
        self.assertTrue(grade(BASES)['passed'])

    def test_one_unrelated_rationale_does_not_stand_for_the_three_basis_sentences(self):
        self.assertFalse(grade({'rationale': 'This note has exactly six words.'})['passed'])

    def test_a_row_missing_the_likelihood_basis_fails_even_with_the_other_two(self):
        bases = {k: v for k, v in BASES.items() if k != 'likelihood_basis'}
        self.assertFalse(grade(bases)['passed'])

    def test_a_basis_field_under_six_words_fails(self):
        self.assertFalse(grade({**BASES, 'detectability_basis': 'D3 in the log.'})['passed'])


if __name__ == '__main__':
    unittest.main()
