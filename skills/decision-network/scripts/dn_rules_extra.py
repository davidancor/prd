"""Extra decision-network rules: tradespace, mining, optimization, sensitivity, binding, engine, payload, and DN.A1."""
import functools
import json
import re
import types

import stage_contract as SC
from rule_engine import NotRun, validate_json_schema
from dn_core import (
    ALT_ID, ARR, BOOL, DECISIONS, DN_ID, EN, INT, LIST_MIN, MINLEN, MISSING, NUM, NUM_MAP, P,
    PC_ID, PHASE_DOCS, PHASE_SCHEMAS, REFS, RNG, RNG_INT, RX, SCALE_TIERS, STR, STR_MAP, STRS, V1,
    V2, W, Rule, decisions_of, dig, eall, ec, ec_self, er, hk, is_num, jsonptr, leaf_ok, num_id,
    s_leaf, s_leaf_opt, s_literal, s_min, sr, status_of, str_list,
)

@functools.lru_cache(maxsize=1)
def _engine():
    return json.loads((REFS / "m4-decision-network.json").read_text(encoding="utf-8"))


ENGINE_TARGETS = types.MappingProxyType({d["decision_id"]: d["target_field"] for d in _engine()["decisions"]})
TARGET = RX(r"^decision_network\[D-[0-9]{2}\]\.chosen_alternative$")
UPSTREAM_REFS = ("ffbd", "n2_matrix", "fmea_early", "nfrs", "constants", "kb_8_atlas")

ARCH = W("trade", ("architectures",), "architecture_id")
MINING = W("trade", ("frontier_mining",), "decision_id", need=False)
SCEN = W("trade", ("sensitivity_analysis", "scenarios"), "scenario_id")
DOE = EN("full_factorial", "fractional_factorial", "lhs", "monte_carlo")
PDS = W("trade", ("sensitivity_analysis", "per_decision_sensitivity"), None)
ROWS = W("mine", ("rows",), "alternative_id")
SUBS = W("opt", ("sub_problems",), "sub_problem_id")
PATTERNS = EN("down_selecting", "assigning", "partitioning", "permuting", "connecting", "standards_definition")
STYLES = EN("integral", "modular", "platform", "product_family")
ENTRIES = W("p17b", ("entries",), None)
BIND = W("p19", ("bindings",), None)
ASSIGN = W("root", ("payload", "decision_node_assignments"), mode="map")


def _pareto_analysis_is_shaped(ctx):
    p = ctx.doc("trade").get("pareto_analysis")
    if not isinstance(p, dict):
        return ["/pareto_analysis"]
    checks = (("non_dominated_architecture_ids", STRS, True), ("dominated_count", RNG_INT(0), False), ("feasible_count", RNG_INT(0), False))
    return [f"/pareto_analysis/{k}" for k, pr, opt in checks if not leaf_ok(p, ((k,), pr, opt))]


def _pareto_visible_metrics_are_listed(ctx):
    p = ctx.doc("trade").get("pareto_analysis")
    v = p.get("visible_metric_ids") if isinstance(p, dict) else None
    return [] if LIST_MIN(2, lambda x: isinstance(x, str))(v) else ["/pareto_analysis/visible_metric_ids"]


def _fuzzy_pareto_is_shaped(ctx):
    f = ctx.doc("trade").get("fuzzy_pareto")
    if f is None:
        return []
    if not isinstance(f, dict):
        return ["/fuzzy_pareto"]
    s, out = f.get("strategy"), []
    if s not in ("rank_cutoff", "euclidean_threshold"):
        out.append("/fuzzy_pareto/strategy")
    if s == "rank_cutoff" and not RNG_INT(1)(f.get("rank_cutoff")):
        out.append("/fuzzy_pareto/rank_cutoff")
    if s == "euclidean_threshold" and not (is_num(f.get("euclidean_threshold")) and f["euclidean_threshold"] > 0):
        out.append("/fuzzy_pareto/euclidean_threshold")
    if "additional_architecture_ids" in f and not STRS(f["additional_architecture_ids"]):
        out.append("/fuzzy_pareto/additional_architecture_ids")
    return out


