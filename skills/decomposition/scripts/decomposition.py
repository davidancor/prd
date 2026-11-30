#!/usr/bin/env python3
"""Decomposition builder and checker. Python 3 standard library, plus jsonschema for S1. Run with `python3`, without `-I`.

  decomposition.py build --spec S.json --flows F.json --out DIR [--schema-root PATH] [--report PATH]
  decomposition.py check --decomposition D.json --functions X.json --flows F.json [--schema-root PATH] [--report PATH]

`build` writes DIR/decomposition-plane-v1.json, DIR/decomposition-functions-v1.json and DIR/decomposition-plane.md,
then runs every check. It refuses a DIR that already holds any of them. When P1 to P4 fail it writes nothing.
S1 reads the pinned schema copy. `--schema-root` is accepted and ignored.
Exit code: 0 PASS, 1 ISSUES, 2 BLOCKED (P1 to P4 fail), 3 refused or bad spec.
The spec format is in ../references/spec-format.md and the checks are in ../references/checks.md.
"""
import argparse
import collections
import datetime
import json
import math
import pathlib
import re
import sys
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
SCHEMA_ID = "module-3.decomposition-plane.v1"
FUNCS_ID = "prd.decomposition-functions.v1"
OUT_D, OUT_X, OUT_MD = "decomposition-plane-v1.json", "decomposition-functions-v1.json", "decomposition-plane.md"
PLANES13 = ["delivered_function_emergence", "form_structure", "design_latitude", "changeability_evolution",
            "integration_transparency", "suppliers", "openness", "legacy_components", "clockspeed_technology",
            "marketing_sales", "operations_interoperability", "timing_of_investment", "organization_conway"]
COMPUTED_ROWS = ("suppliers", "operations_interoperability")
CHECK_IDS = [f"P{i}" for i in range(1, 15)] + ["S1"]
BLOCKING = ("P1", "P2", "P3", "P4")
REQUIRED_SPEC_KEYS = ["system_name", "produced_by", "date", "cut_approved", "plane", "plane_rationale", "path_order",
                      "groups", "functions", "plane_alignment", "performer_kinds", "people"]
D_KEYS = ["_schema", "_phase_status", "decomposition_plane", "plane_alignment_score", "plane_rationale",
          "complexity_measures", "complexity_derivations", "essential_complexity", "delta_above_essential",
          "gratuitous_complexity_flag", "level_1_clusters"]
X_KEYS = ["_schema", "plane", "cut_approved", "path_order", "groups", "functions", "plane_alignment"]
GROUP_ID, FUNC_ID = re.compile(r"^C\d+$"), re.compile(r"^C\d+\.\d+$")
FLOW_ID = re.compile(r"^DE\.\d{2,}$")


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def load(path):
    return json.loads(pathlib.Path(path).read_text())


def uniq(seq):
    seen, out = set(), []
    for s in seq:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def flow_info(e):
    n = e.get("notes")
    if isinstance(n, str):
        try:
            n = json.loads(n)
        except ValueError:
            return None
    return n if isinstance(n, dict) else None


def evidence(n, nflows, pairs):
    return (f"{n} functions, {nflows} flows, {pairs} of {n * (n - 1) // 2} function pairs share a record or a direct flow. "
            f"Flow ids per function are in {OUT_X}.")


def ratio(a, b):
    return a / b if b else 0.0


# ---------------------------------------------------------------- analysis, shared by build and check

def analyze(entries, X):
    """Everything computed from the flow file and the cut. Build and check both call this."""
    fns = X.get("functions", [])
    grp = {f["id"]: f.get("group") or f["id"].split(".")[0] for f in fns}
    owner = {}
    for f in fns:
        for fl in f.get("flows", []):
            owner.setdefault(fl, f["id"])
    meta = {e["id"]: (flow_info(e) or {}) for e in entries}
    W, R = collections.defaultdict(set), collections.defaultdict(set)
    for fid, mt in meta.items():
        o = owner.get(fid)
        if o is None:
            continue
        for t in mt.get("writes", []):
            W[t].add(o)
        for t in mt.get("reads", []):
            R[t].add(o)
    conn = collections.defaultdict(set)
    for t in set(W) | set(R):
        for a in W[t]:
            for b in R[t]:
                if a != b:
                    conn[(a, b)].add(t)
    for d in X.get("direct_flows", []):
        if d.get("from") in grp and d.get("to") in grp:
            conn[(d["from"], d["to"])].add(d["flow"])
    iface = {(grp[a], grp[b], l) for (a, b), ls in conn.items() if grp[a] != grp[b] for l in ls}
    path = X.get("path_order", [])
    lb = X.get("loop_back")
    loop = (lb["from"], lb["to"]) if lb else None

    def follows(a, b):
        return a in path and b in path and (path.index(b) > path.index(a) or (a, b) == loop)

    on_path = [i for i in iface if i[0] in path and i[1] in path]
    clusters = {}
    for g in X.get("groups", []):
        gid = g["id"]
        mine = [f for f in fns if grp[f["id"]] == gid]
        n = len(mine)
        pairs = {frozenset((a, b)) for (a, b) in conn if grp[a] == gid and grp[b] == gid}
        ext = sum(1 for a, b, _ in iface if gid in (a, b))
        clusters[gid] = {"n": n, "flows": sum(len(f.get("flows", [])) for f in mine), "pairs": len(pairs), "ext": ext,
                         "internal": round(ratio(len(pairs), n * (n - 1) / 2), 3),
                         "external": round(ratio(ext, len(iface)), 3)}
    prefix = (X.get("flow_rules") or {}).get("external_prefix", "EXT")
    ext_groups = collections.defaultdict(set)
    for e in entries:
        o = owner.get(e["id"])
        if o is None:
            continue
        for end in (e.get("source"), e.get("sink")):
            if isinstance(end, str) and end.startswith(prefix):
                ext_groups[end].add(grp[o])
    return {"grp": grp, "owner": owner, "meta": meta, "conn": conn, "iface": iface, "follows": follows,
            "on_path": on_path, "clusters": clusters, "ext_groups": ext_groups,
            "N1": len(fns), "N3": len(iface),
            "N4": len({m.get("flow_class") for m in meta.values() if m.get("flow_class")}),
            "edge_path": ratio(sum(follows(a, b) for a, b, _ in on_path), len(on_path)),
            "edge_all": ratio(sum(follows(a, b) for a, b, _ in iface), len(iface))}


# ---------------------------------------------------------------- checks

def PASS(detail=""):
    return {"status": "PASS", "items": [], "detail": detail}


def FAIL(items, note=""):
    return {"status": "FAIL", "items": items, "note": note}


def GAP(reason):
    return {"status": "GAP", "items": [], "reason": reason}


def verdict_of(items, note="", ids=None):
    """ids are the record IDs the failing items name, for the contract form. The older output never prints them."""
    if not items:
        return PASS()
    res = FAIL(uniq(items), note)
    if ids is not None:
        res["ids"] = uniq(str(i) for i in ids)
    return res


class Ctx:
    def __init__(self, D, X, F):
        self.D, self.X = D, X
        self.entries = [e for e in F.get("entries", []) if isinstance(e, dict) and isinstance(e.get("id"), str)] if isinstance(F, dict) else []
        self.flow_ids = [e["id"] for e in self.entries]
        self.meta = {e["id"]: flow_info(e) for e in self.entries}
        self.fns = X.get("functions", [])
        self.fn = {f.get("id"): f for f in self.fns}
        self.clusters = D.get("level_1_clusters", [])
        self.owners = collections.defaultdict(list)
        for f in self.fns:
            for fl in f.get("flows", []):
                self.owners[fl].append(f.get("id"))
        self.blocked = False
        self._a = None

    @property
    def a(self):
        if self._a is None:
            self._a = analyze(self.entries, self.X)
        return self._a

    def ucs(self, f):
        return {str(u) for u in f.get("use_cases", [])}


def p1(m):
    if not m.entries:
        return FAIL(["the flow file has no entries list"])
    items = [f"{fid} appears {c} times" for fid, c in collections.Counter(m.flow_ids).items() if c > 1]
    for e in m.entries:
        fid, info = e["id"], m.meta[e["id"]]
        if not FLOW_ID.match(fid):
            items.append(f"{fid} is not DE.NN")
        items += [f"{fid} has no {k}" for k in ("source", "sink") if not e.get(k)]
        if info is None:
            items.append(f"{fid} notes is not a JSON object")
            continue
        items += [f"{fid} notes lacks {k}" for k in ("use_cases", "reads", "writes") if not isinstance(info.get(k), list)]
        if not info.get("flow_class"):
            items.append(f"{fid} notes lacks flow_class")
    return verdict_of(items, "each flow needs source, sink and a notes JSON with use_cases, reads, writes, flow_class")


