"""OpenFlow DSL parser, neutral graph helpers, and deterministic layout engine.

Stdlib-only, Python 3.10+. Shared by diagram_scene.py and diagram_adapters.py.
"""
from __future__ import annotations

import json
import math
import re
from types import MappingProxyType

import stage_contract as SC

BadInput = SC.BadInput

ID = r"[A-Za-z0-9_][A-Za-z0-9_.\-]*"
QUOTED = r'"(?:[^"\\]|\\.)*"'
HEADER = re.compile(r"^(flowchart|class|erd)(?:\s+(\w+))?$")
META = re.compile(r"^(title|icons|appearance)\s*:\s*(.*)$")
GROUP = re.compile(rf"^group\s+(?:({ID})\s*=\s*)?({QUOTED})\s*(?:\[([^\]]*)\])?\s*\{{$")
BLOCK = re.compile(rf"^({ID})\s*=\s*(?:({QUOTED})|([^\"\[{{][^{{]*?))\s*\{{$")
NODE = re.compile(rf"^(?:({ID})\s*=\s*)?(?:({QUOTED})|([^\"\[{{][^\[]*?))\s*(?:\[([^\]]*)\])?$")
EDGE = re.compile(
    rf"^({ID})\s+(?:({QUOTED})\s+)?([<>|*o}}{{.=\-]+)\s+(?:({QUOTED})\s+)?({ID})"
    rf"\s*(?::\s*(?:({QUOTED})|([^\"\[][^\[]*?))?)?\s*(?:\[([^\]]*)\])?$"
)
OP_PARTS = re.compile(r"--|->|\.\.|=>|<-")
ROW = re.compile(rf"^({QUOTED})\s+({QUOTED})((?:\s+[a-z\-]+)*)$")
SHAPES = ("rect", "rounded", "circle", "ellipse", "person", "cylinder", "diamond")
COLOURS = ("blue", "red", "green", "yellow", "orange", "gray", "grey", "purple")
STYLES = ("bold", "outline")
NUMBERS = ("width", "height", "rank")
COLUMN_FLAGS = ("pk", "fk", "unique", "null", "not-null")
PIN = re.compile(r"\bpin\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}")
NUM_TOKEN = re.compile(r"-?\d+(?:\.\d+)?")

NAMED = MappingProxyType({
    "blue": "#dbeafe",
    "red": "#fee2e2",
    "green": "#dcfce7",
    "yellow": "#fef9c3",
    "orange": "#ffedd5",
    "gray": "#e5e7eb",
    "grey": "#e5e7eb",
    "purple": "#ede9fe",
})
INK = "#0f172a"
EDGE_INK = "#475569"
BOX_STROKE = "#cbd5e1"
GAP, LAYER_GAP, STACK_MAX = 24, 60, 8
GROUP_PAD = (22, 54, 22, 22)
ROOT_PAD = (28, 72, 28, 40)


def _unquote(token):
    try:
        value = json.loads(token)
        if isinstance(value, str):
            return value
    except ValueError:
        return token[1:-1].replace('\\"', '"')
    return token[1:-1].replace('\\"', '"')


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "node"


def _number(text):
    value = float(text)
    return int(value) if value == int(value) else value


def _apply_attr_item(out, item, fail):
    key, colon, value = (p.strip() for p in item.partition(":"))
    if colon and key in NUMBERS and NUM_TOKEN.fullmatch(value):
        out[key] = _number(value)
    elif HEX_COLOR.fullmatch(item) or item in COLOURS:
        out["color"] = item
    elif item in SHAPES:
        out["shape"] = item
    elif item in STYLES:
        out["flags"].append(item)
    else:
        fail(f"the attribute {item!r} is not one the adapters know")


def _attrs(text, fail):
    out = {"color": None, "shape": None, "flags": []}
    if text is None:
        return out
    pin = PIN.search(text)
    if pin:
        out["x"], out["y"] = _number(pin.group(1)), _number(pin.group(2))
        text = text[:pin.start()] + text[pin.end():]
    for item in (part.strip() for part in text.split(",")):
        if item:
            _apply_attr_item(out, item, fail)
    return out


