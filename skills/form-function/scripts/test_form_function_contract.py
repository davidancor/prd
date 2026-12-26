"""Contract, apply, merge-target, CLI, and draw tests for form_function.py.

Run: /usr/local/bin/python3 test_form_function_contract.py
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from test_form_function import (  # noqa: E402
    F, NAMES, P1, P2, P3, P4, P5, P6, SC, SCRIPT, SKILLS, Tmp, cq, fixture,
    load, push, set_, status,
)

TARGETS_FILE = os.path.join(HERE, "fixtures", "form-function-merge-targets.json")
STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


class RecordIds(Tmp):
    """A failing element is reported under the ID of the change record that holds it."""

    def fail_ids(self, docs, rid, changed):
        _, rep, _ = self.check(docs, changed)
        return {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["rule_id"] in (rid, rid + ".baseline")}

    def test_a_bad_cell_is_a_record_of_the_change_when_its_map_id_is_listed(self):
        docs = fixture()
        set_("M", P3 + "/cells/0/relation", "collaborator")(docs)
        got = self.fail_ids(docs, "FF.R037", ["MAP.F.2.FR.01"])
        self.assertEqual(got["FF.R037"], [])
        self.assertEqual(got["FF.R037.baseline"], ["MAP.F.1.FR.01"])
        got = self.fail_ids(docs, "FF.R037", ["MAP.F.1.FR.01"])
        self.assertEqual((got["FF.R037"], got["FF.R037.baseline"]), (["MAP.F.1.FR.01"], []))

    def test_a_bad_form_is_a_record_of_the_change_when_its_id_is_listed(self):
        docs = fixture()
        set_("M", P1 + "/forms/0/kind", "robot")(docs)
        self.assertEqual(self.fail_ids(docs, "FF.R026", ["FR.01"])["FF.R026"], ["FR.01"])

    def test_a_form_that_only_the_allocation_file_holds_is_judged_as_a_form(self):
        docs = fixture()
        docs["A"]["forms"].append({"id": "FR.06", "name": "Capability table", "kind": "data", "description": "d", "realizes_functions": ["F.1.1"]})
        self.assertEqual(self.fail_ids(docs, "FF.R026", ["FR.06"])["FF.R026"], ["FR.06"])
        self.assertEqual(self.fail_ids(docs, "FF.A2", ["FR.06"])["FF.A2"], ["FR.06"])
        push("M", P3 + "/cells", {"function_id": "F.1.1", "form_id": "FR.06", "relation": "secondary"})(docs)
        self.assertIn("MAP.F.1.1.FR.06: form FR.06 is not in the form inventory", self.fail_ids(docs, "FF.R056", [])["FF.R056"])

    def test_a_form_that_only_the_allocation_file_holds_never_satisfies_the_handoff_rules(self):
        extra = {"id": "FR.06", "name": "Extra", "kind": "service", "description": "d"}
        docs = fixture()
        set_("M", P1 + "/forms/4/realizes_functions", ["F.3"])(docs)
        docs["A"]["forms"].append({**extra, "realizes_functions": ["F.3.1"]})
        self.assertEqual(status(self.check(docs)[1], "FF.R051"), "fail")
        docs = fixture()
        set_("FMEA", "/rows/1/candidate_mitigation", "Use a redundant host")(docs)
        docs["A"]["forms"].append({**extra, "realizes_functions": ["F.1.2"], "redundancy_source_fm": "FM.002"})
        self.assertEqual(status(self.check(docs)[1], "FF.R029"), "fail")
        docs = fixture()
        set_("M", P1 + "/forms/1/realizes_functions", [])(docs)
        docs["A"]["forms"].append({**extra, "realizes_functions": ["F.1.2"]})
        self.assertEqual(status(self.check(docs)[1], "FF.R062"), "fail")

    def test_a_new_cell_with_no_scored_cell_adds_a_stage_failure_and_no_record_failure(self):
        docs = fixture()
        _, before, _ = self.check(docs)
        cell = {"function_id": "F.1.1", "form_id": "FR.02", "relation": "secondary"}
        push("M", P3 + "/cells", cell)(docs)
        push("A", "/cell_basis", {**cell, "basis": "b"})(docs)
        _, after, _ = self.check(docs, ["MAP.F.1.1.FR.02"])
        self.assertEqual(status(after, "FF.R057"), "fail")
        self.assertEqual(after["counts"]["record_failures"], 0)
        self.assertEqual(after["counts"]["stage_failures"], before["counts"]["stage_failures"] + 1)

    def test_a_requirement_with_no_allocation_is_reported_as_its_allocation_record(self):
        docs = fixture()
        docs["REQ"]["functional_requirements"].append({"id": "FR-0003"})
        self.assertEqual(self.fail_ids(docs, "FF.A1", ["ALC.FR-0003"])["FF.A1"], ["ALC.FR-0003"])


class Blocking(Tmp):
    def test_a_rule_that_reads_an_upstream_copy_is_not_run_when_it_is_absent(self):
        docs = fixture()
        docs.pop("FFBD")
        _, rep, _ = self.check(docs)
        self.assertEqual(status(rep, "FF.R031"), "not_run")
        self.assertEqual(status(rep, "FF.R163"), "not_run")
        self.assertEqual(status(rep, "FF.A1"), "pass")

    def test_a_rule_on_an_absent_document_is_not_run_and_its_tag_row_fails(self):
        docs = fixture()
        docs.pop("T1")
        _, rep, _ = self.check(docs)
        self.assertEqual(status(rep, "FF.R064"), "fail")
        self.assertEqual(status(rep, "FF.R065"), "not_run")
        self.assertEqual(status(rep, "FF.R180"), "not_run")
        self.assertEqual(status(rep, "FF.R001"), "pass")

    def test_the_derivation_rules_are_not_run_when_neither_taxonomy_document_exists(self):
        docs = fixture()
        docs.pop("T2")
        docs.pop("T3")
        _, rep, _ = self.check(docs)
        self.assertEqual(status(rep, "FF.R021"), "not_run")
        self.assertEqual(status(rep, "FF.R085"), "fail")
        self.assertEqual(status(rep, "FF.R086"), "not_run")

    def test_a_shape_the_rules_cannot_read_is_a_rule_that_did_not_run_not_a_traceback(self):
        docs = fixture()
        docs["M"][P3[1:]] = "oops"
        _code, rep, out = self.check(docs)
        self.assertIsNotNone(rep, out)
        self.assertNotIn("Traceback", out)


class ApplyCommand(Tmp):
    def run_apply(self, records):
        return F.apply(records, None)

    def rec(self, rid, body, action="add"):
        return {"id": rid, "action": action, "up": ["R-1"], "body": body}

    def test_a_good_form_cell_and_allocation_record_pass(self):
        problems = self.run_apply([
            self.rec("FR.06", {"name": "Capability table", "kind": "store", "description": "d", "realizes_functions": ["F.1.1"]}),
            self.rec("INV.F.1.9", {"name": "Read the table", "uncertainty": "green"}),
            self.rec("MAP.F.1.1.FR.06", {"function_id": "F.1.1", "form_id": "FR.06", "relation": "secondary", "basis": "b"}),
            self.rec("ALC.FR-0003", {"functions": ["F.1.1"], "primary_form": "FR.01"}),
            self.rec("ALC.NFR-0003", {"functions": ["F.1.1"], "primary_form": None, "candidate_forms": ["FR.01"]}),
            self.rec("EFF.form-function.CR-52", {"effect": "No allocation changes."}, "add") | {"kind": "stage_effect"},
            {"id": "FR.07", "action": "retire", "up": ["R-1"]},
        ])
        self.assertEqual(problems, [])

    def test_the_record_kinds_of_cr_51_are_accepted_and_checked(self):
        good = [
            self.rec("CPATH.F.1.1.FR.01", {"function": "F.1.1", "form": "FR.01", "relationship": "collaborator", "rationale": "r"}),
            self.rec("CELL.F.1.1.FR.01", {"function_id": "F.1.1", "form_id": "FR.01", "relation": "primary", "basis": "b"}),
            self.rec("PART.FR.01.slice1", {"form": "FR.01", "part": "Slice 1 builds the page", "class": "ruled", "source": "a project ruling"}),
        ]
        self.assertEqual(self.run_apply(good), [])
        bad = self.run_apply([
            self.rec("CPATH.F.1.1.FR.01", {"function": "F.1.1"}),
            self.rec("CPATH.F.1.2.FR.01", {"function": "F.1.1", "form": "FR.01"}),
            self.rec("CELL.F.1.1.FR.01", {"function_id": "F.1.1", "form_id": "FR.01", "relation": "collaborator"}),
            self.rec("CELL.F.1.1.FR.02", {"function_id": "F.1.1", "form_id": "FR.01", "relation": "primary", "basis": "b"}),
            self.rec("PART.FR.01.slice1", {"form": "FR.01"}),
            self.rec("PART.FR.02.slice1", {"form": "FR.01", "part": "p"}),
        ])
        text = "\n".join(bad)
        for want in (
            "CPATH.F.1.1.FR.01: /form is missing", "CPATH.F.1.2.FR.01: the ID is not CPATH.F.1.1.FR.01",
            "CELL.F.1.1.FR.01: relation", "CELL.F.1.1.FR.01: /basis is missing",
            "CELL.F.1.1.FR.02: the ID is not CELL.F.1.1.FR.01", "PART.FR.01.slice1: /part is missing",
            "PART.FR.02.slice1: the ID does not start with PART.FR.01.",
        ):
            self.assertIn(want, text)

    def test_bad_records_are_refused_with_the_reason(self):
        problems = self.run_apply([
            self.rec("INV.F.1.9", {"name": "Read the table"}),
            self.rec("FR.06", {"name": "Capability table", "kind": "data", "realizes_functions": []}),
            self.rec("MAP.F.1.1.FR.06", {"function_id": "F.1.2", "form_id": "FR.06", "relation": "collaborator"}),
            self.rec("ALC.FR-0003", {"functions": [], "primary_form": None}),
            self.rec("ALC.FR.0004", {"functions": ["F.1.1"], "primary_form": "FR.01"}),
        ])
        text = "\n".join(problems)
        for want in (
            "INV.F.1.9: 'uncertainty' is a required property", "FR.06: kind",
            "FR.06: 'description' is a required property", "FR.06: realizes_functions",
            "MAP.F.1.1.FR.06: the ID is not MAP.", "relation",
            "ALC.FR-0003: /functions", "ALC.FR-0003: no primary_form", "ALC.FR.0004: the ID does not match",
        ):
            self.assertIn(want, text)


class ApplyEndToEnd(Tmp):
    """apply writes a delta only when every record fits."""

    @classmethod
    def setUpClass(cls):
        from test_change import Fixture
        cls.Fixture = Fixture

    def setUp(self):
        super().setUp()
        f = self.Fixture(self.tmp)
        f.cr["entry_stages"] = ["form-function"]
        self.manifest = self.path("change-links-fix-20261114T000000Z.json")
        for path, doc in ((self.manifest, f.manifest), (self.path("change-request-CR-1-20261114T000000Z.json"), f.cr)):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)

    def apply(self, records):
        with open(self.path("records.json"), "w", encoding="utf-8") as fh:
            json.dump(records, fh)
        r = subprocess.run(
            [sys.executable, SCRIPT, "apply", "--manifest", self.manifest, "--cr", "CR-1",
             "--records", self.path("records.json"), "--out-dir", self.tmp],
            capture_output=True, text=True,
        )
        return r.returncode, r.stdout, r.stderr

    def deltas(self):
        return glob.glob(self.path("change-delta-form-function-CR-1-*.json"))

    def test_good_records_write_one_delta(self):
        code, so, se = self.apply([
            {"id": "FR.06", "action": "add", "up": ["CR-1"], "body": {"name": "Capability table", "kind": "store", "description": "d", "realizes_functions": ["F.1.1"]}},
            {"id": "MAP.F.1.1.FR.06", "action": "add", "up": ["CR-1"], "body": {"function_id": "F.1.1", "form_id": "FR.06", "relation": "secondary", "basis": "b"}},
            {"id": "ALC.FR-0003", "action": "add", "up": ["CR-1"], "body": {"functions": ["F.1.1"], "primary_form": "FR.06"}},
        ])
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)

    def test_one_bad_record_refuses_the_whole_delta(self):
        code, so, se = self.apply([
            {"id": "FR.06", "action": "add", "up": ["CR-1"], "body": {"name": "Capability table", "kind": "data", "description": "d", "realizes_functions": ["F.1.1"]}},
            {"id": "ALC.FR-0003", "action": "add", "up": ["CR-1"], "body": {"functions": ["F.1.1"], "primary_form": "FR.06"}},
        ])
        self.assertEqual(code, 1, so + se)
        self.assertIn("FR.06: kind", so)
        self.assertEqual(self.deltas(), [])


class MergeTargets(Tmp):
    """The proposed merge targets land the example records where the rules read them."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.examples = []
        for t in cls.proposal:
            if t["_example"]["id"] not in [e["id"] for e in cls.examples]:
                cls.examples.append(t["_example"])

    def merged(self, targets, examples=None):
        docs = fixture()
        if examples is None:
            push("FFBD", "/functions", {"id": "F.1.9", "name": "Read the adapter capability table", "uncertainty": "green"})(docs)
            push("REQ", "/functional_requirements", {"id": "FR-0003"})(docs)
        files = {NAMES["M"]: docs["M"], NAMES["A"]: docs["A"]}
        errors, changed, landed = [], [], {}
        for r in self.examples if examples is None else examples:
            hits = self.MG.targets_for(targets, files, r["id"])
            for t, name in hits:
                landed.setdefault(r["id"], []).append(t.get("pointer", "/records"))
                if name == self.MG.EFFECTS:
                    docs.setdefault("EFF", {"_schema": "prd.stage-effects.v1", "stage": "form-function", "records": []})["records"].append(
                        {"id": r["id"], "kind": r.get("kind"), "action": r.get("action", "add"), "body": r.get("body", {}), "cr": "CR-1"}
                    )
                else:
                    self.MG.apply_record(files[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, _ in hits if not t.get("effects")]:
                if i not in changed:
                    changed.append(i)
        return docs, changed, landed, errors

    def test_the_stage_targets_are_kept_in_order(self):
        with open(STAGES_FILE, encoding="utf-8") as fh:
            existing = json.load(fh)["merge_targets"]["form-function"]
        kept = [t for t in self.targets if t in existing]
        self.assertEqual(kept, existing)

    def test_each_example_lands_in_its_place_and_nothing_fails(self):
        docs, changed, landed, errors = self.merged(self.targets)
        self.assertEqual(errors, [])
        self.assertEqual(landed["FR.06"], [P1 + "/forms", "/forms"])
        self.assertEqual(landed["INV.F.1.9"], [P2 + "/functions"])
        self.assertEqual(landed["MAP.F.1.9.FR.06"], [P3 + "/cells", "/cell_basis"])
        self.assertEqual(landed["SCORE.F.1.9.FR.06"], [P4 + "/scored_cells"])
        self.assertEqual(landed["OP.F.1.9.Order.take"], [P5 + "/entries"])
        self.assertEqual(landed["ALT.F.1.9"], [P6 + "/decompositions"])
        self.assertEqual(landed["M5-D05"], ["/decision_audit"])
        self.assertEqual(landed["ALC.FR-0003"], ["/requirements"])
        self.assertEqual(landed["CPATH.F.1.1.FR.01"], ["/collaborating_paths"])
        self.assertEqual(landed["CELL.F.1.1.FR.01"], ["/cell_basis"])
        self.assertEqual(landed["PART.FR.01.slice1"], ["/records"])
        self.assertEqual([p["rationale"] for p in docs["A"]["collaborating_paths"]], ["The form supplies the data through a server call."])
        self.assertEqual(len([c for c in docs["A"]["cell_basis"] if (c["function_id"], c["form_id"]) == ("F.1.1", "FR.01")]), 1)
        self.assertEqual([r["id"] for r in docs["EFF"]["records"]], ["PART.FR.01.slice1"])
        self.assertNotIn("design_calls", docs["M"][P1[1:]]["forms"][-1])
        self.assertIn("design_calls", docs["A"]["forms"][-1])
        self.assertEqual(F.apply(self.examples, None), [])
        code, rep, out = self.check(docs, changed)
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0}, out)
        self.assertEqual(code, 0)
        self.assertEqual(
            set(changed) & {"FR.06", "INV.F.1.9", "F.1.9", "SCORE.F.1.9.FR.06", "OP.F.1.9.Order.take", "ALT.F.1.9", "M5-D05"},
            {"FR.06", "INV.F.1.9", "F.1.9", "SCORE.F.1.9.FR.06", "OP.F.1.9.Order.take", "ALT.F.1.9", "M5-D05"},
        )

    def test_a_revise_record_replaces_its_element_and_nothing_fails(self):
        with open(STAGES_FILE, encoding="utf-8") as fh:
            live = json.load(fh)["merge_targets"]["form-function"]
        revisions = [
            {"id": "ALC.FR-0001", "action": "revise", "up": ["CR-1"], "body": {"kind": "functional", "statement": "s2", "functions": ["F.1.1"], "primary_form": "FR.02"}},
            {"id": "FR.02", "action": "revise", "up": ["CR-1"], "body": {"name": "Order database", "kind": "store", "description": "A new description.", "realizes_functions": ["F.1.2"]}},
            {"id": "MAP.F.1.2.FR.04", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "form_id": "FR.04", "relation": "secondary", "basis": "now a second path"}},
            {"id": "SCORE.F.1.2.FR.04", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "form_id": "FR.04", "concept_quality": cq(0.6, 0.1)}},
            {"id": "ALT.F.1.2", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "alternatives": [
                {"form_id": "FR.02", "dominance_rationale": "Holds the data already."}, {"form_id": "FR.04", "dominance_rationale": "Relays the mail."}]}},
            {"id": "M5-D01", "action": "revise", "up": ["CR-1"], "body": {"phase": 1, "subject": "s2", "rationale": "r2", "kb_chunk_ids": []}},
            {"id": "INV.F.1.2", "action": "revise", "up": ["CR-1", "F.1.2"], "body": {"name": "Check the stock again", "uncertainty": "yellow", "source_uc": "1"}},
            {"id": "CELL.F.1.2.FR.02", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "form_id": "FR.02", "relation": "primary", "basis": "b2"}},
        ]
        self.assertEqual(F.apply(revisions, None), [])
        docs, changed, landed, errors = self.merged(live, revisions)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(landed), sorted(r["id"] for r in revisions))
        self.assertEqual(docs["A"]["requirements"][0]["statement"], "s2")
        self.assertEqual(docs["M"][P2[1:]]["functions"][4]["name"], "Check the stock again")
        code, rep, out = self.check(docs, changed)
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0}, out)

    def test_the_stage_list_holds_the_targets_that_land_every_example_record(self):
        with open(STAGES_FILE, encoding="utf-8") as fh:
            live = json.load(fh)["merge_targets"]["form-function"]
        self.assertEqual(live, self.targets)
        _, _, landed, _ = self.merged(live)
        self.assertEqual([r["id"] for r in self.examples if r["id"] not in landed], [])

    def test_a_function_of_the_inventory_is_reported_under_its_element_id_and_changes_under_both(self):
        docs, changed, _, _ = self.merged(self.targets)
        self.assertIn("INV.F.1.9", changed)
        self.assertIn("F.1.9", changed)
        set_("M", P2 + "/functions/7/name", 5)(docs)
        _, rep, _ = self.check(docs, changed)
        fails = {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["status"] == "fail" and r["class"] == "record"}
        self.assertEqual(fails.get("FF.R033"), ["F.1.9"])

    def test_no_record_id_of_this_stage_is_the_bare_function_id_of_the_ffbd_stage(self):
        self.assertEqual([t["_example"]["id"] for t in self.proposal if re.match(r"^F\.\d+(\.\d+)*$", t["_example"]["id"])], [])
        self.assertTrue(F.apply([{"id": "F.1.9", "action": "add", "up": ["CR-1"], "body": {"name": "x", "uncertainty": "green"}}], None))

    def test_a_scored_cell_that_scores_a_failing_cell_is_a_record_of_the_change(self):
        docs, changed, _, _ = self.merged(self.targets)
        set_("M", P4 + "/scored_cells/9/concept_quality/Q", 0.9)(docs)
        _, rep, _ = self.check(docs, changed)
        fails = {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["status"] == "fail" and r["class"] == "record"}
        self.assertEqual(fails.get("FF.R012"), ["SCORE.F.1.9.FR.06"])


