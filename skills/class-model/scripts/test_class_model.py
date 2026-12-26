#!/usr/bin/env python3
"""Tests of the class model build and of each check rule, on the hand-made bike shop fixture.

Run: python3 -m pytest test_class_model.py -q
"""
import copy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import class_model as CM  # noqa: E402

SHOP = HERE / 'fixtures' / 'shop'
STAGES = ('data-flows', 'decomposition', 'ffbd', 'use-cases', 'use-case-behavior')


def read(path):
    return json.loads(Path(path).read_text())


def upstream_docs():
    """{stage: {file name: document}} of the five shop copies."""
    return {s: {p.name: read(p) for p in sorted((SHOP / 'upstream' / s).glob('*.json'))} for s in STAGES}


def shop(docs=None, inventory=True):
    return CM.Upstream(docs or upstream_docs()), (CM.Inventory(read(SHOP / 'built-inventory-shop.json')) if inventory else None)


def spec():
    return read(SHOP / 'class-model-spec-shop.json')


def built(spec_doc=None, docs=None, inventory=True):
    up, inv = shop(docs, inventory)
    return CM.derive(spec_doc or spec(), up, CM.BuildOptions(inv=inv, stamp='20261117T000000Z'))


def klass(model, cid):
    return next(c for c in model['classes'] if c['id'] == cid)


def results(model, docs=None, **extra):
    inventory = extra.pop('inventory', True)
    up, inv = shop(docs, inventory)
    return CM.evaluate(model, up, CM.CheckInputs(inv=inv, **extra))


def failing(model, rule, **extra):
    """The evidence texts of one rule. A rule that did not run raises."""
    docs = extra.pop('docs', None)
    out = results(model, docs, **extra)[rule]
    if isinstance(out, CM.NotRun):
        raise AssertionError(f'{rule} did not run: {out.reason}')
    return [text for _, text in out]


