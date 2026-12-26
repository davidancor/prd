"""Publish and inspect emitted verify-<app>/ skill trees and UX seed fixtures."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import NamedTuple

HERE = os.path.dirname(os.path.abspath(__file__))
CHANGE_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import stage_contract as SC  # noqa: E402

TEST_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
REQUIRED_SKILL_H2S = ("Launch", "Doctor", "Drive", "Evidence", "Cleanup", "Helpers")
UX_STATES = ("empty", "loading", "populated", "recoverable-error")
DATA_TESTID_CSS_RE = re.compile(r"""\[data-testid\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s\]"']+))\]""")


class InspectionResult(NamedTuple):
    """Findings for VP.R5 (SKILL.md), VP.R6 (features/), and VP.R9 (UX seeds)."""

    r5: list[str]
    r6: list[str]
    r9: list[str]

def _as_list(val):
    return val if isinstance(val, list) else []

def _nonempty_str_list(val):
    return isinstance(val, list) and bool(val) and all(isinstance(x, str) and x.strip() for x in val)

def _extract_css_testids(css):
    return [next(g for g in m.groups() if g is not None) for m in DATA_TESTID_CSS_RE.finditer(css)]

def _ordered_unique(items):
    seen, out = set(), []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out

def _add_testid(test_ids, seen_tids, item):
    tid, label = item
    if isinstance(tid, str) and tid and tid not in seen_tids:
        seen_tids.add(tid)
        test_ids.append((tid, label))

def _collect_entry_ui(feat, bucket, seen_tids):
    for ep in _as_list(feat.get("entry_points")):
        if not isinstance(ep, dict):
            continue
        page = ep.get("page")
        if isinstance(page, str) and page.startswith("/"):
            bucket["pages"].append(page)
        _add_testid(bucket["test_ids"], seen_tids, (ep.get("ui_test_id"), ep.get("label") or ep.get("ui_test_id")))
        op = ep.get("operation_id")
        if isinstance(op, str) and op:
            bucket["op_ids"].append(op)

def _collect_binding_ui(tr_ids, bindings_by_tr, bucket):
    seen_tids = bucket["seen_tids"]
    for tid in tr_ids:
        binding = bindings_by_tr.get(tid) or {}
        if binding.get("surface") == "ui":
            page = binding.get("ui_page")
            if isinstance(page, str) and page.startswith("/"):
                bucket["pages"].append(page)
            utid = binding.get("ui_test_id")
            _add_testid(bucket["test_ids"], seen_tids, (utid, utid))
        op = binding.get("operation_id")
        if isinstance(op, str) and op:
            bucket["op_ids"].append(op)

def _collect_step_ui(feat, bucket, seen_tids):
    for step in _as_list(feat.get("steps")):
        if not isinstance(step, dict):
            continue
        hk, hv = step.get("handle_kind"), step.get("handle")
        if hk == "ui_test_id":
            _add_testid(bucket["test_ids"], seen_tids, (hv, step.get("label") or hv))
        elif hk == "required_label" and isinstance(hv, str) and hv.strip():
            bucket["labels"].append(hv.strip())
        elif hk == "operation_id" and isinstance(hv, str) and hv:
            bucket["op_ids"].append(hv)

def _build_ui_feature(feat, bindings_by_tr, pack_stories):
    tr_ids = _ordered_unique(
        tid for sf in _as_list(feat.get("sub_features")) if isinstance(sf, dict)
        for tid in _as_list(sf.get("test_row_ids")) if isinstance(tid, str)
    )
    seen_tids = set()
    bucket = {"pages": [], "test_ids": [], "op_ids": [], "labels": [], "seen_tids": seen_tids}
    _collect_entry_ui(feat, bucket, seen_tids)
    _collect_binding_ui(tr_ids, bindings_by_tr, bucket)
    _collect_step_ui(feat, bucket, seen_tids)
    pages = _ordered_unique(bucket["pages"])
    if not pages:
        return None
    uc_ids = _ordered_unique(u for u in _as_list(feat.get("use_case_ids")) if isinstance(u, str))
    story_ids = _ordered_unique([s for s in _as_list(feat.get("story_ids")) if isinstance(s, str)] + pack_stories)
    return {
        "feature": feat, "slug": feat["slug"], "title": feat["title"], "summary": feat["summary"],
        "pages": pages, "primary_page": pages[0], "test_ids": bucket["test_ids"],
        "required_labels": _ordered_unique(bucket["labels"]), "operation_ids": _ordered_unique(bucket["op_ids"]),
        "tr_ids": tr_ids, "use_case_ids": uc_ids, "story_ids": story_ids,
    }


