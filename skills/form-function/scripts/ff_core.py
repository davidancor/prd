"""Shared constants, shapes, context, and rule helpers for form_function.py."""
from dataclasses import dataclass
import functools
import json
import pathlib
import re
import sys
import types
from typing import Any, Callable

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402

REFS = HERE.parent / "references"
STAGE, PREFIX = "form-function", "FF"
MAP_FILE, ALLOC_FILE = "form-function-map-v1-*.json", "requirement-allocation-*.json"
FFBD_FILE, FMEA_FILE, REQ_FILE = "ffbd-v1-*.json", "fmea-spec-*.json", "requirements-[0-9]*.json"
C1V_COMMIT = "cfa37cd7"
PRD_COMMIT = "prd-2026-11-17"
SCHEMA_FILE = REFS / "form-function-map-v1.schema.json"
SCHEMA_SOURCE = "skills/form-function/references/form-function-map-v1.schema.json"
ENGINE_DIR = REFS / "engines"
ENGINE_SOURCES = ("m5-form-function.json", "m5-form-function-morphological.json", "templates/m5-form-classes.json")

TAGS = types.MappingProxyType({
    "T1": "module-5.phase-1-form-taxonomy.v1",
    "T2": "module-5.phase-2-function-taxonomy.v1",
    "T3": "module-5.phase-3-form-function-concept.v1",
    "T4": "module-5.phase-4-solution-neutral-concept.v1",
    "T5": "module-5.phase-5-concept-expansion.v1",
    "E": "form_function_map.runtime-envelope.v1",
})
MAP_TAG = "module-5.form-function-map.v1"

_RECORD_ROW_NUMS = frozenset({
    *range(1, 24), *range(25, 30), 31, *range(33, 36), 37, 40, 42, 43, 45, 46,
    63, *range(66, 76), *range(80, 84), 89, 91, 92, 93, 100, 101, 104, 106, 108,
    110, 123, 124, 125, 129, 139, *range(141, 146), *range(150, 158), 161,
    *range(164, 168), 171, 172, 176, 177, 178, 181, 182, 183, 185, 186, 188,
    189, 191, 192, 194, 195, *range(197, 202), 203, 204, 205, 207, 208, 209, 213,
})
ROWS = tuple((f"FF.R{n:03d}", "record" if n in _RECORD_ROW_NUMS else "stage") for n in range(1, 239))
ROW = types.MappingProxyType(dict(ROWS))
EXTRA = types.MappingProxyType({"FF.A1": "record", "FF.A2": "record"})

P1, P2, P3, P4, P5, P6 = (
    "/phase_1_form_inventory", "/phase_2_function_inventory", "/phase_3_concept_mapping_matrix",
    "/phase_4_concept_quality_scoring", "/phase_5_operand_process_catalog", "/phase_6_concept_alternatives",
)
SCORED = P4 + "/scored_cells"
DSM_FORMULA = "derived from Phase-2 po_array + Phase-1 formal_relationships + sub-phase A mapping"

FUNCTION_ID = re.compile(r"^F\.\d+(\.\d+)*$")
FORM_ID = re.compile(r"^FR\.\d{2,}$")
FMEA_ID = re.compile(r"^FM\.\d{2,}$")
NFR_ID = re.compile(r"^NFR\.\d{2,}$")
TOP_LEVEL = re.compile(r"^F\.\d+$")
CELL_RECORD = re.compile(r"^MAP\.F\.\d+(\.\d+)*\.FR\.\d{2,}$")
RECORD_ID = (
    r"^(ALC\.(FR|NFR)-\d+|FR\.\d{2,}|INV\.F\.\d+(\.\d+)*|MAP\.F\.\d+(\.\d+)*\.FR\.\d{2,}|SCORE\.F\.\d+(\.\d+)*\.FR\.\d{2,}"
    r"|OP\.F\.\d+(\.\d+)*\..+|ALT\.F\.\d+(\.\d+)*|M5-D\d{2,}|EFF\.form-function\.CR-?\d+"
    r"|CPATH\.F\.\d+(\.\d+)*\.FR\.\d{2,}|CELL\.F\.\d+(\.\d+)*\.FR\.\d{2,}|PART\.FR\.\d{2,}\..+)$"
)
FN_SHAPE, FORM_SHAPE = ("re", FUNCTION_ID.pattern), ("re", FORM_ID.pattern)
EPS = 1e-6

Blocked = RE.NotRun
MISSING = object()


def at(doc, ptr):
    cur = doc
    for part in (x for x in ptr.split("/") if x):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return MISSING
    return cur


