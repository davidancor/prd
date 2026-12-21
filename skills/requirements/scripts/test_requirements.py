"""Tests for requirements.py. Run: /usr/local/bin/python3 test_requirements.py

One small clean fixture, in c1v shape, passes every rule. Each rule has one mutation that breaks the fixture in the one way the
rule forbids. The tests read no file outside this repository, and pass from any checkout path.
"""
import copy
import glob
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
SCRIPT = os.path.join(HERE, "requirements.py")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
import requirements as R  # noqa: E402
import stage_contract as SC  # noqa: E402

REQ_NAME = "requirements-20261115T000000Z.json"
CON_NAME = "constants-20261115T000000Z.json"
FLOWS_NAME = "data-flows-v1-2026-11-12.json"
UCB_NAME = "use-case-behaviors-20261113T053557Z.json"
ENG_NAME = "engine-evaluation-20261115T000000Z.json"

TEMPLATE_FIELDS = ["project_name", "document_id", "document_type", "status", "last_update", "target_release", "confidentiality",
                   "created_date", "target_release_2", "author", "approvers", "stakeholders", "supersedes", "linked_ticket",
                   "parent_okr", "regulatory_refs"]


def metadata(number, slug):
    m = {"phase_number": number, "phase_slug": slug, "phase_name": f"Phase {number}", "schema_version": "1.0.0", "project_id": 1,
         "project_name": "Parcel shop", "author": "test", "generated_at": "2026-11-15T00:00:00Z", "generator": "test@0.1.0", "revision": 0}
    m.update({k: "x" for k in TEMPLATE_FIELDS if k not in m})
    return m


def envelope(schema, number, slug, status="complete"):
    return {"_schema": schema, "_output_path": f"m2/{slug}.json", "_phase_status": status, "metadata": metadata(number, slug)}


def ref(artifact, relationship="sourced_from"):
    return {"phase": "phase-5-ucbd-step-flow", "artifact": artifact, "relationship": relationship}


def row_extras():
    return {"audit_pass": True, "violations": [], "delve_notes": [], "rewrite_history": []}


def engine_decision(did, field, rule_id, value, base, units=None, modifiers=()):
    final = min(1, base + sum(m["delta"] for m in modifiers))
    d = {"decision_id": did, "target_field": field, "status": "ready", "value": value, "base_confidence": base,
         "matched_rule_id": rule_id, "inputs_used": {"user_type": {"value": "enterprise_app", "source": "module-0"}},
         "modifiers_applied": list(modifiers), "final_confidence": final, "auto_filled": True, "needs_user_input": False,
         "math_trace": f"base {base}, final {final}", "missing_inputs": [], "computed_options": []}
    if units:
        d["units"] = units
    return d


def needs_goals():
    crit = lambda k: {"key": k, "satisfied": True, "evidence": "e"}
    keys = ["addresses_need", "achievable_with_budget", "measurable", "tradable_under_constraint", "agreed_among_stakeholders"]
    return {**envelope("module-2.requirements-needs-goals.v1", 2, "requirements-needs-goals"),
            "beneficiaries": [{"beneficiary_id": "B1", "label": "Owner", "value_proposition": "faster plans", "is_charitable": False}],
            "stakeholders": [{"stakeholder_id": "S1", "label": "Owner", "category": "beneficiary", "rationale": "r", "beneficiary_id": "B1"},
                             {"stakeholder_id": "S2", "label": "Operator", "category": "problem_stakeholder", "rationale": "r"}],
            "needs": [{"need_id": "N1", "label": "Plan", "stakeholder_ids": ["S1"], "kano": "must_have", "kano_category": "must_have",
                       "sn_triad": {"operand": "o", "attribute": "a", "process": "p"}, "expressed": True, "latent": False,
                       "interpreted": True, "prioritized": False, "dimensions_count": 6, "raw_quote": "q",
                       "dimensions": {k: 0.5 for k in ["benefit_intensity", "detriment", "urgency", "awareness", "coupling",
                                                       "supply_availability"]}}],
            "value_flows": [{"flow_id": "VF1", "from_stakeholder_id": "S1", "to_stakeholder_id": "S2", "kind": "value", "description": "d", "weight": 0.5},
                            {"flow_id": "VF2", "from_stakeholder_id": "S2", "to_stakeholder_id": "S1", "kind": "service", "description": "d", "weight": 0.5}],
            "value_loops": [{"loop_id": "VL1", "flow_ids": ["VF1", "VF2"], "loop_weight_product": 0.25, "closed": True, "rationale": "r",
                             "path": ["S1", "S2", "S1"], "closes_at_stakeholder_id": "S1"}],
            "goals": [{"goal_id": "G1", "label": "Plan goals", "statement": "s", "criteria": [crit(k) for k in keys], "tradable": True,
                       "overspecification_check": True, "inconsistent_with": [], "source_need_ids": ["N1"]}],
            "problem_statement": {"statement": "Owners cannot plan a period within one working day.", "f16_numeric_grounding": True,
                                  "numeric_anchors": ["one working day"], "rationale": "r", "is_solution_neutral": True},
            "method_refs": []}


