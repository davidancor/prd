"""Tests for skills/slice-plans/scripts/slice_plans.py."""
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

import slice_plans as SP

CLEAN_SPEC = os.path.join(HERE, "fixtures", "clean", "spec.json")
VP_CLEAN_DIR = os.path.normpath(os.path.join(SKILL_DIR, "..", "verification-pack", "scripts", "fixtures", "clean"))
CLEAN_VP = os.path.join(VP_CLEAN_DIR, "spec.json")
CLEAN_AS = os.path.join(VP_CLEAN_DIR, "acceptance-suite.json")


def _load_json(path):
    with open(path) as f:
        return json.load(f)


def _write_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


def _rule_map(report):
    return {r["rule_id"]: r for r in report["rules"]}


class SlicePlansTests(unittest.TestCase):
    def _build_clean(self, tmp):
        rc = SP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", tmp, "--stamp", "20261204T120000Z"])
        self.assertEqual(rc, 0)
        return (
            os.path.join(tmp, "slice-plans-v1-20261204T120000Z.json"),
            os.path.join(tmp, "BUILD-PLAN-20261204T120000Z.md"),
        )

    def _run_check(self, plan_path, tmp, **opts):
        md_path = opts.get("md_path")
        vp = opts.get("vp", CLEAN_VP)
        acc = opts.get("acc", CLEAN_AS)
        report_path = os.path.join(tmp, f"report-{len(os.listdir(tmp))}.json")
        argv = ["check", "--copy", plan_path, "--report", report_path]
        if md_path:
            argv.extend(["--markdown", md_path])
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
            self.assertEqual(rc, 0)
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
            doc["slices"][1]["acceptance_test_ids"] = ["TR-1", "TR-2"]  # drops TR-3
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            ev = " ".join(_rule_map(rep)["SP.R7"]["evidence"])
            self.assertIn("orphan feature: escalate-ticket", ev)
            self.assertIn("orphan test_row: TR-3", ev)

    def test_apply_and_draw(self):
        spec = _load_json(CLEAN_SPEC)
        good = [{"id": "SL.1", "action": "add", "up": ["UC01"], "body": spec["slices"][1]}]
        self.assertEqual(SP.validate_apply(good, None), [])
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
            rc = SP.main(["build", "--spec", bad, "--out-dir", out, "--stamp", "20261204T120000Z"])
            self.assertEqual(rc, 2)
            self.assertEqual(os.listdir(out) if os.path.isdir(out) else [], [])
            rc = SP.main(["build", "--spec", CLEAN_SPEC, "--out-dir", out, "--stamp", "20261204T120000Z"])
            self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
