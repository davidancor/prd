#!/usr/bin/env python3
"""Build, export, and check vertical-path slice plans (prd.slice-plans.v1)."""
import argparse, datetime, json, os, re, sys, tempfile, types
from dataclasses import dataclass
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
for _p in (HERE, CHANGE_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ic_index  # noqa: E402
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
from sp_markdown import check_markdown_parity, handoff_contract_problems, render_build_plan_md, ui_slice_ids  # noqa: E402, F401

STAGE, SCHEMA_ID = "slice-plans", "prd.slice-plans.v1"
SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "slice-plans.schema.json")
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")
RECORD_ID_RE = re.compile(r"^(SL\.\d+|SP\.(interface_contract|verification_pack|acceptance_suite|handoff_contract)|EFF\.slice-plans\..+)$")
NON_RETIRABLE_IDS = frozenset({"SP.interface_contract", "SP.verification_pack", "SP.handoff_contract", "SL.0", "SL.1"})
HORIZONTAL_SCOPES = frozenset({"tables_only", "apis_only", "ui_only", "ffbd_group_only"})
UNBOUNDED_INFRA = frozenset({"all", "*", "entire-platform"})
LAYER_ORDER = types.MappingProxyType({"schema": 1, "api": 2, "ui": 3, "acceptance_flow": 4, "feature_map": 5})


@dataclass(frozen=True)
class _CheckContext:
    doc: Any
    slices: tuple[Any, ...]
    upstream: RE.UpstreamStore
    markdown: Any
    changed_ids: tuple[str, ...]
    require_upstream: bool


def _load_schema():
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _load_plan_doc(docs):
    return next(iter(docs.values())) if len(docs) == 1 else SC.one_doc(docs, "slice-plans*.json")


def _is_sl0(idx, sl):
    return idx == 0 and isinstance(sl, dict) and sl.get("id") == "SL.0"


def _read_upstream_doc(store, stage, pattern):
    if not store.has(stage):
        return None
    copy_path = store.path(stage)
    try:
        return store.one_doc(stage, pattern)
    except RE.NotRun as exc:
        if os.path.isfile(copy_path):
            return next(iter(store.docs(stage).values()))
        raise SC.BadInput(f"upstream {stage} at {copy_path}: {exc}") from exc
    except SC.BadInput as exc:
        raise SC.BadInput(f"upstream {stage} at {copy_path}: {exc}") from exc


def _duplicate_slice_ids(slices):
    seen, dups = set(), []
    for sl in slices:
        sid = sl.get("id") if isinstance(sl, dict) else None
        if isinstance(sid, str):
            if sid in seen and sid not in dups:
                dups.append(sid)
            seen.add(sid)
    return dups


def _rule_r1(ctx):
    errors = RE.validate_json_schema(ctx.doc, SCHEMA_PATH)
    if not ctx.slices or not isinstance(ctx.slices[0], dict):
        return errors + ["slices[0] is missing"]
    s0 = ctx.slices[0]
    if s0.get("id") != "SL.0" or s0.get("slice_kind") != "scaffold":
        errors.append("slices[0] must be SL.0 with slice_kind='scaffold'")
    if s0.get("grounds_verification_skill") is not True:
        errors.append("SL.0 must set grounds_verification_skill=true")
    errors.extend(f"duplicate slice id: {sid}" for sid in _duplicate_slice_ids(ctx.slices))
    errors.extend(
        f"{sl.get('id') or f'/slices/{i}'}: only SL.0 at slices[0] may use scaffold kind or scope"
        for i, sl in enumerate(ctx.slices[1:], 1)
        if isinstance(sl, dict) and (sl.get("id") == "SL.0" or sl.get("slice_kind") == "scaffold" or sl.get("layer_scope") == "scaffold")
    )
    return errors


