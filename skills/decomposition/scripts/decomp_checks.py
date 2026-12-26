"""Core analysis, older P1..P14 + S1 checks, and report formatting for decomposition.py."""
from __future__ import annotations

import collections
import json
import pathlib
import re
import sys
from typing import NamedTuple

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import stage_contract as SC  # noqa: E402

STAGE, PREFIX = "decomposition", "DEC"
SCHEMA_ID = "module-3.decomposition-plane.v1"
FUNCS_ID = "prd.decomposition-functions.v1"
OUT_D, OUT_X, OUT_MD = "decomposition-plane-v1.json", "decomposition-functions-v1.json", "decomposition-plane.md"
PLANE_FILE = "decomposition-plane-v1-*.json"
FUNCS_FILE = "decomposition-functions-v1-*.json"
FLOWS_FILE = "data-flows-v1-*.json"
SCHEMA_FILE = HERE.parent / "references" / "decomposition-plane.schema.json"
SCHEMA_SOURCE = "skills/decomposition/references/decomposition-plane.schema.json"
SCHEMA_COMMIT = "prd-2026-11-17"
PLANES13 = (
    "delivered_function_emergence", "form_structure", "design_latitude", "changeability_evolution",
    "integration_transparency", "suppliers", "openness", "legacy_components", "clockspeed_technology",
    "marketing_sales", "operations_interoperability", "timing_of_investment", "organization_conway",
)
COMPUTED_ROWS = ("suppliers", "operations_interoperability")
CHECK_IDS = tuple(f"P{i}" for i in range(1, 15)) + ("S1",)
BLOCKING = ("P1", "P2", "P3", "P4")
RECORD_CHECKS = ("P5", "P6", "P7", "P8")
D_KEYS = (
    "_schema", "_phase_status", "decomposition_plane", "plane_alignment_score", "plane_rationale",
    "complexity_measures", "complexity_derivations", "essential_complexity", "delta_above_essential",
    "gratuitous_complexity_flag", "level_1_clusters",
)
X_KEYS = ("_schema", "plane", "cut_approved", "path_order", "groups", "functions", "plane_alignment")
GROUP_ID, FUNC_ID = re.compile(r"^C\d+$"), re.compile(r"^C\d+\.\d+$")
FLOW_ID = re.compile(r"^DE\.\d{2,}$")

PASS, FAIL, GAP = SC.pass_result, SC.fail_result, SC.gap_result


class CheckSummary(NamedTuple):
    res: dict
    counts: dict
    verdict: str
    ctx: Ctx


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def load(path):
    return json.loads(pathlib.Path(path).read_text())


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


def _read_write_sets(meta, owner):
    writes, reads = collections.defaultdict(set), collections.defaultdict(set)
    for fid, mt in meta.items():
        o = owner.get(fid)
        if o is None:
            continue
        for t in mt.get("writes", []):
            writes[t].add(o)
        for t in mt.get("reads", []):
            reads[t].add(o)
    return writes, reads


def _build_conn(meta, X, grp_owner):
    grp, owner = grp_owner
    writes, reads = _read_write_sets(meta, owner)
    conn = collections.defaultdict(set)
    for t in set(writes) | set(reads):
        for a in writes[t]:
            for b in reads[t]:
                if a != b:
                    conn[(a, b)].add(t)
    for d in X.get("direct_flows", []):
        if d.get("from") in grp and d.get("to") in grp:
            conn[(d["from"], d["to"])].add(d["flow"])
    return conn


def _cluster_stats(X, grp_conn, iface):
    grp, conn = grp_conn
    fns = X.get("functions", [])
    clusters = {}
    for g in X.get("groups", []):
        gid = g["id"]
        mine = [f for f in fns if grp[f["id"]] == gid]
        n = len(mine)
        pairs = {frozenset((a, b)) for (a, b) in conn if grp[a] == gid and grp[b] == gid}
        ext = sum(1 for a, b, _ in iface if gid in (a, b))
        clusters[gid] = {
            "n": n, "flows": sum(len(f.get("flows", [])) for f in mine), "pairs": len(pairs), "ext": ext,
            "internal": round(ratio(len(pairs), n * (n - 1) / 2), 3),
            "external": round(ratio(ext, len(iface)), 3),
        }
    return clusters


