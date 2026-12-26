"""Build and check a failure mode register from an N² chart and an FFBD.

Commands: init, build, check, add, review, triage. Verdicts: PASS (exit 0), ISSUES (1), BLOCKED (2).
The agent writes the rows in the spec. This script derives targets, counts, sources and every check.

The stage contract adds apply, draw and check --copy. See ../../change/references/stage-contract.md.
"""
import argparse
import collections
import copy
import json
import os
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'change' / 'scripts'))
sys.path.insert(0, str(HERE))
import stage_contract as SC  # noqa: E402
from fmea_model import (  # noqa: E402, F401
    BASES, CONTROLLABILITY, LIMITS, PROSE, REGISTER_KINDS, SCORES, SKILL, SOURCES, SPEC_SCHEMA,
    Blocked, Model, active, band, digest, empty_row, exchanges, group_of, in_range, is_int,
    is_rated, is_scored, load, register_checks, register_row, register_rows, rel_path, rpn_off,
    run_checks, share_problems, stamp, text_of, to_register,
)
from fmea_render import (  # noqa: E402, F401
    HEADERS, STOPLIGHT, BuildBundle, render_checklist, render_frames, render_page, render_xlsx, sheet_rows,
)
from fmea_g1 import (  # noqa: E402, F401
    APPLY_RULES, BANDS, G1_RULES, NO_RESIDUAL, NO_SCALES, RESIDUAL_GLOB, RESIDUAL_REFS,
    RESIDUAL_SCHEMA, RESIDUAL_SCHEMA_PATH, G1Inputs, LoneModel, checkable, filled, g1_rules,
    read_file, register_entries, residual_file, residual_problems, review_problems, row_rule_problems,
)

TEMPLATE = SKILL / 'references' / 'FMEA-template.xlsx'
C1V_COMMIT = 'cfa37cd79d778854d2f3af6edaef6958569cffed'
SCHEMA_PATH = SKILL / 'references' / 'fmea-early.schema.json'
SCHEMA_NAME = 'skills/fmea/references/fmea-early.schema.json'
SCHEMA_FILES = (str(SCHEMA_PATH), str(RESIDUAL_SCHEMA_PATH))
UPSTREAM = (('n2', 'n2', 'n2-chart-*.json'), ('ffbd', 'ffbd', 'ffbd-v1-*.json'), ('flows', 'data-flows', 'data-flows-v1-*.json'))
RECORD_ID = r'^(FM\.\d+|RES\.FM\.\d+|REV\.\d+|EFF\.fmea\.CR-\d+)$'
DERIVED = ('rpn', 'criticality_category')
RECORD_CHECKS = ('K2', 'K5', 'K6', 'K8', 'K10', 'K14', 'K15', 'K16')
STAGE_CHECKS = ('K3', 'K4', 'K7', 'K9', 'K11')
EVIDENCE_FIELDS = (
    'local_effect', 'detection_method', 'cause_source', *BASES,
    'adjusted_severity', 'adjusted_likelihood', 'adjusted_basis',
    'corrective_action_effort', 'owner_review', 'history', 'previous_ref', 'retired_reason',
)


def _import_register_rows(spec, model, from_register):
    register = load(from_register)
    by_flow = {e.get('source_flow_id'): e['id'] for e in model.externals.values()}
    for old in register['failure_modes']:
        kind, ref = old['target_ref']['kind'], old['target_ref']['ref']
        if kind == 'data_flow':
            kind, ref = 'external', by_flow.get(ref, ref)
        row = empty_row(0, (kind, ref))
        if kind == 'interface' and ref in model.cells and len(exchanges(model.cells[ref])) == 1:
            row['exchanges'] = exchanges(model.cells[ref])
        row.update({
            'id': old['id'], 'failure_mode': old['failure_mode'], 'potential_cause': old['potential_cause'],
            'potential_effect': old['potential_effect'], 'candidate_mitigation': old.get('candidate_mitigation', []),
            **{k: old.get(k) for k in SCORES}, 'imported_from': str(Path(from_register).name),
        })
        spec['rows'].append(row)