def ui_features(doc):
    """Extract UI-backed feature summaries for front-end-agent funnels and experiences."""
    raw_bindings = _as_list(doc.get("test_bindings")) if isinstance(doc, dict) else []
    bindings_by_tr = {b["test_row_id"]: b for b in raw_bindings if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)}
    pack_stories = _ordered_unique(s for s in _as_list(doc.get("story_ids")) if isinstance(s, str)) if isinstance(doc, dict) else []
    feats = _as_list(doc.get("features")) if isinstance(doc, dict) else []
    return [built for feat in feats if isinstance(feat, dict) and (built := _build_ui_feature(feat, bindings_by_tr, pack_stories)) is not None]


def _skill_md_header(doc):
    slug, name, status = doc["app_slug"], doc["app_name"], doc["status"]
    return [
        "---", f"name: verify-{slug}",
        f'description: "Verify {name} user-facing behavior against its design contract and feature map. Status: {status}."',
        "---", "", f"# Verify {name}", "", f"Status: `{status}`.", "",
        "Read `features/README.md` before driving anything. Every feature recipe binds `contracts/interface-contract.json` wire handles to binary `tests/acceptance/` pass conditions.", "",
        "## First-boot grounding (Slice 0)", "",
        "At design time this skill is a seed (`status: design-seed`). Once the app boots for the first time, replace every `BIND_ON_FIRST_BOOT` slot below with the proven local command, run one mapped feature end to end, confirm evidence survives cleanup, and flip `status: design-seed` to `status: proven`.", "",
    ]

def _skill_md_runtime(doc):
    harness, slots = doc["harness_name"], doc["runtime_slots"]
    helpers = slots.get("helpers") or []
    helper_lines = [f"- `{h}`" for h in helpers] if helpers else ["- `BIND_ON_FIRST_BOOT`: register executable helper scripts once Slice 0 lands."]
    return [
        "## Launch", "", f"- Command: `{slots['launch_command']}`", f"- Readiness signal: `{slots['readiness_signal']}`",
        "- Launch must reach a usable state from an empty data directory, including migrations and seed data.",
        "- Never drive an instance this run did not start.", "",
        "## Doctor", "", f"- Command: `{slots['doctor_command']}`",
        "- Run doctor before the first drive and after any failed drive. Stop on any production host or unexpected port owner.", "",
        "## Drive", "", f"- Harness: `{harness}`",
        "- Drive features using the recipes in `features/README.md` and plain `data-testid` or ARIA handles from `contracts/interface-contract.json`.",
        "- Never rely on CSS selectors, DOM nesting, or internal component names.", "",
        "## Evidence", "", f"- Location: `{slots['evidence_dir']}`",
        "- Pair every user action with the resulting stored state or response body; a final screenshot alone is never sufficient proof.",
        "- Report unreachable paths explicitly with the attempted command and unmet precondition.", "",
        "## Cleanup", "", f"- Command: `{slots['cleanup_command']}`",
        "- Kill only processes started by this run. Cleanup must never delete proof artifacts under the evidence location.", "",
        "## Helpers", "",
    ] + helper_lines

