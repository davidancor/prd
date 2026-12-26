#!/usr/bin/env python3
"""Unit tests of api_design.py: the build, the two exports and every check rule, on the made-up plant nursery.

Run: /usr/local/bin/python3 -m pytest skills/api-design/scripts -q -p no:cacheprovider
"""
import copy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import api_design as API  # noqa: E402

NURSERY = HERE / 'fixtures' / 'nursery'
NEGATIVE = HERE / 'fixtures' / 'negative'
SPEC = NURSERY / 'api-design-spec-nursery.json'
GOOD = NURSERY / 'api-design-v1-nursery.json'
BUILT = NURSERY / 'built-handlers-nursery.json'
TOOLING = NURSERY / 'tooling-nursery.json'
STAMP = '20261101T000000Z'


def load(path):
    return json.loads(Path(path).read_text())


def upstream_paths():
    return {s: str(NURSERY / 'upstream' / s) for s in API.UPSTREAM}


UP = API.Upstream.from_copies(upstream_paths())


def good():
    return load(GOOD)


def op(doc, oid):
    return next(o for o in doc['operations'] if o['id'] == oid)


def results(doc, **opts):
    """Every rule result of the check on doc. The exports are built from doc itself unless given."""
    openapi = opts.get('openapi', True)
    markdown = opts.get('markdown', True)
    built = opts.get('built', True)
    tooling = opts.get('tooling', True)
    oas = API.openapi_doc(doc) if openapi is True else openapi
    md = API.markdown(doc) if markdown is True else markdown
    inputs = API.CheckInputs(
        openapi=oas, markdown=md,
        built=load(BUILT) if built else None,
        tooling=load(TOOLING) if tooling else None,
    )
    return API.evaluate(doc, UP, inputs)


def failing(res):
    return sorted(r for r, v in res.items() if not isinstance(v, API.NotRun) and v)


def patch(doc, ops):
    """Apply the RFC 6902 operations replace, add and remove to a copy of doc."""
    doc = copy.deepcopy(doc)
    for p in ops:
        parts = [x.replace('~1', '/').replace('~0', '~') for x in p['path'].split('/')[1:]]
        node = doc
        for k in parts[:-1]:
            node = node[int(k)] if isinstance(node, list) else node[k]
        last = parts[-1]
        if p['op'] == 'remove':
            del node[int(last) if isinstance(node, list) else last]
        elif p['op'] == 'add' and isinstance(node, list):
            node.insert(len(node) if last == '-' else int(last), p['value'])
        else:
            node[int(last) if isinstance(node, list) else last] = p['value']
    return doc


