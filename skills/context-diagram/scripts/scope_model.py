"""The one definition of element, interaction, use case and actor for the two scope stages.

Both context_diagram.py and use_cases.py import this file, so a rule of either stage reads the canvas the same way.

The design has no data file for these stages. The copy holds stage-files.json: the canvases (path and pages) and
every change record. A rule reads only the pages that file lists and the canvas each non-retired record names.
It never lists the nodes of a change canvas, which holds stubs of baseline nodes.

Two kinds of rule read this model.
- A presence rule tests a field that the c1v source names. It reads the record body, under the c1v name. A canvas
  node holds only content.label, so a node with no record body fails it.
- A content rule judges what is drawn: a box label, a connector label, a frame, a shape, a colour, a count.
"""
import json
import re

SYSTEM_LABEL = "the system"
NOT_BOX_KINDS = ("frame", "image", "text", "sticky", "note")
NOTE_FILL = "#fef9c3"  # the OpenFlowKit yellow note fill
NON_ELEMENT_KINDS = ("interface", "note", "stage_effect")
UC_NODE = re.compile(r"^uc-?\d+$", re.I)
NUMBERED = re.compile(r"^[A-Za-z]?\d+\.\s")  # a use case label starts with its number: "13. approves each draft", "I15. files the draft"
BLACK, WHITE = ("#000", "#000000", "black"), ("#fff", "#ffffff", "white")


class NotRun:
    """A rule that cannot be judged. The runner reports it with Report.not_run."""

    def __init__(self, reason):
        self.reason = reason


