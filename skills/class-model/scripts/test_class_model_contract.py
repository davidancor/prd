#!/usr/bin/env python3
"""Tests of the stage contract form of class_model.py: check, apply, draw and the build command, run as a program.

Run: python3 -m pytest test_class_model_contract.py -q
"""
import copy
import json
from pathlib import Path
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
import class_model as CM  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'class_model.py'
SHOP = HERE / 'fixtures' / 'shop'
NEGATIVE = HERE / 'fixtures' / 'negative'
GOOD = SHOP / 'class-model-v1-shop.json'
INVENTORY = SHOP / 'built-inventory-shop.json'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
STAGES = ('data-flows', 'decomposition', 'ffbd', 'use-cases', 'use-case-behavior')
NPX = shutil.which('npx')


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def upstream_args():
    return [x for s in STAGES for x in ('--upstream', f"{s}={SHOP / 'upstream' / s}")]


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, doc):
    Path(path).write_text(json.dumps(doc, indent=1) + '\n')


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
        proc = run('check', '--copy', copy_path, '--report', out, *upstream_args(), '--built-inventory', INVENTORY, *extra)
        return proc, (load(out) if out.exists() else None)

    def markdown(self, model_path):
        path = self.tmp / 'class-model-shop.md'
        path.write_text(CM.render_markdown(load(model_path)))
        return path


class Check(Tmp):
    def test_without_the_export_files_only_the_two_export_rules_fail_and_they_did_not_run(self):
        proc, report = self.check(GOOD)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(failed(report), ['CM.R32', 'CM.R33'])
        self.assertTrue(all(rules(report)[r].get('not_run') for r in ('CM.R32', 'CM.R33')))

    def test_with_the_markdown_the_markdown_rule_passes(self):
        proc, report = self.check(GOOD, '--markdown', self.markdown(GOOD))
        self.assertEqual(failed(report), ['CM.R33'])
        self.assertEqual(rules(report)['CM.R32']['status'], 'pass')

    def test_a_markdown_that_lost_a_row_fails_the_markdown_rule(self):
        md = self.markdown(GOOD)
        md.write_text('\n'.join(line for line in md.read_text().splitlines() if not line.startswith('| AS.03 |')) + '\n')
        _, report = self.check(GOOD, '--markdown', md)
        self.assertEqual(rules(report)['CM.R32']['evidence'], ['AS.03 is in the JSON 1 times and in the markdown 0 times'])

    def test_the_report_meets_the_report_schema(self):
        _, report = self.check(GOOD)
        jsonschema.validate(report, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(report), [])
        self.assertEqual(report['stage'], 'class-model')
        self.assertEqual(report['copy']['sha256'], SC.copy_sha256(str(GOOD)))
        self.assertEqual([s['path'] for s in report['sources']], ['skills/class-model/references/class-model.schema.json'])
        ids = [r['rule_id'] for r in report['rules']]
        self.assertEqual(ids[:3], ['CM.S1', 'CM.S1.baseline', 'CM.S1.root'])
        self.assertIn('CM.R15.baseline', ids)
        self.assertNotIn('CM.R16.baseline', ids)
        self.assertTrue(all(r['guide_row'] == r['rule_id'].replace('.baseline', '') for r in report['rules']))

    def test_missing_input_is_exit_2_and_writes_no_report(self):
        out = self.tmp / 'r.json'
        no_upstream = run('check', '--copy', GOOD, '--report', out)
        self.assertEqual(no_upstream.returncode, 2)
        self.assertIn('--upstream data-flows=<copy>', no_upstream.stderr)
        self.assertEqual(run('check', '--copy', self.tmp / 'none.json', '--report', out, *upstream_args()).returncode, 2)
        other = self.tmp / 'other'
        other.mkdir()
        dump(other / 'something.json', {})
        self.assertEqual(run('check', '--copy', other, '--report', out, *upstream_args()).returncode, 2)
        self.assertFalse(out.exists())
        out.write_text('{}')
        self.assertEqual(run('check', '--copy', GOOD, '--report', out, *upstream_args()).returncode, 2)

    def test_a_record_of_the_open_change_fails_the_record_rule_and_the_others_count_as_baseline(self):
        model = load(GOOD)
        for c in model['classes']:
            if c['id'] in ('CL.02', 'CL.03'):
                c['records'] = []
        folder = self.tmp / 'merged'
        folder.mkdir()
        dump(folder / 'class-model-v1-20261117T000000Z.json', model)
        dump(folder / 'merge-provenance.json', {'change_records': ['CL.03']})
        _, report = self.check(folder)
        r = rules(report)
        self.assertEqual((r['CM.R5']['class'], r['CM.R5']['evidence']), ('record', ['CL.03 holds no data flow record']))
        self.assertEqual((r['CM.R5.baseline']['class'], r['CM.R5.baseline']['evidence']), ('stage', ['CL.02 holds no data flow record']))
        self.assertEqual(report['change_records'], ['CL.03'])
        self.assertGreaterEqual(report['counts']['record_failures'], 1)

    def test_the_schema_rule_names_the_record_or_the_root(self):
        model = load(GOOD)
        model['value_objects'][0].pop('id')
        model.pop('domain_types')
        path = self.tmp / 'class-model-v1-broken.json'
        dump(path, model)
        _, report = self.check(path)
        r = rules(report)
        self.assertEqual(r['CM.S1.baseline']['evidence'], ["pickup_notice content /value_objects/0: 'id' is a required property"])
        self.assertEqual(r['CM.S1.root']['evidence'], ["/: 'domain_types' is a required property"])
        self.assertTrue(r['CM.R19.baseline'].get('not_run'))
        self.assertEqual(r['CM.R15']['status'], 'pass')  # the other rules still run

    def test_the_schema_rule_judges_each_naming_rule_as_a_record(self):
        model = load(GOOD)
        model['naming_rules'][0].pop('estimate')
        path = self.tmp / 'class-model-v1-broken.json'
        dump(path, model)
        _, report = self.check(path)
        self.assertEqual(rules(report)['CM.S1.baseline']['evidence'], ["NR.01 /naming_rules/0: 'estimate' is a required property"])


