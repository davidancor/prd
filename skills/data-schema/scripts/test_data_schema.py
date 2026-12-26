#!/usr/bin/env python3
"""Tests of the data schema build and of each check rule, on the hand-made bike shop fixture.

Run: python3 -m pytest test_data_schema.py -q
"""
import copy
import json
import os
from pathlib import Path
import shutil
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import data_schema as DS  # noqa: E402

SHOP = HERE / 'fixtures' / 'shop'
STAGES = ('class-model', 'requirements', 'fmea', 'decision-network', 'form-function')
NPX = shutil.which('npx')


def read(path):
    return json.loads(Path(path).read_text())


def upstream_docs():
    return {s: {p.name: read(p) for p in sorted((SHOP / 'upstream' / s).glob('*.json'))} for s in STAGES}


def spec():
    return read(SHOP / 'data-schema-spec-shop.json')


def inputs(docs=None, inventory=True):
    up = DS.Upstream(docs or upstream_docs())
    inv = DS.Inventory(read(SHOP / 'built-inventory-shop.json')) if inventory else None
    return up, inv, DS.Tooling(read(SHOP / 'tooling-shop.json'))


def built(spec_doc=None, docs=None, inventory=True):
    up, inv, tooling = inputs(docs, inventory)
    return DS.derive(spec_doc or spec(), up, DS.BuildOptions(inv=inv, tooling=tooling, stamp='20261117T000000Z'))


def table(model, name):
    return next(t for t in model['tables'] if t['name'] == name)


def column(model, tname, cname):
    return next(c for c in table(model, tname)['columns'] if c['name'] == cname)


def results(model, docs=None, **extra):
    inventory = extra.pop('inventory', True)
    up, inv, tooling = inputs(docs, inventory)
    return DS.evaluate(model, up, DS.CheckInputs(inv=inv, tooling=tooling, **extra))


def failing(model, rule, **extra):
    """The evidence texts of one rule. A rule that did not run raises."""
    docs = extra.pop('docs', None)
    out = results(model, docs, **extra)[rule]
    if isinstance(out, DS.NotRun):
        raise AssertionError(f'{rule} did not run: {out.reason}')
    return [text for _, text in out]


def class_model(docs):
    return next(iter(docs['class-model'].values()))


