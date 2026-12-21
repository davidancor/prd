#!/usr/bin/env python3
"""FFBD builder and checker. Python 3 standard library, plus jsonschema for S1. Run with `python3`, without `-I`.

  ffbd.py build --spec S.json --flows F.json --out DIR [--decomposition D.json] [--schema-root PATH] [--report PATH]
  ffbd.py check --ffbd X.json --flows F.json [--spec S.json] [--decomposition D.json] [--schema-root PATH] [--page P.md] [--report PATH]

`build` writes DIR/ffbd-v1.json, DIR/ffbd.md and DIR/ofk/<diagram>.ofk, then runs every check.
S1 reads the pinned schema copy. `--schema-root` is accepted and ignored.
Exit code: 0 PASS, 1 ISSUES, 2 BLOCKED (K1 to K4 fail), 3 refused or bad spec.
The spec format is in ../references/spec-format.md and the checks are in ../references/checks.md.
"""
import argparse
import collections
import datetime
import fnmatch
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
CHECK_IDS = [f"K{i}" for i in range(1, 16)] + ["S1"]
FILL = {"green": "#c8e6c9", "yellow": "#fff3c4", "red": "#ffcdd2"}
SEVERITY = {"green": 0, "yellow": 1, "red": 2}
REQUIRED_SPEC_KEYS = ["system_name", "produced_by", "cut_approved", "upstream", "flow_rules", "status_legend",
                      "top", "groups", "functions", "gates", "arrows"]


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def load(path):
    return json.loads(pathlib.Path(path).read_text())


def strip_close(x):
    return x[:-6] if x.endswith(".close") else x


# ---------------------------------------------------------------- model

class Adj(dict):
    """Adjacency map. A missing key reads as an empty list and is not inserted."""

    def __missing__(self, key):
        return []


class Model:
    """The FFBD JSON, plus the declarations that only the spec carries."""

    def __init__(self, ffbd, flows, spec=None, decomp=None, page_text=None):
        self.ffbd, self.spec, self.decomp, self.page_text = ffbd, spec or {}, decomp, page_text
        self.flow_ids = [e["id"] for e in flows["entries"]]
        self.funcs = {f["id"]: f for f in ffbd["functions"]}
        self.groups = [f["id"] for f in ffbd["functions"] if f.get("delves_to") is not None]
        self.leaves = [f for f in ffbd["functions"] if f.get("delves_to") is None]
        self.gates = {g["id"]: g for g in ffbd.get("logic_gates", [])}
        self.arrows = [{**a, "from": self.gate_id_of_open(a["from"]), "to": self.gate_id_of_open(a["to"])} for a in ffbd["arrows"]]
        self.top = ffbd.get("top_level_diagram_id", "F.0")
        self.sfunc = {f["id"]: f for f in self.spec.get("functions", []) + self.spec.get("groups", [])}
        self.sgate = {g["id"]: g for g in self.spec.get("gates", [])}
        self.out, self.inn = Adj(), Adj()
        for a in self.arrows:
            self.out.setdefault(a["from"], []).append(a["to"])
            self.inn.setdefault(a["to"], []).append(a["from"])
        self.kind_reasons = {}
        for a in self.spec.get("arrows", []):
            if a.get("kind_reason"):
                self.kind_reasons[(a["from"], a["to"], a.get("kind", "trigger"), a.get("label", ""))] = a["kind_reason"]
        self.home, self.inferred_homes = self._gate_homes()

    def gate_id_of_open(self, x):
        """A gate opens at its id or at <id>.open. The model reads both as the id."""
        return x[:-5] if x.endswith(".open") and x[:-5] in self.gates else x

    def gate_of(self, x):
        if x in self.gates:
            return x
        if x.endswith(".close") and x[:-6] in self.gates:
            return x[:-6]
        return None

    def is_node(self, x):
        return x in self.funcs or self.gate_of(x) is not None

    def fdiag(self, x):
        """Diagram that holds function x: a group sits in the top diagram, a leaf in its parent."""
        return self.top if x in self.groups else x.rsplit(".", 1)[0]

    def diagram_of(self, x):
        g = self.gate_of(x)
        if g:
            return self.home.get(g)
        return self.fdiag(x) if x in self.funcs else None

    def _declared_homes(self):
        """Home diagram per gate that the spec or the gate record declares."""
        homes = {}
        for gid, g in self.gates.items():
            d = self.sgate.get(gid, {}).get("diagram") or g.get("diagram")
            if d:
                homes[gid] = d
        return homes

    def _gate_homes(self):
        """The home diagram per gate, and the part of it inferred from the arrows: declared homes first, then inferred ones."""
        home = self._declared_homes()
        inferred = collections.OrderedDict()

        def nbrs(g, direction):
            res = []
            for node in (g, g + ".close"):
                if direction in ("in", "all"):
                    res += self.inn[node]
                if direction in ("out", "all"):
                    res += self.out[node]
            return [n for n in res if strip_close(n) != g]

        def vote(nodes, funcs_only):
            c = collections.Counter()
            for n in nodes:
                b = self.gate_of(n)
                if b:
                    if not funcs_only and b in home:
                        c[home[b]] += 1
                elif n in self.funcs:
                    c[self.fdiag(n)] += 1
            return c

        def unique(c):
            t = c.most_common()
            if t and (len(t) == 1 or t[0][1] > t[1][1]):
                return t[0][0]

        todo = [g for g in self.gates if g not in home]
        changed = True
        while changed and todo:
            changed = False
            for g in list(todo):
                allf = nbrs(g, "all")
                c = vote(allf, True)
                top = c.most_common(1)
                if any(n in self.groups for n in allf):
                    home[g] = self.top
                elif top and top[0][1] >= 3 and top[0][1] * 3 >= sum(c.values()) * 2:
                    home[g] = top[0][0]
                else:
                    continue
                inferred[g] = home[g]
                todo.remove(g)
                changed = True
            if changed:
                continue
            for g in list(todo):
                for direction in ("in", "all"):
                    w = unique(vote(nbrs(g, direction), False))
                    if w:
                        home[g] = w
                        inferred[g] = w
                        todo.remove(g)
                        changed = True
                        break
                if changed:
                    break
        return home, inferred

    def declared(self, fid, key):
        return bool(self.sfunc.get(fid, {}).get(key))

    def kind_reason(self, a):
        return self.kind_reasons.get((a["from"], a["to"], a["kind"], a.get("label", "")))

    def diagrams(self):
        return [self.top] + sorted(self.groups, key=natkey)

    def refs(self, f, which):
        return [r["ref"] for r in f.get(which, []) if r.get("kind") == "data_flow"]

    def occurrences(self):
        occ = collections.defaultdict(list)
        for f in self.ffbd["functions"]:
            for r in self.refs(f, "inputs"):
                occ[r].append((f["id"], "in"))
            for r in self.refs(f, "outputs"):
                occ[r].append((f["id"], "out"))
        return occ

    def direct_pairs(self):
        """Flows with a function at both ends, from the JSON (one output, one input) and the spec."""
        pairs = {}
        for flow, o in self.occurrences().items():
            outs = [f for f, io in o if io == "out"]
            ins = [f for f, io in o if io == "in"]
            if len(outs) == 1 and len(ins) == 1 and outs[0] != ins[0]:
                pairs[flow] = (outs[0], ins[0])
        for d in self.spec.get("direct_flows", []):
            pairs[d["flow"]] = (d["from"], d["to"])
        return pairs


# ---------------------------------------------------------------- checks

PASS, FAIL, GAP = SC.pass_result, SC.fail_result, SC.gap_result


def verdict_of(items, note=""):
    return FAIL(SC.uniq(items), note) if items else PASS()


def k1(m):
    if m.decomp is None:
        return GAP("no --decomposition")
    clusters = m.decomp.get("level_1_clusters", [])
    ents = {}
    for c in clusters:
        for e in c.get("entities", []):
            i, _, name = e.partition(" ")
            ents[i] = name
    cl = {c["cluster_id"]: c["name"] for c in clusters}
    ref = {}
    for fid in m.funcs:
        ref[fid] = m.sfunc.get(fid, {}).get("decomp_ref") or "C" + fid[2:]
    owners = collections.defaultdict(list)
    for fid, r in ref.items():
        owners[r].append(fid)
    items = []
    for i, name in ents.items():
        o = owners.get(i, [])
        if not o:
            items.append(f"{i} has no function")
        elif len(o) > 1:
            items.append(f"{i} maps to {', '.join(o)}")
        elif m.funcs[o[0]]["name"] != name:
            items.append(f"{i} name differs from {o[0]}")
    for i, name in cl.items():
        o = owners.get(i, [])
        if not o:
            items.append(f"{i} has no group")
        elif len(o) > 1:
            items.append(f"{i} maps to {', '.join(o)}")
        elif m.funcs[o[0]]["name"] != name:
            items.append(f"{i} name differs from {o[0]}")
    for fid, r in ref.items():
        if r not in ents and r not in cl:
            items.append(f"{fid} has no decomposition entity")
    for f in m.leaves:
        if m.sfunc:
            assigned = m.sfunc.get(f["id"], {}).get("flows")
        else:
            assigned = f.get("inputs") or f.get("outputs")
        if not assigned:
            items.append(f"{f['id']} has no flow assignment")
    return verdict_of(items)


def k2(m):
    items = []
    occ = m.occurrences()
    for fl in m.flow_ids:
        o = occ.get(fl, [])
        funcs = {f for f, _ in o}
        if len(funcs) == 1 and len(o) == 1:
            continue
        if len(funcs) == 2 and len(o) == 2 and {io for _, io in o} == {"in", "out"}:
            continue
        items.append(f"{fl} is in no function" if not o else f"{fl} is in {len(funcs)} functions")
    if m.spec.get("functions"):
        owners = collections.defaultdict(list)
        for f in m.spec["functions"]:
            for fl in f.get("flows", []):
                owners[fl].append(f["id"])
        direct = collections.Counter(d["flow"] for d in m.spec.get("direct_flows", []))
        pairs = {d["flow"]: (d["from"], d["to"]) for d in m.spec.get("direct_flows", [])}
        for fl in m.flow_ids:
            o = owners.get(fl, [])
            if direct[fl] > 1:
                items.append(f"{fl} is in direct_flows twice")
            elif fl in pairs:
                if len(o) > 1 or (o and o[0] not in pairs[fl]):
                    items.append(f"{fl} is a direct flow listed by {', '.join(o)}")
            elif len(o) != 1:
                items.append(f"{fl} is listed by {len(o)} functions in the spec")
    return verdict_of(items)


def k3(m):
    known, items = set(m.flow_ids), []
    for f in m.ffbd["functions"]:
        for fl in m.refs(f, "inputs") + m.refs(f, "outputs"):
            if fl not in known:
                items.append(f"{f['id']} names {fl}")
    for f in m.spec.get("functions", []):
        for fl in f.get("flows", []):
            if fl not in known:
                items.append(f"{f['id']} names {fl}")
    for d in m.spec.get("direct_flows", []):
        if d["flow"] not in known:
            items.append(f"direct_flows names {d['flow']}")
    return verdict_of(items)


