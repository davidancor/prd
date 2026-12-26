"""A small clean decision network in c1v shape, for the tests. Every rule of decision_network.py passes on it.

It holds twelve decisions, one for each engine decision of m4-decision-network.json, a chain of eleven dependency edges, the six phase
documents under /phases and the five standalone documents. `good_world()` returns file name -> JSON document, the data files of a copy.
"""
import copy
import functools
import json
import pathlib
import types

HERE = pathlib.Path(__file__).resolve().parent


@functools.lru_cache(maxsize=1)
def _engine():
    return json.loads((HERE.parent / "references" / "m4-decision-network.json").read_text(encoding="utf-8"))
MAIN = "decision-network-20261115T000000Z.json"
FILES = types.MappingProxyType({
    "dsm13": "decision-dsm-20261115T000000Z.json",
    "vec16": "architecture-vectors-20261115T000000Z.json",
    "mine": "frontier-mining-20261115T000000Z.json",
    "trade": "tradespace-20261115T000000Z.json",
    "opt": "optimization-patterns-20261115T000000Z.json",
})
UTILITY_FORMULA = "U(a) = Σ w_c · score(a,c)"
N = 12


def deriv():
    return {"formula": "x = w * s", "inputs": {"w": 0.6, "s": 0.8}, "kb_source": "inline", "result_shape": "scalar"}


def envelope(slug, num=4):
    return {"_schema": f"module-4.{slug}.v1", "_output_path": f"plans/{slug}.json", "_phase_status": "in_progress",
            "metadata": {"phase_number": num, "phase_slug": slug, "phase_name": slug, "schema_version": "1.0.0", "project_id": 1,
                         "project_name": "Parcel shop", "author": "test", "generated_at": "2026-11-15T00:00:00Z", "generator": "test"}}


def score(alt, crit, spec):
    norm, source, sample_n = spec
    prior = {"source": source, "ref": "ref-1", "provisional": sample_n is None or sample_n < 10}
    if sample_n is not None:
        prior["sample_size"] = sample_n
    if source == "inferred":
        prior["rationale"] = "A design judgment, no measured sample."
    return {"alternative_id": alt, "criterion_id": crit, "raw_value": norm * 10, "normalized_value": norm,
            "empirical_priors": prior, "math_derivation": deriv()}


def decision(i):
    eng_decisions = _engine()["decisions"]
    eng = eng_decisions[(i - 1) % len(eng_decisions)]
    did = f"DN.{i:02d}"
    alts = [{"id": a, "alternative_id": a, "name": f"Option {a}", "label": f"Option {a}", "description": f"Option {a} of decision {i}."}
            for a in ("A", "B")]
    scores = [score("A", "PC-01", (0.8, "inferred", None)), score("A", "PC-02", (0.5, "nfr", 12)),
              score("B", "PC-01", (0.4, "nfr", 12)), score("B", "PC-02", (0.9, "nfr", 12))]
    return {"id": did, "decision_id": did, "short_id": f"D{i:02d}", "name": f"Decision {i}", "title": f"Decision number {i}",
            "question": f"Which option for decision {i}?",
            "target_field": eng["target_field"] if i <= len(eng_decisions) else f"decision_network[D-{i:02d}].chosen_alternative",
            "variable_type": "categorical", "simon_phase": "choice", "programmed": False, "alternatives": alts,
            "criteria": [{"criterion_id": "PC-01", "weight": 0.6, "direction": "maximize"},
                         {"criterion_id": "PC-02", "weight": 0.4, "direction": "minimize"}],
            "scores": scores, "dependency_edges": [f"DN.{i + 1:02d}"] if i < N else [],
            "utility_vector": {"formula": UTILITY_FORMULA, "values": [{"alternative_id": "A", "utility": 0.68}, {"alternative_id": "B", "utility": 0.6}],
                               "math_derivation": deriv()},
            "provenance": {"atlas_peer_slugs": ["peer-one"], "fact_match_axes": ["data_shape"]},
            "inputs": copy.deepcopy(eng["inputs"]), "function": copy.deepcopy(eng["function"]),
            "confidence_modifiers": copy.deepcopy(eng["confidence_modifiers"]), "auto_fill_threshold": eng["auto_fill_threshold"]}


def mean_effect(archs_list, decision_id, metric_id):
    """The sensitivity of one decision to one metric."""
    pts = [(a["decision_selections"][decision_id], a["metric_values"][metric_id]) for a in archs_list]
    total = 0.0
    for k in {k for k, _ in pts}:
        inside, outside = [v for kk, v in pts if kk == k], [v for kk, v in pts if kk != k]
        if outside:
            total += abs(sum(inside) / len(inside) - sum(outside) / len(outside))
    return total


