"""Core FMEA domain model, rating scales, register builder, and K1..K16 checks."""
import collections
from dataclasses import dataclass
import datetime
import hashlib
import json
from pathlib import Path
import re
import types

SKILL = Path(__file__).resolve().parent.parent
SPEC_SCHEMA = 'prd.fmea-spec.v1'
PROSE = ('failure_mode', 'potential_cause', 'local_effect', 'potential_effect', 'detection_method')
SCORES = ('severity', 'likelihood', 'detectability')
BASES = tuple(s + '_basis' for s in SCORES)
LIMITS = types.MappingProxyType({'severity': 4, 'likelihood': 5, 'detectability': 5})
SOURCES = types.MappingProxyType({
    'Man': 'Human', 'Machine': 'Infrastructure', 'Method': 'Process',
    'Material': 'Dependencies', 'Environment': 'Operating conditions',
})
CONTROLLABILITY = ('preventable', 'recoverable', 'operator_owned')
REPORTED_BY_OUTSIDER = re.compile(
    r'customer report|client report|complain|dispute|client ask|customer ask|sender ask|recipient ask|external party|incident',
    re.I,
)
ASSUMED_SHARE = re.compile(r'\bassum\w*\b.*?(\d+(?:\.\d+)?)\s*%', re.I | re.S)
SHARE_KINDS = 4
REGISTER_KINDS = types.MappingProxyType({
    'function': 'function', 'interface': 'interface', 'external': 'data_flow', 'loop': 'interface',
})


class Blocked(Exception):
    """Raised when an older command cannot proceed on the given inputs."""


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise Blocked(f'Cannot read {path}: {error}') from error


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def group_of(function_id):
    return '.'.join(function_id.split('.')[:2])


def text_of(value):
    return '' if value is None else str(value)


def exchanges(cell):
    """The distinct exchanges one cell carries: each control label, each direct flow, or its shared records."""
    keys = list(dict.fromkeys(c['labels'][0] for c in cell.get('control', []) if c.get('labels') and c['labels'][0]))
    keys += [d['id'] for d in cell.get('direct', []) if d.get('id') not in keys]
    return keys or ['shared records']


