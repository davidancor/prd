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

STAGE = "verification-pack"
SCHEMA_ID = "prd.verification-pack.v1"
SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "verification-pack.schema.json")
TEST_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
STAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")
RECORD_ID_RE = re.compile(r"^(VP\.FT\.[a-z][a-z0-9-]*|VP\.FV\.[A-Za-z0-9._-]+|VP\.TB\.TR-\d+|EFF\.verification-pack\..+)$")
STUB_FORMAL_RE = re.compile(r"(?:\bMODULE\b|\bSPECIFICATION\b|\bINVARIANT\b|----\s*MODULE)", re.IGNORECASE)
ALLOWED_RISK_CLASSES = frozenset({"concurrency", "retry", "state_machine", "parser", "unsafe"})
REQUIRED_SKILL_H2S = ("Launch", "Doctor", "Drive", "Evidence", "Cleanup", "Helpers")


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


def _load_pack_doc(docs):
    if len(docs) == 1:
        return next(iter(docs.values()))
    return SC.one_doc(docs, "verification-pack*.json")


def _load_single_upstream(copy_path, pattern, label):
    docs = SC.copy_docs(copy_path)
    if len(docs) == 1:
        return next(iter(docs.values()))
    try:
        return SC.one_doc(docs, pattern)
    except SC.BadInput as e:
        raise SC.BadInput(f"upstream {label} at {copy_path}: {e}")


def _schema_errors(doc):
    validator = _require_jsonschema().Draft7Validator(SC.zod_view(_load_schema()))
    errors = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.path)):
        ptr = "/" + "/".join(str(p) for p in err.path) if err.path else "/"
        errors.append(f"{ptr}: {err.message}")
    return errors


def _index_interface_contract(doc):
    ops = set()
    op_kinds = {}
    cli_cmds = set()
    pages = {}
    all_test_ids = set()
    all_labels = set()

    if isinstance(doc, dict) and doc.get("_schema") == "module-7c.interface-contract.v1":
        for r in doc.get("routes") or []:
            if not isinstance(r, dict):
                continue
            cid = r.get("contract_id")
            kind = r.get("kind", "http")
            if isinstance(cid, str) and cid:
                ops.add(cid)
                op_kinds[cid] = kind
            if kind == "script" and isinstance(r.get("path_or_entrypoint"), str):
                cli_cmds.add(r["path_or_entrypoint"])
        gs = doc.get("grants_and_standins") or {}
        if isinstance(gs, dict):
            for cop in gs.get("consumed_operations") or []:
                if isinstance(cop, dict) and isinstance(cop.get("contract_id"), str):
                    ops.add(cop["contract_id"])
                    op_kinds.setdefault(cop["contract_id"], "http")
        for h in doc.get("ui_hooks") or []:
            if not isinstance(h, dict):
                continue
            page = h.get("route_path")
            tid = h.get("test_id")
            if isinstance(page, str) and page:
                entry = pages.setdefault(page, {"test_ids": set(), "required_labels": set()})
                if isinstance(tid, str) and tid:
                    entry["test_ids"].add(tid)
            if isinstance(tid, str) and tid:
                all_test_ids.add(tid)
        return {
            "sha256": SC.sha256_canonical(doc),
            "version": str(doc.get("contract_version", "1")),
            "operations": ops,
            "operation_kinds": op_kinds,
            "cli_commands": cli_cmds,
            "pages": pages,
            "all_test_ids": all_test_ids,
            "all_labels": all_labels,
        }

    for r in doc.get("routes") or []:
        if isinstance(r, dict) and isinstance(r.get("operation_id"), str):
            oid = r["operation_id"]
            kind = r.get("kind", "http")
            ops.add(oid)
            op_kinds[oid] = kind
            if kind == "script" and isinstance(r.get("command"), str):
                cli_cmds.add(r["command"])
    gs = doc.get("grants_and_standins") or {}
    if isinstance(gs, dict):
        for op_id in gs.get("consumed_operations") or []:
            if isinstance(op_id, str):
                ops.add(op_id)
                op_kinds.setdefault(op_id, "http")
    for c in doc.get("cli_commands") or []:
        if isinstance(c, dict) and isinstance(c.get("command"), str):
            cli_cmds.add(c["command"])
        elif isinstance(c, str):
            cli_cmds.add(c)
    hooks = doc.get("ui_hooks")
    hook_list = []
    if isinstance(hooks, dict):
        hook_list = [hooks]
    elif isinstance(hooks, list):
        hook_list = [h for h in hooks if isinstance(h, dict)]
    for h in hook_list:
        page = h.get("page")
        tids = set((h.get("test_ids") or {}).values()) if isinstance(h.get("test_ids"), dict) else set()
        labels = set((h.get("required_labels") or {}).values()) if isinstance(h.get("required_labels"), dict) else set()
        if isinstance(page, str):
            pages[page] = {"test_ids": tids, "required_labels": labels}
        all_test_ids.update(tids)
        all_labels.update(labels)
    return {
        "sha256": SC.sha256_canonical(doc) if isinstance(doc, dict) else None,
        "version": str(doc.get("contract_version", "1")) if isinstance(doc, dict) else None,
        "operations": ops,
        "operation_kinds": op_kinds,
        "cli_commands": cli_cmds,
        "pages": pages,
        "all_test_ids": all_test_ids,
        "all_labels": all_labels,
    }


