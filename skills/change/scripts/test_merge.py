"""Unit tests for merge.py: map_key, context-diagram/use-cases merge targets, and inspect_record."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import links as L  # noqa: E402
import merge as M  # noqa: E402


def load_real_targets(stage):
    with open(L.STAGES_PATH) as f:
        return json.load(f)["merge_targets"][stage]


def sample_context_doc():
    return {
        "_schema": "prd.context-model.v1",
        "system": {"name": "Parcel"},
        "externals": [{"id": "carrier", "name": "CARRIER", "kind": "system", "source": "brief.md:4"}],
        "interactions": [{"id": "IFX.carrier.1", "external": "carrier", "label": "ships parcel", "dir": "out"}],
    }


def sample_use_case_doc():
    return {
        "_schema": "prd.use-case-model.v1",
        "actors": [{"id": "sender", "name": "Sender", "kind": "human", "source": "brief.md:2"}],
        "use_cases": [{"id": "uc-01", "actor": "sender", "goal": "Drops off parcel", "source": "brief.md:5"}],
        "includes": [{"id": "I1", "name": "Check address", "included_by": ["uc-01"]}],
        "extends": [{"id": "E1", "condition": "Address invalid", "extends": ["uc-01"], "kind": "operating"}],
        "external_facts": [{"id": "FACT.label-ready", "text": "Label is printed"}],
    }


class MapKeyTargetTests(unittest.TestCase):
    def setUp(self):
        self.targets = load_real_targets("context-diagram")
        self.docs = {"context-model.json": sample_context_doc()}

    def apply_one(self, record):
        errors = []
        hits = M.targets_for(self.targets, self.docs, record["id"])
        self.assertEqual(len(hits), 1)
        t, name = hits[0]
        action = M.apply_record(self.docs[name], name, t, record, errors)
        return action, errors

    def test_map_key_add_revise_and_retire_with_eid_or_value_key(self):
        act, errs = self.apply_one({"id": "SYS.source", "action": "add", "body": {"source": "brief.md:1"}})
        self.assertEqual((act, errs), ("add", []))
        self.assertEqual(self.docs["context-model.json"]["system"]["source"], "brief.md:1")

        act, errs = self.apply_one({"id": "SYS.name", "action": "revise", "body": {"name": "Parcel v2"}})
        self.assertEqual((act, errs), ("revise", []))
        self.assertEqual(self.docs["context-model.json"]["system"]["name"], "Parcel v2")

        act, errs = self.apply_one({"id": "SYS.name", "action": "revise", "body": {"value": "Parcel v3"}})
        self.assertEqual((act, errs), ("revise", []))
        self.assertEqual(self.docs["context-model.json"]["system"]["name"], "Parcel v3")

        act, errs = self.apply_one({"id": "SYS.source", "action": "retire"})
        self.assertEqual((act, errs), ("retire", []))
        self.assertNotIn("source", self.docs["context-model.json"]["system"])

    def test_map_key_rejects_duplicate_add_and_missing_revise_or_retire(self):
        act, errs = self.apply_one({"id": "SYS.name", "action": "add", "body": {"name": "Dup"}})
        self.assertIsNone(act)
        self.assertIn("already has it", errs[0])

        act, errs = self.apply_one({"id": "SYS.source", "action": "revise", "body": {"value": "x"}})
        self.assertIsNone(act)
        self.assertIn("lacks it", errs[0])

        act, errs = self.apply_one({"id": "SYS.source", "action": "retire"})
        self.assertIsNone(act)
        self.assertIn("lacks it", errs[0])

    def test_map_key_on_non_dict_pointer_reports_error(self):
        self.docs["context-model.json"]["system"] = []
        act, errs = self.apply_one({"id": "SYS.name", "action": "add", "body": {"name": "X"}})
        self.assertIsNone(act)
        self.assertEqual(len(errs), 1)


class ScopeStageMergeTests(unittest.TestCase):
    def apply_seq(self, stage, docs, records):
        targets = load_real_targets(stage)
        errors = []
        for r in records:
            hits = M.targets_for(targets, docs, r["id"])
            self.assertEqual(len(hits), 1, r["id"])
            t, name = hits[0]
            M.apply_record(docs[name], name, t, r, errors)
        return errors

    def test_context_diagram_ctx_and_ifx_add_revise_retire(self):
        docs = {"context-model.json": sample_context_doc()}
        errs = self.apply_seq("context-diagram", docs, [
            {"id": "CTX.pickup-point", "action": "add", "body": {"name": "PICKUP", "kind": "organization", "source": "b:1"}},
            {"id": "CTX.carrier", "action": "revise", "body": {"name": "CARRIER V2", "kind": "system", "source": "b:4"}},
            {"id": "IFX.pickup-point.1", "action": "add", "body": {"external": "pickup-point", "label": "holds parcel", "dir": "out"}},
            {"id": "IFX.carrier.1", "action": "revise", "body": {"external": "carrier", "label": "hauls parcel", "dir": "out"}},
            {"id": "IFX.carrier.1", "action": "retire"},
            {"id": "CTX.carrier", "action": "retire"},
        ])
        self.assertEqual(errs, [])
        doc = docs["context-model.json"]
        self.assertEqual([e["id"] for e in doc["externals"]], ["pickup-point"])
        self.assertEqual([i["id"] for i in doc["interactions"]], ["IFX.pickup-point.1"])

    def test_use_cases_act_uc_i_e_fact_add_revise_retire(self):
        docs = {"use-case-model.json": sample_use_case_doc()}
        errs = self.apply_seq("use-cases", docs, [
            {"id": "ACT.courier", "action": "add", "body": {"name": "Courier", "kind": "human", "source": "b:3"}},
            {"id": "ACT.sender", "action": "revise", "body": {"name": "Business Sender", "kind": "human", "source": "b:2"}},
            {"id": "uc-02", "action": "add", "body": {"actor": "courier", "goal": "Delivers parcel", "source": "b:6"}},
            {"id": "uc-01", "action": "revise", "body": {"actor": "sender", "goal": "Hands over parcel", "source": "b:5"}},
            {"id": "I2", "action": "add", "body": {"name": "Log event", "included_by": ["uc-02"]}},
            {"id": "I1", "action": "retire"},
            {"id": "E2", "action": "add", "body": {"condition": "Nobody home", "extends": ["uc-02"], "kind": "operating"}},
            {"id": "E1", "action": "revise", "body": {"condition": "Bad postcode", "extends": ["uc-01"], "kind": "operating"}},
            {"id": "FACT.bay-open", "action": "add", "body": {"text": "Bay is open"}},
            {"id": "FACT.label-ready", "action": "retire"},
            {"id": "ACT.courier", "action": "retire"},
        ])
        self.assertEqual(errs, [])
        doc = docs["use-case-model.json"]
        self.assertEqual([a["id"] for a in doc["actors"]], ["sender"])
        self.assertEqual(doc["actors"][0]["name"], "Business Sender")
        self.assertEqual([u["id"] for u in doc["use_cases"]], ["uc-01", "uc-02"])
        self.assertEqual([i["id"] for i in doc["includes"]], ["I2"])
        self.assertEqual([e["condition"] for e in doc["extends"]], ["Bad postcode", "Nobody home"])
        self.assertEqual([f["id"] for f in doc["external_facts"]], ["FACT.bay-open"])


class InspectRecordTests(unittest.TestCase):
    def test_inspect_record_context_and_use_case_targets(self):
        ctx_targets = load_real_targets("context-diagram")
        ctx_docs = {"context-model.json": sample_context_doc()}

        info = M.inspect_record(ctx_docs, ctx_targets, {"id": "SYS.name", "action": "revise"})
        self.assertEqual(info.mode, "map_key")
        self.assertEqual(info.element_id, "name")
        self.assertTrue(info.exists)
        self.assertEqual(info.existing_keys, frozenset())
        self.assertIsNone(info.id_key)

        missing_sys = M.inspect_record(ctx_docs, ctx_targets, {"id": "SYS.source", "action": "add"})
        self.assertEqual((missing_sys.mode, missing_sys.element_id, missing_sys.exists), ("map_key", "source", False))

        ext = M.inspect_record(ctx_docs, ctx_targets, {"id": "CTX.carrier", "action": "revise"})
        self.assertEqual((ext.mode, ext.element_id, ext.exists, ext.id_key), ("list", "carrier", True, "id"))
        self.assertEqual(ext.existing_keys, frozenset({"id", "name", "kind", "source"}))

        ifx = M.inspect_record(ctx_docs, ctx_targets, {"id": "IFX.carrier.1", "action": "revise"})
        self.assertEqual((ifx.mode, ifx.element_id, ifx.exists), ("list", "IFX.carrier.1", True))

        self.assertIsNone(M.inspect_record(ctx_docs, ctx_targets, {"id": "EFF.context-diagram.1"}))
        self.assertIsNone(M.inspect_record(ctx_docs, ctx_targets, {"id": "UNKNOWN.1"}))

        uc_targets = load_real_targets("use-cases")
        uc_docs = {"use-case-model.json": sample_use_case_doc()}
        for rid, eid in [("ACT.sender", "sender"), ("uc-01", "uc-01"), ("I1", "I1"), ("E1", "E1"), ("FACT.label-ready", "FACT.label-ready")]:
            found = M.inspect_record(uc_docs, uc_targets, {"id": rid})
            self.assertEqual((found.mode, found.element_id, found.exists), ("list", eid, True), rid)

    def test_inspect_record_all_other_target_modes(self):
        docs = {
            "stage.json": {
                "items": [{"code": "X1", "val": 1}],
                "cells": [{"f": "F.1", "g": "FR.1", "rel": "primary"}],
                "names": {"EXT.01": "Carrier"},
                "nums": [1, 2],
                "allocs": [{"id": "NFR-1", "functions": []}],
            }
        }
        targets = [
            {"artifact": "stage.json", "pointer": "/items", "id_key": "code", "ids": "^UP\\.X\\d+$", "strip_prefix": "UP.", "mode": "upsert"},
            {"artifact": "stage.json", "pointer": "/cells", "keys": ["f", "g"], "ids": "^MAP\\."},
            {"artifact": "stage.json", "pointer": "/names", "value_key": "name", "ids": "^EXT\\.\\d+$"},
            {"artifact": "stage.json", "pointer": "/nums", "mode": "list_item", "as": "int", "strip_prefix": "NUM.", "ids": "^NUM\\.\\d+$"},
            {"artifact": "stage.json", "pointer": "/allocs", "mode": "set_field", "map": "functions", "field": "functions", "ids": "^SF\\."},
            {"artifact": "stage.json", "pointer": "/missing", "ids": "^MISS\\."},
        ]
        up = M.inspect_record(docs, targets, {"id": "UP.X1"})
        self.assertEqual((up.mode, up.element_id, up.exists, up.id_key, up.existing_keys),
                         ("upsert", "X1", True, "code", frozenset({"code", "val"})))

        cell = M.inspect_record(docs, targets, {"id": "MAP.1", "body": {"f": "F.1", "g": "FR.1"}})
        self.assertEqual((cell.mode, cell.exists, cell.id_key, cell.existing_keys),
                         ("list", True, None, frozenset({"f", "g", "rel"})))
        cell_miss = M.inspect_record(docs, targets, {"id": "MAP.2", "body": {"f": "F.9", "g": "FR.1"}})
        self.assertFalse(cell_miss.exists)

        vk = M.inspect_record(docs, targets, {"id": "EXT.01"})
        self.assertEqual((vk.mode, vk.exists, vk.id_key), ("value_key", True, None))

        li = M.inspect_record(docs, targets, {"id": "NUM.2"})
        self.assertEqual((li.mode, li.exists, li.id_key), ("list_item", True, None))
        li_miss = M.inspect_record(docs, targets, {"id": "NUM.9"})
        self.assertEqual((li_miss.mode, li_miss.exists), ("list_item", False))

        sf = M.inspect_record(docs, targets, {"id": "SF.1", "body": {"functions": {"NFR-1": ["F.1"]}}})
        self.assertEqual((sf.mode, sf.exists, sf.id_key), ("set_field", False, "id"))

        self.assertIsNone(M.inspect_record(docs, targets, {"id": "MISS.1"}))


if __name__ == "__main__":
    unittest.main()
