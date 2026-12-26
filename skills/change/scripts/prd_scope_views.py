"""OpenFlow DSL view builders and visual scene inspection helpers for scope models.

Stdlib-only, Python 3.10+. Paired with prd_scope_model.py.
"""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
from typing import Callable, Optional, Union

MAX_NODES = 40
INCLUDE_TITLE = "Include, always part of the base use case"
EXTERNAL_WIDTH, EXTERNAL_HEIGHT, ROW_PITCH, COLUMN_GAP = 240, 60, 120, 300
FRAME_PAD_X, FRAME_PAD_TOP = 22, 54
TITLE_BAND = 72
SYSTEM_LABEL = "the system"
NOT_BOX_KINDS = ("frame", "image", "text", "sticky", "note")
NOTE_FILL = "#fef9c3"
BW_COLORS = (
    "#000", "#000000", "black", "#fff", "#ffffff", "white", "transparent",
    "#0f172a", "#1e293b", "#334155", "#475569", "#64748b", "#cbd5e1",
)
RELATIONS = ("include", "extend")

_UC_BOX_LABEL_RE = re.compile(
    r"^(?:[A-Za-z]?[0-9]+\.\s|uc-?[0-9]+|[IE][0-9]+\.)",
    re.IGNORECASE,
)


def _q(text: object) -> str:
    return '"' + str(text).replace('"', "'") + '"'


def _dsl_id(text: object) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(text))
    return cleaned if cleaned and (cleaned[0].isalnum() or cleaned[0] == "_") else f"n_{cleaned}"


