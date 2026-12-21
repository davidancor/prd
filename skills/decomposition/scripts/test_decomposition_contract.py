"""Tests for decomposition.py in the stage contract form. Run: /usr/local/bin/python3 test_decomposition_contract.py

The proof that the older commands did not change reads the private example and its snapshot. It is in test_private_decomposition.py.
The tests read no file outside this repository.
"""
import copy
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "decomposition.py")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
import stage_contract as SC  # noqa: E402

sys.path.insert(0, HERE)
import decomposition as DM  # noqa: E402


def run(*args, isolated=False, extra=()):
    """The old commands and the contract commands run without -I, so the jsonschema module of the user site loads.
    isolated=True with extra=("-S",) hides it on purpose."""
    cmd = [sys.executable, *(["-I"] if isolated else []), *extra, SCRIPT, *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def load(path):
    with open(path) as f:
        return json.load(f)


def read(path):
    with open(path) as f:
        return f.read()


def dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


# A small cut that passes every rule. Five groups, seven functions, eight flows, two direct flows.
SMALL_SPEC = {
    "system_name": "Parcel shop", "produced_by": "test", "date": "2026-11-15",
    "cut_approved": True, "cut_approval_quote": "Yes, cut it that way.",
    "plane": "delivered_function_emergence",
    "plane_rationale": "One order is taken in group C1 and shipped in group C2, so each delivered function sits in "
                       "one group and no flow crosses more than one boundary between the two.",
    "path_order": ["C1", "C2", "C3", "C4", "C5"],
    "groups": [{"id": "C1", "name": "Take the order"}, {"id": "C2", "name": "Ship the order"},
               {"id": "C3", "name": "Bill the order"}, {"id": "C4", "name": "Support the buyer"},
               {"id": "C5", "name": "Report on sales"}],
    "functions": [
        {"id": "C1.1", "name": "Receive an order", "use_cases": ["1"], "flows": ["DE.01"]},
        {"id": "C1.2", "name": "Check the stock", "use_cases": ["1"], "flows": ["DE.02", "DE.08"]},
        {"id": "C2.1", "name": "Pack the parcel", "use_cases": ["2"], "flows": ["DE.03"]},
        {"id": "C2.2", "name": "Send the parcel", "use_cases": ["2"], "flows": ["DE.04"]},
        {"id": "C3.1", "name": "Issue the invoice", "use_cases": ["3"], "flows": ["DE.05"]},
        {"id": "C4.1", "name": "Answer a question", "use_cases": ["4"], "flows": ["DE.06"]},
        {"id": "C5.1", "name": "Total the sales", "use_cases": ["5"], "flows": ["DE.07"]},
    ],
    "direct_flows": [{"flow": "DE.02", "from": "C1.2", "to": "C2.1"}, {"flow": "DE.08", "from": "C1.2", "to": "C2.1"}],
    "essential_complexity": 4,
    "plane_alignment": {p: {"aligned": True, "reason": f"Flow data row {p}: one order record, DE.01 to DE.08."}
                        for p in ["form_structure", "design_latitude", "changeability_evolution",
                                  "integration_transparency", "suppliers", "openness", "legacy_components",
                                  "clockspeed_technology", "marketing_sales", "operations_interoperability",
                                  "timing_of_investment", "organization_conway"]},
    "performer_kinds": ["Clerk", "Robot"], "people": ["EXT.01"],
}


def flow(fid, src, sink, reads, writes, cls, uc):
    notes = json.dumps({"use_cases": [uc], "reads": reads, "writes": writes, "flow_class": cls})
    return {"id": fid, "source": src, "sink": sink, "notes": notes}


SMALL_FLOWS = {"externals": {"EXT.01": "Customer", "EXT.02": "Courier"}, "entries": [
    flow("DE.01", "EXT.01", "P.1", [], ["order"], "order", "1"),
    flow("DE.02", "P.1", "P.2", ["order"], ["stock-check"], "check", "1"),
    flow("DE.03", "P.3", "P.4", ["order"], ["parcel"], "parcel", "2"),
    flow("DE.04", "P.4", "EXT.02", ["parcel"], [], "parcel", "2"),
    flow("DE.05", "P.5", "P.6", ["parcel"], ["invoice"], "invoice", "3"),
    flow("DE.06", "EXT.01", "P.7", [], ["question"], "question", "4"),
    flow("DE.07", "P.8", "P.9", ["invoice"], ["report"], "report", "5"),
    flow("DE.08", "P.1", "P.2", ["stock-check"], [], "check", "1")]}

# The two literals the knowledge file fixes for kb_section. The older build command writes a shorter text.
KB_SECTION_SUM = "sum of N1 to N4"
KB_SECTION_BOOTHROYD = "Boothroyd-Dewhurst cube root"

PLANE_NAME, FUNCS_NAME, FLOWS_NAME = ("decomposition-plane-v1-2026-11-15.json", "decomposition-functions-v1-2026-11-15.json",
                                      "data-flows-v1-2026-11-15.json")


class Contract(Tmp):
    """Builds the small cut with the old build command, then lays it out as a copy and an upstream copy."""

    def setUp(self):
        super().setUp()
        dump(self.path("spec.json"), SMALL_SPEC)
        dump(self.path("flows.json"), SMALL_FLOWS)
        code, so, se = run("build", "--spec", self.path("spec.json"), "--flows", self.path("flows.json"),
                           "--out", self.path("built"))
        self.assertIn(code, (0, 1), so + se)
        self.D = load(self.path("built", "decomposition-plane-v1.json"))
        self.X = load(self.path("built", "decomposition-functions-v1.json"))
        self.D["complexity_derivations"]["sum"]["kb_section"] = KB_SECTION_SUM
        self.D["complexity_derivations"]["boothroyd_dewhurst"]["kb_section"] = KB_SECTION_BOOTHROYD
        self.F = copy.deepcopy(SMALL_FLOWS)
        self.n = 0

    def make_copy(self, D=None, X=None, F=None, change_records=(), with_stage_files=False, with_effects=True):
        """Write a copy folder and an upstream data-flows copy. Returns (copy, upstream).

        merge.py writes stage-effects.json beside the two data files. A stage without merge targets got stage-files.json."""
        self.n += 1
        cp, up = self.path(f"copy{self.n}"), self.path(f"up{self.n}")
        dump(os.path.join(cp, PLANE_NAME), D or self.D)
        dump(os.path.join(cp, FUNCS_NAME), X or self.X)
        dump(os.path.join(cp, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "stage": "decomposition",
                                                         "change_records": list(change_records)})
        if with_effects:
            dump(os.path.join(cp, "stage-effects.json"), {"_schema": "prd.stage-effects.v1", "stage": "decomposition",
                                                          "records": [{"id": "CR1-plane-measures", "kind": "plane_measures",
                                                                       "action": "add", "body": {"N1": 70}, "cr": "CR-1"}]})
        if with_stage_files:
            dump(os.path.join(cp, "stage-files.json"), {"_schema": "prd.stage-files.v1", "stage": "decomposition",
                                                        "artifacts": [], "records": [{"id": "C9.9", "junk": True}]})
        dump(os.path.join(up, FLOWS_NAME), F or self.F)
        return cp, up

    def check(self, cp, up=None, extra=(), isolated=False, interp=()):
        report = self.path(f"report{self.n}-{len(glob.glob(self.path('report*')))}.json")
        args = ["check", "--copy", cp, "--report", report, *extra]
        if up:
            args += ["--upstream", f"data-flows={up}"]
        code, so, se = run(*args, isolated=isolated, extra=interp)
        return code, (load(report) if os.path.exists(report) else None), so, se

    @staticmethod
    def rules(report):
        return {r["rule_id"]: r for r in report["rules"]}


class CleanCopyTests(Contract):
    def test_cluster_with_an_unknown_key_passes_the_schema_rule_and_a_missing_field_fails(self):
        import copy
        D = copy.deepcopy(self.D)
        D["level_1_clusters"][0]["note"] = "a key the c1v schema does not name"
        cp, up = self.make_copy(D=D)
        code, rep, so, se = self.check(cp, up)
        by = {r["rule_id"]: r for r in rep["rules"]}
        self.assertEqual((by["DEC.S1"]["status"], by["DEC.S1.baseline"]["status"]), ("pass", "pass"), so + se)
        del D["level_1_clusters"][0]["internal_coupling_score"]
        cp, up = self.make_copy(D=D)
        code, rep, so, se = self.check(cp, up)
        by = {r["rule_id"]: r for r in rep["rules"]}
        self.assertEqual(by["DEC.S1.baseline"]["evidence"], [D["level_1_clusters"][0]["cluster_id"]])

    def test_clean_copy_exits_0_and_the_report_matches_the_schema(self):
        import jsonschema
        cp, up = self.make_copy()
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0})
        jsonschema.validate(rep, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(rep), [])
        self.assertEqual(rep["stage"], "decomposition")
        self.assertEqual(rep["copy"]["sha256"], SC.copy_sha256(cp))

    def test_every_old_check_is_one_rule_and_the_schema_check_is_added(self):
        cp, up = self.make_copy()
        _, rep, _, _ = self.check(cp, up)
        ids = set(self.rules(rep))
        for n in range(1, 15):
            self.assertIn(f"DEC.P{n}", ids)
        self.assertIn("DEC.S1", ids)
        self.assertIn("DEC.S1.root", ids)
        for r in rep["rules"]:
            self.assertEqual(r["guide_row"], r["rule_id"].removesuffix(".baseline"))
            self.assertEqual(r["status"], "pass", r)

    def test_the_pinned_schema_is_named_with_its_commit_and_hash(self):
        cp, up = self.make_copy()
        _, rep, _, _ = self.check(cp, up)
        self.assertEqual(len(rep["sources"]), 1)
        src = rep["sources"][0]
        self.assertEqual(src["commit"], "prd-2026-11-17")
        self.assertEqual(src["path"], "skills/decomposition/references/decomposition-plane.schema.json")
        self.assertEqual(src["sha256"], "523b76e51d44b0fc6b04fb568e61901d9cd6de226930dc17b7a9463643637f66")

    def test_stage_files_json_is_ignored(self):
        cp, up = self.make_copy(with_stage_files=True)
        self.assertEqual(self.check(cp, up)[0], 0)

    def test_a_single_json_file_is_not_a_copy_of_this_stage(self):
        cp, up = self.make_copy()
        code, rep, so, se = self.check(os.path.join(cp, PLANE_NAME), up)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)