def _index_acceptance_suite(doc):
    rows = {}
    suite_sha = doc.get("suite_sha") if isinstance(doc, dict) else None
    tests_by_sha = {}
    for r in (doc.get("test_rows") if isinstance(doc, dict) else None) or []:
        if isinstance(r, dict) and isinstance(r.get("id"), str):
            rows[r["id"]] = r
    for t in (doc.get("tests") if isinstance(doc, dict) else None) or []:
        if isinstance(t, dict) and isinstance(t.get("test_sha"), str):
            tests_by_sha[t["test_sha"]] = t
    bmap = None
    if isinstance(doc, dict):
        ledger = doc.get("obligation_bindings")
        if isinstance(ledger, dict) and isinstance(ledger.get("entries"), list):
            bmap = [entry for entry in ledger["entries"]
                    if isinstance(entry, dict) and isinstance(entry.get("test_sha"), str)]
        elif isinstance(doc.get("binding_map"), list):
            bmap = doc["binding_map"]
        elif isinstance(doc.get("acceptance_suite"), dict) and isinstance(doc["acceptance_suite"].get("binding_map"), list):
            bmap = doc["acceptance_suite"]["binding_map"]
    if bmap is not None:
        for entry in bmap:
            if isinstance(entry, dict) and isinstance(entry.get("test_row_id"), str):
                rows[entry["test_row_id"]] = entry
    return {
        "rows": rows,
        "suite_sha": suite_sha,
        "tests_by_sha": tests_by_sha,
    }


def _index_fmea(doc):
    ids = set()
    for key in ("rows", "failure_modes"):
        for r in doc.get(key) or []:
            if isinstance(r, dict):
                rid = r.get("id") or r.get("mode_id")
                if isinstance(rid, str):
                    ids.add(rid)
    return ids


