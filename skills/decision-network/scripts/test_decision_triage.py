"""Tests for decision_triage.py. Run: /usr/local/bin/python3 test_decision_triage.py

The fixture is four triage rows, one in each quadrant, and a decision network copy of four decisions. Every rule passes on it.
Each rule has one mutation that breaks the fixture in the one way the rule forbids. The tests read no file outside this repository.
"""
import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "decision_triage.py")
REPORT_SCHEMA = os.path.join(SKILLS, "change", "references", "stage-report.schema.json")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
import decision_triage as T  # noqa: E402
import stage_contract as SC  # noqa: E402

ROW_FILE, NET_FILE = "decision-triage-20261115T000000Z.json", "decision-network-20261115T000000Z.json"
QS = T.QUADRANTS


def good_rows():
    return [{"id": f"DEC-00{i + 1}", "decision_id": f"DN.0{i + 1}", "impact_score": 0.9 - i * 0.2, "sensitivity_score": 0.9 - i * 0.2,
             "quadrant": QS[i], "decide_order": i + 1} for i in range(4)]


def good_docs():
    return {ROW_FILE: {"schema": "x", "rows": good_rows()}}


def good_net():
    return {NET_FILE: {"decisions": [{"id": f"DN.0{i + 1}"} for i in range(4)]}}


def evaluate(docs, net=None, changed=()):
    tmp = tempfile.mkdtemp()
    rep = SC.Report(T.STAGE, T.__file__, tmp)
    rep.changed = list(changed)
    nettmp = tempfile.mkdtemp()
    for name, doc in (net or good_net()).items():
        with open(os.path.join(nettmp, name), "w") as f:
            json.dump(doc, f)
    T.contract_check(argparse.Namespace(docs=docs, upstream={"decision-network": nettmp}, copy=tmp), rep)
    shutil.rmtree(nettmp)
    return rep


def status(rep):
    by = {r["rule_id"]: r for r in rep.rules}
    out = {}
    for rid, r in by.items():
        if rid.endswith(".baseline"):
            continue
        e = by.get(rid + ".baseline") or r
        out[rid] = "notrun" if e.get("not_run") else "fail" if (e["status"] == "fail" or r["status"] == "fail") else "pass"
    return out


def rows(d):
    return d[ROW_FILE]["rows"]


def swap_q4_first(d):
    rows(d).insert(0, rows(d).pop())


MUTATIONS = {
    "TRI.R01": lambda d: rows(d)[0].pop("decision_id"),
    "TRI.R02": lambda d: rows(d)[0].update(impact_score=1.5),
    "TRI.R03": lambda d: rows(d)[0].update(sensitivity_score=-0.1),
    "TRI.R04": lambda d: rows(d)[0].update(quadrant="technical_resolution"),
    "TRI.R05": swap_q4_first,
    "TRI.R06": lambda d: rows(d)[0].update(decide_order=9),
    "TRI.A1": lambda d: rows(d).pop(),
}