class Build(unittest.TestCase):
    def test_the_shop_spec_builds_the_counted_model(self):
        m = built()
        self.assertEqual(m['_schema'], 'prd.class-model.v1')
        self.assertEqual([c['id'] for c in m['classes']], ['CL.01', 'CL.02', 'CL.03', 'CL.04', 'CL.05'])
        self.assertEqual(sum(len(c['attributes']) for c in m['classes']), 13)
        self.assertEqual(sum(len(c['operations']) for c in m['classes']), 4)
        self.assertEqual([a['id'] for a in m['associations']], ['AS.01', 'AS.02', 'AS.03', 'AS.04', 'AS.05'])
        self.assertEqual([e['id'] for e in m['enums']], ['EN.invoice_state', 'EN.message_kind'])
        self.assertEqual([v['id'] for v in m['value_objects']], ['VO.01', 'VO.02', 'VO.03'])
        self.assertEqual([w['id'] for w in m['vocabulary']], ['WD.01'])
        self.assertEqual([r['id'] for r in m['naming_rules']], ['NR.01', 'NR.02'])

    def test_the_stored_fixture_model_is_what_the_build_writes(self):
        stored = read(SHOP / 'class-model-v1-shop.json')
        self.assertEqual(stored, built())

    def test_every_upstream_copy_is_pinned_by_the_contract_hash(self):
        m, docs = built(), upstream_docs()
        for stage in STAGES:
            self.assertEqual(m['upstream'][stage], CM.SC.sha256_canonical(docs[stage]))
        self.assertEqual(m['spec_sha256'], CM.SC.sha256_canonical(spec()))

    def test_attributes_cite_the_writer_flows_that_carry_them(self):
        booking = klass(built(), 'CL.02')
        self.assertEqual([(a['id'], a['name'], a['de_ids']) for a in booking['attributes']],
                         [('AT.02.01', 'bike_model', ['DE.01']), ('AT.02.02', 'wanted_on', ['DE.01']), ('AT.02.03', 'problem', ['DE.01'])])

    def test_a_pii_class_with_no_source_stays_empty_and_is_marked_estimate(self):
        m = built()
        state = klass(m, 'CL.04')['attributes'][3]
        self.assertEqual((state['name'], state['pii_class'], state['estimate']), ('state', None, ['pii_class']))
        self.assertEqual(klass(m, 'CL.02')['attributes'][0]['pii_class'], 'none')  # from the flow
        self.assertEqual(klass(m, 'CL.01')['attributes'][0]['pii_class'], 'direct')  # from the spec

    def test_one_owner_class_holds_the_operation_of_each_function(self):
        m = built()
        ops = {(c['id'], o['function']) for c in m['classes'] for o in c['operations']}
        self.assertEqual(ops, {('CL.02', 'C1.1'), ('CL.03', 'C1.3'), ('CL.04', 'C1.4'), ('CL.05', 'C1.5')})
        book = klass(m, 'CL.02')['operations'][0]
        self.assertEqual((book['id'], book['name'], book['function_name'], book['writes']),
                         ('OP.02.01', 'Book the repair', 'Take the booking', ['DE.01']))
        self.assertEqual(book['other_classes'], [{'class': 'CL.01', 'writes': ['DE.02']}, {'class': 'CL.05', 'writes': ['DE.12']}])

    def test_pre_and_postconditions_come_from_the_use_case_behavior(self):
        send = klass(built(), 'CL.05')['operations'][0]
        self.assertEqual(send['use_cases'], ['UC02', 'UC03'])
        self.assertEqual((send['behavior'], send['precondition'], send['postcondition'], send['estimate']),
                         ('b-uc02', 'The bike of a booking is in the shop.', 'The repair work is recorded and the customer is told.', []))

    def test_behaviors_at_ucbds_of_the_activity_diagram_file_give_the_same_conditions(self):
        docs = upstream_docs()
        rows = docs['use-case-behavior']['use-case-behaviors-shop.json']['records']
        docs['use-case-behavior'] = {'use-case-behaviors-shop.json': {'ucbds': [{k: v for k, v in b.items() if k != 'id'} for b in rows]}}
        send = klass(built(docs=docs), 'CL.05')['operations'][0]
        self.assertEqual((send['behavior'], send['precondition'], send['postcondition'], send['estimate']),
                         ('UC02', 'The bike of a booking is in the shop.', 'The repair work is recorded and the customer is told.', []))

    def test_a_ref_field_becomes_an_association_with_a_role_and_its_flow(self):
        a = built()['associations'][1]
        self.assertEqual((a['from'], a['to'], a['from_mult'], a['to_mult'], a['roles'], a['flows'], a['use_cases']),
                         ('CL.03', 'CL.02', '*', '1', ['booking'], ['DE.04#booking_ref'], ['UC02']))

    def test_a_derived_enum_lists_the_content_kinds_and_their_flows(self):
        e = built()['enums'][1]
        self.assertEqual((e['owner'], e['values'], e['flows']),
                         ('CL.05', ['booking_confirmation', 'payment_reminder', 'pickup_notice'], ['DE.09', 'DE.10', 'DE.12']))
        self.assertEqual([k['kind'] for k in klass(built(), 'CL.05')['content_kinds']], ['pickup_notice', 'payment_reminder', 'booking_confirmation'])

    def test_status_follows_the_built_inventory(self):
        m = built()
        self.assertEqual([klass(m, c)['status'] for c in ('CL.01', 'CL.02', 'CL.04', 'CL.05')], ['built', 'proposed', 'partly built', 'built'])

    def test_without_the_built_inventory_no_class_is_built(self):
        s = spec()
        for c in s['classes']:
            c['built'] = []
            for a in c['attrs']:
                a.pop('built', None)
        for e in s['enums']:
            e.pop('built_column', None)
        m = built(s, inventory=False)
        self.assertEqual({c['status'] for c in m['classes']}, {'proposed'})
        self.assertIsNone(m['built_inventory'])

    def test_a_built_cite_without_the_inventory_writes_nothing(self):
        with self.assertRaises(CM.BuildError) as e:
            built(inventory=False)
        self.assertEqual(e.exception.rule, 'CM.R28')

    def test_a_built_column_the_inventory_lacks_writes_nothing(self):
        s = spec()
        s['classes'][3]['attrs'][3]['built'] = 'invoices.total'
        with self.assertRaises(CM.BuildError) as e:
            built(s)
        self.assertEqual(e.exception.rule, 'CM.R28')

    def test_an_operation_on_a_function_that_does_not_exist_writes_nothing(self):
        s = spec()
        s['operations']['C9.9'] = {'owner': 'CL.02', 'name': 'Do a thing'}
        with self.assertRaises(CM.BuildError) as e:
            built(s)
        self.assertEqual(e.exception.rule, 'CM.R14')

    def test_an_owner_that_writes_none_of_the_function_flows_writes_nothing(self):
        s = spec()
        s['operations']['C1.3']['owner'] = 'CL.01'
        with self.assertRaises(CM.BuildError) as e:
            built(s)
        self.assertEqual(e.exception.rule, 'CM.R15')

    def test_a_take_of_a_flow_that_does_not_write_the_record_writes_nothing(self):
        s = spec()
        s['classes'][1]['takes'] = {'bookings': ['DE.04']}
        with self.assertRaises(CM.BuildError) as e:
            built(s)
        self.assertEqual(e.exception.rule, 'CM.R6')

    def test_a_use_case_number_with_no_upstream_use_case_is_not_given_an_id(self):
        docs = upstream_docs()
        entry = docs['data-flows']['data-flows-v1-shop.json']['entries'][2]
        entry['notes'] = entry['notes'].replace('[2]', '[9]')
        m = built(docs=docs)
        self.assertIn('9', klass(m, 'CL.02')['use_cases'])
        self.assertNotIn('UC09', json.dumps(m))