def render_skill_md(doc):
    slug = doc["app_slug"]
    name = doc["app_name"]
    status = doc["status"]
    harness = doc["harness_name"]
    slots = doc["runtime_slots"]
    lines = [
        "---",
        f"name: verify-{slug}",
        f'description: "Verify {name} user-facing behavior against its design contract and feature map. Status: {status}."',
        "---",
        "",
        f"# Verify {name}",
        "",
        f"Status: `{status}`.",
        "",
        f"Read `features/README.md` before driving anything. Every feature recipe binds `contracts/interface-contract.json` wire handles to binary `tests/acceptance/` pass conditions.",
        "",
        "## First-boot grounding (Slice 0)",
        "",
        "At design time this skill is a seed (`status: design-seed`). Once the app boots for the first time, replace every `BIND_ON_FIRST_BOOT` slot below with the proven local command, run one mapped feature end to end, confirm evidence survives cleanup, and flip `status: design-seed` to `status: proven`.",
        "",
        "## Launch",
        "",
        f"- Command: `{slots['launch_command']}`",
        f"- Readiness signal: `{slots['readiness_signal']}`",
        "- Launch must reach a usable state from an empty data directory, including migrations and seed data.",
        "- Never drive an instance this run did not start.",
        "",
        "## Doctor",
        "",
        f"- Command: `{slots['doctor_command']}`",
        "- Run doctor before the first drive and after any failed drive. Stop on any production host or unexpected port owner.",
        "",
        "## Drive",
        "",
        f"- Harness: `{harness}`",
        "- Drive features using the recipes in `features/README.md` and plain `data-testid` or ARIA handles from `contracts/interface-contract.json`.",
        "- Never rely on CSS selectors, DOM nesting, or internal component names.",
        "",
        "## Evidence",
        "",
        f"- Location: `{slots['evidence_dir']}`",
        "- Pair every user action with the resulting stored state or response body; a final screenshot alone is never sufficient proof.",
        "- Report unreachable paths explicitly with the attempted command and unmet precondition.",
        "",
        "## Cleanup",
        "",
        f"- Command: `{slots['cleanup_command']}`",
        "- Kill only processes started by this run. Cleanup must never delete proof artifacts under the evidence location.",
        "",
        "## Helpers",
        "",
    ]
    helpers = slots.get("helpers") or []
    if helpers:
        for h in helpers:
            lines.append(f"- `{h}`")
    else:
        lines.append("- `BIND_ON_FIRST_BOOT`: register executable helper scripts once Slice 0 lands.")

    formal = doc.get("formal_verification_candidates") or []
    if formal:
        lines.extend([
            "",
            "## Formal verification candidates",
            "",
            "Run `create-formal-verification-skill` on these high-risk invariants once real code exists; never model unbuilt code.",
            "",
            "| Candidate | FMEA | Risk class | Property | Suggested tool |",
            "|---|---|---|---|---|",
        ])
        for fc in formal:
            lines.append(
                f"| `{fc['id']}` | `{fc['fmea_id']}` | `{fc['risk_class']}` | {fc['property']} | `{fc['suggested_tool']}` |"
            )

    lines.extend([
        "",
        "## Maintenance loop",
        "",
        "Once `status: proven`, run `/maintain-verification-skill` after behavior changes to reconcile source code against `features/*.md`, drive every mapped feature live, and keep drift out of this skill.",
        "",
    ])
    return "\n".join(lines)


def render_features_readme(doc):
    name = doc["app_name"]
    harness = doc["harness_name"]
    slots = doc["runtime_slots"]
    lines = [
        f"# {name} verification map",
        "",
        f"This directory is the maintained verification map for {name} (`status: {doc['status']}`). Read this index before driving the app, then follow the matching feature file.",
        "",
        "## Baseline preconditions",
        "",
        f"- Launch command: `{slots['launch_command']}` (ready signal: `{slots['readiness_signal']}`).",
        f"- Doctor check: `{slots['doctor_command']}`.",
        f"- Evidence directory: `{slots['evidence_dir']}`.",
        "",
        "## Driving conventions",
        "",
        f"- Drive every recipe through `{harness}` using plain `data-testid` tokens and routes from `contracts/interface-contract.json`.",
        "- Capture both the user action and the resulting stored state or response.",
        "- Never report a skipped path as verified through another route.",
        "",
        "## Feature entry contract",
        "",
        f"Each feature file opens with an H1 title and one summary paragraph, then uses exactly four H2 sections in order: `Sub-features`, `How to get to it (user POV)`, `Driving it with {harness}`, and `Gotchas`.",
        "",
        "## Features",
        "",
    ]
    for feat in doc["features"]:
        lines.append(f"- [{feat['title']}](./{feat['slug']}.md) — {feat['summary']}")
    lines.append("")
    return "\n".join(lines)


