#!/usr/bin/env python3
"""Form-function stage script. Python 3 standard library plus jsonschema.

  form_function.py apply --manifest M --cr CR-n --records R.json --out-dir PLANS
  form_function.py check --copy COPY --report REPORT.json [--upstream ffbd=C] [--upstream fmea=C] [--upstream requirements=C]
  form_function.py draw  --copy COPY --out form-function-<stamp>.openflow.json

The calling form is in ../../change/references/stage-contract.md. The rules are the form-function rows of the G-1 table
(`FF.R001` to `FF.R249`), the two allocation rules `FF.A1` and `FF.A2`, and the schema rules `FF.S1` and `FF.S1.root`.
Every rule tests the c1v field names and shapes as the c1v source states them. The sources are in ../references/sources.md.
There are no older commands.
"""
import argparse
import collections
import functools
import json
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
REFS = HERE.parent / "references"
STAGE, PREFIX = "form-function", "FF"
MAP_FILE, ALLOC_FILE = "form-function-map-v1-*.json", "requirement-allocation-*.json"
FFBD_FILE, FMEA_FILE, REQ_FILE = "ffbd-v1-*.json", "fmea-spec-*.json", "requirements-[0-9]*.json"
C1V_COMMIT = "cfa37cd7"
PRD_COMMIT = "prd-2026-11-17"  # a prd copy, it departs from c1v cfa37cd7 by the renames of 2026-11-17
SCHEMA_FILE = REFS / "form-function-map-v1.schema.json"
SCHEMA_SOURCE = "skills/form-function/references/form-function-map-v1.schema.json"
ENGINE_DIR = REFS / "engines"
ENGINE_SOURCES = ("m5-form-function.json", "m5-form-function-morphological.json", "templates/m5-form-classes.json")

# The documents the rules read, besides the map and the allocation file. Each is found by its _schema value, never by file name.
TAGS = {
    "T1": "module-5.phase-1-form-taxonomy.v1",
    "T2": "module-5.phase-2-function-taxonomy.v1",
    "T3": "module-5.phase-3-form-function-concept.v1",
    "T4": "module-5.phase-4-solution-neutral-concept.v1",
    "T5": "module-5.phase-5-concept-expansion.v1",
    "E": "form_function_map.runtime-envelope.v1",
}
MAP_TAG = "module-5.form-function-map.v1"

# The G-1 rows that have a rule: (rule id, class). The guide row of a rule is its rule ID.
ROWS = (
    ("FF.R001", "record"),
    ("FF.R002", "record"),
    ("FF.R003", "record"),
    ("FF.R004", "record"),
    ("FF.R005", "record"),
    ("FF.R006", "record"),
    ("FF.R007", "record"),
    ("FF.R008", "record"),
    ("FF.R009", "record"),
    ("FF.R010", "record"),
    ("FF.R011", "record"),
    ("FF.R012", "record"),
    ("FF.R013", "record"),
    ("FF.R014", "record"),
    ("FF.R015", "record"),
    ("FF.R016", "record"),
    ("FF.R017", "record"),
    ("FF.R018", "record"),
    ("FF.R019", "record"),
    ("FF.R020", "record"),
    ("FF.R021", "record"),
    ("FF.R022", "record"),
    ("FF.R023", "record"),
    ("FF.R024", "stage"),
    ("FF.R025", "record"),
    ("FF.R026", "record"),
    ("FF.R027", "record"),
    ("FF.R028", "record"),
    ("FF.R029", "record"),
    ("FF.R030", "stage"),
    ("FF.R031", "record"),
    ("FF.R032", "stage"),
    ("FF.R033", "record"),
    ("FF.R034", "record"),
    ("FF.R035", "record"),
    ("FF.R036", "stage"),
    ("FF.R037", "record"),
    ("FF.R038", "stage"),
    ("FF.R039", "stage"),
    ("FF.R040", "record"),
    ("FF.R041", "stage"),
    ("FF.R042", "record"),
    ("FF.R043", "record"),
    ("FF.R044", "stage"),
    ("FF.R045", "record"),
    ("FF.R046", "record"),
    ("FF.R047", "stage"),
    ("FF.R048", "stage"),
    ("FF.R049", "stage"),
    ("FF.R050", "stage"),
    ("FF.R051", "stage"),
    ("FF.R052", "stage"),
    ("FF.R053", "stage"),
    ("FF.R054", "stage"),
    ("FF.R055", "stage"),
    ("FF.R056", "stage"),
    ("FF.R057", "stage"),
    ("FF.R058", "stage"),
    ("FF.R059", "stage"),
    ("FF.R060", "stage"),
    ("FF.R061", "stage"),
    ("FF.R062", "stage"),
    ("FF.R063", "record"),
    ("FF.R064", "stage"),
    ("FF.R065", "stage"),
    ("FF.R066", "record"),
    ("FF.R067", "record"),
    ("FF.R068", "record"),
    ("FF.R069", "record"),
    ("FF.R070", "record"),
    ("FF.R071", "record"),
    ("FF.R072", "record"),
    ("FF.R073", "record"),
    ("FF.R074", "record"),
    ("FF.R075", "record"),
    ("FF.R076", "stage"),
    ("FF.R077", "stage"),
    ("FF.R078", "stage"),
    ("FF.R079", "stage"),
    ("FF.R080", "record"),
    ("FF.R081", "record"),
    ("FF.R082", "record"),
    ("FF.R083", "record"),
    ("FF.R084", "stage"),
    ("FF.R085", "stage"),
    ("FF.R086", "stage"),
    ("FF.R087", "stage"),
    ("FF.R088", "stage"),
    ("FF.R089", "record"),
    ("FF.R090", "stage"),
    ("FF.R091", "record"),
    ("FF.R092", "record"),
    ("FF.R093", "record"),
    ("FF.R094", "stage"),
    ("FF.R095", "stage"),
    ("FF.R096", "stage"),
    ("FF.R097", "stage"),
    ("FF.R098", "stage"),
    ("FF.R099", "stage"),
    ("FF.R100", "record"),
    ("FF.R101", "record"),
    ("FF.R102", "stage"),
    ("FF.R103", "stage"),
    ("FF.R104", "record"),
    ("FF.R105", "stage"),
    ("FF.R106", "record"),
    ("FF.R107", "stage"),
    ("FF.R108", "record"),
    ("FF.R109", "stage"),
    ("FF.R110", "record"),
    ("FF.R111", "stage"),
    ("FF.R112", "stage"),
    ("FF.R113", "stage"),
    ("FF.R114", "stage"),
    ("FF.R115", "stage"),
    ("FF.R116", "stage"),
    ("FF.R117", "stage"),
    ("FF.R118", "stage"),
    ("FF.R119", "stage"),
    ("FF.R120", "stage"),
    ("FF.R121", "stage"),
    ("FF.R122", "stage"),
    ("FF.R123", "record"),
    ("FF.R124", "record"),
    ("FF.R125", "record"),
    ("FF.R126", "stage"),
    ("FF.R127", "stage"),
    ("FF.R128", "stage"),
    ("FF.R129", "record"),
    ("FF.R130", "stage"),
    ("FF.R131", "stage"),
    ("FF.R132", "stage"),
    ("FF.R133", "stage"),
    ("FF.R134", "stage"),
    ("FF.R135", "stage"),
    ("FF.R136", "stage"),
    ("FF.R137", "stage"),
    ("FF.R138", "stage"),
    ("FF.R139", "record"),
    ("FF.R140", "stage"),
    ("FF.R141", "record"),
    ("FF.R142", "record"),
    ("FF.R143", "record"),
    ("FF.R144", "record"),
    ("FF.R145", "record"),
    ("FF.R146", "stage"),
    ("FF.R147", "stage"),
    ("FF.R148", "stage"),
    ("FF.R149", "stage"),
    ("FF.R150", "record"),
    ("FF.R151", "record"),
    ("FF.R152", "record"),
    ("FF.R153", "record"),
    ("FF.R154", "record"),
    ("FF.R155", "record"),
    ("FF.R156", "record"),
    ("FF.R157", "record"),
    ("FF.R158", "stage"),
    ("FF.R159", "stage"),
    ("FF.R160", "stage"),
    ("FF.R161", "record"),
    ("FF.R162", "stage"),
    ("FF.R163", "stage"),
    ("FF.R164", "record"),
    ("FF.R165", "record"),
    ("FF.R166", "record"),
    ("FF.R167", "record"),
    ("FF.R168", "stage"),
    ("FF.R169", "stage"),
    ("FF.R170", "stage"),
    ("FF.R171", "record"),
    ("FF.R172", "record"),
    ("FF.R173", "stage"),
    ("FF.R174", "stage"),
    ("FF.R175", "stage"),
    ("FF.R176", "record"),
    ("FF.R177", "record"),
    ("FF.R178", "record"),
    ("FF.R179", "stage"),
    ("FF.R180", "stage"),
    ("FF.R181", "record"),
    ("FF.R182", "record"),
    ("FF.R183", "record"),
    ("FF.R184", "stage"),
    ("FF.R185", "record"),
    ("FF.R186", "record"),
    ("FF.R187", "stage"),
    ("FF.R188", "record"),
    ("FF.R189", "record"),
    ("FF.R190", "stage"),
    ("FF.R191", "record"),
    ("FF.R192", "record"),
    ("FF.R193", "stage"),
    ("FF.R194", "record"),
    ("FF.R195", "record"),
    ("FF.R196", "stage"),
    ("FF.R197", "record"),
    ("FF.R198", "record"),
    ("FF.R199", "record"),
    ("FF.R200", "record"),
    ("FF.R201", "record"),
    ("FF.R202", "stage"),
    ("FF.R203", "record"),
    ("FF.R204", "record"),
    ("FF.R205", "record"),
    ("FF.R206", "stage"),
    ("FF.R207", "record"),
    ("FF.R208", "record"),
    ("FF.R209", "record"),
    ("FF.R210", "stage"),
    ("FF.R211", "stage"),
    ("FF.R212", "stage"),
    ("FF.R213", "record"),
    ("FF.R214", "stage"),
    ("FF.R215", "stage"),
    ("FF.R216", "stage"),
    ("FF.R217", "stage"),
    ("FF.R218", "stage"),
    ("FF.R219", "stage"),
    ("FF.R220", "stage"),
    ("FF.R221", "stage"),
    ("FF.R222", "stage"),
    ("FF.R223", "stage"),
    ("FF.R224", "stage"),
    ("FF.R225", "stage"),
    ("FF.R226", "stage"),
    ("FF.R227", "stage"),
    ("FF.R228", "stage"),
    ("FF.R229", "stage"),
    ("FF.R230", "stage"),
    ("FF.R231", "stage"),
    ("FF.R232", "stage"),
    ("FF.R233", "stage"),
    ("FF.R234", "stage"),
    ("FF.R235", "stage"),
    ("FF.R236", "stage"),
    ("FF.R237", "stage"),
    ("FF.R238", "stage"),
)
ROW = dict(ROWS)

FUNCTION_ID = re.compile(r"^F\.\d+(\.\d+)*$")
FORM_ID = re.compile(r"^FR\.\d{2,}$")
FMEA_ID = re.compile(r"^FM\.\d{2,}$")
NFR_ID = re.compile(r"^NFR\.\d{2,}$")
TOP_LEVEL = re.compile(r"^F\.\d+$")
CELL_RECORD = re.compile(r"^MAP\.F\.\d+(\.\d+)*\.FR\.\d{2,}$")
RECORD_ID = (r"^(ALC\.(FR|NFR)-\d+|FR\.\d{2,}|INV\.F\.\d+(\.\d+)*|MAP\.F\.\d+(\.\d+)*\.FR\.\d{2,}|SCORE\.F\.\d+(\.\d+)*\.FR\.\d{2,}"
             r"|OP\.F\.\d+(\.\d+)*\..+|ALT\.F\.\d+(\.\d+)*|M5-D\d{2,}|EFF\.form-function\.CR-?\d+"
             r"|CPATH\.F\.\d+(\.\d+)*\.FR\.\d{2,}|CELL\.F\.\d+(\.\d+)*\.FR\.\d{2,}|PART\.FR\.\d{2,}\..+)$")
EPS = 1e-6


class Blocked(Exception):
    """The rule cannot be judged: a document it reads is absent, or another rule blocks it."""


# ---------------------------------------------------------------- pointers and shapes

MISSING = object()


def at(doc, ptr):
    cur = doc
    for p in [x for x in ptr.split("/") if x]:
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur = cur[int(p)]
        else:
            return MISSING
    return cur


def each(doc, ptr):
    """(pointer, value) for every match of a pointer in which * stands for each list item or map value. Absent paths give nothing."""
    def walk(cur, parts, here):
        if not parts:
            yield here, cur
            return
        p, rest = parts[0], parts[1:]
        if p == "*":
            if isinstance(cur, list):
                for i, v in enumerate(cur):
                    yield from walk(v, rest, f"{here}/{i}")
            elif isinstance(cur, dict):
                for k, v in cur.items():
                    yield from walk(v, rest, f"{here}/{k}")
        elif isinstance(cur, dict) and p in cur:
            yield from walk(cur[p], rest, f"{here}/{p}")
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            yield from walk(cur[int(p)], rest, f"{here}/{p}")
    return list(walk(doc, [x for x in ptr.split("/") if x], ""))


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def clip(text, n=160):
    text = str(text)
    return text if len(text) <= n else text[:n - 1] + "..."


