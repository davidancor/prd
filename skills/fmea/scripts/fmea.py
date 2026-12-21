"""Build and check a failure mode register from an N² chart and an FFBD.

Commands: init, build, check, add, review, triage. Verdicts: PASS (exit 0), ISSUES (1), BLOCKED (2).
The agent writes the rows in the spec. This script derives targets, counts, sources and every check.

The stage contract adds apply, draw and check --copy. See ../../change/references/stage-contract.md.
"""
import argparse
import collections
import copy
import datetime
import hashlib
import html
import json
import math
import os
import re
import shutil
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402

SKILL = Path(__file__).resolve().parent.parent
SPEC_SCHEMA = 'prd.fmea-spec.v1'
PROSE = ['failure_mode', 'potential_cause', 'local_effect', 'potential_effect', 'detection_method']
SCORES = ['severity', 'likelihood', 'detectability']
BASES = [s + '_basis' for s in SCORES]
LIMITS = {'severity': 4, 'likelihood': 5, 'detectability': 5}
SOURCES = {'Man': 'Human', 'Machine': 'Infrastructure', 'Method': 'Process', 'Material': 'Dependencies', 'Environment': 'Operating conditions'}
CONTROLLABILITY = ['preventable', 'recoverable', 'operator_owned']
REPORTED_BY_OUTSIDER = re.compile(r'customer report|client report|complain|dispute|client ask|customer ask|sender ask|recipient ask|external party|incident', re.I)


class Blocked(Exception):
    pass


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise Blocked(f'Cannot read {path}: {error}')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def group_of(function_id):
    return '.'.join(function_id.split('.')[:2])


def exchanges(cell):
    """The distinct exchanges one cell carries: each control label, each direct flow, or its shared records."""
    keys = list(dict.fromkeys(c['labels'][0] for c in cell.get('control', []) if c.get('labels') and c['labels'][0]))
    keys += [d['id'] for d in cell.get('direct', []) if d.get('id') not in keys]
    return keys or ['shared records']


class Model:
    """The pinned inputs, and every target a row may name."""

    def __init__(self, spec, spec_path):
        self.spec, self.root = spec, Path(spec_path).resolve().parent
        for key in ['n2', 'ffbd', 'flows', 'scales']:
            if key not in spec.get('inputs', {}):
                raise Blocked(f'Spec input "{key}" is missing.')
        self.paths = {k: (self.root / v).resolve() for k, v in spec['inputs'].items()}
        self.refs, self.where, self.rulings_text = spec['inputs'], self.paths, None
        self.n2, self.ffbd, self.flows, self.scales = (load(self.paths[k]) for k in ['n2', 'ffbd', 'flows', 'scales'])
        self._index()

    @classmethod
    def from_docs(cls, spec, n2, ffbd, flows, names, scales=None, rulings=None):
        """The same model on parsed documents, for the contract form. It opens no file.

        names maps n2, ffbd and flows to the file name of each upstream copy. rulings is the text of the rulings file, or None when it is not given.
        """
        model = cls.__new__(cls)
        model.spec, model.root, model.paths = spec, None, None
        model.refs = model.where = names
        model.n2, model.ffbd, model.flows, model.scales, model.rulings_text = n2, ffbd, flows, scales or {}, rulings
        model._index()
        return model

    def _index(self):
        for key in ['interfaces', 'external_interfaces', 'control_loops', 'subsystems']:
            if key not in self.n2:
                raise Blocked(f'{self.where["n2"]} has no "{key}". It is not an N² chart from prd:n2.')
        if 'functions' not in self.ffbd:
            raise Blocked(f'{self.where["ffbd"]} has no "functions". It is not an FFBD from prd:ffbd.')
        self.groups = {g['id']: g['name'] for g in self.n2['subsystems']}
        self.functions = {f['id']: f['name'] for f in self.ffbd['functions'] if not f.get('delves_to') and f['id'].count('.') >= 2}
        self.cells = {c['id']: c for c in self.n2['interfaces']}
        self.externals = {e['id']: e for e in self.n2['external_interfaces']}
        self.loops = {l['id']: l for l in self.n2['control_loops']}
        self.flow_names = {f['id']: f['name'] for f in self.flows.get('entries', [])}

    def hashes(self):
        return {k: digest(p) for k, p in self.paths.items()}

    def targets(self):
        """Every (kind, ref, exchange) that needs a rated row."""
        wanted = [('function', f, None) for f in self.functions]
        wanted += [('interface', c['id'], x) for c in self.cells.values() for x in exchanges(c)]
        wanted += [('external', e, None) for e in self.externals]
        wanted += [('loop', l, None) for l in self.loops]
        return wanted

    def source(self, row):
        """Where a row comes from, in words a reader can follow."""
        kind, ref = row['target']['kind'], row['target']['ref']
        if kind == 'function' and ref in self.functions:
            return {'group': group_of(ref), 'text': f'Function {ref} {self.functions[ref]}', 'pointer': self._pointer('ffbd', 'functions', self.ffbd['functions'], ref)}
        if kind == 'interface' and ref in self.cells:
            cell = self.cells[ref]
            named = ', '.join(self.flow_names.get(x, x) + (f' ({x})' if x in self.flow_names else '') for x in row.get('exchanges', []))
            arrows = sorted({a for c in cell.get('control', []) if c.get('labels') and c['labels'][0] in row.get('exchanges', []) for a in c['arrow_ids']})
            return {'group': cell['from'], 'pair': [cell['from'], cell['to']], 'arrows': arrows,
                    'text': f'N² cell {ref}, {cell["from"]} {self.groups.get(cell["from"], "")} to {cell["to"]} {self.groups.get(cell["to"], "")}. Exchange: {named or "none named"}' + (f'. FFBD arrows {", ".join(arrows)}' if arrows else ''),
                    'pointer': self._pointer('n2', 'interfaces', self.n2['interfaces'], ref)}
        if kind == 'external' and ref in self.externals:
            e = self.externals[ref]
            return {'group': e['subsystem'], 'flow': e.get('source_flow_id'),
                    'text': f'External exchange {ref} {e["name"]}, {e["direction"]}, {e["external_actor"]}. Data flow {e.get("source_flow_id")}. Function {e.get("function")} {self.functions.get(e.get("function"), "")}'.strip(),
                    'pointer': self._pointer('n2', 'external_interfaces', self.n2['external_interfaces'], ref)}
        if kind == 'loop' and ref in self.loops:
            loop = self.loops[ref]
            return {'group': loop['route'][0], 'hops': loop['hops'], 'text': f'Loop {ref} {loop["name"]}, route {" → ".join(loop["route"])}, cells {", ".join(loop["hops"])}',
                    'pointer': self._pointer('n2', 'control_loops', self.n2['control_loops'], ref)}
        return None

    def rulings(self):
        """The text of the rulings file. In the contract form it is the file given with --rulings, or None."""
        if self.paths is None:
            return self.rulings_text
        path = self.root / self.spec['rulings_file']
        return path.read_text() if path.exists() else ''

    def _pointer(self, key, array, items, ref):
        return f'{self.refs[key]}#/{array}/{next(i for i, x in enumerate(items) if x["id"] == ref)}'


def band(scales, rpn):
    ranges = scales['criticality_ranges']
    if isinstance(ranges, list):  # the shape of the c1v rating scales file, [{rpn_min, rpn_max, category}]
        ranges = {r['category']: (r['rpn_min'], r['rpn_max']) for r in ranges}
    return next((name for name, (low, high) in ranges.items() if low <= rpn <= high), None)


def register_rows(register):
    """The register rows that carry what K12 and K13 read. A row without them is a schema error, and S1 reports it."""
    rows = register.get('failure_modes') if isinstance(register, dict) else None
    return [r for r in rows if isinstance(r, dict) and 'id' in r and 'criticality_category' in r and all(is_int(r.get(k)) for k in ['severity', 'likelihood', 'rpn'])] if isinstance(rows, list) else []


def rpn_off(register, scales):
    """Ids of the register rows whose rpn is not severity times likelihood, or whose band does not follow the scale."""
    return [row['id'] for row in register_rows(register) if row['rpn'] != row['severity'] * row['likelihood'] or row['criticality_category'] != band(scales, row['rpn'])]


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def in_range(value, low, high):
    return is_int(value) and low <= value <= high


def is_rated(row):
    return all(in_range(row.get(k), 1, LIMITS[k]) for k in SCORES)


def is_scored(row):
    return all(is_int(row.get(k)) for k in SCORES)


ASSUMED_SHARE = re.compile(r'\bassum\w*\b.*?(\d+(?:\.\d+)?)\s*%', re.I | re.S)
SHARE_KINDS = 4


def share_problems(rated):
    """One likelihood band that most rated rows hold, each on an assumed percentage share, with at most SHARE_KINDS different shares between them."""
    level, count = collections.Counter(r['likelihood'] for r in rated).most_common(1)[0]
    shares = [m.group(1) for r in rated if r['likelihood'] == level and (m := ASSUMED_SHARE.search(r['likelihood_basis']))]
    if count / len(rated) > 0.5 and len(shares) / len(rated) > 0.5 and len(set(shares)) <= SHARE_KINDS:
        return [f'{len(shares)} of {len(rated)} rows rest L{level} on an assumed share, and only {len(set(shares))} different shares appear ({", ".join(sorted(set(shares), key=float))}%). Rate each failure from its own count.']
    return []


def active(spec):
    return [r for r in spec['rows'] if r.get('status', 'active') == 'active']


def empty_row(number, kind, ref, exchange=None):
    row = {'id': f'FM.{number:02}', 'target': {'kind': kind, 'ref': ref}}
    if kind == 'interface':
        row['exchanges'] = [exchange] if exchange else []
    row.update({k: '' for k in PROSE})
    row['cause_source'] = ''
    row['candidate_mitigation'] = []
    row.update({k: None for k in SCORES})
    row.update({k: '' for k in BASES})
    row.update({'adjusted_severity': None, 'adjusted_likelihood': None, 'adjusted_basis': '', 'corrective_action_effort': ''})
    return row


def rel_path(path, out):
    """path as the spec at out holds it: relative to the spec's folder when it sits inside, absolute otherwise."""
    path, folder = Path(path).resolve(), Path(out).resolve().parent
    return str(path.relative_to(folder)) if path.is_relative_to(folder) else str(path)


def cmd_init(args):
    out = Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. init never overwrites a spec.')
    rel = lambda p: rel_path(p, out)
    spec = {'_schema': SPEC_SCHEMA, 'project_id': args.project_id, 'system_name': '',
            'inputs': {'n2': rel(args.n2), 'ffbd': rel(args.ffbd), 'flows': rel(args.flows), 'scales': rel(args.scales)},
            'rulings_file': rel(args.rulings) if args.rulings else None, 'baseline': '', 'rows': [], 'gaps': [], 'reviews': []}
    model = Model(spec, out)
    spec['system_name'] = model.n2.get('project_name') or model.ffbd.get('system_name', '')
    spec['baseline'] = model.scales.get('baseline', '')
    spec['source_hashes'] = model.hashes()
    if args.from_register:
        register = load(args.from_register)
        by_flow = {e.get('source_flow_id'): e['id'] for e in model.externals.values()}
        for old in register['failure_modes']:
            kind, ref = old['target_ref']['kind'], old['target_ref']['ref']
            if kind == 'data_flow':
                kind, ref = 'external', by_flow.get(ref, ref)
            row = empty_row(0, kind, ref)
            if kind == 'interface' and ref in model.cells and len(exchanges(model.cells[ref])) == 1:
                row['exchanges'] = exchanges(model.cells[ref])
            row.update({'id': old['id'], 'failure_mode': old['failure_mode'], 'potential_cause': old['potential_cause'], 'potential_effect': old['potential_effect'],
                        'candidate_mitigation': old.get('candidate_mitigation', []), **{k: old.get(k) for k in SCORES}, 'imported_from': str(Path(args.from_register).name)})
            spec['rows'].append(row)
    else:
        for number, (kind, ref, exchange) in enumerate(model.targets(), 1):
            spec['rows'].append(empty_row(number, kind, ref, exchange))
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
    report = run_checks(spec, model)
    print(json.dumps({'spec': str(out), 'rows': len(spec['rows']), 'targets': len(model.targets()), 'to_fill': sum(not r['failure_mode'] or not is_rated(r) for r in spec['rows']),
                      'targets_by_kind': dict(collections.Counter(k for k, _, _ in model.targets())), 'baseline_stated': bool(spec['baseline']),
                      'uncovered': report['uncovered'] if args.from_register else 'every target, the rows are empty',
                      'rows_needing_exchanges': [{'id': r['id'], 'cell': r['target']['ref'], 'failure_mode': r['failure_mode'], 'pick_from': exchanges(model.cells[r['target']['ref']])}
                                                 for r in spec['rows'] if r['target']['kind'] == 'interface' and r['target']['ref'] in model.cells and not r['exchanges']],
                      'rows_missing_text_or_basis': sum(any(not str(r.get(k, '')).strip() for k in PROSE + BASES) for r in spec['rows'])}, indent=2, ensure_ascii=False))
    return 0


