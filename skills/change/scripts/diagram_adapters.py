"""Diagram adapters. Python 3 standard library only.

A stage script writes OpenFlow DSL text. This module reads that text in Python, so a drawing needs no Node:

  parse_dsl(text)                  DSL text to a neutral graph
  scene_from_graphs(pages, name)   neutral graphs to a .openflow.json scene
  to_mermaid, to_plantuml, to_drawio, to_excalidraw(pages)   neutral graphs to a viewer file's text
  run_custom(command, pages, out)  neutral graphs to a file, made by a command the user names
  resolve_viewer(flag, cwd)        which viewer the user chose

pages is a list of (page name, graph).

The grammar parse_dsl accepts. These are the line forms the 11 drawing stage scripts and scripts/model-to-ofk.py emit.
Any other line raises stage_contract.BadInput with the line number and the text.

  blank line, and %% comment lines such as "%% ofk 1"
  header, once, before any other line:   flowchart <right|down|left|up>   |   class   |   erd
  title: <text>      icons: <word>      appearance: <word>
  flowchart node:    <id> = "<label>" [<attrs>]          the [<attrs>] part is optional
  node with no id:   "<label>" [<attrs>]                 the id is made from the label
  group:             group [<id> =] "<label>" [<attrs>] {     ...lines...     }      groups nest
  edge:              <from> <op> <to> [: <label>]        the label is quoted or bare text
  class family:      <id> = <label> {  then  +<attribute>  |  ---  |  +<operation>  lines  then  }
                     edge ends may carry a quoted multiplicity: <from> "*" --> "1" <to> : <label>
  erd family:        <id> = "<label>" {  then  "<column>" "<type>" [pk] [fk] [unique] [null|not-null]  lines  then  }
                     edge ops are crow's foot: }o--|| , }o--o| , }o..o|

  <id>      letters, digits, underscore, dot, hyphen. It starts with a letter, a digit or an underscore.
  <op>      -> --> <-> and the class and ER operators made of the characters < > | * o } { . = -
  <label>   a JSON string ("a \\"quoted\\" word", \\n and \\uXXXX work), or in the class family bare text
  <attrs>   comma separated. A shape: rect rounded circle ellipse person cylinder diamond.
            A colour: #hex or blue red green yellow orange gray grey purple.
            A style: bold outline.  A number: width: N, height: N, rank: N.  A place: pin: X,Y

The neutral graph:

  {"family": "flowchart"|"class"|"erd", "direction": "right", "title": "...",
   "nodes": [{"id", "label", "color", "shape", "parent"}, ...],
   "edges": [{"id", "from", "to", "label"}, ...]}

A group is a node whose shape is "group". Its children name it in "parent". A node that has them also carries
"x" and "y" (pin), "width", "height", "rank", "flags" (bold, outline), "attributes" and "methods" (class),
"fields" (erd: name, type, flags) and "line" (the DSL line). An edge also carries "op", and "from_mult" and
"to_mult" when the DSL gave them.
"""
import datetime
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import textwrap
import uuid
import xml.sax.saxutils

import stage_contract as SC

BadInput = SC.BadInput

VIEWERS = ("openflowkit", "mermaid", "plantuml", "drawio", "excalidraw", "custom", "none")
EXTENSIONS = {"mermaid": ".mmd", "plantuml": ".puml", "drawio": ".drawio", "excalidraw": ".excalidraw", "custom": ".out"}
SETTINGS_PATH = os.path.join("plans", "system-design", "prd-settings.json")


# The parser.

ID = r"[A-Za-z0-9_][A-Za-z0-9_.\-]*"
QUOTED = r'"(?:[^"\\]|\\.)*"'
HEADER = re.compile(r"^(flowchart|class|erd)(?:\s+(\w+))?$")
META = re.compile(r"^(title|icons|appearance)\s*:\s*(.*)$")
GROUP = re.compile(rf"^group\s+(?:({ID})\s*=\s*)?({QUOTED})\s*(?:\[([^\]]*)\])?\s*\{{$")
BLOCK = re.compile(rf"^({ID})\s*=\s*(?:({QUOTED})|([^\"\[{{][^{{]*?))\s*\{{$")
NODE = re.compile(rf"^(?:({ID})\s*=\s*)?(?:({QUOTED})|([^\"\[{{][^\[]*?))\s*(?:\[([^\]]*)\])?$")
EDGE = re.compile(rf"^({ID})\s+(?:({QUOTED})\s+)?([<>|*o}}{{.=\-]+)\s+(?:({QUOTED})\s+)?({ID})\s*(?::\s*(?:({QUOTED})|([^\"\[][^\[]*?))?)?\s*(?:\[([^\]]*)\])?$")
OP_PARTS = re.compile(r"--|->|\.\.|=>|<-")
ROW = re.compile(rf"^({QUOTED})\s+({QUOTED})((?:\s+[a-z\-]+)*)$")
SHAPES = ("rect", "rounded", "circle", "ellipse", "person", "cylinder", "diamond")
COLOURS = ("blue", "red", "green", "yellow", "orange", "gray", "grey", "purple")
STYLES = ("bold", "outline")
NUMBERS = ("width", "height", "rank")
COLUMN_FLAGS = ("pk", "fk", "unique", "null", "not-null")
PIN = re.compile(r"\bpin\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")


def _unquote(token):
    try:
        value = json.loads(token)
        if isinstance(value, str):
            return value
    except ValueError:
        pass
    return token[1:-1].replace('\\"', '"')


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "node"


def _number(text):
    value = float(text)
    return int(value) if value == int(value) else value


