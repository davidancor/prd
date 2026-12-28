#!/usr/bin/env python3
"""Build, export, and check a design-time verification pack (prd.verification-pack.v1).

Commands:
  verification_pack.py build  --spec <spec.json> --out-dir <dir> [--stamp <stamp>]
  verification_pack.py export --copy <copy> --out-dir <dir> [--stamp <stamp>]
  verification_pack.py check  --copy <copy> --report <report.json> [--skill-dir <dir>] [--upstream <stage>=<copy>...] [--require-upstream]
  verification_pack.py apply  --manifest <m> --cr <id> --records <r.json> --out-dir <dir>
  verification_pack.py draw   (not built; exits 2)
"""
import argparse
from dataclasses import dataclass
import datetime
import json
import os
import re
import sys
import tempfile
from typing import Any, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
import verification_skill as VS  # noqa: E402
import vp_upstream as VPU  # noqa: E402
import vp_ux_walks as VPW  # noqa: E402

STAGE = "verification-pack"
SCHEMA_ID = "prd.verification-pack.v1"
SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "verification-pack.schema.json")
EXPERIENCE_SEED_SCHEMA_PATH = VS.EXPERIENCE_SEED_SCHEMA_PATH
TEST_ID_RE = VS.TEST_ID_RE
UI_PAGE_RE = VS.UI_PAGE_RE
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")
RECORD_ID_RE = re.compile(r"^(VP\.FT\.[a-z][a-z0-9-]*|VP\.FV\.[A-Za-z0-9._-]+|VP\.TB\.TR-\d+|EFF\.verification-pack\..+)$")
STUB_FORMAL_RE = re.compile(r"(?:\bMODULE\b|\bSPECIFICATION\b|\bINVARIANT\b|----\s*MODULE)", re.IGNORECASE)
ALLOWED_RISK_CLASSES = frozenset({"concurrency", "retry", "state_machine", "parser", "unsafe"})
REQUIRED_SKILL_H2S = VS.REQUIRED_SKILL_H2S
UX_STATES = VS.UX_STATES
DATA_TESTID_CSS_RE = VS.DATA_TESTID_CSS_RE

# Re-exported verification_skill symbols kept on verification_pack for callers and tests.
render_skill_md = VS.render_skill_md
render_features_readme = VS.render_features_readme
render_feature_md = VS.render_feature_md
_ui_features = VS.ui_features
render_app_funnel = VS.render_app_funnel
render_feature_funnel = VS.render_feature_funnel
render_state_experience = VS.render_state_experience
render_signed_in_review_md = VS.render_signed_in_review_md
write_skill_tree = VS.write_skill_tree
publish_skill_tree = VS.publish


@dataclass(frozen=True)
class _CheckContext:
    doc: Any
    upstreams: VPU.UpstreamBundle
    as_rows: Optional[dict[str, Any]]
    require_upstream: bool
    skill_dir: Optional[str]
    inspection: Optional[VS.InspectionResult]
    changed_ids: frozenset[str]


def _now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_schema():
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _load_pack_doc(docs):
    if len(docs) == 1:
        return next(iter(docs.values()))
    return SC.one_doc(docs, "verification-pack*.json")


def _schema_errors(doc):
    return RE.validate_json_schema(doc, SCHEMA_PATH)


def _ic_hash_errors(doc, ic_index):
    if ic_index is None or not isinstance(doc, dict) or not isinstance(doc.get("interface_contract"), dict):
        return []
    declared = doc["interface_contract"].get("sha256")
    if declared and ic_index.get("sha256") and declared != ic_index["sha256"]:
        return [f"/interface_contract/sha256: pack bound to {declared}, upstream is {ic_index['sha256']}"]
    return []


def _effective_as_rows(doc, upstreams, require_upstream):
    if (upstreams.ic is None or upstreams.as_rows is None) and require_upstream:
        return upstreams.as_rows
    if upstreams.as_rows:
        return upstreams.as_rows
    pack_as = doc.get("acceptance_suite") if isinstance(doc, dict) else None
    if isinstance(pack_as, dict):
        return {
            e["test_row_id"]: e
            for e in (pack_as.get("binding_map") or [])
            if isinstance(e, dict) and isinstance(e.get("test_row_id"), str)
        }
    return upstreams.as_rows