def _init_summary(args, spec, model):
    report = run_checks(spec, model)
    return {
        'spec': str(Path(args.out)), 'rows': len(spec['rows']), 'targets': len(model.targets()),
        'to_fill': sum(not r['failure_mode'] or not is_rated(r) for r in spec['rows']),
        'targets_by_kind': dict(collections.Counter(k for k, _, _ in model.targets())),
        'baseline_stated': bool(spec['baseline']),
        'uncovered': report['uncovered'] if args.from_register else 'every target, the rows are empty',
        'rows_needing_exchanges': [
            {'id': r['id'], 'cell': r['target']['ref'], 'failure_mode': r['failure_mode'], 'pick_from': exchanges(model.cells[r['target']['ref']])}
            for r in spec['rows'] if r['target']['kind'] == 'interface' and r['target']['ref'] in model.cells and not r['exchanges']
        ],
        'rows_missing_text_or_basis': sum(any(not str(r.get(k, '')).strip() for k in (*PROSE, *BASES)) for r in spec['rows']),
    }


def cmd_init(args):
    out = Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. init never overwrites a spec.')
    spec = {
        '_schema': SPEC_SCHEMA, 'project_id': args.project_id, 'system_name': '',
        'inputs': {'n2': rel_path(args.n2, out), 'ffbd': rel_path(args.ffbd, out), 'flows': rel_path(args.flows, out), 'scales': rel_path(args.scales, out)},
        'rulings_file': rel_path(args.rulings, out) if args.rulings else None, 'baseline': '', 'rows': [], 'gaps': [], 'reviews': [],
    }
    model = Model(spec, out)
    spec['system_name'] = model.n2.get('project_name') or model.ffbd.get('system_name', '')
    spec['baseline'] = model.scales.get('baseline', '')
    spec['source_hashes'] = model.hashes()
    if args.from_register:
        _import_register_rows(spec, model, args.from_register)
    else:
        for number, (kind, ref, exchange) in enumerate(model.targets(), 1):
            spec['rows'].append(empty_row(number, (kind, ref), exchange))
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(_init_summary(args, spec, model), indent=2, ensure_ascii=False))
    return 0


def _collect_evidence(spec, model):
    evidence = {}
    for row in spec['rows']:
        source = model.source(row)
        if source is None:
            raise Blocked(f'{row["id"]} targets {row["target"]}, which is not in the pinned inputs.')
        evidence[row['id']] = {
            'target': row['target'], 'exchanges': row.get('exchanges'), 'source': source, 'status': row.get('status', 'active'),
            **{k: row.get(k) for k in EVIDENCE_FIELDS if row.get(k) not in (None, '', [])},
        }
    return evidence


def _write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def _write_build_outputs(work, out, bundle_report):
    bundle, report = bundle_report
    spec, model, register, evidence = bundle.spec, bundle.model, bundle.register, bundle.evidence
    frozen = copy.deepcopy(spec)
    frozen['inputs'] = {k: str(p) for k, p in model.paths.items()}
    if spec.get('rulings_file'):
        frozen['rulings_file'] = str((model.root / spec['rulings_file']).resolve())
    _write_json(work / 'fmea-spec.json', frozen)
    _write_json(work / 'fmea-early-v1.json', register)
    _write_json(work / 'fmea-evidence.json', {'baseline': spec['baseline'], 'source_hashes': spec['source_hashes'], 'gaps': spec.get('gaps', []), 'reviews': spec.get('reviews', []), 'rows': evidence})
    _write_json(work / 'check-report.json', report)
    xlsx = render_xlsx(bundle, work / 'fmea.xlsx', TEMPLATE)
    (work / 'fmea.html').write_text(render_page(bundle, report, 'with_xlsx' if xlsx else 'no_xlsx'), encoding='utf-8')
    if any(r.get('status') == 'checklist' for r in spec['rows']):
        (work / 'build-checklist.html').write_text(render_checklist(spec, model, evidence), encoding='utf-8')
    frames = render_frames(bundle)
    for idx, frame in enumerate(frames, 1):
        frame['path'] = str((out / f'fmea-{idx}.ofk').resolve())
        (work / f'fmea-{idx}.ofk').write_text(frame['dsl'] + '\n', encoding='utf-8')
    _write_json(work / 'fmea-draw.json', frames)