def p2(m):
    items = []
    for fid in m.flow_ids:
        o = m.owners.get(fid, [])
        if not o:
            items.append(f"{fid} is assigned to no function")
        elif len(o) > 1:
            items.append(f"{fid} is assigned {len(o)} times: {', '.join(o)}")
    return verdict_of(items)


def p3(m):
    known, items = set(m.flow_ids), []
    for f in m.fns:
        items += [f"{f.get('id')} names unknown flow {fl}" for fl in f.get("flows", []) if fl not in known]
    for d in m.X.get("direct_flows", []):
        fl, a, b = d.get("flow"), d.get("from"), d.get("to")
        if fl not in known:
            items.append(f"direct flow {fl} is not in the flow file")
        for end in (a, b):
            if end not in m.fn:
                items.append(f"direct flow {fl} names unknown function {end}")
        if a == b:
            items.append(f"direct flow {fl} starts and ends at {a}")
        if a in m.fn and b in m.fn and not set(m.owners.get(fl, [])) & {a, b}:
            items.append(f"direct flow {fl} is owned by {', '.join(m.owners.get(fl, [])) or 'no function'}, not by {a} or {b}")
    return verdict_of(items)


def p4(m):
    D, X = m.D, m.X
    items = [f"decomposition file lacks {k}" for k in D_KEYS if k not in D]
    items += [f"functions file lacks {k}" for k in X_KEYS if k not in X]
    if items:
        return FAIL(items)
    if D["_schema"] != SCHEMA_ID:
        items.append(f"decomposition _schema is {D['_schema']}")
    if X["_schema"] != FUNCS_ID:
        items.append(f"functions _schema is {X['_schema']}")
    if D["decomposition_plane"] != X["plane"]:
        items.append(f"plane is {D['decomposition_plane']} in one file and {X['plane']} in the other")
    gids = [g["id"] for g in X["groups"]]
    cids = [c["cluster_id"] for c in m.clusters]
    items += [f"group id {i} appears twice" for i, n in collections.Counter(gids).items() if n > 1]
    if gids != cids:
        items.append(f"groups {gids} differ from clusters {cids}")
    for g in X["groups"]:
        c = next((c for c in m.clusters if c["cluster_id"] == g["id"]), None)
        if c and c["name"] != g["name"]:
            items.append(f"group {g['id']} is named '{g['name']}' and '{c['name']}'")
        if not GROUP_ID.match(g["id"]):
            items.append(f"group id {g['id']} is not C<n>")
    fids = [f.get("id") for f in m.fns]
    items += [f"function id {i} appears twice" for i, n in collections.Counter(fids).items() if n > 1]
    for f in m.fns:
        if not FUNC_ID.match(str(f.get("id"))):
            items.append(f"function id {f.get('id')} is not C<n>.<m>")
        elif f.get("group") != f["id"].split(".")[0]:
            items.append(f"function {f['id']} says group {f.get('group')}")
        elif f["group"] not in gids:
            items.append(f"function {f['id']} is in unknown group {f['group']}")
    for c in m.clusters:
        want = [f"{f['id']} {f['name']}" for f in m.fns if f.get("group") == c["cluster_id"]]
        if c["entities"] != want:
            diff = [e for e in c["entities"] if e not in want] + [e for e in want if e not in c["entities"]]
            items.append(f"cluster {c['cluster_id']} entities differ from the function rows: {'; '.join(diff[:3])}")
    return verdict_of(items)


def p5(m):
    if m.blocked:
        return GAP("P1 to P4 failed")
    if not any(i.get("use_cases") for i in m.meta.values()):
        return GAP("the flow file lists no use cases")
    direct = {d["flow"]: (d["from"], d["to"]) for d in m.X.get("direct_flows", [])}
    items, ids = [], []
    for f in m.fns:
        if f.get("use_case_reason"):
            continue
        want = m.ucs(f)
        for fl in f.get("flows", []):
            have = {str(u) for u in m.meta[fl].get("use_cases", [])}
            if want & have:
                continue
            note = ""
            if fl in direct:
                other = direct[fl][0] if direct[fl][1] == f["id"] else direct[fl][1]
                shared = sorted(m.ucs(m.fn[other]) & have, key=natkey)
                if shared:
                    note = f" [direct flow, other end {other} lists {', '.join(shared)}]"
            items.append(f"{fl} in {f['id']}: flow serves {', '.join(sorted(have, key=natkey)) or 'none'}, function lists {', '.join(sorted(want, key=natkey)) or 'none'}{note}")
            ids.append(f["id"])
    return verdict_of(items, "rule: a flow and its function share at least one use case, or the function sets use_case_reason", ids)


def p6(m):
    items, ids = [], []
    for c in m.clusters:
        n = len(c["entities"])
        if n > 9:
            items.append(f"{c['cluster_id']} {c['name']} has {n} functions, the limit is 9")
            ids.append(c["cluster_id"])
        if bool(c.get("needs_subdivision")) != (n > 9):
            items.append(f"{c['cluster_id']} needs_subdivision is {c.get('needs_subdivision')} with {n} functions")
            ids.append(c["cluster_id"])
        if bool(c.get("consider_merging_level")) != (n < 5):
            items.append(f"{c['cluster_id']} consider_merging_level is {c.get('consider_merging_level')} with {n} functions")
            ids.append(c["cluster_id"])
    return verdict_of(items, ids=ids)


def p7(m):
    items, ids = [], []
    for c in m.clusters:
        mine = [f for f in m.fns if f.get("group") == c["cluster_id"]]
        if not c.get("level_2_detail_populated"):
            items.append(f"{c['cluster_id']} level_2_detail_populated is false")
            ids.append(c["cluster_id"])
        elif not mine:
            items.append(f"{c['cluster_id']} says level 2 is populated and has no function rows")
            ids.append(c["cluster_id"])
        if not str(c.get("level_2_relationship_evidence", "")).strip():
            items.append(f"{c['cluster_id']} has no level 2 relationship evidence")
            ids.append(c["cluster_id"])
    items += [f"{f.get('id')} owns no flow" for f in m.fns if not f.get("flows")]
    ids += [f.get("id") for f in m.fns if not f.get("flows")]
    for g in m.X.get("groups", []):
        if not any(f.get("group") == g["id"] for f in m.fns):
            items.append(f"{g['id']} has no function")
            ids.append(g["id"])
    return verdict_of(items, ids=ids)


def p8(m):
    items, ids = [], []
    for f in m.fns:
        if f.get("one_job_reason"):
            continue
        why = []
        if " or " in f"{f.get('name', '')}".lower():
            why.append("name has ' or '")
        if len(f.get("performers", [])) >= 2:
            why.append(f"{len(f['performers'])} performers: {', '.join(f['performers'])}")
        if why:
            items.append(f"{f['id']} {f.get('name')}: {'; '.join(why)}")
            ids.append(f["id"])
    return verdict_of(items, "rule: one verb and one object, one performer. Split the function or set one_job_reason", ids)


def p9(m):
    if m.blocked:
        return GAP("P1 to P4 failed, so the numbers are not recomputed")
    a, D = m.a, m.D
    cm, items = D["complexity_measures"], []
    for k in ("N1", "N3", "N4"):
        if cm.get(k) != a[k]:
            items.append(f"{k} is {cm.get(k)}, recomputed {a[k]}")
    n2 = cm.get("N2", 0)
    c = a["N1"] + n2 + a["N3"] + a["N4"]
    cbd = round((a["N1"] * n2 * a["N3"]) ** (1 / 3), 2)
    if cm.get("C_sum") != c:
        items.append(f"C_sum is {cm.get('C_sum')}, recomputed {c}")
    if cm.get("C_boothroyd_dewhurst") != cbd:
        items.append(f"C_boothroyd_dewhurst is {cm.get('C_boothroyd_dewhurst')}, recomputed {cbd}")
    ess = D["essential_complexity"]
    if D["delta_above_essential"] != c - ess:
        items.append(f"delta_above_essential is {D['delta_above_essential']}, recomputed {c - ess}")
    if D["gratuitous_complexity_flag"] != (c - ess > 0):
        items.append(f"gratuitous_complexity_flag is {D['gratuitous_complexity_flag']} with delta {c - ess}")
    der = D.get("complexity_derivations", {})
    for name, keys in (("sum", ("N1", "N2", "N3", "N4")), ("boothroyd_dewhurst", ("N1", "N2", "N3"))):
        got = der.get(name, {}).get("inputs") if name in der else None
        if got is not None and got != {k: cm.get(k) for k in keys}:
            items.append(f"derivation {name} inputs differ from complexity_measures")
    for cl in m.clusters:
        r = a["clusters"].get(cl["cluster_id"])
        if r is None:
            continue
        for key, got, want in (("internal_coupling_score", cl.get("internal_coupling_score"), r["internal"]),
                               ("external_coupling_score", cl.get("external_coupling_score"), r["external"]),
                               ("level_2_relationship_evidence", cl.get("level_2_relationship_evidence"),
                                evidence(r["n"], r["flows"], r["pairs"]))):
            if got != want:
                items.append(f"{cl['cluster_id']} {key} is {got}, recomputed {want}")
    return verdict_of(items)