def render_feature_md(doc, feat):
    harness = doc["harness_name"]
    lines = [
        f"# {feat['title']}",
        "",
        feat["summary"],
        "",
        "## Sub-features",
        "",
    ]
    for sf in feat["sub_features"]:
        trs = ", ".join(sf["test_row_ids"])
        lines.append(f"- `{sf['id']}`: {sf['description']} ({trs}). {sf['verdict']}.")

    lines.extend(["", "## How to get to it (user POV)", ""])
    for ep in feat["entry_points"]:
        parts = [ep["label"]]
        if ep.get("page"):
            parts.append(f"page `{ep['page']}`")
        if ep.get("ui_test_id"):
            parts.append(f"testid `{ep['ui_test_id']}`")
        if ep.get("operation_id"):
            parts.append(f"operation `{ep['operation_id']}`")
        if ep.get("command"):
            parts.append(f"command `{ep['command']}`")
        lines.append(f"- {' · '.join(parts)}")

    lines.extend(["", f"## Driving it with {harness}", "", "Preconditions:", ""])
    for pre in feat["preconditions"]:
        lines.append(f"- {pre}")
    lines.append("")
    for st in feat["steps"]:
        handle_note = ""
        if st.get("handle_kind") and st["handle_kind"] != "none" and st.get("handle"):
            handle_note = f" Handle `{st['handle_kind']}={st['handle']}`."
        lines.append(f"- **{st['label']}.** {st['action']}.{handle_note} Expect: {st['observable_result']}.")

    lines.extend(["", "## Gotchas", ""])
    if feat["gotchas"]:
        for g in feat["gotchas"]:
            lines.append(f"- {g['text']} (source `{g['cite']['stage']}:{g['cite']['id']}`).")
    else:
        lines.append("- No design-time gotchas recorded yet; populate during Slice 0 live proof.")
    lines.append("")
    return "\n".join(lines)


def write_skill_tree(doc, skill_dir):
    os.makedirs(os.path.join(skill_dir, "features"), exist_ok=True)
    SC.write_new(os.path.join(skill_dir, "SKILL.md"), render_skill_md(doc))
    SC.write_new(os.path.join(skill_dir, "features", "README.md"), render_features_readme(doc))
    for feat in doc["features"]:
        SC.write_new(
            os.path.join(skill_dir, "features", f"{feat['slug']}.md"),
            render_feature_md(doc, feat),
        )


def _refuse_existing(*paths):
    for path in paths:
        if os.path.exists(path):
            raise SC.BadInput(f"refusing to overwrite {path}")


def publish_skill_tree(doc, skill_out):
    """Render the skill folder beside skill_out and move it to its name once every file is written."""
    _refuse_existing(skill_out)
    parent = os.path.dirname(os.path.abspath(skill_out))
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=".build-") as stage:
        staged = os.path.join(stage, "tree")
        write_skill_tree(doc, staged)
        os.replace(staged, skill_out)


def _h2_headings(md_text):
    return [m.group(1).strip() for m in re.finditer(r"^##\s+(.+?)\s*$", md_text, re.MULTILINE)]


def _check_skill_dir(doc, skill_dir):
    r5_errors = []
    r6_errors = []
    skill_md_path = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(skill_md_path):
        r5_errors.append(f"missing {skill_md_path}")
    else:
        text = open(skill_md_path).read()
        expected_name = f"name: verify-{doc['app_slug']}"
        if not text.startswith("---\n") or expected_name not in text.split("---", 2)[1]:
            r5_errors.append(f"SKILL.md missing YAML frontmatter with '{expected_name}'")
        if "status: design-seed" not in text and "Status: `design-seed`" not in text:
            r5_errors.append("SKILL.md missing design-seed status marker")
        h2s = _h2_headings(text)
        for req in REQUIRED_SKILL_H2S:
            if req not in h2s:
                r5_errors.append(f"SKILL.md missing H2 section '## {req}'")
        if "maintain-verification-skill" not in text:
            r5_errors.append("SKILL.md missing maintain-verification-skill upkeep reference")
        slots = doc.get("runtime_slots") or {}
        if any(v == "BIND_ON_FIRST_BOOT" for v in slots.values() if isinstance(v, str)):
            if "BIND_ON_FIRST_BOOT" not in text:
                r5_errors.append("SKILL.md omitted BIND_ON_FIRST_BOOT marker for unbound runtime slot")

    features_dir = os.path.join(skill_dir, "features")
    readme_path = os.path.join(features_dir, "README.md")
    if not os.path.isfile(readme_path):
        r6_errors.append(f"missing {readme_path}")
    else:
        readme_text = open(readme_path).read()
        linked = sorted(set(re.findall(r"\(\./([a-z][a-z0-9-]*\.md)\)", readme_text)))
        actual = sorted(
            f for f in os.listdir(features_dir)
            if f.endswith(".md") and f != "README.md"
        )
        expected = sorted(f"{feat['slug']}.md" for feat in doc.get("features") or [] if isinstance(feat, dict) and isinstance(feat.get("slug"), str))
        if linked != actual:
            r6_errors.append(f"features/README.md links {linked} != files on disk {actual}")
        if actual != expected:
            r6_errors.append(f"features/ files {actual} != pack features {expected}")
        expected_h2s = [
            "Sub-features",
            "How to get to it (user POV)",
            f"Driving it with {doc.get('harness_name', '')}",
            "Gotchas",
        ]
        for fname in actual:
            fpath = os.path.join(features_dir, fname)
            ftext = open(fpath).read()
            if not re.match(r"^#\s+\S", ftext):
                r6_errors.append(f"{fname}: missing H1 title")
            fh2s = _h2_headings(ftext)
            if fh2s != expected_h2s:
                r6_errors.append(f"{fname}: H2 headings {fh2s} != expected {expected_h2s}")

    return r5_errors, r6_errors