def _skill_md_formal(doc):
    formal = doc.get("formal_verification_candidates") or []
    if not formal:
        return []
    header = [
        "", "## Formal verification candidates", "",
        "Run `create-formal-verification-skill` on these high-risk invariants once real code exists; never model unbuilt code.", "",
        "| Candidate | FMEA | Risk class | Property | Suggested tool |", "|---|---|---|---|---|",
    ]
    rows = [f"| `{fc['id']}` | `{fc['fmea_id']}` | `{fc['risk_class']}` | {fc['property']} | `{fc['suggested_tool']}` |" for fc in formal]
    return header + rows

def _skill_md_ux_and_maintenance(doc):
    lines = []
    if ui_features(doc):
        slug = doc["app_slug"]
        lines.extend([
            "", "## Signed-in UX review", "",
            f"Use [signed-in-review.md](./signed-in-review.md) with `funnels/{slug}-app.json` and the four-state walks under `experiences/` to run `front-end-agent` `product-ux`, `improve-ui`, and `verify-ui`.",
            "Every generated funnel and experience starts as `status: proposed` and carries `use_case_ids`, `tr_ids`, `story_ids`, and `operation_ids` back to `contracts/interface-contract.json`.",
        ])
    lines.extend([
        "", "## Maintenance loop", "",
        "Once `status: proven`, run `/maintain-verification-skill` after behavior changes to reconcile source code against `features/*.md`, verify `contracts/interface-contract.json` and `TR-n` bindings, drive every mapped feature live, and replay signed-in UX walks with `experience.js` and `window-diff.js --app`.",
        "",
    ])
    return lines


def render_skill_md(doc):
    """Render the top-level SKILL.md for verify-<app>."""
    lines = _skill_md_header(doc) + _skill_md_runtime(doc) + _skill_md_formal(doc) + _skill_md_ux_and_maintenance(doc)
    return "\n".join(lines)


def render_features_readme(doc):
    """Render features/README.md for verify-<app>."""
    name, harness, slots = doc["app_name"], doc["harness_name"], doc["runtime_slots"]
    lines = [
        f"# {name} verification map", "",
        f"This directory is the maintained verification map for {name} (`status: {doc['status']}`). Read this index before driving the app, then follow the matching feature file.", "",
        "## Baseline preconditions", "",
        f"- Launch command: `{slots['launch_command']}` (ready signal: `{slots['readiness_signal']}`).",
        f"- Doctor check: `{slots['doctor_command']}`.",
        f"- Evidence directory: `{slots['evidence_dir']}`.", "",
        "## Driving conventions", "",
        f"- Drive every recipe through `{harness}` using plain `data-testid` tokens and routes from `contracts/interface-contract.json`.",
        "- Capture both the user action and the resulting stored state or response.",
        "- Never report a skipped path as verified through another route.", "",
        "## Feature entry contract", "",
        f"Each feature file opens with an H1 title and one summary paragraph, then uses exactly four H2 sections in order: `Sub-features`, `How to get to it (user POV)`, `Driving it with {harness}`, and `Gotchas`.", "",
        "## Features", "",
    ]
    lines.extend(f"- [{feat['title']}](./{feat['slug']}.md) — {feat['summary']}" for feat in doc["features"])
    lines.append("")
    return "\n".join(lines)


def _format_entry_point(ep):
    parts = [ep["label"]]
    for key, prefix in (("page", "page"), ("ui_test_id", "testid"), ("operation_id", "operation"), ("command", "command")):
        if ep.get(key):
            parts.append(f"{prefix} `{ep[key]}`")
    return f"- {' · '.join(parts)}"


def _format_step(step):
    handle_note = ""
    if step.get("handle_kind") and step["handle_kind"] != "none" and step.get("handle"):
        handle_note = f" Handle `{step['handle_kind']}={step['handle']}`."
    return f"- **{step['label']}.** {step['action']}.{handle_note} Expect: {step['observable_result']}."


