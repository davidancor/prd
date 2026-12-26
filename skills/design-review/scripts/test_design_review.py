#!/usr/bin/env python3
"""Tests of prd:design-review: the rule files, the record names, prepare, check and build.

Run: python3 -m pytest skills/design-review/scripts -q -p no:cacheprovider
"""
import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = HERE / 'design_review.py'
FIX = HERE / 'fixtures' / 'tools'
NEG = HERE / 'fixtures' / 'negative'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402
import design_review as DR  # noqa: E402

STAGES = {'class-model': 'class-model-v1-tools.json', 'data-schema': 'data-schema-v1-tools.json',
          'api-design': 'api-design-v1-tools.json', 'decomposition': 'decomposition-functions-v1-tools.json'}
AUTHOR = 'session-author-1'
GOOD = FIX / 'design-review-v1-tools.json'
STAMP = datetime.datetime(2026, 11, 17, tzinfo=datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def name(kind, n=0):
    """A temp file name built from the stamp, so no shipped file needs to carry it."""
    return f'design-review-{kind}-{STAMP[:-1]}{n}Z.' + ('md' if kind == 'markdown' else 'json')


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


FLOWS = 'data-flows-v1-tools.json'


def stage_args(folder=FIX, stages=STAGES, **opts):
    sessions = opts.get('sessions', True)
    context = opts.get('context', True)
    out = []
    for stage, file in stages.items():
        out += ['--stage', f'{stage}={Path(folder) / file}']
        if sessions:
            out += ['--author-session', f'{stage}={AUTHOR}']
    if context:
        out += ['--context', f'data-flows={Path(folder) / FLOWS}']
    return out


def prepare(tmp, **kw):
    packet = Path(tmp) / name('packet')
    r = run('prepare', *stage_args(**kw), '--out', packet)
    assert r.returncode == 0, r.stderr
    return packet


def check(*pos, **opts):
    tmp, findings, packet = pos
    markdown = opts.get('markdown')
    n = opts.get('n', 0)
    report = Path(tmp) / name('report', n)
    args = ['check', '--findings', findings, '--packet', packet, '--report', report]
    if markdown:
        args += ['--markdown', markdown]
    r = run(*args)
    doc = json.loads(report.read_text()) if report.exists() else None
    return r, doc


def failing(doc):
    return sorted(r['rule_id'] for r in doc['rules'] if r['status'] == 'fail')


def rows(packet, rule_id):
    doc = json.loads(Path(packet).read_text())
    rule = next(r for r in doc['rules'] if r['rule_id'] == rule_id)
    return [(row['stage'], row['record']) for row in rule['rows']]


def write(tmp, doc, n=0):
    p = Path(tmp) / name('findings', n)
    p.write_text(json.dumps(doc, indent=1))
    return p


def good():
    return json.loads(GOOD.read_text())


class Rules(unittest.TestCase):
    def test_the_three_files_hold_48_rules_with_unique_ids(self):
        ids = [r['rule_id'] for r in DR.load_rules()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sum(i.startswith('DR.N') for i in ids), 12)
        self.assertEqual(sum(i.startswith('DR.C') for i in ids), 20)
        self.assertEqual(sum(i.startswith('DR.S') for i in ids), 16)

    def test_each_rule_has_a_title_a_test_a_break_a_fix_and_reads(self):
        for r in DR.load_rules():
            for key in ('title', 'test', 'break', 'fix', 'reads'):
                self.assertTrue(r[key], f'{r["rule_id"]} has no {key}')

    def test_each_read_names_a_known_stage_and_kind(self):
        for r in DR.load_rules():
            for read in r['reads']:
                self.assertIn(read['kind'], DR.KINDS[read['stage']], r['rule_id'])

    def test_six_rules_need_the_data_flows_as_context(self):
        need = sorted(r['rule_id'] for r in DR.load_rules() if r['context'])
        self.assertEqual(need, ['DR.C14', 'DR.C17', 'DR.N5', 'DR.N6', 'DR.S12', 'DR.S14'])
        for r in DR.load_rules():
            self.assertTrue(set(r['context']) <= set(DR.CONTEXTS), r['rule_id'])

    def test_a_context_line_with_an_unknown_input_stops_the_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in DR.RULE_FILES:
                shutil.copy(SKILL / 'references' / f, Path(tmp) / f)
            p = Path(tmp) / 'rules-schema.md'
            text = p.read_text()
            p.write_text(text.replace('- Context: `data-flows`', '- Context: `use-cases`', 1))
            with self.assertRaises(SC.BadInput) as e:
                DR.load_rules(Path(tmp))
            self.assertIn('DR.S12', str(e.exception))

    def test_a_rule_id_matches_its_file(self):
        prefix = {'rules-names.md': 'DR.N', 'rules-classes.md': 'DR.C', 'rules-schema.md': 'DR.S'}
        for r in DR.load_rules():
            self.assertTrue(r['rule_id'].startswith(prefix[r['file']]), r['rule_id'])

    def test_a_rule_with_no_reads_line_stops_the_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in DR.RULE_FILES:
                shutil.copy(SKILL / 'references' / f, Path(tmp) / f)
            p = Path(tmp) / 'rules-names.md'
            p.write_text(p.read_text().replace('- Reads: `api-design:errors`\n', ''))
            with self.assertRaises(SC.BadInput) as e:
                DR.load_rules(Path(tmp))
            self.assertIn('DR.N12', str(e.exception))

    def test_a_reads_line_with_an_unknown_kind_stops_the_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in DR.RULE_FILES:
                shutil.copy(SKILL / 'references' / f, Path(tmp) / f)
            p = Path(tmp) / 'rules-schema.md'
            p.write_text(p.read_text().replace('`data-schema:tables{status=proposed}`', '`data-schema:views`'))
            with self.assertRaises(SC.BadInput) as e:
                DR.load_rules(Path(tmp))
            self.assertIn('DR.S12', str(e.exception))


class Records(unittest.TestCase):
    def test_a_record_with_an_id_is_named_by_it(self):
        recs = DR.extract('data-schema', json.loads((FIX / STAGES['data-schema']).read_text()))
        self.assertIn('CO.02.04', recs['columns'])
        self.assertIn('TB.02', recs['tables'])

    def test_a_record_with_no_id_is_named_by_its_parent_and_its_name(self):
        doc = json.loads((FIX / STAGES['data-schema']).read_text())
        for c in doc['tables'][0]['columns']:
            del c['id']
        recs = DR.extract('data-schema', doc)
        self.assertIn('TB.01#email', recs['columns'])
        api = json.loads((FIX / STAGES['api-design']).read_text())
        del api['exclusions'][0]['id']
        self.assertIn('exclusions#DE.05', DR.extract('api-design', api)['exclusions'])
        cm = json.loads((FIX / STAGES['class-model']).read_text())
        del cm['value_objects'][0]['id']
        self.assertIn('value_objects#Fault note', DR.extract('class-model', cm)['value_objects'])

    def test_two_records_with_one_name_get_two_names(self):
        doc = json.loads((FIX / STAGES['data-schema']).read_text())
        cols = doc['tables'][0]['columns']
        for c in cols:
            del c['id']
        cols.append(dict(cols[1]))
        recs = DR.extract('data-schema', doc)['columns']
        self.assertIn('TB.01#email', recs)
        self.assertIn('TB.01#email~2', recs)

    def test_links_name_the_records_a_record_cites(self):
        ds = DR.extract('data-schema', json.loads((FIX / STAGES['data-schema']).read_text()))
        self.assertEqual(ds['columns']['CO.02.03']['links'], ['AT.02.02'])
        self.assertEqual(ds['columns']['CO.02.02']['links'], ['AS.01'])
        self.assertEqual(ds['tables']['TB.02']['links'], ['CL.02'])
        api = DR.extract('api-design', json.loads((FIX / STAGES['api-design']).read_text()))
        self.assertEqual(api['operations']['API.01']['links'], ['CL.02'])
        self.assertEqual(api['schemas']['SC.01']['links'], ['CL.02'])

    def test_a_field_path_reads_a_nested_value(self):
        raw = DR.extract('api-design', json.loads((FIX / STAGES['api-design']).read_text()))['operations']['API.03']['raw']
        self.assertEqual(DR.field_value(raw, 'trace.flows'), [])
        self.assertEqual(DR.field_value(raw, 'request.fields'), [])
        self.assertIs(DR.field_value(raw, 'trace.missing'), DR.MISSING)


class Filters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.packet = prepare(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_filter_keeps_the_records_whose_field_holds_a_value(self):
        self.assertEqual(rows(self.packet, 'DR.C10'), [('class-model', 'AT.01.02'), ('class-model', 'AT.02.01'),
                                                       ('class-model', 'AT.02.02')])
        self.assertEqual(rows(self.packet, 'DR.S5'), [('data-schema', 'CO.01.03'), ('data-schema', 'CO.02.03')])

    def test_the_named_filters(self):
        self.assertEqual(rows(self.packet, 'DR.S8'), [('data-schema', 'CO.02.04')])
        self.assertEqual(rows(self.packet, 'DR.C18'), [('api-design', 'API.03')])
        self.assertEqual(rows(self.packet, 'DR.S15'), [('data-schema', 'CO.02.02')])
        self.assertEqual(rows(self.packet, 'DR.C16'), [('api-design', 'API.02')])

    def test_a_filter_reads_the_type_family_and_the_built_mark(self):
        moved = Path(self.tmp.name) / 'moved'
        shutil.copytree(FIX, moved)
        ds = json.loads((moved / STAGES['data-schema']).read_text())
        ds['tables'][0]['columns'] += [
            {'id': 'CO.01.04', 'name': 'nickname', 'sql_type': 'varchar(40)', 'nullable': True},
            {'id': 'CO.01.05', 'name': 'tags', 'sql_type': 'TEXT[]', 'nullable': True}]
        (moved / STAGES['data-schema']).write_text(json.dumps(ds))
        api = json.loads((moved / STAGES['api-design']).read_text())
        api['operations'][2]['status'] = 'built, not in the design'
        (moved / STAGES['api-design']).write_text(json.dumps(api))
        packet = Path(self.tmp.name) / name('packet', 2)
        r = run('prepare', *stage_args(moved), '--out', packet)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(('data-schema', 'CO.01.04'), rows(packet, 'DR.S6'))
        self.assertIn(('data-schema', 'CO.01.05'), rows(packet, 'DR.S9'))
        self.assertEqual(rows(packet, 'DR.C18'), [('api-design', 'API.03')])
        self.assertEqual(rows(packet, 'DR.C19'), [('api-design', 'API.02'), ('api-design', 'API.03')])

    def test_a_glob_value_matches_the_start_or_the_end_in_any_case(self):
        self.assertTrue(DR.keep({'t': 'VARCHAR(40)'}, [['t', ['varchar*']]]))
        self.assertTrue(DR.keep({'t': 'text[]'}, [['t', ['*[]']]]))
        self.assertFalse(DR.keep({'t': 'text'}, [['t', ['*[]']]]))
        self.assertTrue(DR.keep({'t': 'Date'}, [['t', ['date']]]))

    def test_a_rule_of_two_reads_lists_both(self):
        self.assertEqual(rows(self.packet, 'DR.N12'), [('api-design', 'ERR.01'), ('api-design', 'ERR.02')])
        got = rows(self.packet, 'DR.N10')
        self.assertIn(('class-model', 'OP.02.01'), got)
        self.assertIn(('api-design', 'API.01'), got)
        self.assertEqual(len(got), 5 + 3)


class Prepare(unittest.TestCase):
    def test_prepare_pins_each_stage_file_with_the_canonical_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(prepare(tmp).read_text())
            for sf in doc['stage_files']:
                want = SC.sha256_canonical(json.loads((FIX / STAGES[sf['stage']]).read_text()))
                self.assertEqual(sf['sha256'], want)
                self.assertEqual(sf['author_session'], AUTHOR)

    def test_the_packet_hash_leaves_out_the_paths_and_the_stamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            moved = Path(tmp) / 'moved'
            shutil.copytree(FIX, moved)
            a = json.loads(prepare(tmp).read_text())
            b_path = Path(tmp) / name('packet', 1)
            r = run('prepare', *stage_args(moved), '--out', b_path)
            self.assertEqual(r.returncode, 0, r.stderr)
            b = json.loads(b_path.read_text())
            self.assertNotEqual(a['stage_files'][0]['path'], b['stage_files'][0]['path'])
            self.assertEqual(DR.packet_sha256(a), DR.packet_sha256(b))
            self.assertEqual(DR.packet_sha256(a), good()['packet_sha256'])

    def test_a_rule_whose_stages_were_not_given_does_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = prepare(tmp, stages={'data-schema': STAGES['data-schema']})
            doc = json.loads(packet.read_text())
            by = {r['rule_id']: r for r in doc['rules']}
            self.assertIn('not given', by['DR.N1']['not_run'])
            self.assertNotIn('not_run', by['DR.S1'])
            self.assertTrue(by['DR.S1']['rows'])

    def test_a_rule_with_one_stage_missing_runs_and_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            stages = {k: v for k, v in STAGES.items() if k != 'decomposition'}
            doc = json.loads(prepare(tmp, stages=stages).read_text())
            rule = next(r for r in doc['rules'] if r['rule_id'] == 'DR.N1')
            self.assertNotIn('not_run', rule)
            self.assertEqual(rule['missing'], ['decomposition:functions'])

    def test_an_author_session_with_no_flag_stays_empty_and_is_marked_estimate(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(prepare(tmp, sessions=False).read_text())
            for sf in doc['stage_files']:
                self.assertEqual(sf['author_session'], '')
                self.assertEqual(sf['estimate'], ['author_session'])

    def test_prepare_reads_a_copy_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'copy'
            folder.mkdir()
            shutil.copy(FIX / STAGES['class-model'], folder / STAGES['class-model'])
            out = Path(tmp) / name('packet')
            r = run('prepare', '--stage', f'class-model={folder}', '--out', out)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(rows(out, 'DR.C1'))

    def test_prepare_refuses_an_unknown_stage_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / name('packet')
            r = run('prepare', '--stage', f'ffbd={FIX / STAGES["class-model"]}', '--out', out)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(out.exists())

    def test_prepare_refuses_a_stage_file_of_another_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / name('packet')
            r = run('prepare', '--stage', f'class-model={FIX / STAGES["data-schema"]}', '--out', out)
            self.assertEqual(r.returncode, 2)
            self.assertIn('class-model', r.stderr)
            self.assertFalse(out.exists())

    def test_prepare_prints_the_packet_hash_the_findings_file_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = Path(tmp) / name('packet')
            r = run('prepare', *stage_args(), '--out', packet)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f'packet_sha256 {DR.packet_sha256(json.loads(packet.read_text()))}', r.stdout)

    def test_the_packet_holds_each_flow_of_the_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(prepare(tmp).read_text())
            ctx = doc['context']['data-flows']
            self.assertEqual(ctx['sha256'], SC.sha256_canonical(json.loads((FIX / FLOWS).read_text())))
            flow = ctx['flows']['DE.03']
            self.assertEqual((flow['name'], flow['source'], flow['sink']), ('Loan checkout', 'EXT.01', 'P.1'))
            self.assertEqual(flow['fields'], ['tool_ref', 'due_on', 'remind_at', 'deposit'])
            self.assertEqual(flow['writes'], ['loans'])

    def test_a_rule_whose_context_was_not_given_does_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(prepare(tmp, context=False).read_text())
            by = {r['rule_id']: r for r in doc['rules']}
            self.assertEqual(by['DR.N5']['not_run'], 'context data-flows not given')
            self.assertNotIn('not_run', by['DR.N1'])
            self.assertNotIn('context', doc)

    def test_prepare_refuses_an_unknown_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / name('packet')
            r = run('prepare', *stage_args(context=False), '--context', f'use-cases={FIX / FLOWS}', '--out', out)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(out.exists())

    def test_prepare_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = prepare(tmp)
            r = run('prepare', *stage_args(), '--out', packet)
            self.assertEqual(r.returncode, 2)


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.packet = prepare(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def judge(self, doc, n=0, markdown=None):
        return check(self.tmp.name, write(self.tmp.name, doc, n), self.packet, markdown=markdown, n=n)

    def test_the_good_findings_fail_only_the_markdown_rule_with_no_markdown(self):
        r, doc = check(self.tmp.name, GOOD, self.packet)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(failing(doc), ['DR.K8'])
        k8 = next(x for x in doc['rules'] if x['rule_id'] == 'DR.K8')
        self.assertTrue(k8['not_run'])

    def test_the_good_findings_with_their_markdown_pass(self):
        md = Path(self.tmp.name) / name('markdown')
        b = run('build', '--findings', GOOD, '--packet', self.packet, '--out', md)
        self.assertEqual(b.returncode, 0, b.stderr)
        r, doc = check(self.tmp.name, GOOD, self.packet, markdown=md)
        self.assertEqual(r.returncode, 0, failing(doc))
        self.assertEqual(doc['verdict'], 'pass')
        ids = {x['rule_id'] for x in doc['rules']}
        self.assertTrue({f'DR.K{i}' for i in range(9)} <= ids)

    def test_each_hand_made_negative_fails_on_its_rule_only(self):
        cases = {'unknown-rule.json': 'DR.K1', 'quote-not-in-record.json': 'DR.K3', 'fix-in-output-file.json': 'DR.K4',
                 'collision-not-listed.json': 'DR.K5', 'rule-with-no-verdict.json': 'DR.K6',
                 'reviewer-is-author.json': 'DR.K7'}
        for n, (f, rule) in enumerate(sorted(cases.items())):
            r, doc = check(self.tmp.name, NEG / f, self.packet, n=n + 1)
            self.assertEqual(r.returncode, 1, f)
            self.assertEqual(failing(doc), sorted([rule, 'DR.K8']), f)

    def test_k2_fails_a_record_the_stage_file_lacks(self):
        doc = good()
        f = next(x for x in doc['findings'] if x['id'] == 'DF-5')
        f['records'].append('CO.09.09')
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K2', 'DR.K8'])
        k2 = next(x for x in rep['rules'] if x['rule_id'] == 'DR.K2')
        self.assertTrue(any('CO.09.09' in e for e in k2['evidence']))

    def test_k2_fails_a_record_outside_the_rows_of_its_rule(self):
        doc = good()
        f = next(x for x in doc['findings'] if x['id'] == 'DF-3')
        f['records'].append('AT.01.01')
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K2', 'DR.K8'])

    def test_k3_fails_a_field_the_record_lacks(self):
        doc = good()
        doc['findings'][0]['evidence'][0]['field'] = 'nickname'
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K3', 'DR.K8'])

    def test_k3_reads_the_narrowest_record_not_its_parent(self):
        doc = good()
        f = next(x for x in doc['findings'] if x['id'] == 'DF-3')
        f['evidence'][0] = {'record': 'AT.02.02', 'field': 'name', 'quote': 'due_on'}
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K3', 'DR.K8'])

    def test_k4_fails_upstream_of_an_unknown_stage_and_of_its_own_stage(self):
        for n, lands in enumerate(['upstream:shelf-plans', 'upstream:class-model', 'upstream:'], start=1):
            doc = good()
            f = next(x for x in doc['findings'] if x['id'] == 'DF-6')
            f['fix_lands'] = lands
            r, rep = self.judge(doc, n)
            self.assertIn('DR.K4', failing(rep), lands)

    def test_k4_passes_upstream_of_a_proposed_stage(self):
        doc = good()
        f = next(x for x in doc['findings'] if x['id'] == 'DF-4')
        self.assertEqual(f['stage'], 'data-schema')
        f['fix_lands'] = 'upstream:class-model'
        r, rep = self.judge(doc)
        self.assertNotIn('DR.K4', failing(rep))

    def test_k5_finds_a_pair_through_a_link(self):
        doc = good()
        doc['collisions'] = [c for c in doc['collisions'] if 'DF-4' not in c['findings']]
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K5', 'DR.K8'])
        k5 = next(x for x in rep['rules'] if x['rule_id'] == 'DR.K5')
        self.assertEqual(k5['evidence'], ['DF-3 and DF-4: class-model:upstream:data-flows, data-schema:spec'])

    def test_k5_does_not_pair_two_operations_that_only_cite_one_class(self):
        doc = good()
        a = next(x for x in doc['findings'] if x['id'] == 'DF-9')
        b = next(x for x in doc['findings'] if x['id'] == 'DF-10')
        self.assertNotEqual(DR.target(a), DR.target(b))
        r, rep = self.judge(doc)
        self.assertNotIn('DR.K5', failing(rep))

    def test_k5_passes_a_pair_marked_open(self):
        doc = good()
        self.assertTrue(any(c['ruling'] == 'open' for c in doc['collisions']))
        r, rep = self.judge(doc)
        self.assertNotIn('DR.K5', failing(rep))

    def test_k5_fails_a_row_that_names_an_unknown_finding(self):
        doc = good()
        doc['collisions'][0]['findings'].append('DF-99')
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K5', 'DR.K8'])

    def test_k5_needs_the_collision_table(self):
        doc = good()
        del doc['collisions']
        r, rep = self.judge(doc)
        self.assertIn('DR.K5', failing(rep))

    def test_k6_fails_a_count_that_differs_from_the_packet(self):
        doc = good()
        v = next(x for x in doc['verdicts'] if x['rule_id'] == 'DR.S2')
        v['records_judged'] += 1
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K6', 'DR.K8'])

    def test_k6_fails_a_verdict_that_does_not_match_the_findings(self):
        doc = good()
        v = next(x for x in doc['verdicts'] if x['rule_id'] == 'DR.S8')
        v['verdict'] = 'no_finding'
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K6', 'DR.K8'])

    def test_k6_does_not_run_a_rule_that_read_no_stage_file(self):
        stages = {k: v for k, v in STAGES.items() if k != 'api-design'}
        packet = Path(self.tmp.name) / name('packet', 5)
        self.assertEqual(run('prepare', *stage_args(stages=stages), '--out', packet).returncode, 0)
        doc = good()
        doc['packet_sha256'] = DR.packet_sha256(json.loads(packet.read_text()))
        r, rep = check(self.tmp.name, write(self.tmp.name, doc), packet)
        nr = next(x for x in rep['rules'] if x['rule_id'] == 'DR.K6.not_run')
        self.assertTrue(nr['not_run'])
        self.assertTrue(any('DR.N11' in e for e in nr['evidence']))

    def test_k7_fails_an_empty_author_session(self):
        packet = Path(self.tmp.name) / name('packet', 6)
        self.assertEqual(run('prepare', *stage_args(sessions=False), '--out', packet).returncode, 0)
        doc = good()
        doc['packet_sha256'] = DR.packet_sha256(json.loads(packet.read_text()))
        r, rep = check(self.tmp.name, write(self.tmp.name, doc), packet)
        self.assertEqual(failing(rep), ['DR.K7', 'DR.K8'])
        k7 = next(x for x in rep['rules'] if x['rule_id'] == 'DR.K7')
        self.assertIn('class-model: no author session', k7['evidence'])

    def test_k7_fails_an_empty_reviewer_session(self):
        doc = good()
        doc['reviewer_session'] = ''
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K7', 'DR.K8'])

    def test_k0_fails_a_file_that_breaks_the_schema(self):
        doc = good()
        doc['findings'][0]['severity'] = 'urgent'
        r, rep = self.judge(doc)
        self.assertEqual(failing(rep), ['DR.K0', 'DR.K8'])

    def test_check_refuses_a_packet_of_another_hash(self):
        doc = good()
        doc['packet_sha256'] = '0' * 64
        r, rep = self.judge(doc)
        self.assertEqual(r.returncode, 2)
        self.assertIsNone(rep)

    def test_check_refuses_a_stage_file_that_changed_after_prepare(self):
        moved = Path(self.tmp.name) / 'moved'
        shutil.copytree(FIX, moved)
        packet = Path(self.tmp.name) / name('packet', 7)
        self.assertEqual(run('prepare', *stage_args(moved), '--out', packet).returncode, 0)
        p = moved / STAGES['data-schema']
        d = json.loads(p.read_text())
        d['tables'][0]['name'] = 'patrons'
        p.write_text(json.dumps(d))
        r, rep = check(self.tmp.name, GOOD, packet)
        self.assertEqual(r.returncode, 2)
        self.assertIn('data-schema', r.stderr)

    def test_check_refuses_a_context_file_that_changed_after_prepare(self):
        moved = Path(self.tmp.name) / 'moved'
        shutil.copytree(FIX, moved)
        packet = Path(self.tmp.name) / name('packet', 9)
        self.assertEqual(run('prepare', *stage_args(moved), '--out', packet).returncode, 0)
        p = moved / FLOWS
        d = json.loads(p.read_text())
        d['entries'][0]['name'] = 'Member join'
        p.write_text(json.dumps(d))
        r, rep = check(self.tmp.name, GOOD, packet)
        self.assertEqual(r.returncode, 2)
        self.assertIn('data-flows', r.stderr)

    def test_check_refuses_to_overwrite_a_report(self):
        report = Path(self.tmp.name) / name('report', 8)
        report.write_text('{}')
        r = run('check', '--findings', GOOD, '--packet', self.packet, '--report', report)
        self.assertEqual(r.returncode, 2)


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.packet = prepare(self.tmp.name)
        self.out_md = Path(self.tmp.name) / name('markdown')

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_writes_the_counts_and_one_row_per_finding_and_collision(self):
        r = run('build', '--findings', GOOD, '--packet', self.packet, '--out', self.out_md)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = good()
        text = self.out_md.read_text()
        self.assertIn(f'Findings: {len(doc["findings"])}. Collisions: {len(doc["collisions"])}.', text)
        firsts = DR.first_cells(text)
        for f in doc['findings']:
            self.assertEqual(firsts.count(f['id']), 1, f['id'])
        for c in doc['collisions']:
            self.assertEqual(firsts.count(c['id']), 1, c['id'])

    def test_a_finding_in_an_open_collision_is_not_final(self):
        run('build', '--findings', GOOD, '--packet', self.packet, '--out', self.out_md)
        doc = good()
        held = {f for c in doc['collisions'] if c['ruling'] == 'open' for f in c['findings']}
        self.assertTrue(held)
        for line in self.out_md.read_text().splitlines():
            cells = [c.strip() for c in line.strip('|').split('|')]
            if cells and cells[0] in held:
                self.assertEqual(cells[-1], 'no')

    def test_k8_fails_a_markdown_that_lost_a_row(self):
        run('build', '--findings', GOOD, '--packet', self.packet, '--out', self.out_md)
        lines = [ln for ln in self.out_md.read_text().splitlines() if not ln.startswith('| DF-2 |')]
        tampered = Path(self.tmp.name) / name('markdown', 1)
        tampered.write_text('\n'.join(lines) + '\n')
        r, rep = check(self.tmp.name, GOOD, self.packet, markdown=tampered)
        self.assertEqual(failing(rep), ['DR.K8'])
        self.assertNotIn('not_run', next(x for x in rep['rules'] if x['rule_id'] == 'DR.K8'))

    def test_build_refuses_failing_findings_and_writes_nothing(self):
        r = run('build', '--findings', NEG / 'quote-not-in-record.json', '--packet', self.packet, '--out', self.out_md)
        self.assertEqual(r.returncode, 1)
        self.assertIn('DR.K3', r.stderr)
        self.assertFalse(self.out_md.exists())

    def test_build_refuses_to_overwrite(self):
        self.out_md.write_text('old')
        r = run('build', '--findings', GOOD, '--packet', self.packet, '--out', self.out_md)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.out_md.read_text(), 'old')


if __name__ == '__main__':
    unittest.main()
