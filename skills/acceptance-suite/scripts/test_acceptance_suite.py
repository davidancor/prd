#!/usr/bin/env python3
"""Tests of the parts of acceptance_suite.py: the number tokens, the value sources, the schema, the markdown and build.

Run: /usr/local/bin/python3 -m pytest skills/acceptance-suite/scripts -q -p no:cacheprovider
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
import acceptance_suite as AS  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'acceptance_suite.py'
FIX = HERE / 'fixtures'
STAMP = '20261101T000000Z'
CLEAN = FIX / 'clean' / f'acceptance-suite-v1-{STAMP}.json'
CLEAN_MD = FIX / 'clean' / f'acceptance-suite-{STAMP}.md'
REQUIREMENTS = FIX / 'upstream' / 'requirements'


def load(path):
    return json.loads(Path(path).read_text())


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


class NumberTokens(unittest.TestCase):
    def test_free_numbers_are_read_and_ids_and_code_are_not(self):
        self.assertEqual(AS.number_tokens('at or under 800 ms'), [800])
        self.assertEqual(AS.number_tokens('within 2,000 ms, or 0.995 of requests.'), [2000, 0.995])
        for text in ('rule ERR.01 onward', 'row TR-12 and NFR-3', 'a path `/v2/counts`', 'the md5 sum', 'p95 time', 'in `limit 50`'):
            with self.subTest(text=text):
                self.assertEqual(AS.number_tokens(text), [])


class ValueSource(unittest.TestCase):
    def setUp(self):
        self.docs = SC.copy_docs(str(REQUIREMENTS))

    def source(self, value):
        return AS.source_number(value, 'requirements', self.docs)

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
        return AS.schema_problems(doc, jsonschema)

    def test_the_clean_fixture_has_no_schema_error(self):
        self.assertEqual(self.errors(load(CLEAN)), [])

    def test_an_error_inside_a_record_is_named_by_its_id(self):
        doc = load(CLEAN)
        doc['test_rows'][1]['pass_condition']['values']['status']['value'] = '403'
        doc['dispositions'][0]['cites'] = [{'input': 'tooling', 'id': 'TOOL-1'}]
        self.assertEqual(sorted(i for i, _ in self.errors(doc)), ['TD-2', 'TR-2'])

    def test_presence_is_left_to_the_rules(self):
        """A row with two cites and a disposition with no cite pass the schema."""
        doc = load(CLEAN)
        doc['test_rows'][0]['cites'].append({'stage': 'requirements', 'id': 'FR-2'})
        doc['dispositions'][0]['cites'] = []
        self.assertEqual(self.errors(doc), [])


class Markdown(unittest.TestCase):
    def test_one_row_per_record_and_the_counts_line(self):
        doc = load(CLEAN)
        text = AS.markdown(doc)
        self.assertEqual(AS.markdown_problems(text, doc), [])
        self.assertIn('Counts: 5 test rows, 3 dispositions.', text)
        for rid in ('TR-1', 'TR-5', 'TD-2', 'TD-4'):
            self.assertIn(f'| {rid} |', text)

    def test_a_missing_row_and_a_changed_reason_are_found(self):
        doc = load(CLEAN)
        lines = [line for line in AS.markdown(doc).splitlines() if not line.startswith('| TR-2 |')]
        lines = [line.replace('A row would repeat the flow.', '') if line.startswith('| TD-2 |') else line for line in lines]
        self.assertEqual(AS.markdown_problems('\n'.join(lines), doc),
                         ['the test row rows are TR-1, TR-3, TR-4, TR-5, not the 5 test rows of the file in order',
                          'TD-2: the row does not hold the reason'])

    def test_a_pipe_in_a_text_is_escaped_and_read_back(self):
        doc = load(CLEAN)
        doc['test_rows'][0]['pass_condition']['text'] = 'A count reads back | and matches.'
        self.assertEqual(AS.markdown_problems(AS.markdown(doc), doc), [])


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
        doc['test_rows'][0]['level'] = 7
        src = self.tmp / CLEAN.name
        src.write_text(json.dumps(doc))
        out = self.tmp / 'out'
        done = run('build', '--copy', src, '--out-dir', out, '--stamp', STAMP)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('AS.S1 TR-1', done.stdout)
        self.assertFalse(out.exists())

    def test_a_bad_stamp_and_an_unknown_command_are_bad_input(self):
        self.assertEqual(run('build', '--copy', CLEAN, '--out-dir', self.tmp, '--stamp', 'today').returncode, 2)
        self.assertEqual(run('render').returncode, 2)


if __name__ == '__main__':
    unittest.main()
