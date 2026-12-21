#!/usr/bin/env python3
"""Build, export, and check a four-section interface-contract.json for a feature bundle.

Commands:
  interface_contract.py build  --spec <spec.json> [--upstream api-design=<copy>] --out-dir <dir> [--stamp <stamp>]
  interface_contract.py export --copy <copy> --out-dir <dir> [--stamp <stamp>]
  interface_contract.py check  --copy <copy> --report <report.json> [--markdown <md>] [--upstream api-design=<copy>] [--require-upstream]
  interface_contract.py apply  --manifest <m> --cr <id> --records <r.json> --out-dir <dir>
  interface_contract.py draw   (not built; exits 2)
"""
import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import stage_contract as SC
import bundle_importer as BI

STAGE = "interface-contract"
SPEC_SCHEMA = "prd.interface-contract-spec.v1"
CONTRACT_SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "interface-contract.schema.json")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
WRITE_METHODS = ("POST", "PUT", "PATCH")
PRINCIPAL_RE = re.compile(r"^[a-z][a-z0-9_-]*:[a-z0-9][a-z0-9._-]*$")
TEST_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")

BANNED_ASSERTION_KEYS = frozenset({
    "expected_behavior",
    "assert",
    "assertions",
    "given_when_then",
    "must_return_when",
    "test_case",
    "test_cases",
    "verification_steps",
})
BANNED_ASSERTION_PHRASES = (
    re.compile(r"\bmust\s+return\s+when\b", re.IGNORECASE),
    re.compile(r"\bshould\s+fail\s+when\b", re.IGNORECASE),
    re.compile(r"\bshould\s+return\s+when\b", re.IGNORECASE),
    re.compile(r"\bassert\s+that\b", re.IGNORECASE),
    re.compile(r"\bgiven\b.+\bwhen\b.+\bthen\b", re.IGNORECASE),
)

STANDIN_REQUIRED_KEYS = (
    "name",
    "method",
    "path",
    "content_type",
    "request_fields",
    "response_fields",
)


def _is_http(entry):
    return entry.get("kind", "http") == "http"


def _now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _require_jsonschema():
    try:
        import jsonschema
    except ImportError as e:
        raise SC.BadInput(f"jsonschema module is required: {e}")
    return jsonschema


def _load_schema():
    with open(CONTRACT_SCHEMA_PATH) as f:
        return json.load(f)


def _load_contract_doc(docs):
    if len(docs) == 1:
        return next(iter(docs.values()))
    return SC.one_doc(docs, "interface-contract*.json")


def _load_api_design(copy_path):
    docs = SC.copy_docs(copy_path)
    if len(docs) == 1:
        doc = next(iter(docs.values()))
    else:
        doc = SC.one_doc(docs, "api-design-v1*.json")
    if not isinstance(doc, dict) or not isinstance(doc.get("operations"), list):
        raise SC.BadInput(f"upstream api-design at {copy_path} has no operations list")
    return doc


def _index_api_design(api_doc):
    ops = {}
    for op in api_doc.get("operations", []):
        if isinstance(op, dict) and isinstance(op.get("id"), str):
            ops[op["id"]] = op
    schemas = {}
    for sc in api_doc.get("schemas", []):
        if isinstance(sc, dict):
            if isinstance(sc.get("id"), str):
                schemas[sc["id"]] = sc
            if isinstance(sc.get("name"), str):
                schemas[sc["name"]] = sc
    return ops, schemas


def _infer_upstream_success_status(op):
    if isinstance(op.get("success_status"), int):
        return op["success_status"]
    resp = op.get("response")
    if isinstance(resp, dict) and isinstance(resp.get("status"), int):
        return resp["status"]
    responses = op.get("responses")
    if isinstance(responses, list):
        for entry in responses:
            if isinstance(entry, dict) and isinstance(entry.get("status"), int) and 200 <= entry["status"] < 300:
                return entry["status"]
    method = str(op.get("method", "GET")).upper()
    return 201 if method == "POST" else 200