def _attrs(text, fail):
    out = {"color": None, "shape": None, "flags": []}
    if text is None:
        return out
    pin = PIN.search(text)
    if pin:
        out["x"], out["y"] = _number(pin.group(1)), _number(pin.group(2))
        text = text[:pin.start()] + text[pin.end():]
    for item in (i.strip() for i in text.split(",")):
        key, colon, value = (p.strip() for p in item.partition(":"))
        if not item:
            continue
        if colon and key in NUMBERS and re.fullmatch(r"-?\d+(?:\.\d+)?", value):
            out[key] = _number(value)
        elif re.fullmatch(r"#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}", item) or item in COLOURS:
            out["color"] = item
        elif item in SHAPES:
            out["shape"] = item
        elif item in STYLES:
            out["flags"].append(item)
        else:
            fail(f"the attribute {item!r} is not one the adapters know")
    return out


def parse_dsl(text):
    """The neutral graph of one DSL text. Bad input, with the line number and the text, for a line the grammar lacks."""
    family = direction = title = None
    nodes, edges, stack, by_id, pending = [], [], [], {}, []
    pair_count = {}

    def declare(node_id, label, line_number, parent, shape, attrs, fail):
        if node_id is None:
            node_id = _slug(label)
            while node_id in by_id:
                node_id += "-x"
        if node_id in by_id:
            fail(f"the id {node_id} is already declared at line {by_id[node_id]['line']}")
        node = {"id": node_id, "label": label, "color": attrs["color"], "shape": attrs["shape"] or shape, "parent": parent}
        for key in ("x", "y", "width", "height", "rank"):
            if key in attrs:
                node[key] = attrs[key]
        if attrs["flags"]:
            node["flags"] = attrs["flags"]
        node["line"] = line_number
        by_id[node_id] = node
        nodes.append(node)
        return node

    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()

        def fail(why, number=number, line=line):
            raise BadInput(f"DSL line {number}: {why}: {line}")

        if not line or line.startswith("%%"):
            continue
        top = stack[-1] if stack else None
        if top and top["kind"] == "class":
            if line == "}":
                stack.pop()
            elif line == "---":
                top["divided"] = True
            elif line[0] in "+-#~":
                top["node"].setdefault("methods" if top["divided"] else "attributes", []).append(line)
            else:
                fail("a class body holds + - # ~ member lines and ---")
            continue
        if top and top["kind"] == "entity":
            if line == "}":
                stack.pop()
                continue
            row = ROW.match(line)
            flags = row.group(3).split() if row else []
            if not row or any(f not in COLUMN_FLAGS for f in flags):
                fail('an entity body holds "column" "type" [pk] [fk] [unique] [null|not-null] lines')
            top["node"].setdefault("fields", []).append({"name": _unquote(row.group(1)), "type": _unquote(row.group(2)), "flags": flags})
            continue
        if line == "}":
            if not stack:
                fail("a } with no open group")
            stack.pop()
            continue
        header = HEADER.match(line)
        if header:
            if family:
                fail("a second header")
            family, direction = header.group(1), header.group(2) or "down"
            continue
        meta = META.match(line)
        if meta:
            if meta.group(1) == "title":
                title = meta.group(2).strip()
            continue
        if family is None:
            fail("a line before the header (flowchart, class or erd)")
        parent = top["node"]["id"] if top else None
        group = GROUP.match(line)
        if group:
            attrs = _attrs(group.group(3), fail)
            node = declare(group.group(1), _unquote(group.group(2)), number, parent, "group", {**attrs, "shape": None}, fail)
            stack.append({"kind": "group", "node": node, "divided": False, "line": number})
            continue
        block = BLOCK.match(line)
        if block and family in ("class", "erd"):
            label = _unquote(block.group(2)) if block.group(2) else block.group(3).strip()
            kind = "class" if family == "class" else "entity"
            node = declare(block.group(1), label, number, parent, kind, _attrs(None, fail), fail)
            stack.append({"kind": kind, "node": node, "divided": False, "line": number})
            continue
        edge = EDGE.match(line)
        if edge and OP_PARTS.search(edge.group(3)):
            a, m1, op, m2, b, quoted, plain, _ports = edge.groups()
            label = _unquote(quoted) if quoted else (plain or "")
            edges.append({"line": number, "from": a, "to": b, "op": op, "label": label, "m1": m1, "m2": m2})
            pending.append((number, line))
            continue
        node = NODE.match(line)
        if node and (node.group(2) or (family == "class" and node.group(1))):
            label = _unquote(node.group(2)) if node.group(2) else node.group(3).strip()
            declare(node.group(1), label, number, parent, "class" if family == "class" else "rect", _attrs(node.group(4), fail), fail)
            continue
        fail("not a line the adapters know")
    if stack:
        raise BadInput(f"DSL line {stack[-1]['line']}: this {stack[-1]['kind']} is never closed with }}: {stack[-1]['node']['label']}")
    if family is None:
        raise BadInput("the DSL has no header (flowchart, class or erd)")
    out = []
    for e, (number, line) in zip(edges, pending):
        for end in (e["from"], e["to"]):
            if end not in by_id:
                raise BadInput(f"DSL line {number}: the edge names {end}, which no line declares: {line}")
        pair = (e["from"], e["to"])
        pair_count[pair] = pair_count.get(pair, 0) + 1
        if family == "flowchart":
            edge_id = f"edge:{e['from']}->{e['to']}:{pair_count[pair]}"
        else:
            edge_id = f"rel:{e['from']}->{e['to']}:{len(out) + 1}"
        item = {"id": edge_id, "from": e["from"], "to": e["to"], "label": e["label"],
                "op": e["op"], "line": e["line"]}
        if e["m1"]:
            item["from_mult"] = _unquote(e["m1"])
        if e["m2"]:
            item["to_mult"] = _unquote(e["m2"])
        out.append(item)
    return {"family": family, "direction": direction, "title": title or "", "nodes": nodes, "edges": out}


