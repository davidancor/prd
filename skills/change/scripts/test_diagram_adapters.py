"""Tests for diagram_adapters.py: the DSL reader, the scene, the four viewer writers, a custom command and the viewer choice.

The end to end tests run each of the 13 drawing stages with a PATH that holds no npx.
"""
import concurrent.futures
import glob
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
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import diagram_adapters as A  # noqa: E402
import gate  # noqa: E402
import stage_contract as SC  # noqa: E402

DSL_FILES = sorted(glob.glob(os.path.join(HERE, "fixtures", "dsl", "*.ofk")))
E2E = os.path.join(HERE, "fixtures", "e2e")
FILE_VIEWERS = ("mermaid", "plantuml", "drawio", "excalidraw")


def read(path):
    with open(path) as f:
        return f.read()


def sample(name):
    return A.parse_dsl(read(os.path.join(HERE, "fixtures", "dsl", name + ".ofk")))


def sample_pages():
    return [(os.path.basename(p)[:-4], A.parse_dsl(read(p))) for p in DSL_FILES]


def node(graph, node_id):
    return next(n for n in graph["nodes"] if n["id"] == node_id)


class Parser(unittest.TestCase):
    def test_all_11_samples_parse_into_a_closed_graph(self):
        self.assertEqual(len(DSL_FILES), 11)
        for path in DSL_FILES:
            with self.subTest(os.path.basename(path)):
                g = A.parse_dsl(read(path))
                self.assertEqual(sorted(g), ["direction", "edges", "family", "nodes", "source", "title"])
                ids = [n["id"] for n in g["nodes"]]
                self.assertTrue(ids)
                self.assertEqual(len(ids), len(set(ids)))
                for n in g["nodes"]:
                    self.assertTrue({"id", "label", "color", "shape", "parent"} <= set(n))
                    self.assertTrue(n["parent"] is None or n["parent"] in ids)
                for e in g["edges"]:
                    self.assertTrue({"id", "from", "to", "label"} <= set(e))
                    self.assertIn(e["from"], ids)
                    self.assertIn(e["to"], ids)

    def test_the_class_sample_keeps_members_and_multiplicities(self):
        g = sample("class-model")
        self.assertEqual(g["family"], "class")
        booking = node(g, "cl_02")
        self.assertEqual(booking["label"], "CL.02 Booking")
        self.assertEqual(booking["attributes"][0], "+AT.02.01 bike_model: Text")
        self.assertEqual(booking["methods"], ["+OP.02.01 Book the repair(): C1.1"])
        first = g["edges"][0]
        self.assertEqual((first["from"], first["to"], first["from_mult"], first["to_mult"], first["label"]),
                         ("cl_02", "cl_01", "*", "1", "AS.01 customer"))

    def test_the_schema_sample_keeps_columns_and_groups(self):
        g = sample("data-schema")
        self.assertEqual(g["family"], "erd")
        self.assertEqual(node(g, "db-shop")["shape"], "group")
        table = node(g, "tb_04")
        self.assertEqual(table["parent"], "db-shop")
        self.assertEqual(table["fields"][0], {"name": "CO.04.01 id", "type": "serial", "flags": ["pk", "not-null"]})
        self.assertEqual({e["op"] for e in g["edges"]}, {"}o--||", "}o--o|", "}o..o|"})

    def test_a_pin_keeps_its_comma_and_the_size_words_are_numbers(self):
        h0 = node(sample("fmea"), "h0")
        self.assertEqual((h0["x"], h0["y"], h0["width"], h0["height"], h0["color"]), (16, 60, 350, 65, "#d7e0eb"))

    def test_forms_the_samples_lack(self):
        g = A.parse_dsl('''%% ofk 1
flowchart right
title: Forms
icons: off
appearance: paper

group outer = "Outer" [outline] {
  group "Inner one" [blue] {
    a = "A \\"quoted\\" word, \\u00e9" [circle, bold, rank: 2]
    b = "B" [cylinder, #e0e0e0, pin: 10,20, width: 99, height: 40]
  }
  c = "C" [person, green]
}
"Loose node" [rounded, yellow]
a -> b : "go"
b --> c : words with no quotes
c <-> a
loose-node -> a : "x"
''')
        a, b = node(g, "a"), node(g, "b")
        self.assertEqual((a["label"], a["shape"], a["flags"], a["rank"], a["parent"]), ('A "quoted" word, é', "circle", ["bold"], 2, "inner-one"))
        self.assertEqual((b["shape"], b["color"], b["x"], b["y"], b["width"], b["height"]), ("cylinder", "#e0e0e0", 10, 20, 99, 40))
        self.assertEqual((node(g, "inner-one")["parent"], node(g, "inner-one")["color"], node(g, "c")["parent"]), ("outer", "blue", "outer"))
        self.assertEqual((node(g, "loose-node")["parent"], node(g, "loose-node")["shape"]), (None, "rounded"))
        self.assertEqual([(e["op"], e["label"]) for e in g["edges"]], [("->", "go"), ("-->", "words with no quotes"), ("<->", ""), ("->", "x")])
        self.assertEqual(g["title"], "Forms")

    def test_class_operators_with_both_ends_in_either_order(self):
        g = A.parse_dsl('class\ntitle: T\nx = X Base {\n  +AT.1 id: Text\n  ---\n  +OP.1 run(): C1\n}\ny = "Y Leaf"\nz = Z Note\n'
                        'y "1" <|-- "*" x : generalizes\nx *-- z\nz o-- y\n')
        self.assertEqual([(e["from"], e["op"], e["to"]) for e in g["edges"]], [("y", "<|--", "x"), ("x", "*--", "z"), ("z", "o--", "y")])
        self.assertEqual((g["edges"][0]["from_mult"], g["edges"][0]["to_mult"]), ("1", "*"))
        self.assertEqual((node(g, "x")["attributes"], node(g, "x")["methods"]), (["+AT.1 id: Text"], ["+OP.1 run(): C1"]))
        self.assertEqual((node(g, "y")["label"], node(g, "z")["label"]), ("Y Leaf", "Z Note"))

    def test_an_entity_with_no_columns_and_a_nullable_one(self):
        g = A.parse_dsl('erd\ngroup "DB" {\nt1 = "T1" {\n  "id" "int" pk not-null\n  "ref" "int" fk null\n}\n}\nt2 = "T2" {\n}\n'
                        't1 }o--|| t2 : "has"\nt2 ||--|| t1\n')
        self.assertEqual(node(g, "t1")["fields"][1]["flags"], ["fk", "null"])
        self.assertNotIn("fields", node(g, "t2"))
        self.assertEqual([e["op"] for e in g["edges"]], ["}o--||", "||--||"])

    def test_the_view_script_forms_parse(self):
        g = A.parse_dsl('flowchart right\ntitle: Context\nicons: off\ncore = "SHOP" [rounded, bold, blue]\nx00 = "Ext" [person]\n'
                        'group "Included everywhere" [yellow] {\n  "Log in, always" [rounded, yellow]\n}\nx00 --> core : sends data\n')
        self.assertEqual((node(g, "core")["flags"], node(g, "core")["color"], node(g, "x00")["shape"]), (["bold"], "blue", "person"))
        self.assertEqual(node(g, "log-in-always")["parent"], "included-everywhere")

    def test_an_unknown_line_is_bad_input_with_its_number_and_text(self):
        with self.assertRaises(SC.BadInput) as raised:
            A.parse_dsl('flowchart right\na = "A"\nthis is not DSL\nb = "B"\n')
        self.assertIn("line 3", str(raised.exception))
        self.assertIn("this is not DSL", str(raised.exception))

    def test_lines_the_grammar_refuses(self):
        for why, text, word in [
            ("no header", 'a = "A"\n', "header"),
            ("empty text", "", "header"),
            ("second header", "flowchart right\nclass\n", "second header"),
            ("undeclared edge end", 'flowchart right\na = "A"\na -> ghost\n', "ghost"),
            ("group never closed", 'flowchart right\ngroup g = "G" {\n  a = "A"\n', "never closed"),
            ("close with no group", 'flowchart right\n}\n', "no open group"),
            ("repeated id", 'flowchart right\na = "A"\na = "B"\n', "already declared"),
            ("unknown attribute", 'flowchart right\na = "A" [blob]\n', "blob"),
            ("bad number", 'flowchart right\na = "A" [width: wide]\n', "wide"),
            ("bare label in a flowchart", 'flowchart right\na = A\n', "line 2"),
            ("class body line", 'class\nx = X {\n  not a member\n}\n', "member"),
            ("entity body line", 'erd\nt = "T" {\n  "id" "int" sideways\n}\n', "entity body"),
            ("unknown operator", 'flowchart right\na = "A"\nb = "B"\na ~~ b\n', "a ~~ b"),
        ]:
            with self.subTest(why), self.assertRaises(SC.BadInput) as raised:
                A.parse_dsl(text)
            self.assertIn(word, str(raised.exception))


