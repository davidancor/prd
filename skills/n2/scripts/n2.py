#!/usr/bin/env python3
"""Build a functional N² from the PRD handoff. No model calls or upstream edits."""

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import types

_HERE = Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(_HERE.parents[1] / 'change' / 'scripts')
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)

import stage_contract as SC  # noqa: E402
from n2_derive import (  # noqa: E402
    CHECKS, EQUALITY, INPUTS, SCHEMA, CheckBundle, Inputs, WalkSpec,
    audit_walk, check, derive, fid, has_cycle, index_inputs, indexed,
    path_problems, read, require, same, sources, write,
)
from n2_g1 import (  # noqa: E402
    MATRIX_COMMIT, MATRIX_SCHEMA, MATRIX_SOURCE, Ctx, NotRun, build_rules,
    run_g1_specs, sentence_count, short, text,
)
from n2_render import matrix_dsl, matrix_problems, render  # noqa: E402

__all__ = (
    'CHECKS', 'COMMIT', 'CheckBundle', 'Ctx', 'EQUALITY', 'ID_PATTERN', 'INPUTS',
    'Inputs', 'MATRIX_COMMIT', 'MATRIX_SCHEMA', 'MATRIX_SOURCE', 'NEEDS_EXPECTED',
    'NotRun', 'OLDER_KINDS', 'SCHEMA', 'SCHEMA_PATH', 'SPEC', 'UPSTREAM_FILES',
    'WalkSpec', 'audit_walk', 'build_rules', 'check', 'contract_apply', 'contract_check',
    'contract_draw', 'derive', 'fid', 'g1_rules', 'has_cycle', 'index_inputs', 'indexed',
    'main', 'matrix_dsl', 'matrix_problems', 'path_problems', 'read', 'render', 'require',
    'same', 'sources', 'write',
)

COMMIT = '1f8088524671d8ca2f049e28d72a332907cec4a3'
SCHEMA_PATH = 'skills/n2/references/n2-chart.schema.json'
ID_PATTERN = r'^(IF-\d+|IF\.\d{2,}|EXT-\d+|SUB\..+|SF-\d+|CL-\d+|PROJECT\.(interface_type|qfd_target_endpoints)|AXIS\.F\.\d+(\.\d+)*|EFF\.n2\..+)$'
UPSTREAM_FILES = types.MappingProxyType({
    'functions': ('decomposition', 'decomposition-functions-v1-*.json'),
    'flows': ('data-flows', 'data-flows-v1-*.json'),
    'ffbd': ('ffbd', 'ffbd-v1-*.json'),
    'decomposition': ('decomposition', 'decomposition-plane-v1-*.json'),
})
NEEDS_EXPECTED = ('K1', 'K2', 'K3', 'K4', 'K5', 'K6', 'K11', 'K16')
OLDER_KINDS = types.MappingProxyType({
    'IF-': 'interfaces', 'EXT-': 'external_interfaces', 'SUB.': 'subsystems', 'SF-': 'system_flows', 'CL-': 'control_loops',
})


@dataclass(frozen=True)
class OutcomeSpec:
    """Inputs for evaluating one legacy K-check under contract_check."""

    key: str
    unit: object
    bundle: CheckBundle
    blocked: str | None


def pointer(path):
    return '/' + '/'.join(str(p) for p in path)


def reason(error):
    return str(error) if isinstance(error, ValueError) else f'{type(error).__name__}: {error}'


