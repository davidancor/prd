#!/usr/bin/env python3
"""Decision network stage script. Python 3 standard library plus jsonschema. Run with /usr/local/bin/python3, no -I.

  decision_network.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  decision_network.py check --copy <merged copy> --report <report.json> [--upstream <stage>=<copy>]...
  decision_network.py draw  --copy <merged copy> --out decision-network-<YYYYMMDDTHHMMSSZ>.openflow.json

The stage covers the network only: decisions, dependency edges and constraints. All scoring belongs to decision-matrix.
The rules are the G-1 rows of the decision-network section, each reported under its own row ID, plus DN.A1, DN.S1 and DN.S1.root.
The calling form and the exit codes are in ../../change/references/stage-contract.md. Where each rule reads is in ../references/checks.md.
"""
import argparse
import json
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
REFS = HERE.parent / "references"
STAGE, PREFIX = "decision-network", "DN"
MAIN_FILE = "decision-network-[0-9]*.json"
SCHEMA_COMMIT = "cfa37cd7"
PRD_COMMIT = "prd-2026-11-17"  # a prd copy, it departs from c1v cfa37cd7 by the renames of 2026-11-17
FOUNDATIONS = "decision-network-foundations"
RECORD_ID = re.compile(r"^(DN\.\d+|EDGE-\d+|C\d{2,}|DNRA\..+|AUD\.DN\.\d+\.\d+|P15N\.DN\.\d+|DSMN\.DN\.\d+)$")  # C needs two digits, as the baseline C01 to C11. The decomposition clusters are C1 to C8.

MISSING = object()
EXISTS = "exists"


class NotRun(Exception):
    """The rule cannot be judged: the document or list it reads is absent, or a field that decides it is missing."""


# Predicates. Each one has a value `bad` that fails it, for the tests.

class P:
    def __init__(self, f, bad, what):
        self.f, self.bad, self.what = f, bad, what

    def __call__(self, v):
        try:
            return bool(self.f(v))
        except (TypeError, ValueError):
            return False


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def is_int(v):
    """A JSON integer. 1.0 counts, as it does for Zod .int(), for the pinned schemas and for the contract hash."""
    return (isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, float) and math.isfinite(v) and v.is_integer())


def str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


STR = P(lambda v: isinstance(v, str), 7, "a string")
NUM = P(is_num, "x", "a number")
INT = P(is_int, 1.5, "an integer")
BOOL = P(lambda v: isinstance(v, bool), "yes", "a boolean")
OBJ = P(lambda v: isinstance(v, dict), [], "an object")
ARR = P(lambda v: isinstance(v, list), {}, "a list")
STRS = P(str_list, [1], "a list of strings")


def RX(pattern):
    return P(lambda v: isinstance(v, str) and re.search(pattern, v) is not None, "zz", f"matching {pattern}")


def EN(*values):
    return P(lambda v: isinstance(v, str) and v in values, "zz", "one of " + ", ".join(values))


def RNG(lo, hi=None, integer=False):
    def f(v):
        return (is_int(v) if integer else is_num(v)) and v >= lo and (hi is None or v <= hi)
    return P(f, (hi + 1 if hi is not None else lo - 1), f"a number from {lo} to {hi}")


def MINLEN(n):
    return P(lambda v: isinstance(v, str) and len(v) >= n, "", f"a string of at least {n} characters")


def LIST_MIN(n, item=None):
    return P(lambda v: isinstance(v, list) and len(v) >= n and (item is None or all(item(x) for x in v)), [], f"a list of at least {n}")


DN_ID, ALT_ID, PC_ID, AV_ID = RX(r"^DN\.[0-9]{2}$"), RX(r"^[A-Z]$"), RX(r"^PC-[0-9]{2}$"), RX(r"^AV\.[0-9]{2}$")
DN_IDS = P(lambda v: isinstance(v, list) and all(DN_ID(x) for x in v), ["zz"], "a list of DN.NN IDs")
RELATION = EN("precedes", "constrains", "informs")
DIRECTION = EN("maximize", "minimize")
SHAPES = ("scalar", "vector", "graph")
SCALE_TIERS = ("low", "medium", "high", "extreme")
PHASE_STATUS = ("planned", "in_progress", "complete", "needs_revision")


def dig(obj, path):
    for k in path:
        if isinstance(obj, dict) and k in obj:
            obj = obj[k]
        elif isinstance(obj, list) and is_int(k) and 0 <= k < len(obj):
            obj = obj[k]
        else:
            return MISSING
    return obj


def walk(v, path, absent_ok=(), depth=0):
    """Every (found, value) the path reaches. '*' fans out over a list.

    A missing key gives (False, None) once, unless its depth in the path is in absent_ok: then nothing is yielded."""
    if not path:
        yield True, v
        return
    k, rest = path[0], path[1:]
    if k == "*":
        if not isinstance(v, list):
            if depth not in absent_ok:
                yield False, None
            return
        for x in v:
            yield from walk(x, rest, absent_ok, depth + 1)
        return
    if not isinstance(v, dict) or k not in v:
        if depth not in absent_ok:
            yield False, None
        return
    yield from walk(v[k], rest, absent_ok, depth + 1)


def leaf_ok(el, path, pred, opt=False):
    """Every leaf of the path satisfies pred. opt is True when the last key may be absent, or a tuple of the depths that may be absent."""
    absent_ok = (len(path) - 1,) if opt is True else (tuple(opt) if opt else ())
    for found, val in walk(el, path, absent_ok):
        if not found or not pred(val):
            return False
    return True


def hk(v):
    """A hashable stand-in for any JSON value, so a malformed ID cannot crash a set."""
    return v if isinstance(v, (str, int, float, bool, type(None))) else json.dumps(v, sort_keys=True)


def jsonptr(*parts):
    return "/" + "/".join(str(p) for p in parts)


# The G-1 rows of the decision network section, DN.R001 to DN.R202. The guide_row of a rule is its rule ID.
G1_ROWS = tuple(f"DN.R{n:03d}" for n in range(1, 203))



# Where each document sits in the copy. See ../references/checks.md.
#   root       the decision-network-*.json file. Foundations content, the stage lists and the agent header.
#   phases     six documents that the c1v agent names, found at /phases/<key>.
#   standalone five documents c1v registers as artifacts of their own. Each is found in the copy by its own literal.

PHASE_DOCS = {"p14": "phase_14_decision_nodes", "p15": "phase_15_decision_dependencies", "p16": "phase_16_pareto_frontier",
              "p17b": "phase_17b_sensitivity", "p19": "phase_19_empirical_prior_binding", "p1113": "phases_11_13_vector_scores"}
LITERAL_DOCS = {"dsm13": ("schema_version", "decision_dsm.v1", "DN.R058"),
                "vec16": ("schema_version", "architecture_vectors.v1", "DN.R072"),
                "mine": ("schema_version", "frontier_mining.v1", "DN.R112"),
                "trade": ("_schema", "module-4.tradespace-pareto-sensitivity.v1", "DN.R093"),
                "opt": ("_schema", "module-4.optimization-patterns.v1", "DN.R119")}


class W:
    """A list (or map, or matrix) of elements that a record rule judges, inside one document."""

    def __init__(self, doc, path, idkey=None, mode="list", need=True):
        self.doc, self.path, self.idkey, self.mode, self.need = doc, tuple(path), idkey, mode, need

    def label(self):
        return f"{self.doc}:{jsonptr(*self.path)}"


DECISIONS = W("root", ("decisions",), "id", need=True)
CONSTRAINTS = W("root", ("constraints",), "id", need=False)
EDGES = W("root", ("dependency_edges",), "id", need=False)
STAGE_LISTS = {"decisions", "constraints", "dependency_edges", "decision_audit"}


class Ctx:
    def __init__(self, docs):
        self.docs = docs
        self.root = SC.one_doc(docs, MAIN_FILE)
        if not isinstance(self.root, dict):
            raise SC.BadInput("the decision network file is not a JSON object")

    def find(self, name):
        """The document, or None when the copy has none."""
        if name == "root":
            return self.root
        if name in PHASE_DOCS:
            phases = self.root.get("phases")
            doc = phases.get(PHASE_DOCS[name]) if isinstance(phases, dict) else None
            return doc if isinstance(doc, dict) else None
        key, value, _ = LITERAL_DOCS[name]
        for fname in sorted(self.docs):
            d = self.docs[fname]
            if isinstance(d, dict) and d.get(key) == value:
                return d
        return None

    def doc(self, name):
        d = self.find(name)
        if d is None:
            if name in PHASE_DOCS:
                raise NotRun(f"the copy has no /phases/{PHASE_DOCS[name]}, DN.R174 fails")
            key, value, rule = LITERAL_DOCS[name]
            raise NotRun(f"the copy has no document with {key} {value}, {rule} fails")
        return d

    def items(self, w):
        """The (id, element) pairs of a W. NotRun when the document or a required list is absent."""
        d = self.doc(w.doc)
        parent = dig(d, w.path[:-1])
        if parent is MISSING or not isinstance(parent, dict):
            raise NotRun(f"{jsonptr(*w.path[:-1]) if len(w.path) > 1 else 'the document'} is missing in {w.doc}")
        v = parent.get(w.path[-1], MISSING)
        if v is MISSING or v is None:
            if w.need:
                raise NotRun(f"{w.label()} is missing")
            return []
        if w.mode == "matrix":
            if not isinstance(v, dict) or not all(isinstance(r, dict) for r in v.values()):
                raise NotRun(f"{w.label()} is not a matrix of objects")
            out = [(f"{r}|{c}", cell) for r, row in v.items() for c, cell in row.items()]
        elif w.mode == "map":
            if not isinstance(v, dict):
                raise NotRun(f"{w.label()} is not an object")
            out = list(v.items())
        else:
            if not isinstance(v, list):
                raise NotRun(f"{w.label()} is not a list")
            out = []
            for i, el in enumerate(v):
                eid = el.get(w.idkey) if w.idkey and isinstance(el, dict) else None
                out.append((eid if isinstance(eid, str) and eid else f"{w.label()}/{i}", el))
        if w.need and not out:
            raise NotRun(f"{w.label()} is empty")
        return out


