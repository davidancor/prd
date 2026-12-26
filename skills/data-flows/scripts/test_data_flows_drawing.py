"""Level-0 drawing and DF.DRAW tests for data_flows.py. Run: python3 test_data_flows_drawing.py"""
import json
import os
import re
import shutil
import subprocess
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

import diagram_adapters as ADAPTERS  # noqa: E402
import diagram_geometry as GEOMETRY  # noqa: E402
from test_data_flows_contract import (  # noqa: E402
    COPY_NAME,
    SCRIPT,
    SPEC,
    ContractCase,
    dump,
    flow,
    load,
    run,
)

NPX = shutil.which("npx")
STORE_SPEC_DRAWING = {"stores": [{"id": "st_pg", "name": "Postgres"}],
                      "store_edges": [{"from": "P.1", "to": "st_pg", "label": "reads", "dir": "both"}]}
LABEL_PX = 7


def example_spec():
    for root, _, files in os.walk(os.path.join(SKILL, "examples")):
        if "data-flows-spec.json" in files:
            return os.path.join(root, "data-flows-spec.json")
    return None


def build_level0(root, spec_path):
    out = os.path.join(root, "built-" + str(abs(hash(spec_path))))
    rc, so, se = run(SCRIPT, "build", "--spec", spec_path, "--out", out)
    assert rc in (0, 1), (rc, so, se)
    return os.path.join(out, "ofk", "level0.ofk")


def openflowkit(*args):
    return subprocess.run([NPX, "-y", "openflowkit", *args], capture_output=True, text=True, timeout=300)


def real_scene(dsl_path, root):
    out = os.path.join(root, os.path.basename(os.path.dirname(os.path.dirname(dsl_path))) + ".openflow.json")
    done = openflowkit("convert", dsl_path, "-o", out)
    assert done.returncode == 0, done.stdout + done.stderr
    return load(out)


class LevelZeroDrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        dump(os.path.join(cls.tmp, "fixture-spec.json"), SPEC)
        cls.drawings = {"fixture": build_level0(cls.tmp, os.path.join(cls.tmp, "fixture-spec.json"))}
        if example_spec():
            cls.drawings["example"] = build_level0(cls.tmp, example_spec())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def dsl(self, name):
        with open(self.drawings[name]) as f:
            return f.read()

    def built_in_scene(self, name):
        return ADAPTERS.scene_from_graphs([("Level 0", ADAPTERS.parse_dsl(self.dsl(name)))], "level 0")

    def test_the_level_0_dsl_pins_every_process_external_and_store(self):
        for name in self.drawings:
            lines = [l.strip() for l in self.dsl(name).splitlines() if re.match(r"\s*\w+ = \"", l) and not l.strip().startswith("group")]
            with self.subTest(name):
                self.assertGreater(len(lines), 3)
                self.assertEqual([l for l in lines if "pin:" not in l], [])

    def test_the_level_0_dsl_names_both_port_sides_of_every_edge(self):
        for name in self.drawings:
            edges = [l for l in self.dsl(name).splitlines() if re.search(r"\s<?->\s", l)]
            with self.subTest(name):
                self.assertGreater(len(edges), 3)
                self.assertEqual([l for l in edges if not re.search(r"\[[^\]]*from:\s*\w+[^\]]*to:\s*\w+[^\]]*\]\s*$", l)], [])

    def test_the_built_in_converter_draws_level_0_with_no_overlap_and_inside_the_canvas(self):
        for name in self.drawings:
            with self.subTest(name):
                self.assertEqual(GEOMETRY.check_geometry(self.built_in_scene(name)), [])

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_openflowkit_validate_prints_no_diagnostic_and_no_loss_for_level_0(self):
        for name, path in self.drawings.items():
            done = openflowkit("validate", path, "--json")
            with self.subTest(name):
                result = json.loads(done.stdout)
                self.assertEqual((done.returncode, result["diagnostics"], result["losses"]), (0, [], []))

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_the_openflowkit_scene_of_level_0_has_no_overlap_and_stays_inside_the_canvas(self):
        for name, path in self.drawings.items():
            with self.subTest(name):
                self.assertEqual(GEOMETRY.check_geometry(real_scene(path, self.tmp)), [])

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_every_arrow_of_the_openflowkit_scene_leaves_and_enters_on_a_named_side(self):
        for name, path in self.drawings.items():
            loose = [c["id"] for c in real_scene(path, self.tmp)["pages"][0]["connectors"]
                     if not all(end["portId"] or (end["anchor"] or {}).get("side") for end in (c["source"], c["target"]))]
            with self.subTest(name):
                self.assertEqual(loose, [])