# A shape is "str", "int", "num", "bool", "any", or a tuple whose first item names the kind:
#   ("enum", [v..]) ("lit", v) ("re", rx) ("minlen", n) ("range", lo, hi) ("irange", lo, hi) ("nullable", s)
#   ("list", s, min) ("map", s) ("obj", {required}, {optional}) ("oneof", s1, s2)
def sp(v, s, w=""):
    """Why a value does not fit a shape, as a list of messages."""
    kind = s if isinstance(s, str) else s[0]
    if kind in ("list", "map", "obj"):
        return sp_container(v, s, w)
    if kind == "nullable":
        return [] if v is None else sp(v, s[1], w)
    if kind == "oneof":
        return [] if any(not sp(v, x, w) for x in s[1:]) else [f"{w or '(value)'} fits none of the allowed shapes"]
    return sp_scalar(v, s, w or "(value)")


def sp_scalar(v, s, here):
    if s == "any":
        return []
    if s == "str":
        return [] if isinstance(v, str) else [f"{here} is not a string"]
    if s == "int":
        return [] if is_int(v) else [f"{here} is not an integer"]
    if s == "num":
        return [] if is_num(v) else [f"{here} is not a number"]
    if s == "bool":
        return [] if isinstance(v, bool) else [f"{here} is not a boolean"]
    kind = s[0]
    if kind == "enum":
        return [] if isinstance(v, str) and v in s[1] else [f"{here} is {clip(v, 40)!r}, not one of {', '.join(s[1])}"]
    if kind == "lit":
        return [] if v == s[1] and type(v) is type(s[1]) else [f"{here} is not {s[1]!r}"]
    if kind == "re":
        return [] if isinstance(v, str) and re.search(s[1], v) else [f"{here} does not match {s[1]}"]
    if kind == "minlen":
        return [] if isinstance(v, str) and len(v) >= s[1] else [f"{here} is not a string of {s[1]} characters or more"]
    if kind == "range":
        return [] if is_num(v) and s[1] <= v <= s[2] else [f"{here} is not a number from {s[1]} to {s[2]}"]
    if kind == "irange":
        return [] if is_int(v) and s[1] <= v <= s[2] else [f"{here} is not an integer from {s[1]} to {s[2]}"]
    raise ValueError(f"unknown shape {s!r}")


def sp_container(v, s, w):
    here = w or "(value)"
    kind = s[0]
    if kind == "list":
        if not isinstance(v, list):
            return [f"{here} is not a list"]
        out = [f"{here} holds {len(v)} items, at least {s[2]} needed"] if len(v) < s[2] else []
        for i, x in enumerate(v):
            out += sp(x, s[1], f"{w}/{i}")
        return out
    if not isinstance(v, dict):
        return [f"{here} is not an object"]
    out = []
    if kind == "map":
        for k, x in v.items():
            out += sp(x, s[1], f"{w}/{k}")
        return out
    for k, sub in s[1].items():
        if k not in v:
            out.append(f"{w}/{k} is missing")
        else:
            out += sp(v[k], sub, f"{w}/{k}")
    for k, sub in (s[2] if len(s) > 2 else {}).items():
        if k in v:
            out += sp(v[k], sub, f"{w}/{k}")
    return out


def shape_enum(*vals):
    return ("enum", list(vals))


def lst(item, minimum=0):
    return ("list", item, minimum)


def obj(req, opt=None):
    return ("obj", req, opt or {})


# ---------------------------------------------------------------- the c1v shapes the rules name

PHASE_STATUS = shape_enum("planned", "in_progress", "complete", "needs_revision")
SOURCE_REF = obj({"phase": "str", "artifact": "str", "relationship": shape_enum("sourced_from", "also_appears_in", "derived_from", "refines")},
                 {"note": "str"})
METADATA = obj({"phase_number": ("irange", 0, 12), "phase_slug": "str", "phase_name": "str", "schema_version": "str",
                "project_id": "int", "project_name": "str", "author": "str", "generated_at": "str", "generator": "str"},
               {"revision": ("irange", 0, 10 ** 9)})
ENVELOPE = {"_output_path": "str", "_phase_status": PHASE_STATUS, "metadata": METADATA}
GLOSSARY = lst(SOURCE_REF)

FORM_KINDS = ["service", "library", "adapter", "store", "ui", "job", "external"]
RELATIONS = ["primary", "secondary", "fallback"]
UNCERTAINTY = ["green", "yellow", "red"]
CITATION_SOURCES = ["Stevens1974", "Bass2021"]
STATUS_VALUES = ["ready", "needs_user_input", "failed"]
BLOCK_KINDS = ["pp", "po", "pf", "op", "oo", "of", "fp", "fo", "ff"]
FREL_KINDS = ["connection", "spatial", "topological", "address", "sequence", "membership", "ownership", "human"]
INTERACTION_KINDS = ["create", "destroy", "affect", "instrument"]
PO_CELLS = ["c", "c'", "a", "d", "d'", "I", "none"]
BLUEPRINTS = ["transporting_mass", "transferring_information", "engaging_employee", "making_decision", "assembling_parts", "none"]
CARDINALITIES = ["no_instrument", "operand_as_instrument", "one_to_one_same_operand", "one_to_one_multiple_operands", "one_to_many", "many_to_many"]
STRUCTURE_EXCEPTIONS = ["gravity", "electromagnetic", "ballistic", "software_sequence", "software_address", "software_location", "none"]
NON_IDEALITIES = ["moving", "containing", "storing", "monitoring", "error_correction", "data_movement", "other"]
NAMING = ["operand_process_instrument", "operand_process", "operand_instrument", "process_instrument", "process", "instrument"]
OPERAND_SPEC = ["different_operand_different_process", "different_operand_same_process", "part_of", "type_of", "attribute_of",
                "informational_object_of_attribute"]
PROCESS_SPEC = ["different_process", "type_of_process", "added_attribute"]
CLUSTER_BASES = ["process_centric", "form_centric_interactions", "form_centric_structure"]
REVIEW_STATES = ["not_started", "first_pass_complete", "clustering_compared", "revised", "approved"]
OPERAND_INTERACTIONS = {
    "matter": (["mechanical", "biochemical"], ["mass_exchange", "force_momentum", "chemical", "biological"]),
    "energy": (["none"], ["work", "thermal"]),
    "information": (["signal", "thought"], ["data", "commands", "cognitive", "affective"]),
}

CONCEPT_QUALITY = obj({"specificity": ("range", 0, 1), "coupling": ("range", 0, 1), "Q": ("range", 0, 1),
                       "math_derivation_v2": obj({"formula": ("lit", "Q = specificity * (1 - coupling)"),
                                                  "citations": lst(obj({"source": shape_enum(*CITATION_SOURCES), "locator": "str", "formula_ref": "str"}), 2),
                                                  "engine": ("lit", "NFREngineInterpreter")})})
MATH_DERIVATION = obj({"formula": "str", "kb_source": "str"},
                      {"inputs": ("map", ("oneof", "str", "num")), "kb_section": "str", "result": ("oneof", "str", "num")})
MATRIX_DERIVATION = obj({"formula": "str", "kb_source": "str", "result_kind": ("lit", "matrix"),
                         "result_matrix": lst(lst(("oneof", "num", "str"))),
                         "result_shape": ("list", "int", 2), "result_is_square": "bool"},
                        {"inputs": ("map", ("oneof", "str", "num")), "kb_section": "str", "result": ("oneof", "str", "num")})


# ---------------------------------------------------------------- the documents of one check

class Ctx:
    def __init__(self, args):
        self.args = args
        self.docs = args.docs
        self.M = SC.one_doc(args.docs, MAP_FILE)
        self.A = SC.one_doc(args.docs, ALLOC_FILE)
        for name, d in (("form-function map", self.M), ("allocation", self.A)):
            if not isinstance(d, dict):
                raise SC.BadInput(f"the {name} file is not a JSON object")
        self._up = {}

    def tagged(self, key):
        hits = [d for d in self.docs.values() if isinstance(d, dict) and d.get("_schema") == TAGS[key]]
        if len(hits) > 1:
            raise SC.BadInput(f"the copy holds {len(hits)} documents tagged {TAGS[key]}")
        return hits[0] if hits else None

    def home(self, key):
        if key == "M":
            return self.M
        if key == "A":
            return self.A
        d = self.tagged(key)
        if d is None:
            raise Blocked(f"the copy holds no document tagged {TAGS[key]}")
        return d

    def upstream(self, stage, pattern):
        if stage not in self._up:
            path = self.args.upstream.get(stage)
            if not path:
                raise Blocked(f"no --upstream {stage}=<copy> was given")
            try:
                doc = SC.one_doc(SC.copy_docs(path), pattern)
            except SC.BadInput as e:
                raise Blocked(str(e))
            if not isinstance(doc, dict):
                raise Blocked(f"the {stage} file is not a JSON object")
            self._up[stage] = doc
        return self._up[stage]

    def template_doc(self):
        """The class template document: a copy file with a version and a classes map."""
        hits = [d for d in self.docs.values() if isinstance(d, dict) and isinstance(d.get("classes"), dict) and "version" in d]
        return hits[0] if hits else None


RULES = {}


def reg(rid, fn):
    if rid not in ROW and rid not in ("FF.A1", "FF.A2"):
        raise ValueError(f"{rid} is not a row of the form-function table")
    if rid in RULES:
        raise ValueError(f"{rid} is registered twice")
    RULES[rid] = fn


def lists(doc, ptr):
    v = at(doc, ptr)
    return [e for e in v if isinstance(e, dict)] if isinstance(v, list) else []


def owner_id(M, ptr):
    """The record ID of the map element a pointer lies in, as the merge targets name it. The ID of a keyed element is built from its keys:
    MAP.<function_id>.<form_id> for a cell, SCORE.<function_id>.<form_id> for a scored cell, OP.<function_id>.<operand>.<process> for an
    operand entry and ALT.<function_id> for a decomposition."""
    parts = [p for p in ptr.split("/") if p]
    if not parts:
        return "(root)"
    top = parts[0]
    if top == "decision_audit" and len(parts) > 1:
        e = at(M, f"/decision_audit/{parts[1]}")
        return str(e.get("decision_id", ptr)) if isinstance(e, dict) else ptr
    if top.startswith("phase_") and len(parts) >= 3:
        e = at(M, "/" + "/".join(parts[:3]))
        if isinstance(e, dict):
            if top == "phase_3_concept_mapping_matrix":
                return f"MAP.{e.get('function_id')}.{e.get('form_id')}"
            if top == "phase_4_concept_quality_scoring":
                return f"SCORE.{e.get('function_id')}.{e.get('form_id')}"
            if top == "phase_5_operand_process_catalog":
                return f"OP.{e.get('function_id')}.{e.get('operand')}.{e.get('process')}"
            if top == "phase_6_concept_alternatives":
                return f"ALT.{e.get('function_id')}"
            return str(e.get("id", ptr))
    return "/" + "/".join(parts[:2])


def ident_map(c, doc, ptr, e):
    return owner_id(doc, ptr)


def ident_key(*keys):
    def f(c, doc, ptr, e):
        for k in keys:
            if isinstance(e, dict) and isinstance(e.get(k), str) and e[k]:
                return e[k]
        return ptr
    return f


def elem_fn(home, parts, ident, optional=False, minimum=0):
    """A rule over collections. parts is a list of (collection pointer, shape of one element). minimum is the least item count."""
    def fn(c):
        doc = c.home(home)
        out = []
        for coll, shape in parts:
            items = at(doc, coll)
            if items is MISSING:
                if not optional:
                    out.append((coll, "is missing"))
                continue
            if not isinstance(items, list):
                out.append((coll, "is not a list"))
                continue
            if len(items) < minimum:
                out.append((coll, f"holds {len(items)} items, at least {minimum} needed"))
            for i, e in enumerate(items):
                why = sp(e, shape)
                if why:
                    out.append((ident(c, doc, f"{coll}/{i}", e), clip("; ".join(why))))
        return out
    return fn


def elem(rid, home, parts, ident, optional=False, minimum=0):
    reg(rid, elem_fn(home, parts, ident, optional, minimum))


def all_forms(c):
    """(pointer, form) for the forms of the inventory, then for the forms the allocation file holds that the inventory lacks.
    A form record of a change lands in the allocation file, so the form rules judge it there."""
    inv = lists(c.M, P1 + "/forms")
    known = {f.get("id") for f in inv}
    out = [(f"{P1}/forms/{i}", f) for i, f in enumerate(inv)]
    out += [(f"/allocation/forms/{i}", f) for i, f in enumerate(lists(c.A, "/forms")) if f.get("id") not in known]
    return out


def forms_fn(shape):
    def fn(c):
        return [(str(f.get("id", p)), clip("; ".join(w))) for p, f in all_forms(c) for w in [sp(f, shape)] if w]
    return fn


def forms_rule(rid, shape):
    reg(rid, forms_fn(shape))


def joined(*fns):
    def fn(c):
        return [x for f in fns for x in f(c)]
    return fn