def render_feature_md(doc, feat):
    """Render one features/<slug>.md file."""
    harness = doc["harness_name"]
    lines = [f"# {feat['title']}", "", feat["summary"], "", "## Sub-features", ""]
    lines.extend(
        f"- `{sf['id']}`: {sf['description']} ({', '.join(sf['test_row_ids'])}). {sf['verdict']}."
        for sf in feat["sub_features"]
    )
    lines.extend(["", "## How to get to it (user POV)", ""])
    lines.extend(_format_entry_point(ep) for ep in feat["entry_points"])
    lines.extend(["", f"## Driving it with {harness}", "", "Preconditions:", ""])
    lines.extend(f"- {pre}" for pre in feat["preconditions"])
    lines.append("")
    lines.extend(_format_step(st) for st in feat["steps"])
    lines.extend(["", "## Gotchas", ""])
    gotchas = feat["gotchas"]
    lines.extend(
        [f"- {g['text']} (source `{g['cite']['stage']}:{g['cite']['id']}`)." for g in gotchas]
        if gotchas else ["- No design-time gotchas recorded yet; populate during Slice 0 live proof."]
    )
    lines.append("")
    return "\n".join(lines)


def _funnel_stage(info):
    stage = {
        "id": info["slug"], "label": info["title"], "goal": info["summary"], "paths": info["pages"],
        "experiences": [f"{info['slug']}-{st}" for st in UX_STATES], "interface_contract": "contracts/interface-contract.json",
    }
    for key in ("use_case_ids", "tr_ids", "story_ids"):
        if info.get(key):
            stage[key] = info[key]
    return stage

def render_app_funnel(doc, ui_feats):
    """Render funnels/<app>-app.json for signed-in workspace review."""
    slug, name = doc["app_slug"], doc["app_name"]
    return {
        "schema_version": 1, "name": f"{slug}-app", "title": f"{name} signed-in workspace",
        "goal": f"Complete and verify each mapped user workflow in {name}.",
        "status": "proposed", "surface": "app", "stages": [_funnel_stage(info) for info in ui_feats],
    }

def _experience_trace(info, state):
    trace = {"contract_file": "contracts/interface-contract.json", "state": state}
    for key in ("use_case_ids", "tr_ids", "story_ids", "operation_ids"):
        if info.get(key):
            trace[key] = info[key]
    return trace

def _experience_steps(slug, tids, state):
    if state == "empty":
        return [{"id": "s1", "do": "shot", "window": f"{slug}-empty"}]
    if state == "loading":
        if tids:
            tok, lbl = tids[0]
            return [{"id": "s1", "do": "click", "on": {"css": f'[data-testid="{tok}"]', "label": lbl}, "window": f"{slug}-loading"}]
        return [{"id": "s1", "do": "shot", "window": f"{slug}-loading"}]
    if state == "populated":
        steps = [
            {"id": f"s{i}", "do": "click", "on": {"css": f'[data-testid="{tok}"]', "label": lbl},
             **({"window": f"{slug}-arrival"} if i == 1 else {})}
            for i, (tok, lbl) in enumerate(tids, start=1)
        ]
        return steps + [{"id": "s_reload", "do": "reload"}, {"id": "s_persisted", "do": "shot", "window": f"{slug}-populated"}]
    steps = [{"id": "s1", "do": "click", "on": {"css": f'[data-testid="{tids[0][0]}"]', "label": tids[0][1]}}] if tids else []
    return steps + [{"id": "s_error", "do": "shot", "window": f"{slug}-recoverable-error"}]

def render_state_experience(doc, info, state):
    """Render one four-state experience JSON fixture for front-end-agent."""
    _ = doc
    slug, summary = info["slug"], info["summary"].rstrip(".")
    goals = {
        "empty": f"See the empty state and next action when no item exists yet for: {summary}.",
        "loading": f"See pending feedback and duplicate-submit protection while work is in flight for: {summary}.",
        "populated": f"Complete the workflow on a seeded record and confirm the saved result survives reload for: {summary}.",
        "recoverable-error": f"See a clear refusal, retain entered input, and recover on retry after a single failure for: {summary}.",
    }
    return {
        "schema_version": 1, "name": f"{slug}-{state}", "status": "proposed", "goal": goals[state],
        "path": info["primary_page"], "trace": _experience_trace(info, state), "steps": _experience_steps(slug, info["test_ids"], state),
    }