class _DslParser:
    def __init__(self, text):
        self.text = text
        self.family = None
        self.direction = None
        self.title = None
        self.nodes = []
        self.edges = []
        self.stack = []
        self.by_id = {}
        self.pending = []

    def _fail(self, number, line, why):
        raise BadInput(f"DSL line {number}: {why}: {line}")

    def _declare(self, spec, attrs, fail):
        node_id, label, number, parent, shape = spec
        if node_id is None:
            node_id = _slug(label)
            while node_id in self.by_id:
                node_id += "-x"
        if node_id in self.by_id:
            fail(f"the id {node_id} is already declared at line {self.by_id[node_id]['line']}")
        node = {
            "id": node_id, "label": label, "color": attrs["color"],
            "shape": attrs["shape"] or shape, "parent": parent, "line": number,
        }
        for key in ("x", "y", "width", "height", "rank"):
            if key in attrs:
                node[key] = attrs[key]
        if attrs["flags"]:
            node["flags"] = attrs["flags"]
        self.by_id[node_id] = node
        self.nodes.append(node)
        return node

    def _parse_class_line(self, top, line, fail):
        if line == "}":
            self.stack.pop()
        elif line == "---":
            top["divided"] = True
        elif line[0] in "+-#~":
            bucket = "methods" if top["divided"] else "attributes"
            top["node"].setdefault(bucket, []).append(line)
        else:
            fail("a class body holds + - # ~ member lines and ---")

    def _parse_entity_line(self, top, line, fail):
        if line == "}":
            self.stack.pop()
            return
        row = ROW.match(line)
        flags = row.group(3).split() if row else []
        if not row or any(f not in COLUMN_FLAGS for f in flags):
            fail('an entity body holds "column" "type" [pk] [fk] [unique] [null|not-null] lines')
        field = {"name": _unquote(row.group(1)), "type": _unquote(row.group(2)), "flags": flags}
        top["node"].setdefault("fields", []).append(field)

    def _parse_preamble(self, line, fail):
        header = HEADER.match(line)
        if header:
            if self.family:
                fail("a second header")
            self.family = header.group(1)
            self.direction = header.group(2) or "down"
            return True
        meta = META.match(line)
        if meta:
            if meta.group(1) == "title":
                self.title = meta.group(2).strip()
            return True
        return False

    def _parse_container(self, line, number, fail):
        parent = self.stack[-1]["node"]["id"] if self.stack else None
        group = GROUP.match(line)
        if group:
            attrs = {**_attrs(group.group(3), fail), "shape": None}
            node = self._declare((group.group(1), _unquote(group.group(2)), number, parent, "group"), attrs, fail)
            self.stack.append({"kind": "group", "node": node, "divided": False, "line": number})
            return True
        block = BLOCK.match(line)
        if block and self.family in ("class", "erd"):
            label = _unquote(block.group(2)) if block.group(2) else block.group(3).strip()
            kind = "class" if self.family == "class" else "entity"
            node = self._declare((block.group(1), label, number, parent, kind), _attrs(None, fail), fail)
            self.stack.append({"kind": kind, "node": node, "divided": False, "line": number})
            return True
        return False

    def _parse_item(self, line, number, fail):
        edge = EDGE.match(line)
        if edge and OP_PARTS.search(edge.group(3)):
            a, m1, op, m2, b, quoted, plain, _ports = edge.groups()
            label = _unquote(quoted) if quoted else (plain or "")
            self.edges.append({"line": number, "from": a, "to": b, "op": op, "label": label, "m1": m1, "m2": m2})
            self.pending.append((number, line))
            return True
        node = NODE.match(line)
        if node and (node.group(2) or (self.family == "class" and node.group(1))):
            parent = self.stack[-1]["node"]["id"] if self.stack else None
            label = _unquote(node.group(2)) if node.group(2) else node.group(3).strip()
            shape = "class" if self.family == "class" else "rect"
            self._declare((node.group(1), label, number, parent, shape), _attrs(node.group(4), fail), fail)
            return True
        return False

    def _dispatch_statement(self, line, number, fail):
        if line == "}":
            if not self.stack:
                fail("a } with no open group")
            self.stack.pop()
            return
        if self._parse_preamble(line, fail):
            return
        if self.family is None:
            fail("a line before the header (flowchart, class or erd)")
        if self._parse_container(line, number, fail) or self._parse_item(line, number, fail):
            return
        fail("not a line the adapters know")

    def _feed_line(self, number, raw):
        line = raw.strip()
        if not line or line.startswith("%%"):
            return
        fail = lambda why: self._fail(number, line, why)
        top = self.stack[-1] if self.stack else None
        if top and top["kind"] == "class":
            self._parse_class_line(top, line, fail)
            return
        if top and top["kind"] == "entity":
            self._parse_entity_line(top, line, fail)
            return
        self._dispatch_statement(line, number, fail)

    def _resolve_edges(self):
        out, pair_count = [], {}
        for edge, (number, line) in zip(self.edges, self.pending):
            for end in (edge["from"], edge["to"]):
                if end not in self.by_id:
                    self._fail(number, line, f"the edge names {end}, which no line declares")
            pair = (edge["from"], edge["to"])
            pair_count[pair] = pair_count.get(pair, 0) + 1
            prefix = "edge" if self.family == "flowchart" else "rel"
            idx = pair_count[pair] if self.family == "flowchart" else len(out) + 1
            item = {
                "id": f"{prefix}:{edge['from']}->{edge['to']}:{idx}",
                "from": edge["from"], "to": edge["to"],
                "label": edge["label"], "op": edge["op"], "line": edge["line"],
            }
            if edge["m1"]:
                item["from_mult"] = _unquote(edge["m1"])
            if edge["m2"]:
                item["to_mult"] = _unquote(edge["m2"])
            out.append(item)
        return out

    def parse(self):
        for number, raw in enumerate(self.text.splitlines(), 1):
            self._feed_line(number, raw)
        if self.stack:
            top = self.stack[-1]
            raise BadInput(f"DSL line {top['line']}: this {top['kind']} is never closed with }}: {top['node']['label']}")
        if self.family is None:
            raise BadInput("the DSL has no header (flowchart, class or erd)")
        return {
            "family": self.family, "direction": self.direction, "title": self.title or "",
            "nodes": self.nodes, "edges": self._resolve_edges(), "source": self.text,
        }


