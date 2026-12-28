"""Exercised UX walk classification, contract discovery, checklists, and VP.R9 write-walk checks."""
import fnmatch
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import vp_upstream as VPU  # noqa: E402

COVERAGE_TYPES = frozenset({"task_complete", "render_only", "blocked_by_product_defect"})
MUTATING_STEP_KINDS = frozenset({"click", "type", "select"})
_SIZES = ("phone", "desktop")
REVIEW_CHECKLIST_NEEDLES = (
    "## Mixed-state fixture checklist",
    "## Cross-surface invariants and 3-second TTI",
    "<= 3000 ms",
)

MIXED_STATE_CHECKLIST = (
    "", "## Mixed-state fixture checklist", "",
    "Seed realistic mixed-state loopback fixtures before running signed-in walks so populated screens cover conflicting real-world records:", "",
    "- Competing channels or concurrent records active in the same workspace.",
    "- Waiting drafts alongside create-new attempts on the same surface.",
    "- Blocked loops showing why progression stopped and how to unblock.",
    "- Expired approvals requiring re-approval or re-submission.",
    "- Refused runs with visible refusal reasons and a retry or edit path.",
    "- Past-due items and overdue schedules rendered alongside current work.",
)

CROSS_SURFACE_TTI_CHECKLIST = (
    "", "## Cross-surface invariants and 3-second TTI", "",
    "Verify these signed-in invariants across every walked route and its linked secondary views:", "",
    "- Matching counts across summary cards, badges, tables, and detail views.",
    "- Connected-account availability agrees across settings, pickers, and action forms.",
    "- Every in-page link and primary action reaches a valid destination with zero dead ends.",
    "- 1-to-1 entity naming across lists, detail views, drawers, and confirmation dialogs.",
    "- Clean outbound metadata with zero cross-tenant hygiene leaks.",
    "- Every `Blocked`, `Held`, `Refused`, and `Error` state displays a clear reason and an actionable recovery control.",
    "- Route time-to-interactive (TTI) completes within 3 seconds (`<= 3000 ms`; explicit `-loading` state walks are exempt).",
)


def _resolve_ic_path(src_path, doc):
    base_dir = src_path if os.path.isdir(src_path) else os.path.dirname(os.path.abspath(src_path))
    upstreams = doc.get("upstreams") if isinstance(doc, dict) else None
    if isinstance(upstreams, dict) and isinstance(upstreams.get("interface-contract"), str):
        raw = upstreams["interface-contract"]
        cand = raw if os.path.isabs(raw) else os.path.normpath(os.path.join(base_dir, raw))
        if os.path.exists(cand):
            return cand
    exact = os.path.join(base_dir, "interface-contract.json")
    if os.path.isfile(exact):
        return exact
    if not os.path.isdir(base_dir):
        return None
    matches = sorted(
        os.path.join(base_dir, name) for name in os.listdir(base_dir)
        if fnmatch.fnmatch(name, "interface-contract*.json") and os.path.isfile(os.path.join(base_dir, name))
    )
    return matches[0] if len(matches) == 1 else None


def discover_interface_contract(src_path, doc=None):
    """Load and index a sibling or declared upstream interface-contract JSON when present."""
    if not src_path:
        return None
    ic_path = _resolve_ic_path(src_path, doc)
    if ic_path is None:
        return None
    if os.path.isdir(ic_path):
        store = VPU.RE.UpstreamStore({"interface-contract": ic_path})
        ic_doc = store.one_doc("interface-contract", "interface-contract*.json")
        return VPU.index_interface_contract(ic_doc)
    try:
        with open(ic_path, encoding="utf-8") as fh:
            ic_doc = json.load(fh)
    except (OSError, ValueError):
        return None
    return VPU.index_interface_contract(ic_doc) if isinstance(ic_doc, dict) else None


def classify_feature_ops(info, ic_index=None):
    """Return (is_write, read_ops, write_ops) for one UI feature summary."""
    raw_ops = info.get("page_operation_ids") if info.get("page_operation_ids") is not None else info.get("operation_ids")
    ops = [op for op in (raw_ops or ()) if isinstance(op, str) and op]
    if ic_index is not None:
        writes = ic_index.get("write_operations") or frozenset()
        w_ops = [op for op in ops if op in writes]
        r_ops = [op for op in ops if op not in writes]
        return bool(w_ops), r_ops, w_ops
    if info.get("write_operation_ids") is not None:
        w_ops = list(info["write_operation_ids"])
        r_ops = list(info.get("read_operation_ids") or ())
        return bool(w_ops), r_ops, w_ops
    return True if not ops else True, [], ops


def attach_op_classification(info, ic_index=None):
    """Attach contract-derived write_operation_ids and read_operation_ids onto info."""
    if ic_index is None:
        return info
    _, read_ops, write_ops = classify_feature_ops(info, ic_index)
    info["write_operation_ids"] = write_ops
    info["read_operation_ids"] = read_ops
    return info


def page_hook_ops(ic_index, page, handles):
    """Return contract IDs linked to handles on page in ic_index."""
    if ic_index is None:
        return set()
    by_page = ic_index.get("page_hook_contracts") or {}
    scoped = by_page.get(page if isinstance(page, str) else "") or {}
    unscoped = by_page.get("") or {}
    out = set()
    for item in handles:
        out.update(scoped.get(item, ()))
        out.update(unscoped.get(item, ()))
    return out


def _other_page_only_ops(ic_index, page):
    if ic_index is None:
        return set()
    by_page = ic_index.get("page_hook_contracts") or {}
    here = {op for ops in (by_page.get(page) or {}).values() for op in ops}
    elsewhere = {op for p, mp in by_page.items() if p and p != page for ops in mp.values() for op in ops}
    return elsewhere - here