def register_checks(register, scales):
    """S1 and K12 on a supplied register, each as (id, name, problems, gap, row ids). K12 reads only the rows S1 can read."""
    name = 'The register matches the pinned fmea-early.v1 schema'
    try:
        import jsonschema
        errors = sorted(jsonschema.Draft7Validator(load(SKILL / 'references' / 'fmea-early.schema.json')).iter_errors(register), key=lambda e: list(e.path))
        schema = ('S1', name, [f'{"/".join(map(str, e.path))}: {e.message}' for e in errors[:20]], False, None)
    except ImportError:
        schema = ('S1', name, ['jsonschema is not installed. pip install jsonschema'], True, None)
    off = rpn_off(register, scales)
    return [schema, ('K12', 'RPN equals severity times likelihood and the band follows the scale', [f'{i}: rpn or band does not follow severity times likelihood' for i in off], False, off)]


def run_checks(spec, model, register=None, who=None):
    """Every data check. Each is PASS, FAIL or GAP with the row ids or targets that caused it.

    who is an optional dict. When given, each check about single rows stores the full list of its failing row ids under its check id.
    A model built from documents has no input files, so K1 is left to the caller.
    """
    results, rows = [], spec['rows']

    def add(id, name, problems, gap=False, ids=None):
        results.append({'id': id, 'check': name, 'status': ('GAP' if gap else 'FAIL') if problems else 'PASS', 'problems': problems})
        if who is not None and ids is not None:
            who[id] = list(dict.fromkeys(ids))

    live, scales = active(spec), model.scales

    if model.paths is not None:
        pinned = spec.get('source_hashes', {})
        add('K1', 'Inputs match the hashes pinned at init', [f'{k} changed since it was pinned. Run add against the new file.' for k, v in model.hashes().items() if pinned.get(k) != v])

    problems, seen, bad = [], set(), []
    for row in rows:
        if row['id'] in seen or not re.fullmatch(r'FM\.\d{2,}', row['id']):
            problems.append(f'{row["id"]}: duplicate or malformed id')
            bad.append(row['id'])
        seen.add(row['id'])
        source = model.source(row)
        if row.get('status') == 'unresolved':
            problems.append(f'{row["id"]}: its pair left the chart and the row is not credited. Re-target it and set its status to active, or retire it')
            bad.append(row['id'])
        if source is None:
            problems.append(f'{row["id"]}: target {row["target"]} is not in the pinned inputs')
            bad.append(row['id'])
        elif row['target']['kind'] == 'interface':
            unknown = [x for x in row.get('exchanges', []) if x not in exchanges(model.cells[row['target']['ref']])]
            if unknown:
                problems.append(f'{row["id"]}: {unknown} is not an exchange of {row["target"]["ref"]}. The cell carries {exchanges(model.cells[row["target"]["ref"]])}')
                bad.append(row['id'])
    add('K2', 'Every target and exchange resolves in the pinned N² and FFBD', problems, ids=bad)

    covered = collections.defaultdict(list)
    for row in live:
        if is_rated(row) and row['failure_mode'] and model.source(row):
            kind, ref = row['target']['kind'], row['target']['ref']
            for key in (row.get('exchanges') or []) if kind == 'interface' else [None]:
                covered[(kind, ref, key)].append(row['id'])
    listed = [r for r in rows if r.get('status') == 'checklist']
    for row in listed:
        if model.source(row):
            kind, ref = row['target']['kind'], row['target']['ref']
            for key in (row.get('exchanges') or []) if kind == 'interface' else [None]:
                covered[(kind, ref, key)].append(row['id'])
    gaps = {(g['kind'], g['ref'], g.get('exchange')) for g in spec.get('gaps', []) if g.get('reason')}
    quoted, unquoted = [], []
    for entry in (e for e in spec.get('no_credible_failure', []) if isinstance(e, dict)):
        sentence = text_of(entry.get('baseline_sentence')).strip()
        (quoted if sentence and sentence in spec.get('baseline', '') else unquoted).append(entry)
    for entry in quoted:
        covered[(entry.get('kind'), entry.get('ref'), entry.get('exchange'))].append('no_credible_failure')
    uncovered = [{'kind': k, 'ref': r, 'exchange': x} for k, r, x in model.targets() if not covered[(k, r, x)] and (k, r, x) not in gaps]
    off_baseline = [f'{e.get("kind")} {e.get("ref")}: the no_credible_failure sentence is not a verbatim part of the baseline, so the target stays uncovered' for e in unquoted]
    add('K3', 'Every leaf function, N² cell exchange, external exchange and loop has a rated active row, a build checklist item, or a no_credible_failure sentence from the baseline',
        [f'{u["kind"]} {u["ref"]}' + (f' exchange "{u["exchange"]}"' if u['exchange'] else '') + ' has no rated row' for u in uncovered] + off_baseline)
    untested = [r['id'] for r in listed if not (r.get('candidate_mitigation') and str(r.get('detection_method', '')).strip())]
    add('K16', 'Every build checklist item says what the code must do and how to test it', [f'{len(untested)} checklist items lack a corrective action or a test: {", ".join(untested[:10])}'] if untested else [], ids=untested)
    add('K4', 'No target is parked as a gap', [f'{k} {r} {x or ""}: recorded gap' for k, r, x in sorted(gaps, key=str)], gap=True)

    problems, bad = [], []
    for row in live:
        off = [k for k in SCORES if not in_range(row.get(k), 1, LIMITS[k])]
        if len(off) == len(SCORES) and all(row.get(k) is None for k in off):
            problems.append(f'{row["id"]}: not rated')
        else:
            problems += [f'{row["id"]}: {k} {row.get(k)!r} is not an integer from 1 to {LIMITS[k]}' for k in off]
        if off:
            bad.append(row['id'])
    add('K5', 'Every active row has severity 1 to 4, likelihood 1 to 5 and detectability 1 to 5', problems, ids=bad)

    problems, lacking = [], collections.defaultdict(list)
    for row in live:
        for k in PROSE:
            if not str(row.get(k, '')).strip():
                lacking[f'{k} is empty'].append(row['id'])
        if is_scored(row):
            for k in BASES:
                if len(str(row.get(k, '')).split()) < 6:
                    lacking[f'{k} is empty or under six words'].append(row['id'])
            if row['detectability'] < 4 and REPORTED_BY_OUTSIDER.search(row.get('detectability_basis', '') + ' ' + row.get('detection_method', '')):
                problems.append(f'{row["id"]}: detection relies on an outside report, which the scale rates 4 or 5, but detectability is {row["detectability"]}')
                lacking['outside report'].append(row['id'])
    bad = [i for ids in lacking.values() for i in ids]
    lacking.pop('outside report', None)
    problems = [f'{what} on {len(ids)} rows: {", ".join(ids[:10])}' + (' …' if len(ids) > 10 else '') for what, ids in lacking.items()] + problems
    add('K6', 'Every row has its five text fields and a basis sentence for each score', problems, ids=bad)

    add('K7', 'The deployment baseline is stated before any row is rated', [] if len(spec.get('baseline', '').split()) >= 8 else ['spec.baseline is empty or too short. State stage, volume, client count and the controls assumed to exist.'])

    groups = collections.defaultdict(list)
    for row in live:
        groups[(json.dumps(row['target'], sort_keys=True), re.sub(r'\W+', ' ', row['potential_cause'].lower()).strip())].append(row['id'])
    add('K8', 'No two rows on one target share a cause', [f'{ids} share a target and a cause' for (target, cause), ids in groups.items() if cause and len(ids) > 1],
        ids=[i for (target, cause), ids in groups.items() if cause and len(ids) > 1 for i in ids])

    rated = [r for r in live if is_rated(r)]
    problems = []
    if len(rated) >= 8:
        triple, count = collections.Counter((r['severity'], r['likelihood'], r['detectability']) for r in rated).most_common(1)[0]
        if count / len(rated) > 0.5:
            problems.append(f'{count} of {len(rated)} rows share S{triple[0]} L{triple[1]} D{triple[2]}. Rate each failure from its own basis.')
        basis, count = collections.Counter(r['likelihood_basis'].strip().lower() for r in rated).most_common(1)[0]
        if basis and count > 2:
            problems.append(f'{count} rows share one likelihood basis word for word.')
        problems += share_problems(rated)
        adjusted, count = collections.Counter(str(r.get('adjusted_basis', '')).strip().lower() for r in rated).most_common(1)[0]
        if adjusted and count == len(rated):
            problems.append(f'All {count} rows share one adjusted basis word for word. State what the corrective action changes in each row.')
    add('K9', 'Scores are rated row by row, not in a block', problems)

    problems, text, bad, unverified = [], None, [], []
    for row in rows:
        review = row.get('owner_review')
        if review:
            if not review.get('words', '').strip():
                problems.append(f'{row["id"]}: owner_review has no words')
                bad.append(row['id'])
            elif not spec.get('rulings_file'):
                problems.append(f'{row["id"]}: owner words are recorded but the spec names no rulings_file. Run review with --rulings <file>, or init with --rulings')
                bad.append(row['id'])
            else:
                text = text if text is not None else model.rulings()
                if text is None:
                    unverified.append(row['id'])
                elif review['words'] not in text:
                    problems.append(f'{row["id"]}: the owner\'s words are not in {spec["rulings_file"]} verbatim')
                    bad.append(row['id'])
    add('K10', 'Owner words on a row are verbatim and also in the rulings file', problems, ids=bad)
    if who is not None:
        who['K10.unverified'] = unverified

    problems, lacking, raised = [], collections.defaultdict(list), []
    for row in live:
        if not is_rated(row):
            continue
        if not row.get('candidate_mitigation'):
            lacking['no corrective action'].append(row['id'])
            continue
        a_s, a_l = row.get('adjusted_severity'), row.get('adjusted_likelihood')
        if not (is_int(a_s) and is_int(a_l)):
            lacking['no adjusted severity and likelihood after the corrective action'].append(row['id'])
        elif not (1 <= a_s <= row['severity'] and 1 <= a_l <= row['likelihood']):
            problems.append(f'{row["id"]}: adjusted S{a_s} L{a_l} is outside 1 to the current S{row["severity"]} L{row["likelihood"]}. A corrective action cannot raise the risk.')
            raised.append(row['id'])
        if len(str(row.get('adjusted_basis', '')).split()) < 6:
            lacking['adjusted_basis is empty or under six words'].append(row['id'])
        if not str(row.get('corrective_action_effort', '')).strip():
            lacking['no corrective action effort'].append(row['id'])
    bad = [i for ids in lacking.values() for i in ids] + raised
    problems = [f'{what} on {len(ids)} rows: {", ".join(ids[:10])}' + (' …' if len(ids) > 10 else '') for what, ids in lacking.items()] + problems
    add('K14', 'Every row has a corrective action, the risk after it, and its effort', problems, ids=bad)

    unsourced = [r['id'] for r in live if r.get('cause_source') not in SOURCES]
    unknown = [r['id'] for r in live if r.get('controllability') is not None and r['controllability'] not in CONTROLLABILITY]
    problems = [f'{len(ids)} rows have {what}: {", ".join(ids[:10])}' + (' …' if len(ids) > 10 else '') for what, ids in [('no cause_source', unsourced), (f'a controllability outside {", ".join(CONTROLLABILITY)}', unknown)] if ids]
    add('K15', 'Every cause names its source: Man, Machine, Method, Material or Environment, and a controllability is one of the three dispositions', problems, ids=unsourced + unknown)

    reviewed = {i for r in spec.get('reviews', []) if r.get('kind') == 'independent' for i in r.get('row_ids', [])}
    missing = [r['id'] for r in live if r['id'] not in reviewed]
    add('K11', 'An independent reader has judged every active row against the chart', [f'{len(missing)} rows have no independent review: {", ".join(missing[:12])}' + (' …' if len(missing) > 12 else '')] if missing else [], gap=True)

    if register is not None:
        for found in register_checks(register, scales):
            add(*found)

    failed = [r for r in results if r['status'] != 'PASS']
    return {'verdict': 'ISSUES' if failed else 'PASS', 'checks': results, 'uncovered': uncovered, 'no_credible_failure': quoted,
            'counts': {'rows': len(rows), 'active': len(live), 'build_checklist': len(listed), 'rated': len(rated), 'targets': len(model.targets()), 'uncovered': len(uncovered), 'gaps': len(gaps)},
            'render_checks': {'R1': 'pending', 'R2': 'pending', 'R3': 'pending'}}