def k4(m):
    items = []
    for a in m.arrows:
        for x in (a["from"], a["to"]):
            if not m.is_node(x):
                items.append(x)
    return verdict_of(items)


def k5(m):
    items = []
    for fid in m.funcs:
        if not m.inn[fid] and not m.declared(fid, "entry"):
            items.append(f"{fid} no entry")
        if not m.out[fid] and not m.declared(fid, "exit"):
            items.append(f"{fid} no exit")
    return verdict_of(items)


def k6(m):
    """A gate must be drawn. `router_reason` excuses only a missing close."""
    items = []
    for gid in m.gates:
        router = bool(m.sgate.get(gid, {}).get("router_reason"))
        op = gid in m.inn or gid in m.out
        cl = gid + ".close" in m.inn or gid + ".close" in m.out
        if not op and not cl:
            items.append(f"{gid} undrawn")
        elif op and not cl and not router:
            items.append(f"{gid} unclosed")
        elif cl and not op:
            items.append(f"{gid} unopened")
    return verdict_of(items)


def k7(m):
    items = []
    for gid, g in m.gates.items():
        if g["kind"] == "IT" and not (g.get("termination") or "").strip():
            items.append(f"{gid} no termination")
        elif g["kind"] in ("OR", "AND") and not (g.get("guard") or "").strip():
            items.append(f"{gid} no guard")
    return verdict_of(items)


def sccs(adj, nodes):
    """Kosaraju, iterative."""
    seen, order = set(), []
    for s in nodes:
        if s in seen:
            continue
        seen.add(s)
        stack = [(s, iter(adj[s]))]
        while stack:
            n, it = stack[-1]
            for y in it:
                if y not in seen:
                    seen.add(y)
                    stack.append((y, iter(adj[y])))
                    break
            else:
                order.append(n)
                stack.pop()
    radj = collections.defaultdict(list)
    for a in nodes:
        for b in adj[a]:
            radj[b].append(a)
    comp, res = {}, []
    for s in reversed(order):
        if s in comp:
            continue
        group, todo = [], [s]
        comp[s] = len(res)
        while todo:
            n = todo.pop()
            group.append(n)
            for y in radj[n]:
                if y not in comp:
                    comp[y] = len(res)
                    todo.append(y)
        res.append(group)
    return res


def k8(m):
    def is_it(n):
        g = m.gate_of(n)
        return bool(g) and m.gates[g]["kind"] == "IT"

    adj = collections.defaultdict(list)
    nodes = []
    for a in m.arrows:
        if is_it(a["from"]) or is_it(a["to"]):
            continue
        adj[a["from"]].append(a["to"])
        for x in (a["from"], a["to"]):
            if x not in nodes:
                nodes.append(x)
    items = []
    for comp in sccs(adj, nodes):
        if len(comp) > 1 or comp[0] in adj[comp[0]]:
            names = sorted(comp, key=natkey)
            items.append("{" + ", ".join(names[:6]) + (f" +{len(names) - 6} more" if len(names) > 6 else "") + "}")
    return verdict_of(items)


def group_of(m, x):
    """Group that owns node x, or None for a top-level gate or an unknown node."""
    if x in m.funcs:
        return x if x in m.groups else m.fdiag(x)
    g = m.gate_of(x)
    if g:
        d = m.home.get(g)
        return None if d in (None, m.top) else d
    return None


def k9(m):
    top = m.top
    adj = collections.defaultdict(set)
    for a in m.arrows:
        if m.diagram_of(a["from"]) == top and m.diagram_of(a["to"]) == top:
            adj[a["from"]].add(a["to"])

    def reach(src):
        seen, todo, out = set(), [src], set()
        while todo:
            x = todo.pop()
            for y in adj[x]:
                if y in seen:
                    continue
                seen.add(y)
                if y in m.groups:
                    out.add(y)
                else:
                    todo.append(y)
        return out

    toplinks = {(a, b) for a in m.groups for b in reach(a) if a != b}
    low = collections.defaultdict(set)
    for a in m.arrows:
        if m.diagram_of(a["from"]) == top and m.diagram_of(a["to"]) == top:
            continue
        ga, gb = group_of(m, a["from"]), group_of(m, a["to"])
        if ga and gb and ga != gb:
            low[(ga, gb)].add(a.get("label", ""))
    below = sorted((k for k in low if k not in toplinks), key=lambda k: (natkey(k[0]), natkey(k[1])))
    above = sorted((k for k in toplinks if k not in low), key=lambda k: (natkey(k[0]), natkey(k[1])))
    items = [f"below only {a}->{b}" for a, b in below] + [f"top only {a}->{b}" for a, b in above]
    return FAIL(items, f"{len(below)} below only, {len(above)} top only") if items else PASS()


def k10(m):
    items = []
    for fl, (a, b) in sorted(m.direct_pairs().items(), key=lambda kv: natkey(kv[0])):
        seen, todo = {a}, [a]
        while todo:
            x = todo.pop()
            for y in m.out[x]:
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
        if b not in seen:
            items.append(f"{fl} {a}->{b}")
    return verdict_of(items)


def k11(m):
    items = []
    for x in m.funcs:
        if len(m.out[x]) > 1 and not m.declared(x, "multi_exit_reason"):
            items.append(f"{x} ({len(m.out[x])} exits)")
    return verdict_of(items)


def k12(m):
    items = []
    for f in m.leaves:
        fid = f["id"]
        two = len(m.sfunc.get(fid, {}).get("performers", [])) >= 2
        orname = " or " in f["name"].lower()
        if not (two or orname):
            continue
        split = m.sfunc.get(fid, {}).get("split_gate")
        gated = split in m.inn[fid] and m.gates.get(split, {}).get("kind") in ("OR", "AND")
        if not gated:
            items.append(f"{fid} {'two performers' if two else 'or in name'}, no split_gate in front")
    return verdict_of(items)


def k13(m):
    items = [f"{a['from']}->{a['to']}" for a in m.arrows if a["kind"] == "precedes" and not m.kind_reason(a)]
    return verdict_of(items)


def k14(m):
    attached = collections.defaultdict(set)
    items = []
    for f in m.ffbd["functions"]:
        for c in f.get("source_cc", []):
            attached[c].add(f["id"])
            if f["id"] in m.groups:
                items.append(f"{c} attaches to group {f['id']}")
    for c in m.spec.get("cross_cutting", []):
        for t in c.get("attaches", []):
            attached[c["id"]].add(t)
            if t in m.groups:
                items.append(f"{c['id']} attaches to group {t}")
            elif t not in m.funcs:
                items.append(f"{c['id']} attaches to unknown {t}")
    for c in m.ffbd.get("cross_cutting_pervasive", []):
        if not attached[c["id"]]:
            items.append(c["id"])
    return verdict_of(items)


def k15(m):
    if m.decomp is None:
        return GAP("no --decomposition")
    status = m.decomp.get("_phase_status")
    quote = (m.spec.get("cut_approval_quote") or "").strip()
    if m.spec.get("cut_approved") is True and not quote:
        return FAIL(["cut_approved is true and cut_approval_quote is empty"])
    if status == "complete" or (m.spec.get("cut_approved") is True and quote):
        return PASS("cut approved")
    if m.page_text and re.search(r"^Cut approved: no\b", m.page_text, re.M):
        return PASS("cut not approved, and the page says so")
    return FAIL([f"cut not approved (decomposition _phase_status is {status}) and the page does not say so"])


def s1(m, ffbd_path):
    """S1: the file against the pinned schema copy, in the view of FFBD.S1. Without jsonschema it is a GAP."""
    try:
        jsonschema = jsonschema_module()
        schema = SC.zod_view(json.loads(SCHEMA_FILE.read_text()))
    except (SC.BadInput, OSError, ValueError) as e:
        return GAP(str(e))
    validator = jsonschema.validators.validator_for(schema)(schema)
    errors = sorted(validator.iter_errors(load(ffbd_path)), key=lambda e: ([str(p) for p in e.absolute_path], e.message))
    if not errors:
        return PASS(f"matches {SCHEMA_FILE.name}")
    return FAIL([f"/{'/'.join(str(p) for p in e.absolute_path)} {e.message[:160]}" for e in errors])


def run_checks(m, ffbd_path):
    res = {}
    for cid, fn in [("K1", k1), ("K2", k2), ("K3", k3), ("K4", k4), ("K5", k5), ("K6", k6), ("K7", k7), ("K8", k8),
                    ("K9", k9), ("K10", k10), ("K11", k11), ("K12", k12), ("K13", k13), ("K14", k14), ("K15", k15)]:
        res[cid] = fn(m)
    res["S1"] = s1(m, ffbd_path)
    flows_used = {r for f in m.ffbd["functions"] for r in m.refs(f, "inputs") + m.refs(f, "outputs")}
    kinds = collections.Counter(a["kind"] for a in m.arrows)
    gkinds = collections.Counter(g["kind"] for g in m.gates.values())
    counts = {"diagrams": len(m.diagrams()), "groups": len(m.groups), "leaves": len(m.leaves), "arrows": dict(kinds),
              "arrows_total": len(m.arrows), "gates": dict(sorted(gkinds.items())), "gates_total": len(m.gates),
              "flows_used": len(flows_used & set(m.flow_ids)), "flows_total": len(m.flow_ids)}
    blocked = any(res[k]["status"] == "FAIL" for k in ("K1", "K2", "K3", "K4"))
    if blocked:
        verdict = "BLOCKED"
    elif all(r["status"] == "PASS" for r in res.values()):
        verdict = "PASS"
    else:
        verdict = "ISSUES"
    return res, counts, verdict


def report_lines(res, counts, verdict, limit=20):
    out = SC.check_lines(res, CHECK_IDS, limit)
    c = counts
    ak = ", ".join(f"{k} {v}" for k, v in sorted(c["arrows"].items()))
    gk = ", ".join(f"{k} {v}" for k, v in c["gates"].items())
    out.append(f"COUNTS diagrams {c['diagrams']}, groups {c['groups']}, leaves {c['leaves']}, "
               f"arrows {c['arrows_total']} ({ak}), gates {c['gates_total']} ({gk}), flows used {c['flows_used']} of {c['flows_total']}")
    out.append(f"VERDICT {verdict}")
    return out


def report_json(res, counts, verdict):
    return {"checks": SC.checks_json(res, CHECK_IDS), "counts": counts, "verdict": verdict}



def finish(res, counts, verdict, report_path):
    print("\n".join(report_lines(res, counts, verdict)))
    if report_path:
        pathlib.Path(report_path).write_text(json.dumps(report_json(res, counts, verdict), indent=2) + "\n")
    return SC.EXIT[verdict]


# ---------------------------------------------------------------- build

