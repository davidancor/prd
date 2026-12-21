"""Tests for merge_pages.py, which adds the pages of one stage scene to one project .openflow.json document."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "merge_pages.py")


def scene(scene_id, page_names):
    pages = [
        {"id": f"{scene_id}:page-{n}", "name": name, "diagramKind": "flowchart", "layers": [],
         "nodes": [], "connectors": [], "metadata": {}, "extensions": {}}
        for n, name in enumerate(page_names, 1)
    ]
    return {"format": "openflow", "schemaVersion": 1, "id": scene_id, "name": scene_id,
            "createdAt": "2026-12-04T00:00:00Z", "updatedAt": "2026-12-04T00:00:00Z",
            "pages": pages, "metadata": {}, "extensions": {}}


class MergePagesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.project = os.path.join(self.dir.name, "project.openflow.json")

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def merge(self, scene_path):
        return subprocess.run([sys.executable, SCRIPT, self.project, scene_path],
                              capture_output=True, text=True)

    def page_names(self):
        with open(self.project) as f:
            return [p["name"] for p in json.load(f)["pages"]]

    def test_merge_creates_the_project_document_with_the_scene_pages(self):
        context = self.write("context.openflow.json", scene("context", ["Context diagram"]))

        result = self.merge(context)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.page_names(), ["Context diagram"])

    def test_merge_adds_a_second_scene_after_the_pages_already_in_the_project(self):
        context = self.write("context.openflow.json", scene("context", ["Context diagram"]))
        flows = self.write("flows.openflow.json", scene("flows", ["Level 0", "Level 1"]))
        self.merge(context)

        result = self.merge(flows)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.page_names(), ["Context diagram", "Level 0", "Level 1"])

    def test_merge_keeps_the_project_document_id_when_pages_are_added(self):
        context = self.write("context.openflow.json", scene("context", ["Context diagram"]))
        flows = self.write("flows.openflow.json", scene("flows", ["Level 0"]))
        self.merge(context)
        with open(self.project) as f:
            project_id = json.load(f)["id"]

        self.merge(flows)

        with open(self.project) as f:
            self.assertEqual(json.load(f)["id"], project_id)

    def test_merging_the_same_scene_twice_leaves_one_copy_of_each_page(self):
        flows = self.write("flows.openflow.json", scene("flows", ["Level 0"]))
        self.merge(flows)

        result = self.merge(flows)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.page_names(), ["Level 0"])

    def test_merging_a_redrawn_scene_replaces_its_earlier_pages(self):
        self.merge(self.write("flows.openflow.json", scene("flows", ["Level 0"])))
        redrawn = self.write("flows2.openflow.json", scene("flows", ["Level 0 redrawn"]))

        self.merge(redrawn)

        self.assertEqual(self.page_names(), ["Level 0 redrawn"])

    def test_merge_refuses_a_scene_with_no_pages_and_leaves_the_project_unchanged(self):
        self.merge(self.write("context.openflow.json", scene("context", ["Context diagram"])))
        with open(self.project) as f:
            before = f.read()
        empty = self.write("empty.openflow.json", scene("empty", []))

        result = self.merge(empty)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pages", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        with open(self.project) as f:
            self.assertEqual(f.read(), before)

    def test_merge_reports_a_scene_that_is_not_json_without_a_traceback(self):
        broken = self.write("broken.openflow.json", "{not json")

        result = self.merge(broken)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("broken.openflow.json", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(os.path.exists(self.project))


if __name__ == "__main__":
    unittest.main()