def _rule_r2(ctx):
    failed = []
    for idx, sl in enumerate(ctx.slices):
        if not isinstance(sl, dict):
            failed.append(f"/slices/{idx}")
        elif not _is_sl0(idx, sl):
            scope = sl.get("layer_scope")
            if sl.get("slice_kind") == "scaffold" or scope in HORIZONTAL_SCOPES or scope != "vertical_path" or not sl.get("use_case_ids") or not sl.get("acceptance_test_ids"):
                failed.append(sl.get("id") or f"/slices/{idx}")
    return sorted(set(failed))


def _rule_r3(ctx):
    if len(ctx.slices) < 2 or not isinstance(ctx.slices[1], dict):
        return ["slices[1] (Path 1 core_spine) is missing"]
    errors, s1 = [], ctx.slices[1]
    if s1.get("id") != "SL.1" or s1.get("slice_kind") != "core_spine":
        errors.append("slices[1] must be SL.1 with slice_kind='core_spine'")
    if s1.get("depends_on") != ["SL.0"]:
        errors.append(f"SL.1 must depend only on ['SL.0'], got {s1.get('depends_on')!r}")
    return errors + [f"SL.1 shared_infra_refs must be minimal and bounded, got {r!r}" for r in (s1.get("shared_infra_refs") or []) if str(r).strip().lower() in UNBOUNDED_INFRA]


def _r4_parallel_conflicts(s2, later_slices):
    errors = []
    s2_effort = int(s2.get("new_tables_count", 0)) + int(s2.get("new_operations_count", 0))
    s2_reuse = float(s2.get("reuse_ratio", 0.0))
    for later in later_slices:
        if not isinstance(later, dict) or later.get("slice_kind") != "parallel_path":
            continue
        effort = int(later.get("new_tables_count", 0)) + int(later.get("new_operations_count", 0))
        reuse = float(later.get("reuse_ratio", 0.0))
        if effort < s2_effort:
            errors.append(f"SL.2 effort ({s2_effort}) exceeds later parallel path {later.get('id')} ({effort}) without rank_override_reason")
        if reuse > s2_reuse:
            errors.append(f"SL.2 reuse_ratio ({s2_reuse}) is lower than later parallel path {later.get('id')} ({reuse}) without rank_override_reason")
    return errors


def _rule_r4(ctx):
    if len(ctx.slices) < 3 or not isinstance(ctx.slices[2], dict):
        return []
    errors, s2 = [], ctx.slices[2]
    if s2.get("id") != "SL.2" or s2.get("slice_kind") != "reuse_proof":
        errors.append("slices[2] must be SL.2 with slice_kind='reuse_proof'")
    if "SL.1" not in (s2.get("depends_on") or []):
        errors.append("SL.2 must depend on SL.1")
    override = s2.get("rank_override_reason")
    return errors + ([] if isinstance(override, str) and override.strip() else _r4_parallel_conflicts(s2, ctx.slices[3:]))


def _steps_in_order(steps):
    if not steps:
        return False
    prev = 0
    for step in steps:
        rank = LAYER_ORDER.get(step.get("layer")) if isinstance(step, dict) else None
        if rank is None or rank < prev:
            return False
        prev = rank
    return True


def _rule_r5(ctx):
    def ok(idx, sl):
        if _is_sl0(idx, sl):
            return sl.get("slice_kind") == "scaffold" and bool(sl.get("build_steps"))
        return (sl.get("slice_kind") != "scaffold" and sl.get("prebuild_contract_and_tests_required") is True
                and bool(sl.get("interface_contract_ops") or sl.get("ui_hooks")) and _steps_in_order(sl.get("build_steps") or []))
    return sorted({(sl.get("id") or f"/slices/{i}") if isinstance(sl, dict) else f"/slices/{i}" for i, sl in enumerate(ctx.slices) if not (isinstance(sl, dict) and ok(i, sl))})


def _rule_r6(ctx):
    def ok(sl):
        return all(isinstance(ex, dict) and ex.get("standin_blocks_merge") is True and ex.get("live_blocks_merge") is False for ex in (sl.get("external_checks") or []))
    return sorted({(sl.get("id") or f"/slices/{i}") if isinstance(sl, dict) else f"/slices/{i}" for i, sl in enumerate(ctx.slices) if not (isinstance(sl, dict) and ok(sl))})


