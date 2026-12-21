#!/usr/bin/env python3
"""Tests of the stage contract form of api_design.py: check, apply, draw, build and export, run as a program.

Run: /usr/local/bin/python3 -m pytest skills/api-design/scripts -q -p no:cacheprovider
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
import api_design as API  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_api_design import patch  # noqa: E402

SCRIPT = HERE / 'api_design.py'
NURSERY = HERE / 'fixtures' / 'nursery'
NEGATIVE = HERE / 'fixtures' / 'negative'
GOOD = NURSERY / 'api-design-v1-nursery.json'
SPEC = NURSERY / 'api-design-spec-nursery.json'
BUILT = NURSERY / 'built-handlers-nursery.json'
TOOLING = NURSERY / 'tooling-nursery.json'
ROW = HERE.parent / 'references' / 'stage-row-proposed.json'
REPORT_SCHEMA = SKILLS / 'change' / 'references' / 'stage-report.schema.json'
STAMP = '20261101T000000Z'


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def upstream_args():
    return [x for s in API.UPSTREAM for x in ('--upstream', f"{s}={NURSERY / 'upstream' / s}")]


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

    def exports(self, doc, name='x'):
        oas, md = self.tmp / f'openapi-{name}.json', self.tmp / f'api-design-{name}.md'
        dump(oas, API.openapi_doc(doc))
        md.write_text(API.markdown(doc))
        return oas, md

    def check(self, copy_path, *extra, name=f'report-{STAMP}.json'):
        out = self.tmp / name
        proc = run('check', '--copy', copy_path, '--report', out, *upstream_args(), *extra)
        return proc, (load(out) if out.exists() else None)

    def inputs(self, oas, md):
        return ('--openapi', oas, '--markdown', md, '--built-handlers', BUILT, '--tooling', TOOLING)


class Check(Tmp):
    def test_the_good_copy_with_every_input_passes(self):
        proc, report = self.check(GOOD, *self.inputs(*self.exports(load(GOOD))))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report['verdict'], 'pass')
        jsonschema.validate(report, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(report), [])
        self.assertEqual(report['stage'], 'api-design')
        self.assertEqual(report['copy']['sha256'], SC.copy_sha256(str(GOOD)))
        self.assertEqual([s['path'] for s in report['sources']], [API.SCHEMA_PATH, API.OAS_PATH])
        self.assertEqual(report['sources'][1]['sha256'], API.OAS_SHA256)
        ids = [r['rule_id'] for r in report['rules']]
        self.assertEqual(ids[:3], ['API.S1', 'API.S1.baseline', 'API.S1.root'])
        want = [x for rid, cls in API.RULES.items() for x in ([rid, rid + '.baseline'] if cls == 'record' else [rid])]
        self.assertEqual(ids, want)
        self.assertTrue(all(r['guide_row'] == r['rule_id'].replace('.baseline', '') for r in report['rules']))

    def test_without_the_project_inputs_the_rules_that_read_them_did_not_run(self):
        proc, report = self.check(GOOD)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(failed(report), ['API.R23', 'API.R24', 'API.R30.baseline', 'API.R41', 'API.R42', 'API.R44.baseline'])
        self.assertTrue(all(rules(report)[r].get('not_run') for r in failed(report)))
        self.assertIn('--built-handlers', rules(report)['API.R30.baseline']['evidence'][0])

    def test_each_negative_fails_its_named_rule_from_the_command_line(self):
        for p in sorted(NEGATIVE.glob('*.json')):
            with self.subTest(name=p.name):
                neg = load(p)
                doc = load(GOOD)
                if neg['target'] == 'stage':
                    doc = patch(doc, neg['ops'])
                    oas, md = self.exports(doc, p.stem)
                else:
                    oas, md = self.exports(doc, p.stem)
                    dump(oas, patch(load(oas), neg['ops']))
                path = self.tmp / f'api-design-v1-{p.stem}.json'
                dump(path, doc)
                proc, report = self.check(path, *self.inputs(oas, md), name=f'report-{p.stem}.json')
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                rule = rules(report)[neg['_rule']] if API.RULES[neg['_rule']] == 'stage' else rules(report)[neg['_rule'] + '.baseline']
                self.assertEqual((rule['status'], rule['evidence']), ('fail', neg['_evidence']))

    def test_missing_input_is_exit_2_and_writes_no_report(self):
        out = self.tmp / f'r-{STAMP}.json'
        no_upstream = run('check', '--copy', GOOD, '--report', out)
        self.assertEqual(no_upstream.returncode, 2)
        self.assertIn('--upstream interface-matrix=<copy>', no_upstream.stderr)
        self.assertEqual(run('check', '--copy', self.tmp / f'missing-{STAMP}.json', '--report', out, *upstream_args()).returncode, 2)
        other = self.tmp / 'other'
        other.mkdir()
        dump(other / f'other-{STAMP}.json', {})
        self.assertEqual(run('check', '--copy', other, '--report', out, *upstream_args()).returncode, 2)
        self.assertEqual(run('check', '--copy', GOOD, '--report', out, *upstream_args(), '--openapi', self.tmp / f'missing-openapi-{STAMP}.json').returncode, 2)
        self.assertFalse(out.exists())
        out.write_text('{}')
        self.assertEqual(run('check', '--copy', GOOD, '--report', out, *upstream_args()).returncode, 2)

    def test_a_record_of_the_open_change_fails_the_record_rule_and_the_others_count_as_baseline(self):
        doc = load(GOOD)
        for o in doc['operations']:
            if o['id'] in ('API.002', 'API.004'):
                o['trace']['use_cases'] = []
        folder = self.tmp / 'merged'
        folder.mkdir()
        dump(folder / f'api-design-v1-{STAMP}.json', doc)
        dump(folder / 'merge-provenance.json', {'change_records': ['API.004']})
        _, report = self.check(folder, *self.inputs(*self.exports(doc)))
        r = rules(report)
        self.assertEqual((r['API.R1']['class'], r['API.R1']['evidence']), ('record', ['API.004']))
        self.assertEqual((r['API.R1.baseline']['class'], r['API.R1.baseline']['evidence']), ('stage', ['API.002']))
        self.assertEqual(report['change_records'], ['API.004'])
        self.assertEqual(report['counts']['record_failures'], 1)

    def test_draw_is_not_built(self):
        proc = run('draw', '--copy', GOOD, '--out', self.tmp / f'api-design-{STAMP}.openflow.json', *upstream_args())
        self.assertEqual(proc.returncode, 2)
        self.assertIn('draw is not built', proc.stderr)


class BuildAndExport(Tmp):
    def build(self, *extra):
        return run('build', '--spec', SPEC, *upstream_args(), '--built-handlers', BUILT, '--tooling', TOOLING,
                   '--out-dir', self.tmp, '--stamp', STAMP, *extra)

    def test_build_then_check_passes_on_its_own_exports(self):
        proc = self.build()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        names = sorted(p.name for p in self.tmp.iterdir())
        self.assertEqual(names, [f'api-design-{STAMP}.md', f'api-design-v1-{STAMP}.json', f'openapi-{STAMP}.json'])
        self.assertEqual(load(self.tmp / f'api-design-v1-{STAMP}.json'), load(GOOD))
        check, report = self.check(self.tmp / f'api-design-v1-{STAMP}.json',
                                   *self.inputs(self.tmp / f'openapi-{STAMP}.json', self.tmp / f'api-design-{STAMP}.md'))
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_build_refuses_to_overwrite(self):
        self.assertEqual(self.build().returncode, 0)
        again = self.build()
        self.assertEqual(again.returncode, 2)
        self.assertIn('refusing to overwrite', again.stderr)

    def test_a_failed_step_writes_nothing_and_names_the_rule(self):
        spec = load(SPEC)
        del spec['resource_names']['CL.05']
        bad = self.tmp / 'spec.json'
        dump(bad, spec)
        out = self.tmp / 'out'
        proc = run('build', '--spec', bad, *upstream_args(), '--out-dir', out, '--stamp', STAMP)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn('API.R40', proc.stdout)
        self.assertFalse(out.exists())

    def test_export_writes_both_views_from_the_json_alone(self):
        proc = run('export', '--copy', GOOD, '--out-dir', self.tmp, '--stamp', STAMP)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(load(self.tmp / f'openapi-{STAMP}.json'), API.openapi_doc(load(GOOD)))
        self.assertEqual((self.tmp / f'api-design-{STAMP}.md').read_text(), API.markdown(load(GOOD)))

    def build_spec(self, spec):
        path = self.tmp / 'edited-spec'
        dump(path, spec)
        return run('build', '--spec', path, *upstream_args(), '--built-handlers', BUILT, '--tooling', TOOLING,
                   '--out-dir', self.tmp / 'out', '--stamp', STAMP)

    def test_two_flows_given_one_path_are_refused_by_the_route_rule_and_nothing_is_written(self):
        spec = load(SPEC)
        spec['path_overrides'] = {'DE.02': '/v1/duplicate', 'DE.04': '/v1/duplicate'}
        proc = self.build_spec(spec)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn('API.R10', proc.stdout)
        self.assertFalse((self.tmp / 'out').exists())

    def test_a_spec_that_is_a_list_is_bad_input_and_not_a_traceback(self):
        proc = self.build_spec([])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_a_tenant_prefix_that_is_a_number_is_bad_input_and_names_the_field(self):
        spec = load(SPEC)
        spec['paths']['tenant_prefix'] = 5
        proc = self.build_spec(spec)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn('tenant_prefix', proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_the_built_openapi_file_holds_the_routes_ids_and_responses_the_requirements_name(self):
        self.assertEqual(self.build().returncode, 0)
        oas = load(self.tmp / f'openapi-{STAMP}.json')
        post_orders = oas['paths']['/v1/orders']['post']
        self.assertEqual(post_orders['operationId'], 'postOrdersOrder')
        self.assertEqual(sorted(post_orders['responses']), ['200', '201', '400', '401', '403', '409'])
        self.assertEqual(post_orders['responses']['201']['content']['application/json']['schema'], {'$ref': '#/components/schemas/Order'})
        self.assertEqual(sorted(oas['paths']['/v1/orders']), ['get', 'post'])
        self.assertEqual(oas['paths']['/v1/orders']['get']['operationId'], 'getOrdersOrderList')
        self.assertEqual(sorted(oas['paths']['/v1/orders']['get']['responses']), ['200', '401', '403'])
        self.assertEqual(sorted(oas['paths']), ['/v1/customers', '/v1/hooks/payment-provider/payment-result', '/v1/orders',
                                                '/v1/plants', '/v1/stock-levels'])

    def test_the_build_keeps_the_contract_of_a_script_interface(self):
        script = {'kind': 'script', 'command': 'stock-agent run',
                  'arguments': [{'name': '--site', 'required': True}],
                  'exit_codes': [{'code': 0, 'meaning': 'The alert was sent.'}, {'code': 2, 'meaning': 'The site is unknown.'}],
                  'output': 'One line, SENT followed by the site.'}
        spec = load(SPEC)
        spec['non_api_interfaces'][2]['contract'] = script
        self.assertEqual(self.build_spec(spec).returncode, 0)
        doc = load(self.tmp / 'out' / f'api-design-v1-{STAMP}.json')
        self.assertEqual(doc['non_api_interfaces'][2]['contract'], script)


class Apply(Tmp):
    def record(self, rid, body, action='revise'):
        return {'id': rid, 'action': action, 'up': ['CR-1', 'DE.04'], 'body': body}

    def stock_post(self):
        o = copy.deepcopy(next(o for o in load(GOOD)['operations'] if o['id'] == 'API.004'))
        o.pop('id')
        return o

    def test_a_good_operation_record_passes(self):
        self.assertEqual(API.contract_apply([self.record('API.004', self.stock_post())], None), [])

    def test_an_operation_record_that_breaks_a_rule_names_the_rule(self):
        body = self.stock_post()
        body['operation_id'] = 'Post_stock'
        body['idempotency'] = {'kind': 'none', 'fields': [], 'reason': None}
        self.assertEqual(API.contract_apply([self.record('API.004', body)], None),
                         ['API.004: API.R8 fails', 'API.004: API.R38 fails'])

    def test_schema_and_shape_problems_name_the_record_and_the_field(self):
        body = self.stock_post()
        body['method'] = 'FETCH'
        problems = API.contract_apply([self.record('API.004', body), {'id': 'XX.1', 'action': 'add', 'up': ['CR-1'], 'body': {}}], None)
        self.assertEqual(problems[0], f'XX.1: the ID does not match {API.ID_PATTERN}')
        self.assertTrue(any(p.startswith('API.004: field /method') for p in problems), problems)

    def test_a_resource_name_record_holds_one_word(self):
        self.assertEqual(API.contract_apply([self.record('RN.CL.05', {'word': 'plants'})], None), [])
        self.assertEqual(API.contract_apply([self.record('RN.CL.05', {'word': 'Plant Stock'})], None),
                         ['RN.CL.05: a resource name record holds word, lower case words joined by hyphens'])

    def test_a_script_interface_record_with_no_exit_codes_names_the_record_and_the_field(self):
        body = {'interface': 'EXT-08', 'transport': 'The staff chat.', 'reason': 'It does not pass the API.',
                'contract': {'kind': 'script', 'command': 'stock-agent run', 'arguments': [], 'output': 'One line.'}}
        problems = API.contract_apply([self.record('NA.04', body, action='add')], None)
        self.assertTrue(any(p.startswith('NA.04:') and 'exit_codes' in p for p in problems), problems)

    def test_a_file_interface_record_with_no_schema_names_the_record_and_the_field(self):
        body = {'interface': 'EXT-08', 'transport': 'A file.', 'reason': 'It does not pass the API.',
                'contract': {'kind': 'file', 'path': 'out/alerts'}}
        problems = API.contract_apply([self.record('NA.04', body, action='add')], None)
        self.assertTrue(any(p.startswith('NA.04:') and 'schema' in p for p in problems), problems)

    def test_retire_and_stage_effect_records_get_the_shape_check_only(self):
        self.assertEqual(API.contract_apply([{'id': 'API.004', 'action': 'retire', 'up': ['CR-1']},
                                             {'id': 'EFF.api-design.CR-1', 'action': 'add', 'kind': 'stage_effect', 'up': ['CR-1'],
                                              'body': {'effect': 'none'}}], None), [])

    def stages_with_row(self):
        """A temp stages.json with the proposed rows of interface-matrix, class-model and this stage."""
        import links as L
        stages = load(L.STAGES_PATH)
        for path in (SKILLS / 'interface-matrix' / 'references' / 'stage-row-proposed.json',
                     SKILLS / 'class-model' / 'references' / 'stage-row-proposed.json', ROW):
            row = load(path)
            entry = row.get('stage') or row.get('row')
            if entry['id'] in {s['id'] for s in stages['stages']}:
                continue
            stages['stages'].append({**entry, 'n': max(s['n'] for s in stages['stages']) + 1})
            stages['edges'] += row['edges']
            stages['merge_targets'][entry['id']] = row['merge_targets']
        path = self.tmp / f'stages-{STAMP}.json'
        dump(path, stages)
        return path

    def manifest(self, stages_path):
        import links as L
        from test_change import Fixture, CR_ID
        root = self.tmp / 'plans'
        root.mkdir()
        fixture = Fixture(str(root))
        _, order, edges = L.load_stages(str(stages_path))
        need, todo = set(), ['api-design']
        while todo:
            s = todo.pop()
            for a, b in edges:
                if b == s and a not in need:
                    need.add(a)
                    todo.append(a)
        for sid in [s for s in order if s in need]:
            up = [CR_ID] if sid in fixture.cr['entry_stages'] else [f'{a}-cr' for a, b in edges if b == sid]
            fixture.write_delta(sid, [{'id': f'{sid}-cr', 'action': 'add', 'up': up}], stages_path=str(stages_path))
        manifest = root / 'change-links-fix-20261114T000000Z.json'
        fixture.manifest['project'] = 'fix'
        dump(manifest, fixture.manifest)
        dump(root / f'change-request-{CR_ID}-20261117T000000Z.json', fixture.cr)
        return root, manifest, CR_ID

    def test_the_command_refuses_bad_records_and_writes_nothing(self):
        import links as L
        root, manifest, cr = self.manifest(L.STAGES_PATH)
        body = self.stock_post()
        body['idempotency'] = {'kind': 'key', 'fields': [], 'reason': None}
        bad = root / f'bad-{STAMP}.json'
        dump(bad, [self.record('API.004', body)])
        proc = run('apply', '--manifest', manifest, '--cr', cr, '--records', bad, '--out-dir', root)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn('API.R38', proc.stdout)
        self.assertEqual(list(root.glob('change-delta-api-design-*')), [])

    def test_good_records_write_a_delta_once_the_proposed_row_is_in_stages_json(self):
        import links as L
        from delta import build_delta
        path = self.stages_with_row()
        self.assertIn('api-design', L.load_stages(str(path))[1])
        root, manifest, cr = self.manifest(path)
        records = [self.record('API.004', self.stock_post())]
        self.assertEqual(API.contract_apply(records, None), [])
        doc = build_delta(L.load_manifest(str(manifest)), L.load_cr(str(next(root.glob(f'change-request-{cr}-*.json')))),
                          'api-design', records, stages_path=str(path))
        self.assertEqual((doc['stage'], [r['id'] for r in doc['records']]), ('api-design', ['API.004']))
        self.assertEqual({u['stage'] for u in doc['upstream']}, set(API.UPSTREAM))

    @unittest.skipIf('api-design' in __import__('links').load_stages()[1], 'stages.json holds the api-design row now')
    def test_good_records_wait_for_the_stage_row_in_stages_json(self):
        root = self.tmp / 'plans'
        root.mkdir()
        from test_change import Fixture, CR_ID
        fixture = Fixture(str(root))
        manifest = root / 'change-links-fix-20261114T000000Z.json'
        fixture.manifest['project'] = 'fix'
        dump(manifest, fixture.manifest)
        dump(root / f'change-request-{CR_ID}-20261117T000000Z.json', fixture.cr)
        good = root / f'good-{STAMP}.json'
        dump(good, [self.record('API.004', self.stock_post())])
        proc = run('apply', '--manifest', manifest, '--cr', CR_ID, '--records', good, '--out-dir', root)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn('unknown stage api-design', proc.stderr)
        self.assertEqual(list(root.glob('change-delta-api-design-*')), [])


class MergeTargets(unittest.TestCase):
    """Each merge target of the proposed row folds one record, so a change can reach every list and the name map."""

    def test_one_record_of_each_kind_folds(self):
        import merge
        targets = load(ROW)['merge_targets']
        doc = load(GOOD)
        name = f'api-design-v1-{STAMP}.json'
        op = copy.deepcopy(doc['operations'][3])
        op.pop('id')
        records = [
            {'id': 'API.009', 'action': 'add', 'up': ['CR-1'], 'body': op},
            {'id': 'SC.01', 'action': 'revise', 'up': ['CR-1'], 'body': {k: v for k, v in doc['schemas'][0].items() if k != 'id'}},
            {'id': 'ERR.05', 'action': 'add', 'up': ['CR-1'], 'body': {'http_status': 404, 'code': 'not_found', 'meaning': 'No row.',
                                                                    'failure_modes': [], 'when': {'path_param': True}}},
            {'id': 'AUTH.03', 'action': 'retire', 'up': ['CR-1']},
            {'id': 'AC.02', 'action': 'add', 'up': ['CR-1'], 'body': {'flow': 'DE.06', 'to': 'EXT.03', 'payload': None, 'classes': [], 'reason': 'x'}},
            {'id': 'EX.01', 'action': 'retire', 'up': ['CR-1']},
            {'id': 'NA.04', 'action': 'add', 'up': ['CR-1'], 'body': {'interface': 'IF-02', 'transport': 't', 'reason': 'r'}},
            {'id': 'RN.CL.06', 'action': 'add', 'up': ['CR-1'], 'body': {'word': 'pots'}}]
        for r in records:
            errors = []
            hits = merge.targets_for(targets, {name: doc}, r['id'])
            self.assertEqual(len(hits), 1, r['id'])
            self.assertEqual(merge.apply_record(doc, name, hits[0][0], r, errors), r['action'], (r['id'], errors))
        self.assertEqual(doc['operations'][-1]['id'], 'API.009')
        self.assertEqual(doc['resource_names']['CL.06'], 'pots')
        self.assertNotIn('AUTH.03', [a['id'] for a in doc['auth_schemes']])
        self.assertEqual(merge.targets_for(targets, {name: doc}, 'EFF.api-design.CR-1')[0][1], 'stage-effects.json')


if __name__ == '__main__':
    unittest.main()
