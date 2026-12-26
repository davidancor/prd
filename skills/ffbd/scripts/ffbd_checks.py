"""Core FFBD model, K1..K15 + S1 checks, and report helpers for ffbd.py."""
from __future__ import annotations

import collections
from dataclasses import dataclass
import json
import pathlib
import re
import sys
import types
from typing import NamedTuple

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import stage_contract as SC  # noqa: E402

CHECK_IDS = tuple(f"K{i}" for i in range(1, 16)) + ("S1",)
FILL = types.MappingProxyType({"green": "#c8e6c9", "yellow": "#fff3c4", "red": "#ffcdd2"})
SEVERITY = types.MappingProxyType({"green": 0, "yellow": 1, "red": 2})
SCHEMA_FILE = HERE.parent / "references" / "ffbd-v1.schema.json"
SCHEMA_SOURCE = "skills/ffbd/references/ffbd-v1.schema.json"
C1V_COMMIT = "cfa37cd7"
FUNCTION_ID = re.compile(r"^F(\.\d+)+$")
PER_RECORD = ("K5", "K11", "K12")
PASS, FAIL, GAP = SC.pass_result, SC.fail_result, SC.gap_result


@dataclass(frozen=True)
class ModelExtras:
    spec: dict | None = None
    decomp: dict | None = None
    page_text: str | None = None


class CheckSummary(NamedTuple):
    res: dict
    counts: dict
    verdict: str


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def load(path):
    return json.loads(pathlib.Path(path).read_text())


def strip_close(x):
    return x[:-6] if x.endswith(".close") else x


class Adj(dict):
    """Adjacency map. A missing key reads as an empty list and is not inserted."""

    def __missing__(self, key):
        return []


def _unique_winner(counts):
    top = counts.most_common()
    if top and (len(top) == 1 or top[0][1] > top[1][1]):
        return top[0][0]
    return None


class Model:
    """The FFBD JSON, plus the declarations that only the spec carries."""

    def __init__(self, ffbd, flows, extras=None):
        ext = extras or ModelExtras()
        self.ffbd, self.spec, self.decomp, self.page_text = ffbd, ext.spec or {}, ext.decomp, ext.page_text
        self.flow_ids = [e["id"] for e in flows["entries"]]
        self.funcs = {f["id"]: f for f in ffbd["functions"]}
        self.groups = [f["id"] for f in ffbd["functions"] if f.get("delves_to") is not None]
        self.leaves = [f for f in ffbd["functions"] if f.get("delves_to") is None]
        self.gates = {g["id"]: g for g in ffbd.get("logic_gates", [])}
        self.arrows = [{**a, "from": self.gate_id_of_open(a["from"]), "to": self.gate_id_of_open(a["to"])} for a in ffbd["arrows"]]
        self.top = ffbd.get("top_level_diagram_id", "F.0")
        self.sfunc = {f["id"]: f for f in self.spec.get("functions", []) + self.spec.get("groups", [])}
        self.sgate = {g["id"]: g for g in self.spec.get("gates", [])}
        self.out, self.inn = self._build_adj()
        self.kind_reasons = self._build_kind_reasons()
        self.home, self.inferred_homes = self._gate_homes()

    def _build_adj(self):
        out, inn = Adj(), Adj()
        for a in self.arrows:
            out.setdefault(a["from"], []).append(a["to"])
            inn.setdefault(a["to"], []).append(a["from"])
        return out, inn

    def _build_kind_reasons(self):
        return {
            (a["from"], a["to"], a.get("kind", "trigger"), a.get("label", "")): a["kind_reason"]
            for a in self.spec.get("arrows", []) if a.get("kind_reason")
        }

    def gate_id_of_open(self, x):
        return x[:-5] if x.endswith(".open") and x[:-5] in self.gates else x

    def gate_of(self, x):
        if x in self.gates:
            return x
        return x[:-6] if x.endswith(".close") and x[:-6] in self.gates else None

    def is_node(self, x):
        return x in self.funcs or self.gate_of(x) is not None

    def fdiag(self, x):
        return self.top if x in self.groups else x.rsplit(".", 1)[0]

    def diagram_of(self, x):
        g = self.gate_of(x)
        if g:
            return self.home.get(g)
        return self.fdiag(x) if x in self.funcs else None

    def _declared_homes(self):
        homes = {}
        for gid, g in self.gates.items():
            d = self.sgate.get(gid, {}).get("diagram") or g.get("diagram")
            if d:
                homes[gid] = d
        return homes

    def _gate_nbrs(self, g, direction):
        res = []
        for node in (g, g + ".close"):
            if direction in ("in", "all"):
                res += self.inn[node]
            if direction in ("out", "all"):
                res += self.out[node]
        return [n for n in res if strip_close(n) != g]

    def _vote_nodes(self, nodes, home, include_gates):
        c = collections.Counter()
        for n in nodes:
            b = self.gate_of(n)
            if b:
                if include_gates and b in home:
                    c[home[b]] += 1
            elif n in self.funcs:
                c[self.fdiag(n)] += 1
        return c

    def _infer_strong(self, todo, home, inferred):
        changed = False
        for g in list(todo):
            allf = self._gate_nbrs(g, "all")
            c = self._vote_nodes(allf, home, False)
            top = c.most_common(1)
            if any(n in self.groups for n in allf):
                winner = self.top
            elif top and top[0][1] >= 3 and top[0][1] * 3 >= sum(c.values()) * 2:
                winner = top[0][0]
            else:
                continue
            home[g] = inferred[g] = winner
            todo.remove(g)
            changed = True
        return changed

    def _infer_weak(self, todo, home, inferred):
        for g in list(todo):
            for direction in ("in", "all"):
                w = _unique_winner(self._vote_nodes(self._gate_nbrs(g, direction), home, True))
                if w:
                    home[g] = inferred[g] = w
                    todo.remove(g)
                    return True
        return False

    def _gate_homes(self):
        home, inferred = self._declared_homes(), collections.OrderedDict()
        todo = [g for g in self.gates if g not in home]
        while todo:
            if not self._infer_strong(todo, home, inferred) and not self._infer_weak(todo, home, inferred):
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
        pairs = {}
        for flow, o in self.occurrences().items():
            outs, ins = [f for f, io in o if io == "out"], [f for f, io in o if io == "in"]
            if len(outs) == 1 and len(ins) == 1 and outs[0] != ins[0]:
                pairs[flow] = (outs[0], ins[0])
        for d in self.spec.get("direct_flows", []):
            pairs[d["flow"]] = (d["from"], d["to"])
        return pairs