def _covered_sets(doc, slices):
    features, trs = set(), set()
    for sl in slices:
        if isinstance(sl, dict):
            features.update(sl.get("feature_slugs") or [])
            trs.update(sl.get("acceptance_test_ids") or [])
    for item in ((doc.get("deferred") if isinstance(doc, dict) else []) or []):
        if isinstance(item, dict) and item.get("kind") == "feature":
            features.add(item.get("id"))
        elif isinstance(item, dict) and item.get("kind") == "test_row":
            trs.add(item.get("id"))
    return features, trs


def _vp_agreement_errors(doc, vp_doc):
    errors = []
    vp_ic, doc_ic = vp_doc.get("interface_contract"), doc.get("interface_contract")
    if isinstance(vp_ic, dict) and isinstance(doc_ic, dict) and vp_ic.get("sha256") != doc_ic.get("sha256"):
        errors.append("interface_contract.sha256 disagrees between slice-plans and verification-pack")
    vp_as, doc_as = vp_doc.get("acceptance_suite"), doc.get("acceptance_suite")
    if isinstance(vp_as, dict) and isinstance(doc_as, dict):
        if vp_as.get("suite_sha") != doc_as.get("suite_sha"):
            errors.append("acceptance_suite.suite_sha disagrees between slice-plans and verification-pack")
        if doc_as.get("binding_map_version") == "1" and doc_as != vp_as:
            errors.append("acceptance binding maps disagree between slice-plans and verification-pack")
    return errors


def _check_r7_vp(doc, upstream, covered_features):
    vp_doc = _read_upstream_doc(upstream, "verification-pack", "verification-pack*.json")
    if vp_doc is None:
        return [], None
    errors = [f"orphan feature: {f['slug']}" for f in (vp_doc.get("features") or []) if isinstance(f, dict) and isinstance(f.get("slug"), str) and f["slug"] not in covered_features]
    if isinstance(doc, dict):
        errors.extend(_vp_agreement_errors(doc, vp_doc))
    vp_trs = ({b["test_row_id"] for b in vp_doc["test_bindings"] if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)}
              if isinstance(vp_doc.get("test_bindings"), list) else None)
    return errors, vp_trs


def _check_r7_ic(doc, upstream):
    ic_doc = _read_upstream_doc(upstream, "interface-contract", "interface-contract*.json")
    if ic_doc is None or not isinstance(doc, dict) or not isinstance(doc.get("interface_contract"), dict):
        return []
    ic_sha = ic_index.index_interface_contract(ic_doc)["sha256"]
    declared = doc["interface_contract"].get("sha256")
    return [f"interface_contract.sha256 {declared} != upstream {ic_sha}"] if declared != ic_sha else []


def _binding_tuples(entries):
    return {(e["test_row_id"], e["obligation_id"], e["test_sha"]) for e in (entries if isinstance(entries, list) else [])
            if isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("test_row_id", "obligation_id", "test_sha"))}


def _check_r7_as(doc, upstream, covered_trs):
    as_doc = _read_upstream_doc(upstream, "acceptance-suite", "acceptance-suite*.json")
    if as_doc is None:
        return [], None
    as_trs, errors = set(), []
    ledger = as_doc.get("obligation_bindings")
    if isinstance(ledger, dict):
        expected = _binding_tuples(ledger.get("entries"))
        as_trs.update(alias for alias, _, _ in expected)
        slice_as = doc.get("acceptance_suite") if isinstance(doc, dict) else None
        if expected != _binding_tuples(slice_as.get("binding_map") if isinstance(slice_as, dict) else None):
            errors.append("acceptance binding map disagrees with the compiled suite")
    for tr in as_doc.get("test_rows") or []:
        if isinstance(tr, dict) and isinstance(tr.get("id"), str):
            as_trs.add(tr["id"])
            if tr["id"] not in covered_trs:
                errors.append(f"orphan test_row: {tr['id']}")
    doc_as = doc.get("acceptance_suite") if isinstance(doc, dict) else None
    if isinstance(as_doc.get("suite_sha"), str) and isinstance(doc_as, dict) and doc_as.get("suite_sha") != as_doc["suite_sha"]:
        errors.append(f"acceptance_suite.suite_sha {doc_as.get('suite_sha')} != upstream {as_doc['suite_sha']}")
    return errors, as_trs


