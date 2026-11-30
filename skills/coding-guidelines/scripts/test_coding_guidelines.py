#!/usr/bin/env python3
"""Tests of the parts of coding_guidelines.py: the tokens, the cites, the built lint config, the markdown and build.

Run: /usr/local/bin/python3 -m pytest skills/coding-guidelines/scripts -q -p no:cacheprovider
"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import coding_guidelines as CG  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'coding_guidelines.py'
FIX = HERE / 'fixtures'
CLEAN = FIX / 'clean' / 'coding-guidelines-v1-20261101T000000Z.json'
CLEAN_CONFIG = FIX / 'clean' / 'lint-config-biome-20261101T000000Z.json'
STAMP = '20261101T000000Z'


def load(path):
    return json.loads(Path(path).read_text())


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


class NumberTokens(unittest.TestCase):
    def test_free_numbers_are_read_and_ids_and_code_are_not(self):
        self.assertEqual(CG.number_tokens('at or under 12 lines'), [12])
        self.assertEqual(CG.number_tokens('within 2,000 ms, or 0.995 of requests.'), [2000, 0.995])
        self.assertEqual(CG.number_tokens('Static depth is 3 at most.'), [3])
        for text in ('rule ERR.01 onward', 'ruling Q-5 and CG-12', 'a path `/v2/<resource>` under v2',
                     'the md5 sum', 'UTF-8 text', 'in `limit 50`', 'p95 latency', 'rules SR.01 and SR.02'):
            with self.subTest(text=text):
                self.assertEqual(CG.number_tokens(text), [])

    def test_option_numbers_are_read_and_booleans_are_not(self):
        self.assertEqual(CG.option_numbers({'max': 12, 'list': [1, {'deep': 2.5}], 'on': True, 'name': 'x9'}), [12, 1, 2.5])


class NameTokens(unittest.TestCase):
    def test_code_spans_snake_names_and_paths_are_names(self):
        self.assertEqual(CG.name_tokens('A money column ends in `_cents`. Keys end in _ref, like vendor_id.'),
                         {'_cents', '_ref', 'vendor_id'})
        self.assertEqual(CG.name_tokens('A route is /v2/stock-items and `bad_input` is a code.'), {'/v2/stock-items', 'bad_input'})

    def test_case_style_words_are_not_names(self):
        self.assertEqual(CG.name_tokens('A field is snake_case, a constant CONSTANT_CASE, a file kebab-case.'), set())


class Conventions(unittest.TestCase):
    def test_the_list_holds_cv_1_to_cv_10(self):
        self.assertEqual(CG.conventions(), {f'CV-{n}' for n in range(1, 11)})


class Schema(unittest.TestCase):
    def errors(self, doc):
        return CG.schema_problems(doc, jsonschema)

    def test_the_clean_fixture_has_no_schema_error(self):
        self.assertEqual(self.errors(load(CLEAN)), [])

    def test_an_error_inside_a_record_is_named_by_its_id(self):
        doc = load(CLEAN)
        del doc['rules'][3]['enforcement']['command']
        doc['dispositions'][0]['reason'] = ' '
        self.assertEqual(sorted(i for i, _ in self.errors(doc)), ['CG-4', 'CGD-1'])

    def test_an_error_outside_the_records_is_a_pointer(self):
        doc = load(CLEAN)
        doc['_schema'] = 'prd.other.v1'
        self.assertEqual([i for i, _ in self.errors(doc)], ['/_schema'])

    def test_a_rule_text_needs_shall(self):
        doc = load(CLEAN)
        doc['rules'][0]['text'] = 'File names are kebab-case.'
        self.assertEqual([i for i, _ in self.errors(doc)], ['CG-1'])

    def test_a_breaks_count_with_no_source_must_be_marked_estimate(self):
        doc = load(CLEAN)
        doc['rules'][0]['breaks'] = {'count': 4, 'basis': 'measured'}
        doc['rules'][1]['breaks'] = {'count': 4, 'basis': 'Estimate'}
        self.assertEqual(sorted(i for i, _ in self.errors(doc)), ['CG-1', 'CG-2'])


class LintConfig(unittest.TestCase):
    def test_the_config_built_from_the_clean_file_equals_the_fixture(self):
        built = CG.lint_config(load(CLEAN))
        self.assertEqual(SC.canonical(built), SC.canonical(load(CLEAN_CONFIG)))

    def test_the_reader_lists_each_rule_with_its_files(self):
        found = CG.config_rules(load(CLEAN_CONFIG)['config'])
        self.assertEqual(found, [
            ('style/useFilenamingConvention', {'level': 'error', 'options': {'requireAscii': True, 'filenameCases': ['kebab-case']}}, None),
            ('suspicious/noExplicitAny', 'error', None),
            ('complexity/noExcessiveCognitiveComplexity', {'level': 'error', 'options': {'maxAllowedComplexity': 12}}, ['src/**']),
            ('suspicious/noConsole', {'level': 'error', 'options': {'allow': ['error', 'warn']}}, ['src/**']),
            ('complexity/noExcessiveCognitiveComplexity', 'off', ['src/legacy/**'])])

    def test_two_rules_that_set_one_linter_rule_differently_are_refused(self):
        doc = load(CLEAN)
        twin = copy.deepcopy(doc['rules'][1])
        twin.update(id='CG-14', enforcement={**twin['enforcement'], 'level': 'warn'})
        doc['rules'].append(twin)
        with self.assertRaisesRegex(CG.Refused, r'CG\.R11.*CG-2.*CG-14.*suspicious/noExplicitAny'):
            CG.lint_config(doc)

    def test_two_rules_that_set_one_linter_rule_alike_share_one_entry(self):
        doc = load(CLEAN)
        twin = copy.deepcopy(doc['rules'][1])
        twin['id'] = 'CG-14'
        doc['rules'].append(twin)
        built = CG.lint_config(doc)
        self.assertEqual(built['rule_ids']['suspicious/noExplicitAny'], ['CG-2', 'CG-14'])
        self.assertEqual(built['config'], load(CLEAN_CONFIG)['config'])

    def test_a_base_config_that_holds_rules_is_refused(self):
        doc = load(CLEAN)
        doc['tooling'][0]['base_config']['linter'] = {'rules': {'style': {'useConst': 'error'}}}
        with self.assertRaisesRegex(CG.Refused, r'CG\.R11.*TOOL\.linter'):
            CG.lint_config(doc)

    def test_a_linter_with_no_config_writer_is_refused(self):
        doc = load(CLEAN)
        doc['tooling'][0]['tool'] = 'otherlint'
        for rule in doc['rules']:
            if rule.get('enforcement', {}).get('kind') == 'linter':
                rule['enforcement']['tool'] = 'otherlint'
        with self.assertRaisesRegex(CG.Refused, 'no config writer for otherlint'):
            CG.lint_config(doc)

    def test_no_linter_rule_means_no_config(self):
        doc = load(CLEAN)
        doc['rules'] = [r for r in doc['rules'] if r['enforcement']['kind'] != 'linter']
        self.assertIsNone(CG.lint_config(doc))


class Markdown(unittest.TestCase):
    def test_one_row_per_rule_and_one_per_disposition(self):
        doc = load(CLEAN)
        text = CG.markdown(doc)
        self.assertEqual(CG.markdown_problems(text, doc), [])
        self.assertIn('| CG-13 |', text)
        self.assertIn('| CGD-2 |', text)
        self.assertIn('Review rules: 2 of 13, 15 percent.', text)

    def test_a_missing_row_and_a_changed_text_are_found(self):
        doc = load(CLEAN)
        lines = CG.markdown(doc).splitlines()
        lines = [line for line in lines if not line.startswith('| CG-4 |')]
        lines = [line.replace('kebab-case ASCII', 'kebab-case') if line.startswith('| CG-1 |') else line for line in lines]
        self.assertEqual(CG.markdown_problems('\n'.join(lines), doc),
                         ['CG-1: the row does not hold the rule text',
                          'the rule rows are CG-1, CG-2, CG-3, CG-5, CG-6, CG-7, CG-8, CG-9, CG-10, CG-11, CG-12, CG-13, not the 13 rules of the file in order'])


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def test_build_writes_the_markdown_and_the_lint_config(self):
        done = run('build', '--copy', CLEAN, '--out-dir', self.tmp, '--stamp', STAMP)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), [f'coding-guidelines-{STAMP}.md', CLEAN_CONFIG.name])
        self.assertEqual(SC.canonical(load(self.tmp / CLEAN_CONFIG.name)), SC.canonical(load(CLEAN_CONFIG)))

    def test_build_reads_the_authored_file_from_a_copy_folder(self):
        folder = self.tmp / 'copy'
        folder.mkdir()
        (folder / CLEAN.name).write_text(CLEAN.read_text())
        (folder / CLEAN_CONFIG.name).write_text(CLEAN_CONFIG.read_text())
        done = run('build', '--copy', folder, '--out-dir', self.tmp / 'out', '--stamp', STAMP)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_build_refuses_to_overwrite_and_writes_nothing(self):
        (self.tmp / f'coding-guidelines-{STAMP}.md').write_text('old')
        done = run('build', '--copy', CLEAN, '--out-dir', self.tmp, '--stamp', STAMP)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual([p.name for p in self.tmp.iterdir()], [f'coding-guidelines-{STAMP}.md'])

    def refused(self, doc, rule):
        src = self.tmp / 'coding-guidelines-v1-20261101T000000Z.json'
        src.write_text(json.dumps(doc))
        out = self.tmp / 'out'
        done = run('build', '--copy', src, '--out-dir', out, '--stamp', STAMP)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(rule, done.stdout)
        self.assertFalse(out.exists())

    def test_build_refuses_a_file_that_breaks_the_schema_and_names_the_rule(self):
        doc = load(CLEAN)
        doc['rules'][0]['area'] = 'style'
        self.refused(doc, 'CG.S1')

    def test_build_refuses_a_rule_of_another_linter_and_names_the_rule(self):
        doc = load(CLEAN)
        doc['rules'][0]['enforcement']['tool'] = 'eslint'
        self.refused(doc, 'CG.R8')

    def test_build_refuses_two_settings_of_one_linter_rule(self):
        doc = load(CLEAN)
        twin = copy.deepcopy(doc['rules'][1])
        twin.update(id='CG-14', enforcement={**twin['enforcement'], 'level': 'warn'})
        doc['rules'].append(twin)
        self.refused(doc, 'CG.R11')

    def test_an_unknown_command_is_bad_input(self):
        self.assertEqual(run('render').returncode, 2)


if __name__ == '__main__':
    unittest.main()
