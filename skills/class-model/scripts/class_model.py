#!/usr/bin/env python3
"""prd:class-model. Build the class model of a design from a spec and five upstream copies, then check and draw it.

  class_model.py build --spec <spec.json> --upstream <stage>=<copy>... [--built-inventory <file>] --out-dir <dir>
  class_model.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                       [--built-inventory <file>] [--markdown <file>] [--drawing <file>]
  class_model.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  class_model.py draw  --copy <copy> --out class-model-<YYYYMMDDTHHMMSSZ>.openflow.json

The upstream stages are data-flows, decomposition, ffbd, use-cases and use-case-behavior.
build writes class-model-v1-<stamp>.json, then class-model-<stamp>.md from that JSON. When a step fails it
writes nothing and names the failing rule. The rules are listed in ../references/checks.md.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with a Python that has jsonschema.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import sys
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from cm_derive import BuildOptions, derive  # noqa: E402
from cm_export import (  # noqa: E402
    ARROWS, MD_ROW, cell, class_dsl, compare_ids, label, markdown_ids,
    model_ids, node, render_markdown, scene_ids, table,
)
from cm_rules import CHECKS, CheckInputs, Ctx, all_ids, evaluate, sql_type  # noqa: E402
from cm_upstream import (  # noqa: E402
    ARTIFACT, BuildError, HERE, ID_PATTERN, Inventory, KIND_SHAPE_LIMIT, LISTS,
    MODEL_SCHEMA, MULTIPLICITY, NotRun, PII_RANK, REF, RULES, SC, SCHEMA,
    SCHEMA_PATH, SPEC_SCHEMA, SQL_TYPES, STAGE, UPSTREAM, UcRef, Upstream,
    UseCases, as_list, de_sort, id_key, load_schema, parse_uc_ref,
    schema_errors, schema_owner, snake, uc_key, uc_sort, use_case_ids, words_snake,
)

KINDS = types.MappingProxyType({
    'CL.': 'class', 'AS.': 'association', 'EN.': 'enum',
    'VO.': 'value_object', 'WD.': 'word', 'NR.': 'naming_rule',
})
KIND_LIST = types.MappingProxyType({
    'class': 'classes', 'association': 'associations', 'enum': 'enums',
    'value_object': 'value_objects', 'word': 'vocabulary', 'naming_rule': 'naming_rules',
})
APPLY_RULES = ('CM.R1', 'CM.R20', 'CM.R27', 'CM.R29', 'CM.R30')
CHECK_FLAGS = (('--built-inventory', {}), ('--markdown', {}), ('--drawing', {}))


def report_rules(report, results):
    for rid, out in results.items():
        if isinstance(out, NotRun):
            report.not_run(rid, rid, RULES[rid], out.reason)
        elif RULES[rid] == 'record':
            per_owner(report, rid, out)
        else:
            report.rule(rid, rid, 'stage', [t for _, t in out])


def per_owner(report, rid, items):
    """Report.per_record with the owner of each evidence text: the class, association, enum, value object or word it sits in.
    An item of a record the open change touches fails the record rule. Every other item counts under <rid>.baseline."""
    changed = set(report.changed)
    report.rule(rid, rid, 'record', [t for o, t in items if o in changed])
    report.rule(rid + '.baseline', rid, 'stage', [t for o, t in items if o not in changed])


def schema_rule(report, model):
    errors = schema_errors(model)
    items = [(schema_owner(model, p), f'{schema_owner(model, p)} {p}: {msg}') for p, msg in errors]
    per_owner(report, 'CM.S1', [(o, t) for o, t in items if o is not None])
    report.rule('CM.S1.root', 'CM.S1.root', 'stage', [f'{p}: {msg}' for (p, msg), (o, _) in zip(errors, items) if o is None])


def _read_optional_markdown(path):
    if not path:
        return None
    try:
        return Path(path).read_text()
    except OSError as e:
        raise SC.BadInput(f'the markdown {path} cannot be read: {e.strerror}')


def contract_check(args, report):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a JSON object')
    up = Upstream.from_copies({s: args.upstream[s] for s in UPSTREAM if s in args.upstream})
    inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
    markdown = _read_optional_markdown(args.markdown)
    drawing = SC.read_json(args.drawing, 'the drawing') if args.drawing else None
    report.source(SCHEMA_PATH, '', SC.sha256_bytes(SCHEMA))
    schema_rule(report, model)
    inputs = CheckInputs(inv=inv, markdown=markdown, drawing=drawing, copy_hash=SC.copy_sha256(args.copy))
    report_rules(report, evaluate(model, up, inputs))


def _record_apply_problems(r, root, jsonschema):
    if not isinstance(r, dict) or r.get('action', 'add') == 'retire' or not isinstance(r.get('body'), dict):
        return []
    rid = str(r.get('id'))
    kind = next((k for p, k in KINDS.items() if rid.startswith(p)), None)
    if kind is None:
        return []
    element = {**r['body'], 'id': rid}
    sub = {**root['definitions'][kind], 'definitions': root['definitions']}
    problems = [
        f"{rid}: field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message[:300]}"
        for e in sorted(jsonschema.Draft7Validator(sub).iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path])
    ]
    if kind == 'association':
        problems += [f'{rid}: CM.R11 multiplicity {element.get(k)} does not parse'
                     for k in ('from_mult', 'to_mult') if not MULTIPLICITY.match(str(element.get(k)))]
    mini = {k: [] for k in LISTS}
    mini[KIND_LIST[kind]].append(element)
    for rule, out in evaluate(mini, None, CheckInputs(rules=APPLY_RULES)).items():
        problems += [f'{rid}: {rule} {t}' for _, t in out] if isinstance(out, list) else []
    return problems


def contract_apply(records, args):
    """Shape, schema and the record rules that read one record alone. check runs the rest on the merged copy."""
    problems = SC.record_shape_problems(records, ID_PATTERN)
    jsonschema = SC.load_jsonschema()
    root = load_schema()
    for r in records:
        problems += _record_apply_problems(r, root, jsonschema)
    return problems


def contract_draw(args):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict) or not isinstance(model.get('classes'), list):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a class model')
    try:
        dsl = class_dsl(model)
    except (KeyError, TypeError) as e:
        raise SC.BadInput(f'the class model cannot be drawn: {type(e).__name__}: {e}')
    scene = SC.scene_from_ofk([('Class model', dsl)], 'Class model')
    lost = compare_ids(model, scene_ids(scene), 'drawing')
    if lost:
        raise SC.BadInput('CM.R33: the drawing does not hold the IDs of the JSON: ' + '; '.join(lost[:5]))
    return scene


def stamp_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _build_parser():
    ap = argparse.ArgumentParser(prog='class_model.py build')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--upstream', action='append', default=[], help='<stage>=<copy>, once for each of the five stages')
    ap.add_argument('--built-inventory')
    ap.add_argument('--out-dir', required=True)
    return ap


def _prepare_build_inputs(args):
    paths = SC.upstream_paths(args.upstream)
    missing = [s for s in UPSTREAM if s not in paths]
    if missing:
        raise SC.BadInput('build needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
    spec = SC.read_json(args.spec, 'the spec')
    up = Upstream.from_copies(paths)
    inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
    stamp = stamp_now()
    out_json = Path(args.out_dir) / f'class-model-v1-{stamp}.json'
    out_md = Path(args.out_dir) / f'class-model-{stamp}.md'
    for p in (out_json, out_md):
        if p.exists():
            raise SC.BadInput(f'refusing to overwrite {p}')
    return spec, up, inv, stamp, out_json, out_md


def _derive_and_write(args):
    spec, up, inv, stamp, out_json, out_md = _prepare_build_inputs(args)
    try:
        model = derive(spec, up, BuildOptions(inv=inv, stamp=stamp))
    except (KeyError, TypeError, AttributeError) as e:
        raise SC.BadInput(f'the spec does not have the spec format: {type(e).__name__}: {e}')
    text = json.dumps(model, indent=1, ensure_ascii=False) + '\n'
    written = json.loads(text)
    markdown = render_markdown(written)
    lost = compare_ids(written, markdown_ids(markdown), 'markdown')
    if lost:
        raise BuildError('CM.R32', '; '.join(lost[:5]))
    SC.write_new(str(out_json), text)
    SC.write_new(str(out_md), markdown)
    return model, out_json, out_md


def build(argv):
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        model, out_json, out_md = _derive_and_write(args)
    except BuildError as e:
        print(f'FAIL {STAGE} build: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    counts = (len(model['classes']), sum(len(c['attributes']) for c in model['classes']),
              sum(len(c['operations']) for c in model['classes']), len(model['associations']))
    print(f'PASS {STAGE} build: {counts[0]} classes, {counts[1]} attributes, {counts[2]} operations, '
          f'{counts[3]} associations. {out_json} {out_md}')
    print(f'Next: class_model.py check --copy {out_json} --report <report.json> --upstream <stage>=<copy>... '
          f'--markdown {out_md}')
    return SC.PASS


def other_commands(argv):
    if argv and argv[0] == 'build':
        return build(argv[1:])
    print('class_model.py commands: build, check --copy, apply, draw. See the docstring.', file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=other_commands,
    check_flags=CHECK_FLAGS,
    schema_files=(str(SCHEMA),),
)


def main(argv=None):
    return SC.run(SPEC, argv)


__all__ = (
    'APPLY_RULES', 'ARROWS', 'ARTIFACT', 'BuildError', 'BuildOptions', 'CHECKS', 'CHECK_FLAGS',
    'CheckInputs', 'Ctx', 'HERE', 'ID_PATTERN', 'Inventory', 'KINDS', 'KIND_SHAPE_LIMIT',
    'LISTS', 'MD_ROW', 'MODEL_SCHEMA', 'MULTIPLICITY', 'NotRun', 'PII_RANK', 'REF', 'RULES',
    'SC', 'SCHEMA', 'SCHEMA_PATH', 'SPEC', 'SPEC_SCHEMA', 'SQL_TYPES', 'STAGE', 'UPSTREAM',
    'UcRef', 'Upstream', 'UseCases', 'all_ids', 'as_list', 'build', 'cell', 'class_dsl',
    'compare_ids', 'contract_apply', 'contract_check', 'contract_draw', 'de_sort', 'derive',
    'evaluate', 'id_key', 'label', 'load_schema', 'main', 'markdown_ids', 'model_ids', 'node',
    'other_commands', 'parse_uc_ref', 'per_owner', 'render_markdown', 'report_rules',
    'scene_ids', 'schema_errors', 'schema_owner', 'schema_rule', 'snake', 'sql_type',
    'stamp_now', 'table', 'uc_key', 'uc_sort', 'use_case_ids', 'words_snake',
)


if __name__ == '__main__':
    raise SystemExit(main())