class Build(unittest.TestCase):
    def test_the_build_of_the_spec_is_the_stored_file(self):
        doc = API.build_doc(load(SPEC), UP, API.BuildOptions(built=load(BUILT), tooling=load(TOOLING), stamp=STAMP))
        self.assertEqual(doc, good())

    def test_the_build_derives_one_operation_per_request_or_read_group(self):
        doc = good()
        got = [(o['id'], o['method'], o['path'], o['resource'], o['kind'], o['trace']['flows']) for o in doc['operations']]
        self.assertEqual(got, [
            ('API.001', 'POST', '/v1/orders', 'CL.02', 'create', ['DE.01']),
            ('API.002', 'POST', '/v1/customers', 'CL.01', 'create', ['DE.02']),
            ('API.003', 'GET', '/v1/orders', 'CL.02', 'query', ['DE.03']),
            ('API.004', 'POST', '/v1/stock-levels', 'CL.03', 'create', ['DE.04']),
            ('API.005', 'GET', '/v1/stock-levels', 'CL.03', 'query', ['DE.05']),
            ('API.006', 'POST', '/v1/hooks/payment-provider/payment-result', 'CL.04', 'create', ['DE.07']),
            ('API.007', 'GET', '/v1/plants', 'CL.05', 'query', ['DE.08']),
            ('API.008', 'POST', '/v1/plants', 'CL.05', 'update', ['DE.09'])])
        self.assertEqual([(a['id'], a['flow']) for a in doc['adapter_calls']], [('AC.01', 'DE.06')])
        self.assertEqual([(x['id'], x['flow'], x['class']) for x in doc['exclusions']], [('EX.01', 'DE.10', 'outside')])
        self.assertEqual([(n['id'], n['interface']) for n in doc['non_api_interfaces']],
                         [('NA.01', 'IF-03'), ('NA.02', 'EXT-04'), ('NA.03', 'EXT-08')])

    def test_each_operation_holds_the_five_fields_the_interface_matrix_left_empty(self):
        o = op(good(), 'API.004')
        self.assertEqual(o['transport'], 'HTTPS, JSON bodies')
        self.assertEqual(o['transport_sources'], [{'stage': 'decision-network', 'id': 'DN.01'}, {'input': 'tooling', 'id': 'TL-1'}])
        self.assertEqual(o['auth'], ['AUTH.02'])
        self.assertEqual(o['errors'], ['ERR.01', 'ERR.02', 'ERR.03', 'ERR.04'])
        self.assertEqual(o['error_schema'], 'Error')
        self.assertEqual(o['idempotency'], {'kind': 'key', 'fields': ['request_id'],
                                            'reason': 'A POST carries request_id. A repeat with the same body returns the first answer.'})
        self.assertEqual(o['trace']['n2_interfaces'], ['IF-01'])
        self.assertEqual(o['trace']['failure_modes'], ['FM.02'])

    def test_request_fields_cite_an_attribute_an_association_or_a_transport_reason(self):
        fields = {f['name']: f for f in op(good(), 'API.001')['request']['fields']}
        self.assertEqual(fields['quantity']['attribute'], 'AT.02.01')
        self.assertEqual(fields['plant_ref']['association'], 'AS.01')
        self.assertEqual(fields['quantity']['flow_fields'], ['DE.01#quantity'])
        self.assertIsNone(fields['request_id']['attribute'])
        self.assertTrue(fields['request_id']['transport'])

    def test_a_built_route_keeps_its_path_and_marks_the_operation_built(self):
        o = op(good(), 'API.001')
        self.assertEqual((o['status'], o['built_command'], o['built_at']), ('built', 'orders.create', 'src/api/orders.go:12'))
        doc = API.build_doc(load(SPEC), UP, API.BuildOptions(stamp=STAMP))
        self.assertEqual({o['status'] for o in doc['operations']}, {'proposed'})
        self.assertIsNone(doc['built_handlers'])

    def test_a_transport_with_no_source_stays_empty_and_is_marked_estimate(self):
        spec = load(SPEC)
        spec['service']['transport']['sources'] = []
        doc = API.build_doc(spec, UP, API.BuildOptions(stamp=STAMP))
        o = doc['operations'][0]
        self.assertIsNone(o['transport'])
        self.assertIn('transport', o['estimate'])
        self.assertEqual(results(doc, built=False, tooling=False)['API.R43'], [])

    def test_an_interface_with_no_flow_of_an_operation_gives_no_reason_unless_the_spec_names_one(self):
        spec = load(SPEC)
        spec['no_interface_reasons'] = {'DE.08': 'A page read.'}
        doc = API.build_doc(spec, UP, API.BuildOptions(stamp=STAMP))
        self.assertIsNone(op(doc, 'API.007')['no_interface_reason'])

    def test_the_build_refuses_and_names_the_rule(self):
        cases = []
        spec = load(SPEC)
        spec['_schema'] = 'other'
        cases.append((spec, None, 'API.S1'))
        spec = load(SPEC)
        del spec['resource_names']['CL.05']
        cases.append((spec, None, 'API.R40'))
        spec = load(SPEC)
        spec['built_match'] = {'orders.create': 'DE.99'}
        cases.append((spec, load(BUILT), 'API.R30'))
        spec = load(SPEC)
        spec['auth_by_source']['EXT.01'] = 'AUTH.09'
        cases.append((spec, None, 'API.R20'))
        for spec, built, rule in cases:
            with self.subTest(rule=rule):
                with self.assertRaises(API.BuildError) as cm:
                    API.build_doc(spec, UP, API.BuildOptions(built=built, stamp=STAMP))
                self.assertEqual(cm.exception.rule, rule)

    def test_an_unpaired_built_route_becomes_a_built_operation_with_no_trace(self):
        built = load(BUILT)
        built['routes'].append({'command': 'orders.export', 'method': 'GET', 'path': '/v1/orders/export', 'route_at': 'src/api/orders.go:60',
                                'handler': None, 'handler_at': None, 'route_auth': ['AUTH.01 session'], 'handler_checks': [], 'body_fields': []})
        spec = load(SPEC)
        spec['built_routes']['orders.export'] = 'CL.02'
        doc = API.build_doc(spec, UP, API.BuildOptions(built=built, stamp=STAMP))
        o = doc['operations'][-1]
        self.assertEqual((o['id'], o['status'], o['path'], o['auth'], o['trace']['flows']),
                         ('API.009', 'built', '/v1/orders/export', ['AUTH.01'], []))
        res = results(doc, built=False)
        self.assertIn('API.009', res['API.R1'])
        self.assertIn('API.009', res['API.R2'])


