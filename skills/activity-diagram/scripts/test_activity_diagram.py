"""Tests for activity_diagram.py, the owning script of the use-case-behavior stage.

Run: /usr/local/bin/python3 test_activity_diagram.py

The fixture is written in c1v shape: the phase-5 UCBD step flow. Every judged rule passes on it.
Each rule has one test that breaks the fixture in the one way the rule forbids.
The tests read no file outside this repository.
"""
import copy
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SKILLS = os.path.dirname(SKILL)
SCRIPT = os.path.join(HERE, "activity_diagram.py")
REFS = os.path.join(SKILL, "references")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, HERE)
import stage_contract as SC  # noqa: E402
import merge as MG  # noqa: E402
import activity_diagram as AD  # noqa: E402

TARGETS_FILE = os.path.join(HERE, "fixtures", "use-case-behavior-merge-targets.json")
STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")

COPY_NAME = "use-case-behaviors-20261115T000000Z.json"
CANVAS_REASON = "the activity canvas is not a stage artifact"
CONTEXT_REASON = "the context diagram is not an upstream copy of this stage"

# G-1 rows that read a drawing. They are not_run until the canvas is a stage artifact.
CANVAS_ROWS = list(range(31, 54)) + [64, 65, 66]
RECORD_CANVAS_ROWS = [n for n in CANVAS_ROWS if n in (32, 33, 34, 35, 36, 37) or 41 <= n <= 49 or n in (51, 53, 64)]
# G-1 rows with a rule that runs. R54 and R56 wait for R23.
JUDGED_STAGE = [1, 2, 3, 4, 5, 6, 7, 9, 67, 68]
JUDGED_RECORD = list(range(10, 31)) + [54, 56, 58, 60, 62]
NO_RULE = [8, 55, 59, 61, 63, 69, 70, 71, 72]


def rid(n):
    return f"UCB.R{n:02d}"