def verdict_of(items, note=""):
    return FAIL(SC.uniq(items), note) if items else PASS()


def _k1_check_map(mapping, owners, label_funcs):
    label, funcs = label_funcs
    items = []
    for i, name in mapping.items():
        o = owners.get(i, [])
        if not o:
            items.append(f"{i} has no {label}")
        elif len(o) > 1:
            items.append(f"{i} maps to {', '.join(o)}")
        elif funcs[o[0]]["name"] != name:
            items.append(f"{i} name differs from {o[0]}")
    return items


def k1(m):
    if m.decomp is None:
        return GAP("no --decomposition")
    clusters = m.decomp.get("level_1_clusters", [])
    ents = {e.partition(" ")[0]: e.partition(" ")[2] for c in clusters for e in c.get("entities", [])}
    cl = {c["cluster_id"]: c["name"] for c in clusters}
    ref = {fid: m.sfunc.get(fid, {}).get("decomp_ref") or "C" + fid[2:] for fid in m.funcs}
    owners = collections.defaultdict(list)
    for fid, r in ref.items():
        owners[r].append(fid)
    items = _k1_check_map(ents, owners, ("function", m.funcs)) + _k1_check_map(cl, owners, ("group", m.funcs))
    items += [f"{fid} has no decomposition entity" for fid, r in ref.items() if r not in ents and r not in cl]
    for f in m.leaves:
        assigned = m.sfunc.get(f["id"], {}).get("flows") if m.sfunc else (f.get("inputs") or f.get("outputs"))
        if not assigned:
            items.append(f"{f['id']} has no flow assignment")
    return verdict_of(items)


def _k2_spec_items(m):
    owners = collections.defaultdict(list)
    for f in m.spec["functions"]:
        for fl in f.get("flows", []):
            owners[fl].append(f["id"])
    direct = collections.Counter(d["flow"] for d in m.spec.get("direct_flows", []))
    pairs = {d["flow"]: (d["from"], d["to"]) for d in m.spec.get("direct_flows", [])}
    items = []
    for fl in m.flow_ids:
        o = owners.get(fl, [])
        if direct[fl] > 1:
            items.append(f"{fl} is in direct_flows twice")
        elif fl in pairs:
            if len(o) > 1 or (o and o[0] not in pairs[fl]):
                items.append(f"{fl} is a direct flow listed by {', '.join(o)}")
        elif len(o) != 1:
            items.append(f"{fl} is listed by {len(o)} functions in the spec")
    return items


def k2(m):
    items, occ = [], m.occurrences()
    for fl in m.flow_ids:
        o = occ.get(fl, [])
        funcs = {f for f, _ in o}
        if (len(funcs) == 1 and len(o) == 1) or (len(funcs) == 2 and len(o) == 2 and {io for _, io in o} == {"in", "out"}):
            continue
        items.append(f"{fl} is in no function" if not o else f"{fl} is in {len(funcs)} functions")
    if m.spec.get("functions"):
        items += _k2_spec_items(m)
    return verdict_of(items)