def value(rid, home, ptr, shape, label=None):
    """One rule over a single value, such as an object or a list, at a pointer."""
    def fn(c):
        v = at(c.home(home), ptr)
        if v is MISSING:
            return [(label or ptr, "is missing")]
        why = sp(v, shape)
        return [(label or ptr, clip("; ".join(why)))] if why else []
    reg(rid, fn)


def custom(rid):
    def deco(fn):
        reg(rid, fn)
        return fn
    return deco


# ---------------------------------------------------------------- the map: shared rules, FF.R001 to FF.R023

P1, P2, P3, P4, P5, P6 = ("/phase_1_form_inventory", "/phase_2_function_inventory", "/phase_3_concept_mapping_matrix",
                          "/phase_4_concept_quality_scoring", "/phase_5_operand_process_catalog", "/phase_6_concept_alternatives")
FN_SHAPE, FORM_SHAPE = ("re", FUNCTION_ID.pattern), ("re", FORM_ID.pattern)
SCORED = P4 + "/scored_cells"


def quality(shape):
    return obj({"concept_quality": shape})


def derivation(shape):
    return quality(obj({"math_derivation_v2": shape}))


elem("FF.R001", "M", [(P2 + "/functions", obj({"id": FN_SHAPE})), (P3 + "/cells", obj({"function_id": FN_SHAPE})),
                      (SCORED, obj({"function_id": FN_SHAPE})), (P5 + "/entries", obj({"function_id": FN_SHAPE})),
                      (P6 + "/decompositions", obj({"function_id": FN_SHAPE}))], ident_map)
reg("FF.R002", joined(forms_fn(obj({"id": FORM_SHAPE})),
                      elem_fn("M", [(P3 + "/cells", obj({"form_id": FORM_SHAPE})), (SCORED, obj({"form_id": FORM_SHAPE})),
                                    (P6 + "/decompositions", obj({"alternatives": lst(obj({"form_id": FORM_SHAPE}))}))], ident_map)))
forms_rule("FF.R003", obj({}, {"redundancy_source_fm": ("re", FMEA_ID.pattern)}))


def citations(cell):
    q = cell.get("concept_quality") if isinstance(cell, dict) else None
    d = q.get("math_derivation_v2") if isinstance(q, dict) else None
    cs = d.get("citations") if isinstance(d, dict) else None
    return cs if isinstance(cs, list) else []