def _rule_r7(ctx):
    covered_features, covered_trs = _covered_sets(ctx.doc, ctx.slices)
    vp_errors, vp_trs = _check_r7_vp(ctx.doc, ctx.upstream, covered_features)
    ic_errors = _check_r7_ic(ctx.doc, ctx.upstream)
    as_errors, as_trs = _check_r7_as(ctx.doc, ctx.upstream, covered_trs)
    errors, known_trs = vp_errors + ic_errors + as_errors, (as_trs if as_trs else vp_trs)
    if known_trs is not None:
        errors.extend(f"orphan test_row: {tr}" for tr in sorted(known_trs - covered_trs) if f"orphan test_row: {tr}" not in errors)
        if isinstance(ctx.doc, dict) and isinstance(ctx.doc.get("acceptance_suite"), dict):
            errors.extend(f"unknown test_row: {tr}" for tr in sorted(covered_trs - known_trs))
    return errors


def _cycle_nodes(deps_map):
    state, stack, pos, in_cycle = {}, [], {}, set()

    def visit(node):
        state[node], pos[node] = 1, len(stack)
        stack.append(node)
        for dep in deps_map.get(node, ()):
            if dep in deps_map and state.get(dep) == 1:
                in_cycle.update(stack[pos[dep]:])
            elif dep in deps_map and state.get(dep, 0) == 0:
                visit(dep)
        stack.pop()
        state[node] = 2

    for sid in deps_map:
        if state.get(sid, 0) == 0:
            visit(sid)
    return in_cycle