# Shared pieces of the writers.

NAMED = {"blue": "#dbeafe", "red": "#fee2e2", "green": "#dcfce7", "yellow": "#fef9c3", "orange": "#ffedd5",
         "gray": "#e5e7eb", "grey": "#e5e7eb", "purple": "#ede9fe"}
INK, EDGE_INK, BOX_STROKE = "#0f172a", "#475569", "#cbd5e1"


def _fill(color):
    """A #hex colour for a colour the DSL gave, or None."""
    return NAMED.get(color, color) if color else None


def _link_kind(graph, edge):
    """How an edge looks, one of arrow, dashed, both, line, dotted. The viewer files draw these four in their own way."""
    op = edge.get("op", "->")
    if ".." in op:
        return "dotted"
    if op == "<->":
        return "both"
    if graph["family"] == "flowchart":
        return "dashed" if op == "-->" else "arrow"
    return "arrow" if op.endswith(">") and not op.endswith("|>") else "line"


def _members(node):
    """The text lines of a class or an entity: its attributes, then its operations, as the DSL wrote them."""
    if node["shape"] == "class":
        return list(node.get("attributes", [])) + (["---"] if node.get("methods") else []) + list(node.get("methods", []))
    if node["shape"] == "entity":
        return [f"{f['name']} : {f['type']}" + "".join(f" {x}" for x in f["flags"]) for f in node.get("fields", [])]
    return []


def _label_lines(node):
    return [node["label"]] + _members(node)


def _children(graph):
    kids = {}
    for node in graph["nodes"]:
        kids.setdefault(node["parent"], []).append(node)
    return kids


def _check_pages(pages):
    if not pages:
        raise BadInput("nothing to draw")
    return pages


# The layout. Every viewer file and the scene use the same boxes.

GAP, LAYER_GAP, STACK_MAX = 24, 60, 8
GROUP_PAD = (22, 54, 22, 22)  # left, top, right, bottom
ROOT_PAD = (28, 72, 28, 40)


def _size(node):
    """The box of a node that holds no other node, as (width, height)."""
    if node["shape"] == "class":
        longest = max(len(line) for line in _label_lines(node))
        w, h = max(240, longest * 7 + 30), 36 + 22 * len(_members(node))
    elif node["shape"] == "entity":
        longest = max(len(line) for line in _label_lines(node))
        w, h = max(260, longest * 8 + 40), 36 + 24 * len(_members(node))
    elif node["shape"] == "circle":
        w = h = 72
    elif node["shape"] == "cylinder":
        w, h = 120, 64
    else:
        chars = len(node["label"])
        w = min(360, max(120, chars * 7 + 28))
        h = 52 + 18 * max(0, math.ceil(chars * 7 / 330) - 1)
    return node.get("width", w), node.get("height", h)


def _rank(items, links):
    """The layer of each item. Back edges of a cycle are dropped, then each item sits one layer after its latest predecessor."""
    order = {k: i for i, k in enumerate(items)}
    out = {k: [] for k in items}
    for a, b in links:
        out[a].append(b)
    state, finish = {}, []
    for root in items:
        if root in state:
            continue
        state[root] = 1
        todo = [(root, iter(sorted(out[root], key=order.get)))]
        while todo:
            node, it = todo[-1]
            for nxt in it:
                if state.get(nxt) == 1:
                    continue
                if nxt not in state:
                    state[nxt] = 1
                    todo.append((nxt, iter(sorted(out[nxt], key=order.get))))
                    break
            else:
                state[node] = 2
                finish.append(node)
                todo.pop()
    done = {k: i for i, k in enumerate(reversed(finish))}
    rank = {k: 0 for k in items}
    for k in reversed(finish):
        for nxt in out[k]:
            if done[nxt] > done[k]:
                rank[nxt] = max(rank[nxt], rank[k] + 1)
    return rank


def _arrange(items, sizes, links, horizontal):
    """Places items in layers. Returns {id: (x, y)} and the (width, height) they fill."""
    rank = _rank(items, links)
    layers = {}
    for k in items:
        layers.setdefault(rank[k], []).append(k)
    columns = []
    for r in sorted(layers):
        ids = layers[r]
        columns += [ids[i:i + STACK_MAX] for i in range(0, len(ids), STACK_MAX)]
    main_at, spans = 0, []
    for column in columns:
        cross = sum(sizes[k][1 if horizontal else 0] for k in column) + GAP * (len(column) - 1)
        main = max(sizes[k][0 if horizontal else 1] for k in column)
        spans.append((main_at, main, cross))
        main_at += main + LAYER_GAP
    widest, total_main = max(c for _, _, c in spans), main_at - LAYER_GAP
    pos = {}
    for column, (start, _, cross) in zip(columns, spans):
        at = (widest - cross) // 2
        for k in column:
            w, h = sizes[k]
            pos[k] = (start, at) if horizontal else (at, start)
            at += (h if horizontal else w) + GAP
    return pos, ((total_main, widest) if horizontal else (widest, total_main))


