"""Core decision-network rules: foundations (1..37), phase 14 (38..57), DSM/phase 15 (58..71), and phase 16 (72..90)."""
import stage_contract as SC
from rule_engine import NotRun
from dn_core import (
    ALT_ID, ARR, AV_ID, AXES, BOOL, CONSTRAINTS, DECISIONS, DIRECTION, DN_ID, DN_IDS, EDGES, EN,
    LIST_MIN, MINLEN, MISSING, NUM, PC_ID, RELATION, RNG, RNG_INT, SCORE_SITES, SLUGS, STR, STRS,
    UTILITY_FORMULA, V1, V2, V2_ok, W, acyclic, cond_kind, decisions_of, dig, eall, ec, ec_self,
    er, hk, is_int, is_num, metric_gate, p16_vectors, recompute_dominance, s_keys, s_leaf,
    s_literal, s_min, scores_in, sr, status_of, str_list, walk,
)


def _dsm_rows_and_cells_are_shaped(ctx):
    d, out = ctx.root.get("decision_dsm"), []
    if not isinstance(d, dict):
        return ["/decision_dsm"]
    if not str_list(d.get("rows")):
        out.append("/decision_dsm/rows")
    cells = d.get("cells")
    if not (isinstance(cells, dict) and all(isinstance(r, dict) for r in cells.values())):
        out.append("/decision_dsm/cells")
    if "partitioned_blocks" in d and not isinstance(d["partitioned_blocks"], list):
        out.append("/decision_dsm/partitioned_blocks")
    return out


def _network_nodes_are_shaped(ctx):
    nodes = dig(ctx.root, ("decision_network", "nodes"))
    if nodes is MISSING or not (isinstance(nodes, list) and nodes):
        return ["/decision_network/nodes"]
    return [f"/decision_network/nodes/{i}" for i, x in enumerate(nodes) if not (isinstance(x, dict) and isinstance(x.get("node_id"), str))]


def _dss_tasks_are_covered(ctx):
    cov, out = ctx.root.get("dss_task_coverage"), []
    if not isinstance(cov, dict):
        return ["/dss_task_coverage"]
    for task in ("representing", "structuring", "simulating", "viewing"):
        entry = cov.get(task)
        if not (isinstance(entry, dict) and BOOL(entry.get("covered")) and ("artifact_refs" not in entry or STRS(entry["artifact_refs"]))):
            out.append(f"/dss_task_coverage/{task}")
    return out


def _method_refs_are_shaped(ctx):
    refs = ctx.root.get("method_refs", [])
    if not isinstance(refs, list):
        return ["/method_refs"]
    return [
        f"/method_refs/{i}"
        for i, r in enumerate(refs)
        if not (
            isinstance(r, dict) and isinstance(r.get("phase"), str) and isinstance(r.get("artifact"), str)
            and r.get("relationship") in ("sourced_from", "also_appears_in", "derived_from", "refines")
            and ("note" not in r or isinstance(r["note"], str))
        )
    ]


def _continuous_decisions_stay_under_a_fifth(ctx):
    ds = decisions_of(ctx)
    if not ds:
        raise NotRun("the copy has no decisions, DN.R007 fails")
    if any(d.get("variable_type") not in ("categorical", "discrete", "continuous") for d in ds):
        raise NotRun("a decision has no valid variable_type, so the share cannot be computed, DN.R010 fails")
    share = sum(d["variable_type"] == "continuous" for d in ds) / len(ds)
    return [f"{round(share * 100)} percent of decisions are continuous"] if share > 0.2 else []


def _complete_file_covers_three_dss_tasks(ctx):
    if status_of(ctx) != "complete":
        return []
    cov = ctx.root.get("dss_task_coverage")
    if not isinstance(cov, dict):
        return ["/dss_task_coverage"]
    return [
        f"/dss_task_coverage/{t}"
        for t in ("representing", "structuring", "simulating")
        if not (isinstance(cov.get(t), dict) and cov[t].get("covered") is True)
    ]