def _context_geometry(count: int) -> dict[str, int]:
    left_count = (count + 1) // 2
    rows = max(left_count, 1)
    span = (rows - 1) * ROW_PITCH + EXTERNAL_HEIGHT
    core_height = max(span - 2 * FRAME_PAD_TOP, EXTERNAL_HEIGHT)
    top = TITLE_BAND + max(0, FRAME_PAD_TOP + core_height // 2 - span // 2)
    frame_x = EXTERNAL_WIDTH + COLUMN_GAP
    frame_y = top + span // 2 - FRAME_PAD_TOP - core_height // 2
    right_x = frame_x + FRAME_PAD_X * 2 + EXTERNAL_WIDTH + COLUMN_GAP
    return {
        "left_count": left_count, "core_height": core_height, "top": top,
        "frame_x": frame_x, "frame_y": frame_y, "right_x": right_x,
    }


def _merged_dir_label(rows: list[dict], direction: str) -> str:
    labels = [
        str(it.get("label", ""))
        for it in rows
        if (it.get("dir") or "in") in (direction, "inout") and it.get("label")
    ]
    return ", ".join(labels)


def _external_dsl(ctx, idx_and_ext, geom: dict[str, int]) -> tuple[str, list[str]]:
    idx, ext = idx_and_ext
    nid = f"x{idx:02d}"
    left = geom["left_count"]
    col_x, row = (0, idx) if idx < left else (geom["right_x"], idx - left)
    offset = ROW_PITCH * (left - (len(ctx.externals) - left)) // 2 if idx >= left else 0
    y = geom["top"] + row * ROW_PITCH + offset
    node_line = (
        f"{nid} = {_q(ext['name'].upper())} [rect, outline, width: {EXTERNAL_WIDTH}, "
        f"height: {EXTERNAL_HEIGHT}, pin: {col_x},{y}]"
    )
    rows = ctx.interactions_for(ext["id"]) if isinstance(ext.get("id"), str) else []
    edges: list[str] = []
    for direction, edge in (("in", f"{nid} -> core"), ("out", f"core -> {nid}")):
        label = _merged_dir_label(rows, direction)
        if label:
            edges.append(f"{edge} : {label}")
    return node_line, edges


def context_to_ofk_frames(ctx) -> list[list[str]]:
    """Render ContextModel as OpenFlow DSL frames."""
    sysname = str(ctx.system.get("name") or "System")
    geom = _context_geometry(len(ctx.externals))
    lines = [
        "flowchart right",
        f"title: Context diagram, {sysname}",
        "icons: off",
        f'group "THE SYSTEM" [outline, pin: {geom["frame_x"]},{geom["frame_y"]}] {{',
        f'  core = {_q(sysname.upper())} [rect, outline, width: {EXTERNAL_WIDTH}, '
        f'height: {geom["core_height"]}, pin: {FRAME_PAD_X},{FRAME_PAD_TOP}]',
        "}",
    ]
    edges: list[str] = []
    for idx, ext in enumerate(ctx.externals):
        node_line, ext_edges = _external_dsl(ctx, (idx, ext), geom)
        lines.append(node_line)
        edges.extend(ext_edges)
    return [lines + edges]


def context_to_ofk_diagrams(ctx) -> list[tuple[str, str]]:
    """Return [(page_title, dsl_text)] for ContextModel."""
    return [("Context diagram", "\n".join(frame) + "\n") for frame in context_to_ofk_frames(ctx)]


def _uc_label(uc: dict) -> str:
    return f"{uc['id']}. {uc['goal']}"


def _uc_index(use_cases: list[dict]) -> tuple[dict[str, dict], dict]:
    from prd_scope_model import parse_uc_ref
    by_id: dict[str, dict] = {}
    by_ref: dict = {}
    for uc in use_cases:
        uid = str(uc.get("id", ""))
        if uid:
            by_id[uid] = uc
        ref = parse_uc_ref(uid)
        if ref is not None:
            by_ref[ref] = uc
    return by_id, by_ref


def _resolve_uc(token: object, by_id: dict[str, dict], by_ref: dict) -> Optional[dict]:
    from prd_scope_model import parse_uc_ref
    if str(token) in by_id:
        return by_id[str(token)]
    ref = parse_uc_ref(token)
    return by_ref.get(ref) if ref is not None else None


def _paginate(items: list, size_fn: Callable) -> list[list]:
    frames: list[list] = []
    cur: list = []
    count = 0
    for item in items:
        size = size_fn(item)
        if cur and count + size > MAX_NODES:
            frames.append(cur)
            cur, count = [], 0
        cur.append(item)
        count += size
    if cur:
        frames.append(cur)
    return frames


def _actor_node_line(actor: dict) -> str:
    aid = f"a_{_dsl_id(actor['id'])}"
    attrs = ["person"]
    if actor.get("kind") == "human":
        attrs.append("blue")
    elif actor.get("status") == "no-code":
        attrs.append("red")
    return f"{aid} = {_q(actor['name'])} [{', '.join(attrs)}]"


def _actor_lookup(actors: list[dict]) -> dict[str, dict]:
    return {a["id"]: a for a in actors if isinstance(a.get("id"), str)}


def _emit_actor(actor_id: str, actor_map: dict[str, dict], state: tuple[set[str], list[str]]) -> None:
    emitted, actor_lines = state
    if actor_id not in emitted:
        actor_lines.append(_actor_node_line(actor_map.get(actor_id, {"id": actor_id, "name": actor_id})))
        emitted.add(actor_id)


def _build_actors_page(chunk: list[dict], by_actor: dict[str, list[dict]], actor_map: dict[str, dict]) -> list[str]:
    emitted: set[str] = set()
    actor_lines: list[str] = []
    sys_lines: list[str] = ['group "THE SYSTEM" [outline] {']
    edges: list[str] = []
    for actor in chunk:
        aid = actor["id"]
        _emit_actor(aid, actor_map, (emitted, actor_lines))
        for uc in by_actor[aid]:
            uid = f"u_{_dsl_id(str(uc['id']).lower())}"
            sys_lines.append(f"  {uid} = {_q(_uc_label(uc))} [rounded]")
            edges.append(f"a_{_dsl_id(aid)} -> {uid}")
            for rec in uc.get("receivers") or []:
                _emit_actor(rec, actor_map, (emitted, actor_lines))
                edges.append(f"{uid} -> a_{_dsl_id(rec)}")
    sys_lines.append("}")
    return actor_lines + sys_lines + edges


def _actors_frames(uc_model) -> list[list[str]]:
    by_actor: dict[str, list[dict]] = defaultdict(list)
    for uc in uc_model.use_cases:
        by_actor[uc.get("actor", "")].append(uc)
    chunks = _paginate(uc_model.actors, lambda a: 1 + len(by_actor[a["id"]]))
    actor_map = _actor_lookup(uc_model.actors)
    out: list[list[str]] = []
    for idx, chunk in enumerate(chunks, 1):
        part = f", part {idx}" if len(chunks) > 1 else ""
        header = ["flowchart right", f"title: Use cases by actor{part}", "icons: off"]
        out.append(header + _build_actors_page(chunk, by_actor, actor_map))
    return out


def _include_group_lines(item: dict, by_id: dict[str, dict], by_ref: dict) -> tuple[list[str], list[str]]:
    iid = _dsl_id(str(item["id"]).lower())
    label = str(item.get("name") or item.get("condition") or "")
    lines = [
        f"group {_q(item['id'] + '. ' + label)} {{",
        f"  {iid} = {_q(item['id'] + '. ' + label)} [rounded, green]",
    ]
    edges: list[str] = []
    for base in item.get("included_by") or []:
        uc = _resolve_uc(base, by_id, by_ref)
        bid = f"{iid}_{_dsl_id(str(base).lower())}"
        ulabel = _uc_label(uc) if uc else str(base)
        lines.append(f"  {bid} = {_q(ulabel)} [rounded]")
        edges.append(f"{bid} --> {iid} : include")
    lines.append("}")
    return lines, edges


def _append_wildcard_includes(frames: list[list[str]], every: list[dict]) -> list[list[str]]:
    if not every:
        return frames
    if not frames:
        frames = [["flowchart right", f"title: {INCLUDE_TITLE}", "icons: off"]]
    yellow = ['group "Included everywhere in scope, arrows not drawn" [yellow] {'] + [
        f"  {_q(i['id'] + '. ' + i['name'] + (', ' + i['scope'] if i.get('scope') else ''))} [rounded, yellow]"
        for i in every
    ] + ["}"]
    frames[-1][3:3] = yellow
    return frames


def _include_frames(uc_model) -> list[list[str]]:
    every = [i for i in uc_model.includes if "*" in (i.get("included_by") or [])]
    some = [i for i in uc_model.includes if "*" not in (i.get("included_by") or [])]
    by_id, by_ref = _uc_index(uc_model.use_cases)
    chunks = _paginate(some, lambda it: 1 + len(it.get("included_by") or []))
    frames: list[list[str]] = []
    for idx, chunk in enumerate(chunks, 1):
        part = f", part {idx}" if len(chunks) > 1 else ""
        lines = ["flowchart right", f"title: {INCLUDE_TITLE}{part}", "icons: off"]
        edges: list[str] = []
        for it in chunk:
            g_lines, g_edges = _include_group_lines(it, by_id, by_ref)
            lines.extend(g_lines)
            edges.extend(g_edges)
        frames.append(lines + edges)
    return _append_wildcard_includes(frames, every)


def _extend_page(title: str, chunk: list[str], lookup: tuple[dict[str, list[dict]], dict[str, dict]]) -> list[str]:
    by_base, by_id = lookup
    lines = ["flowchart right", f"title: {title}", "icons: off"]
    edges: list[str] = []
    for base in chunk:
        uc = by_id.get(base)
        ulabel = _uc_label(uc) if uc else base
        bid = f"u_{_dsl_id(base.lower())}"
        lines.append(f"group {_q('Base ' + ulabel)} {{")
        for ext in by_base[base]:
            eid = f"{_dsl_id(str(ext['id']).lower())}_{bid}"
            lines.append(f"  {eid} = {_q(ext['id'] + '. ' + ext['condition'])} [rounded, orange]")
            edges.append(f"{eid} --> {bid} : extend")
        lines.append(f"  {bid} = {_q(ulabel)} [rounded]")
        lines.append("}")
    return lines + edges


def _extend_frames(uc_model) -> list[list[str]]:
    by_id, by_ref = _uc_index(uc_model.use_cases)
    by_base: dict[str, list[dict]] = defaultdict(list)
    for ext in uc_model.extends:
        for base in ext.get("extends") or []:
            uc = _resolve_uc(base, by_id, by_ref)
            by_base[uc["id"] if uc else str(base)].append(ext)
    order = {u["id"]: idx for idx, u in enumerate(uc_model.use_cases)}
    bases = sorted(by_base, key=lambda b: order.get(b, len(order)))
    chunks = _paginate(bases, lambda b: 1 + len(by_base[b]))
    out: list[list[str]] = []
    for idx, chunk in enumerate(chunks, 1):
        title = f"Extend, special conditions{f', part {idx}' if len(chunks) > 1 else ''}"
        out.append(_extend_page(title, chunk, (by_base, by_id)))
    return out


def _rel_edges_for_scope(uc_model, scoped_ids: set[str]) -> tuple[list[str], list[str]]:
    by_id, by_ref = _uc_index(uc_model.use_cases)
    nodes: list[str] = []
    edges: list[str] = []
    for inc in uc_model.includes:
        hits = [u["id"] for b in (inc.get("included_by") or []) if b != "*" and (u := _resolve_uc(b, by_id, by_ref)) and u["id"] in scoped_ids]
        if hits or ("*" in (inc.get("included_by") or []) and scoped_ids == set(by_id)):
            iid = f"inc_{_dsl_id(str(inc['id']).lower())}"
            nodes.append(f"  {iid} = {_q(inc['id'] + '. ' + inc['name'])} [ellipse]")
            edges.extend(f"u_{_dsl_id(h.lower())} --> {iid} : include" for h in hits)
    for ext in uc_model.extends:
        hits = [u["id"] for b in (ext.get("extends") or []) if (u := _resolve_uc(b, by_id, by_ref)) and u["id"] in scoped_ids]
        if hits:
            eid = f"ext_{_dsl_id(str(ext['id']).lower())}"
            nodes.append(f"  {eid} = {_q(ext['id'] + '. ' + ext['condition'])} [ellipse]")
            edges.extend(f"{eid} --> u_{_dsl_id(h.lower())} : extend" for h in hits)
    return nodes, edges


def _collect_scoped_actors(cases: list[dict], actor_map: dict[str, dict]) -> tuple[list[str], list[str]]:
    emitted: set[str] = set()
    actor_lines: list[str] = []
    edges: list[str] = []
    for uc in cases:
        uid = f"u_{_dsl_id(str(uc['id']).lower())}"
        aid = uc.get("actor")
        if aid:
            _emit_actor(aid, actor_map, (emitted, actor_lines))
            edges.append(f"a_{_dsl_id(aid)} -> {uid}")
        for rec in uc.get("receivers") or []:
            _emit_actor(rec, actor_map, (emitted, actor_lines))
            edges.append(f"{uid} -> a_{_dsl_id(rec)}")
    return actor_lines, edges


def _scoped_uc_frame(title: str, cases: list[dict], uc_model) -> list[str]:
    actor_lines, edges = _collect_scoped_actors(cases, _actor_lookup(uc_model.actors))
    sys_lines = ['group "THE SYSTEM" [outline] {']
    for uc in cases:
        uid = f"u_{_dsl_id(str(uc['id']).lower())}"
        suffix = f" (pending: {uc['pending_ruling']})" if uc.get("pending_ruling") else ""
        sys_lines.append(f"  {uid} = {_q(_uc_label(uc) + suffix)} [ellipse]")
    rel_nodes, rel_edges = _rel_edges_for_scope(uc_model, {u["id"] for u in cases})
    sys_lines.extend(rel_nodes + ["}"])
    return ["flowchart right", f"title: {title}", "icons: off"] + actor_lines + sys_lines + edges + rel_edges


def _diagram_frames(uc_model, system_name: str) -> list[list[str]]:
    if not uc_model.use_cases and not uc_model.actors:
        return []
    title = f"Use Case Diagram, {system_name}" if system_name else "Use Case Diagram"
    return [_scoped_uc_frame(title, uc_model.use_cases, uc_model)]


def _function_frames(uc_model) -> list[list[str]]:
    by_fn: dict[str, list[dict]] = {}
    for uc in uc_model.use_cases:
        fn = uc.get("function")
        if isinstance(fn, str) and fn.strip():
            by_fn.setdefault(fn.strip(), []).append(uc)
    return [_scoped_uc_frame(f"Use Case Diagram, {fn}", cases, uc_model) for fn, cases in by_fn.items()]


def _frame_title(frame: list[str], fallback: str) -> str:
    for line in frame:
        if line.startswith("title:"):
            return line.split(":", 1)[1].strip() or fallback
    return fallback


def use_cases_to_ofk_frames(uc_model, view: str = "actors", system_name: str = "") -> list[list[str]]:
    """Build OpenFlow DSL frames for the requested use-cases view."""
    if view == "actors":
        return _actors_frames(uc_model)
    if view == "include":
        return _include_frames(uc_model)
    if view == "extend":
        return _extend_frames(uc_model)
    if view == "diagram":
        return _diagram_frames(uc_model, system_name)
    if view == "functions":
        return _function_frames(uc_model)
    raise ValueError(f"unknown use-case view: {view!r}")


def use_cases_to_ofk_diagrams(uc_model, system_name: str = "") -> list[tuple[str, str]]:
    """Build all active (page_title, dsl_text) diagrams for a UseCases model."""
    views = ["actors"]
    if uc_model.includes:
        views.append("include")
    if uc_model.extends:
        views.append("extend")
    if any(isinstance(u.get("function"), str) and u["function"].strip() for u in uc_model.use_cases):
        views.append("functions")
    pages: list[tuple[str, str]] = []
    for view in views:
        for idx, frame in enumerate(use_cases_to_ofk_frames(uc_model, view, system_name), 1):
            pages.append((_frame_title(frame, f"{view} {idx}"), "\n".join(frame) + "\n"))
    return pages


def load_scene(path: Union[str, Path]) -> dict:
    """Read an OpenFlowKit .openflow.json scene file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object in {path}")
    return data


class _ScenePage:
    def __init__(self, raw: dict) -> None:
        self.id = str(raw.get("id") or "")
        self.nodes = {n.get("id"): n for n in raw.get("nodes", []) if isinstance(n, dict) and n.get("id")}
        self.connectors = [c for c in raw.get("connectors", []) if isinstance(c, dict)]
        self.children: dict[Optional[str], list[str]] = defaultdict(list)
        for nid, node in self.nodes.items():
            self.children[node.get("parentId")].append(nid)

    def label(self, nid: str) -> str:
        return str(((self.nodes.get(nid) or {}).get("content") or {}).get("label") or "")

    def is_note(self, node: dict) -> bool:
        meta = (node.get("metadata") or {}).get("dsl")
        color = meta.get("color") if isinstance(meta, dict) else None
        fill = (node.get("appearance") or {}).get("fill")
        return node.get("kind") in ("sticky", "note") or color == "yellow" or (isinstance(fill, str) and fill.lower() == NOTE_FILL)

    def is_actor(self, node: dict) -> bool:
        return node.get("kind") == "architecture" or (node.get("content") or {}).get("shape") == "person"

    def is_box(self, node: dict) -> bool:
        return node.get("kind") not in NOT_BOX_KINDS and not self.is_note(node) and not (node.get("metadata") or {}).get("inspo")

    def is_use_case_box(self, node: dict) -> bool:
        if self.is_actor(node) or node.get("kind") != "process" or not self.is_box(node):
            return False
        content = node.get("content") or {}
        label = str(content.get("label") or "")
        return content.get("shape") == "ellipse" or bool(_UC_BOX_LABEL_RE.match(label))

    def is_diagram_frame(self, node: dict) -> bool:
        meta = (node.get("metadata") or {}).get("dsl")
        return node.get("kind") == "frame" and (node.get("parentId") is None or (isinstance(meta, dict) and "source" in meta))

    def groups(self) -> list[str]:
        return [
            nid
            for nid, node in self.nodes.items()
            if node.get("kind") == "frame"
            and (parent := self.nodes.get(node.get("parentId"))) is not None
            and self.is_diagram_frame(parent)
        ]

    def labelled(self, text: str) -> list[str]:
        return [nid for nid, node in self.nodes.items() if node.get("kind") == "frame" and self.label(nid).strip().lower() == text]

    def inside(self, nid: Optional[str], frames: set[str]) -> bool:
        seen: set[str] = set()
        while nid is not None and nid not in seen:
            if nid in frames:
                return True
            seen.add(nid)
            nid = (self.nodes.get(nid) or {}).get("parentId")
        return False

    def boxes_in(self, frame: str) -> list[str]:
        out: list[str] = []
        stack = list(self.children.get(frame, []))
        while stack:
            nid = stack.pop()
            node = self.nodes[nid]
            if node.get("kind") == "frame":
                stack.extend(self.children.get(nid, []))
            elif self.is_box(node):
                out.append(nid)
        return sorted(out)

    def ends(self, conn: dict) -> tuple[Optional[str], Optional[str]]:
        return (conn.get("source") or {}).get("nodeId"), (conn.get("target") or {}).get("nodeId")

    def texts(self, conn: dict) -> list[str]:
        return [lbl["text"] for lbl in conn.get("labels", []) if isinstance(lbl, dict) and isinstance(lbl.get("text"), str) and lbl["text"]]


def _is_bw_rect(node: dict) -> bool:
    shape = (node.get("content") or {}).get("shape")
    look = node.get("appearance") or {}
    bw = all(isinstance(look.get(k), str) and look[k].strip().lower() in BW_COLORS for k in ("fill", "stroke", "textColor"))
    return shape == "rectangle" and bw


def _inspect_ctx_nodes(page: _ScenePage, groups: set[str], ctx_sets: tuple[set[str], set[str], str]) -> tuple[list[str], list[str], list[str]]:
    ext_ids, ext_names, sys_name = ctx_sets
    r16, r21, r26 = [], [], []
    for nid, node in page.nodes.items():
        if not page.is_box(node):
            continue
        lbl = page.label(nid).strip()
        is_inside = page.inside(nid, groups)
        matches_ext = nid.lower() in ext_ids or (lbl.lower() in ext_names and lbl.lower() != sys_name)
        parent = page.nodes.get(node.get("parentId"))
        is_outer_ext = not is_inside and (parent is None or page.is_diagram_frame(parent))
        if is_inside and matches_ext:
            r16.append(f"{page.id}/{nid}: external {lbl!r} sits inside the system boundary")
        if is_outer_ext or (is_inside and matches_ext):
            if not (lbl and lbl == lbl.upper()):
                r21.append(f"{page.id}/{nid}: {lbl!r} is not ALL CAPS")
            if not _is_bw_rect(node):
                r26.append(f"{page.id}/{nid}: not a black-and-white rectangle")
    return r16, r21, r26


def _inspect_ctx_page(page: _ScenePage, ctx_sets: tuple[set[str], set[str], str], out: dict[str, list[str]]) -> int:
    groups = page.groups()
    if len(groups) > 1:
        out["CTX.R15"].append(f"{page.id}: {len(groups)} system frames on one page, allows 1")
    for grp in groups:
        boxes = page.boxes_in(grp)
        if len(boxes) > 1:
            out["CTX.R15"].append(f"{grp}: {len(boxes)} boxes inside the system boundary, allows 1")
        lbl = page.label(grp).strip() or (page.label(boxes[0]) if len(boxes) == 1 else "")
        if lbl.strip().lower() != SYSTEM_LABEL:
            out["CTX.R22"].append(f"{grp}: label {lbl!r}, expected THE SYSTEM")
    r16, r21, r26 = _inspect_ctx_nodes(page, set(groups), ctx_sets)
    out["CTX.R16"].extend(r16)
    out["CTX.R21"].extend(r21)
    out["CTX.R26"].extend(r26)
    return len(groups)


def inspect_context_scene(scene: dict, model) -> dict[str, list[str]]:
    """Evaluate visual rules CTX.R15, R16, R21, R22, R26 on a rendered context scene."""
    out: dict[str, list[str]] = {k: [] for k in ("CTX.R15", "CTX.R16", "CTX.R21", "CTX.R22", "CTX.R26")}
    ctx_sets = (
        {e["id"].lower() for e in model.externals if isinstance(e.get("id"), str) and e["id"].strip()},
        {e["name"].strip().lower() for e in model.externals if isinstance(e.get("name"), str) and e["name"].strip()},
        str(model.system.get("name") or "").strip().lower(),
    )
    total_systems = sum(
        _inspect_ctx_page(_ScenePage(raw), ctx_sets, out)
        for raw in scene.get("pages", [])
        if isinstance(raw, dict)
    )
    if total_systems == 0:
        out["CTX.R15"].append("no system frame is drawn on any page")
        out["CTX.R22"].append("no system frame is drawn on any page")
    return out


def _inspect_uc_page(page: _ScenePage, r42: list[str], r43: list[str]) -> None:
    for conn in page.connectors:
        ends = [page.nodes.get(x) for x in page.ends(conn)]
        if not all(n is not None and page.is_use_case_box(n) for n in ends):
            continue
        texts = [re.sub(r"[<>\s]", "", t.lower()) for t in page.texts(conn)]
        if not texts or any(t not in RELATIONS for t in texts):
            r42.append(f"{page.id}/{conn.get('id')}")
    frames = set(page.labelled(SYSTEM_LABEL))
    for nid, node in (page.nodes.items() if frames else ()):
        inside = page.inside(nid, frames) and nid not in frames
        if page.is_actor(node) and inside:
            r43.append(f"{page.id}/{nid}: an actor sits inside the system boundary")
        elif page.is_use_case_box(node) and not inside:
            r43.append(f"{page.id}/{nid}: a use case sits outside the system boundary")


def inspect_use_case_scene(scene: dict) -> dict[str, list[str]]:
    """Evaluate visual rules UC.R42 and UC.R43 on a rendered use-cases scene."""
    r42: list[str] = []
    r43: list[str] = []
    for raw_page in scene.get("pages", []):
        if isinstance(raw_page, dict):
            _inspect_uc_page(_ScenePage(raw_page), r42, r43)
    return {"UC.R42": r42, "UC.R43": r43}