def _stage_and_commit(out, bundle, report):
    work = out.parent / f'.{out.name}.staging'
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    try:
        _write_build_outputs(work, out, (bundle, report))
        work.rename(out)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def cmd_build(args):
    spec, out = load(args.spec), Path(args.out)
    if spec.get('_schema') != SPEC_SCHEMA:
        raise Blocked(f'{args.spec} is not a {SPEC_SCHEMA} file. Seed one with init.')
    if out.exists():
        raise Blocked(f'{out} exists. Build into a new stamped folder.')
    model = Model(spec, args.spec)
    evidence = _collect_evidence(spec, model)
    register = to_register(spec, model, evidence)
    if not register['failure_modes']:
        raise Blocked('No rated active row. Fill the spec rows first.')
    report = run_checks(spec, model, (register, None))
    _stage_and_commit(out, BuildBundle(spec, model, register, evidence), report)
    print(json.dumps({'verdict': report['verdict'], 'out': str(out.resolve()), 'counts': report['counts'], 'not_passing': [{k: c[k] for k in ('id', 'status', 'problems')} for c in report['checks'] if c['status'] != 'PASS']}, indent=2, ensure_ascii=False))
    return 0 if report['verdict'] == 'PASS' else 1


def cmd_check(args):
    spec = load(args.spec)
    model = Model(spec, args.spec)
    register = load(args.register) if args.register else None
    report = run_checks(spec, model, (register, None))
    if register is not None:
        want = {r['id'] for r in active(spec) if is_rated(r)}
        have = {r['id'] for r in register_rows(register)}
        if want != have:
            report['checks'].append({'id': 'K13', 'check': 'The register holds exactly the rated active rows of the spec', 'status': 'FAIL', 'problems': [f'only in spec: {sorted(want - have)}', f'only in register: {sorted(have - want)}']})
            report['verdict'] = 'ISSUES'
    print(json.dumps({'verdict': report['verdict'], 'counts': report['counts'], 'no_credible_failure': report['no_credible_failure'], 'not_passing': [{k: c[k] for k in ('id', 'status', 'problems')} for c in report['checks'] if c['status'] != 'PASS']}, indent=2, ensure_ascii=False))
    return 0 if report['verdict'] == 'PASS' else 1


def _migrate_rows(spec, old, new):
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
                    orphaned.append({'id': row['id'], 'cell': by_pair[pair], 'exchanges_gone': dropped, 'do': "Re-read the cell and reset this row's exchanges."})
        elif new.source(row) is None:
            orphaned.append({'id': row['id'], 'was': ref, 'do': 'This target is not in the newer inputs. Retire it with a reason.'})
    return moved, orphaned


def _repoint_spec(old_spec, old, args):
    out, spec = Path(args.out), copy.deepcopy(old_spec)
    spec['inputs'] = {k: rel_path(old.paths[k], out) for k in old.paths}
    spec['inputs']['n2'] = rel_path(args.n2, out)
    if args.ffbd:
        spec['inputs']['ffbd'] = rel_path(args.ffbd, out)
    if old_spec.get('rulings_file'):
        spec['rulings_file'] = rel_path(old.root / old_spec['rulings_file'], out)
    return spec