def _weak_robustness_has_fuzzy_pareto(ctx):
    d = ctx.doc("trade")
    status, rs = status_of(ctx, "trade"), dig(d, ("sensitivity_analysis", "robustness_score"))
    if not is_num(rs):
        raise NotRun("robustness_score is missing, DN.R110 fails")
    return ["/fuzzy_pareto"] if status == "complete" and rs < 0.8 and not isinstance(d.get("fuzzy_pareto"), dict) else []


def _hole_region_ok(item):
    region = item.get("metric_region")
    return isinstance(region, dict) and all(isinstance(r, list) and len(r) == 2 and all(is_num(n) for n in r) for r in region.values())


def _tradespace_structure_is_shaped(ctx):
    t = ctx.doc("trade").get("tradespace_structure")
    if not isinstance(t, dict):
        return ["/tradespace_structure"]
    spec = (
        ("clusters", (("cluster_id", STR), ("architecture_ids", LIST_MIN(1)), ("centroid_metric_values", NUM_MAP))),
        ("strata", (("stratum_id", STR), ("dimension", STR), ("architecture_ids", LIST_MIN(1)))),
        ("holes", (("hole_id", STR), ("rationale", STR))),
    )
    out = []
    for key, fields in spec:
        items = t.get(key, [])
        if not isinstance(items, list):
            out.append(f"/tradespace_structure/{key}")
            continue
        for i, item in enumerate(items):
            if not (isinstance(item, dict) and all(f in item and pr(item[f]) for f, pr in fields) and (key != "holes" or _hole_region_ok(item))):
                out.append(f"/tradespace_structure/{key}/{i}")
    return out


def _scenarios_are_shaped(_ctx, items):
    checks = ((("scenario_id",), STR, False), (("label",), STR, False), (("sampling",), DOE, False), (("sample_count",), RNG_INT(1), False), (("description",), STR, False))
    out = [eid for eid, s in items if not (isinstance(s, dict) and all(leaf_ok(s, chk) for chk in checks))]
    return out + (["/sensitivity_analysis/scenarios"] if len(items) < 3 else [])


def _on_frontier_matches(el, _ctx):
    return isinstance(el.get("dominated_by"), list) and isinstance(el.get("on_frontier"), bool) and el["on_frontier"] == (len(el["dominated_by"]) == 0)


def _mined_alternative_ids_are_unique(ctx):
    rows = ctx.doc("mine").get("rows")
    if not (isinstance(rows, list) and rows):
        raise NotRun("the rows cannot be read, DN.R113 fails")
    ids = [r.get("alternative_id") for r in rows if isinstance(r, dict)]
    return SC.uniq(str(i) for i in ids if ids.count(i) > 1)


def _dominators_are_rows(el, ctx):
    ids = {r.get("alternative_id") for r in ctx.doc("mine").get("rows", []) if isinstance(r, dict)}
    return isinstance(el.get("dominated_by"), list) and all(x in ids for x in el["dominated_by"])


def _pattern_gate(pattern_set, field, test):
    def fn(el, _ctx):
        p = el.get("pattern")
        return isinstance(p, str) and (p not in pattern_set or test(el.get(field)))

    return fn


def _several_sub_problems_have_composition(ctx):
    d = ctx.doc("opt")
    subs = d.get("sub_problems")
    if not isinstance(subs, list):
        raise NotRun("sub_problems is missing, DN.R120 fails")
    return ["/composition"] if len(subs) > 1 and not isinstance(d.get("composition"), dict) else []