class Layout(unittest.TestCase):
    def test_the_scene_has_the_keys_of_a_convert_scene(self):
        pages = [("One", sample("data-flows")), ("Two", sample("ffbd"))]
        scene = A.scene_from_graphs(pages, "Probe")
        self.assertEqual((scene["format"], scene["schemaVersion"], scene["name"]), ("openflowkit.scene", 1, "Probe"))
        for key in ("id", "createdAt", "updatedAt", "pages", "metadata", "extensions"):
            self.assertIn(key, scene)
        self.assertEqual([p["id"] for p in scene["pages"]], [f"{scene['id']}:page-1", f"{scene['id']}:page-2"])
        self.assertEqual([p["name"] for p in scene["pages"]], ["One", "Two"])
        for page in scene["pages"]:
            for key in ("id", "name", "diagramKind", "layers", "nodes", "connectors"):
                self.assertIn(key, page)
        self.assertEqual(sum(1 for n in scene["pages"][0]["nodes"] if n["parentId"] is None), 1)

    def test_nothing_to_draw_is_bad_input(self):
        for call in (lambda: A.scene_from_graphs([], "x"), lambda: A.to_mermaid([]), lambda: A.to_drawio([])):
            with self.assertRaises(SC.BadInput):
                call()

    def test_the_scene_exposes_top_frame_source_node_ids_and_connectors(self):
        for name, graph in sample_pages():
            scene = A.scene_from_graphs([(name, graph)], name)
            page = scene["pages"][0]
            root = next(n for n in page["nodes"] if n["parentId"] is None)
            node_ids = {n["id"] for n in page["nodes"]}
            with self.subTest(name):
                self.assertEqual(root["kind"], "frame")
                self.assertEqual(root["metadata"]["dsl"]["source"], graph["source"])
                for n in graph["nodes"]:
                    self.assertIn(n["id"], node_ids)
                for c in page["connectors"]:
                    self.assertIn(c["source"]["nodeId"], node_ids)
                    self.assertIn(c["target"]["nodeId"], node_ids)

    def test_person_shape_emits_architecture_kind_and_root_frame_keeps_dsl_source(self):
        dsl = 'flowchart right\ntitle: Actors\nactor1 = "Rider" [person]\nuc1 = "1. Book" [rounded]\nactor1 -> uc1\n'
        graph = A.parse_dsl(dsl)
        self.assertEqual(graph["source"], dsl)
        page = A.scene_from_graphs([("Actors", graph)], "Actors")["pages"][0]
        root = next(n for n in page["nodes"] if n["parentId"] is None)
        self.assertEqual(root["metadata"]["dsl"]["source"], dsl)
        actor = next(n for n in page["nodes"] if n["id"] == "actor1")
        uc = next(n for n in page["nodes"] if n["id"] == "uc1")
        self.assertEqual(actor["kind"], "architecture")
        self.assertEqual(uc["kind"], "process")

    def test_positions_are_not_all_zero_and_no_two_siblings_overlap(self):
        for name, graph in sample_pages():
            page = A.scene_from_graphs([(name, graph)], name)["pages"][0]
            by_parent = {}
            for n in page["nodes"]:
                if n["parentId"] is not None:
                    by_parent.setdefault(n["parentId"], []).append(n)
            with self.subTest(name):
                places = {(n["transform"]["translation"]["x"], n["transform"]["translation"]["y"]) for n in page["nodes"] if n["parentId"]}
                if len(graph["nodes"]) > 1:
                    self.assertGreater(len(places), 1)
                for siblings in by_parent.values():
                    boxes = [(n["transform"]["translation"]["x"], n["transform"]["translation"]["y"], n["size"]["width"], n["size"]["height"]) for n in siblings]
                    for i, a in enumerate(boxes):
                        for b in boxes[i + 1:]:
                            self.assertFalse(a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3], (a, b))

    def test_children_sit_inside_their_group_and_the_frame_holds_every_box(self):
        for name in ("data-flows", "data-schema", "house-of-quality", "requirements"):
            page = A.scene_from_graphs([(name, sample(name))], name)["pages"][0]
            by_id = {n["id"]: n for n in page["nodes"]}
            for n in page["nodes"]:
                if n["parentId"] is None:
                    continue
                parent, t = by_id[n["parentId"]], n["transform"]["translation"]
                with self.subTest(name, node=n["id"]):
                    self.assertGreaterEqual(t["x"], 0)
                    self.assertGreaterEqual(t["y"], 0)
                    self.assertLessEqual(t["x"] + n["size"]["width"], parent["size"]["width"])
                    self.assertLessEqual(t["y"] + n["size"]["height"], parent["size"]["height"])

    def test_a_pin_sets_the_place_and_the_size(self):
        page = A.scene_from_graphs([("f", sample("fmea"))], "f")["pages"][0]
        h0 = next(n for n in page["nodes"] if n["id"] == "h0")
        self.assertEqual(h0["transform"]["translation"], {"x": 16, "y": 60})
        self.assertEqual(h0["size"], {"width": 350, "height": 65})

    def test_class_and_entity_nodes_carry_what_the_stage_scripts_read_back(self):
        page = A.scene_from_graphs([("c", sample("class-model"))], "c")["pages"][0]
        booking = next(n for n in page["nodes"] if n["id"] == "cl_02")
        self.assertEqual(booking["kind"], "class")
        self.assertEqual(booking["content"]["classMethods"], ["+OP.02.01 Book the repair(): C1.1"])
        self.assertEqual(page["connectors"][0]["labels"][0]["text"], "AS.01 customer")
        page = A.scene_from_graphs([("s", sample("data-schema"))], "s")["pages"][0]
        table = next(n for n in page["nodes"] if n["id"] == "tb_01")
        self.assertEqual((table["kind"], table["content"]["erFields"][0]), ("er_entity", {"name": "CO.01.01 id", "dataType": "serial", "isPrimaryKey": True, "isNotNull": True}))

    def test_a_cycle_does_not_stop_the_layout(self):
        g = A.parse_dsl('flowchart right\na = "A"\nb = "B"\nc = "C"\na -> b\nb -> c\nc -> a\nb -> b\n')
        page = A.scene_from_graphs([("cycle", g)], "cycle")["pages"][0]
        xs = {n["id"]: n["transform"]["translation"]["x"] for n in page["nodes"] if n["kind"] == "process"}
        self.assertLess(xs["a"], xs["b"])
        self.assertLess(xs["b"], xs["c"])