class NamingRules(unittest.TestCase):
    """The naming rules of the spec land in the model, each with an ID and a cite field or the Estimate mark."""

    def test_the_naming_rules_of_the_spec_are_carried_with_an_id_and_a_cite_or_the_estimate_mark(self):
        rules = built()['naming_rules']
        self.assertEqual(rules, [
            {'id': 'NR.01', 'rule': 'A money attribute sits beside a currency attribute in the same class.', 'flows': ['DE.06'],
             'use_cases': [], 'built_columns': [], 'source': None, 'estimate': []},
            {'id': 'NR.02', 'rule': 'An association role names the other end. It never ends in _ref or _id.', 'flows': [],
             'use_cases': [], 'built_columns': [], 'source': None, 'estimate': ['cite']}])

    def test_a_spec_with_no_naming_rules_gives_an_empty_list_and_none_is_invented(self):
        s = spec()
        s.pop('naming_rules')
        self.assertEqual(built(s)['naming_rules'], [])

    def test_a_naming_rule_that_cites_built_code_the_inventory_lacks_writes_nothing(self):
        s = spec()
        s['naming_rules'][0] = {'rule': 'Amounts are minor units.', 'built_columns': ['invoices.total']}
        with self.assertRaises(CM.BuildError) as e:
            built(s)
        self.assertEqual(e.exception.rule, 'CM.R28')

    def test_r1_a_naming_rule_with_no_cite_needs_the_estimate_mark_and_an_estimate_holds_no_cite(self):
        def change(m):
            m['naming_rules'][0]['estimate'] = ['cite']
            m['naming_rules'][1]['estimate'] = []
        self.assertEqual(failing(mutate(change), 'CM.R1'),
                         ['NR.01 is marked Estimate and holds a cite', 'NR.02 cites no flow, use case or built column and is not marked Estimate'])

    def test_r2_r3_and_r28_resolve_the_cites_of_a_naming_rule(self):
        m = mutate(lambda m: m['naming_rules'][0].update(flows=['DE.99'], use_cases=['UC09'], built_columns=['invoices.total']))
        self.assertEqual(failing(m, 'CM.R2'), ['NR.01 cites DE.99, which the data flows lack'])
        self.assertEqual(failing(m, 'CM.R3'), ['NR.01 cites use case UC09, which the use cases lack'])
        self.assertEqual(failing(m, 'CM.R28'), ['NR.01 cites built column invoices.total, which the inventory lacks'])

    def test_r21_counts_naming_rule_ids(self):
        m = mutate(lambda m: m['naming_rules'][1].update(id='NR.01'))
        self.assertEqual(failing(m, 'CM.R21'), ['NR.01 is used 2 times'])

    def test_the_markdown_lists_each_naming_rule(self):
        text = CM.render_markdown(built())
        self.assertIn('| NR.01 | A money attribute sits beside a currency attribute in the same class. | DE.06 |', text)
        self.assertIn('| NR.02 | An association role names the other end. It never ends in _ref or _id. | Estimate |', text)