class Model:
    """The pinned inputs, and every target a row may name."""

    def __init__(self, spec, spec_path):
        self.spec, self.root = spec, Path(spec_path).resolve().parent
        for key in ('n2', 'ffbd', 'flows', 'scales'):
            if key not in spec.get('inputs', {}):
                raise Blocked(f'Spec input "{key}" is missing.')
        self.paths = {k: (self.root / v).resolve() for k, v in spec['inputs'].items()}
        self.refs, self.where, self.rulings_text = spec['inputs'], self.paths, None
        self.n2, self.ffbd, self.flows, self.scales = (load(self.paths[k]) for k in ('n2', 'ffbd', 'flows', 'scales'))
        self._index()

    @classmethod
    def from_docs(cls, spec, docs, opts=None):
        """Model on parsed documents: docs is (n2, ffbd, flows, names); opts is (scales, rulings)."""
        n2, ffbd, flows, names = docs
        scales, rulings = opts if opts is not None else (None, None)
        model = cls.__new__(cls)
        model.spec, model.root, model.paths = spec, None, None
        model.refs = model.where = names
        model.n2, model.ffbd, model.flows, model.scales, model.rulings_text = n2, ffbd, flows, scales or {}, rulings
        model._index()
        return model

    def _index(self):
        for key in ('interfaces', 'external_interfaces', 'control_loops', 'subsystems'):
            if key not in self.n2:
                raise Blocked(f'{self.where["n2"]} has no "{key}". It is not an N² chart from prd:n2.')
        if 'functions' not in self.ffbd:
            raise Blocked(f'{self.where["ffbd"]} has no "functions". It is not an FFBD from prd:ffbd.')
        self.groups = {g['id']: g['name'] for g in self.n2['subsystems']}
        self.functions = {f['id']: f['name'] for f in self.ffbd['functions'] if not f.get('delves_to') and f['id'].count('.') >= 2}
        self.cells = {c['id']: c for c in self.n2['interfaces']}
        self.externals = {e['id']: e for e in self.n2['external_interfaces']}
        self.loops = {lp['id']: lp for lp in self.n2['control_loops']}
        self.flow_names = {f['id']: f['name'] for f in self.flows.get('entries', [])}

    def hashes(self):
        return {k: digest(p) for k, p in self.paths.items()}

    def targets(self):
        """Every (kind, ref, exchange) that needs a rated row."""
        wanted = [('function', f, None) for f in self.functions]
        wanted += [('interface', c['id'], x) for c in self.cells.values() for x in exchanges(c)]
        wanted += [('external', e, None) for e in self.externals]
        wanted += [('loop', lp, None) for lp in self.loops]
        return wanted

    def _interface_source(self, row, ref):
        cell = self.cells[ref]
        named = ', '.join(self.flow_names.get(x, x) + (f' ({x})' if x in self.flow_names else '') for x in row.get('exchanges', []))
        arrows = sorted({a for c in cell.get('control', []) if c.get('labels') and c['labels'][0] in row.get('exchanges', []) for a in c['arrow_ids']})
        text = (
            f'N² cell {ref}, {cell["from"]} {self.groups.get(cell["from"], "")} to {cell["to"]} {self.groups.get(cell["to"], "")}. '
            f'Exchange: {named or "none named"}' + (f'. FFBD arrows {", ".join(arrows)}' if arrows else '')
        )
        return {'group': cell['from'], 'pair': [cell['from'], cell['to']], 'arrows': arrows, 'text': text, 'pointer': self._pointer(('n2', 'interfaces'), self.n2['interfaces'], ref)}

    def source(self, row):
        """Where a row comes from, in words a reader can follow."""
        kind, ref = row['target']['kind'], row['target']['ref']
        if kind == 'function' and ref in self.functions:
            return {'group': group_of(ref), 'text': f'Function {ref} {self.functions[ref]}', 'pointer': self._pointer(('ffbd', 'functions'), self.ffbd['functions'], ref)}
        if kind == 'interface' and ref in self.cells:
            return self._interface_source(row, ref)
        if kind == 'external' and ref in self.externals:
            ext = self.externals[ref]
            text = f'External exchange {ref} {ext["name"]}, {ext["direction"]}, {ext["external_actor"]}. Data flow {ext.get("source_flow_id")}. Function {ext.get("function")} {self.functions.get(ext.get("function"), "")}'.strip()
            return {'group': ext['subsystem'], 'flow': ext.get('source_flow_id'), 'text': text, 'pointer': self._pointer(('n2', 'external_interfaces'), self.n2['external_interfaces'], ref)}
        if kind == 'loop' and ref in self.loops:
            loop = self.loops[ref]
            return {'group': loop['route'][0], 'hops': loop['hops'], 'text': f'Loop {ref} {loop["name"]}, route {" → ".join(loop["route"])}, cells {", ".join(loop["hops"])}', 'pointer': self._pointer(('n2', 'control_loops'), self.n2['control_loops'], ref)}
        return None

    def rulings(self):
        if self.paths is None:
            return self.rulings_text
        path = self.root / self.spec['rulings_file']
        return path.read_text(encoding='utf-8') if path.exists() else ''

    def _pointer(self, loc, items, ref):
        key, array = loc
        return f'{self.refs[key]}#/{array}/{next(i for i, x in enumerate(items) if x["id"] == ref)}'


def band(scales, rpn):
    ranges = scales['criticality_ranges']
    if isinstance(ranges, list):
        ranges = {r['category']: (r['rpn_min'], r['rpn_max']) for r in ranges}
    return next((name for name, (low, high) in ranges.items() if low <= rpn <= high), None)


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def in_range(value, low, high):
    return is_int(value) and low <= value <= high


def is_rated(row):
    return all(in_range(row.get(k), 1, LIMITS[k]) for k in SCORES)


def is_scored(row):
    return all(is_int(row.get(k)) for k in SCORES)


def register_rows(register):
    rows = register.get('failure_modes') if isinstance(register, dict) else None
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict) and 'id' in r and 'criticality_category' in r and all(is_int(r.get(k)) for k in ('severity', 'likelihood', 'rpn'))]


def rpn_off(register, scales):
    return [row['id'] for row in register_rows(register) if row['rpn'] != row['severity'] * row['likelihood'] or row['criticality_category'] != band(scales, row['rpn'])]