def count(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def upstream_inputs(args):
    """The four inputs of the chart, read from the upstream copies. A hash is the sha256 of the copy file."""
    data, hashes, copies = {}, {}, {}
    for key in INPUTS:
        stage, pattern = UPSTREAM_FILES[key]
        path = args.upstream.get(stage)
        if not path:
            raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
        if stage not in copies:
            copies[stage] = SC.copy_docs(path)
        docs = copies[stage]
        data[key] = SC.one_doc(docs, pattern)
        if not isinstance(data[key], dict):
            raise SC.BadInput(f'the {stage} file {pattern} is not a JSON object')
        name = next(n for n, doc in docs.items() if doc is data[key])
        hashes[key] = SC.sha256_bytes(path if os.path.isfile(path) else os.path.join(path, name))
    return data, hashes


def element_diff(found, derived, field):
    """Compare a list of elements by ID and return (bad_ids, missing_pointers, other_pointers)."""
    if not isinstance(found, list) or not all(isinstance(x, dict) and isinstance(x.get('id'), str) for x in found):
        return [], [], [f'/{field}']
    want, seen, bad = {x['id']: x for x in derived}, set(), []
    for x in found:
        if x['id'] in seen or want.get(x['id']) != x:
            bad.append(x['id'])
        seen.add(x['id'])
    missing = [f'/{field}/{i}' for i in want if i not in seen]
    return list(dict.fromkeys(bad)), missing, [f'/{field}'] if not bad and not missing and found != derived else []


def pointers(field, found, derived):
    bad, missing, other = element_diff(found, derived, field)
    return [f'/{field}/{i}' for i in bad] + missing + other


def pin_diffs(chart, expected):
    out = []
    for field in dict(EQUALITY)['K5']:
        have, want = chart.get(field), expected[field]
        if have == want:
            continue
        keys = sorted(set(have) | set(want)) if isinstance(have, dict) and isinstance(want, dict) else []
        out += [f'/{field}/{k}' for k in keys if have.get(k) != want.get(k)] or [f'/{field}']
    return out


def _ev_k2_k3(key, bundle, _detail):
    field, rest = ('interfaces', 'rejected_record_matches') if key == 'K2' else ('external_interfaces', 'flow_ledger')
    bad, missing, other = element_diff(bundle.chart.get(field), bundle.expected[field], field)
    more = ([f'/{rest}'] if bundle.chart.get(rest) != bundle.expected[rest] else []) if key == 'K2' else pointers(rest, bundle.chart.get(rest), bundle.expected[rest])
    return bad, missing + other + more


def _ev_eq(key, bundle, _detail):
    field = dict(EQUALITY)[key][0]
    return [], pointers(field, bundle.chart.get(field), bundle.expected[field])


def _ev_k7(_key, bundle, detail):
    return [], (detail + pointers('system_flows', bundle.chart.get('system_flows'), bundle.expected['system_flows'])
                + pointers('control_loops', bundle.chart.get('control_loops'), bundle.expected['control_loops']))


def _ev_k9(_key, _bundle, detail):
    return [], (['/control_loops is empty and the spec gives no no_loops_reason'] if not detail['no_loops_reason'] else []) \
        + (['/control_loops is empty but the FFBD arrows hold a cycle'] if detail['ffbd_has_cycle'] else [])


def _ev_k10(_key, bundle, _detail):
    hand, plane = bundle.data['functions'], bundle.data['decomposition']
    return [], (['cut_approved is false in the decomposition handoff'] if not hand['cut_approved'] else []) \
        + ([f"plane_alignment_score {plane['plane_alignment_score']} is below 0.5"] if not plane['plane_alignment_score'] >= .5 else []) \
        + (['the decomposition plane is in_progress'] if plane['_phase_status'] == 'in_progress' else [])


def _ev_k11(_key, bundle, _detail):
    return [], [short(x) for x in bundle.chart['source_conflicts']] + (['/source_conflicts differs from the source derivation'] if bundle.chart['source_conflicts'] != bundle.expected['source_conflicts'] else [])


def _ev_k13(_key, bundle, _detail):
    return [], [short(x) for x in bundle.spec['open_points']] + (['/open_points differs from the spec'] if bundle.chart['open_points'] != bundle.spec['open_points'] else [])


def _ev_k16(_key, bundle, detail):
    return [], ([f'/{k}' for k in ('ready', 'status') if detail[k] not in ((None, False) if k == 'ready' else (None, 'provisional', 'data_checked'))]
                + [f'/{k}' for k in ('project_id', 'project_name') if detail[k] != bundle.expected[k]])


_EVIDENCE_DISPATCH = types.MappingProxyType({
    'K1': _ev_eq, 'K2': _ev_k2_k3, 'K3': _ev_k2_k3, 'K4': _ev_eq,
    'K5': lambda _k, b, _d: ([], pin_diffs(b.chart, b.expected)),
    'K6': _ev_eq, 'K7': _ev_k7,
    'K8': lambda _k, _b, _d: ([], ['/system_flows']),
    'K9': _ev_k9, 'K10': _ev_k10, 'K11': _ev_k11,
    'K12': lambda _k, _b, d: ([], list(d['candidate_only_cells'])),
    'K13': _ev_k13,
    'K14': lambda _k, _b, d: ([], [f'{k} {v}' for k, v in d.items() if v != 'PASS']),
    'K15': lambda _k, _b, d: ([], list(d['unresolved_source_placement'])),
    'K16': _ev_k16,
})


def evidence(key, bundle: CheckBundle, detail):
    """What a failed older check names. Returns (element_ids, other_evidence)."""
    return _EVIDENCE_DISPATCH[key](key, bundle, detail)


def outcome(spec: OutcomeSpec):
    """Run one older check alone. Return (ok, element IDs, other evidence, reason)."""
    try:
        if spec.bundle.expected is None and spec.key in NEEDS_EXPECTED:
            return False, [], [], f'not evaluated: {spec.blocked}'
        if spec.bundle.expected is None and spec.key == 'K7':
            problems = path_problems(spec.bundle.chart)
            if problems:
                return False, [], problems, None
            return False, [], [], f'not evaluated: system_flows and control_loops against the derived paths, {spec.blocked}'
        ok, detail = spec.unit(spec.bundle)
        return (True, [], [], None) if ok else (False, *evidence(spec.key, spec.bundle, detail), None)
    except Exception as error:
        return False, [], [short(f'check raised {type(error).__name__}: {error}')], None


def schema_rules(report, chart, jsonschema):
    ids, root = [], []
    for e in sorted(jsonschema.Draft7Validator(read(SCHEMA)).iter_errors(chart), key=lambda e: [str(p) for p in e.absolute_path]):
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] in ('interfaces', 'external_interfaces') and isinstance(path[1], int) and path[1] < len(chart[path[0]]):
            item = chart[path[0]][path[1]]
            ids.append(item['id'] if isinstance(item, dict) and isinstance(item.get('id'), str) else pointer(path[:2]))
        else:
            root.append(short(pointer(path) + ' ' + e.message))
    report.per_record('N2.S1', 'N2.S1', list(dict.fromkeys(ids)))
    report.rule('N2.S1.root', 'N2.S1.root', 'stage', root)