def k3(m):
    known = set(m.flow_ids)
    items = [f"{f['id']} names {fl}" for f in m.ffbd["functions"]
             for fl in m.refs(f, "inputs") + m.refs(f, "outputs") if fl not in known]
    items += [f"{f['id']} names {fl}" for f in m.spec.get("functions", []) for fl in f.get("flows", []) if fl not in known]
    items += [f"direct_flows names {d['flow']}" for d in m.spec.get("direct_flows", []) if d["flow"] not in known]
    return verdict_of(items)


def k4(m):
    return verdict_of([x for a in m.arrows for x in (a["from"], a["to"]) if not m.is_node(x)])


def k5(m):
    items = []
    for fid in m.funcs:
        if not m.inn[fid] and not m.declared(fid, "entry"):
            items.append(f"{fid} no entry")
        if not m.out[fid] and not m.declared(fid, "exit"):
            items.append(f"{fid} no exit")
    return verdict_of(items)


def k6(m):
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


def _dfs_postorder(adj, nodes):
    seen, order = set(), []
    for s in nodes:
        if s in seen:
            continue
        seen.add(s)
        stack = [(s, iter(adj[s]))]
        while stack:
            n, it = stack[-1]
            nxt = next((y for y in it if y not in seen), None)
            if nxt is not None:
                seen.add(nxt)
                stack.append((nxt, iter(adj[nxt])))
            else:
                order.append(n)
                stack.pop()
    return order


def _collect_scc(radj, start, comp):
    group, todo = [], [start]
    comp.add(start)
    while todo:
        n = todo.pop()
        group.append(n)
        for y in radj[n]:
            if y not in comp:
                comp.add(y)
                todo.append(y)
    return group


def sccs(adj, nodes):
    """Kosaraju, iterative."""
    order = _dfs_postorder(adj, nodes)
    radj = collections.defaultdict(list)
    for a in nodes:
        for b in adj[a]:
            radj[b].append(a)
    comp, res = set(), []
    for s in reversed(order):
        if s not in comp:
            res.append(_collect_scc(radj, s, comp))
    return res


def k8(m):
    is_it = lambda n: bool(m.gate_of(n)) and m.gates[m.gate_of(n)]["kind"] == "IT"
    adj, nodes = collections.defaultdict(list), []
    for a in m.arrows:
        if is_it(a["from"]) or is_it(a["to"]):
            continue
        adj[a["from"]].append(a["to"])
        nodes += [x for x in (a["from"], a["to"]) if x not in nodes]
    items = []
    for comp in sccs(adj, nodes):
        if len(comp) > 1 or comp[0] in adj[comp[0]]:
            names = sorted(comp, key=natkey)
            items.append("{" + ", ".join(names[:6]) + (f" +{len(names) - 6} more" if len(names) > 6 else "") + "}")
    return verdict_of(items)


def group_of(m, x):
    if x in m.funcs:
        return x if x in m.groups else m.fdiag(x)
    g = m.gate_of(x)
    if g:
        d = m.home.get(g)
        return None if d in (None, m.top) else d
    return None


def _top_reach(adj, groups, src):
    seen, todo, out = set(), [src], set()
    while todo:
        x = todo.pop()
        for y in adj[x]:
            if y not in seen:
                seen.add(y)
                (out.add if y in groups else todo.append)(y)
    return out


def k9(m):
    top, adj = m.top, collections.defaultdict(set)
    for a in m.arrows:
        if m.diagram_of(a["from"]) == top and m.diagram_of(a["to"]) == top:
            adj[a["from"]].add(a["to"])
    toplinks = {(a, b) for a in m.groups for b in _top_reach(adj, m.groups, a) if a != b}
    low = collections.defaultdict(set)
    for a in m.arrows:
        if not (m.diagram_of(a["from"]) == top and m.diagram_of(a["to"]) == top):
            ga, gb = group_of(m, a["from"]), group_of(m, a["to"])
            if ga and gb and ga != gb:
                low[(ga, gb)].add(a.get("label", ""))
    key_fn = lambda k: (natkey(k[0]), natkey(k[1]))
    below = sorted((k for k in low if k not in toplinks), key=key_fn)
    above = sorted((k for k in toplinks if k not in low), key=key_fn)
    items = [f"below only {a}->{b}" for a, b in below] + [f"top only {a}->{b}" for a, b in above]
    return FAIL(items, f"{len(below)} below only, {len(above)} top only") if items else PASS()


