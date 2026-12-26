"""Module-7c contract constants, shape predicates, markdown rendering, and OpenAPI reconciliation."""
import re
import types
import urllib.parse

MODULE_7C_SCHEMA = "module-7c.interface-contract.v1"
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
MUTATING_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ROUTE_KINDS_V1 = frozenset({"http", "script", "file", "existing"})
ROUTE_KINDS_V2 = ROUTE_KINDS_V1 | {"event"}
AUTH_MODES = frozenset({
    "none", "api-key", "bearer-jwt", "oauth2", "mtls", "session-cookie", "in-process",
})
ELEMENT_ROLES = frozenset({"trigger", "input", "display", "status"})
EVENT_DELIVERIES = frozenset({"at_least_once", "at_most_once"})
RESERVED_PROTO_KEYS = frozenset({"__proto__", "constructor", "prototype"})
TEST_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
ASSERTION_VERB_RE = re.compile(r"\b(should|must|expect|assert|returns|renders)\b", re.IGNORECASE)
LOCAL_STANDIN_RE = re.compile(
    r"^(?:http://(?:localhost|127\.0\.0\.1)(?::\d+)?/|local://|mock://)",
    re.IGNORECASE,
)
PATH_PARAM_RE = re.compile(r"\{[^}]*\}|:[A-Za-z_]\w*|\[[^\]]*\]")

_TYPE_FAMILIES = types.MappingProxyType({
    "array": "array",
    "string": "string", "uuid": "string", "iso8601": "string", "date": "string",
    "date-time": "string", "datetime": "string", "email": "string", "uri": "string",
    "url": "string", "text": "string",
    "integer": "number", "int": "number", "number": "number",
    "float": "number", "double": "number", "decimal": "number",
    "boolean": "boolean", "bool": "boolean",
    "object": "object", "json": "object", "record": "object", "map": "object",
})


def is_module_7c_contract(doc):
    return isinstance(doc, dict) and doc.get("_schema") == MODULE_7C_SCHEMA


def has_ambiguous_contract_shape(doc):
    if not isinstance(doc, dict):
        return False
    schema_tag = doc.get("_schema")
    if schema_tag is not None and schema_tag != MODULE_7C_SCHEMA:
        return True
    routes = doc.get("routes")
    if not isinstance(routes, list) or not routes:
        return False
    has_native = any(isinstance(r, dict) and "operation_id" in r for r in routes)
    has_exported = any(isinstance(r, dict) and "contract_id" in r for r in routes)
    return (
        (has_native and has_exported)
        or (schema_tag is None and has_exported)
        or (schema_tag == MODULE_7C_SCHEMA and has_native)
    )


def is_local_standin(endpoint):
    if not isinstance(endpoint, str):
        return False
    trimmed = endpoint.strip()
    return bool(trimmed) and (trimmed.startswith("/") or bool(LOCAL_STANDIN_RE.match(trimmed)))


def route_key(method, path):
    normalized = PATH_PARAM_RE.sub("{}", str(path))
    return f"{str(method).upper()} {normalized}"


def _is_pos_number(val):
    return isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0


def _is_nonempty_str(val):
    return isinstance(val, str) and bool(val.strip())


def _unwrap_raw_type(type_spec):
    if not isinstance(type_spec, dict):
        return type_spec
    if isinstance(type_spec.get("enum"), list) and type_spec["enum"]:
        return "enum"
    raw = type_spec.get("type")
    if isinstance(raw, list):
        non_null = [x for x in raw if x != "null"]
        return non_null[0] if non_null else "null"
    return raw


def _type_family(type_spec):
    raw = _unwrap_raw_type(type_spec)
    if raw == "enum":
        return "enum"
    if not isinstance(raw, str):
        return "unknown"
    t = raw.strip().lower().removesuffix("|null")
    return "array" if t.endswith("[]") else _TYPE_FAMILIES.get(t, t)


