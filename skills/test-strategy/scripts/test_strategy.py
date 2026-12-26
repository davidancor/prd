#!/usr/bin/env python3
"""prd:test-strategy, the owning script of the test-strategy stage. Python 3 standard library and jsonschema.

  test_strategy.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>... [--tooling <file>] [--markdown <file>]
  test_strategy.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  test_strategy.py build --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]

draw is not built. The rules are in ../references/checks.md. Exit codes: 0 pass, 1 fail, 2 bad input.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from tstrategy_support import (  # noqa: E402
    AUTHORED,
    Absent,
    Ctx,
    ID_KEYS,
    ID_PATTERN,
    INPUT_NAMES,
    KINDS,
    LISTS,
    OPTIONAL,
    REQUIRED,
    SC,
    SCHEMA_PATH,
    SECONDS,
    SOURCE_NAME,
    STAGE,
    STAMP,
    blank,
    budget_of,
    budget_text,
    cite_text,
    cites_of,
    enforces_of,
    is_number,
    markdown,
    markdown_problems,
    pointer_hits,
    schema,
    short,
    source_number,
)


def schema_problems(doc, jsonschema):
    """(record ID or JSON pointer, message) for each schema error."""
    out, list_keys = [], dict(LISTS)
    errors = sorted(
        jsonschema.Draft7Validator(schema()).iter_errors(doc),
        key=lambda e: [str(p) for p in e.absolute_path],
    )
    for e in errors:
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] in list_keys and isinstance(path[1], int):
            element = doc[path[0]][path[1]]
            rid = element.get('id') if isinstance(element, dict) else None
            name = rid if isinstance(rid, str) and rid else f'/{path[0]}/{path[1]}'
            field = '/'.join(str(p) for p in path[2:]) or '(record)'
            out.append((name, f'field {field}: {short(e.message)}'))
        else:
            out.append(('/' + '/'.join(str(p) for p in path), short(e.message)))
    return out


def rule_s1(ctx, report, jsonschema):
    failing = []
    for name, message in schema_problems(ctx.doc, jsonschema):
        ctx.note('TS.S1', name, message)
        failing.append(name)
    report.per_record('TS.S1', 'TS.S1', list(dict.fromkeys(failing)))


def _pointer_problem(stage, docs, cite):
    pointer, cid = cite.get('pointer'), cite.get('id')
    hits = pointer_hits(docs, pointer)
    if not hits:
        return f'{stage} holds nothing at {pointer}'
    last = pointer.rsplit('/', 1)[-1].replace('~1', '/').replace('~0', '~')
    keys = ID_KEYS.get(stage, ('id',))
    matched = any(
        (isinstance(h, dict) and any(str(h.get(k)) == str(cid) for k in keys)) or last == str(cid)
        for h in hits
    )
    return f'{stage} {pointer} is not {cid}' if cid is not None and not matched else None


def _input_cite_problem(cite, ctx):
    name = cite['input']
    if name not in INPUT_NAMES:
        return f'{name} is not a project input of this stage'
    rows = ctx.inputs.get(name)
    if rows is None:
        return Absent(name)
    return None if str(cite.get('id')) in {str(r.get('id')) for r in rows} else f"{name} has no row {cite.get('id')}"


def _stage_cite_problem(stage, cite, ctx):
    docs = ctx.ups[stage]
    if docs is None:
        return Absent(stage)
    if cite.get('pointer'):
        problem = _pointer_problem(stage, docs, cite)
        if problem or stage != 'use-cases' or cite.get('id') is None:
            return problem
    cid = cite.get('id')
    if stage == 'use-cases':
        return None if ctx.has_base_uc(cid) else f'{stage} has no record {cid}'
    return None if str(cid) in ctx.ids(stage) else f'{stage} has no record {cid}'


def cite_problem(cite, ctx):
    """None when a cite resolves. An Absent when its copy or input was not given. Otherwise the reason."""
    if 'level' in cite:
        return None if cite['level'] in ctx.levels else f"the file holds no level {cite['level']}"
    if 'input' in cite:
        return _input_cite_problem(cite, ctx)
    stage = cite.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    return _stage_cite_problem(stage, cite, ctx)


def value_entries(kind, e):
    return [budget_of(e)] if kind == 'gate' and budget_of(e) else []


def _record_absent(absent, key, rid):
    bucket = absent.setdefault(key, [])
    if rid not in bucket:
        bucket.append(rid)


def _check_r1_record(rec, ctx):
    kind, rid, e = rec
    bad, missing = False, []
    for cite in cites_of(e) + enforces_of(e):
        problem = cite_problem(cite, ctx)
        if isinstance(problem, Absent):
            missing.append(str(problem))
        elif problem:
            ctx.note('TS.R1', rid, problem)
            bad = True
    for v in value_entries(kind, e):
        if v.get('stage') in OPTIONAL and ctx.ups[v['stage']] is None:
            missing.append(v['stage'])
    return bad, missing


def rule_r1(ctx, report):
    failing, absent = [], {}
    for rec in ctx.recs:
        bad, missing = _check_r1_record(rec, ctx)
        for key in missing:
            _record_absent(absent, key, rec[1])
        if bad:
            failing.append(rec[1])
    report.per_record('TS.R1', 'TS.R1', failing)
    for stage in OPTIONAL:
        if stage in absent:
            report.not_run(f'TS.R1.{stage}', 'TS.R1', 'stage', f"no --upstream {stage}=<copy>, cited by {', '.join(absent[stage])}")
    for name in INPUT_NAMES:
        if name in absent:
            report.not_run(f'TS.R1.{name}', 'TS.R1', 'stage', f"no --{name} input, cited by {', '.join(absent[name])}")


def budget_form(tb):
    """The local problem of a gate time budget."""
    if tb is None:
        return 'the gate has no time budget'
    if tb.get('value') is None:
        return None if tb.get('basis') == 'Estimate' else 'a time budget with no number must be marked Estimate'
    if not is_number(tb.get('value')):
        return 'the time budget is not a number'
    if tb.get('unit') not in SECONDS:
        return f"the time budget has no unit of {', '.join(SECONDS)}"
    if tb.get('basis') != 'Measured' and (not tb.get('stage') or not (tb.get('id') or tb.get('pointer'))):
        return 'the time budget number has no source'
    return None


def measured_seconds(level):
    m = level.get('measured')
    return m['value'] * SECONDS[m['unit']] if isinstance(m, dict) and is_number(m.get('value')) and m.get('unit') in SECONDS else None


def measured_problem(tb, gate, levels):
    """None when a Measured budget is at least the sum of the measured times of its levels."""
    ids = [str(x) for x in gate.get('levels')] if isinstance(gate.get('levels'), list) else []
    unmeasured = [i for i in ids if i in levels and measured_seconds(levels[i]) is None]
    if unmeasured:
        return f"a measured budget needs a measured time on {', '.join(unmeasured)}"
    total = sum(measured_seconds(levels[i]) for i in ids if i in levels)
    seconds = tb['value'] * SECONDS[tb['unit']]
    return f"{budget_text(tb)} is under the measured {total:g} s of the levels" if seconds < total else None


def value_problem(v, ctx):
    """None when a value with a number equals its source or its copy is absent. Otherwise the reason."""
    stage = v.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    if ctx.ups[stage] is None:
        return None
    source = source_number(v, stage, ctx.ups[stage])
    if isinstance(source, str):
        return source
    return None if source == v['value'] else f"{v['value']:g} differs from {source:g} at the source"


def _gate_problems(e, ctx, allowed):
    problems = []
    if not any(c.get('stage') == 'requirements' and str(c.get('id')) in allowed for c in cites_of(e)):
        problems.append('the gate cites no budget, constant or NFR of the requirements copy')
    tb = budget_of(e)
    form = budget_form(tb)
    if form:
        problems.append(form)
    elif is_number(tb.get('value')):
        problem = measured_problem(tb, e, dict(ctx.of('level'))) if tb.get('basis') == 'Measured' else value_problem(tb, ctx)
        if problem:
            problems.append(f'time budget: {problem}')
    return problems


def rule_r2(ctx, report):
    failing = []
    allowed = set(ctx.nfrs) | ctx.budgets
    for rid, e in ctx.of('gate'):
        problems = _gate_problems(e, ctx, allowed)
        for p in problems:
            ctx.note('TS.R2', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('TS.R2', 'TS.R2', failing)


def level_covered(ctx):
    covered = set()
    for _, e in ctx.of('gate'):
        covered |= {str(x) for x in e.get('levels') or [] if isinstance(e.get('levels'), list)}
    for _, e in ctx.of('disposition'):
        if not blank(e.get('reason')):
            covered |= {c['level'] for c in cites_of(e) if 'level' in c}
    return covered


def placement_problem(e, ctx):
    gate = dict(ctx.of('gate')).get(str(e.get('gate')))
    if gate is None:
        return f"the file holds no gate {e.get('gate')}"
    if str(e.get('level')) not in ctx.levels:
        return f"the file holds no level {e.get('level')}"
    if str(e.get('level')) not in (gate.get('levels') if isinstance(gate.get('levels'), list) else []):
        return f"the gate {e.get('gate')} does not run level {e.get('level')}"
    return None


def rule_r3(ctx, report):
    failing, covered = [], level_covered(ctx)
    for kind, rid, e in ctx.recs:
        if kind == 'gate':
            missing = [str(x) for x in e.get('levels') or [] if str(x) not in ctx.levels] if isinstance(e.get('levels'), list) else []
            if missing:
                ctx.note('TS.R3', rid, f"lists {', '.join(missing)}, and the file holds no such level")
                failing.append(rid)
        elif kind == 'level' and rid not in covered:
            ctx.note('TS.R3', rid, 'the level is in no gate and has no disposition with a reason')
            failing.append(rid)
        elif kind == 'placement':
            problem = placement_problem(e, ctx)
            if problem:
                ctx.note('TS.R3', rid, problem)
                failing.append(rid)
    report.per_record('TS.R3', 'TS.R3', failing)


def flow_problem(e):
    if blank(e.get('command')):
        return 'the flow names no command'
    if blank(e.get('expect')):
        return 'the flow names no expected result'
    return None


def rule_r4(ctx, report):
    failing = []
    for rid, e in ctx.of('flow'):
        problem = flow_problem(e)
        if not problem and e.get('level') is not None and str(e['level']) not in ctx.levels:
            problem = f"the flow names level {e['level']}, and the file holds no such level"
        if problem:
            ctx.note('TS.R4', rid, problem)
            failing.append(rid)
    report.per_record('TS.R4', 'TS.R4', failing)


def rule_r8(ctx, report):
    failing, before = [], None
    for rid, e in ctx.of('gate'):
        tb = budget_of(e)
        if tb and tb.get('value') is None and tb.get('basis') == 'Estimate':
            ctx.note('TS.R8', rid, 'skipped, its time budget is Estimate')
            continue
        if not (tb and is_number(tb.get('value')) and tb.get('unit') in SECONDS):
            ctx.note('TS.R8', rid, 'skipped, it has no time budget with a number and a unit')
            continue
        seconds = tb['value'] * SECONDS[tb['unit']]
        if before and seconds < before[0]:
            failing.append(f'{rid}: {budget_text(tb)} is under {budget_text(before[2])} of {before[1]}')
        before = (seconds, rid, tb)
    report.rule('TS.R8', 'TS.R8', 'stage', failing)


def _readded_retired_ids(copy_dir):
    prov = os.path.join(copy_dir, SC.PROVENANCE) if os.path.isdir(copy_dir) else None
    if not (prov and os.path.exists(prov)):
        return []
    with open(prov) as f:
        applied = json.load(f).get('applied') or []
    retired, readded = set(), []
    for a in applied:
        if not isinstance(a, dict):
            continue
        rid = str(a.get('id'))
        if a.get('action') == 'retire':
            retired.add(rid)
        elif a.get('action') == 'add' and rid in retired and rid not in readded:
            readded.append(rid)
    return readded


def rule_r9(ctx, report):
    seen, failing = set(), []
    for _, rid, _ in ctx.recs:
        if rid in seen and rid not in failing:
            ctx.note('TS.R9', rid, 'the ID is used twice')
            failing.append(rid)
        seen.add(rid)
    for rid in _readded_retired_ids(ctx.copy):
        if rid not in failing:
            ctx.note('TS.R9', rid, 'the ID was retired and then added again')
            failing.append(rid)
    report.per_record('TS.R9', 'TS.R9', failing)


def rule_r10(ctx, report):
    if ctx.markdown is None:
        report.not_run('TS.R10', 'TS.R10', 'stage', 'no --markdown input, so the markdown is not read')
        return
    report.rule('TS.R10', 'TS.R10', 'stage', markdown_problems(ctx.markdown, ctx.doc))


def cite_kind(cite, ctx):
    """use case, requirement or decision, for a cite that resolves to one. None otherwise."""
    stage, cid = cite.get('stage'), str(cite.get('id'))
    if 'id' not in cite or cite_problem(cite, ctx) is not None:
        return None
    if stage == 'use-cases':
        return 'use case' if ctx.has_base_uc(cite.get('id')) else None
    if stage == 'requirements' and cid in ctx.frs + ctx.nfrs:
        return 'requirement'
    if stage in ('requirements', 'decision-network') and cid in ctx.decisions:
        return 'decision'
    return None


def disposition_problem(e):
    """A disposition of this stage cites exactly one level."""
    cites = cites_of(e)
    if len(cites) != 1:
        return f'the disposition cites {len(cites)} records, and a disposition cites exactly one level'
    if 'level' not in cites[0]:
        return f'the disposition cites {cite_text(cites[0])}, and a disposition of this stage cites a level'
    return None


def rule_r11(ctx, report):
    failing = []
    for kind, rid, e in ctx.recs:
        cites, problem = cites_of(e), None
        if kind in ('level', 'flow') and not cites:
            problem = f'the {kind} has no cite'
        elif kind == 'flow' and not any(cite_kind(c, ctx) for c in cites) and all(cite_problem(c, ctx) is None for c in cites):
            problem = 'the flow cites no use case, requirement or decision'
        elif kind == 'disposition':
            problem = disposition_problem(e)
        if problem:
            ctx.note('TS.R11', rid, problem)
            failing.append(rid)
    report.per_record('TS.R11', 'TS.R11', failing)


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    doc = SC.one_doc(args.docs, AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the test strategy file must be a JSON object')
    ctx = Ctx(args, doc)
    report.source(SOURCE_NAME, '', SC.sha256_bytes(SCHEMA_PATH))
    rule_s1(ctx, report, jsonschema)
    for run in (rule_r1, rule_r2, rule_r3, rule_r4, rule_r8, rule_r9, rule_r10, rule_r11):
        run(ctx, report)
    for line in ctx.details:
        print(line)


def local_problems(kind, rid, e):
    out = []
    if kind == 'gate':
        if not any(c.get('stage') == 'requirements' for c in cites_of(e)):
            out.append(f'{rid}: TS.R2 the gate cites no record of the requirements copy')
        tb_problem = budget_form(budget_of(e))
        if tb_problem:
            out.append(f'{rid}: TS.R2 {tb_problem}')
    elif kind == 'flow' and flow_problem(e):
        out.append(f'{rid}: TS.R4 {flow_problem(e)}')
    if kind in ('level', 'flow') and not cites_of(e):
        out.append(f'{rid}: TS.R11 the {kind} has no cite')
    elif kind == 'disposition' and disposition_problem(e):
        out.append(f'{rid}: TS.R11 {disposition_problem(e)}')
    return out


def _apply_record_problems(r, root, jsonschema):
    if not isinstance(r, dict) or not isinstance(r.get('id'), str):
        return []
    rid, body = r['id'], r.get('body')
    kind = KINDS.get(rid.split('-', 1)[0])
    if kind is None or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
        return []
    element = {**body, 'id': rid}
    validator = jsonschema.Draft7Validator({**root['definitions'][kind], 'definitions': root['definitions']})
    errors = sorted(validator.iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path])
    out = [f"{rid}: TS.S1 field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {short(e.message)}" for e in errors]
    return out if out else local_problems(kind, rid, element)


def contract_apply(records_in, args):
    jsonschema = SC.load_jsonschema()
    problems = SC.record_shape_problems(records_in, ID_PATTERN)
    root = schema()
    for r in records_in:
        problems += _apply_record_problems(r, root, jsonschema)
    return problems


def _parse_build_args(argv):
    ap = argparse.ArgumentParser(prog='test_strategy.py build')
    ap.add_argument('--copy', required=True, help='the authored file, or a copy folder that holds it')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp', default=None)
    try:
        return ap.parse_args(argv[1:])
    except SystemExit:
        return None


def _build_failures(doc, jsonschema):
    failures = [f'TS.S1 {name}: {message}' for name, message in schema_problems(doc, jsonschema)]
    if failures:
        return failures, ''
    text = markdown(doc)
    return [f'markdown export: {p}' for p in markdown_problems(text, doc)], text


def _run_build(args):
    jsonschema = SC.load_jsonschema()
    stamp = args.stamp or datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    if not STAMP.match(stamp):
        raise SC.BadInput(f'--stamp must be YYYYMMDDTHHMMSSZ, got {stamp}')
    doc = SC.one_doc(SC.copy_docs(args.copy), AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the test strategy file must be a JSON object')
    failures, text = _build_failures(doc, jsonschema)
    if failures:
        print(f'FAIL {STAGE} build: {len(failures)} problems. Nothing written.')
        for f in failures:
            print(' ', f)
        return SC.FAIL
    path = Path(args.out_dir) / f'test-strategy-{stamp}.md'
    SC.write_new(str(path), text)
    print(f'PASS {STAGE} build: {path}')
    return SC.PASS


def build_main(argv):
    if not argv or argv[0] != 'build':
        print('test_strategy.py has the commands apply, check and build. draw is not built.', file=sys.stderr)
        return SC.BAD_INPUT
    args = _parse_build_args(argv)
    if args is None:
        return SC.BAD_INPUT
    try:
        return _run_build(args)
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    other_commands=build_main,
    check_flags=(('--tooling', {'default': None}), ('--markdown', {'default': None})),
    schema_files=(str(SCHEMA_PATH),),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == '__main__':
    raise SystemExit(main())