def _composition_names_sub_problems(ctx):
    d = ctx.doc("opt")
    comp = d.get("composition")
    if comp is None:
        return []
    ids = {hk(s.get("sub_problem_id")) for s in d.get("sub_problems", []) if isinstance(s, dict)}
    refs = comp.get("sub_problem_ids") if isinstance(comp, dict) else None
    if not (isinstance(refs, list) and len(refs) >= 2):
        return ["/composition/sub_problem_ids"]
    return SC.uniq(str(r) for r in refs if hk(r) not in ids)


def _value_function_has_weights(ctx):
    vf = ctx.doc("opt").get("value_function")
    kind = vf.get("kind") if isinstance(vf, dict) else None
    if kind not in ("weighted_sum", "multiplicative", "lexicographic", "satisficing"):
        raise NotRun("the value function kind is missing or not valid, DN.R130 fails")
    return [] if kind not in ("weighted_sum", "multiplicative") or NUM_MAP(vf.get("weights")) else ["/value_function/weights"]


def _constraint_hardness_is_shaped(ctx):
    c = ctx.doc("opt").get("constraint_hardness")
    if not isinstance(c, dict):
        return ["/constraint_hardness"]
    checks = (("hard_constraint_ids", STRS, True), ("soft_constraint_ids", STRS, True), ("penalty_scalar", RNG(0), False))
    return [f"/constraint_hardness/{k}" for k, pr, opt in checks if not leaf_ok(c, ((k,), pr, opt))]


def _exhaustive_solver_has_few_interactions(ctx):
    d = ctx.doc("opt")
    kind, subs = dig(d, ("solver", "kind")), d.get("sub_problems")
    if kind not in ("exhaustive", "branch_and_bound", "genetic_algorithm", "simulated_annealing", "mip"):
        raise NotRun("the solver kind is missing or not valid, DN.R133 fails")
    if kind != "exhaustive":
        return []
    if not (isinstance(subs, list) and all(isinstance(s, dict) and isinstance(s.get("element_interactions", []), list) for s in subs)):
        raise NotRun("the sub-problems cannot be read, DN.R120 fails")
    total = sum(len(s.get("element_interactions", [])) for s in subs)
    return [f"{total} element interactions"] if total > 64 else []


def _sub_problem_count_is_bounded(ctx):
    subs = ctx.doc("opt").get("sub_problems")
    if not isinstance(subs, list):
        raise NotRun("sub_problems is missing, DN.R120 fails")
    return [f"{len(subs)} sub-problems"] if len(subs) > 9 else []


def _entries_of(ctx, need=("rank", "variance")):
    es = ctx.doc("p17b").get("entries")
    if not (isinstance(es, list) and es and all(isinstance(e, dict) and all(is_num(e.get(k)) for k in need) for e in es)):
        raise NotRun("the sensitivity entries cannot be read, DN.R138 fails")
    return es


def _sensitivity_ranks_are_consecutive(ctx):
    ranks = sorted(e["rank"] for e in _entries_of(ctx, ("rank",)))
    return [] if ranks == list(range(1, len(ranks) + 1)) else ["/entries ranks " + ",".join(str(r) for r in ranks)]


def _repeated_seed_gives_one_variance(ctx):
    groups = {}
    for e in _entries_of(ctx, ("variance", "seed")):
        groups.setdefault((hk(e.get("decision_node_id")), e["seed"], hk(e.get("perturbation_band_pct", 10))), []).append(e["variance"])
    return [f"{k[0]}|{k[1]}|{k[2]}" for k, vs in groups.items() if any(v != vs[0] for v in vs)]


def _variance_falls_with_rank(ctx):
    es = sorted(_entries_of(ctx), key=lambda e: e["rank"])
    return [f"rank {b['rank']}" for a, b in zip(es, es[1:]) if b["variance"] > a["variance"]]