REGISTER_KINDS = {'function': 'function', 'interface': 'interface', 'external': 'data_flow', 'loop': 'interface'}


def register_row(row, source, scales):
    """One row of the strict register artifact. scales is None when no scales file is at hand, and the band is then left out."""
    ref = row['target']['ref']
    if row['target']['kind'] == 'external':
        ref = source.get('flow') or ref
    if row['target']['kind'] == 'loop':
        ref = source['hops'][0]
    rpn = row['severity'] * row['likelihood']
    return {'id': row['id'], 'target_ref': {'kind': REGISTER_KINDS[row['target']['kind']], 'ref': ref}, 'failure_mode': row['failure_mode'],
            'potential_cause': row['potential_cause'], 'potential_effect': row['potential_effect'], **{k: row[k] for k in SCORES}, 'rpn': rpn,
            'criticality_category': band(scales, rpn) if scales else None,
            'candidate_mitigation': [{'id': m.get('id', f'M{i + 1}'), 'summary': m['summary'], 'kb_refs': m.get('kb_refs', [])} for i, m in enumerate(row.get('candidate_mitigation', []))],
            'notes': f'Source: {source["text"]}. Local effect: {row.get("local_effect", "")} Detection: {row.get("detection_method", "")}'}


def to_register(spec, model, evidence):
    """The strict register artifact. Extra fields go to the evidence file, keyed by row id."""
    out = [register_row(row, evidence[row['id']]['source'], model.scales) for row in active(spec) if is_rated(row)]
    return {'_schema': 'module-8.fmea-early.v1', '_output_path': 'fmea-early-v1.json',
            '_upstream_refs': {'ffbd': spec['inputs']['ffbd'], 'n2_matrix': spec['inputs']['n2'], 'data_flows': spec['inputs']['flows'], 'rating_scales': spec['inputs']['scales']},
            'produced_at': stamp(), 'produced_by': 'prd:fmea', 'system_name': spec['system_name'], 'rating_scales_version': str(model.scales.get('version', 'unversioned')), 'failure_modes': out}


STOPLIGHT = {'HIGH': '#FF0000', 'MEDIUM HIGH': '#FFC000', 'MEDIUM': '#FFFF00', 'MEDIUM LOW': '#92D050', 'LOW': '#00B050'}
HEADERS = ['ID', 'Subsystem', 'What fails', 'Effect', 'Cause', 'Severity', 'Likelihood', 'RPN, severity times likelihood', 'Risk band', 'Planned fix',
           'Severity after the fix', 'Likelihood after the fix', 'RPN after the fix', 'Risk band after the fix', 'Fix effort', 'How to find it']


def sheet_rows(spec, model, register, evidence):
    """One line per rated row in the FMEA sheet's columns, grouped by subsystem and ranked by RPN inside each."""
    by_id, spec_rows, order = {r['id']: r for r in register['failure_modes']}, {r['id']: r for r in spec['rows']}, list(model.groups)
    lines = []
    for reg in register['failure_modes']:
        row, source = spec_rows[reg['id']], evidence[reg['id']]['source']
        adjusted = None
        if in_range(row.get('adjusted_severity'), 1, LIMITS['severity']) and in_range(row.get('adjusted_likelihood'), 1, LIMITS['likelihood']):
            rpn = row['adjusted_severity'] * row['adjusted_likelihood']
            adjusted = (row['adjusted_severity'], row['adjusted_likelihood'], rpn, band(model.scales, rpn))
        group = source.get('group', '')
        lines.append({'id': reg['id'], 'group': group, 'subsystem': f'{group} {model.groups.get(group, "")}'.strip(), 'target': row['target']['ref'], 'kind': row['target']['kind'],
                      'mode': reg['failure_mode'], 'effects': (row['local_effect'] + ' ' + reg['potential_effect']).strip(), 'cause': reg['potential_cause'],
                      's': reg['severity'], 'l': reg['likelihood'], 'd': reg['detectability'], 'rpn': reg['rpn'], 'band': reg['criticality_category'],
                      'cause_source': row.get('cause_source') or '', 'action': ' '.join(m['summary'] for m in reg['candidate_mitigation']), 'adjusted': adjusted, 'effort': row.get('corrective_action_effort', ''),
                      'troubleshooting': row.get('troubleshooting') or row['detection_method'], 'source': source['text'], 'row': row})
    lines.sort(key=lambda x: (order.index(x['group']) if x['group'] in order else 99, -x['rpn'], x['id']))
    return lines


def stoplight(lines, model, title, use_adjusted=False):
    counts = collections.Counter((x['adjusted'][0], x['adjusted'][1]) if use_adjusted and x['adjusted'] else (x['s'], x['l']) for x in lines)
    cells = ''.join('<tr><th>' + str(l) + '</th>' + ''.join(f'<td style="background:{STOPLIGHT[band(model.scales, s * l)]}">{"<b>" + str(counts[(s, l)]) + "</b>" if counts[(s, l)] else 0}</td>' for s in range(1, 5)) + '</tr>' for l in range(5, 0, -1))
    return f'<table class="stoplight"><caption><b>Likelihood</b> <i>{html.escape(title)}</i></caption>{cells}<tr><th></th><th>1</th><th>2</th><th>3</th><th>4</th></tr><tr><th></th><th colspan="4">Severity</th></tr></table>'


def render_page(spec, model, register, evidence, report, xlsx=True):
    """The FMEA sheet as a page: the same columns, the risk grid, and each row's source behind its failure mode.

    xlsx is False when no workbook was written, and the page then does not point at one.
    """
    e, css = html.escape, (SKILL / 'references' / 'report.css').read_text()
    lines = sheet_rows(spec, model, register, evidence)
    body, previous = [], None
    for x in lines:
        row = x['row']
        owner = f'<p><b>Owner, {e(row["owner_review"].get("date", ""))}.</b> “{e(row["owner_review"]["words"])}”</p>' if row.get('owner_review') else ''
        history = ''.join(f'<li>{e(h["date"])} {e(h["kind"])}: {e(h["field"])} {e(json.dumps(h["before"], ensure_ascii=False))} → {e(json.dumps(h["after"], ensure_ascii=False))}. {e(h.get("note", ""))}</li>' for h in row.get('history', []))
        why = f'<details><summary>Source and basis</summary><p><b>Comes from.</b> {e(x["source"])}</p><p><b>Severity {x["s"]}.</b> {e(row.get("severity_basis", ""))}</p><p><b>Likelihood {x["l"]}.</b> {e(row.get("likelihood_basis", ""))}</p><p><b>Detectability {x["d"]}.</b> {e(row.get("detectability_basis", ""))}</p><p><b>After the corrective action.</b> {e(row.get("adjusted_basis", ""))}</p>{owner}{"<ul>" + history + "</ul>" if history else ""}</details>'
        adj = x['adjusted']
        adjusted = f'<td class="n">{adj[0]}</td><td class="n">{adj[1]}</td><td class="n">{adj[2]}</td><td class="band" style="background:{STOPLIGHT[adj[3]]}">{adj[3]}</td>' if adj else '<td></td><td></td><td></td><td></td>'
        subsystem = f'<td class="sub"><b>{e(x["subsystem"])}</b></td>' if x['group'] != previous else '<td class="sub"></td>'
        previous = x['group']
        body.append(f'<tr id="{x["id"]}" data-group="{e(x["group"])}" data-kind="{x["kind"]}" data-band="{x["band"]}" data-source="{e(x["cause_source"])}"><td><b>{x["id"]}</b><br><small>{e(x["target"])}</small></td>{subsystem}<td>{e(x["mode"])}{why}</td><td>{e(x["effects"])}</td><td>{e(x["cause"])}{("<br><span class=tag>" + e(x["cause_source"]) + " · " + SOURCES[x["cause_source"]] + "</span>") if x["cause_source"] in SOURCES else ""}</td>'
                    f'<td class="n">{x["s"]}</td><td class="n">{x["l"]}</td><td class="n">{x["rpn"]}</td><td class="band" style="background:{STOPLIGHT[x["band"]]}">{x["band"]}</td>'
                    f'<td>{e(x["action"])}</td>{adjusted}<td>{e(str(x["effort"] or ""))}</td><td>{e(x["troubleshooting"])} <small>[detectability: {x["d"]}]</small></td></tr>')
    checks = ''.join(f'<tr><td>{c["id"]}</td><td>{e(c["check"])}</td><td>{c["status"]}</td><td>{e(" ".join(c["problems"][:6]))}</td></tr>' for c in report['checks'])
    head = ''.join(f'<th>{e(h)}</th>' for h in HEADERS)
    quiet = ''.join(f'<li>{e(q.get("kind"))} {e(q.get("ref"))} {e(q.get("exchange") or "")}: “{e(q["baseline_sentence"])}”</li>' for q in report.get('no_credible_failure', []))
    quiet = f'<h2>Targets with no credible failure</h2><p>Each rests on a sentence of the baseline. The owner reads them.</p><ul>{quiet}</ul>' if quiet else ''
    after = stoplight(lines, model, 'After the planned fixes', True) if any(x['adjusted'] for x in lines) else '<p class="note">No row has adjusted ratings yet. The second risk grid appears once the planned fixes are rated.</p>'
    options = lambda values: ''.join(f'<option value="{e(v)}">{e(t)}</option>' for v, t in values)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(spec['system_name'])} FMEA</title><style>{css}