def fixture():
    """name -> document. Everything is in c1v shape. The `id` field is the merged-copy element ID."""
    fr1 = {"id": "FR-1", "req_id": "UC01.R01", "text": "The system shall record each goal with its metric.",
           "requirement_class": "functional", "source_ucbd": ref("UC01.S02"), "also_appears_in": [],
           "abstract_function_name": "record_goal", **row_extras(), "fix_applied": "none"}
    fr2 = {"id": "FR-2", "req_id": "UC01.R02", "text": "The system shall answer each goal request within RESPONSE_BUDGET_MS.",
           "requirement_class": "performance", "source_ucbd": ref("UC01.S03"), "also_appears_in": [ref("UC02.S01", "also_appears_in")],
           "abstract_function_name": "answer_goal_request", **row_extras(),
           "math_derivation": {"formula": "Little law, L = lambda x W", "inputs": {"lambda": 2, "W": 3}, "kb_source": "inline", "result": 6},
           "derived_from": {"type": "functional_requirement", "ref": "UC01.R01"}}
    nfr = lambda n, rc, text, df, target, field, tv: {
        "id": f"NFR-{n}", "req_id": f"NFR.0{n}", "text": text, "requirement_class": rc, "derived_from": df,
        "target_value": tv, "verification_method": "test", "rationale": "The upstream demand.", "status": "Final",
        "engine_target_field": field, **row_extras()}
    nfrs = [nfr(1, "performance", "The system shall complete a scoped request within RESPONSE_BUDGET_MS.", {"type": "data_flow", "ref": "DE.01"},
                None, "nfr.p95_latency_ms", {"value": 500, "unit": "ms", "constant_ref": "RESPONSE_BUDGET_MS"}),
            nfr(2, "capacity", "The system shall serve THROUGHPUT_TARGET_QPS requests each second.", {"type": "fmea", "ref": "FM.01"},
                None, "nfr.throughput_qps", {"value": 50, "unit": "qps", "constant_ref": "THROUGHPUT_TARGET_QPS"}),
            nfr(3, "reliability", "The system shall keep availability at AVAILABILITY_TARGET.", {"type": "functional_requirement", "ref": "UC01.R01"},
                None, "nfr.availability_target", {"value": "99.95%", "unit": "percent", "constant_ref": "AVAILABILITY_TARGET"})]
    for n in nfrs:
        n.pop("math_derivation", None)

    def par(n, name, value, unit, rc, refs, text, **more):
        p = {"id": f"PAR-{n}", "req_id": f"CC.R0{n}", "text": text, "requirement_class": rc, "constant_name": name, "value": value,
             "unit": unit, "estimate_final": "Estimate", "date_update": "2026-11-15", "final_date": "", "source": "Owner ruling",
             "owned_by": "Engineering Lead", "notes": "Starting point.", "referenced_by": refs, "needs_user_input": True}
        p.update(more)
        return p
    pars = [par(1, "RESPONSE_BUDGET_MS", 500, "ms", "performance", ["UC01.R02", "NFR.01"], "Latency target.",
                math_derivation={"formula": "owner starting point", "inputs": {}, "kb_source": "inline"},
                software_arch_decision={"ref": "api_design", "rationale": "A sync budget.", "tradeoffs": [], "alternatives_rejected": []}),
            par(2, "THROUGHPUT_TARGET_QPS", 50, "qps", "functional", ["NFR.02"], "Throughput target."),
            par(3, "AVAILABILITY_TARGET", "99.95%", "percent", "functional", ["NFR.03"], "Availability target.")]
    req = {**envelope("module-2.phase-6-requirements-table.v1", 6, "requirements-table"),
           "audit_rule_set_version": "1.0", "coverage_score": 1, "uncovered_ucs": [],
           "coverage_math": {"formula": "covered_uc / total_uc", "inputs": {"covered_uc": 2, "total_uc": 2}, "kb_source": "inline", "result": 1},
           "retired_indexes": [{"index": "UC01.R09", "reason": "Split by rule 3."}],
           "functional_requirements": [fr1, fr2], "nonfunctional_requirements": nfrs, "rows": [fr1, fr2], "nfrs": list(nfrs)}
    con = {**envelope("module-2.phase-8-constants-table.v1", 8, "constants-table", "in_progress"),
           "constants_namespace": "M2.NFR", "status": "ok", "conflicts_detected": [], "parameters": pars}
    decisions = [
        engine_decision("nfr_p95_latency_target", "nfr.p95_latency_ms", "nfr_lat_enterprise_sync", 500, 0.91, "ms",
                        [{"modifier": "user_explicitly_stated_value_exists", "delta": 0.07}]),
        engine_decision("nfr_throughput_qps", "nfr.throughput_qps", "nfr_qps_low", 50, 0.90, "qps"),
        engine_decision("nfr_availability_target", "nfr.availability_target", "nfr_avail_enterprise_pii", "99.95%", 0.92),
        engine_decision("constants_pii_retention_days", "constants.pii_retention_days", "const_retention_gdpr", 730, 0.94, "days"),
        engine_decision("constants_session_ttl_minutes", "constants.session_ttl_minutes", "const_ttl_enterprise_pii", 30, 0.92, "minutes"),
        engine_decision("constants_rate_limit_per_min", "constants.rate_limit_per_min", "const_rate_consumer", 100, 0.91, "rpm")]
    docs = {
        REQ_NAME: req, CON_NAME: con,
        "decisions-20261115T000000Z.json": [{"id": "DEC-1", "name": "Latency", "question": "Which latency?", "status": "accepted"}],
        ENG_NAME: {"engine_evaluation": {"decisions": decisions, "total": 6, "ready_count": 6, "needs_input_count": 0, "errors": []}},
        "ingest-phase0.json": {**envelope("module-2.phase-0-ingest.v1", 0, "phase-0-ingest"), "intake_summary": "A shop that ships parcels.",
                               "carried_constants": [{"name": "COMPLIANCE_REGIME", "value": "SOC2"}]},
        "context-summary.json": {"_schema": "system_context_summary.v1", "system_name": "Parcel shop", "system_description": "Ships parcels.",
                                 "boundary": {"the_system": "Parcel shop", "external_actors": [{"name": "Customer", "type": "human"}]},
                                 "use_cases": [{"id": "UC01", "name": "Set goals", "source": "Module 1"}],
                                 "scope_tree_functions": ["record_goal"], "hard_constraints": ["Must run on AWS"]},
        "final-review.json": {**envelope("module-2.phase-12-final-review.v1", 12, "phase-12-final-review"), "verdict": "approved_with_notes",
                              "verdict_rationale": "Ready with two notes.", "reviewer": "test", "reviewed_at": "2026-11-15T10:00:00Z",
                              "review_flags": [{"flag_id": "RF-01", "severity": "warn", "message": "m", "target": ref("UC01.R01", "refines"),
                                                "suggested_fix": "x"}]},
        "review-file.json": {"_schema": "module_2_final_review.v1", "checklist_results": {"block_3_requirements": {"passed": 12, "failed": 0}},
                             "failures": [], "deliverable_inventory": {"requirements_table": "requirements_table.json"},
                             "metrics": {"total_requirements": 5}, "ready_for_module_3": True},
        "handoff-packet.json": {**envelope("module-2.phase-12-ffbd-handoff.v1", 12, "phase-12-ffbd-handoff"), "uc_id": "UC01",
                                "operational_primitives": {
                                    **{k: {"value": 3, "unit": u, "math_derivation": {"formula": "count", "inputs": {}, "kb_source": "inline"}}
                                       for k, u in (("actions_per_uc", "actions"), ("bytes_in_per_action", "bytes"),
                                                    ("bytes_out_per_action", "bytes"), ("freq_per_dau", "events/day"))},
                                    "session_shape": {"duration_s": 60, "actions_count": 4, "burstiness": "steady", "think_time_s": 2},
                                    "data_objects": [{"name": "Goal", "avg_size_bytes": 200, "persistence": "durable"}]}},
        "handoff-file.json": {"_schema": "ffbd_handoff.v1", "functions": [
            {"name": "record_goal", "description_hint": "h", "source_requirements": ["UC01.R01"], "appears_in_use_cases": ["UC01"]}],
            "use_case_flows": [{"use_case_id": "UC01", "use_case_name": "Set goals", "function_sequence": ["record_goal"],
                                "branching": [{"after_function": "record_goal", "branches": [{"guard": "ok", "next_function": "record_goal"}]}]}],
            "cross_cutting_concerns": [{"index": "CC.R01", "name": "audit_protected_action", "description": "Record an audit log."}]},
        "delving-report.json": {"_schema": "delving_report.v1", "contractor_test_gaps": [
            {"original_scenario": "s", "gap": "g", "new_requirements": ["UC01.R02"]}], "lens_gaps": [], "category_gaps": [],
            "new_requirements_added": [], "new_constants_needed": [], "ucbd_updates_needed": []},
        "needs-goals.json": needs_goals(),
    }
    return docs


def upstream():
    flows = {"entries": [{"id": "DE.01", "pii_class": "direct", "criticality": "high"}, {"id": "DE.02", "pii_class": "none", "criticality": "low"}]}
    steps = [{"id": "S01", "actor": "Owner", "action": "States goals."},
             {"id": "S02", "actor": "The System", "action": "The system shall record each goal with its metric."},
             {"id": "S03", "actor": "The System", "action": "The system shall answer each goal request within RESPONSE_BUDGET_MS."}]
    return {"data-flows": {FLOWS_NAME: flows}, "use-case-behavior": {UCB_NAME: {"records": [{"id": "p02-uc01", "steps": steps}]}}}


class Fx:
    """A fixture that a test may break. fr(i), nfr(i), par(i) give the live record."""

    def __init__(self):
        self.docs, self.up = fixture(), upstream()

    @property
    def req(self):
        return self.docs[REQ_NAME]

    @property
    def con(self):
        return self.docs[CON_NAME]

    def fr(self, i):
        return self.req["functional_requirements"][i]

    def nfr(self, i):
        return self.req["nonfunctional_requirements"][i]

    def par(self, i):
        return self.con["parameters"][i]

    def engine(self, field):
        return next(d for d in self.docs[ENG_NAME]["engine_evaluation"]["decisions"] if d["target_field"] == field)

    def sync(self):
        """Rows and nfrs are the c1v names for the two lists. Keep them equal to the merge-target lists."""
        self.req["rows"] = self.req["functional_requirements"]
        self.req["nfrs"] = self.req["nonfunctional_requirements"]


