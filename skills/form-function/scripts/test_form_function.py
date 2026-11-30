"""Tests for form_function.py. Run: /usr/local/bin/python3 test_form_function.py

One small clean fixture, written in c1v shape. Every rule passes on it. For each rule, one mutation breaks the fixture in the one way
the rule forbids and the test asserts that this rule fails and did not merely fail to run. The tests read no file outside this repository.
"""
import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "form_function.py")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, HERE)
import stage_contract as SC  # noqa: E402
import form_function as F  # noqa: E402


NO_RULE = {  # G-1 rows that have no rule, with the reason in references/checks.md
    "FF.R004", "FF.R063", "FF.R167", "FF.R168", "FF.R182", "FF.R184", "FF.R187", "FF.R189", "FF.R191", "FF.R193", "FF.R195", "FF.R196", "FF.R202", "FF.R203", "FF.R205",
    "FF.R206", "FF.R207", "FF.R210", "FF.R212", "FF.R213", *(f"FF.R{n}" for n in range(214, 239)),
}
NOT_DESIGN = {f"FF.R{n}" for n in range(239, 250)}


def tag(key, **fields):
    meta = {"phase_number": 5, "phase_slug": "phase-5-x", "phase_name": "X", "schema_version": "v1", "project_id": 1, "project_name": "Parcel shop",
            "author": "test", "generated_at": "2026-11-15", "generator": "test"}
    return {"_schema": F.TAGS[key], "_output_path": "/x.json", "_phase_status": "complete", "metadata": meta,
            "glossary_refs": [{"phase": "p", "artifact": "a", "relationship": "sourced_from"}], **fields}


def cq(s, k):
    c = {"source": "Stevens1974", "locator": "ch 3", "formula_ref": "F11"}
    return {"specificity": s, "coupling": k, "Q": s * (1 - k),
            "math_derivation_v2": {"formula": "Q = specificity * (1 - coupling)", "citations": [c, {**c, "source": "Bass2021"}], "engine": "NFREngineInterpreter"}}


def derivation(shape=(1, 1), **extra):
    return {"formula": "x", "kb_source": "inline", "inputs": {}, "result_kind": "matrix", "result_matrix": [["1"] * shape[1] for _ in range(shape[0])],
            "result_shape": list(shape), "result_is_square": shape[0] == shape[1], "units": "cells", "computed_value": 1, "base_confidence": 0.9,
            "confidence_modifiers": [], **extra}


def decision(did, target, rule, value, base, final, status="ready", mods=(), **extra):
    return {"decision_id": did, "target_field": target, "status": status, "value": value, "base_confidence": base, "final_confidence": final,
            "matched_rule_id": rule, "modifiers_applied": list(mods), "missing_inputs": [], "math_trace": "", "computed_options": [],
            "nfr_engine_contract_version": "v1", **extra}