def _tree_has_no_metric_coupling(ctx):
    kind = dig(ctx.root, ("decision_network", "topology_kind"))
    if kind not in ("tree", "dag", "general_graph"):
        raise NotRun("topology_kind is missing or not valid, DN.R032 fails")
    cons = ctx.root.get("constraints", [])
    bad = [c.get("id", "?") for c in cons if isinstance(c, dict) and c.get("kind") == "metric_coupling"] if isinstance(cons, list) else []
    return bad if kind == "tree" else []


def _inferred_has_rationale(el, _ctx):
    for found, p in walk(el, ("scores", "*", "empirical_priors")):
        if not found or not isinstance(p, dict):
            return False
        if p.get("source") == "inferred" and not (isinstance(p.get("rationale"), str) and p["rationale"] != ""):
            return False
    return True


def _provisional_follows_sample(el, _ctx):
    for found, p in walk(el, ("scores", "*", "empirical_priors")):
        if not found or not isinstance(p, dict):
            return False
        n = p.get("sample_size")
        if n is not None and not (is_int(n) and n >= 0):
            return False
        if p.get("provisional", False) is not (n is None or n < 10):
            return False
    return True


def _outbound_listed(el, ctx):
    listed = el.get("dependency_edges", [])
    edges = ctx.root.get("dependency_edges", [])
    if not DN_IDS(listed) or not isinstance(edges, list):
        return False
    out = {e.get("to") for e in edges if isinstance(e, dict) and e.get("from") == el.get("id")}
    return set(listed) == out and len(listed) == len(set(listed))


def _one_utility_per_alternative(el, _ctx):
    alts = [a.get("id") for a in el.get("alternatives", []) if isinstance(a, dict)] if isinstance(el.get("alternatives"), list) else None
    vals = dig(el, ("utility_vector", "values"))
    if alts is None or not isinstance(vals, list):
        return False
    got = [v.get("alternative_id") for v in vals if isinstance(v, dict)]
    return len(got) == len(vals) and len(got) == len(set(got)) and set(got) == set(alts)


def _utility_for_value(val, crit, scores):
    if not (isinstance(val, dict) and is_num(val.get("utility"))):
        return False
    total = 0.0
    for c in crit:
        s = next(
            (s for s in scores if isinstance(s, dict) and s.get("alternative_id") == val.get("alternative_id")
             and s.get("criterion_id") == c.get("criterion_id")),
            None,
        )
        if s is not None:
            if not (is_num(c.get("weight")) and is_num(s.get("normalized_value"))):
                return False
            total += c["weight"] * s["normalized_value"]
    return abs(val["utility"] - total) < 0.001


def _utility_is_weighted_sum(el, _ctx):
    crit, scores, vals = el.get("criteria"), el.get("scores"), dig(el, ("utility_vector", "values"))
    if not (isinstance(crit, list) and isinstance(scores, list) and isinstance(vals, list)):
        return False
    return all(_utility_for_value(val, crit, scores) for val in vals)


def _dsm_nodes_are_unique_ids(ctx):
    nodes = ctx.doc("dsm13").get("nodes")
    return [] if LIST_MIN(2, DN_ID)(nodes) and len(set(nodes)) == len(nodes) else ["/nodes"]


def _no_self_loop(el, _ctx):
    return isinstance(el.get("from"), str) and isinstance(el.get("to"), str) and el["from"] != el["to"]


def _ends_in(doc):
    def fn(el, ctx):
        nodes = ctx.doc(doc).get("nodes")
        return str_list(nodes) and el.get("from") in nodes and el.get("to") in nodes

    return fn


def _edges_are_unique(_ctx, items):
    seen, out = set(), []
    for eid, edge in items:
        key = (hk(edge.get("from")), hk(edge.get("to"))) if isinstance(edge, dict) else None
        if key in seen:
            out.append(eid)
        seen.add(key)
    return out


def _dependency_edges_are_acyclic(ctx):
    edges = ctx.root.get("dependency_edges")
    if not (isinstance(edges, list) and all(isinstance(e, dict) and isinstance(e.get("from"), str) and isinstance(e.get("to"), str) for e in edges)):
        raise NotRun("the dependency edges cannot be read, DN.R066 fails")
    return [] if acyclic(edges) else ["the dependency edges hold a cycle"]


