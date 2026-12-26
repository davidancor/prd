"""OpenFlowKit scene construction, pinned-group placement, CLI invocation, and atomic drawing writes.

Stdlib-only, Python 3.10+. Invokes shutil.which and subprocess.run via module attributes so
unit tests patching shutil.which or subprocess.run intercept them directly.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid

import diagram_graph as DG
import stage_contract as SC

BadInput = SC.BadInput

_ER_FLAG_KEYS = (
    ("isPrimaryKey", "pk"),
    ("isForeignKey", "fk"),
    ("isUnique", "unique"),
    ("isNotNull", "not-null"),
    ("isNullable", "null"),
)


def _stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _transform(x, y):
    return {"translation": {"x": x, "y": y}, "rotationRadians": 0, "scale": {"x": 1, "y": 1}}


def _process_style(node, dsl):
    shape = node["shape"]
    kind = "architecture" if shape == "person" else "process"
    content = {"label": node["label"], "shape": "rectangle" if shape == "rect" else shape}
    fill = DG.fill_color(node["color"])
    look = {"fill": fill or "#ffffff", "stroke": fill or DG.BOX_STROKE, "textColor": DG.INK}
    if "outline" in node.get("flags", []):
        look = {"fill": "#ffffff", "stroke": "#000000", "textColor": "#000000"}
    if fill:
        dsl["color"] = node["color"]
    return kind, content, look


def _node_style(node, dsl):
    shape = node["shape"]
    if shape == "group":
        return "frame", {"label": node["label"]}, {}
    if shape == "class":
        extra = {k: node[a] for k, a in (("classAttributes", "attributes"), ("classMethods", "methods")) if node.get(a)}
        return "class", {"label": node["label"], **extra}, {}
    if shape == "entity":
        fields = [
            {"name": f["name"], "dataType": f["type"], **{k: True for k, flag in _ER_FLAG_KEYS if flag in f["flags"]}}
            for f in node.get("fields", [])
        ]
        return "er_entity", {"label": node["label"], "erFields": fields}, {}
    return _process_style(node, dsl)


def _root_frame_node(graph, root_id, frame_size):
    root_meta = {
        "family": graph["family"], "version": 1, "direction": graph["direction"],
        "title": graph["title"], "source": graph.get("source", ""),
    }
    return {
        "id": root_id, "kind": "frame", "parentId": None,
        "layerId": "default", "ports": [], "extensions": {}, "zIndex": 0,
        "transform": _transform(160, 80), "size": {"width": frame_size[0], "height": frame_size[1]},
        "content": {"label": graph["title"]}, "appearance": {}, "metadata": {"dsl": root_meta},
    }


def _build_scene_nodes(graph, boxes, ports):
    root_id = "dsl-" + hashlib.sha1(json.dumps(graph, sort_keys=True).encode()).hexdigest()[:6]
    nodes = [_root_frame_node(graph, root_id, boxes[0])]
    box_map = boxes[1]
    ordered = [n for n in graph["nodes"] if n["shape"] == "group"] + [n for n in graph["nodes"] if n["shape"] != "group"]
    for z, node in enumerate(ordered, 1):
        x, y, w, h = box_map[node["id"]]
        dsl = {"id": node["id"], "line": node["line"]}
        kind, content, look = _node_style(node, dsl)
        nodes.append({
            "id": node["id"], "kind": kind, "parentId": node["parent"] or root_id,
            "layerId": "default", "ports": ports.get(node["id"], []), "extensions": {}, "zIndex": z,
            "transform": _transform(x, y), "size": {"width": w, "height": h},
            "content": content, "appearance": look, "metadata": {"dsl": dsl},
        })
    return nodes


def _connector_meta(graph, edge):
    if graph["family"] == "flowchart":
        link = DG.link_kind(graph, edge)
        look = {
            **({"dashPattern": "dashed"} if link == "dashed" else {}),
            **({"markerStart": "arrow"} if link == "both" else {}),
            "markerEnd": "arrow",
        }
        return look, {"line": edge["line"]}, {}
    semantics = {"classRelation" if graph["family"] == "class" else "erRelation": edge["op"]}
    cards = {k: edge[m] for k, m in (("sourceCardinality", "from_mult"), ("targetCardinality", "to_mult")) if m in edge}
    return {}, {"line": edge["line"], "structuredRelation": edge["op"], **cards}, semantics


def _connector_entry(graph, edge, used_and_count):
    used, labelled = used_and_count
    look, meta, semantics = _connector_meta(graph, edge)
    labels = []
    if edge["label"]:
        label_id = f"rel-label-{labelled}" if graph["family"] != "flowchart" else edge["id"][len("edge:"):] + ":label"
        labels = [{"id": label_id, "text": edge["label"], "pathRatio": 0.5, "offset": {"x": 0, "y": 0}, "metadata": {}}]
    end = lambda node_id, role: {"nodeId": node_id, "portId": used.get((edge["id"], role)), "anchor": None, "point": None}
    return {
        "id": edge["id"], "source": end(edge["from"], "source"), "target": end(edge["to"], "target"),
        "route": {"kind": "orthogonal", "ownership": "automatic"}, "waypoints": [], "labels": labels,
        "appearance": look, "semantics": semantics, "metadata": {"dsl": meta}, "extensions": {},
    }


def _scene_page(graph, page_id, page_name):
    boxes, frame_size = DG.layout(graph)
    ports, used = DG.assign_ports(graph, DG.absolute_boxes(graph, boxes)) if graph["family"] == "flowchart" else ({}, {})
    nodes = _build_scene_nodes(graph, (frame_size, boxes), ports)
    connectors, labelled = [], 0
    for edge in graph["edges"]:
        if edge["label"]:
            labelled += 1
        connectors.append(_connector_entry(graph, edge, (used, labelled)))
    return {
        "id": page_id, "name": page_name, "diagramKind": graph["family"],
        "layers": [{"id": "default", "name": "Default", "visible": True, "locked": False}],
        "nodes": nodes, "connectors": connectors, "metadata": {}, "extensions": {},
    }


def scene_from_graphs(pages, name):
    """One .openflow.json document, one page per (page name, graph)."""
    DG.check_pages(pages)
    scene_id, now = str(uuid.uuid4()), _stamp()
    return {
        "format": "openflowkit.scene", "schemaVersion": 1, "id": scene_id, "name": name,
        "createdAt": now, "updatedAt": now,
        "pages": [_scene_page(g, f"{scene_id}:page-{n}", page_name) for n, (page_name, g) in enumerate(pages, 1)],
        "metadata": {}, "extensions": {},
    }


def _node_spots(page, nodes):
    spots = {}
    for node in page["nodes"]:
        x = y = 0
        at = node
        while at["parentId"] is not None:
            x += at["transform"]["translation"]["x"]
            y += at["transform"]["translation"]["y"]
            at = nodes[at["parentId"]]
        spots[node["id"]] = (x, y, node["size"]["width"], node["size"]["height"])
    return spots


def _place_page_pins(page, graph):
    pins = {n["id"]: (n["x"], n["y"]) for n in graph["nodes"] if n["shape"] == "group" and "x" in n and "y" in n}
    if graph["family"] != "flowchart" or not pins:
        return
    nodes = {n["id"]: n for n in page["nodes"]}
    for node_id, (x, y) in pins.items():
        nodes[node_id]["transform"]["translation"] = {"x": x, "y": y}
    root = next(n for n in page["nodes"] if n["parentId"] is None)
    kids = [n for n in page["nodes"] if n["parentId"] == root["id"]]
    root["size"] = {
        "width": max(n["transform"]["translation"]["x"] + n["size"]["width"] for n in kids) + DG.ROOT_PAD[2],
        "height": max(n["transform"]["translation"]["y"] + n["size"]["height"] for n in kids) + DG.ROOT_PAD[2],
    }
    ports, used = DG.assign_ports(graph, _node_spots(page, nodes))
    port_map = {(node_id, p["id"]): p for node_id, listed in ports.items() for p in listed}
    for connector in page["connectors"]:
        for role in ("source", "target"):
            end = connector[role]
            spot = port_map[(end["nodeId"], used[(connector["id"], role)])]
            end["anchor"] = {"kind": "side", "side": spot["side"], "ratio": spot["offset"]}


def place_pinned_groups(scene, pages):
    """Move each pinned group from openflowkit convert to its pin and re-anchor connectors."""
    if len(pages) != len(scene["pages"]):
        return
    for page, (_, graph) in zip(scene["pages"], pages):
        _place_page_pins(page, graph)


def _trim_root_frames(page):
    for frame in page["nodes"]:
        kids = [k for k in page["nodes"] if k["parentId"] == frame["id"]]
        if frame["parentId"] is None and kids:
            right = max(k["transform"]["translation"]["x"] + k["size"]["width"] for k in kids) + 40
            bottom = max(k["transform"]["translation"]["y"] + k["size"]["height"] for k in kids) + 40
            frame["size"] = {
                "width": min(frame["size"]["width"], right),
                "height": min(frame["size"]["height"], bottom),
            }


def _convert_one_ofk(npx, tmp, item):
    idx, page_name, dsl = item
    src = os.path.join(tmp, f"d{idx}.ofk")
    out = os.path.join(tmp, f"d{idx}.openflow.json")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write(dsl if dsl.endswith("\n") else dsl + "\n")
    for step in (["validate", src], ["convert", src, "-o", out]):
        try:
            done = subprocess.run([npx, "-y", "openflowkit"] + step, capture_output=True, text=True, timeout=300, cwd=tmp)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BadInput(f"openflowkit {step[0]} did not run: {exc}")
        if done.returncode != 0:
            tail = (done.stdout.strip() + " " + done.stderr.strip())[-600:]
            raise BadInput(f"openflowkit {step[0]} refused diagram {idx}, {page_name}: {tail}")
    if not os.path.exists(out):
        raise BadInput(f"openflowkit convert wrote no file for diagram {idx}, {page_name}")
    with open(out, encoding="utf-8") as fh:
        return json.load(fh)


def _append_converted_pages(scene, doc, page_name):
    pages = doc["pages"]
    for n, page in enumerate(pages, 1):
        _trim_root_frames(page)
        number = len(scene["pages"]) + 1
        title = page_name if len(pages) == 1 else f"{page_name} {n}"
        scene["pages"].append({**page, "id": f"{scene['id']}:page-{number}", "name": title})


def _attach_parsed_pages(scene, diagrams):
    try:
        scene["_pages"] = [(page_name, DG.parse_dsl(dsl)) for page_name, dsl in diagrams]
    except BadInput:
        return scene
    place_pinned_groups(scene, scene["_pages"])
    return scene


def build_scene(diagrams, name, viewer):
    """Turn OpenFlow DSL texts into one .openflow.json document via openflowkit CLI or Python fallback."""
    if not diagrams:
        raise BadInput("nothing to draw")
    npx = shutil.which("npx")
    if viewer != "openflowkit" or not npx:
        pages = [(page_name, DG.parse_dsl(dsl)) for page_name, dsl in diagrams]
        scene = scene_from_graphs(pages, name)
        scene["_pages"] = pages
        return scene
    scene = None
    with tempfile.TemporaryDirectory() as tmp:
        for idx, (page_name, dsl) in enumerate(diagrams, 1):
            doc = _convert_one_ofk(npx, tmp, (idx, page_name, dsl))
            scene = {**doc, "name": name, "pages": []} if scene is None else scene
            _append_converted_pages(scene, doc, page_name)
    return _attach_parsed_pages(scene, diagrams)


def _stage_viewer_file(adapters, stage, spec):
    viewer, command, pages, path = spec
    staged_viewer = os.path.join(stage, os.path.basename(path))
    if viewer == "custom":
        adapters.run_custom(command, pages, staged_viewer)
    else:
        with open(staged_viewer, "x", encoding="utf-8") as fh:
            fh.write(adapters.WRITERS[viewer](pages))
    os.replace(staged_viewer, path)


def write_drawing(out, scene, target):
    """Atomically write scene at out and optional viewer file. target is (viewer, command, pages)."""
    import diagram_adapters as adapters
    viewer, command, pages = target
    ext = adapters.EXTENSIONS.get(viewer) if pages else None
    path = out[:-len(".openflow.json")] + ext if ext else None
    for candidate in (out, path):
        if candidate and os.path.exists(candidate):
            raise BadInput(f"refusing to overwrite {candidate}")
    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".draw-") as stage:
        staged_scene = os.path.join(stage, os.path.basename(out))
        with open(staged_scene, "x", encoding="utf-8") as fh:
            fh.write(json.dumps(scene, indent=1) + "\n")
        if path:
            _stage_viewer_file(adapters, stage, (viewer, command, pages, path))
        os.replace(staged_scene, out)
    return path