def fixture():
    """Every document of a clean copy, by a short key. The keys M, A, T1 to T5, E and TPL go into the copy. FFBD, FMEA and REQ are upstream."""
    ffbd = {"functions": [{"id": i, "name": n, "uncertainty": u} for i, n, u in (
        ("F.1", "Store the orders", "green"), ("F.2", "Run the shipping step", "green"), ("F.3", "Summarize the results", "green"),
        ("F.1.1", "Take an order", "green"), ("F.1.2", "Check the stock", "yellow"), ("F.2.1", "Pack the parcel", "green"), ("F.3.1", "Write the summary", "green"))]}
    fns = [(f["id"], f["name"], f["uncertainty"]) for f in ffbd["functions"]]
    forms = [("FR.01", "Order service", "service", ["F.1", "F.1.1", "F.2", "F.2.1"]), ("FR.02", "Order database", "store", ["F.1.2"]),
             ("FR.03", "Shipping screen", "ui", ["F.2.1"]), ("FR.04", "Mail relay", "service", ["F.1.2"]), ("FR.05", "Model gateway", "service", ["F.3", "F.3.1"])]
    cells = [("F.1", "FR.01", "primary"), ("F.2", "FR.01", "primary"), ("F.3", "FR.05", "primary"), ("F.1.1", "FR.01", "primary"),
             ("F.1.2", "FR.02", "primary"), ("F.1.2", "FR.04", "fallback"), ("F.2.1", "FR.03", "primary"), ("F.2.1", "FR.01", "secondary"),
             ("F.3.1", "FR.05", "primary")]
    alt = lambda f, why="Cheaper to run and already in use": {"form_id": f, "dominance_rationale": why}
    M = {"_schema": F.MAP_TAG, "_output_path": "/map.json", "_upstream_refs": {"ffbd": "/f", "fmea_early": "/m", "nfrs": "/n"},
         "produced_at": "20261115T000000Z", "produced_by": "test", "system_name": "Parcel shop",
         "phase_1_form_inventory": {"phase": 1, "forms": [dict(id=i, name=n, kind=k, description=f"The {n}.", realizes_functions=r,
                                                               **({"redundancy_source_fm": "FM.001"} if i == "FR.04" else {})) for i, n, k, r in forms]},
         "phase_2_function_inventory": {"phase": 2, "functions": [{"id": i, "name": n, "uncertainty": u, "source_uc": "1"} for i, n, u in fns]},
         "phase_3_concept_mapping_matrix": {"phase": 3, "cells": [{"function_id": f, "form_id": r, "relation": rel} for f, r, rel in cells]},
         "phase_4_concept_quality_scoring": {"phase": 4, "scored_cells": [{"function_id": f, "form_id": r, "concept_quality": cq(0.5, 0.2)} for f, r, _ in cells]},
         "phase_5_operand_process_catalog": {"phase": 5, "entries": [{"function_id": i, "operand": "Order", "process": "take"} for i, _, _ in fns]},
         "phase_6_concept_alternatives": {"phase": 6, "decompositions": [{"function_id": "F.1.2", "alternatives": [alt("FR.02"), alt("FR.04")]},
                                                                           {"function_id": "F.2.1", "alternatives": [alt("FR.03"), alt("FR.01")]}]},
         "decision_audit": [{"decision_id": f"M5-D0{i}", "phase": p, "subject": "s", "rationale": "r", "kb_chunk_ids": ["chunk-1"] if p == 4 else []}
                            for i, p in ((1, 1), (2, 3), (3, 4), (4, 6))]}
    A = {"forms": [{"id": i, "name": n, "kind": k, "class": "call", "parts": [], "flow_refs": []} for i, n, k, _ in forms],
         "requirements": [{"id": "FR-0001", "kind": "functional", "statement": "s", "functions": ["F.1.1"], "primary_form": "FR.01"},
                          {"id": "FR-0002", "kind": "functional", "statement": "s", "functions": ["F.2.1"], "primary_form": "FR.03"},
                          {"id": "NFR.01", "kind": "nonfunctional", "statement": "s", "functions": ["F.1.1"], "primary_form": None, "candidate_forms": ["FR.01"]}],
         "cell_basis": [{"function_id": f, "form_id": r, "relation": rel, "basis": "b"} for f, r, rel in cells],
         "collaborating_paths": [{"function": "F.1.1", "form": "FR.01", "relationship": "collaborator", "rationale": "old rationale"}]}
    REQ = {"functional_requirements": [{"id": "FR-0001"}, {"id": "FR-0002"}], "nonfunctional_requirements": [{"id": "NFR.01"}]}
    FMEA = {"rows": [{"id": "FM.001", "candidate_mitigation": "Add a fallback mail provider"}, {"id": "FM.002", "candidate_mitigation": "Retry the call"}]}

    ent = lambda oid, name, level, parent, phys, dec, rels=(): {"object_id": oid, "name": name, "decomposition_level": level, "parent_entity_id": parent,
                                                                  "attributes": {"size": {"states": ["small"], "category": "physical"}},
                                                                  "formal_relationships": list(rels), "is_physical": phys, "decomposability": dec}
    rel = lambda t: {"target_entity_id": t, "kind": "connection", "label": "sends orders", "is_physical": False}
    T1 = tag("T1", form_entities=[
        ent("FORM.0", "Order system", 0, None, True, "discrete"),
        ent("FORM.1", "Order service", 1, "FORM.0", False, "integral", [rel("FORM.2"), rel("FORM.3")]),
        ent("FORM.2", "Order database", 1, "FORM.0", False, "discrete"),
        ent("FORM.3", "Shipping screen", 1, "FORM.0", False, "discrete", [rel("FORM.4")]),
        ent("FORM.4", "Mail relay", 1, "FORM.0", False, "discrete"),
        ent("FORM.1.1", "Order handler", 2, "FORM.1", False, "discrete", [rel("FORM.2")])],
        interfaces=[{"interface_id": "IFC.1", "boundary_side_entity_id": "FORM.4", "external_entity_id": "EXT.1", "formal_relationship_ref": "r1", "description": "d"}],
        accompanying_systems=[{"entity_id": "EXT.1", "name": "Carrier", "role": "Delivers the parcel"}],
        use_context_entities=[{"entity_id": "CTX.1", "name": "Warehouse", "establishes": "place"}])
    pfn = {k: "x" for k in ("operand", "value_related_attribute", "value_related_state", "process", "instrument_form_ref", "boundary_interface_ref", "replacement_test_answer")}
    pfn.update(operand="Parcel", instrument_form_ref="FORM.1", boundary_interface_ref="IFC.1")
    prs = ["PR.1", "PR.2", "PR.3", "PR.4"]
    T2 = tag("T2", primary_external_function=pfn, secondary_external_functions=[],
             internal_functions=[{"function_id": p, "process": "do", "operand": "Order", "instrument_form_ref": "FORM.1", "blueprint_ref": "none"} for p in prs],
             functional_interactions=[{"interaction_id": "INT.1", "from_process_id": "PR.1", "to_process_id": "PR.2", "shared_operand": "Order",
                                       "relationship": "create", "interaction_kind": "data"},
                                      {"interaction_id": "INT.2", "from_process_id": "PR.1", "to_process_id": "PR.3", "shared_operand": "Order",
                                       "relationship": "affect", "interaction_kind": "control"}],
             po_array=[{"process_id": "PR.1", "cells": {"Order": "c'", "Parcel": "none"}}, {"process_id": "PR.2", "cells": {"Order": "a", "Parcel": "c'"}},
                       {"process_id": "PR.3", "cells": {"Order": "I", "Parcel": "none"}}, {"process_id": "PR.4", "cells": {"Order": "none", "Parcel": "a"}}],
             po_array_derivation=derivation((4, 2)),
             value_pathway=[{"step_index": 0, "process_id": "PR.1", "operand_id": "Order", "relationship": "create"},
                            {"step_index": 1, "process_id": "PR.2", "operand_id": "Parcel", "relationship": "create"}])
    forms_for = {"PR.1": "FORM.1", "PR.2": "FORM.2", "PR.3": "FORM.3", "PR.4": "FORM.4"}
    dsm = {k: {} for k in F.BLOCK_KINDS}
    dsm["pp"], dsm["oo"], dsm["ff"] = {"P1": {"P2": "1"}}, {"O1": {"O2": "1"}}, {"F1": {"F2": "1"}}
    T3 = tag("T3", form_function_maps=[{"map_id": f"MAP.{p}", "process_id": p, "instrument_form_ids": [forms_for[p]], "operand_id": "Order",
                                         "mapping_cardinality": "one_to_one_same_operand", "pattern_statement": "q", "structure_exception": "none"} for p in prs],
             architecture_layers={"value_operands": ["Order"], "value_processes": ["PR.1"], "value_instruments": ["FORM.1"],
                                  "supporting_processes": [["PR.3"]], "supporting_instruments": [["FORM.3"]]},
             non_idealities=[{"kind": "moving", "description": "d", "added_operand_ids": [], "added_process_ids": [], "added_form_ids": []}],
             interfaces=[{"interface_id": "IFC.1", "passing_operand_id": "Parcel", "passing_process_id": "PR.4", "self_instrument_id": "FORM.4",
                          "context_instrument_id": "EXT.1", "interface_kind": "compatible"}],
             operational_behavior={"operator": {"kind": "active", "role_description": "Clerk"}, "sequence": ["PR.1", "PR.2"], "parallel_threads": [],
                                   "clock_time_critical": False, "timing_constraints": []},
             full_dsm=dsm,
             full_dsm_block_derivations=[{"block_kind": k, "derivation": derivation(formula=F.DSM_FORMULA, kb_source="inline",
                                                                                    kb_section="block matrix", validation_needed=True)}
                                         for k in F.BLOCK_KINDS],
             dsm_projection_chain_derivation={"formula": "chain of pp po pf op oo of fp fo ff", "kb_source": "inline", "inputs": {}, "units": "none",
                                              "computed_value": 9, "base_confidence": 0.9, "confidence_modifiers": []},
             operand_interactions=[{"category": "information", "sub_category": "signal", "interaction": "data"}], form_count_ratio=0.5)
    T4 = tag("T4", solution_neutral_function={"beneficiary": "b", "need": "n", "solution_neutral_operand": "o", "benefit_related_attribute": "a",
                                              "solution_neutral_process": "Move", "intent_statement": "i"},
             concepts=[{"concept_id": f"C.{n}", "specific_operand": "Parcel", "specific_process": "Carry by van", "specific_instrument": "Van",
                        "operand_specialization_kind": "part_of", "process_specialization_kind": "type_of_process",
                        "concept_naming_convention": "operand_process_instrument", "concept_name": "Parcel carried by van", "source_process_id": f"PR.{n}"}
                       for n in (1, 2, 3, 4)],
             morphological_matrix={"internal_processes": ["PR.1", "PR.2"], "instruments_per_process": {"PR.1": ["FORM.1", "FORM.2"], "PR.2": ["FORM.2"]},
                                   "integrated_concepts": [{"concept_name": "A", "selections": {"PR.1": "FORM.1"}, "aggregate_rationale": "r"},
                                                           {"concept_name": "B", "selections": {"PR.1": "FORM.2"}, "aggregate_rationale": "r"}]},
             hierarchy_up={"level_name": "Retail", "functional_intent": "Sell goods"}, hierarchy_down={"level_name": "Van", "functional_intent": "Carry"},
             concept_of_operations={"sequence": ["Order placed", "Parcel shipped"], "operator_actions": [{"actor": "Clerk", "action": "Pack", "step_index": 0}],
                                    "coordinated_systems": ["Carrier"], "good_or_service": "service", "ownership_inversion_note": "The carrier owns the van"})
    cl = {"cluster_name": "A", "entity_ids": ["PR.1"]}
    T5 = tag("T5", synthesis_question_coverage=[{"question_id": f"Q{n}", "phase_source": "phase-4", "field_reference": "x", "awaiting_input": False} for n in range(20)],
             level_1_expansions=[{"expansion_id": "X1", "source_concept_id": "C.1", "inherited_intent": "i", "decomposition_level": 1,
                                  "level_1_internal_processes": ["PR.1"], "level_1_form_decomposition": ["FORM.1"], "interfaces": ["IFC.1"]}],
             level_2_expansions=[{"expansion_id": "X2", "source_process_id": "PR.1", "inherited_intent": "i", "decomposition_level": 2,
                                  "level_2_internal_processes": ["PR.1.1"]}],
             clustering_analysis={"basis": "process_centric", "representation": {"matrix_source": "po", "cell_suppression_applied": True}, "algorithm": "thebeau",
                                  "algorithm_reference": "Thebeau 2001", "clusters": [cl],
                                  "time_based_vs_coupling_comparison": {"first_attempt_clusters": [cl], "coupling_attempt_clusters": [cl], "chosen": "coupling_based",
                                                                         "chosen_rationale": "fewer links"}},
             modularization_review_state="approved")
    ds = [decision("ff_F_1", "form_function_map[F.1].chosen_form", "persistence_relational_default", "Postgres (Supabase)", 0.93, 0.93),
          decision("ff_F_2", "form_function_map[F.2].chosen_form", "compute_container", "Cloud Run (gen2)", 0.92, 0.92),
          decision("ff_F_3", "form_function_map[F.3].chosen_form", "llm_anthropic_default", "Anthropic Claude Sonnet 4.5", 0.93, 0.97,
                   mods=[{"modifier": "cross_story_agreement", "delta": 0.04}]),
          decision("morpho_persistence_count_alternatives", "morphological_matrix[persistence].alternative_count", "morpho_persist_default", None, 0.78, 0.68,
                   status="needs_user_input", mods=[{"modifier": "rule_default_branch", "delta": -0.1}], units="alternatives"),
          decision("morpho_compute_count_alternatives", "morphological_matrix[compute].alternative_count", "morpho_compute_container", 4, 0.91, 0.91, units="alternatives"),
          decision("morpho_total_combinations", "morphological_matrix.total_combinations", "morpho_total_default", None, 0.84, 0.79, status="needs_user_input",
                   mods=[{"modifier": "rule_default_branch", "delta": -0.05}], units="combinations")]
    fa = {d["target_field"]: {"value": d["value"], "confidence": d["final_confidence"], "status": d["status"], "matched_rule_id": d["matched_rule_id"],
                              "grounding": "final"} for d in ds[:3]}
    E = {"_schema": F.TAGS["E"], "_output_path": "runtime://x", "engine_evaluation": {"story_id": "m5-form-function", "story_version": "1.0.0", "decisions": ds,
                                                                                        "ready_count": 4, "needs_input_count": 2, "total": 6, "errors": []},
         "payload": {"form_assignments": fa, "scale_tier": "low", "archetype": "b2b_saas", "m5p5_candidates": [], "m5p5_excluded": [],
                     "injected_alt_set": [{"alternative_id": "a1", "name": "T3 stack", "source": "starter_stack"}]}}
    with open(os.path.join(F.ENGINE_DIR, "templates", "m5-form-classes.json")) as f:
        TPL = json.load(f)
    return {"M": M, "A": A, "T1": T1, "T2": T2, "T3": T3, "T4": T4, "T5": T5, "E": E, "TPL": TPL, "FFBD": ffbd, "FMEA": FMEA, "REQ": REQ}


