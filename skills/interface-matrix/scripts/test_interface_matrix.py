#!/usr/bin/env python3
"""Tests of interface_matrix.py on the made-up tool library fixture: the build, the rules and the two exports.

Run: /usr/local/bin/python3 -m pytest skills/interface-matrix/scripts -q -p no:cacheprovider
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
SKILLS = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
import openpyxl  # noqa: E402
import interface_matrix as IM  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = HERE / 'interface_matrix.py'
FIX = HERE / 'fixtures'
UP = FIX / 'upstream'
SPEC = FIX / 'interface-matrix-spec.json'
MAP = FIX / 'subsystem-map.json'
STAMP = '20261101T120000Z'
STAGES = ('n2', 'form-function', 'data-flows', 'requirements', 'decision-network')


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def upstream_args(skip=()):
    out = []
    for stage in STAGES:
        if stage not in skip:
            out += ['--upstream', f'{stage}={UP / stage}']
    return out


def build(out_dir, **opts):
    spec = opts.get('spec', SPEC)
    smap = opts.get('smap', MAP)
    skip = opts.get('skip', ())
    return run('build', *upstream_args(skip), '--spec', spec, '--subsystem-map', smap, '--out-dir', out_dir, '--stamp', STAMP)


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, doc):
    Path(path).write_text(json.dumps(doc, indent=1) + '\n')


def at(doc, pointer):
    parts = [p.replace('~1', '/').replace('~0', '~') for p in pointer.split('/')[1:]]
    for p in parts:
        doc = doc[int(p)] if isinstance(doc, list) else doc[p]
    return doc


def patch(doc, ops):
    """Apply the ops of a negative fixture. remove_value drops one value from a list."""
    doc = copy.deepcopy(doc)
    for op in ops:
        parent_ptr, _, last = op['path'].rpartition('/')
        parent = at(doc, parent_ptr) if parent_ptr else doc
        if op['op'] == 'remove_value':
            at(doc, op['path']).remove(op['value'])
        elif op['op'] == 'remove':
            del parent[int(last) if isinstance(parent, list) else last]
        elif isinstance(parent, list):
            if last == '-':
                parent.append(op['value'])
            elif op['op'] == 'add':
                parent.insert(int(last), op['value'])
            else:
                parent[int(last)] = op['value']
        else:
            parent[last] = op['value']
    return doc


class Built(unittest.TestCase):
    """One build of the fixture, shared by the tests of a class."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.out = cls.tmp / 'out'
        cls.result = build(cls.out)
        assert cls.result.returncode == 0, cls.result.stdout + cls.result.stderr
        cls.json_path = cls.out / f'interface-specs-v1-{STAMP}.json'
        cls.xlsx_path = cls.out / f'interface-matrix-{STAMP}.xlsx'
        cls.md_path = cls.out / f'interface-matrix-{STAMP}.md'
        cls.doc = load(cls.json_path)
        cls.by_id = {i['interface_id']: i for i in cls.doc['interfaces']}
        cls.ext = {e['id']: e for e in cls.doc['external_interfaces']}
        cls.chains = {c['chain_id']: c for c in cls.doc['chain_budgets']}
        cls.budgets = {b['id']: b for b in cls.doc['budget_allocation']}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def upstream(self, skip=()):
        return {s: SC.copy_docs(str(UP / s)) for s in STAGES if s not in skip}

    def rules(self, doc=None, **opts):
        """Run every rule in process and return {rule_id: rule entry}."""
        skip = opts.get('skip', ())
        workbook = opts.get('workbook', True)
        markdown = opts.get('markdown', True)
        smap = opts.get('smap', True)
        changed = opts.get('changed', ())
        report = SC.Report('interface-matrix', str(SCRIPT), str(self.json_path))
        report.changed = list(changed)
        ctx = IM.RuleContext(
            up=self.upstream(skip),
            workbook=str(self.xlsx_path) if workbook is True else workbook,
            markdown=str(self.md_path) if markdown is True else markdown,
            subsystem_map=load(MAP) if smap is True else smap,
        )
        IM.run_rules(report, doc or self.doc, ctx)
        return {r['rule_id']: r for r in report.rules}

    def failing(self, rules):
        return {k: v['evidence'] for k, v in rules.items() if v['status'] == 'fail'}


