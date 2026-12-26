#!/usr/bin/env python3
"""Tests of the stage contract check form of acceptance_suite.py on the hand fixtures.

Run: /usr/local/bin/python3 -m pytest skills/acceptance-suite/scripts -q -p no:cacheprovider
"""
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


def lay_row(stages, proposed):
    """Put the proposed row into a copy of stages.json."""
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
    """The clean copy in a temp folder. Before each check the markdown is built again from the copy."""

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


if __name__ == '__main__':
    unittest.main()
