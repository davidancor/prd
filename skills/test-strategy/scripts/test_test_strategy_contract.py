#!/usr/bin/env python3
"""Tests of the stage contract form of test_strategy.py: check, apply and draw, on the hand fixtures.

Run: /usr/local/bin/python3 -m pytest skills/test-strategy/scripts -q -p no:cacheprovider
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
import test_strategy as TS  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'test_strategy.py'
FIX = HERE / 'fixtures'
UP = FIX / 'upstream'
INPUTS = FIX / 'inputs'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
PROPOSED = SKILL / 'references' / 'stage-row-proposed.json'
CG_PROPOSED = SKILLS / 'coding-guidelines' / 'references' / 'stage-row-proposed.json'
REQUIRED = ('requirements', 'use-cases', 'fmea', 'decision-network', 'n2')
OPTIONAL = ('interface-matrix', 'coding-guidelines', 'api-design')
RECORD_RULES = ('S1', 'R1', 'R2', 'R3', 'R4', 'R9', 'R11')
STAGE_RULES = ('R8', 'R10')
ALL_RULES = {f'TS.{r}' for r in RECORD_RULES} | {f'TS.{r}.baseline' for r in RECORD_RULES} | {f'TS.{r}' for r in STAGE_RULES}
STAMP = '20261101T000000Z'
AUTHORED = f'test-strategy-v1-{STAMP}.json'
MD_NAME = f'test-strategy-{STAMP}.md'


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
    """The clean copy in a temp folder. Before each check the markdown is built again from the copy,
    unless a test gives its own markdown file or none. Upstream copies and inputs are read in place unless a test copies one."""

    def __init__(self, root):
        self.root = Path(root)
        self.copy = self.root / 'copy'
        self.copy.mkdir()
        shutil.copy(FIX / 'clean' / AUTHORED, self.copy / AUTHORED)
        self.up = {s: UP / s for s in REQUIRED + OPTIONAL}
        self.inputs = {'tooling': INPUTS / 'tooling.json'}
        self.markdown = 'build'
        self.runs = 0

    def edit(self, fn):
        doc = load(self.copy / AUTHORED)
        fn(doc)
        dump(self.copy / AUTHORED, doc)

    def apply(self, edits):
        for e in edits:
            self.edit(lambda d, e=e: apply_edit(d, e))

    def own_upstream(self, stage, fn):
        """Copy one upstream folder into the temp folder and edit the copy."""
        folder = self.root / ('up-' + stage)
        shutil.copytree(UP / stage, folder)
        for path in folder.glob('*.json'):
            doc = load(path)
            fn(path.name, doc)
            dump(path, doc)
        self.up[stage] = folder

    def set_changed(self, ids, applied=()):
        dump(self.copy / 'merge-provenance.json', {'_schema': 'prd.change-merge.v1', 'change_records': list(ids), 'applied': list(applied)})

    def check(self, upstream=REQUIRED + OPTIONAL, inputs=('tooling',)):
        self.runs += 1
        report = self.root / f'report-{self.runs}.json'
        args = ['check', '--copy', self.copy, '--report', report]
        for stage in upstream:
            args += ['--upstream', f'{stage}={self.up[stage]}']
        for name in inputs:
            args += [f'--{name}', self.inputs[name]]
        if self.markdown == 'build':
            md = self.root / f'markdown-{self.runs}.md'
            md.write_text(TS.markdown(load(self.copy / AUTHORED)))
            args += ['--markdown', md]
        elif self.markdown is not None:
            args += ['--markdown', self.markdown]
        done = run(*args)
        return done, (load(report) if report.exists() else None)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.p = Project(self.tmp)

    def fails_only(self, expected, upstream=REQUIRED + OPTIONAL, inputs=('tooling',)):
        done, report = self.p.check(upstream, inputs)
        self.assertIsNotNone(report, done.stdout + done.stderr)
        self.assertEqual(failing(report), set(expected), done.stdout)
        self.assertEqual(done.returncode, 1 if expected else 0, done.stdout + done.stderr)
        return report, done

    def fails_one(self, rule, ids):
        """The edit fails one rule on the given records, and no other rule."""
        name = rule if rule in {f'TS.{r}' for r in STAGE_RULES} else rule + '.baseline'
        report, done = self.fails_only({name})
        self.assertEqual(entry(report, name)['evidence'], ids, done.stdout)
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
            self.assertEqual(r['guide_row'], re.match(r'TS\.(S1|R\d+)', r['rule_id']).group(0))

    def test_the_source_is_the_stage_schema(self):
        report, _ = self.fails_only(set())
        self.assertEqual([(s['path'], s['sha256']) for s in report['sources']],
                         [('skills/test-strategy/references/test-strategy.schema.json', SC.sha256_bytes(SKILL / 'references' / 'test-strategy.schema.json'))])

    def test_a_gate_with_an_estimate_budget_is_named_as_skipped_by_the_order_rule(self):
        _, done = self.fails_only(set())
        self.assertIn('TS.R8 TG-3: skipped, its time budget is Estimate', done.stdout)

    def test_the_markdown_fixture_is_the_build_of_the_clean_file(self):
        self.assertEqual((FIX / 'clean' / MD_NAME).read_text(), TS.markdown(load(FIX / 'clean' / AUTHORED)))

    def test_the_markdown_fixture_passes_as_given(self):
        self.p.markdown = FIX / 'clean' / MD_NAME
        self.fails_only(set())


class NegativeFixtures(Case):
    FILES = sorted((FIX / 'negative').glob('*.json'))

    def test_the_three_fixtures_that_stay_after_the_split_are_there(self):
        """The three fixtures of the test rows moved to the acceptance-suite stage."""
        self.assertEqual({load(f)['fails'] for f in self.FILES}, {'TS.R2', 'TS.R3', 'TS.R4'})

    def test_each_fixture_fails_its_rule_and_no_other(self):
        for path in self.FILES:
            fixture = load(path)
            with self.subTest(fixture=path.name):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.apply(fixture['edits'])
                done, report = p.check()
                rule = fixture['fails'] + '.baseline'
                self.assertEqual(failing(report), {rule}, done.stdout)
                self.assertEqual(entry(report, rule)['evidence'], fixture['evidence'])
                self.assertEqual(done.returncode, 1)

    def test_a_record_of_the_open_change_fails_the_record_class(self):
        for path in self.FILES:
            fixture = load(path)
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
    def test_absent_optional_copies_are_not_run_and_name_the_records_that_cite_them(self):
        report, _ = self.fails_only({'TS.R1.interface-matrix', 'TS.R1.coding-guidelines', 'TS.R1.api-design'}, upstream=REQUIRED)
        self.assertEqual(entry(report, 'TS.R1.interface-matrix')['evidence'], ['no --upstream interface-matrix=<copy>, cited by TF-2'])
        self.assertEqual(entry(report, 'TS.R1.coding-guidelines')['evidence'], ['no --upstream coding-guidelines=<copy>, cited by TG-1, TG-2'])
        self.assertEqual(entry(report, 'TS.R1.api-design')['evidence'], ['no --upstream api-design=<copy>, cited by TF-1'])
        for rid in failing(report):
            self.assertIs(entry(report, rid).get('not_run'), True)
            self.assertEqual(entry(report, rid)['class'], 'stage')

    def test_an_absent_optional_copy_that_nothing_cites_is_no_failure(self):
        """Since the split no rule of this stage judges interfaces, so the copy is read for cites only."""
        self.p.edit(lambda d: d['flows'][1]['cites'].pop(2))
        self.fails_only(set(), upstream=REQUIRED + ('coding-guidelines', 'api-design'))

    def test_an_absent_tooling_input_is_not_run_for_the_tooling_cites(self):
        report, _ = self.fails_only({'TS.R1.tooling'}, inputs=())
        self.assertEqual(entry(report, 'TS.R1.tooling')['evidence'], ['no --tooling input, cited by TL-1, TL-2, TL-3, TL-4'])

    def test_an_absent_markdown_input_is_not_run(self):
        self.p.markdown = None
        report, _ = self.fails_only({'TS.R10'})
        self.assertEqual(entry(report, 'TS.R10')['evidence'], ['no --markdown input, so the markdown is not read'])
        self.assertIs(entry(report, 'TS.R10')['not_run'], True)

    def test_an_absent_required_copy_is_bad_input(self):
        for stage in REQUIRED:
            with self.subTest(stage=stage):
                done, report = self.p.check(upstream=[s for s in REQUIRED + OPTIONAL if s != stage])
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn(f'--upstream {stage}=<copy>', done.stderr)
                self.assertIsNone(report)

    def test_a_copy_with_no_authored_file_is_bad_input(self):
        (self.p.copy / AUTHORED).unlink()
        self.p.markdown = None
        done, report = self.p.check()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIsNone(report)

    def test_an_input_file_that_does_not_exist_is_bad_input(self):
        for name in ('tooling', 'markdown'):
            with self.subTest(input=name):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                if name == 'tooling':
                    p.inputs['tooling'] = Path(self.tmp) / 'no-such-input'
                else:
                    p.markdown = Path(self.tmp) / 'no-such-markdown'
                done, report = p.check()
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
                TS.contract_check(None, None)


class SchemaRule(Case):
    def test_an_error_inside_a_record_is_named_by_its_id(self):
        self.p.edit(lambda d: d['levels'][1].update(needs_stack='no'))
        self.p.markdown = None
        done, report = self.p.check()
        self.assertEqual(failing(report), {'TS.S1.baseline', 'TS.R10'}, done.stdout)
        self.assertEqual(entry(report, 'TS.S1.baseline')['evidence'], ['TL-2'], done.stdout)

    def test_an_error_outside_the_records_is_a_pointer(self):
        self.p.edit(lambda d: d.update(_schema='prd.other.v1'))
        report, _ = self.fails_one('TS.S1', ['/_schema'])


class CiteRule(Case):
    def test_each_kind_of_bad_cite_fails_the_cite_rule(self):
        for cite in ({'stage': 'tech-stack', 'id': 'TS.1'}, {'stage': 'fmea', 'id': 'FM.9'}, {'stage': 'n2', 'pointer': '/interfaces/7'},
                     {'stage': 'fmea', 'id': 'FM.2', 'pointer': '/rows/0'}, {'input': 'tooling', 'id': 'TOOL-9'},
                     {'input': 'budget', 'id': 'B-1'}, {'stage': 'interface-matrix', 'id': 'stock service'}):
            with self.subTest(cite=cite):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cite=cite: d['flows'][0]['cites'].append(cite))
                done, report = p.check()
                self.assertEqual(failing(report), {'TS.R1.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'TS.R1.baseline')['evidence'], ['TF-1'])

    def test_a_level_cite_to_a_level_the_file_does_not_hold_fails(self):
        self.p.edit(lambda d: d['dispositions'].append({'id': 'TD-5', 'cites': [{'level': 'TL-9'}], 'reason': 'Left out by hand.'}))
        self.fails_one('TS.R1', ['TD-5'])

    def test_a_counted_rule_the_coding_guidelines_do_not_hold_fails(self):
        self.p.edit(lambda d: d['gates'][0]['enforces'].append({'stage': 'coding-guidelines', 'id': 'CG-9'}))
        self.fails_one('TS.R1', ['TG-1'])

    def test_a_pointer_and_an_id_that_agree_resolve(self):
        self.p.edit(lambda d: d['flows'][0]['cites'].append({'stage': 'fmea', 'id': 'FM.1', 'pointer': '/rows/0'}))
        self.fails_only(set())

    def test_a_value_under_a_key_ending_in_id_is_not_a_record_id(self):
        self.p.own_upstream('fmea', lambda name, d: d['rows'][0].update(legacy_id='FM-E-9'))
        self.p.edit(lambda d: d['flows'][0]['cites'].append({'stage': 'fmea', 'id': 'FM-E-9'}))
        self.fails_one('TS.R1', ['TF-1'])


class GateRule(Case):
    def gate(self, fn):
        self.p.edit(lambda d: fn(d['gates'][1]))

    def test_a_gate_that_cites_no_budget_constant_and_no_nfr_fails(self):
        for cites in ([{'stage': 'decision-network', 'id': 'DN.1'}], [{'stage': 'requirements', 'id': 'FR-1'}, {'stage': 'decision-network', 'id': 'DN.1'}]):
            with self.subTest(cites=cites):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cites=cites: d['gates'][1].update(cites=cites))
                done, report = p.check()
                self.assertEqual(failing(report), {'TS.R2.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'TS.R2.baseline')['evidence'], ['TG-2'])

    def test_a_gate_that_cites_a_constant_or_a_budget_passes(self):
        self.gate(lambda g: g.update(cites=[{'stage': 'requirements', 'id': 'PAR-5'}]))
        self.fails_only(set())

    def test_each_kind_of_bad_time_budget_fails(self):
        for budget in (None, {'value': 10, 'unit': 'min'}, {'stage': 'requirements', 'id': 'PAR-5', 'value': 10},
                       {'stage': 'requirements', 'id': 'PAR-5', 'value': 12, 'unit': 'min'},
                       {'stage': 'requirements', 'id': 'PAR-3', 'value': 10, 'unit': 'min'},
                       {'stage': 'requirements', 'id': 'PAR-9', 'value': 10, 'unit': 'min'},
                       {'value': None, 'unit': 'min'}):
            with self.subTest(budget=budget):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, budget=budget: d['gates'][1].pop('time_budget') if budget is None else d['gates'][1].update(time_budget=budget))
                done, report = p.check()
                self.assertEqual(failing(report), {'TS.R2.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'TS.R2.baseline')['evidence'], ['TG-2'])
                self.assertIn('TS.R2 TG-2:', done.stdout)


class MeasuredTimes(Case):
    SUM_TEN_SECONDS = (3, 3, 4)

    def measure(self, seconds=SUM_TEN_SECONDS, budget=None):
        def change(d):
            for level, value in zip(d['levels'], seconds):
                level['measured'] = {'value': value, 'unit': 's', 'command': level['command'], 'date': '2026-12-04', 'machine': 'laptop'}
            d['gates'][1]['time_budget'] = budget or {'value': 12, 'unit': 's', 'basis': 'Measured'}
        self.p.edit(change)

    def test_a_gate_budget_above_the_measured_sum_of_its_levels_needs_no_upstream_source(self):
        self.measure()
        self.fails_only(set())

    def test_a_gate_budget_under_the_measured_sum_of_its_levels_fails_the_budget_rule(self):
        self.measure(budget={'value': 8, 'unit': 's', 'basis': 'Measured'})
        self.fails_one('TS.R2', ['TG-2'])

    def test_a_measured_budget_on_a_level_with_no_measured_time_fails_the_budget_rule(self):
        self.measure()
        self.p.edit(lambda d: d['levels'][0].pop('measured'))
        self.fails_one('TS.R2', ['TG-2'])

    def test_a_measured_time_with_no_machine_fails_the_schema_rule(self):
        self.measure(budget={'stage': 'requirements', 'id': 'PAR-5', 'value': 10, 'unit': 'min'})
        self.p.edit(lambda d: d['levels'][0]['measured'].pop('machine'))
        self.fails_one('TS.S1', ['TL-1'])

    def test_a_flow_that_names_a_level_the_file_lacks_fails_the_flow_rule(self):
        self.p.edit(lambda d: d['flows'][0].update(level='TL-9'))
        self.fails_one('TS.R4', ['TF-1'])

    def test_a_placement_in_a_level_that_its_gate_does_not_run_fails_the_level_rule(self):
        self.p.edit(lambda d: d.update(placements=[{'id': 'TP-1', 'test': 'the lint config test', 'level': 'TL-3', 'gate': 'TG-1'}]))
        self.fails_one('TS.R3', ['TP-1'])


class LevelRule(Case):
    def test_a_level_in_no_gate_and_with_no_disposition_fails(self):
        self.p.edit(lambda d: d['dispositions'].pop(0))
        self.fails_one('TS.R3', ['TL-4'])

    def test_a_level_disposition_with_no_reason_does_not_count(self):
        self.p.edit(lambda d: d['dispositions'][0].update(reason=' '))
        self.fails_one('TS.R3', ['TL-4'])


class FlowRule(Case):
    def test_a_flow_with_no_command_or_a_blank_result_fails(self):
        for change in ({'command': ''}, {'expect': '  '}, {'command': None}):
            with self.subTest(change=change):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, change=change: [d['flows'][2].pop(k) if v is None else d['flows'][2].update({k: v}) for k, v in change.items()])
                done, report = p.check()
                self.assertEqual(failing(report), {'TS.R4.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'TS.R4.baseline')['evidence'], ['TF-3'])


class OrderRule(Case):
    def budgets(self, *budgets):
        self.p.edit(lambda d: [g.update(time_budget=b) for g, b in zip(d['gates'], budgets)])

    FIVE_S = {'stage': 'requirements', 'id': 'PAR-4', 'value': 5, 'unit': 's'}
    TEN_MIN = {'stage': 'requirements', 'id': 'PAR-5', 'value': 10, 'unit': 'min'}
    ESTIMATE = {'value': None, 'basis': 'Estimate', 'unit': 'min'}

    def test_a_later_gate_with_a_smaller_budget_fails_across_units(self):
        self.budgets(self.TEN_MIN, self.FIVE_S, self.ESTIMATE)
        self.fails_one('TS.R8', ['TG-2: 5 s is under 10 min of TG-1'])

    def test_an_estimate_between_two_numbers_is_skipped_and_the_numbers_are_compared(self):
        self.budgets(self.TEN_MIN, self.ESTIMATE, self.FIVE_S)
        report, done = self.fails_one('TS.R8', ['TG-3: 5 s is under 10 min of TG-1'])
        self.assertIn('TS.R8 TG-2: skipped, its time budget is Estimate', done.stdout)

    def test_equal_budgets_pass(self):
        self.budgets(self.FIVE_S, self.ESTIMATE, self.FIVE_S)
        self.fails_only(set())


class IdRule(Case):
    def test_a_repeated_id_fails(self):
        self.p.edit(lambda d: d['flows'][2].update(id='TF-1'))
        self.fails_one('TS.R9', ['TF-1'])

    def test_an_id_added_again_after_it_was_retired_fails(self):
        self.p.set_changed([], applied=[{'id': 'TF-2', 'action': 'retire'}, {'id': 'TF-2', 'action': 'add'}])
        self.fails_one('TS.R9', ['TF-2'])


class MarkdownRule(Case):
    def r10(self):
        report, _ = self.fails_only({'TS.R10'})
        return entry(report, 'TS.R10')['evidence']

    def test_a_markdown_built_before_the_file_changed_fails(self):
        self.p.markdown = FIX / 'clean' / MD_NAME
        self.p.edit(lambda d: d['flows'].pop(2))
        self.assertEqual(self.r10(), ['the counts line is missing or differs from 3 gates, 4 levels, 2 flows, 1 disposition',
                                      'the flow rows are TF-1, TF-2, TF-3, not the 2 flows of the file in order'])

    def test_a_changed_row_text_fails(self):
        md = Path(self.tmp) / MD_NAME
        md.write_text((FIX / 'clean' / MD_NAME).read_text().replace('saved count for rye-flour', 'saved'))
        self.p.markdown = md
        self.assertEqual(self.r10(), ['TF-1: the row does not hold the expected result'])

    def test_a_markdown_with_no_tables_fails(self):
        md = Path(self.tmp) / MD_NAME
        md.write_text('# Test strategy\n')
        self.p.markdown = md
        evidence = self.r10()
        self.assertIn('the gate rows are none, not the 3 gates of the file in order', evidence)


class CiteKindRule(Case):
    def test_a_level_with_no_cite_fails(self):
        self.p.edit(lambda d: d['levels'][0].update(cites=[]))
        self.fails_one('TS.R11', ['TL-1'])

    def test_a_flow_that_cites_no_use_case_requirement_or_decision_fails(self):
        self.p.edit(lambda d: d['flows'][2].update(cites=[{'stage': 'fmea', 'id': 'FM.1'}]))
        self.fails_one('TS.R11', ['TF-3'])

    def test_a_flow_that_cites_a_requirements_decision_file_passes(self):
        self.p.own_upstream('requirements', lambda name, d: None)
        dump(self.p.up['requirements'] / f'decisions-{STAMP}.json', [{'id': 'DEC-1', 'title': 'One hook per commit'}])
        self.p.edit(lambda d: d['flows'][2].update(cites=[{'stage': 'requirements', 'id': 'DEC-1'}]))
        self.fails_only(set())

    def test_a_disposition_with_two_cites_none_or_one_that_is_no_level_fails(self):
        """A disposition of a requirement, an NFR or an interface belongs in the acceptance-suite stage since the split."""
        for cites in ([{'level': 'TL-4'}, {'level': 'TL-1'}], [], [{'stage': 'requirements', 'id': 'FR-2'}]):
            with self.subTest(cites=cites):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cites=cites: d['dispositions'].append({'id': 'TD-5', 'cites': cites, 'reason': 'A reason.'}))
                done, report = p.check()
                self.assertEqual(failing(report), {'TS.R11.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'TS.R11.baseline')['evidence'], ['TD-5'])


class ContractApply(unittest.TestCase):
    def setUp(self):
        self.doc = load(FIX / 'clean' / AUTHORED)

    def record(self, rid, body, **opts):
        action = opts.get('action', 'add')
        kind = opts.get('kind', 'flow')
        return {'id': rid, 'action': action, 'kind': kind, 'up': ['CR-1', 'NFR-4'], 'body': body}

    def body(self, key, i, **change):
        body = {k: v for k, v in copy.deepcopy(self.doc[key][i]).items() if k != 'id'}
        body.update(change)
        return body

    def test_good_records_pass(self):
        records = [self.record('TG-4', self.body('gates', 2), kind='gate'),
                   self.record('TL-5', self.body('levels', 0), kind='level'),
                   self.record('TF-4', self.body('flows', 0)),
                   self.record('TD-5', self.body('dispositions', 0), kind='disposition'),
                   self.record('TF-2', self.body('flows', 1), action='revise'),
                   {'id': 'TF-3', 'action': 'retire', 'up': ['CR-1']},
                   {'id': 'EFF.test-strategy.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'none'}}]
        self.assertEqual(TS.contract_apply(records, None), [])

    def test_a_schema_problem_is_named_with_its_record(self):
        problems = TS.contract_apply([self.record('TL-5', self.body('levels', 0, needs_stack='no'), kind='level')], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('TL-5: TS.S1') and 'needs_stack' in problems[0], problems)

    def test_the_rules_that_need_no_other_stage_run_in_apply(self):
        problems = TS.contract_apply([self.record('TF-4', self.body('flows', 0, expect='')),
                                      self.record('TD-5', self.body('dispositions', 0, cites=[{'stage': 'requirements', 'id': 'FR-2'}]), kind='disposition'),
                                      self.record('TL-5', self.body('levels', 0, cites=[]), kind='level'),
                                      self.record('TG-4', self.body('gates', 0, cites=[{'stage': 'decision-network', 'id': 'DN.1'}]), kind='gate'),
                                      self.record('TG-5', self.body('gates', 0, time_budget={'value': 5, 'unit': 's'}), kind='gate')], None)
        self.assertEqual([p.split(':')[0] + ' ' + p.split(' ')[1] for p in problems],
                         ['TF-4 TS.R4', 'TD-5 TS.R11', 'TL-5 TS.R11', 'TG-4 TS.R2', 'TG-5 TS.R2'])

    def test_a_test_row_is_refused_since_the_split(self):
        problems = TS.contract_apply([{'id': 'TR-6', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None)
        self.assertTrue(any('TR-6' in p and 'does not match' in p for p in problems), problems)

    def test_shape_problems_are_reported(self):
        problems = TS.contract_apply([{'id': 'XX-1', 'action': 'add', 'up': ['CR-1'], 'body': {}},
                                      {'id': 'TF-4', 'action': 'add', 'body': self.body('flows', 0)}, 1], None)
        self.assertTrue(any('XX-1' in p and 'does not match' in p for p in problems), problems)
        self.assertTrue(any('TF-4' in p and 'up-links' in p for p in problems), problems)
        self.assertIn('records/2 is not an object', problems)

    def test_a_missing_jsonschema_module_is_bad_input(self):
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            with self.assertRaisesRegex(SC.BadInput, 'jsonschema module is missing'):
                TS.contract_apply([self.record('TF-4', self.body('flows', 0))], None)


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
        body = {k: v for k, v in load(FIX / 'clean' / AUTHORED)['flows'][0].items() if k != 'id'}
        self.good = {'id': 'TF-4', 'action': 'add', 'kind': 'flow', 'up': [self.cr, 'UC01'], 'body': body}

    def apply(self, records):
        path = self.root / 'records.json'
        dump(path, records)
        return run('apply', '--manifest', self.manifest, '--cr', self.cr, '--records', path, '--out-dir', self.root)

    def test_a_bad_record_is_refused_and_nothing_is_written(self):
        done = self.apply([{**self.good, 'body': {**self.good['body'], 'command': 7}}])
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('TF-4: TS.S1', done.stdout)
        self.assertEqual(list(self.root.glob('change-delta-*')), [])

    @unittest.skipIf('test-strategy' in __import__('links').load_stages()[1], 'stages.json holds the test-strategy row now')
    def test_a_good_record_waits_for_the_stage_row(self):
        """stages.json has no test-strategy row until lane P adds it, so the delta cannot be written yet."""
        done = self.apply([self.good])
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn('unknown stage test-strategy', done.stderr)
        self.assertEqual(list(self.root.glob('change-delta-*')), [])


class ProposedRow(unittest.TestCase):
    def setUp(self):
        self.row = load(PROPOSED)

    def test_the_row_names_the_script_the_check_and_the_inputs(self):
        stage = self.row['stage']
        self.assertEqual(stage['id'], 'test-strategy')
        self.assertTrue((SKILLS.parent / stage['script']).exists())
        self.assertEqual(stage['check_command'], ['{python}', '{script}', 'check', '--copy', '{copy}', '--report', '{report}'])
        self.assertEqual(stage['inputs'], ['tooling', 'markdown'])
        self.assertIs(stage['drawing'], False)

    def test_the_edges_read_the_five_upstream_stages_and_feed_the_handoff(self):
        edges = {(e['from'], e['to']) for e in self.row['edges']}
        self.assertEqual(edges, {(s, 'test-strategy') for s in REQUIRED} | {('test-strategy', 'architecture-handoff')})
        self.assertEqual({e['from'] for e in self.row['edges_when_built']}, set(OPTIONAL))

    def test_each_record_id_of_the_clean_file_has_one_merge_target(self):
        doc = load(FIX / 'clean' / AUTHORED)
        ids = [r['id'] for key in ('gates', 'levels', 'flows', 'dispositions') for r in doc[key]] + ['EFF.test-strategy.CR-1']
        for rid in ids:
            hits = [t for t in self.row['merge_targets'] if re.match(t['ids'], rid)]
            self.assertEqual(len(hits), 1, rid)

    def test_the_test_rows_have_no_target_here_since_the_split(self):
        self.assertEqual([t for t in self.row['merge_targets'] if t.get('pointer') == '/test_rows' or 'TR' in t['ids']], [])


class FoldPath(unittest.TestCase):
    """The proposed rows of coding-guidelines and of this stage laid into a temp copy of stages.json:
    delta.py writes the delta, merge.py writes the copy, check judges it."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        stages = load(CHANGE.parent / 'stages.json')
        for path in (CG_PROPOSED, PROPOSED):
            row = load(path)
            for s in stages['stages']:
                if s['n'] >= row['stage']['n']:
                    s['n'] += 1
            stages['stages'].append(row['stage'])
            stages['edges'] += row['edges']
            stages['merge_targets'][row['stage']['id']] = row['merge_targets']
        self.stages = self.root / 'stages.json'
        dump(self.stages, stages)
        self.plans = self.root / 'plans'
        self.plans.mkdir()
        self.fixture, self.manifest, self.cr = project_plans(self.plans)
        self.fixture.cr['entry_stages'] = ['test-strategy']  # the change starts at this stage, so no upstream stage is stale
        import links as L
        L.fill_stages(self.fixture.manifest, str(self.stages))
        stage = next(s for s in self.fixture.manifest['stages'] if s['id'] == 'test-strategy')
        shutil.copy(FIX / 'clean' / AUTHORED, self.plans / AUTHORED)
        stage['artifacts'].append({'path': str(self.plans / AUTHORED), 'sha256': L.sha256_file(str(self.plans / AUTHORED))})

    def fold(self, record):
        from merge import write_copy
        self.fixture.write_delta('test-strategy', [record], stages_path=str(self.stages))
        folder = self.root / 'copy'
        write_copy(self.fixture.manifest, 'test-strategy', self.fixture.cr, str(folder), stages_path=str(self.stages))
        md = self.root / MD_NAME
        md.write_text(TS.markdown(TS.SC.one_doc(TS.SC.copy_docs(str(folder)), TS.AUTHORED)))
        report = self.root / 'report.json'
        args = ['check', '--copy', folder, '--report', report, '--tooling', INPUTS / 'tooling.json', '--markdown', md]
        for stage in REQUIRED + OPTIONAL:
            args += ['--upstream', f'{stage}={UP / stage}']
        done = run(*args)
        return done, load(report)

    def body(self, **change):
        body = {k: v for k, v in load(FIX / 'clean' / AUTHORED)['flows'][0].items() if k != 'id'}
        body.update(change)
        return body

    def test_the_two_rows_land_in_order_before_the_handoff(self):
        order = [s['id'] for s in sorted(load(self.stages)['stages'], key=lambda s: s['n'])]
        place = [order.index(s) for s in ('coding-guidelines', 'test-strategy', 'architecture-handoff', 'slice-plans')]
        self.assertEqual(place, sorted(place))
        self.assertEqual(order[-2:], ['architecture-handoff', 'slice-plans'])

    def test_a_good_record_folds_into_a_copy_that_passes(self):
        done, report = self.fold({'id': 'TF-4', 'action': 'add', 'kind': 'flow', 'up': ['CR-1', 'UC01'], 'body': self.body()})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('TF-4', report['change_records'])

    def test_a_bad_record_of_the_change_fails_the_record_class(self):
        done, report = self.fold({'id': 'TF-4', 'action': 'add', 'kind': 'flow', 'up': ['CR-1', 'UC01'], 'body': self.body(expect='')})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(failing(report), {'TS.R4'})
        self.assertEqual(entry(report, 'TS.R4')['evidence'], ['TF-4'])