class TheBuild(Built):
    def test_it_writes_the_json_and_the_two_exports_built_from_it(self):
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         sorted([self.json_path.name, self.xlsx_path.name, self.md_path.name]))

    def test_one_formal_spec_per_n2_interface_and_one_record_per_external_and_chain(self):
        self.assertEqual(list(self.by_id), ['IF-01', 'IF-02', 'IF-03', 'IF-04'])
        self.assertEqual(list(self.ext), ['EXT-01', 'EXT-02', 'EXT-03'])
        self.assertEqual(list(self.chains), ['SF-1', 'CL-1'])

    def test_the_root_has_the_c1v_fields_and_no_absolute_path(self):
        d = self.doc
        self.assertEqual(d['_schema'], 'module-7b.interface-specs.v1')
        self.assertEqual(d['_output_path'], self.json_path.name)
        self.assertEqual(d['_upstream_refs'], {'n2_matrix': 'n2-chart-20261101T000000Z.json',
                                               'nfrs': 'requirements-20261101T000000Z.json',
                                               'fmea_early': '',
                                               'decision_network': 'decision-network-20261101T000000Z.json'})
        self.assertEqual(d['produced_at'], STAMP)
        self.assertEqual(d['system_name'], 'Tool library')
        strings = []

        def walk(v):
            if isinstance(v, dict):
                [walk(x) for x in v.values()]
            elif isinstance(v, list):
                [walk(x) for x in v]
            elif isinstance(v, str):
                strings.append(v)
        walk(d)
        self.assertEqual([s for s in strings if s.startswith('/')], [])

    def test_the_file_pins_each_upstream_copy_with_the_contract_hash(self):
        pins = {p['stage']: p['copy_sha256'] for p in self.doc['upstream']}
        self.assertEqual(pins, {s: SC.copy_sha256(str(UP / s)) for s in STAGES})
        self.assertEqual(self.doc['inputs']['spec']['sha256'], SC.sha256_canonical(load(SPEC)))
        self.assertEqual(self.doc['inputs']['subsystem_map']['sha256'], SC.sha256_canonical(load(MAP)))

    def test_the_interface_keeps_the_upstream_ids(self):
        i = self.by_id['IF-02']
        self.assertEqual(i['n2_row_ref'], 'n2-chart-20261101T000000Z.json#IF-02')
        self.assertEqual((i['producer'], i['consumer'], i['payload_name']), ('F.2', 'F.3', 'loan record'))
        self.assertEqual(i['sources']['payload_name'], [{'stage': 'n2', 'id': 'IF-02'}])

    def test_the_n2_transport_placeholder_is_empty_and_marked_estimate(self):
        for i in self.doc['interfaces']:
            self.assertIsNone(i['protocol'])
            self.assertIn('protocol', i['estimate'])
        self.assertIsNone(self.ext['EXT-01']['protocol'])
        self.assertEqual(self.ext['EXT-03']['protocol'], 'HTTPS with a signed link')
        self.assertEqual(self.ext['EXT-03']['sources']['protocol'], [{'stage': 'n2', 'id': 'EXT-03'}])

    def test_sync_style_is_one_style_or_empty_when_the_flows_hold_several(self):
        self.assertEqual(self.by_id['IF-02']['sync_style'], 'sync')
        self.assertEqual(self.by_id['IF-02']['sources']['sync_style'], [{'stage': 'data-flows', 'id': 'DE.03'}])
        self.assertEqual(self.by_id['IF-03']['sync_styles'], ['async', 'sync'])
        self.assertIsNone(self.by_id['IF-03']['sync_style'])
        self.assertIn('sync_style', self.by_id['IF-03']['estimate'])
        self.assertEqual(self.by_id['IF-04']['sync_style'], 'batch')

    def test_p95_is_the_largest_flow_time_and_empty_when_no_flow_has_one(self):
        self.assertEqual(self.by_id['IF-02']['sla']['p95_latency_ms'], 400)
        self.assertEqual(self.by_id['IF-03']['sla']['p95_latency_ms'], 350)
        self.assertEqual(self.by_id['IF-03']['sources']['sla.p95_latency_ms'], [{'stage': 'data-flows', 'id': 'DE.05'}])
        self.assertEqual(self.by_id['IF-03']['sla']['math_derivation']['inputs'], {'DE.05': 350})
        self.assertEqual(self.by_id['IF-03']['sla']['math_derivation']['result'], 350)
        self.assertIsNone(self.by_id['IF-01']['sla']['p95_latency_ms'])
        self.assertIsNone(self.by_id['IF-01']['sla']['math_derivation'])
        self.assertIn('sla.p95_latency_ms', self.by_id['IF-01']['estimate'])

    def test_p95_carries_the_estimate_mark_of_the_steps_of_its_flows(self):
        # DE.03 and DE.01 hold a step tagged ESTIMATE. Every step of DE.05 is MEASURED.
        self.assertIn('sla.p95_latency_ms', self.by_id['IF-02']['estimate'])
        self.assertNotIn('sla.p95_latency_ms', self.by_id['IF-03']['estimate'])
        self.assertIn('p95_latency_ms', self.ext['EXT-01']['estimate'])
        self.assertIn('sum_p95_latency_ms', self.chains['CL-1']['estimate'])

    def test_a_bound_constant_gives_the_value_its_cite_and_the_estimate_mark(self):
        i = self.by_id['IF-01']
        self.assertEqual(i['sla']['availability_pct'], 99.0)
        self.assertEqual(i['sources']['sla.availability_pct'], [{'stage': 'requirements', 'id': 'PAR-002'}])
        self.assertIn('sla.availability_pct', i['estimate'])
        self.assertEqual(i['sla']['derivation_sources'], [{'kind': 'nfr', 'nfr_id': 'NFR-001'}, {'kind': 'nfr', 'nfr_id': 'NFR-002'}])
        self.assertEqual(i['sources']['sla.derivation_sources'],
                         [{'stage': 'requirements', 'id': 'PAR-001'}, {'stage': 'requirements', 'id': 'PAR-002'}])

    def test_retry_applies_only_where_the_spec_binds_it(self):
        self.assertEqual(self.by_id['IF-01']['retry']['max_attempts'], 3)
        self.assertEqual(self.by_id['IF-01']['retry']['backoff_ms'], 2000)
        self.assertIsNone(self.by_id['IF-01']['retry']['strategy'])
        self.assertIn('retry.strategy', self.by_id['IF-01']['estimate'])
        self.assertIsNone(self.by_id['IF-02']['retry'])
        for f in ('retry.max_attempts', 'retry.backoff_ms', 'retry.strategy', 'retry.retry_on'):
            self.assertIn(f, self.by_id['IF-02']['estimate'])

    def test_fields_with_no_source_in_the_five_stages_stay_empty(self):
        for i in self.doc['interfaces']:
            for f in ('timeout_ms', 'circuit_breaker', 'auth', 'error_handling'):
                self.assertIsNone(i[f], (i['interface_id'], f))
            self.assertIsNone(i['sla']['throughput_ceiling_rps'])
            self.assertIn('timeout_ms', i['estimate'])
            self.assertIn('error_handling.status_codes', i['estimate'])

    def test_form_pairs_and_failure_modes_come_from_form_function(self):
        self.assertEqual(self.by_id['IF-02']['form_pairs'], [['FR.02', 'FR.03'], ['FR.02', 'FR.04']])
        self.assertEqual(self.by_id['IF-02']['sources']['form_pairs'], [{'stage': 'form-function', 'id': 'IF-02'}])
        self.assertEqual(self.by_id['IF-02']['failure_modes'], ['FM.01'])
        self.assertEqual(self.ext['EXT-01']['failure_modes'], ['FM.02'])
        self.assertEqual(self.ext['EXT-02']['form_pairs'], [])
        self.assertIn('form_pairs', self.ext['EXT-02']['estimate'])

    def test_criticality_is_marked_estimate_when_the_n2_basis_is_a_placeholder(self):
        self.assertIn('criticality', self.by_id['IF-01']['estimate'])
        self.assertNotIn('criticality', self.by_id['IF-02']['estimate'])

    def test_payload_holds_the_n2_flows_and_records(self):
        self.assertEqual(self.by_id['IF-03']['payload'], {'flows': ['DE.05', 'DE.06'], 'records': ['tools']})
        self.assertEqual(self.by_id['IF-04']['payload']['records'], ['fees'])

    def test_champion_and_due_dates_exist_and_stay_empty(self):
        for rec in self.doc['interfaces'] + self.doc['external_interfaces']:
            self.assertIsNone(rec['champion'])
            self.assertEqual(rec['due_dates'], {'estimate_update': None, 'actual': None})
            self.assertIn('champion', rec['estimate'])

    def test_a_chain_with_a_hop_without_p95_reads_not_known(self):
        c = self.chains['SF-1']
        self.assertIsNone(c['sum_p95_latency_ms'])
        self.assertIsNone(c['budget_ok'])
        self.assertEqual(c['hops_without_p95'], ['IF-01'])
        self.assertEqual(c['user_facing_nfr_p95_ms'], 1500)
        self.assertEqual(self.chains['CL-1']['sum_p95_latency_ms'], 750)
        self.assertIs(self.chains['CL-1']['budget_ok'], True)

    def test_the_budget_allocation_per_subsystem(self):
        b = self.budgets['BA.1']
        self.assertEqual(b['target'], 1500)
        self.assertEqual(b['per_subsystem'], {'SS.1': None, 'SS.2': None, 'SS.3': 350})
        self.assertIsNone(b['true_total'])
        self.assertEqual(self.budgets['BA.2']['target'], 0.99)
        self.assertIsNone(self.budgets['BA.3']['target'])
        self.assertIn('target', self.budgets['BA.3']['estimate'])

    def test_the_subsystems_follow_the_map_and_the_external_tab_comes_last(self):
        self.assertEqual([(s['id'], s['tab']) for s in self.doc['subsystems']],
                         [('SS.1', 'SS.1 Members'), ('SS.2', 'SS.2 Lending'), ('SS.3', 'SS.3 Repairs'), ('EXT', 'EXT Outside parties')])