def share_problems(rated):
    level, count = collections.Counter(r['likelihood'] for r in rated).most_common(1)[0]
    shares = [m.group(1) for r in rated if r['likelihood'] == level and (m := ASSUMED_SHARE.search(r['likelihood_basis']))]
    if count / len(rated) > 0.5 and len(shares) / len(rated) > 0.5 and len(set(shares)) <= SHARE_KINDS:
        return [f'{len(shares)} of {len(rated)} rows rest L{level} on an assumed share, and only {len(set(shares))} different shares appear ({", ".join(sorted(set(shares), key=float))}%). Rate each failure from its own count.']
    return []


def active(spec):
    return [r for r in spec['rows'] if r.get('status', 'active') == 'active']


def empty_row(number, target, exchange=None):
    kind, ref = target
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
    path, folder = Path(path).resolve(), Path(out).resolve().parent
    return str(path.relative_to(folder)) if path.is_relative_to(folder) else str(path)


def register_checks(register, scales):
    name = 'The register matches the pinned fmea-early.v1 schema'
    try:
        import jsonschema
        errors = sorted(jsonschema.Draft7Validator(load(SKILL / 'references' / 'fmea-early.schema.json')).iter_errors(register), key=lambda e: list(e.path))
        schema = ('S1', name, [f'{"/".join(map(str, e.path))}: {e.message}' for e in errors[:20]], False, None)
    except ImportError:
        schema = ('S1', name, ['jsonschema is not installed. pip install jsonschema'], True, None)
    off = rpn_off(register, scales)
    return [schema, ('K12', 'RPN equals severity times likelihood and the band follows the scale', [f'{i}: rpn or band does not follow severity times likelihood' for i in off], False, off)]


@dataclass
class _CheckAcc:
    results: list
    who: dict | None

    def add(self, meta, problems, ids=None):
        cid, name, gap = meta
        self.results.append({'id': cid, 'check': name, 'status': ('GAP' if gap else 'FAIL') if problems else 'PASS', 'problems': problems})
        if self.who is not None and ids is not None:
            self.who[cid] = list(dict.fromkeys(ids))


def _check_k2(rows, model, acc):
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
    acc.add(('K2', 'Every target and exchange resolves in the pinned N² and FFBD', False), problems, bad)


def _record_covered(covered, items, model):
    for row in items:
        if model.source(row):
            kind, ref = row['target']['kind'], row['target']['ref']
            for key in (row.get('exchanges') or []) if kind == 'interface' else [None]:
                covered[(kind, ref, key)].append(row['id'])


def _check_k3_k16_k4(spec, model, acc):
    live, listed = active(spec), [r for r in spec['rows'] if r.get('status') == 'checklist']
    covered = collections.defaultdict(list)
    _record_covered(covered, [r for r in live if is_rated(r) and r['failure_mode']], model)
    _record_covered(covered, listed, model)
    gaps = {(g['kind'], g['ref'], g.get('exchange')) for g in spec.get('gaps', []) if g.get('reason')}
    quoted, unquoted = [], []
    for entry in (e for e in spec.get('no_credible_failure', []) if isinstance(e, dict)):
        sentence = text_of(entry.get('baseline_sentence')).strip()
        (quoted if sentence and sentence in spec.get('baseline', '') else unquoted).append(entry)
    for entry in quoted:
        covered[(entry.get('kind'), entry.get('ref'), entry.get('exchange'))].append('no_credible_failure')
    uncovered = [{'kind': k, 'ref': r, 'exchange': x} for k, r, x in model.targets() if not covered[(k, r, x)] and (k, r, x) not in gaps]
    off_baseline = [f'{e.get("kind")} {e.get("ref")}: the no_credible_failure sentence is not a verbatim part of the baseline, so the target stays uncovered' for e in unquoted]
    acc.add(('K3', 'Every leaf function, N² cell exchange, external exchange and loop has a rated active row, a build checklist item, or a no_credible_failure sentence from the baseline', False),
            [f'{u["kind"]} {u["ref"]}' + (f' exchange "{u["exchange"]}"' if u['exchange'] else '') + ' has no rated row' for u in uncovered] + off_baseline)
    untested = [r['id'] for r in listed if not (r.get('candidate_mitigation') and str(r.get('detection_method', '')).strip())]
    acc.add(('K16', 'Every build checklist item says what the code must do and how to test it', False), [f'{len(untested)} checklist items lack a corrective action or a test: {", ".join(untested[:10])}'] if untested else [], untested)
    acc.add(('K4', 'No target is parked as a gap', True), [f'{k} {r} {x or ""}: recorded gap' for k, r, x in sorted(gaps, key=str)])
    return listed, gaps, quoted, uncovered


