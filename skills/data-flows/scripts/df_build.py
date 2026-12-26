"""Spec validation, artifact build, level-0 DFD rendering, and drawing checks for data_flows.py."""
from __future__ import annotations

import collections
from dataclasses import dataclass
import datetime
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import diagram_geometry as GEOMETRY  # noqa: E402
import level0_geometry as LEVEL0  # noqa: E402
import stage_contract as SC  # noqa: E402
import df_checks as DFC  # noqa: E402

REQUIRED_SPEC_KEYS = ("system_name", "produced_by", "upstream", "processes", "externals", "use_cases", "flows")
REQUIRED_FLOW_KEYS = ("id", "name", "description", "source", "sink", "payload", "fields", "criticality",
                      "pii_class", "flow_class", "use_cases", "store")
PER_COLUMN, PER_COLUMN_EXTERNAL = 5, 8
LABEL_LIMIT = 60


@dataclass(frozen=True)
class PageInput:
    doc: dict
    spec: dict
    summary: DFC.CheckSummary
    out_dir: pathlib.Path
    built: str
    spec_name: str


def _validate_endpoints(spec):
    errs = ["use_cases.expected is required"] if "expected" not in spec["use_cases"] else []
    for key in ("processes", "externals"):
        errs += [f"{key}: an entry needs id and name" for x in spec[key] if not x.get("id") or not x.get("name")]
    return errs


def _validate_flows(spec):
    chains, errs = spec.get("sync_chains", {}), []
    for f in spec["flows"]:
        miss = [k for k in REQUIRED_FLOW_KEYS if k not in f]
        if miss:
            errs.append(f"flow {f.get('id') or f.get('name') or '?'}: missing {', '.join(miss)}")
            continue
        if f.get("chain") and f["chain"] not in chains:
            errs.append(f"{f['id']}: chain {f['chain']!r} is not in sync_chains")
        errs += [f"{f['id']}: field {fld!r} must be name:type" for fld in f["fields"] if ":" not in fld]
    return errs


def _validate_drawing(spec):
    dr, errs = spec.get("drawing", {}), []
    stores = {x.get("id") for x in dr.get("stores", [])}
    for x in dr.get("stores", []):
        if not re.match(r"^[A-Za-z_]\w*$", str(x.get("id", ""))) or not x.get("name"):
            errs.append(f"drawing.stores: {x!r} needs a one-word id and a name")
    nodes = {x.get("id") for x in spec["processes"] + spec["externals"]} | stores
    for ed in dr.get("store_edges", []):
        if not all(ed.get(k) for k in ("from", "to", "label")) or ed["from"] not in nodes or ed["to"] not in nodes:
            errs.append(f"drawing.store_edges: {ed!r} needs label, and from and to must be declared nodes")
    errs += [f"drawing.fan_in: {fi!r} needs group, to and label" for fi in dr.get("fan_in", [])
             if not all(fi.get(k) for k in ("group", "to", "label"))]
    return errs


def _validate_unique_flows(spec):
    errs = [f"duplicate flow id {k}" for k, n in collections.Counter(f.get("id") for f in spec["flows"]).items() if n > 1]
    errs += [f"duplicate flow name {k}" for k, n in collections.Counter(f.get("name") for f in spec["flows"]).items() if n > 1]
    return errs


def validate_spec(spec):
    errs = [f"spec key missing: {k}" for k in REQUIRED_SPEC_KEYS if k not in spec]
    if errs:
        return errs
    return _validate_endpoints(spec) + _validate_flows(spec) + _validate_drawing(spec) + _validate_unique_flows(spec)


def parse_field(text):
    name, typ = text.split(":", 1)
    optional = name.endswith("?")
    return {"name": name[:-1] if optional else name, "type": typ, "optional": optional}