class Export(unittest.TestCase):
    def test_the_openapi_file_validates_and_holds_every_operation_schema_and_error(self):
        doc = good()
        oas = API.openapi_doc(doc)
        self.assertEqual(API.oas_problems(oas), [])
        pairs = sorted((m.upper(), p) for p, item in oas['paths'].items() for m in item)
        self.assertEqual(pairs, sorted((o['method'], o['path']) for o in doc['operations']))
        self.assertEqual(sorted(oas['components']['schemas']), sorted(s['name'] for s in doc['schemas']))
        self.assertEqual(sorted(oas['components']['responses']), sorted(e['code'] for e in doc['errors']))
        self.assertEqual(results(doc)['API.R24'], [])

    def test_the_openapi_file_of_a_204_has_no_content(self):
        doc = good()
        o = op(doc, 'API.008')
        o['responses'] = [{'status': 204, 'schema': None, 'list': False, 'fields': None, 'reason': 'The price is set. No body.'}]
        oas = API.openapi_doc(doc)
        self.assertEqual(oas['paths']['/v1/plants']['post']['responses']['204'], {'description': 'The price is set. No body.'})
        self.assertEqual(API.oas_problems(oas), [])

    def test_the_markdown_holds_every_operation_schema_and_error_id_once(self):
        doc = good()
        ids = API.markdown_ids(API.markdown(doc))
        self.assertEqual(sorted(ids['operations']), sorted(o['id'] for o in doc['operations']))
        self.assertEqual(sorted(ids['schemas']), sorted(s['id'] for s in doc['schemas']))
        self.assertEqual(sorted(ids['errors']), sorted(e['id'] for e in doc['errors']))

    def test_the_shipped_openapi_schema_has_its_pinned_hash(self):
        self.assertEqual(API.SC.sha256_bytes(API.OAS_SCHEMA), API.OAS_SHA256)