STAMP = "20261115T000000Z"
NAMES = {"M": f"form-function-map-v1-{STAMP}.json", "A": f"requirement-allocation-{STAMP}.json", "T1": f"phase-1-form-taxonomy-{STAMP}.json",
         "T2": f"phase-2-function-taxonomy-{STAMP}.json", "T3": f"phase-3-form-function-concept-{STAMP}.json",
         "T4": f"phase-4-solution-neutral-concept-{STAMP}.json", "T5": f"phase-5-concept-expansion-{STAMP}.json",
         "E": f"form-function-runtime-envelope-{STAMP}.json", "TPL": "m5-form-classes.json", "EFF": "stage-effects.json"}
UP = {"FFBD": ("ffbd", f"ffbd-v1-{STAMP}.json"), "FMEA": ("fmea", f"fmea-spec-{STAMP}.json"), "REQ": ("requirements", f"requirements-{STAMP}.json")}


def getp(doc, ptr):
    for p in [x for x in ptr.split("/") if x]:
        doc = doc[int(p)] if isinstance(doc, list) else doc[p]
    return doc


def parent(doc, ptr):
    parts = [x for x in ptr.split("/") if x]
    return getp(doc, "/" + "/".join(parts[:-1])), parts[-1]


def set_(key, ptr, value):
    def f(d):
        par, k = parent(d[key], ptr)
        par[int(k) if isinstance(par, list) else k] = value
    return f


def del_(key, ptr):
    def f(d):
        par, k = parent(d[key], ptr)
        del par[int(k) if isinstance(par, list) else k]
    return f


def push(key, ptr, value):
    return lambda d: getp(d[key], ptr).append(value)


def drop(key):
    return lambda d: d.pop(key)


def many(*fs):
    def f(d):
        for g in fs:
            g(d)
    return f


P1, P2, P3, P4, P5, P6 = F.P1, F.P2, F.P3, F.P4, F.P5, F.P6
SC0 = P4 + "/scored_cells/0/concept_quality"
CIT = SC0 + "/math_derivation_v2/citations"
bad_matrix = lambda **kw: set_("T2", "/po_array_derivation", {**derivation((4, 2)), **kw})
dsm_cross = many(set_("T3", "/full_dsm", {**{k: {} for k in F.BLOCK_KINDS}, "po": {"P1": {"O1": "1"}}, "pf": {"P1": {"F1": "1"}}, "of": {"O1": {"F1": "1"}}}))
extra_decision = lambda **kw: push("E", "/engine_evaluation/decisions", decision("ff_F_9", "form_function_map[F.9].chosen_form", **kw))
CT = "/clustering_analysis"