def g1_rules(report, chart, data):
    """Add the G-1 rules. A rule that raises on dirty data fails itself only. A rule whose input is absent is not_run."""
    ctx = Ctx(chart, data, SC.load_jsonschema())
    run_g1_specs(report, ctx, build_rules())


def _report_legacy_checks(report, bundle: CheckBundle, blocked):
    for key, _gap, unit in CHECKS:
        ok, ids, other, unjudged = outcome(OutcomeSpec(key, unit, bundle, blocked))
        if unjudged and key in ('K2', 'K3'):
            report.not_run(f'N2.{key}', f'N2.{key}', 'record', unjudged)
            report.not_run(f'N2.{key}.other', f'N2.{key}.other', 'stage', unjudged)
        elif unjudged:
            report.not_run(f'N2.{key}', f'N2.{key}', 'stage', unjudged)
        elif key in ('K2', 'K3'):
            report.per_record(f'N2.{key}', f'N2.{key}', ids)
            report.rule(f'N2.{key}.other', f'N2.{key}.other', 'stage', other if ok or ids or other else True)
        else:
            report.rule(f'N2.{key}', f'N2.{key}', 'stage', other if ok or other else True)


def _derive_expected(spec, data, hashes):
    try:
        require(spec.get('_schema') == 'prd.n2-spec.v1', 'Wrong spec schema')
        return derive({**spec, 'source_hashes': None}, data, hashes), None
    except Exception as error:
        return None, reason(error)


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    chart, spec = SC.one_doc(args.docs, 'n2-chart-*.json'), SC.one_doc(args.docs, 'n2-spec-*.json')
    if not isinstance(chart, dict) or not isinstance(spec, dict):
        raise SC.BadInput('the n2 chart and the n2 spec in the copy must be JSON objects')
    data, hashes = upstream_inputs(args)
    report.source(SCHEMA_PATH, COMMIT, SC.sha256_bytes(SCHEMA))
    report.source(MATRIX_SOURCE, MATRIX_COMMIT, SC.sha256_bytes(MATRIX_SCHEMA))
    schema_rules(report, chart, jsonschema)
    pins = spec.get('source_hashes')
    stale = ([f'/source_hashes/{k}' for k in sorted(set(pins) | set(hashes)) if pins.get(k) != hashes.get(k)]
             if isinstance(pins, dict) and pins else [] if not pins else ['/source_hashes'])
    expected, blocked = _derive_expected(spec, data, hashes)
    report.rule('N2.BLOCKED', 'N2.BLOCKED', 'stage', [short(blocked)] if blocked else [])
    report.rule('N2.BLOCKED.snapshot', 'N2.BLOCKED.snapshot', 'stage', stale)
    _report_legacy_checks(report, CheckBundle(chart, expected, spec, data), blocked)
    g1_rules(report, chart, data)


