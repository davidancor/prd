"""Core constants, predicates, context loader, and rule builders for decision-network."""
from dataclasses import dataclass
import json
import math
import pathlib
import re
import types
from typing import Any, Callable

import stage_contract as SC
from rule_engine import NotRun

HERE = pathlib.Path(__file__).resolve().parent
REFS = HERE.parent / "references"
STAGE, PREFIX = "decision-network", "DN"
MAIN_FILE = "decision-network-[0-9]*.json"
SCHEMA_COMMIT = "cfa37cd7"
PRD_COMMIT = "prd-2026-11-17"
FOUNDATIONS = "decision-network-foundations"
RECORD_ID = re.compile(r"^(DN\.\d+|EDGE-\d+|C\d{2,}|DNRA\..+|AUD\.DN\.\d+\.\d+|P15N\.DN\.\d+|DSMN\.DN\.\d+)$")

MISSING = object()
EXISTS = "exists"


class P:
    """Predicate carrying a failing sample `bad` for automated rule-mutation tests."""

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


def RNG(lo, hi=None):
    return P(lambda v: is_num(v) and v >= lo and (hi is None or v <= hi), hi + 1 if hi is not None else lo - 1, f"a number from {lo} to {hi}")


def RNG_INT(lo, hi=None):
    return P(lambda v: is_int(v) and v >= lo and (hi is None or v <= hi), hi + 1 if hi is not None else lo - 1, f"an integer from {lo} to {hi}")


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
UTILITY_FORMULA = "U(a) = Σ w_c · score(a,c)"
SCORE_SITES = (("scores", "*", "math_derivation"), ("utility_vector", "math_derivation"))
G1_ROWS = tuple(f"DN.R{n:03d}" for n in range(1, 203))

PHASE_DOCS = types.MappingProxyType({
    "p14": "phase_14_decision_nodes",
    "p15": "phase_15_decision_dependencies",
    "p16": "phase_16_pareto_frontier",
    "p17b": "phase_17b_sensitivity",
    "p19": "phase_19_empirical_prior_binding",
    "p1113": "phases_11_13_vector_scores",
})
LITERAL_DOCS = types.MappingProxyType({
    "dsm13": ("schema_version", "decision_dsm.v1", "DN.R058"),
    "vec16": ("schema_version", "architecture_vectors.v1", "DN.R072"),
    "mine": ("schema_version", "frontier_mining.v1", "DN.R112"),
    "trade": ("_schema", "module-4.tradespace-pareto-sensitivity.v1", "DN.R093"),
    "opt": ("_schema", "module-4.optimization-patterns.v1", "DN.R119"),
})
STAGE_LISTS = frozenset({"decisions", "constraints", "dependency_edges", "decision_audit"})
PHASE_SCHEMAS = types.MappingProxyType({
    "phase_14_decision_nodes": "phase-14-decision-nodes.schema.json",
    "phase_15_decision_dependencies": "phase-15-decision-dependencies.schema.json",
    "phase_16_pareto_frontier": "phase-16-pareto-frontier.schema.json",
    "phase_17b_sensitivity": "phase-17b-sensitivity-analysis.schema.json",
    "phase_19_empirical_prior_binding": "phase-19-empirical-prior-binding.schema.json",
    "phases_11_13_vector_scores": "phases-11-13-vector-scores.schema.json",
})
NO_RULE = types.MappingProxyType({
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
})


def dig(obj, path):
    for key in path:
        if isinstance(obj, dict) and key in obj:
            obj = obj[key]
        elif isinstance(obj, list) and is_int(key) and 0 <= key < len(obj):
            obj = obj[key]
        else:
            return MISSING
    return obj


def _walk_at(val, path, state):
    absent_ok, depth = state
    if not path:
        yield True, val
        return
    key, rest = path[0], path[1:]
    if key == "*":
        if not isinstance(val, list):
            if depth not in absent_ok:
                yield False, None
            return
        for item in val:
            yield from _walk_at(item, rest, (absent_ok, depth + 1))
        return
    if not isinstance(val, dict) or key not in val:
        if depth not in absent_ok:
            yield False, None
        return
    yield from _walk_at(val[key], rest, (absent_ok, depth + 1))


