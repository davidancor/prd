"""Tests for skills/slice-plans/scripts/slice_plans.py and sp_markdown.py."""
import copy
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
PRD_ROOT = os.path.normpath(os.path.join(SKILL_DIR, "..", ".."))
CHANGE_SCRIPTS = os.path.join(PRD_ROOT, "skills", "change", "scripts")
for _p in (HERE, CHANGE_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gate as G  # noqa: E402
import links as L  # noqa: E402
import merge as M  # noqa: E402
import slice_plans as SP  # noqa: E402
import stage_contract as SC  # noqa: E402

CLEAN_DIR = os.path.join(HERE, "fixtures", "clean")
CLEAN_SPEC = os.path.join(CLEAN_DIR, "spec.json")
CLEAN_IC = os.path.join(CLEAN_DIR, "interface-contract.json")
CLEAN_VP = os.path.join(CLEAN_DIR, "verification-pack.json")
CLEAN_AS = os.path.join(CLEAN_DIR, "acceptance-suite.json")
STAMP = "20261204T120000Z"


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def _rule_map(report):
    return {r["rule_id"]: r for r in report["rules"]}


def _write_gate_fixture(root, spec):
    baseline_sp, cr_delta, vp_doc = spec
    ic_path = os.path.join(root, "interface-contract.json")
    vp_path = os.path.join(root, "verification-pack.json")
    as_path = os.path.join(root, "acceptance-suite.json")
    _write_json(ic_path, _load_json(CLEAN_IC))
    _write_json(vp_path, vp_doc if vp_doc is not None else _load_json(CLEAN_VP))
    _write_json(as_path, _load_json(CLEAN_AS))
    sp_arts = []
    if baseline_sp is not None:
        sp_path = os.path.join(root, f"slice-plans-v1-{STAMP}.json")
        _write_json(sp_path, baseline_sp)
        sp_arts = [{"path": sp_path, "sha256": L.sha256_file(sp_path), "kind": "baseline"}]
    delta_path = os.path.join(root, f"change-delta-slice-plans-CR-1-{STAMP}.json")
    _write_json(delta_path, cr_delta)
    manifest = {
        "_schema": "prd.change-links.v1", "project": "ticketing", "root": root,
        "stages": [
            {"id": "interface-contract", "artifacts": [{"path": ic_path, "sha256": L.sha256_file(ic_path), "kind": "baseline"}]},
            {"id": "verification-pack", "artifacts": [{"path": vp_path, "sha256": L.sha256_file(vp_path), "kind": "baseline"}]},
            {"id": "acceptance-suite", "artifacts": [{"path": as_path, "sha256": L.sha256_file(as_path), "kind": "baseline"}]},
            {"id": "slice-plans", "artifacts": sp_arts},
        ],
        "links": [], "exceptions": [], "errors": [], "closed_changes": [],
    }
    cr = {"_schema": "prd.change-request.v1", "id": "CR-1", "entry_stages": ["slice-plans"], "summary": "test"}
    return manifest, cr, delta_path


def _mut_sl0_unfrozen(doc):
    doc["slices"][0]["prebuild_contract_and_tests_required"] = False


def _mut_sl3_bypass(doc):
    doc["slices"][3]["depends_on"] = []


def _mut_sl2_sl3_cycle(doc):
    doc["slices"][2]["depends_on"] = ["SL.1", "SL.3"]
    doc["slices"][3]["depends_on"] = ["SL.2"]


def _mut_ghost_op(doc):
    doc["slices"][2]["interface_contract_ops"] = ["GHOST.999"]


def _mut_ghost_hook(doc):
    doc["slices"][2]["ui_hooks"] = ["ghost-btn"]


def _mut_ux_null(doc):
    doc["handoff_contract"]["ux_audit"] = None


def _mut_ssr_null(doc):
    doc["handoff_contract"]["ssr_budget"] = None


def _mut_ux_builder(doc):
    doc["handoff_contract"]["ux_audit"]["adversarial_buyer_agent"] = "builder"


def _mut_missing_14d(doc):
    doc["handoff_contract"]["clock_ticks"]["offsets"] = ["+24h", "+7d"]


def _mut_ssr_4(doc):
    doc["handoff_contract"]["ssr_budget"]["max_sequential_rounds"] = 4


def _mut_prod_tenant(doc):
    doc["handoff_contract"]["qa_tenant_isolation"]["dedicated_tenant_prefix"] = "prod-"


def _mut_vm_fallback(doc):
    doc["handoff_contract"]["vm_dispatch"]["on_runner_unavailable"] = "local_fallback"


R8_MUTATION_CASES = (
    ("sl0-unfrozen", _mut_sl0_unfrozen, ("SL.0",)),
    ("sl3-bypass-sl0", _mut_sl3_bypass, ("SL.3",)),
    ("sl2-sl3-cycle", _mut_sl2_sl3_cycle, ("SL.2", "SL.3")),
    ("ghost-op", _mut_ghost_op, ("SL.2",)),
    ("ghost-hook", _mut_ghost_hook, ("SL.2",)),
    ("ux-null-on-ui", _mut_ux_null, ("SP.handoff_contract", "SL.1")),
    ("ssr-null-on-ui", _mut_ssr_null, ("SP.handoff_contract", "SL.1")),
    ("ux-builder-agent", _mut_ux_builder, ("SP.handoff_contract",)),
    ("missing-14d-tick", _mut_missing_14d, ("SP.handoff_contract",)),
    ("ssr-rounds-4", _mut_ssr_4, ("SP.handoff_contract",)),
    ("prod-tenant-prefix", _mut_prod_tenant, ("SP.handoff_contract",)),
    ("vm-local-fallback", _mut_vm_fallback, ("SP.handoff_contract",)),
)


class SlicePlansTests(unittest.TestCase):
    def _build_clean(self, tmp):
        rc = SP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", tmp, "--stamp", STAMP])
        self.assertEqual(rc, 0)
        return (
            os.path.join(tmp, f"slice-plans-v1-{STAMP}.json"),
            os.path.join(tmp, f"BUILD-PLAN-{STAMP}.md"),
        )

    def _run_check(self, plan_path, tmp, **opts):
        md_path = opts.get("md_path")
        ic = opts.get("ic", CLEAN_IC)
        vp = opts.get("vp", CLEAN_VP)
        acc = opts.get("acc", CLEAN_AS)
        req_up = opts.get("require_upstream", True)
        report_path = os.path.join(tmp, f"report-{len(os.listdir(tmp))}.json")
        argv = ["check", "--copy", plan_path, "--report", report_path]
        if req_up:
            argv.append("--require-upstream")
        if md_path:
            argv.extend(["--markdown", md_path])
        if ic:
            argv.extend(["--upstream", f"interface-contract={ic}"])
        if vp:
            argv.extend(["--upstream", f"verification-pack={vp}"])
        if acc:
            argv.extend(["--upstream", f"acceptance-suite={acc}"])
        rc = SP.main(argv)
        return rc, _load_json(report_path)

    def test_clean_build_and_check_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            rc, rep = self._run_check(jpath, tmp, md_path=mpath)
            self.assertEqual(rc, 0, rep)
            self.assertEqual(rep["verdict"], "pass")
            self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0})

    def test_r1_requires_slice_0_grounding(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][0]["grounds_verification_skill"] = False
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["SP.R1"]["status"], "fail")

    def test_r2_rejects_horizontal_layer_slice(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][2]["layer_scope"] = "tables_only"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertIn("SL.2", _rule_map(rep)["SP.R2.baseline"]["evidence"])

    def test_r3_rejects_unbounded_shared_infra_in_path_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][1]["shared_infra_refs"] = ["all"]
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["SP.R3"]["status"], "fail")

    def test_r4_enforces_path_2_smallest_high_reuse_ranking(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][2]["new_tables_count"] = 5
            doc["slices"][2]["reuse_ratio"] = 0.2
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["SP.R4"]["status"], "fail")

    def test_r5_rejects_top_down_or_missing_prebuild_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][1]["build_steps"][0], doc["slices"][1]["build_steps"][2] = (
                doc["slices"][1]["build_steps"][2],
                doc["slices"][1]["build_steps"][0],
            )
            doc["slices"][2]["prebuild_contract_and_tests_required"] = False
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            ev = _rule_map(rep)["SP.R5.baseline"]["evidence"]
            self.assertIn("SL.1", ev)
            self.assertIn("SL.2", ev)

    def test_r6_blocks_live_external_merge_gating_and_requires_standin_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][1]["external_checks"][0]["live_blocks_merge"] = True
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertIn("SL.1", _rule_map(rep)["SP.R6.baseline"]["evidence"])

    def test_r7_catches_orphan_feature_or_test_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["slices"][1]["feature_slugs"] = []
            doc["slices"][1]["acceptance_test_ids"] = ["TR-1", "TR-2"]
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            ev = " ".join(_rule_map(rep)["SP.R7"]["evidence"])
            self.assertIn("orphan feature: escalate-ticket", ev)
            self.assertIn("orphan test_row: TR-3", ev)

    def test_r8_catches_day0_digest_drift_and_missing_required_upstreams(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            ic_drift = _load_json(CLEAN_IC)
            ic_drift["routes"][0]["path"] = "/v1/tickets/escalate-v2"
            ic_bad = os.path.join(tmp, "a.json")
            _write_json(ic_bad, ic_drift)
            vp_drift = _load_json(CLEAN_VP)
            vp_drift["features"][0]["steps"][0]["observable_result"] = "Changed result"
            vp_bad = os.path.join(tmp, "c.json")
            _write_json(vp_bad, vp_drift)
            cases = (
                ("ic-drift", {"ic": ic_bad}, ("SP.interface_contract", "SL.0")),
                ("vp-drift", {"vp": vp_bad}, ("SP.verification_pack", "SL.0")),
                ("missing-ic", {"ic": None}, ("SP.interface_contract", "SL.0")),
                ("missing-vp", {"vp": None}, ("SP.verification_pack", "SL.0")),
            )
            for label, opts, expected in cases:
                with self.subTest(case=label):
                    rc, rep = self._run_check(jpath, tmp, md_path=mpath, **opts)
                    r8 = _rule_map(rep)["SP.R8.baseline"]
                    self.assertEqual(rc, 1)
                    self.assertNotIn("not_run", r8)
                    for item in expected:
                        self.assertIn(item, r8["evidence"])

    def test_r8_record_scope_blocks_gate_g2_on_first_file_eff_and_offsetting_r7(self):
        base = _load_json(CLEAN_SPEC)
        with tempfile.TemporaryDirectory() as tmp:
            bad_doc = copy.deepcopy(base)
            bad_doc["handoff_contract"]["vm_dispatch"]["on_runner_unavailable"] = "local_fallback"
            regen_path = os.path.join(tmp, "d1", f"slice-plans-v1-{STAMP}.json")
            _write_json(regen_path, bad_doc)
            cases = (
                ("first-file-eff", None, {
                    "_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1",
                    "regenerated": [{"path": regen_path, "sha256": L.sha256_file(regen_path), "replaces": []}],
                    "records": [{"id": "EFF.slice-plans.CR-1", "kind": "stage_effect", "action": "add", "up": ["CR-1"], "body": {"note": "init"}}],
                }, None),
                ("drift-with-sl3-only", copy.deepcopy(base), {
                    "_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1",
                    "records": [{"id": "SL.3", "action": "revise", "up": ["CR-1"], "body": base["slices"][3]}],
                }, {**_load_json(CLEAN_VP), "app_name": "Ticketing Drifted"}),
                ("offsetting-r7-repair", {**copy.deepcopy(base), "slices": [
                    base["slices"][0], base["slices"][1], base["slices"][2],
                    {**base["slices"][3], "feature_slugs": []},
                ]}, {
                    "_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1",
                    "records": [
                        {"id": "SL.3", "action": "revise", "up": ["CR-1"], "body": base["slices"][3]},
                        {"id": "SP.handoff_contract", "action": "revise", "up": ["CR-1"], "body": {"value": bad_doc["handoff_contract"]}},
                    ],
                }, None),
            )
            for idx, (label, b_sp, delta, vp_override) in enumerate(cases):
                with self.subTest(case=label):
                    root = os.path.join(tmp, f"case-{idx}")
                    manifest, cr, _ = _write_gate_fixture(root, (b_sp, delta, vp_override))
                    gate = G.Gate(manifest, prd_root=PRD_ROOT)
                    try:
                        issues, _, _, _ = gate.run(cr, {"slice-plans"}, [root])
                    finally:
                        gate.close()
                    self.assertTrue([i for i in issues if i[0] == "G2"], f"{label}: expected G2 issue, got {issues}")

    def test_r8_rejects_bypassed_sl0_cycles_undeclared_handles_and_weak_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            clean_doc = _load_json(jpath)
            for idx, (label, mutate, expected_ids) in enumerate(R8_MUTATION_CASES):
                with self.subTest(case=label):
                    doc = copy.deepcopy(clean_doc)
                    mutate(doc)
                    bad = os.path.join(tmp, f"bad-{idx}.json")
                    _write_json(bad, doc)
                    rc, rep = self._run_check(bad, tmp, md_path=mpath)
                    self.assertEqual(rc, 1, label)
                    ev = _rule_map(rep)["SP.R8.baseline"]["evidence"]
                    for eid in expected_ids:
                        self.assertIn(eid, ev, f"{label}: {ev}")
            backend = copy.deepcopy(clean_doc)
            backend["handoff_contract"]["ux_audit"] = None
            backend["handoff_contract"]["ssr_budget"] = None
            for sl in backend["slices"]:
                sl["ui_hooks"] = []
                sl["build_steps"] = [st for st in sl["build_steps"] if st["layer"] != "ui"]
            good = os.path.join(tmp, "good.json")
            _write_json(good, backend)
            md_good = os.path.join(tmp, "a.md")
            with open(md_good, "w", encoding="utf-8") as fh:
                fh.write(SP.render_build_plan_md(backend))
            rc, rep = self._run_check(good, tmp, md_path=md_good)
            self.assertEqual(rc, 0, rep)

    def _pivot_fixtures(self, jpath, tmp):
        new_ic, new_vp = _load_json(CLEAN_IC), _load_json(CLEAN_VP)
        new_ic["story_ids"].append("T4.1")
        new_vp["interface_contract"]["sha256"] = SC.sha256_canonical(new_ic)
        new_hc = copy.deepcopy(_load_json(jpath)["handoff_contract"])
        new_hc["ssr_budget"]["max_sequential_rounds"] = 3
        ic2, vp2 = os.path.join(tmp, "d.json"), os.path.join(tmp, "s.json")
        _write_json(ic2, new_ic)
        _write_json(vp2, new_vp)
        recs = [
            {"id": "SP.interface_contract", "action": "revise", "up": ["CR-1"], "body": {"value": {"version": "1", "sha256": SC.sha256_canonical(new_ic)}}},
            {"id": "SP.verification_pack", "action": "revise", "up": ["CR-1"], "body": {"value": {"version": "1", "sha256": SC.sha256_canonical(new_vp)}}},
            {"id": "SP.handoff_contract", "action": "revise", "up": ["CR-1"], "body": {"value": new_hc}},
        ]
        return recs, new_hc, ic2, vp2

    def test_apply_merge_and_r9_markdown_parity_cover_pivots(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            rc_no_md, rep_no_md = self._run_check(jpath, tmp, md_path=None)
            self.assertEqual(rc_no_md, 1)
            self.assertTrue(_rule_map(rep_no_md)["SP.R9"].get("not_run"))
            with open(mpath, encoding="utf-8") as fh:
                base_md = fh.read()
            vp_sha = _load_json(jpath)["verification_pack"]["sha256"]
            for idx, (old, new) in enumerate((("+14d", "+99d"), ("abort", "fallback"), ("fail-closed", "best-effort"), (vp_sha, "0" * 64))):
                stale = os.path.join(tmp, f"stale-{idx}.md")
                with open(stale, "w", encoding="utf-8") as fh:
                    fh.write(base_md.replace(old, new))
                rc_st, rep_st = self._run_check(jpath, tmp, md_path=stale)
                self.assertEqual(rc_st, 1)
                self.assertEqual(_rule_map(rep_st)["SP.R9"]["status"], "fail")
            recs, new_hc, ic2, vp2 = self._pivot_fixtures(jpath, tmp)
            self.assertEqual(SP.validate_apply(recs, None), [])
            bad_hc = copy.deepcopy(new_hc)
            bad_hc["vm_dispatch"]["on_runner_unavailable"] = "skip"
            self.assertTrue(SP.validate_apply([{"id": "SP.handoff_contract", "action": "revise", "up": ["CR-1"], "body": {"value": bad_hc}}], None))
            root = os.path.join(tmp, "pivot")
            manifest, cr, _ = _write_gate_fixture(root, (_load_json(jpath), {"_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1", "records": recs}, None))
            merged_docs, prov = M.merge(manifest, "slice-plans", cr)
            self.assertEqual(prov["errors"], [])
            merged_sp, md2 = os.path.join(tmp, "x.json"), os.path.join(tmp, "x.md")
            merged_doc = next(iter(merged_docs.values()))
            _write_json(merged_sp, merged_doc)
            with open(md2, "w", encoding="utf-8") as fh:
                fh.write(SP.render_build_plan_md(merged_doc))
            rc_piv, rep_piv = self._run_check(merged_sp, tmp, md_path=md2, ic=ic2, vp=vp2)
            self.assertEqual(rc_piv, 0, rep_piv)

    def test_apply_and_draw(self):
        spec = _load_json(CLEAN_SPEC)
        good = [{"id": "SL.1", "action": "add", "up": ["UC01"], "body": spec["slices"][1]}]
        self.assertEqual(SP.validate_apply(good, None), [])
        bad_s0 = copy.deepcopy(spec["slices"][0])
        bad_s0["prebuild_contract_and_tests_required"] = False
        self.assertTrue(SP.validate_apply([{"id": "SL.0", "action": "revise", "up": ["CR-1"], "body": bad_s0}], None))
        bad = copy.deepcopy(good)
        bad[0]["id"] = "BAD.1"
        self.assertTrue(SP.validate_apply(bad, None))
        with tempfile.TemporaryDirectory() as tmp:
            jpath, _ = self._build_clean(tmp)
            self.assertEqual(SP.main(["draw", "--copy", jpath, "--out", os.path.join(tmp, "x.openflow.json")]), 2)

    def test_no_private_project_strings_in_skill_directory(self):
        forbidden = [
            re.compile(r"\b" + "".join(["o", "a", "f"]) + r"\b", re.IGNORECASE),
            re.compile("".join(["glp", "helper"]), re.IGNORECASE),
            re.compile(r"\b" + "".join(["ka", "sa"]) + r"\b", re.IGNORECASE),
            re.compile(r"\b" + "".join(["c1", "v"]) + r"\b", re.IGNORECASE),
        ]
        self_path = os.path.abspath(__file__)
        hits = []
        for root, _, files in os.walk(SKILL_DIR):
            if "__pycache__" in root:
                continue
            for name in files:
                fpath = os.path.join(root, name)
                if os.path.abspath(fpath) == self_path:
                    continue
                with open(fpath, errors="ignore") as fh:
                    text = fh.read()
                for pat in forbidden:
                    if pat.search(text):
                        hits.append(f"{os.path.relpath(fpath, SKILL_DIR)}: matched {pat.pattern}")
        self.assertEqual(hits, [], "Private project strings leaked: " + "; ".join(hits))

    def test_build_rejects_a_spec_missing_a_slice_title_and_leaves_no_file(self):
        spec = _load_json(CLEAN_SPEC)
        del spec["slices"][0]["title"]
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, spec)
            out = os.path.join(tmp, "out")
            rc = SP.main(["build", "--spec", bad, "--out-dir", out, "--stamp", STAMP])
            self.assertEqual(rc, 2)
            self.assertEqual(os.listdir(out) if os.path.isdir(out) else [], [])
            rc = SP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", out, "--stamp", STAMP])
            self.assertEqual(rc, 0)

    def test_first_file_regenerated_only_and_upstream_drop_block_fold(self):
        from delta import build_delta
        from fold import fold

        base = _load_json(CLEAN_SPEC)
        modes = (
            ("handles", lambda p: (p["slices"][2].update(interface_contract_ops=["GHOST.999"], ui_hooks=["ghost-btn"]),
                                   p["slices"][3].__setitem__("depends_on", [])), True),
            ("regen-only", lambda p: p["slices"][0].__setitem__("prebuild_contract_and_tests_required", False), False),
            ("missing-keys", lambda p: ([sl.update(ui_hooks=[], build_steps=[s for s in sl["build_steps"] if s["layer"] != "ui"]) for sl in p["slices"]],
                                        p["handoff_contract"].pop("ux_audit"), p["handoff_contract"].pop("ssr_budget")), True),
        )
        for idx, (label, mutate, with_eff) in enumerate(modes):
            with self.subTest(mode=label), tempfile.TemporaryDirectory() as tmp:
                plan = copy.deepcopy(base)
                mutate(plan)
                regen = os.path.join(tmp, "gen", f"slice-plans-v1-{STAMP}.json")
                _write_json(regen, plan)
                handoff = os.path.join(tmp, "architecture-handoff.json")
                _write_json(handoff, {"slices": [{"id": "S1"}]})
                md_p = os.path.join(tmp, "a.md")
                with open(md_p, "w", encoding="utf-8") as fh:
                    fh.write("# Plan\n")
                recs = [{"id": "EFF.slice-plans.CR-1", "kind": "stage_effect", "action": "add", "up": ["CR-1"],
                         "body": {"note": label}, "slice": "S1", "plan_path": md_p}] if with_eff else []
                manifest, cr, dpath = _write_gate_fixture(tmp, (None, {"_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1", "records": recs}, None))
                manifest["stages"].append({"id": "architecture-handoff", "artifacts": [{"path": handoff, "sha256": L.sha256_file(handoff), "kind": "baseline"}]})
                mpath, cr_path = os.path.join(tmp, "manifest.json"), os.path.join(tmp, "cr.json")
                _write_json(mpath, manifest)
                _write_json(cr_path, cr)
                reg = [{"path": regen, "sha256": L.sha256_file(regen), "replaces": []}]
                _write_json(dpath, build_delta(manifest, cr, "slice-plans", recs, regenerated=reg, manifest_path=mpath, stamp=STAMP))
                merged, issues = fold(manifest, mpath, cr, cr_path, [], prd_root=PRD_ROOT)
                self.assertIsNone(merged, f"{label}: {idx}")
                self.assertTrue([i for i in issues if i[0] == "G2"], f"{label}: {issues}")

    def test_upstream_drop_with_offsetting_r7_fix_still_fails_g2(self):
        base = _load_json(CLEAN_SPEC)
        broken_base = copy.deepcopy(base)
        broken_base["slices"][3]["feature_slugs"] = []
        ic_dropped = _load_json(CLEAN_IC)
        ic_dropped["routes"] = [r for r in ic_dropped["routes"] if r["operation_id"] != "TKT.003"]
        ic_dropped["ui_hooks"][0]["test_ids"].pop("reassign_button", None)
        with tempfile.TemporaryDirectory() as tmp:
            delta = {
                "_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1",
                "records": [
                    {"id": "SP.interface_contract", "action": "revise", "up": ["CR-1"],
                     "body": {"value": {"version": "1", "sha256": SC.sha256_canonical(ic_dropped)}}},
                    {"id": "SL.3", "action": "revise", "up": ["CR-1"], "body": base["slices"][3]},
                ],
            }
            manifest, cr, _ = _write_gate_fixture(tmp, (broken_base, delta, None))
            ic_path = manifest["stages"][0]["artifacts"][0]["path"]
            _write_json(ic_path, ic_dropped)
            manifest["stages"][0]["artifacts"][0]["sha256"] = L.sha256_file(ic_path)
            gate = G.Gate(manifest, prd_root=PRD_ROOT)
            try:
                issues, _, _, _ = gate.run(cr, {"slice-plans"}, [tmp])
            finally:
                gate.close()
            self.assertTrue([i for i in issues if i[0] == "G2"], issues)

    def test_spoofed_scaffold_duplicate_cycles_placeholders_and_stale_ssr_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            clean_doc = _load_json(jpath)
            spoof = copy.deepcopy(clean_doc)
            spoof["slices"][3].update(slice_kind="scaffold", layer_scope="tables_only", depends_on=[],
                                      prebuild_contract_and_tests_required=False, interface_contract_ops=[], ui_hooks=[], use_case_ids=[], acceptance_test_ids=[])
            sp_p = os.path.join(tmp, "bad.json")
            _write_json(sp_p, spoof)
            rc, rep = self._run_check(sp_p, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            for rid in ("SP.R2.baseline", "SP.R5.baseline", "SP.R8.baseline"):
                self.assertIn("SL.3", _rule_map(rep)[rid]["evidence"], rid)
            self.assertTrue(SP.validate_apply([{"id": "SL.3", "action": "revise", "up": ["CR-1"], "body": spoof["slices"][3]}], None))

            dup = copy.deepcopy(clean_doc)
            dup_tail = copy.deepcopy(dup["slices"][3])
            dup["slices"][3]["depends_on"] = ["SL.3"]
            dup["slices"].append(dup_tail)
            _write_json(sp_p, dup)
            rc_d, rep_d = self._run_check(sp_p, tmp, md_path=mpath)
            self.assertEqual(rc_d, 1)
            self.assertIn("SL.3", _rule_map(rep_d)["SP.R8.baseline"]["evidence"])

            ssr_doc = copy.deepcopy(clean_doc)
            ssr_doc["handoff_contract"]["ssr_budget"]["max_sequential_rounds"] = 1
            _write_json(sp_p, ssr_doc)
            rc_m, rep_m = self._run_check(sp_p, tmp, md_path=mpath)
            self.assertEqual((rc_m, _rule_map(rep_m)["SP.R9"]["status"]), (1, "fail"))

            for bad_sw, bad_imp in (("echo TODO", "echo impact.py"), ("exit 0", "TODO: add later"), ("sh -c true", "true")):
                ph_doc = copy.deepcopy(clean_doc)
                ph_doc["handoff_contract"]["integration_sweep"]["command"] = bad_sw
                ph_doc["handoff_contract"]["pivot_policy"]["impact_command"] = bad_imp
                self.assertTrue(SP.validate_apply([{"id": "SP.handoff_contract", "action": "revise", "up": ["CR-1"], "body": {"value": ph_doc["handoff_contract"]}}], None))
                _write_json(sp_p, ph_doc)
                rc_p, rep_p = self._run_check(sp_p, tmp, md_path=mpath)
                self.assertEqual((rc_p, _rule_map(rep_p)["SP.R8.baseline"]["status"]), (1, "fail"))

    def test_apply_allows_ui_removal_pivot_and_blocks_retiring_required_pins(self):
        base = _load_json(CLEAN_SPEC)
        hc = copy.deepcopy(base["handoff_contract"])
        hc.update(ux_audit=None, ssr_budget=None)
        records = [{"id": "SP.handoff_contract", "action": "revise", "up": ["CR-1"], "body": {"value": hc}}]
        for sl in copy.deepcopy(base["slices"][1:]):
            sl["ui_hooks"] = []
            sl["build_steps"] = [s for s in sl["build_steps"] if s["layer"] != "ui"]
            records.append({"id": sl["id"], "action": "revise", "up": ["CR-1"], "body": sl})
        with tempfile.TemporaryDirectory() as tmp:
            manifest, _, _ = _write_gate_fixture(tmp, (base, {"_schema": "prd.change-delta.v1", "stage": "slice-plans", "cr": "CR-1", "records": records}, None))
            mpath = os.path.join(tmp, "manifest.json")
            _write_json(mpath, manifest)
            self.assertEqual(SP.validate_apply(records, mpath), [])
            for rid in ("SP.handoff_contract", "SP.interface_contract", "SP.verification_pack", "SL.0", "SL.1"):
                probs = SP.validate_apply([{"id": rid, "action": "retire", "up": ["CR-1"]}], mpath)
                self.assertTrue(probs, rid)


if __name__ == "__main__":
    unittest.main()