class Build(unittest.TestCase):
    def test_the_shop_spec_builds_the_counted_schema(self):
        m = built()
        self.assertEqual(m['_schema'], 'prd.data-schema.v1')
        self.assertEqual([(t['id'], t['name'], t['db'], t['status']) for t in m['tables']],
                         [('TB.01', 'customers', 'shop', 'built'), ('TB.02', 'bookings', 'shop', 'proposed'),
                          ('TB.03', 'repairs', 'shop', 'proposed'), ('TB.04', 'invoices', 'shop', 'built'),
                          ('TB.05', 'messages', 'notify', 'built')])
        self.assertEqual([len(t['columns']) for t in m['tables']], [5, 8, 6, 9, 7])
        self.assertEqual([fk['id'] for t in m['tables'] for fk in t['foreign_keys']], ['FK.02.01', 'FK.03.01', 'FK.04.01'])
        self.assertEqual(sum(len(t['indexes']) for t in m['tables']), 10)
        self.assertEqual([k['id'] for t in m['tables'] for k in t['checks']], ['CK.04.01', 'CK.04.02'])
        self.assertEqual([x['id'] for x in m['cross_store_links']], ['XL.01', 'XL.02'])
        self.assertEqual([e['id'] for e in m['enums']], ['EV.invoice_state', 'EV.message_kind'])
        self.assertEqual([d['id'] for d in m['databases']], ['DB.shop', 'DB.notify'])
        self.assertEqual([r['id'] for r in m['standard_rules']], [f'SR.{n:02d}' for n in range(1, 12)])

    def test_the_stored_fixture_schema_is_what_the_build_writes(self):
        self.assertEqual(read(SHOP / 'data-schema-v1-shop.json'), built())

    def test_every_upstream_copy_is_pinned_by_the_contract_hash(self):
        m, docs = built(), upstream_docs()
        for stage in STAGES:
            self.assertEqual(m['upstream'][stage], DS.SC.sha256_canonical(docs[stage]))
        self.assertEqual(m['spec_sha256'], DS.SC.sha256_canonical(spec()))
        self.assertEqual(m['tooling']['sha256'], DS.SC.sha256_canonical(read(SHOP / 'tooling-shop.json')))

    def test_the_engine_comes_from_the_tooling_input(self):
        self.assertEqual([(d['engine'], d['estimate']) for d in built()['databases']], [('postgres', []), ('postgres', [])])

    def test_the_three_named_standard_rules_keep_the_keys_another_stage_reads(self):
        m = built()
        self.assertEqual(m['money_minor_suffix'], '_minor')
        self.assertEqual(m['fk_alias'], {'invoices': {'repair': 'work_order_id'}})
        roles = {r['role']: r['id'] for r in m['standard_rules'] if r['role']}
        self.assertEqual((roles['key_column'], roles['money_unit'], roles['fk_alias']), ('SR.05', 'SR.06', 'SR.07'))
        self.assertTrue(all(isinstance(r['rule'], str) and r['rule'] for r in m['standard_rules']))
        self.assertEqual(m['key_aliases'], [{'id': 'KA.01', 'table': 'invoices', 'role': 'repair', 'column': 'work_order_id',
                                             'association_ref': 'AS.03', 'reason': spec()['key_aliases'][0]['reason'],
                                             'standard_rule': 'SR.07'}])

    def test_a_standard_rule_with_no_cite_is_marked_estimate(self):
        rules = {r['id']: r for r in built()['standard_rules']}
        self.assertEqual((rules['SR.03']['estimate'], rules['SR.05']['estimate'], rules['SR.04']['estimate']), (['cite'], ['cite'], []))

    def test_a_built_table_keeps_its_columns_and_its_constraints(self):
        inv = table(built(), 'invoices')
        self.assertEqual([c['name'] for c in inv['columns']],
                         ['id', 'number', 'amount_minor', 'state', 'work_order_id', 'created_at', 'currency', 'issued_at', 'updated_at'])
        number, state = inv['columns'][1], inv['columns'][3]
        self.assertEqual((number['unique'], number['standard_rule'], number['status'], number['at']), (True, 'SR.10', 'built', 'db/0002_invoices.sql:3'))
        self.assertEqual((state['default'], state['check'], state['attribute_ref'], state['standard_rule']),
                         ("'open'", {'values': ['open', 'paid'], 'enum': 'EV.invoice_state', 'at': 'db/0002_invoices.sql:5'}, 'AT.04.04', 'SR.11'))
        self.assertEqual([(k['expr'], k['status'], k['at']) for k in inv['checks']],
                         [('amount_minor >= 0', 'built', 'db/0002_invoices.sql:8'),
                          ('length(number) between 1 and 20', 'built', 'db/0003_invoice_number.sql:1')])
        self.assertEqual([(i['name'], i['columns'], i['unique'], i['status']) for i in inv['indexes']],
                         [('invoices_by_state', ['state'], False, 'built'), ('invoices_number_key', ['number'], True, 'built'),
                          ('invoices_by_work_order_id', ['work_order_id'], False, 'addition')])

    def test_a_money_attribute_takes_the_suffix_and_meets_its_built_column(self):
        c = column(built(), 'invoices', 'amount_minor')
        self.assertEqual((c['id'], c['attribute_ref'], c['standard_rule'], c['status'], c['sql_type']), ('CO.04.03', 'AT.04.01', 'SR.06', 'built', 'bigint'))

    def test_an_addition_to_a_built_table_is_nullable_with_a_backfill_step(self):
        m = built()
        cur = column(m, 'invoices', 'currency')
        self.assertEqual((cur['status'], cur['nullable'], cur['default']), ('addition', True, None))
        self.assertIn('AT.04.02 is required', cur['backfill'])
        upd = column(m, 'customers', 'updated_at')
        self.assertEqual((upd['status'], upd['nullable'], upd['default'], upd['standard_rule']), ('addition', False, 'now()', 'SR.03'))

    def test_a_proposed_table_takes_the_standard_columns_its_spec_entry_asks_for(self):
        m = built()
        self.assertEqual([(c['name'], c['standard_rule'] or c['attribute_ref'] or c['association_ref']) for c in table(m, 'bookings')['columns']],
                         [('id', 'SR.01'), ('bike_model', 'AT.02.01'), ('wanted_on', 'AT.02.02'), ('problem', 'AT.02.03'),
                          ('created_at', 'SR.02'), ('updated_at', 'SR.03'), ('request_id', 'SR.04'), ('customer_id', 'SR.05')])
        rid = column(m, 'bookings', 'id')
        self.assertEqual((rid['identity'], rid['nullable'], rid['sql_type']), (True, False, 'bigint'))
        self.assertTrue(table(m, 'repairs')['write_once'])
        self.assertNotIn('updated_at', [c['name'] for c in table(m, 'repairs')['columns']])

    def test_key_columns_follow_the_key_column_rule_or_name_their_alias(self):
        m = built()
        cust = column(m, 'bookings', 'customer_id')
        self.assertEqual((cust['association_ref'], cust['standard_rule'], cust['sql_type'], cust['nullable']), ('AS.01', 'SR.05', 'integer', False))
        fk = table(m, 'bookings')['foreign_keys'][0]
        self.assertEqual((fk['columns'], fk['references'], fk['on_delete'], fk['on_delete_reason'], fk['one_to_one']),
                         (['customer_id'], {'table': 'customers', 'columns': ['id']}, 'restrict', 'SR.08', False))
        alias = column(m, 'invoices', 'work_order_id')
        self.assertEqual((alias['association_ref'], alias['standard_rule'], alias['status']), ('AS.03', 'SR.07', 'built'))
        fk = table(m, 'invoices')['foreign_keys'][0]
        self.assertEqual((fk['columns'], fk['status']), (['work_order_id'], 'addition'))
        self.assertIn('repairs is a new empty table', fk['needs_backfill'])

    def test_a_link_across_two_databases_is_a_cross_store_link_and_no_key(self):
        m = built()
        self.assertEqual(table(m, 'messages')['foreign_keys'], [])
        x1, x2 = m['cross_store_links']
        self.assertEqual((x1['association_ref'], x1['table'], x1['database'], x1['columns'], x1['references'], x1['estimate']),
                         ('AS.04', 'messages', 'notify', ['customer_id'], {'table': 'customers', 'database': 'shop', 'columns': ['id']}, []))
        self.assertEqual((x2['association_ref'], x2['replaced_by'], x2['estimate']), ('AS.05', None, ['replaced_by']))
        cid = column(m, 'messages', 'customer_id')
        self.assertEqual((cid['status'], cid['nullable'], cid['association_ref']), ('addition', True, 'AS.04'))

    def test_indexes_serve_a_flow_a_requirement_or_their_rule(self):
        b = table(built(), 'bookings')
        self.assertEqual([(i['name'], i['columns'], i['unique'], i['serves'], i['standard_rule']) for i in b['indexes']],
                         [('bookings_request_id_key', ['request_id'], True, ['FR-0003'], 'SR.04'),
                          ('bookings_by_wanted_on', ['wanted_on'], False, ['NFR-002'], None),
                          ('bookings_by_customer_id', ['customer_id'], False, ['DE.03'], 'SR.09')])

    def test_an_enum_column_holds_its_list_and_the_file_holds_the_enum(self):
        m = built()
        self.assertEqual(column(m, 'messages', 'kind')['check']['values'], ['pickup_notice', 'payment_reminder', 'booking_confirmation'])
        self.assertEqual(m['enums'][1], {'id': 'EV.message_kind', 'enum_ref': 'EN.message_kind',
                                         'values': ['booking_confirmation', 'payment_reminder', 'pickup_notice'], 'standard_rule': 'SR.11'})

    def test_retention_and_personal_data_marks_cite_or_are_marked_estimate(self):
        m = built()
        cust = table(m, 'customers')
        self.assertEqual((cust['personal_data']['failure_modes'], cust['retention']['requirements'], cust['estimate']), (['FM.001'], ['FR-0002'], []))
        rep = table(m, 'repairs')
        self.assertEqual((rep['retention'], rep['personal_data'], rep['estimate']),
                         ({'rule': None, 'requirements': [], 'failure_modes': []}, None, ['retention']))
        state = column(m, 'invoices', 'state')
        self.assertEqual((state['pii_class'], state['estimate']), (None, ['pii_class']))

    def test_a_many_to_many_association_becomes_a_junction_table(self):
        docs = upstream_docs()
        class_model(docs)['associations'].append({'id': 'AS.06', 'from': 'CL.02', 'to': 'CL.04', 'from_mult': '*', 'to_mult': '*',
                                                  'kind': 'association', 'roles': ['invoices'], 'flows': ['DE.06#repair_ref'],
                                                  'built_columns': [], 'use_cases': [], 'source': None, 'distinct_reason': None})
        j = table(built(docs=docs), 'bookings_invoices')
        self.assertEqual((j['id'], j['junction_of'], j['primary_key'], j['class_refs']), ('TB.06', ['AS.06'], ['booking_id', 'invoice_id'], []))
        self.assertEqual([(fk['columns'], fk['references']['table']) for fk in j['foreign_keys']], [(['booking_id'], 'bookings'), (['invoice_id'], 'invoices')])

    def test_two_keys_to_one_target_are_named_by_their_roles(self):
        docs = upstream_docs()
        class_model(docs)['associations'].append({'id': 'AS.06', 'from': 'CL.03', 'to': 'CL.02', 'from_mult': '*', 'to_mult': '0..1',
                                                  'kind': 'association', 'roles': ['follow_up'], 'flows': ['DE.04#booking_ref'],
                                                  'built_columns': [], 'use_cases': [], 'source': None, 'distinct_reason': None})
        rep = table(built(docs=docs), 'repairs')
        self.assertEqual([(fk['association_ref'], fk['columns']) for fk in rep['foreign_keys']],
                         [('AS.02', ['booking_id']), ('AS.06', ['follow_up_id'])])