class Commands(Tmp):
    def run_cli(self, *args):
        r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_check_writes_a_report_and_exits_by_the_verdict(self):
        docs = fixture()
        cp, flags = self.lay(docs)
        code, so, se = self.run_cli("check", "--copy", cp, "--report", self.path("r.json"), *flags)
        self.assertEqual(code, 0, so + se)
        rep = load(self.path("r.json"))
        self.assertEqual(rep["_schema"], "prd.stage-report.v1")
        self.assertEqual(rep["stage"], "form-function")
        self.assertEqual(rep["check_id"], SC.compute_check_id(SCRIPT, F.SPEC.schema_files))
        self.assertTrue({s["path"] for s in rep["sources"]} >= {F.SCHEMA_SOURCE})
        self.assertTrue(all(s["commit"] == ("prd-2026-11-17" if s["path"] == F.SCHEMA_SOURCE else "cfa37cd7") for s in rep["sources"]))
        docs2 = fixture()
        set_("M", P1 + "/forms/0/kind", "robot")(docs2)
        cp2, flags2 = self.lay(docs2)
        code, so, se = self.run_cli("check", "--copy", cp2, "--report", self.path("r2.json"), *flags2)
        self.assertEqual(code, 1, so + se)

    def test_a_check_never_overwrites_a_report(self):
        cp, flags = self.lay(fixture())
        self.run_cli("check", "--copy", cp, "--report", self.path("r.json"), *flags)
        code, so, se = self.run_cli("check", "--copy", cp, "--report", self.path("r.json"), *flags)
        self.assertEqual(code, 2, so + se)

    def test_a_missing_copy_is_bad_input(self):
        code, _so, _se = self.run_cli("check", "--copy", self.path("nope"), "--report", self.path("r.json"))
        self.assertEqual(code, 2)

    def test_there_are_no_older_commands(self):
        code, _so, _se = self.run_cli("build")
        self.assertEqual(code, 2)

    def test_the_pinned_files_match_sources_md(self):
        with open(os.path.join(os.path.dirname(HERE), "references", "sources.md"), encoding="utf-8") as fh:
            text = fh.read()
        for rel in (
            "form-function-map-v1.schema.json", "engines/m5-form-function.json",
            "engines/m5-form-function-morphological.json", "engines/templates/m5-form-classes.json",
        ):
            self.assertIn(SC.sha256_bytes(os.path.join(os.path.dirname(HERE), "references", rel)), text, rel)


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class DrawCommand(Tmp):
    def test_one_page_with_a_frame_for_each_form_and_a_node_for_each_cell(self):
        docs = fixture()
        cp, _ = self.lay(docs)
        out = self.path("form-function-20261115T000000Z.openflow.json")
        r = subprocess.run([sys.executable, SCRIPT, "draw", "--copy", cp, "--out", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        scene = load(out)
        self.assertEqual(scene["source_sha256"], SC.copy_sha256(cp))
        self.assertEqual(len(scene["pages"]), 1)
        page = scene["pages"][0]
        cells = [n for n in page["nodes"] if n["kind"] != "frame"]
        frames = [n for n in page["nodes"] if n["kind"] == "frame" and n["parentId"] is not None]
        self.assertEqual(len(cells), len(docs["M"][P3[1:]]["cells"]))
        self.assertEqual(len(frames), len(docs["M"][P1[1:]]["forms"]))
        self.assertEqual(page["connectors"], [])
        self.assertEqual(sorted(n["content"]["label"] for n in cells), sorted(f"{c['function_id']} {c['relation']}" for c in docs["M"][P3[1:]]["cells"]))
        root = next(n for n in page["nodes"] if n["parentId"] is None)
        for frame in frames:
            self.assertLessEqual(frame["transform"]["translation"]["x"] + frame["size"]["width"], root["size"]["width"])
            self.assertLessEqual(frame["transform"]["translation"]["y"] + frame["size"]["height"], root["size"]["height"])
        r = subprocess.run([sys.executable, SCRIPT, "draw", "--copy", cp, "--out", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, "draw must refuse to overwrite")

    def test_the_drawing_hash_changes_with_the_copy(self):
        docs = fixture()
        cp1, _ = self.lay(docs)
        set_("M", P3 + "/cells/0/relation", "secondary")(docs)
        cp2, _ = self.lay(docs)
        self.assertNotEqual(SC.copy_sha256(cp1), SC.copy_sha256(cp2))


if __name__ == "__main__":
    unittest.main()