def _vectors_score_the_same_criteria(ctx):
    vs = ctx.doc("vec16").get("vectors")
    if not (isinstance(vs, list) and vs and all(isinstance(v, dict) and isinstance(v.get("criterion_scores"), list) for v in vs)):
        raise NotRun("the vectors cannot be read, DN.R073 fails")
    ref = {hk(s.get("criterion_id")) for s in vs[0]["criterion_scores"] if isinstance(s, dict)}
    return [str(v.get("alternative_id")) for v in vs[1:] if {hk(s.get("criterion_id")) for s in v["criterion_scores"] if isinstance(s, dict)} != ref]


def _vector_alternative_ids_are_unique(ctx):
    vs = ctx.doc("vec16").get("vectors")
    if not (isinstance(vs, list) and vs):
        raise NotRun("the vectors cannot be read, DN.R073 fails")
    ids = [v.get("alternative_id") for v in vs if isinstance(v, dict)]
    return SC.uniq(str(i) for i in ids if ids.count(i) > 1)


def _distinct_criteria(el, _ctx):
    ids = [s.get("criterion_id") for s in el.get("criterion_scores", []) if isinstance(s, dict)] if isinstance(el.get("criterion_scores"), list) else None
    return ids is not None and len(ids) == len(set(ids))


def _frontier_flags_match_frontier_ids(ctx):
    d = ctx.doc("p16")
    vs, ids = d.get("architecture_vectors"), d.get("frontier_ids")
    if not (isinstance(vs, list) and all(isinstance(v, dict) and isinstance(v.get("on_frontier"), bool) for v in vs) and str_list(ids)):
        raise NotRun("on_frontier or frontier_ids cannot be read, DN.R083 or DN.R085 fails")
    flagged = {hk(v.get("id")) for v in vs if v["on_frontier"]}
    repeated = {i for i in ids if ids.count(i) > 1}
    return sorted(flagged ^ set(ids) | repeated, key=str)


def _dominance_edges_match_recomputation(ctx):
    d, vs = p16_vectors(ctx)
    es = d.get("dominance_edges")
    if not (isinstance(es, list) and all(isinstance(e, dict) for e in es)):
        raise NotRun("dominance_edges cannot be read, DN.R084 fails")
    want, _ = recompute_dominance(vs)
    got = {(hk(e.get("dominator")), hk(e.get("dominated"))) for e in es}
    return [f"{a}|{b}" for a, b in sorted(want ^ got, key=str)]


def _frontier_ids_match_recomputation(ctx):
    d, vs = p16_vectors(ctx)
    ids = d.get("frontier_ids")
    if not str_list(ids):
        raise NotRun("frontier_ids cannot be read, DN.R085 fails")
    _, want = recompute_dominance(vs)
    return sorted(want ^ set(ids), key=str)


METRICS = W("root", ("metrics",), "metric_id")
DSM_CELLS = W("root", ("decision_dsm", "cells"), mode="matrix")
VEC = W("vec16", ("vectors",), "alternative_id")
ARCHV = W("p16", ("architecture_vectors",), "id")