def outcome(fx, rid):
    """('pass'|'fail'|'not_run', items) of one rule on a fixture, without writing a report."""
    ctx = R.Ctx(copy.deepcopy(fx.docs), {}, copy.deepcopy(fx.up))
    try:
        items = R.RULES[rid](ctx)
    except R.NotRun as e:
        return "not_run", [str(e)]
    return ("fail" if items else "pass"), items


MUTATIONS = {}


def load(path):
    with open(path) as f:
        return json.load(f)


def mut(rid, fn):
    MUTATIONS[rid] = fn


def setkey(obj, key, value):
    obj[key] = value


def delkey(obj, key):
    del obj[key]


P = "REQ.R"
# batch 1: R001 to R031
mut(P + "001", lambda fx: delkey(fx.req, "_schema"))
mut(P + "002", lambda fx: setkey(fx.con, "_phase_status", "done"))
mut(P + "003", lambda fx: delkey(fx.req["metadata"], "phase_slug"))
mut(P + "004", lambda fx: setkey(fx.req["metadata"], "phase_number", 13))
mut(P + "005", lambda fx: setkey(fx.req["metadata"], "project_id", "one"))
mut(P + "006", lambda fx: setkey(fx.con["metadata"], "revision", -1))
mut(P + "007", lambda fx: setkey(fx.req, "_insertions", [{"phase_slug": "x"}]))
mut(P + "009", lambda fx: setkey(fx.docs["ingest-phase0.json"], "intake_summary", 5))
mut(P + "010", lambda fx: setkey(fx.docs["ingest-phase0.json"], "carried_constants", [{"name": "X"}]))
mut(P + "011", lambda fx: setkey(fx.docs["ingest-phase0.json"], "carried_constants", [{"name": "lower_case", "value": 1}]))
mut(P + "012", lambda fx: setkey(fx.fr(0), "req_id", "FR-1"))
mut(P + "013", lambda fx: setkey(fx.fr(0), "text", 5))
mut(P + "014", lambda fx: setkey(fx.fr(0), "requirement_class", "fast"))
mut(P + "015", lambda fx: setkey(fx.fr(0), "source_ucbd", "UC01"))
mut(P + "016", lambda fx: delkey(fx.fr(0)["source_ucbd"], "phase"))
mut(P + "017", lambda fx: setkey(fx.fr(0)["source_ucbd"], "relationship", "copied_from"))
mut(P + "018", lambda fx: setkey(fx.fr(0), "also_appears_in", "UC02"))
mut(P + "019", lambda fx: setkey(fx.fr(0), "math_derivation", "L = lambda x W"))
mut(P + "020", lambda fx: setkey(fx.fr(1), "math_derivation", {"formula": "f", "inputs": {}}))
mut(P + "021", lambda fx: setkey(fx.fr(1), "derived_from", {"type": "interface", "ref": "IF-01"}))
mut(P + "022", lambda fx: setkey(fx.nfr(1), "derived_from", {"type": "fmea", "ref": "FM.1"}))
mut(P + "023", lambda fx: setkey(fx.nfr(0), "derived_from", {"type": "data_flow", "ref": "DE.1"}))
mut(P + "024", lambda fx: setkey(fx.nfr(2), "derived_from", {"type": "functional_requirement", "ref": "FR-0001"}))
mut(P + "025", lambda fx: setkey(fx.nfr(2), "derived_from", {"functional_requirements": ["UC01.R01"], "fmea": ["FM.01"]}))
mut(P + "026", lambda fx: delkey(fx.fr(1), "math_derivation"))
mut(P + "027", lambda fx: fx.fr(1)["math_derivation"].update(result=7))
mut(P + "028", lambda fx: setkey(fx.fr(0), "math_derivation", {"formula": "series availability", "inputs": {"componentAvailabilities": "0.9,0.9"},
                                                               "kb_source": "inline", "result": 0.5}))
mut(P + "029", lambda fx: setkey(fx.fr(0), "math_derivation", {"formula": "parallel availability", "inputs": {"componentAvailabilities": "0.9,0.9"},
                                                               "kb_source": "inline", "result": 0.5}))
mut(P + "031", lambda fx: delkey(fx.req, "rows"))

# batch 2: R032 to R063
mut(P + "032", lambda fx: setkey(fx.nfr(0), "req_id", "NFR-001"))
mut(P + "033", lambda fx: setkey(fx.nfr(0), "text", ""))
mut(P + "034", lambda fx: setkey(fx.nfr(0), "requirement_class", "integrity"))
mut(P + "035", lambda fx: delkey(fx.nfr(0), "derived_from"))
mut(P + "036", lambda fx: setkey(fx.nfr(0), "target_value", {"unit": "ms"}))
mut(P + "037", lambda fx: fx.nfr(0)["target_value"].update(constant_ref="NO_SUCH_CONSTANT"))
mut(P + "038", lambda fx: delkey(fx.nfr(0), "verification_method"))
mut(P + "039", lambda fx: setkey(fx.nfr(0), "rationale", ""))
mut(P + "040", lambda fx: setkey(fx.nfr(0), "status", "settled"))
mut(P + "041", lambda fx: setkey(fx.nfr(0), "supersedes_v2", 5))
mut(P + "042", lambda fx: setkey(fx.nfr(0), "engine_target_field", 5))
mut(P + "043", lambda fx: delkey(fx.req, "nfrs"))
mut(P + "044", lambda fx: setkey(fx.nfr(0), "engine_target_field", "nfr.unknown_target"))
mut(P + "045", lambda fx: delkey(fx.nfr(0), "target_value"))
mut(P + "046", lambda fx: fx.nfr(0)["target_value"].update(value=600))
mut(P + "047", lambda fx: setkey(fx.par(0), "constant_name", "lower_case"))
mut(P + "048", lambda fx: setkey(fx.par(0), "value", {"p95_ms": 2000}))
mut(P + "049", lambda fx: setkey(fx.par(0), "unit", 5))
mut(P + "050", lambda fx: setkey(fx.par(0), "software_arch_decision", "caching"))
mut(P + "051", lambda fx: setkey(fx.par(0), "software_arch_decision", {"ref": "bogus", "rationale": "r"}))
mut(P + "052", lambda fx: delkey(fx.con, "constants_namespace"))
mut(P + "053", lambda fx: delkey(fx.par(1), "req_id"))
mut(P + "054", lambda fx: setkey(fx.fr(0), "audit_pass", False))
mut(P + "055", lambda fx: setkey(fx.fr(0), "violations", [{"rule_id": 1}]))
mut(P + "056", lambda fx: setkey(fx.fr(0), "violations", [{"rule_id": "R-TESTABLE-001", "severity": "fatal", "message": "m"}]))
mut(P + "057", lambda fx: delkey(fx.req, "audit_rule_set_version"))
mut(P + "058", lambda fx: setkey(fx.fr(0), "fix_applied", 5))
mut(P + "059", lambda fx: setkey(fx.fr(0), "delve_notes", "a note"))
mut(P + "060", lambda fx: delkey(fx.req, "coverage_score"))
mut(P + "061", lambda fx: setkey(fx.req, "coverage_score", 1.5))
mut(P + "062", lambda fx: delkey(fx.req, "coverage_math"))
mut(P + "063", lambda fx: setkey(fx.req, "uncovered_ucs", "UC01"))