class Rules(unittest.TestCase):
    def test_the_good_file_passes_every_rule(self):
        res = results(good())
        self.assertEqual(set(res), set(API.RULES))
        self.assertEqual(failing(res), [])
        self.assertEqual([r for r, v in res.items() if isinstance(v, API.NotRun)], [])

    def assertFails(self, doc, rule_evidence, **kw):
        rule, evidence = rule_evidence
        res = results(doc, **kw)
        self.assertEqual(res[rule], evidence)

    def test_r1_r2_an_operation_cites_a_use_case_and_a_flow(self):
        doc = good()
        op(doc, 'API.002')['trace']['use_cases'] = []
        op(doc, 'API.003')['trace']['flows'] = []
        res = results(doc)
        self.assertEqual(res['API.R1'], ['API.002'])
        self.assertIn('API.003', res['API.R2'])

    def test_r3_an_agent_flow_cites_an_internal_interface(self):
        doc = good()
        op(doc, 'API.004')['trace']['n2_interfaces'] = ['EXT-01']
        self.assertEqual(results(doc)['API.R3'], ['API.004'])

    def test_r4_r5_each_use_case_has_an_operation_and_a_flow(self):
        doc = good()
        doc['operations'] = [o for o in doc['operations'] if o['id'] != 'API.008']
        self.assertEqual(results(doc)['API.R4'], ['UC04'])
        up = copy.deepcopy(UP)
        up.use_cases[API.UcRef('uc', 5)] = 'UC05'
        self.assertEqual(API.evaluate(good(), up, API.CheckInputs(openapi=API.openapi_doc(good()), markdown=API.markdown(good()),
                                      built=load(BUILT), tooling=load(TOOLING)))['API.R5'], ['UC05'])

    def test_r6_r7_every_flow_maps_and_no_service_flow_is_excluded(self):
        doc = good()
        doc['adapter_calls'] = []
        doc['exclusions'].append({'id': 'EX.02', 'flow': 'DE.03', 'class': 'read', 'reason': 'It names no class.'})
        res = results(doc)
        self.assertEqual(res['API.R6'], ['DE.06'])
        self.assertEqual(res['API.R7'], ['EX.02'])

    def test_r8_r9_r10_operation_ids_and_paths_are_unique_and_camel_case(self):
        doc = good()
        op(doc, 'API.002')['operation_id'] = 'Post_customers'
        op(doc, 'API.004')['operation_id'] = op(doc, 'API.001')['operation_id']
        op(doc, 'API.004')['path'] = '/v1/orders'
        res = results(doc)
        self.assertEqual(res['API.R8'], ['API.002'])
        self.assertEqual(res['API.R9'], ['postOrdersOrder'])
        self.assertEqual(res['API.R10'], ['POST /v1/orders'])

    def test_r11_two_paths_of_one_method_that_match_one_url(self):
        doc = good()
        a, b = op(doc, 'API.003'), op(doc, 'API.005')
        a['path'], a['path_params'] = '/v1/orders/{order_id}', [{'name': 'order_id', 'type': 'string'}]
        b['path'] = '/v1/orders/open'
        self.assertEqual(results(doc, openapi=False, markdown=False)['API.R11'], ['GET /v1/orders/{order_id} and /v1/orders/open'])

    def test_r12_path_parameters_match_the_path(self):
        doc = good()
        op(doc, 'API.003')['path_params'] = [{'name': 'order_id', 'type': 'string'}]
        self.assertEqual(results(doc, openapi=False)['API.R12'], ['API.003'])

    def test_r13_a_write_has_a_request_with_fields(self):
        doc = good()
        op(doc, 'API.002')['request'] = {'fields': []}
        self.assertEqual(results(doc)['API.R13'], ['API.002'])

    def test_r14_a_named_schema_with_no_field_is_empty(self):
        doc = good()
        next(s for s in doc['schemas'] if s['name'] == 'Customer')['fields'] = []
        self.assertEqual(results(doc)['API.R14'], ['API.002'])

    def test_r15_r16_success_status_follows_the_method_and_a_create_answers_201(self):
        doc = good()
        op(doc, 'API.003')['responses'][0]['status'] = 201
        op(doc, 'API.002')['responses'] = [r for r in op(doc, 'API.002')['responses'] if r['status'] != 201]
        res = results(doc)
        self.assertEqual(res['API.R15'], ['API.003'])
        self.assertEqual(res['API.R16'], ['API.002'])

    def test_r18_r19_an_authenticated_operation_lists_401_and_403(self):
        doc = good()
        op(doc, 'API.003')['errors'] = ['ERR.03']
        op(doc, 'API.005')['errors'] = ['ERR.02']
        res = results(doc)
        self.assertEqual(res['API.R18'], ['API.003'])
        self.assertEqual(res['API.R19'], ['API.005'])

    def test_r20_an_operation_names_a_scheme_or_a_reason(self):
        doc = good()
        op(doc, 'API.003')['auth'] = []
        op(doc, 'API.005')['auth'] = ['AUTH.09']
        op(doc, 'API.007')['auth'], op(doc, 'API.007')['auth_reason'] = [], 'The plant list is public.'
        op(doc, 'API.007')['errors'] = []
        res = results(doc)
        self.assertEqual(res['API.R20'], ['API.003', 'API.005'])

    def test_r21_a_list_states_its_pagination(self):
        doc = good()
        op(doc, 'API.007')['pagination'] = None
        self.assertEqual(results(doc)['API.R21'], ['API.007'])

    def test_r22_static_depth_is_at_or_under_the_limit(self):
        doc = good()
        doc['max_static_depth'] = 2
        self.assertEqual(results(doc)['API.R22'], ['API.006'])

    def test_r25_the_resource_holds_a_record(self):
        doc = good()
        op(doc, 'API.002')['resource'] = 'CL.09'
        res = results(doc)
        self.assertEqual(res['API.R25'], ['API.002'])
        self.assertIn('API.002', res['API.R35'])

    def test_r26_each_class_with_a_service_flow_is_reached(self):
        doc = good()
        doc['operations'] = [o for o in doc['operations'] if o['id'] != 'API.006']
        self.assertEqual(results(doc)['API.R26'], ['CL.04'])

    def test_r27_r28_an_agent_read_returns_no_direct_personal_data(self):
        doc = good()
        o = op(doc, 'API.005')
        o['responses'][0]['fields'].append({'name': 'email', 'type': 'string', 'format': 'email', 'required': True, 'attribute': 'AT.01.02',
                                            'association': None, 'flow_fields': [], 'transport': None})
        res = results(doc)
        self.assertEqual(res['API.R27'], ['API.005'])
        up = copy.deepcopy(UP)
        up.flows['DE.05']['pii_class'] = 'direct'
        self.assertEqual(API.evaluate(good(), up, API.CheckInputs(openapi=API.openapi_doc(good()), markdown=API.markdown(good()),
                                      built=load(BUILT), tooling=load(TOOLING)))['API.R28'], ['API.005'])

    def test_r29_a_read_carries_no_flow_that_writes(self):
        doc = good()
        op(doc, 'API.003')['trace']['flows'] = ['DE.03', 'DE.01']
        self.assertEqual(results(doc)['API.R29'], ['API.003'])

    def test_r30_a_built_operation_names_a_built_route(self):
        doc = good()
        op(doc, 'API.002').update({'status': 'built', 'built_command': 'customers.create', 'built_at': 'src/api/customers.go:3'})
        self.assertEqual(results(doc)['API.R30'], ['API.002'])
        self.assertIsInstance(results(good(), built=False)['API.R30'], API.NotRun)
        doc = good()
        op(doc, 'API.001').update({'status': 'proposed', 'built_command': None, 'built_at': None})
        self.assertEqual(results(doc, built=False)['API.R30'], [])

    def test_r33_r34_r35_cites_exist_upstream(self):
        doc = good()
        op(doc, 'API.002')['trace']['use_cases'] = ['UC09']
        op(doc, 'API.003')['trace']['flows'] = ['DE.99']
        op(doc, 'API.004')['trace']['functions'] = ['C9.9']
        doc['auth_schemes'][0]['sources'].append({'stage': 'requirements', 'id': 'NFR-99'})
        res = results(doc)
        self.assertEqual(res['API.R33'], ['API.002'])
        self.assertEqual(res['API.R34'], ['API.003'])
        self.assertEqual(res['API.R35'], ['API.004', 'AUTH.01'])

    def test_r32_a_reason_holds_only_when_no_interface_carries_a_flow(self):
        doc = good()
        o = op(doc, 'API.007')
        o['trace']['n2_interfaces'], o['no_interface_reason'] = [], 'A page read.'
        res = results(doc)
        self.assertEqual(res['API.R32'], ['API.007'])

    def test_r36_a_transport_field_needs_a_reason(self):
        doc = good()
        f = next(f for f in op(doc, 'API.001')['request']['fields'] if f['name'] == 'request_id')
        f['transport'] = None
        sch = next(s for s in doc['schemas'] if s['name'] == 'Order')
        sch['fields'][1]['attribute'] = 'AT.07.01'
        self.assertEqual(results(doc)['API.R36'], ['API.001', 'SC.01'])

    def test_r37_each_listed_error_is_used(self):
        doc = good()
        doc['errors'].append({'id': 'ERR.05', 'http_status': 404, 'code': 'not_found', 'meaning': 'No such row.', 'failure_modes': [], 'when': {'path_param': True}})
        self.assertEqual(results(doc)['API.R37'], ['ERR.05'])

    def test_r38_a_write_states_its_idempotency(self):
        doc = good()
        op(doc, 'API.002')['idempotency'] = {'kind': 'none', 'fields': [], 'reason': None}
        op(doc, 'API.004')['idempotency'] = {'kind': 'key', 'fields': [], 'reason': None}
        op(doc, 'API.006')['idempotency'] = {'kind': 'none', 'fields': [], 'reason': 'The provider never sends a result twice.'}
        self.assertEqual(results(doc)['API.R38'], ['API.002', 'API.004'])

    def test_r39_no_two_classes_share_a_resource_word(self):
        doc = good()
        doc['resource_names']['CL.04'] = 'orders'
        self.assertEqual(results(doc)['API.R39'], ['orders: CL.02, CL.04'])

    def test_r40_a_tenant_prefix_names_its_own_class_and_is_skipped_for_the_others(self):
        doc = good()
        doc['paths']['tenant_prefix'] = 'plants/{plant_id}'
        for oid, path in (('API.008', '/v1/plants/{plant_id}/price'), ('API.004', '/v1/plants/{plant_id}/stock-levels'),
                          ('API.002', '/v1/plants/{plant_id}/buyers')):
            op(doc, oid)['path'], op(doc, oid)['path_params'] = path, [{'name': 'plant_id', 'type': 'string'}]
        self.assertEqual(results(doc, openapi=False, markdown=False)['API.R40'], ['API.002'])

    def test_r41_the_markdown_holds_the_ids_of_the_json(self):
        doc = good()
        md = '\n'.join(line for line in API.markdown(doc).splitlines() if not line.startswith('| API.003 |'))
        self.assertEqual(results(doc, markdown=md)['API.R41'], ['API.003 is in the JSON 1 times and in the markdown 0 times'])
        self.assertIsInstance(results(doc, markdown=None)['API.R41'], API.NotRun)

    def test_r24_r42_the_openapi_file_holds_every_operation_and_every_ref_resolves(self):
        doc = good()
        oas = API.openapi_doc(doc)
        del oas['paths']['/v1/plants']['get']
        oas['paths']['/v1/plants']['post']['responses']['200']['content']['application/json']['schema'] = {'$ref': '#/components/schemas/Shrub'}
        res = results(doc, openapi=oas)
        self.assertEqual(res['API.R24'], ['GET /v1/plants is in the JSON 1 times and in the OpenAPI file 0 times'])
        self.assertEqual(res['API.R42'], ['/paths/~1v1~1plants/post/responses/200/content/application~1json/schema: #/components/schemas/Shrub'])
        for rule in ('API.R23', 'API.R24', 'API.R42'):
            self.assertIsInstance(results(doc, openapi=None)[rule], API.NotRun)

    def test_r43_a_value_with_no_source_is_empty_and_marked_estimate(self):
        doc = good()
        op(doc, 'API.003')['transport_sources'] = []
        op(doc, 'API.005')['transport'] = None
        self.assertEqual(results(doc)['API.R43'], ['API.003', 'API.005'])

    def test_r44_a_tooling_cite_names_a_row_of_the_tooling_input(self):
        self.assertIsInstance(results(good(), tooling=False)['API.R44'], API.NotRun)
        doc = good()
        doc['service']['transport']['sources'][1]['id'] = 'TL-9'
        self.assertEqual(results(doc)['API.R44'], ['service'])

    def test_r45_an_auth_scheme_or_error_cites_a_source_or_is_marked_estimate(self):
        doc = good()
        doc['auth_schemes'][1]['sources'] = []
        doc['errors'][0]['failure_modes'] = []
        doc['errors'][1]['failure_modes'], doc['errors'][1]['sources'] = [], [{'stage': 'requirements', 'id': 'NFR-01'}]
        doc['errors'][2]['failure_modes'], doc['errors'][2]['estimate'] = [], ['cite']
        self.assertEqual(results(doc)['API.R45'], ['ERR.01', 'AUTH.02'])
        doc['errors'][3]['sources'] = [{'stage': 'requirements', 'id': 'NFR-99'}]
        self.assertIn('ERR.04', results(doc)['API.R35'])

    def test_the_build_marks_an_uncited_auth_scheme_or_error_estimate(self):
        spec = load(SPEC)
        spec['auth_schemes'][2]['sources'] = []
        spec['errors'][3]['fm_words'] = []
        spec['errors'][2]['sources'] = [{'stage': 'requirements', 'id': 'NFR-01'}]
        doc = API.build_doc(spec, UP, API.BuildOptions(stamp=STAMP))
        self.assertEqual([a['estimate'] for a in doc['auth_schemes']], [[], [], ['cite']])
        self.assertEqual([(e['failure_modes'], e['sources'], e['estimate']) for e in doc['errors']][2:],
                         [(['FM.04'], [{'stage': 'requirements', 'id': 'NFR-01'}], []), ([], [], ['cite'])])
        self.assertEqual(results(doc, built=False)['API.R45'], [])

    def test_a_rule_whose_root_key_is_missing_does_not_run(self):
        doc = good()
        del doc['people']
        del doc['resource_names']
        del doc['max_static_depth']
        res = results(doc, openapi=False, markdown=False)
        for rule in ('API.R4', 'API.R7', 'API.R26', 'API.R39', 'API.R40', 'API.R22'):
            with self.subTest(rule=rule):
                self.assertIsInstance(res[rule], API.NotRun)
        up = copy.deepcopy(UP)
        up.use_cases = {}
        res = API.evaluate(good(), up, API.CheckInputs(built=load(BUILT), tooling=load(TOOLING)))
        self.assertIsInstance(res['API.R4'], API.NotRun)
        self.assertIsInstance(res['API.R5'], API.NotRun)

    def test_s1_names_the_record_or_the_root(self):
        doc = good()
        del op(doc, 'API.002')['version']
        del doc['max_static_depth']
        res = results(doc)
        self.assertEqual(res['API.S1'], ["API.002: 'version' is a required property"])
        self.assertEqual(res['API.S1.root'], ["/: 'max_static_depth' is a required property"])

    def test_a_record_with_no_id_is_named_by_its_place_in_the_file(self):
        doc = good()
        doc['exclusions'].append({'flow': 'DE.03', 'class': 'read', 'reason': 'It names no class.'})
        self.assertEqual(results(doc)['API.R7'], ['exclusions/1'])

    def test_r36_r27_a_body_in_another_shape_cannot_be_read_and_fails(self):
        doc = good()
        op(doc, 'API.002')['request'] = {'type': 'object', 'properties': {'name': {'x-source': ['DE.02#name']}}, 'required': []}
        op(doc, 'API.005')['responses'] = [{'status': 200, 'schema': {'$ref': '#/components/schemas/StockLevel'}}]
        res = results(doc, openapi=False, markdown=False)
        self.assertEqual(res['API.R36'], ['API.002', 'API.005'])
        self.assertEqual(res['API.R27'], ['API.005'])

    def test_a_rule_that_cannot_read_a_record_fails_itself_and_the_others_run(self):
        doc = good()
        op(doc, 'API.003')['trace'] = 'none'
        res = results(doc)
        self.assertTrue(res['API.R1'])
        self.assertEqual(res['API.R39'], [])


