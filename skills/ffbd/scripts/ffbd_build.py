"""Spec validation, artifact build, Mermaid/OFK rendering, and legacy CLI commands for ffbd.py."""
from __future__ import annotations

import collections
from dataclasses import dataclass
import datetime
import json
import os
import pathlib
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stage_contract as SC  # noqa: E402
import ffbd_checks as FC  # noqa: E402

REQUIRED_SPEC_KEYS = (
    "system_name", "produced_by", "cut_approved", "upstream", "flow_rules", "status_legend",
    "top", "groups", "functions", "gates", "arrows",
)


@dataclass(frozen=True)
class PageInput:
    m: FC.Model
    spec: dict
    summary: FC.CheckSummary
    out_dir: pathlib.Path
    built: str


def _validate_spec_functions(spec):
    ids = [x["id"] for x in spec["groups"] + spec["functions"]]
    gids = [g["id"] for g in spec["groups"]]
    errs = [f"duplicate id {i}" for i, n in collections.Counter(ids).items() if n > 1]
    errs += [f"{f.get('id', '?')}: {k} missing" for f in spec["groups"] + spec["functions"]
             for k in ("id", "name", "decomp_ref") if not f.get(k)]
    for f in spec["functions"]:
        if f.get("status") not in FC.FILL:
            errs.append(f"{f['id']}: status must be green, yellow or red")
        elif f["status"] != "green" and not f.get("status_reason"):
            errs.append(f"{f['id']}: status_reason is required for {f['status']}")
        if f["id"].rsplit(".", 1)[0] not in gids:
            errs.append(f"{f['id']}: no group {f['id'].rsplit('.', 1)[0]}")
    return errs


def validate_spec(spec):
    errs = [f"spec key missing: {k}" for k in REQUIRED_SPEC_KEYS if k not in spec]
    if errs:
        return errs
    errs = _validate_spec_functions(spec)
    errs += [f"gate {g.get('id', '?')}: kind and diagram are required" for g in spec["gates"]
             if g.get("kind") not in ("OR", "AND", "IT") or not g.get("diagram")]
    errs += [f"arrow {a.get('from')}->{a.get('to')}: from, to and a kind of trigger or precedes are required"
             for a in spec["arrows"] if not a.get("from") or not a.get("to") or a.get("kind", "trigger") not in ("trigger", "precedes")]
    return errs


def _flow_direction(ends, cfg):
    s, t = ends
    store, ext, proc = cfg
    if t == store:
        return "in" if s.startswith(ext) else "out"
    if s == store:
        return "in" if t.startswith(proc) else "out"
    return "in" if s.startswith(ext) else "out"


def flow_io(spec, flows, fn):
    """Inputs and outputs of one function, by the flow rules in the spec."""
    rules = spec["flow_rules"]
    sf, tf = rules.get("source_field", "source"), rules.get("sink_field", "sink")
    cfg = (rules["store_process"], rules["external_prefix"], rules["store_process"].split(".")[0] + ".")
    by_id = {e["id"]: e for e in flows["entries"]}
    direct = {d["flow"]: (d["from"], d["to"]) for d in spec.get("direct_flows", [])}
    ins, outs = [], []
    for fl in fn.get("flows", []):
        if fl not in direct and fl in by_id:
            (ins if _flow_direction((by_id[fl][sf], by_id[fl][tf]), cfg) == "in" else outs).append(fl)
    for fl, (a, b) in direct.items():
        if a == fn["id"]:
            outs.append(fl)
        if b == fn["id"]:
            ins.append(fl)
    return sorted(set(ins), key=FC.natkey), sorted(set(outs), key=FC.natkey)


def _make_functions(spec, flows):
    attach = collections.defaultdict(list)
    for c in spec.get("cross_cutting", []):
        for t in c.get("attaches", []):
            attach[t].append(c["id"])
    functions = []
    for g in spec["groups"]:
        kids = [f for f in spec["functions"] if f["id"].rsplit(".", 1)[0] == g["id"]]
        worst = max((f["status"] for f in kids), key=FC.SEVERITY.get, default="green")
        functions.append({"id": g["id"], "name": g["name"], "type": "functional", "uncertainty": worst,
                          "delves_to": g["id"], "inputs": [], "outputs": [], "source_cc": []})
        for f in kids:
            ins, outs = flow_io(spec, flows, f)
            rec = {"id": f["id"], "name": f["name"], "type": "functional", "uncertainty": f["status"], "delves_to": None,
                   "inputs": [{"kind": "data_flow", "ref": r} for r in ins],
                   "outputs": [{"kind": "data_flow", "ref": r} for r in outs]}
            if f.get("use_cases"):
                rec["source_uc"] = ", ".join(f["use_cases"])
            rec["source_cc"] = attach.get(f["id"], [])
            functions.append(rec)
    return functions