def _binding_entry_valid(entry, pack_as, upstreams):
    btid = entry.get("test_row_id")
    if pack_as.get("binding_map_version") == "1" and upstreams.as_rows is not None:
        upstream_row = upstreams.as_rows.get(btid, {})
        if any(upstream_row.get(k) != entry.get(k) for k in ("obligation_id", "test_sha")):
            return False
    vkind = entry.get("verify_kind")
    if vkind == "excluded":
        return isinstance(entry.get("exclusion_reason"), str) and bool(entry["exclusion_reason"].strip())
    tsha = entry.get("test_sha")
    if not isinstance(tsha, str) or not tsha.strip():
        return False
    if upstreams.acc is not None and upstreams.acc["tests_by_sha"]:
        actual = upstreams.acc["tests_by_sha"].get(tsha)
        return actual is not None and actual.get("source_ref") == entry.get("source_ref") and actual.get("verify_kind") == vkind
    return True


def _check_embedded_binding_map(pack_as, upstreams):
    fails = []
    if upstreams.acc is not None and upstreams.acc.get("suite_sha") and pack_as.get("suite_sha") != upstreams.acc["suite_sha"]:
        fails.append("/acceptance_suite/suite_sha")
    seen_trs, seen_obs = set(), set()
    for entry in pack_as.get("binding_map") or []:
        if not isinstance(entry, dict):
            continue
        btid, obid = entry.get("test_row_id"), entry.get("obligation_id")
        if not isinstance(btid, str) or btid in seen_trs or not isinstance(obid, str) or obid in seen_obs:
            fails.append(btid or "/acceptance_suite/binding_map")
            continue
        seen_trs.add(btid)
        seen_obs.add(obid)
        if not _binding_entry_valid(entry, pack_as, upstreams):
            fails.append(btid)
    if upstreams.as_rows and upstreams.acc is not None and upstreams.acc["tests_by_sha"]:
        mapped = {e.get("test_sha") for e in (pack_as.get("binding_map") or []) if isinstance(e, dict) and isinstance(e.get("test_sha"), str)}
        fails.extend(f"unmapped_test:{sha[:12]}" for sha in sorted(upstreams.acc["tests_by_sha"]) if sha not in mapped)
    return fails


def _op_surface_valid(binding, expected_kind, ic_index):
    op_id = binding.get("operation_id")
    if not isinstance(op_id, str) or not op_id.strip():
        return False
    if ic_index is None:
        return True
    actual_kind = ic_index["operation_kinds"].get(op_id, "http" if expected_kind == "http" else None)
    return op_id in ic_index["operations"] and actual_kind == expected_kind


def _cli_surface_valid(binding, ic_index):
    cmd, op_id = binding.get("command"), binding.get("operation_id")
    if isinstance(cmd, str) and cmd.strip():
        return ic_index is None or not ic_index["cli_commands"] or cmd in ic_index["cli_commands"]
    if isinstance(op_id, str) and op_id.strip():
        return ic_index is None or (op_id in ic_index["operations"] and ic_index["operation_kinds"].get(op_id) == "script")
    return False


def _ui_surface_valid(binding, ic_index):
    page, utid, rlbl = binding.get("ui_page"), binding.get("ui_test_id"), binding.get("required_label")
    if not isinstance(page, str) or not UI_PAGE_RE.match(page):
        return False
    if utid is not None and (not isinstance(utid, str) or not TEST_ID_RE.match(utid)):
        return False
    if rlbl is not None and (not isinstance(rlbl, str) or not rlbl.strip()):
        return False
    if utid is None and rlbl is None:
        return False
    if ic_index is None:
        return True
    page_hooks = ic_index["pages"].get(page)
    if not page_hooks:
        return False
    tid_ok = utid is None or utid in page_hooks["test_ids"]
    lbl_ok = rlbl is None or rlbl.strip() in page_hooks["required_labels"]
    return tid_ok and lbl_ok


