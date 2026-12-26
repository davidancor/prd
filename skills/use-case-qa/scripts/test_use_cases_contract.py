"""Contract tests for skills/use-case-qa/scripts/use_cases.py (prd.use-case-model.v1)."""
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
SCRIPT = HERE / "use_cases.py"
CHANGE_SCRIPTS = HERE.parents[1] / "change" / "scripts"
for _p in (str(HERE), str(CHANGE_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stage_contract as SC  # noqa: E402
import use_cases as UC  # noqa: E402


def clean_context() -> dict:
    return {
        "_schema": "prd.context-model.v1",
        "system": {"name": "Parcel service", "source": "brief.md:3"},
        "externals": [
            {"id": "sender", "name": "Business sender", "kind": "person", "source": "brief.md:10"},
            {"id": "carrier", "name": "Partner carrier", "kind": "organization", "source": "brief.md:12"},
        ],
        "interactions": [
            {"id": "IFX.sender.1", "external_id": "sender", "label": "submits a parcel", "dir": "in"},
            {"id": "IFX.carrier.1", "external_id": "carrier", "label": "confirms delivery", "dir": "in"},
        ],
    }


def _clean_actors() -> list[dict]:
    return [
        {"id": "sender", "name": "Business sender", "kind": "human", "status": "built", "external_id": "sender", "source": "brief.md:10"},
        {"id": "carrier", "name": "Partner carrier", "kind": "external-system", "status": "built", "external_id": "carrier", "source": "brief.md:12"},
    ]


def _clean_use_cases() -> list[dict]:
    return [
        {"id": "uc-01", "actor": "sender", "goal": "submits a parcel order", "pre": ["The recipient address exists"],
         "post": ["The parcel is labelled"], "status": "built", "source": "brief.md:20", "derivation": "context_diagram_derived", "secondary_actors": ["carrier"]},
        {"id": "uc-02", "actor": "sender", "goal": "tracks parcel delivery status", "pre": ["The parcel is labelled"],
         "post": ["Tracking status is displayed"], "status": "built", "source": "brief.md:24"},
        {"id": "uc-03", "actor": "carrier", "goal": "records parcel handover scan", "pre": ["The parcel is labelled"],
         "post": ["Handover scan is stored"], "status": "built", "source": "brief.md:28"},
    ]


def clean_model() -> dict:
    return {
        "_schema": "prd.use-case-model.v1",
        "actors": _clean_actors(),
        "use_cases": _clean_use_cases(),
        "includes": [
            {"id": "I1", "name": "Validate recipient address", "included_by": ["uc-01"], "source": "brief.md:30"},
            {"id": "I2", "name": "Log parcel audit event", "included_by": ["*"], "scope": "every parcel event", "source": "brief.md:32"},
        ],
        "extends": [
            {"id": "E1", "condition": "The address check fails", "extends": ["uc-01"], "behavior": "Prompt for corrected address", "kind": "operating", "source": "brief.md:35"},
        ],
        "external_facts": [{"id": "FACT.recipient-address", "text": "The recipient address exists"}],
    }


def _add_ucs(m: dict, count: int) -> None:
    for n in range(10, 10 + count):
        m["use_cases"].append({
            "id": f"uc-{n:02d}", "actor": "sender", "goal": f"performs task {n}",
            "pre": [], "post": [], "status": "built", "source": "brief.md:99",
        })


def _json_rule_mutations() -> dict:
    return {
        "UC.R01": lambda m, c: m["use_cases"][0].update(id=" "),
        "UC.R02": lambda m, c: m["use_cases"][0].update(goal="", name=""),
        "UC.R04": lambda m, c: m["use_cases"][0].update(actor="ghost"),
        "UC.R07": lambda m, c: m["use_cases"][0].update(pre=["Unmatched condition"]),
        "UC.R08": lambda m, c: m["use_cases"][0].update(post="not a list"),
        "UC.R14": lambda m, c: m["use_cases"][0].update(status="done"),
        "UC.R17": lambda m, c: m["use_cases"][0].update(uc_id="bad"),
        "UC.R18": lambda m, c: _add_ucs(m, 97),
        "UC.R19": lambda m, c: m["use_cases"][0].update(id="uc-9999"),
        "UC.R29": lambda m, c: m["actors"][0].update(kind="database"),
        "UC.R30": lambda m, c: m["use_cases"][0].update(goal="g" * 121),
        "UC.R31": lambda m, c: m["use_cases"].pop(),
        "UC.R35": lambda m, c: m["use_cases"].append(copy.deepcopy(m["use_cases"][0])),
        "UC.R36": lambda m, c: m["actors"].append({**copy.deepcopy(m["actors"][0]), "id": "sender2"}),
        "UC.R37": lambda m, c: m["use_cases"][0].update(source=""),
        "UC.R38": lambda m, c: m["use_cases"][0].update(derivation="guess"),
        "UC.R39": lambda m, c: m["use_cases"][0].update(secondary_actors="carrier"),
        "UC.R40": lambda m, c: m["includes"][0].update(included_by=["uc-99"]),
        "UC.R41": lambda m, c: m["extends"][0].update(kind="invalid"),
        "UC.R44": lambda m, c: c["externals"].append({"id": "auditor", "name": "Auditor", "kind": "regulator"}),
        "UC.R45": lambda m, c: m["actors"][0].update(id="stranger", name="Stranger", external_id="stranger")
        or m["use_cases"][0].update(actor="stranger"),
    }


class RulesPartition(unittest.TestCase):
    """Metadata and rule partition checks that do not require executing check/draw."""

    def test_rules_and_no_rule_partition_all_47_g1_rows(self):
        all_rows = {f"UC.R{n:02d}" for n in range(1, 48)}
        self.assertEqual(set(UC.RULES) & set(UC.NO_RULE), set())
        self.assertEqual(set(UC.RULES) | set(UC.NO_RULE), all_rows)
        self.assertEqual(len(UC.RULES), 23)
        self.assertEqual(len(UC.JSON_RULE_FNS), 21)
        self.assertEqual(len(UC.VISUAL_RULES), 2)
        self.assertEqual(len(UC.NO_RULE), 24)
        for rid, reason in UC.NO_RULE.items():
            self.assertTrue(isinstance(reason, str) and reason.strip(), rid)

    def test_apply_record_shape_accepts_canonical_ids_without_canvas(self):
        good = [
            {"id": "ACT.sender", "action": "add", "up": ["CR-1"], "body": {"name": "Sender", "kind": "human"}},
            {"id": "uc-04", "action": "add", "up": ["CR-1"], "body": {"actor": "sender", "goal": "cancels a parcel"}},
            {"id": "I3", "action": "add", "up": ["CR-1"], "body": {"name": "Check cutoff", "included_by": ["uc-04"]}},
            {"id": "E2", "action": "add", "up": ["CR-1"], "body": {"condition": "Late", "extends": ["uc-04"], "kind": "user"}},
            {"id": "FACT.cutoff-time", "action": "add", "up": ["CR-1"], "body": {"text": "Cutoff is 18:00"}},
            {"id": "EFF.use-cases.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"], "body": {"note": "none"}},
        ]
        self.assertEqual(UC.contract_apply(good, None), [])

    def test_apply_record_shape_rejects_bad_ids(self):
        for bad_id in ("ACT.Bad", "UC01", "INC1", "EXT1", "BAD.id", "FACT.1bad", "FACT.Bad", "sender-account"):
            rec = [{"id": bad_id, "action": "add", "up": ["CR-1"], "body": {}}]
            self.assertTrue(UC.contract_apply(rec, None), bad_id)
        good_fact = [{"id": "FACT.new_fact", "action": "add", "up": ["CR-1"], "body": {"text": "New"}}]
        self.assertEqual(UC.contract_apply(good_fact, None), [])
        bad_body = [{"id": "FACT.new_fact", "action": "add", "up": ["CR-1"], "body": {"id": "bare", "text": "New"}}]
        self.assertTrue(UC.contract_apply(bad_body, None))
        stages = json.loads((HERE.parents[1] / "change" / "stages.json").read_text())
        fact_target = next(t for t in stages["merge_targets"]["use-cases"] if t.get("pointer") == "/external_facts")
        self.assertEqual(fact_target["ids"], r"^FACT\.[a-z][a-z0-9_-]*$")


class UseCasesContract(unittest.TestCase):
    """End-to-end CLI contract checks for apply, check, and draw."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def _write_dir(self, filename: str, doc: dict, changed: list[str] | None = None) -> Path:
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        (folder / filename).write_text(json.dumps(doc, indent=1) + "\n")
        if changed is not None:
            (folder / "merge-provenance.json").write_text(json.dumps({"change_records": changed}))
        return folder

    def _run_check(
        self,
        model: dict,
        context: dict | None = None,
        **opts: object,
    ) -> tuple[int, dict, dict[str, dict]]:
        changed = opts.get("changed")
        drawing = opts.get("drawing")
        copy_dir = self._write_dir("use-case-model.json", model, changed)
        report_path = copy_dir / "out" / "report.json"
        cmd = [sys.executable, str(SCRIPT), "check", "--copy", str(copy_dir), "--report", str(report_path)]
        if context is not None:
            ctx_dir = self._write_dir("context-model.json", context)
            cmd += ["--upstream", f"context-diagram={ctx_dir}"]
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
        _, _, rules = self._run_check(clean_model(), context=clean_context())
        for rid in UC.JSON_RULE_FNS:
            self.assertEqual(self._failed(rules, rid), [], rid)
        for rid in UC.VISUAL_RULES:
            self.assertTrue(rules[rid].get("not_run"), rid)
            self.assertIn("--drawing", rules[rid]["evidence"][0])
        for rule in rules.values():
            self.assertEqual(rule["guide_row"], rule["rule_id"].removesuffix(".baseline"))

    def test_upstream_rules_mark_not_run_without_context_diagram(self):
        _, _, rules = self._run_check(clean_model(), context=None)
        self.assertTrue(rules["UC.R44"].get("not_run"))
        self.assertIn("context-diagram", rules["UC.R44"]["evidence"][0])
        self.assertTrue(rules["UC.R45.baseline"].get("not_run"))

    def test_each_json_rule_fails_when_violated(self):
        mutations = _json_rule_mutations()
        self.assertEqual(set(mutations), set(UC.JSON_RULE_FNS))
        for rid, mutate in mutations.items():
            with self.subTest(rule=rid):
                m, c = copy.deepcopy(clean_model()), copy.deepcopy(clean_context())
                mutate(m, c)
                _, _, rules = self._run_check(m, context=c)
                self.assertTrue(self._failed(rules, rid), f"{rid} did not fail")

    def test_record_failures_split_between_open_change_and_baseline(self):
        m = clean_model()
        m["use_cases"][0]["status"] = "invalid"
        _, _, rules = self._run_check(m, context=clean_context(), changed=["uc-01"])
        self.assertEqual((rules["UC.R14"]["status"], rules["UC.R14"]["evidence"]), ("fail", ["uc-01"]))
        self.assertEqual(rules["UC.R14.baseline"]["status"], "pass")

        _, _, rules_other = self._run_check(m, context=clean_context(), changed=["uc-02"])
        self.assertEqual(rules_other["UC.R14"]["status"], "pass")
        self.assertEqual(rules_other["UC.R14.baseline"]["evidence"], ["uc-01"])

    def test_proposed_use_case_may_omit_source_and_zero_actors_blocks_r29(self):
        m = clean_model()
        m["use_cases"][0]["status"] = "proposed"
        m["use_cases"][0]["source"] = ""
        _, _, rules = self._run_check(m, context=clean_context())
        self.assertEqual(self._failed(rules, "UC.R37"), [])

        empty_actors = clean_model()
        empty_actors["actors"] = []
        _, _, rules_empty = self._run_check(empty_actors, context=clean_context())
        self.assertTrue(rules_empty["UC.R29.baseline"].get("not_run"))

    def test_draw_and_check_with_drawing_pass_and_detect_visual_breakage(self):
        copy_dir = self._write_dir("use-case-model.json", clean_model())
        ctx_dir = self._write_dir("context-model.json", clean_context())
        drawing = self.tmp / "use-cases-20261226T000000Z.openflow.json"
        draw_proc = subprocess.run(
            [sys.executable, str(SCRIPT), "draw", "--copy", str(copy_dir),
             "--upstream", f"context-diagram={ctx_dir}", "--out", str(drawing), "--viewer", "none"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(draw_proc.returncode, 0, draw_proc.stderr)
        scene = json.loads(drawing.read_text())
        self.assertEqual(scene["source_sha256"], SC.copy_sha256(str(copy_dir)))
        self.assertTrue(scene.get("pages"))

        code, _, rules = self._run_check(clean_model(), context=clean_context(), drawing=drawing)
        self.assertEqual(code, 0, {k: v["evidence"] for k, v in rules.items() if v["status"] == "fail"})

        broken = copy.deepcopy(scene)
        for page in broken["pages"]:
            for conn in page.get("connectors", []):
                if conn.get("labels"):
                    conn["labels"][0]["text"] = "feeds"
        bad_drawing = self.tmp / "broken-uc.openflow.json"
        bad_drawing.write_text(json.dumps(broken))
        _, _, bad_rules = self._run_check(clean_model(), context=clean_context(), drawing=bad_drawing)
        self.assertTrue(self._failed(bad_rules, "UC.R42"))

    def test_stale_drawing_source_sha256_fails_r42_while_synthetic_passes(self):
        copy_dir = self._write_dir("use-case-model.json", clean_model())
        ctx_dir = self._write_dir("context-model.json", clean_context())
        drawing = self.tmp / "use-cases-20261226T000001Z.openflow.json"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "draw", "--copy", str(copy_dir),
             "--upstream", f"context-diagram={ctx_dir}", "--out", str(drawing), "--viewer", "none"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        modified = clean_model()
        modified["use_cases"][0]["goal"] = "a different goal"
        code, _, rules = self._run_check(modified, context=clean_context(), drawing=drawing)
        self.assertEqual(code, 1)
        self.assertTrue(self._failed(rules, "UC.R42"))
        self.assertIn("does not match copy_sha256", rules["UC.R42"]["evidence"][0])

        synthetic = json.loads(drawing.read_text())
        synthetic.pop("source_sha256", None)
        syn_path = self.tmp / "synthetic-uc.openflow.json"
        syn_path.write_text(json.dumps(synthetic))
        syn_code, _, _ = self._run_check(modified, context=clean_context(), drawing=syn_path)
        self.assertEqual(syn_code, 0)

    def test_explicit_dangling_external_id_fails_r44_and_r45(self):
        m = clean_model()
        m["actors"][0]["external_id"] = "missing-external"
        code, _, rules = self._run_check(m, context=clean_context(), changed=["uc-01"])
        self.assertEqual(code, 1)
        self.assertTrue(self._failed(rules, "UC.R44"))
        self.assertEqual((rules["UC.R45"]["status"], rules["UC.R45"]["evidence"]), ("fail", ["uc-01"]))
        self.assertEqual((rules["UC.R45.baseline"]["status"], rules["UC.R45.baseline"]["evidence"]), ("fail", ["uc-02"]))

    def test_bare_or_invalid_external_fact_id_fails_r07(self):
        for bad_id in ("recipient-address", "FACT.1bad", ""):
            with self.subTest(bad_id=bad_id):
                m = clean_model()
                m["external_facts"][0]["id"] = bad_id
                code, _, rules = self._run_check(m, context=clean_context())
                self.assertEqual(code, 1)
                self.assertTrue(self._failed(rules, "UC.R07"))

    def test_stamped_use_case_dir_works_across_downstream_readers(self):
        import importlib
        stamped_dir = self._write_dir("use-case-model-20260110.json", clean_model())
        import prd_scope_model as SM
        self.assertEqual(len(SM.UseCases.read(stamped_dir).use_cases), 3)
        readers = (
            ("activity-diagram", "activity_diagram", "use_case_ids"),
            ("api-design", "api_upstream", "_read_use_cases_model"),
            ("class-model", "cm_upstream", "_read_use_cases_model"),
            ("test-strategy", "tstrategy_support", "_read_use_cases"),
        )
        for skill, mod_name, fn_name in readers:
            sdir = str(HERE.parents[1] / skill / "scripts")
            if sdir not in sys.path:
                sys.path.insert(0, sdir)
            result = getattr(importlib.import_module(mod_name), fn_name)(str(stamped_dir))
            self.assertTrue(result, f"{skill}/{mod_name}.{fn_name}")

    def test_cli_apply_writes_delta_without_canvas_and_rejects_bad_id(self):
        manifest = self.tmp / "change-links-p-20261226T000000Z.json"
        manifest.write_text(json.dumps({"_schema": "prd.change-links.v1", "root": str(self.tmp), "stages": [], "links": []}))
        cr = self.tmp / "change-request-CR-9-20261226T000000Z.json"
        cr.write_text(json.dumps({"_schema": "prd.change-request.v1", "id": "CR-9", "entry_stages": ["use-cases"]}))
        recs = self.tmp / "records.json"
        recs.write_text(json.dumps([
            {"id": "uc-04", "action": "add", "up": ["CR-9"], "body": {"actor": "sender", "goal": "cancels a parcel"}},
        ]))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "apply", "--manifest", str(manifest), "--cr", "CR-9",
             "--records", str(recs), "--out-dir", str(self.tmp)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(list(self.tmp.glob("change-delta-use-cases-CR-9-*.json")))

        bad_recs = self.tmp / "bad-records.json"
        bad_recs.write_text(json.dumps([{"id": "UC04", "action": "add", "up": ["CR-9"], "body": {}}]))
        bad_proc = subprocess.run(
            [sys.executable, str(SCRIPT), "apply", "--manifest", str(manifest), "--cr", "CR-9",
             "--records", str(bad_recs), "--out-dir", str(self.tmp)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad_proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