class BadInputTests(Contract):
    def test_missing_upstream_copy_exits_2_and_writes_no_report(self):
        cp, _ = self.make_copy()
        code, rep, so, se = self.check(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)
        self.assertIn("data-flows", se)

    def test_upstream_copy_without_a_flow_file_exits_2(self):
        cp, up = self.make_copy()
        os.rename(os.path.join(up, FLOWS_NAME), os.path.join(up, "other.json"))
        self.assertEqual(self.check(cp, up)[0], 2)

    def test_copy_without_the_functions_file_exits_2(self):
        cp, up = self.make_copy()
        os.remove(os.path.join(cp, FUNCS_NAME))
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)

    def test_missing_jsonschema_exits_2(self):
        # `-I -S` starts Python without site-packages, so `import jsonschema` fails for real.
        cp, up = self.make_copy()
        code, rep, so, se = self.check(cp, up, isolated=True, interp=("-S",))
        self.assertEqual(code, 2, so + se)
        self.assertIsNone(rep)
        self.assertIn("jsonschema module is missing", se)

    def test_an_existing_report_is_never_overwritten(self):
        cp, up = self.make_copy()
        report = self.path("taken.json")
        with open(report, "w") as f:
            f.write("keep")
        code, so, se = run("check", "--copy", cp, "--report", report, "--upstream", f"data-flows={up}")
        self.assertEqual(code, 2)
        self.assertEqual(read(report), "keep")