def _binding_surface_valid(binding, ic_index):
    if not isinstance(binding, dict):
        return False
    surface = binding.get("surface")
    if surface == "non_boundary":
        return isinstance(binding.get("disposition"), str) and bool(binding["disposition"].strip())
    if surface == "api":
        return _op_surface_valid(binding, "http", ic_index)
    if surface in ("event", "file"):
        return _op_surface_valid(binding, surface, ic_index)
    if surface == "cli":
        return _cli_surface_valid(binding, ic_index)
    if surface == "ui":
        return _ui_surface_valid(binding, ic_index)
    return False


def _collect_bindings_by_tr(doc):
    fails, by_tr = [], {}
    raw = doc.get("test_bindings") if isinstance(doc, dict) else []
    for idx, binding in enumerate(raw or []):
        if not isinstance(binding, dict):
            fails.append(f"/test_bindings/{idx}")
            continue
        tid = binding.get("test_row_id")
        if isinstance(tid, str):
            if tid in by_tr:
                fails.append(tid)
            by_tr[tid] = binding
    return fails, by_tr


def _rule_r1(ctx):
    errors = _schema_errors(ctx.doc)
    if isinstance(ctx.doc, dict) and ctx.doc.get("status") != "design-seed":
        errors.append(f"/status: design-time pack must have status 'design-seed', got {ctx.doc.get('status')!r}")
    return errors


def _rule_r2(ctx):
    if (ctx.upstreams.ic is None or ctx.upstreams.as_rows is None) and ctx.require_upstream:
        missing = [k for k, v in (("interface-contract", ctx.upstreams.ic), ("acceptance-suite", ctx.upstreams.as_rows)) if v is None]
        raise RE.NotRun(f"missing required upstream: {', '.join(missing)}")
    fails = _ic_hash_errors(ctx.doc, ctx.upstreams.ic)
    shape_fails, by_tr = _collect_bindings_by_tr(ctx.doc)
    fails.extend(shape_fails)
    pack_as = ctx.doc.get("acceptance_suite") if isinstance(ctx.doc, dict) and isinstance(ctx.doc.get("acceptance_suite"), dict) else None
    if pack_as is not None:
        fails.extend(_check_embedded_binding_map(pack_as, ctx.upstreams))
    if ctx.as_rows is not None:
        fails.extend(tid for tid in sorted(ctx.as_rows) if tid not in by_tr)
        fails.extend(tid for tid in sorted(by_tr) if tid not in ctx.as_rows)
    fails.extend(tid for tid, binding in sorted(by_tr.items()) if not _binding_surface_valid(binding, ctx.upstreams.ic))
    return sorted(set(fails))


def _check_feature_r3(feat, as_rows, uc_model):
    sfs, uc_ids = feat.get("sub_features"), feat.get("use_case_ids")
    if not isinstance(sfs, list) or not sfs or not isinstance(uc_ids, list) or not uc_ids:
        return False
    if VPU.unknown_base_uc_refs(uc_ids, uc_model):
        return False
    for sf in sfs:
        if not isinstance(sf, dict) or sf.get("verdict") != "NOT_YET_VERIFIED":
            return False
        tids = sf.get("test_row_ids")
        if not isinstance(tids, list) or not tids or (as_rows is not None and any(tid not in as_rows for tid in tids)):
            return False
    return True


def _rule_r3(ctx):
    if ctx.upstreams.uc_model is None:
        raise RE.NotRun("no --upstream use-cases input, so feature use_case_ids were not checked")
    fails = []
    feats = ctx.doc.get("features") if isinstance(ctx.doc, dict) else []
    for idx, feat in enumerate(feats if isinstance(feats, list) else []):
        if not isinstance(feat, dict):
            fails.append(f"/features/{idx}")
        elif not _check_feature_r3(feat, ctx.as_rows, ctx.upstreams.uc_model):
            fails.append(feat.get("id") or f"/features/{idx}")
    return sorted(set(fails))


