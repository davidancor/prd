"""Tests for requirements.py: apply, draw, fold path, proposed targets, and package check.

Run: /usr/local/bin/python3 test_requirements_fold.py
"""
import copy
import glob
import json
import os
import re
import shutil
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
import requirements as R  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_requirements import (  # noqa: E402
    MUTATIONS, REPORT_SCHEMA, REQ_NAME, SCRIPT, UCB_NAME, Checker, Fx, Tmp,
    load, ref, run, upstream, write_copy,
)

STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
BUD_NAME, DEC_NAME = "budgets-20261115T000000Z.json", "decisions-20261115T000000Z.json"
TARGETS_FILE = os.path.join(HERE, "fixtures", "requirements-merge-targets.json")
REVIEW_TESTS = ["one_obligation", "observer_check", "no_promise_away", "faithful"]
FMEA_NAME = "fmea-spec-20261115T000000Z.json"


class CheckTests(Checker):
    def test_the_clean_fixture_passes_with_exit_0_and_a_report_in_the_schema(self):
        code, doc, so, se = self.check(Fx())
        failing = [(r["rule_id"], r["evidence"][:1]) for r in doc["rules"] if r["status"] == "fail"]
        self.assertEqual((code, failing), (0, []), so + se)
        self.assertEqual(SC.report_problems(doc), [])
        import jsonschema
        jsonschema.validate(doc, load(REPORT_SCHEMA))
        self.assertEqual(doc["verdict"], "pass")
        self.assertEqual(doc["check_id"], SC.compute_check_id(SCRIPT, R.SPEC.schema_files))

    def test_every_row_with_a_rule_is_reported_and_no_other_row_is(self):
        _, doc, _, _ = self.check(Fx())
        reported = {r["rule_id"].replace(".baseline", "") for r in doc["rules"] if not r["rule_id"].startswith("REQ.S")}
        self.assertEqual(reported, set(R.RULES))
        self.assertEqual(reported & set(R.NO_RULE), set())
        guide = {r["rule_id"]: r["guide_row"] for r in doc["rules"]}
        for rid, cls in R.ROWS:
            if rid in R.RULES:
                self.assertEqual(guide[rid], rid)
                self.assertEqual(self.rules(doc)[rid]["class"], cls)

    def test_the_report_names_each_pinned_file_with_its_commit_and_hash(self):
        _, doc, _, _ = self.check(Fx())
        paths = {s["path"]: s for s in doc["sources"]}
        self.assertIn("skills/requirements/references/engines/m2-nfr.json", paths)
        self.assertTrue(all(s["commit"] in ("cfa37cd7", "prd-2026-11-17") and re.match(r"^[0-9a-f]{64}$", s["sha256"]) for s in doc["sources"]))
        self.assertEqual({s["path"] for s in doc["sources"] if s["commit"] == "prd-2026-11-17"},
                         {f"skills/requirements/references/schemas/{n}.schema.json" for n in R.PINNED_SCHEMAS if n != R.GENERATED_SCHEMA})
        self.assertEqual(len(doc["sources"]), len(R.PINNED_SCHEMAS) + len(R.PINNED_ENGINES))

    def test_a_bad_record_of_the_open_change_is_a_record_failure_and_an_old_one_is_not(self):
        fx = Fx()
        fx.fr(0)["req_id"] = "FR-1"
        _, new, _, _ = self.check(fx, changed=["FR-1"], name="new")
        self.assertEqual(self.rules(new)["REQ.R012"]["evidence"], ["FR-1"])
        self.assertEqual(self.rules(new)["REQ.R012.baseline"]["evidence"], [])
        _, old, _, _ = self.check(fx, changed=[], name="old")
        self.assertEqual(self.rules(old)["REQ.R012"]["evidence"], [])
        self.assertEqual(self.rules(old)["REQ.R012.baseline"]["evidence"], ["FR-1"])
        self.assertEqual(new["counts"]["record_failures"] > 0, True)

    def test_a_rule_that_did_not_run_is_a_counted_failing_stage_rule_with_the_mark(self):
        fx = Fx()
        del fx.docs["final-review.json"]
        code, doc, _, _ = self.check(fx)
        r = self.rules(doc)["REQ.R064"]
        self.assertEqual((code, r["status"], r["class"], r.get("not_run")), (1, "fail", "stage", True))
        self.assertIn("phase 12 final review", r["evidence"][0])
        del fx.docs["handoff-packet.json"]
        _, doc, _, _ = self.check(fx, name="two")
        self.assertEqual(self.rules(doc)["REQ.R070"]["status"], "pass")
        r = self.rules(doc)["REQ.R070.baseline"]
        self.assertEqual((r["status"], r["class"], r.get("not_run")), ("fail", "stage", True))
        self.assertIn("FFBD handoff packet", r["evidence"][0])

    def test_without_upstream_the_two_traceability_rules_do_not_run(self):
        _code, doc, _, _ = self.check(Fx(), with_upstream=False)
        self.assertTrue(self.rules(doc)["REQ.R114"].get("not_run") or self.rules(doc)["REQ.R114.baseline"].get("not_run"))
        self.assertTrue(self.rules(doc)["REQ.R162.reverse.baseline"].get("not_run"))
        self.assertFalse(self.rules(doc)["REQ.R162.baseline"].get("not_run"))

    def test_the_requirements_file_is_needed_and_its_absence_exits_2(self):
        fx = Fx()
        del fx.docs[REQ_NAME]
        code, doc, _so, se = self.check(fx)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)
        self.assertIn("requirements-[0-9]*.json", se)

    def test_a_check_never_overwrites_a_report(self):
        folder, _ = write_copy(self.tmp, Fx())
        out = self.path("r.json")
        self.assertEqual(run("check", "--copy", folder, "--report", out)[0], 1)
        self.assertEqual(run("check", "--copy", folder, "--report", out)[0], 2)

    def test_the_schema_rules_split_a_record_error_from_a_root_error(self):
        fx = Fx()
        del fx.fr(0)["text"]
        del fx.req["_schema"]
        del fx.nfr(1)["rationale"]
        fx.sync()
        del fx.par(0)["constant_name"]
        del fx.con["constants_namespace"]
        _, doc, _, _ = self.check(fx, changed=["FR-1", "NFR-2", "PAR-1"])
        r = self.rules(doc)
        self.assertEqual(r["REQ.S1"]["evidence"], ["FR-1"])
        self.assertTrue(any("_schema" in e for e in r["REQ.S1.root"]["evidence"]))
        self.assertEqual(r["REQ.S2"]["evidence"], ["NFR-2"])
        self.assertEqual(r["REQ.S3"]["evidence"], ["PAR-1"])
        self.assertTrue(any("constants_namespace" in e for e in r["REQ.S3.root"]["evidence"]))

    def test_unknown_keys_are_ignored_by_the_schema_rules(self):
        fx = Fx()
        fx.fr(0)["a_key_c1v_does_not_name"] = {"x": 1}
        fx.par(0)["another_key"] = [1]
        _, doc, _, _ = self.check(fx)
        r = self.rules(doc)
        self.assertEqual([r[k]["status"] for k in ("REQ.S1", "REQ.S1.baseline", "REQ.S3", "REQ.S3.baseline")], ["pass"] * 4)

    def test_the_change_records_that_are_not_requirements_are_not_judged_as_rows(self):
        fx = Fx()
        _, doc, _, _ = self.check(fx, changed=["EFF.requirements.CR-1"])
        self.assertEqual(doc["verdict"], "pass")

    def failing_evidence(self, doc):
        return [e for r in doc["rules"] if r["status"] == "fail" for e in r["evidence"]]

    def test_check_reports_a_null_functional_requirement_by_index(self):
        fx = Fx()
        fx.req["functional_requirements"].append(None)
        code, doc, _, _ = self.check(fx)
        self.assertEqual((code, doc["verdict"]), (1, "fail"))
        self.assertTrue(any("functional_requirements/2" in e for e in self.failing_evidence(doc)))

    def test_check_reports_a_null_nonfunctional_requirement_by_index(self):
        fx = Fx()
        fx.req["nonfunctional_requirements"].append(None)
        code, doc, _, _ = self.check(fx)
        self.assertEqual((code, doc["verdict"]), (1, "fail"))
        self.assertTrue(any("nonfunctional_requirements/3" in e for e in self.failing_evidence(doc)))

    def test_check_reports_a_null_parameter_by_index(self):
        fx = Fx()
        fx.con["parameters"].append(None)
        code, doc, _, _ = self.check(fx)
        self.assertEqual((code, doc["verdict"]), (1, "fail"))
        self.assertTrue(any("parameters/3" in e for e in self.failing_evidence(doc)))


