"""Read-only validator and offline bundle importer for module-7c interface contracts.

Preserves native interface-contract v1 authoring while checking exported version 2
contracts, legacy version 1 exports, OpenAPI 3.1 alignment, and bundle manifests.
"""
import hashlib
import json
import os
import posixpath
import sys
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_CHANGE = os.path.normpath(os.path.join(_HERE, "..", "..", "change", "scripts"))
if _CHANGE not in sys.path:
    sys.path.insert(0, _CHANGE)

import stage_contract as SC  # noqa: E402
from bi_evaluate import (  # noqa: E402
    EvalOptions as EvalOptions,
    evaluate_module_7c_contract as evaluate_module_7c_contract,
)
from bi_openapi import (  # noqa: E402
    ASSERTION_VERB_RE as ASSERTION_VERB_RE,
    AUTH_MODES as AUTH_MODES,
    ELEMENT_ROLES as ELEMENT_ROLES,
    EVENT_DELIVERIES as EVENT_DELIVERIES,
    HTTP_METHODS as HTTP_METHODS,
    LOCAL_STANDIN_RE as LOCAL_STANDIN_RE,
    MODULE_7C_SCHEMA as MODULE_7C_SCHEMA,
    MUTATING_HTTP_METHODS as MUTATING_HTTP_METHODS,
    PATH_PARAM_RE as PATH_PARAM_RE,
    RESERVED_PROTO_KEYS as RESERVED_PROTO_KEYS,
    ROUTE_KINDS_V1 as ROUTE_KINDS_V1,
    ROUTE_KINDS_V2 as ROUTE_KINDS_V2,
    TEST_ID_RE as TEST_ID_RE,
    has_ambiguous_contract_shape as has_ambiguous_contract_shape,
    is_local_standin as is_local_standin,
    is_module_7c_contract as is_module_7c_contract,
    module_7c_counts as module_7c_counts,
    reconcile_with_openapi as reconcile_with_openapi,
    render_module_7c_markdown as render_module_7c_markdown,
    route_key as route_key,
)


def _safe_relpath(raw_name):
    if not isinstance(raw_name, str) or not raw_name or "\\" in raw_name or raw_name.startswith("/"):
        raise SC.BadInput(f"unsafe bundle member path: {raw_name!r}")
    if any(p in ("", ".", "..") for p in raw_name.split("/")):
        raise SC.BadInput(f"unsafe bundle member path: {raw_name!r}")
    norm = posixpath.normpath(raw_name)
    if norm.startswith("..") or norm.startswith("/"):
        raise SC.BadInput(f"unsafe bundle member path: {raw_name!r}")
    return norm


def _record_member(members, lower_seen, rel_data):
    rel, data = rel_data
    low = rel.lower()
    if rel in members or low in lower_seen:
        raise SC.BadInput(f"duplicate or ambiguous bundle member: {rel}")
    lower_seen[low] = rel
    members[rel] = data


def _load_zip_members(bundle_path, members, lower_seen):
    if not zipfile.is_zipfile(bundle_path):
        raise SC.BadInput(f"bundle {bundle_path} is neither a directory nor a ZIP archive")
    with zipfile.ZipFile(bundle_path, "r") as zf:
        for info in zf.infolist():
            if not info.is_dir():
                rel = _safe_relpath(info.filename)
                _record_member(members, lower_seen, (rel, zf.read(info.filename)))


def _load_dir_members(bundle_path, members, lower_seen):
    for root, dirs, files in os.walk(bundle_path):
        dirs.sort()
        for fname in sorted(files):
            full = os.path.join(root, fname)
            if os.path.islink(full):
                raise SC.BadInput(f"refusing symlink in bundle directory: {full}")
            rel = _safe_relpath(os.path.relpath(full, bundle_path).replace(os.sep, "/"))
            with open(full, "rb") as f:
                _record_member(members, lower_seen, (rel, f.read()))