class Rules(unittest.TestCase):
    def test_every_rule_passes_on_the_clean_fixture(self):
        rep = evaluate(good_docs())
        self.assertEqual([(r["rule_id"], r["evidence"]) for r in rep.rules if r["status"] == "fail"], [])
        self.assertEqual(sorted(status(rep)), ["TRI.A1", "TRI.R01", "TRI.R02", "TRI.R03", "TRI.R04", "TRI.R05", "TRI.R06"])

    def test_each_mutation_breaks_its_rule(self):
        for rid, mut in MUTATIONS.items():
            d = good_docs()
            mut(d)
            self.assertEqual(status(evaluate(d))[rid], "fail", rid)

    def test_a_second_row_for_the_same_decision_fails_the_first_rule(self):
        d = good_docs()
        rows(d)[1]["decision_id"] = "DN.01"
        by = {r["rule_id"]: r for r in evaluate(d).rules}
        self.assertEqual(by["TRI.R01.baseline"]["evidence"], ["DEC-002"])

    def test_the_missing_decision_is_named(self):
        d = good_docs()
        rows(d).pop()
        by = {r["rule_id"]: r for r in evaluate(d).rules}
        self.assertEqual(by["TRI.A1"]["evidence"], ["DN.04"])

    def test_a_row_of_the_open_change_fails_the_record_entry(self):
        d = good_docs()
        rows(d)[1]["impact_score"] = 7
        by = {r["rule_id"]: r for r in evaluate(d, changed=["DEC-002"]).rules}
        self.assertEqual((by["TRI.R02"]["status"], by["TRI.R02"]["evidence"], by["TRI.R02.baseline"]["status"]), ("fail", ["DEC-002"], "pass"))

    def test_absent_rows_are_not_run_and_never_pass(self):
        for d in ({ROW_FILE: {"schema": "x"}}, {ROW_FILE: {"schema": "x", "rows": []}}):
            st = status(evaluate(d))
            self.assertEqual({k: st[k] for k in ("TRI.R01", "TRI.R02", "TRI.R03", "TRI.R04", "TRI.R05", "TRI.R06")}, {k: "notrun" for k in (
                "TRI.R01", "TRI.R02", "TRI.R03", "TRI.R04", "TRI.R05", "TRI.R06")})
            self.assertEqual(st["TRI.A1"], "fail")

    def test_the_order_rule_is_not_run_when_a_quadrant_is_missing(self):
        d = good_docs()
        del rows(d)[2]["quadrant"]
        st = status(evaluate(d))
        self.assertEqual((st["TRI.R05"], st["TRI.R04"]), ("notrun", "fail"))

    def test_rows_in_one_quadrant_may_share_a_place_but_a_later_quadrant_may_not_come_first(self):
        d = good_docs()
        rows(d)[3]["decide_order"] = 1
        self.assertEqual(status(evaluate(d))["TRI.R06"], "fail")
        d = good_docs()
        rows(d)[1]["quadrant"] = QS[0]
        self.assertEqual(status(evaluate(d))["TRI.R06"], "pass")

    def test_a_numeric_row_fails_and_is_named_by_its_index(self):
        d = good_docs()
        rows(d).append(5)
        failed = {r["rule_id"]: r["evidence"] for r in evaluate(d).rules if r["status"] == "fail"}
        self.assertTrue(any("/rows/4" in e for e in failed.values()), failed)

    def test_a_row_whose_decision_id_is_a_list_fails_the_first_rule_and_is_named_by_its_index(self):
        d = good_docs()
        rows(d).append({"decision_id": []})
        by = {r["rule_id"]: r for r in evaluate(d, changed=["/rows/4"]).rules}
        self.assertEqual((by["TRI.R01"]["status"], by["TRI.R01"]["evidence"]), ("fail", ["/rows/4"]))

    def test_every_rule_reports_its_rule_id_as_the_guide_row(self):
        by = {r["rule_id"]: r for r in evaluate(good_docs()).rules}
        for rid in ("TRI.R01", "TRI.R02", "TRI.R03", "TRI.R04", "TRI.R05", "TRI.R06", "TRI.A1"):
            self.assertEqual(by[rid]["guide_row"], rid)


class Apply(unittest.TestCase):
    def test_a_clean_row_passes_and_a_bad_one_names_the_rule(self):
        body = {k: v for k, v in good_rows()[0].items() if k != "id"}
        rec = {"id": "DEC-001", "action": "revise", "up": ["x"], "body": body}
        self.assertEqual(T.apply([rec], None), [])
        body["impact_score"] = 2
        self.assertTrue(any(p.startswith("DEC-001: TRI.R02") for p in T.apply([rec], None)))

    def test_upsert_records_and_stage_effects(self):
        body = {k: v for k, v in good_rows()[0].items() if k != "id"}
        recs = [{"id": "TRI.DEC-001", "up": ["x"], "body": body},
                {"id": "EFF.decision-triage.CR-9", "kind": "stage_effect", "up": ["x"], "body": {"effect": "none"}}]
        self.assertEqual(T.apply(recs, None), [])
        del body["decide_order"]
        self.assertTrue(any("TRI.R06" in p for p in T.apply(recs, None)))

    def test_an_unknown_id_is_refused(self):
        self.assertTrue(any("does not match" in p for p in T.apply([{"id": "Q-1", "up": ["x"], "body": {}}], None)))


STAGES_FILE = os.path.join(SKILLS, "change", "stages.json")
TARGETS_FILE = os.path.join(HERE, "fixtures", "decision-triage-merge-targets.json")


def counts(rep):
    def total(cls):
        return sum(max(1, len(r["evidence"])) for r in rep.rules if r["class"] == cls and r["status"] == "fail")
    return {"record_failures": total("record"), "stage_failures": total("stage")}


def failing(rep, cls="record"):
    return {r["rule_id"]: r["evidence"] for r in rep.rules if r["class"] == cls and r["status"] == "fail"}


def row_body(i, **change):
    return {**{k: v for k, v in good_rows()[i].items() if k != "id"}, **change}