def mermaid_edge_lines(text):
    return [l for l in text.splitlines() if re.match(r"^\s*\S+ (-->|---|-\.->|-\.-|<-->)", l)]


class EdgeLabels(unittest.TestCase):
    def pages(self, edge_line):
        graph = A.parse_dsl(f'flowchart right\na = "A"\nb = "B"\n{edge_line}\n')
        return [("p", graph)]

    def shown(self, edge_line):
        pages = self.pages(edge_line)
        scene = A.scene_from_graphs(pages, "p")
        connector = scene["pages"][0]["connectors"][0]
        scene_label = connector["labels"][0]["text"] if connector["labels"] else ""
        (mermaid_edge,) = mermaid_edge_lines(A.to_mermaid(pages))
        mermaid_label = re.search(r'\|"([^"]*)"\|', mermaid_edge)
        return scene_label, mermaid_label.group(1) if mermaid_label else ""

    def test_a_quoted_label_before_an_attribute_list_shows_the_label_text_alone(self):
        self.assertEqual(self.shown('a -> b : "DE 01" [from: right, to: left]'), ("DE 01", "DE 01"))

    def test_an_attribute_list_with_no_label_gives_an_empty_label(self):
        self.assertEqual(self.shown("a -> b [from: right, to: left]"), ("", ""))

    def test_a_quoted_label_with_no_attribute_list_keeps_its_text(self):
        self.assertEqual(self.shown('a -> b : "DE 01"'), ("DE 01", "DE 01"))

    def test_an_unquoted_label_with_no_attribute_list_keeps_its_text(self):
        self.assertEqual(self.shown("a -> b : DE 01"), ("DE 01", "DE 01"))


