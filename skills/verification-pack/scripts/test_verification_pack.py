"""Tests for skills/verification-pack/scripts/verification_pack.py."""
import copy
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import verification_pack as VP
import verification_skill as VS

CLEAN_DIR = os.path.join(HERE, "fixtures", "clean")
CLEAN_SPEC = os.path.join(CLEAN_DIR, "spec.json")
CLEAN_IC = os.path.join(CLEAN_DIR, "interface-contract.json")
CLEAN_AS = os.path.join(CLEAN_DIR, "acceptance-suite.json")
CLEAN_FMEA = os.path.join(CLEAN_DIR, "fmea.json")


def _load_json(path):
    with open(path) as f:
        return json.load(f)


def _write_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


def _rule_map(report):
    return {r["rule_id"]: r for r in report["rules"]}


class VerificationPackTests(unittest.TestCase):
    def _build_clean(self, tmp):
        rc = VP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", tmp, "--stamp", "20261204T120000Z"])
        self.assertEqual(rc, 0)
        return (
            os.path.join(tmp, "verification-pack-v1-20261204T120000Z.json"),
            os.path.join(tmp, "verify-ticketing"),
        )

    def _run_check(self, pack_path, tmp, **opts):
        skill_dir = opts.get("skill_dir")
        ic = opts.get("ic", CLEAN_IC)
        acc = opts.get("acc", CLEAN_AS)
        fmea = opts.get("fmea", CLEAN_FMEA)
        uc = opts.get("uc", "__default__")
        if uc == "__default__":
            uc = self._write_uc_model(tmp)
        require_upstream = opts.get("require_upstream", False)
        report_path = os.path.join(tmp, f"report-{len(os.listdir(tmp))}.json")
        argv = ["check", "--copy", pack_path, "--report", report_path]
        if skill_dir:
            argv.extend(["--skill-dir", skill_dir])
        if uc:
            argv.extend(["--upstream", f"use-cases={uc}"])
        if ic:
            argv.extend(["--upstream", f"interface-contract={ic}"])
        if acc:
            argv.extend(["--upstream", f"acceptance-suite={acc}"])
        if fmea:
            argv.extend(["--upstream", f"fmea={fmea}"])
        if require_upstream:
            argv.append("--require-upstream")
        rc = VP.main(argv)
        return rc, _load_json(report_path)

    def test_clean_build_and_check_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc, 0)
            self.assertEqual(rep["verdict"], "pass")
            self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0})

    def test_build_refuses_overwrite_and_draw_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, _ = self._build_clean(tmp)
            rc_dup = VP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", tmp, "--stamp", "20261204T120000Z"])
            self.assertEqual(rc_dup, 2)
            rc_draw = VP.main(["draw", "--copy", jpath, "--out", os.path.join(tmp, "vp-20261204T120000Z.openflow.json")])
            self.assertEqual(rc_draw, 2)

    def test_r1_rejects_proven_status_at_design_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["status"] = "proven"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["VP.R1"]["status"], "fail")

    def test_r2_catches_unbound_acceptance_row_and_missing_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["test_bindings"][0]["operation_id"] = "TKT.999"
            doc["test_bindings"] = doc["test_bindings"][:2]  # drops TR-3
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            ev = _rule_map(rep)["VP.R2.baseline"]["evidence"]
            self.assertIn("TR-1", ev)
            self.assertIn("TR-3", ev)

    def test_r3_rejects_fake_verified_verdict_at_design_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["features"][0]["sub_features"][0]["verdict"] = "VERIFIED"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            self.assertIn("VP.FT.escalate-ticket", _rule_map(rep)["VP.R3.baseline"]["evidence"])

    def test_r4_bans_css_selectors_and_undeclared_test_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["features"][0]["steps"][0]["handle"] = "div.card > button#escalate"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            self.assertIn("VP.FT.escalate-ticket", _rule_map(rep)["VP.R4.baseline"]["evidence"])

            doc2 = _load_json(jpath)
            doc2["features"][0]["steps"][0]["handle"] = "undeclared-btn"
            bad2 = os.path.join(tmp, "bad2.json")
            _write_json(bad2, doc2)
            rc2, rep2 = self._run_check(bad2, tmp, skill_dir=sdir)
            self.assertEqual(rc2, 1)
            self.assertIn("VP.FT.escalate-ticket", _rule_map(rep2)["VP.R4.baseline"]["evidence"])

    def test_r5_and_r6_catch_missing_doctor_section_and_readme_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            skill_md = os.path.join(sdir, "SKILL.md")
            with open(skill_md, encoding="utf-8") as fh:
                text = fh.read().replace("## Doctor", "## Health")
            with open(skill_md, "w", encoding="utf-8") as fh:
                fh.write(text)
            extra = os.path.join(sdir, "features", "orphan.md")
            with open(extra, "w", encoding="utf-8") as fh:
                fh.write("# Orphan\n\n## Wrong\n")
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["VP.R5"]["status"], "fail")
            self.assertEqual(_rule_map(rep)["VP.R6"]["status"], "fail")

    def test_r7_and_r8_catch_unknown_fmea_cite_and_stub_tla(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["features"][0]["gotchas"][0]["cite"]["id"] = "FM.99"
            doc["formal_verification_candidates"][0]["property"] = "---- MODULE Stub ---- INVARIANT Ok"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            self.assertIn("VP.FT.escalate-ticket", _rule_map(rep)["VP.R7.baseline"]["evidence"])
            self.assertIn("VP.FV.FM.01", _rule_map(rep)["VP.R8.baseline"]["evidence"])

    def test_apply_validates_record_ids(self):
        spec = _load_json(CLEAN_SPEC)
        good = [{"id": "VP.FT.escalate-ticket", "action": "add", "up": ["UC01"], "body": spec["features"][0]}]
        self.assertEqual(VP.validate_apply(good, None), [])
        bad = copy.deepcopy(good)
        bad[0]["id"] = "BAD.ID"
        self.assertTrue(VP.validate_apply(bad, None))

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


    def test_build_rejects_a_spec_missing_a_feature_title_and_leaves_no_file(self):
        spec = _load_json(CLEAN_SPEC)
        del spec["features"][0]["title"]
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, spec)
            out = os.path.join(tmp, "out")
            rc = VP.main(["build", "--spec", bad, "--out-dir", out, "--stamp", "20261204T120000Z"])
            self.assertEqual(rc, 2)
            self.assertEqual(os.listdir(out) if os.path.isdir(out) else [], [])
            rc = VP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", out, "--stamp", "20261204T120000Z"])
            self.assertEqual(rc, 0)

    def test_r9_emits_and_validates_front_end_agent_ux_seeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            funnel_path = os.path.join(sdir, "funnels", "ticketing-app.json")
            self.assertTrue(os.path.isfile(funnel_path))
            self.assertTrue(os.path.isfile(os.path.join(sdir, "signed-in-review.md")))
            for st in ("empty", "loading", "populated", "recoverable-error"):
                exp_path = os.path.join(sdir, "experiences", f"escalate-ticket-{st}.json")
                self.assertTrue(os.path.isfile(exp_path))
                exp = _load_json(exp_path)
                self.assertEqual(exp["status"], "proposed")
                self.assertEqual(exp["trace"]["state"], st)

            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc, 0)
            self.assertEqual(_rule_map(rep)["VP.R9"]["status"], "pass")

            # Tamper with an undeclared data-testid and confirm VP.R9 catches it.
            pop_path = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            pop = _load_json(pop_path)
            pop["steps"][0]["on"]["css"] = '[data-testid="ghost-btn"]'
            _write_json(pop_path, pop)
            rc_bad, rep_bad = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc_bad, 1)
            self.assertEqual(_rule_map(rep_bad)["VP.R9"]["status"], "fail")

    def test_r9_passes_for_backend_only_pack_without_ui_files(self):
        spec = _load_json(CLEAN_SPEC)
        spec["test_bindings"] = [b for b in spec["test_bindings"] if b["surface"] != "ui"]
        spec["features"][0]["sub_features"] = [spec["features"][0]["sub_features"][0]]
        spec["features"][0]["entry_points"] = [{"label": "Escalate API", "operation_id": "TKT.001"}]
        spec["features"][0]["steps"] = [
            {
                "label": "Call escalate API",
                "action": "POST /v1/tickets/escalate",
                "handle_kind": "operation_id",
                "handle": "TKT.001",
                "observable_result": "Returns 200 escalated",
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "backend-spec.json")
            _write_json(sp, spec)
            out = os.path.join(tmp, "out")
            rc = VP.main(["build", "--spec", sp, "--out-dir", out, "--stamp", "20261204T120000Z"])
            self.assertEqual(rc, 0)
            sdir = os.path.join(out, "verify-ticketing")
            self.assertFalse(os.path.exists(os.path.join(sdir, "funnels")))
            jpath = os.path.join(out, "verification-pack-v1-20261204T120000Z.json")
            rc_chk, rep = self._run_check(jpath, tmp, skill_dir=sdir, acc=None)
            self.assertEqual(rc_chk, 0)
            self.assertEqual(_rule_map(rep)["VP.R9"]["status"], "pass")

    def _write_uc_model(self, tmp):
        uc_dir = os.path.join(tmp, "use-cases")
        os.makedirs(uc_dir, exist_ok=True)
        model = {
            "actors": [{"id": "actor1", "name": "Dispatcher", "kind": "human"}],
            "use_cases": [{"id": "1", "actor": "actor1", "goal": "escalate a ticket"}],
            "includes": [{"id": "I1", "name": "Notify pager", "included_by": ["1"]}],
            "extends": [{"id": "E1", "condition": "Pager unavailable", "extends": ["1"]}],
        }
        _write_json(os.path.join(uc_dir, "use-case-model.json"), model)
        return uc_dir

    def _check_with_uc(self, pack_path, uc_dir):
        report_path = os.path.join(os.path.dirname(pack_path), f"uc-rep-{len(os.listdir(os.path.dirname(pack_path)))}.json")
        argv = [
            "check", "--copy", pack_path, "--report", report_path,
            "--upstream", f"interface-contract={CLEAN_IC}",
            "--upstream", f"acceptance-suite={CLEAN_AS}",
            "--upstream", f"fmea={CLEAN_FMEA}",
            "--upstream", f"use-cases={uc_dir}",
        ]
        rc = VP.main(argv)
        return rc, _load_json(report_path)

    def test_r3_validates_use_case_ids_when_use_cases_upstream_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, _ = self._build_clean(tmp)
            uc_dir = self._write_uc_model(tmp)
            for idx, spelling in enumerate(("1", "uc-01", "UC01", "UC1", "UC-1", "uc01")):
                doc = _load_json(jpath)
                doc["features"][0]["use_case_ids"] = [spelling]
                p = os.path.join(tmp, f"good-{idx}.json")
                _write_json(p, doc)
                _, rep = self._check_with_uc(p, uc_dir)
                self.assertEqual(_rule_map(rep)["VP.R3.baseline"]["status"], "pass", spelling)

    def test_r3_rejects_include_extend_and_actor_ids_with_use_cases_upstream(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, _ = self._build_clean(tmp)
            uc_dir = self._write_uc_model(tmp)
            for idx, bad in enumerate(("I1", "E1", "actor1", "UC99")):
                doc = _load_json(jpath)
                doc["features"][0]["use_case_ids"] = [bad]
                p = os.path.join(tmp, f"bad-{idx}.json")
                _write_json(p, doc)
                rc, rep = self._check_with_uc(p, uc_dir)
                self.assertEqual(rc, 1, bad)
                self.assertIn("VP.FT.escalate-ticket", _rule_map(rep)["VP.R3.baseline"]["evidence"], bad)

    def test_ux_seed_renderers_omit_empty_use_case_ids_and_tr_ids(self):
        doc = _load_json(CLEAN_SPEC)
        info = VP._ui_features(doc)[0]
        info["use_case_ids"] = []
        info["tr_ids"] = []
        funnel = VP.render_app_funnel(doc, [info])
        self.assertNotIn("use_case_ids", funnel["stages"][0])
        self.assertNotIn("tr_ids", funnel["stages"][0])
        exp = VP.render_state_experience(doc, info, "empty")
        self.assertNotIn("use_case_ids", exp["trace"])
        self.assertNotIn("tr_ids", exp["trace"])

    def test_r9_rejects_empty_use_case_ids_or_tr_ids_in_seed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            funnel_path = os.path.join(sdir, "funnels", "ticketing-app.json")
            funnel = _load_json(funnel_path)
            funnel["stages"][0]["use_case_ids"] = []
            _write_json(funnel_path, funnel)
            exp_path = os.path.join(sdir, "experiences", "escalate-ticket-empty.json")
            exp = _load_json(exp_path)
            exp["trace"]["tr_ids"] = []
            _write_json(exp_path, exp)
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["VP.R9"]["status"], "fail")

    def test_verification_skill_publish_and_inspect_roundtrip(self):
        doc = _load_json(CLEAN_SPEC)
        ic_doc = _load_json(CLEAN_IC)
        ic_index = VP.VPU.index_interface_contract(ic_doc)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "verify-ticketing")
            VS.publish(doc, dest)
            res = VS.inspect(doc, dest, ic_index)
            self.assertEqual((res.r5, res.r6, res.r9), ([], [], []))
            with self.assertRaises(VP.SC.BadInput):
                VS.publish(doc, dest)

    def test_verification_skill_inspect_without_contract_index(self):
        doc = _load_json(CLEAN_SPEC)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "verify-ticketing")
            VS.publish(doc, dest)
            res = VS.inspect(doc, dest)
            self.assertEqual((res.r5, res.r6, res.r9), ([], [], []))

    def test_verification_skill_inspect_flags_missing_funnel(self):
        doc = _load_json(CLEAN_SPEC)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "verify-ticketing")
            VS.publish(doc, dest)
            os.remove(os.path.join(dest, "funnels", "ticketing-app.json"))
            self.assertTrue(VS.inspect(doc, dest).r9)

    def test_verification_skill_inspect_flags_missing_state_experience(self):
        doc = _load_json(CLEAN_SPEC)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "verify-ticketing")
            VS.publish(doc, dest)
            os.remove(os.path.join(dest, "experiences", "escalate-ticket-empty.json"))
            self.assertTrue(VS.inspect(doc, dest).r9)

    def test_verification_skill_inspect_flags_missing_signed_in_review(self):
        doc = _load_json(CLEAN_SPEC)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "verify-ticketing")
            VS.publish(doc, dest)
            os.remove(os.path.join(dest, "signed-in-review.md"))
            self.assertTrue(VS.inspect(doc, dest).r9)

    def test_verification_skill_inspect_flags_missing_skill_md(self):
        doc = _load_json(CLEAN_SPEC)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "verify-ticketing")
            VS.publish(doc, dest)
            os.remove(os.path.join(dest, "SKILL.md"))
            self.assertTrue(VS.inspect(doc, dest).r5)

    def test_r3_reports_not_run_when_use_cases_upstream_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["features"][0]["use_case_ids"] = ["uc-99"]
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            for path in (jpath, bad):
                rc, rep = self._run_check(path, tmp, skill_dir=sdir, uc=None)
                r3_base = _rule_map(rep)["VP.R3.baseline"]
                self.assertEqual(rc, 1)
                self.assertEqual(r3_base["status"], "fail")
                self.assertTrue(r3_base.get("not_run"))

    def test_r3_loads_stamped_use_case_model_in_upstream_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            uc_dir = self._write_uc_model(tmp)
            stamped_dir = os.path.join(tmp, "uc-stamped")
            os.makedirs(stamped_dir)
            stamp = "20260110"
            stamped_file = os.path.join(stamped_dir, f"use-case-model-{stamp}.json")
            _write_json(stamped_file, _load_json(os.path.join(uc_dir, "use-case-model.json")))
            for upstream in (stamped_dir, stamped_file):
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir, uc=upstream)
                self.assertEqual(rc, 0, rep)
                self.assertEqual(_rule_map(rep)["VP.R3.baseline"]["status"], "pass")
            bad = os.path.join(tmp, "bad.json")
            bad_doc = _load_json(jpath)
            bad_doc["features"][0]["use_case_ids"] = ["uc-99"]
            _write_json(bad, bad_doc)
            rc_bad, rep_bad = self._run_check(bad, tmp, skill_dir=sdir, uc=stamped_dir)
            self.assertEqual(rc_bad, 1)
            self.assertIn("VP.FT.escalate-ticket", _rule_map(rep_bad)["VP.R3.baseline"]["evidence"])

    def test_r9_rejects_bogus_funnel_and_experience_traces_and_extra_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            fpath = os.path.join(sdir, "funnels", "ticketing-app.json")
            epath = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig_f, orig_e = _load_json(fpath), _load_json(epath)
            cases = [
                ("bad-funnel-path-uc", lambda f, _e: f["stages"][0].update(paths=["/unrelated"], use_case_ids=["uc-999"])),
                ("bad-exp-trace", lambda _f, e: e["trace"].update(tr_ids=["TR-999"], use_case_ids=["uc-999"])),
                ("empty-extra-stage", lambda f, _e: f["stages"].append({**f["stages"][0], "id": "extra-stage", "tr_ids": []})),
                ("bogus-extra-stage", lambda f, _e: f["stages"].append({**f["stages"][0], "id": "extra-stage", "paths": ["/unrelated"]})),
            ]
            for label, mutate in cases:
                fdoc, edoc = copy.deepcopy(orig_f), copy.deepcopy(orig_e)
                mutate(fdoc, edoc)
                _write_json(fpath, fdoc)
                _write_json(epath, edoc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual(rc, 1, label)
                self.assertEqual(_rule_map(rep)["VP.R9"]["status"], "fail", label)

    def test_r9_checks_single_quoted_data_testid_selectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            epath = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            edoc = _load_json(epath)
            edoc["steps"][0]["on"]["css"] = "[data-testid='ghost-btn']"
            _write_json(epath, edoc)
            rc_bad, rep_bad = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc_bad, 1)
            self.assertIn("ghost-btn", " ".join(_rule_map(rep_bad)["VP.R9"]["evidence"]))
            edoc["steps"][0]["on"]["css"] = "[data-testid='escalate-ticket-btn']"
            _write_json(epath, edoc)
            rc_ok, rep_ok = self._run_check(jpath, tmp, skill_dir=sdir)
            self.assertEqual(rc_ok, 0, rep_ok)
            self.assertEqual(_rule_map(rep_ok)["VP.R9"]["status"], "pass")

    def test_r9_handles_non_list_fields_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            fpath = os.path.join(sdir, "funnels", "ticketing-app.json")
            epath = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig_f, orig_e = _load_json(fpath), _load_json(epath)
            mutations = [
                ("scalar-stages", lambda f, _e: f.__setitem__("stages", 1)),
                ("scalar-tr-ids", lambda f, _e: f["stages"][0].__setitem__("tr_ids", 1)),
                ("scalar-uc-ids", lambda f, _e: f["stages"][0].__setitem__("use_case_ids", 1)),
                ("scalar-paths", lambda f, _e: f["stages"][0].__setitem__("paths", 1)),
                ("scalar-steps", lambda _f, e: e.__setitem__("steps", 1)),
                ("scalar-trace-tr-ids", lambda _f, e: e["trace"].__setitem__("tr_ids", 1)),
                ("scalar-trace-uc-ids", lambda _f, e: e["trace"].__setitem__("use_case_ids", 1)),
            ]
            for label, mutate in mutations:
                fdoc, edoc = copy.deepcopy(orig_f), copy.deepcopy(orig_e)
                mutate(fdoc, edoc)
                _write_json(fpath, fdoc)
                _write_json(epath, edoc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual(rc, 1, label)
                self.assertEqual(_rule_map(rep)["VP.R9"]["status"], "fail", label)


    def test_non_slash_ui_pages_and_zero_handle_deltas_fail_every_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            for idx, bad_page in enumerate(("board", "https://ticketing.example/tickets", "//foo")):
                spec = _load_json(CLEAN_SPEC)
                spec["features"][0]["entry_points"][0]["page"] = bad_page
                sub = os.path.join(tmp, f"p{idx}")
                os.makedirs(sub)
                sp, out = os.path.join(sub, "bad.json"), os.path.join(sub, "out")
                _write_json(sp, spec)
                self.assertEqual(VP.main(["build", "--spec", sp, "--out-dir", out, "--stamp", "20261204T120000Z"]), 2)
                self.assertEqual(os.listdir(out) if os.path.isdir(out) else [], [])
                self.assertEqual(VP.main(["export", "--copy", sp, "--out-dir", out]), 2)
                self.assertTrue(VP.validate_apply([{"id": "VP.FT.escalate-ticket", "action": "revise", "up": ["UC01"], "body": spec["features"][0]}], None))
                rc, rep = self._run_check(sp, tmp, skill_dir=None)
                self.assertEqual((rc, _rule_map(rep)["VP.R1"]["status"]), (1, "fail"))
            spec0 = _load_json(CLEAN_SPEC)
            feat = copy.deepcopy(spec0["features"][0])
            feat["id"], feat["slug"] = "VP.FT.pickup-diversion", "pickup-diversion"
            feat["sub_features"] = [{"id": "divert", "description": "Divert", "test_row_ids": ["TR-1"], "verdict": "NOT_YET_VERIFIED"}]
            feat["entry_points"] = [{"label": "Pickup diversion", "page": "/pickup-diversion"}]
            feat["steps"] = [{"label": "View", "action": "Open page", "handle_kind": "none", "handle": None, "observable_result": "Visible"}]
            spec0["features"] = [feat]
            sp0, out0 = os.path.join(tmp, "bad.json"), os.path.join(tmp, "out-zero")
            _write_json(sp0, spec0)
            self.assertEqual(VP.main(["build", "--spec", sp0, "--out-dir", out0, "--stamp", "20261204T120000Z"]), 2)
            self.assertEqual(os.listdir(out0) if os.path.isdir(out0) else [], [])
            self.assertEqual(VP.main(["export", "--copy", sp0, "--out-dir", out0]), 2)
            self.assertEqual(os.listdir(out0) if os.path.isdir(out0) else [], [])
            probs = VP.validate_apply([{"id": "VP.FT.pickup-diversion", "action": "add", "up": ["UC01"], "body": feat}], None)
            self.assertTrue(any("VP.FT.pickup-diversion" in p for p in probs))
            rc0, rep0 = self._run_check(sp0, tmp, skill_dir=None, acc=None)
            self.assertEqual(rc0, 1)
            self.assertIn("VP.FT.pickup-diversion", _rule_map(rep0)["VP.R4.baseline"]["evidence"])

    def test_r9_rejects_passive_populated_and_invalid_persisted_save_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, sdir = self._build_clean(tmp)
            epath = os.path.join(sdir, "experiences", "escalate-ticket-populated.json")
            orig = _load_json(epath)
            pfields = orig["verification"]["outcomes"][0]["fields"]
            cases = (
                ("shot-only", [{"id": "s1", "do": "shot", "window": "escalate-ticket-populated"},
                               {"id": "s_expect", "do": "expect", "read": "outcome", "matches": "\\S"}],
                 [{"step": "s1", "kind": "state", "fields": {"outcome": {"css": "body", "value": "BIND_ON_FIRST_BOOT"}}}]),
                ("press-tab-only", [{"id": "s1", "do": "press", "key": "Tab"}, {"id": "s_reload", "do": "reload"},
                                    {"id": "s_expect", "do": "expect", "read": "outcome", "matches": "\\S"}], None),
                ("type-persisted-save", [{"id": "s1", "do": "type", "on": {"css": '[data-testid="escalate-ticket-btn"]'}, "text": "hi"},
                                         {"id": "s_reload", "do": "reload"}, {"id": "s_expect", "do": "expect", "read": "outcome", "matches": "\\S"}],
                 [{"step": "s_reload", "kind": "persisted", "save": "s1", "fields": pfields}]),
                ("select-persisted-save", [{"id": "s1", "do": "select", "on": {"css": '[data-testid="escalate-ticket-btn"]'}, "value": "high"},
                                           {"id": "s_reload", "do": "reload"}, {"id": "s_expect", "do": "expect", "read": "outcome", "matches": "\\S"}],
                 [{"step": "s_reload", "kind": "persisted", "save": "s1", "fields": pfields}]),
            )
            for label, steps, outcomes in cases:
                doc = copy.deepcopy(orig)
                doc["steps"] = steps
                if outcomes is not None:
                    doc["verification"]["outcomes"] = outcomes
                _write_json(epath, doc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"), label)

    def test_r9_enforces_window_diff_goals_expects_themes_and_stage_funnels(self):
        cases = (
            ("divergent-goal", "experiences/escalate-ticket-loading.json", lambda d: d.__setitem__("goal", "Different goal.")),
            ("missing-empty-expect", "experiences/escalate-ticket-empty.json", lambda d: d.__setitem__("steps", [s for s in d["steps"] if s["do"] != "expect"])),
            ("drop-pre-retry-expect", "experiences/escalate-ticket-recoverable-error.json", lambda d: d["steps"].pop(1)),
            ("empty-themes", "experiences/escalate-ticket-populated.json", lambda d: d["verification"].__setitem__("themes", [])),
            ("unknown-theme", "experiences/escalate-ticket-populated.json", lambda d: d["verification"].__setitem__("themes", ["sepia"])),
            ("unknown-extra-prop", "experiences/escalate-ticket-populated.json", lambda d: d["verification"].__setitem__("extra_flag", True)),
            ("missing-stage-funnel", "funnels/ticketing-escalate-ticket.json", None),
        )
        for label, rel, mutate in cases:
            with tempfile.TemporaryDirectory() as tmp:
                jpath, sdir = self._build_clean(tmp)
                target = os.path.join(sdir, rel)
                if mutate is None:
                    os.remove(target)
                else:
                    doc = _load_json(target)
                    mutate(doc)
                    _write_json(target, doc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"), label)

    def test_r9_rejects_wrong_page_partial_step_and_non_boundary_traces(self):
        cases = (
            ("wrong-page-tr2", "experiences/escalate-ticket-populated.json", lambda d: d.__setitem__("path", "/archive")),
            ("missing-confirm-step", "experiences/escalate-ticket-populated.json",
             lambda d: (d.__setitem__("steps", [s for s in d["steps"] if s["id"] != "s2"]),
                        d["verification"]["outcomes"][0].__setitem__("save", "s1"))),
            ("passive-empty-claims-tr2", "experiences/escalate-ticket-empty.json", lambda d: d["trace"].__setitem__("tr_ids", ["TR-2"])),
            ("non-boundary-tr3", "experiences/escalate-ticket-populated.json", lambda d: d["trace"]["tr_ids"].append("TR-3")),
        )
        for label, rel, mutate in cases:
            with tempfile.TemporaryDirectory() as tmp:
                jpath, sdir = self._build_clean(tmp)
                target = os.path.join(sdir, rel)
                doc = _load_json(target)
                mutate(doc)
                _write_json(target, doc)
                rc, rep = self._run_check(jpath, tmp, skill_dir=sdir)
                self.assertEqual((rc, _rule_map(rep)["VP.R9"]["status"]), (1, "fail"), label)

    def test_required_label_ui_feature_passes_v2_contract_and_checks(self):
        ic_v2 = {
            "_schema": "module-7c.interface-contract.v1", "contract_version": "2",
            "routes": [{"contract_id": "INV.001", "kind": "http", "method": "POST", "path_or_entrypoint": "/v1/invoices"}],
            "ui_hooks": [{"route_path": "/invoices", "label": "Submit invoice", "linked_contract_id": "INV.001"}],
        }
        spec = _load_json(CLEAN_SPEC)
        spec["test_bindings"] = [
            {"test_row_id": "TR-1", "surface": "api", "operation_id": "INV.001"},
            {"test_row_id": "TR-2", "surface": "ui", "ui_page": "/invoices", "required_label": "Submit invoice"},
            {"test_row_id": "TR-3", "surface": "non_boundary", "disposition": "Unit check only."},
        ]
        feat = spec["features"][0]
        feat["entry_points"] = [{"label": "Invoices page", "page": "/invoices", "required_label": "Submit invoice", "operation_id": "INV.001"}]
        feat["steps"] = [{"label": "Submit", "action": "Activate Submit invoice", "handle_kind": "required_label",
                          "handle": "Submit invoice", "observable_result": "Invoice saved"}]
        with tempfile.TemporaryDirectory() as tmp:
            ic_path, sp_path, out = os.path.join(tmp, "interface-contract.json"), os.path.join(tmp, "spec.json"), os.path.join(tmp, "out")
            _write_json(ic_path, ic_v2)
            _write_json(sp_path, spec)
            self.assertEqual(VP.main(["build", "--spec", sp_path, "--out-dir", out, "--stamp", "20261204T120000Z"]), 0)
            jpath, sdir = os.path.join(out, "verification-pack-v1-20261204T120000Z.json"), os.path.join(out, "verify-ticketing")
            rc, rep = self._run_check(jpath, tmp, skill_dir=sdir, ic=ic_path)
            self.assertEqual(rc, 0, rep)
            for rid in ("VP.R2.baseline", "VP.R4.baseline", "VP.R9"):
                self.assertEqual(_rule_map(rep)[rid]["status"], "pass", rid)
            pop = _load_json(os.path.join(sdir, "experiences", "escalate-ticket-populated.json"))
            self.assertEqual(pop["steps"][0]["on"], {"role": "button", "name": "Submit invoice"})
            self.assertTrue(os.path.isfile(os.path.join(sdir, "funnels", "ticketing-escalate-ticket.json")))


if __name__ == "__main__":
    unittest.main()