def layout(graph):
    """Boxes for every node. Returns {id: (x, y, w, h)}, each x and y relative to the node's parent, and the page frame (w, h)."""
    kids = _children(graph)
    by_id = {n["id"]: n for n in graph["nodes"]}
    horizontal = graph["direction"] in ("right", "left")
    boxes, sizes = {}, {}

    def inside(container, node_id):
        """The child of container that holds node_id, or None."""
        while node_id is not None:
            parent = by_id[node_id]["parent"]
            if parent == container:
                return node_id
            node_id = parent
        return None

    def fill(container, pad):
        members = kids.get(container, [])
        for node in members:
            if node["shape"] == "group":
                sizes[node["id"]] = fill(node["id"], GROUP_PAD)
            else:
                sizes[node["id"]] = _size(node)
        pinned = [n["id"] for n in members if "x" in n and "y" in n]
        loose = [n["id"] for n in members if n["id"] not in pinned]
        pos = {k: (by_id[k]["x"], by_id[k]["y"]) for k in pinned}
        right = max([x + sizes[k][0] for k, (x, _) in pos.items()], default=0)
        bottom = max([y + sizes[k][1] for k, (_, y) in pos.items()], default=0)
        if loose:
            links = []
            for e in graph["edges"]:
                a, b = inside(container, e["from"]), inside(container, e["to"])
                if a and b and a != b and a in loose and b in loose:
                    links.append((a, b))
            placed, (w, h) = _arrange(loose, sizes, links, horizontal)
            dx, dy = pad[0], pad[1] + (bottom + GAP if pinned else 0)
            for k, (x, y) in placed.items():
                pos[k] = (x + dx, y + dy)
            right, bottom = max(right, w + pad[0]), max(bottom, h + dy)
        for k, (x, y) in pos.items():
            boxes[k] = (x, y, sizes[k][0], sizes[k][1])
        return max(right, pad[0]) + pad[2], max(bottom, pad[1]) + pad[3]

    return boxes, fill(None, ROOT_PAD)


def _absolute(graph, boxes):
    """Every box with x and y from the page frame's corner."""
    by_id = {n["id"]: n for n in graph["nodes"]}
    out = {}
    for node in graph["nodes"]:
        x = y = 0
        at = node["id"]
        while at is not None:
            bx, by, _, _ = boxes[at]
            x, y, at = x + bx, y + by, by_id[at]["parent"]
        out[node["id"]] = (x, y, boxes[node["id"]][2], boxes[node["id"]][3])
    return out


# The scene, as `openflowkit convert` writes it.

def _assign_ports(graph, spots):
    """Edge ports of a flowchart. Returns ({node id: [port]}, {(edge id, "source" or "target"): port id}).
    An arrow leaves the side of a node that faces the other end. Arrows on one side are ordered by the other end's position and spaced evenly."""
    sides = {}
    for e in graph["edges"]:
        (ax, ay, aw, ah), (bx, by, bw, bh) = spots[e["from"]], spots[e["to"]]
        a, b = (ax + aw / 2, ay + ah / 2), (bx + bw / 2, by + bh / 2)
        if abs(b[0] - a[0]) >= abs(b[1] - a[1]):
            first, second, along = ("right", "left", 1) if b[0] >= a[0] else ("left", "right", 1)
        else:
            first, second, along = ("bottom", "top", 0) if b[1] >= a[1] else ("top", "bottom", 0)
        sides.setdefault((e["from"], first), []).append((b[along], e["id"], "source"))
        sides.setdefault((e["to"], second), []).append((a[along], e["id"], "target"))
    ports, used = {}, {}
    for (node_id, side), ends in sides.items():
        for k, (_, edge_id, role) in enumerate(sorted(ends, key=lambda t: t[0]), 1):
            ports.setdefault(node_id, []).append({"id": f"{side}-{k}", "side": side, "offset": round(k / (len(ends) + 1), 3)})
            used[(edge_id, role)] = f"{side}-{k}"
    return ports, used