def run(*args, extra=(), isolated=False):
    cmd = [sys.executable, *(["-I"] if isolated else []), *extra, SCRIPT, *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def load(path):
    with open(path) as f:
        return json.load(f)


def dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def first_ucbd():
    return {
        "id": "p02-uc01", "uc_id": "UC01", "uc_name": "Check out a cart", "actor": "Customer",
        "trigger": "The customer opens the cart and starts checkout.", "priority": "must",
        "actor_goal": "The customer pays for the cart.",
        "also_appears_in": [{"phase": "phase-6-requirements-table", "artifact": "UC01.R01",
                             "relationship": "sourced_from", "note": "first requirement"}],
        "preconditions": [{"clause": "The cart holds at least one item.", "source": "interview"}],
        "postconditions": [{"clause": "The order is stored.", "source": "interview"}],
        "exit_criteria": ["The order record exists."],
        "steps": [
            {"step_number": 1, "actor": "actor", "action": "Starts checkout from the cart.",
             "alternate_branch": "payment declined", "notes": ["A decline continues in UC03."]},
            {"step_number": 2, "actor": "system", "action": "The system shall show the order summary.",
             "system_response": "The summary is on screen.", "step_budget_ms": 500,
             "step_budget_math": {"formula": "p95 = base + queue", "inputs": {"base": 200, "queue": "80"},
                                  "kb_source": "inline", "kb_section": "P95 envelope", "result": 280}},
            {"step_number": 3, "actor": "system", "action": "The system shall send a payment request to the payment gateway."},
            {"step_number": 4, "actor": "external", "action": "The payment gateway returns an approval."},
            {"step_number": 5, "actor": "system", "action": "The system shall store the order."},
        ],
        "notes": ["1. This behavior covers card checkout only."],
    }


def small_ucbd(n):
    return {
        "id": f"p02-uc0{n}", "uc_id": f"UC0{n}", "uc_name": f"Do job {n}", "actor": "Customer",
        "trigger": f"The customer asks for job {n}.", "priority": "should", "actor_goal": f"Job {n} is done.",
        "steps": [{"step_number": 1, "actor": "actor", "action": f"Asks for job {n}."},
                  {"step_number": 2, "actor": "system", "action": f"The system shall do job {n}."}],
        "notes": ["Scope: job only."],
    }


def clean_doc():
    return {
        "_schema": "module-2.phase-5-ucbd-step-flow.v1",
        "_output_path": "plans/use-case-behaviors-20261115T000000Z.json",
        "_phase_status": "in_progress",
        "_insertions": [{"phase_slug": "phase-5-ucbd-step-flow", "field_path": "ucbds[].exit_criteria",
                         "introduced_in": "1.1.0", "rationale": "Testable exits.", "kb_source": "inline"}],
        "metadata": {"phase_number": 5, "phase_slug": "ucbd-step-flow", "phase_name": "Phase 5, UCBD step flow",
                     "schema_version": "1.0.0", "project_id": 1, "project_name": "Parcel shop", "author": "test",
                     "generated_at": "2026-11-15T00:00:00Z", "generator": "test@0.1.0", "revision": 0},
        "ucbds": [first_ucbd(), small_ucbd(2), small_ucbd(3)],
    }


def clean_canvas():
    return {"format": "openflow", "pages": [
        {"id": "page-2", "nodes": [{"id": "uc01"}, {"id": "uc02"}, {"id": "gate0"}], "connectors": []},
        {"id": "page-9", "nodes": [{"id": "uc77"}], "connectors": []}]}


def use_case_record(rid_, number, action="add"):
    return {"id": rid_, "action": action, "kind": "use_case", "up": ["CR-1"], "body": {"number": number, "label": "x"}}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.n = 0

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class Contract(Tmp):
    def upstream(self, records=None, canvas=None, pages=("page-2",)):
        """A use-cases copy: stage-files.json that names one baseline canvas and holds use case records."""
        self.n += 1
        folder = self.path(f"up{self.n}")
        canvas_path = os.path.join(folder, "canvas.openflow.json")
        dump(canvas_path, canvas or clean_canvas())
        dump(os.path.join(folder, "stage-files.json"), {
            "_schema": "prd.stage-files.v1", "stage": "use-cases",
            "artifacts": [{"path": canvas_path, "sha256": "0" * 64, "kind": "baseline", "pages": list(pages)}],
            "records": records if records is not None else [use_case_record("uc03", 3)]})
        return folder

    def make_copy(self, doc=None, change_records=(), up=True, **kw):
        self.n += 1
        cp = self.path(f"copy{self.n}")
        dump(os.path.join(cp, COPY_NAME), doc if doc is not None else clean_doc())
        dump(os.path.join(cp, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "stage": "use-case-behavior",
                                                         "change_records": list(change_records)})
        dump(os.path.join(cp, "stage-effects.json"), {"_schema": "prd.stage-effects.v1", "stage": "use-case-behavior",
                                                      "records": [{"id": "EFF.use-case-behavior.CR-1", "kind": "stage_effect"}]})
        return cp, (self.upstream(**kw) if up is True else up)

    def check(self, cp, up=None, extra=(), isolated=False, interp=()):
        report = self.path(f"report{self.n}-{len(glob.glob(self.path('report*')))}.json")
        args = ["check", "--copy", cp, "--report", report, *extra]
        if up:
            args += ["--upstream", f"use-cases={up}"]
        code, so, se = run(*args, isolated=isolated, extra=interp)
        return code, (load(report) if os.path.exists(report) else None), so, se

    def run_check(self, doc=None, change_records=(), **kw):
        cp, up = self.make_copy(doc, change_records, **kw)
        code, rep, so, se = self.check(cp, up)
        self.assertIsNotNone(rep, so + se)
        return code, rep

    @staticmethod
    def rules(rep):
        return {r["rule_id"]: r for r in rep["rules"]}

    @staticmethod
    def failing(rep):
        """Rule ids that fail, without the .baseline suffix. not_run rules are left out."""
        return {r["rule_id"].removesuffix(".baseline") for r in rep["rules"] if r["status"] == "fail" and not r.get("not_run")}

    @staticmethod
    def not_run(rep):
        return {r["rule_id"]: r for r in rep["rules"] if r.get("not_run")}


class CleanCopyTests(Contract):
    def test_clean_copy_fails_only_on_the_rules_that_cannot_run_and_matches_the_report_schema(self):
        import jsonschema
        code, rep = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(self.failing(rep), set())
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertEqual(rep["counts"]["stage_failures"], len(self.not_run(rep)))
        jsonschema.validate(rep, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(rep), [])
        self.assertEqual(rep["stage"], "use-case-behavior")

    def test_every_row_with_a_rule_is_reported_and_each_record_row_has_a_baseline_entry(self):
        _, rep = self.run_check()
        ids = set(self.rules(rep))
        for n in JUDGED_STAGE + CANVAS_ROWS + [57]:
            self.assertIn(rid(n), ids)
        for n in JUDGED_RECORD:
            self.assertIn(rid(n), ids)
            self.assertIn(rid(n) + ".baseline", ids)
        for n in NO_RULE:
            self.assertNotIn(rid(n), ids)
        self.assertIn("UCB.S1", ids)
        self.assertIn("UCB.S1.root", ids)

    def test_the_guide_row_of_each_rule_is_its_rule_id(self):
        _, rep = self.run_check()
        by = self.rules(rep)
        for rid, r in by.items():
            self.assertEqual(r["guide_row"], rid.removesuffix(".baseline"))
        self.assertEqual(by["UCB.R67"]["class"], "stage")
        self.assertEqual(by["UCB.R10"]["class"], "record")

    def test_the_pinned_schemas_are_named_with_their_commit_and_hash(self):
        _, rep = self.run_check()
        names = {s["path"].rsplit("/", 1)[1]: s for s in rep["sources"]}
        self.assertEqual(sorted(names), ["phase-3-ucbd-setup.schema.json", "phase-4-start-end-conditions.schema.json",
                                         "phase-5-ucbd-step-flow.schema.json"])
        for name, s in names.items():
            self.assertEqual(s["commit"], "cfa37cd7")
            self.assertEqual(s["sha256"], sha(os.path.join(REFS, name)))
            self.assertEqual(s["path"], "skills/activity-diagram/references/" + name)

    def test_stage_effects_json_is_ignored(self):
        cp, up = self.make_copy()
        self.assertEqual(self.failing(self.check(cp, up)[1]), set())

    def test_the_c1v_name_ucbds_and_the_merge_target_name_records_both_hold_behaviors(self):
        doc = clean_doc()
        doc["records"] = doc.pop("ucbds")
        _, rep = self.run_check(doc)
        self.assertEqual(self.failing(rep), {"UCB.R07", "UCB.S1.root"})
        doc["records"][1]["uc_id"] = "bad"
        _, rep = self.run_check(doc)
        self.assertIn("UCB.R10", self.failing(rep))
        self.assertEqual(self.rules(rep)["UCB.R10.baseline"]["evidence"], ["p02-uc02"])

    def test_a_changed_record_in_records_is_judged_when_ucbds_also_exists(self):
        doc = clean_doc()
        doc["records"] = [{**small_ucbd(4), "uc_id": "bad"}]
        _, rep = self.run_check(doc)
        self.assertIn("UCB.R10", self.failing(rep))
        self.assertEqual(self.rules(rep)["UCB.R10.baseline"]["evidence"], ["p02-uc04"])

    def test_an_id_that_both_lists_use_is_reported_as_a_duplicate(self):
        doc = clean_doc()
        doc["records"] = [small_ucbd(2)]
        _, rep = self.run_check(doc)
        evidence = [e for r in rep["rules"] if r["status"] == "fail" and not r.get("not_run") for e in r["evidence"]]
        self.assertTrue(any("p02-uc02" in e for e in evidence), evidence)


class RuleMutationTests(Contract):
    """One break per rule. The rule id must fail, and the clean fixture must not."""

    @staticmethod
    def steps(d, i=0):
        return d["ucbds"][i]["steps"]

    def cases(self):
        u = lambda d, i=0: d["ucbds"][i]  # noqa: E731
        s = lambda d, j: d["ucbds"][0]["steps"][j]  # noqa: E731

        def put(d, path, value):
            node = d
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value

        def drop(d, *path):
            node = d
            for k in path[:-1]:
                node = node[k]
            del node[path[-1]]

        def many_steps(d):
            u(d)["steps"] = [{"step_number": i, "actor": "actor", "action": f"Does {i}."} for i in range(1, 18)]

        def two_roots_gone(d):
            drop(d, "metadata", "author")
            drop(d, "metadata", "generator")

        def unresolved(d):
            s(d, 0)["notes"] = ["TODO decide the retry rule"]
            u(d)["needs_user_input"] = True

        def no_ucbds(d):
            d["records"] = d.pop("ucbds")

        return [
            (1, lambda d: drop(d, "_schema")),
            (2, lambda d: drop(d, "_output_path")),
            (3, lambda d: put(d, ["_phase_status"], "finished")),
            (4, lambda d: put(d, ["metadata", "phase_number"], 13)),
            (5, lambda d: put(d, ["metadata", "revision"], -1)),
            (6, two_roots_gone),
            (7, no_ucbds),
            (9, lambda d: put(d, ["_insertions"], [{"phase_slug": "x"}])),
            (10, lambda d: put(d, ["ucbds", 0, "uc_id"], "U1")),
            (11, lambda d: drop(d, "ucbds", 0, "uc_name")),
            (12, lambda d: drop(d, "ucbds", 0, "actor")),
            (13, lambda d: drop(d, "ucbds", 0, "trigger")),
            (14, lambda d: drop(d, "ucbds", 0, "actor_goal")),
            (15, lambda d: drop(d, "ucbds", 0, "also_appears_in", 0, "artifact")),
            (16, lambda d: put(d, ["ucbds", 0, "also_appears_in", 0, "relationship"], "cites")),
            (17, lambda d: put(d, ["ucbds", 0, "preconditions", 0], {"state": "The cart holds an item."})),
            (18, lambda d: put(d, ["ucbds", 0, "postconditions"], ["The order is stored."])),
            (19, lambda d: put(d, ["ucbds", 0, "preconditions", 0, "source"], 5)),
            (20, lambda d: put(d, ["ucbds", 0, "exit_criteria"], "The order record exists.")),
            (21, lambda d: put(d, ["ucbds", 0, "steps"], [])),
            (22, lambda d: drop(d, "ucbds", 0, "steps", 0, "step_number")),
            (23, lambda d: put(d, ["ucbds", 0, "steps", 0, "actor"], "Customer")),
            (24, lambda d: drop(d, "ucbds", 0, "steps", 0, "action")),
            (25, lambda d: put(d, ["ucbds", 0, "steps", 1, "system_response"], 5)),
            (26, lambda d: put(d, ["ucbds", 0, "steps", 0, "alternate_branch"], 7)),
            (27, lambda d: put(d, ["ucbds", 0, "steps", 1, "step_budget_ms"], -5)),
            (28, lambda d: drop(d, "ucbds", 0, "steps", 1, "step_budget_math")),
            (29, lambda d: drop(d, "ucbds", 0, "steps", 1, "step_budget_math", "kb_source")),
            (30, lambda d: put(d, ["ucbds", 0, "steps", 1, "step_budget_math", "inputs"], {"a": [1]})),
            (54, lambda d: put(d, ["ucbds", 0, "steps", 1, "action"], "Show the order summary.")),
            (56, lambda d: put(d, ["ucbds", 0, "steps", 2, "actor"], "actor")),
            (58, lambda d: put(d, ["ucbds", 0, "notes"], [])),
            (60, lambda d: put(d, ["ucbds", 0, "preconditions"], [{"clause": f"State {i} holds."} for i in range(5)])),
            (62, many_steps),
            (67, lambda d: d["ucbds"].pop()),
            (68, unresolved),
        ]

    def test_each_rule_fails_on_its_own_break(self):
        from concurrent.futures import ThreadPoolExecutor
        jobs = []
        for n, mutate in self.cases():
            doc = clean_doc()
            mutate(doc)
            cp, up = self.make_copy(doc)
            jobs.append((n, cp, up, self.path(f"break-{n}.json")))

        def go(job):
            n, cp, up, report = job
            code, so, se = run("check", "--copy", cp, "--report", report, "--upstream", f"use-cases={up}")
            return n, code, load(report) if os.path.exists(report) else None, so + se

        with ThreadPoolExecutor(8) as pool:
            for n, code, rep, out in pool.map(go, jobs):
                with self.subTest(rule=rid(n)):
                    self.assertIsNotNone(rep, out)
                    self.assertEqual(code, 1)
                    self.assertIn(rid(n), self.failing(rep), sorted(self.failing(rep)))

    def test_every_judged_rule_has_a_break(self):
        covered = {n for n, _ in self.cases()}
        self.assertEqual(covered, set(JUDGED_STAGE + JUDGED_RECORD))

    def test_the_schema_rules_fail_on_their_own_break(self):
        doc = clean_doc()
        del doc["ucbds"][1]["priority"]
        _, rep = self.run_check(doc)
        by = self.rules(rep)
        self.assertEqual(by["UCB.S1.baseline"]["evidence"], ["p02-uc02"])
        self.assertEqual(by["UCB.S1.root"]["status"], "pass")
        doc = clean_doc()
        doc["_phase_status"] = "finished"
        del doc["metadata"]
        _, rep = self.run_check(doc)
        by = self.rules(rep)
        self.assertEqual(by["UCB.S1"]["status"], "pass")
        self.assertEqual(len(by["UCB.S1.root"]["evidence"]), 2)
        self.assertTrue(any("_phase_status" in e for e in by["UCB.S1.root"]["evidence"]), by["UCB.S1.root"])

    def test_a_key_the_c1v_schema_does_not_name_is_ignored_as_zod_does(self):
        doc = clean_doc()
        doc["ucbds"][0]["definition_key"] = "uc01"
        doc["ucbds"][0]["steps"][0]["basis"] = "derived"
        doc["extra_root_key"] = 1
        _, rep = self.run_check(doc)
        self.assertEqual(self.failing(rep), set())

    def test_optional_fields_may_be_absent(self):
        doc = clean_doc()
        for key in ("also_appears_in", "preconditions", "postconditions", "exit_criteria"):
            del doc["ucbds"][0][key]
        for key in ("system_response", "step_budget_ms", "step_budget_math"):
            del doc["ucbds"][0]["steps"][1][key]
        del doc["_insertions"]
        del doc["metadata"]["revision"]
        _, rep = self.run_check(doc)
        self.assertEqual(self.failing(rep), set())

    def test_rows_that_need_a_judgment_have_no_rule(self):
        # R55 names no technology, R59 states not actions, R61 transitional endings and R63 the system label.
        _, rep = self.run_check()
        self.assertEqual([i for i in self.rules(rep) if re.match(r"UCB\.R(08|55|59|61|63|69|7[0-2])\b", i)], [])


class RecordClassTests(Contract):
    def broken(self):
        doc = clean_doc()
        doc["ucbds"][1]["uc_id"] = "bad"
        return doc

    def test_a_bad_old_record_with_another_record_listed_is_counted_and_never_a_record_failure(self):
        _, rep = self.run_check(self.broken(), change_records=["p02-uc03"])
        rules = self.rules(rep)
        self.assertEqual(rules["UCB.R10"]["status"], "pass")
        self.assertEqual(rules["UCB.R10.baseline"]["evidence"], ["p02-uc02"])
        self.assertEqual(rules["UCB.R10.baseline"]["class"], "stage")
        self.assertEqual(rep["counts"]["record_failures"], 0)

    def test_the_same_record_listed_in_change_records_is_a_record_failure(self):
        _, rep = self.run_check(self.broken(), change_records=["p02-uc02"])
        rule = self.rules(rep)["UCB.R10"]
        self.assertEqual((rule["class"], rule["status"], rule["evidence"]), ("record", "fail", ["p02-uc02"]))
        self.assertEqual(self.rules(rep)["UCB.R10.baseline"]["evidence"], [])
        self.assertEqual(rep["counts"]["record_failures"], 2)  # R10 and S1, which also holds the uc_id pattern
        self.assertEqual(rep["change_records"], ["p02-uc02"])

    def test_a_record_with_no_id_is_named_by_its_uc_id(self):
        doc = clean_doc()
        del doc["ucbds"][1]["id"]
        doc["ucbds"][1]["actor"] = ""
        _, rep = self.run_check(doc)
        self.assertEqual(self.rules(rep)["UCB.R12.baseline"]["evidence"], ["UC02"])

    def test_two_behaviors_with_no_id_and_one_uc_id_stay_apart(self):
        doc = clean_doc()
        bad, good = first_ucbd(), first_ucbd()
        for b in (bad, good):
            del b["id"]
        del bad["uc_name"]
        doc["ucbds"] = [bad, good]
        _, rep = self.run_check(doc)
        self.assertEqual(self.rules(rep)["UCB.R11.baseline"]["evidence"], ["UC01"])

    def test_a_rule_about_the_whole_artifact_stays_a_stage_rule(self):
        doc = clean_doc()
        del doc["_schema"]
        _, rep = self.run_check(doc, change_records=["p02-uc01"])
        self.assertEqual(self.rules(rep)["UCB.R01"]["class"], "stage")
        self.assertEqual(rep["counts"]["record_failures"], 0)


class NotRunTests(Contract):
    def test_every_rule_that_reads_the_drawing_is_not_run_with_the_lead_reason(self):
        _, rep = self.run_check()
        nr = self.not_run(rep)
        for n in CANVAS_ROWS:
            key = rid(n) + (".baseline" if n in RECORD_CANVAS_ROWS else "")
            self.assertIn(key, nr, key)
            self.assertEqual(nr[key]["evidence"], [CANVAS_REASON])
            self.assertEqual((nr[key]["class"], nr[key]["status"]), ("stage", "fail"))

    def test_the_record_entry_of_a_not_run_record_rule_passes_and_is_not_marked(self):
        _, rep = self.run_check()
        rec = self.rules(rep)["UCB.R41"]
        self.assertEqual((rec["class"], rec["status"], rec["evidence"]), ("record", "pass", []))
        self.assertNotIn("not_run", rec)

    def test_the_revision_rule_is_not_run_when_the_file_has_no_metadata_object(self):
        doc = clean_doc()
        del doc["metadata"]
        _, rep = self.run_check(doc)
        rule = self.rules(rep)["UCB.R05"]
        self.assertIs(rule["not_run"], True)
        self.assertEqual(rule["evidence"], ["the file has no metadata object, see UCB.R04 and UCB.R06"])
        self.assertIn("UCB.R04", self.failing(rep))

    def test_the_context_diagram_rule_is_not_run(self):
        _, rep = self.run_check()
        rule = self.rules(rep)["UCB.R57.baseline"]
        self.assertIs(rule["not_run"], True)
        self.assertEqual(rule["evidence"], [CONTEXT_REASON])

    def test_the_exact_set_of_not_run_rules(self):
        _, rep = self.run_check()
        expected = {rid(n) + (".baseline" if n in RECORD_CANVAS_ROWS + [57] else "") for n in CANVAS_ROWS + [57]}
        self.assertEqual(set(self.not_run(rep)), expected)
        self.assertEqual(len(expected), 27)

    def test_bad_step_actors_block_the_rules_that_select_steps_by_actor(self):
        doc = clean_doc()
        doc["ucbds"][0]["steps"][0]["actor"] = "Customer"
        _, rep = self.run_check(doc)
        nr = self.not_run(rep)
        for n in (54, 56):
            self.assertEqual(nr[rid(n) + ".baseline"]["evidence"],
                             ["UCB.R23 failed, so system and external steps cannot be told apart"])
        self.assertIn("UCB.R23", self.failing(rep))
        self.assertNotIn("UCB.R54", self.failing(rep))

    def test_each_not_run_rule_counts_one_stage_failure(self):
        _, rep = self.run_check()
        self.assertEqual(rep["counts"]["stage_failures"], 27)
        self.assertEqual(rep["counts"]["record_failures"], 0)


class UseCaseCoverageTests(Contract):
    """R67 reads the use-cases copy. UC72 is the behavior id of use case uc72."""

    def run_r67(self, doc=None, **kw):
        _, rep = self.run_check(doc, **kw)
        return self.rules(rep)["UCB.R67"]

    def test_clean_copy_covers_canvas_nodes_and_records(self):
        self.assertEqual(self.run_r67()["status"], "pass")

    def test_a_use_case_with_no_behavior_is_named(self):
        doc = clean_doc()
        doc["ucbds"].pop()
        rule = self.run_r67(doc)
        self.assertEqual(rule["status"], "fail")
        self.assertEqual(len(rule["evidence"]), 1)
        self.assertIn("uc03", rule["evidence"][0])
        self.assertIn("UC03", rule["evidence"][0])

    def test_a_use_case_that_a_change_added_needs_a_behavior(self):
        rule = self.run_r67(records=[use_case_record("uc03", 3), use_case_record("uc99", 99)])
        self.assertEqual([e.split(":")[0] for e in rule["evidence"]], ["uc99"])

    def test_a_retired_use_case_needs_no_behavior(self):
        doc = clean_doc()
        doc["ucbds"].pop()
        rule = self.run_r67(doc, records=[use_case_record("uc03", 3), use_case_record("uc03", 3, "retire")])
        self.assertEqual(rule["status"], "pass")

    def test_a_node_on_a_page_the_copy_does_not_list_is_not_a_use_case(self):
        self.assertEqual(self.run_r67(pages=("page-2",))["status"], "pass")
        rule = self.run_r67(pages=("page-2", "page-9"))
        self.assertEqual([e.split(":")[0] for e in rule["evidence"]], ["uc77"])

    def test_a_use_case_id_with_no_ucnn_form_cannot_have_a_record(self):
        rule = self.run_r67(records=[use_case_record("uc03", 3), use_case_record("i16", "I16")])
        self.assertEqual([e.split(":")[0] for e in rule["evidence"]], ["i16"])
        self.assertIn("no UCnn form", rule["evidence"][0])

    def test_a_behavior_joins_on_uc_id_only(self):
        doc = clean_doc()
        doc["ucbds"][2]["definition_key"] = "uc03"
        doc["ucbds"][2]["uc_id"] = "UC09"
        rule = self.run_r67(doc)
        self.assertEqual([e.split(":")[0] for e in rule["evidence"]], ["uc03"])

    def test_one_use_case_drawn_under_two_ids_is_listed_once(self):
        canvas = clean_canvas()
        canvas["pages"][0]["nodes"].append({"id": "uc1"})
        doc = clean_doc()
        del doc["ucbds"][0]
        rule = self.run_r67(doc, canvas=canvas)
        self.assertEqual(len(rule["evidence"]), 1)
        self.assertIn("UC01", rule["evidence"][0])

    def test_a_second_behavior_for_one_use_case_is_allowed(self):
        doc = clean_doc()
        extra = small_ucbd(2)
        extra["id"] = "cr1-uc02"
        doc["ucbds"].append(extra)
        self.assertEqual(self.run_r67(doc)["status"], "pass")

    def test_a_use_case_id_with_a_hyphen_is_read_as_the_use_cases_stage_writes_it(self):
        rule = self.run_r67(records=[use_case_record("uc-03", 3), use_case_record("uc-99", 99)])
        self.assertEqual([e.split(":")[0] for e in rule["evidence"]], ["uc-99"])
        self.assertIn("UC99", rule["evidence"][0])

    def test_no_upstream_copy_makes_the_rule_not_run_and_the_rest_run(self):
        cp, _ = self.make_copy()
        code, rep, so, se = self.check(cp)
        self.assertEqual(code, 1, so + se)
        rule = self.rules(rep)["UCB.R67"]
        self.assertIs(rule["not_run"], True)
        self.assertEqual(rule["evidence"], ["check needs --upstream use-cases=<copy>"])
        self.assertEqual(self.failing(rep), set())

    def test_an_unreadable_canvas_makes_the_rule_not_run(self):
        cp, up = self.make_copy()
        os.remove(os.path.join(up, "canvas.openflow.json"))
        rule = self.rules(self.check(cp, up)[1])["UCB.R67"]
        self.assertIs(rule["not_run"], True)
        self.assertIn("canvas.openflow.json cannot be read", rule["evidence"][0])

    def test_an_upstream_copy_without_stage_files_is_bad_input(self):
        cp, up = self.make_copy()
        os.remove(os.path.join(up, "stage-files.json"))
        dump(os.path.join(up, "other.json"), {})
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)
        self.assertIn("stage-files.json", se)


