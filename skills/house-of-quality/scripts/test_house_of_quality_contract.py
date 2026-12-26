"""Tests for house_of_quality.py in the stage contract form (core rules, not-run, record class, containers).

Run: /usr/local/bin/python3 test_house_of_quality_contract.py
Detailed rule, apply, draw, and fold tests live in test_house_of_quality_details.py.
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


def _clean_hoq_rows():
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
    return pcs, ecs, rows, nonzero, targets, back, base


def clean_hoq():
    """3 PCs, 5 ECs, 2 competitors. Written in hoq.v1 shape, plus the fields the method note and the engine rules read."""
    pcs_, ecs_, rows, nonzero, targets, back, base = _clean_hoq_rows()
    return {
        "_schema": "module-6.hoq.v1", "_output_path": "hoq.v1.json",
        "_upstream_refs": {"nfrs": "nfrs.v2.json", "constants": "constants.v2.json",
                           "decision_network": "decision-network.json", "kb_8_atlas_root": "atlas/"},
        "_winning_concept": "A, the first architecture", "produced_at": "2026-11-15", "produced_by": "test", "system_name": "Parcel shop",
        "metadata": {"project_title": "Parcel shop", "developed_by": "test", "last_updated": "2026-11-15"},
        "customer_requirements": {"_phase": "module-6.phase-1.customer-requirements.v1", "rows": pcs_,
                                  "weights_check": {"sum": sum(r["relative_importance"] for r in pcs_), "passes": True, "tolerance": 0.001}},
        "engineering_characteristics": {"_phase": "module-6.phase-2.engineering-characteristics.v1", "rows": ecs_},
        "relationship_matrix": {
            "_phase": "module-6.phase-3.relationship-matrix.v1", "pc_order": [r["pc_id"] for r in pcs_], "ec_order": [1, 2, 3, 4, 5],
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
    def make_copy(self, d=None, **opts):
        up = opts.get("up")
        change_records = opts.get("change_records", ())
        with_up = opts.get("with_up", True)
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

    def report_of(self, d=None, **opts):
        cp, upc = self.make_copy(d, **opts)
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
    pcs(d)[0]["relative_importance"] = 0.52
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
        self.assertEqual(failing, {"HOQ.R012", "HOQ.R071"})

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

    def check_not_run(self, mutate, expect, **kw):
        rid, reason = expect
        d = clean_hoq()
        mutate(d)
        rep = self.report_of(d, **kw)
        rule = self.rules(rep)[rid if rid + ".baseline" not in self.rules(rep) else rid + ".baseline"]
        self.assertIs(rule.get("not_run"), True, rule)
        self.assertEqual((rule["class"], rule["status"]), ("stage", "fail"))
        self.assertIn(reason, rule["evidence"][0])
        return rep

    def test_the_declared_sum_missing_blocks_r019(self):
        self.check_not_run(lambda d: d["customer_requirements"]["weights_check"].pop("sum"), ("HOQ.R019", "weights_check.sum is missing"))

    def test_missing_matrix_rows_block_r036(self):
        self.check_not_run(drop(("relationship_matrix", "rows")), ("HOQ.R036", "rows or pc_order is missing"))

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
        rep = self.check_not_run(strip, ("HOQ.R049", "no roof pair holds the fields"))
        self.assertTrue(self.not_run(rep, "HOQ.R052"))

    def test_back_porch_rows_without_ratings_block_r064(self):
        def strip(d):
            for b in cb(d)["back_porch"]:
                for k in ("a_low", "a_high", "a_target"):
                    del b[k]
        self.check_not_run(strip, ("HOQ.R064", "no back porch row holds the fields"))

    def test_no_competitors_block_r067(self):
        self.check_not_run(drop(("competitive_benchmarks", "competitors")), ("HOQ.R067", "no competitors list"))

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
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 2})
        rep = self.report_of(d, change_records=["PC.01"])
        by = self.rules(rep)
        self.assertEqual((by["HOQ.R011"]["class"], by["HOQ.R011"]["evidence"], by["HOQ.R011.baseline"]["evidence"]), ("record", ["PC.01"], []))
        self.assertEqual(rep["counts"], {"record_failures": 1, "stage_failures": 1})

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
        self.assertEqual(by["HOQ.R010"]["status"], "pass")
        self.assertEqual(by["HOQ.R011"]["evidence"], ["PC.18"])
        self.assertEqual(by["HOQ.R014"]["evidence"], ["PC.18"])
        self.assertEqual(by["HOQ.R026"]["evidence"], ["EC.27"])
        self.assertEqual(by["HOQ.R055.baseline"]["evidence"], ["TGT.DN.19.EC.28"])

    def test_a_value_outside_the_scale_in_the_merge_container_fails_the_scale_rule(self):
        rep = self.report_of(self.older_shape(), change_records=["REL.PC.18.EC.29"])
        self.assertEqual(self.rules(rep)["HOQ.R030"]["evidence"], ["REL.PC.18.EC.29"])
        self.assertEqual(self.rules(rep)["HOQ.R101"]["evidence"], ["REL.PC.18.EC.29"])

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


if __name__ == "__main__":
    unittest.main()
