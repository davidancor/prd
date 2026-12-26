"""Native interface-contract constants, markdown rendering, and IC.R1..IC.R8 rule evaluators."""
import datetime
import json
import os
import re
import sys
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
SKILL_DIR = os.path.dirname(_HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import bundle_importer as BI  # noqa: E402
import stage_contract as SC  # noqa: E402

STAGE = "interface-contract"
SPEC_SCHEMA = "prd.interface-contract-spec.v1"
CONTRACT_SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "interface-contract.schema.json")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
WRITE_METHODS = ("POST", "PUT", "PATCH")
PRINCIPAL_RE = re.compile(r"^[a-z][a-z0-9_-]*:[a-z0-9][a-z0-9._-]*$")
TEST_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")
BANNED_ASSERTION_KEYS = frozenset({
    "expected_behavior", "assert", "assertions", "given_when_then",
    "must_return_when", "test_case", "test_cases", "verification_steps",
})
BANNED_ASSERTION_PHRASES = (
    re.compile(r"\bmust\s+return\s+when\b", re.IGNORECASE),
    re.compile(r"\bshould\s+fail\s+when\b", re.IGNORECASE),
    re.compile(r"\bshould\s+return\s+when\b", re.IGNORECASE),
    re.compile(r"\bassert\s+that\b", re.IGNORECASE),
    re.compile(r"\bgiven\b.+\bwhen\b.+\bthen\b", re.IGNORECASE),
)
STANDIN_REQUIRED_KEYS = ("name", "method", "path", "content_type", "request_fields", "response_fields")
_BASE_FAMILIES = types.MappingProxyType({
    "array": "array",
    "string": "string", "iso8601": "string", "uuid": "string", "url": "string",
    "email": "string", "date": "string", "datetime": "string", "text": "string", "base64": "string",
    "int": "number", "integer": "number", "number": "number", "float": "number", "decimal": "number",
    "bool": "boolean", "boolean": "boolean",
    "object": "object", "json": "object", "record": "object", "map": "object",
})


def _is_http(entry):
    return entry.get("kind", "http") == "http"


def _now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_schema():
    with open(CONTRACT_SCHEMA_PATH) as f:
        return json.load(f)


def _load_contract_doc(docs):
    return next(iter(docs.values())) if len(docs) == 1 else SC.one_doc(docs, "interface-contract*.json")


def _load_api_design(copy_path):
    docs = SC.copy_docs(copy_path)
    doc = next(iter(docs.values())) if len(docs) == 1 else SC.one_doc(docs, "api-design-v1*.json")
    if not isinstance(doc, dict) or not isinstance(doc.get("operations"), list):
        raise SC.BadInput(f"upstream api-design at {copy_path} has no operations list")
    return doc


def _index_api_design(api_doc):
    ops = {op["id"]: op for op in api_doc.get("operations", []) if isinstance(op, dict) and isinstance(op.get("id"), str)}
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
    return 201 if str(op.get("method", "GET")).upper() == "POST" else 200


def _infer_upstream_error_statuses(op, api_doc):
    if isinstance(op.get("error_statuses"), list) and all(isinstance(x, int) for x in op["error_statuses"]):
        return sorted(set(op["error_statuses"]))
    err_by_id = {
        e["id"]: e["http_status"]
        for e in api_doc.get("errors", [])
        if isinstance(e, dict) and isinstance(e.get("id"), str) and isinstance(e.get("http_status"), int)
    }
    statuses = [err_by_id[r] for r in op.get("errors", []) if isinstance(r, str) and r in err_by_id]
    statuses += [r for r in op.get("errors", []) if isinstance(r, int)]
    return sorted(set(statuses))


def _strip_meta(obj):
    if isinstance(obj, dict):
        return {k: _strip_meta(v) for k, v in obj.items() if not k.startswith("_")}
    return [_strip_meta(v) for v in obj] if isinstance(obj, list) else obj


def _normalize_ui_pages(ui_hooks):
    if isinstance(ui_hooks, dict):
        return [ui_hooks]
    return [p for p in ui_hooks if isinstance(p, dict)] if isinstance(ui_hooks, list) else []


