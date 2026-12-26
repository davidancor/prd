"""G-1 rules, residual risk rules, and single-record apply validators for prd:fmea."""
import collections
from dataclasses import dataclass
import json
from pathlib import Path
import re
import types

import stage_contract as SC
from rule_engine import NotRun, RuleSpec, run_rules
from fmea_model import (
    BASES, PROSE, REGISTER_KINDS, SKILL, SOURCES, band, in_range, is_int, is_rated, run_checks, text_of,
)

RESIDUAL_GLOB = 'fmea-residual-risks-*.json'
RESIDUAL_SCHEMA_PATH = SKILL / 'references' / 'fmea-residual.schema.json'
RESIDUAL_SCHEMA = 'module-8.fmea-residual.v1'
BANDS = ('LOW', 'MEDIUM LOW', 'MEDIUM', 'MEDIUM HIGH', 'HIGH')
EFFORT = re.compile(r'\b\d+(\.\d+)?\s*(hrs?|hours?|days?|weeks?)\b', re.I)
NO_SCALES = '--scales is not given, so the scales file and the criticality bands cannot be judged'
NO_RESIDUAL = f'the copy holds no {RESIDUAL_GLOB}'
RESIDUAL_REFS = ('fmea_early', 'decision_network', 'form_function_map', 'interface_specs', 'rating_scales')
APPLY_RULES = (
    'R001', 'R002', 'R004', 'R005', 'R006', 'R007', 'R008', 'R009', 'R010',
    'R012', 'R088', 'R089', 'R090', 'R097', 'R099', 'R100', 'R103',
)


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def safe_band(scales, rpn):
    try:
        return band(scales, rpn)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def read_file(path, what, parse):
    try:
        return parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise SC.BadInput(f'{what} {path} cannot be read: {error}') from error


def _normalize_row(idx, row):
    if not isinstance(row, dict) or not isinstance(row.get('id'), str):
        raise SC.BadInput(f'spec row {idx} has no id')
    target = row.get('target') if isinstance(row.get('target'), dict) else {}
    item = {**row, 'target': {**target, **{k: target.get(k) if isinstance(target.get(k), str) else None for k in ('kind', 'ref')}}, **{k: text_of(row.get(k)) for k in (*PROSE, *BASES)}}
    if item.get('exchanges') is None:
        item.pop('exchanges', None)
    review = item.get('owner_review')
    if review:
        review = review if isinstance(review, dict) else {}
        item['owner_review'] = {**review, 'words': text_of(review.get('words')) if isinstance(review.get('words'), str) else ''}
    return item


def checkable(spec):
    """The spec with the keys the checks index filled in. A row with a key missing then fails its own rule."""
    if not isinstance(spec.get('rows'), list):
        raise SC.BadInput('the spec has no rows list')
    rows = [_normalize_row(idx, row) for idx, row in enumerate(spec['rows'])]
    gaps = [{**g, 'kind': g.get('kind'), 'ref': g.get('ref')} for g in spec.get('gaps') or [] if isinstance(g, dict)]
    reviews = [{**r, 'row_ids': r['row_ids'] if isinstance(r.get('row_ids'), list) else []} for r in spec.get('reviews') or [] if isinstance(r, dict)]
    quiet = [{**q, 'baseline_sentence': text_of(q.get('baseline_sentence'))} for q in spec.get('no_credible_failure') or [] if isinstance(q, dict)]
    return {**spec, 'rows': rows, 'gaps': gaps, 'reviews': reviews, 'no_credible_failure': quiet, 'baseline': text_of(spec.get('baseline'))}


def _resolve_register_target(row, model):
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
    return register_kind, register_ref