class Emitters(unittest.TestCase):
    def test_mermaid_starts_with_flowchart_and_has_one_line_per_edge(self):
        for name, graph in sample_pages():
            text = A.to_mermaid([(name, graph)])
            with self.subTest(name):
                self.assertTrue(text.startswith("flowchart "))
                self.assertEqual(len(mermaid_edge_lines(text)), len(graph["edges"]))
                self.assertEqual(text.count("subgraph "), sum(1 for n in graph["nodes"] if n["shape"] == "group"))
                self.assertEqual(text.count("\n  end\n") + text.count("\n    end\n"), text.count("subgraph "))

    def test_plantuml_has_one_start_and_end_per_page(self):
        for name, graph in sample_pages():
            text = A.to_plantuml([(name, graph), (name, graph)])
            with self.subTest(name):
                self.assertEqual((text.count("@startuml"), text.count("@enduml")), (2, 2))
                self.assertTrue(text.startswith("@startuml") and text.rstrip().endswith("@enduml"))
                self.assertEqual(text.count(" as n"), 2 * len(graph["nodes"]))
                lines = text.splitlines()
                self.assertEqual(sum(1 for l in lines if l.endswith(" {")), sum(1 for l in lines if l.strip() == "}"))

    def test_drawio_is_xml_with_one_diagram_per_page_and_bound_edges(self):
        for name, graph in sample_pages():
            root = ET.fromstring(A.to_drawio([(name, graph), ("again", graph)]))
            with self.subTest(name):
                diagrams = root.findall("diagram")
                self.assertEqual([d.get("name") for d in diagrams], [name, "again"])
                for d in diagrams:
                    cells = d.findall(".//mxCell")
                    ids = [c.get("id") for c in cells]
                    self.assertEqual(len(ids), len(set(ids)))
                    vertices = {c.get("id") for c in cells if c.get("vertex")}
                    edges = [c for c in cells if c.get("edge")]
                    self.assertEqual((len(vertices), len(edges)), (len(graph["nodes"]), len(graph["edges"])))
                    for c in edges:
                        self.assertIn(c.get("source"), vertices)
                        self.assertIn(c.get("target"), vertices)
                    for c in cells:
                        if c.get("vertex"):
                            geo = c.find("mxGeometry")
                            self.assertTrue(all(float(geo.get(k)) >= 0 for k in ("x", "y", "width", "height")))
                            self.assertTrue(c.get("parent") in vertices or c.get("parent") == "1")

    def test_excalidraw_is_json_and_every_arrow_binds_to_existing_elements(self):
        for name, graph in sample_pages():
            doc = json.loads(A.to_excalidraw([(name, graph), ("again", graph)]))
            with self.subTest(name):
                self.assertEqual((doc["type"], doc["version"]), ("excalidraw", 2))
                ids = [e["id"] for e in doc["elements"]]
                self.assertEqual(len(ids), len(set(ids)))
                by_id = {e["id"]: e for e in doc["elements"]}
                arrows = [e for e in doc["elements"] if e["type"] == "arrow"]
                self.assertEqual(len(arrows), 2 * len(graph["edges"]))
                self.assertEqual(sum(1 for e in doc["elements"] if e["type"] == "rectangle"), 2 * len(graph["nodes"]))
                for arrow in arrows:
                    for end in ("startBinding", "endBinding"):
                        target = by_id[arrow[end]["elementId"]]
                        self.assertEqual(target["type"], "rectangle")
                        self.assertIn({"id": arrow["id"], "type": "arrow"}, target["boundElements"])
                for e in doc["elements"]:
                    if e.get("containerId"):
                        self.assertIn({"id": e["id"], "type": "text"}, by_id[e["containerId"]]["boundElements"])
                    for b in e["boundElements"]:
                        self.assertIn(b["id"], by_id)

    def test_pages_with_the_same_ids_stay_apart_in_every_file(self):
        g = sample("fmea")
        pages = [("First", g), ("Second", g)]
        mermaid = A.to_mermaid(pages)
        self.assertEqual(mermaid.count("subgraph p"), 2)
        self.assertEqual(len(re.findall(r"^\s+(p\dn\d+)\[", mermaid, re.M)), len(set(re.findall(r"^\s+(p\dn\d+)\[", mermaid, re.M))))
        ids = [e["id"] for e in json.loads(A.to_excalidraw(pages))["elements"]]
        self.assertEqual(len(ids), len(set(ids)))
        top = [e for e in json.loads(A.to_excalidraw(pages))["elements"] if e["id"] in ("p1-title", "p2-title")]
        self.assertGreater(top[1]["y"], top[0]["y"])

    def test_pinned_cells_keep_their_place_in_drawio_and_excalidraw(self):
        g = sample("fmea")
        h1 = next(c for c in ET.fromstring(A.to_drawio([("f", g)])).findall(".//mxCell") if c.get("value") == "Cause")
        self.assertEqual((h1.find("mxGeometry").get("x"), h1.find("mxGeometry").get("width")), ("386", "350"))
        rects = [e for e in json.loads(A.to_excalidraw([("f", g)]))["elements"] if e["type"] == "rectangle"]
        self.assertEqual({r["width"] for r in rects}, {350})

    def test_colours_reach_each_viewer(self):
        g = A.parse_dsl('flowchart right\na = "A" [blue]\nb = "B" [#12ab34]\na -> b\n')
        self.assertIn("style n1 fill:#dbeafe", A.to_mermaid([("c", g)]))
        self.assertIn('rectangle "A" as n1 #dbeafe', A.to_plantuml([("c", g)]))
        self.assertIn("fillColor=#12ab34", A.to_drawio([("c", g)]))
        self.assertIn("#dbeafe", A.to_excalidraw([("c", g)]))