def load_bundle_members(bundle_path):
    """Load bundle members into memory after checking path safety and ambiguity."""
    if not os.path.exists(bundle_path):
        raise SC.BadInput(f"bundle {bundle_path} does not exist")
    members, lower_seen = {}, {}
    if os.path.isfile(bundle_path):
        _load_zip_members(bundle_path, members, lower_seen)
    else:
        _load_dir_members(bundle_path, members, lower_seen)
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


def _check_inventory_entry(entry, members, state):
    seen, verified, format_errors, agreement_errors = state
    path = entry.get("path") if isinstance(entry, dict) else None
    if not isinstance(path, str) or path == "manifest.json" or path in seen:
        format_errors.append(f"manifest.json: invalid or duplicate member {path!r}")
        return
    seen.add(path)
    raw = members.get(path)
    if raw is None or entry.get("bytes_size") != len(raw) or entry.get("sha256") != _sha256_raw(raw):
        agreement_errors.append(f"{path}: member bytes disagree with manifest.json")
        return
    if "version" in entry:
        doc = _parse_member_json(members, path, format_errors)
        payload = doc.get("data", doc) if isinstance(doc, dict) else None
        ver = (payload.get("contract_version") or payload.get("openapi") or payload.get("_schema")) if isinstance(payload, dict) else None
        if ver is None or entry["version"] != ver:
            agreement_errors.append(f"{path}: member version disagrees with manifest.json")
            return
    verified.append(path)


def _check_member_inventory(manifest, members, errs):
    format_errors, agreement_errors = errs
    if manifest.get("import_format") != "module-7c.design-bundle.v2":
        format_errors.append("manifest.json: unsupported import_format")
        return []
    inventory = manifest.get("members")
    if not isinstance(inventory, list):
        format_errors.append("manifest.json: members must be an array")
        return []
    seen, verified = set(), []
    for entry in inventory:
        _check_inventory_entry(entry, members, (seen, verified, format_errors, agreement_errors))
    for path in sorted(set(members) - seen - {"manifest.json"}):
        agreement_errors.append(f"{path}: missing from manifest.json member inventory")
    return verified


def _sha_matches_member(bpath, raw, exp_sha):
    if _sha256_raw(raw) == exp_sha:
        return True
    if bpath.endswith(".json"):
        try:
            return SC.sha256_canonical(json.loads(raw.decode("utf-8"))) == exp_sha
        except (UnicodeDecodeError, ValueError):
            return False
    return False


def _verify_manifest_artifacts(manifest_by_path, members, state):
    verified_hashes, agreement_errors, outstanding = state
    for bpath, art in sorted(manifest_by_path.items()):
        status, raw = art.get("status"), members.get(bpath)
        if raw is None:
            agreement_errors.append(f"manifest.json references missing member {bpath}")
            continue
        exp_size, exp_sha = art.get("bytes_size"), art.get("sha256")
        if isinstance(exp_size, int) and exp_size != len(raw):
            agreement_errors.append(f"{bpath}: byte length {len(raw)} != manifest bytes_size {exp_size}")
        if status == "ready" and isinstance(exp_sha, str) and exp_sha:
            if not _sha_matches_member(bpath, raw, exp_sha):
                agreement_errors.append(f"{bpath}: sha256 mismatch against manifest ({exp_sha})")
            elif bpath not in verified_hashes:
                verified_hashes.append(bpath)
        elif status != "ready":
            outstanding.append(f"{bpath}: artifact status is {status!r}")