def lists(doc, ptr):
    val = at(doc, ptr)
    return [e for e in val if isinstance(e, dict)] if isinstance(val, list) else []


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def clip(text, n=160):
    text = str(text)
    return text if len(text) <= n else text[:n - 1] + "..."


def _sp_enum(v, s, here):
    return [] if isinstance(v, str) and v in s[1] else [f"{here} is {clip(v, 40)!r}, not one of {', '.join(s[1])}"]


def _sp_lit(v, s, here):
    return [] if v == s[1] and type(v) is type(s[1]) else [f"{here} is not {s[1]!r}"]


def _sp_re(v, s, here):
    return [] if isinstance(v, str) and re.search(s[1], v) else [f"{here} does not match {s[1]}"]


def _sp_minlen(v, s, here):
    return [] if isinstance(v, str) and len(v) >= s[1] else [f"{here} is not a string of {s[1]} characters or more"]


def _sp_range(v, s, here):
    return [] if is_num(v) and s[1] <= v <= s[2] else [f"{here} is not a number from {s[1]} to {s[2]}"]


def _sp_irange(v, s, here):
    return [] if is_int(v) and s[1] <= v <= s[2] else [f"{here} is not an integer from {s[1]} to {s[2]}"]


_PRIM_SCALARS = types.MappingProxyType({
    "any": lambda v, h: [],
    "str": lambda v, h: [] if isinstance(v, str) else [f"{h} is not a string"],
    "int": lambda v, h: [] if is_int(v) else [f"{h} is not an integer"],
    "num": lambda v, h: [] if is_num(v) else [f"{h} is not a number"],
    "bool": lambda v, h: [] if isinstance(v, bool) else [f"{h} is not a boolean"],
})
_KIND_SCALARS = types.MappingProxyType({
    "enum": _sp_enum, "lit": _sp_lit, "re": _sp_re,
    "minlen": _sp_minlen, "range": _sp_range, "irange": _sp_irange,
})


def sp_scalar(v, s, here):
    if isinstance(s, str) and s in _PRIM_SCALARS:
        return _PRIM_SCALARS[s](v, here)
    fn = _KIND_SCALARS.get(s[0]) if isinstance(s, tuple) else None
    if fn is None:
        raise ValueError(f"unknown shape {s!r}")
    return fn(v, s, here)


def _sp_list(v, s, w):
    here = w or "(value)"
    if not isinstance(v, list):
        return [f"{here} is not a list"]
    out = [f"{here} holds {len(v)} items, at least {s[2]} needed"] if len(v) < s[2] else []
    for i, item in enumerate(v):
        out += sp(item, s[1], f"{w}/{i}")
    return out


def _sp_map(v, s, w):
    if not isinstance(v, dict):
        return [f"{w or '(value)'} is not an object"]
    out = []
    for k, item in v.items():
        out += sp(item, s[1], f"{w}/{k}")
    return out


def _sp_obj(v, s, w):
    if not isinstance(v, dict):
        return [f"{w or '(value)'} is not an object"]
    out = []
    for k, sub in s[1].items():
        out += [f"{w}/{k} is missing"] if k not in v else sp(v[k], sub, f"{w}/{k}")
    for k, sub in (s[2] if len(s) > 2 else {}).items():
        if k in v:
            out += sp(v[k], sub, f"{w}/{k}")
    return out


_CONTAINERS = types.MappingProxyType({"list": _sp_list, "map": _sp_map, "obj": _sp_obj})


def sp(v, s, w=""):
    """Why a value does not fit a shape, as a list of messages."""
    kind = s if isinstance(s, str) else s[0]
    if kind in _CONTAINERS:
        return _CONTAINERS[kind](v, s, w)
    if kind == "nullable":
        return [] if v is None else sp(v, s[1], w)
    if kind == "oneof":
        return [] if any(not sp(v, x, w) for x in s[1:]) else [f"{w or '(value)'} fits none of the allowed shapes"]
    return sp_scalar(v, s, w or "(value)")


def shape_enum(*vals):
    return ("enum", tuple(vals))


def lst(item, minimum=0):
    return ("list", item, minimum)


def obj(req, opt=None):
    return ("obj", types.MappingProxyType(dict(req)), types.MappingProxyType(dict(opt or {})))


def quality(shape):
    return obj({"concept_quality": shape})


def derivation(shape):
    return quality(obj({"math_derivation_v2": shape}))