class UnresolvedFlagTests(Contract):
    def test_each_flag_is_named_by_json_pointer(self):
        doc = clean_doc()
        doc["ucbds"][0]["needs_user_input"] = True
        doc["ucbds"][1]["steps"][0]["action"] = "Asks for job 2, TBD."
        _, rep = self.run_check(doc)
        self.assertEqual(sorted(self.rules(rep)["UCB.R68"]["evidence"]),
                         ["/ucbds/0/needs_user_input", "/ucbds/1/steps/0/action"])

    def test_a_flag_set_to_false_and_a_word_that_only_contains_tbd_pass(self):
        doc = clean_doc()
        doc["ucbds"][0]["needs_user_input"] = False
        doc["ucbds"][1]["steps"][0]["action"] = "Asks for a TODOS list."
        _, rep = self.run_check(doc)
        self.assertEqual(self.rules(rep)["UCB.R68"]["status"], "pass")


class BadInputTests(Contract):
    def test_copy_without_the_behaviors_file_exits_2(self):
        cp, up = self.make_copy()
        os.remove(os.path.join(cp, COPY_NAME))
        dump(os.path.join(cp, "other.json"), {})
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)

    def test_a_behaviors_file_that_is_not_an_object_exits_2(self):
        cp, up = self.make_copy(doc=[])
        self.assertEqual(self.check(cp, up)[0], 2)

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
        code, so, se = run("check", "--copy", cp, "--report", report, "--upstream", f"use-cases={up}")
        self.assertEqual(code, 2)
        with open(report) as f:
            self.assertEqual(f.read(), "keep")

    def test_a_record_that_is_not_an_object_is_reported_and_does_not_crash(self):
        doc = clean_doc()
        doc["ucbds"].append("junk")
        code, rep = self.run_check(doc)
        self.assertEqual(code, 1)
        self.assertIn("UCB.S1", self.failing(rep))