def audit_row(decision_id, k):
    return {"row_id": f"{decision_id}.{k}", "decision_node_id": decision_id, "model_version": "m1", "kb_chunk_ids": ["k1"],
            "engine_rule_id": "rule-1", "timestamp": "2026-11-15T00:00:00Z", "hash_chain_prev": "GENESIS", "hash_self": "abc", "provisional": False}


def _constraints():
    return [
        {"id": "C01", "constraint_id": "C01", "kind": "logical", "scope": ["DN.01", "DN.02"], "forbidden_combination": ["a=b"]},
        {"id": "C02", "constraint_id": "C02", "kind": "reasonableness", "scope": ["DN.03"], "penalty": 0.1, "rationale": "Costs more."},
        {"id": "C03", "constraint_id": "C03", "kind": "metric_coupling", "scope": ["DN.04", "DN.05"], "coupled_metric": "M1", "equation_ref": "eq-1"},
    ]


def _metrics():
    return [
        {"metric_id": "M1", "name": "Latency", "unit": "ms", "computation_kind": "additive", "higher_is_better": False},
        {"metric_id": "M2", "name": "Uptime", "unit": "percent", "computation_kind": "equation", "equation_ref": deriv(), "higher_is_better": True},
        {"metric_id": "M3", "name": "Cost", "unit": "usd", "computation_kind": "lookup", "lookup_table_ref": "cost-table", "higher_is_better": False},
    ]


def _phase_16_doc():
    return {**envelope("phase-16-pareto-frontier", 16), "architecture_vectors": [
        {"id": "AV.01", "choices": [{"decision_node_id": "DN.01", "alternative_id": "A"}],
         "criterion_scores": [{"criterion_id": "PC-01", "value": 0.8}, {"criterion_id": "PC-02", "value": 0.7}], "utility_total": 0.76, "on_frontier": True},
        {"id": "AV.02", "choices": [{"decision_node_id": "DN.01", "alternative_id": "B"}],
         "criterion_scores": [{"criterion_id": "PC-01", "value": 0.6}, {"criterion_id": "PC-02", "value": 0.9}], "utility_total": 0.72, "on_frontier": True},
        {"id": "AV.03", "choices": [{"decision_node_id": "DN.01", "alternative_id": "C"}],
         "criterion_scores": [{"criterion_id": "PC-01", "value": 0.5}, {"criterion_id": "PC-02", "value": 0.6}], "utility_total": 0.54, "on_frontier": False}],
        "dominance_edges": [{"dominator": "AV.01", "dominated": "AV.03"}, {"dominator": "AV.02", "dominated": "AV.03"}],
        "frontier_ids": ["AV.01", "AV.02"], "dominance_math": {**deriv(), "result_shape": "graph",
        "result_graph": {"nodes": ["AV.01", "AV.03"], "edges": [{"from": "AV.01", "to": "AV.03", "kind": "dominates"}]}}}


def _phase_17b_doc():
    return {**envelope("phase-17b-sensitivity-analysis", 17), "entries": [
        {"decision_node_id": "DN.01", "variance": 0.4, "rank": 1, "perturbation_band_pct": 10, "seed": 7, "math_derivation": deriv()},
        {"decision_node_id": "DN.02", "variance": 0.2, "rank": 2, "perturbation_band_pct": 10, "seed": 7, "math_derivation": deriv()}],
        "method": "weight_perturbation_variance", "reproducibility_hash": "abcdef0123456789"}


def _phase_19_doc():
    return {**envelope("phase-19-empirical-prior-binding", 18), "bindings": [
        {"decision_node_id": "DN.01", "alternative_id": "A", "criterion_id": "PC-01",
         "bound_to": {"source": "inferred", "rationale": "A design judgment."}, "provisional": True, "hash_chain_prev": "GENESIS"},
        {"decision_node_id": "DN.01", "alternative_id": "A", "criterion_id": "PC-02",
         "bound_to": {"source": "nfr", "nfr_id": "NFR.01"}, "provisional": False, "hash_chain_prev": "0123456789abcdef"}],
        "kb_8_entries_consulted": ["atlas/entry-1"]}


def _phase_1113_doc():
    return {**envelope("phases-11-13-vector-scores", 13), "rows": [{
        "criterion_id": "PC-01",
        "values": [{"alternative_id": "A", "normalized": 0.8}, {"alternative_id": "B", "normalized": 0.4}], "weight": 0.6,
        "weighted_values": [{"alternative_id": "A", "weighted": 0.48}, {"alternative_id": "B", "weighted": 0.24}], "math_derivation": deriv()}],
        "total_utility": [{"alternative_id": "A", "utility": 0.68}, {"alternative_id": "B", "utility": 0.6}]}