def association(aid, ends, **opts):
    frm, to = ends
    return {'id': aid, 'from': frm, 'to': to, 'from_mult': opts.get('from_mult', '*'),
            'to_mult': opts.get('to_mult', '1'), 'kind': 'association', 'roles': list(opts.get('roles', ('ref',))),
            'flows': [], 'built_columns': [], 'use_cases': [], 'source': None, 'distinct_reason': None}


def bigquery_inputs(value_object_type=None):
    docs = upstream_docs()
    work_done = next(a for c in class_model(docs)['classes'] for a in c['attributes'] if a['name'] == 'work_done')
    work_done['domain_type'] = 'VO:VO.01'
    s = spec()
    s['standard_rules'].append({'id': 'SR.12', 'name': 'value object', 'role': 'value_object', 'rule': 'A value object is one structured column.'})
    if value_object_type:
        s['sql_types']['VO'] = value_object_type
    up = DS.Upstream(docs)
    inv = DS.Inventory(read(SHOP / 'built-inventory-shop.json'))
    tooling = DS.Tooling({'rows': [{'id': 'TL-1', 'category': 'database', 'product': 'bigquery', 'version': '1'}]})
    return s, up, inv, tooling


class IndexAndTypeDefects(unittest.TestCase):
    def test_a_requested_unique_index_is_kept_beside_a_nonunique_index_on_the_same_column(self):
        s = spec()
        s['tables'][3]['unique'] = [{'columns': ['state'], 'serves': 'NFR-001', 'why': 'One row per state is wanted.'}]
        indexes = table(built(s), 'invoices')['indexes']
        self.assertEqual([(i['columns'], i['unique']) for i in indexes if i['columns'] == ['state']], [(['state'], False), (['state'], True)])

    def test_a_value_object_column_takes_the_type_the_spec_names_for_the_engine(self):
        s, up, inv, tooling = bigquery_inputs('JSON')
        m = DS.derive(s, up, DS.BuildOptions(inv=inv, tooling=tooling, stamp='20261117T000000Z'))
        self.assertEqual(column(m, 'repairs', 'work_done')['sql_type'], 'JSON')

    def test_the_build_refuses_a_value_object_when_the_spec_names_no_type_for_it(self):
        s, up, inv, tooling = bigquery_inputs()
        with self.assertRaises(DS.BuildError) as e:
            DS.derive(s, up, DS.BuildOptions(inv=inv, tooling=tooling, stamp='20261117T000000Z'))
        self.assertEqual(e.exception.rule, 'DS.R12')
        self.assertIn('VO.01', str(e.exception))

    def test_r12_fails_on_an_engine_that_has_no_type_list(self):
        m = built()
        for d in m['databases']:
            d['engine'] = 'bigquery'
        out = results(m)['DS.R12']
        self.assertNotIsInstance(out, DS.NotRun)
        self.assertTrue(out and all('bigquery' in text for _, text in out))