class Rule:
    def __init__(self, rid, cls, run, spec=None, lst=None, fn=None, need=False, doc="root"):
        self.rid, self.cls, self.run, self.spec, self.lst, self.fn, self.need, self.doc = rid, cls, run, spec, lst, fn, need, doc


RULES = []


def num_id(num):
    return num if isinstance(num, str) else f"DN.R{num:03d}"


def element_ok(fn, el, ctx):
    """An element that is not an object, or that the test cannot read, fails. A NotRun from the test goes up."""
    try:
        return isinstance(el, dict) and bool(fn(el, ctx))
    except (TypeError, AttributeError, KeyError, ValueError, IndexError):
        return False


def element_run(w, fn):
    def run(ctx):
        return SC.uniq(eid for eid, el in ctx.items(w) if not element_ok(fn, el, ctx))
    return run


def ER(num, w, checks):
    """A record rule made of leaf checks: (path, predicate, optional). Self-contained, so apply runs it on a stage-list record."""
    def fn(el, ctx):
        return isinstance(el, dict) and all(leaf_ok(el, p, pr, o) for p, pr, o in checks)
    lst = w.path[0] if w.doc == "root" and len(w.path) == 1 and w.path[0] in STAGE_LISTS else None
    RULES.append(Rule(num_id(num), "record", element_run(w, fn), spec=("leaf", w, checks), lst=lst, fn=fn, need=w.need, doc=w.doc))


def EC(num, w, fn, selfc=False):
    """A record rule with its own test per element. fn(el, ctx). selfc means fn reads nothing outside the element."""
    lst = w.path[0] if selfc and w.doc == "root" and len(w.path) == 1 and w.path[0] in STAGE_LISTS else None
    RULES.append(Rule(num_id(num), "record", element_run(w, fn), lst=lst, fn=fn if selfc else None, need=w.need, doc=w.doc))


def EALL(num, w, run, need=None):
    """A record rule that judges the whole list at once. run(ctx, items) returns failing IDs."""
    def go(ctx):
        return SC.uniq(run(ctx, ctx.items(w)))
    RULES.append(Rule(num_id(num), "record", go, need=w.need if need is None else need, doc=w.doc))


def S(num, fn, spec=None, doc="root"):
    """A stage rule. fn(ctx) returns the failing items or raises NotRun."""
    RULES.append(Rule(num_id(num), "stage", fn, spec=spec, doc=doc))


def S_leaf(num, doc, path, pred, opt=False):
    ptr = jsonptr(*path)

    def run(ctx):
        v = dig(ctx.doc(doc), path)
        if v is MISSING:
            return [] if opt else [ptr]
        return [] if pred(v) else [ptr]
    S(num, run, spec=("sleaf", doc, path, pred, opt), doc=doc)


def S_keys(num, keys, doc="root"):
    def run(ctx):
        d = ctx.doc(doc)
        return [jsonptr(k) for k in keys if d.get(k) is None]
    S(num, run, spec=("keys", doc, keys), doc=doc)


def S_min(num, doc, path, n, item=None):
    ptr = jsonptr(*path)

    def run(ctx):
        v = dig(ctx.doc(doc), path)
        return [] if LIST_MIN(n, item)(v) else [ptr]
    S(num, run, spec=("min", doc, path, n, item), doc=doc)


def S_literal(num, name):
    key, value, _ = LITERAL_DOCS[name]

    def run(ctx):
        return [] if ctx.find(name) is not None else [f"no document in the copy has {key} {value}"]
    S(num, run, spec=("literal", name))


# Helpers the custom rules share.

def V1_ok(v):
    return (isinstance(v, dict) and isinstance(v.get("formula"), str) and isinstance(v.get("kb_source"), str)
            and isinstance(v.get("inputs", {}), dict) and all(isinstance(x, str) or is_num(x) for x in v.get("inputs", {}).values()))


def V2_ok(v):
    if not V1_ok(v):
        return False
    shape = v.get("result_shape", "scalar")
    if shape not in SHAPES:
        return False
    vec, graph = v.get("result_vector"), v.get("result_graph")
    if vec is not None and not (isinstance(vec, list) and all(is_num(x) for x in vec)):
        return False
    if shape == "vector" and vec is None:
        return False
    if graph is not None and not (isinstance(graph, dict) and str_list(graph.get("nodes")) and isinstance(graph.get("edges"), list)
                                  and all(isinstance(e, dict) and isinstance(e.get("from"), str) and isinstance(e.get("to"), str)
                                          and e.get("kind") in ("dominates", "depends_on", "inferred") for e in graph["edges"])):
        return False
    return not (shape == "graph" and graph is None)


V1 = P(V1_ok, {}, "a math derivation with formula and kb_source")
V2 = P(V2_ok, {"formula": "f", "kb_source": "k", "result_shape": "zz"}, "a math derivation V2")
SLUGS = P(lambda v: isinstance(v, list) and all(isinstance(x, str) and re.match(r"^[a-z][a-z0-9-]*$", x) for x in v), ["Bad Slug"], "slugs")
AXES = P(lambda v: isinstance(v, list) and all(x in ("deployment_target", "data_shape", "ai_workload") for x in v), ["zz"], "fact match axes")
STR_MAP = P(lambda v: isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()), [], "a map of strings")
NUM_MAP = P(lambda v: isinstance(v, dict) and all(isinstance(k, str) and is_num(x) for k, x in v.items()), [], "a map of numbers")
SCORE_SITES = (("scores", "*", "math_derivation"), ("utility_vector", "math_derivation"))
UTILITY_FORMULA = "U(a) = Σ w_c · score(a,c)"


def decisions_of(ctx):
    d = ctx.root.get("decisions")
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def cond_kind(kind, checks):
    """Constraint fields that one kind of constraint needs. A constraint with no kind string cannot be judged, so it fails."""
    def fn(el, ctx):
        k = el.get("kind")
        if not isinstance(k, str):
            return False
        return k != kind or all(leaf_ok(el, p, pr, o) for p, pr, o in checks)
    return fn


def metric_gate(el, ctx):
    ck = el.get("computation_kind")
    if ck == "equation":
        return V1_ok(el.get("equation_ref"))
    if ck == "lookup":
        return isinstance(el.get("lookup_table_ref"), str) and el["lookup_table_ref"] != ""
    return ck in ("additive", "multiplicative")


def acyclic(edges):
    adj, nodes = {}, set()
    for e in edges:
        adj.setdefault(e["from"], []).append(e["to"])
        nodes.update((e["from"], e["to"]))
    color = {n: 0 for n in nodes}
    for start in nodes:
        if color[start]:
            continue
        stack = [(start, iter(adj.get(start, [])))]
        color[start] = 1
        while stack:
            u, it = stack[-1]
            for v in it:
                if color[v] == 1:
                    return False
                if color[v] == 0:
                    color[v] = 1
                    stack.append((v, iter(adj.get(v, []))))
                    break
            else:
                color[u] = 2
                stack.pop()
    return True


def recompute_dominance(vectors):
    """The dominance edges and the frontier of the Pareto frontier phase."""
    maps = {v["id"]: {s["criterion_id"]: s["value"] for s in v["criterion_scores"]} for v in vectors}
    cids = {c for m in maps.values() for c in m}
    edges, dominated = set(), set()
    for a in vectors:
        for b in vectors:
            if a["id"] == b["id"]:
                continue
            ge, gt = True, False
            for c in cids:
                av, bv = maps[a["id"]].get(c), maps[b["id"]].get(c)
                if av is None or bv is None or av < bv:
                    ge = False
                    break
                if av > bv:
                    gt = True
            if ge and gt:
                edges.add((a["id"], b["id"]))
                dominated.add(b["id"])
    return edges, {v["id"] for v in vectors} - dominated


def p16_vectors(ctx):
    """The architecture vectors of the Pareto document, or NotRun when their shape blocks the recomputation."""
    d = ctx.doc("p16")
    vs = d.get("architecture_vectors")
    ok = isinstance(vs, list) and vs and all(
        isinstance(v, dict) and isinstance(v.get("id"), str) and isinstance(v.get("criterion_scores"), list)
        and all(isinstance(s, dict) and isinstance(s.get("criterion_id"), str) and is_num(s.get("value")) for s in v["criterion_scores"])
        for v in vs)
    if not ok:
        raise NotRun("the architecture vectors cannot be read, DN.R079 or DN.R081 fails")
    return d, vs


# Envelope and foundations.

S_keys(1, ["_schema", "_output_path", "_phase_status", "metadata"])
S_leaf(2, "root", ("metadata", "phase_number"), RNG(0, 18, integer=True))
ER(3, DECISIONS, [(s, V1, False) for s in SCORE_SITES])
ER(4, DECISIONS, [(s, V2, False) for s in SCORE_SITES])
S_leaf(5, "root", ("_schema",), EN("module-4.decision-network-foundations.v1"))
S_min(7, "root", ("decisions",), 1)
ER(8, DECISIONS, [(("decision_id",), STR, False), (("name",), STR, False)])
ER(9, DECISIONS, [(("short_id",), STR, False)])
ER(10, DECISIONS, [(("variable_type",), EN("categorical", "discrete", "continuous"), False)])
ER(11, DECISIONS, [(("simon_phase",), EN("intelligence", "design", "choice", "review"), False)])
ER(12, DECISIONS, [(("programmed",), BOOL, True)])
ER(13, DECISIONS, [(("alternatives",), LIST_MIN(2), False)])
ER(14, DECISIONS, [(("alternatives", "*", "alternative_id"), STR, False), (("alternatives", "*", "label"), STR, False),
                   (("alternatives", "*", "source_concept_id"), STR, True)])