def _one_register_entry(raw, row, model_where):
    model, where = model_where
    register_kind, register_ref = _resolve_register_target(row, model)
    sv, lk, raw_items = row.get('severity'), row.get('likelihood'), raw.get('candidate_mitigation', [])
    items = (
        [{'id': m.get('id', f'M{i + 1}'), 'summary': m.get('summary'), 'kb_refs': m.get('kb_refs', [])} if isinstance(m, dict) else None for i, m in enumerate(raw_items)]
        if isinstance(raw_items, list) else None
    )
    return {
        'id': row['id'], 'kind': register_kind, 'ref': register_ref, 'row': row, 'raw': raw,
        'severity': sv, 'likelihood': lk, 'detectability': row.get('detectability'),
        'rpn': sv * lk if is_int(sv) and is_int(lk) else None, 'stored_rpn': raw.get('rpn'), 'items': items,
        'resolved': isinstance(register_ref, str) and register_kind in where and register_ref in where[register_kind],
    }


def register_entries(spec, view, model):
    functions = {f['id'] for f in model.ffbd['functions'] if isinstance(f, dict) and 'id' in f}
    where = {'function': functions, 'interface': model.cells, 'data_flow': model.flow_names}
    return [_one_register_entry(raw, row, (model, where)) for raw, row in zip(spec['rows'], view['rows']) if row.get('status', 'active') == 'active']


def mitigations_off(items):
    return items is None or any(
        m is None or not isinstance(m['id'], str) or not isinstance(m['summary'], str)
        or not isinstance(m['kb_refs'], list) or not all(isinstance(k, str) for k in m['kb_refs'])
        for m in items
    )


def rpn_ok(e):
    stored = e['stored_rpn']
    return e['rpn'] is not None and 1 <= e['rpn'] <= 20 and (stored is None or (is_int(stored) and stored == e['rpn']))


def band_ok(e, c):
    derived = safe_band(c.scales, e['rpn'])
    return derived in BANDS and e['raw'].get('criticality_category') in (None, derived)


def has_action(e):
    return bool(e['raw'].get('candidate_mitigation'))


def chart_pairs(e):
    before = (e['severity'], e['likelihood'])
    after = (e['raw'].get('adjusted_severity'), e['raw'].get('adjusted_likelihood')) if has_action(e) else before
    return before, after


def placed(pair):
    return in_range(pair[0], 1, 4) and in_range(pair[1], 1, 5)


def banded(c, pair):
    return placed(pair) and safe_band(c.scales, pair[0] * pair[1]) in BANDS


def block_scored(c):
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


def scale_problems(name, scale, bounds):
    low, high = bounds
    if not isinstance(scale, dict):
        return [f'{name} is missing or not an object']
    out = [] if scale.get('scale_range') == [low, high] else [f'{name}/scale_range is not [{low}, {high}]']
    levels = scale.get('levels')
    if not isinstance(levels, list):
        return out + [f'{name}/levels is not a list']
    by_rating = {lv.get('rating'): lv for lv in levels if isinstance(lv, dict)}
    for n in range(low, high + 1):
        conditions = by_rating.get(n, {}).get('conditions')
        if not (isinstance(conditions, list) and conditions and all(filled(x) for x in conditions)):
            out.append(f'{name}/levels: rating {n} holds no conditions')
    return out


def severity_problems(c):
    scale = c.scales.get('severity')
    out = scale_problems('severity', scale, (1, 4))
    if not (isinstance(scale, dict) and filled(scale.get('assignment_rule'))):
        out.append('severity/assignment_rule is missing')
    return out


def detectability_problems(c):
    scale = c.scales.get('detectability_scale')
    out = scale_problems('detectability_scale', scale, (1, 5))
    if not (isinstance(scale, dict) and filled(scale.get('direction'))):
        out.append('detectability_scale/direction is missing')
    return out


def rpn_scale_problems(c):
    out = []
    matrix = c.scales.get('rpn_matrix')
    cells = matrix.get('cells') if isinstance(matrix, dict) else None
    if not (isinstance(cells, dict) and all(cells.get(f'L{lk}_S{sv}') == sv * lk for lk in range(1, 6) for sv in range(1, 5))):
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