class BuildRefusals(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_a_missing_upstream_stage_is_bad_input_and_writes_nothing(self):
        r = build(self.tmp / 'out', skip=('data-flows',))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('data-flows', r.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_a_binding_to_a_constant_that_does_not_exist_names_it_and_writes_nothing(self):
        spec = load(SPEC)
        spec['values'][0]['constant'] = 'PAR-099'
        dump(self.tmp / 'spec.json', spec)
        r = build(self.tmp / 'out', spec=self.tmp / 'spec.json')
        self.assertEqual(r.returncode, 2)
        self.assertIn('PAR-099', r.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_a_group_in_two_subsystems_is_bad_input(self):
        smap = load(MAP)
        smap['subsystems'][1]['groups'].append('F.1')
        dump(self.tmp / 'map.json', smap)
        r = build(self.tmp / 'out', smap=self.tmp / 'map.json')
        self.assertEqual(r.returncode, 2)
        self.assertIn('F.1', r.stderr)

    def test_it_never_overwrites(self):
        self.assertEqual(build(self.tmp / 'out').returncode, 0)
        again = build(self.tmp / 'out')
        self.assertEqual(again.returncode, 2)
        self.assertIn('refusing to overwrite', again.stderr)


class BuildInputs(unittest.TestCase):
    """The build reads the files the upstream stages write, and refuses an allocation that holds no interface lists."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def upstream_with(self, stage, folder):
        return [x for s in STAGES for x in ('--upstream', f'{s}={folder if s == stage else UP / s}')]

    def build_with(self, stage, folder, spec=SPEC):
        return run('build', *self.upstream_with(stage, folder), '--spec', spec, '--subsystem-map', MAP,
                   '--out-dir', self.tmp / 'out', '--stamp', STAMP)

    def allocation_without(self, *keys):
        folder = self.tmp / 'form-function'
        shutil.copytree(UP / 'form-function', folder)
        path = next(folder.glob('requirement-allocation-*.json'))
        doc = load(path)
        for k in keys:
            doc.pop(k)
        dump(path, doc)
        return folder

    def test_a_binding_index_below_the_list_start_is_bad_input_and_writes_nothing(self):
        spec = load(SPEC)
        next(b for b in spec['values'] if b['constant'] == 'PAR-003' and 'index' in b)['index'] = -3
        dump(self.tmp / 'spec.json', spec)
        r = build(self.tmp / 'out', spec=self.tmp / 'spec.json')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('index', r.stderr)
        self.assertNotIn('Traceback', r.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_a_binding_index_that_is_not_a_whole_number_is_bad_input_and_writes_nothing(self):
        spec = load(SPEC)
        next(b for b in spec['values'] if b['constant'] == 'PAR-003' and 'index' in b)['index'] = 0.5
        dump(self.tmp / 'spec.json', spec)
        r = build(self.tmp / 'out', spec=self.tmp / 'spec.json')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('index', r.stderr)
        self.assertNotIn('Traceback', r.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_an_allocation_with_no_internal_interfaces_list_is_bad_input_and_writes_nothing(self):
        r = self.build_with('form-function', self.allocation_without('internal_interfaces'))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('internal_interfaces', r.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_an_allocation_with_no_external_exchanges_list_is_bad_input_and_writes_nothing(self):
        r = self.build_with('form-function', self.allocation_without('external_exchanges'))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('external_exchanges', r.stderr)
        self.assertFalse((self.tmp / 'out').exists())

    def test_the_build_reads_the_unstamped_file_names_the_upstream_stages_write(self):
        folders = {}
        for stage, renames in (('data-flows', {'data-flows-v1-': 'data-flows-v1'}),
                               ('requirements', {'constants-': 'constants', 'requirements-': 'requirements'})):
            folders[stage] = self.tmp / stage
            shutil.copytree(UP / stage, folders[stage])
            for path in sorted(folders[stage].glob('*.json')):
                for old, new in renames.items():
                    if path.name.startswith(old):
                        path.rename(path.with_name(new + '.json'))
        args = [x for s in STAGES for x in ('--upstream', f'{s}={folders.get(s, UP / s)}')]
        r = run('build', *args, '--spec', SPEC, '--subsystem-map', MAP, '--out-dir', self.tmp / 'out', '--stamp', STAMP)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_check_fails_a_matrix_in_which_no_interface_has_a_form_pair(self):
        folder = self.tmp / 'form-function'
        shutil.copytree(UP / 'form-function', folder)
        path = next(folder.glob('requirement-allocation-*.json'))
        alloc = load(path)
        for key in ('internal_interfaces', 'external_exchanges'):
            for x in alloc[key]:
                x['form_pairs'] = []
        dump(path, alloc)
        built = self.build_with('form-function', folder)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        out, report = self.tmp / 'out', self.tmp / 'report.json'
        r = run('check', '--copy', out / f'interface-specs-v1-{STAMP}.json', '--report', report,
                *self.upstream_with('form-function', folder), '--subsystem-map', MAP,
                '--workbook', out / f'interface-matrix-{STAMP}.xlsx', '--markdown', out / f'interface-matrix-{STAMP}.md')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        failing = [x for x in load(report)['rules'] if x['status'] == 'fail']
        self.assertTrue(any('form pair' in ' '.join(map(str, x.get('evidence') or [])) for x in failing), failing)


class TheRules(Built):
    def test_the_built_fixture_passes_every_rule(self):
        self.assertEqual(self.failing(self.rules()), {})

    def test_the_rule_list(self):
        self.assertEqual(sorted(self.rules()), sorted(
            ['IM.S1', 'IM.S1.baseline', 'IM.S1.root']
            + [f'IM.R{n}' for n in range(1, 9)] + ['IM.R12', 'IM.R14', 'IM.R15', 'IM.R16']
            + [x for n in (9, 10, 11, 13) for x in (f'IM.R{n}', f'IM.R{n}.baseline')]))

    def test_each_negative_fixture_fails_its_rule(self):
        for name in ('hard-coded-cite', 'value-without-source', 'chain-sum-number'):
            with self.subTest(name=name):
                neg = load(FIX / 'negative' / f'{name}.json')
                failing = self.failing(self.rules(patch(self.doc, neg['patch'])))
                self.assertIn(neg['rule'] + '.baseline', failing, failing)
                self.assertIn(neg['record'], failing[neg['rule'] + '.baseline'])

    def test_a_record_of_the_open_change_fails_the_record_rule(self):
        neg = load(FIX / 'negative' / 'hard-coded-cite.json')
        failing = self.failing(self.rules(patch(self.doc, neg['patch']), changed=['IF-02']))
        self.assertEqual(failing['IM.R9'], ['IF-02'])
        self.assertNotIn('IM.R9.baseline', failing)

    def test_the_workbook_with_one_row_fewer_fails_r12(self):
        neg = load(FIX / 'negative' / 'workbook-one-row-fewer.json')
        wb = openpyxl.load_workbook(self.xlsx_path)
        ws = wb[neg['workbook']['delete_last_row_of_tab']]
        last = max(r for r in range(4, ws.max_row + 1) if ws.cell(r, 14).value or ws.cell(r, 15).value)
        ws.delete_rows(last)
        short = self.tmp / 'short.xlsx'
        wb.save(short)
        failing = self.failing(self.rules(workbook=str(short)))
        self.assertEqual(list(failing), [neg['rule']])
        self.assertTrue(any(neg['record'] in e for e in failing[neg['rule']]), failing)

    def test_a_changed_system_header_fails_r12(self):
        wb = openpyxl.load_workbook(self.xlsx_path)
        wb['System'].cell(3, 5, 'Wrong total')
        bad = self.tmp / 'short.xlsx'
        wb.save(bad)
        failing = self.failing(self.rules(workbook=str(bad)))
        self.assertEqual(list(failing), ['IM.R12'])
        self.assertIn('System: the header row is not in the column order', failing['IM.R12'])

    def test_r9_fails_a_cite_to_an_id_of_another_stage(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'][0]['sources']['sla.availability_pct'] = [{'stage': 'data-flows', 'id': 'PAR-002'}]
        self.assertIn('IF-01', self.failing(self.rules(doc))['IM.R9.baseline'])

    def test_r9_fails_a_form_pair_that_form_function_does_not_hold(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'][0]['form_pairs'].append(['FR.01', 'FR.99'])
        self.assertIn('IF-01', self.failing(self.rules(doc))['IM.R9.baseline'])

    def test_r9_takes_a_form_pair_with_an_empty_end_as_no_cite(self):
        # form-function writes [null, FR.nn] when the outside party has no form. Null is no cite, so it cannot fail.
        doc = copy.deepcopy(self.doc)
        doc['external_interfaces'][1]['form_pairs'] = [[None, 'FR.02']]
        doc['external_interfaces'][1]['sources']['form_pairs'] = [{'stage': 'form-function', 'id': 'EXT-01'}]
        self.assertNotIn('IM.R9.baseline', self.failing(self.rules(doc, workbook=None, markdown=None)))

    def test_r10_fails_an_empty_value_without_the_estimate_mark(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'][2]['estimate'].remove('timeout_ms')
        self.assertIn('IF-03', self.failing(self.rules(doc))['IM.R10.baseline'])

    def test_a_budget_row_cites_its_constant_even_when_the_constant_holds_no_number(self):
        b = self.budgets['BA.3']
        self.assertEqual(b['constant'], 'PAR-004')
        self.assertEqual(b['sources']['constant'], [{'stage': 'requirements', 'id': 'PAR-004'}])

    def test_r10_fails_a_record_that_cites_nothing(self):
        doc = copy.deepcopy(self.doc)
        b = doc['budget_allocation'][2]
        b['constant'], b['sources'] = None, {}
        b['estimate'].append('constant')
        self.assertIn('BA.3', self.failing(self.rules(doc, workbook=None, markdown=None))['IM.R10.baseline'])

    def test_r8_fails_a_connected_form_pair_with_no_row(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'][1]['form_pairs'].pop()
        failing = self.failing(self.rules(doc))
        self.assertTrue(any('IF-02' in e and 'FR.04' in e for e in failing['IM.R8']), failing)

    def test_r16_fails_an_n2_interface_with_no_spec_and_r2_fails_its_missing_group(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'] = [i for i in doc['interfaces'] if i['interface_id'] != 'IF-04']
        doc['chain_budgets'] = [c for c in doc['chain_budgets'] if c['chain_id'] != 'CL-1']
        failing = self.failing(self.rules(doc, workbook=None, markdown=None))
        self.assertTrue(any(e.startswith('IF-04 ') for e in failing['IM.R16']), failing)
        self.assertTrue(any(e.startswith('CL-1 ') for e in failing['IM.R16']), failing)
        self.assertIn('IF-04', failing['IM.R2'])
        self.assertIn('IF-04', failing['IM.R3'])

    def test_r4_fails_an_external_interface_with_no_group(self):
        doc = copy.deepcopy(self.doc)
        doc['external_interfaces'].pop()
        self.assertIn('EXT-03', self.failing(self.rules(doc, workbook=None, markdown=None))['IM.R4'])

    def test_r6_and_r7_judge_the_matrix_rows(self):
        doc = copy.deepcopy(self.doc)
        del doc['interfaces'][1]['sources']['criticality']
        doc['interfaces'][1]['estimate'].remove('auth')
        failing = self.failing(self.rules(doc, workbook=None, markdown=None))
        self.assertTrue(any('IF-02' in e and 'Criticality' in e for e in failing['IM.R6']), failing)
        self.assertTrue(any('IF-02' in e and 'Auth' in e for e in failing['IM.R7']), failing)

    def test_r2_to_r4_fail_when_the_file_holds_no_subsystems(self):
        # With no subsystems every row falls on no tab. A group on no tab is no group on the tab of its provider.
        doc = copy.deepcopy(self.doc)
        del doc['subsystems']
        failing = self.failing(self.rules(doc, workbook=None, markdown=None, smap=None))
        self.assertIn('IF-01', failing['IM.R2'])
        self.assertIn('IF-01', failing['IM.R3'])
        self.assertIn('EXT-01', failing['IM.R4'])

    def test_r1_and_r5_judge_the_shape_of_each_row(self):
        tabs = IM.matrix_rows(self.doc)
        row = tabs['SS.2'][0]
        row['provided_to'] = ['SS.2', 'SS.9']
        report = SC.Report('interface-matrix', str(SCRIPT), str(self.json_path))
        IM.row_rules(report, self.doc, (tabs, self.upstream()))
        failing = self.failing({r['rule_id']: r for r in report.rules})
        self.assertTrue(any('SS.9' in e for e in failing['IM.R1']), failing)
        self.assertTrue(any('SS.2' in e for e in failing['IM.R5']), failing)

    def test_r11_fails_a_wrong_sum_and_a_wrong_budget_flag(self):
        doc = copy.deepcopy(self.doc)
        doc['chain_budgets'][1]['sum_p95_latency_ms'] = 700
        self.assertIn('CL-1', self.failing(self.rules(doc))['IM.R11.baseline'])
        doc = copy.deepcopy(self.doc)
        doc['chain_budgets'][1]['budget_ok'] = False
        self.assertIn('CL-1', self.failing(self.rules(doc))['IM.R11.baseline'])

    def test_r11_counts_each_hop_each_time_it_occurs(self):
        doc = copy.deepcopy(self.doc)
        c = doc['chain_budgets'][1]
        c['hops'] = ['IF-02', 'IF-03', 'IF-02']
        c['sum_p95_latency_ms'] = 1150
        c['budget_ok'] = True
        self.assertNotIn('IM.R11.baseline', self.failing(self.rules(doc, workbook=None, markdown=None)))

    def test_r13_fails_a_record_without_the_champion_field(self):
        doc = copy.deepcopy(self.doc)
        del doc['external_interfaces'][0]['champion']
        self.assertIn('EXT-01', self.failing(self.rules(doc, workbook=None, markdown=None))['IM.R13.baseline'])

    def test_r15_fails_subsystems_that_differ_from_the_map(self):
        smap = load(MAP)
        smap['subsystems'][0]['name'] = 'Member desk'
        self.assertTrue(any(e.startswith('SS.1:') for e in self.failing(self.rules(smap=smap))['IM.R15']))

    def test_s1_fails_a_wrong_type_an_enum_value_outside_the_list_and_a_missing_field(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'][0]['sla']['availability_pct'] = 'high'
        doc['interfaces'][1]['sync_style'] = 'chatty'
        del doc['interfaces'][2]['timeout_ms']
        failing = self.failing(self.rules(doc, workbook=None, markdown=None))
        self.assertEqual(set(failing['IM.S1.baseline']) >= {'IF-01', 'IF-02', 'IF-03'}, True, failing)

    def test_s1_lets_an_empty_value_pass_only_with_the_estimate_mark(self):
        doc = copy.deepcopy(self.doc)
        doc['interfaces'][3]['estimate'].remove('sla.p95_latency_ms')
        failing = self.failing(self.rules(doc, workbook=None, markdown=None))
        self.assertIn('IF-04', failing['IM.S1.baseline'])

    def test_a_missing_input_is_not_run_never_a_pass(self):
        rules = self.rules(skip=('form-function',), workbook=None, markdown=None, smap=None)
        for rid in ('IM.R8', 'IM.R9.baseline', 'IM.R12', 'IM.R14', 'IM.R15'):
            self.assertEqual((rules[rid]['status'], rules[rid].get('not_run')), ('fail', True), rid)


class TheWorkbook(Built):
    HEAD = ['SS.1 Members', 'SS.2 Lending', 'SS.3 Repairs', 'EXT Outside parties', 'Value', 'Units', 'Provisional',
            'Updated', 'Source', 'Owner', 'Review Due', 'Target Date', 'Item #', 'Group', 'Item']

    def test_the_tab_list(self):
        wb = openpyxl.load_workbook(self.xlsx_path)
        self.assertEqual(wb.sheetnames, ['Instructions', 'System', 'SS.1 Members', 'SS.2 Lending', 'SS.3 Repairs', 'EXT Outside parties'])

    def test_the_column_order_of_each_subsystem_tab(self):
        wb = openpyxl.load_workbook(self.xlsx_path)
        for name in wb.sheetnames[2:]:
            ws = wb[name]
            head = [ws.cell(3, c).value for c in range(1, ws.max_column + 1)]
            self.assertEqual(head, self.HEAD, name)

    def test_the_column_order_of_the_system_tab(self):
        ws = openpyxl.load_workbook(self.xlsx_path)['System']
        head = [ws.cell(3, c).value for c in range(1, ws.max_column + 1)]
        self.assertEqual(head, ['System', 'SS.1 Members', 'SS.2 Lending', 'SS.3 Repairs', 'Calculated Total',
                                'Reported Total', 'Target Budget', 'Units', 'Provisional', 'Updated', 'Source',
                                'Owner', 'Over Target', 'Item #', 'Shared Resource'])

    def test_the_system_budget_formula_and_values_follow_their_headers(self):
        ws = openpyxl.load_workbook(self.xlsx_path)['System']
        self.assertEqual([ws.cell(4, c).value for c in (5, 7, 8, 15)],
                         ['=MAX(B4:D4)', 1500, 'ms', 'Latency p95 of a member request'])
        self.assertEqual(ws.cell(4, 11).value, 'requirements PAR-001')
        self.assertEqual(ws.cell(6, 7).value, None)
        self.assertEqual(ws.cell(6, 9).value, 'X')
        self.assertEqual(ws.cell(6, 13).value, 'not known')

    def test_the_rows_per_tab(self):
        wb = openpyxl.load_workbook(self.xlsx_path)
        counts = {}
        for name in wb.sheetnames[2:]:
            ws = wb[name]
            counts[name] = sum(1 for r in range(4, ws.max_row + 1) if ws.cell(r, 14).value or ws.cell(r, 15).value)
        self.assertEqual(counts, {'SS.1 Members': 29, 'SS.2 Lending': 65, 'SS.3 Repairs': 29, 'EXT Outside parties': 18})

    def test_a_group_row_marks_the_consumer_and_a_spec_row_carries_value_units_estimate_and_source(self):
        ws = openpyxl.load_workbook(self.xlsx_path)['SS.2 Lending']
        rows = {ws.cell(r, 14).value or ws.cell(r, 15).value: r for r in range(4, ws.max_row + 1)}
        group = rows['IF-02 loan record']
        self.assertEqual(ws.cell(group, 3).value, 'Provided To')
        p95 = next(r for r in range(group, group + 30) if ws.cell(r, 15).value == 'Response time, p95')
        self.assertEqual([ws.cell(p95, c).value for c in (5, 6, 7, 9)], [400, 'ms', 'X', 'data-flows DE.03'])
        auth = next(r for r in range(group, group + 30) if ws.cell(r, 15).value == 'Auth')
        self.assertEqual([ws.cell(auth, c).value for c in (5, 7)], [None, 'X'])
        received = rows['Received: IF-01 member approved']
        self.assertEqual(ws.cell(received, 1).value, 'Received From')

    def test_the_markdown_lists_each_interface_chain_and_count(self):
        text = self.md_path.read_text()
        for i in ('IF-01', 'IF-04', 'EXT-03', 'SF-1', 'CL-1'):
            self.assertIn(f'| {i} ', text)
        self.assertIn('| SF-1 Sign up, then borrow | 2 | not known | 1500 | not known | IF-01 |', text)
        self.assertIn('| CL-1 Return and lend again | 2 | 750 | 1500 | yes | none |', text)

    def test_r14_fails_a_markdown_with_a_wrong_count(self):
        text = self.md_path.read_text().replace('| Interfaces | 4 |', '| Interfaces | 5 |')
        bad = self.tmp / 'bad.md'
        bad.write_text(text)
        self.assertIn('IM.R14', self.failing(self.rules(markdown=str(bad))))

    def test_r14_fails_a_markdown_that_writes_a_number_for_a_chain_not_known(self):
        text = self.md_path.read_text().replace('| SF-1 Sign up, then borrow | 2 | not known |', '| SF-1 Sign up, then borrow | 2 | 400 |')
        bad = self.tmp / 'bad2.md'
        bad.write_text(text)
        self.assertTrue(any('SF-1' in e for e in self.failing(self.rules(markdown=str(bad)))['IM.R14']))

    def test_export_builds_the_same_workbook_and_markdown_from_the_json_alone(self):
        out = self.tmp / 'again'
        r = run('export', '--copy', self.json_path, '--out-dir', out, '--stamp', '20261101T130000Z')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        md = (out / 'interface-matrix-20261101T130000Z.md').read_text()
        self.assertEqual(md, self.md_path.read_text())
        a = openpyxl.load_workbook(self.xlsx_path)
        b = openpyxl.load_workbook(out / 'interface-matrix-20261101T130000Z.xlsx')
        for name in a.sheetnames:
            self.assertEqual([[c.value for c in row] for row in a[name].iter_rows()],
                             [[c.value for c in row] for row in b[name].iter_rows()], name)


class AnotherSubsystemMap(unittest.TestCase):
    """Two function groups in one subsystem. An interface inside one subsystem provides to no other tab."""

    def test_an_interface_inside_one_subsystem_gets_a_group_row_and_no_received_row(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        dump(tmp / 'map.json', {'_schema': 'prd.subsystem-map.v1', 'subsystems': [
            {'id': 'SS.1', 'name': 'Members', 'groups': ['F.1']}, {'id': 'SS.2', 'name': 'Tools', 'groups': ['F.2', 'F.3']}]})
        r = build(tmp / 'out', smap=tmp / 'map.json')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc = load(tmp / 'out' / f'interface-specs-v1-{STAMP}.json')
        tabs = IM.matrix_rows(doc)
        groups = [row for row in tabs['SS.2'] if row['kind'] == 'group' and row['label'].startswith('IF-02 ')]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]['provided_to'], [])
        self.assertFalse(any(row['label'].startswith('Received: IF-02 ') for t in tabs.values() for row in t))
        check = run('check', '--copy', tmp / 'out' / f'interface-specs-v1-{STAMP}.json', '--report', tmp / 'report.json',
                    *upstream_args(), '--subsystem-map', tmp / 'map.json',
                    '--workbook', tmp / 'out' / f'interface-matrix-{STAMP}.xlsx', '--markdown', tmp / 'out' / f'interface-matrix-{STAMP}.md')
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)


if __name__ == '__main__':
    unittest.main()
