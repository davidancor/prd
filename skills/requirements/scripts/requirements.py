#!/usr/bin/env python3
"""Requirements stage script, in the stage contract form. Python 3 standard library plus jsonschema.

  requirements.py apply --manifest M --cr ID --records R.json --out-dir DIR
  requirements.py check --copy COPY --report R.json [--upstream data-flows=COPY] [--upstream use-case-behavior=COPY]
  requirements.py draw  --copy COPY --out requirements-<stamp>.openflow.json

The text of the contract is ../../change/references/stage-contract.md. The rules come from the G-1 recon, section
`requirements`, one rule per row, under the row id (REQ.R001 and on). Every rule reads c1v field names and shapes
exactly as the c1v source states them, in the module-2 shape (the module shape rule). A field that an older design shape names
differently is a missing field, and the rule fails. Never add a second name for a field to make a rule pass.

Status of a rule, one policy for all rows:
  fail     The document the rule reads is in the copy, and a field c1v requires is missing or has the wrong shape.
  pass     The field is optional in c1v, or the rule is conditional, and no record triggers it. The rule can still fail
           when a record carries the field wrongly. The tests prove it.
  not run  The artifact is not in the copy (the final review, the handoff, the delving report, the needs and goals extension,
           the ingest summary, the engine evaluation), an upstream copy was not passed, or the field a rule reads is
           missing from every record, so another rule blocks it.

Records are found where stages.json puts them: /functional_requirements (FR), /nonfunctional_requirements (NFR) in
requirements-[0-9]*.json, /parameters (constants, PAR) in constants-*.json. Each record is named by its `id`.
Artifacts that no merge target covers are found by a c1v root key, in any file of the copy.
"""
import argparse
import functools
import json
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
REF = HERE.parent / "references"
STAGE, PREFIX = "requirements", "REQ"
C1V_COMMIT = "cfa37cd7"
PRD_COMMIT = "prd-2026-11-17"  # the label of a pinned copy that departs from c1v by the renames of 2026-11-17
REQ_FILE, CON_FILE, BUD_FILE, DEC_FILE = "requirements-[0-9]*.json", "constants-*.json", "budgets-*.json", "decisions-*.json"
FLOWS_FILE, UCB_FILE = "data-flows-v1-*.json", "use-case-behaviors-*.json"
RECORD_IDS = {"FR": r"^FR-\d+$", "NFR": r"^NFR-\d+$", "PAR": r"^PAR-\d+$", "BUD": r"^BUD-\d+$", "DEC": r"^DEC-\d+$"}
PINNED_SCHEMAS = ("phase-0-ingest", "phase-6-requirements-table", "phase-7-rules-audit", "phase-8-constants-table",
                  "phase-9-delve-and-fix", "phase-12-final-review", "phase-12-ffbd-handoff", "requirements-needs-goals", "nfrs-v21")
GENERATED_SCHEMA = "nfrs-v21"  # generated from the Zod source here. The others are copies of the generated c1v files
PINNED_ENGINES = ("m2-nfr", "m2-constants")


class NotRun(Exception):
    """The rule cannot be judged. The text is the reason."""


# ---------------------------------------------------------------- small helpers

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


# ---------------------------------------------------------------- the pinned c1v files

WIDER_REFS = {r"^DE\.[0-9]{2}$": r"^DE\.[0-9]{2,}$", r"^FM\.[0-9]{2}$": r"^FM\.[0-9]{2,}$"}


def widen_refs(node):
    """The pinned data_flow and fmea refs take two digits only. The data-flows and fmea stages write DE.NN and FM.NN
    with two digits or more, so a flow past DE.99 or a failure mode past FM.99 could never be cited, and REQ.R114
    could never clear for such a flow. Read both patterns with two digits or more."""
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
    """A pinned c1v JSON Schema through the Zod view: unknown keys are ignored, a missing field or a wrong value fails.
    The file on disk stays the pinned copy. Two patterns are read wider, see widen_refs."""
    return SC.zod_view(widen_refs(json.loads((REF / "schemas" / f"{name}.schema.json").read_text())))


@functools.lru_cache(maxsize=None)
def engine_file(name):
    return json.loads((REF / "engines" / f"{name}.json").read_text())


@functools.lru_cache(maxsize=None)
def engine_decisions():
    """target_field -> the decision of the pinned m2-nfr.json or m2-constants.json."""
    return {d["target_field"]: d for n in PINNED_ENGINES for d in engine_file(n)["decisions"]}


_VALIDATORS = {}


def problems(schema, value, limit=8):
    """Every way the value breaks the pinned subschema, up to a limit."""
    entry = _VALIDATORS.get(id(schema))
    if entry is None:
        js = SC.load_jsonschema()
        entry = _VALIDATORS[id(schema)] = (schema, js.validators.validator_for(schema)(schema))
    errors = sorted(entry[1].iter_errors(value), key=lambda e: ([str(p) for p in e.absolute_path], e.message))
    return [e.message[:160] for e in errors[:limit]]


def problem(schema, value):
    """The first way the value breaks the pinned subschema, or None."""
    found = problems(schema, value, 1)
    return found[0] if found else None


def field_issues(obj, schema, names, label=""):
    """Each named field of an object against the properties of a pinned object schema.

    A field that is absent fails only when the schema requires it. A field that is present must satisfy its subschema.
    """
    props, req = schema.get("properties", {}), schema.get("required", [])
    out = []
    for n in names:
        if n not in obj:
            if n in req:
                out.append(f"{label}{n} is missing")
            continue
        why = problem(props[n], obj[n])
        if why:
            out.append(f"{label}{n}: {why}")
    return out


def fr_row():
    return pinned("phase-6-requirements-table")["properties"]["rows"]["items"]


def con_row():
    return pinned("phase-8-constants-table")["properties"]["rows"]["items"]


def nfr_row():
    return pinned("nfrs-v21")["properties"]["nfrs"]["items"]


def math_schema():
    return fr_row()["properties"]["math_derivation"]


# ---------------------------------------------------------------- the copy, as the rules see it

class Ctx:
    def __init__(self, docs, upstream=None, upstream_docs=None):
        self.docs, self.upstream, self._up = docs, upstream or {}, dict(upstream_docs or {})
        self.req_name, self.req = self._one(REQ_FILE, True)
        self.con_name, self.con = self._one(CON_FILE, True)
        self.bud_name, self.bud = self._one(BUD_FILE, False)
        self.dec_name, self.dec = self._one(DEC_FILE, False)
        self.fr = dicts(self.req.get("functional_requirements"))
        self.nfr = dicts(self.req.get("nonfunctional_requirements"))
        self.par = dicts(self.con.get("parameters"))
        self.budgets = dicts(self.bud.get("budgets")) if isinstance(self.bud, dict) else []

    def _one(self, pattern, required):
        import fnmatch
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
        """(file name, document) for each file of the copy whose root holds the c1v key."""
        return [(n, d) for n, d in self.docs.items() if isinstance(d, dict) and key in d]

    def need_artifacts(self, key, what):
        found = self.artifacts(key)
        if not found:
            raise NotRun(f"the copy holds no {what}: no file has the root key {key}")
        return found

    def upstream_docs(self, stage):
        if stage not in self.upstream and stage not in self._up:
            raise NotRun(f"no --upstream {stage}=<copy> was given, so the rule cannot read it")
        if stage not in self._up:
            self._up[stage] = SC.copy_docs(self.upstream[stage])
        return self._up[stage]

    def upstream_one(self, stage, pattern):
        try:
            return SC.one_doc(self.upstream_docs(stage), pattern)
        except SC.BadInput as e:
            raise NotRun(str(e))

    def engine(self):
        """The decisions of the engine evaluation: the `decisions` of the root key engine_evaluation."""
        found = self.need_artifacts("engine_evaluation", "engine evaluation")
        return [d for _, doc in found if isinstance(doc["engine_evaluation"], dict) for d in dicts(doc["engine_evaluation"].get("decisions"))]


RULES = {}  # row id -> function(ctx) giving a list of failing items


def rule(rid):
    def deco(fn):
        if rid in RULES:
            raise ValueError(f"{rid} is written twice")
        RULES[rid] = fn
        return fn
    return deco


# ---------------------------------------------------------------- rule builders

POP = {"FR": lambda c: c.fr, "NFR": lambda c: c.nfr, "PAR": lambda c: c.par}
PER = {}  # row id -> (kinds, test, intrinsic). apply runs the intrinsic tests on one record.
ARTIFACT = {  # name -> (root keys that mark the file, a fragment of its _schema, what to call it in a reason)
    "ingest": (("intake_summary", "carried_constants"), "phase-0-ingest", "phase 0 ingest summary"),
    "final": (("verdict", "verdict_rationale", "review_flags"), "phase-12-final-review", "phase 12 final review"),
    "packet": (("operational_primitives",), "phase-12-ffbd-handoff", "phase 12 FFBD handoff packet"),
    "needs_goals": (("beneficiaries", "stakeholders", "needs", "problem_statement"), "requirements-needs-goals",
                "needs and goals extension"),
    "context": (("scope_tree_functions", "module_1_artifacts_referenced"), "system_context_summary",
                "system context summary"),
    "review": (("checklist_results", "ready_for_module_3"), "module_2_final_review", "module 2 final review file"),
    "handoff": (("use_case_flows", "cross_cutting_concerns"), "ffbd_handoff", "FFBD handoff file"),
    "delving": (("contractor_test_gaps", "lens_gaps", "category_gaps"), "delving_report", "delving report"),
}


def artifact(c, name):
    keys, frag, what = ARTIFACT[name]
    found = [(n, d) for n, d in c.docs.items() if isinstance(d, dict)
             and (any(k in d for k in keys) or (isinstance(d.get("_schema"), str) and frag in d["_schema"]))]
    if not found:
        raise NotRun(f"the copy holds no {what}: no file has a root key {' or '.join(keys)}")
    return found


