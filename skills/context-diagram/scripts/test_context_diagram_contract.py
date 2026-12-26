"""Contract tests for skills/context-diagram/scripts/context_diagram.py (prd.context-model.v1)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "context_diagram.py"
CHANGE_SCRIPTS = HERE.parents[1] / "change" / "scripts"
for _p in (str(HERE), str(CHANGE_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import context_diagram as CD  # noqa: E402
import stage_contract as SC  # noqa: E402

EXTERNALS = (
    ("sender", "Business sender", "person"),
    ("bank-api", "Bank API", "system"),
    ("carrier", "Partner carrier", "organization"),
    ("customs", "Customs authority", "regulator"),
    ("address-db", "City address registry", "data"),
    ("warehouse", "Fulfillment hub", "organization"),
)


def clean_model() -> dict:
    externals = [
        {"id": eid, "name": name, "kind": kind, "source": f"brief.md:{10 + i}"}
        for i, (eid, name, kind) in enumerate(EXTERNALS)
    ]
    interactions = []
    for eid, _, _ in EXTERNALS:
        interactions.append(
            {"id": f"IFX.{eid}.1", "external_id": eid, "label": "sends a request", "dir": "in"}
        )
        interactions.append(
            {"id": f"IFX.{eid}.2", "external_id": eid, "label": "returns a reply", "dir": "out"}
        )
    return {
        "_schema": "prd.context-model.v1",
        "system": {"name": "Parcel service", "source": "brief.md:3"},
        "externals": externals,
        "interactions": interactions,
    }


class RulesPartition(unittest.TestCase):
    """Metadata and rule partition checks that do not require executing check/draw."""

    def test_rules_and_no_rule_partition_all_34_g1_rows(self):
        all_rows = {f"CTX.R{n:02d}" for n in range(1, 35)}
        self.assertEqual(set(CD.RULES) & set(CD.NO_RULE), set())
        self.assertEqual(set(CD.RULES) | set(CD.NO_RULE), all_rows)
        self.assertEqual(len(CD.RULES), 19)
        self.assertEqual(len(CD.JSON_RULE_FNS), 14)
        self.assertEqual(len(CD.VISUAL_RULES), 5)
        self.assertEqual(len(CD.NO_RULE), 15)
        for rid, reason in CD.NO_RULE.items():
            self.assertTrue(isinstance(reason, str) and reason.strip(), rid)

    def test_apply_record_shape_accepts_canonical_ids_without_canvas(self):
        good = [
            {"id": "SYS.name", "action": "revise", "up": ["CR-1"], "body": {"value": "Parcel"}},
            {"id": "SYS.source", "action": "revise", "up": ["CR-1"], "body": {"value": "brief.md:3"}},
            {"id": "CTX.partner-hub", "action": "add", "up": ["CR-1"], "body": {"name": "Partner hub", "kind": "organization"}},
            {"id": "IFX.partner-hub.1", "action": "add", "up": ["CR-1"], "body": {"label": "sends status", "dir": "in"}},
            {"id": "EFF.context-diagram.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"], "body": {"note": "none"}},
        ]
        self.assertEqual(CD.contract_apply(good, None), [])

    def test_apply_record_shape_rejects_bad_ids(self):
        for bad_id in ("SYS.other", "CTX.Bad_Case", "IFX.sender.abc", "sender"):
            rec = [{"id": bad_id, "action": "add", "up": ["CR-1"], "body": {}}]
            self.assertTrue(CD.contract_apply(rec, None), bad_id)


class ContextDiagramContract(unittest.TestCase):
    """End-to-end CLI contract checks for apply, check, and draw."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def _write_copy(self, model: dict, changed: list[str] | None = None) -> Path:
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        (folder / "context-model.json").write_text(json.dumps(model, indent=1) + "\n")
        if changed is not None:
            (folder / "merge-provenance.json").write_text(json.dumps({"change_records": changed}))
        return folder

    def _run_check(self, model: dict, changed: list[str] | None = None, drawing: Path | None = None) -> tuple[int, dict, dict[str, dict]]:
        copy_dir = self._write_copy(model, changed)
        report_path = copy_dir / "out" / "report.json"
        cmd = [sys.executable, str(SCRIPT), "check", "--copy", str(copy_dir), "--report", str(report_path)]
        if drawing is not None:
            cmd += ["--drawing", str(drawing)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        doc = json.loads(report_path.read_text())
        self.assertEqual(SC.report_problems(doc), [])
        return proc.returncode, doc, {r["rule_id"]: r for r in doc["rules"]}

    def _failed(self, rules: dict[str, dict], rid: str) -> list[dict]:
        return [r for r in (rules.get(rid), rules.get(rid + ".baseline")) if r and r["status"] == "fail"]

    def test_clean_model_passes_all_json_rules_and_marks_visual_rules_not_run_without_drawing(self):
        _, _, rules = self._run_check(clean_model())
        for rid in CD.JSON_RULE_FNS:
            self.assertEqual(self._failed(rules, rid), [], rid)
        for rid, rclass in CD.VISUAL_RULES.items():
            key = rid + ".baseline" if rclass == "record" else rid
            self.assertTrue(rules[key].get("not_run"), key)
            self.assertIn("--drawing", rules[key]["evidence"][0])
        for rule in rules.values():
            self.assertEqual(rule["guide_row"], rule["rule_id"].removesuffix(".baseline"))

    def test_each_json_rule_fails_when_violated(self):
        def set_ext(m: dict, idx: int, **kw) -> None:
            m["externals"][idx].update(kw)

        def set_it(m: dict, idx: int, **kw) -> None:
            m["interactions"][idx].update(kw)

        def drop_interactions(m: dict, eid: str) -> None:
            m["interactions"] = [it for it in m["interactions"] if it["external_id"] != eid]

        def add_interactions(m: dict, eid: str, count: int) -> None:
            for n in range(count):
                m["interactions"].append({"id": f"IFX.{eid}.x{n}", "external_id": eid, "label": f"extra call {n}", "dir": "in"})

        mutations = {
            "CTX.R07": lambda m: set_ext(m, 0, id=" "),
            "CTX.R08": lambda m: set_ext(m, 1, id="Bank_API"),
            "CTX.R09": lambda m: set_ext(m, 0, name=""),
            "CTX.R10": lambda m: set_ext(m, 0, kind="vendor"),
            "CTX.R11": lambda m: drop_interactions(m, "sender"),
            "CTX.R12": lambda m: set_it(m, 0, label=""),
            "CTX.R13": lambda m: set_it(m, 0, dir="sideways"),
            "CTX.R17": lambda m: add_interactions(m, "sender", 2),
            "CTX.R18": lambda m: set_it(m, 0, label="Sends A Request"),
            "CTX.R19": lambda m: m["externals"].pop(),
            "CTX.R20": lambda m: set_it(m, 0, label="interacts with system"),
            "CTX.R23": lambda m: set_ext(m, 1, name="Business sender"),
            "CTX.R24": lambda m: [e.update(kind="system") for e in m["externals"]],
            "CTX.R25": lambda m: set_ext(m, 0, name="Users"),
        }
        self.assertEqual(set(mutations), set(CD.JSON_RULE_FNS))
        for rid, mutate in mutations.items():
            with self.subTest(rule=rid):
                m = copy.deepcopy(clean_model())
                mutate(m)
                _, _, rules = self._run_check(m)
                self.assertTrue(self._failed(rules, rid), f"{rid} did not fail")

    def test_record_failures_split_between_open_change_and_baseline(self):
        m = clean_model()
        m["externals"][0]["name"] = ""
        _, _, rules = self._run_check(m, changed=["sender"])
        self.assertEqual((rules["CTX.R09"]["status"], rules["CTX.R09"]["evidence"]), ("fail", ["sender"]))
        self.assertEqual(rules["CTX.R09.baseline"]["status"], "pass")

        _, _, rules_other = self._run_check(m, changed=["bank-api"])
        self.assertEqual(rules_other["CTX.R09"]["status"], "pass")
        self.assertEqual(rules_other["CTX.R09.baseline"]["evidence"], ["sender"])

    def test_blocked_rules_report_not_run(self):
        m = clean_model()
        m["interactions"] = []
        for ext in m["externals"]:
            ext["kind"] = "unknown"
        _, _, rules = self._run_check(m)
        for key in ("CTX.R12.baseline", "CTX.R13.baseline", "CTX.R25.baseline"):
            self.assertTrue(rules[key].get("not_run"), key)

    def test_draw_and_check_with_drawing_pass_and_detect_visual_breakage(self):
        copy_dir = self._write_copy(clean_model())
        drawing = self.tmp / "context-diagram-20261226T000000Z.openflow.json"
        draw_proc = subprocess.run(
            [sys.executable, str(SCRIPT), "draw", "--copy", str(copy_dir), "--out", str(drawing), "--viewer", "none"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(draw_proc.returncode, 0, draw_proc.stderr)
        scene = json.loads(drawing.read_text())
        self.assertEqual(scene["source_sha256"], SC.copy_sha256(str(copy_dir)))
        self.assertTrue(scene.get("pages"))

        code, _, rules = self._run_check(clean_model(), drawing=drawing)
        self.assertEqual(code, 0, {k: v["evidence"] for k, v in rules.items() if v["status"] == "fail"})

        broken = copy.deepcopy(scene)
        for node in broken["pages"][0].get("nodes", []):
            label = ((node.get("content") or {}).get("label") or "").strip().lower()
            if node.get("kind") == "frame" and label == "the system":
                node["content"]["label"] = "WRONG SYSTEM"
        bad_drawing = self.tmp / "broken-context.openflow.json"
        bad_drawing.write_text(json.dumps(broken))
        _, _, bad_rules = self._run_check(clean_model(), drawing=bad_drawing)
        self.assertTrue(self._failed(bad_rules, "CTX.R22"))

    def test_stale_drawing_source_sha256_fails_r15_while_synthetic_passes(self):
        copy_dir = self._write_copy(clean_model())
        drawing = self.tmp / "context-diagram-20261226T000001Z.openflow.json"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "draw", "--copy", str(copy_dir), "--out", str(drawing), "--viewer", "none"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        modified = clean_model()
        modified["externals"][0]["name"] = "Sender Co"
        code, _, rules = self._run_check(modified, drawing=drawing)
        self.assertEqual(code, 1)
        self.assertTrue(self._failed(rules, "CTX.R15"))
        self.assertIn("does not match copy_sha256", rules["CTX.R15"]["evidence"][0])

        synthetic = json.loads(drawing.read_text())
        synthetic.pop("source_sha256", None)
        syn_path = self.tmp / "synthetic-context.openflow.json"
        syn_path.write_text(json.dumps(synthetic))
        syn_code, _, _ = self._run_check(modified, drawing=syn_path)
        self.assertEqual(syn_code, 0)

    def test_duplicate_interaction_id_fails_r23_and_idless_synthesis_passes(self):
        dup = clean_model()
        dup["interactions"].insert(1, {**dup["interactions"][0], "label": "submits a duplicate key"})
        code, _, rules = self._run_check(dup)
        self.assertEqual(code, 1)
        self.assertTrue(self._failed(rules, "CTX.R23"))
        self.assertTrue(any("IFX.sender.1" in e for e in rules["CTX.R23"]["evidence"]))

        idless = clean_model()
        idless["interactions"].append({"external_id": "sender", "label": "asks for a refund", "dir": "in"})
        _, _, idless_rules = self._run_check(idless)
        for rid in CD.JSON_RULE_FNS:
            self.assertEqual(self._failed(idless_rules, rid), [], rid)

    def test_cli_apply_writes_delta_without_canvas_and_rejects_bad_id(self):
        manifest = self.tmp / "change-links-p-20261226T000000Z.json"
        manifest.write_text(json.dumps({"_schema": "prd.change-links.v1", "root": str(self.tmp), "stages": [], "links": []}))
        cr = self.tmp / "change-request-CR-9-20261226T000000Z.json"
        cr.write_text(json.dumps({"_schema": "prd.change-request.v1", "id": "CR-9", "entry_stages": ["context-diagram"]}))
        recs = self.tmp / "records.json"
        recs.write_text(json.dumps([
            {"id": "CTX.partner", "action": "add", "up": ["CR-9"], "body": {"name": "Partner", "kind": "organization"}},
        ]))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "apply", "--manifest", str(manifest), "--cr", "CR-9",
             "--records", str(recs), "--out-dir", str(self.tmp)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(list(self.tmp.glob("change-delta-context-diagram-CR-9-*.json")))

        bad_recs = self.tmp / "bad-records.json"
        bad_recs.write_text(json.dumps([{"id": "NOT_VALID", "action": "add", "up": ["CR-9"], "body": {}}]))
        bad_proc = subprocess.run(
            [sys.executable, str(SCRIPT), "apply", "--manifest", str(manifest), "--cr", "CR-9",
             "--records", str(bad_recs), "--out-dir", str(self.tmp)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad_proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