def parse_dsl(text):
    """The neutral graph of one DSL text. Bad input, with the line number and text, for unknown lines."""
    return _DslParser(text).parse()


def fill_color(color):
    """A #hex colour for a colour the DSL gave, or None."""
    return NAMED.get(color, color) if color else None


def link_kind(graph, edge):
    """How an edge looks: one of arrow, dashed, both, line, or dotted."""
    op = edge.get("op", "->")
    if ".." in op:
        return "dotted"
    if op == "<->":
        return "both"
    if graph["family"] == "flowchart":
        return "dashed" if op == "-->" else "arrow"
    return "arrow" if op.endswith(">") and not op.endswith("|>") else "line"


def node_members(node):
    """The text lines of a class or an entity, as the DSL wrote them."""
    if node["shape"] == "class":
        attrs = list(node.get("attributes", []))
        methods = list(node.get("methods", []))
        return attrs + (["---"] if methods else []) + methods
    if node["shape"] == "entity":
        return [
            f"{f['name']} : {f['type']}" + "".join(f" {x}" for x in f["flags"])
            for f in node.get("fields", [])
        ]
    return []


def label_lines(node):
    return [node["label"]] + node_members(node)


def children_by_parent(graph):
    kids = {}
    for node in graph["nodes"]:
        kids.setdefault(node["parent"], []).append(node)
    return kids


def check_pages(pages):
    if not pages:
        raise BadInput("nothing to draw")
    return pages


def _size(node):
    """The box of a node that holds no other node, as (width, height)."""
    shape = node["shape"]
    if shape == "class":
        longest = max(len(line) for line in label_lines(node))
        w, h = max(240, longest * 7 + 30), 36 + 22 * len(node_members(node))
    elif shape == "entity":
        longest = max(len(line) for line in label_lines(node))
        w, h = max(260, longest * 8 + 40), 36 + 24 * len(node_members(node))
    elif shape == "circle":
        w = h = 72
    elif shape == "cylinder":
        w, h = 120, 64
    else:
        chars = len(node["label"])
        w = min(360, max(120, chars * 7 + 28))
        h = 52 + 18 * max(0, math.ceil(chars * 7 / 330) - 1)
    return node.get("width", w), node.get("height", h)


def _dfs_postorder(items, out, order):
    state, finish = {}, []
    for root in items:
        if root in state:
            continue
        state[root] = 1
        todo = [(root, iter(sorted(out[root], key=order.get)))]
        while todo:
            node, it = todo[-1]
            nxt = next((n for n in it if state.get(n) != 1), None)
            if nxt is not None and nxt not in state:
                state[nxt] = 1
                todo.append((nxt, iter(sorted(out[nxt], key=order.get))))
            elif nxt is None:
                state[node] = 2
                finish.append(node)
                todo.pop()
    return finish


