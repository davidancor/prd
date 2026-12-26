"""Fold-path, apply-agrees-with-check, and arrow-owner tests for ffbd.py. Run: python3 test_ffbd_fold.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
CHANGE = os.path.join(os.path.dirname(SKILL), "change")
for _p in (HERE, os.path.join(CHANGE, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ffbd  # noqa: E402
import merge as MG  # noqa: E402
from test_ffbd_g1 import (  # noqa: E402
    Project,
    arrow,
    failing,
    function,
    gate,
    new_function,
)


def copy_of(value):
    return json.loads(json.dumps(value))


def counts(rules):
    """record and stage failures of a report. A rule that did not run is left out, as the gate leaves it out."""
    n = lambda cls: sum(max(1, len(r["evidence"])) for r in rules.values()
                        if r["class"] == cls and r["status"] == "fail" and not r.get("not_run"))
    return {"record_failures": n("record"), "stage_failures": n("stage")}


def rec(rid, action_kind, body=None):
    action, kind = action_kind
    r = {"id": rid, "action": action, "kind": kind, "up": ["CR-51"]}
    if body is not None:
        r["body"] = body
    return r


def arw(ends, **kw):
    a, b = ends
    return {"from": a, "to": b, "kind": kw.pop("kind", "trigger"), **kw}


def arrow_rec(rid_action, ends, **kw):
    """An arrow record. The body names the arrow by from, to and kind, and carries the record ID."""
    rid, action = rid_action
    return rec(rid, (action, "arrow"), {"id": rid, **arw(ends, **kw)})


def settle_body(**kw):
    body = {"name": "Settle the account", "type": "functional", "uncertainty": "green", "delves_to": None,
            "inputs": [{"kind": "data_flow", "ref": "DE.16"}], "outputs": [], "source_uc": "5", "source_cc": [],
            "arrows": [arw(("F.5.1", "F.5.4")), arw(("F.5.4", "F.5.2"))], "replaces_arrows": [arw(("F.5.1", "F.5.2"))]}
    body.update(kw)
    return body


def settle_companions(p):
    """What the other stages add with F.5.4: DE.16 in data-flows, C5.4 and its use case in decomposition."""
    p.flows["entries"].append({"id": "DE.16", "source": "EXT.01", "sink": "P.1"})
    p.plane["level_1_clusters"][4]["entities"].append("C5.4 Settle the account")
    p.functions["functions"].append({"id": "C5.4", "name": "Settle the account", "use_cases": ["5"]})


def element_body(p, fid_):
    return {k: v for k, v in function(p, fid_).items() if k != "id"}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind goes through apply, the live merge targets and the check, and raises no failure."""

    @classmethod
    def setUpClass(cls):
        cls.MG = MG
        with open(os.path.join(CHANGE, "stages.json")) as f:
            cls.targets = json.load(f)["merge_targets"]["ffbd"]

    @staticmethod
    def project():
        p = Project()
        p.phase = {"0a": None, "6": None, "11": None}
        return p

    def merge(self, p, records):
        """Merge the records into p.ffbd with the live targets, as merge.py does."""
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
        """apply, merge and check one change."""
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
        landed, changed, _, p = self.fold([rec("F.5.4", ("add", "function"), settle_body())], companions=settle_companions)
        self.assertEqual(landed, {"F.5.4": ["/functions"]})
        self.assertIn("F.5.4", changed)
        self.assertNotIn("arrows", function(p, "F.5.4"))
        pairs = {(a["from"], a["to"]) for a in p.ffbd["arrows"]}
        self.assertTrue({("F.5.1", "F.5.4"), ("F.5.4", "F.5.2")} <= pairs and ("F.5.1", "F.5.2") not in pairs)

    def test_a_function_revises_with_a_whole_body(self):
        def revise(p):
            body = element_body(p, "F.5.2")
            body["uncertainty"] = "yellow"
            return [rec("F.5.2", ("revise", "function"), body)]
        landed, _, _, p = self.fold(revise(self.project()))
        self.assertEqual(landed, {"F.5.2": ["/functions"]})
        self.assertEqual(function(p, "F.5.2")["uncertainty"], "yellow")

    def test_a_function_retires_with_the_arrows_that_touch_it(self):
        def start(p):
            self.merge(p, [rec("F.5.4", ("add", "function"), settle_body())])
        records = [rec("F.5.4", ("retire", "function")), arrow_rec(("ARW.F.5.1.F.5.2", "add"), ("F.5.1", "F.5.2"))]
        landed, _, _, p = self.fold(records, start=start)
        self.assertEqual(landed["F.5.4"], ["/functions"])
        self.assertEqual([f for f in p.ffbd["functions"] if f["id"] == "F.5.4"], [])
        self.assertEqual([a for a in p.ffbd["arrows"] if "F.5.4" in (a["from"], a["to"])], [])

    def gate_records(self):
        return [rec("IT.2", ("add", "logic_gate"), {"kind": "IT", "open_pos": "node IT.2", "close_pos": "node IT.2.close",
                                                    "purpose": "p", "termination": "the account is settled"}),
                arrow_rec(("ARW.F.5.1.F.5.2", "retire"), ("F.5.1", "F.5.2")),
                arrow_rec(("ARW.F.5.2.F.5.3", "retire"), ("F.5.2", "F.5.3")),
                arrow_rec(("ARW.IT.2.1", "add"), ("F.5.1", "IT.2")),
                arrow_rec(("ARW.IT.2.2", "add"), ("IT.2", "F.5.2")),
                arrow_rec(("ARW.IT.2.3", "add"), ("F.5.2", "IT.2.close")),
                arrow_rec(("ARW.IT.2.4", "add"), ("IT.2.close", "IT.2"), label="until the account is settled"),
                arrow_rec(("ARW.IT.2.5", "add"), ("IT.2.close", "F.5.3"))]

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
            return [rec("OR.1", ("revise", "logic_gate"), {**{k: v for k, v in gate(p, "OR.1").items() if k != "id"}, "purpose": "Pick a path"})]
        landed, _, _, p = self.fold(revise(self.project()))
        self.assertEqual(landed, {"OR.1": ["/logic_gates"]})
        self.assertEqual(gate(p, "OR.1")["purpose"], "Pick a path")

    def test_an_arrow_adds_and_revises_by_its_ends_and_kind(self):
        added = [arrow_rec(("ARW.OR.1.F.3.1", "add"), ("OR.1", "F.3.1"), label="skip the review")]
        landed, _, _, p = self.fold(added)
        self.assertEqual(landed, {"ARW.OR.1.F.3.1": ["/arrows"]})
        self.assertIn(("OR.1", "F.3.1"), {(a["from"], a["to"]) for a in p.ffbd["arrows"]})
        revised = [arrow_rec(("ARW.F.1.1.F.1.2", "revise"), ("F.1.1", "F.1.2"), label="priced")]
        _, _, _, p = self.fold(revised)
        self.assertEqual(arrow(p, "F.1.1", "F.1.2").get("label"), "priced")

    def test_a_data_block_adds_revises_and_retires_by_its_name(self):
        block = lambda **kw: {"name": "Price list", "feeds": ["F.1.2"], "source_actor": "Supplier", "data_flow_refs": ["DE.02"], **kw}
        landed, _, _, p = self.fold([rec("DB.2", ("add", "data_block"), block())])
        self.assertEqual(landed, {"DB.2": ["/data_blocks"]})
        self.assertEqual([b["name"] for b in p.ffbd["data_blocks"]], ["Order form", "Price list"])
        _, _, _, p = self.fold([rec("DB.1", ("revise", "data_block"), {"name": "Order form", "feeds": ["F.1.1", "F.1.2"],
                                                                       "source_actor": "Client", "data_flow_refs": ["DE.01"]})])
        self.assertEqual(p.ffbd["data_blocks"][0]["feeds"], ["F.1.1", "F.1.2"])
        _, _, _, p = self.fold([rec("DB.1", ("retire", "data_block"), {"name": "Order form", "feeds": [], "source_actor": "Client"})])
        self.assertEqual(p.ffbd["data_blocks"], [])

    def test_a_cross_cutting_row_adds_with_the_function_that_cites_it_and_revises(self):
        def records(p):
            body = element_body(p, "F.1.2")
            body["source_cc"] = ["CC.2"]
            return [rec("CC.2", ("add", "cross_cutting"), {"name": "Check the grant", "applies_to": "every run"}),
                    rec("F.1.2", ("revise", "function"), body)]
        landed, changed, _, p = self.fold(records(self.project()))
        self.assertEqual(landed["CC.2"], ["/cross_cutting_pervasive"])
        self.assertEqual([c["id"] for c in p.ffbd["cross_cutting_pervasive"]], ["CC.1", "CC.2"])
        self.assertIn("F.1.2", changed)
        _, _, _, p = self.fold([rec("CC.1", ("revise", "cross_cutting"), {"name": "Log every write and read", "applies_to": "every function"})])
        self.assertEqual(p.ffbd["cross_cutting_pervasive"][0]["name"], "Log every write and read")

    def test_a_stage_effect_matches_no_target_and_goes_to_the_effects_file(self):
        records = [rec("EFF.ffbd.CR-51", ("add", "stage_effect"), {"effect": "No function changes."})]
        self.assertEqual(ffbd.contract_apply(copy_of(records), None), [])
        _, _, effects, _ = self.fold(records)
        self.assertEqual(effects, ["EFF.ffbd.CR-51"])

    def test_every_record_id_of_a_change_matches_one_live_target(self):
        for rid, pointer in (("F.5.4", "/functions"), ("IT.2", "/logic_gates"), ("OR.17", "/logic_gates"), ("AND.9", "/logic_gates"),
                             ("CC.2", "/cross_cutting_pervasive"), ("DB.2", "/data_blocks"), ("ARW.IT.2.1", "/arrows")):
            hits = self.MG.targets_for(self.targets, {"ffbd-v1-2026-01-01.json": {}}, rid)
            self.assertEqual([t["pointer"] for t, _ in hits], [pointer], rid)

    def test_a_new_function_raises_r75_when_a_phase_11_document_exists_and_lists_no_such_function(self):
        p = Project()
        self.merge(p, [rec("F.5.4", ("add", "function"), settle_body())])
        settle_companions(p)
        self.assertEqual(failing(p.run(), "FFBD.R75")[0]["evidence"], ["F.5.4 is not in functions_flat_list"])