def _stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _scene_page(graph, page_id, page_name):
    boxes, (frame_w, frame_h) = layout(graph)
    ports, used = _assign_ports(graph, _absolute(graph, boxes)) if graph["family"] == "flowchart" else ({}, {})
    root_id = "dsl-" + hashlib.sha1(json.dumps(graph, sort_keys=True).encode()).hexdigest()[:6]
    transform = lambda x, y: {"translation": {"x": x, "y": y}, "rotationRadians": 0, "scale": {"x": 1, "y": 1}}
    base = {"layerId": "default", "ports": [], "extensions": {}}
    nodes = [{"id": root_id, "kind": "frame", "parentId": None, **base, "zIndex": 0, "transform": transform(160, 80),
              "size": {"width": frame_w, "height": frame_h}, "content": {"label": graph["title"]}, "appearance": {},
              "metadata": {"dsl": {"family": graph["family"], "version": 1, "direction": graph["direction"], "title": graph["title"]}}}]
    ordered = [n for n in graph["nodes"] if n["shape"] == "group"] + [n for n in graph["nodes"] if n["shape"] != "group"]
    for z, node in enumerate(ordered, 1):
        x, y, w, h = boxes[node["id"]]
        dsl = {"id": node["id"], "line": node["line"]}
        if node["shape"] == "group":
            kind, content, look = "frame", {"label": node["label"]}, {}
        elif node["shape"] == "class":
            kind = "class"
            content = {"label": node["label"], **{k: node[a] for k, a in (("classAttributes", "attributes"), ("classMethods", "methods")) if node.get(a)}}
            look = {}
        elif node["shape"] == "entity":
            kind = "er_entity"
            fields = []
            for f in node.get("fields", []):
                fields.append({"name": f["name"], "dataType": f["type"], **{k: True for k, flag in (
                    ("isPrimaryKey", "pk"), ("isForeignKey", "fk"), ("isUnique", "unique"), ("isNotNull", "not-null"), ("isNullable", "null")) if flag in f["flags"]}})
            content, look = {"label": node["label"], "erFields": fields}, {}
        else:
            kind = "process"
            content = {"label": node["label"], "shape": "rectangle" if node["shape"] == "rect" else node["shape"]}
            fill = _fill(node["color"])
            look = {"fill": fill or "#ffffff", "stroke": fill or BOX_STROKE, "textColor": INK}
            if "outline" in node.get("flags", []):
                look = {"fill": "#ffffff", "stroke": "#000000", "textColor": "#000000"}
            if fill:
                dsl["color"] = node["color"]
        nodes.append({"id": node["id"], "kind": kind, "parentId": node["parent"] or root_id, **base, "ports": ports.get(node["id"], []), "zIndex": z,
                      "transform": transform(x, y), "size": {"width": w, "height": h}, "content": content, "appearance": look,
                      "metadata": {"dsl": dsl}})
    connectors, labelled = [], 0
    for e in graph["edges"]:
        link = _link_kind(graph, e)
        look = {} if graph["family"] != "flowchart" else {**({"dashPattern": "dashed"} if link == "dashed" else {}),
                                                          **({"markerStart": "arrow"} if link == "both" else {}), "markerEnd": "arrow"}
        meta = {"line": e["line"]}
        semantics = {}
        if graph["family"] != "flowchart":
            semantics = {"classRelation" if graph["family"] == "class" else "erRelation": e["op"]}
            meta.update(structuredRelation=e["op"], **{k: e[m] for k, m in (("sourceCardinality", "from_mult"), ("targetCardinality", "to_mult")) if m in e})
        labels = []
        if e["label"]:
            labelled += 1
            label_id = f"rel-label-{labelled}" if graph["family"] != "flowchart" else e["id"][len("edge:"):] + ":label"
            labels = [{"id": label_id, "text": e["label"], "pathRatio": 0.5, "offset": {"x": 0, "y": 0}, "metadata": {}}]
        end = lambda node_id, role: {"nodeId": node_id, "portId": used.get((e["id"], role)), "anchor": None, "point": None}
        connectors.append({"id": e["id"], "source": end(e["from"], "source"), "target": end(e["to"], "target"),
                           "route": {"kind": "orthogonal", "ownership": "automatic"}, "waypoints": [], "labels": labels,
                           "appearance": look, "semantics": semantics, "metadata": {"dsl": meta}, "extensions": {}})
    return {"id": page_id, "name": page_name, "diagramKind": graph["family"],
            "layers": [{"id": "default", "name": "Default", "visible": True, "locked": False}],
            "nodes": nodes, "connectors": connectors, "metadata": {}, "extensions": {}}


def place_pinned_groups(scene, pages):
    """Moves each pinned group of a scene that `openflowkit convert` wrote to its pin. The command line lays a group out by
    itself and ignores `pin:` on it, while it honors a pin on a plain node. The page frame is resized to hold the moved
    groups, and each arrow end takes the side that faces the other end, as the built-in converter draws it."""
    if len(pages) != len(scene["pages"]):
        return
    for page, (_, graph) in zip(scene["pages"], pages):
        pins = {n["id"]: (n["x"], n["y"]) for n in graph["nodes"] if n["shape"] == "group" and "x" in n and "y" in n}
        if graph["family"] != "flowchart" or not pins:
            continue
        nodes = {n["id"]: n for n in page["nodes"]}
        for node_id, (x, y) in pins.items():
            nodes[node_id]["transform"]["translation"] = {"x": x, "y": y}
        root = next(n for n in page["nodes"] if n["parentId"] is None)
        kids = [n for n in page["nodes"] if n["parentId"] == root["id"]]
        root["size"] = {"width": max(n["transform"]["translation"]["x"] + n["size"]["width"] for n in kids) + ROOT_PAD[2],
                        "height": max(n["transform"]["translation"]["y"] + n["size"]["height"] for n in kids) + ROOT_PAD[2]}
        spots = {}
        for node in page["nodes"]:
            x = y = 0
            at = node
            while at["parentId"] is not None:
                x, y, at = x + at["transform"]["translation"]["x"], y + at["transform"]["translation"]["y"], nodes[at["parentId"]]
            spots[node["id"]] = (x, y, node["size"]["width"], node["size"]["height"])
        ports, used = _assign_ports(graph, spots)
        port = {(node_id, p["id"]): p for node_id, listed in ports.items() for p in listed}
        for connector in page["connectors"]:
            for role in ("source", "target"):
                end = connector[role]
                spot = port[(end["nodeId"], used[(connector["id"], role)])]
                end["anchor"] = {"kind": "side", "side": spot["side"], "ratio": spot["offset"]}


def scene_from_graphs(pages, name):
    """One .openflow.json document, one page per (page name, graph). Has the keys `openflowkit convert` writes."""
    _check_pages(pages)
    scene_id, now = str(uuid.uuid4()), _stamp()
    return {"format": "openflowkit.scene", "schemaVersion": 1, "id": scene_id, "name": name, "createdAt": now, "updatedAt": now,
            "pages": [_scene_page(g, f"{scene_id}:page-{n}", page_name) for n, (page_name, g) in enumerate(pages, 1)],
            "metadata": {}, "extensions": {}}


# Mermaid. One flowchart. With several pages, each page is a subgraph.

MERMAID_DIRECTION = {"right": "LR", "left": "RL", "down": "TB", "up": "BT"}
MERMAID_LINKS = {"arrow": "-->", "dashed": "-.->", "both": "<-->", "line": "---", "dotted": "-.-"}


def _mm_text(text):
    """A label inside double quotes. The characters that end a quote or start a link become entity codes."""
    text = str(text).replace("#", "#35;").replace("&", "#amp;").replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")
    text = re.sub(r"-{3,}", lambda m: "─" * len(m.group(0)), text)
    return re.sub(r"\r\n|\r|\n", "<br/>", text)