def _infer_upstream_error_statuses(op, api_doc):
    if isinstance(op.get("error_statuses"), list) and all(isinstance(x, int) for x in op["error_statuses"]):
        return sorted(set(op["error_statuses"]))
    err_by_id = {
        e["id"]: e["http_status"]
        for e in api_doc.get("errors", [])
        if isinstance(e, dict) and isinstance(e.get("id"), str) and isinstance(e.get("http_status"), int)
    }
    statuses = []
    for err_ref in op.get("errors", []):
        if isinstance(err_ref, str) and err_ref in err_by_id:
            statuses.append(err_by_id[err_ref])
        elif isinstance(err_ref, int):
            statuses.append(err_ref)
    return sorted(set(statuses))


def _strip_meta(obj):
    if isinstance(obj, dict):
        return {k: _strip_meta(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_meta(v) for v in obj]
    return obj


def _normalize_ui_pages(ui_hooks):
    if ui_hooks is None:
        return []
    if isinstance(ui_hooks, dict):
        return [ui_hooks]
    if isinstance(ui_hooks, list):
        return [p for p in ui_hooks if isinstance(p, dict)]
    return []


def contract_counts(doc):
    if BI.is_module_7c_contract(doc):
        return BI.module_7c_counts(doc)
    routes = doc.get("routes") if isinstance(doc.get("routes"), list) else []
    schemas = doc.get("schemas") if isinstance(doc.get("schemas"), dict) else {}
    gs = doc.get("grants_and_standins") if isinstance(doc.get("grants_and_standins"), dict) else {}
    principals = gs.get("principals") if isinstance(gs.get("principals"), list) else []
    standins = gs.get("standin_endpoints") if isinstance(gs.get("standin_endpoints"), list) else []
    events = gs.get("event_types") if isinstance(gs.get("event_types"), list) else []
    pages = _normalize_ui_pages(doc.get("ui_hooks"))
    return {
        "routes": len(routes),
        "schemas": len(schemas),
        "principals": len(principals),
        "standin_endpoints": len(standins),
        "event_types": len(events),
        "ui_hook_pages": len(pages),
    }


def render_markdown(doc):
    if BI.is_module_7c_contract(doc):
        return BI.render_module_7c_markdown(doc)
    c = contract_counts(doc)
    stories = ", ".join(doc.get("story_ids", []))
    lines = [
        f"# Interface contract ({stories})",
        "",
        (
            f"Counts: routes={c['routes']}, schemas={c['schemas']}, "
            f"principals={c['principals']}, standin_endpoints={c['standin_endpoints']}, "
            f"event_types={c['event_types']}, ui_hook_pages={c['ui_hook_pages']}"
        ),
        "",
        "## Routes",
        "",
        "| Operation | Method | Path | Success | Errors | Existing |",
        "|---|---|---|---|---|---|",
    ]
    for r in doc.get("routes", []):
        errs = ", ".join(str(x) for x in r.get("error_statuses", []))
        existing = "yes" if r.get("existing") else "no"
        method = r.get("method", "") if _is_http(r) else r["kind"]
        target = r.get("path", "") if r.get("kind") != "script" else r.get("command", "")
        lines.append(
            f"| `{r.get('operation_id', '')}` | `{method}` | `{target}` | "
            f"{r.get('success_status', '')} | {errs} | {existing} |"
        )
    lines.extend(["", "## Schemas", ""])
    for name, sc in doc.get("schemas", {}).items():
        req = ", ".join(sc.get("required", [])) or "none"
        nul = ", ".join(sc.get("nullable", [])) or "none"
        strict = str(sc["strict"]).lower() if "strict" in sc else "unset"
        lines.append(f"### `{name}`")
        lines.append("")
        lines.append(f"- strict: `{strict}`")
        lines.append(f"- required: {req}")
        lines.append(f"- nullable: {nul}")
        lines.append("")
        lines.append("| Field | Type |")
        lines.append("|---|---|")
        for field, ftype in sc.get("properties", {}).items():
            ftext = json.dumps(ftype) if not isinstance(ftype, str) else ftype
            lines.append(f"| `{field}` | `{ftext}` |")
        lines.append("")

    gs = doc.get("grants_and_standins", {})
    lines.extend(["## Grants and stand-ins", ""])
    consumed = gs.get("consumed_operations", [])
    if consumed:
        lines.append("Consumed operations: " + ", ".join(f"`{op}`" for op in consumed))
        lines.append("")
    lines.extend([
        "| Principal | Operations | Admission |",
        "|---|---|---|",
    ])
    for p in gs.get("principals", []):
        ops = ", ".join(f"`{o}`" for o in p.get("operations", []))
        lines.append(f"| `{p.get('principal', '')}` | {ops} | `{p.get('admission', '')}` |")
    lines.append("")
    if gs.get("standin_endpoints"):
        lines.extend([
            "### Stand-in endpoints",
            "",
            "| Name | Method | Path | Content-Type |",
            "|---|---|---|---|",
        ])
        for st in gs["standin_endpoints"]:
            lines.append(
                f"| `{st.get('name', '')}` | `{st.get('method', st.get('kind', ''))}` | "
                f"`{st.get('path', '')}` | `{st.get('content_type', '')}` |"
            )
        lines.append("")
    events = ", ".join(f"`{e}`" for e in gs.get("event_types", [])) or "none"
    lines.append(f"Event types: {events}")
    lines.append("")

    lines.extend(["## UI hooks", ""])
    pages = _normalize_ui_pages(doc.get("ui_hooks"))
    if not pages:
        lines.append("None.")
    else:
        for pg in pages:
            lines.append(f"### `{pg.get('page', '')}`")
            lines.append("")
            lines.append("| Hook | Value | Kind |")
            lines.append("|---|---|---|")
            for k, v in pg.get("test_ids", {}).items():
                lines.append(f"| `{k}` | `{v}` | `data-testid` |")
            for k, v in pg.get("required_labels", {}).items():
                lines.append(f"| `{k}` | `{v}` | `label` |")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _is_nullable_type(ftype):
    if isinstance(ftype, str):
        return "|null" in ftype.replace(" ", "").lower() or ftype.strip().lower() == "null"
    if isinstance(ftype, list):
        return any(item is None for item in ftype)
    return False


def _base_type_family(ftype):
    if isinstance(ftype, list):
        return "enum"
    if isinstance(ftype, dict):
        return "object"
    if not isinstance(ftype, str):
        return "unknown"
    raw = ftype.strip().lower()
    parts = [p.strip() for p in raw.split("|") if p.strip() != "null"]
    if not parts:
        return "null"
    primary = parts[0]
    if primary.endswith("[]") or primary == "array":
        return "array"
    if primary in ("string", "iso8601", "uuid", "url", "email", "date", "datetime", "text", "base64"):
        return "string"
    if primary in ("int", "integer", "number", "float", "decimal"):
        return "number"
    if primary in ("bool", "boolean"):
        return "boolean"
    if primary in ("object", "json", "record", "map"):
        return "object"
    return primary


def _upstream_field_family(field_def):
    if field_def.get("array"):
        return "array"
    if field_def.get("enum"):
        return "enum"
    t = field_def.get("type")
    if not isinstance(t, str) or not t:
        return None
    return _base_type_family(t)


def _walk_banned_assertions(node, pointer, hits):
    if isinstance(node, dict):
        for k, v in node.items():
            sub = f"{pointer}/{k}"
            if k.lower() in BANNED_ASSERTION_KEYS:
                hits.append(f"{sub}: banned key {k}")
            _walk_banned_assertions(v, sub, hits)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _walk_banned_assertions(item, f"{pointer}/{i}", hits)
    elif isinstance(node, str):
        for pat in BANNED_ASSERTION_PHRASES:
            if pat.search(node):
                hits.append(f"{pointer}: banned assertion phrase")
                break


def _load_openapi_or_api_design(copy_path):
    docs = SC.copy_docs(copy_path)
    if len(docs) == 1:
        doc = next(iter(docs.values()))
    else:
        for pat in ("openapi*.json", "api-design*.json"):
            try:
                doc = SC.one_doc(docs, pat)
                break
            except SC.BadInput:
                doc = None
        if doc is None:
            raise SC.BadInput(f"upstream api copy at {copy_path} holds no openapi or api-design JSON")
    if not isinstance(doc, dict):
        raise SC.BadInput(f"upstream api copy at {copy_path} is not a JSON object")
    return doc


def _check_module_7c_contract(doc, args, report):
    openapi_doc = None
    up_copy = args.upstream.get("openapi") or args.upstream.get("api-design")
    if up_copy is not None:
        cand = _load_openapi_or_api_design(up_copy)
        if isinstance(cand.get("paths"), dict):
            openapi_doc = cand
        elif isinstance(cand.get("operations"), list):
            # Convert prd api-design operations list into a minimal OpenAPI paths map for bidirectional comparison.
            paths = {}
            for op in cand["operations"]:
                if isinstance(op, dict) and isinstance(op.get("path"), str) and isinstance(op.get("method"), str):
                    paths.setdefault(op["path"], {})[op["method"].lower()] = {
                        "operationId": op.get("id"),
                    }
            openapi_doc = {"paths": paths}

    handler_inventory = None
    if args.upstream.get("handler-inventory"):
        inv_docs = SC.copy_docs(args.upstream["handler-inventory"])
        inv_doc = next(iter(inv_docs.values()))
        if isinstance(inv_doc, dict) and isinstance(inv_doc.get("handlers"), list):
            handler_inventory = [str(x) for x in inv_doc["handlers"]]
        elif isinstance(inv_doc, list):
            handler_inventory = [str(x) for x in inv_doc]

    res = BI.evaluate_module_7c_contract(
        doc,
        openapi_doc=openapi_doc,
        handler_inventory=handler_inventory,
        allow_legacy_inspection=getattr(args, "allow_legacy_inspection", False),
        walk_banned_assertions=_walk_banned_assertions,
    )

    report.rule("IC.R1", "IC.R1", "stage", res["r1"])
    report.per_record("IC.R2", "IC.R2", res["r2"])
    report.per_record("IC.R3", "IC.R3", res["r3"])
    report.per_record("IC.R4", "IC.R4", res["r4"])
    report.per_record("IC.R5", "IC.R5", res["r5"])
    report.rule("IC.R6", "IC.R6", "stage", res["r6"])

    if up_copy is None and getattr(args, "require_upstream", False):
        if res["r7"]:
            report.rule("IC.R7", "IC.R7", "stage", res["r7"])
        else:
            report.not_run("IC.R7", "IC.R7", "stage", "missing --upstream openapi or api-design")
    else:
        report.rule("IC.R7", "IC.R7", "stage", res["r7"])

    md_path = getattr(args, "markdown", None)
    if not md_path:
        report.not_run("IC.R8", "IC.R8", "stage", "missing --markdown")
    elif not os.path.isfile(md_path):
        report.not_run("IC.R8", "IC.R8", "stage", f"markdown file {md_path} does not exist")
    else:
        with open(md_path) as f:
            md_text = f.read()
        expected = BI.module_7c_counts(doc)
        expected_line = (
            f"Counts: routes={expected['routes']}, schemas={expected['schemas']}, "
            f"principals={expected['principals']}, standin_endpoints={expected['standin_endpoints']}, "
            f"event_types={expected['event_types']}, ui_hook_pages={expected['ui_hook_pages']}"
        )
        r8_failures = [] if expected_line in md_text else [f"markdown counts line does not match '{expected_line}'"]
        report.rule("IC.R8", "IC.R8", "stage", r8_failures)


def check_contract(args, report):
    jsonschema = _require_jsonschema()
    schema = _load_schema()
    report.source("skills/interface-contract/references/interface-contract.schema.json",
                  sha256=SC.sha256_bytes(CONTRACT_SCHEMA_PATH))

    doc = _load_contract_doc(args.docs)
    if BI.has_ambiguous_contract_shape(doc):
        report.rule("IC.R1", "IC.R1", "stage", ["ambiguous or unsupported interface contract schema"])
        for rid, cls in (("IC.R2", "record"), ("IC.R3", "record"), ("IC.R4", "record"), ("IC.R5", "record")):
            report.per_record(rid, rid, [])
        report.rule("IC.R6", "IC.R6", "stage", [])
        report.rule("IC.R7", "IC.R7", "stage", [])
        report.not_run("IC.R8", "IC.R8", "stage", "skipped due to ambiguous schema")
        return
    if BI.is_module_7c_contract(doc):
        _check_module_7c_contract(doc, args, report)
        return

    # IC.R1: Schema validation through zod_view.
    validator = jsonschema.Draft7Validator(SC.zod_view(schema))
    r1_failures = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.path)):
        ptr = "/" + "/".join(str(p) for p in err.path) if err.path else "/"
        r1_failures.append(f"{ptr}: {err.message}")
    report.rule("IC.R1", "IC.R1", "stage", r1_failures)

    routes = doc.get("routes") if isinstance(doc.get("routes"), list) else []
    schemas = doc.get("schemas") if isinstance(doc.get("schemas"), dict) else {}
    gs = doc.get("grants_and_standins") if isinstance(doc.get("grants_and_standins"), dict) else {}

    # IC.R2: Route-to-schema completeness for non-existing routes.
    r2_failures = []
    route_ids = set()
    for r in routes:
        if not isinstance(r, dict):
            continue
        op_id = r.get("operation_id")
        if isinstance(op_id, str) and op_id:
            route_ids.add(op_id)
        if r.get("existing") is True or not _is_http(r):
            continue
        if not isinstance(op_id, str) or not op_id:
            continue
        status = r.get("success_status")
        resp_key = f"{op_id}.response.{status}"
        resp_sc = schemas.get(resp_key)
        missing = False
        if not isinstance(resp_sc, dict) or not isinstance(resp_sc.get("properties"), dict) or not resp_sc["properties"]:
            missing = True
        method = str(r.get("method", "")).upper()
        if method in WRITE_METHODS:
            req_key = f"{op_id}.request"
            req_sc = schemas.get(req_key)
            if not isinstance(req_sc, dict) or not isinstance(req_sc.get("properties"), dict) or not req_sc["properties"]:
                missing = True
        if missing:
            r2_failures.append(op_id)
    report.per_record("IC.R2", "IC.R2", r2_failures)

    # IC.R3: Strictness, required, and nullability explicit on every schema.
    r3_failures = []
    for skey, sc in schemas.items():
        if not isinstance(sc, dict):
            r3_failures.append(skey)
            continue
        props = sc.get("properties")
        req = sc.get("required")
        nul = sc.get("nullable", [])
        bad = False
        if not isinstance(props, dict) or not props:
            bad = True
        if not isinstance(req, list) or not isinstance(nul, list):
            bad = True
        if not bad:
            if any(k not in props for k in req):
                bad = True
            if any(k not in props for k in nul):
                bad = True
            if any(not _is_nullable_type(props[k]) for k in nul if k in props):
                bad = True
        if skey.endswith(".request") and not isinstance(sc.get("strict"), bool):
            bad = True
        if bad:
            r3_failures.append(skey)
    report.per_record("IC.R3", "IC.R3", r3_failures)

    # IC.R4: Principal grants, consumed_operations, and strict standin_endpoints shape.
    r4_failures = []
    consumed = gs.get("consumed_operations", [])
    consumed_ids = set(x for x in consumed if isinstance(x, str) and x) if isinstance(consumed, list) else set()
    allowed_ops = route_ids | consumed_ids
    for i, p in enumerate(gs.get("principals", []) if isinstance(gs.get("principals"), list) else []):
        if not isinstance(p, dict):
            r4_failures.append(f"principal:{i}")
            continue
        pname = p.get("principal", "")
        ops = p.get("operations", [])
        bad = False
        if not isinstance(pname, str) or not PRINCIPAL_RE.match(pname):
            bad = True
        if not isinstance(ops, list) or not ops:
            bad = True
        elif any(o not in allowed_ops for o in ops):
            bad = True
        if bad:
            r4_failures.append(f"principal:{pname or i}")

    for i, st in enumerate(gs.get("standin_endpoints", []) if isinstance(gs.get("standin_endpoints"), list) else []):
        if not isinstance(st, dict):
            r4_failures.append(f"standin:{i}")
            continue
        sname = st.get("name", "")
        bad = False
        if not isinstance(sname, str) or not sname.strip():
            bad = True
        if st.get("kind") == "file":
            for key in ("path", "schema"):
                if not isinstance(st.get(key), str) or not st[key].strip():
                    bad = True
        else:
            if any(k not in st for k in STANDIN_REQUIRED_KEYS):
                bad = True
            if st.get("method") not in HTTP_METHODS:
                bad = True
            if not isinstance(st.get("path"), str) or not st["path"].startswith("/"):
                bad = True
            if not isinstance(st.get("content_type"), str) or not st["content_type"].strip():
                bad = True
            if not isinstance(st.get("request_fields"), dict):
                bad = True
            if not isinstance(st.get("response_fields"), dict):
                bad = True
        if bad:
            r4_failures.append(f"standin:{sname or i}")
    report.per_record("IC.R4", "IC.R4", r4_failures)

    # IC.R5: Plain data-testid tokens only (ban CSS/DOM selectors) and non-empty labels.
    r5_failures = []
    for pg in _normalize_ui_pages(doc.get("ui_hooks")):
        page_path = pg.get("page", "<unknown>")
        test_ids = pg.get("test_ids", {})
        if isinstance(test_ids, dict):
            for k, v in test_ids.items():
                if not isinstance(v, str) or not TEST_ID_RE.match(v):
                    r5_failures.append(f"{page_path}#{k}")
        labels = pg.get("required_labels", {})
        if isinstance(labels, dict):
            for k, v in labels.items():
                if not isinstance(v, str) or not v.strip():
                    r5_failures.append(f"{page_path}#{k}")
    report.per_record("IC.R5", "IC.R5", r5_failures)

    # IC.R6: Zero behavioral assertions leaked into the wire contract.
    r6_failures = []
    _walk_banned_assertions(doc, "", r6_failures)
    report.rule("IC.R6", "IC.R6", "stage", r6_failures)

    # IC.R7: Upstream api-design alignment when supplied.
    api_copy = args.upstream.get("api-design")
    if api_copy is None:
        if getattr(args, "require_upstream", False):
            report.not_run("IC.R7", "IC.R7", "stage", "missing --upstream api-design")
        else:
            report.rule("IC.R7", "IC.R7", "stage", [])
    else:
        api_doc = _load_api_design(api_copy)
        up_ops, up_schemas = _index_api_design(api_doc)
        r7_failures = []
        for r in routes:
            if not isinstance(r, dict) or not _is_http(r):
                continue
            op_id = r.get("operation_id")
            if op_id not in up_ops:
                r7_failures.append(f"{op_id}: missing in upstream api-design")
                continue
            up = up_ops[op_id]
            if r.get("method") != up.get("method"):
                r7_failures.append(f"{op_id}: method {r.get('method')} != upstream {up.get('method')}")
            if r.get("path") != up.get("path"):
                r7_failures.append(f"{op_id}: path {r.get('path')} != upstream {up.get('path')}")
            # Check request field names and type alignment against upstream api-design.
            up_req_fields, up_req_required = _collect_upstream_fields(up.get("request"), up_schemas)
            req_sc = schemas.get(f"{op_id}.request")
            if isinstance(req_sc, dict) and isinstance(req_sc.get("properties"), dict):
                for req_name in sorted(up_req_required):
                    if req_name not in req_sc["properties"]:
                        r7_failures.append(f"{op_id}.request.{req_name}: required in upstream api-design, missing in contract")
                for fname, ftype in req_sc["properties"].items():
                    if fname in up_req_fields:
                        up_fam = up_req_fields[fname]
                        cur_fam = _base_type_family(ftype)
                        if up_fam and cur_fam != up_fam and not (up_fam == "string" and cur_fam == "enum"):
                            r7_failures.append(f"{op_id}.request.{fname}: type {cur_fam} != upstream {up_fam}")
        for op_id in sorted(consumed_ids):
            if op_id not in up_ops:
                r7_failures.append(f"consumed_operations.{op_id}: missing in upstream api-design")
        report.rule("IC.R7", "IC.R7", "stage", r7_failures)

    # IC.R8: Markdown export parity.
    md_path = getattr(args, "markdown", None)
    if not md_path:
        report.not_run("IC.R8", "IC.R8", "stage", "missing --markdown")
    elif not os.path.isfile(md_path):
        report.not_run("IC.R8", "IC.R8", "stage", f"markdown file {md_path} does not exist")
    else:
        with open(md_path) as f:
            md_text = f.read()
        expected = contract_counts(doc)
        expected_line = (
            f"Counts: routes={expected['routes']}, schemas={expected['schemas']}, "
            f"principals={expected['principals']}, standin_endpoints={expected['standin_endpoints']}, "
            f"event_types={expected['event_types']}, ui_hook_pages={expected['ui_hook_pages']}"
        )
        r8_failures = [] if expected_line in md_text else [f"markdown counts line does not match '{expected_line}'"]
        report.rule("IC.R8", "IC.R8", "stage", r8_failures)