MUT = {
    "FF.A1": del_("A", "/requirements/0"),
    "FF.A2": many(del_("M", P3 + "/cells/6"), del_("M", P4 + "/scored_cells/6")),
    "FF.S1": set_("M", P3 + "/cells/0/relation", "bogus"),
    "FF.S1.root": del_("M", "/system_name"),
    "FF.R001": set_("M", P2 + "/functions/0/id", "X.1"),
    "FF.R002": set_("M", P1 + "/forms/0/id", "FR1"),
    "FF.R003": set_("M", P1 + "/forms/3/redundancy_source_fm", "BAD"),
    "FF.R005": set_("M", CIT + "/0/source", "Other"),
    "FF.R006": set_("M", CIT + "/0/source", "Other2020"),
    "FF.R007": set_("M", CIT + "/0/locator", 5),
    "FF.R008": set_("M", CIT + "/0/formula_ref", 5),
    "FF.R009": set_("M", SC0 + "/specificity", 2),
    "FF.R010": set_("M", SC0 + "/coupling", 2),
    "FF.R011": set_("M", SC0 + "/Q", 2),
    "FF.R012": set_("M", SC0 + "/Q", 0.9),
    "FF.R013": set_("M", SC0 + "/math_derivation_v2/formula", "Q = s"),
    "FF.R014": del_("M", CIT + "/1"),
    "FF.R015": set_("M", CIT + "/0/source", "Bass2021"),
    "FF.R016": set_("M", CIT + "/1/source", "Stevens1974"),
    "FF.R017": set_("M", SC0 + "/math_derivation_v2/engine", "local script"),
    "FF.R018": del_("M", "/decision_audit/0/subject"),
    "FF.R019": set_("M", "/decision_audit/0/phase", 9),
    "FF.R020": set_("M", "/decision_audit/2/kb_chunk_ids", []),
    "FF.R021": bad_matrix(result_kind="scalar"),
    "FF.R022": bad_matrix(result_shape=[9, 2]),
    "FF.R023": bad_matrix(result_shape=[4, 9]),
    "FF.R024": set_("M", P1 + "/phase", 2),
    "FF.R025": set_("M", P1 + "/forms/0/name", 5),
    "FF.R026": set_("M", P1 + "/forms/0/kind", "robot"),
    "FF.R027": del_("M", P1 + "/forms/0/description"),
    "FF.R028": set_("M", P1 + "/forms/0/realizes_functions", []),
    "FF.R029": set_("FMEA", "/rows/1/candidate_mitigation", "Use a redundant host"),
    "FF.R030": set_("M", P2 + "/phase", 3),
    "FF.R031": set_("M", P2 + "/functions/0/id", "F.9"),
    "FF.R032": del_("M", P2 + "/functions/6"),
    "FF.R033": set_("M", P2 + "/functions/0/name", 5),
    "FF.R034": set_("M", P2 + "/functions/0/uncertainty", "red"),
    "FF.R035": set_("M", P2 + "/functions/0/source_uc", 5),
    "FF.R036": set_("M", P3 + "/phase", 1),
    "FF.R037": set_("M", P3 + "/cells/0/relation", "collaborator"),
    "FF.R038": set_("M", P3 + "/cells/3/relation", "secondary"),
    "FF.R039": set_("M", P4 + "/phase", 1),
    "FF.R040": del_("M", P4 + "/scored_cells/0/concept_quality"),
    "FF.R041": set_("M", P5 + "/phase", 1),
    "FF.R042": del_("M", P5 + "/entries/0/operand"),
    "FF.R043": set_("M", P5 + "/entries/0/kb_ref", 5),
    "FF.R044": set_("M", P6 + "/phase", 1),
    "FF.R045": del_("M", P6 + "/decompositions/0/alternatives/1"),
    "FF.R046": set_("M", P6 + "/decompositions/0/alternatives/0/dominance_rationale", "short"),
    "FF.R047": set_("M", "/_schema", "module-5.other.v1"),
    "FF.R048": del_("M", "/_upstream_refs/ffbd"),
    "FF.R049": del_("M", "/produced_by"),
    "FF.R050": del_("M", P6),
    "FF.R051": set_("M", P1 + "/forms/4/realizes_functions", []),
    "FF.R052": del_("M", P3 + "/cells/2"),
    "FF.R053": del_("M", P3 + "/cells/5"),
    "FF.R054": push("M", P1 + "/forms/0/realizes_functions", "F.99"),
    "FF.R055": set_("M", P3 + "/cells/0/function_id", "F.99"),
    "FF.R056": set_("M", P3 + "/cells/0/form_id", "FR.99"),
    "FF.R057": del_("M", P4 + "/scored_cells/0"),
    "FF.R058": set_("M", P4 + "/scored_cells/0/function_id", "F.99"),
    "FF.R059": set_("M", P5 + "/entries/0/function_id", "F.99"),
    "FF.R060": set_("M", P6 + "/decompositions/0/function_id", "F.99"),
    "FF.R061": set_("M", P6 + "/decompositions/0/alternatives/0/form_id", "FR.99"),
    "FF.R062": set_("M", P1 + "/forms/3/realizes_functions", []),
    # the form taxonomy
    "FF.R064": drop("T1"),
    "FF.R065": set_("T1", "/form_entities", [{"object_id": "FORM.0", "name": "Order system", "decomposition_level": 0, "parent_entity_id": None,
                                                "is_physical": True, "decomposability": "discrete"}]),
    "FF.R066": set_("T1", "/form_entities/1/object_id", "FORM.3"),
    "FF.R067": set_("T1", "/form_entities/1/name", "order service"),
    "FF.R068": set_("T1", "/form_entities/1/decomposition_level", 9),
    "FF.R069": set_("T1", "/form_entities/1/parent_entity_id", None),
    "FF.R070": set_("T1", "/form_entities/0/attributes", {"size": {"states": "small"}}),
    "FF.R071": set_("T1", "/form_entities/0/attributes", {"size": {"category": "weird"}}),
    "FF.R072": set_("T1", "/form_entities/1/is_physical", "yes"),
    "FF.R073": set_("T1", "/form_entities/1/decomposability", "mixed"),
    "FF.R074": del_("T1", "/form_entities/1/formal_relationships/0/label"),
    "FF.R075": set_("T1", "/form_entities/1/formal_relationships/0/kind", "weird"),
    "FF.R076": set_("T1", "/form_entities/0/is_physical", False),
    "FF.R077": set_("T1", "/form_entities/1/decomposition_level", 0),
    "FF.R078": set_("T1", "/form_entities/1/formal_relationships/0/target_entity_id", "NOPE"),
    "FF.R079": set_("T1", "/form_entities/2/decomposability", "integral"),
    "FF.R080": del_("T1", "/interfaces/0/description"),
    "FF.R081": del_("T1", "/accompanying_systems/0/role"),
    "FF.R082": del_("T1", "/use_context_entities/0/name"),
    "FF.R083": set_("T1", "/use_context_entities/0/establishes", "x"),
    "FF.R084": set_("T1", "/glossary_refs", "x"),
    # the function taxonomy
    "FF.R085": drop("T2"),
    "FF.R086": del_("T2", "/primary_external_function/operand"),
    "FF.R087": set_("T2", "/secondary_external_functions", [{}]),
    "FF.R088": del_("T2", "/internal_functions/0/process"),
    "FF.R089": set_("T2", "/internal_functions/0/blueprint_ref", "x"),
    "FF.R090": del_("T2", "/functional_interactions/0/shared_operand"),
    "FF.R091": set_("T2", "/functional_interactions/0/relationship", "x"),
    "FF.R092": set_("T2", "/functional_interactions/0/interaction_kind", "x"),
    "FF.R093": set_("T2", "/po_array/0/cells/Order", "z"),
    "FF.R094": del_("T2", "/po_array/3"),
    "FF.R095": del_("T2", "/value_pathway/0/process_id"),
    "FF.R096": set_("T2", "/value_pathway/1/operand_id", "X"),
    "FF.R097": set_("T2", "/po_array/3/cells/Parcel", "none"),
    # the form-function concept
    "FF.R098": drop("T3"),
    "FF.R099": del_("T3", "/form_function_maps/0/operand_id"),
    "FF.R100": set_("T3", "/form_function_maps/0/mapping_cardinality", "x"),
    "FF.R101": set_("T3", "/form_function_maps/0/structure_exception", "x"),
    "FF.R102": del_("T3", "/architecture_layers/value_operands"),
    "FF.R103": del_("T3", "/non_idealities/0/description"),
    "FF.R104": set_("T3", "/non_idealities/0/kind", "x"),
    "FF.R105": del_("T3", "/interfaces/0/self_instrument_id"),
    "FF.R106": set_("T3", "/interfaces/0/interface_kind", "x"),
    "FF.R107": del_("T3", "/operational_behavior/sequence"),
    "FF.R108": set_("T3", "/operational_behavior/operator/kind", "x"),
    "FF.R109": del_("T3", "/full_dsm/pp"),
    "FF.R110": set_("T3", "/full_dsm_block_derivations/0/block_kind", "xx"),
    "FF.R111": del_("T3", "/full_dsm_block_derivations/8"),
    "FF.R112": set_("T3", "/full_dsm_block_derivations/1/block_kind", "pp"),
    "FF.R113": set_("T3", "/dsm_projection_chain_derivation/formula", "nothing"),
    "FF.R114": set_("T3", "/operand_interactions/0/interaction", "x"),
    "FF.R115": set_("T3", "/form_count_ratio", -1),
    "FF.R116": set_("T3", "/form_count_ratio", 4),
    "FF.R117": set_("T3", "/form_function_maps/0/mapping_cardinality", "no_instrument"),
    "FF.R118": set_("T3", "/architecture_layers/supporting_instruments", []),
    "FF.R119": dsm_cross,
    # the solution-neutral concept
    "FF.R120": drop("T4"),
    "FF.R121": del_("T4", "/solution_neutral_function/beneficiary"),
    "FF.R122": del_("T4", "/concepts/0/specific_instrument"),
    "FF.R123": set_("T4", "/concepts/0/concept_naming_convention", "x"),
    "FF.R124": set_("T4", "/concepts/0/operand_specialization_kind", "x"),
    "FF.R125": set_("T4", "/concepts/0/process_specialization_kind", "x"),
    "FF.R126": set_("T4", "/morphological_matrix/internal_processes", []),
    "FF.R127": del_("T4", "/morphological_matrix/integrated_concepts/1"),
    "FF.R128": set_("T4", "/concept_of_operations/sequence", ["only"]),
    "FF.R129": set_("T4", "/concept_of_operations/good_or_service", "x"),
    "FF.R130": set_("T4", "/hierarchy_up", {"level_name": 1}),
    "FF.R131": set_("T4", "/solution_neutral_function/solution_neutral_process", "carry by van"),
    "FF.R132": set_("T4", "/concept_of_operations/sequence", ["Parcel carried", "by van"]),
    "FF.R133": del_("T4", "/concept_of_operations/ownership_inversion_note"),
    # the concept expansion
    "FF.R134": drop("T5"),
    "FF.R135": del_("T5", "/synthesis_question_coverage/0/question_id"),
    "FF.R136": del_("T5", "/synthesis_question_coverage/19"),
    "FF.R137": del_("T5", "/level_1_expansions/0/inherited_intent"),
    "FF.R138": del_("T5", "/level_2_expansions/0/inherited_intent"),
    "FF.R139": set_("T5", "/level_1_expansions/0/decomposition_level", 5),
    "FF.R140": del_("T5", CT + "/algorithm"),
    "FF.R141": set_("T5", CT + "/basis", "x"),
    "FF.R142": set_("T5", CT + "/representation/matrix_source", "x"),
    "FF.R143": set_("T5", CT + "/algorithm", "x"),
    "FF.R144": set_("T5", CT + "/time_based_vs_coupling_comparison/chosen", "x"),
    "FF.R145": set_("T5", CT + "/time_based_vs_coupling_comparison/chosen_rationale", ""),
    "FF.R146": set_("T5", "/modularization_review_state", "x"),
    "FF.R147": set_("T5", "/modularization_review_state", "revised"),
    "FF.R148": set_("T5", "/synthesis_question_coverage/0/awaiting_input", True),
    "FF.R149": set_("T5", "/level_2_expansions/0/level_2_internal_processes", [f"P{n}" for n in range(101)]),
    # engine rows
    "FF.R150": set_("E", "/engine_evaluation/decisions/0/value", "Redis"),
    "FF.R151": set_("E", "/engine_evaluation/decisions/1/value", "x"),
    "FF.R152": set_("E", "/engine_evaluation/decisions/2/value", "x"),
    "FF.R153": set_("E", "/engine_evaluation/decisions/0/missing_inputs", ["scale_tier"]),
    "FF.R154": set_("E", "/engine_evaluation/decisions/0/modifiers_applied", [{"modifier": "bogus", "delta": 0.1}]),
    "FF.R155": set_("E", "/engine_evaluation/decisions/1/final_confidence", 0.5),
    "FF.R156": set_("E", "/engine_evaluation/decisions/2/final_confidence", 0.99),
    "FF.R157": set_("E", "/engine_evaluation/decisions/0/final_confidence", 0.5),
    "FF.R158": many(set_("E", "/engine_evaluation/decisions/3/status", "ready"), set_("E", "/engine_evaluation/decisions/3/final_confidence", 0.9),
                    set_("E", "/engine_evaluation/decisions/3/modifiers_applied", []), set_("E", "/engine_evaluation/decisions/3/base_confidence", 0.78),
                    set_("E", "/engine_evaluation/decisions/3/value", 9)),
    "FF.R159": set_("E", "/engine_evaluation/decisions/4/value", 9),
    "FF.R160": many(set_("E", "/engine_evaluation/decisions/5/status", "ready"), set_("E", "/engine_evaluation/decisions/5/final_confidence", 0.9),
                    set_("E", "/engine_evaluation/decisions/5/modifiers_applied", []), set_("E", "/engine_evaluation/decisions/5/base_confidence", 0.84),
                    set_("E", "/engine_evaluation/decisions/5/value", 9)),
    "FF.R161": set_("E", "/engine_evaluation/decisions/3/modifiers_applied", []),
    "FF.R162": set_("E", "/engine_evaluation/decisions/5/final_confidence", 0.86),
    "FF.R163": del_("E", "/engine_evaluation/decisions/2"),
    "FF.R164": set_("E", "/engine_evaluation/decisions/0/decision_id", "ff_x"),
    "FF.R165": set_("E", "/engine_evaluation/decisions/0/matched_rule_id", "weird_rule"),
    "FF.R166": set_("FFBD", "/functions/0/name", "Run the orders"),
    "FF.R169": drop("TPL"),
    "FF.R170": drop("E"),
    "FF.R171": set_("E", "/payload/form_assignments/form_function_map[F.1].chosen_form/value", None),
    "FF.R172": set_("E", "/payload/form_assignments/form_function_map[F.1].chosen_form/confidence", 5),
    "FF.R173": set_("E", "/payload/scale_tier", "huge"),
    "FF.R174": del_("E", "/payload/m5p5_candidates"),
    "FF.R175": set_("E", "/engine_evaluation/errors", ["boom"]),
    "FF.R176": extra_decision(rule="persistence_vector_rag", value="Postgres (Supabase)", base=0.88, final=0.88),
    "FF.R177": extra_decision(rule="interface_async", value="x", base=0.88, final=0.88),
    "FF.R178": extra_decision(rule="standard_default", value="x", base=0.7, final=0.6),
    "FF.R179": del_("TPL", "/classes/persistence/fallback"),
    # rows on the five phase documents
    "FF.R180": del_("T1", "/form_entities/4"),
    "FF.R181": del_("T1", "/form_entities/5"),
    "FF.R183": set_("T1", "/form_entities/5/decomposition_level", 4),
    "FF.R185": many(push("T1", "/form_entities/4/formal_relationships", {"target_entity_id": "EXT.1", "kind": "connection", "label": "x", "is_physical": False}),
                    set_("T1", "/interfaces", [])),
    "FF.R186": set_("T1", "/interfaces/0/external_entity_id", "X"),
    "FF.R188": set_("T1", "/form_entities/2/decomposability", "integral"),
    "FF.R190": del_("T2", "/internal_functions/3"),
    "FF.R192": set_("T2", "/primary_external_function/instrument_form_ref", "FORM.1.1"),
    "FF.R194": del_("T2", "/functional_interactions/0/interaction_kind"),
    "FF.R197": del_("T3", "/form_function_maps/3"),
    "FF.R198": set_("T3", "/form_function_maps/0/instrument_form_ids", ["FORM.4"]),
    "FF.R199": set_("T3", "/interfaces", []),
    "FF.R200": set_("T3", "/operational_behavior/timing_constraints", ["x"]),
    "FF.R201": set_("T3", "/full_dsm_block_derivations/0/derivation/validation_needed", False),
    "FF.R204": del_("T4", "/concepts/3"),
    "FF.R208": del_("T5", "/level_2_expansions/0"),
    "FF.R209": set_("T5", "/level_1_expansions/0/source_concept_id", "NOPE"),
    "FF.R211": set_("T5", CT + "/representation/cell_suppression_applied", False),
}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.n = 0

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def lay(self, docs, changed=()):
        """Write a copy folder and the upstream copies. Returns (copy, upstream flags)."""
        self.n += 1
        cp = self.path(f"copy{self.n}")
        os.makedirs(cp)
        for key, name in NAMES.items():
            if key in docs:
                with open(os.path.join(cp, name), "w") as f:
                    json.dump(docs[key], f)
        with open(os.path.join(cp, "merge-provenance.json"), "w") as f:
            json.dump({"_schema": "prd.change-merge.v1", "stage": "form-function", "change_records": list(changed)}, f)
        flags = []
        for key, (stage, name) in UP.items():
            if key in docs:
                up = self.path(f"up{self.n}-{stage}")
                os.makedirs(up)
                with open(os.path.join(up, name), "w") as f:
                    json.dump(docs[key], f)
                flags += ["--upstream", f"{stage}={up}"]
        return cp, flags

    def check(self, docs, changed=()):
        cp, flags = self.lay(docs, changed)
        report = self.path(f"report{self.n}.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = SC.main(F.STAGE, ["check", "--copy", cp, "--report", report, *flags], F.not_built, apply=F.apply, check=F.contract_check,
                           draw=F.contract_draw, script=F.__file__)
        return code, (load(report) if os.path.exists(report) else None), out.getvalue()


