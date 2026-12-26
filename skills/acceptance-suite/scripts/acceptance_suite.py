#!/usr/bin/env python3
"""prd:acceptance-suite, the owning script of the acceptance-suite stage. Python 3 standard library and jsonschema.

  acceptance_suite.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>... [--markdown <file>]
  acceptance_suite.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  acceptance_suite.py build --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]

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
from as_support import (  # noqa: E402
    AUTHORED,
    Absent,
    Ctx,
    ID_KEYS,
    ID_PATTERN,
    KINDS,
    LISTS,
    OPTIONAL,
    PREFIX,
    PREFIXED_ID,
    REQUIRED,
    SC,
    SCHEMA_PATH,
    SHARED_ID,
    SOURCE_NAME,
    STAGE,
    STAMP,
    blank,
    cites_of,
    is_number,
    markdown,
    markdown_problems,
    number_tokens,
    pass_text,
    pass_values,
    pointer_hits,
    schema,
    short,
    source_number,
)


def schema_problems(doc, jsonschema):
    """(record ID or JSON pointer, message) for each schema error."""
    out = []
    list_keys = dict(LISTS)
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
        ctx.note('AS.S1', name, message)
        failing.append(name)
    report.per_record('AS.S1', 'AS.S1', list(dict.fromkeys(failing)))


def _pointer_matches_id(hits, cite, stage):
    pointer, cid = cite['pointer'], str(cite['id'])
    last = pointer.rsplit('/', 1)[-1].replace('~1', '/').replace('~0', '~')
    keys = ID_KEYS.get(stage, ('id',))
    return any(
        (isinstance(h, dict) and any(str(h.get(k)) == cid for k in keys)) or last == cid
        for h in hits
    )


def cite_problem(cite, ctx):
    """None when a cite resolves. An Absent when its copy was not given. Otherwise the reason it fails."""
    stage = cite.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    docs = ctx.ups[stage]
    if docs is None:
        return Absent(stage)
    pointer, cid = cite.get('pointer'), cite.get('id')
    if pointer:
        hits = pointer_hits(docs, pointer)
        if not hits:
            return f'{stage} holds nothing at {pointer}'
        if cid is not None and not _pointer_matches_id(hits, cite, stage):
            return f'{stage} {pointer} is not {cid}'
        return None
    return None if str(cid) in ctx.ids(stage) else f'{stage} has no record {cid}'


def _record_absent(absent, stage, rid):
    bucket = absent.setdefault(stage, [])
    if rid not in bucket:
        bucket.append(rid)


def _check_r1_record(rid, e, ctx):
    bad, stages = False, []
    for cite in cites_of(e):
        problem = cite_problem(cite, ctx)
        if isinstance(problem, Absent):
            stages.append(str(problem))
        elif problem:
            ctx.note('AS.R1', rid, problem)
            bad = True
    for v in pass_values(e).values():
        if v.get('stage') in OPTIONAL and ctx.ups[v['stage']] is None:
            stages.append(v['stage'])
    return bad, stages


def rule_r1(ctx, report):
    failing, absent = [], {}
    for _, rid, e in ctx.recs:
        bad, stages = _check_r1_record(rid, e, ctx)
        for stage in stages:
            _record_absent(absent, stage, rid)
        if bad:
            failing.append(rid)
    report.per_record('AS.R1', 'AS.R1', failing)
    for stage in OPTIONAL:
        if stage in absent:
            reason = f"no --upstream {stage}=<copy>, cited by {', '.join(absent[stage])}"
            report.not_run(f'AS.R1.{stage}', 'AS.R1', 'stage', reason)


def rule_r2(ctx, report):
    failing = []
    for rid, e in ctx.of('test_row'):
        if str(e.get('level')) not in ctx.levels:
            ctx.note('AS.R2', rid, f"names level {e.get('level')}, and the test-strategy copy holds no such level")
            failing.append(rid)
    report.per_record('AS.R2', 'AS.R2', failing)


def _coverage_counts(ctx):
    rows, disposed = {}, set()
    for _, e in ctx.of('test_row'):
        for c in cites_of(e):
            key = (c.get('stage'), str(c.get('id')))
            rows[key] = rows.get(key, 0) + 1
    for _, e in ctx.of('disposition'):
        if not blank(e.get('reason')):
            disposed |= {(c.get('stage'), str(c.get('id'))) for c in cites_of(e)}
    return rows, disposed


def rule_r3(ctx, report):
    rows, disposed = _coverage_counts(ctx)
    targets = [('requirements', i) for i in ctx.frs + ctx.nfrs]
    targets += [('interface-matrix', i) for i in ctx.interfaces or []]
    failing = []
    for key in targets:
        n = rows.get(key, 0)
        if n > 1:
            ctx.note('AS.R3', key[1], f'{n} test rows cite it, and one is allowed')
            failing.append(key[1])
        elif n == 0 and key not in disposed:
            ctx.note('AS.R3', key[1], 'no test row cites it, and no disposition with a reason')
            failing.append(key[1])
    report.rule('AS.R3', 'AS.R3', 'stage', failing)
    if ctx.interfaces is None:
        report.not_run('AS.R3.interface-matrix', 'AS.R3', 'stage', 'no --upstream interface-matrix=<copy>, so no interface is judged')


def row_problems(e):
    """The local problems of a test row: the cite count and the value count."""
    out = []
    if len(cites_of(e)) != 1:
        out.append(f'the row cites {len(cites_of(e))} records, and a test row cites exactly one')
    if len(pass_values(e)) > 1:
        out.append(f'the pass condition holds {len(pass_values(e))} values, and one condition compares one value')
    return out


def target_problem(cite, ctx, what):
    """Why one cite is not a requirement, an NFR or an interface."""
    if cite_problem(cite, ctx) is not None:
        return None
    if 'id' not in cite:
        return f'the {what} cite names no record ID'
    stage, cid = cite['stage'], str(cite['id'])
    if stage == 'requirements' and cid in ctx.frs + ctx.nfrs:
        return None
    if stage == 'interface-matrix' and cid in (ctx.interfaces or []):
        return None
    return f'the {what} cites {stage} {cid}, which is not a requirement, an NFR or an interface'


def rule_r4(ctx, report):
    failing = []
    for rid, e in ctx.of('test_row'):
        problems = row_problems(e)
        if len(cites_of(e)) == 1:
            target = target_problem(cites_of(e)[0], ctx, 'row')
            problems += [target] if target else []
        for p in problems:
            ctx.note('AS.R4', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('AS.R4', 'AS.R4', failing)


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


def rule_r5(ctx, report):
    failing = []
    for rid, e in ctx.of('test_row'):
        values = pass_values(e)
        numbers = [v['value'] for v in values.values() if is_number(v.get('value'))]
        problems = [f'the text number {n:g} has no value' for n in number_tokens(pass_text(e)) if n not in numbers]
        for name, v in values.items():
            if is_number(v.get('value')):
                problem = value_problem(v, ctx)
                if problem:
                    problems.append(f'{name}: {problem}')
        for p in problems:
            ctx.note('AS.R5', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('AS.R5', 'AS.R5', failing)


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
        eid = element_id(str(a.get('id')))
        if a.get('action') == 'retire':
            retired.add(eid)
        elif a.get('action') == 'add' and eid in retired and eid not in readded:
            readded.append(eid)
    return readded


def rule_r6(ctx, report):
    seen, failing = set(), []
    for _, rid, _ in ctx.recs:
        if rid in seen and rid not in failing:
            ctx.note('AS.R6', rid, 'the ID is used twice')
            failing.append(rid)
        seen.add(rid)
    for eid in _readded_retired_ids(ctx.copy):
        if eid not in failing:
            ctx.note('AS.R6', eid, 'the ID was retired and then added again')
            failing.append(eid)
    report.per_record('AS.R6', 'AS.R6', failing)


def rule_r7(ctx, report):
    if ctx.markdown is None:
        report.not_run('AS.R7', 'AS.R7', 'stage', 'no --markdown input, so the markdown is not read')
        return
    report.rule('AS.R7', 'AS.R7', 'stage', markdown_problems(ctx.markdown, ctx.doc))


def disposition_problem(e):
    n = len(cites_of(e))
    return None if n == 1 else f'the disposition cites {n} records, and a disposition cites exactly one'


def rule_r8(ctx, report):
    failing = []
    for rid, e in ctx.of('disposition'):
        problem = disposition_problem(e) or target_problem(cites_of(e)[0], ctx, 'disposition')
        if problem:
            ctx.note('AS.R8', rid, problem)
            failing.append(rid)
    report.per_record('AS.R8', 'AS.R8', failing)


def rule_r9(ctx, report):
    failing = SC.unread_rows(ctx.doc.get('reviews'), [rid for rid, _ in ctx.of('test_row')])
    for rid in failing:
        ctx.note('AS.R9', rid, 'no independent read covers the pass condition with all four tests')
    report.per_record('AS.R9', 'AS.R9', failing)


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    doc = SC.one_doc(args.docs, AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the acceptance suite file must be a JSON object')
    ctx = Ctx(args, doc)
    report.source(SOURCE_NAME, '', SC.sha256_bytes(SCHEMA_PATH))
    rule_s1(ctx, report, jsonschema)
    for run in (rule_r1, rule_r2, rule_r3, rule_r4, rule_r5, rule_r6, rule_r7, rule_r8, rule_r9):
        run(ctx, report)
    for line in ctx.details:
        print(line)


def local_problems(kind, rid, e):
    if kind == 'test_row':
        return [f'{rid}: AS.R4 {p}' for p in row_problems(e)]
    if kind == 'review':
        return []
    problem = disposition_problem(e)
    return [f'{rid}: AS.R8 {problem}'] if problem else []


def element_id(rid):
    """The ID of the element a change record lands on: the record ID without PREFIX."""
    return rid[len(PREFIX):] if rid.startswith(PREFIX) and PREFIXED_ID.match(rid[len(PREFIX):]) else rid


def bare_id_problems(records_in, problems):
    """Rewrite ID pattern failure on bare TD-<n> records to name the prefixed ID."""
    for r in records_in:
        rid = r.get('id') if isinstance(r, dict) else None
        if isinstance(rid, str) and SHARED_ID.match(rid):
            line = f'{rid}: the ID does not match {ID_PATTERN}'
            say = f'{rid}: write the record ID as {PREFIX}{rid}. The prefix keeps it apart from the test strategy record {rid} in check T6'
            problems = [say if p == line else p for p in problems]
    return problems


def _apply_record_problems(r, root, jsonschema):
    if not isinstance(r, dict) or not isinstance(r.get('id'), str):
        return []
    rid, body = r['id'], r.get('body')
    eid = element_id(rid)
    kind = KINDS.get(eid.split('-', 1)[0])
    if kind is None or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
        return []
    element = {**body, 'id': eid}
    validator = jsonschema.Draft7Validator({**root['definitions'][kind], 'definitions': root['definitions']})
    errors = sorted(validator.iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path])
    out = [f"{rid}: AS.S1 field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {short(e.message)}" for e in errors]
    return out if out else local_problems(kind, rid, element)


def contract_apply(records_in, args):
    """Judge change records locally. Problem lines name the record ID as the delta holds it."""
    jsonschema = SC.load_jsonschema()
    problems = bare_id_problems(records_in, SC.record_shape_problems(records_in, ID_PATTERN))
    root = schema()
    for r in records_in:
        problems += _apply_record_problems(r, root, jsonschema)
    return problems


def _parse_build_args(argv):
    ap = argparse.ArgumentParser(prog='acceptance_suite.py build')
    ap.add_argument('--copy', required=True, help='the authored file, or a copy folder that holds it')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp', default=None)
    try:
        return ap.parse_args(argv[1:])
    except SystemExit:
        return None


def _build_failures(doc, jsonschema):
    failures = [f'AS.S1 {name}: {message}' for name, message in schema_problems(doc, jsonschema)]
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
        raise SC.BadInput('the acceptance suite file must be a JSON object')
    failures, text = _build_failures(doc, jsonschema)
    if failures:
        print(f'FAIL {STAGE} build: {len(failures)} problems. Nothing written.')
        for f in failures:
            print(' ', f)
        return SC.FAIL
    path = Path(args.out_dir) / f'acceptance-suite-{stamp}.md'
    SC.write_new(str(path), text)
    print(f'PASS {STAGE} build: {path}')
    return SC.PASS


def build_main(argv):
    if not argv or argv[0] != 'build':
        print('acceptance_suite.py has the commands apply, check and build. draw is not built.', file=sys.stderr)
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
    check_flags=(('--markdown', {'default': None}),),
    schema_files=(str(SCHEMA_PATH),),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == '__main__':
    raise SystemExit(main())
