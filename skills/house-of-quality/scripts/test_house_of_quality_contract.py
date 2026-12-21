"""Tests for house_of_quality.py in the stage contract form. Run: /usr/local/bin/python3 test_house_of_quality_contract.py

One small clean copy in c1v hoq.v1 shape passes every rule. Each rule then has one test that breaks the copy in the one way
the rule forbids. The tests read no file outside this repository and pass from any checkout path.
"""
import copy
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "house_of_quality.py")
ENGINE = os.path.join(os.path.dirname(HERE), "references", "m6-qfd.json")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, HERE)
import stage_contract as SC  # noqa: E402
import house_of_quality as H  # noqa: E402

COPY_NAME, UP_NAME = "house-of-quality-2026-11-15.json", "decision-network-2026-11-15.json"
UP = ["↑", "↓", "target"]


def run(*args, extra=()):
    r = subprocess.run([sys.executable, *extra, SCRIPT, *args], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def load(path):
    with open(path) as f:
        return json.load(f)


def dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")


def clean_hoq():
    """3 PCs, 5 ECs, 2 competitors. Written in hoq.v1 shape, plus the fields the method note and the engine rules read."""
    pcs = [{"pc_id": f"PC.0{i}", "full_attribute": f"The system shall keep goal {i} within its limit.",
            "short_name": f"Goal {i} limit", "relative_importance": w, "direction_of_change": UP[0],
            "nfr_refs": [f"NFR.0{i}"], "derivation_note": f"NFR.0{i} anchors this row, so the weight is {w}."}
           for i, w in ((1, 0.5), (2, 0.3), (3, 0.2))]
    ecs = [{"ec_id": n, "name": f"Measure number {n}", "unit": "count", "direction_of_change": UP[(n - 1) % 3],
            "derivation": {"kind": "decision-node", "decision_node_id": f"DN.0{n}", "property_path": "/measurable_properties/0"}
            if n < 5 else {"kind": "constant", "constant_name": "LATENCY_TARGET_MS"},
            "importance": {"positive": 0.25, "negative": 0.125, "total": 0.375}} for n in range(1, 6)]
    cells = {1: {1: 2, 4: -1}, 2: {2: 1, 5: 1}, 3: {3: 2, 4: 1}}
    rows = [{"pc_id": f"PC.0{p}", "cells": {f"EC{e}": cells[p].get(e, 0) for e in range(1, 6)}} for p in (1, 2, 3)]
    nonzero = [{"pc_id": f"PC.0{p}", "ec_id": e, "value": v, "rationale": f"Cell {p} {e} follows from the decision."}
               for p in cells for e, v in cells[p].items()]
    targets = [{"ec_id": n, "unit": "count", "target": n * 10, "external_threshold": "—",
                "technical_difficulty": 6 - n, "estimated_cost": n, "constant_ref": None if n < 5 else "LATENCY_TARGET_MS",
                "derivation_note": f"Target {n} follows the constant."} for n in range(1, 6)]
    back = [{"pc_id": f"PC.0{p}", "a_low": 2, "a_high": 4, "a_target": 3, "competitor_ratings": {"C.1": 5, "C.2": 2},
             "rationale": f"Customers rate row {p} on the 1 to 5 scale."} for p in (1, 2, 3)]
    base = [{"ec_id": n, "competitor_values": {"C.1": "120 ms Est.", "C.2": "N/A"}} for n in range(1, 6)]
    return {
        "_schema": "module-6.hoq.v1", "_output_path": "hoq.v1.json",
        "_upstream_refs": {"nfrs": "nfrs.v2.json", "constants": "constants.v2.json",
                           "decision_network": "decision-network.json", "kb_8_atlas_root": "atlas/"},
        "_winning_concept": "A, the first architecture", "produced_at": "2026-11-15", "produced_by": "test", "system_name": "Parcel shop",
        "metadata": {"project_title": "Parcel shop", "developed_by": "test", "last_updated": "2026-11-15"},
        "customer_requirements": {"_phase": "module-6.phase-1.customer-requirements.v1", "rows": pcs,
                                  "weights_check": {"sum": sum(r["relative_importance"] for r in pcs), "passes": True, "tolerance": 0.001}},
        "engineering_characteristics": {"_phase": "module-6.phase-2.engineering-characteristics.v1", "rows": ecs},
        "relationship_matrix": {
            "_phase": "module-6.phase-3.relationship-matrix.v1", "pc_order": [r["pc_id"] for r in pcs], "ec_order": [1, 2, 3, 4, 5],
            "rows": rows, "sparsity_floor_pct": 25, "flagged_ec_no_pc": [],
            "stats": {"total_cells": 15, "nonzero_cells": 6, "sparsity_pct": 60, "meets_sparsity_threshold": True,
                      "rows_without_nonzero": [], "cols_without_nonzero": []},
            "nonzero_cells": nonzero},
        "roof_correlations": {
            "_phase": "module-6.phase-4.roof-correlations.v1", "ec_axis": [1, 2, 3, 4, 5],
            "pairs": [{"pair_key": "EC1_EC4", "i": 1, "j": 4, "symbol": "-", "integer_value": -1,
                       "rationale": "More checks add request work."}],
            "stats": {"total_lower_triangle_pairs": 10, "nonzero_pairs": 1, "nonzero_pct": 10,
                      "tradeoffs_flagged_for_design_targets": []}},
        "target_values": {"_phase": "module-6.phase-5.target-values.v1", "rows": targets},
        "competitive_benchmarks": {
            "_phase": "module-6.phase-6.competitive-benchmarks.v1",
            "competitors": [{"competitor_id": "C.1", "name": "Rival one", "atlas_entry_ref": None},
                            {"competitor_id": "C.2", "name": "Rival two", "atlas_entry_ref": "atlas/two.md"}],
            "back_porch": back, "basement_competitors": base,
            "weighted_performance_score": {"a_low": 2.0, "a_high": 4.0, "a_target": 3.0, "C.1": 5.0, "C.2": 2.0}},
        "customer_priorities": {"PC.LATENCY": 5, "PC.SECURITY": 5, "PC.COST": 4},
        "engine_inputs": {"user_type": "consumer_app", "flow_class": "user_facing_sync", "data_sensitivity": "pii",
                          "regulatory_refs": ["HIPAA"], "scale_tier": "low"},
        "reevaluation": {"changes": [], "reason": "Difficulty and cost reviewed. No relationship needed a change."},
        "contingencies": [{"id": "WHAT-01", "ec_ids": [1, 2]}, {"id": "WHAT-02", "ec_ids": [3]}],
    }


def clean_upstream():
    return {"m6_handoff": {"nfr_inputs": [{"id": f"NFR.0{i}"} for i in (1, 2, 3)]}, "requirement_allocations": []}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.n = 0

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class Contract(Tmp):
    def make_copy(self, d=None, up=None, change_records=(), with_up=True):
        self.n += 1
        cp, upc = self.path(f"copy{self.n}"), self.path(f"up{self.n}")
        dump(os.path.join(cp, COPY_NAME), d if d is not None else clean_hoq())
        dump(os.path.join(cp, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "stage": "house-of-quality",
                                                         "change_records": list(change_records)})
        dump(os.path.join(cp, "stage-effects.json"), {"_schema": "prd.stage-effects.v1", "stage": "house-of-quality", "records": []})
        dump(os.path.join(upc, UP_NAME), up if up is not None else clean_upstream())
        return cp, (upc if with_up else None)

    def check(self, cp, up=None, extra=()):
        report = self.path(f"report{self.n}-{len(glob.glob(self.path('report*')))}.json")
        args = ["check", "--copy", cp, "--report", report, *extra]
        if up:
            args += ["--upstream", f"decision-network={up}"]
        code, so, se = run(*args)
        return code, (load(report) if os.path.exists(report) else None), so, se

    def report_of(self, d=None, up=None, change_records=(), with_up=True):
        cp, upc = self.make_copy(d, up, change_records, with_up)
        code, rep, so, se = self.check(cp, upc)
        self.assertIn(code, (0, 1), so + se)
        return rep

    @staticmethod
    def rules(rep):
        return {r["rule_id"]: r for r in rep["rules"]}

    @staticmethod
    def failed(rep, rid):
        by = {r["rule_id"]: r for r in rep["rules"]}
        return any(by[i]["status"] == "fail" for i in (rid, rid + ".baseline") if i in by)

    @staticmethod
    def not_run(rep, rid):
        by = {r["rule_id"]: r for r in rep["rules"]}
        return any(by[i].get("not_run") for i in (rid, rid + ".baseline") if i in by)


# One mutation per rule. Each breaks the clean copy in the one way the rule forbids.

def pcs(d):
    return d["customer_requirements"]["rows"]


def ecs(d):
    return d["engineering_characteristics"]["rows"]


def rm(d):
    return d["relationship_matrix"]


def cb(d):
    return d["competitive_benchmarks"]


def set_(path, value):
    def f(d):
        for p in path[:-1]:
            d = d[p]
        d[path[-1]] = value
    return f


def drop(path):
    def f(d):
        for p in path[:-1]:
            d = d[p]
        del d[path[-1]]
    return f


def m_dup_pc(d):
    pcs(d)[1]["pc_id"] = "PC.01"


def m_dup_ec(d):
    ecs(d)[1]["ec_id"] = 1


def m_cell_9(d):
    rm(d)["rows"][0]["cells"]["EC1"] = 9


def m_row_short(d):
    rm(d)["rows"] = rm(d)["rows"][:2]


def m_col_empty(d):
    rm(d)["rows"][1]["cells"]["EC2"] = 0
    rm(d)["nonzero_cells"] = [c for c in rm(d)["nonzero_cells"] if not (c["pc_id"] == "PC.02" and c["ec_id"] == 2)]


def m_row_empty(d):
    rm(d)["rows"].append({"pc_id": "PC.04", "cells": {f"EC{e}": 0 for e in range(1, 6)}})
    rm(d)["pc_order"].append("PC.04")


def m_dense(d):
    for r in rm(d)["rows"]:
        r["cells"] = {f"EC{e}": 1 for e in range(1, 6)}


def m_unexplained(d):
    rm(d)["nonzero_cells"][0]["rationale"] = ""


def m_dup_pair(d):
    d["roof_correlations"]["pairs"].append(copy.deepcopy(d["roof_correlations"]["pairs"][0]))


def m_pair_order(d):
    p = d["roof_correlations"]["pairs"][0]
    p["i"], p["j"], p["pair_key"] = 4, 1, "EC4_EC1"


def m_second_pair(d):
    d["roof_correlations"]["pairs"].append({"pair_key": "EC2_EC3", "i": 2, "j": 3, "symbol": "+", "integer_value": 1,
                                            "rationale": "Shared work between the two."})


def m_dup_target(d):
    d["target_values"]["rows"][1]["ec_id"] = 1


def m_back_order(d):
    b = cb(d)["back_porch"][0]
    b["a_low"], b["a_high"] = 4, 2


def m_unknown_competitor(d):
    cb(d)["back_porch"][0]["competitor_ratings"]["C.9"] = 3


def m_unrated(d):
    del cb(d)["back_porch"][0]["competitor_ratings"]["C.2"]


def m_nobody_wins(d):
    for b in cb(d)["back_porch"]:
        b["competitor_ratings"] = {"C.1": 1, "C.2": 1}


def m_pc_order_unknown(d):
    rm(d)["pc_order"].append("PC.09")


def m_target_row_less(d):
    d["target_values"]["rows"] = d["target_values"]["rows"][:4]


def m_base_row_less(d):
    cb(d)["basement_competitors"] = cb(d)["basement_competitors"][:4]


def m_derivation_const(d):
    ecs(d)[0]["derivation"] = {"kind": "constant", "constant_name": "lower"}


def m_ec_dup_name(d):
    ecs(d)[0]["name"] = pcs(d)[0]["short_name"]


def m_importance_sum(d):
    ecs(d)[0]["importance"]["total"] = 9.0


def m_no_scenarios(d):
    d["contingencies"] = []


def m_loose_tolerance(d):
    pcs(d)[0]["relative_importance"] = 0.52  # sum 1.02
    d["customer_requirements"]["weights_check"].update(tolerance=0.05, sum=1.02)


def m_dup_cell_record(d):
    rm(d)["nonzero_cells"].append(copy.deepcopy(rm(d)["nonzero_cells"][0]))


def m_refs(d):
    pcs(d)[0]["nfr_refs"] = ["NFR.99"]


MUTATIONS = {
    "HOQ.R001": set_(("_schema",), "module-6.hoq.v2"),
    "HOQ.R002": drop(("_output_path",)),
    "HOQ.R003": drop(("_upstream_refs", "nfrs")),
    "HOQ.R004": set_(("_winning_concept",), ""),
    "HOQ.R005": drop(("produced_by",)),
    "HOQ.R006": drop(("metadata", "last_updated")),
    "HOQ.R007": set_(("roof_correlations",), []),
    "HOQ.R008": set_(("competitor_pain_fulfillment",), [{"pain_id": "X", "pain_weight": 11}]),
    "HOQ.R009": set_(("customer_requirements", "_phase"), "x"),
    "HOQ.R010": lambda d: pcs(d)[0].update(pc_id="PCX"),
    "HOQ.R011": lambda d: pcs(d)[0].update(full_attribute="short"),
    "HOQ.R012": lambda d: pcs(d)[0].update(short_name="x"),
    "HOQ.R013": lambda d: pcs(d)[0].update(relative_importance=1.5),
    "HOQ.R014": lambda d: pcs(d)[0].update(direction_of_change="up"),
    "HOQ.R015": lambda d: pcs(d)[0].update(nfr_refs=["NFR-01"]),
    "HOQ.R016": lambda d: pcs(d)[0].update(derivation_note="short"),
    "HOQ.R017": drop(("customer_requirements", "weights_check")),
    "HOQ.R018": lambda d: pcs(d)[0].update(relative_importance=0.4),
    "HOQ.R019": set_(("customer_requirements", "weights_check", "sum"), 0.9),
    "HOQ.R020": m_dup_pc,
    "HOQ.R021": set_(("engineering_characteristics", "_phase"), "x"),
    "HOQ.R022": lambda d: ecs(d)[0].update(ec_id=0),
    "HOQ.R023": lambda d: ecs(d)[0].update(name="x"),
    "HOQ.R024": lambda d: ecs(d)[0].update(unit=""),
    "HOQ.R025": lambda d: ecs(d)[0].update(direction_of_change="down"),
    "HOQ.R026": lambda d: ecs(d)[0].pop("derivation"),
    "HOQ.R027": m_derivation_const,
    "HOQ.R028": m_dup_ec,
    "HOQ.R029": set_(("relationship_matrix", "_phase"), "x"),
    "HOQ.R030": m_cell_9,
    "HOQ.R031": lambda d: rm(d)["rows"][0].update(cells={"X": 1}),
    "HOQ.R032": set_(("relationship_matrix", "pc_order"), []),
    "HOQ.R033": set_(("relationship_matrix", "sparsity_floor_pct"), 150),
    "HOQ.R034": set_(("relationship_matrix", "flagged_ec_no_pc"), [{"ec_id": 1, "rationale": "short"}]),
    "HOQ.R035": drop(("relationship_matrix", "stats", "sparsity_pct")),
    "HOQ.R036": m_row_short,
    "HOQ.R037": m_col_empty,
    "HOQ.R038": m_row_empty,
    "HOQ.R039": set_(("relationship_matrix", "stats", "total_cells"), 99),
    "HOQ.R040": set_(("relationship_matrix", "stats", "meets_sparsity_threshold"), False),
    "HOQ.R041": set_(("roof_correlations", "_phase"), "x"),
    "HOQ.R042": set_(("roof_correlations", "ec_axis"), [1]),
    "HOQ.R043": lambda d: d["roof_correlations"]["pairs"][0].update(pair_key="bad"),
    "HOQ.R044": lambda d: d["roof_correlations"]["pairs"][0].update(i=0),
    "HOQ.R045": lambda d: d["roof_correlations"]["pairs"][0].update(symbol="?"),
    "HOQ.R046": lambda d: d["roof_correlations"]["pairs"][0].update(integer_value=5),
    "HOQ.R047": lambda d: d["roof_correlations"]["pairs"][0].update(rationale="short"),
    "HOQ.R048": m_pair_order,
    "HOQ.R049": lambda d: d["roof_correlations"]["pairs"][0].update(integer_value=-2),
    "HOQ.R050": drop(("roof_correlations", "stats", "nonzero_pct")),
    "HOQ.R051": lambda d: d["roof_correlations"]["pairs"][0].update(j=9, pair_key="EC1_EC9"),
    "HOQ.R052": m_dup_pair,
    "HOQ.R053": set_(("roof_correlations", "stats", "total_lower_triangle_pairs"), 11),
    "HOQ.R054": set_(("target_values", "rows"), []),
    "HOQ.R055": lambda d: d["target_values"]["rows"][0].pop("target"),
    "HOQ.R056": lambda d: d["target_values"]["rows"][0].update(external_threshold=""),
    "HOQ.R057": lambda d: d["target_values"]["rows"][0].update(technical_difficulty=6),
    "HOQ.R058": lambda d: d["target_values"]["rows"][0].update(estimated_cost=0),
    "HOQ.R059": lambda d: d["target_values"]["rows"][0].pop("constant_ref"),
    "HOQ.R060": lambda d: d["target_values"]["rows"][0].update(derivation_note="x"),
    "HOQ.R061": m_dup_target,
    "HOQ.R062": lambda d: cb(d).update(competitors=cb(d)["competitors"][:1]),
    "HOQ.R063": lambda d: cb(d)["back_porch"][0].update(a_low=0),
    "HOQ.R064": m_back_order,
    "HOQ.R065": lambda d: cb(d)["basement_competitors"][0].pop("competitor_values"),
    "HOQ.R066": set_(("competitive_benchmarks", "back_porch"), []),
    "HOQ.R067": m_unknown_competitor,
    "HOQ.R068": m_pc_order_unknown,
    "HOQ.R069": m_target_row_less,
    "HOQ.R070": m_base_row_less,
    "HOQ.R071": set_(("_schema",), "x"),
    "HOQ.R073": set_(("_upstream_refs", "nfrs"), ""),
    "HOQ.R083": lambda d: pcs(d).append(dict(pcs(d)[0], pc_id="PC.04")),
    "HOQ.R084": lambda d: cb(d)["back_porch"][0]["competitor_ratings"].pop("C.2"),
    "HOQ.R085": m_loose_tolerance,
    "HOQ.R088": lambda d: cb(d)["competitors"][1].update(name="Rival one"),
    "HOQ.R090": drop(("customer_priorities",)),
    "HOQ.R091": set_(("customer_priorities", "PC.LATENCY"), 1),
    "HOQ.R092": set_(("customer_priorities", "PC.SECURITY"), 1),
    "HOQ.R093": set_(("customer_priorities", "PC.COST"), 1),
    "HOQ.R095": set_(("competitive_benchmarks", "weighted_performance_score", "a_target"), None),
    "HOQ.R096": m_unrated,
    "HOQ.R097": m_nobody_wins,
    "HOQ.R098": lambda d: cb(d).update(back_porch=cb(d)["back_porch"][:2]),
    "HOQ.R099": m_ec_dup_name,
    "HOQ.R100": m_dense,
    "HOQ.R101": m_unexplained,
    "HOQ.R102": m_second_pair,
    "HOQ.R103": lambda d: ecs(d)[0].pop("importance"),
    "HOQ.R104": m_importance_sum,
    "HOQ.R106": lambda d: cb(d)["basement_competitors"][0]["competitor_values"].update({"C.1": "0"}),
    "HOQ.R108": drop(("reevaluation",)),
    "HOQ.R111": m_no_scenarios,
    "HOQ.R112": drop(("competitive_benchmarks", "weighted_performance_score", "a_target")),
    "HOQ.R114": m_refs,
}


class CleanCopyTests(Contract):
    def test_clean_copy_exits_0_and_every_rule_passes(self):
        import jsonschema
        cp, up = self.make_copy()
        code, rep, so, se = self.check(cp, up)
        self.assertEqual(code, 0, so + se + json.dumps([r for r in rep["rules"] if r["status"] == "fail"], indent=1)[:3000])
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0})
        jsonschema.validate(rep, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(rep), [])
        self.assertEqual(rep["stage"], "house-of-quality")
        self.assertEqual(rep["copy"]["sha256"], SC.copy_sha256(cp))
        self.assertFalse([r for r in rep["rules"] if r.get("not_run")])

    def test_every_mutation_names_a_real_rule_and_every_rule_has_one(self):
        self.assertEqual(sorted(MUTATIONS), H.all_rules())

    def test_every_rule_fails_when_the_copy_breaks_the_one_way_it_forbids(self):
        for rid, mutate in sorted(MUTATIONS.items()):
            with self.subTest(rule=rid):
                d = clean_hoq()
                mutate(d)
                rep = self.report_of(d)
                self.assertTrue(self.failed(rep, rid), f"{rid} still passes")
                self.assertFalse(self.not_run(rep, rid), f"{rid} did not run")

    def test_a_mutation_does_not_fail_a_rule_it_is_not_about_in_a_simple_case(self):
        d = clean_hoq()
        pcs(d)[0]["short_name"] = "x"
        rep = self.report_of(d)
        failing = {r["rule_id"].replace(".baseline", "") for r in rep["rules"] if r["status"] == "fail"}
        self.assertEqual(failing, {"HOQ.R012", "HOQ.R071"})  # R071 fails when any rule of hoqV1Schema fails

    def test_unknown_keys_are_ignored_everywhere(self):
        d = clean_hoq()
        d["extra"] = 1
        for part in (pcs(d)[0], ecs(d)[0], rm(d), d["roof_correlations"], d["target_values"]["rows"][0],
                     cb(d)["competitors"][0], cb(d)["back_porch"][0], d["customer_requirements"]["weights_check"]):
            part["extra"] = {"anything": [1]}
        self.assertEqual(self.report_of(d)["counts"], {"record_failures": 0, "stage_failures": 0})

    def test_the_report_gives_the_rule_id_as_the_guide_row(self):
        rep = self.report_of()
        for r in rep["rules"]:
            self.assertEqual(r["guide_row"], r["rule_id"].replace(".baseline", ""))

    def test_the_pinned_engine_file_is_named_with_its_commit_and_hash(self):
        src = {s["path"]: s for s in self.report_of()["sources"]}
        engine = src["skills/house-of-quality/references/m6-qfd.json"]
        self.assertEqual(engine["commit"], "cfa37cd7")
        with open(ENGINE, "rb") as f:
            self.assertEqual(engine["sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(engine["sha256"], "2a4abfe3dc125c7d75271b6e629688fd45d9fb144cde7303d302f6d101d81c66")

    def test_every_g1_row_has_a_rule_or_a_reason_and_the_classes_match(self):
        rules, no_rule = set(H.all_rules()), set(H.NO_RULE)
        self.assertEqual(len(H.RULE_CLASS), 119)
        self.assertEqual(rules | no_rule, set(H.RULE_CLASS))
        self.assertFalse(rules & no_rule)
        self.assertEqual((len(rules), len(no_rule)), (95, 24))
        for rid in H.ELEMENT:
            self.assertEqual(H.RULE_CLASS[rid], "record", rid)
        for rid in H.RECORD:
            self.assertEqual(H.RULE_CLASS[rid], "record", rid)
        for rid in H.STAGE_RULES:
            self.assertEqual(H.RULE_CLASS[rid], "stage", rid)
        self.assertEqual(H.RULE_CLASS[H.AGGREGATE], "stage")

    def test_flat_shape_and_not_design_rows_get_no_rule(self):
        flat = [f"HOQ.R{n:03d}" for n in range(75, 83)] + ["HOQ.R089"]
        for rid in flat:
            self.assertEqual(H.NO_RULE[rid], "no rule: flat shape, the module shape rule", rid)
        for rid in ("HOQ.R117", "HOQ.R118", "HOQ.R119"):
            self.assertEqual(H.NO_RULE[rid], "NOT-A-DESIGN-RULE")
        ids = {r["rule_id"].replace(".baseline", "") for r in self.report_of()["rules"]}
        self.assertFalse(ids & set(H.NO_RULE))

    def test_agent_rows_of_the_flat_shape_have_a_rule_only_where_hoq_v1_has_a_field(self):
        for rid in ("HOQ.R083", "HOQ.R084", "HOQ.R085", "HOQ.R088"):
            self.assertIn(rid, H.all_rules())
        for rid in ("HOQ.R074", "HOQ.R086", "HOQ.R087"):
            self.assertTrue(H.NO_RULE[rid].startswith("no rule: hoq.v1 "), rid)

    def test_no_rule_requires_unknown_keys_to_be_rejected(self):
        for r in self.report_of()["rules"]:
            self.assertNotIn("additionalProperties", json.dumps(r))

    def test_the_report_follows_the_canonical_fields_when_flat_fields_say_otherwise(self):
        clean = {r["rule_id"]: (r["status"], r["evidence"]) for r in self.report_of()["rules"]}
        d = clean_hoq()
        d["customerNeeds"], d["engineeringCharacteristics"] = [], []
        for row in pcs(d):
            row.update(needId="X", relativeImportance=9.9, isCoreValue="no", weightedTotal=-5)
        for row in ecs(d):
            row.update(charId="Y", relativeImportance=9.9, weightedTotal=-5)
        for row in rm(d)["rows"]:
            row.update(needId="X", charId="Y")
        flat = {r["rule_id"]: (r["status"], r["evidence"]) for r in self.report_of(d)["rules"]}
        self.assertEqual(flat, clean)

    def test_a_flat_field_does_not_stand_in_for_a_missing_canonical_field(self):
        d = clean_hoq()
        for row in pcs(d):
            row["relativeImportance"] = row.pop("relative_importance")
        rep = self.report_of(d)
        self.assertGreater(rep["counts"]["record_failures"] + rep["counts"]["stage_failures"], 0)
        self.assertTrue(self.failed(rep, "HOQ.R019") or self.failed(rep, "HOQ.R010"), [r["rule_id"] for r in rep["rules"] if r["status"] == "fail"])


class NotRunTests(Contract):
    """A rule that cannot be judged is a failing stage rule marked not_run, with the reason as its one evidence item."""

    def check_not_run(self, mutate, rid, reason, **kw):
        d = clean_hoq()
        mutate(d)
        rep = self.report_of(d, **kw)
        rule = self.rules(rep)[rid if rid + ".baseline" not in self.rules(rep) else rid + ".baseline"]
        self.assertIs(rule.get("not_run"), True, rule)
        self.assertEqual((rule["class"], rule["status"]), ("stage", "fail"))
        self.assertIn(reason, rule["evidence"][0])
        return rep

    def test_the_declared_sum_missing_blocks_r019(self):
        self.check_not_run(lambda d: d["customer_requirements"]["weights_check"].pop("sum"), "HOQ.R019", "weights_check.sum is missing")

    def test_missing_matrix_rows_block_r036(self):
        self.check_not_run(drop(("relationship_matrix", "rows")), "HOQ.R036", "rows or pc_order is missing")

    def test_missing_stats_block_r039_r040_and_r053(self):
        d = clean_hoq()
        del rm(d)["stats"]
        del d["roof_correlations"]["stats"]
        rep = self.report_of(d)
        for rid in ("HOQ.R039", "HOQ.R040", "HOQ.R053"):
            self.assertTrue(self.not_run(rep, rid), rid)

    def test_a_pair_without_the_fields_to_compare_blocks_r049_and_r052(self):
        def strip(d):
            for p in d["roof_correlations"]["pairs"]:
                for k in ("pair_key", "symbol"):
                    del p[k]
        rep = self.check_not_run(strip, "HOQ.R049", "no roof pair holds the fields")
        self.assertTrue(self.not_run(rep, "HOQ.R052"))

    def test_back_porch_rows_without_ratings_block_r064(self):
        def strip(d):
            for b in cb(d)["back_porch"]:
                for k in ("a_low", "a_high", "a_target"):
                    del b[k]
        self.check_not_run(strip, "HOQ.R064", "no back porch row holds the fields")

    def test_no_competitors_block_r067(self):
        self.check_not_run(drop(("competitive_benchmarks", "competitors")), "HOQ.R067", "no competitors list")

    def test_missing_engine_inputs_block_r091_to_r093(self):
        d = clean_hoq()
        del d["engine_inputs"]["flow_class"]
        del d["engine_inputs"]["scale_tier"]
        rep = self.report_of(d)
        self.assertTrue(self.not_run(rep, "HOQ.R091"))
        self.assertTrue(self.not_run(rep, "HOQ.R093"))
        self.assertFalse(self.not_run(rep, "HOQ.R092"))
        self.assertIn("flow_class", self.rules(rep)["HOQ.R091.baseline"]["evidence"][0])

    def test_no_upstream_copy_blocks_r114_and_an_upstream_without_ids_does_too(self):
        rep = self.report_of(with_up=False)
        self.assertTrue(self.not_run(rep, "HOQ.R114"))
        self.assertIn("--upstream decision-network", self.rules(rep)["HOQ.R114"]["evidence"][0])
        rep = self.report_of(up={"m6_handoff": {}})
        self.assertTrue(self.not_run(rep, "HOQ.R114"))

    def test_a_blocked_record_rule_keeps_its_record_entry_as_a_pass(self):
        d = clean_hoq()
        del d["engine_inputs"]
        rec = self.rules(self.report_of(d))["HOQ.R091"]
        self.assertEqual((rec["class"], rec["status"], rec["evidence"]), ("record", "pass", []))
        self.assertNotIn("not_run", rec)

    def test_each_not_run_rule_counts_one_stage_failure(self):
        d = clean_hoq()
        del d["engine_inputs"]
        rep = self.report_of(d)
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 3})

    def test_a_rule_that_ran_and_failed_is_not_marked(self):
        d = clean_hoq()
        pcs(d)[0]["short_name"] = "x"
        rep = self.report_of(d)
        self.assertFalse([r for r in rep["rules"] if r.get("not_run")])


