"""Fold-path tests for house_of_quality.py.

Run: /usr/local/bin/python3 test_house_of_quality_fold.py
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, HERE)
import house_of_quality as H  # noqa: E402
from test_house_of_quality_contract import (  # noqa: E402
    COPY_NAME, Contract, clean_hoq, ecs, load, pcs, rm,
)

TARGETS_FILE = os.path.join(HERE, "fixtures", "house-of-quality-merge-targets.json")
STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def fold_fixture():
    d = clean_hoq()
    d["interpretations"] = []
    d["architecture_targets"] = []
    return d


def rec(rid_action, body=None, up=("CR-1",)):
    rid, action = rid_action
    r = {"id": rid, "action": action, "up": list(up)}
    if body is not None:
        r["body"] = body
    return r


def row_body(row, id_field):
    return {k: v for k, v in row.items() if k != id_field}


class FoldPath(Contract):
    """One well-formed record of each kind passes apply, lands where the rules read it with the proposed targets."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.examples, cls.old_examples = [], []
        for t in cls.proposal:
            into = cls.old_examples if t.get("_shape") == "old" else cls.examples
            if t["_example"]["id"] not in [e["id"] for e in into]:
                into.append(t["_example"])
        cls.live = load(STAGES_FILE)["merge_targets"]["house-of-quality"]

    def merged(self, records, targets=None, doc=None):
        targets = self.targets if targets is None else targets
        doc = doc if doc is not None else fold_fixture()
        files = {COPY_NAME: doc}
        errors, changed, landed = [], [], {}
        for r in records:
            hits = self.MG.targets_for(targets, files, r["id"])
            for t, name in hits:
                landed.setdefault(r["id"], []).append(t["pointer"])
                self.MG.apply_record(files[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
        return doc, changed, landed, errors

    def fold(self, records, targets=None):
        doc, changed, landed, errors = self.merged(records, targets)
        return errors, landed, self.report_of(doc, change_records=changed)

    @staticmethod
    def stage_count(rep):
        return sum(max(1, len(r["evidence"])) for r in rep["rules"] if r["class"] == "stage" and r["status"] == "fail" and not r.get("not_run"))

    def assert_folds(self, records, targets=None):
        self.assertEqual(H.apply(records, None), [])
        errors, landed, rep = self.fold(records, targets)
        self.assertEqual(errors, [])
        self.assertEqual([r["id"] for r in records if r["id"] not in landed], [])
        failing = [(r["rule_id"], r["evidence"]) for r in rep["rules"] if r["status"] == "fail" and not r.get("not_run")]
        self.assertEqual((rep["counts"]["record_failures"], self.stage_count(rep)), (0, 0), failing)
        return landed, rep

    def pc_add(self, weights=(0.4, 0.24, 0.16, 0.2), drop=()):
        d = fold_fixture()
        pcs_ = pcs(d)
        new = dict(row_body(pcs_[0], "pc_id"), full_attribute="The system shall keep goal 4 within its limit.",
                   short_name="Goal 4 limit", relative_importance=weights[3])
        out = [rec(("PC.04", "add"), new, ("CR-1", "NFR.01")),
               rec(("BP.PC.04", "add"), {"a_low": 2, "a_high": 4, "a_target": 3, "competitor_ratings": {"C.1": 5, "C.2": 2},
                                         "rationale": "Customers rate the new goal on the 1 to 5 scale."}, ("CR-1", "PC.04")),
               rec(("REL.PC.04.EC.1", "add"), {"pc_id": "PC.04", "ec_id": 1, "value": 1, "rationale": "The new goal depends on boundary checks."},
                   ("CR-1", "PC.04"))]
        out += [rec((r["pc_id"], "revise"), dict(row_body(r, "pc_id"), relative_importance=w), ("CR-1", "PC.04")) for r, w in zip(pcs_, weights)]
        out.append(rec(("WGT.sum", "revise"), {"value": sum(weights)}, ("CR-1", "PC.04")))
        return [r for r in out if r["id"] not in drop]

    def ec_add(self, drop=()):
        d = fold_fixture()
        out = [rec(("EC.6", "add"), dict(row_body(ecs(d)[0], "ec_id"), name="Measure number 6"), ("CR-1", "DN.06")),
               rec(("TGT.EC.6", "add"), dict(row_body(d["target_values"]["rows"][0], "ec_id"), technical_difficulty=1), ("CR-1", "EC.6")),
               rec(("BASE.EC.6", "add"), {"competitor_values": {"C.1": "120 ms Est.", "C.2": "N/A"}}, ("CR-1", "EC.6")),
               rec(("REL.PC.01.EC.6", "add"), {"pc_id": "PC.01", "ec_id": 6, "value": 1, "rationale": "The new measure drives goal 1."}, ("CR-1", "EC.6")),
               rec(("ORDER.EC.6", "add"), {"why": "The new EC is a column of the matrix."}, ("CR-1", "EC.6")),
               rec(("MSTAT.total_cells", "revise"), {"value": 18}, ("CR-1", "EC.6")),
               rec(("MSTAT.nonzero_cells", "revise"), {"value": 7}, ("CR-1", "EC.6")),
               rec(("MSTAT.sparsity_pct", "revise"), {"value": (1 - 7 / 18) * 100}, ("CR-1", "EC.6"))]
        return [r for r in out if r["id"] not in drop]

    def test_every_example_of_the_proposal_is_accepted_by_apply(self):
        self.assertEqual(H.apply(self.examples, None), [])

    def test_every_example_lands_in_its_place_and_nothing_fails(self):
        _, _, landed, errors = self.merged(self.examples)
        self.assertEqual(errors, [])
        self.assertEqual({k: v for k, v in landed.items()}, {
            "2": ["/engineering_characteristics/rows"], "EC.6": ["/engineering_characteristics/rows"],
            "PC.04": ["/customer_requirements/rows"], "INT-06": ["/interpretations"],
            "REL.PC.04.EC.1": ["/relationship_matrix/nonzero_cells"], "TGT.EC.6": ["/target_values/rows"],
            "TGT.DN.19.EC.28": ["/architecture_targets"], "BASE.EC.6": ["/competitive_benchmarks/basement_competitors"],
            "BP.PC.04": ["/competitive_benchmarks/back_porch"], "WGT.sum": ["/customer_requirements/weights_check"],
            "MSTAT.nonzero_cells": ["/relationship_matrix/stats"], "ORDER.EC.6": ["/relationship_matrix/ec_order"],
            "ORDER.PC.04": ["/relationship_matrix/pc_order"], "ROW.PC.04": ["/relationship_matrix/rows"],
            "RAXIS.EC.6": ["/roof_correlations/ec_axis"], "ROOF.EC2_EC6": ["/roof_correlations/pairs"],
            "RSTAT.nonzero_pairs": ["/roof_correlations/stats"]})

    def test_the_proposal_file_is_the_live_list(self):
        self.assertEqual(self.live, self.targets)
        self.assertEqual([t["_example"]["id"] for t in self.proposal if t.get("_shape") == "old"], ["11", "EC.27", "PC.18"])
        for t in self.proposal:
            self.assertTrue(t.get("_record_id") and t.get("_example"), t["ids"])

    def test_the_live_targets_land_every_example_in_its_place(self):
        _, _, landed, errors = self.merged(self.examples, self.live)
        self.assertEqual(errors, [])
        self.assertEqual([r["id"] for r in self.examples if r["id"] not in landed], [])

    def test_the_old_targets_still_land_the_records_of_the_file_in_the_old_shape(self):
        doc = {"performance_criteria": [], "interpretations": [], "relationship_matrix": {"nonzero_cells": []},
               "engineering_characteristics": [{"ec_id": 11, "name": "Old"}]}
        _, _, landed, errors = self.merged(self.old_examples, self.live, doc)
        self.assertEqual(errors, [])
        self.assertEqual(landed, {"11": ["/engineering_characteristics"], "EC.27": ["/engineering_characteristics"],
                                  "PC.18": ["/performance_criteria"]})
        self.assertEqual([e["ec_id"] for e in doc["engineering_characteristics"]], [11, 27])
        self.assertEqual(doc["engineering_characteristics"][0]["name"], "Rate-limit headroom")

    def test_a_change_that_adds_one_pc_folds(self):
        landed, _ = self.assert_folds(self.pc_add())
        self.assertEqual(landed["PC.04"], ["/customer_requirements/rows"])
        self.assertEqual(landed["PC.01"], ["/customer_requirements/rows"])

    def test_a_pc_add_needs_each_companion_or_the_count_rises(self):
        _, _, rep = self.fold(self.pc_add(drop=("BP.PC.04",)))
        self.assertTrue({"HOQ.R084.baseline", "HOQ.R096"} <= {r["rule_id"] for r in rep["rules"] if r["status"] == "fail"})
        _, _, rep = self.fold(self.pc_add(weights=(0.5, 0.3, 0.2, 0.2)))
        self.assertTrue({"HOQ.R018", "HOQ.R085"} <= {r["rule_id"] for r in rep["rules"] if r["status"] == "fail"})
        _, _, rep = self.fold(self.pc_add(drop=("REL.PC.04.EC.1",)))
        self.assertEqual(self.rules(rep)["HOQ.R083"]["evidence"], ["PC.04"])

    def test_wgt_sum_matters_only_when_the_weights_sum_to_something_but_1(self):
        weights = (0.4, 0.24, 0.1595, 0.2)
        self.assert_folds(self.pc_add(weights=weights))
        _, _, rep = self.fold(self.pc_add(weights=weights, drop=("WGT.sum",)))
        self.assertEqual(self.rules(rep)["HOQ.R019"]["status"], "fail")
        self.assertEqual(self.rules(rep)["HOQ.R085"]["status"], "pass")

    def test_a_change_that_revises_one_pc_folds(self):
        d = fold_fixture()
        r = pcs(d)[1]
        self.assert_folds([rec(("PC.02", "revise"), dict(row_body(r, "pc_id"), derivation_note="The note now names the second NFR."), ("CR-1", "NFR.02"))])

    def test_a_change_that_revises_one_ec_folds_under_both_id_forms(self):
        d = fold_fixture()
        body = dict(row_body(ecs(d)[1], "ec_id"), name="Measure number 2, renamed")
        for rid in ("EC.2", "2"):
            landed, _ = self.assert_folds([rec((rid, "revise"), body, ("CR-1", "DN.02"))])
            self.assertEqual(landed[rid], ["/engineering_characteristics/rows"])

    def test_a_change_that_revises_one_cell_folds(self):
        self.assert_folds([rec(("REL.PC.01.EC.1", "revise"), {"pc_id": "PC.01", "ec_id": 1, "value": 1, "rationale": "The check covers less than first thought."})])

    def test_a_cell_added_inside_the_axes_needs_the_stats_records(self):
        cell = rec(("REL.PC.02.EC.1", "add"), {"pc_id": "PC.02", "ec_id": 1, "value": 1, "rationale": "Reads share the boundary check."})
        stats = [rec(("MSTAT.nonzero_cells", "revise"), {"value": 7}), rec(("MSTAT.sparsity_pct", "revise"), {"value": (1 - 7 / 15) * 100})]
        self.assert_folds([cell] + stats)
        _, _, rep = self.fold([cell])
        self.assertEqual(self.rules(rep)["HOQ.R039"]["status"], "fail")

    def test_a_change_that_revises_one_target_folds(self):
        d = fold_fixture()
        self.assert_folds([rec(("TGT.EC.2", "revise"), dict(row_body(d["target_values"]["rows"][1], "ec_id"), target=25))])

    def test_a_change_that_adds_an_interpretation_folds(self):
        landed, _ = self.assert_folds([rec(("INT-06", "add"), {"interpretation": "The adopted policy selects business days."})])
        self.assertEqual(landed["INT-06"], ["/interpretations"])

    def test_a_stage_effect_needs_no_target_and_passes_apply(self):
        eff = {"id": "EFF.hoq.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"], "body": {"effect": "none"}}
        self.assertEqual(H.apply([eff], None), [])
        self.assertEqual(self.MG.targets_for(self.targets, {COPY_NAME: {}}, "EFF.hoq.CR-1"), [])

    def test_a_change_that_adds_one_ec_folds(self):
        landed, _ = self.assert_folds(self.ec_add())
        self.assertEqual(landed["ORDER.EC.6"], ["/relationship_matrix/ec_order"])
        doc, _, _, _ = self.merged(self.ec_add())
        self.assertEqual(rm(doc)["ec_order"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(rm(doc)["stats"]["total_cells"], 18)

    def test_an_ec_add_without_ec_order_raises_the_count_by_the_cell_outside_it(self):
        drop = ("ORDER.EC.6", "MSTAT.total_cells", "MSTAT.nonzero_cells", "MSTAT.sparsity_pct")
        errors, _, rep = self.fold(self.ec_add(drop=drop))
        self.assertEqual(errors, [])
        self.assertEqual(rep["counts"]["record_failures"], 0)
        failing = {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["status"] == "fail"}
        self.assertEqual(failing, {"HOQ.R071": ["REL.PC.01.EC.6 is outside ec_order"]})

    def test_an_ec_add_with_ec_order_and_without_the_stats_raises_r039(self):
        _, _, rep = self.fold(self.ec_add(drop=("MSTAT.total_cells", "MSTAT.nonzero_cells", "MSTAT.sparsity_pct")))
        self.assertEqual({r["rule_id"] for r in rep["rules"] if r["status"] == "fail"}, {"HOQ.R039", "HOQ.R071"})
        self.assertEqual(len(self.rules(rep)["HOQ.R039"]["evidence"]), 3)

    def test_an_ec_add_needs_a_cell_a_target_and_a_basement_row(self):
        _, _, rep = self.fold(self.ec_add(drop=("REL.PC.01.EC.6",)))
        self.assertEqual(self.rules(rep)["HOQ.R083"]["evidence"], ["EC.6"])
        _, _, rep = self.fold(self.ec_add(drop=("TGT.EC.6",)))
        self.assertIn("EC.6 has no row", self.rules(rep)["HOQ.R069"]["evidence"])
        _, _, rep = self.fold(self.ec_add(drop=("BASE.EC.6",)))
        self.assertIn("EC.6 has no row", self.rules(rep)["HOQ.R070"]["evidence"])

    def pc_in_axes(self, drop=()):
        out = self.pc_add() + [
            rec(("ORDER.PC.04", "add"), {"why": "The new PC is a row of the matrix."}, ("CR-1", "PC.04")),
            rec(("ROW.PC.04", "add"), {"cells": {f"EC{e}": 1 if e == 1 else 0 for e in range(1, 6)}}, ("CR-1", "PC.04")),
            rec(("MSTAT.total_cells", "revise"), {"value": 20}, ("CR-1", "PC.04")),
            rec(("MSTAT.nonzero_cells", "revise"), {"value": 7}, ("CR-1", "PC.04")),
            rec(("MSTAT.sparsity_pct", "revise"), {"value": 65}, ("CR-1", "PC.04"))]
        return [r for r in out if r["id"] not in drop]

    def test_the_row_and_roof_targets_land_a_row_an_axis_value_a_pair_and_a_stat(self):
        records = [rec(("ROW.PC.04", "add"), {"cells": {"EC1": 1}}), rec(("RAXIS.EC.6", "add"), {"why": "x"}),
                   rec(("ROOF.EC2_EC6", "add"), {"i": 2, "j": 6}), rec(("RSTAT.nonzero_pairs", "revise"), {"value": 2})]
        doc, _, landed, errors = self.merged(records)
        self.assertEqual(errors, [])
        self.assertEqual(landed, {"ROW.PC.04": ["/relationship_matrix/rows"], "RAXIS.EC.6": ["/roof_correlations/ec_axis"],
                                  "ROOF.EC2_EC6": ["/roof_correlations/pairs"], "RSTAT.nonzero_pairs": ["/roof_correlations/stats"]})
        self.assertEqual(rm(doc)["rows"][-1]["pc_id"], "PC.04")
        self.assertEqual(doc["roof_correlations"]["pairs"][-1]["pair_key"], "EC2_EC6")
        self.assertEqual(doc["roof_correlations"]["ec_axis"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(doc["roof_correlations"]["stats"]["nonzero_pairs"], 2)

    def test_a_pc_in_pc_order_needs_its_row_and_the_stats_to_follow(self):
        _, _, rep = self.fold(self.pc_in_axes(drop=("ROW.PC.04",)))
        self.assertEqual(self.rules(rep)["HOQ.R036"]["status"], "fail")
        self.assert_folds(self.pc_in_axes())

    def test_an_ec_on_the_roof_axis_needs_a_pair_and_the_roof_stats(self):
        base = self.ec_add() + [rec(("RAXIS.EC.6", "add"), {"why": "x"}, ("CR-1", "EC.6")),
                                rec(("RSTAT.total_lower_triangle_pairs", "revise"), {"value": 15}, ("CR-1", "EC.6")),
                                rec(("RSTAT.nonzero_pairs", "revise"), {"value": 2}, ("CR-1", "EC.6")),
                                rec(("RSTAT.nonzero_pct", "revise"), {"value": 2 / 15 * 100}, ("CR-1", "EC.6")),
                                rec(("ROOF.EC2_EC6", "add"), {"i": 2, "j": 6, "symbol": "+", "integer_value": 1,
                                                              "rationale": "The new measure shares work with measure 2."}, ("CR-1", "EC.6"))]
        self.assert_folds(base)
        _, _, rep = self.fold([r for r in base if r["id"] not in ("ROOF.EC2_EC6", "RSTAT.nonzero_pairs", "RSTAT.nonzero_pct")])
        self.assertEqual({r["rule_id"] for r in rep["rules"] if r["status"] == "fail"}, {"HOQ.R053", "HOQ.R071", "HOQ.R102"})

    def test_a_cell_revise_with_its_row_leaves_the_row_and_the_record_equal(self):
        d = fold_fixture()
        cells = dict(rm(d)["rows"][0]["cells"], EC1=1)
        records = [rec(("REL.PC.01.EC.1", "revise"), {"pc_id": "PC.01", "ec_id": 1, "value": 1, "rationale": "The check covers less."}),
                   rec(("ROW.PC.01", "revise"), {"cells": cells})]
        self.assert_folds(records)
        doc, _, _, _ = self.merged(records)
        self.assertEqual(rm(doc)["rows"][0]["cells"]["EC1"], 1)

    def test_a_row_roof_pair_and_roof_stat_record_is_checked_by_apply_like_by_the_rules(self):
        good = [rec(("ROW.PC.04", "add"), {"cells": {"EC1": 1, "EC2": 0}}), rec(("ROW.PC.01", "retire")),
                rec(("RAXIS.EC.6", "add"), {"why": "x"}), rec(("RAXIS.EC.5", "retire")),
                rec(("ROOF.EC2_EC6", "add"), {"i": 2, "j": 6, "symbol": "+", "integer_value": 1, "rationale": "Shared work between the two."}),
                rec(("RSTAT.nonzero_pct", "revise"), {"value": 13.3}), rec(("RSTAT.tradeoffs_flagged_for_design_targets", "revise"), {"value": ["EC2_EC6"]})]
        self.assertEqual(H.apply(good, None), [])
        out = "\n".join(H.apply([
            rec(("ROW.PC.04", "add"), {"cells": {"EC1": 9}}), rec(("ROW.PC.05", "add"), {"cells": {"X": 1}}),
            rec(("ROW.PC.06", "add"), {"pc_id": "PC.07", "cells": {}}), rec(("RAXIS.EC.6", "revise"), {"why": "x"}),
            rec(("ROOF.EC2_EC6", "add"), {"i": 2, "j": 7, "symbol": "+", "integer_value": 1, "rationale": "Shared work between the two."}),
            rec(("ROOF.EC6_EC2", "add"), {"i": 6, "j": 2, "symbol": "+", "integer_value": 1, "rationale": "Shared work between the two."}),
            rec(("ROOF.EC3_EC4", "add"), {"i": 3, "j": 4, "symbol": "+", "integer_value": 2, "rationale": "short"}),
            rec(("RSTAT.nonzero_pairs", "revise"), {"value": -1}), rec(("RSTAT.other", "revise"), {"value": 1}),
            rec(("RSTAT.tradeoffs_flagged_for_design_targets", "revise"), {"value": ["bad"]})], None))
        for needle in ("ROW.PC.04: HOQ.R030 cell EC1", "ROW.PC.05: HOQ.R031", "ROW.PC.06: field pc_id is PC.07",
                       "RAXIS.EC.6: the action must be add or retire", "ROOF.EC2_EC6: HOQ.R049", "ROOF.EC6_EC2: HOQ.R048",
                       "ROOF.EC3_EC4: HOQ.R049", "ROOF.EC3_EC4: HOQ.R047", "RSTAT.nonzero_pairs: field value must be an integer of 0 or more",
                       "RSTAT.other: the ID matches none of", "RSTAT.tradeoffs_flagged_for_design_targets: field value must be a list of EC pair keys"):
            self.assertIn(needle, out)

    def test_an_ec_retire_takes_the_number_out_of_ec_order(self):
        doc, _, landed, errors = self.merged([rec(("ORDER.EC.5", "retire"))])
        self.assertEqual((errors, rm(doc)["ec_order"], landed), ([], [1, 2, 3, 4], {"ORDER.EC.5": ["/relationship_matrix/ec_order"]}))

    def test_order_records_pass_apply_for_add_and_retire_only(self):
        self.assertEqual(H.apply([rec(("ORDER.EC.6", "add"), {"why": "x"}), rec(("ORDER.PC.04", "add"), {"why": "x"}),
                                  rec(("ORDER.EC.5", "retire")), rec(("ORDER.PC.03", "retire"))], None), [])
        out = "\n".join(H.apply([rec(("ORDER.EC.6", "revise"), {"why": "x"}), rec(("ORDER.EC.x", "add"), {"why": "x"}),
                                 rec(("ORDER.PC.x", "add"), {"why": "x"}), rec(("ORDER.EC.7", "add"))], None))
        self.assertIn("ORDER.EC.6: the action must be add or retire", out)
        self.assertIn("ORDER.EC.x: the ID matches none of", out)
        self.assertIn("ORDER.PC.x: the ID matches none of", out)
        self.assertIn("ORDER.EC.7: no body", out)

    def test_a_relationship_record_is_judged_even_when_rows_hold_the_cell(self):
        doc, changed, _, errors = self.merged([rec(("REL.PC.01.EC.1", "revise"), {"pc_id": "PC.01", "ec_id": 1, "value": 9, "rationale": "A value off the scale."})])
        self.assertEqual(errors, [])
        rep = self.report_of(doc, change_records=changed)
        self.assertEqual(self.rules(rep)["HOQ.R030"]["evidence"], ["REL.PC.01.EC.1"])

    def test_the_new_kinds_are_checked_by_apply_like_by_the_rules(self):
        bad = [rec(("BASE.EC.6", "add"), {}), rec(("BP.PC.04", "add"), {"a_low": 4, "a_high": 2, "a_target": 3, "competitor_ratings": {"C.1": 5}, "rationale": "A row that is out of order."}),
               rec(("TGT.EC.6", "add"), {"unit": "count"}), rec(("WGT.sum", "revise"), {}), rec(("MSTAT.nonzero_cells", "revise"), {"value": "7"})]
        out = "\n".join(H.apply(bad, None))
        for needle in ("BASE.EC.6: HOQ.R065", "BP.PC.04: HOQ.R064", "TGT.EC.6: HOQ.R055", "WGT.sum: field value is missing",
                       "MSTAT.nonzero_cells: field value must be an integer of 0 or more"):
            self.assertIn(needle, out)
        self.assertTrue(H.apply([rec(("WGT.other", "revise"), {"value": 1})], None))
        self.assertTrue(H.apply([rec(("BASE.EC.6", "add"), {"competitor_values": {"C.1": "x"}}), rec(("BP.X", "add"), {})], None))

    def test_a_record_in_the_older_shape_is_refused_by_apply(self):
        pc18 = rec(("PC.18", "add"), {"name": "Held parcels", "nfr_refs": ["NFR-052", "NFR-053"], "raw_importance": 4,
                                      "weight_state": "proposed", "weight_basis": "A missed pickup costs a second delivery.", "direction_of_change": "up",
                                      "criterion": "Each held parcel is in the pickup queue.", "design_calls": ["CR-1.g"]})
        ec27 = rec(("EC.27", "add"), {"name": "Pickup point coverage", "unit": "fraction", "direction_of_change": "up",
                                      "primary_pc_ids": ["PC.03"], "measurement": "Count the addresses within 1 km of a pickup point.", "technical_difficulty": 2})
        rel = rec(("REL.PC.03.EC.27", "add"), {"pc_id": "PC.03", "ec_id": "EC.27", "value": 9, "basis": "Lineage is what approval rests on."})
        tgt = rec(("TGT.DN.13.EC.27", "add"), {"decision_node_id": "DN.13", "ec_id": "EC.27", "proposed_target": 1.0, "target_operator": ">="})
        out = "\n".join(H.apply([pc18, ec27, rel, tgt], None))
        for needle in ("PC.18: HOQ.R011", "PC.18: HOQ.R012", "PC.18: HOQ.R014", "PC.18: HOQ.R015", "PC.18: HOQ.R016", "EC.27: HOQ.R025",
                       "EC.27: HOQ.R026", "EC.27: HOQ.R103", "REL.PC.03.EC.27: HOQ.R030", "REL.PC.03.EC.27: HOQ.R101", "TGT.DN.13.EC.27: HOQ.R055"):
            self.assertIn(needle, out)


if __name__ == "__main__":
    unittest.main()
