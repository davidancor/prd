"""Semantic evaluator for module-7c interface contracts (IC.R1..IC.R7 and outstanding evidence)."""
from dataclasses import dataclass
import os
import sys
from typing import Any, Callable, Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from bi_openapi import (  # noqa: E402
    ASSERTION_VERB_RE,
    AUTH_MODES,
    ELEMENT_ROLES,
    EVENT_DELIVERIES,
    HTTP_METHODS,
    MUTATING_HTTP_METHODS,
    RESERVED_PROTO_KEYS,
    ROUTE_KINDS_V1,
    ROUTE_KINDS_V2,
    TEST_ID_RE,
    _is_nonempty_str,
    _is_pos_number,
    is_local_standin,
    reconcile_with_openapi,
    route_key,
)


@dataclass(frozen=True)
class EvalOptions:
    """Configuration for evaluate_module_7c_contract without boolean flag parameters."""

    openapi_doc: Optional[dict[str, Any]] = None
    handler_inventory: Optional[Sequence[str]] = None
    legacy_mode: str = "strict"
    walk_banned_assertions: Optional[Callable[[Any, str, list[str]], None]] = None


def _extract_sections(doc, r1, outstanding):
    version = doc.get("contract_version", "1")
    if version not in ("1", "2"):
        r1.append(f"/contract_version: unsupported version {version!r}")
    for field in ("project_id", "project_name", "produced_at", "produced_by"):
        if not _is_nonempty_str(doc.get(field)):
            r1.append(f"/{field}: must be a non-empty string")
    routes = doc.get("routes")
    if not isinstance(routes, list) or not routes:
        r1.append("/routes: must be a non-empty list")
        routes = []
    schemas = doc.get("schemas")
    if not isinstance(schemas, dict):
        r1.append("/schemas: must be an object")
        schemas = {}
    if not isinstance(doc.get("story_ids"), list) or not doc.get("story_ids"):
        outstanding.append("story_ids: contract carries no linked user story IDs")
    return version, routes, schemas


def _extract_grants_and_hooks(doc, r1):
    gs = doc.get("grants_and_standins")
    if not isinstance(gs, dict):
        r1.append("/grants_and_standins: must be an object")
        gs = {}
    out = []
    for key in ("principals", "consumed_operations", "event_types"):
        val = gs.get(key)
        if not isinstance(val, list):
            r1.append(f"/grants_and_standins/{key}: must be a list")
            val = []
        out.append(val)
    ui_hooks = doc.get("ui_hooks")
    if not isinstance(ui_hooks, list):
        r1.append("/ui_hooks: must be a list")
        ui_hooks = []
    return out[0], out[1], out[2], ui_hooks


def _validate_one_route(idx_route, version, state):
    idx, r = idx_route
    route_by_id, inv_set, r1, r7, outstanding = state
    if not isinstance(r, dict):
        r1.append(f"/routes/{idx}: must be an object")
        return
    cid = r.get("contract_id")
    if not _is_nonempty_str(cid):
        r1.append(f"/routes/{idx}/contract_id: must be a non-empty string")
        return
    if cid in route_by_id:
        r1.append(f"{cid}: duplicate route contract_id")
    route_by_id[cid] = r
    for sfield in ("interface_id", "path_or_entrypoint", "producer_subsystem", "consumer_subsystem"):
        if not _is_nonempty_str(r.get(sfield)):
            r1.append(f"{cid}: missing {sfield}")
    _validate_route_fields((cid, r), version, (inv_set, r1, r7, outstanding))


def _validate_route_fields(cid_route, version, state):
    cid, r = cid_route
    inv_set, r1, r7, outstanding = state
    if not isinstance(r.get("auth_required"), bool):
        r1.append(f"{cid}: auth_required must be boolean")
    if not isinstance(r.get("idempotent"), bool):
        r1.append(f"{cid}: idempotent must be boolean")
    if not _is_pos_number(r.get("p95_budget_ms")):
        r1.append(f"{cid}: p95_budget_ms must be a positive number")
    if not isinstance(r.get("error_codes"), list) or any(not _is_nonempty_str(c) for c in r["error_codes"]):
        r1.append(f"{cid}: error_codes must be a list of non-empty strings")
    allowed_kinds = ROUTE_KINDS_V2 if version == "2" else ROUTE_KINDS_V1
    if r.get("kind") not in allowed_kinds:
        r1.append(f"{cid}: invalid kind {r.get('kind')!r} for contract_version={version}")
    if r.get("kind") == "existing" or r.get("existing") is True:
        if inv_set is None:
            outstanding.append(f"{cid}: claims existing handler without handler inventory evidence")
        elif cid not in inv_set and r.get("path_or_entrypoint") not in inv_set:
            r7.append(f"{cid}: existing route missing from supplied handler inventory")