class RecordClassTests(Contract):
    """A bad old row is counted under .baseline. A bad row of the open change refuses the fold."""

    def test_a_bad_old_pc_is_baseline_and_a_bad_pc_of_the_change_is_a_record_failure(self):
        d = clean_hoq()
        pcs(d)[0]["full_attribute"] = "short"
        rep = self.report_of(d, change_records=["PC.02"])
        by = self.rules(rep)
        self.assertEqual((by["HOQ.R011"]["status"], by["HOQ.R011.baseline"]["evidence"]), ("pass", ["PC.01"]))
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 2})  # R011.baseline and R071
        rep = self.report_of(d, change_records=["PC.01"])
        by = self.rules(rep)
        self.assertEqual((by["HOQ.R011"]["class"], by["HOQ.R011"]["evidence"], by["HOQ.R011.baseline"]["evidence"]), ("record", ["PC.01"], []))
        self.assertEqual(rep["counts"], {"record_failures": 1, "stage_failures": 1})  # R011 and R071

    def test_an_ec_is_named_the_way_the_change_names_it(self):
        d = clean_hoq()
        ecs(d)[1].pop("derivation")
        for named in ("EC.2", "2"):
            by = self.rules(self.report_of(d, change_records=[named]))
            self.assertEqual(by["HOQ.R026"]["evidence"], [named], named)
        by = self.rules(self.report_of(d))
        self.assertEqual(by["HOQ.R026.baseline"]["evidence"], ["EC.2"])

    def test_a_matrix_cell_is_named_rel_pc_ec(self):
        d = clean_hoq()
        rm(d)["rows"][0]["cells"]["EC1"] = 9
        by = self.rules(self.report_of(d, change_records=["REL.PC.01.EC.1"]))
        self.assertEqual(by["HOQ.R030"]["evidence"], ["REL.PC.01.EC.1"])

    def test_a_target_is_named_tgt_dn_ec_when_it_has_a_decision_node(self):
        d = clean_hoq()
        row = d["target_values"]["rows"][0]
        row.update(decision_node_id="DN.07", ec_id=1)
        del row["unit"]
        by = self.rules(self.report_of(d, change_records=["TGT.DN.07.EC.1"]))
        self.assertEqual(by["HOQ.R055"]["evidence"], ["TGT.DN.07.EC.1"])

    def test_a_rule_about_the_whole_artifact_stays_a_stage_rule(self):
        d = clean_hoq()
        d["_schema"] = "x"
        rep = self.report_of(d, change_records=["PC.01"])
        self.assertEqual(self.rules(rep)["HOQ.R001"]["class"], "stage")
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertEqual(rep["change_records"], ["PC.01"])

    def test_the_coverage_rules_name_the_column_and_the_row(self):
        d = clean_hoq()
        m_col_empty(d)
        by = self.rules(self.report_of(d))
        self.assertEqual(by["HOQ.R037.baseline"]["evidence"], ["EC.2"])
        d = clean_hoq()
        m_row_empty(d)
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R038.baseline"]["evidence"], ["PC.04"])