def _check_manifest_section(members, state):
    format_errors, agreement_errors, outstanding = state
    manifest = _parse_member_json(members, "manifest.json", format_errors)
    if manifest is None:
        format_errors.append("manifest.json: missing from bundle")
        return []
    if not isinstance(manifest, dict):
        format_errors.append("manifest.json: must be a JSON object")
        return []
    if manifest.get("bundle_version") not in ("v2",):
        format_errors.append(f"manifest.json: unsupported bundle_version {manifest.get('bundle_version')!r}")
    verified = _check_member_inventory(manifest, members, (format_errors, agreement_errors)) if (
        "import_format" in manifest or "members" in manifest
    ) else []
    fetch_errors = manifest.get("fetch_errors")
    if isinstance(fetch_errors, dict) and fetch_errors:
        outstanding.extend(f"manifest.fetch_errors.{k}: {v}" for k, v in sorted(fetch_errors.items()))
    manifest_by_path = _index_manifest_artifacts(manifest, format_errors, agreement_errors)
    _verify_manifest_artifacts(manifest_by_path, members, (verified, agreement_errors, outstanding))
    return verified


def _index_manifest_artifacts(manifest, format_errors, agreement_errors):
    by_path = {}
    for idx, art in enumerate(manifest.get("artifacts") or []):
        if not isinstance(art, dict):
            format_errors.append(f"manifest.json#/artifacts/{idx}: must be an object")
            continue
        bpath = art.get("bundle_path")
        if isinstance(bpath, str) and bpath:
            if bpath in by_path:
                agreement_errors.append(f"manifest.json: duplicate bundle_path {bpath}")
            by_path[bpath] = art
    return by_path


def _load_bundle_contract(members, format_errors, agreement_errors):
    cands = [p for p in ("interface_contract_v1.json", "artifacts/interface_contract_v1.json") if p in members]
    if len(cands) > 1:
        c0 = _parse_member_json(members, cands[0], format_errors)
        c1 = _parse_member_json(members, cands[1], format_errors)
        if c0 is not None and c1 is not None and SC.sha256_canonical(c0) != SC.sha256_canonical(c1):
            agreement_errors.append("root interface_contract_v1.json and artifacts/interface_contract_v1.json disagree")
    return _parse_member_json(members, cands[0], format_errors) if cands else None


def _check_contract_section(contract_doc, openapi_doc, ctx):
    walk_banned_assertions, format_errors, agreement_errors, outstanding = ctx
    if contract_doc is None:
        format_errors.append("interface_contract_v1.json: missing from bundle")
        return "missing", None, []
    if has_ambiguous_contract_shape(contract_doc):
        format_errors.append("interface_contract_v1.json: ambiguous or unsupported contract schema")
        return "ambiguous", None, []
    if not is_module_7c_contract(contract_doc):
        return "prd.native.v1", str(contract_doc.get("contract_version", "")), []
    opts = EvalOptions(openapi_doc=openapi_doc, legacy_mode="inspect", walk_banned_assertions=walk_banned_assertions)
    res = evaluate_module_7c_contract(contract_doc, opts)
    for rname, key in (("IC.R1", "r1"), ("IC.R2", "r2"), ("IC.R3", "r3"), ("IC.R4", "r4"), ("IC.R5", "r5"), ("IC.R6", "r6")):
        format_errors.extend(f"{rname}: {item}" for item in res[key])
    agreement_errors.extend(f"IC.R7: {item}" for item in res["r7"])
    outstanding.extend(res["outstanding_evidence"])
    return MODULE_7C_SCHEMA, str(contract_doc.get("contract_version", "1")), (res["openapi"]["matched"] if res["openapi"] else [])


def _check_coverage_section(members, contract_sha, state):
    format_errors, agreement_errors, outstanding = state
    cov_doc = _parse_member_json(members, "tests/acceptance/coverage.json", format_errors) if "tests/acceptance/coverage.json" in members else None
    if cov_doc is None:
        outstanding.append("tests/acceptance/coverage.json: acceptance suite absent from bundle")
        return None
    if not isinstance(cov_doc, dict):
        return None
    cov_ic = cov_doc.get("interface_contract")
    if isinstance(cov_ic, dict) and contract_sha and cov_ic.get("sha256") and cov_ic.get("sha256") != contract_sha:
        agreement_errors.append(f"tests/acceptance/coverage.json: interface_contract.sha256 {cov_ic.get('sha256')} != {contract_sha}")
    if int(cov_doc.get("hitl_count", 0) or 0) > 0:
        outstanding.append(f"acceptance-suite: {cov_doc['hitl_count']} human-in-the-loop check(s) pending review")
    outstanding.append("AS.R9: design-emitted acceptance skeletons have not yet received independent review")
    return cov_doc.get("suite_sha")