def _make_gates(spec):
    gates = []
    for g in spec["gates"]:
        rec = {"id": g["id"], "kind": g["kind"], "open_pos": g.get("open_pos", "node " + g["id"]),
               "close_pos": g.get("close_pos", "node " + g["id"] + ".close"), "purpose": g.get("purpose", "")}
        rec.update({k: g[k] for k in ("guard", "termination") if k in g})
        gates.append(rec)
    return gates


def make_artifact(spec, flows, out_dir):
    up, top = spec["upstream"], spec["top"]
    return {
        "_schema": "module-3.ffbd.v1",
        "_output_path": str(out_dir / "ffbd-v1.json"),
        "_upstream_refs": {"scope_tree": up.get("scope_tree", ""), "context_diagram": up.get("context_diagram", ""),
                           "data_flows": up.get("data_flows", ""), "ffbd_top_level": f"{top['id']} in this file"},
        "produced_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        "produced_by": spec["produced_by"], "system_name": spec["system_name"], "top_level_diagram_id": top["id"],
        "functions": _make_functions(spec, flows),
        "arrows": [{"from": a["from"], "to": a["to"], "kind": a.get("kind", "trigger"),
                    **({"label": a["label"]} if a.get("label") else {})} for a in spec["arrows"]],
        "logic_gates": _make_gates(spec), "data_blocks": spec.get("data_blocks", []),
        "cross_cutting_pervasive": [{"id": c["id"], "name": c["name"], "applies_to": c["applies_to"]}
                                    for c in spec.get("cross_cutting", [])],
        "mermaid_paths": spec.get("mermaid_paths", [str(out_dir / "ffbd.md")]),
    }


def cut_status_line(spec):
    if spec.get("cut_approved") is True:
        return f"Cut approved: yes. {spec.get('cut_approval_quote', '')}".rstrip()
    return "Cut approved: no. The user has not approved the decomposition cut in words."


def nodes_and_edges(m, diag):
    edges = [a for a in m.arrows if m.diagram_of(a["from"]) == diag or m.diagram_of(a["to"]) == diag]
    if diag == m.top:
        edges = [a for a in edges if m.diagram_of(a["from"]) == diag and m.diagram_of(a["to"]) == diag]
    nodes = []
    for a in edges:
        for x in (a["from"], a["to"]):
            if x not in nodes and m.is_node(x):
                nodes.append(x)
    return nodes, [a for a in edges if m.is_node(a["from"]) and m.is_node(a["to"])]


def gate_label(m, x, foreign):
    g = m.gate_of(x)
    text = g + (" close" if x.endswith(".close") else "")
    return text + (f" in {m.home.get(g, '?')}" if foreign else "")


def mermaid(m, diag):
    mid = lambda x: x.replace(".", "_")
    nodes, edges = nodes_and_edges(m, diag)
    out = ['%%{init: {"flowchart": {"useMaxWidth": true}}}%%', "flowchart LR" if diag == m.top else "flowchart TB"]
    for x in nodes:
        foreign = m.diagram_of(x) != diag
        if m.gate_of(x):
            out.append(f'  {mid(x)}(("{gate_label(m, x, foreign)}"))' + (":::ref" if foreign else ":::gate"))
        else:
            label = f"{x} {m.funcs[x]['name']}".replace('"', "'")
            out.append(f'  {mid(x)}["{label}"]' + (":::ref" if foreign else f":::{m.funcs[x]['uncertainty']}"))
    for a in edges:
        arrow = "==>" if a["kind"] == "trigger" else "-->"
        lab = a.get("label", "").replace('"', "'")
        out.append(f"  {mid(a['from'])} {arrow}" + (f'|"{lab}"| ' if lab else " ") + mid(a["to"]))
    out += ["  classDef green fill:#12351f,stroke:#3fb950,color:#e6edf3", "  classDef yellow fill:#3a2f0b,stroke:#d29922,color:#e6edf3",
            "  classDef red fill:#3d1414,stroke:#f85149,color:#e6edf3", "  classDef gate fill:#1f2937,stroke:#8b949e,color:#e6edf3",
            "  classDef ref fill:#0d1117,stroke:#6e7681,color:#8b949e,stroke-dasharray: 4 3"]
    return "\n".join(out), nodes, edges


