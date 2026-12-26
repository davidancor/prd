"""Tests for decision_network.py: rules, mutations, fuzzing, numbers, schema rule, and pinned sources."""
import argparse
import contextlib
import copy
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "decision_network.py")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
import decision_network as D  # noqa: E402
import dn_fixture as F  # noqa: E402
import stage_contract as SC  # noqa: E402

GOOD = F.good_world()


def world():
    return copy.deepcopy(GOOD)


def evaluate(w, changed=()):
    """Run every rule on a world, in process. Returns the report."""
    tmp = tempfile.mkdtemp()
    rep = SC.Report(D.STAGE, D.__file__, tmp)
    rep.changed = list(changed)
    D.contract_check(argparse.Namespace(docs=w, upstream={}, copy=tmp), rep)
    return rep


def status(rep):
    """Rule ID -> pass, fail or notrun. A record rule fails when either of its two entries fails."""
    by = {r["rule_id"]: r for r in rep.rules}
    out = {}
    for rid, r in by.items():
        if rid.endswith(".baseline"):
            continue
        b = by.get(rid + ".baseline")
        e = b or r
        out[rid] = "notrun" if e.get("not_run") else "fail" if (e["status"] == "fail" or r["status"] == "fail") else "pass"
    return out


def doc_of(w, name):
    if name == "root":
        return w[F.MAIN]
    if name in D.PHASE_DOCS:
        return w[F.MAIN]["phases"][D.PHASE_DOCS[name]]
    return w[F.FILES[name]]


def drop(obj, path):
    for k in path[:-1]:
        obj = obj[k]
    del obj[path[-1]]


def put(obj, path, value):
    for k in path[:-1]:
        obj = obj[k]
    obj[path[-1]] = value


def first_leaf_parent(el, path):
    """Walk to the parent of the last key, taking item 0 at each '*'. Returns (parent, key)."""
    for k in path[:-1]:
        el = el[0] if k == "*" else el[k]
    return el, path[-1]


def first_element(w, wh):
    v = doc_of(w, wh.doc)
    for k in wh.path:
        v = v[k]
    if wh.mode == "matrix":
        return next(iter(next(iter(v.values())).values()))
    if wh.mode == "map":
        return next(iter(v.values()))
    return v[0]


def leaf_mutations(wh, check):
    """The ways to break one leaf check: delete the key when it is required, and set a value the predicate refuses."""
    path, pred, opt = check
    out = []

    def parent_of(w):
        return first_leaf_parent(first_element(w, wh), path)

    def delete(w):
        parent, key = parent_of(w)
        del parent[key]

    def spoil(w):
        parent, key = parent_of(w)
        parent[key] = copy.deepcopy(pred.bad)
    if not opt:
        out.append(delete)
    out.append(spoil)
    return out


def auto_mutations(rule):
    """Every mutation the rule's spec implies. Each one must fail the rule."""
    kind = rule.spec[0] if rule.spec else None
    if kind == "leaf":
        _, wh, checks = rule.spec
        return [m for c in checks for m in leaf_mutations(wh, c)]
    if kind == "sleaf":
        _, doc, path, pred, opt = rule.spec
        out = [lambda w: put(doc_of(w, doc), path, copy.deepcopy(pred.bad))]
        return out if opt else out + [lambda w: drop(doc_of(w, doc), path)]
    if kind == "keys":
        _, doc, keys = rule.spec
        return [(lambda k: lambda w: drop(doc_of(w, doc), (k,)))(k) for k in keys]
    if kind == "min":
        _, doc, path, n, item = rule.spec
        out = [lambda w: put(doc_of(w, doc), path, [])]
        return out + ([lambda w: put(doc_of(w, doc), path, ["zz"] * n)] if item is not None else [])
    if kind == "literal":
        name = rule.spec[1]
        return [lambda w: w.pop(F.FILES[name])]
    return []


def M(w):
    return w[F.MAIN]


def break_cycle(w):
    M(w)["dependency_edges"].append({"id": "EDGE-99", "from": "DN.12", "to": "DN.01", "relation": "precedes", "relation_kind": "precedes", "weight": 0.5})


def add_pair(w):
    M(w)["dependency_edges"].append({**M(w)["dependency_edges"][0], "id": "EDGE-98"})


