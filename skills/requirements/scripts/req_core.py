"""Shared helpers, schema loaders, and copy context for the requirements stage."""
from __future__ import annotations

from dataclasses import dataclass
import fnmatch
import functools
import json
import pathlib
import re
import sys
import types

_CHANGE_SCRIPTS = str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
REF = HERE.parent / "references"
STAGE, PREFIX = "requirements", "REQ"
P = PREFIX + ".R"
C1V_COMMIT = "cfa37cd7"
PRD_COMMIT = "prd-2026-11-17"
REQ_FILE, CON_FILE, BUD_FILE, DEC_FILE = "requirements-[0-9]*.json", "constants-*.json", "budgets-*.json", "decisions-*.json"
FLOWS_FILE, UCB_FILE = "data-flows-v1-*.json", "use-case-behaviors-*.json"
RECORD_IDS = types.MappingProxyType({
    "FR": r"^FR-\d+$", "NFR": r"^NFR-\d+$", "PAR": r"^PAR-\d+$", "BUD": r"^BUD-\d+$", "DEC": r"^DEC-\d+$",
})
PINNED_SCHEMAS = (
    "phase-0-ingest", "phase-6-requirements-table", "phase-7-rules-audit", "phase-8-constants-table",
    "phase-9-delve-and-fix", "phase-12-final-review", "phase-12-ffbd-handoff", "requirements-needs-goals", "nfrs-v21",
)
GENERATED_SCHEMA = "nfrs-v21"
PINNED_ENGINES = ("m2-nfr", "m2-constants")
WIDER_REFS = types.MappingProxyType({r"^DE\.[0-9]{2}$": r"^DE\.[0-9]{2,}$", r"^FM\.[0-9]{2}$": r"^FM\.[0-9]{2,}$"})
ISO_8601 = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?)?$")
FINAL, HANDOFF, NEEDS_GOALS = "phase-12-final-review", "phase-12-ffbd-handoff", "requirements-needs-goals"
BASE, ALL3, AUDIT, TEXTED = ("FR", "PAR"), ("FR", "NFR", "PAR"), ("FR", "NFR"), ("FR", "NFR")
NotRun = RE.NotRun

ARTIFACT = types.MappingProxyType({
    "ingest": (("intake_summary", "carried_constants"), "phase-0-ingest", "phase 0 ingest summary"),
    "final": (("verdict", "verdict_rationale", "review_flags"), "phase-12-final-review", "phase 12 final review"),
    "packet": (("operational_primitives",), "phase-12-ffbd-handoff", "phase 12 FFBD handoff packet"),
    "needs_goals": (("beneficiaries", "stakeholders", "needs", "problem_statement"), "requirements-needs-goals", "needs and goals extension"),
    "context": (("scope_tree_functions", "module_1_artifacts_referenced"), "system_context_summary", "system context summary"),
    "review": (("checklist_results", "ready_for_module_3"), "module_2_final_review", "module 2 final review file"),
    "handoff": (("use_case_flows", "cross_cutting_concerns"), "ffbd_handoff", "FFBD handoff file"),
    "delving": (("contractor_test_gaps", "lens_gaps", "category_gaps"), "delving_report", "delving report"),
})
POP = types.MappingProxyType({"FR": lambda c: c.fr, "NFR": lambda c: c.nfr, "PAR": lambda c: c.par})


@dataclass(frozen=True)
class FieldQuery:
    """Schema, nested path, field names, and display prefix for field validation."""

    schema: dict
    names: tuple[str, ...]
    path: tuple[str, ...] = ()
    label: str = ""


def as_list(v):
    return v if isinstance(v, list) else []


def dicts(v):
    return [x for x in as_list(v) if isinstance(x, dict)]


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def text_ok(v):
    return isinstance(v, str) and v.strip() != ""


def str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def rid_of(r, i=0):
    return str(r["id"]) if r.get("id") is not None else f"#{i}"