CORE_RULES = (
    s_keys(1, ("_schema", "_output_path", "_phase_status", "metadata")),
    s_leaf(2, ("root", ("metadata", "phase_number")), RNG_INT(0, 18)),
    er(3, DECISIONS, tuple((s, V1, False) for s in SCORE_SITES)),
    er(4, DECISIONS, tuple((s, V2, False) for s in SCORE_SITES)),
    s_leaf(5, ("root", ("_schema",)), EN("module-4.decision-network-foundations.v1")),
    s_min(7, ("root", ("decisions",)), 1),
    er(8, DECISIONS, ((("decision_id",), STR, False), (("name",), STR, False))),
    er(9, DECISIONS, ((("short_id",), STR, False),)),
    er(10, DECISIONS, ((("variable_type",), EN("categorical", "discrete", "continuous"), False),)),
    er(11, DECISIONS, ((("simon_phase",), EN("intelligence", "design", "choice", "review"), False),)),
    er(12, DECISIONS, ((("programmed",), BOOL, True),)),
    er(13, DECISIONS, ((("alternatives",), LIST_MIN(2), False),)),
    er(14, DECISIONS, ((("alternatives", "*", "alternative_id"), STR, False), (("alternatives", "*", "label"), STR, False), (("alternatives", "*", "source_concept_id"), STR, True))),
    er(15, DECISIONS, ((("alternatives", "*", "description"), STR, False),)),
    er(16, CONSTRAINTS, ((("kind",), EN("logical", "reasonableness", "metric_coupling"), False),)),
    er(17, CONSTRAINTS, ((("constraint_id",), STR, False),)),
    er(18, CONSTRAINTS, ((("scope",), STRS, False),)),
    ec_self(19, CONSTRAINTS, cond_kind("logical", ((("forbidden_combination",), STRS, False),))),
    ec_self(20, CONSTRAINTS, cond_kind("reasonableness", ((("penalty",), NUM, False), (("rationale",), STR, False)))),
    ec_self(21, CONSTRAINTS, cond_kind("metric_coupling", ((("coupled_metric",), STR, False), (("equation_ref",), STR, False)))),
    s_min(22, ("root", ("metrics",)), 1),
    er(23, METRICS, ((("metric_id",), STR, False), (("name",), STR, False), (("unit",), STR, False), (("higher_is_better",), BOOL, False))),
    er(24, METRICS, ((("computation_kind",), EN("additive", "multiplicative", "lookup", "equation"), False),)),
    ec(25, METRICS, metric_gate),
    sr(26, _dsm_rows_and_cells_are_shaped),
    er(27, DSM_CELLS, ((("connection_kind",), EN("logical", "reasonableness", "metric_coupling", "none"), False), (("constraint_ids",), STRS, True))),
    er(28, W("root", ("decision_dsm", "partitioned_blocks"), "block_id", need=False), ((("block_id",), STR, False), (("decisions",), LIST_MIN(1, lambda x: isinstance(x, str)), False), (("decide_simultaneously",), BOOL, False))),
    sr(29, _network_nodes_are_shaped),
    er(30, W("root", ("decision_network", "nodes"), "node_id"), ((("node_kind",), EN("decision", "chance", "leaf"), False),)),
    er(31, W("root", ("decision_network", "edges"), "edge_id", need=False), ((("edge_id",), STR, False), (("from_node",), STR, False), (("to_node",), STR, False), (("condition",), STR, True))),
    s_leaf(32, ("root", ("decision_network", "topology_kind")), EN("tree", "dag", "general_graph")),
    sr(33, _dss_tasks_are_covered),
    sr(34, _method_refs_are_shaped),
    sr(35, _continuous_decisions_stay_under_a_fifth),
    sr(36, _complete_file_covers_three_dss_tasks),
    sr(37, _tree_has_no_metric_coupling),
    er(38, DECISIONS, ((("id",), DN_ID, False),)),
    er(39, DECISIONS, ((("alternatives", "*", "id"), ALT_ID, False),)),
    er(40, DECISIONS, ((("title",), MINLEN(3), False),)),
    er(41, DECISIONS, ((("question",), MINLEN(3), False), (("target_field",), STR, True))),
    er(42, DECISIONS, ((("alternatives", "*", "id"), STR, False), (("alternatives", "*", "name"), MINLEN(1), False), (("alternatives", "*", "description"), STR, True))),
    er(43, DECISIONS, ((("criteria",), LIST_MIN(1), False), (("criteria", "*", "criterion_id"), STR, False), (("criteria", "*", "weight"), NUM, False), (("criteria", "*", "direction"), DIRECTION, False))),
    er(44, DECISIONS, ((("criteria", "*", "criterion_id"), PC_ID, False), (("scores", "*", "criterion_id"), PC_ID, False))),
    er(45, DECISIONS, ((("criteria", "*", "weight"), RNG(0, 1), False),)),
    er(46, DECISIONS, ((("scores",), LIST_MIN(1), False), (("scores", "*", "raw_value"), NUM, False), (("scores", "*", "normalized_value"), RNG(0, 1), False))),
    er(47, DECISIONS, ((("scores", "*", "empirical_priors", "source"), EN("kb-8-atlas", "kb-shared", "nfr", "fmea", "inferred"), False), (("scores", "*", "empirical_priors", "ref"), STR, False))),
    ec_self(48, DECISIONS, _inferred_has_rationale),
    ec_self(49, DECISIONS, _provisional_follows_sample),
    ec(50, DECISIONS, _outbound_listed),
    er(51, DECISIONS, ((("utility_vector", "formula"), EN(UTILITY_FORMULA), False), (("utility_vector", "values"), ARR, False), (("utility_vector", "values", "*", "alternative_id"), ALT_ID, False), (("utility_vector", "values", "*", "utility"), NUM, False))),
    ec_self(52, DECISIONS, _one_utility_per_alternative),
    er(53, DECISIONS, ((("provenance", "atlas_peer_slugs"), SLUGS, (0, 1)), (("provenance", "fact_match_axes"), AXES, (0, 1)))),
    ec_self(54, DECISIONS, lambda el, _ctx: scores_in(el, "criterion_id", ("criteria", "criterion_id"))),
    ec_self(55, DECISIONS, lambda el, _ctx: scores_in(el, "alternative_id", ("alternatives", "id"))),
    ec_self(56, DECISIONS, _utility_is_weighted_sum),
    s_min(57, ("p14", ("decision_nodes",)), 1),
    s_literal(58, "dsm13"),
    sr(59, _dsm_nodes_are_unique_ids, doc="dsm13"),
    er(60, EDGES, ((("from",), DN_ID, False), (("to",), DN_ID, False))),
    er(61, EDGES, ((("weight",), RNG(0, 1), False),)),
    er(62, EDGES, ((("relation_kind",), RELATION, False),)),
    ec_self(63, EDGES, _no_self_loop),
    ec(64, EDGES, _ends_in("dsm13")),
    eall(65, EDGES, _edges_are_unique),
    er(66, EDGES, ((("from",), DN_ID, False), (("to",), DN_ID, False))),
    er(67, EDGES, ((("relation",), RELATION, True),)),
    ec_self(68, EDGES, _no_self_loop),
    s_min(69, ("p15", ("nodes",)), (1, DN_ID)),
    sr(70, _dependency_edges_are_acyclic),
    ec(71, EDGES, _ends_in("p15")),
    s_literal(72, "vec16"),
    er(73, VEC, ((("alternative_id",), ALT_ID, False), (("alternative_name",), MINLEN(1), False), (("criterion_scores",), LIST_MIN(1), False))),
    er(74, VEC, ((("criterion_scores", "*", "criterion_id"), PC_ID, False), (("criterion_scores", "*", "normalized_value"), RNG(0, 1), False), (("criterion_scores", "*", "direction"), DIRECTION, False))),
    er(75, VEC, ((("cost_estimate_usd_monthly",), RNG(0), True),)),
    sr(76, _vectors_score_the_same_criteria, doc="vec16"),
    sr(77, _vector_alternative_ids_are_unique, doc="vec16"),
    ec(78, VEC, _distinct_criteria),
    er(79, ARCHV, ((("id",), AV_ID, False),)),
    er(80, ARCHV, ((("choices",), LIST_MIN(1), False), (("choices", "*", "decision_node_id"), DN_ID, False), (("choices", "*", "alternative_id"), ALT_ID, False))),
    er(81, ARCHV, ((("criterion_scores",), LIST_MIN(1), False), (("criterion_scores", "*", "criterion_id"), PC_ID, False), (("criterion_scores", "*", "value"), NUM, False))),
    er(82, ARCHV, ((("utility_total",), NUM, False),)),
    er(83, ARCHV, ((("on_frontier",), BOOL, False),)),
    er(84, W("p16", ("dominance_edges",), None, need=False), ((("dominator",), AV_ID, False), (("dominated",), AV_ID, False))),
    sr(85, lambda ctx: [] if LIST_MIN(1, AV_ID)(ctx.doc("p16").get("frontier_ids")) else ["/frontier_ids"], doc="p16"),
    sr(86, lambda ctx: [] if V2_ok(ctx.doc("p16").get("dominance_math")) else ["/dominance_math"], doc="p16"),
    sr(87, _frontier_flags_match_frontier_ids, doc="p16"),
    sr(88, lambda ctx: [] if LIST_MIN(1)(ctx.doc("p16").get("frontier_ids")) else ["/frontier_ids"], doc="p16"),
    sr(89, _dominance_edges_match_recomputation, doc="p16"),
    sr(90, _frontier_ids_match_recomputation, doc="p16"),
)