class NegativeFixtures(Tmp):
    """The four hand-made models of the brief. Each fails the check on its rule. The good model passes that rule."""

    def negative(self, folder):
        return next((NEGATIVE / folder).glob('class-model-v1-*.json'))

    def test_sql_columns_and_no_operations_fail_the_sql_type_and_the_operation_rules(self):
        proc, report = self.check(self.negative('sql-columns-no-operations'))
        self.assertEqual(proc.returncode, 1)
        r = rules(report)
        self.assertEqual(r['CM.R20.baseline']['evidence'][:2], ['AT.01.01 domain type uuid is an SQL type',
                                                               'AT.01.02 domain type varchar(255) is an SQL type'])
        self.assertEqual(len(r['CM.R20.baseline']['evidence']), 11)
        self.assertEqual(r['CM.R16']['evidence'], [f'function {g} writes a record and has no operation' for g in ('C1.1', 'C1.3', 'C1.4', 'C1.5')])

    def test_one_function_on_three_classes_fails_the_owner_rule(self):
        _, report = self.check(self.negative('function-on-three-classes'))
        self.assertEqual(rules(report)['CM.R15.baseline']['evidence'],
                         [f'{op} is one of 3 operations of function C1.1, on CL.01, CL.02, CL.05' for op in ('OP.01.01', 'OP.02.01', 'OP.05.02')])

    def test_a_kind_over_the_limit_fails_the_kind_rule(self):
        _, report = self.check(self.negative('kind-over-limit'))
        self.assertEqual(rules(report)['CM.R29.baseline']['evidence'],
                         [f'CL.05 kind selects 10 content shapes, above the limit of {CM.KIND_SHAPE_LIMIT}'])

    def test_an_operation_on_a_function_that_does_not_exist_fails_the_function_rule(self):
        _, report = self.check(self.negative('unknown-function'))
        self.assertEqual(rules(report)['CM.R14.baseline']['evidence'],
                         ['OP.03.01 cites function C1.9, which the decomposition and the FFBD lack'])

    def test_the_good_model_passes_each_of_those_rules(self):
        _, report = self.check(GOOD)
        r = rules(report)
        for rid in ('CM.R14.baseline', 'CM.R15.baseline', 'CM.R16', 'CM.R20.baseline', 'CM.R29.baseline'):
            self.assertEqual(r[rid]['status'], 'pass', rid)