def module_7c_counts(doc):
    routes = doc.get("routes") if isinstance(doc.get("routes"), list) else []
    schemas = doc.get("schemas") if isinstance(doc.get("schemas"), dict) else {}
    gs = doc.get("grants_and_standins") if isinstance(doc.get("grants_and_standins"), dict) else {}
    principals = gs.get("principals") if isinstance(gs.get("principals"), list) else []
    consumed = gs.get("consumed_operations") if isinstance(gs.get("consumed_operations"), list) else []
    events = gs.get("event_types") if isinstance(gs.get("event_types"), list) else []
    hooks = doc.get("ui_hooks") if isinstance(doc.get("ui_hooks"), list) else []
    return {
        "routes": len(routes), "schemas": len(schemas), "principals": len(principals),
        "standin_endpoints": len(consumed), "event_types": len(events), "ui_hook_pages": len(hooks),
    }


def _module_7c_route_row(r):
    status = r.get("success_status", "-") if r.get("success_status") is not None else "-"
    auth = r.get("auth_scheme", r.get("auth_required", ""))
    return (
        f"| `{r.get('contract_id', '')}` | `{r.get('interface_id', '')}` | "
        f"`{r.get('kind', '')}` | `{r.get('method', '') or '-'}` | "
        f"`{r.get('path_or_entrypoint', '')}` | `{auth}` | {status} |"
    )


def render_module_7c_markdown(doc):
    c = module_7c_counts(doc)
    title_suffix = doc.get("project_name") or ", ".join(doc.get("story_ids") or []) or "exported"
    counts_line = (
        f"Counts: routes={c['routes']}, schemas={c['schemas']}, "
        f"principals={c['principals']}, standin_endpoints={c['standin_endpoints']}, "
        f"event_types={c['event_types']}, ui_hook_pages={c['ui_hook_pages']}"
    )
    lines = [
        f"# Interface contract ({title_suffix})", "", counts_line, "", "## Routes", "",
        "| Contract | Interface | Kind | Method | Entrypoint | Auth | Success |",
        "|---|---|---|---|---|---|---|",
        *(_module_7c_route_row(r) for r in (doc.get("routes") or []) if isinstance(r, dict)),
        "",
    ]
    return "\n".join(lines)


def _resolve_openapi_schema(schema_obj, openapi_doc):
    if not isinstance(schema_obj, dict):
        return {}
    ref = schema_obj.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        comp = ((openapi_doc.get("components") or {}).get("schemas") or {}).get(ref.split("/")[-1])
        if isinstance(comp, dict):
            return comp
    return schema_obj


def _single_scheme_matches(auth_scheme, sdef):
    stype = str(sdef.get("type", "")).lower()
    scheme = str(sdef.get("scheme", "")).lower()
    in_loc = str(sdef.get("in", "")).lower()
    checks = {
        "bearer-jwt": stype == "http" and scheme == "bearer",
        "api-key": stype == "apikey" or (stype == "http" and scheme == "bearer"),
        "session-cookie": stype == "apikey" and in_loc in ("cookie", "header"),
        "oauth2": stype in ("oauth2", "openidconnect", "http"),
        "mtls": stype in ("mutualtls", "http"),
    }
    return checks.get(auth_scheme, False)


def _openapi_scheme_matches(auth_scheme, scheme_defs):
    if not scheme_defs:
        return True
    return any(_single_scheme_matches(auth_scheme, sdef) for sdef in scheme_defs if isinstance(sdef, dict))


def _check_field_parity(prefix, wire_pair, oa_field):
    wire_sc, fname, fspec = wire_pair
    out = []
    wire_type = fspec.get("type") if isinstance(fspec, dict) else fspec
    openapi_type = oa_field.get("type")
    wire_nullable = fname in (wire_sc.get("nullable") or []) or (
        isinstance(wire_type, str) and wire_type.endswith("|null")
    )
    if isinstance(openapi_type, (str, list)):
        oa_nullable = openapi_type == "null" or (isinstance(openapi_type, list) and "null" in openapi_type)
        if wire_nullable != oa_nullable:
            out.append(f"{prefix}: nullability disagrees with OpenAPI")
    w_fam, o_fam = _type_family(fspec), _type_family(oa_field)
    if w_fam != "unknown" and o_fam != "unknown" and w_fam != o_fam and not ({w_fam, o_fam} <= {"string", "enum"}):
        out.append(f"{prefix}: contract type '{w_fam}' disagrees with OpenAPI type '{o_fam}'")
    return out