class Draw(unittest.TestCase):
    def test_draw_is_not_built(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f'test-strategy-{AUTHORED[-21:-5]}.openflow.json'
            done = run('draw', '--copy', FIX / 'clean' / AUTHORED, '--out', out)
            self.assertEqual(done.returncode, 2)
            self.assertIn('draw is not built', done.stderr)
            self.assertFalse(out.exists())


class UseCaseModelCitationFitness(Case):
    def _use_model_upstream(self):
        uc_dir = Path(self.tmp) / 'up-use-case-model'
        uc_dir.mkdir(exist_ok=True)
        model = {
            'actors': [
                {'id': 'actor1', 'name': 'Baker', 'kind': 'human'},
                {'id': 'sender', 'name': 'Sender', 'kind': 'human'},
                {'id': 'a-sender', 'name': 'Alt Sender', 'kind': 'human'},
            ],
            'use_cases': [
                {'id': '1', 'actor': 'actor1', 'goal': 'counts the stock at closing'},
                {'id': '2', 'actor': 'sender', 'goal': 'imports a supplier price list'},
            ],
            'includes': [{'id': 'I1', 'name': 'Validate list', 'included_by': ['1']}],
            'extends': [{'id': 'E1', 'condition': 'Missing price', 'extends': ['1']}],
        }
        dump(uc_dir / 'use-case-model.json', model)
        self.p.up['use-cases'] = uc_dir

    def test_all_six_base_uc_spellings_resolve_against_use_case_model(self):
        self._use_model_upstream()
        for spelling in ('1', 'uc-01', 'UC01', 'UC1', 'UC-1', 'uc01'):
            with self.subTest(spelling=spelling):
                self.p.edit(lambda d, s=spelling: d['flows'][0]['cites'][0].update(id=s))
                self.fails_only(set())

    def test_include_extend_and_actor_ids_are_rejected_as_use_case_cites(self):
        self._use_model_upstream()
        for bad in ('I1', 'E1', 'actor1', 'sender', 'a-sender'):
            with self.subTest(bad=bad):
                self.p.edit(lambda d, b=bad: d['flows'][0]['cites'][0].update(id=b))
                self.fails_one('TS.R1', ['TF-1'])


if __name__ == '__main__':
    unittest.main()