def validate_spec(spec):
    errs = [f"spec key missing: {k}" for k in REQUIRED_SPEC_KEYS if k not in spec]
    if errs:
        return errs
    ids = [x["id"] for x in spec["groups"] + spec["functions"]]
    errs += [f"duplicate id {i}" for i, n in collections.Counter(ids).items() if n > 1]
    for f in spec["groups"] + spec["functions"]:
        for k in ("id", "name", "decomp_ref"):
            if not f.get(k):
                errs.append(f"{f.get('id', '?')}: {k} missing")
    for f in spec["functions"]:
        if f.get("status") not in FILL:
            errs.append(f"{f['id']}: status must be green, yellow or red")
        elif f["status"] != "green" and not f.get("status_reason"):
            errs.append(f"{f['id']}: status_reason is required for {f['status']}")
        if f["id"].rsplit(".", 1)[0] not in [g["id"] for g in spec["groups"]]:
            errs.append(f"{f['id']}: no group {f['id'].rsplit('.', 1)[0]}")
    for g in spec["gates"]:
        if g.get("kind") not in ("OR", "AND", "IT") or not g.get("diagram"):
            errs.append(f"gate {g.get('id', '?')}: kind and diagram are required")
    for a in spec["arrows"]:
        if not a.get("from") or not a.get("to") or a.get("kind", "trigger") not in ("trigger", "precedes"):
            errs.append(f"arrow {a.get('from')}->{a.get('to')}: from, to and a kind of trigger or precedes are required")
    return errs


def flow_io(spec, flows, fn):
    """Inputs and outputs of one function, by the flow rules in the spec."""
    rules = spec["flow_rules"]
    sf, tf = rules.get("source_field", "source"), rules.get("sink_field", "sink")
    store, ext = rules["store_process"], rules["external_prefix"]
    proc = store.split(".")[0] + "."
    by_id = {e["id"]: e for e in flows["entries"]}
    direct = {d["flow"]: (d["from"], d["to"]) for d in spec.get("direct_flows", [])}
    ins, outs = [], []
    for fl in fn.get("flows", []):
        if fl in direct or fl not in by_id:
            continue
        s, t = by_id[fl][sf], by_id[fl][tf]
        if t == store:
            (ins if s.startswith(ext) else outs).append(fl)
        elif s == store:
            (ins if t.startswith(proc) else outs).append(fl)
        elif s.startswith(ext):
            ins.append(fl)
        else:
            outs.append(fl)
    for fl, (a, b) in direct.items():
        if a == fn["id"]:
            outs.append(fl)
        if b == fn["id"]:
            ins.append(fl)
    return sorted(set(ins), key=natkey), sorted(set(outs), key=natkey)