class SpecFields(unittest.TestCase):
    """Each spec field of spec-format.md, on the shop."""

    def test_a_key_to_the_to_one_from_end_sits_on_the_to_table(self):
        docs = upstream_docs()
        class_model(docs)['associations'].append(association('AS.06', ('CL.01', 'CL.03'), from_mult='1', to_mult='*', roles=['repairs']))
        rep = table(built(docs=docs), 'repairs')
        self.assertEqual([(fk['association_ref'], fk['columns'], fk['references']['table']) for fk in rep['foreign_keys']],
                         [('AS.02', ['booking_id'], 'bookings'), ('AS.06', ['customer_id'], 'customers')])
        self.assertFalse(next(c for c in rep['columns'] if c['name'] == 'customer_id')['nullable'])

    def test_two_classes_share_a_table_with_a_kind_column(self):
        s = spec()
        s['standard_rules'].append({'id': 'SR.12', 'name': 'kind column', 'role': 'discriminator', 'rule': 'A shared table names its kind.'})
        s['tables'][1].update(table='jobs', discriminator={'column': 'job_kind', 'value': 'booking'})
        s['tables'][2].update(table='jobs', discriminator={'column': 'job_kind', 'value': 'repair'}, key=['id'])
        jobs = table(built(s), 'jobs')
        self.assertEqual((jobs['class_refs'], jobs['discriminator']), (['CL.02', 'CL.03'], 'job_kind'))
        kind = next(c for c in jobs['columns'] if c['name'] == 'job_kind')
        self.assertEqual((kind['standard_rule'], kind['check']['values'], kind['nullable']), ('SR.12', ['booking', 'repair'], False))
        work = next(c for c in jobs['columns'] if c['name'] == 'work_done')
        self.assertEqual((work['nullable'], work['rule']), (True, 'Required when job_kind is repair'))

    def test_column_names_extra_columns_and_optional_columns_shape_the_columns(self):
        s = spec()
        s['column_names'] = {'CL.03': {'work_done': 'work_note'}}
        s['extra_columns'] = {'CL.03': [{'name': 'bay', 'sql_type': 'integer', 'nullable': True, 'standard_rule': 'SR.10', 'why': 'The bench of the repair.'}]}
        s['optional_columns'] = [{'table': 'bookings', 'column': 'problem', 'why': 'A walk-in booking names no problem.'}]
        m = built(s)
        self.assertEqual(column(m, 'repairs', 'work_note')['attribute_ref'], 'AT.03.01')
        bay = column(m, 'repairs', 'bay')
        self.assertEqual((bay['standard_rule'], bay['rule'], bay['status']), ('SR.10', 'The bench of the repair.', 'proposed'))
        problem = column(m, 'bookings', 'problem')
        self.assertEqual((problem['nullable'], problem['optional_because']), (True, 'A walk-in booking names no problem.'))

    def test_an_optional_key_is_nullable_and_keeps_its_reason(self):
        s = spec()
        s['optional_keys'] = [{'table': 'repairs', 'association': 'AS.02', 'why': 'A repair can come in with no booking.'}]
        c = column(built(s), 'repairs', 'booking_id')
        self.assertEqual((c['nullable'], c['optional_because']), (True, 'A repair can come in with no booking.'))

    def test_two_attributes_on_one_column_need_a_shared_column_entry(self):
        s = spec()
        s['tables'][2]['table'] = 'bookings'
        s['tables'][1]['discriminator'] = {'column': 'job_kind', 'value': 'booking'}
        s['tables'][2]['discriminator'] = {'column': 'job_kind', 'value': 'repair'}
        s['standard_rules'].append({'id': 'SR.12', 'name': 'kind column', 'role': 'discriminator', 'rule': 'A shared table names its kind.'})
        s['column_names'] = {'CL.03': {'work_done': 'problem'}}
        with self.assertRaises(DS.BuildError) as e:
            built(s)
        self.assertEqual(e.exception.rule, 'DS.R5')
        s['shared_columns'] = [{'table': 'bookings', 'column': 'problem', 'why': 'The problem and the work done are one note.'}]
        self.assertEqual(column(built(s), 'bookings', 'problem')['also_attribute_refs'], ['AT.03.01'])

    def test_two_attributes_on_one_built_column_need_a_shared_column_entry(self):
        docs = upstream_docs()
        cur = next(a for c in class_model(docs)['classes'] for a in c['attributes'] if a['id'] == 'AT.04.02')
        cur['built_column'] = 'invoices.state'
        with self.assertRaises(DS.BuildError) as e:
            built(docs=docs)
        self.assertEqual(e.exception.rule, 'DS.R5')
        self.assertIn('AT.04.02', str(e.exception))
        s = spec()
        s['shared_columns'] = [{'table': 'invoices', 'column': 'state', 'why': 'test only'}]
        state = column(built(s, docs), 'invoices', 'state')
        self.assertEqual((state['attribute_ref'], state['also_attribute_refs']), ('AT.04.02', ['AT.04.04']))  # class attribute order

    def test_a_personal_data_override_gives_its_reason(self):
        s = spec()
        s['pii_by_domain_type'] = {'Email': {'pii_class': 'indirect', 'why': 'The shop email is a role address.'}}
        c = column(built(s), 'customers', 'email')
        self.assertEqual((c['pii_class'], c['pii_reason']), ('indirect', 'The shop email is a role address.'))

    def test_a_derived_link_and_a_class_with_no_table_are_records(self):
        docs = upstream_docs()
        class_model(docs)['classes'].append({'id': 'CL.06', 'name': 'Supplier', 'attributes': [], 'flows': {'writes': [], 'reads': []}})
        s = spec()
        s['derived_links'] = [{'association': 'AS.05', 'why': 'The message names its booking in its content.'}]
        s['not_stored'] = [{'class': 'CL.06', 'why': 'The supplier list lives in the parts catalogue.'}]
        s['cross_store_links'] = [x for x in s['cross_store_links'] if x['association'] != 'AS.05']
        m = built(s, docs)
        self.assertEqual(m['derived_links'], [{'id': 'DL.01', 'association_ref': 'AS.05', 'table': 'messages', 'why': s['derived_links'][0]['why']}])
        self.assertEqual(m['not_stored'], [{'id': 'NS.01', 'class_ref': 'CL.06', 'why': s['not_stored'][0]['why']}])
        self.assertEqual([x['association_ref'] for x in m['cross_store_links']], ['AS.04'])

    def test_a_built_table_with_no_class_of_its_own_serves_classes(self):
        inv = read(SHOP / 'built-inventory-shop.json')
        inv['tables']['price_list'] = {'db': 'shop', 'file': 'db/0004_prices.sql', 'line': 1, 'constraints': [], 'alters': [], 'indexes': [],
                                       'columns': [{'name': 'code', 'sql_type': 'text', 'rest': 'primary key', 'line': 2},
                                                   {'name': 'price_minor', 'sql_type': 'bigint', 'rest': 'not null', 'line': 3}]}
        s = spec()
        s['built_only_tables'] = {'price_list': {'serves': ['CL.04'], 'why': 'The invoice reads its prices here.'}}
        up, _, tooling = inputs()
        t = table(DS.derive(s, up, DS.BuildOptions(inv=DS.Inventory(inv), tooling=tooling, stamp='20261117T000000Z')), 'price_list')
        self.assertEqual((t['id'], t['serves'], t['status'], t['primary_key'], [c['standard_rule'] for c in t['columns']]),
                         ('TB.06', ['CL.04'], 'built', ['code'], ['SR.10', 'SR.10']))