# batch 3: R064 to R078, R101 to R116
FINAL_NAME, PACKET_NAME = "final-review.json", "handoff-packet.json"
prim = lambda fx, k: fx.docs[PACKET_NAME]["operational_primitives"][k]
shape = lambda fx: fx.docs[PACKET_NAME]["operational_primitives"]["session_shape"]
mut(P + "064", lambda fx: setkey(fx.docs[FINAL_NAME], "verdict", "maybe"))
mut(P + "065", lambda fx: delkey(fx.docs[FINAL_NAME], "verdict_rationale"))
mut(P + "066", lambda fx: setkey(fx.docs[FINAL_NAME], "review_flags", [{"flag_id": 1}]))
mut(P + "067", lambda fx: fx.docs[FINAL_NAME]["review_flags"][0].update(severity="fatal"))
mut(P + "068", lambda fx: setkey(fx.docs[FINAL_NAME], "reviewed_at", "yesterday"))
mut(P + "069", lambda fx: setkey(fx.docs[PACKET_NAME], "uc_id", "UC1"))
mut(P + "070", lambda fx: delkey(prim(fx, "actions_per_uc"), "math_derivation"))
mut(P + "071", lambda fx: setkey(prim(fx, "freq_per_dau"), "value", -1))
mut(P + "072", lambda fx: setkey(shape(fx), "duration_s", 0))
mut(P + "073", lambda fx: setkey(shape(fx), "actions_count", -1))
mut(P + "074", lambda fx: setkey(shape(fx), "burstiness", "wild"))
mut(P + "075", lambda fx: setkey(shape(fx), "think_time_s", -1))
mut(P + "076", lambda fx: setkey(fx.docs[PACKET_NAME]["operational_primitives"], "data_objects", [{"avg_size_bytes": 1}]))
mut(P + "077", lambda fx: fx.docs[PACKET_NAME]["operational_primitives"]["data_objects"][0].update(avg_size_bytes=0))
mut(P + "078", lambda fx: fx.docs[PACKET_NAME]["operational_primitives"]["data_objects"][0].update(persistence="forever"))
for _row, _field in (("101", "nfr.p95_latency_ms"), ("102", "nfr.throughput_qps"), ("103", "nfr.availability_target"),
                     ("104", "constants.pii_retention_days"), ("105", "constants.session_ttl_minutes"), ("106", "constants.rate_limit_per_min")):
    mut(P + _row, lambda fx, f=_field: setkey(fx.engine(f), "value", "9999"))
mut(P + "107", lambda fx: setkey(fx.engine("nfr.p95_latency_ms"), "final_confidence", 0.5))
mut(P + "108", lambda fx: setkey(fx.engine("nfr.p95_latency_ms"), "auto_filled", False))
mut(P + "109", lambda fx: delkey(fx.engine("nfr.p95_latency_ms"), "math_trace"))
mut(P + "110", lambda fx: fx.engine("nfr.throughput_qps").update(needs_user_input=True, computed_options=[{"value": 1, "confidence": 0.5, "rationale": "r"}] * 4))
mut(P + "111", lambda fx: setkey(fx.engine("nfr.throughput_qps"), "matched_rule_id", None))
mut(P + "112", lambda fx: (fx.req["nonfunctional_requirements"].pop(1), fx.sync()))
mut(P + "114", lambda fx: setkey(fx.nfr(0), "derived_from", {"type": "functional_requirement", "ref": "UC01.R01"}))
mut(P + "115", lambda fx: setkey(fx.nfr(2), "req_id", "NFR.05"))
mut(P + "116", lambda fx: setkey(fx.nfr(0), "text", "The service shall complete a scoped request within RESPONSE_BUDGET_MS."))

# batch 4: R117 to R162
cw = lambda fx: fx.docs["needs-goals.json"]


def add_goals(fx, n, inconsistent):
    base = cw(fx)["goals"][0]
    cw(fx)["goals"] = [{**copy.deepcopy(base), "goal_id": f"G{i}", "inconsistent_with": ["G0"] if inconsistent else []} for i in range(n)]


mut(P + "117", lambda fx: setkey(fx.engine("nfr.p95_latency_ms"), "matched_rule_id", "nfr_lat_default"))
mut(P + "118", lambda fx: fx.engine("nfr.throughput_qps").update(status="needs_user_input", computed_options=[]))
mut(P + "119", lambda fx: setkey(fx.con, "status", "needs_user_input"))
mut(P + "120", lambda fx: setkey(cw(fx), "goals", []))
mut(P + "121", lambda fx: delkey(cw(fx)["beneficiaries"][0], "value_proposition"))
mut(P + "122", lambda fx: delkey(cw(fx)["stakeholders"][0], "label"))
mut(P + "123", lambda fx: setkey(cw(fx)["stakeholders"][0], "category", "villain"))
mut(P + "124", lambda fx: delkey(cw(fx)["needs"][0], "need_id"))
mut(P + "125", lambda fx: setkey(cw(fx)["needs"][0], "kano", "must"))
mut(P + "126", lambda fx: setkey(cw(fx)["needs"][0], "dimensions_count", 9))
mut(P + "127", lambda fx: delkey(cw(fx)["value_flows"][0], "description"))
mut(P + "128", lambda fx: setkey(cw(fx)["value_flows"][0], "kind", "magic"))
mut(P + "129", lambda fx: setkey(cw(fx)["value_loops"][0], "flow_ids", ["VF1"]))
mut(P + "130", lambda fx: setkey(cw(fx)["value_loops"][0], "flow_ids", ["VF1", "VF9"]))
mut(P + "131", lambda fx: delkey(cw(fx)["goals"][0], "label"))
mut(P + "132", lambda fx: cw(fx)["goals"][0]["criteria"].pop())
mut(P + "133", lambda fx: setkey(cw(fx)["goals"][0]["criteria"][0], "key", "bogus"))
mut(P + "134", lambda fx: setkey(cw(fx)["goals"][0]["criteria"][1], "key", "addresses_need"))
mut(P + "135", lambda fx: setkey(cw(fx)["goals"][0]["criteria"][0], "satisfied", False))
mut(P + "136", lambda fx: setkey(cw(fx), "goals", []))
mut(P + "137", lambda fx: delkey(cw(fx)["problem_statement"], "rationale"))
mut(P + "138", lambda fx: setkey(cw(fx)["problem_statement"], "statement", "too short"))
mut(P + "139", lambda fx: setkey(cw(fx)["problem_statement"], "numeric_anchors", []))
mut(P + "140", lambda fx: add_goals(fx, 8, True))
mut(P + "141", lambda fx: setkey(fx.fr(0), "text", "The system will record each goal with its metric."))
mut(P + "143", lambda fx: setkey(fx.fr(0), "text", "The system shall record goals quickly."))
mut(P + "144", lambda fx: setkey(fx.fr(0), "text", "The system shall record goals in a seamless way."))
mut(P + "147", lambda fx: setkey(fx.req, "retired_indexes", [{"index": "UC01.R01", "reason": "Split."}]))
mut(P + "148", lambda fx: delkey(fx.req, "retired_indexes"))
mut(P + "149", lambda fx: setkey(fx.fr(1), "text", fx.fr(0)["text"]))
mut(P + "150", lambda fx: delkey(fx.fr(0), "abstract_function_name"))
mut(P + "151", lambda fx: setkey(fx.fr(0), "abstract_function_name", "Record_Goal"))
mut(P + "152", lambda fx: setkey(fx.fr(0), "text", "The system shall record 500 goals."))
mut(P + "153", lambda fx: setkey(fx.par(0), "estimate_final", "Draft"))
mut(P + "154", lambda fx: setkey(fx.par(0), "date_update", "yesterday"))
mut(P + "155", lambda fx: fx.par(0).update(estimate_final="Final", needs_user_input=False))
mut(P + "156", lambda fx: delkey(fx.par(0), "owned_by"))
mut(P + "157", lambda fx: setkey(fx.par(0), "constant_name", "FIVE_HUNDRED_MS"))
mut(P + "158", lambda fx: delkey(fx.con, "conflicts_detected"))
mut(P + "159", lambda fx: setkey(fx.par(1), "referenced_by", []))
mut(P + "160", lambda fx: setkey(fx.par(0), "needs_user_input", False))
mut(P + "161", lambda fx: setkey(fx.fr(0), "text", "The system shall record each goal with its metric. TODO"))
mut(P + "162", lambda fx: delkey(fx.fr(0), "source_ucbd"))
mut(P + "162.reverse", lambda fx: setkey(fx.fr(1), "text", "The system shall do something the step does not say."))