def walk(val, path, absent_ok=()):
    """Every (found, value) the path reaches. '*' fans out over a list."""
    yield from _walk_at(val, path, (absent_ok, 0))


def leaf_ok(el, check):
    """Evaluate a (path, pred, opt) leaf check against el."""
    path, pred, opt = check
    absent_ok = (len(path) - 1,) if opt is True else (tuple(opt) if opt else ())
    return all(found and pred(val) for found, val in walk(el, path, absent_ok))


def hk(val):
    """A hashable stand-in for any JSON value, so a malformed ID cannot crash a set."""
    return val if isinstance(val, (str, int, float, bool, type(None))) else json.dumps(val, sort_keys=True)


def jsonptr(*parts):
    return "/" + "/".join(str(p) for p in parts)


@dataclass(frozen=True)
class W:
    """A list (or map, or matrix) of elements that a record rule judges, inside one document."""

    doc: str
    path: tuple[str, ...]
    idkey: str | None = None
    mode: str = "list"
    need: bool = True

    def label(self):
        return f"{self.doc}:{jsonptr(*self.path)}"


DECISIONS = W("root", ("decisions",), "id", need=True)
CONSTRAINTS = W("root", ("constraints",), "id", need=False)
EDGES = W("root", ("dependency_edges",), "id", need=False)


def _matrix_items(val, label):
    if not isinstance(val, dict) or not all(isinstance(row, dict) for row in val.values()):
        raise NotRun(f"{label} is not a matrix of objects")
    return [(f"{r}|{c}", cell) for r, row in val.items() for c, cell in row.items()]


def _list_items(val, w):
    if not isinstance(val, list):
        raise NotRun(f"{w.label()} is not a list")
    out = []
    for i, el in enumerate(val):
        eid = el.get(w.idkey) if w.idkey and isinstance(el, dict) else None
        out.append((eid if isinstance(eid, str) and eid else f"{w.label()}/{i}", el))
    return out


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
            doc = self.docs[fname]
            if isinstance(doc, dict) and doc.get(key) == value:
                return doc
        return None

    def doc(self, name):
        doc = self.find(name)
        if doc is None:
            if name in PHASE_DOCS:
                raise NotRun(f"the copy has no /phases/{PHASE_DOCS[name]}, DN.R174 fails")
            key, value, rule = LITERAL_DOCS[name]
            raise NotRun(f"the copy has no document with {key} {value}, {rule} fails")
        return doc

    def items(self, w):
        """The (id, element) pairs of a W. NotRun when the document or a required list is absent."""
        doc = self.doc(w.doc)
        parent = dig(doc, w.path[:-1])
        if parent is MISSING or not isinstance(parent, dict):
            raise NotRun(f"{jsonptr(*w.path[:-1]) if len(w.path) > 1 else 'the document'} is missing in {w.doc}")
        val = parent.get(w.path[-1], MISSING)
        if val is MISSING or val is None:
            if w.need:
                raise NotRun(f"{w.label()} is missing")
            return []
        if w.mode == "matrix":
            out = _matrix_items(val, w.label())
        elif w.mode == "map":
            if not isinstance(val, dict):
                raise NotRun(f"{w.label()} is not an object")
            out = list(val.items())
        else:
            out = _list_items(val, w)
        if w.need and not out:
            raise NotRun(f"{w.label()} is empty")
        return out


@dataclass(frozen=True)
class Rule:
    rid: str
    cls: str
    run: Callable[[Any], Any]
    spec: tuple | None = None
    lst: str | None = None
    fn: Callable[[Any, Any], Any] | None = None
    need: bool = False
    doc: str = "root"


def num_id(num):
    return num if isinstance(num, str) else f"DN.R{num:03d}"


def element_ok(fn, el, ctx):
    """An element that is not an object, or that the test cannot read, fails. A NotRun from the test goes up."""
    try:
        return isinstance(el, dict) and bool(fn(el, ctx))
    except (TypeError, AttributeError, KeyError, ValueError, IndexError):
        return False


def element_run(w, fn):
    return lambda ctx: SC.uniq(eid for eid, el in ctx.items(w) if not element_ok(fn, el, ctx))


