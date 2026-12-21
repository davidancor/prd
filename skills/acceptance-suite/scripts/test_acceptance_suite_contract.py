#!/usr/bin/env python3
"""Tests of the stage contract form of acceptance_suite.py: check, apply and draw, on the hand fixtures.

Run: /usr/local/bin/python3 -m pytest skills/acceptance-suite/scripts -q -p no:cacheprovider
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
import acceptance_suite as AS  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'acceptance_suite.py'
FIX = HERE / 'fixtures'
UP = FIX / 'upstream'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
PROPOSED = SKILL / 'references' / 'stage-row-proposed.json'
REQUIRED = ('requirements', 'n2', 'test-strategy')
OPTIONAL = ('interface-matrix', 'api-design')
RECORD_RULES = ('S1', 'R1', 'R2', 'R4', 'R5', 'R6', 'R8', 'R9')
STAGE_RULES = ('R3', 'R7')
ALL_RULES = {f'AS.{r}' for r in RECORD_RULES} | {f'AS.{r}.baseline' for r in RECORD_RULES} | {f'AS.{r}' for r in STAGE_RULES}
STAMP = '20261101T000000Z'
AUTHORED = f'acceptance-suite-v1-{STAMP}.json'
MD_NAME = f'acceptance-suite-{STAMP}.md'


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, doc):
    Path(path).write_text(json.dumps(doc, indent=1) + '\n')


def parts(pointer):
    return [p.replace('~1', '/').replace('~0', '~') for p in pointer.split('/')[1:]]


def edit(doc, op, pointer, value=None):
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


def lay_row(stages, proposed):
    """Put the proposed row into a copy of stages.json. stages.json holds the row of this stage already, so the proposed
    row, its edges and its merge targets replace the ones there. The held row keeps its n, and the edges to other stages stay."""
    row = proposed['stage']
    held = next((x for x in stages['stages'] if x['id'] == row['id']), None)
    stages['stages'] = [x for x in stages['stages'] if x['id'] != row['id']]
    stages['stages'].append({**row, 'n': held['n'] if held else len(stages['stages']) + 1})
    named = {(e['from'], e['to']) for e in proposed['edges']}
    stages['edges'] = [e for e in stages['edges'] if (e['from'], e['to']) not in named] + proposed['edges']
    stages['merge_targets'][row['id']] = proposed['merge_targets']


def failing(report):
    return {r['rule_id'] for r in report['rules'] if r['status'] == 'fail'}


def entry(report, rule_id):
    return next(r for r in report['rules'] if r['rule_id'] == rule_id)


class Project:
    """The clean copy in a temp folder. Before each check the markdown is built again from the copy,
    unless a test gives its own markdown file or none. Upstream copies are read in place unless a test copies one."""

    def __init__(self, root):
        self.root = Path(root)
        self.copy = self.root / 'copy'
        self.copy.mkdir()
        shutil.copy(FIX / 'clean' / AUTHORED, self.copy / AUTHORED)
        self.up = {s: UP / s for s in REQUIRED + OPTIONAL}
        self.markdown = 'build'
        self.runs = 0

    def edit(self, fn):
        doc = load(self.copy / AUTHORED)
        fn(doc)
        dump(self.copy / AUTHORED, doc)

    def apply(self, edits):
        for e in edits:
            self.edit(lambda d, e=e: edit(d, e['op'], e['pointer'], e.get('value')))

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

    def check(self, upstream=REQUIRED + OPTIONAL):
        self.runs += 1
        report = self.root / f'report-{self.runs}.json'
        args = ['check', '--copy', self.copy, '--report', report]
        for stage in upstream:
            args += ['--upstream', f'{stage}={self.up[stage]}']
        if self.markdown == 'build':
            md = self.root / f'markdown-{self.runs}.md'
            md.write_text(AS.markdown(load(self.copy / AUTHORED)))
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

    def fails_only(self, expected, upstream=REQUIRED + OPTIONAL):
        done, report = self.p.check(upstream)
        self.assertIsNotNone(report, done.stdout + done.stderr)
        self.assertEqual(failing(report), set(expected), done.stdout)
        self.assertEqual(done.returncode, 1 if expected else 0, done.stdout + done.stderr)
        return report, done

    def fails_one(self, rule, ids):
        """The edit fails one rule on the given records, and no other rule."""
        name = rule if rule in {f'AS.{r}' for r in STAGE_RULES} else rule + '.baseline'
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
            self.assertEqual(r['guide_row'], re.match(r'AS\.(S1|R\d+)', r['rule_id']).group(0))

    def test_the_source_is_the_stage_schema(self):
        report, _ = self.fails_only(set())
        self.assertEqual([(s['path'], s['sha256']) for s in report['sources']],
                         [('skills/acceptance-suite/references/acceptance-suite.schema.json', SC.sha256_bytes(SKILL / 'references' / 'acceptance-suite.schema.json'))])

    def test_the_clean_fixture_reads_only_rows_it_holds(self):
        doc = load(FIX / 'clean' / AUTHORED)
        read = {i for r in doc['reviews'] for i in r['row_ids']}
        self.assertEqual(read - {r['id'] for r in doc['test_rows']}, set())

    def test_the_markdown_fixture_is_the_build_of_the_clean_file(self):
        self.assertEqual((FIX / 'clean' / MD_NAME).read_text(), AS.markdown(load(FIX / 'clean' / AUTHORED)))

    def test_the_markdown_fixture_passes_as_given(self):
        self.p.markdown = FIX / 'clean' / MD_NAME
        self.fails_only(set())

    def test_the_test_strategy_fixture_is_the_clean_file_of_that_stage(self):
        name = f'test-strategy-v1-{STAMP}.json'
        self.assertEqual((UP / 'test-strategy' / name).read_text(), (SKILLS / 'test-strategy' / 'scripts' / 'fixtures' / 'clean' / name).read_text())


class NegativeFixtures(Case):
    FILES = sorted((FIX / 'negative').glob('*.json'))

    def test_the_three_row_fixtures_of_the_split_are_there(self):
        self.assertEqual({load(f)['fails'] for f in self.FILES}, {'AS.R3', 'AS.R4', 'AS.R5'})

    def test_each_fixture_fails_its_rule_and_no_other(self):
        for path in self.FILES:
            fixture = load(path)
            with self.subTest(fixture=path.name):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.apply(fixture['edits'])
                done, report = p.check()
                rule = fixture['fails'] + ('' if fixture['fails'] == 'AS.R3' else '.baseline')
                self.assertEqual(failing(report), {rule}, done.stdout)
                self.assertEqual(entry(report, rule)['evidence'], fixture['evidence'])
                self.assertEqual(done.returncode, 1)

    def test_a_record_of_the_open_change_fails_the_record_class(self):
        for path in self.FILES:
            fixture = load(path)
            if fixture['fails'] == 'AS.R3':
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
    def test_absent_optional_copies_are_not_run_and_name_the_records_that_cite_them(self):
        report, _ = self.fails_only({'AS.R1.interface-matrix', 'AS.R1.api-design', 'AS.R3.interface-matrix'}, upstream=REQUIRED)
        self.assertEqual(entry(report, 'AS.R1.interface-matrix')['evidence'], ['no --upstream interface-matrix=<copy>, cited by TR-5, TD-4'])
        self.assertEqual(entry(report, 'AS.R1.api-design')['evidence'], ['no --upstream api-design=<copy>, cited by TR-2'])
        self.assertEqual(entry(report, 'AS.R3.interface-matrix')['evidence'], ['no --upstream interface-matrix=<copy>, so no interface is judged'])
        for rid in failing(report):
            self.assertIs(entry(report, rid).get('not_run'), True)
            self.assertEqual(entry(report, rid)['class'], 'stage')

    def test_an_absent_interface_copy_that_nothing_cites_is_not_run_for_coverage_only(self):
        self.p.edit(lambda d: (d['test_rows'].pop(4), d['dispositions'].pop(2)))
        self.fails_only({'AS.R3.interface-matrix'}, upstream=REQUIRED + ('api-design',))

    def test_an_absent_markdown_input_is_not_run(self):
        self.p.markdown = None
        report, _ = self.fails_only({'AS.R7'})
        self.assertEqual(entry(report, 'AS.R7')['evidence'], ['no --markdown input, so the markdown is not read'])
        self.assertIs(entry(report, 'AS.R7')['not_run'], True)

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

    def test_a_markdown_file_that_does_not_exist_is_bad_input(self):
        self.p.markdown = Path(self.tmp) / 'no-such-markdown'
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
                AS.contract_check(None, None)


class SchemaRule(Case):
    def test_an_error_inside_a_record_is_named_by_its_id(self):
        self.p.edit(lambda d: d['test_rows'][1].update(level=7))
        self.p.markdown = None
        done, report = self.p.check()
        self.assertEqual(entry(report, 'AS.S1.baseline')['evidence'], ['TR-2'], done.stdout)

    def test_an_error_outside_the_records_is_a_pointer(self):
        self.p.edit(lambda d: d.update(_schema='prd.other.v1'))
        self.fails_one('AS.S1', ['/_schema'])

    def test_a_level_or_input_cite_breaks_the_schema(self):
        self.p.edit(lambda d: d['dispositions'][0].update(cites=[{'level': 'TL-4'}]))
        self.p.markdown = None
        done, report = self.p.check()
        self.assertEqual(entry(report, 'AS.S1.baseline')['evidence'], ['TD-2'], done.stdout)


class CiteRule(Case):
    def test_each_kind_of_bad_cite_fails_the_cite_rule(self):
        for cite in ({'stage': 'fmea', 'id': 'FM.1'}, {'stage': 'requirements', 'id': 'FR-9'}, {'stage': 'n2', 'pointer': '/interfaces/7'},
                     {'stage': 'requirements', 'id': 'FR-2', 'pointer': '/functional_requirements/0'},
                     {'stage': 'interface-matrix', 'id': 'stock service'}):
            with self.subTest(cite=cite):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cite=cite: d['test_rows'][0].update(cites=[cite]))
                done, report = p.check()
                self.assertEqual(failing(report) - {'AS.R3'}, {'AS.R1.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'AS.R1.baseline')['evidence'], ['TR-1'])

    def test_a_pointer_and_an_id_that_agree_resolve(self):
        self.p.edit(lambda d: d['test_rows'][0].update(cites=[{'stage': 'requirements', 'id': 'FR-1', 'pointer': '/functional_requirements/0'}]))
        self.fails_only(set())

    def test_a_value_under_a_key_ending_in_id_is_not_a_record_id(self):
        self.p.own_upstream('requirements', lambda name, d: d.get('functional_requirements', [{}])[0].update(legacy_id='FR-E-9') if 'functional_requirements' in d else None)
        self.p.edit(lambda d: d['test_rows'][0].update(cites=[{'stage': 'requirements', 'id': 'FR-E-9'}]))
        report, _ = self.fails_only({'AS.R1.baseline', 'AS.R3'})
        self.assertEqual(entry(report, 'AS.R1.baseline')['evidence'], ['TR-1'])


class LevelRule(Case):
    def test_a_row_that_names_a_level_the_test_strategy_does_not_hold_fails(self):
        self.p.edit(lambda d: d['test_rows'][0].update(level='TL-7'))
        self.fails_one('AS.R2', ['TR-1'])

    def test_the_levels_come_from_the_test_strategy_copy(self):
        self.p.own_upstream('test-strategy', lambda name, d: d['levels'].pop(2))
        self.fails_one('AS.R2', ['TR-1', 'TR-2', 'TR-4'])


class CoverageRule(Case):
    def test_a_requirement_with_two_test_rows_fails(self):
        self.p.edit(lambda d: (d['test_rows'].append({'id': 'TR-6', 'cites': [{'stage': 'requirements', 'id': 'FR-1'}], 'level': 'TL-2',
                                                      'pass_condition': {'text': 'A count with no person is refused.', 'values': {}}}),
                               d['reviews'][0]['row_ids'].append('TR-6')))
        self.fails_one('AS.R3', ['FR-1'])

    def test_a_disposition_with_an_empty_reason_does_not_cover(self):
        self.p.edit(lambda d: d['dispositions'][0].update(reason=''))
        self.fails_one('AS.R3', ['FR-2'])

    def test_an_uncovered_interface_fails(self):
        self.p.edit(lambda d: d['dispositions'].pop(2))
        self.fails_one('AS.R3', ['EXT-1'])

    def test_every_requirement_nfr_and_interface_is_judged_in_file_order(self):
        self.p.edit(lambda d: (d['test_rows'].clear(), d['dispositions'].clear()))
        self.fails_one('AS.R3', ['FR-1', 'FR-2', 'NFR-1', 'NFR-2', 'NFR-3', 'NFR-4', 'IF-1', 'EXT-1'])


class RowRule(Case):
    def test_each_kind_of_bad_row_fails(self):
        for cites in ([], [{'stage': 'n2', 'id': 'IF-1'}], [{'stage': 'requirements', 'id': 'PAR-1'}], [{'stage': 'test-strategy', 'id': 'TL-3'}]):
            with self.subTest(cites=cites):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cites=cites: (d['test_rows'][3].update(cites=cites), d['dispositions'].append(
                    {'id': 'TD-5', 'cites': [{'stage': 'requirements', 'id': 'NFR-4'}], 'reason': 'Moved to a later release.'})))
                done, report = p.check()
                self.assertEqual(failing(report), {'AS.R4.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'AS.R4.baseline')['evidence'], ['TR-4'])

    def test_a_pass_condition_with_two_values_holds_two_conditions(self):
        self.p.edit(lambda d: d['test_rows'][3]['pass_condition'].update(
            text='A stock count read takes at or under 800 ms and a write at or under 2,000 ms.',
            values={'read_ms': {'stage': 'requirements', 'id': 'PAR-2', 'key': 'read_ms', 'value': 800},
                    'write_ms': {'stage': 'requirements', 'id': 'PAR-2', 'key': 'write_ms', 'value': 2000}}))
        self.fails_one('AS.R4', ['TR-4'])


class IndependentReadRule(Case):
    TESTS = ['one_obligation', 'observer_check', 'no_promise_away', 'faithful']

    def read(self, row_ids, tests=None):
        self.p.edit(lambda d: d.update(reviews=[{'kind': 'independent', 'row_ids': row_ids, 'tests': list(tests or self.TESTS)}]))

    def test_a_test_row_that_no_independent_read_covers_fails_with_its_id(self):
        self.read(['TR-1', 'TR-2', 'TR-3', 'TR-5'])
        self.fails_one('AS.R9', ['TR-4'])

    def test_a_read_that_leaves_out_one_of_the_four_tests_covers_no_row(self):
        self.read(['TR-1', 'TR-2', 'TR-3', 'TR-4', 'TR-5'], self.TESTS[:3])
        self.fails_one('AS.R9', ['TR-1', 'TR-2', 'TR-3', 'TR-4', 'TR-5'])


class NumberRule(Case):
    def fails_number(self, fn, rid):
        self.p.edit(lambda d: fn(d['test_rows']))
        report, done = self.fails_one('AS.R5', [rid])
        self.assertIn(f'AS.R5 {rid}:', done.stdout)

    def test_a_number_in_the_text_with_no_value_fails(self):
        self.fails_number(lambda rows: rows[0]['pass_condition'].update(text='A saved count reads back within 3 tries.'), 'TR-1')

    def test_a_number_from_an_unresolved_constant_fails(self):
        self.fails_number(lambda rows: rows[0]['pass_condition'].update(
            text='Tests cover 80 percent of the count code.', values={'coverage': {'stage': 'requirements', 'id': 'PAR-3', 'value': 80}}), 'TR-1')

    def test_an_estimate_with_no_number_passes(self):
        self.p.edit(lambda d: d['test_rows'][0]['pass_condition'].update(
            text='Tests cover the count code.', values={'coverage': {'stage': 'requirements', 'id': 'PAR-3', 'value': None, 'basis': 'Estimate'}}))
        self.fails_only(set())

    def test_a_wrong_key_of_an_object_constant_fails(self):
        self.fails_number(lambda rows: rows[3]['pass_condition']['values']['read_ms'].update(key='read_seconds'), 'TR-4')

    def test_a_key_value_that_differs_fails(self):
        self.fails_number(lambda rows: rows[3]['pass_condition']['values']['read_ms'].update(key='write_ms'), 'TR-4')

    def test_a_pointer_value_that_differs_fails(self):
        self.fails_number(lambda rows: (rows[1]['pass_condition'].update(text='A read of the stock of another bakery answers status 404.'),
                                        rows[1]['pass_condition']['values']['status'].update(value=404)), 'TR-2')

    def test_a_constant_that_is_not_in_the_copy_fails(self):
        self.fails_number(lambda rows: rows[3]['pass_condition']['values']['read_ms'].update(id='PAR-9'), 'TR-4')

    def test_a_number_read_from_the_nfr_itself(self):
        self.fails_number(lambda rows: rows[2]['pass_condition']['values']['offline_minutes'].update(key='numeric_target/unit'), 'TR-3')

    def test_a_value_of_a_stage_that_is_not_upstream_fails(self):
        self.fails_number(lambda rows: rows[3]['pass_condition']['values']['read_ms'].update(stage='fmea'), 'TR-4')


class IdRule(Case):
    def test_a_repeated_id_fails(self):
        self.p.edit(lambda d: d['test_rows'][4].update(id='TR-1'))
        self.fails_one('AS.R6', ['TR-1'])

    def test_an_id_added_again_after_it_was_retired_fails(self):
        self.p.set_changed([], applied=[{'id': 'TR-4', 'action': 'retire'}, {'id': 'TR-4', 'action': 'add'}])
        self.fails_one('AS.R6', ['TR-4'])

    def test_a_prefixed_disposition_added_again_after_it_was_retired_is_named_by_its_element(self):
        """merge-provenance.json lists the applied records by record ID. The rule reads elements, so the evidence is TD-4."""
        self.p.set_changed([], applied=[{'id': 'ACC.TD-4', 'action': 'retire'}, {'id': 'ACC.TD-4', 'action': 'add'}])
        self.fails_one('AS.R6', ['TD-4'])

    def test_a_prefixed_record_of_the_open_change_fails_the_record_class_with_the_element(self):
        self.p.set_changed(['ACC.TD-4', 'TD-4'], applied=[{'id': 'ACC.TD-4', 'action': 'retire'}, {'id': 'ACC.TD-4', 'action': 'add'}])
        report, done = self.fails_only({'AS.R6'})
        self.assertEqual(entry(report, 'AS.R6')['evidence'], ['TD-4'], done.stdout)


class MarkdownRule(Case):
    def r7(self):
        report, _ = self.fails_only({'AS.R7'})
        return entry(report, 'AS.R7')['evidence']

    def test_a_markdown_built_before_the_file_changed_fails(self):
        self.p.markdown = FIX / 'clean' / MD_NAME
        self.p.edit(lambda d: d['dispositions'][0].update(id='TD-1'))
        self.assertEqual(self.r7(), ['the disposition rows are TD-2, TD-3, TD-4, not the 3 dispositions of the file in order'])

    def test_a_count_that_differs_fails(self):
        self.p.markdown = FIX / 'clean' / MD_NAME
        self.p.edit(lambda d: d['dispositions'].append({'id': 'TD-5', 'cites': [{'stage': 'requirements', 'id': 'NFR-1'}], 'reason': 'Also proved by hand.'}))
        self.assertEqual(self.r7(), ['the counts line is missing or differs from 5 test rows, 4 dispositions',
                                     'the disposition rows are TD-2, TD-3, TD-4, not the 4 dispositions of the file in order'])

    def test_a_changed_pass_condition_fails(self):
        md = Path(self.tmp) / MD_NAME
        md.write_text((FIX / 'clean' / MD_NAME).read_text().replace('with the same item, amount and person', 'with the same item'))
        self.p.markdown = md
        self.assertEqual(self.r7(), ['TR-1: the row does not hold the pass condition'])

    def test_a_markdown_with_no_tables_fails(self):
        md = Path(self.tmp) / MD_NAME
        md.write_text('# Acceptance suite\n')
        self.p.markdown = md
        self.assertIn('the test row rows are none, not the 5 test rows of the file in order', self.r7())


class DispositionRule(Case):
    def test_a_disposition_with_two_cites_or_none_fails(self):
        for cites in ([{'stage': 'requirements', 'id': 'NFR-2'}, {'stage': 'requirements', 'id': 'NFR-1'}], []):
            with self.subTest(cites=cites):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cites=cites: d['dispositions'].append({'id': 'TD-5', 'cites': cites, 'reason': 'A reason.'}))
                done, report = p.check()
                self.assertEqual(failing(report), {'AS.R8.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'AS.R8.baseline')['evidence'], ['TD-5'])

    def test_a_disposition_of_a_record_that_is_no_requirement_nfr_or_interface_fails(self):
        for cite in ({'stage': 'requirements', 'id': 'PAR-1'}, {'stage': 'test-strategy', 'id': 'TL-4'}, {'stage': 'n2', 'id': 'IF-1'}):
            with self.subTest(cite=cite):
                p = Project(tempfile.mkdtemp(dir=self.tmp))
                p.edit(lambda d, cite=cite: d['dispositions'].append({'id': 'TD-5', 'cites': [cite], 'reason': 'A reason.'}))
                done, report = p.check()
                self.assertEqual(failing(report), {'AS.R8.baseline'}, done.stdout)
                self.assertEqual(entry(report, 'AS.R8.baseline')['evidence'], ['TD-5'])


class ContractApply(unittest.TestCase):
    def setUp(self):
        self.doc = load(FIX / 'clean' / AUTHORED)

    def record(self, rid, body, action='add', kind='test_row'):
        return {'id': rid, 'action': action, 'kind': kind, 'up': ['CR-1', 'NFR-4'], 'body': body}

    def body(self, key, i, **change):
        body = {k: v for k, v in copy.deepcopy(self.doc[key][i]).items() if k != 'id'}
        body.update(change)
        return body

    def test_good_records_pass(self):
        records = [self.record('TR-6', self.body('test_rows', 3)),
                   self.record('ACC.TD-5', self.body('dispositions', 0), kind='disposition'),
                   self.record('TR-4', self.body('test_rows', 3), 'revise'),
                   self.record('ACC.TD-2', self.body('dispositions', 0), 'revise', 'disposition'),
                   {'id': 'TR-2', 'action': 'retire', 'up': ['CR-1']},
                   {'id': 'ACC.TD-3', 'action': 'retire', 'up': ['CR-1']},
                   {'id': 'EFF.acceptance-suite.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'none'}}]
        self.assertEqual(AS.contract_apply(records, None), [])

    def test_a_bad_prefixed_disposition_is_judged_and_named_by_its_record_id(self):
        """A prefixed ID that no code reads is skipped, and a skipped record has no problems, so the body is bad."""
        for change, rule in (({'cites': []}, 'AS.R8'), ({'reason': 7}, 'AS.S1')):
            with self.subTest(rule):
                problems = AS.contract_apply([self.record('ACC.TD-5', self.body('dispositions', 0, **change), kind='disposition')], None)
                self.assertTrue(problems and all(p.startswith('ACC.TD-5: ') for p in problems), problems)
                self.assertTrue(any(rule in p for p in problems), problems)

    def test_the_bare_disposition_id_is_refused_and_the_message_names_the_prefixed_form(self):
        problems = AS.contract_apply([self.record('TD-5', self.body('dispositions', 0), kind='disposition')], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('TD-5: ') and 'ACC.TD-5' in problems[0], problems)
        self.assertNotIn('does not match', problems[0])

    def test_a_bare_disposition_id_with_a_bad_body_still_gets_the_problems_of_the_body_under_the_bare_id(self):
        problems = AS.contract_apply([self.record('TD-5', self.body('dispositions', 0, cites=[]), kind='disposition')], None)
        self.assertTrue(any(p.startswith('TD-5: ') and 'ACC.TD-5' in p for p in problems), problems)
        self.assertTrue(any(p.startswith('TD-5: AS.R8') for p in problems), problems)

    def test_the_prefix_is_not_stripped_from_an_id_that_names_no_disposition(self):
        for rid in ('ACC.TR-1', 'ACC.TD-x', 'ACC.TG-1'):
            with self.subTest(rid):
                self.assertEqual(AS.contract_apply([self.record(rid, {})], None), [f'{rid}: the ID does not match {AS.ID_PATTERN}'])

    def test_a_schema_problem_is_named_with_its_record(self):
        problems = AS.contract_apply([self.record('TR-6', self.body('test_rows', 3, level=7))], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('TR-6: AS.S1') and 'level' in problems[0], problems)

    def test_the_rules_that_need_no_other_stage_run_in_apply(self):
        two = self.body('test_rows', 3)
        two['cites'] = two['cites'] + [{'stage': 'requirements', 'id': 'FR-1'}]
        problems = AS.contract_apply([self.record('TR-6', two),
                                      self.record('ACC.TD-5', self.body('dispositions', 0, cites=[]), kind='disposition')], None)
        self.assertEqual([p.split(':')[0] + ' ' + p.split(' ')[1] for p in problems], ['TR-6 AS.R4', 'ACC.TD-5 AS.R8'])

    def test_a_test_strategy_record_is_refused(self):
        problems = AS.contract_apply([{'id': 'TG-1', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None)
        self.assertTrue(any('TG-1' in p and 'does not match' in p for p in problems), problems)

    def test_shape_problems_are_reported(self):
        problems = AS.contract_apply([{'id': 'XX-1', 'action': 'add', 'up': ['CR-1'], 'body': {}},
                                      {'id': 'TR-6', 'action': 'add', 'body': self.body('test_rows', 3)}, 1], None)
        self.assertTrue(any('XX-1' in p and 'does not match' in p for p in problems), problems)
        self.assertTrue(any('TR-6' in p and 'up-links' in p for p in problems), problems)
        self.assertIn('records/2 is not an object', problems)

    def test_a_missing_jsonschema_module_is_bad_input(self):
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            with self.assertRaisesRegex(SC.BadInput, 'jsonschema module is missing'):
                AS.contract_apply([self.record('TR-6', self.body('test_rows', 3))], None)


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
        body = {k: v for k, v in load(FIX / 'clean' / AUTHORED)['test_rows'][3].items() if k != 'id'}
        self.good = {'id': 'TR-6', 'action': 'add', 'kind': 'test_row', 'up': [self.cr, 'NFR-4'], 'body': body}

    def apply(self, records):
        path = self.root / 'records.json'
        dump(path, records)
        return run('apply', '--manifest', self.manifest, '--cr', self.cr, '--records', path, '--out-dir', self.root)

    def test_a_bad_record_is_refused_and_nothing_is_written(self):
        done = self.apply([{**self.good, 'body': {**self.good['body'], 'level': 7}}])
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('TR-6: AS.S1', done.stdout)
        self.assertEqual(list(self.root.glob('change-delta-*')), [])

    def write_upstream_deltas(self):
        """Each stage before this one gets a delta, so no upstream stage is stale."""
        from test_change import ORDER
        for stage in ORDER[:ORDER.index('acceptance-suite')]:
            self.fixture.write_delta(stage, [self.fixture.chain_record(stage)])

    def test_good_records_write_a_delta_with_the_prefixed_record_ID(self):
        self.write_upstream_deltas()
        disposition = {'id': 'ACC.TD-5', 'action': 'add', 'kind': 'disposition', 'up': [self.cr, 'NFR-4'],
                       'body': {k: v for k, v in load(FIX / 'clean' / AUTHORED)['dispositions'][0].items() if k != 'id'}}
        done = self.apply([self.good, disposition])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        written = list(self.root.glob('change-delta-acceptance-suite-*'))
        self.assertEqual(len(written), 1)
        self.assertEqual([r['id'] for r in load(written[0])['records']], ['TR-6', 'ACC.TD-5'])

    def test_a_bare_disposition_id_is_refused_and_nothing_is_written(self):
        self.write_upstream_deltas()
        bare = {'id': 'TD-5', 'action': 'add', 'kind': 'disposition', 'up': [self.cr, 'NFR-4'],
                'body': {k: v for k, v in load(FIX / 'clean' / AUTHORED)['dispositions'][0].items() if k != 'id'}}
        done = self.apply([bare])
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('TD-5: write the record ID as ACC.TD-5', done.stdout)
        self.assertEqual(list(self.root.glob('change-delta-acceptance-suite-*')), [])


class ProposedRow(unittest.TestCase):
    def setUp(self):
        self.row = load(PROPOSED)

    def test_the_row_names_the_script_the_check_and_the_inputs(self):
        stage = self.row['stage']
        self.assertEqual(stage['id'], 'acceptance-suite')
        self.assertTrue((SKILLS.parent / stage['script']).exists())
        self.assertEqual(stage['check_command'], ['{python}', '{script}', 'check', '--copy', '{copy}', '--report', '{report}'])
        self.assertEqual(stage['inputs'], ['markdown'])
        self.assertIs(stage['drawing'], False)

    def test_the_edges_read_requirements_n2_and_the_test_strategy_and_feed_the_handoff(self):
        edges = {(e['from'], e['to']) for e in self.row['edges']}
        self.assertEqual(edges, {(s, 'acceptance-suite') for s in REQUIRED} | {('acceptance-suite', 'architecture-handoff')})
        self.assertEqual({e['from'] for e in self.row['edges_when_built']}, set(OPTIONAL))

    def test_each_record_id_of_the_clean_file_has_one_merge_target(self):
        """The file keeps TD-n. The change record of a disposition is ACC.TD-n."""
        doc = load(FIX / 'clean' / AUTHORED)
        ids = [r['id'] for r in doc['test_rows']] + ['ACC.' + r['id'] for r in doc['dispositions']] + ['EFF.acceptance-suite.CR-1']
        for rid in ids:
            hits = [t for t in self.row['merge_targets'] if re.match(t['ids'], rid)]
            self.assertEqual(len(hits), 1, rid)

    def test_the_disposition_takes_the_prefix_and_strips_it_and_the_test_row_keeps_its_ID(self):
        by_pointer = {t.get('pointer'): t for t in self.row['merge_targets']}
        self.assertEqual((by_pointer['/dispositions']['ids'], by_pointer['/dispositions'].get('strip_prefix')), (r'^ACC\.TD-\d+$', 'ACC.'))
        self.assertEqual((by_pointer['/test_rows']['ids'], by_pointer['/test_rows'].get('strip_prefix')), (r'^TR-\d+$', None))

    def test_the_script_and_the_row_accept_the_same_record_ids(self):
        for rid in ('ACC.TD-5', 'TD-5', 'TR-1', 'ACC.TR-1', 'ACC.TD-x', 'EFF.acceptance-suite.CR-1', 'TG-1'):
            with self.subTest(rid):
                self.assertEqual(bool(re.match(AS.ID_PATTERN, rid)), any(re.match(t['ids'], rid) for t in self.row['merge_targets']))


class FoldPath(unittest.TestCase):
    """The proposed row laid into a temp copy of stages.json: delta.py writes the delta, merge.py writes the copy, check judges it.
    The proposed merge targets replace the ones in stages.json, so these tests do not depend on what stages.json holds for this stage."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        stages = load(CHANGE.parent / 'stages.json')
        lay_row(stages, load(PROPOSED))
        self.stages = self.root / 'stages.json'
        dump(self.stages, stages)
        self.plans = self.root / 'plans'
        self.plans.mkdir()
        self.fixture, self.manifest, self.cr = project_plans(self.plans)
        self.fixture.cr['entry_stages'] = ['acceptance-suite']  # the change starts at this stage, so no upstream stage is stale
        import links as L
        L.fill_stages(self.fixture.manifest, str(self.stages))
        stage = next(s for s in self.fixture.manifest['stages'] if s['id'] == 'acceptance-suite')
        shutil.copy(FIX / 'clean' / AUTHORED, self.plans / AUTHORED)
        stage['artifacts'].append({'path': str(self.plans / AUTHORED), 'sha256': L.sha256_file(str(self.plans / AUTHORED))})
        self.doc = load(FIX / 'clean' / AUTHORED)

    def merge_copy(self, records):
        from merge import write_copy
        self.fixture.write_delta('acceptance-suite', records, stages_path=str(self.stages))
        folder = self.root / 'copy'
        write_copy(self.fixture.manifest, 'acceptance-suite', self.fixture.cr, str(folder), stages_path=str(self.stages))
        return folder

    def review(self, *row_ids, rid='ACC.RV-1'):
        return {'id': rid, 'action': 'add', 'kind': 'review', 'up': ['CR-1', 'FR-2'],
                'body': {'kind': 'independent', 'row_ids': list(row_ids), 'tests': list(load(FIX / 'clean' / AUTHORED)['reviews'][0]['tests'])}}

    def fold(self, record, *more):
        folder = self.merge_copy([record, *more])
        md = self.root / MD_NAME
        md.write_text(AS.markdown(AS.SC.one_doc(AS.SC.copy_docs(str(folder)), AS.AUTHORED)))
        report = self.root / 'report.json'
        args = ['check', '--copy', folder, '--report', report, '--markdown', md]
        for stage in REQUIRED + OPTIONAL:
            args += ['--upstream', f'{stage}={UP / stage}']
        done = run(*args)
        return done, load(report)

    def body(self, **change):
        body = {k: v for k, v in load(FIX / 'clean' / AUTHORED)['test_rows'][0].items() if k != 'id'}
        body.update(change)
        return body

    def disposition(self, i=0, **change):
        return {**{k: v for k, v in copy.deepcopy(self.doc['dispositions'][i]).items() if k != 'id'}, **change}

    def merged(self, records):
        folder = self.merge_copy(records)
        return load(next(folder.glob('acceptance-suite-v1-*.json'))), load(folder / 'merge-provenance.json')

    def test_the_row_lands_after_the_test_strategy_and_before_the_handoff(self):
        order = [s['id'] for s in sorted(load(self.stages)['stages'], key=lambda s: s['n'])]
        self.assertLess(order.index('test-strategy'), order.index('acceptance-suite'))
        self.assertEqual(order[order.index('acceptance-suite'):][:4], ['acceptance-suite', 'verification-pack', 'architecture-handoff', 'slice-plans'])
        self.assertEqual(order.count('acceptance-suite'), 1)

    def test_a_good_record_folds_into_a_copy_that_passes(self):
        done, report = self.fold({'id': 'TR-6', 'action': 'add', 'kind': 'test_row', 'up': ['CR-1', 'FR-2'],
                                  'body': self.body(cites=[{'stage': 'requirements', 'id': 'FR-2'}])}, self.review('TR-6'))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(report['change_records'], ['TR-6', 'ACC.RV-1', 'RV-1'])

    def test_a_row_the_change_adds_fails_when_no_read_of_the_change_covers_it(self):
        done, report = self.fold({'id': 'TR-6', 'action': 'add', 'kind': 'test_row', 'up': ['CR-1', 'FR-2'],
                                  'body': self.body(cites=[{'stage': 'requirements', 'id': 'FR-2'}])})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(failing(report), {'AS.R9'})
        self.assertEqual(entry(report, 'AS.R9')['evidence'], ['TR-6'])

    def test_a_read_of_the_change_does_not_cover_a_row_it_leaves_out(self):
        done, report = self.fold({'id': 'TR-6', 'action': 'add', 'kind': 'test_row', 'up': ['CR-1', 'FR-2'],
                                  'body': self.body(cites=[{'stage': 'requirements', 'id': 'FR-2'}])}, self.review('TR-5'))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(entry(report, 'AS.R9')['evidence'], ['TR-6'])

    def test_a_read_the_change_adds_lands_in_the_copy_with_the_bare_id(self):
        merged, prov = self.merged([{'id': 'TR-6', 'action': 'add', 'up': ['CR-1'], 'body': self.body()}, self.review('TR-6')])
        self.assertEqual(prov['errors'], [])
        self.assertEqual(merged['reviews'][-1], {**self.review('TR-6')['body'], 'id': 'RV-1'})

    def test_a_prefixed_disposition_folds_into_a_copy_that_passes(self):
        done, report = self.fold({'id': 'ACC.TD-5', 'action': 'add', 'kind': 'disposition', 'up': ['CR-1', 'NFR-1'],
                                  'body': self.disposition(cites=[{'stage': 'requirements', 'id': 'NFR-1'}], reason='Also proved by hand.')})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(report['change_records'], ['ACC.TD-5', 'TD-5'])

    def test_a_bad_record_of_the_change_fails_the_record_class(self):
        done, report = self.fold({'id': 'TR-6', 'action': 'add', 'kind': 'test_row', 'up': ['CR-1', 'FR-2'],
                                  'body': self.body(cites=[{'stage': 'requirements', 'id': 'FR-2'}],
                                                    pass_condition={'text': 'The price list is read in 3 steps.', 'values': {}})}, self.review('TR-6'))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(failing(report), {'AS.R5'})
        self.assertEqual(entry(report, 'AS.R5')['evidence'], ['TR-6'])

    def test_a_bad_prefixed_disposition_of_the_change_fails_the_record_class_with_the_element(self):
        done, report = self.fold({'id': 'ACC.TD-5', 'action': 'add', 'kind': 'disposition', 'up': ['CR-1', 'NFR-1'],
                                  'body': self.disposition(cites=[])})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(entry(report, 'AS.R8')['class'], 'record')
        self.assertEqual(entry(report, 'AS.R8')['evidence'], ['TD-5'])

    # (record ID, element ID, index in the clean file) of the dispositions a change adds, revises and retires.
    ADD = (('ACC.TD-5', 'TD-5', 0), ('ACC.TD-6', 'TD-6', 1))

    def test_a_prefixed_add_lands_on_the_element_with_the_bare_id(self):
        merged, prov = self.merged([{'id': rid, 'action': 'add', 'up': ['CR-1'], 'body': self.disposition(i)} for rid, _, i in self.ADD])
        self.assertEqual(prov['errors'], [])
        self.assertEqual([d['id'] for d in merged['dispositions']], ['TD-2', 'TD-3', 'TD-4', 'TD-5', 'TD-6'])
        for rid, eid, i in self.ADD:
            with self.subTest(rid):
                self.assertEqual(next(d for d in merged['dispositions'] if d['id'] == eid), {**self.disposition(i), 'id': eid})
                self.assertEqual([a['action'] for a in prov['applied'] if a['id'] == rid], ['add'])
                self.assertEqual([c for c in prov['change_records'] if c in (rid, eid)], [rid, eid])
        self.assertEqual(prov['not_merged'], [])

    def test_a_prefixed_revise_replaces_the_element_with_the_bare_id(self):
        merged, prov = self.merged([{'id': 'ACC.TD-3', 'action': 'revise', 'up': ['CR-1'], 'body': self.disposition(1, reason='A new reason.')}])
        self.assertEqual(prov['errors'], [])
        self.assertEqual([d['id'] for d in merged['dispositions']], ['TD-2', 'TD-3', 'TD-4'])
        self.assertEqual(next(d for d in merged['dispositions'] if d['id'] == 'TD-3')['reason'], 'A new reason.')
        self.assertNotEqual(self.doc['dispositions'][1]['reason'], 'A new reason.')
        self.assertEqual(prov['change_records'], ['ACC.TD-3', 'TD-3'])

    def test_a_prefixed_retire_removes_the_element_with_the_bare_id(self):
        merged, prov = self.merged([{'id': 'ACC.TD-4', 'action': 'retire', 'up': ['CR-1']}])
        self.assertEqual(prov['errors'], [])
        self.assertEqual([d['id'] for d in merged['dispositions']], ['TD-2', 'TD-3'])
        self.assertEqual([a['action'] for a in prov['applied'] if a['id'] == 'ACC.TD-4'], ['retire'])
        self.assertEqual(prov['change_records'], ['ACC.TD-4', 'TD-4'])

    def test_a_test_row_keeps_its_ID_through_the_merge(self):
        merged, prov = self.merged([{'id': 'TR-6', 'action': 'add', 'up': ['CR-1'], 'body': self.body()}])
        self.assertEqual([r['id'] for r in merged['test_rows']][-2:], ['TR-5', 'TR-6'])
        self.assertEqual(prov['change_records'], ['TR-6'])

    def test_the_bare_disposition_id_lands_on_no_target_of_this_stage(self):
        from merge import targets_for
        row = load(PROPOSED)
        docs = {AUTHORED: self.doc}
        self.assertEqual(targets_for(row['merge_targets'], docs, 'TD-2'), [])
        self.assertEqual(len(targets_for(row['merge_targets'], docs, 'ACC.TD-2')), 1)

    def trace(self, extra):
        """One delta per stage, as a whole change writes them, with the extra records at the named stages. Then check.py."""
        from check import check
        from test_change import ORDER
        for sid in ORDER:
            self.fixture.write_delta(sid, [self.fixture.chain_record(sid)] + extra.get(sid, []), stages_path=str(self.stages))
        return check(self.fixture.manifest, self.fixture.cr, stages_path=str(self.stages))[0]

    def test_a_disposition_added_in_test_strategy_and_here_passes_t5_and_t6(self):
        """The change that stage-row-proposed.json exists for. The test strategy holds TD-n too, so TD-5 there and ACC.TD-5 here are two record IDs."""
        extra = {'test-strategy': [{'id': 'TD-5', 'action': 'add', 'up': [self.cr], 'body': {}}],
                 'acceptance-suite': [{'id': 'ACC.TD-5', 'action': 'add', 'up': ['TD-5'], 'body': self.disposition()},
                                      {'id': 'ACC.TD-3', 'action': 'revise', 'up': [self.cr], 'body': self.disposition(1)},
                                      {'id': 'ACC.TD-4', 'action': 'retire', 'up': [self.cr]}]}
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] in ('T5', 'T6')], [])
        self.assertEqual([i for i in issues if i[0] == 'T8'], [])

    def test_t5_and_t8_judge_a_prefixed_record_by_its_element(self):
        partial = {k: v for k, v in self.disposition(1).items() if k != 'reason'}
        extra = {'acceptance-suite': [{'id': 'ACC.TD-9', 'action': 'revise', 'up': [self.cr], 'body': self.disposition()},
                                      {'id': 'ACC.TD-2', 'action': 'add', 'up': [self.cr], 'body': self.disposition()},
                                      {'id': 'ACC.TD-3', 'action': 'revise', 'up': [self.cr], 'body': partial}]}
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] == 'T5'],
                         [('T5', 'acceptance-suite ACC.TD-9 is revised but the stage has no such ID')])
        # The add of an element that exists is refused by merge.py, which knows every target form. T5 reads the record ID.
        self.assertEqual([i for i in issues if i[0] == 'T8'],
                         [('T8', 'acceptance-suite ACC.TD-3 body drops 1 keys of the element it replaces: reason')])


class Draw(unittest.TestCase):
    def test_draw_is_not_built(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f'acceptance-suite-{STAMP}.openflow.json'
            done = run('draw', '--copy', FIX / 'clean' / AUTHORED, '--out', out)
            self.assertEqual(done.returncode, 2)
            self.assertIn('draw is not built', done.stderr)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