class DrawingCheckTests(ContractCase):
    def drawn(self, spec_path, viewer="none"):
        folder = self.p.copy()
        self.p.n += 1
        scene_path = os.path.join(self.tmp, f"draw-{self.p.n}", "data-flows-20261204T000000Z.openflow.json")
        os.makedirs(os.path.dirname(scene_path))
        rc, out, err = run(SCRIPT, "draw", "--copy", folder, "--spec", spec_path, "--viewer", viewer, "--out", scene_path)
        self.assertEqual(rc, 0, out + err)
        return folder, scene_path, load(scene_path)

    def draw_rule(self, folder, scene, spec_path):
        self.p.n += 1
        scene_path = os.path.join(self.tmp, f"scene-{self.p.n}.json")
        dump(scene_path, scene)
        report = os.path.join(self.tmp, f"draw-report-{self.p.n}.json")
        r = subprocess.run([sys.executable, "-B", SCRIPT, "check", "--copy", folder, "--report", report, "--spec", spec_path,
                            "--drawing", scene_path], capture_output=True, text=True)
        self.assertTrue(os.path.exists(report), r.stdout + r.stderr)
        return next((x for x in load(report)["rules"] if x["rule_id"] == "DF.DRAW"), None)

    def store_spec(self):
        return self.p.spec(lambda s: s.update(drawing=STORE_SPEC_DRAWING))

    @staticmethod
    def node(scene, label_start):
        return next(n for n in scene["pages"][0]["nodes"] if n["content"].get("label", "").startswith(label_start))

    def test_the_mermaid_file_of_level_0_holds_the_flow_ids_alone_on_every_arrow_label(self):
        _, scene_path, _ = self.drawn(self.p.spec_path, viewer="mermaid")
        with open(scene_path[:-len(".openflow.json")] + ".mmd") as f:
            text = f.read()
        labels = re.findall(r'-->\|"([^"]*)"\|', text)
        self.assertGreater(len(labels), 3)
        self.assertEqual([l for l in labels if "[from:" in l or "#quot;" in l or '"' in l], [])
        self.assertIn("DE 01", labels)

    def test_the_drawing_of_a_built_copy_passes_the_drawing_rule(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual((rule["status"], rule["class"], rule["evidence"]), ("pass", "stage", []))

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_the_openflowkit_drawing_of_a_built_copy_passes_the_drawing_rule(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec, viewer="openflowkit")
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual((rule["status"], rule["evidence"]), ("pass", []))

    def test_a_process_drawn_as_a_rectangle_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "P.2")["content"]["shape"] = "rectangle"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("P.2" in e for e in rule["evidence"]), rule["evidence"])

    def test_an_external_drawn_as_an_ellipse_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "EXT.01")["content"]["shape"] = "ellipse"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("EXT.01" in e for e in rule["evidence"]), rule["evidence"])

    def test_a_data_store_that_is_not_a_cylinder_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "Postgres")["content"]["shape"] = "rectangle"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("Postgres" in e for e in rule["evidence"]), rule["evidence"])

    def test_a_declared_data_store_missing_from_the_drawing_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        gone = self.node(scene, "Postgres")["id"]
        scene["pages"][0]["nodes"] = [n for n in scene["pages"][0]["nodes"] if n["id"] != gone]
        scene["pages"][0]["connectors"] = [c for c in scene["pages"][0]["connectors"] if gone not in (c["source"]["nodeId"], c["target"]["nodeId"])]
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("Postgres" in e for e in rule["evidence"]), rule["evidence"])

    def test_an_external_with_no_arrow_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        orphan = self.node(scene, "EXT.02")["id"]
        scene["pages"][0]["connectors"] = [c for c in scene["pages"][0]["connectors"] if orphan not in (c["source"]["nodeId"], c["target"]["nodeId"])]
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("EXT.02" in e for e in rule["evidence"]), rule["evidence"])

    def test_an_arrow_labelled_with_prose_fails_and_names_the_arrow(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        arrow = next(c for c in scene["pages"][0]["connectors"] if c["labels"] and c["labels"][0]["text"].startswith("DE "))
        arrow["labels"][0]["text"] = "The gateway hands the validated goal rows to the agent so that it can write the next draft for the owner"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any(arrow["id"] in e for e in rule["evidence"]), rule["evidence"])

    def test_two_nodes_of_one_group_that_overlap_fail_and_name_both(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        one, two = self.node(scene, "P.1"), self.node(scene, "P.2")
        two["transform"]["translation"] = dict(one["transform"]["translation"])
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any(one["id"] in e and two["id"] in e for e in rule["evidence"]), rule["evidence"])

    def test_two_arrows_whose_labels_sit_on_each_other_fail_and_name_both(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        arrow = next(c for c in scene["pages"][0]["connectors"] if c["labels"])
        twin = json.loads(json.dumps(arrow))
        twin["id"] = "twin-of-" + arrow["id"]
        scene["pages"][0]["connectors"].append(twin)
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any(arrow["id"] in e and twin["id"] in e for e in rule["evidence"]), rule["evidence"])

    def test_a_process_label_wider_than_its_shape_fails_and_names_the_process(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "P.2")["size"]["width"] = 40
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("P.2" in e for e in rule["evidence"]), rule["evidence"])

    def test_a_data_store_label_wider_than_its_shape_fails_and_names_the_store(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "Postgres")["size"]["width"] = 30
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("Postgres" in e for e in rule["evidence"]), rule["evidence"])


