"""G-1 rules, fold-path, and draw tests for decomposition.py. Run: python3 test_decomposition_g1_fold.py"""
import copy
import json
import os
import re
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
for _p in (HERE, os.path.join(SKILLS, "change", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import decomposition as DM  # noqa: E402
import merge as MG  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_decomposition_contract import (  # noqa: E402
    FUNCS_NAME,
    KB_SECTION_BOOTHROYD,
    KB_SECTION_SUM,
    PLANE_NAME,
    SMALL_FLOWS,
    SMALL_SPEC,
    Contract,
    dump,
    flow,
    load,
    read,
    run,
)

STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
TARGETS_FILE = os.path.join(HERE, "fixtures", "decomposition-merge-targets.json")


def c0(D):
    return D["level_1_clusters"][0]


def set_(obj, key, value):
    obj[key] = value


G1_BREAKS = {
    "DEC.R01": (lambda D, X: set_(D, "_schema", "module-3.other.v1"), ()),
    "DEC.R02": (lambda D, X: set_(D, "_phase_status", "finished"), ()),
    "DEC.R03": (lambda D, X: set_(D, "decomposition_plane", "geology"), ()),
    "DEC.R04": (lambda D, X: set_(D, "plane_alignment_score", 1.5), ()),
    "DEC.R05": (lambda D, X: set_(D, "plane_rationale", 5), ()),
    "DEC.R06": (lambda D, X: set_(D["complexity_measures"], "N2", -1), ()),
    "DEC.R07": (lambda D, X: set_(D["complexity_measures"], "C_sum", D["complexity_measures"]["C_sum"] + 1), ()),
    "DEC.R08": (lambda D, X: set_(D["complexity_measures"], "C_boothroyd_dewhurst",
                                  D["complexity_measures"]["C_boothroyd_dewhurst"] + 1), ()),
    "DEC.R09": (lambda D, X: set_(D["complexity_measures"], "complexity_source", "other"), ()),
    "DEC.R10": (lambda D, X: D["complexity_derivations"]["sum"].pop("formula"), ()),
    "DEC.R11": (lambda D, X: set_(D["complexity_derivations"]["boothroyd_dewhurst"], "kb_source", 3), ()),
    "DEC.R12": (lambda D, X: set_(D, "essential_complexity", 1.5), ()),
    "DEC.R13": (lambda D, X: set_(D, "delta_above_essential", 1.5), ()),
    "DEC.R14": (lambda D, X: set_(D, "gratuitous_complexity_flag", "yes"), ()),
    "DEC.R15": (lambda D, X: set_(D, "level_1_clusters", []), ()),
    "DEC.R16": (lambda D, X: set_(c0(D), "name", 5), ("C1",)),
    "DEC.R17": (lambda D, X: set_(c0(D), "entities", []), ("C1",)),
    "DEC.R18": (lambda D, X: set_(c0(D), "internal_coupling_score", 2), ("C1",)),
    "DEC.R19": (lambda D, X: set_(c0(D), "level_2_detail_populated", "yes"), ("C1",)),
    "DEC.R20": (lambda D, X: set_(c0(D), "level_2_relationship_evidence", 5), ("C1",)),
    "DEC.R21": (lambda D, X: set_(c0(D), "needs_subdivision", "no"), ("C1",)),
    "DEC.R22": (lambda D, X: set_(D, "conway_law_alignment",
                                  {"target_organizational_structure": "Teams by agent", "aligned": True}), ()),
    "DEC.R23": (lambda D, X: set_(D, "method_refs", [{"phase": "phase-3"}]), ()),
    "DEC.R24": (lambda D, X: (set_(D, "_phase_status", "complete"), set_(c0(D), "level_2_detail_populated", False)), ()),
    "DEC.R25": (lambda D, X: set_(c0(D), "entities", [f"C1.{i} x" for i in range(1, 11)]), ("C1",)),
    "DEC.R26": (lambda D, X: (set_(D, "_phase_status", "complete"), set_(D, "plane_alignment_score", 0.3)), ()),
    "DEC.R28": (lambda D, X: set_(D["complexity_measures"], "N1", 99), ()),
    "DEC.R29": (lambda D, X: set_(D, "delta_above_essential", D["delta_above_essential"] + 1), ()),
    "DEC.R30": (lambda D, X: set_(D, "essential_complexity", D["complexity_measures"]["C_sum"]), ()),
    "DEC.R31": (lambda D, X: D["level_1_clusters"].pop(), ()),
    "DEC.R32": (lambda D, X: set_(c0(D), "consider_merging_level", False), ("C1",)),
    "DEC.R33": (lambda D, X: set_(c0(D), "internal_coupling_score", 0.123), ("C1",)),
    "DEC.R34": (lambda D, X: set_(D, "conway_law_alignment",
                                  {"target_organizational_structure": "Teams by agent", "aligned": False,
                                   "misalignment_notes": "The builders are organized by agent."}), ()),
    "DEC.R35": (lambda D, X: set_(D["complexity_derivations"]["sum"], "kb_section", "not the fixed text"), ()),
    "DEC.R36": (lambda D, X: set_(D, "plane_alignment_score", 0.5), ()),
    "DEC.R38": (lambda D, X: set_(c0(D), "entities", [f"C1.{i} x" for i in range(82)]), ("C1",)),
}
G1_RECORD_RULES = {"DEC.R16", "DEC.R17", "DEC.R18", "DEC.R19", "DEC.R20", "DEC.R21", "DEC.R25", "DEC.R32", "DEC.R33"}


class G1RuleTests(Contract):
    """The rules of G-1 section `decomposition`. DEC.R27 and DEC.R37 have no rule, see references/checks.md."""

    def g1(self, rep):
        return {r["rule_id"]: r for r in rep["rules"] if re.fullmatch(r"DEC\.R\d\d(\.baseline)?", r["rule_id"])}

    def report(self, **opts):
        cp, up = self.make_copy(**opts)
        code, rep, so, se = self.check(cp, up)
        self.assertIsNotNone(rep, so + se)
        return code, rep

    def test_the_clean_fixture_passes_every_rule_and_each_rule_has_a_break(self):
        code, rep = self.report()
        g1 = self.g1(rep)
        ids = {i for i in g1 if not i.endswith(".baseline")}
        self.assertEqual(ids, set(G1_BREAKS))
        self.assertEqual(len(ids), 36)
        self.assertFalse({"DEC.R27", "DEC.R37"} & ids)
        self.assertEqual({r["status"] for r in g1.values()}, {"pass"})
        self.assertEqual({i for i, r in g1.items() if r["class"] == "record"}, G1_RECORD_RULES)
        self.assertEqual({i for i in g1 if i.endswith(".baseline")}, {i + ".baseline" for i in G1_RECORD_RULES})

    def test_every_rule_names_its_own_id_as_the_guide_row(self):
        _, rep = self.report()
        for rid, r in self.g1(rep).items():
            self.assertEqual(r["guide_row"], rid.removesuffix(".baseline"))

    def test_each_rule_fails_when_its_one_condition_breaks(self):
        for rid, (mutate, changed) in G1_BREAKS.items():
            with self.subTest(rule=rid):
                D, X = copy.deepcopy(self.D), copy.deepcopy(self.X)
                mutate(D, X)
                code, rep = self.report(D=D, X=X, change_records=changed)
                self.assertEqual(code, 1)
                rule = self.g1(rep)[rid]
                self.assertEqual(rule["status"], "fail", rule)
                self.assertNotIn("not_run", rule)
                if rid in G1_RECORD_RULES:
                    self.assertEqual((rule["class"], rule["evidence"]), ("record", list(changed)))
                else:
                    self.assertEqual(rule["class"], "stage")
                    self.assertTrue(rule["evidence"], rule)

    def test_a_bad_cluster_the_change_does_not_list_is_counted_in_the_baseline_twin(self):
        D = copy.deepcopy(self.D)
        c0(D)["internal_coupling_score"] = 2
        _, rep = self.report(D=D, change_records=["C2"])
        by = self.g1(rep)
        self.assertEqual((by["DEC.R18"]["status"], by["DEC.R18"]["evidence"]), ("pass", []))
        self.assertEqual(by["DEC.R18.baseline"]["evidence"], ["C1"])
        self.assertEqual(by["DEC.R18.baseline"]["class"], "stage")

    def test_defaults_and_optional_fields_may_be_absent(self):
        D = copy.deepcopy(self.D)
        del D["complexity_derivations"]["boothroyd_dewhurst"]
        del D["complexity_derivations"]["sum"]["inputs"]
        for c in D["level_1_clusters"]:
            c.pop("needs_subdivision", None)
        _, rep = self.report(D=D)
        by = self.g1(rep)
        for rid in ("DEC.R10", "DEC.R11", "DEC.R21", "DEC.R35"):
            self.assertEqual(by[rid]["status"], "pass", by[rid])

    def test_optional_blocks_pass_when_present_and_well_formed(self):
        D = copy.deepcopy(self.D)
        D["conway_law_alignment"] = {"target_organizational_structure": "Teams by agent", "aligned": False,
                                     "misalignment_notes": "high_severity_advisory: the builders are organized by agent."}
        D["method_refs"] = [{"phase": "phase-3", "artifact": "C1", "relationship": "sourced_from", "note": "n"}]
        _, rep = self.report(D=D)
        self.assertEqual({r["status"] for r in self.g1(rep).values()}, {"pass"})

    def test_the_advisory_is_due_only_for_a_stated_structure_that_is_not_aligned(self):
        for cw in ({"target_organizational_structure": None, "aligned": False, "misalignment_notes": None},
                   {"target_organizational_structure": "Teams by step", "aligned": True, "misalignment_notes": None},
                   {"target_organizational_structure": "Teams by step", "aligned": None, "misalignment_notes": None}):
            D = copy.deepcopy(self.D)
            D["conway_law_alignment"] = cw
            _, rep = self.report(D=D)
            self.assertEqual(self.g1(rep)["DEC.R34"]["status"], "pass", cw)

    def test_unknown_keys_fail_no_rule_because_the_schema_rule_ignores_them(self):
        D = copy.deepcopy(self.D)
        D["extra"] = 1
        D["level_1_clusters"][1]["note"] = "x"
        D["complexity_derivations"]["sum"]["why"] = "x"
        D["conway_law_alignment"] = {"target_organizational_structure": None, "aligned": None, "misalignment_notes": None,
                                     "also": 1}
        code, rep = self.report(D=D)
        self.assertEqual(code, 0)
        self.assertEqual({r["status"] for r in rep["rules"]}, {"pass"})

    def test_the_sum_derivation_is_missing_when_the_block_is_gone(self):
        D = copy.deepcopy(self.D)
        del D["complexity_derivations"]["sum"]
        _, rep = self.report(D=D)
        by = self.g1(rep)
        self.assertEqual((by["DEC.R10"]["status"], by["DEC.R35"]["status"]), ("fail", "fail"))

    def test_r28_judges_n1_even_when_p2_blocks_the_flow_numbers(self):
        X, D = copy.deepcopy(self.X), copy.deepcopy(self.D)
        X["functions"][0]["flows"] = []
        D["complexity_measures"]["N1"] = 99
        _, rep = self.report(D=D, X=X)
        rule = self.g1(rep)["DEC.R28"]
        self.assertEqual(rule["status"], "fail")
        self.assertNotIn("not_run", rule)
        self.assertEqual(len(rule["evidence"]), 1)
        self.assertIn("N1", rule["evidence"][0])

    def test_r28_and_r33_say_why_they_did_not_run(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["flows"] = []
        _, rep = self.report(X=X)
        by = self.g1(rep)
        self.assertEqual(by["DEC.R28"]["evidence"], ["P1 to P4 failed, so N3 and N4 are not recomputed"])
        self.assertIs(by["DEC.R28"]["not_run"], True)
        self.assertEqual(by["DEC.R33.baseline"]["evidence"], ["P1 to P4 failed, so the scores are not recomputed"])
        self.assertIs(by["DEC.R33.baseline"]["not_run"], True)
        self.assertEqual((by["DEC.R33"]["class"], by["DEC.R33"]["status"]), ("record", "pass"))

    def test_r33_judges_the_scores_and_leaves_the_evidence_text_to_p9(self):
        D = copy.deepcopy(self.D)
        c0(D)["level_2_relationship_evidence"] = "A short description in the words of another author."
        _, rep = self.report(D=D, change_records=["C1"])
        self.assertEqual(self.g1(rep)["DEC.R33"]["status"], "pass")
        self.assertEqual(self.rules(rep)["DEC.P9"]["status"], "fail")
        c0(D)["external_coupling_score"] = 0.987
        _, rep = self.report(D=D, change_records=["C1"])
        self.assertEqual(self.g1(rep)["DEC.R33"]["evidence"], ["C1"])

    def test_r29_and_r30_are_not_run_when_the_numbers_they_compare_are_missing(self):
        D = copy.deepcopy(self.D)
        del D["essential_complexity"]
        _, rep = self.report(D=D)
        by = self.g1(rep)
        self.assertEqual(by["DEC.R12"]["status"], "fail")
        for rid in ("DEC.R29", "DEC.R30"):
            self.assertIs(by[rid]["not_run"], True, rid)
            self.assertEqual((by[rid]["class"], by[rid]["status"]), ("stage", "fail"))

    def test_a_copy_the_rules_cannot_read_is_never_a_traceback(self):
        D = copy.deepcopy(self.D)
        D["level_1_clusters"][0] = "C1"
        D["complexity_measures"] = []
        D["complexity_derivations"] = None
        code, rep = self.report(D=D)
        self.assertEqual(code, 1)
        self.assertEqual(SC.report_problems(rep), [])

    def test_r36_reads_the_rows_of_the_functions_file(self):
        X = copy.deepcopy(self.X)
        for r in X["plane_alignment"][:6]:
            r["aligned"] = False
        D = copy.deepcopy(self.D)
        D["plane_alignment_score"] = 0.5
        _, rep = self.report(D=D, X=X)
        self.assertEqual(self.g1(rep)["DEC.R36"]["status"], "pass")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def record(rid, action_kind, body=None):
    action, kind = action_kind
    r = {"id": rid, "action": action, "kind": kind, "up": ["CR-1"]}
    if body is not None:
        r["body"] = body
    return r


def _diff_list(pair, spec):
    old_list, new_list = pair
    key, rid_fn, kind, body_of = spec
    out, old = [], {e[key]: e for e in old_list}
    for e in new_list:
        if e[key] not in old:
            out.append(record(rid_fn(e[key]), ("add", kind), body_of(e)))
        elif old[e[key]] != e:
            out.append(record(rid_fn(e[key]), ("revise", kind), body_of(e)))
    for k in old:
        if k not in {e[key] for e in new_list}:
            out.append(record(rid_fn(k), ("retire", kind)))
    return out


def records_between(base, new):
    """The records that turn the files of the base cut into the files of the new cut."""
    D0, X0 = base
    D1, X1 = new
    out = []
    out += _diff_list((X0["functions"], X1["functions"]), ("id", lambda i: i, "function", lambda e: {k: v for k, v in e.items() if k != "id"}))
    out += _diff_list((X0["groups"], X1["groups"]), ("id", lambda i: "GROUP." + i, "group", lambda e: {"name": e["name"]}))
    out += _diff_list((D0["level_1_clusters"], D1["level_1_clusters"]), ("cluster_id", lambda i: i, "cluster", dict))
    out += _diff_list((X0["direct_flows"], X1["direct_flows"]), ("flow", lambda i: "DIRECT." + i, "direct_flow", lambda e: {"from": e["from"], "to": e["to"]}))
    for k, v in D1.items():
        if k not in ("_schema", "level_1_clusters") and D0.get(k) != v:
            out.append(record("PLANE." + k, ("revise" if k in D0 else "add", "plane_field"), {"value": v}))
    return out


class FoldPath(Contract):
    """One well-formed change folds. Each record kind goes through apply, the merge targets and the contract check."""

    @classmethod
    def setUpClass(cls):
        cls.MG = MG
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.before_proposal = [bare(t) for t in cls.proposal if not t["_new"]]

    def variant(self, edit_spec, edit_flows):
        spec, flows = copy.deepcopy(SMALL_SPEC), copy.deepcopy(SMALL_FLOWS)
        edit_spec(spec)
        edit_flows(flows)
        k = len(os.listdir(self.tmp))
        dump(self.path(f"v{k}-spec.json"), spec)
        dump(self.path(f"v{k}-flows.json"), flows)
        code, so, se = run("build", "--spec", self.path(f"v{k}-spec.json"), "--flows", self.path(f"v{k}-flows.json"),
                           "--out", self.path(f"v{k}-built"))
        self.assertIn(code, (0, 1), so + se)
        D = load(self.path(f"v{k}-built", "decomposition-plane-v1.json"))
        X = load(self.path(f"v{k}-built", "decomposition-functions-v1.json"))
        D["complexity_derivations"]["sum"]["kb_section"] = KB_SECTION_SUM
        D["complexity_derivations"]["boothroyd_dewhurst"]["kb_section"] = KB_SECTION_BOOTHROYD
        return D, X, flows

    def fold(self, records, targets, base):
        """Merge the records as merge.py does. Returns the merged files and what landed where."""
        D0, X0 = base
        files = {PLANE_NAME: copy.deepcopy(D0), FUNCS_NAME: copy.deepcopy(X0)}
        errors, changed, landed, unread = [], [], {}, []
        for r in records:
            hits = self.MG.targets_for(targets, files, r["id"])
            if not hits and r.get("kind") == "stage_effect":
                hits = [(self.MG.EFFECTS_TARGET, self.MG.EFFECTS)]
            if not hits:
                if r.get("body"):
                    unread.append(r["id"])
                continue
            for t, name in hits:
                landed.setdefault(r["id"], []).append("effects" if name == self.MG.EFFECTS else t["pointer"])
                if name != self.MG.EFFECTS:
                    self.MG.apply_record(files[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, n in hits if n != self.MG.EFFECTS]:
                if i not in changed:
                    changed.append(i)
        return files[PLANE_NAME], files[FUNCS_NAME], changed, landed, unread, errors

    def measure(self, cut, changed=()):
        D, X, F = cut
        cp, up = self.make_copy(D=D, X=X, F=F, change_records=list(changed))
        code, rep, so, se = self.check(cp, up)
        self.assertIsNotNone(rep, so + se)
        weights = {r["rule_id"]: max(1, len(r["evidence"])) for r in rep["rules"] if r["class"] == "stage" and r["status"] == "fail"}
        return rep, weights, {r["rule_id"] for r in rep["rules"] if r.get("not_run")}

    @staticmethod
    def gate(old, new):
        skip = old[2] | new[2]
        before = sum(w for r, w in old[1].items() if r not in skip)
        after = sum(w for r, w in new[1].items() if r not in skip)
        worse = sorted(r for r, w in new[1].items() if r not in skip and w > old[1].get(r, 0))
        return before, after, worse, sorted(new[2] - old[2])

    def run_change(self, cuts, records, targets=None):
        """apply, merge with the targets, check."""
        (D0, X0, F0), (_, _, F1) = cuts
        self.assertEqual(DM.apply(records, None), [], "apply refuses a record of the change")
        D, X, changed, landed, unread, errors = self.fold(records, targets or self.targets, (D0, X0))
        self.assertEqual((errors, unread), ([], []))
        old = self.measure((D0, X0, F0))
        after = self.measure((D, X, F1), changed)
        return D, X, after[0], self.gate(old, after), (changed, landed)

    def assert_folds(self, cuts, records, targets=None):
        _, new = cuts
        D, X, rep, (before, after, worse, blocked), facts = self.run_change(cuts, records, targets)
        self.assertEqual((D, X), (new[0], new[1]), "the merged files are not the files of the new cut")
        self.assertEqual(rep["counts"]["record_failures"], 0, [r for r in rep["rules"] if r["class"] == "record" and r["status"] == "fail"])
        self.assertEqual((before, after, worse, blocked), (0, 0, [], []))
        return rep, facts

    def base(self):
        return self.D, self.X, self.F

    def test_the_proposal_keeps_the_stage_entries_in_order(self):
        with open(STAGES_FILE) as f:
            existing = json.load(f)["merge_targets"]["decomposition"]
        self.assertEqual([t for t in self.targets if t in existing], existing)
        self.assertEqual(self.before_proposal, [t for t in self.targets if t in self.before_proposal])

    def test_each_example_passes_apply_and_lands_in_its_place(self):
        examples = [t["_example"] for t in self.proposal]
        self.assertEqual(DM.apply(examples, None), [])
        D, X, changed, landed, unread, errors = self.fold(examples, self.targets, (self.D, self.X))
        self.assertEqual((errors, unread), ([], []))
        self.assertEqual(landed, {"C1.3": ["/functions"], "GROUP.C6": ["/groups"], "C1": ["/level_1_clusters"],
                                  "DIRECT.DE.09": ["/direct_flows"], "PLANE.complexity_measures": [""],
                                  "CR1-plane-measures": ["effects"]})
        self.assertEqual(X["functions"][-1]["id"], "C1.3")
        self.assertEqual(X["groups"][-1], {"name": "Audit the sales", "id": "C6"})
        self.assertEqual(X["direct_flows"][-1], {"from": "C1.3", "to": "C2.1", "flow": "DE.09"})
        self.assertEqual(D["complexity_measures"]["N1"], 8)
        self.assertEqual(changed, ["C1.3", "GROUP.C6", "C6", "C1", "DIRECT.DE.09", "DE.09", "PLANE.complexity_measures",
                                   "complexity_measures", "CR1-plane-measures"])

    def test_the_stage_list_holds_the_proposed_targets(self):
        with open(STAGES_FILE) as f:
            live = json.load(f)["merge_targets"]["decomposition"]
        self.assertEqual(live, self.targets)

    def test_a_function_is_revised_alone_with_the_live_targets_and_the_proposed_ones(self):
        edit = lambda spec: next(f for f in spec["functions"] if f["id"] == "C1.1").update(use_cases=["1", "7"])
        new = self.variant(edit, lambda flows: None)
        records = records_between((self.D, self.X), (new[0], new[1]))
        self.assertEqual([(r["id"], r["action"]) for r in records], [("C1.1", "revise")])
        for targets in (self.targets, self.before_proposal):
            with self.subTest(targets=len(targets)):
                self.assert_folds((self.base(), new), records, targets)

    def test_a_function_added_alone_raises_the_stage_count(self):
        new = self.variant(add_stock_audit, add_stock_audit_flow)
        fn = [r for r in records_between((self.D, self.X), (new[0], new[1])) if r["id"] == "C1.3"]
        self.assertEqual([r["action"] for r in fn], ["add"])
        _, _, rep, (before, after, worse, blocked), _ = self.run_change((self.base(), new), fn)
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertGreater(after, before)
        self.assertTrue({"DEC.P4", "DEC.R28"} <= set(worse) | set(blocked), (worse, blocked))

    def test_a_function_added_with_its_cluster_and_measures_folds(self):
        new = self.variant(add_stock_audit, add_stock_audit_flow)
        records = records_between((self.D, self.X), (new[0], new[1]))
        self.assertEqual([r["id"] for r in records], ["C1.3", "C1", "PLANE.complexity_measures",
                                                      "PLANE.complexity_derivations", "PLANE.delta_above_essential"])
        rep, (changed, landed) = self.assert_folds((self.base(), new), records)
        self.assertEqual(landed["PLANE.delta_above_essential"], [""])
        self.assertIn("complexity_measures", changed)
        self.assertEqual(rep["change_records"], changed)

    def test_with_the_live_targets_the_measures_land_in_the_effects_file_and_stay_stale(self):
        new = self.variant(add_stock_audit, add_stock_audit_flow)
        records = [r for r in records_between((self.D, self.X), (new[0], new[1])) if not r["id"].startswith("PLANE.")]
        records.append(record("CR1-plane-measures", ("add", "plane_measures"), {"N1": 8, "N3": 5, "C_sum": 21}))
        D, _, _, (before, after, worse, _), (_, landed) = self.run_change((self.base(), new), records, self.before_proposal)
        self.assertEqual(landed["CR1-plane-measures"], ["effects"])
        self.assertEqual(D["complexity_measures"]["N1"], 7)
        self.assertGreater(after, before)
        self.assertIn("DEC.R28", worse)

    def test_a_function_whose_flow_crosses_clusters_needs_every_cluster_revised(self):
        new = self.variant(add_answer, add_answer_flow)
        records = records_between((self.D, self.X), (new[0], new[1]))
        clusters = [r["id"] for r in records if r["kind"] == "cluster"]
        self.assertEqual(clusters, ["C1", "C2", "C3", "C4", "C5"], "one more interface moves the external score of every cluster")
        self.assert_folds((self.base(), new), records)
        own_only = [r for r in records if r["kind"] != "cluster" or r["id"] == "C4"]
        _, _, rep, (before, after, _, _), _ = self.run_change((self.base(), new), own_only)
        self.assertEqual(rep["counts"]["record_failures"], 0)
        self.assertGreater(after, before)
        rule = {r["rule_id"]: r for r in rep["rules"]}["DEC.R33.baseline"]
        self.assertEqual(rule["evidence"], ["C1", "C2", "C3", "C5"])

    def test_a_new_cluster_needs_its_group_record(self):
        new = self.variant(add_audit_cluster, add_audit_flow)
        records = records_between((self.D, self.X), (new[0], new[1]))
        self.assertEqual([r["id"] for r in records if r["kind"] in ("group", "cluster") and r["action"] == "add"], ["GROUP.C6", "C6"])
        self.assert_folds((self.base(), new), records)
        without = [r for r in records if r["kind"] != "group"]
        _, _, _, (before, after, worse, _), _ = self.run_change((self.base(), new), without)
        self.assertGreater(after, before)
        self.assertIn("DEC.P4", worse)

    def test_a_direct_flow_needs_its_direct_flow_record(self):
        new = self.variant(add_direct_function, add_direct_flow)
        records = records_between((self.D, self.X), (new[0], new[1]))
        self.assertIn("DIRECT.DE.12", [r["id"] for r in records])
        self.assert_folds((self.base(), new), records)
        without = [r for r in records if r["kind"] != "direct_flow"]
        _, _, _, (before, after, _, _), _ = self.run_change((self.base(), new), without)
        self.assertGreater(after, before)

    def test_a_function_is_retired_with_its_cluster_and_measures(self):
        grown = self.variant(add_stock_audit, add_stock_audit_flow)
        records = records_between((grown[0], grown[1]), (self.D, self.X))
        self.assertEqual([(r["id"], r["action"]) for r in records][:2], [("C1.3", "retire"), ("C1", "revise")])
        self.assert_folds((grown, self.base()), records)

    def test_effect_records_land_in_the_effects_file_and_change_nothing(self):
        records = [record("EFF.decomposition.CR-1", ("add", "stage_effect"), {"effect": "No decomposition changes."}),
                   record("CR1-plane-measures", ("add", "plane_measures"), {"N1": 7})]
        for targets in (self.targets, self.before_proposal):
            D, X, rep, (before, after, _, _), (_, landed) = self.run_change((self.base(), self.base()), records, targets)
            self.assertEqual(landed, {"EFF.decomposition.CR-1": ["effects"], "CR1-plane-measures": ["effects"]})
            self.assertEqual((D, X), (self.D, self.X))
            self.assertEqual((rep["counts"], before, after), ({"record_failures": 0, "stage_failures": 0}, 0, 0))

    def test_a_record_of_the_older_targets_that_no_rule_can_pass_is_refused_by_apply_first(self):
        ten = [f"C1.{i} Step {i}" for i in range(1, 11)]
        bad = record("C1", ("revise", "cluster"), {**self.D["level_1_clusters"][0], "entities": ten, "needs_subdivision": True})
        self.assertTrue(DM.apply([bad], None))


def add_stock_audit(spec):
    spec["functions"].append({"id": "C1.3", "name": "Audit the stock check", "use_cases": ["1"], "flows": ["DE.09"]})


def add_stock_audit_flow(flows):
    flows["entries"].append(flow("DE.09", ("P.1", "P.2"), (["stock-check"], ["stock-audit"], "check", "1")))


def add_answer(spec):
    spec["functions"].append({"id": "C4.2", "name": "Reply to the buyer", "use_cases": ["4"], "flows": ["DE.10"]})


def add_answer_flow(flows):
    flows["entries"].append(flow("DE.10", ("P.7", "EXT.01"), (["order"], [], "answer", "4")))


def add_audit_cluster(spec):
    spec["groups"].append({"id": "C6", "name": "Audit the sales"})
    spec["functions"].append({"id": "C6.1", "name": "Audit the totals", "use_cases": ["6"], "flows": ["DE.11"]})


def add_audit_flow(flows):
    flows["entries"].append(flow("DE.11", ("P.10", "P.11"), (["report"], ["audit"], "report", "6")))


def add_direct_function(spec):
    spec["functions"].append({"id": "C2.3", "name": "Label the parcel", "use_cases": ["2"], "flows": ["DE.12"]})
    spec["direct_flows"].append({"flow": "DE.12", "from": "C1.2", "to": "C2.3"})


def add_direct_flow(flows):
    flows["entries"].append(flow("DE.12", ("P.1", "P.3"), ([], [], "label", "2")))


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class DrawTests(Contract):
    def draw(self, cp, name="decomposition-20261115T120000Z.openflow.json"):
        out = self.path(name)
        code, so, se = run("draw", "--copy", cp, "--out", out)
        return code, (load(out) if os.path.exists(out) else None), so, se

    def test_draw_writes_one_page_that_carries_the_hash_of_the_copy(self):
        cp, _ = self.make_copy()
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 0, so + se)
        self.assertEqual(doc["source_sha256"], SC.copy_sha256(cp))
        self.assertEqual(len(doc["pages"]), 1)
        self.assertEqual(doc["pages"][0]["name"], "Decomposition")

    def test_the_page_has_a_frame_per_cluster_a_node_per_function_and_a_connector_per_direct_flow(self):
        cp, _ = self.make_copy()
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 0, so + se)
        page = doc["pages"][0]
        roots = [n for n in page["nodes"] if n["parentId"] is None]
        self.assertEqual(len(roots), 1, "the converter wraps the page in one root frame")
        inside = [n for n in page["nodes"] if n["parentId"] is not None]
        self.assertEqual(len(inside), len(self.D["level_1_clusters"]) + len(self.X["functions"]))
        label = {n["id"]: n["content"]["label"] for n in page["nodes"]}
        frames = [n for n in inside if n["parentId"] == roots[0]["id"]]
        self.assertEqual(sorted(n["content"]["label"] for n in frames),
                         sorted(f"{c['cluster_id']} {c['name']}" for c in self.D["level_1_clusters"]))
        for f in self.X["functions"]:
            node = next(n for n in inside if n["content"]["label"] == f"{f['id']} {f['name']}")
            self.assertTrue(label[node["parentId"]].startswith(f["group"] + " "), (f["id"], label[node["parentId"]]))
        conns = page["connectors"]
        self.assertEqual(len(conns), len(self.X["direct_flows"]))
        self.assertEqual(sorted(c["labels"][0]["text"] for c in conns), sorted(d["flow"] for d in self.X["direct_flows"]))
        self.assertEqual(len({c["id"] for c in conns}), len(conns))
        for c in conns:
            ends = (label[c["source"]["nodeId"]].split(" ")[0], label[c["target"]["nodeId"]].split(" ")[0])
            self.assertIn(ends, {(d["from"], d["to"]) for d in self.X["direct_flows"]})

    def test_a_function_in_no_cluster_is_bad_input(self):
        X = copy.deepcopy(self.X)
        X["functions"][0]["group"] = "C9"
        cp, _ = self.make_copy(X=X)
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)
        self.assertIn("C1.1", se)
        self.assertIn("C9", se)

    def test_a_direct_flow_with_an_unknown_end_is_bad_input(self):
        X = copy.deepcopy(self.X)
        X["direct_flows"][0]["to"] = "C9.9"
        cp, _ = self.make_copy(X=X)
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)
        self.assertIn("C9.9", se)

    def test_draw_never_overwrites_a_drawing(self):
        cp, _ = self.make_copy()
        self.assertEqual(self.draw(cp)[0], 0)
        out = self.path("decomposition-20261115T120000Z.openflow.json")
        before = read(out)
        code, so, se = run("draw", "--copy", cp, "--out", out)
        self.assertEqual(code, 2)
        self.assertEqual(read(out), before)

    def test_draw_needs_both_data_files_of_the_copy(self):
        cp, _ = self.make_copy()
        os.remove(os.path.join(cp, FUNCS_NAME))
        code, doc, so, se = self.draw(cp)
        self.assertEqual(code, 2)
        self.assertIsNone(doc)


if __name__ == "__main__":
    unittest.main()