class BrokenOldCheckTests(Contract):
    def failing(self, D=None, X=None, F=None):
        cp, up = self.make_copy(D, X, F)
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 1, so + se)
        return {i for i, r in self.rules(rep).items() if r["status"] == "fail"}, rep

    def test_unassigned_flow_fails_p2(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        fails, rep = self.failing(X=X)
        self.assertIn("DEC.P2", fails)
        self.assertIn("DE.01", " ".join(self.rules(rep)["DEC.P2"]["evidence"]))

    def test_a_p1_to_p4_failure_makes_the_later_checks_gaps_that_fail(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        fails, rep = self.failing(X=X)
        p5 = self.rules(rep)["DEC.P5.baseline"]
        self.assertEqual((p5["class"], p5["status"]), ("stage", "fail"))
        self.assertEqual(p5["evidence"], ["P1 to P4 failed"])
        self.assertIn("DEC.P9", fails)

    def test_unapproved_cut_fails_p13(self):
        X = copy.deepcopy(self.X)
        X["cut_approved"], X["cut_approval_quote"] = False, None
        fails, _ = self.failing(X=X)
        self.assertIn("DEC.P13", fails)

    def test_low_alignment_score_fails_p12(self):
        D = copy.deepcopy(self.D)
        D["plane_alignment_score"] = 0.3
        fails, _ = self.failing(D=D)
        self.assertIn("DEC.P12", fails)

    def test_plane_mismatch_between_the_files_fails_p4(self):
        D = copy.deepcopy(self.D)
        D["decomposition_plane"] = "form_structure"
        fails, _ = self.failing(D=D)
        self.assertIn("DEC.P4", fails)

    def test_a_flow_with_no_notes_fails_p1(self):
        F = copy.deepcopy(self.F)
        F["entries"][0]["notes"] = "not json"
        fails, _ = self.failing(F=F)
        self.assertIn("DEC.P1", fails)


class NotRunTests(Contract):
    """A rule that could not be judged is a failing stage rule marked not_run, with the reason as its one evidence item."""

    def report_for(self, D=None, X=None, F=None, change_records=()):
        cp, up = self.make_copy(D, X, F, change_records)
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 1, so + se)
        return rep

    def not_run(self, rep):
        return {r["rule_id"]: r for r in rep["rules"] if r.get("not_run")}

    def assert_not_run(self, rep, rule_id, reason):
        rule = self.rules(rep)[rule_id]
        self.assertIs(rule.get("not_run"), True, rule)
        self.assertEqual((rule["class"], rule["status"], rule["evidence"]), ("stage", "fail", [reason]))

    def test_rules_that_p2_blocks_are_not_run(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        rep = self.report_for(X=X)
        self.assert_not_run(rep, "DEC.P9", "P1 to P4 failed, so the numbers are not recomputed")
        self.assert_not_run(rep, "DEC.P5.baseline", "P1 to P4 failed")
        self.assertEqual(sorted(self.not_run(rep)), ["DEC.P5.baseline", "DEC.P9", "DEC.R28", "DEC.R33.baseline"])

    def test_a_blocked_record_rule_keeps_its_record_entry_as_a_pass(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        rec = self.rules(self.report_for(X=X))["DEC.P5"]
        self.assertEqual((rec["class"], rec["status"], rec["evidence"]), ("record", "pass", []))
        self.assertNotIn("not_run", rec)

    def test_a_missing_key_makes_p5_to_p14_not_run(self):
        D = copy.deepcopy(self.D)
        del D["plane_rationale"]
        rep = self.report_for(D=D)
        reason = "required keys are missing, see P4"
        for n in (9, 10, 11, 12, 13, 14):
            self.assert_not_run(rep, f"DEC.P{n}", reason)
        for n in (5, 6, 7, 8):
            self.assert_not_run(rep, f"DEC.P{n}.baseline", reason)
        self.assertEqual(self.rules(rep)["DEC.P4"]["status"], "fail")
        self.assertNotIn("not_run", self.rules(rep)["DEC.P4"])

    def test_a_flow_file_with_no_use_cases_makes_p5_not_run(self):
        F = copy.deepcopy(self.F)
        for e in F["entries"]:
            e["notes"] = json.dumps({**json.loads(e["notes"]), "use_cases": []})
        rep = self.report_for(F=F)
        self.assert_not_run(rep, "DEC.P5.baseline", "the flow file lists no use cases")

    def test_a_rule_that_ran_and_failed_is_not_marked(self):
        D = copy.deepcopy(self.D)
        D["plane_alignment_score"] = 0.3
        X = copy.deepcopy(self.X)
        X["cut_approved"], X["cut_approval_quote"] = False, None
        next(f for f in X["functions"] if f["id"] == "C1.1")["performers"] = ["Clerk", "Robot"]
        rep = self.report_for(D=D, X=X)
        by = self.rules(rep)
        for rid in ("DEC.P12", "DEC.P13", "DEC.P8.baseline"):
            self.assertEqual(by[rid]["status"], "fail", rid)
            self.assertNotIn("not_run", by[rid], rid)
        self.assertEqual(self.not_run(rep), {})

    def test_a_clean_copy_has_no_not_run_rule(self):
        cp, up = self.make_copy()
        _, rep, _, _ = self.check(cp, up)
        self.assertEqual(self.not_run(rep), {})

    def test_the_report_with_not_run_rules_matches_the_report_schema(self):
        import jsonschema
        D = copy.deepcopy(self.D)
        del D["plane_rationale"]
        rep = self.report_for(D=D)
        jsonschema.validate(rep, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(rep), [])

    def test_each_not_run_rule_counts_one_stage_failure(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        rep = self.report_for(X=X)
        stage = sum(max(1, len(r["evidence"])) for r in rep["rules"] if r["class"] == "stage" and r["status"] == "fail")
        self.assertEqual(rep["counts"]["stage_failures"], stage)
        self.assertEqual(rep["counts"]["record_failures"], 0)

    def test_a_missing_jsonschema_module_is_exit_2_and_never_a_not_run_rule(self):
        cp, up = self.make_copy()
        code, rep, so, se = self.check(cp, up, isolated=True, interp=("-S",))
        self.assertEqual(code, 2)
        self.assertIsNone(rep)


class RecordClassTests(Contract):
    """P5 to P8 name functions and groups. A bad old row is counted, a bad row of the open change refuses."""

    def with_two_performers(self):
        X = copy.deepcopy(self.X)
        next(f for f in X["functions"] if f["id"] == "C1.1")["performers"] = ["Clerk", "Robot"]
        return X

    def test_bad_old_record_with_another_record_listed_gives_no_record_failure(self):
        cp, up = self.make_copy(X=self.with_two_performers(), change_records=["C2.2"])
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 1, so + se)
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertEqual(rep["counts"]["stage_failures"], 1)
        rules = self.rules(rep)
        self.assertEqual(rules["DEC.P8"]["status"], "pass")
        self.assertEqual(rules["DEC.P8.baseline"]["evidence"], ["C1.1"])
        self.assertEqual(rules["DEC.P8.baseline"]["class"], "stage")

    def test_the_same_record_listed_in_change_records_is_a_record_failure(self):
        cp, up = self.make_copy(X=self.with_two_performers(), change_records=["C1.1"])
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 1, so + se)
        self.assertEqual(rep["counts"]["record_failures"], 1)
        self.assertEqual(rep["counts"]["stage_failures"], 0)
        rule = self.rules(rep)["DEC.P8"]
        self.assertEqual((rule["class"], rule["status"], rule["evidence"]), ("record", "fail", ["C1.1"]))
        self.assertEqual(rep["change_records"], ["C1.1"])

    def test_p5_names_the_function(self):
        X = copy.deepcopy(self.X)
        next(f for f in X["functions"] if f["id"] == "C2.1")["use_cases"] = ["99"]
        cp, up = self.make_copy(X=X, change_records=["C2.1"])
        _, rep, _, _ = self.check(cp, up)
        self.assertEqual(self.rules(rep)["DEC.P5"]["evidence"], ["C2.1"])

    def test_p6_names_the_group(self):
        D = copy.deepcopy(self.D)
        D["level_1_clusters"][0]["needs_subdivision"] = True
        cp, up = self.make_copy(D=D, change_records=["C1"])
        _, rep, _, _ = self.check(cp, up)
        self.assertEqual(self.rules(rep)["DEC.P6"]["evidence"], ["C1"])

    def test_p7_names_a_function_that_owns_no_flow(self):
        X = copy.deepcopy(self.X)
        next(f for f in X["functions"] if f["id"] == "C1.2")["flows"] = []
        cp, up = self.make_copy(X=X, change_records=["C1.2"])
        _, rep, _, _ = self.check(cp, up)
        self.assertIn("C1.2", self.rules(rep)["DEC.P7"]["evidence"])

    def test_a_rule_about_the_whole_artifact_stays_a_stage_rule(self):
        D = copy.deepcopy(self.D)
        D["plane_alignment_score"] = 0.3
        cp, up = self.make_copy(D=D, change_records=["C1.1"])
        _, rep, _, _ = self.check(cp, up)
        self.assertEqual(self.rules(rep)["DEC.P12"]["class"], "stage")
        self.assertEqual(rep["counts"]["record_failures"], 0)


class SchemaRuleTests(Contract):
    def test_a_bad_cluster_goes_through_its_record_id(self):
        D = copy.deepcopy(self.D)
        D["level_1_clusters"][1]["internal_coupling_score"] = 7
        cp, up = self.make_copy(D=D, change_records=["C2"])
        _, rep, _, _ = self.check(cp, up)
        rules = self.rules(rep)
        self.assertEqual((rules["DEC.S1"]["class"], rules["DEC.S1"]["evidence"]), ("record", ["C2"]))
        self.assertEqual(rules["DEC.S1.baseline"]["evidence"], [])
        self.assertEqual(rules["DEC.S1.root"]["status"], "pass")

    def test_a_bad_old_cluster_is_baseline(self):
        D = copy.deepcopy(self.D)
        D["level_1_clusters"][1]["internal_coupling_score"] = 7
        cp, up = self.make_copy(D=D, change_records=["C1"])
        _, rep, _, _ = self.check(cp, up)
        rules = self.rules(rep)
        self.assertEqual(rules["DEC.S1"]["evidence"], [])
        self.assertEqual(rules["DEC.S1.baseline"]["evidence"], ["C2"])

    def test_a_root_error_is_one_stage_rule(self):
        D = copy.deepcopy(self.D)
        D["essential_complexity"] = -1
        D["_phase_status"] = "finished"
        cp, up = self.make_copy(D=D)
        _, rep, _, _ = self.check(cp, up)
        root = self.rules(rep)["DEC.S1.root"]
        self.assertEqual((root["class"], root["status"]), ("stage", "fail"))
        self.assertEqual(len(root["evidence"]), 2)
        self.assertTrue(any("/essential_complexity" in e for e in root["evidence"]), root["evidence"])
        self.assertEqual(self.rules(rep)["DEC.S1"]["status"], "pass")

    def test_a_missing_required_key_is_a_root_error(self):
        D = copy.deepcopy(self.D)
        del D["plane_rationale"]
        cp, up = self.make_copy(D=D)
        _, rep, _, _ = self.check(cp, up)
        self.assertTrue(any("plane_rationale" in e for e in self.rules(rep)["DEC.S1.root"]["evidence"]))


class ApplyTests(Tmp):
    """apply writes a delta only when every record fits the schema. It needs the change fixture of skills/change."""

    @classmethod
    def setUpClass(cls):
        from test_change import Fixture
        cls.Fixture = Fixture

    def setUp(self):
        super().setUp()
        f = self.Fixture(self.tmp)
        f.cr["entry_stages"] = ["decomposition"]
        self.manifest = self.path("change-links-fix-20261114T000000Z.json")
        dump(self.manifest, f.manifest)
        dump(self.path("change-request-CR-1-20261114T000000Z.json"), f.cr)

    def apply(self, records):
        dump(self.path("records.json"), records)
        return run("apply", "--manifest", self.manifest, "--cr", "CR-1", "--records", self.path("records.json"),
                   "--out-dir", self.tmp)

    def deltas(self):
        return glob.glob(self.path("change-delta-decomposition-CR-1-*.json"))

    @staticmethod
    def function(rid="C1.9", **body):
        b = {"name": "Read each carrier's rate table", "group": "C1", "use_cases": ["78"], "flows": ["DE.164"],
             "design_calls": ["CR-1.d"]}
        b.update(body)
        return {"id": rid, "action": "add", "kind": "function", "up": ["CR-1", "DE.164"], "body": b}

    @staticmethod
    def cluster(**body):
        b = {"cluster_id": "C1", "name": "Onboard", "entities": ["C1.1 Interview"], "internal_coupling_score": 0.5,
             "external_coupling_score": 0.25, "level_2_detail_populated": True,
             "level_2_relationship_evidence": "1 function, 1 flow.", "needs_subdivision": False,
             "consider_merging_level": True}
        b.update(body)
        return {"id": "C1", "action": "revise", "kind": "cluster", "up": ["CR-1"], "body": b}

    def test_a_good_function_record_writes_a_delta_and_ignores_extra_fields(self):
        code, so, se = self.apply([self.function()])
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)
        self.assertEqual(load(self.deltas()[0])["records"][0]["id"], "C1.9")

    def test_a_function_without_flows_is_refused_and_named(self):
        rec = self.function()
        del rec["body"]["flows"]
        code, so, se = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("C1.9", so)
        self.assertIn("flows", so)
        self.assertEqual(self.deltas(), [])

    def test_a_function_whose_group_differs_from_its_id_is_refused(self):
        code, so, _ = self.apply([self.function(group="C2")])
        self.assertEqual(code, 1)
        self.assertIn("group", so)

    def test_a_function_with_a_wrong_type_is_refused_and_named(self):
        code, so, _ = self.apply([self.function(use_cases="78")])
        self.assertEqual(code, 1)
        self.assertIn("C1.9", so)
        self.assertIn("use_cases", so)

    def test_a_good_cluster_record_is_accepted(self):
        code, so, se = self.apply([self.cluster()])
        self.assertEqual(code, 0, so + se)

    def test_a_cluster_without_coupling_scores_is_refused_and_names_each_field(self):
        rec = self.cluster()
        for k in ("internal_coupling_score", "external_coupling_score", "level_2_detail_populated",
                  "level_2_relationship_evidence"):
            del rec["body"][k]
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        for k in ("internal_coupling_score", "external_coupling_score", "level_2_detail_populated",
                  "level_2_relationship_evidence"):
            self.assertIn(f"C1: required field {k} is missing", so)
        self.assertEqual(self.deltas(), [])

    def test_a_cluster_with_a_score_out_of_range_is_refused(self):
        code, so, _ = self.apply([self.cluster(internal_coupling_score=3)])
        self.assertEqual(code, 1)
        self.assertIn("internal_coupling_score", so)

    def test_a_cluster_body_that_names_another_cluster_is_refused(self):
        code, so, _ = self.apply([self.cluster(cluster_id="C2")])
        self.assertEqual(code, 1)
        self.assertIn("cluster_id", so)

    def test_a_cluster_body_may_leave_cluster_id_to_the_record_id(self):
        rec = self.cluster()
        del rec["body"]["cluster_id"]
        self.assertEqual(self.apply([rec])[0], 0)

    def test_retire_needs_no_body(self):
        code, so, se = self.apply([{"id": "C1.9", "action": "retire", "kind": "function", "up": ["CR-1"]}])
        self.assertEqual(code, 0, so + se)

    def problems(self, records):
        """The problems apply finds, read straight from the function. One test may call it many times, where the
        command writes one delta file for each success and refuses two in the same second."""
        return DM.apply(records, None)

    def test_a_function_that_the_p8_rule_would_refuse_is_refused_by_apply(self):
        for body in ({"performers": ["Clerk", "Robot"]}, {"name": "Check the form or the photo"}):
            found = self.problems([self.function(**body)])
            self.assertTrue(found and all("C1.9" in p for p in found), body)
        for body in ({"performers": ["Clerk", "Robot"], "one_job_reason": "Both read one form."},
                     {"name": "Check the form or the photo", "one_job_reason": "Either item passes one check."}):
            self.assertEqual(self.problems([self.function(**body)]), [], body)

    def test_a_cluster_that_the_p6_p7_r25_or_r32_rules_would_refuse_is_refused_by_apply(self):
        ten = [f"C1.{i} Step {i}" for i in range(1, 11)]
        five = ["C1.1 A", "C1.2 B", "C1.3 C", "C1.4 D", "C1.5 E"]
        bad = [({"entities": ten, "needs_subdivision": True, "consider_merging_level": False}, "limit is 9"),
               ({"entities": ten}, "needs_subdivision"),
               ({"consider_merging_level": False}, "consider_merging_level"),
               ({"entities": five}, "consider_merging_level"),
               ({"level_2_detail_populated": False}, "level_2_detail_populated"),
               ({"level_2_relationship_evidence": "  "}, "level 2 relationship evidence")]
        for body, word in bad:
            found = self.problems([self.cluster(**body)])
            self.assertTrue(found, body)
            self.assertIn(word, " ".join(found), body)
            self.assertTrue(all(p.startswith("C1") for p in found), found)
        self.assertEqual(self.problems([self.cluster(entities=five, consider_merging_level=False)]), [])
        self.assertEqual(self.problems([self.cluster()]), [])

    def test_the_plane_field_group_and_direct_flow_records_of_the_proposed_targets(self):
        def rec(rid, body=None, action="revise", kind="x"):
            r = {"id": rid, "action": action, "kind": kind, "up": ["CR-1"]}
            if body is not None:
                r["body"] = body
            return r
        good = [rec("PLANE.complexity_measures", {"value": {"N1": 8, "N2": 2, "N3": 5, "N4": 6, "C_sum": 21,
                                                          "C_boothroyd_dewhurst": 4.31, "complexity_source": "sum"}}),
                rec("PLANE.delta_above_essential", {"value": 17}),
                rec("PLANE.conway_law_alignment", action="retire"),
                rec("GROUP.C6", {"name": "Audit the sales"}, "add"),
                rec("DIRECT.DE.09", {"from": "C1.3", "to": "C2.1"}, "add"),
                rec("CR1-plane-measures", {"N1": 1}, "add", "plane_measures")]
        self.assertEqual(self.problems(good), [])
        bad = [(rec("PLANE.nothing", {"value": 1}), "PLANE.nothing"),
               (rec("PLANE.delta_above_essential", {"value": "x"}), "delta_above_essential"),
               (rec("PLANE.delta_above_essential", {"delta": 1}), "field value is missing"),
               (rec("PLANE.essential_complexity", action="retire"), "essential_complexity"),
               (rec("GROUP.C6", {"title": "x"}, "add"), "name"),
               (rec("DIRECT.DE.09", {"from": "C1.3", "to": "C1.3"}, "add"), "DE.09"),
               (rec("DIRECT.DE.09", {"from": "C1.3"}, "add"), "field to"),
               (rec("CR-1-plane-measures", {"N1": 1}, "add", "plane_measures"), "CR-1-plane-measures")]
        for r, word in bad:
            found = self.problems([r])
            self.assertTrue(found, r)
            self.assertIn(word, " ".join(found), r)

    def test_stage_effect_and_plane_measures_get_the_shape_check_only(self):
        eff = {"id": "EFF.decomposition.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"],
               "body": {"effect": "No decomposition changes."}}
        pm = {"id": "CR1-plane-measures", "action": "add", "kind": "plane_measures", "up": ["CR-1"],
              "body": {"N1": 70, "note": "free text"}}
        code, so, se = self.apply([eff, pm])
        self.assertEqual(code, 0, so + se)

    def test_a_record_with_an_unknown_id_shape_is_refused(self):
        rec = self.function(rid="X.1")
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("X.1", so)

    def test_a_record_without_up_links_is_refused(self):
        rec = self.function()
        rec["up"] = []
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("no up-links", so)

    def test_every_problem_is_listed_not_only_the_first(self):
        a, b = self.function(), self.function("C1.8")
        del a["body"]["name"]
        del b["body"]["flows"]
        code, so, _ = self.apply([a, b])
        self.assertEqual(code, 1)
        self.assertIn("C1.9", so)
        self.assertIn("C1.8", so)