class ApplyTests(Tmp):
    @classmethod
    def setUpClass(cls):
        from test_change import Fixture
        cls.Fixture = Fixture

    def setUp(self):
        super().setUp()
        f = self.Fixture(self.tmp)
        f.cr["entry_stages"] = ["requirements"]
        self.manifest = self.path("change-links-fix-20261114T000000Z.json")
        with open(self.manifest, "w") as fh:
            json.dump(f.manifest, fh)
        with open(self.path("change-request-CR-1-20261114T000000Z.json"), "w") as fh:
            json.dump(f.cr, fh)

    def apply(self, records):
        with open(self.path("records.json"), "w") as fh:
            json.dump(records, fh)
        return run("apply", "--manifest", self.manifest, "--cr", "CR-1", "--records", self.path("records.json"), "--out-dir", self.tmp)

    def deltas(self):
        return glob.glob(self.path("change-delta-requirements-CR-1-*.json"))

    @staticmethod
    def rec(rid, body, **opts):
        return {"id": rid, "action": opts.get("action", "add"), "kind": opts.get("kind", "requirement"), "up": ["CR-1"], "body": body}

    def fr(self, **more):
        b = {k: v for k, v in Fx().fr(0).items() if k != "id"}
        b.update(more)
        return self.rec("FR-9", b)

    def test_a_good_fr_nfr_and_constant_write_one_delta(self):
        fx = Fx()
        records = [self.rec("FR-9", {k: v for k, v in fx.fr(0).items() if k != "id"}),
                   self.rec("NFR-9", {k: v for k, v in fx.nfr(0).items() if k != "id"}),
                   self.rec("PAR-9", {k: v for k, v in fx.par(0).items() if k != "id"})]
        code, so, se = self.apply(records)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)

    def test_an_nfr_that_cites_a_flow_past_DE_99_is_accepted(self):
        body = {k: v for k, v in Fx().nfr(0).items() if k != "id"}
        body["derived_from"] = {"type": "data_flow", "ref": "DE.191"}
        code, so, se = self.apply([self.rec("NFR-9", body)])
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)

    def test_an_nfr_that_cites_a_failure_mode_past_FM_99_is_accepted(self):
        body = {k: v for k, v in Fx().nfr(0).items() if k != "id"}
        body["derived_from"] = {"type": "fmea", "ref": "FM.285"}
        code, so, se = self.apply([self.rec("NFR-9", body)])
        self.assertEqual(code, 0, so + se)

    def test_an_fr_in_the_older_shape_is_refused_and_every_missing_c1v_field_is_named(self):
        code, so, _ = self.apply([self.rec("FR-9", {"statement": "The system shall record each goal.", "scope": "x"})])
        self.assertEqual(code, 1)
        for field in ("req_id", "text", "requirement_class"):
            self.assertIn(field, so)
        self.assertIn("FR-9", so)
        self.assertEqual(self.deltas(), [])

    def test_the_record_rules_run_on_a_record_that_fits_the_schema(self):
        code, so, _ = self.apply([self.fr(text="The system will record each goal.")])
        self.assertEqual(code, 1)
        self.assertIn("REQ.R141", so)
        code, so, _ = self.apply([self.fr(requirement_class="performance")])
        self.assertEqual(code, 1)
        self.assertIn("REQ.R026", so)

    def test_a_rule_that_reads_other_records_is_left_to_check(self):
        fx = Fx()
        body = {k: v for k, v in fx.nfr(0).items() if k != "id"}
        body["target_value"]["constant_ref"] = "NO_SUCH_CONSTANT"
        self.assertEqual(self.apply([self.rec("NFR-9", body)])[0], 0)

    def test_the_body_may_not_name_another_id(self):
        code, so, _ = self.apply([self.fr(id="FR-1")])
        self.assertEqual(code, 1)
        self.assertIn("field id is FR-1", so)

    def test_budgets_and_decisions_get_the_shape_check_only(self):
        records = [self.rec("BUD-9", {"name": "LATENCY", "formula": "q <= t"}, kind="budget"),
                   self.rec("DEC-9", {"name": "Latency", "question": "Which?"}, kind="decision")]
        self.assertEqual(self.apply(records)[0], 0)

    def test_an_id_that_fits_no_namespace_is_refused(self):
        code, so, _ = self.apply([self.rec("REQ-9", {"x": 1})])
        self.assertEqual(code, 1)
        self.assertIn("REQ-9", so)

    def test_a_stage_effect_may_have_any_id_and_a_retire_needs_no_body(self):
        eff = {"id": "EFF.requirements.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"], "body": {"effect": "No requirement changes."}}
        retire = {"id": "FR-9", "action": "retire", "kind": "requirement", "up": ["CR-1"]}
        code, so, se = self.apply([eff, retire])
        self.assertEqual(code, 0, so + se)

    def test_a_record_without_up_links_is_refused(self):
        rec = self.fr()
        rec["up"] = []
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("no up-links", so)

    def test_apply_refuses_every_record_that_a_one_record_rule_refuses(self):
        missed, checked = [], 0
        for rid, (kinds, test, intrinsic) in sorted(R.PER.items()):
            if not intrinsic:
                continue
            fx = Fx()
            MUTATIONS[rid](fx)
            lists = {"FR": fx.req["functional_requirements"], "NFR": fx.req["nonfunctional_requirements"], "PAR": fx.con["parameters"]}
            for kind in kinds:
                for r in lists[kind]:
                    if test(r, None):
                        continue
                    checked += 1
                    problems = R.apply([{"id": r["id"], "action": "add", "kind": "requirement", "up": ["CR-1"],
                                         "body": {k: v for k, v in r.items() if k != "id"}}], None)
                    if not any(rid in p or "c1v row schema" in p for p in problems):
                        missed.append((rid, r["id"]))
        self.assertEqual(missed, [])
        self.assertGreater(checked, 40)

    def test_every_problem_is_listed(self):
        a, b = self.fr(text=5), self.rec("FR-8", {"text": "The system shall x."})
        code, so, _ = self.apply([a, b])
        self.assertEqual(code, 1)
        self.assertIn("FR-9", so)
        self.assertIn("FR-8", so)