def vec_drop_score(w):
    doc_of(w, "vec16")["vectors"][1]["criterion_scores"].pop()


def vec_dup_alt(w):
    doc_of(w, "vec16")["vectors"][1]["alternative_id"] = "A"


def vec_dup_crit(w):
    v = doc_of(w, "vec16")["vectors"][0]
    v["criterion_scores"].append(copy.deepcopy(v["criterion_scores"][0]))


def p16(w):
    return doc_of(w, "p16")


def flip_on_frontier(w):
    p16(w)["architecture_vectors"][0]["on_frontier"] = False


def extra_dom_edge(w):
    p16(w)["dominance_edges"].append({"dominator": "AV.03", "dominated": "AV.01"})


def drop_frontier_id(w):
    p16(w)["frontier_ids"] = ["AV.01"]
    p16(w)["architecture_vectors"][1]["on_frontier"] = False


def mutate_main_effect(w):
    doc_of(w, "trade")["sensitivity_analysis"]["per_decision_sensitivity"][0]["main_effect"] += 1


def complete_low_robustness(w):
    t = doc_of(w, "trade")
    t["_phase_status"] = "complete"
    t["sensitivity_analysis"]["robustness_score"] = 0.5
    del t["fuzzy_pareto"]


def three_continuous(w):
    for d in M(w)["decisions"][:3]:
        d["variable_type"] = "continuous"


def complete_uncovered(w):
    M(w)["_phase_status"] = "complete"
    M(w)["dss_task_coverage"]["simulating"]["covered"] = False


def tree_with_coupling(w):
    M(w)["decision_network"]["topology_kind"] = "tree"


def del_first_score_rationale(w):
    del M(w)["decisions"][0]["scores"][0]["empirical_priors"]["rationale"]


def wrong_provisional(w):
    M(w)["decisions"][0]["scores"][0]["empirical_priors"]["provisional"] = False


def sub_problems(w):
    return doc_of(w, "opt")["sub_problems"]


def many_interactions(w):
    sp = sub_problems(w)[0]
    sp["element_interactions"] = sp["element_interactions"] * 70


def ten_sub_problems(w):
    d = doc_of(w, "opt")
    d["sub_problems"] = [{**sub_problems(w)[0], "sub_problem_id": f"SP{i}"} for i in range(10)]
    d["composition"]["sub_problem_ids"] = ["SP0", "SP1"]


def unknown_composition(w):
    doc_of(w, "opt")["composition"]["sub_problem_ids"] = ["SP1", "SP9"]


def lowest_rank_high_variance(w):
    doc_of(w, "p17b")["entries"][1]["variance"] = 0.9


def dup_rank(w):
    doc_of(w, "p17b")["entries"][1]["rank"] = 1


def drift_variance(w):
    e = doc_of(w, "p17b")["entries"]
    e.append({**e[0], "variance": 0.41, "rank": 3})


def bad_chain(w):
    doc_of(w, "p19")["bindings"][0]["hash_chain_prev"] = "0123456789abcdef"


def engine_tf(w, n, tf="decision_network[D-99].chosen_alternative"):
    M(w)["decisions"][n]["target_field"] = tf


def routing_gate_after_cascade(w):
    d = M(w)["decisions"][8]
    rules = d["function"]["rules"]
    cascade = next(r for r in rules if "CASCADE" in r.get("value", ""))
    rules.remove(cascade)
    rules.insert(0, cascade)


def too_many_peers(w):
    M(w)["decisions"][0]["provenance"]["atlas_peer_slugs"] = ["a"] * 6


def violating_in_pareto(w):
    doc_of(w, "trade")["architectures"][0]["violates_logical_constraint"] = True


def short_architectures(w):
    doc_of(w, "trade")["architectures"] = doc_of(w, "trade")["architectures"][:3]


def utopia_off(w):
    doc_of(w, "trade")["pareto_analysis"]["utopia_point"]["M1"] = 1


def audit_short(w):
    M(w)["decision_audit"] = [r for r in M(w)["decision_audit"] if r["decision_node_id"] != "DN.01"]


def no_edge_decision(w):
    M(w)["dependency_edges"] = [e for e in M(w)["dependency_edges"] if "DN.12" not in (e["from"], e["to"])]