def ofk(m, diag, title):
    oid = lambda x: x.replace(".", "-").lower()
    q = lambda s: '"' + s.replace('"', "'") + '"'
    nodes, edges = nodes_and_edges(m, diag)
    out = ["flowchart right" if diag == m.top else "flowchart down", f"title: {title}", "icons: off"]
    for x in nodes:
        foreign = m.diagram_of(x) != diag
        if m.gate_of(x):
            out.append(f"{oid(x)} = {q(gate_label(m, x, foreign))} [circle, {'#eeeeee' if foreign else '#e0e0e0'}]")
        elif foreign:
            out.append(f"{oid(x)} = {q(x + ' ' + m.funcs[x]['name'] + ' (other diagram)')} [#eeeeee]")
        else:
            out.append(f"{oid(x)} = {q(x + ' ' + m.funcs[x]['name'])} [{FC.FILL.get(m.funcs[x].get('uncertainty'), '#eeeeee')}]")
    for a in edges:
        lab = a.get("label", "")
        lab = ("starts: " + lab if lab else "starts") if a["kind"] == "trigger" else lab
        out.append(f"{oid(a['from'])} -> {oid(a['to'])}" + (f" : {q(lab)}" if lab else ""))
    return "\n".join(out) + "\n"


def titles(m, spec):
    t = {m.top: f"{m.top} {spec['top']['title']}"}
    t.update({g: f"{g} {m.funcs[g]['name']}" for g in m.groups})
    return t


def _gate_rows(m, diag):
    gs = [g for g in m.gates.values() if m.home.get(g["id"]) == diag]
    if not gs:
        return []
    return ["| Gate | Kind | Condition | Purpose |", "|---|---|---|---|",
            *[f"| {g['id']} | {g['kind']} | {g.get('guard') or g.get('termination') or ''} | {g.get('purpose', '')} |" for g in gs], ""]


def _leaf_rows(m, diag):
    if diag == m.top:
        return []
    rows = [f"| {f['id']} {f['name']} | {f.get('source_uc', '')} | {', '.join(m.refs(f, 'inputs')) or 'none'} | "
            f"{', '.join(m.refs(f, 'outputs')) or 'none'} |" for f in m.leaves if f["id"].rsplit(".", 1)[0] == diag]
    return ["| Function | Use cases | Inputs | Outputs |", "|---|---|---|---|", *rows, ""]


def diagram_section(m, diag, title):
    mm, _, edges = mermaid(m, diag)
    body = "No arrows are drawn in this diagram.\n" if not edges else f"```mermaid\n{mm}\n```\n"
    return [f"## {title}\n", body] + _gate_rows(m, diag) + _leaf_rows(m, diag)


def _page_intro_and_checks(page_in):
    spec, summary = page_in.spec, page_in.summary
    lines = [
        f"# FFBD for {spec['system_name']}\n",
        f"Built {page_in.built} by `scripts/ffbd.py build`. Data file: `ffbd-v1.json`. OpenFlowKit files: `ofk/<diagram>.ofk`.\n",
        cut_status_line(spec) + "\n", "## How to read it\n",
        "- A box is one function. A group such as `F.4` holds functions such as `F.4.2`.",
        "- A thin arrow is `precedes`, the next function starts some time later. A thick arrow is `trigger`, it starts at once.",
        "- A circle is a gate and shows its id. AND runs every branch. OR runs one branch. IT repeats the part between its open and close circles.",
        "- A dashed box belongs to another diagram.",
        *[f"- {k.capitalize()}: {spec['status_legend'].get(k, '')}" for k in ("green", "yellow", "red")],
        "", "## Checks\n", "| Check | Result | Items |", "|---|---|---|",
    ]
    for cid in FC.CHECK_IDS:
        r = summary.res[cid]
        detail = f"{len(r['items'])}" + (f" ({r['note']})" if r.get("note") else "") if r["status"] == "FAIL" else (r.get("detail") or r.get("reason") or "")
        lines.append(f"| {cid} | {r['status']} | {detail} |")
    c = summary.counts
    lines.append(f"\nVerdict: {summary.verdict}. Diagrams {c['diagrams']}, groups {c['groups']}, leaves {c['leaves']}, arrows {c['arrows_total']}, "
                 f"gates {c['gates_total']}, flows used {c['flows_used']} of {c['flows_total']}.\n")
    return lines


