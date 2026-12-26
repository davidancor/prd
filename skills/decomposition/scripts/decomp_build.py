"""Spec validation, artifact build, markdown page rendering, and draw DSL for decomposition.py."""
from __future__ import annotations

import collections
from dataclasses import dataclass
import datetime
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stage_contract as SC  # noqa: E402
import decomp_checks as DC  # noqa: E402

REQUIRED_SPEC_KEYS = (
    "system_name", "produced_by", "date", "cut_approved", "plane", "plane_rationale", "path_order",
    "groups", "functions", "plane_alignment", "performer_kinds", "people",
)


@dataclass(frozen=True)
class PageInput:
    spec: dict
    D: dict
    X: dict
    a: dict
    summary: DC.CheckSummary
    flows: dict
    flows_name: str
    out_dir: pathlib.Path
    built: str


def _validate_spec_header(spec):
    errs = []
    if spec["plane"] not in DC.PLANES13:
        errs.append(f"plane {spec['plane']} is not one of the 13")
    if not isinstance(spec["cut_approved"], bool):
        errs.append("cut_approved must be true or false")
    elif spec["cut_approved"] and not str(spec.get("cut_approval_quote") or "").strip():
        errs.append("cut_approved is true and cut_approval_quote is empty")
    ess = spec.get("essential_complexity")
    if ess is not None and (not isinstance(ess, int) or ess < 0):
        errs.append("essential_complexity must be null or a whole number")
    return errs


def _validate_spec_functions(spec, gids):
    errs = [f"group id {g} is not C<n>" for g in gids if not DC.GROUP_ID.match(str(g))]
    errs += [f"duplicate id {i}" for i, n in collections.Counter(gids + [f.get("id") for f in spec["functions"]]).items() if n > 1]
    for f in spec["functions"]:
        fid = f.get("id")
        if not DC.FUNC_ID.match(str(fid)):
            errs.append(f"function id {fid} is not C<n>.<m>")
        elif fid.split(".")[0] not in gids:
            errs.append(f"function {fid} is in an unknown group")
        errs += [f"function {fid} has no {k}" for k in ("name", "use_cases", "flows") if not f.get(k)]
        errs += [f"function {fid} {k} must be a list of strings" for k in ("use_cases", "flows")
                 if not all(isinstance(x, str) for x in f.get(k, []))]
    return errs


def _validate_spec_alignment(spec, gids):
    path = spec["path_order"]
    errs = [f"path_order names {g}, which is not a group" for g in path if g not in gids]
    lb = spec.get("loop_back")
    if lb and (lb.get("from") not in path or lb.get("to") not in path):
        errs.append("loop_back from and to must be on path_order")
    other, rows = [p for p in DC.PLANES13 if p != spec["plane"]], spec["plane_alignment"]
    errs += [f"plane_alignment row {p} is not one of the other 12 planes" for p in rows if p not in other]
    errs += [f"plane_alignment row missing: {p}" for p in other if p not in rows and p not in DC.COMPUTED_ROWS]
    for p, r in rows.items():
        if not isinstance(r.get("aligned"), bool) or not str(r.get("reason", "")).strip():
            errs.append(f"plane_alignment row {p} needs aligned true or false and a reason")
    return errs


def validate_spec(spec):
    errs = [f"spec key missing: {k}" for k in REQUIRED_SPEC_KEYS if k not in spec]
    if errs:
        return errs
    gids = [g.get("id") for g in spec["groups"]]
    return _validate_spec_header(spec) + _validate_spec_functions(spec, gids) + _validate_spec_alignment(spec, gids)


def _computed_plane_row(p, spec, a_flows):
    a, flows = a_flows
    people, names = set(spec["people"]), flows.get("externals", {})
    if p == "suppliers":
        vendors = {k: v for k, v in a["ext_groups"].items() if k not in people}
        one = sum(len(v) == 1 for v in vendors.values())
        return {"plane": p, "aligned": bool(vendors) and one / len(vendors) >= 0.5, "basis": "computed",
                "reason": f"{one} of {len(vendors)} outside systems touch one group only."}
    touched = {k: sorted(a["ext_groups"][k], key=DC.natkey) for k in sorted(people, key=DC.natkey) if k in a["ext_groups"]}
    spread = [k for k, v in touched.items() if len(v) > 1]
    said = " ".join(f"The {names.get(k, k)} touches {', '.join(v)}." for k, v in touched.items())
    prefix = "Each person touches one group. " if not spread else "The touch points of the people are spread. "
    return {"plane": p, "aligned": not spread, "basis": "computed", "reason": prefix + said}