def c0(D):
    return D["level_1_clusters"][0]


def set_(obj, key, value):
    obj[key] = value


# One break per G-1 rule: (mutation of the clean plane file D and functions file X, the records the open change lists).
# A record rule only fails the record class for a record the open change lists, so those rows name C1.
G1_BREAKS = {
    "DEC.R01": (lambda D, X: set_(D, "_schema", "module-3.other.v1"), ()),
    "DEC.R02": (lambda D, X: set_(D, "_phase_status", "finished"), ()),
    "DEC.R03": (lambda D, X: set_(D, "decomposition_plane", "geology"), ()),
    "DEC.R04": (lambda D, X: set_(D, "plane_alignment_score", 1.5), ()),
    "DEC.R05": (lambda D, X: set_(D, "plane_rationale", 5), ()),
    "DEC.R06": (lambda D, X: set_(D["complexity_measures"], "N2", -1), ()),
    "DEC.R07": (lambda D, X: set_(D["complexity_measures"], "C_sum", D["complexity_measures"]["C_sum"] + 1), ()),
    "DEC.R08": (lambda D, X: set_(D["complexity_measures"], "C_boothroyd_dewhurst",
                                  D["complexity_measures"]["C_boothroyd_dewhurst"] + 1), ()),
    "DEC.R09": (lambda D, X: set_(D["complexity_measures"], "complexity_source", "other"), ()),
    "DEC.R10": (lambda D, X: D["complexity_derivations"]["sum"].pop("formula"), ()),
    "DEC.R11": (lambda D, X: set_(D["complexity_derivations"]["boothroyd_dewhurst"], "kb_source", 3), ()),
    "DEC.R12": (lambda D, X: set_(D, "essential_complexity", 1.5), ()),
    "DEC.R13": (lambda D, X: set_(D, "delta_above_essential", 1.5), ()),
    "DEC.R14": (lambda D, X: set_(D, "gratuitous_complexity_flag", "yes"), ()),
    "DEC.R15": (lambda D, X: set_(D, "level_1_clusters", []), ()),
    "DEC.R16": (lambda D, X: set_(c0(D), "name", 5), ("C1",)),
    "DEC.R17": (lambda D, X: set_(c0(D), "entities", []), ("C1",)),
    "DEC.R18": (lambda D, X: set_(c0(D), "internal_coupling_score", 2), ("C1",)),
    "DEC.R19": (lambda D, X: set_(c0(D), "level_2_detail_populated", "yes"), ("C1",)),
    "DEC.R20": (lambda D, X: set_(c0(D), "level_2_relationship_evidence", 5), ("C1",)),
    "DEC.R21": (lambda D, X: set_(c0(D), "needs_subdivision", "no"), ("C1",)),
    "DEC.R22": (lambda D, X: set_(D, "conway_law_alignment",
                                  {"target_organizational_structure": "Teams by agent", "aligned": True}), ()),
    "DEC.R23": (lambda D, X: set_(D, "method_refs", [{"phase": "phase-3"}]), ()),
    "DEC.R24": (lambda D, X: (set_(D, "_phase_status", "complete"), set_(c0(D), "level_2_detail_populated", False)), ()),
    "DEC.R25": (lambda D, X: set_(c0(D), "entities", [f"C1.{i} x" for i in range(1, 11)]), ("C1",)),
    "DEC.R26": (lambda D, X: (set_(D, "_phase_status", "complete"), set_(D, "plane_alignment_score", 0.3)), ()),
    "DEC.R28": (lambda D, X: set_(D["complexity_measures"], "N1", 99), ()),
    "DEC.R29": (lambda D, X: set_(D, "delta_above_essential", D["delta_above_essential"] + 1), ()),
    "DEC.R30": (lambda D, X: set_(D, "essential_complexity", D["complexity_measures"]["C_sum"]), ()),
    "DEC.R31": (lambda D, X: D["level_1_clusters"].pop(), ()),
    "DEC.R32": (lambda D, X: set_(c0(D), "consider_merging_level", False), ("C1",)),
    "DEC.R33": (lambda D, X: set_(c0(D), "internal_coupling_score", 0.123), ("C1",)),
    "DEC.R34": (lambda D, X: set_(D, "conway_law_alignment",
                                  {"target_organizational_structure": "Teams by agent", "aligned": False,
                                   "misalignment_notes": "The builders are organized by agent."}), ()),
    "DEC.R35": (lambda D, X: set_(D["complexity_derivations"]["sum"], "kb_section", "not the fixed text"), ()),
    "DEC.R36": (lambda D, X: set_(D, "plane_alignment_score", 0.5), ()),
    "DEC.R38": (lambda D, X: set_(c0(D), "entities", [f"C1.{i} x" for i in range(82)]), ("C1",)),
}
G1_RECORD_RULES = {"DEC.R16", "DEC.R17", "DEC.R18", "DEC.R19", "DEC.R20", "DEC.R21", "DEC.R25", "DEC.R32", "DEC.R33"}


