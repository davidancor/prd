"""Fold-path and apply-to-check roundtrip tests for data_flows.py. Run: python3 test_data_flows_fold.py"""
import copy
import os
import shutil
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
CHANGE = os.path.join(os.path.dirname(SKILL), "change")
for _p in (HERE, os.path.join(CHANGE, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import data_flows as DF  # noqa: E402
import merge as MG  # noqa: E402
import stage_contract as SC  # noqa: E402
import test_data_flows_contract as CT  # noqa: E402
from test_data_flows_g1 import (  # noqa: E402
    CANON_PATH,
    ENV_NAME,
    FLOWS_NAME,
    KEY,
    MUTATIONS,
    clean_doc,
    clean_env,
    decision,
    dump,
    fc_of,
    load,
)

TARGETS_FILE = os.path.join(HERE, "fixtures", "data-flows-merge-targets.json")
STAGES_FILE = os.path.join(CHANGE, "stages.json")
ENV_SEED = {"_schema": "data_flows.runtime-envelope.v1", "payload": {"flow_classifications": {}}}
TIMESTAMP_FLOW_BODY = {
    "name": "Web sign-in", "description": "A Business Owner signs in on the web.", "source": "EXT.01", "sink": "P.1",
    "payload_shape": {"name": "WebSignIn", "fields": [{"name": "user_id", "type": "ref<users>", "optional": False},
                                                      {"name": "session_expires_at", "type": "timestamp", "optional": False}]},
    "criticality": "critical", "encryption_at_rest_required": True, "encryption_in_transit_required": True,
    "pii_class": "sensitive", "flow_classification": "user_facing_sync",
    "data_element_assignment": {"store": "Postgres", "writer": "P.1", "reader": "P.1"},
    "notes": {"use_cases": [2], "store": "Postgres", "flow_class": "user_facing_sync", "reads": ["users"], "writes": ["sessions"]},
    "design_calls": ["CR-2.a"],
}


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def stage_count(doc):
    """Stage failures as the gate counts them: a rule that was not run is left out."""
    return sum(max(1, len(r["evidence"])) for r in doc["rules"] if r["class"] == "stage" and r["status"] == "fail" and not r.get("not_run"))


def not_run_ids(doc):
    return {r["rule_id"] for r in doc["rules"] if r.get("not_run")}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind goes from apply through the merge targets to the check, and no rule refuses it."""

    @classmethod
    def setUpClass(cls):
        cls.MG = MG
        cls.tmp = tempfile.mkdtemp()
        cls.project = CT.Project(cls.tmp)
        doc = copy.deepcopy(cls.project.doc)
        doc["_output_path"] = CANON_PATH
        doc["_upstream_refs"] = {"scope_tree": "system-design/scope_tree.json", "context_diagram": "system-design/context_diagram.json"}
        cls.doc = doc
        env = clean_env()
        fc_of(env)[KEY.format("ledger")] = decision("DF.STANDARD.GENERAL", rule="standard_default")
        cls.env = env
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.live = load(STAGES_FILE)["merge_targets"]["data-flows"]
        cls.example = {t["_example"]["id"]: t["_example"] for t in cls.proposal}
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def merged(self, records, targets=None, **opts):
        """The fixture files after the records, the IDs that changed, where each record landed, and the merge errors."""
        env = opts.get("env", "fixture")
        doc = opts.get("doc")
        targets = self.targets if targets is None else targets
        docs = {FLOWS_NAME: copy.deepcopy(self.doc if doc is None else doc)}
        if env is not None:
            docs[ENV_NAME] = copy.deepcopy(self.env if env == "fixture" else env)
        errors, changed, landed = [], [], {}
        for r in records:
            for t, name in self.MG.targets_for(targets, docs, r["id"]):
                landed.setdefault(r["id"], []).append(t.get("pointer", "/records") if name != self.MG.EFFECTS else self.MG.EFFECTS)
                if name != self.MG.EFFECTS:
                    self.MG.apply_record(docs[name], name, t, r, errors)
                for i in [r["id"], self.MG.element_id(t, r["id"])]:
                    if i not in changed:
                        changed.append(i)
        return docs, changed, landed, errors

    def check(self, docs, changed):
        type(self).n += 1
        folder = os.path.join(self.tmp, f"copy-{self.n}")
        for name, d in docs.items():
            dump(os.path.join(folder, name), d)
        dump(os.path.join(folder, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "change_records": changed})
        report = SC.Report("data-flows", DF.__file__, folder)
        DF.contract_check(types.SimpleNamespace(docs=SC.copy_docs(folder), spec=self.project.spec_path, upstream={}, copy=folder), report)
        return report.doc()

    def folds(self, records, targets=None, **kw):
        """apply accepts the records, the merge lands them, and the check shows no record failure and no new stage failure."""
        self.assertEqual(DF.contract_apply(records, None), [])
        docs, changed, landed, errors = self.merged(records, targets, **kw)
        self.assertEqual(errors, [])
        before = self.check(*self.merged([], targets, **kw)[:2])
        after = self.check(docs, changed)
        self.assertEqual(stage_count(before), 0, "the fixture is not clean")
        fails = [(r["rule_id"], r["evidence"]) for r in after["rules"] if r["class"] == "record" and r["status"] == "fail"]
        self.assertEqual((after["counts"]["record_failures"], fails), (0, []))
        self.assertLessEqual(stage_count(after), stage_count(before), [r["rule_id"] for r in after["rules"] if r["status"] == "fail"])
        self.assertLessEqual(not_run_ids(after), not_run_ids(before))
        return docs, changed, landed

    def revise_of(self, rid):
        """A whole-body revise of a flow of the fixture, as the delta writes it."""
        e = next(x for x in self.doc["entries"] if x["id"] == rid)
        body = {k: v for k, v in e.items() if k != "id"}
        body["flow_classification"] = self.doc["flow_classifications"][rid]
        body["data_element_assignment"] = self.doc["data_element_assignments"][rid]
        body["description"] = "The owner sets goals for the period, revised."
        return {"id": rid, "action": "revise", "kind": "data_flow", "up": ["CR-1"], "body": body}

    def test_the_example_of_every_target_passes_apply(self):
        self.assertEqual(DF.contract_apply(list(self.example.values()), None), [])

    def test_a_flow_is_added_with_the_live_targets(self):
        docs, changed, landed = self.folds([self.example["DE.06"]], self.live)
        self.assertEqual((landed["DE.06"], changed), (["/entries"], ["DE.06"]))
        entry = docs[FLOWS_NAME]["entries"][-1]
        self.assertEqual(entry["id"], "DE.06")
        self.assertIsInstance(entry["notes"], str)
        self.assertNotIn("flow_classification", entry)
        self.assertEqual(docs[FLOWS_NAME]["flow_classifications"]["DE.06"], "background_async")
        self.assertEqual(docs[FLOWS_NAME]["data_element_assignments"]["DE.06"]["reader"], "EXT.02")

    def test_a_flow_is_revised_with_the_live_targets(self):
        docs, changed, _ = self.folds([self.revise_of("DE.01")], self.live)
        self.assertEqual(next(e for e in docs[FLOWS_NAME]["entries"] if e["id"] == "DE.01")["description"],
                         "The owner sets goals for the period, revised.")
        self.assertEqual(changed, ["DE.01"])

    def test_a_flow_is_retired_with_the_live_targets(self):
        docs, _, _ = self.folds([{"id": "DE.05", "action": "retire", "kind": "data_flow", "up": ["CR-1"]}], self.live)
        self.assertNotIn("DE.05", [e["id"] for e in docs[FLOWS_NAME]["entries"]])
        self.assertNotIn("DE.05", docs[FLOWS_NAME]["flow_classifications"])
        self.assertNotIn("DE.05", docs[FLOWS_NAME]["data_element_assignments"])

    def test_an_external_is_added_and_revised_with_the_live_targets(self):
        docs, _, landed = self.folds([self.example["EXT.03"],
                                      {"id": "EXT.02", "action": "revise", "kind": "external", "up": ["CR-1"], "body": {"name": "Mail system, v2"}}], self.live)
        self.assertEqual(landed["EXT.03"], ["/externals"])
        self.assertEqual((docs[FLOWS_NAME]["externals"]["EXT.03"], docs[FLOWS_NAME]["externals"]["EXT.02"]), ("Billing system", "Mail system, v2"))

    def test_a_decision_is_added_with_the_proposed_target(self):
        docs, changed, landed = self.folds([self.example["CLS.data_flows[receipts].classification"]])
        key = KEY.format("receipts")
        self.assertEqual(landed["CLS." + key], ["/payload/flow_classifications"])
        self.assertEqual(changed, ["CLS." + key, key])
        self.assertEqual(fc_of(docs[ENV_NAME])[key]["value"], "DF.STANDARD.GENERAL")

    def test_a_decision_is_revised_and_a_decision_is_retired_with_the_proposed_target(self):
        revise = {"id": "CLS." + KEY.format("goals"), "action": "revise", "kind": "classification", "up": ["CR-1"],
                  "body": {"decision": decision("DF.STANDARD.DISTRIBUTED", 0.92, rule="standard_high_scale")}}
        retire = {"id": "CLS." + KEY.format("ledger"), "action": "retire", "kind": "classification", "up": ["CR-1"]}
        docs, _, _ = self.folds([revise, retire])
        fc = fc_of(docs[ENV_NAME])
        self.assertEqual((fc[KEY.format("goals")]["value"], KEY.format("ledger") in fc), ("DF.STANDARD.DISTRIBUTED", False))

    def test_the_last_decision_of_a_class_cannot_be_retired_because_its_rule_stops_running(self):
        retire = {"id": "CLS." + KEY.format("blog_post"), "action": "retire", "kind": "classification", "up": ["CR-1"]}
        docs, changed, _, errors = self.merged([retire])
        self.assertEqual(errors, [])
        before, after = self.check(*self.merged([])[:2]), self.check(docs, changed)
        self.assertEqual(not_run_ids(after) - not_run_ids(before), {"DF.R28.baseline"})

    def test_a_payment_decision_needs_the_system_payment_decision_in_the_same_change(self):
        def without_payment(e):
            for t in ("system_payment_flow", "invoices"):
                fc_of(e).pop(KEY.format(t))
        env = clean_env()
        without_payment(env)
        new = {"id": "CLS." + KEY.format("billing"), "action": "add", "kind": "classification", "up": ["CR-1"],
               "body": {"decision": decision("DF.PAY.PCI_SCOPE", 0.97, rule="payment_pci")}}
        system = {"id": "CLS." + KEY.format("system_payment_flow"), "action": "add", "kind": "classification", "up": ["CR-1"],
                  "body": {"decision": decision("DF.PAY.PCI_SCOPE", 0.97, rule="payment_pci")}}
        before = self.check(*self.merged([], env=env)[:2])
        alone = self.check(*self.merged([new], env=env)[:2])
        both = self.check(*self.merged([new, system], env=env)[:2])
        self.assertGreater(stage_count(alone), stage_count(before))
        self.assertLessEqual(stage_count(both), stage_count(before))
        self.assertEqual(both["counts"]["record_failures"], 0)

    def test_a_stage_effect_lands_in_the_effects_file_with_the_proposed_target_and_with_the_live_ones(self):
        rid = "EFF.data-flows.CR-1"
        docs = {FLOWS_NAME: copy.deepcopy(self.doc)}
        self.assertEqual([name for _, name in self.MG.targets_for(self.live, docs, rid)], [self.MG.EFFECTS])
        self.assertEqual([name for _, name in self.MG.targets_for(self.targets, docs, rid)], [self.MG.EFFECTS])
        self.folds([self.example[rid]])

    def test_a_decision_matches_no_target_while_the_copy_holds_no_envelope_file(self):
        rid = "CLS." + KEY.format("receipts")
        self.assertEqual(self.MG.targets_for(self.targets, {FLOWS_NAME: self.doc}, rid), [])
        self.assertEqual(self.MG.targets_for(self.targets, {FLOWS_NAME: self.doc, ENV_NAME: ENV_SEED}, rid)[0][1], ENV_NAME)

    def test_an_envelope_file_without_the_map_is_a_merge_error_and_an_empty_map_is_enough(self):
        rec = self.example["CLS.data_flows[receipts].classification"]
        _, _, _, errors = self.merged([rec], env={"_schema": ENV_SEED["_schema"], "payload": {}})
        self.assertEqual(len(errors), 1)
        self.assertIn("which the file lacks", errors[0])
        docs, changed, _, errors = self.merged([rec], env=copy.deepcopy(ENV_SEED))
        self.assertEqual(errors, [])
        self.assertEqual(sorted(fc_of(docs[ENV_NAME])), [KEY.format("receipts")])
        self.assertEqual(self.check(docs, changed)["counts"]["record_failures"], 0)

    def test_a_flow_cannot_merge_into_a_file_without_the_two_root_maps_the_live_target_splits_into(self):
        _, _, _, errors = self.merged([self.example["DE.06"]], self.live, doc=clean_doc())
        self.assertEqual(len(errors), 1)
        self.assertIn("which the file lacks", errors[0])

    def test_the_stage_targets_are_kept_in_order(self):
        self.assertEqual([t for t in self.targets if t in self.live], self.live)

    def test_the_live_list_holds_the_proposed_targets(self):
        self.assertEqual(self.live, self.targets)

    def test_apply_refuses_a_flow_that_breaks_a_record_rule_of_the_check(self):
        def broken(**more):
            body = copy.deepcopy(self.example["DE.06"]["body"])
            body.update(more)
            return [{**self.example["DE.06"], "body": body}]
        for rule, more in (("DF.R10", {"name": ""}), ("DF.R11", {"description": "First.\nSecond."}),
                           ("DF.R16", {"payload_shape": {"name": "Reminder", "fields": [{"name": "at", "type": "timestamp"}]}})):
            with self.subTest(rule):
                got = DF.contract_apply(broken(**more), None)
                self.assertEqual(len(got), 1, got)
                self.assertIn(rule, got[0])
                self.assertIn("DE.06", got[0])

    def test_apply_and_the_check_agree_on_every_rule_that_reads_one_flow(self):
        for rid in ("DF.R10", "DF.R11", "DF.R12", "DF.R15", "DF.R16", "DF.R17", "DF.R18", "DF.R19", "DF.R20"):
            with self.subTest(rid):
                doc = clean_doc()
                MUTATIONS[rid][0](doc)
                body = {k: v for k, v in doc["entries"][0].items() if k != "id"}
                refused = bool(DF.contract_apply([{"id": "DE.01", "action": "add", "up": ["CR-1"], "body": body}], None))
                self.assertTrue(refused)

    def test_a_flow_with_a_timestamp_field_is_refused_for_its_field_type(self):
        got = DF.contract_apply([{"id": "DE.169", "action": "add", "kind": "data_flow", "up": ["CR-2"], "body": TIMESTAMP_FLOW_BODY}], None)
        self.assertEqual(len(got), 1, got)
        self.assertIn("DF.R16", got[0])
        body = copy.deepcopy(TIMESTAMP_FLOW_BODY)
        body["payload_shape"]["fields"][1]["type"] = "string"
        self.assertEqual(DF.contract_apply([{"id": "DE.169", "action": "add", "kind": "data_flow", "up": ["CR-2"], "body": body}], None), [])

    def test_a_payload_name_with_two_shapes_passes_apply_and_is_a_record_failure_of_the_check(self):
        body = copy.deepcopy(self.example["DE.06"]["body"])
        body["payload_shape"] = {"name": "Goals", "fields": [{"name": "other", "type": "string", "optional": False}]}
        rec = {**self.example["DE.06"], "body": body}
        self.assertEqual(DF.contract_apply([rec], None), [])
        docs, changed, _, _ = self.merged([rec], self.live)
        self.assertIn("DE.06", {e for r in self.check(docs, changed)["rules"] if r["rule_id"] == "DF.R14" for e in r["evidence"]})

    def test_apply_accepts_a_decision_and_refuses_one_that_a_decision_rule_refuses(self):
        def rec(**more):
            d = {**decision("DF.STANDARD.GENERAL"), **more}
            return [{"id": "CLS." + KEY.format("receipts"), "action": "add", "kind": "classification", "up": ["CR-1"], "body": {"decision": d}}]
        self.assertEqual(DF.contract_apply(rec(), None), [])
        for rule, more in (("DF.R29", {"value": "DF.STANDARD.WEIRD"}),
                           ("DF.R30", {"value": "background_async"}), ("DF.R32", {"confidence": 0.5})):
            with self.subTest(rule):
                got = DF.contract_apply(rec(**more), None)
                self.assertTrue(any(rule in g for g in got), got)
        gone = {k: v for k, v in rec()[0]["body"]["decision"].items() if k != "grounding"}
        self.assertTrue(any("DF.R39" in g for g in DF.contract_apply([{**rec()[0], "body": {"decision": gone}}], None)))
        self.assertTrue(DF.contract_apply([{**rec()[0], "body": {}}], None))

    def test_apply_refuses_a_decision_with_an_entity_id_the_engine_does_not_allow(self):
        got = DF.contract_apply([{"id": "CLS." + KEY.format("Goals Table"), "action": "add", "up": ["CR-1"],
                                  "body": {"decision": decision("DF.STANDARD.GENERAL")}}], None)
        self.assertTrue(any("DF.R35" in g for g in got), got)

    def test_apply_takes_a_retire_of_a_decision_with_no_body(self):
        self.assertEqual(DF.contract_apply([{"id": "CLS." + KEY.format("goals"), "action": "retire", "up": ["CR-1"]}], None), [])

    def test_a_bad_decision_that_got_past_apply_is_a_record_failure_of_the_open_change(self):
        rec = {"id": "CLS." + KEY.format("receipts"), "action": "add", "up": ["CR-1"], "body": {"decision": decision("DF.STANDARD.WEIRD")}}
        docs, changed, _, errors = self.merged([rec])
        self.assertEqual(errors, [])
        self.assertEqual({r["rule_id"]: r["evidence"] for r in self.check(docs, changed)["rules"] if r["class"] == "record" and r["status"] == "fail"},
                         {"DF.R29": [KEY.format("receipts")]})


if __name__ == "__main__":
    unittest.main()
