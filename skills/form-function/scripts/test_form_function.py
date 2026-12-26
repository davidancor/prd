"""Tests for form_function.py: fixture, rule mutations, and clean-copy invariants.

Run: /usr/local/bin/python3 test_form_function.py
Contract, apply, merge-target, CLI, and draw tests live in test_form_function_contract.py.
"""
import contextlib
import copy
import io
import json
import os
import shutil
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


NO_RULE = {
    "FF.R004", "FF.R063", "FF.R167", "FF.R168", "FF.R182", "FF.R184", "FF.R187", "FF.R189", "FF.R191", "FF.R193", "FF.R195", "FF.R196", "FF.R202", "FF.R203", "FF.R205",
    "FF.R206", "FF.R207", "FF.R210", "FF.R212", "FF.R213", *(f"FF.R{n}" for n in range(214, 239)),
}
NOT_DESIGN = {f"FF.R{n}" for n in range(239, 250)}


def tag(key, **fields):
    meta = {
        "phase_number": 5, "phase_slug": "phase-5-x", "phase_name": "X", "schema_version": "v1",
        "project_id": 1, "project_name": "Parcel shop", "author": "test", "generated_at": "2026-11-15", "generator": "test",
    }
    return {
        "_schema": F.TAGS[key], "_output_path": "/x.json", "_phase_status": "complete", "metadata": meta,
        "glossary_refs": [{"phase": "p", "artifact": "a", "relationship": "sourced_from"}], **fields,
    }


def cq(s, k):
    c = {"source": "Stevens1974", "locator": "ch 3", "formula_ref": "F11"}
    return {
        "specificity": s, "coupling": k, "Q": s * (1 - k),
        "math_derivation_v2": {
            "formula": "Q = specificity * (1 - coupling)",
            "citations": [c, {**c, "source": "Bass2021"}],
            "engine": "NFREngineInterpreter",
        },
    }


def derivation(shape=(1, 1), **extra):
    return {
        "formula": "x", "kb_source": "inline", "inputs": {}, "result_kind": "matrix",
        "result_matrix": [["1"] * shape[1] for _ in range(shape[0])],
        "result_shape": list(shape), "result_is_square": shape[0] == shape[1],
        "units": "cells", "computed_value": 1, "base_confidence": 0.9, "confidence_modifiers": [], **extra,
    }


def decision(ids, score, opts=None):
    did, target, rule = ids
    value, base, final = score
    extra = dict(opts or {})
    status = extra.pop("status", "ready")
    mods = list(extra.pop("mods", ()))
    return {
        "decision_id": did, "target_field": target, "status": status, "value": value,
        "base_confidence": base, "final_confidence": final, "matched_rule_id": rule,
        "modifiers_applied": mods, "missing_inputs": [], "math_trace": "", "computed_options": [],
        "nfr_engine_contract_version": "v1", **extra,
    }


