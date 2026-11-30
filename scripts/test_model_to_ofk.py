"""Tests for model-to-ofk.py: the plain output stays as it was, and --viewer writes the scene and a viewer file."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "model-to-ofk.py"
VIEWS = ("context", "actors", "include", "extend")
FILE_VIEWERS = {"mermaid": ".mmd", "plantuml": ".puml", "drawio": ".drawio", "excalidraw": ".excalidraw"}


def model(many=False):
    externals = [{"name": f"Ext {i}", "kind": "person" if i == 0 else "system",
                  "interactions": [{"label": "sends data", "dir": "in"}, {"label": "gets a reply", "dir": "out"}]} for i in range(8)]
    if many:
        actors = [{"id": f"A{a}", "name": f"Actor {a}", "kind": "human", "source": "interview"} for a in (1, 2)]
        cases = [{"id": f"UC-{a}{n:02d}", "actor": f"A{a}", "goal": f"Do thing {n}", "source": "interview"} for a in (1, 2) for n in range(1, 31)]
    else:
        actors = [{"id": "A1", "name": "Customer", "kind": "human", "source": "interview"}]
        cases = [{"id": "UC-1", "actor": "A1", "goal": "Order a thing", "source": "interview"}, {"id": "UC-2", "actor": "A1", "goal": "Pay", "source": "interview"}]
    return {"system": {"name": "Shop"}, "externals": externals, "actors": actors, "use_cases": cases,
            "includes": [{"id": "INC-1", "name": "Log in", "included_by": [cases[0]["id"], cases[1]["id"]], "source": "code"},
                         {"id": "INC-2", "name": "Write an audit line", "included_by": ["*"], "scope": "every request", "source": "code"}],
            "extends": [{"id": "EXT-1", "condition": "Coupon applies", "extends": [cases[1]["id"]], "source": "code"}]}


class ModelToOfk(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.model = os.path.join(self.tmp, "use-case-model.json")
        self.write(self.model, model())
        self.env = {k: v for k, v in os.environ.items() if k != "PRD_VIEWER"}
        self.work = os.path.join(self.tmp, "work")
        os.makedirs(self.work)

    @staticmethod
    def write(path, doc):
        with open(path, "w") as f:
            json.dump(doc, f)

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), self.model, *args], capture_output=True, text=True, cwd=self.work, env=self.env)

    def settings(self, doc):
        path = os.path.join(self.work, "plans", "system-design", "prd-settings.json")
        os.makedirs(os.path.dirname(path))
        self.write(path, doc)

    def test_check_passes_on_the_model(self):
        done = self.run_script("check")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr)

    def test_a_view_with_no_flag_prints_the_same_dsl_as_before(self):
        done = self.run_script("context")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines()[:8],
                         ["flowchart right", "title: Context diagram, Shop", "icons: off", 'core = "SHOP" [rounded, bold, blue]',
                          'x00 = "Ext 0" [person]', "x00 --> core : sends data", "core --> x00 : gets a reply", 'x01 = "Ext 1" [rect]'])
        self.assertEqual(os.listdir(self.work), [])

    def test_a_settings_file_does_not_change_the_plain_output(self):
        plain = {view: self.run_script(view).stdout for view in VIEWS}
        self.settings({"version": 1, "viewer": "mermaid", "mode": "new", "custom_command": None})
        for view in VIEWS:
            with self.subTest(view):
                done = self.run_script(view)
                self.assertEqual(done.stdout, plain[view])
        self.assertEqual(os.listdir(self.work), ["plans"])

    def test_the_openflowkit_viewer_is_the_plain_output(self):
        for view in VIEWS:
            self.assertEqual(self.run_script(view, "--viewer", "openflowkit").stdout, self.run_script(view).stdout)
        self.assertEqual(os.listdir(self.work), [])

    def test_each_view_writes_the_scene_and_a_viewer_file_for_every_file_viewer(self):
        for view in VIEWS:
            for viewer, ext in FILE_VIEWERS.items():
                out = os.path.join(self.tmp, f"{view}-{viewer}")
                with self.subTest(view=view, viewer=viewer):
                    done = self.run_script(view, "--viewer", viewer, "--out-dir", out)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    scene_path, viewer_path = done.stdout.split()
                    self.assertEqual(sorted(os.listdir(out)), sorted([os.path.basename(scene_path), os.path.basename(viewer_path)]))
                    self.assertTrue(os.path.basename(scene_path).startswith(view + "-") and scene_path.endswith(".openflow.json"))
                    self.assertTrue(viewer_path.endswith(ext) and scene_path[:-len(".openflow.json")] == viewer_path[:-len(ext)])
                    scene = json.load(open(scene_path))
                    self.assertEqual(scene["format"], "openflowkit.scene")
                    self.assertTrue(scene["pages"][0]["nodes"])
                    text = open(viewer_path).read()
                    if viewer == "mermaid":
                        self.assertTrue(text.startswith("flowchart"))
                    elif viewer == "plantuml":
                        self.assertTrue(text.startswith("@startuml"))
                    elif viewer == "drawio":
                        self.assertEqual(len(ET.fromstring(text).findall("diagram")), len(scene["pages"]))
                    else:
                        self.assertEqual(json.loads(text)["type"], "excalidraw")

    def test_the_include_everywhere_row_has_no_id_and_still_draws(self):
        done = self.run_script("include")
        self.assertIn('  "INC-2. Write an audit line, every request" [rounded, yellow]', done.stdout)
        done = self.run_script("include", "--viewer", "mermaid", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("INC-2. Write an audit line, every request", open(done.stdout.split()[1]).read())

    def test_none_writes_the_scene_only(self):
        done = self.run_script("context", "--viewer", "none", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(done.stdout.split()), 1)
        self.assertEqual(len(os.listdir(self.work)), 1)

    def test_the_out_dir_defaults_to_the_current_folder(self):
        self.assertEqual(self.run_script("context", "--viewer", "mermaid").returncode, 0)
        self.assertEqual(sorted(os.path.splitext(n)[1] for n in os.listdir(self.work)), [".json", ".mmd"])

    def test_custom_runs_the_command_of_the_settings_file(self):
        script = os.path.join(self.work, "convert")
        with open(script, "w") as f:
            f.write("import json, sys\ndoc = json.load(sys.stdin)\nopen(sys.argv[1], 'w').write(doc['pages'][0]['name'])\n")
        self.settings({"viewer": "custom", "custom_command": f"{shlex.quote(sys.executable)} {shlex.quote(script)}"})
        done = self.run_script("context", "--viewer", "custom", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(open(done.stdout.split()[1]).read(), "Context diagram, Shop")

    def test_a_view_over_the_node_limit_becomes_one_page_per_part(self):
        self.write(self.model, model(many=True))
        done = self.run_script("actors", "--viewer", "mermaid", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        scene_path, viewer_path = done.stdout.split()
        pages = json.load(open(scene_path))["pages"]
        self.assertEqual([p["name"] for p in pages], ["Use cases by actor, part 1", "Use cases by actor, part 2"])
        self.assertEqual(len(re.findall(r'subgraph p\d+\["', open(viewer_path).read())), 2)

    def test_refusals_exit_2(self):
        for why, args in (("unknown viewer", ("context", "--viewer", "visio")), ("out-dir without viewer", ("context", "--out-dir", self.work)),
                          ("viewer with no value", ("context", "--viewer"))):
            with self.subTest(why):
                done = self.run_script(*args)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("BAD INPUT", done.stderr)
        self.assertEqual(os.listdir(self.work), [])


if __name__ == "__main__":
    unittest.main()
