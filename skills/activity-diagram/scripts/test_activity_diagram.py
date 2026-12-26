"""Tests for activity_diagram.py: clean copy, rule mutations, record class, and not_run rules.

The fixture is written in c1v shape: the phase-5 UCBD step flow. Every judged rule passes on it.
Each rule has one test that breaks the fixture in the one way the rule forbids.
The tests read no file outside this repository.
"""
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
import activity_diagram as AD  # noqa: E402, F401

TARGETS_FILE = os.path.join(HERE, "fixtures", "use-case-behavior-merge-targets.json")
STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")

COPY_NAME = "use-case-behaviors-20261115T000000Z.json"
CANVAS_REASON = "the activity canvas is not a stage artifact"
CONTEXT_REASON = "the context diagram is not an upstream copy of this stage"

CANVAS_ROWS = list(range(31, 54)) + [64, 65, 66]
RECORD_CANVAS_ROWS = [n for n in CANVAS_ROWS if n in (32, 33, 34, 35, 36, 37) or 41 <= n <= 49 or n in (51, 53, 64)]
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

    def make_copy(self, doc=None, change_records=(), **kw):
        up = kw.pop("up", True)
        self.n += 1
        cp = self.path(f"copy{self.n}")
        dump(os.path.join(cp, COPY_NAME), doc if doc is not None else clean_doc())
        dump(os.path.join(cp, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "stage": "use-case-behavior",
                                                         "change_records": list(change_records)})
        dump(os.path.join(cp, "stage-effects.json"), {"_schema": "prd.stage-effects.v1", "stage": "use-case-behavior",
                                                      "records": [{"id": "EFF.use-case-behavior.CR-1", "kind": "stage_effect"}]})
        return cp, (self.upstream(**kw) if up is True else up)

    def check(self, cp, up=None, **opts):
        extra = opts.get("extra", ())
        isolated = opts.get("isolated", False)
        interp = opts.get("interp", ())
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
        for rule_key, r in by.items():
            self.assertEqual(r["guide_row"], rule_key.removesuffix(".baseline"))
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


def _put(doc, path, value):
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value


def _drop(doc, *path):
    node = doc
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]


def _many_steps(doc):
    doc["ucbds"][0]["steps"] = [{"step_number": i, "actor": "actor", "action": f"Does {i}."} for i in range(1, 18)]


def _two_roots_gone(doc):
    _drop(doc, "metadata", "author")
    _drop(doc, "metadata", "generator")


def _unresolved(doc):
    doc["ucbds"][0]["steps"][0]["notes"] = ["TODO decide the retry rule"]
    doc["ucbds"][0]["needs_user_input"] = True


def _no_ucbds(doc):
    doc["records"] = doc.pop("ucbds")


def _stage_mutation_cases():
    return [
        (1, lambda d: _drop(d, "_schema")),
        (2, lambda d: _drop(d, "_output_path")),
        (3, lambda d: _put(d, ["_phase_status"], "finished")),
        (4, lambda d: _put(d, ["metadata", "phase_number"], 13)),
        (5, lambda d: _put(d, ["metadata", "revision"], -1)),
        (6, _two_roots_gone),
        (7, _no_ucbds),
        (9, lambda d: _put(d, ["_insertions"], [{"phase_slug": "x"}])),
        (67, lambda d: d["ucbds"].pop()),
        (68, _unresolved),
    ]


def _record_mutation_cases():
    return [
        (10, lambda d: _put(d, ["ucbds", 0, "uc_id"], "U1")),
        (11, lambda d: _drop(d, "ucbds", 0, "uc_name")),
        (12, lambda d: _drop(d, "ucbds", 0, "actor")),
        (13, lambda d: _drop(d, "ucbds", 0, "trigger")),
        (14, lambda d: _drop(d, "ucbds", 0, "actor_goal")),
        (15, lambda d: _drop(d, "ucbds", 0, "also_appears_in", 0, "artifact")),
        (16, lambda d: _put(d, ["ucbds", 0, "also_appears_in", 0, "relationship"], "cites")),
        (17, lambda d: _put(d, ["ucbds", 0, "preconditions", 0], {"state": "The cart holds an item."})),
        (18, lambda d: _put(d, ["ucbds", 0, "postconditions"], ["The order is stored."])),
        (19, lambda d: _put(d, ["ucbds", 0, "preconditions", 0, "source"], 5)),
        (20, lambda d: _put(d, ["ucbds", 0, "exit_criteria"], "The order record exists.")),
        (21, lambda d: _put(d, ["ucbds", 0, "steps"], [])),
        (22, lambda d: _drop(d, "ucbds", 0, "steps", 0, "step_number")),
        (23, lambda d: _put(d, ["ucbds", 0, "steps", 0, "actor"], "Customer")),
        (24, lambda d: _drop(d, "ucbds", 0, "steps", 0, "action")),
        (25, lambda d: _put(d, ["ucbds", 0, "steps", 1, "system_response"], 5)),
        (26, lambda d: _put(d, ["ucbds", 0, "steps", 0, "alternate_branch"], 7)),
        (27, lambda d: _put(d, ["ucbds", 0, "steps", 1, "step_budget_ms"], -5)),
        (28, lambda d: _drop(d, "ucbds", 0, "steps", 1, "step_budget_math")),
        (29, lambda d: _drop(d, "ucbds", 0, "steps", 1, "step_budget_math", "kb_source")),
        (30, lambda d: _put(d, ["ucbds", 0, "steps", 1, "step_budget_math", "inputs"], {"a": [1]})),
        (54, lambda d: _put(d, ["ucbds", 0, "steps", 1, "action"], "Show the order summary.")),
        (56, lambda d: _put(d, ["ucbds", 0, "steps", 2, "actor"], "actor")),
        (58, lambda d: _put(d, ["ucbds", 0, "notes"], [])),
        (60, lambda d: _put(d, ["ucbds", 0, "preconditions"], [{"clause": f"State {i} holds."} for i in range(5)])),
        (62, _many_steps),
    ]


class RuleMutationTests(Contract):
    """One break per rule. The rule id must fail, and the clean fixture must not."""

    @staticmethod
    def steps(d, i=0):
        return d["ucbds"][i]["steps"]

    def cases(self):
        return sorted(_stage_mutation_cases() + _record_mutation_cases(), key=lambda pair: pair[0])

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
        self.assertEqual(rep["counts"]["record_failures"], 2)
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


if __name__ == "__main__":
    unittest.main()
