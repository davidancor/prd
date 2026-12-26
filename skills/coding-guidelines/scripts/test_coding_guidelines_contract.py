#!/usr/bin/env python3
"""Tests of the stage contract form of coding_guidelines.py: check, apply and draw, on the hand fixtures.

Run: /usr/local/bin/python3 -m pytest skills/coding-guidelines/scripts -q -p no:cacheprovider
"""
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SKILLS = SKILL.parent
CHANGE = SKILLS / 'change' / 'scripts'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CHANGE))
import jsonschema  # noqa: E402
import coding_guidelines as CG  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'coding_guidelines.py'
FIX = HERE / 'fixtures'
UP = FIX / 'upstream'
INPUTS = FIX / 'inputs'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
PROPOSED = SKILL / 'references' / 'stage-row-proposed.json'
REQUIRED = ('requirements', 'fmea', 'decision-network', 'data-flows', 'form-function', 'n2')
OPTIONAL = ('class-model', 'data-schema', 'api-design')
RECORD_RULES = ('S1', 'R1', 'R2', 'R3', 'R4', 'R5', 'R7', 'R8', 'R10', 'R12')
STAGE_RULES = ('R6', 'R9', 'R11')
ALL_RULES = {f'CG.{r}' for r in RECORD_RULES} | {f'CG.{r}.baseline' for r in RECORD_RULES} | {f'CG.{r}' for r in STAGE_RULES}
AUTHORED = 'coding-guidelines-v1-20261101T000000Z.json'
CONFIG = 'lint-config-biome-20261101T000000Z.json'


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, doc):
    Path(path).write_text(json.dumps(doc, indent=1) + '\n')


def parts(pointer):
    return [p.replace('~1', '/').replace('~0', '~') for p in pointer.split('/')[1:]]


def apply_edit(doc, spec):
    op, pointer, value = spec['op'], spec['pointer'], spec.get('value')
    *head, last = parts(pointer)
    node = doc
    for p in head:
        node = node[int(p)] if isinstance(node, list) else node[p]
    if op == 'set':
        if isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value
    elif op == 'append':
        (node[int(last)] if isinstance(node, list) else node[last]).append(value)
    elif op == 'remove':
        del node[int(last) if isinstance(node, list) else last]
    else:
        raise ValueError(op)


def failing(report):
    return {r['rule_id'] for r in report['rules'] if r['status'] == 'fail'}


def entry(report, rule_id):
    return next(r for r in report['rules'] if r['rule_id'] == rule_id)


class Project:
    """The clean copy in a temp folder. Upstream copies and inputs are read in place unless a test copies one."""

    def __init__(self, root):
        self.root = Path(root)
        self.copy = self.root / 'copy'
        self.copy.mkdir()
        shutil.copy(FIX / 'clean' / AUTHORED, self.copy / AUTHORED)
        shutil.copy(FIX / 'clean' / CONFIG, self.copy / CONFIG)
        self.up = {s: UP / s for s in REQUIRED + OPTIONAL}
        self.inputs = {'tooling': INPUTS / 'tooling.json', 'rule-catalog': INPUTS / 'rule-catalog.json'}
        self.runs = 0

    def edit(self, name, fn):
        path = self.copy / name
        doc = load(path)
        fn(doc)
        dump(path, doc)

    def rules(self, fn):
        self.edit(AUTHORED, lambda d: fn(d['rules']))

    def apply(self, edits):
        for e in edits:
            name = AUTHORED if e['file'] == 'coding-guidelines' else CONFIG
            self.edit(name, lambda d, e=e: apply_edit(d, e))

    def own_upstream(self, stage, fn):
        """Copy one upstream folder into the temp folder and edit the copy."""
        folder = self.root / ('up-' + stage)
        shutil.copytree(UP / stage, folder)
        for path in folder.glob('*.json'):
            doc = load(path)
            fn(doc)
            dump(path, doc)
        self.up[stage] = folder

    def own_input(self, name, fn):
        path = self.root / f'{name}.json'
        doc = load(self.inputs[name])
        fn(doc)
        dump(path, doc)
        self.inputs[name] = path

    def set_changed(self, ids, applied=()):
        dump(self.copy / 'merge-provenance.json', {'_schema': 'prd.change-merge.v1', 'change_records': list(ids), 'applied': list(applied)})

    def check(self, upstream=REQUIRED + OPTIONAL, inputs=('tooling', 'rule-catalog')):
        self.runs += 1
        report = self.root / f'report-{self.runs}.json'
        args = ['check', '--copy', self.copy, '--report', report]
        for stage in upstream:
            args += ['--upstream', f'{stage}={self.up[stage]}']
        for name in inputs:
            args += [f'--{name}', self.inputs[name]]
        done = run(*args)
        return done, (load(report) if report.exists() else None)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.p = Project(self.tmp)

    def fails_only(self, expected, upstream=REQUIRED + OPTIONAL, inputs=('tooling', 'rule-catalog')):
        done, report = self.p.check(upstream, inputs)
        self.assertIsNotNone(report, done.stdout + done.stderr)
        self.assertEqual(failing(report), set(expected), done.stdout)
        self.assertEqual(done.returncode, 1 if expected else 0, done.stdout + done.stderr)
        return report, done