def contract_counts(doc):
    if BI.is_module_7c_contract(doc):
        return BI.module_7c_counts(doc)
    routes = doc.get("routes") if isinstance(doc.get("routes"), list) else []
    schemas = doc.get("schemas") if isinstance(doc.get("schemas"), dict) else {}
    gs = doc.get("grants_and_standins") if isinstance(doc.get("grants_and_standins"), dict) else {}
    principals = gs.get("principals") if isinstance(gs.get("principals"), list) else []
    standins = gs.get("standin_endpoints") if isinstance(gs.get("standin_endpoints"), list) else []
    events = gs.get("event_types") if isinstance(gs.get("event_types"), list) else []
    return {
        "routes": len(routes), "schemas": len(schemas), "principals": len(principals),
        "standin_endpoints": len(standins), "event_types": len(events),
        "ui_hook_pages": len(_normalize_ui_pages(doc.get("ui_hooks"))),
    }


def _counts_line(counts):
    return (
        f"Counts: routes={counts['routes']}, schemas={counts['schemas']}, "
        f"principals={counts['principals']}, standin_endpoints={counts['standin_endpoints']}, "
        f"event_types={counts['event_types']}, ui_hook_pages={counts['ui_hook_pages']}"
    )


def _render_routes_md(doc):
    lines = ["## Routes", "", "| Operation | Method | Path | Success | Errors | Existing |", "|---|---|---|---|---|---|"]
    for r in doc.get("routes", []):
        errs = ", ".join(str(x) for x in r.get("error_statuses", []))
        existing = "yes" if r.get("existing") else "no"
        method = r.get("method", "") if _is_http(r) else r["kind"]
        target = r.get("path", "") if r.get("kind") != "script" else r.get("command", "")
        lines.append(f"| `{r.get('operation_id', '')}` | `{method}` | `{target}` | {r.get('success_status', '')} | {errs} | {existing} |")
    return lines


def _render_schemas_md(doc):
    lines = ["", "## Schemas", ""]
    for name, sc in doc.get("schemas", {}).items():
        req = ", ".join(sc.get("required", [])) or "none"
        nul = ", ".join(sc.get("nullable", [])) or "none"
        strict = str(sc["strict"]).lower() if "strict" in sc else "unset"
        lines.extend([f"### `{name}`", "", f"- strict: `{strict}`", f"- required: {req}", f"- nullable: {nul}", "", "| Field | Type |", "|---|---|"])
        for field, ftype in sc.get("properties", {}).items():
            ftext = json.dumps(ftype) if not isinstance(ftype, str) else ftype
            lines.append(f"| `{field}` | `{ftext}` |")
        lines.append("")
    return lines


def _render_grants_md(doc):
    gs = doc.get("grants_and_standins", {})
    lines = ["## Grants and stand-ins", ""]
    consumed = gs.get("consumed_operations", [])
    if consumed:
        lines.extend(["Consumed operations: " + ", ".join(f"`{op}`" for op in consumed), ""])
    lines.extend(["| Principal | Operations | Admission |", "|---|---|---|"])
    for p in gs.get("principals", []):
        ops = ", ".join(f"`{o}`" for o in p.get("operations", []))
        lines.append(f"| `{p.get('principal', '')}` | {ops} | `{p.get('admission', '')}` |")
    lines.append("")
    if gs.get("standin_endpoints"):
        lines.extend(["### Stand-in endpoints", "", "| Name | Method | Path | Content-Type |", "|---|---|---|---|"])
        for st in gs["standin_endpoints"]:
            lines.append(f"| `{st.get('name', '')}` | `{st.get('method', st.get('kind', ''))}` | `{st.get('path', '')}` | `{st.get('content_type', '')}` |")
        lines.append("")
    events = ", ".join(f"`{e}`" for e in gs.get("event_types", [])) or "none"
    return lines + [f"Event types: {events}", ""]


