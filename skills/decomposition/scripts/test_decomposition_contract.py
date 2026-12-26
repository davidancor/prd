"""Tests for decomposition.py in the stage contract form. Run: /usr/local/bin/python3 test_decomposition_contract.py

The proof that the older commands did not change reads the private example and its snapshot. It is in test_private_decomposition.py.
The tests read no file outside this repository.
"""
import copy
import glob
import json
import os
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
    """The old commands and the contract commands run without -I, so the jsonschema module of the user site loads."""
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


def flow(fid, endpoints, payload):
    src, sink = endpoints
    reads, writes, cls, uc = payload
    notes = json.dumps({"use_cases": [uc], "reads": reads, "writes": writes, "flow_class": cls})
    return {"id": fid, "source": src, "sink": sink, "notes": notes}


SMALL_FLOWS = {"externals": {"EXT.01": "Customer", "EXT.02": "Courier"}, "entries": [
    flow("DE.01", ("EXT.01", "P.1"), ([], ["order"], "order", "1")),
    flow("DE.02", ("P.1", "P.2"), (["order"], ["stock-check"], "check", "1")),
    flow("DE.03", ("P.3", "P.4"), (["order"], ["parcel"], "parcel", "2")),
    flow("DE.04", ("P.4", "EXT.02"), (["parcel"], [], "parcel", "2")),
    flow("DE.05", ("P.5", "P.6"), (["parcel"], ["invoice"], "invoice", "3")),
    flow("DE.06", ("EXT.01", "P.7"), ([], ["question"], "question", "4")),
    flow("DE.07", ("P.8", "P.9"), (["invoice"], ["report"], "report", "5")),
    flow("DE.08", ("P.1", "P.2"), (["stock-check"], [], "check", "1"))]}

KB_SECTION_SUM = "sum of N1 to N4"
KB_SECTION_BOOTHROYD = "Boothroyd-Dewhurst cube root"
PLANE_NAME = "decomposition-plane-v1-2026-11-15.json"
FUNCS_NAME = "decomposition-functions-v1-2026-11-15.json"
FLOWS_NAME = "data-flows-v1-2026-11-15.json"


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

    def make_copy(self, **opts):
        """Write a copy folder and an upstream data-flows copy. Returns (copy, upstream)."""
        D, X, F = opts.get("D"), opts.get("X"), opts.get("F")
        change_records = opts.get("change_records", ())
        with_stage_files = opts.get("with_stage_files", False)
        with_effects = opts.get("with_effects", True)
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

    def check(self, cp, up=None, **opts):
        extra = opts.get("extra", ())
        isolated = opts.get("isolated", False)
        interp = opts.get("interp", ())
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
        cp, up = self.make_copy(D=D, X=X, F=F)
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

    def report_for(self, **opts):
        cp, up = self.make_copy(**opts)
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


def _target_rec(rid, body=None, **opts):
    r = {"id": rid, "action": opts.get("action", "revise"), "kind": opts.get("kind", "x"), "up": ["CR-1"]}
    if body is not None:
        r["body"] = body
    return r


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
        good = [_target_rec("PLANE.complexity_measures", {"value": {"N1": 8, "N2": 2, "N3": 5, "N4": 6, "C_sum": 21,
                                                                    "C_boothroyd_dewhurst": 4.31, "complexity_source": "sum"}}),
                _target_rec("PLANE.delta_above_essential", {"value": 17}),
                _target_rec("PLANE.conway_law_alignment", action="retire"),
                _target_rec("GROUP.C6", {"name": "Audit the sales"}, action="add"),
                _target_rec("DIRECT.DE.09", {"from": "C1.3", "to": "C2.1"}, action="add"),
                _target_rec("CR1-plane-measures", {"N1": 1}, action="add", kind="plane_measures")]
        self.assertEqual(self.problems(good), [])
        bad = [(_target_rec("PLANE.nothing", {"value": 1}), "PLANE.nothing"),
               (_target_rec("PLANE.delta_above_essential", {"value": "x"}), "delta_above_essential"),
               (_target_rec("PLANE.delta_above_essential", {"delta": 1}), "field value is missing"),
               (_target_rec("PLANE.essential_complexity", action="retire"), "essential_complexity"),
               (_target_rec("GROUP.C6", {"title": "x"}, action="add"), "name"),
               (_target_rec("DIRECT.DE.09", {"from": "C1.3", "to": "C1.3"}, action="add"), "DE.09"),
               (_target_rec("DIRECT.DE.09", {"from": "C1.3"}, action="add"), "field to"),
               (_target_rec("CR-1-plane-measures", {"N1": 1}, action="add", kind="plane_measures"), "CR-1-plane-measures")]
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
