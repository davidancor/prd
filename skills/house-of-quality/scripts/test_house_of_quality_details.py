"""Tests for house_of_quality.py: rule details, bad inputs, apply, draw, and fold path.

Run: /usr/local/bin/python3 test_house_of_quality_details.py
"""
import copy
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, HERE)
import house_of_quality as H  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_house_of_quality_contract import (  # noqa: E402
    COPY_NAME, UP_NAME, ContainerTests, Contract, Tmp, cb, clean_hoq,
    clean_upstream, dump, ecs, load, m_col_empty, m_dup_cell_record,
    m_loose_tolerance, m_second_pair, pcs, rm, run,
)


class RuleDetailTests(Contract):
    def test_weights_sum_counts_every_row(self):
        d = clean_hoq()
        del pcs(d)[0]["relative_importance"]
        by = self.rules(self.report_of(d))
        self.assertIn("PC.01: no relative_importance", by["HOQ.R018"]["evidence"][0])

    def test_the_weights_tolerance_comes_from_weights_check(self):
        d = clean_hoq()
        pcs(d)[0]["relative_importance"] = 0.498
        d["customer_requirements"]["weights_check"]["sum"] = sum(r["relative_importance"] for r in pcs(d))
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R018"))
        d["customer_requirements"]["weights_check"]["tolerance"] = 0.01
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R018"))

    def test_the_direction_is_the_arrow_or_target(self):
        d = clean_hoq()
        for v in ("↑", "↓", "target"):
            pcs(d)[0]["direction_of_change"] = v
            self.assertFalse(self.failed(self.report_of(d), "HOQ.R014"), v)
        pcs(d)[0]["direction_of_change"] = "up"
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R014"))

    def test_absent_defaults_pass_and_a_present_bad_value_fails(self):
        d = clean_hoq()
        for k in ("sparsity_floor_pct", "flagged_ec_no_pc"):
            del rm(d)[k]
        del d["roof_correlations"]["stats"]["tradeoffs_flagged_for_design_targets"]
        rep = self.report_of(d)
        for rid in ("HOQ.R033", "HOQ.R034", "HOQ.R050"):
            self.assertFalse(self.failed(rep, rid), rid)
        rm(d)["sparsity_floor_pct"] = -1
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R033"))

    def test_the_floor_decides_the_expected_threshold_flag(self):
        d = clean_hoq()
        rm(d)["sparsity_floor_pct"] = 50
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R040"))
        rm(d)["stats"]["meets_sparsity_threshold"] = False
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R040"))

    def test_a_flagged_ec_with_no_cell_is_covered(self):
        d = clean_hoq()
        m_col_empty(d)
        rm(d)["flagged_ec_no_pc"] = [{"ec_id": 2, "rationale": "Compliance only, no PC drives it."}]
        rm(d)["stats"].update(nonzero_cells=5, sparsity_pct=66.67, cols_without_nonzero=[2])
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R037"))

    def test_a_relationship_value_must_be_in_the_scale(self):
        for v, bad in ((-2, False), (0, False), (2, False), (3, True), (1.5, True), ("1", True), (True, True)):
            d = clean_hoq()
            rm(d)["rows"][0]["cells"]["EC2"] = v
            self.assertEqual(self.failed(self.report_of(d), "HOQ.R030"), bad, v)

    def test_the_roof_symbol_maps_to_its_integer(self):
        for sym, val, bad in (("++", 2, False), ("+", 1, False), ("0", 0, False), ("-", -1, False), ("--", -2, False), ("+", 2, True), ("--", -1, True)):
            d = clean_hoq()
            d["roof_correlations"]["pairs"][0].update(symbol=sym, integer_value=val)
            self.assertEqual(self.failed(self.report_of(d), "HOQ.R049"), bad, (sym, val))

    def test_a_roof_density_outside_10_to_15_percent_fails_and_the_edges_pass(self):
        d = clean_hoq()
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R102"))
        d["roof_correlations"]["pairs"] = []
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R102"))

    def test_a_nonzero_roof_pair_needs_a_rationale_for_r102(self):
        d = clean_hoq()
        d["roof_correlations"]["pairs"][0]["rationale"] = ""
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R102"))

    def test_the_matrix_is_sparse_means_more_than_half_zero(self):
        d = clean_hoq()
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R100"))
        rm(d)["rows"][0]["cells"].update(EC2=1)
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R100"))
        rm(d)["rows"][0]["cells"].update(EC3=1)
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R100"))

    def test_target_may_be_a_number_or_a_string_and_constant_ref_may_be_null(self):
        d = clean_hoq()
        rows = d["target_values"]["rows"]
        rows[0]["target"], rows[1]["target"], rows[2]["target"] = 5, "ordinal 3", True
        rep = self.report_of(d)
        self.assertEqual(self.rules(rep)["HOQ.R055.baseline"]["evidence"], ["TGT.EC.3"])
        rows[0]["constant_ref"] = "lower"
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R059.baseline"]["evidence"], ["TGT.EC.1"])

    def test_back_porch_target_must_lie_between_low_and_high(self):
        for low, high, target, bad in ((2, 4, 2, False), (2, 4, 4, False), (2, 4, 5, True), (2, 4, 1, True), (4, 2, 3, True)):
            d = clean_hoq()
            cb(d)["back_porch"][0].update(a_low=low, a_high=high, a_target=target)
            self.assertEqual(self.failed(self.report_of(d), "HOQ.R064"), bad, (low, high, target))

    def test_two_competitors_must_be_rated_on_every_pc(self):
        d = clean_hoq()
        del cb(d)["back_porch"][2]["competitor_ratings"]["C.1"]
        by = self.rules(self.report_of(d))
        self.assertIn("C.1 is not rated on PC.03", by["HOQ.R096"]["evidence"])
        self.assertIn("1 competitors are rated on every", by["HOQ.R096"]["evidence"][-1])

    def test_a_pc_with_no_back_porch_row_is_unrated_by_every_competitor(self):
        d = clean_hoq()
        cb(d)["back_porch"] = cb(d)["back_porch"][:2]
        ev = self.rules(self.report_of(d))["HOQ.R096"]["evidence"]
        self.assertEqual(ev[:2], ["C.1 is not rated on PC.03", "C.2 is not rated on PC.03"])

    def test_the_weighted_score_needs_a_number_for_every_column(self):
        d = clean_hoq()
        del cb(d)["weighted_performance_score"]["C.2"]
        by = self.rules(self.report_of(d))
        self.assertEqual(by["HOQ.R095"]["evidence"], ["weighted_performance_score has no number for C.2"])
        cb(d)["weighted_performance_score"] = None
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R095"]["evidence"], ["weighted_performance_score is null"])

    def test_the_weighted_score_may_sit_under_benchmarks_where_the_design_keeps_it(self):
        d = clean_hoq()
        d["benchmarks"] = {"weighted_performance_score": cb(d).pop("weighted_performance_score")}
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R095"))

    def test_imputed_importance_adds_up(self):
        d = clean_hoq()
        ecs(d)[0]["importance"] = {"positive": 0.1, "negative": 0.2, "total": 0.3}
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R104"))
        ecs(d)[0]["importance"]["total"] = 0.31
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R104"))

    def test_an_ec_with_no_cell_is_an_orphan_even_when_it_is_not_on_ec_order(self):
        d = clean_hoq()
        ecs(d).append(dict(ecs(d)[0], ec_id=6, name="Sixth measure"))
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R083.baseline"]["evidence"], ["EC.6"])
        rm(d)["nonzero_cells"].append({"pc_id": "PC.01", "ec_id": "EC.6", "value": 1, "rationale": "A cell for the sixth."})
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R083"))

    def test_a_pc_outside_pc_order_is_judged_by_r083_and_not_by_r038(self):
        d = clean_hoq()
        pcs(d).append(dict(pcs(d)[0], pc_id="PC.04"))
        rep = self.report_of(d)
        self.assertEqual(self.rules(rep)["HOQ.R083.baseline"]["evidence"], ["PC.04"])
        self.assertFalse(self.failed(rep, "HOQ.R038"))

    def test_each_competitor_needs_a_rating_on_every_pc(self):
        d = clean_hoq()
        cb(d)["back_porch"] = cb(d)["back_porch"][:2]
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R084.baseline"]["evidence"], ["C.1", "C.2"])

    def test_the_weight_tolerance_of_r085_is_0_001_whatever_weights_check_declares(self):
        d = clean_hoq()
        m_loose_tolerance(d)
        rep = self.report_of(d)
        self.assertFalse(self.failed(rep, "HOQ.R018"))
        self.assertTrue(self.failed(rep, "HOQ.R085"))
        self.assertIn("tolerance 0.001", self.rules(rep)["HOQ.R085"]["evidence"][0])

    def test_merge_keys_are_unique_for_cells_pairs_and_competitor_names(self):
        d = clean_hoq()
        m_dup_cell_record(d)
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R088.baseline"]["evidence"], ["REL.PC.01.EC.1"])
        d = clean_hoq()
        d["roof_correlations"]["pairs"].append({"i": 4, "j": 1, "integer_value": 0, "rationale": "Same pair, reversed."})
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R088.baseline"]["evidence"], ["EC1_EC4", "EC4_EC1"])
        d = clean_hoq()
        rm(d)["rows"].append(copy.deepcopy(rm(d)["rows"][0]))
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R088.baseline"]["evidence"], ["PC.01"])

    def test_the_hardest_ecs_include_ties_at_the_cut(self):
        d = clean_hoq()
        for r in d["target_values"]["rows"]:
            r["technical_difficulty"] = 5
        d["contingencies"] = [{"id": "W1", "ec_ids": [1, 2, 3]}, {"id": "W2", "ec_ids": [1]}]
        by = self.rules(self.report_of(d))
        self.assertEqual(sorted(by["HOQ.R111"]["evidence"]), ["EC.4 is among the hardest and no scenario names it", "EC.5 is among the hardest and no scenario names it"])

    def test_difficulty_may_sit_on_the_ec_row(self):
        d = clean_hoq()
        for r in d["target_values"]["rows"]:
            del r["technical_difficulty"]
        for i, e in enumerate(ecs(d)):
            e["technical_difficulty"] = 5 - i
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R111"))

    def test_the_reevaluation_documents_old_new_and_reason_for_each_change(self):
        d = clean_hoq()
        d["reevaluation"]["changes"] = [{"cell": "PC.01 x EC.1", "old_value": 1, "new_value": 2, "reason": "Cheap and easy."}]
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R108"))
        del d["reevaluation"]["changes"][0]["new_value"]
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R108"))

    def test_competitor_values_are_filled_or_marked_na(self):
        d = clean_hoq()
        cb(d)["basement_competitors"][0]["competitor_values"].pop("C.2")
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R106.baseline"]["evidence"], ["BASE.EC.1"])

    def test_the_engine_decision_trees_give_the_values_of_m6_qfd_json(self):
        cases = (("PC.LATENCY", {"user_type": "enterprise_app", "flow_class": "user_facing_sync"}, 4),
                 ("PC.LATENCY", {"user_type": "x", "flow_class": "background_async"}, 2),
                 ("PC.LATENCY", {"user_type": "x", "flow_class": "y"}, 3),
                 ("PC.SECURITY", {"data_sensitivity": "none", "regulatory_refs": ["PCI-DSS"]}, 5),
                 ("PC.SECURITY", {"data_sensitivity": "phi", "regulatory_refs": []}, 4),
                 ("PC.SECURITY", {"data_sensitivity": "none", "regulatory_refs": []}, 3),
                 ("PC.COST", {"scale_tier": "high", "user_type": "enterprise_app"}, 2),
                 ("PC.COST", {"scale_tier": "high", "user_type": "consumer_app"}, 3))
        rule = {"PC.LATENCY": "HOQ.R091", "PC.SECURITY": "HOQ.R092", "PC.COST": "HOQ.R093"}
        for key, inputs, want in cases:
            d = clean_hoq()
            d["engine_inputs"].update(inputs)
            d["customer_priorities"][key] = want
            self.assertFalse(self.failed(self.report_of(d), rule[key]), (key, inputs, want))
            d["customer_priorities"][key] = want + 1 if want < 5 else 4
            self.assertTrue(self.failed(self.report_of(d), rule[key]), (key, inputs, want))

    def test_the_priority_scale_is_the_one_the_engine_names(self):
        d = clean_hoq()
        d["customer_priorities"]["PC.COST"] = 6
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R090"]["evidence"], ["/customer_priorities/PC.COST"])

    def test_pc_refs_must_resolve_in_the_upstream_requirements(self):
        up = clean_upstream()
        up["requirement_allocations"] = [{"id": "NFR.77"}]
        d = clean_hoq()
        pcs(d)[0]["nfr_refs"] = ["NFR.77"]
        self.assertFalse(self.failed(self.report_of(d, up=up), "HOQ.R114"))
        pcs(d)[0]["nfr_refs"] = ["NFR.78"]
        self.assertIn("PC.01: NFR.78", self.rules(self.report_of(d, up=up))["HOQ.R114"]["evidence"][0])

    def test_an_ec_must_not_duplicate_a_pc_name(self):
        d = clean_hoq()
        ecs(d)[0]["name"] = "  GOAL 1 limit "
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R099.baseline"]["evidence"], ["EC.1"])

    def test_r071_names_how_many_schema_rules_fail(self):
        d = clean_hoq()
        pcs(d)[0]["short_name"] = "x"
        ev = self.rules(self.report_of(d))["HOQ.R071"]["evidence"]
        self.assertEqual(len(ev), 1)
        self.assertIn("1 of 70 rules do not pass, first HOQ.R012", ev[0])

    def test_a_matrix_cell_outside_ec_order_fails_the_parse_rule(self):
        d = clean_hoq()
        rm(d)["rows"][0]["cells"]["EC9"] = 0
        self.assertIn("REL.PC.01.EC.9 is outside ec_order", self.rules(self.report_of(d))["HOQ.R071"]["evidence"])

    def test_a_repeated_ec_in_ec_order_is_rejected_as_an_axis_error_and_not_counted_as_a_cell(self):
        d = clean_hoq()
        rm(d)["ec_order"].append(1)
        rep = self.report_of(d)
        self.assertTrue(self.failed(rep, "HOQ.R032"))
        self.assertFalse(self.failed(rep, "HOQ.R039"), self.rules(rep)["HOQ.R039"])

    def test_a_repeated_pc_in_pc_order_is_rejected_as_an_axis_error(self):
        d = clean_hoq()
        rm(d)["pc_order"].append("PC.01")
        rep = self.report_of(d)
        self.assertTrue(self.failed(rep, "HOQ.R032"))