class Build(Tmp):
    def build(self, spec=SHOP / 'class-model-spec-shop.json', *extra):
        out = self.tmp / 'out'
        out.mkdir(exist_ok=True)
        return run('build', '--spec', spec, *upstream_args(), '--built-inventory', INVENTORY, '--out-dir', out, *extra), out

    def test_build_writes_the_json_and_then_the_markdown_from_it(self):
        proc, out = self.build()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        model = load(next(out.glob('class-model-v1-*.json')))
        md = next(out.glob('class-model-2*.md')).read_text()
        stored = load(GOOD)
        self.assertEqual({**model, 'produced_at': stored['produced_at']}, stored)
        self.assertEqual(sorted(CM.markdown_ids(md)), sorted(CM.model_ids(model)))
        stamp = model['produced_at']
        self.assertEqual(sorted(p.name for p in out.iterdir()), [f'class-model-{stamp}.md', f'class-model-v1-{stamp}.json'])

    def test_the_built_model_and_its_markdown_pass_the_check(self):
        _, out = self.build()
        model = next(out.glob('class-model-v1-*.json'))
        proc, report = self.check(model, '--markdown', next(out.glob('class-model-2*.md')))
        self.assertEqual(failed(report), ['CM.R33'], proc.stdout)

    def test_a_failing_step_writes_nothing_and_names_the_rule(self):
        spec = load(SHOP / 'class-model-spec-shop.json')
        spec['operations']['C9.9'] = {'owner': 'CL.02', 'name': 'Do a thing'}
        path = self.tmp / 'spec.json'
        dump(path, spec)
        proc, out = self.build(path)
        self.assertEqual(proc.returncode, 1)
        self.assertIn('CM.R14', proc.stdout)
        self.assertIn('Nothing written', proc.stdout)
        self.assertEqual(list(out.iterdir()), [])

    def test_a_missing_upstream_copy_is_bad_input(self):
        out = self.tmp / 'out'
        args = upstream_args()[:-2]
        proc = run('build', '--spec', SHOP / 'class-model-spec-shop.json', *args, '--out-dir', out)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('use-case-behavior=<copy>', proc.stderr)