class GoodFixture(unittest.TestCase):
    def test_every_rule_passes_except_the_export_rules_that_need_their_files(self):
        out = results(built())
        bad = {k: v for k, v in out.items() if not isinstance(v, CM.NotRun) and v}
        self.assertEqual(bad, {})
        self.assertEqual(sorted(k for k, v in out.items() if isinstance(v, CM.NotRun)), ['CM.R32', 'CM.R33'])

    def test_the_rule_list_is_the_documented_one(self):
        self.assertEqual(list(results(built())), [f'CM.R{n}' for n in range(1, 34)])


def mutate(change, model=None):
    m = copy.deepcopy(model or built())
    change(m)
    return m


class Rules(unittest.TestCase):
    def test_r1_a_record_with_no_upstream_cite_fails(self):
        def drop(m):
            a = klass(m, 'CL.02')['attributes'][0]
            a['de_ids'], a['source'] = [], 'the owner said so'
            m['associations'][0].update(flows=[], use_cases=[])
        self.assertEqual(failing(mutate(drop), 'CM.R1'), ['AT.02.01 cites no flow and no built column', 'AS.01 cites no flow, built column or use case'])

    def test_r2_a_cited_flow_must_exist(self):
        m = mutate(lambda m: klass(m, 'CL.02')['attributes'][0]['de_ids'].append('DE.99'))
        self.assertEqual(failing(m, 'CM.R2'), ['AT.02.01 cites DE.99, which the data flows lack'])
        m = mutate(lambda m: m['associations'][0]['flows'].append('DE.01#nope'))
        self.assertEqual(failing(m, 'CM.R2'), ['AS.01 cites DE.01#nope, a field DE.01 lacks'])

    def test_r3_a_cited_use_case_must_exist(self):
        m = mutate(lambda m: klass(m, 'CL.02')['use_cases'].append('UC09'))
        self.assertEqual(failing(m, 'CM.R3'), ['CL.02 cites use case UC09, which the use cases lack'])

    def test_r3_judges_a_use_case_cited_as_a_number(self):
        m = mutate(lambda m: m['associations'][0].update(use_cases=[1, 9]))
        self.assertEqual(failing(m, 'CM.R3'), ['AS.01 cites use case 9, which the use cases lack'])

    def test_r3_does_not_run_when_the_use_case_copy_names_no_use_case(self):
        docs = upstream_docs()
        docs['use-cases']['stage-files.json']['records'] = []
        out = results(built(), docs)
        self.assertIsInstance(out['CM.R3'], CM.NotRun)

    def test_r4_a_class_cites_a_use_case(self):
        self.assertEqual(failing(mutate(lambda m: klass(m, 'CL.03').update(use_cases=[])), 'CM.R4'), ['CL.03 cites no use case'])

    def test_r5_a_class_holds_a_data_flow_record(self):
        self.assertEqual(failing(mutate(lambda m: klass(m, 'CL.03').update(records=[])), 'CM.R5'), ['CL.03 holds no data flow record'])

    def test_r6_a_class_takes_only_flows_of_its_records(self):
        m = mutate(lambda m: klass(m, 'CL.02')['flows']['writes'].append('DE.04'))
        self.assertEqual(failing(m, 'CM.R6'), ['CL.02 takes writer flow DE.04, which writes none of its records'])

    def test_r7_every_writer_and_reader_flow_of_a_record_is_taken(self):
        m = mutate(lambda m: klass(m, 'CL.05')['flows'].update(writes=['DE.09'], reads=[]))
        self.assertEqual(failing(m, 'CM.R7'), ['writer flow DE.10 of record messages is taken by no class',
                                               'writer flow DE.12 of record messages is taken by no class',
                                               'reader flow DE.11 of record messages is taken by no class'])

    def test_r8_every_record_of_the_data_flows_belongs_to_a_class(self):
        m = mutate(lambda m: klass(m, 'CL.03').update(records=[]))
        self.assertEqual(failing(m, 'CM.R8'), ['record repairs belongs to no class'])

    def test_r9_and_r10_a_class_with_records_has_a_writer_and_a_reader(self):
        m = mutate(lambda m: klass(m, 'CL.03')['flows'].update(writes=[], reads=[]))
        self.assertEqual(failing(m, 'CM.R9'), ['CL.03 has no writer flow'])
        self.assertEqual(failing(m, 'CM.R10'), ['CL.03 has no reader flow'])
        m = mutate(lambda m: klass(m, 'CL.03').update(kind='reference'), m)
        self.assertEqual(failing(m, 'CM.R9'), [])

    def test_r11_association_ends_are_classes_and_multiplicities_parse(self):
        m = mutate(lambda m: m['associations'][0].update(to='CL.99', from_mult='many'))
        self.assertEqual(failing(m, 'CM.R11'), ['AS.01 end CL.99 is no class', 'AS.01 multiplicity many does not parse'])

    def test_r12_two_associations_that_are_inverses_fail_unless_a_reason_is_given(self):
        back = {'id': 'AS.06', 'from': 'CL.01', 'to': 'CL.02', 'from_mult': '1', 'to_mult': '*', 'kind': 'association',
                'roles': ['bookings'], 'flows': ['DE.01#customer_ref'], 'built_columns': [], 'use_cases': ['UC01'],
                'source': None, 'distinct_reason': None}
        m = mutate(lambda m: m['associations'].append(back))
        self.assertEqual(failing(m, 'CM.R12'), ['AS.06 links CL.01 and CL.02, the inverse of AS.01'])
        m = mutate(lambda m: m['associations'][-1].update(distinct_reason='a customer also holds a favourite booking'), m)
        self.assertEqual(failing(m, 'CM.R12'), [])

    def test_r13_enums_are_used_named_and_have_values(self):
        def change(m):
            m['enums'].append({'id': 'EN.spare', 'owner': 'CL.04', 'values': [], 'flows': [], 'built_column': None, 'source': None})
            klass(m, 'CL.02')['attributes'][0]['domain_type'] = 'Enum:EN.nope'
        self.assertEqual(failing(mutate(change), 'CM.R13'),
                         ['AT.02.01 names enum EN.nope, which the model lacks', 'EN.spare is used by no attribute', 'EN.spare has no values'])

    def test_r14_an_operation_cites_a_function_that_exists_upstream(self):
        m = mutate(lambda m: klass(m, 'CL.03')['operations'][0].update(function='C9.9'))
        self.assertEqual(failing(m, 'CM.R14'), ['OP.03.01 cites function C9.9, which the decomposition and the FFBD lack'])
        m = mutate(lambda m: klass(m, 'CL.03')['operations'][0].update(function='F.1.3'))
        self.assertEqual(failing(m, 'CM.R14'), [])

    def test_r15_one_owner_class_per_function_and_the_owner_holds_the_write(self):
        def copy_onto_customer(m):
            op = copy.deepcopy(klass(m, 'CL.02')['operations'][0])
            klass(m, 'CL.01')['operations'].append({**op, 'id': 'OP.01.01', 'writes': ['DE.02']})
        self.assertEqual(failing(mutate(copy_onto_customer), 'CM.R15'),
                         ['OP.01.01 is one of 2 operations of function C1.1, on CL.01, CL.02',
                          'OP.02.01 is one of 2 operations of function C1.1, on CL.01, CL.02'])
        m = mutate(lambda m: klass(m, 'CL.03')['operations'][0].update(writes=['DE.06']))
        self.assertEqual(failing(m, 'CM.R15'), ['OP.03.01 writes DE.06, which its class does not take',
                                                'OP.03.01 writes DE.06, which function C1.3 does not hold'])
        m = mutate(lambda m: klass(m, 'CL.03')['operations'][0].update(writes=[]))
        self.assertEqual(failing(m, 'CM.R15'), ['OP.03.01 writes no flow of its class'])

    def test_r16_every_function_that_writes_a_record_has_an_operation(self):
        m = mutate(lambda m: klass(m, 'CL.04').update(operations=[]))
        self.assertEqual(failing(m, 'CM.R16'), ['function C1.4 writes a record and has no operation'])

    def test_r17_every_writer_flow_of_a_class_has_a_decomposition_function(self):
        docs = upstream_docs()
        docs['decomposition']['decomposition-functions-v1-shop.json']['functions'][3]['flows'] = ['DE.07']
        self.assertEqual(failing(built(), 'CM.R17', docs=docs), ['CL.04 writer flow DE.06 has no decomposition function'])

    def test_r18_an_operation_has_conditions_from_a_behavior_that_exists(self):
        m = mutate(lambda m: klass(m, 'CL.03')['operations'][0].update(behavior='b-uc99', precondition=None))
        self.assertEqual(failing(m, 'CM.R18'), ['OP.03.01 cites behavior b-uc99, which the use case behaviors lack',
                                                'OP.03.01 has no precondition'])

    def test_r19_a_domain_type_is_listed_or_names_an_enum_or_a_value_object(self):
        m = mutate(lambda m: klass(m, 'CL.03')['attributes'][0].update(domain_type='Gizmo'))
        self.assertEqual(failing(m, 'CM.R19'), ['AT.03.01 domain type Gizmo is not a domain type of the model'])
        out = results(mutate(lambda m: m.pop('domain_types')))
        self.assertIsInstance(out['CM.R19'], CM.NotRun)

    def test_r20_no_attribute_has_an_sql_type(self):
        def types(*names):
            def change(m):
                for a, t in zip(klass(m, 'CL.02')['attributes'], names):
                    a['domain_type'] = t
            return mutate(change)
        self.assertEqual(failing(types('varchar(255)', 'TIMESTAMPTZ', 'text[]'), 'CM.R20'),
                         ['AT.02.01 domain type varchar(255) is an SQL type', 'AT.02.02 domain type TIMESTAMPTZ is an SQL type',
                          'AT.02.03 domain type text[] is an SQL type'])
        self.assertEqual(failing(types('Text', 'Integer', 'Date'), 'CM.R20'), [])

    def test_r21_ids_are_unique(self):
        m = mutate(lambda m: klass(m, 'CL.02')['attributes'][1].update(id='AT.02.01'))
        self.assertEqual(failing(m, 'CM.R21'), ['AT.02.01 is used 2 times'])

    def test_r22_names_definitions_words_and_operation_names_are_unique(self):
        def change(m):
            klass(m, 'CL.03')['definition'] = klass(m, 'CL.02')['definition']
            klass(m, 'CL.04')['name'] = 'booking'
            m['vocabulary'][0]['word'] = 'Repair'
            ops = klass(m, 'CL.05')['operations']
            ops.append({**copy.deepcopy(ops[0]), 'id': 'OP.05.02', 'function': 'C1.2'})
        self.assertEqual(failing(mutate(change), 'CM.R22'),
                         ['CL.03 has the definition of CL.02', 'CL.04 has the name of CL.02', 'WD.01 word Repair is also a class name',
                          'CL.05 has 2 operations named Send a customer message'])

    def test_r23_one_rule_text_on_at_most_two_attributes(self):
        def rule(n):
            def change(m):
                for a in klass(m, 'CL.02')['attributes'][:n]:
                    a['rule'] = 'Never blank.'
            return mutate(change)
        self.assertEqual(failing(rule(2), 'CM.R23'), [])
        self.assertEqual(failing(rule(3), 'CM.R23'), ['rule text on 3 attributes: Never blank.'])

    def test_r24_a_pii_mark_matches_the_flows_and_an_empty_one_is_an_estimate(self):
        def change(m):
            klass(m, 'CL.02')['attributes'][0]['pii_class'] = 'direct'
            klass(m, 'CL.04')['attributes'][3]['estimate'] = []
        self.assertEqual(failing(mutate(change), 'CM.R24'),
                         ['AT.02.01 is marked direct, and every flow that carries it says none', 'AT.04.04 has no pii class and is not marked Estimate'])

    def test_r25_personal_data_reaches_a_class_with_a_pii_attribute(self):
        def change(m):
            for a in klass(m, 'CL.01')['attributes']:
                a['pii_class'] = 'none'
        self.assertEqual(failing(mutate(change), 'CM.R25'), ['DE.02 is direct, and no class it writes or refers to holds a PII attribute'])

    def test_r26_a_class_has_an_association_or_a_flow(self):
        lone = {**copy.deepcopy(klass(built(), 'CL.03')), 'id': 'CL.06', 'name': 'Spare', 'definition': 'A spare part.',
                'records': [], 'flows': {'writes': [], 'reads': []}, 'attributes': [], 'operations': [], 'functions': []}
        self.assertEqual(failing(mutate(lambda m: m['classes'].append(lone)), 'CM.R26'), ['CL.06 has no association and no flow'])

    def test_r27_a_value_object_has_designed_fields(self):
        m = mutate(lambda m: m['value_objects'][0].update(fields=[], open='Its fields are not designed yet.'))
        self.assertEqual(failing(m, 'CM.R27'), ['VO.01 pickup_notice content has no designed fields'])

    def test_r28_built_cites_exist_in_the_inventory_and_need_it(self):
        m = mutate(lambda m: klass(m, 'CL.04')['attributes'][3].update(built_column='invoices.total'))
        self.assertEqual(failing(m, 'CM.R28'), ['AT.04.04 cites built column invoices.total, which the inventory lacks'])
        self.assertIsInstance(results(built(), inventory=False)['CM.R28'], CM.NotRun)

    def test_r29_a_kind_that_selects_more_content_shapes_than_the_limit_fails(self):
        def kinds(n):
            def change(m):
                c = klass(m, 'CL.05')
                c['content_kinds'] = [{**c['content_kinds'][0], 'kind': f'kind_{i}'} for i in range(n)]
            return mutate(change)
        self.assertEqual(failing(kinds(CM.KIND_SHAPE_LIMIT), 'CM.R29'), [])
        self.assertEqual(failing(kinds(CM.KIND_SHAPE_LIMIT + 1), 'CM.R29'),
                         [f'CL.05 kind selects {CM.KIND_SHAPE_LIMIT + 1} content shapes, above the limit of {CM.KIND_SHAPE_LIMIT}'])

    def test_r30_operations_that_write_attribute_sets_sharing_no_attribute_fail(self):
        def split(m):
            c = klass(m, 'CL.04')
            c['attributes'] = c['attributes'][:3]
            c['attributes'][2]['de_ids'] = ['DE.07']
            c['flows']['writes'] = ['DE.06', 'DE.07']
            c['operations'].append({**copy.deepcopy(c['operations'][0]), 'id': 'OP.04.02', 'name': 'Show the invoice',
                                    'function': 'C1.2', 'writes': ['DE.07']})
        self.assertEqual(failing(mutate(split), 'CM.R30'),
                         ['CL.04 operations write 2 attribute sets that share no attribute: OP.04.01 AT.04.01 AT.04.02, OP.04.02 AT.04.03'])
        # The measure applies only where every attribute has a flow ID. Invoice state has none.
        self.assertEqual(failing(mutate(lambda m: klass(m, 'CL.04')['operations'].append(
            {**copy.deepcopy(klass(m, 'CL.04')['operations'][0]), 'id': 'OP.04.02', 'name': 'Other', 'writes': []})), 'CM.R30'), [])

    def test_r31_text_that_names_a_fixed_set_fails_with_its_enum(self):
        m = mutate(lambda m: klass(m, 'CL.04')['attributes'][3].update(domain_type='Text'))
        self.assertEqual(failing(m, 'CM.R31'), ["AT.04.04 state is Text, and should be Enum:EN.invoice_state",
                                                "AT.04.04 state is Text, and its built column invoices.state holds a fixed set: open, paid"])

    def test_r32_the_markdown_holds_the_ids_of_the_json(self):
        m = built()
        text = CM.render_markdown(m)
        self.assertEqual(failing(m, 'CM.R32', markdown=text), [])
        cut = '\n'.join(line for line in text.splitlines() if not line.startswith('| AT.03.02 |'))
        self.assertEqual(failing(m, 'CM.R32', markdown=cut), ['AT.03.02 is in the JSON 1 times and in the markdown 0 times'])

    def test_r33_the_drawing_holds_the_ids_of_the_json_and_its_hash(self):
        m = built()
        scene = {'source_sha256': 'abc', 'pages': [{'nodes': [
            {'kind': 'class', 'content': {'label': f"{c['id']} {c['name']}",
                                          'classAttributes': [f"+{a['id']} {a['name']}: {a['domain_type']}" for a in c['attributes']],
                                          'classMethods': [f"+{o['id']} {o['name']}(): {o['function']}" for o in c['operations']]}}
            for c in m['classes']],
            'connectors': [{'labels': [{'text': f"{a['id']} {a['roles'][0]}"}]} for a in m['associations']]}]}
        self.assertEqual(failing(m, 'CM.R33', drawing=scene, copy_hash='abc'), [])
        scene['pages'][0]['connectors'].pop()
        self.assertEqual(failing(m, 'CM.R33', drawing=scene, copy_hash='xyz'),
                         ['the drawing source_sha256 abc is not the copy hash xyz', 'AS.05 is in the JSON 1 times and in the drawing 0 times'])