def _page_findings(res):
    lines, shown = ["## Findings\n"], False
    for cid in FC.CHECK_IDS:
        r = res[cid]
        if r["status"] != "FAIL":
            continue
        shown = True
        lines += [f"### {cid}, {len(r['items'])} items\n"] + [f"- {it}" for it in r["items"][:50]]
        if len(r["items"]) > 50:
            lines.append(f"- and {len(r['items']) - 50} more")
        lines.append("")
    return lines if shown else lines + ["No check failed.\n"]


def _page_multi_and_cc(m, spec):
    lines = []
    multi = [x for x in m.funcs if len(m.out[x]) > 1]
    if multi:
        lines += ["## Functions with more than one exit\n", "| Function | Exits | Declared reason |", "|---|---|---|",
                  *[f"| {x} {m.funcs[x]['name']} | {', '.join(m.out[x])} | {m.sfunc.get(x, {}).get('multi_exit_reason', 'none')} |" for x in multi], ""]
    cc = m.ffbd.get("cross_cutting_pervasive", [])
    if cc:
        att = {c["id"]: c.get("attaches", []) for c in spec.get("cross_cutting", [])}
        lines += ["## Functions that apply everywhere\n", "| Id | Function | Applies to | Attached to |", "|---|---|---|---|",
                  *[f"| {c['id']} | {c['name']} | {c['applies_to']} | {len(att.get(c['id'], []))} functions |" for c in cc], ""]
    return lines


def write_page(page_in):
    ttl = titles(page_in.m, page_in.spec)
    lines = _page_intro_and_checks(page_in)
    for diag in page_in.m.diagrams():
        lines += diagram_section(page_in.m, diag, ttl[diag])
    lines += _page_findings(page_in.summary.res) + _page_multi_and_cc(page_in.m, page_in.spec)
    (page_in.out_dir / "ffbd.md").write_text("\n".join(lines) + "\n")


def _stage_and_copy(art_and_inputs, out_dir):
    art, flows, spec, decomp = art_and_inputs
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir.parent) as staged:
        os.chmod(staged, 0o755)
        staging = pathlib.Path(staged)
        ffbd_path = staging / "ffbd-v1.json"
        ffbd_path.write_text(json.dumps(art, indent=2) + "\n")
        m = FC.Model(art, flows, FC.ModelExtras(spec=spec, decomp=decomp, page_text=cut_status_line(spec)))
        summary = FC.run_checks(m, ffbd_path)
        built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        write_page(PageInput(m, spec, summary, staging, built))
        ttl, wrote = titles(m, spec), ["ffbd-v1.json", "ffbd.md"]
        (staging / "ofk").mkdir()
        for diag in m.diagrams():
            if nodes_and_edges(m, diag)[1]:
                (staging / "ofk" / f"{diag}.ofk").write_text(ofk(m, diag, ttl[diag]))
                wrote.append(f"ofk/{diag}.ofk")
        shutil.copytree(staging, out_dir, dirs_exist_ok=True)
    return summary, wrote