def _render_ui_hooks_md(doc):
    lines = ["## UI hooks", ""]
    pages = _normalize_ui_pages(doc.get("ui_hooks"))
    if not pages:
        return lines + ["None."]
    for pg in pages:
        lines.extend([f"### `{pg.get('page', '')}`", "", "| Hook | Value | Kind |", "|---|---|---|"])
        lines.extend(f"| `{k}` | `{v}` | `data-testid` |" for k, v in pg.get("test_ids", {}).items())
        lines.extend(f"| `{k}` | `{v}` | `label` |" for k, v in pg.get("required_labels", {}).items())
        lines.append("")
    return lines


def render_markdown(doc):
    if BI.is_module_7c_contract(doc):
        return BI.render_module_7c_markdown(doc)
    stories = ", ".join(doc.get("story_ids", []))
    lines = [
        f"# Interface contract ({stories})", "", _counts_line(contract_counts(doc)), "",
        *_render_routes_md(doc), *_render_schemas_md(doc), *_render_grants_md(doc), *_render_ui_hooks_md(doc),
    ]
    return "\n".join(lines).rstrip() + "\n"


def _is_nullable_type(ftype):
    if isinstance(ftype, str):
        return "|null" in ftype.replace(" ", "").lower() or ftype.strip().lower() == "null"
    return any(item is None for item in ftype) if isinstance(ftype, list) else False


def _base_type_family(ftype):
    if isinstance(ftype, list):
        return "enum"
    if isinstance(ftype, dict):
        return "object"
    if not isinstance(ftype, str):
        return "unknown"
    parts = [p.strip() for p in ftype.strip().lower().split("|") if p.strip() != "null"]
    if not parts:
        return "null"
    primary = parts[0]
    return "array" if primary.endswith("[]") else _BASE_FAMILIES.get(primary, primary)


def _upstream_field_family(field_def):
    if field_def.get("array"):
        return "array"
    if field_def.get("enum"):
        return "enum"
    t = field_def.get("type")
    return _base_type_family(t) if isinstance(t, str) and t else None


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


def _collect_field_list(fields, out, required):
    if not isinstance(fields, list):
        return
    for fdef in fields:
        if isinstance(fdef, dict) and isinstance(fdef.get("name"), str):
            out[fdef["name"]] = _upstream_field_family(fdef)
            if fdef.get("required") is True:
                required.add(fdef["name"])


def _collect_upstream_fields(section, up_schemas):
    out, required = {}, set()
    if not isinstance(section, dict):
        return out, required
    _collect_field_list(section.get("fields"), out, required)
    props = section.get("properties")
    if isinstance(props, dict):
        for fname, fdef in props.items():
            if isinstance(fdef, dict):
                out[fname] = _upstream_field_family(fdef)
        if isinstance(section.get("required"), list):
            required.update(r for r in section["required"] if isinstance(r, str))
    sc_ref = section.get("schema")
    if isinstance(sc_ref, str) and sc_ref in up_schemas:
        _collect_field_list(up_schemas[sc_ref].get("fields"), out, required)
    return out, required


def _eval_r2_route_schemas(routes, schemas):
    r2_failures, route_ids = [], set()
    for r in routes:
        if not isinstance(r, dict):
            continue
        op_id = r.get("operation_id")
        if isinstance(op_id, str) and op_id:
            route_ids.add(op_id)
        if r.get("existing") is True or not _is_http(r) or not isinstance(op_id, str) or not op_id:
            continue
        resp_sc = schemas.get(f"{op_id}.response.{r.get('success_status')}")
        missing = not isinstance(resp_sc, dict) or not isinstance(resp_sc.get("properties"), dict) or not resp_sc["properties"]
        if str(r.get("method", "")).upper() in WRITE_METHODS:
            req_sc = schemas.get(f"{op_id}.request")
            if not isinstance(req_sc, dict) or not isinstance(req_sc.get("properties"), dict) or not req_sc["properties"]:
                missing = True
        if missing:
            r2_failures.append(op_id)
    return r2_failures, route_ids


