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
from dataclasses import dataclass
import datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import types
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402

STAGE = "slice-plans"
SCHEMA_ID = "prd.slice-plans.v1"
SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "slice-plans.schema.json")
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")
RECORD_ID_RE = re.compile(r"^(SL\.\d+|EFF\.slice-plans\..+)$")
HORIZONTAL_SCOPES = frozenset({"tables_only", "apis_only", "ui_only", "ffbd_group_only"})
UNBOUNDED_INFRA = frozenset({"all", "*", "entire-platform"})
LAYER_ORDER = types.MappingProxyType({
    "schema": 1,
    "api": 2,
    "ui": 3,
    "acceptance_flow": 4,
    "feature_map": 5,
})


@dataclass(frozen=True)
class _CheckContext:
    doc: Any
    slices: tuple[Any, ...]
    upstream: types.MappingProxyType
    markdown: Any


def _now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_schema():
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _schema_errors(doc):
    return RE.validate_json_schema(doc, SCHEMA_PATH)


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
    except SC.BadInput as exc:
        raise SC.BadInput(f"upstream {label} at {copy_path}: {exc}") from exc


def _render_summary_row(sl):
    effort = sl["new_tables_count"] + sl["new_operations_count"]
    deps = ", ".join(sl["depends_on"]) or "none"
    feats = ", ".join(sl["feature_slugs"]) or "none"
    trs = ", ".join(sl["acceptance_test_ids"]) or "none"
    reuse_pct = int(round(sl["reuse_ratio"] * 100))
    return (
        f"| `{sl['id']}` | `{sl['slice_kind']}` | {deps} | {effort} | "
        f"{reuse_pct}% | {feats} | {trs} |"
    )


def _render_external_checks(checks):
    if not checks:
        return []
    lines = ["", "### External provider checks", ""]
    for ex in checks:
        standin = str(ex["standin_blocks_merge"]).lower()
        live = str(ex["live_blocks_merge"]).lower()
        lines.append(
            f"- `{ex['provider']}`: stand-in `{ex['standin_test_id']}` blocks merge (`{standin}`); "
            f"live check `{ex['live_check_status']}` blocks merge (`{live}`)."
        )
    return lines


def _render_slice_section(sl):
    prebuild = str(sl["prebuild_contract_and_tests_required"]).lower()
    lines = [
        "",
        f"## {sl['id']} — {sl['title']}",
        "",
        f"- Kind: `{sl['slice_kind']}` (`{sl['layer_scope']}`)",
        f"- Depends on: {', '.join(sl['depends_on']) or 'none'}",
        f"- Pre-build wire contract and held-back tests required: `{prebuild}`",
        f"- Interface contract operations: {', '.join(sl['interface_contract_ops']) or 'none'}",
        f"- UI hooks: {', '.join(sl['ui_hooks']) or 'none'}",
        "",
        "### Internal build order",
        "",
    ]
    for idx, step in enumerate(sl["build_steps"], 1):
        lines.append(f"{idx}. `{step['layer']}`: {step['summary']}")
    lines.extend(_render_external_checks(sl.get("external_checks")))
    return lines


def _render_plan_header(doc, slices, deferred):
    return [
        f"# Build plan for {doc['project']}", "",
        f"Counts: slices={len(slices)}, deferred={len(deferred)}", "",
        "Release order follows thin vertical paths rather than horizontal technical layers. "
        "Freeze each path's wire contract and held-back tests before builders start, and build bottom-up inside each path.", "",
        "| Slice | Kind | Depends on | New tables + ops | Reuse | Features | Acceptance rows |",
        "|---|---|---|---:|---:|---|---|",
    ]


def render_build_plan_md(doc):
    """Render a slice-plans document to its human-readable BUILD-PLAN markdown."""
    slices = doc["slices"]
    deferred = doc.get("deferred") or []
    lines = _render_plan_header(doc, slices, deferred)
    lines.extend(_render_summary_row(sl) for sl in slices)
    for sl in slices:
        lines.extend(_render_slice_section(sl))
    if deferred:
        lines.extend(["", "## Deferred items", ""])
        lines.extend(f"- `{item['kind']}:{item['id']}`: {item['reason']}" for item in deferred)
    lines.append("")
    return "\n".join(lines)


def _rule_r1(ctx):
    errors = _schema_errors(ctx.doc)
    if not ctx.slices or not isinstance(ctx.slices[0], dict):
        errors.append("slices[0] is missing")
        return errors
    s0 = ctx.slices[0]
    if s0.get("id") != "SL.0" or s0.get("slice_kind") != "scaffold":
        errors.append("slices[0] must be SL.0 with slice_kind='scaffold'")
    if s0.get("grounds_verification_skill") is not True:
        errors.append("SL.0 must set grounds_verification_skill=true")
    return errors