def _stage_list(w):
    return w.path[0] if w.doc == "root" and len(w.path) == 1 and w.path[0] in STAGE_LISTS else None


def er(num, w, checks):
    """Record rule of leaf checks: (path, pred, opt). Self-contained, so apply runs it on stage-list records."""
    def fn(el, _ctx):
        return isinstance(el, dict) and all(leaf_ok(el, chk) for chk in checks)

    return Rule(num_id(num), "record", element_run(w, fn), spec=("leaf", w, checks), lst=_stage_list(w), fn=fn, need=w.need, doc=w.doc)


def ec(num, w, fn):
    """Record rule with custom test per element that may read outside the element."""
    return Rule(num_id(num), "record", element_run(w, fn), need=w.need, doc=w.doc)


def ec_self(num, w, fn):
    """Self-contained record rule with custom test per element (runs in apply too)."""
    return Rule(num_id(num), "record", element_run(w, fn), lst=_stage_list(w), fn=fn, need=w.need, doc=w.doc)


def eall(num, w, run):
    """Record rule judging the whole list at once."""
    return Rule(num_id(num), "record", lambda ctx: SC.uniq(run(ctx, ctx.items(w))), need=w.need, doc=w.doc)


def sr(num, fn, doc="root"):
    """Stage rule."""
    return Rule(num_id(num), "stage", fn, doc=doc)


def s_leaf(num, target, pred):
    doc, path = target
    ptr = jsonptr(*path)

    def run(ctx):
        val = dig(ctx.doc(doc), path)
        return [] if val is not MISSING and pred(val) else [ptr]

    return Rule(num_id(num), "stage", run, spec=("sleaf", doc, path, pred, False), doc=doc)


def s_leaf_opt(num, target, pred):
    doc, path = target
    ptr = jsonptr(*path)

    def run(ctx):
        val = dig(ctx.doc(doc), path)
        return [] if val is MISSING or pred(val) else [ptr]

    return Rule(num_id(num), "stage", run, spec=("sleaf", doc, path, pred, True), doc=doc)


def s_keys(num, keys, doc="root"):
    return Rule(num_id(num), "stage", lambda ctx: [jsonptr(k) for k in keys if ctx.doc(doc).get(k) is None], spec=("keys", doc, keys), doc=doc)


def s_min(num, target, bound):
    doc, path = target
    n, item = bound if isinstance(bound, tuple) else (bound, None)
    ptr = jsonptr(*path)
    return Rule(num_id(num), "stage", lambda ctx: [] if LIST_MIN(n, item)(dig(ctx.doc(doc), path)) else [ptr], spec=("min", doc, path, n, item), doc=doc)


def s_literal(num, name):
    key, value, _ = LITERAL_DOCS[name]
    return Rule(num_id(num), "stage", lambda ctx: [] if ctx.find(name) is not None else [f"no document in the copy has {key} {value}"], spec=("literal", name))


def V1_ok(val):
    return (
        isinstance(val, dict) and isinstance(val.get("formula"), str) and isinstance(val.get("kb_source"), str)
        and isinstance(val.get("inputs", {}), dict)
        and all(isinstance(x, str) or is_num(x) for x in val.get("inputs", {}).values())
    )


def V2_ok(val):
    if not V1_ok(val):
        return False
    shape = val.get("result_shape", "scalar")
    if shape not in SHAPES:
        return False
    vec, graph = val.get("result_vector"), val.get("result_graph")
    if vec is not None and not (isinstance(vec, list) and all(is_num(x) for x in vec)):
        return False
    if shape == "vector" and vec is None:
        return False
    if graph is not None and not (
        isinstance(graph, dict) and str_list(graph.get("nodes")) and isinstance(graph.get("edges"), list)
        and all(isinstance(e, dict) and isinstance(e.get("from"), str) and isinstance(e.get("to"), str)
                and e.get("kind") in ("dominates", "depends_on", "inferred") for e in graph["edges"])
    ):
        return False
    return not (shape == "graph" and graph is None)