@unittest.skipUnless(shutil.which("npx"), "draw converts DSL with npx -y openflowkit")
class DrawTests(Tmp):
    def draw(self, fx):
        folder, _ = write_copy(self.tmp, fx)
        out = self.path("requirements-20261115T000000Z.openflow.json")
        code, so, se = run("draw", "--copy", folder, "--out", out)
        return folder, out, code, so + se

    def nodes(self, out):
        pages = load(out)["pages"]
        return pages, [n for p in pages for n in p["nodes"]]

    def test_draw_writes_one_page_with_a_frame_per_class_and_a_node_per_fr(self):
        fx = Fx()
        folder, out, code, text = self.draw(fx)
        self.assertEqual(code, 0, text)
        pages, nodes = self.nodes(out)
        self.assertEqual(len(pages), 1)
        ids = [n["content"]["label"] for n in nodes if n["kind"] != "frame"]
        self.assertEqual(sorted(ids), ["FR-1", "FR-2"])
        frames = [n["content"]["label"] for n in nodes if n["kind"] == "frame"]
        self.assertIn("functional", frames)
        self.assertIn("performance", frames)
        self.assertEqual(load(out)["source_sha256"], SC.copy_sha256(folder))

    def test_draw_groups_by_use_case_when_no_requirement_has_a_class(self):
        fx = Fx()
        for i, r in enumerate(fx.req["functional_requirements"]):
            del r["requirement_class"]
            r["source"] = [{"record_id": f"p02-uc0{i + 1}"}]
        fx.sync()
        _, out, code, text = self.draw(fx)
        self.assertEqual(code, 0, text)
        _, nodes = self.nodes(out)
        frames = [n["content"]["label"] for n in nodes if n["kind"] == "frame"]
        self.assertIn("p02-uc01", frames)
        self.assertIn("p02-uc02", frames)

    def test_draw_refuses_a_copy_with_no_functional_requirement_and_never_overwrites(self):
        fx = Fx()
        fx.req["functional_requirements"] = []
        _, out, code, text = self.draw(fx)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(out))
        good = Fx()
        folder, _ = write_copy(self.tmp, good, name="good")
        target = self.path("requirements-20261115T000001Z.openflow.json")
        self.assertEqual(run("draw", "--copy", folder, "--out", target)[0], 0)
        self.assertEqual(run("draw", "--copy", folder, "--out", target)[0], 2)

    def test_draw_needs_a_stamped_name(self):
        folder, _ = write_copy(self.tmp, Fx())
        self.assertEqual(run("draw", "--copy", folder, "--out", self.path("drawing.openflow.json"))[0], 2)