def _eval_r3_schema_strictness(schemas):
    failures = []
    for skey, sc in schemas.items():
        if not isinstance(sc, dict):
            failures.append(skey)
            continue
        props, req, nul = sc.get("properties"), sc.get("required"), sc.get("nullable", [])
        bad = (
            not isinstance(props, dict) or not props
            or not isinstance(req, list) or not isinstance(nul, list)
            or (skey.endswith(".request") and not isinstance(sc.get("strict"), bool))
        )
        if not bad and (any(k not in props for k in req) or any(k not in props for k in nul)
                        or any(not _is_nullable_type(props[k]) for k in nul if k in props)):
            bad = True
        if bad:
            failures.append(skey)
    return failures


def _standin_bad(st):
    sname = st.get("name", "")
    if not isinstance(sname, str) or not sname.strip():
        return True
    if st.get("kind") == "file":
        return any(not isinstance(st.get(k), str) or not st[k].strip() for k in ("path", "schema"))
    return (
        any(k not in st for k in STANDIN_REQUIRED_KEYS)
        or st.get("method") not in HTTP_METHODS
        or not isinstance(st.get("path"), str) or not st["path"].startswith("/")
        or not isinstance(st.get("content_type"), str) or not st["content_type"].strip()
        or not isinstance(st.get("request_fields"), dict) or not isinstance(st.get("response_fields"), dict)
    )


def _eval_r4_grants(gs, route_ids):
    failures = []
    consumed = gs.get("consumed_operations", [])
    consumed_ids = {x for x in consumed if isinstance(x, str) and x} if isinstance(consumed, list) else set()
    allowed_ops = route_ids | consumed_ids
    for i, p in enumerate(gs.get("principals", []) if isinstance(gs.get("principals"), list) else []):
        if not isinstance(p, dict):
            failures.append(f"principal:{i}")
            continue
        pname, ops = p.get("principal", ""), p.get("operations", [])
        if (not isinstance(pname, str) or not PRINCIPAL_RE.match(pname)
                or not isinstance(ops, list) or not ops or any(o not in allowed_ops for o in ops)):
            failures.append(f"principal:{pname or i}")
    for i, st in enumerate(gs.get("standin_endpoints", []) if isinstance(gs.get("standin_endpoints"), list) else []):
        if not isinstance(st, dict) or _standin_bad(st):
            sname = st.get("name", "") if isinstance(st, dict) else ""
            failures.append(f"standin:{sname or i}")
    return failures, consumed_ids


def _eval_r5_ui_hooks(doc):
    failures = []
    for pg in _normalize_ui_pages(doc.get("ui_hooks")):
        page = pg.get("page", "<unknown>")
        if isinstance(pg.get("test_ids"), dict):
            failures.extend(f"{page}#{k}" for k, v in pg["test_ids"].items() if not isinstance(v, str) or not TEST_ID_RE.match(v))
        if isinstance(pg.get("required_labels"), dict):
            failures.extend(f"{page}#{k}" for k, v in pg["required_labels"].items() if not isinstance(v, str) or not v.strip())
    return failures


def _check_route_against_upstream(r, schemas, up_index):
    up_ops, up_schemas = up_index
    op_id = r.get("operation_id")
    if op_id not in up_ops:
        return [f"{op_id}: missing in upstream api-design"]
    up, errs = up_ops[op_id], []
    if r.get("method") != up.get("method"):
        errs.append(f"{op_id}: method {r.get('method')} != upstream {up.get('method')}")
    if r.get("path") != up.get("path"):
        errs.append(f"{op_id}: path {r.get('path')} != upstream {up.get('path')}")
    up_fields, up_req = _collect_upstream_fields(up.get("request"), up_schemas)
    req_sc = schemas.get(f"{op_id}.request")
    if isinstance(req_sc, dict) and isinstance(req_sc.get("properties"), dict):
        props = req_sc["properties"]
        errs.extend(f"{op_id}.request.{n}: required in upstream api-design, missing in contract" for n in sorted(up_req) if n not in props)
        for fname, ftype in props.items():
            if fname in up_fields:
                up_fam, cur_fam = up_fields[fname], _base_type_family(ftype)
                if up_fam and cur_fam != up_fam and not (up_fam == "string" and cur_fam == "enum"):
                    errs.append(f"{op_id}.request.{fname}: type {cur_fam} != upstream {up_fam}")
    return errs