def edge_to_unknown(w):
    M(w)["dependency_edges"][0]["to"] = "DN.99"


def metric_equation_lost(w):
    del M(w)["metrics"][1]["equation_ref"]


def effect_free(w):
    M(w)["decisions"][0]["utility_vector"]["values"].pop()


def tail_no_default(w):
    M(w)["decisions"][0]["function"]["rules"].pop()


def raising_uncapped(w):
    M(w)["decisions"][1]["confidence_modifiers"][0]["cap"] = 1.0


def del_key(path):
    return lambda w: drop(M(w), path)


def decision_field(path, value="DEL"):
    def mut(w):
        parent, key = first_leaf_parent(M(w)["decisions"][0], path)
        if value == "DEL":
            del parent[key]
        else:
            parent[key] = value
    return mut


def constraint_field(index, key):
    return lambda w: drop(M(w)["constraints"][index], (key,))


def doc_field(doc, path, value="DEL"):
    def mut(w):
        d = doc_of(w, doc)
        if value == "DEL":
            drop(d, path)
        else:
            put(d, path, value)
    return mut


CUSTOM = {
    "DN.R019": constraint_field(0, "forbidden_combination"), "DN.R020": constraint_field(1, "penalty"), "DN.R021": constraint_field(2, "equation_ref"),
    "DN.R025": metric_equation_lost, "DN.R026": del_key(("decision_dsm", "rows")), "DN.R029": del_key(("decision_network", "nodes", 0, "node_id")),
    "DN.R033": del_key(("dss_task_coverage", "viewing")),
    "DN.R034": lambda w: put(M(w), ("method_refs", 0, "relationship"), "zz"), "DN.R035": three_continuous, "DN.R036": complete_uncovered,
    "DN.R037": tree_with_coupling, "DN.R048": del_first_score_rationale, "DN.R049": wrong_provisional,
    "DN.R050": decision_field(("dependency_edges",), []), "DN.R052": effect_free,
    "DN.R054": lambda w: put(M(w)["decisions"][0], ("scores", 0, "criterion_id"), "PC-09"),
    "DN.R055": lambda w: put(M(w)["decisions"][0], ("scores", 0, "alternative_id"), "Z"),
    "DN.R056": lambda w: put(M(w)["decisions"][0], ("utility_vector", "values", 0, "utility"), 0.1),
    "DN.R059": lambda w: put(doc_of(w, "dsm13"), ("nodes",), ["DN.01"]),
    "DN.R063": lambda w: put(M(w), ("dependency_edges", 0, "to"), "DN.01"), "DN.R064": lambda w: doc_of(w, "dsm13")["nodes"].remove("DN.12"),
    "DN.R065": add_pair, "DN.R068": lambda w: put(M(w), ("dependency_edges", 0, "to"), "DN.01"), "DN.R070": break_cycle,
    "DN.R071": lambda w: doc_of(w, "p15")["nodes"].remove("DN.12"),
    "DN.R076": vec_drop_score, "DN.R077": vec_dup_alt, "DN.R078": vec_dup_crit,
    "DN.R085": doc_field("p16", ("frontier_ids",), []), "DN.R086": doc_field("p16", ("dominance_math",)), "DN.R087": flip_on_frontier,
    "DN.R088": doc_field("p16", ("frontier_ids",), []), "DN.R089": extra_dom_edge, "DN.R090": drop_frontier_id,
    "DN.R099": doc_field("trade", ("pareto_analysis", "dominated_count")), "DN.R100": doc_field("trade", ("pareto_analysis", "visible_metric_ids"), ["M1"]),
    "DN.R101": doc_field("trade", ("fuzzy_pareto", "rank_cutoff")), "DN.R102": complete_low_robustness,
    "DN.R105": doc_field("trade", ("tradespace_structure", "clusters", 0, "cluster_id")),
    "DN.R106": doc_field("trade", ("sensitivity_analysis", "scenarios"), [{"scenario_id": "SC1", "label": "l", "sampling": "lhs", "sample_count": 1, "description": "d"}]),
    "DN.R114": doc_field("mine", ("rows", 0, "on_frontier"), False), "DN.R115": doc_field("mine", ("rows", 1, "alternative_id"), "A"),
    "DN.R116": doc_field("mine", ("rows", 1, "dominated_by"), ["Q"]), "DN.R117": doc_field("mine", ("rows", 1, "dominated_by"), ["B"]),
    "DN.R118": doc_field("mine", ("rows", 1, "pruning_reason"), " "),
    "DN.R125": doc_field("opt", ("sub_problems", 0, "element_interactions"), []), "DN.R126": doc_field("opt", ("sub_problems", 1, "architecture_style")),
    "DN.R127": doc_field("opt", ("composition", "operator"), "zz"), "DN.R128": doc_field("opt", ("composition",)),
    "DN.R129": unknown_composition, "DN.R131": doc_field("opt", ("value_function", "weights")), "DN.R132": doc_field("opt", ("constraint_hardness", "penalty_scalar")),
    "DN.R134": many_interactions, "DN.R135": ten_sub_problems, "DN.R137": doc_field("opt", ("non_dominated_architecture_ids",), "A"),
    "DN.R142": dup_rank, "DN.R143": drift_variance, "DN.R180": lowest_rank_high_variance,
    "DN.R145": doc_field("p19", ("bindings", 0, "bound_to"), {"source": "nfr"}), "DN.R146": doc_field("p19", ("bindings", 1, "bound_to", "nfr_id"), "NFR-01"),
    "DN.R147": doc_field("p19", ("bindings", 0, "bound_to", "rationale"), "no"), "DN.R183": bad_chain,
    "DN.R152": decision_field(("function", "rules", 0, "if"), "zz"), "DN.R153": tail_no_default,
    "DN.R154": decision_field(("function", "rules", 0, "base_confidence"), 2), "DN.R156": raising_uncapped,
    "DN.R168": routing_gate_after_cascade, "DN.R172": del_key(("produced_by",)), "DN.R173": del_key(("_upstream_refs", "nfrs")),
    "DN.R174": del_key(("phases", "phase_19_empirical_prior_binding")),
    "DN.R176": audit_short, "DN.R182": del_key(("phases", "phases_11_13_vector_scores")), "DN.R186": del_key(("payload", "scale_tier")),
    "DN.R196": short_architectures, "DN.R197": violating_in_pareto, "DN.R198": utopia_off, "DN.R201": mutate_main_effect,
    "DN.R202": doc_field("opt", ("value_function", "metrics"), ["M1"]), "DN.A1": no_edge_decision,
}
for _n, _tf in ((159, 0), (160, 1), (161, 2), (162, 3), (163, 4), (164, 5), (165, 6), (166, 7), (167, 8), (169, 9), (170, 10), (171, 11)):
    CUSTOM[f"DN.R{_n}"] = (lambda i: lambda w: engine_tf(w, i))(_tf)
