"""G-1 rule definitions (FFBD.R01..FFBD.R134) and contract_apply for ffbd.py."""
from __future__ import annotations

import collections
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stage_contract as SC  # noqa: E402
import ffbd_checks as FC  # noqa: E402
import ffbd_g1_core as FGC  # noqa: E402

FUNCS, ARROWS, GATES = ("functions",), ("arrows",), ("logic_gates",)
FLOWS, BRANCHING, ACTORS = ("use_case_flows",), ("use_case_flows", "branching"), ("boundary", "external_actors")
FLAT, CRITERIA, ALTERNATIVES = ("functions_flat_list",), ("candidate_performance_criteria",), ("alternatives_to_compare",)
BUDGETS = ("performance_budgets_inherited_from_module_2",)
TOP = re.compile(r"F\.\d+")
NOUN_PHRASE = re.compile(r"^(The |A |An |[A-Z][a-z]+\s(Module|Service|System|Component|Manager))")
RECORD_ID = r"^(F(\.\d+)+|(AND|OR|IT)\.\d+|CC\.\d+|DB\..+|ARW\..+|EFF\.ffbd\..+)$"
RECORD_KINDS = (
    (FC.FUNCTION_ID, "functions"),
    (re.compile(r"^(AND|OR|IT)\.\d+$"), "logic_gates"),
    (re.compile(r"^CC\.\d+$"), "cross_cutting_pervasive"),
    (re.compile(r"^DB\."), "data_blocks"),
    (re.compile(r"^ARW\."), "arrows"),
)


def _rule(rule_id, evaluator, phase=None):
    if rule_id not in FGC.G1_ROWS:
        raise ValueError(f"{rule_id} is not a G-1 row of this stage")
    return (rule_id, evaluator, phase, False)


def _exists_rule(rule_id, phase, keep):
    if rule_id not in FGC.G1_ROWS:
        raise ValueError(f"{rule_id} is not a G-1 row of this stage")
    return (rule_id, FGC.frag(keep, extras=(phase, None)), phase, True)


def _phase_rule(rule_id, phase_keep, elem_more=(None, None)):
    phase, keep = phase_keep
    elem, more = elem_more
    return _rule(rule_id, FGC.frag(keep, elem=elem, extras=(phase, more)), phase=phase)


def function_ids_follow_nesting(c):
    ids = {f["id"] for _, f in FGC.listed(c.doc.get("functions")) if isinstance(f.get("id"), str)}
    return [FGC.fid(f, i) for i, f in FGC.listed(c.doc.get("functions"))
            if not (isinstance(f.get("id"), str) and re.fullmatch(r"F(\.\d+)+", f["id"]) and (f["id"].count(".") == 1 or f["id"].rsplit(".", 1)[0] in ids))]


def data_flow_input_refs_match_pattern(c):
    ref = c.schema["ffbd"]["properties"]["functions"]["items"]["properties"]["inputs"]["items"]["anyOf"][0]["properties"]["ref"]
    pattern = re.compile(ref["pattern"])
    return [FGC.fid(f, i) for i, f in FGC.listed(c.doc.get("functions")) for x in FGC.input_items(f)
            if x.get("kind") == "data_flow" and not (isinstance(x.get("ref"), str) and pattern.search(x["ref"]))]


def gate_has_guard_or_termination(c):
    return [FGC.gate_id(g, i) for i, g in FGC.listed(c.doc.get("logic_gates"))
            if not any(isinstance(g.get(k), str) and g[k].strip() for k in ("guard", "termination"))]