ER(15, DECISIONS, [(("alternatives", "*", "description"), STR, False)])
ER(16, CONSTRAINTS, [(("kind",), EN("logical", "reasonableness", "metric_coupling"), False)])
ER(17, CONSTRAINTS, [(("constraint_id",), STR, False)])
ER(18, CONSTRAINTS, [(("scope",), STRS, False)])
EC(19, CONSTRAINTS, cond_kind("logical", [(("forbidden_combination",), STRS, False)]), selfc=True)
EC(20, CONSTRAINTS, cond_kind("reasonableness", [(("penalty",), NUM, False), (("rationale",), STR, False)]), selfc=True)
EC(21, CONSTRAINTS, cond_kind("metric_coupling", [(("coupled_metric",), STR, False), (("equation_ref",), STR, False)]), selfc=True)
S_min(22, "root", ("metrics",), 1)
METRICS = W("root", ("metrics",), "metric_id")
ER(23, METRICS, [(("metric_id",), STR, False), (("name",), STR, False), (("unit",), STR, False), (("higher_is_better",), BOOL, False)])
ER(24, METRICS, [(("computation_kind",), EN("additive", "multiplicative", "lookup", "equation"), False)])
EC(25, METRICS, metric_gate)


def dsm_rows_and_cells_are_shaped(ctx):
    d, out = ctx.root.get("decision_dsm"), []
    if not isinstance(d, dict):
        return ["/decision_dsm"]
    if not str_list(d.get("rows")):
        out.append("/decision_dsm/rows")
    cells = d.get("cells")
    if not (isinstance(cells, dict) and all(isinstance(r, dict) for r in cells.values())):
        out.append("/decision_dsm/cells")
    if "partitioned_blocks" in d and not isinstance(d["partitioned_blocks"], list):
        out.append("/decision_dsm/partitioned_blocks")
    return out


S(26, dsm_rows_and_cells_are_shaped)
DSM_CELLS = W("root", ("decision_dsm", "cells"), mode="matrix")
ER(27, DSM_CELLS, [(("connection_kind",), EN("logical", "reasonableness", "metric_coupling", "none"), False), (("constraint_ids",), STRS, True)])
ER(28, W("root", ("decision_dsm", "partitioned_blocks"), "block_id", need=False),
   [(("block_id",), STR, False), (("decisions",), LIST_MIN(1, lambda x: isinstance(x, str)), False), (("decide_simultaneously",), BOOL, False)])


def network_nodes_are_shaped(ctx):
    n = dig(ctx.root, ("decision_network", "nodes"))
    if n is MISSING or not (isinstance(n, list) and n):
        return ["/decision_network/nodes"]
    return [f"/decision_network/nodes/{i}" for i, x in enumerate(n) if not (isinstance(x, dict) and isinstance(x.get("node_id"), str))]


S(29, network_nodes_are_shaped)
ER(30, W("root", ("decision_network", "nodes"), "node_id"), [(("node_kind",), EN("decision", "chance", "leaf"), False)])
ER(31, W("root", ("decision_network", "edges"), "edge_id", need=False),
   [(("edge_id",), STR, False), (("from_node",), STR, False), (("to_node",), STR, False), (("condition",), STR, True)])
S_leaf(32, "root", ("decision_network", "topology_kind"), EN("tree", "dag", "general_graph"))


def dss_tasks_are_covered(ctx):
    cov, out = ctx.root.get("dss_task_coverage"), []
    if not isinstance(cov, dict):
        return ["/dss_task_coverage"]
    for t in ("representing", "structuring", "simulating", "viewing"):
        e = cov.get(t)
        if not (isinstance(e, dict) and BOOL(e.get("covered")) and ("artifact_refs" not in e or STRS(e["artifact_refs"]))):
            out.append(f"/dss_task_coverage/{t}")
    return out


S(33, dss_tasks_are_covered)


def method_refs_are_shaped(ctx):
    refs = ctx.root.get("method_refs", [])
    if not isinstance(refs, list):
        return ["/method_refs"]
    return [f"/method_refs/{i}" for i, r in enumerate(refs) if not (
        isinstance(r, dict) and isinstance(r.get("phase"), str) and isinstance(r.get("artifact"), str)
        and r.get("relationship") in ("sourced_from", "also_appears_in", "derived_from", "refines") and ("note" not in r or isinstance(r["note"], str)))]


S(34, method_refs_are_shaped)


def continuous_decisions_stay_under_a_fifth(ctx):
    ds = decisions_of(ctx)
    if not ds:
        raise NotRun("the copy has no decisions, DN.R007 fails")
    if any(d.get("variable_type") not in ("categorical", "discrete", "continuous") for d in ds):
        raise NotRun("a decision has no valid variable_type, so the share cannot be computed, DN.R010 fails")
    share = sum(d["variable_type"] == "continuous" for d in ds) / len(ds)
    return [f"{round(share * 100)} percent of decisions are continuous"] if share > 0.2 else []


S(35, continuous_decisions_stay_under_a_fifth)


def status_of(ctx, doc="root"):
    s = ctx.doc(doc).get("_phase_status")
    if s not in PHASE_STATUS:
        raise NotRun("_phase_status is missing or not valid, DN.R001 fails" if doc == "root" else "_phase_status of the document is missing")
    return s


def complete_file_covers_three_dss_tasks(ctx):
    if status_of(ctx) != "complete":
        return []
    cov = ctx.root.get("dss_task_coverage")
    if not isinstance(cov, dict):
        return ["/dss_task_coverage"]
    return [f"/dss_task_coverage/{t}" for t in ("representing", "structuring", "simulating")
            if not (isinstance(cov.get(t), dict) and cov[t].get("covered") is True)]


S(36, complete_file_covers_three_dss_tasks)


def tree_has_no_metric_coupling(ctx):
    kind = dig(ctx.root, ("decision_network", "topology_kind"))
    if kind not in ("tree", "dag", "general_graph"):
        raise NotRun("topology_kind is missing or not valid, DN.R032 fails")
    cons = ctx.root.get("constraints", [])
    bad = [c.get("id", "?") for c in cons if isinstance(c, dict) and c.get("kind") == "metric_coupling"] if isinstance(cons, list) else []
    return bad if kind == "tree" else []


S(37, tree_has_no_metric_coupling)

# Phase 14, decision nodes. A node is an element of /decisions.

ER(38, DECISIONS, [(("id",), DN_ID, False)])
ER(39, DECISIONS, [(("alternatives", "*", "id"), ALT_ID, False)])
ER(40, DECISIONS, [(("title",), MINLEN(3), False)])
ER(41, DECISIONS, [(("question",), MINLEN(3), False), (("target_field",), STR, True)])
ER(42, DECISIONS, [(("alternatives", "*", "id"), STR, False), (("alternatives", "*", "name"), MINLEN(1), False), (("alternatives", "*", "description"), STR, True)])
ER(43, DECISIONS, [(("criteria",), LIST_MIN(1), False), (("criteria", "*", "criterion_id"), STR, False), (("criteria", "*", "weight"), NUM, False),
                   (("criteria", "*", "direction"), DIRECTION, False)])
ER(44, DECISIONS, [(("criteria", "*", "criterion_id"), PC_ID, False), (("scores", "*", "criterion_id"), PC_ID, False)])
ER(45, DECISIONS, [(("criteria", "*", "weight"), RNG(0, 1), False)])
ER(46, DECISIONS, [(("scores",), LIST_MIN(1), False), (("scores", "*", "raw_value"), NUM, False), (("scores", "*", "normalized_value"), RNG(0, 1), False)])
ER(47, DECISIONS, [(("scores", "*", "empirical_priors", "source"), EN("kb-8-atlas", "kb-shared", "nfr", "fmea", "inferred"), False),
                   (("scores", "*", "empirical_priors", "ref"), STR, False)])


def inferred_has_rationale(el, ctx):
    for found, p in walk(el, ("scores", "*", "empirical_priors")):
        if not found or not isinstance(p, dict):
            return False
        if p.get("source") == "inferred" and not (isinstance(p.get("rationale"), str) and p["rationale"] != ""):
            return False
    return True


def provisional_follows_sample(el, ctx):
    """Provisional is true when the sample is missing or under 10, as isProvisional() of the c1v agent has it."""
    for found, p in walk(el, ("scores", "*", "empirical_priors")):
        if not found or not isinstance(p, dict):
            return False
        n = p.get("sample_size")
        if n is not None and not (is_int(n) and n >= 0):
            return False
        want = n is None or n < 10
        if p.get("provisional", False) is not want:
            return False
    return True


EC(48, DECISIONS, inferred_has_rationale, selfc=True)
EC(49, DECISIONS, provisional_follows_sample, selfc=True)


def outbound_listed(el, ctx):
    listed = el.get("dependency_edges", [])
    edges = ctx.root.get("dependency_edges", [])
    if not DN_IDS(listed) or not isinstance(edges, list):
        return False
    out = {e.get("to") for e in edges if isinstance(e, dict) and e.get("from") == el.get("id")}
    return set(listed) == out and len(listed) == len(set(listed))