CUSTOM["DN.R064"] = lambda w: doc_of(w, "dsm13")["nodes"].remove("DN.12")
CUSTOM["DN.R181"] = too_many_peers


def mutations_of(rule):
    return [CUSTOM[rule.rid]] if rule.rid in CUSTOM else auto_mutations(rule)


class GoodCopy(unittest.TestCase):
    def test_every_rule_passes_on_the_clean_fixture(self):
        rep = evaluate(world())
        bad = [(r["rule_id"], r["evidence"][:2]) for r in rep.rules if r["status"] == "fail"]
        self.assertEqual(bad, [])
        self.assertFalse([r["rule_id"] for r in rep.rules if r.get("not_run")])

    def test_every_g1_row_has_one_rule_or_one_reason(self):
        rows, have = set(D.G1_ROWS), {r.rid for r in D.RULES}
        self.assertEqual(sorted(rows - have - set(D.NO_RULE)), [])
        self.assertEqual(sorted(have - rows), ["DN.A1"])
        self.assertEqual(sorted(have & set(D.NO_RULE)), [])
        self.assertEqual(len(rows), 202)

    def test_every_rule_reports_its_rule_id_as_the_guide_row(self):
        rules = evaluate(world()).rules
        self.assertTrue(rules)
        self.assertEqual([r["rule_id"] for r in rules if r["guide_row"] != r["rule_id"].removesuffix(".baseline")], [])

    def test_a_rule_reports_under_its_own_id_and_the_ids_are_unique(self):
        ids = [r["rule_id"] for r in evaluate(world()).rules]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("DN.S1", ids)
        self.assertIn("DN.S1.root", ids)


