"""Diagram viewer adapters and re-exports. Python 3.10+ standard library only.

A stage script writes OpenFlow DSL text. This facade exposes:

  parse_dsl(text)                                         from diagram_graph
  layout(graph) / layout_graph(graph)                     from diagram_graph
  scene_from_graphs(pages, name)                          from diagram_scene
  place_pinned_groups(scene, pages)                       from diagram_scene
  build_scene(diagrams, name, viewer)                     from diagram_scene
  write_drawing(out, scene, target)                       from diagram_scene
  to_mermaid, to_plantuml, to_drawio, to_excalidraw       native viewer writers
  run_custom(command, pages, out)                         custom command runner
  resolve_viewer(flag, cwd)                               viewer resolution
"""
from __future__ import annotations

import json
import math
import os
import re
import shlex
import subprocess
import textwrap
from types import MappingProxyType
import xml.sax.saxutils

import diagram_graph as DG
import diagram_scene as DS
import stage_contract as SC

BadInput = SC.BadInput

# Re-exports kept for stage_contract.py, scripts/model-to-ofk.py, and test_diagram_adapters.py.
parse_dsl = DG.parse_dsl
layout = DG.layout
layout_graph = DG.layout_graph
scene_from_graphs = DS.scene_from_graphs
place_pinned_groups = DS.place_pinned_groups
build_scene = DS.build_scene
write_drawing = DS.write_drawing
NAMED = DG.NAMED
INK = DG.INK
EDGE_INK = DG.EDGE_INK
BOX_STROKE = DG.BOX_STROKE
SHAPES = DG.SHAPES
COLOURS = DG.COLOURS
STYLES = DG.STYLES
NUMBERS = DG.NUMBERS
COLUMN_FLAGS = DG.COLUMN_FLAGS
GAP = DG.GAP
LAYER_GAP = DG.LAYER_GAP
STACK_MAX = DG.STACK_MAX
GROUP_PAD = DG.GROUP_PAD
ROOT_PAD = DG.ROOT_PAD

VIEWERS = ("openflowkit", "mermaid", "plantuml", "drawio", "excalidraw", "custom", "none")
EXTENSIONS = MappingProxyType({
    "mermaid": ".mmd",
    "plantuml": ".puml",
    "drawio": ".drawio",
    "excalidraw": ".excalidraw",
    "custom": ".out",
})
SETTINGS_PATH = os.path.join("plans", "system-design", "prd-settings.json")

MERMAID_DIRECTION = MappingProxyType({"right": "LR", "left": "RL", "down": "TB", "up": "BT"})
MERMAID_LINKS = MappingProxyType({
    "arrow": "-->", "dashed": "-.->", "both": "<-->", "line": "---", "dotted": "-.-",
})
_MERMAID_WRAPS = MappingProxyType({
    "rounded": ('("', '")'),
    "circle": ('(("', '"))'),
    "ellipse": ('(["', '"])'),
    "cylinder": ('[("', '")]'),
})

PLANTUML_LINKS = MappingProxyType({
    "arrow": "-->", "dashed": "..>", "both": "<-->", "line": "--", "dotted": "..",
})
PLANTUML_BOXES = MappingProxyType({
    "rect": "rectangle", "rounded": "rectangle", "circle": "circle",
    "ellipse": "usecase", "person": "actor", "cylinder": "database", "diamond": "rectangle",
})

DRAWIO_ARROWS = MappingProxyType({
    "arrow": "endArrow=classic;",
    "dashed": "dashed=1;endArrow=classic;",
    "both": "startArrow=classic;endArrow=classic;",
    "line": "endArrow=none;",
    "dotted": "dashed=1;endArrow=none;",
})
DRAWIO_SHAPES = MappingProxyType({
    "rounded": "rounded=1;",
    "circle": "ellipse;aspect=fixed;",
    "ellipse": "ellipse;",
    "person": "shape=actor;",
    "cylinder": "shape=cylinder3;",
    "diamond": "rhombus;",
})


def _mm_text(text):
    """A label inside double quotes with entity codes for quote and link tokens."""
    text = (
        str(text)
        .replace("#", "#35;")
        .replace("&", "#amp;")
        .replace('"', "#quot;")
        .replace("<", "#lt;")
        .replace(">", "#gt;")
    )
    text = re.sub(r"-{3,}", lambda m: "─" * len(m.group(0)), text)
    return re.sub(r"\r\n|\r|\n", "<br/>", text)


def _mm_comment(text):
    return re.sub(r"\s+", " ", re.sub(r"-{2,}", "-", str(text)).replace(">", "›")).strip()