def _fixture_map():
    ffbd = {"functions": [{"id": i, "name": n, "uncertainty": u} for i, n, u in (
        ("F.1", "Store the orders", "green"), ("F.2", "Run the shipping step", "green"), ("F.3", "Summarize the results", "green"),
        ("F.1.1", "Take an order", "green"), ("F.1.2", "Check the stock", "yellow"), ("F.2.1", "Pack the parcel", "green"), ("F.3.1", "Write the summary", "green"))]}
    fns = [(f["id"], f["name"], f["uncertainty"]) for f in ffbd["functions"]]
    forms = [
        ("FR.01", "Order service", "service", ["F.1", "F.1.1", "F.2", "F.2.1"]), ("FR.02", "Order database", "store", ["F.1.2"]),
        ("FR.03", "Shipping screen", "ui", ["F.2.1"]), ("FR.04", "Mail relay", "service", ["F.1.2"]), ("FR.05", "Model gateway", "service", ["F.3", "F.3.1"]),
    ]
    cells = [
        ("F.1", "FR.01", "primary"), ("F.2", "FR.01", "primary"), ("F.3", "FR.05", "primary"), ("F.1.1", "FR.01", "primary"),
        ("F.1.2", "FR.02", "primary"), ("F.1.2", "FR.04", "fallback"), ("F.2.1", "FR.03", "primary"), ("F.2.1", "FR.01", "secondary"),
        ("F.3.1", "FR.05", "primary"),
    ]
    alt = lambda f, why="Cheaper to run and already in use": {"form_id": f, "dominance_rationale": why}
    M = {
        "_schema": F.MAP_TAG, "_output_path": "/map.json", "_upstream_refs": {"ffbd": "/f", "fmea_early": "/m", "nfrs": "/n"},
        "produced_at": "20261115T000000Z", "produced_by": "test", "system_name": "Parcel shop",
        "phase_1_form_inventory": {"phase": 1, "forms": [dict(id=i, name=n, kind=k, description=f"The {n}.", realizes_functions=r, **({"redundancy_source_fm": "FM.001"} if i == "FR.04" else {})) for i, n, k, r in forms]},
        "phase_2_function_inventory": {"phase": 2, "functions": [{"id": i, "name": n, "uncertainty": u, "source_uc": "1"} for i, n, u in fns]},
        "phase_3_concept_mapping_matrix": {"phase": 3, "cells": [{"function_id": f, "form_id": r, "relation": rel} for f, r, rel in cells]},
        "phase_4_concept_quality_scoring": {"phase": 4, "scored_cells": [{"function_id": f, "form_id": r, "concept_quality": cq(0.5, 0.2)} for f, r, _ in cells]},
        "phase_5_operand_process_catalog": {"phase": 5, "entries": [{"function_id": i, "operand": "Order", "process": "take"} for i, _, _ in fns]},
        "phase_6_concept_alternatives": {"phase": 6, "decompositions": [{"function_id": "F.1.2", "alternatives": [alt("FR.02"), alt("FR.04")]}, {"function_id": "F.2.1", "alternatives": [alt("FR.03"), alt("FR.01")]}]},
        "decision_audit": [{"decision_id": f"M5-D0{i}", "phase": p, "subject": "s", "rationale": "r", "kb_chunk_ids": ["chunk-1"] if p == 4 else []} for i, p in ((1, 1), (2, 3), (3, 4), (4, 6))],
    }
    A = {
        "forms": [{"id": i, "name": n, "kind": k, "class": "call", "parts": [], "flow_refs": []} for i, n, k, _ in forms],
        "requirements": [
            {"id": "FR-0001", "kind": "functional", "statement": "s", "functions": ["F.1.1"], "primary_form": "FR.01"},
            {"id": "FR-0002", "kind": "functional", "statement": "s", "functions": ["F.2.1"], "primary_form": "FR.03"},
            {"id": "NFR.01", "kind": "nonfunctional", "statement": "s", "functions": ["F.1.1"], "primary_form": None, "candidate_forms": ["FR.01"]},
        ],
        "cell_basis": [{"function_id": f, "form_id": r, "relation": rel, "basis": "b"} for f, r, rel in cells],
        "collaborating_paths": [{"function": "F.1.1", "form": "FR.01", "relationship": "collaborator", "rationale": "old rationale"}],
    }
    REQ = {"functional_requirements": [{"id": "FR-0001"}, {"id": "FR-0002"}], "nonfunctional_requirements": [{"id": "NFR.01"}]}
    FMEA = {"rows": [{"id": "FM.001", "candidate_mitigation": "Add a fallback mail provider"}, {"id": "FM.002", "candidate_mitigation": "Retry the call"}]}
    return {"M": M, "A": A, "FFBD": ffbd, "FMEA": FMEA, "REQ": REQ}


