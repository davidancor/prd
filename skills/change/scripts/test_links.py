"""Unit tests for links.py: fill_stages edge reconciliation and stage_ids delegation."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import links as L  # noqa: E402
import prd_scope_model as SM  # noqa: E402


class FillStagesEdgeTests(unittest.TestCase):
    def test_reconciles_new_edge_between_existing_stages_when_all_24_stages_exist(self):
        sdoc, order, edges = L.load_stages()
        self.assertEqual(len(order), 24)
        self.assertIn(("use-cases", "data-flows"), edges)

        manifest = {
            "_schema": L.MANIFEST_SCHEMA,
            "stages": [{"id": s["id"], "n": s["n"], "skill": s["skill"], "artifacts": []} for s in sdoc["stages"]],
            "links": [
                {"from": a, "to": b, "class": "pinned", "status": "verified", "pin": [], "evidence": []}
                for a, b in edges if (a, b) != ("use-cases", "data-flows")
            ],
        }
        L.fill_stages(manifest)

        added = [l for l in manifest["links"] if (l["from"], l["to"]) == ("use-cases", "data-flows")]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["class"], "added")
        self.assertEqual(added[0]["status"], "inferred")
        self.assertEqual(added[0]["note"], "stages.json gained this edge after the baseline manifest was written")

        # Idempotent on a second call.
        before_count = len(manifest["links"])
        L.fill_stages(manifest)
        self.assertEqual(len(manifest["links"]), before_count)


class StageIdsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def _write(self, name, doc):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as f:
            json.dump(doc, f)
        return path

    def test_preserves_canvas_pages_fallback_and_sha256_pages(self):
        canvas = self._write("legacy.openflow.json", {
            "pages": [
                {"id": "p1", "nodes": [{"id": "uc-01"}]},
                {"id": "p2", "nodes": [{"id": "uc-99"}]},
            ]
        })
        self.assertEqual(L.stage_ids({"path": canvas, "pages": ["p1"]}), {"p1", "uc-01"})
        h1 = L.sha256_pages(canvas, ["p1"])
        self._write("legacy.openflow.json", {
            "pages": [
                {"id": "p1", "nodes": [{"id": "uc-01"}]},
                {"id": "p2", "nodes": [{"id": "uc-99"}, {"id": "uc-100"}]},
            ]
        })
        self.assertEqual(L.sha256_pages(canvas, ["p1"]), h1)

    def test_delegates_context_model_by_schema_and_by_basename(self):
        by_schema = self._write("custom-ctx.json", {"_schema": SM.CONTEXT_SCHEMA, "system": {"name": "Shop"}})
        by_name = self._write("context-model.json", {"system": {"name": "Shop"}})

        fake_instance = mock.Mock()
        fake_instance.stage_cite_ids.return_value = {"SYS.name", "CTX.rider", "IFX.rider.1"}
        fake_cls = mock.Mock()
        fake_cls.from_dict.return_value = fake_instance

        with mock.patch.object(SM, "ContextModel", fake_cls):
            self.assertEqual(L.stage_ids({"path": by_schema}), {"SYS.name", "CTX.rider", "IFX.rider.1"})
            self.assertEqual(L.stage_ids({"path": by_name}), {"SYS.name", "CTX.rider", "IFX.rider.1"})
            self.assertEqual(fake_cls.from_dict.call_count, 2)

    def test_delegates_use_case_model_by_schema_and_by_basename(self):
        by_schema = self._write("custom-uc.json", {"_schema": SM.USE_CASE_SCHEMA, "use_cases": []})
        by_name = self._write("use-case-model.json", {"use_cases": []})

        fake_instance = mock.Mock()
        fake_instance.stage_cite_ids.return_value = {"ACT.rider", "uc-01", "UC01", "I1", "E1", "FACT.bay-open"}
        fake_cls = mock.Mock()
        fake_cls.from_dict.return_value = fake_instance

        with mock.patch.object(SM, "UseCases", fake_cls):
            self.assertEqual(L.stage_ids({"path": by_schema}), {"ACT.rider", "uc-01", "UC01", "I1", "E1", "FACT.bay-open"})
            self.assertEqual(L.stage_ids({"path": by_name}), {"ACT.rider", "uc-01", "UC01", "I1", "E1", "FACT.bay-open"})
            self.assertEqual(fake_cls.from_dict.call_count, 2)

    def test_keeps_delta_markdown_and_generic_json_behavior(self):
        md = os.path.join(self.tmp, "note.md")
        with open(md, "w") as f:
            f.write("# note\n")
        self.assertEqual(L.stage_ids({"path": md}), set())

        delta = self._write("change-delta-fmea-CR-1-20260101T000000Z.json", {
            "_schema": L.DELTA_SCHEMA,
            "records": [{"id": "FM.1", "body": {"id": "ignored-inner"}}],
        })
        self.assertEqual(L.stage_ids({"path": delta}), {"FM.1"})

        generic = self._write("other.json", {"rows": [{"id": "ROW-1"}]})
        self.assertEqual(L.stage_ids({"path": generic}), {"ROW-1"})


if __name__ == "__main__":
    unittest.main()