V1 = P(V1_ok, {}, "a math derivation with formula and kb_source")
V2 = P(V2_ok, {"formula": "f", "kb_source": "k", "result_shape": "zz"}, "a math derivation V2")
SLUGS = P(lambda v: isinstance(v, list) and all(isinstance(x, str) and re.match(r"^[a-z][a-z0-9-]*$", x) for x in v), ["Bad Slug"], "slugs")
AXES = P(lambda v: isinstance(v, list) and all(x in ("deployment_target", "data_shape", "ai_workload") for x in v), ["zz"], "fact match axes")
STR_MAP = P(lambda v: isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()), [], "a map of strings")
NUM_MAP = P(lambda v: isinstance(v, dict) and all(isinstance(k, str) and is_num(x) for k, x in v.items()), [], "a map of numbers")


def decisions_of(ctx):
    ds = ctx.root.get("decisions")
    return [x for x in ds if isinstance(x, dict)] if isinstance(ds, list) else []


def status_of(ctx, doc="root"):
    val = ctx.doc(doc).get("_phase_status")
    if val not in PHASE_STATUS:
        raise NotRun("_phase_status is missing or not valid, DN.R001 fails" if doc == "root" else "_phase_status of the document is missing")
    return val


def cond_kind(kind, checks):
    """Constraint fields that one kind of constraint needs."""
    def fn(el, _ctx):
        k = el.get("kind")
        return isinstance(k, str) and (k != kind or all(leaf_ok(el, chk) for chk in checks))

    return fn


def metric_gate(el, _ctx):
    ck = el.get("computation_kind")
    if ck == "equation":
        return V1_ok(el.get("equation_ref"))
    if ck == "lookup":
        return isinstance(el.get("lookup_table_ref"), str) and el["lookup_table_ref"] != ""
    return ck in ("additive", "multiplicative")


def _dfs_acyclic(start, adj, color):
    stack = [(start, iter(adj.get(start, ())))]
    color[start] = 1
    while stack:
        node, it = stack[-1]
        for nxt in it:
            if color[nxt] == 1:
                return False
            if color[nxt] == 0:
                color[nxt] = 1
                stack.append((nxt, iter(adj.get(nxt, ()))))
                break
        else:
            color[node] = 2
            stack.pop()
    return True


def acyclic(edges):
    adj, nodes = {}, set()
    for edge in edges:
        adj.setdefault(edge["from"], []).append(edge["to"])
        nodes.update((edge["from"], edge["to"]))
    color = {n: 0 for n in nodes}
    return all(color[start] or _dfs_acyclic(start, adj, color) for start in nodes)


def _dominates(a_scores, b_scores, cids):
    gt = False
    for cid in cids:
        av, bv = a_scores.get(cid), b_scores.get(cid)
        if av is None or bv is None or av < bv:
            return False
        if av > bv:
            gt = True
    return gt


def recompute_dominance(vectors):
    """The dominance edges and the frontier of the Pareto frontier phase."""
    maps = {v["id"]: {s["criterion_id"]: s["value"] for s in v["criterion_scores"]} for v in vectors}
    cids = {c for m in maps.values() for c in m}
    edges, dominated = set(), set()
    for a in vectors:
        for b in vectors:
            if a["id"] != b["id"] and _dominates(maps[a["id"]], maps[b["id"]], cids):
                edges.add((a["id"], b["id"]))
                dominated.add(b["id"])
    return edges, {v["id"] for v in vectors} - dominated


def p16_vectors(ctx):
    """The architecture vectors of the Pareto document, or NotRun when their shape blocks recomputation."""
    doc = ctx.doc("p16")
    vs = doc.get("architecture_vectors")
    ok = isinstance(vs, list) and vs and all(
        isinstance(v, dict) and isinstance(v.get("id"), str) and isinstance(v.get("criterion_scores"), list)
        and all(isinstance(s, dict) and isinstance(s.get("criterion_id"), str) and is_num(s.get("value")) for s in v["criterion_scores"])
        for v in vs
    )
    if not ok:
        raise NotRun("the architecture vectors cannot be read, DN.R079 or DN.R081 fails")
    return doc, vs


def scores_in(el, field, target):
    listname, key = target
    scores, known = el.get("scores"), el.get(listname)
    if not (isinstance(scores, list) and isinstance(known, list)):
        return False
    ids = {x.get(key) for x in known if isinstance(x, dict)}
    return all(isinstance(s, dict) and s.get(field) in ids for s in scores)