def _fixture_t1():
    ent = lambda oid, name, level, parent, phys, dec, rels=(): {
        "object_id": oid, "name": name, "decomposition_level": level, "parent_entity_id": parent,
        "attributes": {"size": {"states": ["small"], "category": "physical"}},
        "formal_relationships": list(rels), "is_physical": phys, "decomposability": dec,
    }
    rel = lambda t: {"target_entity_id": t, "kind": "connection", "label": "sends orders", "is_physical": False}
    return tag(
        "T1",
        form_entities=[
            ent("FORM.0", "Order system", 0, None, True, "discrete"),
            ent("FORM.1", "Order service", 1, "FORM.0", False, "integral", [rel("FORM.2"), rel("FORM.3")]),
            ent("FORM.2", "Order database", 1, "FORM.0", False, "discrete"),
            ent("FORM.3", "Shipping screen", 1, "FORM.0", False, "discrete", [rel("FORM.4")]),
            ent("FORM.4", "Mail relay", 1, "FORM.0", False, "discrete"),
            ent("FORM.1.1", "Order handler", 2, "FORM.1", False, "discrete", [rel("FORM.2")]),
        ],
        interfaces=[{"interface_id": "IFC.1", "boundary_side_entity_id": "FORM.4", "external_entity_id": "EXT.1", "formal_relationship_ref": "r1", "description": "d"}],
        accompanying_systems=[{"entity_id": "EXT.1", "name": "Carrier", "role": "Delivers the parcel"}],
        use_context_entities=[{"entity_id": "CTX.1", "name": "Warehouse", "establishes": "place"}],
    )


def _fixture_t2():
    pfn = {k: "x" for k in ("operand", "value_related_attribute", "value_related_state", "process", "instrument_form_ref", "boundary_interface_ref", "replacement_test_answer")}
    pfn.update(operand="Parcel", instrument_form_ref="FORM.1", boundary_interface_ref="IFC.1")
    prs = ["PR.1", "PR.2", "PR.3", "PR.4"]
    return tag(
        "T2", primary_external_function=pfn, secondary_external_functions=[],
        internal_functions=[{"function_id": p, "process": "do", "operand": "Order", "instrument_form_ref": "FORM.1", "blueprint_ref": "none"} for p in prs],
        functional_interactions=[
            {"interaction_id": "INT.1", "from_process_id": "PR.1", "to_process_id": "PR.2", "shared_operand": "Order", "relationship": "create", "interaction_kind": "data"},
            {"interaction_id": "INT.2", "from_process_id": "PR.1", "to_process_id": "PR.3", "shared_operand": "Order", "relationship": "affect", "interaction_kind": "control"},
        ],
        po_array=[
            {"process_id": "PR.1", "cells": {"Order": "c'", "Parcel": "none"}}, {"process_id": "PR.2", "cells": {"Order": "a", "Parcel": "c'"}},
            {"process_id": "PR.3", "cells": {"Order": "I", "Parcel": "none"}}, {"process_id": "PR.4", "cells": {"Order": "none", "Parcel": "a"}},
        ],
        po_array_derivation=derivation((4, 2)),
        value_pathway=[
            {"step_index": 0, "process_id": "PR.1", "operand_id": "Order", "relationship": "create"},
            {"step_index": 1, "process_id": "PR.2", "operand_id": "Parcel", "relationship": "create"},
        ],
    )


def _fixture_t3():
    prs = ["PR.1", "PR.2", "PR.3", "PR.4"]
    forms_for = {"PR.1": "FORM.1", "PR.2": "FORM.2", "PR.3": "FORM.3", "PR.4": "FORM.4"}
    dsm = {k: {} for k in F.BLOCK_KINDS}
    dsm["pp"], dsm["oo"], dsm["ff"] = {"P1": {"P2": "1"}}, {"O1": {"O2": "1"}}, {"F1": {"F2": "1"}}
    return tag(
        "T3",
        form_function_maps=[{"map_id": f"MAP.{p}", "process_id": p, "instrument_form_ids": [forms_for[p]], "operand_id": "Order",
                             "mapping_cardinality": "one_to_one_same_operand", "pattern_statement": "q", "structure_exception": "none"} for p in prs],
        architecture_layers={"value_operands": ["Order"], "value_processes": ["PR.1"], "value_instruments": ["FORM.1"],
                             "supporting_processes": [["PR.3"]], "supporting_instruments": [["FORM.3"]]},
        non_idealities=[{"kind": "moving", "description": "d", "added_operand_ids": [], "added_process_ids": [], "added_form_ids": []}],
        interfaces=[{"interface_id": "IFC.1", "passing_operand_id": "Parcel", "passing_process_id": "PR.4", "self_instrument_id": "FORM.4",
                     "context_instrument_id": "EXT.1", "interface_kind": "compatible"}],
        operational_behavior={"operator": {"kind": "active", "role_description": "Clerk"}, "sequence": ["PR.1", "PR.2"], "parallel_threads": [],
                              "clock_time_critical": False, "timing_constraints": []},
        full_dsm=dsm,
        full_dsm_block_derivations=[{"block_kind": k, "derivation": derivation(formula=F.DSM_FORMULA, kb_source="inline", kb_section="block matrix", validation_needed=True)}
                                    for k in F.BLOCK_KINDS],
        dsm_projection_chain_derivation={"formula": "chain of pp po pf op oo of fp fo ff", "kb_source": "inline", "inputs": {}, "units": "none",
                                         "computed_value": 9, "base_confidence": 0.9, "confidence_modifiers": []},
        operand_interactions=[{"category": "information", "sub_category": "signal", "interaction": "data"}],
        form_count_ratio=0.5,
    )


