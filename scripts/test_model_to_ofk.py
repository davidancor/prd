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


def centre(node, nodes):
    """The middle of a scene node, measured from the corner of the page."""
    size = node["size"]
    x, y = size["width"] / 2, size["height"] / 2
    while node is not None:
        shift = node["transform"]["translation"]
        x, y = x + shift["x"], y + shift["y"]
        node = nodes.get(node["parentId"])
    return x, y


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
        self.assertEqual(done.stdout.splitlines()[:3], ["flowchart right", "title: Context diagram, Shop", "icons: off"])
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
                    with open(scene_path) as f:
                        scene = json.load(f)
                    self.assertEqual(scene["format"], "openflowkit.scene")
                    self.assertTrue(scene["pages"][0]["nodes"])
                    text = Path(viewer_path).read_text()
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
        self.assertIn("INC-2. Write an audit line, every request", Path(done.stdout.split()[1]).read_text())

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
        self.assertEqual(Path(done.stdout.split()[1]).read_text(), "Context diagram, Shop")

    def test_a_view_over_the_node_limit_becomes_one_page_per_part(self):
        self.write(self.model, model(many=True))
        done = self.run_script("actors", "--viewer", "mermaid", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        scene_path, viewer_path = done.stdout.split()
        with open(scene_path) as f:
            pages = json.load(f)["pages"]
        self.assertEqual([p["name"] for p in pages], ["Use cases by actor, part 1", "Use cases by actor, part 2"])
        self.assertEqual(len(re.findall(r'subgraph p\d+\["', Path(viewer_path).read_text())), 2)

    def test_an_include_view_of_only_wildcard_includes_still_draws_a_frame(self):
        doc = model()
        doc["includes"] = [i for i in doc["includes"] if "*" in i["included_by"]]
        self.write(self.model, doc)
        done = self.run_script("include")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("INC-2. Write an audit line, every request", done.stdout)

    def context_scene(self, doc=None):
        if doc:
            self.write(self.model, doc)
        done = self.run_script("context", "--viewer", "none", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(done.stdout.split()[0]) as f:
            scene = json.load(f)
        nodes = {n["id"]: n for n in scene["pages"][0]["nodes"]}
        return scene, nodes

    def test_the_context_view_pins_every_node(self):
        lines = [l for l in self.run_script("context").stdout.splitlines() if " = " in l]
        self.assertGreaterEqual(len(lines), 9)
        self.assertTrue(all("pin:" in l for l in lines), lines)

    def test_the_context_system_box_is_centred_between_the_external_columns(self):
        scene, nodes = self.context_scene()
        core = next(n for n in nodes.values() if n["content"].get("label") == "SHOP")
        externals = [n for n in nodes.values() if n["content"].get("label", "").upper().startswith("EXT ")]
        cx, cy = centre(core, nodes)
        xs = [centre(n, nodes)[0] for n in externals]
        ys = [centre(n, nodes)[1] for n in externals]
        self.assertAlmostEqual(cx, (min(xs) + max(xs)) / 2, delta=2)
        self.assertAlmostEqual(cy, (min(ys) + max(ys)) / 2, delta=2)

    def test_the_context_externals_fill_a_left_and_a_right_column_of_equal_size(self):
        scene, nodes = self.context_scene()
        core = next(n for n in nodes.values() if n["content"].get("label") == "SHOP")
        core_x = centre(core, nodes)[0]
        columns = [centre(n, nodes)[0] for n in nodes.values() if n["content"].get("label", "").upper().startswith("EXT ")]
        left = [x for x in columns if x < core_x]
        right = [x for x in columns if x > core_x]
        self.assertEqual((len(left), len(right)), (4, 4))
        self.assertEqual((len(set(left)), len(set(right))), (1, 1))

    def test_the_context_drawing_has_no_overlap_and_no_node_out_of_bounds(self):
        sys.path.insert(0, str(SCRIPT.parent.parent / "skills" / "change" / "scripts"))
        import diagram_geometry
        scene, _ = self.context_scene()
        self.assertEqual(diagram_geometry.check_geometry(scene), [])

    def test_every_context_arrow_leaves_and_enters_a_named_port(self):
        scene, nodes = self.context_scene()
        connectors = scene["pages"][0]["connectors"]
        self.assertEqual(len(connectors), 16)
        for c in connectors:
            for end in (c["source"], c["target"]):
                with self.subTest(connector=c["id"], node=end["nodeId"]):
                    self.assertIn(end["portId"], [p["id"] for p in nodes[end["nodeId"]]["ports"]])

    def test_an_external_with_three_inbound_interactions_gets_one_inbound_arrow(self):
        doc = model()
        doc["externals"][1]["interactions"] = [{"label": f"sends item {n}", "dir": "in"} for n in range(3)]
        scene, nodes = self.context_scene(doc)
        node = next(n for n in nodes.values() if n["content"].get("label", "").upper() == "EXT 1")
        inbound = [c for c in scene["pages"][0]["connectors"] if c["source"]["nodeId"] == node["id"]]
        self.assertEqual(len(inbound), 1)

    def test_the_context_names_are_uppercase_inside_a_frame_labelled_the_system(self):
        scene, nodes = self.context_scene()
        labels = {n["content"].get("label") for n in nodes.values()}
        self.assertTrue({"EXT 0", "THE SYSTEM"} <= labels, labels)
        system = next(n for n in nodes.values() if n["content"].get("label") == "THE SYSTEM")
        core = next(n for n in nodes.values() if n["content"].get("label") == "SHOP")
        self.assertEqual((system["kind"], core["parentId"]), ("frame", system["id"]))

    def test_the_context_externals_are_black_and_white_square_rectangles(self):
        scene, nodes = self.context_scene()
        externals = [n for n in nodes.values() if n["content"].get("label", "").upper().startswith("EXT ")]
        self.assertEqual(len(externals), 8)
        for n in externals:
            look = n["appearance"]
            with self.subTest(n["content"]["label"]):
                self.assertEqual(n["content"]["shape"], "rectangle")
                self.assertIn(look["fill"].lower(), ("#fff", "#ffffff", "white"))
                self.assertIn(look["stroke"].lower(), ("#000", "#000000", "black"))
                self.assertIn(look["textColor"].lower(), ("#000", "#000000", "black"))

    def test_refusals_exit_2(self):
        for why, args in (("unknown viewer", ("context", "--viewer", "visio")), ("out-dir without viewer", ("context", "--out-dir", self.work)),
                          ("viewer with no value", ("context", "--viewer"))):
            with self.subTest(why):
                done = self.run_script(*args)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("BAD INPUT", done.stderr)
        self.assertEqual(os.listdir(self.work), [])

    def test_check_allows_six_externals_and_rejects_five(self):
        doc6 = model()
        doc6["externals"] = doc6["externals"][:6]
        self.write(self.model, doc6)
        done6 = self.run_script("check")
        self.assertEqual((done6.returncode, done6.stdout.strip()), (0, "ok"), done6.stderr)

        doc5 = model()
        doc5["externals"] = doc5["externals"][:5]
        self.write(self.model, doc5)
        done5 = self.run_script("check")
        self.assertEqual(done5.returncode, 1)
        self.assertIn("6 to 20", done5.stdout)

    def test_split_context_and_use_case_models_load_together(self):
        split_dir = os.path.join(self.tmp, "split")
        os.makedirs(split_dir)
        full = model()
        ctx_path = os.path.join(split_dir, "context-model.json")
        uc_path = os.path.join(split_dir, "use-case-model.json")
        self.write(ctx_path, {"system": full["system"], "externals": full["externals"][:6]})
        self.write(uc_path, {k: full[k] for k in ("actors", "use_cases", "includes", "extends")})
        for target in (ctx_path, uc_path):
            with self.subTest(target=os.path.basename(target)):
                chk = subprocess.run([sys.executable, str(SCRIPT), target, "check"], capture_output=True, text=True, cwd=self.work, env=self.env)
                self.assertEqual((chk.returncode, chk.stdout.strip()), (0, "ok"), chk.stderr)
                ctx_run = subprocess.run([sys.executable, str(SCRIPT), target, "context"], capture_output=True, text=True, cwd=self.work, env=self.env)
                self.assertEqual(ctx_run.returncode, 0, ctx_run.stderr)
                self.assertIn("Context diagram, Shop", ctx_run.stdout)

    def test_actors_view_wraps_use_cases_in_the_system_and_passes_uc_r43(self):
        sys.path.insert(0, SCENE_SCRIPTS)
        import prd_scope_model as SM
        done = self.run_script("actors", "--viewer", "none", "--out-dir", self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(done.stdout.split()[0]) as f:
            scene = json.load(f)
        self.assertIn('group "THE SYSTEM"', self.run_script("actors").stdout)
        self.assertEqual(SM.inspect_use_case_scene(scene), {"UC.R42": [], "UC.R43": []})

    def test_context_check_ignores_broken_sibling_and_rejects_empty_externals(self):
        split_dir = os.path.join(self.tmp, "split-broken-uc")
        os.makedirs(split_dir)
        full = model()
        ctx_path = os.path.join(split_dir, "context-model.json")
        uc_path = os.path.join(split_dir, "use-case-model.json")
        self.write(ctx_path, {"schema": "prd.context-model.v1", "system": full["system"], "externals": full["externals"][:6]})
        self.write(uc_path, {"actors": [{"id": "orphan", "name": "Orphan"}], "use_cases": []})
        chk = subprocess.run([sys.executable, str(SCRIPT), ctx_path, "check"], capture_output=True, text=True, cwd=self.work, env=self.env)
        self.assertEqual((chk.returncode, chk.stdout.strip()), (0, "ok"), chk.stdout + chk.stderr)

        empty_ctx = os.path.join(self.tmp, "empty-context.json")
        self.write(empty_ctx, {"schema": "prd.context-model.v1", "system": {"name": "Empty"}, "externals": []})
        chk_empty = subprocess.run([sys.executable, str(SCRIPT), empty_ctx, "check"], capture_output=True, text=True, cwd=self.work, env=self.env)
        self.assertEqual(chk_empty.returncode, 1)
        self.assertIn("6 to 20", chk_empty.stdout)

    def test_parcel_context_and_use_case_models_both_pass_check(self):
        parcel = SCRIPT.parent.parent / "skills" / "change" / "examples" / "parcel" / "design"
        for name in ("context-model.json", "use-case-model.json"):
            with self.subTest(file=name):
                chk = subprocess.run(
                    [sys.executable, str(SCRIPT), str(parcel / name), "check"],
                    capture_output=True, text=True, cwd=self.work, env=self.env,
                )
                self.assertEqual((chk.returncode, chk.stdout.strip()), (0, "ok"), chk.stdout + chk.stderr)


SCENE_SCRIPTS = str(SCRIPT.parent.parent / "skills" / "change" / "scripts")
TITLE_HEIGHT, TITLE_CHAR_WIDTH, TITLE_INDENT = 40, 9, 16
CONTEXT_COUNTS = (8, 3, 1)


def context_model(count):
    doc = model()
    doc["externals"] = doc["externals"][:count]
    return doc


def box(node, nodes):
    x, y = centre(node, nodes)
    return x - node["size"]["width"] / 2, y - node["size"]["height"] / 2, node["size"]["width"], node["size"]["height"]


def side_of(end, nodes):
    if end["anchor"]:
        return end["anchor"]["side"]
    return next((p["side"] for p in nodes[end["nodeId"]]["ports"] if p["id"] == end["portId"]), None)


class ContextDrawing:
    """The layout facts of the context drawing. A subclass says which converter writes the scene."""

    def drawn(self, count):
        raise NotImplementedError

    def parts(self, count):
        scene, nodes = self.drawn(count)
        core = next(n for n in nodes.values() if n["content"].get("label") == "SHOP")
        externals = [n for n in nodes.values() if n["content"].get("label", "").startswith("EXT ")]
        core_x = centre(core, nodes)[0]
        left = [n for n in externals if centre(n, nodes)[0] < core_x]
        right = [n for n in externals if centre(n, nodes)[0] > core_x]
        return scene, nodes, core, externals, left, right

    def test_the_system_box_sits_in_a_frame_labelled_the_system(self):
        for count in CONTEXT_COUNTS:
            _, nodes, core, _, _, _ = self.parts(count)
            with self.subTest(externals=count):
                frame = nodes[core["parentId"]]
                self.assertEqual((frame["kind"], frame["content"]["label"]), ("frame", "THE SYSTEM"))

    def test_the_system_box_is_centred_between_a_left_and_a_right_column(self):
        for count in (8, 3):
            _, nodes, core, externals, left, right = self.parts(count)
            with self.subTest(externals=count):
                self.assertTrue(left and right, (len(left), len(right)))
                columns = (centre(left[0], nodes)[0] + centre(right[0], nodes)[0]) / 2
                heights = [centre(n, nodes)[1] for n in externals]
                self.assertAlmostEqual(centre(core, nodes)[0], columns, delta=2)
                self.assertAlmostEqual(centre(core, nodes)[1], (min(heights) + max(heights)) / 2, delta=2)

    def test_the_externals_have_one_size_and_two_columns_that_differ_by_at_most_one(self):
        for count in CONTEXT_COUNTS:
            _, nodes, _, externals, left, right = self.parts(count)
            with self.subTest(externals=count):
                self.assertEqual(len(left) + len(right), count)
                self.assertLessEqual(abs(len(left) - len(right)), 1)
                self.assertEqual(len({(n["size"]["width"], n["size"]["height"]) for n in externals}), 1)
                self.assertLessEqual(len({centre(n, nodes)[0] for n in left}), 1)
                self.assertLessEqual(len({centre(n, nodes)[0] for n in right}), 1)

    def test_a_single_external_sits_level_with_the_system_box(self):
        _, nodes, core, externals, _, _ = self.parts(1)
        self.assertAlmostEqual(centre(externals[0], nodes)[1], centre(core, nodes)[1], delta=2)

    def test_no_box_overlaps_another_or_leaves_its_frame(self):
        import diagram_geometry
        for count in CONTEXT_COUNTS:
            scene, _, _, _, _, _ = self.parts(count)
            with self.subTest(externals=count):
                self.assertEqual(diagram_geometry.overlapping_nodes(scene), [])
                self.assertEqual(diagram_geometry.nodes_out_of_bounds(scene), [])

    def test_no_box_sits_in_the_title_of_its_frame(self):
        for count in CONTEXT_COUNTS:
            _, nodes, _, _, _, _ = self.parts(count)
            for frame in (n for n in nodes.values() if n["kind"] == "frame"):
                fx, fy, _, _ = box(frame, nodes)
                title_width = TITLE_INDENT + TITLE_CHAR_WIDTH * len(frame["content"]["label"])
                for n in (n for n in nodes.values() if n["parentId"] == frame["id"]):
                    x, y, w, h = box(n, nodes)
                    with self.subTest(externals=count, title=frame["content"]["label"], node=n["id"]):
                        self.assertFalse(x < fx + title_width and x + w > fx and y < fy + TITLE_HEIGHT and y + h > fy)

    def test_each_external_has_one_arrow_in_and_one_arrow_out(self):
        for count in CONTEXT_COUNTS:
            scene, _, _, externals, _, _ = self.parts(count)
            connectors = scene["pages"][0]["connectors"]
            for n in externals:
                with self.subTest(externals=count, node=n["id"]):
                    self.assertEqual(sum(c["source"]["nodeId"] == n["id"] for c in connectors), 1)
                    self.assertEqual(sum(c["target"]["nodeId"] == n["id"] for c in connectors), 1)

    def test_each_arrow_joins_the_sides_that_face_each_other(self):
        for count in CONTEXT_COUNTS:
            scene, nodes, _, _, _, _ = self.parts(count)
            for c in scene["pages"][0]["connectors"]:
                source, target = nodes[c["source"]["nodeId"]], nodes[c["target"]["nodeId"]]
                faces = ("right", "left") if centre(source, nodes)[0] < centre(target, nodes)[0] else ("left", "right")
                with self.subTest(externals=count, arrow=c["id"]):
                    self.assertEqual((side_of(c["source"], nodes), side_of(c["target"], nodes)), faces)


class ContextDrawingWorkFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = os.path.join(self.tmp, "work")
        os.makedirs(self.work)
        self.env = {k: v for k, v in os.environ.items() if k != "PRD_VIEWER"}
        sys.path.insert(0, SCENE_SCRIPTS)

    def model_file(self, count):
        path = os.path.join(self.tmp, f"model-{count}.json")
        with open(path, "w") as f:
            json.dump(context_model(count), f)
        return path

    def context_dsl(self, count):
        done = subprocess.run([sys.executable, str(SCRIPT), self.model_file(count), "context"], capture_output=True, text=True,
                              cwd=self.work, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout


class ContextDrawingOnTheBuiltInConverter(ContextDrawing, ContextDrawingWorkFolder):
    def drawn(self, count):
        out_dir = os.path.join(self.work, f"drawn-{count}")
        done = subprocess.run([sys.executable, str(SCRIPT), self.model_file(count), "context", "--viewer", "none", "--out-dir", out_dir],
                              capture_output=True, text=True, cwd=self.work, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(done.stdout.split()[0]) as f:
            scene = json.load(f)
        return scene, {n["id"]: n for n in scene["pages"][0]["nodes"]}


@unittest.skipUnless(shutil.which("npx"), "npx is not on the path, so the OpenFlowKit command line cannot draw")
class ContextDrawingOnTheOpenFlowKitTool(ContextDrawing, ContextDrawingWorkFolder):
    def drawn(self, count):
        import stage_contract
        here = os.getcwd()
        os.chdir(self.work)
        try:
            scene = stage_contract.scene_from_ofk([("Context", self.context_dsl(count))], "Context")
        finally:
            os.chdir(here)
        return scene, {n["id"]: n for n in scene["pages"][0]["nodes"]}

    def test_validate_prints_no_warning_for_the_context_drawing(self):
        for count in CONTEXT_COUNTS:
            src = os.path.join(self.work, f"context-{count}.ofk")
            with open(src, "w") as f:
                f.write(self.context_dsl(count))
            done = subprocess.run(["npx", "-y", "openflowkit", "validate", src], capture_output=True, text=True, cwd=self.work)
            with self.subTest(externals=count):
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertNotIn("warning", (done.stdout + done.stderr).lower())


if __name__ == "__main__":
    unittest.main()