def _rule_r2(ctx):
    failed = []
    for idx, sl in enumerate(ctx.slices):
        if not isinstance(sl, dict):
            failed.append(f"/slices/{idx}")
            continue
        sid = sl.get("id") or f"/slices/{idx}"
        if sl.get("slice_kind") == "scaffold":
            continue
        scope = sl.get("layer_scope")
        if scope in HORIZONTAL_SCOPES or scope != "vertical_path":
            failed.append(sid)
        elif not sl.get("use_case_ids") or not sl.get("acceptance_test_ids"):
            failed.append(sid)
    return sorted(set(failed))


def _rule_r3(ctx):
    if len(ctx.slices) < 2 or not isinstance(ctx.slices[1], dict):
        return ["slices[1] (Path 1 core_spine) is missing"]
    errors = []
    s1 = ctx.slices[1]
    if s1.get("id") != "SL.1" or s1.get("slice_kind") != "core_spine":
        errors.append("slices[1] must be SL.1 with slice_kind='core_spine'")
    if s1.get("depends_on") != ["SL.0"]:
        errors.append(f"SL.1 must depend only on ['SL.0'], got {s1.get('depends_on')!r}")
    for ref in s1.get("shared_infra_refs") or []:
        if str(ref).strip().lower() in UNBOUNDED_INFRA:
            errors.append(f"SL.1 shared_infra_refs must be minimal and bounded, got {ref!r}")
    return errors


def _slice_effort(sl):
    return int(sl.get("new_tables_count", 0)) + int(sl.get("new_operations_count", 0))


def _r4_parallel_conflicts(s2, later_slices):
    errors = []
    s2_effort = _slice_effort(s2)
    s2_reuse = float(s2.get("reuse_ratio", 0.0))
    for later in later_slices:
        if not isinstance(later, dict) or later.get("slice_kind") != "parallel_path":
            continue
        later_effort = _slice_effort(later)
        later_reuse = float(later.get("reuse_ratio", 0.0))
        if later_effort < s2_effort:
            errors.append(
                f"SL.2 effort ({s2_effort}) exceeds later parallel path {later.get('id')} "
                f"({later_effort}) without rank_override_reason"
            )
        if later_reuse > s2_reuse:
            errors.append(
                f"SL.2 reuse_ratio ({s2_reuse}) is lower than later parallel path {later.get('id')} "
                f"({later_reuse}) without rank_override_reason"
            )
    return errors


def _rule_r4(ctx):
    if len(ctx.slices) < 3 or not isinstance(ctx.slices[2], dict):
        return []
    errors = []
    s2 = ctx.slices[2]
    if s2.get("id") != "SL.2" or s2.get("slice_kind") != "reuse_proof":
        errors.append("slices[2] must be SL.2 with slice_kind='reuse_proof'")
    if "SL.1" not in (s2.get("depends_on") or []):
        errors.append("SL.2 must depend on SL.1")
    override = s2.get("rank_override_reason")
    if not (isinstance(override, str) and override.strip()):
        errors.extend(_r4_parallel_conflicts(s2, ctx.slices[3:]))
    return errors


def _steps_in_order(steps):
    if not steps:
        return False
    prev = 0
    for step in steps:
        if not isinstance(step, dict):
            return False
        rank = LAYER_ORDER.get(step.get("layer"))
        if rank is None or rank < prev:
            return False
        prev = rank
    return True


def _slice_passes_r5(sl):
    if sl.get("slice_kind") == "scaffold":
        return True
    if sl.get("prebuild_contract_and_tests_required") is not True:
        return False
    if not (sl.get("interface_contract_ops") or sl.get("ui_hooks")):
        return False
    return _steps_in_order(sl.get("build_steps") or [])


def _rule_r5(ctx):
    failed = []
    for idx, sl in enumerate(ctx.slices):
        if not isinstance(sl, dict):
            failed.append(f"/slices/{idx}")
        elif not _slice_passes_r5(sl):
            failed.append(sl.get("id") or f"/slices/{idx}")
    return sorted(set(failed))


def _external_checks_valid(checks):
    for ex in checks or []:
        if not isinstance(ex, dict):
            return False
        if ex.get("standin_blocks_merge") is not True or ex.get("live_blocks_merge") is not False:
            return False
    return True


def _rule_r6(ctx):
    failed = []
    for idx, sl in enumerate(ctx.slices):
        if not isinstance(sl, dict):
            failed.append(f"/slices/{idx}")
        elif not _external_checks_valid(sl.get("external_checks")):
            failed.append(sl.get("id") or f"/slices/{idx}")
    return sorted(set(failed))


