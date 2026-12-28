"""Tests for PR #5 write-walk behaviors and Day-0 verification-pack regressions."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PRD_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
CHANGE_SCRIPTS = os.path.join(PRD_ROOT, "skills", "change", "scripts")
for _p in (HERE, CHANGE_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from delta import build_delta  # noqa: E402
import gate as G  # noqa: E402
import links as L  # noqa: E402
import merge as M  # noqa: E402
import verification_pack as VP  # noqa: E402
import verification_skill as VS  # noqa: E402
import vp_upstream as VPU  # noqa: E402
import vp_ux_walks as VPW  # noqa: E402

CLEAN_DIR = os.path.join(HERE, "fixtures", "clean")
CLEAN_SPEC = os.path.join(CLEAN_DIR, "spec.json")
CLEAN_IC = os.path.join(CLEAN_DIR, "interface-contract.json")
CLEAN_AS = os.path.join(CLEAN_DIR, "acceptance-suite.json")
CLEAN_FMEA = os.path.join(CLEAN_DIR, "fmea.json")
SP_CLEAN_DIR = os.path.join(PRD_ROOT, "skills", "slice-plans", "scripts", "fixtures", "clean")
STAMP = "20261204T120000Z"


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2)


def _rule_map(report):
    return {r["rule_id"]: r for r in report["rules"]}


def _write_uc_model(tmp):
    uc_dir = os.path.join(tmp, "use-cases")
    os.makedirs(uc_dir, exist_ok=True)
    _write_json(os.path.join(uc_dir, "use-case-model.json"), {
        "actors": [{"id": "actor1", "name": "Dispatcher", "kind": "human"}],
        "use_cases": [{"id": "1", "actor": "actor1", "goal": "escalate a ticket"},
                      {"id": "2", "actor": "actor1", "goal": "submit an invoice"}],
    })
    return uc_dir


def _two_feature_pack_and_ic():
    ic_doc = {
        "_schema": "module-7c.interface-contract.v1", "contract_version": "2",
        "routes": [
            {"contract_id": "TKT.001", "kind": "http", "method": "POST", "path_or_entrypoint": "/v1/tickets/escalate"},
            {"contract_id": "INV.001", "kind": "http", "method": "POST", "path_or_entrypoint": "/v1/invoices"},
        ],
        "ui_hooks": [
            {"route_path": "/tickets", "test_id": "escalate-ticket-btn", "linked_contract_id": "TKT.001"},
            {"route_path": "/tickets", "test_id": "confirm-escalate-btn", "linked_contract_id": "TKT.001"},
            {"route_path": "/invoices", "label": "Submit invoice", "linked_contract_id": "INV.001"},
        ],
    }
    spec = _load_json(CLEAN_SPEC)
    spec["test_bindings"].append({"test_row_id": "TR-4", "surface": "ui", "ui_page": "/invoices", "required_label": "Submit invoice"})
    spec["features"].append({
        "id": "VP.FT.submit-invoice", "slug": "submit-invoice", "title": "Submit an invoice",
        "summary": "Submit a drafted invoice and confirm persisted status", "use_case_ids": ["UC02"],
        "sub_features": [{"id": "inv", "description": "Invoice flow", "test_row_ids": ["TR-4"], "verdict": "NOT_YET_VERIFIED"}],
        "entry_points": [{"label": "Invoices page", "page": "/invoices", "required_label": "Submit invoice", "operation_id": "INV.001"}],
        "preconditions": ["Draft invoice exists."],
        "steps": [{"label": "Submit", "action": "Click Submit invoice", "handle_kind": "required_label", "handle": "Submit invoice", "observable_result": "Saved"}],
        "gotchas": [],
    })
    as_doc = _load_json(CLEAN_AS)
    as_doc["test_rows"].append({"id": "TR-4", "cites": [{"stage": "requirements", "id": "FR-04"}], "level": "TL-3", "pass_condition": {"text": "Invoice UI ok", "values": {}}})
    return spec, ic_doc, as_doc


class VerificationPackDay0WalksTests(unittest.TestCase):
    def _build_clean(self, tmp):
        spec_copy = os.path.join(tmp, "src", "spec.json")
        _write_json(spec_copy, _load_json(CLEAN_SPEC))
        _write_json(os.path.join(tmp, "src", "interface-contract.json"), _load_json(CLEAN_IC))
        out = os.path.join(tmp, "built")
        self.assertEqual(VP.main(["build", "--spec", spec_copy, "--out-dir", out, "--stamp", STAMP]), 0)
        return os.path.join(out, f"verification-pack-v1-{STAMP}.json"), os.path.join(out, "verify-ticketing")

    def _run_check(self, pack_path, tmp, **opts):
        skill_dir = opts.get("skill_dir")
        ic = opts.get("ic", CLEAN_IC)
        acc = opts.get("acc", CLEAN_AS)
        fmea = opts.get("fmea", CLEAN_FMEA)
        uc = opts.get("uc", _write_uc_model(tmp))
        rep_path = os.path.join(tmp, f"rep-{len(os.listdir(tmp))}.json")
        argv = ["check", "--copy", pack_path, "--report", rep_path]
        if skill_dir:
            argv.extend(["--skill-dir", skill_dir])
        for stage, val in (("use-cases", uc), ("interface-contract", ic), ("acceptance-suite", acc), ("fmea", fmea)):
            if val:
                argv.extend(["--upstream", f"{stage}={val}"])
        return VP.main(argv), _load_json(rep_path)

    def test_upstream_index_extracts_methods_and_writes_for_v1_v2_and_empty(self):
        v1 = {"contract_version": "1", "routes": [
            {"operation_id": "OP.GET", "method": "get", "path": "/items"},
            {"operation_id": "OP.POST", "method": "post", "path": "/items"},
            {"operation_id": "OP.PUT", "method": "PUT", "path": "/items/1"},
            {"operation_id": "OP.PATCH", "method": "Patch", "path": "/items/1"},
            {"operation_id": "OP.DEL", "method": "delete", "path": "/items/1"},
        ]}
        idx1 = VPU.index_interface_contract(v1)
        self.assertEqual(idx1["operation_methods"], {"OP.GET": "GET", "OP.POST": "POST", "OP.PUT": "PUT", "OP.PATCH": "PATCH", "OP.DEL": "DELETE"})
        self.assertEqual(idx1["write_operations"], {"OP.POST", "OP.PUT", "OP.PATCH", "OP.DEL"})
        v2 = {"_schema": "module-7c.interface-contract.v1", "contract_version": "2", "routes": [
            {"contract_id": "IC-01", "kind": "http", "method": "post", "path_or_entrypoint": "/api/submit"},
            {"contract_id": "IC-02", "kind": "http", "method": "GET", "path_or_entrypoint": "/api/list"},
            {"contract_id": "IC-03", "kind": "http", "method": "DELETE", "path_or_entrypoint": "/api/item"},
        ], "operations": [{"contract_id": "IC-04", "transport_and_auth": {"kind": "http", "method": "patch"}}]}
        idx2 = VPU.index_interface_contract(v2)
        self.assertEqual(idx2["operation_methods"], {"IC-01": "POST", "IC-02": "GET", "IC-03": "DELETE", "IC-04": "PATCH"})
        self.assertEqual(idx2["write_operations"], {"IC-01", "IC-03", "IC-04"})
        for empty in ({}, None):
            idx0 = VPU.index_interface_contract(empty)
            self.assertEqual((idx0["operation_methods"], idx0["write_operations"]), ({}, set()))

    def test_r9_roundtrip_write_and_label_only_seeds_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            pop = _load_json(os.path.join(sdir, "experiences", "escalate-ticket-populated.json"))
            self.assertEqual(pop["coverage_type"], "task_complete")
            self.assertTrue(pop["allow_submit"])
            self.assertIn("persisted_state", pop["read"])
            self.assertEqual([s["do"] for s in pop["steps"]], ["click", "click", "reload", "expect", "shot"])
            for st in ("empty", "loading", "recoverable-error"):
                exp = _load_json(os.path.join(sdir, "experiences", f"escalate-ticket-{st}.json"))
                self.assertEqual(exp["coverage_type"], "render_only")
                self.assertNotIn("operation_ids", exp["trace"])
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (0, "pass"))

        ic_index = VPU.index_interface_contract(_load_json(CLEAN_IC))
        info = VS.ui_features(_load_json(CLEAN_SPEC), ic_index)[0]
        info.update(test_ids=[], required_labels=["Escalate ticket"], ordered_handles=[], operation_ids=["TKT.001", "TKT.002"])
        info["feature"]["entry_points"].append({"label": "Read", "page": "/tickets", "required_label": "Escalate ticket", "operation_id": "TKT.002"})
        VPW.attach_op_classification(info, ic_index)
        pop_lbl = VPW.render_state_experience(info, "populated", ic_index)
        self.assertEqual(pop_lbl["steps"][0]["do"], "click")
        self.assertEqual(VPW.check_experience_walk(pop_lbl, ("exp", info, "populated"), ic_index), [])
        empty_mixed = VPW.render_state_experience(info, "empty", ic_index)
        self.assertEqual(empty_mixed["trace"]["operation_ids"], ["TKT.002"])
        self.assertEqual(VPW.check_experience_walk(empty_mixed, ("exp", info, "empty"), ic_index), [])

    def test_r9_rejects_passive_press_missing_expect_pre_reload_and_missing_allow_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            epath = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig = _load_json(epath)
            cases = (
                ("press-only", lambda d: d.__setitem__("steps", [{"id": "s1", "do": "press", "key": "Tab"}, {"id": "s2", "do": "reload"}, {"id": "s3", "do": "expect", "read": "persisted_state", "matches": ".+"}])),
                ("missing-expect", lambda d: d.__setitem__("steps", [s for s in d["steps"] if s["do"] != "expect"])),
                ("pre-reload-expect", lambda d: d["steps"].__setitem__(slice(2, 4), [d["steps"][3], d["steps"][2]])),
                ("allow-submit-false", lambda d: d.__setitem__("allow_submit", False)),
                ("shot-only", lambda d: d.__setitem__("steps", [{"id": "s1", "do": "shot", "window": "escalate-ticket-populated"}])),
            )
            for label, mutate in cases:
                doc = copy.deepcopy(orig)
                mutate(doc)
                _write_json(epath, doc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"), label)
            rc_no_ic, rep_no_ic = self._run_check(jpath, tmp, skill_dir=sdir, ic=None)
            self.assertEqual((rc_no_ic, _rule_map(rep_no_ic)["VP.R9"]["status"]), (1, "fail"))

    def test_r9_render_only_write_fails_read_only_get_passes_and_blocked_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            pop_path = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig = _load_json(pop_path)
            ro_write = copy.deepcopy(orig)
            ro_write["coverage_type"] = "render_only"
            _write_json(pop_path, ro_write)
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"))

            blocked = copy.deepcopy(orig)
            blocked["coverage_type"] = "blocked_by_product_defect"
            blocked["steps"] = [{"id": "s1", "do": "shot", "window": "escalate-ticket-populated"}]
            _write_json(pop_path, blocked)
            rc_b, rep_b = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual((rc_b, _rule_map(rep_b)["VP.R9"]["status"]), (0, "pass"))

            empty_p = os.path.join(sdir, "experiences", "escalate-ticket-empty.json")
            empty_doc = _load_json(empty_p)
            empty_doc["trace"]["operation_ids"] = ["TKT.001"]
            _write_json(pop_path, orig)
            _write_json(empty_p, empty_doc)
            rc_e, rep_e = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual((rc_e, _rule_map(rep_e)["VP.R9"]["status"]), (1, "fail"))

            ro_dir, ro_out = os.path.join(tmp, "ro"), os.path.join(tmp, "ro-out")
            spec = _load_json(CLEAN_SPEC)
            spec["test_bindings"][0]["operation_id"] = "TKT.002"
            spec["features"][0]["entry_points"][0]["operation_id"] = "TKT.002"
            _write_json(os.path.join(ro_dir, "spec.json"), spec)
            _write_json(os.path.join(ro_dir, "interface-contract.json"), _load_json(CLEAN_IC))
            self.assertEqual(VP.main(["build", "--spec", os.path.join(ro_dir, "spec.json"), "--out-dir", ro_out, "--stamp", STAMP]), 0)
            ro_sdir = os.path.join(ro_out, "verify-ticketing")
            ro_pop = _load_json(os.path.join(ro_sdir, "experiences", "escalate-ticket-populated.json"))
            self.assertEqual(ro_pop["coverage_type"], "render_only")
            self.assertNotIn("allow_submit", ro_pop)
            self.assertNotIn("reload", [s["do"] for s in ro_pop["steps"]])
            rc_ro, rep_ro = self._run_check(os.path.join(ro_out, f"verification-pack-v1-{STAMP}.json"), tmp, skill_dir=ro_sdir)
            self.assertEqual((rc_ro, _rule_map(rep_ro)["VP.R9"]["status"]), (0, "pass"))

    def test_signed_in_review_md_includes_checklists_and_all_feature_funnels(self):
        spec, ic_doc, as_doc = _two_feature_pack_and_ic()
        with tempfile.TemporaryDirectory() as tmp:
            _write_json(os.path.join(tmp, "spec.json"), spec)
            _write_json(os.path.join(tmp, "interface-contract.json"), ic_doc)
            _write_json(os.path.join(tmp, "acceptance-suite.json"), as_doc)
            out = os.path.join(tmp, "out")
            self.assertEqual(VP.main(["build", "--spec", os.path.join(tmp, "spec.json"), "--out-dir", out, "--stamp", STAMP]), 0)
            sdir = os.path.join(out, "verify-ticketing")
            with open(os.path.join(sdir, "signed-in-review.md"), encoding="utf-8") as fh:
                md = fh.read()
            for needle in ("## Mixed-state fixture checklist", "Competing channels", "Blocked loops",
                           "## Cross-surface invariants and 3-second TTI", "<= 3000 ms",
                           "funnels/ticketing-escalate-ticket.json", "funnels/ticketing-submit-invoice.json"):
                self.assertIn(needle, md)
            jpath = os.path.join(out, f"verification-pack-v1-{STAMP}.json")
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir, ic=os.path.join(tmp, "interface-contract.json"), acc=os.path.join(tmp, "acceptance-suite.json"))
            self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (0, "pass"))

    def _build_two_feature_pack(self, tmp):
        spec, ic_doc, as_doc = _two_feature_pack_and_ic()
        spec["features"][0]["entry_points"].append({"label": "Confirm", "page": "/confirm", "ui_test_id": "confirm-escalate-btn"})
        ic_doc["ui_hooks"][1]["route_path"] = "/confirm"
        spec["features"][0]["steps"].append({"label": "Audit", "action": "Write audit", "handle_kind": "operation_id", "handle": "INV.001", "observable_result": "Logged"})
        ic_doc["ui_hooks"].append({"route_path": "/invoices", "test_id": "escalate-ticket-btn", "linked_contract_id": "INV.001"})
        ic_p, as_p, sp_p = os.path.join(tmp, "interface-contract.json"), os.path.join(tmp, "acceptance-suite.json"), os.path.join(tmp, "spec.json")
        _write_json(ic_p, ic_doc)
        _write_json(as_p, as_doc)
        _write_json(sp_p, spec)
        out = os.path.join(tmp, "out")
        self.assertEqual(VP.main(["build", "--spec", sp_p, "--out-dir", out, "--stamp", STAMP]), 0)
        return os.path.join(out, f"verification-pack-v1-{STAMP}.json"), os.path.join(out, "verify-ticketing"), (ic_p, as_p)

    def test_multi_page_build_and_step_trace_props_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir, (ic_p, as_p) = self._build_two_feature_pack(tmp)
            pop_p = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig = _load_json(pop_p)
            self.assertEqual(orig["trace"]["operation_ids"], ["TKT.001"])
            orig["steps"][0].update(operation_ids=["TKT.001"], use_case_ids=["UC01"])
            _write_json(pop_p, orig)
            rc_ok, rep_ok = self._run_check(jpath, tmp, skill_dir=sdir, ic=ic_p, acc=as_p)
            self.assertEqual((rc_ok, _rule_map(rep_ok)["VP.R9"]["status"]), (0, "pass"))

    def test_r9_rejects_compound_css_unexercised_ops_roles_traces_and_funnels(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir, (ic_p, as_p) = self._build_two_feature_pack(tmp)
            pop_p = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            inv_p = os.path.join(sdir, "experiences", "submit-invoice-populated.json")
            bypasses = (
                ("compound-css", pop_p, lambda d: d["steps"][0]["on"].__setitem__("css", '[data-testid="escalate-ticket-btn"], [data-testid="confirm-escalate-btn"]')),
                ("unexercised-op", pop_p, lambda d: d["trace"].__setitem__("operation_ids", ["TKT.001", "INV.001"])),
                ("cross-page-op", pop_p, lambda d: d["trace"].__setitem__("operation_ids", ["INV.001"])),
                ("heading-role", inv_p, lambda d: d["steps"][0]["on"].__setitem__("role", "heading")),
                ("ghost-link-role", inv_p, lambda d: d["steps"][0].__setitem__("on", {"role": "link", "name": "GHOST_LINK"})),
                ("loading-claims-tr", os.path.join(sdir, "experiences", "submit-invoice-loading.json"), lambda d: d["trace"].__setitem__("tr_ids", ["TR-4"])),
                ("empty-populated-trs", inv_p, lambda d: d["trace"].pop("tr_ids", None)),
                ("missing-retry", os.path.join(sdir, "experiences", "escalate-ticket-recoverable-error.json"), lambda d: (d["steps"][3].__setitem__("do", "shot"), d["steps"][3].pop("on", None))),
                ("bad-choices", pop_p, lambda d: d["verification"].__setitem__("first_visit", {"mode": "choices", "banner": "#b", "accept": "#a", "reject": "#r", "choice": "accept", "step": "s_reload"})),
                ("extra-funnel-stage", os.path.join(sdir, "funnels", "ticketing-escalate-ticket.json"), lambda d: d["stages"].append({**d["stages"][0], "id": "submit-invoice"})),
            )
            for label, target, mutate in bypasses:
                saved = _load_json(target)
                doc = copy.deepcopy(saved)
                mutate(doc)
                _write_json(target, doc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir, ic=ic_p, acc=as_p)
                _write_json(target, saved)
                self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"), label)

    def test_r9_reports_failure_without_crashing_on_malformed_expect_and_outcomes(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            pop_p = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig = _load_json(pop_p)
            malformed = (
                ("int-matches", lambda d: d["steps"][3].__setitem__("matches", 123)),
                ("str-actor-field", lambda d: d["verification"]["outcomes"][0]["fields"].__setitem__("actor", "not-a-dict")),
                ("str-outcome-fields", lambda d: d["verification"]["outcomes"][0].__setitem__("fields", "not-a-dict")),
                ("list-step-do", lambda d: d["steps"][0].__setitem__("do", [])),
                ("list-expect-read", lambda d: d["steps"][3].__setitem__("read", [])),
            )
            for label, mutate in malformed:
                doc = copy.deepcopy(orig)
                mutate(doc)
                _write_json(pop_p, doc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"), label)

    def _stage_vp_swap_manifest(self, tmp):
        pack = _load_json(os.path.join(SP_CLEAN_DIR, "verification-pack.json"))
        for feat in pack["features"][:2]:
            for ep in feat["entry_points"]:
                ep.pop("ui_test_id", None)
                ep.pop("required_label", None)
            for st in feat["steps"]:
                st["handle_kind"] = "none"
                st.pop("handle", None)
        orig_tr2 = dict(pack["test_bindings"][1])
        pack["test_bindings"][1] = {"test_row_id": "TR-2", "surface": "api", "operation_id": "TKT.001"}
        vp_p = os.path.join(tmp, f"verification-pack-v1-{STAMP}.json")
        ic_p, as_p = os.path.join(tmp, "interface-contract.json"), os.path.join(tmp, "acceptance-suite.json")
        _write_json(vp_p, pack)
        _write_json(ic_p, _load_json(os.path.join(SP_CLEAN_DIR, "interface-contract.json")))
        _write_json(as_p, _load_json(os.path.join(SP_CLEAN_DIR, "acceptance-suite.json")))
        manifest = {
            "_schema": "prd.change-links.v1", "project": "ticketing", "root": tmp,
            "stages": [
                {"id": "interface-contract", "skill": "prd:interface-contract", "artifacts": [{"path": ic_p, "sha256": L.sha256_file(ic_p), "kind": "baseline"}]},
                {"id": "acceptance-suite", "skill": "prd:acceptance-suite", "artifacts": [{"path": as_p, "sha256": L.sha256_file(as_p), "kind": "baseline"}]},
                {"id": "verification-pack", "skill": "prd:verification-pack", "artifacts": [{"path": vp_p, "sha256": L.sha256_file(vp_p), "kind": "baseline"}]},
            ],
            "links": [], "exceptions": [], "errors": [], "closed_changes": [],
        }
        mpath = os.path.join(tmp, "manifest.json")
        _write_json(mpath, manifest)
        return pack, orig_tr2, manifest, mpath

    def test_r4_and_apply_block_zero_handle_binding_swaps_and_first_file_folds(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack, orig_tr2, manifest, mpath = self._stage_vp_swap_manifest(tmp)
            self.assertTrue(VP.validate_apply([{"id": "VP.TB.TR-99", "action": "add", "up": ["CR-1"], "body": {"test_row_id": "TR-99", "surface": "ui", "ui_page": "/tickets"}}], mpath))
            self.assertEqual(VP.validate_apply([{"id": "VP.FT.reassign-ticket", "action": "revise", "up": ["CR-1"], "body": copy.deepcopy(pack["features"][1])}], mpath), [])
            self.assertTrue(VP.validate_apply([{"id": "VP.FT.escalate-ticket", "action": "revise", "up": ["CR-1"], "body": copy.deepcopy(pack["features"][0])}], mpath))
            swap_recs = [
                {"id": "VP.TB.TR-2", "action": "revise", "up": ["CR-1"], "body": {**orig_tr2, "operation_id": None}},
                {"id": "VP.TB.TR-4", "action": "revise", "up": ["CR-1"], "body": {"test_row_id": "TR-4", "surface": "api", "operation_id": "TKT.003", "ui_page": None, "ui_test_id": None}},
            ]
            self.assertTrue(VP.validate_apply(swap_recs, mpath))
            cr = {"_schema": "prd.change-request.v1", "id": "CR-1", "entry_stages": ["verification-pack"], "summary": "swap"}
            _write_json(os.path.join(tmp, f"change-delta-verification-pack-CR-1-{STAMP}.json"), build_delta(manifest, cr, "verification-pack", swap_recs, stamp=STAMP))
            gate = G.Gate(manifest, prd_root=PRD_ROOT)
            try:
                issues, _, _, _ = gate.run(cr, {"verification-pack"}, [tmp])
            finally:
                gate.close()
            self.assertTrue([i for i in issues if i[0] == "G2"], issues)

    def test_first_file_zero_handle_verification_pack_fails_g2(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack, _, manifest, mpath = self._stage_vp_swap_manifest(tmp)
            regen = os.path.join(tmp, "gen", f"verification-pack-v1-{STAMP}.json")
            _write_json(regen, pack)
            manifest["stages"][2]["artifacts"] = []
            _write_json(mpath, manifest)
            cr = {"_schema": "prd.change-request.v1", "id": "CR-1", "entry_stages": ["verification-pack"], "summary": "init"}
            recs = [{"id": "EFF.verification-pack.CR-1", "kind": "stage_effect", "action": "add", "up": ["CR-1"], "body": {"note": "init"}}]
            reg = [{"path": regen, "sha256": L.sha256_file(regen), "replaces": []}]
            _write_json(os.path.join(tmp, f"change-delta-verification-pack-CR-1-{STAMP}.json"), build_delta(manifest, cr, "verification-pack", recs, regenerated=reg, manifest_path=mpath, stamp=STAMP))
            gate = G.Gate(manifest, prd_root=PRD_ROOT)
            try:
                issues, _, _, _ = gate.run(cr, {"verification-pack"}, [tmp])
            finally:
                gate.close()
            self.assertTrue([i for i in issues if i[0] == "G2"], issues)


if __name__ == "__main__":
    unittest.main()