def load(path):
    with open(path) as f:
        return json.load(f)


def status(report, rid):
    """fail or pass for a rule, counting the baseline twin of a record rule. not_run for a rule that did not run."""
    rules = {r["rule_id"]: r for r in report["rules"]}
    mine = [rules[k] for k in (rid, rid + ".baseline") if k in rules]
    if not mine:
        return "absent"
    if any(r.get("not_run") for r in mine):
        return "not_run"
    return "fail" if any(r["status"] == "fail" for r in mine) else "pass"


class CleanFixture(Tmp):
    def test_every_rule_passes_and_none_is_blocked(self):
        code, rep, out = self.check(fixture())
        self.assertIsNotNone(rep, out)
        bad = {r["rule_id"]: (r["evidence"][:2], r.get("not_run")) for r in rep["rules"] if r["status"] == "fail"}
        self.assertEqual(bad, {}, out)
        self.assertEqual(code, 0)
        self.assertEqual(SC.report_problems(rep), [])

    def test_the_report_holds_the_rules_the_script_registers(self):
        _, rep, _ = self.check(fixture())
        ids = {r["rule_id"].replace(".baseline", "") for r in rep["rules"]}
        want = set(F.RULES) | {"FF.S1", "FF.S1.root"}
        self.assertEqual(ids, want)
        rows = {r[0] for r in F.ROWS}
        self.assertEqual(rows - want - NO_RULE, set(), "a G-1 row has no rule and is not listed as no-rule")
        self.assertEqual(NO_RULE & want, set())
        for rule in rep["rules"]:
            rid = rule["rule_id"].replace(".baseline", "")
            if rid in F.ROW:
                self.assertEqual((rule["guide_row"], rule["class"] if not rule["rule_id"].endswith(".baseline") else "record"), (rid, F.ROW[rid]), rid)

    def test_no_rule_rows_and_not_design_rows_are_not_in_the_report(self):
        _, rep, _ = self.check(fixture())
        ids = {r["rule_id"].replace(".baseline", "") for r in rep["rules"]}
        self.assertEqual(ids & (NO_RULE | NOT_DESIGN), set())
        self.assertEqual({r[0] for r in F.ROWS} & NOT_DESIGN, set())


class Mutations(Tmp):
    def test_each_rule_fails_on_its_own_mutation(self):
        base = fixture()
        failures = []
        for rid, mutate in MUT.items():
            self.assertTrue(rid in F.RULES or rid in ("FF.S1", "FF.S1.root"), rid)
            docs = copy.deepcopy(base)
            mutate(docs)
            code, rep, out = self.check(docs)
            if rep is None:
                failures.append((rid, "no report", out[-200:]))
                continue
            got = status(rep, rid)
            if got != "fail":
                failures.append((rid, got))
        self.assertEqual(failures, [])

    def test_every_registered_rule_has_a_mutation(self):
        self.assertEqual(sorted(set(F.RULES) - set(MUT)), [])


