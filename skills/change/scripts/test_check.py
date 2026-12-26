"""Unit tests for check.py T5 and T8 wired through merge.inspect_record."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check as C  # noqa: E402
import links as L  # noqa: E402
import prd_scope_model as SM  # noqa: E402
from test_change import Fixture, ORDER, CR_ID, ups  # noqa: E402


class _StubContextModel:
    def __init__(self, doc):
        self.doc = doc

    @classmethod
    def from_dict(cls, doc):
        return cls(doc)

    def stage_cite_ids(self):
        ids = {f"SYS.{k}" for k in self.doc.get("system", {})}
        ids |= {f"CTX.{e['id']}" for e in self.doc.get("externals", []) if isinstance(e, dict) and e.get("id")}
        ids |= {i["id"] for i in self.doc.get("interactions", []) if isinstance(i, dict) and i.get("id")}
        return ids


class _StubUseCases:
    def __init__(self, doc):
        self.doc = doc

    @classmethod
    def from_dict(cls, doc):
        return cls(doc)

    def stage_cite_ids(self):
        ids = {f"ACT.{a['id']}" for a in self.doc.get("actors", []) if isinstance(a, dict) and a.get("id")}
        for sec in ("use_cases", "includes", "extends", "external_facts"):
            ids |= {x["id"] for x in self.doc.get(sec, []) if isinstance(x, dict) and x.get("id")}
        return ids


@contextlib.contextmanager
def scope_models_available():
    """Use real prd_scope_model when implemented, or lightweight stubs while w2a-1 is unmerged."""
    try:
        SM.ContextModel.from_dict({"_schema": SM.CONTEXT_SCHEMA, "system": {"name": "X"}, "externals": [], "interactions": []})
    except NotImplementedError:
        with mock.patch.object(SM, "ContextModel", _StubContextModel), mock.patch.object(SM, "UseCases", _StubUseCases):
            yield
    else:
        yield


class ScopeCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.f = Fixture(self.tmp)
        self._hold("context-diagram", "context-model.json", {
            "_schema": "prd.context-model.v1",
            "system": {"name": "Parcel"},
            "externals": [{"id": "carrier", "name": "CARRIER", "kind": "system", "source": "b:1"}],
            "interactions": [{"id": "IFX.carrier.1", "external": "carrier", "label": "ships", "dir": "out"}],
        })
        self._hold("use-cases", "use-case-model.json", {
            "_schema": "prd.use-case-model.v1",
            "actors": [{"id": "sender", "name": "Sender", "kind": "human", "source": "b:2"}],
            "use_cases": [{"id": "uc-01", "actor": "sender", "goal": "Sends parcel", "source": "b:5"}],
            "includes": [{"id": "I1", "name": "Check address", "included_by": ["uc-01"]}],
            "extends": [{"id": "E1", "condition": "Bad address", "extends": ["uc-01"], "kind": "operating"}],
            "external_facts": [{"id": "FACT.ready", "text": "Parcel is packed"}],
        })

    def _hold(self, stage, filename, doc):
        art = self.f.manifest["stages"][ORDER.index(stage)]["artifacts"][0]
        art["path"] = os.path.join(self.tmp, filename)
        with open(art["path"], "w") as f:
            json.dump(doc, f)
        art["sha256"] = L.sha256_file(art["path"])

    def _issues(self, stage, records, kinds=("T5", "T8")):
        for sid in ORDER[:ORDER.index(stage) + 1]:
            base_up = [f"{u}-cr" for u in ups(sid)] or [CR_ID]
            extra = [{"up": base_up, **r} for r in records] if sid == stage else []
            self.f.write_delta(sid, [self.f.chain_record(sid)] + extra)
        with scope_models_available():
            issues, _ = C.check(self.f.manifest, self.f.cr)
        return [i for i in issues if i[0] in kinds]

    def test_context_diagram_t5_and_t8_for_sys_ctx_and_ifx(self):
        # SYS.name (map_key): add duplicate fails T5; revise passes T5 and skips T8; missing source fails revise/retire
        self.assertEqual(self._issues("context-diagram", [{"id": "SYS.name", "action": "add", "body": {"name": "X"}}]),
                         [("T5", "context-diagram SYS.name is added but already exists in the stage")])
        self.assertEqual(self._issues("context-diagram", [{"id": "SYS.name", "action": "revise", "body": {"value": "V2"}}]), [])
        self.assertEqual(self._issues("context-diagram", [{"id": "SYS.source", "action": "add", "body": {"source": "b:1"}}]), [])
        self.assertEqual(self._issues("context-diagram", [{"id": "SYS.source", "action": "revise", "body": {"source": "b:1"}}]),
                         [("T5", "context-diagram SYS.source is revised but the stage has no such ID")])
        self.assertEqual(self._issues("context-diagram", [{"id": "SYS.source", "action": "retire"}]),
                         [("T5", "context-diagram SYS.source is retired but the stage has no such ID")])

        # CTX.* (prefixed list): add dup fails T5; revise missing fails T5; revise dropping keys fails T8; retire existing passes
        self.assertEqual(self._issues("context-diagram", [{"id": "CTX.carrier", "action": "add", "body": {"name": "C"}}]),
                         [("T5", "context-diagram CTX.carrier is added but already exists in the stage")])
        self.assertEqual(self._issues("context-diagram", [{"id": "CTX.ghost", "action": "revise", "body": {"name": "G"}}]),
                         [("T5", "context-diagram CTX.ghost is revised but the stage has no such ID")])
        t8 = self._issues("context-diagram", [{"id": "CTX.carrier", "action": "revise", "body": {"name": "CARRIER"}}])
        self.assertEqual(t8, [("T8", "context-diagram CTX.carrier body drops 2 keys of the element it replaces: kind, source")])
        self.assertEqual(self._issues("context-diagram", [{"id": "CTX.carrier", "action": "retire"}]), [])

        # IFX.* (unprefixed list)
        self.assertEqual(self._issues("context-diagram", [{"id": "IFX.carrier.1", "action": "add", "body": {}}]),
                         [("T5", "context-diagram IFX.carrier.1 is added but already exists in the stage")])
        self.assertEqual(self._issues("context-diagram", [{"id": "IFX.carrier.9", "action": "retire"}]),
                         [("T5", "context-diagram IFX.carrier.9 is retired but the stage has no such ID")])
        t8_ifx = self._issues("context-diagram", [{"id": "IFX.carrier.1", "action": "revise", "body": {"label": "x"}}])
        self.assertEqual(t8_ifx, [("T8", "context-diagram IFX.carrier.1 body drops 2 keys of the element it replaces: dir, external")])

    def test_use_cases_t5_and_t8_for_act_uc_i_e_and_fact(self):
        cases = [
            ("ACT.sender", "ACT.ghost", {"name": "S"}, "kind, source"),
            ("uc-01", "uc-99", {"goal": "G"}, "actor, source"),
            ("I1", "I9", {"name": "N"}, "included_by"),
            ("E1", "E9", {"condition": "C"}, "extends, kind"),
            ("FACT.ready", "FACT.missing", {}, "text"),
        ]
        for existing_id, missing_id, partial_body, expected_missing in cases:
            with self.subTest(existing_id=existing_id):
                self.assertEqual(
                    self._issues("use-cases", [{"id": existing_id, "action": "add", "body": partial_body}]),
                    [("T5", f"use-cases {existing_id} is added but already exists in the stage")],
                )
                self.assertEqual(
                    self._issues("use-cases", [{"id": missing_id, "action": "revise", "body": partial_body}]),
                    [("T5", f"use-cases {missing_id} is revised but the stage has no such ID")],
                )
                self.assertEqual(
                    self._issues("use-cases", [{"id": existing_id, "action": "retire"}]),
                    [],
                )
                self.assertEqual(
                    self._issues("use-cases", [{"id": missing_id, "action": "retire"}]),
                    [("T5", f"use-cases {missing_id} is retired but the stage has no such ID")],
                )
                t8 = self._issues("use-cases", [{"id": existing_id, "action": "revise", "body": partial_body}])
                self.assertEqual(len(t8), 1)
                self.assertEqual(t8[0][0], "T8")
                self.assertIn(expected_missing, t8[0][1])

    def test_t5_falls_back_to_base_ids_when_inspect_record_returns_none(self):
        self.assertEqual(
            self._issues("use-cases", [{"id": "EFF.use-cases.1", "action": "revise", "kind": "stage_effect", "body": {}}]),
            [("T5", "use-cases EFF.use-cases.1 is revised but the stage has no such ID")],
        )
        self.assertEqual(
            self._issues("use-cases", [{"id": "EFF.use-cases.1", "action": "add", "kind": "stage_effect", "body": {}}]),
            [],
        )


if __name__ == "__main__":
    unittest.main()
