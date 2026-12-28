"""Render and inspect front-end-agent UX seed funnels, experiences, and VP.R9 rules."""
from dataclasses import dataclass
import functools, json, os, re, sys
from pathlib import Path
from typing import Any, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
for _p in (HERE, CHANGE_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
import vp_ux_walks as VPW  # noqa: E402

EXPERIENCE_SEED_SCHEMA_PATH = os.path.join(SKILL_DIR, "references", "experience-seed.schema.json")
TEST_ID_RE, UI_PAGE_RE = re.compile(r"^[a-z][a-z0-9-]*$"), re.compile(r"^/(?!/)\S*$")
UX_STATES = ("empty", "loading", "populated", "recoverable-error")
DATA_TESTID_CSS_RE = re.compile(r"""\[data-testid\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s\]"']+))\]""")
PLAIN_TESTID_CSS_RE = re.compile(r"""^\s*\[data-testid\s*=\s*(?:"([a-z][a-z0-9-]*)"|'([a-z][a-z0-9-]*)')\]\s*$""")
_ACTIVE_DOS, _SAVE_DOS = frozenset({"click", "type", "select"}), frozenset({"click", "press"})
_PASSIVE_STEP_DOS = frozenset({"setup", "wait", "scroll", "shot", "reload"})
_INTERACTIVE_ROLES = frozenset({
    "button", "link", "menuitem", "tab", "checkbox", "radio", "switch",
    "combobox", "listbox", "option", "textbox", "searchbox", "spinbutton", "slider",
})
_PERSISTED_FIELDS = ("actor", "workspace", "provider", "object", "outcome")
_NON_UI_SURFACES, _SIZES = frozenset({"non_boundary", "cli", "event", "file"}), ("phone", "desktop")


@dataclass(frozen=True)
class UxInspectContext:
    """Immutable context for VP.R9 UX seed inspection."""

    doc: dict[str, Any]
    ui_feats: tuple[dict[str, Any], ...]
    bindings_by_tr: dict[str, dict[str, Any]]
    ic_index: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class _WalkCtx:
    rel: str
    info: dict[str, Any]
    state: str
    exp: dict[str, Any]
    steps: tuple[dict[str, Any], ...]
    id_to_idx: dict[str, int]


def _nonempty_str_list(val):
    return isinstance(val, list) and bool(val) and all(isinstance(x, str) and x.strip() for x in val)
def _extract_css_testids(css):
    return [next(g for g in m.groups() if g is not None) for m in DATA_TESTID_CSS_RE.finditer(css)]
def _plain_testid(css):
    m = PLAIN_TESTID_CSS_RE.match(css) if isinstance(css, str) else None
    return (m.group(1) or m.group(2)) if m else None
def _proof():
    return {"css": "body", "value": "BIND_ON_FIRST_BOOT"}
def _raw_handles(info):
    if info.get("ordered_handles"):
        return list(info["ordered_handles"])
    return ([("ui_test_id", t, l or t) for t, l in (info.get("test_ids") or ())]
            + [("required_label", l, l) for l in (info.get("required_labels") or ())])

def handles_for_page(info, page, ic_index=None):
    """Return ordered (kind, token, label) handles declared on page."""
    raw = _raw_handles(info)
    if ic_index is not None and isinstance(page, str) and page in ic_index["pages"]:
        ph = ic_index["pages"][page]
        scoped = [h for h in raw if (h[0] == "ui_test_id" and h[1] in ph["test_ids"]) or (h[0] == "required_label" and h[1] in ph["required_labels"])]
        if scoped:
            return scoped
    hpages = info.get("handle_pages") or {}
    if hpages and isinstance(page, str):
        scoped = [h for h in raw if not hpages.get((h[0], h[1])) or page in hpages[(h[0], h[1])]]
        if scoped:
            return scoped
    return raw

def _target(handle):
    return {"css": f'[data-testid="{handle[1]}"]', "label": handle[2] or handle[1]} if handle[0] == "ui_test_id" else {"role": "button", "name": handle[1]}
def _read_spec(handle):
    return {"css": f'[data-testid="{handle[1]}"]', "prop": "text"} if handle[0] == "ui_test_id" else {"role": "button", "name": handle[1], "prop": "text"}
def _bindings_map(doc, info=None):
    if isinstance(doc, dict) and isinstance(doc.get("test_bindings"), list):
        return {b["test_row_id"]: b for b in doc["test_bindings"] if isinstance(b, dict) and isinstance(b.get("test_row_id"), str)}
    return dict(info["bindings_by_tr"]) if isinstance(info, dict) and isinstance(info.get("bindings_by_tr"), dict) else {}
def _binding_exercised(binding, page, exercised_ops):
    ex_set, ops = exercised_ops
    surf = binding.get("surface")
    if surf == "ui" and binding.get("ui_page") == page:
        utid, rlbl = binding.get("ui_test_id"), binding.get("required_label")
        return (isinstance(utid, str) and ("ui_test_id", utid) in ex_set) or (isinstance(rlbl, str) and ("required_label", rlbl.strip()) in ex_set)
    return surf == "api" and surf not in _NON_UI_SURFACES and binding.get("operation_id") in ops
def _funnel_stage(info):
    base = {"id": info["slug"], "label": info["title"], "goal": info["summary"], "paths": info["pages"],
            "experiences": [f"{info['slug']}-{st}" for st in UX_STATES], "interface_contract": "contracts/interface-contract.json"}
    return {**base, **{k: info[k] for k in ("use_case_ids", "tr_ids", "story_ids") if info.get(k)}}

def render_app_funnel(doc, ui_feats):
    """Render funnels/<app>-app.json for signed-in workspace review."""
    slug, name = doc["app_slug"], doc["app_name"]
    return {"schema_version": 1, "name": f"{slug}-app", "title": f"{name} signed-in workspace", "status": "proposed",
            "goal": f"Complete and verify each mapped user workflow in {name}.", "surface": "app", "stages": [_funnel_stage(i) for i in ui_feats]}
def render_feature_funnel(doc, info):
    """Render funnels/<app>-<feat>.json single-stage funnel for window-diff.js --app."""
    return {"schema_version": 1, "name": f"{doc['app_slug']}-{info['slug']}", "title": f"{doc['app_name']}: {info['title']}",
            "goal": f"{info['summary'].rstrip('.')}.", "status": "proposed", "surface": "app", "stages": [_funnel_stage(info)]}

def _experience_trace(doc, info, state_and_ic):
    state, ic_index, handles = state_and_ic
    trace, by_tr = {"contract_file": "contracts/interface-contract.json", "state": state}, _bindings_map(doc, info)
    ex = {(k, tok) for k, tok, _ in handles}
    page_ops = VPW.resolve_page_operations(info, info["primary_page"], (ex, set(), by_tr, ic_index))
    ordered_ops = [op for op in (info.get("operation_ids") or ()) if op in page_ops] + sorted(page_ops - set(info.get("operation_ids") or ()))
    is_write, read_ops, _ = VPW.classify_feature_ops({**info, "page_operation_ids": ordered_ops}, ic_index)
    if state != "populated":
        return {**trace, "operation_ids": list(read_ops)} if read_ops else trace
    if not handles:
        return trace
    tr_ids = [t for t in (info.get("tr_ids") or ()) if _binding_exercised(by_tr.get(t) or {}, info["primary_page"], (ex, set(ordered_ops)))]
    ops_out = ordered_ops if is_write else read_ops
    pairs = (("use_case_ids", info.get("use_case_ids")), ("tr_ids", tr_ids), ("story_ids", info.get("story_ids")), ("operation_ids", ops_out))
    return {**trace, **{k: list(v) for k, v in pairs if v}}

def _state_steps(slug, handles, state_and_write):
    state, is_write = state_and_write
    primary = _target(handles[0])
    if state == "empty":
        return [{"id": "s_expect", "do": "expect", "read": "status", "matches": "\\S"}, {"id": "s1", "do": "shot", "window": f"{slug}-empty"}]
    if state == "loading":
        return [{"id": "s1", "do": "click", "on": primary, "window": f"{slug}-loading"}, {"id": "s_expect", "do": "expect", "read": "status", "matches": "\\S"}]
    if state == "populated":
        if not is_write:
            return [{"id": "s_expect", "do": "expect", "read": "outcome", "matches": "\\S"}, {"id": "s1", "do": "shot", "window": f"{slug}-populated"}]
        clicks = [{"id": f"s{i}", "do": "click", "on": _target(h), **({"window": f"{slug}-arrival"} if i == 1 else {})} for i, h in enumerate(handles, 1)]
        return clicks + [{"id": "s_reload", "do": "reload"}, {"id": "s_expect", "do": "expect", "read": "outcome", "matches": "\\S"},
                         {"id": "s_persisted", "do": "shot", "window": f"{slug}-populated"}]
    return [{"id": "s1", "do": "click", "on": primary}, {"id": "s_err_expect", "do": "expect", "read": "status", "matches": "\\S"},
            {"id": "s_retain_expect", "do": "expect", "read": "retained", "matches": "^.+$"}, {"id": "s_retry", "do": "click", "on": primary},
            {"id": "s_recovered_expect", "do": "expect", "read": "outcome", "matches": "\\S"}, {"id": "s_error", "do": "shot", "window": f"{slug}-recoverable-error"}]

def _reads_and_outcomes(handles, state, is_task):
    rspec = _read_spec(handles[0])
    reads = {"status": dict(rspec), "retained": dict(rspec), "outcome": dict(rspec)}
    if is_task:
        reads["persisted_state"] = {"role": "main", "prop": "text"}
    outcomes = ([{"step": "s_reload", "kind": "persisted", "save": f"s{len(handles)}", "fields": {k: _proof() for k in _PERSISTED_FIELDS}}]
                if is_task else [{"step": "s_retry" if state == "recoverable-error" else "s1", "kind": "state", "fields": {"outcome": _proof()}}])
    return reads, outcomes

def _render_experience_with_ic(doc, info, state_and_ic):
    state, ic_index = state_and_ic
    handles = handles_for_page(info, info["primary_page"], ic_index)
    if not handles:
        raise SC.BadInput(f"{info['slug']}: cannot render UX seed experience with zero interactive handles")
    page_ops = VPW.resolve_page_operations(info, info["primary_page"], ({(k, tok) for k, tok, _ in handles}, set(), _bindings_map(doc, info), ic_index))
    is_write, _, _ = VPW.classify_feature_ops({**info, "page_operation_ids": sorted(page_ops)}, ic_index)
    is_task = state == "populated" and is_write
    reads, outcomes = _reads_and_outcomes(handles, state, is_task)
    return {"schema_version": 1, "name": f"{info['slug']}-{state}", "status": "proposed",
            "coverage_type": "task_complete" if is_task else "render_only", **({"allow_submit": True} if is_task else {}),
            "goal": f"{info['summary'].rstrip('.')}.", "path": info["primary_page"], "read": reads,
            "verification": {"first_visit": {"mode": "none", "banner": "none"}, "start": {"actor": _proof(), "workspace": _proof()},
                             "themes": ["dark"], "outcomes": outcomes},
            "trace": _experience_trace(doc, info, (state, ic_index, handles)), "steps": _state_steps(info["slug"], handles, (state, is_write))}

def render_state_experience(doc, info, state):
    """Render one four-state experience JSON fixture for front-end-agent."""
    pair = state if isinstance(state, tuple) and len(state) == 2 else (state, None)
    return _render_experience_with_ic(doc, info, pair)

def _review_matrix_row(info):
    pages, trace = ", ".join(f"`{p}`" for p in info["pages"]), ", ".join(info["use_case_ids"] + info["tr_ids"] + info["story_ids"])
    ops = ", ".join(f"`{o}`" for o in info["operation_ids"]) or "none"
    handles = ", ".join([f"`{t}`" for t, _ in info["test_ids"]] + [f"`{l}`" for l in info["required_labels"]]) or "none"
    return (f"| `{info['slug']}` | {pages} | {trace} | {ops} | {handles} | "
            "`BIND_ON_FIRST_BOOT`: seed empty/populated fixtures, hold response for loading, inject declared error once for recoverable-error |")

def _review_feature_commands(slug, ui_feats):
    exp_cmds = [f'node "$FRONT_END_ROOT/scripts/experience.js" ".claude/skills/verify-{slug}/funnels/{slug}-app.json" --stage "{i["slug"]}" --base "$FIXTURE_ORIGIN" --repo "$REPO" --out "$REPO/.verify/front-end" --sizes phone,desktop --themes dark --storage-state "$FIXTURE_STATE" --expect-path "{i["primary_page"]}" --expect-selector "BIND_ON_FIRST_BOOT"' for i in ui_feats]
    mid_cmds = ['node "$FRONT_END_ROOT/scripts/check-findings.js" --before-ranking "$RUN_DIR"', 'node "$FRONT_END_ROOT/scripts/check-findings.js" "$RUN_DIR/findings.json"',
                f'node "$FRONT_END_ROOT/scripts/map-page.js" "$RUN_DIR" --funnels ".claude/skills/verify-{slug}/funnels" --findings "$RUN_DIR/findings.json" --app',
                'node "$FRONT_END_ROOT/scripts/check-handoff.js" "$RUN_DIR/handoff.json" --app']
    diff_cmds = [f'node "$FRONT_END_ROOT/scripts/window-diff.js" "$BEFORE_RUN" "$AFTER_RUN" --app --expected ".claude/skills/verify-{slug}/funnels/{slug}-{i["slug"]}.json"' for i in ui_feats]
    return exp_cmds + mid_cmds + diff_cmds

def render_signed_in_review_md(doc, ui_feats):
    """Render signed-in-review.md documenting the four-state UX fixture matrix, checklists, and commands."""
    slug, name = doc["app_slug"], doc["app_name"]
    head = [f"# {name} signed-in review fixtures", "",
            f"[Signed-in workspace funnel](funnels/{slug}-app.json) is a proposed map generated from `prd.verification-pack.v1` (`status: {doc['status']}`). Each UI feature carries four state experience files under `experiences/` and a single-stage funnel under `funnels/` bound to `contracts/interface-contract.json` handles.", "",
            "## Four-state fixture matrix", "", "| Feature | Pages | Use cases & TRs | Operations | UI handles | Fixture hook |", "|---|---|---|---|---|---|"]
    tail = ["", "## Run signed-in walks with front-end-agent", "",
            "Export a disposable local Playwright storage-state JSON (`mode 0600`) outside the evidence directory with a top-level `origin`, then replay all four states at 1280 and 375 CSS pixels in dark 2x mode:", "",
            "```sh", *_review_feature_commands(slug, ui_feats), "```", ""]
    return "\n".join(head + [_review_matrix_row(i) for i in ui_feats] + VPW.signed_in_review_checklists() + tail)

def write_ux_seed_files(doc, skill_dir, ui_feats_and_ic):
    """Write funnels, per-feature stage funnels, four-state experiences, and signed-in-review.md."""
    ui_feats, ic_index = ui_feats_and_ic if isinstance(ui_feats_and_ic, tuple) and len(ui_feats_and_ic) == 2 and not isinstance(ui_feats_and_ic[0], dict) else (ui_feats_and_ic, None)
    os.makedirs(os.path.join(skill_dir, "funnels"), exist_ok=True)
    os.makedirs(os.path.join(skill_dir, "experiences"), exist_ok=True)
    SC.write_new(os.path.join(skill_dir, "funnels", f"{doc['app_slug']}-app.json"), json.dumps(render_app_funnel(doc, ui_feats), indent=2) + "\n")
    for info in ui_feats:
        SC.write_new(os.path.join(skill_dir, "funnels", f"{doc['app_slug']}-{info['slug']}.json"), json.dumps(render_feature_funnel(doc, info), indent=2) + "\n")
        for state in UX_STATES:
            SC.write_new(os.path.join(skill_dir, "experiences", f"{info['slug']}-{state}.json"), json.dumps(_render_experience_with_ic(doc, info, (state, ic_index)), indent=2) + "\n")
    SC.write_new(os.path.join(skill_dir, "signed-in-review.md"), render_signed_in_review_md(doc, ui_feats))

@functools.lru_cache(maxsize=4)
def _strict_validator(schema_path):
    with open(schema_path, encoding="utf-8") as fh:
        return SC.load_jsonschema().Draft7Validator(json.load(fh))
def _experience_schema_errors(exp, exp_rel):
    zod_errs, strict = RE.validate_json_schema(exp, EXPERIENCE_SEED_SCHEMA_PATH), _strict_validator(EXPERIENCE_SEED_SCHEMA_PATH)
    strict_errs = [f"/{'/'.join(str(p) for p in e.absolute_path)}: {e.message}" if e.absolute_path else f"/: {e.message}"
                   for e in sorted(strict.iter_errors(exp), key=lambda err: ([str(p) for p in err.absolute_path], err.message))]
    return [f"{exp_rel}: {msg}" for msg in dict.fromkeys(zod_errs + strict_errs)]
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

def _check_funnel_stages(stages, rel_feats, ctx):
    rel, expected_feats = rel_feats
    errors = [f"{rel}: single-stage feature funnel must contain exactly 1 stage, got {len(stages)}"] if len(expected_feats) == 1 and len(stages) != 1 else []
    feats = ctx.doc.get("features") if isinstance(ctx.doc, dict) and isinstance(ctx.doc.get("features"), list) else []
    pack_ok = {"pages": {p for i in ctx.ui_feats for p in i["pages"]}, "tr_ids": {t for i in ctx.ui_feats for t in i["tr_ids"]} | set(ctx.bindings_by_tr),
               "use_case_ids": {u for f in feats if isinstance(f, dict) for u in (f.get("use_case_ids") or ()) if isinstance(u, str)}}
    by_slug, seen = {i["slug"]: i for i in expected_feats}, set()
    for idx, st in enumerate(stages):
        if not isinstance(st, dict) or not isinstance(st.get("id"), str) or not st["id"].strip() or st["id"] in seen:
            errors.append(f"{rel}: stages[{idx}] has missing, invalid, or duplicate id")
            continue
        seen.add(st["id"])
        info, lbl = by_slug.get(st["id"]), f"{rel}: stage '{st['id']}'"
        ok = {"pages": set(info["pages"]), "tr_ids": set(info["tr_ids"]), "use_case_ids": set(info["use_case_ids"])} if info else pack_ok
        errors.extend(_check_id_list(st, "paths", (lbl, ok["pages"], False)) + _check_id_list(st, "tr_ids", (lbl, ok["tr_ids"], info is not None))
                      + _check_id_list(st, "use_case_ids", (lbl, ok["use_case_ids"], False)))
        if info and st.get("experiences") != [f"{info['slug']}-{s}" for s in UX_STATES]:
            errors.append(f"{lbl}: experiences must list all four states")
    return errors + [f"{rel}: missing stage '{i['slug']}'" for i in expected_feats if i["slug"] not in seen]

def _check_funnel_file(skill_dir, rel_feats, ctx):
    rel = rel_feats[0]
    funnel, errors = _read_seed_json(os.path.join(skill_dir, rel), rel)
    if funnel is None:
        return errors
    if funnel.get("schema_version") != 1 or funnel.get("surface") != "app":
        errors.append(f"{rel}: expected schema_version 1 and surface 'app'")
    if ctx.doc.get("status") == "design-seed" and funnel.get("status") != "proposed":
        errors.append(f"{rel}: design-seed funnel must have status 'proposed'")
    stages = funnel.get("stages")
    return errors + (_check_funnel_stages(stages, rel_feats, ctx) if isinstance(stages, list) and stages else [f"{rel}: stages must be a non-empty array"])

def _check_step_target(target, exp_rel, allowed):
    if not isinstance(target, dict):
        return []
    tids_ok, lbls_ok, errors = allowed[0], allowed[1], []
    if isinstance(target.get("css"), str):
        tok = _plain_testid(target["css"])
        if tok is None:
            errors.append(f"{exp_rel}: step target css must be a single plain [data-testid=...] selector, got {target['css']!r}")
        elif tids_ok is not None and tok not in tids_ok:
            errors.append(f"{exp_rel}: invalid or undeclared data-testid '{tok}'")
    role = target.get("role")
    if isinstance(role, str):
        name = target.get("name")
        if role not in _INTERACTIVE_ROLES:
            errors.append(f"{exp_rel}: step target role {role!r} is not an interactive ARIA control role")
        if not isinstance(name, str) or not name.strip() or (lbls_ok is not None and name.strip() not in lbls_ok):
            errors.append(f"{exp_rel}: invalid or undeclared required_label {name!r}")
    return errors

def _check_read_target(target, exp_rel, allowed):
    if not isinstance(target, dict):
        return []
    tids_ok, lbls_ok, errors = allowed[0], allowed[1], []
    for tok in _extract_css_testids(target["css"]) if isinstance(target.get("css"), str) else ():
        if not TEST_ID_RE.match(tok) or (tids_ok is not None and tok not in tids_ok):
            errors.append(f"{exp_rel}: invalid or undeclared data-testid '{tok}'")
    role, name = target.get("role"), target.get("name")
    if isinstance(role, str) and role in _INTERACTIVE_ROLES and name is not None:
        if not isinstance(name, str) or not name.strip() or (lbls_ok is not None and name.strip() not in lbls_ok):
            errors.append(f"{exp_rel}: invalid or undeclared required_label {name!r}")
    return errors

def _check_first_visit_choices(ver, walk):
    fv = ver.get("first_visit") if isinstance(ver.get("first_visit"), dict) else {}
    if fv.get("mode") != "choices":
        return []
    act = next((s for s in walk.steps if not (isinstance(s.get("do"), str) and s.get("do") in {"setup", "wait", "shot", "expect"})), None)
    choice = fv.get("choice") if isinstance(fv.get("choice"), str) else ""
    want_css = fv.get(choice) if choice else None
    on = act.get("on") if isinstance(act, dict) and isinstance(act.get("on"), dict) else {}
    ok = isinstance(act, dict) and act.get("id") == fv.get("step") and act.get("do") == "click" and not act.get("only") and isinstance(want_css, str) and on.get("css") == want_css
    return [] if ok else [f"{walk.rel}: first_visit choices step must be the first customer click matching first_visit[choice]"]

def _check_persisted(out, ver, walk_idx):
    walk, idx = walk_idx
    save_idx = walk.id_to_idx.get(out.get("save") if isinstance(out.get("save"), str) else "", -1)
    fields = out.get("fields") if isinstance(out.get("fields"), dict) else {}
    start = ver.get("start") if isinstance(ver.get("start"), dict) else {}
    if walk.steps[idx].get("do") != "reload":
        return [f"{walk.rel}: persisted outcome '{out.get('step')}' must point to a reload step"]
    save_do = walk.steps[save_idx].get("do") if 0 <= save_idx < len(walk.steps) else None
    if save_idx < 0 or save_idx >= idx or walk.steps[save_idx].get("only") or not (isinstance(save_do, str) and save_do in _SAVE_DOS):
        return [f"{walk.rel}: persisted outcome requires an earlier non-only click or press save step"]
    bad_fields = any(not isinstance(fields.get(k), dict) for k in _PERSISTED_FIELDS) or any(
        not isinstance(start.get(k), dict) or fields[k].get("value") != start[k].get("value") for k in ("actor", "workspace"))
    return [f"{walk.rel}: persisted outcome fields must include all 5 keys and match verification.start"] if bad_fields else []

def _check_verification_outcomes(walk):
    ver = walk.exp.get("verification")
    if not isinstance(ver, dict) or not isinstance(ver.get("outcomes"), list) or not ver["outcomes"]:
        return [f"{walk.rel}: verification.outcomes must be a non-empty array"]
    errors, prev = _check_first_visit_choices(ver, walk), -1
    for out in ver["outcomes"]:
        step_key = out.get("step") if isinstance(out, dict) and isinstance(out.get("step"), str) else ""
        idx = walk.id_to_idx.get(step_key, -1)
        if not isinstance(out, dict) or idx <= prev or walk.steps[idx].get("only") or walk.steps[idx].get("do") == "setup":
            errors.append(f"{walk.rel}: outcome step {out.get('step') if isinstance(out, dict) else out!r} is missing or invalid")
            continue
        prev = idx
        step_do = walk.steps[idx].get("do")
        errors.extend(_check_persisted(out, ver, (walk, idx)) if out.get("kind") == "persisted" else (
            [f"{walk.rel}: navigation outcome '{step_key}' requires a click or press step"]
            if out.get("kind") != "state" and not (isinstance(step_do, str) and step_do in _SAVE_DOS) else []))
    return errors

def _bad_regex(pattern):
    if not isinstance(pattern, str):
        return f"expected regex string, got {type(pattern).__name__}"
    try:
        re.compile(pattern)
        return None
    except re.error as exc:
        return str(exc)

def _retry_order_ok(walk, retry_idx, checks):
    if retry_idx <= 0 or retry_idx >= len(walk.steps):
        return False
    rstep = walk.steps[retry_idx]
    rdo = rstep.get("do")
    if rstep.get("only") or not (isinstance(rdo, str) and rdo in (_ACTIVE_DOS | _SAVE_DOS)):
        return False
    has_initial = any(not s.get("only") and isinstance(s.get("do"), str) and s.get("do") in (_ACTIVE_DOS | _SAVE_DOS) for s in walk.steps[:retry_idx])
    return has_initial and sum(i < retry_idx for i, _ in checks) >= 2 and any(i > retry_idx for i, _ in checks)

def _check_expects(walk):
    read_map = walk.exp.get("read") if isinstance(walk.exp.get("read"), dict) else {}
    ex_steps = [s for s in walk.steps if s.get("do") == "expect"]
    errors = [f"{walk.rel}: expect '{s.get('id')}' read '{s.get('read')}' missing" for s in ex_steps if not isinstance(s.get("read"), str) or s.get("read") not in read_map]
    errors.extend(f"{walk.rel}: expect '{s.get('id')}' invalid regex: {e}" for s in ex_steps if (e := _bad_regex(s.get("matches", ""))))
    ver = walk.exp.get("verification") if isinstance(walk.exp.get("verification"), dict) else {}
    outcomes = ver.get("outcomes") if isinstance(ver.get("outcomes"), list) else []
    last = outcomes[-1] if outcomes and isinstance(outcomes[-1], dict) else {}
    rkey = last.get("save") or last.get("step")
    retry_idx, minimum = (walk.id_to_idx.get(rkey, -1) if isinstance(rkey, str) else -1), (3 if walk.state == "recoverable-error" else 1)
    for size in _SIZES:
        checks = [(i, s) for i, s in enumerate(walk.steps) if s.get("do") == "expect" and s.get("only") in (None, size)]
        distinct = {(s["read"], s["matches"]) for _, s in checks if isinstance(s.get("read"), str) and isinstance(s.get("matches"), str)}
        if len(distinct) < minimum:
            errors.append(f"{walk.rel}: {size} has too few distinct expect assertions (need {minimum})")
        if walk.state == "recoverable-error" and not _retry_order_ok(walk, retry_idx, checks):
            errors.append(f"{walk.rel}: {size} recoverable-error requires initial action, >=2 expects, retry action, and >=1 post-retry expect")
    return errors

def _exercised_handles(steps):
    seq = []
    for st in steps:
        on, do = st.get("on"), st.get("do")
        if st.get("only") or not (isinstance(do, str) and do in _ACTIVE_DOS) or not isinstance(on, dict):
            continue
        if (tok := _plain_testid(on.get("css"))):
            seq.append(("ui_test_id", tok))
        if isinstance(on.get("role"), str) and on["role"] in _INTERACTIVE_ROLES and isinstance(on.get("name"), str) and on["name"].strip():
            seq.append(("required_label", on["name"].strip()))
    return seq

def _read_handles(exp):
    reads, out = (exp.get("read") if isinstance(exp.get("read"), dict) else {}), set()
    for spec in reads.values():
        if not isinstance(spec, dict):
            continue
        out.update(("ui_test_id", t) for t in (_extract_css_testids(spec["css"]) if isinstance(spec.get("css"), str) else ()) if TEST_ID_RE.match(t))
        if isinstance(spec.get("role"), str) and spec["role"] in _INTERACTIVE_ROLES and isinstance(spec.get("name"), str) and spec["name"].strip():
            out.add(("required_label", spec["name"].strip()))
    return out

def _step_declared_ops(steps):
    return {op for st in steps if not st.get("only") and isinstance(st.get("do"), str) and st["do"] not in _PASSIVE_STEP_DOS
            and _nonempty_str_list(st.get("operation_ids")) for op in st["operation_ids"]}

def _valid_render_only_populated(walk, page, ctx):
    r_handles = _read_handles(walk.exp)
    ops = VPW.resolve_page_operations(walk.info, page, (r_handles, set(), ctx.bindings_by_tr, ctx.ic_index))
    _, read_ops, write_ops = VPW.classify_feature_ops({**walk.info, "page_operation_ids": sorted(ops)}, ctx.ic_index)
    if write_ops or not r_handles:
        return False, set(), set()
    trs = {t for t in walk.info["tr_ids"] if _binding_exercised(ctx.bindings_by_tr.get(t) or {}, page, (r_handles, set(read_ops)))}
    return True, trs, set(read_ops)

def _valid_populated_trace(walk, ctx):
    page = walk.exp.get("path")
    if page not in walk.info["pages"]:
        return False, set(), set()
    if walk.exp.get("coverage_type") == "render_only":
        return _valid_render_only_populated(walk, page, ctx)
    page_handles = handles_for_page(walk.info, page, ctx.ic_index)
    page_set = {(k, tok) for k, tok, _ in page_handles}
    raw = (walk.info.get("feature") or {}).get("steps")
    step_req = [(s["handle_kind"], s["handle"].strip()) for s in (raw if isinstance(raw, list) else ())
                if isinstance(s, dict) and s.get("handle_kind") in {"ui_test_id", "required_label"}
                and isinstance(s.get("handle"), str) and s["handle"].strip() and (s["handle_kind"], s["handle"].strip()) in page_set]
    req, exercised = step_req or [(k, tok) for k, tok, _ in page_handles], _exercised_handles(walk.steps)
    it = iter(exercised)
    if not (req and all(item in it for item in req)):
        return False, set(), set()
    ex_set = set(exercised)
    ops = VPW.resolve_page_operations(walk.info, page, (ex_set, _step_declared_ops(walk.steps), ctx.bindings_by_tr, ctx.ic_index))
    return True, {t for t in walk.info["tr_ids"] if _binding_exercised(ctx.bindings_by_tr.get(t) or {}, page, (ex_set, ops))}, ops

def _check_non_populated_or_blocked_trace(trace, walk, ctx):
    if walk.exp.get("coverage_type") == "blocked_by_product_defect":
        allowed = (("tr_ids", set(walk.info["tr_ids"])), ("operation_ids", set(walk.info["operation_ids"])),
                   ("use_case_ids", set(walk.info["use_case_ids"])), ("story_ids", set(walk.info["story_ids"])))
    else:
        _, read_ops, _ = VPW.classify_feature_ops(walk.info, ctx.ic_index)
        allowed = (("tr_ids", set()), ("operation_ids", set(read_ops)), ("use_case_ids", set()), ("story_ids", set()))
    return [e for k, a in allowed if k in trace for e in _check_id_list(trace, k, (f"{walk.rel}: trace", a, False))]

def _check_trace(walk, ctx):
    trace = walk.exp.get("trace")
    if not isinstance(trace, dict) or trace.get("state") != walk.state:
        return [f"{walk.rel}: trace must be an object with state '{walk.state}'"]
    if walk.state != "populated" or walk.exp.get("coverage_type") == "blocked_by_product_defect":
        return _check_non_populated_or_blocked_trace(trace, walk, ctx)
    chain_ran, valid_trs, valid_ops = _valid_populated_trace(walk, ctx)
    allowed = (("tr_ids", valid_trs), ("operation_ids", valid_ops),
               ("use_case_ids", set(walk.info["use_case_ids"]) if chain_ran else set()),
               ("story_ids", set(walk.info["story_ids"]) if chain_ran else set()))
    errors = [e for k, a in allowed if k in trace for e in _check_id_list(trace, k, (f"{walk.rel}: trace", a, False))]
    if not _nonempty_str_list(trace.get("use_case_ids")):
        errors.append(f"{walk.rel}: populated trace must declare non-empty use_case_ids")
    if not _nonempty_str_list(trace.get("tr_ids")):
        errors.append(f"{walk.rel}: populated trace must declare non-empty tr_ids")
    return errors

def _check_step_trace_props(walk, ctx):
    known_ops = ctx.ic_index["operations"] if ctx.ic_index is not None else set(walk.info["operation_ids"])
    known_ucs, errors = set(walk.info["use_case_ids"]), []
    for st in walk.steps:
        lbl = f"{walk.rel}: step '{st.get('id')}'"
        if "operation_ids" in st:
            errors.extend(_check_id_list(st, "operation_ids", (lbl, known_ops, False)))
        if "use_case_ids" in st:
            errors.extend(_check_id_list(st, "use_case_ids", (lbl, known_ucs, False)))
    return errors

def _check_walk_body(walk, ctx):
    ph = ctx.ic_index["pages"].get(walk.exp.get("path")) if ctx.ic_index is not None else None
    allowed = ((ph["test_ids"] if ph is not None else ctx.ic_index["all_test_ids"]) if ctx.ic_index is not None else None,
               (ph["required_labels"] if ph is not None else ctx.ic_index["all_labels"]) if ctx.ic_index is not None else None)
    reads = walk.exp.get("read") if isinstance(walk.exp.get("read"), dict) else {}
    errors = [e for st in walk.steps for e in _check_step_target(st.get("on"), walk.rel, allowed)]
    errors.extend(e for r in reads.values() for e in _check_read_target(r, walk.rel, allowed))
    errors.extend(_check_step_trace_props(walk, ctx) + VPW.check_experience_walk(walk.exp, (walk.rel, walk.info, walk.state), ctx.ic_index))
    cov = walk.exp.get("coverage_type")
    if cov == "blocked_by_product_defect":
        return errors + _check_trace(walk, ctx)
    if walk.state == "populated" and cov != "render_only" and not any(not s.get("only") and isinstance(s.get("do"), str) and s.get("do") in _ACTIVE_DOS for s in walk.steps):
        errors.append(f"{walk.rel}: populated walk must execute at least one non-only click, type, or select step")
    return errors + _check_verification_outcomes(walk) + _check_expects(walk) + _check_trace(walk, ctx)

def _check_one_experience(skill_dir, rel_info_state, ctx):
    rel, info, state = rel_info_state
    exp, errors = _read_seed_json(os.path.join(skill_dir, rel), rel)
    if exp is None:
        return None, errors
    errors.extend(_experience_schema_errors(exp, rel))
    if ctx.doc.get("status") == "design-seed" and exp.get("status") != "proposed":
        errors.append(f"{rel}: design-seed experience must have status 'proposed'")
    if exp.get("name") != f"{info['slug']}-{state}" or exp.get("path") not in info["pages"]:
        errors.append(f"{rel}: name/path mismatch for '{info['slug']}-{state}' on {info['pages']}")
    steps = exp.get("steps")
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        return exp, errors + [f"{rel}: steps must be an array of objects"]
    ids = [s.get("id") for s in steps if isinstance(s.get("id"), str)]
    if len(ids) != len(steps) or len(set(ids)) != len(ids):
        errors.append(f"{rel}: step ids must be unique non-empty strings")
    return exp, errors + _check_walk_body(_WalkCtx(rel, info, state, exp, tuple(steps), {sid: i for i, sid in enumerate(ids)}), ctx)

def check_ux_seed(skill_dir, ctx):
    """Run all VP.R9 checks against emitted funnels, experiences, and signed-in-review.md."""
    if not ctx.ui_feats:
        return []
    slug = ctx.doc["app_slug"]
    errors = _check_funnel_file(skill_dir, (f"funnels/{slug}-app.json", ctx.ui_feats), ctx)
    for info in ctx.ui_feats:
        errors.extend(_check_funnel_file(skill_dir, (f"funnels/{slug}-{info['slug']}.json", (info,)), ctx))
        exps = [_check_one_experience(skill_dir, (f"experiences/{info['slug']}-{st}.json", info, st), ctx) for st in UX_STATES]
        errors.extend(err for _, errs in exps for err in errs)
        goals = [e["goal"] for e, _ in exps if isinstance(e, dict) and isinstance(e.get("goal"), str)]
        if len(goals) == len(UX_STATES) and len(set(goals)) != 1:
            errors.append(f"{info['slug']}: all four state walks must share one identical goal string")
    review_md = Path(skill_dir) / "signed-in-review.md"
    if not review_md.is_file():
        return errors + ["missing signed-in-review.md"]
    rtext = review_md.read_text(encoding="utf-8")
    feat_funnels = tuple(f"funnels/{slug}-{info['slug']}.json" for info in ctx.ui_feats)
    needles = (f"funnels/{slug}-app.json", *feat_funnels, "--stage", "experience.js", "window-diff.js", *VPW.REVIEW_CHECKLIST_NEEDLES)
    return errors + [f"signed-in-review.md missing '{n}'" for n in needles if n not in rtext]
