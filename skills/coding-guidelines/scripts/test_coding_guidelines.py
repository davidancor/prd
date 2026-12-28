#!/usr/bin/env python3
"""Tests of the parts of coding_guidelines.py: the tokens, the cites, the built lint config, the markdown and build.

Run: /usr/local/bin/python3 -m pytest skills/coding-guidelines/scripts -q -p no:cacheprovider
"""
import argparse
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import coding_guidelines as CG  # noqa: E402
import links as L  # noqa: E402
import merge as M  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_coding_guidelines_contract import Project, entry, failing, project_plans  # noqa: E402

SCRIPT = HERE / 'coding_guidelines.py'
FIX = HERE / 'fixtures'
CLEAN = FIX / 'clean' / 'coding-guidelines-v1-20261101T000000Z.json'
CLEAN_CONFIG = FIX / 'clean' / 'lint-config-biome-20261101T000000Z.json'
TEMPLATES = SKILL / 'references' / 'rule-templates.json'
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
    def test_the_list_holds_cv_1_to_cv_13_and_strict_metadata(self):
        self.assertEqual(CG.conventions(), {f'CV-{n}' for n in range(1, 14)})
        self.assertEqual(CG.strict_conventions(), {
            'CV-11': 'mechanical-zero-waiver',
            'CV-12': 'mechanical-burndown',
            'CV-13': 'mechanical-zero-waiver',
        })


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


def _strict_rule(cv_id, mode, overrides):
    rule = {
        'id': 'CG-14', 'area': 'structure',
        'text': 'Code shall obey the strict convention via a mechanical check.',
        'cites': [{'convention': cv_id}], 'values': {},
        'enforcement': {'kind': 'test', 'command': 'python3 -m pytest -k read_model -q', 'expect_exit': 0},
        'applies_to': ['src/domain/**'], 'exceptions': [],
    }
    if mode == 'mechanical-burndown':
        rule.update(tracking='fixed', breaks={'count': 0, 'basis': 'measured', 'source': 'git grep'})
    rule.update(overrides)
    return rule


def _delta_record(rule, action='add'):
    body = {k: v for k, v in rule.items() if k != 'id'}
    return {'id': rule['id'], 'action': action, 'kind': 'rule', 'up': ['CR-1', 'FM.2'], 'body': body}


def _seed_fold(root, extra_rules):
    plans = Path(root) / 'plans'
    plans.mkdir()
    fixture, manifest_path, cr_id = project_plans(plans)
    fixture.cr['entry_stages'] = ['coding-guidelines']
    L.fill_stages(fixture.manifest)
    stage = next(s for s in fixture.manifest['stages'] if s['id'] == 'coding-guidelines')
    doc = load(CLEAN)
    doc['rules'].extend(extra_rules)
    authored = plans / CLEAN.name
    authored.write_text(json.dumps(doc, indent=1) + '\n')
    shutil.copy(CLEAN_CONFIG, plans / CLEAN_CONFIG.name)
    for path in (authored, plans / CLEAN_CONFIG.name):
        stage['artifacts'].append({'path': str(path), 'sha256': L.sha256_file(str(path))})
    manifest_path.write_text(json.dumps(fixture.manifest, indent=1) + '\n')
    return fixture, manifest_path, cr_id


def _fold_and_check(root, fixture, records):
    fixture.write_delta('coding-guidelines', records)
    folder = Path(root) / f'copy-{len(list(Path(root).glob("copy-*")))}'
    M.write_copy(fixture.manifest, 'coding-guidelines', fixture.cr, str(folder))
    report_path = Path(root) / f'report-{folder.name}.json'
    args = ['check', '--copy', folder, '--report', report_path,
            '--tooling', FIX / 'inputs' / 'tooling.json', '--rule-catalog', FIX / 'inputs' / 'rule-catalog.json']
    for stage in CG.REQUIRED + CG.OPTIONAL:
        args += ['--upstream', f'{stage}={FIX / "upstream" / stage}']
    done = run(*args)
    return done, load(report_path)