def _collect_upstream_fields(section, up_schemas):
    out = {}
    required = set()
    if not isinstance(section, dict):
        return out, required
    fields = section.get("fields")
    if isinstance(fields, list):
        for fdef in fields:
            if isinstance(fdef, dict) and isinstance(fdef.get("name"), str):
                out[fdef["name"]] = _upstream_field_family(fdef)
                if fdef.get("required") is True:
                    required.add(fdef["name"])
    props = section.get("properties")
    if isinstance(props, dict):
        for fname, fdef in props.items():
            if isinstance(fdef, dict):
                out[fname] = _upstream_field_family(fdef)
        if isinstance(section.get("required"), list):
            for rname in section["required"]:
                if isinstance(rname, str):
                    required.add(rname)
    sc_ref = section.get("schema")
    if isinstance(sc_ref, str) and sc_ref in up_schemas:
        for fdef in up_schemas[sc_ref].get("fields", []):
            if isinstance(fdef, dict) and isinstance(fdef.get("name"), str):
                out[fdef["name"]] = _upstream_field_family(fdef)
                if fdef.get("required") is True:
                    required.add(fdef["name"])
    return out, required


def validate_apply(records, args):
    problems = SC.record_shape_problems(
        records,
        id_pattern=r"^(IC\.RT\.[A-Za-z0-9._-]+|EFF\.interface-contract\.[A-Za-z0-9._-]+)$",
    )
    if problems:
        return problems
    jsonschema = _require_jsonschema()
    schema = _load_schema()
    route_schema = SC.zod_view({
        "$schema": schema["$schema"],
        "definitions": schema["definitions"],
        "$ref": "#/definitions/route",
    })
    validator = jsonschema.Draft7Validator(route_schema)
    for r in records:
        if r.get("action") == "retire" or r.get("kind") == "stage_effect":
            continue
        for err in validator.iter_errors(r.get("body")):
            problems.append(f"{r['id']}: {err.message}")
        body = r.get("body")
        if r["id"].startswith("IC.RT.") and isinstance(body, dict) and body.get("operation_id") != r["id"][len("IC.RT."):]:
            problems.append(f"{r['id']}: body operation_id {body.get('operation_id')!r} must equal the ID after IC.RT.")
    return problems