def _review_matrix_row(info):
    pages = ", ".join(f"`{p}`" for p in info["pages"])
    trace = ", ".join(info["use_case_ids"] + info["tr_ids"] + info["story_ids"])
    ops = ", ".join(f"`{o}`" for o in info["operation_ids"]) or "none"
    tids = ", ".join(f"`{t}`" for t, _ in info["test_ids"]) or "none"
    return (
        f"| `{info['slug']}` | {pages} | {trace} | {ops} | {tids} | "
        "`BIND_ON_FIRST_BOOT`: seed empty/populated fixtures, hold response for loading, inject declared error once for recoverable-error |"
    )

def _review_commands(slug, primary_page):
    return [
        "", "## Run signed-in walks with front-end-agent", "",
        "Export a disposable local Playwright storage-state JSON (`mode 0600`) outside the evidence directory with a top-level `origin`, then replay all four states at 1280 and 375 CSS pixels in dark 2x mode:", "",
        "```sh",
        f'node "$FRONT_END_ROOT/scripts/experience.js" ".claude/skills/verify-{slug}/funnels/{slug}-app.json" --base "$FIXTURE_ORIGIN" --repo "$REPO" --out "$REPO/.verify/front-end" --sizes phone,desktop --themes dark --storage-state "$FIXTURE_STATE" --expect-path "{primary_page}" --expect-selector "BIND_ON_FIRST_BOOT"',
        'node "$FRONT_END_ROOT/scripts/check-findings.js" --before-ranking "$RUN_DIR"',
        'node "$FRONT_END_ROOT/scripts/check-findings.js" "$RUN_DIR/findings.json"',
        f'node "$FRONT_END_ROOT/scripts/map-page.js" "$RUN_DIR" --funnels ".claude/skills/verify-{slug}/funnels" --findings "$RUN_DIR/findings.json" --app',
        'node "$FRONT_END_ROOT/scripts/check-handoff.js" "$RUN_DIR/handoff.json" --app',
        f'node "$FRONT_END_ROOT/scripts/window-diff.js" "$BEFORE_RUN" "$AFTER_RUN" --app --expected ".claude/skills/verify-{slug}/experiences"',
        "```", "",
    ]

def render_signed_in_review_md(doc, ui_feats):
    """Render signed-in-review.md documenting the four-state UX fixture matrix and commands."""
    slug, name = doc["app_slug"], doc["app_name"]
    lines = [
        f"# {name} signed-in review fixtures", "",
        f"[Signed-in workspace funnel](funnels/{slug}-app.json) is a proposed map generated from `prd.verification-pack.v1` (`status: {doc['status']}`). Each UI feature carries four state experience files under `experiences/` bound to `contracts/interface-contract.json` handles.", "",
        "## Four-state fixture matrix", "",
        "| Feature | Pages | Use cases & TRs | Operations | Test IDs | Fixture hook |", "|---|---|---|---|---|---|",
    ]
    lines.extend(_review_matrix_row(info) for info in ui_feats)
    lines.extend(_review_commands(slug, ui_feats[0]["primary_page"]))
    return "\n".join(lines)

def _write_ux_seed_files(doc, skill_dir, ui_feats):
    os.makedirs(os.path.join(skill_dir, "funnels"), exist_ok=True)
    os.makedirs(os.path.join(skill_dir, "experiences"), exist_ok=True)
    funnel_path = os.path.join(skill_dir, "funnels", f"{doc['app_slug']}-app.json")
    SC.write_new(funnel_path, json.dumps(render_app_funnel(doc, ui_feats), indent=2) + "\n")
    for info in ui_feats:
        for state in UX_STATES:
            exp_path = os.path.join(skill_dir, "experiences", f"{info['slug']}-{state}.json")
            SC.write_new(exp_path, json.dumps(render_state_experience(doc, info, state), indent=2) + "\n")
    SC.write_new(os.path.join(skill_dir, "signed-in-review.md"), render_signed_in_review_md(doc, ui_feats))