def trace_ids(spec, by_name):
    lines = []
    for t in spec.get("traces", []):
        ids = [by_name[h[1:] if h.startswith("~") else h]["id"] for h in t.get("hops", [])
               if (h[1:] if h.startswith("~") else h) in by_name]
        lines.append(f"Trace, {t.get('name')}: {' > '.join(ids)}")
    return lines


def _make_entry(f, chains):
    note = {"use_cases": f["use_cases"], "store": f["store"], "flow_class": f["flow_class"],
            "reads": f.get("reads", []), "writes": f.get("writes", [])}
    if f.get("chain"):
        steps = chains[f["chain"]]
        note["p95_steps_ms"] = [{"step": s["step"], "ms": s["ms"], "tag": s["tag"]} for s in steps]
        note["p95_chain_ms"] = sum(s["ms"] for s in steps)
    return {
        "id": f["id"], "name": f["name"], "description": f["description"],
        "source": f["source"], "sink": f["sink"],
        "payload_shape": {"name": f["payload"], "fields": [parse_field(x) for x in f["fields"]]},
        "criticality": f["criticality"],
        "encryption_at_rest_required": f["pii_class"] != "none" or f["criticality"] == "critical",
        "encryption_in_transit_required": True, "pii_class": f["pii_class"], "notes": json.dumps(note),
    }


def _coverage_notes(spec, entries, by_name):
    expected = set(DFC.expand_ids(spec["use_cases"]["expected"]))
    covered = {str(u) for f in spec["flows"] for u in f["use_cases"]} & expected
    cover_text = spec["use_cases"].get("coverage_text", "Use cases covered: {covered} of {total}.")
    notes = [f"{len(entries)} flows, {len(spec['processes'])} processes, {len(spec['externals'])} externals.",
             cover_text.format(covered=len(covered), total=len(expected))]
    return notes + spec.get("notes", []) + trace_ids(spec, by_name)


def make_doc(spec, out_dir):
    chains = spec.get("sync_chains", {})
    entries = [_make_entry(f, chains) for f in spec["flows"]]
    by_name = {e["name"]: e for e in entries}
    up = spec["upstream"]
    return {
        "_schema": DFC.SCHEMA,
        "_output_path": spec.get("output_path", DFC.CANON_OUTPUT),
        "_upstream_refs": {"scope_tree": up.get("scope_tree", ""), "context_diagram": up.get("context_diagram", "")},
        "produced_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "produced_by": spec["produced_by"], "system_name": spec["system_name"],
        "entries": entries, "coverage_notes": _coverage_notes(spec, entries, by_name),
        "flow_classifications": {e["id"]: f["flow_class"] for e, f in zip(entries, spec["flows"])},
        "data_element_assignments": {e["id"]: {"store": f["store"], "writer": f["source"], "reader": f["sink"]}
                                     for e, f in zip(entries, spec["flows"])},
        "processes": {p["id"]: p["name"] for p in spec["processes"]},
        "externals": {x["id"]: x["name"] for x in spec["externals"]},
    }


def de_label(ids):
    """The DE ids of one arrow, with each run of three or more consecutive numbers written as first-last."""
    out, run = [], []
    for i in sorted(ids, key=DFC.natkey):
        if run and int(i) == int(run[-1]) + 1:
            run.append(i)
            continue
        out += [f"{run[0]}-{run[-1]}"] if len(run) > 2 else run
        run = [i]
    out += [f"{run[0]}-{run[-1]}"] if len(run) > 2 else run
    return "DE " + ", ".join(out)


def _title_id(text):
    return f"title_{DFC.nid(text)}"