table.fmea th{{background:#d9d9d9;color:#111;vertical-align:top;text-align:left}} table.fmea td{{vertical-align:top}} td.n{{text-align:center;font-weight:600}}
td.band{{color:#111;font-weight:700;text-align:center}} td.sub{{white-space:nowrap}} th.block{{background:#bfbfbf;color:#111;text-align:center}}
table.stoplight{{width:auto;display:inline-table;margin-right:40px}} table.stoplight td{{color:#111;text-align:center;min-width:64px}} table.stoplight th{{background:none;color:#e4e6eb;border:none}} table.stoplight caption{{text-align:left;padding-bottom:4px}}
span.tag{{display:inline-block;margin-top:6px;padding:1px 6px;border:1px solid #4a5263;border-radius:3px;font-size:12px;color:#aab2c0}} small,.note{{color:#aab2c0}} details{{margin-top:6px}} select,input{{background:#1d212b;color:#e4e6eb;border:1px solid #4a5263;padding:4px}}</style>
<h1>{e(spec['system_name'])} FMEA</h1>
<p><b>{len(lines)} failure modes.</b> RPN = severity × occurrence likelihood. Colours follow the risk grid. Scores are judgment, not measurement.</p>
<p><b>Rated for.</b> {e(spec.get('baseline', ''))}</p>
<div>{stoplight(lines, model, 'Before any fix')}{after}</div>
<p><label>Subsystem <select id="group"><option value="">All</option>{options((g, g + ' ' + n) for g, n in model.groups.items())}</select></label>
<label>Criticality <select id="band"><option value="">All</option>{options((k, k) for k in STOPLIGHT)}</select></label>
<label>Cause source <select id="source"><option value="">All</option>{options((k, k + ' · ' + v) for k, v in SOURCES.items())}</select></label>
<label>Search <input id="search" type="search"></label> <span id="count"></span></p>
<p>{' · '.join(f'<b>{n}</b> {k} ({SOURCES[k]})' for k, n in collections.Counter(x['cause_source'] for x in lines if x['cause_source'] in SOURCES).most_common())}</p>
<table class="fmea"><thead><tr><th class="block" colspan="9">Failure mode and current risk</th><th class="block" colspan="6">Corrective action and adjusted risk</th><th class="block"></th></tr><tr>{head}</tr></thead><tbody id="rows">{''.join(body)}</tbody></table>
{quiet}<h2>Checks, verdict {report['verdict']}</h2><table><thead><tr><th>Id</th><th>Check</th><th>Status</th><th>Problems</th></tr></thead><tbody>{checks}</tbody></table>
<p class="note">Built {register['produced_at']} from {e(spec['inputs']['n2'])} and {e(spec['inputs']['ffbd'])}.{' The same table is in fmea.xlsx, on the workbook template.' if xlsx else ''}</p>
<script>const rows=[...document.querySelectorAll('#rows tr')],f=['group','band','source','search'].map(i=>document.getElementById(i));
function go(){{const [g,b,c,q]=f.map(x=>x.value.toLowerCase());let n=0;for(const r of rows){{r.hidden=!!((g&&r.dataset.group.toLowerCase()!==g)||(b&&r.dataset.band.toLowerCase()!==b)||(c&&r.dataset.source.toLowerCase()!==c)||(q&&!r.textContent.toLowerCase().includes(q)));if(!r.hidden)n++}}document.getElementById('count').textContent=n+' of '+rows.length+' failure modes'}}
f.forEach(x=>x.addEventListener('input',go));go();</script></html>"""


def render_checklist(spec, model, evidence):
    """Causes that are our own code. They leave the FMEA and become things the code must do, each with its test."""
    e, css, order = html.escape, (SKILL / 'references' / 'report.css').read_text(), list(model.groups)
    items = sorted((r for r in spec['rows'] if r.get('status') == 'checklist'), key=lambda r: (order.index(evidence[r['id']]['source'].get('group')) if evidence[r['id']]['source'].get('group') in order else 99, -(r.get('severity') or 0), r['id']))
    body, previous = [], None
    for row in items:
        group = evidence[row['id']]['source'].get('group', '')
        name = f'<td><b>{e(group)} {e(model.groups.get(group, ""))}</b></td>' if group != previous else '<td></td>'
        previous = group
        must = ' '.join(m['summary'] for m in row.get('candidate_mitigation', []))
        body.append(f'<tr><td><b>{row["id"]}</b><br><small>{e(row["target"]["ref"])}</small></td>{name}<td>{e(must)}</td><td>{e(row.get("detection_method", ""))}</td><td>{e(row["failure_mode"])} <small>{e(row["potential_cause"])}</small></td><td style="text-align:center">{row.get("severity") or ""}</td><td>{e(str(row.get("corrective_action_effort") or ""))}</td></tr>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>{e(spec['system_name'])} build checklist</title><style>{css} small{{color:#aab2c0;display:block;margin-top:4px}} td{{vertical-align:top}}</style>
<h1>{e(spec['system_name'])} build checklist</h1>
<p><b>{len(items)} items.</b> Each one came off the FMEA because its cause is our own code or the product alone can prevent it. The code must do the thing in column three, and the test in column four proves it. Severity is the harm if the code gets it wrong.</p>
<table><thead><tr><th>Item</th><th>Subsystem</th><th>The code must</th><th>Test that proves it</th><th>Failure it prevents</th><th>Severity if wrong</th><th>Effort</th></tr></thead><tbody>{''.join(body)}</tbody></table></html>"""


TEMPLATE = SKILL / 'references' / 'FMEA-template.xlsx'


def render_xlsx(spec, model, register, evidence, path):
    """Fill the clean-room workbook template (columns A:Q). Returns False when openpyxl is absent or the template file is missing."""
    try:
        import warnings
        import openpyxl
    except ImportError:
        return False
    if not TEMPLATE.exists():
        return False
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        book = openpyxl.load_workbook(TEMPLATE)
    if 'Sample' in book.sheetnames:
        del book['Sample']
    sheet, previous = book['Template'], None
    body_font = openpyxl.styles.Font(name='Calibri', size=11, color='FF111827')
    wrap_cols = {2, 3, 4, 5, 11, 12, 17}
    num_cols = {6, 7, 8, 10, 13, 14, 15}
    for r, x in enumerate(sheet_rows(spec, model, register, evidence), 2):
        adj = x['adjusted']
        values = {
            1: x['id'],
            2: x['subsystem'] if x['group'] != previous else None,
            3: x['mode'],
            4: x['effects'],
            5: x['cause'] + (f' [{x["cause_source"]}]' if x['cause_source'] else ''),
            6: x['s'],
            7: x['l'],
            8: f'=IF(COUNT(F{r}:G{r})=2,F{r}*G{r},"")',
            9: x['band'],
            10: x['d'],
            11: x['troubleshooting'],
            12: x['action'],
            13: adj[0] if adj else None,
            14: adj[1] if adj else None,
            15: f'=IF(COUNT(M{r}:N{r})=2,M{r}*N{r},"")' if adj else None,
            16: adj[3] if adj else None,
            17: x['effort'] or None,
        }
        previous = x['group']
        for column, value in values.items():
            cell = sheet.cell(row=r, column=column, value=value)
            cell.font = body_font
            if column in num_cols:
                cell.number_format = '0'
                cell.alignment = openpyxl.styles.Alignment(horizontal='center', vertical='top')
            elif column in wrap_cols:
                cell.alignment = openpyxl.styles.Alignment(horizontal='left', vertical='top', wrap_text=True)
            else:
                cell.alignment = openpyxl.styles.Alignment(horizontal='center', vertical='top')
        for column, name in [(9, x['band']), (16, adj[3] if adj else None)]:
            if name:
                sheet.cell(row=r, column=column).fill = openpyxl.styles.PatternFill('solid', fgColor='FF' + STOPLIGHT[name][1:])
    book.properties.creator = ''
    book.properties.lastModifiedBy = ''
    book.save(path)
    return True


def render_frames(spec, model, register, evidence):
    """One OpenFlowKit frame per group plus loops, pinned cells, one row of five cells per failure mode."""
    colours = {'HIGH': '#f8d9d5', 'MEDIUM HIGH': '#ffedc9', 'MEDIUM': '#dcebf5', 'MEDIUM LOW': '#e2efdf', 'LOW': '#e2efdf'}
    by_id, frames = {r['id']: r for r in register['failure_modes']}, []
    spec_rows = {r['id']: r for r in spec['rows']}
    for gid, name in list(model.groups.items()) + [('loops', 'Feedback loops')]:
        subset = [r for r in register['failure_modes'] if (spec_rows[r['id']]['target']['kind'] == 'loop') == (gid == 'loops') and (gid == 'loops' or evidence[r['id']]['source'].get('group') == gid)]
        lines = ['flowchart right', f'title: FMEA | {gid} {name} | {len(subset)} rows', 'icons: off', 'appearance: paper']
        node = lambda id, label, x, y, h, colour='#f3f5f8': lines.append(f'{id} = {json.dumps(label, ensure_ascii=False)} [rect, {colour}, pin: {x + 16},{y + 60}, width: 350, height: {h}]')
        for c, title in enumerate(['Failure and score', 'Cause', 'Effect', 'How to detect it', 'Proposed mitigation']):
            node(f'h{c}', title, c * 370, 0, 65, '#d7e0eb')
        y = 85
        for i, reg in enumerate(sorted(subset, key=lambda r: -r['rpn'])):
            row = spec_rows[reg['id']]
            cells = [f'{reg["id"]} | {row["target"]["ref"]} | S{reg["severity"]} L{reg["likelihood"]} D{reg["detectability"]} RPN{reg["rpn"]} {reg["criticality_category"]} | {reg["failure_mode"]}', reg['potential_cause'],
                     row['local_effect'] + ' ' + reg['potential_effect'], row['detection_method'], ' '.join(m['summary'] for m in reg['candidate_mitigation']) or 'None proposed.']
            height = max(210, max(math.ceil(len(v) / 32) * 23 + 48 for v in cells))
            for c, value in enumerate(cells):
                node(f'r{i}c{c}', value, c * 370, y, height, colours.get(reg['criticality_category']) if c == 0 else '#f3f5f8')
            y += height + 18
        frames.append({'title': gid, 'dsl': '\n'.join(lines), 'height': y + 70})
    stride = max(f['height'] for f in frames) + 400
    for i, frame in enumerate(frames):
        frame['at'] = {'x': (i % 3) * 2000, 'y': (i // 3) * stride}
    return frames


def cmd_build(args):
    spec = load(args.spec)
    if spec.get('_schema') != SPEC_SCHEMA:
        raise Blocked(f'{args.spec} is not a {SPEC_SCHEMA} file. Seed one with init.')
    out = Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. Build into a new stamped folder.')
    model = Model(spec, args.spec)
    evidence = {}
    for row in spec['rows']:
        source = model.source(row)
        if source is None:
            raise Blocked(f'{row["id"]} targets {row["target"]}, which is not in the pinned inputs.')
        evidence[row['id']] = {'target': row['target'], 'exchanges': row.get('exchanges'), 'source': source, 'status': row.get('status', 'active'),
                               **{k: row.get(k) for k in ['local_effect', 'detection_method', 'cause_source'] + BASES + ['adjusted_severity', 'adjusted_likelihood', 'adjusted_basis', 'corrective_action_effort', 'owner_review', 'history', 'previous_ref', 'retired_reason'] if row.get(k) not in (None, '', [])}}
    register = to_register(spec, model, evidence)
    if not register['failure_modes']:
        raise Blocked('No rated active row. Fill the spec rows first.')
    report = run_checks(spec, model, register)
    work = out.parent / f'.{out.name}.staging'
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    try:
        frozen = copy.deepcopy(spec)
        frozen['inputs'] = {k: str(p) for k, p in model.paths.items()}
        if spec.get('rulings_file'):
            frozen['rulings_file'] = str((model.root / spec['rulings_file']).resolve())
        write = lambda name, value: (work / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
        write('fmea-spec.json', frozen)
        write('fmea-early-v1.json', register)
        write('fmea-evidence.json', {'baseline': spec['baseline'], 'source_hashes': spec['source_hashes'], 'gaps': spec.get('gaps', []), 'reviews': spec.get('reviews', []), 'rows': evidence})
        write('check-report.json', report)
        xlsx = render_xlsx(spec, model, register, evidence, work / 'fmea.xlsx')
        (work / 'fmea.html').write_text(render_page(spec, model, register, evidence, report, xlsx))
        if any(r.get('status') == 'checklist' for r in spec['rows']):
            (work / 'build-checklist.html').write_text(render_checklist(spec, model, evidence))
        frames = render_frames(spec, model, register, evidence)
        for i, frame in enumerate(frames, 1):
            frame['path'] = str((out / f'fmea-{i}.ofk').resolve())
            (work / f'fmea-{i}.ofk').write_text(frame['dsl'] + '\n')
        write('fmea-draw.json', frames)
        work.rename(out)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    print(json.dumps({'verdict': report['verdict'], 'out': str(out.resolve()), 'counts': report['counts'], 'not_passing': [{k: c[k] for k in ['id', 'status', 'problems']} for c in report['checks'] if c['status'] != 'PASS']}, indent=2, ensure_ascii=False))
    return 0 if report['verdict'] == 'PASS' else 1


def cmd_check(args):
    spec = load(args.spec)
    model = Model(spec, args.spec)
    register = load(args.register) if args.register else None
    report = run_checks(spec, model, register)
    if register is not None:
        want = {r['id'] for r in active(spec) if is_rated(r)}
        have = {r['id'] for r in register_rows(register)}
        if want != have:
            report['checks'].append({'id': 'K13', 'check': 'The register holds exactly the rated active rows of the spec', 'status': 'FAIL', 'problems': [f'only in spec: {sorted(want - have)}', f'only in register: {sorted(have - want)}']})
            report['verdict'] = 'ISSUES'
    print(json.dumps({'verdict': report['verdict'], 'counts': report['counts'], 'no_credible_failure': report['no_credible_failure'], 'not_passing': [{k: c[k] for k in ['id', 'status', 'problems']} for c in report['checks'] if c['status'] != 'PASS']}, indent=2, ensure_ascii=False))
    return 0 if report['verdict'] == 'PASS' else 1


def cmd_add(args):
    """Move a spec onto a newer N² and FFBD. Rows follow their group pair, never their cell number."""
    old_spec = load(args.spec)
    out = Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. add never overwrites a spec.')
    old = Model(old_spec, args.spec)
    spec = copy.deepcopy(old_spec)
    rel = lambda p: rel_path(p, out)
    spec['inputs'] = {k: rel(old.paths[k]) for k in old.paths}
    spec['inputs']['n2'] = rel(args.n2)
    if args.ffbd:
        spec['inputs']['ffbd'] = rel(args.ffbd)
    if old_spec.get('rulings_file'):
        spec['rulings_file'] = rel(old.root / old_spec['rulings_file'])
    new = Model(spec, out)
    by_pair = {(c['from'], c['to']): c['id'] for c in new.cells.values()}
    moved, orphaned = [], []
    for row in spec['rows']:
        kind, ref = row['target']['kind'], row['target']['ref']
        if kind == 'interface' and ref in old.cells:
            pair = (old.cells[ref]['from'], old.cells[ref]['to'])
            if pair not in by_pair:
                orphaned.append({'id': row['id'], 'was': ref, 'pair': list(pair), 'do': 'Retire it with a reason, or re-target it by judgment and set its status to active.'})
                row['status'] = 'unresolved'
            else:
                if by_pair[pair] != ref:
                    moved.append({'id': row['id'], 'from': ref, 'to': by_pair[pair], 'pair': list(pair)})
                    row['previous_ref'], row['target']['ref'] = ref, by_pair[pair]
                dropped = [x for x in row.get('exchanges', []) if x not in exchanges(new.cells[by_pair[pair]])]
                if dropped:
                    orphaned.append({'id': row['id'], 'cell': by_pair[pair], 'exchanges_gone': dropped, 'do': 'Re-read the cell and reset this row\'s exchanges.'})
        elif new.source(row) is None:
            orphaned.append({'id': row['id'], 'was': ref, 'do': 'This target is not in the newer inputs. Retire it with a reason.'})
    spec['source_hashes'] = new.hashes()
    report = run_checks(spec, new)
    number = max(int(r['id'].split('.')[1]) for r in spec['rows'])
    slots = []
    for target in report['uncovered']:
        number += 1
        spec['rows'].append(empty_row(number, target['kind'], target['ref'], target['exchange']))
        slots.append({'id': f'FM.{number:02}', **target})
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps({'spec': str(out), 'rows_moved_to_a_new_cell_number': moved, 'rows_needing_judgment': orphaned, 'empty_rows_added_for_uncovered_targets': slots,
                      'next': 'Fill each empty row, settle each row needing judgment, then build.'}, indent=2, ensure_ascii=False))
    return 0


def cmd_review(args):
    """Apply a review file. Each change is recorded on its row with before, after and the reviewer's words."""
    spec, review = load(args.spec), load(args.review)
    out = Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. review never overwrites a spec.')
    for key in ['kind', 'reviewer', 'date']:
        if not review.get(key):
            raise Blocked(f'The review file needs "{key}".')
    if review['kind'] not in ('owner', 'independent'):
        raise Blocked('review.kind is "owner" or "independent".')
    if args.rulings:
        spec['rulings_file'] = rel_path(args.rulings, out)
    by_id = {r['id']: r for r in spec['rows']}
    touched = []
    for change in review.get('changes', []):
        row = by_id.get(change['id'])
        if row is None:
            raise Blocked(f'{change["id"]} is not a row in the spec.')
        words = change.get('words') or change.get('note', '')
        if review['kind'] == 'owner':
            if not change.get('words', '').strip():
                raise Blocked(f'{change["id"]}: an owner change needs his words, verbatim, in "words".')
            row['owner_review'] = {'date': review['date'], 'words': change['words'], 'ruling_ref': change.get('ruling_ref')}
        for field, value in change.get('set', {}).items():
            if field in ('id', 'target'):
                raise Blocked(f'{change["id"]}: a review cannot change {field}.')
            if row.get(field) != value:
                row.setdefault('history', []).append({'date': review['date'], 'kind': review['kind'], 'reviewer': review['reviewer'], 'field': field, 'before': row.get(field), 'after': value, 'note': words})
                row[field] = value
        for current, adjusted in [('severity', 'adjusted_severity'), ('likelihood', 'adjusted_likelihood')]:
            if current in change.get('set', {}) and is_int(row.get(current)) and is_int(row.get(adjusted)) and row[adjusted] > row[current]:
                row.setdefault('history', []).append({'date': review['date'], 'kind': review['kind'], 'reviewer': review['reviewer'], 'field': adjusted, 'before': row[adjusted], 'after': row[current], 'note': f'Lowered with {current}, because a corrective action cannot raise the risk.'})
                row[adjusted] = row[current]
        touched.append(change['id'])
    spec.setdefault('reviews', []).append({'kind': review['kind'], 'reviewer': review['reviewer'], 'date': review['date'], 'row_ids': review.get('row_ids', touched), 'changed': touched, 'summary': review.get('summary', '')})
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps({'spec': str(out), 'kind': review['kind'], 'rows_changed': touched, 'rows_read': len(review.get('row_ids', touched))}, indent=2))
    return 0


def cmd_triage(args):
    """Move every active row whose cause is our own code (Method) or that the product alone can prevent off the FMEA and onto the build checklist."""
    spec = load(args.spec)
    out = Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. triage never overwrites a spec.')
    unsourced = [r['id'] for r in active(spec) if r.get('cause_source') not in SOURCES]
    if unsourced:
        raise Blocked(f'{len(unsourced)} rows have no cause_source. Classify every cause before triage: {", ".join(unsourced[:8])}')
    moved = []
    for row in active(spec):
        if row['cause_source'] == 'Method' or row.get('controllability') == 'preventable':
            row.setdefault('history', []).append({'date': args.date, 'kind': 'owner', 'reviewer': 'owner', 'field': 'status', 'before': 'active', 'after': 'checklist', 'note': args.words})
            row['status'] = 'checklist'
            row.setdefault('owner_review', {'date': args.date, 'words': args.words, 'ruling_ref': None})
            moved.append(row['id'])
    spec['triage'] = {'date': args.date, 'words': args.words, 'rule': 'A cause in our own code, or a failure the product alone can prevent, leaves the FMEA and becomes a build checklist item with a test.', 'moved': len(moved)}
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
    kept = collections.Counter(r['cause_source'] for r in active(spec))
    print(json.dumps({'spec': str(out), 'moved_to_build_checklist': len(moved), 'kept_on_fmea': dict(kept), 'severity_4_items_now_on_the_checklist': sum(1 for r in spec['rows'] if r.get('status') == 'checklist' and r.get('severity') == 4)}, indent=2))
    return 0


# The stage contract: apply, check --copy and draw. They read parsed documents and open no file the copy and its upstream copies do not hold.

C1V_COMMIT = 'cfa37cd79d778854d2f3af6edaef6958569cffed'
SCHEMA_PATH = SKILL / 'references' / 'fmea-early.schema.json'
SCHEMA_NAME = 'skills/fmea/references/fmea-early.schema.json'
UPSTREAM = [('n2', 'n2', 'n2-chart-*.json'), ('ffbd', 'ffbd', 'ffbd-v1-*.json'), ('flows', 'data-flows', 'data-flows-v1-*.json')]
RECORD_ID = r'^(FM\.\d+|RES\.FM\.\d+|REV\.\d+|EFF\.fmea\.CR-\d+)$'
DERIVED = ['rpn', 'criticality_category']
RECORD_CHECKS = ['K2', 'K5', 'K6', 'K8', 'K10', 'K14', 'K15', 'K16']
STAGE_CHECKS = ['K3', 'K4', 'K7', 'K9', 'K11']


def need_jsonschema():
    try:
        import jsonschema
    except Exception as error:
        raise SC.BadInput(f'the jsonschema module is missing ({type(error).__name__})')
    return jsonschema


def read_file(path, what, parse):
    try:
        return parse(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise SC.BadInput(f'{what} {path} cannot be read: {error}')


def text_of(value):
    return '' if value is None else str(value)


def checkable(spec):
    """The spec with the keys the checks index filled in. A row with a key missing then fails its own rule, and no check raises."""
    if not isinstance(spec.get('rows'), list):
        raise SC.BadInput('the spec has no rows list')
    rows = []
    for n, row in enumerate(spec['rows']):
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            raise SC.BadInput(f'spec row {n} has no id')
        target = row.get('target') if isinstance(row.get('target'), dict) else {}
        row = {**row, 'target': {**target, **{k: target.get(k) if isinstance(target.get(k), str) else None for k in ['kind', 'ref']}},
               **{k: text_of(row.get(k)) for k in PROSE + BASES}}
        if row.get('exchanges') is None:
            row.pop('exchanges', None)
        review = row.get('owner_review')
        if review:
            review = review if isinstance(review, dict) else {}
            row['owner_review'] = {**review, 'words': text_of(review.get('words')) if isinstance(review.get('words'), str) else ''}
        rows.append(row)
    gaps = [{**g, 'kind': g.get('kind'), 'ref': g.get('ref')} for g in spec.get('gaps') or [] if isinstance(g, dict)]
    reviews = [{**r, 'row_ids': r['row_ids'] if isinstance(r.get('row_ids'), list) else []} for r in spec.get('reviews') or [] if isinstance(r, dict)]
    quiet = [{**q, 'baseline_sentence': text_of(q.get('baseline_sentence'))} for q in spec.get('no_credible_failure') or [] if isinstance(q, dict)]
    return {**spec, 'rows': rows, 'gaps': gaps, 'reviews': reviews, 'no_credible_failure': quiet, 'baseline': text_of(spec.get('baseline'))}


def upstream_files(args):
    """For n2, ffbd and flows: the file name, the parsed document and the copy path of the upstream copy this check reads."""
    found = {}
    for key, stage, pattern in UPSTREAM:
        if stage not in args.upstream:
            raise SC.BadInput(f'fmea needs --upstream {stage}=<copy>')
        docs = SC.copy_docs(args.upstream[stage])
        try:
            name, doc = SC.one_file(docs, pattern)
        except SC.BadInput as error:
            raise SC.BadInput(f'the {stage} copy: {error}')
        found[key] = (name, doc, args.upstream[stage])
    return found


def contract_model(args, spec, files):
    scales = read_file(args.scales, 'the scales file', json.loads) if args.scales else None
    rulings = read_file(args.rulings, 'the rulings file', str) if getattr(args, 'rulings', None) else None
    try:
        return Model.from_docs(spec, files['n2'][1], files['ffbd'][1], files['flows'][1], {k: v[0] for k, v in files.items()}, scales, rulings)
    except Blocked as error:
        raise SC.BadInput(str(error))
    except (KeyError, TypeError, AttributeError) as error:
        raise SC.BadInput(f'an upstream copy has the wrong shape: {type(error).__name__} {error}')


def pin_current(pin, folder, name):
    """True when the upstream file is the file the spec pinned.

    The bytes of the copy file are compared first. merge.py rewrites every file it copies, so a copy no record touched also counts as
    current when its provenance lists the pin as the hash of that baseline file and applied holds no record for the file.
    """
    if not pin:
        return False
    path = Path(folder) / name if Path(folder).is_dir() else Path(folder)
    if SC.sha256_bytes(path) == pin:
        return True
    provenance = path.parent / SC.PROVENANCE
    if not provenance.exists():
        return False
    doc = read_file(provenance, 'the provenance', json.loads)
    baseline = [s for s in doc.get('sources', []) if isinstance(s, dict) and os.path.basename(str(s.get('path', ''))) == name and s.get('sha256') == pin]
    return bool(baseline) and not any(isinstance(a, dict) and a.get('artifact') == name for a in doc.get('applied', []))


def stale_pins(spec, files, scales_path):
    """The names of the inputs whose pinned hash no longer matches the copy that was read."""
    pins = spec.get('source_hashes') if isinstance(spec.get('source_hashes'), dict) else {}
    stale = [key for key, (name, _, folder) in files.items() if not pin_current(pins.get(key), folder, name)]
    if scales_path and pins.get('scales') != SC.sha256_bytes(scales_path):
        stale.append('scales')
    return stale


def contract_register(spec, model, files):
    """The register the spec yields, row by row. Returns the register, the evidence of each held row, and the rows it cannot hold with the reason."""
    held, evidence, unheld = [], {}, {}
    for row in active(spec):
        if not is_rated(row):
            continue
        try:
            source = model.source(row)
            if source is None:
                raise ValueError(f'target {row["target"]} is not in the upstream copies')
            held.append(register_row(row, source, model.scales))
            evidence[row['id']] = {'source': source}
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as error:
            unheld[row['id']] = f'{type(error).__name__} {error}'
    register = {'_schema': 'module-8.fmea-early.v1', '_output_path': 'fmea-early-v1.json',
                '_upstream_refs': {'ffbd': files['ffbd'][0], 'n2_matrix': files['n2'][0], 'data_flows': files['flows'][0], 'rating_scales': 'rating-scales.json'},
                'produced_at': stamp(), 'produced_by': 'prd:fmea', 'system_name': text_of(spec.get('system_name')),
                'rating_scales_version': str(model.scales.get('version', 'unversioned')), 'failure_modes': held}
    return register, evidence, unheld


def schema_ids(jsonschema, register):
    """Row ids with a schema error, and the errors that sit at the root of the register."""
    validator = jsonschema.Draft7Validator(read_file(SCHEMA_PATH, 'the schema', json.loads))
    ids, root = [], []
    for error in sorted(validator.iter_errors(register), key=lambda e: [str(p) for p in e.absolute_path]):
        path = list(error.absolute_path)
        if len(path) >= 2 and path[0] == 'failure_modes' and isinstance(path[1], int):
            ids.append(register['failure_modes'][path[1]]['id'])
        else:
            root.append(f'/{"/".join(map(str, path))}: {error.message}'[:200])
    return list(dict.fromkeys(ids)), list(dict.fromkeys(root))


# The G-1 rules. Each reports under its own row ID of the fmea section of g1-n2-interfaces-fmea.md and cites the source line of that row.
# A register rule judges the register the spec yields, one entry per active row. A field a row cannot supply is None, so its rule fails and nothing raises.
# A residual rule judges fmea-residual-risks-*.json. Its evidence IDs are record IDs, RES.FM.<n>. The prefix keeps them from the early rows, which have the same FM.<n> numbers.
# The rows that have no rule here, and the reason for each, are in references/checks.md.

RESIDUAL_GLOB = 'fmea-residual-risks-*.json'
RESIDUAL_SCHEMA_PATH = SKILL / 'references' / 'fmea-residual.schema.json'
RESIDUAL_SCHEMA = 'module-8.fmea-residual.v1'
BANDS = ['LOW', 'MEDIUM LOW', 'MEDIUM', 'MEDIUM HIGH', 'HIGH']
EFFORT = re.compile(r'\b\d+(\.\d+)?\s*(hrs?|hours?|days?|weeks?)\b', re.I)
NO_SCALES = '--scales is not given, so the scales file and the criticality bands cannot be judged'
NO_RESIDUAL = f'the copy holds no {RESIDUAL_GLOB}'


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def safe_band(scales, rpn):
    try:
        return band(scales, rpn)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def register_entries(spec, view, model):
    """One entry per active spec row: the register row the spec yields. raw is the row as the spec holds it, row the row the checks index."""
    functions = {f['id'] for f in model.ffbd['functions'] if isinstance(f, dict) and 'id' in f}
    where = {'function': functions, 'interface': model.cells, 'data_flow': model.flow_names}
    entries = []
    for raw, row in zip(spec['rows'], view['rows']):
        if row.get('status', 'active') != 'active':
            continue
        kind, ref = row['target'].get('kind'), row['target'].get('ref')
        try:
            source = model.source(row)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            source = None
        register_kind, register_ref = REGISTER_KINDS.get(kind), ref
        if source and kind == 'external':
            register_ref = source.get('flow') or ref
        elif source and kind == 'loop':
            register_ref = (source.get('hops') or [ref])[0]
        s, l = row.get('severity'), row.get('likelihood')
        items = raw.get('candidate_mitigation', [])
        if isinstance(items, list):
            items = [{'id': m.get('id', f'M{i + 1}'), 'summary': m.get('summary'), 'kb_refs': m.get('kb_refs', [])} if isinstance(m, dict) else None for i, m in enumerate(items)]
        else:
            items = None
        entries.append({'id': row['id'], 'kind': register_kind, 'ref': register_ref, 'row': row, 'raw': raw, 'severity': s, 'likelihood': l, 'detectability': row.get('detectability'),
                        'rpn': s * l if is_int(s) and is_int(l) else None, 'stored_rpn': raw.get('rpn'), 'items': items,
                        'resolved': isinstance(register_ref, str) and register_kind in where and register_ref in where[register_kind]})
    return entries


def mitigations_off(items):
    return items is None or any(m is None or not isinstance(m['id'], str) or not isinstance(m['summary'], str) or not isinstance(m['kb_refs'], list)
                                or not all(isinstance(k, str) for k in m['kb_refs']) for m in items)


def rpn_ok(e):
    """RPN is an integer from 1 to 20 and severity times likelihood. A stored rpn that is anything else fails too."""
    stored = e['stored_rpn']
    return e['rpn'] is not None and 1 <= e['rpn'] <= 20 and (stored is None or (is_int(stored) and stored == e['rpn']))


def band_ok(e, c):
    derived = safe_band(c.scales, e['rpn'])
    return derived in BANDS and e['raw'].get('criticality_category') in (None, derived)


def has_action(e):
    return bool(e['raw'].get('candidate_mitigation'))


def chart_pairs(e):
    """The cell a row takes in the before chart, and in the after chart. A row with no corrective action keeps its own cell."""
    before = (e['severity'], e['likelihood'])
    after = (e['raw'].get('adjusted_severity'), e['raw'].get('adjusted_likelihood')) if has_action(e) else before
    return before, after


def placed(pair):
    return in_range(pair[0], 1, 4) and in_range(pair[1], 1, 5)


def banded(c, pair):
    return placed(pair) and safe_band(c.scales, pair[0] * pair[1]) in BANDS


def block_scored(c):
    """K9 for each row: the rows that share the one score set most rows share, and the rows that share a likelihood basis word for word."""
    rated = [e for e in c.entries if is_rated(e['row'])]
    out = []
    if len(rated) >= 8:
        triple, count = collections.Counter((e['severity'], e['likelihood'], e['detectability']) for e in rated).most_common(1)[0]
        if count / len(rated) > 0.5:
            out += [e['id'] for e in rated if (e['severity'], e['likelihood'], e['detectability']) == triple]
        for basis, count in collections.Counter(e['row'].get('likelihood_basis', '').strip().lower() for e in rated).items():
            if basis and count > 2:
                out += [e['id'] for e in rated if e['row'].get('likelihood_basis', '').strip().lower() == basis]
    return list(dict.fromkeys(out))


def covers(spans, low, high):
    edge = low - 1
    for lo, hi in spans:
        if lo != edge + 1 or hi < lo:
            return False
        edge = hi
    return edge == high


def scale_problems(name, scale, low, high):
    """Problems of one scale block in the shape of the c1v rating scales file: scale_range, and a list of levels that each hold conditions."""
    if not isinstance(scale, dict):
        return [f'{name} is missing or not an object']
    out = [] if scale.get('scale_range') == [low, high] else [f'{name}/scale_range is not [{low}, {high}]']
    levels = scale.get('levels')
    if not isinstance(levels, list):
        return out + [f'{name}/levels is not a list']
    by_rating = {l.get('rating'): l for l in levels if isinstance(l, dict)}
    for n in range(low, high + 1):
        conditions = by_rating.get(n, {}).get('conditions')
        if not (isinstance(conditions, list) and conditions and all(filled(x) for x in conditions)):
            out.append(f'{name}/levels: rating {n} holds no conditions')
    return out


def severity_problems(c):
    scale = c.scales.get('severity')
    out = scale_problems('severity', scale, 1, 4)
    if not (isinstance(scale, dict) and filled(scale.get('assignment_rule'))):
        out.append('severity/assignment_rule is missing')
    return out


def detectability_problems(c):
    scale = c.scales.get('detectability_scale')
    out = scale_problems('detectability_scale', scale, 1, 5)
    if not (isinstance(scale, dict) and filled(scale.get('direction'))):
        out.append('detectability_scale/direction is missing')
    return out


def rpn_scale_problems(c):
    out = []
    matrix = c.scales.get('rpn_matrix')
    cells = matrix.get('cells') if isinstance(matrix, dict) else None
    if not (isinstance(cells, dict) and all(cells.get(f'L{l}_S{s}') == s * l for l in range(1, 6) for s in range(1, 5))):
        out.append('rpn_matrix/cells does not hold L<l>_S<s> = severity times likelihood for every cell')
    ranges = c.scales.get('criticality_ranges')
    if not (isinstance(ranges, list) and all(isinstance(r, dict) for r in ranges)):
        return out + ['criticality_ranges is not a list of {rpn_min, rpn_max, category}']
    if sorted(str(r.get('category')) for r in ranges) != sorted(BANDS):
        out.append(f'criticality_ranges does not hold each of {", ".join(BANDS)} once')
    spans = sorted((r['rpn_min'], r['rpn_max']) for r in ranges if is_int(r.get('rpn_min')) and is_int(r.get('rpn_max')))
    if len(spans) != len(ranges) or not covers(spans, 1, 20):
        out.append('criticality_ranges does not cover the RPN values 1 to 20 once each')
    return out


# Residual rows. Each test gets the row and the context and returns True when the row passes.

def residual_scores(row):
    s, l, d = row.get('severity'), row.get('likelihood'), row.get('detectability')
    return (s, l, d) if in_range(s, 1, 4) and in_range(l, 1, 5) and in_range(d, 1, 5) else None


def residual_weighted_ok(row):
    w, scores = row.get('weighted_rpn'), residual_scores(row)
    if isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0:
        return False
    return scores is None or abs(w - scores[0] * scores[1] * 100 / scores[2]) < 1e-6


def residual_flag_ok(row, c):
    """flagged_high_rpn is severity * likelihood * 100 / detectability over the threshold, as shouldFlagHighRpn computes it. A row with no threshold at hand keeps only its type."""
    flag, scores = row.get('flagged_high_rpn'), residual_scores(row)
    return isinstance(flag, bool) and (scores is None or c.threshold is None or flag == (scores[0] * scores[1] * 100 / scores[2] > c.threshold))


def residual_anchor_ok(row):
    anchor = row.get('decision_anchor')
    if anchor is None:
        return row.get('predecessor_ref') != 'new'
    return isinstance(anchor, dict) and matches(r'DN\.\d{2,}', anchor.get('decision_node_id')) and filled(anchor.get('alternative_id')) and matches(r'AV\.\d{2,}', anchor.get('architecture_vector_id'))


def residual_controls_ok(row):
    controls = row.get('landed_controls', [])
    return isinstance(controls, list) and all(isinstance(x, dict) and x.get('kind') in ['nfr', 'form', 'interface_contract', 'audit_cross_cut'] and isinstance(x.get('ref'), str)
                                              and ('summary' not in x or isinstance(x['summary'], str)) for x in controls)


def residual_rpn_ok(row):
    scores = residual_scores(row)
    return in_range(row.get('rpn'), 1, 20) and (scores is None or row['rpn'] == scores[0] * scores[1])


def residual_summary_off(c):
    summary = c.residual.get('summary')
    if not isinstance(summary, dict):
        return ['summary']
    out = [f'summary/{k}' for k in ['total', 'new_modes', 'surviving_modes', 'flagged_high_rpn'] if not (is_int(summary.get(k)) and summary[k] >= 0)]
    by = summary.get('by_criticality')
    if not isinstance(by, dict):
        return out + ['summary/by_criticality']
    return out + [f'summary/by_criticality/{k}' for k in BANDS if not (is_int(by.get(k)) and by[k] >= 0)]


def each(test):
    """A judge for a register rule: the IDs of the active rows that fail the test."""
    return lambda c: [e['id'] for e in c.entries if not test(e, c)]


def each_residual(test):
    """A judge for a residual rule: the IDs, prefixed `residual:`, of the residual rows that fail the test."""
    return lambda c: [tag for tag, row in c.residual_rows if not test(row, c)]


def stage_if(test, item):
    return lambda c: [] if test(c) else [item]


def row_in(field, values):
    return lambda row, c: row.get(field) in values


RESIDUAL_REFS = ['fmea_early', 'decision_network', 'form_function_map', 'interface_specs', 'rating_scales']
# (rule ID, class, input the rule needs, judge). The guide row of a rule is its rule ID. A judge returns the failing IDs or items. Every rule of the table is reported.
G1_RULES = [
    ('R001', 'record', None, each(lambda e, c: matches(r'FM\.\d{2,}', e['id']))),
    ('R002', 'record', None, each(lambda e, c: e['kind'] in REGISTER_KINDS.values())),
    ('R003', 'record', None, each(lambda e, c: e['resolved'])),
    ('R004', 'record', None, each(lambda e, c: filled(e['row']['failure_mode']))),
    ('R005', 'record', None, each(lambda e, c: filled(e['row']['potential_cause']))),
    ('R006', 'record', None, each(lambda e, c: filled(e['row']['potential_effect']))),
    ('R007', 'record', None, each(lambda e, c: in_range(e['severity'], 1, 4))),
    ('R008', 'record', None, each(lambda e, c: in_range(e['likelihood'], 1, 5))),
    ('R009', 'record', None, each(lambda e, c: in_range(e['detectability'], 1, 5))),
    ('R010', 'record', None, each(lambda e, c: rpn_ok(e))),
    ('R011', 'record', 'scales', each(lambda e, c: band_ok(e, c))),
    ('R012', 'record', None, each(lambda e, c: not mitigations_off(e['items']))),
    ('R016', 'stage', None, stage_if(lambda c: filled(c.spec.get('system_name')), 'system_name')),
    ('R018', 'stage', 'scales', stage_if(lambda c: filled(c.scales.get('version')), 'rating_scales_version')),
    ('R019', 'stage', None, stage_if(lambda c: bool(c.register['failure_modes']), 'failure_modes')),
    ('R021', 'record', 'residual', each_residual(lambda r, c: matches(r'FM\.\d{2,}', r.get('id')))),
    ('R022', 'record', 'residual', each_residual(lambda r, c: r.get('predecessor_ref') == 'new' or matches(r'FM\.\d{2,}', r.get('predecessor_ref')))),
    ('R023', 'record', 'residual', each_residual(lambda r, c: isinstance(r.get('form_refs'), list) and bool(r['form_refs'])
                                                                         and all(isinstance(x, dict) and matches(r'FR\.\d{2,}', x.get('form_id')) for x in r['form_refs']))),
    ('R024', 'record', 'residual', each_residual(lambda r, c: isinstance(r.get('form_refs'), list)
                                                                         and all(isinstance(x, dict) and x.get('role') in ['primary', 'secondary', 'fallback', 'audit-cross-cut'] for x in r['form_refs']))),
    ('R025', 'record', 'residual', each_residual(lambda r, c: residual_anchor_ok(r))),
    ('R026', 'record', 'residual', each_residual(lambda r, c: residual_scores(r) is not None)),
    ('R027', 'record', 'residual', each_residual(lambda r, c: in_range(r.get('recoverability'), 1, 5))),
    ('R028', 'record', 'residual', each_residual(lambda r, c: residual_rpn_ok(r))),
    ('R029', 'record', 'residual', each_residual(lambda r, c: residual_weighted_ok(r))),
    ('R030', 'record', 'residual', each_residual(lambda r, c: r.get('criticality_category') in BANDS)),
    ('R031', 'record', 'residual', each_residual(residual_flag_ok)),
    ('R032', 'record', 'residual', each_residual(lambda r, c: r.get('mitigation_status') in ['none', 'committed', 'partial', 'deferred'])),
    ('R033', 'record', 'residual', each_residual(lambda r, c: residual_controls_ok(r))),
    ('R034', 'record', 'residual', each_residual(lambda r, c: 'open_residual_risk' not in r or filled(r['open_residual_risk']))),
    ('R035', 'stage', 'residual', lambda c: ([] if c.residual.get('_schema') == RESIDUAL_SCHEMA else ['_schema'])
                                                                      + [f'_upstream_refs/{k}' for k in RESIDUAL_REFS if not (isinstance(c.residual.get('_upstream_refs'), dict) and isinstance(c.residual['_upstream_refs'].get(k), str))]),
    ('R036', 'stage', 'residual', stage_if(lambda c: matches(r'AV\.\d{2,}', c.residual.get('selected_architecture_id')), 'selected_architecture_id')),
    ('R037', 'stage', 'residual', stage_if(lambda c: is_int(c.residual.get('high_rpn_flag_threshold')) and c.residual['high_rpn_flag_threshold'] >= 1, 'high_rpn_flag_threshold')),
    ('R038', 'stage', 'residual', stage_if(lambda c: isinstance(c.residual.get('failure_modes'), list) and bool(c.residual['failure_modes']), 'failure_modes')),
    ('R039', 'stage', 'residual', residual_summary_off),
    ('R087', 'stage', None, lambda c: c.results['K3']['problems']),
    # The cited lines of R088 and R090 are prose and name no field. The c1v names come from the c1v sample register, which the c1v cell map repeats.
    ('R088', 'record', None, each(lambda e, c: isinstance(e['raw'].get('failure_effects'), list) and bool(e['raw']['failure_effects'])
                                                                                  and all(filled(x) for x in e['raw']['failure_effects']))),
    ('R089', 'record', None, each(lambda e, c: filled(e['raw'].get('potential_cause')))),
    ('R090', 'record', None, each(lambda e, c: e['raw'].get('mmmme') in list(SOURCES))),
    ('R092', 'stage', 'scales', severity_problems),
    ('R094', 'stage', 'scales', rpn_scale_problems),
    ('R095', 'record', None, block_scored),
    ('R096', 'stage', 'scales', detectability_problems),
    ('R097', 'record', None, each(lambda e, c: in_range(e['detectability'], 1, 5)
                                                                                           and (e['stored_rpn'] is None or e['stored_rpn'] == e['rpn']))),
    ('R098', 'record', 'scales', each(lambda e, c: safe_band(c.scales, e['rpn']) != 'HIGH' or has_action(e))),
    ('R099', 'record', None, each(lambda e, c: not has_action(e) or placed((e['raw'].get('adjusted_severity'), e['raw'].get('adjusted_likelihood'))))),
    ('R100', 'record', None, each(lambda e, c: not has_action(e) or (isinstance(e['raw'].get('corrective_action_effort'), str)
                                                                                                                                  and EFFORT.search(e['raw']['corrective_action_effort']) is not None))),
    ('R101', 'stage', None, each(lambda e, c: all(placed(p) for p in chart_pairs(e)))),
    ('R102', 'stage', 'scales', each(lambda e, c: all(banded(c, p) for p in chart_pairs(e)))),
    ('R103', 'record', None, each(lambda e, c: filled(e['raw'].get('troubleshooting')))),
]


def residual_file(args):
    """The residual artifact of the copy, or None when the copy holds none."""
    if not any(n.startswith(RESIDUAL_GLOB.split('*')[0].rstrip('-')) for n in args.docs):
        return None
    residual = SC.one_doc(args.docs, RESIDUAL_GLOB)
    if not isinstance(residual, dict):
        raise SC.BadInput(f'the {RESIDUAL_GLOB} file is not a JSON object')
    return residual


def g1_rules(report, spec, view, model, args, register, results, who):
    residual = residual_file(args)
    rows = residual.get('failure_modes') if residual else None
    rows = rows if isinstance(rows, list) else []
    scales = model.scales if isinstance(model.scales, dict) else {}
    threshold = residual.get('high_rpn_flag_threshold') if residual else None
    ctx = types.SimpleNamespace(spec=spec, view=view, model=model, scales=scales, register=register, results=results, who=who, residual=residual or {},
                                entries=register_entries(spec, view, model), threshold=threshold if in_range(threshold, 1, 10 ** 9) else 100,
                                residual_rows=[(f'RES.{r["id"]}' if isinstance(r, dict) and filled(r.get('id')) else f'RES.#{i}', r if isinstance(r, dict) else {}) for i, r in enumerate(rows)])
    missing = {'scales': None if args.scales else NO_SCALES, 'residual': None if residual is not None else NO_RESIDUAL}
    for rid, rule_class, needs, judge in sorted(G1_RULES, key=lambda r: r[0]):
        if needs and missing[needs]:
            report.not_run(f'FMEA.{rid}', f'FMEA.{rid}', rule_class, missing[needs])
        elif rule_class == 'record':
            report.per_record(f'FMEA.{rid}', f'FMEA.{rid}', judge(ctx))
        else:
            report.rule(f'FMEA.{rid}', f'FMEA.{rid}', 'stage', judge(ctx))


def check_copy(args, report):
    jsonschema = need_jsonschema()
    spec = SC.one_doc(args.docs, 'fmea-spec-*.json')
    if not isinstance(spec, dict):
        raise SC.BadInput('the spec is not an object')
    view = checkable(spec)
    files = upstream_files(args)
    model = contract_model(args, view, files)
    who = {}
    results = {c['id']: c for c in run_checks(view, model, None, who)['checks']}
    report.source(SCHEMA_NAME, C1V_COMMIT, SC.sha256_bytes(SCHEMA_PATH))

    report.rule('FMEA.PINS', 'FMEA.PINS', 'stage', stale_pins(spec, files, args.scales))
    for check in ['K2', 'K3', 'K4', 'K5', 'K6', 'K7', 'K8', 'K9', 'K10', 'K11']:
        if check == 'K10' and who['K10.unverified']:
            reason = f'--rulings is not given, so the owner words of {len(who["K10.unverified"])} rows are not checked against the rulings file: ' + ', '.join(who['K10.unverified'][:10])
            report.not_run('FMEA.K10', 'FMEA.K10', 'record', reason + (f'. Rows already failing: {", ".join(who["K10"][:10])}' if who['K10'] else ''))
        elif check in RECORD_CHECKS:
            report.per_record(f'FMEA.{check}', f'FMEA.{check}', who[check])
        else:
            report.rule(f'FMEA.{check}', f'FMEA.{check}', 'stage', results[check]['problems'])

    register, _, unheld = contract_register(view, model, files)
    if args.scales:
        report.per_record('FMEA.K12', 'FMEA.K12', rpn_off(register, model.scales))
    else:
        report.not_run('FMEA.K12', 'FMEA.K12', 'record', '--scales is not given, so the register has no criticality bands to check')
    report.per_record('FMEA.K13', 'FMEA.K13', list(unheld))
    for check in ['K14', 'K15', 'K16']:
        report.per_record(f'FMEA.{check}', f'FMEA.{check}', who[check])
    report.per_record('FMEA.K6B', 'FMEA.K6B', [r['id'] for r in active(view) if is_rated(r) and any(len(str(r.get(k, '')).split()) < 6 for k in BASES)])
    if args.scales:
        ids, root = schema_ids(jsonschema, register)
        report.per_record('FMEA.S1', 'FMEA.S1', ids)
        report.rule('FMEA.S1.root', 'FMEA.S1.root', 'stage', root)
    else:
        report.not_run('FMEA.S1', 'FMEA.S1', 'record', '--scales is not given, so the register has no criticality bands to validate')
        report.not_run('FMEA.S1.root', 'FMEA.S1.root', 'stage', '--scales is not given, so the register has no criticality bands to validate')
    g1_rules(report, spec, view, model, args, register, results, who)


def contract_check(args, report):
    try:
        check_copy(args, report)
    except Blocked as error:
        raise SC.BadInput(str(error))
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise SC.BadInput(f'a file of the copy has a shape this check cannot read: {type(error).__name__} {error}')


def body_problems(rid, body, wanted, validator):
    """Problems of one record body, a spec row, judged by the element of the pinned schema. The script derives rpn and the band, so a body holds neither."""
    out = [f'{rid}: {key} is required and missing' for key in wanted if key not in body]
    target = body.get('target')
    if isinstance(target, dict):
        if target.get('kind') not in REGISTER_KINDS:
            out.append(f'{rid}: target/kind {target.get("kind")!r} is not one of {", ".join(REGISTER_KINDS)}')
        if not isinstance(target.get('ref'), str):
            out.append(f'{rid}: target/ref is required and missing')
    elif 'target' in body:
        out.append(f'{rid}: target is not an object')
    out += [f'{rid}: {k} is not an integer' for k in SCORES if k in body and (not isinstance(body[k], int) or isinstance(body[k], bool))]
    if out:
        return out
    try:
        entry = register_row({**body, 'id': rid}, {'text': '', 'flow': None, 'hops': [target['ref']]}, None)
    except (KeyError, TypeError, AttributeError) as error:
        return [f'{rid}: a field has the wrong shape, {type(error).__name__} {error}']
    del entry['criticality_category']
    return [f'{rid}: {"/".join(map(str, e.absolute_path)).replace("target_ref", "target", 1) or "body"}: {e.message}'[:300] for e in validator.iter_errors(entry)]


class LoneModel:
    """A model with no upstream copy. apply judges one record body with it, so a rule that reads a chart, a flow or a scales file sees nothing."""
    paths = rulings_text = None
    scales, ffbd = {}, {'functions': []}
    cells, flow_names, functions, externals, loops, groups = {}, {}, {}, {}, {}, {}

    def source(self, row):
        return None

    def targets(self):
        return []

    def rulings(self):
        return None


# The record rules that a row body alone decides. R003 reads an upstream copy, R011 and R098 read the scales, R095 reads every row.
APPLY_RULES = [r for r in ('R001', 'R002', 'R004', 'R005', 'R006', 'R007', 'R008', 'R009', 'R010', 'R012', 'R088', 'R089', 'R090', 'R097', 'R099', 'R100', 'R103')]


def row_rule_problems(rid, body):
    """The record rules of check that one row body fails. apply refuses the same rows that check refuses at fold."""
    view = checkable({'rows': [{**body, 'id': rid}], 'baseline': ''})
    out, who = [], {}
    results = {c['id']: c for c in run_checks(view, LoneModel(), None, who)['checks']}
    for check in ('K6', 'K14', 'K15', 'K16'):
        if results[check]['status'] != 'PASS':
            out += [f'{rid}: FMEA.{check} fails. {problem}' for problem in results[check]['problems']]
    ctx = types.SimpleNamespace(entries=register_entries({'rows': [{**body, 'id': rid}]}, view, LoneModel()), scales={})
    for rule_id, rule_class, needs, judge in G1_RULES:
        if rule_id in APPLY_RULES and judge(ctx):
            out.append(f'{rid}: FMEA.{rule_id} fails (FMEA.{rule_id})')
    return out


def residual_problems(rid, body, jsonschema):
    """A residual row body: the element of the pinned residual schema, which ignores unknown keys, then the residual record rules."""
    element = SC.zod_view(read_file(RESIDUAL_SCHEMA_PATH, 'the residual schema', json.loads)['properties']['failure_modes']['items'])
    row = {**body, 'id': rid[len('RES.'):]}
    errors = sorted(jsonschema.Draft7Validator(element).iter_errors(row), key=lambda e: [str(p) for p in e.absolute_path])
    out = [f'{rid}: {"/".join(map(str, e.absolute_path)) or "body"}: {e.message}'[:300] for e in errors]
    if out:
        return out
    ctx = types.SimpleNamespace(residual_rows=[(rid, row)], threshold=None)
    return [f'{rid}: FMEA.{rule_id} fails (FMEA.{rule_id})' for rule_id, rule_class, needs, judge in G1_RULES if needs == 'residual' and rule_class == 'record' and judge(ctx)]


def review_problems(rid, body):
    """A review body, as the review command writes it into reviews."""
    out = []
    if body.get('kind') not in ('owner', 'independent'):
        out.append(f'{rid}: kind is not owner or independent')
    out += [f'{rid}: {k} is required and missing' for k in ('reviewer', 'date') if not filled(body.get(k))]
    ids = body.get('row_ids')
    if not (isinstance(ids, list) and ids and all(filled(i) for i in ids)):
        out.append(f'{rid}: row_ids must list the rows the review read')
    return out


def contract_apply(records, args):
    jsonschema = need_jsonschema()
    problems = SC.record_shape_problems(records, RECORD_ID)
    element = read_file(SCHEMA_PATH, 'the schema', json.loads)['properties']['failure_modes']['items']
    validator = jsonschema.Draft7Validator({**element, 'required': [k for k in element['required'] if k not in DERIVED]})
    wanted = ['target' if k == 'target_ref' else k for k in element['required'] if k not in DERIVED and k != 'id']
    for record in records:
        rid = record.get('id') if isinstance(record, dict) else None
        if not (isinstance(rid, str) and record.get('action', 'add') != 'retire' and isinstance(record.get('body'), dict)) or record.get('kind') == 'stage_effect':
            continue
        if re.fullmatch(r'FM\.\d+', rid):
            found = body_problems(rid, record['body'], wanted, validator)
            problems += found or row_rule_problems(rid, record['body'])
        elif re.fullmatch(r'RES\.FM\.\d+', rid):
            problems += residual_problems(rid, record['body'], jsonschema)
        elif re.fullmatch(r'REV\.\d+', rid):
            problems += review_problems(rid, record['body'])
    return problems


def contract_draw(args):
    if not args.scales:
        raise SC.BadInput('draw needs --scales, because each frame shows the criticality band')
    spec = SC.one_doc(args.docs, 'fmea-spec-*.json')
    if not isinstance(spec, dict):
        raise SC.BadInput('the spec is not an object')
    view, files = checkable(spec), upstream_files(args)
    model = contract_model(args, view, files)
    register, evidence, _ = contract_register(view, model, files)
    if not register['failure_modes']:
        raise SC.BadInput('the spec has no rated active row the register can hold, so there is nothing to draw')
    try:
        frames = render_frames(view, model, register, evidence)
    except (KeyError, TypeError, AttributeError) as error:
        raise SC.BadInput(f'a row cannot be drawn: {type(error).__name__} {error}')
    pages = [(f'{f["title"]} {model.groups.get(f["title"], "Feedback loops")}', f['dsl']) for f in frames]
    return SC.scene_from_ofk(pages, f'FMEA {view.get("system_name", "")}'.strip())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('init', help='Pin the inputs and write a spec with one empty row per target.')
    for name in ['n2', 'ffbd', 'flows', 'scales', 'project-id', 'out']:
        p.add_argument('--' + name, required=True)
    p.add_argument('--rulings', help='The file that holds the owner\'s rulings, verbatim.')
    p.add_argument('--from-register', help='An existing fmea-early.v1 file to import rows from.')
    p.set_defaults(run=cmd_init)
    p = sub.add_parser('build', help='Write the register, evidence, page, frames and check report into a new folder.')
    p.add_argument('--spec', required=True), p.add_argument('--out', required=True), p.set_defaults(run=cmd_build)
    p = sub.add_parser('check', help='Run the checks on a spec, and on a built register when given.')
    p.add_argument('--spec', required=True), p.add_argument('--register'), p.set_defaults(run=cmd_check)
    p = sub.add_parser('add', help='Move a spec onto a newer N² and list what needs rows.')
    p.add_argument('--spec', required=True), p.add_argument('--n2', required=True), p.add_argument('--ffbd'), p.add_argument('--out', required=True), p.set_defaults(run=cmd_add)
    p = sub.add_parser('review', help='Apply an owner or independent review file.')
    p.add_argument('--spec', required=True), p.add_argument('--review', required=True), p.add_argument('--rulings', help='The file that holds the owner\'s rulings, verbatim. Sets rulings_file in the new spec.'), p.add_argument('--out', required=True), p.set_defaults(run=cmd_review)
    p = sub.add_parser('triage', help='Move rows whose cause is our own code onto the build checklist.')
    p.add_argument('--spec', required=True), p.add_argument('--words', required=True, help='The owner ruling, verbatim.'), p.add_argument('--date', required=True), p.add_argument('--out', required=True), p.set_defaults(run=cmd_triage)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except Blocked as error:
        print(json.dumps({'verdict': 'BLOCKED', 'reason': str(error)}, indent=2))
        return 2


if __name__ == '__main__':
    sys.exit(SC.main('fmea', sys.argv[1:], main, apply=contract_apply, check=contract_check, draw=contract_draw,
                     check_flags=[('--scales', {'default': None}), ('--rulings', {'default': None})], draw_flags=[('--scales', {'default': None})]))