# batch 5: R163 to R182
mut(P + "163", lambda fx: fx.docs["delving-report.json"]["contractor_test_gaps"][0].update(new_requirements=["UC99.R99"]))
mut(P + "166", lambda fx: delkey(fx.docs["delving-report.json"], "lens_gaps"))
mut(P + "167", lambda fx: delkey(fx.docs["review-file.json"], "metrics"))
mut(P + "168", lambda fx: fx.docs["handoff-file.json"]["functions"][0].update(source_requirements=[]))
mut(P + "169", lambda fx: fx.docs["handoff-file.json"]["use_case_flows"][0].update(function_sequence=[]))
mut(P + "170", lambda fx: fx.docs["handoff-file.json"]["cross_cutting_concerns"][0].update(index="CC1"))
mut(P + "171", lambda fx: setkey(fx.docs["context-summary.json"], "hard_constraints", "Must run on AWS"))
mut(P + "172", lambda fx: delkey(fx.docs["context-summary.json"], "boundary"))
mut(P + "174", lambda fx: delkey(fx.req["metadata"], "parent_okr"))
mut(P + "175", lambda fx: setkey(fx.fr(0), "rewrite_history", [{"original": "x"}]))
mut(P + "177", lambda fx: setkey(cw(fx)["goals"][0], "source_need_ids", []))
mut(P + "178", lambda fx: setkey(cw(fx)["goals"][0], "source_need_ids", ["N9"]))
mut(P + "179", lambda fx: cw(fx)["stakeholders"].append({"stakeholder_id": "S3", "label": "x", "category": "opponent", "rationale": "r"}))
mut(P + "180", lambda fx: setkey(cw(fx)["value_loops"][0], "closes_at_stakeholder_id", "S2"))
mut(P + "181", lambda fx: cw(fx)["needs"][0]["dimensions"].update(urgency=1.5))
mut(P + "182", lambda fx: delkey(cw(fx)["problem_statement"], "is_solution_neutral"))