def _mm_comment(text):
    return re.sub(r"\s+", " ", re.sub(r"-{2,}", "-", str(text)).replace(">", "›")).strip()


def to_mermaid(pages):
    _check_pages(pages)
    multi, out = len(pages) > 1, []
    out.append("flowchart " + MERMAID_DIRECTION.get(pages[0][1]["direction"], "TB"))
    for number, (page_name, graph) in enumerate(pages, 1):
        pad = "  " * (2 if multi else 1)
        prefix = f"p{number}n" if multi else "n"
        ids = {n["id"]: f"{prefix}{k}" for k, n in enumerate(graph["nodes"], 1)}
        kids = _children(graph)
        if multi:
            out.append(f'  subgraph p{number}["{_mm_text(page_name)}"]')
            out.append(f"    direction {MERMAID_DIRECTION.get(graph['direction'], 'TB')}")
        else:
            out.append(f"  %% {_mm_comment(graph['title'] or page_name)}")

        def emit(parent, depth):
            for node in kids.get(parent, []):
                ind, nid = pad + "  " * depth, ids[node["id"]]
                text = _mm_text("\n".join(_label_lines(node)))
                if node["shape"] == "group":
                    out.append(f'{ind}subgraph {nid}["{text}"]')
                    emit(node["id"], depth + 1)
                    out.append(f"{ind}end")
                else:
                    wrap = {"rounded": ('("', '")'), "circle": ('(("', '"))'), "ellipse": ('(["', '"])'), "cylinder": ('[("', '")]')}
                    left, right = wrap.get(node["shape"], ('["', '"]'))
                    out.append(f"{ind}{nid}{left}{text}{right}")
        emit(None, 0)
        for e in graph["edges"]:
            link = MERMAID_LINKS[_link_kind(graph, e)]
            label = f'|"{_mm_text(e["label"])}"|' if e["label"] else ""
            out.append(f"{pad}{ids[e['from']]} {link}{label} {ids[e['to']]}")
        for node in graph["nodes"]:
            fill = _fill(node["color"])
            if fill and node["shape"] != "group":
                out.append(f"{pad}style {ids[node['id']]} fill:{fill},stroke:{fill},color:{INK}")
        if multi:
            out.append("  end")
    return "\n".join(out) + "\n"


# PlantUML. One @startuml block per page.

PLANTUML_LINKS = {"arrow": "-->", "dashed": "..>", "both": "<-->", "line": "--", "dotted": ".."}
PLANTUML_BOXES = {"rect": "rectangle", "rounded": "rectangle", "circle": "circle", "ellipse": "usecase", "person": "actor",
                  "cylinder": "database", "diamond": "rectangle"}


def _pu_text(text):
    return re.sub(r"\r\n|\r|\n", "\\\\n", str(text).replace('"', "'"))


def to_plantuml(pages):
    _check_pages(pages)
    out = []
    for page_name, graph in pages:
        ids = {n["id"]: f"n{k}" for k, n in enumerate(graph["nodes"], 1)}
        kids = _children(graph)
        out += ["@startuml", f"title {_pu_text(graph['title'] or page_name)}"]
        if graph["direction"] in ("right", "left"):
            out.append("left to right direction")

        def emit(parent, depth):
            ind = "  " * depth
            for node in kids.get(parent, []):
                nid, label = ids[node["id"]], _pu_text(node["label"])
                colour = f" {_fill(node['color'])}" if _fill(node["color"]) else ""
                if node["shape"] == "group":
                    out.append(f'{ind}package "{label}" as {nid} {{')
                    emit(node["id"], depth + 1)
                    out.append(f"{ind}}}")
                elif node["shape"] == "class":
                    out.append(f'{ind}class "{label}" as {nid} {{')
                    out.extend(f"{ind}  {'--' if line == '---' else line.replace('{', '(').replace('}', ')')}" for line in _members(node))
                    out.append(f"{ind}}}")
                elif node["shape"] == "entity":
                    out.append(f'{ind}entity "{label}" as {nid} {{')
                    for f in node.get("fields", []):
                        marks = "".join(f" <<{m.upper()}>>" for m in f["flags"] if m in ("pk", "fk", "unique"))
                        star = "* " if "not-null" in f["flags"] else ""
                        out.append(f"{ind}  {star}{_pu_text(f['name'])} : {_pu_text(f['type'])}{marks}")
                    out.append(f"{ind}}}")
                else:
                    out.append(f'{ind}{PLANTUML_BOXES[node["shape"]]} "{label}" as {nid}{colour}')
        emit(None, 0)
        for e in graph["edges"]:
            a, b = ids[e["from"]], ids[e["to"]]
            if graph["family"] == "flowchart":
                line = f"{a} {PLANTUML_LINKS[_link_kind(graph, e)]} {b}"
            else:
                m1 = f' "{_pu_text(e["from_mult"])}"' if e.get("from_mult") else ""
                m2 = f' "{_pu_text(e["to_mult"])}"' if e.get("to_mult") else ""
                line = f"{a}{m1} {e['op']}{m2} {b}"
            out.append(line + (f" : {_pu_text(e['label'])}" if e["label"] else ""))
        out.append("@enduml")
    return "\n".join(out) + "\n"


# Draw.io. One mxGraphModel per page.

DRAWIO_ARROWS = {"arrow": "endArrow=classic;", "dashed": "dashed=1;endArrow=classic;", "both": "startArrow=classic;endArrow=classic;",
                 "line": "endArrow=none;", "dotted": "dashed=1;endArrow=none;"}
