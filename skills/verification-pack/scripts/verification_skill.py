"""Publish and inspect emitted verify-<app>/ skill trees and UX seed fixtures."""
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import NamedTuple

HERE = os.path.dirname(os.path.abspath(__file__))
CHANGE_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "change", "scripts"))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import stage_contract as SC  # noqa: E402
import vp_ux_seed as VUX  # noqa: E402
import vp_ux_walks as VPW  # noqa: E402

TEST_ID_RE = VUX.TEST_ID_RE
UI_PAGE_RE = VUX.UI_PAGE_RE
REQUIRED_SKILL_H2S = ("Launch", "Doctor", "Drive", "Evidence", "Cleanup", "Helpers")
UX_STATES = VUX.UX_STATES
DATA_TESTID_CSS_RE = VUX.DATA_TESTID_CSS_RE
EXPERIENCE_SEED_SCHEMA_PATH = VUX.EXPERIENCE_SEED_SCHEMA_PATH

render_app_funnel = VUX.render_app_funnel
render_feature_funnel = VUX.render_feature_funnel
render_state_experience = VUX.render_state_experience
render_signed_in_review_md = VUX.render_signed_in_review_md


class InspectionResult(NamedTuple):
    """Findings for VP.R5 (SKILL.md), VP.R6 (features/), and VP.R9 (UX seeds)."""

    r5: list[str]
    r6: list[str]
    r9: list[str]


def _as_list(val):
    return val if isinstance(val, list) else []


def _valid_tid(val):
    return isinstance(val, str) and bool(TEST_ID_RE.match(val))


def _valid_label(val):
    return isinstance(val, str) and bool(val.strip())


def _ordered_unique(items):
    return list(dict.fromkeys(i for i in items if i))


def _bindings_by_tr(doc):
    raw = _as_list(doc.get("test_bindings")) if isinstance(doc, dict) else []
    return {b["test_row_id"]: b for b in raw if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)}


def feature_tr_ids(feat):
    """Return ordered unique test_row_ids referenced across feat.sub_features."""
    return _ordered_unique(
        tid for sf in _as_list(feat.get("sub_features")) if isinstance(sf, dict)
        for tid in _as_list(sf.get("test_row_ids")) if isinstance(tid, str)
    )


def feature_is_ui_page(feat, bindings_by_tr):
    """Return True when feat declares any non-null UI page or references a ui test_binding."""
    if not isinstance(feat, dict):
        return False
    if any(isinstance(ep, dict) and ep.get("page") is not None for ep in _as_list(feat.get("entry_points"))):
        return True
    return any(isinstance(b := bindings_by_tr.get(t), dict) and (b.get("surface") == "ui" or b.get("ui_page") is not None)
               for t in feature_tr_ids(feat))


def feature_has_ui_handle(feat, bindings_by_tr):
    """Return True when feat declares at least one valid ui_test_id or required_label handle."""
    if not isinstance(feat, dict):
        return False
    if any(isinstance(ep, dict) and (_valid_tid(ep.get("ui_test_id")) or _valid_label(ep.get("required_label")))
           for ep in _as_list(feat.get("entry_points"))):
        return True
    if any(isinstance(b := bindings_by_tr.get(t), dict) and b.get("surface") == "ui"
           and (_valid_tid(b.get("ui_test_id")) or _valid_label(b.get("required_label"))) for t in feature_tr_ids(feat)):
        return True
    return any(isinstance(st, dict) and ((st.get("handle_kind") == "ui_test_id" and _valid_tid(st.get("handle")))
                                         or (st.get("handle_kind") == "required_label" and _valid_label(st.get("handle"))))
               for st in _as_list(feat.get("steps")))


def zero_handle_problems(doc):
    """Return D1 refusal errors for every UI-page feature declaring zero interactive handles."""
    if not isinstance(doc, dict):
        return []
    by_tr = _bindings_by_tr(doc)
    return [
        f"{feat.get('id') or f'/features/{idx}'}: UI-page feature declares zero ui_test_id or required_label handles"
        for idx, feat in enumerate(_as_list(doc.get("features")))
        if isinstance(feat, dict) and feature_is_ui_page(feat, by_tr) and not feature_has_ui_handle(feat, by_tr)
    ]