class RuleTests(unittest.TestCase):
    def test_every_rule_written_has_a_mutation(self):
        self.assertEqual(sorted(set(R.RULES) - set(MUTATIONS)), [], "rules without a mutation test")
        self.assertEqual(sorted(set(MUTATIONS) - set(R.RULES)), [], "mutations of rules that are not written")

    def test_the_clean_fixture_passes_every_rule(self):
        fx = Fx()
        bad = {rid: outcome(fx, rid) for rid in R.RULES if outcome(fx, rid)[0] != "pass"}
        self.assertEqual(bad, {})

    def test_each_rule_fails_on_its_mutation(self):
        silent = []
        for rid, fn in sorted(MUTATIONS.items()):
            fx = Fx()
            fn(fx)
            status, items = outcome(fx, rid)
            if status != "fail":
                silent.append((rid, status, items[:2]))
        self.assertEqual(silent, [], "mutations a rule did not catch")


    def test_a_flow_id_past_DE_99_can_be_cited_and_clears_R114(self):
        fx = Fx()
        fx.up["data-flows"][FLOWS_NAME]["entries"].append({"id": "DE.191", "pii_class": "none", "criticality": "high"})
        self.assertEqual(outcome(fx, P + "114"), ("fail", ["DE.191"]))
        nfr = dict(fx.nfr(0), id="NFR-4", req_id="NFR.04", derived_from={"type": "data_flow", "ref": "DE.191"})
        fx.req["nonfunctional_requirements"].append(nfr)
        fx.sync()
        self.assertEqual(outcome(fx, P + "114")[0], "pass")
        self.assertEqual(outcome(fx, P + "023")[0], "pass")
        self.assertIsNone(R.problem(R.nfr_row(), nfr))

    def test_a_flow_ref_with_one_digit_or_a_suffix_still_fails(self):
        for ref in ("DE.1", "DE.191a", "DE.", "DF.191"):
            fx = Fx()
            fx.nfr(0)["derived_from"] = {"type": "data_flow", "ref": ref}
            self.assertEqual(outcome(fx, P + "023")[0], "fail", ref)
            self.assertIsNotNone(R.problem(R.nfr_row(), fx.nfr(0)), ref)

    def test_a_failure_mode_ref_past_FM_99_can_be_cited(self):
        fx = Fx()
        fx.nfr(1)["derived_from"] = {"type": "fmea", "ref": "FM.285"}
        self.assertEqual(outcome(fx, P + "022")[0], "pass")
        self.assertIsNone(R.problem(R.nfr_row(), fx.nfr(1)))

    def test_a_failure_mode_ref_with_one_digit_or_a_suffix_still_fails(self):
        for ref in ("FM.1", "FM.285a", "FM.", "FN.285"):
            fx = Fx()
            fx.nfr(1)["derived_from"] = {"type": "fmea", "ref": ref}
            self.assertEqual(outcome(fx, P + "022")[0], "fail", ref)
            self.assertIsNotNone(R.problem(R.nfr_row(), fx.nfr(1)), ref)

    def test_the_pinned_schema_files_keep_their_sha256(self):
        text = (R.REF / "sources.md").read_text()
        for name in R.PINNED_SCHEMAS:
            self.assertIn(R.SC.sha256_bytes(R.REF / "schemas" / f"{name}.schema.json"), text, name)

    def test_no_rule_crashes_on_a_wrong_type_under_a_c1v_name(self):
        """The real copy holds an object of arrays where c1v wants a typed ref, and null, an object or a list where it wants a number."""
        crashed = []
        for hostile in (None, [], {}, 0, "x", [1], {"a": 1}, True):
            fx = Fx()
            lists = ("functional_requirements", "nonfunctional_requirements", "rows", "nfrs")
            for doc_name, doc in fx.docs.items():
                if isinstance(doc, list):
                    continue
                for k in list(doc):
                    if doc_name in (REQ_NAME, CON_NAME) and k in lists + ("parameters",):
                        for rec in doc[k]:
                            for f in [f for f in rec if f != "id"]:
                                rec[f] = copy.deepcopy(hostile)
                    elif doc_name not in (REQ_NAME, CON_NAME) or k not in ("metadata",):
                        doc[k] = copy.deepcopy(hostile)
            for rid in R.RULES:
                try:
                    outcome(fx, rid)
                except Exception as e:  # noqa: BLE001
                    crashed.append((repr(hostile), rid, type(e).__name__, str(e)[:80]))
        self.assertEqual(crashed[:8], [])


    def test_the_ledger_has_every_row_once_and_every_row_is_a_rule_or_listed(self):
        ids = [row[0] for row in R.ROWS]
        self.assertEqual(len(ids), 185)
        self.assertEqual(ids, [f"REQ.R{n:03d}" for n in range(1, 186)])
        self.assertEqual(sorted(set(R.RULES) & set(R.NO_RULE)), [])
        self.assertEqual(sorted(set(ids) - set(R.RULES) - set(R.NO_RULE)), [], "rows with neither a rule nor a reason")
        self.assertEqual(sorted((set(R.RULES) | set(R.NO_RULE)) - set(ids)), ["REQ.R162.reverse"])
        self.assertEqual(R.SPLIT_OF, {"REQ.R162.reverse": "REQ.R162"})
        for row in R.ROWS:
            self.assertIn(row[1], ("record", "stage"))

    def test_the_rows_without_a_rule_are_the_ones_the_leads_rulings_and_the_recon_name(self):
        not_design = {f"REQ.R{n:03d}" for n in (8, 183, 184, 185)}
        flat = {f"REQ.R{n:03d}" for n in range(79, 101)}
        self.assertTrue(not_design <= set(R.NO_RULE))
        self.assertTrue(flat <= set(R.NO_RULE))
        self.assertIn("flat shape, the module shape rule", R.NO_RULE["REQ.R079"])
        self.assertIn("contradicts the contract's schema rule", R.NO_RULE["REQ.R030"])
        self.assertTrue(all(len(v) > 20 for v in R.NO_RULE.values()))

    def test_a_rule_does_not_run_when_the_artifact_it_reads_is_not_in_the_copy(self):
        absent = {"ingest-phase0.json": ["009", "010", "011"], "final-review.json": ["064", "065", "066", "067", "068"],
                  "handoff-packet.json": ["069", "070", "071", "072", "073", "074", "075", "076", "077", "078"],
                  "delving-report.json": ["163", "166"], "review-file.json": ["167"], "handoff-file.json": ["168", "169", "170"],
                  "context-summary.json": ["171", "172"], ENG_NAME: ["101", "102", "103", "104", "105", "106", "107", "108", "109", "110",
                                                                       "111", "112", "117", "118", "119"],
                  "needs-goals.json": [f"{n:03d}" for n in list(range(120, 141)) + list(range(177, 183))]}
        wrong = []
        for name, rows in absent.items():
            for row in rows:
                fx = Fx()
                del fx.docs[name]
                status, items = outcome(fx, P + row)
                if status != "not_run" or name.split(".")[0].split("-")[0] not in items[0] + name and False:
                    wrong.append((name, row, status))
        self.assertEqual(wrong, [])

    def test_a_rule_does_not_run_without_the_upstream_copy_it_reads(self):
        for row in ("114", "162.reverse"):
            fx = Fx()
            fx.up = {}
            self.assertEqual(outcome(fx, P + row)[0], "not_run", row)
        fx = Fx()
        fx.up = {}
        self.assertEqual(outcome(fx, P + "162")[0], "pass", "the forward half reads no upstream copy")

    def test_a_rule_blocked_by_another_rule_does_not_run(self):
        def no_text(fx):
            for r in fx.req["functional_requirements"] + fx.req["nonfunctional_requirements"]:
                del r["text"]
        blocked = {"061": lambda fx: delkey(fx.req, "coverage_score"), "143": no_text, "144": no_text, "152": no_text, "149": no_text,
                   "147": lambda fx: delkey(fx.req, "retired_indexes"),
                   "151": lambda fx: [delkey(r, "abstract_function_name") for r in fx.req["functional_requirements"]],
                   "157": lambda fx: [delkey(r, "constant_name") for r in fx.con["parameters"]]}
        for row, fn in blocked.items():
            fx = Fx()
            fn(fx)
            status, items = outcome(fx, P + row)
            self.assertEqual(status, "not_run", row)
            self.assertIn("block", items[0])

    def test_an_optional_field_that_is_absent_gives_a_pass_and_the_same_field_wrong_gives_a_fail(self):
        for row, field, wrong in (("015", "source_ucbd", "x"), ("019", "math_derivation", "x"), ("058", "fix_applied", 5), ("059", "delve_notes", "x")):
            absent, bad = Fx(), Fx()
            for fx_ in (absent, bad):
                for r in fx_.req["functional_requirements"]:
                    r.pop(field, None)
            bad.fr(0)[field] = wrong
            self.assertEqual(outcome(absent, P + row)[0], "pass", row)
            self.assertEqual(outcome(bad, P + row)[0], "fail", row)

    def test_littles_law_fires_on_the_inputs_alone_as_the_source_does(self):
        fx = Fx()
        fx.fr(1)["math_derivation"] = {"formula": "a throughput note", "inputs": {"arrival_rate": 4, "wait_time": 2}, "kb_source": "inline", "result": 20}
        self.assertEqual(outcome(fx, P + "027")[0], "fail")
        fx.fr(1)["math_derivation"]["result"] = 8.05
        self.assertEqual(outcome(fx, P + "027")[0], "pass")

    def test_the_constants_set_is_ok_only_when_every_engine_decision_has_status_ready(self):
        fx = Fx()
        fx.engine("constants.rate_limit_per_min")["status"] = "needs_user_input"
        self.assertEqual(outcome(fx, P + "119")[0], "fail")
        fx.con["status"] = "needs_user_input"
        self.assertEqual(outcome(fx, P + "119")[0], "pass")

    def test_the_reverse_half_of_r162_is_blocked_by_r013_while_any_fr_has_no_text(self):
        fx = Fx()
        del fx.fr(0)["text"]
        status, items = outcome(fx, P + "162.reverse")
        self.assertEqual((status, items), ("not_run", ["blocked by REQ.R013: 1 requirements have no text"]))
        self.assertEqual(outcome(fx, P + "162"), ("pass", []))
        del fx.fr(0)["source_ucbd"]
        self.assertEqual(outcome(fx, P + "162"), ("fail", ["FR-1"]))

    def test_the_reverse_half_of_r162_judges_every_step_once_every_fr_has_text(self):
        fx = Fx()
        self.assertEqual(outcome(fx, P + "162.reverse"), ("pass", []))
        fx.up["use-case-behavior"][UCB_NAME]["records"][0]["steps"].append(
            {"id": "S04", "actor": "The System", "action": "The system shall archive each goal."})
        self.assertEqual(outcome(fx, P + "162.reverse"), ("fail", ["p02-uc01/S04"]))

    def test_an_nfr_with_an_engine_default_branch_must_be_an_estimate(self):
        fx = Fx()
        fx.engine("nfr.p95_latency_ms")["matched_rule_id"] = "nfr_lat_default"
        fx.nfr(0)["status"] = "Estimate"
        self.assertEqual(outcome(fx, P + "117")[0], "pass")

    def test_the_numbers_of_the_engine_gate_compare_as_strings(self):
        fx = Fx()
        fx.nfr(0)["target_value"]["value"] = "500"
        self.assertEqual(outcome(fx, P + "046")[0], "pass")
        fx.nfr(0)["target_value"]["value"] = "500.5"
        self.assertEqual(outcome(fx, P + "046")[0], "fail")


def write_copy(root, fx, changed=(), name="copy"):
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    for n, doc in fx.docs.items():
        with open(os.path.join(folder, n), "w") as f:
            json.dump(doc, f)
    with open(os.path.join(folder, "merge-provenance.json"), "w") as f:
        json.dump({"_schema": "prd.merge-provenance.v1", "stage": "requirements", "change_records": list(changed)}, f)
    ups = {}
    for stage, docs in fx.up.items():
        up_folder = os.path.join(root, f"up-{name}-{stage}")
        os.makedirs(up_folder, exist_ok=True)
        for n, doc in docs.items():
            with open(os.path.join(up_folder, n), "w") as f:
                json.dump(doc, f)
        ups[stage] = up_folder
    return folder, ups