def p10(m):
    D, X, items = m.D, m.X, []
    if X["plane"] not in PLANES13:
        items.append(f"plane {X['plane']} is not one of the 13")
    if len(str(D["plane_rationale"]).split()) < 20:
        items.append("plane_rationale is under 20 words")
    path, gids = X["path_order"], [g["id"] for g in X["groups"]]
    items += [f"path group {g} is not a group" for g in path if g not in gids]
    if len(set(path)) != len(path):
        items.append("path_order repeats a group")
    lb = X.get("loop_back")
    if lb:
        items += [f"loop_back {k} {lb.get(k)} is not on the path" for k in ("from", "to") if lb.get(k) not in path]
    return verdict_of(items)


def p11(m):
    X, items = m.X, []
    rows = X["plane_alignment"]
    got = [r.get("plane") for r in rows]
    want = [p for p in PLANES13 if p != X["plane"]]
    items += [f"row for {p} is missing" for p in want if p not in got]
    items += [f"row for {p} is not one of the other 12" for p in got if p not in want]
    items += [f"row for {p} appears twice" for p, n in collections.Counter(got).items() if n > 1]
    for r in rows:
        if not isinstance(r.get("aligned"), bool):
            items.append(f"{r.get('plane')} aligned is not true or false")
        if r.get("basis") not in ("judgment", "computed"):
            items.append(f"{r.get('plane')} basis is {r.get('basis')}")
        if not str(r.get("reason", "")).strip():
            items.append(f"{r.get('plane')} has no reason")
    if not items:
        score = round(sum(1 for r in rows if r["aligned"]) / len(rows), 2)
        if m.D["plane_alignment_score"] != score:
            items.append(f"plane_alignment_score is {m.D['plane_alignment_score']}, the rows give {score}")
    return verdict_of(items)


def p12(m):
    s = m.D["plane_alignment_score"]
    return PASS(f"{s}") if s >= 0.5 else FAIL([f"plane_alignment_score {s} is under 0.5"],
                                                "too few of the other planes line up with the chosen one")


def p13(m):
    X = m.X
    if X["cut_approved"] is not True:
        return FAIL(["the user has not approved the cut in words"])
    if not str(X.get("cut_approval_quote") or "").strip():
        return FAIL(["cut_approved is true and cut_approval_quote is empty"])
    return PASS()


def p14(m):
    D, X = m.D, m.X
    ok = D["plane_alignment_score"] >= 0.5 and X["cut_approved"] is True and bool(str(X.get("cut_approval_quote") or "").strip())
    st = D["_phase_status"]
    if ok and st != "complete":
        return FAIL([f"alignment is at least 0.5 and the cut is approved, status is {st}, not complete"])
    if not ok and st == "complete":
        return FAIL(["status is complete and alignment is under 0.5 or the cut is not approved"])
    return PASS(st)


def s1(d_path):
    """S1: the plane file against the pinned schema copy, in the view of DEC.S1. Without jsonschema it is a GAP."""
    try:
        jsonschema = load_jsonschema()
        schema = SC.zod_view(json.loads(SCHEMA_FILE.read_text()))
    except (SC.BadInput, OSError, ValueError) as e:
        return GAP(str(e))
    errors = schema_errors(jsonschema, schema, load(d_path))
    if not errors:
        return PASS(f"matches {SCHEMA_FILE.name}")
    return FAIL([("/" + "/".join(str(w) for w in e.absolute_path) if e.absolute_path else "(root)") + ": " + e.message[:300]
                 for e in errors])


def run_rules(D, X, F, d_path):
    """Every check of the older commands. Returns the results by check ID and the context."""
    m = Ctx(D, X, F)
    res = {}
    for cid, fn in [("P1", p1), ("P2", p2), ("P3", p3), ("P4", p4)]:
        res[cid] = guarded(fn, m)
    m.blocked = any(res[k]["status"] == "FAIL" for k in BLOCKING)
    keys_ok = all(k in D for k in D_KEYS) and all(k in X for k in X_KEYS)
    for cid, fn in [("P5", p5), ("P6", p6), ("P7", p7), ("P8", p8), ("P9", p9), ("P10", p10), ("P11", p11),
                    ("P12", p12), ("P13", p13), ("P14", p14)]:
        res[cid] = guarded(fn, m) if keys_ok else GAP("required keys are missing, see P4")
    res["S1"] = s1(d_path) if d_path else GAP("not written yet")
    return res, m


def run_checks(D, X, F, d_path):
    res, m = run_rules(D, X, F, d_path)
    verdict = "BLOCKED" if m.blocked else ("PASS" if all(r["status"] == "PASS" for r in res.values()) else "ISSUES")
    counts = {"groups": len(X.get("groups", [])), "functions": len(m.fns), "flows": len(m.flow_ids),
              "assigned": sum(1 for f in m.flow_ids if m.owners.get(f)),
              "interfaces": None if m.blocked else m.a["N3"]}
    return res, counts, verdict, m


def guarded(fn, m):
    try:
        return fn(m)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        return FAIL([f"malformed input: {type(e).__name__} {e}"])


# ---------------------------------------------------------------- report

EXIT = {"PASS": 0, "ISSUES": 1, "BLOCKED": 2}


def report_lines(res, counts, verdict, limit=20):
    out = []
    for cid in CHECK_IDS:
        r = res[cid]
        if r["status"] == "PASS":
            out.append(f"{cid} PASS" + (f" {r['detail']}" if r.get("detail") else ""))
        elif r["status"] == "GAP":
            out.append(f"{cid} GAP {r['reason']}")
        else:
            it = r["items"]
            more = f" (+{len(it) - limit} more)" if len(it) > limit else ""
            note = f" [{r['note']}]" if r.get("note") else ""
            out.append(f"{cid} FAIL {len(it)}: " + "; ".join(it[:limit]) + more + note)
    c = counts
    out.append(f"COUNTS groups {c['groups']}, functions {c['functions']}, flows {c['flows']} ({c['assigned']} assigned), "
               f"interfaces {c['interfaces'] if c['interfaces'] is not None else 'not computed'}")
    out.append(f"VERDICT {verdict}")
    return out


def report_json(res, counts, verdict):
    checks = {}
    for cid in CHECK_IDS:
        r = res[cid]
        checks[cid] = {"status": r["status"], "count": len(r["items"]), "items": r["items"]}
        for k in ("reason", "detail", "note"):
            if r.get(k):
                checks[cid][k] = r[k]
    return {"checks": checks, "counts": counts, "verdict": verdict}


def finish(res, counts, verdict, report_path):
    print("\n".join(report_lines(res, counts, verdict)))
    if report_path:
        pathlib.Path(report_path).write_text(json.dumps(report_json(res, counts, verdict), indent=2) + "\n")
    return EXIT[verdict]


# ---------------------------------------------------------------- build

def validate_spec(spec):
    errs = [f"spec key missing: {k}" for k in REQUIRED_SPEC_KEYS if k not in spec]
    if errs:
        return errs
    if spec["plane"] not in PLANES13:
        errs.append(f"plane {spec['plane']} is not one of the 13")
    if not isinstance(spec["cut_approved"], bool):
        errs.append("cut_approved must be true or false")
    elif spec["cut_approved"] and not str(spec.get("cut_approval_quote") or "").strip():
        errs.append("cut_approved is true and cut_approval_quote is empty")
    gids = [g.get("id") for g in spec["groups"]]
    errs += [f"group id {g} is not C<n>" for g in gids if not GROUP_ID.match(str(g))]
    errs += [f"duplicate id {i}" for i, n in collections.Counter(gids + [f.get("id") for f in spec["functions"]]).items() if n > 1]
    for f in spec["functions"]:
        fid = f.get("id")
        if not FUNC_ID.match(str(fid)):
            errs.append(f"function id {fid} is not C<n>.<m>")
        elif fid.split(".")[0] not in gids:
            errs.append(f"function {fid} is in an unknown group")
        for k in ("name", "use_cases", "flows"):
            if not f.get(k):
                errs.append(f"function {fid} has no {k}")
        for k in ("use_cases", "flows"):
            if not all(isinstance(x, str) for x in f.get(k, [])):
                errs.append(f"function {fid} {k} must be a list of strings")
    path = spec["path_order"]
    errs += [f"path_order names {g}, which is not a group" for g in path if g not in gids]
    lb = spec.get("loop_back")
    if lb and (lb.get("from") not in path or lb.get("to") not in path):
        errs.append("loop_back from and to must be on path_order")
    other = [p for p in PLANES13 if p != spec["plane"]]
    rows = spec["plane_alignment"]
    errs += [f"plane_alignment row {p} is not one of the other 12 planes" for p in rows if p not in other]
    errs += [f"plane_alignment row missing: {p}" for p in other if p not in rows and p not in COMPUTED_ROWS]
    for p, r in rows.items():
        if not isinstance(r.get("aligned"), bool) or not str(r.get("reason", "")).strip():
            errs.append(f"plane_alignment row {p} needs aligned true or false and a reason")
    ess = spec.get("essential_complexity")
    if ess is not None and (not isinstance(ess, int) or ess < 0):
        errs.append("essential_complexity must be null or a whole number")
    return errs