class G1RuleTests(Contract):
    """The rules of G-1 section `decomposition`. DEC.R27 and DEC.R37 have no rule, see references/checks.md."""

    def g1(self, rep):
        return {r["rule_id"]: r for r in rep["rules"] if re.fullmatch(r"DEC\.R\d\d(\.baseline)?", r["rule_id"])}

    def report(self, D=None, X=None, F=None, change_records=()):
        cp, up = self.make_copy(D, X, F, change_records)
        code, rep, so, se = self.check(cp, up)
        self.assertIsNotNone(rep, so + se)
        return code, rep

    def test_the_clean_fixture_passes_every_rule_and_each_rule_has_a_break(self):
        code, rep = self.report()
        g1 = self.g1(rep)
        ids = {i for i in g1 if not i.endswith(".baseline")}
        self.assertEqual(ids, set(G1_BREAKS))
        self.assertEqual(len(ids), 36)
        self.assertFalse({"DEC.R27", "DEC.R37"} & ids)
        self.assertEqual({r["status"] for r in g1.values()}, {"pass"})
        self.assertEqual({i for i, r in g1.items() if r["class"] == "record"}, G1_RECORD_RULES)
        self.assertEqual({i for i in g1 if i.endswith(".baseline")}, {i + ".baseline" for i in G1_RECORD_RULES})

    def test_every_rule_names_its_own_id_as_the_guide_row(self):
        _, rep = self.report()
        for rid, r in self.g1(rep).items():
            self.assertEqual(r["guide_row"], rid.removesuffix(".baseline"))

    def test_each_rule_fails_when_its_one_condition_breaks(self):
        for rid, (mutate, changed) in G1_BREAKS.items():
            with self.subTest(rule=rid):
                D, X = copy.deepcopy(self.D), copy.deepcopy(self.X)
                mutate(D, X)
                code, rep = self.report(D, X, change_records=changed)
                self.assertEqual(code, 1)
                rule = self.g1(rep)[rid]
                self.assertEqual(rule["status"], "fail", rule)
                self.assertNotIn("not_run", rule)
                if rid in G1_RECORD_RULES:
                    self.assertEqual((rule["class"], rule["evidence"]), ("record", list(changed)))
                else:
                    self.assertEqual(rule["class"], "stage")
                    self.assertTrue(rule["evidence"], rule)

    def test_a_bad_cluster_the_change_does_not_list_is_counted_in_the_baseline_twin(self):
        D = copy.deepcopy(self.D)
        c0(D)["internal_coupling_score"] = 2
        _, rep = self.report(D=D, change_records=["C2"])
        by = self.g1(rep)
        self.assertEqual((by["DEC.R18"]["status"], by["DEC.R18"]["evidence"]), ("pass", []))
        self.assertEqual(by["DEC.R18.baseline"]["evidence"], ["C1"])
        self.assertEqual(by["DEC.R18.baseline"]["class"], "stage")

    def test_defaults_and_optional_fields_may_be_absent(self):
        D = copy.deepcopy(self.D)
        del D["complexity_derivations"]["boothroyd_dewhurst"]
        del D["complexity_derivations"]["sum"]["inputs"]
        for c in D["level_1_clusters"]:
            c.pop("needs_subdivision", None)
        _, rep = self.report(D=D)
        by = self.g1(rep)
        for rid in ("DEC.R10", "DEC.R11", "DEC.R21", "DEC.R35"):
            self.assertEqual(by[rid]["status"], "pass", by[rid])

    def test_optional_blocks_pass_when_present_and_well_formed(self):
        D = copy.deepcopy(self.D)
        D["conway_law_alignment"] = {"target_organizational_structure": "Teams by agent", "aligned": False,
                                     "misalignment_notes": "high_severity_advisory: the builders are organized by agent."}
        D["method_refs"] = [{"phase": "phase-3", "artifact": "C1", "relationship": "sourced_from", "note": "n"}]
        _, rep = self.report(D=D)
        self.assertEqual({r["status"] for r in self.g1(rep).values()}, {"pass"})

    def test_the_advisory_is_due_only_for_a_stated_structure_that_is_not_aligned(self):
        for cw in ({"target_organizational_structure": None, "aligned": False, "misalignment_notes": None},
                   {"target_organizational_structure": "Teams by step", "aligned": True, "misalignment_notes": None},
                   {"target_organizational_structure": "Teams by step", "aligned": None, "misalignment_notes": None}):
            D = copy.deepcopy(self.D)
            D["conway_law_alignment"] = cw
            _, rep = self.report(D=D)
            self.assertEqual(self.g1(rep)["DEC.R34"]["status"], "pass", cw)

    def test_unknown_keys_fail_no_rule_because_the_schema_rule_ignores_them(self):
        D = copy.deepcopy(self.D)
        D["extra"] = 1
        D["level_1_clusters"][1]["note"] = "x"
        D["complexity_derivations"]["sum"]["why"] = "x"
        D["conway_law_alignment"] = {"target_organizational_structure": None, "aligned": None, "misalignment_notes": None,
                                     "also": 1}
        code, rep = self.report(D=D)
        self.assertEqual(code, 0)
        self.assertEqual({r["status"] for r in rep["rules"]}, {"pass"})

    def test_the_sum_derivation_is_missing_when_the_block_is_gone(self):
        D = copy.deepcopy(self.D)
        del D["complexity_derivations"]["sum"]
        _, rep = self.report(D=D)
        by = self.g1(rep)
        self.assertEqual((by["DEC.R10"]["status"], by["DEC.R35"]["status"]), ("fail", "fail"))

    def test_r28_judges_n1_even_when_p2_blocks_the_flow_numbers(self):
        X, D = copy.deepcopy(self.X), copy.deepcopy(self.D)
        X["functions"][0]["flows"] = []
        D["complexity_measures"]["N1"] = 99
        _, rep = self.report(D=D, X=X)
        rule = self.g1(rep)["DEC.R28"]
        self.assertEqual(rule["status"], "fail")
        self.assertNotIn("not_run", rule)
        self.assertEqual(len(rule["evidence"]), 1)
        self.assertIn("N1", rule["evidence"][0])

    def test_r28_and_r33_say_why_they_did_not_run(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        _, rep = self.report(X=X)
        by = self.g1(rep)
        self.assertEqual(by["DEC.R28"]["evidence"], ["P1 to P4 failed, so N3 and N4 are not recomputed"])
        self.assertIs(by["DEC.R28"]["not_run"], True)
        self.assertEqual(by["DEC.R33.baseline"]["evidence"], ["P1 to P4 failed, so the scores are not recomputed"])
        self.assertIs(by["DEC.R33.baseline"]["not_run"], True)
        self.assertEqual((by["DEC.R33"]["class"], by["DEC.R33"]["status"]), ("record", "pass"))

    def test_r33_judges_the_scores_and_leaves_the_evidence_text_to_p9(self):
        D = copy.deepcopy(self.D)
        c0(D)["level_2_relationship_evidence"] = "A short description in the words of another author."
        _, rep = self.report(D=D, change_records=["C1"])
        self.assertEqual(self.g1(rep)["DEC.R33"]["status"], "pass")
        self.assertEqual(self.rules(rep)["DEC.P9"]["status"], "fail")
        c0(D)["external_coupling_score"] = 0.987
        _, rep = self.report(D=D, change_records=["C1"])
        self.assertEqual(self.g1(rep)["DEC.R33"]["evidence"], ["C1"])

    def test_r29_and_r30_are_not_run_when_the_numbers_they_compare_are_missing(self):
        D = copy.deepcopy(self.D)
        del D["essential_complexity"]
        _, rep = self.report(D=D)
        by = self.g1(rep)
        self.assertEqual(by["DEC.R12"]["status"], "fail")
        for rid in ("DEC.R29", "DEC.R30"):
            self.assertIs(by[rid]["not_run"], True, rid)
            self.assertEqual((by[rid]["class"], by[rid]["status"]), ("stage", "fail"))

    def test_a_copy_the_rules_cannot_read_is_never_a_traceback(self):
        D = copy.deepcopy(self.D)
        D["level_1_clusters"][0] = "C1"
        D["complexity_measures"] = []
        D["complexity_derivations"] = None
        code, rep = self.report(D=D)
        self.assertEqual(code, 1)
        self.assertEqual(SC.report_problems(rep), [])

    def test_r36_reads_the_rows_of_the_functions_file(self):
        X = copy.deepcopy(self.X)
        for r in X["plane_alignment"][:6]:
            r["aligned"] = False
        D = copy.deepcopy(self.D)
        D["plane_alignment_score"] = 0.5
        _, rep = self.report(D=D, X=X)
        self.assertEqual(self.g1(rep)["DEC.R36"]["status"], "pass")


STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
TARGETS_FILE = os.path.join(HERE, "fixtures", "decomposition-merge-targets.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def record(rid, action, kind, body=None):
    r = {"id": rid, "action": action, "kind": kind, "up": ["CR-1"]}
    if body is not None:
        r["body"] = body
    return r


def records_between(D0, X0, D1, X1):
    """The records that turn the files of the base cut into the files of the new cut, one per element that differs.
    The new files come from the older build command, so they hold every number the rules recompute."""
    out = []

    def diff(old, new, key, rid, kind, body_of):
        old = {e[key]: e for e in old}
        for e in new:
            if e[key] not in old:
                out.append(record(rid(e[key]), "add", kind, body_of(e)))
            elif old[e[key]] != e:
                out.append(record(rid(e[key]), "revise", kind, body_of(e)))
        for k in old:
            if k not in {e[key] for e in new}:
                out.append(record(rid(k), "retire", kind))
    diff(X0["functions"], X1["functions"], "id", lambda i: i, "function", lambda e: {k: v for k, v in e.items() if k != "id"})
    diff(X0["groups"], X1["groups"], "id", lambda i: "GROUP." + i, "group", lambda e: {"name": e["name"]})
    diff(D0["level_1_clusters"], D1["level_1_clusters"], "cluster_id", lambda i: i, "cluster", lambda e: dict(e))
    diff(X0["direct_flows"], X1["direct_flows"], "flow", lambda i: "DIRECT." + i, "direct_flow",
         lambda e: {"from": e["from"], "to": e["to"]})
    for k, v in D1.items():
        if k not in ("_schema", "level_1_clusters") and D0.get(k) != v:
            out.append(record("PLANE." + k, "revise" if k in D0 else "add", "plane_field", {"value": v}))
    return out


class FoldPath(Contract):
    """One well-formed change folds. Each record kind goes through apply, the merge targets and the contract check.

    The new cut of each case is built by the older build command, so its numbers are right. The records are the
    differences between the base cut and the new cut. Merging them into the base files must give the new files."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.before_proposal = [bare(t) for t in cls.proposal if not t["_new"]]

    # ---- helpers
    def variant(self, edit_spec, edit_flows):
        spec, flows = copy.deepcopy(SMALL_SPEC), copy.deepcopy(SMALL_FLOWS)
        edit_spec(spec)
        edit_flows(flows)
        k = len(os.listdir(self.tmp))
        dump(self.path(f"v{k}-spec.json"), spec)
        dump(self.path(f"v{k}-flows.json"), flows)
        code, so, se = run("build", "--spec", self.path(f"v{k}-spec.json"), "--flows", self.path(f"v{k}-flows.json"),
                           "--out", self.path(f"v{k}-built"))
        self.assertIn(code, (0, 1), so + se)
        D = load(self.path(f"v{k}-built", "decomposition-plane-v1.json"))
        X = load(self.path(f"v{k}-built", "decomposition-functions-v1.json"))
        D["complexity_derivations"]["sum"]["kb_section"] = KB_SECTION_SUM
        D["complexity_derivations"]["boothroyd_dewhurst"]["kb_section"] = KB_SECTION_BOOTHROYD
        return D, X, flows

    def fold(self, records, targets, D0, X0):
        """Merge the records as merge.py does. Returns the merged files and what landed where."""
        files = {PLANE_NAME: copy.deepcopy(D0), FUNCS_NAME: copy.deepcopy(X0)}
        errors, changed, landed, unread = [], [], {}, []
        for r in records:
            hits = self.MG.targets_for(targets, files, r["id"])
            if not hits and r.get("kind") == "stage_effect":
                hits = [(self.MG.EFFECTS_TARGET, self.MG.EFFECTS)]
            if not hits:
                if r.get("body"):
                    unread.append(r["id"])
                continue
            for t, name in hits:
                landed.setdefault(r["id"], []).append("effects" if name == self.MG.EFFECTS else t["pointer"])
                if name != self.MG.EFFECTS:
                    self.MG.apply_record(files[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, n in hits if n != self.MG.EFFECTS]:
                if i not in changed:
                    changed.append(i)
        return files[PLANE_NAME], files[FUNCS_NAME], changed, landed, unread, errors

    def measure(self, D, X, F, changed=()):
        cp, up = self.make_copy(D=D, X=X, F=F, change_records=list(changed))
        code, rep, so, se = self.check(cp, up)
        self.assertIsNotNone(rep, so + se)
        weights = {r["rule_id"]: max(1, len(r["evidence"])) for r in rep["rules"] if r["class"] == "stage" and r["status"] == "fail"}
        return rep, weights, {r["rule_id"] for r in rep["rules"] if r.get("not_run")}

    @staticmethod
    def gate(old, new):
        """The stage count of fold.py: failures before and after, a rule that did not run on either side left out."""
        skip = old[2] | new[2]
        before = sum(w for r, w in old[1].items() if r not in skip)
        after = sum(w for r, w in new[1].items() if r not in skip)
        worse = sorted(r for r, w in new[1].items() if r not in skip and w > old[1].get(r, 0))
        return before, after, worse, sorted(new[2] - old[2])

    def run_change(self, base, new, records, targets=None):
        """apply, merge with the targets, check. Returns (merged plane, merged functions, report, gate numbers, merge facts)."""
        (D0, X0, F0), (D1, X1, F1) = base, new
        self.assertEqual(DM.apply(records, None), [], "apply refuses a record of the change")
        D, X, changed, landed, unread, errors = self.fold(records, targets or self.targets, D0, X0)
        self.assertEqual((errors, unread), ([], []))
        old = self.measure(D0, X0, F0)
        after = self.measure(D, X, F1, changed)
        return D, X, after[0], self.gate(old, after), (changed, landed)

    def assert_folds(self, base, new, records, targets=None):
        D, X, rep, (before, after, worse, blocked), facts = self.run_change(base, new, records, targets)
        self.assertEqual((D, X), (new[0], new[1]), "the merged files are not the files of the new cut")
        self.assertEqual(rep["counts"]["record_failures"], 0, [r for r in rep["rules"] if r["class"] == "record" and r["status"] == "fail"])
        self.assertEqual((before, after, worse, blocked), (0, 0, [], []))
        return rep, facts

    def base(self):
        return self.D, self.X, self.F

    # ---- the proposal
    def test_the_proposal_keeps_the_stage_entries_in_order(self):
        with open(STAGES_FILE) as f:
            existing = json.load(f)["merge_targets"]["decomposition"]
        self.assertEqual([t for t in self.targets if t in existing], existing)
        self.assertEqual(self.before_proposal, [t for t in self.targets if t in self.before_proposal])

    def test_each_example_passes_apply_and_lands_in_its_place(self):
        examples = [t["_example"] for t in self.proposal]
        self.assertEqual(DM.apply(examples, None), [])
        D, X, changed, landed, unread, errors = self.fold(examples, self.targets, self.D, self.X)
        self.assertEqual((errors, unread), ([], []))
        self.assertEqual(landed, {"C1.3": ["/functions"], "GROUP.C6": ["/groups"], "C1": ["/level_1_clusters"],
                                  "DIRECT.DE.09": ["/direct_flows"], "PLANE.complexity_measures": [""],
                                  "CR1-plane-measures": ["effects"]})
        self.assertEqual(X["functions"][-1]["id"], "C1.3")
        self.assertEqual(X["groups"][-1], {"name": "Audit the sales", "id": "C6"})
        self.assertEqual(X["direct_flows"][-1], {"from": "C1.3", "to": "C2.1", "flow": "DE.09"})
        self.assertEqual(D["complexity_measures"]["N1"], 8)
        self.assertEqual(changed, ["C1.3", "GROUP.C6", "C6", "C1", "DIRECT.DE.09", "DE.09", "PLANE.complexity_measures",
                                   "complexity_measures", "CR1-plane-measures"])

    def test_the_stage_list_holds_the_proposed_targets(self):
        """Fails until the lead adds the three new entries of the proposal to stages.json."""
        with open(STAGES_FILE) as f:
            live = json.load(f)["merge_targets"]["decomposition"]
        self.assertEqual(live, self.targets)

    # ---- one record kind at a time
    def test_a_function_is_revised_alone_with_the_live_targets_and_the_proposed_ones(self):
        edit = lambda spec: next(f for f in spec["functions"] if f["id"] == "C1.1").update(use_cases=["1", "7"])
        new = self.variant(edit, lambda flows: None)
        records = records_between(self.D, self.X, new[0], new[1])
        self.assertEqual([(r["id"], r["action"]) for r in records], [("C1.1", "revise")])
        for targets in (self.targets, self.before_proposal):
            with self.subTest(targets=len(targets)):
                self.assert_folds(self.base(), new, records, targets)

    def test_a_function_added_alone_raises_the_stage_count(self):
        new = self.variant(add_stock_audit, add_stock_audit_flow)
        fn = [r for r in records_between(self.D, self.X, new[0], new[1]) if r["id"] == "C1.3"]
        self.assertEqual([r["action"] for r in fn], ["add"])
        D, X, rep, (before, after, worse, blocked), _ = self.run_change(self.base(), new, fn)
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertGreater(after, before)
        self.assertTrue({"DEC.P4", "DEC.R28"} <= set(worse) | set(blocked), (worse, blocked))

    def test_a_function_added_with_its_cluster_and_measures_folds(self):
        new = self.variant(add_stock_audit, add_stock_audit_flow)
        records = records_between(self.D, self.X, new[0], new[1])
        self.assertEqual([r["id"] for r in records], ["C1.3", "C1", "PLANE.complexity_measures",
                                                      "PLANE.complexity_derivations", "PLANE.delta_above_essential"])
        rep, (changed, landed) = self.assert_folds(self.base(), new, records)
        self.assertEqual(landed["PLANE.delta_above_essential"], [""])
        self.assertIn("complexity_measures", changed)
        self.assertEqual(rep["change_records"], changed)

    def test_with_the_live_targets_the_measures_land_in_the_effects_file_and_stay_stale(self):
        new = self.variant(add_stock_audit, add_stock_audit_flow)
        records = [r for r in records_between(self.D, self.X, new[0], new[1]) if not r["id"].startswith("PLANE.")]
        records.append(record("CR1-plane-measures", "add", "plane_measures", {"N1": 8, "N3": 5, "C_sum": 21}))
        D, X, rep, (before, after, worse, blocked), (changed, landed) = self.run_change(self.base(), new, records, self.before_proposal)
        self.assertEqual(landed["CR1-plane-measures"], ["effects"])
        self.assertEqual(D["complexity_measures"]["N1"], 7)
        self.assertGreater(after, before)
        self.assertIn("DEC.R28", worse)

    def test_a_function_whose_flow_crosses_clusters_needs_every_cluster_revised(self):
        new = self.variant(add_answer, add_answer_flow)
        records = records_between(self.D, self.X, new[0], new[1])
        clusters = [r["id"] for r in records if r["kind"] == "cluster"]
        self.assertEqual(clusters, ["C1", "C2", "C3", "C4", "C5"], "one more interface moves the external score of every cluster")
        self.assert_folds(self.base(), new, records)
        own_only = [r for r in records if r["kind"] != "cluster" or r["id"] == "C4"]
        D, X, rep, (before, after, worse, blocked), _ = self.run_change(self.base(), new, own_only)
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertGreater(after, before)
        rule = {r["rule_id"]: r for r in rep["rules"]}["DEC.R33.baseline"]
        self.assertEqual(rule["evidence"], ["C1", "C2", "C3", "C5"])

    def test_a_new_cluster_needs_its_group_record(self):
        new = self.variant(add_audit_cluster, add_audit_flow)
        records = records_between(self.D, self.X, new[0], new[1])
        self.assertEqual([r["id"] for r in records if r["kind"] in ("group", "cluster") and r["action"] == "add"], ["GROUP.C6", "C6"])
        self.assert_folds(self.base(), new, records)
        without = [r for r in records if r["kind"] != "group"]
        D, X, rep, (before, after, worse, blocked), _ = self.run_change(self.base(), new, without)
        self.assertGreater(after, before)
        self.assertIn("DEC.P4", worse)

    def test_a_direct_flow_needs_its_direct_flow_record(self):
        new = self.variant(add_direct_function, add_direct_flow)
        records = records_between(self.D, self.X, new[0], new[1])
        self.assertIn("DIRECT.DE.12", [r["id"] for r in records])
        self.assert_folds(self.base(), new, records)
        without = [r for r in records if r["kind"] != "direct_flow"]
        D, X, rep, (before, after, worse, blocked), _ = self.run_change(self.base(), new, without)
        self.assertGreater(after, before)

    def test_a_function_is_retired_with_its_cluster_and_measures(self):
        grown = self.variant(add_stock_audit, add_stock_audit_flow)
        records = records_between(grown[0], grown[1], self.D, self.X)
        self.assertEqual([(r["id"], r["action"]) for r in records][:2], [("C1.3", "retire"), ("C1", "revise")])
        self.assert_folds(grown, self.base(), records)

    def test_effect_records_land_in_the_effects_file_and_change_nothing(self):
        records = [record("EFF.decomposition.CR-1", "add", "stage_effect", {"effect": "No decomposition changes."}),
                   record("CR1-plane-measures", "add", "plane_measures", {"N1": 7})]
        for targets in (self.targets, self.before_proposal):
            D, X, rep, (before, after, worse, blocked), (changed, landed) = self.run_change(self.base(), self.base(), records, targets)
            self.assertEqual(landed, {"EFF.decomposition.CR-1": ["effects"], "CR1-plane-measures": ["effects"]})
            self.assertEqual((D, X), (self.D, self.X))
            self.assertEqual((rep["counts"], before, after), ({"record_failures": 0, "stage_failures": 0}, 0, 0))

    def test_a_record_of_the_older_targets_that_no_rule_can_pass_is_refused_by_apply_first(self):
        ten = [f"C1.{i} Step {i}" for i in range(1, 11)]
        bad = record("C1", "revise", "cluster", {**self.D["level_1_clusters"][0], "entities": ten, "needs_subdivision": True})
        self.assertTrue(DM.apply([bad], None))


def add_stock_audit(spec):
    spec["functions"].append({"id": "C1.3", "name": "Audit the stock check", "use_cases": ["1"], "flows": ["DE.09"]})


def add_stock_audit_flow(flows):
    flows["entries"].append(flow("DE.09", "P.1", "P.2", ["stock-check"], ["stock-audit"], "check", "1"))


def add_answer(spec):
    spec["functions"].append({"id": "C4.2", "name": "Reply to the buyer", "use_cases": ["4"], "flows": ["DE.10"]})


def add_answer_flow(flows):
    flows["entries"].append(flow("DE.10", "P.7", "EXT.01", ["order"], [], "answer", "4"))


def add_audit_cluster(spec):
    spec["groups"].append({"id": "C6", "name": "Audit the sales"})
    spec["functions"].append({"id": "C6.1", "name": "Audit the totals", "use_cases": ["6"], "flows": ["DE.11"]})


def add_audit_flow(flows):
    flows["entries"].append(flow("DE.11", "P.10", "P.11", ["report"], ["audit"], "report", "6"))


def add_direct_function(spec):
    spec["functions"].append({"id": "C2.3", "name": "Label the parcel", "use_cases": ["2"], "flows": ["DE.12"]})
    spec["direct_flows"].append({"flow": "DE.12", "from": "C1.2", "to": "C2.3"})


def add_direct_flow(flows):
    flows["entries"].append(flow("DE.12", "P.1", "P.3", [], [], "label", "2"))


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class DrawTests(Contract):
    def draw(self, cp, name="decomposition-20261115T120000Z.openflow.json"):
        out = self.path(name)
        code, so, se = run("draw", "--copy", cp, "--out", out)
        return code, (load(out) if os.path.exists(out) else None), so, se

    def test_draw_writes_one_page_that_carries_the_hash_of_the_copy(self):
        cp, _ = self.make_copy()
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(doc["source_sha256"], SC.copy_sha256(cp))
        self.assertEqual(len(doc["pages"]), 1)
        self.assertEqual(doc["pages"][0]["name"], "Decomposition")

    def test_the_page_has_a_frame_per_cluster_a_node_per_function_and_a_connector_per_direct_flow(self):
        cp, _ = self.make_copy()
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 0, so + se)
        page = doc["pages"][0]
        roots = [n for n in page["nodes"] if n["parentId"] is None]
        self.assertEqual(len(roots), 1, "the converter wraps the page in one root frame")
        inside = [n for n in page["nodes"] if n["parentId"] is not None]
        self.assertEqual(len(inside), len(self.D["level_1_clusters"]) + len(self.X["functions"]))
        label = {n["id"]: n["content"]["label"] for n in page["nodes"]}
        frames = [n for n in inside if n["parentId"] == roots[0]["id"]]
        self.assertEqual(sorted(n["content"]["label"] for n in frames),
                         sorted(f"{c['cluster_id']} {c['name']}" for c in self.D["level_1_clusters"]))
        for f in self.X["functions"]:
            node = next(n for n in inside if n["content"]["label"] == f"{f['id']} {f['name']}")
            self.assertTrue(label[node["parentId"]].startswith(f["group"] + " "), (f["id"], label[node["parentId"]]))
        conns = page["connectors"]
        self.assertEqual(len(conns), len(self.X["direct_flows"]))
        self.assertEqual(sorted(c["labels"][0]["text"] for c in conns), sorted(d["flow"] for d in self.X["direct_flows"]))
        self.assertEqual(len({c["id"] for c in conns}), len(conns))
        for c in conns:
            ends = (label[c["source"]["nodeId"]].split(" ")[0], label[c["target"]["nodeId"]].split(" ")[0])
            self.assertIn(ends, {(d["from"], d["to"]) for d in self.X["direct_flows"]})

    def test_a_function_in_no_cluster_is_bad_input(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["group"] = "C9"
        cp, _ = self.make_copy(X=X)
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)
        self.assertIn("C1.1", se)
        self.assertIn("C9", se)

    def test_a_direct_flow_with_an_unknown_end_is_bad_input(self):
        X = copy.deepcopy(self.X)
        X["direct_flows"][0]["to"] = "C9.9"
        cp, _ = self.make_copy(X=X)
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)
        self.assertIn("C9.9", se)

    def test_draw_never_overwrites_a_drawing(self):
        cp, _ = self.make_copy()
        self.assertEqual(self.draw(cp)[0], 0)
        out = self.path("decomposition-20261115T120000Z.openflow.json")
        before = read(out)
        code, so, se = run("draw", "--copy", cp, "--out", out)
        self.assertEqual(code, 2)
        self.assertEqual(read(out), before)

    def test_draw_needs_both_data_files_of_the_copy(self):
        cp, _ = self.make_copy()
        os.remove(os.path.join(cp, FUNCS_NAME))
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)


class BuildRefusalTests(Tmp):
    def build(self, spec):
        dump(self.path("spec.json"), spec)
        dump(self.path("flows.json"), SMALL_FLOWS)
        return run("build", "--spec", self.path("spec.json"), "--flows", self.path("flows.json"), "--out", self.path("built"))

    def test_a_build_with_a_true_essential_complexity_exits_3_and_writes_no_artifact(self):
        code, so, se = self.build({**SMALL_SPEC, "essential_complexity": True})
        self.assertEqual(code, 3, so + se)
        self.assertIn("essential_complexity", se)
        self.assertEqual(glob.glob(self.path("built", "*.json")), [])

    def test_a_corrected_spec_builds_into_the_folder_that_a_refused_build_used(self):
        self.build({**SMALL_SPEC, "essential_complexity": True})
        code, so, se = self.build(SMALL_SPEC)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(glob.glob(self.path("built", "*.json"))), 2)


if __name__ == "__main__":
    unittest.main()
