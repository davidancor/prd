#!/usr/bin/env python3
"""prd:coding-guidelines, the owning script of the coding-guidelines stage. Python 3 standard library and jsonschema.

  coding_guidelines.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>... [--tooling <file>] [--rule-catalog <file>]
  coding_guidelines.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  coding_guidelines.py build --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]

draw is not built. The rules are in ../references/checks.md. Exit codes: 0 pass, 1 fail, 2 bad input.
"""
import argparse
import datetime
import fnmatch
import json
import os
from pathlib import Path
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from cg_lint_config import (  # noqa: E402
    READERS,
    Refused,
    config_problems,
    config_rules as config_rules,
    level,
    lint_config,
    markdown,
    markdown_problems,
    review_count,
)
from cg_support import (  # noqa: E402
    AUTHORED,
    Absent,
    CONVENTIONS_PATH,
    Ctx,
    ID_PATTERN,
    INPUT_NAMES,
    LISTS,
    NAMING_FIELDS,
    OPTIONAL,
    RE,
    REQUIRED,
    SC,
    SCHEMA_PATH,
    SOURCE_NAMES,
    STAGE,
    STAMP,
    cites_of,
    conventions as conventions,
    enforcement,
    is_number,
    listed_ids,
    load_prior_rules_from_manifest,
    name_tokens,
    number_tokens,
    option_numbers,
    pointer_hits,
    r13_rule_problems,
    records,
    schema,
    short,
    source_number,
    strict_conventions as strict_conventions,
    tool_entry,
    upstream_names,
)