def _bound_to_ok(el, _ctx):
    b = el.get("bound_to")
    if not isinstance(b, dict):
        return False
    req = {
        "kb-8-atlas": (("entry_path", MINLEN(3)), ("field_path", MINLEN(1)), ("sample_size", RNG_INT(0))),
        "kb-shared": (("kb_file", MINLEN(3)),),
        "nfr": (("nfr_id", STR),),
        "fmea": (("fmea_row_id", MINLEN(1)),),
        "inferred": (("rationale", MINLEN(5)),),
    }.get(b.get("source"))
    return req is not None and all(k in b and pr(b[k]) for k, pr in req) and ("section" not in b or isinstance(b["section"], str))


def _rules_of(el):
    f = el.get("function")
    return f.get("rules") if isinstance(f, dict) and f.get("type") == "decision_tree" and isinstance(f.get("rules"), list) and f["rules"] else None


def _tree_rules_ok(el, _ctx):
    rs = _rules_of(el)
    return rs is not None and all(
        isinstance(r, dict) and ("default" in r or (isinstance(r.get("if"), dict) and isinstance(r.get("value"), str) and is_num(r.get("base_confidence"))))
        for r in rs
    )


def _tree_ends_in_default(el, _ctx):
    rs = _rules_of(el)
    d = rs[-1].get("default") if rs and isinstance(rs[-1], dict) else None
    return isinstance(d, dict) and isinstance(d.get("rule_id"), str) and d["rule_id"] != "" and is_num(d.get("base_confidence")) and isinstance(d.get("value"), str)


def _confidence_in_range(el, _ctx):
    rs = _rules_of(el)
    if rs is None:
        return False
    for r in rs:
        body = r.get("default", r) if isinstance(r, dict) else None
        if not (isinstance(body, dict) and RNG(0, 1)(body.get("base_confidence"))):
            return False
    return True


def _raising_modifiers_capped(el, _ctx):
    ms = el.get("confidence_modifiers")
    return isinstance(ms, list) and all(
        isinstance(m, dict) and (not (is_num(m.get("delta")) and m["delta"] > 0) or (is_num(m.get("cap")) and m["cap"] <= 0.99))
        for m in ms
    )


def _exists_target(engine_id):
    tf = ENGINE_TARGETS[engine_id]
    return lambda ctx: [] if any(d.get("target_field") == tf for d in decisions_of(ctx)) else [tf]


def _is_cascade(rule):
    return isinstance(rule, dict) and isinstance(rule.get("value"), str) and "CASCADE" in rule["value"].upper()


def _routing_rules_gate_batch_and_low_tiers(ctx):
    tf = ENGINE_TARGETS["dn_production_routing"]
    d = next((d for d in decisions_of(ctx) if d.get("target_field") == tf), None)
    if d is None:
        raise NotRun(f"the copy has no decision with target_field {tf}, DN.R167 fails")
    rs = _rules_of(d)
    if rs is None:
        raise NotRun("the routing decision has no readable rule tree, DN.R152 fails")
    batch = next((i for i, r in enumerate(rs) if isinstance(r, dict) and isinstance(r.get("if"), dict) and r["if"].get("request_cadence") == "batch"), None)
    low = next((i for i, r in enumerate(rs) if isinstance(r, dict) and isinstance(r.get("if"), dict) and r["if"].get("scale_tier") == "low"), None)
    first_cascade = next((i for i, r in enumerate(rs) if _is_cascade(r.get("default", r) if isinstance(r, dict) else r)), len(rs))
    gates = (("batch", batch), ("low", low))
    out = [f"no {k} rule" for k, idx in gates if idx is None]
    return out + [f"the {k} rule resolves to a cascade or comes after one" for k, idx in gates if idx is not None and (_is_cascade(rs[idx]) or idx > first_cascade)]


def _header_fields_are_text(ctx):
    return [jsonptr(k) for k in ("_schema", "_output_path", "produced_at", "produced_by", "system_name") if not isinstance(ctx.root.get(k), str)]


def _upstream_refs_are_text(ctx):
    refs = ctx.root.get("_upstream_refs")
    if not isinstance(refs, dict):
        return ["/_upstream_refs"]
    return [f"/_upstream_refs/{k}" for k in UPSTREAM_REFS if not isinstance(refs.get(k), str)]