def _covered_sets(doc, slices):
    features, trs = set(), set()
    for sl in slices:
        if isinstance(sl, dict):
            features.update(sl.get("feature_slugs") or [])
            trs.update(sl.get("acceptance_test_ids") or [])
    deferred = (doc.get("deferred") if isinstance(doc, dict) else []) or []
    for item in deferred:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "feature":
            features.add(item.get("id"))
        elif item.get("kind") == "test_row":
            trs.add(item.get("id"))
    return features, trs


def _vp_agreement_errors(doc, vp_doc):
    errors = []
    vp_ic, doc_ic = vp_doc.get("interface_contract"), doc.get("interface_contract")
    if isinstance(vp_ic, dict) and isinstance(doc_ic, dict):
        if vp_ic.get("sha256") != doc_ic.get("sha256"):
            errors.append("interface_contract.sha256 disagrees between slice-plans and verification-pack")
    vp_as, doc_as = vp_doc.get("acceptance_suite"), doc.get("acceptance_suite")
    if isinstance(vp_as, dict) and isinstance(doc_as, dict):
        if vp_as.get("suite_sha") != doc_as.get("suite_sha"):
            errors.append("acceptance_suite.suite_sha disagrees between slice-plans and verification-pack")
        if doc_as.get("binding_map_version") == "1" and doc_as != vp_as:
            errors.append("acceptance binding maps disagree between slice-plans and verification-pack")
    return errors


def _check_r7_vp(doc, upstream, covered_features):
    if "verification-pack" not in upstream:
        return [], None
    vp_doc = _load_single_upstream(upstream["verification-pack"], "verification-pack*.json", "verification-pack")
    errors = [
        f"orphan feature: {feat['slug']}"
        for feat in (vp_doc.get("features") or [])
        if isinstance(feat, dict) and isinstance(feat.get("slug"), str) and feat["slug"] not in covered_features
    ]
    if isinstance(doc, dict):
        errors.extend(_vp_agreement_errors(doc, vp_doc))
    vp_trs = None
    if isinstance(vp_doc.get("test_bindings"), list):
        vp_trs = {
            b["test_row_id"]
            for b in vp_doc["test_bindings"]
            if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)
        }
    return errors, vp_trs


def _check_r7_ic(doc, upstream):
    if "interface-contract" not in upstream or not isinstance(doc, dict):
        return []
    if not isinstance(doc.get("interface_contract"), dict):
        return []
    ic_doc = _load_single_upstream(upstream["interface-contract"], "interface-contract*.json", "interface-contract")
    ic_sha = SC.sha256_canonical(ic_doc)
    declared = doc["interface_contract"].get("sha256")
    if declared != ic_sha:
        return [f"interface_contract.sha256 {declared} != upstream {ic_sha}"]
    return []


def _binding_tuples(entries):
    return {
        (entry["test_row_id"], entry["obligation_id"], entry["test_sha"])
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict)
        and all(isinstance(entry.get(key), str) for key in ("test_row_id", "obligation_id", "test_sha"))
    }


def _check_r7_as_ledger(doc, as_doc, as_trs):
    ledger = as_doc.get("obligation_bindings")
    if not isinstance(ledger, dict):
        return []
    expected = _binding_tuples(ledger.get("entries"))
    as_trs.update(alias for alias, _, _ in expected)
    slice_as = doc.get("acceptance_suite") if isinstance(doc, dict) else None
    actual = _binding_tuples(slice_as.get("binding_map") if isinstance(slice_as, dict) else None)
    return ["acceptance binding map disagrees with the compiled suite"] if expected != actual else []


def _check_r7_as(doc, upstream, covered_trs):
    if "acceptance-suite" not in upstream:
        return [], None
    as_doc = _load_single_upstream(upstream["acceptance-suite"], "acceptance-suite*.json", "acceptance-suite")
    as_trs = set()
    errors = _check_r7_as_ledger(doc, as_doc, as_trs)
    for tr in as_doc.get("test_rows") or []:
        if isinstance(tr, dict) and isinstance(tr.get("id"), str):
            as_trs.add(tr["id"])
            if tr["id"] not in covered_trs:
                errors.append(f"orphan test_row: {tr['id']}")
    doc_as = doc.get("acceptance_suite") if isinstance(doc, dict) else None
    if isinstance(as_doc.get("suite_sha"), str) and isinstance(doc_as, dict):
        if doc_as.get("suite_sha") != as_doc["suite_sha"]:
            errors.append(f"acceptance_suite.suite_sha {doc_as.get('suite_sha')} != upstream {as_doc['suite_sha']}")
    return errors, as_trs