def check_pack(args, report):
    doc = _load_pack_doc(args.docs)
    upstream = args.upstream
    report.source(SCHEMA_PATH, sha256=SC.sha256_bytes(SCHEMA_PATH))

    # VP.R1: schema + design-seed status
    r1_errors = _schema_errors(doc)
    if isinstance(doc, dict) and doc.get("status") != "design-seed":
        r1_errors.append(f"/status: design-time pack must have status 'design-seed', got {doc.get('status')!r}")
    report.rule("VP.R1", "VP.R1", "stage", r1_errors)

    ic_index = None
    if "interface-contract" in upstream:
        ic_doc = _load_single_upstream(upstream["interface-contract"], "interface-contract*.json", "interface-contract")
        ic_index = _index_interface_contract(ic_doc)

    as_index = None
    as_rows = None
    if "acceptance-suite" in upstream:
        as_doc = _load_single_upstream(upstream["acceptance-suite"], "acceptance-suite*.json", "acceptance-suite")
        as_index = _index_acceptance_suite(as_doc)
        as_rows = as_index["rows"]

    fmea_ids = None
    if "fmea" in upstream:
        fmea_doc = _load_single_upstream(upstream["fmea"], "fmea*.json", "fmea")
        fmea_ids = _index_fmea(fmea_doc)

    # Check pinned contract and suite hashes when declared on the verification pack.
    if ic_index is not None and isinstance(doc, dict) and isinstance(doc.get("interface_contract"), dict):
        declared_ic = doc["interface_contract"]
        if declared_ic.get("sha256") and ic_index.get("sha256") and declared_ic["sha256"] != ic_index["sha256"]:
            r1_errors_ic = [f"/interface_contract/sha256: pack bound to {declared_ic['sha256']}, upstream is {ic_index['sha256']}"]
        else:
            r1_errors_ic = []
    else:
        r1_errors_ic = []

    # VP.R2: acceptance-suite TR-n -> interface-contract wire binding
    if (ic_index is None or as_rows is None) and getattr(args, "require_upstream", False):
        missing = [k for k, v in (("interface-contract", ic_index), ("acceptance-suite", as_rows)) if v is None]
        report.not_run("VP.R2", "VP.R2", "record", f"missing required upstream: {', '.join(missing)}")
    else:
        r2_fail = list(r1_errors_ic)
        raw_bindings = doc.get("test_bindings") if isinstance(doc, dict) else []
        by_tr = {}
        for idx, b in enumerate(raw_bindings or []):
            if not isinstance(b, dict):
                r2_fail.append(f"/test_bindings/{idx}")
                continue
            tid = b.get("test_row_id")
            if isinstance(tid, str):
                if tid in by_tr:
                    r2_fail.append(tid)
                by_tr[tid] = b

        # Validate embedded acceptance_suite binding_map when present on the pack.
        pack_as = doc.get("acceptance_suite") if isinstance(doc, dict) and isinstance(doc.get("acceptance_suite"), dict) else None
        if pack_as is not None:
            if as_index is not None and as_index.get("suite_sha") and pack_as.get("suite_sha") != as_index["suite_sha"]:
                r2_fail.append("/acceptance_suite/suite_sha")
            seen_bmap_trs = set()
            seen_obligations = set()
            for entry in pack_as.get("binding_map") or []:
                if not isinstance(entry, dict):
                    continue
                btid = entry.get("test_row_id")
                obid = entry.get("obligation_id")
                if not isinstance(btid, str) or btid in seen_bmap_trs or not isinstance(obid, str) or obid in seen_obligations:
                    r2_fail.append(btid or "/acceptance_suite/binding_map")
                    continue
                seen_bmap_trs.add(btid)
                seen_obligations.add(obid)
                vkind = entry.get("verify_kind")
                tsha = entry.get("test_sha")
                if pack_as.get("binding_map_version") == "1" and as_rows is not None:
                    upstream = as_rows.get(btid, {})
                    if any(upstream.get(key) != entry.get(key) for key in ("obligation_id", "test_sha")):
                        r2_fail.append(btid)
                if vkind == "excluded":
                    if not isinstance(entry.get("exclusion_reason"), str) or not entry["exclusion_reason"].strip():
                        r2_fail.append(btid)
                else:
                    if not isinstance(tsha, str) or not tsha.strip():
                        r2_fail.append(btid)
                    elif as_index is not None and as_index["tests_by_sha"]:
                        actual = as_index["tests_by_sha"].get(tsha)
                        if actual is None:
                            r2_fail.append(btid)
                        elif actual.get("source_ref") != entry.get("source_ref") or actual.get("verify_kind") != vkind:
                            r2_fail.append(btid)
            if as_rows is None or not as_rows:
                as_rows = {e["test_row_id"]: e for e in (pack_as.get("binding_map") or []) if isinstance(e, dict) and isinstance(e.get("test_row_id"), str)}
            elif as_index is not None and as_index["tests_by_sha"]:
                # Check every compiled test in upstream suite is represented in binding_map.
                mapped_shas = {
                    e.get("test_sha")
                    for e in (pack_as.get("binding_map") or [])
                    if isinstance(e, dict) and isinstance(e.get("test_sha"), str)
                }
                for tsha in sorted(as_index["tests_by_sha"]):
                    if tsha not in mapped_shas:
                        r2_fail.append(f"unmapped_test:{tsha[:12]}")

        if as_rows is not None:
            for tid in sorted(as_rows):
                if tid not in by_tr:
                    r2_fail.append(tid)
            for tid in sorted(by_tr):
                if tid not in as_rows:
                    r2_fail.append(tid)
        for tid, b in sorted(by_tr.items()):
            surface = b.get("surface")
            if surface == "non_boundary":
                if not isinstance(b.get("disposition"), str) or not b["disposition"].strip():
                    r2_fail.append(tid)
                continue
            if surface == "api":
                op_id = b.get("operation_id")
                if not isinstance(op_id, str) or not op_id.strip():
                    r2_fail.append(tid)
                elif ic_index is not None:
                    if op_id not in ic_index["operations"]:
                        r2_fail.append(tid)
                    elif ic_index["operation_kinds"].get(op_id, "http") != "http":
                        # Never label file, event, or script operations as HTTP api surface.
                        r2_fail.append(tid)
            elif surface in ("event", "file"):
                op_id = b.get("operation_id")
                if not isinstance(op_id, str) or not op_id.strip():
                    r2_fail.append(tid)
                elif ic_index is not None:
                    if op_id not in ic_index["operations"] or ic_index["operation_kinds"].get(op_id) != surface:
                        r2_fail.append(tid)
            elif surface == "cli":
                cmd = b.get("command")
                op_id = b.get("operation_id")
                if isinstance(cmd, str) and cmd.strip():
                    if ic_index is not None and ic_index["cli_commands"] and cmd not in ic_index["cli_commands"]:
                        r2_fail.append(tid)
                elif isinstance(op_id, str) and op_id.strip():
                    if ic_index is not None and (op_id not in ic_index["operations"] or ic_index["operation_kinds"].get(op_id) != "script"):
                        r2_fail.append(tid)
                else:
                    r2_fail.append(tid)
            elif surface == "ui":
                page = b.get("ui_page")
                utid = b.get("ui_test_id")
                if not isinstance(page, str) or not isinstance(utid, str) or not TEST_ID_RE.match(utid):
                    r2_fail.append(tid)
                elif ic_index is not None:
                    page_hooks = ic_index["pages"].get(page)
                    if not page_hooks or utid not in page_hooks["test_ids"]:
                        r2_fail.append(tid)
            else:
                r2_fail.append(tid)
        report.per_record("VP.R2", "VP.R2", sorted(set(r2_fail)))

    # VP.R3, VP.R4, VP.R7: per-feature checks
    r3_fail = []
    r4_fail = []
    r7_fail = []
    raw_features = doc.get("features") if isinstance(doc, dict) else []
    for idx, feat in enumerate(raw_features or []):
        if not isinstance(feat, dict):
            fid = f"/features/{idx}"
            r3_fail.append(fid)
            r4_fail.append(fid)
            r7_fail.append(fid)
            continue
        fid = feat.get("id") or f"/features/{idx}"
        # VP.R3
        sfs = feat.get("sub_features") or []
        if not feat.get("use_case_ids") or not sfs:
            r3_fail.append(fid)
        for sf in sfs:
            if not isinstance(sf, dict):
                r3_fail.append(fid)
                continue
            if sf.get("verdict") != "NOT_YET_VERIFIED":
                r3_fail.append(fid)
            tids = sf.get("test_row_ids") or []
            if not tids:
                r3_fail.append(fid)
            if as_rows is not None:
                for tid in tids:
                    if tid not in as_rows:
                        r3_fail.append(fid)
        # VP.R4
        for ep in feat.get("entry_points") or []:
            if not isinstance(ep, dict):
                r4_fail.append(fid)
                continue
            utid = ep.get("ui_test_id")
            if utid is not None:
                if not isinstance(utid, str) or not TEST_ID_RE.match(utid):
                    r4_fail.append(fid)
                elif ic_index is not None and utid not in ic_index["all_test_ids"]:
                    r4_fail.append(fid)
            op_id = ep.get("operation_id")
            if op_id is not None and ic_index is not None and op_id not in ic_index["operations"]:
                r4_fail.append(fid)
        for st in feat.get("steps") or []:
            if not isinstance(st, dict):
                r4_fail.append(fid)
                continue
            hk = st.get("handle_kind")
            hv = st.get("handle")
            if hk == "ui_test_id":
                if not isinstance(hv, str) or not TEST_ID_RE.match(hv):
                    r4_fail.append(fid)
                elif ic_index is not None and hv not in ic_index["all_test_ids"]:
                    r4_fail.append(fid)
            elif hk == "required_label":
                if not isinstance(hv, str) or not hv.strip():
                    r4_fail.append(fid)
                elif ic_index is not None and hv not in ic_index["all_labels"]:
                    r4_fail.append(fid)
            elif hk == "operation_id":
                if not isinstance(hv, str) or (ic_index is not None and hv not in ic_index["operations"]):
                    r4_fail.append(fid)
        # VP.R7
        for g in feat.get("gotchas") or []:
            if not isinstance(g, dict) or not isinstance(g.get("cite"), dict):
                r7_fail.append(fid)
                continue
            cite = g["cite"]
            if cite.get("stage") not in ("fmea", "test-strategy", "assumption") or not isinstance(cite.get("id"), str) or not cite["id"].strip():
                r7_fail.append(fid)
            elif cite.get("stage") == "fmea" and fmea_ids is not None and cite["id"] not in fmea_ids:
                r7_fail.append(fid)

    report.per_record("VP.R3", "VP.R3", sorted(set(r3_fail)))
    report.per_record("VP.R4", "VP.R4", sorted(set(r4_fail)))

    # VP.R5, VP.R6: rendered skill directory
    skill_dir = getattr(args, "skill_dir", None)
    if not skill_dir:
        report.not_run("VP.R5", "VP.R5", "stage", "no --skill-dir input, so SKILL.md was not checked")
        report.not_run("VP.R6", "VP.R6", "stage", "no --skill-dir input, so features/ map was not checked")
    else:
        r5_err, r6_err = _check_skill_dir(doc, skill_dir)
        report.rule("VP.R5", "VP.R5", "stage", r5_err)
        report.rule("VP.R6", "VP.R6", "stage", r6_err)

    report.per_record("VP.R7", "VP.R7", sorted(set(r7_fail)))

    # VP.R8: formal verification candidates
    r8_fail = []
    for idx, fc in enumerate((doc.get("formal_verification_candidates") if isinstance(doc, dict) else []) or []):
        if not isinstance(fc, dict):
            r8_fail.append(f"/formal_verification_candidates/{idx}")
            continue
        cid = fc.get("id") or f"/formal_verification_candidates/{idx}"
        if fc.get("risk_class") not in ALLOWED_RISK_CLASSES:
            r8_fail.append(cid)
        if fmea_ids is not None and fc.get("fmea_id") not in fmea_ids:
            r8_fail.append(cid)
        prop_text = json.dumps(fc)
        if STUB_FORMAL_RE.search(prop_text):
            r8_fail.append(cid)
    report.per_record("VP.R8", "VP.R8", sorted(set(r8_fail)))