class Negatives(unittest.TestCase):
    """Each hand-made patch of fixtures/negative names one rule. The check must fail it."""

    def run_patch(self, name):
        p = load(NEGATIVE / name)
        doc = good()
        if p['target'] == 'stage':
            doc = patch(doc, p['ops'])
            return p, results(doc)
        return p, results(doc, openapi=patch(API.openapi_doc(doc), p['ops']))

    def test_each_negative_fails_its_named_rule_on_its_named_record(self):
        names = sorted(x.name for x in NEGATIVE.glob('*.json'))
        self.assertEqual(names, ['empty-response-schema.json', 'interface-no-operation.json', 'no-interface-no-reason.json',
                                 'openapi-refused.json', 'two-resource-words.json', 'unknown-attribute.json', 'unknown-error.json'])
        for name in names:
            with self.subTest(name=name):
                p, res = self.run_patch(name)
                self.assertEqual(res[p['_rule']], p['_evidence'])


class UseCaseCitationFitness(unittest.TestCase):
    def _model_upstream_dir(self, tmp):
        uc_dir = Path(tmp) / 'use-cases'
        uc_dir.mkdir()
        model = {
            'actors': [{'id': 'actor1', 'name': 'Buyer', 'kind': 'human'}],
            'use_cases': [{'id': str(n), 'actor': 'actor1', 'goal': f'use case {n}'} for n in range(1, 5)],
            'includes': [{'id': 'I1', 'name': 'Validate order', 'included_by': ['1']}],
            'extends': [{'id': 'E1', 'condition': 'Out of stock', 'extends': ['1']}],
        }
        (uc_dir / 'use-case-model.json').write_text(json.dumps(model))
        return uc_dir

    def test_uc_key_maps_six_base_spellings_and_rejects_non_base_tokens(self):
        want = API.UcRef('uc', 1)
        for spelling in ('1', 'uc-01', 'UC01', 'UC1', 'UC-1', 'uc01'):
            with self.subTest(spelling=spelling):
                self.assertEqual(API.uc_key(spelling), want)
        for bad in ('I1', 'E1', 'actor1', 'sender', 'a-sender'):
            with self.subTest(bad=bad):
                self.assertIsNone(API.uc_key(bad))

    def test_r33_accepts_six_base_spellings_and_rejects_non_base_from_use_case_model(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            paths = upstream_paths()
            paths['use-cases'] = str(self._model_upstream_dir(tmp))
            up = API.Upstream.from_copies(paths)
            for spelling in ('1', 'uc-01', 'UC01', 'UC1', 'UC-1', 'uc01'):
                doc = good()
                op(doc, 'API.001')['trace']['use_cases'] = [spelling]
                self.assertEqual(API.evaluate(doc, up, API.CheckInputs(rules=('API.R33',)))['API.R33'], [], spelling)
            for bad in ('I1', 'E1', 'actor1'):
                doc = good()
                op(doc, 'API.001')['trace']['use_cases'] = [bad]
                self.assertEqual(API.evaluate(doc, up, API.CheckInputs(rules=('API.R33',)))['API.R33'], ['API.001'], bad)


if __name__ == '__main__':
    unittest.main()