EC(50, DECISIONS, outbound_listed)
ER(51, DECISIONS, [(("utility_vector", "formula"), EN(UTILITY_FORMULA), False), (("utility_vector", "values"), ARR, False),
                   (("utility_vector", "values", "*", "alternative_id"), ALT_ID, False), (("utility_vector", "values", "*", "utility"), NUM, False)])


def one_utility_per_alternative(el, ctx):
    alts = [a.get("id") for a in el.get("alternatives", []) if isinstance(a, dict)] if isinstance(el.get("alternatives"), list) else None
    vals = dig(el, ("utility_vector", "values"))
    if alts is None or not isinstance(vals, list):
        return False
    got = [v.get("alternative_id") for v in vals if isinstance(v, dict)]
    return len(got) == len(vals) and len(got) == len(set(got)) and set(got) == set(alts)


EC(52, DECISIONS, one_utility_per_alternative, selfc=True)
ER(53, DECISIONS, [(("provenance", "atlas_peer_slugs"), SLUGS, (0, 1)), (("provenance", "fact_match_axes"), AXES, (0, 1))])


def scores_in(el, field, listname, key):
    scores, known = el.get("scores"), el.get(listname)
    if not (isinstance(scores, list) and isinstance(known, list)):
        return False
    ids = {x.get(key) for x in known if isinstance(x, dict)}
    return all(isinstance(s, dict) and s.get(field) in ids for s in scores)


EC(54, DECISIONS, lambda el, ctx: scores_in(el, "criterion_id", "criteria", "criterion_id"), selfc=True)
EC(55, DECISIONS, lambda el, ctx: scores_in(el, "alternative_id", "alternatives", "id"), selfc=True)


def utility_is_weighted_sum(el, ctx):
    """F7: utility equals the weighted sum of the normalized scores within 0.001."""
    crit, scores, vals = el.get("criteria"), el.get("scores"), dig(el, ("utility_vector", "values"))
    if not (isinstance(crit, list) and isinstance(scores, list) and isinstance(vals, list)):
        return False
    for v in vals:
        if not (isinstance(v, dict) and is_num(v.get("utility"))):
            return False
        total = 0.0
        for c in crit:
            s = next((s for s in scores if isinstance(s, dict) and s.get("alternative_id") == v.get("alternative_id")
                      and s.get("criterion_id") == c.get("criterion_id")), None)
            if s is not None:
                if not (is_num(c.get("weight")) and is_num(s.get("normalized_value"))):
                    return False
                total += c["weight"] * s["normalized_value"]
        if abs(v["utility"] - total) >= 0.001:
            return False
    return True


EC(56, DECISIONS, utility_is_weighted_sum, selfc=True)
S_min(57, "p14", ("decision_nodes",), 1)

# The decision DSM. The cells are the dependency edges of the stage.

S_literal(58, "dsm13")


def dsm_nodes_are_unique_ids(ctx):
    n = ctx.doc("dsm13").get("nodes")
    if not (LIST_MIN(2, DN_ID)(n) and len(set(n)) == len(n)):
        return ["/nodes"]
    return []


S(59, dsm_nodes_are_unique_ids, doc="dsm13")
ER(60, EDGES, [(("from",), DN_ID, False), (("to",), DN_ID, False)])
ER(61, EDGES, [(("weight",), RNG(0, 1), False)])
ER(62, EDGES, [(("relation_kind",), RELATION, False)])


def no_self_loop(el, ctx):
    return isinstance(el.get("from"), str) and isinstance(el.get("to"), str) and el["from"] != el["to"]


EC(63, EDGES, no_self_loop, selfc=True)


def ends_in(doc):
    def fn(el, ctx):
        nodes = ctx.doc(doc).get("nodes")
        return str_list(nodes) and el.get("from") in nodes and el.get("to") in nodes
    return fn


EC(64, EDGES, ends_in("dsm13"))


def edges_are_unique(ctx, items):
    seen, out = set(), []
    for eid, e in items:
        key = (hk(e.get("from")), hk(e.get("to"))) if isinstance(e, dict) else None
        if key in seen:
            out.append(eid)
        seen.add(key)
    return out


EALL(65, EDGES, edges_are_unique)

# Phase 15, dependencies.

ER(66, EDGES, [(("from",), DN_ID, False), (("to",), DN_ID, False)])
ER(67, EDGES, [(("relation",), RELATION, True)])
EC(68, EDGES, no_self_loop, selfc=True)
S_min(69, "p15", ("nodes",), 1, DN_ID)


def dependency_edges_are_acyclic(ctx):
    edges = ctx.root.get("dependency_edges")
    if not (isinstance(edges, list) and all(isinstance(e, dict) and isinstance(e.get("from"), str) and isinstance(e.get("to"), str) for e in edges)):
        raise NotRun("the dependency edges cannot be read, DN.R066 fails")
    return [] if acyclic(edges) else ["the dependency edges hold a cycle"]


S(70, dependency_edges_are_acyclic)
EC(71, EDGES, ends_in("p15"))

# Phase 16, architecture vectors. A separate document with schema_version architecture_vectors.v1.

S_literal(72, "vec16")
VEC = W("vec16", ("vectors",), "alternative_id")
ER(73, VEC, [(("alternative_id",), ALT_ID, False), (("alternative_name",), MINLEN(1), False), (("criterion_scores",), LIST_MIN(1), False)])
ER(74, VEC, [(("criterion_scores", "*", "criterion_id"), PC_ID, False), (("criterion_scores", "*", "normalized_value"), RNG(0, 1), False),
             (("criterion_scores", "*", "direction"), DIRECTION, False)])
ER(75, VEC, [(("cost_estimate_usd_monthly",), RNG(0), True)])


def vectors_score_the_same_criteria(ctx):
    vs = ctx.doc("vec16").get("vectors")
    if not (isinstance(vs, list) and vs and all(isinstance(v, dict) and isinstance(v.get("criterion_scores"), list) for v in vs)):
        raise NotRun("the vectors cannot be read, DN.R073 fails")
    ref = {hk(s.get("criterion_id")) for s in vs[0]["criterion_scores"] if isinstance(s, dict)}
    return [str(v.get("alternative_id")) for v in vs[1:] if {hk(s.get("criterion_id")) for s in v["criterion_scores"] if isinstance(s, dict)} != ref]


def vector_alternative_ids_are_unique(ctx):
    vs = ctx.doc("vec16").get("vectors")
    if not (isinstance(vs, list) and vs):
        raise NotRun("the vectors cannot be read, DN.R073 fails")
    ids = [v.get("alternative_id") for v in vs if isinstance(v, dict)]
    return SC.uniq(str(i) for i in ids if ids.count(i) > 1)


S(76, vectors_score_the_same_criteria, doc="vec16")
S(77, vector_alternative_ids_are_unique, doc="vec16")


def distinct_criteria(el, ctx):
    ids = [s.get("criterion_id") for s in el.get("criterion_scores", []) if isinstance(s, dict)] if isinstance(el.get("criterion_scores"), list) else None
    return ids is not None and len(ids) == len(set(ids))


EC(78, VEC, distinct_criteria, selfc=False)

# Phase 16, Pareto frontier. The document sits at /phases/phase_16_pareto_frontier.

ARCHV = W("p16", ("architecture_vectors",), "id")
ER(79, ARCHV, [(("id",), AV_ID, False)])
ER(80, ARCHV, [(("choices",), LIST_MIN(1), False), (("choices", "*", "decision_node_id"), DN_ID, False), (("choices", "*", "alternative_id"), ALT_ID, False)])
ER(81, ARCHV, [(("criterion_scores",), LIST_MIN(1), False), (("criterion_scores", "*", "criterion_id"), PC_ID, False), (("criterion_scores", "*", "value"), NUM, False)])
ER(82, ARCHV, [(("utility_total",), NUM, False)])
ER(83, ARCHV, [(("on_frontier",), BOOL, False)])
ER(84, W("p16", ("dominance_edges",), None, need=False), [(("dominator",), AV_ID, False), (("dominated",), AV_ID, False)])
S(85, lambda ctx: [] if LIST_MIN(1, AV_ID)(ctx.doc("p16").get("frontier_ids")) else ["/frontier_ids"], doc="p16")
S(86, lambda ctx: [] if V2_ok(ctx.doc("p16").get("dominance_math")) else ["/dominance_math"], doc="p16")


def frontier_flags_match_frontier_ids(ctx):
    d = ctx.doc("p16")
    vs, ids = d.get("architecture_vectors"), d.get("frontier_ids")
    if not (isinstance(vs, list) and all(isinstance(v, dict) and isinstance(v.get("on_frontier"), bool) for v in vs) and str_list(ids)):
        raise NotRun("on_frontier or frontier_ids cannot be read, DN.R083 or DN.R085 fails")
    flagged = {hk(v.get("id")) for v in vs if v["on_frontier"]}
    repeated = {i for i in ids if ids.count(i) > 1}
    return sorted(flagged ^ set(ids) | repeated, key=str)


S(87, frontier_flags_match_frontier_ids, doc="p16")
S(88, lambda ctx: [] if LIST_MIN(1)(ctx.doc("p16").get("frontier_ids")) else ["/frontier_ids"], doc="p16")


def dominance_edges_match_recomputation(ctx):
    d, vs = p16_vectors(ctx)
    es = d.get("dominance_edges")
    if not (isinstance(es, list) and all(isinstance(e, dict) for e in es)):
        raise NotRun("dominance_edges cannot be read, DN.R084 fails")
    want, _ = recompute_dominance(vs)
    got = {(hk(e.get("dominator")), hk(e.get("dominated"))) for e in es}
    return [f"{a}|{b}" for a, b in sorted(want ^ got, key=str)]