def _touched_apply_targets(records):
    feat_ids, tr_ids = set(), set()
    for rec in records:
        if not isinstance(rec, dict) or rec.get("kind") == "stage_effect":
            continue
        rid = str(rec.get("id", ""))
        if rid.startswith("VP.FT.") and rec.get("action") != "retire":
            feat_ids.add(rid)
        elif rid.startswith("VP.TB."):
            tr_ids.add(rid[len("VP.TB."):])
            body = rec.get("body")
            if isinstance(body, dict) and isinstance(body.get("test_row_id"), str):
                tr_ids.add(body["test_row_id"])
    return feat_ids, tr_ids


def apply_zero_handle_problems(records, manifest_arg):
    """Return D1 zero-handle errors for features directly or indirectly touched by records."""
    overlaid = overlay_apply_doc(records, manifest_arg)
    feat_ids, tr_ids = _touched_apply_targets(records)
    scoped = [
        feat for feat in overlaid["features"]
        if feat.get("id") in feat_ids or bool(tr_ids.intersection(feature_tr_ids(feat)))
    ]
    return zero_handle_problems({"features": scoped, "test_bindings": overlaid["test_bindings"]})


def _load_baseline_pack(manifest_arg):
    mpath = manifest_arg if isinstance(manifest_arg, (str, os.PathLike)) else getattr(manifest_arg, "manifest", None)
    if not isinstance(mpath, (str, os.PathLike)) or not os.path.isfile(mpath):
        return None
    import links as L
    import merge as M
    try:
        docs, _ = M.merge(L.load_manifest(str(mpath)), "verification-pack", None)
        return SC.one_doc(docs, "verification-pack*.json") if docs else None
    except (OSError, ValueError, KeyError, SC.BadInput, L.ChangeError):
        return None


def overlay_apply_doc(records, manifest_arg):
    """Overlay candidate verification-pack change records onto baseline doc (or empty shell)."""
    base = _load_baseline_pack(manifest_arg)
    feats = {f["id"]: dict(f) for f in _as_list((base or {}).get("features")) if isinstance(f, dict) and isinstance(f.get("id"), str)}
    by_tr = _bindings_by_tr(base) if isinstance(base, dict) else {}
    for rec in records:
        if not isinstance(rec, dict) or rec.get("kind") == "stage_effect":
            continue
        rid, act, body = str(rec.get("id", "")), rec.get("action", "add"), rec.get("body")
        if rid.startswith("VP.FT."):
            if act == "retire":
                feats.pop(rid, None)
            elif isinstance(body, dict):
                feats[rid] = {**body, "id": body.get("id") or rid}
        elif rid.startswith("VP.TB."):
            tr_id = rid[len("VP.TB."):]
            if act == "retire":
                by_tr.pop(tr_id, None)
            elif isinstance(body, dict):
                key = body.get("test_row_id") if isinstance(body.get("test_row_id"), str) else tr_id
                by_tr[key] = body
    return {"features": list(feats.values()), "test_bindings": list(by_tr.values())}


def _add_testid(bucket, tid, label):
    if _valid_tid(tid) and tid not in bucket["seen_tids"]:
        bucket["seen_tids"].add(tid)
        bucket["test_ids"].append((tid, label))


def _tag_handle_page(bucket, key, page):
    if isinstance(page, str) and UI_PAGE_RE.match(page):
        bucket["handle_pages"].setdefault(key, set()).add(page)