def js_str(v):
    """JavaScript String(v), for the engine number compare of the c1v NFR schema."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def tv(r):
    return r.get("target_value") if isinstance(r.get("target_value"), dict) else None


def strings_of(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from strings_of(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings_of(x)


def widen_refs(node):
    """Read DE.NN and FM.NN patterns with two digits or more."""
    if isinstance(node, dict):
        if node.get("pattern") in WIDER_REFS:
            node["pattern"] = WIDER_REFS[node["pattern"]]
        for v in node.values():
            widen_refs(v)
    elif isinstance(node, list):
        for v in node:
            widen_refs(v)
    return node


@functools.lru_cache(maxsize=None)
def pinned(name):
    """A pinned c1v JSON Schema through the Zod view."""
    return SC.zod_view(widen_refs(json.loads((REF / "schemas" / f"{name}.schema.json").read_text())))


@functools.lru_cache(maxsize=None)
def engine_file(name):
    return json.loads((REF / "engines" / f"{name}.json").read_text())


@functools.lru_cache(maxsize=None)
def engine_decisions():
    """target_field -> the decision of the pinned m2-nfr.json or m2-constants.json."""
    return {d["target_field"]: d for n in PINNED_ENGINES for d in engine_file(n)["decisions"]}


@functools.lru_cache(maxsize=256)
def _validator_for(schema_json: str):
    schema = json.loads(schema_json)
    js = SC.load_jsonschema()
    return js.validators.validator_for(schema)(schema)


def problems(schema, value, limit=8):
    """Every way the value breaks the pinned subschema, up to a limit."""
    validator = _validator_for(json.dumps(schema, sort_keys=True))
    errors = sorted(validator.iter_errors(value), key=lambda e: ([str(p) for p in e.absolute_path], e.message))
    return [e.message[:160] for e in errors[:limit]]


def problem(schema, value):
    """The first way the value breaks the pinned subschema, or None."""
    found = problems(schema, value, 1)
    return found[0] if found else None


def field_issues(obj, query: FieldQuery):
    """Validate named fields of obj against query.schema."""
    props, req = query.schema.get("properties", {}), query.schema.get("required", [])
    out = []
    for n in query.names:
        if n not in obj:
            if n in req:
                out.append(f"{query.label}{n} is missing")
            continue
        why = problem(props[n], obj[n])
        if why:
            out.append(f"{query.label}{n}: {why}")
    return out


def nested_issues(obj, query: FieldQuery):
    """Validate named fields at query.path inside query.schema."""
    s_node, o_node = query.schema, obj
    for k in query.path:
        if not isinstance(o_node, dict) or k not in o_node:
            return [f"{query.label}{'/'.join(query.path)} is missing"] if k in s_node.get("required", []) else []
        s_node, o_node = s_node["properties"][k], o_node[k]
    if not isinstance(o_node, dict):
        return [f"{query.label}{'/'.join(query.path)} is not an object"]
    return field_issues(o_node, FieldQuery(s_node, query.names, (), query.label))


def fr_row():
    return pinned("phase-6-requirements-table")["properties"]["rows"]["items"]


def con_row():
    return pinned("phase-8-constants-table")["properties"]["rows"]["items"]


def nfr_row():
    return pinned("nfrs-v21")["properties"]["nfrs"]["items"]


def math_schema():
    return fr_row()["properties"]["math_derivation"]


def audit_row():
    return pinned("phase-7-rules-audit")["properties"]["rows"]["items"]


def delve_row():
    return pinned("phase-9-delve-and-fix")["properties"]["rows"]["items"]


def derived_types():
    branches = fr_row()["properties"]["derived_from"]["anyOf"]
    return {b["properties"]["type"]["const"]: b["properties"]["ref"]["pattern"] for b in branches}


def typed(r, kind):
    d = r.get("derived_from")
    return isinstance(d, dict) and d.get("type") == kind and isinstance(d.get("ref"), str)


def artifact(c, name):
    keys, frag, what = ARTIFACT[name]
    found = [(n, d) for n, d in c.docs.items() if isinstance(d, dict)
             and (any(k in d for k in keys) or (isinstance(d.get("_schema"), str) and frag in d["_schema"]))]
    if not found:
        raise NotRun(f"the copy holds no {what}: no file has a root key {' or '.join(keys)}")
    return found


def engine_map(c):
    """target_field -> decision, from every engine_evaluation in the copy."""
    out = {}
    for _, doc in c.artifacts("engine_evaluation"):
        ev = doc["engine_evaluation"]
        for d in dicts(ev.get("decisions") if isinstance(ev, dict) else None):
            if isinstance(d.get("target_field"), str):
                out.setdefault(d["target_field"], d)
    return out


def behavior_system_steps(doc):
    return [(rec.get("id"), st.get("id"), st.get("action")) for rec in dicts(doc.get("records")) for st in dicts(rec.get("steps"))
            if isinstance(st.get("actor"), str) and st["actor"].strip().lower() in ("the system", "system")]


def system_steps(c):
    return behavior_system_steps(c.upstream_one("use-case-behavior", UCB_FILE))


def all_req_ids(c):
    return {r["req_id"] for k in TEXTED for r in POP[k](c) if isinstance(r.get("req_id"), str)}


class Ctx:
    def __init__(self, docs, upstream=None, upstream_docs=None):
        self.docs, self.upstream, self._up = docs, upstream or {}, dict(upstream_docs or {})
        self._store = RE.UpstreamStore(self.upstream)
        self.req_name, self.req = self._one(REQ_FILE, True)
        self.con_name, self.con = self._one(CON_FILE, True)
        self.bud_name, self.bud = self._one(BUD_FILE, False)
        self.dec_name, self.dec = self._one(DEC_FILE, False)
        self.fr = dicts(self.req.get("functional_requirements"))
        self.nfr = dicts(self.req.get("nonfunctional_requirements"))
        self.par = dicts(self.con.get("parameters"))
        self.budgets = dicts(self.bud.get("budgets")) if isinstance(self.bud, dict) else []

    def _one(self, pattern, required):
        hits = [n for n in self.docs if fnmatch.fnmatch(n, pattern)]
        if len(hits) != 1:
            if required:
                raise SC.BadInput(f"the copy needs one file named {pattern}, found {len(hits)}")
            return None, None
        doc = self.docs[hits[0]]
        if required and not isinstance(doc, dict):
            raise SC.BadInput(f"{hits[0]} is not a JSON object")
        return hits[0], doc

    def artifacts(self, key):
        return [(n, d) for n, d in self.docs.items() if isinstance(d, dict) and key in d]

    def need_artifacts(self, key, what):
        found = self.artifacts(key)
        if not found:
            raise NotRun(f"the copy holds no {what}: no file has the root key {key}")
        return found

    def upstream_docs(self, stage):
        if stage in self._up:
            return self._up[stage]
        if not self._store.has(stage):
            raise NotRun(f"no --upstream {stage}=<copy> was given, so the rule cannot read it")
        self._up[stage] = self._store.docs(stage)
        return self._up[stage]

    def upstream_one(self, stage, pattern):
        try:
            return SC.one_doc(self.upstream_docs(stage), pattern)
        except SC.BadInput as e:
            raise NotRun(str(e))

    def engine(self):
        found = self.need_artifacts("engine_evaluation", "engine evaluation")
        return [d for _, doc in found if isinstance(doc["engine_evaluation"], dict) for d in dicts(doc["engine_evaluation"].get("decisions"))]
