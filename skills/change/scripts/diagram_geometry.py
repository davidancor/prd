#!/usr/bin/env python3
"""The geometry checks every drawing stage shares, on a scene that diagram_adapters.scene_from_graphs returns.

  overlapping_nodes(scene)    pairs of sibling nodes, or of root nodes, whose boxes overlap
  nodes_out_of_bounds(scene)  ids of nodes outside their parent frame or past CANVAS_LIMIT
  nodes_in_a_title(scene)     ids of nodes that sit on the label of their parent frame
  empty_svg(text)             True when the SVG has no drawn element, or is not SVG
  check_geometry(scene, svg)  every problem above, as strings that name the node ids

A drawing stage that routes its own arrows also calls these two, which check_geometry does not:

  overlapping_labels(scene)   pairs of connector ids whose label boxes overlap
  labels_past_shapes(scene)   ids of ellipse and cylinder nodes whose label is wider than the shape
"""
import math
import xml.etree.ElementTree as ET

CANVAS_LIMIT = 8000
TITLE_HEIGHT, TITLE_PAD, TITLE_CHAR_WIDTH = 40, 16, 9
NODE_CHAR_PX, NODE_FIT_PX = 8, 7.5
LABEL_CHAR_PX, LABEL_WRAP_PX, LABEL_PAD_PX, LABEL_LINE_PX, LABEL_MARGIN_PX, LABEL_BEND_PX = 6.7, 175, 16, 15, 14, 30


def _boxes(page):
    """{id: (x, y, width, height, parentId)} with x and y from the page's corner."""
    nodes = {n["id"]: n for n in page["nodes"]}
    out = {}
    for node in nodes.values():
        x = y = 0
        at = node
        while at is not None:
            shift = at["transform"]["translation"]
            x, y = x + shift["x"], y + shift["y"]
            at = nodes.get(at["parentId"])
        out[node["id"]] = (x, y, node["size"]["width"], node["size"]["height"], node["parentId"])
    return out


def node_boxes(page):
    """{id: (x, y, width, height)} of every node, with x and y from the page's corner."""
    return {node_id: box[:4] for node_id, box in _boxes(page).items()}


def _page_overlaps(page):
    siblings = {}
    for node_id, (x, y, w, h, parent) in _boxes(page).items():
        siblings.setdefault(parent, []).append((node_id, x, y, x + w, y + h))
    pairs = []
    for group in siblings.values():
        for i, (a, x1, y1, r1, b1) in enumerate(group):
            for b, x2, y2, r2, b2 in group[i + 1:]:
                if x1 < r2 and x2 < r1 and y1 < b2 and y2 < b1:
                    pairs.append((a, b))
    return pairs


def _page_out_of_bounds(page):
    boxes = _boxes(page)
    nodes = {n["id"]: n for n in page["nodes"]}
    out = []
    for node_id, (x, y, w, h, parent) in boxes.items():
        past_canvas = x + w > CANVAS_LIMIT or y + h > CANVAS_LIMIT
        past_frame = False
        if parent is not None:
            local = nodes[node_id]["transform"]["translation"]
            frame_w, frame_h = boxes[parent][2:4]
            past_frame = local["x"] < 0 or local["y"] < 0 or local["x"] + w > frame_w or local["y"] + h > frame_h
        if past_canvas or past_frame:
            out.append(node_id)
    return out


def _page_in_a_title(page):
    nodes = {n["id"]: n for n in page["nodes"]}
    out = []
    for node in page["nodes"]:
        parent = nodes.get(node["parentId"])
        label = parent["content"].get("label") if parent and parent["kind"] == "frame" else None
        at = node["transform"]["translation"]
        if label and at["y"] < TITLE_HEIGHT and at["x"] < TITLE_PAD + TITLE_CHAR_WIDTH * len(label):
            out.append(node["id"])
    return out


def label_size(text):
    """(width, height) of the box that the viewer draws behind an arrow label. The text wraps at LABEL_WRAP_PX."""
    lines, line = [], ""
    for word in text.split():
        if line and LABEL_CHAR_PX * len(line + " " + word) > LABEL_WRAP_PX:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    widest = min(LABEL_CHAR_PX * max(len(ln) for ln in lines), LABEL_WRAP_PX)
    return widest + LABEL_PAD_PX, 20 + LABEL_LINE_PX * (len(lines) - 1)