def source_keys(node):
    """Every value of a key named source in a nested value."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "source":
                yield v
            yield from source_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from source_keys(v)


elem("FF.R005", "M", [(SCORED, derivation(obj({"citations": lst(obj({"source": shape_enum(*CITATION_SOURCES)}))})))], ident_map)


@custom("FF.R006")
def r006(c):
    out = []
    for i, cell in enumerate(lists(c.M, SCORED)):
        if any(s not in CITATION_SOURCES for s in source_keys(cell.get("concept_quality"))):
            out.append((owner_id(c.M, f"{SCORED}/{i}"), "a source tag on the Q path is not one of the allowed sources"))
    return out


elem("FF.R007", "M", [(SCORED, derivation(obj({"citations": lst(obj({"locator": "str"}))})))], ident_map)
elem("FF.R008", "M", [(SCORED, derivation(obj({"citations": lst(obj({"formula_ref": "str"}))})))], ident_map)
elem("FF.R009", "M", [(SCORED, quality(obj({"specificity": ("range", 0, 1)})))], ident_map)
elem("FF.R010", "M", [(SCORED, quality(obj({"coupling": ("range", 0, 1)})))], ident_map)
elem("FF.R011", "M", [(SCORED, quality(obj({"Q": ("range", 0, 1)})))], ident_map)


@custom("FF.R012")
def r012(c):
    out = []
    for i, cell in enumerate(lists(c.M, SCORED)):
        q = cell.get("concept_quality")
        if not (isinstance(q, dict) and all(is_num(q.get(k)) for k in ("specificity", "coupling", "Q"))):
            out.append((owner_id(c.M, f"{SCORED}/{i}"), "specificity, coupling or Q is not a number"))
        elif abs(q["Q"] - q["specificity"] * (1 - q["coupling"])) > EPS:
            out.append((owner_id(c.M, f"{SCORED}/{i}"), f"Q {q['Q']} is not specificity times one minus coupling"))
    return out


elem("FF.R013", "M", [(SCORED, derivation(obj({"formula": ("lit", "Q = specificity * (1 - coupling)")})))], ident_map)
elem("FF.R014", "M", [(SCORED, derivation(obj({"citations": lst("any", 2)})))], ident_map)


def has_citation(source):
    def fn(c):
        out = []
        for i, cell in enumerate(lists(c.M, SCORED)):
            if not any(isinstance(x, dict) and x.get("source") == source for x in citations(cell)):
                out.append((owner_id(c.M, f"{SCORED}/{i}"), f"no {source} citation"))
        return out
    return fn


reg("FF.R015", has_citation("Stevens1974"))
reg("FF.R016", has_citation("Bass2021"))
elem("FF.R017", "M", [(SCORED, derivation(obj({"engine": ("lit", "NFREngineInterpreter")})))], ident_map)
elem("FF.R018", "M", [("/decision_audit", obj({"decision_id": "str", "subject": "str", "rationale": "str"}))], ident_map, optional=True)
elem("FF.R019", "M", [("/decision_audit", obj({"phase": ("irange", 1, 7)}))], ident_map, optional=True)


@custom("FF.R020")
def r020(c):
    out = []
    for i, row in enumerate(lists(c.M, "/decision_audit")):
        ids = row.get("kb_chunk_ids", [])
        if not (isinstance(ids, list) and all(isinstance(x, str) for x in ids)):
            out.append((owner_id(c.M, f"/decision_audit/{i}"), "kb_chunk_ids is not a list of strings"))
        elif row.get("phase") == 4 and not ids:
            out.append((owner_id(c.M, f"/decision_audit/{i}"), "a phase 4 math row lists no source chunk id"))
    return out


def derivations(c):
    """(label, derivation) for each matrix derivation in the function taxonomy and the concept. Blocked when neither exists."""
    out = []
    t2, t3 = c.tagged("T2"), c.tagged("T3")
    if t2 is None and t3 is None:
        raise Blocked(f"the copy holds no document tagged {TAGS['T2']} or {TAGS['T3']}")
    if isinstance(t2, dict) and "po_array_derivation" in t2:
        out.append(("po_array_derivation", t2["po_array_derivation"]))
    if isinstance(t3, dict):
        for i, e in enumerate(t3.get("full_dsm_block_derivations") if isinstance(t3.get("full_dsm_block_derivations"), list) else []):
            out.append((f"full_dsm_block_derivations/{i}", e.get("derivation") if isinstance(e, dict) else None))
    return out


def matrix_rule(check):
    def fn(c):
        return [(label, clip(why)) for label, d in derivations(c) for why in [check(d)] if why]
    return fn


def r021_check(d):
    why = sp(d, MATRIX_DERIVATION)
    if not why and len(d["result_shape"]) != 2:
        why = ["result_shape is not a pair"]
    return "; ".join(why)


def shape_rows(d):
    if not isinstance(d, dict) or not isinstance(d.get("result_matrix"), list) or not isinstance(d.get("result_shape"), list) \
            or len(d["result_shape"]) != 2:
        return "the derivation holds no result_matrix and result_shape"
    return ""


def r022_check(d):
    return shape_rows(d) or ("" if d["result_shape"][0] == len(d["result_matrix"]) else
                             f"shape rows {d['result_shape'][0]} differ from {len(d['result_matrix'])} matrix rows")


def r023_check(d):
    if shape_rows(d):
        return shape_rows(d)
    first = len(d["result_matrix"][0]) if d["result_matrix"] and isinstance(d["result_matrix"][0], list) else 0
    return "" if d["result_shape"][1] == first else f"shape columns {d['result_shape'][1]} differ from {first} matrix columns"


reg("FF.R021", matrix_rule(r021_check))
reg("FF.R022", matrix_rule(r022_check))
reg("FF.R023", matrix_rule(r023_check))

# ---------------------------------------------------------------- the map: phases 1 to 7, FF.R024 to FF.R062


def phase_rule(rid, base, number, coll):
    def fn(c):
        b = at(c.M, base)
        if not isinstance(b, dict):
            return [(base, "is missing or not an object")]
        out = []
        if b.get("phase") != number or not is_int(b.get("phase")):
            out.append((base + "/phase", f"is {b.get('phase')!r}, not {number}"))
        if not (isinstance(b.get(coll), list) and b[coll]):
            out.append((f"{base}/{coll}", "is not a list with at least one item"))
        return out
    reg(rid, fn)


phase_rule("FF.R024", P1, 1, "forms")
forms_rule("FF.R025", obj({"name": "str"}, {"notes": "str"}))
forms_rule("FF.R026", obj({"kind": shape_enum(*FORM_KINDS)}))
forms_rule("FF.R027", obj({"description": "str"}))
forms_rule("FF.R028", obj({"realizes_functions": lst("str", 1)}))


@custom("FF.R029")
def r029(c):
    rows = lists(c.upstream("fmea", FMEA_FILE), "/rows")
    linked = {f.get("redundancy_source_fm") for f in lists(c.M, P1 + "/forms")}
    out = []
    for r in rows:
        m = r.get("candidate_mitigation")
        if isinstance(m, str) and re.search(r"multi-provider|fallback|redundant", m, re.I) and r.get("id") not in linked:
            out.append((str(r.get("id")), "its mitigation asks for redundancy and no form names it in redundancy_source_fm"))
    return out


phase_rule("FF.R030", P2, 2, "functions")


def ffbd_functions(c):
    return {f.get("id"): f for f in lists(c.upstream("ffbd", FFBD_FILE), "/functions") if isinstance(f.get("id"), str)}


@custom("FF.R031")
def r031(c):
    known = ffbd_functions(c)
    return [(str(f.get("id")), "not in the ffbd functions") for f in lists(c.M, P2 + "/functions") if f.get("id") not in known]


@custom("FF.R032")
def r032(c):
    have = {f.get("id") for f in lists(c.M, P2 + "/functions")}
    return [(fid, "an ffbd function missing from the inventory") for fid in ffbd_functions(c) if fid not in have]


elem("FF.R033", "M", [(P2 + "/functions", obj({"name": "str"}))], ident_map)


@custom("FF.R034")
def r034(c):
    known = ffbd_functions(c)
    out = []
    for i, f in enumerate(lists(c.M, P2 + "/functions")):
        u = f.get("uncertainty")
        if u not in UNCERTAINTY:
            out.append((str(f.get("id")), f"uncertainty {clip(u, 30)!r} is not green, yellow or red"))
        elif f.get("id") in known and known[f["id"]].get("uncertainty") != u:
            out.append((str(f.get("id")), f"uncertainty {u} differs from the ffbd value {known[f['id']].get('uncertainty')}"))
    return out


elem("FF.R035", "M", [(P2 + "/functions", obj({}, {"source_uc": "str"}))], ident_map)
phase_rule("FF.R036", P3, 3, "cells")
elem("FF.R037", "M", [(P3 + "/cells", obj({"relation": shape_enum(*RELATIONS)}))], ident_map)


@custom("FF.R038")
def r038(c):
    cells = lists(c.M, P3 + "/cells")
    fns = SC.uniq([f.get("id") for f in lists(c.M, P2 + "/functions")] + [x.get("function_id") for x in cells])
    out = []
    for fid in fns:
        n = sum(1 for x in cells if x.get("function_id") == fid and x.get("relation") == "primary")
        if n != 1:
            out.append((str(fid), f"{n} primary cells, exactly one needed"))
    return out


phase_rule("FF.R039", P4, 4, "scored_cells")
elem("FF.R040", "M", [(SCORED, obj({"function_id": "str", "form_id": "str", "concept_quality": obj({"specificity": "num", "coupling": "num", "Q": "num"})}))],
     ident_map)
phase_rule("FF.R041", P5, 5, "entries")
elem("FF.R042", "M", [(P5 + "/entries", obj({"function_id": "str", "operand": "str", "process": "str"}))], ident_map)
elem("FF.R043", "M", [(P5 + "/entries", obj({}, {"kb_ref": "str"}))], ident_map)
phase_rule("FF.R044", P6, 6, "decompositions")
elem("FF.R045", "M", [(P6 + "/decompositions", obj({"alternatives": lst("any", 2)}))], ident_map)
elem("FF.R046", "M", [(P6 + "/decompositions", obj({"alternatives": lst(obj({"dominance_rationale": ("minlen", 10)}))}))], ident_map)
value("FF.R047", "M", "", obj({"_schema": ("lit", MAP_TAG), "_output_path": "str"}), "(root)")
value("FF.R048", "M", "/_upstream_refs", obj({"ffbd": "str", "fmea_early": "str", "nfrs": "str"}, {"constants": "str"}))
value("FF.R049", "M", "", obj({"produced_at": "str", "produced_by": "str", "system_name": "str"}), "(root)")
value("FF.R050", "M", "", obj({p[1:]: obj({}) for p in (P1, P2, P3, P4, P5, P6)} | {"decision_audit": lst("any")}), "(root)")


def form_ids(c):
    return {f.get("id") for f in lists(c.M, P1 + "/forms")}


def function_ids(c):
    return {f.get("id") for f in lists(c.M, P2 + "/functions")}


@custom("FF.R051")
def r051(c):
    realized = {x for f in lists(c.M, P1 + "/forms") if isinstance(f.get("realizes_functions"), list) for x in f["realizes_functions"]}
    return [(str(f), "no form realizes it") for f in sorted(function_ids(c), key=str) if f not in realized]


@custom("FF.R052")
def r052(c):
    used = {x.get("function_id") for x in lists(c.M, P3 + "/cells")}
    return [(str(f), "appears in no mapping cell") for f in sorted(function_ids(c), key=str) if f not in used]


@custom("FF.R053")
def r053(c):
    used = {x.get("form_id") for x in lists(c.M, P3 + "/cells")}
    return [(str(f), "appears in no mapping cell") for f in sorted(form_ids(c), key=str) if f not in used]


@custom("FF.R054")
def r054(c):
    fns = function_ids(c)
    return [(f"{f.get('id')} realizes {x}", "not in the function inventory") for _, f in all_forms(c)
            if isinstance(f.get("realizes_functions"), list) for x in f["realizes_functions"] if x not in fns]


@custom("FF.R055")
def r055(c):
    fns = function_ids(c)
    return [(owner_id(c.M, f"{P3}/cells/{i}"), f"function {x.get('function_id')} is not in the inventory")
            for i, x in enumerate(lists(c.M, P3 + "/cells")) if x.get("function_id") not in fns]


@custom("FF.R056")
def r056(c):
    forms = form_ids(c)
    return [(owner_id(c.M, f"{P3}/cells/{i}"), f"form {x.get('form_id')} is not in the form inventory")
            for i, x in enumerate(lists(c.M, P3 + "/cells")) if x.get("form_id") not in forms]


def pair_counts(c, coll):
    return collections.Counter((x.get("function_id"), x.get("form_id")) for x in lists(c.M, coll))


@custom("FF.R057")
def r057(c):
    p4 = pair_counts(c, SCORED)
    return [(f"MAP.{k[0]}.{k[1]}", f"{p4.get(k, 0)} scored cells, exactly one needed") for k in pair_counts(c, P3 + "/cells") if p4.get(k, 0) != 1]


@custom("FF.R058")
def r058(c):
    p3 = pair_counts(c, P3 + "/cells")
    return [(f"SCORE.{k[0]}.{k[1]}", "no phase 3 cell") for k in pair_counts(c, SCORED) if k not in p3]


@custom("FF.R059")
def r059(c):
    fns = function_ids(c)
    return [(owner_id(c.M, f"{P5}/entries/{i}"), f"function {x.get('function_id')} is not in the inventory")
            for i, x in enumerate(lists(c.M, P5 + "/entries")) if x.get("function_id") not in fns]


@custom("FF.R060")
def r060(c):
    fns = function_ids(c)
    return [(owner_id(c.M, f"{P6}/decompositions/{i}"), f"function {x.get('function_id')} is not in the inventory")
            for i, x in enumerate(lists(c.M, P6 + "/decompositions")) if x.get("function_id") not in fns]


@custom("FF.R061")
def r061(c):
    forms = form_ids(c)
    return [(owner_id(c.M, f"{P6}/decompositions/{i}"), f"alternative form {a.get('form_id')} is not in the form inventory")
            for i, x in enumerate(lists(c.M, P6 + "/decompositions")) if isinstance(x.get("alternatives"), list)
            for a in x["alternatives"] if isinstance(a, dict) and a.get("form_id") not in forms]


@custom("FF.R062")
def r062(c):
    forms = lists(c.M, P1 + "/forms")
    cover = collections.Counter(x for f in forms if isinstance(f.get("realizes_functions"), list) for x in f["realizes_functions"])
    return [(str(f.get("id")), f"{f['redundancy_source_fm']} makes it redundant and no sibling form covers its functions")
            for f in forms if f.get("redundancy_source_fm") and not any(cover[x] >= 2 for x in f.get("realizes_functions", []))]


# ---------------------------------------------------------------- the five phase documents, FF.R064 to FF.R149, and the method rows on them

def tag_rule(rid, key, glossary=True):
    """The document is tagged, carries the phase envelope and, where the row says so, glossary_refs. Absent is a failure."""
    def fn(c):
        d = c.tagged(key)
        if d is None:
            return [(TAGS[key], "no document in the copy carries this _schema")]
        req = {"_schema": ("lit", TAGS[key]), **ENVELOPE}
        if glossary:
            req["glossary_refs"] = GLOSSARY
        why = sp(d, obj(req))
        return [(TAGS[key], clip("; ".join(why)))] if why else []
    reg(rid, fn)


def count_rule(rid, home, ptr, test, message):
    def fn(c):
        v = at(c.home(home), ptr)
        return [] if isinstance(v, list) and test(v) else [(ptr, message)]
    reg(rid, fn)


def level_of(e):
    return e.get("decomposition_level") if isinstance(e, dict) else None


def entities(c):
    return lists(c.home("T1"), "/form_entities")


T1E = "/form_entities"
tag_rule("FF.R064", "T1", glossary=False)


@custom("FF.R065")
def r065(c):
    es = entities(c)
    levels = [level_of(e) for e in es]
    if len(es) >= 2 and 0 in levels and 1 in levels:
        return []
    return [(T1E, f"{len(es)} entities, Level-0 count {levels.count(0)}, Level-1 count {levels.count(1)}")]


@custom("FF.R066")
def r066(c):
    ids = [e.get("object_id") for e in entities(c)]
    dup = {i for i, n in collections.Counter(ids).items() if n > 1}
    return [(str(e.get("object_id", f"{T1E}/{i}")), "object_id is not a unique string") for i, e in enumerate(entities(c))
            if not (isinstance(e.get("object_id"), str) and e["object_id"]) or e["object_id"] in dup]


ENT_ID = ident_key("object_id")
elem("FF.R067", "T1", [(T1E, obj({"name": ("re", "^[A-Z]")}))], ENT_ID)
elem("FF.R068", "T1", [(T1E, obj({"decomposition_level": ("irange", 0, 4)}))], ENT_ID)


@custom("FF.R069")
def r069(c):
    es = entities(c)
    ids = {e.get("object_id") for e in es}
    out = []
    for i, e in enumerate(es):
        p = e.get("parent_entity_id", MISSING)
        if (level_of(e) == 0) != (p is None) or (p is not None and (not isinstance(p, str) or p not in ids)):
            out.append((str(e.get("object_id", f"{T1E}/{i}")), f"parent_entity_id is {clip(p, 40)!r} at level {level_of(e)}"))
    return out


elem("FF.R070", "T1", [(T1E, obj({}, {"attributes": ("map", obj({}, {"states": lst("str")}))}))], ENT_ID)
elem("FF.R071", "T1", [(T1E, obj({}, {"attributes": ("map", obj({}, {"category": shape_enum("physical", "electrical", "logical")}))}))], ENT_ID)
elem("FF.R072", "T1", [(T1E, obj({"is_physical": "bool"}))], ENT_ID)
elem("FF.R073", "T1", [(T1E, obj({"decomposability": shape_enum("discrete", "modular", "integral")}))], ENT_ID)
elem("FF.R074", "T1", [(T1E, obj({}, {"formal_relationships": lst(obj({"target_entity_id": "str", "kind": "str", "label": "str", "is_physical": "bool"},
                                                                       {"glossary_ref": SOURCE_REF}))}))], ENT_ID)
elem("FF.R075", "T1", [(T1E, obj({}, {"formal_relationships": lst(obj({"kind": shape_enum(*FREL_KINDS)}))}))], ENT_ID)


@custom("FF.R076")
def r076(c):
    return [] if any(e.get("is_physical") is True for e in entities(c)) else [(T1E, "no entity is physical")]


@custom("FF.R077")
def r077(c):
    n = sum(1 for e in entities(c) if level_of(e) == 0)
    return [] if n == 1 else [(T1E, f"{n} Level-0 entities, exactly one needed")]


@custom("FF.R078")
def r078(c):
    ids = {e.get("object_id") for e in entities(c)}
    return [(f"{e.get('object_id')} to {r.get('target_entity_id')}", "the target is not an entity") for e in entities(c)
            for r in (e.get("formal_relationships") if isinstance(e.get("formal_relationships"), list) else []) if isinstance(r, dict)
            and r.get("target_entity_id") not in ids]


@custom("FF.R079")
def r079(c):
    return [(str(e.get("object_id")), "an integral entity with no formal relationship") for e in entities(c)
            if e.get("decomposability") == "integral" and not e.get("formal_relationships")]


elem("FF.R080", "T1", [("/interfaces", obj({"interface_id": "str", "boundary_side_entity_id": "str", "external_entity_id": "str",
                                             "formal_relationship_ref": "str", "description": "str"}))], ident_key("interface_id"), optional=True)
elem("FF.R081", "T1", [("/accompanying_systems", obj({"entity_id": "str", "name": "str", "role": "str"}))], ident_key("entity_id"), optional=True)
elem("FF.R082", "T1", [("/use_context_entities", obj({"entity_id": "str", "name": "str", "establishes": "str"}))], ident_key("entity_id"), optional=True)
elem("FF.R083", "T1", [("/use_context_entities", obj({"establishes": shape_enum("place", "informs_function", "influences_design")}))],
     ident_key("entity_id"), optional=True)
value("FF.R084", "T1", "/glossary_refs", GLOSSARY)

# Function taxonomy
tag_rule("FF.R085", "T2")
PRIMARY = obj({k: "str" for k in ("operand", "value_related_attribute", "value_related_state", "process", "instrument_form_ref",
                                  "boundary_interface_ref", "replacement_test_answer")})
value("FF.R086", "T2", "/primary_external_function", PRIMARY)


@custom("FF.R087")
def r087(c):
    v = at(c.home("T2"), "/secondary_external_functions")
    if v is MISSING:
        return []
    why = sp(v, lst(PRIMARY))
    return [("/secondary_external_functions", clip("; ".join(why)))] if why else []


T2I = "/internal_functions"
elem("FF.R088", "T2", [(T2I, obj({"function_id": "str", "process": "str", "operand": "str", "instrument_form_ref": "str"}))],
     ident_key("function_id"), minimum=1)
elem("FF.R089", "T2", [(T2I, obj({}, {"blueprint_ref": shape_enum(*BLUEPRINTS)}))], ident_key("function_id"))
elem("FF.R090", "T2", [("/functional_interactions", obj({k: "str" for k in ("interaction_id", "from_process_id", "to_process_id", "shared_operand",
                                                                           "relationship")}))], ident_key("interaction_id"), optional=True)
elem("FF.R091", "T2", [("/functional_interactions", obj({"relationship": shape_enum(*INTERACTION_KINDS)}))], ident_key("interaction_id"), optional=True)
elem("FF.R092", "T2", [("/functional_interactions", obj({}, {"interaction_kind": shape_enum("data", "control")}))], ident_key("interaction_id"), optional=True)
elem("FF.R093", "T2", [("/po_array", obj({"cells": ("map", shape_enum(*PO_CELLS))}))], ident_key("process_id"), optional=True)


@custom("FF.R094")
def r094(c):
    d = c.home("T2")
    rows = lists(d, "/po_array")
    ids = [r.get("process_id") for r in rows]
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r.get("process_id"), str) or not isinstance(r.get("cells"), dict) or ids.count(r.get("process_id")) > 1:
            out.append((str(r.get("process_id", f"/po_array/{i}")), "a row needs one process_id and a cells map"))
    out += [(str(f.get("function_id")), "no PO array row") for f in lists(d, T2I) if f.get("function_id") not in ids]
    pd = d.get("po_array_derivation")
    if not (isinstance(pd, dict) and pd.get("result_kind") == "matrix"):
        out.append(("/po_array_derivation", "is missing or not a matrix derivation"))
    return out


elem("FF.R095", "T2", [("/value_pathway", obj({"step_index": ("irange", 0, 10 ** 9), "process_id": "str", "operand_id": "str",
                                               "relationship": shape_enum(*INTERACTION_KINDS)}))], lambda c, d, p, e: p, minimum=1)


@custom("FF.R096")
def r096(c):
    d = c.home("T2")
    op = (d.get("primary_external_function") or {}).get("operand") if isinstance(d.get("primary_external_function"), dict) else None
    return [] if any(s.get("operand_id") == op for s in lists(d, "/value_pathway")) else [("/value_pathway", "no step reaches the primary operand")]


@custom("FF.R097")
def r097(c):
    rows = lists(c.home("T2"), "/po_array")
    out = []
    for row in rows:
        cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
        for operand, cell in cells.items():
            if cell == "c'" and not any(o.get("process_id") != row.get("process_id") and isinstance(o.get("cells"), dict)
                                         and o["cells"].get(operand) in ("a", "d", "I") for o in rows):
                out.append((f"{row.get('process_id')} {operand}", "a created operand has no downstream affect, destroy or instrument"))
    return out


# Form-function concept
tag_rule("FF.R098", "T3")
T3M = "/form_function_maps"
elem("FF.R099", "T3", [(T3M, obj({"map_id": "str", "process_id": "str", "operand_id": "str", "pattern_statement": "str",
                                  "instrument_form_ids": lst("str")}))], ident_key("map_id"), minimum=1)
elem("FF.R100", "T3", [(T3M, obj({"mapping_cardinality": shape_enum(*CARDINALITIES)}))], ident_key("map_id"))
elem("FF.R101", "T3", [(T3M, obj({}, {"structure_exception": shape_enum(*STRUCTURE_EXCEPTIONS)}))], ident_key("map_id"))
value("FF.R102", "T3", "/architecture_layers", obj({"value_operands": lst("str"), "value_processes": lst("str"), "value_instruments": lst("str"),
                                                      "supporting_processes": lst(lst("str")), "supporting_instruments": lst(lst("str"))}))
elem("FF.R103", "T3", [("/non_idealities", obj({"kind": "str", "description": "str"},
                                               {"added_operand_ids": lst("str"), "added_process_ids": lst("str"), "added_form_ids": lst("str")}))],
     lambda c, d, p, e: p, optional=True)
elem("FF.R104", "T3", [("/non_idealities", obj({"kind": shape_enum(*NON_IDEALITIES)}))], lambda c, d, p, e: p, optional=True)
elem("FF.R105", "T3", [("/interfaces", obj({k: "str" for k in ("interface_id", "passing_operand_id", "passing_process_id", "self_instrument_id",
                                                                "context_instrument_id")}))], ident_key("interface_id"), optional=True)
elem("FF.R106", "T3", [("/interfaces", obj({"interface_kind": shape_enum("androgynous", "compatible")}))], ident_key("interface_id"), optional=True)
value("FF.R107", "T3", "/operational_behavior", obj({"operator": obj({"kind": "str", "role_description": "str"}), "sequence": lst("str"),
                                                       "clock_time_critical": "bool"},
                                                      {"parallel_threads": lst(lst("str")), "timing_constraints": lst("str")}))
value("FF.R108", "T3", "/operational_behavior", obj({"operator": obj({"kind": shape_enum("active", "supervisory", "absent_but_essential")})}))
value("FF.R109", "T3", "/full_dsm", obj({k: ("map", ("map", "str")) for k in BLOCK_KINDS}))
elem("FF.R110", "T3", [("/full_dsm_block_derivations", obj({"block_kind": shape_enum(*BLOCK_KINDS)}))], lambda c, d, p, e: p)


@custom("FF.R111")
def r111(c):
    es = lists(c.home("T3"), "/full_dsm_block_derivations")
    out = [] if len(es) == 9 else [("/full_dsm_block_derivations", f"{len(es)} derivations, exactly 9 needed")]
    out += [(f"/full_dsm_block_derivations/{i}", "the derivation is not a matrix derivation") for i, e in enumerate(es)
            if not (isinstance(e.get("derivation"), dict) and e["derivation"].get("result_kind") == "matrix")]
    return out


@custom("FF.R112")
def r112(c):
    kinds = {e.get("block_kind") for e in lists(c.home("T3"), "/full_dsm_block_derivations")}
    return [] if len(kinds) == 9 else [("/full_dsm_block_derivations", f"{len(kinds)} distinct block kinds, 9 needed")]


@custom("FF.R113")
def r113(c):
    d = at(c.home("T3"), "/dsm_projection_chain_derivation")
    if d is MISSING:
        return [("/dsm_projection_chain_derivation", "is missing")]
    why = sp(d, MATH_DERIVATION)
    if d.get("result_kind") == "matrix" if isinstance(d, dict) else False:
        why.append("the chain derivation is a matrix derivation, it should be scalar")
    text = " ".join([str(d.get("formula", ""))] + [f"{k} {v}" for k, v in (d.get("inputs") or {}).items()]) if isinstance(d, dict) else ""
    miss = [k for k in BLOCK_KINDS if not re.search(rf"\b{k}\b", text)]
    if miss:
        why.append("it does not refer to the block kinds " + ", ".join(miss))
    return [("/dsm_projection_chain_derivation", clip("; ".join(why)))] if why else []


@custom("FF.R114")
def r114(c):
    out = []
    for i, e in enumerate(lists(c.home("T3"), "/operand_interactions")):
        subs, ints = OPERAND_INTERACTIONS.get(e.get("category"), (None, None))
        if subs is None or e.get("sub_category") not in subs or e.get("interaction") not in ints:
            out.append((f"/operand_interactions/{i}", f"{e.get('category')}/{e.get('sub_category')}/{e.get('interaction')} is not an allowed operand interaction"))
    return out


value("FF.R115", "T3", "/form_count_ratio", ("range", 0, math.inf))


@custom("FF.R116")
def r116(c):
    v = at(c.home("T3"), "/form_count_ratio")
    return [] if is_num(v) and v <= 3.0 else [("/form_count_ratio", f"{v!r} is not a number of 3.0 or less")]


def complete(d):
    return d.get("_phase_status") == "complete"


@custom("FF.R117")
def r117(c):
    d = c.home("T3")
    if not complete(d):
        return []
    return [(str(m.get("map_id")), "a process has no instrument in a complete phase") for m in lists(d, T3M)
            if m.get("mapping_cardinality") == "no_instrument"]


@custom("FF.R118")
def r118(c):
    a = at(c.home("T3"), "/architecture_layers")
    if not isinstance(a, dict) or not isinstance(a.get("supporting_processes"), list) or not isinstance(a.get("supporting_instruments"), list):
        return [("/architecture_layers", "holds no supporting layers")]
    n, m = len(a["supporting_processes"]), len(a["supporting_instruments"])
    return [] if n == m else [("/architecture_layers", f"{n} supporting process layers and {m} supporting instrument layers")]


def modularity(dsm):
    """Newman modularity of the nine block DSM, as the c1v concept phase computes it. None when the DSM holds no edge."""
    axes = {"pp": "pp", "po": "po", "pf": "pf", "op": "op", "oo": "oo", "of": "of", "fp": "fp", "fo": "fo", "ff": "ff"}
    part, edges = {}, set()
    for kind, ax in axes.items():
        for row, cols in (dsm.get(kind) or {}).items():
            part[f"{ax[0]}:{row}"] = ax[0]
            for col, cell in (cols or {}).items():
                if cell and cell != "0":
                    u, v = f"{ax[0]}:{row}", f"{ax[1]}:{col}"
                    part[u], part[v] = ax[0], ax[1]
                    edges.add((u, v) if u < v else (v, u))
    if not edges:
        return None
    deg, adj = collections.Counter(), collections.defaultdict(collections.Counter)
    for u, v in edges:
        deg[u] += 1
        deg[v] += 1
        adj[u][v] += 1
        adj[v][u] += 1
    two_m, q = 2 * len(edges), 0.0
    for i in part:
        for j in part:
            if part[i] == part[j]:
                q += adj[i][j] - deg[i] * deg[j] / two_m
    return q / two_m


@custom("FF.R119")
def r119(c):
    d = c.home("T3")
    if not complete(d) or not isinstance(d.get("full_dsm"), dict):
        return []
    try:
        q = modularity(d["full_dsm"])
    except (AttributeError, TypeError):
        return [("/full_dsm", "the blocks cannot be read")]
    return [] if q is None or q >= 0.2 else [("/full_dsm", f"modularity Q {q:.3f} is under 0.20")]


# Solution-neutral concept
tag_rule("FF.R120", "T4")
value("FF.R121", "T4", "/solution_neutral_function",
      obj({k: "str" for k in ("beneficiary", "need", "solution_neutral_operand", "benefit_related_attribute", "solution_neutral_process", "intent_statement")},
          {"other_operand_attributes": lst("str"), "process_attributes": lst("str")}))
T4C = "/concepts"
elem("FF.R122", "T4", [(T4C, obj({k: "str" for k in ("concept_id", "specific_operand", "specific_process", "specific_instrument", "operand_specialization_kind",
                                                    "process_specialization_kind", "concept_naming_convention", "concept_name", "source_process_id")}))],
     ident_key("concept_id"), minimum=1)
elem("FF.R123", "T4", [(T4C, obj({"concept_naming_convention": shape_enum(*NAMING)}))], ident_key("concept_id"))
elem("FF.R124", "T4", [(T4C, obj({"operand_specialization_kind": shape_enum(*OPERAND_SPEC)}))], ident_key("concept_id"))
elem("FF.R125", "T4", [(T4C, obj({"process_specialization_kind": shape_enum(*PROCESS_SPEC)}))], ident_key("concept_id"))
value("FF.R126", "T4", "/morphological_matrix", obj({"internal_processes": lst("str", 1), "instruments_per_process": ("map", lst("str"))}))
elem("FF.R127", "T4", [("/morphological_matrix/integrated_concepts", obj({"concept_name": "str", "aggregate_rationale": "str", "selections": ("map", "str")}))],
     lambda c, d, p, e: p, minimum=2)
value("FF.R128", "T4", "/concept_of_operations",
      obj({"sequence": lst("str", 2), "operator_actions": lst(obj({"actor": "str", "action": "str", "step_index": ("irange", 0, 10 ** 9)}))},
          {"coordinated_systems": lst("str")}))
value("FF.R129", "T4", "/concept_of_operations", obj({"good_or_service": shape_enum("good", "service")}))


@custom("FF.R130")
def r130(c):
    d, out = c.home("T4"), []
    for k in ("hierarchy_up", "hierarchy_down"):
        if k in d:
            why = sp(d[k], obj({"level_name": "str", "functional_intent": "str"}))
            if why:
                out.append((f"/{k}", clip("; ".join(why))))
    return out


@custom("FF.R131")
def r131(c):
    d = c.home("T4")
    sn = at(d, "/solution_neutral_function/solution_neutral_process")
    if not isinstance(sn, str):
        return [("/solution_neutral_function/solution_neutral_process", "is missing")]
    return [(str(e.get("concept_id")), "its specific process equals the solution-neutral process") for e in lists(d, T4C)
            if isinstance(e.get("specific_process"), str) and e["specific_process"].lower().strip() == sn.lower().strip()]


@custom("FF.R132")
def r132(c):
    d = c.home("T4")
    seq = at(d, "/concept_of_operations/sequence")
    first = lists(d, T4C)[0:1]
    if not isinstance(seq, list) or not first or not isinstance(first[0].get("concept_name"), str):
        return [("/concept_of_operations/sequence", "cannot be compared with the first concept name")]
    joined = " ".join(str(x) for x in seq).lower().strip()
    return [("/concept_of_operations/sequence", "the sequence only repeats the concept name")] if joined == first[0]["concept_name"].lower().strip() else []


@custom("FF.R133")
def r133(c):
    ops = at(c.home("T4"), "/concept_of_operations")
    if isinstance(ops, dict) and ops.get("good_or_service") == "service" and not ops.get("ownership_inversion_note"):
        return [("/concept_of_operations/ownership_inversion_note", "a service documents no ownership inversion")]
    return []


# Concept expansion
tag_rule("FF.R134", "T5")
T5Q, T5L1, T5L2 = "/synthesis_question_coverage", "/level_1_expansions", "/level_2_expansions"
elem("FF.R135", "T5", [(T5Q, obj({"question_id": "str", "phase_source": "str", "field_reference": "str", "awaiting_input": "bool"}, {"note": "str"}))],
     ident_key("question_id"))
count_rule("FF.R136", "T5", T5Q, lambda v: len(v) >= 20, "holds fewer than 20 rows")
LISTS1 = {k: lst("str") for k in ("level_1_internal_operands", "level_1_form_decomposition", "non_idealities", "supporting_processes", "supporting_form",
                                  "interfaces")}
elem("FF.R137", "T5", [(T5L1, obj({"expansion_id": "str", "source_concept_id": "str", "inherited_intent": "str", "decomposition_level": ("lit", 1),
                                   "level_1_internal_processes": lst("str", 1)}, LISTS1))], ident_key("expansion_id"), minimum=1)
elem("FF.R138", "T5", [(T5L2, obj({"expansion_id": "str", "source_process_id": "str", "inherited_intent": "str", "decomposition_level": ("lit", 2),
                                   "level_2_internal_processes": lst("str", 1)},
                                  {k: lst("str") for k in ("level_2_internal_operands", "level_2_form_decomposition")}))], ident_key("expansion_id"), minimum=1)
elem("FF.R139", "T5", [(T5L1, obj({"decomposition_level": ("irange", 1, 2)})), (T5L2, obj({"decomposition_level": ("irange", 1, 2)}))], ident_key("expansion_id"))
CLUSTER = obj({"cluster_name": "str", "entity_ids": lst("str", 1)})
value("FF.R140", "T5", "/clustering_analysis",
      obj({"basis": "str", "representation": obj({"matrix_source": "str", "cell_suppression_applied": "bool"}), "algorithm": "str", "algorithm_reference": "str",
           "clusters": lst(CLUSTER, 1),
           "time_based_vs_coupling_comparison": obj({"first_attempt_clusters": lst(CLUSTER), "coupling_attempt_clusters": lst(CLUSTER), "chosen": "str",
                                                     "chosen_rationale": "str"})}))
value("FF.R141", "T5", "/clustering_analysis", obj({"basis": shape_enum(*CLUSTER_BASES)}))
value("FF.R142", "T5", "/clustering_analysis", obj({"representation": obj({"matrix_source": shape_enum("po", "pf", "ff")})}))
value("FF.R143", "T5", "/clustering_analysis", obj({"algorithm": shape_enum("thebeau", "other")}))
value("FF.R144", "T5", "/clustering_analysis", obj({"time_based_vs_coupling_comparison": obj({"chosen": shape_enum("time_based", "coupling_based")})}))
value("FF.R145", "T5", "/clustering_analysis", obj({"time_based_vs_coupling_comparison": obj({"chosen_rationale": ("minlen", 1)})}))
value("FF.R146", "T5", "/modularization_review_state", shape_enum(*REVIEW_STATES))


@custom("FF.R147")
def r147(c):
    d = c.home("T5")
    return [("/modularization_review_state", f"{d.get('modularization_review_state')!r} on a complete phase")] \
        if complete(d) and d.get("modularization_review_state") != "approved" else []


@custom("FF.R148")
def r148(c):
    d = c.home("T5")
    if not complete(d):
        return []
    return [(str(r.get("question_id")), "still awaits input on a complete phase") for r in lists(d, T5Q) if r.get("awaiting_input")]


@custom("FF.R149")
def r149(c):
    d, total = c.home("T5"), 0
    for e in lists(d, T5L2):
        for k in ("level_2_internal_processes", "level_2_internal_operands", "level_2_form_decomposition"):
            total += len(e[k]) if isinstance(e.get(k), list) else 0
    return [] if total <= 100 else [(T5L2, f"{total} Level-2 entities, above 100")]


# ---------------------------------------------------------------- method rows on the five phase documents, FF.R180 to FF.R211

@custom("FF.R180")
def r180(c):
    es = entities(c)
    l0 = [e for e in es if level_of(e) == 0]
    l1 = [e for e in es if level_of(e) == 1]
    root = l0[0].get("object_id") if len(l0) == 1 else None
    out = [] if 4 <= len(l1) <= 9 else [(T1E, f"{len(l1)} Level-1 entities, 4 to 9 needed")]
    return out + [(str(e.get("object_id")), "its parent is not the Level-0 entity") for e in l1 if root is None or e.get("parent_entity_id") != root]


def relationships(e):
    rs = e.get("formal_relationships")
    return [r for r in rs if isinstance(r, dict)] if isinstance(rs, list) else []


@custom("FF.R181")
def r181(c):
    es = entities(c)
    l1 = {e.get("object_id") for e in es if level_of(e) == 1}
    has_child = {e.get("parent_entity_id") for e in es if level_of(e) == 2}
    return [(str(e.get("object_id")), "relates to more than one other Level-1 entity and has no Level-2 child") for e in es if level_of(e) == 1
            and len({r.get("target_entity_id") for r in relationships(e) if r.get("target_entity_id") in l1 and r.get("target_entity_id") != e.get("object_id")}) > 1
            and e.get("object_id") not in has_child]


@custom("FF.R183")
def r183(c):
    es = entities(c)
    level = {e.get("object_id"): level_of(e) for e in es}
    return [(str(e.get("object_id")), f"its relationship to {r.get('target_entity_id')} skips a decomposition level") for e in es for r in relationships(e)
            if r.get("target_entity_id") in level and is_int(level[r["target_entity_id"]]) and is_int(level_of(e))
            and abs(level[r["target_entity_id"]] - level_of(e)) > 1]


def interfaces(c):
    return lists(c.home("T1"), "/interfaces")


@custom("FF.R185")
def r185(c):
    d = c.home("T1")
    outside = {a.get("entity_id") for a in lists(d, "/accompanying_systems")} - {e.get("object_id") for e in entities(c)}
    have = {(i.get("boundary_side_entity_id"), i.get("external_entity_id")) for i in interfaces(c)}
    return [(f"{e.get('object_id')} to {r.get('target_entity_id')}", "crosses the boundary and has no interface record") for e in entities(c)
            for r in relationships(e) if r.get("target_entity_id") in outside and (e.get("object_id"), r.get("target_entity_id")) not in have]


@custom("FF.R186")
def r186(c):
    acc = {a.get("entity_id") for a in lists(c.home("T1"), "/accompanying_systems")}
    return [(str(i.get("interface_id")), f"external entity {i.get('external_entity_id')} is not an accompanying system") for i in interfaces(c)
            if i.get("external_entity_id") not in acc]


@custom("FF.R188")
def r188(c):
    es = entities(c)
    level = {e.get("object_id"): level_of(e) for e in es}
    out = []
    for e in es:
        rels = relationships(e)
        same = sum(1 for r in rels if level.get(r.get("target_entity_id")) == level_of(e))
        kids = {k.get("object_id") for k in es if k.get("parent_entity_id") == e.get("object_id")}
        inner = sum(len([r for r in relationships(k) if r.get("target_entity_id") in kids]) for k in es if k.get("object_id") in kids)
        want = "discrete" if same <= 1 else "modular" if inner >= 3 and same <= 2 else "integral"
        if e.get("decomposability") != want:
            out.append((str(e.get("object_id")), f"{e.get('decomposability')!r}, the rule gives {want} for {same} same-level relationships and {inner} inner ones"))
    return out


@custom("FF.R190")
def r190(c):
    n = len(lists(c.home("T2"), T2I))
    return [] if 4 <= n <= 9 else [(T2I, f"{n} internal functions, 4 to 9 needed")]


@custom("FF.R192")
def r192(c):
    t1, t2 = c.home("T1"), c.home("T2")
    ids = {e.get("object_id") for e in entities(c) if level_of(e) in (0, 1)}
    p = t2.get("primary_external_function") if isinstance(t2.get("primary_external_function"), dict) else {}
    out = []
    if p.get("instrument_form_ref") not in ids:
        out.append(("primary_external_function/instrument_form_ref", "is not a Level-0 or Level-1 form entity"))
    if p.get("boundary_interface_ref") not in {i.get("interface_id") for i in lists(t1, "/interfaces")}:
        out.append(("primary_external_function/boundary_interface_ref", "is not an interface of the form taxonomy"))
    return out


elem("FF.R194", "T2", [("/functional_interactions", obj({"interaction_kind": shape_enum("data", "control")}))], ident_key("interaction_id"), optional=True)


@custom("FF.R197")
def r197(c):
    maps = {m.get("process_id"): m for m in lists(c.home("T3"), T3M)}
    out = []
    for f in lists(c.home("T2"), T2I):
        m = maps.get(f.get("function_id"))
        if m is None:
            out.append((str(f.get("function_id")), "no form-function map entry"))
        elif not (isinstance(m.get("operand_id"), str) and m["operand_id"] and m.get("mapping_cardinality") in CARDINALITIES):
            out.append((str(f.get("function_id")), "its map entry has no operand or no mapping cardinality"))
    return out


@custom("FF.R198")
def r198(c):
    t1, t2, t3 = c.home("T1"), c.home("T2"), c.home("T3")
    forms = {m.get("process_id"): set(m.get("instrument_form_ids") or []) for m in lists(t3, T3M) if isinstance(m.get("instrument_form_ids"), list)}
    exc = {m.get("process_id") for m in lists(t3, T3M) if m.get("structure_exception") not in (None, "none")}
    links = {(e.get("object_id"), r.get("target_entity_id")) for e in lists(t1, T1E) for r in relationships(e) if r.get("kind") == "connection"}
    links |= {(b, a) for a, b in links}
    out = []
    for it in lists(t2, "/functional_interactions"):
        a, b = it.get("from_process_id"), it.get("to_process_id")
        joined = any((x, y) in links for x in forms.get(a, ()) for y in forms.get(b, ()))
        if not joined and a not in exc and b not in exc:
            out.append((str(it.get("interaction_id")), "no connection between the instrument forms and no named exception"))
    return out


SPEC_FIELDS = ("passing_operand_id", "passing_process_id", "self_instrument_id", "context_instrument_id")


@custom("FF.R199")
def r199(c):
    specs = {s.get("interface_id"): s for s in lists(c.home("T3"), "/interfaces")}
    out = []
    for i in interfaces(c):
        s = specs.get(i.get("interface_id"))
        if s is None or not all(isinstance(s.get(k), str) and s[k] for k in SPEC_FIELDS) or s.get("interface_kind") not in ("androgynous", "compatible"):
            out.append((str(i.get("interface_id")), "no complete interface spec"))
    return out


@custom("FF.R200")
def r200(c):
    b = at(c.home("T3"), "/operational_behavior")
    if isinstance(b, dict) and b.get("timing_constraints") and b.get("clock_time_critical") is not True:
        return [("/operational_behavior/timing_constraints", "filled while clock_time_critical is not true")]
    return []


DSM_FORMULA = "derived from Phase-2 po_array + Phase-1 formal_relationships + sub-phase A mapping"


@custom("FF.R201")
def r201(c):
    out = []
    for i, e in enumerate(lists(c.home("T3"), "/full_dsm_block_derivations")):
        d = e.get("derivation") if isinstance(e.get("derivation"), dict) else {}
        why = []
        if d.get("formula") != DSM_FORMULA:
            why.append("formula is not the fixed text")
        if d.get("kb_source") != "inline":
            why.append("kb_source is not inline")
        if not (isinstance(d.get("kb_section"), str) and d["kb_section"]):
            why.append("kb_section is not a non-empty string")
        if d.get("validation_needed") is not True:
            why.append("validation_needed is not true")
        if why:
            out.append((f"/full_dsm_block_derivations/{i}", "; ".join(why)))
    return out


@custom("FF.R204")
def r204(c):
    have = {e.get("source_process_id") for e in lists(c.home("T4"), T4C)}
    return [(str(f.get("function_id")), "no concept record") for f in lists(c.home("T2"), T2I) if f.get("function_id") not in have]


@custom("FF.R208")
def r208(c):
    l2 = {e.get("source_process_id") for e in lists(c.home("T5"), T5L2)}
    return [(p, "a Level-1 process with no Level-2 expansion") for e in lists(c.home("T5"), T5L1)
            for p in (e.get("level_1_internal_processes") if isinstance(e.get("level_1_internal_processes"), list) else []) if p not in l2]


@custom("FF.R209")
def r209(c):
    t1, t3, t4, t5 = c.home("T1"), c.home("T3"), c.home("T4"), c.home("T5")
    concepts = {e.get("concept_id") for e in lists(t4, T4C)}
    l1proc = {p for e in lists(t5, T5L1) for p in (e.get("level_1_internal_processes") or []) if isinstance(p, str)}
    entities_ = {e.get("object_id") for e in entities(c)}
    specs = {s.get("interface_id") for s in lists(t3, "/interfaces")}
    out = []
    for e in lists(t5, T5L1):
        eid = str(e.get("expansion_id"))
        if e.get("source_concept_id") not in concepts:
            out.append((eid, "source_concept_id is not a concept of the solution-neutral document"))
        out += [(eid, f"form {x} is not a form entity") for x in e.get("level_1_form_decomposition") or [] if x not in entities_]
        out += [(eid, f"interface {x} has no interface spec") for x in e.get("interfaces") or [] if x not in specs]
    out += [(str(e.get("expansion_id")), "source_process_id is not a Level-1 process") for e in lists(t5, T5L2) if e.get("source_process_id") not in l1proc]
    return out


@custom("FF.R211")
def r211(c):
    v = at(c.home("T5"), "/clustering_analysis/representation/cell_suppression_applied")
    return [] if v is True else [("/clustering_analysis/representation/cell_suppression_applied", f"is {v if v is not MISSING else 'missing'}, not true")]


# ---------------------------------------------------------------- the engine rows, FF.R150 to FF.R179

@functools.lru_cache(maxsize=None)
def engine(name):
    try:
        return json.loads((ENGINE_DIR / name).read_text())
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned engine file {name} cannot be read: {e}")


def static_specs():
    return {d["decision_id"]: d for d in engine("m5-form-function.json")["decisions"]}


def morph_specs():
    return {d["decision_id"]: d for d in engine("m5-form-function-morphological.json")["decisions"]}


def class_specs():
    return engine("templates/m5-form-classes.json")["classes"]


def rule_table(spec):
    out = {}
    for r in spec["function"]["rules"]:
        if "default" in r:
            out[r["default"]["rule_id"]] = r["default"]
        else:
            out[r["rule_id"]] = r
    return out


STATIC_CLASS = {"ff_persistence_layer": "persistence", "ff_compute_runtime": "compute", "ff_llm_provider": "llm"}
CLASS_OF_RULE = {rid: cls for cls, spec in class_specs().items() for rid in rule_table(spec)} if (ENGINE_DIR / "templates" / "m5-form-classes.json").exists() else {}


def eval_decisions(c):
    e = c.home("E")
    ev = e.get("engine_evaluation")
    ds = ev.get("decisions") if isinstance(ev, dict) else None
    return [d for d in ds if isinstance(d, dict)] if isinstance(ds, list) else []


def spec_of(d):
    """(family, class, spec) of a decision of the evaluation, or None when the engine files do not describe it."""
    did = d.get("decision_id")
    if did in static_specs():
        return "static", STATIC_CLASS[did], static_specs()[did]
    if did in morph_specs():
        return "morph", None, morph_specs()[did]
    cls = CLASS_OF_RULE.get(d.get("matched_rule_id"))
    return ("template", cls, class_specs()[cls]) if cls else None


def form_decisions(c, classes=None):
    out = []
    for d in eval_decisions(c):
        s = spec_of(d)
        if s and s[0] != "morph" and (classes is None or s[1] in classes):
            out.append((d, s[2]))
    return out


def dec_id(d):
    return str(d.get("decision_id", d.get("target_field", "(decision)")))


def follows_rule(d, spec):
    """The matched rule exists in the engine tree. A ready decision holds the value of that rule. The evaluator sets value to null on a
    decision that is not ready (the c1v evaluator, needs_user_input), so no value is compared there."""
    t, m = rule_table(spec), d.get("matched_rule_id")
    if m is None:
        return [] if d.get("status") != "ready" else ["no rule fits and the decision is ready"]
    if m not in t:
        return [f"matched rule {m} is not a rule of the decision"]
    out = []
    if d.get("status") == "ready" and d.get("value") != t[m].get("value"):
        out.append(f"value {clip(d.get('value'), 40)!r} differs from the rule value {clip(t[m].get('value'), 40)!r}")
    if not is_num(d.get("base_confidence")) or abs(d["base_confidence"] - t[m]["base_confidence"]) > 1e-9:
        out.append("base_confidence differs from the rule")
    return out


def confidence_problems(d, spec):
    """The modifiers applied are declared by the decision, each with its declared delta, and the final confidence is the clamped sum.
    The c1v interpreter (applyModifiers) applies a cap to the delta of a positive modifier, min(delta, cap)."""
    declared = {m["when"]: m for m in spec.get("confidence_modifiers", [])}
    applied = d.get("modifiers_applied")
    if not isinstance(applied, list) or not is_num(d.get("base_confidence")) or not is_num(d.get("final_confidence")):
        return ["modifiers_applied, base_confidence or final_confidence is missing"]
    out, total = [], 0.0
    for m in applied:
        if not isinstance(m, dict) or m.get("modifier") not in declared:
            out.append(f"modifier {m.get('modifier') if isinstance(m, dict) else m!r} is not declared")
            continue
        want = declared[m["modifier"]]
        delta = min(want["delta"], want["cap"]) if "cap" in want and want["delta"] > 0 else want["delta"]
        if not is_num(m.get("delta")) or abs(m["delta"] - delta) > 1e-9:
            out.append(f"modifier {m['modifier']} delta differs from {delta}")
        total += m.get("delta") if is_num(m.get("delta")) else 0.0
    expect = min(1.0, max(0.0, d["base_confidence"] + total))
    if abs(d["final_confidence"] - expect) > 1e-9:
        out.append(f"final_confidence {d['final_confidence']} is not {round(expect, 6)}")
    default_id = next((r["default"]["rule_id"] for r in spec["function"]["rules"] if "default" in r), None)
    if "rule_default_branch" in declared and d.get("matched_rule_id") == default_id and \
            not any(isinstance(m, dict) and m.get("modifier") == "rule_default_branch" for m in applied):
        out.append("the default branch carries no rule_default_branch modifier")
    return out


def threshold_problem(d, spec, both=False):
    thr = spec.get("auto_fill_threshold", 0.9)
    f = d.get("final_confidence")
    if not is_num(f):
        return ["final_confidence is missing"]
    if d.get("status") == "ready" and f < thr - 1e-9:
        return [f"ready at {f}, under the threshold {thr}"]
    if both and f >= thr - 1e-9 and d.get("status") != "ready":
        return [f"{f} meets the threshold {thr} and the status is {d.get('status')}"]
    return []


def family_rule(classes, check):
    def fn(c):
        return [(dec_id(d), clip("; ".join(w))) for d, spec in form_decisions(c, classes) for w in [check(d, spec)] if w]
    return fn


reg("FF.R150", family_rule({"persistence"}, follows_rule))
reg("FF.R151", family_rule({"compute"}, follows_rule))
reg("FF.R152", family_rule({"llm"}, follows_rule))
reg("FF.R153", family_rule(None, lambda d, s: [] if d.get("missing_inputs") == [] else [f"missing_inputs is {clip(d.get('missing_inputs'), 60)}"]))
reg("FF.R154", family_rule({"persistence"}, confidence_problems))
reg("FF.R155", family_rule({"compute"}, confidence_problems))
reg("FF.R156", family_rule({"llm"}, confidence_problems))


@custom("FF.R157")
def r157(c):
    out = []
    for d in eval_decisions(c):
        s = spec_of(d)
        if s and (w := threshold_problem(d, s[2])):
            out.append((dec_id(d), "; ".join(w)))
    return out


def morph_rule(ids, check):
    def fn(c):
        out = []
        for d in eval_decisions(c):
            if d.get("decision_id") in ids:
                w = check(d, morph_specs()[d["decision_id"]])
                if w:
                    out.append((dec_id(d), clip("; ".join(w))))
        return out
    return fn


def morph_value(d, spec):
    return follows_rule(d, spec) + ([] if d.get("units") in (None, rule_table(spec).get(d.get("matched_rule_id"), {}).get("units")) else ["units differ"])


def morph_confidence(d, spec):
    return confidence_problems(d, spec) + threshold_problem(d, spec, both=True)


reg("FF.R158", morph_rule({"morpho_persistence_count_alternatives"}, morph_value))
reg("FF.R159", morph_rule({"morpho_compute_count_alternatives"}, morph_value))
reg("FF.R160", morph_rule({"morpho_total_combinations"}, lambda d, s: morph_value(d, s) + ([] if d.get("status") != "ready" or d.get("value") in (240, 80, 24) else ["value is not 240, 80 or 24"])))
reg("FF.R161", morph_rule({"morpho_persistence_count_alternatives", "morpho_compute_count_alternatives"}, morph_confidence))
reg("FF.R162", morph_rule({"morpho_total_combinations"}, morph_confidence))

TARGET = re.compile(r"^form_function_map\[(F\.\d+(?:\.\d+)*)\]\.chosen_form$")


def per_function(c):
    """The decisions of the evaluation that are not morphological ones, with the function each names."""
    return [d for d in eval_decisions(c) if d.get("decision_id") not in morph_specs()]


def target_function(d):
    m = TARGET.match(d.get("target_field", "")) if isinstance(d.get("target_field"), str) else None
    return m.group(1) if m else None


@custom("FF.R163")
def r163(c):
    top = {f for f in ffbd_functions(c) if TOP_LEVEL.match(f)}
    got = [target_function(d) for d in per_function(c)]
    out = [(f, "a top-level function with no decision") for f in sorted(top) if f not in got]
    out += [(str(f), "a decision for a function that is not top-level") for f in got if f is not None and not TOP_LEVEL.match(f)]
    return out


@custom("FF.R164")
def r164(c):
    out = []
    for d in per_function(c):
        f = target_function(d)
        if f is None or d.get("decision_id") != "ff_" + f.replace(".", "_"):
            out.append((dec_id(d), f"decision_id {d.get('decision_id')!r} and target_field {d.get('target_field')!r} do not follow ff_F_N and form_function_map[F.N].chosen_form"))
    return out


@custom("FF.R165")
def r165(c):
    return [(dec_id(d), f"matched rule {d.get('matched_rule_id')!r} belongs to none of the five form classes") for d in per_function(c)
            if d.get("matched_rule_id") not in CLASS_OF_RULE]


KEYWORDS = (  # the keyword list of the c1v form function engine, first match wins, standard is the fallback
    ("llm", ("llm", "gpt", "claude", "summariz", "classify", "embed", "rerank")),
    ("persistence", ("store", "persist", "registry", "database", "memory", "onboard", "maintain", "access", "collect")),
    ("compute", ("run", "gate", "generat", "regenerat", "process", "transform", "render", "comput", "dedup", "enforc", "valid")),
    ("interface", ("search", "fetch", "ingest", "publish", "email", "notify", "webhook", "approv", "serve", "deliver")),
)


def classify(name, description=""):
    hay = f"{name} {description or ''}"
    for cls, words in KEYWORDS:
        if any(re.search(r"\b" + w, hay, re.I) for w in words):
            return cls
    return "standard"


@custom("FF.R166")
def r166(c):
    fns = ffbd_functions(c)
    out = []
    for d in per_function(c):
        f, got = target_function(d), CLASS_OF_RULE.get(d.get("matched_rule_id"))
        if f in fns and got is not None:
            want = classify(str(fns[f].get("name", "")), fns[f].get("description"))
            if got != want and not (want == "llm" and got == "compute"):
                out.append((dec_id(d), f"the keyword table gives {want} for {f} and the matched rule is of class {got}"))
    return out


@custom("FF.R169")
def r169(c):
    d = c.template_doc()
    if d is None:
        return [("(copy)", "the copy holds no class template document")]
    classes, out = d["classes"], []
    want = ["persistence", "compute", "llm", "interface", "standard"]
    out += [(k, "is not one of the five form classes") for k in classes if k not in want]
    out += [(k, "the template defines no such class") for k in want if k not in classes]
    for k in want:
        v = classes.get(k)
        if v is None:
            continue
        rules = v.get("function", {}).get("rules") if isinstance(v, dict) and isinstance(v.get("function"), dict) else None
        why = sp(v, obj({"inputs": lst(obj({"name": "str", "source": "str"})), "function": obj({"type": ("lit", "decision_tree"), "rules": lst("any", 1)}),
                         "auto_fill_threshold": ("range", 0, 1)}, {"confidence_modifiers": lst(obj({"when": "str", "delta": "num"}), 0)}))
        if not why and not any(isinstance(r, dict) and "default" in r for r in rules):
            why.append("the rule list has no default rule")
        if why:
            out.append((k, clip("; ".join(why))))
    return out


FORM_ASSIGNMENT = obj({"value": "str", "confidence": ("range", 0, 1), "status": shape_enum(*STATUS_VALUES), "matched_rule_id": ("nullable", "str"),
                       "grounding": shape_enum("final", "estimate")})


@custom("FF.R170")
def r170(c):
    e = c.tagged("E")
    if e is None:
        return [(TAGS["E"], "no document in the copy carries this _schema")]
    fa = at(e, "/payload/form_assignments")
    if not isinstance(fa, dict):
        return [("/payload/form_assignments", "is missing or not an object")]
    want = {f"form_function_map[{f}].chosen_form" for f in ffbd_functions(c) if TOP_LEVEL.match(f)}
    out = [(k, "a top-level function with no form assignment") for k in sorted(want) if k not in fa]
    return out + [(k, "an assignment that is not for a top-level function") for k in fa if k not in want]


@custom("FF.R171")
def r171(c):
    fa = at(c.home("E"), "/payload/form_assignments")
    if not isinstance(fa, dict):
        return [("/payload/form_assignments", "is missing or not an object")]
    return [(k, "carries no chosen form as value") for k, v in fa.items() if isinstance(v, dict) and v.get("status") == "ready"
            and not (isinstance(v.get("value"), str) and v["value"]) or not isinstance(v, dict)]


@custom("FF.R172")
def r172(c):
    fa = at(c.home("E"), "/payload/form_assignments")
    if not isinstance(fa, dict):
        return [("/payload/form_assignments", "is missing or not an object")]
    return [(k, clip("; ".join(w))) for k, v in fa.items() for w in [sp(v, obj({n: s for n, s in FORM_ASSIGNMENT[1].items() if n != "value"}))] if w]


@custom("FF.R173")
def r173(c):
    out = []
    for k, s in (("scale_tier", shape_enum("low", "medium", "high", "extreme")), ("archetype", ("nullable", "str"))):
        v = at(c.home("E"), f"/payload/{k}")
        w = ["is missing"] if v is MISSING else sp(v, s, k)
        if w:
            out.append((k, clip("; ".join(w))))
    return out


@custom("FF.R174")
def r174(c):
    alt = obj({"alternative_id": "str", "name": "str", "source": shape_enum("starter_stack", "ladder_rung", "existing")}, {"monthly_cost_usd": "num"})
    out = []
    for k, s in (("m5p5_candidates", lst("any")), ("m5p5_excluded", lst("any")), ("injected_alt_set", lst(alt))):
        v = at(c.home("E"), f"/payload/{k}")
        w = ["is missing"] if v is MISSING else sp(v, s, k)
        if w:
            out.append((k, clip("; ".join(w))))
    return out


@custom("FF.R175")
def r175(c):
    ev = at(c.home("E"), "/engine_evaluation")
    if not isinstance(ev, dict):
        return [("/engine_evaluation", "is missing")]
    out = []
    if not (isinstance(ev.get("errors"), list) and not ev["errors"]):
        out.append(("/engine_evaluation/errors", "is not an empty list"))
    if not (isinstance(ev.get("decisions"), list) and ev["decisions"]):
        out.append(("/engine_evaluation/decisions", "is empty"))
    return out


def rule_values(ids):
    """Decisions that matched one of the named template rules must carry that rule's value."""
    def fn(c):
        out = []
        for d in eval_decisions(c):
            m = d.get("matched_rule_id")
            if m in ids:
                want = rule_table(class_specs()[CLASS_OF_RULE[m]])[m]["value"]
                if d.get("value") != want:
                    out.append((dec_id(d), f"rule {m} gives {want!r}, the decision holds {clip(d.get('value'), 40)!r}"))
        return out
    return fn