def _phases_map(ids, decisions, edges):
    return {
        "phase_14_decision_nodes": {**envelope("phase-14-decision-nodes", 14), "decision_nodes": [{**d} for d in decisions]},
        "phase_15_decision_dependencies": {**envelope("phase-15-decision-dependencies", 15), "nodes": ids,
                                           "edges": [{"from": e["from"], "to": e["to"], "relation": "precedes"} for e in edges]},
        "phase_16_pareto_frontier": _phase_16_doc(),
        "phase_17b_sensitivity": _phase_17b_doc(),
        "phase_19_empirical_prior_binding": _phase_19_doc(),
        "phases_11_13_vector_scores": _phase_1113_doc(),
    }


def _payload(decisions):
    return {
        "decision_node_assignments": {d["target_field"]: {"value": "A", "confidence": 0.9, "status": "auto_filled",
                                                          "matched_rule_id": "rule-1", "grounding": {"k": 1}} for d in decisions},
        "scale_tier": "low", "atlas_or_ladder_priors": [],
        "methodology_citations": [{"kbSource": "notes", "module": "m4", "phase": "p1", "section": None,
                                   "content": "text", "chunkIndex": 0, "similarity": 0.8}],
    }


def main_doc():
    ids = [f"DN.{i:02d}" for i in range(1, N + 1)]
    decisions = [decision(i) for i in range(1, N + 1)]
    edges = [{"id": f"EDGE-{i}", "from": f"DN.{i:02d}", "to": f"DN.{i + 1:02d}", "relation": "precedes",
              "relation_kind": "precedes", "weight": 0.5, "rationale": "Decision order."} for i in range(1, N)]
    cells = {r: {c: {"connection_kind": "none", "constraint_ids": []} for c in ids} for r in ids}
    cells["DN.01"]["DN.02"] = {"connection_kind": "logical", "constraint_ids": ["C01"]}
    return {**envelope("decision-network-foundations"), "produced_at": "2026-11-15T00:00:00Z", "produced_by": "test", "system_name": "Parcel shop",
            "_upstream_refs": {k: f"plans/{k}.json" for k in ("ffbd", "n2_matrix", "fmea_early", "nfrs", "constants", "kb_8_atlas")},
            "decisions": decisions, "dependency_edges": edges, "constraints": _constraints(), "metrics": _metrics(),
            "decision_dsm": {"rows": ids, "cells": cells, "partitioned_blocks": [{"block_id": "B1", "decisions": ["DN.01", "DN.02"], "decide_simultaneously": True}]},
            "decision_network": {"nodes": [{"node_id": "N1", "node_kind": "decision", "decision_id": "DN.01"}, {"node_id": "N2", "node_kind": "leaf"}],
                                 "edges": [{"edge_id": "NE1", "from_node": "N1", "to_node": "N2", "condition": "always"}], "topology_kind": "dag"},
            "dss_task_coverage": {t: {"covered": True, "artifact_refs": ["a1"]} for t in ("representing", "structuring", "simulating", "viewing")},
            "method_refs": [{"phase": "phase-14", "artifact": "DN.01", "relationship": "sourced_from", "note": "n"}],
            "decision_audit": [audit_row(d["id"], k) for d in decisions for k in range(len(d["scores"]))],
            "selected_architecture_id": "A", "scale_tier": "low",
            "requirement_allocations": [{"id": "FR-0001", "functions": ["F.1"]}, {"id": "FR-0002", "functions": ["F.2"]}],
            "payload": _payload(decisions), "phases": _phases_map(ids, decisions, edges)}


def archs():
    def sel(a, b):
        return {"DN.01": a, "DN.02": b}

    rows = [("ARCH-1", sel("A", "A"), 10, 99.9), ("ARCH-2", sel("A", "B"), 14, 99.5), ("ARCH-3", sel("B", "A"), 20, 99.0),
            ("ARCH-4", sel("B", "B"), 24, 98.0), ("ARCH-5", sel("A", "A"), 12, 99.7)]
    return [{"architecture_id": a, "decision_selections": s, "metric_values": {"M1": m1, "M2": m2}, "feasible": True, "pareto_rank": i,
             "dominance": "non_dominated", "violates_logical_constraint": False} for i, (a, s, m1, m2) in enumerate(rows)]


