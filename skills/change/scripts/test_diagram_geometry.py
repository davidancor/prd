"""Tests for diagram_geometry.py: the overlap, bounds and empty SVG checks that every drawing stage shares."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import diagram_adapters as A  # noqa: E402
import diagram_geometry as G  # noqa: E402

EMPTY_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
FULL_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="5" height="5"/></svg>'


def scene_of(dsl):
    return A.scene_from_graphs([("page", A.parse_dsl(dsl))], "geometry test")


class Geometry(unittest.TestCase):
    def test_two_nodes_whose_boxes_overlap_are_reported_by_id(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n"Beta" [pin: 40,20]\n')
        pairs = G.overlapping_nodes(scene)
        self.assertEqual([sorted(p) for p in pairs], [["alpha", "beta"]])

    def test_nodes_that_only_touch_do_not_overlap(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0, width: 100, height: 50]\n"Beta" [pin: 100,0]\n')
        self.assertEqual(G.overlapping_nodes(scene), [])

    def test_a_node_inside_its_group_is_not_an_overlap_with_the_group(self):
        scene = scene_of('flowchart right\ngroup "Zone" {\n  "Inner"\n}\n"Outside" [pin: 0,0]\n')
        self.assertNotIn(["inner", "zone"], [sorted(p) for p in G.overlapping_nodes(scene)])

    def test_a_node_left_of_its_frame_is_reported_by_id(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: -50,0]\n"Beta" [pin: 200,0]\n')
        self.assertEqual(G.nodes_out_of_bounds(scene), ["alpha"])

    def test_a_node_past_the_canvas_limit_is_reported_by_id(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n"Far" [pin: 9000,0]\n')
        self.assertIn("far", G.nodes_out_of_bounds(scene))

    def test_an_svg_with_no_child_element_is_empty(self):
        self.assertTrue(G.empty_svg(EMPTY_SVG))

    def test_an_svg_with_a_drawn_element_is_not_empty(self):
        self.assertFalse(G.empty_svg(FULL_SVG))

    def test_check_geometry_names_the_overlapping_ids(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n"Beta" [pin: 40,20]\n')
        problems = G.check_geometry(scene)
        self.assertEqual(len(problems), 1)
        self.assertTrue("alpha" in problems[0] and "beta" in problems[0], problems)

    def test_check_geometry_reports_the_out_of_bounds_node_and_the_empty_svg(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: -50,0]\n"Beta" [pin: 200,0]\n')
        problems = G.check_geometry(scene, EMPTY_SVG)
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("alpha" in p for p in problems), problems)

    def test_check_geometry_reports_a_node_that_sits_in_the_title_of_its_frame(self):
        scene = scene_of('flowchart right\ntitle: Context diagram, Shop\n"Alpha" [pin: 0,0]\n"Beta" [pin: 0,120]\n')
        problems = G.check_geometry(scene)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue("alpha" in problems[0] and "title" in problems[0], problems)

    def test_a_clean_drawing_reports_nothing(self):
        scene = scene_of('flowchart right\n"Alpha"\n"Beta"\nalpha --> beta : sends\n')
        self.assertEqual(G.check_geometry(scene, FULL_SVG), [])

    def test_a_root_frame_taller_than_the_canvas_limit_is_reported_by_id(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n"Tall" [pin: 0,16000, width: 100, height: 100]\n')
        root = scene["pages"][0]["nodes"][0]
        self.assertGreater(root["size"]["height"], G.CANVAS_LIMIT)
        self.assertIn(root["id"], G.nodes_out_of_bounds(scene))

    def test_check_geometry_names_a_root_frame_that_passes_the_canvas_limit(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n"Tall" [pin: 0,16000, width: 100, height: 100]\n')
        root = scene["pages"][0]["nodes"][0]
        self.assertTrue(any(root["id"] in p for p in G.check_geometry(scene)), G.check_geometry(scene))

    def test_two_root_frames_that_overlap_are_reported_by_id(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n')
        first = scene["pages"][0]["nodes"][0]
        second = {**first, "id": "second-root", "transform": {**first["transform"], "translation": {"x": 200, "y": 100}}}
        scene["pages"][0]["nodes"].append(second)
        pairs = G.overlapping_nodes(scene)
        self.assertEqual([sorted(p) for p in pairs], [sorted([first["id"], "second-root"])])

    def test_two_root_frames_side_by_side_do_not_overlap(self):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0]\n')
        first = scene["pages"][0]["nodes"][0]
        right = first["transform"]["translation"]["x"] + first["size"]["width"]
        second = {**first, "id": "second-root", "transform": {**first["transform"], "translation": {"x": right, "y": 80}}}
        scene["pages"][0]["nodes"].append(second)
        self.assertEqual(G.overlapping_nodes(scene), [])


class Labels(unittest.TestCase):
    def labelled_scene(self, second_ratio):
        scene = scene_of('flowchart right\n"Alpha" [pin: 0,0, width: 100, height: 50]\n"Beta" [pin: 600,0, width: 100, height: 50]\n'
                         'alpha -> beta : "first"\nalpha -> beta : "second"\n')
        first, second = scene["pages"][0]["connectors"]
        second["id"] = "other"
        second["labels"][0]["pathRatio"] = second_ratio
        return scene

    def test_two_arrow_labels_at_the_same_place_overlap_and_are_named(self):
        self.assertEqual(G.overlapping_labels(self.labelled_scene(0.5)), [("edge:alpha->beta:1", "other")])

    def test_arrow_labels_far_apart_on_one_path_do_not_overlap(self):
        self.assertEqual(G.overlapping_labels(self.labelled_scene(0.9)), [])

    def test_an_ellipse_narrower_than_its_label_is_reported_by_id(self):
        scene = scene_of('flowchart right\n"A long process name here" [ellipse, pin: 0,0, width: 60, height: 50]\n')
        self.assertEqual(G.labels_past_shapes(scene), ["a-long-process-name-here"])


if __name__ == "__main__":
    unittest.main()