def plane_rows(spec, a, flows):
    """The 12 rows. The two computed rows come from the flow file unless the spec gives a judgment for them."""
    people = set(spec["people"])
    names = flows.get("externals", {})
    rows = []
    for p in PLANES13:
        if p == spec["plane"]:
            continue
        if p in spec["plane_alignment"]:
            r = spec["plane_alignment"][p]
            rows.append({"plane": p, "aligned": r["aligned"], "basis": "judgment", "reason": r["reason"]})
        elif p == "suppliers":
            vendors = {k: v for k, v in a["ext_groups"].items() if k not in people}
            one = sum(len(v) == 1 for v in vendors.values())
            rows.append({"plane": p, "aligned": bool(vendors) and one / len(vendors) >= 0.5, "basis": "computed",
                         "reason": f"{one} of {len(vendors)} outside systems touch one group only."})
        else:
            touched = {k: sorted(a["ext_groups"][k], key=natkey) for k in sorted(people, key=natkey) if k in a["ext_groups"]}
            spread = [k for k, v in touched.items() if len(v) > 1]
            said = " ".join(f"The {names.get(k, k)} touches {', '.join(v)}." for k, v in touched.items())
            rows.append({"plane": p, "aligned": not spread, "basis": "computed",
                         "reason": ("Each person touches one group. " if not spread else "The touch points of the people are spread. ") + said})
    return rows


def make_artifacts(spec, flows):
    entries = flows.get("entries", [])
    groups = [{"id": g["id"], "name": g["name"]} for g in spec["groups"]]
    functions = []
    for f in spec["functions"]:
        row = {"id": f["id"], "name": f["name"], "group": f["id"].split(".")[0],
               "use_cases": list(f["use_cases"]), "flows": list(f["flows"])}
        for k in ("performers", "one_job_reason", "use_case_reason"):
            if f.get(k):
                row[k] = f[k]
        functions.append(row)
    lb = spec.get("loop_back")
    X = {"_schema": FUNCS_ID, "system_name": spec["system_name"], "produced_by": spec["produced_by"], "date": spec["date"],
         "upstream": spec.get("upstream", {}), "flow_rules": spec.get("flow_rules", {}), "plane": spec["plane"],
         "cut_approved": spec["cut_approved"], "cut_approval_quote": spec.get("cut_approval_quote") if spec["cut_approved"] else None,
         "path_order": list(spec["path_order"]), "loop_back": {"from": lb["from"], "to": lb["to"]} if lb else None,
         "groups": groups, "functions": functions,
         "direct_flows": [{"flow": d["flow"], "from": d["from"], "to": d["to"]} for d in spec.get("direct_flows", [])],
         "plane_alignment": []}
    a = analyze(entries, X)
    rows = plane_rows(spec, a, flows)
    X["plane_alignment"] = rows
    score = round(sum(1 for r in rows if r["aligned"]) / len(rows), 2)
    n1, n2, n3, n4 = a["N1"], len(spec["performer_kinds"]), a["N3"], a["N4"]
    c, cbd = n1 + n2 + n3 + n4, round((n1 * n2 * n3) ** (1 / 3), 2)
    ess = spec.get("essential_complexity")
    ess = c if ess is None else ess
    clusters = []
    for g in groups:
        r = a["clusters"][g["id"]]
        n = r["n"]
        clusters.append({"cluster_id": g["id"], "name": g["name"],
                         "entities": [f"{f['id']} {f['name']}" for f in functions if f["group"] == g["id"]],
                         "internal_coupling_score": r["internal"], "external_coupling_score": r["external"],
                         "level_2_detail_populated": n > 0, "level_2_relationship_evidence": evidence(n, r["flows"], r["pairs"]),
                         "needs_subdivision": n > 9, "consider_merging_level": n < 5})
    complete = score >= 0.5 and spec["cut_approved"]
    D = {"_schema": SCHEMA_ID, "_phase_status": "complete" if complete else "in_progress",
         "decomposition_plane": spec["plane"], "plane_alignment_score": score, "plane_rationale": spec["plane_rationale"],
         "complexity_measures": {"N1": n1, "N2": n2, "N3": n3, "N4": n4, "C_sum": c, "C_boothroyd_dewhurst": cbd,
                                 "complexity_source": "sum"},
         "complexity_derivations": {
             "sum": {"formula": "C = N1 + N2 + N3 + N4", "inputs": {"N1": n1, "N2": n2, "N3": n3, "N4": n4},
                     "kb_source": "inline", "kb_section": "sum of N1 to N4"},
             "boothroyd_dewhurst": {"formula": "C = (N1 * N2 * N3)^(1/3)", "inputs": {"N1": n1, "N2": n2, "N3": n3},
                                    "kb_source": "inline", "kb_section": "Boothroyd-Dewhurst cube root"}},
         "essential_complexity": ess, "delta_above_essential": c - ess, "gratuitous_complexity_flag": c - ess > 0,
         "level_1_clusters": clusters}
    if spec.get("target_organization"):
        row = next((r for r in rows if r["plane"] == "organization_conway"), None)
        aligned = True if row is None else row["aligned"]
        D["conway_law_alignment"] = {"target_organizational_structure": spec["target_organization"], "aligned": aligned,
                                     "misalignment_notes": None if aligned else row["reason"]}
    D["method_refs"] = []
    return D, X, a


def cut_status_line(X):
    if X["cut_approved"] and str(X.get("cut_approval_quote") or "").strip():
        return f"Cut approved: yes. The user said: \"{X['cut_approval_quote']}\""
    return "Cut approved: no. The user has not approved the cut in words. The status stays in progress."


def fmt_ids(ids):
    return ", ".join(sorted(ids, key=natkey))