def _bind_one_obligation(suite_path, binding, state):
    test_map, seen_aliases, seen_obls, expected, format_errors, agreement_errors = state
    if not isinstance(binding, dict):
        format_errors.append(f"{suite_path}: invalid binding")
        return
    alias, obl, digest = binding.get("test_row_id"), binding.get("obligation_id"), binding.get("test_sha")
    if not isinstance(alias, str) or not isinstance(obl, str) or alias in seen_aliases or obl in seen_obls:
        agreement_errors.append(f"{suite_path}: duplicate or invalid obligation binding")
        return
    seen_aliases.add(alias)
    seen_obls.add(obl)
    if digest is None:
        return
    test = test_map.pop(digest, None) if isinstance(digest, str) else None
    if test is None or test.get("obligation_id", test.get("source_ref")) != obl:
        agreement_errors.append(f"{suite_path}: {alias} does not resolve to its compiled test")
    else:
        expected[alias] = (obl, digest, test.get("source_ref"), test.get("verify_kind"))


def _extract_expected_bindings(suite_path, ledger, tests_and_errs):
    tests, format_errors, agreement_errors = tests_and_errs
    expected = {}
    test_map = {t["test_sha"]: t for t in tests if isinstance(t, dict) and isinstance(t.get("test_sha"), str)}
    seen_aliases, seen_obls = set(), set()
    state = (test_map, seen_aliases, seen_obls, expected, format_errors, agreement_errors)
    for binding in ledger:
        _bind_one_obligation(suite_path, binding, state)
    if test_map:
        agreement_errors.append(f"{suite_path}: compiled tests without bindings")
    return expected


def _check_acceptance_suite_section(members, digests, errs):
    contract_sha, suite_sha = digests
    format_errors, agreement_errors = errs
    suite_path = "tests/acceptance/acceptance-suite.json"
    suite = _parse_member_json(members, suite_path, format_errors)
    if not isinstance(suite, dict):
        return None
    aliases, tests = suite.get("obligation_bindings"), suite.get("tests")
    ledger = aliases.get("entries") if isinstance(aliases, dict) else None
    if not isinstance(tests, list) or not isinstance(ledger, list) or aliases.get("version") != "1":
        format_errors.append(f"{suite_path}: invalid compiled obligations")
        return None
    digest_inputs = {k: suite.get(k) for k in ("tests", "manifest", "interface_contract", "obligation_bindings")}
    suite_ic = suite.get("interface_contract")
    if (SC.sha256_canonical(digest_inputs) != suite_sha or suite.get("suite_sha") != suite_sha
            or not isinstance(suite_ic, dict) or suite_ic.get("sha256") != contract_sha):
        agreement_errors.append(f"{suite_path}: stale suite or contract digest")
    return _extract_expected_bindings(suite_path, ledger, (tests, format_errors, agreement_errors))


def _check_vp_binding_map(vp_as, expected_bindings, agreement_errors):
    entries = vp_as.get("binding_map") if isinstance(vp_as, dict) else None
    actual = {}
    for entry in entries if isinstance(entries, list) else []:
        alias = entry.get("test_row_id") if isinstance(entry, dict) else None
        if not isinstance(alias, str) or alias in actual:
            agreement_errors.append(f"VP.R2: invalid or duplicate binding for {alias!r}")
            continue
        actual[alias] = tuple(entry.get(k) for k in ("obligation_id", "test_sha", "source_ref", "verify_kind"))
    for alias in sorted(set(actual) | set(expected_bindings)):
        if actual.get(alias) != expected_bindings.get(alias):
            agreement_errors.append(f"VP.R2: {alias} disagrees with the compiled suite")