PHASE_STATUS = shape_enum("planned", "in_progress", "complete", "needs_revision")
SOURCE_REF = obj(
    {"phase": "str", "artifact": "str", "relationship": shape_enum("sourced_from", "also_appears_in", "derived_from", "refines")},
    {"note": "str"},
)
METADATA = obj(
    {"phase_number": ("irange", 0, 12), "phase_slug": "str", "phase_name": "str", "schema_version": "str",
     "project_id": "int", "project_name": "str", "author": "str", "generated_at": "str", "generator": "str"},
    {"revision": ("irange", 0, 10 ** 9)},
)
ENVELOPE = types.MappingProxyType({"_output_path": "str", "_phase_status": PHASE_STATUS, "metadata": METADATA})
GLOSSARY = lst(SOURCE_REF)

FORM_KINDS = ("service", "library", "adapter", "store", "ui", "job", "external")
RELATIONS = ("primary", "secondary", "fallback")
UNCERTAINTY = ("green", "yellow", "red")
CITATION_SOURCES = ("Stevens1974", "Bass2021")
STATUS_VALUES = ("ready", "needs_user_input", "failed")
BLOCK_KINDS = ("pp", "po", "pf", "op", "oo", "of", "fp", "fo", "ff")
FREL_KINDS = ("connection", "spatial", "topological", "address", "sequence", "membership", "ownership", "human")
INTERACTION_KINDS = ("create", "destroy", "affect", "instrument")
PO_CELLS = ("c", "c'", "a", "d", "d'", "I", "none")
BLUEPRINTS = ("transporting_mass", "transferring_information", "engaging_employee", "making_decision", "assembling_parts", "none")
CARDINALITIES = ("no_instrument", "operand_as_instrument", "one_to_one_same_operand", "one_to_one_multiple_operands", "one_to_many", "many_to_many")
STRUCTURE_EXCEPTIONS = ("gravity", "electromagnetic", "ballistic", "software_sequence", "software_address", "software_location", "none")
NON_IDEALITIES = ("moving", "containing", "storing", "monitoring", "error_correction", "data_movement", "other")
NAMING = ("operand_process_instrument", "operand_process", "operand_instrument", "process_instrument", "process", "instrument")
OPERAND_SPEC = ("different_operand_different_process", "different_operand_same_process", "part_of", "type_of", "attribute_of",
                "informational_object_of_attribute")
PROCESS_SPEC = ("different_process", "type_of_process", "added_attribute")
CLUSTER_BASES = ("process_centric", "form_centric_interactions", "form_centric_structure")
REVIEW_STATES = ("not_started", "first_pass_complete", "clustering_compared", "revised", "approved")
OPERAND_INTERACTIONS = types.MappingProxyType({
    "matter": (("mechanical", "biochemical"), ("mass_exchange", "force_momentum", "chemical", "biological")),
    "energy": (("none",), ("work", "thermal")),
    "information": (("signal", "thought"), ("data", "commands", "cognitive", "affective")),
})

CONCEPT_QUALITY = obj({
    "specificity": ("range", 0, 1), "coupling": ("range", 0, 1), "Q": ("range", 0, 1),
    "math_derivation_v2": obj({
        "formula": ("lit", "Q = specificity * (1 - coupling)"),
        "citations": lst(obj({"source": shape_enum(*CITATION_SOURCES), "locator": "str", "formula_ref": "str"}), 2),
        "engine": ("lit", "NFREngineInterpreter"),
    }),
})
MATH_DERIVATION = obj(
    {"formula": "str", "kb_source": "str"},
    {"inputs": ("map", ("oneof", "str", "num")), "kb_section": "str", "result": ("oneof", "str", "num")},
)
MATRIX_DERIVATION = obj(
    {"formula": "str", "kb_source": "str", "result_kind": ("lit", "matrix"),
     "result_matrix": lst(lst(("oneof", "num", "str"))),
     "result_shape": ("list", "int", 2), "result_is_square": "bool"},
    {"inputs": ("map", ("oneof", "str", "num")), "kb_section": "str", "result": ("oneof", "str", "num")},
)


class Ctx:
    """Lazy access to copy documents and --upstream copies for one check run."""

    def __init__(self, args):
        self.args = args
        self.docs = args.docs
        self.M = SC.one_doc(args.docs, MAP_FILE)
        self.A = SC.one_doc(args.docs, ALLOC_FILE)
        for name, doc in (("form-function map", self.M), ("allocation", self.A)):
            if not isinstance(doc, dict):
                raise SC.BadInput(f"the {name} file is not a JSON object")
        self._store = RE.UpstreamStore(args.upstream)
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
        doc = self.tagged(key)
        if doc is None:
            raise Blocked(f"the copy holds no document tagged {TAGS[key]}")
        return doc

    def upstream(self, stage, pattern):
        if stage not in self._up:
            try:
                doc = self._store.one_doc(stage, pattern)
            except SC.BadInput as exc:
                raise Blocked(str(exc)) from exc
            if not isinstance(doc, dict):
                raise Blocked(f"the {stage} file is not a JSON object")
            self._up[stage] = doc
        return self._up[stage]

    def template_doc(self):
        hits = [d for d in self.docs.values() if isinstance(d, dict) and isinstance(d.get("classes"), dict) and "version" in d]
        return hits[0] if hits else None