def _collect_entry_ui(feat, bucket):
    for ep in _as_list(feat.get("entry_points")):
        if not isinstance(ep, dict):
            continue
        page = ep.get("page") if isinstance(ep.get("page"), str) and UI_PAGE_RE.match(ep["page"]) else None
        if page:
            bucket["pages"].append(page)
        if _valid_tid(ep.get("ui_test_id")):
            lbl = ep.get("label") or ep["ui_test_id"]
            _add_testid(bucket, ep["ui_test_id"], lbl)
            bucket["extra_handles"].append(("ui_test_id", ep["ui_test_id"], lbl))
            _tag_handle_page(bucket, ("ui_test_id", ep["ui_test_id"]), page)
        if _valid_label(ep.get("required_label")):
            lbl = ep["required_label"].strip()
            bucket["labels"].append(lbl)
            bucket["extra_handles"].append(("required_label", lbl, lbl))
            _tag_handle_page(bucket, ("required_label", lbl), page)
        if isinstance(ep.get("operation_id"), str) and ep["operation_id"]:
            bucket["op_ids"].append(ep["operation_id"])


def _collect_binding_ui(tr_ids, bindings_by_tr, bucket):
    for tid in tr_ids:
        b = bindings_by_tr.get(tid) or {}
        if b.get("surface") == "ui":
            page = b.get("ui_page") if isinstance(b.get("ui_page"), str) and UI_PAGE_RE.match(b["ui_page"]) else None
            if page:
                bucket["pages"].append(page)
            if _valid_tid(b.get("ui_test_id")):
                _add_testid(bucket, b["ui_test_id"], b["ui_test_id"])
                bucket["extra_handles"].append(("ui_test_id", b["ui_test_id"], b["ui_test_id"]))
                _tag_handle_page(bucket, ("ui_test_id", b["ui_test_id"]), page)
            if _valid_label(b.get("required_label")):
                lbl = b["required_label"].strip()
                bucket["labels"].append(lbl)
                bucket["extra_handles"].append(("required_label", lbl, lbl))
                _tag_handle_page(bucket, ("required_label", lbl), page)
        if isinstance(b.get("operation_id"), str) and b["operation_id"]:
            bucket["op_ids"].append(b["operation_id"])


def _collect_step_ui(feat, bucket):
    for step in _as_list(feat.get("steps")):
        if not isinstance(step, dict):
            continue
        hk, hv = step.get("handle_kind"), step.get("handle")
        if hk == "ui_test_id" and _valid_tid(hv):
            lbl = step.get("label") or hv
            _add_testid(bucket, hv, lbl)
            bucket["step_handles"].append(("ui_test_id", hv, lbl))
        elif hk == "required_label" and _valid_label(hv):
            lbl = hv.strip()
            bucket["labels"].append(lbl)
            bucket["step_handles"].append(("required_label", lbl, lbl))
        elif hk == "operation_id" and isinstance(hv, str) and hv:
            bucket["op_ids"].append(hv)


def _pick_primary_page(pages, info, ic_index):
    for page in pages:
        if VUX.handles_for_page(info, page, ic_index):
            return page
    return pages[0]


def _new_ui_bucket():
    return {"pages": [], "test_ids": [], "op_ids": [], "labels": [], "seen_tids": set(), "step_handles": [], "extra_handles": [], "handle_pages": {}}


def _build_ui_feature(feat, bindings_and_stories, ic_index):
    bindings_by_tr, pack_stories = bindings_and_stories
    tr_ids, bucket = feature_tr_ids(feat), _new_ui_bucket()
    _collect_entry_ui(feat, bucket)
    _collect_binding_ui(tr_ids, bindings_by_tr, bucket)
    _collect_step_ui(feat, bucket)
    pages = _ordered_unique(bucket["pages"])
    if not pages:
        return None
    seen_h = {(k, tok) for k, tok, _ in bucket["step_handles"]}
    ordered = list(bucket["step_handles"]) + [h for h in bucket["extra_handles"] if (h[0], h[1]) not in seen_h and not seen_h.add((h[0], h[1]))]
    ucs = _ordered_unique(u for u in _as_list(feat.get("use_case_ids")) if isinstance(u, str))
    stories = _ordered_unique([s for s in _as_list(feat.get("story_ids")) if isinstance(s, str)] + pack_stories)
    info = {"feature": feat, "slug": feat["slug"], "title": feat["title"], "summary": feat["summary"], "pages": pages, "primary_page": pages[0],
            "test_ids": bucket["test_ids"], "required_labels": _ordered_unique(bucket["labels"]), "ordered_handles": ordered,
            "handle_pages": bucket["handle_pages"], "bindings_by_tr": dict(bindings_by_tr), "operation_ids": _ordered_unique(bucket["op_ids"]),
            "tr_ids": tr_ids, "use_case_ids": ucs, "story_ids": stories}
    info["primary_page"] = _pick_primary_page(pages, info, ic_index)
    return VPW.attach_op_classification(info, ic_index)