class CommandTests(Contract):
    def test_draw_is_not_built_and_exits_2(self):
        cp, _ = self.make_copy()
        out = self.path("use-case-behavior-20261115T000000Z.openflow.json")
        code, so, se = run("draw", "--copy", cp, "--out", out)
        self.assertEqual(code, 2)
        self.assertIn("not built", se)
        self.assertFalse(os.path.exists(out))

    def test_there_is_no_older_command(self):
        code, so, se = run("build")
        self.assertEqual(code, 2)
        self.assertIn("apply and check", se)


REVIEW_TESTS = ["one_obligation", "observer_check", "no_promise_away", "faithful"]


def package():
    """name -> document of a fresh behavior package."""
    return {"behaviors.json": {"records": [first_ucbd(), small_ucbd(2), small_ucbd(3)]},
            "verification.json": {"reviews": [{"kind": "independent", "row_ids": ["p02-uc01", "p02-uc02", "p02-uc03"],
                                               "tests": list(REVIEW_TESTS)}]}}


class PackageCheckTests(Contract):
    def check_package(self, pkg):
        folder = self.path("package")
        for name, doc in pkg.items():
            dump(os.path.join(folder, name), doc)
        report = self.path("package-report.json")
        code, so, se = run("check", "--package", folder, "--report", report, "--upstream", f"use-cases={self.upstream()}")
        return code, (load(report) if os.path.exists(report) else None), so, se

    @staticmethod
    def evidence(rep, rid):
        return next(r for r in rep["rules"] if r["rule_id"] == rid)["evidence"]

    def test_a_clean_fresh_package_passes_with_exit_0(self):
        code, rep, so, se = self.check_package(package())
        self.assertEqual((code, rep["verdict"]), (0, "pass"), so + se)
        self.assertEqual(SC.report_problems(rep), [])

    def test_a_behavior_id_used_twice_fails_UCB_P1_with_that_id(self):
        pkg = package()
        pkg["behaviors.json"]["records"][2]["id"] = "p02-uc02"
        code, rep, _, _ = self.check_package(pkg)
        self.assertEqual(code, 1)
        self.assertIn("p02-uc02", " ".join(self.evidence(rep, "UCB.P1")))

    def test_a_use_case_of_the_upstream_with_no_behavior_fails_UCB_P2_with_that_use_case(self):
        pkg = package()
        del pkg["behaviors.json"]["records"][2]
        code, rep, _, _ = self.check_package(pkg)
        self.assertEqual(code, 1)
        self.assertIn("UC03", " ".join(self.evidence(rep, "UCB.P2")))

    def test_a_behavior_that_no_independent_read_covers_fails_UCB_P3_with_its_id(self):
        pkg = package()
        pkg["verification.json"]["reviews"][0]["row_ids"] = ["p02-uc01", "p02-uc02"]
        code, rep, _, _ = self.check_package(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(rep, "UCB.P3"), ["p02-uc03"])

    def test_a_read_that_leaves_out_one_of_the_four_tests_covers_no_behavior(self):
        pkg = package()
        pkg["verification.json"]["reviews"][0]["tests"] = REVIEW_TESTS[:3]
        code, rep, _, _ = self.check_package(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(rep, "UCB.P3"), ["p02-uc01", "p02-uc02", "p02-uc03"])

    def test_a_package_without_behaviors_json_exits_2(self):
        pkg = package()
        del pkg["behaviors.json"]
        code, rep, _, se = self.check_package(pkg)
        self.assertEqual((code, rep), (2, None), se)
        self.assertIn("behaviors.json", se)