def _fixture_t4_t5():
    T4 = tag(
        "T4",
        solution_neutral_function={"beneficiary": "b", "need": "n", "solution_neutral_operand": "o", "benefit_related_attribute": "a",
                                   "solution_neutral_process": "Move", "intent_statement": "i"},
        concepts=[{"concept_id": f"C.{n}", "specific_operand": "Parcel", "specific_process": "Carry by van", "specific_instrument": "Van",
                   "operand_specialization_kind": "part_of", "process_specialization_kind": "type_of_process",
                   "concept_naming_convention": "operand_process_instrument", "concept_name": "Parcel carried by van", "source_process_id": f"PR.{n}"}
                  for n in (1, 2, 3, 4)],
        morphological_matrix={"internal_processes": ["PR.1", "PR.2"], "instruments_per_process": {"PR.1": ["FORM.1", "FORM.2"], "PR.2": ["FORM.2"]},
                              "integrated_concepts": [{"concept_name": "A", "selections": {"PR.1": "FORM.1"}, "aggregate_rationale": "r"},
                                                      {"concept_name": "B", "selections": {"PR.1": "FORM.2"}, "aggregate_rationale": "r"}]},
        hierarchy_up={"level_name": "Retail", "functional_intent": "Sell goods"},
        hierarchy_down={"level_name": "Van", "functional_intent": "Carry"},
        concept_of_operations={"sequence": ["Order placed", "Parcel shipped"], "operator_actions": [{"actor": "Clerk", "action": "Pack", "step_index": 0}],
                               "coordinated_systems": ["Carrier"], "good_or_service": "service", "ownership_inversion_note": "The carrier owns the van"},
    )
    cl = {"cluster_name": "A", "entity_ids": ["PR.1"]}
    T5 = tag(
        "T5",
        synthesis_question_coverage=[{"question_id": f"Q{n}", "phase_source": "phase-4", "field_reference": "x", "awaiting_input": False} for n in range(20)],
        level_1_expansions=[{"expansion_id": "X1", "source_concept_id": "C.1", "inherited_intent": "i", "decomposition_level": 1,
                             "level_1_internal_processes": ["PR.1"], "level_1_form_decomposition": ["FORM.1"], "interfaces": ["IFC.1"]}],
        level_2_expansions=[{"expansion_id": "X2", "source_process_id": "PR.1", "inherited_intent": "i", "decomposition_level": 2,
                             "level_2_internal_processes": ["PR.1.1"]}],
        clustering_analysis={"basis": "process_centric", "representation": {"matrix_source": "po", "cell_suppression_applied": True}, "algorithm": "thebeau",
                             "algorithm_reference": "Thebeau 2001", "clusters": [cl],
                             "time_based_vs_coupling_comparison": {"first_attempt_clusters": [cl], "coupling_attempt_clusters": [cl],
                                                                    "chosen": "coupling_based", "chosen_rationale": "fewer links"}},
        modularization_review_state="approved",
    )
    return {"T4": T4, "T5": T5}