def _reaches_sl0(deps_map):
    rev = {}
    for sid, deps in deps_map.items():
        for dep in deps:
            rev.setdefault(dep, []).append(sid)
    seen, queue = ({"SL.0"}, ["SL.0"]) if "SL.0" in deps_map else (set(), [])
    while queue:
        for nxt in rev.get(queue.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _r8_check_ic(ctx, ic_doc, failed):
    ic_idx = ic_index.index_interface_contract(ic_doc)
    pin = ctx.doc.get("interface_contract") if isinstance(ctx.doc, dict) else None
    if not (isinstance(pin, dict) and pin.get("sha256") == ic_idx["sha256"]):
        failed.update(("SP.interface_contract", "SL.0", *ctx.changed_ids))
    known_ops, known_hooks = ic_idx["operations"], ic_idx["all_test_ids"] | ic_idx["all_labels"]
    for idx, sl in enumerate(ctx.slices):
        if isinstance(sl, dict):
            sid = sl.get("id") or f"/slices/{idx}"
            if any(op not in known_ops for op in (sl.get("interface_contract_ops") or [])) or any(h not in known_hooks for h in (sl.get("ui_hooks") or [])):
                failed.add(sid)


def _build_deps_map(slices, failed):
    deps_map, seen = {}, set()
    for idx, sl in enumerate(slices):
        if not isinstance(sl, dict) or not isinstance(sl.get("id"), str):
            failed.add(f"/slices/{idx}")
            continue
        sid = sl["id"]
        if sid in seen:
            failed.add(sid)
        seen.add(sid)
        prev = deps_map.get(sid, ())
        deps_map[sid] = prev + tuple(d for d in (sl.get("depends_on") or ()) if d not in prev)
    return deps_map


def _r8_check_dag(ctx, failed):
    s0 = ctx.slices[0] if ctx.slices and _is_sl0(0, ctx.slices[0]) else None
    if s0 is None or s0.get("prebuild_contract_and_tests_required") is not True or s0.get("grounds_verification_skill") is not True:
        failed.update(("SL.0", *ctx.changed_ids))
    deps_map = _build_deps_map(ctx.slices, failed)
    for sid, deps in deps_map.items():
        if any(dep not in deps_map for dep in deps):
            failed.update((sid, *ctx.changed_ids))
    cycles = _cycle_nodes(deps_map)
    if cycles:
        failed.update((*cycles, *ctx.changed_ids))
    reachable = _reaches_sl0(deps_map)
    for idx, sl in enumerate(ctx.slices):
        if isinstance(sl, dict) and not _is_sl0(idx, sl):
            sid = sl.get("id") or f"/slices/{idx}"
            if sl.get("slice_kind") == "scaffold" or sl.get("layer_scope") == "scaffold" or sid not in reachable:
                failed.add(sid)


def _r8_check_upstreams(ctx, doc, failed):
    all_sids = [sl.get("id") or f"/slices/{i}" for i, sl in enumerate(ctx.slices) if isinstance(sl, dict)]
    ic_doc = _read_upstream_doc(ctx.upstream, "interface-contract", "interface-contract*.json")
    vp_doc = _read_upstream_doc(ctx.upstream, "verification-pack", "verification-pack*.json")
    if ctx.require_upstream and ic_doc is None:
        failed.update(("SP.interface_contract", "SL.0", *all_sids, *ctx.changed_ids))
    if ctx.require_upstream and vp_doc is None:
        failed.update(("SP.verification_pack", "SL.0", *all_sids, *ctx.changed_ids))
    if ic_doc is not None:
        _r8_check_ic(ctx, ic_doc, failed)
    if vp_doc is not None:
        vp_pin = doc.get("verification_pack")
        if not (isinstance(vp_pin, dict) and vp_pin.get("sha256") == SC.sha256_canonical(vp_doc)):
            failed.update(("SP.verification_pack", "SL.0", *ctx.changed_ids))


def _rule_r8(ctx):
    failed, doc = set(), (ctx.doc if isinstance(ctx.doc, dict) else {})
    _r8_check_upstreams(ctx, doc, failed)
    _r8_check_dag(ctx, failed)
    ui_sids = ui_slice_ids(ctx.slices)
    if handoff_contract_problems(doc.get("handoff_contract"), ui_sids):
        failed.update(("SP.handoff_contract", "SL.0", *ui_sids, *ctx.changed_ids))
    if ctx.changed_ids and (failed or _rule_r1(ctx)):
        failed.update(ctx.changed_ids)
    return sorted(failed)


RULES = (
    RE.RuleSpec("SP.R1", "stage", check=_rule_r1), RE.RuleSpec("SP.R2", "record", check=_rule_r2),
    RE.RuleSpec("SP.R3", "stage", check=_rule_r3), RE.RuleSpec("SP.R4", "stage", check=_rule_r4),
    RE.RuleSpec("SP.R5", "record", check=_rule_r5), RE.RuleSpec("SP.R6", "record", check=_rule_r6),
    RE.RuleSpec("SP.R7", "stage", check=_rule_r7), RE.RuleSpec("SP.R8", "record", check=_rule_r8),
    RE.RuleSpec("SP.R9", "stage", check=check_markdown_parity),
)


def _extract_plan_records(doc):
    if not isinstance(doc, dict):
        return {}
    out = {}
    for idx, sl in enumerate(doc.get("slices") or ()):
        if isinstance(sl, dict):
            sid = sl.get("id") if isinstance(sl.get("id"), str) else f"/slices/{idx}"
            out[sid] = sl if sid not in out else [out[sid], sl]
    for key in ("interface_contract", "verification_pack", "acceptance_suite", "handoff_contract"):
        if key in doc:
            out[f"SP.{key}"] = doc[key]
    return out


def check_slice_plans(args, report):
    """Evaluate all slice-plans rules SP.R1..SP.R9 and record results on report."""
    doc = _load_plan_doc(args.docs)
    RE.activate_regenerated_changes(report, _extract_plan_records)
    report.source(SCHEMA_PATH, sha256=SC.sha256_bytes(SCHEMA_PATH))
    raw_slices = doc.get("slices") if isinstance(doc, dict) and isinstance(doc.get("slices"), list) else []
    ctx = _CheckContext(
        doc=doc, slices=tuple(raw_slices), upstream=RE.UpstreamStore(dict(args.upstream)),
        markdown=getattr(args, "markdown", None), changed_ids=tuple(report.changed),
        require_upstream=bool(getattr(args, "require_upstream", False)),
    )
    RE.run_rules(report, RULES, ctx)


def _baseline_slices_for_apply(manifest_arg):
    mpath = manifest_arg if isinstance(manifest_arg, (str, os.PathLike)) else getattr(manifest_arg, "manifest", None)
    if not isinstance(mpath, (str, os.PathLike)) or not os.path.isfile(mpath):
        return ()
    import links as L
    import merge as M
    try:
        docs, _ = M.merge(L.load_manifest(str(mpath)), STAGE, None)
        plan = _load_plan_doc(docs) if docs else {}
    except (OSError, ValueError, KeyError, SC.BadInput, L.ChangeError):
        return ()
    slices = plan.get("slices") if isinstance(plan, dict) else None
    return tuple(slices) if isinstance(slices, list) else ()


def _effective_slices_for_apply(records, manifest_path):
    by_id, order = {}, []
    for sl in _baseline_slices_for_apply(manifest_path):
        if isinstance(sl, dict) and isinstance(sl.get("id"), str):
            by_id[sl["id"]] = sl
            order.append(sl["id"])
    for rec in records:
        if not isinstance(rec, dict) or rec.get("kind") == "stage_effect":
            continue
        rid, act, body = str(rec.get("id", "")), rec.get("action", "add"), rec.get("body")
        if not rid.startswith("SL."):
            continue
        if act == "retire":
            by_id.pop(rid, None)
        elif isinstance(body, dict):
            by_id[rid] = {**body, "id": rid}
            if rid not in order:
                order.append(rid)
    return [by_id[k] for k in order if k in by_id]


def _validate_apply_slice(rid, body, sl_val):
    errs = [f"{rid}: {e.message}" for e in sl_val.iter_errors(body)]
    if not isinstance(body, dict):
        return errs
    if rid == "SL.0":
        for flag in ("prebuild_contract_and_tests_required", "grounds_verification_skill"):
            if body.get(flag) is not True:
                errs.append(f"SL.0: {flag} must be true")
    elif body.get("slice_kind") == "scaffold" or body.get("layer_scope") == "scaffold":
        errs.append(f"{rid}: only SL.0 may use scaffold slice_kind or layer_scope")
    return errs


def _validate_apply_record(rec, ctx_pack):
    schema, sl_val, ui_sids = ctx_pack
    rid = rec.get("id", "") if isinstance(rec, dict) else ""
    if not isinstance(rid, str) or not RECORD_ID_RE.match(rid):
        return [f"{rid!r}: record ID must match SL.<n>, SP.<root>, or EFF.slice-plans.<CR>"]
    if rec.get("kind") == "stage_effect":
        return []
    if rec.get("action") == "retire":
        return [f"{rid}: required Day-0 record cannot be retired"] if rid in NON_RETIRABLE_IDS else []
    body = rec.get("body")
    if rid.startswith("SP."):
        if not isinstance(body, dict) or "value" not in body:
            return [f"{rid}: body must be an object with a 'value' key"]
        key = rid[3:]
        sub = {"$schema": "http://json-schema.org/draft-07/schema#", "definitions": schema["definitions"], **schema["properties"][key]}
        errs = [f"{rid}: {e.message}" for e in SC.load_jsonschema().Draft7Validator(sub).iter_errors(body["value"])]
        return errs + ([f"{rid}: {m}" for m in handoff_contract_problems(body["value"], ui_sids)] if key == "handoff_contract" else [])
    return _validate_apply_slice(rid, body, sl_val)


def validate_apply(records, manifest_path):
    """Validate candidate change-delta records for the slice-plans stage."""
    schema = SC.zod_view(_load_schema())
    sl_val = SC.load_jsonschema().Draft7Validator({
        "$schema": "http://json-schema.org/draft-07/schema#", "definitions": schema["definitions"], "$ref": "#/definitions/slice",
    })
    ui_sids = ui_slice_ids(_effective_slices_for_apply(records, manifest_path))
    return [p for rec in records for p in _validate_apply_record(rec, (schema, sl_val, ui_sids))]


def _load_valid_spec(spec_path, stamp):
    if not os.path.isfile(spec_path):
        raise SC.BadInput(f"spec {spec_path} does not exist")
    try:
        with open(spec_path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except ValueError as exc:
        raise SC.BadInput(f"spec {spec_path} is not JSON: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("_schema") != SCHEMA_ID:
        raise SC.BadInput(f"spec _schema must be {SCHEMA_ID}")
    if stamp is not None and not STAMP_RE.match(stamp):
        raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
    problems = RE.validate_json_schema(doc, SCHEMA_PATH)
    if problems:
        raise SC.BadInput(f"spec {spec_path} breaks the schema: " + "; ".join(problems))
    return doc


def build_from_spec(spec_path, out_dir, stamp=None):
    """Validate spec_path and atomically write slice-plans JSON and BUILD-PLAN markdown."""
    doc = _load_valid_spec(spec_path, stamp)
    resolved_stamp = stamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_out = os.path.join(out_dir, f"slice-plans-v1-{resolved_stamp}.json")
    md_out = os.path.join(out_dir, f"BUILD-PLAN-{resolved_stamp}.md")
    for target in (json_out, md_out):
        if os.path.exists(target):
            raise SC.BadInput(f"refusing to overwrite {target}")
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".build-") as stage:
        staged_md, staged_json = os.path.join(stage, os.path.basename(md_out)), os.path.join(stage, os.path.basename(json_out))
        SC.write_new(staged_md, render_build_plan_md(doc))
        SC.write_new(staged_json, json.dumps(doc, indent=2) + "\n")
        os.replace(staged_md, md_out)
        os.replace(staged_json, json_out)
    return json_out, md_out


def _legacy_parser():
    parser = argparse.ArgumentParser(prog="slice_plans.py")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, src_flag in (("build", "--spec"), ("export", "--copy")):
        cmd = sub.add_parser(name)
        cmd.add_argument(src_flag, required=True)
        cmd.add_argument("--out-dir", required=True)
        cmd.add_argument("--stamp", default=None)
    return parser


def _run_export(args):
    doc = _load_plan_doc(SC.copy_docs(args.copy))
    problems = RE.validate_json_schema(doc, SCHEMA_PATH)
    if problems:
        raise SC.BadInput(f"copy {args.copy} breaks the schema: " + "; ".join(problems))
    stamp = args.stamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not STAMP_RE.match(stamp):
        raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
    md_out = os.path.join(args.out_dir, f"BUILD-PLAN-{stamp}.md")
    SC.write_new(md_out, render_build_plan_md(doc))
    print(f"PASS {STAGE} export: {md_out}")
    return SC.PASS


def legacy_main(argv):
    """Dispatch non-contract subcommands (build and export)."""
    try:
        args = _legacy_parser().parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        if args.command == "build":
            json_out, md_out = build_from_spec(args.spec, args.out_dir, stamp=args.stamp)
            print(f"PASS {STAGE} build: {json_out} {md_out}")
            return SC.PASS
        if args.command == "export":
            return _run_export(args)
    except SC.BadInput as exc:
        print(f"BAD INPUT {STAGE} {args.command}: {exc}", file=sys.stderr)
        return SC.BAD_INPUT
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE, script=__file__, apply=validate_apply, check=check_slice_plans, draw=None,
    other_commands=legacy_main,
    check_flags=(("--markdown", {"default": None}), ("--require-upstream", {"action": "store_true", "default": False})),
    schema_files=(SCHEMA_PATH,),
)


def main(argv=None):
    """Run one slice-plans CLI command via stage_contract.run."""
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