def build_from_spec(spec_path, out_dir, stamp=None, upstream=None):
    if not os.path.isfile(spec_path):
        raise SC.BadInput(f"spec {spec_path} does not exist")
    try:
        with open(spec_path) as f:
            raw = json.load(f)
    except ValueError as e:
        raise SC.BadInput(f"spec {spec_path} is not JSON: {e}")
    if not isinstance(raw, dict) or raw.get("_schema") != SPEC_SCHEMA:
        raise SC.BadInput(f"spec _schema must be {SPEC_SCHEMA}")

    spec = _strip_meta(raw)
    for key in ("story_ids", "routes", "schemas", "grants_and_standins", "ui_hooks"):
        if key not in spec:
            raise SC.BadInput(f"spec is missing required key '{key}'")

    upstream = upstream or {}
    up_ops = {}
    api_doc = None
    if "api-design" in upstream:
        api_doc = _load_api_design(upstream["api-design"])
        up_ops, _ = _index_api_design(api_doc)

    routes = []
    for i, r in enumerate(spec["routes"]):
        if not isinstance(r, dict) or not isinstance(r.get("operation_id"), str) or not r["operation_id"]:
            raise SC.BadInput(f"routes/{i} must be an object with operation_id")
        op_id = r["operation_id"]
        route = dict(r)
        if api_doc is not None and _is_http(route):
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
            if "success_status" not in route:
                route["success_status"] = _infer_upstream_success_status(up)
            if "error_statuses" not in route:
                route["error_statuses"] = _infer_upstream_error_statuses(up, api_doc)
        route.setdefault("query_params", [])
        routes.append(route)

    gs = dict(spec["grants_and_standins"])
    if api_doc is not None:
        for op_id in gs.get("consumed_operations", []):
            if op_id not in up_ops:
                raise SC.BadInput(f"consumed_operations {op_id} does not exist in upstream api-design")

    contract = {
        "contract_version": "1",
        "story_ids": spec["story_ids"],
        "routes": routes,
        "schemas": spec["schemas"],
        "grants_and_standins": gs,
        "ui_hooks": spec["ui_hooks"],
    }

    if stamp is not None and not STAMP_RE.match(stamp):
        raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
    stamp = stamp or _now_stamp()

    json_out = os.path.join(out_dir, f"interface-contract-{stamp}.json")
    md_out = os.path.join(out_dir, f"interface-contract-{stamp}.md")
    SC.write_new(json_out, json.dumps(contract, indent=2) + "\n")
    SC.write_new(md_out, render_markdown(contract))
    return json_out, md_out