def _eval_r7_upstream(doc_parts, args, report):
    routes, schemas, consumed_ids = doc_parts
    api_copy = args.upstream.get("api-design")
    if api_copy is None:
        if getattr(args, "require_upstream", False):
            report.not_run("IC.R7", "IC.R7", "stage", "missing --upstream api-design")
        else:
            report.rule("IC.R7", "IC.R7", "stage", [])
        return
    up_ops, up_schemas = _index_api_design(_load_api_design(api_copy))
    failures = [
        err for r in routes if isinstance(r, dict) and _is_http(r)
        for err in _check_route_against_upstream(r, schemas, (up_ops, up_schemas))
    ]
    failures.extend(f"consumed_operations.{op}: missing in upstream api-design" for op in sorted(consumed_ids) if op not in up_ops)
    report.rule("IC.R7", "IC.R7", "stage", failures)


def _check_markdown_parity(doc, args, report):
    md_path = getattr(args, "markdown", None)
    if not md_path:
        report.not_run("IC.R8", "IC.R8", "stage", "missing --markdown")
        return
    if not os.path.isfile(md_path):
        report.not_run("IC.R8", "IC.R8", "stage", f"markdown file {md_path} does not exist")
        return
    with open(md_path) as f:
        md_text = f.read()
    expected_line = _counts_line(contract_counts(doc))
    failures = [] if expected_line in md_text else [f"markdown counts line does not match '{expected_line}'"]
    report.rule("IC.R8", "IC.R8", "stage", failures)


def _load_openapi_or_api_design(copy_path):
    docs = SC.copy_docs(copy_path)
    if len(docs) == 1:
        doc = next(iter(docs.values()))
    else:
        doc = None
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


def _openapi_from_upstream(up_copy):
    if up_copy is None:
        return None
    cand = _load_openapi_or_api_design(up_copy)
    if isinstance(cand.get("paths"), dict):
        return cand
    if not isinstance(cand.get("operations"), list):
        return None
    paths = {}
    for op in cand["operations"]:
        if isinstance(op, dict) and isinstance(op.get("path"), str) and isinstance(op.get("method"), str):
            paths.setdefault(op["path"], {})[op["method"].lower()] = {"operationId": op.get("id")}
    return {"paths": paths}


def _load_handler_inventory(args):
    if not args.upstream.get("handler-inventory"):
        return None
    inv_doc = next(iter(SC.copy_docs(args.upstream["handler-inventory"]).values()))
    if isinstance(inv_doc, dict) and isinstance(inv_doc.get("handlers"), list):
        return [str(x) for x in inv_doc["handlers"]]
    return [str(x) for x in inv_doc] if isinstance(inv_doc, list) else None


def _check_module_7c_contract(doc, args, report):
    up_copy = args.upstream.get("openapi") or args.upstream.get("api-design")
    legacy_mode = "inspect" if getattr(args, "allow_legacy_inspection", False) else "strict"
    opts = BI.EvalOptions(
        openapi_doc=_openapi_from_upstream(up_copy),
        handler_inventory=_load_handler_inventory(args),
        legacy_mode=legacy_mode,
        walk_banned_assertions=_walk_banned_assertions,
    )
    res = BI.evaluate_module_7c_contract(doc, opts)
    report.rule("IC.R1", "IC.R1", "stage", res["r1"])
    for rid, key in (("IC.R2", "r2"), ("IC.R3", "r3"), ("IC.R4", "r4"), ("IC.R5", "r5")):
        report.per_record(rid, rid, res[key])
    report.rule("IC.R6", "IC.R6", "stage", res["r6"])
    if up_copy is None and getattr(args, "require_upstream", False) and not res["r7"]:
        report.not_run("IC.R7", "IC.R7", "stage", "missing --upstream openapi or api-design")
    else:
        report.rule("IC.R7", "IC.R7", "stage", res["r7"])
    _check_markdown_parity(doc, args, report)
