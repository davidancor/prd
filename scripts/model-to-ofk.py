#!/usr/bin/env python3
"""Turn a use-case model JSON into OpenFlow DSL, one frame per view.

  python3 model-to-ofk.py <model.json> check
  python3 model-to-ofk.py <model.json> context|actors|include|extend [--out DIR]
  python3 model-to-ofk.py <model.json> context|actors|include|extend --viewer <viewer> [--out-dir DIR]

`check` prints model errors and exits 1 if any. A view prints its DSL to stdout,
or writes <view>[-N].dsl files to --out. Views over MAX_NODES split into parts.
With --viewer mermaid, plantuml, drawio, excalidraw, custom or none, a view writes
<view>-<stamp>.openflow.json and the viewer file with the same stem to --out-dir
(the current folder when --out-dir is absent), and needs no Node. --viewer openflowkit
is the same as no --viewer. The viewers are in ../skills/change/scripts/diagram_adapters.py.
The model format is in ../references/use-case-model.md.
"""
import datetime
import json
import sys
from collections import defaultdict
from pathlib import Path

MAX_NODES = 40
INCLUDE_TITLE = "Include, always part of the base use case"
EXTERNAL_WIDTH, EXTERNAL_HEIGHT, ROW_PITCH, COLUMN_GAP = 240, 60, 120, 300
FRAME_PAD_X, FRAME_PAD_TOP = 22, 54
TITLE_BAND = 72


def q(text):
    return '"' + str(text).replace('"', "'") + '"'


def load(path):
    m = json.loads(Path(path).read_text())
    for key in ("externals", "actors", "use_cases", "includes", "extends"):
        m.setdefault(key, [])
    return m


def check(m):
    errs = []
    actors = {a["id"] for a in m["actors"]}
    ucs = {u["id"] for u in m["use_cases"]}
    for a in m["actors"]:
        if not a.get("source"):
            errs.append(f"actor {a['id']}: no source")
    for u in m["use_cases"]:
        if u.get("actor") not in actors:
            errs.append(f"{u['id']}: actor {u.get('actor')} is not in actors")
        if not u.get("source"):
            errs.append(f"{u['id']}: no source")
    for a in actors - {u.get("actor") for u in m["use_cases"]}:
        errs.append(f"actor {a}: has no use case")
    posts = {p.strip().lower() for u in m["use_cases"] for p in u.get("post", [])}
    facts = {f.strip().lower() for f in m.get("external_facts", [])}
    for u in m["use_cases"]:
        for p in u.get("pre", []):
            if p.strip().lower() not in posts | facts:
                errs.append(f"{u['id']}: precondition '{p}' is no use case's postcondition and no external fact")
    for i in m["includes"]:
        for b in i.get("included_by", []):
            if b != "*" and b not in ucs:
                errs.append(f"include {i['id']}: base {b} is not a use case")
    for x in m["includes"] + m["extends"]:
        if not x.get("source") and x.get("status") != "proposed":
            errs.append(f"{x['id']}: no source and not marked proposed")
    for e in m["extends"]:
        if not e.get("condition"):
            errs.append(f"extend {e['id']}: no condition")
        for b in e.get("extends", []):
            if b not in ucs:
                errs.append(f"extend {e['id']}: base {b} is not a use case")
    names = [x["name"] for x in m["externals"]]
    if m["externals"]:
        if not 8 <= len(names) <= 20:
            errs.append(f"context: {len(names)} externals, the gate is 8 to 20")
        if len(set(names)) != len(names):
            errs.append("context: duplicate external names")
        for x in m["externals"]:
            if not x.get("interactions"):
                errs.append(f"external {x['name']}: no interaction")
            for it in x.get("interactions", []):
                if it["label"] != it["label"].lower():
                    errs.append(f"external {x['name']}: label '{it['label']}' is not lowercase")
    return errs


def uc_label(u, n=None):
    return f"{u['id']}. {u['goal']}"


def merged(x, direction):
    """One arrow per direction: the interactions of that direction, joined."""
    labels = [it["label"] for it in x["interactions"] if it.get("dir", "in") == direction]
    return "; ".join(labels)


