#!/usr/bin/env python3
"""Build, export, and check a four-section interface-contract.json for a feature bundle.

Commands:
  interface_contract.py build  --spec <spec.json> [--upstream api-design=<copy>] --out-dir <dir> [--stamp <stamp>]
  interface_contract.py export --copy <copy> --out-dir <dir> [--stamp <stamp>]
  interface_contract.py check  --copy <copy> --report <report.json> [--markdown <md>] [--upstream api-design=<copy>] [--require-upstream]
  interface_contract.py apply  --manifest <m> --cr <id> --records <r.json> --out-dir <dir>
  interface_contract.py import-bundle --bundle <zip-or-dir> --report <report.json> [--allow-legacy-inspection]
  interface_contract.py draw   (not built; exits 2)
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import bundle_importer as BI  # noqa: E402
import stage_contract as SC  # noqa: E402
from ic_rules import (  # noqa: E402
    CONTRACT_SCHEMA_PATH,
    SPEC_SCHEMA,
    STAGE,
    STAMP_RE,
    _check_markdown_parity,
    _check_module_7c_contract,
    _eval_r2_route_schemas,
    _eval_r3_schema_strictness,
    _eval_r4_grants,
    _eval_r5_ui_hooks,
    _eval_r7_upstream,
    _index_api_design,
    _infer_upstream_error_statuses,
    _infer_upstream_success_status,
    _is_http,
    _load_api_design,
    _load_contract_doc,
    _load_schema,
    _now_stamp,
    _strip_meta,
    _walk_banned_assertions,
    contract_counts as contract_counts,
    render_markdown,
)


def _report_ambiguous_contract(report):
    report.rule("IC.R1", "IC.R1", "stage", ["ambiguous or unsupported interface contract schema"])
    for rid in ("IC.R2", "IC.R3", "IC.R4", "IC.R5"):
        report.per_record(rid, rid, [])
    report.rule("IC.R6", "IC.R6", "stage", [])
    report.rule("IC.R7", "IC.R7", "stage", [])
    report.not_run("IC.R8", "IC.R8", "stage", "skipped due to ambiguous schema")


def _eval_r1_schema(doc, schema, jsonschema):
    validator = jsonschema.Draft7Validator(SC.zod_view(schema))
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
    return [("/" + "/".join(str(p) for p in e.path) if e.path else "/") + f": {e.message}" for e in errors]


def _check_native_contract(doc, args, report):
    routes = doc.get("routes") if isinstance(doc.get("routes"), list) else []
    schemas = doc.get("schemas") if isinstance(doc.get("schemas"), dict) else {}
    gs = doc.get("grants_and_standins") if isinstance(doc.get("grants_and_standins"), dict) else {}
    r2_failures, route_ids = _eval_r2_route_schemas(routes, schemas)
    report.per_record("IC.R2", "IC.R2", r2_failures)
    report.per_record("IC.R3", "IC.R3", _eval_r3_schema_strictness(schemas))
    r4_failures, consumed_ids = _eval_r4_grants(gs, route_ids)
    report.per_record("IC.R4", "IC.R4", r4_failures)
    report.per_record("IC.R5", "IC.R5", _eval_r5_ui_hooks(doc))
    r6_failures = []
    _walk_banned_assertions(doc, "", r6_failures)
    report.rule("IC.R6", "IC.R6", "stage", r6_failures)
    _eval_r7_upstream((routes, schemas, consumed_ids), args, report)
    _check_markdown_parity(doc, args, report)


def check_contract(args, report):
    jsonschema, schema = SC.load_jsonschema(), _load_schema()
    report.source("skills/interface-contract/references/interface-contract.schema.json", sha256=SC.sha256_bytes(CONTRACT_SCHEMA_PATH))
    doc = _load_contract_doc(args.docs)
    if BI.has_ambiguous_contract_shape(doc):
        _report_ambiguous_contract(report)
        return
    if BI.is_module_7c_contract(doc):
        _check_module_7c_contract(doc, args, report)
        return
    report.rule("IC.R1", "IC.R1", "stage", _eval_r1_schema(doc, schema, jsonschema))
    _check_native_contract(doc, args, report)


def _validate_apply_record(r, validator):
    if r.get("action") == "retire" or r.get("kind") == "stage_effect":
        return []
    problems = [f"{r['id']}: {err.message}" for err in validator.iter_errors(r.get("body"))]
    body = r.get("body")
    if r["id"].startswith("IC.RT.") and isinstance(body, dict) and body.get("operation_id") != r["id"][len("IC.RT."):]:
        problems.append(f"{r['id']}: body operation_id {body.get('operation_id')!r} must equal the ID after IC.RT.")
    return problems


def validate_apply(records, args):
    problems = SC.record_shape_problems(
        records, id_pattern=r"^(IC\.RT\.[A-Za-z0-9._-]+|EFF\.interface-contract\.[A-Za-z0-9._-]+)$",
    )
    if problems:
        return problems
    jsonschema, schema = SC.load_jsonschema(), _load_schema()
    route_schema = SC.zod_view({"$schema": schema["$schema"], "definitions": schema["definitions"], "$ref": "#/definitions/route"})
    validator = jsonschema.Draft7Validator(route_schema)
    return [p for r in records for p in _validate_apply_record(r, validator)]


def _load_spec_doc(spec_path):
    if not os.path.isfile(spec_path):
        raise SC.BadInput(f"spec {spec_path} does not exist")
    try:
        with open(spec_path) as f:
            raw = json.load(f)
    except ValueError as e:
        raise SC.BadInput(f"spec {spec_path} is not JSON: {e}") from e
    if not isinstance(raw, dict) or raw.get("_schema") != SPEC_SCHEMA:
        raise SC.BadInput(f"spec _schema must be {SPEC_SCHEMA}")
    spec = _strip_meta(raw)
    for key in ("story_ids", "routes", "schemas", "grants_and_standins", "ui_hooks"):
        if key not in spec:
            raise SC.BadInput(f"spec is missing required key '{key}'")
    return spec


def _enrich_route_from_upstream(route, api_doc, up_ops):
    op_id = route["operation_id"]
    if op_id not in up_ops:
        raise SC.BadInput(f"route {op_id} does not exist in upstream api-design")
    up = up_ops[op_id]
    if "method" not in route:
        route["method"] = up["method"]
    elif route["method"] != up["method"]:
        raise SC.BadInput(f"route {op_id} method {route['method']} != upstream {up['method']}")
    if "path" not in route:
        route["path"] = up["path"]
    elif route["path"] != up["path"]:
        raise SC.BadInput(f"route {op_id} path {route['path']} != upstream {up['path']}")
    route.setdefault("success_status", _infer_upstream_success_status(up))
    route.setdefault("error_statuses", _infer_upstream_error_statuses(up, api_doc))


def _build_routes(spec_routes, api_doc, up_ops):
    routes = []
    for i, r in enumerate(spec_routes):
        if not isinstance(r, dict) or not isinstance(r.get("operation_id"), str) or not r["operation_id"]:
            raise SC.BadInput(f"routes/{i} must be an object with operation_id")
        route = dict(r)
        if api_doc is not None and _is_http(route):
            _enrich_route_from_upstream(route, api_doc, up_ops)
        route.setdefault("query_params", [])
        routes.append(route)
    return routes


def _write_contract_outputs(contract, out_dir, stamp):
    if stamp is not None and not STAMP_RE.match(stamp):
        raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
    stamp = stamp or _now_stamp()
    json_out = os.path.join(out_dir, f"interface-contract-{stamp}.json")
    md_out = os.path.join(out_dir, f"interface-contract-{stamp}.md")
    SC.write_new(json_out, json.dumps(contract, indent=2) + "\n")
    SC.write_new(md_out, render_markdown(contract))
    return json_out, md_out


def build_from_spec(spec_path, out_dir, opts=None):
    opts = opts or {}
    upstream = opts.get("upstream") or {}
    spec = _load_spec_doc(spec_path)
    api_doc = _load_api_design(upstream["api-design"]) if "api-design" in upstream else None
    up_ops = _index_api_design(api_doc)[0] if api_doc is not None else {}
    routes = _build_routes(spec["routes"], api_doc, up_ops)
    gs = dict(spec["grants_and_standins"])
    if api_doc is not None:
        for op_id in gs.get("consumed_operations", []):
            if op_id not in up_ops:
                raise SC.BadInput(f"consumed_operations {op_id} does not exist in upstream api-design")
    contract = {
        "contract_version": "1", "story_ids": spec["story_ids"], "routes": routes,
        "schemas": spec["schemas"], "grants_and_standins": gs, "ui_hooks": spec["ui_hooks"],
    }
    return _write_contract_outputs(contract, out_dir, opts.get("stamp"))


def _parse_other_args(argv):
    parser = argparse.ArgumentParser(prog="interface_contract.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p_build = sub.add_parser("build")
    p_build.add_argument("--spec", required=True)
    p_build.add_argument("--upstream", action="append", default=[])
    p_build.add_argument("--out-dir", required=True)
    p_build.add_argument("--stamp", default=None)
    p_exp = sub.add_parser("export")
    p_exp.add_argument("--copy", required=True)
    p_exp.add_argument("--out-dir", required=True)
    p_exp.add_argument("--stamp", default=None)
    p_imp = sub.add_parser("import-bundle")
    p_imp.add_argument("--bundle", required=True)
    p_imp.add_argument("--report", required=True)
    p_imp.add_argument("--allow-legacy-inspection", action="store_true", default=False)
    try:
        return parser.parse_args(argv)
    except SystemExit:
        return None


def _cmd_build(args):
    up = {}
    for item in args.upstream:
        if "=" not in item:
            raise SC.BadInput(f"--upstream takes <stage>=<copy>, got {item!r}")
        k, v = item.split("=", 1)
        up[k] = v
    json_out, md_out = build_from_spec(args.spec, args.out_dir, {"stamp": args.stamp, "upstream": up})
    print(f"PASS {STAGE} build: {json_out} {md_out}")
    return SC.PASS


def _cmd_export(args):
    doc = _load_contract_doc(SC.copy_docs(args.copy))
    stamp = args.stamp or _now_stamp()
    if not STAMP_RE.match(stamp):
        raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
    md_out = os.path.join(args.out_dir, f"interface-contract-{stamp}.md")
    SC.write_new(md_out, render_markdown(doc))
    print(f"PASS {STAGE} export: {md_out}")
    return SC.PASS


def _cmd_import_bundle(args):
    bundle_rep = BI.inspect_bundle(args.bundle, walk_banned_assertions=_walk_banned_assertions)
    if args.allow_legacy_inspection and bundle_rep["format_validity"]["contract_version"] == "1":
        if not bundle_rep["format_validity"]["errors"] and bundle_rep["cross_file_agreement"]["ok"]:
            bundle_rep["verdict"] = "pass"
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    with open(args.report, "w") as f:
        json.dump(bundle_rep, f, indent=2)
        f.write("\n")
    if bundle_rep["verdict"] == "pass":
        print(f"PASS {STAGE} import-bundle: {args.report}")
        return SC.PASS
    print(f"FAIL {STAGE} import-bundle: {args.report}", file=sys.stderr)
    return SC.FAIL


def other_commands(argv):
    args = _parse_other_args(argv)
    if args is None:
        return SC.BAD_INPUT
    handlers = {"build": _cmd_build, "export": _cmd_export, "import-bundle": _cmd_import_bundle}
    try:
        return handlers[args.command](args)
    except SC.BadInput as e:
        print(f"BAD INPUT {STAGE} {args.command}: {e}", file=sys.stderr)
        return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=validate_apply,
    check=check_contract,
    draw=None,
    other_commands=other_commands,
    check_flags=(
        ("--markdown", {"default": None}),
        ("--require-upstream", {"action": "store_true", "default": False}),
        ("--allow-legacy-inspection", {"action": "store_true", "default": False}),
    ),
    schema_files=(CONTRACT_SCHEMA_PATH,),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
