#!/usr/bin/env python3
"""Build, export, and check vertical-path slice plans (prd.slice-plans.v1).

Commands:
  slice_plans.py build  --spec <spec.json> --out-dir <dir> [--stamp <stamp>]
  slice_plans.py export --copy <copy> --out-dir <dir> [--stamp <stamp>]
  slice_plans.py check  --copy <copy> --report <report.json> [--markdown <BUILD-PLAN.md>] [--upstream <stage>=<copy>...]
  slice_plans.py apply  --manifest <m> --cr <id> --records <r.json> --out-dir <dir>
  slice_plans.py draw   (not built; exits 2)
"""
import argparse
import datetime
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import stage_contract as SC

STAGE = "slice-plans"
SCHEMA_ID = "prd.slice-plans.v1"
SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "slice-plans.schema.json")
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")
RECORD_ID_RE = re.compile(r"^(SL\.\d+|EFF\.slice-plans\..+)$")
HORIZONTAL_SCOPES = frozenset({"tables_only", "apis_only", "ui_only", "ffbd_group_only"})
LAYER_ORDER = {"schema": 1, "api": 2, "ui": 3, "acceptance_flow": 4, "feature_map": 5}


def _now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _require_jsonschema():
    try:
        import jsonschema
    except ImportError as e:
        raise SC.BadInput(f"jsonschema module is required: {e}")
    return jsonschema


def _load_schema():
    with open(SCHEMA_PATH) as f:
        return json.load(f)


def _schema_errors(doc):
    validator = _require_jsonschema().Draft7Validator(SC.zod_view(_load_schema()))
    errors = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.path)):
        ptr = "/" + "/".join(str(p) for p in err.path) if err.path else "/"
        errors.append(f"{ptr}: {err.message}")
    return errors


def _load_plan_doc(docs):
    if len(docs) == 1:
        return next(iter(docs.values()))
    return SC.one_doc(docs, "slice-plans*.json")


def _load_single_upstream(copy_path, pattern, label):
    docs = SC.copy_docs(copy_path)
    if len(docs) == 1:
        return next(iter(docs.values()))
    try:
        return SC.one_doc(docs, pattern)
    except SC.BadInput as e:
        raise SC.BadInput(f"upstream {label} at {copy_path}: {e}")


def render_build_plan_md(doc):
    slices = doc["slices"]
    deferred = doc.get("deferred") or []
    lines = [
        f"# Build plan for {doc['project']}",
        "",
        f"Counts: slices={len(slices)}, deferred={len(deferred)}",
        "",
        "Release order follows thin vertical paths rather than horizontal technical layers. Freeze each path's wire contract and held-back tests before builders start, and build bottom-up inside each path.",
        "",
        "| Slice | Kind | Depends on | New tables + ops | Reuse | Features | Acceptance rows |",
        "|---|---|---|---:|---:|---|---|",
    ]
    for sl in slices:
        effort = sl["new_tables_count"] + sl["new_operations_count"]
        deps = ", ".join(sl["depends_on"]) or "none"
        feats = ", ".join(sl["feature_slugs"]) or "none"
        trs = ", ".join(sl["acceptance_test_ids"]) or "none"
        lines.append(
            f"| `{sl['id']}` | `{sl['slice_kind']}` | {deps} | {effort} | {int(round(sl['reuse_ratio'] * 100))}% | {feats} | {trs} |"
        )
    for sl in slices:
        lines.extend([
            "",
            f"## {sl['id']} — {sl['title']}",
            "",
            f"- Kind: `{sl['slice_kind']}` (`{sl['layer_scope']}`)",
            f"- Depends on: {', '.join(sl['depends_on']) or 'none'}",
            f"- Pre-build wire contract and held-back tests required: `{str(sl['prebuild_contract_and_tests_required']).lower()}`",
            f"- Interface contract operations: {', '.join(sl['interface_contract_ops']) or 'none'}",
            f"- UI hooks: {', '.join(sl['ui_hooks']) or 'none'}",
            "",
            "### Internal build order",
            "",
        ])
        for i, st in enumerate(sl["build_steps"], 1):
            lines.append(f"{i}. `{st['layer']}`: {st['summary']}")
        if sl.get("external_checks"):
            lines.extend(["", "### External provider checks", ""])
            for ex in sl["external_checks"]:
                lines.append(
                    f"- `{ex['provider']}`: stand-in `{ex['standin_test_id']}` blocks merge (`{str(ex['standin_blocks_merge']).lower()}`); live check `{ex['live_check_status']}` blocks merge (`{str(ex['live_blocks_merge']).lower()}`)."
                )
    if deferred:
        lines.extend(["", "## Deferred items", ""])
        for d in deferred:
            lines.append(f"- `{d['kind']}:{d['id']}`: {d['reason']}")
    lines.append("")
    return "\n".join(lines)