def run(*args):
    r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class Checker(Tmp):
    def check(self, fx, changed=(), name="copy", with_upstream=True):
        folder, ups = write_copy(self.tmp, fx, changed, name)
        report = self.path(f"report-{name}.json")
        flags = [x for stage, p in ups.items() for x in ("--upstream", f"{stage}={p}")] if with_upstream else []
        code, so, se = run("check", "--copy", folder, "--report", report, *flags)
        doc = load(report) if os.path.exists(report) else None
        return code, doc, so, se

    @staticmethod
    def rules(doc):
        return {r["rule_id"]: r for r in doc["rules"]}


class CheckTests(Checker):
    def test_the_clean_fixture_passes_with_exit_0_and_a_report_in_the_schema(self):
        code, doc, so, se = self.check(Fx())
        failing = [(r["rule_id"], r["evidence"][:1]) for r in doc["rules"] if r["status"] == "fail"]
        self.assertEqual((code, failing), (0, []), so + se)
        self.assertEqual(SC.report_problems(doc), [])
        import jsonschema
        jsonschema.validate(doc, load(REPORT_SCHEMA))
        self.assertEqual(doc["verdict"], "pass")
        self.assertEqual(doc["check_id"], SC.sha256_bytes(SCRIPT))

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
        code, doc, _, _ = self.check(Fx(), with_upstream=False)
        self.assertTrue(self.rules(doc)["REQ.R114"].get("not_run") or self.rules(doc)["REQ.R114.baseline"].get("not_run"))
        self.assertTrue(self.rules(doc)["REQ.R162.reverse.baseline"].get("not_run"))
        self.assertFalse(self.rules(doc)["REQ.R162.baseline"].get("not_run"))

    def test_the_requirements_file_is_needed_and_its_absence_exits_2(self):
        fx = Fx()
        del fx.docs[REQ_NAME]
        code, doc, so, se = self.check(fx)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)
        self.assertIn("requirements-[0-9]*.json", se)

    def test_a_check_never_overwrites_a_report(self):
        folder, _ = write_copy(self.tmp, Fx())
        out = self.path("r.json")
        self.assertEqual(run("check", "--copy", folder, "--report", out)[0], 1)  # no upstream, so two rules do not run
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
    def rec(rid, body, kind="requirement", action="add"):
        return {"id": rid, "action": action, "kind": kind, "up": ["CR-1"], "body": body}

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
        """A rule that judges one record alone must also stop the record at apply. The mutation of the rule makes the bad record."""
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


STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
BUD_NAME, DEC_NAME = "budgets-20261115T000000Z.json", "decisions-20261115T000000Z.json"