def write_page(spec, D, X, a, res, counts, verdict, flows, flows_name, out_dir, built):
    L = []
    A = L.append
    groups, fns = X["groups"], X["functions"]
    path, lb = X["path_order"], X["loop_back"]
    cm = D["complexity_measures"]
    gname = {g["id"]: g["name"] for g in groups}
    A(f"# Decomposition plane for {X['system_name']}\n")
    A(f"Date: {X['date']}. Status: {D['_phase_status'].replace('_', ' ')}. Built {built} by `scripts/decomposition.py build` "
      f"from `{flows_name}` ({counts['flows']} flows). Data files: `{OUT_D}` and `{OUT_X}`.\n")
    A(cut_status_line(X) + "\n")
    A("## The cut\n")
    A(f"Plane: `{X['plane']}`, number {PLANES13.index(X['plane']) + 1} of the 13.\n")
    A(D["plane_rationale"] + "\n")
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
        touched = sorted({b if a_ == g["id"] else a_ for a_, b, _ in a["iface"] if g["id"] in (a_, b) and (b if a_ == g["id"] else a_) in path}, key=natkey)
        mm += [f"  {g['id']} -.-> {t}" for t in touched]
    A("```mermaid\n" + "\n".join(mm) + "\n```\n")
    mat = collections.Counter((x, y) for x, y, _ in a["iface"])
    zero = [f"{x} to {y}" for x, y in zip(path, path[1:]) if mat.get((x, y), 0) == 0]
    A("Solid arrows show the order of the path. Dashed arrows show a group off the path that shares a record or flow with a path group. "
      + (f"Steps with no interface in the flow file: {', '.join(zero)}.\n" if zero else "Every step has at least one interface to the next step.\n"))
    A("## Level 1 groups\n")
    A("| Group | Functions | Flows | Function pairs linked inside | Internal coupling | Interfaces to other groups | External coupling |")
    A("|---|---|---|---|---|---|---|")
    for g in groups:
        r = a["clusters"][g["id"]]
        A(f"| {g['id']} {g['name']} | {r['n']} | {r['flows']} | {r['pairs']} of {r['n'] * (r['n'] - 1) // 2} | {r['internal']} | {r['ext']} | {r['external']} |")
    A("")
    A("Internal coupling is linked function pairs over possible pairs. External coupling is the group's share of all interfaces between groups. Both definitions follow the decomposition rubric.\n")
    A("## Level 2 functions\n")
    for g in groups:
        A(f"### {g['id']} {g['name']}\n")
        A("| Function | Use cases | Flows |")
        A("|---|---|---|")
        for f in fns:
            if f["group"] == g["id"]:
                A(f"| {f['id']} {f['name']} | {', '.join(f['use_cases'])} | {fmt_ids(f['flows'])} |")
        A("")
    A("## Checks\n")
    A("| Check | Result | Items |")
    A("|---|---|---|")
    for cid in CHECK_IDS:
        r = res[cid]
        detail = r.get("detail") or r.get("reason") or ""
        if r["status"] == "FAIL":
            detail = f"{len(r['items'])}"
        A(f"| {cid} | {r['status']} | {detail} |")
    A(f"\nVerdict: {verdict}. Rules for each check are in `references/checks.md`.\n")
    A("## Plane alignment, two definitions\n")
    A("| Definition | Score | Needed | Result |")
    A("|---|---|---|---|")
    s = D["plane_alignment_score"]
    A(f"| Schema method: share of the other 12 planes that line up | {s} | 0.5 | {'at least' if s >= 0.5 else 'below'} |")
    A(f"| Method page: share of group interfaces that follow the path, path groups only ({len(a['on_path'])} interfaces) | {a['edge_path']:.2f} | 0.5 | {'at least' if a['edge_path'] >= 0.5 else 'below'} |")
    A(f"| Method page: share of all {len(a['iface'])} interfaces that follow the path | {a['edge_all']:.2f} | 0.5 | {'at least' if a['edge_all'] >= 0.5 else 'below'} |")
    A("")
    A("The two definitions differ. One definition counts planes while the other counts interfaces. The file stores the plane count to match the schema.\n")
    A("### Interfaces between groups\n")
    A(f"{len(a['iface'])} interfaces. One interface is one record or direct flow that one group writes and another reads. An interface follows the path when it runs to a later step, or along the loop back.\n")
    A("| From \\ To | " + " | ".join(g["id"] for g in groups) + " |")
    A("|---|" + "---|" * len(groups))
    for g in groups:
        A(f"| {g['id']} | " + " | ".join(("-" if g["id"] == h["id"] else str(mat.get((g["id"], h["id"]), 0))) for h in groups) + " |")
    A("")
    back = sorted((x, y, l) for x, y, l in a["on_path"] if not a["follows"](x, y))
    A(f"Interfaces on the path that run backward, {len(back)} of {len(a['on_path'])}:\n")
    A("| From | To | Record or flow |")
    A("|---|---|---|")
    for x, y, l in back:
        A(f"| {x} | {y} | `{l}` |")
    A("")
    A("### The other 12 planes\n")
    A("| Plane | Lines up | Basis | Reason |")
    A("|---|---|---|---|")
    for r in X["plane_alignment"]:
        A(f"| `{r['plane']}` | {'yes' if r['aligned'] else 'no'} | {r['basis']} | {r['reason']} |")
    nj = sum(1 for r in X["plane_alignment"] if r["basis"] == "judgment")
    A(f"\n{nj} rows are judgment. {len(X['plane_alignment']) - nj} are computed from the flow file.\n")
    A("### People and outside systems per group\n")
    A("| Who | Groups touched |")
    A("|---|---|")
    for k in sorted(a["ext_groups"], key=natkey):
        A(f"| {k} {flows.get('externals', {}).get(k, '')} | {fmt_ids(a['ext_groups'][k])} |")
    A("")
    A("## Complexity\n")
    A("| Measure | Meaning here | Value |")
    A("|---|---|---|")
    A(f"| N1 | level 2 functions | {cm['N1']} |")
    A(f"| N2 | kinds of performer: {', '.join(spec['performer_kinds'])} | {cm['N2']} |")
    A(f"| N3 | interfaces between groups | {cm['N3']} |")
    A(f"| N4 | flow classes in use | {cm['N4']} |")
    A(f"| C, the sum | N1 + N2 + N3 + N4 | {cm['C_sum']} |")
    A(f"| C, cube-root variant | (N1 x N2 x N3)^(1/3) | {cm['C_boothroyd_dewhurst']} |")
    given = spec.get("essential_complexity") is not None
    A(f"| Essential complexity | {'given by the user' if given else 'not given, set equal to C until the user gives a number'} | {D['essential_complexity']} |")
    A(f"| Above essential | C minus essential | {D['delta_above_essential']} |")
    A("")
    A("## Open decisions\n")
    dec = []
    if not (X["cut_approved"] and str(X.get("cut_approval_quote") or "").strip()):
        dec.append("Approve the cut in words. The status stays in progress until the user does.")
    if s < 0.5:
        dec.append(f"Plane alignment is {s}, under 0.5. The status cannot reach complete. Change the cut or the plane.")
    if not given:
        dec.append(f"The essential complexity number. The method says the user gives it. The file holds the actual value, {cm['C_sum']}, so the excess complexity flag stays off.")
    dec += spec.get("open_decisions", [])
    for d in dec:
        A(f"- {d}")
    A("")
    A("## Facts the next step needs\n")
    hub = (spec.get("flow_rules") or {}).get("hub_process")
    if hub:
        n = sum(1 for e in flows["entries"] if hub in (e.get("source"), e.get("sink")))
        A(f"- {n} of {len(flows['entries'])} flows pass through `{hub}`. It serves every group, so it is a part and not a group.")
    full = [g["id"] for g in groups if a["clusters"][g["id"]]["n"] == 9]
    A(f"- Groups at the limit of 9 functions: {', '.join(full) if full else 'none'}. One more function in any of them forces a split.")
    small = [g["id"] for g in groups if a["clusters"][g["id"]]["n"] < 5]
    A(f"- Groups under 5 functions, which the method flags for a possible merge: {', '.join(small) if small else 'none'}.")
    for fct in spec.get("next_step_facts", []):
        A(f"- {fct}")
    A("")
    A("## Findings\n")
    shown = False
    for cid in CHECK_IDS:
        r = res[cid]
        if r["status"] in ("FAIL", "GAP"):
            shown = True
            if r["status"] == "GAP":
                A(f"### {cid}, gap\n\n{r['reason']}\n")
                continue
            A(f"### {cid}, {len(r['items'])} items\n")
            for it in r["items"][:50]:
                A(f"- {it}")
            if len(r["items"]) > 50:
                A(f"- and {len(r['items']) - 50} more. Run `check` for the full list.")
            if r.get("note"):
                A(f"\n{r['note']}")
            A("")
    if not shown:
        A("No failing or open checks.\n")
    (out_dir / OUT_MD).write_text("\n".join(L) + "\n")


def cmd_build(args):
    out_dir = pathlib.Path(args.out)
    held = [n for n in (OUT_D, OUT_X, OUT_MD) if (out_dir / n).exists()]
    if held:
        print(f"refused: {out_dir} already holds {', '.join(held)}. Use a fresh folder.", file=sys.stderr)
        return 3
    spec, flows = load(args.spec), load(args.flows)
    errs = validate_spec(spec)
    if errs:
        print("spec errors:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 3
    D, X, a = make_artifacts(spec, flows)
    res, counts, verdict, m = run_checks(D, X, flows, None)
    if verdict == "BLOCKED":
        print("BLOCKED before writing. Nothing was written.")
        return finish(res, counts, verdict, args.report)
    out_dir.mkdir(parents=True, exist_ok=True)
    d_path = out_dir / OUT_D
    d_path.write_text(json.dumps(D, indent=2) + "\n")
    (out_dir / OUT_X).write_text(json.dumps(X, indent=2) + "\n")
    res, counts, verdict, m = run_checks(D, X, flows, d_path)
    built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    write_page(spec, D, X, m.a, res, counts, verdict, flows, pathlib.Path(args.flows).name, out_dir, built)
    print(f"wrote 3 files in {out_dir}: {OUT_D}, {OUT_X}, {OUT_MD}")
    return finish(res, counts, verdict, args.report)


def cmd_check(args):
    D, X, F = load(args.decomposition), load(args.functions), load(args.flows)
    res, counts, verdict, _ = run_checks(D, X, F, args.decomposition)
    return finish(res, counts, verdict, args.report)


# ---------------------------------------------------------------- stage contract
#
# The calling form of ../../change/references/stage-contract.md:
#   decomposition.py check --copy <copy> --report <report.json> --upstream data-flows=<copy>
#   decomposition.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
#   decomposition.py draw  --copy <copy> --out decomposition-<YYYYMMDDTHHMMSSZ>.openflow.json
# Every older command goes to main() unchanged.
# The copy holds decomposition-plane-v1-*.json and decomposition-functions-v1-*.json. The flows come from the
# data-flows copy. No other file of the copy is read, such as stage-effects.json or stage-files.json.

STAGE, PREFIX = "decomposition", "DEC"
PLANE_FILE, FUNCS_FILE, FLOWS_FILE = "decomposition-plane-v1-*.json", "decomposition-functions-v1-*.json", "data-flows-v1-*.json"
SCHEMA_FILE = HERE.parent / "references" / "decomposition-plane.schema.json"
SCHEMA_SOURCE = "skills/decomposition/references/decomposition-plane.schema.json"
SCHEMA_COMMIT = "prd-2026-11-17"  # a prd copy, it departs from c1v cfa37cd7 by the renames of 2026-11-17
RECORD_CHECKS = ("P5", "P6", "P7", "P8")  # each failing item is one function ID or group ID
# The fields of the plane file root that a PLANE.<field> record may replace. The clusters have their own records.
PLANE_FIELDS = ["_phase_status", "decomposition_plane", "plane_alignment_score", "plane_rationale", "complexity_measures",
                "complexity_derivations", "essential_complexity", "delta_above_essential", "gratuitous_complexity_flag",
                "conway_law_alignment", "method_refs"]
RECORD_ID = (r"^(C\d+(\.\d+)?|CR\d+-plane-measures|EFF\.decomposition\.CR-\d+|GROUP\.C\d+|DIRECT\.DE\.\d+|PLANE\.("
             + "|".join(PLANE_FIELDS) + r"))$")
FUNCTION_RECORD = re.compile(r"^C\d+\.\d+$")
CLUSTER_RECORD = re.compile(r"^C\d+$")


def load_jsonschema():
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput("the jsonschema module is missing")
    except Exception as e:  # under `python3 -I` the jsonschema of /usr/local/bin/python3 fails with a TypeError
        raise SC.BadInput(f"the jsonschema module did not import: {type(e).__name__}: {e}")
    return jsonschema


def schema_errors(jsonschema, schema, doc):
    validator = jsonschema.validators.validator_for(schema)(schema)
    return sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))