class ApplyAgreesWithCheck(unittest.TestCase):
    """apply refuses a record that a rule of the check would refuse, and accepts the records of every kind the targets take."""

    def refused(self, record):
        return ffbd.contract_apply([copy_of(record)], None)

    def test_a_good_record_of_each_kind_is_accepted(self):
        records = [rec("F.5.4", ("add", "function"), settle_body()), rec("OR.9", ("add", "logic_gate"), {
                       "kind": "OR", "open_pos": "o", "close_pos": "c", "purpose": "p", "guard": "g"}),
                   rec("AND.9", ("revise", "logic_gate"), {"kind": "AND", "open_pos": "o", "close_pos": "c", "purpose": "p", "guard": "g"}),
                   rec("CC.2", ("add", "cross_cutting"), {"name": "n", "applies_to": "a"}),
                   rec("DB.2", ("add", "data_block"), {"name": "n", "feeds": [], "source_actor": "s"}),
                   arrow_rec(("ARW.1", "add"), ("F.1.1", "F.1.2")), rec("F.5.4", ("retire", "function")),
                   rec("OR.9", ("retire", "logic_gate")), rec("CC.2", ("retire", "cross_cutting")),
                   rec("EFF.ffbd.CR-51", ("add", "stage_effect"), {"effect": "e"})]
        self.assertEqual(ffbd.contract_apply(records, None), [])

    def test_a_function_that_cites_no_use_case_is_refused_as_r118_refuses_it(self):
        for body in (settle_body(source_uc=""), settle_body(source_uc=" , "), {k: v for k, v in settle_body().items() if k != "source_uc"}):
            problems = self.refused(rec("F.5.4", ("add", "function"), body))
            self.assertTrue(any("FFBD.R118" in x for x in problems), problems)
        p = self.project_with(settle_body(source_uc=""))
        self.assertTrue(failing(p.run(), "FFBD.R118"))

    def test_a_function_name_that_reads_as_a_noun_phrase_is_refused_as_r114_refuses_it(self):
        problems = self.refused(rec("F.5.4", ("add", "function"), settle_body(name="The settlement module")))
        self.assertTrue(any("FFBD.R114" in x for x in problems), problems)
        self.assertTrue(failing(self.project_with(settle_body(name="The settlement module")).run(), "FFBD.R114"))

    def test_a_carried_arrow_that_the_schema_refuses_is_refused(self):
        for field, value in (("arrows", [{"from": "a"}]), ("replaces_arrows", [{"from": "F.5.1", "to": "F.5.2", "kind": "maybe"}])):
            problems = self.refused(rec("F.5.4", ("add", "function"), settle_body(**{field: value})))
            self.assertTrue(any(f"{field}/0" in x for x in problems), problems)

    def test_a_gate_without_a_guard_or_a_termination_is_refused_as_r24_and_r117_refuse_it(self):
        base = {"kind": "OR", "open_pos": "o", "close_pos": "c", "purpose": "p"}
        self.assertTrue(any("FFBD.R24" in x for x in self.refused(rec("OR.9", ("add", "logic_gate"), base))))
        it = self.refused(rec("IT.9", ("add", "logic_gate"), {**base, "kind": "IT", "guard": "g"}))
        self.assertTrue(any("FFBD.R117" in x for x in it), it)
        self.assertTrue(self.refused(rec("OR.9", ("add", "logic_gate"), {**base, "kind": "XOR", "guard": "g"})))
        self.assertTrue(self.refused(rec("OR.9", ("add", "logic_gate"), {**base, "guard": "g", "id": "OR.8"})))

    def test_an_arrow_the_schema_refuses_is_refused_and_an_arrow_or_block_retire_needs_the_fields_that_name_it(self):
        self.assertTrue(self.refused(arrow_rec(("ARW.1", "add"), ("F.1.1", "F.1.2"), kind="maybe")))
        self.assertTrue(self.refused(rec("ARW.1", ("retire", "arrow"))))
        self.assertTrue(self.refused(rec("ARW.1", ("retire", "arrow"), {"from": "F.1.1", "to": "F.1.2"})))
        self.assertTrue(self.refused(rec("DB.2", ("add", "data_block"), {"feeds": [], "source_actor": "s"})))
        self.assertTrue(self.refused(rec("DB.2", ("retire", "data_block"))))
        self.assertTrue(self.refused(rec("CC.2", ("add", "cross_cutting"), {"name": "n"})))

    def test_an_id_the_targets_do_not_take_is_refused(self):
        for rid in ("X.1", "XOR.1", "CC.R01", "CC.", "DB", "ARW"):
            self.assertTrue(self.refused(rec(rid, ("add", "function"), {"name": "n"})), rid)

    def project_with(self, body):
        p = FoldPath.project()
        FoldPath.setUpClass()
        _, _, changed, _ = FoldPath("test_every_record_id_of_a_change_matches_one_live_target").merge(
            p, [rec("F.5.4", ("add", "function"), copy_of(body))],
        )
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


if __name__ == "__main__":
    unittest.main()