def _mm_emit_nodes(out, ctx, parent_depth):
    kids, ids, pad = ctx
    parent, depth = parent_depth
    for node in kids.get(parent, []):
        ind, nid = pad + "  " * depth, ids[node["id"]]
        text = _mm_text("\n".join(DG.label_lines(node)))
        if node["shape"] == "group":
            out.append(f'{ind}subgraph {nid}["{text}"]')
            _mm_emit_nodes(out, ctx, (node["id"], depth + 1))
            out.append(f"{ind}end")
        else:
            left, right = _MERMAID_WRAPS.get(node["shape"], ('["', '"]'))
            out.append(f"{ind}{nid}{left}{text}{right}")


def _mm_page(out, number, page_and_multi):
    (page_name, graph), multi = page_and_multi
    pad = "  " * (2 if multi else 1)
    prefix = f"p{number}n" if multi else "n"
    ids = {n["id"]: f"{prefix}{k}" for k, n in enumerate(graph["nodes"], 1)}
    if multi:
        out.append(f'  subgraph p{number}["{_mm_text(page_name)}"]')
        out.append(f"    direction {MERMAID_DIRECTION.get(graph['direction'], 'TB')}")
    else:
        out.append(f"  %% {_mm_comment(graph['title'] or page_name)}")
    _mm_emit_nodes(out, (DG.children_by_parent(graph), ids, pad), (None, 0))
    for edge in graph["edges"]:
        link = MERMAID_LINKS[DG.link_kind(graph, edge)]
        label = f'|"{_mm_text(edge["label"])}"|' if edge["label"] else ""
        out.append(f"{pad}{ids[edge['from']]} {link}{label} {ids[edge['to']]}")
    for node in graph["nodes"]:
        fill = DG.fill_color(node["color"])
        if fill and node["shape"] != "group":
            out.append(f"{pad}style {ids[node['id']]} fill:{fill},stroke:{fill},color:{INK}")
    if multi:
        out.append("  end")


def to_mermaid(pages):
    """Render neutral graphs as Mermaid flowchart text."""
    DG.check_pages(pages)
    multi = len(pages) > 1
    out = ["flowchart " + MERMAID_DIRECTION.get(pages[0][1]["direction"], "TB")]
    for number, item in enumerate(pages, 1):
        _mm_page(out, number, (item, multi))
    return "\n".join(out) + "\n"


def _pu_text(text):
    return re.sub(r"\r\n|\r|\n", "\\\\n", str(text).replace('"', "'"))


def _pu_emit_entity(out, ind, node_and_id):
    node, nid = node_and_id
    out.append(f'{ind}entity "{_pu_text(node["label"])}" as {nid} {{')
    for field in node.get("fields", []):
        marks = "".join(f" <<{m.upper()}>>" for m in field["flags"] if m in ("pk", "fk", "unique"))
        star = "* " if "not-null" in field["flags"] else ""
        out.append(f"{ind}  {star}{_pu_text(field['name'])} : {_pu_text(field['type'])}{marks}")
    out.append(f"{ind}}}")


def _pu_emit_nodes(out, kids_and_ids, parent_depth):
    kids, ids = kids_and_ids
    parent, depth = parent_depth
    ind = "  " * depth
    for node in kids.get(parent, []):
        nid, label = ids[node["id"]], _pu_text(node["label"])
        colour = f" {DG.fill_color(node['color'])}" if DG.fill_color(node["color"]) else ""
        if node["shape"] == "group":
            out.append(f'{ind}package "{label}" as {nid} {{')
            _pu_emit_nodes(out, kids_and_ids, (node["id"], depth + 1))
            out.append(f"{ind}}}")
        elif node["shape"] == "class":
            out.append(f'{ind}class "{label}" as {nid} {{')
            out.extend(f"{ind}  {'--' if ln == '---' else ln.replace('{', '(').replace('}', ')')}" for ln in DG.node_members(node))
            out.append(f"{ind}}}")
        elif node["shape"] == "entity":
            _pu_emit_entity(out, ind, (node, nid))
        else:
            out.append(f'{ind}{PLANTUML_BOXES[node["shape"]]} "{label}" as {nid}{colour}')


def _pu_edge_line(graph, edge, ids):
    a, b = ids[edge["from"]], ids[edge["to"]]
    if graph["family"] == "flowchart":
        line = f"{a} {PLANTUML_LINKS[DG.link_kind(graph, edge)]} {b}"
    else:
        m1 = f' "{_pu_text(edge["from_mult"])}"' if edge.get("from_mult") else ""
        m2 = f' "{_pu_text(edge["to_mult"])}"' if edge.get("to_mult") else ""
        line = f"{a}{m1} {edge['op']}{m2} {b}"
    return line + (f" : {_pu_text(edge['label'])}" if edge["label"] else "")