# ---------------------------------------------------------------- the G-1 rules
#
# One rule per row of section `decomposition` in g1-dataflows-decomposition-ffbd.md, in row order. The rule ID is the row ID.
# The guide_row of each rule is its rule ID. The c1v source line of the row is in the private files of the maintainer.
# Each rule reads the c1v field names and shapes, so a field that a design names differently fails its rule.
# The type and enum rules judge a field against the pinned schema. The table below holds one evaluator list per rule.
#
# Two rows have no rule. DEC.R27 says the schema rejects unknown keys, and the stage contract says every stage ignores them
# (stage-contract.md, "The schema rule"). DEC.R37 asks whether a function name names a product or a part. That is a judgment,
# and the source says "where possible".
# Where a row says what an older rule says, both IDs stay. The pairs:
#   S1 with R01 to R06, R09, R12 to R23.
#   P6 with R25 and R32. P6 is the stricter of the two, it also fails a flag that is set without cause.
#   P7 with R24. P9 with R07, R08, R28, R29 and R33. P11 with R36. P12 with R26, which P12 applies to every status.

KB_LITERALS = {"sum": ("C = N1 + N2 + N3 + N4", "inline", "sum of N1 to N4"),
               "boothroyd_dewhurst": ("C = (N1 * N2 * N3)^(1/3)", "inline",
                                      "Boothroyd-Dewhurst cube root")}
NOT_NUMBERS = "C_sum or essential_complexity is missing or not a number, see DEC.R07 and DEC.R12"


class NotRun(Exception):
    """A G-1 rule that cannot be judged. The text is the one evidence item of the not_run rule."""


def isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def at(node, path):
    for k in path:
        node = node.get(k) if isinstance(node, dict) else None
    return node


class G1:
    """What a G-1 rule reads: the plane file, the functions file, the pinned schema and the analysis of the flows."""

    def __init__(self, jsonschema, D, X, m):
        self.js, self.D, self.X, self.m = jsonschema, D, X, m
        self.schema = json.loads(SCHEMA_FILE.read_text())
        self.ready = not m.blocked  # P1 to P4 hold, so the flow numbers mean something

    def clusters(self):
        """(record ID, element) per level_1_clusters entry. An element with no cluster_id is named by its pointer."""
        raw = self.D.get("level_1_clusters")
        out = []
        for i, c in enumerate(raw if isinstance(raw, list) else []):
            cid = c.get("cluster_id") if isinstance(c, dict) else None
            out.append((cid if isinstance(cid, str) and cid else f"/level_1_clusters/{i}", c))
        return out

    def field_items(self, parent, obj, keys, where, shallow=False):
        """Problems of the named fields of obj, each judged by its subschema in the pinned parent schema.
        An absent field fails only when the parent requires it, so a field with a default may be left out."""
        out = []
        for k in keys:
            sub = parent["properties"][k]
            if shallow:
                sub = {a: b for a, b in sub.items() if a != "items"}
            if not isinstance(obj, dict) or k not in obj:
                if k in parent.get("required", []):
                    out.append(f"{where}/{k} is missing")
                continue
            sub = SC.zod_view(sub)  # unknown keys are ignored, as the stage contract says
            out += [f"{where}/{k}: {e.message[:200]}" for e in sorted(self.js.Draft7Validator(sub).iter_errors(obj[k]),
                                                                      key=lambda e: ([str(p) for p in e.absolute_path], e.message))]
        return out


def fields(path, *keys, shallow=False):
    """Stage evaluator: the named fields of the object at path, judged by the pinned schema."""
    def run(g):
        parent = g.schema
        for k in path:
            parent = parent["properties"][k]
        return g.field_items(parent, at(g.D, path), keys, "/" + "/".join(path) if path else "", shallow)
    return run


def cluster_fields(*keys):
    """Record evaluator: the IDs of the clusters with a problem in one of the named fields."""
    def run(g):
        parent = g.schema["properties"]["level_1_clusters"]["items"]
        return [cid for cid, c in g.clusters() if g.field_items(parent, c, keys, "")]
    return run


def total_is_the_sum(g):
    cm = g.D.get("complexity_measures")
    cm = cm if isinstance(cm, dict) else {}
    ns = [cm.get(k) for k in ("N1", "N2", "N3", "N4")]
    if not (all(isnum(n) for n in ns) and isnum(cm.get("C_sum"))):
        return []  # a wrong type is reported by the field rule
    return [] if cm["C_sum"] == sum(ns) else [f"/complexity_measures/C_sum is {cm['C_sum']}, N1 + N2 + N3 + N4 is {sum(ns)}"]


def total_is_the_cube_root(g):
    cm = g.D.get("complexity_measures")
    cm = cm if isinstance(cm, dict) else {}
    ns = [cm.get(k) for k in ("N1", "N2", "N3")]
    c = cm.get("C_boothroyd_dewhurst")
    if not (all(isnum(n) and n >= 0 for n in ns) and isnum(c)):
        return []
    want = (ns[0] * ns[1] * ns[2]) ** (1 / 3)
    # The file rounds to two places, as DEC.P9 expects.
    return [] if abs(c - want) <= 0.005 + 1e-9 else [f"/complexity_measures/C_boothroyd_dewhurst is {c}, the cube root of N1 x N2 x N3 is {round(want, 2)}"]


def complete_needs_level2(g):
    if g.D.get("_phase_status") != "complete":
        return []
    return [f"{cid} level_2_detail_populated is not true" for cid, c in g.clusters()
            if not (isinstance(c, dict) and c.get("level_2_detail_populated") is True)]


def cap_of_nine(g):
    return [cid for cid, c in g.clusters() if isinstance(c, dict) and isinstance(c.get("entities"), list) and len(c["entities"]) > 9]


def complete_needs_elegance(g):
    if g.D.get("_phase_status") != "complete":
        return []
    score = g.D.get("plane_alignment_score")
    if not isnum(score):
        raise NotRun("plane_alignment_score is missing or not a number, see DEC.R04")
    return [f"plane_alignment_score {score} is under 0.5 on a complete file"] if score < 0.5 else []


def measures_are_current(g):
    cm = g.D.get("complexity_measures")
    if not isinstance(cm, dict):
        raise NotRun("complexity_measures is missing, see DEC.R06")
    fns = g.X.get("functions")
    out = []
    if isinstance(fns, list) and cm.get("N1") != len(fns):
        out.append(f"N1 is {cm.get('N1')}, the functions file holds {len(fns)} functions")
    if g.ready:
        a = g.m.a
        out += [f"{k} is {cm.get(k)}, recomputed from the flows {a[k]}" for k in ("N3", "N4") if cm.get(k) != a[k]]
    elif not out:
        raise NotRun("P1 to P4 failed, so N3 and N4 are not recomputed")
    return out


def numbers_of_the_delta(g):
    c, e = at(g.D, ("complexity_measures", "C_sum")), g.D.get("essential_complexity")
    if not (isnum(c) and isnum(e)):
        raise NotRun(NOT_NUMBERS)
    return c, e


