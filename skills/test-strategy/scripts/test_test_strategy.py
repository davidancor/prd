#!/usr/bin/env python3
"""Tests of the parts of test_strategy.py: the value sources of the gate budgets, the schema, the markdown and build.

Run: /usr/local/bin/python3 -m pytest skills/test-strategy/scripts -q -p no:cacheprovider
"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import test_strategy as TS  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'test_strategy.py'
FIX = HERE / 'fixtures'
CLEAN = FIX / 'clean' / 'test-strategy-v1-20261101T000000Z.json'
CLEAN_MD = FIX / 'clean' / 'test-strategy-20261101T000000Z.md'
REQUIREMENTS = FIX / 'upstream' / 'requirements'
STAMP = '20261101T000000Z'


def load(path):
    return json.loads(Path(path).read_text())


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


class ValueSource(unittest.TestCase):
    def setUp(self):
        self.docs = SC.copy_docs(str(REQUIREMENTS))

    def source(self, value):
        return TS.source_number(value, 'requirements', self.docs)

    def test_a_constant_by_id_or_name_and_a_member_of_an_object_constant(self):
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'PAR-1', 'value': 12}), 12)
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'MAX_COGNITIVE_COMPLEXITY', 'value': 12}), 12)
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'PAR-2', 'key': 'write_ms', 'value': 2000}), 2000)

    def test_a_number_on_the_nfr_itself(self):
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'NFR-3', 'key': 'numeric_target/value', 'value': 30}), 30)

    def test_a_source_with_no_number_gives_the_reason(self):
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'PAR-3', 'value': 1}), 'PAR-3 holds no number')
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'PAR-9', 'value': 1}), 'requirements holds 0 records PAR-9, and one is needed')
        self.assertEqual(self.source({'stage': 'requirements', 'id': 'PAR-2', 'key': 'read_seconds', 'value': 1}), 'PAR-2 has no key read_seconds')

    def test_a_pointer_must_resolve_in_one_file(self):
        self.assertEqual(self.source({'stage': 'requirements', 'pointer': '/parameters/0/value', 'value': 12}), 12)
        self.assertEqual(self.source({'stage': 'requirements', 'pointer': '/nothing', 'value': 12}), 'requirements holds 0 values at /nothing, and one is needed')


class Schema(unittest.TestCase):
    def errors(self, doc):
        return TS.schema_problems(doc, jsonschema)

    def test_the_clean_fixture_has_no_schema_error(self):
        self.assertEqual(self.errors(load(CLEAN)), [])

    def test_an_error_inside_a_record_is_named_by_its_id(self):
        doc = load(CLEAN)
        doc['levels'][0]['needs_stack'] = 'no'
        doc['flows'][1]['command'] = 7
        self.assertEqual(sorted(i for i, _ in self.errors(doc)), ['TF-2', 'TL-1'])

    def test_the_file_holds_no_test_rows_since_the_split(self):
        schema = json.loads((HERE.parent / 'references' / 'test-strategy.schema.json').read_text())
        self.assertNotIn('test_rows', schema['properties'])
        self.assertNotIn('test_row', schema['definitions'])

    def test_presence_is_left_to_the_rules(self):
        """A flow with no expected result, a gate with no cite or budget and a disposition with two cites pass the schema."""
        doc = load(CLEAN)
        del doc['flows'][0]['expect']
        doc['gates'][0]['cites'] = []
        del doc['gates'][0]['time_budget']
        doc['dispositions'][0]['cites'].append({'level': 'TL-3'})
        self.assertEqual(self.errors(doc), [])


class Markdown(unittest.TestCase):
    def test_one_row_per_record_and_the_counts_line(self):
        doc = load(CLEAN)
        text = TS.markdown(doc)
        self.assertEqual(TS.markdown_problems(text, doc), [])
        self.assertIn('Counts: 3 gates, 4 levels, 3 flows, 1 disposition.', text)
        self.assertNotIn('Test rows', text)
        for rid in ('TG-3', 'TL-4', 'TF-3', 'TD-1'):
            self.assertIn(f'| {rid} |', text)

    def test_a_missing_row_and_a_changed_command_are_found(self):
        doc = load(CLEAN)
        lines = [line for line in TS.markdown(doc).splitlines() if not line.startswith('| TF-2 |')]
        lines = [line.replace('npx vitest run tests/api', 'npx vitest run') if line.startswith('| TL-3 |') else line for line in lines]
        self.assertEqual(TS.markdown_problems('\n'.join(lines), doc),
                         ['TL-3: the row does not hold the command',
                          'the flow rows are TF-1, TF-3, not the 3 flows of the file in order'])

    def test_a_pipe_in_a_text_is_escaped_and_read_back(self):
        doc = load(CLEAN)
        doc['flows'][0]['command'] = 'larder count | tee out'
        self.assertEqual(TS.markdown_problems(TS.markdown(doc), doc), [])


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_build_writes_the_markdown(self):
        done = run('build', '--copy', CLEAN, '--out-dir', self.tmp, '--stamp', STAMP)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual([p.name for p in self.tmp.iterdir()], [CLEAN_MD.name])
        self.assertEqual((self.tmp / CLEAN_MD.name).read_text(), CLEAN_MD.read_text())

    def test_build_reads_the_authored_file_from_a_copy_folder(self):
        folder = self.tmp / 'copy'
        folder.mkdir()
        shutil.copy(CLEAN, folder / CLEAN.name)
        done = run('build', '--copy', folder, '--out-dir', self.tmp / 'out', '--stamp', STAMP)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_build_refuses_to_overwrite_and_writes_nothing(self):
        (self.tmp / CLEAN_MD.name).write_text('old')
        done = run('build', '--copy', CLEAN, '--out-dir', self.tmp, '--stamp', STAMP)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual((self.tmp / CLEAN_MD.name).read_text(), 'old')

    def test_build_refuses_a_file_that_breaks_the_schema_and_names_the_rule(self):
        doc = load(CLEAN)
        doc['levels'][0]['needs_stack'] = 'no'
        src = self.tmp / CLEAN.name
        src.write_text(json.dumps(doc))
        out = self.tmp / 'out'
        done = run('build', '--copy', src, '--out-dir', out, '--stamp', STAMP)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('TS.S1 TL-1', done.stdout)
        self.assertFalse(out.exists())

    def test_a_bad_stamp_and_an_unknown_command_are_bad_input(self):
        self.assertEqual(run('build', '--copy', CLEAN, '--out-dir', self.tmp, '--stamp', 'today').returncode, 2)
        self.assertEqual(run('render').returncode, 2)


if __name__ == '__main__':
    unittest.main()