def to_plantuml(pages):
    """Render neutral graphs as PlantUML @startuml blocks."""
    DG.check_pages(pages)
    out = []
    for page_name, graph in pages:
        ids = {n["id"]: f"n{k}" for k, n in enumerate(graph["nodes"], 1)}
        out += ["@startuml", f"title {_pu_text(graph['title'] or page_name)}"]
        if graph["direction"] in ("right", "left"):
            out.append("left to right direction")
        _pu_emit_nodes(out, (DG.children_by_parent(graph), ids), (None, 0))
        out.extend(_pu_edge_line(graph, edge, ids) for edge in graph["edges"])
        out.append("@enduml")
    return "\n".join(out) + "\n"


def _xml_text(text):
    """A string for an XML attribute, stripping invalid control characters."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(text))
    return xml.sax.saxutils.quoteattr(clean, {"\n": "&#xa;", "\r": "&#xd;", "\t": "&#x9;"})


def _drawio_node_style(node):
    fill = DG.fill_color(node["color"])
    if node["shape"] == "group":
        return "container=1;collapsible=0;whiteSpace=wrap;html=0;verticalAlign=top;align=left;spacingLeft=8;fillColor=none;dashed=1;"
    if node["shape"] in ("class", "entity"):
        style = "whiteSpace=wrap;html=0;align=left;verticalAlign=top;spacingLeft=8;"
    else:
        style = "whiteSpace=wrap;html=0;" + DRAWIO_SHAPES.get(node["shape"], "")
    if fill:
        style += f"fillColor={fill};strokeColor={EDGE_INK};fontColor={INK};"
    return style


def _drawio_edges(out, graph, ids_and_num):
    ids, number = ids_and_num
    for k, edge in enumerate(graph["edges"], 1):
        style = "edgeStyle=orthogonalEdgeStyle;html=0;" + DRAWIO_ARROWS[DG.link_kind(graph, edge)]
        mult = " ".join(m for m in (edge.get("from_mult"), edge.get("to_mult")) if m)
        text = edge["label"] + (f" ({mult})" if mult else "")
        out.append(f'        <mxCell id="p{number}-e{k}" value={_xml_text(text)} style="{style}" edge="1" parent="1" source="{ids[edge["from"]]}" target="{ids[edge["to"]]}">')
        out.append('          <mxGeometry relative="1" as="geometry"/>')
        out.append("        </mxCell>")


def _drawio_page(out, number, item):
    page_name, graph = item
    boxes, (frame_w, frame_h) = DG.layout(graph)
    ids = {n["id"]: f"p{number}-n{k}" for k, n in enumerate(graph["nodes"], 1)}
    out.append(f'  <diagram id="page-{number}" name={_xml_text(page_name)}>')
    out.append(f'    <mxGraphModel dx="{frame_w}" dy="{frame_h}" grid="1" gridSize="10" page="1" pageScale="1" pageWidth="{frame_w + 80}" pageHeight="{frame_h + 80}">')
    out += ["      <root>", '        <mxCell id="0"/>', '        <mxCell id="1" parent="0"/>']
    for node in sorted(graph["nodes"], key=lambda n: n["shape"] != "group"):
        x, y, w, h = boxes[node["id"]]
        text = "\n".join(DG.label_lines(node))
        parent = ids[node["parent"]] if node["parent"] else "1"
        out.append(f'        <mxCell id="{ids[node["id"]]}" value={_xml_text(text)} style="{_drawio_node_style(node)}" vertex="1" parent="{parent}">')
        out.append(f'          <mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>')
        out.append("        </mxCell>")
    _drawio_edges(out, graph, (ids, number))
    out += ["      </root>", "    </mxGraphModel>", "  </diagram>"]


def to_drawio(pages):
    """Render neutral graphs as Draw.io mxfile XML."""
    DG.check_pages(pages)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<mxfile host="prd" version="1">']
    for number, item in enumerate(pages, 1):
        _drawio_page(out, number, item)
    out.append("</mxfile>")
    return "\n".join(out) + "\n"


def _centre(box):
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def _edge_point(box, toward):
    cx, cy = _centre(box)
    dx, dy = toward[0] - cx, toward[1] - cy
    if dx == 0 and dy == 0:
        return cx, cy
    scale = min((box[2] / 2) / abs(dx) if dx else math.inf, (box[3] / 2) / abs(dy) if dy else math.inf)
    return cx + dx * scale, cy + dy * scale


class _ExcalidrawBuilder:
    def __init__(self):
        self.elements = []
        self.counter = 0

    def add(self, kind, **fields):
        self.counter += 1
        base = {
            "type": kind, "angle": 0, "strokeColor": INK, "backgroundColor": "transparent",
            "fillStyle": "solid", "strokeWidth": 1, "strokeStyle": "solid", "roughness": 0,
            "opacity": 100, "groupIds": [], "frameId": None, "roundness": None,
            "seed": self.counter, "version": 1, "versionNonce": self.counter, "isDeleted": False,
            "boundElements": [], "updated": 1, "link": None, "locked": False,
        }
        item = {**base, **fields}
        self.elements.append(item)
        return item

    def add_text(self, eid, pos_and_value, style):
        x, y, value = pos_and_value
        lines = value.split("\n")
        size = style.get("size", 16)
        width = style.get("width") or max(len(ln) for ln in lines) * size * 0.6
        self.add(
            "text", id=eid, x=x, y=y, width=width, height=len(lines) * size * 1.25,
            text=value, originalText=value, fontSize=size, fontFamily=1,
            textAlign=style.get("align", "center"), verticalAlign=style.get("valign", "middle"),
            containerId=style.get("container"), lineHeight=1.25, autoResize=True,
        )

    def _add_node_label(self, node, rect, box_and_id):
        (x, y, w, h), nid = box_and_id
        body = "\n".join(
            ln for line in DG.label_lines(node)
            for ln in (textwrap.wrap(line, max(8, int((w - 16) / 8.5))) or [""])
        )
        if node["shape"] == "group":
            self.add_text(f"{nid}-t", (x + 8, y + 6, body), {"size": 14, "align": "left", "valign": "top"})
            return
        tid = f"{nid}-t"
        rect["boundElements"].append({"id": tid, "type": "text"})
        lines = body.count("\n") + 1
        align = "left" if node["shape"] in ("class", "entity") else "center"
        valign = "top" if node["shape"] in ("class", "entity") else "middle"
        self.add_text(tid, (x + 8, y + max(4, (h - lines * 20) / 2), body),
                      {"container": nid, "width": w - 16, "align": align, "valign": valign})

    def _add_node(self, node, box, nid):
        x, y, w, h = box
        fill = DG.fill_color(node["color"])
        group = node["shape"] == "group"
        rect = self.add(
            "rectangle", id=nid, x=x, y=y, width=w, height=h,
            strokeColor=EDGE_INK if group else INK, strokeStyle="dashed" if group else "solid",
            backgroundColor="transparent" if group or not fill else fill,
            roundness={"type": 3} if node["shape"] in ("rounded", "ellipse", "circle") else None,
        )
        self._add_node_label(node, rect, (box, nid))
        return rect

    def _edge_geometry(self, edge, absolute):
        a, b = absolute[edge["from"]], absolute[edge["to"]]
        if edge["from"] == edge["to"]:
            start = (a[0] + a[2], a[1] + a[3] / 4)
            points = [[0, 0], [40, 0], [40, a[3] / 2], [0, a[3] / 2]]
            return start, (start[0], start[1] + a[3] / 2), points
        start, end = _edge_point(a, _centre(b)), _edge_point(b, _centre(a))
        return start, end, [[0, 0], [end[0] - start[0], end[1] - start[1]]]

    def _add_edge(self, graph, edge, refs):
        aid, absolute, ids, shapes = refs
        link = DG.link_kind(graph, edge)
        start, end, points = self._edge_geometry(edge, absolute)
        arrow = self.add(
            "arrow", id=aid, x=start[0], y=start[1], width=abs(end[0] - start[0]), height=abs(end[1] - start[1]),
            points=points, lastCommittedPoint=None, elbowed=False,
            startBinding={"elementId": ids[edge["from"]], "focus": 0, "gap": 1},
            endBinding={"elementId": ids[edge["to"]], "focus": 0, "gap": 1},
            startArrowhead="arrow" if link == "both" else None,
            endArrowhead="arrow" if link in ("arrow", "dashed", "both") else None,
            strokeColor=EDGE_INK, strokeStyle="dashed" if link in ("dashed", "dotted") else "solid",
        )
        for end_id in dict.fromkeys((edge["from"], edge["to"])):
            shapes[end_id]["boundElements"].append({"id": aid, "type": "arrow"})
        mult = " ".join(m for m in (edge.get("from_mult"), edge.get("to_mult")) if m)
        label = edge["label"] + (f" ({mult})" if mult else "")
        if label:
            arrow["boundElements"].append({"id": f"{aid}-t", "type": "text"})
            self.add_text(f"{aid}-t", ((start[0] + end[0]) / 2 - len(label) * 4.5, (start[1] + end[1]) / 2 - 10, label), {"container": aid, "size": 14})

    def add_page(self, number, item, top):
        page_name, graph = item
        boxes, (_frame_w, frame_h) = DG.layout(graph)
        raw_abs = DG.absolute_boxes(graph, boxes)
        absolute = {k: (v[0], v[1] + top + 50, v[2], v[3]) for k, v in raw_abs.items()}
        ids = {n["id"]: f"p{number}-n{k}" for k, n in enumerate(graph["nodes"], 1)}
        self.add_text(f"p{number}-title", (0, top, page_name or graph["title"]), {"size": 20, "align": "left", "valign": "top"})
        shapes = {}
        for node in sorted(graph["nodes"], key=lambda n: n["shape"] != "group"):
            shapes[node["id"]] = self._add_node(node, absolute[node["id"]], ids[node["id"]])
        for k, edge in enumerate(graph["edges"], 1):
            self._add_edge(graph, edge, (f"p{number}-e{k}", absolute, ids, shapes))
        return top + frame_h + 50 + 120


def to_excalidraw(pages):
    """Render neutral graphs as an Excalidraw v2 JSON scene."""
    DG.check_pages(pages)
    builder, top = _ExcalidrawBuilder(), 0
    for number, item in enumerate(pages, 1):
        top = builder.add_page(number, item, top)
    doc = {
        "type": "excalidraw", "version": 2, "source": "prd", "elements": builder.elements,
        "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {},
    }
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def run_custom(command, pages, out_path):
    """Run user command reading {"pages": [{"name", "graph"}]} JSON on stdin and writing out_path."""
    DG.check_pages(pages)
    try:
        argv = shlex.split(command or "")
    except ValueError as exc:
        raise BadInput(f"the custom command {command!r} cannot be read: {exc}")
    if not argv:
        raise BadInput("the custom command is empty")
    payload = json.dumps(
        {"pages": [{"name": name, "graph": graph} for name, graph in pages]}, ensure_ascii=False
    ).encode("utf-8")
    try:
        done = subprocess.run(argv + [out_path], input=payload, capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BadInput(f"the custom command {argv[0]} did not run: {exc}")
    if done.returncode != 0:
        tail = (done.stdout + b" " + done.stderr).decode("utf-8", "replace").strip()[-600:]
        raise BadInput(f"the custom command {argv[0]} exited {done.returncode}: {tail}")
    if not os.path.exists(out_path):
        raise BadInput(f"the custom command {argv[0]} wrote no file at {out_path}")


WRITERS = MappingProxyType({
    "mermaid": to_mermaid,
    "plantuml": to_plantuml,
    "drawio": to_drawio,
    "excalidraw": to_excalidraw,
})


def find_settings(cwd):
    """The prd settings file in cwd or the nearest folder above it, or None."""
    here = os.path.abspath(cwd)
    while True:
        path = os.path.join(here, SETTINGS_PATH)
        if os.path.isfile(path):
            return path
        if os.path.dirname(here) == here:
            return None
        here = os.path.dirname(here)


def _viewer_name(value, where):
    name = str(value).strip().lower()
    if name not in VIEWERS:
        raise BadInput(f"the viewer {value!r} from {where} is not one of {', '.join(VIEWERS)}")
    return name


def _load_settings(cwd):
    path = find_settings(cwd)
    if not path:
        return {}, None
    try:
        with open(path, encoding="utf-8") as fh:
            settings = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BadInput(f"{path} cannot be read: {exc}")
    if not isinstance(settings, dict):
        raise BadInput(f"{path} is not a JSON object")
    return settings, path


def resolve_viewer(flag_value, cwd):
    """Return (viewer, custom_command) from flag, PRD_VIEWER, settings file, or openflowkit."""
    viewer = None
    if flag_value:
        viewer = _viewer_name(flag_value, "--viewer")
    elif os.environ.get("PRD_VIEWER"):
        viewer = _viewer_name(os.environ["PRD_VIEWER"], "PRD_VIEWER")
    settings, path = _load_settings(cwd) if viewer in (None, "custom") else ({}, None)
    if viewer is None:
        viewer = _viewer_name(settings["viewer"], path) if settings.get("viewer") else "openflowkit"
    if viewer != "custom":
        return viewer, None
    command = settings.get("custom_command")
    if not isinstance(command, str) or not command.strip():
        raise BadInput(f"the viewer custom needs a custom_command in {SETTINGS_PATH}")
    return viewer, command