_PHASE_OWNER = types.MappingProxyType({
    "phase_3_concept_mapping_matrix": lambda e, _: f"MAP.{e.get('function_id')}.{e.get('form_id')}",
    "phase_4_concept_quality_scoring": lambda e, _: f"SCORE.{e.get('function_id')}.{e.get('form_id')}",
    "phase_5_operand_process_catalog": lambda e, _: f"OP.{e.get('function_id')}.{e.get('operand')}.{e.get('process')}",
    "phase_6_concept_alternatives": lambda e, _: f"ALT.{e.get('function_id')}",
})


def owner_id(M, ptr):
    """Record ID of the map element a pointer lies in, matching merge target IDs."""
    parts = [p for p in ptr.split("/") if p]
    if not parts:
        return "(root)"
    top = parts[0]
    if top == "decision_audit" and len(parts) > 1:
        elem = at(M, f"/decision_audit/{parts[1]}")
        return str(elem.get("decision_id", ptr)) if isinstance(elem, dict) else ptr
    if top.startswith("phase_") and len(parts) >= 3:
        elem = at(M, "/" + "/".join(parts[:3]))
        if isinstance(elem, dict):
            fmt = _PHASE_OWNER.get(top)
            return fmt(elem, ptr) if fmt else str(elem.get("id", ptr))
    return "/" + "/".join(parts[:2])


def ident_map(doc, ptr, _elem):
    return owner_id(doc, ptr)


def ident_ptr(_doc, ptr, _elem):
    return ptr


def ident_key(*keys):
    def fmt(_doc, ptr, elem):
        for k in keys:
            if isinstance(elem, dict) and isinstance(elem.get(k), str) and elem[k]:
                return elem[k]
        return ptr
    return fmt


@dataclass(frozen=True)
class ElemSpec:
    home: str
    parts: tuple
    ident: Callable[[Any, str, Any], str]
    mode: str = "required"
    minimum: int = 0


def _check_collection(doc, coll_shape, spec):
    coll, shape = coll_shape
    items = at(doc, coll)
    if items is MISSING:
        return [] if spec.mode == "optional" else [(coll, "is missing")]
    if not isinstance(items, list):
        return [(coll, "is not a list")]
    out = [(coll, f"holds {len(items)} items, at least {spec.minimum} needed")] if len(items) < spec.minimum else []
    for i, item in enumerate(items):
        why = sp(item, shape)
        if why:
            out.append((spec.ident(doc, f"{coll}/{i}", item), clip("; ".join(why))))
    return out


def elem_fn(spec: ElemSpec):
    def fn(c):
        doc = c.home(spec.home)
        return [hit for part in spec.parts for hit in _check_collection(doc, part, spec)]
    return fn


def value_fn(home_ptr, shape, label=None):
    home, ptr = home_ptr

    def fn(c):
        val = at(c.home(home), ptr)
        if val is MISSING:
            return [(label or ptr, "is missing")]
        why = sp(val, shape)
        return [(label or ptr, clip("; ".join(why)))] if why else []
    return fn


def all_forms(c):
    """(pointer, form) for inventory forms, then allocation-only forms."""
    inv = lists(c.M, P1 + "/forms")
    known = {f.get("id") for f in inv}
    out = [(f"{P1}/forms/{i}", f) for i, f in enumerate(inv)]
    out += [(f"/allocation/forms/{i}", f) for i, f in enumerate(lists(c.A, "/forms")) if f.get("id") not in known]
    return out


def forms_fn(shape):
    def fn(c):
        return [(str(f.get("id", p)), clip("; ".join(w))) for p, f in all_forms(c) for w in [sp(f, shape)] if w]
    return fn


def joined(*fns):
    def fn(c):
        return [x for f in fns for x in f(c)]
    return fn


def ffbd_functions(c):
    return {f.get("id"): f for f in lists(c.upstream("ffbd", FFBD_FILE), "/functions") if isinstance(f.get("id"), str)}


@functools.lru_cache(maxsize=None)
def read_schema():
    try:
        return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SC.BadInput(f"the pinned schema cannot be read: {exc}") from exc


def schema_errors(jsonschema, schema, doc):
    validator = jsonschema.validators.validator_for(schema)(schema)
    return sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))
