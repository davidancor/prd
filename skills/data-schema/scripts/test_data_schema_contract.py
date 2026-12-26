#!/usr/bin/env python3
"""Tests of the stage contract form of data_schema.py: check, apply, draw and the build command, run as a program.

Run: python3 -m pytest test_data_schema_contract.py -q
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

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
import jsonschema  # noqa: E402
import data_schema as DS  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'data_schema.py'
SHOP = HERE / 'fixtures' / 'shop'
NEGATIVE = HERE / 'fixtures' / 'negative'
GOOD = SHOP / 'data-schema-v1-shop.json'
INVENTORY = SHOP / 'built-inventory-shop.json'
TOOLING = SHOP / 'tooling-shop.json'
SPEC = SHOP / 'data-schema-spec-shop.json'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
STAGES = ('class-model', 'requirements', 'fmea', 'decision-network', 'form-function')
NPX = shutil.which('npx')
STAMP = '20261117T000000Z'


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def upstream_args():
    return [x for s in STAGES for x in ('--upstream', f"{s}={SHOP / 'upstream' / s}")]


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, doc):
    Path(path).write_text(json.dumps(doc, indent=1) + '\n')


def lay_row(stages, proposed):
    """Put the proposed row into a copy of stages.json. stages.json holds the row of this stage already, so the proposed
    row, its edges and its merge targets replace the ones there. The held row keeps its n, and the edges to other stages stay."""
    row = proposed['row']
    held = next((s for s in stages['stages'] if s['id'] == row['id']), None)
    stages['stages'] = [s for s in stages['stages'] if s['id'] != row['id']]
    stages['stages'].append({**row, 'n': held['n'] if held else len(stages['stages']) + 1})
    named = {(e['from'], e['to']) for e in proposed['edges']}
    stages['edges'] = [e for e in stages['edges'] if (e['from'], e['to']) not in named] + proposed['edges']
    stages['merge_targets'][row['id']] = proposed['merge_targets']


def rules(report):
    return {r['rule_id']: r for r in report['rules']}


def failed(report):
    return sorted(r['rule_id'] for r in report['rules'] if r['status'] == 'fail')


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def check(self, copy_path, *extra, name='report.json'):
        out = self.tmp / name
        proc = run('check', '--copy', copy_path, '--report', out, *upstream_args(), '--built-inventory', INVENTORY,
                   '--tooling', TOOLING, *extra)
        return proc, (load(out) if out.exists() else None)

    def exports(self, model_path):
        """The markdown and the DBML built from a model file, under the names build gives them."""
        model = load(model_path)
        md, dbml = self.tmp / f'data-schema-{STAMP}.md', self.tmp / f'data-schema-{STAMP}.dbml'
        md.write_text(DS.render_markdown(model))
        dbml.write_text(DS.render_dbml(model))
        return md, dbml


EXPORT_RULES = ['DS.R15', 'DS.R16', 'DS.R18', 'DS.R29', 'DS.R30', 'DS.R31']


class Check(Tmp):
    def test_without_the_export_files_only_the_export_rules_fail_and_they_did_not_run(self):
        proc, report = self.check(GOOD)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(failed(report), EXPORT_RULES)
        self.assertTrue(all(rules(report)[r].get('not_run') for r in EXPORT_RULES))

    @unittest.skipUnless(NPX, 'the DBML parser runs through npx')
    def test_with_the_markdown_and_the_dbml_only_the_drawing_rule_fails(self):
        md, dbml = self.exports(GOOD)
        proc, report = self.check(GOOD, '--markdown', md, '--dbml', dbml)
        self.assertEqual(failed(report), ['DS.R31'], proc.stdout)

    def test_the_report_meets_the_report_schema(self):
        _, report = self.check(GOOD)
        jsonschema.validate(report, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(report), [])
        self.assertEqual(report['stage'], 'data-schema')
        self.assertEqual(report['copy']['sha256'], SC.copy_sha256(str(GOOD)))
        self.assertEqual([s['path'] for s in report['sources']], ['skills/data-schema/references/data-schema.schema.json'])
        ids = [r['rule_id'] for r in report['rules']]
        self.assertEqual(ids[:3], ['DS.S1', 'DS.S1.baseline', 'DS.S1.root'])
        self.assertIn('DS.R19.baseline', ids)
        self.assertNotIn('DS.R7.baseline', ids)
        self.assertTrue(all(r['guide_row'] == r['rule_id'].replace('.baseline', '') for r in report['rules']))

    def test_missing_input_is_exit_2_and_writes_no_report(self):
        out = self.tmp / 'r.json'
        no_upstream = run('check', '--copy', GOOD, '--report', out)
        self.assertEqual(no_upstream.returncode, 2)
        self.assertIn('--upstream class-model=<copy>', no_upstream.stderr)
        self.assertEqual(run('check', '--copy', self.tmp / f'none-{STAMP}.json', '--report', out, *upstream_args()).returncode, 2)
        other = self.tmp / 'other'
        other.mkdir()
        dump(other / f'something-{STAMP}.json', {})
        self.assertEqual(run('check', '--copy', other, '--report', out, *upstream_args()).returncode, 2)
        self.assertFalse(out.exists())
        out.write_text('{}')
        self.assertEqual(run('check', '--copy', GOOD, '--report', out, *upstream_args()).returncode, 2)

    def test_a_record_of_the_open_change_fails_the_record_rule_and_the_others_count_as_baseline(self):
        model = load(GOOD)
        for t in model['tables']:
            if t['name'] in ('bookings', 'repairs'):
                next(c for c in t['columns'] if c['name'] == 'created_at')['standard_rule'] = None
        folder = self.tmp / 'merged'
        folder.mkdir()
        dump(folder / f'data-schema-v1-{STAMP}.json', model)
        dump(folder / 'merge-provenance.json', {'change_records': ['TB.03']})
        _, report = self.check(folder)
        r = rules(report)
        self.assertEqual((r['DS.R4']['class'], r['DS.R4']['evidence']), ('record', ['CO.03.04 repairs.created_at cites no attribute and no standard rule']))
        self.assertEqual((r['DS.R4.baseline']['class'], r['DS.R4.baseline']['evidence']),
                         ('stage', ['CO.02.05 bookings.created_at cites no attribute and no standard rule']))
        self.assertEqual(report['change_records'], ['TB.03'])

    def test_a_prefixed_database_record_of_the_open_change_fails_the_record_rule_by_its_element(self):
        """merge.py lists a prefixed record under both IDs. The rules read elements, so the evidence names DB.notify."""
        model = load(GOOD)
        next(d for d in model['databases'] if d['name'] == 'notify').update(tooling=[], decisions=[], forms=[])
        folder = self.tmp / 'merged'
        folder.mkdir()
        dump(folder / f'data-schema-v1-{STAMP}.json', model)
        dump(folder / 'merge-provenance.json', {'change_records': ['DS.DB.notify', 'DB.notify']})
        _, report = self.check(folder)
        r = rules(report)
        self.assertEqual((r['DS.R1']['class'], r['DS.R1']['evidence']), ('record', ['DB.notify cites nothing in a cite field']))
        self.assertEqual(r['DS.R1.baseline']['evidence'], [])
        self.assertEqual(report['change_records'], ['DS.DB.notify', 'DB.notify'])

    def test_the_schema_rule_names_the_record_or_the_root(self):
        model = load(GOOD)
        model['tables'][1]['columns'][0].pop('status')
        model.pop('key_aliases')
        path = self.tmp / f'data-schema-v1-{STAMP}-broken.json'
        dump(path, model)
        _, report = self.check(path)
        r = rules(report)
        self.assertEqual(r['DS.S1.baseline']['evidence'], ["TB.02 /tables/1/columns/0: 'status' is a required property"])
        self.assertEqual(r['DS.S1.root']['evidence'], ["/: 'key_aliases' is a required property"])
        self.assertEqual(r['DS.R22.baseline']['status'], 'pass')  # the other rules still run


class NegativeFixtures(Tmp):
    """The six hand-made negatives of the brief. Each fails the check on its rule, and that rule ran."""

    def negative(self, folder):
        return next((NEGATIVE / folder).glob('data-schema-v1-*.json'))

    def fails(self, report, rule, evidence):
        r = rules(report)[rule]
        self.assertEqual((r['status'], r.get('not_run')), ('fail', None), rule)
        self.assertEqual(r['evidence'], evidence)

    @unittest.skipUnless(NPX, 'the DBML parser runs through npx')
    def test_a_dbml_text_the_parser_refuses_fails_the_parse_rule(self):
        md, _ = self.exports(GOOD)
        _, report = self.check(GOOD, '--markdown', md, '--dbml', NEGATIVE / 'bad-dbml' / 'data-schema-shop-bad.dbml')
        r = rules(report)['DS.R18']
        self.assertEqual((r['status'], r.get('not_run')), ('fail', None))
        self.assertTrue(r['evidence'] and all(e.startswith('line ') for e in r['evidence']), r['evidence'])
        self.assertTrue(rules(report)['DS.R29'].get('not_run'))

    def test_a_not_null_addition_with_no_default_fails_the_addition_rule(self):
        _, report = self.check(self.negative('not-null-addition'))
        self.fails(report, 'DS.R19.baseline', ['CO.04.07 invoices.currency is a not-null addition to built table invoices with no default'])

    def test_a_dropped_built_constraint_fails_the_kept_constraint_rule(self):
        _, report = self.check(self.negative('dropped-constraint'))
        self.fails(report, 'DS.R20.baseline', ['customers.email is unique in the built SQL and not in the design'])

    def test_a_ref_to_a_column_that_does_not_exist_fails_the_column_rule(self):
        _, report = self.check(self.negative('missing-ref-column'))
        self.fails(report, 'DS.R21.baseline', ['repairs key FK.03.01 to bookings names target column booking_no, which bookings does not have'])

    def test_a_key_column_that_breaks_the_rule_with_no_alias_fails_the_key_rule(self):
        _, report = self.check(self.negative('key-rule'))
        self.fails(report, 'DS.R22.baseline', ['bookings.client_ref is the key of AS.01 to customers, and the key column rule names it customer_id'])

    def test_a_column_with_no_cite_fails_the_cite_rules(self):
        _, report = self.check(self.negative('no-cite'))
        self.fails(report, 'DS.R1.baseline', ['CO.02.05 bookings.created_at cites nothing in a cite field'])
        self.fails(report, 'DS.R4.baseline', ['CO.02.05 bookings.created_at cites no attribute and no standard rule'])

    def test_the_good_schema_passes_each_of_those_rules(self):
        _, report = self.check(GOOD)
        r = rules(report)
        for rid in ('DS.R1.baseline', 'DS.R4.baseline', 'DS.R19.baseline', 'DS.R20.baseline', 'DS.R21.baseline', 'DS.R22.baseline'):
            self.assertEqual(r[rid]['status'], 'pass', rid)


class Build(Tmp):
    def build(self, spec=SPEC, *extra, tooling=True):
        out = self.tmp / 'out'
        out.mkdir(exist_ok=True)
        args = ['--tooling', TOOLING] if tooling else []
        return run('build', '--spec', spec, *upstream_args(), '--built-inventory', INVENTORY, *args, '--out-dir', out, *extra), out

    def test_build_writes_the_json_and_then_the_markdown_and_the_dbml_from_it(self):
        proc, out = self.build()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        model = load(next(out.glob('data-schema-v1-*.json')))
        stamp = model['produced_at']
        stored = load(GOOD)
        self.assertEqual({**model, 'produced_at': stored['produced_at']}, stored)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         [f'data-schema-{stamp}.dbml', f'data-schema-{stamp}.md', f'data-schema-v1-{stamp}.json'])
        self.assertEqual((out / f'data-schema-{stamp}.dbml').read_text(), DS.render_dbml(model))
        self.assertEqual(sorted(DS.markdown_ids((out / f'data-schema-{stamp}.md').read_text())), sorted(DS.model_ids(model)))

    @unittest.skipUnless(NPX, 'the DBML parser runs through npx')
    def test_the_built_files_pass_the_check(self):
        _, out = self.build()
        model = next(out.glob('data-schema-v1-*.json'))
        proc, report = self.check(model, '--markdown', next(out.glob('data-schema-2*.md')), '--dbml', next(out.glob('*.dbml')))
        self.assertEqual(failed(report), ['DS.R31'], proc.stdout)

    def test_a_failing_step_writes_nothing_and_names_the_rule(self):
        spec = load(SPEC)
        spec['tables'][2]['key'] = ['id', 'line_no']
        path = self.tmp / 'spec.json'
        dump(path, spec)
        proc, out = self.build(path)
        self.assertEqual(proc.returncode, 1)
        self.assertIn('DS.R21', proc.stdout)
        self.assertIn('Nothing written', proc.stdout)
        self.assertEqual(list(out.iterdir()), [])

    def test_a_missing_upstream_copy_or_tooling_input_is_bad_input(self):
        out = self.tmp / 'out'
        proc = run('build', '--spec', SPEC, *upstream_args()[:-2], '--tooling', TOOLING, '--out-dir', out)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('form-function=<copy>', proc.stderr)
        proc, _ = self.build(tooling=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('--tooling', proc.stderr)


class Apply(Tmp):
    def table_body(self, name):
        t = copy.deepcopy(next(t for t in load(GOOD)['tables'] if t['name'] == name))
        return t.pop('id'), t

    def record(self, rid, body, **opts):
        return {'id': rid, 'action': opts.get('action', 'revise'), 'kind': opts.get('kind', 'table'),
                'up': ['CR-1', 'CL.04'], 'body': body}

    def database_body(self, name):
        db = copy.deepcopy(next(d for d in load(GOOD)['databases'] if d['name'] == name))
        db.pop('id')
        return db

    def test_a_good_prefixed_database_record_passes(self):
        records = [self.record('DS.DB.notify', self.database_body('notify'), kind='database'),
                   self.record('DS.DB.cache', self.database_body('shop'), action='add', kind='database'),
                   {'id': 'DS.DB.shop', 'action': 'retire', 'up': ['CR-1']}]
        self.assertEqual(DS.contract_apply(records, None), [])

    def test_a_bad_prefixed_database_record_is_judged_and_named_by_its_record_id(self):
        """A prefixed ID that no code reads is skipped, and a skipped record has no problems, so the body is bad."""
        body = self.database_body('notify')
        body.update(name='Notify!', tooling=[], decisions=[], forms=[])
        problems = DS.contract_apply([self.record('DS.DB.notify', body, kind='database')], None)
        self.assertTrue(problems and all(p.startswith('DS.DB.notify: ') for p in problems), problems)
        self.assertTrue(any('field name' in p for p in problems), problems)
        self.assertTrue(any('DS.R1' in p and 'cites nothing in a cite field' in p for p in problems), problems)

    def test_the_bare_database_id_is_refused_and_the_message_names_the_prefixed_form(self):
        problems = DS.contract_apply([self.record('DB.notify', self.database_body('notify'), kind='database')], None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('DB.notify: ') and 'DS.DB.notify' in problems[0], problems)
        self.assertNotIn('does not match', problems[0])

    def test_a_bare_database_id_with_a_bad_body_still_gets_the_problems_of_the_body_under_the_bare_id(self):
        body = self.database_body('notify')
        body['name'] = 'Notify!'
        problems = DS.contract_apply([self.record('DB.notify', body, kind='database')], None)
        self.assertTrue(any(p.startswith('DB.notify: ') and 'DS.DB.notify' in p for p in problems), problems)
        self.assertTrue(any(p.startswith('DB.notify: field name') for p in problems), problems)

    def test_the_prefix_is_not_stripped_from_an_id_that_names_no_database(self):
        for rid in ('DS.TB.01', 'DS.DB.Main', 'DS.SR.01'):
            with self.subTest(rid):
                self.assertEqual(DS.contract_apply([self.record(rid, {}, kind='database')], None),
                                 [f'{rid}: the ID does not match {DS.ID_PATTERN}'])

    def test_a_good_table_record_passes(self):
        rid, body = self.table_body('invoices')
        self.assertEqual(DS.contract_apply([self.record(rid, body)], None), [])

    def test_a_table_record_that_breaks_a_rule_names_the_rule(self):
        rid, body = self.table_body('invoices')
        next(c for c in body['columns'] if c['name'] == 'currency')['nullable'] = False
        body['indexes'] = [i for i in body['indexes'] if i['name'] != 'invoices_by_work_order_id']
        self.assertEqual(DS.contract_apply([self.record(rid, body)], None),
                         ['TB.04: DS.R14 FK.04.01 columns work_order_id lead no index',
                          'TB.04: DS.R19 CO.04.07 invoices.currency is a not-null addition to built table invoices with no default'])

    def test_schema_and_shape_problems_name_the_record_and_the_field(self):
        rule = {k: v for k, v in load(GOOD)['standard_rules'][0].items() if k != 'id'}
        problems = DS.contract_apply([{'id': 'SR.20', 'action': 'add', 'up': ['CR-1'], 'body': {**rule, 'role': 'friendship'}},
                                      {'id': 'XX.1', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None)
        self.assertEqual(problems[0], f'XX.1: the ID does not match {DS.ID_PATTERN}')
        self.assertTrue(any(p.startswith('SR.20: field role') for p in problems), problems)

    def stages_with_rows(self):
        import links as L
        stages = load(L.STAGES_PATH)
        lay_row(stages, load(HERE.parent / 'references' / 'stage-row-proposed.json'))
        path = self.tmp / f'stages-{STAMP}.json'
        dump(path, stages)
        return path

    def test_good_records_write_a_delta_once_the_proposed_row_is_in_stages_json(self):
        import links as L
        from delta import build_delta
        from test_change import Fixture, CR_ID
        path = self.stages_with_rows()
        self.assertIn('data-schema', L.load_stages(str(path))[1])
        root = self.tmp / 'plans'
        root.mkdir()
        fixture = Fixture(str(root))
        order = L.load_stages(str(path))[1]
        for stage in order[:order.index('data-schema')]:
            fixture.write_delta(stage, [fixture.chain_record(stage)], stages_path=str(path))
        rid, body = self.table_body('invoices')
        records = [self.record(rid, body), self.record('DS.DB.notify', self.database_body('notify'), kind='database')]
        self.assertEqual(DS.contract_apply(records, None), [])
        doc = build_delta(fixture.manifest, fixture.cr, 'data-schema', records, stages_path=str(path))
        self.assertEqual((doc['stage'], [r['id'] for r in doc['records']]), ('data-schema', ['TB.04', 'DS.DB.notify']))
        self.assertEqual({u['stage'] for u in doc['upstream']}, set(STAGES))
        self.assertEqual(CR_ID, doc['cr'])

    @unittest.skipIf('data-schema' in __import__('links').load_stages()[1], 'stages.json holds the data-schema row now')
    def test_good_records_wait_for_the_stage_row_in_stages_json(self):
        from test_change import Fixture, CR_ID
        root = self.tmp / 'plans'
        root.mkdir()
        fixture = Fixture(str(root))
        manifest = root / 'change-links-fix-20261114T000000Z.json'
        fixture.manifest['project'] = 'fix'
        dump(manifest, fixture.manifest)
        dump(root / f'change-request-{CR_ID}-{STAMP}.json', fixture.cr)
        rid, body = self.table_body('invoices')
        good = root / 'good.json'
        dump(good, [self.record(rid, body)])
        proc = run('apply', '--manifest', manifest, '--cr', CR_ID, '--records', good, '--out-dir', root)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn('unknown stage data-schema', proc.stderr)
        self.assertEqual(list(root.glob('change-delta-data-schema-*')), [])


class MergeTargets(Tmp):
    def test_each_proposed_target_folds_one_record_into_the_shop_schema_and_the_check_still_passes(self):
        import merge as M
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        model = load(GOOD)
        docs = {'data-schema-v1-shop.json': model}

        def body(items, rid, **change):
            return {**{k: v for k, v in copy.deepcopy(next(x for x in items if x['id'] == rid)).items() if k != 'id'}, **change}
        records = [
            {'id': 'DS.DB.notify', 'action': 'revise', 'body': body(model['databases'], 'DB.notify', note='The message sender database.')},
            {'id': 'SR.03', 'action': 'revise', 'body': body(model['standard_rules'], 'SR.03', name='change time')},
            {'id': 'KA.01', 'action': 'revise', 'body': body(model['key_aliases'], 'KA.01', reason='The built column holds the repair key.')},
            {'id': 'EV.invoice_state', 'action': 'revise', 'body': body(model['enums'], 'EV.invoice_state')},
            {'id': 'TB.03', 'action': 'revise', 'body': body(model['tables'], 'TB.03', retention={'rule': None, 'requirements': [], 'failure_modes': []})},
            {'id': 'XL.02', 'action': 'revise', 'body': body(model['cross_store_links'], 'XL.02', replaced_by='The sender asks the shop API.', estimate=[])},
            {'id': 'DL.01', 'action': 'add', 'body': {'association_ref': 'AS.05', 'table': 'messages', 'why': 'test only'}},
            {'id': 'NS.01', 'action': 'add', 'body': {'class_ref': 'CL.05', 'why': 'test only'}}]
        for r in records:
            found = M.targets_for(row['merge_targets'], docs, r['id'])
            self.assertEqual(len(found), 1, r['id'])
            errors = []
            self.assertIsNotNone(M.apply_record(docs[found[0][1]], found[0][1], found[0][0], r, errors), errors)
        self.assertEqual((model['derived_links'][-1]['id'], model['not_stored'][-1]['id']), ('DL.01', 'NS.01'))
        self.assertEqual([d['id'] for d in model['databases']], ['DB.shop', 'DB.notify'])
        model['derived_links'], model['not_stored'] = [], []
        up = DS.Upstream({s: {p.name: load(p) for p in sorted((SHOP / 'upstream' / s).glob('*.json'))} for s in STAGES})
        out = DS.evaluate(model, up, DS.CheckInputs(inv=DS.Inventory(load(INVENTORY)), tooling=DS.Tooling(load(TOOLING))))
        self.assertEqual({k: v for k, v in out.items() if not isinstance(v, DS.NotRun) and v}, {})

    def test_the_database_record_takes_the_prefix_and_every_other_kind_keeps_its_ID(self):
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        by_pointer = {t['pointer']: t for t in row['merge_targets']}
        self.assertEqual((by_pointer['/databases']['ids'], by_pointer['/databases'].get('strip_prefix')), (r'^DS\.DB\.[a-z][a-z0-9_]*$', 'DS.'))
        self.assertEqual([p for p, t in by_pointer.items() if p != '/databases' and 'strip_prefix' in t], [])
        for rid in ('DS.DB.main', 'SR.A1', 'KA.3', 'EV.state', 'TB.12', 'XL.1', 'DL.1', 'NS.1', 'DB.main', 'DS.TB.1', 'DS.DB.Main'):
            with self.subTest(rid):
                self.assertEqual(bool(re.match(DS.ID_PATTERN, rid)), any(re.match(t['ids'], rid) for t in row['merge_targets']))

    def test_the_proposed_row_names_this_script_the_upstream_stages_and_the_tooling_input(self):
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        self.assertTrue((SKILLS.parent / row['row']['script']).exists())
        self.assertEqual(sorted(e['from'] for e in row['edges']), sorted(STAGES))
        self.assertEqual(set(row['row']['inputs']), {f[2:] for f, _ in DS.CHECK_FLAGS})
        self.assertIn('tooling', row['row']['inputs'])
        self.assertEqual([t['pointer'][1:] for t in row['merge_targets']], list(DS.LISTS))


class FoldPath(Tmp):
    """The proposed row laid into a temp copy of stages.json, so these tests do not depend on what stages.json holds for this
    stage: delta.py writes the delta and merge.py writes the copy."""

    def setUp(self):
        super().setUp()
        import links as L
        from test_change import Fixture, CR_ID
        stages = load(SKILLS / 'change' / 'stages.json')
        lay_row(stages, load(HERE.parent / 'references' / 'stage-row-proposed.json'))
        self.stages = self.tmp / 'stages.json'
        dump(self.stages, stages)
        self.plans = self.tmp / 'plans'
        self.plans.mkdir()
        self.fixture = Fixture(str(self.plans))
        self.fixture.cr['entry_stages'] = ['data-schema']  # the change starts here, so no upstream stage is stale
        self.cr = CR_ID
        self.model = load(GOOD)
        L.fill_stages(self.fixture.manifest, str(self.stages))
        stage = next(s for s in self.fixture.manifest['stages'] if s['id'] == 'data-schema')
        shutil.copy(GOOD, self.plans / GOOD.name)
        stage['artifacts'].append({'path': str(self.plans / GOOD.name), 'sha256': L.sha256_file(str(self.plans / GOOD.name))})

    def merge_copy(self, records):
        from merge import write_copy
        self.fixture.write_delta('data-schema', records, stages_path=str(self.stages))
        folder = self.tmp / 'copy'
        write_copy(self.fixture.manifest, 'data-schema', self.fixture.cr, str(folder), stages_path=str(self.stages))
        return load(next(folder.glob('data-schema-v1-*.json'))), load(folder / 'merge-provenance.json')

    def database(self, base, **change):
        db = copy.deepcopy(next(d for d in self.model['databases'] if d['name'] == base))
        db.pop('id')
        return {**db, **change}

    def ids(self, merged):
        return [d['id'] for d in merged['databases']]

    def test_a_prefixed_add_lands_on_the_element_with_the_bare_id(self):
        merged, prov = self.merge_copy([{'id': 'DS.DB.cache', 'action': 'add', 'up': [self.cr], 'body': self.database('notify', name='cache')}])
        self.assertEqual(prov['errors'], [])
        self.assertEqual(self.ids(merged), ['DB.shop', 'DB.notify', 'DB.cache'])
        self.assertEqual(merged['databases'][-1], {**self.database('notify', name='cache'), 'id': 'DB.cache'})
        self.assertEqual([a['action'] for a in prov['applied'] if a['id'] == 'DS.DB.cache'], ['add'])
        self.assertEqual(prov['change_records'], ['DS.DB.cache', 'DB.cache'])
        self.assertEqual(prov['not_merged'], [])

    def test_a_prefixed_revise_replaces_the_element_with_the_bare_id(self):
        merged, prov = self.merge_copy([{'id': 'DS.DB.notify', 'action': 'revise', 'up': [self.cr],
                                         'body': self.database('notify', note='The message sender database.')}])
        self.assertEqual(prov['errors'], [])
        self.assertEqual(self.ids(merged), ['DB.shop', 'DB.notify'])
        self.assertEqual(merged['databases'][1]['note'], 'The message sender database.')
        self.assertNotEqual(self.model['databases'][1]['note'], 'The message sender database.')
        self.assertEqual(prov['change_records'], ['DS.DB.notify', 'DB.notify'])

    def test_a_prefixed_retire_removes_the_element_with_the_bare_id(self):
        merged, prov = self.merge_copy([{'id': 'DS.DB.notify', 'action': 'retire', 'up': [self.cr]}])
        self.assertEqual(prov['errors'], [])
        self.assertEqual(self.ids(merged), ['DB.shop'])
        self.assertEqual([a['action'] for a in prov['applied'] if a['id'] == 'DS.DB.notify'], ['retire'])
        self.assertEqual(prov['change_records'], ['DS.DB.notify', 'DB.notify'])

    def test_the_bare_id_lands_on_no_target_of_this_stage(self):
        from merge import targets_for
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        docs = {GOOD.name: self.model}
        self.assertEqual(targets_for(row['merge_targets'], docs, 'DB.notify'), [])
        self.assertEqual(len(targets_for(row['merge_targets'], docs, 'DS.DB.notify')), 1)

    def trace(self, extra):
        """One delta per stage, as a whole change writes them, with the extra records at the named stages. Then check.py."""
        from check import check
        from test_change import ORDER
        for sid in ORDER:
            self.fixture.write_delta(sid, [self.fixture.chain_record(sid)] + extra.get(sid, []), stages_path=str(self.stages))
        return check(self.fixture.manifest, self.fixture.cr, stages_path=str(self.stages))[0]

    def test_a_database_added_in_ffbd_and_here_passes_t5_and_t6(self):
        """The change that stage-row-proposed.json exists for. A data block DB.cache in ffbd and a database DS.DB.cache here are two record IDs."""
        extra = {'ffbd': [{'id': 'DB.cache', 'action': 'add', 'up': [self.cr], 'body': {'name': 'Cache'}}],
                 'data-schema': [{'id': 'DS.DB.cache', 'action': 'add', 'up': ['DB.cache'], 'body': self.database('notify', name='cache')},
                                 {'id': 'DS.DB.notify', 'action': 'revise', 'up': [self.cr], 'body': self.database('notify')},
                                 {'id': 'DS.DB.shop', 'action': 'retire', 'up': [self.cr]}]}
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] in ('T5', 'T6')], [])
        self.assertEqual([i for i in issues if i[0] == 'T8'], [])

    def test_t5_and_t8_judge_a_prefixed_record_by_its_element(self):
        partial = {k: v for k, v in self.database('notify').items() if k != 'note'}
        extra = {'data-schema': [{'id': 'DS.DB.missing', 'action': 'revise', 'up': [self.cr], 'body': self.database('notify')},
                                 {'id': 'DS.DB.shop', 'action': 'add', 'up': [self.cr], 'body': self.database('shop')},
                                 {'id': 'DS.DB.notify', 'action': 'revise', 'up': [self.cr], 'body': partial}]}
        issues = self.trace(extra)
        self.assertEqual([i for i in issues if i[0] == 'T5'],
                         [('T5', 'data-schema DS.DB.missing is revised but the stage has no such ID')])
        # The add of an element that exists is refused by merge.py, which knows every target form. T5 reads the record ID.
        self.assertEqual([i for i in issues if i[0] == 'T8'],
                         [('T8', 'data-schema DS.DB.notify body drops 1 keys of the element it replaces: note')])


class Draw(Tmp):
    @unittest.skipUnless(NPX, 'draw needs npx for openflowkit')
    def test_the_drawing_holds_every_id_and_the_copy_hash_and_passes_the_check(self):
        out = self.tmp / f'data-schema-{STAMP}.openflow.json'
        proc = run('draw', '--copy', GOOD, '--out', out)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        scene = load(out)
        self.assertEqual(scene['source_sha256'], SC.copy_sha256(str(GOOD)))
        self.assertEqual(sorted(DS.scene_ids(scene)), sorted(DS.drawn_ids(load(GOOD))))
        self.assertEqual(len([n for n in scene['pages'][0]['nodes'] if n['kind'] == 'er_entity']), 5)
        md, dbml = self.exports(GOOD)
        _, report = self.check(GOOD, '--markdown', md, '--dbml', dbml, '--drawing', out)
        self.assertEqual(report['verdict'], 'pass', failed(report))

    @unittest.skipUnless(NPX, 'draw needs npx for openflowkit')
    def test_build_then_draw_then_check_on_the_built_files_passes(self):
        out = self.tmp / 'plans'
        out.mkdir()
        made = run('build', '--spec', SPEC, *upstream_args(), '--built-inventory', INVENTORY, '--tooling', TOOLING, '--out-dir', out)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        model = next(out.glob('data-schema-v1-*.json'))
        drawing = out / f"data-schema-{load(model)['produced_at']}.openflow.json"
        drawn = run('draw', '--copy', model, '--out', drawing)
        self.assertEqual(drawn.returncode, 0, drawn.stdout + drawn.stderr)
        proc, report = self.check(model, '--markdown', next(out.glob('data-schema-2*.md')), '--dbml', next(out.glob('*.dbml')),
                                  '--drawing', drawing)
        self.assertEqual((proc.returncode, report['verdict']), (0, 'pass'), failed(report))

    @unittest.skipUnless(NPX, 'draw needs npx for openflowkit')
    def test_a_drawing_of_another_copy_fails_the_drawing_rule(self):
        out = self.tmp / f'data-schema-{STAMP}.openflow.json'
        self.assertEqual(run('draw', '--copy', GOOD, '--out', out).returncode, 0)
        other = self.tmp / f'data-schema-v1-{STAMP}-other.json'
        model = load(GOOD)
        model['requested_by'] = 'someone else'
        dump(other, model)
        _, report = self.check(other, '--drawing', out)
        self.assertEqual(rules(report)['DS.R31']['evidence'],
                         [f"the drawing source_sha256 {SC.copy_sha256(str(GOOD))} is not the copy hash {SC.copy_sha256(str(other))}"])

    def test_a_schema_that_cannot_be_drawn_is_bad_input_and_writes_nothing(self):
        bad = self.tmp / f'data-schema-v1-{STAMP}-bad.json'
        dump(bad, {'tables': 'none'})
        out = self.tmp / f'data-schema-{STAMP}.openflow.json'
        proc = run('draw', '--copy', bad, '--out', out)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