def _check_vp_binding_row(vp_path, b, state):
    route_kinds, vp_tr_ids, agreement_errors = state
    tid = b.get("test_row_id")
    if isinstance(tid, str):
        if tid in vp_tr_ids:
            agreement_errors.append(f"{vp_path}: duplicate test_binding for {tid}")
        vp_tr_ids.add(tid)
    op_id = b.get("operation_id")
    if op_id is None:
        return
    if not isinstance(op_id, str) or op_id not in route_kinds:
        agreement_errors.append(f"{vp_path}: {tid} references unknown operation {op_id}")
    elif b.get("surface") == "api" and route_kinds[op_id] != "http":
        agreement_errors.append(f"{vp_path}: {tid} labels non-HTTP {route_kinds[op_id]} operation {op_id} as HTTP api surface")


def _check_vp_test_bindings(vp_path, vp_doc, contract_and_errs):
    contract_doc, expected_bindings, agreement_errors = contract_and_errs
    routes = contract_doc.get("routes") if isinstance(contract_doc, dict) else None
    route_kinds = {
        r["contract_id"]: r.get("kind") for r in (routes if isinstance(routes, list) else [])
        if isinstance(r, dict) and isinstance(r.get("contract_id"), str)
    }
    vp_tr_ids = set()
    for b in vp_doc.get("test_bindings") or []:
        if isinstance(b, dict):
            _check_vp_binding_row(vp_path, b, (route_kinds, vp_tr_ids, agreement_errors))
    if expected_bindings is not None and vp_tr_ids != set(expected_bindings):
        agreement_errors.append("VP.R2: wire binding IDs disagree with the compiled suite")
    return vp_tr_ids


def _check_vp_section(members, refs, state):
    contract_doc, contract_sha, contract_version, suite_sha, expected_bindings = refs
    format_errors, agreement_errors, outstanding = state
    vp_path = "artifacts/verification_pack_v1.json" if "artifacts/verification_pack_v1.json" in members else None
    vp_doc = _parse_member_json(members, vp_path, format_errors) if vp_path else None
    if not isinstance(vp_doc, dict):
        return None, set()
    vp_ic, vp_as = vp_doc.get("interface_contract"), vp_doc.get("acceptance_suite")
    if isinstance(vp_ic, dict):
        if contract_sha and vp_ic.get("sha256") != contract_sha:
            agreement_errors.append(f"{vp_path}: interface_contract.sha256 != {contract_sha}")
        if contract_version and str(vp_ic.get("version")) != contract_version:
            agreement_errors.append(f"{vp_path}: interface_contract.version != {contract_version}")
    if isinstance(vp_as, dict) and suite_sha and vp_as.get("suite_sha") != suite_sha:
        agreement_errors.append(f"{vp_path}: acceptance_suite.suite_sha != {suite_sha}")
    if expected_bindings is not None:
        _check_vp_binding_map(vp_as, expected_bindings, agreement_errors)
    if vp_doc.get("status") == "design-seed":
        outstanding.append(f"{vp_path}: verification pack is at design-seed status until first-boot grounding")
    vp_tr_ids = _check_vp_test_bindings(vp_path, vp_doc, (contract_doc, expected_bindings, agreement_errors))
    return vp_doc, vp_tr_ids


