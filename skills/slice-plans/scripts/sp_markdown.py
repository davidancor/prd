"""BUILD-PLAN markdown rendering, handoff-contract checks, and SP.R9 parity for slice-plans."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
CHANGE_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import rule_engine as RE  # noqa: E402

HANDOFF_HEADING = "## Day-0 freeze and slice handoff contract"
REQUIRED_CLOCK_OFFSETS = frozenset({"+24h", "+7d", "+14d"})
FORBIDDEN_UX_AGENTS = frozenset({"", "builder", "self", "implementer", "author", "same-agent", "none", "tbd"})
FORBIDDEN_TENANT_TOKENS = ("prod", "live", "shared")


def _b(value: Any) -> str:
    return str(bool(value)).lower()


def ui_slice_ids(slices: Any) -> list[str]:
    """Return IDs of slices that declare UI hooks or a ui build step."""
    return [
        sl.get("id") or f"/slices/{idx}"
        for idx, sl in enumerate(slices)
        if isinstance(sl, dict) and (
            sl.get("ui_hooks") or any(isinstance(st, dict) and st.get("layer") == "ui" for st in (sl.get("build_steps") or []))
        )
    ]


def _valid_impact_command(imp: Any) -> bool:
    if not isinstance(imp, str) or RE.is_trivial_shell_command(imp):
        return False
    segments = re.split(r"(?:;|&&|\|\||\||\n)", imp)
    return any(("impact.py" in seg or "prd:change" in seg) and not RE.is_trivial_shell_command(seg) for seg in segments)


def _handoff_universal_problems(hc: dict[str, Any]) -> list[str]:
    sub = lambda k: hc.get(k) if isinstance(hc.get(k), dict) else {}
    df, pp, sw, ct, qa, vm = (sub(k) for k in ("day0_freeze", "pivot_policy", "integration_sweep", "clock_ticks", "qa_tenant_isolation", "vm_dispatch"))
    imp, sw_cmd = pp.get("impact_command"), sw.get("command")
    offsets = {o for o in (ct.get("offsets") or []) if isinstance(o, str)} if isinstance(ct.get("offsets"), list) else set()
    pref = qa.get("dedicated_tenant_prefix").strip() if isinstance(qa.get("dedicated_tenant_prefix"), str) else ""
    checks = (
        (df.get("freeze_before_wave_1") is True and isinstance(df.get("contract_path"), str) and df["contract_path"].strip().endswith(".json") and isinstance(df.get("verification_pack_path"), str) and df["verification_pack_path"].strip().endswith(".json"), "day0_freeze invalid"),
        (pp.get("contract_first_change_impact") is True and _valid_impact_command(imp), "pivot_policy invalid"),
        (sw.get("cross_lane_enabled") is True and sw.get("runs_after_each_wave") is True and isinstance(sw_cmd, str) and not RE.is_trivial_shell_command(sw_cmd), "integration_sweep invalid"),
        (ct.get("virtual_clock_required") is True and REQUIRED_CLOCK_OFFSETS.issubset(offsets), "clock_ticks invalid"),
        (qa.get("forbid_shared_or_prod_tenants") is True and qa.get("teardown_on_exit") is True and bool(pref) and not any(t in pref.lower() for t in FORBIDDEN_TENANT_TOKENS), "qa_tenant_isolation invalid"),
        (vm.get("fail_closed") is True and vm.get("on_runner_unavailable") == "abort" and vm.get("require_zero_exit_and_artifact_proof") is True, "vm_dispatch invalid"),
    )
    return [msg for ok, msg in checks if not ok]


def _check_ux_audit_field(hc: dict[str, Any], ui_sids: list[str]) -> list[str]:
    if "ux_audit" not in hc:
        return ["ux_audit key is required (set null when no UI slices exist)"]
    ux = hc["ux_audit"]
    if ux is None:
        return ["ux_audit required when UI slices exist"] if ui_sids else []
    agent = ux.get("adversarial_buyer_agent").strip().lower() if isinstance(ux, dict) and isinstance(ux.get("adversarial_buyer_agent"), str) else ""
    bad = not isinstance(ux, dict) or ux.get("builder_self_approval_forbidden") is not True or agent in FORBIDDEN_UX_AGENTS
    return ["ux_audit invalid"] if bad else []


def _check_ssr_budget_field(hc: dict[str, Any], ui_sids: list[str]) -> list[str]:
    if "ssr_budget" not in hc:
        return ["ssr_budget key is required (set null when no UI slices exist)"]
    ssr = hc["ssr_budget"]
    if ssr is None:
        return ["ssr_budget required when UI slices exist"] if ui_sids else []
    rounds = ssr.get("max_sequential_rounds") if isinstance(ssr, dict) else None
    bad = not isinstance(ssr, dict) or ssr.get("enforced_in_ci") is not True or type(rounds) is not int or not (1 <= rounds <= 3)
    return ["ssr_budget invalid"] if bad else []


def handoff_contract_problems(hc: Any, ui_sids: list[str]) -> list[str]:
    """Validate Day-0 universal and UI-capability invariants on handoff_contract."""
    if not isinstance(hc, dict):
        return ["handoff_contract must be an object"]
    return _handoff_universal_problems(hc) + _check_ux_audit_field(hc, ui_sids) + _check_ssr_budget_field(hc, ui_sids)


def _render_summary_row(sl: dict[str, Any]) -> str:
    effort = sl["new_tables_count"] + sl["new_operations_count"]
    deps = ", ".join(sl["depends_on"]) or "none"
    feats = ", ".join(sl["feature_slugs"]) or "none"
    trs = ", ".join(sl["acceptance_test_ids"]) or "none"
    reuse_pct = int(round(sl["reuse_ratio"] * 100))
    return f"| `{sl['id']}` | `{sl['slice_kind']}` | {deps} | {effort} | {reuse_pct}% | {feats} | {trs} |"


def _render_external_checks(checks: Any) -> list[str]:
    if not checks:
        return []
    lines = ["", "### External provider checks", ""]
    lines.extend(
        f"- `{ex['provider']}`: stand-in `{ex['standin_test_id']}` blocks merge (`{_b(ex['standin_blocks_merge'])}`); "
        f"live check `{ex['live_check_status']}` blocks merge (`{_b(ex['live_blocks_merge'])}`)."
        for ex in checks
    )
    return lines


def _render_ui_handoff_lines(hc: dict[str, Any]) -> tuple[str, str]:
    ux, ssr = hc.get("ux_audit"), hc.get("ssr_budget")
    ux_line = (
        f"- UX audit: adversarial buyer agent `{ux.get('adversarial_buyer_agent')}`, "
        f"builder self-approval forbidden (`{_b(ux.get('builder_self_approval_forbidden'))}`)."
        if isinstance(ux, dict) else "- UX audit: `null (no UI slices)`."
    )
    ssr_line = (
        f"- SSR waterfall budget: max sequential rounds `{ssr.get('max_sequential_rounds')}`, "
        f"enforced in CI (`{_b(ssr.get('enforced_in_ci'))}`)."
        if isinstance(ssr, dict) else "- SSR waterfall budget: `null (no UI slices)`."
    )
    return ux_line, ssr_line


def _render_handoff_section(doc: dict[str, Any]) -> list[str]:
    ic, vp = doc.get("interface_contract") or {}, doc.get("verification_pack") or {}
    hc = doc.get("handoff_contract") or {}
    df, pp = hc.get("day0_freeze") or {}, hc.get("pivot_policy") or {}
    sw, ct = hc.get("integration_sweep") or {}, hc.get("clock_ticks") or {}
    qa, vm = hc.get("qa_tenant_isolation") or {}, hc.get("vm_dispatch") or {}
    offsets = ", ".join(str(o) for o in (ct.get("offsets") or ())) or "none"
    ux_line, ssr_line = _render_ui_handoff_lines(hc)
    return [
        "", HANDOFF_HEADING, "",
        f"- Interface contract pin: version `{ic.get('version')}`, sha256 `{ic.get('sha256')}`.",
        f"- Verification pack pin: version `{vp.get('version')}`, sha256 `{vp.get('sha256')}`.",
        f"- Day-0 freeze before Wave 1: `{_b(df.get('freeze_before_wave_1'))}` (contract `{df.get('contract_path')}`, verification pack `{df.get('verification_pack_path')}`).",
        f"- Pivot policy: contract-first change impact `{_b(pp.get('contract_first_change_impact'))}` via `{pp.get('impact_command')}`.",
        ux_line,
        f"- Post-wave cross-lane integration sweep: enabled `{_b(sw.get('cross_lane_enabled'))}`, after each wave `{_b(sw.get('runs_after_each_wave'))}`, command `{sw.get('command')}`.",
        f"- Virtual clock ticks: required `{_b(ct.get('virtual_clock_required'))}`, offsets `{offsets}`.",
        ssr_line,
        f"- QA tenant isolation: forbid shared/prod `{_b(qa.get('forbid_shared_or_prod_tenants'))}`, prefix `{qa.get('dedicated_tenant_prefix')}`, teardown `{_b(qa.get('teardown_on_exit'))}`.",
        f"- VM dispatch: fail-closed (`{_b(vm.get('fail_closed'))}`), on runner unavailable `{vm.get('on_runner_unavailable')}`, require zero exit and artifact proof (`{_b(vm.get('require_zero_exit_and_artifact_proof'))}`).",
    ]


def _render_slice_section(sl: dict[str, Any]) -> list[str]:
    lines = [
        "", f"## {sl['id']} — {sl['title']}", "",
        f"- Kind: `{sl['slice_kind']}` (`{sl['layer_scope']}`)",
        f"- Depends on: {', '.join(sl['depends_on']) or 'none'}",
        f"- Pre-build wire contract and held-back tests required: `{_b(sl['prebuild_contract_and_tests_required'])}`",
        f"- Interface contract operations: {', '.join(sl['interface_contract_ops']) or 'none'}",
        f"- UI hooks: {', '.join(sl['ui_hooks']) or 'none'}",
        "", "### Internal build order", "",
    ]
    lines.extend(f"{idx}. `{step['layer']}`: {step['summary']}" for idx, step in enumerate(sl["build_steps"], 1))
    lines.extend(_render_external_checks(sl.get("external_checks")))
    return lines


def render_build_plan_md(doc: dict[str, Any]) -> str:
    """Render a slice-plans document to its human-readable BUILD-PLAN markdown."""
    slices, deferred = doc["slices"], doc.get("deferred") or []
    lines = [
        f"# Build plan for {doc['project']}", "", f"Counts: slices={len(slices)}, deferred={len(deferred)}", "",
        "Release order follows thin vertical paths rather than horizontal technical layers. "
        "Freeze each path's wire contract and held-back tests before builders start, and build bottom-up inside each path.", "",
        "| Slice | Kind | Depends on | New tables + ops | Reuse | Features | Acceptance rows |",
        "|---|---|---|---:|---:|---|---|",
    ]
    lines.extend(_render_summary_row(sl) for sl in slices)
    lines.extend(_render_handoff_section(doc))
    for sl in slices:
        lines.extend(_render_slice_section(sl))
    if deferred:
        lines.extend(["", "## Deferred items", ""])
        lines.extend(f"- `{item['kind']}:{item['id']}`: {item['reason']}" for item in deferred)
    lines.append("")
    return "\n".join(lines)


def _pin_and_handoff_errors(doc: dict[str, Any], text: str) -> list[str]:
    errors = [
        f"markdown missing pinned {key}.sha256 '{doc[key]['sha256']}'"
        for key in ("interface_contract", "verification_pack")
        if isinstance(doc.get(key), dict) and isinstance(doc[key].get("sha256"), str)
        and doc[key]["sha256"] and doc[key]["sha256"] not in text
    ]
    hc = doc.get("handoff_contract") if isinstance(doc.get("handoff_contract"), dict) else {}
    ct = hc.get("clock_ticks") if isinstance(hc.get("clock_ticks"), dict) else {}
    errors.extend(f"markdown missing clock_ticks offset '{o}'" for o in (ct.get("offsets") or ()) if isinstance(o, str) and o and o not in text)
    vm = hc.get("vm_dispatch") if isinstance(hc.get("vm_dispatch"), dict) else {}
    if vm.get("fail_closed") is True and "fail-closed" not in text.lower():
        errors.append("markdown missing fail-closed VM dispatch policy")
    unavail = vm.get("on_runner_unavailable")
    if isinstance(unavail, str) and unavail and unavail not in text:
        errors.append(f"markdown missing vm_dispatch policy '{unavail}'")
    return errors + [f"markdown out of sync on handoff line: {ln}" for ln in _render_handoff_section(doc) if ln and ln not in text]


def _full_render_errors(doc: dict[str, Any], text: str) -> list[str]:
    try:
        expected = render_build_plan_md(doc)
    except (KeyError, TypeError, ValueError):
        return []
    if text.strip() == expected.strip():
        return []
    actual_lines = set(text.splitlines())
    missing = [ln for ln in expected.splitlines() if ln and ln not in actual_lines]
    return [f"markdown out of sync: {missing[0]}"] if missing else ["markdown out of sync with slice-plans JSON"]


def check_markdown_parity(ctx: Any) -> list[str]:
    """Evaluate SP.R9 markdown parity against BUILD-PLAN.md, or raise NotRun if omitted."""
    if not ctx.markdown:
        raise RE.NotRun("no --markdown input, so BUILD-PLAN.md parity was not checked")
    path = Path(ctx.markdown)
    if not path.is_file():
        return [f"markdown file not found: {ctx.markdown}"]
    text = path.read_text(encoding="utf-8")
    doc = ctx.doc if isinstance(ctx.doc, dict) else {}
    expected_counts = f"Counts: slices={len(ctx.slices)}, deferred={len(doc.get('deferred') or [])}"
    errors = [f"markdown missing '{needle}'" for needle in (expected_counts, HANDOFF_HEADING) if needle not in text]
    errors.extend(_pin_and_handoff_errors(doc, text))
    return errors or _full_render_errors(doc, text)