class BadInputTests(Contract):
    def test_a_copy_without_the_house_of_quality_file_exits_2(self):
        cp, up = self.make_copy()
        os.rename(os.path.join(cp, COPY_NAME), os.path.join(cp, "other.json"))
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)

    def test_an_upstream_copy_without_a_decision_network_file_exits_2(self):
        cp, up = self.make_copy()
        os.rename(os.path.join(up, UP_NAME), os.path.join(up, "other.json"))
        self.assertEqual(self.check(cp, up)[0], 2)

    def test_a_file_that_is_not_an_object_exits_2(self):
        cp, up = self.make_copy(d=[1, 2])
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 2)
        self.assertIsNone(rep)

    def test_an_existing_report_is_never_overwritten(self):
        cp, up = self.make_copy()
        report = self.path("taken.json")
        with open(report, "w") as f:
            f.write("keep")
        code, so, se = run("check", "--copy", cp, "--report", report, "--upstream", f"decision-network={up}")
        self.assertEqual(code, 2)
        with open(report) as f:
            self.assertEqual(f.read(), "keep")

    def test_the_script_has_no_older_command(self):
        code, so, se = run("build")
        self.assertEqual(code, 2)
        self.assertIn("only the stage contract commands", se)

    def test_a_check_without_the_upstream_flag_still_runs(self):
        cp, _ = self.make_copy()
        code, rep, so, se = self.check(cp)
        self.assertEqual(code, 1)
        self.assertTrue(self.not_run(rep, "HOQ.R114"))