def plane_rows(spec, a, flows):
    """The 12 rows. The two computed rows come from the flow file unless the spec gives a judgment for them."""
    rows = []
    for p in DC.PLANES13:
        if p == spec["plane"]:
            continue
        if p in spec["plane_alignment"]:
            r = spec["plane_alignment"][p]
            rows.append({"plane": p, "aligned": r["aligned"], "basis": "judgment", "reason": r["reason"]})
        else:
            rows.append(_computed_plane_row(p, spec, (a, flows)))
    return rows


def _build_functions_doc(spec):
    groups = [{"id": g["id"], "name": g["name"]} for g in spec["groups"]]
    functions = []
    for f in spec["functions"]:
        row = {"id": f["id"], "name": f["name"], "group": f["id"].split(".")[0],
               "use_cases": list(f["use_cases"]), "flows": list(f["flows"])}
        row.update({k: f[k] for k in ("performers", "one_job_reason", "use_case_reason") if f.get(k)})
        functions.append(row)
    lb = spec.get("loop_back")
    return {
        "_schema": DC.FUNCS_ID, "system_name": spec["system_name"], "produced_by": spec["produced_by"], "date": spec["date"],
        "upstream": spec.get("upstream", {}), "flow_rules": spec.get("flow_rules", {}), "plane": spec["plane"],
        "cut_approved": spec["cut_approved"], "cut_approval_quote": spec.get("cut_approval_quote") if spec["cut_approved"] else None,
        "path_order": list(spec["path_order"]), "loop_back": {"from": lb["from"], "to": lb["to"]} if lb else None,
        "groups": groups, "functions": functions,
        "direct_flows": [{"flow": d["flow"], "from": d["from"], "to": d["to"]} for d in spec.get("direct_flows", [])],
        "plane_alignment": [],
    }


def _build_clusters(groups, functions, a):
    clusters = []
    for g in groups:
        r = a["clusters"][g["id"]]
        n = r["n"]
        clusters.append({
            "cluster_id": g["id"], "name": g["name"],
            "entities": [f"{f['id']} {f['name']}" for f in functions if f["group"] == g["id"]],
            "internal_coupling_score": r["internal"], "external_coupling_score": r["external"],
            "level_2_detail_populated": n > 0, "level_2_relationship_evidence": DC.evidence(n, r["flows"], r["pairs"]),
            "needs_subdivision": n > 9, "consider_merging_level": n < 5,
        })
    return clusters


def _complexity_derivations(nums):
    n1, n2, n3, n4 = nums
    return {
        "sum": {"formula": "C = N1 + N2 + N3 + N4", "inputs": {"N1": n1, "N2": n2, "N3": n3, "N4": n4}, "kb_source": "inline", "kb_section": "sum of N1 to N4"},
        "boothroyd_dewhurst": {"formula": "C = (N1 * N2 * N3)^(1/3)", "inputs": {"N1": n1, "N2": n2, "N3": n3}, "kb_source": "inline", "kb_section": "Boothroyd-Dewhurst cube root"},
    }