def write_skill_tree(doc, skill_dir):
    """Write SKILL.md, features/, and optional front-end-agent UX seed files into skill_dir."""
    os.makedirs(os.path.join(skill_dir, "features"), exist_ok=True)
    SC.write_new(os.path.join(skill_dir, "SKILL.md"), render_skill_md(doc))
    SC.write_new(os.path.join(skill_dir, "features", "README.md"), render_features_readme(doc))
    for feat in doc["features"]:
        SC.write_new(os.path.join(skill_dir, "features", f"{feat['slug']}.md"), render_feature_md(doc, feat))
    ui_feats = ui_features(doc)
    if ui_feats:
        _write_ux_seed_files(doc, skill_dir, ui_feats)


def publish(pack, destination):
    """Atomically render the verify-<app>/ skill tree into destination, refusing overwrite."""
    if os.path.exists(destination):
        raise SC.BadInput(f"refusing to overwrite {destination}")
    parent = os.path.dirname(os.path.abspath(destination))
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=".build-") as stage:
        staged = os.path.join(stage, "tree")
        write_skill_tree(pack, staged)
        os.replace(staged, destination)


def _h2_headings(md_text):
    return [m.group(1).strip() for m in re.finditer(r"^##\s+(.+?)\s*$", md_text, re.MULTILINE)]

def _read_seed_json(path, rel):
    if not os.path.isfile(path):
        return None, [f"missing {rel}"]
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except ValueError as exc:
        return None, [f"{rel}: invalid JSON: {exc}"]
    return (data, []) if isinstance(data, dict) else (None, [f"{rel}: expected JSON object"])

def _check_id_list(obj, key, spec):
    label, allowed, exact = spec
    val = obj.get(key)
    if not _nonempty_str_list(val):
        return [f"{label}: {key} must be a non-empty string array"]
    if exact:
        return [f"{label}: {key} mismatch"] if sorted(val) != sorted(allowed) else []
    bad = [item for item in val if item not in allowed]
    return [f"{label}: undeclared {key} {bad}"] if bad else []

def _pack_allowed(doc, ui_feats):
    bindings = _as_list(doc.get("test_bindings")) if isinstance(doc, dict) else []
    feats = _as_list(doc.get("features")) if isinstance(doc, dict) else []
    return {
        "pages": {p for i in ui_feats for p in i["pages"]},
        "tr_ids": {t for i in ui_feats for t in i["tr_ids"]} | {
            b["test_row_id"] for b in bindings if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)
        },
        "use_case_ids": {
            u for f in feats if isinstance(f, dict) for u in _as_list(f.get("use_case_ids")) if isinstance(u, str)
        },
    }

def _stage_allowed(info, pack_allowed):
    if info is None:
        return pack_allowed
    return {"pages": set(info["pages"]), "tr_ids": set(info["tr_ids"]), "use_case_ids": set(info["use_case_ids"])}

def _check_one_stage(st, label, ctx):
    allowed, info = ctx
    errors = (
        _check_id_list(st, "paths", (label, allowed["pages"], False))
        + _check_id_list(st, "tr_ids", (label, allowed["tr_ids"], info is not None))
        + _check_id_list(st, "use_case_ids", (label, allowed["use_case_ids"], False))
    )
    if info is not None:
        expected_exps = [f"{info['slug']}-{s}" for s in UX_STATES]
        if st.get("experiences") != expected_exps:
            errors.append(f"{label}: experiences must list all four states {expected_exps}")
    return errors