def _check_sp_section(members, refs, errs):
    contract_sha, suite_sha, expected_bindings, vp_doc, vp_tr_ids = refs
    format_errors, agreement_errors = errs
    sp_path = "artifacts/slice_plans_v1.json" if "artifacts/slice_plans_v1.json" in members else None
    sp_doc = _parse_member_json(members, sp_path, format_errors) if sp_path else None
    if not isinstance(sp_doc, dict):
        return
    sp_ic, sp_as = sp_doc.get("interface_contract"), sp_doc.get("acceptance_suite")
    if isinstance(sp_ic, dict) and contract_sha and sp_ic.get("sha256") != contract_sha:
        agreement_errors.append(f"{sp_path}: interface_contract.sha256 != {contract_sha}")
    if isinstance(sp_as, dict) and suite_sha and sp_as.get("suite_sha") != suite_sha:
        agreement_errors.append(f"{sp_path}: acceptance_suite.suite_sha != {suite_sha}")
    if expected_bindings is not None and (not isinstance(vp_doc, dict) or sp_as != vp_doc.get("acceptance_suite")):
        agreement_errors.append("SP.R7: acceptance bindings disagree with verification-pack")
    if vp_tr_ids:
        covered = {tid for sl in (sp_doc.get("slices") or []) if isinstance(sl, dict) for tid in (sl.get("acceptance_test_ids") or [])}
        covered |= {d.get("id") for d in (sp_doc.get("deferred") or []) if isinstance(d, dict) and d.get("kind") == "test_row"}
        agreement_errors.extend(f"{sp_path}: missing test_row {m} from slices and deferred" for m in sorted(vp_tr_ids - covered))
        if expected_bindings is not None:
            agreement_errors.extend(f"SP.R7: unknown test_row {u}" for u in sorted(covered - vp_tr_ids))


def _build_bundle_report(meta, lists):
    contract_format, contract_version, verified_hashes, openapi_matched = meta
    format_errors, agreement_errors, outstanding = lists
    format_ok, agreement_ok = (not format_errors and contract_version != "1"), not agreement_errors
    return {
        "_schema": "prd.bundle-import-report.v1",
        "verdict": "pass" if (format_ok and agreement_ok) else "fail",
        "format_validity": {"ok": format_ok, "contract_format": contract_format, "contract_version": contract_version, "errors": format_errors},
        "cross_file_agreement": {"ok": agreement_ok, "manifest_hashes_verified": verified_hashes, "openapi_matched": openapi_matched, "errors": agreement_errors},
        "outstanding_evidence": {"verified_complete": not outstanding, "items": outstanding},
    }


def inspect_bundle(bundle_path, walk_banned_assertions=None):
    """Offline validator for an exported design ZIP or unpacked bundle directory."""
    members = load_bundle_members(bundle_path)
    format_errors, agreement_errors, outstanding = [], [], []
    verified_hashes = _check_manifest_section(members, (format_errors, agreement_errors, outstanding))
    contract_doc = _load_bundle_contract(members, format_errors, agreement_errors)
    openapi_doc = _parse_member_json(members, "openapi.json", format_errors) if "openapi.json" in members else None
    if openapi_doc is None:
        outstanding.append("openapi.json: absent from bundle")
    contract_format, contract_version, openapi_matched = _check_contract_section(
        contract_doc, openapi_doc, (walk_banned_assertions, format_errors, agreement_errors, outstanding),
    )
    contract_sha = SC.sha256_canonical(contract_doc) if isinstance(contract_doc, dict) else None
    suite_sha = _check_coverage_section(members, contract_sha, (format_errors, agreement_errors, outstanding))
    expected_bindings = _check_acceptance_suite_section(members, (contract_sha, suite_sha), (format_errors, agreement_errors))
    vp_doc, vp_tr_ids = _check_vp_section(
        members, (contract_doc, contract_sha, contract_version, suite_sha, expected_bindings),
        (format_errors, agreement_errors, outstanding),
    )
    _check_sp_section(members, (contract_sha, suite_sha, expected_bindings, vp_doc, vp_tr_ids), (format_errors, agreement_errors))
    return _build_bundle_report((contract_format, contract_version, verified_hashes, openapi_matched), (format_errors, agreement_errors, outstanding))