class StrictConventionsAndR13(unittest.TestCase):
    STRICT_BAD_CASES = (
        ('review', {'enforcement': {'kind': 'review', 'why_not_mechanical': 'Checked by a reader.'}}, True),
        ('formatter', {'enforcement': {'kind': 'formatter', 'tool': 'biome', 'rule_name': 'indentStyle', 'config_path': 'biome.json'}}, False),
        ('waiver', {'exceptions': [{'path': 'src/old/**', 'reason': 'defer'}]}, True),
        ('noop-true', {'enforcement': {'kind': 'test', 'command': 'true', 'expect_exit': 0}}, True),
        ('noop-usr-true', {'enforcement': {'kind': 'test', 'command': '/usr/bin/true', 'expect_exit': 0}}, False),
        ('noop-colon', {'enforcement': {'kind': 'test', 'command': ':', 'expect_exit': 0}}, False),
        ('noop-echo', {'enforcement': {'kind': 'test', 'command': 'echo ok', 'expect_exit': 0}}, False),
        ('noop-printf', {'enforcement': {'kind': 'test', 'command': 'printf ok', 'expect_exit': 0}}, False),
        ('noop-exit0', {'enforcement': {'kind': 'test', 'command': 'exit 0', 'expect_exit': 0}}, False),
        ('noop-or-true', {'enforcement': {'kind': 'test', 'command': 'python3 -m pytest -q || true', 'expect_exit': 0}}, False),
        ('nonzero-exit', {'enforcement': {'kind': 'test', 'command': 'python3 -m pytest -k read_model -q', 'expect_exit': 1}}, False),
    )

    LOCAL_BURNDOWN_BAD = (
        ('slack', {'tracking': 'counted', 'breaks': {'count': 1, 'basis': 'measured', 'source': 'git grep'}, 'limit': 2}),
        ('counted-zero', {'tracking': 'counted', 'breaks': {'count': 0, 'basis': 'measured', 'source': 'git grep'}, 'limit': 0}),
        ('above-initial', {'tracking': 'counted', 'breaks': {'count': 3, 'basis': 'measured', 'source': 'git grep'}, 'limit': 3, 'initial_limit': 2}),
        ('fixed-nonzero', {'tracking': 'fixed', 'breaks': {'count': 1, 'basis': 'measured', 'source': 'git grep'}}),
        ('fixed-limit', {'tracking': 'fixed', 'breaks': {'count': 0, 'basis': 'measured', 'source': 'git grep'}, 'limit': 1}),
    )

    def test_every_strict_convention_rejects_review_waivers_and_noop_tests(self):
        strict_map = CG.strict_conventions()
        self.assertGreaterEqual(len(strict_map), 3)
        with tempfile.TemporaryDirectory() as tmp:
            for cv_id, mode in strict_map.items():
                for label, patch, run_check in self.STRICT_BAD_CASES:
                    with self.subTest(cv=cv_id, case=label):
                        rule = _strict_rule(cv_id, mode, patch)
                        problems = CG.contract_apply([_delta_record(rule)], None)
                        self.assertTrue(any(p.startswith('CG-14: CG.R13') for p in problems), problems)
                        if run_check:
                            p = Project(tempfile.mkdtemp(dir=tmp))
                            p.rules(lambda rules, r=rule: rules.append(r))
                            done, report = p.check()
                            self.assertEqual(done.returncode, 1, done.stdout)
                            self.assertEqual(failing(report), {'CG.R13.baseline'}, done.stdout)
                            self.assertEqual(entry(report, 'CG.R13.baseline')['evidence'], ['CG-14'])

    def test_cv12_burndown_rejects_slack_and_rising_limits_across_deltas(self):
        for label, patch in self.LOCAL_BURNDOWN_BAD:
            with self.subTest(local=label):
                rule = _strict_rule('CV-12', 'mechanical-burndown', patch)
                problems = CG.contract_apply([_delta_record(rule)], None)
                self.assertTrue(any(p.startswith('CG-14: CG.R13') for p in problems), problems)
        base_14 = _strict_rule('CV-12', 'mechanical-burndown', {'id': 'CG-14', 'tracking': 'counted', 'breaks': {'count': 1, 'basis': 'measured', 'source': 'git grep'}, 'limit': 1, 'initial_limit': 2})
        base_15 = _strict_rule('CV-12', 'mechanical-burndown', {'id': 'CG-15', 'tracking': 'fixed', 'breaks': {'count': 0, 'basis': 'measured', 'source': 'git grep'}})
        regressions = (
            ('rise-1-to-2', {**base_14, 'breaks': {'count': 2, 'basis': 'measured', 'source': 'git grep'}, 'limit': 2}, 'CG-14'),
            ('fixed-to-counted', {**base_15, 'tracking': 'counted', 'breaks': {'count': 1, 'basis': 'measured', 'source': 'git grep'}, 'limit': 1}, 'CG-15'),
        )
        for label, revised, rid in regressions:
            with self.subTest(delta=label), tempfile.TemporaryDirectory() as tmp:
                fixture, manifest_path, _ = _seed_fold(tmp, [base_14, base_15])
                rec = _delta_record(revised, action='revise')
                problems = CG.contract_apply([rec], argparse.Namespace(manifest=str(manifest_path)))
                self.assertTrue(any(p.startswith(f'{rid}: CG.R13') for p in problems), problems)
                done, report = _fold_and_check(tmp, fixture, [rec])
                self.assertEqual((done.returncode, failing(report)), (1, {'CG.R13'}), done.stdout)
                self.assertEqual(entry(report, 'CG.R13')['evidence'], [rid])
        with tempfile.TemporaryDirectory() as tmp:
            fixture, manifest_path, _ = _seed_fold(tmp, [base_14, base_15])
            down = _delta_record({**base_14, 'tracking': 'fixed', 'breaks': {'count': 0, 'basis': 'measured', 'source': 'git grep'}, 'limit': 0}, action='revise')
            self.assertEqual(CG.contract_apply([down], argparse.Namespace(manifest=str(manifest_path))), [])
            done, report = _fold_and_check(tmp, fixture, [down])
            self.assertEqual((done.returncode, failing(report)), (0, set()), done.stdout)

    def test_language_neutral_templates_pass_rule_schema_r4_and_r13(self):
        templates = load(TEMPLATES)
        self.assertEqual(len(templates), 4)
        root = CG.schema()
        validator = jsonschema.Draft7Validator({**root['definitions']['rule'], 'definitions': root['definitions']})
        strict_map = CG.strict_conventions()
        for rule in templates:
            with self.subTest(template=rule['id']):
                self.assertEqual(list(validator.iter_errors(rule)), [])
                self.assertEqual(CG.local_problems('rule', rule['id'], rule), [])
                self.assertEqual(CG.r13_rule_problems(rule, strict_map, {}), [])
        shell_rule = next(r for r in templates if any(c.get('convention') == 'CV-13' for c in r['cites']))
        rx = re.compile(shell_rule['enforcement']['pattern'])
        for bad_call in ('sidebar={null}', 'hideActions={true}', 'shell({ sidebar: null, hideActions: true })'):
            self.assertIsNotNone(rx.search(bad_call), bad_call)
        self.assertIsNone(rx.search('shell({ section: "orders" })'))
        planted = copy.deepcopy(shell_rule)
        planted['enforcement']['negative_fixture'] = 'shell({ sidebar: null })'
        self.assertIsNotNone(CG.grep_problem(planted['enforcement']))
        self.assertIn(str(CG.CONVENTIONS_PATH), CG.SPEC.schema_files)
        self.assertFalse(any('rule-templates' in p for p in CG.SPEC.schema_files + CG.SOURCE_NAMES))

    def test_noop_shell_wrappers_rejected_and_chained_real_runners_accepted(self):
        wrappers = (
            'env -i true', "sh -ec 'exit 0'", 'bash -lc "exit 0"', "python3 -c 'pass'",
            '(true)', '{ true; }', '! false', 'eval true', 'time true', 'test 1 -eq 1', '[ 1 -eq 1 ]',
        )
        for cmd in wrappers:
            rule = _strict_rule('CV-11', 'mechanical-zero-waiver', {
                'enforcement': {'kind': 'test', 'command': cmd, 'expect_exit': 0},
            })
            problems = CG.contract_apply([_delta_record(rule)], None)
            self.assertTrue(any(p.startswith('CG-14: CG.R13') for p in problems), f'{cmd}: {problems}')
        good = _strict_rule('CV-11', 'mechanical-zero-waiver', {
            'enforcement': {'kind': 'test', 'command': 'echo running && python3 -m pytest -q', 'expect_exit': 0},
        })
        self.assertEqual(CG.contract_apply([_delta_record(good)], None), [])
        with tempfile.TemporaryDirectory() as tmp:
            p = Project(tmp)
            p.rules(lambda rules: rules.append(good))
            done, report = p.check()
            self.assertEqual((done.returncode, failing(report)), (0, set()), done.stdout)

    def test_cv12_slack_count_increase_and_regenerated_burndown_blocked(self):
        from delta import parse_regenerated
        from gate import Gate

        def burn(count, limit):
            return _strict_rule('CV-12', 'mechanical-burndown', {
                'tracking': 'counted', 'limit': limit, 'initial_limit': 2,
                'breaks': {'basis': 'measured', 'count': count, 'source': 'git grep'},
            })

        with tempfile.TemporaryDirectory() as tmp:
            fixture, manifest_path, _ = _seed_fold(tmp, [burn(1, 2)])
            rec = _delta_record(burn(2, 2), action='revise')
            probs = CG.contract_apply([rec], argparse.Namespace(manifest=str(manifest_path)))
            self.assertTrue(any('burn-down regression' in p for p in probs), probs)
            done, report = _fold_and_check(tmp, fixture, [rec])
            self.assertEqual((done.returncode, entry(report, 'CG.R13')['status']), (1, 'fail'))

        with tempfile.TemporaryDirectory() as tmp:
            fixture, manifest_path, _ = _seed_fold(tmp, [burn(1, 1)])
            baseline = manifest_path.parent / CLEAN.name
            regen = manifest_path.parent / CLEAN.name.replace('20261101T000000Z', '20261114T000001Z')
            doc = load(baseline)
            doc['rules'][-1] = burn(2, 2)
            regen.write_text(json.dumps(doc, indent=1) + '\n')
            for row in fixture.manifest['stages']:
                src = FIX / 'upstream' / row['id']
                if src.is_dir():
                    row['artifacts'] = [{'path': str(p), 'sha256': L.sha256_file(str(p))} for p in src.glob('*.json')]
            fixture.write_delta('coding-guidelines', [], regenerated=parse_regenerated([f'{regen}={baseline}']))
            gate = Gate(fixture.manifest, stage_inputs={'coding-guidelines': {
                'tooling': FIX / 'inputs' / 'tooling.json', 'rule-catalog': FIX / 'inputs' / 'rule-catalog.json',
            }})
            try:
                issues, _, _, reports = gate.run(fixture.cr, ['coding-guidelines'], [str(manifest_path.parent)])
            finally:
                gate.close()
            self.assertTrue([i for i in issues if i[0] == 'G2'], issues)
            self.assertEqual(entry(reports['coding-guidelines'], 'CG.R13')['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
