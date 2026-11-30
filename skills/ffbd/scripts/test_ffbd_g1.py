"""Tests for the G-1 rules of ffbd.py. Run: /usr/local/bin/python3 test_ffbd_g1.py

The clean project is written in c1v shape. Every G-1 rule passes on it. Each rule then gets one test that breaks the clean
project in the one way the rule forbids and asserts that the rule fails. The tests run contract_check in this process.
They read no path outside this repository.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
CHANGE = os.path.join(os.path.dirname(SKILL), "change")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(CHANGE, "scripts"))
import ffbd  # noqa: E402
import stage_contract as SC  # noqa: E402

SCRIPT = os.path.join(HERE, "ffbd.py")
G1_ID = re.compile(r"^FFBD\.R\d+(\.baseline)?$")
GROUP_NAMES = {1: "Take the order", 2: "Review the order", 3: "Pack the order", 4: "Ship the order", 5: "Close the order"}
LEAF_NAMES = {1: ["Read the order", "Price the order", "Save the order"], 2: ["Open the review", "Approve the order", "Reject the order"],
              3: ["Pick the items", "Weigh the box", "Label the box"], 4: ["Load the truck", "Drive the route", "Hand over the box"],
              5: ["Bill the client", "Archive the order", "Report the order"]}
NO_RULE = {  # rows with no rule, with the reason. The table in references/checks.md lists the same rows.
    "FFBD.R29": "contradicts the contract's schema rule", "FFBD.R30": "contradicts the contract's schema rule",
    "FFBD.R31": "contradicts the contract's schema rule",
    **{f"FFBD.R{i}": "flat shape, the module shape rule" for i in range(32, 40)},
    "FFBD.R109": "flat shape, the module shape rule", "FFBD.R113": "needs judgment", "FFBD.R123": "entry and exit only in the spec",
    "FFBD.R127": "needs judgment", "FFBD.R130": "no module field", "FFBD.R131": "needs judgment", "FFBD.R133": "no module field",
    "FFBD.R135": "not a design rule", "FFBD.R136": "not a design rule", "FFBD.R137": "not a design rule"}


def metadata():
    return {"phase_number": 0, "phase_slug": "x", "phase_name": "X", "schema_version": "1.0.0", "project_id": 1,
            "project_name": "p", "author": "a", "generated_at": "2026-01-01T00:00:00Z", "generator": "g", "revision": 0}


def envelope(slug):
    return {"_schema": f"module-3.{slug}", "_output_path": "plans/x.json", "_phase_status": "complete", "metadata": metadata()}


def math(source="inline"):
    return {"formula": "a = b", "inputs": {"b": 1}, "kb_source": source}


def snake(name):
    return name.lower().replace(" ", "_")


def all_names():
    """(function ID, name) of the clean ffbd, groups first in each group."""
    return [(f["id"], f["name"]) for f in clean_ffbd()[0]["functions"]]


def phase_0a():
    return {**envelope("phase-0a-ingest-m2-handoff"), "system_name": "Mini system", "system_description": "A mini system.",
            "boundary": {"the_system": "Mini system", "external_actors": [{"name": "Client", "type": "human"}]},
            "functions": [{"name": snake(n), "description_hint": "h", "source_requirements": ["UC01.R01"],
                           "appears_in_use_cases": ["UC01"]} for _, n in all_names()],
            "use_case_flows": [{"use_case_id": "UC01", "use_case_name": "Order",
                                "function_sequence": ["read_the_order", "price_the_order"],
                                "branching": [{"after_function": "read_the_order",
                                               "branches": [{"guard": "ok", "next_function": "price_the_order"},
                                                            {"guard": "bad", "next_function": "read_the_order"}]}]}],
            "constants": [{"name": "MAX_ITEMS", "value": 10, "units": "items", "estimate_final": "Final", "owned_by": "ops",
                           "affects_blocks": ["F.1.1"]}],
            "cross_cutting_concerns": [{"index": "CC.R01", "name": "audit_log", "description": "Every write is logged."}],
            "module_1_constraints_carried_forward": ["No paper."],
            "per_uc_checkpoints": [{"uc_id": "UC01", "operational_primitives_present": True, "cross_ref_pass": True}],
            "summary": {"total_functions": 20, "total_use_cases": 1, "total_constants": 1, "total_cross_cutting": 1},
            "ready_for_m3_phase_1": True}


def phase_6():
    return {**envelope("phase-6-shortcuts-reference-blocks"),
            "arrow_shortcuts": [{"label": "A", "source_block_id": "F.1.1", "dest_block_id": "F.1.3", "diagram_scope": "F.1"}],
            "reference_blocks": [{"ref_block_id": "F.2 Ref", "referenced_diagram_title": GROUP_NAMES[2], "boundary_side": "entry"}],
            "cache_strategy": {"ref": "caching", "rationale": "r", "tradeoffs": ["t"], "alternatives_rejected": ["a"]},
            "cache_ttl_sec": {"value": 60, "unit": "seconds", "math_derivation": math("cache method note")}}


def phase_11():
    crit = [{"criterion": f"C{i}", "dimension": "speed", "driving_functions": ["F.1.1"], "solution_independent": True,
             "suggested_kb_reference": "caching", "why_this_matters": "w", "math_derivation": math()} for i in range(6)]
    return {**envelope("phase-11-ffbd-to-decision-matrix"), "system_name": "Mini system", "system_description": "A mini system.",
            "upstream_artifacts": {"module_2_handoff": "m2.json", "ffbd_pptx": "f.pptx", "ingestion_report": "i.json"},
            "functions_flat_list": [{"block_id": i, "name": n, "abstract_name": snake(n), "level": "top" if i.count(".") == 1 else "leaf",
                                     "parent_diagram": "F.0" if i.count(".") == 1 else i.rsplit(".", 1)[0], "uncertainty": "green",
                                     "driving_requirements": ["UC01.R01"], "notes": "n"} for i, n in all_names()],
            "candidate_performance_criteria": crit,
            "alternatives_to_compare": [{"option_id": "A", "name": "One", "summary": "s"}, {"option_id": "B", "name": "Two", "summary": "s"}],
            "uncertainty_flagged_functions": [{"block_id": "F.1.2", "name": "Price the order", "color": "red", "open_questions": ["q"]}],
            "key_interfaces_preview": [{"id": "I-01", "from_block": "F.1.1", "to_block": "F.1.2", "nature": "REST", "payload_hint": "p"}],
            "performance_budgets_inherited_from_module_2": [{"constant_name": "MAX_ITEMS", "value": 10, "units": "items",
                                                             "affects_blocks": ["F.1.1"], "estimate_final": "Final"}],
            "peak_RPS": {"value": 5, "unit": "req/s", "math_derivation": math("system math note")},
            "summary": {"total_functions": 20, "total_candidate_criteria": 6, "total_alternatives": 2, "red_functions": 1,
                        "yellow_functions": 0, "green_functions": 19},
            "ready_for_module_4": True}


def clean_ffbd():
    """Five groups of three functions, one gate pair of each kind, both arrow kinds. Gate ends: OR.1 and OR.1.close,
    AND.1.open and AND.1.close, IT.1 and IT.1.close, so both ways to name an open end are covered."""
    funcs, flows, n = [], [], 0
    for g in range(1, 6):
        funcs.append({"id": f"F.{g}", "name": GROUP_NAMES[g], "type": "functional", "uncertainty": "green", "delves_to": f"F.{g}",
                      "inputs": [], "outputs": [], "source_uc": str(g), "source_cc": []})
        for k in range(1, 4):
            n += 1
            funcs.append({"id": f"F.{g}.{k}", "name": LEAF_NAMES[g][k - 1], "type": "functional", "uncertainty": "green",
                          "delves_to": None, "inputs": [{"kind": "data_flow", "ref": f"DE.{n:02d}"}],
                          "outputs": [], "source_uc": str(g),
                          "source_cc": []})
            flows.append({"id": f"DE.{n:02d}", "source": "EXT.01", "sink": "P.1"})
    for f, kind in (("F.1.1", "FN.AUTH.EXTERNAL_USER"), ("F.1.2", "FN.PERSIST.RELATIONAL"), ("F.1.3", "FN.AI.NONE")):
        next(x for x in funcs if x["id"] == f)["box_kind"] = kind

    def a(frm, to, kind="trigger", label=None):
        return {"from": frm, "to": to, "kind": kind, **({"label": label} if label else {})}
    arrows = [a("F.1", "F.2"), a("F.2", "F.3"), a("F.3", "F.4", "precedes"), a("F.4", "F.5"),
              a("F.1.1", "F.1.2"), a("F.1.2", "F.1.3"), a("F.1.3", "F.2.1"),
              a("F.2.1", "OR.1"), a("OR.1", "F.2.2", label="approved"), a("OR.1", "F.2.3", label="rejected"),
              a("F.2.2", "OR.1.close"), a("F.2.3", "OR.1.close"), a("OR.1.close", "F.3.1"),
              a("F.3.1", "AND.1.open"), a("AND.1.open", "F.3.2"), a("AND.1.open", "F.3.3"),
              a("F.3.2", "AND.1.close"), a("F.3.3", "AND.1.close"), a("AND.1.close", "F.4.1"),
              a("F.4.1", "IT.1"), a("IT.1", "F.4.2"), a("F.4.2", "F.4.3"), a("F.4.3", "IT.1.close"),
              a("IT.1.close", "IT.1", "precedes", "until the batch is empty"), a("IT.1.close", "F.5.1"),
              a("F.5.1", "F.5.2"), a("F.5.2", "F.5.3")]
    gates = [{"id": "OR.1", "kind": "OR", "open_pos": "node OR.1", "close_pos": "node OR.1.close", "purpose": "p", "guard": "g"},
             {"id": "AND.1", "kind": "AND", "open_pos": "node AND.1.open", "close_pos": "node AND.1.close", "purpose": "p", "guard": "g"},
             {"id": "IT.1", "kind": "IT", "open_pos": "node IT.1", "close_pos": "node IT.1.close", "purpose": "p",
              "termination": "the batch is empty"}]
    doc = {"_schema": "module-3.ffbd.v1", "_output_path": "plans/ffbd-v1-2026-01-01.json",
           "_upstream_refs": {"scope_tree": "plans/s.json", "context_diagram": "plans/c.json", "data_flows": "plans/d.json",
                              "ffbd_top_level": "F.0 in this file"},
           "produced_at": "2026-01-01T00:00:00+00:00", "produced_by": "test", "system_name": "Mini system",
           "top_level_diagram_id": "F.0", "functions": funcs, "arrows": arrows, "logic_gates": gates,
           "data_blocks": [{"name": "Order form", "feeds": ["F.1.1"], "source_actor": "Client", "data_flow_refs": ["DE.01"]}],
           "cross_cutting_pervasive": [{"id": "CC.1", "name": "Log every write", "applies_to": "every function"}],
           "mermaid_paths": ["plans/ffbd.md"]}
    return doc, {"entries": flows}


def clean_plane():
    clusters = [{"cluster_id": f"C{g}", "name": GROUP_NAMES[g], "entities": [f"C{g}.{k} {LEAF_NAMES[g][k - 1]}" for k in (1, 2, 3)]}
                for g in range(1, 6)]
    return {"_schema": "module-3.decomposition-plane.v1", "_phase_status": "complete", "decomposition_plane": "functional",
            "level_1_clusters": clusters}


def clean_functions():
    return {"_schema": "prd.decomposition-functions.v1",
            "functions": [{"id": f"C{g}.{k}", "name": LEAF_NAMES[g][k - 1], "use_cases": [str(g)]} for g in range(1, 6) for k in (1, 2, 3)]}


class Project:
    """The documents of one run. mutate(project) edits them before the check."""

    def __init__(self):
        self.ffbd, self.flows = clean_ffbd()
        self.plane, self.functions = clean_plane(), clean_functions()
        self.phase = {"0a": phase_0a(), "6": phase_6(), "11": phase_11()}
        self.changed, self.spec, self.extra = [], None, {}

    def run(self):
        """contract_check in this process. Returns {rule_id: rule}."""
        tmp = tempfile.mkdtemp()
        try:
            def put(folder, name, doc):
                os.makedirs(os.path.join(tmp, folder), exist_ok=True)
                with open(os.path.join(tmp, folder, name), "w") as f:
                    json.dump(doc, f)
            put("flows", "data-flows-v1-2026-01-01.json", self.flows)
            put("plane", "decomposition-plane-v1-2026-01-01.json", self.plane)
            if self.functions is not None:
                put("plane", "decomposition-functions-v1-2026-01-01.json", self.functions)
            docs = {"ffbd-v1-2026-01-01.json": self.ffbd}
            for key, doc in self.phase.items():
                if doc is not None:
                    docs[f"phase-{key}.json"] = doc
            docs.update(self.extra)
            spec = None
            if self.spec is not None:
                spec = os.path.join(tmp, "spec.json")
                with open(spec, "w") as f:
                    json.dump(self.spec, f)
            args = argparse.Namespace(docs=docs, upstream={"data-flows": os.path.join(tmp, "flows"),
                                                           "decomposition": os.path.join(tmp, "plane")}, spec=spec, page=None)
            report = SC.Report("ffbd", SCRIPT, os.path.join(tmp, "none"))
            report.changed = list(self.changed)
            ffbd.contract_check(args, report)
            return {r["rule_id"]: r for r in report.rules}
        finally:
            shutil.rmtree(tmp)


def failing(rules, rule_id):
    """A rule fails when it or its .baseline entry fails."""
    return [r for k, r in rules.items() if k in (rule_id, rule_id + ".baseline") and r["status"] == "fail"]


def function(p, fid):
    return next(f for f in p.ffbd["functions"] if f["id"] == fid)


def gate(p, gid):
    return next(g for g in p.ffbd["logic_gates"] if g["id"] == gid)


def drop_arrows(p, pred):
    p.ffbd["arrows"][:] = [a for a in p.ffbd["arrows"] if not pred(a)]


def setitem(obj, key, value):
    obj[key] = value


def delitem(obj, key):
    del obj[key]


MUTATIONS = {}   # rule id -> function(project) that breaks the clean project in the one way the rule forbids


# ---------------------------------------------------------------- batch 1, the ffbd-v1 schema rows, R01 to R28

MUTATIONS.update({
    "FFBD.R01": lambda p: setitem(p.ffbd, "_schema", "module-3.other.v1"),
    "FFBD.R02": lambda p: setitem(p.ffbd, "_output_path", 7),
    "FFBD.R03": lambda p: delitem(p.ffbd["_upstream_refs"], "scope_tree"),
    "FFBD.R04": lambda p: setitem(p.ffbd, "produced_at", 5),
    "FFBD.R05": lambda p: setitem(p.ffbd, "produced_by", None),
    "FFBD.R06": lambda p: setitem(p.ffbd, "top_level_diagram_id", 0),
    "FFBD.R07": lambda p: setitem(p.ffbd, "functions", []),
    "FFBD.R08": lambda p: setitem(function(p, "F.1.1"), "id", "G.1.1"),
    "FFBD.R09": lambda p: setitem(function(p, "F.1.1"), "id", "F.7.1"),
    "FFBD.R10": lambda p: setitem(function(p, "F.1.1"), "name", 7),
    "FFBD.R11": lambda p: setitem(function(p, "F.1.1"), "type", "block"),
    "FFBD.R12": lambda p: setitem(function(p, "F.1.1"), "uncertainty", "blue"),
    "FFBD.R13": lambda p: delitem(function(p, "F.1.1"), "delves_to"),
    "FFBD.R14": lambda p: function(p, "F.1.1")["inputs"].append({"kind": "external", "actor": "Client"}),
    "FFBD.R15": lambda p: function(p, "F.1.1")["inputs"].append({"kind": "data_flow", "ref": "DE.1"}),
    "FFBD.R16": lambda p: function(p, "F.1.1")["outputs"].append({"kind": "message", "ref": "DE.01"}),
    "FFBD.R17": lambda p: setitem(function(p, "F.1.1"), "source_uc", 1),
    "FFBD.R18": lambda p: setitem(function(p, "F.1.1"), "source_cc", "CC.1"),
    "FFBD.R19": lambda p: setitem(p.ffbd, "arrows", []),
    "FFBD.R20": lambda p: setitem(p.ffbd["arrows"][0], "kind", "maybe"),
    "FFBD.R21": lambda p: setitem(p.ffbd["arrows"][0], "label", 3),
    "FFBD.R22": lambda p: setitem(function(p, "F.1.1"), "arrows", [{"from": "F.1.1", "to": "F.1.2", "kind": "trigger"}]),
    "FFBD.R23": lambda p: delitem(gate(p, "OR.1"), "purpose"),
    "FFBD.R24": lambda p: delitem(gate(p, "OR.1"), "guard"),
    "FFBD.R25": lambda p: p.ffbd["data_blocks"].append({"name": "x", "feeds": "F.1.1", "source_actor": "Client"}),
    "FFBD.R26": lambda p: p.ffbd["cross_cutting_pervasive"].append({"id": "CC.2", "name": "n"}),
    "FFBD.R27": lambda p: setitem(p.ffbd, "mermaid_paths", ["/abs/ffbd.md"]),
    "FFBD.R28": lambda p: function(p, "F.1.1")["inputs"].append({"kind": "data_flow", "ref": "DE.99"}),
})


# ---------------------------------------------------------------- batch 2, the phase-0a and phase-6 documents, R40 to R71

def ph(p, key):
    return p.phase[key]


MUTATIONS.update({
    "FFBD.R40": lambda p: delitem(ph(p, "0a"), "metadata"),
    "FFBD.R41": lambda p: setitem(ph(p, "0a"), "system_name", 3),
    "FFBD.R42": lambda p: delitem(ph(p, "0a")["boundary"], "the_system"),
    "FFBD.R43": lambda p: setitem(ph(p, "0a")["boundary"]["external_actors"][0], "type", "robot"),
    "FFBD.R44": lambda p: setitem(ph(p, "0a")["functions"][0], "name", "Read-Order"),
    "FFBD.R45": lambda p: setitem(ph(p, "0a")["functions"][0], "source_requirements", []),
    "FFBD.R46": lambda p: setitem(ph(p, "0a")["functions"][0], "appears_in_use_cases", ["uc1"]),
    "FFBD.R47": lambda p: setitem(ph(p, "0a")["use_case_flows"][0], "use_case_id", "UC1"),
    "FFBD.R48": lambda p: setitem(ph(p, "0a")["use_case_flows"][0], "function_sequence", []),
    "FFBD.R49": lambda p: setitem(ph(p, "0a")["use_case_flows"][0]["branching"][0], "branches", [{"guard": "g", "next_function": "read_order"}]),
    "FFBD.R50": lambda p: delitem(ph(p, "0a")["use_case_flows"][0]["branching"][0]["branches"][0], "guard"),
    "FFBD.R51": lambda p: setitem(ph(p, "0a")["constants"][0], "name", "max_items"),
    "FFBD.R52": lambda p: setitem(ph(p, "0a")["constants"][0], "value", [1]),
    "FFBD.R53": lambda p: setitem(ph(p, "0a")["constants"][0], "estimate_final", "Maybe"),
    "FFBD.R54": lambda p: setitem(ph(p, "0a")["cross_cutting_concerns"][0], "index", "CC1"),
    "FFBD.R55": lambda p: setitem(ph(p, "0a")["cross_cutting_concerns"][0], "name", "Audit Log"),
    "FFBD.R56": lambda p: setitem(ph(p, "0a"), "module_1_constraints_carried_forward", "No paper."),
    "FFBD.R57": lambda p: setitem(ph(p, "0a")["per_uc_checkpoints"][0], "uc_id", "1"),
    "FFBD.R58": lambda p: setitem(ph(p, "0a")["per_uc_checkpoints"][0], "cross_ref_pass", "yes"),
    "FFBD.R59": lambda p: setitem(ph(p, "0a")["summary"], "total_functions", -1),
    "FFBD.R60": lambda p: setitem(ph(p, "0a")["per_uc_checkpoints"][0], "cross_ref_pass", False),
    "FFBD.R61": lambda p: ph(p, "0a")["per_uc_checkpoints"].append({"uc_id": "UC02", "operational_primitives_present": True,
                                                                     "cross_ref_pass": True}),
    "FFBD.R62": lambda p: delitem(ph(p, "6"), "_phase_status"),
    "FFBD.R63": lambda p: setitem(ph(p, "6")["arrow_shortcuts"][0], "label", "abc"),
    "FFBD.R64": lambda p: setitem(ph(p, "6")["arrow_shortcuts"][0], "source_block_id", "X"),
    "FFBD.R65": lambda p: setitem(ph(p, "6")["reference_blocks"][0], "ref_block_id", "F.2"),
    "FFBD.R66": lambda p: setitem(ph(p, "6")["reference_blocks"][0], "referenced_diagram_title", "Another name"),
    "FFBD.R67": lambda p: setitem(ph(p, "6")["reference_blocks"][0], "boundary_side", "middle"),
    "FFBD.R68": lambda p: setitem(ph(p, "6")["cache_strategy"], "ref", "redis"),
    "FFBD.R69": lambda p: setitem(ph(p, "6")["cache_ttl_sec"], "value", -1),
    "FFBD.R70": lambda p: setitem(ph(p, "6")["cache_ttl_sec"], "unit", "minutes"),
    "FFBD.R71": lambda p: setitem(ph(p, "6")["cache_ttl_sec"]["math_derivation"], "kb_source", "other.md"),
})


# ---------------------------------------------------------------- batch 3, the phase-11 document and the engine rows, R72 to R107

def crit(p, i=0):
    return p.phase["11"]["candidate_performance_criteria"][i]


def flat(p):
    return p.phase["11"]["functions_flat_list"][0]


MUTATIONS.update({
    "FFBD.R72": lambda p: delitem(ph(p, "11"), "_output_path"),
    "FFBD.R73": lambda p: delitem(ph(p, "11"), "system_description"),
    "FFBD.R74": lambda p: delitem(ph(p, "11")["upstream_artifacts"], "module_2_handoff"),
    "FFBD.R75": lambda p: setitem(ph(p, "11"), "functions_flat_list", []),
    "FFBD.R76": lambda p: setitem(flat(p), "block_id", "1.1"),
    "FFBD.R77": lambda p: setitem(flat(p), "abstract_name", "ReadOrder"),
    "FFBD.R78": lambda p: setitem(flat(p), "level", "mid"),
    "FFBD.R79": lambda p: setitem(flat(p), "uncertainty", "blue"),
    "FFBD.R80": lambda p: delitem(flat(p), "parent_diagram"),
    "FFBD.R81": lambda p: setitem(flat(p), "driving_requirements", []),
    "FFBD.R82": lambda p: setitem(crit(p), "dimension", "beauty"),
    "FFBD.R83": lambda p: setitem(crit(p), "driving_functions", []),
    "FFBD.R84": lambda p: delitem(crit(p), "why_this_matters"),
    "FFBD.R85": lambda p: setitem(crit(p), "suggested_kb_reference", "redis"),
    "FFBD.R86": lambda p: delitem(crit(p), "math_derivation"),
    "FFBD.R87": lambda p: ph(p, "11")["candidate_performance_criteria"].pop(),
    "FFBD.R88": lambda p: ph(p, "11")["alternatives_to_compare"].pop(),
    "FFBD.R89": lambda p: setitem(ph(p, "11")["alternatives_to_compare"][0], "option_id", "AB"),
    "FFBD.R90": lambda p: setitem(ph(p, "11")["uncertainty_flagged_functions"][0], "color", "green"),
    "FFBD.R91": lambda p: setitem(ph(p, "11")["uncertainty_flagged_functions"][0], "open_questions", []),
    "FFBD.R92": lambda p: setitem(ph(p, "11")["key_interfaces_preview"][0], "id", "I-1"),
    "FFBD.R93": lambda p: delitem(ph(p, "11")["key_interfaces_preview"][0], "nature"),
    "FFBD.R94": lambda p: setitem(ph(p, "11")["performance_budgets_inherited_from_module_2"][0], "constant_name", "max"),
    "FFBD.R95": lambda p: setitem(ph(p, "11")["performance_budgets_inherited_from_module_2"][0], "affects_blocks", []),
    "FFBD.R96": lambda p: setitem(ph(p, "11")["performance_budgets_inherited_from_module_2"][0], "estimate_final", "Maybe"),
    "FFBD.R97": lambda p: setitem(ph(p, "11")["performance_budgets_inherited_from_module_2"][0], "value", [1]),
    "FFBD.R98": lambda p: setitem(ph(p, "11")["peak_RPS"], "value", -1),
    "FFBD.R99": lambda p: setitem(ph(p, "11")["peak_RPS"], "unit", "rps"),
    "FFBD.R100": lambda p: setitem(ph(p, "11")["peak_RPS"]["math_derivation"], "kb_source", "other.md"),
    "FFBD.R101": lambda p: setitem(ph(p, "11")["summary"], "red_functions", -1),
    "FFBD.R102": lambda p: setitem(ph(p, "11")["summary"], "total_candidate_criteria", 5),
    "FFBD.R103": lambda p: setitem(ph(p, "11")["summary"], "total_alternatives", 1),
    "FFBD.R104": lambda p: delitem(crit(p), "math_derivation"),
    "FFBD.R105": lambda p: delitem(function(p, "F.1.1"), "box_kind"),
    "FFBD.R106": lambda p: setitem(function(p, "F.1.2"), "box_kind", "FN.PERSIST.GRAPH"),
    "FFBD.R107": lambda p: delitem(function(p, "F.1.3"), "box_kind"),
})


# ---------------------------------------------------------------- batch 4, the agent, prompt and later phase rows, R108 to R134

def new_function(fid_, name="Do the work"):
    return {"id": fid_, "name": name, "type": "functional", "uncertainty": "green", "delves_to": None, "inputs": [], "outputs": [],
            "source_uc": "1", "source_cc": []}


def remove_functions(p, pred):
    p.ffbd["functions"][:] = [f for f in p.ffbd["functions"] if not pred(f["id"])]


def touching(node):
    return lambda a: node in (a["from"], a["to"])


def arrow(p, frm, to):
    return next(a for a in p.ffbd["arrows"] if (a["from"], a["to"]) == (frm, to))


def many_children(p):
    p.ffbd["functions"] += [new_function(f"F.5.{i}", f"Do work {i}") for i in range(4, 12)]


def many_top(p):
    p.ffbd["functions"] += [new_function(f"F.{i}", f"Do work {i}") for i in range(6, 17)]


MUTATIONS.update({
    "FFBD.R108": lambda p: remove_functions(p, lambda i: i == "F.5"),
    "FFBD.R110": lambda p: remove_functions(p, lambda i: i.startswith("F.5.")),
    "FFBD.R111": lambda p: remove_functions(p, lambda i: i == "F.5.3"),
    "FFBD.R112": many_children,
    "FFBD.R114": lambda p: setitem(function(p, "F.1.1"), "name", "The order reader"),
    "FFBD.R115": lambda p: p.ffbd["arrows"].append({"from": "F.1.1", "to": "F.9.9", "kind": "trigger"}),
    "FFBD.R116": lambda p: drop_arrows(p, touching("OR.1.close")),
    "FFBD.R117": lambda p: delitem(gate(p, "IT.1"), "termination"),
    "FFBD.R118": lambda p: setitem(function(p, "F.1.1"), "source_uc", "99"),
    "FFBD.R119": lambda p: setitem(p.ffbd["_upstream_refs"], "scope_tree", ""),
    "FFBD.R120": lambda p: [setitem(a, "kind", "trigger") for a in p.ffbd["arrows"]],
    "FFBD.R121": lambda p: drop_arrows(p, lambda a: touching("AND.1.close")(a) or touching("IT.1.close")(a)),
    "FFBD.R122": lambda p: [setitem(a, "kind", "precedes") for a in p.ffbd["arrows"][:20]],
    "FFBD.R124": lambda p: [delitem(arrow(p, "OR.1", t), "label") for t in ("F.2.2", "F.2.3")],
    "FFBD.R125": lambda p: setitem(arrow(p, "AND.1.open", "F.3.2"), "label", "left"),
    "FFBD.R126": lambda p: delitem(arrow(p, "IT.1.close", "IT.1"), "label"),
    "FFBD.R128": lambda p: setitem(function(p, "F.1"), "delves_to", None),
    "FFBD.R129": many_top,
    "FFBD.R132": lambda p: p.functions["functions"][0]["use_cases"].append("6"),
    "FFBD.R134": lambda p: setitem(p.plane["level_1_clusters"][0], "name", "Another name"),
})


class CleanProject(unittest.TestCase):
    def test_every_g1_rule_passes_on_the_clean_project(self):
        rules = Project().run()
        g1 = {k: r for k, r in rules.items() if G1_ID.match(k)}
        self.assertGreater(len(g1), 0)
        bad = {k: r["evidence"][:3] for k, r in g1.items() if r["status"] != "pass"}
        self.assertEqual(bad, {})

    def test_the_clean_project_has_no_not_run_rule(self):
        self.assertEqual([k for k, r in Project().run().items() if "not_run" in r and G1_ID.match(k)], [])

    def test_every_rule_of_the_table_has_a_mutation_and_no_no_rule_row_is_in_the_table(self):
        table = {r[0] for r in ffbd.G1_RULES}
        self.assertEqual(sorted(table - set(MUTATIONS)), [])
        self.assertEqual(sorted(set(MUTATIONS) - table), [])
        self.assertEqual(sorted(table & set(NO_RULE)), [])
        self.assertEqual(sorted(set(ffbd.G1_ROWS) - table), [])

    def test_every_row_of_the_section_has_a_rule_or_a_reason(self):
        every = {f"FFBD.R{i:02d}" if i < 10 else f"FFBD.R{i}" for i in range(1, 138)}
        self.assertEqual(sorted(every - set(ffbd.G1_ROWS) - set(NO_RULE)), [])
        self.assertEqual((len(ffbd.G1_ROWS), len(NO_RULE)), (116, 21))

    def test_every_rule_reports_its_own_id_as_the_row(self):
        rules = Project().run()
        for rid, _ in ((r[0], 0) for r in ffbd.G1_RULES):
            self.assertEqual(rules[rid]["guide_row"], rid)


class AbsentDocument(unittest.TestCase):
    """A phase document that the copy lacks. Its first rule fails. Every other rule of the document did not run."""

    def test_the_first_rule_fails_and_the_others_did_not_run(self):
        for key, first in (("0a", "FFBD.R40"), ("6", "FFBD.R62"), ("11", "FFBD.R72")):
            with self.subTest(key):
                if not any(r[0] == first for r in ffbd.G1_RULES):
                    self.skipTest(f"{first} is not written yet")
                p = Project()
                p.phase[key] = None
                rules = p.run()
                reason = f"the copy holds no module-3.{ffbd.PHASE_SLUGS[key]} document"
                mine = [r for r in ffbd.G1_RULES if r[2] == key]
                self.assertEqual([r[0] for r in mine if r[3]], [first])
                for rid, _, _, exists in mine:
                    cls = ffbd.G1_ROWS[rid]
                    entry = rules[rid + ".baseline" if cls == "record" else rid]
                    self.assertEqual((entry["status"], entry["evidence"]), ("fail", [reason]), rid)
                    self.assertEqual(entry.get("not_run", False), not exists, rid)
                    self.assertEqual(entry["class"], "stage", rid)
                    if cls == "record":
                        self.assertEqual((rules[rid]["status"], rules[rid]["class"]), ("pass", "record"), rid)

    def test_a_document_is_found_by_its_schema_with_or_without_v1(self):
        for suffix in ("", ".v1"):
            p = Project()
            p.phase["0a"]["_schema"] = f"module-3.{ffbd.PHASE_SLUGS['0a']}{suffix}"
            self.assertNotIn("not_run", p.run()["FFBD.R41"], suffix)
        p = Project()
        p.phase["0a"]["_schema"] = "module-3.other"
        self.assertEqual(p.run()["FFBD.R40"]["evidence"], [f"the copy holds no module-3.{ffbd.PHASE_SLUGS['0a']} document"])


class RowsAndInputs(unittest.TestCase):
    def test_a_missing_use_case_list_is_not_run_for_the_rules_that_need_it(self):
        p = Project()
        p.functions = None
        rules = p.run()
        for rid in ("FFBD.R118", "FFBD.R132"):
            entry = rules[rid + ".baseline" if ffbd.G1_ROWS[rid] == "record" else rid]
            self.assertIs(entry.get("not_run"), True, rid)
            self.assertEqual(entry["evidence"], ["the decomposition copy holds no functions file with use_cases"], rid)

    def test_both_names_of_an_open_gate_end_are_the_same_end(self):
        p = Project()
        for a in p.ffbd["arrows"]:  # AND.1 is drawn as AND.1.open in the clean project. Draw it as AND.1.
            a["from"] = "AND.1" if a["from"] == "AND.1.open" else a["from"]
            a["to"] = "AND.1" if a["to"] == "AND.1.open" else a["to"]
        rules = p.run()
        for rid in ("FFBD.R116", "FFBD.R121", "FFBD.R124", "FFBD.R125", "FFBD.R126"):
            self.assertEqual(failing(rules, rid), [], rid)

    def test_the_rules_do_not_read_the_spec(self):
        spec = {"functions": [{"id": "F.1.1", "entry": True, "multi_exit_reason": "r"}], "gates": [{"id": "OR.1", "router_reason": "r"}]}
        bare, with_spec = Project(), Project()
        with_spec.spec = spec
        mutate = MUTATIONS["FFBD.R116"]
        mutate(bare)
        mutate(with_spec)
        pick = lambda rules: {k: r["evidence"] for k, r in rules.items() if G1_ID.match(k)}
        self.assertEqual(pick(bare.run()), pick(with_spec.run()))
        self.assertTrue(failing(with_spec.run(), "FFBD.R116"))

    def test_a_record_rule_of_a_changed_function_is_a_record_failure_and_a_gate_never_is(self):
        p = Project()
        function(p, "F.1.1")["name"] = "The order reader"
        gate(p, "IT.1").pop("termination")
        p.changed = ["F.1.1"]
        rules = p.run()
        self.assertEqual((rules["FFBD.R114"]["status"], rules["FFBD.R114"]["evidence"]), ("fail", ["F.1.1"]))
        self.assertEqual(rules["FFBD.R117"]["status"], "pass")
        self.assertEqual(rules["FFBD.R117.baseline"]["evidence"], ["IT.1"])

    def test_a_malformed_copy_is_never_a_traceback(self):
        p = Project()
        p.ffbd["functions"] += ["x", {"id": 7}, {"id": "F.9", "name": "n"}]
        p.ffbd["arrows"] += [3, {"from": "F.1"}]
        p.ffbd["logic_gates"] += [{"kind": "OR"}, 5]
        p.ffbd["_upstream_refs"] = "x"
        p.ffbd["mermaid_paths"] = {"a": 1}
        p.phase["0a"]["functions"] = "x"
        p.phase["11"]["summary"] = []
        rules = p.run()
        self.assertTrue(failing(rules, "FFBD.R44"))
        self.assertTrue(failing(rules, "FFBD.R03"))


class PinnedFiles(unittest.TestCase):
    FILES = ("phase-0a-ingest-m2-handoff.schema.json", "phase-6-shortcuts-reference-blocks.schema.json",
             "phase-11-ffbd-to-decision-matrix.schema.json", "m3-ffbd.json")

    def test_each_pinned_file_is_in_sources_md_with_its_hash_and_the_commit(self):
        with open(os.path.join(SKILL, "references", "sources.md")) as f:
            text = f.read()
        self.assertIn("cfa37cd7", text)
        for name in self.FILES:
            path = os.path.join(SKILL, "references", name)
            self.assertIn(SC.sha256_bytes(path), text, name)
            self.assertIn(f"`{name}`", text, name)

    def test_the_report_lists_each_pinned_file_it_read_with_its_hash(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        report = SC.Report("ffbd", SCRIPT, tmp)
        p = Project()
        os.makedirs(os.path.join(tmp, "f"))
        for folder, name, doc in (("f", "data-flows-v1-2026-01-01.json", p.flows), ("p", "decomposition-plane-v1-2026-01-01.json", p.plane)):
            os.makedirs(os.path.join(tmp, folder), exist_ok=True)
            with open(os.path.join(tmp, folder, name), "w") as fh:
                json.dump(doc, fh)
        args = argparse.Namespace(docs={"ffbd-v1-2026-01-01.json": p.ffbd}, upstream={"data-flows": os.path.join(tmp, "f"),
                                                                                       "decomposition": os.path.join(tmp, "p")}, spec=None, page=None)
        ffbd.contract_check(args, report)
        got = {s["path"]: s for s in report.sources}
        for name in self.FILES:
            src = got[f"skills/ffbd/references/{name}"]
            self.assertEqual((src["commit"], src["sha256"]), ("cfa37cd7", SC.sha256_bytes(os.path.join(SKILL, "references", name))))

    def test_the_pinned_phase_schemas_are_the_generated_files_of_c1v(self):
        for name, title in (("phase-0a-ingest-m2-handoff", "Phase0aIngestM2Handoff"), ("phase-6-shortcuts-reference-blocks",
                            "Phase6ShortcutsReferenceBlocks"), ("phase-11-ffbd-to-decision-matrix", "Phase11FfbdToDecisionMatrix")):
            with open(os.path.join(SKILL, "references", f"{name}.schema.json")) as f:
                self.assertEqual(json.load(f)["title"], title)


class ReadingsOfTheSource(unittest.TestCase):
    def test_r24_takes_a_guard_or_a_termination_on_any_gate_as_the_refine_does(self):
        p = Project()
        g = gate(p, "IT.1")
        g["guard"], g["termination"] = "a guard", ""
        rules = p.run()
        self.assertEqual(failing(rules, "FFBD.R24"), [])
        self.assertTrue(failing(rules, "FFBD.R117"))  # R117 is the IT rule of the prompt, and K7 is the strict reading

    def test_r09_takes_a_nested_id_of_any_depth_when_its_parent_is_listed(self):
        p = Project()
        p.ffbd["functions"].append(new_function("F.1.1.1", "Read one line"))
        self.assertEqual(failing(p.run(), "FFBD.R09"), [])
        remove_functions(p, lambda i: i == "F.1.1")
        self.assertTrue(failing(p.run(), "FFBD.R09"))

    def test_r77_without_the_phase_0a_document_is_not_run_unless_the_form_already_fails(self):
        p = Project()
        p.phase["0a"] = None
        entry = p.run()["FFBD.R77.baseline"]
        self.assertIs(entry.get("not_run"), True)
        self.assertIn("not judged", entry["evidence"][0])
        flat(p)["abstract_name"] = "ReadOrder"
        entry = p.run()["FFBD.R77.baseline"]
        self.assertEqual((entry["status"], entry.get("not_run")), ("fail", None))


class FullPass(unittest.TestCase):
    """One copy and one spec on which every rule of the stage passes, run through the command line."""

    def write(self, tmp, folder, name, doc):
        os.makedirs(os.path.join(tmp, folder), exist_ok=True)
        with open(os.path.join(tmp, folder, name), "w") as f:
            json.dump(doc, f)

    def project(self):
        p = Project()
        for a in p.ffbd["arrows"]:  # The older checks K4 and K6 know a gate end as <id> or <id>.close, and not as <id>.open.
            a["from"] = "AND.1" if a["from"] == "AND.1.open" else a["from"]
            a["to"] = "AND.1" if a["to"] == "AND.1.open" else a["to"]
        function(p, "F.1.1")["source_cc"] = ["CC.1"]
        return p

    def spec(self, p):
        leaves = [f for f in p.ffbd["functions"] if f["id"].count(".") == 2]
        flow = {f["id"]: f["inputs"][0]["ref"] for f in leaves}
        return {"groups": [{"id": f"F.{g}", **({"entry": True} if g == 1 else {"exit": True} if g == 5 else {})} for g in range(1, 6)],
                "functions": [{"id": f["id"], "flows": [flow[f["id"]]], **({"entry": True} if f["id"] == "F.1.1" else {})}
                              | ({"exit": True} if f["id"] == "F.5.3" else {}) for f in leaves],
                "gates": [{"id": "OR.1", "diagram": "F.2"}, {"id": "AND.1", "diagram": "F.3"}, {"id": "IT.1", "diagram": "F.4"}],
                "arrows": [{"from": "F.3", "to": "F.4", "kind": "precedes", "kind_reason": "the carrier comes a day later"},
                           {"from": "IT.1.close", "to": "IT.1", "kind": "precedes", "label": "until the batch is empty",
                            "kind_reason": "the next round starts later"}]}

    def test_the_command_exits_0_with_no_failing_and_no_not_run_rule(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        p = self.project()
        self.write(tmp, "copy", "ffbd-v1-2026-01-01.json", p.ffbd)
        self.write(tmp, "copy", "merge-provenance.json", {"_schema": "prd.change-merge.v1", "stage": "ffbd", "change_records": []})
        for key, doc in p.phase.items():
            self.write(tmp, "copy", f"phase-{key}.json", doc)
        self.write(tmp, "flows", "data-flows-v1-2026-01-01.json", p.flows)
        self.write(tmp, "plane", "decomposition-plane-v1-2026-01-01.json", p.plane)
        self.write(tmp, "plane", "decomposition-functions-v1-2026-01-01.json", p.functions)
        self.write(tmp, ".", "spec.json", self.spec(p))
        report = os.path.join(tmp, "report.json")
        r = subprocess.run([sys.executable, SCRIPT, "check", "--copy", os.path.join(tmp, "copy"), "--report", report,
                            "--upstream", f"data-flows={os.path.join(tmp, 'flows')}", "--upstream", f"decomposition={os.path.join(tmp, 'plane')}",
                            "--spec", os.path.join(tmp, "spec.json")], capture_output=True, text=True)
        with open(report) as f:
            doc = json.load(f)
        bad = {x["rule_id"]: x["evidence"][:3] for x in doc["rules"] if x["status"] == "fail"}
        self.assertEqual(bad, {}, r.stdout + r.stderr)
        self.assertEqual((r.returncode, r.stderr, doc["verdict"]), (0, "", "pass"))
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 0})
        self.assertEqual([x["rule_id"] for x in doc["rules"] if "not_run" in x], [])
        self.assertEqual(SC.report_problems(doc), [])
        self.assertGreaterEqual(len(doc["rules"]), 200)


# ---------------------------------------------------------------- the fold path: one well-formed record of each kind can fold

def counts(rules):
    """record and stage failures of a report. A rule that did not run is left out, as the gate leaves it out."""
    n = lambda cls: sum(max(1, len(r["evidence"])) for r in rules.values()
                        if r["class"] == cls and r["status"] == "fail" and not r.get("not_run"))
    return {"record_failures": n("record"), "stage_failures": n("stage")}


def rec(rid, action, kind, body=None):
    r = {"id": rid, "action": action, "kind": kind, "up": ["CR-51"]}
    if body is not None:
        r["body"] = body
    return r


def arw(a, b, kind="trigger", **kw):
    return {"from": a, "to": b, "kind": kind, **kw}


def arrow_rec(rid, action, a, b, kind="trigger", **kw):
    """An arrow record. The body names the arrow by from, to and kind, and carries the record ID so that a fault is the record's."""
    return rec(rid, action, "arrow", {"id": rid, **arw(a, b, kind, **kw)})