def residual_scores(row):
    sv, lk, dt = row.get('severity'), row.get('likelihood'), row.get('detectability')
    return (sv, lk, dt) if in_range(sv, 1, 4) and in_range(lk, 1, 5) and in_range(dt, 1, 5) else None


def residual_weighted_ok(row):
    w, scores = row.get('weighted_rpn'), residual_scores(row)
    if isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0:
        return False
    return scores is None or abs(w - scores[0] * scores[1] * 100 / scores[2]) < 1e-6


def residual_flag_ok(row, c):
    flag, scores = row.get('flagged_high_rpn'), residual_scores(row)
    return isinstance(flag, bool) and (scores is None or c.threshold is None or flag == (scores[0] * scores[1] * 100 / scores[2] > c.threshold))


def residual_anchor_ok(row):
    anchor = row.get('decision_anchor')
    if anchor is None:
        return row.get('predecessor_ref') != 'new'
    return isinstance(anchor, dict) and matches(r'DN\.\d{2,}', anchor.get('decision_node_id')) and filled(anchor.get('alternative_id')) and matches(r'AV\.\d{2,}', anchor.get('architecture_vector_id'))


def residual_controls_ok(row):
    controls = row.get('landed_controls', [])
    return isinstance(controls, list) and all(
        isinstance(x, dict) and x.get('kind') in ('nfr', 'form', 'interface_contract', 'audit_cross_cut')
        and isinstance(x.get('ref'), str) and ('summary' not in x or isinstance(x['summary'], str))
        for x in controls
    )


def residual_rpn_ok(row):
    scores = residual_scores(row)
    return in_range(row.get('rpn'), 1, 20) and (scores is None or row['rpn'] == scores[0] * scores[1])


def residual_summary_off(c):
    summary = c.residual.get('summary')
    if not isinstance(summary, dict):
        return ['summary']
    out = [f'summary/{k}' for k in ('total', 'new_modes', 'surviving_modes', 'flagged_high_rpn') if not (is_int(summary.get(k)) and summary[k] >= 0)]
    by = summary.get('by_criticality')
    if not isinstance(by, dict):
        return out + ['summary/by_criticality']
    return out + [f'summary/by_criticality/{k}' for k in BANDS if not (is_int(by.get(k)) and by[k] >= 0)]


def each(test):
    return lambda c: [e['id'] for e in c.entries if not test(e, c)]


def each_residual(test):
    return lambda c: [tag for tag, row in c.residual_rows if not test(row, c)]


def stage_if(test, item):
    return lambda c: [] if test(c) else [item]


