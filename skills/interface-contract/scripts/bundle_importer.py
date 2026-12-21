"""Read-only validator and offline bundle importer for module-7c interface contracts.

Preserves native interface-contract v1 authoring while checking exported version 2
contracts, legacy version 1 exports, OpenAPI 3.1 alignment, and bundle manifests.
"""
import hashlib
import json
import os
import posixpath
import re
import urllib.parse
import zipfile

import stage_contract as SC

MODULE_7C_SCHEMA = "module-7c.interface-contract.v1"
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
MUTATING_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ROUTE_KINDS_V1 = frozenset({"http", "script", "file", "existing"})
ROUTE_KINDS_V2 = ROUTE_KINDS_V1 | {"event"}
AUTH_MODES = frozenset({
    "none",
    "api-key",
    "bearer-jwt",
    "oauth2",
    "mtls",
    "session-cookie",
    "in-process",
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
    if has_native and has_exported:
        return True
    if schema_tag is None and has_exported:
        return True
    if schema_tag == MODULE_7C_SCHEMA and has_native:
        return True
    return False


def is_local_standin(endpoint):
    if not isinstance(endpoint, str):
        return False
    trimmed = endpoint.strip()
    if not trimmed:
        return False
    return trimmed.startswith("/") or bool(LOCAL_STANDIN_RE.match(trimmed))


def route_key(method, path):
    normalized = PATH_PARAM_RE.sub("{}", str(path))
    return f"{str(method).upper()} {normalized}"


def _is_pos_number(val):
    return isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0


def _is_nonempty_str(val):
    return isinstance(val, str) and bool(val.strip())


def _type_family(type_spec):
    if isinstance(type_spec, dict):
        if isinstance(type_spec.get("enum"), list) and type_spec["enum"]:
            return "enum"
        raw = type_spec.get("type")
        if isinstance(raw, list):
            non_null = [x for x in raw if x != "null"]
            raw = non_null[0] if non_null else "null"
    else:
        raw = type_spec
    if not isinstance(raw, str):
        return "unknown"
    t = raw.strip().lower().removesuffix("|null")
    if t.endswith("[]") or t == "array":
        return "array"
    if t in ("string", "uuid", "iso8601", "date", "date-time", "datetime", "email", "uri", "url", "text"):
        return "string"
    if t in ("integer", "int", "number", "float", "double", "decimal"):
        return "number"
    if t in ("boolean", "bool"):
        return "boolean"
    if t in ("object", "json", "record", "map"):
        return "object"
    return t


def module_7c_counts(doc):
    routes = doc.get("routes") if isinstance(doc.get("routes"), list) else []
    schemas = doc.get("schemas") if isinstance(doc.get("schemas"), dict) else {}
    gs = doc.get("grants_and_standins") if isinstance(doc.get("grants_and_standins"), dict) else {}
    principals = gs.get("principals") if isinstance(gs.get("principals"), list) else []
    consumed = gs.get("consumed_operations") if isinstance(gs.get("consumed_operations"), list) else []
    events = gs.get("event_types") if isinstance(gs.get("event_types"), list) else []
    hooks = doc.get("ui_hooks") if isinstance(doc.get("ui_hooks"), list) else []
    return {
        "routes": len(routes),
        "schemas": len(schemas),
        "principals": len(principals),
        "standin_endpoints": len(consumed),
        "event_types": len(events),
        "ui_hook_pages": len(hooks),
    }


def render_module_7c_markdown(doc):
    c = module_7c_counts(doc)
    title_suffix = doc.get("project_name") or ", ".join(doc.get("story_ids") or []) or "exported"
    lines = [
        f"# Interface contract ({title_suffix})",
        "",
        (
            f"Counts: routes={c['routes']}, schemas={c['schemas']}, "
            f"principals={c['principals']}, standin_endpoints={c['standin_endpoints']}, "
            f"event_types={c['event_types']}, ui_hook_pages={c['ui_hook_pages']}"
        ),
        "",
        "## Routes",
        "",
        "| Contract | Interface | Kind | Method | Entrypoint | Auth | Success |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in doc.get("routes") or []:
        if not isinstance(r, dict):
            continue
        lines.append(
            f"| `{r.get('contract_id', '')}` | `{r.get('interface_id', '')}` | "
            f"`{r.get('kind', '')}` | `{r.get('method', '') or '-'}` | "
            f"`{r.get('path_or_entrypoint', '')}` | `{r.get('auth_scheme', r.get('auth_required', ''))}` | "
            f"{r.get('success_status', '-') if r.get('success_status') is not None else '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def _resolve_openapi_schema(schema_obj, openapi_doc):
    if not isinstance(schema_obj, dict):
        return {}
    ref = schema_obj.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        name = ref.split("/")[-1]
        comp = ((openapi_doc.get("components") or {}).get("schemas") or {}).get(name)
        if isinstance(comp, dict):
            return comp
    return schema_obj


def _openapi_scheme_matches(auth_scheme, scheme_defs):
    if not scheme_defs:
        return True
    for sdef in scheme_defs:
        if not isinstance(sdef, dict):
            continue
        stype = str(sdef.get("type", "")).lower()
        scheme = str(sdef.get("scheme", "")).lower()
        in_loc = str(sdef.get("in", "")).lower()
        if auth_scheme == "bearer-jwt" and stype == "http" and scheme == "bearer":
            return True
        if auth_scheme == "api-key" and (stype == "apikey" or (stype == "http" and scheme == "bearer")):
            return True
        if auth_scheme == "session-cookie" and stype == "apikey" and in_loc in ("cookie", "header"):
            return True
        if auth_scheme == "oauth2" and stype in ("oauth2", "openidconnect", "http"):
            return True
        if auth_scheme == "mtls" and stype in ("mutualtls", "http"):
            return True
    return False


def reconcile_with_openapi(contract_doc, openapi_doc):
    """Compare HTTP operations in a module-7c contract against an OpenAPI 3.x document in both directions."""
    errors = []
    matched = []
    routes = [r for r in (contract_doc.get("routes") or []) if isinstance(r, dict)]
    schemas = contract_doc.get("schemas") if isinstance(contract_doc.get("schemas"), dict) else {}

    http_by_key = {}
    non_http_paths = set()
    for r in routes:
        kind = r.get("kind")
        if kind == "http":
            method = r.get("method")
            path = r.get("path_or_entrypoint")
            if _is_nonempty_str(method) and _is_nonempty_str(path):
                key = route_key(method, path)
                http_by_key.setdefault(key, []).append(r)
        else:
            ep = r.get("path_or_entrypoint")
            if _is_nonempty_str(ep):
                non_http_paths.add(ep)

    sec_schemes = ((openapi_doc.get("components") or {}).get("securitySchemes") or {})
    global_security = openapi_doc.get("security")

    paths_obj = openapi_doc.get("paths")
    if not isinstance(paths_obj, dict):
        errors.append("OpenAPI document has no paths object")
        return {"ok": False, "matched": [], "errors": errors}

    for raw_path, path_item in paths_obj.items():
        if not isinstance(path_item, dict):
            continue
        if raw_path in non_http_paths:
            errors.append(f"non-HTTP contract entrypoint {raw_path} must not appear in OpenAPI paths")
        for raw_method, op_obj in path_item.items():
            method_up = str(raw_method).upper()
            if method_up not in HTTP_METHODS:
                continue
            if not isinstance(op_obj, dict):
                errors.append(f"OpenAPI operation {method_up} {raw_path} is not an object")
                continue
            servers = op_obj.get("servers") or path_item.get("servers") or openapi_doc.get("servers")
            urls = [s.get("url") or "/" for s in servers if isinstance(s, dict)] if isinstance(servers, list) and servers else ["/"]
            for url in dict.fromkeys(urls):
                parsed_path = urllib.parse.urlparse(url).path.rstrip("/")
                served_path = f"{parsed_path}{raw_path}" if parsed_path else raw_path
                if served_path in non_http_paths:
                    errors.append(f"non-HTTP contract entrypoint {served_path} must not appear in OpenAPI paths")
                key = route_key(method_up, served_path)
                candidates = http_by_key.get(key)
                if not candidates:
                    errors.append(f"missing in contract: {method_up} {served_path}")
                    continue
                route = candidates.pop(0)
                cid = route.get("contract_id", key)
                matched.append(f"{method_up} {served_path}")

                # Check authentication parity when OpenAPI declares security or securitySchemes.
                eff_sec = op_obj.get("security", global_security)
                if eff_sec is not None:
                    oa_requires_auth = isinstance(eff_sec, list) and any(
                        isinstance(entry, dict) and len(entry) > 0 for entry in eff_sec
                    )
                    if bool(route.get("auth_required")) != oa_requires_auth:
                        errors.append(
                            f"{cid}: auth_required={route.get('auth_required')} disagrees with OpenAPI security on {method_up} {served_path}"
                        )
                    auth_scheme = route.get("auth_scheme")
                    if oa_requires_auth and isinstance(auth_scheme, str) and isinstance(sec_schemes, dict) and sec_schemes:
                        referenced_defs = [
                            sec_schemes[sname]
                            for entry in eff_sec if isinstance(entry, dict)
                            for sname in entry.keys() if sname in sec_schemes
                        ]
                        if referenced_defs and not _openapi_scheme_matches(auth_scheme, referenced_defs):
                            errors.append(
                                f"{cid}: auth_scheme '{auth_scheme}' mismatches OpenAPI securitySchemes on {method_up} {served_path}"
                            )

                # Check status code and response schema parity.
                responses = op_obj.get("responses") if isinstance(op_obj.get("responses"), dict) else {}
                exp_status = route.get("success_status")
                if isinstance(exp_status, int) and responses:
                    if str(exp_status) not in responses:
                        errors.append(
                            f"{cid}: expected success_status {exp_status} missing from OpenAPI responses on {method_up} {served_path}"
                        )
                    else:
                        resp_entry = responses.get(str(exp_status)) or {}
                        content = resp_entry.get("content") if isinstance(resp_entry, dict) else None
                        if exp_status == 204 and content:
                            errors.append(f"{cid}: HTTP 204 must not declare response body content in OpenAPI")
                        resp_ref = route.get("response_schema_ref")
                        if exp_status != 204 and isinstance(resp_ref, str) and isinstance(content, dict):
                            app_json = content.get("application/json")
                            oa_resp_sc = _resolve_openapi_schema(
                                app_json.get("schema") if isinstance(app_json, dict) else None,
                                openapi_doc,
                            )
                            _compare_wire_and_openapi_fields(
                                cid,
                                "response",
                                schemas.get(resp_ref),
                                oa_resp_sc,
                                errors,
                            )

                # Check request body field types when OpenAPI declares application/json schema.
                req_body = op_obj.get("requestBody") if isinstance(op_obj.get("requestBody"), dict) else None
                req_ref = route.get("request_schema_ref")
                if req_body and isinstance(req_ref, str):
                    req_content = req_body.get("content") if isinstance(req_body.get("content"), dict) else {}
                    app_json = req_content.get("application/json")
                    oa_req_sc = _resolve_openapi_schema(
                        app_json.get("schema") if isinstance(app_json, dict) else None,
                        openapi_doc,
                    )
                    _compare_wire_and_openapi_fields(
                        cid,
                        "request",
                        schemas.get(req_ref),
                        oa_req_sc,
                        errors,
                    )

    for remaining_list in http_by_key.values():
        for route in remaining_list:
            errors.append(
                f"missing in OpenAPI: {route.get('method')} {route.get('path_or_entrypoint')} ({route.get('contract_id')})"
            )

    return {
        "ok": len(errors) == 0,
        "matched": sorted(matched),
        "errors": errors,
    }


def _compare_wire_and_openapi_fields(cid, direction, wire_sc, oa_sc, errors):
    if not isinstance(wire_sc, dict) or not isinstance(oa_sc, dict):
        return
    wire_props = wire_sc.get("properties")
    oa_props = oa_sc.get("properties")
    if not isinstance(wire_props, dict) or not isinstance(oa_props, dict) or not oa_props:
        return
    oa_req = set(x for x in (oa_sc.get("required") or []) if isinstance(x, str))
    for req_field in sorted(oa_req):
        if req_field not in wire_props:
            errors.append(f"{cid}.{direction}.{req_field}: required in OpenAPI, missing in contract schema")
    for fname, fspec in wire_props.items():
        if fname in oa_props and isinstance(oa_props[fname], dict):
            w_fam = _type_family(fspec)
            o_fam = _type_family(oa_props[fname])
            wire_type = fspec.get("type") if isinstance(fspec, dict) else fspec
            openapi_type = oa_props[fname].get("type")
            wire_nullable = fname in (wire_sc.get("nullable") or []) or (
                isinstance(wire_type, str) and wire_type.endswith("|null")
            )
            if isinstance(openapi_type, (str, list)):
                openapi_nullable = openapi_type == "null" or (
                    isinstance(openapi_type, list) and "null" in openapi_type
                )
                if wire_nullable != openapi_nullable:
                    errors.append(f"{cid}.{direction}.{fname}: nullability disagrees with OpenAPI")
            if w_fam != "unknown" and o_fam != "unknown" and w_fam != o_fam:
                if not ({w_fam, o_fam} <= {"string", "enum"}):
                    errors.append(
                        f"{cid}.{direction}.{fname}: contract type '{w_fam}' disagrees with OpenAPI type '{o_fam}'"
                    )


def evaluate_module_7c_contract(
    doc,
    openapi_doc=None,
    handler_inventory=None,
    allow_legacy_inspection=False,
    walk_banned_assertions=None,
):
    """Evaluate IC.R1..IC.R8 and outstanding evidence on a module-7c contract."""
    version = doc.get("contract_version", "1")
    r1 = []
    r2 = []
    r3 = []
    r4 = []
    r5 = []
    r6 = []
    r7 = []
    outstanding = []

    if version not in ("1", "2"):
        r1.append(f"/contract_version: unsupported version {version!r}")

    for req_str in ("project_id", "project_name", "produced_at", "produced_by"):
        if not _is_nonempty_str(doc.get(req_str)):
            r1.append(f"/{req_str}: must be a non-empty string")

    routes = doc.get("routes")
    if not isinstance(routes, list) or not routes:
        r1.append("/routes: must be a non-empty list")
        routes = []

    schemas = doc.get("schemas")
    if not isinstance(schemas, dict):
        r1.append("/schemas: must be an object")
        schemas = {}

    gs = doc.get("grants_and_standins")
    if not isinstance(gs, dict):
        r1.append("/grants_and_standins: must be an object")
        gs = {}
    principals = gs.get("principals") if isinstance(gs.get("principals"), list) else None
    consumed = gs.get("consumed_operations") if isinstance(gs.get("consumed_operations"), list) else None
    events = gs.get("event_types") if isinstance(gs.get("event_types"), list) else None
    if principals is None:
        r1.append("/grants_and_standins/principals: must be a list")
        principals = []
    if consumed is None:
        r1.append("/grants_and_standins/consumed_operations: must be a list")
        consumed = []
    if events is None:
        r1.append("/grants_and_standins/event_types: must be a list")
        events = []

    ui_hooks = doc.get("ui_hooks")
    if not isinstance(ui_hooks, list):
        r1.append("/ui_hooks: must be a list")
        ui_hooks = []

    story_ids = doc.get("story_ids")
    if not isinstance(story_ids, list) or not story_ids:
        outstanding.append("story_ids: contract carries no linked user story IDs")

    route_by_id = {}
    for idx, r in enumerate(routes):
        if not isinstance(r, dict):
            r1.append(f"/routes/{idx}: must be an object")
            continue
        cid = r.get("contract_id")
        if not _is_nonempty_str(cid):
            r1.append(f"/routes/{idx}/contract_id: must be a non-empty string")
            continue
        if cid in route_by_id:
            r1.append(f"{cid}: duplicate route contract_id")
        route_by_id[cid] = r

        for sfield in ("interface_id", "path_or_entrypoint", "producer_subsystem", "consumer_subsystem"):
            if not _is_nonempty_str(r.get(sfield)):
                r1.append(f"{cid}: missing {sfield}")
        if not isinstance(r.get("auth_required"), bool):
            r1.append(f"{cid}: auth_required must be boolean")
        if not isinstance(r.get("idempotent"), bool):
            r1.append(f"{cid}: idempotent must be boolean")
        if not _is_pos_number(r.get("p95_budget_ms")):
            r1.append(f"{cid}: p95_budget_ms must be a positive number")
        if not isinstance(r.get("error_codes"), list) or any(not _is_nonempty_str(c) for c in r["error_codes"]):
            r1.append(f"{cid}: error_codes must be a list of non-empty strings")

        allowed_kinds = ROUTE_KINDS_V2 if version == "2" else ROUTE_KINDS_V1
        kind = r.get("kind")
        if kind not in allowed_kinds:
            r1.append(f"{cid}: invalid kind {kind!r} for contract_version={version}")

        if kind == "existing" or r.get("existing") is True:
            inv_set = set(handler_inventory or []) if handler_inventory is not None else None
            if inv_set is None:
                outstanding.append(f"{cid}: claims existing handler without handler inventory evidence")
            elif cid not in inv_set and r.get("path_or_entrypoint") not in inv_set:
                r7.append(f"{cid}: existing route missing from supplied handler inventory")

    principal_names = set()
    grants_by_route = {cid: [] for cid in route_by_id}
    for idx, p in enumerate(principals):
        if not isinstance(p, dict):
            r4.append(f"principal:{idx}")
            continue
        pname = p.get("principal")
        allowed = p.get("allowed_contracts")
        scopes = p.get("scopes")
        bad_p = False
        if not _is_nonempty_str(pname) or pname in principal_names:
            bad_p = True
        else:
            principal_names.add(pname)
        if not isinstance(allowed, list) or not allowed or any(c not in route_by_id for c in allowed):
            bad_p = True
        if not isinstance(scopes, list) or not scopes or any(not _is_nonempty_str(s) for s in scopes):
            bad_p = True
        if bad_p:
            r4.append(f"principal:{pname or idx}")
            if version == "2":
                r1.append(f"principal:{pname or idx}: duplicate principal, empty scopes, or unknown granted contract")
        else:
            for c in allowed:
                grants_by_route[c].append(p)

    declared_events = set()
    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            r1.append(f"/grants_and_standins/event_types/{idx}: must be an object")
            continue
        ename = ev.get("event_name")
        sref = ev.get("schema_ref")
        delivery = ev.get("delivery")
        if not _is_nonempty_str(ename) or not _is_nonempty_str(sref) or delivery not in EVENT_DELIVERIES:
            r1.append(f"/grants_and_standins/event_types/{idx}: invalid event definition")
            continue
        declared_events.add((ename, sref))
        sc_entry = schemas.get(sref)
        if not isinstance(sc_entry, dict) or sc_entry.get("strict") is not True:
            r2.append(f"event:{ename}")

    if version == "1":
        outstanding.append(
            "contract_version=1: legacy export lacks verified operations, auth_scheme, and HTTP status codes; regenerate version 2"
        )
        if not allow_legacy_inspection:
            r1.append("legacy contract_version=1 requires regeneration to version 2 before passing verification")
    elif version == "2":
        ops = doc.get("operations")
        if not isinstance(ops, list) or not ops:
            r1.append("/operations: version 2 contract requires non-empty operations list")
            ops = []
        op_by_id = {}
        for idx, op in enumerate(ops):
            if not isinstance(op, dict) or not _is_nonempty_str(op.get("contract_id")):
                r1.append(f"/operations/{idx}: missing contract_id")
                continue
            oid = op["contract_id"]
            if oid in op_by_id:
                r1.append(f"{oid}: duplicate operation contract_id")
            op_by_id[oid] = op
        if set(op_by_id.keys()) != set(route_by_id.keys()):
            r1.append("routes and operations must have a 1:1 contract_id bijection")

        for cid, route in route_by_id.items():
            kind = route.get("kind")
            http = kind == "http"
            method = route.get("method")
            status = route.get("success_status")
            auth_scheme = route.get("auth_scheme")
            resp_ref = route.get("response_schema_ref")
            req_ref = route.get("request_schema_ref")
            bodyless = http and status == 204

            if auth_scheme not in AUTH_MODES:
                r1.append(f"{cid}: invalid auth_scheme {auth_scheme!r}")
            expected_auth = auth_scheme not in ("none", "in-process")
            grants = grants_by_route.get(cid, [])
            if route.get("auth_required") != expected_auth or expected_auth != (len(grants) > 0):
                r1.append(f"{cid}: auth_scheme disagrees with auth_required or principal grants")

            if http:
                if not str(route.get("path_or_entrypoint", "")).startswith("/"):
                    r1.append(f"{cid}: HTTP path_or_entrypoint must start with '/'")
                if method not in HTTP_METHODS:
                    r1.append(f"{cid}: HTTP route requires a valid HTTP method")
                if not isinstance(status, int) or isinstance(status, bool) or not (200 <= status <= 299):
                    r1.append(f"{cid}: HTTP route requires success_status in 200..299")
            else:
                if method is not None:
                    r1.append(f"{cid}: non-HTTP {kind} route must not set method")
                if status is not None:
                    r1.append(f"{cid}: non-HTTP {kind} route must not set success_status")

            if bodyless != (resp_ref is None):
                r1.append(f"{cid}: null response_schema_ref is allowed and required only for HTTP 204")
            if not _is_nonempty_str(req_ref):
                r1.append(f"{cid}: request_schema_ref must be a non-empty string")
            if not bodyless and not _is_nonempty_str(resp_ref):
                r1.append(f"{cid}: response_schema_ref must be a non-empty string")

            if kind == "event" and (route.get("path_or_entrypoint"), req_ref) not in declared_events:
                r1.append(f"{cid}: event route must match a declared grants_and_standins.event_types entry")

            op = op_by_id.get(cid)
            if op is not None:
                ta = op.get("transport_and_auth") if isinstance(op.get("transport_and_auth"), dict) else {}
                rr = op.get("request_and_response") if isinstance(op.get("request_and_response"), dict) else {}
                er = op.get("errors_and_retries") if isinstance(op.get("errors_and_retries"), dict) else {}
                sv = op.get("sla_and_verification") if isinstance(op.get("sla_and_verification"), dict) else {}
                tr = op.get("traceability") if isinstance(op.get("traceability"), dict) else {}
                op_principals = ta.get("principals") if isinstance(ta.get("principals"), list) else []
                grant_names = [g["principal"] for g in grants]
                if (
                    ta.get("kind") != kind
                    or ta.get("method") != method
                    or ta.get("path_or_entrypoint") != route.get("path_or_entrypoint")
                    or ta.get("auth_scheme") != auth_scheme
                    or ta.get("auth_required") != expected_auth
                    or len(op_principals) != len(grant_names)
                    or set(op_principals) != set(grant_names)
                    or tr.get("interface_id") != route.get("interface_id")
                ):
                    r1.append(f"{cid}: operation transport, principals, or interface_id disagrees with route")
                if (
                    rr.get("success_status") != status
                    or rr.get("request_schema_ref") != req_ref
                    or rr.get("response_schema_ref") != resp_ref
                ):
                    r1.append(f"{cid}: operation request_and_response disagrees with route")
                if (
                    er.get("idempotent") != route.get("idempotent")
                    or er.get("error_codes") != route.get("error_codes")
                    or sv.get("p95_budget_ms") != route.get("p95_budget_ms")
                ):
                    r1.append(f"{cid}: operation errors, idempotency, or p95_budget_ms disagrees with route")

    # IC.R2: Wire schema existence and strict=True
    for cid, route in route_by_id.items():
        for ref_key in (route.get("request_schema_ref"), route.get("response_schema_ref")):
            if ref_key is None:
                if not (version == "2" and route.get("kind") == "http" and route.get("success_status") == 204):
                    r2.append(cid)
                continue
            sc_entry = schemas.get(ref_key) if isinstance(ref_key, str) else None
            if not isinstance(sc_entry, dict) or sc_entry.get("strict") is not True or not isinstance(sc_entry.get("properties"), dict):
                r2.append(cid)

    # IC.R3: Schema property definitions, required/nullable membership, and prototype-key hygiene
    for skey, sc_entry in schemas.items():
        if not isinstance(sc_entry, dict):
            r3.append(skey)
            continue
        props = sc_entry.get("properties")
        req = sc_entry.get("required")
        nul = sc_entry.get("nullable")
        bad_sc = (
            not _is_nonempty_str(sc_entry.get("name"))
            or not isinstance(sc_entry.get("strict"), bool)
            or not isinstance(props, dict)
            or not isinstance(req, list)
            or not isinstance(nul, list)
        )
        if not bad_sc:
            if any(k in RESERVED_PROTO_KEYS for k in props):
                bad_sc = True
            if any(not isinstance(v, dict) or not _is_nonempty_str(v.get("type")) for v in props.values()):
                bad_sc = True
            if any(k not in props for k in req) or any(k not in props for k in nul):
                bad_sc = True
        if bad_sc:
            r3.append(skey)

    # IC.R4: Mutating HTTP error_codes, auth grants, and deterministic local stand-ins
    granted_all = {c for p in principals if isinstance(p, dict) for c in (p.get("allowed_contracts") or [])}
    for cid, route in route_by_id.items():
        if route.get("kind") == "http" and str(route.get("method", "")).upper() in MUTATING_HTTP_METHODS:
            if not route.get("error_codes") or not isinstance(route.get("idempotent"), bool):
                r4.append(cid)
        if route.get("auth_required") is True and cid not in granted_all:
            r4.append(cid)

    if consumed:
        outstanding.append(
            f"consumed_operations: {len(consumed)} external operation(s) rely on local stand-in endpoints until live integration"
        )
    for idx, cop in enumerate(consumed):
        if not isinstance(cop, dict):
            r4.append(f"consumed:{idx}")
            continue
        ccid = cop.get("contract_id") or f"consumed:{idx}"
        if (
            not _is_nonempty_str(cop.get("contract_id"))
            or not _is_nonempty_str(cop.get("external_system"))
            or not is_local_standin(cop.get("standin_endpoint"))
        ):
            r4.append(f"standin:{ccid}")

    # IC.R5: UI hook test_id syntax and linked contract existence
    for idx, hook in enumerate(ui_hooks):
        if not isinstance(hook, dict):
            r5.append(f"hook:{idx}")
            continue
        hid = hook.get("hook_id") or f"hook:{idx}"
        tid = hook.get("test_id")
        linked = hook.get("linked_contract_id")
        if (
            not _is_nonempty_str(hook.get("hook_id"))
            or not isinstance(tid, str)
            or not TEST_ID_RE.match(tid)
            or not _is_nonempty_str(hook.get("route_path"))
            or hook.get("element_role") not in ELEMENT_ROLES
            or (linked is not None and linked not in route_by_id)
        ):
            r5.append(hid)

    # IC.R6: Zero behavioral assertions in wire contract
    if walk_banned_assertions is not None:
        walk_banned_assertions(doc, "", r6)
    for idx, hook in enumerate(ui_hooks):
        if isinstance(hook, dict) and isinstance(hook.get("test_id"), str) and ASSERTION_VERB_RE.search(hook["test_id"]):
            r6.append(f"/ui_hooks/{idx}/test_id: banned assertion verb in {hook['test_id']!r}")

    # IC.R7: Duplicate HTTP route check + bidirectional OpenAPI alignment
    seen_http = set()
    for cid, route in route_by_id.items():
        if route.get("kind") == "http" and _is_nonempty_str(route.get("method")):
            sig = route_key(route["method"], route.get("path_or_entrypoint", ""))
            if sig in seen_http:
                r7.append(f"{cid}: duplicate HTTP route {sig}")
            seen_http.add(sig)

    openapi_result = None
    if openapi_doc is not None:
        openapi_result = reconcile_with_openapi(doc, openapi_doc)
        r7.extend(openapi_result["errors"])

    return {
        "version": version,
        "r1": r1,
        "r2": sorted(set(r2)),
        "r3": sorted(set(r3)),
        "r4": sorted(set(r4)),
        "r5": sorted(set(r5)),
        "r6": r6,
        "r7": r7,
        "openapi": openapi_result,
        "outstanding_evidence": outstanding,
    }


def _safe_relpath(raw_name):
    if not isinstance(raw_name, str) or not raw_name or "\\" in raw_name or raw_name.startswith("/"):
        raise SC.BadInput(f"unsafe bundle member path: {raw_name!r}")
    parts = raw_name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise SC.BadInput(f"unsafe bundle member path: {raw_name!r}")
    norm = posixpath.normpath(raw_name)
    if norm.startswith("..") or norm.startswith("/"):
        raise SC.BadInput(f"unsafe bundle member path: {raw_name!r}")
    return norm


def load_bundle_members(bundle_path):
    """Load bundle members into memory after checking path safety and ambiguity."""
    if not os.path.exists(bundle_path):
        raise SC.BadInput(f"bundle {bundle_path} does not exist")
    members = {}
    lower_seen = {}
    if os.path.isfile(bundle_path):
        if not zipfile.is_zipfile(bundle_path):
            raise SC.BadInput(f"bundle {bundle_path} is neither a directory nor a ZIP archive")
        with zipfile.ZipFile(bundle_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = _safe_relpath(info.filename)
                low = rel.lower()
                if rel in members or low in lower_seen:
                    raise SC.BadInput(f"duplicate or ambiguous bundle member: {rel}")
                lower_seen[low] = rel
                members[rel] = zf.read(info.filename)
    else:
        for root, dirs, files in os.walk(bundle_path):
            dirs.sort()
            for fname in sorted(files):
                full = os.path.join(root, fname)
                if os.path.islink(full):
                    raise SC.BadInput(f"refusing symlink in bundle directory: {full}")
                rel_os = os.path.relpath(full, bundle_path).replace(os.sep, "/")
                rel = _safe_relpath(rel_os)
                low = rel.lower()
                if rel in members or low in lower_seen:
                    raise SC.BadInput(f"duplicate or ambiguous bundle member: {rel}")
                lower_seen[low] = rel
                with open(full, "rb") as f:
                    members[rel] = f.read()
    if not members:
        raise SC.BadInput(f"bundle {bundle_path} contains no files")
    return members


def _sha256_raw(data):
    return hashlib.sha256(data).hexdigest()


def _parse_member_json(members, path, errors):
    raw = members.get(path)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        errors.append(f"{path}: invalid JSON ({exc})")
        return None


def _check_member_inventory(manifest, members, format_errors, agreement_errors):
    if manifest.get("import_format") != "module-7c.design-bundle.v2":
        format_errors.append("manifest.json: unsupported import_format")
        return []
    inventory = manifest.get("members")
    if not isinstance(inventory, list):
        format_errors.append("manifest.json: members must be an array")
        return []

    seen = set()
    verified = []
    for entry in inventory:
        path = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(path, str) or path == "manifest.json" or path in seen:
            format_errors.append(f"manifest.json: invalid or duplicate member {path!r}")
            continue
        seen.add(path)
        raw = members.get(path)
        if raw is None or entry.get("bytes_size") != len(raw) or entry.get("sha256") != _sha256_raw(raw):
            agreement_errors.append(f"{path}: member bytes disagree with manifest.json")
            continue
        if "version" in entry:
            doc = _parse_member_json(members, path, format_errors)
            payload = doc.get("data", doc) if isinstance(doc, dict) else None
            version = (payload.get("contract_version") or payload.get("openapi") or
                       payload.get("_schema")) if isinstance(payload, dict) else None
            if version is None or entry["version"] != version:
                agreement_errors.append(f"{path}: member version disagrees with manifest.json")
                continue
        verified.append(path)
    for path in sorted(set(members) - seen - {"manifest.json"}):
        agreement_errors.append(f"{path}: missing from manifest.json member inventory")
    return verified


def inspect_bundle(bundle_path, walk_banned_assertions=None):
    """Offline validator for an exported design ZIP or unpacked bundle directory."""
    members = load_bundle_members(bundle_path)
    format_errors = []
    agreement_errors = []
    outstanding = []
    verified_hashes = []

    manifest = _parse_member_json(members, "manifest.json", format_errors)
    if manifest is None:
        format_errors.append("manifest.json: missing from bundle")
    elif not isinstance(manifest, dict):
        format_errors.append("manifest.json: must be a JSON object")
        manifest = None

    manifest_by_path = {}
    if manifest is not None:
        bver = manifest.get("bundle_version")
        if bver not in ("v2",):
            format_errors.append(f"manifest.json: unsupported bundle_version {bver!r}")
        if "import_format" in manifest or "members" in manifest:
            verified_hashes = _check_member_inventory(manifest, members, format_errors, agreement_errors)
        fetch_errors = manifest.get("fetch_errors")
        if isinstance(fetch_errors, dict) and fetch_errors:
            for key, reason in sorted(fetch_errors.items()):
                outstanding.append(f"manifest.fetch_errors.{key}: {reason}")
        for idx, art in enumerate(manifest.get("artifacts") or []):
            if not isinstance(art, dict):
                format_errors.append(f"manifest.json#/artifacts/{idx}: must be an object")
                continue
            bpath = art.get("bundle_path")
            if isinstance(bpath, str) and bpath:
                if bpath in manifest_by_path:
                    agreement_errors.append(f"manifest.json: duplicate bundle_path {bpath}")
                manifest_by_path[bpath] = art

    # Verify manifest byte sizes and sha256 digests before semantic cross-checks.
    for bpath, art in sorted(manifest_by_path.items()):
        status = art.get("status")
        raw = members.get(bpath)
        if raw is None:
            agreement_errors.append(f"manifest.json references missing member {bpath}")
            continue
        exp_size = art.get("bytes_size")
        if isinstance(exp_size, int) and exp_size != len(raw):
            agreement_errors.append(f"{bpath}: byte length {len(raw)} != manifest bytes_size {exp_size}")
        exp_sha = art.get("sha256")
        if status == "ready" and isinstance(exp_sha, str) and exp_sha:
            raw_sha = _sha256_raw(raw)
            matched_sha = raw_sha == exp_sha
            if not matched_sha and bpath.endswith(".json"):
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                    matched_sha = SC.sha256_canonical(parsed) == exp_sha
                except (UnicodeDecodeError, ValueError):
                    matched_sha = False
            if not matched_sha:
                agreement_errors.append(f"{bpath}: sha256 mismatch against manifest ({exp_sha})")
            elif bpath not in verified_hashes:
                verified_hashes.append(bpath)
        elif status != "ready":
            outstanding.append(f"{bpath}: artifact status is {status!r}")

    contract_candidates = [p for p in ("interface_contract_v1.json", "artifacts/interface_contract_v1.json") if p in members]
    if len(contract_candidates) > 1:
        # Both root and artifacts copy can appear; verify they hold identical canonical JSON.
        c0 = _parse_member_json(members, contract_candidates[0], format_errors)
        c1 = _parse_member_json(members, contract_candidates[1], format_errors)
        if c0 is not None and c1 is not None and SC.sha256_canonical(c0) != SC.sha256_canonical(c1):
            agreement_errors.append("root interface_contract_v1.json and artifacts/interface_contract_v1.json disagree")
    contract_path = contract_candidates[0] if contract_candidates else None
    contract_doc = _parse_member_json(members, contract_path, format_errors) if contract_path else None

    openapi_doc = _parse_member_json(members, "openapi.json", format_errors) if "openapi.json" in members else None
    if openapi_doc is None:
        outstanding.append("openapi.json: absent from bundle")

    contract_format = "missing"
    contract_version = None
    openapi_matched = []
    if contract_doc is None:
        format_errors.append("interface_contract_v1.json: missing from bundle")
    elif has_ambiguous_contract_shape(contract_doc):
        contract_format = "ambiguous"
        format_errors.append("interface_contract_v1.json: ambiguous or unsupported contract schema")
    elif is_module_7c_contract(contract_doc):
        contract_format = MODULE_7C_SCHEMA
        contract_version = str(contract_doc.get("contract_version", "1"))
        res = evaluate_module_7c_contract(
            contract_doc,
            openapi_doc=openapi_doc,
            allow_legacy_inspection=True,
            walk_banned_assertions=walk_banned_assertions,
        )
        for rule_name, items in (
            ("IC.R1", res["r1"]),
            ("IC.R2", res["r2"]),
            ("IC.R3", res["r3"]),
            ("IC.R4", res["r4"]),
            ("IC.R5", res["r5"]),
            ("IC.R6", res["r6"]),
        ):
            for item in items:
                format_errors.append(f"{rule_name}: {item}")
        for item in res["r7"]:
            agreement_errors.append(f"IC.R7: {item}")
        if res["openapi"]:
            openapi_matched = res["openapi"]["matched"]
        outstanding.extend(res["outstanding_evidence"])
    else:
        contract_format = "prd.native.v1"
        contract_version = str(contract_doc.get("contract_version", ""))

    contract_sha = SC.sha256_canonical(contract_doc) if isinstance(contract_doc, dict) else None

    # Cross-check acceptance coverage, verification pack, and slice plans against contract_sha and suite_sha.
    cov_doc = _parse_member_json(members, "tests/acceptance/coverage.json", format_errors) if "tests/acceptance/coverage.json" in members else None
    suite_sha = cov_doc.get("suite_sha") if isinstance(cov_doc, dict) else None
    if cov_doc is None:
        outstanding.append("tests/acceptance/coverage.json: acceptance suite absent from bundle")
    elif isinstance(cov_doc, dict):
        cov_ic = cov_doc.get("interface_contract")
        if isinstance(cov_ic, dict) and contract_sha and cov_ic.get("sha256") and cov_ic.get("sha256") != contract_sha:
            agreement_errors.append(
                f"tests/acceptance/coverage.json: interface_contract.sha256 {cov_ic.get('sha256')} != {contract_sha}"
            )
        if int(cov_doc.get("hitl_count", 0) or 0) > 0:
            outstanding.append(f"acceptance-suite: {cov_doc['hitl_count']} human-in-the-loop check(s) pending review")
        outstanding.append("AS.R9: design-emitted acceptance skeletons have not yet received independent review")

    suite_path = "tests/acceptance/acceptance-suite.json"
    suite = _parse_member_json(members, suite_path, format_errors)
    expected_bindings = None
    if isinstance(suite, dict):
        aliases = suite.get("obligation_bindings")
        tests = suite.get("tests")
        ledger = aliases.get("entries") if isinstance(aliases, dict) else None
        if not isinstance(tests, list) or not isinstance(ledger, list) or aliases.get("version") != "1":
            format_errors.append(f"{suite_path}: invalid compiled obligations")
        else:
            digest_inputs = {key: suite.get(key) for key in
                             ("tests", "manifest", "interface_contract", "obligation_bindings")}
            suite_contract = suite.get("interface_contract")
            if (SC.sha256_canonical(digest_inputs) != suite_sha or suite.get("suite_sha") != suite_sha or
                    not isinstance(suite_contract, dict) or suite_contract.get("sha256") != contract_sha):
                agreement_errors.append(f"{suite_path}: stale suite or contract digest")
            expected_bindings = {}
            test_map = {t["test_sha"]: t for t in tests if isinstance(t, dict) and isinstance(t.get("test_sha"), str)}
            seen_aliases = set()
            seen_obligations = set()
            for binding in ledger:
                if not isinstance(binding, dict):
                    format_errors.append(f"{suite_path}: invalid binding")
                    continue
                alias, obligation, digest = (binding.get(key) for key in ("test_row_id", "obligation_id", "test_sha"))
                if (not isinstance(alias, str) or not isinstance(obligation, str) or
                        alias in seen_aliases or obligation in seen_obligations):
                    agreement_errors.append(f"{suite_path}: duplicate or invalid obligation binding")
                    continue
                seen_aliases.add(alias)
                seen_obligations.add(obligation)
                if digest is None:
                    continue
                test = test_map.pop(digest, None) if isinstance(digest, str) else None
                if test is None or test.get("obligation_id", test.get("source_ref")) != obligation:
                    agreement_errors.append(f"{suite_path}: {alias} does not resolve to its compiled test")
                else:
                    expected_bindings[alias] = (obligation, digest, test.get("source_ref"), test.get("verify_kind"))
            if test_map:
                agreement_errors.append(f"{suite_path}: compiled tests without bindings")

    vp_path = "artifacts/verification_pack_v1.json" if "artifacts/verification_pack_v1.json" in members else None
    vp_doc = _parse_member_json(members, vp_path, format_errors) if vp_path else None
    vp_tr_ids = set()
    if vp_doc is not None and isinstance(vp_doc, dict):
        vp_ic = vp_doc.get("interface_contract")
        if isinstance(vp_ic, dict):
            if contract_sha and vp_ic.get("sha256") != contract_sha:
                agreement_errors.append(f"{vp_path}: interface_contract.sha256 != {contract_sha}")
            if contract_version and str(vp_ic.get("version")) != contract_version:
                agreement_errors.append(f"{vp_path}: interface_contract.version != {contract_version}")
        vp_as = vp_doc.get("acceptance_suite")
        if isinstance(vp_as, dict) and suite_sha and vp_as.get("suite_sha") != suite_sha:
            agreement_errors.append(f"{vp_path}: acceptance_suite.suite_sha != {suite_sha}")
        if expected_bindings is not None:
            entries = vp_as.get("binding_map") if isinstance(vp_as, dict) else None
            actual = {}
            for entry in entries if isinstance(entries, list) else []:
                alias = entry.get("test_row_id") if isinstance(entry, dict) else None
                if not isinstance(alias, str) or alias in actual:
                    agreement_errors.append(f"VP.R2: invalid or duplicate binding for {alias!r}")
                    continue
                actual[alias] = tuple(entry.get(key) for key in ("obligation_id", "test_sha", "source_ref", "verify_kind"))
            for alias in sorted(set(actual) | set(expected_bindings)):
                if actual.get(alias) != expected_bindings.get(alias):
                    agreement_errors.append(f"VP.R2: {alias} disagrees with the compiled suite")
        if vp_doc.get("status") == "design-seed":
            outstanding.append(f"{vp_path}: verification pack is at design-seed status until first-boot grounding")
        seen_trs = set()
        routes = contract_doc.get("routes") if isinstance(contract_doc, dict) else None
        route_kinds = {
            r["contract_id"]: r.get("kind")
            for r in (routes if isinstance(routes, list) else [])
            if isinstance(r, dict) and isinstance(r.get("contract_id"), str)
        }
        for b in vp_doc.get("test_bindings") or []:
            if not isinstance(b, dict):
                continue
            tid = b.get("test_row_id")
            if isinstance(tid, str) and tid in seen_trs:
                agreement_errors.append(f"{vp_path}: duplicate test_binding for {tid}")
            if isinstance(tid, str):
                seen_trs.add(tid)
                vp_tr_ids.add(tid)
            op_id = b.get("operation_id")
            if op_id is not None:
                if not isinstance(op_id, str) or op_id not in route_kinds:
                    agreement_errors.append(f"{vp_path}: {tid} references unknown operation {op_id}")
                elif b.get("surface") == "api" and route_kinds[op_id] != "http":
                    agreement_errors.append(
                        f"{vp_path}: {tid} labels non-HTTP {route_kinds[op_id]} operation {op_id} as HTTP api surface"
                    )
        if expected_bindings is not None and vp_tr_ids != set(expected_bindings):
            agreement_errors.append("VP.R2: wire binding IDs disagree with the compiled suite")

    sp_path = "artifacts/slice_plans_v1.json" if "artifacts/slice_plans_v1.json" in members else None
    sp_doc = _parse_member_json(members, sp_path, format_errors) if sp_path else None
    if sp_doc is not None and isinstance(sp_doc, dict):
        sp_ic = sp_doc.get("interface_contract")
        if isinstance(sp_ic, dict):
            if contract_sha and sp_ic.get("sha256") != contract_sha:
                agreement_errors.append(f"{sp_path}: interface_contract.sha256 != {contract_sha}")
        sp_as = sp_doc.get("acceptance_suite")
        if isinstance(sp_as, dict) and suite_sha and sp_as.get("suite_sha") != suite_sha:
            agreement_errors.append(f"{sp_path}: acceptance_suite.suite_sha != {suite_sha}")
        if expected_bindings is not None and (
            not isinstance(vp_doc, dict) or sp_as != vp_doc.get("acceptance_suite")
        ):
            agreement_errors.append("SP.R7: acceptance bindings disagree with verification-pack")
        if vp_tr_ids:
            covered = set()
            for sl in sp_doc.get("slices") or []:
                if isinstance(sl, dict):
                    covered.update(sl.get("acceptance_test_ids") or [])
            for d in sp_doc.get("deferred") or []:
                if isinstance(d, dict) and d.get("kind") == "test_row":
                    covered.add(d.get("id"))
            for missing_tr in sorted(vp_tr_ids - covered):
                agreement_errors.append(f"{sp_path}: missing test_row {missing_tr} from slices and deferred")
            for unknown_tr in sorted(covered - vp_tr_ids) if expected_bindings is not None else []:
                agreement_errors.append(f"SP.R7: unknown test_row {unknown_tr}")

    format_ok = len(format_errors) == 0 and contract_version != "1"
    agreement_ok = len(agreement_errors) == 0
    return {
        "_schema": "prd.bundle-import-report.v1",
        "verdict": "pass" if (format_ok and agreement_ok) else "fail",
        "format_validity": {
            "ok": format_ok,
            "contract_format": contract_format,
            "contract_version": contract_version,
            "errors": format_errors,
        },
        "cross_file_agreement": {
            "ok": agreement_ok,
            "manifest_hashes_verified": verified_hashes,
            "openapi_matched": openapi_matched,
            "errors": agreement_errors,
        },
        "outstanding_evidence": {
            "verified_complete": len(outstanding) == 0,
            "items": outstanding,
        },
    }