def _level0_bands(doc, spec, pgroup):
    P, X = doc["processes"], doc["externals"]
    stores = spec.get("drawing", {}).get("stores", [])
    people = [x["id"] for x in spec["externals"] if x.get("kind") == "person"]
    raw = [("PEOPLE", "rect", [DFC.nid(k) for k in people], PER_COLUMN_EXTERNAL),
           ("THE PLATFORM", "ellipse", [DFC.nid(k) for k in P if not pgroup[k]], PER_COLUMN)]
    raw += [(g.upper(), "ellipse", [DFC.nid(k) for k in P if pgroup[k] == g], PER_COLUMN)
            for g in DFC.uniq(g for g in pgroup.values() if g)]
    raw += [("DATA STORES", "cylinder", [s["id"] for s in stores], PER_COLUMN),
            ("OUTSIDE SYSTEMS", "rect", [DFC.nid(k) for k in X if k not in people], PER_COLUMN_EXTERNAL)]
    heads = {_title_id(t): t for t, _, ids, _ in raw if ids}
    bands = [(_title_id(t), shape, ids, per_col) for t, shape, ids, per_col in raw if ids]
    labels = {**{DFC.nid(k): f"{k} {X[k]}" for k in X}, **{DFC.nid(k): f"{k} {P[k]}" for k in P},
              **{s["id"]: s["name"] for s in stores}, **heads}
    return bands, heads, labels


def _level0_arrows(doc, spec, pgroup):
    dr, P, X = spec.get("drawing", {}), doc["processes"], doc["externals"]
    pairs = collections.OrderedDict()
    for e in doc["entries"]:
        pairs.setdefault((e["source"], e["sink"]), []).append(e["id"].replace("DE.", ""))
    fans = {(f["group"], f["to"]): (f, []) for f in dr.get("fan_in", [])}
    arrows = []
    for (s_, t), ids in pairs.items():
        if (pgroup.get(s_), t) in fans:
            fans[(pgroup[s_], t)][1].extend(ids)
            continue
        arrows.append((DFC.nid(s_), DFC.nid(t), de_label(ids), "->"))
    for (g, t), (f, ids) in fans.items():
        if ids:
            ids = sorted(ids, key=DFC.natkey)
            arrows.append((_title_id(g.upper()), DFC.nid(t), f"DE {ids[0]} to {ids[-1]}, {f['label']}", "->"))
    for ed in dr.get("store_edges", []):
        s_ = DFC.nid(ed["from"]) if (ed["from"] in P or ed["from"] in X) else ed["from"]
        t = DFC.nid(ed["to"]) if (ed["to"] in P or ed["to"] in X) else ed["to"]
        arrows.append((s_, t, ed["label"], "<->" if ed.get("dir") == "both" else "->"))
    return arrows


def _level0_dsl(doc, spec, layout):
    heads, arrows, drawing = layout
    dr, P, X, box = spec.get("drawing", {}), doc["processes"], doc["externals"], drawing["boxes"]
    stores = dr.get("stores", [])
    pin = lambda k: "pin: %d,%d, width: %d, height: %d" % tuple(box[k])
    lines = ["%% ofk 1", "flowchart right", f"title: {dr.get('title', 'Data flow diagram, level 0 (' + doc['system_name'] + ')')}",
             "appearance: paper", "icons: off", ""]
    lines += [f'{DFC.nid(k)} = "{k} {X[k]}" [rect, {pin(DFC.nid(k))}]' for k in X]
    lines += [f'{DFC.nid(k)} = "{k} {P[k]}" [ellipse, blue, {pin(DFC.nid(k))}]' for k in P]
    lines += [f'{s["id"]} = "{s["name"]}" [cylinder, gray, {pin(s["id"])}]' for s in stores]
    lines += [f'{k} = "{t}" [rect, outline, {pin(k)}]' for k, t in heads.items()]
    lines.append("")
    seen = collections.Counter()
    for (s_, t, label, op), route in zip(arrows, drawing["routes"]):
        seen[(s_, t)] += 1
        route["connector"] = f"edge:{s_}->{t}:{seen[(s_, t)]}"
        lines.append(f'{s_} {op} {t} : "{label}" [from: {route["sides"][0]}, to: {route["sides"][1]}]')
    return "\n".join(lines) + "\n"


