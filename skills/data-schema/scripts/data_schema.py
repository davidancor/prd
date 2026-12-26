#!/usr/bin/env python3
"""prd:data-schema. Build the data schema of a design from a spec, the class model and four more upstream copies,
then check and draw it.

  data_schema.py build --spec <spec.json> --upstream <stage>=<copy>... --tooling <file> [--built-inventory <file>] --out-dir <dir>
  data_schema.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                       [--built-inventory <file>] [--tooling <file>] [--dbml <file>] [--markdown <file>] [--drawing <file>]
  data_schema.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  data_schema.py draw  --copy <copy> --out data-schema-<YYYYMMDDTHHMMSSZ>.openflow.json

The upstream stages are class-model, requirements, fmea, decision-network and form-function. The store engine comes from
the project input tooling. build writes data-schema-v1-<stamp>.json, then data-schema-<stamp>.md and data-schema-<stamp>.dbml
from that JSON. When a step fails it writes nothing and names the failing rule. The rules are in ../references/checks.md.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with a Python that has jsonschema.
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

from ds_derive import BuildOptions, derive  # noqa: E402
from ds_export import (  # noqa: E402
    cell, column_cites, compare_ids, drawn_ids, er_dsl, label, markdown_ids,
    md_rows, model_ids, node, parse_dbml, q, qi, render_dbml, render_markdown,
    scene_ids, table,
)
from ds_rules_audit import CHECKS, evaluate  # noqa: E402
from ds_rules_model import CheckInputs, Ctx  # noqa: E402
from ds_upstream import (  # noqa: E402
    APPLIES, ARTIFACT, BuildError, DBML_PACKAGE, ENGINE_TYPES, HERE, ID,
    ID_PATTERN, Inventory, KEYWORDS, KINDS, KIND_LIST, LISTS, MANY,
    MODEL_SCHEMA, NotRun, PARSER, PERSONAL, POSTGRES_TYPES, PREFIX, RULES, SC,
    SCHEMA, SCHEMA_PATH, SERIAL, SHARED_ID, SPEC_SCHEMA, SQL_ENGINES, STAGE,
    Tooling, UPSTREAM, Upstream, dct, default_of, expr_names, flow_sort, groups,
    id_key, ids_of, in_list, inline_unique, load_schema, lst, norm,
    parse_index_def, role_word, schema_errors, schema_owner, singular,
    split_top, strip_quoted, xid,
)

APPLY_RULES = ('DS.R1', 'DS.R14', 'DS.R19', 'DS.R32')
CHECK_FLAGS = (('--built-inventory', {}), ('--tooling', {}), ('--dbml', {}), ('--markdown', {}), ('--drawing', {}))


def report_rules(report, results):
    for rid, out in results.items():
        if isinstance(out, NotRun):
            report.not_run(rid, rid, RULES[rid], out.reason)
        elif RULES[rid] == 'record':
            per_owner(report, rid, out)
        else:
            report.rule(rid, rid, 'stage', [t for _, t in out])


def per_owner(report, rid, items):
    """Report.per_record with the owner of each evidence text: a table or a record of a root list."""
    changed = set(report.changed)
    report.rule(rid, rid, 'record', [t for o, t in items if o in changed])
    report.rule(rid + '.baseline', rid, 'stage', [t for o, t in items if o not in changed])


def schema_rule(report, model):
    errors = schema_errors(model)
    items = [(schema_owner(model, p), f'{schema_owner(model, p)} {p}: {msg}') for p, msg in errors]
    per_owner(report, 'DS.S1', [(o, t) for o, t in items if o is not None])
    report.rule('DS.S1.root', 'DS.S1.root', 'stage', [f'{p}: {msg}' for (p, msg), (o, _) in zip(errors, items) if o is None])


def read_text(path, what):
    try:
        return Path(path).read_text()
    except OSError as e:
        raise SC.BadInput(f'{what} {path} cannot be read: {e.strerror}')


def contract_check(args, report):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a JSON object')
    up = Upstream.from_copies({s: args.upstream[s] for s in UPSTREAM if s in args.upstream})
    inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
    tooling = Tooling(SC.read_json(args.tooling, 'the tooling input')) if args.tooling else None
    markdown = read_text(args.markdown, 'the markdown') if args.markdown else None
    dbml = parse_dbml(read_text(args.dbml, 'the DBML')) if args.dbml else None
    drawing = SC.read_json(args.drawing, 'the drawing') if args.drawing else None
    report.source(SCHEMA_PATH, '', SC.sha256_bytes(SCHEMA))
    schema_rule(report, model)
    inputs = CheckInputs(inv=inv, tooling=tooling, dbml=dbml, markdown=markdown, drawing=drawing, copy_hash=SC.copy_sha256(args.copy))
    report_rules(report, evaluate(model, up, inputs))


def element_id(rid):
    """The ID of the element a change record lands on: the record ID without PREFIX. Only a database carries it."""
    return rid[len(PREFIX):] if rid.startswith(PREFIX) and SHARED_ID.match(rid[len(PREFIX):]) else rid


def bare_id_problems(records, problems):
    """The ID pattern line of a bare DB.<name> record, as a line that names the prefixed ID to write."""
    for r in records:
        rid = r.get('id') if isinstance(r, dict) else None
        if isinstance(rid, str) and SHARED_ID.match(rid):
            line = f'{rid}: the ID does not match {ID_PATTERN}'
            say = f'{rid}: write the record ID as {PREFIX}{rid}. The prefix keeps it apart from the ffbd data block {rid} in check T6'
            problems = [say if p == line else p for p in problems]
    return problems


def _record_apply_problems(r, root, jsonschema):
    if not isinstance(r, dict) or r.get('action', 'add') == 'retire' or not isinstance(r.get('body'), dict):
        return []
    rid = str(r.get('id'))
    eid = element_id(rid)
    kind = next((k for p, k in KINDS.items() if eid.startswith(p)), None)
    if kind is None:
        return []
    element = {**r['body'], 'id': eid}
    sub = {**root['definitions'][kind], 'definitions': root['definitions']}
    problems = [
        f"{rid}: field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message[:300]}"
        for e in sorted(jsonschema.Draft7Validator(sub).iter_errors(element), key=lambda e: [str(p) for p in e.absolute_path])
    ]
    mini = {k: [] for k in LISTS}
    mini[KIND_LIST[kind]].append(element)
    for rule, out in evaluate(mini, None, CheckInputs(rules=APPLY_RULES)).items():
        problems += [f'{rid}: {rule} {t}' for _, t in out] if isinstance(out, list) else []
    return problems


def contract_apply(records, args):
    """Shape, schema and the record rules that read one record alone. check runs the rest on the merged copy."""
    problems = bare_id_problems(records, SC.record_shape_problems(records, ID_PATTERN))
    jsonschema = SC.load_jsonschema()
    root = load_schema()
    for r in records:
        problems += _record_apply_problems(r, root, jsonschema)
    return problems


def contract_draw(args):
    model = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(model, dict) or not isinstance(model.get('tables'), list):
        raise SC.BadInput(f'the {ARTIFACT} file of the copy is not a data schema')
    try:
        dsl = er_dsl(model)
    except (KeyError, TypeError) as e:
        raise SC.BadInput(f'the data schema cannot be drawn: {type(e).__name__}: {e}')
    scene = SC.scene_from_ofk([('Data schema', dsl)], 'Data schema')
    lost = compare_ids(drawn_ids(model), scene_ids(scene), 'drawing')
    if lost:
        raise SC.BadInput('DS.R31: the drawing does not hold the IDs of the JSON: ' + '; '.join(lost[:5]))
    return scene


def stamp_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _build_parser():
    ap = argparse.ArgumentParser(prog='data_schema.py build')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--upstream', action='append', default=[], help='<stage>=<copy>, once for each of the five stages')
    ap.add_argument('--built-inventory')
    ap.add_argument('--tooling')
    ap.add_argument('--out-dir', required=True)
    return ap


def _prepare_build(args):
    paths = SC.upstream_paths(args.upstream)
    missing = [s for s in UPSTREAM if s not in paths]
    if missing:
        raise SC.BadInput('build needs --upstream ' + ' '.join(f'{s}=<copy>' for s in missing))
    if not args.tooling:
        raise SC.BadInput('build needs --tooling <the tooling input>, because the store engine comes from it')
    spec = SC.read_json(args.spec, 'the spec')
    up = Upstream.from_copies(paths)
    inv = Inventory(SC.read_json(args.built_inventory, 'the built inventory')) if args.built_inventory else None
    tooling = Tooling(SC.read_json(args.tooling, 'the tooling input'))
    stamp = stamp_now()
    outs = (Path(args.out_dir) / f'data-schema-v1-{stamp}.json', Path(args.out_dir) / f'data-schema-{stamp}.md',
            Path(args.out_dir) / f'data-schema-{stamp}.dbml')
    for p in outs:
        if p.exists():
            raise SC.BadInput(f'refusing to overwrite {p}')
    return spec, up, BuildOptions(inv=inv, tooling=tooling, stamp=stamp), outs


def _run_build(args):
    spec, up, opts, outs = _prepare_build(args)
    try:
        model = derive(spec, up, opts)
    except (KeyError, TypeError, AttributeError) as e:
        raise SC.BadInput(f'the spec does not have the spec format: {type(e).__name__}: {e}')
    text = json.dumps(model, indent=1, ensure_ascii=False) + '\n'
    written = json.loads(text)
    markdown, dbml = render_markdown(written), render_dbml(written)
    parsed = parse_dbml(dbml)
    export = evaluate(written, up, CheckInputs(inv=opts.inv, tooling=opts.tooling, dbml=parsed, markdown=markdown, rules=('DS.R18', 'DS.R29', 'DS.R30')))
    for rule, out in export.items():
        if isinstance(out, list) and out:
            raise BuildError(rule, '; '.join(t for _, t in out[:5]))
    for path, content in zip(outs, (text, markdown, dbml)):
        SC.write_new(str(path), content)
    return model, export, outs


def build(argv):
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        model, export, (out_json, out_md, out_dbml) = _run_build(args)
    except BuildError as e:
        print(f'FAIL {STAGE} build: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    tables = model['tables']
    print(f"PASS {STAGE} build: {len(tables)} tables, {sum(len(t['columns']) for t in tables)} columns, "
          f"{sum(len(t['foreign_keys']) for t in tables)} keys, {sum(len(t['indexes']) for t in tables)} indexes, "
          f"{len(model['cross_store_links'])} cross-store links. {out_json} {out_md} {out_dbml}")
    if isinstance(export['DS.R18'], NotRun):
        print(f"DS.R18 not run: {export['DS.R18'].reason}. The DBML is written unparsed, and check reports the rule as not run.")
    print(f'Next: data_schema.py check --copy {out_json} --report <report.json> --upstream <stage>=<copy>... --markdown {out_md} --dbml {out_dbml}')
    return SC.PASS


def other_commands(argv):
    if argv and argv[0] == 'build':
        return build(argv[1:])
    print('data_schema.py commands: build, check --copy, apply, draw. See the docstring.', file=sys.stderr)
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
    'APPLIES', 'APPLY_RULES', 'ARTIFACT', 'BuildError', 'BuildOptions', 'CHECKS', 'CHECK_FLAGS',
    'CheckInputs', 'Ctx', 'DBML_PACKAGE', 'ENGINE_TYPES', 'HERE', 'ID', 'ID_PATTERN', 'Inventory',
    'KEYWORDS', 'KINDS', 'LISTS', 'MANY', 'MODEL_SCHEMA', 'NotRun', 'PARSER', 'PERSONAL',
    'POSTGRES_TYPES', 'PREFIX', 'RULES', 'SC', 'SCHEMA', 'SCHEMA_PATH', 'SERIAL', 'SHARED_ID',
    'SPEC', 'SPEC_SCHEMA', 'SQL_ENGINES', 'STAGE', 'Tooling', 'UPSTREAM', 'Upstream',
    'bare_id_problems', 'build', 'cell', 'column_cites', 'compare_ids', 'contract_apply',
    'contract_check', 'contract_draw', 'dct', 'default_of', 'derive', 'drawn_ids', 'element_id',
    'er_dsl', 'evaluate', 'expr_names', 'flow_sort', 'groups', 'id_key', 'ids_of', 'in_list',
    'inline_unique', 'label', 'load_schema', 'lst', 'main', 'markdown_ids', 'md_rows', 'model_ids',
    'node', 'norm', 'other_commands', 'parse_dbml', 'parse_index_def', 'per_owner', 'q', 'qi',
    'read_text', 'render_dbml', 'render_markdown', 'report_rules', 'role_word', 'scene_ids',
    'schema_errors', 'schema_owner', 'schema_rule', 'singular', 'split_top', 'stamp_now',
    'strip_quoted', 'table', 'xid',
)


if __name__ == '__main__':
    raise SystemExit(main())