class ContainerTests(Contract):
    """A record rule judges the c1v container. When the copy has none, it judges the container merge.py fills."""

    @staticmethod
    def older_shape():
        d = clean_hoq()
        d["performance_criteria"] = [{"pc_id": "PC.18", "name": "Held parcels", "criterion": "Each held parcel is in the queue.",
                                      "nfr_refs": ["NFR-052"], "relative_importance": 0.2, "direction_of_change": "up"}]
        d["engineering_characteristics"] = [{"ec_id": 27, "name": "Lineage coverage", "unit": "fraction",
                                             "direction_of_change": "up"}]
        d["architecture_targets"] = [{"decision_node_id": "DN.19", "ec_id": "EC.28", "proposed_target": 1.0}]
        for k in ("customer_requirements", "target_values"):
            del d[k]
        d["relationship_matrix"]["nonzero_cells"] = [{"pc_id": "PC.18", "ec_id": "EC.29", "value": 9, "basis": "text"}]
        del d["relationship_matrix"]["rows"]
        return d

    def test_the_merge_container_is_judged_with_the_c1v_field_names(self):
        rep = self.report_of(self.older_shape(), change_records=["PC.18", "EC.27"])
        by = self.rules(rep)
        self.assertEqual(by["HOQ.R010"]["status"], "pass")  # pc_id matches PC.N
        self.assertEqual(by["HOQ.R011"]["evidence"], ["PC.18"])  # criterion is not full_attribute
        self.assertEqual(by["HOQ.R014"]["evidence"], ["PC.18"])  # up is not the arrow
        self.assertEqual(by["HOQ.R026"]["evidence"], ["EC.27"])
        self.assertEqual(by["HOQ.R055.baseline"]["evidence"], ["TGT.DN.19.EC.28"])

    def test_a_value_outside_the_scale_in_the_merge_container_fails_the_scale_rule(self):
        rep = self.report_of(self.older_shape(), change_records=["REL.PC.18.EC.29"])
        self.assertEqual(self.rules(rep)["HOQ.R030"]["evidence"], ["REL.PC.18.EC.29"])
        self.assertEqual(self.rules(rep)["HOQ.R101"]["evidence"], ["REL.PC.18.EC.29"])  # basis is not rationale

    def test_a_missing_matrix_rows_container_fails_r031_and_blocks_the_refinements(self):
        rep = self.report_of(self.older_shape())
        self.assertEqual(self.rules(rep)["HOQ.R031.baseline"]["evidence"], ["/relationship_matrix/rows"])
        self.assertTrue(self.not_run(rep, "HOQ.R036"))

    def test_the_wrapper_rules_fail_when_the_copy_holds_a_bare_list(self):
        by = self.rules(self.report_of(self.older_shape()))
        self.assertEqual(by["HOQ.R021"]["evidence"], ["/engineering_characteristics is not an object"])
        self.assertEqual(by["HOQ.R009"]["evidence"], ["/customer_requirements is not an object"])

    def test_a_field_the_design_names_differently_never_passes_a_c1v_rule(self):
        d = clean_hoq()
        pc = pcs(d)[0]
        pc["criterion"] = pc.pop("full_attribute")
        pc["name"] = pc.pop("short_name")
        pc["weight_basis"] = pc.pop("derivation_note")
        by = self.rules(self.report_of(d))
        for rid in ("HOQ.R011", "HOQ.R012", "HOQ.R016"):
            self.assertEqual(by[rid + ".baseline"]["evidence"], ["PC.01"], rid)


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
        rm(d)["sparsity_floor_pct"] = 50  # 6 of 15 cells is 40 percent, so the flag must be False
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
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R102"))  # 1 of 10 is 10 percent
        d["roof_correlations"]["pairs"] = []
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R102"))

    def test_a_nonzero_roof_pair_needs_a_rationale_for_r102(self):
        d = clean_hoq()
        d["roof_correlations"]["pairs"][0]["rationale"] = ""
        self.assertTrue(self.failed(self.report_of(d), "HOQ.R102"))

    def test_the_matrix_is_sparse_means_more_than_half_zero(self):
        d = clean_hoq()
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R100"))  # 9 of 15 are zero
        rm(d)["rows"][0]["cells"].update(EC2=1)  # 8 of 15 are zero, still more than half
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R100"))
        rm(d)["rows"][0]["cells"].update(EC3=1)  # 7 of 15 are zero, below half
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
        self.assertFalse(self.failed(self.report_of(d), "HOQ.R104"))  # 0.1 + 0.2 equals 0.3 within float error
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
        cb(d)["back_porch"] = cb(d)["back_porch"][:2]  # PC.03 has no back porch row
        self.assertEqual(self.rules(self.report_of(d))["HOQ.R084.baseline"]["evidence"], ["C.1", "C.2"])

    def test_the_weight_tolerance_of_r085_is_0_001_whatever_weights_check_declares(self):
        d = clean_hoq()
        m_loose_tolerance(d)
        rep = self.report_of(d)
        self.assertFalse(self.failed(rep, "HOQ.R018"))  # R018 reads the declared 0.05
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
    def rec(rid, kind, body, up=("CR-1", "DN.01")):
        return {"id": rid, "action": "add", "kind": kind, "up": list(up), "body": body}

    def pc(self, rid="PC.04", **body):
        b = {k: v for k, v in clean_hoq()["customer_requirements"]["rows"][0].items() if k != "pc_id"}
        b.update(body)
        return self.rec(rid, "performance_criterion", b)

    def ec(self, rid="EC.6", **body):
        b = {k: v for k, v in clean_hoq()["engineering_characteristics"]["rows"][0].items() if k != "ec_id"}
        b.update(body)
        return self.rec(rid, "engineering_characteristic", b)

    def rel(self, rid="REL.PC.01.EC.2", **body):
        b = {"pc_id": "PC.01", "ec_id": 2, "value": 1, "rationale": "Checks add work on the request path."}
        b.update(body)
        return self.rec(rid, "relationship", b)

    def tgt(self, rid="TGT.DN.07.EC.1", **body):
        b = {**clean_hoq()["target_values"]["rows"][0], "decision_node_id": "DN.07"}
        b.update(body)
        return self.rec(rid, "architecture_target", b)

    def test_good_records_of_every_kind_write_a_delta_and_ignore_extra_fields(self):
        recs = [self.pc(extra="x"), self.ec(), self.ec("7"), self.rel(), self.tgt(),
                self.rec("INT-06", "interpretation", {"interpretation": "free text"}),
                self.rec("EFF.hoq.CR-1", "stage_effect", {"effect": "none"}, up=("CR-1",))]
        code, so, se = self.apply(recs)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)
        self.assertEqual([r["id"] for r in load(self.deltas()[0])["records"]][:2], ["PC.04", "EC.6"])

    def test_a_pc_without_a_c1v_field_is_refused_and_names_the_rule(self):
        rec = self.pc()
        del rec["body"]["full_attribute"]
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("PC.04: HOQ.R011 field full_attribute", so)
        self.assertEqual(self.deltas(), [])

    def test_a_record_that_uses_the_design_names_is_refused(self):
        rec = self.pc()
        rec["body"]["criterion"] = rec["body"].pop("full_attribute")
        rec["body"]["direction_of_change"] = "up"
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("HOQ.R011", so)
        self.assertIn("HOQ.R014", so)

    def test_an_ec_without_a_derivation_or_importance_is_refused(self):
        rec = self.ec()
        del rec["body"]["derivation"]
        del rec["body"]["importance"]
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("EC.6: HOQ.R026", so)
        self.assertIn("EC.6: HOQ.R103", so)

    def test_a_relationship_value_of_9_or_a_missing_rationale_is_refused(self):
        code, so, _ = self.apply([self.rel(value=9)])
        self.assertEqual(code, 1)
        self.assertIn("HOQ.R030", so)
        rec = self.rel()
        del rec["body"]["rationale"]
        code, so, _ = self.apply([rec])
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
        rec = self.ec("2")
        rec["action"] = "revise"
        del rec["body"]["unit"]
        code, so, _ = self.apply([rec])
        self.assertEqual(code, 1)
        self.assertIn("2: HOQ.R024", so)

    def test_an_id_of_no_known_shape_is_refused(self):
        code, so, _ = self.apply([self.pc("X.1")])
        self.assertEqual(code, 1)
        self.assertIn("X.1", so)

    def test_a_record_without_up_links_is_refused(self):
        rec = self.pc()
        rec["up"] = []
        code, so, _ = self.apply([rec])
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
        self.assertEqual(n["Relationship matrix"], 1 + 0)  # the one nonzero_cells record, value 9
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
        import tempfile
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