class FoldPath(Checker):
    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.targets = load(STAGES_FILE)["merge_targets"]["requirements"]

    @staticmethod
    def clean():
        fx = Fx()
        fx.docs[BUD_NAME] = {"metadata": {"phase": "M2 constants and budgets review"}, "budgets": [
            {"id": "BUD-1", "name": "LATENCY", "requirement_ids": ["NFR-1"], "formula": "quantile(d, p) <= t", "value": None,
             "status": "limits defined", "runtime_state": "not measured"}]}
        return fx

    def places(self):
        return [t for t in self.targets if re.match(t["ids"], "FR-3")]

    @staticmethod
    def rec(rid, body, **opts):
        r = {"id": rid, "action": opts.get("action", "add"), "kind": opts.get("kind", "requirement"), "up": ["CR-1"]}
        if body is not None:
            r["body"] = body
        return r

    def fold(self, fx, records):
        docs, errors, changed, landed = copy.deepcopy(fx.docs), [], [], {}
        for r in records:
            hits = self.MG.targets_for(self.targets, docs, r["id"])
            if not hits and r.get("kind") == "stage_effect":
                docs.setdefault("stage-effects.json", {"_schema": "prd.stage-effects.v1", "stage": "requirements", "records": []})
                docs["stage-effects.json"]["records"].append({"id": r["id"], "kind": "stage_effect", "action": r["action"], "body": r["body"], "cr": "CR-1"})
                landed[r["id"]] = [("stage-effects.json", "/records")]
                changed.append(r["id"])
                continue
            for t, name in hits:
                landed.setdefault(r["id"], []).append((name, t["pointer"]))
                self.MG.apply_record(docs[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
        return docs, changed, landed, errors

    def counts(self, fx, docs, **opts):
        code, doc, so, se = self.check(types.SimpleNamespace(docs=docs, up=fx.up),
                                       changed=opts.get("changed", ()), name=opts.get("name", "copy"))
        self.assertIsNotNone(doc, so + se)
        return doc["counts"], self.rules(doc), code

    def prove(self, fx, records, spec):
        where, name = spec
        self.assertEqual(R.apply(records, None), [], "apply refuses a record that should fold")
        docs, changed, landed, errors = self.fold(fx, records)
        self.assertEqual(errors, [])
        for rid, place in where.items():
            self.assertEqual(landed[rid][0], place, rid)
        counts, rules, _code = self.counts(fx, docs, changed=changed, name=name)
        self.assertEqual((counts["record_failures"], counts["stage_failures"]), (0, 0),
                         [(r["rule_id"], r["evidence"][:3]) for r in rules.values() if r["status"] == "fail"])
        return docs, rules

    def test_the_clean_fixture_has_no_failure_to_compare_with(self):
        fx = self.clean()
        counts, _, code = self.counts(fx, fx.docs, changed=[], name="clean")
        self.assertEqual((counts, code), ({"record_failures": 0, "stage_failures": 0}, 0))

    def test_the_live_targets_key_the_element_on_id_so_a_module_row_lands_with_its_req_id_beside_its_id(self):
        live = load(STAGES_FILE)["merge_targets"]["requirements"]
        self.assertEqual([(t["artifact"], t["pointer"], t["ids"], t.get("id_key", "id")) for t in live], [
            ("requirements-[0-9]*.json", "/functional_requirements", "^FR-\\d+$", "id"),
            ("requirements-[0-9]*.json", "/rows", "^FR-\\d+$", "id"),
            ("requirements-[0-9]*.json", "/nonfunctional_requirements", "^NFR-\\d+$", "id"),
            ("requirements-[0-9]*.json", "/nfrs", "^NFR-\\d+$", "id"),
            ("constants-*.json", "/parameters", "^PAR-\\d+$", "id"),
            ("budgets-*.json", "/budgets", "^BUD-\\d+$", "id"),
            ("decisions-*.json", "", "^DEC-\\d+$", "id")])

    def fr_body(self, **more):
        b = {k: v for k, v in Fx().fr(0).items() if k != "id"}
        b.update({"req_id": "UC01.R03", "text": "The system shall list each goal for the Operator.", "abstract_function_name": "list_goals",
                  "source_ucbd": ref("UC01.S04")})
        b.update(more)
        return b

    def nfr_body(self, **more):
        b = {k: v for k, v in Fx().nfr(0).items() if k not in ("id", "engine_target_field", "target_value")}
        b.update({"req_id": "NFR.04", "text": "The system shall record each failed request.", "requirement_class": "reliability",
                  "derived_from": {"type": "fmea", "ref": "FM.02"}})
        b.update(more)
        return b

    def par_body(self, **more):
        b = {k: v for k, v in Fx().par(1).items() if k != "id"}
        b.update({"req_id": "CC.R04", "text": "Idle session limit.", "constant_name": "SESSION_TTL_MINUTES", "value": 30, "unit": "minutes",
                  "referenced_by": ["UC01.R04"]})
        b.update(more)
        return b

    def test_a_functional_requirement_is_added_and_revised(self):
        fx = self.clean()
        _, _, landed, _ = self.fold(fx, [self.rec("FR-3", self.fr_body())])
        self.assertEqual(len(landed["FR-3"]), len(self.places()))
        self.prove(fx, [self.rec("FR-3", self.fr_body())], ({"FR-3": ("requirements-20261115T000000Z.json", "/functional_requirements")}, "fr-add"))
        docs, _ = self.prove(fx, [self.rec("FR-1", {**{k: v for k, v in fx.fr(0).items() if k != "id"}, "abstract_function_name": "store_goal"}, action="revise")],
                             ({"FR-1": ("requirements-20261115T000000Z.json", "/functional_requirements")}, "fr-revise"))
        self.assertEqual([f["abstract_function_name"] for f in docs[REQ_NAME]["functional_requirements"] if f["id"] == "FR-1"], ["store_goal"])

    def test_a_requirement_text_that_changes_needs_the_behavior_step_to_change_too(self):
        fx = self.clean()
        body = {k: v for k, v in fx.fr(0).items() if k != "id"}
        body.update(text="The system shall record each goal with its metric and its period.",
                    rewrite_history=[{"original": fx.fr(0)["text"], "reason": "The period was missing."}])
        record = self.rec("FR-1", body, action="revise")
        docs, changed, _, _errors = self.fold(fx, [record])
        counts, rules, _ = self.counts(fx, docs, changed=changed, name="reword-alone")
        self.assertEqual(counts["stage_failures"], 1)
        self.assertEqual(rules["REQ.R162.reverse.baseline"]["evidence"], ["p02-uc01/S02"])
        fx.up["use-case-behavior"][UCB_NAME]["records"][0]["steps"][1]["action"] = body["text"]
        self.prove(fx, [record], ({}, "reword-with-the-step"))

    def test_an_nfr_is_added_and_revised(self):
        fx = self.clean()
        self.prove(fx, [self.rec("NFR-4", self.nfr_body())], ({"NFR-4": ("requirements-20261115T000000Z.json", "/nonfunctional_requirements")}, "nfr-add"))
        body = {k: v for k, v in fx.nfr(0).items() if k != "id"}
        body["rationale"] = "The data flow DE.01 carries personal data."
        self.prove(fx, [self.rec("NFR-1", body, action="revise")], ({"NFR-1": ("requirements-20261115T000000Z.json", "/nonfunctional_requirements")}, "nfr-revise"))

    def test_a_constant_needs_a_requirement_that_names_it_in_the_same_change(self):
        fx = self.clean()
        constant = self.rec("PAR-4", self.par_body())
        docs, changed, _, _ = self.fold(fx, [constant])
        _counts, rules, _ = self.counts(fx, docs, changed=changed, name="par-alone")
        self.assertEqual(rules["REQ.R159"]["evidence"], ["PAR-4"])
        companion = self.rec("FR-4", self.fr_body(req_id="UC01.R04", text="The system shall end an idle session after SESSION_TTL_MINUTES.",
                                                  abstract_function_name="end_idle_session", source_ucbd=ref("UC01.S05")))
        self.prove(fx, [constant, companion], ({"PAR-4": ("constants-20261115T000000Z.json", "/parameters"),
                                                "FR-4": ("requirements-20261115T000000Z.json", "/functional_requirements")}, "par-with-fr"))

    def test_a_constant_is_revised_when_its_value_stays_and_a_value_change_reaches_the_nfr_that_copies_it(self):
        fx = self.clean()
        body = {k: v for k, v in fx.par(0).items() if k != "id"}
        body["notes"] = "Owner starting point, reviewed."
        self.prove(fx, [self.rec("PAR-1", body, action="revise")], ({"PAR-1": ("constants-20261115T000000Z.json", "/parameters")}, "par-revise"))
        body["value"] = 600
        docs, changed, _, _ = self.fold(fx, [self.rec("PAR-1", body, action="revise")])
        _counts, rules, _ = self.counts(fx, docs, changed=changed, name="par-value")
        self.assertEqual(rules["REQ.R037.baseline"]["evidence"], ["NFR-1"])

    def test_a_retired_requirement_needs_its_constant_its_system_step_and_its_delving_gap_to_change_too(self):
        fx = self.clean()
        docs, changed, _, errors = self.fold(fx, [self.rec("FR-2", None, action="retire")])
        self.assertEqual(errors, [])
        _counts, rules, _ = self.counts(fx, docs, changed=changed, name="fr-retire")
        self.assertEqual((rules["REQ.R159.baseline"]["evidence"], rules["REQ.R162.reverse.baseline"]["evidence"], rules["REQ.R163"]["evidence"] != []),
                         (["PAR-1"], ["p02-uc01/S03"], True))
        body = {k: v for k, v in fx.par(0).items() if k != "id"}
        body["referenced_by"] = ["NFR.01"]
        fx.docs["delving-report.json"]["contractor_test_gaps"][0]["new_requirements"] = ["UC01.R01"]
        del fx.up["use-case-behavior"][UCB_NAME]["records"][0]["steps"][2]
        self.prove(fx, [self.rec("FR-2", None, action="retire"), self.rec("PAR-1", body, action="revise")], ({}, "fr-retire-with-companions"))

    @staticmethod
    def gate_count(rules):
        return sum(max(1, len(r["evidence"])) for r in rules.values() if r["class"] == "stage" and r["status"] == "fail" and not r.get("not_run"))

    def test_the_first_row_with_text_in_a_table_of_older_rows_does_not_raise_the_gate_count(self):
        fx = self.clean()
        for r in fx.req["functional_requirements"]:
            del r["text"]
        fx.sync()
        _, before, _ = self.counts(fx, fx.docs, changed=[], name="older-rows")
        self.assertTrue(before["REQ.R162.reverse.baseline"].get("not_run"))
        docs, changed, _, _ = self.fold(fx, [self.rec("FR-3", self.fr_body())])
        counts, after, _ = self.counts(fx, docs, changed=changed, name="first-text")
        self.assertEqual(counts["record_failures"], 0)
        self.assertTrue(after["REQ.R162.reverse.baseline"].get("not_run"))
        self.assertIn("2 requirements have no text", after["REQ.R162.reverse.baseline"]["evidence"][0])
        self.assertEqual(self.gate_count(after), self.gate_count(before))

    def test_one_fr_with_text_among_older_rows_keeps_the_reverse_half_blocked_and_adds_no_failure(self):
        fx = self.clean()
        del fx.req["functional_requirements"][0]["text"]
        fx.sync()
        _, before, _ = self.counts(fx, fx.docs, changed=[], name="one-without")
        self.assertTrue(before["REQ.R162.reverse.baseline"].get("not_run"))
        self.assertIn("1 requirements have no text", before["REQ.R162.reverse.baseline"]["evidence"][0])
        docs, changed, _, _ = self.fold(fx, [self.rec("FR-3", self.fr_body())])
        counts, after, _ = self.counts(fx, docs, changed=changed, name="one-without-plus")
        self.assertEqual(counts["record_failures"], 0)
        self.assertEqual(self.gate_count(after), self.gate_count(before))

    def test_a_budget_is_added_and_revised(self):
        fx = self.clean()
        add = {"name": "THROUGHPUT", "requirement_ids": ["NFR-2"], "formula": "qps <= limit", "value": None, "status": "limits defined",
               "runtime_state": "not measured"}
        self.prove(fx, [self.rec("BUD-2", add, kind="budget")], ({"BUD-2": ("budgets-20261115T000000Z.json", "/budgets")}, "bud-add"))
        body = {k: v for k, v in fx.docs[BUD_NAME]["budgets"][0].items() if k != "id"}
        body["status"] = "limits defined, observations pending"
        self.prove(fx, [self.rec("BUD-1", body, action="revise", kind="budget")], ({"BUD-1": ("budgets-20261115T000000Z.json", "/budgets")}, "bud-revise"))

    def test_a_decision_is_added_and_revised_in_the_root_list(self):
        fx = self.clean()
        add = {"name": "Retention", "question": "How long is personal data kept?", "status": "pending", "owner": "Design owner", "requirement_ids": []}
        docs, _ = self.prove(fx, [self.rec("DEC-2", add, kind="decision")], ({"DEC-2": ("decisions-20261115T000000Z.json", "")}, "dec-add"))
        self.assertEqual([d["id"] for d in docs[DEC_NAME]], ["DEC-1", "DEC-2"])
        body = {k: v for k, v in fx.docs[DEC_NAME][0].items() if k != "id"}
        body["status"] = "pending"
        self.prove(fx, [self.rec("DEC-1", body, action="revise", kind="decision")], ({"DEC-1": ("decisions-20261115T000000Z.json", "")}, "dec-revise"))

    def test_a_stage_effect_goes_to_the_effects_file_and_the_check_ignores_it(self):
        fx = self.clean()
        eff = self.rec("EFF.requirements.CR-1", {"effect": "No requirement changes."}, kind="stage_effect")
        self.prove(fx, [eff], ({"EFF.requirements.CR-1": ("stage-effects.json", "/records")}, "effect"))

    def test_a_record_id_of_no_namespace_lands_nowhere_and_apply_refuses_it(self):
        self.assertEqual(self.MG.targets_for(self.targets, self.clean().docs, "REQ-9"), [])
        self.assertTrue(R.apply([self.rec("REQ-9", {"x": 1})], None))

    def test_a_requirement_in_the_older_shape_does_not_fold(self):
        older = {"statement": "The system shall record each goal.", "scope": "1. sets the goals", "acceptance_check": "A saved Goal reproduces the metric.",
                 "status": "settled", "pending_decisions": [], "origin": "system step", "parameter_ids": []}
        problems = R.apply([self.rec("FR-9", older)], None)
        missing = {m for p in problems for m in re.findall(r"'(req_id|text|requirement_class)' is a required property", p)}
        self.assertEqual(missing, {"req_id", "text", "requirement_class"})
        self.assertTrue(any("REQ.R054" in p for p in problems) and any("REQ.R150" in p for p in problems) and any("REQ.R175" in p for p in problems))


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


class ProposedTargets(FoldPath):
    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]

    ORIGINAL = [
        {"artifact": "requirements-[0-9]*.json", "pointer": "/functional_requirements", "ids": "^FR-\\d+$"},
        {"artifact": "requirements-[0-9]*.json", "pointer": "/nonfunctional_requirements", "ids": "^NFR-\\d+$"},
        {"artifact": "constants-*.json", "pointer": "/parameters", "ids": "^PAR-\\d+$"},
        {"artifact": "budgets-*.json", "pointer": "/budgets", "ids": "^BUD-\\d+$"},
        {"artifact": "decisions-*.json", "pointer": "", "ids": "^DEC-\\d+$"}]

    def test_the_old_targets_stay_in_order_and_only_gain_and_next(self):
        kept = [{k: v for k, v in t.items() if k != "and_next"} for t in self.targets if t["pointer"] not in ("/rows", "/nfrs")]
        self.assertEqual(kept, self.ORIGINAL)
        self.assertEqual({t["pointer"] for t in self.targets if t.get("and_next")}, {"/functional_requirements", "/nonfunctional_requirements"})
        self.assertEqual([(t["pointer"], t.get("if_present")) for t in self.proposal if t["_new"]], [("/rows", True), ("/nfrs", True)])

    def test_a_requirement_lands_in_the_module_list_and_in_the_c1v_list(self):
        fx = self.clean()
        docs, _changed, landed, errors = self.fold(fx, [self.rec("FR-3", self.fr_body()), self.rec("NFR-4", self.nfr_body())])
        self.assertEqual(errors, [])
        self.assertEqual(landed["FR-3"], [(REQ_NAME, "/functional_requirements"), (REQ_NAME, "/rows")])
        self.assertEqual(landed["NFR-4"], [(REQ_NAME, "/nonfunctional_requirements"), (REQ_NAME, "/nfrs")])
        self.assertEqual([r["id"] for r in docs[REQ_NAME]["rows"]], [r["id"] for r in docs[REQ_NAME]["functional_requirements"]])
        self.assertEqual([r["id"] for r in docs[REQ_NAME]["nfrs"]], [r["id"] for r in docs[REQ_NAME]["nonfunctional_requirements"]])

    def test_a_baseline_without_the_two_arrays_gets_no_error_and_the_record_lands_only_in_the_old_list(self):
        fx = self.clean()
        del fx.req["rows"], fx.req["nfrs"]
        docs, changed, landed, errors = self.fold(fx, [self.rec("FR-3", self.fr_body()), self.rec("NFR-4", self.nfr_body())])
        self.assertEqual(errors, [])
        self.assertEqual(landed["FR-3"], [(REQ_NAME, "/functional_requirements")])
        self.assertEqual(landed["NFR-4"], [(REQ_NAME, "/nonfunctional_requirements")])
        self.assertNotIn("rows", docs[REQ_NAME])
        self.assertNotIn("nfrs", docs[REQ_NAME])
        counts, rules, _ = self.counts(fx, docs, changed=changed, name="no-arrays")
        self.assertEqual(counts["record_failures"], 0)
        self.assertEqual([r for r in ("REQ.R031", "REQ.R043") if rules[r]["status"] == "fail"], ["REQ.R031", "REQ.R043"])

    def test_the_live_stage_list_holds_the_proposed_targets(self):
        self.assertEqual(load(STAGES_FILE)["merge_targets"]["requirements"], self.targets)


def package():
    def row(i, statement, check):
        return {"id": f"FR-{i}", "statement": statement, "acceptance_check": check, "abstract_function_name": "record_goal",
                "sources": [{"artifact": "behaviors.json", "pointer": f"/records/0/steps/{i}/action"}]}

    return {
        "requirements.json": {"requirements": [
            row(1, "The system shall record each goal with its metric.",
                "Given a goal with a metric, When the owner saves it, Then the goal is stored with that metric."),
            row(2, "The system shall answer each goal request within RESPONSE_BUDGET_MS.",
                "Given a stored goal, When a request arrives, Then the answer returns within 500 ms.")]},
        "coverage.json": {
            "system_steps": [{"step": "p02-uc01/S02", "requirement_ids": ["FR-1"], "disposition": "requirement"},
                             {"step": "p02-uc01/S03", "requirement_ids": ["FR-2"], "disposition": "requirement"}],
            "fmea_ledger": [{"fm": "FM.01", "requirement_ids": ["FR-2"], "disposition": "traced"},
                            {"fm": "FM.02", "requirement_ids": [], "disposition": "retired"}]},
        "verification.json": {"reviews": [{"kind": "independent", "row_ids": ["FR-1", "FR-2"], "tests": list(REVIEW_TESTS)}]}}


class PackageCheckTests(Tmp):
    def check(self, pkg):
        folder = self.path("package")
        os.makedirs(folder, exist_ok=True)
        for name, doc in pkg.items():
            with open(os.path.join(folder, name), "w") as f:
                json.dump(doc, f)
        ups = {"use-case-behavior": upstream()["use-case-behavior"],
               "fmea": {FMEA_NAME: {"rows": [{"id": "FM.01", "status": "active"}, {"id": "FM.02", "status": "retired"}]}}}
        flags = []
        for stage, docs in ups.items():
            up_folder = self.path(f"up-{stage}")
            os.makedirs(up_folder, exist_ok=True)
            for name, doc in docs.items():
                with open(os.path.join(up_folder, name), "w") as f:
                    json.dump(doc, f)
            flags += ["--upstream", f"{stage}={up_folder}"]
        report = self.path("report.json")
        code, so, se = run("check", "--package", folder, "--report", report, *flags)
        return code, (load(report) if os.path.exists(report) else None), so, se

    @staticmethod
    def evidence(doc, rid):
        return next(r for r in doc["rules"] if r["rule_id"] == rid)["evidence"]

    def test_a_clean_fresh_package_passes_with_exit_0(self):
        code, doc, so, se = self.check(package())
        self.assertEqual((code, doc["verdict"]), (0, "pass"), so + se)
        self.assertEqual(SC.report_problems(doc), [])

    def test_a_requirement_id_used_twice_fails_REQ_P1_with_that_id(self):
        pkg = package()
        pkg["requirements.json"]["requirements"][1]["id"] = "FR-1"
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertIn("FR-1", " ".join(self.evidence(doc, "REQ.P1")))

    def test_a_system_step_that_no_requirement_traces_fails_REQ_P2_with_that_step(self):
        pkg = package()
        del pkg["coverage.json"]["system_steps"][1]
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(doc, "REQ.P2"), ["p02-uc01/S03"])

    def test_a_coverage_entry_that_names_a_requirement_that_does_not_exist_fails_REQ_P2(self):
        pkg = package()
        pkg["coverage.json"]["system_steps"][1]["requirement_ids"] = ["FR-9"]
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertIn("p02-uc01/S03", " ".join(self.evidence(doc, "REQ.P2")))

    def test_an_fmea_row_that_the_ledger_leaves_out_fails_REQ_P3_with_that_row(self):
        pkg = package()
        del pkg["coverage.json"]["fmea_ledger"][1]
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(doc, "REQ.P3"), ["FM.02"])

    def test_a_requirement_with_no_acceptance_check_fails_REQ_P4_with_its_id(self):
        pkg = package()
        pkg["requirements.json"]["requirements"][1]["acceptance_check"] = " "
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(doc, "REQ.P4"), ["FR-2"])

    def test_a_requirement_that_no_independent_read_covers_fails_REQ_P5_with_its_id(self):
        pkg = package()
        pkg["verification.json"]["reviews"][0]["row_ids"] = ["FR-1"]
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(doc, "REQ.P5"), ["FR-2"])

    def test_a_read_that_leaves_out_one_of_the_four_tests_covers_no_row(self):
        pkg = package()
        pkg["verification.json"]["reviews"][0]["tests"] = REVIEW_TESTS[:3]
        code, doc, _, _ = self.check(pkg)
        self.assertEqual(code, 1)
        self.assertEqual(self.evidence(doc, "REQ.P5"), ["FR-1", "FR-2"])

    def test_a_package_without_requirements_json_exits_2(self):
        pkg = package()
        del pkg["requirements.json"]
        code, doc, _, se = self.check(pkg)
        self.assertEqual((code, doc), (2, None), se)
        self.assertIn("requirements.json", se)


class OlderCommandTests(Tmp):
    def test_the_script_has_no_older_command_and_says_so(self):
        code, so, se = run("build")
        self.assertEqual(code, 2)
        self.assertIn("apply, check and draw", se)


if __name__ == "__main__":
    unittest.main()
