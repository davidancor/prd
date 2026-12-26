#!/usr/bin/env python3
"""prd:api-design. Build the API design of one service from a spec and nine upstream copies, then export and check it.

  api_design.py build  --spec <spec.json> --upstream <stage>=<copy>... [--built-handlers <file>] [--tooling <file>]
                       --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
  api_design.py export --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
  api_design.py check  --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                       [--openapi <file>] [--markdown <file>] [--built-handlers <file>] [--tooling <file>]
  api_design.py apply  --manifest <m> --cr <id> --records <records.json> --out-dir <plans>

The upstream stages are interface-matrix, class-model, use-cases, data-flows, decomposition, n2, fmea, requirements
and decision-network. build writes api-design-v1-<stamp>.json, then openapi-<stamp>.json and api-design-<stamp>.md
from that JSON alone. When a step fails it writes nothing and names the failing rule. draw is not built: the
OpenAPI file and the markdown are the views. The rules are listed in ../references/checks.md.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with a Python that has jsonschema.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from api_build import (  # noqa: E402
    BuildOptions, applies, build_doc, check_spec_types, flow_fields, group_flows,
    make_field, type_of_attribute, type_of_flow_field,
)
from api_export import (  # noqa: E402
    MD_SECTIONS, doc_validator, export, field_json, idem_text, markdown, markdown_ids,
    md_cell, md_table, oas_problems, oas_validator, object_schema, openapi_doc,
    ref_problems, schema_items, schema_problems, scheme_key,
)
from api_rules_audit import (  # noqa: E402
    CHECKS, evaluate, transport_has_source, write_states_idempotency,
)
from api_rules_core import (  # noqa: E402
    CheckInputs, Ctx, create_answers_201, operation_id_is_camel_case,
    path_parameters_are_declared, success_status_follows_method,
    write_has_request_fields,
)
from api_upstream import (  # noqa: E402
    ARTIFACT, BODY, BuildError, DOC_SCHEMA, DOMAIN, FLOW_TYPES, HERE, ID_PATTERN,
    LISTS, NotRun, OAS_PATH, OAS_SCHEMA, OAS_SHA256, OAS_URL, PARAM, PERSONAL,
    REF, RULES, SC, SCHEMA, SCHEMA_PATH, SPEC_SCHEMA, STAGE, STAMP, SUCCESS,
    UPSTREAM, UcRef, Upstream, UseCases, WHEN_KEYS, WRITES, camel, dct, id_key,
    is_process, load_jsonschema, lst, parse_uc_ref, pascal, pointer, read_built,
    slug, stamp_now, stamp_of, strs, tooling_ids, uc_item_key, uc_key, uc_sort,
    use_case_ids, walk_ids,
)

KINDS = types.MappingProxyType({
    'API.': 'operation', 'SC.': 'schema', 'ERR.': 'error', 'AUTH.': 'auth_scheme',
    'AC.': 'adapter_call', 'EX.': 'exclusion', 'NA.': 'non_api_interface',
})
APPLY_OP_RULES = (
    ('API.R8', operation_id_is_camel_case), ('API.R12', path_parameters_are_declared),
    ('API.R13', write_has_request_fields), ('API.R15', success_status_follows_method),
    ('API.R16', create_answers_201), ('API.R38', write_states_idempotency),
    ('API.R43', transport_has_source),
)
CHECK_FLAGS = (('--openapi', {}), ('--markdown', {}), ('--built-handlers', {}), ('--tooling', {}))


def owner(evidence):
    m = re.match(r'[^:\s]+', str(evidence))
    return m.group(0) if m else str(evidence)


def report_rules(report, results):
    changed = set(report.changed)
    for rid, v in results.items():
        cls = RULES[rid]
        if isinstance(v, NotRun):
            report.not_run(rid, rid, cls, v.reason)
        elif cls == 'record':
            report.rule(rid, rid, 'record', [e for e in v if owner(e) in changed])
            report.rule(rid + '.baseline', rid, 'stage', [e for e in v if owner(e) not in changed])
        else:
            report.rule(rid, rid, 'stage', v)


def _read_optional_md(path):
    if not path:
        return None
    try:
        return Path(path).read_text()
    except OSError as e:
        raise SC.BadInput(f'--markdown {path} cannot be read: {e.strerror}')


def contract_check(args, report):
    load_jsonschema()
    doc = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(doc, dict):
        raise SC.BadInput('the API design file must be a JSON object')
    up = Upstream.from_copies(args.upstream)
    oas = SC.read_json(args.openapi, '--openapi') if args.openapi else None
    md = _read_optional_md(args.markdown)
    built = SC.read_json(args.built_handlers, '--built-handlers') if args.built_handlers else None
    tooling = SC.read_json(args.tooling, '--tooling') if args.tooling else None
    report.source(SCHEMA_PATH, '', SC.sha256_bytes(SCHEMA))
    report.source(OAS_PATH, OAS_URL, OAS_SHA256)
    results = evaluate(doc, up, CheckInputs(openapi=oas, markdown=md, built=built, tooling=tooling))
    report_rules(report, results)
    for rid, v in results.items():
        if not isinstance(v, NotRun):
            for e in v[:8]:
                print(f'{rid} {e}')


def _apply_op_rules(rid, body):
    one = {'operations': [body], 'schemas': [], 'errors': [], 'auth_schemes': []}
    x, problems = Ctx(one, None), []
    for rule, fn in APPLY_OP_RULES:
        try:
            if fn(x):
                problems.append(f'{rid}: {rule} fails')
        except Exception as e:  # noqa: BLE001
            problems.append(f'{rid}: {rule} cannot read the record: {e.__class__.__name__}')
    return problems


def _record_apply_problems(r, schema, js):
    if not isinstance(r, dict) or r.get('action') == 'retire' or r.get('kind') == 'stage_effect':
        return []
    rid = str(r.get('id', ''))
    if rid.startswith('EFF.'):
        return []
    body = {**dct(r.get('body')), 'id': rid}
    if rid.startswith('RN.'):
        ok = re.fullmatch(r'[a-z][a-z0-9-]*', str(body.get('word', '')))
        return [] if ok else [f'{rid}: a resource name record holds word, lower case words joined by hyphens']
    kind = next((k for p, k in KINDS.items() if rid.startswith(p)), None)
    if kind is None:
        return []
    v = js.Draft7Validator({**schema['definitions'][kind], 'definitions': schema['definitions']})
    problems = [f"{rid}: field {pointer(list(e.absolute_path))}: {e.message[:200]}"
                for e in sorted(v.iter_errors(body), key=lambda e: [str(p) for p in e.absolute_path])]
    if kind == 'operation':
        problems += _apply_op_rules(rid, body)
    if kind == 'schema' and any(not (dct(f).get('attribute') or dct(f).get('association') or dct(f).get('transport')) for f in lst(body.get('fields'))):
        problems.append(f'{rid}: API.R36 a field cites no attribute or association and gives no transport reason')
    return problems


def contract_apply(records, args):
    """Problems of the records of one change. Each record meets its schema and the rules that read no other record."""
    js = load_jsonschema()
    with open(SCHEMA) as f:
        schema = SC.zod_view(json.load(f))
    problems = SC.record_shape_problems(records, ID_PATTERN)
    for r in records:
        problems += _record_apply_problems(r, schema, js)
    return problems


def _build_parser():
    ap = argparse.ArgumentParser(prog='api_design.py build')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--upstream', action='append', default=[])
    ap.add_argument('--built-handlers')
    ap.add_argument('--tooling')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp')
    return ap


def _prepare_and_build(a):
    load_jsonschema()
    stamp = stamp_of(a.stamp)
    spec = SC.read_json(a.spec, '--spec')
    up = Upstream.from_copies(SC.upstream_paths(a.upstream))
    built = SC.read_json(a.built_handlers, '--built-handlers') if a.built_handlers else None
    tooling = SC.read_json(a.tooling, '--tooling') if a.tooling else None
    if tooling is not None:
        tooling_ids(tooling)
    out = os.path.join(a.out_dir, f'api-design-v1-{stamp}.json')
    targets = (out, os.path.join(a.out_dir, f'openapi-{stamp}.json'), os.path.join(a.out_dir, f'api-design-{stamp}.md'))
    for p in targets:
        if os.path.exists(p):
            raise SC.BadInput(f'refusing to overwrite {p}')
    doc = build_doc(spec, up, BuildOptions(built=built, tooling=tooling, stamp=stamp))
    SC.write_new(out, json.dumps(doc, indent=1, ensure_ascii=False) + '\n')
    export(doc, a.out_dir, stamp)
    return doc, targets


def build(argv):
    try:
        a = _build_parser().parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        doc, targets = _prepare_and_build(a)
    except BuildError as e:
        print(f'FAIL {STAGE} build: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    print(f"PASS {STAGE} build: {len(doc['operations'])} operations, {len(doc['schemas'])} schemas, {len(doc['errors'])} errors. "
          + ' '.join(targets))
    return SC.PASS


def cmd_export(argv):
    ap = argparse.ArgumentParser(prog='api_design.py export')
    ap.add_argument('--copy', required=True)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        load_jsonschema()
        doc = SC.one_doc(SC.copy_docs(a.copy), ARTIFACT)
        paths = export(doc, a.out_dir, stamp_of(a.stamp))
    except BuildError as e:
        print(f'FAIL {STAGE} export: {e.rule} {e}. Nothing written.')
        return SC.FAIL
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} export: {e}', file=sys.stderr)
        return SC.BAD_INPUT
    print(f'PASS {STAGE} export: ' + ' '.join(paths))
    return SC.PASS


def other_commands(argv):
    if argv and argv[0] == 'build':
        return build(argv[1:])
    if argv and argv[0] == 'export':
        return cmd_export(argv[1:])
    print(__doc__, file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=str(Path(__file__).resolve()),
    apply=contract_apply,
    check=contract_check,
    draw=None,
    other_commands=other_commands,
    check_flags=CHECK_FLAGS,
    schema_files=(str(SCHEMA), str(OAS_SCHEMA)),
)


def main(argv=None):
    return SC.run(SPEC, argv)


__all__ = (
    'APPLY_OP_RULES', 'ARTIFACT', 'BODY', 'BuildError', 'BuildOptions', 'CHECKS', 'CHECK_FLAGS',
    'CheckInputs', 'Ctx', 'DOC_SCHEMA', 'DOMAIN', 'FLOW_TYPES', 'HERE', 'ID_PATTERN', 'KINDS',
    'LISTS', 'MD_SECTIONS', 'NotRun', 'OAS_PATH', 'OAS_SCHEMA', 'OAS_SHA256', 'OAS_URL', 'PARAM',
    'PERSONAL', 'REF', 'RULES', 'SC', 'SCHEMA', 'SCHEMA_PATH', 'SPEC', 'SPEC_SCHEMA', 'STAGE',
    'STAMP', 'SUCCESS', 'UPSTREAM', 'UcRef', 'Upstream', 'UseCases', 'WHEN_KEYS', 'WRITES',
    'applies', 'build', 'build_doc', 'camel', 'check_spec_types', 'cmd_export', 'contract_apply',
    'contract_check', 'dct', 'doc_validator', 'evaluate', 'export', 'field_json', 'flow_fields',
    'group_flows', 'id_key', 'idem_text', 'is_process', 'load_jsonschema', 'lst', 'main',
    'make_field', 'markdown', 'markdown_ids', 'md_cell', 'md_table', 'oas_problems',
    'oas_validator', 'object_schema', 'openapi_doc', 'other_commands', 'owner', 'parse_uc_ref',
    'pascal', 'pointer', 'read_built', 'ref_problems', 'report_rules', 'schema_items',
    'schema_problems', 'scheme_key', 'slug', 'stamp_now', 'stamp_of', 'strs', 'tooling_ids',
    'type_of_attribute', 'type_of_flow_field', 'uc_item_key', 'uc_key', 'uc_sort', 'use_case_ids',
    'walk_ids',
)


if __name__ == '__main__':
    sys.exit(main())