class CleanFixture(Case):
    def test_the_clean_fixture_passes_every_rule(self):
        report, _ = self.fails_only(set())
        self.assertEqual(report['verdict'], 'pass')
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(report)

    def test_the_report_holds_every_rule_once(self):
        report, _ = self.fails_only(set())
        self.assertEqual({r['rule_id'] for r in report['rules']}, ALL_RULES)

    def test_guide_row_is_the_rule_id(self):
        report, _ = self.fails_only(set())
        for r in report['rules']:
            self.assertEqual(r['guide_row'], re.match(r'CG\.(S1|R\d+)', r['rule_id']).group(0))

    def test_the_sources_are_the_stage_schema_and_the_convention_list(self):
        report, _ = self.fails_only(set())
        self.assertEqual([(s['path'], s['sha256']) for s in report['sources']],
                         [('skills/coding-guidelines/references/coding-guidelines.schema.json', SC.sha256_bytes(SKILL / 'references' / 'coding-guidelines.schema.json')),
                          ('skills/coding-guidelines/references/conventions.md', SC.sha256_bytes(SKILL / 'references' / 'conventions.md'))])

    def test_the_review_count_and_share_are_printed(self):
        _, done = self.fails_only(set())
        self.assertIn('CG.R9 review rules: 2 of 13, 15 percent', done.stdout)


class NegativeFixtures(Case):
    FILES = sorted((FIX / 'negative').glob('*.json'))

    def test_the_five_fixtures_of_the_brief_are_there(self):
        self.assertEqual({load(f)['fails'] for f in self.FILES}, {'CG.R2', 'CG.R3', 'CG.R5', 'CG.R8', 'CG.R11'})

    def test_each_fixture_fails_its_rule_and_no_other(self):
        for path in self.FILES:
            fixture = load(path)
            with self.subTest(fixture=path.name):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.apply(fixture['edits'])
                done, report = p.check()
                rule = fixture['fails'] + ('' if fixture['fails'] == 'CG.R11' else '.baseline')
                self.assertEqual(failing(report), {rule}, done.stdout)
                self.assertEqual(entry(report, rule)['evidence'], fixture['evidence'])
                self.assertEqual(done.returncode, 1)

    def test_a_record_of_the_open_change_fails_the_record_class(self):
        for path in self.FILES:
            fixture = load(path)
            if fixture['fails'] == 'CG.R11':
                continue
            with self.subTest(fixture=path.name):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.apply(fixture['edits'])
                p.set_changed(fixture['evidence'])
                done, report = p.check()
                self.assertEqual(failing(report), {fixture['fails']}, done.stdout)
                self.assertEqual(entry(report, fixture['fails'])['class'], 'record')
                self.assertEqual(entry(report, fixture['fails'])['evidence'], fixture['evidence'])
                self.assertEqual(report['counts'], {'record_failures': 1, 'stage_failures': 0})