class Refusals(unittest.TestCase):
    def refused(self, rule, spec_doc=None, docs=None):
        with self.assertRaises(DS.BuildError) as e:
            built(spec_doc, docs)
        self.assertEqual(e.exception.rule, rule, str(e.exception))
        return str(e.exception)

    def test_a_spec_entry_that_matches_nothing_stops_the_build(self):
        s = spec()
        s['key_aliases'].append({'table': 'repairs', 'role': 'nothing', 'column': 'x_id', 'reason': 'none'})
        self.assertIn('matches no association', self.refused('DS.B1', s))
        s = spec()
        s['cross_store_links'].append({'association': 'AS.01', 'replaced_by': 'x'})
        self.assertIn('AS.01', self.refused('DS.B1', s))

    def test_a_derived_part_with_no_standard_rule_stops_the_build(self):
        s = spec()
        s['standard_rules'] = [r for r in s['standard_rules'] if r.get('role') != 'on_delete']
        self.assertIn('on_delete', self.refused('DS.R6', s))

    def test_a_class_that_the_class_model_lacks_stops_the_build(self):
        s = spec()
        s['tables'][0]['class'] = 'CL.99'
        self.refused('DS.R2', s)

    def test_a_domain_type_with_no_sql_type_stops_the_build(self):
        s = spec()
        del s['sql_types']['Date']
        self.assertIn('Date', self.refused('DS.R12', s))

    def test_a_key_column_with_no_source_stops_the_build(self):
        s = spec()
        s['tables'][2]['key'] = ['id', 'line_no']
        self.assertIn('line_no', self.refused('DS.R21', s))

    def test_a_delete_rule_that_names_no_action_stops_the_build(self):
        s = spec()
        next(r for r in s['standard_rules'] if r.get('role') == 'on_delete').pop('on_delete')
        self.assertIn('on_delete', self.refused('DS.R6', s))

    def test_a_key_named_by_its_role_needs_a_role(self):
        docs = upstream_docs()
        class_model(docs)['associations'].append(association('AS.06', ('CL.03', 'CL.02'), to_mult='0..1', roles=[]))
        self.assertIn('AS.06', self.refused('DS.R22', docs=docs))

    def test_the_engine_comes_only_from_a_database_row(self):
        up, inv, _ = inputs()
        tooling = DS.Tooling({'rows': [{'id': 'TL-1', 'category': 'linter', 'product': 'biome'}]})
        dbs = DS.derive(spec(), up, DS.BuildOptions(inv=inv, tooling=tooling, stamp='20261117T000000Z'))['databases']
        self.assertEqual([(d['engine'], d['estimate']) for d in dbs], [(None, ['engine']), (None, ['engine'])])

    def test_the_spec_schema_is_checked_first(self):
        s = spec()
        s['_schema'] = 'something.else'
        self.refused('DS.S1', s)