def _principal_bad(p, seen, route_by_id):
    pname, allowed, scopes = p.get("principal"), p.get("allowed_contracts"), p.get("scopes")
    return (
        not _is_nonempty_str(pname) or pname in seen
        or not isinstance(allowed, list) or not allowed or any(c not in route_by_id for c in allowed)
        or not isinstance(scopes, list) or not scopes or any(not _is_nonempty_str(s) for s in scopes)
    )


def _check_principals(principals, route_by_id, version_errs):
    version, r1, r4 = version_errs
    seen, grants_by_route = set(), {cid: [] for cid in route_by_id}
    for idx, p in enumerate(principals):
        if not isinstance(p, dict):
            r4.append(f"principal:{idx}")
            continue
        pname = p.get("principal")
        bad = _principal_bad(p, seen, route_by_id)
        if _is_nonempty_str(pname) and pname not in seen:
            seen.add(pname)
        if bad:
            r4.append(f"principal:{pname or idx}")
            if version == "2":
                r1.append(f"principal:{pname or idx}: duplicate principal, empty scopes, or unknown granted contract")
        else:
            for c in p["allowed_contracts"]:
                grants_by_route[c].append(p)
    return grants_by_route


def _check_events(events, schemas, errs):
    r1, r2 = errs
    declared = set()
    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            r1.append(f"/grants_and_standins/event_types/{idx}: must be an object")
            continue
        ename, sref, delivery = ev.get("event_name"), ev.get("schema_ref"), ev.get("delivery")
        if not _is_nonempty_str(ename) or not _is_nonempty_str(sref) or delivery not in EVENT_DELIVERIES:
            r1.append(f"/grants_and_standins/event_types/{idx}: invalid event definition")
            continue
        declared.add((ename, sref))
        sc_entry = schemas.get(sref)
        if not isinstance(sc_entry, dict) or sc_entry.get("strict") is not True:
            r2.append(f"event:{ename}")
    return declared


def _index_v2_ops(doc, route_by_id, r1):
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
    if set(op_by_id) != set(route_by_id):
        r1.append("routes and operations must have a 1:1 contract_id bijection")
    return op_by_id


def _op_transport_disagrees(route, grants, op):
    ta = op.get("transport_and_auth") if isinstance(op.get("transport_and_auth"), dict) else {}
    tr = op.get("traceability") if isinstance(op.get("traceability"), dict) else {}
    op_p = ta.get("principals") if isinstance(ta.get("principals"), list) else []
    grant_names = [g["principal"] for g in grants]
    expected_auth = route.get("auth_scheme") not in ("none", "in-process")
    return (
        ta.get("kind") != route.get("kind") or ta.get("method") != route.get("method")
        or ta.get("path_or_entrypoint") != route.get("path_or_entrypoint")
        or ta.get("auth_scheme") != route.get("auth_scheme") or ta.get("auth_required") != expected_auth
        or len(op_p) != len(grant_names) or set(op_p) != set(grant_names)
        or tr.get("interface_id") != route.get("interface_id")
    )


def _check_v2_op_parity(cid, route_grants, op_and_r1):
    route, grants = route_grants
    op, r1 = op_and_r1
    if op is None:
        return
    rr = op.get("request_and_response") if isinstance(op.get("request_and_response"), dict) else {}
    er = op.get("errors_and_retries") if isinstance(op.get("errors_and_retries"), dict) else {}
    sv = op.get("sla_and_verification") if isinstance(op.get("sla_and_verification"), dict) else {}
    if _op_transport_disagrees(route, grants, op):
        r1.append(f"{cid}: operation transport, principals, or interface_id disagrees with route")
    if (rr.get("success_status") != route.get("success_status")
            or rr.get("request_schema_ref") != route.get("request_schema_ref")
            or rr.get("response_schema_ref") != route.get("response_schema_ref")):
        r1.append(f"{cid}: operation request_and_response disagrees with route")
    if (er.get("idempotent") != route.get("idempotent") or er.get("error_codes") != route.get("error_codes")
            or sv.get("p95_budget_ms") != route.get("p95_budget_ms")):
        r1.append(f"{cid}: operation errors, idempotency, or p95_budget_ms disagrees with route")