def record_rule(rid, kinds, test, intrinsic=True):
    """A rule about single records. test(record, ctx) is true when the record is fine."""
    if rid in RULES:
        raise ValueError(f"{rid} is written twice")
    PER[rid] = (kinds, test, intrinsic)
    RULES[rid] = lambda c: [rid_of(r, i) for k in kinds for i, r in enumerate(POP[k](c)) if not test(r, c)]


def schema_fields(rid, kinds, row_schema, names):
    """A record rule whose test is the named fields against the pinned row schema."""
    record_rule(rid, kinds, lambda r, c: not field_issues(r, row_schema(), names))


def envelope_rule(rid, names, path=()):
    """A field of the envelope, or of the metadata block, on the requirements file and the constants file."""
    def run(c):
        out = []
        for name, doc, root in ((c.req_name, c.req, pinned("phase-6-requirements-table")),
                                (c.con_name, c.con, pinned("phase-8-constants-table"))):
            obj, sch = doc, root
            if path:
                sch, obj = root["properties"][path[0]], doc.get(path[0])
                if not isinstance(obj, dict):
                    out.append(f"{name}: {path[0]} is missing")
                    continue
            out += [f"{name}: {p}" for p in field_issues(obj, sch, names)]
        return out
    RULES[rid] = run


def root_rule(rid, source, names):
    """Fields of the requirements file root, judged against the root schema of one c1v phase."""
    RULES[rid] = lambda c: [f"{c.req_name}: {p}" for p in field_issues(c.req, pinned(source), names)]


P = PREFIX + ".R"

# ---------------------------------------------------------------- R001 to R031: the envelope and the base row

envelope_rule(P + "001", ["_schema", "_output_path"])
envelope_rule(P + "002", ["_phase_status"])
envelope_rule(P + "003", ["phase_slug", "phase_name", "schema_version"], ("metadata",))
envelope_rule(P + "004", ["phase_number"], ("metadata",))
envelope_rule(P + "005", ["project_id", "project_name"], ("metadata",))
envelope_rule(P + "006", ["author", "generated_at", "generator", "revision"], ("metadata",))
envelope_rule(P + "007", ["_insertions"])


@rule(P + "009")
def _(c):
    return [f"{n}: {p}" for n, d in artifact(c, "ingest") for p in field_issues(d, pinned("phase-0-ingest"), ["intake_summary"])]


def carried_items(c):
    return [(n, i, x) for n, d in artifact(c, "ingest") for i, x in enumerate(as_list(d.get("carried_constants")))]


@rule(P + "010")
def _(c):
    out = []
    for n, i, x in carried_items(c):
        ok = (isinstance(x, dict) and isinstance(x.get("name"), str) and (isinstance(x.get("value"), str) or is_num(x.get("value")))
              and ("unit" not in x or isinstance(x["unit"], str)))
        if not ok:
            out.append(f"{n}#/carried_constants/{i}: needs a name, a value (number or string) and an optional unit string")
    return out


@rule(P + "011")
def _(c):
    pattern = re.compile(pinned("phase-0-ingest")["properties"]["carried_constants"]["items"]["properties"]["name"]["pattern"])
    return [f"{n}#/carried_constants/{i}" for n, i, x in carried_items(c)
            if not (isinstance(x, dict) and isinstance(x.get("name"), str) and pattern.search(x["name"]))]


schema_fields(P + "012", ("FR",), fr_row, ["req_id"])
schema_fields(P + "013", ("FR",), fr_row, ["text"])
schema_fields(P + "014", ("FR",), fr_row, ["requirement_class"])
BASE = ("FR", "PAR")  # the rows that extend the c1v requirement row: phase 6 rows and phase 8 rows
ALL3 = ("FR", "NFR", "PAR")
record_rule(P + "015", BASE, lambda r, c: "source_ucbd" not in r or isinstance(r["source_ucbd"], dict))


def source_refs(r):
    refs = [r["source_ucbd"]] if isinstance(r.get("source_ucbd"), dict) else []
    return refs + [x for x in as_list(r.get("also_appears_in")) if isinstance(x, dict)]


record_rule(P + "016", BASE, lambda r, c: all(
    all(isinstance(x.get(k), str) for k in ("phase", "artifact", "relationship")) and ("note" not in x or isinstance(x["note"], str))
    for x in source_refs(r)))
record_rule(P + "017", BASE, lambda r, c: all(
    x.get("relationship") in fr_row()["properties"]["source_ucbd"]["properties"]["relationship"]["enum"] for x in source_refs(r)))
record_rule(P + "018", BASE, lambda r, c: "also_appears_in" not in r or (
    isinstance(r["also_appears_in"], list) and all(isinstance(x, dict) for x in r["also_appears_in"])))
record_rule(P + "019", ALL3, lambda r, c: "math_derivation" not in r or isinstance(r["math_derivation"], dict))
record_rule(P + "020", ALL3, lambda r, c: "math_derivation" not in r or problem(math_schema(), r["math_derivation"]) is None)


def derived_types():
    """type -> the ref pattern, read from the pinned derived_from union."""
    branches = fr_row()["properties"]["derived_from"]["anyOf"]
    return {b["properties"]["type"]["const"]: b["properties"]["ref"]["pattern"] for b in branches}


def typed(r, kind):
    d = r.get("derived_from")
    return isinstance(d, dict) and d.get("type") == kind and isinstance(d.get("ref"), str)


record_rule(P + "021", ("FR",), lambda r, c: "derived_from" not in r or (
    isinstance(r["derived_from"], dict) and r["derived_from"].get("type") in derived_types()))
record_rule(P + "022", ALL3, lambda r, c: not typed(r, "fmea") or re.search(derived_types()["fmea"], r["derived_from"]["ref"]))
record_rule(P + "023", ALL3, lambda r, c: not typed(r, "data_flow") or re.search(derived_types()["data_flow"], r["derived_from"]["ref"]))
record_rule(P + "024", ALL3, lambda r, c: not typed(r, "functional_requirement")
            or re.search(derived_types()["functional_requirement"], r["derived_from"]["ref"]))
record_rule(P + "025", ALL3, lambda r, c: "derived_from" not in r or (
    isinstance(r["derived_from"], dict) and r["derived_from"].get("type") in derived_types()
    and isinstance(r["derived_from"].get("ref"), str)))
record_rule(P + "026", BASE, lambda r, c: r.get("requirement_class") not in ("performance", "reliability", "scalability", "capacity")
            or isinstance(r.get("math_derivation"), dict))


def derivation(r):
    md = r.get("math_derivation")
    if not isinstance(md, dict):
        return None, {}, None
    return md.get("formula") if isinstance(md.get("formula"), str) else "", md.get("inputs") if isinstance(md.get("inputs"), dict) else {}, md.get("result")


def first_set(d, *keys):
    """JavaScript `a ?? b`: the first key whose value is not null."""
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def littles_law_ok(r, c):
    """The check fires on the inputs: lambda or arrival_rate, W or wait_time, and a numeric result."""
    _, inputs, result = derivation(r)
    lam, w = first_set(inputs, "lambda", "arrival_rate"), first_set(inputs, "W", "wait_time")
    if not (is_num(lam) and is_num(w) and is_num(result)):
        return True
    expected = lam * w
    return abs(result - expected) <= max(1, abs(expected)) * 0.01


def component_availabilities(inputs):
    raw = inputs.get("componentAvailabilities")
    if not isinstance(raw, str):
        return None
    parts = [s.strip() for s in raw.split(",") if s.strip()]
    try:
        nums = [float(s) for s in parts]
    except ValueError:
        return None
    return nums if nums and all(math.isfinite(n) for n in nums) else None


def series_ok(r, c):
    formula, inputs, result = derivation(r)
    comps = component_availabilities(inputs)
    if not (formula is not None and comps and is_num(result)
            and (re.search(r"Π\s*A_?i", formula, re.I) or re.search(r"series\s+availability", formula, re.I))):
        return True
    return abs(result - math.prod(comps)) <= 1e-6


def parallel_ok(r, c):
    formula, inputs, result = derivation(r)
    comps = component_availabilities(inputs)
    if not (formula is not None and comps and is_num(result)
            and (re.search(r"1\s*[-−]\s*Π\(?\s*1\s*[-−]\s*A_?i", formula, re.I) or re.search(r"parallel\s+availability", formula, re.I))):
        return True
    return abs(result - (1 - math.prod(1 - a for a in comps))) <= 1e-6


record_rule(P + "027", ALL3, littles_law_ok)
record_rule(P + "028", ALL3, series_ok)
record_rule(P + "029", ALL3, parallel_ok)


@rule(P + "031")
def _(c):
    return [] if isinstance(c.req.get("rows"), list) else [f"{c.req_name}: no rows array. The records sit under /functional_requirements"]


# ---------------------------------------------------------------- R032 to R063: the NFR row, the constant row, the audit and the delve pass