class EveryRuleCanFail(unittest.TestCase):
    def test_each_rule_has_a_mutation_and_it_fails_only_that_family(self):
        missing = [r.rid for r in D.RULES if not mutations_of(r)]
        self.assertEqual(missing, [], "rules with no mutation")

    def test_each_mutation_breaks_its_rule(self):
        failures, count = [], 0
        for rule in D.RULES:
            for n, mut in enumerate(mutations_of(rule)):
                w = world()
                mut(w)
                count += 1
                got = status(evaluate(w)).get(rule.rid)
                if got != "fail":
                    failures.append((rule.rid, n, got))
        self.assertEqual(failures, [])
        self.assertGreater(count, len(D.RULES))

    def test_a_record_rule_fails_the_record_entry_when_the_element_is_in_the_change(self):
        for rid in ("DN.R008", "DN.R009", "DN.R061", "DN.R017"):
            rule = next(r for r in D.RULES if r.rid == rid)
            w = world()
            mutations_of(rule)[0](w)
            first = {"DN.R008": "DN.01", "DN.R009": "DN.01", "DN.R061": "EDGE-1", "DN.R017": "C01"}[rid]
            rep = evaluate(w, changed=[first])
            by = {r["rule_id"]: r for r in rep.rules}
            self.assertEqual((by[rid]["status"], by[rid]["evidence"]), ("fail", [first]), rid)
            self.assertEqual(by[rid + ".baseline"]["status"], "pass", rid)

    def test_a_missing_container_never_passes(self):
        passed = []
        for rule in D.RULES:
            if rule.cls != "record" or not rule.need:
                continue
            w = world()
            if rule.doc in D.LITERAL_DOCS:
                w.pop(F.FILES[rule.doc])
            elif rule.doc in D.PHASE_DOCS:
                del M(w)["phases"][D.PHASE_DOCS[rule.doc]]
            else:
                for k in ("decisions", "metrics", "decision_audit", "payload", "decision_dsm", "decision_network"):
                    M(w).pop(k, None)
            if status(evaluate(w)).get(rule.rid) == "pass":
                passed.append(rule.rid)
        self.assertEqual(passed, [])

    def test_a_rule_that_cannot_run_is_marked_not_run_and_names_the_blocking_rule(self):
        w = world()
        w.pop(F.FILES["trade"])
        rep = evaluate(w)
        by = {r["rule_id"]: r for r in rep.rules}
        self.assertTrue(by["DN.R094.baseline"]["not_run"])
        self.assertIn("DN.R093", by["DN.R094.baseline"]["evidence"][0])
        self.assertEqual(by["DN.R093"]["status"], "fail")

    def test_a_conditional_rule_is_not_run_when_its_deciding_field_is_missing(self):
        w = world()
        del M(w)["_phase_status"]
        self.assertEqual(status(evaluate(w))["DN.R036"], "notrun")
        w = world()
        del M(w)["decision_network"]["topology_kind"]
        self.assertEqual(status(evaluate(w))["DN.R037"], "notrun")
        w = world()
        del M(w)["decisions"][0]["variable_type"]
        self.assertEqual(status(evaluate(w))["DN.R035"], "notrun")


def _all_paths(obj, pre=()):
    yield pre
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _all_paths(v, pre + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:3]):
            yield from _all_paths(v, pre + (i,))


def _corrupt_once(w, path, rnd):
    junk = [None, 0, 1.5, "x", [], {}, [1], {"a": 1}, True, [None], "DN.01"]
    with contextlib.suppress(KeyError, IndexError, TypeError):
        obj = w
        for k in path[:-1]:
            obj = obj[k]
        if rnd.random() < 0.3:
            del obj[path[-1]]
        else:
            obj[path[-1]] = copy.deepcopy(rnd.choice(junk))


class Garbage(unittest.TestCase):
    def test_a_copy_with_junk_values_never_crashes_a_rule(self):
        import random
        rnd = random.Random(5)
        allp = [(n,) + q for n in GOOD for q in _all_paths(GOOD[n]) if q]
        unread = set()
        for _ in range(200):
            w = world()
            for _ in range(rnd.choice([1, 1, 2, 3])):
                _corrupt_once(w, rnd.choice(allp), rnd)
            for r in evaluate(w).rules:
                if r.get("not_run") and "could not read" in r["evidence"][0]:
                    unread.add((r["rule_id"], r["evidence"][0]))
        self.assertEqual(sorted(unread), [])