class RecordIds(Tmp):
    """A failing element is reported under the ID of the change record that holds it, so a change record that breaks a rule is refused."""

    def fail_ids(self, docs, rid, changed):
        _, rep, _ = self.check(docs, changed)
        return {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["rule_id"] in (rid, rid + ".baseline")}

    def test_a_bad_cell_is_a_record_of_the_change_when_its_map_id_is_listed(self):
        docs = fixture()
        set_("M", P3 + "/cells/0/relation", "collaborator")(docs)
        got = self.fail_ids(docs, "FF.R037", ["MAP.F.2.FR.01"])
        self.assertEqual(got["FF.R037"], [])
        self.assertEqual(got["FF.R037.baseline"], ["MAP.F.1.FR.01"])
        got = self.fail_ids(docs, "FF.R037", ["MAP.F.1.FR.01"])
        self.assertEqual((got["FF.R037"], got["FF.R037.baseline"]), (["MAP.F.1.FR.01"], []))

    def test_a_bad_form_is_a_record_of_the_change_when_its_id_is_listed(self):
        docs = fixture()
        set_("M", P1 + "/forms/0/kind", "robot")(docs)
        self.assertEqual(self.fail_ids(docs, "FF.R026", ["FR.01"])["FF.R026"], ["FR.01"])

    def test_a_form_that_only_the_allocation_file_holds_is_judged_as_a_form(self):
        docs = fixture()
        docs["A"]["forms"].append({"id": "FR.06", "name": "Capability table", "kind": "data", "description": "d", "realizes_functions": ["F.1.1"]})
        self.assertEqual(self.fail_ids(docs, "FF.R026", ["FR.06"])["FF.R026"], ["FR.06"])
        self.assertEqual(self.fail_ids(docs, "FF.A2", ["FR.06"])["FF.A2"], ["FR.06"])
        push("M", P3 + "/cells", {"function_id": "F.1.1", "form_id": "FR.06", "relation": "secondary"})(docs)
        self.assertIn("MAP.F.1.1.FR.06: form FR.06 is not in the form inventory", self.fail_ids(docs, "FF.R056", [])["FF.R056"])

    def test_a_form_that_only_the_allocation_file_holds_never_satisfies_the_handoff_rules(self):
        extra = {"id": "FR.06", "name": "Extra", "kind": "service", "description": "d"}
        docs = fixture()
        set_("M", P1 + "/forms/4/realizes_functions", ["F.3"])(docs)
        docs["A"]["forms"].append({**extra, "realizes_functions": ["F.3.1"]})
        self.assertEqual(status(self.check(docs)[1], "FF.R051"), "fail")
        docs = fixture()
        set_("FMEA", "/rows/1/candidate_mitigation", "Use a redundant host")(docs)
        docs["A"]["forms"].append({**extra, "realizes_functions": ["F.1.2"], "redundancy_source_fm": "FM.002"})
        self.assertEqual(status(self.check(docs)[1], "FF.R029"), "fail")
        docs = fixture()
        set_("M", P1 + "/forms/1/realizes_functions", [])(docs)
        docs["A"]["forms"].append({**extra, "realizes_functions": ["F.1.2"]})
        self.assertEqual(status(self.check(docs)[1], "FF.R062"), "fail")

    def test_a_new_cell_with_no_scored_cell_adds_a_stage_failure_and_no_record_failure(self):
        docs = fixture()
        _, before, _ = self.check(docs)
        cell = {"function_id": "F.1.1", "form_id": "FR.02", "relation": "secondary"}
        push("M", P3 + "/cells", cell)(docs)
        push("A", "/cell_basis", {**cell, "basis": "b"})(docs)
        _, after, _ = self.check(docs, ["MAP.F.1.1.FR.02"])
        self.assertEqual(status(after, "FF.R057"), "fail")
        self.assertEqual(after["counts"]["record_failures"], 0)
        self.assertEqual(after["counts"]["stage_failures"], before["counts"]["stage_failures"] + 1)

    def test_a_requirement_with_no_allocation_is_reported_as_its_allocation_record(self):
        docs = fixture()
        docs["REQ"]["functional_requirements"].append({"id": "FR-0003"})
        self.assertEqual(self.fail_ids(docs, "FF.A1", ["ALC.FR-0003"])["FF.A1"], ["ALC.FR-0003"])


class Blocking(Tmp):
    def test_a_rule_that_reads_an_upstream_copy_is_not_run_when_it_is_absent(self):
        docs = fixture()
        docs.pop("FFBD")
        _, rep, _ = self.check(docs)
        self.assertEqual(status(rep, "FF.R031"), "not_run")
        self.assertEqual(status(rep, "FF.R163"), "not_run")
        self.assertEqual(status(rep, "FF.A1"), "pass")

    def test_a_rule_on_an_absent_document_is_not_run_and_its_tag_row_fails(self):
        docs = fixture()
        docs.pop("T1")
        _, rep, _ = self.check(docs)
        self.assertEqual(status(rep, "FF.R064"), "fail")
        self.assertEqual(status(rep, "FF.R065"), "not_run")
        self.assertEqual(status(rep, "FF.R180"), "not_run")
        self.assertEqual(status(rep, "FF.R001"), "pass")

    def test_the_derivation_rules_are_not_run_when_neither_taxonomy_document_exists(self):
        docs = fixture()
        docs.pop("T2")
        docs.pop("T3")
        _, rep, _ = self.check(docs)
        self.assertEqual(status(rep, "FF.R021"), "not_run")
        self.assertEqual(status(rep, "FF.R085"), "fail")
        self.assertEqual(status(rep, "FF.R086"), "not_run")

    def test_a_shape_the_rules_cannot_read_is_a_rule_that_did_not_run_not_a_traceback(self):
        docs = fixture()
        docs["M"][P3[1:]] = "oops"
        code, rep, out = self.check(docs)
        self.assertIsNotNone(rep, out)
        self.assertNotIn("Traceback", out)


class ApplyCommand(Tmp):
    def run_apply(self, records):
        return F.apply(records, None)

    def rec(self, rid, body, action="add"):
        return {"id": rid, "action": action, "up": ["R-1"], "body": body}

    def test_a_good_form_cell_and_allocation_record_pass(self):
        problems = self.run_apply([
            self.rec("FR.06", {"name": "Capability table", "kind": "store", "description": "d", "realizes_functions": ["F.1.1"]}),
            self.rec("INV.F.1.9", {"name": "Read the table", "uncertainty": "green"}),
            self.rec("MAP.F.1.1.FR.06", {"function_id": "F.1.1", "form_id": "FR.06", "relation": "secondary", "basis": "b"}),
            self.rec("ALC.FR-0003", {"functions": ["F.1.1"], "primary_form": "FR.01"}),
            self.rec("ALC.NFR-0003", {"functions": ["F.1.1"], "primary_form": None, "candidate_forms": ["FR.01"]}),
            self.rec("EFF.form-function.CR-52", {"effect": "No allocation changes."}, "add") | {"kind": "stage_effect"},
            {"id": "FR.07", "action": "retire", "up": ["R-1"]}])
        self.assertEqual(problems, [])

    def test_the_record_kinds_of_cr_51_are_accepted_and_checked(self):
        good = [self.rec("CPATH.F.1.1.FR.01", {"function": "F.1.1", "form": "FR.01", "relationship": "collaborator", "rationale": "r"}),
                self.rec("CELL.F.1.1.FR.01", {"function_id": "F.1.1", "form_id": "FR.01", "relation": "primary", "basis": "b"}),
                self.rec("PART.FR.01.slice1", {"form": "FR.01", "part": "Slice 1 builds the page", "class": "ruled", "source": "a project ruling"})]
        self.assertEqual(self.run_apply(good), [])
        bad = self.run_apply([
            self.rec("CPATH.F.1.1.FR.01", {"function": "F.1.1"}),
            self.rec("CPATH.F.1.2.FR.01", {"function": "F.1.1", "form": "FR.01"}),
            self.rec("CELL.F.1.1.FR.01", {"function_id": "F.1.1", "form_id": "FR.01", "relation": "collaborator"}),
            self.rec("CELL.F.1.1.FR.02", {"function_id": "F.1.1", "form_id": "FR.01", "relation": "primary", "basis": "b"}),
            self.rec("PART.FR.01.slice1", {"form": "FR.01"}),
            self.rec("PART.FR.02.slice1", {"form": "FR.01", "part": "p"})])
        text = "\n".join(bad)
        for want in ("CPATH.F.1.1.FR.01: /form is missing", "CPATH.F.1.2.FR.01: the ID is not CPATH.F.1.1.FR.01", "CELL.F.1.1.FR.01: relation",
                     "CELL.F.1.1.FR.01: /basis is missing", "CELL.F.1.1.FR.02: the ID is not CELL.F.1.1.FR.01", "PART.FR.01.slice1: /part is missing",
                     "PART.FR.02.slice1: the ID does not start with PART.FR.01."):
            self.assertIn(want, text)

    def test_bad_records_are_refused_with_the_reason(self):
        problems = self.run_apply([
            self.rec("INV.F.1.9", {"name": "Read the table"}),
            self.rec("FR.06", {"name": "Capability table", "kind": "data", "realizes_functions": []}),
            self.rec("MAP.F.1.1.FR.06", {"function_id": "F.1.2", "form_id": "FR.06", "relation": "collaborator"}),
            self.rec("ALC.FR-0003", {"functions": [], "primary_form": None}),
            self.rec("ALC.FR.0004", {"functions": ["F.1.1"], "primary_form": "FR.01"})])
        text = "\n".join(problems)
        for want in ("INV.F.1.9: 'uncertainty' is a required property", "FR.06: kind", "FR.06: 'description' is a required property", "FR.06: realizes_functions", "MAP.F.1.1.FR.06: the ID is not MAP.", "relation",
                     "ALC.FR-0003: /functions", "ALC.FR-0003: no primary_form", "ALC.FR.0004: the ID does not match"):
            self.assertIn(want, text)