def frontier_ids_match_recomputation(ctx):
    d, vs = p16_vectors(ctx)
    ids = d.get("frontier_ids")
    if not str_list(ids):
        raise NotRun("frontier_ids cannot be read, DN.R085 fails")
    _, want = recompute_dominance(vs)
    return sorted(want ^ set(ids), key=str)


S(89, dominance_edges_match_recomputation, doc="p16")
S(90, frontier_ids_match_recomputation, doc="p16")
# Rows 91 and 92 cite the vector scores schema. They belong to decision-matrix and get no rule here.

# Tradespace, Pareto and sensitivity. A separate document with _schema module-4.tradespace-pareto-sensitivity.v1.

S_literal(93, "trade")
ARCH = W("trade", ("architectures",), "architecture_id")
ER(94, ARCH, [(("architecture_id",), STR, False), (("decision_selections",), STR_MAP, False)])
ER(95, ARCH, [(("metric_values",), NUM_MAP, False)])
ER(96, ARCH, [(("feasible",), BOOL, False)])
ER(97, ARCH, [(("pareto_rank",), RNG(0, None, integer=True), False)])
ER(98, ARCH, [(("dominance",), EN("dominated", "non_dominated", "weakly_dominated"), False)])


def pareto_analysis_is_shaped(ctx):
    p = ctx.doc("trade").get("pareto_analysis")
    if not isinstance(p, dict):
        return ["/pareto_analysis"]
    checks = (("non_dominated_architecture_ids", STRS, True), ("dominated_count", RNG(0, None, True), False), ("feasible_count", RNG(0, None, True), False))
    return [f"/pareto_analysis/{k}" for k, pr, opt in checks if not leaf_ok(p, (k,), pr, opt)]


S(99, pareto_analysis_is_shaped, doc="trade")


def pareto_visible_metrics_are_listed(ctx):
    p = ctx.doc("trade").get("pareto_analysis")
    v = p.get("visible_metric_ids") if isinstance(p, dict) else None
    return [] if LIST_MIN(2, lambda x: isinstance(x, str))(v) else ["/pareto_analysis/visible_metric_ids"]


S(100, pareto_visible_metrics_are_listed, doc="trade")


def fuzzy_pareto_is_shaped(ctx):
    f = ctx.doc("trade").get("fuzzy_pareto")
    if f is None:
        return []
    if not isinstance(f, dict):
        return ["/fuzzy_pareto"]
    s, out = f.get("strategy"), []
    if s not in ("rank_cutoff", "euclidean_threshold"):
        out.append("/fuzzy_pareto/strategy")
    if s == "rank_cutoff" and not RNG(1, None, True)(f.get("rank_cutoff")):
        out.append("/fuzzy_pareto/rank_cutoff")
    if s == "euclidean_threshold" and not (is_num(f.get("euclidean_threshold")) and f["euclidean_threshold"] > 0):
        out.append("/fuzzy_pareto/euclidean_threshold")
    if "additional_architecture_ids" in f and not STRS(f["additional_architecture_ids"]):
        out.append("/fuzzy_pareto/additional_architecture_ids")
    return out


S(101, fuzzy_pareto_is_shaped, doc="trade")


def weak_robustness_has_fuzzy_pareto(ctx):
    d = ctx.doc("trade")
    status, rs = status_of(ctx, "trade"), dig(d, ("sensitivity_analysis", "robustness_score"))
    if not is_num(rs):
        raise NotRun("robustness_score is missing, DN.R110 fails")
    return ["/fuzzy_pareto"] if status == "complete" and rs < 0.8 and not isinstance(d.get("fuzzy_pareto"), dict) else []


S(102, weak_robustness_has_fuzzy_pareto, doc="trade")
MINING = W("trade", ("frontier_mining",), "decision_id", need=False)
ER(103, MINING, [(("classification",), EN("driver", "passenger", "fellow_traveler", "opposed"), False)])
ER(104, MINING, [(("decision_id",), STR, False), (("classification",), STR, False), (("rationale",), STR, False)])


def tradespace_structure_is_shaped(ctx):
    t = ctx.doc("trade").get("tradespace_structure")
    if not isinstance(t, dict):
        return ["/tradespace_structure"]
    spec = {"clusters": (("cluster_id", STR), ("architecture_ids", LIST_MIN(1)), ("centroid_metric_values", NUM_MAP)),
            "strata": (("stratum_id", STR), ("dimension", STR), ("architecture_ids", LIST_MIN(1))),
            "holes": (("hole_id", STR), ("rationale", STR))}
    out = []
    for key, fields in spec.items():
        items = t.get(key, [])
        if not isinstance(items, list):
            out.append(f"/tradespace_structure/{key}")
            continue
        for i, x in enumerate(items):
            if not (isinstance(x, dict) and all(f in x and pr(x[f]) for f, pr in fields)
                    and (key != "holes" or (isinstance(x.get("metric_region"), dict) and all(
                        isinstance(r, list) and len(r) == 2 and all(is_num(n) for n in r) for r in x["metric_region"].values())))):
                out.append(f"/tradespace_structure/{key}/{i}")
    return out


S(105, tradespace_structure_is_shaped, doc="trade")
SCEN = W("trade", ("sensitivity_analysis", "scenarios"), "scenario_id")
DOE = EN("full_factorial", "fractional_factorial", "lhs", "monte_carlo")


def scenarios_are_shaped(ctx, items):
    out = [eid for eid, s in items if not (isinstance(s, dict) and all(leaf_ok(s, (k,), pr) for k, pr in (
        ("scenario_id", STR), ("label", STR), ("sampling", DOE), ("sample_count", RNG(1, None, True)), ("description", STR))))]
    return out + (["/sensitivity_analysis/scenarios"] if len(items) < 3 else [])


EALL(106, SCEN, scenarios_are_shaped)
ER(107, SCEN, [(("sampling",), DOE, False)])
PDS = W("trade", ("sensitivity_analysis", "per_decision_sensitivity"), None)
ER(108, PDS, [(("decision_id",), STR, False), (("metric_id",), STR, False), (("main_effect",), NUM, False), (("region",), EN("low", "moderate", "high"), False),
              (("derivation",), V1, False)])
ER(109, PDS, [(("region",), EN("low", "moderate", "high"), False)])
S_leaf(110, "trade", ("sensitivity_analysis", "robustness_score"), RNG(0, 1))
ER(111, W("trade", ("refactor_suggestions",), "suggestion_id", need=False),
   [(("suggestion_id",), STR, False), (("target_decision_ids",), LIST_MIN(1, lambda x: isinstance(x, str)), False), (("rationale",), STR, False),
    (("expected_impact",), STR, False)])

# Frontier mining table. A separate document with schema_version frontier_mining.v1.

S_literal(112, "mine")
ROWS = W("mine", ("rows",), "alternative_id")
ER(113, ROWS, [(("alternative_id",), ALT_ID, False), (("dominated_by",), P(lambda v: isinstance(v, list) and all(ALT_ID(x) for x in v), ["zz"], "capital letters"), False),
               (("on_frontier",), BOOL, False), (("pruning_reason",), STR, True)])


def on_frontier_matches(el, ctx):
    return isinstance(el.get("dominated_by"), list) and isinstance(el.get("on_frontier"), bool) and el["on_frontier"] == (len(el["dominated_by"]) == 0)


EC(114, ROWS, on_frontier_matches, selfc=False)


def mined_alternative_ids_are_unique(ctx):
    rows = ctx.doc("mine").get("rows")
    if not (isinstance(rows, list) and rows):
        raise NotRun("the rows cannot be read, DN.R113 fails")
    ids = [r.get("alternative_id") for r in rows if isinstance(r, dict)]
    return SC.uniq(str(i) for i in ids if ids.count(i) > 1)


S(115, mined_alternative_ids_are_unique, doc="mine")


def dominators_are_rows(el, ctx):
    ids = {r.get("alternative_id") for r in ctx.doc("mine").get("rows", []) if isinstance(r, dict)}
    return isinstance(el.get("dominated_by"), list) and all(x in ids for x in el["dominated_by"])


EC(116, ROWS, dominators_are_rows)
EC(117, ROWS, lambda el, ctx: isinstance(el.get("dominated_by"), list) and el.get("alternative_id") not in el["dominated_by"])
EC(118, ROWS, lambda el, ctx: el.get("on_frontier") is True or (el.get("on_frontier") is False and isinstance(el.get("pruning_reason"), str) and el["pruning_reason"].strip() != ""))

# Optimization patterns. A separate document with _schema module-4.optimization-patterns.v1.

S_literal(119, "opt")
S_min(120, "opt", ("sub_problems",), 1)
SUBS = W("opt", ("sub_problems",), "sub_problem_id")
PATTERNS = EN("down_selecting", "assigning", "partitioning", "permuting", "connecting", "standards_definition")
STYLES = EN("integral", "modular", "platform", "product_family")
ER(121, SUBS, [(("sub_problem_id",), STR, False), (("decision_ids",), LIST_MIN(1, lambda x: isinstance(x, str)), False)])
ER(122, SUBS, [(("pattern",), PATTERNS, False)])
ER(123, SUBS, [(("element_interactions", "*", "kind"), EN("compatibility", "synergy", "interference"), (0,)),
               (("element_interactions", "*", "weight"), NUM, (0,)), (("element_interactions", "*", "from_element_id"), STR, (0,)),
               (("element_interactions", "*", "to_element_id"), STR, (0,))])
ER(124, SUBS, [(("architecture_style",), STYLES, True)])


def pattern_gate(pattern_set, field, test):
    def fn(el, ctx):
        p = el.get("pattern")
        if not isinstance(p, str):
            return False
        return p not in pattern_set or test(el.get(field))
    return fn