def rules_of(cls, *prefixes):
    return {r for r in rule_table(class_specs()[cls]) if any(r.startswith(p) for p in prefixes)}


reg("FF.R176", rule_values(rules_of("persistence", "persistence_vector")))
reg("FF.R177", rule_values(rules_of("interface", "interface_sync_edge", "interface_async", "interface_container")))
reg("FF.R178", rule_values(rules_of("standard", "standard_")))


@custom("FF.R179")
def r179(c):
    d = c.template_doc()
    if d is None:
        raise Blocked("the copy holds no class template document")
    out = []
    for cls, v in d["classes"].items():
        fb = v.get("fallback") if isinstance(v, dict) else None
        want = f"Q.M5.FF.{str(cls).upper()}"
        if not (isinstance(fb, dict) and fb.get("action") == "surface_to_user" and fb.get("question_id") == want):
            out.append((str(cls), f"fallback is not surface_to_user with question {want}"))
    if c.tagged("E") is not None:
        out += [(dec_id(x), "no rule fits and the decision is not surfaced to the user") for x in eval_decisions(c)
                if x.get("matched_rule_id") is None and x.get("status") == "ready"]
    return out


# ---------------------------------------------------------------- allocation rules, schema rules, the check

@custom("FF.A1")
def a1(c):
    req = c.upstream("requirements", REQ_FILE)
    wanted = [r.get("id") for key in ("functional_requirements", "nonfunctional_requirements") for r in lists(req, "/" + key)]
    have = {r.get("id") for r in lists(c.A, "/requirements")}
    return [(f"ALC.{i}", "the requirement has no allocation record") for i in wanted if i not in have]