def _phase_documents_are_held(ctx):
    ph = ctx.root.get("phases")
    if not isinstance(ph, dict):
        return ["/phases"]
    return [f"/phases/{k}" for k in PHASE_DOCS.values() if not isinstance(ph.get(k), dict)]


def _scores_have_audit_rows(el, ctx):
    scores, rows = el.get("scores"), ctx.root.get("decision_audit")
    if not (isinstance(scores, list) and isinstance(rows, list)):
        return False
    mine = [
        r for r in rows
        if isinstance(r, dict) and r.get("decision_node_id") == el.get("id")
        and isinstance(r.get("engine_rule_id"), str) and r["engine_rule_id"] != "" and isinstance(r.get("kb_chunk_ids"), list)
    ]
    return len(mine) >= len(scores)


def _phase_documents_pass_schemas(ctx):
    SC.load_jsonschema()
    ph = ctx.root.get("phases")
    if not isinstance(ph, dict):
        return ["/phases"]
    out = []
    for key, fname in PHASE_SCHEMAS.items():
        doc = ph.get(key)
        if not isinstance(doc, dict) or validate_json_schema(doc, REFS / fname):
            out.append(f"/phases/{key}")
    return out


def _binding_rows_chain_hashes(_ctx, items):
    out = []
    for i, (eid, b) in enumerate(items):
        prev = b.get("hash_chain_prev") if isinstance(b, dict) else None
        if i == 0 and prev != "GENESIS":
            out.append(eid)
        elif i > 0 and not (isinstance(prev, str) and re.fullmatch(r"[a-f0-9]{8,64}", prev)):
            out.append(eid)
    return out


def _payload_holds_tier_and_priors(ctx):
    p = ctx.root.get("payload")
    if not isinstance(p, dict):
        return ["/payload"]
    return [f"/payload/{k}" for k in ("scale_tier", "atlas_or_ladder_priors") if p.get(k) is None]


def _architecture_count_is_five_to_seven(ctx):
    n = ctx.doc("trade").get("architectures")
    if not isinstance(n, list):
        raise NotRun("architectures is missing, DN.R094 fails")
    return [] if 5 <= len(n) <= 7 else [f"{len(n)} architectures"]


def _excluded_when_violating(el, ctx):
    ids = dig(ctx.doc("trade"), ("pareto_analysis", "non_dominated_architecture_ids"))
    ids = [] if ids is MISSING else ids
    return str_list(ids) and not (el.get("violates_logical_constraint") is True and el.get("architecture_id") in ids)


def _utopia_point_matches_metrics(ctx):
    d = ctx.doc("trade")
    p = d.get("pareto_analysis")
    u = p.get("utopia_point") if isinstance(p, dict) else None
    if not NUM_MAP(u) or not u:
        return ["/pareto_analysis/utopia_point"]
    metrics = {hk(m.get("metric_id")): m.get("higher_is_better") for m in ctx.root.get("metrics", []) if isinstance(m, dict)}
    archs = d.get("architectures") if isinstance(d.get("architectures"), list) else []
    out = []
    for mid, best in u.items():
        vals = [a["metric_values"][mid] for a in archs if isinstance(a, dict) and isinstance(a.get("metric_values"), dict) and is_num(a["metric_values"].get(mid))]
        if vals and isinstance(metrics.get(mid), bool) and abs(best - (max(vals) if metrics[mid] else min(vals))) > 1e-9:
            out.append(f"/pareto_analysis/utopia_point/{mid}")
    return out