def ui_features(doc, ic_index=None):
    """Extract UI-backed feature summaries for front-end-agent funnels and experiences."""
    by_tr = _bindings_by_tr(doc)
    pack_stories = _ordered_unique(s for s in _as_list(doc.get("story_ids")) if isinstance(s, str)) if isinstance(doc, dict) else []
    feats = _as_list(doc.get("features")) if isinstance(doc, dict) else []
    return [built for feat in feats if isinstance(feat, dict) and (built := _build_ui_feature(feat, (by_tr, pack_stories), ic_index)) is not None]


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
    return header + [f"| `{fc['id']}` | `{fc['fmea_id']}` | `{fc['risk_class']}` | {fc['property']} | `{fc['suggested_tool']}` |" for fc in formal]


def _skill_md_ux_and_maintenance(doc):
    lines = []
    if ui_features(doc):
        slug = doc["app_slug"]
        lines.extend([
            "", "## Signed-in UX review", "",
            f"Use [signed-in-review.md](./signed-in-review.md) with `funnels/{slug}-app.json` and the four-state walks under `experiences/` to run `front-end-agent` `product-ux`, `improve-ui`, and `verify-ui`.",
            "Every generated funnel and experience starts as `status: proposed` and carries `use_case_ids`, `tr_ids`, `story_ids`, and `operation_ids` back to `contracts/interface-contract.json`.",
        ])
    return lines + [
        "", "## Maintenance loop", "",
        "Once `status: proven`, run `/maintain-verification-skill` after behavior changes to reconcile source code against `features/*.md`, verify `contracts/interface-contract.json` and `TR-n` bindings, drive every mapped feature live, and replay signed-in UX walks with `experience.js` and `window-diff.js --app`.", "",
    ]


def render_skill_md(doc):
    """Render the top-level SKILL.md for verify-<app>."""
    return "\n".join(_skill_md_header(doc) + _skill_md_runtime(doc) + _skill_md_formal(doc) + _skill_md_ux_and_maintenance(doc))


def render_features_readme(doc):
    """Render features/README.md for verify-<app>."""
    name, harness, slots = doc["app_name"], doc["harness_name"], doc["runtime_slots"]
    lines = [
        f"# {name} verification map", "",
        f"This directory is the maintained verification map for {name} (`status: {doc['status']}`). Read this index before driving the app, then follow the matching feature file.", "",
        "## Baseline preconditions", "",
        f"- Launch command: `{slots['launch_command']}` (ready signal: `{slots['readiness_signal']}`).",
        f"- Doctor check: `{slots['doctor_command']}`.", f"- Evidence directory: `{slots['evidence_dir']}`.", "",
        "## Driving conventions", "",
        f"- Drive every recipe through `{harness}` using plain `data-testid` tokens and routes from `contracts/interface-contract.json`.",
        "- Capture both the user action and the resulting stored state or response.",
        "- Never report a skipped path as verified through another route.", "",
        "## Feature entry contract", "",
        f"Each feature file opens with an H1 title and one summary paragraph, then uses exactly four H2 sections in order: `Sub-features`, `How to get to it (user POV)`, `Driving it with {harness}`, and `Gotchas`.", "",
        "## Features", "",
    ]
    return "\n".join(lines + [f"- [{feat['title']}](./{feat['slug']}.md) — {feat['summary']}" for feat in doc["features"]] + [""])


def _format_entry_point(ep):
    parts = [ep["label"]] + [f"{pfx} `{ep[k]}`" for k, pfx in (
        ("page", "page"), ("ui_test_id", "testid"), ("required_label", "label"), ("operation_id", "operation"), ("command", "command")
    ) if ep.get(k)]
    return f"- {' · '.join(parts)}"