class PinTests(unittest.TestCase):
    def test_sources_md_records_the_hash_of_each_pinned_schema(self):
        text = open(os.path.join(REFS, "sources.md")).read()
        self.assertIn("cfa37cd7", text)
        for name in ("phase-3-ucbd-setup", "phase-4-start-end-conditions", "phase-5-ucbd-step-flow", "phase-10-sysml-activity"):
            self.assertIn(sha(os.path.join(REFS, name + ".schema.json")), text, name)

    def test_the_phase_5_item_holds_every_field_of_phase_3_and_phase_4(self):
        def props(name):
            return load(os.path.join(REFS, name + ".schema.json"))["properties"]["ucbds"]["items"]["properties"]
        p5 = props("phase-5-ucbd-step-flow")
        for name in ("phase-3-ucbd-setup", "phase-4-start-end-conditions"):
            self.assertEqual(set(props(name)) - set(p5), set(), name)


class ApplyTests(Tmp):
    """apply writes a delta only when every record passes the record rules and the item schema."""

    @classmethod
    def setUpClass(cls):
        from test_change import Fixture
        cls.Fixture = Fixture

    def setUp(self):
        super().setUp()
        f = self.Fixture(self.tmp)
        f.cr["entry_stages"] = ["use-case-behavior"]
        self.manifest = self.path("change-links-fix-20261114T000000Z.json")
        dump(self.manifest, f.manifest)
        dump(self.path("change-request-CR-1-20261114T000000Z.json"), f.cr)

    def apply(self, records):
        dump(self.path("records.json"), records)
        return run("apply", "--manifest", self.manifest, "--cr", "CR-1", "--records", self.path("records.json"),
                   "--out-dir", self.tmp)

    def deltas(self):
        return glob.glob(self.path("change-delta-use-case-behavior-CR-1-*.json"))

    @staticmethod
    def behavior(rec_id="cr1-uc04", **body):
        b = first_ucbd()
        del b["id"]
        b.update({"uc_id": "UC04"})
        b.update(body)
        return {"id": rec_id, "action": "add", "kind": "behavior", "up": ["CR-1", "uc04"], "body": b}

    def test_a_good_c1v_record_writes_a_delta(self):
        code, so, se = self.apply([self.behavior()])
        self.assertEqual(code, 0, so + se)
        self.assertEqual(load(self.deltas()[0])["records"][0]["id"], "cr1-uc04")

    def test_a_record_that_breaks_a_rule_is_refused_and_named_with_the_rule(self):
        rec = self.behavior()
        del rec["body"]["uc_name"]
        rec["body"]["steps"][0]["step_number"] = 0
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("cr1-uc04", so)
        self.assertIn("UCB.R11", so)
        self.assertIn("UCB.R22", so)
        self.assertEqual(self.deltas(), [])

    def test_a_record_that_the_item_schema_refuses_is_named(self):
        rec = self.behavior()
        del rec["body"]["priority"]
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("UCB.S1", so)
        self.assertIn("priority", so)

    def test_the_older_shape_of_a_behavior_is_refused(self):
        older = {"definition_key": "uc04", "source": {"page_id": "page-2", "label": "4. x"}, "source_actors": ["Business Owner"],
               "trigger": "The Business Owner starts.", "preconditions": [{"state": "A state.", "basis": "derived"}],
               "steps": [{"id": "S01", "actor": "The System", "action": "The system shall do it.", "basis": "draft"}],
               "postconditions": ["Done."], "includes": [], "alternatives": [], "primary_actor": "Business Owner"}
        code, so, _ = self.apply([{"id": "cr1-uc04", "action": "add", "kind": "behavior", "up": ["CR-1"], "body": older}])
        self.assertEqual(code, 1)
        for rule in ("UCB.R10", "UCB.R22", "UCB.R23", "UCB.R17"):
            self.assertIn(rule, so)

    def test_the_actor_rule_blocks_the_chain_rules_in_apply_too(self):
        rec = self.behavior()
        rec["body"]["steps"][0]["actor"] = "Customer"
        code, so, _ = self.apply([rec])
        self.assertIn("UCB.R23", so)
        self.assertNotIn("UCB.R54", so)

    def test_the_id_must_match_the_merge_target(self):
        code, so, _ = self.apply([self.behavior("x-uc04")])
        self.assertEqual(code, 1)
        self.assertIn("x-uc04", so)

    def test_a_record_without_up_links_is_refused(self):
        rec = self.behavior()
        rec["up"] = []
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("no up-links", so)

    def test_retire_needs_no_body(self):
        code, so, se = self.apply([{"id": "p02-uc09", "action": "retire", "kind": "behavior", "up": ["CR-1"]}])
        self.assertEqual(code, 0, so + se)

    def test_stage_effect_gets_the_shape_check_only(self):
        eff = {"id": "EFF.use-case-behavior.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"],
               "body": {"effect": "No behavior changes."}}
        code, so, se = self.apply([eff])
        self.assertEqual(code, 0, so + se)

    def test_every_problem_is_listed_not_only_the_first(self):
        a, b = self.behavior("cr1-uc04"), self.behavior("cr1-uc05", uc_id="UC05")
        del a["body"]["trigger"]
        del b["body"]["actor_goal"]
        code, so, _ = self.apply([a, b])
        self.assertEqual(code, 1)
        self.assertIn("cr1-uc04", so)
        self.assertIn("cr1-uc05", so)


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def module_body(n, **kw):
    """The body of a module-shape behavior record: the c1v UCBD item, with no id and no uc_id."""
    b = small_ucbd(n)
    del b["id"], b["uc_id"]
    b.update(kw)
    return b