def _main_effect_matches(el, ctx):
    archs = ctx.doc("trade").get("architectures")
    if not (isinstance(archs, list) and is_num(el.get("main_effect"))):
        return False
    pts = [
        (a["decision_selections"].get(el.get("decision_id")), a["metric_values"].get(el.get("metric_id")))
        for a in archs if isinstance(a, dict) and isinstance(a.get("decision_selections"), dict) and isinstance(a.get("metric_values"), dict)
    ]
    pts = [(k, v) for k, v in pts if k is not None and is_num(v)]
    if not pts:
        return False
    total = 0.0
    for k in {k for k, _ in pts}:
        inside, outside = [v for kk, v in pts if kk == k], [v for kk, v in pts if kk != k]
        if outside:
            total += abs(sum(inside) / len(inside) - sum(outside) / len(outside))
    return abs(el["main_effect"] - total) <= 1e-6


def _value_function_metrics_are_two_to_five(ctx):
    ms = dig(ctx.doc("opt"), ("value_function", "metrics"))
    return [] if LIST_MIN(2)(ms) and len(ms) <= 5 else ["/value_function/metrics"]


def _has_edge(el, ctx):
    edges = ctx.root.get("dependency_edges", [])
    return isinstance(edges, list) and any(isinstance(e, dict) and el.get("id") in (e.get("from"), e.get("to")) for e in edges)


_ENGINE_PRESENCE = tuple(
    sr(num, _exists_target(eid))
    for num, eid in (
        (159, "dn_core_node_persistence"), (160, "dn_core_node_orchestration"), (161, "dn_core_node_vector_store"),
        (162, "dn_core_node_hosting"), (163, "dn_agent_topology"), (164, "dn_reasoning_pattern"),
        (165, "dn_memory_pattern"), (166, "dn_convergence"), (167, "dn_production_routing"),
        (169, "dn_compaction_strategy"), (170, "dn_guardrails_layer"), (171, "dn_eval_in_loop"),
    )
)