def _check_v2_http_shape(cid, route, r1):
    kind, method, status = route.get("kind"), route.get("method"), route.get("success_status")
    if kind == "http":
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


def _check_v2_route(cid, route, ctx):
    grants_by_route, declared_events, op_by_id, r1 = ctx
    kind, auth_scheme = route.get("kind"), route.get("auth_scheme")
    resp_ref, req_ref = route.get("response_schema_ref"), route.get("request_schema_ref")
    bodyless = kind == "http" and route.get("success_status") == 204
    if auth_scheme not in AUTH_MODES:
        r1.append(f"{cid}: invalid auth_scheme {auth_scheme!r}")
    expected_auth, grants = auth_scheme not in ("none", "in-process"), grants_by_route.get(cid, [])
    if route.get("auth_required") != expected_auth or expected_auth != (len(grants) > 0):
        r1.append(f"{cid}: auth_scheme disagrees with auth_required or principal grants")
    _check_v2_http_shape(cid, route, r1)
    if bodyless != (resp_ref is None):
        r1.append(f"{cid}: null response_schema_ref is allowed and required only for HTTP 204")
    if not _is_nonempty_str(req_ref):
        r1.append(f"{cid}: request_schema_ref must be a non-empty string")
    if not bodyless and not _is_nonempty_str(resp_ref):
        r1.append(f"{cid}: response_schema_ref must be a non-empty string")
    if kind == "event" and (route.get("path_or_entrypoint"), req_ref) not in declared_events:
        r1.append(f"{cid}: event route must match a declared grants_and_standins.event_types entry")
    _check_v2_op_parity(cid, (route, grants), (op_by_id.get(cid), r1))


def _check_r2_r3_schemas(route_by_id, schemas, version_errs):
    version, r2, r3 = version_errs
    for cid, route in route_by_id.items():
        for ref_key in (route.get("request_schema_ref"), route.get("response_schema_ref")):
            if ref_key is None:
                if not (version == "2" and route.get("kind") == "http" and route.get("success_status") == 204):
                    r2.append(cid)
                continue
            sc = schemas.get(ref_key) if isinstance(ref_key, str) else None
            if not isinstance(sc, dict) or sc.get("strict") is not True or not isinstance(sc.get("properties"), dict):
                r2.append(cid)
    for skey, sc in schemas.items():
        if _schema_entry_bad(sc):
            r3.append(skey)


def _schema_entry_bad(sc):
    if not isinstance(sc, dict):
        return True
    props, req, nul = sc.get("properties"), sc.get("required"), sc.get("nullable")
    if (not _is_nonempty_str(sc.get("name")) or not isinstance(sc.get("strict"), bool)
            or not isinstance(props, dict) or not isinstance(req, list) or not isinstance(nul, list)):
        return True
    return (
        any(k in RESERVED_PROTO_KEYS for k in props)
        or any(not isinstance(v, dict) or not _is_nonempty_str(v.get("type")) for v in props.values())
        or any(k not in props for k in req) or any(k not in props for k in nul)
    )


def _check_consumed_standins(consumed, r4, outstanding):
    if consumed:
        outstanding.append(
            f"consumed_operations: {len(consumed)} external operation(s) rely on local stand-in endpoints until live integration"
        )
    for idx, cop in enumerate(consumed):
        if not isinstance(cop, dict):
            r4.append(f"consumed:{idx}")
            continue
        ccid = cop.get("contract_id") or f"consumed:{idx}"
        if (not _is_nonempty_str(cop.get("contract_id"))
                or not _is_nonempty_str(cop.get("external_system"))
                or not is_local_standin(cop.get("standin_endpoint"))):
            r4.append(f"standin:{ccid}")


def _check_r4_grants_standins(route_by_id, principals_consumed, errs_out):
    principals, consumed = principals_consumed
    r4, outstanding = errs_out
    granted = {c for p in principals if isinstance(p, dict) for c in (p.get("allowed_contracts") or [])}
    for cid, route in route_by_id.items():
        if route.get("kind") == "http" and str(route.get("method", "")).upper() in MUTATING_HTTP_METHODS:
            if not route.get("error_codes") or not isinstance(route.get("idempotent"), bool):
                r4.append(cid)
        if route.get("auth_required") is True and cid not in granted:
            r4.append(cid)
    _check_consumed_standins(consumed, r4, outstanding)