def _build_plane_doc(spec, X, a_rows):
    a, rows = a_rows
    score = round(sum(1 for r in rows if r["aligned"]) / len(rows), 2)
    n1, n2, n3, n4 = a["N1"], len(spec["performer_kinds"]), a["N3"], a["N4"]
    c, cbd = n1 + n2 + n3 + n4, round((n1 * n2 * n3) ** (1 / 3), 2)
    ess = c if spec.get("essential_complexity") is None else spec["essential_complexity"]
    D = {
        "_schema": DC.SCHEMA_ID, "_phase_status": "complete" if (score >= 0.5 and spec["cut_approved"]) else "in_progress",
        "decomposition_plane": spec["plane"], "plane_alignment_score": score, "plane_rationale": spec["plane_rationale"],
        "complexity_measures": {"N1": n1, "N2": n2, "N3": n3, "N4": n4, "C_sum": c, "C_boothroyd_dewhurst": cbd, "complexity_source": "sum"},
        "complexity_derivations": _complexity_derivations((n1, n2, n3, n4)),
        "essential_complexity": ess, "delta_above_essential": c - ess, "gratuitous_complexity_flag": c - ess > 0,
        "level_1_clusters": _build_clusters(X["groups"], X["functions"], a),
    }
    if spec.get("target_organization"):
        row = next((r for r in rows if r["plane"] == "organization_conway"), None)
        aligned = True if row is None else row["aligned"]
        D["conway_law_alignment"] = {"target_organizational_structure": spec["target_organization"], "aligned": aligned,
                                     "misalignment_notes": None if aligned else row["reason"]}
    D["method_refs"] = []
    return D


def make_artifacts(spec, flows):
    X = _build_functions_doc(spec)
    a = DC.analyze(flows.get("entries", []), X)
    rows = plane_rows(spec, a, flows)
    X["plane_alignment"] = rows
    return _build_plane_doc(spec, X, (a, rows)), X, a


def cut_status_line(X):
    if X["cut_approved"] and str(X.get("cut_approval_quote") or "").strip():
        return f"Cut approved: yes. The user said: \"{X['cut_approval_quote']}\""
    return "Cut approved: no. The user has not approved the cut in words. The status stays in progress."


def fmt_ids(ids):
    return ", ".join(sorted(ids, key=DC.natkey))


def _mermaid_lines(X, a):
    groups, path, lb = X["groups"], X["path_order"], X["loop_back"]
    mm = ["flowchart LR"]
    decl = {g["id"]: f'{g["id"]}["{g["id"]} {g["name"]}"]' for g in groups}
    if path:
        mm.append("  " + " --> ".join(decl[g] for g in path))
    if lb:
        mm.append(f"  {lb['from']} -->|loop back| {lb['to']}")
    for g in groups:
        if g["id"] in path:
            continue
        mm.append(f"  {decl[g['id']]}")
        touched = sorted({b if a_ == g["id"] else a_ for a_, b, _ in a["iface"]
                          if g["id"] in (a_, b) and (b if a_ == g["id"] else a_) in path}, key=DC.natkey)
        mm += [f"  {g['id']} -.-> {t}" for t in touched]
    return mm


def cut_diagram(X, a):
    """The Mermaid drawing of the cut and the sentence that says how to read it, as lines of Markdown."""
    path = X["path_order"]
    mat = collections.Counter((x, y) for x, y, _ in a["iface"])
    zero = [f"{x} to {y}" for x, y in zip(path, path[1:]) if mat.get((x, y), 0) == 0]
    note = f"Steps with no interface in the flow file: {', '.join(zero)}.\n" if zero else "Every step has at least one interface to the next step.\n"
    return [
        "```mermaid\n" + "\n".join(_mermaid_lines(X, a)) + "\n```\n",
        "Solid arrows show the order of the path. Dashed arrows show a group off the path that shares a record or flow with a path group. " + note,
    ]