EC(125, SUBS, pattern_gate(("down_selecting",), "element_interactions", lambda v: isinstance(v, list) and len(v) >= 1), selfc=False)
EC(126, SUBS, pattern_gate(("assigning", "connecting"), "architecture_style", STYLES), selfc=False)
S_leaf(127, "opt", ("composition", "operator"), EN("cartesian_product", "sequential", "hierarchical", "shared_resource"), opt=True)


def several_sub_problems_have_composition(ctx):
    d = ctx.doc("opt")
    subs = d.get("sub_problems")
    if not isinstance(subs, list):
        raise NotRun("sub_problems is missing, DN.R120 fails")
    return ["/composition"] if len(subs) > 1 and not isinstance(d.get("composition"), dict) else []


S(128, several_sub_problems_have_composition, doc="opt")


def composition_names_sub_problems(ctx, items):
    d = ctx.doc("opt")
    comp = d.get("composition")
    if comp is None:
        return []
    ids = {hk(s.get("sub_problem_id")) for s in d.get("sub_problems", []) if isinstance(s, dict)}
    refs = comp.get("sub_problem_ids") if isinstance(comp, dict) else None
    if not (isinstance(refs, list) and len(refs) >= 2):
        return ["/composition/sub_problem_ids"]
    return [str(r) for r in refs if hk(r) not in ids]


RULES.append(Rule(num_id(129), "record", lambda ctx: SC.uniq(composition_names_sub_problems(ctx, None)), doc="opt"))
S_leaf(130, "opt", ("value_function", "kind"), EN("weighted_sum", "multiplicative", "lexicographic", "satisficing"))


def value_function_has_weights(ctx):
    vf = ctx.doc("opt").get("value_function")
    kind = vf.get("kind") if isinstance(vf, dict) else None
    if kind not in ("weighted_sum", "multiplicative", "lexicographic", "satisficing"):
        raise NotRun("the value function kind is missing or not valid, DN.R130 fails")
    return [] if kind not in ("weighted_sum", "multiplicative") or NUM_MAP(vf.get("weights")) else ["/value_function/weights"]


S(131, value_function_has_weights, doc="opt")


def constraint_hardness_is_shaped(ctx):
    c = ctx.doc("opt").get("constraint_hardness")
    if not isinstance(c, dict):
        return ["/constraint_hardness"]
    checks = (("hard_constraint_ids", STRS, True), ("soft_constraint_ids", STRS, True), ("penalty_scalar", RNG(0), False))
    return [f"/constraint_hardness/{k}" for k, pr, opt in checks if not leaf_ok(c, (k,), pr, opt)]


S(132, constraint_hardness_is_shaped, doc="opt")
S_leaf(133, "opt", ("solver", "kind"), EN("exhaustive", "branch_and_bound", "genetic_algorithm", "simulated_annealing", "mip"))


def exhaustive_solver_has_few_interactions(ctx):
    d = ctx.doc("opt")
    kind, subs = dig(d, ("solver", "kind")), d.get("sub_problems")
    if kind not in ("exhaustive", "branch_and_bound", "genetic_algorithm", "simulated_annealing", "mip"):
        raise NotRun("the solver kind is missing or not valid, DN.R133 fails")
    if kind != "exhaustive":
        return []
    if not (isinstance(subs, list) and all(isinstance(s, dict) and isinstance(s.get("element_interactions", []), list) for s in subs)):
        raise NotRun("the sub-problems cannot be read, DN.R120 fails")
    total = sum(len(s.get("element_interactions", [])) for s in subs)
    return [f"{total} element interactions"] if total > 64 else []


def sub_problem_count_is_bounded(ctx):
    subs = ctx.doc("opt").get("sub_problems")
    if not isinstance(subs, list):
        raise NotRun("sub_problems is missing, DN.R120 fails")
    return [f"{len(subs)} sub-problems"] if len(subs) > 9 else []


S(134, exhaustive_solver_has_few_interactions, doc="opt")
S(135, sub_problem_count_is_bounded, doc="opt")
ER(136, W("opt", ("architect_task_assignments",), None, need=False),
   [(("task",), EN("frame_problem", "select_pattern", "compose_subproblems", "tune_value_function", "verify_constraints", "choose_solver"), False)])
S_leaf(137, "opt", ("non_dominated_architecture_ids",), STRS, opt=True)

# Phase 17b, sensitivity analysis.

ENTRIES = W("p17b", ("entries",), None)
ER(138, ENTRIES, [(("decision_node_id",), DN_ID, False), (("variance",), RNG(0), False), (("rank",), RNG(1, None, True), False),
                  (("seed",), INT, False), (("math_derivation",), V2, False)])
ER(139, ENTRIES, [(("perturbation_band_pct",), RNG(0, 100), True)])
S_leaf(140, "p17b", ("method",), EN("weight_perturbation_variance"))
S_leaf(141, "p17b", ("reproducibility_hash",), RX(r"^[a-f0-9]{8,64}$"))


def entries_of(ctx, need=("rank", "variance")):
    es = ctx.doc("p17b").get("entries")
    if not (isinstance(es, list) and es and all(isinstance(e, dict) and all(is_num(e.get(k)) for k in need) for e in es)):
        raise NotRun("the sensitivity entries cannot be read, DN.R138 fails")
    return es


def sensitivity_ranks_are_consecutive(ctx):
    ranks = sorted(e["rank"] for e in entries_of(ctx, ("rank",)))
    return [] if ranks == list(range(1, len(ranks) + 1)) else ["/entries ranks " + ",".join(str(r) for r in ranks)]


def repeated_seed_gives_one_variance(ctx):
    groups = {}
    for e in entries_of(ctx, ("variance", "seed")):
        groups.setdefault((hk(e.get("decision_node_id")), e["seed"], hk(e.get("perturbation_band_pct", 10))), []).append(e["variance"])
    return [f"{k[0]}|{k[1]}|{k[2]}" for k, vs in groups.items() if any(v != vs[0] for v in vs)]


def variance_falls_with_rank(ctx):
    es = sorted(entries_of(ctx), key=lambda e: e["rank"])
    return [f"rank {b['rank']}" for a, b in zip(es, es[1:]) if b["variance"] > a["variance"]]


S(142, sensitivity_ranks_are_consecutive, doc="p17b")
S(143, repeated_seed_gives_one_variance, doc="p17b")
S(180, variance_falls_with_rank, doc="p17b")

# Phase 19, empirical prior binding.

BIND = W("p19", ("bindings",), None)
ER(144, BIND, [(("decision_node_id",), DN_ID, False), (("alternative_id",), ALT_ID, False), (("criterion_id",), PC_ID, False)])


def bound_to_ok(el, ctx):
    b = el.get("bound_to")
    if not isinstance(b, dict):
        return False
    s = b.get("source")
    req = {"kb-8-atlas": (("entry_path", MINLEN(3)), ("field_path", MINLEN(1)), ("sample_size", RNG(0, None, True))),
           "kb-shared": (("kb_file", MINLEN(3)),), "nfr": (("nfr_id", STR),), "fmea": (("fmea_row_id", MINLEN(1)),),
           "inferred": (("rationale", MINLEN(5)),)}.get(s)
    return req is not None and all(k in b and pr(b[k]) for k, pr in req) and ("section" not in b or isinstance(b["section"], str))


EC(145, BIND, bound_to_ok, selfc=False)
EC(146, BIND, lambda el, ctx: isinstance(el.get("bound_to"), dict) and (el["bound_to"].get("source") != "nfr" or RX(r"^NFR\.[0-9]{2,}$")(el["bound_to"].get("nfr_id"))))
EC(147, BIND, lambda el, ctx: isinstance(el.get("bound_to"), dict) and (el["bound_to"].get("source") != "inferred" or MINLEN(5)(el["bound_to"].get("rationale"))))
ER(148, BIND, [(("provisional",), BOOL, True)])
ER(149, BIND, [(("hash_chain_prev",), RX(r"^[a-f0-9]{8,64}$|^GENESIS$"), False)])
S_leaf(150, "p19", ("kb_8_entries_consulted",), STRS, opt=True)

# Engine rules, from the c1v decision network engine file. A decision is judged against the engine's own fields.

ENGINE = json.loads((REFS / "m4-decision-network.json").read_text())
ENGINE_TARGETS = {d["decision_id"]: d["target_field"] for d in ENGINE["decisions"]}
TARGET = RX(r"^decision_network\[D-[0-9]{2}\]\.chosen_alternative$")
ER(151, DECISIONS, [(("inputs",), LIST_MIN(1), False), (("inputs", "*", "name"), MINLEN(1), False), (("inputs", "*", "source"), MINLEN(1), False)])


def rules_of(el):
    f = el.get("function")
    return f.get("rules") if isinstance(f, dict) and f.get("type") == "decision_tree" and isinstance(f.get("rules"), list) and f["rules"] else None


def tree_rules_ok(el, ctx):
    rs = rules_of(el)
    return rs is not None and all(isinstance(r, dict) and (
        "default" in r or (isinstance(r.get("if"), dict) and isinstance(r.get("value"), str) and is_num(r.get("base_confidence")))) for r in rs)


def tree_ends_in_default(el, ctx):
    rs = rules_of(el)
    d = rs[-1].get("default") if rs and isinstance(rs[-1], dict) else None
    return isinstance(d, dict) and isinstance(d.get("rule_id"), str) and d["rule_id"] != "" and is_num(d.get("base_confidence")) and isinstance(d.get("value"), str)