def dense_spec():
    groups = {"P.2": "Agents", "P.3": "Agents", "P.4": "Agents"}
    names = {"P.1": "Gateway", "P.2": "Planner Agent", "P.3": "Writer Agent", "P.4": "Review Agent", "P.5": "Model proxy",
             "P.6": "Nightly scheduler that wakes every tenant job in order and records its result"}
    externals = [("EXT.01", "Owner", "person"), ("EXT.02", "Approver", "person"), ("EXT.03", "Operator", "person"),
                 ("EXT.04", "Mail system", None), ("EXT.05", "Billing service", None), ("EXT.06", "Calendar service", None),
                 ("EXT.07", "Search index and the public web pages that it keeps up to date", None), ("EXT.08", "Chat service", None)]
    pairs = [("EXT.02", "P.1"), ("P.1", "EXT.02"), ("EXT.03", "P.1"), ("P.1", "EXT.03"), ("P.1", "P.3"), ("P.3", "P.1"),
             ("P.1", "P.4"), ("P.4", "P.1"), ("P.2", "P.5"), ("P.3", "P.5"), ("P.4", "P.5"), ("P.5", "EXT.07"), ("EXT.07", "P.2"),
             ("P.6", "P.1"), ("P.1", "EXT.04"), ("P.1", "EXT.05"), ("EXT.05", "P.1"), ("P.6", "EXT.06"), ("EXT.06", "P.6"),
             ("EXT.08", "P.1")]
    flows = [dict(f) for f in SPEC["flows"][:4]]
    for n, (source, sink) in enumerate(pairs, 5):
        flows.append(flow((n, f"Flow {n}"), (source, sink, "background_async", ["1"])))
    repeats = [("EXT.01", "P.1"), ("P.1", "EXT.01")] + pairs[:6] + [("P.6", "P.1")]
    for n, (source, sink) in enumerate(repeats * 7, len(flows) + 1):
        flows.append(flow((n, f"Flow {n}"), (source, sink, "background_async", ["1"])))
    drawing = {"stores": [{"id": "st_main", "name": "Main database"}, {"id": "st_files", "name": "File storage"}],
               "store_edges": [{"from": "P.1", "to": "st_main", "label": "every row", "dir": "both"},
                               {"from": "P.1", "to": "st_files", "label": "files", "dir": "both"},
                               {"from": "st_main", "to": "P.5", "label": "keys"}],
               "fan_in": [{"group": "Agents", "to": "P.5", "label": "every worker job start"}]}
    return {**SPEC, "flows": flows, "drawing": drawing,
            "processes": [{"id": k, "name": v, **({"group": groups[k]} if k in groups else {})} for k, v in names.items()],
            "externals": [{"id": i, "name": n, **({"kind": k} if k else {})} for i, n, k in externals]}