EXTRA_RULES = (
    s_literal(93, "trade"),
    er(94, ARCH, ((("architecture_id",), STR, False), (("decision_selections",), STR_MAP, False))),
    er(95, ARCH, ((("metric_values",), NUM_MAP, False),)),
    er(96, ARCH, ((("feasible",), BOOL, False),)),
    er(97, ARCH, ((("pareto_rank",), RNG_INT(0), False),)),
    er(98, ARCH, ((("dominance",), EN("dominated", "non_dominated", "weakly_dominated"), False),)),
    sr(99, _pareto_analysis_is_shaped, doc="trade"),
    sr(100, _pareto_visible_metrics_are_listed, doc="trade"),
    sr(101, _fuzzy_pareto_is_shaped, doc="trade"),
    sr(102, _weak_robustness_has_fuzzy_pareto, doc="trade"),
    er(103, MINING, ((("classification",), EN("driver", "passenger", "fellow_traveler", "opposed"), False),)),
    er(104, MINING, ((("decision_id",), STR, False), (("classification",), STR, False), (("rationale",), STR, False))),
    sr(105, _tradespace_structure_is_shaped, doc="trade"),
    eall(106, SCEN, _scenarios_are_shaped),
    er(107, SCEN, ((("sampling",), DOE, False),)),
    er(108, PDS, ((("decision_id",), STR, False), (("metric_id",), STR, False), (("main_effect",), NUM, False), (("region",), EN("low", "moderate", "high"), False), (("derivation",), V1, False))),
    er(109, PDS, ((("region",), EN("low", "moderate", "high"), False),)),
    s_leaf(110, ("trade", ("sensitivity_analysis", "robustness_score")), RNG(0, 1)),
    er(111, W("trade", ("refactor_suggestions",), "suggestion_id", need=False), ((("suggestion_id",), STR, False), (("target_decision_ids",), LIST_MIN(1, lambda x: isinstance(x, str)), False), (("rationale",), STR, False), (("expected_impact",), STR, False))),
    s_literal(112, "mine"),
    er(113, ROWS, ((("alternative_id",), ALT_ID, False), (("dominated_by",), P(lambda v: isinstance(v, list) and all(ALT_ID(x) for x in v), ["zz"], "capital letters"), False), (("on_frontier",), BOOL, False), (("pruning_reason",), STR, True))),
    ec(114, ROWS, _on_frontier_matches),
    sr(115, _mined_alternative_ids_are_unique, doc="mine"),
    ec(116, ROWS, _dominators_are_rows),
    ec(117, ROWS, lambda el, _ctx: isinstance(el.get("dominated_by"), list) and el.get("alternative_id") not in el["dominated_by"]),
    ec(118, ROWS, lambda el, _ctx: el.get("on_frontier") is True or (el.get("on_frontier") is False and isinstance(el.get("pruning_reason"), str) and el["pruning_reason"].strip() != "")),
    s_literal(119, "opt"),
    s_min(120, ("opt", ("sub_problems",)), 1),
    er(121, SUBS, ((("sub_problem_id",), STR, False), (("decision_ids",), LIST_MIN(1, lambda x: isinstance(x, str)), False))),
    er(122, SUBS, ((("pattern",), PATTERNS, False),)),
    er(123, SUBS, ((("element_interactions", "*", "kind"), EN("compatibility", "synergy", "interference"), (0,)), (("element_interactions", "*", "weight"), NUM, (0,)), (("element_interactions", "*", "from_element_id"), STR, (0,)), (("element_interactions", "*", "to_element_id"), STR, (0,)))),
    er(124, SUBS, ((("architecture_style",), STYLES, True),)),
    ec(125, SUBS, _pattern_gate(("down_selecting",), "element_interactions", lambda v: isinstance(v, list) and len(v) >= 1)),
    ec(126, SUBS, _pattern_gate(("assigning", "connecting"), "architecture_style", STYLES)),
    s_leaf_opt(127, ("opt", ("composition", "operator")), EN("cartesian_product", "sequential", "hierarchical", "shared_resource")),
    sr(128, _several_sub_problems_have_composition, doc="opt"),
    Rule(num_id(129), "record", _composition_names_sub_problems, doc="opt"),
    s_leaf(130, ("opt", ("value_function", "kind")), EN("weighted_sum", "multiplicative", "lexicographic", "satisficing")),
    sr(131, _value_function_has_weights, doc="opt"),
    sr(132, _constraint_hardness_is_shaped, doc="opt"),
    s_leaf(133, ("opt", ("solver", "kind")), EN("exhaustive", "branch_and_bound", "genetic_algorithm", "simulated_annealing", "mip")),
    sr(134, _exhaustive_solver_has_few_interactions, doc="opt"),
    sr(135, _sub_problem_count_is_bounded, doc="opt"),
    er(136, W("opt", ("architect_task_assignments",), None, need=False), ((("task",), EN("frame_problem", "select_pattern", "compose_subproblems", "tune_value_function", "verify_constraints", "choose_solver"), False),)),
    s_leaf_opt(137, ("opt", ("non_dominated_architecture_ids",)), STRS),
    er(138, ENTRIES, ((("decision_node_id",), DN_ID, False), (("variance",), RNG(0), False), (("rank",), RNG_INT(1), False), (("seed",), INT, False), (("math_derivation",), V2, False))),
    er(139, ENTRIES, ((("perturbation_band_pct",), RNG(0, 100), True),)),
    s_leaf(140, ("p17b", ("method",)), EN("weight_perturbation_variance")),
    s_leaf(141, ("p17b", ("reproducibility_hash",)), RX(r"^[a-f0-9]{8,64}$")),
    sr(142, _sensitivity_ranks_are_consecutive, doc="p17b"),
    sr(143, _repeated_seed_gives_one_variance, doc="p17b"),
    sr(180, _variance_falls_with_rank, doc="p17b"),
    er(144, BIND, ((("decision_node_id",), DN_ID, False), (("alternative_id",), ALT_ID, False), (("criterion_id",), PC_ID, False))),
    ec(145, BIND, _bound_to_ok),
    ec(146, BIND, lambda el, _ctx: isinstance(el.get("bound_to"), dict) and (el["bound_to"].get("source") != "nfr" or RX(r"^NFR\.[0-9]{2,}$")(el["bound_to"].get("nfr_id")))),
    ec(147, BIND, lambda el, _ctx: isinstance(el.get("bound_to"), dict) and (el["bound_to"].get("source") != "inferred" or MINLEN(5)(el["bound_to"].get("rationale")))),
    er(148, BIND, ((("provisional",), BOOL, True),)),
    er(149, BIND, ((("hash_chain_prev",), RX(r"^[a-f0-9]{8,64}$|^GENESIS$"), False),)),
    s_leaf_opt(150, ("p19", ("kb_8_entries_consulted",)), STRS),
    er(151, DECISIONS, ((("inputs",), LIST_MIN(1), False), (("inputs", "*", "name"), MINLEN(1), False), (("inputs", "*", "source"), MINLEN(1), False))),
    ec_self(152, DECISIONS, _tree_rules_ok),
    ec_self(153, DECISIONS, _tree_ends_in_default),
    ec_self(154, DECISIONS, _confidence_in_range),
    er(155, DECISIONS, ((("confidence_modifiers",), ARR, False), (("confidence_modifiers", "*", "when"), MINLEN(1), False), (("confidence_modifiers", "*", "delta"), NUM, False))),
    ec_self(156, DECISIONS, _raising_modifiers_capped),
    er(158, DECISIONS, ((("target_field",), TARGET, False),)),
    *_ENGINE_PRESENCE,
    sr(168, _routing_rules_gate_batch_and_low_tiers),
    sr(172, _header_fields_are_text),
    sr(173, _upstream_refs_are_text),
    sr(174, _phase_documents_are_held),
    er(175, W("root", ("decision_audit",), "row_id"), ((("row_id",), STR, False), (("decision_node_id",), STR, False), (("model_version",), STR, False), (("kb_chunk_ids",), STRS, False), (("engine_rule_id",), STR, False), (("timestamp",), STR, False), (("hash_chain_prev",), STR, False), (("hash_self",), STR, False), (("provisional",), BOOL, False))),
    ec(176, DECISIONS, _scores_have_audit_rows),
    s_leaf(177, ("root", ("selected_architecture_id",)), MINLEN(1)),
    s_leaf_opt(178, ("root", ("scale_tier",)), EN(*SCALE_TIERS)),
    er(181, DECISIONS, ((("provenance", "atlas_peer_slugs"), P(lambda v: isinstance(v, list) and len(v) <= 5, ["a"] * 6, "at most 5 slugs"), (0, 1)),)),
    sr(182, _phase_documents_pass_schemas),
    eall(183, BIND, _binding_rows_chain_hashes),
    er(184, ASSIGN, ((("value",), STR, False), (("status",), STR, False))),
    er(185, ASSIGN, ((("confidence",), NUM, False), (("matched_rule_id",), STR, False), (("grounding",), P(lambda v: v is not None, None, "present"), False))),
    sr(186, _payload_holds_tier_and_priors),
    er(187, W("root", ("payload", "methodology_citations"), None, need=False), ((("kbSource",), STR, False), (("module",), STR, False), (("phase",), STR, False), (("section",), P(lambda v: v is None or isinstance(v, str), 7, "a string or null"), False), (("content",), P(lambda v: isinstance(v, str) and len(v) <= 500, "x" * 501, "at most 500 characters"), False), (("chunkIndex",), INT, False), (("similarity",), NUM, False))),
    sr(196, _architecture_count_is_five_to_seven, doc="trade"),
    ec(197, ARCH, _excluded_when_violating),
    sr(198, _utopia_point_matches_metrics, doc="trade"),
    ec(201, PDS, _main_effect_matches),
    sr(202, _value_function_metrics_are_two_to_five, doc="opt"),
    ec("DN.A1", DECISIONS, _has_edge),
)