def _check_r7_markdown(doc, slices, md_path):
    if not md_path:
        return []
    path = Path(md_path)
    if not path.is_file():
        return [f"markdown file not found: {md_path}"]
    deferred_len = len((doc.get("deferred") if isinstance(doc, dict) else []) or [])
    expected = f"Counts: slices={len(slices)}, deferred={deferred_len}"
    if expected not in path.read_text(encoding="utf-8"):
        return [f"markdown missing '{expected}'"]
    return []


def _rule_r7(ctx):
    covered_features, covered_trs = _covered_sets(ctx.doc, ctx.slices)
    vp_errors, vp_trs = _check_r7_vp(ctx.doc, ctx.upstream, covered_features)
    ic_errors = _check_r7_ic(ctx.doc, ctx.upstream)
    as_errors, as_trs = _check_r7_as(ctx.doc, ctx.upstream, covered_trs)
    errors = vp_errors + ic_errors + as_errors
    known_trs = as_trs if as_trs else vp_trs
    if known_trs is not None:
        for missing_tr in sorted(known_trs - covered_trs):
            msg = f"orphan test_row: {missing_tr}"
            if msg not in errors:
                errors.append(msg)
        if isinstance(ctx.doc, dict) and isinstance(ctx.doc.get("acceptance_suite"), dict):
            errors.extend(f"unknown test_row: {tr}" for tr in sorted(covered_trs - known_trs))
    errors.extend(_check_r7_markdown(ctx.doc, ctx.slices, ctx.markdown))
    return errors


RULES = (
    RE.RuleSpec("SP.R1", "stage", check=_rule_r1),
    RE.RuleSpec("SP.R2", "record", check=_rule_r2),
    RE.RuleSpec("SP.R3", "stage", check=_rule_r3),
    RE.RuleSpec("SP.R4", "stage", check=_rule_r4),
    RE.RuleSpec("SP.R5", "record", check=_rule_r5),
    RE.RuleSpec("SP.R6", "record", check=_rule_r6),
    RE.RuleSpec("SP.R7", "stage", check=_rule_r7),
)


def check_slice_plans(args, report):
    """Evaluate all slice-plans rules SP.R1..SP.R7 and record results on report."""
    doc = _load_plan_doc(args.docs)
    report.source(SCHEMA_PATH, sha256=SC.sha256_bytes(SCHEMA_PATH))
    raw_slices = doc.get("slices") if isinstance(doc, dict) and isinstance(doc.get("slices"), list) else []
    ctx = _CheckContext(
        doc=doc,
        slices=tuple(raw_slices),
        upstream=types.MappingProxyType(dict(args.upstream)),
        markdown=getattr(args, "markdown", None),
    )
    RE.run_rules(report, RULES, ctx)


def validate_apply(records, manifest_path):
    """Validate candidate change-delta records for the slice-plans stage."""
    _ = manifest_path
    jsonschema = SC.load_jsonschema()
    schema = SC.zod_view(_load_schema())
    validator = jsonschema.Draft7Validator({
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": schema["definitions"],
        "$ref": "#/definitions/slice",
    })
    problems = []
    for rec in records:
        rid = rec.get("id", "")
        if not isinstance(rid, str) or not RECORD_ID_RE.match(rid):
            problems.append(f"{rid!r}: record ID must match SL.<n> or EFF.slice-plans.<CR>")
            continue
        if rec.get("action") == "retire" or rec.get("kind") == "stage_effect":
            continue
        problems.extend(f"{rid}: {err.message}" for err in validator.iter_errors(rec.get("body")))
    return problems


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
    problems = _schema_errors(doc)
    if problems:
        raise SC.BadInput(f"spec {spec_path} breaks the schema: " + "; ".join(problems))
    return doc


def build_from_spec(spec_path, out_dir, stamp=None):
    """Validate spec_path and atomically write slice-plans JSON and BUILD-PLAN markdown."""
    doc = _load_valid_spec(spec_path, stamp)
    resolved_stamp = stamp or _now_stamp()
    json_out = os.path.join(out_dir, f"slice-plans-v1-{resolved_stamp}.json")
    md_out = os.path.join(out_dir, f"BUILD-PLAN-{resolved_stamp}.md")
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
    stage=STAGE,
    script=__file__,
    apply=validate_apply,
    check=check_slice_plans,
    draw=None,
    other_commands=legacy_main,
    check_flags=(("--markdown", {"default": None}),),
    schema_files=(SCHEMA_PATH,),
)


def main(argv=None):
    """Run one slice-plans CLI command via stage_contract.run."""
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