def cmd_add(args):
    """Move a spec onto a newer N² and FFBD. Rows follow their group pair, never their cell number."""
    old_spec, out = load(args.spec), Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. add never overwrites a spec.')
    old = Model(old_spec, args.spec)
    spec = _repoint_spec(old_spec, old, args)
    new = Model(spec, out)
    moved, orphaned = _migrate_rows(spec, old, new)
    spec['source_hashes'] = new.hashes()
    report = run_checks(spec, new)
    number, slots = max(int(r['id'].split('.')[1]) for r in spec['rows']), []
    for target in report['uncovered']:
        number += 1
        spec['rows'].append(empty_row(number, (target['kind'], target['ref']), target['exchange']))
        slots.append({'id': f'FM.{number:02}', **target})
    _write_json(out, spec)
    print(json.dumps({'spec': str(out), 'rows_moved_to_a_new_cell_number': moved, 'rows_needing_judgment': orphaned, 'empty_rows_added_for_uncovered_targets': slots, 'next': 'Fill each empty row, settle each row needing judgment, then build.'}, indent=2, ensure_ascii=False))
    return 0


def _apply_review_change(change, by_id, review):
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
    for current, adjusted in (('severity', 'adjusted_severity'), ('likelihood', 'adjusted_likelihood')):
        if current in change.get('set', {}) and is_int(row.get(current)) and is_int(row.get(adjusted)) and row[adjusted] > row[current]:
            row.setdefault('history', []).append({'date': review['date'], 'kind': review['kind'], 'reviewer': review['reviewer'], 'field': adjusted, 'before': row[adjusted], 'after': row[current], 'note': f'Lowered with {current}, because a corrective action cannot raise the risk.'})
            row[adjusted] = row[current]
    return change['id']


def cmd_review(args):
    spec, review, out = load(args.spec), load(args.review), Path(args.out)
    if out.exists():
        raise Blocked(f'{out} exists. review never overwrites a spec.')
    for key in ('kind', 'reviewer', 'date'):
        if not review.get(key):
            raise Blocked(f'The review file needs "{key}".')
    if review['kind'] not in ('owner', 'independent'):
        raise Blocked('review.kind is "owner" or "independent".')
    if args.rulings:
        spec['rulings_file'] = rel_path(args.rulings, out)
    by_id = {r['id']: r for r in spec['rows']}
    touched = [_apply_review_change(change, by_id, review) for change in review.get('changes', [])]
    spec.setdefault('reviews', []).append({'kind': review['kind'], 'reviewer': review['reviewer'], 'date': review['date'], 'row_ids': review.get('row_ids', touched), 'changed': touched, 'summary': review.get('summary', '')})
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'spec': str(out), 'kind': review['kind'], 'rows_changed': touched, 'rows_read': len(review.get('row_ids', touched))}, indent=2))
    return 0


def cmd_triage(args):
    spec, out = load(args.spec), Path(args.out)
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
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    kept = collections.Counter(r['cause_source'] for r in active(spec))
    print(json.dumps({'spec': str(out), 'moved_to_build_checklist': len(moved), 'kept_on_fmea': dict(kept), 'severity_4_items_now_on_the_checklist': sum(1 for r in spec['rows'] if r.get('status') == 'checklist' and r.get('severity') == 4)}, indent=2))
    return 0


def need_jsonschema():
    try:
        import jsonschema
    except Exception as error:
        raise SC.BadInput(f'the jsonschema module is missing ({type(error).__name__})') from error
    return jsonschema


def upstream_files(args):
    found = {}
    for key, stage, pattern in UPSTREAM:
        if stage not in args.upstream:
            raise SC.BadInput(f'fmea needs --upstream {stage}=<copy>')
        docs = SC.copy_docs(args.upstream[stage])
        try:
            name, doc = SC.one_file(docs, pattern)
        except SC.BadInput as error:
            raise SC.BadInput(f'the {stage} copy: {error}') from error
        found[key] = (name, doc, args.upstream[stage])
    return found


def contract_model(args, spec, files):
    scales = read_file(args.scales, 'the scales file', json.loads) if args.scales else None
    rulings = read_file(args.rulings, 'the rulings file', str) if getattr(args, 'rulings', None) else None
    try:
        docs = (files['n2'][1], files['ffbd'][1], files['flows'][1], {k: v[0] for k, v in files.items()})
        return Model.from_docs(spec, docs, (scales, rulings))
    except Blocked as error:
        raise SC.BadInput(str(error)) from error
    except (KeyError, TypeError, AttributeError) as error:
        raise SC.BadInput(f'an upstream copy has the wrong shape: {type(error).__name__} {error}') from error