@custom("FF.A2")
def a2(c):
    forms = {f.get("id") for f in lists(c.M, P1 + "/forms")} | {f.get("id") for f in lists(c.A, "/forms")}
    used = {x.get("form_id") for x in lists(c.M, P3 + "/cells")}
    return [(str(f), "the form has no function in the concept cells") for f in sorted(forms - used, key=str)]


EXTRA = {"FF.A1": "record", "FF.A2": "record"}


def read_schema():
    try:
        return json.loads(SCHEMA_FILE.read_text())
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned schema cannot be read: {e}")


def schema_errors(jsonschema, schema, doc):
    validator = jsonschema.validators.validator_for(schema)(schema)
    return sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def pointer(e):
    return "/" + "/".join(str(p) for p in e.absolute_path)


def schema_rules(report, ctx, jsonschema):
    """FF.S1 and FF.S1.root: the map against the pinned generated schema, with unknown keys ignored as the Zod source ignores them."""
    raw = read_schema()
    report.source(SCHEMA_SOURCE, PRD_COMMIT, SC.sha256_bytes(SCHEMA_FILE))
    ids, root = [], []
    for e in schema_errors(jsonschema, SC.zod_view(raw), ctx.M):
        owner = owner_id(ctx.M, pointer(e))
        if owner == "(root)" or owner.startswith("/"):
            root.append(clip(f"{pointer(e)}: {e.message}", 200))
        else:
            ids.append(owner)
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", SC.uniq(ids))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", SC.uniq(root))
    for name in ENGINE_SOURCES:
        report.source("skills/form-function/references/engines/" + name, C1V_COMMIT, SC.sha256_bytes(ENGINE_DIR / name))