def _fixture_engine():
    ds = [
        decision(("ff_F_1", "form_function_map[F.1].chosen_form", "persistence_relational_default"), ("Postgres (Supabase)", 0.93, 0.93)),
        decision(("ff_F_2", "form_function_map[F.2].chosen_form", "compute_container"), ("Cloud Run (gen2)", 0.92, 0.92)),
        decision(("ff_F_3", "form_function_map[F.3].chosen_form", "llm_anthropic_default"), ("Anthropic Claude Sonnet 4.5", 0.93, 0.97),
                 {"mods": [{"modifier": "cross_story_agreement", "delta": 0.04}]}),
        decision(("morpho_persistence_count_alternatives", "morphological_matrix[persistence].alternative_count", "morpho_persist_default"),
                 (None, 0.78, 0.68), {"status": "needs_user_input", "mods": [{"modifier": "rule_default_branch", "delta": -0.1}], "units": "alternatives"}),
        decision(("morpho_compute_count_alternatives", "morphological_matrix[compute].alternative_count", "morpho_compute_container"),
                 (4, 0.91, 0.91), {"units": "alternatives"}),
        decision(("morpho_total_combinations", "morphological_matrix.total_combinations", "morpho_total_default"),
                 (None, 0.84, 0.79), {"status": "needs_user_input", "mods": [{"modifier": "rule_default_branch", "delta": -0.05}], "units": "combinations"}),
    ]
    fa = {
        d["target_field"]: {
            "value": d["value"], "confidence": d["final_confidence"], "status": d["status"],
            "matched_rule_id": d["matched_rule_id"], "grounding": "final",
        }
        for d in ds[:3]
    }
    E = {
        "_schema": F.TAGS["E"], "_output_path": "runtime://x",
        "engine_evaluation": {"story_id": "m5-form-function", "story_version": "1.0.0", "decisions": ds,
                              "ready_count": 4, "needs_input_count": 2, "total": 6, "errors": []},
        "payload": {"form_assignments": fa, "scale_tier": "low", "archetype": "b2b_saas", "m5p5_candidates": [], "m5p5_excluded": [],
                    "injected_alt_set": [{"alternative_id": "a1", "name": "T3 stack", "source": "starter_stack"}]},
    }
    with open(os.path.join(F.ENGINE_DIR, "templates", "m5-form-classes.json"), encoding="utf-8") as fh:
        TPL = json.load(fh)
    return {"E": E, "TPL": TPL}


def fixture():
    """Every document of a clean copy, by a short key."""
    return {**_fixture_map(), "T1": _fixture_t1(), "T2": _fixture_t2(), "T3": _fixture_t3(), **_fixture_t4_t5(), **_fixture_engine()}