def k10(m):
    items = []
    for fl, (a, b) in sorted(m.direct_pairs().items(), key=lambda kv: natkey(kv[0])):
        seen, todo = {a}, [a]
        while todo:
            for y in m.out[todo.pop()]:
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
        if b not in seen:
            items.append(f"{fl} {a}->{b}")
    return verdict_of(items)


def k11(m):
    return verdict_of([f"{x} ({len(m.out[x])} exits)" for x in m.funcs
                       if len(m.out[x]) > 1 and not m.declared(x, "multi_exit_reason")])


def k12(m):
    items = []
    for f in m.leaves:
        fid = f["id"]
        two = len(m.sfunc.get(fid, {}).get("performers", [])) >= 2
        if not (two or " or " in f["name"].lower()):
            continue
        split = m.sfunc.get(fid, {}).get("split_gate")
        if not (split in m.inn[fid] and m.gates.get(split, {}).get("kind") in ("OR", "AND")):
            items.append(f"{fid} {'two performers' if two else 'or in name'}, no split_gate in front")
    return verdict_of(items)


def k13(m):
    return verdict_of([f"{a['from']}->{a['to']}" for a in m.arrows if a["kind"] == "precedes" and not m.kind_reason(a)])


def k14(m):
    attached, items = collections.defaultdict(set), []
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
    items += [c["id"] for c in m.ffbd.get("cross_cutting_pervasive", []) if not attached[c["id"]]]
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


def jsonschema_module():
    try:
        import jsonschema
    except Exception as e:
        raise SC.BadInput(f"the jsonschema module is missing ({type(e).__name__}: {e})")
    return jsonschema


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


CONTRACT_CHECKS = (
    ("K1", k1), ("K2", k2), ("K3", k3), ("K4", k4), ("K5", k5), ("K6", k6), ("K7", k7), ("K8", k8),
    ("K9", k9), ("K10", k10), ("K11", k11), ("K12", k12), ("K13", k13), ("K14", k14), ("K15", k15),
)


def run_checks(m, ffbd_path):
    res = {cid: fn(m) for cid, fn in CONTRACT_CHECKS}
    res["S1"] = s1(m, ffbd_path)
    flows_used = {r for f in m.ffbd["functions"] for r in m.refs(f, "inputs") + m.refs(f, "outputs")}
    kinds = collections.Counter(a["kind"] for a in m.arrows)
    gkinds = collections.Counter(g["kind"] for g in m.gates.values())
    counts = {"diagrams": len(m.diagrams()), "groups": len(m.groups), "leaves": len(m.leaves), "arrows": dict(kinds),
              "arrows_total": len(m.arrows), "gates": dict(sorted(gkinds.items())), "gates_total": len(m.gates),
              "flows_used": len(flows_used & set(m.flow_ids)), "flows_total": len(m.flow_ids)}
    blocked = any(res[k]["status"] == "FAIL" for k in ("K1", "K2", "K3", "K4"))
    verdict = "BLOCKED" if blocked else ("PASS" if all(r["status"] == "PASS" for r in res.values()) else "ISSUES")
    return CheckSummary(res, counts, verdict)


def report_lines(summary, limit=20):
    out = SC.check_lines(summary.res, CHECK_IDS, limit)
    c = summary.counts
    ak = ", ".join(f"{k} {v}" for k, v in sorted(c["arrows"].items()))
    gk = ", ".join(f"{k} {v}" for k, v in c["gates"].items())
    out.append(f"COUNTS diagrams {c['diagrams']}, groups {c['groups']}, leaves {c['leaves']}, "
               f"arrows {c['arrows_total']} ({ak}), gates {c['gates_total']} ({gk}), flows used {c['flows_used']} of {c['flows_total']}")
    out.append(f"VERDICT {summary.verdict}")
    return out


def report_json(summary):
    return {"checks": SC.checks_json(summary.res, CHECK_IDS), "counts": summary.counts, "verdict": summary.verdict}


def finish(summary, report_path):
    print("\n".join(report_lines(summary)))
    if report_path:
        pathlib.Path(report_path).write_text(json.dumps(report_json(summary), indent=2) + "\n")
    return SC.EXIT[summary.verdict]


def readable(ffbd):
    """The copy without the records the checks cannot index. The S1 rule reports each record this drops."""
    keep = lambda items, *keys: [x for x in items if isinstance(x, dict) and all(isinstance(x.get(k), str) for k in keys)] if isinstance(items, list) else []
    return {**ffbd, "functions": keep(ffbd.get("functions"), "id", "name"),
            "arrows": keep(ffbd.get("arrows"), "from", "to", "kind"),
            "logic_gates": keep(ffbd.get("logic_gates"), "id", "kind")}