def _format_step(step):
    handle_note = f" Handle `{step['handle_kind']}={step['handle']}`." if step.get("handle_kind") not in (None, "none") and step.get("handle") else ""
    return f"- **{step['label']}.** {step['action']}.{handle_note} Expect: {step['observable_result']}."


def render_feature_md(doc, feat):
    """Render one features/<slug>.md file."""
    harness, gotchas = doc["harness_name"], feat["gotchas"]
    lines = [f"# {feat['title']}", "", feat["summary"], "", "## Sub-features", ""]
    lines.extend(f"- `{sf['id']}`: {sf['description']} ({', '.join(sf['test_row_ids'])}). {sf['verdict']}." for sf in feat["sub_features"])
    lines.extend(["", "## How to get to it (user POV)", ""] + [_format_entry_point(ep) for ep in feat["entry_points"]])
    lines.extend(["", f"## Driving it with {harness}", "", "Preconditions:", ""] + [f"- {p}" for p in feat["preconditions"]] + [""])
    lines.extend([_format_step(st) for st in feat["steps"]] + ["", "## Gotchas", ""])
    lines.extend(
        [f"- {g['text']} (source `{g['cite']['stage']}:{g['cite']['id']}`)." for g in gotchas]
        if gotchas else ["- No design-time gotchas recorded yet; populate during Slice 0 live proof."]
    )
    return "\n".join(lines + [""])


def write_skill_tree(doc, skill_dir, ic_index=None):
    """Write SKILL.md, features/, and optional front-end-agent UX seed files into skill_dir."""
    os.makedirs(os.path.join(skill_dir, "features"), exist_ok=True)
    SC.write_new(os.path.join(skill_dir, "SKILL.md"), render_skill_md(doc))
    SC.write_new(os.path.join(skill_dir, "features", "README.md"), render_features_readme(doc))
    for feat in doc["features"]:
        SC.write_new(os.path.join(skill_dir, "features", f"{feat['slug']}.md"), render_feature_md(doc, feat))
    ui_feats = ui_features(doc, ic_index)
    if ui_feats:
        VUX.write_ux_seed_files(doc, skill_dir, (ui_feats, ic_index))


def publish(pack, destination, ic_index=None):
    """Atomically render the verify-<app>/ skill tree into destination, refusing overwrite."""
    if os.path.exists(destination):
        raise SC.BadInput(f"refusing to overwrite {destination}")
    parent = os.path.dirname(os.path.abspath(destination))
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=".build-") as stage:
        staged = os.path.join(stage, "tree")
        write_skill_tree(pack, staged, ic_index)
        os.replace(staged, destination)


def _h2_headings(md_text):
    return [m.group(1).strip() for m in re.finditer(r"^##\s+(.+?)\s*$", md_text, re.MULTILINE)]


def _check_skill_md(doc, skill_dir):
    skill_md = Path(skill_dir) / "SKILL.md"
    if not skill_md.is_file():
        return [f"missing {skill_md}"]
    text, errors = skill_md.read_text(encoding="utf-8"), []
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
        if _h2_headings(ftext) != expected_h2s:
            errors.append(f"{fname}: H2 headings {_h2_headings(ftext)} != expected {expected_h2s}")
    return errors


def _check_features_dir(doc, skill_dir):
    features_dir = os.path.join(skill_dir, "features")
    readme_path = Path(features_dir) / "README.md"
    if not readme_path.is_file():
        return [f"missing {readme_path}"]
    linked = sorted(set(re.findall(r"\(\./([a-z][a-z0-9-]*\.md)\)", readme_path.read_text(encoding="utf-8"))))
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
    ux_ctx = VUX.UxInspectContext(pack, tuple(ui_features(pack, contract_index)), _bindings_by_tr(pack), contract_index)
    return InspectionResult(_check_skill_md(pack, destination), _check_features_dir(pack, destination), VUX.check_ux_seed(destination, ux_ctx))