def _rank(items, links):
    """Layer of each item with cycle back-edges dropped."""
    order = {k: i for i, k in enumerate(items)}
    out = {k: [] for k in items}
    for a, b in links:
        out[a].append(b)
    finish = _dfs_postorder(items, out, order)
    done = {k: i for i, k in enumerate(reversed(finish))}
    rank = {k: 0 for k in items}
    for k in reversed(finish):
        for nxt in out[k]:
            if done[nxt] > done[k]:
                rank[nxt] = max(rank[nxt], rank[k] + 1)
    return rank


def _stack_columns(items, links):
    rank = _rank(items, links)
    layers = {}
    for k in items:
        layers.setdefault(rank[k], []).append(k)
    columns = []
    for r in sorted(layers):
        ids = layers[r]
        columns += [ids[i:i + STACK_MAX] for i in range(0, len(ids), STACK_MAX)]
    return columns


def _arrange(items, sizes, opts):
    """Places items in layers. Returns {id: (x, y)} and the (width, height) they fill."""
    links, horizontal = opts
    columns = _stack_columns(items, links)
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


class _LayoutState:
    def __init__(self, graph):
        self.graph = graph
        self.kids = children_by_parent(graph)
        self.by_id = {n["id"]: n for n in graph["nodes"]}
        self.horizontal = graph["direction"] in ("right", "left")
        self.boxes = {}
        self.sizes = {}

    def _inside(self, container, node_id):
        while node_id is not None:
            parent = self.by_id[node_id]["parent"]
            if parent == container:
                return node_id
            node_id = parent
        return None

    def _container_links(self, container, loose_set):
        links = []
        for edge in self.graph["edges"]:
            a = self._inside(container, edge["from"])
            b = self._inside(container, edge["to"])
            if a and b and a != b and a in loose_set and b in loose_set:
                links.append((a, b))
        return links

    def fill(self, container, pad):
        members = self.kids.get(container, [])
        for node in members:
            self.sizes[node["id"]] = self.fill(node["id"], GROUP_PAD) if node["shape"] == "group" else _size(node)
        pinned = [n["id"] for n in members if "x" in n and "y" in n]
        loose = [n["id"] for n in members if n["id"] not in pinned]
        pos = {k: (self.by_id[k]["x"], self.by_id[k]["y"]) for k in pinned}
        right = max([x + self.sizes[k][0] for k, (x, _) in pos.items()], default=0)
        bottom = max([y + self.sizes[k][1] for k, (_, y) in pos.items()], default=0)
        if loose:
            links = self._container_links(container, set(loose))
            placed, (w, h) = _arrange(loose, self.sizes, (links, self.horizontal))
            dx, dy = pad[0], pad[1] + (bottom + GAP if pinned else 0)
            for k, (x, y) in placed.items():
                pos[k] = (x + dx, y + dy)
            right, bottom = max(right, w + pad[0]), max(bottom, h + dy)
        for k, (x, y) in pos.items():
            self.boxes[k] = (x, y, self.sizes[k][0], self.sizes[k][1])
        return max(right, pad[0]) + pad[2], max(bottom, pad[1]) + pad[3]


def layout(graph):
    """Boxes for every node relative to parent, and page frame (w, h)."""
    state = _LayoutState(graph)
    frame = state.fill(None, ROOT_PAD)
    return state.boxes, frame


layout_graph = layout


def absolute_boxes(graph, boxes):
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


def assign_ports(graph, spots):
    """Edge ports of a flowchart: ({node_id: [port]}, {(edge_id, role): port_id})."""
    sides = {}
    for edge in graph["edges"]:
        (ax, ay, aw, ah), (bx, by, bw, bh) = spots[edge["from"]], spots[edge["to"]]
        a, b = (ax + aw / 2, ay + ah / 2), (bx + bw / 2, by + bh / 2)
        if abs(b[0] - a[0]) >= abs(b[1] - a[1]):
            first, second, along = ("right", "left", 1) if b[0] >= a[0] else ("left", "right", 1)
        else:
            first, second, along = ("bottom", "top", 0) if b[1] >= a[1] else ("top", "bottom", 0)
        sides.setdefault((edge["from"], first), []).append((b[along], edge["id"], "source"))
        sides.setdefault((edge["to"], second), []).append((a[along], edge["id"], "target"))
    ports, used = {}, {}
    for (node_id, side), ends in sides.items():
        for k, (_, edge_id, role) in enumerate(sorted(ends, key=lambda t: t[0]), 1):
            pid = f"{side}-{k}"
            ports.setdefault(node_id, []).append({"id": pid, "side": side, "offset": round(k / (len(ends) + 1), 3)})
            used[(edge_id, role)] = pid
    return ports, used