def _compare_wire_and_openapi_fields(target, schema_pair, errors):
    cid, direction = target
    wire_sc, oa_sc = schema_pair
    if not isinstance(wire_sc, dict) or not isinstance(oa_sc, dict):
        return
    wire_props, oa_props = wire_sc.get("properties"), oa_sc.get("properties")
    if not isinstance(wire_props, dict) or not isinstance(oa_props, dict) or not oa_props:
        return
    oa_req = {x for x in (oa_sc.get("required") or []) if isinstance(x, str)}
    for req_field in sorted(oa_req):
        if req_field not in wire_props:
            errors.append(f"{cid}.{direction}.{req_field}: required in OpenAPI, missing in contract schema")
    for fname, fspec in wire_props.items():
        if fname in oa_props and isinstance(oa_props[fname], dict):
            errors.extend(_check_field_parity(f"{cid}.{direction}.{fname}", (wire_sc, fname, fspec), oa_props[fname]))


def _index_contract_routes(contract_doc):
    http_by_key, non_http_paths = {}, set()
    for r in (contract_doc.get("routes") or []):
        if not isinstance(r, dict):
            continue
        if r.get("kind") == "http":
            method, path = r.get("method"), r.get("path_or_entrypoint")
            if _is_nonempty_str(method) and _is_nonempty_str(path):
                http_by_key.setdefault(route_key(method, path), []).append(r)
        elif _is_nonempty_str(r.get("path_or_entrypoint")):
            non_http_paths.add(r["path_or_entrypoint"])
    return http_by_key, non_http_paths


def _check_oa_auth(route_meta, op_obj, oa_ctx):
    cid, route, label = route_meta
    openapi_doc, errors = oa_ctx
    sec_schemes = (openapi_doc.get("components") or {}).get("securitySchemes") or {}
    eff_sec = op_obj.get("security", openapi_doc.get("security"))
    if eff_sec is None:
        return
    oa_req = isinstance(eff_sec, list) and any(isinstance(e, dict) and len(e) > 0 for e in eff_sec)
    if bool(route.get("auth_required")) != oa_req:
        errors.append(f"{cid}: auth_required={route.get('auth_required')} disagrees with OpenAPI security on {label}")
    auth_scheme = route.get("auth_scheme")
    if oa_req and isinstance(auth_scheme, str) and isinstance(sec_schemes, dict) and sec_schemes:
        defs = [sec_schemes[sn] for e in eff_sec if isinstance(e, dict) for sn in e if sn in sec_schemes]
        if defs and not _openapi_scheme_matches(auth_scheme, defs):
            errors.append(f"{cid}: auth_scheme '{auth_scheme}' mismatches OpenAPI securitySchemes on {label}")


def _check_oa_responses(route_meta, op_obj, oa_ctx):
    cid, route, label = route_meta
    openapi_doc, schemas, errors = oa_ctx
    responses = op_obj.get("responses") if isinstance(op_obj.get("responses"), dict) else {}
    exp_status = route.get("success_status")
    if not (isinstance(exp_status, int) and responses):
        return
    if str(exp_status) not in responses:
        errors.append(f"{cid}: expected success_status {exp_status} missing from OpenAPI responses on {label}")
        return
    resp_entry = responses.get(str(exp_status)) or {}
    content = resp_entry.get("content") if isinstance(resp_entry, dict) else None
    if exp_status == 204 and content:
        errors.append(f"{cid}: HTTP 204 must not declare response body content in OpenAPI")
    resp_ref = route.get("response_schema_ref")
    if exp_status != 204 and isinstance(resp_ref, str) and isinstance(content, dict):
        app_json = content.get("application/json")
        oa_sc = _resolve_openapi_schema(app_json.get("schema") if isinstance(app_json, dict) else None, openapi_doc)
        _compare_wire_and_openapi_fields((cid, "response"), (schemas.get(resp_ref), oa_sc), errors)