def uniq(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def run_table(report, prefix, table, model):
    """Report each row of a rule table under its own id. A row is (number, class, function). The guide_row of each rule is its rule ID.

    The function returns failing items. For class record they are element IDs. For class stage they are evidence strings.
    It returns NotRun when another rule or a missing input blocks it.
    """
    for number, rule_class, fn in table:
        rid = f"{prefix}.R{number:02d}"
        out = fn(model)
        if isinstance(out, NotRun):
            report.not_run(rid, rid, rule_class, out.reason)
        elif rule_class == "record":
            report.per_record(rid, rid, uniq(out))
        else:
            report.rule(rid, rid, "stage", uniq(out))


class Page:
    def __init__(self, path, raw):
        self.path, self.id = path, raw.get("id")
        self.nodes = {n.get("id"): n for n in raw.get("nodes", []) if isinstance(n, dict)}
        self.connectors = [c for c in raw.get("connectors", []) if isinstance(c, dict)]
        self.children = {}
        for nid, n in self.nodes.items():
            self.children.setdefault(n.get("parentId"), []).append(nid)

    def label(self, nid):
        return ((self.nodes.get(nid) or {}).get("content") or {}).get("label") or ""

    def is_note(self, n):
        meta = (n.get("metadata") or {}).get("dsl")
        color = meta.get("color") if isinstance(meta, dict) else None
        fill = (n.get("appearance") or {}).get("fill")
        return n.get("kind") in ("sticky", "note") or color == "yellow" or (isinstance(fill, str) and fill.lower() == NOTE_FILL)

    def is_box(self, n):
        return n.get("kind") not in NOT_BOX_KINDS and not self.is_note(n) and not (n.get("metadata") or {}).get("inspo")

    def is_use_case_box(self, n):
        """A use case on a diagram: an ellipse, or a box whose label starts with its number. A gate or a note is neither."""
        label = ((n.get("content") or {}).get("label")) or ""
        return n.get("kind") == "process" and self.is_box(n) and ((n.get("content") or {}).get("shape") == "ellipse" or bool(NUMBERED.match(label)))

    def is_diagram_frame(self, n):
        meta = (n.get("metadata") or {}).get("dsl")
        return n.get("kind") == "frame" and isinstance(meta, dict) and "source" in meta

    def groups(self, diagram_frame=None):
        """The frames drawn inside a diagram frame. In a context diagram each one is the boundary of the system."""
        out = []
        for nid, n in self.nodes.items():
            parent = self.nodes.get(n.get("parentId"))
            if n.get("kind") == "frame" and parent is not None and self.is_diagram_frame(parent) \
                    and (diagram_frame is None or n.get("parentId") == diagram_frame):
                out.append(nid)
        return out

    def labelled(self, text):
        return [nid for nid, n in self.nodes.items() if n.get("kind") == "frame" and self.label(nid).strip().lower() == text]

    def inside(self, nid, frames):
        """True when the node is one of the frames or sits anywhere below one."""
        seen = set()
        while nid is not None and nid not in seen:
            if nid in frames:
                return True
            seen.add(nid)
            nid = (self.nodes.get(nid) or {}).get("parentId")
        return False

    def boxes_in(self, frame):
        out, stack = [], list(self.children.get(frame, []))
        while stack:
            nid = stack.pop()
            n = self.nodes[nid]
            if n.get("kind") == "frame":
                stack += self.children.get(nid, [])
            elif self.is_box(n):
                out.append(nid)
        return sorted(out)

    def ends(self, c):
        return (c.get("source") or {}).get("nodeId"), (c.get("target") or {}).get("nodeId")

    def texts(self, c):
        return [l["text"] for l in c.get("labels", []) if isinstance(l, dict) and isinstance(l.get("text"), str) and l["text"]]


class Canvases:
    """Each canvas file is read once. A file that cannot be read gives no page, and rules C1 and C2 name it."""

    def __init__(self):
        self.docs = {}

    def page(self, path, page_id):
        if path not in self.docs:
            try:
                with open(path) as f:
                    self.docs[path] = json.load(f)
            except (OSError, ValueError):
                self.docs[path] = None
        doc = self.docs[path]
        if not isinstance(doc, dict):
            return None
        for raw in doc.get("pages", []):
            if isinstance(raw, dict) and raw.get("id") == page_id:
                key = (path, page_id)
                if key not in self.docs:
                    self.docs[key] = Page(path, raw)
                return self.docs[key]
        return None


def listed_pages(files):
    """The (path, page ID) pairs of the canvases the stage lists."""
    return [(a["path"], p) for a in files.get("artifacts", []) if str(a.get("path", "")).endswith(".openflow.json")
            for p in a.get("pages", [])]


def live_records(files, kinds=None, skip=()):
    """Non-retired records in file order. Later records of one ID replace earlier ones."""
    out = {}
    for r in files.get("records", []):
        if not isinstance(r, dict) or not r.get("id") or r.get("kind") in skip:
            continue
        if kinds is not None and r.get("kind") not in kinds:
            continue
        if r.get("action") == "retire":
            out.pop(r["id"], None)
        else:
            out[r["id"]] = r
    return list(out.values())


def retired_ids(files):
    """IDs whose last record retires them. A retired box or use case is no longer part of the design, though its canvas still draws it."""
    last = {}
    for r in files.get("records", []):
        if isinstance(r, dict) and r.get("id") and r.get("kind") != "stage_effect":
            last[r["id"]] = r.get("action", "add")
    return {k for k, a in last.items() if a == "retire"}


def where(record):
    c = record.get("canvas") if isinstance(record.get("canvas"), dict) else {}
    return c.get("path"), c.get("page"), c.get("node"), c.get("frame"), c.get("edge")


# The context diagram.

class Element:
    def __init__(self, eid, page, node, fields, record=None):
        self.id, self.page, self.node, self.fields, self.record = eid, page, node, fields, record

    @property
    def name(self):
        """The name that is drawn: the record's name when it has one, else the label of the box."""
        n = self.fields.get("name")
        if isinstance(n, str) and n.strip():
            return n
        return self.page.label(self.node) if self.page else ""

    @property
    def evidence(self):
        return self.id or f"(no id: {self.name or 'unnamed'})"


class Interaction:
    def __init__(self, key, element, texts, record=None):
        self.key, self.element, self.texts, self.record = key, element, texts, record


class Context:
    def __init__(self):
        self.elements, self.interactions, self.systems = [], [], []


def context_model(files, cv):
    m = Context()
    by_node, groups_of, retired = {}, {}, retired_ids(files)

    def group_ids(page, frame):
        key = (page.path, page.id, frame)
        if key not in groups_of:
            groups_of[key] = page.groups(frame)
        return groups_of[key]

    for path, pid in listed_pages(files):
        page = cv.page(path, pid)
        if page is None:
            continue
        groups = group_ids(page, None)
        for g in groups:
            m.systems.append({"page": page, "frame": g, "label": page.label(g), "boxes": page.boxes_in(g)})
        for nid, n in page.nodes.items():
            parent = n.get("parentId")
            if nid not in retired and page.is_box(n) and not page.inside(nid, groups) \
                    and (parent is None or page.is_diagram_frame(page.nodes.get(parent) or {})):
                el = Element(nid, page, nid, {"id": nid})
                m.elements.append(el)
                by_node[(page.path, page.id, nid)] = el
        for c in page.connectors:
            _interaction(m, page, c, groups, by_node, c.get("id"), None)
    by_id = {e.id: e for e in m.elements}
    for r in live_records(files, skip=NON_ELEMENT_KINDS):
        path, pid, node, frame, _ = where(r)
        page = cv.page(path, pid) if path and pid else None
        old = by_id.get(r["id"])
        if old is not None:
            old.fields, old.record = {"id": r["id"], **(r.get("body") or {})}, r
            continue
        el = Element(r["id"], page, node, {"id": r["id"], **(r.get("body") or {})}, r)
        m.elements.append(el)
        by_id[el.id] = el
        by_node[(path, pid, node)] = el
    # Interface records name a connector of a change canvas. The record's frame holds the system boundary.
    for r in live_records(files, kinds=("interface",)):
        path, pid, _, frame, edge = where(r)
        page = cv.page(path, pid) if path and pid else None
        if page is None:
            continue
        for c in page.connectors:
            if c.get("id") == edge:
                _interaction(m, page, c, group_ids(page, frame), by_node, r["id"], r, by_id)
    return m


def _interaction(m, page, c, groups, by_node, key, record, by_id=None):
    s, t = page.ends(c)
    inside = [page.inside(x, groups) for x in (s, t)]
    if inside[0] == inside[1] or not groups:
        return
    outer = t if inside[0] else s
    node = page.nodes.get(outer)
    if node is None or not page.is_box(node):
        return
    el = by_node.get((page.path, page.id, outer)) or (by_id or {}).get(outer)
    if el is not None:
        m.interactions.append(Interaction(key, el, page.texts(c), record))


# The use cases and their actors.

class Item:
    def __init__(self, iid, fields, page=None, node=None, actor_label=None):
        self.id, self.fields, self.page, self.node, self.actor_label = iid, fields, page, node, actor_label


class UseCases:
    def __init__(self):
        self.items, self.actors, self.created = [], [], {}


def use_case_model(files, cv):
    m = UseCases()
    by_id, actors, retired = {}, {}, retired_ids(files)
    created = {}  # id -> how many nodes or add records create it, for the uniqueness rule
    for path, pid in listed_pages(files):
        page = cv.page(path, pid)
        if page is None:
            continue
        for nid, n in page.nodes.items():
            parent = page.nodes.get(n.get("parentId"))
            if n.get("kind") != "process" or not UC_NODE.match(str(nid)) or parent is None or parent.get("kind") != "frame" \
                    or nid in retired:
                continue
            owners = [x for x in page.children.get(n["parentId"], []) if page.nodes[x].get("kind") == "architecture"]
            if not owners:
                continue
            item = Item(nid, {"id": nid}, page, nid, page.label(owners[0]))
            m.items.append(item)
            by_id[nid] = item
            created[nid] = created.get(nid, 0) + 1
            for o in owners:
                actors.setdefault(o, {"id": o, "fields": {"id": o}, "label": page.label(o), "page": page, "node": o})
    for r in live_records(files, kinds=("use_case",)):
        path, pid, node, _, _ = where(r)
        page = cv.page(path, pid) if path and pid else None
        fields = {"id": r["id"], **(r.get("body") or {})}
        old = by_id.get(r["id"])
        if old is not None:
            old.fields = fields
        else:
            item = Item(r["id"], fields, page, node)
            m.items.append(item)
            by_id[r["id"]] = item
    for r in files.get("records", []):
        if isinstance(r, dict) and r.get("kind") == "use_case" and r.get("action", "add") == "add" and r.get("id"):
            created[r["id"]] = created.get(r["id"], 0) + 1
    m.created = created
    for r in live_records(files, kinds=("actor",)):
        path, pid, node, _, _ = where(r)
        page = cv.page(path, pid) if path and pid else None
        key = node if node in actors else r["id"]
        base = actors.get(key) or {"id": r["id"], "label": (r.get("body") or {}).get("label") or "", "page": page, "node": node}
        base["fields"] = {"id": r["id"], **(r.get("body") or {})}
        actors[key] = base
    m.actors = list(actors.values())
    return m


def colour(value, choices):
    return isinstance(value, str) and value.strip().lower() in choices