def drawn_level0(root, spec, target):
    """Build spec, make a copy folder of it as merge.py does, and run draw."""
    name, viewer = target
    work = os.path.join(root, f"{name}-{viewer}")
    spec_path = os.path.join(work, "spec.json")
    dump(spec_path, spec)
    rc, out, err = run(SCRIPT, "build", "--spec", spec_path, "--out", os.path.join(work, "built"))
    assert rc == 0 and "VERDICT PASS" in out, (rc, out, err)
    doc = load(os.path.join(work, "built", "data-flows-v1.json"))
    folder = os.path.join(work, "copy")
    dump(os.path.join(folder, COPY_NAME), doc)
    dump(os.path.join(folder, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "change_records": []})
    scene_path = os.path.join(work, "data-flows-20261204T000000Z.openflow.json")
    rc, out, err = run(SCRIPT, "draw", "--copy", folder, "--spec", spec_path, "--viewer", viewer, "--out", scene_path)
    assert rc == 0, (out, err)
    return types.SimpleNamespace(doc=doc, path=scene_path, scene=load(scene_path), folder=folder, spec=spec_path)


def svg_of_scene(scene_path):
    """The SVG that the OpenFlowKit tool exports from the scene file that draw wrote."""
    done = openflowkit("op", "export", "--doc", scene_path, "--args", '{"format":"svg"}')
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)["output"]["files"][0]["text"]


def svg_label_boxes(svg):
    """{connector id: (x, y, width, height)} of the box that the tool draws behind each arrow label."""
    boxes = {}
    for m in re.finditer(r'<g data-connector-id="([^"]+)">(.*?)</g>', svg, re.S):
        box = re.search(r'<path[^>]*/><rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="([\d.]+)"', m.group(2))
        if box:
            boxes[m.group(1).replace("&gt;", ">")] = tuple(float(v) for v in box.groups())
    return boxes


def de_numbers(text):
    """The DE numbers that an arrow label names, with a-b and `a to b` read as runs. Returns a set of ints."""
    found = set()
    for first, last in re.findall(r"(\d+)\s*(?:-|to)\s*(\d+)", text):
        found.update(range(int(first), int(last) + 1))
    return found | {int(n) for n in re.findall(r"\d+", re.sub(r"(\d+)\s*(?:-|to)\s*(\d+)", "", text))}


class LevelZeroReadableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.drawings = {}
        for viewer in ("none", "openflowkit") if NPX else ("none",):
            for name, spec in (("fixture", SPEC), ("dense", dense_spec())):
                cls.drawings[(name, viewer)] = drawn_level0(cls.tmp, spec, (name, viewer))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    @staticmethod
    def labels(scene):
        return {n["id"]: n["content"].get("label", "") for n in scene["pages"][0]["nodes"]}

    def test_every_ellipse_and_cylinder_is_wide_enough_for_its_label(self):
        for key, drawn in self.drawings.items():
            narrow = [n["content"]["label"] for n in drawn.scene["pages"][0]["nodes"]
                      if n["content"].get("shape") in ("ellipse", "cylinder") and n["size"]["width"] < LABEL_PX * len(n["content"]["label"])]
            with self.subTest(key):
                self.assertEqual(narrow, [])

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_no_two_arrow_labels_overlap_in_the_openflowkit_export(self):
        for key, drawn in self.drawings.items():
            if key[1] != "openflowkit":
                continue
            boxes = sorted(svg_label_boxes(svg_of_scene(drawn.path)).items())
            hits = [(a, b) for i, (a, (x1, y1, w1, h1)) in enumerate(boxes) for b, (x2, y2, w2, h2) in boxes[i + 1:]
                    if x1 < x2 + w2 and x2 < x1 + w1 and y1 < y2 + h2 and y2 < y1 + h1]
            with self.subTest(key):
                self.assertEqual(hits, [])

    def test_the_drawing_rule_passes_on_a_drawing_the_builder_laid_out(self):
        for key, drawn in self.drawings.items():
            report = os.path.join(self.tmp, f"report-{key[0]}-{key[1]}.json")
            run(SCRIPT, "check", "--copy", drawn.folder, "--spec", drawn.spec, "--drawing", drawn.path, "--report", report)
            rule = next(r for r in load(report)["rules"] if r["rule_id"] == "DF.DRAW")
            with self.subTest(key):
                self.assertEqual((rule["status"], rule["evidence"]), ("pass", []))


if __name__ == "__main__":
    unittest.main()