NASTY = 'He said "hi" [x] {y} <b>&amp; --> end | #fff; 100% \\ back\nsecond line, ünï©ødé ✓ 漢字'


class Escapes(unittest.TestCase):
    def graph(self, family="flowchart"):
        box = lambda i, shape="rect", parent=None: {"id": i, "label": NASTY, "color": None, "shape": shape, "parent": parent, "line": 1}
        return {"family": family, "direction": "right", "title": NASTY, "nodes": [box("g", "group"), box("a", parent="g"), box("b")],
                "edges": [{"id": "e1", "from": "a", "to": "b", "label": NASTY, "op": "->", "line": 2},
                          {"id": "e2", "from": "b", "to": "b", "label": "", "op": "-->", "line": 3}]}

    def test_mermaid_labels_hold_no_quote_bracket_or_link_text(self):
        text = A.to_mermaid([("p", self.graph())])
        lines = text.splitlines()
        for line in lines:
            self.assertRegex(line, r'^(flowchart \w+|\s*%% .*|\s*subgraph \w+\["[^"]*"\]|\s*end|\s*\w+\["[^"]*"\]|\s*\w+ (-->|-\.->)(\|"[^"]*"\|)? \w+)$')
        self.assertEqual(len(mermaid_edge_lines(text)), 2)
        self.assertIn("#quot;hi#quot;", text)
        self.assertIn("<br/>second line", text)
        self.assertIn("ünï©ødé ✓ 漢字", text)

    def test_plantuml_labels_hold_no_quote_and_no_line_break(self):
        text = A.to_plantuml([("p", self.graph())])
        self.assertEqual(text.count("@enduml"), 1)
        for line in text.splitlines():
            self.assertRegex(line, r'^(@startuml|@enduml|title [^"\n]*|left to right direction|\s*(package|rectangle) "[^"\n]*" as n\d+( \{)?|\s*\}|n\d --> n\d( : [^\n]*)?|n\d \.\.> n\d)$')
        self.assertIn("He said 'hi'", text)
        self.assertIn("\\nsecond line", text)

    def test_drawio_values_round_trip_through_the_xml_reader(self):
        root = ET.fromstring(A.to_drawio([("p \"1\" <&>", self.graph())]))
        self.assertEqual(root.find("diagram").get("name"), 'p "1" <&>')
        values = [c.get("value") for c in root.findall(".//mxCell") if c.get("vertex") or c.get("edge")]
        self.assertEqual(values.count(NASTY), 4)

    def test_drawio_drops_control_characters_xml_cannot_hold(self):
        g = self.graph()
        g["nodes"][1]["label"] = "bell\x07 and null\x00 end"
        root = ET.fromstring(A.to_drawio([("p", g)]))
        self.assertIn("bell and null end", [c.get("value") for c in root.findall(".//mxCell")])

    def test_excalidraw_keeps_unicode_and_every_word(self):
        text = A.to_excalidraw([("p", self.graph())])
        doc = json.loads(text)
        bound = " ".join(e["text"] for e in doc["elements"] if e["type"] == "text")
        for word in ("hi", "[x]", "{y}", "<b>&amp;", "-->", "ünï©ødé", "漢字"):
            self.assertIn(word, bound)
        self.assertIn("漢字", text)

    def test_class_and_entity_graphs_with_nasty_text_still_emit(self):
        for family, shape in (("class", "class"), ("erd", "entity")):
            g = self.graph(family)
            for n in g["nodes"]:
                if n["shape"] == "rect":
                    n["shape"] = shape
                    n["attributes" if shape == "class" else "fields"] = ["+AT.1 x: {Text}"] if shape == "class" else [{"name": NASTY, "type": 'ty"pe', "flags": ["pk"]}]
            g["edges"][0].update(op="}o--||" if family == "erd" else "*--", from_mult='"*"')
            with self.subTest(family):
                ET.fromstring(A.to_drawio([("p", g)]))
                json.loads(A.to_excalidraw([("p", g)]))
                self.assertEqual(A.to_plantuml([("p", g)]).count("@enduml"), 1)
                self.assertTrue(A.to_mermaid([("p", g)]).startswith("flowchart"))