def _entry_point_valid(ep, ic_index):
    if not isinstance(ep, dict):
        return False
    page, utid, rlbl = ep.get("page"), ep.get("ui_test_id"), ep.get("required_label")
    if page is not None and (not isinstance(page, str) or not UI_PAGE_RE.match(page)):
        return False
    if utid is not None:
        if not isinstance(utid, str) or not TEST_ID_RE.match(utid):
            return False
        if ic_index is not None and utid not in ic_index["all_test_ids"]:
            return False
    if rlbl is not None:
        if not isinstance(rlbl, str) or not rlbl.strip():
            return False
        if ic_index is not None and rlbl.strip() not in ic_index["all_labels"]:
            return False
    op_id = ep.get("operation_id")
    return not (op_id is not None and ic_index is not None and op_id not in ic_index["operations"])


def _step_handle_valid(step, ic_index):
    if not isinstance(step, dict):
        return False
    hk, hv = step.get("handle_kind"), step.get("handle")
    if hk == "ui_test_id":
        return isinstance(hv, str) and bool(TEST_ID_RE.match(hv)) and (ic_index is None or hv in ic_index["all_test_ids"])
    if hk == "required_label":
        return isinstance(hv, str) and bool(hv.strip()) and (ic_index is None or hv.strip() in ic_index["all_labels"])
    if hk == "operation_id":
        return isinstance(hv, str) and (ic_index is None or hv in ic_index["operations"])
    return True


def _rule_r4(ctx):
    fails, ic = [], ctx.upstreams.ic
    _, by_tr = _collect_bindings_by_tr(ctx.doc)
    for idx, feat in enumerate((ctx.doc.get("features") if isinstance(ctx.doc, dict) else []) or []):
        if not isinstance(feat, dict):
            fails.append(f"/features/{idx}")
            continue
        fid = feat.get("id") or f"/features/{idx}"
        eps_ok = all(_entry_point_valid(ep, ic) for ep in (feat.get("entry_points") or []))
        steps_ok = all(_step_handle_valid(st, ic) for st in (feat.get("steps") or []))
        handles_ok = not (VS.feature_is_ui_page(feat, by_tr) and not VS.feature_has_ui_handle(feat, by_tr))
        if not (eps_ok and steps_ok and handles_ok):
            fails.append(fid)
        if not handles_ok and ctx.changed_ids:
            touched = [c for t in VS.feature_tr_ids(feat) for c in (f"VP.TB.{t}", t) if c in ctx.changed_ids]
            fails.extend(touched or list(ctx.changed_ids))
    return sorted(set(fails))


def _rule_r5(ctx):
    if ctx.inspection is None:
        raise RE.NotRun("no --skill-dir input, so SKILL.md was not checked")
    return ctx.inspection.r5


def _rule_r6(ctx):
    if ctx.inspection is None:
        raise RE.NotRun("no --skill-dir input, so features/ map was not checked")
    return ctx.inspection.r6


def _rule_r9(ctx):
    if ctx.inspection is None:
        raise RE.NotRun("no --skill-dir input, so front-end-agent UX seed files were not checked")
    return ctx.inspection.r9


def _gotcha_valid(gotcha, fmea_ids):
    if not isinstance(gotcha, dict) or not isinstance(gotcha.get("cite"), dict):
        return False
    cite = gotcha["cite"]
    stage, cid = cite.get("stage"), cite.get("id")
    if stage not in ("fmea", "test-strategy", "assumption") or not isinstance(cid, str) or not cid.strip():
        return False
    return not (stage == "fmea" and fmea_ids is not None and cid not in fmea_ids)


def _rule_r7(ctx):
    fails = []
    for idx, feat in enumerate((ctx.doc.get("features") if isinstance(ctx.doc, dict) else []) or []):
        if not isinstance(feat, dict):
            fails.append(f"/features/{idx}")
        elif not all(_gotcha_valid(g, ctx.upstreams.fmea_ids) for g in (feat.get("gotchas") or [])):
            fails.append(feat.get("id") or f"/features/{idx}")
    return sorted(set(fails))