class ApplyEndToEnd(Tmp):
    """apply writes a delta only when every record fits. It needs the change fixture of skills/change."""

    @classmethod
    def setUpClass(cls):
        from test_change import Fixture
        cls.Fixture = Fixture

    def setUp(self):
        super().setUp()
        f = self.Fixture(self.tmp)
        f.cr["entry_stages"] = ["form-function"]
        self.manifest = self.path("change-links-fix-20261114T000000Z.json")
        for path, doc in ((self.manifest, f.manifest), (self.path("change-request-CR-1-20261114T000000Z.json"), f.cr)):
            with open(path, "w") as fh:
                json.dump(doc, fh)

    def apply(self, records):
        with open(self.path("records.json"), "w") as fh:
            json.dump(records, fh)
        r = subprocess.run([sys.executable, SCRIPT, "apply", "--manifest", self.manifest, "--cr", "CR-1", "--records", self.path("records.json"),
                            "--out-dir", self.tmp], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def deltas(self):
        import glob
        return glob.glob(self.path("change-delta-form-function-CR-1-*.json"))

    def test_good_records_write_one_delta(self):
        code, so, se = self.apply([
            {"id": "FR.06", "action": "add", "up": ["CR-1"], "body": {"name": "Capability table", "kind": "store", "description": "d", "realizes_functions": ["F.1.1"]}},
            {"id": "MAP.F.1.1.FR.06", "action": "add", "up": ["CR-1"], "body": {"function_id": "F.1.1", "form_id": "FR.06", "relation": "secondary", "basis": "b"}},
            {"id": "ALC.FR-0003", "action": "add", "up": ["CR-1"], "body": {"functions": ["F.1.1"], "primary_form": "FR.06"}}])
        self.assertEqual(code, 0, so + se)
        self.assertEqual(len(self.deltas()), 1)

    def test_one_bad_record_refuses_the_whole_delta(self):
        code, so, se = self.apply([
            {"id": "FR.06", "action": "add", "up": ["CR-1"], "body": {"name": "Capability table", "kind": "data", "description": "d", "realizes_functions": ["F.1.1"]}},
            {"id": "ALC.FR-0003", "action": "add", "up": ["CR-1"], "body": {"functions": ["F.1.1"], "primary_form": "FR.06"}}])
        self.assertEqual(code, 1, so + se)
        self.assertIn("FR.06: kind", so)
        self.assertEqual(self.deltas(), [])


TARGETS_FILE = os.path.join(HERE, "fixtures", "form-function-merge-targets.json")
STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


class MergeTargets(Tmp):
    """The proposed merge targets land the example records where the rules read them, and the records pass apply and the check."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.examples = []
        for t in cls.proposal:
            if t["_example"]["id"] not in [e["id"] for e in cls.examples]:
                cls.examples.append(t["_example"])

    def merged(self, targets, examples=None):
        docs = fixture()
        if examples is None:  # the examples add F.1.9 and FR-0003, which the upstream stages must hold
            push("FFBD", "/functions", {"id": "F.1.9", "name": "Read the adapter capability table", "uncertainty": "green"})(docs)
            push("REQ", "/functional_requirements", {"id": "FR-0003"})(docs)
        files = {NAMES["M"]: docs["M"], NAMES["A"]: docs["A"]}
        errors, changed, landed = [], [], {}
        for r in self.examples if examples is None else examples:
            hits = self.MG.targets_for(targets, files, r["id"])
            for t, name in hits:
                landed.setdefault(r["id"], []).append(t.get("pointer", "/records"))
                if name == self.MG.EFFECTS:
                    docs.setdefault("EFF", {"_schema": "prd.stage-effects.v1", "stage": "form-function", "records": []})["records"].append(
                        {"id": r["id"], "kind": r.get("kind"), "action": r.get("action", "add"), "body": r.get("body", {}), "cr": "CR-1"})
                else:
                    self.MG.apply_record(files[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, _ in hits if not t.get("effects")]:
                if i not in changed:
                    changed.append(i)
        return docs, changed, landed, errors

    def test_the_stage_targets_are_kept_in_order(self):
        with open(STAGES_FILE) as f:
            existing = json.load(f)["merge_targets"]["form-function"]
        kept = [t for t in self.targets if t in existing]
        self.assertEqual(kept, existing)

    def test_each_example_lands_in_its_place_and_nothing_fails(self):
        docs, changed, landed, errors = self.merged(self.targets)
        self.assertEqual(errors, [])
        self.assertEqual(landed["FR.06"], [P1 + "/forms", "/forms"])
        self.assertEqual(landed["INV.F.1.9"], [P2 + "/functions"])
        self.assertEqual(landed["MAP.F.1.9.FR.06"], [P3 + "/cells", "/cell_basis"])
        self.assertEqual(landed["SCORE.F.1.9.FR.06"], [P4 + "/scored_cells"])
        self.assertEqual(landed["OP.F.1.9.Order.take"], [P5 + "/entries"])
        self.assertEqual(landed["ALT.F.1.9"], [P6 + "/decompositions"])
        self.assertEqual(landed["M5-D05"], ["/decision_audit"])
        self.assertEqual(landed["ALC.FR-0003"], ["/requirements"])
        self.assertEqual(landed["CPATH.F.1.1.FR.01"], ["/collaborating_paths"])
        self.assertEqual(landed["CELL.F.1.1.FR.01"], ["/cell_basis"])
        self.assertEqual(landed["PART.FR.01.slice1"], ["/records"])
        self.assertEqual([p["rationale"] for p in docs["A"]["collaborating_paths"]], ["The form supplies the data through a server call."])
        self.assertEqual(len([c for c in docs["A"]["cell_basis"] if (c["function_id"], c["form_id"]) == ("F.1.1", "FR.01")]), 1)
        self.assertEqual([r["id"] for r in docs["EFF"]["records"]], ["PART.FR.01.slice1"])
        self.assertNotIn("design_calls", docs["M"][P1[1:]]["forms"][-1])
        self.assertIn("design_calls", docs["A"]["forms"][-1])
        self.assertEqual(F.apply(self.examples, None), [])
        code, rep, out = self.check(docs, changed)
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0}, out)
        self.assertEqual(code, 0)
        self.assertEqual(set(changed) & {"FR.06", "INV.F.1.9", "F.1.9", "SCORE.F.1.9.FR.06", "OP.F.1.9.Order.take", "ALT.F.1.9", "M5-D05"},
                         {"FR.06", "INV.F.1.9", "F.1.9", "SCORE.F.1.9.FR.06", "OP.F.1.9.Order.take", "ALT.F.1.9", "M5-D05"})

    def test_a_revise_record_replaces_its_element_and_nothing_fails(self):
        with open(STAGES_FILE) as f:
            live = json.load(f)["merge_targets"]["form-function"]
        revisions = [
            {"id": "ALC.FR-0001", "action": "revise", "up": ["CR-1"], "body": {"kind": "functional", "statement": "s2", "functions": ["F.1.1"], "primary_form": "FR.02"}},
            {"id": "FR.02", "action": "revise", "up": ["CR-1"], "body": {"name": "Order database", "kind": "store", "description": "A new description.",
                                                                          "realizes_functions": ["F.1.2"]}},
            {"id": "MAP.F.1.2.FR.04", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "form_id": "FR.04", "relation": "secondary",
                                                                                   "basis": "now a second path"}},
            {"id": "SCORE.F.1.2.FR.04", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "form_id": "FR.04", "concept_quality": cq(0.6, 0.1)}},
            {"id": "ALT.F.1.2", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "alternatives": [
                {"form_id": "FR.02", "dominance_rationale": "Holds the data already."}, {"form_id": "FR.04", "dominance_rationale": "Relays the mail."}]}},
            {"id": "M5-D01", "action": "revise", "up": ["CR-1"], "body": {"phase": 1, "subject": "s2", "rationale": "r2", "kb_chunk_ids": []}},
            {"id": "INV.F.1.2", "action": "revise", "up": ["CR-1", "F.1.2"], "body": {"name": "Check the stock again", "uncertainty": "yellow", "source_uc": "1"}},
            {"id": "CELL.F.1.2.FR.02", "action": "revise", "up": ["CR-1"], "body": {"function_id": "F.1.2", "form_id": "FR.02", "relation": "primary", "basis": "b2"}}]
        self.assertEqual(F.apply(revisions, None), [])
        docs, changed, landed, errors = self.merged(live, revisions)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(landed), sorted(r["id"] for r in revisions))
        self.assertEqual(docs["A"]["requirements"][0]["statement"], "s2")
        self.assertEqual(docs["M"][P2[1:]]["functions"][4]["name"], "Check the stock again")
        code, rep, out = self.check(docs, changed)
        self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0}, out)

    def test_the_stage_list_holds_the_targets_that_land_every_example_record(self):
        with open(STAGES_FILE) as f:
            live = json.load(f)["merge_targets"]["form-function"]
        self.assertEqual(live, self.targets)
        _, _, landed, _ = self.merged(live)
        self.assertEqual([r["id"] for r in self.examples if r["id"] not in landed], [])

    def test_a_function_of_the_inventory_is_reported_under_its_element_id_and_changes_under_both(self):
        docs, changed, _, _ = self.merged(self.targets)
        self.assertIn("INV.F.1.9", changed)
        self.assertIn("F.1.9", changed)
        set_("M", P2 + "/functions/7/name", 5)(docs)
        _, rep, _ = self.check(docs, changed)
        fails = {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["status"] == "fail" and r["class"] == "record"}
        self.assertEqual(fails.get("FF.R033"), ["F.1.9"])

    def test_no_record_id_of_this_stage_is_the_bare_function_id_of_the_ffbd_stage(self):
        self.assertEqual([t["_example"]["id"] for t in self.proposal if re.match(r"^F\.\d+(\.\d+)*$", t["_example"]["id"])], [])
        self.assertTrue(F.apply([{"id": "F.1.9", "action": "add", "up": ["CR-1"], "body": {"name": "x", "uncertainty": "green"}}], None))

    def test_a_scored_cell_that_scores_a_failing_cell_is_a_record_of_the_change(self):
        docs, changed, _, _ = self.merged(self.targets)
        set_("M", P4 + "/scored_cells/9/concept_quality/Q", 0.9)(docs)
        _, rep, _ = self.check(docs, changed)
        fails = {r["rule_id"]: r["evidence"] for r in rep["rules"] if r["status"] == "fail" and r["class"] == "record"}
        self.assertEqual(fails.get("FF.R012"), ["SCORE.F.1.9.FR.06"])


class Commands(Tmp):
    def run_cli(self, *args):
        r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_check_writes_a_report_and_exits_by_the_verdict(self):
        docs = fixture()
        cp, flags = self.lay(docs)
        code, so, se = self.run_cli("check", "--copy", cp, "--report", self.path("r.json"), *flags)
        self.assertEqual(code, 0, so + se)
        rep = load(self.path("r.json"))
        self.assertEqual(rep["_schema"], "prd.stage-report.v1")
        self.assertEqual(rep["stage"], "form-function")
        self.assertEqual(rep["check_id"], SC.sha256_bytes(SCRIPT))
        self.assertTrue({s["path"] for s in rep["sources"]} >= {F.SCHEMA_SOURCE})
        self.assertTrue(all(s["commit"] == ("prd-2026-11-17" if s["path"] == F.SCHEMA_SOURCE else "cfa37cd7") for s in rep["sources"]))
        docs2 = fixture()
        set_("M", P1 + "/forms/0/kind", "robot")(docs2)
        cp2, flags2 = self.lay(docs2)
        code, so, se = self.run_cli("check", "--copy", cp2, "--report", self.path("r2.json"), *flags2)
        self.assertEqual(code, 1, so + se)

    def test_a_check_never_overwrites_a_report(self):
        cp, flags = self.lay(fixture())
        self.run_cli("check", "--copy", cp, "--report", self.path("r.json"), *flags)
        code, so, se = self.run_cli("check", "--copy", cp, "--report", self.path("r.json"), *flags)
        self.assertEqual(code, 2, so + se)

    def test_a_missing_copy_is_bad_input(self):
        code, so, se = self.run_cli("check", "--copy", self.path("nope"), "--report", self.path("r.json"))
        self.assertEqual(code, 2, so + se)

    def test_there_are_no_older_commands(self):
        code, so, se = self.run_cli("build")
        self.assertEqual(code, 2)

    def test_the_pinned_files_match_sources_md(self):
        with open(os.path.join(os.path.dirname(HERE), "references", "sources.md")) as f:
            text = f.read()
        for rel in ("form-function-map-v1.schema.json", "engines/m5-form-function.json", "engines/m5-form-function-morphological.json",
                    "engines/templates/m5-form-classes.json"):
            self.assertIn(SC.sha256_bytes(os.path.join(os.path.dirname(HERE), "references", rel)), text, rel)


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class DrawCommand(Tmp):
    def test_one_page_with_a_frame_for_each_form_and_a_node_for_each_cell(self):
        docs = fixture()
        cp, _ = self.lay(docs)
        out = self.path("form-function-20261115T000000Z.openflow.json")
        r = subprocess.run([sys.executable, SCRIPT, "draw", "--copy", cp, "--out", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        scene = load(out)
        self.assertEqual(scene["source_sha256"], SC.copy_sha256(cp))
        self.assertEqual(len(scene["pages"]), 1)
        page = scene["pages"][0]
        cells = [n for n in page["nodes"] if n["kind"] != "frame"]
        frames = [n for n in page["nodes"] if n["kind"] == "frame" and n["parentId"] is not None]
        self.assertEqual(len(cells), len(docs["M"][P3[1:]]["cells"]))
        self.assertEqual(len(frames), len(docs["M"][P1[1:]]["forms"]))
        self.assertEqual(page["connectors"], [])
        self.assertEqual(sorted(n["content"]["label"] for n in cells), sorted(f"{c['function_id']} {c['relation']}" for c in docs["M"][P3[1:]]["cells"]))
        root = next(n for n in page["nodes"] if n["parentId"] is None)
        for f in frames:
            self.assertLessEqual(f["transform"]["translation"]["x"] + f["size"]["width"], root["size"]["width"])
            self.assertLessEqual(f["transform"]["translation"]["y"] + f["size"]["height"], root["size"]["height"])
        r = subprocess.run([sys.executable, SCRIPT, "draw", "--copy", cp, "--out", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, "draw must refuse to overwrite")

    def test_the_drawing_hash_changes_with_the_copy(self):
        docs = fixture()
        cp1, _ = self.lay(docs)
        set_("M", P3 + "/cells/0/relation", "secondary")(docs)
        cp2, _ = self.lay(docs)
        self.assertNotEqual(SC.copy_sha256(cp1), SC.copy_sha256(cp2))


if __name__ == "__main__":
    unittest.main()