class Custom(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def command(self, body, name="convert_script"):
        script = os.path.join(self.tmp, name)
        with open(script, "w") as f:
            f.write(body)
        return f"{shlex.quote(sys.executable)} {shlex.quote(script)}"

    def test_the_command_reads_the_pages_on_stdin_and_writes_the_file_it_is_given(self):
        command = self.command("import json, sys\ndoc = json.load(sys.stdin)\n"
                               "open(sys.argv[1], 'w').write(json.dumps({'keys': sorted(doc), 'page': sorted(doc['pages'][0]), "
                               "'labels': [n['label'] for p in doc['pages'] for n in p['graph']['nodes']]}, ensure_ascii=False))\n")
        out = os.path.join(self.tmp, "out", "x.out")
        os.makedirs(os.path.dirname(out))
        g = A.parse_dsl('flowchart right\na = "caf\\u00e9"\n')
        A.run_custom(command, [("One", g), ("Two", g)], out)
        got = json.loads(read(out))
        self.assertEqual(got, {"keys": ["pages"], "page": ["graph", "name"], "labels": ["café", "café"]})

    def test_a_failing_command_a_silent_one_and_a_missing_one_are_bad_input(self):
        g = [("One", A.parse_dsl('flowchart right\na = "A"\n'))]
        out = os.path.join(self.tmp, "x.out")
        cases = [("exited 3", self.command("import sys\nsys.stderr.write('no good')\nsys.exit(3)\n", "fails_script")), ("wrote no file", self.command("pass\n", "silent_script")),
                 ("did not run", "no-such-command-anywhere"), ("empty", "   "), ("cannot be read", "python3 'unterminated")]
        for word, command in cases:
            with self.subTest(word), self.assertRaises(SC.BadInput) as raised:
                A.run_custom(command, g, out)
            self.assertIn(word, str(raised.exception))
        self.assertFalse(os.path.exists(out))


class Viewer(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("PRD_VIEWER", None)

    def settings(self, doc, folder=None):
        path = os.path.join(folder or self.tmp, A.SETTINGS_PATH)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc))

    def test_with_nothing_set_the_viewer_is_openflowkit(self):
        self.assertEqual(A.resolve_viewer(None, self.tmp), ("openflowkit", None))

    def test_the_settings_file_is_found_walking_up_from_the_folder(self):
        self.settings({"version": 1, "viewer": "drawio", "mode": "new", "custom_command": None})
        deep = os.path.join(self.tmp, "a", "b")
        os.makedirs(deep)
        self.assertEqual(A.resolve_viewer(None, deep), ("drawio", None))

    def test_the_environment_beats_the_settings_file(self):
        self.settings({"viewer": "drawio"})
        os.environ["PRD_VIEWER"] = "Mermaid"
        self.assertEqual(A.resolve_viewer(None, self.tmp), ("mermaid", None))

    def test_the_flag_beats_the_environment_and_the_settings_file(self):
        self.settings({"viewer": "drawio"})
        os.environ["PRD_VIEWER"] = "mermaid"
        self.assertEqual(A.resolve_viewer("plantuml", self.tmp), ("plantuml", None))
        self.assertEqual(A.resolve_viewer("none", self.tmp), ("none", None))
        self.assertEqual(A.resolve_viewer("", self.tmp), ("mermaid", None))

    def test_custom_takes_its_command_from_the_settings_file(self):
        self.settings({"viewer": "custom", "custom_command": "python3 convert_script"})
        self.assertEqual(A.resolve_viewer(None, self.tmp), ("custom", "python3 convert_script"))
        self.assertEqual(A.resolve_viewer("custom", self.tmp), ("custom", "python3 convert_script"))
        self.assertEqual(A.resolve_viewer("mermaid", self.tmp), ("mermaid", None))

    def test_refusals(self):
        with self.assertRaises(SC.BadInput):
            A.resolve_viewer("visio", self.tmp)
        os.environ["PRD_VIEWER"] = "visio"
        with self.assertRaises(SC.BadInput):
            A.resolve_viewer(None, self.tmp)
        del os.environ["PRD_VIEWER"]
        with self.assertRaises(SC.BadInput) as raised:
            A.resolve_viewer("custom", self.tmp)
        self.assertIn("custom_command", str(raised.exception))
        self.settings({"viewer": "visio"})
        with self.assertRaises(SC.BadInput):
            A.resolve_viewer(None, self.tmp)
        self.settings("{not json")
        with self.assertRaises(SC.BadInput):
            A.resolve_viewer(None, self.tmp)
        self.assertEqual(A.resolve_viewer("mermaid", self.tmp), ("mermaid", None))
        self.settings("[1]")
        with self.assertRaises(SC.BadInput):
            A.resolve_viewer(None, self.tmp)