def _check_k5(live, acc):
    problems, bad = [], []
    for row in live:
        off = [k for k in SCORES if not in_range(row.get(k), 1, LIMITS[k])]
        if len(off) == len(SCORES) and all(row.get(k) is None for k in off):
            problems.append(f'{row["id"]}: not rated')
        else:
            problems += [f'{row["id"]}: {k} {row.get(k)!r} is not an integer from 1 to {LIMITS[k]}' for k in off]
        if off:
            bad.append(row['id'])
    acc.add(('K5', 'Every active row has severity 1 to 4, likelihood 1 to 5 and detectability 1 to 5', False), problems, bad)


def _check_k6(live, acc):
    k6_probs, lacking = [], collections.defaultdict(list)
    for row in live:
        for k in PROSE:
            if not str(row.get(k, '')).strip():
                lacking[f'{k} is empty'].append(row['id'])
        if is_scored(row):
            for k in BASES:
                if len(str(row.get(k, '')).split()) < 6:
                    lacking[f'{k} is empty or under six words'].append(row['id'])
            if row['detectability'] < 4 and REPORTED_BY_OUTSIDER.search(row.get('detectability_basis', '') + ' ' + row.get('detection_method', '')):
                k6_probs.append(f'{row["id"]}: detection relies on an outside report, which the scale rates 4 or 5, but detectability is {row["detectability"]}')
                lacking['outside report'].append(row['id'])
    bad_k6 = [i for ids in lacking.values() for i in ids]
    lacking.pop('outside report', None)
    k6_probs = [f'{what} on {len(ids)} rows: {", ".join(ids[:10])}' + (' …' if len(ids) > 10 else '') for what, ids in lacking.items()] + k6_probs
    acc.add(('K6', 'Every row has its five text fields and a basis sentence for each score', False), k6_probs, bad_k6)


def _check_k7_k8(spec, live, acc):
    acc.add(('K7', 'The deployment baseline is stated before any row is rated', False),
            [] if len(spec.get('baseline', '').split()) >= 8 else ['spec.baseline is empty or too short. State stage, volume, client count and the controls assumed to exist.'])
    groups = collections.defaultdict(list)
    for row in live:
        groups[(json.dumps(row['target'], sort_keys=True), re.sub(r'\W+', ' ', row['potential_cause'].lower()).strip())].append(row['id'])
    acc.add(('K8', 'No two rows on one target share a cause', False),
            [f'{ids} share a target and a cause' for (_, cause), ids in groups.items() if cause and len(ids) > 1],
            [i for (_, cause), ids in groups.items() if cause and len(ids) > 1 for i in ids])


def _check_k9(live, acc):
    rated, problems = [r for r in live if is_rated(r)], []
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
    acc.add(('K9', 'Scores are rated row by row, not in a block', False), problems)
    return rated


def _check_k10(spec, model, acc):
    problems, text, bad, unverified = [], None, [], []
    for row in spec['rows']:
        review = row.get('owner_review')
        if not review:
            continue
        if not review.get('words', '').strip():
            problems.append(f'{row["id"]}: owner_review has no words'); bad.append(row['id'])
        elif not spec.get('rulings_file'):
            problems.append(f'{row["id"]}: owner words are recorded but the spec names no rulings_file. Run review with --rulings <file>, or init with --rulings'); bad.append(row['id'])
        else:
            text = text if text is not None else model.rulings()
            if text is None:
                unverified.append(row['id'])
            elif review['words'] not in text:
                problems.append(f'{row["id"]}: the owner\'s words are not in {spec["rulings_file"]} verbatim'); bad.append(row['id'])
    acc.add(('K10', 'Owner words on a row are verbatim and also in the rulings file', False), problems, bad)
    if acc.who is not None:
        acc.who['K10.unverified'] = unverified


def _check_k14(live, acc):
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
    acc.add(('K14', 'Every row has a corrective action, the risk after it, and its effort', False), problems, bad)