def pin_current(pin, folder, name):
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
    pins = spec.get('source_hashes') if isinstance(spec.get('source_hashes'), dict) else {}
    stale = [key for key, (name, _, folder) in files.items() if not pin_current(pins.get(key), folder, name)]
    if scales_path and pins.get('scales') != SC.sha256_bytes(scales_path):
        stale.append('scales')
    return stale


def contract_register(spec, model, files):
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
    register = {
        '_schema': 'module-8.fmea-early.v1', '_output_path': 'fmea-early-v1.json',
        '_upstream_refs': {'ffbd': files['ffbd'][0], 'n2_matrix': files['n2'][0], 'data_flows': files['flows'][0], 'rating_scales': 'rating-scales.json'},
        'produced_at': stamp(), 'produced_by': 'prd:fmea', 'system_name': text_of(spec.get('system_name')),
        'rating_scales_version': str(model.scales.get('version', 'unversioned')), 'failure_modes': held,
    }
    return register, evidence, unheld


def schema_ids(jsonschema, register):
    validator = jsonschema.Draft7Validator(read_file(SCHEMA_PATH, 'the schema', json.loads))
    ids, root = [], []
    for error in sorted(validator.iter_errors(register), key=lambda e: [str(p) for p in e.absolute_path]):
        path = list(error.absolute_path)
        if len(path) >= 2 and path[0] == 'failure_modes' and isinstance(path[1], int):
            ids.append(register['failure_modes'][path[1]]['id'])
        else:
            root.append(f'/{"/".join(map(str, path))}: {error.message}'[:200])
    return list(dict.fromkeys(ids)), list(dict.fromkeys(root))


def _report_k_rules(report, results, who):
    for check in ('K2', 'K3', 'K4', 'K5', 'K6', 'K7', 'K8', 'K9', 'K10', 'K11'):
        if check == 'K10' and who['K10.unverified']:
            reason = f'--rulings is not given, so the owner words of {len(who["K10.unverified"])} rows are not checked against the rulings file: ' + ', '.join(who['K10.unverified'][:10])
            report.not_run('FMEA.K10', 'FMEA.K10', 'record', reason + (f'. Rows already failing: {", ".join(who["K10"][:10])}' if who['K10'] else ''))
        elif check in RECORD_CHECKS:
            report.per_record(f'FMEA.{check}', f'FMEA.{check}', who[check])
        else:
            report.rule(f'FMEA.{check}', f'FMEA.{check}', 'stage', results[check]['problems'])


def _report_register_rules(report, args_state, jsonschema):
    args, view, model, register, unheld, who = args_state
    if args.scales:
        report.per_record('FMEA.K12', 'FMEA.K12', rpn_off(register, model.scales))
    else:
        report.not_run('FMEA.K12', 'FMEA.K12', 'record', '--scales is not given, so the register has no criticality bands to check')
    report.per_record('FMEA.K13', 'FMEA.K13', list(unheld))
    for check in ('K14', 'K15', 'K16'):
        report.per_record(f'FMEA.{check}', f'FMEA.{check}', who[check])
    report.per_record('FMEA.K6B', 'FMEA.K6B', [r['id'] for r in active(view) if is_rated(r) and any(len(str(r.get(k, '')).split()) < 6 for k in BASES)])
    if args.scales:
        ids, root = schema_ids(jsonschema, register)
        report.per_record('FMEA.S1', 'FMEA.S1', ids)
        report.rule('FMEA.S1.root', 'FMEA.S1.root', 'stage', root)
    else:
        report.not_run('FMEA.S1', 'FMEA.S1', 'record', '--scales is not given, so the register has no criticality bands to validate')
        report.not_run('FMEA.S1.root', 'FMEA.S1.root', 'stage', '--scales is not given, so the register has no criticality bands to validate')