def other_commands(argv):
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
        args = parser.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT

    try:
        if args.command == "build":
            up = {}
            for item in args.upstream:
                if "=" not in item:
                    raise SC.BadInput(f"--upstream takes <stage>=<copy>, got {item!r}")
                k, v = item.split("=", 1)
                up[k] = v
            json_out, md_out = build_from_spec(args.spec, args.out_dir, stamp=args.stamp, upstream=up)
            print(f"PASS {STAGE} build: {json_out} {md_out}")
            return SC.PASS
        if args.command == "export":
            docs = SC.copy_docs(args.copy)
            doc = _load_contract_doc(docs)
            stamp = args.stamp or _now_stamp()
            if not STAMP_RE.match(stamp):
                raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
            md_out = os.path.join(args.out_dir, f"interface-contract-{stamp}.md")
            SC.write_new(md_out, render_markdown(doc))
            print(f"PASS {STAGE} export: {md_out}")
            return SC.PASS
        if args.command == "import-bundle":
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
    except SC.BadInput as e:
        print(f"BAD INPUT {STAGE} {args.command}: {e}", file=sys.stderr)
        return SC.BAD_INPUT
    return SC.BAD_INPUT


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    return SC.main(
        STAGE,
        argv,
        other_commands=other_commands,
        check=check_contract,
        apply=validate_apply,
        draw=None,
        check_flags=(
            ("--markdown", {"default": None}),
            ("--require-upstream", {"action": "store_true", "default": False}),
            ("--allow-legacy-inspection", {"action": "store_true", "default": False}),
        ),
        script=__file__,
    )


if __name__ == "__main__":
    sys.exit(main())