STAMP = "20261115T000000Z"
NAMES = {
    "M": f"form-function-map-v1-{STAMP}.json", "A": f"requirement-allocation-{STAMP}.json",
    "T1": f"phase-1-form-taxonomy-{STAMP}.json", "T2": f"phase-2-function-taxonomy-{STAMP}.json",
    "T3": f"phase-3-form-function-concept-{STAMP}.json", "T4": f"phase-4-solution-neutral-concept-{STAMP}.json",
    "T5": f"phase-5-concept-expansion-{STAMP}.json", "E": f"form-function-runtime-envelope-{STAMP}.json",
    "TPL": "m5-form-classes.json", "EFF": "stage-effects.json",
}
UP = {
    "FFBD": ("ffbd", f"ffbd-v1-{STAMP}.json"),
    "FMEA": ("fmea", f"fmea-spec-{STAMP}.json"),
    "REQ": ("requirements", f"requirements-{STAMP}.json"),
}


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


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def status(report, rid):
    """fail or pass for a rule, counting the baseline twin of a record rule."""
    rules = {r["rule_id"]: r for r in report["rules"]}
    mine = [rules[k] for k in (rid, rid + ".baseline") if k in rules]
    if not mine:
        return "absent"
    if any(r.get("not_run") for r in mine):
        return "not_run"
    return "fail" if any(r["status"] == "fail" for r in mine) else "pass"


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
                with open(os.path.join(cp, name), "w", encoding="utf-8") as fh:
                    json.dump(docs[key], fh)
        with open(os.path.join(cp, "merge-provenance.json"), "w", encoding="utf-8") as fh:
            json.dump({"_schema": "prd.change-merge.v1", "stage": "form-function", "change_records": list(changed)}, fh)
        flags = []
        for key, (stage, name) in UP.items():
            if key in docs:
                up = self.path(f"up{self.n}-{stage}")
                os.makedirs(up)
                with open(os.path.join(up, name), "w", encoding="utf-8") as fh:
                    json.dump(docs[key], fh)
                flags += ["--upstream", f"{stage}={up}"]
        return cp, flags

    def check(self, docs, changed=()):
        cp, flags = self.lay(docs, changed)
        report = self.path(f"report{self.n}.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = SC.run(F.SPEC, ["check", "--copy", cp, "--report", report, *flags])
        return code, (load(report) if os.path.exists(report) else None), out.getvalue()


P1, P2, P3, P4, P5, P6 = F.P1, F.P2, F.P3, F.P4, F.P5, F.P6
SC0 = P4 + "/scored_cells/0/concept_quality"
CIT = SC0 + "/math_derivation_v2/citations"
bad_matrix = lambda **kw: set_("T2", "/po_array_derivation", {**derivation((4, 2)), **kw})
dsm_cross = many(set_("T3", "/full_dsm", {**{k: {} for k in F.BLOCK_KINDS}, "po": {"P1": {"O1": "1"}}, "pf": {"P1": {"F1": "1"}}, "of": {"O1": {"F1": "1"}}}))
extra_decision = lambda rule, value, base, final: push(
    "E", "/engine_evaluation/decisions", decision(("ff_F_9", "form_function_map[F.9].chosen_form", rule), (value, base, final))
)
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
    "FF.R150": set_("E", "/engine_evaluation/decisions/0/value", "Redis"),
    "FF.R151": set_("E", "/engine_evaluation/decisions/1/value", "x"),
    "FF.R152": set_("E", "/engine_evaluation/decisions/2/value", "x"),
    "FF.R153": set_("E", "/engine_evaluation/decisions/0/missing_inputs", ["scale_tier"]),
    "FF.R154": set_("E", "/engine_evaluation/decisions/0/modifiers_applied", [{"modifier": "bogus", "delta": 0.1}]),
    "FF.R155": set_("E", "/engine_evaluation/decisions/1/final_confidence", 0.5),
    "FF.R156": set_("E", "/engine_evaluation/decisions/2/final_confidence", 0.99),
    "FF.R157": set_("E", "/engine_evaluation/decisions/0/final_confidence", 0.5),
    "FF.R158": many(
        set_("E", "/engine_evaluation/decisions/3/status", "ready"), set_("E", "/engine_evaluation/decisions/3/final_confidence", 0.9),
        set_("E", "/engine_evaluation/decisions/3/modifiers_applied", []), set_("E", "/engine_evaluation/decisions/3/base_confidence", 0.78),
        set_("E", "/engine_evaluation/decisions/3/value", 9),
    ),
    "FF.R159": set_("E", "/engine_evaluation/decisions/4/value", 9),
    "FF.R160": many(
        set_("E", "/engine_evaluation/decisions/5/status", "ready"), set_("E", "/engine_evaluation/decisions/5/final_confidence", 0.9),
        set_("E", "/engine_evaluation/decisions/5/modifiers_applied", []), set_("E", "/engine_evaluation/decisions/5/base_confidence", 0.84),
        set_("E", "/engine_evaluation/decisions/5/value", 9),
    ),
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
    "FF.R176": extra_decision("persistence_vector_rag", "Postgres (Supabase)", 0.88, 0.88),
    "FF.R177": extra_decision("interface_async", "x", 0.88, 0.88),
    "FF.R178": extra_decision("standard_default", "x", 0.7, 0.6),
    "FF.R179": del_("TPL", "/classes/persistence/fallback"),
    "FF.R180": del_("T1", "/form_entities/4"),
    "FF.R181": del_("T1", "/form_entities/5"),
    "FF.R183": set_("T1", "/form_entities/5/decomposition_level", 4),
    "FF.R185": many(
        push("T1", "/form_entities/4/formal_relationships", {"target_entity_id": "EXT.1", "kind": "connection", "label": "x", "is_physical": False}),
        set_("T1", "/interfaces", []),
    ),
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
            _code, rep, out = self.check(docs)
            if rep is None:
                failures.append((rid, "no report", out[-200:]))
                continue
            got = status(rep, rid)
            if got != "fail":
                failures.append((rid, got))
        self.assertEqual(failures, [])

    def test_every_registered_rule_has_a_mutation(self):
        self.assertEqual(sorted(set(F.RULES) - set(MUT)), [])


if __name__ == "__main__":
    unittest.main()