G1_RULES = (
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
    ('R023', 'record', 'residual', each_residual(lambda r, c: isinstance(r.get('form_refs'), list) and bool(r['form_refs']) and all(isinstance(x, dict) and matches(r'FR\.\d{2,}', x.get('form_id')) for x in r['form_refs']))),
    ('R024', 'record', 'residual', each_residual(lambda r, c: isinstance(r.get('form_refs'), list) and all(isinstance(x, dict) and x.get('role') in ('primary', 'secondary', 'fallback', 'audit-cross-cut') for x in r['form_refs']))),
    ('R025', 'record', 'residual', each_residual(lambda r, c: residual_anchor_ok(r))),
    ('R026', 'record', 'residual', each_residual(lambda r, c: residual_scores(r) is not None)),
    ('R027', 'record', 'residual', each_residual(lambda r, c: in_range(r.get('recoverability'), 1, 5))),
    ('R028', 'record', 'residual', each_residual(lambda r, c: residual_rpn_ok(r))),
    ('R029', 'record', 'residual', each_residual(lambda r, c: residual_weighted_ok(r))),
    ('R030', 'record', 'residual', each_residual(lambda r, c: r.get('criticality_category') in BANDS)),
    ('R031', 'record', 'residual', each_residual(residual_flag_ok)),
    ('R032', 'record', 'residual', each_residual(lambda r, c: r.get('mitigation_status') in ('none', 'committed', 'partial', 'deferred'))),
    ('R033', 'record', 'residual', each_residual(lambda r, c: residual_controls_ok(r))),
    ('R034', 'record', 'residual', each_residual(lambda r, c: 'open_residual_risk' not in r or filled(r['open_residual_risk']))),
    ('R035', 'stage', 'residual', lambda c: ([] if c.residual.get('_schema') == RESIDUAL_SCHEMA else ['_schema']) + [f'_upstream_refs/{k}' for k in RESIDUAL_REFS if not (isinstance(c.residual.get('_upstream_refs'), dict) and isinstance(c.residual['_upstream_refs'].get(k), str))]),
    ('R036', 'stage', 'residual', stage_if(lambda c: matches(r'AV\.\d{2,}', c.residual.get('selected_architecture_id')), 'selected_architecture_id')),
    ('R037', 'stage', 'residual', stage_if(lambda c: is_int(c.residual.get('high_rpn_flag_threshold')) and c.residual['high_rpn_flag_threshold'] >= 1, 'high_rpn_flag_threshold')),
    ('R038', 'stage', 'residual', stage_if(lambda c: isinstance(c.residual.get('failure_modes'), list) and bool(c.residual['failure_modes']), 'failure_modes')),
    ('R039', 'stage', 'residual', residual_summary_off),
    ('R087', 'stage', None, lambda c: c.results['K3']['problems']),
    ('R088', 'record', None, each(lambda e, c: isinstance(e['raw'].get('failure_effects'), list) and bool(e['raw']['failure_effects']) and all(filled(x) for x in e['raw']['failure_effects']))),
    ('R089', 'record', None, each(lambda e, c: filled(e['raw'].get('potential_cause')))),
    ('R090', 'record', None, each(lambda e, c: e['raw'].get('mmmme') in tuple(SOURCES))),
    ('R092', 'stage', 'scales', severity_problems),
    ('R094', 'stage', 'scales', rpn_scale_problems),
    ('R095', 'record', None, block_scored),
    ('R096', 'stage', 'scales', detectability_problems),
    ('R097', 'record', None, each(lambda e, c: in_range(e['detectability'], 1, 5) and (e['stored_rpn'] is None or e['stored_rpn'] == e['rpn']))),
    ('R098', 'record', 'scales', each(lambda e, c: safe_band(c.scales, e['rpn']) != 'HIGH' or has_action(e))),
    ('R099', 'record', None, each(lambda e, c: not has_action(e) or placed((e['raw'].get('adjusted_severity'), e['raw'].get('adjusted_likelihood'))))),
    ('R100', 'record', None, each(lambda e, c: not has_action(e) or (isinstance(e['raw'].get('corrective_action_effort'), str) and EFFORT.search(e['raw']['corrective_action_effort']) is not None))),
    ('R101', 'stage', None, each(lambda e, c: all(placed(p) for p in chart_pairs(e)))),
    ('R102', 'stage', 'scales', each(lambda e, c: all(banded(c, p) for p in chart_pairs(e)))),
    ('R103', 'record', None, each(lambda e, c: filled(e['raw'].get('troubleshooting')))),
)


def residual_file(args):
    if not any(n.startswith(RESIDUAL_GLOB.split('*')[0].rstrip('-')) for n in args.docs):
        return None
    residual = SC.one_doc(args.docs, RESIDUAL_GLOB)
    if not isinstance(residual, dict):
        raise SC.BadInput(f'the {RESIDUAL_GLOB} file is not a JSON object')
    return residual


@dataclass(frozen=True)
class G1Inputs:
    spec: dict
    view: dict
    model: object
    args: object
    register: dict
    results: dict
    who: dict


def _g1_checker(needs, judge):
    def check(ctx):
        if needs and ctx.missing[needs]:
            raise NotRun(ctx.missing[needs])
        return judge(ctx)
    return check