def context(m):
    """The system box in the centre of a frame, externals in a left and a right column, one arrow in and one out per external."""
    sysname = m["system"]["name"]
    externals = m["externals"]
    left_count = (len(externals) + 1) // 2
    rows = max(left_count, 1)
    span = (rows - 1) * ROW_PITCH + EXTERNAL_HEIGHT
    core_height = max(span - 2 * FRAME_PAD_TOP, EXTERNAL_HEIGHT)
    top = TITLE_BAND + max(0, FRAME_PAD_TOP + core_height // 2 - span // 2)
    frame_x = EXTERNAL_WIDTH + COLUMN_GAP
    frame_y = top + span // 2 - FRAME_PAD_TOP - core_height // 2
    frame_width = FRAME_PAD_X * 2 + EXTERNAL_WIDTH
    right_x = frame_x + frame_width + COLUMN_GAP
    lines = ["flowchart right", f"title: Context diagram, {sysname}", "icons: off",
             f'group "THE SYSTEM" [outline, pin: {frame_x},{frame_y}] {{',
             f"  core = {q(sysname.upper())} [rect, outline, width: {EXTERNAL_WIDTH}, height: {core_height}, pin: {FRAME_PAD_X},{FRAME_PAD_TOP}]",
             "}"]
    edges = []
    for k, x in enumerate(externals):
        nid = f"x{k:02d}"
        column_x, row = (0, k) if k < left_count else (right_x, k - left_count)
        offset = ROW_PITCH * (left_count - (len(externals) - left_count)) // 2 if k >= left_count else 0
        lines.append(f"{nid} = {q(x['name'].upper())} [rect, outline, width: {EXTERNAL_WIDTH}, height: {EXTERNAL_HEIGHT}, "
                     f"pin: {column_x},{top + row * ROW_PITCH + offset}]")
        for direction, edge in (("in", f"{nid} -> core"), ("out", f"core -> {nid}")):
            label = merged(x, direction)
            if label:
                edges.append(f"{edge} : {label}")
    return [lines + edges]


def actors_view(m):
    by = defaultdict(list)
    for u in m["use_cases"]:
        by[u["actor"]].append(u)
    frames, cur, count = [], [], 0
    for a in m["actors"]:
        block = [f"group {q(a['name'] + (' (' + a['status'] + ')' if a.get('status') not in (None, 'built') else ''))}"
                 + (" [blue]" if a.get("kind") == "human" else " [red]" if a.get("status") == "no-code" else "") + " {",
                 f"  a_{a['id']} = {q(a['name'])} [person]"]
        edges = []
        for u in by[a["id"]]:
            nid = "u_" + u["id"].replace("-", "_").lower()
            block.append(f"  {nid} = {q(uc_label(u))} [rounded]")
            edges.append(f"a_{a['id']} -> {nid}")
        block.append("}")
        size = 1 + len(by[a["id"]])
        if cur and count + size > MAX_NODES:
            frames.append(cur)
            cur, count = [], 0
        cur.append((block, edges))
        count += size
    if cur:
        frames.append(cur)
    out = []
    for n, fr in enumerate(frames, 1):
        part = f", part {n}" if len(frames) > 1 else ""
        lines = ["flowchart right", f"title: Use cases by actor{part}", "icons: off"]
        lines += [l for b, _ in fr for l in b] + [e for _, es in fr for e in es]
        out.append(lines)
    return out


def clustered(m, items, key, title, colour, arrow_from_base):
    ucs = {u["id"]: u for u in m["use_cases"]}
    frames, cur, count = [], [], 0
    for it in items:
        bases = it[key]
        size = 1 + len(bases)
        if cur and count + size > MAX_NODES:
            frames.append(cur)
            cur, count = [], 0
        cur.append(it)
        count += size
    if cur:
        frames.append(cur)
    out = []
    for n, fr in enumerate(frames, 1):
        part = f", part {n}" if len(frames) > 1 else ""
        lines = ["flowchart right", f"title: {title}{part}", "icons: off"]
        edges = []
        for it in fr:
            iid = it["id"].lower()
            label = it.get("name") or it.get("condition")
            lines.append(f"group {q(it['id'] + '. ' + label)} {{")
            lines.append(f"  {iid} = {q(it['id'] + '. ' + label)} [rounded, {colour}]")
            for b in it[key]:
                bid = f"{iid}_{b.replace('-', '_').lower()}"
                lines.append(f"  {bid} = {q(uc_label(ucs[b]))} [rounded]")
                word = "include" if arrow_from_base else "extend"
                edges.append(f"{bid} --> {iid} : {word}" if arrow_from_base else f"{iid} --> {bid} : {word}")
            lines.append("}")
        out.append(lines + edges)
    return out


def include_view(m):
    every = [i for i in m["includes"] if "*" in i.get("included_by", [])]
    some = [i for i in m["includes"] if "*" not in i.get("included_by", [])]
    frames = clustered(m, some, "included_by", INCLUDE_TITLE, "green", True)
    if every and not frames:
        frames = [["flowchart right", f"title: {INCLUDE_TITLE}", "icons: off"]]
    if every:
        frames[-1][3:3] = ['group "Included everywhere in scope, arrows not drawn" [yellow] {'] + \
            [f"  {q(i['id'] + '. ' + i['name'] + (', ' + i['scope'] if i.get('scope') else ''))} [rounded, yellow]"
             for i in every] + ["}"]
    return frames


def extend_view(m):
    # one cluster per base use case, each extension drawn inside every base it extends
    by = defaultdict(list)
    for e in m["extends"]:
        for b in e["extends"]:
            by[b].append(e)
    ucs = {u["id"]: u for u in m["use_cases"]}
    frames, cur, count = [], [], 0
    order = [u["id"] for u in m["use_cases"]]
    for b in sorted(by, key=order.index):
        size = 1 + len(by[b])
        if cur and count + size > MAX_NODES:
            frames.append(cur)
            cur, count = [], 0
        cur.append(b)
        count += size
    if cur:
        frames.append(cur)
    out = []
    for n, fr in enumerate(frames, 1):
        part = f", part {n}" if len(frames) > 1 else ""
        lines = ["flowchart right", f"title: Extend, special conditions{part}", "icons: off"]
        edges = []
        for b in fr:
            bid = "u_" + b.replace("-", "_").lower()
            lines.append(f"group {q('Base ' + uc_label(ucs[b]))} {{")
            for e in by[b]:
                eid = f"{e['id'].lower()}_{bid}"
                lines.append(f"  {eid} = {q(e['id'] + '. ' + e['condition'])} [rounded, orange]")
                edges.append(f"{eid} --> {bid} : extend")
            lines.append(f"  {bid} = {q(uc_label(ucs[b]))} [rounded]")
            lines.append("}")
        out.append(lines + edges)
    return out


VIEWS = {"context": context, "actors": actors_view, "include": include_view, "extend": extend_view}


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def write_viewer(A, m, view, frames, viewer, command, out_dir):
    """The scene and the viewer file of one view, from the DSL frames. A is the diagram_adapters module. Prints each path."""
    pages = []
    for n, lines in enumerate(frames, 1):
        graph = A.parse_dsl("\n".join(lines) + "\n")
        pages.append((graph["title"] or f"{view} {n}", graph))
    scene = A.scene_from_graphs(pages, f"{m.get('system', {}).get('name', '')} {view}".strip())
    stem = Path(out_dir) / f"{view}-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    target = stem.with_suffix(A.EXTENSIONS[viewer]) if viewer in A.EXTENSIONS else None
    A.SC.write_new(f"{stem}.openflow.json", json.dumps(scene, indent=1) + "\n")
    if viewer == "custom":
        A.run_custom(command, pages, str(target))
    elif target:
        A.SC.write_new(str(target), A.WRITERS[viewer](pages))
    print(f"{stem}.openflow.json")
    if target:
        print(target)


def main(argv):
    if len(argv) < 3 or argv[2] not in ("check", *VIEWS):
        sys.exit(__doc__)
    m = load(argv[1])
    if argv[2] == "check":
        errs = check(m)
        print("\n".join(errs) or "ok")
        sys.exit(1 if errs else 0)
    frames = VIEWS[argv[2]](m)
    if "--viewer" in argv or "--out-dir" in argv:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "change" / "scripts"))
        import diagram_adapters as A
        try:
            if "--viewer" not in argv:
                raise A.BadInput("--out-dir needs --viewer")
            if not flag(argv, "--viewer"):
                raise A.BadInput("--viewer needs a value")
            viewer, command = A.resolve_viewer(flag(argv, "--viewer"), str(Path.cwd()))
            if viewer != "openflowkit":
                write_viewer(A, m, argv[2], frames, viewer, command, flag(argv, "--out-dir") or ".")
                return
        except A.BadInput as e:
            print(f"BAD INPUT model-to-ofk: {e}", file=sys.stderr)
            sys.exit(2)
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1])
        out.mkdir(parents=True, exist_ok=True)
        for n, lines in enumerate(frames, 1):
            name = f"{argv[2]}-{n}.dsl" if len(frames) > 1 else f"{argv[2]}.dsl"
            (out / name).write_text("\n".join(lines) + "\n")
            print(out / name)
    else:
        print("\n\n".join("\n".join(l) for l in frames))


if __name__ == "__main__":
    main(sys.argv)