class ApplyTests(Tmp):
    """apply writes a delta only when every record fits. It needs the change fixture of skills/change."""

    @classmethod
    def setUpClass(cls):
        from test_change import Fixture
        cls.Fixture = Fixture

    def setUp(self):
        super().setUp()
        f = self.Fixture(self.tmp)
        f.cr["entry_stages"] = ["house-of-quality"]
        self.manifest = self.path("change-links-fix-20261114T000000Z.json")
        dump(self.manifest, f.manifest)
        dump(self.path("change-request-CR-1-20261114T000000Z.json"), f.cr)

    def apply(self, records):
        dump(self.path("records.json"), records)
        return run("apply", "--manifest", self.manifest, "--cr", "CR-1", "--records", self.path("records.json"), "--out-dir", self.tmp)

    def deltas(self):
        return glob.glob(self.path("change-delta-house-of-quality-CR-1-*.json"))

    @staticmethod
    def rec(rid_kind, body, up=("CR-1", "DN.01")):
        rid, kind = rid_kind
        return {"id": rid, "action": "add", "kind": kind, "up": list(up), "body": body}

    def pc(self, rid="PC.04", **body):
        b = {k: v for k, v in clean_hoq()["customer_requirements"]["rows"][0].items() if k != "pc_id"}
        b.update(body)
        return self.rec((rid, "performance_criterion"), b)

    def ec(self, rid="EC.6", **body):
        b = {k: v for k, v in clean_hoq()["engineering_characteristics"]["rows"][0].items() if k != "ec_id"}
        b.update(body)
        return self.rec((rid, "engineering_characteristic"), b)

    def rel(self, rid="REL.PC.01.EC.2", **body):
        b = {"pc_id": "PC.01", "ec_id": 2, "value": 1, "rationale": "Checks add work on the request path."}
        b.update(body)
        return self.rec((rid, "relationship"), b)

    def tgt(self, rid="TGT.DN.07.EC.1", **body):
        b = {**clean_hoq()["target_values"]["rows"][0], "decision_node_id": "DN.07"}
        b.update(body)
        return self.rec((rid, "architecture_target"), b)

    def test_good_records_of_every_kind_write_a_delta_and_ignore_extra_fields(self):
        recs = [self.pc(extra="x"), self.ec(), self.ec("7"), self.rel(), self.tgt(),
                self.rec(("INT-06", "interpretation"), {"interpretation": "free text"}),
                self.rec(("EFF.hoq.CR-1", "stage_effect"), {"effect": "none"}, ("CR-1",))]
        code, so, se = self.apply(recs)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)
        self.assertEqual([r["id"] for r in load(self.deltas()[0])["records"]][:2], ["PC.04", "EC.6"])

    def test_a_pc_without_a_c1v_field_is_refused_and_names_the_rule(self):
        rec_item = self.pc()
        del rec_item["body"]["full_attribute"]
        code, so, _ = self.apply([rec_item])
        self.assertEqual(code, 1)
        self.assertIn("PC.04: HOQ.R011 field full_attribute", so)
        self.assertEqual(self.deltas(), [])

    def test_a_record_that_uses_the_design_names_is_refused(self):
        rec_item = self.pc()
        rec_item["body"]["criterion"] = rec_item["body"].pop("full_attribute")
        rec_item["body"]["direction_of_change"] = "up"
        code, so, _ = self.apply([rec_item])
        self.assertEqual(code, 1)
        self.assertIn("HOQ.R011", so)
        self.assertIn("HOQ.R014", so)

    def test_an_ec_without_a_derivation_or_importance_is_refused(self):
        rec_item = self.ec()
        del rec_item["body"]["derivation"]
        del rec_item["body"]["importance"]
        code, so, _ = self.apply([rec_item])
        self.assertEqual(code, 1)
        self.assertIn("EC.6: HOQ.R026", so)
        self.assertIn("EC.6: HOQ.R103", so)

    def test_a_relationship_value_of_9_or_a_missing_rationale_is_refused(self):
        code, so, _ = self.apply([self.rel(value=9)])
        self.assertEqual(code, 1)
        self.assertIn("HOQ.R030", so)
        rec_item = self.rel()
        del rec_item["body"]["rationale"]
        code, so, _ = self.apply([rec_item])
        self.assertEqual(code, 1)
        self.assertIn("HOQ.R101", so)

    def test_a_target_with_a_text_ec_id_is_refused(self):
        code, so, _ = self.apply([self.tgt(ec_id="EC.1")])
        self.assertEqual(code, 1)
        self.assertIn("HOQ.R055", so)

    def test_a_body_that_names_another_record_is_refused(self):
        code, so, _ = self.apply([self.pc(pc_id="PC.09")])
        self.assertEqual(code, 1)
        self.assertIn("field pc_id is PC.09", so)
        code, so, _ = self.apply([self.rel(pc_id="PC.02")])
        self.assertIn("field pc_id is PC.02", so)
        code, so, _ = self.apply([self.ec(ec_id=9)])
        self.assertIn("field ec_id is 9", so)

    def test_retire_needs_no_body(self):
        code, so, se = self.apply([{"id": "EC.6", "action": "retire", "kind": "engineering_characteristic", "up": ["CR-1"]}])
        self.assertEqual(code, 0, so + se)

    def test_a_revise_record_is_judged_like_an_add(self):
        rec_item = self.ec("2")
        rec_item["action"] = "revise"
        del rec_item["body"]["unit"]
        code, so, _ = self.apply([rec_item])
        self.assertEqual(code, 1)
        self.assertIn("2: HOQ.R024", so)

    def test_an_id_of_no_known_shape_is_refused(self):
        code, so, _ = self.apply([self.pc("X.1")])
        self.assertEqual(code, 1)
        self.assertIn("X.1", so)

    def test_a_record_without_up_links_is_refused(self):
        rec_item = self.pc()
        rec_item["up"] = []
        code, so, _ = self.apply([rec_item])
        self.assertEqual(code, 1)
        self.assertIn("no up-links", so)

    def test_every_problem_is_listed_not_only_the_first(self):
        a, b = self.pc(), self.ec()
        del a["body"]["short_name"]
        del b["body"]["unit"]
        code, so, _ = self.apply([a, b])
        self.assertEqual(code, 1)
        self.assertIn("PC.04", so)
        self.assertIn("EC.6", so)


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class DrawTests(Contract):
    FRAME_LABELS = ["Roof", "Relationship matrix", "Importance row", "Target row"]

    def draw(self, d=None):
        cp, _ = self.make_copy(d)
        out = self.path(f"out{self.n}", "house-of-quality-20261115T000000Z.openflow.json")
        code, so, se = run("draw", "--copy", cp, "--out", out)
        return code, (load(out) if os.path.exists(out) else None), cp, so + se

    @staticmethod
    def counts(scene):
        page = scene["pages"][0]
        frames = {n["content"]["label"]: n["id"] for n in page["nodes"] if n["kind"] == "frame"}
        return frames, {label: sum(1 for n in page["nodes"] if n.get("parentId") == fid) for label, fid in frames.items()}

    def test_one_page_with_four_named_frames_and_the_copy_hash(self):
        code, scene, cp, out = self.draw()
        self.assertEqual(code, 0, out)
        self.assertEqual(scene["source_sha256"], SC.copy_sha256(cp))
        self.assertEqual(len(scene["pages"]), 1)
        frames, _ = self.counts(scene)
        for label in self.FRAME_LABELS:
            self.assertIn(label, frames)

    def test_each_frame_holds_one_node_per_element_of_the_copy(self):
        d = clean_hoq()
        code, scene, cp, out = self.draw(d)
        self.assertEqual(code, 0, out)
        _, n = self.counts(scene)
        nonzero_cells = sum(1 for r in rm(d)["rows"] for v in r["cells"].values() if v != 0)
        self.assertEqual(n["Relationship matrix"], nonzero_cells)
        self.assertEqual(n["Roof"], len(d["roof_correlations"]["pairs"]))
        self.assertEqual(n["Importance row"], len(ecs(d)))
        self.assertEqual(n["Target row"], len(ecs(d)))
        self.assertEqual((n["Relationship matrix"], n["Roof"], n["Importance row"], n["Target row"]), (6, 1, 5, 5))

    def test_counts_follow_the_copy_when_it_changes(self):
        d = clean_hoq()
        m_second_pair(d)
        rm(d)["rows"][0]["cells"]["EC2"] = 1
        ecs(d).append({**ecs(d)[0], "ec_id": 6, "name": "Sixth measure"})
        code, scene, _, out = self.draw(d)
        self.assertEqual(code, 0, out)
        _, n = self.counts(scene)
        self.assertEqual((n["Relationship matrix"], n["Roof"], n["Importance row"], n["Target row"]), (7, 2, 6, 6))

    def test_the_merge_container_and_cells_beyond_the_scale_are_drawn_too(self):
        d = ContainerTests.older_shape()
        code, scene, _, out = self.draw(d)
        self.assertEqual(code, 0, out)
        _, n = self.counts(scene)
        self.assertEqual(n["Relationship matrix"], 1)
        self.assertEqual(n["Importance row"], 1)

    def test_an_empty_frame_is_still_drawn(self):
        d = clean_hoq()
        d["roof_correlations"]["pairs"] = []
        code, scene, _, out = self.draw(d)
        self.assertEqual(code, 0, out)
        frames, n = self.counts(scene)
        self.assertEqual(n["Roof"], 0)
        self.assertIn("Roof", frames)

    def test_the_dsl_validates_with_openflowkit(self):
        dsl = H.draw_dsl(clean_hoq())
        path = self.path("probe.ofk")
        with open(path, "w") as f:
            f.write(dsl)
        r = subprocess.run(["npx", "-y", "openflowkit", "validate", path], capture_output=True, text=True, cwd=tempfile.gettempdir())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_node_label_with_quotes_does_not_break_the_dsl(self):
        d = clean_hoq()
        ecs(d)[0]["name"] = 'Say "hi" \\ and\nmore'
        code, scene, _, out = self.draw(d)
        self.assertEqual(code, 0, out)

    def test_the_out_name_must_follow_the_contract(self):
        cp, _ = self.make_copy()
        code, so, se = run("draw", "--copy", cp, "--out", self.path("plain.openflow.json"))
        self.assertEqual(code, 2)

    def test_draw_never_overwrites(self):
        cp, _ = self.make_copy()
        out = self.path("house-of-quality-20261115T000000Z.openflow.json")
        self.assertEqual(run("draw", "--copy", cp, "--out", out)[0], 0)
        self.assertEqual(run("draw", "--copy", cp, "--out", out)[0], 2)


if __name__ == "__main__":
    unittest.main()