DRAWIO_SHAPES = {"rounded": "rounded=1;", "circle": "ellipse;aspect=fixed;", "ellipse": "ellipse;", "person": "shape=actor;",
                 "cylinder": "shape=cylinder3;", "diamond": "rhombus;"}


def _xml_text(text):
    """A string for an XML attribute, with the control characters XML cannot hold left out."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", str(text))
    return xml.sax.saxutils.quoteattr(clean, {"\n": "&#xa;", "\r": "&#xd;", "\t": "&#x9;"})


def to_drawio(pages):
    _check_pages(pages)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<mxfile host="prd" version="1">']
    for number, (page_name, graph) in enumerate(pages, 1):
        boxes, (frame_w, frame_h) = layout(graph)
        ids = {n["id"]: f"p{number}-n{k}" for k, n in enumerate(graph["nodes"], 1)}
        out.append(f'  <diagram id="page-{number}" name={_xml_text(page_name)}>')
        out.append(f'    <mxGraphModel dx="{frame_w}" dy="{frame_h}" grid="1" gridSize="10" page="1" pageScale="1" '
                   f'pageWidth="{frame_w + 80}" pageHeight="{frame_h + 80}">')
        out += ["      <root>", '        <mxCell id="0"/>', '        <mxCell id="1" parent="0"/>']
        for node in sorted(graph["nodes"], key=lambda n: n["shape"] != "group"):
            x, y, w, h = boxes[node["id"]]
            fill = _fill(node["color"])
            text = "\n".join(_label_lines(node))
            if node["shape"] == "group":
                style = "container=1;collapsible=0;whiteSpace=wrap;html=0;verticalAlign=top;align=left;spacingLeft=8;fillColor=none;dashed=1;"
            elif node["shape"] in ("class", "entity"):
                style = "whiteSpace=wrap;html=0;align=left;verticalAlign=top;spacingLeft=8;"
            else:
                style = "whiteSpace=wrap;html=0;" + DRAWIO_SHAPES.get(node["shape"], "")
            if fill and node["shape"] != "group":
                style += f"fillColor={fill};strokeColor={EDGE_INK};fontColor={INK};"
            parent = ids[node["parent"]] if node["parent"] else "1"
            out.append(f'        <mxCell id="{ids[node["id"]]}" value={_xml_text(text)} style="{style}" vertex="1" parent="{parent}">')
            out.append(f'          <mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>')
            out.append("        </mxCell>")
        for k, e in enumerate(graph["edges"], 1):
            style = "edgeStyle=orthogonalEdgeStyle;html=0;" + DRAWIO_ARROWS[_link_kind(graph, e)]
            mult = " ".join(m for m in (e.get("from_mult"), e.get("to_mult")) if m)
            text = e["label"] + (f" ({mult})" if mult else "")
            out.append(f'        <mxCell id="p{number}-e{k}" value={_xml_text(text)} style="{style}" edge="1" parent="1" '
                       f'source="{ids[e["from"]]}" target="{ids[e["to"]]}">')
            out.append('          <mxGeometry relative="1" as="geometry"/>')
            out.append("        </mxCell>")
        out += ["      </root>", "    </mxGraphModel>", "  </diagram>"]
    out.append("</mxfile>")
    return "\n".join(out) + "\n"


# Excalidraw. One scene, the pages stacked top to bottom.

def _centre(box):
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def _edge_point(box, toward):
    """Where the line from the centre of box to the point toward leaves the box."""
    cx, cy = _centre(box)
    dx, dy = toward[0] - cx, toward[1] - cy
    if dx == 0 and dy == 0:
        return cx, cy
    scale = min((box[2] / 2) / abs(dx) if dx else math.inf, (box[3] / 2) / abs(dy) if dy else math.inf)
    return cx + dx * scale, cy + dy * scale


def to_excalidraw(pages):
    _check_pages(pages)
    elements, counter, top = [], [0], 0

    def element(kind, **fields):
        counter[0] += 1
        base = {"type": kind, "angle": 0, "strokeColor": INK, "backgroundColor": "transparent", "fillStyle": "solid",
                "strokeWidth": 1, "strokeStyle": "solid", "roughness": 0, "opacity": 100, "groupIds": [], "frameId": None,
                "roundness": None, "seed": counter[0], "version": 1, "versionNonce": counter[0], "isDeleted": False,
                "boundElements": [], "updated": 1, "link": None, "locked": False}
        item = {**base, **fields}
        elements.append(item)
        return item

    def text(eid, x, y, value, container=None, size=16, align="center", valign="middle", width=None):
        lines = value.split("\n")
        element("text", id=eid, x=x, y=y, width=width or max(len(l) for l in lines) * size * 0.6, height=len(lines) * size * 1.25,
                text=value, originalText=value, fontSize=size, fontFamily=1, textAlign=align, verticalAlign=valign,
                containerId=container, lineHeight=1.25, autoResize=True)

    for number, (page_name, graph) in enumerate(pages, 1):
        boxes, (frame_w, frame_h) = layout(graph)
        absolute = _absolute(graph, boxes)
        shift = lambda box: (box[0], box[1] + top + 50, box[2], box[3])
        absolute = {k: shift(v) for k, v in absolute.items()}
        ids = {n["id"]: f"p{number}-n{k}" for k, n in enumerate(graph["nodes"], 1)}
        text(f"p{number}-title", 0, top, page_name or graph["title"], size=20, align="left", valign="top")
        shapes = {}
        for node in sorted(graph["nodes"], key=lambda n: n["shape"] != "group"):
            x, y, w, h = absolute[node["id"]]
            fill = _fill(node["color"])
            group = node["shape"] == "group"
            shapes[node["id"]] = element("rectangle", id=ids[node["id"]], x=x, y=y, width=w, height=h,
                                         strokeColor=EDGE_INK if group else INK, strokeStyle="dashed" if group else "solid",
                                         backgroundColor="transparent" if group or not fill else fill,
                                         roundness={"type": 3} if node["shape"] in ("rounded", "ellipse", "circle") else None)
            body = "\n".join(l for line in _label_lines(node) for l in (textwrap.wrap(line, max(8, int((w - 16) / 8.5))) or [""]))
            if group:
                text(f"{ids[node['id']]}-t", x + 8, y + 6, body, size=14, align="left", valign="top")
            else:
                lines = body.count("\n") + 1
                tid = f"{ids[node['id']]}-t"
                shapes[node["id"]]["boundElements"].append({"id": tid, "type": "text"})
                text(tid, x + 8, y + max(4, (h - lines * 20) / 2), body, container=ids[node["id"]], width=w - 16,
                     align="left" if node["shape"] in ("class", "entity") else "center",
                     valign="top" if node["shape"] in ("class", "entity") else "middle")
        for k, e in enumerate(graph["edges"], 1):
            a, b = absolute[e["from"]], absolute[e["to"]]
            link = _link_kind(graph, e)
            aid = f"p{number}-e{k}"
            if e["from"] == e["to"]:
                start = (a[0] + a[2], a[1] + a[3] / 4)
                points = [[0, 0], [40, 0], [40, a[3] / 2], [0, a[3] / 2]]
                end = (start[0], start[1] + a[3] / 2)
            else:
                start, end = _edge_point(a, _centre(b)), _edge_point(b, _centre(a))
                points = [[0, 0], [end[0] - start[0], end[1] - start[1]]]
            arrow = element("arrow", id=aid, x=start[0], y=start[1], width=abs(end[0] - start[0]), height=abs(end[1] - start[1]),
                            points=points, lastCommittedPoint=None, elbowed=False,
                            startBinding={"elementId": ids[e["from"]], "focus": 0, "gap": 1},
                            endBinding={"elementId": ids[e["to"]], "focus": 0, "gap": 1},
                            startArrowhead="arrow" if link == "both" else None,
                            endArrowhead="arrow" if link in ("arrow", "dashed", "both") else None,
                            strokeColor=EDGE_INK, strokeStyle="dashed" if link in ("dashed", "dotted") else "solid")
            for end_id in dict.fromkeys((e["from"], e["to"])):
                shapes[end_id]["boundElements"].append({"id": aid, "type": "arrow"})
            mult = " ".join(m for m in (e.get("from_mult"), e.get("to_mult")) if m)
            label = e["label"] + (f" ({mult})" if mult else "")
            if label:
                tid = f"{aid}-t"
                arrow["boundElements"].append({"id": tid, "type": "text"})
                mx, my = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
                text(tid, mx - len(label) * 4.5, my - 10, label, container=aid, size=14)
        top += frame_h + 50 + 120
    doc = {"type": "excalidraw", "version": 2, "source": "prd", "elements": elements,
           "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {}}
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


# A command the user names.

def run_custom(command, pages, out_path):
    """Runs the user's command. It reads {"pages": [{"name", "graph"}]} as UTF-8 JSON on stdin and writes the file named by its first argument."""
    _check_pages(pages)
    try:
        argv = shlex.split(command or "")
    except ValueError as e:
        raise BadInput(f"the custom command {command!r} cannot be read: {e}")
    if not argv:
        raise BadInput("the custom command is empty")
    payload = json.dumps({"pages": [{"name": name, "graph": graph} for name, graph in pages]}, ensure_ascii=False).encode("utf-8")
    try:
        done = subprocess.run(argv + [out_path], input=payload, capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise BadInput(f"the custom command {argv[0]} did not run: {e}")
    if done.returncode != 0:
        tail = (done.stdout + b" " + done.stderr).decode("utf-8", "replace").strip()[-600:]
        raise BadInput(f"the custom command {argv[0]} exited {done.returncode}: {tail}")
    if not os.path.exists(out_path):
        raise BadInput(f"the custom command {argv[0]} wrote no file at {out_path}")


# The viewer the user chose.

WRITERS = {"mermaid": to_mermaid, "plantuml": to_plantuml, "drawio": to_drawio, "excalidraw": to_excalidraw}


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


def resolve_viewer(flag_value, cwd):
    """(viewer, custom command). The order: the --viewer flag, PRD_VIEWER, the settings file above cwd, then openflowkit."""
    viewer, where = None, None
    if flag_value:
        viewer, where = _viewer_name(flag_value, "--viewer"), "--viewer"
    elif os.environ.get("PRD_VIEWER"):
        viewer, where = _viewer_name(os.environ["PRD_VIEWER"], "PRD_VIEWER"), "PRD_VIEWER"
    settings, path = {}, None
    if viewer is None or viewer == "custom":
        path = find_settings(cwd)
        if path:
            try:
                with open(path) as f:
                    settings = json.load(f)
            except (OSError, ValueError) as e:
                raise BadInput(f"{path} cannot be read: {e}")
            if not isinstance(settings, dict):
                raise BadInput(f"{path} is not a JSON object")
    if viewer is None:
        viewer = _viewer_name(settings["viewer"], path) if settings.get("viewer") else "openflowkit"
    if viewer != "custom":
        return viewer, None
    command = settings.get("custom_command")
    if not isinstance(command, str) or not command.strip():
        raise BadInput(f"the viewer custom needs a custom_command in {SETTINGS_PATH}")
    return viewer, command