def confidence_in_range(el, ctx):
    rs = rules_of(el)
    if rs is None:
        return False
    for r in rs:
        body = r.get("default", r) if isinstance(r, dict) else None
        if not (isinstance(body, dict) and RNG(0, 1)(body.get("base_confidence"))):
            return False
    return True


def raising_modifiers_capped(el, ctx):
    ms = el.get("confidence_modifiers")
    return isinstance(ms, list) and all(isinstance(m, dict) and (not (is_num(m.get("delta")) and m["delta"] > 0) or (is_num(m.get("cap")) and m["cap"] <= 0.99)) for m in ms)


EC(152, DECISIONS, tree_rules_ok, selfc=True)
EC(153, DECISIONS, tree_ends_in_default, selfc=True)
EC(154, DECISIONS, confidence_in_range, selfc=True)
ER(155, DECISIONS, [(("confidence_modifiers",), ARR, False), (("confidence_modifiers", "*", "when"), MINLEN(1), False), (("confidence_modifiers", "*", "delta"), NUM, False)])
EC(156, DECISIONS, raising_modifiers_capped, selfc=True)
ER(158, DECISIONS, [(("target_field",), TARGET, False)])


def exists_target(engine_id):
    tf = ENGINE_TARGETS[engine_id]
    return lambda ctx: [] if any(d.get("target_field") == tf for d in decisions_of(ctx)) else [tf]


for _num, _eid in ((159, "dn_core_node_persistence"), (160, "dn_core_node_orchestration"), (161, "dn_core_node_vector_store"), (162, "dn_core_node_hosting"),
                   (163, "dn_agent_topology"), (164, "dn_reasoning_pattern"), (165, "dn_memory_pattern"), (166, "dn_convergence"),
                   (167, "dn_production_routing"), (169, "dn_compaction_strategy"), (170, "dn_guardrails_layer"), (171, "dn_eval_in_loop")):
    S(_num, exists_target(_eid))


def routing_rules_gate_batch_and_low_tiers(ctx):
    tf = ENGINE_TARGETS["dn_production_routing"]
    d = next((d for d in decisions_of(ctx) if d.get("target_field") == tf), None)
    if d is None:
        raise NotRun(f"the copy has no decision with target_field {tf}, DN.R167 fails")
    rs = rules_of(d)
    if rs is None:
        raise NotRun("the routing decision has no readable rule tree, DN.R152 fails")

    def first(test):
        return next((i for i, r in enumerate(rs) if isinstance(r, dict) and isinstance(r.get("if"), dict) and test(r["if"])), None)

    def cascade(r):
        return isinstance(r, dict) and isinstance(r.get("value"), str) and "CASCADE" in r["value"].upper()
    gates = {"batch": first(lambda c: c.get("request_cadence") == "batch"), "low": first(lambda c: c.get("scale_tier") == "low")}
    first_cascade = next((i for i, r in enumerate(rs) if cascade(r.get("default", r) if isinstance(r, dict) else r)), len(rs))
    out = [f"no {k} rule" for k, i in gates.items() if i is None]
    out += [f"the {k} rule resolves to a cascade or comes after one" for k, i in gates.items() if i is not None and (cascade(rs[i]) or i > first_cascade)]
    return out


S(168, routing_rules_gate_batch_and_low_tiers)


# The agent header and the phases holder of the c1v agent.

UPSTREAM_REFS = ("ffbd", "n2_matrix", "fmea_early", "nfrs", "constants", "kb_8_atlas")


def header_fields_are_text(ctx):
    return [jsonptr(k) for k in ("_schema", "_output_path", "produced_at", "produced_by", "system_name") if not isinstance(ctx.root.get(k), str)]


def upstream_refs_are_text(ctx):
    refs = ctx.root.get("_upstream_refs")
    if not isinstance(refs, dict):
        return ["/_upstream_refs"]
    return [f"/_upstream_refs/{k}" for k in UPSTREAM_REFS if not isinstance(refs.get(k), str)]


def phase_documents_are_held(ctx):
    ph = ctx.root.get("phases")
    if not isinstance(ph, dict):
        return ["/phases"]
    return [f"/phases/{k}" for k in PHASE_DOCS.values() if not isinstance(ph.get(k), dict)]


S(172, header_fields_are_text)
S(173, upstream_refs_are_text)
S(174, phase_documents_are_held)
ER(175, W("root", ("decision_audit",), "row_id"),
   [(("row_id",), STR, False), (("decision_node_id",), STR, False), (("model_version",), STR, False), (("kb_chunk_ids",), STRS, False),
    (("engine_rule_id",), STR, False), (("timestamp",), STR, False), (("hash_chain_prev",), STR, False), (("hash_self",), STR, False),
    (("provisional",), BOOL, False)])


def scores_have_audit_rows(el, ctx):
    """Every score is audit-logged with kb_chunk_ids and engine_rule_id (the c1v agent): one audit row per scoring event."""
    scores = el.get("scores")
    rows = ctx.root.get("decision_audit")
    if not (isinstance(scores, list) and isinstance(rows, list)):
        return False
    mine = [r for r in rows if isinstance(r, dict) and r.get("decision_node_id") == el.get("id")
            and isinstance(r.get("engine_rule_id"), str) and r["engine_rule_id"] != "" and isinstance(r.get("kb_chunk_ids"), list)]
    return len(mine) >= len(scores)


EC(176, DECISIONS, scores_have_audit_rows)
S_leaf(177, "root", ("selected_architecture_id",), MINLEN(1))
S_leaf(178, "root", ("scale_tier",), EN(*SCALE_TIERS), opt=True)
ER(181, DECISIONS, [(("provenance", "atlas_peer_slugs"), P(lambda v: isinstance(v, list) and len(v) <= 5, ["a"] * 6, "at most 5 slugs"), (0, 1))])


def phase_documents_pass_schemas(ctx):
    """The six phase documents pass their pinned generated schemas, the parsers of validateDecisionNetworkArtifact."""
    jsonschema = SC.load_jsonschema()
    ph = ctx.root.get("phases")
    if not isinstance(ph, dict):
        return ["/phases"]
    out = []
    for key, fname in PHASE_SCHEMAS.items():
        doc = ph.get(key)
        if not isinstance(doc, dict):
            out.append(f"/phases/{key}")
            continue
        schema = SC.zod_view(json.loads((REFS / fname).read_text()))
        if schema_errors(jsonschema, schema, doc):
            out.append(f"/phases/{key}")
    return out


PHASE_SCHEMAS = {"phase_14_decision_nodes": "phase-14-decision-nodes.schema.json",
                 "phase_15_decision_dependencies": "phase-15-decision-dependencies.schema.json",
                 "phase_16_pareto_frontier": "phase-16-pareto-frontier.schema.json",
                 "phase_17b_sensitivity": "phase-17b-sensitivity-analysis.schema.json",
                 "phase_19_empirical_prior_binding": "phase-19-empirical-prior-binding.schema.json",
                 "phases_11_13_vector_scores": "phases-11-13-vector-scores.schema.json"}
S(182, phase_documents_pass_schemas)


def binding_rows_chain_hashes(ctx, items):
    """The first binding row starts the chain at GENESIS and each later row names a hash. The stored rows do not hold what was hashed,
    so the hash value itself is not recomputed."""
    out = []
    for i, (eid, b) in enumerate(items):
        prev = b.get("hash_chain_prev") if isinstance(b, dict) else None
        if i == 0 and prev != "GENESIS":
            out.append(eid)
        elif i > 0 and not (isinstance(prev, str) and re.fullmatch(r"[a-f0-9]{8,64}", prev)):
            out.append(eid)
    return out


EALL(183, BIND, binding_rows_chain_hashes)

# The persisted payload of the c1v decision network node.

ASSIGN = W("root", ("payload", "decision_node_assignments"), mode="map")
ER(184, ASSIGN, [(("value",), STR, False), (("status",), STR, False)])
ER(185, ASSIGN, [(("confidence",), NUM, False), (("matched_rule_id",), STR, False), (("grounding",), P(lambda v: v is not None, None, "present"), False)])


def payload_holds_tier_and_priors(ctx):
    p = ctx.root.get("payload")
    if not isinstance(p, dict):
        return ["/payload"]
    return [f"/payload/{k}" for k in ("scale_tier", "atlas_or_ladder_priors") if p.get(k) is None]


S(186, payload_holds_tier_and_priors)
ER(187, W("root", ("payload", "methodology_citations"), None, need=False),
   [(("kbSource",), STR, False), (("module",), STR, False), (("phase",), STR, False),
    (("section",), P(lambda v: v is None or isinstance(v, str), 7, "a string or null"), False),
    (("content",), P(lambda v: isinstance(v, str) and len(v) <= 500, "x" * 501, "at most 500 characters"), False),
    (("chunkIndex",), INT, False), (("similarity",), NUM, False)])

# Tradespace rows.


def architecture_count_is_five_to_seven(ctx):
    n = ctx.doc("trade").get("architectures")
    if not isinstance(n, list):
        raise NotRun("architectures is missing, DN.R094 fails")
    return [] if 5 <= len(n) <= 7 else [f"{len(n)} architectures"]


S(196, architecture_count_is_five_to_seven, doc="trade")


def excluded_when_violating(el, ctx):
    """Records with violates_logical_constraint true stay out of the Pareto analysis."""
    ids = dig(ctx.doc("trade"), ("pareto_analysis", "non_dominated_architecture_ids"))
    ids = [] if ids is MISSING else ids
    return str_list(ids) and not (el.get("violates_logical_constraint") is True and el.get("architecture_id") in ids)


EC(197, ARCH, excluded_when_violating)