class MissingInputs(Case):
    def test_absent_optional_copies_are_not_run_and_name_the_rules_that_cite_them(self):
        report, _ = self.fails_only({'CG.R1.class-model', 'CG.R1.data-schema', 'CG.R1.api-design',
                                     'CG.R12.class-model', 'CG.R12.data-schema', 'CG.R12.api-design'}, upstream=REQUIRED)
        self.assertEqual(entry(report, 'CG.R1.class-model')['evidence'], ['no --upstream class-model=<copy>, cited by CG-9'])
        self.assertEqual(entry(report, 'CG.R1.api-design')['evidence'], ['no --upstream api-design=<copy>, cited by CG-10, CG-13'])
        self.assertEqual(entry(report, 'CG.R12.data-schema')['evidence'], ['no --upstream data-schema=<copy>, so the names it sets are not read'])
        for rid in failing(report):
            self.assertIs(entry(report, rid).get('not_run'), True)
            self.assertEqual(entry(report, rid)['class'], 'stage')

    def test_an_absent_optional_copy_that_no_rule_cites_is_not_run_for_names_only(self):
        self.p.rules(lambda rules: rules.remove(next(r for r in rules if r['id'] == 'CG-9')))
        self.fails_only({'CG.R12.class-model'}, upstream=REQUIRED + ('data-schema', 'api-design'))

    def test_an_absent_tooling_input_is_not_run_for_the_tooling_cites(self):
        report, _ = self.fails_only({'CG.R1.tooling'}, inputs=('rule-catalog',))
        self.assertEqual(entry(report, 'CG.R1.tooling')['evidence'], ['no --tooling input, cited by TOOL.linter, TOOL.test_framework'])

    def test_an_absent_rule_catalog_is_not_run(self):
        report, _ = self.fails_only({'CG.R3.baseline'}, inputs=('tooling',))
        self.assertEqual(entry(report, 'CG.R3.baseline')['evidence'], ['no --rule-catalog input'])
        self.assertIs(entry(report, 'CG.R3.baseline')['not_run'], True)

    def test_a_catalog_of_another_tool_is_not_run(self):
        self.p.own_input('rule-catalog', lambda d: d.update(tool='eslint'))
        report, _ = self.fails_only({'CG.R3.baseline'})
        self.assertEqual(entry(report, 'CG.R3.baseline')['evidence'], ['the rule catalog is for eslint, and the tooling linter is biome'])

    def test_an_absent_required_copy_is_bad_input(self):
        for stage in REQUIRED:
            with self.subTest(stage=stage):
                done, report = self.p.check(upstream=[s for s in REQUIRED + OPTIONAL if s != stage])
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn(f'--upstream {stage}=<copy>', done.stderr)
                self.assertIsNone(report)

    def test_a_copy_with_no_authored_file_is_bad_input(self):
        (self.p.copy / AUTHORED).unlink()
        done, report = self.p.check()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIsNone(report)

    def test_an_input_file_that_does_not_exist_is_bad_input(self):
        self.p.inputs['tooling'] = Path(self.tmp) / 'no-such-input'
        done, report = self.p.check()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIsNone(report)

    def test_check_never_overwrites_a_report(self):
        report = Path(self.tmp) / f'report-{self.p.runs + 1}.json'
        report.write_text('{}')
        done, _ = self.p.check()
        self.assertEqual(done.returncode, 2)
        self.assertEqual(report.read_text(), '{}')

    def test_a_missing_jsonschema_module_is_bad_input(self):
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            with self.assertRaisesRegex(SC.BadInput, 'jsonschema module is missing'):
                CG.contract_check(None, None)