def delta_is_actual_minus_essential(g):
    c, e = numbers_of_the_delta(g)
    out = []
    if g.D.get("delta_above_essential") != c - e:
        out.append(f"delta_above_essential is {g.D.get('delta_above_essential')}, C_sum minus essential_complexity is {c - e}")
    if g.D.get("gratuitous_complexity_flag") is not (c - e > 0):
        out.append(f"gratuitous_complexity_flag is {g.D.get('gratuitous_complexity_flag')}, the delta is {c - e}")
    return out


def actual_exceeds_essential(g):
    c, e = numbers_of_the_delta(g)
    return [] if c > e else [f"essential_complexity {e} is not below C_sum {c}, and the actual complexity must exceed it"]


def level_1_holds_seven_plus_or_minus_two(g):
    raw = g.D.get("level_1_clusters")
    if not isinstance(raw, list):
        return ["level_1_clusters is missing or not a list"]
    return [] if 5 <= len(raw) <= 9 else [f"{len(raw)} level 1 clusters, the range is 5 to 9"]


def flags_follow_the_counts(g):
    out = []
    for cid, c in g.clusters():
        if isinstance(c, dict) and isinstance(c.get("entities"), list):
            n = len(c["entities"])
            if (n > 9 and c.get("needs_subdivision") is not True) or (n < 5 and c.get("consider_merging_level") is not True):
                out.append(cid)
    return out


def coupling_follows_the_formulas(g):
    if not g.ready:
        raise NotRun("P1 to P4 failed, so the scores are not recomputed")
    out = []
    for cid, c in g.clusters():
        r = g.m.a["clusters"].get(cid)
        if r is None or not isinstance(c, dict):
            continue
        for key, want in (("internal_coupling_score", r["internal"]), ("external_coupling_score", r["external"])):
            if not (isnum(c.get(key)) and abs(c[key] - want) <= 0.0005 + 1e-9):  # the file rounds to three places
                out.append(cid)
    return out  # The source fixes no text for the evidence, so DEC.P9 keeps that compare.


def advisory_for_misalignment(g):
    cw = g.D.get("conway_law_alignment")
    if not (isinstance(cw, dict) and cw.get("target_organizational_structure") and cw.get("aligned") is False):
        return []
    notes = cw.get("misalignment_notes")
    if isinstance(notes, str) and "high_severity_advisory" in notes:
        return []
    return ["/conway_law_alignment/misalignment_notes does not hold high_severity_advisory, and aligned is false"]


def derivations_hold_the_literals(g):
    der = g.D.get("complexity_derivations")
    der = der if isinstance(der, dict) else {}
    out = []
    for name, want in KB_LITERALS.items():
        if name not in der:
            if name == "sum":
                out.append("/complexity_derivations/sum is missing")
            continue
        d = der[name] if isinstance(der[name], dict) else {}
        out += [f"/complexity_derivations/{name}/{k} is {d.get(k)!r}, the knowledge file fixes {w!r}"
                for k, w in zip(("formula", "kb_source", "kb_section"), want) if d.get(k) != w]
    return out


def score_is_the_aligned_share(g):
    rows, score = g.X.get("plane_alignment"), g.D.get("plane_alignment_score")
    if not isinstance(rows, list):
        raise NotRun("the functions file has no plane_alignment rows")
    if not isnum(score):
        raise NotRun("plane_alignment_score is missing or not a number, see DEC.R04")
    chosen = g.D.get("decomposition_plane")
    aligned = {r.get("plane") for r in rows if isinstance(r, dict) and r.get("aligned") is True
               and r.get("plane") in PLANES13 and r.get("plane") != chosen}
    want = len(aligned) / (len(PLANES13) - 1)
    # The file rounds to two places.
    return [] if abs(score - want) <= 0.005 + 1e-9 else [f"plane_alignment_score is {score}, {len(aligned)} of {len(PLANES13) - 1} other planes align, {round(want, 2)}"]


def two_levels_hold_81(g):
    out = []
    n = sum(len(c["entities"]) for _, c in g.clusters() if isinstance(c, dict) and isinstance(c.get("entities"), list))
    if n > 81:
        out.append(f"the clusters list {n} entities, the limit is 81")
    fns = g.X.get("functions")
    if isinstance(fns, list) and len(fns) > 81:
        out.append(f"the functions file holds {len(fns)} functions, the limit is 81")
    return out


CM = ("complexity_measures",)
CD = ("complexity_derivations",)
G1_RULES = [  # (rule ID, class, evaluators). A record evaluator returns record IDs, a stage evaluator returns items.
    ("DEC.R01", "stage", [fields((), "_schema")]),
    ("DEC.R02", "stage", [fields((), "_phase_status")]),
    ("DEC.R03", "stage", [fields((), "decomposition_plane")]),
    ("DEC.R04", "stage", [fields((), "plane_alignment_score")]),
    ("DEC.R05", "stage", [fields((), "plane_rationale")]),
    ("DEC.R06", "stage", [fields(CM, "N1", "N2", "N3", "N4")]),
    ("DEC.R07", "stage", [fields(CM, "C_sum"), total_is_the_sum]),
    ("DEC.R08", "stage", [fields(CM, "C_boothroyd_dewhurst"), total_is_the_cube_root]),
    ("DEC.R09", "stage", [fields(CM, "complexity_source")]),
    ("DEC.R10", "stage", [fields(CD, "sum")]),
    ("DEC.R11", "stage", [fields(CD, "boothroyd_dewhurst")]),
    ("DEC.R12", "stage", [fields((), "essential_complexity")]),
    ("DEC.R13", "stage", [fields((), "delta_above_essential")]),
    ("DEC.R14", "stage", [fields((), "gratuitous_complexity_flag")]),
    ("DEC.R15", "stage", [fields((), "level_1_clusters", shallow=True)]),
    ("DEC.R16", "record", [cluster_fields("cluster_id", "name")]),
    ("DEC.R17", "record", [cluster_fields("entities")]),
    ("DEC.R18", "record", [cluster_fields("internal_coupling_score", "external_coupling_score")]),
    ("DEC.R19", "record", [cluster_fields("level_2_detail_populated")]),
    ("DEC.R20", "record", [cluster_fields("level_2_relationship_evidence")]),
    ("DEC.R21", "record", [cluster_fields("needs_subdivision", "consider_merging_level")]),
    ("DEC.R22", "stage", [fields((), "conway_law_alignment")]),
    ("DEC.R23", "stage", [fields((), "method_refs")]),
    ("DEC.R24", "stage", [complete_needs_level2]),
    ("DEC.R25", "record", [cap_of_nine]),
    ("DEC.R26", "stage", [complete_needs_elegance]),
    ("DEC.R28", "stage", [measures_are_current]),
    ("DEC.R29", "stage", [delta_is_actual_minus_essential]),
    ("DEC.R30", "stage", [actual_exceeds_essential]),
    ("DEC.R31", "stage", [level_1_holds_seven_plus_or_minus_two]),
    ("DEC.R32", "record", [flags_follow_the_counts]),
    ("DEC.R33", "record", [coupling_follows_the_formulas]),
    ("DEC.R34", "stage", [advisory_for_misalignment]),
    ("DEC.R35", "stage", [derivations_hold_the_literals]),
    ("DEC.R36", "stage", [score_is_the_aligned_share]),
    ("DEC.R38", "stage", [two_levels_hold_81]),
]


def g1_rules(report, g):
    for rid, rule_class, evaluators in G1_RULES:
        try:
            items = []
            for ev in evaluators:
                items += ev(g)
        except NotRun as e:
            report.not_run(rid, rid, rule_class, e.args[0])
            continue
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:  # a copy the rule cannot read is a rule that did not run
            report.not_run(rid, rid, rule_class, f"{rid} could not read the copy: {type(e).__name__} {e}")
            continue
        if rule_class == "record":
            report.per_record(rid, rid, uniq(items))
        else:
            report.rule(rid, rid, "stage", uniq(items))