class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good = built()

    def model(self):
        return copy.deepcopy(self.good)

    def test_the_good_shop_schema_passes_every_rule_that_runs(self):
        out = results(self.good)
        ran = {r: v for r, v in out.items() if not isinstance(v, DS.NotRun)}
        self.assertEqual({r: v for r, v in ran.items() if v}, {})
        self.assertEqual(sorted(r for r, v in out.items() if isinstance(v, DS.NotRun)),
                         ['DS.R15', 'DS.R16', 'DS.R18', 'DS.R29', 'DS.R30', 'DS.R31'])
        self.assertEqual(DS.schema_errors(self.good), [])

    def test_r1_a_column_with_no_cite_fails(self):
        m = self.model()
        c = column(m, 'bookings', 'created_at')
        c['standard_rule'] = None
        self.assertEqual(failing(m, 'DS.R1'), ['CO.02.05 bookings.created_at cites nothing in a cite field'])
        self.assertEqual(failing(m, 'DS.R4'), ['CO.02.05 bookings.created_at cites no attribute and no standard rule'])

    def test_r1_a_standard_rule_with_no_cite_and_no_estimate_mark_fails(self):
        m = self.model()
        m['standard_rules'][2]['estimate'] = []
        self.assertEqual(failing(m, 'DS.R1'), ['SR.03 cites nothing in a cite field and is not marked Estimate'])

    def test_r2_a_table_whose_class_the_class_model_lacks_fails(self):
        m = self.model()
        m['tables'][2]['class_refs'] = ['CL.09']
        self.assertEqual(failing(m, 'DS.R2'), ['TB.03 repairs cites class CL.09, which the class model lacks'])

    def test_r3_a_junction_needs_two_keys(self):
        m = self.model()
        t = table(m, 'repairs')
        t.update(class_refs=[], junction_of=['AS.02'])
        self.assertEqual(failing(m, 'DS.R3'), ['TB.03 repairs is a junction with 1 keys'])

    def test_r4_a_column_citing_a_missing_attribute_fails(self):
        m = self.model()
        column(m, 'bookings', 'problem')['attribute_ref'] = 'AT.02.09'
        self.assertEqual(failing(m, 'DS.R4'), ['CO.02.04 bookings.problem cites attribute AT.02.09, which the class model lacks'])

    def test_r5_an_attribute_with_no_column_fails(self):
        m = self.model()
        t = table(m, 'bookings')
        t['columns'] = [c for c in t['columns'] if c['name'] != 'problem']
        self.assertEqual(failing(m, 'DS.R5'), ['AT.02.03 problem of CL.02 has no column that cites it'])

    def test_r6_a_key_with_no_on_delete_reason_fails(self):
        m = self.model()
        table(m, 'bookings')['foreign_keys'][0]['on_delete_reason'] = 'SR.99'
        self.assertEqual(failing(m, 'DS.R6'), ['FK.02.01 on_delete reason SR.99 is not a standard rule of the file'])

    def test_r7_an_association_with_no_key_fails(self):
        m = self.model()
        m['cross_store_links'] = m['cross_store_links'][:1]
        self.assertEqual(failing(m, 'DS.R7'), ['AS.05 CL.05 to CL.02 yields no key, junction, cross-store link or derived link'])

    def test_r7_an_association_whose_end_has_no_table_fails(self):
        docs = upstream_docs()
        class_model(docs)['classes'].append({'id': 'CL.06', 'name': 'Supplier', 'attributes': [], 'flows': {'writes': [], 'reads': []}})
        class_model(docs)['associations'].append({'id': 'AS.06', 'from': 'CL.04', 'to': 'CL.06', 'from_mult': '*', 'to_mult': '1'})
        self.assertEqual(failing(self.good, 'DS.R7', docs=docs), ['AS.06 CL.04 to CL.06 yields no key: CL.06 has no table'])

    def test_r8_an_index_that_serves_nothing_known_fails(self):
        m = self.model()
        table(m, 'bookings')['indexes'][1]['serves'] = ['built']
        self.assertEqual(failing(m, 'DS.R8'), ['IX.02.02 bookings_by_wanted_on serves built, which is no flow, requirement or standard rule'])

    def test_r9_two_enums_with_one_value_list_fail(self):
        m = self.model()
        m['enums'].append({'id': 'EV.bill_state', 'enum_ref': 'EN.invoice_state', 'values': ['paid', 'open'], 'standard_rule': 'SR.11'})
        self.assertEqual(failing(m, 'DS.R9'), ['EV.invoice_state and EV.bill_state share one value list'])

    def test_r10_a_json_column_with_no_value_object_fails(self):
        m = self.model()
        column(m, 'repairs', 'work_done')['sql_type'] = 'jsonb'
        self.assertEqual(failing(m, 'DS.R10'), ['CO.03.02 repairs.work_done is jsonb and names no value object'])

    def test_r11_a_unique_key_must_be_one_to_one(self):
        m = self.model()
        table(m, 'repairs')['indexes'][1]['unique'] = True
        self.assertEqual(failing(m, 'DS.R11'), ['FK.03.01 columns booking_id are unique, so AS.02 must be one to one'])

    def test_r12_a_type_the_engine_lacks_fails(self):
        m = self.model()
        column(m, 'repairs', 'work_done')['sql_type'] = 'Text'
        self.assertEqual(failing(m, 'DS.R12'), ['CO.03.02 repairs.work_done type Text is not a postgres type'])

    def test_r13_personal_data_in_a_database_that_holds_none_fails(self):
        m = self.model()
        column(m, 'messages', 'kind')['pii_class'] = 'direct'
        self.assertIn('CO.05.02 messages.kind holds direct personal data in database notify, which holds none', failing(m, 'DS.R13'))

    def test_r14_a_key_that_leads_no_index_fails(self):
        m = self.model()
        t = table(m, 'repairs')
        t['indexes'] = t['indexes'][:1]
        self.assertEqual(failing(m, 'DS.R14'), ['FK.03.01 columns booking_id lead no index'])

    def test_r17_a_built_list_that_differs_from_the_enum_fails(self):
        m = self.model()
        column(m, 'invoices', 'state')['check']['values'] = ['open']
        self.assertEqual(failing(m, 'DS.R17'), ["CO.04.04 invoices.state built check ['open'] differs from EN.invoice_state: add ['paid'], drop []"])

    def test_r19_a_not_null_addition_with_no_default_fails(self):
        m = self.model()
        column(m, 'invoices', 'currency')['nullable'] = False
        self.assertEqual(failing(m, 'DS.R19'), ['CO.04.07 invoices.currency is a not-null addition to built table invoices with no default'])

    def test_r20_a_built_constraint_the_design_drops_fails(self):
        m = self.model()
        c = column(m, 'customers', 'email')
        c.pop('unique')
        t = table(m, 'customers')
        t['indexes'] = []
        table(m, 'invoices')['checks'] = table(m, 'invoices')['checks'][1:]
        self.assertEqual(failing(m, 'DS.R20'), ['customers.email is unique in the built SQL and not in the design',
                                                'invoices check (amount_minor >= 0) is in the built SQL and not in the design'])

    def test_r20_does_not_run_without_the_built_inventory(self):
        self.assertIsInstance(results(self.good, inventory=False)['DS.R20'], DS.NotRun)

    def test_r20_and_r38_do_not_run_when_only_the_class_model_names_built_tables(self):
        m = self.model()
        for t in m['tables']:
            t['status'] = 'proposed'
        out = results(m, inventory=False)
        self.assertIsInstance(out['DS.R20'], DS.NotRun)
        self.assertIsInstance(out['DS.R38'], DS.NotRun)

    def test_r20_each_kind_of_built_constraint_is_kept(self):
        m = self.model()
        column(m, 'invoices', 'number')['nullable'] = True
        table(m, 'customers')['primary_key'] = ['id', 'email']
        msg = table(m, 'messages')
        msg['indexes'] = []
        inv = read(SHOP / 'built-inventory-shop.json')
        inv['tables']['invoices']['constraints'].append({'text': 'unique (number, state)', 'line': 9})
        inv['tables']['invoices']['columns'][4]['rest'] = 'references repairs (id)'
        up, _, tooling = inputs()
        out = DS.evaluate(m, up, DS.CheckInputs(inv=DS.Inventory(inv), tooling=tooling))['DS.R20']
        self.assertEqual([t for _, t in out],
                         ['customers primary key (id) is built and the design holds (id, email)',
                          'invoices.number is not null in the built SQL and nullable in the design',
                          'invoices unique (number, state) is in the built SQL and not in the design',
                          'messages unique index messages_provider_ref is in the built SQL and not in the design'])
        table(m, 'invoices')['foreign_keys'] = []
        out = DS.evaluate(m, up, DS.CheckInputs(inv=DS.Inventory(inv), tooling=tooling))['DS.R20']
        self.assertIn('invoices key (work_order_id) to repairs is built and not in the design', [t for _, t in out])

    def test_r20_a_check_is_kept_only_by_the_whole_expression(self):
        m = self.model()
        k = table(m, 'invoices')['checks'][0]
        k['expr'] = 'total_amount_minor >= 0'
        self.assertIn('invoices check (amount_minor >= 0) is in the built SQL and not in the design', failing(m, 'DS.R20'))

    def test_r21_a_ref_to_a_column_that_does_not_exist_fails(self):
        m = self.model()
        table(m, 'repairs')['foreign_keys'][0]['references']['columns'] = ['booking_no']
        self.assertEqual(failing(m, 'DS.R21'), ['repairs key FK.03.01 to bookings names target column booking_no, which bookings does not have'])

    def test_r22_a_key_column_that_breaks_the_rule_with_no_alias_fails(self):
        m = self.model()
        t = table(m, 'bookings')
        for c in t['columns']:
            if c['name'] == 'customer_id':
                c['name'] = 'client_ref'
        t['foreign_keys'][0]['columns'] = ['client_ref']
        t['indexes'][2]['columns'] = ['client_ref']
        self.assertEqual(failing(m, 'DS.R22'), ['bookings.client_ref is the key of AS.01 to customers, and the key column rule names it customer_id'])

    def test_r23_two_tables_with_keys_to_each_other_fail(self):
        m = self.model()
        b = table(m, 'bookings')
        b['columns'].append({**column(m, 'repairs', 'booking_id'), 'id': 'CO.02.09', 'name': 'repair_id', 'association_ref': 'AS.02'})
        b['foreign_keys'].append({**table(m, 'repairs')['foreign_keys'][0], 'id': 'FK.02.02', 'columns': ['repair_id'],
                                  'references': {'table': 'repairs', 'columns': ['id']}})
        self.assertEqual(failing(m, 'DS.R23'), ['bookings and repairs hold keys to each other: FK.02.02 and FK.03.01'])

    def test_r24_a_key_that_the_parent_already_holds_fails(self):
        m = self.model()
        r = table(m, 'repairs')
        r['columns'].append({**column(m, 'bookings', 'customer_id'), 'id': 'CO.03.07'})
        r['foreign_keys'].append({**table(m, 'bookings')['foreign_keys'][0], 'id': 'FK.03.02'})
        self.assertEqual(failing(m, 'DS.R24'), ['repairs key FK.03.02 to customers copies the key that its parent bookings holds'])

    def test_r24_a_self_key_and_a_key_made_by_a_standard_rule_are_no_copy(self):
        m = self.model()
        r = table(m, 'repairs')
        r['columns'].append({**column(m, 'repairs', 'booking_id'), 'id': 'CO.03.07', 'name': 'redo_of_id', 'association_ref': 'AS.02'})
        r['foreign_keys'].append({**r['foreign_keys'][0], 'id': 'FK.03.02', 'columns': ['redo_of_id'], 'references': {'table': 'repairs', 'columns': ['id']}})
        b = table(m, 'bookings')
        b['columns'].append({**column(m, 'bookings', 'customer_id'), 'id': 'CO.02.09', 'name': 'shop_customer', 'standard_rule': 'SR.02'})
        r['columns'].append({**column(m, 'bookings', 'customer_id'), 'id': 'CO.03.08', 'name': 'shop_customer', 'standard_rule': 'SR.02'})
        r['foreign_keys'].append({**b['foreign_keys'][0], 'id': 'FK.03.03', 'columns': ['shop_customer']})
        b['foreign_keys'].append({**b['foreign_keys'][0], 'id': 'FK.02.02', 'columns': ['shop_customer']})
        self.assertEqual(failing(m, 'DS.R24'), [])

    def test_r25_one_attribute_split_into_two_columns_of_one_table_is_one_place(self):
        m = self.model()
        t = table(m, 'bookings')
        t['columns'].append({**column(m, 'bookings', 'wanted_on'), 'id': 'CO.02.09', 'name': 'wanted_until'})
        self.assertEqual(failing(m, 'DS.R25'), [])

    def test_a_record_with_no_id_is_named_by_its_table_and_columns(self):
        m = self.model()
        t = table(m, 'repairs')
        column(m, 'repairs', 'work_done').pop('id')
        t['foreign_keys'][0].pop('id')
        t['indexes'] = t['indexes'][:1]
        column(m, 'repairs', 'work_done')['sql_type'] = 'jsonb'
        self.assertEqual(failing(m, 'DS.R14'), ['repairs key (booking_id) columns booking_id lead no index'])
        self.assertEqual(failing(m, 'DS.R10'), ['repairs.work_done is jsonb and names no value object'])

    def test_r25_one_attribute_in_two_columns_fails(self):
        m = self.model()
        column(m, 'repairs', 'work_done')['attribute_ref'] = 'AT.02.03'
        self.assertEqual(failing(m, 'DS.R25'), ['AT.02.03 is stored in 2 columns: CO.02.04, CO.03.02'])

    def test_r26_a_write_path_with_no_duplicate_guard_fails(self):
        m = self.model()
        t = table(m, 'repairs')
        t['indexes'] = [i for i in t['indexes'] if not i['unique']]
        self.assertEqual(failing(m, 'DS.R26'), ['repairs has the write path DE.04 and no duplicate guard: its primary key is made by the database and no unique index holds'])

    def test_r27_a_key_across_two_databases_fails(self):
        m = self.model()
        table(m, 'messages')['foreign_keys'].append({'id': 'FK.05.01', 'association_ref': 'AS.04', 'columns': ['customer_id'],
                                                     'references': {'table': 'customers', 'columns': ['id']}, 'on_delete': 'restrict',
                                                     'on_delete_reason': 'SR.08', 'one_to_one': False, 'status': 'addition'})
        self.assertEqual(failing(m, 'DS.R27'), ['FK.05.01 of messages in notify references customers in shop'])

    def test_r28_a_cross_store_link_with_no_replacement_and_no_estimate_fails(self):
        m = self.model()
        m['cross_store_links'][1]['estimate'] = []
        self.assertEqual(failing(m, 'DS.R28'), ['XL.02 names no check that replaces the key and is not marked Estimate'])

    def test_r32_a_mark_with_text_and_no_cite_fails(self):
        m = self.model()
        table(m, 'repairs')['retention']['rule'] = 'Keep it.'
        self.assertEqual(failing(m, 'DS.R32'), ['TB.03 repairs retention cites no requirement or failure mode',
                                                'TB.03 repairs retention is marked Estimate and holds a value'])

    def test_r32_an_empty_mark_with_no_estimate_mark_fails(self):
        m = self.model()
        table(m, 'repairs')['estimate'] = []
        self.assertEqual(failing(m, 'DS.R32'), ['TB.03 repairs retention is empty and not marked Estimate'])

    def test_r32_a_mark_citing_a_missing_requirement_fails(self):
        m = self.model()
        table(m, 'invoices')['retention']['requirements'] = ['NFR-099']
        self.assertEqual(failing(m, 'DS.R32'), ['TB.04 invoices retention cites requirement NFR-099, which the requirements lack'])

    def test_r33_a_table_with_personal_data_and_no_mark_fails(self):
        m = self.model()
        table(m, 'customers')['personal_data'] = None
        self.assertEqual(failing(m, 'DS.R33'), ['TB.01 customers holds personal data in name, email and has no personal-data mark'])

    def test_r34_a_pii_class_that_differs_from_its_attribute_fails(self):
        m = self.model()
        column(m, 'customers', 'name')['pii_class'] = 'none'
        self.assertEqual(failing(m, 'DS.R34'), ['CO.01.02 customers.name pii none differs from AT.01.01 pii direct and gives no reason'])

    def test_r35_a_repeated_id_fails(self):
        m = self.model()
        column(m, 'repairs', 'work_done')['id'] = 'CO.03.01'
        self.assertEqual(failing(m, 'DS.R35'), ['CO.03.01 is used 2 times'])

    def test_r36_a_cite_that_does_not_resolve_fails(self):
        m = self.model()
        m['standard_rules'][3]['failure_modes'] = ['FM.009']
        m['databases'][1]['tooling'] = ['TL-9']
        self.assertEqual(failing(m, 'DS.R36'), ['DB.notify cites tooling row TL-9, which the tooling input lacks',
                                                'SR.04 cites failure mode FM.009, which the FMEA lacks'])

    def test_r37_an_alias_map_that_differs_from_the_key_aliases_fails(self):
        m = self.model()
        m['fk_alias'] = {'invoices': {'repair': 'job_id'}}
        self.assertEqual(failing(m, 'DS.R37'), ["fk_alias names invoices.repair as job_id, and the key aliases name work_order_id"])

    def test_r38_a_built_mark_the_inventory_lacks_fails(self):
        m = self.model()
        table(m, 'repairs')['status'] = 'built'
        self.assertEqual(failing(m, 'DS.R38'), ['TB.03 repairs is marked built, and the built inventory lacks it'])

    def test_r39_a_money_column_without_the_suffix_fails(self):
        m = self.model()
        column(m, 'invoices', 'amount_minor')['name'] = 'amount'
        self.assertEqual(failing(m, 'DS.R39'), ['CO.04.03 invoices.amount holds money attribute AT.04.01 and does not end in _minor'])