def _rule_r8(ctx):
    fails, fmea_ids = [], ctx.upstreams.fmea_ids
    for idx, fc in enumerate((ctx.doc.get("formal_verification_candidates") if isinstance(ctx.doc, dict) else []) or []):
        if not isinstance(fc, dict):
            fails.append(f"/formal_verification_candidates/{idx}")
            continue
        cid = fc.get("id") or f"/formal_verification_candidates/{idx}"
        bad_risk = fc.get("risk_class") not in ALLOWED_RISK_CLASSES
        bad_fmea = fmea_ids is not None and fc.get("fmea_id") not in fmea_ids
        if bad_risk or bad_fmea or STUB_FORMAL_RE.search(json.dumps(fc)):
            fails.append(cid)
    return sorted(set(fails))


RULES = (
    RE.RuleSpec("VP.R1", "stage", check=_rule_r1),
    RE.RuleSpec("VP.R2", "record", check=_rule_r2),
    RE.RuleSpec("VP.R3", "record", check=_rule_r3),
    RE.RuleSpec("VP.R4", "record", check=_rule_r4),
    RE.RuleSpec("VP.R5", "stage", check=_rule_r5),
    RE.RuleSpec("VP.R6", "stage", check=_rule_r6),
    RE.RuleSpec("VP.R9", "stage", check=_rule_r9),
    RE.RuleSpec("VP.R7", "record", check=_rule_r7),
    RE.RuleSpec("VP.R8", "record", check=_rule_r8),
)


def _extract_pack_records(doc):
    out = {}
    for feat in (doc.get("features") or ()) if isinstance(doc, dict) else ():
        if isinstance(feat, dict) and isinstance(feat.get("id"), str):
            out[feat["id"]] = feat
    for binding in (doc.get("test_bindings") or ()) if isinstance(doc, dict) else ():
        if isinstance(binding, dict) and isinstance(binding.get("test_row_id"), str):
            out[binding["test_row_id"]] = binding
            out[f"VP.TB.{binding['test_row_id']}"] = binding
    for fc in (doc.get("formal_verification_candidates") or ()) if isinstance(doc, dict) else ():
        if isinstance(fc, dict) and isinstance(fc.get("id"), str):
            out[fc["id"]] = fc
    return out


def check_pack(args, report):
    """Evaluate all verification-pack rules VP.R1..VP.R9 and record results on report."""
    doc = _load_pack_doc(args.docs)
    RE.activate_regenerated_changes(report, _extract_pack_records)
    report.source(SCHEMA_PATH, sha256=SC.sha256_bytes(SCHEMA_PATH))
    report.source(EXPERIENCE_SEED_SCHEMA_PATH, sha256=SC.sha256_bytes(EXPERIENCE_SEED_SCHEMA_PATH))
    upstreams = VPU.load_upstreams(args.upstream)
    req_up = bool(getattr(args, "require_upstream", False))
    skill_dir = getattr(args, "skill_dir", None)
    inspection = VS.inspect(doc, skill_dir, upstreams.ic) if skill_dir else None
    ctx = _CheckContext(
        doc=doc,
        upstreams=upstreams,
        as_rows=_effective_as_rows(doc, upstreams, req_up),
        require_upstream=req_up,
        skill_dir=skill_dir,
        inspection=inspection,
        changed_ids=frozenset(report.changed),
    )
    RE.run_rules(report, RULES, ctx)


def _apply_validators(schema):
    jsonschema = SC.load_jsonschema()
    return {
        key: jsonschema.Draft7Validator({
            "$schema": "http://json-schema.org/draft-07/schema#",
            "definitions": schema["definitions"],
            "$ref": f"#/definitions/{defn}",
        })
        for key, defn in (("VP.FT.", "feature"), ("VP.TB.", "test_binding"), ("VP.FV.", "formal_candidate"))
    }