def check_slice_plans(args, report):
    doc = _load_plan_doc(args.docs)
    upstream = args.upstream
    report.source(SCHEMA_PATH, sha256=SC.sha256_bytes(SCHEMA_PATH))

    # SP.R1: schema + Slice 0 scaffold grounding
    r1_err = _schema_errors(doc)
    slices = doc.get("slices") if isinstance(doc, dict) and isinstance(doc.get("slices"), list) else []
    if not slices or not isinstance(slices[0], dict):
        r1_err.append("slices[0] is missing")
    else:
        s0 = slices[0]
        if s0.get("id") != "SL.0" or s0.get("slice_kind") != "scaffold":
            r1_err.append("slices[0] must be SL.0 with slice_kind='scaffold'")
        if s0.get("grounds_verification_skill") is not True:
            r1_err.append("SL.0 must set grounds_verification_skill=true")
    report.rule("SP.R1", "SP.R1", "stage", r1_err)

    # SP.R2: reject horizontal layers on non-scaffold slices
    r2_fail = []
    for idx, sl in enumerate(slices):
        if not isinstance(sl, dict):
            r2_fail.append(f"/slices/{idx}")
            continue
        sid = sl.get("id") or f"/slices/{idx}"
        if sl.get("slice_kind") == "scaffold":
            continue
        if sl.get("layer_scope") in HORIZONTAL_SCOPES or sl.get("layer_scope") != "vertical_path":
            r2_fail.append(sid)
        elif not sl.get("use_case_ids") or not sl.get("acceptance_test_ids"):
            r2_fail.append(sid)
    report.per_record("SP.R2", "SP.R2", sorted(set(r2_fail)))

    # SP.R3: Path 1 core spine
    r3_err = []
    if len(slices) < 2 or not isinstance(slices[1], dict):
        r3_err.append("slices[1] (Path 1 core_spine) is missing")
    else:
        s1 = slices[1]
        if s1.get("id") != "SL.1" or s1.get("slice_kind") != "core_spine":
            r3_err.append("slices[1] must be SL.1 with slice_kind='core_spine'")
        if s1.get("depends_on") != ["SL.0"]:
            r3_err.append(f"SL.1 must depend only on ['SL.0'], got {s1.get('depends_on')!r}")
        for ref in s1.get("shared_infra_refs") or []:
            if str(ref).strip().lower() in ("all", "*", "entire-platform"):
                r3_err.append(f"SL.1 shared_infra_refs must be minimal and bounded, got {ref!r}")
    report.rule("SP.R3", "SP.R3", "stage", r3_err)

    # SP.R4: Path 2 smallest high-reuse proof
    r4_err = []
    if len(slices) >= 3 and isinstance(slices[2], dict):
        s2 = slices[2]
        if s2.get("id") != "SL.2" or s2.get("slice_kind") != "reuse_proof":
            r4_err.append("slices[2] must be SL.2 with slice_kind='reuse_proof'")
        if "SL.1" not in (s2.get("depends_on") or []):
            r4_err.append("SL.2 must depend on SL.1")
        override = s2.get("rank_override_reason")
        if not (isinstance(override, str) and override.strip()):
            s2_effort = int(s2.get("new_tables_count", 0)) + int(s2.get("new_operations_count", 0))
            s2_reuse = float(s2.get("reuse_ratio", 0.0))
            for later in slices[3:]:
                if not isinstance(later, dict) or later.get("slice_kind") != "parallel_path":
                    continue
                l_effort = int(later.get("new_tables_count", 0)) + int(later.get("new_operations_count", 0))
                l_reuse = float(later.get("reuse_ratio", 0.0))
                if l_effort < s2_effort:
                    r4_err.append(
                        f"SL.2 effort ({s2_effort}) exceeds later parallel path {later.get('id')} ({l_effort}) without rank_override_reason"
                    )
                if l_reuse > s2_reuse:
                    r4_err.append(
                        f"SL.2 reuse_ratio ({s2_reuse}) is lower than later parallel path {later.get('id')} ({l_reuse}) without rank_override_reason"
                    )
    report.rule("SP.R4", "SP.R4", "stage", r4_err)

    # SP.R5: bottom-up internal build order + prebuild contract/tests
    r5_fail = []
    for idx, sl in enumerate(slices):
        if not isinstance(sl, dict):
            r5_fail.append(f"/slices/{idx}")
            continue
        sid = sl.get("id") or f"/slices/{idx}"
        if sl.get("slice_kind") == "scaffold":
            continue
        if sl.get("prebuild_contract_and_tests_required") is not True:
            r5_fail.append(sid)
            continue
        if not (sl.get("interface_contract_ops") or sl.get("ui_hooks")):
            r5_fail.append(sid)
            continue
        prev = 0
        steps = sl.get("build_steps") or []
        if not steps:
            r5_fail.append(sid)
            continue
        for st in steps:
            if not isinstance(st, dict):
                r5_fail.append(sid)
                break
            rank = LAYER_ORDER.get(st.get("layer"))
            if rank is None or rank < prev:
                r5_fail.append(sid)
                break
            prev = rank
    report.per_record("SP.R5", "SP.R5", sorted(set(r5_fail)))

    # SP.R6: blocking stand-in vs non-blocking live external check
    r6_fail = []
    for idx, sl in enumerate(slices):
        if not isinstance(sl, dict):
            r6_fail.append(f"/slices/{idx}")
            continue
        sid = sl.get("id") or f"/slices/{idx}"
        for ex in sl.get("external_checks") or []:
            if not isinstance(ex, dict):
                r6_fail.append(sid)
                break
            if ex.get("standin_blocks_merge") is not True or ex.get("live_blocks_merge") is not False:
                r6_fail.append(sid)
                break
    report.per_record("SP.R6", "SP.R6", sorted(set(r6_fail)))

    # SP.R7: zero orphan features or acceptance test rows + markdown parity
    r7_err = []
    covered_features = set()
    covered_trs = set()
    for sl in slices:
        if isinstance(sl, dict):
            covered_features.update(sl.get("feature_slugs") or [])
            covered_trs.update(sl.get("acceptance_test_ids") or [])
    for d in (doc.get("deferred") if isinstance(doc, dict) else []) or []:
        if isinstance(d, dict):
            if d.get("kind") == "feature":
                covered_features.add(d.get("id"))
            elif d.get("kind") == "test_row":
                covered_trs.add(d.get("id"))

    vp_trs = None
    if "verification-pack" in upstream:
        vp_doc = _load_single_upstream(upstream["verification-pack"], "verification-pack*.json", "verification-pack")
        for feat in vp_doc.get("features") or []:
            if isinstance(feat, dict) and isinstance(feat.get("slug"), str):
                if feat["slug"] not in covered_features:
                    r7_err.append(f"orphan feature: {feat['slug']}")
        if isinstance(vp_doc.get("interface_contract"), dict) and isinstance(doc.get("interface_contract"), dict):
            if vp_doc["interface_contract"].get("sha256") != doc["interface_contract"].get("sha256"):
                r7_err.append("interface_contract.sha256 disagrees between slice-plans and verification-pack")
        if isinstance(vp_doc.get("acceptance_suite"), dict) and isinstance(doc.get("acceptance_suite"), dict):
            if vp_doc["acceptance_suite"].get("suite_sha") != doc["acceptance_suite"].get("suite_sha"):
                r7_err.append("acceptance_suite.suite_sha disagrees between slice-plans and verification-pack")
            if doc["acceptance_suite"].get("binding_map_version") == "1" and (
                doc["acceptance_suite"] != vp_doc["acceptance_suite"]
            ):
                r7_err.append("acceptance binding maps disagree between slice-plans and verification-pack")
        if isinstance(vp_doc.get("test_bindings"), list):
            vp_trs = {
                b["test_row_id"]
                for b in vp_doc["test_bindings"]
                if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)
            }
    if "interface-contract" in upstream and isinstance(doc.get("interface_contract"), dict):
        ic_doc = _load_single_upstream(upstream["interface-contract"], "interface-contract*.json", "interface-contract")
        ic_sha = SC.sha256_canonical(ic_doc)
        if doc["interface_contract"].get("sha256") != ic_sha:
            r7_err.append(f"interface_contract.sha256 {doc['interface_contract'].get('sha256')} != upstream {ic_sha}")
    as_trs = None
    if "acceptance-suite" in upstream:
        as_doc = _load_single_upstream(upstream["acceptance-suite"], "acceptance-suite*.json", "acceptance-suite")
        as_trs = set()
        ledger = as_doc.get("obligation_bindings")
        if isinstance(ledger, dict):
            entries = ledger.get("entries")
            expected = {
                (entry.get("test_row_id"), entry.get("obligation_id"), entry["test_sha"])
                for entry in (entries if isinstance(entries, list) else [])
                if isinstance(entry, dict) and all(isinstance(entry.get(key), str)
                                                   for key in ("test_row_id", "obligation_id", "test_sha"))
            }
            as_trs.update(alias for alias, _, _ in expected if isinstance(alias, str))
            slice_acceptance = doc.get("acceptance_suite")
            binding_map = slice_acceptance.get("binding_map") if isinstance(slice_acceptance, dict) else None
            actual = {
                (entry.get("test_row_id"), entry.get("obligation_id"), entry.get("test_sha"))
                for entry in (binding_map if isinstance(binding_map, list) else [])
                if isinstance(entry, dict) and all(isinstance(entry.get(key), str)
                                                   for key in ("test_row_id", "obligation_id", "test_sha"))
            }
            if expected != actual:
                r7_err.append("acceptance binding map disagrees with the compiled suite")
        for tr in as_doc.get("test_rows") or []:
            if isinstance(tr, dict) and isinstance(tr.get("id"), str):
                as_trs.add(tr["id"])
                if tr["id"] not in covered_trs:
                    r7_err.append(f"orphan test_row: {tr['id']}")
        if isinstance(as_doc.get("suite_sha"), str) and isinstance(doc.get("acceptance_suite"), dict):
            if doc["acceptance_suite"].get("suite_sha") != as_doc["suite_sha"]:
                r7_err.append(f"acceptance_suite.suite_sha {doc['acceptance_suite'].get('suite_sha')} != upstream {as_doc['suite_sha']}")
    known_trs = as_trs if as_trs else vp_trs
    if known_trs is not None:
        for missing_tr in sorted(known_trs - covered_trs):
            msg = f"orphan test_row: {missing_tr}"
            if msg not in r7_err:
                r7_err.append(msg)
        if isinstance(doc.get("acceptance_suite"), dict):
            for unknown_tr in sorted(covered_trs - known_trs):
                r7_err.append(f"unknown test_row: {unknown_tr}")
    md_path = getattr(args, "markdown", None)
    if md_path:
        if not os.path.isfile(md_path):
            r7_err.append(f"markdown file not found: {md_path}")
        else:
            md_text = open(md_path).read()
            expected_counts = f"Counts: slices={len(slices)}, deferred={len((doc.get('deferred') if isinstance(doc, dict) else []) or [])}"
            if expected_counts not in md_text:
                r7_err.append(f"markdown missing '{expected_counts}'")
    report.rule("SP.R7", "SP.R7", "stage", r7_err)