class FoldPath(Checker):
    """One well-formed record of each kind goes through apply, the live merge targets of stages.json and the check.

    The clean fixture has 0 record failures and 0 stage failures. A record of the open change is named in change_records,
    by its record ID and by the element ID, as merge.py names it.
    """

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.targets = load(STAGES_FILE)["merge_targets"]["requirements"]

    @staticmethod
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
    def rec(rid, body, action="add", kind="requirement"):
        r = {"id": rid, "action": action, "kind": kind, "up": ["CR-1"]}
        if body is not None:
            r["body"] = body
        return r

    def fold(self, fx, records):
        """Merge the records into a copy of the fixture with the live targets. Returns (docs, change_records, landed, errors)."""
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

    def counts(self, fx, docs, changed, name):
        import types
        code, doc, so, se = self.check(types.SimpleNamespace(docs=docs, up=fx.up), changed, name)
        self.assertIsNotNone(doc, so + se)
        return doc["counts"], self.rules(doc), code

    def prove(self, fx, records, where, name, stage_failures=0, record_failures=0):
        self.assertEqual(R.apply(records, None), [], "apply refuses a record that should fold")
        docs, changed, landed, errors = self.fold(fx, records)
        self.assertEqual(errors, [])
        for rid, place in where.items():
            self.assertEqual(landed[rid][0], place, rid)
        counts, rules, code = self.counts(fx, docs, changed, name)
        self.assertEqual((counts["record_failures"], counts["stage_failures"]), (record_failures, stage_failures),
                         [(r["rule_id"], r["evidence"][:3]) for r in rules.values() if r["status"] == "fail"])
        return docs, rules

    def test_the_clean_fixture_has_no_failure_to_compare_with(self):
        fx = self.clean()
        counts, _, code = self.counts(fx, fx.docs, [], "clean")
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
        _, rules = self.prove(fx, [self.rec("FR-3", self.fr_body())], {"FR-3": ("requirements-20261115T000000Z.json", "/functional_requirements")}, "fr-add")
        docs, _ = self.prove(fx, [self.rec("FR-1", {**{k: v for k, v in fx.fr(0).items() if k != "id"}, "abstract_function_name": "store_goal"}, "revise")],
                             {"FR-1": ("requirements-20261115T000000Z.json", "/functional_requirements")}, "fr-revise")
        self.assertEqual([f["abstract_function_name"] for f in docs[REQ_NAME]["functional_requirements"] if f["id"] == "FR-1"], ["store_goal"])

    def test_a_requirement_text_that_changes_needs_the_behavior_step_to_change_too(self):
        """R162 matches each system step to the FR with the same text. A reworded FR leaves its step unmatched until the UCBD copy changes."""
        fx = self.clean()
        body = {k: v for k, v in fx.fr(0).items() if k != "id"}
        body.update(text="The system shall record each goal with its metric and its period.",
                    rewrite_history=[{"original": fx.fr(0)["text"], "reason": "The period was missing."}])
        record = self.rec("FR-1", body, "revise")
        docs, changed, _, errors = self.fold(fx, [record])
        counts, rules, _ = self.counts(fx, docs, changed, "reword-alone")
        self.assertEqual(counts["stage_failures"], 1)
        self.assertEqual(rules["REQ.R162.reverse.baseline"]["evidence"], ["p02-uc01/S02"])
        fx.up["use-case-behavior"][UCB_NAME]["records"][0]["steps"][1]["action"] = body["text"]
        self.prove(fx, [record], {}, "reword-with-the-step")

    def test_an_nfr_is_added_and_revised(self):
        fx = self.clean()
        self.prove(fx, [self.rec("NFR-4", self.nfr_body())], {"NFR-4": ("requirements-20261115T000000Z.json", "/nonfunctional_requirements")}, "nfr-add")
        body = {k: v for k, v in fx.nfr(0).items() if k != "id"}
        body["rationale"] = "The data flow DE.01 carries personal data."
        self.prove(fx, [self.rec("NFR-1", body, "revise")], {"NFR-1": ("requirements-20261115T000000Z.json", "/nonfunctional_requirements")}, "nfr-revise")

    def test_a_constant_needs_a_requirement_that_names_it_in_the_same_change(self):
        """R159. The constant fails alone, as a record of the change. The companion FR names it and the pair folds."""
        fx = self.clean()
        constant = self.rec("PAR-4", self.par_body())
        docs, changed, _, _ = self.fold(fx, [constant])
        counts, rules, _ = self.counts(fx, docs, changed, "par-alone")
        self.assertEqual(rules["REQ.R159"]["evidence"], ["PAR-4"])
        companion = self.rec("FR-4", self.fr_body(req_id="UC01.R04", text="The system shall end an idle session after SESSION_TTL_MINUTES.",
                                                  abstract_function_name="end_idle_session", source_ucbd=ref("UC01.S05")))
        self.prove(fx, [constant, companion], {"PAR-4": ("constants-20261115T000000Z.json", "/parameters"),
                                               "FR-4": ("requirements-20261115T000000Z.json", "/functional_requirements")}, "par-with-fr")

    def test_a_constant_is_revised_when_its_value_stays_and_a_value_change_reaches_the_nfr_that_copies_it(self):
        fx = self.clean()
        body = {k: v for k, v in fx.par(0).items() if k != "id"}
        body["notes"] = "Owner starting point, reviewed."
        self.prove(fx, [self.rec("PAR-1", body, "revise")], {"PAR-1": ("constants-20261115T000000Z.json", "/parameters")}, "par-revise")
        body["value"] = 600
        docs, changed, _, _ = self.fold(fx, [self.rec("PAR-1", body, "revise")])
        counts, rules, _ = self.counts(fx, docs, changed, "par-value")
        self.assertEqual(rules["REQ.R037.baseline"]["evidence"], ["NFR-1"])

    def test_a_retired_requirement_needs_its_constant_its_system_step_and_its_delving_gap_to_change_too(self):
        """R159 leaves the constant PAR-1 without a user. R162 leaves the system step S03 without an FR. R163 leaves a delving gap with a dead ID."""
        fx = self.clean()
        docs, changed, _, errors = self.fold(fx, [self.rec("FR-2", None, "retire")])
        self.assertEqual(errors, [])
        counts, rules, _ = self.counts(fx, docs, changed, "fr-retire")
        self.assertEqual((rules["REQ.R159.baseline"]["evidence"], rules["REQ.R162.reverse.baseline"]["evidence"], rules["REQ.R163"]["evidence"] != []),
                         (["PAR-1"], ["p02-uc01/S03"], True))
        body = {k: v for k, v in fx.par(0).items() if k != "id"}
        body["referenced_by"] = ["NFR.01"]
        fx.docs["delving-report.json"]["contractor_test_gaps"][0]["new_requirements"] = ["UC01.R01"]
        del fx.up["use-case-behavior"][UCB_NAME]["records"][0]["steps"][2]
        self.prove(fx, [self.rec("FR-2", None, "retire"), self.rec("PAR-1", body, "revise")], {}, "fr-retire-with-companions")

    @staticmethod
    def gate_count(rules):
        """What fold.py G3 counts: the failing stage rules, one per evidence item, with every rule that did not run left out."""
        return sum(max(1, len(r["evidence"])) for r in rules.values() if r["class"] == "stage" and r["status"] == "fail" and not r.get("not_run"))

    def test_the_first_row_with_text_in_a_table_of_older_rows_does_not_raise_the_gate_count(self):
        """R162.reverse is not run while an FR has no text, before the record and after it, so the gate leaves it out of both counts."""
        fx = self.clean()
        for r in fx.req["functional_requirements"]:
            del r["text"]
        fx.sync()
        _, before, _ = self.counts(fx, fx.docs, [], "older-rows")
        self.assertTrue(before["REQ.R162.reverse.baseline"].get("not_run"))
        docs, changed, _, _ = self.fold(fx, [self.rec("FR-3", self.fr_body())])
        counts, after, _ = self.counts(fx, docs, changed, "first-text")
        self.assertEqual(counts["record_failures"], 0)
        self.assertTrue(after["REQ.R162.reverse.baseline"].get("not_run"))
        self.assertIn("2 requirements have no text", after["REQ.R162.reverse.baseline"]["evidence"][0])
        self.assertEqual(self.gate_count(after), self.gate_count(before))

    def test_one_fr_with_text_among_older_rows_keeps_the_reverse_half_blocked_and_adds_no_failure(self):
        fx = self.clean()
        del fx.req["functional_requirements"][0]["text"]
        fx.sync()
        _, before, _ = self.counts(fx, fx.docs, [], "one-without")
        self.assertTrue(before["REQ.R162.reverse.baseline"].get("not_run"))
        self.assertIn("1 requirements have no text", before["REQ.R162.reverse.baseline"]["evidence"][0])
        docs, changed, _, _ = self.fold(fx, [self.rec("FR-3", self.fr_body())])
        counts, after, _ = self.counts(fx, docs, changed, "one-without-plus")
        self.assertEqual(counts["record_failures"], 0)
        self.assertEqual(self.gate_count(after), self.gate_count(before))

    def test_a_budget_is_added_and_revised(self):
        fx = self.clean()
        add = {"name": "THROUGHPUT", "requirement_ids": ["NFR-2"], "formula": "qps <= limit", "value": None, "status": "limits defined",
               "runtime_state": "not measured"}
        self.prove(fx, [self.rec("BUD-2", add, kind="budget")], {"BUD-2": ("budgets-20261115T000000Z.json", "/budgets")}, "bud-add")
        body = {k: v for k, v in fx.docs[BUD_NAME]["budgets"][0].items() if k != "id"}
        body["status"] = "limits defined, observations pending"
        self.prove(fx, [self.rec("BUD-1", body, "revise", "budget")], {"BUD-1": ("budgets-20261115T000000Z.json", "/budgets")}, "bud-revise")

    def test_a_decision_is_added_and_revised_in_the_root_list(self):
        fx = self.clean()
        add = {"name": "Retention", "question": "How long is personal data kept?", "status": "pending", "owner": "Design owner", "requirement_ids": []}
        docs, _ = self.prove(fx, [self.rec("DEC-2", add, kind="decision")], {"DEC-2": ("decisions-20261115T000000Z.json", "")}, "dec-add")
        self.assertEqual([d["id"] for d in docs[DEC_NAME]], ["DEC-1", "DEC-2"])
        body = {k: v for k, v in fx.docs[DEC_NAME][0].items() if k != "id"}
        body["status"] = "pending"
        self.prove(fx, [self.rec("DEC-1", body, "revise", "decision")], {"DEC-1": ("decisions-20261115T000000Z.json", "")}, "dec-revise")

    def test_a_stage_effect_goes_to_the_effects_file_and_the_check_ignores_it(self):
        fx = self.clean()
        eff = self.rec("EFF.requirements.CR-1", {"effect": "No requirement changes."}, kind="stage_effect")
        self.prove(fx, [eff], {"EFF.requirements.CR-1": ("stage-effects.json", "/records")}, "effect")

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

TARGETS_FILE = os.path.join(HERE, "fixtures", "requirements-merge-targets.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


class ProposedTargets(FoldPath):
    """The list in scripts/fixtures/requirements-merge-targets.json is the live list. It passes every test of the live list, and
    it keeps the c1v list names rows and nfrs in step when the file holds them, so R031 and R043 can pass."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]

    def test_the_live_targets_key_the_element_on_id_so_a_module_row_lands_with_its_req_id_beside_its_id(self):
        super().test_the_live_targets_key_the_element_on_id_so_a_module_row_lands_with_its_req_id_beside_its_id()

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
        docs, changed, landed, errors = self.fold(fx, [self.rec("FR-3", self.fr_body()), self.rec("NFR-4", self.nfr_body())])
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
        counts, rules, _ = self.counts(fx, docs, changed, "no-arrays")
        self.assertEqual(counts["record_failures"], 0)
        self.assertEqual([r for r in ("REQ.R031", "REQ.R043") if rules[r]["status"] == "fail"], ["REQ.R031", "REQ.R043"])

    def test_the_live_stage_list_holds_the_proposed_targets(self):
        self.assertEqual(load(STAGES_FILE)["merge_targets"]["requirements"], self.targets)


REVIEW_TESTS = ["one_obligation", "observer_check", "no_promise_away", "faithful"]
FMEA_NAME = "fmea-spec-20261115T000000Z.json"


def package():
    """name -> document of a fresh requirements package in the shape of references/extraction.md."""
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