def _if_problems(rid, body):
    out = [f"{rid}: missing required field 'endpoints_count'"] if 'endpoints_count' not in body else []
    if 'endpoints_count' in body and not (count(body['endpoints_count']) and body['endpoints_count'] >= 0):
        out.append(f'{rid}: field endpoints_count: must be a number of 0 or more')
    if isinstance(body.get('name'), str) and (not text(body['name']) or len(body['name']) > 25):
        out.append(f'{rid}: field name: must be 1 to 25 characters, as R45 and R53 read it')
    if isinstance(body.get('from'), str) and body['from'] == body.get('to'):
        out.append(f'{rid}: field to: an interface cannot join a subsystem to itself')
    return out


def _path_record_problems(prefix, rid, body):
    out = [f"{rid}: missing required field 'path'"] if 'path' not in body else []
    path, closed = body.get('path'), prefix == 'CL-'
    if 'path' in body and (not isinstance(path, list) or not all(isinstance(n, str) for n in path)
                           or len(path) < (3 if closed else 2) or (closed and path[0] != path[-1])):
        out.append(f"{rid}: field path: must list {'3 or more subsystem IDs that end where they start' if closed else '2 or more subsystem IDs'}")
    return out


def record_rule_problems(prefix, rid, body):
    """What the record rules and stage rules read in a record of an older kind, beyond S1."""
    if prefix == 'IF-':
        return _if_problems(rid, body)
    if prefix == 'EXT-':
        return ([f"{rid}: missing required field '{f}'" for f in ('from', 'to') if f not in body]
                + [f'{rid}: field {k}: must not be blank' for k in ('from', 'to', 'data') if isinstance(body.get(k), str) and not text(body[k])])
    if prefix == 'SUB.':
        if isinstance(body.get('description'), str) and (not text(body['description']) or sentence_count(body['description']) > 2):
            return [f'{rid}: field description: must be one or two sentences, as R51 reads it']
        return []
    return _path_record_problems(prefix, rid, body)


def project_problems(rid, body):
    if 'value' not in body:
        return [f"{rid}: missing required field 'value'"]
    value = body['value']
    if rid == 'PROJECT.interface_type':
        return [] if value in ('operational', 'design') else [f"{rid}: field value: must be operational or design"]
    return [] if count(value) and value > 0 else [f'{rid}: field value: must be a number above 0, as R44 reads it']


def _record_schema_and_extra(record, schemas):
    rid, body = record['id'], record['body']
    root, props, row = schemas
    prefix = next((p for p in OLDER_KINDS if rid.startswith(p)), None)
    if rid.startswith('IF.'):
        return row, {**body, 'id': rid}, []
    if prefix:
        schema = {**props[OLDER_KINDS[prefix]]['items'], 'definitions': root['definitions']}
        return schema, {**body, 'id': rid[len(prefix):] if prefix == 'SUB.' else rid}, record_rule_problems(prefix, rid, body)
    return None, None, None


def _validate_apply_record(record, schemas, jsonschema):
    rid, body = record.get('id'), record.get('body')
    if not isinstance(rid, str) or record.get('action', 'add') == 'retire' or not isinstance(body, dict):
        return []
    if rid.startswith('PROJECT.'):
        return project_problems(rid, body)
    if rid.startswith('AXIS.'):
        return [f'{rid}: an axis entry can be added or retired, not revised'] if record.get('action', 'add') != 'add' else []
    schema, element, extra = _record_schema_and_extra(record, schemas)
    if schema is None:
        return []
    found = [
        (f"{rid}: missing required field '{m.group(1)}'" if (m := re.match(r"'(.+)' is a required property$", e.message))
         else short(f"{rid}: field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message}", 400))
        for e in sorted(jsonschema.Draft7Validator(schema).iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path])
    ]
    return found + [x for x in extra if x not in found]