def level0(doc, spec):
    """Level 0 DFD as OpenFlow DSL, one edge per source and sink pair, labelled with its DE ids."""
    pgroup = {p["id"]: p.get("group") for p in spec["processes"]}
    bands, heads, labels = _level0_bands(doc, spec, pgroup)
    arrows = _level0_arrows(doc, spec, pgroup)
    drawing = LEVEL0.plan(bands, labels, [a[:3] for a in arrows])
    return _level0_dsl(doc, spec, (heads, arrows, drawing)), len(arrows), drawing


def _page_header(page_in):
    doc = page_in.doc
    lines = [f"# Data flows v1, {doc['system_name']}", "",
             f"Built by `data_flows.py build` from `{page_in.spec_name}` at {page_in.built}. Schema `{DFC.SCHEMA}`.", "",
             "## Processes", "", "| Id | Process |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in doc["processes"].items()]
    lines += ["", "## External entities", "", "| Id | Entity |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in doc["externals"].items()]
    return lines


def _page_flows(doc):
    ends = {**doc["processes"], **doc["externals"]}
    lines = ["", "## Flows", "",
             "| Id | Flow | Source | Sink | Class | Criticality | PII | Use cases | Store | p95 chain |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for e in doc["entries"]:
        n = json.loads(e["notes"])
        chain = f"{n['p95_chain_ms']} ms" if "p95_chain_ms" in n else ""
        lines.append(f"| {e['id']} | {e['name']} | {e['source']} {ends.get(e['source'], '')} | {e['sink']} {ends.get(e['sink'], '')} | "
                     f"{n['flow_class']} | {e['criticality']} | {e['pii_class']} | {', '.join(map(str, n['use_cases']))} | {n['store']} | {chain} |")
    return lines


def write_page(page_in):
    lines = _page_header(page_in) + _page_flows(page_in.doc)
    for name, steps in page_in.spec.get("sync_chains", {}).items():
        lines += ["", f"## Sync chain, {name}", "", "| Step | p95 ms | Tag |", "|---|---|---|"]
        lines += [f"| {s['step']} | {s['ms']} | {s['tag']} |" for s in steps]
    lines += ["", "## Checks", "", "```text"] + DFC.report_lines(page_in.summary) + ["```", "", "## Coverage notes", ""]
    lines += [f"- {n}" for n in page_in.doc["coverage_notes"]]
    (page_in.out_dir / "data-flows.md").write_text("\n".join(lines) + "\n")


def _check_fresh_out(out_dir):
    for name in ("data-flows-v1.json", "data-flows.md", "ofk"):
        if (out_dir / name).exists():
            print(f"refused: {out_dir / name} already exists. Use a fresh folder.", file=sys.stderr)
            return False
    return True


def _write_build_outputs(doc_spec, dsl_edges, args):
    doc, spec = doc_spec
    dsl, edges = dsl_edges
    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    flows_path = out_dir / "data-flows-v1.json"
    flows_path.write_text(json.dumps(doc, indent=2) + "\n")
    summary = DFC.run_checks(DFC.Model(doc, spec), flows_path)
    built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    write_page(PageInput(doc, spec, summary, out_dir, built, pathlib.Path(args.spec).name))
    (out_dir / "ofk").mkdir()
    (out_dir / "ofk" / "level0.ofk").write_text(dsl)
    nodes = len(doc["processes"]) + len(doc["externals"]) + len(spec.get("drawing", {}).get("stores", []))
    print(f"wrote 3 files in {out_dir}: data-flows-v1.json, data-flows.md, ofk/level0.ofk\nlevel 0: {nodes} nodes, {edges} edges")
    return DFC.finish(summary, args.report)


def cmd_build(args):
    out_dir = pathlib.Path(args.out)
    if not _check_fresh_out(out_dir):
        return 3
    spec = DFC.load(args.spec)
    errs = validate_spec(spec)
    if errs:
        print("spec errors:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 3
    doc = make_doc(spec, out_dir)
    dsl, edges, _ = level0(doc, spec)
    return _write_build_outputs((doc, spec), (dsl, edges), args)


def cmd_check(args):
    doc = DFC.load(args.flows)
    spec = DFC.load(args.spec) if args.spec else None
    summary = DFC.run_checks(DFC.Model(doc, spec), args.flows)
    return DFC.finish(summary, args.report)


def load_scene(path):
    try:
        return DFC.load(path)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the drawing {path} cannot be read: {e}")


def _page_shape_problems(labels, shapes):
    out = []
    for node_id, label in labels.items():
        for pattern, shape, kind in ((r"^P\.\d+", "ellipse", "a process"), (r"^EXT\.\d+", "rectangle", "an external")):
            if re.match(pattern, label) and shapes[node_id] != shape:
                out.append(f"{label.split()[0]} is drawn as a {shapes[node_id]}, and {kind} is a {shape}")
    return out


def _page_store_problems(labels, shapes, stores):
    out = []
    for store in stores:
        ids = [i for i, label in labels.items() if label == store["name"]]
        if not ids:
            out.append(f"data store {store['name']} is not drawn")
        elif shapes[ids[0]] != "cylinder":
            out.append(f"data store {store['name']} is drawn as a {shapes[ids[0]]}, and a store is a cylinder")
    return out


def _page_connector_problems(page, labels):
    ends = {end["nodeId"] for c in page["connectors"] for end in (c["source"], c["target"])}
    out = [f"{label.split()[0]} has no arrow" for i, label in labels.items() if re.match(r"^EXT\.\d+", label) and i not in ends]
    for c in page["connectors"]:
        text = c["labels"][0]["text"] if c["labels"] else ""
        if len(text) > LABEL_LIMIT:
            out.append(f"arrow {c['id']} has a label of {len(text)} characters, and the limit is {LABEL_LIMIT}")
    return out


def drawing_problems(scene, stores):
    """What is wrong with the level 0 scene: shapes, stores, orphan externals, label lengths, and geometry."""
    out = list(GEOMETRY.check_geometry(scene))
    for page in scene["pages"]:
        labels = {n["id"]: n["content"].get("label", "") for n in page["nodes"]}
        shapes = {n["id"]: n["content"].get("shape") for n in page["nodes"]}
        out += [f"the label of {labels[i]} is wider than its shape" for i in GEOMETRY.labels_past_shapes({"pages": [page]})]
        out += [f"the labels of arrows {a} and {b} overlap" for a, b in GEOMETRY.overlapping_labels({"pages": [page]})]
        out += _page_shape_problems(labels, shapes) + _page_store_problems(labels, shapes, stores)
        out += _page_connector_problems(page, labels)
    return out


def contract_draw(args):
    """draw: the level 0 diagram of the copy. The spec adds groups, people and stores, and is optional."""
    doc, spec = DFC.load_flows(args.docs), DFC.load_spec(args.spec) or {}
    for key in ("processes", "externals"):
        if not isinstance(doc.get(key), dict):
            raise SC.BadInput(f"the copy has no {key} map, so level 0 cannot be drawn")
    drawn = {key: [x for x in spec.get(key, []) if isinstance(x, dict)] for key in ("processes", "externals")}
    for key in drawn:
        known = {x.get("id") for x in drawn[key]}
        drawn[key] += [{"id": k, "name": v} for k, v in doc[key].items() if k not in known]
    try:
        dsl, _, drawing = level0(doc, {"drawing": spec.get("drawing", {}), **drawn})
    except (KeyError, TypeError, AttributeError) as e:
        raise SC.BadInput(f"the copy cannot be drawn, {type(e).__name__}: {e}")
    scene = SC.scene_from_ofk([("Level 0", dsl)], f"Data flows, level 0 ({doc.get('system_name', '')})")
    LEVEL0.route_scene(scene, drawing)
    return scene