def _check_ui_hooks(ui_hooks, route_by_id, errs):
    r5, r6 = errs
    for idx, hook in enumerate(ui_hooks):
        if not isinstance(hook, dict):
            r5.append(f"hook:{idx}")
            continue
        hid, tid, linked = hook.get("hook_id") or f"hook:{idx}", hook.get("test_id"), hook.get("linked_contract_id")
        if (not _is_nonempty_str(hook.get("hook_id")) or not isinstance(tid, str) or not TEST_ID_RE.match(tid)
                or not _is_nonempty_str(hook.get("route_path")) or hook.get("element_role") not in ELEMENT_ROLES
                or (linked is not None and linked not in route_by_id)):
            r5.append(hid)
        if isinstance(tid, str) and ASSERTION_VERB_RE.search(tid):
            r6.append(f"/ui_hooks/{idx}/test_id: banned assertion verb in {tid!r}")


def _check_r5_r6_r7(doc, parts, opts):
    route_by_id, ui_hooks, r5, r6, r7 = parts
    _check_ui_hooks(ui_hooks, route_by_id, (r5, r6))
    if opts.walk_banned_assertions is not None:
        opts.walk_banned_assertions(doc, "", r6)
    seen_http = set()
    for cid, route in route_by_id.items():
        if route.get("kind") == "http" and _is_nonempty_str(route.get("method")):
            sig = route_key(route["method"], route.get("path_or_entrypoint", ""))
            if sig in seen_http:
                r7.append(f"{cid}: duplicate HTTP route {sig}")
            seen_http.add(sig)
    if opts.openapi_doc is None:
        return None
    oa_res = reconcile_with_openapi(doc, opts.openapi_doc)
    r7.extend(oa_res["errors"])
    return oa_res


def _check_version_specific(doc, version, ctx):
    route_by_id, grants_by_route, declared_events, legacy_mode, r1, outstanding = ctx
    if version == "1":
        outstanding.append(
            "contract_version=1: legacy export lacks verified operations, auth_scheme, and HTTP status codes; regenerate version 2"
        )
        if legacy_mode != "inspect":
            r1.append("legacy contract_version=1 requires regeneration to version 2 before passing verification")
    elif version == "2":
        op_by_id = _index_v2_ops(doc, route_by_id, r1)
        for cid, route in route_by_id.items():
            _check_v2_route(cid, route, (grants_by_route, declared_events, op_by_id, r1))


def evaluate_module_7c_contract(doc, options=None):
    """Evaluate IC.R1..IC.R7 and outstanding evidence on a module-7c contract."""
    opts = options or EvalOptions()
    r1, r2, r3, r4, r5, r6, r7, outstanding = [], [], [], [], [], [], [], []
    version, routes, schemas = _extract_sections(doc, r1, outstanding)
    principals, consumed, events, ui_hooks = _extract_grants_and_hooks(doc, r1)
    route_by_id = {}
    inv_set = set(opts.handler_inventory) if opts.handler_inventory is not None else None
    for idx, r in enumerate(routes):
        _validate_one_route((idx, r), version, (route_by_id, inv_set, r1, r7, outstanding))
    grants_by_route = _check_principals(principals, route_by_id, (version, r1, r4))
    declared_events = _check_events(events, schemas, (r1, r2))
    _check_version_specific(doc, version, (route_by_id, grants_by_route, declared_events, opts.legacy_mode, r1, outstanding))
    _check_r2_r3_schemas(route_by_id, schemas, (version, r2, r3))
    _check_r4_grants_standins(route_by_id, (principals, consumed), (r4, outstanding))
    oa_res = _check_r5_r6_r7(doc, (route_by_id, ui_hooks, r5, r6, r7), opts)
    return {
        "version": version, "r1": r1, "r2": sorted(set(r2)), "r3": sorted(set(r3)),
        "r4": sorted(set(r4)), "r5": sorted(set(r5)), "r6": r6, "r7": r7,
        "openapi": oa_res, "outstanding_evidence": outstanding,
    }