def validate_apply(records, manifest_path):
    jsonschema = _require_jsonschema()
    schema = SC.zod_view(_load_schema())
    sl_validator = jsonschema.Draft7Validator({
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": schema["definitions"],
        "$ref": "#/definitions/slice",
    })
    problems = []
    for r in records:
        rid = r.get("id", "")
        if not isinstance(rid, str) or not RECORD_ID_RE.match(rid):
            problems.append(f"{rid!r}: record ID must match SL.<n> or EFF.slice-plans.<CR>")
            continue
        if r.get("action") == "retire" or r.get("kind") == "stage_effect":
            continue
        for err in sl_validator.iter_errors(r.get("body")):
            problems.append(f"{rid}: {err.message}")
    return problems


def build_from_spec(spec_path, out_dir, stamp=None):
    if not os.path.isfile(spec_path):
        raise SC.BadInput(f"spec {spec_path} does not exist")
    try:
        doc = json.load(open(spec_path))
    except ValueError as e:
        raise SC.BadInput(f"spec {spec_path} is not JSON: {e}")
    if not isinstance(doc, dict) or doc.get("_schema") != SCHEMA_ID:
        raise SC.BadInput(f"spec _schema must be {SCHEMA_ID}")
    if stamp is not None and not STAMP_RE.match(stamp):
        raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
    problems = _schema_errors(doc)
    if problems:
        raise SC.BadInput(f"spec {spec_path} breaks the schema: " + "; ".join(problems))
    stamp = stamp or _now_stamp()
    json_out = os.path.join(out_dir, f"slice-plans-v1-{stamp}.json")
    md_out = os.path.join(out_dir, f"BUILD-PLAN-{stamp}.md")
    for target in (json_out, md_out):
        if os.path.exists(target):
            raise SC.BadInput(f"refusing to overwrite {target}")
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".build-") as stage:
        staged_md = os.path.join(stage, os.path.basename(md_out))
        staged_json = os.path.join(stage, os.path.basename(json_out))
        SC.write_new(staged_md, render_build_plan_md(doc))
        SC.write_new(staged_json, json.dumps(doc, indent=2) + "\n")
        os.replace(staged_md, md_out)
        os.replace(staged_json, json_out)
    return json_out, md_out