def cmd_build(args):
    out_dir = pathlib.Path(args.out)
    if (out_dir / "ffbd-v1.json").exists():
        print(f"refused: {out_dir / 'ffbd-v1.json'} already exists. Use a fresh folder.", file=sys.stderr)
        return 3
    spec, flows = FC.load(args.spec), FC.load(args.flows)
    decomp = FC.load(args.decomposition) if args.decomposition else None
    errs = validate_spec(spec)
    if errs:
        print("spec errors:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 3
    summary, wrote = _stage_and_copy((make_artifact(spec, flows, out_dir), flows, spec, decomp), out_dir)
    print(f"wrote {len(wrote)} files in {out_dir}: " + ", ".join(wrote))
    return FC.finish(summary, args.report)


def cmd_check(args):
    ffbd_path = pathlib.Path(args.ffbd)
    ffbd_doc, flows = FC.load(ffbd_path), FC.load(args.flows)
    spec = FC.load(args.spec) if args.spec else None
    decomp = FC.load(args.decomposition) if args.decomposition else None
    page = pathlib.Path(args.page) if args.page else ffbd_path.parent / "ffbd.md"
    page_text = page.read_text() if page.exists() else None
    m = FC.Model(ffbd_doc, flows, FC.ModelExtras(spec=spec, decomp=decomp, page_text=page_text))
    summary = FC.run_checks(m, ffbd_path)
    if m.inferred_homes:
        print("note: no declared diagram for gates " + ", ".join(f"{g} ({d})" for g, d in m.inferred_homes.items())
              + ". Inferred from the arrows. Pass --spec to use declared diagrams.", file=sys.stderr)
    return FC.finish(summary, args.report)


def _init_spec_doc(d, decomposition_path):
    fid = lambda c: "F." + c[1:]
    rules, up, path = d.get("flow_rules", {}), dict(d.get("upstream", {})), d.get("path_order", [])
    if decomposition_path:
        up["decomposition"] = decomposition_path
        up.setdefault("scope_tree", decomposition_path)
    up.setdefault("context_diagram", "")
    return {
        "system_name": d["system_name"], "produced_by": "", "cut_approved": bool(d.get("cut_approved")),
        "cut_approval_quote": d.get("cut_approval_quote") or "", "upstream": up,
        "flow_rules": {"source_field": "source", "sink_field": "sink",
                       "store_process": rules.get("hub_process", rules.get("store_process", "")),
                       "external_prefix": rules.get("external_prefix", "EXT")},
        "status_legend": {"green": "", "yellow": "", "red": ""}, "top": {"id": "F.0", "title": ""},
        "groups": [{"id": fid(g["id"]), "name": g["name"], "decomp_ref": g["id"]} for g in d["groups"]],
        "functions": [{"id": fid(f["id"]), "name": f["name"], "decomp_ref": f["id"],
                       "use_cases": [str(u) for u in f["use_cases"]], "flows": f["flows"]} for f in d["functions"]],
        "direct_flows": [{"flow": x["flow"], "from": fid(x["from"]), "to": fid(x["to"])} for x in d.get("direct_flows", [])],
        "gates": [], "arrows": [{"from": fid(a), "to": fid(b), "kind": "trigger", "label": ""} for a, b in zip(path, path[1:])],
        "cross_cutting": [], "data_blocks": [],
    }


def cmd_init(args):
    out = pathlib.Path(args.out)
    if out.exists():
        print(f"refused: {out} already exists.", file=sys.stderr)
        return 3
    d = FC.load(args.functions)
    if d.get("_schema") != "prd.decomposition-functions.v1":
        print(f"BLOCKED: {args.functions} is not a prd.decomposition-functions.v1 file. Run the decomposition skill.", file=sys.stderr)
        return 2
    spec = _init_spec_doc(d, args.decomposition)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"wrote {out}: {len(spec['groups'])} groups, {len(spec['functions'])} functions, "
          f"{len(spec['direct_flows'])} direct flows, {len(spec['arrows'])} F.0 path arrows.")
    lb = d.get("loop_back")
    if lb:
        print(f"todo: loop back F.{lb['from'][1:]} to F.{lb['to'][1:]} needs an IT gate pair on F.0.")
    print("todo: status, gates, group diagram arrows, performers, cross_cutting, status_legend, top.title.")
    return 0


def draw_pages(doc):
    """One (page name, DSL text) per diagram that has an arrow. The names come from the copy, not from a spec."""
    m = FC.Model(FC.readable(doc), {"entries": []})
    names = {m.top: f"{m.top} {doc.get('system_name', '')}".strip()}
    names.update({g: f"{g} {m.funcs[g]['name']}" for g in m.groups})
    return [(names[d], ofk(m, d, names[d])) for d in m.diagrams() if nodes_and_edges(m, d)[1]]


def contract_draw(args):
    doc = SC.one_doc(args.docs, "ffbd-v1-*.json")
    return SC.scene_from_ofk(draw_pages(doc), f"{doc.get('system_name', 'FFBD')} FFBD")