@unittest.skipUnless(NPX, 'npx is not installed')
@unittest.skipIf(os.environ.get('PRD_OFFLINE') == '1', 'PRD_OFFLINE skips the DBML CLI tests')
class Exports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good = built()
        cls.dbml = DS.render_dbml(cls.good)
        cls.parsed = DS.parse_dbml(cls.dbml)

    def test_the_built_dbml_parses_and_holds_the_counts_of_the_json(self):
        self.assertTrue(self.parsed['ok'], self.parsed)
        out = results(self.good, dbml=self.parsed, markdown=DS.render_markdown(self.good))
        for rule in ('DS.R15', 'DS.R16', 'DS.R18', 'DS.R29', 'DS.R30'):
            self.assertEqual(out[rule], [], rule)

    def test_a_dbml_text_the_parser_refuses_fails_r18_with_its_line(self):
        bad = self.dbml.replace('"email" "text"', '"email" "text" [unique, not null', 1)
        out = results(self.good, dbml=DS.parse_dbml(bad))
        self.assertTrue(out['DS.R18'] and all(t.startswith('line ') for _, t in out['DS.R18']), out['DS.R18'])
        self.assertIsInstance(out['DS.R29'], DS.NotRun)

    def test_a_dbml_that_lost_a_ref_fails_the_count_rule(self):
        lost = '\n'.join(line for line in self.dbml.splitlines() if not line.startswith('Ref: "repairs"')) + '\n'
        self.assertIn('DBML Ref count 2 differs from JSON 3', failing(self.good, 'DS.R29', dbml=DS.parse_dbml(lost)))

    def test_a_markdown_that_lost_a_column_row_fails_the_markdown_rule(self):
        md = '\n'.join(line for line in DS.render_markdown(self.good).splitlines() if not line.startswith('| CO.02.03 |')) + '\n'
        self.assertEqual(failing(self.good, 'DS.R30', markdown=md), ['CO.02.03 is in the JSON 1 times and in the markdown 0 times'])


if __name__ == '__main__':
    unittest.main()