def make_artifact(spec, flows, out_dir):
    attach = collections.defaultdict(list)
    for c in spec.get("cross_cutting", []):
        for t in c.get("attaches", []):
            attach[t].append(c["id"])
    functions = []
    for g in spec["groups"]:
        kids = [f for f in spec["functions"] if f["id"].rsplit(".", 1)[0] == g["id"]]
        worst = max((f["status"] for f in kids), key=SEVERITY.get, default="green")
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
    gates = []
    for g in spec["gates"]:
        rec = {"id": g["id"], "kind": g["kind"], "open_pos": g.get("open_pos", "node " + g["id"]),
               "close_pos": g.get("close_pos", "node " + g["id"] + ".close"), "purpose": g.get("purpose", "")}
        for k in ("guard", "termination"):
            if k in g:
                rec[k] = g[k]
        gates.append(rec)
    up = spec["upstream"]
    top = spec["top"]
    return {
        "_schema": "module-3.ffbd.v1",
        "_output_path": str(out_dir / "ffbd-v1.json"),
        "_upstream_refs": {"scope_tree": up.get("scope_tree", ""), "context_diagram": up.get("context_diagram", ""),
                           "data_flows": up.get("data_flows", ""), "ffbd_top_level": f"{top['id']} in this file"},
        "produced_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        "produced_by": spec["produced_by"], "system_name": spec["system_name"], "top_level_diagram_id": top["id"],
        "functions": functions,
        "arrows": [{"from": a["from"], "to": a["to"], "kind": a.get("kind", "trigger"),
                    **({"label": a["label"]} if a.get("label") else {})} for a in spec["arrows"]],
        "logic_gates": gates, "data_blocks": spec.get("data_blocks", []),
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
            out.append(f"{oid(x)} = {q(x + ' ' + m.funcs[x]['name'])} [{FILL.get(m.funcs[x].get('uncertainty'), '#eeeeee')}]")
    for a in edges:
        lab = a.get("label", "")
        lab = ("starts: " + lab if lab else "starts") if a["kind"] == "trigger" else lab
        out.append(f"{oid(a['from'])} -> {oid(a['to'])}" + (f" : {q(lab)}" if lab else ""))
    return "\n".join(out) + "\n"


def titles(m, spec):
    t = {m.top: f"{m.top} {spec['top']['title']}"}
    for g in m.groups:
        t[g] = f"{g} {m.funcs[g]['name']}"
    return t


def diagram_section(m, diag, title):
    """The markdown lines of one diagram: its heading, Mermaid block, gate table and function table."""
    L = []
    A = L.append
    A(f"## {title}\n")
    mm, nodes, edges = mermaid(m, diag)
    if not edges:
        A("No arrows are drawn in this diagram.\n")
    else:
        A("```mermaid\n" + mm + "\n```\n")
    gs = [g for g in m.gates.values() if m.home.get(g["id"]) == diag]
    if gs:
        A("| Gate | Kind | Condition | Purpose |")
        A("|---|---|---|---|")
        for g in gs:
            A(f"| {g['id']} | {g['kind']} | {g.get('guard') or g.get('termination') or ''} | {g.get('purpose', '')} |")
        A("")
    if diag != m.top:
        A("| Function | Use cases | Inputs | Outputs |")
        A("|---|---|---|---|")
        for f in m.leaves:
            if f["id"].rsplit(".", 1)[0] == diag:
                A(f"| {f['id']} {f['name']} | {f.get('source_uc', '')} | {', '.join(m.refs(f, 'inputs')) or 'none'} | "
                  f"{', '.join(m.refs(f, 'outputs')) or 'none'} |")
        A("")
    return L


def write_page(m, spec, res, counts, verdict, out_dir, built):
    L, A = [], None
    A = L.append
    ttl = titles(m, spec)
    A(f"# FFBD for {spec['system_name']}\n")
    A(f"Built {built} by `scripts/ffbd.py build`. Data file: `ffbd-v1.json`. OpenFlowKit files: `ofk/<diagram>.ofk`.\n")
    A(cut_status_line(spec) + "\n")
    A("## How to read it\n")
    A("- A box is one function. A group such as `F.4` holds functions such as `F.4.2`.")
    A("- A thin arrow is `precedes`, the next function starts some time later. A thick arrow is `trigger`, it starts at once.")
    A("- A circle is a gate and shows its id. AND runs every branch. OR runs one branch. IT repeats the part between its open and close circles.")
    A("- A dashed box belongs to another diagram.")
    for k in ("green", "yellow", "red"):
        A(f"- {k.capitalize()}: {spec['status_legend'].get(k, '')}")
    A("")
    A("## Checks\n")
    A("| Check | Result | Items |")
    A("|---|---|---|")
    for cid in CHECK_IDS:
        r = res[cid]
        detail = r.get("detail") or r.get("reason") or ""
        if r["status"] == "FAIL":
            detail = f"{len(r['items'])}" + (f" ({r['note']})" if r.get("note") else "")
        A(f"| {cid} | {r['status']} | {detail} |")
    c = counts
    A(f"\nVerdict: {verdict}. Diagrams {c['diagrams']}, groups {c['groups']}, leaves {c['leaves']}, arrows {c['arrows_total']}, "
      f"gates {c['gates_total']}, flows used {c['flows_used']} of {c['flows_total']}.\n")
    for diag in m.diagrams():
        L += diagram_section(m, diag, ttl[diag])
    A("## Findings\n")
    shown = False
    for cid in CHECK_IDS:
        r = res[cid]
        if r["status"] == "FAIL":
            shown = True
            A(f"### {cid}, {len(r['items'])} items\n")
            for it in r["items"][:50]:
                A(f"- {it}")
            if len(r["items"]) > 50:
                A(f"- and {len(r['items']) - 50} more")
            A("")
    if not shown:
        A("No check failed.\n")
    multi = [x for x in m.funcs if len(m.out[x]) > 1]
    if multi:
        A("## Functions with more than one exit\n")
        A("| Function | Exits | Declared reason |")
        A("|---|---|---|")
        for x in multi:
            A(f"| {x} {m.funcs[x]['name']} | {', '.join(m.out[x])} | {m.sfunc.get(x, {}).get('multi_exit_reason', 'none')} |")
        A("")
    cc = m.ffbd.get("cross_cutting_pervasive", [])
    if cc:
        att = {c["id"]: c.get("attaches", []) for c in spec.get("cross_cutting", [])}
        A("## Functions that apply everywhere\n")
        A("| Id | Function | Applies to | Attached to |")
        A("|---|---|---|---|")
        for c in cc:
            A(f"| {c['id']} | {c['name']} | {c['applies_to']} | {len(att.get(c['id'], []))} functions |")
        A("")
    (out_dir / "ffbd.md").write_text("\n".join(L) + "\n")


def cmd_build(args):
    out_dir = pathlib.Path(args.out)
    if (out_dir / "ffbd-v1.json").exists():
        print(f"refused: {out_dir / 'ffbd-v1.json'} already exists. Use a fresh folder.", file=sys.stderr)
        return 3
    spec, flows = load(args.spec), load(args.flows)
    decomp = load(args.decomposition) if args.decomposition else None
    errs = validate_spec(spec)
    if errs:
        print("spec errors:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 3
    art = make_artifact(spec, flows, out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir.parent) as staged:
        os.chmod(staged, 0o755)
        staging = pathlib.Path(staged)
        ffbd_path = staging / "ffbd-v1.json"
        ffbd_path.write_text(json.dumps(art, indent=2) + "\n")
        m = Model(art, flows, spec, decomp, page_text=cut_status_line(spec))
        res, counts, verdict = run_checks(m, ffbd_path)
        built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        write_page(m, spec, res, counts, verdict, staging, built)
        ttl = titles(m, spec)
        (staging / "ofk").mkdir()
        wrote = ["ffbd-v1.json", "ffbd.md"]
        for diag in m.diagrams():
            if nodes_and_edges(m, diag)[1]:
                (staging / "ofk" / f"{diag}.ofk").write_text(ofk(m, diag, ttl[diag]))
                wrote.append(f"ofk/{diag}.ofk")
        shutil.copytree(staging, out_dir, dirs_exist_ok=True)
    print(f"wrote {len(wrote)} files in {out_dir}: " + ", ".join(wrote))
    return finish(res, counts, verdict, args.report)


def cmd_check(args):
    ffbd_path = pathlib.Path(args.ffbd)
    ffbd, flows = load(ffbd_path), load(args.flows)
    spec = load(args.spec) if args.spec else None
    decomp = load(args.decomposition) if args.decomposition else None
    page = pathlib.Path(args.page) if args.page else ffbd_path.parent / "ffbd.md"
    page_text = page.read_text() if page.exists() else None
    m = Model(ffbd, flows, spec, decomp, page_text)
    res, counts, verdict = run_checks(m, ffbd_path)
    if m.inferred_homes:
        print("note: no declared diagram for gates " + ", ".join(f"{g} ({d})" for g, d in m.inferred_homes.items())
              + ". Inferred from the arrows. Pass --spec to use declared diagrams.", file=sys.stderr)
    return finish(res, counts, verdict, args.report)


def cmd_init(args):
    out = pathlib.Path(args.out)
    if out.exists():
        print(f"refused: {out} already exists.", file=sys.stderr)
        return 3
    d = load(args.functions)
    if d.get("_schema") != "prd.decomposition-functions.v1":
        print(f"BLOCKED: {args.functions} is not a prd.decomposition-functions.v1 file. Run the decomposition skill.",
              file=sys.stderr)
        return 2

    def fid(c):
        return "F." + c[1:]

    rules = d.get("flow_rules", {})
    up = dict(d.get("upstream", {}))
    if args.decomposition:
        up["decomposition"] = args.decomposition
        up.setdefault("scope_tree", args.decomposition)
    up.setdefault("context_diagram", "")
    path = d.get("path_order", [])
    spec = {
        "system_name": d["system_name"],
        "produced_by": "",
        "cut_approved": bool(d.get("cut_approved")),
        "cut_approval_quote": d.get("cut_approval_quote") or "",
        "upstream": up,
        "flow_rules": {"source_field": "source", "sink_field": "sink",
                       "store_process": rules.get("hub_process", rules.get("store_process", "")),
                       "external_prefix": rules.get("external_prefix", "EXT")},
        "status_legend": {"green": "", "yellow": "", "red": ""},
        "top": {"id": "F.0", "title": ""},
        "groups": [{"id": fid(g["id"]), "name": g["name"], "decomp_ref": g["id"]} for g in d["groups"]],
        "functions": [{"id": fid(f["id"]), "name": f["name"], "decomp_ref": f["id"],
                       "use_cases": [str(u) for u in f["use_cases"]], "flows": f["flows"]} for f in d["functions"]],
        "direct_flows": [{"flow": x["flow"], "from": fid(x["from"]), "to": fid(x["to"])} for x in d.get("direct_flows", [])],
        "gates": [],
        "arrows": [{"from": fid(a), "to": fid(b), "kind": "trigger", "label": ""} for a, b in zip(path, path[1:])],
        "cross_cutting": [],
        "data_blocks": [],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"wrote {out}: {len(spec['groups'])} groups, {len(spec['functions'])} functions, "
          f"{len(spec['direct_flows'])} direct flows, {len(spec['arrows'])} F.0 path arrows.")
    lb = d.get("loop_back")
    if lb:
        print(f"todo: loop back {fid(lb['from'])} to {fid(lb['to'])} needs an IT gate pair on F.0.")
    print("todo: status, gates, group diagram arrows, performers, cross_cutting, status_legend, top.title.")
    return 0


# ---------------------------------------------------------------- the stage contract
#
# The form prd:change runs, defined in ../../change/references/stage-contract.md. Exit code 0 pass, 1 fail, 2 bad input.
# Run it without -I, so that the jsonschema module can load. This text is a comment, so `ffbd.py -h` stays as it was.
#
#   ffbd.py check --copy C --report R.json --upstream data-flows=D --upstream decomposition=P [--spec S.json] [--page P.md]
#   ffbd.py apply --manifest M.json --cr CR-n --records R.json --out-dir DIR
#   ffbd.py draw  --copy C --out ffbd-<YYYYMMDDTHHMMSSZ>.openflow.json

SCHEMA_FILE = HERE.parent / "references" / "ffbd-v1.schema.json"
SCHEMA_SOURCE = "skills/ffbd/references/ffbd-v1.schema.json"
C1V_COMMIT = "cfa37cd7"
CHECK_FLAGS = [("--spec", {"default": None, "help": "the FFBD spec, for the declarations the JSON cannot hold"}),
               ("--page", {"default": None, "help": "ffbd.md, for the line `Cut approved: no`"})]
FUNCTION_ID = re.compile(r"^F(\.\d+)+$")
RECORD_ID = r"^(F(\.\d+)+|(AND|OR|IT)\.\d+|CC\.\d+|DB\..+|ARW\..+|EFF\.ffbd\..+)$"  # the live merge targets of this stage
RECORD_KINDS = ((FUNCTION_ID, "functions"), (re.compile(r"^(AND|OR|IT)\.\d+$"), "logic_gates"), (re.compile(r"^CC\.\d+$"), "cross_cutting_pervasive"),
                (re.compile(r"^DB\."), "data_blocks"), (re.compile(r"^ARW\."), "arrows"))
PER_RECORD = ("K5", "K11", "K12")  # Every item of these starts with a function ID. The other checks name other things too.
CONTRACT_CHECKS = [("K1", k1), ("K2", k2), ("K3", k3), ("K4", k4), ("K5", k5), ("K6", k6), ("K7", k7), ("K8", k8),
                   ("K9", k9), ("K10", k10), ("K11", k11), ("K12", k12), ("K13", k13), ("K14", k14), ("K15", k15)]


def jsonschema_module():
    try:
        import jsonschema
    except Exception as e:  # A broken install fails with more than ImportError, so catch all.
        raise SC.BadInput(f"the jsonschema module is missing ({type(e).__name__}: {e})")
    return jsonschema


def read_input(path, flag, parse):
    if path is None:
        return None
    try:
        with open(path) as f:
            return json.load(f) if parse else f.read()
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"{flag} {path} cannot be read: {e}")


def upstream_doc(args, stage, pattern):
    if stage not in args.upstream:
        raise SC.BadInput(f"the check needs --upstream {stage}=<copy>")
    return SC.one_doc(SC.copy_docs(args.upstream[stage]), pattern)


def readable(ffbd):
    """The copy without the records the checks cannot index. The S1 rule reports each record this drops."""
    def keep(items, *keys):
        if not isinstance(items, list):
            return []
        return [x for x in items if isinstance(x, dict) and all(isinstance(x.get(k), str) for k in keys)]
    return {**ffbd, "functions": keep(ffbd.get("functions"), "id", "name"),
            "arrows": keep(ffbd.get("arrows"), "from", "to", "kind"),
            "logic_gates": keep(ffbd.get("logic_gates"), "id", "kind")}


def k13_contract(m, have_spec):
    """kind_reason lives only in the spec, so a precedes arrow cannot be judged without it."""
    if not have_spec and any(a["kind"] == "precedes" for a in m.arrows):
        return GAP("needs --spec: kind_reason is held only in the spec")
    return k13(m)


def k15_contract(m, have_spec):
    """Approval of the cut is in the spec or on the page, unless the decomposition says it is complete."""
    status = m.decomp.get("_phase_status")
    if not have_spec and m.page_text is None and status != "complete":
        return GAP(f"needs --spec or --page: decomposition _phase_status is {status}")
    return k15(m)


def schema_rules(report, doc, jsonschema):
    with open(SCHEMA_FILE) as f:
        schema = SC.zod_view(json.load(f))
    report.source(SCHEMA_SOURCE, C1V_COMMIT, SC.sha256_bytes(SCHEMA_FILE))
    validator = jsonschema.validators.validator_for(schema)(schema)
    records, root = [], []
    for e in validator.iter_errors(doc):
        path = list(e.absolute_path)
        fn = doc["functions"][path[1]] if len(path) > 1 and path[0] == "functions" and isinstance(path[1], int) else None
        if isinstance(fn, dict) and isinstance(fn.get("id"), str):
            records.append(fn["id"])
        else:
            root.append(f"/{'/'.join(str(p) for p in path)} {e.message[:160]}")
    report.per_record("FFBD.S1", "FFBD.S1", SC.uniq(records))
    report.rule("FFBD.S1.root", "FFBD.S1.root", "stage", SC.uniq(root))


# ---------------------------------------------------------------- the G-1 rules
#
# Each G-1 row of the guide recon (section ffbd) is one rule below, reported under its own row ID, such as FFBD.R20.
# G1_ROWS holds the class each rule is reported in. The guide_row of a rule is its ID. G1_RULES holds the rules in row order.
# A rule that reads a c1v schema takes it from the pinned file in references/. Its keep spec names the properties of that schema
# the rule judges, so a row about one field never fails on another. The rules test c1v field names and never read the spec.
# The rows that have no rule, and why, are in references/checks.md.

REFS = HERE.parent / "references"
PHASE_SLUGS = {"0a": "phase-0a-ingest-m2-handoff", "6": "phase-6-shortcuts-reference-blocks", "11": "phase-11-ffbd-to-decision-matrix"}
ENGINE_FILE = REFS / "m3-ffbd.json"
ENGINE_SOURCE = "skills/ffbd/references/m3-ffbd.json"
GATE_ID = re.compile(r"^(OR|AND|IT)\.\d+$")
G1_ROWS = {
    "FFBD.R01": "stage",
    "FFBD.R02": "stage",
    "FFBD.R03": "stage",
    "FFBD.R04": "stage",
    "FFBD.R05": "stage",
    "FFBD.R06": "stage",
    "FFBD.R07": "stage",
    "FFBD.R08": "record",
    "FFBD.R09": "record",
    "FFBD.R10": "record",
    "FFBD.R11": "record",
    "FFBD.R12": "record",
    "FFBD.R13": "record",
    "FFBD.R14": "record",
    "FFBD.R15": "record",
    "FFBD.R16": "record",
    "FFBD.R17": "record",
    "FFBD.R18": "record",
    "FFBD.R19": "stage",
    "FFBD.R20": "record",
    "FFBD.R21": "record",
    "FFBD.R22": "record",
    "FFBD.R23": "record",
    "FFBD.R24": "record",
    "FFBD.R25": "stage",
    "FFBD.R26": "stage",
    "FFBD.R27": "stage",
    "FFBD.R28": "record",
    "FFBD.R40": "stage",
    "FFBD.R41": "stage",
    "FFBD.R42": "stage",
    "FFBD.R43": "record",
    "FFBD.R44": "record",
    "FFBD.R45": "record",
    "FFBD.R46": "record",
    "FFBD.R47": "record",
    "FFBD.R48": "record",
    "FFBD.R49": "record",
    "FFBD.R50": "record",
    "FFBD.R51": "record",
    "FFBD.R52": "record",
    "FFBD.R53": "record",
    "FFBD.R54": "record",
    "FFBD.R55": "record",
    "FFBD.R56": "stage",
    "FFBD.R57": "record",
    "FFBD.R58": "record",
    "FFBD.R59": "stage",
    "FFBD.R60": "stage",
    "FFBD.R61": "stage",
    "FFBD.R62": "stage",
    "FFBD.R63": "record",
    "FFBD.R64": "record",
    "FFBD.R65": "record",
    "FFBD.R66": "record",
    "FFBD.R67": "record",
    "FFBD.R68": "stage",
    "FFBD.R69": "stage",
    "FFBD.R70": "stage",
    "FFBD.R71": "stage",
    "FFBD.R72": "stage",
    "FFBD.R73": "stage",
    "FFBD.R74": "stage",
    "FFBD.R75": "stage",
    "FFBD.R76": "record",
    "FFBD.R77": "record",
    "FFBD.R78": "record",
    "FFBD.R79": "record",
    "FFBD.R80": "record",
    "FFBD.R81": "record",
    "FFBD.R82": "record",
    "FFBD.R83": "record",
    "FFBD.R84": "record",
    "FFBD.R85": "record",
    "FFBD.R86": "record",
    "FFBD.R87": "stage",
    "FFBD.R88": "stage",
    "FFBD.R89": "record",
    "FFBD.R90": "record",
    "FFBD.R91": "record",
    "FFBD.R92": "record",
    "FFBD.R93": "record",
    "FFBD.R94": "record",
    "FFBD.R95": "record",
    "FFBD.R96": "record",
    "FFBD.R97": "record",
    "FFBD.R98": "stage",
    "FFBD.R99": "stage",
    "FFBD.R100": "stage",
    "FFBD.R101": "stage",
    "FFBD.R102": "stage",
    "FFBD.R103": "stage",
    "FFBD.R104": "stage",
    "FFBD.R105": "stage",
    "FFBD.R106": "stage",
    "FFBD.R107": "stage",
    "FFBD.R108": "stage",
    "FFBD.R110": "record",
    "FFBD.R111": "record",
    "FFBD.R112": "record",
    "FFBD.R114": "record",
    "FFBD.R115": "record",
    "FFBD.R116": "record",
    "FFBD.R117": "record",
    "FFBD.R118": "record",
    "FFBD.R119": "stage",
    "FFBD.R120": "stage",
    "FFBD.R121": "stage",
    "FFBD.R122": "stage",
    "FFBD.R124": "record",
    "FFBD.R125": "record",
    "FFBD.R126": "record",
    "FFBD.R128": "record",
    "FFBD.R129": "stage",
    "FFBD.R132": "stage",
    "FFBD.R134": "record",
}
G1_RULES = []  # (rule ID, evaluator, phase document key or None, True for the rule that says the document exists)


def g1(rule_id, evaluator, phase=None, exists=False):
    """Add one rule to the table. The rule ID must be a row of G1_ROWS."""
    if rule_id not in G1_ROWS:
        raise ValueError(f"{rule_id} is not a G-1 row of this stage")
    G1_RULES.append((rule_id, evaluator, phase, exists))


def drop_words(schema, words):
    """The schema without the keywords in words, at every depth."""
    if isinstance(schema, dict):
        return {k: drop_words(v, words) for k, v in schema.items() if k not in words}
    if isinstance(schema, list):
        return [drop_words(v, words) for v in schema]
    return schema


def restrict(schema, keep):
    """The part of a pinned object schema that a keep spec names.

    keep is True (the whole subtree), ("only", keyword...) (those keywords of this level, no children), ("drop", keyword...)
    (the subtree without those keywords) or a dict from property name to keep. A dict on an array schema applies to the items.
    It leaves out the array's minItems and maxItems unless it holds "#len": True. A property is required when the schema says so.
    """
    if keep is True:
        return schema
    if isinstance(keep, tuple):
        words = set(keep[1:])
        return {k: v for k, v in schema.items() if k in words} if keep[0] == "only" else drop_words(schema, words)
    if schema.get("type") == "array":
        sizes = () if keep.get("#len") else ("minItems", "maxItems")
        rest = {k: v for k, v in keep.items() if k != "#len"}
        return {**{k: v for k, v in schema.items() if k != "items" and k not in sizes}, "items": restrict(schema["items"], rest)}
    props = schema["properties"]
    return {"type": "object", "properties": {k: restrict(props[k], v) for k, v in keep.items()},
            "required": [k for k in schema.get("required", []) if k in keep]}


def frag_errors(jsonschema, schema, keep, instance):
    s = restrict(schema, keep)
    return sorted(jsonschema.validators.validator_for(s)(s).iter_errors(instance),
                  key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def error_text(jsonschema, e):
    if e.validator in ("anyOf", "oneOf") and e.context:
        e = jsonschema.exceptions.best_match(e.context)
    return e.message[:160]


def pointer(path, doc="ffbd"):
    return ("" if doc == "ffbd" else f"phase-{doc}:") + "/" + "/".join(str(p) for p in path)


def arrow_owner(a, index, changed=()):
    """The ID that stands for one arrow. An arrow has no ID unless the body of its record carried one.
    The owner is the first of these that the open change names: the ID of the arrow, the function at its from end, the function at its
    to end. With none named it is the function at the from end, else the one at the to end, else the arrow ID, else the place in the list."""
    if not isinstance(a, dict):
        return f"/arrows/{index}"
    own = [a["id"]] if isinstance(a.get("id"), str) else []
    ends = [a[end] for end in ("from", "to") if isinstance(a.get(end), str) and FUNCTION_ID.match(a[end])]
    named = [x for x in own + ends if x in changed]
    return named[0] if named else (ends + own + [f"/arrows/{index}"])[0]


def element_id(c, doc, path, elem):
    """The ID of the element an error sits in. elem lists the collection keys that lead to the element."""
    i = 0
    for key in elem:
        if i + 1 < len(path) and path[i] == key and isinstance(path[i + 1], int):
            i += 2
        else:
            return pointer(path, doc)
    node = c.doc if doc == "ffbd" else c.phase[doc]
    for p in path[:i]:
        node = node[p]
    if doc == "ffbd" and isinstance(node, dict):
        if elem == ("arrows",):
            return arrow_owner(node, path[1], c.changed)
        if isinstance(node.get("id"), str):
            return node["id"]
    return pointer(path[:i], doc)


def frag(keep, elem=None, doc="ffbd", more=None):
    """A rule from a keep spec. With elem the failures are element IDs, else one line per error. more adds items of its own."""
    def run(c):
        out = []
        for e in frag_errors(c.jsonschema, c.schema[doc], keep, c.doc if doc == "ffbd" else c.phase[doc]):
            path = list(e.absolute_path)
            out.append(element_id(c, doc, path, elem) if elem else f"{pointer(path, doc) if path else '(root)'} {error_text(c.jsonschema, e)}")
        return out + (more(c) if more else [])
    return run


def listed(value):
    """The dict items of a list that may be malformed, with their places."""
    return [(i, x) for i, x in enumerate(value) if isinstance(x, dict)] if isinstance(value, list) else []


def fid(f, i):
    return f["id"] if isinstance(f.get("id"), str) else f"/functions/{i}"


class G1Context:
    """What the G-1 rules read: the ffbd copy, the pinned schemas, the other documents of the copy and the upstream copies."""

    def __init__(self, jsonschema, doc, phase, schema, model, flow_ids, uc_ids, plane, engine, changed=()):
        self.jsonschema, self.doc, self.phase, self.schema, self.m = jsonschema, doc, phase, schema, model
        self.changed = set(changed)
        self.flow_ids, self.uc_ids, self.plane, self.engine = flow_ids, uc_ids, plane, engine
        self.funcs, self.arrows = model.ffbd["functions"], model.arrows
        self.gates = model.ffbd["logic_gates"]


def find_phase(docs, key):
    """The document of the copy whose _schema is module-3.<slug>, with or without .v1. None when there is none."""
    want = {f"module-3.{PHASE_SLUGS[key]}", f"module-3.{PHASE_SLUGS[key]}.v1"}
    return next((docs[n] for n in sorted(docs) if isinstance(docs[n], dict) and docs[n].get("_schema") in want), None)


def optional_upstream_doc(args, stage, pattern):
    """A file of an upstream copy, or None. A rule that needs it is not run without it."""
    if stage not in args.upstream:
        return None
    docs = SC.copy_docs(args.upstream[stage])
    unstamped = pattern[:-len("-*.json")] + ".json"
    if not any(fnmatch.fnmatch(n, pattern) or n == unstamped for n in docs):
        return None
    return SC.one_doc(docs, pattern)


def use_case_ids(functions_doc):
    """The use case IDs the decomposition functions carry. None when the file lists none."""
    ids = set()
    if isinstance(functions_doc, dict) and isinstance(functions_doc.get("functions"), list):
        for f in functions_doc["functions"]:
            if isinstance(f, dict) and isinstance(f.get("use_cases"), list):
                ids.update(str(u) for u in f["use_cases"])
    return ids or None


def g1_context(args, doc, model, jsonschema, report, entries, plane):
    schema = {}
    for key, name in (("ffbd", "ffbd-v1.schema.json"),) + tuple((k, f"{s}.schema.json") for k, s in PHASE_SLUGS.items()):
        with open(REFS / name) as f:
            schema[key] = SC.zod_view(json.load(f))
        if key != "ffbd":
            report.source(f"skills/ffbd/references/{name}", C1V_COMMIT, SC.sha256_bytes(REFS / name))
    with open(ENGINE_FILE) as f:
        engine = json.load(f)
    report.source(ENGINE_SOURCE, C1V_COMMIT, SC.sha256_bytes(ENGINE_FILE))
    phase = {k: find_phase(args.docs, k) for k in PHASE_SLUGS}
    uc = use_case_ids(optional_upstream_doc(args, "decomposition", "decomposition-functions-v1-*.json"))
    return G1Context(jsonschema, doc, phase, schema, model, {e["id"] for e in entries}, uc, plane, engine, report.changed)


def run_g1(report, c, rules=None):
    for rule_id, evaluator, phase, exists in (G1_RULES if rules is None else rules):
        rule_class = G1_ROWS[rule_id]
        row = rule_id
        try:
            if phase and c.phase[phase] is None:
                reason = f"the copy holds no module-3.{PHASE_SLUGS[phase]} document"
                if exists:
                    report.rule(rule_id, row, "stage", [reason])
                else:
                    report.not_run(rule_id, row, rule_class, reason)
                continue
            found = SC.uniq(evaluator(c))
        except NotRun as e:
            report.not_run(rule_id, row, rule_class, str(e))
            continue
        except Exception as e:  # A copy the rule cannot read is a rule that did not run, never a traceback.
            report.not_run(rule_id, row, rule_class, f"could not read the copy: {type(e).__name__}: {e}")
            continue
        if rule_class == "record":
            report.per_record(rule_id, row, found)
        else:
            report.rule(rule_id, row, "stage", found)


class NotRun(Exception):
    """Raised by a rule that lacks an input, such as the use case list. The message is the reason."""


def gate_id(g, i):
    return g["id"] if isinstance(g.get("id"), str) else f"/logic_gates/{i}"


def input_items(f):
    return [x for x in f["inputs"] if isinstance(x, dict)] if isinstance(f.get("inputs"), list) else []


# Batch 1. The rows of the ffbd schema, R01 to R28.

FUNCS, ARROWS, GATES = ("functions",), ("arrows",), ("logic_gates",)
g1("FFBD.R01", frag({"_schema": True}))
g1("FFBD.R02", frag({"_output_path": True}))
g1("FFBD.R03", frag({"_upstream_refs": True}))
g1("FFBD.R04", frag({"produced_at": True, "system_name": True}))
g1("FFBD.R05", frag({"produced_by": True}))
g1("FFBD.R06", frag({"top_level_diagram_id": True}))
g1("FFBD.R07", frag({"functions": ("only", "type", "minItems")}))
g1("FFBD.R08", frag({"functions": {"id": True}}, elem=FUNCS))
def function_ids_follow_nesting(c):
    """A top-level ID is F.N. A nested ID is F.N.M, or deeper, and the function it sits in is in the list."""
    ids = {f["id"] for _, f in listed(c.doc.get("functions")) if isinstance(f.get("id"), str)}
    return [fid(f, i) for i, f in listed(c.doc.get("functions"))
            if not (isinstance(f.get("id"), str) and re.fullmatch(r"F(\.\d+)+", f["id"]) and (f["id"].count(".") == 1 or f["id"].rsplit(".", 1)[0] in ids))]


g1("FFBD.R09", function_ids_follow_nesting)
g1("FFBD.R10", frag({"functions": {"name": True}}, elem=FUNCS))
g1("FFBD.R11", frag({"functions": {"type": True}}, elem=FUNCS))
g1("FFBD.R12", frag({"functions": {"uncertainty": True}}, elem=FUNCS))
g1("FFBD.R13", frag({"functions": {"delves_to": True}}, elem=FUNCS))
g1("FFBD.R14", frag({"functions": {"inputs": ("drop", "pattern")}}, elem=FUNCS))


def data_flow_input_refs_match_pattern(c):
    ref = c.schema["ffbd"]["properties"]["functions"]["items"]["properties"]["inputs"]["items"]["anyOf"][0]["properties"]["ref"]
    pattern = re.compile(ref["pattern"])
    return [fid(f, i) for i, f in listed(c.doc.get("functions")) for x in input_items(f)
            if x.get("kind") == "data_flow" and not (isinstance(x.get("ref"), str) and pattern.search(x["ref"]))]


g1("FFBD.R15", data_flow_input_refs_match_pattern)
g1("FFBD.R16", frag({"functions": {"outputs": True}}, elem=FUNCS))
g1("FFBD.R17", frag({"functions": {"source_uc": True}}, elem=FUNCS))
g1("FFBD.R18", frag({"functions": {"source_cc": True}}, elem=FUNCS))
g1("FFBD.R19", frag({"arrows": {"#len": True, "from": True, "to": True, "kind": ("only", "type")}}))
g1("FFBD.R20", frag({"arrows": {"kind": True}}, elem=ARROWS))
g1("FFBD.R21", frag({"arrows": {"label": True}}, elem=ARROWS))
g1("FFBD.R22", lambda c: [fid(f, i) for i, f in listed(c.doc.get("functions")) if "arrows" in f])
g1("FFBD.R23", frag({"logic_gates": {"id": ("only", "type"), "kind": True, "open_pos": True, "close_pos": True, "purpose": True}},
                    elem=GATES, more=lambda c: [gate_id(g, i) for i, g in listed(c.doc.get("logic_gates"))
                                                if isinstance(g.get("id"), str) and not GATE_ID.match(g["id"])]))


def gate_has_guard_or_termination(c):
    """A gate carries a guard or a termination, as the refine of the c1v ffbd schema and its header say.
    The message of the refine says guard for OR and AND and termination for IT. K7 and R117 judge that reading."""
    return [gate_id(g, i) for i, g in listed(c.doc.get("logic_gates"))
            if not any(isinstance(g.get(k), str) and g[k].strip() for k in ("guard", "termination"))]


g1("FFBD.R24", gate_has_guard_or_termination)
g1("FFBD.R25", frag({"data_blocks": True}))
g1("FFBD.R26", frag({"cross_cutting_pervasive": True}))
g1("FFBD.R27", frag({"mermaid_paths": True}, more=lambda c: [
    f"/mermaid_paths/{i} {p} is not a relative path" for i, p in enumerate(c.doc.get("mermaid_paths") or [])
    if isinstance(p, str) and (p.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", p))] if isinstance(c.doc.get("mermaid_paths"), list) else []))
g1("FFBD.R28", lambda c: [fid(f, i) for i, f in listed(c.doc.get("functions")) for x in input_items(f) if x.get("kind") == "data_flow"
                          and not (isinstance(x.get("ref"), str) and x["ref"] in c.flow_ids)])


# Batch 2. The rows of the phase 0a and phase 6 schemas, R40 to R71.
# Each rule runs only when the copy holds the phase document. The first rule of a document says that it exists.

ENVELOPE = {"_schema": ("only", "type"), "_output_path": True, "_phase_status": True, "metadata": True}
FLOWS, BRANCHING, ACTORS = ("use_case_flows",), ("use_case_flows", "branching"), ("boundary", "external_actors")


def phase_rule(rule_id, phase, keep, elem=None, more=None, exists=False):
    g1(rule_id, frag(keep, elem=elem, doc=phase, more=more), phase=phase, exists=exists)


phase_rule("FFBD.R40", "0a", ENVELOPE, exists=True)
phase_rule("FFBD.R41", "0a", {"system_name": True, "system_description": True})
phase_rule("FFBD.R42", "0a", {"boundary": {"the_system": True, "external_actors": {"name": True}}})
phase_rule("FFBD.R43", "0a", {"boundary": {"external_actors": {"type": True}}}, elem=ACTORS)
phase_rule("FFBD.R44", "0a", {"functions": {"name": True}}, elem=("functions",))
phase_rule("FFBD.R45", "0a", {"functions": {"source_requirements": True}}, elem=("functions",))
phase_rule("FFBD.R46", "0a", {"functions": {"appears_in_use_cases": True}}, elem=("functions",))
phase_rule("FFBD.R47", "0a", {"use_case_flows": {"use_case_id": True, "use_case_name": True}}, elem=FLOWS)
phase_rule("FFBD.R48", "0a", {"use_case_flows": {"function_sequence": True}}, elem=FLOWS)
phase_rule("FFBD.R49", "0a", {"use_case_flows": {"branching": {"branches": ("only", "type", "minItems")}}}, elem=BRANCHING)
phase_rule("FFBD.R50", "0a", {"use_case_flows": {"branching": {"after_function": True, "branches": {"guard": True, "next_function": True}}}},
           elem=BRANCHING)
phase_rule("FFBD.R51", "0a", {"constants": {"name": True}}, elem=("constants",))
phase_rule("FFBD.R52", "0a", {"constants": {"value": True, "units": True, "affects_blocks": True}}, elem=("constants",))
phase_rule("FFBD.R53", "0a", {"constants": {"estimate_final": True}}, elem=("constants",))
phase_rule("FFBD.R54", "0a", {"cross_cutting_concerns": {"index": True}}, elem=("cross_cutting_concerns",))
phase_rule("FFBD.R55", "0a", {"cross_cutting_concerns": {"name": True, "description": True}}, elem=("cross_cutting_concerns",))
phase_rule("FFBD.R56", "0a", {"module_1_constraints_carried_forward": True})
phase_rule("FFBD.R57", "0a", {"per_uc_checkpoints": {"uc_id": True}}, elem=("per_uc_checkpoints",))
phase_rule("FFBD.R58", "0a", {"per_uc_checkpoints": {"operational_primitives_present": True, "cross_ref_pass": True}},
           elem=("per_uc_checkpoints",))
phase_rule("FFBD.R59", "0a", {"summary": True})
phase_rule("FFBD.R60", "0a", {"ready_for_m3_phase_1": True}, more=lambda c: [
    f"checkpoint {x.get('uc_id')} has cross_ref_pass {x.get('cross_ref_pass')}, and ready_for_m3_phase_1 is true"
    for _, x in listed(c.phase["0a"].get("per_uc_checkpoints")) if c.phase["0a"].get("ready_for_m3_phase_1") is True
    and x.get("cross_ref_pass") is not True])


def use_case_primitives_are_flows(c):
    """Every use case the Phase 12 operational primitives name is also a use case flow. The checkpoints carry the primitives."""
    flows = {x.get("use_case_id") for _, x in listed(c.phase["0a"].get("use_case_flows"))}
    return [f"{x.get('uc_id')} has operational primitives and no use case flow" for _, x in listed(c.phase["0a"].get("per_uc_checkpoints"))
            if x.get("operational_primitives_present") is True and x.get("uc_id") not in flows]


g1("FFBD.R61", use_case_primitives_are_flows, phase="0a")


def reference_title_equals_function_name(c):
    """The title of a reference block equals the name of the function it points at."""
    names = {f["id"]: f["name"] for f in c.funcs}
    return [pointer(["reference_blocks", i], "6") for i, b in listed(c.phase["6"].get("reference_blocks"))
            if isinstance(b.get("ref_block_id"), str) and b["ref_block_id"].endswith(" Ref")
            and names.get(b["ref_block_id"][:-4]) != b.get("referenced_diagram_title")]


phase_rule("FFBD.R62", "6", ENVELOPE, exists=True)
phase_rule("FFBD.R63", "6", {"arrow_shortcuts": {"label": True}}, elem=("arrow_shortcuts",))
phase_rule("FFBD.R64", "6", {"arrow_shortcuts": {"source_block_id": True, "dest_block_id": True, "diagram_scope": True}},
           elem=("arrow_shortcuts",))
phase_rule("FFBD.R65", "6", {"reference_blocks": {"ref_block_id": True}}, elem=("reference_blocks",))
phase_rule("FFBD.R66", "6", {"reference_blocks": {"referenced_diagram_title": True}}, elem=("reference_blocks",), more=reference_title_equals_function_name)
phase_rule("FFBD.R67", "6", {"reference_blocks": {"boundary_side": True}}, elem=("reference_blocks",))
phase_rule("FFBD.R68", "6", {"cache_strategy": True})
phase_rule("FFBD.R69", "6", {"cache_ttl_sec": {"value": True}})
phase_rule("FFBD.R70", "6", {"cache_ttl_sec": {"unit": True}})
phase_rule("FFBD.R71", "6", {"cache_ttl_sec": {"math_derivation": True}}, more=lambda c: [
    f"/cache_ttl_sec/math_derivation/kb_source is {md.get('kb_source')!r}, not 'cache method note'"
    for md in [(c.phase["6"].get("cache_ttl_sec") or {}).get("math_derivation")]
    if isinstance(md, dict) and md.get("kb_source") != "cache method note"])


# Batch 3. The rows of the phase 11 schema and m3-ffbd.json, R72 to R107.

FLAT, CRITERIA, ALTERNATIVES = ("functions_flat_list",), ("candidate_performance_criteria",), ("alternatives_to_compare",)
BUDGETS = ("performance_budgets_inherited_from_module_2",)


def has_math(x):
    return isinstance(x, dict) and isinstance(x.get("formula"), str) and isinstance(x.get("kb_source"), str)


def flat_list_holds_every_function(c):
    """The flat list holds every function of every diagram. The functions are those of the ffbd copy."""
    have = {b.get("block_id") for _, b in listed(c.phase["11"].get("functions_flat_list"))}
    return [f"{f['id']} is not in functions_flat_list" for f in c.funcs if f["id"] not in have]


def abstract_name_matches_function(c):
    """An abstract name is snake_case and equals a function name of the phase 0a document. Without that document the match
    is not judged. A snake_case failure still fails the rule, and a copy that passes it is not run."""
    found = frag({"functions_flat_list": {"abstract_name": True}}, elem=FLAT, doc="11")(c)
    if c.phase["0a"] is None:
        if found:
            return found
        raise NotRun(f"the copy holds no module-3.{PHASE_SLUGS['0a']} document, so the match with the M2 function names is not judged")
    names = {x.get("name") for _, x in listed(c.phase["0a"].get("functions"))}
    return found + [pointer(["functions_flat_list", i], "11") for i, b in listed(c.phase["11"].get("functions_flat_list"))
                    if isinstance(b.get("abstract_name"), str) and b["abstract_name"] not in names]


def kb_source_is(path, source):
    def run(c):
        node = c.phase["11"]
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        return [f"/{'/'.join(path)}/kb_source is {node.get('kb_source')!r}, not {source!r}"] \
            if isinstance(node, dict) and node.get("kb_source") != source else []
    return run


def module_4_readiness_is_earned(c):
    """ready_for_module_4 is true only with 6 criteria, 2 alternatives and every math derivation present."""
    p = c.phase["11"]
    if p.get("ready_for_module_4") is not True:
        return []
    crit, alts = p.get("candidate_performance_criteria"), p.get("alternatives_to_compare")
    out = []
    if not (isinstance(crit, list) and len(crit) >= 6):
        out.append("ready_for_module_4 is true with fewer than 6 criteria")
    if not (isinstance(alts, list) and len(alts) >= 2):
        out.append("ready_for_module_4 is true with fewer than 2 alternatives")
    missing = [i for i, x in enumerate(crit if isinstance(crit, list) else []) if not (isinstance(x, dict) and has_math(x.get("math_derivation")))]
    if missing or not has_math((p.get("peak_RPS") or {}).get("math_derivation") if isinstance(p.get("peak_RPS"), dict) else None):
        out.append("ready_for_module_4 is true and a math derivation is missing")
    return out


phase_rule("FFBD.R72", "11", ENVELOPE, exists=True)
phase_rule("FFBD.R73", "11", {"system_name": True, "system_description": True})
phase_rule("FFBD.R74", "11", {"upstream_artifacts": True})
phase_rule("FFBD.R75", "11", {"functions_flat_list": ("only", "type", "minItems")}, more=flat_list_holds_every_function)
phase_rule("FFBD.R76", "11", {"functions_flat_list": {"block_id": True}}, elem=FLAT)
g1("FFBD.R77", abstract_name_matches_function, phase="11")
phase_rule("FFBD.R78", "11", {"functions_flat_list": {"level": True}}, elem=FLAT)
phase_rule("FFBD.R79", "11", {"functions_flat_list": {"uncertainty": True}}, elem=FLAT)
phase_rule("FFBD.R80", "11", {"functions_flat_list": {"name": True, "parent_diagram": True, "notes": True}}, elem=FLAT)
phase_rule("FFBD.R81", "11", {"functions_flat_list": {"driving_requirements": True}}, elem=FLAT)
phase_rule("FFBD.R82", "11", {"candidate_performance_criteria": {"dimension": True}}, elem=CRITERIA)
phase_rule("FFBD.R83", "11", {"candidate_performance_criteria": {"driving_functions": True}}, elem=CRITERIA)
phase_rule("FFBD.R84", "11", {"candidate_performance_criteria": {"criterion": True, "solution_independent": True, "why_this_matters": True}},
           elem=CRITERIA)
phase_rule("FFBD.R85", "11", {"candidate_performance_criteria": {"suggested_kb_reference": True}}, elem=CRITERIA)
phase_rule("FFBD.R86", "11", {"candidate_performance_criteria": {"math_derivation": True}}, elem=CRITERIA)
phase_rule("FFBD.R87", "11", {"candidate_performance_criteria": ("only", "type", "minItems", "maxItems")})
phase_rule("FFBD.R88", "11", {"alternatives_to_compare": {"#len": True, "option_id": ("only", "type"), "name": True, "summary": True}})
phase_rule("FFBD.R89", "11", {"alternatives_to_compare": {"option_id": True}}, elem=ALTERNATIVES)
phase_rule("FFBD.R90", "11", {"uncertainty_flagged_functions": {"block_id": True, "name": True, "color": True}},
           elem=("uncertainty_flagged_functions",))
phase_rule("FFBD.R91", "11", {"uncertainty_flagged_functions": {"open_questions": True}}, elem=("uncertainty_flagged_functions",))
phase_rule("FFBD.R92", "11", {"key_interfaces_preview": {"id": True}}, elem=("key_interfaces_preview",))
phase_rule("FFBD.R93", "11", {"key_interfaces_preview": {"from_block": True, "to_block": True, "nature": True, "payload_hint": True}},
           elem=("key_interfaces_preview",))
phase_rule("FFBD.R94", "11", {"performance_budgets_inherited_from_module_2": {"constant_name": True}}, elem=BUDGETS)
phase_rule("FFBD.R95", "11", {"performance_budgets_inherited_from_module_2": {"affects_blocks": True}}, elem=BUDGETS)
phase_rule("FFBD.R96", "11", {"performance_budgets_inherited_from_module_2": {"estimate_final": True}}, elem=BUDGETS)
phase_rule("FFBD.R97", "11", {"performance_budgets_inherited_from_module_2": {"value": True, "units": True}}, elem=BUDGETS)
phase_rule("FFBD.R98", "11", {"peak_RPS": {"value": True}})
phase_rule("FFBD.R99", "11", {"peak_RPS": {"unit": True}})
phase_rule("FFBD.R100", "11", {"peak_RPS": {"math_derivation": True}}, more=kb_source_is(("peak_RPS", "math_derivation"), "system math note"))
phase_rule("FFBD.R101", "11", {"summary": {"total_functions": True, "red_functions": True, "yellow_functions": True, "green_functions": True}})
phase_rule("FFBD.R102", "11", {"summary": {"total_candidate_criteria": True}})
phase_rule("FFBD.R103", "11", {"summary": {"total_alternatives": True}})
phase_rule("FFBD.R104", "11", {"ready_for_module_4": True}, more=module_4_readiness_is_earned)


def engine_values(c, decision_id):
    """Every value the engine decision can give, from the pinned m3-ffbd.json."""
    for d in c.engine.get("decisions", []):
        if d.get("decision_id") == decision_id:
            rules = d["function"]["rules"]
            return [r["value"] for r in rules if "value" in r] + [r["default"]["value"] for r in rules if "default" in r]
    raise NotRun(f"{decision_id} is not in the pinned engine file")


def box_kind_rule(decision_id):
    """The FFBD holds a function whose box_kind is a value of the engine decision, and no function holds a value of that
    family outside it. The engine chooses the value from an intake field the copy does not carry, so the choice is not judged."""
    def run(c):
        allowed = set(engine_values(c, decision_id))
        family = next(iter(allowed)).rsplit(".", 1)[0] + "."
        kinds = [(fid(f, i), f["box_kind"]) for i, f in listed(c.doc.get("functions")) if isinstance(f.get("box_kind"), str)]
        out = [f"{i} has box_kind {k}" for i, k in kinds if k.startswith(family) and k not in allowed]
        if not any(k in allowed for _, k in kinds):
            out.append(f"no function has a box_kind of {', '.join(sorted(allowed))}")
        return out
    return run


g1("FFBD.R105", box_kind_rule("ffbd_function_authenticate"))
g1("FFBD.R106", box_kind_rule("ffbd_function_persist_data"))
g1("FFBD.R107", box_kind_rule("ffbd_function_run_ai"))


# Batch 4. The rows of the agent, the prompt and the later phase files, R108 to R134.
# They use the c1v names for the model: functions with ids F.N and F.N.M, arrows, gates. A gate has an open node and a close node.
# The open node is the gate ID or <id>.open, and the close node is <id>.close. The rules never read the spec, so the entry and exit
# marks and the router and kind reasons, which only the spec holds, play no part.

TOP = re.compile(r"F\.\d+")
NOUN_PHRASE = re.compile(r"^(The |A |An |[A-Z][a-z]+\s(Module|Service|System|Component|Manager))")


def top_ids(c):
    return [f["id"] for f in c.funcs if TOP.fullmatch(f["id"])]


def parent_of(fid_):
    return fid_.rsplit(".", 1)[0]


def child_counts(c):
    """Number of functions under each function ID, by the ID prefix. Only IDs of two or more parts have a parent."""
    counts = collections.Counter(parent_of(f["id"]) for f in c.funcs if f["id"].count(".") >= 2)
    return counts


def gate_nodes(g):
    return {g, g + ".open"}, g + ".close"


def drawn(c, nodes):
    return any(a["from"] in nodes or a["to"] in nodes for a in c.arrows)


def leaving(c, nodes):
    return [a for a in c.arrows if a["from"] in nodes]


def gates_of(c, *kinds):
    return [g for g in c.gates if g["kind"] in kinds]


def labeled(a):
    return isinstance(a.get("label"), str) and bool(a["label"].strip())


g1("FFBD.R108", lambda c: [f"{len(top_ids(c))} top-level functions, the least is 5"] if len(top_ids(c)) < 5 else [])
g1("FFBD.R110", lambda c: [t for t in top_ids(c) if not child_counts(c)[t]])
g1("FFBD.R111", lambda c: [t for t in top_ids(c) if child_counts(c)[t] < 3])
g1("FFBD.R112", lambda c: [p for p, n in sorted(child_counts(c).items()) if n > 10])
g1("FFBD.R114", lambda c: [f["id"] for f in c.funcs if NOUN_PHRASE.match(f["name"])])


def arrow_ends_are_known(c):
    known = {f["id"] for f in c.funcs} | {n for g in c.gates for n in (g["id"], g["id"] + ".open", g["id"] + ".close")}
    out = [arrow_owner(a, i, c.changed) for i, a in enumerate(c.arrows) if a["from"] not in known or a["to"] not in known]
    return out + ([] if c.arrows else ["(no arrows)"])


g1("FFBD.R115", arrow_ends_are_known)
g1("FFBD.R116", lambda c: [g["id"] for g in c.gates if drawn(c, gate_nodes(g["id"])[0]) and not drawn(c, {gate_nodes(g["id"])[1]})])
g1("FFBD.R117", lambda c: [g["id"] for g in gates_of(c, "IT") if not (isinstance(g.get("termination"), str) and g["termination"].strip())])


def uc_list(c):
    if c.uc_ids is None:
        raise NotRun("the decomposition copy holds no functions file with use_cases")
    return c.uc_ids


def cited(f):
    """The use case IDs of one function, from source_uc. An empty list when it cites none."""
    return [x for x in re.split(r"[,\s]+", f["source_uc"].strip()) if x] if isinstance(f.get("source_uc"), str) else []


def function_cites_listed_use_cases(c):
    """Each function cites the use cases it implements, and only use cases of the list."""
    known = uc_list(c)
    return [fid(f, i) for i, f in listed(c.doc.get("functions")) if not cited(f) or any(u not in known for u in cited(f))]


def offline_inputs_are_recorded(c):
    """The offline agent takes eight inputs. The file records each of them: four upstream refs, the system name, the producer, the path."""
    refs = c.doc.get("_upstream_refs") if isinstance(c.doc.get("_upstream_refs"), dict) else {}
    named = [(f"/_upstream_refs/{k}", refs.get(k)) for k in ("scope_tree", "context_diagram", "data_flows", "ffbd_top_level")]
    named += [(f"/{k}", c.doc.get(k)) for k in ("system_name", "produced_by", "_output_path")]
    return [f"{where} is empty" for where, v in named if not (isinstance(v, str) and v.strip())]


g1("FFBD.R118", function_cites_listed_use_cases)
g1("FFBD.R119", offline_inputs_are_recorded)
g1("FFBD.R120", lambda c: [f"no {k} arrow" for k in ("trigger", "precedes") if not any(a["kind"] == k for a in c.arrows)])
g1("FFBD.R121", lambda c: [f"{n} gate pairs, the least is 2"] if (n := sum(
    1 for g in c.gates if drawn(c, gate_nodes(g["id"])[0]) and drawn(c, {gate_nodes(g["id"])[1]}))) < 2 else [])
g1("FFBD.R122", lambda c: [f"{n} of {len(c.arrows)} arrows are trigger, and trigger is the common type"]
   if (n := sum(1 for a in c.arrows if a["kind"] == "trigger")) * 2 <= len(c.arrows) else [])
g1("FFBD.R124", lambda c: [g["id"] for g in gates_of(c, "OR") if sum(1 for a in leaving(c, gate_nodes(g["id"])[0]) if not labeled(a)) > 1])
g1("FFBD.R125", lambda c: [g["id"] for g in gates_of(c, "AND")
                           if 0 < sum(1 for a in leaving(c, gate_nodes(g["id"])[0]) if labeled(a)) < len(leaving(c, gate_nodes(g["id"])[0]))])
g1("FFBD.R126", lambda c: [g["id"] for g in gates_of(c, "IT")
                           if not any(a["from"] == g["id"] + ".close" and a["to"] in gate_nodes(g["id"])[0] and labeled(a) for a in c.arrows)])


def parent_function_delves_to_children(c):
    ids = {f["id"] for f in c.funcs}
    kids = child_counts(c)
    out = [f["id"] for f in c.funcs if kids[f["id"]] and not (isinstance(f.get("delves_to"), str) and f["delves_to"])]
    return out + [f["id"] for f in c.funcs if f["id"].count(".") >= 2 and parent_of(f["id"]) not in ids]


def diagram_size_is_bounded(c):
    sizes = collections.Counter({"F.0": len(top_ids(c))})
    sizes.update(parent_of(f["id"]) for f in c.funcs if f["id"].count(".") >= 2)
    return [f"{d} holds {n} functions, the most is about 15" for d, n in sorted(sizes.items()) if n > 15]


def use_case_has_function(c):
    cites = {u for f in c.funcs for u in cited(f)}
    return [f"use case {u} has no function" for u in sorted(uc_list(c), key=natkey) if u not in cites]


def function_names_a_cluster(c):
    """Each function carries the name of a cluster (top level) or of an entity of a cluster (nested) of the plane, and the plane has a name."""
    clusters = [x for _, x in listed(c.plane.get("level_1_clusters"))]
    cluster_names = {x.get("name") for x in clusters}
    entity_names = {e.partition(" ")[2] for x in clusters for e in (x.get("entities") if isinstance(x.get("entities"), list) else [])
                    if isinstance(e, str)}
    named = isinstance(c.plane.get("decomposition_plane"), str) and c.plane["decomposition_plane"].strip()
    return ([] if named else ["(the decomposition plane has no name)"]) + [
        f["id"] for f in c.funcs if f["name"] not in (cluster_names if TOP.fullmatch(f["id"]) else entity_names)]


g1("FFBD.R128", parent_function_delves_to_children)
g1("FFBD.R129", diagram_size_is_bounded)
g1("FFBD.R132", use_case_has_function)
g1("FFBD.R134", function_names_a_cluster)


def contract_check(args, report):
    jsonschema = jsonschema_module()
    doc = SC.one_doc(args.docs, "ffbd-v1-*.json")
    flows = upstream_doc(args, "data-flows", "data-flows-v1-*.json")
    plane = upstream_doc(args, "decomposition", "decomposition-plane-v1-*.json")
    spec = read_input(args.spec, "--spec", True)
    page = read_input(args.page, "--page", False)
    if not isinstance(doc, dict) or not isinstance(flows, dict) or not isinstance(flows.get("entries"), list) \
            or not isinstance(plane, dict) or not (spec is None or isinstance(spec, dict)):
        raise SC.BadInput("the ffbd copy, the data-flows copy with an entries list, the plane and the spec must be JSON objects")
    entries = [e for e in flows["entries"] if isinstance(e, dict) and isinstance(e.get("id"), str)]
    try:
        m = Model(readable(doc), {"entries": entries}, spec, plane, page)
    except (KeyError, TypeError, AttributeError) as e:
        raise SC.BadInput(f"the inputs cannot be read: {type(e).__name__} {e}")
    special = {"K13": lambda: k13_contract(m, spec is not None), "K15": lambda: k15_contract(m, spec is not None)}
    for cid, fn in CONTRACT_CHECKS:
        rule_id = row = f"FFBD.{cid}"
        try:
            res = special.get(cid, lambda: fn(m))()
        except Exception as e:  # A record the checks cannot read is a rule that did not run, never a traceback.
            res = GAP(f"{cid} could not read the copy: {type(e).__name__}: {e}")
        rule_class = "record" if cid in PER_RECORD else "stage"
        if res["status"] == "GAP":
            report.not_run(rule_id, row, rule_class, res["reason"])  # A GAP is a rule that could not be judged.
        elif cid in PER_RECORD:
            report.per_record(rule_id, row, SC.uniq(i.split(" ", 1)[0] for i in res["items"]))
        else:
            report.rule(rule_id, row, rule_class, SC.uniq(res["items"]))
    schema_rules(report, doc, jsonschema)
    run_g1(report, g1_context(args, doc, m, jsonschema, report, entries, plane))


def record_key(rid):
    """The top-level list of the file that a record ID lands in, or None for an ID with no target."""
    return next((key for pattern, key in RECORD_KINDS if pattern.match(rid)), None)


def element_errors(jsonschema, schema, element, rid):
    out = []
    for e in jsonschema.validators.validator_for(schema)(schema).iter_errors(element):
        if e.validator == "anyOf" and e.context:
            e = jsonschema.exceptions.best_match(e.context)
        where = "/".join(str(p) for p in e.absolute_path)
        out.append(f"{rid}: {where + ': ' if where else ''}{e.message[:200]}")
    return out


def contract_apply(records, args):
    """The records of a change. Each one gets the schema of its element, and the rules of G-1 that read the record alone:
    R114 and R118 for a function, R24 and R117 for a gate. A rule that reads the copy, such as R111, is left to check."""
    jsonschema = jsonschema_module()
    problems = SC.record_shape_problems(records, RECORD_ID)
    with open(SCHEMA_FILE) as f:
        props = SC.zod_view(json.load(f))["properties"]
    elements = {key: props[key]["items"] for key in ("functions", "logic_gates", "cross_cutting_pervasive", "data_blocks", "arrows")}
    for r in records:
        if not (isinstance(r, dict) and isinstance(r.get("id"), str)):
            continue
        rid, key, body = r["id"], record_key(r["id"]), r.get("body")
        if key is None:
            continue  # A stage effect has no element, so the shape check covers it.
        if r.get("action", "add") == "retire":
            # An element with no ID of its own is found by its fields, so a retire names them.
            names = {"arrows": ("from", "to", "kind"), "data_blocks": ("name",)}.get(key, ())
            if names and not (isinstance(body, dict) and all(isinstance(body.get(k), str) for k in names)):
                problems.append(f"{rid}: a retire needs a body with {', '.join(names)}, which names the element")
            continue
        if not isinstance(body, dict):
            continue
        if body.get("id", rid) != rid and key != "data_blocks":
            problems.append(f"{rid}: id: the body holds {body['id']}")
        element = {**body, "id": rid} if key in ("functions", "logic_gates", "cross_cutting_pervasive") else dict(body)
        problems += element_errors(jsonschema, elements[key], element, rid)
        if key == "functions":
            for field in ("arrows", "replaces_arrows"):  # They land in /arrows, so each one is an arrow.
                for i, a in enumerate(body.get(field) if isinstance(body.get(field), list) else []):
                    problems += [x.replace(f"{rid}: ", f"{rid}: {field}/{i}: ", 1) for x in element_errors(jsonschema, elements["arrows"], a, rid)]
            if not (isinstance(body.get("source_uc"), str) and any(x for x in re.split(r"[,\s]+", body["source_uc"]))):
                problems.append(f"{rid}: source_uc must name a use case (rule FFBD.R118)")
            if isinstance(body.get("name"), str) and NOUN_PHRASE.match(body["name"]):
                problems.append(f"{rid}: name {body['name']!r} reads as a noun phrase (rule FFBD.R114)")
        if key == "logic_gates":
            if not any(isinstance(body.get(k), str) and body[k].strip() for k in ("guard", "termination")):
                problems.append(f"{rid}: a gate needs a guard or a termination (rule FFBD.R24)")
            if body.get("kind") == "IT" and not (isinstance(body.get("termination"), str) and body["termination"].strip()):
                problems.append(f"{rid}: an IT gate needs a termination (rule FFBD.R117)")
    return problems


def draw_pages(doc):
    """One (page name, DSL text) per diagram that has an arrow. The names come from the copy, not from a spec."""
    m = Model(readable(doc), {"entries": []})
    names = {m.top: f"{m.top} {doc.get('system_name', '')}".strip()}
    names.update({g: f"{g} {m.funcs[g]['name']}" for g in m.groups})
    return [(names[d], ofk(m, d, names[d])) for d in m.diagrams() if nodes_and_edges(m, d)[1]]


def contract_draw(args):
    doc = SC.one_doc(args.docs, "ffbd-v1-*.json")
    return SC.scene_from_ofk(draw_pages(doc), f"{doc.get('system_name', 'FFBD')} FFBD")


def main(argv=None):
    p = argparse.ArgumentParser(prog="ffbd.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--spec", required=True)
    b.add_argument("--flows", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--decomposition")
    b.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    b.add_argument("--report")
    c = sub.add_parser("check")
    c.add_argument("--ffbd", required=True)
    c.add_argument("--flows", required=True)
    c.add_argument("--spec")
    c.add_argument("--decomposition")
    c.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    c.add_argument("--page")
    c.add_argument("--report")
    i = sub.add_parser("init")
    i.add_argument("--functions", required=True)
    i.add_argument("--decomposition")
    i.add_argument("--out", required=True)
    args = p.parse_args(argv)
    return {"init": cmd_init, "build": cmd_build, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(SC.main("ffbd", sys.argv[1:], main, apply=contract_apply, check=contract_check, draw=contract_draw,
                     check_flags=CHECK_FLAGS))