def trade_doc():
    a = archs()
    return {**envelope("tradespace-pareto-sensitivity"), "_schema": "module-4.tradespace-pareto-sensitivity.v1", "architectures": a,
            "pareto_analysis": {"visible_metric_ids": ["M1", "M2"], "non_dominated_architecture_ids": [x["architecture_id"] for x in a],
                                "dominated_count": 0, "feasible_count": 5, "utopia_point": {"M1": 10, "M2": 99.9}},
            "fuzzy_pareto": {"strategy": "rank_cutoff", "rank_cutoff": 3, "additional_architecture_ids": []},
            "frontier_mining": [{"decision_id": "DN.01", "classification": "driver", "rationale": "It splits the frontier."}],
            "tradespace_structure": {"clusters": [{"cluster_id": "K1", "architecture_ids": ["ARCH-1"], "centroid_metric_values": {"M1": 10}}],
                                     "strata": [{"stratum_id": "S1", "dimension": "M1", "architecture_ids": ["ARCH-1"]}],
                                     "holes": [{"hole_id": "H1", "metric_region": {"M1": [30, 40]}, "rationale": "No design there."}]},
            "sensitivity_analysis": {
                "scenarios": [{"scenario_id": f"SC{i}", "label": f"Scenario {i}", "sampling": "lhs", "sample_count": 10, "description": "d"} for i in (1, 2, 3)],
                "per_decision_sensitivity": [{"decision_id": "DN.01", "metric_id": "M1", "main_effect": mean_effect(a, "DN.01", "M1"),
                                              "region": "high", "derivation": {"formula": "f", "kb_source": "inline"}}],
                "robustness_score": 0.9},
            "decision_organization": [],
            "refactor_suggestions": [{"suggestion_id": "RF1", "target_decision_ids": ["DN.01"], "rationale": "r", "expected_impact": "i"}]}


def opt_doc():
    return {**envelope("optimization-patterns"), "_schema": "module-4.optimization-patterns.v1",
            "architect_task_assignments": [{"task": "frame_problem", "completed": True}],
            "sub_problems": [{"sub_problem_id": "SP1", "pattern": "down_selecting", "decision_ids": ["DN.01"],
                              "element_interactions": [{"from_element_id": "e1", "to_element_id": "e2", "kind": "synergy", "weight": 1}],
                              "architecture_style": "modular"},
                             {"sub_problem_id": "SP2", "pattern": "assigning", "decision_ids": ["DN.02"], "element_interactions": [],
                              "architecture_style": "platform"}],
            "composition": {"operator": "sequential", "sub_problem_ids": ["SP1", "SP2"]},
            "value_function": {"kind": "weighted_sum", "weights": {"M1": 0.5, "M2": 0.5}, "metrics": ["M1", "M2"]},
            "constraint_hardness": {"hard_constraint_ids": ["C01"], "soft_constraint_ids": ["C02"], "penalty_scalar": 1},
            "solver": {"kind": "exhaustive", "parameters": {}}, "non_dominated_architecture_ids": ["ARCH-1"]}


def good_world():
    """File name -> JSON document, the data files of a clean copy."""
    ids = [f"DN.{i:02d}" for i in range(1, N + 1)]
    return {MAIN: main_doc(),
            FILES["dsm13"]: {**envelope("decision-dsm", 13), "schema_version": "decision_dsm.v1", "nodes": ids,
                             "cells": [{"from": ids[i], "to": ids[i + 1], "weight": 0.5, "relation_kind": "precedes"} for i in range(N - 1)]},
            FILES["vec16"]: {**envelope("architecture-vectors", 16), "schema_version": "architecture_vectors.v1", "vectors": [
                {"alternative_id": a, "alternative_name": f"Architecture {a}", "cost_estimate_usd_monthly": 100.0 * (i + 1),
                 "criterion_scores": [{"criterion_id": "PC-01", "normalized_value": 0.5, "direction": "maximize"},
                                      {"criterion_id": "PC-02", "normalized_value": 0.5, "direction": "minimize"}]} for i, a in enumerate("ABC")]},
            FILES["mine"]: {**envelope("frontier-mining", 16), "schema_version": "frontier_mining.v1", "rows": [
                {"alternative_id": "A", "dominated_by": [], "on_frontier": True},
                {"alternative_id": "B", "dominated_by": ["A"], "on_frontier": False, "pruning_reason": "Worse than A on both criteria."},
                {"alternative_id": "C", "dominated_by": [], "on_frontier": True}]},
            FILES["trade"]: trade_doc(), FILES["opt"]: opt_doc()}