class Robust(unittest.TestCase):
    def test_a_rule_that_cannot_read_a_record_fails_itself_and_the_others_run(self):
        m = mutate(lambda m: klass(m, 'CL.02').update(attributes='not a list'))
        out = results(m)
        self.assertFalse(isinstance(out['CM.R20'], CM.NotRun))
        self.assertTrue(out['CM.R20'])
        self.assertEqual(out['CM.R14'], [])


class UseCaseCitationFitness(unittest.TestCase):
    def _model_upstream_dir(self, tmp):
        uc_dir = Path(tmp) / 'use-cases'
        uc_dir.mkdir()
        model = {
            'actors': [{'id': 'actor1', 'name': 'Customer', 'kind': 'human'}],
            'use_cases': [
                {'id': '1', 'actor': 'actor1', 'goal': 'book a repair'},
                {'id': '2', 'actor': 'actor1', 'goal': 'record work'},
                {'id': '3', 'actor': 'actor1', 'goal': 'pay invoice'},
            ],
            'includes': [{'id': 'I1', 'name': 'Check slot', 'included_by': ['1']}],
            'extends': [{'id': 'E1', 'condition': 'Declined', 'extends': ['1']}],
        }
        (uc_dir / 'use-case-model.json').write_text(json.dumps(model))
        return uc_dir

    def test_uc_key_maps_six_base_spellings_and_rejects_non_base_tokens(self):
        want = CM.UcRef('uc', 1)
        for spelling in ('1', 'uc-01', 'UC01', 'UC1', 'UC-1', 'uc01'):
            with self.subTest(spelling=spelling):
                self.assertEqual(CM.uc_key(spelling), want)
        for bad in ('I1', 'E1', 'actor1', 'sender', 'a-sender'):
            with self.subTest(bad=bad):
                self.assertIsNone(CM.uc_key(bad))

    def test_r3_accepts_six_base_spellings_and_rejects_non_base_from_use_case_model(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            paths = {s: str(SHOP / 'upstream' / s) for s in STAGES}
            paths['use-cases'] = str(self._model_upstream_dir(tmp))
            up = CM.Upstream.from_copies(paths)
            inv = CM.Inventory(read(SHOP / 'built-inventory-shop.json'))
            for spelling in ('1', 'uc-01', 'UC01', 'UC1', 'UC-1', 'uc01'):
                m = mutate(lambda d, s=spelling: klass(d, 'CL.01').update(use_cases=[s]))
                self.assertEqual(CM.evaluate(m, up, inv)['CM.R3'], [], spelling)
            for bad in ('I1', 'E1', 'actor1'):
                m = mutate(lambda d, b=bad: klass(d, 'CL.01').update(use_cases=[b]))
                out = [t for _, t in CM.evaluate(m, up, inv)['CM.R3']]
                self.assertEqual(out, [f'CL.01 cites use case {bad}, which the use cases lack'])


if __name__ == '__main__':
    unittest.main()