class CiteRule(Case):
    def cite(self, cite):
        self.p.rules(lambda rules: rules[0]['cites'].append(cite))

    def test_each_kind_of_bad_cite_fails_its_rule(self):
        for cite in ({'stage': 'tech-stack', 'id': 'TS.1'}, {'stage': 'fmea', 'id': 'FM.9'}, {'stage': 'class-model', 'pointer': '/naming_rules/7'},
                     {'stage': 'fmea', 'id': 'FM.2', 'pointer': '/rows/0'}, {'convention': 'CV-99'}, {'input': 'tooling', 'id': 'TL-9'},
                     {'input': 'budget', 'id': 'B-1'}):
            with self.subTest(cite=cite):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.rules(lambda rules, cite=cite: rules[0]['cites'].append(cite))
                done, report = p.check()
                self.assertEqual(failing(report), {'CG.R1.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'CG.R1.baseline')['evidence'], ['CG-1'])

    def test_a_pointer_and_an_id_that_agree_resolve(self):
        self.cite({'stage': 'fmea', 'id': 'FM.1', 'pointer': '/rows/0'})
        self.cite({'stage': 'api-design', 'id': 'RS.01', 'pointer': '/resource_names/RS.01'})
        self.fails_only(set())

    def test_a_value_under_a_key_ending_in_id_is_not_a_record_id(self):
        self.p.own_upstream('fmea', lambda d: d['rows'][0].update(legacy_id='FM-E-9'))
        self.cite({'stage': 'fmea', 'id': 'FM-E-9'})
        self.fails_only({'CG.R1.baseline'})


class CiteAndEnforcementCount(Case):
    def test_a_rule_with_no_enforcement_fails(self):
        self.p.rules(lambda rules: rules[3].pop('enforcement'))
        report, _ = self.fails_only({'CG.R2.baseline'})
        self.assertEqual(entry(report, 'CG.R2.baseline')['evidence'], ['CG-4'])

    def test_a_disposition_and_a_tool_with_no_cite_fail(self):
        def strip(doc):
            doc['dispositions'][0]['cites'] = []
            doc['tooling'][1]['cites'] = []
        self.p.edit(AUTHORED, strip)
        report, _ = self.fails_only({'CG.R2.baseline', 'CG.R6'})
        self.assertEqual(entry(report, 'CG.R2.baseline')['evidence'], ['TOOL.test_framework', 'CGD-1'])


class GrepRule(Case):
    def test_a_pattern_that_does_not_compile_or_does_not_tell_its_fixtures_apart_fails(self):
        for change in ({'pattern': 'query\\('}, {'positive_fixture': "db.query('x')", 'pattern': '\\$\\{'},
                       {'negative_fixture': 'db.query(`a ${b}`)'}, {'pattern': '(unclosed'}):
            with self.subTest(change=change):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.rules(lambda rules, change=change: rules[6]['enforcement'].update(change))
                done, report = p.check()
                self.assertEqual(failing(report), {'CG.R4.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'CG.R4.baseline')['evidence'], ['CG-7'])


class NumberRule(Case):
    def fails_number(self, fn, rule_id):
        self.p.rules(fn)
        report, _ = self.fails_only({'CG.R5.baseline'})
        self.assertEqual(entry(report, 'CG.R5.baseline')['evidence'], [rule_id])

    def test_a_number_in_the_text_with_no_value_fails(self):
        self.fails_number(lambda rules: rules[3].update(text='A supplier price list shall be parsed by its schema within 3 steps.'), 'CG-4')

    def test_a_number_in_the_linter_options_with_no_value_fails(self):
        def bump(rules):
            rules[0]['enforcement']['options']['maxLength'] = 40
        self.p.edit(CONFIG, lambda d: d['config']['linter']['rules']['style']['useFilenamingConvention']['options'].update(maxLength=40))
        self.fails_number(bump, 'CG-1')

    def test_a_number_from_an_unresolved_constant_fails(self):
        self.fails_number(lambda rules: rules[3].update(text='Tests shall cover 80 percent of the price import.',
                                                        values={'coverage': {'stage': 'requirements', 'id': 'PAR-3', 'value': 80}}), 'CG-4')

    def test_an_estimate_with_no_number_passes(self):
        self.p.rules(lambda rules: rules[3].update(text='Tests shall cover the price import.',
                                                   values={'coverage': {'stage': 'requirements', 'id': 'PAR-3', 'value': None, 'basis': 'Estimate'}}))
        self.fails_only(set())

    def test_a_wrong_key_of_an_object_constant_fails(self):
        self.fails_number(lambda rules: rules[5]['values']['read_timeout_ms'].update(key='read_seconds'), 'CG-6')

    def test_a_write_key_value_that_differs_fails(self):
        self.fails_number(lambda rules: rules[5]['values']['read_timeout_ms'].update(key='write_ms'), 'CG-6')

    def test_a_pointer_value_that_differs_fails(self):
        self.fails_number(lambda rules: (rules[12].update(text='A route shall hold at most 3 static segments after its version.'),
                                         rules[12]['values']['max_static_segments'].update(value=3)), 'CG-13')

    def test_a_constant_that_is_not_in_the_copy_fails(self):
        self.fails_number(lambda rules: rules[2]['values']['max_complexity'].update(id='PAR-9'), 'CG-3')


class CoverageRule(Case):
    def test_an_nfr_or_failure_mode_with_no_rule_and_no_disposition_fails(self):
        self.p.edit(AUTHORED, lambda d: d['dispositions'].clear())
        report, _ = self.fails_only({'CG.R6'})
        self.assertEqual(entry(report, 'CG.R6')['evidence'], ['NFR-3', 'FM.3'])


class IdRule(Case):
    def test_a_repeated_id_fails(self):
        self.p.rules(lambda rules: rules[5].update(id='CG-4'))
        report, _ = self.fails_only({'CG.R7.baseline'})
        self.assertEqual(entry(report, 'CG.R7.baseline')['evidence'], ['CG-4'])

    def test_an_id_added_again_after_it_was_retired_fails(self):
        self.p.set_changed([], applied=[{'id': 'CG-4', 'action': 'retire'}, {'id': 'CG-4', 'action': 'add'}])
        report, _ = self.fails_only({'CG.R7.baseline'})
        self.assertEqual(entry(report, 'CG.R7.baseline')['evidence'], ['CG-4'])


class ToolRule(Case):
    def test_a_tooling_block_that_differs_from_its_input_row_fails(self):
        self.p.own_input('tooling', lambda d: d['rows'][0].update(product='eslint'))
        report, _ = self.fails_only({'CG.R8.baseline'})
        self.assertEqual(entry(report, 'CG.R8.baseline')['evidence'], ['TOOL.linter'])

    def test_a_formatter_rule_with_no_formatter_in_tooling_fails(self):
        self.p.rules(lambda rules: rules[10].update(enforcement={'kind': 'formatter', 'tool': 'biome', 'rule_name': 'lineEnding', 'config_path': 'biome.json'}))
        report, _ = self.fails_only({'CG.R8.baseline'})
        self.assertEqual(entry(report, 'CG.R8.baseline')['evidence'], ['CG-11'])


class CountedRule(Case):
    def test_a_counted_rule_needs_a_limit_a_measured_count_and_a_count_at_or_under_it(self):
        for change in ({'limit': None}, {'limit': 11}, {'breaks': {'count': None, 'basis': 'Estimate'}}):
            with self.subTest(change=change):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.rules(lambda rules, change=change: [rules[1].pop(k) if v is None else rules[1].update({k: v}) for k, v in change.items()])
                done, report = p.check()
                self.assertEqual(failing(report), {'CG.R10.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'CG.R10.baseline')['evidence'], ['CG-2'])


class ConfigRule(Case):
    def r11(self):
        report, _ = self.fails_only({'CG.R11'})
        return entry(report, 'CG.R11')['evidence']

    def test_no_config_in_the_copy_fails(self):
        (self.p.copy / CONFIG).unlink()
        self.assertEqual(self.r11(), ['no lint-config-biome-*.json in the copy, and CG-1, CG-2, CG-3, CG-5 are linter rules'])

    def test_a_linter_rule_missing_from_the_config_fails(self):
        self.p.edit(CONFIG, lambda d: d['config']['linter']['rules']['suspicious'].pop('noExplicitAny'))
        self.assertEqual(self.r11(), ['CG-2 suspicious/noExplicitAny: not on in the config'])

    def test_a_config_with_the_recommended_set_on_fails(self):
        self.p.edit(CONFIG, lambda d: d['config']['linter']['rules'].update(recommended=True))
        self.assertEqual(self.r11(), ['/config/linter/rules/recommended: must be false, so that no rule is on without a CG rule'])

    def test_a_setting_that_differs_from_the_rule_fails(self):
        self.p.edit(CONFIG, lambda d: d['config']['linter']['rules']['suspicious'].update(noExplicitAny='warn'))
        self.assertEqual(self.r11(), ['CG-2 suspicious/noExplicitAny: the config differs from the config built from the rules'])

    def test_a_config_rule_that_names_the_wrong_rule_id_fails(self):
        self.p.edit(CONFIG, lambda d: d['rule_ids'].update({'suspicious/noExplicitAny': ['CG-7']}))
        self.assertEqual(self.r11(), ['suspicious/noExplicitAny: rule_ids names CG-7, and the linter rules of the file that set it are CG-2'])

    def test_two_configs_for_one_linter_fail(self):
        shutil.copy(self.p.copy / CONFIG, self.p.copy / CONFIG.replace('20261101', '20261102'))
        self.assertEqual(self.r11(), ['the copy holds 2 lint-config-biome-*.json files, and one is allowed'])

    def test_no_linter_rule_and_no_config_passes(self):
        (self.p.copy / CONFIG).unlink()
        self.p.rules(lambda rules: [r.update(enforcement={'kind': 'review', 'why_not_mechanical': 'A reader checks it.'}) for r in rules
                                    if r['enforcement']['kind'] == 'linter'])
        self.fails_only(set())


class NameRule(Case):
    def test_a_rule_that_restates_an_upstream_name_fails(self):
        for text in ('A money column shall end in `_cents`.', 'A supplier hook shall post to /v2/hooks/flour.',
                     'A bad body shall answer `bad_input`.', 'A list route shall be named `suppliers`.',
                     'An association shall never end in _ref.'):
            with self.subTest(text=text):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.rules(lambda rules, text=text: rules[8].update(text=text))
                done, report = p.check()
                self.assertEqual(failing(report), {'CG.R12.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'CG.R12.baseline')['evidence'], ['CG-9'])
                self.assertIn('CG.R12 CG-9:', done.stdout)

    def test_a_copy_that_holds_none_of_its_naming_fields_is_not_run(self):
        self.p.own_upstream('class-model', lambda d: (d.pop('naming_rules'), d.update(classes=[])))
        self.p.rules(lambda rules: rules.remove(next(r for r in rules if r['id'] == 'CG-9')))
        report, _ = self.fails_only({'CG.R12.class-model'})
        self.assertEqual(entry(report, 'CG.R12.class-model')['evidence'], ['the class-model copy holds none of its naming fields: naming_rules'])
        self.assertIs(entry(report, 'CG.R12.class-model')['not_run'], True)

    def test_a_plain_word_that_matches_a_resource_name_passes(self):
        self.p.rules(lambda rules: rules[8].update(text='An association field to suppliers shall follow the naming rules of the class model.'))
        self.fails_only(set())


class ContractApply(unittest.TestCase):
    def setUp(self):
        self.doc = load(FIX / 'clean' / AUTHORED)

    def record(self, rid, body, **opts):
        action = opts.get('action', 'add')
        kind = opts.get('kind', 'rule')
        return {'id': rid, 'action': action, 'kind': kind, 'up': ['CR-1', 'NFR-2'], 'body': body}

    def rule(self, **change):
        body = {k: v for k, v in copy.deepcopy(self.doc['rules'][3]).items() if k != 'id'}
        body.update(change)
        return body

    def test_good_records_pass(self):
        records = [self.record('CG-14', self.rule()),
                   self.record('CGD-3', {'cites': [{'stage': 'fmea', 'id': 'FM.3'}], 'reason': 'A hardware failure.'}, kind='disposition'),
                   self.record('TOOL.formatter', {'tool': 'biome', 'version': '2.6.8', 'cites': [{'input': 'tooling', 'id': 'TL-1'}]}, kind='tool'),
                   self.record('CG-4', self.rule(), action='revise'),
                   {'id': 'CG-2', 'action': 'retire', 'up': ['CR-1']},
                   {'id': 'EFF.coding-guidelines.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'none'}}]
        self.assertEqual(CG.contract_apply(records, None), [])

    def test_a_schema_problem_is_named_with_its_record(self):
        problems = CG.contract_apply([self.record('CG-14', self.rule(area='style'))], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('CG-14: CG.S1') and 'area' in problems[0], problems)

    def test_the_rules_that_need_no_other_stage_run_in_apply(self):
        grep = copy.deepcopy(self.doc['rules'][6]['enforcement'])
        grep['pattern'] = '(unclosed'
        counted = self.rule(tracking='counted', breaks={'count': 3, 'basis': 'measured', 'source': 'a run'})
        problems = CG.contract_apply([self.record('CG-14', self.rule(enforcement=grep)), self.record('CG-15', counted),
                                      self.record('CG-16', self.rule(cites=[]))], None)
        self.assertEqual([p.split(':')[0] + ' ' + p.split(' ')[1] for p in problems], ['CG-14 CG.R4', 'CG-15 CG.R10', 'CG-16 CG.R2'])

    def test_shape_problems_are_reported(self):
        problems = CG.contract_apply([{'id': 'XX-1', 'action': 'add', 'up': ['CR-1'], 'body': {}},
                                      {'id': 'CG-14', 'action': 'add', 'body': self.rule()}, 1], None)
        self.assertTrue(any('XX-1' in p and 'does not match' in p for p in problems), problems)
        self.assertTrue(any('CG-14' in p and 'up-links' in p for p in problems), problems)
        self.assertIn('records/2 is not an object', problems)

    def test_a_missing_jsonschema_module_is_bad_input(self):
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            with self.assertRaisesRegex(SC.BadInput, 'jsonschema module is missing'):
                CG.contract_apply([self.record('CG-14', self.rule())], None)


def project_plans(root):
    """A manifest and a change request on the real stage graph, from the change skill's test fixture."""
    from test_change import Fixture, CR_ID
    fixture = Fixture(str(root))
    manifest = root / 'change-links-fix-20261114T000000Z.json'
    fixture.manifest['project'] = 'fix'
    dump(manifest, fixture.manifest)
    dump(root / f'change-request-{CR_ID}-20261114T000000Z.json', fixture.cr)
    return fixture, manifest, CR_ID


class ApplyCommand(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.fixture, self.manifest, self.cr = project_plans(self.root)
        body = {k: v for k, v in load(FIX / 'clean' / AUTHORED)['rules'][3].items() if k != 'id'}
        self.good = {'id': 'CG-14', 'action': 'add', 'kind': 'rule', 'up': [self.cr, 'FM.2'], 'body': body}

    def apply(self, records):
        path = self.root / 'records.json'
        dump(path, records)
        return run('apply', '--manifest', self.manifest, '--cr', self.cr, '--records', path, '--out-dir', self.root)

    def test_a_bad_record_is_refused_and_nothing_is_written(self):
        done = self.apply([{**self.good, 'body': {**self.good['body'], 'area': 'style'}}])
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('CG-14: CG.S1', done.stdout)
        self.assertEqual(list(self.root.glob('change-delta-*')), [])

    @unittest.skipIf('coding-guidelines' in __import__('links').load_stages()[1], 'stages.json holds the coding-guidelines row now')
    def test_a_good_record_waits_for_the_stage_row(self):
        """stages.json has no coding-guidelines row until lane P adds it, so the delta cannot be written yet."""
        done = self.apply([self.good])
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn('unknown stage coding-guidelines', done.stderr)
        self.assertEqual(list(self.root.glob('change-delta-*')), [])


class ProposedRow(unittest.TestCase):
    def setUp(self):
        self.row = load(PROPOSED)

    def test_the_row_names_the_script_the_check_and_the_inputs(self):
        stage = self.row['stage']
        self.assertEqual(stage['id'], 'coding-guidelines')
        self.assertTrue((SKILLS.parent / stage['script']).exists())
        self.assertEqual(stage['check_command'], ['{python}', '{script}', 'check', '--copy', '{copy}', '--report', '{report}'])
        self.assertEqual(stage['inputs'], ['tooling', 'rule-catalog'])
        self.assertIs(stage['drawing'], False)

    def test_the_edges_read_the_six_upstream_stages_and_feed_the_handoff(self):
        edges = {(e['from'], e['to']) for e in self.row['edges']}
        self.assertEqual(edges, {(s, 'coding-guidelines') for s in REQUIRED} | {('coding-guidelines', 'architecture-handoff')})
        self.assertEqual({e['from'] for e in self.row['edges_when_built']}, set(OPTIONAL))

    def test_each_record_id_of_the_clean_file_has_one_merge_target(self):
        doc = load(FIX / 'clean' / AUTHORED)
        ids = [r['id'] for key in ('rules', 'dispositions', 'tooling') for r in doc[key]] + ['EFF.coding-guidelines.CR-1']
        for rid in ids:
            hits = [t for t in self.row['merge_targets'] if re.match(t['ids'], rid)]
            self.assertEqual(len(hits), 1, rid)


class FoldPath(unittest.TestCase):
    """The proposed row laid into a temp copy of stages.json: delta.py writes the delta, merge.py writes the copy, check judges it."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        row = load(PROPOSED)
        stages = load(CHANGE.parent / 'stages.json')
        for s in stages['stages']:
            if s['n'] >= row['stage']['n']:
                s['n'] += 1
        stages['stages'].append(row['stage'])
        stages['edges'] += row['edges']
        stages['merge_targets']['coding-guidelines'] = row['merge_targets']
        self.stages = self.root / 'stages.json'
        dump(self.stages, stages)
        self.plans = self.root / 'plans'
        self.plans.mkdir()
        self.fixture, self.manifest, self.cr = project_plans(self.plans)
        self.fixture.cr['entry_stages'] = ['coding-guidelines']  # the change starts at this stage, so no upstream stage is stale
        import links as L
        L.fill_stages(self.fixture.manifest, str(self.stages))
        stage = next(s for s in self.fixture.manifest['stages'] if s['id'] == 'coding-guidelines')
        for name in (AUTHORED, CONFIG):
            shutil.copy(FIX / 'clean' / name, self.plans / name)
            stage['artifacts'].append({'path': str(self.plans / name), 'sha256': L.sha256_file(str(self.plans / name))})

    def fold(self, record):
        from merge import write_copy
        self.fixture.write_delta('coding-guidelines', [record], stages_path=str(self.stages))
        folder = self.root / 'copy'
        write_copy(self.fixture.manifest, 'coding-guidelines', self.fixture.cr, str(folder), stages_path=str(self.stages))
        report = self.root / 'report.json'
        args = ['check', '--copy', folder, '--report', report, '--tooling', INPUTS / 'tooling.json', '--rule-catalog', INPUTS / 'rule-catalog.json']
        for stage in REQUIRED + OPTIONAL:
            args += ['--upstream', f'{stage}={UP / stage}']
        done = run(*args)
        return done, load(report)

    def body(self, **change):
        body = {k: v for k, v in load(FIX / 'clean' / AUTHORED)['rules'][3].items() if k != 'id'}
        body.update(change)
        return body

    def test_a_good_record_folds_into_a_copy_that_passes(self):
        done, report = self.fold({'id': 'CG-14', 'action': 'add', 'kind': 'rule', 'up': ['CR-1', 'FM.2'], 'body': self.body()})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('CG-14', report['change_records'])

    def test_a_bad_record_of_the_change_fails_the_record_class(self):
        done, report = self.fold({'id': 'CG-14', 'action': 'add', 'kind': 'rule', 'up': ['CR-1', 'FM.2'],
                                  'body': self.body(text='A price list shall be parsed in 3 steps.')})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(failing(report), {'CG.R5'})
        self.assertEqual(entry(report, 'CG.R5')['evidence'], ['CG-14'])


class Draw(unittest.TestCase):
    def test_draw_is_not_built(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f'coding-guidelines-{AUTHORED[-21:-5]}.openflow.json'
            done = run('draw', '--copy', FIX / 'clean' / AUTHORED, '--out', out)
            self.assertEqual(done.returncode, 2)
            self.assertIn('draw is not built', done.stderr)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