def _check_stage_entry(idx, st, ctx):
    funnel_rel, by_slug, pack_allowed, seen = ctx
    if not isinstance(st, dict):
        return [f"{funnel_rel}: stages[{idx}] must be an object"]
    sid = st.get("id")
    label = f"{funnel_rel}: stage '{sid}'" if isinstance(sid, str) and sid else f"{funnel_rel}: stages[{idx}]"
    errors = []
    if not isinstance(sid, str) or not sid.strip():
        errors.append(f"{label}: id must be a non-empty string")
    elif sid in seen:
        errors.append(f"{label}: duplicate stage id")
    else:
        seen.add(sid)
    info = by_slug.get(sid) if isinstance(sid, str) else None
    return errors + _check_one_stage(st, label, (_stage_allowed(info, pack_allowed), info))

def _check_funnel_stages(funnel, ui_feats, pack_ctx):
    funnel_rel, pack_allowed = pack_ctx
    stages = funnel.get("stages")
    if not isinstance(stages, list) or not stages:
        return [f"{funnel_rel}: stages must be a non-empty array"]
    by_slug, seen, errors = {i["slug"]: i for i in ui_feats}, set(), []
    for idx, st in enumerate(stages):
        errors.extend(_check_stage_entry(idx, st, (funnel_rel, by_slug, pack_allowed, seen)))
    errors.extend(f"{funnel_rel}: missing stage '{i['slug']}'" for i in ui_feats if i["slug"] not in seen)
    return errors

def _check_funnel_seed(doc, ui_feats, skill_dir):
    funnel_rel = f"funnels/{doc['app_slug']}-app.json"
    funnel, errors = _read_seed_json(os.path.join(skill_dir, funnel_rel), funnel_rel)
    if funnel is None:
        return errors
    if funnel.get("schema_version") != 1 or funnel.get("surface") != "app":
        errors.append(f"{funnel_rel}: expected schema_version 1 and surface 'app'")
    if doc.get("status") == "design-seed" and funnel.get("status") != "proposed":
        errors.append(f"{funnel_rel}: design-seed funnel must have status 'proposed'")
    return errors + _check_funnel_stages(funnel, ui_feats, (funnel_rel, _pack_allowed(doc, ui_feats)))

def _check_exp_steps(exp, exp_rel, ic_index):
    steps = exp.get("steps")
    if not isinstance(steps, list):
        return [f"{exp_rel}: steps must be an array"]
    errors = []
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"{exp_rel}: steps[{idx}] must be an object")
            continue
        on = step.get("on")
        css = on.get("css") if isinstance(on, dict) else None
        if not isinstance(css, str):
            continue
        for tok in _extract_css_testids(css):
            if not TEST_ID_RE.match(tok):
                errors.append(f"{exp_rel}: invalid data-testid token '{tok}'")
            elif ic_index is not None and tok not in ic_index["all_test_ids"]:
                errors.append(f"{exp_rel}: data-testid '{tok}' not declared in upstream interface-contract")
    return errors

def _check_one_experience(exp_path, spec, ic_index):
    exp_rel, status, info, state = spec
    exp, errors = _read_seed_json(exp_path, exp_rel)
    if exp is None:
        return errors
    if status == "design-seed" and exp.get("status") != "proposed":
        errors.append(f"{exp_rel}: design-seed experience must have status 'proposed'")
    if exp.get("path") not in info["pages"]:
        errors.append(f"{exp_rel}: path {exp.get('path')!r} not in declared UI pages {info['pages']}")
    trace = exp.get("trace")
    if not isinstance(trace, dict):
        errors.append(f"{exp_rel}: trace must be an object")
    else:
        if trace.get("state") != state:
            errors.append(f"{exp_rel}: trace.state must equal '{state}'")
        errors.extend(_check_id_list(trace, "tr_ids", (f"{exp_rel}: trace", set(info["tr_ids"]), False)))
        errors.extend(_check_id_list(trace, "use_case_ids", (f"{exp_rel}: trace", set(info["use_case_ids"]), False)))
    return errors + _check_exp_steps(exp, exp_rel, ic_index)

def _check_review_md(skill_dir, funnel_rel):
    review_md = Path(skill_dir) / "signed-in-review.md"
    if not review_md.is_file():
        return ["missing signed-in-review.md"]
    rtext = review_md.read_text(encoding="utf-8")
    return [f"signed-in-review.md missing '{n}'" for n in (funnel_rel, "experience.js", "window-diff.js") if n not in rtext]