def point_along(points, ratio):
    """((x, y), horizontal) at ratio of the length of the polyline through points."""
    lengths = [abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(points, points[1:])]
    left = ratio * sum(lengths)
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if left <= length or (a, b) == (points[-2], points[-1]):
            t = left / length if length else 0
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), a[1] == b[1]
        left -= length
    return points[-1], True


def boxes_overlap(a, b, margin=0):
    return (
        a[0] < b[0] + b[2] + margin
        and b[0] < a[0] + a[2] + margin
        and a[1] < b[1] + b[3] + margin
        and b[1] < a[1] + a[3] + margin
    )


def end_point(box, *args):
    """Where an arrow meets a node: end_point(box, shape, side, ratio). An ellipse is met on its curve."""
    shape, side, ratio = args
    x, y, w, h = box[:4]
    if side in ("left", "right") and shape == "ellipse":
        reach = math.sqrt(max(0, 1 - ((ratio - 0.5) * 2) ** 2)) * w / 2
        return (x + w / 2 + (reach if side == "right" else -reach), y + h * ratio)
    sides = {
        "left": (x, y + h * ratio),
        "right": (x + w, y + h * ratio),
        "top": (x + w * ratio, y),
        "bottom": (x + w * ratio, y + h),
    }
    return sides[side]


def _end_point(page_nodes, boxes, end):
    anchor = end.get("anchor") or {}
    box, shape = boxes[end["nodeId"]], page_nodes[end["nodeId"]]["content"].get("shape")
    if not anchor.get("side"):
        return box[0] + box[2] / 2, box[1] + box[3] / 2
    return end_point(box, shape, anchor["side"], anchor.get("ratio", 0.5))


def _label_boxes(page):
    """{connector id: (x, y, width, height)} of each arrow label."""
    boxes, out = _boxes(page), {}
    nodes = {n["id"]: n for n in page["nodes"]}
    for conn in page["connectors"]:
        if not conn["labels"]:
            continue
        waypoints = [(w["x"], w["y"]) for w in conn["waypoints"]]
        points = [_end_point(nodes, boxes, conn["source"])] + waypoints + [_end_point(nodes, boxes, conn["target"])]
        label = conn["labels"][0]
        (x, y), _ = point_along(points, label["pathRatio"])
        w, h = label_size(label["text"])
        out[conn["id"]] = (x + label["offset"]["x"] - w / 2, y + label["offset"]["y"] - h / 2, w, h)
    return out


def overlapping_labels(scene):
    pairs = []
    for page in scene["pages"]:
        boxes = list(_label_boxes(page).items())
        pairs += [(a, b) for i, (a, box) in enumerate(boxes) for b, other in boxes[i + 1:] if boxes_overlap(box, other)]
    return pairs


def labels_past_shapes(scene):
    return [
        n["id"]
        for page in scene["pages"]
        for n in page["nodes"]
        if n["content"].get("shape") in ("ellipse", "cylinder")
        and n["size"]["width"] < NODE_FIT_PX * len(n["content"]["label"])
    ]


def overlapping_nodes(scene):
    return [pair for page in scene["pages"] for pair in _page_overlaps(page)]


def nodes_out_of_bounds(scene):
    return [node_id for page in scene["pages"] for node_id in _page_out_of_bounds(page)]


def nodes_in_a_title(scene):
    return [node_id for page in scene["pages"] for node_id in _page_in_a_title(page)]


def empty_svg(text):
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return True
    return not root.tag.endswith("svg") or len(list(root)) == 0


def check_geometry(scene, svg_text=None):
    problems = []
    for page in scene["pages"]:
        problems += [f"{page['name']}: nodes {a} and {b} overlap" for a, b in _page_overlaps(page)]
        problems += [f"{page['name']}: node {i} is outside its frame or the canvas" for i in _page_out_of_bounds(page)]
        problems += [f"{page['name']}: node {i} sits on the title of its frame" for i in _page_in_a_title(page)]
    if svg_text is not None and empty_svg(svg_text):
        problems.append("the SVG export has no drawn element")
    return problems