def js_str(v):
    """JavaScript String(v), for the engine number compare of the c1v NFR schema."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def engine_map(c):
    """target_field -> decision, from every engine_evaluation in the copy. Empty when the copy holds none."""
    out = {}
    for _, doc in c.artifacts("engine_evaluation"):
        ev = doc["engine_evaluation"]
        for d in dicts(ev.get("decisions") if isinstance(ev, dict) else None):
            if isinstance(d.get("target_field"), str):
                out.setdefault(d["target_field"], d)
    return out


def tv(r):
    return r.get("target_value") if isinstance(r.get("target_value"), dict) else None


schema_fields(P + "032", ("NFR",), nfr_row, ["req_id"])
schema_fields(P + "033", ("NFR",), nfr_row, ["text"])
schema_fields(P + "034", ("NFR",), nfr_row, ["requirement_class"])
schema_fields(P + "035", ("NFR",), nfr_row, ["derived_from"])
schema_fields(P + "036", ("NFR",), nfr_row, ["target_value"])


def constant_ref_ok(r, c):
    """constant_ref names the constant that holds the number. The constant is a row of the constants file."""
    t = tv(r)
    if t is None:
        return True
    ref_ = t.get("constant_ref")
    hit = next((p for p in c.par if isinstance(ref_, str) and p.get("constant_name") == ref_), None)
    return hit is not None and js_str(hit.get("value")) == js_str(t.get("value"))


record_rule(P + "037", ("NFR",), constant_ref_ok, intrinsic=False)
schema_fields(P + "038", ("NFR",), nfr_row, ["verification_method"])
schema_fields(P + "039", ("NFR",), nfr_row, ["rationale"])
schema_fields(P + "040", ("NFR",), nfr_row, ["status"])
schema_fields(P + "041", ("NFR",), nfr_row, ["supersedes_v2"])
schema_fields(P + "042", ("NFR",), nfr_row, ["engine_target_field"])


@rule(P + "043")
def _(c):
    out = [] if isinstance(c.req.get("nfrs"), list) else [f"{c.req_name}: no nfrs array. The records sit under /nonfunctional_requirements"]
    if "system_name" in c.req and not isinstance(c.req["system_name"], str):
        out.append(f"{c.req_name}: system_name is not a string")
    return out


record_rule(P + "044", ("NFR",), lambda r, c: "engine_target_field" not in r or (
    isinstance(r["engine_target_field"], str) and r["engine_target_field"] in engine_map(c)), intrinsic=False)
record_rule(P + "045", ("NFR",), lambda r, c: "engine_target_field" not in r or (tv(r) is not None and tv(r).get("value") is not None))


def narrated_number_ok(r, c):
    """The narrated value is the engine value, compared as a string."""
    t, field = tv(r), r.get("engine_target_field")
    engine = engine_map(c)
    if not isinstance(field, str) or field not in engine or t is None or t.get("value") is None:
        return True
    return js_str(t["value"]) == js_str(engine[field].get("value"))


record_rule(P + "046", ("NFR",), narrated_number_ok, intrinsic=False)
schema_fields(P + "047", ("PAR",), con_row, ["constant_name"])
schema_fields(P + "048", ("PAR",), con_row, ["value"])
schema_fields(P + "049", ("PAR",), con_row, ["unit"])
record_rule(P + "050", ("PAR",), lambda r, c: "software_arch_decision" not in r or isinstance(r["software_arch_decision"], dict))
schema_fields(P + "051", ("PAR",), con_row, ["software_arch_decision"])
RULES[P + "052"] = lambda c: [f"{c.con_name}: {p}" for p in field_issues(c.con, pinned("phase-8-constants-table"), ["constants_namespace"])]
schema_fields(P + "053", ("PAR",), con_row, ["req_id", "text", "requirement_class"])
AUDIT = ("FR", "NFR")


def audit_row():
    return pinned("phase-7-rules-audit")["properties"]["rows"]["items"]


def severities():
    return audit_row()["properties"]["violations"]["items"]["properties"]["severity"]["enum"]


def audit_pass_ok(r, c):
    """A boolean, true when no violation is an error or critical."""
    if not isinstance(r.get("audit_pass"), bool):
        return False
    blocking = any(isinstance(v, dict) and v.get("severity") in ("error", "critical") for v in as_list(r.get("violations")))
    return r["audit_pass"] == (not blocking)


record_rule(P + "054", AUDIT, audit_pass_ok)
record_rule(P + "055", AUDIT, lambda r, c: "violations" not in r or (isinstance(r["violations"], list) and all(
    isinstance(v, dict) and all(isinstance(v.get(k), str) for k in ("rule_id", "severity", "message")) for v in r["violations"])))
record_rule(P + "056", AUDIT, lambda r, c: all(isinstance(v, dict) and v.get("severity") in severities()
                                                 for v in as_list(r.get("violations"))))
root_rule(P + "057", "phase-7-rules-audit", ["audit_rule_set_version"])


def delve_row():
    return pinned("phase-9-delve-and-fix")["properties"]["rows"]["items"]


schema_fields(P + "058", AUDIT, delve_row, ["fix_applied"])
schema_fields(P + "059", AUDIT, delve_row, ["delve_notes"])


@rule(P + "060")
def _(c):
    return [] if is_num(c.req.get("coverage_score")) else [f"{c.req_name}: coverage_score is missing or not a number"]


@rule(P + "061")
def _(c):
    if not is_num(c.req.get("coverage_score")):
        raise NotRun("R060 blocks it: the requirements file has no numeric coverage_score")
    return [] if 0 <= c.req["coverage_score"] <= 1 else [f"{c.req_name}: coverage_score {c.req['coverage_score']} is outside 0 to 1"]


root_rule(P + "062", "phase-9-delve-and-fix", ["coverage_math"])
root_rule(P + "063", "phase-9-delve-and-fix", ["uncovered_ucs"])


# ---------------------------------------------------------------- R064 to R078: the final review and the handoff packet

def nested_issues(obj, schema, path, names, label=""):
    """Named fields of the object at a path inside a pinned object schema. A required container that is missing fails."""
    s_node, o_node = schema, obj
    for k in path:
        if not isinstance(o_node, dict) or k not in o_node:
            return [f"{label}{'/'.join(path)} is missing"] if k in s_node.get("required", []) else []
        s_node, o_node = s_node["properties"][k], o_node[k]
    if not isinstance(o_node, dict):
        return [f"{label}{'/'.join(path)} is not an object"]
    return field_issues(o_node, s_node, names, label)


def artifact_rule(rid, name, schema_name, names, path=()):
    """Named fields of every file of one artifact kind. The rule does not run when the copy has no such file."""
    RULES[rid] = lambda c: [p for n, d in artifact(c, name) for p in nested_issues(d, pinned(schema_name), path, names, f"{n}: ")]


ISO_8601 = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?)?$")
FINAL = "phase-12-final-review"
HANDOFF = "phase-12-ffbd-handoff"
PRIMITIVES = ["actions_per_uc", "bytes_in_per_action", "bytes_out_per_action", "freq_per_dau"]


def flags(c):
    return [(n, i, f) for n, d in artifact(c, "final") for i, f in enumerate(as_list(d.get("review_flags")))]


artifact_rule(P + "064", "final", FINAL, ["verdict"])
artifact_rule(P + "065", "final", FINAL, ["verdict_rationale"])


@rule(P + "066")
def _(c):
    return [f"{n}#/review_flags/{i}: a flag needs flag_id, severity and message as strings, a target reference and a suggested_fix string if present"
            for n, i, f in flags(c)
            if not (isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ("flag_id", "severity", "message"))
                    and ("suggested_fix" not in f or isinstance(f["suggested_fix"], str))
                    and ("target" not in f or (isinstance(f["target"], dict) and all(isinstance(f["target"].get(k), str)
                                                                                     for k in ("phase", "artifact", "relationship")))))]


@rule(P + "067")
def _(c):
    allowed = pinned(FINAL)["properties"]["review_flags"]["items"]["properties"]["severity"]["enum"]
    return [f"{n}#/review_flags/{i}: severity is not one of {', '.join(allowed)}" for n, i, f in flags(c)
            if not (isinstance(f, dict) and f.get("severity") in allowed)]


@rule(P + "068")
def _(c):
    out = []
    for n, d in artifact(c, "final"):
        out += [f"{n}: {p}" for p in field_issues(d, pinned(FINAL), ["reviewer", "reviewed_at"])]
        if isinstance(d.get("reviewed_at"), str) and not ISO_8601.match(d["reviewed_at"]):
            out.append(f"{n}: reviewed_at is not an ISO-8601 time")
    return out


artifact_rule(P + "069", "packet", HANDOFF, ["uc_id"])


@rule(P + "070")
def _(c):
    out = []
    for n, d in artifact(c, "packet"):
        out += nested_issues(d, pinned(HANDOFF), ["operational_primitives"], PRIMITIVES, f"{n}: ")
        for prim in PRIMITIVES:
            out += nested_issues(d, pinned(HANDOFF), ["operational_primitives", prim], ["value", "unit", "math_derivation"], f"{n}: {prim} ")
    return SC.uniq(out)


@rule(P + "071")
def _(c):
    return SC.uniq([p for n, d in artifact(c, "packet") for prim in PRIMITIVES
                    for p in nested_issues(d, pinned(HANDOFF), ["operational_primitives", prim], ["value"], f"{n}: {prim} ")])


for _row, _field in (("072", "duration_s"), ("073", "actions_count"), ("074", "burstiness"), ("075", "think_time_s")):
    artifact_rule(P + _row, "packet", HANDOFF, [_field], ("operational_primitives", "session_shape"))


def data_object_rule(rid, field):
    def run(c):
        schema = pinned(HANDOFF)["properties"]["operational_primitives"]["properties"]["data_objects"]["items"]
        out = []
        for n, d in artifact(c, "packet"):
            prims = d.get("operational_primitives")
            objs = prims.get("data_objects") if isinstance(prims, dict) else None
            if objs is not None and not isinstance(objs, list):
                out.append(f"{n}: data_objects is not a list")
                continue
            for i, o in enumerate(as_list(objs)):
                out += [f"{n}#/data_objects/{i}: {p}" for p in (field_issues(o, schema, [field]) if isinstance(o, dict) else ["is not an object"])]
        return out
    RULES[rid] = run


data_object_rule(P + "076", "name")
data_object_rule(P + "077", "avg_size_bytes")
data_object_rule(P + "078", "persistence")


# ---------------------------------------------------------------- R101 to R119: the NFR engine and its narrator

def rule_values(spec):
    """rule id -> value of the ordered rules of one pinned engine decision, the default branch included."""
    out = {}
    for r in spec["function"]["rules"]:
        r = r.get("default", r)
        out[r["rule_id"]] = r["value"]
    return out


def engine_target_rule(rid, target):
    """The decision of a pinned engine target is in the engine evaluation, and its value is the value of the rule it names."""
    def run(c):
        decisions = c.engine()
        values = rule_values(engine_decisions()[target])
        found = [d for d in decisions if d.get("target_field") == target]
        if not found:
            return [f"no decision for {target}"]
        out = []
        for d in found:
            mid = d.get("matched_rule_id")
            if mid not in values:
                out.append(f"{target}: matched_rule_id {mid!r} is not a rule of {engine_decisions()[target]['decision_id']}")
            elif js_str(d.get("value")) != js_str(values[mid]):
                out.append(f"{target}: value {d.get('value')!r} is not the value {values[mid]!r} of rule {mid}")
        return out
    RULES[rid] = run


for _row, _target in (("101", "nfr.p95_latency_ms"), ("102", "nfr.throughput_qps"), ("103", "nfr.availability_target"),
                      ("104", "constants.pii_retention_days"), ("105", "constants.session_ttl_minutes"),
                      ("106", "constants.rate_limit_per_min")):
    engine_target_rule(P + _row, _target)


def decision_id(d, i):
    return str(d["decision_id"]) if isinstance(d.get("decision_id"), str) else f"#{i}"


def engine_rule(rid, test):
    """A rule about single decisions of the engine evaluation. It does not run when the copy holds none."""
    RULES[rid] = lambda c: [decision_id(d, i) for i, d in enumerate(c.engine()) if not test(d)]


def final_confidence_ok(d):
    """final = clamp01(base + the sum of the modifier deltas)."""
    mods = d.get("modifiers_applied")
    if not (is_num(d.get("base_confidence")) and is_num(d.get("final_confidence")) and isinstance(mods, list)
            and all(isinstance(m, dict) and is_num(m.get("delta")) for m in mods)):
        return False
    return abs(min(1.0, max(0.0, d["base_confidence"] + sum(m["delta"] for m in mods))) - d["final_confidence"]) <= 1e-9


def threshold_of(d):
    spec = engine_decisions().get(d.get("target_field")) if isinstance(d.get("target_field"), str) else None
    return (spec or {}).get("auto_fill_threshold", 0.9)


def routed_ok(d):
    """Auto-filled when the final confidence meets the threshold. Otherwise it needs the user."""
    if not (is_num(d.get("final_confidence")) and isinstance(d.get("auto_filled"), bool) and isinstance(d.get("needs_user_input"), bool)):
        return False
    meets = d["final_confidence"] >= threshold_of(d) - 1e-9
    return d["auto_filled"] == meets and d["needs_user_input"] == (not meets)


def recorded_ok(d):
    """The fields an engine value records."""
    return (isinstance(d.get("target_field"), str) and "matched_rule_id" in d and (d["matched_rule_id"] is None or isinstance(d["matched_rule_id"], str))
            and isinstance(d.get("inputs_used"), dict) and isinstance(d.get("modifiers_applied"), list) and is_num(d.get("final_confidence"))
            and isinstance(d.get("math_trace"), str))


def options_ok(d):
    """Below the threshold the decision carries up to three computed options."""
    if d.get("needs_user_input") is not True:
        return True
    opts = d.get("computed_options")
    return isinstance(opts, list) and len(opts) <= 3 and all(
        isinstance(o, dict) and (is_num(o.get("value")) or isinstance(o.get("value"), str)) and is_num(o.get("confidence"))
        and isinstance(o.get("rationale"), str) for o in opts)


def question_ok(d):
    """m2-nfr.json:62. A decision with no matching rule or low confidence falls back to a named question."""
    if d.get("matched_rule_id") is not None and d.get("needs_user_input") is not True:
        return True
    fallback = (engine_decisions().get(d.get("target_field")) or {}).get("fallback", {}) if isinstance(d.get("target_field"), str) else {}
    q = d.get("question_id")
    return text_ok(q) and (not fallback.get("question_id") or q == fallback["question_id"])


engine_rule(P + "107", final_confidence_ok)
engine_rule(P + "108", routed_ok)
engine_rule(P + "109", recorded_ok)
engine_rule(P + "110", options_ok)
engine_rule(P + "111", question_ok)


@rule(P + "112")
def _(c):
    """One NFR for each engine target of m2-nfr.json, and it carries the engine value unchanged."""
    targets = {d["target_field"] for d in engine_file("m2-nfr")["decisions"]}
    out = []
    for i, d in enumerate(c.engine()):
        if d.get("target_field") not in targets or d.get("value") is None:
            continue
        hits = [n for n in c.nfr if n.get("engine_target_field") == d["target_field"]]
        if len(hits) != 1 or tv(hits[0]) is None or js_str(tv(hits[0]).get("value")) != js_str(d["value"]):
            out.append(decision_id(d, i))
    return out


@rule(P + "114")
def _(c):
    """Each PII or high-criticality flow of the data-flows copy is cited by an NFR as a data_flow."""
    flows = dicts(c.upstream_one("data-flows", FLOWS_FILE).get("entries"))
    cited = {n["derived_from"]["ref"] for n in c.nfr if typed(n, "data_flow")}
    return [str(f.get("id")) for f in flows if (f.get("pii_class") not in (None, "none") or f.get("criticality") in ("high", "critical"))
            and f.get("id") not in cited]


@rule(P + "115")
def _(c):
    """NFR ids are NFR.NN from NFR.01, in sequence, with no gap."""
    parsed = [(int(m.group(1)), i) for i, n in enumerate(c.nfr) for m in [re.match(r"^NFR\.(\d+)$", n["req_id"]) if isinstance(n.get("req_id"), str) else None] if m]
    in_order = {i for rank, (num, i) in enumerate(sorted(parsed), 1) if num == rank}
    return [rid_of(n, i) for i, n in enumerate(c.nfr) if i not in in_order]


record_rule(P + "116", ("NFR",), lambda r, c: isinstance(r.get("text"), str) and r["text"].startswith("The system shall "))


@rule(P + "117")
def _(c):
    """An NFR whose engine decision fell to a default branch, or names no rule, is an Estimate.
    The assumed-input clause of the source needs a flag that c1v does not persist, so it is not judged."""
    c.engine()  # does not run without an engine evaluation
    decisions = engine_map(c)
    out = []
    for i, n in enumerate(c.nfr):
        field = n.get("engine_target_field")
        if not isinstance(field, str):
            continue
        mid = (decisions.get(field) or {}).get("matched_rule_id")
        if (not mid or re.search(r"_default$", mid)) and n.get("status") != "Estimate":
            out.append(rid_of(n, i))
    return out


engine_rule(P + "118", lambda d: d.get("status") != "needs_user_input" or (
    isinstance(d.get("computed_options"), list) and bool(d["computed_options"]) and text_ok(d.get("math_trace"))))


@rule(P + "119")
def _(c):
    """The constants set is ok when every engine decision is ready. Otherwise it is needs_user_input."""
    status = c.con.get("status")
    if status not in ("ok", "needs_user_input"):
        return [f"{c.con_name}: status is {status!r}, not ok or needs_user_input"]
    targets = [d["target_field"] for d in engine_file("m2-constants")["decisions"]]
    engine = {d.get("target_field"): d for d in c.engine()}
    ready = all(t in engine and engine[t].get("status") == "ready" for t in targets)
    return [] if (status == "ok") == ready else [f"{c.con_name}: status is {status} while {'every' if ready else 'not every'} engine decision is ready"]


# ---------------------------------------------------------------- R120 to R140: the needs and goals extension

NEEDS_GOALS = "requirements-needs-goals"
GOAL_KEYS = ["addresses_need", "achievable_with_budget", "measurable", "tradable_under_constraint", "agreed_among_stakeholders"]


def cw_items(c, key):
    return [(n, d, i, x) for n, d in artifact(c, "needs_goals") for i, x in enumerate(as_list(d.get(key)))]


def cw_schema(key):
    return pinned(NEEDS_GOALS)["properties"][key]["items"]


def cw_id(n, key, i, x, idkey):
    return f"{n}#{x.get(idkey)}" if isinstance(x, dict) and isinstance(x.get(idkey), str) else f"{n}#/{key}/{i}"


def cw_rule(rid, key, idkey, test):
    """A rule about single items of one list of the needs and goals extension. test(item, d) is true when the item is fine."""
    RULES[rid] = lambda c: [cw_id(n, key, i, x, idkey) for n, d, i, x in cw_items(c, key) if not (isinstance(x, dict) and test(x, d))]


def cw_fields(rid, key, idkey, names):
    cw_rule(rid, key, idkey, lambda x, d: not field_issues(x, cw_schema(key), names))


@rule(P + "120")
def _(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        if d.get("_schema") != pinned(NEEDS_GOALS)["properties"]["_schema"]["const"]:
            out.append(f"{n}: _schema is {d.get('_schema')!r}")
        out += [f"{n}: {k} needs at least one entry" for k in ("beneficiaries", "stakeholders", "needs", "goals")
                if not (isinstance(d.get(k), list) and d[k])]
    return out


cw_fields(P + "121", "beneficiaries", "beneficiary_id", ["beneficiary_id", "label", "value_proposition", "is_charitable"])
cw_fields(P + "122", "stakeholders", "stakeholder_id", ["stakeholder_id", "label", "rationale", "beneficiary_id"])
cw_fields(P + "123", "stakeholders", "stakeholder_id", ["category"])
cw_fields(P + "124", "needs", "need_id", ["need_id", "label", "stakeholder_ids", "sn_triad", "expressed", "latent", "raw_quote", "interpreted", "prioritized"])
cw_fields(P + "125", "needs", "need_id", ["kano"])
cw_fields(P + "126", "needs", "need_id", ["dimensions_count"])


@rule(P + "127")
def _(c):
    flow = [cw_id(n, "value_flows", i, x, "flow_id") for n, d, i, x in cw_items(c, "value_flows")
            if not (isinstance(x, dict) and not field_issues(x, cw_schema("value_flows"), ["flow_id", "from_stakeholder_id", "to_stakeholder_id", "description", "weight"]))]
    loop = [cw_id(n, "value_loops", i, x, "loop_id") for n, d, i, x in cw_items(c, "value_loops")
            if not (isinstance(x, dict) and not field_issues(x, cw_schema("value_loops"), ["loop_id", "loop_weight_product", "closed", "rationale"])
                    and str_list(x.get("flow_ids")))]
    return flow + loop


cw_fields(P + "128", "value_flows", "flow_id", ["kind"])
cw_fields(P + "129", "value_loops", "loop_id", ["flow_ids"])


@rule(P + "130")
def _(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        known = {f["flow_id"] for f in dicts(d.get("value_flows")) if isinstance(f.get("flow_id"), str)}
        out += [f"{n}: loop {lp.get('loop_id')} names flow {fid}, which is not a value flow" for lp in dicts(d.get("value_loops"))
                for fid in as_list(lp.get("flow_ids")) if not isinstance(fid, str) or fid not in known]
    return out


cw_rule(P + "131", "goals", "goal_id", lambda x, d: not field_issues(x, cw_schema("goals"), [
    "goal_id", "label", "statement", "tradable", "overspecification_check", "inconsistent_with"]) and isinstance(x.get("criteria"), list))
cw_rule(P + "132", "goals", "goal_id", lambda x, d: isinstance(x.get("criteria"), list) and len(x["criteria"]) == 5)
cw_rule(P + "133", "goals", "goal_id", lambda x, d: isinstance(x.get("criteria"), list) and all(
    isinstance(k, dict) and not field_issues(k, cw_schema("goals")["properties"]["criteria"]["items"], ["key"]) for k in x["criteria"]))
cw_rule(P + "134", "goals", "goal_id", lambda x, d: isinstance(x.get("criteria"), list) and set(GOAL_KEYS) <= {
    k.get("key") for k in x["criteria"] if isinstance(k, dict)})


def complete(d):
    return d.get("_phase_status") == "complete"


@rule(P + "135")
def _(c):
    return [f"{n}: goal {g.get('goal_id')} has a criterion that is not satisfied" for n, d in artifact(c, "needs_goals") if complete(d)
            for g in dicts(d.get("goals")) if not all(isinstance(k, dict) and k.get("satisfied") is True for k in as_list(g.get("criteria")))]


@rule(P + "136")
def _(c):
    return [f"{n}: a must-have need and no goal" for n, d in artifact(c, "needs_goals") if complete(d)
            and any(x.get("kano") == "must_have" for x in dicts(d.get("needs"))) and len(as_list(d.get("goals"))) < 1]


@rule(P + "137")
def _(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        ps = d.get("problem_statement")
        if not isinstance(ps, dict):
            out.append(f"{n}: problem_statement is missing")
            continue
        out += [f"{n}: problem_statement {p}" for p in field_issues(ps, pinned(NEEDS_GOALS)["properties"]["problem_statement"],
                                                                      ["f16_numeric_grounding", "numeric_anchors", "rationale"])]
        if not isinstance(ps.get("statement"), str):
            out.append(f"{n}: problem_statement statement is missing")
    return out


@rule(P + "138")
def _(c):
    return [f"{n}: the problem statement is shorter than 20 characters or missing" for n, d in artifact(c, "needs_goals")
            if not (isinstance(d.get("problem_statement"), dict) and isinstance(d["problem_statement"].get("statement"), str)
                    and len(d["problem_statement"]["statement"]) >= 20)]


@rule(P + "139")
def _(c):
    return [f"{n}: F-16 grounding is true and numeric_anchors is empty" for n, d in artifact(c, "needs_goals") if complete(d)
            and isinstance(d.get("problem_statement"), dict) and d["problem_statement"].get("f16_numeric_grounding") is True
            and not as_list(d["problem_statement"].get("numeric_anchors"))]


@rule(P + "140")
def _(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        goals = dicts(d.get("goals"))
        ratio = sum(1 for g in goals if as_list(g.get("inconsistent_with"))) / len(goals) if goals else 0
        if len(goals) > 7 and ratio > 0.3:
            out.append(f"{n}: {len(goals)} goals, {round(ratio * 100)} percent inconsistent")
    return out


# ---------------------------------------------------------------- R141 to R162: the writing rules, constants and traceability

TEXTED = ("FR", "NFR")
VAGUE = re.compile(r"\b(quickly|fast|efficiently|as needed|when appropriate|appropriate)\b", re.I)  # 10-Phase-7 rule 4, lines 144-149
OPINION = re.compile(r"\b(user-friendly|intuitive|elegant|beautiful|easy to use|seamless|robust|reliable)\b", re.I)  # rule 5, lines 157-161
CONSTANT_TOKEN = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
INLINE_NUMBER = re.compile(r"(?<![A-Za-z0-9_.\-])\d+(?:[.,]\d+)*(?![A-Za-z0-9_])")
NUMBER_WORDS = {"ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN", "ELEVEN", "TWELVE", "TWENTY", "THIRTY",
                "FORTY", "FIFTY", "SIXTY", "HUNDRED", "THOUSAND", "MILLION"}
TECH_NAMES = {"postgres", "kafka", "redis"}  # 09-Phase-6, line 129
record_rule(P + "141", ("FR",), lambda r, c: isinstance(r.get("text"), str) and r["text"].startswith("The system shall "))


def text_screen(rid, test):
    """A rule that reads the text of FR and NFR rows. It does not run when no row has a text, because R013 and R033 block it."""
    def run(c):
        rows = [(rid_of(r, i), r["text"]) for k in TEXTED for i, r in enumerate(POP[k](c)) if isinstance(r.get("text"), str)]
        if not rows:
            raise NotRun("R013 and R033 block it: no FR or NFR row has a text field")
        return [i for i, t in rows if not test(t)]
    RULES[rid] = run
    PER[rid] = (TEXTED, lambda r, c: not isinstance(r.get("text"), str) or test(r["text"]), True)  # apply judges each row alone


text_screen(P + "143", lambda t: not VAGUE.search(t))
text_screen(P + "144", lambda t: not OPINION.search(t))


@rule(P + "147")
def _(c):
    if not isinstance(c.req.get("retired_indexes"), list):
        raise NotRun("R148 blocks it: the requirements file has no retired_indexes list to compare with")
    retired = {i for x in c.req["retired_indexes"] for i in [x.get("index") if isinstance(x, dict) else x] if isinstance(i, str)}
    return [f"{rid_of(r, i)}: {r['req_id']} is retired and in use again" for k in TEXTED for i, r in enumerate(POP[k](c))
            if isinstance(r.get("req_id"), str) and r["req_id"] in retired]


@rule(P + "148")
def _(c):
    items = c.req.get("retired_indexes")
    if not isinstance(items, list):
        return [f"{c.req_name}: no retired_indexes array"]
    return [f"{c.req_name}#/retired_indexes/{i}: needs an index and a reason" for i, x in enumerate(items)
            if not (isinstance(x, dict) and text_ok(x.get("index")) and text_ok(x.get("reason")))]


@rule(P + "149")
def _(c):
    seen, out = {}, []
    texts = [(i, r) for i, r in enumerate(c.fr) if isinstance(r.get("text"), str)]
    if not texts:
        raise NotRun("R013 blocks it: no FR row has a text field")
    for i, r in texts:
        key = " ".join(r["text"].split())
        if key in seen:
            out.append(rid_of(r, i))
        seen.setdefault(key, i)
    return out


record_rule(P + "150", ("FR",), lambda r, c: text_ok(r.get("abstract_function_name")))
FUNCTION_NAME = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*){1,3}$")


@rule(P + "151")
def _(c):
    named = [(rid_of(r, i), r["abstract_function_name"]) for i, r in enumerate(c.fr) if isinstance(r.get("abstract_function_name"), str)]
    if not named:
        raise NotRun("R150 blocks it: no FR row has an abstract_function_name")
    return [i for i, n in named if not function_name_ok(n)]


def function_name_ok(name):
    return bool(FUNCTION_NAME.match(name)) and not TECH_NAMES & set(name.split("_"))


PER[P + "151"] = (("FR",), lambda r, c: not isinstance(r.get("abstract_function_name"), str) or function_name_ok(r["abstract_function_name"]), True)


text_screen(P + "152", lambda t: not INLINE_NUMBER.search(CONSTANT_TOKEN.sub(" ", t)))


record_rule(P + "153", ("PAR",), lambda r, c: r.get("estimate_final") in ("Estimate", "Final"))
record_rule(P + "154", ("PAR",), lambda r, c: isinstance(r.get("date_update"), str) and bool(ISO_DATE.match(r["date_update"])))
record_rule(P + "155", ("PAR",), lambda r, c: r.get("estimate_final") != "Final" or (isinstance(r.get("final_date"), str) and bool(ISO_DATE.match(r["final_date"]))))
record_rule(P + "156", ("PAR",), lambda r, c: text_ok(r.get("source")) and text_ok(r.get("owned_by")) and isinstance(r.get("notes"), str))


@rule(P + "157")
def _(c):
    named = [(rid_of(r, i), r["constant_name"]) for i, r in enumerate(c.par) if isinstance(r.get("constant_name"), str)]
    if not named:
        raise NotRun("R047 blocks it: no constant row has a constant_name")
    return [i for i, n in named if not name_states_meaning(n)]


def name_states_meaning(name):
    return not any(t.isdigit() or t in NUMBER_WORDS for t in name.split("_"))


PER[P + "157"] = (("PAR",), lambda r, c: not isinstance(r.get("constant_name"), str) or name_states_meaning(r["constant_name"]), True)


@rule(P + "158")
def _(c):
    items = c.con.get("conflicts_detected")
    if not isinstance(items, list):
        return [f"{c.con_name}: no conflicts_detected array"]
    names = {r["constant_name"] for r in c.par if isinstance(r.get("constant_name"), str)}
    return [f"{c.con_name}#/conflicts_detected/{i}: needs a concept, two or more constants that exist, and a question" for i, x in enumerate(items)
            if not (isinstance(x, dict) and text_ok(x.get("concept")) and text_ok(x.get("question")) and str_list(x.get("constants"))
                    and len(x["constants"]) >= 2 and set(x["constants"]) <= names)]


@rule(P + "159")
def _(c):
    """11-Phase-8 line 96. Only constants that a requirement uses are defined, and each constant a requirement names exists."""
    req_ids = {r["req_id"] for k in TEXTED for r in POP[k](c) if isinstance(r.get("req_id"), str)}
    names = {r.get("constant_name") for r in c.par if isinstance(r.get("constant_name"), str)}
    texts = [r["text"] for k in TEXTED for r in POP[k](c) if isinstance(r.get("text"), str)]
    out = []
    for i, p in enumerate(c.par):
        name, refs = p.get("constant_name"), p.get("referenced_by")
        if not (isinstance(name, str) and any(re.search(rf"\b{re.escape(name)}\b", t) for t in texts) and str_list(refs) and refs
                and set(refs) <= req_ids):
            out.append(rid_of(p, i))
    for k in TEXTED:
        for i, r in enumerate(POP[k](c)):
            if isinstance(r.get("text"), str) and any(t not in names for t in CONSTANT_TOKEN.findall(r["text"])):
                out.append(rid_of(r, i))
    return out


record_rule(P + "160", ("PAR",), lambda r, c: isinstance(r.get("needs_user_input"), bool) and (r["needs_user_input"] or r.get("estimate_final") == "Final"))


def strings_of(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from strings_of(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings_of(x)


record_rule(P + "161", ALL3, lambda r, c: not any(re.search(r"\b(TODO|TBD)\b", t) for t in strings_of(r)))


def system_steps(c):
    """(record id, step id, action text) of each system step of the use case behavior copy."""
    return behavior_system_steps(c.upstream_one("use-case-behavior", UCB_FILE))


def behavior_system_steps(doc):
    return [(rec.get("id"), st.get("id"), st.get("action")) for rec in dicts(doc.get("records")) for st in dicts(rec.get("steps"))
            if isinstance(st.get("actor"), str) and st["actor"].strip().lower() in ("the system", "system")]


def has_source_ucbd(r, c):
    """15-Phase-12 line 146, first half. Every FR has a source UCBD."""
    return isinstance(r.get("source_ucbd"), dict) and text_ok(r["source_ucbd"].get("artifact"))


record_rule(P + "162", ("FR",), has_source_ucbd)


@rule(P + "162.reverse")
def _(c):
    """15-Phase-12 line 146, second half. Every system step of the UCBD copy has an FR with the same text.
    The match reads `text`, so it waits for REQ.R013: it does not run while an FR has no text. The gate leaves it out of both counts."""
    steps = system_steps(c)
    lacking = sum(1 for r in c.fr if not isinstance(r.get("text"), str))
    if lacking:
        raise NotRun(f"blocked by REQ.R013: {lacking} requirements have no text")
    texts = {" ".join(r["text"].split()) for r in c.fr}
    return [f"{rec}/{st}" for rec, st, action in steps if not (isinstance(action, str) and " ".join(action.split()) in texts)]


# ---------------------------------------------------------------- R163 to R182: the delving report, the final review file, the handoff file, the template and the needs and goals extension

def all_req_ids(c):
    return {r["req_id"] for k in TEXTED for r in POP[k](c) if isinstance(r.get("req_id"), str)}


@rule(P + "163")
def _(c):
    """12-Phase-9 line 107. Every gap of the contractor test becomes one or more new requirements, and each one exists."""
    known, out = all_req_ids(c), []
    for n, d in artifact(c, "delving"):
        gaps = d.get("contractor_test_gaps")
        if not isinstance(gaps, list):
            out.append(f"{n}: no contractor_test_gaps list")
            continue
        out += [f"{n}#/contractor_test_gaps/{i}: a gap needs new requirements that exist" for i, g in enumerate(gaps)
                if not (isinstance(g, dict) and str_list(g.get("new_requirements")) and g["new_requirements"] and set(g["new_requirements"]) <= known)]
    return out


DELVING_KEYS = ["contractor_test_gaps", "lens_gaps", "category_gaps", "new_requirements_added", "new_constants_needed", "ucbd_updates_needed"]
RULES[P + "166"] = lambda c: [f"{n}: {k} is missing or not a list" for n, d in artifact(c, "delving") for k in DELVING_KEYS if not isinstance(d.get(k), list)]


@rule(P + "167")
def _(c):
    return [f"{n}: {k} is missing or has the wrong type" for n, d in artifact(c, "review")
            for k, kind in (("checklist_results", dict), ("deliverable_inventory", dict), ("metrics", dict), ("ready_for_module_3", bool))
            if not isinstance(d.get(k), kind)]


@rule(P + "168")
def _(c):
    known, out = all_req_ids(c), []
    for n, d in artifact(c, "handoff"):
        fns = d.get("functions")
        if not isinstance(fns, list):
            out.append(f"{n}: no functions list")
            continue
        out += [f"{n}#/functions/{i}: needs a name, source requirements that exist, and the use cases it appears in" for i, f in enumerate(fns)
                if not (isinstance(f, dict) and text_ok(f.get("name")) and str_list(f.get("source_requirements")) and f["source_requirements"]
                        and set(f["source_requirements"]) <= known and str_list(f.get("appears_in_use_cases")) and f["appears_in_use_cases"])]
    return out


@rule(P + "169")
def _(c):
    out = []
    for n, d in artifact(c, "handoff"):
        flows = d.get("use_case_flows")
        if not isinstance(flows, list):
            out.append(f"{n}: no use_case_flows list")
            continue
        out += [f"{n}#/use_case_flows/{i}: needs a use_case_id, a function_sequence and a branching list" for i, f in enumerate(flows)
                if not (isinstance(f, dict) and text_ok(f.get("use_case_id")) and str_list(f.get("function_sequence")) and f["function_sequence"]
                        and isinstance(f.get("branching"), list))]
    return out


@rule(P + "170")
def _(c):
    out = []
    for n, d in artifact(c, "handoff"):
        cc = d.get("cross_cutting_concerns")
        if not isinstance(cc, list):
            out.append(f"{n}: no cross_cutting_concerns list")
            continue
        out += [f"{n}#/cross_cutting_concerns/{i}: needs a CC.Rnn index, a name and a description" for i, x in enumerate(cc)
                if not (isinstance(x, dict) and isinstance(x.get("index"), str) and re.match(r"^CC\.R\d{2}$", x["index"])
                        and text_ok(x.get("name")) and text_ok(x.get("description")))]
    return out


RULES[P + "171"] = lambda c: [f"{n}: hard_constraints is missing or not a list of strings" for n, d in artifact(c, "context") if not str_list(d.get("hard_constraints"))]


@rule(P + "172")
def _(c):
    out = []
    for n, d in artifact(c, "context"):
        b = d.get("boundary")
        out += [f"{n}: {k} is missing" for k in ("system_name", "system_description") if not text_ok(d.get(k))]
        out += [f"{n}: {k} is missing or not a list" for k in ("use_cases", "scope_tree_functions") if not isinstance(d.get(k), list)]
        if not (isinstance(b, dict) and text_ok(b.get("the_system")) and isinstance(b.get("external_actors"), list)):
            out.append(f"{n}: boundary needs the_system and an external_actors list")
    return out


TEMPLATE_FIELDS = ["project_name", "document_id", "document_type", "status", "last_update", "target_release", "confidentiality", "created_date",
                   "target_release_2", "author", "approvers", "stakeholders", "supersedes", "linked_ticket", "parent_okr", "regulatory_refs"]


@rule(P + "174")
def _(c):
    meta = c.req.get("metadata") if isinstance(c.req.get("metadata"), dict) else {}
    return [f"{c.req_name}: metadata.{k} is missing or not a string" for k in TEMPLATE_FIELDS if not isinstance(meta.get(k), str)]


record_rule(P + "175", AUDIT, lambda r, c: isinstance(r.get("rewrite_history"), list) and all(
    isinstance(x, dict) and isinstance(x.get("original"), str) and isinstance(x.get("reason"), str) for x in r["rewrite_history"]))
cw_rule(P + "177", "goals", "goal_id", lambda x, d: str_list(x.get("source_need_ids")) and bool(x["source_need_ids"]))


@rule(P + "178")
def _(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        named = {i for g in dicts(d.get("goals")) for i in as_list(g.get("source_need_ids")) if isinstance(i, str)}
        out += [f"{n}: must-have need {x.get('need_id')} is named by no goal" for x in dicts(d.get("needs"))
                if x.get("kano_category") == "must_have" and x.get("need_id") not in named]
    return out


@rule(P + "179")
def _(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        used = {f.get(k) for f in dicts(d.get("value_flows")) for k in ("from_stakeholder_id", "to_stakeholder_id") if isinstance(f.get(k), str)}
        out += [f"{n}: stakeholder {x.get('stakeholder_id')} is in no value flow and is not pre-operational" for x in dicts(d.get("stakeholders"))
                if x.get("stakeholder_id") not in used and x.get("pre_operational") is not True]
    return out


cw_rule(P + "180", "value_loops", "loop_id", lambda x, d: str_list(x.get("path")) and bool(x["path"]) and x.get("closes_at_stakeholder_id") == x["path"][0])
DIMENSIONS = ["benefit_intensity", "detriment", "urgency", "awareness", "coupling", "supply_availability"]
cw_rule(P + "181", "needs", "need_id", lambda x, d: isinstance(x.get("dimensions"), dict) and all(
    is_num(x["dimensions"].get(k)) and 0 <= x["dimensions"][k] <= 1 for k in DIMENSIONS))
RULES[P + "182"] = lambda c: [f"{n}: problem_statement.is_solution_neutral is missing or not a boolean" for n, d in artifact(c, "needs_goals")
                              if not (isinstance(d.get("problem_statement"), dict) and isinstance(d["problem_statement"].get("is_solution_neutral"), bool))]


# ---------------------------------------------------------------- whole-copy schema rules: REQ.S1, REQ.S2, REQ.S3

def schema_errors(schema_name, doc, list_key, records, copy_key):
    """Validate one virtual artifact. An error inside /<list_key>/<i> belongs to record i. Any other error is a root error.
    records is the list as the copy holds it, so an entry that is not an object is named by its place in copy_key."""
    schema = pinned(schema_name)
    validator = SC.load_jsonschema().validators.validator_for(schema)(schema)
    ids, root = [], []
    for e in sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message)):
        where = list(e.absolute_path)
        if len(where) > 1 and where[0] == list_key and isinstance(where[1], int) and where[1] < len(records):
            rec = records[where[1]]
            ids.append(rid_of(rec, where[1]) if isinstance(rec, dict) else f"{copy_key}/{where[1]}")
        else:
            root.append(("/" + "/".join(str(w) for w in where) if where else "(root)") + ": " + e.message[:300])
    return SC.uniq(ids), root


def schema_views(c):
    """(rule id, c1v schema file, virtual artifact, list key, records, key in the copy). The copy files are not c1v artifacts, so each view
    is built from the file root plus the record list under the c1v key: rows for phases 6 and 8, nfrs for the NFR list.
    The lists are the raw lists of the copy, so a malformed entry reaches the schema."""
    fr, nfr, par = (as_list(c.req.get("functional_requirements")), as_list(c.req.get("nonfunctional_requirements")),
                    as_list(c.con.get("parameters")))
    nfr_doc = {"nfrs": nfr}
    if "system_name" in c.req:
        nfr_doc["system_name"] = c.req["system_name"]
    return [
        (PREFIX + ".S1", "phase-6-requirements-table", {**c.req, "rows": fr}, "rows", fr, "functional_requirements"),
        (PREFIX + ".S2", "nfrs-v21", nfr_doc, "nfrs", nfr, "nonfunctional_requirements"),
        (PREFIX + ".S3", "phase-8-constants-table", {**c.con, "rows": par}, "rows", par, "parameters"),
    ]


# ---------------------------------------------------------------- the ledger of the G-1 rows, section requirements

ROWS = (
    ('REQ.R001', 'stage'),
    ('REQ.R002', 'stage'),
    ('REQ.R003', 'stage'),
    ('REQ.R004', 'stage'),
    ('REQ.R005', 'stage'),
    ('REQ.R006', 'stage'),
    ('REQ.R007', 'stage'),
    ('REQ.R008', 'stage'),
    ('REQ.R009', 'stage'),
    ('REQ.R010', 'stage'),
    ('REQ.R011', 'record'),
    ('REQ.R012', 'record'),
    ('REQ.R013', 'record'),
    ('REQ.R014', 'record'),
    ('REQ.R015', 'record'),
    ('REQ.R016', 'record'),
    ('REQ.R017', 'record'),
    ('REQ.R018', 'record'),
    ('REQ.R019', 'record'),
    ('REQ.R020', 'record'),
    ('REQ.R021', 'record'),
    ('REQ.R022', 'record'),
    ('REQ.R023', 'record'),
    ('REQ.R024', 'record'),
    ('REQ.R025', 'record'),
    ('REQ.R026', 'record'),
    ('REQ.R027', 'record'),
    ('REQ.R028', 'record'),
    ('REQ.R029', 'record'),
    ('REQ.R030', 'record'),
    ('REQ.R031', 'stage'),
    ('REQ.R032', 'record'),
    ('REQ.R033', 'record'),
    ('REQ.R034', 'record'),
    ('REQ.R035', 'record'),
    ('REQ.R036', 'record'),
    ('REQ.R037', 'record'),
    ('REQ.R038', 'record'),
    ('REQ.R039', 'record'),
    ('REQ.R040', 'record'),
    ('REQ.R041', 'record'),
    ('REQ.R042', 'record'),
    ('REQ.R043', 'stage'),
    ('REQ.R044', 'record'),
    ('REQ.R045', 'record'),
    ('REQ.R046', 'record'),
    ('REQ.R047', 'record'),
    ('REQ.R048', 'record'),
    ('REQ.R049', 'record'),
    ('REQ.R050', 'record'),
    ('REQ.R051', 'record'),
    ('REQ.R052', 'stage'),
    ('REQ.R053', 'record'),
    ('REQ.R054', 'record'),
    ('REQ.R055', 'record'),
    ('REQ.R056', 'record'),
    ('REQ.R057', 'stage'),
    ('REQ.R058', 'record'),
    ('REQ.R059', 'record'),
    ('REQ.R060', 'stage'),
    ('REQ.R061', 'stage'),
    ('REQ.R062', 'stage'),
    ('REQ.R063', 'stage'),
    ('REQ.R064', 'stage'),
    ('REQ.R065', 'stage'),
    ('REQ.R066', 'stage'),
    ('REQ.R067', 'stage'),
    ('REQ.R068', 'stage'),
    ('REQ.R069', 'record'),
    ('REQ.R070', 'record'),
    ('REQ.R071', 'record'),
    ('REQ.R072', 'record'),
    ('REQ.R073', 'record'),
    ('REQ.R074', 'record'),
    ('REQ.R075', 'record'),
    ('REQ.R076', 'record'),
    ('REQ.R077', 'record'),
    ('REQ.R078', 'record'),
    ('REQ.R079', 'stage'),
    ('REQ.R080', 'stage'),
    ('REQ.R081', 'record'),
    ('REQ.R082', 'record'),
    ('REQ.R083', 'record'),
    ('REQ.R084', 'record'),
    ('REQ.R085', 'record'),
    ('REQ.R086', 'record'),
    ('REQ.R087', 'record'),
    ('REQ.R088', 'record'),
    ('REQ.R089', 'record'),
    ('REQ.R090', 'record'),
    ('REQ.R091', 'stage'),
    ('REQ.R092', 'stage'),
    ('REQ.R093', 'stage'),
    ('REQ.R094', 'record'),
    ('REQ.R095', 'record'),
    ('REQ.R096', 'record'),
    ('REQ.R097', 'record'),
    ('REQ.R098', 'record'),
    ('REQ.R099', 'record'),
    ('REQ.R100', 'stage'),
    ('REQ.R101', 'stage'),
    ('REQ.R102', 'stage'),
    ('REQ.R103', 'stage'),
    ('REQ.R104', 'stage'),
    ('REQ.R105', 'stage'),
    ('REQ.R106', 'stage'),
    ('REQ.R107', 'record'),
    ('REQ.R108', 'record'),
    ('REQ.R109', 'record'),
    ('REQ.R110', 'record'),
    ('REQ.R111', 'record'),
    ('REQ.R112', 'record'),
    ('REQ.R113', 'record'),
    ('REQ.R114', 'record'),
    ('REQ.R115', 'record'),
    ('REQ.R116', 'record'),
    ('REQ.R117', 'record'),
    ('REQ.R118', 'record'),
    ('REQ.R119', 'stage'),
    ('REQ.R120', 'stage'),
    ('REQ.R121', 'record'),
    ('REQ.R122', 'record'),
    ('REQ.R123', 'record'),
    ('REQ.R124', 'record'),
    ('REQ.R125', 'record'),
    ('REQ.R126', 'record'),
    ('REQ.R127', 'record'),
    ('REQ.R128', 'record'),
    ('REQ.R129', 'record'),
    ('REQ.R130', 'stage'),
    ('REQ.R131', 'record'),
    ('REQ.R132', 'record'),
    ('REQ.R133', 'record'),
    ('REQ.R134', 'record'),
    ('REQ.R135', 'stage'),
    ('REQ.R136', 'stage'),
    ('REQ.R137', 'stage'),
    ('REQ.R138', 'stage'),
    ('REQ.R139', 'stage'),
    ('REQ.R140', 'stage'),
    ('REQ.R141', 'record'),
    ('REQ.R142', 'record'),
    ('REQ.R143', 'record'),
    ('REQ.R144', 'record'),
    ('REQ.R145', 'record'),
    ('REQ.R146', 'record'),
    ('REQ.R147', 'stage'),
    ('REQ.R148', 'stage'),
    ('REQ.R149', 'record'),
    ('REQ.R150', 'record'),
    ('REQ.R151', 'record'),
    ('REQ.R152', 'record'),
    ('REQ.R153', 'record'),
    ('REQ.R154', 'record'),
    ('REQ.R155', 'record'),
    ('REQ.R156', 'record'),
    ('REQ.R157', 'record'),
    ('REQ.R158', 'stage'),
    ('REQ.R159', 'record'),
    ('REQ.R160', 'record'),
    ('REQ.R161', 'record'),
    ('REQ.R162', 'record'),
    ('REQ.R163', 'stage'),
    ('REQ.R164', 'record'),
    ('REQ.R165', 'stage'),
    ('REQ.R166', 'stage'),
    ('REQ.R167', 'stage'),
    ('REQ.R168', 'stage'),
    ('REQ.R169', 'stage'),
    ('REQ.R170', 'stage'),
    ('REQ.R171', 'stage'),
    ('REQ.R172', 'stage'),
    ('REQ.R173', 'stage'),
    ('REQ.R174', 'stage'),
    ('REQ.R175', 'record'),
    ('REQ.R176', 'record'),
    ('REQ.R177', 'record'),
    ('REQ.R178', 'stage'),
    ('REQ.R179', 'stage'),
    ('REQ.R180', 'record'),
    ('REQ.R181', 'record'),
    ('REQ.R182', 'stage'),
    ('REQ.R183', 'stage'),
    ('REQ.R184', 'stage'),
    ('REQ.R185', 'stage'),
)

# A row whose rule is reported under two ids. The second id is a half that waits for another rule, and reports not_run alone.
SPLIT_OF = {PREFIX + ".R162.reverse": PREFIX + ".R162"}

# Rows that get no rule, with the reason. Every other row has a rule in RULES.
NO_RULE = {
    P + "008": "no rule: spreadsheet column layout for a marshaller, not a design file",
    P + "030": "no rule: contradicts the contract's schema rule. The row says the schema rejects keys it does not name, and the contract ignores unknown keys in every stage",
    P + "113": "no rule: the source line says 'material risk' and gives no threshold, so a rule would invent one",
    P + "142": "no rule: atomicity needs a reader to tell two behaviors from two noun phrases. The source says so in its exception",
    P + "145": "no rule: the c1v module-2 row has no field that holds a pass or fail test, and the audit rule 6 is a judgment",
    P + "146": "no rule: the source names no technology list, only the three examples of function names. A technology name screen needs a judgment about Module 1 constraints",
    P + "164": "no rule: the delving report records gaps only, so it cannot show that all 15 lenses ran on each requirement",
    P + "165": "no rule: the delving report records gaps only, so it cannot show that all 24 categories were audited for each use case",
    P + "173": "no rule: a refusal to proceed leaves no artifact, and an invented actor cannot be told from a real one without the Module 1 files",
    P + "176": "no rule: no c1v FMEA field links a failure mode to a requirement, so the link would be invented",
    P + "183": "no rule: spreadsheet marshalling and template quirks, not a design file",
    P + "184": "no rule: spreadsheet cell positions, not a design file",
    P + "185": "no rule: checks the method notes, not a design artifact",
}
for _n in range(79, 101):  # the flat shape of the c1v schemas file and its mirrors. The module shape rule sets it aside
    NO_RULE[f"{P}{_n:03d}"] = "no rule: flat shape, the module shape rule"


# ---------------------------------------------------------------- the check

def contract_check(args, report):
    SC.load_jsonschema()
    c = Ctx(args.docs, args.upstream)
    for name in PINNED_SCHEMAS:
        copy = REF / "schemas" / f"{name}.schema.json"
        report.source(f"skills/requirements/references/schemas/{name}.schema.json", C1V_COMMIT if name == GENERATED_SCHEMA else PRD_COMMIT, SC.sha256_bytes(copy))
    for name in PINNED_ENGINES:
        report.source(f"skills/requirements/references/engines/{name}.json", C1V_COMMIT, SC.sha256_bytes(REF / "engines" / f"{name}.json"))
    ledger = dict(ROWS)
    todo = list(ROWS) + [(rid, ledger[parent]) for rid, parent in SPLIT_OF.items()]
    for rid, cls in todo:
        fn = RULES.get(rid)
        if fn is None:
            continue
        try:
            failing = fn(c)
        except NotRun as e:
            report.not_run(rid, rid, cls, str(e))
            continue
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, re.error) as e:
            raise SC.BadInput(f"rule {rid} cannot read the copy: {type(e).__name__} {e}")
        if cls == "record":
            report.per_record(rid, rid, failing)
        else:
            report.rule(rid, rid, cls, failing)
    for rid, schema_name, doc, key, records, copy_key in schema_views(c):
        ids, root = schema_errors(schema_name, doc, key, records, copy_key)
        report.per_record(rid, rid, ids)
        report.rule(rid + ".root", rid + ".root", "stage", root)


# ---------------------------------------------------------------- apply

def kind_of(rid):
    return next((k for k, pattern in RECORD_IDS.items() if re.match(pattern, rid)), None)


def schema_for(kind):
    return {"FR": fr_row, "NFR": nfr_row, "PAR": con_row}[kind]()


def apply(records, args):
    """FR, NFR and PAR records get the c1v row schema and every record rule that reads one record alone.
    BUD and DEC records have no c1v schema, so they get the shape check. A stage effect may have any ID."""
    out = SC.record_shape_problems(records)
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or r.get("kind") == "stage_effect":
            continue
        rid, kind = r["id"], kind_of(r["id"])
        if kind is None:
            out.append(f"{rid}: the ID matches none of FR-n, NFR-n, PAR-n, BUD-n, DEC-n")
            continue
        if r.get("action", "add") == "retire" or not isinstance(r.get("body"), dict) or kind not in POP:
            continue
        rec = {**r["body"], "id": rid}
        if r["body"].get("id", rid) != rid:
            out.append(f"{rid}: field id is {r['body']['id']}, the record ID differs")
        out += [f"{rid}: breaks the c1v row schema: {why}" for why in problems(schema_for(kind), rec)]
        for row_id, (kinds, test, intrinsic) in PER.items():
            if intrinsic and kind in kinds and not test(rec, None):
                out.append(f"{rid}: breaks {row_id}")
    return out


# ---------------------------------------------------------------- draw

def group_label(fr, by_class):
    """The frame of one requirement. The c1v class when the copy has one, else the first use case it cites."""
    if by_class:
        return fr["requirement_class"] if isinstance(fr.get("requirement_class"), str) else "no class"
    first = next((s for s in as_list(fr.get("source")) if isinstance(s, dict) and text_ok(s.get("record_id"))), None)
    return first["record_id"] if first else "no use case"


def draw_pages(doc):
    """One page: a frame per class, or per use case when no requirement has a class, and one node per functional requirement."""
    frs = dicts(doc.get("functional_requirements"))
    if not frs:
        raise SC.BadInput("the copy holds no functional requirement to draw")
    by_class = any("requirement_class" in f for f in frs)
    groups = {}
    for i, f in enumerate(frs):
        groups.setdefault(group_label(f, by_class), []).append(rid_of(f, i))
    q = lambda s: '"' + str(s).replace('"', "'") + '"'
    title = f"Functional requirements, {len(frs)} in {len(groups)} frames"
    out = ["flowchart down", f"title: {title}", "icons: off"]
    for g, (label, ids) in enumerate(groups.items(), 1):
        out.append(f"group g{g} = {q(label)} [outline] {{")
        out += [f"  g{g}n{n} = {q(i)}" for n, i in enumerate(ids)]
        out.append("}")
    return [("Functional requirements", "\n".join(out) + "\n")]


def contract_draw(args):
    doc = SC.one_doc(args.docs, REQ_FILE)
    return SC.scene_from_ofk(draw_pages(doc), "Functional requirements")


# ---------------------------------------------------------------- check of a fresh package

PLAIN_DISPOSITIONS = ("requirement", "traced")  # these two need a requirement id. Any other word is a documented disposition


def untraced(entries, key, wanted, known):
    """The wanted names whose entry under key is missing, names an id that does not exist, or names none without a documented disposition."""
    by_name = {e.get(key): e for e in dicts(entries)}
    out = []
    for name in wanted:
        e = by_name.get(name)
        ids = [i for i in as_list(e.get("requirement_ids")) if isinstance(i, str)] if e else []
        documented = e is not None and text_ok(e.get("disposition")) and e["disposition"] not in PLAIN_DISPOSITIONS
        if e is None or any(i not in known for i in ids) or not (ids or documented):
            out.append(name)
    return out


def package_rules(pkg, steps, fmea_rows, report):
    rows = pkg["requirements.json"]["requirements"]
    ids = [r.get("id") for r in rows]
    counts = {i: ids.count(i) for i in ids if text_ok(i)}
    report.rule(PREFIX + ".P1", PREFIX + ".P1", "stage",
                [f"requirements/{n} has no id" for n, i in enumerate(ids) if not text_ok(i)] + [i for i, n in counts.items() if n > 1])
    coverage = pkg.get("coverage.json", {})
    known = set(counts)
    for rid, what, wanted, entries, key in ((".P2", "system step", steps, coverage.get("system_steps"), "step"),
                                            (".P3", "FMEA row", fmea_rows, coverage.get("fmea_ledger"), "fm")):
        if wanted is None:
            report.not_run(PREFIX + rid, PREFIX + rid, "stage", f"no upstream copy gives the {what}s")
        else:
            report.rule(PREFIX + rid, PREFIX + rid, "stage", untraced(entries, key, wanted, known))
    report.rule(PREFIX + ".P4", PREFIX + ".P4", "stage", [str(r.get("id")) for r in rows if not text_ok(r.get("acceptance_check"))])
    report.rule(PREFIX + ".P5", PREFIX + ".P5", "stage", SC.unread_rows(pkg.get("verification.json", {}).get("reviews"), [i for i in ids if text_ok(i)]))


def package_check(argv):
    """check --package DIR --report R.json [--upstream use-case-behavior=DIR] [--upstream fmea=DIR]: the rules of a fresh package in the shape of references/extraction.md."""
    try:
        ap = argparse.ArgumentParser(prog="requirements.py check")
        ap.add_argument("command")
        ap.add_argument("--package", required=True)
        ap.add_argument("--report", required=True)
        ap.add_argument("--upstream", action="append", default=[])
        try:
            args = ap.parse_args(argv)
        except SystemExit:
            return SC.BAD_INPUT
        upstream = SC.upstream_paths(args.upstream)
        docs = SC.copy_docs(args.package)
        if not isinstance(docs.get("requirements.json"), dict) or not isinstance(docs["requirements.json"].get("requirements"), list):
            raise SC.BadInput(f"{args.package} needs a requirements.json that holds a requirements list")
        for name in ("coverage.json", "verification.json"):
            if name in docs and not isinstance(docs[name], dict):
                raise SC.BadInput(f"{name} is not a JSON object")
        for n, r in enumerate(docs["requirements.json"]["requirements"]):
            if not isinstance(r, dict):
                raise SC.BadInput(f"requirements.json requirements/{n} is not an object")
        steps = fmea_rows = None
        if "use-case-behavior" in upstream:
            steps = [f"{rec}/{st}" for rec, st, _ in behavior_system_steps(SC.one_doc(SC.copy_docs(upstream["use-case-behavior"]), UCB_FILE))]
        if "fmea" in upstream:
            fmea_rows = [r.get("id") for r in dicts(SC.one_doc(SC.copy_docs(upstream["fmea"]), "fmea-spec-*.json").get("rows"))]
        report = SC.Report(STAGE, __file__, args.package)
        package_rules(docs, steps, fmea_rows, report)
        doc = report.doc()
        problems = SC.report_problems(doc)
        if problems:
            raise SC.BadInput("the report breaks its schema: " + "; ".join(problems))
        SC.write_new(args.report, json.dumps(doc, indent=1) + "\n")
        c = doc["counts"]
        print(f"{doc['verdict'].upper()} {STAGE}: {len(doc['rules'])} rules, stage failures {c['stage_failures']}. {args.report}")
        return SC.FAIL if doc["verdict"] == "fail" else SC.PASS
    except SC.BadInput as e:
        print(f"BAD INPUT {STAGE} check: {e}", file=sys.stderr)
        return SC.BAD_INPUT


def other_commands(argv):
    if argv[:1] == ["check"] and "--package" in argv:
        return package_check(argv)
    print("requirements has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


if __name__ == "__main__":
    sys.exit(SC.main(STAGE, sys.argv[1:], other_commands, apply=apply, check=contract_check, draw=contract_draw))
