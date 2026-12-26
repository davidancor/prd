#!/usr/bin/env python3
"""Tests of apply, proposed stage row, fold path, and draw for acceptance_suite.py.

Run: /usr/local/bin/python3 -m pytest skills/acceptance-suite/scripts -q -p no:cacheprovider
"""
import copy
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_acceptance_suite_contract import (  # noqa: E402
    AS,
    AUTHORED,
    CHANGE,
    FIX,
    MD_NAME,
    OPTIONAL,
    PROPOSED,
    REQUIRED,
    SC,
    SKILLS,
    STAMP,
    UP,
    dump,
    entry,
    failing,
    lay_row,
    load,
    run,
)


def project_plans(root):
    """A manifest and a change request on the real stage graph, from the change skill's test fixture."""
    from test_change import Fixture, CR_ID
    fixture = Fixture(str(root))
    manifest = root / 'change-links-fix-20261114T000000Z.json'
    fixture.manifest['project'] = 'fix'
    dump(manifest, fixture.manifest)
    dump(root / f'change-request-{CR_ID}-20261114T000000Z.json', fixture.cr)
    return fixture, manifest, CR_ID


class ContractApply(unittest.TestCase):
    def setUp(self):
        self.doc = load(FIX / 'clean' / AUTHORED)

    def record(self, rid, body, **opts):
        action = opts.get('action', 'add')
        kind = opts.get('kind', 'test_row')
        return {'id': rid, 'action': action, 'kind': kind, 'up': ['CR-1', 'NFR-4'], 'body': body}

    def body(self, key, i, **change):
        body = {k: v for k, v in copy.deepcopy(self.doc[key][i]).items() if k != 'id'}
        body.update(change)
        return body

    def test_good_records_pass(self):
        records = [
            self.record('TR-6', self.body('test_rows', 3)),
            self.record('ACC.TD-5', self.body('dispositions', 0), kind='disposition'),
            self.record('TR-4', self.body('test_rows', 3), action='revise'),
            self.record('ACC.TD-2', self.body('dispositions', 0), action='revise', kind='disposition'),
            {'id': 'TR-2', 'action': 'retire', 'up': ['CR-1']},
            {'id': 'ACC.TD-3', 'action': 'retire', 'up': ['CR-1']},
            {'id': 'EFF.acceptance-suite.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'], 'body': {'effect': 'none'}},
        ]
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
        problems = AS.contract_apply([
            self.record('TR-6', two),
            self.record('ACC.TD-5', self.body('dispositions', 0, cites=[]), kind='disposition'),
        ], None)
        self.assertEqual([p.split(':')[0] + ' ' + p.split(' ')[1] for p in problems], ['TR-6 AS.R4', 'ACC.TD-5 AS.R8'])

    def test_a_test_strategy_record_is_refused(self):
        problems = AS.contract_apply([{'id': 'TG-1', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None)
        self.assertTrue(any('TG-1' in p and 'does not match' in p for p in problems), problems)

    def test_shape_problems_are_reported(self):
        problems = AS.contract_apply([
            {'id': 'XX-1', 'action': 'add', 'up': ['CR-1'], 'body': {}},
            {'id': 'TR-6', 'action': 'add', 'body': self.body('test_rows', 3)},
            1,
        ], None)
        self.assertTrue(any('XX-1' in p and 'does not match' in p for p in problems), problems)
        self.assertTrue(any('TR-6' in p and 'up-links' in p for p in problems), problems)
        self.assertIn('records/2 is not an object', problems)

    def test_a_missing_jsonschema_module_is_bad_input(self):
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            with self.assertRaisesRegex(SC.BadInput, 'jsonschema module is missing'):
                AS.contract_apply([self.record('TR-6', self.body('test_rows', 3))], None)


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
        disposition = {
            'id': 'ACC.TD-5', 'action': 'add', 'kind': 'disposition', 'up': [self.cr, 'NFR-4'],
            'body': {k: v for k, v in load(FIX / 'clean' / AUTHORED)['dispositions'][0].items() if k != 'id'},
        }
        done = self.apply([self.good, disposition])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        written = list(self.root.glob('change-delta-acceptance-suite-*'))
        self.assertEqual(len(written), 1)
        self.assertEqual([r['id'] for r in load(written[0])['records']], ['TR-6', 'ACC.TD-5'])

    def test_a_bare_disposition_id_is_refused_and_nothing_is_written(self):
        self.write_upstream_deltas()
        bare = {
            'id': 'TD-5', 'action': 'add', 'kind': 'disposition', 'up': [self.cr, 'NFR-4'],
            'body': {k: v for k, v in load(FIX / 'clean' / AUTHORED)['dispositions'][0].items() if k != 'id'},
        }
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
    """The proposed row laid into a temp copy of stages.json: delta.py, merge.py, check."""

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
        self.fixture.cr['entry_stages'] = ['acceptance-suite']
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
        return {
            'id': rid, 'action': 'add', 'kind': 'review', 'up': ['CR-1', 'FR-2'],
            'body': {'kind': 'independent', 'row_ids': list(row_ids), 'tests': list(load(FIX / 'clean' / AUTHORED)['reviews'][0]['tests'])},
        }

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
        """One delta per stage, with the extra records at the named stages. Then check.py."""
        from check import check
        from test_change import ORDER
        for sid in ORDER:
            self.fixture.write_delta(sid, [self.fixture.chain_record(sid)] + extra.get(sid, []), stages_path=str(self.stages))
        return check(self.fixture.manifest, self.fixture.cr, stages_path=str(self.stages))[0]

    def test_a_disposition_added_in_test_strategy_and_here_passes_t5_and_t6(self):
        """The test strategy holds TD-n too, so TD-5 there and ACC.TD-5 here are two record IDs."""
        extra = {
            'test-strategy': [{'id': 'TD-5', 'action': 'add', 'up': [self.cr], 'body': {}}],
            'acceptance-suite': [
                {'id': 'ACC.TD-5', 'action': 'add', 'up': ['TD-5'], 'body': self.disposition()},
                {'id': 'ACC.TD-3', 'action': 'revise', 'up': [self.cr], 'body': self.disposition(1)},
                {'id': 'ACC.TD-4', 'action': 'retire', 'up': [self.cr]},
            ],
        }
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] in ('T5', 'T6')], [])
        self.assertEqual([i for i in issues if i[0] == 'T8'], [])

    def test_t5_and_t8_judge_a_prefixed_record_by_its_element(self):
        partial = {k: v for k, v in self.disposition(1).items() if k != 'reason'}
        extra = {
            'acceptance-suite': [
                {'id': 'ACC.TD-9', 'action': 'revise', 'up': [self.cr], 'body': self.disposition()},
                {'id': 'ACC.TD-2', 'action': 'add', 'up': [self.cr], 'body': self.disposition()},
                {'id': 'ACC.TD-3', 'action': 'revise', 'up': [self.cr], 'body': partial},
            ],
        }
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] == 'T5'], [('T5', 'acceptance-suite ACC.TD-9 is revised but the stage has no such ID')])
        self.assertEqual([i for i in issues if i[0] == 'T8'], [('T8', 'acceptance-suite ACC.TD-3 body drops 1 keys of the element it replaces: reason')])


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