def _ext_groups(entries, X, grp_owner):
    grp, owner = grp_owner
    prefix = (X.get("flow_rules") or {}).get("external_prefix", "EXT")
    ext_groups = collections.defaultdict(set)
    for e in entries:
        o = owner.get(e["id"])
        if o is None:
            continue
        for end in (e.get("source"), e.get("sink")):
            if isinstance(end, str) and end.startswith(prefix):
                ext_groups[end].add(grp[o])
    return ext_groups


def _owner_map(fns):
    owner = {}
    for f in fns:
        for fl in f.get("flows", []):
            owner.setdefault(fl, f["id"])
    return owner


def analyze(entries, X):
    """Everything computed from the flow file and the cut. Build and check both call this."""
    fns = X.get("functions", [])
    grp, owner = {f["id"]: f.get("group") or f["id"].split(".")[0] for f in fns}, _owner_map(fns)
    meta = {e["id"]: (flow_info(e) or {}) for e in entries}
    conn = _build_conn(meta, X, (grp, owner))
    iface = {(grp[a], grp[b], lbl) for (a, b), ls in conn.items() if grp[a] != grp[b] for lbl in ls}
    path, lb = X.get("path_order", []), X.get("loop_back")
    loop = (lb["from"], lb["to"]) if lb else None
    follows = lambda a, b: a in path and b in path and (path.index(b) > path.index(a) or (a, b) == loop)
    on_path = [i for i in iface if i[0] in path and i[1] in path]
    return {
        "grp": grp, "owner": owner, "meta": meta, "conn": conn, "iface": iface, "follows": follows,
        "on_path": on_path, "clusters": _cluster_stats(X, (grp, conn), iface),
        "ext_groups": _ext_groups(entries, X, (grp, owner)),
        "N1": len(fns), "N3": len(iface),
        "N4": len({m.get("flow_class") for m in meta.values() if m.get("flow_class")}),
        "edge_path": ratio(sum(follows(a, b) for a, b, _ in on_path), len(on_path)),
        "edge_all": ratio(sum(follows(a, b) for a, b, _ in iface), len(iface)),
    }


def verdict_of(items, note="", ids=None):
    """ids are the record IDs the failing items name, for the contract form. The older output never prints them."""
    if not items:
        return PASS()
    res = FAIL(SC.uniq(items), note)
    if ids is not None:
        res["ids"] = SC.uniq(str(i) for i in ids)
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
        items += [f"direct flow {fl} names unknown function {end}" for end in (a, b) if end not in m.fn]
        if a == b:
            items.append(f"direct flow {fl} starts and ends at {a}")
        if a in m.fn and b in m.fn and not set(m.owners.get(fl, [])) & {a, b}:
            items.append(f"direct flow {fl} is owned by {', '.join(m.owners.get(fl, [])) or 'no function'}, not by {a} or {b}")
    return verdict_of(items)


def _p4_groups(X, clusters):
    gids, cids = [g["id"] for g in X["groups"]], [c["cluster_id"] for c in clusters]
    items = [f"group id {i} appears twice" for i, n in collections.Counter(gids).items() if n > 1]
    if gids != cids:
        items.append(f"groups {gids} differ from clusters {cids}")
    for g in X["groups"]:
        c = next((c for c in clusters if c["cluster_id"] == g["id"]), None)
        if c and c["name"] != g["name"]:
            items.append(f"group {g['id']} is named '{g['name']}' and '{c['name']}'")
        if not GROUP_ID.match(g["id"]):
            items.append(f"group id {g['id']} is not C<n>")
    return gids, items


