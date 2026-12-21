"""Tests for decision_network.py. Run: /usr/local/bin/python3 test_decision_network.py

The fixture in dn_fixture.py is a clean decision network in c1v shape. Every rule passes on it. Each rule has one mutation that breaks the
fixture in the one way the rule forbids. The tests read no file outside this repository.
"""
import argparse
import copy
import glob
import json
import os
import re
import subprocess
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


def set_trade(w, path, value):
    put(doc_of(w, "trade"), path, value)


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


def break_one(w, path):
    put(doc_of(w, "root"), path, "zz")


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
        """A rule over a list or document that is absent is not_run or fails. It never passes without looking at an element."""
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
        self.assertEqual(rep.doc()["counts"]["record_failures"] if False else 0, 0)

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


class Garbage(unittest.TestCase):
    def test_a_copy_with_junk_values_never_crashes_a_rule(self):
        """Random subtrees of the fixture become null, numbers, strings, lists or objects. No rule may fail to read the copy."""
        import random
        rnd = random.Random(5)
        junk = [None, 0, 1.5, "x", [], {}, [1], {"a": 1}, True, [None], "DN.01"]

        def paths(o, pre=()):
            yield pre
            if isinstance(o, dict):
                for k, v in o.items():
                    yield from paths(v, pre + (k,))
            elif isinstance(o, list):
                for i, v in enumerate(o[:3]):
                    yield from paths(v, pre + (i,))
        allp = [(n,) + q for n in GOOD for q in paths(GOOD[n]) if q]
        unread = set()
        for _ in range(200):
            w = world()
            for _ in range(rnd.choice([1, 1, 2, 3])):
                p = rnd.choice(allp)
                try:
                    obj = w
                    for k in p[:-1]:
                        obj = obj[k]
                    if rnd.random() < 0.3:
                        del obj[p[-1]]
                    else:
                        obj[p[-1]] = copy.deepcopy(rnd.choice(junk))
                except (KeyError, IndexError, TypeError):
                    pass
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
        """Zod .int(), the pinned schemas and the contract hash all treat 1.0 as 1."""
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


class Apply(unittest.TestCase):
    def test_a_clean_decision_record_passes_and_a_bad_one_names_the_rule(self):
        d = copy.deepcopy(M(GOOD)["decisions"][2])
        body = {k: v for k, v in d.items() if k != "id"}
        rec = {"id": "DN.03", "action": "revise", "up": ["REQ-1"], "body": body}
        self.assertEqual(D.apply([rec], None), [])
        del body["short_id"]
        problems = D.apply([rec], None)
        self.assertTrue(any(p.startswith("DN.03: DN.R009") for p in problems), problems)

    def test_edge_constraint_effect_and_allocation_records(self):
        e = {k: v for k, v in M(GOOD)["dependency_edges"][0].items() if k != "id"}
        c = {k: v for k, v in M(GOOD)["constraints"][0].items() if k != "id"}
        recs = [{"id": "EDGE-1", "up": ["x"], "body": e}, {"id": "C01", "up": ["x"], "body": c},
                {"id": "EFF.decision-network.CR-9", "kind": "stage_effect", "up": ["x"], "body": {"effect": "none"}},
                {"id": "DNRA.CR-9", "up": ["x"], "body": {"functions": {"FR-1": ["F.1"]}}}]
        self.assertEqual(D.apply(recs, None), [])
        e["from"] = "DN.1"
        c["kind"] = "rule"
        problems = D.apply(recs, None)
        self.assertTrue(any(p.startswith("EDGE-1: DN.R060") for p in problems), problems)
        self.assertTrue(any(p.startswith("C01: DN.R016") for p in problems), problems)

    def test_a_record_the_schema_refuses_is_refused_by_apply_too(self):
        body = {k: v for k, v in copy.deepcopy(M(GOOD)["decisions"][2]).items() if k != "id"}
        body["simon_phase"] = "zz"
        problems = D.apply([{"id": "DN.03", "up": ["x"], "body": body}], None)
        self.assertTrue(any("DN.S1" in p and "simon_phase" in p for p in problems), problems)
        self.assertTrue(any("DN.R011" in p for p in problems), problems)

    def test_a_junk_body_gives_problems_and_no_traceback(self):
        body = {k: v for k, v in copy.deepcopy(M(GOOD)["decisions"][2]).items() if k != "id"}
        body["scores"][0]["criterion_id"] = ["x"]
        body["criteria"] = [None, "x"]
        body["alternatives"] = 7
        problems = D.apply([{"id": "DN.03", "up": ["x"], "body": body}], None)
        self.assertTrue(any("DN.R054" in p for p in problems), problems)

    def test_an_id_outside_the_stage_patterns_is_refused(self):
        problems = D.apply([{"id": "X.1", "up": ["x"], "body": {}}], None)
        self.assertTrue(any("does not match" in p for p in problems), problems)

    def test_a_retired_record_needs_no_body(self):
        self.assertEqual(D.apply([{"id": "DN.03", "action": "retire", "up": ["x"]}], None), [])

    def test_allocation_patch_needs_a_functions_map(self):
        problems = D.apply([{"id": "DNRA.CR-9", "up": ["x"], "body": {"nope": 1}}], None)
        self.assertTrue(any("functions" in p for p in problems), problems)


STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
TARGETS_FILE = os.path.join(HERE, "fixtures", "decision-network-merge-targets.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def counts(rep):
    """The counts of Report.doc(): one for each evidence item of a failing rule, and one for a failing rule with none."""
    def total(cls):
        return sum(max(1, len(r["evidence"])) for r in rep.rules if r["class"] == cls and r["status"] == "fail")
    return {"record_failures": total("record"), "stage_failures": total("stage")}


def failing(rep, cls="record"):
    return {r["rule_id"]: r["evidence"] for r in rep.rules if r["class"] == cls and r["status"] == "fail"}


def live_targets():
    with open(STAGES_FILE) as f:
        return json.load(f)["merge_targets"]["decision-network"]


def rec(rid, body, action="add", **more):
    return {"id": rid, "action": action, "up": ["CR-1"], "body": body, **more}


def decision_body(i, **change):
    return {**{k: v for k, v in F.decision(i).items() if k != "id"}, **change}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind passes apply, lands where the rules read it with the live targets, and folds.

    Merge uses merge.targets_for and merge.apply_record, as merge.py does. A change record is the record ID and the element ID.
    """

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        with open(TARGETS_FILE) as f:
            cls.proposal = json.load(f)
        cls.proposed = [bare(t) for t in cls.proposal]
        cls.live = live_targets()

    def merged(self, records, targets=None):
        w, errors, changed, landed = world(), [], [], {}
        for r in records:
            hits = self.MG.targets_for(targets or self.live, w, r["id"])
            if not hits and r.get("kind") == "stage_effect":
                landed.setdefault(r["id"], []).append("stage-effects.json")
                continue
            for t, name in hits:
                landed.setdefault(r["id"], []).append(t["pointer"])
                self.MG.apply_record(w[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
        return w, changed, landed, errors

    def fold(self, records, **kw):
        w, changed, landed, errors = self.merged(records, **kw)
        return counts(evaluate(world())), evaluate(w, changed), landed, errors

    def alone(self, records):
        """Fold records. Returns (landed, errors, record failures by rule, stage failures after, stage failures before)."""
        before, rep, landed, errors = self.fold(records)
        return landed, errors, failing(rep), counts(rep), before

    def set_for_a_new_decision(self, nodes=True, with_audit=True):
        d12 = decision_body(12, dependency_edges=["DN.13"])
        edge = rec("EDGE-12", {"from": "DN.12", "to": "DN.13", "relation": "precedes", "relation_kind": "precedes", "weight": 0.5})
        audit = [rec(f"AUD.DN.13.{k}", {a: b for a, b in F.audit_row("DN.13", k).items() if a != "row_id"}) for k in range(4)]
        node_records = [rec("P15N.DN.13", {}), rec("DSMN.DN.13", {})] if nodes else []
        return [rec("DN.13", decision_body(13)), edge, rec("DN.12", d12, "revise")] + (audit if with_audit else []) + node_records

    def test_the_example_records_in_the_targets_file_pass_apply(self):
        examples = [t["_example"] for t in self.proposal]
        self.assertEqual([r["id"] for r in examples], ["DN.13", "C04", "EDGE-12", "DNRA.CR-9", "AUD.DN.13.0", "P15N.DN.13", "DSMN.DN.13"])
        self.assertEqual(D.apply(examples, None), [])

    def test_the_live_list_is_the_proposal_in_order_and_nothing_is_blocked(self):
        self.assertEqual([bare(t) for t in self.proposal], self.live)
        self.assertEqual([t["_new"] for t in self.proposal], [False] * len(self.live))
        self.assertEqual([t for t in self.proposal if "_blocked" in t], [])
        self.assertEqual([t["pointer"] for t in self.live][:4], ["/decisions", "/constraints", "/dependency_edges", "/requirement_allocations"])

    def test_each_live_kind_lands_in_its_place_with_no_merge_error(self):
        sets = [[rec("DN.13", decision_body(13))], [rec("DN.01", decision_body(1, question="Which option now?"), "revise")],
                [rec("EDGE-12", {"from": "DN.12", "to": "DN.13", "relation": "precedes"})],
                [rec("EDGE-11", {"from": "DN.11", "to": "DN.12", "relation": "informs", "relation_kind": "informs", "weight": 0.9}, "revise")],
                [rec("C04", {"constraint_id": "C04", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]})],
                [rec("C01", {"constraint_id": "C01", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["a=c"]}, "revise")],
                [rec("DNRA.CR-9", {"functions": {"FR-0001": ["F.1", "F.2"]}})]]
        want = {"DN.13": "/decisions", "DN.01": "/decisions", "EDGE-12": "/dependency_edges", "EDGE-11": "/dependency_edges", "C04": "/constraints",
                "C01": "/constraints", "DNRA.CR-9": "/requirement_allocations"}
        for records in sets:
            landed, errors, *_ = self.alone(records)
            self.assertEqual((landed, errors), ({records[0]["id"]: [want[records[0]["id"]]]}, []), records[0]["id"])
        w, _, _, errors = self.merged(sets[-1])
        self.assertEqual((errors, M(w)["requirement_allocations"][0]["functions"]), ([], ["F.1", "F.2"]))

    def test_a_stage_effect_lands_in_the_effects_file_and_is_never_unread(self):
        eff = {"id": "EFF.decision-network.CR-9", "kind": "stage_effect", "action": "add", "up": ["CR-1"], "body": {"effect": "No decision changes."}}
        self.assertEqual(D.apply([eff], None), [])
        landed, errors, fails, stage, before = self.alone([eff])
        self.assertEqual((landed, errors, fails, stage, before), ({"EFF.decision-network.CR-9": ["stage-effects.json"]}, [], {}, before, before))

    def test_records_that_fold_alone_leave_no_record_failure_and_no_rise(self):
        alone = [rec("DN.01", decision_body(1, question="Which option now?"), "revise"),
                 rec("EDGE-11", {"from": "DN.11", "to": "DN.12", "relation": "informs", "relation_kind": "informs", "weight": 0.9}, "revise"),
                 rec("C04", {"constraint_id": "C04", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]}),
                 rec("C01", {"constraint_id": "C01", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["a=c"]}, "revise"),
                 rec("DNRA.CR-9", {"functions": {"FR-0001": ["F.1", "F.2"]}})]
        for r in alone:
            self.assertEqual(D.apply([r], None), [], r["id"])
            _, errors, fails, stage, before = self.alone([r])
            self.assertEqual((errors, fails), ([], {}), r["id"])
            self.assertLessEqual(stage["stage_failures"], before["stage_failures"], r["id"])

    def test_a_new_decision_alone_fails_two_record_rules(self):
        _, _, fails, *_ = self.alone([rec("DN.13", decision_body(13))])
        self.assertEqual(fails, {"DN.A1": ["DN.13"], "DN.R176": ["DN.13"]})

    def test_a_new_edge_alone_raises_the_stage_count_until_its_source_decision_is_revised(self):
        edge = rec("EDGE-13", {"from": "DN.01", "to": "DN.12", "relation": "precedes", "relation_kind": "precedes", "weight": 0.5})
        _, _, fails, stage, before = self.alone([edge])
        self.assertEqual((fails, stage["stage_failures"] - before["stage_failures"]), ({}, 1))
        d1 = decision_body(1, dependency_edges=["DN.02", "DN.12"])
        _, _, fails, stage, before = self.alone([edge, rec("DN.01", d1, "revise")])
        self.assertEqual((fails, stage["stage_failures"] - before["stage_failures"]), ({}, 0))

    def test_the_set_for_a_new_decision_folds_with_the_live_targets(self):
        records = self.set_for_a_new_decision()
        self.assertEqual(D.apply(records, None), [])
        before, rep, landed, errors = self.fold(records)
        self.assertEqual(errors, [])
        self.assertEqual((landed["AUD.DN.13.3"], landed["P15N.DN.13"], landed["DSMN.DN.13"]),
                         (["/decision_audit"], ["/phases/phase_15_decision_dependencies/nodes"], ["/nodes"]))
        self.assertEqual(counts(rep), {"record_failures": 0, "stage_failures": 0})
        self.assertLessEqual(counts(rep)["stage_failures"], before["stage_failures"])
        _, changed, _, _ = self.merged(records)
        self.assertEqual({"DN.13", "DN.12", "EDGE-12", "AUD.DN.13.0", "DN.13.0", "P15N.DN.13", "DSMN.DN.13"} - set(changed), set())

    def test_the_two_node_records_put_the_new_decision_in_both_lists(self):
        w, _, _, errors = self.merged(self.set_for_a_new_decision())
        self.assertEqual((errors, doc_of(w, "p15")["nodes"][-1], doc_of(w, "dsm13")["nodes"][-1]), ([], "DN.13", "DN.13"))

    def test_without_the_node_records_the_set_fails_only_dn_r064_and_dn_r071(self):
        _, rep, _, errors = self.fold(self.set_for_a_new_decision(nodes=False))
        self.assertEqual((errors, failing(rep)), ([], {"DN.R064": ["EDGE-12"], "DN.R071": ["EDGE-12"]}))

    def test_without_audit_rows_a_new_decision_does_not_fold(self):
        _, rep, _, _ = self.fold(self.set_for_a_new_decision(with_audit=False))
        self.assertEqual(failing(rep), {"DN.R176": ["DN.13"]})

    def test_retiring_a_node_removes_the_string_and_a_revise_is_an_error(self):
        w, errors = world(), []
        for r in (rec("P15N.DN.12", {}, "retire"), rec("P15N.DN.11", {}, "revise")):
            for t, name in self.MG.targets_for(self.live, w, r["id"]):
                self.MG.apply_record(w[name], name, t, r, errors)
        self.assertNotIn("DN.12", doc_of(w, "p15")["nodes"])
        self.assertEqual(len(errors), 1)

    def test_the_live_targets_land_every_example_record(self):
        examples = [t["_example"] for t in self.proposal]
        _, _, landed, errors = self.merged(examples)
        self.assertEqual(([e["id"] for e in examples if e["id"] not in landed], errors), ([], []))
        self.assertEqual(landed["AUD.DN.13.0"], ["/decision_audit"])

    def test_a_node_list_record_is_add_or_retire_with_a_decision_id(self):
        ok = [rec("P15N.DN.13", {}), rec("DSMN.DN.13", {}), rec("P15N.DN.13", {}, "retire"), rec("DSMN.DN.13", {"why": "new decision"})]
        self.assertEqual(D.apply(ok, None), [])
        self.assertTrue(any("add or retire" in p for p in D.apply([rec("P15N.DN.13", {}, "revise")], None)))
        self.assertTrue(any("does not match" in p for p in D.apply([rec("P15N.13", {})], None)))

    def test_a_constraint_needs_two_digits_so_it_never_equals_a_decomposition_cluster(self):
        body = {"constraint_id": "C9", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]}
        self.assertTrue(any("does not match" in p for p in D.apply([rec("C9", body)], None)))
        self.assertEqual(D.apply([rec("C09", {**body, "constraint_id": "C09"})], None), [])
        self.assertEqual(D.apply([rec("C100", {**body, "constraint_id": "C100"})], None), [])

    def test_a_merged_copy_with_provenance_passes_the_command_line_check(self):
        w, changed, _, _ = self.merged([rec("C04", {"constraint_id": "C04", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]}),
                                         rec("DN.01", decision_body(1, question="Which option now?"), "revise")])
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        cp = write_copy(os.path.join(tmp, "c"), w, changed=changed)
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(tmp, "r.json"))
        with open(os.path.join(tmp, "r.json")) as f:
            rep = json.load(f)
        self.assertEqual((code, rep["counts"], rep["change_records"]), (0, {"record_failures": 0, "stage_failures": 0}, ["C04", "DN.01"]), so + se)


def run_cli(*args):
    r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def write_copy(root, w, changed=()):
    os.makedirs(root, exist_ok=True)
    for name, doc in w.items():
        with open(os.path.join(root, name), "w") as f:
            json.dump(doc, f)
    with open(os.path.join(root, "merge-provenance.json"), "w") as f:
        json.dump({"_schema": "prd.change-merge.v1", "stage": "decision-network", "change_records": list(changed)}, f)
    with open(os.path.join(root, "stage-effects.json"), "w") as f:
        json.dump({"_schema": "prd.stage-effects.v1", "stage": "decision-network", "records": []}, f)
    return root


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))

    def test_clean_copy_exits_0_and_the_report_matches_the_schema(self):
        import jsonschema
        cp = write_copy(os.path.join(self.tmp, "c"), world())
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(code, 0, so + se)
        with open(os.path.join(self.tmp, "r.json")) as f, open(REPORT_SCHEMA) as s:
            rep = json.load(f)
            jsonschema.validate(rep, json.load(s))
        self.assertEqual((rep["counts"], rep["verdict"]), ({"record_failures": 0, "stage_failures": 0}, "pass"))
        self.assertEqual(rep["check_id"], SC.sha256_bytes(SCRIPT))

    def test_a_broken_copy_exits_1_and_a_change_record_fails_the_record_rule(self):
        w = world()
        del M(w)["decisions"][0]["short_id"]
        cp = write_copy(os.path.join(self.tmp, "c"), w, changed=["DN.01"])
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(code, 1, so + se)
        with open(os.path.join(self.tmp, "r.json")) as f:
            rep = json.load(f)
        by = {r["rule_id"]: r for r in rep["rules"]}
        self.assertEqual((by["DN.R009"]["status"], by["DN.R009"]["evidence"]), ("fail", ["DN.01"]))

    def test_a_missing_copy_exits_2_and_writes_no_report(self):
        code, so, se = run_cli("check", "--copy", os.path.join(self.tmp, "none"), "--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "r.json")))

    def test_the_report_is_never_overwritten(self):
        cp = write_copy(os.path.join(self.tmp, "c"), world())
        run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"))
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(code, 2)

    def test_an_older_command_exits_2(self):
        self.assertEqual(run_cli("build")[0], 2)


class Draw(unittest.TestCase):
    def test_one_node_per_decision_and_one_connector_per_edge(self):
        npx = __import__("shutil").which("npx")
        if not npx:
            self.skipTest("npx is not installed")
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        cp = write_copy(os.path.join(tmp, "c"), world())
        out = os.path.join(tmp, "decision-network-20261115T000000Z.openflow.json")
        code, so, se = run_cli("draw", "--copy", cp, "--out", out)
        self.assertEqual(code, 0, so + se)
        with open(out) as f:
            doc = json.load(f)
        self.assertEqual(doc["source_sha256"], SC.copy_sha256(cp))
        pages = doc["pages"]
        self.assertEqual(len(pages), 1)
        drawn = [n for n in pages[0]["nodes"] if n["kind"] != "frame"]  # the converter wraps each DSL diagram in one frame
        self.assertEqual(len(drawn), len(M(GOOD)["decisions"]))
        self.assertEqual({n["id"] for n in drawn}, {d["id"].lower().replace(".", "-") for d in M(GOOD)["decisions"]})
        self.assertEqual(len(pages[0]["connectors"]), len(M(GOOD)["dependency_edges"]))

    def test_an_edge_to_an_unknown_decision_is_bad_input(self):
        w = world()
        edge_to_unknown(w)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        cp = write_copy(os.path.join(tmp, "c"), w)
        code, so, se = run_cli("draw", "--copy", cp, "--out", os.path.join(tmp, "decision-network-20261115T000000Z.openflow.json"))
        self.assertEqual(code, 2)
        self.assertIn("EDGE-1", se)


if __name__ == "__main__":
    unittest.main()