def contract_apply(records, args):
    problems = SC.record_shape_problems(records, ID_PATTERN)
    jsonschema = SC.load_jsonschema()
    root = read(SCHEMA)
    schemas = (root, root['definitions']['n2_chart.v1']['properties'], {**SC.zod_view(read(MATRIX_SCHEMA)['properties']['rows']['items'])})
    for r in records:
        if isinstance(r, dict):
            problems.extend(_validate_apply_record(r, schemas, jsonschema))
    return problems


def contract_draw(args):
    chart = SC.one_doc(args.docs, 'n2-chart-*.json')
    if not isinstance(chart, dict):
        raise SC.BadInput('the n2 chart in the copy must be a JSON object')
    try:
        dsl, _ = matrix_dsl(chart)
    except Exception as error:
        raise SC.BadInput(f'the chart cannot be drawn: {type(error).__name__}: {error}')
    scene = SC.scene_from_ofk([('N² matrix', dsl)], 'N² ' + str(chart.get('project_name', '')))
    problems = matrix_problems(scene, len(chart['subsystems']))
    if problems:
        raise SC.BadInput('the drawing is not the N by N matrix: ' + '; '.join(problems))
    return scene


def _build_cli_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init')
    for k in INPUTS:
        init.add_argument('--' + k, required=True)
    init.add_argument('--project-id', required=True)
    init.add_argument('--out', type=Path, required=True)
    for name in ('build', 'check'):
        sub = commands.add_parser(name)
        sub.add_argument('--spec', type=Path, required=True)
        sub.add_argument('--out' if name == 'build' else '--chart', type=Path, required=True)
    return parser


def _run_init(args):
    require(not args.out.exists(), 'Refusing to overwrite spec')
    spec = {'_schema': 'prd.n2-spec.v1', 'project_id': args.project_id,
            'inputs': {k: str(Path(getattr(args, k)).resolve()) for k in INPUTS},
            'system_flows': [], 'control_loops': [], 'no_loops_reason': None, 'open_points': []}
    data, hashes = sources(spec, args.out.parent)
    spec['source_hashes'] = hashes
    derive(spec, data, hashes)
    write(args.out, spec)
    print(args.out)
    return 0


def _write_build_out(args, spec, artifacts):
    chart, report = artifacts
    require(not args.out.exists(), 'Refusing to overwrite output folder')
    chart['status'] = 'data_checked' if report['verdict'] == 'PASS' else 'provisional'
    chart['ready'] = False
    spec['inputs'] = {k: str((args.spec.parent / p).resolve()) for k, p in spec['inputs'].items()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as staged:
        os.chmod(staged, 0o755)
        write(Path(staged) / 'n2-chart-v1.json', chart)
        write(Path(staged) / 'check-report.json', report)
        write(Path(staged) / 'n2-spec.json', spec)
        render(chart, Path(staged))
        shutil.copytree(staged, args.out)


def _run_build_or_check(args):
    spec = read(args.spec)
    require(spec['_schema'] == 'prd.n2-spec.v1', 'Wrong spec schema')
    data, hashes = sources(spec, args.spec.parent)
    expected = derive(spec, data, hashes)
    chart = read(args.chart) if args.command == 'check' else expected
    report = check(CheckBundle(chart, expected, spec, data))
    if args.command == 'build':
        _write_build_out(args, spec, (chart, report))
    print(json.dumps(report, indent=2))
    return 0 if report['verdict'] == 'PASS' else 1


def main(argv=None):
    args = _build_cli_parser().parse_args(argv)
    try:
        return _run_init(args) if args.command == 'init' else _run_build_or_check(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(json.dumps({'verdict': 'BLOCKED', 'reason': str(error)}))
        return 2


SPEC = SC.StageSpec(
    stage='n2',
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=main,
    schema_files=(str(SCHEMA), str(MATRIX_SCHEMA)),
)


if __name__ == '__main__':
    raise SystemExit(SC.run(SPEC, sys.argv[1:]))