def contract_check(args, report):
    jsonschema = load_jsonschema()
    D = SC.one_doc(args.docs, PLANE_FILE)
    X = SC.one_doc(args.docs, FUNCS_FILE)
    if "data-flows" not in args.upstream:
        raise SC.BadInput("check needs --upstream data-flows=<copy>")
    F = SC.one_doc(SC.copy_docs(args.upstream["data-flows"]), FLOWS_FILE)
    for name, doc in (("decomposition plane", D), ("functions", X), ("flow", F)):
        if not isinstance(doc, dict):
            raise SC.BadInput(f"the {name} file is not a JSON object")
    try:
        res, m = run_rules(D, X, F, None)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise SC.BadInput(f"the copy has a shape the checks cannot read: {type(e).__name__} {e}")
    for cid in CHECK_IDS:
        if cid == "S1":
            continue  # the old S1 reports the pinned schema as one line. The contract form splits it into DEC.S1 and DEC.S1.root.
        r, rid = res[cid], f"{PREFIX}.{cid}"
        if r["status"] == "GAP":  # the check could not run: P1 to P4 block it, or the flow file lacks what it reads
            report.not_run(rid, rid, "record" if cid in RECORD_CHECKS else "stage", r["reason"])
        elif cid in RECORD_CHECKS and (r["status"] == "PASS" or "ids" in r):
            report.per_record(rid, rid, r.get("ids", []))
        else:
            report.rule(rid, rid, "stage", r["items"])
    schema = SC.zod_view(json.loads(SCHEMA_FILE.read_text()))  # unknown keys are ignored, as in apply
    report.source(SCHEMA_SOURCE, SCHEMA_COMMIT, SC.sha256_bytes(SCHEMA_FILE))
    clusters = D.get("level_1_clusters")
    by_cluster, at_root = [], []
    for e in schema_errors(jsonschema, schema, D):
        where = list(e.absolute_path)
        cluster = clusters[where[1]] if len(where) > 1 and where[0] == "level_1_clusters" \
            and isinstance(clusters, list) and isinstance(where[1], int) else None
        cid = cluster.get("cluster_id") if isinstance(cluster, dict) else None
        if isinstance(cid, str) and cid:
            by_cluster.append(cid)
        else:
            at_root.append(("/" + "/".join(str(w) for w in where) if where else "(root)") + ": " + e.message[:300])
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", uniq(by_cluster))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", at_root)
    g1_rules(report, G1(jsonschema, D, X, m))


def list_of_strings(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def function_problems(rid, body):
    """The function element of decomposition-functions-v1.json. It has no c1v schema, so the fields come from spec-format.md."""
    out = []
    for k in ("name", "group", "use_cases", "flows"):
        if k not in body:
            out.append(f"{rid}: required field {k} is missing")
    for k in ("name", "group"):
        if k in body and not (isinstance(body[k], str) and body[k].strip()):
            out.append(f"{rid}: field {k} must be a non-empty string")
    for k in ("use_cases", "flows"):
        if k in body and not (list_of_strings(body[k]) and body[k]):
            out.append(f"{rid}: field {k} must be a non-empty list of strings")
    if "performers" in body and not list_of_strings(body["performers"]):
        out.append(f"{rid}: field performers must be a list of strings")
    for k in ("one_job_reason", "use_case_reason"):
        if k in body and not isinstance(body[k], str):
            out.append(f"{rid}: field {k} must be a string")
    if isinstance(body.get("group"), str) and body["group"] != rid.split(".")[0]:
        out.append(f"{rid}: field group is {body['group']}, the ID says {rid.split('.')[0]}")
    if body.get("id", rid) != rid:
        out.append(f"{rid}: field id is {body['id']}, the record ID differs")
    return out


def cluster_problems(rid, body, jsonschema):
    """One level_1_clusters element of the pinned schema. Fields the schema does not name are ignored, as Zod does."""
    item = json.loads(SCHEMA_FILE.read_text())["properties"]["level_1_clusters"]["items"]
    item = {k: v for k, v in item.items() if k != "additionalProperties"}
    elem = {**body, "cluster_id": rid}  # merge.py fills the ID field from the record ID
    out = [f"{rid}: required field {k} is missing" for k in item["required"] if k not in elem]
    if body.get("cluster_id", rid) != rid:
        out.append(f"{rid}: field cluster_id is {body['cluster_id']}, the record ID differs")
    for e in schema_errors(jsonschema, item, elem):
        if e.validator != "required":
            out.append(f"{rid}: field {'.'.join(str(p) for p in e.absolute_path) or '(body)'} {e.message[:200]}")
    return out


def one_job_problems(rid, body):
    """DEC.P8 for one function record. The rule reads only the function, so apply can judge it."""
    return list(p8(types.SimpleNamespace(fns=[{**body, "id": rid}]))["items"])


def cluster_rule_problems(rid, body):
    """DEC.P6, DEC.R25, DEC.R32 and the cluster part of DEC.P7. They read only the cluster, so apply can judge them.
    Call it when cluster_problems found nothing, so every field is there."""
    elem = {**body, "cluster_id": rid}
    items = list(p6(types.SimpleNamespace(clusters=[elem]))["items"])
    if not elem["level_2_detail_populated"]:
        items.append(f"{rid} level_2_detail_populated is false")
    if not str(elem["level_2_relationship_evidence"]).strip():
        items.append(f"{rid} has no level 2 relationship evidence")
    return items


def plane_field_problems(rid, r, jsonschema):
    """PLANE.<field> replaces one field of the plane file root with body.value. The pinned schema judges the value."""
    root = json.loads(SCHEMA_FILE.read_text())
    field = rid.split(".", 1)[1]
    if r.get("action", "add") == "retire":
        return [f"{rid}: the schema requires {field}, so it cannot be retired"] if field in root["required"] else []
    if "value" not in r["body"]:
        return [f"{rid}: field value is missing"]
    validator = jsonschema.Draft7Validator(SC.zod_view(root["properties"][field]))
    return [f"{rid}: value {e.message[:200]}" for e in sorted(validator.iter_errors(r["body"]["value"]), key=lambda e: e.message)]


def group_problems(rid, body):
    return [] if isinstance(body.get("name"), str) and body["name"].strip() else [f"{rid}: field name must be a non-empty string"]


def direct_flow_problems(rid, body):
    ends = [body.get(k) for k in ("from", "to")]
    out = [f"{rid}: field {k} must be a function ID such as C1.1" for k, v in zip(("from", "to"), ends)
           if not (isinstance(v, str) and FUNCTION_RECORD.match(v))]
    if not out and ends[0] == ends[1]:
        out.append(f"{rid}: the flow starts and ends at {ends[0]}")
    return out


def apply(records, args):
    """Function and cluster records get the element check and the rules that read one record. A PLANE, GROUP or
    DIRECT record gets the check of its field. Plane measures and stage effects get the shape check only."""
    out = SC.record_shape_problems(records, RECORD_ID)
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            continue
        rid = r["id"]
        if rid.startswith("PLANE.") and re.match(RECORD_ID, rid) and r.get("action", "add") == "retire":
            out += plane_field_problems(rid, r, None)
        if r.get("action", "add") == "retire" or not isinstance(r.get("body"), dict):
            continue
        body = r["body"]
        if FUNCTION_RECORD.match(rid):
            found = function_problems(rid, body)
            out += found + ([] if found else one_job_problems(rid, body))
        elif CLUSTER_RECORD.match(rid):
            found = cluster_problems(rid, body, load_jsonschema())
            out += found + ([] if found else cluster_rule_problems(rid, body))
        elif rid.startswith("PLANE.") and re.match(RECORD_ID, rid):
            out += plane_field_problems(rid, r, load_jsonschema())
        elif rid.startswith("GROUP.") and re.match(RECORD_ID, rid):
            out += group_problems(rid, body)
        elif rid.startswith("DIRECT.") and re.match(RECORD_ID, rid):
            out += direct_flow_problems(rid, body)
    return out


def draw_rows(D, X):
    """The clusters, functions and direct flows of the copy, as the drawing needs them. Bad input when one cannot be drawn."""
    try:
        clusters = [(c["cluster_id"], c["name"]) for c in D["level_1_clusters"]]
        functions = [(f["id"], f["name"], f["group"]) for f in X["functions"]]
        direct = [(d["flow"], d["from"], d["to"]) for d in X.get("direct_flows", [])]
    except (KeyError, TypeError) as e:
        raise SC.BadInput(f"the copy has a shape the drawing cannot read: {type(e).__name__} {e}")
    known = {c for c, _ in clusters}
    ids = {i for i, _, _ in functions}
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
    D, X = SC.one_doc(args.docs, PLANE_FILE), SC.one_doc(args.docs, FUNCS_FILE)
    if not (isinstance(D, dict) and isinstance(X, dict)):
        raise SC.BadInput("the decomposition plane file and the functions file must be JSON objects")
    return SC.scene_from_ofk([("Decomposition", draw_dsl(D, X))], f"{X.get('system_name') or 'System'} decomposition")


def main(argv=None):
    p = argparse.ArgumentParser(prog="decomposition.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--spec", required=True)
    b.add_argument("--flows", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    b.add_argument("--report")
    c = sub.add_parser("check")
    c.add_argument("--decomposition", required=True)
    c.add_argument("--functions", required=True)
    c.add_argument("--flows", required=True)
    c.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    c.add_argument("--report")
    args = p.parse_args(argv)
    return cmd_build(args) if args.cmd == "build" else cmd_check(args)


if __name__ == "__main__":
    sys.exit(SC.main(STAGE, sys.argv[1:], main, apply=apply, check=contract_check, draw=contract_draw))
