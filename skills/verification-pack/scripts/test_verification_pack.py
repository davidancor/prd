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

    def _run_check(self, pack_path, tmp, skill_dir=None, ic=CLEAN_IC, acc=CLEAN_AS, fmea=CLEAN_FMEA, require_upstream=False):
        report_path = os.path.join(tmp, f"report-{len(os.listdir(tmp))}.json")
        argv = ["check", "--copy", pack_path, "--report", report_path]
        if skill_dir:
            argv.extend(["--skill-dir", skill_dir])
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
            text = open(skill_md).read().replace("## Doctor", "## Health")
            open(skill_md, "w").write(text)
            extra = os.path.join(sdir, "features", "orphan.md")
            open(extra, "w").write("# Orphan\n\n## Wrong\n")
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
                text = open(fpath, errors="ignore").read()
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


if __name__ == "__main__":
    unittest.main()