def legacy_main(argv):
    parser = argparse.ArgumentParser(prog="slice_plans.py")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build")
    p_build.add_argument("--spec", required=True)
    p_build.add_argument("--out-dir", required=True)
    p_build.add_argument("--stamp", default=None)

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--copy", required=True)
    p_exp.add_argument("--out-dir", required=True)
    p_exp.add_argument("--stamp", default=None)

    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT

    try:
        if args.command == "build":
            json_out, md_out = build_from_spec(args.spec, args.out_dir, stamp=args.stamp)
            print(f"PASS {STAGE} build: {json_out} {md_out}")
            return SC.PASS
        if args.command == "export":
            docs = SC.copy_docs(args.copy)
            doc = _load_plan_doc(docs)
            problems = _schema_errors(doc)
            if problems:
                raise SC.BadInput(f"copy {args.copy} breaks the schema: " + "; ".join(problems))
            stamp = args.stamp or _now_stamp()
            if not STAMP_RE.match(stamp):
                raise SC.BadInput(f"--stamp must match YYYYMMDDTHHMMSSZ, got {stamp!r}")
            md_out = os.path.join(args.out_dir, f"BUILD-PLAN-{stamp}.md")
            SC.write_new(md_out, render_build_plan_md(doc))
            print(f"PASS {STAGE} export: {md_out}")
            return SC.PASS
    except SC.BadInput as e:
        print(f"BAD INPUT {STAGE} {args.command}: {e}", file=sys.stderr)
        return SC.BAD_INPUT
    return SC.BAD_INPUT


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    return SC.main(
        STAGE,
        argv,
        other_commands=legacy_main,
        check=check_slice_plans,
        apply=validate_apply,
        draw=None,
        check_flags=(("--markdown", {"default": None}),),
        script=__file__,
    )


if __name__ == "__main__":
    sys.exit(main())