DETAIL = {}  # rule id -> [(item, why)] of the last check, for the tests and for a reader who wants the reason


def run_rule(report, ctx, rid, cls, fn):
    try:
        items = fn(ctx)
    except Blocked as b:
        DETAIL[rid] = [("(not run)", str(b))]
        report.not_run(rid, rid, cls, str(b))
        return
    except SC.BadInput:
        raise
    except Exception as e:  # A copy the rule cannot read is a rule that did not run, never a traceback.
        DETAIL[rid] = [("(not run)", f"{type(e).__name__}: {e}")]
        report.not_run(rid, rid, cls, f"{rid} could not read the copy: {type(e).__name__}: {clip(e)}")
        return
    pairs = [(x, "") if isinstance(x, str) else (str(x[0]), str(x[1])) for x in items]
    DETAIL[rid] = pairs
    if cls == "record":
        report.per_record(rid, rid, SC.uniq(i for i, _ in pairs))
    else:
        report.rule(rid, rid, "stage", SC.uniq(f"{i}: {w}" if w else i for i, w in pairs))


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    ctx = Ctx(args)
    DETAIL.clear()
    for rid in ("FF.A1", "FF.A2"):
        run_rule(report, ctx, rid, EXTRA[rid], RULES[rid])
    schema_rules(report, ctx, jsonschema)
    for rid, cls in ROWS:
        if rid in RULES:
            run_rule(report, ctx, rid, cls, RULES[rid])


