#!/usr/bin/env python3
"""Contract tests of prd:design-review: the report form, the exit codes, the commands and the hash form.

The review is not a stage. It has no apply and no draw, and stages.json has no row for it.
Its check report uses the stage report form, prd.stage-report.v1, so the same reader can count it.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = HERE / 'design_review.py'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402
import design_review as DR  # noqa: E402
import test_design_review as T  # noqa: E402


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.packet = T.prepare(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_report_meets_the_stage_report_schema(self):
        files = [T.GOOD] + sorted(T.NEG.glob('*.json'))
        for n, f in enumerate(files):
            r, doc = T.check(self.tmp.name, f, self.packet, n=n)
            self.assertIn(r.returncode, (0, 1), f)
            self.assertEqual(SC.report_problems(doc), [], f)

    def test_the_report_names_the_script_and_the_files_of_the_standard(self):
        r, doc = T.check(self.tmp.name, T.GOOD, self.packet)
        self.assertEqual(doc['stage'], 'design-review')
        self.assertEqual(doc['check_id'], SC.compute_check_id(SCRIPT))
        names = sorted(Path(s['path']).name for s in doc['sources'])
        self.assertEqual(names, sorted((*DR.RULE_FILES, 'design-review.schema.json')))
        for s in doc['sources']:
            self.assertEqual(s['sha256'], SC.sha256_bytes(SKILL / 'references' / Path(s['path']).name))

    def test_the_counts_add_one_for_each_evidence_item_of_a_failing_rule(self):
        r, doc = T.check(self.tmp.name, T.NEG / 'collision-not-listed.json', self.packet)
        want = sum(max(1, len(x['evidence'])) for x in doc['rules'] if x['status'] == 'fail')
        self.assertEqual(doc['counts']['record_failures'] + doc['counts']['stage_failures'], want)

    def test_every_rule_id_a_report_holds_is_in_checks_md(self):
        text = (SKILL / 'references' / 'checks.md').read_text()
        for rid in DR.CHECK_RULES:
            self.assertIn(f'`{rid}`', text, rid)
        self.assertIn('`DR.K6.not_run`', text)


class Commands(unittest.TestCase):
    def test_apply_and_draw_are_not_commands_of_this_skill(self):
        for cmd in ('apply', 'draw'):
            r = T.run(cmd, '--copy', T.GOOD)
            self.assertEqual(r.returncode, 2, cmd)

    def test_a_missing_input_exits_2_and_writes_no_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / T.name('report')
            r = T.run('check', '--findings', Path(tmp) / T.name('findings'), '--packet', Path(tmp) / T.name('packet'), '--report', report)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(report.exists())

    def test_check_without_jsonschema_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = T.prepare(tmp)
            block = Path(tmp) / 'block'
            block.mkdir()
            (block / 'jsonschema.py').write_text('raise ImportError("blocked for the test")\n')
            report = Path(tmp) / T.name('report')
            env = {'PYTHONPATH': str(block), 'PATH': '/usr/bin:/bin'}
            r = subprocess.run([sys.executable, str(SCRIPT), 'check', '--findings', str(T.GOOD), '--packet', str(packet),
                                '--report', str(report)], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn('jsonschema', r.stderr)
            self.assertFalse(report.exists())


class Code(unittest.TestCase):
    def test_no_fixed_path_in_the_script(self):
        text = SCRIPT.read_text()
        self.assertEqual(re.findall(r'/(?:Users|private|tmp|home)/', text), [])

    def test_every_hash_comes_from_the_contract(self):
        text = SCRIPT.read_text()
        self.assertNotIn('hashlib', text)
        self.assertNotRegex(text, r'sha256\(\s*json\.dumps')

    def test_the_packet_hash_is_the_canonical_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(T.prepare(tmp).read_text())
            body = {k: v for k, v in doc.items() if k != 'produced_at'}
            body['stage_files'] = [{k: v for k, v in s.items() if k != 'path'} for s in doc['stage_files']]
            body['context'] = {n: {k: v for k, v in c.items() if k != 'path'} for n, c in doc['context'].items()}
            self.assertEqual(DR.packet_sha256(doc), SC.sha256_canonical(body))


if __name__ == '__main__':
    unittest.main()
