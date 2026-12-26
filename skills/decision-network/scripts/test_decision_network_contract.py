"""Contract tests for decision_network.py: apply, fold path, CLI, and draw."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
import decision_network as D  # noqa: E402
import dn_fixture as F  # noqa: E402
import stage_contract as SC  # noqa: E402
from test_decision_network import (  # noqa: E402
    GOOD, REPORT_SCHEMA, SCRIPT, M, doc_of, edge_to_unknown, evaluate, world,
)

STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
TARGETS_FILE = os.path.join(HERE, "fixtures", "decision-network-merge-targets.json")


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def counts(rep):
    def total(cls):
        return sum(max(1, len(r["evidence"])) for r in rep.rules if r["class"] == cls and r["status"] == "fail")
    return {"record_failures": total("record"), "stage_failures": total("stage")}


def failing(rep, cls="record"):
    return {r["rule_id"]: r["evidence"] for r in rep.rules if r["class"] == cls and r["status"] == "fail"}


def live_targets():
    with open(STAGES_FILE) as f:
        return json.load(f)["merge_targets"]["decision-network"]


def rec(rid, body, **more):
    action = more.pop("action", "add")
    return {"id": rid, "action": action, "up": ["CR-1"], "body": body, **more}


def decision_body(i, **change):
    return {**{k: v for k, v in F.decision(i).items() if k != "id"}, **change}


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


class Apply(unittest.TestCase):
    def test_a_clean_decision_record_passes_and_a_bad_one_names_the_rule(self):
        d = copy.deepcopy(M(GOOD)["decisions"][2])
        body = {k: v for k, v in d.items() if k != "id"}
        record = {"id": "DN.03", "action": "revise", "up": ["REQ-1"], "body": body}
        self.assertEqual(D.apply([record], None), [])
        del body["short_id"]
        problems = D.apply([record], None)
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


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind passes apply, lands where the rules read it with the live targets, and folds."""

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
        before, rep, landed, errors = self.fold(records)
        return landed, errors, failing(rep), counts(rep), before

    def set_for_a_new_decision(self, nodes=True, with_audit=True):
        d12 = decision_body(12, dependency_edges=["DN.13"])
        edge = rec("EDGE-12", {"from": "DN.12", "to": "DN.13", "relation": "precedes", "relation_kind": "precedes", "weight": 0.5})
        audit = [rec(f"AUD.DN.13.{k}", {a: b for a, b in F.audit_row("DN.13", k).items() if a != "row_id"}) for k in range(4)]
        node_records = [rec("P15N.DN.13", {}), rec("DSMN.DN.13", {})] if nodes else []
        return [rec("DN.13", decision_body(13)), edge, rec("DN.12", d12, action="revise")] + (audit if with_audit else []) + node_records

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
        sets = [[rec("DN.13", decision_body(13))], [rec("DN.01", decision_body(1, question="Which option now?"), action="revise")],
                [rec("EDGE-12", {"from": "DN.12", "to": "DN.13", "relation": "precedes"})],
                [rec("EDGE-11", {"from": "DN.11", "to": "DN.12", "relation": "informs", "relation_kind": "informs", "weight": 0.9}, action="revise")],
                [rec("C04", {"constraint_id": "C04", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]})],
                [rec("C01", {"constraint_id": "C01", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["a=c"]}, action="revise")],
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
        alone = [rec("DN.01", decision_body(1, question="Which option now?"), action="revise"),
                 rec("EDGE-11", {"from": "DN.11", "to": "DN.12", "relation": "informs", "relation_kind": "informs", "weight": 0.9}, action="revise"),
                 rec("C04", {"constraint_id": "C04", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]}),
                 rec("C01", {"constraint_id": "C01", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["a=c"]}, action="revise"),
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
        _, _, fails, stage, before = self.alone([edge, rec("DN.01", d1, action="revise")])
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
        for r in (rec("P15N.DN.12", {}, action="retire"), rec("P15N.DN.11", {}, action="revise")):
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
        ok = [rec("P15N.DN.13", {}), rec("DSMN.DN.13", {}), rec("P15N.DN.13", {}, action="retire"), rec("DSMN.DN.13", {"why": "new decision"})]
        self.assertEqual(D.apply(ok, None), [])
        self.assertTrue(any("add or retire" in p for p in D.apply([rec("P15N.DN.13", {}, action="revise")], None)))
        self.assertTrue(any("does not match" in p for p in D.apply([rec("P15N.13", {})], None)))

    def test_a_constraint_needs_two_digits_so_it_never_equals_a_decomposition_cluster(self):
        body = {"constraint_id": "C9", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]}
        self.assertTrue(any("does not match" in p for p in D.apply([rec("C9", body)], None)))
        self.assertEqual(D.apply([rec("C09", {**body, "constraint_id": "C09"})], None), [])
        self.assertEqual(D.apply([rec("C100", {**body, "constraint_id": "C100"})], None), [])

    def test_a_merged_copy_with_provenance_passes_the_command_line_check(self):
        w, changed, _, _ = self.merged([rec("C04", {"constraint_id": "C04", "kind": "logical", "scope": ["DN.01"], "forbidden_combination": ["x=y"]}),
                                        rec("DN.01", decision_body(1, question="Which option now?"), action="revise")])
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        cp = write_copy(os.path.join(tmp, "c"), w, changed=changed)
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(tmp, "r.json"))
        with open(os.path.join(tmp, "r.json")) as f:
            rep = json.load(f)
        self.assertEqual((code, rep["counts"], rep["change_records"]), (0, {"record_failures": 0, "stage_failures": 0}, ["C04", "DN.01"]), so + se)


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
        self.assertEqual(rep["check_id"], SC.compute_check_id(SCRIPT, D.SPEC.schema_files))
        self.assertTrue(any(p.endswith("m4-decision-network.json") for p in D.SPEC.schema_files))

    def test_mutating_m4_decision_network_rule_table_changes_check_id(self):
        clone = os.path.join(self.tmp, "dn")
        __import__("shutil").copytree(os.path.dirname(os.path.dirname(SCRIPT)), clone)
        cloned_script = os.path.join(clone, "scripts", "decision_network.py")
        cloned_schemas = tuple(os.path.join(clone, "references", os.path.basename(p)) for p in D.SPEC.schema_files)
        before = SC.compute_check_id(cloned_script, cloned_schemas)
        rule_table = os.path.join(clone, "references", "m4-decision-network.json")
        with open(rule_table, encoding="utf-8") as f:
            doc = json.load(f)
        doc["decisions"][0]["target_field"] += "_mutated"
        with open(rule_table, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        self.assertNotEqual(SC.compute_check_id(cloned_script, cloned_schemas), before)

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
        drawn = [n for n in pages[0]["nodes"] if n["kind"] != "frame"]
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