class Apply(Tmp):
    def record(self, rid, body, action='revise'):
        return {'id': rid, 'action': action, 'kind': 'class', 'up': ['CR-1', 'DE.04'], 'body': body}

    def repair(self):
        c = copy.deepcopy(next(c for c in load(GOOD)['classes'] if c['id'] == 'CL.03'))
        c.pop('id')
        return c

    def test_a_good_class_record_passes(self):
        self.assertEqual(CM.contract_apply([self.record('CL.03', self.repair())], None), [])

    def test_a_class_record_that_breaks_a_rule_names_the_rule(self):
        body = self.repair()
        body['attributes'][0]['domain_type'] = 'varchar(80)'
        body['content_kinds'] = [{'kind': f'k{i}', 'from_flow': 'DE.04', 'value_object': None, 'fields': []} for i in range(10)]
        problems = CM.contract_apply([self.record('CL.03', body)], None)
        self.assertEqual(problems, ['CL.03: CM.R20 AT.03.01 domain type varchar(80) is an SQL type',
                                    f'CL.03: CM.R29 CL.03 kind selects 10 content shapes, above the limit of {CM.KIND_SHAPE_LIMIT}'])

    def test_schema_and_shape_problems_name_the_record_and_the_field(self):
        assoc = {k: v for k, v in load(GOOD)['associations'][0].items() if k != 'id'}
        problems = CM.contract_apply([
            {'id': 'AS.09', 'action': 'add', 'up': ['CR-1'], 'body': {**assoc, 'kind': 'friendship', 'to_mult': 'many'}},
            {'id': 'XX.1', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None)
        self.assertEqual(problems[0], f'XX.1: the ID does not match {CM.ID_PATTERN}')
        self.assertTrue(any(p.startswith('AS.09: field kind') for p in problems), problems)
        self.assertIn('AS.09: CM.R11 multiplicity many does not parse', problems)

    def test_a_naming_rule_record_needs_a_cite_or_the_estimate_mark(self):
        good = {'rule': 'A date attribute ends in _on.', 'flows': ['DE.01'], 'use_cases': [], 'built_columns': [], 'source': None,
                'estimate': []}
        bare = {**good, 'flows': []}
        problems = CM.contract_apply([{'id': 'NR.03', 'action': 'add', 'up': ['CR-1'], 'body': good},
                                      {'id': 'NR.04', 'action': 'add', 'up': ['CR-1'], 'body': bare}], None)
        self.assertEqual(problems, ['NR.04: CM.R1 NR.04 cites no flow, use case or built column and is not marked Estimate'])

    def test_retire_and_stage_effect_records_get_the_shape_check_only(self):
        self.assertEqual(CM.contract_apply([{'id': 'CL.03', 'action': 'retire', 'up': ['CR-1']},
                                            {'id': 'EFF.class-model.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'],
                                             'body': {'effect': 'none'}}], None), [])

    def manifest(self, upstream_deltas=False):
        from test_change import Fixture, ORDER, CR_ID
        root = self.tmp / 'plans'
        root.mkdir()
        fixture = Fixture(str(root))
        if upstream_deltas:
            for stage in ORDER[:ORDER.index('use-case-behavior') + 1]:
                fixture.write_delta(stage, [fixture.chain_record(stage)])
        manifest = root / 'change-links-fix-20261114T000000Z.json'
        fixture.manifest['project'] = 'fix'
        dump(manifest, fixture.manifest)
        dump(root / f'change-request-{CR_ID}-20261117T000000Z.json', fixture.cr)
        return root, manifest, CR_ID

    def test_the_command_refuses_bad_records_and_writes_nothing(self):
        root, manifest, cr = self.manifest()
        body = self.repair()
        body['attributes'][0]['domain_type'] = 'TEXT'
        bad = root / 'bad.json'
        dump(bad, [self.record('CL.03', body)])
        proc = run('apply', '--manifest', manifest, '--cr', cr, '--records', bad, '--out-dir', root)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn('CM.R20', proc.stdout)
        self.assertEqual(list(root.glob('change-delta-class-model-*')), [])

    def test_good_records_write_a_delta_once_the_proposed_row_is_in_stages_json(self):
        import links as L
        from delta import build_delta
        stages = load(L.STAGES_PATH)
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        stages['stages'].append({**row['row'], 'n': max(s['n'] for s in stages['stages']) + 1})
        stages['edges'] += row['edges']
        stages['merge_targets']['class-model'] = row['merge_targets']
        path = self.tmp / 'stages-with-class-model.json'
        dump(path, stages)
        self.assertIn('class-model', L.load_stages(str(path))[1])
        root, manifest, cr = self.manifest(upstream_deltas=True)
        records = [self.record('CL.03', self.repair())]
        self.assertEqual(CM.contract_apply(records, None), [])
        doc = build_delta(L.load_manifest(str(manifest)), L.load_cr(str(next(root.glob(f'change-request-{cr}-*.json')))),
                          'class-model', records, stages_path=str(path))
        self.assertEqual((doc['stage'], [r['id'] for r in doc['records']]), ('class-model', ['CL.03']))
        self.assertEqual({u['stage'] for u in doc['upstream']}, set(STAGES))

    @unittest.skipIf('class-model' in __import__('links').load_stages()[1], 'stages.json holds the class-model row now')
    def test_good_records_wait_for_the_stage_row_in_stages_json(self):
        root, manifest, cr = self.manifest()
        good = root / 'good.json'
        dump(good, [self.record('CL.03', self.repair())])
        proc = run('apply', '--manifest', manifest, '--cr', cr, '--records', good, '--out-dir', root)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn('unknown stage class-model', proc.stderr)
        self.assertEqual(list(root.glob('change-delta-class-model-*')), [])


class MergeTargets(Tmp):
    def test_each_proposed_target_folds_one_record_into_the_shop_model_and_the_check_still_passes(self):
        import merge as M
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        model = load(GOOD)
        docs = {'class-model-v1-shop.json': model}

        def body(items, rid, **change):
            return {**{k: v for k, v in copy.deepcopy(next(x for x in items if x['id'] == rid)).items() if k != 'id'}, **change}
        records = [
            {'id': 'CL.03', 'action': 'revise', 'body': body(model['classes'], 'CL.03', definition='The work done on one bike.')},
            {'id': 'AS.02', 'action': 'revise', 'body': body(model['associations'], 'AS.02', to_mult='0..1')},
            {'id': 'EN.invoice_state', 'action': 'revise', 'body': body(model['enums'], 'EN.invoice_state', source='the built check')},
            {'id': 'VO.01', 'action': 'revise', 'body': body(model['value_objects'], 'VO.01', rule='Sent once.')},
            {'id': 'WD.02', 'action': 'add', 'body': {'word': 'Bill', 'meaning': 'What the customer owes.', 'rejected_meanings': [],
                                                       'basis': 'The payment use case.', 'use_cases': ['UC03'], 'flows': []}},
            {'id': 'NR.02', 'action': 'revise', 'body': body(model['naming_rules'], 'NR.02', rule='A role never ends in _ref.')}]
        for r in records:
            found = M.targets_for(row['merge_targets'], docs, r['id'])
            self.assertEqual(len(found), 1, r['id'])
            errors = []
            self.assertIsNotNone(M.apply_record(docs[found[0][1]], found[0][1], found[0][0], r, errors), errors)
        self.assertEqual(model['vocabulary'][-1]['id'], 'WD.02')
        up = CM.Upstream({s: {p.name: load(p) for p in sorted((SHOP / 'upstream' / s).glob('*.json'))} for s in STAGES})
        out = CM.evaluate(model, up, CM.Inventory(load(INVENTORY)))
        self.assertEqual({k: v for k, v in out.items() if not isinstance(v, CM.NotRun) and v}, {})

    def test_the_proposed_row_names_this_script_and_the_upstream_stages_of_the_brief(self):
        row = load(HERE.parent / 'references' / 'stage-row-proposed.json')
        self.assertTrue((SKILLS.parent / row['row']['script']).exists())
        self.assertEqual(sorted(e['from'] for e in row['edges']), sorted(STAGES))
        self.assertEqual(set(row['row']['inputs']), {f[2:] for f, _ in CM.CHECK_FLAGS})
        self.assertEqual([t['pointer'][1:] for t in row['merge_targets']], list(CM.LISTS))


class Draw(Tmp):
    @unittest.skipUnless(NPX, 'draw needs npx for openflowkit')
    def test_the_drawing_holds_every_id_and_the_copy_hash_and_passes_the_check(self):
        out = self.tmp / 'class-model-20261117T000000Z.openflow.json'
        proc = run('draw', '--copy', GOOD, '--out', out)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        scene = load(out)
        self.assertEqual(scene['source_sha256'], SC.copy_sha256(str(GOOD)))
        self.assertEqual(sorted(CM.scene_ids(scene)), sorted(CM.model_ids(load(GOOD))))
        nodes = [n for n in scene['pages'][0]['nodes'] if n['kind'] == 'class']
        self.assertEqual(len(nodes), 5)
        _, report = self.check(GOOD, '--markdown', self.markdown(GOOD), '--drawing', out)
        self.assertEqual(report['verdict'], 'pass', failed(report))

    @unittest.skipUnless(NPX, 'draw needs npx for openflowkit')
    def test_build_then_draw_then_check_on_the_built_files_passes(self):
        out = self.tmp / 'plans'
        out.mkdir()
        built = run('build', '--spec', SHOP / 'class-model-spec-shop.json', *upstream_args(), '--built-inventory', INVENTORY,
                    '--out-dir', out)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        model = next(out.glob('class-model-v1-*.json'))
        drawing = out / f"class-model-{load(model)['produced_at']}.openflow.json"
        drawn = run('draw', '--copy', model, '--out', drawing)
        self.assertEqual(drawn.returncode, 0, drawn.stdout + drawn.stderr)
        proc, report = self.check(model, '--markdown', next(out.glob('class-model-2*.md')), '--drawing', drawing)
        self.assertEqual((proc.returncode, report['verdict']), (0, 'pass'), failed(report))

    @unittest.skipUnless(NPX, 'draw needs npx for openflowkit')
    def test_a_drawing_of_another_copy_fails_the_drawing_rule(self):
        out = self.tmp / 'class-model-20261117T000001Z.openflow.json'
        self.assertEqual(run('draw', '--copy', GOOD, '--out', out).returncode, 0)
        other = self.tmp / 'class-model-v1-other.json'
        model = load(GOOD)
        model['requested_by'] = 'someone else'
        dump(other, model)
        _, report = self.check(other, '--drawing', out)
        self.assertEqual(rules(report)['CM.R33']['evidence'],
                         [f"the drawing source_sha256 {SC.copy_sha256(str(GOOD))} is not the copy hash {SC.copy_sha256(str(other))}"])

    def test_a_model_that_cannot_be_drawn_is_bad_input_and_writes_nothing(self):
        bad = self.tmp / 'class-model-v1-bad.json'
        dump(bad, {'classes': 'none'})
        out = self.tmp / 'class-model-20261117T000002Z.openflow.json'
        proc = run('draw', '--copy', bad, '--out', out)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