def _p4_functions(fns, gids, clusters):
    fids = [f.get("id") for f in fns]
    items = [f"function id {i} appears twice" for i, n in collections.Counter(fids).items() if n > 1]
    for f in fns:
        if not FUNC_ID.match(str(f.get("id"))):
            items.append(f"function id {f.get('id')} is not C<n>.<m>")
        elif f.get("group") != f["id"].split(".")[0]:
            items.append(f"function {f['id']} says group {f.get('group')}")
        elif f["group"] not in gids:
            items.append(f"function {f['id']} is in unknown group {f['group']}")
    for c in clusters:
        want = [f"{f['id']} {f['name']}" for f in fns if f.get("group") == c["cluster_id"]]
        if c["entities"] != want:
            diff = [e for e in c["entities"] if e not in want] + [e for e in want if e not in c["entities"]]
            items.append(f"cluster {c['cluster_id']} entities differ from the function rows: {'; '.join(diff[:3])}")
    return items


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
    gids, grp_items = _p4_groups(X, m.clusters)
    return verdict_of(items + grp_items + _p4_functions(m.fns, gids, m.clusters))


def _p5_direct_note(fl, fid_, direct_and_have):
    direct, have, m = direct_and_have
    if fl not in direct:
        return ""
    other = direct[fl][0] if direct[fl][1] == fid_ else direct[fl][1]
    shared = sorted(m.ucs(m.fn[other]) & have, key=natkey)
    return f" [direct flow, other end {other} lists {', '.join(shared)}]" if shared else ""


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
            note = _p5_direct_note(fl, f["id"], (direct, have, m))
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


def _p9_measures(D, a):
    cm = D["complexity_measures"]
    items = [f"{k} is {cm.get(k)}, recomputed {a[k]}" for k in ("N1", "N3", "N4") if cm.get(k) != a[k]]
    n2 = cm.get("N2", 0)
    c, cbd = a["N1"] + n2 + a["N3"] + a["N4"], round((a["N1"] * n2 * a["N3"]) ** (1 / 3), 2)
    if cm.get("C_sum") != c:
        items.append(f"C_sum is {cm.get('C_sum')}, recomputed {c}")
    if cm.get("C_boothroyd_dewhurst") != cbd:
        items.append(f"C_boothroyd_dewhurst is {cm.get('C_boothroyd_dewhurst')}, recomputed {cbd}")
    ess = D["essential_complexity"]
    if D["delta_above_essential"] != c - ess:
        items.append(f"delta_above_essential is {D['delta_above_essential']}, recomputed {c - ess}")
    if D["gratuitous_complexity_flag"] != (c - ess > 0):
        items.append(f"gratuitous_complexity_flag is {D['gratuitous_complexity_flag']} with delta {c - ess}")
    return items


def _p9_derivations_and_clusters(D, clusters, a):
    cm, der, items = D["complexity_measures"], D.get("complexity_derivations", {}), []
    for name, keys in (("sum", ("N1", "N2", "N3", "N4")), ("boothroyd_dewhurst", ("N1", "N2", "N3"))):
        got = der.get(name, {}).get("inputs") if name in der else None
        if got is not None and got != {k: cm.get(k) for k in keys}:
            items.append(f"derivation {name} inputs differ from complexity_measures")
    for cl in clusters:
        r = a["clusters"].get(cl["cluster_id"])
        if r is None:
            continue
        checks = (("internal_coupling_score", cl.get("internal_coupling_score"), r["internal"]),
                  ("external_coupling_score", cl.get("external_coupling_score"), r["external"]),
                  ("level_2_relationship_evidence", cl.get("level_2_relationship_evidence"), evidence(r["n"], r["flows"], r["pairs"])))
        items += [f"{cl['cluster_id']} {k} is {got}, recomputed {want}" for k, got, want in checks if got != want]
    return items