def behavior_record(rid_, action="add", body=None, up=("CR-51", "uc04")):
    r = {"id": rid_, "action": action, "kind": "behavior", "up": list(up)}
    if body is not None:
        r["body"] = body
    return r


class FoldPath(Contract):
    """One well-formed record of each kind gets through apply, the merge targets and the check without a new failure."""

    @classmethod
    def setUpClass(cls):
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        with open(STAGES_FILE) as f:
            cls.live = json.load(f)["merge_targets"]["use-case-behavior"]

    @staticmethod
    def module_doc():
        doc = clean_doc()
        for u in doc["ucbds"]:
            del u["id"]  # a file in module shape holds no merge id, uc_id is the key
        return doc

    @staticmethod
    def records_doc():
        doc = clean_doc()
        doc["records"] = doc.pop("ucbds")
        return doc

    @staticmethod
    def fold(doc, targets, recs):
        files = {COPY_NAME: json.loads(json.dumps(doc))}
        errors, changed = [], []
        for r in recs:
            hits = MG.targets_for(targets, files, r["id"])
            for t, name in hits:
                MG.apply_record(files[name], name, t, r, errors)
            for i in [r["id"]] + [MG.element_id(t, r["id"]) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
        return files[COPY_NAME], changed, errors

    @staticmethod
    def weights(rep):
        return {r["rule_id"]: max(1, len(r["evidence"])) for r in rep["rules"]
                if r["class"] == "stage" and r["status"] == "fail" and not r.get("not_run")}

    def prove(self, doc, targets, recs, after_use_cases):
        """Apply, merge, check. Returns (record failures, weights before, weights after, report after)."""
        self.assertEqual(AD.apply(recs, None), [])
        merged, changed, errors = self.fold(doc, targets, recs)
        self.assertEqual(errors, [])
        before = self.run_check(doc, records=[use_case_record("uc03", 3)])[1]
        after = self.run_check(merged, change_records=changed, records=after_use_cases)[1]
        self.assertEqual(after["change_records"], changed)
        self.assertEqual(after["counts"]["record_failures"], 0, [r for r in after["rules"] if r["class"] == "record" and r["status"] == "fail"])
        wb, wa = self.weights(before), self.weights(after)
        self.assertLessEqual(sum(wa.values()), sum(wb.values()), wa)
        self.assertEqual({k: v for k, v in wa.items() if v > wb.get(k, 0)}, {})
        self.assertLessEqual(self.not_run(after).keys(), self.not_run(before).keys())
        return after

    def new_use_cases(self):
        return [use_case_record("uc03", 3), use_case_record("uc04", 4)]

    def test_the_proposal_keeps_the_live_targets_in_order(self):
        self.assertEqual([t for t in self.targets if t in self.live], self.live)

    def test_the_live_stage_list_holds_the_proposed_targets(self):
        # Expected to fail until the lead adds the /ucbds target to skills/change/stages.json, merge_targets, use-case-behavior.
        self.assertEqual(self.live, self.targets)

    def test_a_module_shape_behavior_is_added_at_ucbds_and_reads_its_use_case_by_uc_id(self):
        rec = behavior_record("UC04", body=module_body(4))
        after = self.prove(self.module_doc(), self.targets, [rec], self.new_use_cases())
        by = self.rules(after)
        self.assertEqual(by["UCB.R67"]["status"], "pass")
        self.assertEqual(by["UCB.R10"]["evidence"], [])
        merged, changed, _ = self.fold(self.module_doc(), self.targets, [rec])
        self.assertEqual(changed, ["UC04"])
        self.assertEqual(merged["ucbds"][-1]["uc_id"], "UC04")
        self.assertNotIn("id", merged["ucbds"][-1])

    def test_a_new_use_case_with_no_behavior_raises_r67_and_the_companion_record_clears_it(self):
        _, rep = self.run_check(self.module_doc(), records=self.new_use_cases())
        self.assertEqual([e.split(":")[0] for e in self.rules(rep)["UCB.R67"]["evidence"]], ["uc04"])
        rec = behavior_record("UC04", body=module_body(4))
        merged, changed, errors = self.fold(self.module_doc(), self.targets, [rec])
        self.assertEqual(errors, [])
        _, rep = self.run_check(merged, change_records=changed, records=self.new_use_cases())
        self.assertEqual(self.rules(rep)["UCB.R67"]["status"], "pass")

    def test_a_module_shape_behavior_is_revised_at_ucbds_with_a_whole_body(self):
        rec = behavior_record("UC02", "revise", module_body(2, uc_name="Do job 2 again"), up=("CR-51", "uc02"))
        after = self.prove(self.module_doc(), self.targets, [rec], [use_case_record("uc03", 3)])
        merged, changed, _ = self.fold(self.module_doc(), self.targets, [rec])
        self.assertEqual(changed, ["UC02"])
        self.assertEqual(next(u for u in merged["ucbds"] if u["uc_id"] == "UC02")["uc_name"], "Do job 2 again")
        self.assertEqual(len(merged["ucbds"]), 3)
        self.assertEqual(self.rules(after)["UCB.R67"]["status"], "pass")

    def test_a_module_shape_behavior_is_retired_with_its_use_case(self):
        rec = behavior_record("UC03", "retire", up=("CR-51", "uc03"))
        gone = [use_case_record("uc03", 3), use_case_record("uc03", 3, "retire")]
        self.prove(self.module_doc(), self.targets, [rec], gone)
        _, rep = self.run_check(self.fold(self.module_doc(), self.targets, [rec])[0], change_records=["UC03"],
                                records=[use_case_record("uc03", 3)])
        self.assertEqual(len(self.rules(rep)["UCB.R67"]["evidence"]), 1, "a use case that stays needs its behavior")

    def test_the_live_records_target_takes_a_c1v_shape_behavior_and_it_passes(self):
        body = module_body(4, uc_id="UC04")
        rec = behavior_record("cr51-uc04", body=body)
        after = self.prove(self.records_doc(), self.live, [rec], self.new_use_cases())
        self.assertEqual(self.rules(after)["UCB.R67"]["status"], "pass")
        merged, changed, _ = self.fold(self.records_doc(), self.live, [rec])
        self.assertEqual(changed, ["cr51-uc04"])
        self.assertEqual(merged["records"][-1]["id"], "cr51-uc04")

    def test_the_live_records_target_revises_a_whole_element(self):
        body = module_body(2, uc_id="UC02", uc_name="Do job 2 again")
        rec = behavior_record("p02-uc02", "revise", body, up=("CR-51", "uc02"))
        self.prove(self.records_doc(), self.live, [rec], [use_case_record("uc03", 3)])

    def test_a_stage_effect_is_accepted_and_lands_in_no_data_file(self):
        eff = {"id": "EFF.use-case-behavior.CR-51", "action": "add", "kind": "stage_effect", "up": ["CR-51"],
               "body": {"effect": "No behavior changes."}}
        self.assertEqual(AD.apply([eff], None), [])
        self.assertEqual(MG.targets_for(self.targets, {COPY_NAME: {}}, eff["id"]), [])
        _, rep = self.run_check(clean_doc(), change_records=[eff["id"]])
        self.assertEqual(rep["counts"]["record_failures"], 0)

    def test_every_record_id_shape_apply_accepts_has_a_target_and_the_others_are_refused(self):
        for rid_ in ("p02-uc01", "cr51-uc04", "UC04", "UC99", "CC"):
            with self.subTest(accepted=rid_):
                self.assertEqual([p for p in AD.apply([behavior_record(rid_, "retire")], None) if "ID does not match" in p], [])
                self.assertEqual(len(MG.targets_for(self.targets, {COPY_NAME: {}}, rid_)), 1, rid_)
        for rid_ in ("UC4", "UC123", "uc04", "CC.1", "x-uc04"):
            with self.subTest(refused=rid_):
                self.assertTrue([p for p in AD.apply([behavior_record(rid_, "retire")], None) if "ID does not match" in p])
                self.assertEqual(MG.targets_for(self.targets, {COPY_NAME: {}}, rid_), [])

    def test_no_live_target_of_another_stage_matches_a_module_shape_id(self):
        with open(STAGES_FILE) as f:
            others = {s: ts for s, ts in json.load(f)["merge_targets"].items() if s != "use-case-behavior"}
        for rid_ in ("UC04", "UC99", "CC", "cr51-uc04"):
            self.assertEqual([s for s, ts in others.items() if any(re.match(t["ids"], rid_) for t in ts)], [], rid_)

    def test_a_module_shape_record_cannot_land_in_a_file_that_has_no_ucbds(self):
        rec = behavior_record("UC04", body=module_body(4))
        _, _, errors = self.fold(self.records_doc(), self.targets, [rec])
        self.assertEqual(len(errors), 1)
        self.assertIn("/ucbds, which the file lacks", errors[0])

    def pipeline(self, targets):
        """The whole merge.py path on a manifest: one baseline file in module shape, one delta, the given targets."""
        from test_change import Fixture
        import links as L
        f = Fixture(self.tmp)
        doc = self.module_doc()
        path = self.path(COPY_NAME)
        dump(path, doc)
        next(st for st in f.manifest["stages"] if st["id"] == "use-case-behavior")["artifacts"] = [
            {"path": path, "sha256": L.sha256_file(path)}]
        f.cr["entry_stages"] = ["use-case-behavior"]
        with open(STAGES_FILE) as fh:
            sdoc = json.load(fh)
        sdoc["merge_targets"]["use-case-behavior"] = targets
        stages = self.path("stages-under-test.json")
        dump(stages, sdoc)
        eff = {"id": "EFF.use-case-behavior.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"], "body": {"effect": "x"}}
        f.write_delta("use-case-behavior", [behavior_record("UC04", body=module_body(4), up=("CR-1",)), eff], stages_path=stages)
        return MG.merge(f.manifest, "use-case-behavior", f.cr, stages_path=stages)

    def test_the_merge_pipeline_lands_the_module_shape_record_with_the_proposed_targets(self):
        docs, prov = self.pipeline(self.targets)
        self.assertEqual((prov["errors"], prov["unread_change_records"]), ([], []))
        self.assertEqual(prov["change_records"], ["UC04", "EFF.use-case-behavior.CR-1"])
        self.assertEqual([u["uc_id"] for u in docs[COPY_NAME]["ucbds"]], ["UC01", "UC02", "UC03", "UC04"])
        self.assertEqual([r["id"] for r in docs["stage-effects.json"]["records"]], ["EFF.use-case-behavior.CR-1"])

    def test_the_live_stages_file_takes_the_module_shape_record_without_a_g5_refusal(self):
        # Expected to fail until the lead adds the /ucbds target. Today the record is in unread_change_records, so gate G5 refuses.
        _, prov = self.pipeline(self.live)
        self.assertEqual(prov["unread_change_records"], [])

    def test_apply_refuses_each_break_that_the_record_rules_refuse(self):
        cases = RuleMutationTests("test_every_judged_rule_has_a_break").cases()
        record_rows = set(AD.RECORD_RULES) | set(AD.CHAIN_RULES)
        seen = set()
        for n, mutate in cases:
            if n not in record_rows:
                continue
            doc = clean_doc()
            mutate(doc)
            body = {k: v for k, v in doc["ucbds"][0].items() if k != "id"}
            problems = AD.apply([behavior_record("cr51-uc01", body=body)], None)
            with self.subTest(rule=rid(n)):
                self.assertTrue([p for p in problems if rid(n) in p], problems)
            seen.add(n)
        self.assertEqual(seen, record_rows)

    def test_apply_accepts_the_clean_record_that_every_record_rule_accepts(self):
        body = {k: v for k, v in clean_doc()["ucbds"][0].items() if k != "id"}
        self.assertEqual(AD.apply([behavior_record("cr51-uc01", body=body)], None), [])

    def test_a_module_shape_body_that_names_another_uc_id_is_refused(self):
        problems = AD.apply([behavior_record("UC04", body=module_body(4, uc_id="UC09"))], None)
        self.assertEqual(len(problems), 1)
        self.assertIn("uc_id is UC09", problems[0])

    def test_a_module_shape_body_may_leave_uc_id_to_the_record_id(self):
        self.assertEqual(AD.apply([behavior_record("UC04", body=module_body(4))], None), [])
        problems = AD.apply([behavior_record("UC04", body={k: v for k, v in module_body(4).items() if k != "uc_name"})], None)
        self.assertTrue([p for p in problems if "UCB.R11" in p])

    def test_a_record_in_the_older_shape_is_refused_by_apply_and_by_the_check(self):
        older = {"definition_key": "uc04", "source": {"label": "4. x"}, "source_actors": ["Owner"], "primary_actor": "Owner",
               "trigger": "The owner starts.", "preconditions": [{"state": "A state.", "basis": "derived"}],
               "steps": [{"id": "S01", "actor": "The System", "action": "The system shall do it.", "basis": "draft"}],
               "postconditions": ["Done."], "includes": [], "alternatives": []}
        rec = behavior_record("cr51-uc04", body=older)
        problems = AD.apply([rec], None)
        for rule in ("UCB.R10", "UCB.R11", "UCB.R12", "UCB.R14", "UCB.R17", "UCB.R18", "UCB.R22", "UCB.R23", "UCB.S1"):
            self.assertTrue([p for p in problems if rule in p], rule)
        merged, changed, errors = self.fold(self.records_doc(), self.live, [rec])
        self.assertEqual(errors, [])
        _, rep = self.run_check(merged, change_records=changed)
        self.assertGreater(rep["counts"]["record_failures"], 0)


if __name__ == "__main__":
    unittest.main()