def _page_intro_and_groups(page_in):
    D, X, a = page_in.D, page_in.X, page_in.a
    lines = [
        f"# Decomposition plane for {X['system_name']}\n",
        f"Date: {X['date']}. Status: {D['_phase_status'].replace('_', ' ')}. Built {page_in.built} by `scripts/decomposition.py build` "
        f"from `{page_in.flows_name}` ({page_in.summary.counts['flows']} flows). Data files: `{DC.OUT_D}` and `{DC.OUT_X}`.\n",
        cut_status_line(X) + "\n", "## The cut\n",
        f"Plane: `{X['plane']}`, number {DC.PLANES13.index(X['plane']) + 1} of the 13.\n",
        D["plane_rationale"] + "\n", *cut_diagram(X, a),
        "## Level 1 groups\n",
        "| Group | Functions | Flows | Function pairs linked inside | Internal coupling | Interfaces to other groups | External coupling |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in X["groups"]:
        r = a["clusters"][g["id"]]
        lines.append(f"| {g['id']} {g['name']} | {r['n']} | {r['flows']} | {r['pairs']} of {r['n'] * (r['n'] - 1) // 2} | {r['internal']} | {r['ext']} | {r['external']} |")
    lines += ["", "Internal coupling is linked function pairs over possible pairs. External coupling is the group's share of all interfaces between groups. Both definitions follow the decomposition rubric.\n"]
    return lines


def _page_functions_and_checks(X, summary):
    lines = ["## Level 2 functions\n"]
    for g in X["groups"]:
        lines += [f"### {g['id']} {g['name']}\n", "| Function | Use cases | Flows |", "|---|---|---|"]
        lines += [f"| {f['id']} {f['name']} | {', '.join(f['use_cases'])} | {fmt_ids(f['flows'])} |"
                  for f in X["functions"] if f["group"] == g["id"]]
        lines.append("")
    lines += ["## Checks\n", "| Check | Result | Items |", "|---|---|---|"]
    for cid in DC.CHECK_IDS:
        r = summary.res[cid]
        detail = f"{len(r['items'])}" if r["status"] == "FAIL" else (r.get("detail") or r.get("reason") or "")
        lines.append(f"| {cid} | {r['status']} | {detail} |")
    lines.append(f"\nVerdict: {summary.verdict}. Rules for each check are in `references/checks.md`.\n")
    return lines


def _page_alignment_and_matrix(D, X, a):
    s = D["plane_alignment_score"]
    mat = collections.Counter((x, y) for x, y, _ in a["iface"])
    groups = X["groups"]
    lines = [
        "## Plane alignment, two definitions\n", "| Definition | Score | Needed | Result |", "|---|---|---|---|",
        f"| Schema method: share of the other 12 planes that line up | {s} | 0.5 | {'at least' if s >= 0.5 else 'below'} |",
        f"| Method page: share of group interfaces that follow the path, path groups only ({len(a['on_path'])} interfaces) | {a['edge_path']:.2f} | 0.5 | {'at least' if a['edge_path'] >= 0.5 else 'below'} |",
        f"| Method page: share of all {len(a['iface'])} interfaces that follow the path | {a['edge_all']:.2f} | 0.5 | {'at least' if a['edge_all'] >= 0.5 else 'below'} |",
        "", "The two definitions differ. One definition counts planes while the other counts interfaces. The file stores the plane count to match the schema.\n",
        "### Interfaces between groups\n",
        f"{len(a['iface'])} interfaces. One interface is one record or direct flow that one group writes and another reads. An interface follows the path when it runs to a later step, or along the loop back.\n",
        "| From \\ To | " + " | ".join(g["id"] for g in groups) + " |", "|---|" + "---|" * len(groups),
    ]
    for g in groups:
        lines.append(f"| {g['id']} | " + " | ".join(("-" if g["id"] == h["id"] else str(mat.get((g["id"], h["id"]), 0))) for h in groups) + " |")
    back = sorted((x, y, lbl) for x, y, lbl in a["on_path"] if not a["follows"](x, y))
    lines += ["", f"Interfaces on the path that run backward, {len(back)} of {len(a['on_path'])}:\n",
              "| From | To | Record or flow |", "|---|---|---|"]
    lines += [f"| {x} | {y} | `{lbl}` |" for x, y, lbl in back] + [""]
    return lines


def _page_planes_and_complexity(spec, D, X_a_flows):
    X, a, flows = X_a_flows
    cm, given = D["complexity_measures"], spec.get("essential_complexity") is not None
    nj = sum(1 for r in X["plane_alignment"] if r["basis"] == "judgment")
    lines = ["### The other 12 planes\n", "| Plane | Lines up | Basis | Reason |", "|---|---|---|---|"]
    lines += [f"| `{r['plane']}` | {'yes' if r['aligned'] else 'no'} | {r['basis']} | {r['reason']} |" for r in X["plane_alignment"]]
    lines += [f"\n{nj} rows are judgment. {len(X['plane_alignment']) - nj} are computed from the flow file.\n",
              "### People and outside systems per group\n", "| Who | Groups touched |", "|---|---|"]
    lines += [f"| {k} {flows.get('externals', {}).get(k, '')} | {fmt_ids(a['ext_groups'][k])} |" for k in sorted(a["ext_groups"], key=DC.natkey)]
    lines += [
        "", "## Complexity\n", "| Measure | Meaning here | Value |", "|---|---|---|",
        f"| N1 | level 2 functions | {cm['N1']} |",
        f"| N2 | kinds of performer: {', '.join(spec['performer_kinds'])} | {cm['N2']} |",
        f"| N3 | interfaces between groups | {cm['N3']} |",
        f"| N4 | flow classes in use | {cm['N4']} |",
        f"| C, the sum | N1 + N2 + N3 + N4 | {cm['C_sum']} |",
        f"| C, cube-root variant | (N1 x N2 x N3)^(1/3) | {cm['C_boothroyd_dewhurst']} |",
        f"| Essential complexity | {'given by the user' if given else 'not given, set equal to C until the user gives a number'} | {D['essential_complexity']} |",
        f"| Above essential | C minus essential | {D['delta_above_essential']} |", "",
    ]
    return lines


def _page_decisions_and_facts(spec, D, X_a_flows):
    X, a, flows = X_a_flows
    s, cm, given = D["plane_alignment_score"], D["complexity_measures"], spec.get("essential_complexity") is not None
    dec = []
    if not (X["cut_approved"] and str(X.get("cut_approval_quote") or "").strip()):
        dec.append("Approve the cut in words. The status stays in progress until the user does.")
    if s < 0.5:
        dec.append(f"Plane alignment is {s}, under 0.5. The status cannot reach complete. Change the cut or the plane.")
    if not given:
        dec.append(f"The essential complexity number. The method says the user gives it. The file holds the actual value, {cm['C_sum']}, so the excess complexity flag stays off.")
    dec += spec.get("open_decisions", [])
    lines = ["## Open decisions\n"] + [f"- {d}" for d in dec] + ["", "## Facts the next step needs\n"]
    hub = (spec.get("flow_rules") or {}).get("hub_process")
    if hub:
        n = sum(1 for e in flows["entries"] if hub in (e.get("source"), e.get("sink")))
        lines.append(f"- {n} of {len(flows['entries'])} flows pass through `{hub}`. It serves every group, so it is a part and not a group.")
    full = [g["id"] for g in X["groups"] if a["clusters"][g["id"]]["n"] == 9]
    small = [g["id"] for g in X["groups"] if a["clusters"][g["id"]]["n"] < 5]
    lines.append(f"- Groups at the limit of 9 functions: {', '.join(full) if full else 'none'}. One more function in any of them forces a split.")
    lines.append(f"- Groups under 5 functions, which the method flags for a possible merge: {', '.join(small) if small else 'none'}.")
    return lines + [f"- {fct}" for fct in spec.get("next_step_facts", [])] + [""]


def _page_findings(res):
    lines, shown = ["## Findings\n"], False
    for cid in DC.CHECK_IDS:
        r = res[cid]
        if r["status"] not in ("FAIL", "GAP"):
            continue
        shown = True
        if r["status"] == "GAP":
            lines.append(f"### {cid}, gap\n\n{r['reason']}\n")
            continue
        lines.append(f"### {cid}, {len(r['items'])} items\n")
        lines += [f"- {it}" for it in r["items"][:50]]
        if len(r["items"]) > 50:
            lines.append(f"- and {len(r['items']) - 50} more. Run `check` for the full list.")
        if r.get("note"):
            lines.append(f"\n{r['note']}")
        lines.append("")
    if not shown:
        lines.append("No failing or open checks.\n")
    return lines


def write_page(page_in):
    xaf = (page_in.X, page_in.a, page_in.flows)
    lines = (
        _page_intro_and_groups(page_in)
        + _page_functions_and_checks(page_in.X, page_in.summary)
        + _page_alignment_and_matrix(page_in.D, page_in.X, page_in.a)
        + _page_planes_and_complexity(page_in.spec, page_in.D, xaf)
        + _page_decisions_and_facts(page_in.spec, page_in.D, xaf)
        + _page_findings(page_in.summary.res)
    )
    (page_in.out_dir / DC.OUT_MD).write_text("\n".join(lines) + "\n")


def _write_build_outputs(docs_spec, flows, args):
    D, X, spec = docs_spec
    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    d_path = out_dir / DC.OUT_D
    d_path.write_text(json.dumps(D, indent=2) + "\n")
    (out_dir / DC.OUT_X).write_text(json.dumps(X, indent=2) + "\n")
    summary = DC.run_checks((D, X, flows), d_path)
    built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    write_page(PageInput(spec, D, X, summary.ctx.a, summary, flows, pathlib.Path(args.flows).name, out_dir, built))
    print(f"wrote 3 files in {out_dir}: {DC.OUT_D}, {DC.OUT_X}, {DC.OUT_MD}")
    return DC.finish(summary, args.report)


def _check_plane_schema_or_empty(D):
    try:
        return DC.plane_schema_problems(D)
    except SC.BadInput:
        return []


def cmd_build(args):
    out_dir = pathlib.Path(args.out)
    held = [n for n in (DC.OUT_D, DC.OUT_X, DC.OUT_MD) if (out_dir / n).exists()]
    if held:
        print(f"refused: {out_dir} already holds {', '.join(held)}. Use a fresh folder.", file=sys.stderr)
        return 3
    spec, flows = DC.load(args.spec), DC.load(args.flows)
    errs = validate_spec(spec)
    if errs:
        print("spec errors:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 3
    D, X, _ = make_artifacts(spec, flows)
    problems = _check_plane_schema_or_empty(D)
    if problems:
        print("the plane would break the pinned schema, nothing was written:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 3
    summary = DC.run_checks((D, X, flows), None)
    if summary.verdict == "BLOCKED":
        print("BLOCKED before writing. Nothing was written.")
        return DC.finish(summary, args.report)
    return _write_build_outputs((D, X, spec), flows, args)


def cmd_check(args):
    D, X, F = DC.load(args.decomposition), DC.load(args.functions), DC.load(args.flows)
    return DC.finish(DC.run_checks((D, X, F), args.decomposition), args.report)


def draw_rows(D, X):
    """The clusters, functions and direct flows of the copy, as the drawing needs them."""
    try:
        clusters = [(c["cluster_id"], c["name"]) for c in D["level_1_clusters"]]
        functions = [(f["id"], f["name"], f["group"]) for f in X["functions"]]
        direct = [(d["flow"], d["from"], d["to"]) for d in X.get("direct_flows", [])]
    except (KeyError, TypeError) as e:
        raise SC.BadInput(f"the copy has a shape the drawing cannot read: {type(e).__name__} {e}")
    known, ids = {c for c, _ in clusters}, {i for i, _, _ in functions}
    for fid, _, group in functions:
        if group not in known:
            raise SC.BadInput(f"function {fid} is in group {group}, which is not a level 1 cluster of the plane file")
    for flow, a, b in direct:
        for end in (a, b):
            if end not in ids:
                raise SC.BadInput(f"direct flow {flow} names {end}, which is not a function")
    return clusters, functions, direct


def draw_dsl(D, X):
    """OpenFlow DSL: one frame per level 1 cluster, one node per function inside its frame, one connector per direct flow."""
    clusters, functions, direct = draw_rows(D, X)
    oid = lambda x: str(x).replace(".", "-").lower()
    q = lambda s: '"' + str(s).replace('"', "'").replace("\n", " ") + '"'
    out = ["%% ofk 1", "flowchart right", f"title: {X.get('system_name') or 'System'} decomposition", "icons: off", ""]
    for cid, name in clusters:
        out.append(f"group {oid(cid)} = {q(cid + ' ' + name)} [outline] {{")
        out += [f"  {oid(fid)} = {q(fid + ' ' + fname)} [rect]" for fid, fname, group in functions if group == cid]
        out.append("}")
    out += [f"{oid(a)} -> {oid(b)} : {q(flow)}" for flow, a, b in direct]
    return "\n".join(out) + "\n"


def contract_draw(args):
    D, X = SC.one_doc(args.docs, DC.PLANE_FILE), SC.one_doc(args.docs, DC.FUNCS_FILE)
    if not (isinstance(D, dict) and isinstance(X, dict)):
        raise SC.BadInput("the decomposition plane file and the functions file must be JSON objects")
    return SC.scene_from_ofk([("Decomposition", draw_dsl(D, X))], f"{X.get('system_name') or 'System'} decomposition")