def p9(m):
    if m.blocked:
        return GAP("P1 to P4 failed, so the numbers are not recomputed")
    return verdict_of(_p9_measures(m.D, m.a) + _p9_derivations_and_clusters(m.D, m.clusters, m.a))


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
    got, want = [r.get("plane") for r in rows], [p for p in PLANES13 if p != X["plane"]]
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


def schema_errors(jsonschema, schema, doc):
    validator = jsonschema.validators.validator_for(schema)(schema)
    return sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def plane_schema_problems(doc):
    """The problems of a plane document against the pinned schema copy, in the view of DEC.S1."""
    try:
        jsonschema = SC.load_jsonschema()
        schema = SC.zod_view(json.loads(SCHEMA_FILE.read_text()))
    except (OSError, ValueError) as e:
        raise SC.BadInput(str(e))
    return [("/" + "/".join(str(w) for w in e.absolute_path) if e.absolute_path else "(root)") + ": " + e.message[:300]
            for e in schema_errors(jsonschema, schema, doc)]


def s1(d_path):
    """S1: the plane file against the pinned schema copy, in the view of DEC.S1. Without jsonschema it is a GAP."""
    try:
        problems = plane_schema_problems(load(d_path))
    except SC.BadInput as e:
        return GAP(str(e))
    return FAIL(problems) if problems else PASS(f"matches {SCHEMA_FILE.name}")


def guarded(fn, m):
    try:
        return fn(m)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        return FAIL([f"malformed input: {type(e).__name__} {e}"])


def run_rules(docs_tuple, d_path):
    """Every check of the older commands. Returns the results by check ID and the context."""
    D, X, F = docs_tuple
    m = Ctx(D, X, F)
    res = {cid: guarded(fn, m) for cid, fn in (("P1", p1), ("P2", p2), ("P3", p3), ("P4", p4))}
    m.blocked = any(res[k]["status"] == "FAIL" for k in BLOCKING)
    keys_ok = all(k in D for k in D_KEYS) and all(k in X for k in X_KEYS)
    later = (("P5", p5), ("P6", p6), ("P7", p7), ("P8", p8), ("P9", p9), ("P10", p10),
             ("P11", p11), ("P12", p12), ("P13", p13), ("P14", p14))
    for cid, fn in later:
        res[cid] = guarded(fn, m) if keys_ok else GAP("required keys are missing, see P4")
    res["S1"] = s1(d_path) if d_path else GAP("not written yet")
    return res, m


def run_checks(docs_tuple, d_path):
    _, X, _ = docs_tuple
    res, m = run_rules(docs_tuple, d_path)
    verdict = "BLOCKED" if m.blocked else ("PASS" if all(r["status"] == "PASS" for r in res.values()) else "ISSUES")
    counts = {"groups": len(X.get("groups", [])), "functions": len(m.fns), "flows": len(m.flow_ids),
              "assigned": sum(1 for f in m.flow_ids if m.owners.get(f)),
              "interfaces": None if m.blocked else m.a["N3"]}
    return CheckSummary(res, counts, verdict, m)


def report_lines(summary, limit=20):
    out = SC.check_lines(summary.res, CHECK_IDS, limit)
    c = summary.counts
    out.append(f"COUNTS groups {c['groups']}, functions {c['functions']}, flows {c['flows']} ({c['assigned']} assigned), "
               f"interfaces {c['interfaces'] if c['interfaces'] is not None else 'not computed'}")
    out.append(f"VERDICT {summary.verdict}")
    return out


def report_json(summary):
    return {"checks": SC.checks_json(summary.res, CHECK_IDS), "counts": summary.counts, "verdict": summary.verdict}


def finish(summary, report_path):
    print("\n".join(report_lines(summary)))
    if report_path:
        pathlib.Path(report_path).write_text(json.dumps(report_json(summary), indent=2) + "\n")
    return SC.EXIT[summary.verdict]
