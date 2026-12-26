#!/usr/bin/env python3
"""Tests of the stage contract form of interface_matrix.py: check, apply and draw, exit codes and the report.

Run: /usr/local/bin/python3 -m pytest skills/interface-matrix/scripts -q -p no:cacheprovider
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
SKILL = HERE.parent
SKILLS = SKILL.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import interface_matrix as IM  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_interface_matrix import FIX, MAP, STAMP, build, dump, load, patch, run, upstream_args  # noqa: E402

REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.out = cls.tmp / 'out'
        r = build(cls.out)
        assert r.returncode == 0, r.stdout + r.stderr
        cls.json_path = cls.out / f'interface-specs-v1-{STAMP}.json'
        cls.xlsx_path = cls.out / f'interface-matrix-{STAMP}.xlsx'
        cls.md_path = cls.out / f'interface-matrix-{STAMP}.md'
        cls.doc = load(cls.json_path)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def report_path(self):
        type(self).n += 1
        return self.tmp / f'report-{type(self).n}.json'

    def check(self, copy_path=None, **opts):
        extra = opts.get('extra', ())
        skip = opts.get('skip', ())
        exports = opts.get('exports', True)
        smap = opts.get('smap', True)
        report = self.report_path()
        args = ['check', '--copy', copy_path or self.json_path, '--report', report, *upstream_args(skip), *extra]
        if smap:
            args += ['--subsystem-map', MAP]
        if exports:
            args += ['--workbook', self.xlsx_path, '--markdown', self.md_path]
        r = run(*args)
        return r, (load(report) if report.exists() else None)


class Check(Contract):
    def test_the_built_fixture_passes_and_the_report_fits_its_schema(self):
        r, rep = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        jsonschema.validate(rep, load(REPORT_SCHEMA))
        self.assertEqual(rep['verdict'], 'pass')
        self.assertEqual(rep['stage'], 'interface-matrix')
        self.assertEqual(rep['copy']['sha256'], SC.copy_sha256(str(self.json_path)))

    def test_the_guide_row_of_every_rule_is_its_rule_id(self):
        _, rep = self.check()
        self.assertEqual([r['rule_id'].removesuffix('.baseline') for r in rep['rules']], [r['guide_row'] for r in rep['rules']])

    def test_the_report_names_the_schema_copy_it_read(self):
        _, rep = self.check()
        paths = [s['path'] for s in rep['sources']]
        self.assertEqual(paths, ['skills/interface-matrix/references/interface-specs-v1.schema.json'])
        self.assertEqual(rep['sources'][0]['sha256'], SC.sha256_bytes(str(SKILL / 'references' / 'interface-specs-v1.schema.json')))

    def test_a_negative_fixture_fails_with_exit_1_and_a_report(self):
        neg = load(FIX / 'negative' / 'chain-sum-number.json')
        bad = self.tmp / 'chain'
        bad.mkdir()
        dump(bad / f'interface-specs-v1-{STAMP}.json', patch(self.doc, neg['patch']))
        r, rep = self.check(copy_path=bad, exports=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        failed = {x['rule_id']: x['evidence'] for x in rep['rules'] if x['status'] == 'fail'}
        self.assertIn('SF-1', failed['IM.R11.baseline'])

    def test_a_record_of_the_open_change_fails_the_record_class(self):
        neg = load(FIX / 'negative' / 'hard-coded-cite.json')
        folder = self.tmp / 'changed'
        folder.mkdir()
        dump(folder / f'interface-specs-v1-{STAMP}.json', patch(self.doc, neg['patch']))
        dump(folder / 'merge-provenance.json', {'change_records': ['IF-02']})
        r, rep = self.check(copy_path=folder, exports=False)
        self.assertEqual(r.returncode, 1)
        rec = {x['rule_id']: x for x in rep['rules']}
        self.assertEqual((rec['IM.R9']['class'], rec['IM.R9']['evidence']), ('record', ['IF-02']))
        self.assertEqual(rep['counts']['record_failures'], 1)

    def test_missing_exports_and_map_are_not_run_and_fail(self):
        r, rep = self.check(exports=False, smap=False)
        self.assertEqual(r.returncode, 1)
        rec = {x['rule_id']: x for x in rep['rules']}
        for rid in ('IM.R12', 'IM.R14', 'IM.R15'):
            self.assertTrue(rec[rid].get('not_run'), rid)

    def test_a_missing_upstream_copy_is_not_run_for_the_rules_that_read_it(self):
        r, rep = self.check(skip=('n2',))
        self.assertEqual(r.returncode, 1)
        rec = {x['rule_id']: x for x in rep['rules']}
        for rid in ('IM.R2', 'IM.R3', 'IM.R4', 'IM.R16', 'IM.R9.baseline'):
            self.assertTrue(rec[rid].get('not_run'), rid)

    def test_a_copy_folder_works_like_one_file(self):
        folder = self.tmp / 'folder'
        folder.mkdir()
        shutil.copy(self.json_path, folder / self.json_path.name)
        r, rep = self.check(copy_path=folder)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_bad_input_exits_2_and_writes_no_report(self):
        report = self.report_path()
        r = run('check', '--copy', self.tmp / 'none.json', '--report', report)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(report.exists())

    def test_it_never_overwrites_a_report(self):
        report = self.report_path()
        first = run('check', '--copy', self.json_path, '--report', report, *upstream_args())
        self.assertEqual(first.returncode, 1)
        again = run('check', '--copy', self.json_path, '--report', report, *upstream_args())
        self.assertEqual(again.returncode, 2)

    def test_a_missing_jsonschema_module_is_bad_input(self):
        with mock.patch.dict(sys.modules, {'jsonschema': None}):
            code = IM.main(['check', '--copy', str(self.json_path), '--report', str(self.report_path()), *upstream_args()])
        self.assertEqual(code, 2)

    def test_a_missing_openpyxl_module_is_bad_input_when_a_workbook_is_named(self):
        with mock.patch.dict(sys.modules, {'openpyxl': None}):
            code = IM.main(['check', '--copy', str(self.json_path), '--report', str(self.report_path()), *upstream_args(),
                            '--workbook', str(self.xlsx_path)])
        self.assertEqual(code, 2)


class Draw(Contract):
    def test_draw_is_not_built_and_exits_2(self):
        r = run('draw', '--copy', self.json_path, '--out', self.tmp / 'interface-matrix-20261101T000000Z.openflow.json')
        self.assertEqual(r.returncode, 2)
        self.assertIn('not built', r.stderr)


# The four kinds of this stage that n2 also holds. A change record of each takes the prefix IM., the element in the file does not.
# (record ID in a delta, list in the file, element index in the fixture, key of the element ID)
SHARED = (('IM.IF-02', 'interfaces', 1, 'interface_id'), ('IM.EXT-01', 'external_interfaces', 0, 'id'),
          ('IM.SF-1', 'chain_budgets', 0, 'chain_id'), ('IM.CL-1', 'chain_budgets', 1, 'chain_id'))


def lay_row(stages, proposed):
    """Put the proposed row into a copy of stages.json. stages.json holds the row of this stage already, so the proposed
    row, its edges and its merge targets replace the ones there. The held row keeps its n, and the edges to other stages stay."""
    row = proposed['stage']
    held = next((s for s in stages['stages'] if s['id'] == row['id']), None)
    stages['stages'] = [s for s in stages['stages'] if s['id'] != row['id']]
    stages['stages'].append({**row, 'n': held['n'] if held else len(stages['stages']) + 1})
    named = {(e['from'], e['to']) for e in proposed['edges']}
    stages['edges'] = [e for e in stages['edges'] if (e['from'], e['to']) not in named] + proposed['edges']
    stages['merge_targets'][row['id']] = proposed['merge_targets']


class Apply(Contract):
    def record(self, rid, body, action='revise'):
        return {'id': rid, 'action': action, 'up': ['CR-1'], 'body': body}

    def interface(self, n=1):
        body = copy.deepcopy(self.doc['interfaces'][n])
        return {k: v for k, v in body.items() if k != 'interface_id'}

    def element_body(self, key, i, id_key):
        return {k: v for k, v in copy.deepcopy(self.doc[key][i]).items() if k != id_key}

    def test_good_records_of_each_kind_have_no_problems(self):
        ext = {k: v for k, v in self.doc['external_interfaces'][0].items() if k != 'id'}
        chain = {k: v for k, v in self.doc['chain_budgets'][1].items() if k != 'chain_id'}
        budget = {k: v for k, v in self.doc['budget_allocation'][0].items() if k != 'id'}
        records = [self.record('IM.IF-02', self.interface()), self.record('IM.EXT-01', ext), self.record('IM.CL-1', chain),
                   self.record('BA.1', budget), {'id': 'EFF.interface-matrix.CR-1', 'action': 'add', 'up': ['CR-1'], 'body': {}},
                   {'id': 'IM.IF-04', 'action': 'retire', 'up': ['CR-1']}]
        self.assertEqual(IM.contract_apply(records, None), [])

    def test_a_prefixed_record_of_each_shared_kind_is_accepted(self):
        for rid, key, i, id_key in SHARED:
            with self.subTest(rid):
                self.assertEqual(IM.contract_apply([self.record(rid, self.element_body(key, i, id_key))], None), [])

    def test_a_bad_prefixed_record_is_judged_and_named_by_its_record_id(self):
        """A prefixed ID that no code reads is skipped, and a skipped record has no problems, so each kind gets a bad body."""
        def drop(path, *keys):
            def edit(body):
                node = body
                for k in path:
                    node = node[k]
                for k in keys:
                    node.pop(k)
            return edit
        bad = {'IM.IF-02': (drop((), 'auth'), 'IM.S1'), 'IM.EXT-01': (drop(('sources',), 'p95_latency_ms'), 'IM.R10'),
               'IM.SF-1': (drop(('sources',), 'hops'), 'IM.R10'), 'IM.CL-1': (drop((), 'hops'), 'IM.S1')}
        for rid, key, i, id_key in SHARED:
            with self.subTest(rid):
                body = self.element_body(key, i, id_key)
                edit, rule = bad[rid]
                edit(body)
                problems = IM.contract_apply([self.record(rid, body)], None)
                self.assertTrue(problems and all(p.startswith(rid + ': ') for p in problems), problems)
                self.assertTrue(any(rule in p for p in problems), problems)

    def test_the_bare_id_of_a_shared_kind_is_refused_and_the_message_names_the_prefixed_form(self):
        for rid, key, i, id_key in SHARED:
            bare = rid.removeprefix('IM.')
            with self.subTest(bare):
                problems = IM.contract_apply([self.record(bare, self.element_body(key, i, id_key))], None)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(problems[0].startswith(bare + ': ') and f'IM.{bare}' in problems[0], problems)
                self.assertNotIn('does not match', problems[0])

    def test_a_bare_id_with_a_bad_body_still_gets_the_problems_of_the_body_under_the_bare_id(self):
        body = self.interface()
        del body['auth']
        problems = IM.contract_apply([self.record('IF-02', body)], None)
        self.assertTrue(any(p.startswith('IF-02: ') and 'IM.IF-02' in p for p in problems), problems)
        self.assertTrue(any(p.startswith('IF-02: ') and "'auth'" in p and '(IM.S1)' in p for p in problems), problems)

    def test_the_prefix_is_not_stripped_from_an_id_that_names_no_shared_kind(self):
        for rid in ('IM.BA.1', 'IM.IF-x', 'IM.TB.1'):
            with self.subTest(rid):
                problems = IM.contract_apply([self.record(rid, {})], None)
                self.assertEqual(problems, [f'{rid}: the ID does not match {IM.ID_PATTERN}'])

    def test_a_value_with_no_source_is_refused(self):
        neg = load(FIX / 'negative' / 'value-without-source.json')
        body = patch(self.doc, neg['patch'])['interfaces'][0]
        body.pop('interface_id')
        problems = IM.contract_apply([self.record('IM.IF-01', body)], None)
        self.assertTrue(any(p.startswith('IM.IF-01: ') and 'timeout_ms' in p and 'IM.R10' in p for p in problems), problems)

    def test_a_missing_field_and_a_wrong_enum_are_refused(self):
        body = self.interface()
        del body['auth']
        body['sync_style'] = 'chatty'
        problems = IM.contract_apply([self.record('IM.IF-02', body)], None)
        self.assertTrue(any("'auth'" in p for p in problems), problems)
        self.assertTrue(any('chatty' in p for p in problems), problems)

    def test_an_id_of_another_kind_is_refused(self):
        problems = IM.contract_apply([self.record('FR.01', {})], None)
        self.assertTrue(any('FR.01' in p and 'does not match' in p for p in problems), problems)

    def test_the_command_writes_nothing_for_a_bad_record(self):
        from test_change import Fixture, ORDER, CR_ID
        root = self.tmp / 'plans'
        root.mkdir()
        fixture = Fixture(str(root))
        manifest = root / 'change-links-fix-20261114T000000Z.json'
        fixture.manifest['project'] = 'fix'
        registered = 'interface-matrix' in ORDER
        if registered:
            for stage in ORDER[:ORDER.index('interface-matrix')]:
                fixture.write_delta(stage, [fixture.chain_record(stage)])
        dump(manifest, fixture.manifest)
        dump(root / f'change-request-{CR_ID}-20261114T000000Z.json', fixture.cr)
        bad = self.interface()
        bad['timeout_ms'] = 30000
        bad['estimate'].remove('timeout_ms')
        dump(root / 'bad.json', [self.record('IM.IF-02', bad)])
        dump(root / 'good.json', [self.record('IM.IF-02', self.interface())])
        dump(root / 'bare.json', [self.record('IF-02', self.interface())])
        refused = run('apply', '--manifest', manifest, '--cr', CR_ID, '--records', root / 'bad.json', '--out-dir', root)
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertIn('IM.IF-02: ', refused.stdout)
        self.assertEqual(list(root.glob('change-delta-interface-matrix-*')), [])
        bare = run('apply', '--manifest', manifest, '--cr', CR_ID, '--records', root / 'bare.json', '--out-dir', root)
        self.assertEqual(bare.returncode, 1, bare.stdout + bare.stderr)
        self.assertIn('IM.IF-02', bare.stdout)
        self.assertEqual(list(root.glob('change-delta-interface-matrix-*')), [])
        done = run('apply', '--manifest', manifest, '--cr', CR_ID, '--records', root / 'good.json', '--out-dir', root)
        if registered:
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(len(list(root.glob('change-delta-interface-matrix-*'))), 1)
        else:
            # Lane P has not added the stage row to stages.json yet. The record passes, then delta.py refuses the stage.
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn('unknown stage interface-matrix', done.stderr)


class FoldPath(Contract):
    """The proposed row laid into a temp copy of stages.json: delta.py writes the delta, merge.py writes the copy,
    export rebuilds the views from the copy, and check judges it. The proposed merge targets replace the ones in
    stages.json, so these tests do not depend on what stages.json holds for this stage."""

    def setUp(self):
        from test_change import Fixture, CR_ID
        import links as L
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        stages = load(SKILLS / 'change' / 'stages.json')
        lay_row(stages, load(SKILL / 'references' / 'stage-row-proposed.json'))
        self.stages = self.root / 'stages.json'
        dump(self.stages, stages)
        self.plans = self.root / 'plans'
        self.plans.mkdir()
        self.fixture = Fixture(str(self.plans))
        self.fixture.cr['entry_stages'] = ['interface-matrix']  # the change starts here, so no upstream stage is stale
        self.cr = CR_ID
        L.fill_stages(self.fixture.manifest, str(self.stages))
        stage = next(s for s in self.fixture.manifest['stages'] if s['id'] == 'interface-matrix')
        shutil.copy(self.json_path, self.plans / self.json_path.name)
        stage['artifacts'].append({'path': str(self.plans / self.json_path.name), 'sha256': L.sha256_file(str(self.plans / self.json_path.name))})

    def merge_copy(self, records):
        from merge import write_copy
        self.fixture.write_delta('interface-matrix', records, stages_path=str(self.stages))
        folder = self.root / 'copy'
        write_copy(self.fixture.manifest, 'interface-matrix', self.fixture.cr, str(folder), stages_path=str(self.stages))
        return folder

    def fold(self, record):
        folder = self.merge_copy([record])
        views = self.root / 'views'
        made = run('export', '--copy', folder, '--out-dir', views, '--stamp', '20261101T140000Z')
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        report = self.root / 'report.json'
        done = run('check', '--copy', folder, '--report', report, *upstream_args(), '--subsystem-map', MAP,
                   '--workbook', views / 'interface-matrix-20261101T140000Z.xlsx', '--markdown', views / 'interface-matrix-20261101T140000Z.md')
        return done, load(report)

    def revised(self, **change):
        body = {k: v for k, v in copy.deepcopy(self.doc['interfaces'][1]).items() if k != 'interface_id'}
        body.update(change)
        return {'id': 'IM.IF-02', 'action': 'revise', 'up': [self.cr], 'body': body}

    def test_a_good_record_folds_into_a_copy_that_passes(self):
        done, report = self.fold(self.revised(criticality='critical'))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(report['change_records'], ['IM.IF-02', 'IF-02'])

    def test_a_record_with_a_hard_coded_cite_fails_the_record_class(self):
        neg = load(FIX / 'negative' / 'hard-coded-cite.json')
        body = patch(self.doc, neg['patch'])['interfaces'][1]
        done, report = self.fold(self.revised(**{k: v for k, v in body.items() if k != 'interface_id'}))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        failed = {x['rule_id']: x for x in report['rules'] if x['status'] == 'fail'}
        self.assertEqual(sorted(failed), ['IM.R9'])
        self.assertEqual((failed['IM.R9']['class'], failed['IM.R9']['evidence']), ('record', ['IF-02']))

    # The element a record of each shared kind lands on: (record ID, list in the file, key of the element ID, element ID, fixture
    # element to copy the body from). The file keeps the bare ID, so no element is ever stored as IM.<ID>.
    ADD = (('IM.IF-43', 'interfaces', 'interface_id', 'IF-43', 1), ('IM.EXT-5', 'external_interfaces', 'id', 'EXT-5', 0),
           ('IM.SF-2', 'chain_budgets', 'chain_id', 'SF-2', 0), ('IM.CL-3', 'chain_budgets', 'chain_id', 'CL-3', 1))
    REVISE = (('IM.IF-02', 'interfaces', 'interface_id', 'IF-02', 1), ('IM.EXT-01', 'external_interfaces', 'id', 'EXT-01', 0),
              ('IM.CL-1', 'chain_budgets', 'chain_id', 'CL-1', 1))
    RETIRE = (('IM.IF-04', 'interfaces', 'interface_id', 'IF-04', 3), ('IM.EXT-03', 'external_interfaces', 'id', 'EXT-03', 2),
              ('IM.SF-1', 'chain_budgets', 'chain_id', 'SF-1', 0))
    CHANGED = {'interfaces': ('criticality', 'critical'), 'external_interfaces': ('criticality', 'critical'),
               'chain_budgets': ('name', 'Renamed chain')}

    def body_of(self, target, **change):
        key, id_key, i = target
        return {**{k: v for k, v in copy.deepcopy(self.doc[key][i]).items() if k != id_key}, **change}

    def ids_of(self, merged, key, id_key):
        return [e[id_key] for e in merged[key]]

    def assert_no_prefixed_element(self, merged):
        for key, id_key in (('interfaces', 'interface_id'), ('external_interfaces', 'id'), ('chain_budgets', 'chain_id')):
            self.assertEqual([i for i in self.ids_of(merged, key, id_key) if i.startswith('IM.')], [], key)

    def test_a_prefixed_add_lands_on_the_element_with_the_bare_id(self):
        records = [{'id': rid, 'action': 'add', 'up': [self.cr], 'body': self.body_of((key, id_key, i))} for rid, key, id_key, _, i in self.ADD]
        folder = self.merge_copy(records)
        merged, prov = load(next(folder.glob('interface-specs-v1-*.json'))), load(folder / 'merge-provenance.json')
        self.assertEqual(prov['errors'], [])
        for rid, key, id_key, eid, i in self.ADD:
            with self.subTest(rid):
                self.assertEqual(self.ids_of(merged, key, id_key).count(eid), 1)
                self.assertEqual(next(e for e in merged[key] if e[id_key] == eid), {**self.doc[key][i], id_key: eid})
                self.assertEqual([a['action'] for a in prov['applied'] if a['id'] == rid], ['add'])
                self.assertEqual([c for c in prov['change_records'] if c in (rid, eid)], [rid, eid])
        self.assert_no_prefixed_element(merged)
        self.assertEqual(prov['not_merged'], [])

    def test_a_prefixed_revise_replaces_the_element_with_the_bare_id(self):
        records = [{'id': rid, 'action': 'revise', 'up': [self.cr], 'body': self.body_of((key, id_key, i), **dict([self.CHANGED[key]]))}
                   for rid, key, id_key, _, i in self.REVISE]
        folder = self.merge_copy(records)
        merged, prov = load(next(folder.glob('interface-specs-v1-*.json'))), load(folder / 'merge-provenance.json')
        self.assertEqual(prov['errors'], [])
        for rid, key, id_key, eid, i in self.REVISE:
            with self.subTest(rid):
                field, value = self.CHANGED[key]
                self.assertNotEqual(self.doc[key][i][field], value)
                self.assertEqual(self.ids_of(merged, key, id_key).count(eid), 1)
                self.assertEqual(next(e for e in merged[key] if e[id_key] == eid)[field], value)
                self.assertEqual(len(merged[key]), len(self.doc[key]))
                self.assertEqual([c for c in prov['change_records'] if c in (rid, eid)], [rid, eid])
        self.assert_no_prefixed_element(merged)

    def test_a_prefixed_retire_removes_the_element_with_the_bare_id(self):
        records = [{'id': rid, 'action': 'retire', 'up': [self.cr]} for rid, *_ in self.RETIRE]
        folder = self.merge_copy(records)
        merged, prov = load(next(folder.glob('interface-specs-v1-*.json'))), load(folder / 'merge-provenance.json')
        self.assertEqual(prov['errors'], [])
        for rid, key, id_key, eid, i in self.RETIRE:
            with self.subTest(rid):
                self.assertNotIn(eid, self.ids_of(merged, key, id_key))
                self.assertEqual([a['action'] for a in prov['applied'] if a['id'] == rid], ['retire'])
                self.assertEqual([c for c in prov['change_records'] if c in (rid, eid)], [rid, eid])
        self.assertEqual(len(merged['interfaces']), len(self.doc['interfaces']) - 1)
        self.assertEqual(len(merged['external_interfaces']), len(self.doc['external_interfaces']) - 1)
        self.assertEqual(len(merged['chain_budgets']), len(self.doc['chain_budgets']) - 1)

    def test_the_bare_id_lands_on_no_target_of_this_stage(self):
        from merge import targets_for
        docs = {self.json_path.name: self.doc}
        row = load(SKILL / 'references' / 'stage-row-proposed.json')
        for rid in ('IF-02', 'EXT-01', 'SF-1', 'CL-1'):
            with self.subTest(rid):
                self.assertEqual(targets_for(row['merge_targets'], docs, rid), [])
                self.assertEqual(len(targets_for(row['merge_targets'], docs, 'IM.' + rid)), 1)

    def trace(self, extra):
        """One delta per stage, as a whole change writes them, with the extra records at the named stages. Then check.py."""
        from check import check
        from test_change import ORDER
        for sid in ORDER:
            self.fixture.write_delta(sid, [self.fixture.chain_record(sid)] + extra.get(sid, []), stages_path=str(self.stages))
        return check(self.fixture.manifest, self.fixture.cr, stages_path=str(self.stages))[0]

    def test_an_interface_added_in_n2_and_specified_here_passes_t5_and_t6(self):
        """The change that stage-row-proposed.json exists for. IF-43 in n2 and IM.IF-43 here are two record IDs, not one."""
        extra = {'n2': [{'id': 'IF-43', 'action': 'add', 'up': [self.cr], 'body': {}}],
                 'interface-matrix': [
                     {'id': 'IM.IF-43', 'action': 'add', 'up': ['IF-43'], 'body': self.body_of(('interfaces', 'interface_id', 1))},
                     {'id': 'IM.IF-02', 'action': 'revise', 'up': ['IF-02'], 'body': self.body_of(('interfaces', 'interface_id', 1))},
                     {'id': 'IM.EXT-01', 'action': 'revise', 'up': ['EXT-01'], 'body': self.body_of(('external_interfaces', 'id', 0))},
                     {'id': 'IM.CL-1', 'action': 'revise', 'up': ['CL-1'], 'body': self.body_of(('chain_budgets', 'chain_id', 1))},
                     {'id': 'IM.IF-04', 'action': 'retire', 'up': ['IF-04']}]}
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] in ('T5', 'T6')], [])
        self.assertEqual([i for i in issues if i[0] == 'T8'], [])

    def test_t5_and_t8_judge_a_prefixed_record_by_its_element(self):
        partial = {k: v for k, v in self.body_of(('external_interfaces', 'id', 0)).items() if k != 'criticality'}
        extra = {'interface-matrix': [
            {'id': 'IM.IF-99', 'action': 'revise', 'up': [self.cr], 'body': self.body_of(('interfaces', 'interface_id', 1))},
            {'id': 'IM.IF-03', 'action': 'add', 'up': [self.cr], 'body': self.body_of(('interfaces', 'interface_id', 2))},
            {'id': 'IM.EXT-01', 'action': 'revise', 'up': [self.cr], 'body': partial}]}
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] == 'T5'],
                         [('T5', 'interface-matrix IM.IF-99 is revised but the stage has no such ID')])
        # The add of an element that exists is refused by merge.py, which knows every target form. T5 reads the record ID.
        self.assertEqual([i for i in issues if i[0] == 'T8'],
                         [('T8', 'interface-matrix IM.EXT-01 body drops 1 keys of the element it replaces: criticality')])


class ProposedStageRow(unittest.TestCase):
    def test_the_proposed_row_names_this_script_its_inputs_and_merge_targets(self):
        row = load(SKILL / 'references' / 'stage-row-proposed.json')
        self.assertEqual(row['stage']['id'], 'interface-matrix')
        self.assertEqual(row['stage']['script'], 'skills/interface-matrix/scripts/interface_matrix.py')
        self.assertTrue((SKILLS.parent / row['stage']['script']).exists())
        self.assertEqual(row['stage']['inputs'], ['subsystem-map', 'workbook', 'markdown'])
        self.assertIs(row['stage']['drawing'], False)
        self.assertEqual(sorted(e['from'] for e in row['edges']),
                         ['data-flows', 'decision-network', 'form-function', 'n2', 'requirements'])
        self.assertEqual({e['to'] for e in row['edges']}, {'interface-matrix'})
        pointers = sorted(t.get('pointer', '') for t in row['merge_targets'])
        self.assertEqual(pointers, ['', '/budget_allocation', '/chain_budgets', '/external_interfaces', '/interfaces'])

    def test_each_kind_that_n2_also_holds_takes_the_prefix_and_strips_it(self):
        row = load(SKILL / 'references' / 'stage-row-proposed.json')
        by_pointer = {t.get('pointer'): t for t in row['merge_targets']}
        self.assertEqual({p: (by_pointer[p]['ids'], by_pointer[p].get('strip_prefix')) for p in ('/interfaces', '/external_interfaces', '/chain_budgets')},
                         {'/interfaces': (r'^IM\.IF-\d+$', 'IM.'), '/external_interfaces': (r'^IM\.EXT-\d+$', 'IM.'),
                          '/chain_budgets': (r'^IM\.(SF|CL)-\d+$', 'IM.')})
        self.assertEqual((by_pointer['/interfaces']['id_key'], by_pointer['/chain_budgets']['id_key']), ('interface_id', 'chain_id'))
        # The budget allocation and the effects keep their IDs.
        self.assertEqual([t for p, t in by_pointer.items() if p in ('/budget_allocation', None) and 'strip_prefix' in t], [])

    def test_the_script_and_the_row_accept_the_same_record_ids(self):
        row = load(SKILL / 'references' / 'stage-row-proposed.json')
        for rid in ('IM.IF-43', 'IM.EXT-5', 'IM.SF-1', 'IM.CL-3', 'BA.2', 'EFF.interface-matrix.CR-1', 'IF-43', 'EXT-5', 'SF-1', 'CL-3',
                    'IM.BA.2', 'IM.IF-x', 'FR.01'):
            with self.subTest(rid):
                self.assertEqual(bool(re.match(IM.ID_PATTERN, rid)), any(re.match(t['ids'], rid) for t in row['merge_targets']))


if __name__ == '__main__':
    unittest.main()