RECORD_RULE_CODES = ('S1', 'R1', 'R2', 'R3', 'R4', 'R5', 'R7', 'R8', 'R10', 'R12', 'R13')
STAGE_RULE_CODES = ('R6', 'R9', 'R11')
GUIDE_ROW_IDS = frozenset(f'CG.{r}' for r in RECORD_RULE_CODES + STAGE_RULE_CODES)
REPORTED_RULE_IDS = (
    frozenset(f'CG.{r}' for r in RECORD_RULE_CODES)
    | frozenset(f'CG.{r}.baseline' for r in RECORD_RULE_CODES)
    | frozenset(f'CG.{r}' for r in STAGE_RULE_CODES)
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
        ctx.note('CG.S1', name, message)
        failing.append(name)
    report.per_record('CG.S1', 'CG.S1', list(dict.fromkeys(failing)))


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
    pointer, cid = cite.get('pointer'), cite.get('id')
    if pointer:
        hits = pointer_hits(docs, pointer)
        if not hits:
            return f'{stage} holds nothing at {pointer}'
        last = pointer.rsplit('/', 1)[-1].replace('~1', '/').replace('~0', '~')
        matched = any((isinstance(h, dict) and str(h.get('id')) == str(cid)) or last == str(cid) for h in hits)
        return f'{stage} {pointer} is not {cid}' if cid is not None and not matched else None
    return None if str(cid) in ctx.ids(stage) else f'{stage} has no record {cid}'


def cite_problem(cite, ctx):
    """None when a cite resolves. An Absent when its copy or input was not given. Otherwise the reason."""
    if 'convention' in cite:
        return None if cite['convention'] in ctx.conventions else f"convention {cite['convention']} is not in the list"
    if 'input' in cite:
        return _input_cite_problem(cite, ctx)
    stage = cite.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    return _stage_cite_problem(stage, cite, ctx)


def _check_r1_record(rid, e, ctx):
    cites = cites_of(e)
    extra = [v for v in (e.get('values') or {}).values() if isinstance(v, dict) and v.get('stage') in OPTIONAL] if isinstance(e.get('values'), dict) else []
    bad, missing = False, []
    for i, cite in enumerate(cites + extra):
        problem = cite_problem(cite, ctx)
        if isinstance(problem, Absent):
            missing.append(str(problem))
        elif problem and i < len(cites):
            ctx.note('CG.R1', rid, problem)
            bad = True
    return bad, missing


def rule_r1(ctx, report):
    failing, absent = [], {}
    for _, rid, e in ctx.recs:
        bad, missing = _check_r1_record(rid, e, ctx)
        for key in missing:
            bucket = absent.setdefault(key, [])
            if rid not in bucket:
                bucket.append(rid)
        if bad:
            failing.append(rid)
    report.per_record('CG.R1', 'CG.R1', failing)
    for stage in OPTIONAL:
        if stage in absent:
            report.not_run(f'CG.R1.{stage}', 'CG.R1', 'stage', f"no --upstream {stage}=<copy>, cited by {', '.join(absent[stage])}")
    for name in INPUT_NAMES:
        if name in absent:
            report.not_run(f'CG.R1.{name}', 'CG.R1', 'stage', f"no --{name} input, cited by {', '.join(absent[name])}")


def rule_r2(ctx, report):
    failing = []
    for kind, rid, e in ctx.recs:
        if not cites_of(e):
            ctx.note('CG.R2', rid, 'the record has no cite')
            failing.append(rid)
        elif kind == 'rule' and not enforcement(e):
            ctx.note('CG.R2', rid, 'the rule has no enforcement')
            failing.append(rid)
    report.per_record('CG.R2', 'CG.R2', failing)


def linter_rules(ctx, tool):
    return [(rid, e) for rid, e in ctx.rules if enforcement(e).get('kind') == 'linter' and enforcement(e).get('tool') == tool]


def rule_r3(ctx, report):
    linter = ctx.tool('linter')
    if ctx.catalog is None:
        report.not_run('CG.R3', 'CG.R3', 'record', 'no --rule-catalog input')
        return
    if ctx.catalog.get('tool') != linter:
        tail = f'the tooling linter is {linter}' if linter else 'tooling names no linter'
        report.not_run('CG.R3', 'CG.R3', 'record', f"the rule catalog is for {ctx.catalog.get('tool')}, and {tail}")
        return
    names = {str(n) for n in ctx.catalog.get('rules') or []}
    failing = []
    for rid, e in linter_rules(ctx, linter):
        if enforcement(e).get('rule_name') not in names:
            ctx.note('CG.R3', rid, f"{enforcement(e).get('rule_name')} is not in the rule catalog of {linter}")
            failing.append(rid)
    report.per_record('CG.R3', 'CG.R3', failing)


def grep_problem(enf):
    try:
        rx = re.compile(str(enf.get('pattern', '')))
    except re.error as e:
        return f'the pattern does not compile: {e}'
    if not rx.search(str(enf.get('positive_fixture', ''))):
        return 'the pattern misses its positive fixture'
    if rx.search(str(enf.get('negative_fixture', ''))):
        return 'the pattern matches its negative fixture'
    return None


def rule_r4(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        if enforcement(e).get('kind') == 'grep':
            problem = grep_problem(enforcement(e))
            if problem:
                ctx.note('CG.R4', rid, problem)
                failing.append(rid)
    report.per_record('CG.R4', 'CG.R4', failing)


def _rule_number_problems(rid, e, state):
    ctx, stated = state
    values = e.get('values') if isinstance(e.get('values'), dict) else {}
    numbers = [v['value'] for v in values.values() if isinstance(v, dict) and is_number(v.get('value'))]
    problems = [f'the text number {n} has no value' for n in number_tokens(e.get('text', '')) if not any(n == s for s in numbers)]
    problems += [f'the option number {n} has no value' for n in option_numbers(enforcement(e).get('options')) if not any(n == s for s in numbers)]
    for name, v in values.items():
        if not isinstance(v, dict) or not is_number(v.get('value')):
            continue
        key = (v.get('stage'), v.get('id'), v.get('pointer'), v.get('key'))
        stated.setdefault(key, {}).setdefault(v['value'], []).append(rid)
        source = source_number(v, ctx)
        if isinstance(source, Absent):
            continue
        if isinstance(source, str):
            problems.append(f'{name}: {source}')
        elif source != v['value']:
            problems.append(f"{name}: {v['value']} differs from {source} at the source")
    return problems


def rule_r5(ctx, report):
    failing, stated = {}, {}
    for rid, e in ctx.rules:
        problems = _rule_number_problems(rid, e, (ctx, stated))
        if problems:
            failing[rid] = problems
    for key, by_value in stated.items():
        if len(by_value) > 1:
            for ids in by_value.values():
                for rid in ids:
                    failing.setdefault(rid, []).append(f'two rules set {key[1] or key[2]} to different values')
    for rid, problems in failing.items():
        for p in problems:
            ctx.note('CG.R5', rid, p)
    report.per_record('CG.R5', 'CG.R5', [rid for rid, _ in ctx.rules if rid in failing])


def rule_r6(ctx, report):
    covered = set()
    for kind, _, e in ctx.recs:
        if kind == 'rule' or (kind == 'disposition' and str(e.get('reason', '')).strip()):
            covered |= {(c.get('stage'), str(c.get('id'))) for c in cites_of(e) if 'stage' in c}
    nfrs = listed_ids(ctx.ups['requirements'], 'requirements-[0-9]*.json', ('nonfunctional_requirements', 'nfrs'))
    fms = listed_ids(ctx.ups['fmea'], 'fmea-spec-*.json', ('rows',))
    missing = [i for i in nfrs if ('requirements', i) not in covered] + [i for i in fms if ('fmea', i) not in covered]
    report.rule('CG.R6', 'CG.R6', 'stage', missing)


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


def rule_r7(ctx, report):
    seen, failing = set(), []
    for _, rid, _ in ctx.recs:
        if rid in seen and rid not in failing:
            ctx.note('CG.R7', rid, 'the ID is used twice')
            failing.append(rid)
        seen.add(rid)
    for rid in _readded_retired_ids(ctx.copy):
        if rid not in failing:
            ctx.note('CG.R7', rid, 'the ID was retired and then added again')
            failing.append(rid)
    report.per_record('CG.R7', 'CG.R7', failing)


def _check_tool_cites(ctx, failing):
    rows = {str(r.get('id')): r for r in ctx.inputs['tooling'] or []}
    for kind, rid, e in ctx.recs:
        if kind != 'tool' or ctx.inputs['tooling'] is None:
            continue
        slot = rid.split('.', 1)[-1]
        for cite in cites_of(e):
            row = rows.get(str(cite.get('id'))) if cite.get('input') == 'tooling' else None
            if row and (row.get('product') != e.get('tool') or row.get('category', slot) != slot):
                ctx.note('CG.R8', rid, f"names {e.get('tool')}, and tooling row {cite.get('id')} is {row.get('category')} {row.get('product')}")
                failing.append(rid)
                break


def rule_r8(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        enf = enforcement(e)
        if enf.get('kind') in ('linter', 'formatter'):
            tool = ctx.tool(enf['kind'])
            if enf.get('tool') != tool:
                ctx.note('CG.R8', rid, f"names {enf['kind']} {enf.get('tool')}, and tooling names " + (tool or f"no {enf['kind']}"))
                failing.append(rid)
    _check_tool_cites(ctx, failing)
    report.per_record('CG.R8', 'CG.R8', failing)


def rule_r9(ctx, report):
    n, total, share = review_count(ctx.rules)
    print(f'CG.R9 review rules: {n} of {total}, {share} percent')
    report.rule('CG.R9', 'CG.R9', 'stage', [])


def rule_r10(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        if e.get('tracking') != 'counted':
            continue
        limit, b = e.get('limit'), e.get('breaks') if isinstance(e.get('breaks'), dict) else {}
        if not (isinstance(limit, int) and not isinstance(limit, bool) and limit >= 0):
            ctx.note('CG.R10', rid, 'a counted rule has no limit')
        elif not (b.get('basis') == 'measured' and isinstance(b.get('count'), int)):
            ctx.note('CG.R10', rid, 'a counted rule has no measured count')
        elif b['count'] > limit:
            ctx.note('CG.R10', rid, f"the count {b['count']} is above the limit {limit}")
        else:
            continue
        failing.append(rid)
    report.per_record('CG.R10', 'CG.R10', failing)


def rule_r11(ctx, report):
    tool = ctx.tool('linter')
    mine = linter_rules(ctx, tool) if tool else []
    names = sorted(n for n in ctx.docs if tool and fnmatch.fnmatch(n, f'lint-config-{tool}-*.json'))
    evidence = config_problems(ctx.doc, (tool, mine), [(n, ctx.docs[n]) for n in names])
    report.rule('CG.R11', 'CG.R11', 'stage', evidence)


def _collect_optional_names(ctx, report):
    names = {}
    for stage in OPTIONAL:
        docs = ctx.ups[stage]
        if docs is None:
            report.not_run(f'CG.R12.{stage}', 'CG.R12', 'stage', f'no --upstream {stage}=<copy>, so the names it sets are not read')
            continue
        if not any(isinstance(d, dict) and f in d for d in docs.values() for f in NAMING_FIELDS[stage]):
            fields = ', '.join(NAMING_FIELDS[stage])
            report.not_run(f'CG.R12.{stage}', 'CG.R12', 'stage', f'the {stage} copy holds none of its naming fields: {fields}')
            continue
        for name, where in upstream_names(stage, docs).items():
            names.setdefault(name, f'{stage} {where}')
    return names


def rule_r12(ctx, report):
    names = _collect_optional_names(ctx, report)
    paths = {n: w for n, w in names.items() if n.startswith('/')}
    failing = []
    for rid, e in ctx.rules:
        hits = []
        for t in sorted(name_tokens(e.get('text', ''))):
            if t in names and not t.startswith('/'):
                hits.append(f'{t}, set by {names[t]}')
            elif t.startswith('/'):
                hits += [f'{t}, under {p} set by {w}' for p, w in paths.items() if t == p or t.startswith(p + '/')][:1]
        if hits:
            ctx.note('CG.R12', rid, 'restates ' + '; '.join(hits) + '. Cite the rule instead')
            failing.append(rid)
    report.per_record('CG.R12', 'CG.R12', failing)


def rule_r13(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        problems = r13_rule_problems(e, ctx.strict_conventions, ctx.prior_rules)
        for p in problems:
            ctx.note('CG.R13', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('CG.R13', 'CG.R13', failing)


def _extract_cg_records(doc):
    return {rid: elem for _, rid, elem in records(doc)}


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    doc = SC.one_doc(args.docs, AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the coding guidelines file must be a JSON object')
    RE.activate_regenerated_changes(report, _extract_cg_records)
    ctx = Ctx(args, doc)
    report.source(SOURCE_NAMES[0], '', SC.sha256_bytes(SCHEMA_PATH))
    report.source(SOURCE_NAMES[1], '', SC.sha256_bytes(CONVENTIONS_PATH))
    rule_s1(ctx, report, jsonschema)
    for run in (rule_r1, rule_r2, rule_r3, rule_r4, rule_r5, rule_r6, rule_r7, rule_r8, rule_r9, rule_r10, rule_r11, rule_r12, rule_r13):
        run(ctx, report)
    for line in ctx.details:
        print(line)


def _rule_local_problems(rid, element, r13_ctx):
    strict_map, prior_rules = r13_ctx
    out, enf = [], enforcement(element)
    if not enf:
        out.append(f'{rid}: CG.R2 the rule has no enforcement')
    if enf.get('kind') == 'grep' and grep_problem(enf):
        out.append(f'{rid}: CG.R4 {grep_problem(enf)}')
    if element.get('tracking') == 'counted':
        limit, b = element.get('limit'), element.get('breaks') if isinstance(element.get('breaks'), dict) else {}
        ok = isinstance(limit, int) and not isinstance(limit, bool) and b.get('basis') == 'measured' and isinstance(b.get('count'), int) and b['count'] <= limit
        if not ok:
            out.append(f'{rid}: CG.R10 a counted rule needs a limit and a measured count at or under it')
    out.extend(f'{rid}: CG.R13 {p}' for p in r13_rule_problems(element, strict_map, prior_rules))
    return out


def local_problems(kind, rid, element):
    out = [f'{rid}: CG.R2 the record has no cite'] if not cites_of(element) else []
    if kind != 'rule':
        return out
    return out + _rule_local_problems(rid, element, (strict_conventions(), {}))


def _apply_record_problems(r, apply_ctx):
    root, jsonschema, r13_ctx = apply_ctx
    if not isinstance(r, dict) or not isinstance(r.get('id'), str):
        return []
    rid, body = r['id'], r.get('body')
    kind = 'rule' if rid.startswith('CG-') else 'disposition' if rid.startswith('CGD-') else 'tool' if rid.startswith('TOOL.') else None
    if kind is None or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
        return []
    element = {**body, 'id': rid}
    validator = jsonschema.Draft7Validator({**root['definitions'][kind], 'definitions': root['definitions']})
    errors = sorted(validator.iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path])
    out = [f"{rid}: CG.S1 field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {short(e.message)}" for e in errors]
    if out:
        return out
    cites_err = [f'{rid}: CG.R2 the record has no cite'] if not cites_of(element) else []
    return cites_err + (_rule_local_problems(rid, element, r13_ctx) if kind == 'rule' else [])


def contract_apply(records_in, args):
    problems = SC.record_shape_problems(records_in, ID_PATTERN)
    jsonschema = SC.load_jsonschema()
    apply_ctx = (schema(), jsonschema, (strict_conventions(), load_prior_rules_from_manifest(args)))
    for r in records_in:
        problems += _apply_record_problems(r, apply_ctx)
    return problems


def _parse_build_args(argv):
    ap = argparse.ArgumentParser(prog='coding_guidelines.py build')
    ap.add_argument('--copy', required=True, help='the authored file, or a copy folder that holds it')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp', default=None)
    try:
        return ap.parse_args(argv[1:])
    except SystemExit:
        return None


def _build_prechecks(doc, jsonschema):
    failures = [f'CG.S1 {name}: {message}' for name, message in schema_problems(doc, jsonschema)]
    for kind, rid, e in records(doc):
        enf = enforcement(e)
        if kind == 'rule' and enf.get('kind') in ('linter', 'formatter') and enf.get('tool') != (tool_entry(doc, enf['kind']) or {}).get('tool'):
            failures.append(f"CG.R8 {rid}: names {enf['kind']} {enf.get('tool')}, which is not the {enf['kind']} of tooling")
    if failures:
        return failures, None
    try:
        return [], lint_config(doc)
    except Refused as e:
        return [str(e)], None


def _build_outputs(doc, built, out_spec):
    out_dir, stamp = out_spec
    text = markdown(doc)
    failures = [f'markdown export: {p}' for p in markdown_problems(text, doc)]
    outputs = [(Path(out_dir) / f'coding-guidelines-{stamp}.md', text)]
    if built:
        config_text = json.dumps(built, indent=1) + '\n'
        parsed = json.loads(config_text)
        on = {n for n, entry, _ in READERS[built['tool']]['rules'](parsed['config']) if level(entry) != 'off'}
        if on != set(parsed['rule_ids']):
            failures.append(f"lint config export: the config turns on {sorted(on)}, and rule_ids holds {sorted(parsed['rule_ids'])}")
        outputs.append((Path(out_dir) / f"lint-config-{built['tool']}-{stamp}.json", config_text))
    return failures, outputs


def _write_build_outputs(outputs):
    for path, _ in outputs:
        if path.exists():
            raise SC.BadInput(f'refusing to overwrite {path}')
    for path, body in outputs:
        SC.write_new(str(path), body)
    print(f'PASS {STAGE} build: ' + ', '.join(str(p) for p, _ in outputs))
    return SC.PASS


def _run_build(args):
    jsonschema = SC.load_jsonschema()
    stamp = args.stamp or datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    if not STAMP.match(stamp):
        raise SC.BadInput(f'--stamp must be YYYYMMDDTHHMMSSZ, got {stamp}')
    doc = SC.one_doc(SC.copy_docs(args.copy), AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the coding guidelines file must be a JSON object')
    failures, built = _build_prechecks(doc, jsonschema)
    outputs = []
    if not failures:
        failures, outputs = _build_outputs(doc, built, (args.out_dir, stamp))
    if failures:
        print(f'FAIL {STAGE} build: {len(failures)} problems. Nothing written.')
        for f in failures:
            print(' ', f)
        return SC.FAIL
    return _write_build_outputs(outputs)


def build_main(argv):
    if not argv or argv[0] != 'build':
        print('coding_guidelines.py has the commands apply, check and build. draw is not built.', file=sys.stderr)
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
    check_flags=(('--tooling', {'default': None}), ('--rule-catalog', {'default': None})),
    schema_files=(str(SCHEMA_PATH), str(CONVENTIONS_PATH)),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == '__main__':
    raise SystemExit(main())