# ---------------------------------------------------------------- apply

ALLOCATION_BODY = obj({"functions": lst(FN_SHAPE, 1)},
                      {"primary_form": ("nullable", FORM_SHAPE), "candidate_forms": lst(FORM_SHAPE), "participating_forms": lst(FORM_SHAPE)})


class Items:
    """The pinned map schema as apply reads it: the item schema of a list, and the problems of a body against one."""

    def __init__(self):
        self.jsonschema = SC.load_jsonschema()
        self.props = read_schema()["properties"]

    def of(self, phase, key):
        node = self.props[phase]["properties"][key] if phase else self.props[key]
        return SC.zod_view(node["items"])

    def problems(self, item, rid, body):
        return item_problems(self.jsonschema, item, rid, body)


def item_problems(jsonschema, item, rid, body):
    return [f"{rid}: {'/'.join(str(p) for p in e.absolute_path) + ': ' if e.absolute_path else ''}{clip(e.message, 200)}"
            for e in schema_errors(jsonschema, item, body)]


def shape_problems(rid, body, shape):
    return [f"{rid}: {p}" for p in sp(body, shape)]


def form_problems(rid, body, items):
    out = [f"{rid}: id: the body holds {body['id']}"] if body.get("id", rid) != rid else []
    return out + items.problems(items.of("phase_1_form_inventory", "forms"), rid, {**body, "id": rid})


def cell_problems(rid, body, items):
    out = [f"{rid}: the ID is not MAP.<function_id>.<form_id> of the body"] if rid != f"MAP.{body.get('function_id')}.{body.get('form_id')}" else []
    return out + items.problems(items.of("phase_3_concept_mapping_matrix", "cells"), rid, body)


def allocation_problems(rid, body, items):
    problems = sp(body, ALLOCATION_BODY)
    if not body.get("primary_form") and not body.get("candidate_forms"):
        problems.append("no primary_form and no candidate_forms: an unresolved allocation names its candidates")
    return [f"{rid}: {p}" for p in problems]


def path_problems(rid, body, items):
    out = shape_problems(rid, body, obj({"function": FN_SHAPE, "form": FORM_SHAPE}, {"relationship": "str", "rationale": "str"}))
    if rid != f"CPATH.{body.get('function')}.{body.get('form')}":
        out.append(f"{rid}: the ID is not CPATH.{body.get('function')}.{body.get('form')}, the ID the body gives")
    return out


def basis_problems(rid, body, items):
    out = []
    if rid != f"CELL.{body.get('function_id')}.{body.get('form_id')}":
        out.append(f"{rid}: the ID is not CELL.{body.get('function_id')}.{body.get('form_id')}, the ID the body gives")
    out += items.problems(items.of("phase_3_concept_mapping_matrix", "cells"), rid, body)
    return out + shape_problems(rid, body, obj({"basis": ("minlen", 1)}))


def part_problems(rid, body, items):
    out = shape_problems(rid, body, obj({"form": FORM_SHAPE, "part": ("minlen", 1)},
                                        {"class": "str", "source": "str", "quote": "str", "quote_in_register": "bool"}))
    if not rid.startswith(f"PART.{body.get('form')}."):
        out.append(f"{rid}: the ID does not start with PART.{body.get('form')}.")
    return out


def audit_problems(rid, body, items):
    out = [f"{rid}: decision_id: the body holds {body['decision_id']}"] if body.get("decision_id", rid) != rid else []
    return out + items.problems(items.of(None, "decision_audit"), rid, {**body, "decision_id": rid})


def phase_record(phase, key, build, element):
    """The validator of a record that lands in a list of a phase: the ID the body gives, then the item schema of the list."""
    def problems(rid, body, items):
        want = build(rid, body)
        out = [f"{rid}: the ID is not {want}, the ID the body gives"] if rid != want else []
        return out + items.problems(items.of(phase, key), rid, element(rid, body))
    return problems


# Each record kind of the map: the ID it matches and the validator that owns its ID and its body. An inventory function record is INV.F.<n>,
# because the bare ID F.<n> is the ffbd stage's record. Its element keeps the ID F.<n>.
MAP_RECORDS = (
    (FORM_ID, form_problems),
    (CELL_RECORD, cell_problems),
    (re.compile(r"^ALC\."), allocation_problems),
    (re.compile(r"^CPATH\."), path_problems),
    (re.compile(r"^CELL\."), basis_problems),
    (re.compile(r"^PART\."), part_problems),
    (re.compile(r"^M5-D"), audit_problems),
    (re.compile(r"^INV\.F\.\d+(\.\d+)*$"),
     phase_record("phase_2_function_inventory", "functions", lambda r, b: r, lambda r, b: {**b, "id": r[len("INV."):]})),
    (re.compile(r"^SCORE\.F\."),
     phase_record("phase_4_concept_quality_scoring", "scored_cells", lambda r, b: f"SCORE.{b.get('function_id')}.{b.get('form_id')}", lambda r, b: b)),
    (re.compile(r"^OP\.F\."),
     phase_record("phase_5_operand_process_catalog", "entries",
                  lambda r, b: f"OP.{b.get('function_id')}.{b.get('operand')}.{b.get('process')}", lambda r, b: b)),
    (re.compile(r"^ALT\.F\."),
     phase_record("phase_6_concept_alternatives", "decompositions", lambda r, b: f"ALT.{b.get('function_id')}", lambda r, b: b)),
)


def apply(records, args):
    items = Items()
    out = SC.record_shape_problems(records, RECORD_ID)
    for r in records:
        if not (isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("body"), dict)):
            continue
        rid, body = r["id"], r["body"]
        if r.get("action", "add") == "retire" or r.get("kind") == "stage_effect":
            continue
        for pattern, problems in MAP_RECORDS:
            if pattern.match(rid):
                out += problems(rid, body, items)
                break
    return out


# ---------------------------------------------------------------- draw

def node_id(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def quoted(s):
    return '"' + str(s).replace('"', "'") + '"'


def draw_dsl(M, A):
    """One page: a frame for each form and a node for each concept cell of /phase_3_concept_mapping_matrix/cells."""
    cells = lists(M, P3 + "/cells")
    forms = lists(M, P1 + "/forms")
    names = {f.get("id"): f.get("name", "") for f in lists(A, "/forms")}
    names.update({f.get("id"): f.get("name", "") for f in forms})
    by_form = collections.OrderedDict((f.get("id"), []) for f in forms)
    for cell in cells:
        by_form.setdefault(cell.get("form_id"), []).append(cell)
    used, out = set(), ["flowchart right", "title: " + f"{M.get('system_name', 'Form-function')} forms against functions", "icons: off"]
    fills = {"primary": "#e0e0e0", "secondary": "#eeeeee", "fallback": "#f5f5f5"}

    def unique(base):
        n, cand = 1, base
        while cand in used:
            n += 1
            cand = f"{base}-{n}"
        used.add(cand)
        return cand
    for form_id, mine in by_form.items():
        if not mine:
            continue
        out.append(f"group {unique(node_id('frame ' + str(form_id)))} = {quoted(str(form_id) + ' ' + str(names.get(form_id, '')).strip())} {{")
        for cell in mine:
            out.append(f"  {unique(node_id('cell ' + str(cell.get('function_id')) + ' ' + str(form_id)))} = "
                       f"{quoted(str(cell.get('function_id')) + ' ' + str(cell.get('relation', '')))} [{fills.get(cell.get('relation'), '#eeeeee')}]")
        out.append("}")
    return "\n".join(out) + "\n"


def grid_layout(scene, gap=40):
    """Lay the form frames of the one page out in a grid, so the page is as wide as it is tall. Children keep their place inside a frame."""
    page = scene["pages"][0]
    root = next(n for n in page["nodes"] if n.get("parentId") is None)
    frames = [n for n in page["nodes"] if n.get("kind") == "frame" and n.get("parentId") == root["id"]]
    if not frames:
        return scene
    cols = math.ceil(math.sqrt(len(frames)))
    col_w = max(f["size"]["width"] for f in frames)
    x0, y0, row_y, row_h, widest = 28, 72, 72, 0, 0
    for i, f in enumerate(frames):
        if i and i % cols == 0:
            row_y, row_h = row_y + row_h + gap, 0
        col = i % cols
        f["transform"]["translation"].update(x=x0 + col * (col_w + gap), y=row_y)
        row_h = max(row_h, f["size"]["height"])
        widest = max(widest, x0 + col * (col_w + gap) + f["size"]["width"])
    root["size"] = {"width": widest + x0, "height": row_y + row_h + y0 // 2}
    return scene


def contract_draw(args):
    c = Ctx(args)
    scene = SC.scene_from_ofk([("Forms against functions", draw_dsl(c.M, c.A))], f"{c.M.get('system_name', 'Form-function')} form-function")
    return grid_layout(scene)


def not_built(argv):
    print("form_function.py has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


if __name__ == "__main__":
    sys.exit(SC.main(STAGE, sys.argv[1:], not_built, apply=apply, check=contract_check, draw=contract_draw, script=__file__))
