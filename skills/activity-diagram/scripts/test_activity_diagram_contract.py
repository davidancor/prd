"""Tests for activity_diagram.py: upstream coverage, bad inputs, packages, apply, and fold path."""
import glob
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, HERE)
import stage_contract as SC  # noqa: E402
import merge as MG  # noqa: E402
import activity_diagram as AD  # noqa: E402
from test_activity_diagram import (  # noqa: E402
    COPY_NAME, REFS, STAGES_FILE, TARGETS_FILE, Contract, RuleMutationTests, Tmp,
    clean_canvas, clean_doc, dump, first_ucbd, load, rid, run, sha, small_ucbd, use_case_record,
)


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
    def evidence(rep, rule_key):
        return next(r for r in rep["rules"] if r["rule_id"] == rule_key)["evidence"]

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
        with open(os.path.join(REFS, "sources.md")) as fh:
            text = fh.read()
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


def behavior_record(rid_, action="add", **kw):
    body = kw.get("body")
    up = kw.get("up", ("CR-51", "uc04"))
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
            del u["id"]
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

    def prove(self, setup, recs, after_use_cases):
        """Apply, merge, check. setup is (doc, targets)."""
        doc, targets = setup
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
        self.assertEqual(self.live, self.targets)

    def test_a_module_shape_behavior_is_added_at_ucbds_and_reads_its_use_case_by_uc_id(self):
        rec = behavior_record("UC04", body=module_body(4))
        after = self.prove((self.module_doc(), self.targets), [rec], self.new_use_cases())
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
        rec = behavior_record("UC02", "revise", body=module_body(2, uc_name="Do job 2 again"), up=("CR-51", "uc02"))
        after = self.prove((self.module_doc(), self.targets), [rec], [use_case_record("uc03", 3)])
        merged, changed, _ = self.fold(self.module_doc(), self.targets, [rec])
        self.assertEqual(changed, ["UC02"])
        self.assertEqual(next(u for u in merged["ucbds"] if u["uc_id"] == "UC02")["uc_name"], "Do job 2 again")
        self.assertEqual(len(merged["ucbds"]), 3)
        self.assertEqual(self.rules(after)["UCB.R67"]["status"], "pass")

    def test_a_module_shape_behavior_is_retired_with_its_use_case(self):
        rec = behavior_record("UC03", "retire", up=("CR-51", "uc03"))
        gone = [use_case_record("uc03", 3), use_case_record("uc03", 3, "retire")]
        self.prove((self.module_doc(), self.targets), [rec], gone)
        _, rep = self.run_check(self.fold(self.module_doc(), self.targets, [rec])[0], change_records=["UC03"],
                                records=[use_case_record("uc03", 3)])
        self.assertEqual(len(self.rules(rep)["UCB.R67"]["evidence"]), 1, "a use case that stays needs its behavior")

    def test_the_live_records_target_takes_a_c1v_shape_behavior_and_it_passes(self):
        body = module_body(4, uc_id="UC04")
        rec = behavior_record("cr51-uc04", body=body)
        after = self.prove((self.records_doc(), self.live), [rec], self.new_use_cases())
        self.assertEqual(self.rules(after)["UCB.R67"]["status"], "pass")
        merged, changed, _ = self.fold(self.records_doc(), self.live, [rec])
        self.assertEqual(changed, ["cr51-uc04"])
        self.assertEqual(merged["records"][-1]["id"], "cr51-uc04")

    def test_the_live_records_target_revises_a_whole_element(self):
        body = module_body(2, uc_id="UC02", uc_name="Do job 2 again")
        rec = behavior_record("p02-uc02", "revise", body=body, up=("CR-51", "uc02"))
        self.prove((self.records_doc(), self.live), [rec], [use_case_record("uc03", 3)])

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


class UseCaseModelFitnessTests(Contract):
    """Citation fitness and use-case-model.json loading via UseCases.read."""

    def _model_upstream(self, with_legacy=False):
        self.n += 1
        folder = self.path(f"ucm{self.n}")
        model = {
            "actors": [{"id": "actor1", "name": "Customer", "kind": "human"}],
            "use_cases": [{"id": "1", "actor": "actor1", "goal": "check out a cart"}],
            "includes": [{"id": "I1", "name": "Check payment", "included_by": ["1"]}],
            "extends": [{"id": "E1", "condition": "Card declined", "extends": ["1"]}],
        }
        dump(os.path.join(folder, "use-case-model.json"), model)
        if with_legacy:
            dump(os.path.join(folder, "stage-files.json"), {
                "_schema": "prd.stage-files.v1", "stage": "use-cases",
                "artifacts": [], "records": [use_case_record("uc99", 99)],
            })
        return folder

    def test_prefers_use_case_model_json_over_legacy_stage_files(self):
        up = self._model_upstream(with_legacy=True)
        doc = clean_doc()
        doc["ucbds"] = [first_ucbd()]
        cp, _ = self.make_copy(doc, up=False)
        _, rep, so, se = self.check(cp, up)
        self.assertIsNotNone(rep, so + se)
        self.assertEqual(self.rules(rep)["UCB.R67"]["status"], "pass")

    def test_all_six_base_uc_spellings_resolve_and_satisfy_r67(self):
        up = self._model_upstream()
        args = type("Args", (), {"upstream": {"use-cases": up}})()
        for spelling in ("1", "uc-01", "UC01", "UC1", "UC-1", "uc01"):
            with self.subTest(spelling=spelling):
                self.assertEqual(AD.behavior_uc_id(spelling), "UC01")
                self.assertEqual(AD.r67([("r1", {"uc_id": spelling})], args), [])

    def test_include_extend_and_actor_ids_never_satisfy_base_uc_r67(self):
        up = self._model_upstream()
        args = type("Args", (), {"upstream": {"use-cases": up}})()
        for bad in ("I1", "E1", "actor1"):
            with self.subTest(bad=bad):
                self.assertIsNone(AD.behavior_uc_id(bad))
                out = AD.r67([("r1", {"uc_id": bad})], args)
                self.assertEqual(len(out), 1)
                self.assertIn("UC01", out[0])


if __name__ == "__main__":
    unittest.main()