def validate_apply(records, manifest_path):
    jsonschema = _require_jsonschema()
    schema = SC.zod_view(_load_schema())
    feat_validator = jsonschema.Draft7Validator({
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": schema["definitions"],
        "$ref": "#/definitions/feature",
    })
    fv_validator = jsonschema.Draft7Validator({
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": schema["definitions"],
        "$ref": "#/definitions/formal_candidate",
    })
    tb_validator = jsonschema.Draft7Validator({
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": schema["definitions"],
        "$ref": "#/definitions/test_binding",
    })
    problems = []
    for r in records:
        rid = r.get("id", "")
        if not isinstance(rid, str) or not RECORD_ID_RE.match(rid):
            problems.append(f"{rid!r}: record ID must match VP.FT.<slug>, VP.FV.<id>, VP.TB.TR-<n>, or EFF.verification-pack.<CR>")
            continue
        if r.get("action") == "retire" or r.get("kind") == "stage_effect":
            continue
        body = r.get("body")
        if rid.startswith("VP.FT."):
            validator = feat_validator
        elif rid.startswith("VP.TB."):
            validator = tb_validator
        else:
            validator = fv_validator
        for err in validator.iter_errors(body):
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
    json_out = os.path.join(out_dir, f"verification-pack-v1-{stamp}.json")
    skill_out = os.path.join(out_dir, f"verify-{doc['app_slug']}")
    _refuse_existing(json_out, skill_out)
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".build-") as stage:
        staged_skill = os.path.join(stage, "tree")
        staged_json = os.path.join(stage, os.path.basename(json_out))
        write_skill_tree(doc, staged_skill)
        SC.write_new(staged_json, json.dumps(doc, indent=2) + "\n")
        os.replace(staged_skill, skill_out)
        os.replace(staged_json, json_out)
    return json_out, skill_out


def legacy_main(argv):
    parser = argparse.ArgumentParser(prog="verification_pack.py")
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
            json_out, skill_out = build_from_spec(args.spec, args.out_dir, stamp=args.stamp)
            print(f"PASS {STAGE} build: {json_out} {skill_out}")
            return SC.PASS
        if args.command == "export":
            docs = SC.copy_docs(args.copy)
            doc = _load_pack_doc(docs)
            problems = _schema_errors(doc)
            if problems:
                raise SC.BadInput(f"copy {args.copy} breaks the schema: " + "; ".join(problems))
            skill_out = os.path.join(args.out_dir, f"verify-{doc['app_slug']}")
            publish_skill_tree(doc, skill_out)
            print(f"PASS {STAGE} export: {skill_out}")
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
        check=check_pack,
        apply=validate_apply,
        draw=None,
        check_flags=(
            ("--skill-dir", {"default": None}),
            ("--require-upstream", {"action": "store_true", "default": False}),
        ),
        script=__file__,
    )


if __name__ == "__main__":
    sys.exit(main())