def _check_oa_request(route_meta, op_obj, oa_ctx):
    cid, route, _ = route_meta
    openapi_doc, schemas, errors = oa_ctx
    req_body = op_obj.get("requestBody") if isinstance(op_obj.get("requestBody"), dict) else None
    req_ref = route.get("request_schema_ref")
    if req_body and isinstance(req_ref, str):
        req_content = req_body.get("content") if isinstance(req_body.get("content"), dict) else {}
        app_json = req_content.get("application/json")
        oa_sc = _resolve_openapi_schema(app_json.get("schema") if isinstance(app_json, dict) else None, openapi_doc)
        _compare_wire_and_openapi_fields((cid, "request"), (schemas.get(req_ref), oa_sc), errors)


def _reconcile_served_op(op_info, state, oa_ctx):
    method_up, served_path, op_obj = op_info
    http_by_key, non_http_paths, matched = state
    openapi_doc, schemas, errors = oa_ctx
    if served_path in non_http_paths:
        errors.append(f"non-HTTP contract entrypoint {served_path} must not appear in OpenAPI paths")
    key = route_key(method_up, served_path)
    candidates = http_by_key.get(key)
    if not candidates:
        errors.append(f"missing in contract: {method_up} {served_path}")
        return
    route = candidates.pop(0)
    cid, label = route.get("contract_id", key), f"{method_up} {served_path}"
    matched.append(label)
    _check_oa_auth((cid, route, label), op_obj, (openapi_doc, errors))
    _check_oa_responses((cid, route, label), op_obj, (openapi_doc, schemas, errors))
    _check_oa_request((cid, route, label), op_obj, (openapi_doc, schemas, errors))


def _served_urls(op_obj, path_item, openapi_doc):
    servers = op_obj.get("servers") or path_item.get("servers") or openapi_doc.get("servers")
    if isinstance(servers, list) and servers:
        return list(dict.fromkeys(s.get("url") or "/" for s in servers if isinstance(s, dict)))
    return ["/"]


def _reconcile_path_item(raw_path, path_item, state_and_ctx):
    state, oa_ctx = state_and_ctx
    _, non_http_paths, _ = state
    openapi_doc, _, errors = oa_ctx
    if raw_path in non_http_paths:
        errors.append(f"non-HTTP contract entrypoint {raw_path} must not appear in OpenAPI paths")
    for raw_method, op_obj in path_item.items():
        method_up = str(raw_method).upper()
        if method_up not in HTTP_METHODS:
            continue
        if not isinstance(op_obj, dict):
            errors.append(f"OpenAPI operation {method_up} {raw_path} is not an object")
            continue
        for url in _served_urls(op_obj, path_item, openapi_doc):
            parsed = urllib.parse.urlparse(url).path.rstrip("/")
            served = f"{parsed}{raw_path}" if parsed else raw_path
            _reconcile_served_op((method_up, served, op_obj), state, oa_ctx)


def reconcile_with_openapi(contract_doc, openapi_doc):
    """Compare HTTP operations in a module-7c contract against an OpenAPI 3.x document in both directions."""
    errors, matched = [], []
    schemas = contract_doc.get("schemas") if isinstance(contract_doc.get("schemas"), dict) else {}
    http_by_key, non_http_paths = _index_contract_routes(contract_doc)
    paths_obj = openapi_doc.get("paths")
    if not isinstance(paths_obj, dict):
        return {"ok": False, "matched": [], "errors": ["OpenAPI document has no paths object"]}
    state = (http_by_key, non_http_paths, matched)
    oa_ctx = (openapi_doc, schemas, errors)
    for raw_path, path_item in paths_obj.items():
        if isinstance(path_item, dict):
            _reconcile_path_item(raw_path, path_item, (state, oa_ctx))
    for remaining in http_by_key.values():
        for route in remaining:
            errors.append(f"missing in OpenAPI: {route.get('method')} {route.get('path_or_entrypoint')} ({route.get('contract_id')})")
    return {"ok": not errors, "matched": sorted(matched), "errors": errors}