def check_copy(args, report):
    jsonschema = need_jsonschema()
    spec = SC.one_doc(args.docs, 'fmea-spec-*.json')
    if not isinstance(spec, dict):
        raise SC.BadInput('the spec is not an object')
    view, files = checkable(spec), upstream_files(args)
    model, who = contract_model(args, view, files), {}
    results = {c['id']: c for c in run_checks(view, model, (None, who))['checks']}
    report.source(SCHEMA_NAME, C1V_COMMIT, SC.sha256_bytes(SCHEMA_PATH))
    report.rule('FMEA.PINS', 'FMEA.PINS', 'stage', stale_pins(spec, files, args.scales))
    _report_k_rules(report, results, who)
    register, _, unheld = contract_register(view, model, files)
    _report_register_rules(report, (args, view, model, register, unheld, who), jsonschema)
    g1_rules(report, G1Inputs(spec, view, model, args, register, results, who))


def contract_check(args, report):
    try:
        check_copy(args, report)
    except Blocked as error:
        raise SC.BadInput(str(error)) from error
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise SC.BadInput(f'a file of the copy has a shape this check cannot read: {type(error).__name__} {error}') from error


def body_problems(rid, body, spec_validator):
    wanted, validator = spec_validator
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


def contract_apply(records, _args):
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
            found = body_problems(rid, record['body'], (wanted, validator))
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
        frames = render_frames(BuildBundle(view, model, register, evidence))
    except (KeyError, TypeError, AttributeError) as error:
        raise SC.BadInput(f'a row cannot be drawn: {type(error).__name__} {error}') from error
    pages = [(f'{f["title"]} {model.groups.get(f["title"], "Feedback loops")}', f['dsl']) for f in frames]
    return SC.scene_from_ofk(pages, f'FMEA {view.get("system_name", "")}'.strip())


def _build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('init', help='Pin the inputs and write a spec with one empty row per target.')
    for name in ('n2', 'ffbd', 'flows', 'scales', 'project-id', 'out'):
        p.add_argument('--' + name, required=True)
    p.add_argument('--rulings', help="The file that holds the owner's rulings, verbatim.")
    p.add_argument('--from-register', help='An existing fmea-early.v1 file to import rows from.')
    p.set_defaults(run=cmd_init)
    p = sub.add_parser('build', help='Write the register, evidence, page, frames and check report into a new folder.')
    p.add_argument('--spec', required=True), p.add_argument('--out', required=True), p.set_defaults(run=cmd_build)
    p = sub.add_parser('check', help='Run the checks on a spec, and on a built register when given.')
    p.add_argument('--spec', required=True), p.add_argument('--register'), p.set_defaults(run=cmd_check)
    p = sub.add_parser('add', help='Move a spec onto a newer N² and list what needs rows.')
    p.add_argument('--spec', required=True), p.add_argument('--n2', required=True), p.add_argument('--ffbd'), p.add_argument('--out', required=True), p.set_defaults(run=cmd_add)
    p = sub.add_parser('review', help='Apply an owner or independent review file.')
    p.add_argument('--spec', required=True), p.add_argument('--review', required=True), p.add_argument('--rulings'), p.add_argument('--out', required=True), p.set_defaults(run=cmd_review)
    p = sub.add_parser('triage', help='Move rows whose cause is our own code onto the build checklist.')
    p.add_argument('--spec', required=True), p.add_argument('--words', required=True), p.add_argument('--date', required=True), p.add_argument('--out', required=True), p.set_defaults(run=cmd_triage)
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)
    try:
        return args.run(args)
    except Blocked as error:
        print(json.dumps({'verdict': 'BLOCKED', 'reason': str(error)}, indent=2))
        return 2


SPEC = SC.StageSpec(
    stage='fmea',
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=main,
    check_flags=(('--scales', {'default': None}), ('--rulings', {'default': None})),
    draw_flags=(('--scales', {'default': None}),),
    schema_files=SCHEMA_FILES,
)


if __name__ == '__main__':
    sys.exit(SC.run(SPEC, sys.argv[1:]))