G1_SPECS = tuple(
    RuleSpec(f'FMEA.{rid}', rule_class, f'FMEA.{rid}', _g1_checker(needs, judge))
    for rid, rule_class, needs, judge in sorted(G1_RULES, key=lambda r: r[0])
)


def g1_rules(report, inputs):
    residual = residual_file(inputs.args)
    rows = residual.get('failure_modes') if residual else None
    rows = rows if isinstance(rows, list) else []
    scales = inputs.model.scales if isinstance(inputs.model.scales, dict) else {}
    threshold = residual.get('high_rpn_flag_threshold') if residual else None
    ctx = types.SimpleNamespace(
        spec=inputs.spec, view=inputs.view, model=inputs.model, scales=scales,
        register=inputs.register, results=inputs.results, who=inputs.who, residual=residual or {},
        entries=register_entries(inputs.spec, inputs.view, inputs.model),
        threshold=threshold if in_range(threshold, 1, 10 ** 9) else 100,
        residual_rows=[(f'RES.{r["id"]}' if isinstance(r, dict) and filled(r.get('id')) else f'RES.#{i}', r if isinstance(r, dict) else {}) for i, r in enumerate(rows)],
        missing={'scales': None if inputs.args.scales else NO_SCALES, 'residual': None if residual is not None else NO_RESIDUAL},
    )
    run_rules(report, G1_SPECS, ctx)


class LoneModel:
    """A model with no upstream copy. apply judges one record body with it."""

    paths = rulings_text = None
    scales = types.MappingProxyType({})
    ffbd = types.MappingProxyType({'functions': ()})
    cells = flow_names = functions = externals = loops = groups = types.MappingProxyType({})

    def source(self, _row):
        return None

    def targets(self):
        return []

    def rulings(self):
        return None


def row_rule_problems(rid, body):
    view = checkable({'rows': [{**body, 'id': rid}], 'baseline': ''})
    out, who = [], {}
    results = {c['id']: c for c in run_checks(view, LoneModel(), (None, who))['checks']}
    for check in ('K6', 'K14', 'K15', 'K16'):
        if results[check]['status'] != 'PASS':
            out += [f'{rid}: FMEA.{check} fails. {problem}' for problem in results[check]['problems']]
    ctx = types.SimpleNamespace(entries=register_entries({'rows': [{**body, 'id': rid}]}, view, LoneModel()), scales={})
    for rule_id, _rule_class, _needs, judge in G1_RULES:
        if rule_id in APPLY_RULES and judge(ctx):
            out.append(f'{rid}: FMEA.{rule_id} fails (FMEA.{rule_id})')
    return out


def residual_problems(rid, body, jsonschema):
    element = SC.zod_view(read_file(RESIDUAL_SCHEMA_PATH, 'the residual schema', json.loads)['properties']['failure_modes']['items'])
    row = {**body, 'id': rid[len('RES.'):]}
    errors = sorted(jsonschema.Draft7Validator(element).iter_errors(row), key=lambda e: [str(p) for p in e.absolute_path])
    out = [f'{rid}: {"/".join(map(str, e.absolute_path)) or "body"}: {e.message}'[:300] for e in errors]
    if out:
        return out
    ctx = types.SimpleNamespace(residual_rows=[(rid, row)], threshold=None)
    return [f'{rid}: FMEA.{rule_id} fails (FMEA.{rule_id})' for rule_id, rule_class, needs, judge in G1_RULES if needs == 'residual' and rule_class == 'record' and judge(ctx)]


def review_problems(rid, body):
    out = []
    if body.get('kind') not in ('owner', 'independent'):
        out.append(f'{rid}: kind is not owner or independent')
    out += [f'{rid}: {k} is required and missing' for k in ('reviewer', 'date') if not filled(body.get(k))]
    ids = body.get('row_ids')
    if not (isinstance(ids, list) and ids and all(filled(i) for i in ids)):
        out.append(f'{rid}: row_ids must list the rows the review read')
    return out