def settle_body(**kw):
    body = {"name": "Settle the account", "type": "functional", "uncertainty": "green", "delves_to": None,
            "inputs": [{"kind": "data_flow", "ref": "DE.16"}], "outputs": [], "source_uc": "5", "source_cc": [],
            "arrows": [arw("F.5.1", "F.5.4"), arw("F.5.4", "F.5.2")], "replaces_arrows": [arw("F.5.1", "F.5.2")]}
    body.update(kw)
    return body


def settle_companions(p):
    """What the other stages add with F.5.4: the flow DE.16 in data-flows, the entity C5.4 and its use case in decomposition."""
    p.flows["entries"].append({"id": "DE.16", "source": "EXT.01", "sink": "P.1"})
    p.plane["level_1_clusters"][4]["entities"].append("C5.4 Settle the account")
    p.functions["functions"].append({"id": "C5.4", "name": "Settle the account", "use_cases": ["5"]})


def element_body(p, fid_):
    return {k: v for k, v in function(p, fid_).items() if k != "id"}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind goes through apply, the live merge targets and the check, and raises no failure."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        with open(os.path.join(CHANGE, "stages.json")) as f:
            cls.targets = json.load(f)["merge_targets"]["ffbd"]

    @staticmethod
    def project():
        p = Project()
        p.phase = {"0a": None, "6": None, "11": None}  # No manifest lists a phase document, so the copy holds none.
        return p

    def merge(self, p, records):
        """Merge the records into p.ffbd with the live targets, as merge.py does. Returns landed, errors, changed, effects."""
        docs = {"ffbd-v1-2026-01-01.json": p.ffbd}
        landed, errors, changed, effects = {}, [], [], []
        for r in records:
            rid = str(r["id"])
            hits = self.MG.targets_for(self.targets, docs, rid)
            if not hits and r.get("kind") == "stage_effect":
                effects.append(rid)
                continue
            for t, name in hits:
                landed.setdefault(rid, []).append(t["pointer"])
                self.MG.apply_record(docs[name], name, t, r, errors)
            for i in [rid] + [self.MG.element_id(t, rid) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
        return landed, errors, changed, effects

    def fold(self, records, start=None, companions=None):
        """apply, merge and check one change. start(p) prepares the project the change starts from."""
        clean = counts(self.project().run())
        p = self.project()
        if start:
            start(p)
        problems = ffbd.contract_apply(copy_of(records), None)
        landed, errors, changed, effects = self.merge(p, copy_of(records))
        if companions:
            companions(p)
        p.changed = changed
        after = counts(p.run())
        self.assertEqual(problems, [])
        self.assertEqual(errors, [])
        self.assertEqual(after["record_failures"], 0, after)
        self.assertLessEqual(after["stage_failures"], clean["stage_failures"], (after, clean))
        return landed, changed, effects, p

    def test_a_function_with_its_arrows_adds_and_the_arrows_it_replaces_go(self):
        landed, changed, _, p = self.fold([rec("F.5.4", "add", "function", settle_body())], companions=settle_companions)
        self.assertEqual(landed, {"F.5.4": ["/functions"]})
        self.assertIn("F.5.4", changed)
        self.assertNotIn("arrows", function(p, "F.5.4"))
        pairs = {(a["from"], a["to"]) for a in p.ffbd["arrows"]}
        self.assertTrue({("F.5.1", "F.5.4"), ("F.5.4", "F.5.2")} <= pairs and ("F.5.1", "F.5.2") not in pairs)

    def test_a_function_revises_with_a_whole_body(self):
        def revise(p):
            body = element_body(p, "F.5.2")
            body["uncertainty"] = "yellow"
            return [rec("F.5.2", "revise", "function", body)]
        landed, _, _, p = self.fold(revise(self.project()))
        self.assertEqual(landed, {"F.5.2": ["/functions"]})
        self.assertEqual(function(p, "F.5.2")["uncertainty"], "yellow")

    def test_a_function_retires_with_the_arrows_that_touch_it(self):
        def start(p):  # The change starts with F.5.4 in the file. The other stages are as in the clean project.
            self.merge(p, [rec("F.5.4", "add", "function", settle_body())])
        records = [rec("F.5.4", "retire", "function"), arrow_rec("ARW.F.5.1.F.5.2", "add", "F.5.1", "F.5.2")]
        landed, _, _, p = self.fold(records, start=start)
        self.assertEqual(landed["F.5.4"], ["/functions"])
        self.assertEqual([f for f in p.ffbd["functions"] if f["id"] == "F.5.4"], [])
        self.assertEqual([a for a in p.ffbd["arrows"] if "F.5.4" in (a["from"], a["to"])], [])

    def gate_records(self):
        return [rec("IT.2", "add", "logic_gate", {"kind": "IT", "open_pos": "node IT.2", "close_pos": "node IT.2.close",
                                                  "purpose": "p", "termination": "the account is settled"}),
                arrow_rec("ARW.F.5.1.F.5.2", "retire", "F.5.1", "F.5.2"), arrow_rec("ARW.F.5.2.F.5.3", "retire", "F.5.2", "F.5.3"),
                arrow_rec("ARW.IT.2.1", "add", "F.5.1", "IT.2"), arrow_rec("ARW.IT.2.2", "add", "IT.2", "F.5.2"),
                arrow_rec("ARW.IT.2.3", "add", "F.5.2", "IT.2.close"),
                arrow_rec("ARW.IT.2.4", "add", "IT.2.close", "IT.2", label="until the account is settled"),
                arrow_rec("ARW.IT.2.5", "add", "IT.2.close", "F.5.3")]

    def test_a_gate_adds_with_its_open_and_close_arrows(self):
        landed, changed, _, p = self.fold(self.gate_records())
        self.assertEqual(landed["IT.2"], ["/logic_gates"])
        self.assertEqual(landed["ARW.IT.2.4"], ["/arrows"])
        self.assertIn("IT.2", changed)
        self.assertEqual(gate(p, "IT.2")["id"], "IT.2")
        pairs = {(a["from"], a["to"]) for a in p.ffbd["arrows"]}
        self.assertTrue({("F.5.1", "IT.2"), ("IT.2.close", "IT.2"), ("IT.2.close", "F.5.3")} <= pairs)
        self.assertTrue(not ({("F.5.1", "F.5.2"), ("F.5.2", "F.5.3")} & pairs))

    def test_a_gate_revises_with_a_whole_body(self):
        def revise(p):
            return [rec("OR.1", "revise", "logic_gate", {**{k: v for k, v in gate(p, "OR.1").items() if k != "id"}, "purpose": "Pick a path"})]
        landed, _, _, p = self.fold(revise(self.project()))
        self.assertEqual(landed, {"OR.1": ["/logic_gates"]})
        self.assertEqual(gate(p, "OR.1")["purpose"], "Pick a path")

    def test_an_arrow_adds_and_revises_by_its_ends_and_kind(self):
        added = [arrow_rec("ARW.OR.1.F.3.1", "add", "OR.1", "F.3.1", label="skip the review")]
        landed, _, _, p = self.fold(added)
        self.assertEqual(landed, {"ARW.OR.1.F.3.1": ["/arrows"]})
        self.assertIn(("OR.1", "F.3.1"), {(a["from"], a["to"]) for a in p.ffbd["arrows"]})
        revised = [arrow_rec("ARW.F.1.1.F.1.2", "revise", "F.1.1", "F.1.2", label="priced")]
        _, _, _, p = self.fold(revised)
        self.assertEqual(arrow(p, "F.1.1", "F.1.2").get("label"), "priced")

    def test_a_data_block_adds_revises_and_retires_by_its_name(self):
        block = lambda **kw: {"name": "Price list", "feeds": ["F.1.2"], "source_actor": "Supplier", "data_flow_refs": ["DE.02"], **kw}
        landed, changed, _, p = self.fold([rec("DB.2", "add", "data_block", block())])
        self.assertEqual(landed, {"DB.2": ["/data_blocks"]})
        self.assertEqual([b["name"] for b in p.ffbd["data_blocks"]], ["Order form", "Price list"])
        _, _, _, p = self.fold([rec("DB.1", "revise", "data_block", {"name": "Order form", "feeds": ["F.1.1", "F.1.2"],
                                                                      "source_actor": "Client", "data_flow_refs": ["DE.01"]})])
        self.assertEqual(p.ffbd["data_blocks"][0]["feeds"], ["F.1.1", "F.1.2"])
        _, _, _, p = self.fold([rec("DB.1", "retire", "data_block", {"name": "Order form", "feeds": [], "source_actor": "Client"})])
        self.assertEqual(p.ffbd["data_blocks"], [])

    def test_a_cross_cutting_row_adds_with_the_function_that_cites_it_and_revises(self):
        def records(p):
            body = element_body(p, "F.1.2")
            body["source_cc"] = ["CC.2"]
            return [rec("CC.2", "add", "cross_cutting", {"name": "Check the grant", "applies_to": "every run"}),
                    rec("F.1.2", "revise", "function", body)]
        landed, changed, _, p = self.fold(records(self.project()))
        self.assertEqual(landed["CC.2"], ["/cross_cutting_pervasive"])
        self.assertEqual([c["id"] for c in p.ffbd["cross_cutting_pervasive"]], ["CC.1", "CC.2"])
        self.assertIn("F.1.2", changed)
        landed, _, _, p = self.fold([rec("CC.1", "revise", "cross_cutting", {"name": "Log every write and read", "applies_to": "every function"})])
        self.assertEqual(p.ffbd["cross_cutting_pervasive"][0]["name"], "Log every write and read")

    def test_a_stage_effect_matches_no_target_and_goes_to_the_effects_file(self):
        records = [rec("EFF.ffbd.CR-51", "add", "stage_effect", {"effect": "No function changes."})]
        self.assertEqual(ffbd.contract_apply(copy_of(records), None), [])
        _, changed, effects, _ = self.fold(records)
        self.assertEqual(effects, ["EFF.ffbd.CR-51"])

    def test_every_record_id_of_a_change_matches_one_live_target(self):
        for rid, pointer in (("F.5.4", "/functions"), ("IT.2", "/logic_gates"), ("OR.17", "/logic_gates"), ("AND.9", "/logic_gates"),
                             ("CC.2", "/cross_cutting_pervasive"), ("DB.2", "/data_blocks"), ("ARW.IT.2.1", "/arrows")):
            hits = self.MG.targets_for(self.targets, {"ffbd-v1-2026-01-01.json": {}}, rid)
            self.assertEqual([t["pointer"] for t, _ in hits], [pointer], rid)

    def test_a_new_function_raises_r75_when_a_phase_11_document_exists_and_lists_no_such_function(self):
        p = Project()  # The clean project holds a phase 11 document with a flat list of the 20 functions.
        self.merge(p, [rec("F.5.4", "add", "function", settle_body())])
        settle_companions(p)
        self.assertEqual(failing(p.run(), "FFBD.R75")[0]["evidence"], ["F.5.4 is not in functions_flat_list"])


class ApplyAgreesWithCheck(unittest.TestCase):
    """apply refuses a record that a rule of the check would refuse, and accepts the records of every kind the targets take."""

    def refused(self, record):
        return ffbd.contract_apply([copy_of(record)], None)

    def test_a_good_record_of_each_kind_is_accepted(self):
        records = [rec("F.5.4", "add", "function", settle_body()), rec("OR.9", "add", "logic_gate", {
                       "kind": "OR", "open_pos": "o", "close_pos": "c", "purpose": "p", "guard": "g"}),
                   rec("AND.9", "revise", "logic_gate", {"kind": "AND", "open_pos": "o", "close_pos": "c", "purpose": "p", "guard": "g"}),
                   rec("CC.2", "add", "cross_cutting", {"name": "n", "applies_to": "a"}),
                   rec("DB.2", "add", "data_block", {"name": "n", "feeds": [], "source_actor": "s"}),
                   arrow_rec("ARW.1", "add", "F.1.1", "F.1.2"), rec("F.5.4", "retire", "function"), rec("OR.9", "retire", "logic_gate"),
                   rec("CC.2", "retire", "cross_cutting"), rec("EFF.ffbd.CR-51", "add", "stage_effect", {"effect": "e"})]
        self.assertEqual(ffbd.contract_apply(records, None), [])

    def test_a_function_that_cites_no_use_case_is_refused_as_r118_refuses_it(self):
        for body in (settle_body(source_uc=""), settle_body(source_uc=" , "), {k: v for k, v in settle_body().items() if k != "source_uc"}):
            problems = self.refused(rec("F.5.4", "add", "function", body))
            self.assertTrue(any("FFBD.R118" in x for x in problems), problems)
        p = self.project_with(settle_body(source_uc=""))
        self.assertTrue(failing(p.run(), "FFBD.R118"))

    def test_a_function_name_that_reads_as_a_noun_phrase_is_refused_as_r114_refuses_it(self):
        problems = self.refused(rec("F.5.4", "add", "function", settle_body(name="The settlement module")))
        self.assertTrue(any("FFBD.R114" in x for x in problems), problems)
        self.assertTrue(failing(self.project_with(settle_body(name="The settlement module")).run(), "FFBD.R114"))

    def test_a_carried_arrow_that_the_schema_refuses_is_refused(self):
        for field, value in (("arrows", [{"from": "a"}]), ("replaces_arrows", [{"from": "F.5.1", "to": "F.5.2", "kind": "maybe"}])):
            problems = self.refused(rec("F.5.4", "add", "function", settle_body(**{field: value})))
            self.assertTrue(any(f"{field}/0" in x for x in problems), problems)

    def test_a_gate_without_a_guard_or_a_termination_is_refused_as_r24_and_r117_refuse_it(self):
        base = {"kind": "OR", "open_pos": "o", "close_pos": "c", "purpose": "p"}
        self.assertTrue(any("FFBD.R24" in x for x in self.refused(rec("OR.9", "add", "logic_gate", base))))
        it = self.refused(rec("IT.9", "add", "logic_gate", {**base, "kind": "IT", "guard": "g"}))
        self.assertTrue(any("FFBD.R117" in x for x in it), it)
        self.assertTrue(self.refused(rec("OR.9", "add", "logic_gate", {**base, "kind": "XOR", "guard": "g"})))
        self.assertTrue(self.refused(rec("OR.9", "add", "logic_gate", {**base, "guard": "g", "id": "OR.8"})))

    def test_an_arrow_the_schema_refuses_is_refused_and_an_arrow_or_block_retire_needs_the_fields_that_name_it(self):
        self.assertTrue(self.refused(arrow_rec("ARW.1", "add", "F.1.1", "F.1.2", kind="maybe")))
        self.assertTrue(self.refused(rec("ARW.1", "retire", "arrow")))
        self.assertTrue(self.refused(rec("ARW.1", "retire", "arrow", {"from": "F.1.1", "to": "F.1.2"})))
        self.assertTrue(self.refused(rec("DB.2", "add", "data_block", {"feeds": [], "source_actor": "s"})))
        self.assertTrue(self.refused(rec("DB.2", "retire", "data_block")))
        self.assertTrue(self.refused(rec("CC.2", "add", "cross_cutting", {"name": "n"})))

    def test_an_id_the_targets_do_not_take_is_refused(self):
        for rid in ("X.1", "XOR.1", "CC.R01", "CC.", "DB", "ARW"):
            self.assertTrue(self.refused(rec(rid, "add", "function", {"name": "n"})), rid)

    def project_with(self, body):
        p = FoldPath.project()
        FoldPath.setUpClass()
        landed, errors, changed, _ = FoldPath("test_every_record_id_of_a_change_matches_one_live_target").merge(p, [rec("F.5.4", "add", "function", copy_of(body))])
        settle_companions(p)
        p.changed = changed
        return p


class ArrowOwner(unittest.TestCase):
    """The failure of an arrow is the failure of the record that holds it, when the change names that record."""

    def test_a_bad_arrow_that_carries_the_id_of_its_record_is_a_failure_of_that_record(self):
        p = Project()
        p.ffbd["arrows"].append({"id": "ARW.9", "from": "OR.1", "to": "F.3.1", "kind": "maybe"})
        p.changed = ["ARW.9"]
        self.assertEqual(p.run()["FFBD.R20"]["evidence"], ["ARW.9"])

    def test_a_bad_arrow_that_a_revised_function_carries_is_a_failure_of_that_function_at_either_end(self):
        for ends in (("F.5.1", "F.5.4"), ("F.5.4", "F.5.2")):
            p = Project()
            p.ffbd["functions"].append(new_function("F.5.4", "Settle the account"))
            p.ffbd["arrows"].append({"from": ends[0], "to": ends[1], "kind": "maybe"})
            p.changed = ["F.5.4"]
            self.assertEqual(p.run()["FFBD.R20"]["evidence"], ["F.5.4"], ends)

    def test_with_no_end_named_by_the_change_the_arrow_counts_for_the_function_at_its_from_end(self):
        p = Project()
        p.ffbd["arrows"].append({"from": "F.5.1", "to": "F.5.2", "kind": "maybe"})
        p.changed = ["F.1.1"]
        entry = p.run()
        self.assertEqual((entry["FFBD.R20"]["evidence"], entry["FFBD.R20.baseline"]["evidence"]), ([], ["F.5.1"]))


def copy_of(value):
    return json.loads(json.dumps(value))


class OneBreakOneFailure(unittest.TestCase):
    def test_each_rule_fails_when_its_one_thing_is_broken(self):
        for rid, mutate in sorted(MUTATIONS.items(), key=lambda kv: int(kv[0].split("R")[1])):
            with self.subTest(rid):
                p = Project()
                mutate(p)
                rules = p.run()
                self.assertTrue(failing(rules, rid), f"{rid} did not fail")
                self.assertEqual([k for k, r in rules.items() if "not_run" in r and k.startswith(rid)], [], rid)


if __name__ == "__main__":
    unittest.main()