def _check_ux_seed(doc, skill_dir, ic_index=None):
    ui_feats = ui_features(doc)
    if not ui_feats:
        return []
    funnel_rel = f"funnels/{doc['app_slug']}-app.json"
    errors = _check_funnel_seed(doc, ui_feats, skill_dir)
    for info in ui_feats:
        for state in UX_STATES:
            exp_rel = f"experiences/{info['slug']}-{state}.json"
            errors.extend(_check_one_experience(os.path.join(skill_dir, exp_rel), (exp_rel, doc.get("status"), info, state), ic_index))
    return errors + _check_review_md(skill_dir, funnel_rel)


def _check_skill_md(doc, skill_dir):
    skill_md = Path(skill_dir) / "SKILL.md"
    if not skill_md.is_file():
        return [f"missing {skill_md}"]
    text = skill_md.read_text(encoding="utf-8")
    errors = []
    expected_name = f"name: verify-{doc['app_slug']}"
    if not text.startswith("---\n") or expected_name not in text.split("---", 2)[1]:
        errors.append(f"SKILL.md missing YAML frontmatter with '{expected_name}'")
    if "status: design-seed" not in text and "Status: `design-seed`" not in text:
        errors.append("SKILL.md missing design-seed status marker")
    h2s = _h2_headings(text)
    errors.extend(f"SKILL.md missing H2 section '## {req}'" for req in REQUIRED_SKILL_H2S if req not in h2s)
    if "maintain-verification-skill" not in text:
        errors.append("SKILL.md missing maintain-verification-skill upkeep reference")
    slots = doc.get("runtime_slots") or {}
    if any(v == "BIND_ON_FIRST_BOOT" for v in slots.values() if isinstance(v, str)) and "BIND_ON_FIRST_BOOT" not in text:
        errors.append("SKILL.md omitted BIND_ON_FIRST_BOOT marker for unbound runtime slot")
    return errors


def _check_feature_files(doc, features_dir, actual):
    expected_h2s = ["Sub-features", "How to get to it (user POV)", f"Driving it with {doc.get('harness_name', '')}", "Gotchas"]
    errors = []
    for fname in actual:
        ftext = (Path(features_dir) / fname).read_text(encoding="utf-8")
        if not re.match(r"^#\s+\S", ftext):
            errors.append(f"{fname}: missing H1 title")
        fh2s = _h2_headings(ftext)
        if fh2s != expected_h2s:
            errors.append(f"{fname}: H2 headings {fh2s} != expected {expected_h2s}")
    return errors

def _check_features_dir(doc, skill_dir):
    features_dir = os.path.join(skill_dir, "features")
    readme_path = Path(features_dir) / "README.md"
    if not readme_path.is_file():
        return [f"missing {readme_path}"]
    readme_text = readme_path.read_text(encoding="utf-8")
    linked = sorted(set(re.findall(r"\(\./([a-z][a-z0-9-]*\.md)\)", readme_text)))
    actual = sorted(f for f in os.listdir(features_dir) if f.endswith(".md") and f != "README.md")
    expected = sorted(f"{f['slug']}.md" for f in _as_list(doc.get("features")) if isinstance(f, dict) and isinstance(f.get("slug"), str))
    errors = []
    if linked != actual:
        errors.append(f"features/README.md links {linked} != files on disk {actual}")
    if actual != expected:
        errors.append(f"features/ files {actual} != pack features {expected}")
    return errors + _check_feature_files(doc, features_dir, actual)


def inspect(pack, destination, contract_index=None):
    """Inspect emitted verify-<app>/ skill files and return VP.R5, VP.R6, and VP.R9 errors."""
    return InspectionResult(
        r5=_check_skill_md(pack, destination),
        r6=_check_features_dir(pack, destination),
        r9=_check_ux_seed(pack, destination, ic_index=contract_index),
    )