def _entry_point_ops_for_page(feat, page, handles):
    ops = set()
    for ep in (feat.get("entry_points") if isinstance(feat, dict) else None) or ():
        if not isinstance(ep, dict) or ep.get("page") not in (None, page):
            continue
        op_id = ep.get("operation_id")
        if not isinstance(op_id, str) or not op_id:
            continue
        tid, lbl = ep.get("ui_test_id"), ep.get("required_label")
        has_h = (isinstance(tid, str) and bool(tid)) or (isinstance(lbl, str) and bool(lbl.strip()))
        matched = (("ui_test_id", tid) in handles) or (isinstance(lbl, str) and ("required_label", lbl.strip()) in handles)
        if matched or (not has_h and ep.get("page") == page):
            ops.add(op_id)
    return ops


def resolve_page_operations(info, page, scope):
    """Return the set of operation_ids genuinely exercised on page."""
    handles, step_ops, by_tr, ic_index = scope
    feat = info.get("feature") if isinstance(info.get("feature"), dict) else {}
    known = ic_index["operations"] if ic_index is not None else set(info.get("operation_ids") or ())
    direct = page_hook_ops(ic_index, page, handles) | _entry_point_ops_for_page(feat, page, handles)
    direct |= {op for op in step_ops if not known or op in known}
    raw_steps = feat.get("steps") if isinstance(feat.get("steps"), list) else ()
    step_only = {
        s["handle"] for s in raw_steps
        if isinstance(s, dict) and s.get("handle_kind") == "operation_id" and isinstance(s.get("handle"), str)
    } - direct
    other_ops = _other_page_only_ops(ic_index, page)
    api_ops = {
        b["operation_id"] for t in (info.get("tr_ids") or ())
        if isinstance(b := by_tr.get(t), dict) and b.get("surface") == "api" and isinstance(b.get("operation_id"), str)
    } - other_ops - step_only
    return {op for op in (direct | api_ops) if not known or op in known}


def _claimed_write_ops(exp, info, ctx):
    state, ic_index = ctx
    if ic_index is None:
        return []
    write_ops = ic_index.get("write_operations") or frozenset()
    trace = exp.get("trace") if isinstance(exp.get("trace"), dict) else {}
    raw_ops = trace.get("operation_ids")
    candidates = [op for op in raw_ops if isinstance(op, str)] if isinstance(raw_ops, list) else []
    if state == "populated":
        base = info.get("page_operation_ids") if info.get("page_operation_ids") is not None else info.get("operation_ids")
        candidates.extend(op for op in (base or ()) if isinstance(op, str))
    return sorted({op for op in candidates if op in write_ops})


def _post_reload_ok_for_size(steps, size, reads):
    applicable = [s for s in steps if isinstance(s, dict) and s.get("only") in (None, size)]
    mut_idx = next((i for i, s in enumerate(applicable) if isinstance(s.get("do"), str) and s.get("do") in MUTATING_STEP_KINDS), None)
    if mut_idx is None:
        return False
    rel_idx = next((i for i, s in enumerate(applicable) if i > mut_idx and s.get("do") == "reload"), None)
    if rel_idx is None:
        return False
    for step in applicable[rel_idx + 1:]:
        if step.get("do") != "expect":
            continue
        rkey = step.get("read")
        if isinstance(reads, dict) and isinstance(rkey, str) and rkey in reads:
            return True
    return False


def _check_exercised_steps(exp, exp_rel):
    steps = exp.get("steps")
    if not isinstance(steps, list):
        return []
    errors = []
    if exp.get("allow_submit") is not True:
        errors.append(f"{exp_rel}: write/task_complete walk requires allow_submit: true")
    has_mut = any(isinstance(s, dict) and not s.get("only") and isinstance(s.get("do"), str) and s.get("do") in MUTATING_STEP_KINDS for s in steps)
    if not has_mut:
        errors.append(f"{exp_rel}: write/task_complete walk requires at least one mutating step (click, type, or select)")
    reads = exp.get("read") if isinstance(exp.get("read"), dict) else {}
    if not all(_post_reload_ok_for_size(steps, sz, reads) for sz in _SIZES):
        errors.append(f"{exp_rel}: write/task_complete walk requires reload followed by a valid post-reload expect step")
    return errors


def check_experience_walk(exp, spec, ic_index):
    """Validate VP.R9 coverage_type and exercised write-walk rules on one experience JSON."""
    exp_rel, info, state = spec
    cov = exp.get("coverage_type")
    errors = []
    if cov is not None and (not isinstance(cov, str) or cov not in COVERAGE_TYPES):
        errors.append(f"{exp_rel}: coverage_type must be one of {sorted(COVERAGE_TYPES)}, got {cov!r}")
        return errors
    write_claimed = _claimed_write_ops(exp, info, (state, ic_index))
    if cov == "render_only" and write_claimed:
        return [f"{exp_rel}: coverage_type 'render_only' cannot claim write operations {write_claimed}"]
    if cov == "blocked_by_product_defect":
        return errors
    if state == "populated" and (write_claimed or cov == "task_complete"):
        errors.extend(_check_exercised_steps(exp, exp_rel))
    return errors


def render_state_experience(info, state, ic_index=None):
    """Render one four-state experience JSON fixture aligned with VP.R9 write-walk rules."""
    import vp_ux_seed as vux
    return vux.render_state_experience({}, info, (state, ic_index))


def signed_in_review_checklists():
    """Return markdown lines for mixed-state fixture and cross-surface/TTI checklists."""
    return list(MIXED_STATE_CHECKLIST) + list(CROSS_SURFACE_TTI_CHECKLIST)