def new_row(**change):
    return {"decision_id": "DN.05", "impact_score": 0.1, "sensitivity_score": 0.1, "quadrant": QS[3], "decide_order": 5, **change}


def rec(rid, body, action="add"):
    return {"id": rid, "action": action, "up": ["CR-1"], "body": body}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind passes apply, lands where the rules read it with the live targets, and folds."""

    @classmethod
    def setUpClass(cls):
        import merge as MG
        cls.MG = MG
        with open(STAGES_FILE) as f:
            cls.live = json.load(f)["merge_targets"]["decision-triage"]

    def merged(self, records):
        docs, errors, changed, landed = good_docs(), [], [], {}
        for r in records:
            hits = self.MG.targets_for(self.live, docs, r["id"])
            for t, name in hits:
                landed.setdefault(r["id"], []).append(t["pointer"])
                self.MG.apply_record(docs[name], name, t, r, errors)
            for i in [r["id"]] + [self.MG.element_id(t, r["id"]) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
        return docs, changed, landed, errors

    def fold(self, records, net=None):
        docs, changed, landed, errors = self.merged(records)
        return counts(evaluate(good_docs())), evaluate(docs, net, changed), landed, errors

    def net_with_decision_5(self):
        net = good_net()
        net[NET_FILE]["decisions"].append({"id": "DN.05"})
        return net

    def test_each_kind_passes_apply_and_lands_in_rows(self):
        examples = [rec("TRI.DEC-110", new_row()), rec("DEC-001", row_body(0, impact_score=0.8), "revise"), rec("TRI.DEC-001", row_body(0, impact_score=0.7))]
        self.assertEqual(T.apply(examples, None), [])
        for r in examples:
            _, rep, landed, errors = self.fold([r], net=self.net_with_decision_5() if r["id"] == "TRI.DEC-110" else None)
            self.assertEqual((landed, errors), ({r["id"]: ["/rows"]}, []), r["id"])

    def test_the_prefixed_form_replaces_the_row_and_reports_both_ids(self):
        docs, changed, landed, errors = self.merged([rec("TRI.DEC-001", row_body(0, impact_score=0.7))])
        self.assertEqual((errors, changed, len(docs[ROW_FILE]["rows"]), docs[ROW_FILE]["rows"][0]["impact_score"]), ([], ["TRI.DEC-001", "DEC-001"], 4, 0.7))

    def test_a_stage_effect_is_not_a_row(self):
        eff = {"id": "EFF.decision-triage.CR-9", "kind": "stage_effect", "action": "add", "up": ["CR-1"], "body": {"effect": "No row changes."}}
        self.assertEqual(T.apply([eff], None), [])
        self.assertEqual(self.MG.targets_for(self.live, good_docs(), eff["id"]), [])

    def test_revised_and_replaced_rows_fold_with_no_failure_and_no_rise(self):
        for r in (rec("DEC-001", row_body(0, impact_score=0.8), "revise"), rec("TRI.DEC-001", row_body(0, impact_score=0.7))):
            before, rep, _, errors = self.fold([r])
            self.assertEqual((errors, counts(rep)), ([], {"record_failures": 0, "stage_failures": 0}), r["id"])

    def test_a_new_decision_without_a_triage_row_raises_the_stage_count_by_one(self):
        before, rep, _, _ = self.fold([], net=self.net_with_decision_5())
        self.assertEqual((before["stage_failures"], failing(rep, "stage")), (0, {"TRI.A1": ["DN.05"]}))
        self.assertEqual(counts(rep)["stage_failures"] - before["stage_failures"], 1)

    def test_a_new_decision_with_its_triage_row_folds_with_no_rise(self):
        before, rep, landed, errors = self.fold([rec("TRI.DEC-110", new_row())], net=self.net_with_decision_5())
        self.assertEqual((errors, counts(rep), landed), ([], {"record_failures": 0, "stage_failures": 0}, {"TRI.DEC-110": ["/rows"]}))
        self.assertEqual(before, {"record_failures": 0, "stage_failures": 0})

    def test_a_new_row_that_breaks_a_rule_is_a_record_failure(self):
        for change, rule in ((dict(impact_score=2), "TRI.R02"), (dict(quadrant="technical_resolution"), "TRI.R04"), (dict(decision_id="DN.01"), "TRI.R01")):
            _, rep, _, _ = self.fold([rec("TRI.DEC-110", new_row(**change))], net=self.net_with_decision_5())
            self.assertEqual(failing(rep).get(rule), ["DEC-110"], change)

    def test_a_new_row_placed_before_earlier_quadrants_fails_the_rows_it_overtakes(self):
        """The new q4 row has the smallest decide_order, so rows of q1 to q3 each precede a row that is not after them. They are old rows."""
        _, rep, _, _ = self.fold([rec("TRI.DEC-110", new_row(decide_order=0))], net=self.net_with_decision_5())
        self.assertEqual((failing(rep), failing(rep, "stage")["TRI.R06.baseline"]), ({}, ["DEC-001", "DEC-002", "DEC-003"]))

    def test_the_live_list_is_the_proposal_and_it_lands_the_row_of_the_third_entry(self):
        with open(TARGETS_FILE) as f:
            proposal = json.load(f)
        self.assertEqual([{k: v for k, v in e.items() if not k.startswith("_")} for e in proposal], self.live)
        self.assertEqual([e["_new"] for e in proposal], [False, False, False])
        example = proposal[2]["_example"]
        self.assertEqual(T.apply([example], None), [])
        docs = good_docs()
        docs[ROW_FILE]["rows"].append({"id": example["id"].replace("TRI.", "", 1), **row_body(0, decision_id="DN.09")})
        errors = []
        (t, name), = self.MG.targets_for(self.live, docs, example["id"])
        self.MG.apply_record(docs[name], name, t, example, errors)
        self.assertEqual((errors, len(docs[ROW_FILE]["rows"]), docs[ROW_FILE]["rows"][-1]["decision_id"]), ([], 5, "DN.01"))

    def test_a_row_id_with_a_letter_code_is_accepted_by_apply_and_lands_in_rows(self):
        """TRI.<CODE>.<n> takes any run of capital letters, so a three-letter code from older data and TRI.POL.1 both pass."""
        for rid in ("TRI.ABC.7", "TRI.POL.1"):
            r = rec(rid, new_row())
            self.assertEqual(T.apply([r], None), [], rid)
            self.assertEqual([t["pointer"] for t, _ in self.MG.targets_for(self.live, good_docs(), rid)], ["/rows"], rid)

    def test_a_bare_new_row_is_refused_because_the_requirements_stage_owns_dec_ids(self):
        problems = T.apply([rec("DEC-110", new_row())], None)
        self.assertTrue(any("requirements stage" in p and "TRI.DEC-110" in p for p in problems), problems)
        self.assertEqual(T.apply([rec("TRI.DEC-110", new_row())], None), [])


def run_cli(*args):
    r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def write_copy(root, docs, changed=()):
    os.makedirs(root, exist_ok=True)
    for name, doc in docs.items():
        with open(os.path.join(root, name), "w") as f:
            json.dump(doc, f)
    with open(os.path.join(root, "merge-provenance.json"), "w") as f:
        json.dump({"_schema": "prd.change-merge.v1", "stage": "decision-triage", "change_records": list(changed)}, f)
    return root


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_clean_copy_exits_0_and_the_report_matches_the_schema(self):
        import jsonschema
        cp = write_copy(os.path.join(self.tmp, "c"), good_docs())
        up = write_copy(os.path.join(self.tmp, "u"), good_net())
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"), "--upstream", f"decision-network={up}")
        self.assertEqual(code, 0, so + se)
        with open(os.path.join(self.tmp, "r.json")) as f, open(REPORT_SCHEMA) as s:
            rep = json.load(f)
            jsonschema.validate(rep, json.load(s))
        self.assertEqual((rep["counts"], rep["check_id"]), ({"record_failures": 0, "stage_failures": 0}, SC.sha256_bytes(SCRIPT)))

    def test_a_broken_copy_exits_1(self):
        d = good_docs()
        rows(d).pop()
        cp = write_copy(os.path.join(self.tmp, "c"), d)
        up = write_copy(os.path.join(self.tmp, "u"), good_net())
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"), "--upstream", f"decision-network={up}")
        self.assertEqual(code, 1, so + se)

    def test_a_check_without_the_upstream_copy_exits_2_and_writes_no_report(self):
        cp = write_copy(os.path.join(self.tmp, "c"), good_docs())
        code, so, se = run_cli("check", "--copy", cp, "--report", os.path.join(self.tmp, "r.json"))
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "r.json")))

    def test_an_older_command_and_draw_exit_2(self):
        self.assertEqual(run_cli("build")[0], 2)
        self.assertEqual(run_cli("draw", "--copy", self.tmp, "--out", os.path.join(self.tmp, "decision-triage-20261115T000000Z.openflow.json"))[0], 2)


if __name__ == "__main__":
    unittest.main()