def _check_k15_k11(spec, live, acc):
    unsourced = [r['id'] for r in live if r.get('cause_source') not in SOURCES]
    unknown = [r['id'] for r in live if r.get('controllability') is not None and r['controllability'] not in CONTROLLABILITY]
    k15_probs = [f'{len(ids)} rows have {what}: {", ".join(ids[:10])}' + (' …' if len(ids) > 10 else '') for what, ids in (('no cause_source', unsourced), (f'a controllability outside {", ".join(CONTROLLABILITY)}', unknown)) if ids]
    acc.add(('K15', 'Every cause names its source: Man, Machine, Method, Material or Environment, and a controllability is one of the three dispositions', False), k15_probs, unsourced + unknown)
    reviewed = {i for r in spec.get('reviews', []) if r.get('kind') == 'independent' for i in r.get('row_ids', [])}
    missing = [r['id'] for r in live if r['id'] not in reviewed]
    acc.add(('K11', 'An independent reader has judged every active row against the chart', True), [f'{len(missing)} rows have no independent review: {", ".join(missing[:12])}' + (' …' if len(missing) > 12 else '')] if missing else [])


def run_checks(spec, model, opts=None):
    """Every data check. opts is None or (register, who)."""
    register, who = opts if opts is not None else (None, None)
    acc, live = _CheckAcc([], who), active(spec)
    if model.paths is not None:
        pinned = spec.get('source_hashes', {})
        acc.add(('K1', 'Inputs match the hashes pinned at init', False), [f'{k} changed since it was pinned. Run add against the new file.' for k, v in model.hashes().items() if pinned.get(k) != v])
    _check_k2(spec['rows'], model, acc)
    listed, gaps, quoted, uncovered = _check_k3_k16_k4(spec, model, acc)
    _check_k5(live, acc)
    _check_k6(live, acc)
    _check_k7_k8(spec, live, acc)
    rated = _check_k9(live, acc)
    _check_k10(spec, model, acc)
    _check_k14(live, acc)
    _check_k15_k11(spec, live, acc)
    if register is not None:
        for cid, name, probs, gap, ids in register_checks(register, model.scales):
            acc.add((cid, name, gap), probs, ids)
    counts = {'rows': len(spec['rows']), 'active': len(live), 'build_checklist': len(listed), 'rated': len(rated), 'targets': len(model.targets()), 'uncovered': len(uncovered), 'gaps': len(gaps)}
    verdict = 'ISSUES' if any(r['status'] != 'PASS' for r in acc.results) else 'PASS'
    return {'verdict': verdict, 'checks': acc.results, 'uncovered': uncovered, 'no_credible_failure': quoted, 'counts': counts, 'render_checks': {'R1': 'pending', 'R2': 'pending', 'R3': 'pending'}}


def register_row(row, source, scales):
    ref = row['target']['ref']
    if row['target']['kind'] == 'external':
        ref = source.get('flow') or ref
    if row['target']['kind'] == 'loop':
        ref = source['hops'][0]
    rpn = row['severity'] * row['likelihood']
    return {
        'id': row['id'], 'target_ref': {'kind': REGISTER_KINDS[row['target']['kind']], 'ref': ref},
        'failure_mode': row['failure_mode'], 'potential_cause': row['potential_cause'], 'potential_effect': row['potential_effect'],
        **{k: row[k] for k in SCORES}, 'rpn': rpn, 'criticality_category': band(scales, rpn) if scales else None,
        'candidate_mitigation': [{'id': m.get('id', f'M{i + 1}'), 'summary': m['summary'], 'kb_refs': m.get('kb_refs', [])} for i, m in enumerate(row.get('candidate_mitigation', []))],
        'notes': f'Source: {source["text"]}. Local effect: {row.get("local_effect", "")} Detection: {row.get("detection_method", "")}',
    }


def to_register(spec, model, evidence):
    out = [register_row(row, evidence[row['id']]['source'], model.scales) for row in active(spec) if is_rated(row)]
    return {
        '_schema': 'module-8.fmea-early.v1', '_output_path': 'fmea-early-v1.json',
        '_upstream_refs': {'ffbd': spec['inputs']['ffbd'], 'n2_matrix': spec['inputs']['n2'], 'data_flows': spec['inputs']['flows'], 'rating_scales': spec['inputs']['scales']},
        'produced_at': stamp(), 'produced_by': 'prd:fmea', 'system_name': spec['system_name'],
        'rating_scales_version': str(model.scales.get('version', 'unversioned')), 'failure_modes': out,
    }