def validate_apply(records, manifest_path):
    """Validate candidate change-delta records for the verification-pack stage."""
    validators = _apply_validators(SC.zod_view(_load_schema()))
    problems = []
    for rec in records:
        rid = rec.get("id", "") if isinstance(rec, dict) else ""
        if not isinstance(rid, str) or not RECORD_ID_RE.match(rid):
            problems.append(f"{rid!r}: record ID must match VP.FT.<slug>, VP.FV.<id>, VP.TB.TR-<n>, or EFF.verification-pack.<CR>")
            continue
        if rec.get("action") == "retire" or rec.get("kind") == "stage_effect":
            continue
        body = rec.get("body")
        validator = validators["VP.FT."] if rid.startswith("VP.FT.") else (
            validators["VP.TB."] if rid.startswith("VP.TB.") else validators["VP.FV."]
        )
        problems.extend(f"{rid}: {err.message}" for err in validator.iter_errors(body))
        if rid.startswith("VP.TB.") and not _binding_surface_valid(body, None):
            problems.append(f"{rid}: test_binding surface and handle fields are invalid")
    problems.extend(VS.apply_zero_handle_problems(records, manifest_path))
    return list(dict.fromkeys(problems))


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
    problems = _schema_errors(doc) + VS.zero_handle_problems(doc)
    if problems:
        raise SC.BadInput(f"spec {spec_path} breaks the schema or D1 handle rules: " + "; ".join(problems))
    return doc


def build_from_spec(spec_path, out_dir, stamp=None):
    """Validate spec_path and atomically emit the pack JSON and verify-<app>/ skill folder."""
    doc = _load_valid_spec(spec_path, stamp)
    ic_index = VPW.discover_interface_contract(spec_path, doc)
    resolved_stamp = stamp or _now_stamp()
    json_out = os.path.join(out_dir, f"verification-pack-v1-{resolved_stamp}.json")
    skill_out = os.path.join(out_dir, f"verify-{doc['app_slug']}")
    for target in (json_out, skill_out):
        if os.path.exists(target):
            raise SC.BadInput(f"refusing to overwrite {target}")
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".build-") as stage:
        staged_skill = os.path.join(stage, "tree")
        staged_json = os.path.join(stage, os.path.basename(json_out))
        VS.write_skill_tree(doc, staged_skill, ic_index)
        SC.write_new(staged_json, json.dumps(doc, indent=2) + "\n")
        os.replace(staged_skill, skill_out)
        os.replace(staged_json, json_out)
    return json_out, skill_out


def _legacy_parser():
    parser = argparse.ArgumentParser(prog="verification_pack.py")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, src_flag in (("build", "--spec"), ("export", "--copy")):
        cmd = sub.add_parser(name)
        cmd.add_argument(src_flag, required=True)
        cmd.add_argument("--out-dir", required=True)
        cmd.add_argument("--stamp", default=None)
    return parser


def _run_export(args):
    doc = _load_pack_doc(SC.copy_docs(args.copy))
    problems = _schema_errors(doc) + VS.zero_handle_problems(doc)
    if problems:
        raise SC.BadInput(f"copy {args.copy} breaks the schema or D1 handle rules: " + "; ".join(problems))
    ic_index = VPW.discover_interface_contract(args.copy, doc)
    skill_out = os.path.join(args.out_dir, f"verify-{doc['app_slug']}")
    VS.publish(doc, skill_out, ic_index)
    print(f"PASS {STAGE} export: {skill_out}")
    return SC.PASS


def legacy_main(argv):
    """Dispatch non-contract subcommands (build and export)."""
    try:
        args = _legacy_parser().parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        if args.command == "build":
            json_out, skill_out = build_from_spec(args.spec, args.out_dir, stamp=args.stamp)
            print(f"PASS {STAGE} build: {json_out} {skill_out}")
            return SC.PASS
        if args.command == "export":
            return _run_export(args)
    except SC.BadInput as exc:
        print(f"BAD INPUT {STAGE} {args.command}: {exc}", file=sys.stderr)
        return SC.BAD_INPUT
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=validate_apply,
    check=check_pack,
    draw=None,
    other_commands=legacy_main,
    check_flags=(
        ("--skill-dir", {"default": None}),
        ("--require-upstream", {"action": "store_true", "default": False}),
    ),
    schema_files=(SCHEMA_PATH, EXPERIENCE_SEED_SCHEMA_PATH),
)


def main(argv=None):
    """Run one verification-pack CLI command via stage_contract.run."""
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