def _relative_mermaid_paths(c):
    if not isinstance(c.doc.get("mermaid_paths"), list):
        return []
    return [f"/mermaid_paths/{i} {p} is not a relative path" for i, p in enumerate(c.doc["mermaid_paths"])
            if isinstance(p, str) and (p.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", p))]


def _ready_phase_0a_checkpoints(c):
    return [f"checkpoint {x.get('uc_id')} has cross_ref_pass {x.get('cross_ref_pass')}, and ready_for_m3_phase_1 is true"
            for _, x in FGC.listed(c.phase["0a"].get("per_uc_checkpoints"))
            if c.phase["0a"].get("ready_for_m3_phase_1") is True and x.get("cross_ref_pass") is not True]


def use_case_primitives_are_flows(c):
    flows = {x.get("use_case_id") for _, x in FGC.listed(c.phase["0a"].get("use_case_flows"))}
    return [f"{x.get('uc_id')} has operational primitives and no use case flow"
            for _, x in FGC.listed(c.phase["0a"].get("per_uc_checkpoints"))
            if x.get("operational_primitives_present") is True and x.get("uc_id") not in flows]


def reference_title_equals_function_name(c):
    names = {f["id"]: f["name"] for f in c.funcs}
    return [FGC.pointer(["reference_blocks", i], "6") for i, b in FGC.listed(c.phase["6"].get("reference_blocks"))
            if isinstance(b.get("ref_block_id"), str) and b["ref_block_id"].endswith(" Ref")
            and names.get(b["ref_block_id"][:-4]) != b.get("referenced_diagram_title")]


def _cache_kb_source(c):
    md = (c.phase["6"].get("cache_ttl_sec") or {}).get("math_derivation")
    if isinstance(md, dict) and md.get("kb_source") != "cache method note":
        return [f"/cache_ttl_sec/math_derivation/kb_source is {md.get('kb_source')!r}, not 'cache method note'"]
    return []


def has_math(x):
    return isinstance(x, dict) and isinstance(x.get("formula"), str) and isinstance(x.get("kb_source"), str)


def flat_list_holds_every_function(c):
    have = {b.get("block_id") for _, b in FGC.listed(c.phase["11"].get("functions_flat_list"))}
    return [f"{f['id']} is not in functions_flat_list" for f in c.funcs if f["id"] not in have]


def abstract_name_matches_function(c):
    found = FGC.frag({"functions_flat_list": {"abstract_name": True}}, elem=FLAT, extras=("11", None))(c)
    if c.phase["0a"] is None:
        if found:
            return found
        raise FGC.NotRun(f"the copy holds no module-3.{FGC.PHASE_SLUGS['0a']} document, so the match with the M2 function names is not judged")
    names = {x.get("name") for _, x in FGC.listed(c.phase["0a"].get("functions"))}
    return found + [FGC.pointer(["functions_flat_list", i], "11") for i, b in FGC.listed(c.phase["11"].get("functions_flat_list"))
                    if isinstance(b.get("abstract_name"), str) and b["abstract_name"] not in names]


def kb_source_is(path, source):
    def run(c):
        node = c.phase["11"]
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        return [f"/{'/'.join(path)}/kb_source is {node.get('kb_source')!r}, not {source!r}"] \
            if isinstance(node, dict) and node.get("kb_source") != source else []
    return run


def module_4_readiness_is_earned(c):
    p = c.phase["11"]
    if p.get("ready_for_module_4") is not True:
        return []
    crit, alts, out = p.get("candidate_performance_criteria"), p.get("alternatives_to_compare"), []
    if not (isinstance(crit, list) and len(crit) >= 6):
        out.append("ready_for_module_4 is true with fewer than 6 criteria")
    if not (isinstance(alts, list) and len(alts) >= 2):
        out.append("ready_for_module_4 is true with fewer than 2 alternatives")
    missing = [i for i, x in enumerate(crit if isinstance(crit, list) else []) if not (isinstance(x, dict) and has_math(x.get("math_derivation")))]
    if missing or not has_math((p.get("peak_RPS") or {}).get("math_derivation") if isinstance(p.get("peak_RPS"), dict) else None):
        out.append("ready_for_module_4 is true and a math derivation is missing")
    return out


def engine_values(c, decision_id):
    for d in c.engine.get("decisions", []):
        if d.get("decision_id") == decision_id:
            rules = d["function"]["rules"]
            return [r["value"] for r in rules if "value" in r] + [r["default"]["value"] for r in rules if "default" in r]
    raise FGC.NotRun(f"{decision_id} is not in the pinned engine file")


def box_kind_rule(decision_id):
    def run(c):
        allowed = set(engine_values(c, decision_id))
        family = next(iter(allowed)).rsplit(".", 1)[0] + "."
        kinds = [(FGC.fid(f, i), f["box_kind"]) for i, f in FGC.listed(c.doc.get("functions")) if isinstance(f.get("box_kind"), str)]
        out = [f"{i} has box_kind {k}" for i, k in kinds if k.startswith(family) and k not in allowed]
        if not any(k in allowed for _, k in kinds):
            out.append(f"no function has a box_kind of {', '.join(sorted(allowed))}")
        return out
    return run


def top_ids(c):
    return [f["id"] for f in c.funcs if TOP.fullmatch(f["id"])]


def parent_of(fid_):
    return fid_.rsplit(".", 1)[0]


def child_counts(c):
    return collections.Counter(parent_of(f["id"]) for f in c.funcs if f["id"].count(".") >= 2)


def gate_nodes(g):
    return {g, g + ".open"}, g + ".close"


def drawn(c, nodes):
    return any(a["from"] in nodes or a["to"] in nodes for a in c.arrows)


def leaving(c, nodes):
    return [a for a in c.arrows if a["from"] in nodes]


def gates_of(c, *kinds):
    return [g for g in c.gates if g["kind"] in kinds]


def labeled(a):
    return isinstance(a.get("label"), str) and bool(a["label"].strip())


def arrow_ends_are_known(c):
    known = {f["id"] for f in c.funcs} | {n for g in c.gates for n in (g["id"], g["id"] + ".open", g["id"] + ".close")}
    out = [FGC.arrow_owner(a, i, c.changed) for i, a in enumerate(c.arrows) if a["from"] not in known or a["to"] not in known]
    return out + ([] if c.arrows else ["(no arrows)"])


def uc_list(c):
    if c.uc_ids is None:
        raise FGC.NotRun("the decomposition copy holds no functions file with use_cases")
    return c.uc_ids


def cited(f):
    return [x for x in re.split(r"[,\s]+", f["source_uc"].strip()) if x] if isinstance(f.get("source_uc"), str) else []


def function_cites_listed_use_cases(c):
    known = uc_list(c)
    return [FGC.fid(f, i) for i, f in FGC.listed(c.doc.get("functions")) if not cited(f) or any(u not in known for u in cited(f))]


def offline_inputs_are_recorded(c):
    refs = c.doc.get("_upstream_refs") if isinstance(c.doc.get("_upstream_refs"), dict) else {}
    named = [(f"/_upstream_refs/{k}", refs.get(k)) for k in ("scope_tree", "context_diagram", "data_flows", "ffbd_top_level")]
    named += [(f"/{k}", c.doc.get(k)) for k in ("system_name", "produced_by", "_output_path")]
    return [f"{where} is empty" for where, v in named if not (isinstance(v, str) and v.strip())]


def parent_function_delves_to_children(c):
    ids, kids = {f["id"] for f in c.funcs}, child_counts(c)
    out = [f["id"] for f in c.funcs if kids[f["id"]] and not (isinstance(f.get("delves_to"), str) and f["delves_to"])]
    return out + [f["id"] for f in c.funcs if f["id"].count(".") >= 2 and parent_of(f["id"]) not in ids]


def diagram_size_is_bounded(c):
    sizes = collections.Counter({"F.0": len(top_ids(c))})
    sizes.update(parent_of(f["id"]) for f in c.funcs if f["id"].count(".") >= 2)
    return [f"{d} holds {n} functions, the most is about 15" for d, n in sorted(sizes.items()) if n > 15]


def use_case_has_function(c):
    cites = {u for f in c.funcs for u in cited(f)}
    return [f"use case {u} has no function" for u in sorted(uc_list(c), key=FC.natkey) if u not in cites]


def function_names_a_cluster(c):
    clusters = [x for _, x in FGC.listed(c.plane.get("level_1_clusters"))]
    cluster_names = {x.get("name") for x in clusters}
    entity_names = {e.partition(" ")[2] for x in clusters for e in (x.get("entities") if isinstance(x.get("entities"), list) else [])
                    if isinstance(e, str)}
    named = isinstance(c.plane.get("decomposition_plane"), str) and c.plane["decomposition_plane"].strip()
    return ([] if named else ["(the decomposition plane has no name)"]) + [
        f["id"] for f in c.funcs if f["name"] not in (cluster_names if TOP.fullmatch(f["id"]) else entity_names)]


_BATCH1 = (
    _rule("FFBD.R01", FGC.frag({"_schema": True})),
    _rule("FFBD.R02", FGC.frag({"_output_path": True})),
    _rule("FFBD.R03", FGC.frag({"_upstream_refs": True})),
    _rule("FFBD.R04", FGC.frag({"produced_at": True, "system_name": True})),
    _rule("FFBD.R05", FGC.frag({"produced_by": True})),
    _rule("FFBD.R06", FGC.frag({"top_level_diagram_id": True})),
    _rule("FFBD.R07", FGC.frag({"functions": ("only", "type", "minItems")})),
    _rule("FFBD.R08", FGC.frag({"functions": {"id": True}}, elem=FUNCS)),
    _rule("FFBD.R09", function_ids_follow_nesting),
    _rule("FFBD.R10", FGC.frag({"functions": {"name": True}}, elem=FUNCS)),
    _rule("FFBD.R11", FGC.frag({"functions": {"type": True}}, elem=FUNCS)),
    _rule("FFBD.R12", FGC.frag({"functions": {"uncertainty": True}}, elem=FUNCS)),
    _rule("FFBD.R13", FGC.frag({"functions": {"delves_to": True}}, elem=FUNCS)),
    _rule("FFBD.R14", FGC.frag({"functions": {"inputs": ("drop", "pattern")}}, elem=FUNCS)),
    _rule("FFBD.R15", data_flow_input_refs_match_pattern),
    _rule("FFBD.R16", FGC.frag({"functions": {"outputs": True}}, elem=FUNCS)),
    _rule("FFBD.R17", FGC.frag({"functions": {"source_uc": True}}, elem=FUNCS)),
    _rule("FFBD.R18", FGC.frag({"functions": {"source_cc": True}}, elem=FUNCS)),
    _rule("FFBD.R19", FGC.frag({"arrows": {"#len": True, "from": True, "to": True, "kind": ("only", "type")}})),
    _rule("FFBD.R20", FGC.frag({"arrows": {"kind": True}}, elem=ARROWS)),
    _rule("FFBD.R21", FGC.frag({"arrows": {"label": True}}, elem=ARROWS)),
    _rule("FFBD.R22", lambda c: [FGC.fid(f, i) for i, f in FGC.listed(c.doc.get("functions")) if "arrows" in f]),
    _rule("FFBD.R23", FGC.frag({"logic_gates": {"id": ("only", "type"), "kind": True, "open_pos": True, "close_pos": True, "purpose": True}},
                               elem=GATES, extras=("ffbd", lambda c: [FGC.gate_id(g, i) for i, g in FGC.listed(c.doc.get("logic_gates"))
                                                                      if isinstance(g.get("id"), str) and not FGC.GATE_ID.match(g["id"])]))),
    _rule("FFBD.R24", gate_has_guard_or_termination),
    _rule("FFBD.R25", FGC.frag({"data_blocks": True})),
    _rule("FFBD.R26", FGC.frag({"cross_cutting_pervasive": True})),
    _rule("FFBD.R27", FGC.frag({"mermaid_paths": True}, extras=("ffbd", _relative_mermaid_paths))),
    _rule("FFBD.R28", lambda c: [FGC.fid(f, i) for i, f in FGC.listed(c.doc.get("functions")) for x in FGC.input_items(f)
                                 if x.get("kind") == "data_flow" and not (isinstance(x.get("ref"), str) and x["ref"] in c.flow_ids)]),
)

_BATCH2 = (
    _exists_rule("FFBD.R40", "0a", dict(FGC.ENVELOPE)),
    _phase_rule("FFBD.R41", ("0a", {"system_name": True, "system_description": True})),
    _phase_rule("FFBD.R42", ("0a", {"boundary": {"the_system": True, "external_actors": {"name": True}}})),
    _phase_rule("FFBD.R43", ("0a", {"boundary": {"external_actors": {"type": True}}}), (ACTORS, None)),
    _phase_rule("FFBD.R44", ("0a", {"functions": {"name": True}}), (("functions",), None)),
    _phase_rule("FFBD.R45", ("0a", {"functions": {"source_requirements": True}}), (("functions",), None)),
    _phase_rule("FFBD.R46", ("0a", {"functions": {"appears_in_use_cases": True}}), (("functions",), None)),
    _phase_rule("FFBD.R47", ("0a", {"use_case_flows": {"use_case_id": True, "use_case_name": True}}), (FLOWS, None)),
    _phase_rule("FFBD.R48", ("0a", {"use_case_flows": {"function_sequence": True}}), (FLOWS, None)),
    _phase_rule("FFBD.R49", ("0a", {"use_case_flows": {"branching": {"branches": ("only", "type", "minItems")}}}), (BRANCHING, None)),
    _phase_rule("FFBD.R50", ("0a", {"use_case_flows": {"branching": {"after_function": True, "branches": {"guard": True, "next_function": True}}}}), (BRANCHING, None)),
    _phase_rule("FFBD.R51", ("0a", {"constants": {"name": True}}), (("constants",), None)),
    _phase_rule("FFBD.R52", ("0a", {"constants": {"value": True, "units": True, "affects_blocks": True}}), (("constants",), None)),
    _phase_rule("FFBD.R53", ("0a", {"constants": {"estimate_final": True}}), (("constants",), None)),
    _phase_rule("FFBD.R54", ("0a", {"cross_cutting_concerns": {"index": True}}), (("cross_cutting_concerns",), None)),
    _phase_rule("FFBD.R55", ("0a", {"cross_cutting_concerns": {"name": True, "description": True}}), (("cross_cutting_concerns",), None)),
    _phase_rule("FFBD.R56", ("0a", {"module_1_constraints_carried_forward": True})),
    _phase_rule("FFBD.R57", ("0a", {"per_uc_checkpoints": {"uc_id": True}}), (("per_uc_checkpoints",), None)),
    _phase_rule("FFBD.R58", ("0a", {"per_uc_checkpoints": {"operational_primitives_present": True, "cross_ref_pass": True}}), (("per_uc_checkpoints",), None)),
    _phase_rule("FFBD.R59", ("0a", {"summary": True})),
    _phase_rule("FFBD.R60", ("0a", {"ready_for_m3_phase_1": True}), (None, _ready_phase_0a_checkpoints)),
    _rule("FFBD.R61", use_case_primitives_are_flows, phase="0a"),
    _exists_rule("FFBD.R62", "6", dict(FGC.ENVELOPE)),
    _phase_rule("FFBD.R63", ("6", {"arrow_shortcuts": {"label": True}}), (("arrow_shortcuts",), None)),
    _phase_rule("FFBD.R64", ("6", {"arrow_shortcuts": {"source_block_id": True, "dest_block_id": True, "diagram_scope": True}}), (("arrow_shortcuts",), None)),
    _phase_rule("FFBD.R65", ("6", {"reference_blocks": {"ref_block_id": True}}), (("reference_blocks",), None)),
    _phase_rule("FFBD.R66", ("6", {"reference_blocks": {"referenced_diagram_title": True}}), (("reference_blocks",), reference_title_equals_function_name)),
    _phase_rule("FFBD.R67", ("6", {"reference_blocks": {"boundary_side": True}}), (("reference_blocks",), None)),
    _phase_rule("FFBD.R68", ("6", {"cache_strategy": True})),
    _phase_rule("FFBD.R69", ("6", {"cache_ttl_sec": {"value": True}})),
    _phase_rule("FFBD.R70", ("6", {"cache_ttl_sec": {"unit": True}})),
    _phase_rule("FFBD.R71", ("6", {"cache_ttl_sec": {"math_derivation": True}}), (None, _cache_kb_source)),
)

_BATCH3 = (
    _exists_rule("FFBD.R72", "11", dict(FGC.ENVELOPE)),
    _phase_rule("FFBD.R73", ("11", {"system_name": True, "system_description": True})),
    _phase_rule("FFBD.R74", ("11", {"upstream_artifacts": True})),
    _phase_rule("FFBD.R75", ("11", {"functions_flat_list": ("only", "type", "minItems")}), (None, flat_list_holds_every_function)),
    _phase_rule("FFBD.R76", ("11", {"functions_flat_list": {"block_id": True}}), (FLAT, None)),
    _rule("FFBD.R77", abstract_name_matches_function, phase="11"),
    _phase_rule("FFBD.R78", ("11", {"functions_flat_list": {"level": True}}), (FLAT, None)),
    _phase_rule("FFBD.R79", ("11", {"functions_flat_list": {"uncertainty": True}}), (FLAT, None)),
    _phase_rule("FFBD.R80", ("11", {"functions_flat_list": {"name": True, "parent_diagram": True, "notes": True}}), (FLAT, None)),
    _phase_rule("FFBD.R81", ("11", {"functions_flat_list": {"driving_requirements": True}}), (FLAT, None)),
    _phase_rule("FFBD.R82", ("11", {"candidate_performance_criteria": {"dimension": True}}), (CRITERIA, None)),
    _phase_rule("FFBD.R83", ("11", {"candidate_performance_criteria": {"driving_functions": True}}), (CRITERIA, None)),
    _phase_rule("FFBD.R84", ("11", {"candidate_performance_criteria": {"criterion": True, "solution_independent": True, "why_this_matters": True}}), (CRITERIA, None)),
    _phase_rule("FFBD.R85", ("11", {"candidate_performance_criteria": {"suggested_kb_reference": True}}), (CRITERIA, None)),
    _phase_rule("FFBD.R86", ("11", {"candidate_performance_criteria": {"math_derivation": True}}), (CRITERIA, None)),
    _phase_rule("FFBD.R87", ("11", {"candidate_performance_criteria": ("only", "type", "minItems", "maxItems")})),
    _phase_rule("FFBD.R88", ("11", {"alternatives_to_compare": {"#len": True, "option_id": ("only", "type"), "name": True, "summary": True}})),
    _phase_rule("FFBD.R89", ("11", {"alternatives_to_compare": {"option_id": True}}), (ALTERNATIVES, None)),
    _phase_rule("FFBD.R90", ("11", {"uncertainty_flagged_functions": {"block_id": True, "name": True, "color": True}}), (("uncertainty_flagged_functions",), None)),
    _phase_rule("FFBD.R91", ("11", {"uncertainty_flagged_functions": {"open_questions": True}}), (("uncertainty_flagged_functions",), None)),
    _phase_rule("FFBD.R92", ("11", {"key_interfaces_preview": {"id": True}}), (("key_interfaces_preview",), None)),
    _phase_rule("FFBD.R93", ("11", {"key_interfaces_preview": {"from_block": True, "to_block": True, "nature": True, "payload_hint": True}}), (("key_interfaces_preview",), None)),
    _phase_rule("FFBD.R94", ("11", {"performance_budgets_inherited_from_module_2": {"constant_name": True}}), (BUDGETS, None)),
    _phase_rule("FFBD.R95", ("11", {"performance_budgets_inherited_from_module_2": {"affects_blocks": True}}), (BUDGETS, None)),
    _phase_rule("FFBD.R96", ("11", {"performance_budgets_inherited_from_module_2": {"estimate_final": True}}), (BUDGETS, None)),
    _phase_rule("FFBD.R97", ("11", {"performance_budgets_inherited_from_module_2": {"value": True, "units": True}}), (BUDGETS, None)),
    _phase_rule("FFBD.R98", ("11", {"peak_RPS": {"value": True}})),
    _phase_rule("FFBD.R99", ("11", {"peak_RPS": {"unit": True}})),
    _phase_rule("FFBD.R100", ("11", {"peak_RPS": {"math_derivation": True}}), (None, kb_source_is(("peak_RPS", "math_derivation"), "system math note"))),
    _phase_rule("FFBD.R101", ("11", {"summary": {"total_functions": True, "red_functions": True, "yellow_functions": True, "green_functions": True}})),
    _phase_rule("FFBD.R102", ("11", {"summary": {"total_candidate_criteria": True}})),
    _phase_rule("FFBD.R103", ("11", {"summary": {"total_alternatives": True}})),
    _phase_rule("FFBD.R104", ("11", {"ready_for_module_4": True}), (None, module_4_readiness_is_earned)),
    _rule("FFBD.R105", box_kind_rule("ffbd_function_authenticate")),
    _rule("FFBD.R106", box_kind_rule("ffbd_function_persist_data")),
    _rule("FFBD.R107", box_kind_rule("ffbd_function_run_ai")),
)

_BATCH4 = (
    _rule("FFBD.R108", lambda c: [f"{len(top_ids(c))} top-level functions, the least is 5"] if len(top_ids(c)) < 5 else []),
    _rule("FFBD.R110", lambda c: [t for t in top_ids(c) if not child_counts(c)[t]]),
    _rule("FFBD.R111", lambda c: [t for t in top_ids(c) if child_counts(c)[t] < 3]),
    _rule("FFBD.R112", lambda c: [p for p, n in sorted(child_counts(c).items()) if n > 10]),
    _rule("FFBD.R114", lambda c: [f["id"] for f in c.funcs if NOUN_PHRASE.match(f["name"])]),
    _rule("FFBD.R115", arrow_ends_are_known),
    _rule("FFBD.R116", lambda c: [g["id"] for g in c.gates if drawn(c, gate_nodes(g["id"])[0]) and not drawn(c, {gate_nodes(g["id"])[1]})]),
    _rule("FFBD.R117", lambda c: [g["id"] for g in gates_of(c, "IT") if not (isinstance(g.get("termination"), str) and g["termination"].strip())]),
    _rule("FFBD.R118", function_cites_listed_use_cases),
    _rule("FFBD.R119", offline_inputs_are_recorded),
    _rule("FFBD.R120", lambda c: [f"no {k} arrow" for k in ("trigger", "precedes") if not any(a["kind"] == k for a in c.arrows)]),
    _rule("FFBD.R121", lambda c: [f"{n} gate pairs, the least is 2"] if (n := sum(
        1 for g in c.gates if drawn(c, gate_nodes(g["id"])[0]) and drawn(c, {gate_nodes(g["id"])[1]}))) < 2 else []),
    _rule("FFBD.R122", lambda c: [f"{n} of {len(c.arrows)} arrows are trigger, and trigger is the common type"]
          if (n := sum(1 for a in c.arrows if a["kind"] == "trigger")) * 2 <= len(c.arrows) else []),
    _rule("FFBD.R124", lambda c: [g["id"] for g in gates_of(c, "OR") if sum(1 for a in leaving(c, gate_nodes(g["id"])[0]) if not labeled(a)) > 1]),
    _rule("FFBD.R125", lambda c: [g["id"] for g in gates_of(c, "AND")
                                  if 0 < sum(1 for a in leaving(c, gate_nodes(g["id"])[0]) if labeled(a)) < len(leaving(c, gate_nodes(g["id"])[0]))]),
    _rule("FFBD.R126", lambda c: [g["id"] for g in gates_of(c, "IT")
                                  if not any(a["from"] == g["id"] + ".close" and a["to"] in gate_nodes(g["id"])[0] and labeled(a) for a in c.arrows)]),
    _rule("FFBD.R128", parent_function_delves_to_children),
    _rule("FFBD.R129", diagram_size_is_bounded),
    _rule("FFBD.R132", use_case_has_function),
    _rule("FFBD.R134", function_names_a_cluster),
)

G1_RULES = _BATCH1 + _BATCH2 + _BATCH3 + _BATCH4


def record_key(rid):
    return next((key for pattern, key in RECORD_KINDS if pattern.match(rid)), None)


def element_errors(js_schema, element, rid):
    jsonschema, schema = js_schema
    out = []
    for e in jsonschema.validators.validator_for(schema)(schema).iter_errors(element):
        if e.validator == "anyOf" and e.context:
            e = jsonschema.exceptions.best_match(e.context)
        where = "/".join(str(p) for p in e.absolute_path)
        out.append(f"{rid}: {where + ': ' if where else ''}{e.message[:200]}")
    return out


def _function_extra_errors(rid, body, js_arrow_schema):
    out = []
    for field in ("arrows", "replaces_arrows"):
        for i, a in enumerate(body.get(field) if isinstance(body.get(field), list) else []):
            out += [x.replace(f"{rid}: ", f"{rid}: {field}/{i}: ", 1) for x in element_errors(js_arrow_schema, a, rid)]
    if not (isinstance(body.get("source_uc"), str) and any(x for x in re.split(r"[,\s]+", body["source_uc"]))):
        out.append(f"{rid}: source_uc must name a use case (rule FFBD.R118)")
    if isinstance(body.get("name"), str) and NOUN_PHRASE.match(body["name"]):
        out.append(f"{rid}: name {body['name']!r} reads as a noun phrase (rule FFBD.R114)")
    return out


def _gate_extra_errors(rid, body):
    out = []
    if not any(isinstance(body.get(k), str) and body[k].strip() for k in ("guard", "termination")):
        out.append(f"{rid}: a gate needs a guard or a termination (rule FFBD.R24)")
    if body.get("kind") == "IT" and not (isinstance(body.get("termination"), str) and body["termination"].strip()):
        out.append(f"{rid}: an IT gate needs a termination (rule FFBD.R117)")
    return out


def _retire_errors(rid, key, body):
    names = {"arrows": ("from", "to", "kind"), "data_blocks": ("name",)}.get(key, ())
    if names and not (isinstance(body, dict) and all(isinstance(body.get(k), str) for k in names)):
        return [f"{rid}: a retire needs a body with {', '.join(names)}, which names the element"]
    return []


def _apply_one_record(r, js_elements):
    jsonschema, elements = js_elements
    if not (isinstance(r, dict) and isinstance(r.get("id"), str)):
        return []
    rid, key, body = r["id"], record_key(r["id"]), r.get("body")
    if key is None:
        return []
    if r.get("action", "add") == "retire":
        return _retire_errors(rid, key, body)
    if not isinstance(body, dict):
        return []
    out = [f"{rid}: id: the body holds {body['id']}"] if (body.get("id", rid) != rid and key != "data_blocks") else []
    element = {**body, "id": rid} if key in ("functions", "logic_gates", "cross_cutting_pervasive") else dict(body)
    out += element_errors((jsonschema, elements[key]), element, rid)
    if key == "functions":
        out += _function_extra_errors(rid, body, (jsonschema, elements["arrows"]))
    elif key == "logic_gates":
        out += _gate_extra_errors(rid, body)
    return out


def contract_apply(records, args):
    """Validate change records against their element schema and single-record G-1 rules."""
    jsonschema = FC.jsonschema_module()
    problems = SC.record_shape_problems(records, RECORD_ID)
    with open(FC.SCHEMA_FILE) as f:
        props = SC.zod_view(json.load(f))["properties"]
    elements = {key: props[key]["items"] for key in ("functions", "logic_gates", "cross_cutting_pervasive", "data_blocks", "arrows")}
    for r in records:
        problems += _apply_one_record(r, (jsonschema, elements))
    return problems