def utopia_point_matches_metrics(ctx):
    d = ctx.doc("trade")
    p = d.get("pareto_analysis")
    u = p.get("utopia_point") if isinstance(p, dict) else None
    if not NUM_MAP(u) or not u:
        return ["/pareto_analysis/utopia_point"]
    metrics = {hk(m.get("metric_id")): m.get("higher_is_better") for m in ctx.root.get("metrics", []) if isinstance(m, dict)}
    archs = d.get("architectures") if isinstance(d.get("architectures"), list) else []
    out = []
    for mid, best in u.items():
        vals = [a["metric_values"][mid] for a in archs if isinstance(a, dict) and isinstance(a.get("metric_values"), dict) and is_num(a["metric_values"].get(mid))]
        if vals and isinstance(metrics.get(mid), bool) and abs(best - (max(vals) if metrics[mid] else min(vals))) > 1e-9:
            out.append(f"/pareto_analysis/utopia_point/{mid}")
    return out


S(198, utopia_point_matches_metrics, doc="trade")


def main_effect_matches(el, ctx):
    """Sensitivity of a decision is the sum over its options k of |mean(metric | option k) - mean(metric | other options)|."""
    archs = ctx.doc("trade").get("architectures")
    if not (isinstance(archs, list) and is_num(el.get("main_effect"))):
        return False
    pts = [(a["decision_selections"].get(el.get("decision_id")), a["metric_values"].get(el.get("metric_id")))
           for a in archs if isinstance(a, dict) and isinstance(a.get("decision_selections"), dict) and isinstance(a.get("metric_values"), dict)]
    pts = [(k, v) for k, v in pts if k is not None and is_num(v)]
    if not pts:
        return False
    total = 0.0
    for k in {k for k, _ in pts}:
        inside, outside = [v for kk, v in pts if kk == k], [v for kk, v in pts if kk != k]
        if outside:
            total += abs(sum(inside) / len(inside) - sum(outside) / len(outside))
    return abs(el["main_effect"] - total) <= 1e-6


EC(201, PDS, main_effect_matches)


def value_function_metrics_are_two_to_five(ctx):
    ms = dig(ctx.doc("opt"), ("value_function", "metrics"))
    return [] if LIST_MIN(2)(ms) and len(ms) <= 5 else ["/value_function/metrics"]


S(202, value_function_metrics_are_two_to_five, doc="opt")

# The rules the plan adds. DN.A1 has no G-1 row.


def has_edge(el, ctx):
    edges = ctx.root.get("dependency_edges", [])
    return isinstance(edges, list) and any(isinstance(e, dict) and el.get("id") in (e.get("from"), e.get("to")) for e in edges)


EC("DN.A1", DECISIONS, has_edge)

# No rule for these G-1 rows. Each reason is in the report to the lead.
NO_RULE = {
    "DN.R006": "the contract's zod_view ignores unknown keys, as Zod does, and DN.R172 to DN.R178 need root keys the schema does not name",
    "DN.R091": "belongs to decision-matrix: the row cites the vector scores schema",
    "DN.R092": "belongs to decision-matrix: the row cites the vector scores schema",
    "DN.R157": "the engine file names auto_fill_threshold but no status value or confidence field that fills a decision",
    "DN.R179": "the pruning log lives in agent state (state.pruningLog), not in a named field of the artifact",
    "DN.R188": "needs to know whether a run was real",
    "DN.R189": "judges the persisted runtime status of a graph node, not a design field",
    "DN.R190": "derives a flag from persona pain scores, which no stage of the design holds",
    "DN.R191": "derives a flag from persona pain scores, which no stage of the design holds",
    "DN.R192": "the source names no field for the numeric specification",
    "DN.R193": "the source names no field for the reason a tree is chosen",
    "DN.R194": "the source names no field for the boundary tag or the coupling signature",
    "DN.R195": "needs a reading of what a decision cites, and the source names no field",
    "DN.R199": "a default value cannot be judged on stored values",
    "DN.R200": "the source classes differ from the schema enum and the frequency fields have no name in any schema",
}


# The report, apply and draw.

def schema_errors(jsonschema, schema, doc):
    validator = jsonschema.validators.validator_for(schema)(schema)
    return sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def run_rule(report, rule, ctx):
    try:
        failing = rule.run(ctx)
    except NotRun as e:
        report.not_run(rule.rid, rule.rid, rule.cls, str(e))
        return
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        report.not_run(rule.rid, rule.rid, rule.cls, f"the rule could not read the copy: {type(e).__name__} {e}")
        return
    if rule.cls == "record":
        report.per_record(rule.rid, rule.rid, failing)
    else:
        report.rule(rule.rid, rule.rid, "stage", failing)


def s1(ctx, report, jsonschema):
    """DN.S1 and DN.S1.root: the copy against the pinned foundations schema, through zod_view as apply does."""
    path = REFS / f"{FOUNDATIONS}.schema.json"
    schema = SC.zod_view(json.loads(path.read_text()))
    report.source(f"skills/decision-network/references/{path.name}", PRD_COMMIT, SC.sha256_bytes(path))
    by_element, at_root = [], []
    for e in schema_errors(jsonschema, schema, ctx.root):
        where = list(e.absolute_path)
        lst = ctx.root.get(where[0]) if where and where[0] in ("decisions", "constraints") else None
        el = lst[where[1]] if len(where) > 1 and isinstance(lst, list) and is_int(where[1]) and where[1] < len(lst) else None
        eid = el.get("id") if isinstance(el, dict) else None
        if isinstance(eid, str) and eid:
            by_element.append(eid)
        else:
            at_root.append((jsonptr(*where) if where else "(root)") + ": " + e.message[:300])
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", SC.uniq(by_element))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", at_root)


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    ctx = Ctx(args.docs)
    for rule in RULES:
        run_rule(report, rule, ctx)
    s1(ctx, report, jsonschema)
    for name in sorted(set(PHASE_SCHEMAS.values())):
        report.source(f"skills/decision-network/references/{name}", PRD_COMMIT, SC.sha256_bytes(REFS / name))
    report.source("skills/decision-network/references/m4-decision-network.json", SCHEMA_COMMIT, SC.sha256_bytes(REFS / "m4-decision-network.json"))


def apply(records, args):
    """A record of a stage list gets every self-contained record rule. Stage effects and the allocation patch get the shape check only."""
    out = SC.record_shape_problems(records, None)
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            continue
        rid = r["id"]
        if r.get("kind") == "stage_effect" or r.get("action", "add") == "retire":
            continue
        if not RECORD_ID.match(rid):
            out.append(f"{rid}: the ID does not match {RECORD_ID.pattern}")
            continue
        body = r.get("body")
        if not isinstance(body, dict):
            continue
        if rid.startswith(("P15N.", "DSMN.")):  # a record of a nodes list: the element is the decision ID and the body is ignored
            if r.get("action", "add") != "add":
                out.append(f"{rid}: a nodes list record is add or retire")
            continue
        if rid.startswith("DNRA."):
            if not isinstance(body.get("functions"), dict):
                out.append(f"{rid}: field functions must map requirement IDs to their function lists")
            continue
        lst = ("decisions" if rid.startswith("DN.") else "dependency_edges" if rid.startswith("EDGE-")
               else "decision_audit" if rid.startswith("AUD.") else "constraints")
        el = {**body, "row_id": rid[len("AUD."):]} if lst == "decision_audit" else {**body, "id": rid}
        out += [f"{rid}: {rule.rid} fails ({rule.rid})" for rule in RULES if rule.lst == lst and rule.fn and not element_ok(rule.fn, el, None)]
        if lst in ("decisions", "constraints"):  # the foundations schema has an element form for decisions and constraints. apply uses it, as check does.
            out += element_schema_problems(rid, el, lst)
    return out


def element_schema_problems(rid, el, lst):
    jsonschema = SC.load_jsonschema()
    item = SC.zod_view(json.loads((REFS / f"{FOUNDATIONS}.schema.json").read_text()))["properties"][lst]["items"]
    return [f"{rid}: {PREFIX}.S1 {'/'.join(str(p) for p in e.absolute_path) + ': ' if e.absolute_path else ''}{e.message[:200]}"
            for e in schema_errors(jsonschema, item, el)]


def draw_dsl(root):
    """One node per decision and one connector per dependency edge."""
    ds = [d for d in root.get("decisions", []) if isinstance(d, dict) and isinstance(d.get("id"), str)]
    es = [e for e in root.get("dependency_edges", []) if isinstance(e, dict)]
    ids = {d["id"] for d in ds}
    loose = [str(e.get("id")) for e in es if e.get("from") not in ids or e.get("to") not in ids]
    if loose:
        raise SC.BadInput("these edges name a decision the copy does not hold: " + ", ".join(loose))
    oid = lambda x: x.lower().replace(".", "-")
    q = lambda s: '"' + str(s).replace('"', "'") + '"'
    title = f"{root.get('system_name', 'System')} decision network"
    out = ["flowchart right", "icons: off"]
    out += [f"{oid(d['id'])} = {q(d['id'] + ' ' + str(d.get('name') or d.get('title') or ''))} [#e0e0e0]" for d in ds]
    out += [f"{oid(e['from'])} -> {oid(e['to'])}" + (f" : {q(e['relation'])}" if isinstance(e.get("relation"), str) else "") for e in es]
    return title, "\n".join(out) + "\n"


def contract_draw(args):
    ctx = Ctx(args.docs)
    title, dsl = draw_dsl(ctx.root)
    return SC.scene_from_ofk([(title, dsl)], title)


def main(argv=None):
    print("decision_network.py has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


if __name__ == "__main__":
    sys.exit(SC.main(STAGE, sys.argv[1:], main, apply=apply, check=contract_check, draw=contract_draw))