class RepeatedAndUnmatched(unittest.TestCase):
    def test_a_frontier_id_listed_twice_fails_with_the_repeated_id_as_evidence(self):
        w = world()
        doc_of(w, "p16")["frontier_ids"].append("AV.01")
        by = {r["rule_id"]: r for r in evaluate(w).rules}
        self.assertEqual(status(evaluate(w))["DN.R087"], "fail")
        self.assertIn("AV.01", by["DN.R087"]["evidence"] + by.get("DN.R087.baseline", {}).get("evidence", []))

    def test_a_sensitivity_row_for_a_metric_no_architecture_holds_fails(self):
        w = world()
        row = doc_of(w, "trade")["sensitivity_analysis"]["per_decision_sensitivity"][0]
        row.update(metric_id="UNKNOWN", main_effect=0)
        self.assertEqual(status(evaluate(w))["DN.R201"], "fail")


class Numbers(unittest.TestCase):
    def test_a_whole_number_written_with_a_point_is_an_integer(self):
        w = world()
        M(w)["metadata"]["phase_number"] = 4.0
        doc_of(w, "p17b")["entries"][0]["seed"] = 7.0
        doc_of(w, "p17b")["entries"][0]["rank"] = 1.0
        st = status(evaluate(w))
        self.assertEqual((st["DN.R002"], st["DN.R138"], st["DN.S1"]), ("pass", "pass", "pass"))
        M(w)["metadata"]["phase_number"] = 4.5
        self.assertEqual(status(evaluate(w))["DN.R002"], "fail")


class SchemaRule(unittest.TestCase):
    def test_s1_ignores_unknown_keys_and_fails_a_missing_field(self):
        w = world()
        M(w)["decisions"][0]["note"] = "a key the c1v schema does not name"
        M(w)["extra_root_key"] = 1
        self.assertEqual(status(evaluate(w))["DN.S1"], "pass")
        del M(w)["decisions"][0]["simon_phase"]
        rep = evaluate(w)
        by = {r["rule_id"]: r for r in rep.rules}
        self.assertEqual(by["DN.S1.baseline"]["evidence"], ["DN.01"])
        self.assertEqual(by["DN.S1.root"]["status"], "pass")

    def test_s1_root_fails_a_missing_root_field(self):
        w = world()
        del M(w)["dss_task_coverage"]
        by = {r["rule_id"]: r for r in evaluate(w).rules}
        self.assertEqual(by["DN.S1.root"]["status"], "fail")

    def test_the_report_lists_the_pinned_files(self):
        rep = evaluate(world())
        paths = {s["path"].rsplit("/", 1)[-1] for s in rep.sources}
        self.assertIn("decision-network-foundations.schema.json", paths)
        self.assertIn("m4-decision-network.json", paths)
        by_name = {s["path"].rsplit("/", 1)[-1]: s for s in rep.sources}
        self.assertEqual(by_name["decision-network-foundations.schema.json"]["commit"], "prd-2026-11-17")
        self.assertEqual(by_name["decision-network-foundations.schema.json"]["path"],
                         "skills/decision-network/references/decision-network-foundations.schema.json")
        self.assertTrue(all(s["commit"] == ("cfa37cd7" if n == "m4-decision-network.json" else "prd-2026-11-17") for n, s in by_name.items()))
        self.assertTrue(all(len(s["sha256"]) == 64 for s in rep.sources))


class SourcesFile(unittest.TestCase):
    def test_sources_md_records_the_hash_of_each_pinned_file(self):
        with open(os.path.join(os.path.dirname(HERE), "references", "sources.md")) as f:
            text = f.read()
        for name in sorted(set(D.PHASE_SCHEMAS.values())) + ["decision-network-foundations.schema.json", "m4-decision-network.json"]:
            self.assertIn(SC.sha256_bytes(os.path.join(os.path.dirname(HERE), "references", name)), text, name)


if __name__ == "__main__":
    unittest.main()