TARGETS_FILE = os.path.join(HERE, "fixtures", "house-of-quality-merge-targets.json")
STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def fold_fixture():
    """The clean copy plus the two containers of an older design shape that hoq.v1 has no place for, which two live targets write to."""
    d = clean_hoq()
    d["interpretations"] = []
    d["architecture_targets"] = []
    return d


def rec(rid, action, body=None, up=("CR-1",)):
    r = {"id": rid, "action": action, "up": list(up)}
    if body is not None:
        r["body"] = body
    return r


def row_body(row, id_field):
    return {k: v for k, v in row.items() if k != id_field}


class FoldPath(Contract):
    """One well-formed record of each kind passes apply, lands where the rules read it with the proposed targets,
    and the check then shows no record failure and no higher stage count."""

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

    # The change sets. A change that adds one PC carries a back porch row, a cell, the revised weights and the weight sum.

    def pc_add(self, weights=(0.4, 0.24, 0.16, 0.2), drop=()):
        d = fold_fixture()
        pcs_ = pcs(d)
        new = dict(row_body(pcs_[0], "pc_id"), full_attribute="The system shall keep goal 4 within its limit.",
                   short_name="Goal 4 limit", relative_importance=weights[3])
        out = [rec("PC.04", "add", new, ("CR-1", "NFR.01")),
               rec("BP.PC.04", "add", {"a_low": 2, "a_high": 4, "a_target": 3, "competitor_ratings": {"C.1": 5, "C.2": 2},
                                       "rationale": "Customers rate the new goal on the 1 to 5 scale."}, ("CR-1", "PC.04")),
               rec("REL.PC.04.EC.1", "add", {"pc_id": "PC.04", "ec_id": 1, "value": 1, "rationale": "The new goal depends on boundary checks."},
                   ("CR-1", "PC.04"))]
        out += [rec(r["pc_id"], "revise", dict(row_body(r, "pc_id"), relative_importance=w), ("CR-1", "PC.04")) for r, w in zip(pcs_, weights)]
        out.append(rec("WGT.sum", "revise", {"value": sum(weights)}, ("CR-1", "PC.04")))
        return [r for r in out if r["id"] not in drop]

    def ec_add(self, drop=()):
        d = fold_fixture()
        out = [rec("EC.6", "add", dict(row_body(ecs(d)[0], "ec_id"), name="Measure number 6"), ("CR-1", "DN.06")),
               rec("TGT.EC.6", "add", dict(row_body(d["target_values"]["rows"][0], "ec_id"), technical_difficulty=1), ("CR-1", "EC.6")),
               rec("BASE.EC.6", "add", {"competitor_values": {"C.1": "120 ms Est.", "C.2": "N/A"}}, ("CR-1", "EC.6")),
               rec("REL.PC.01.EC.6", "add", {"pc_id": "PC.01", "ec_id": 6, "value": 1, "rationale": "The new measure drives goal 1."}, ("CR-1", "EC.6")),
               rec("ORDER.EC.6", "add", {"why": "The new EC is a column of the matrix."}, ("CR-1", "EC.6")),
               rec("MSTAT.total_cells", "revise", {"value": 18}, ("CR-1", "EC.6")),
               rec("MSTAT.nonzero_cells", "revise", {"value": 7}, ("CR-1", "EC.6")),
               rec("MSTAT.sparsity_pct", "revise", {"value": (1 - 7 / 18) * 100}, ("CR-1", "EC.6"))]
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
        _, _, rep = self.fold(self.pc_add(weights=(0.5, 0.3, 0.2, 0.2)))  # weights sum to 1.2
        self.assertTrue({"HOQ.R018", "HOQ.R085"} <= {r["rule_id"] for r in rep["rules"] if r["status"] == "fail"})
        _, _, rep = self.fold(self.pc_add(drop=("REL.PC.04.EC.1",)))
        self.assertEqual(self.rules(rep)["HOQ.R083"]["evidence"], ["PC.04"])  # a record rule, so the fold is refused

    def test_wgt_sum_matters_only_when_the_weights_sum_to_something_but_1(self):
        weights = (0.4, 0.24, 0.1595, 0.2)  # sum 0.9995, inside the 0.001 of HOQ.R085
        self.assert_folds(self.pc_add(weights=weights))
        _, _, rep = self.fold(self.pc_add(weights=weights, drop=("WGT.sum",)))
        self.assertEqual(self.rules(rep)["HOQ.R019"]["status"], "fail")  # the declared 1.0 is stale
        self.assertEqual(self.rules(rep)["HOQ.R085"]["status"], "pass")

    def test_a_change_that_revises_one_pc_folds(self):
        d = fold_fixture()
        r = pcs(d)[1]
        self.assert_folds([rec("PC.02", "revise", dict(row_body(r, "pc_id"), derivation_note="The note now names the second NFR."), ("CR-1", "NFR.02"))])

    def test_a_change_that_revises_one_ec_folds_under_both_id_forms(self):
        d = fold_fixture()
        body = dict(row_body(ecs(d)[1], "ec_id"), name="Measure number 2, renamed")
        for rid in ("EC.2", "2"):
            landed, _ = self.assert_folds([rec(rid, "revise", body, ("CR-1", "DN.02"))])
            self.assertEqual(landed[rid], ["/engineering_characteristics/rows"])

    def test_a_change_that_revises_one_cell_folds(self):
        self.assert_folds([rec("REL.PC.01.EC.1", "revise", {"pc_id": "PC.01", "ec_id": 1, "value": 1, "rationale": "The check covers less than first thought."})])

    def test_a_cell_added_inside_the_axes_needs_the_stats_records(self):
        cell = rec("REL.PC.02.EC.1", "add", {"pc_id": "PC.02", "ec_id": 1, "value": 1, "rationale": "Reads share the boundary check."})
        stats = [rec("MSTAT.nonzero_cells", "revise", {"value": 7}), rec("MSTAT.sparsity_pct", "revise", {"value": (1 - 7 / 15) * 100})]
        self.assert_folds([cell] + stats)
        _, _, rep = self.fold([cell])
        self.assertEqual(self.rules(rep)["HOQ.R039"]["status"], "fail")

    def test_a_change_that_revises_one_target_folds(self):
        d = fold_fixture()
        self.assert_folds([rec("TGT.EC.2", "revise", dict(row_body(d["target_values"]["rows"][1], "ec_id"), target=25))])

    def test_a_change_that_adds_an_interpretation_folds(self):
        landed, _ = self.assert_folds([rec("INT-06", "add", {"interpretation": "The adopted policy selects business days."})])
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
        self.assertEqual(self.rules(rep)["HOQ.R083"]["evidence"], ["EC.6"])  # a record rule, so the fold is refused
        _, _, rep = self.fold(self.ec_add(drop=("TGT.EC.6",)))
        self.assertIn("EC.6 has no row", self.rules(rep)["HOQ.R069"]["evidence"])
        _, _, rep = self.fold(self.ec_add(drop=("BASE.EC.6",)))
        self.assertIn("EC.6 has no row", self.rules(rep)["HOQ.R070"]["evidence"])

    # The places a rule reads in the matrix rows and on the roof: ROW, RAXIS, ROOF and RSTAT records.

    def pc_in_axes(self, drop=()):
        out = self.pc_add() + [
            rec("ORDER.PC.04", "add", {"why": "The new PC is a row of the matrix."}, ("CR-1", "PC.04")),
            rec("ROW.PC.04", "add", {"cells": {f"EC{e}": 1 if e == 1 else 0 for e in range(1, 6)}}, ("CR-1", "PC.04")),
            rec("MSTAT.total_cells", "revise", {"value": 20}, ("CR-1", "PC.04")),
            rec("MSTAT.nonzero_cells", "revise", {"value": 7}, ("CR-1", "PC.04")),
            rec("MSTAT.sparsity_pct", "revise", {"value": 65}, ("CR-1", "PC.04"))]
        return [r for r in out if r["id"] not in drop]

    def test_the_row_and_roof_targets_land_a_row_an_axis_value_a_pair_and_a_stat(self):
        records = [rec("ROW.PC.04", "add", {"cells": {"EC1": 1}}), rec("RAXIS.EC.6", "add", {"why": "x"}),
                   rec("ROOF.EC2_EC6", "add", {"i": 2, "j": 6}), rec("RSTAT.nonzero_pairs", "revise", {"value": 2})]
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
        base = self.ec_add() + [rec("RAXIS.EC.6", "add", {"why": "x"}, ("CR-1", "EC.6")),
                                rec("RSTAT.total_lower_triangle_pairs", "revise", {"value": 15}, ("CR-1", "EC.6")),
                                rec("RSTAT.nonzero_pairs", "revise", {"value": 2}, ("CR-1", "EC.6")),
                                rec("RSTAT.nonzero_pct", "revise", {"value": 2 / 15 * 100}, ("CR-1", "EC.6")),
                                rec("ROOF.EC2_EC6", "add", {"i": 2, "j": 6, "symbol": "+", "integer_value": 1,
                                                            "rationale": "The new measure shares work with measure 2."}, ("CR-1", "EC.6"))]
        self.assert_folds(base)
        _, _, rep = self.fold([r for r in base if r["id"] not in ("ROOF.EC2_EC6", "RSTAT.nonzero_pairs", "RSTAT.nonzero_pct")])
        self.assertEqual({r["rule_id"] for r in rep["rules"] if r["status"] == "fail"}, {"HOQ.R053", "HOQ.R071", "HOQ.R102"})

    def test_a_cell_revise_with_its_row_leaves_the_row_and_the_record_equal(self):
        d = fold_fixture()
        cells = dict(rm(d)["rows"][0]["cells"], EC1=1)
        records = [rec("REL.PC.01.EC.1", "revise", {"pc_id": "PC.01", "ec_id": 1, "value": 1, "rationale": "The check covers less."}),
                   rec("ROW.PC.01", "revise", {"cells": cells})]
        self.assert_folds(records)
        doc, _, _, _ = self.merged(records)
        self.assertEqual(rm(doc)["rows"][0]["cells"]["EC1"], 1)

    def test_a_row_roof_pair_and_roof_stat_record_is_checked_by_apply_like_by_the_rules(self):
        good = [rec("ROW.PC.04", "add", {"cells": {"EC1": 1, "EC2": 0}}), rec("ROW.PC.01", "retire"),
                rec("RAXIS.EC.6", "add", {"why": "x"}), rec("RAXIS.EC.5", "retire"),
                rec("ROOF.EC2_EC6", "add", {"i": 2, "j": 6, "symbol": "+", "integer_value": 1, "rationale": "Shared work between the two."}),
                rec("RSTAT.nonzero_pct", "revise", {"value": 13.3}), rec("RSTAT.tradeoffs_flagged_for_design_targets", "revise", {"value": ["EC2_EC6"]})]
        self.assertEqual(H.apply(good, None), [])
        out = "\n".join(H.apply([
            rec("ROW.PC.04", "add", {"cells": {"EC1": 9}}), rec("ROW.PC.05", "add", {"cells": {"X": 1}}), rec("ROW.PC.06", "add", {"pc_id": "PC.07", "cells": {}}),
            rec("RAXIS.EC.6", "revise", {"why": "x"}),
            rec("ROOF.EC2_EC6", "add", {"i": 2, "j": 7, "symbol": "+", "integer_value": 1, "rationale": "Shared work between the two."}),
            rec("ROOF.EC6_EC2", "add", {"i": 6, "j": 2, "symbol": "+", "integer_value": 1, "rationale": "Shared work between the two."}),
            rec("ROOF.EC3_EC4", "add", {"i": 3, "j": 4, "symbol": "+", "integer_value": 2, "rationale": "short"}),
            rec("RSTAT.nonzero_pairs", "revise", {"value": -1}), rec("RSTAT.other", "revise", {"value": 1}),
            rec("RSTAT.tradeoffs_flagged_for_design_targets", "revise", {"value": ["bad"]})], None))
        for needle in ("ROW.PC.04: HOQ.R030 cell EC1", "ROW.PC.05: HOQ.R031", "ROW.PC.06: field pc_id is PC.07",
                       "RAXIS.EC.6: the action must be add or retire", "ROOF.EC2_EC6: HOQ.R049", "ROOF.EC6_EC2: HOQ.R048",
                       "ROOF.EC3_EC4: HOQ.R049", "ROOF.EC3_EC4: HOQ.R047", "RSTAT.nonzero_pairs: field value must be an integer of 0 or more",
                       "RSTAT.other: the ID matches none of", "RSTAT.tradeoffs_flagged_for_design_targets: field value must be a list of EC pair keys"):
            self.assertIn(needle, out)

    def test_an_ec_retire_takes_the_number_out_of_ec_order(self):
        doc, _, landed, errors = self.merged([rec("ORDER.EC.5", "retire")])
        self.assertEqual((errors, rm(doc)["ec_order"], landed), ([], [1, 2, 3, 4], {"ORDER.EC.5": ["/relationship_matrix/ec_order"]}))

    def test_order_records_pass_apply_for_add_and_retire_only(self):
        self.assertEqual(H.apply([rec("ORDER.EC.6", "add", {"why": "x"}), rec("ORDER.PC.04", "add", {"why": "x"}),
                                  rec("ORDER.EC.5", "retire"), rec("ORDER.PC.03", "retire")], None), [])
        out = "\n".join(H.apply([rec("ORDER.EC.6", "revise", {"why": "x"}), rec("ORDER.EC.x", "add", {"why": "x"}),
                                 rec("ORDER.PC.x", "add", {"why": "x"}), rec("ORDER.EC.7", "add")], None))
        self.assertIn("ORDER.EC.6: the action must be add or retire", out)
        self.assertIn("ORDER.EC.x: the ID matches none of", out)
        self.assertIn("ORDER.PC.x: the ID matches none of", out)
        self.assertIn("ORDER.EC.7: no body", out)

    def test_a_relationship_record_is_judged_even_when_rows_hold_the_cell(self):
        doc, changed, _, errors = self.merged([rec("REL.PC.01.EC.1", "revise", {"pc_id": "PC.01", "ec_id": 1, "value": 9, "rationale": "A value off the scale."})])
        self.assertEqual(errors, [])
        rep = self.report_of(doc, change_records=changed)
        self.assertEqual(self.rules(rep)["HOQ.R030"]["evidence"], ["REL.PC.01.EC.1"])

    def test_the_new_kinds_are_checked_by_apply_like_by_the_rules(self):
        bad = [rec("BASE.EC.6", "add", {}), rec("BP.PC.04", "add", {"a_low": 4, "a_high": 2, "a_target": 3, "competitor_ratings": {"C.1": 5}, "rationale": "A row that is out of order."}),
               rec("TGT.EC.6", "add", {"unit": "count"}), rec("WGT.sum", "revise", {}), rec("MSTAT.nonzero_cells", "revise", {"value": "7"})]
        out = "\n".join(H.apply(bad, None))
        for needle in ("BASE.EC.6: HOQ.R065", "BP.PC.04: HOQ.R064", "TGT.EC.6: HOQ.R055", "WGT.sum: field value is missing",
                       "MSTAT.nonzero_cells: field value must be an integer of 0 or more"):
            self.assertIn(needle, out)
        self.assertTrue(H.apply([rec("WGT.other", "revise", {"value": 1})], None))
        self.assertTrue(H.apply([rec("BASE.EC.6", "add", {"competitor_values": {"C.1": "x"}}), rec("BP.X", "add", {})], None))

    def test_a_record_in_the_older_shape_is_refused_by_apply(self):
        pc18 = rec("PC.18", "add", {"name": "Held parcels", "nfr_refs": ["NFR-052", "NFR-053"], "raw_importance": 4,
                                    "weight_state": "proposed", "weight_basis": "A missed pickup costs a second delivery.", "direction_of_change": "up",
                                    "criterion": "Each held parcel is in the pickup queue.", "design_calls": ["CR-1.g"]})
        ec27 = rec("EC.27", "add", {"name": "Pickup point coverage", "unit": "fraction", "direction_of_change": "up",
                                    "primary_pc_ids": ["PC.03"], "measurement": "Count the addresses within 1 km of a pickup point.", "technical_difficulty": 2})
        rel = rec("REL.PC.03.EC.27", "add", {"pc_id": "PC.03", "ec_id": "EC.27", "value": 9, "basis": "Lineage is what approval rests on."})
        tgt = rec("TGT.DN.13.EC.27", "add", {"decision_node_id": "DN.13", "ec_id": "EC.27", "proposed_target": 1.0, "target_operator": ">="})
        out = "\n".join(H.apply([pc18, ec27, rel, tgt], None))
        for needle in ("PC.18: HOQ.R011", "PC.18: HOQ.R012", "PC.18: HOQ.R014", "PC.18: HOQ.R015", "PC.18: HOQ.R016", "EC.27: HOQ.R025",
                       "EC.27: HOQ.R026", "EC.27: HOQ.R103", "REL.PC.03.EC.27: HOQ.R030", "REL.PC.03.EC.27: HOQ.R101", "TGT.DN.13.EC.27: HOQ.R055"):
            self.assertIn(needle, out)


if __name__ == "__main__":
    unittest.main()