# The 13 drawing stages: (stage id, script path under skills/, flags its own draw tests pass).
STAGES = [
    ("class-model", "class-model/scripts/class_model.py", []),
    ("context-diagram", "context-diagram/scripts/context_diagram.py", []),
    ("data-flows", "data-flows/scripts/data_flows.py", ["--spec", "{dir}/spec.json"]),
    ("data-schema", "data-schema/scripts/data_schema.py", []),
    ("decision-network", "decision-network/scripts/decision_network.py", []),
    ("decomposition", "decomposition/scripts/decomposition.py", []),
    ("house-of-quality", "house-of-quality/scripts/house_of_quality.py", []),
    ("ffbd", "ffbd/scripts/ffbd.py", []),
    ("fmea", "fmea/scripts/fmea.py", ["--scales", "{dir}/scales.json", "--upstream", "n2={dir}/up-n2", "--upstream", "ffbd={dir}/up-ffbd",
                         "--upstream", "data-flows={dir}/up-data-flows"]),
    ("form-function", "form-function/scripts/form_function.py", []),
    ("n2", "n2/scripts/n2.py", []),
    ("requirements", "requirements/scripts/requirements.py", []),
    ("use-cases", "use-case-qa/scripts/use_cases.py", []),
]


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp())
        cls.no_npx = os.path.join(cls.tmp, "empty-path")
        os.makedirs(cls.no_npx)
        cls.env = {"PATH": cls.no_npx, **{k: os.environ[k] for k in ("SYSTEMROOT", "TMPDIR", "HOME") if k in os.environ}}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def draw(self, job, folder, **kw):
        stage, script, flags, viewer = job
        stamp = kw.get("stamp", "20260101T000000Z")
        cwd = kw.get("cwd") or self.tmp
        env = kw.get("env") or self.env
        d = os.path.join(E2E, stage)
        out = os.path.join(folder, f"{stage}-{stamp}.openflow.json")
        script_path = os.path.join(SKILLS, script) if "/" in script else os.path.join(SKILLS, stage, "scripts", script)
        argv = [sys.executable, "-B", script_path, "draw", "--copy", os.path.join(d, "copy"), "--out", out]
        if viewer:
            argv += ["--viewer", viewer]
        done = subprocess.run(argv + [f.format(dir=d) for f in flags], capture_output=True, text=True, env=env, cwd=cwd)
        return done, out

    def test_the_path_really_has_no_npx(self):
        self.assertIsNone(shutil.which("npx", path=self.no_npx))

    def test_all_13_stages_draw_with_all_4_file_viewers_and_no_npx(self):
        jobs = [(stage, script, flags, viewer) for stage, script, flags in STAGES for viewer in FILE_VIEWERS]

        def run(job):
            stage, _, _, viewer = job
            folder = os.path.join(self.tmp, viewer, stage)
            os.makedirs(folder)
            return job, folder, self.draw(job, folder)

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(run, jobs))
        self.assertEqual(len(results), 52)
        for (stage, _, _, viewer), folder, (done, out) in results:
            with self.subTest(stage=stage, viewer=viewer):
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                scene = json.loads(read(out))
                copy = os.path.join(E2E, stage, "copy")
                self.assertEqual(scene["source_sha256"], SC.copy_sha256(copy))
                self.assertNotIn("_pages", scene)
                found = gate.Gate.find_drawing(None, stage, copy, [folder])
                self.assertEqual((found["path"], found["source_sha256"]), (os.path.abspath(out), SC.copy_sha256(copy)))
                viewer_file = out[:-len(".openflow.json")] + A.EXTENSIONS[viewer]
                self.assertTrue(os.path.getsize(viewer_file) > 0)
                self.assertIn(f"viewer file {viewer_file}", done.stdout)
                self.assertEqual(sorted(os.listdir(folder)), sorted(os.path.basename(p) for p in (out, viewer_file)))
                text = read(viewer_file)
                if viewer == "mermaid":
                    self.assertTrue(text.startswith("flowchart"))
                elif viewer == "plantuml":
                    self.assertEqual(text.count("@startuml"), text.count("@enduml"))
                    self.assertGreaterEqual(text.count("@startuml"), len(scene["pages"]))
                elif viewer == "drawio":
                    self.assertEqual(len(ET.fromstring(text).findall("diagram")), len(scene["pages"]))
                else:
                    self.assertEqual(json.loads(text)["type"], "excalidraw")

    def test_none_and_openflowkit_write_the_scene_and_no_viewer_file(self):
        for viewer in ("none", "openflowkit", None):
            folder = os.path.join(self.tmp, f"plain-{viewer or 'default'}-x")
            os.makedirs(folder)
            with self.subTest(viewer):
                done, out = self.draw(("ffbd", "ffbd.py", [], viewer), folder)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(os.listdir(folder), [os.path.basename(out)])
                self.assertNotIn("viewer file", done.stdout)
                self.assertIsNotNone(gate.Gate.find_drawing(None, "ffbd", os.path.join(E2E, "ffbd", "copy"), [folder]))

    def test_the_settings_file_and_the_environment_pick_the_viewer_when_there_is_no_flag(self):
        project = os.path.join(self.tmp, "project")
        os.makedirs(os.path.join(project, "plans", "system-design"))
        with open(os.path.join(project, A.SETTINGS_PATH), "w") as f:
            json.dump({"version": 1, "viewer": "drawio", "mode": "new", "custom_command": None}, f)
        folder = os.path.join(project, "plans", "system-design", "out")
        os.makedirs(folder)
        done, out = self.draw(("ffbd", "ffbd.py", [], None), folder, cwd=os.path.join(project, "plans"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(os.path.exists(out[:-len(".openflow.json")] + ".drawio"))
        done, out = self.draw(("ffbd", "ffbd.py", [], None), folder, stamp="20260101T000001Z", cwd=project, env={**self.env, "PRD_VIEWER": "mermaid"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(os.path.exists(out[:-len(".openflow.json")] + ".mmd"))

    def test_a_custom_command_writes_the_dot_out_file(self):
        project = os.path.join(self.tmp, "custom-project")
        os.makedirs(os.path.join(project, "plans", "system-design"))
        script = os.path.join(project, "convert_script")
        with open(script, "w") as f:
            f.write("import json, sys\ndoc = json.load(sys.stdin)\nopen(sys.argv[1], 'w').write('%d pages' % len(doc['pages']))\n")
        with open(os.path.join(project, A.SETTINGS_PATH), "w") as f:
            json.dump({"version": 1, "viewer": "custom", "mode": "new", "custom_command": f"{shlex.quote(sys.executable)} {shlex.quote(script)}"}, f)
        folder = os.path.join(project, "out")
        os.makedirs(folder)
        done, out = self.draw(("ffbd", "ffbd.py", [], None), folder, cwd=project)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(read(out[:-len(".openflow.json")] + ".out"), f"{len(json.loads(read(out))['pages'])} pages")

    def test_an_unknown_viewer_is_bad_input_and_writes_nothing(self):
        folder = os.path.join(self.tmp, "unknown")
        os.makedirs(folder)
        done, _ = self.draw(("ffbd", "ffbd.py", [], "visio"), folder)
        self.assertEqual(done.returncode, 2)
        self.assertIn("visio", done.stderr)
        self.assertEqual(os.listdir(folder), [])

    def test_a_viewer_file_that_exists_stops_the_draw_before_the_scene_is_written(self):
        folder = os.path.join(self.tmp, "exists")
        os.makedirs(folder)
        taken = os.path.join(folder, "ffbd-20260101T000000Z.mmd")
        with open(taken, "w") as f:
            f.write("mine")
        done, out = self.draw(("ffbd", "ffbd.py", [], "mermaid"), folder)
        self.assertEqual(done.returncode, 2)
        self.assertIn("refusing to overwrite", done.stderr)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(read(taken), "mine")


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
@unittest.skipIf(os.environ.get("PRD_OFFLINE") == "1", "PRD_OFFLINE skips the OpenFlowKit CLI tests")
class ParityWithOpenFlowKit(unittest.TestCase):
    """The scene made in Python matches `npx openflowkit convert` in node kind, label, parent and connector."""

    @staticmethod
    def signature(scene):
        page = scene["pages"][0]
        root = next(n for n in page["nodes"] if n["parentId"] is None)
        nodes = sorted((n["id"] if n is not root else "ROOT", n["kind"], n["content"].get("label"), "ROOT" if n["parentId"] == root["id"] else n["parentId"],
                        re.sub(r": ?(?=\S)", ": ", json.dumps({k: v for k, v in n["content"].items() if k not in ("label", "sizingPolicy")}, sort_keys=True)))
                       for n in page["nodes"])
        connectors = sorted((c["id"], c["source"]["nodeId"], c["target"]["nodeId"], tuple(l["text"] for l in c["labels"]), json.dumps(c["semantics"]))
                            for c in page["connectors"])
        return page["diagramKind"], nodes, connectors

    def test_a_flowchart_a_class_diagram_and_an_er_diagram(self):
        for name in ("data-flows", "class-model", "data-schema"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                src, out = os.path.join(tmp, name + ".ofk"), os.path.join(tmp, name + ".openflow.json")
                shutil.copy(os.path.join(HERE, "fixtures", "dsl", name + ".ofk"), src)
                done = subprocess.run(["npx", "-y", "openflowkit", "convert", src, "-o", out], capture_output=True, text=True, timeout=300)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                mine = A.scene_from_graphs([("x", sample(name))], "x")
                self.assertEqual(self.signature(json.loads(read(out))), self.signature(mine))


class SceneHelpers(unittest.TestCase):
    """Direct tests for diagram_scene.build_scene and write_drawing re-exported via diagram_adapters."""

    def test_build_scene_python_fallback_and_mocked_cli_hooks(self):
        dsl = 'flowchart right\na = "A"\nb = "B"\na -> b\n'
        with mock.patch("shutil.which", return_value=None):
            scene = A.build_scene([("P1", dsl)], "Probe", "openflowkit")
        self.assertEqual(len(scene["pages"]), 1)
        self.assertIn("_pages", scene)

        fake_fail = mock.Mock(returncode=1, stdout="", stderr="bad dsl")
        with mock.patch("shutil.which", return_value="/usr/bin/npx"), mock.patch("subprocess.run", return_value=fake_fail):
            with self.assertRaises(SC.BadInput) as raised:
                A.build_scene([("P1", dsl)], "Probe", "openflowkit")
        self.assertIn("openflowkit validate refused", str(raised.exception))

    def test_write_drawing_writes_scene_and_viewer_file_atomically(self):
        dsl = 'flowchart right\na = "A"\nb = "B"\na -> b\n'
        scene = A.build_scene([("P1", dsl)], "Probe", "mermaid")
        pages = scene.pop("_pages")
        stamp = "20260101T000000Z"
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, f"ffbd-{stamp}.openflow.json")
            viewer_file = A.write_drawing(out, scene, ("mermaid", None, pages))
            self.assertTrue(os.path.exists(out))
            self.assertTrue(viewer_file and os.path.exists(viewer_file))
            with self.assertRaises(SC.BadInput):
                A.write_drawing(out, scene, ("mermaid", None, pages))


if __name__ == "__main__":
    unittest.main()
