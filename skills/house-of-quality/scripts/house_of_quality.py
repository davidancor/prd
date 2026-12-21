#!/usr/bin/env python3
"""House of Quality stage script in the stage contract form. Python 3 standard library only.

  house_of_quality.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  house_of_quality.py check --copy <merged copy> --report <report.json> [--upstream decision-network=<copy>]
  house_of_quality.py draw  --copy <merged copy> --out house-of-quality-<YYYYMMDDTHHMMSSZ>.openflow.json

Run with /usr/local/bin/python3, without -I. The script has no older commands.

The standard is the c1v module shape, hoq.v1 (the module shape rule). Its Zod files have no generated JSON Schema, so each
field rule is written by hand from the Zod source. The guide_row of a rule is its rule ID, and the c1v file and line stay in
the private files of the maintainer. The flat qfd shape gets no rule. See ../references/checks.md and ../references/sources.md.

Each G-1 row of the house-of-quality section is one rule under its own ID, HOQ.R001 to HOQ.R119. A row with no rule is
listed in NO_RULE with the reason. A rule tests the c1v field names. A record rule judges the rows of a c1v container,
such as customer_requirements.rows. When the copy has no such container, it judges the container that merge.py fills for
that record kind, such as performance_criteria, and still tests the c1v field names. It never reads a field name of an
older design shape to make a rule pass.
"""
import json
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
STAGE, PREFIX = "house-of-quality", "HOQ"
COPY_FILE, UP_STAGE, UP_FILE = "house-of-quality-*.json", "decision-network", "decision-network-*.json"
ENGINE_FILE = HERE.parent / "references" / "m6-qfd.json"
C1V_COMMIT = "cfa37cd7"
ENGINE_SOURCE = "skills/house-of-quality/references/m6-qfd.json"

RULE_CLASS = {  # rule id: class, for every G-1 row
    'HOQ.R001': 'stage',
    'HOQ.R002': 'stage',
    'HOQ.R003': 'stage',
    'HOQ.R004': 'stage',
    'HOQ.R005': 'stage',
    'HOQ.R006': 'stage',
    'HOQ.R007': 'stage',
    'HOQ.R008': 'stage',
    'HOQ.R009': 'stage',
    'HOQ.R010': 'record',
    'HOQ.R011': 'record',
    'HOQ.R012': 'record',
    'HOQ.R013': 'record',
    'HOQ.R014': 'record',
    'HOQ.R015': 'record',
    'HOQ.R016': 'record',
    'HOQ.R017': 'stage',
    'HOQ.R018': 'stage',
    'HOQ.R019': 'stage',
    'HOQ.R020': 'record',
    'HOQ.R021': 'stage',
    'HOQ.R022': 'record',
    'HOQ.R023': 'record',
    'HOQ.R024': 'record',
    'HOQ.R025': 'record',
    'HOQ.R026': 'record',
    'HOQ.R027': 'record',
    'HOQ.R028': 'record',
    'HOQ.R029': 'stage',
    'HOQ.R030': 'record',
    'HOQ.R031': 'record',
    'HOQ.R032': 'stage',
    'HOQ.R033': 'stage',
    'HOQ.R034': 'stage',
    'HOQ.R035': 'stage',
    'HOQ.R036': 'stage',
    'HOQ.R037': 'record',
    'HOQ.R038': 'record',
    'HOQ.R039': 'stage',
    'HOQ.R040': 'stage',
    'HOQ.R041': 'stage',
    'HOQ.R042': 'stage',
    'HOQ.R043': 'record',
    'HOQ.R044': 'record',
    'HOQ.R045': 'record',
    'HOQ.R046': 'record',
    'HOQ.R047': 'record',
    'HOQ.R048': 'record',
    'HOQ.R049': 'record',
    'HOQ.R050': 'stage',
    'HOQ.R051': 'record',
    'HOQ.R052': 'record',
    'HOQ.R053': 'stage',
    'HOQ.R054': 'stage',
    'HOQ.R055': 'record',
    'HOQ.R056': 'record',
    'HOQ.R057': 'record',
    'HOQ.R058': 'record',
    'HOQ.R059': 'record',
    'HOQ.R060': 'record',
    'HOQ.R061': 'record',
    'HOQ.R062': 'stage',
    'HOQ.R063': 'record',
    'HOQ.R064': 'record',
    'HOQ.R065': 'record',
    'HOQ.R066': 'stage',
    'HOQ.R067': 'stage',
    'HOQ.R068': 'stage',
    'HOQ.R069': 'stage',
    'HOQ.R070': 'stage',
    'HOQ.R071': 'stage',
    'HOQ.R072': 'record',
    'HOQ.R073': 'stage',
    'HOQ.R074': 'stage',
    'HOQ.R075': 'stage',
    'HOQ.R076': 'record',
    'HOQ.R077': 'stage',
    'HOQ.R078': 'record',
    'HOQ.R079': 'record',
    'HOQ.R080': 'record',
    'HOQ.R081': 'record',
    'HOQ.R082': 'stage',
    'HOQ.R083': 'record',
    'HOQ.R084': 'record',
    'HOQ.R085': 'stage',
    'HOQ.R086': 'stage',
    'HOQ.R087': 'stage',
    'HOQ.R088': 'record',
    'HOQ.R089': 'stage',
    'HOQ.R090': 'stage',
    'HOQ.R091': 'record',
    'HOQ.R092': 'record',
    'HOQ.R093': 'record',
    'HOQ.R094': 'stage',
    'HOQ.R095': 'stage',
    'HOQ.R096': 'stage',
    'HOQ.R097': 'stage',
    'HOQ.R098': 'stage',
    'HOQ.R099': 'record',
    'HOQ.R100': 'stage',
    'HOQ.R101': 'record',
    'HOQ.R102': 'stage',
    'HOQ.R103': 'record',
    'HOQ.R104': 'record',
    'HOQ.R105': 'stage',
    'HOQ.R106': 'record',
    'HOQ.R107': 'record',
    'HOQ.R108': 'stage',
    'HOQ.R109': 'stage',
    'HOQ.R110': 'stage',
    'HOQ.R111': 'stage',
    'HOQ.R112': 'stage',
    'HOQ.R113': 'stage',
    'HOQ.R114': 'stage',
    'HOQ.R115': 'stage',
    'HOQ.R116': 'record',
    'HOQ.R117': 'stage',
    'HOQ.R118': 'stage',
    'HOQ.R119': 'stage',
}

NO_RULE = {  # G-1 rows that have no rule, with the reason
    "HOQ.R072": "The agent run is runtime behavior. hoq.v1 and the engine name no field that holds a confidence or an open question.",
    "HOQ.R074": "no rule: hoq.v1 has no field for a decision matrix criterion or for an actor goal or pain point. A PC traces to NFRs through nfr_refs, tested by HOQ.R015 and HOQ.R114.",
    "HOQ.R075": "no rule: flat shape, the module shape rule",
    "HOQ.R076": "no rule: flat shape, the module shape rule",
    "HOQ.R077": "no rule: flat shape, the module shape rule",
    "HOQ.R078": "no rule: flat shape, the module shape rule",
    "HOQ.R079": "no rule: flat shape, the module shape rule",
    "HOQ.R080": "no rule: flat shape, the module shape rule",
    "HOQ.R081": "no rule: flat shape, the module shape rule",
    "HOQ.R082": "no rule: flat shape, the module shape rule",
    "HOQ.R086": "no rule: hoq.v1 requires relative_importance as a number from 0 to 1. It has no null weight and no field for a clarifying question.",
    "HOQ.R087": "no rule: hoq.v1 requires at least 2 competitors, so an empty list contradicts the module shape. HOQ.R062 tests the minimum.",
    "HOQ.R089": "no rule: flat shape, the module shape rule",
    "HOQ.R094": "The engine file describes auto-fill at run time. Neither the engine nor hoq.v1 names an artifact field that records a confidence or a user hand-off.",
    "HOQ.R105": "The method note asks for a ranked top 5 and a flag list. hoq.v1 has no field for either, and the source names none.",
    "HOQ.R107": "external_threshold is free text in hoq.v1. Minimum versus maximum is typography in the method note. HOQ.R056 tests that the threshold is written.",
    "HOQ.R109": "external_threshold is free text with no operator, unit or direction field, so a target cannot be compared with it by a program.",
    "HOQ.R110": "needs human judgment: whether a trade-off justification is documented and handled with care. hoq.v1 names no field for it.",
    "HOQ.R113": "the cross-section consistency check is the cross-phase check of the c1v agent. HOQ.R068, HOQ.R069, HOQ.R070 and HOQ.R071 report it.",
    "HOQ.R115": "needs human judgment: whether a value is invented. The mechanical half, gaps marked N/A and not blank, is HOQ.R106.",
    "HOQ.R116": "the source line is an introduction. It names no field in which a numeric cell holds its atlas citation. The only atlas field of hoq.v1 is competitors[].atlas_entry_ref, tested by HOQ.R062.",
    "HOQ.R117": "NOT-A-DESIGN-RULE",
    "HOQ.R118": "NOT-A-DESIGN-RULE",
    "HOQ.R119": "NOT-A-DESIGN-RULE",
}

ARROWS = ("↑", "↓", "target")
SYMBOLS = {"++": 2, "+": 1, "0": 0, "-": -1, "--": -2}
PHASES = {"customer_requirements": "module-6.phase-1.customer-requirements.v1",
          "engineering_characteristics": "module-6.phase-2.engineering-characteristics.v1",
          "relationship_matrix": "module-6.phase-3.relationship-matrix.v1",
          "roof_correlations": "module-6.phase-4.roof-correlations.v1",
          "target_values": "module-6.phase-5.target-values.v1",
          "competitive_benchmarks": "module-6.phase-6.competitive-benchmarks.v1"}


def rx(pattern):
    return re.compile(pattern, re.ASCII)  # JavaScript \d is ASCII only


PC_ID, NFR_REF, EC_KEY = rx(r"PC\.\d{1,2}"), rx(r"NFR\.\d{2,}"), rx(r"EC\d{1,2}")
PAIR_KEY, COMP_ID, UPPER_SNAKE = rx(r"EC(\d{1,2})_EC(\d{1,2})"), rx(r"C\.\d{1,2}"), rx(r"[A-Z][A-Z0-9_]+")
PAIN_ID, PAIN_COMP, PAIR_CELL = rx(r"S\d+"), rx(r"C\d+"), rx(r"EC(\d{1,2})")


class NotRun(Exception):
    """The rule cannot be judged on this copy. The reason is the one evidence item."""


SKIP = object()  # an element test returns SKIP when the element lacks the fields the refinement compares


# ---------------------------------------------------------------- small helpers

def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def is_int(v, lo=None, hi=None):
    return is_num(v) and float(v).is_integer() and (lo is None or v >= lo) and (hi is None or v <= hi)


def jslen(s):
    return len(s.encode("utf-16-le")) // 2  # Zod counts UTF-16 code units


def is_str(v, lo=0, hi=None, pat=None):
    if not isinstance(v, str):
        return False
    n = jslen(v)
    return n >= lo and (hi is None or n <= hi) and (pat is None or pat.fullmatch(v) is not None)


def nonzero(v):
    return is_num(v) and v != 0


def ec_num(v):
    """The integer of an EC reference: 7, "EC.7", "EC7" or "7". None for anything else."""
    if is_int(v):
        return int(v)
    m = re.fullmatch(r"(?:EC\.?)?(\d+)", v.strip(), re.ASCII) if isinstance(v, str) else None
    return int(m.group(1)) if m else None


def pc_key(el):
    return el.get("pc_id") if isinstance(el.get("pc_id"), str) else None


def get(d, *path):
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return d


def locate(d, *candidates):
    """The first candidate path that holds a list, as (pointer, list). (None, None) when none does."""
    for path in candidates:
        v = get(d, *path)
        if isinstance(v, list):
            return "/" + "/".join(path), v
    return None, None


def clean(text, n=60):
    return re.sub(r"\s+", " ", str(text).replace('"', "'").replace("\\", "/")).strip()[:n]


# ---------------------------------------------------------------- the copy, read through the c1v names

class Model:
    """One house-of-quality file read as hoq.v1. Elements are (label, dict) pairs. The label is the ID of the record that
    merge.py would use, so a failing element of the open change counts as a record failure."""

    def __init__(self, d, changed=(), upstream=None, engine=None):
        self.d, self.changed, self.up, self.engine = d, set(changed), upstream, engine
        self.ptr, self.elems = {}, {}
        for kind, candidates in KINDS.items():
            ptr, items = locate(d, *candidates)
            self.ptr[kind] = ptr
            label = LABELS[kind]
            self.elems[kind] = [(label(self, el, f"{ptr}/{i}"), el) for i, it in enumerate(items or [])
                                for el in [it if isinstance(it, dict) else {}]]
        self.pc_ids = {el["pc_id"] for _, el in self.elems["pc"] if isinstance(el.get("pc_id"), str)}
        self.ec_ids = {n for _, el in self.elems["ec"] for n in [ec_num(el.get("ec_id"))] if n is not None}
        comps = get(d, "competitive_benchmarks", "competitors")
        self.comps = [c for c in comps if isinstance(c, dict)] if isinstance(comps, list) else []
        self.comp_ids = [c["competitor_id"] for c in self.comps if isinstance(c.get("competitor_id"), str)]
        self.cells, self.val = self._cells()
        self.rowset, self.eco = self._axes()

    def ec_label(self, n):
        for candidate in (f"EC.{n}", str(n)):
            if candidate in self.changed:
                return candidate
        return f"EC.{n}"

    def _cells(self):
        """Every matrix cell as a (label, element) pair: the cells of the c1v rows, then every nonzero_cells record that
        merge.py fills. An element holds pc_id, ec_id, value and the rationale a nonzero_cells record gives it."""
        rm = self.d.get("relationship_matrix")
        rm = rm if isinstance(rm, dict) else {}
        records = rm.get("nonzero_cells") if isinstance(rm.get("nonzero_cells"), list) else []
        records = [r if isinstance(r, dict) else {} for r in records]
        why = {}
        for r in records:
            why.setdefault((pc_key(r), ec_num(r.get("ec_id"))), r.get("rationale"))
        cells, val = [], {}

        def add(label, pc, n, el, record):
            cells.append((label, el))
            if is_num(el.get("value")):
                # A nonzero_cells record is what merge.py can write, and rows[].cells it cannot, so the record of the change wins.
                val[(pc, n)] = el["value"] if record else val.get((pc, n), el["value"])

        rows = rm.get("rows") if isinstance(rm.get("rows"), list) else []
        for i, row in enumerate(rows):
            row = row if isinstance(row, dict) else {}
            for key, v in (row.get("cells") if isinstance(row.get("cells"), dict) else {}).items():
                mm = PAIR_CELL.fullmatch(key)
                n = int(mm.group(1)) if mm else None
                pc = pc_key(row)
                label = f"REL.{pc}.EC.{n}" if isinstance(pc, str) and n is not None else f"/relationship_matrix/rows/{i}/{key}"
                add(label, pc, n, {"pc_id": pc, "ec_id": n, "value": v, "rationale": why.get((pc, n))}, False)
        for i, r in enumerate(records):
            pc, n = pc_key(r), ec_num(r.get("ec_id"))
            label = f"REL.{pc}.EC.{n}" if isinstance(pc, str) and n is not None else f"/relationship_matrix/nonzero_cells/{i}"
            add(label, pc, n, r, True)
        return cells, val

    def _axes(self):
        rm = self.d.get("relationship_matrix")
        rm = rm if isinstance(rm, dict) else {}
        if isinstance(rm.get("rows"), list):
            rowset = [r["pc_id"] for r in rm["rows"] if isinstance(r, dict) and isinstance(r.get("pc_id"), str)]
        elif isinstance(rm.get("pc_order"), list):
            rowset = [p for p in rm["pc_order"] if isinstance(p, str)]
        else:
            rowset = None
        eco = [e for e in rm["ec_order"] if is_int(e)] if isinstance(rm.get("ec_order"), list) else None
        return (None if rowset is None else list(dict.fromkeys(rowset))), (None if eco is None else list(dict.fromkeys(eco)))


def label_pc(m, el, ptr):
    return el["pc_id"] if isinstance(el.get("pc_id"), str) and el["pc_id"] else ptr


def label_ec(m, el, ptr):
    n = ec_num(el.get("ec_id"))
    return m.ec_label(n) if n is not None else ptr


def label_target(m, el, ptr):
    n, dn = ec_num(el.get("ec_id")), el.get("decision_node_id")
    if n is None:
        return ptr
    return f"TGT.{dn}.EC.{n}" if isinstance(dn, str) and dn else f"TGT.EC.{n}"


def label_pair(m, el, ptr):
    if isinstance(el.get("pair_key"), str) and el["pair_key"]:
        return el["pair_key"]
    return f"EC{el['i']}_EC{el['j']}" if is_int(el.get("i")) and is_int(el.get("j")) else ptr


def label_back(m, el, ptr):
    return f"BP.{el['pc_id']}" if isinstance(el.get("pc_id"), str) and el["pc_id"] else ptr


def label_base(m, el, ptr):
    n = ec_num(el.get("ec_id"))
    return f"BASE.EC.{n}" if n is not None else ptr


def label_mrow(m, el, ptr):
    return el["pc_id"] if isinstance(el.get("pc_id"), str) and el["pc_id"] else ptr


# kind: the containers to try in order. The first is the c1v place. The last is the one merge.py fills for the record.
KINDS = {
    "pc": [("customer_requirements", "rows"), ("performance_criteria",)],
    "ec": [("engineering_characteristics", "rows"), ("engineering_characteristics",)],
    "mrow": [("relationship_matrix", "rows")],
    "pair": [("roof_correlations", "pairs")],
    "target": [("target_values", "rows"), ("architecture_targets",)],
    "back": [("competitive_benchmarks", "back_porch"), ("benchmarks", "performance_rows")],
    "base": [("competitive_benchmarks", "basement_competitors"), ("benchmarks", "engineering_rows")],
}
LABELS = {"pc": label_pc, "ec": label_ec, "mrow": label_mrow, "pair": label_pair, "target": label_target,
          "back": label_back, "base": label_base}
NAMES = {"pc": "customer requirement", "ec": "engineering characteristic", "mrow": "matrix row", "pair": "roof pair",
         "target": "target row", "back": "back porch row", "base": "basement row", "cell": "matrix cell"}
CONTAINER = {"mrow": "/relationship_matrix/rows", "back": "/competitive_benchmarks/back_porch",
             "base": "/competitive_benchmarks/basement_competitors"}


# ---------------------------------------------------------------- element tests, each returns None, SKIP or a problem

def describe(lo=0, hi=None, pat=None):
    if pat is not None:
        return f" matching {pat.pattern}"
    return f" of {lo} to {hi} characters" if hi is not None else (f" of at least {lo} characters" if lo else "")


def t_str(field, lo=0, hi=None, pat=None):
    def test(el, m):
        if not is_str(el.get(field), lo, hi, pat):
            return f"field {field} must be a string{describe(lo, hi, pat)}"
    return test


def t_num(field, lo, hi):
    def test(el, m):
        v = el.get(field)
        if not is_num(v) or v < lo or v > hi:
            return f"field {field} must be a number from {lo} to {hi}"
    return test


def t_int(field, lo, hi):
    def test(el, m):
        if not is_int(el.get(field), lo, hi):
            return f"field {field} must be an integer from {lo} to {hi}"
    return test


def t_enum(field, values):
    def test(el, m):
        if el.get(field) not in values or not isinstance(el.get(field), str):
            return f"field {field} must be one of {', '.join(values)}"
    return test


def t_nfr_refs(el, m):
    v = el.get("nfr_refs")
    if not (isinstance(v, list) and v and all(is_str(x, pat=NFR_REF) for x in v)):
        return "field nfr_refs must be a list of at least 1 reference matching NFR.NN"


def t_derivation(el, m):
    d = el.get("derivation")
    if not isinstance(d, dict):
        return "field derivation is required"
    if d.get("kind") == "decision-node":
        for f in ("decision_node_id", "property_path"):
            if not is_str(d.get(f), 1):
                return f"derivation.{f} must be a non-empty string"
        return None
    if d.get("kind") == "constant":
        return None if isinstance(d.get("constant_name"), str) else "derivation.constant_name must be a string"
    return "derivation.kind must be decision-node or constant"


def t_constant_name(el, m):
    d = el.get("derivation")
    if isinstance(d, dict) and d.get("kind") == "constant" and not is_str(d.get("constant_name"), pat=UPPER_SNAKE):
        return "derivation.constant_name must match [A-Z][A-Z0-9_]+"


def t_cell_value(el, m):
    if not (is_int(el.get("value")) and el["value"] in (-2, -1, 0, 1, 2)):
        return "field value must be one of -2, -1, 0, 1, 2"


def t_matrix_row(el, m):
    if not is_str(el.get("pc_id"), pat=PC_ID):
        return "field pc_id must match PC.N"
    cells = el.get("cells")
    if not isinstance(cells, dict):
        return "field cells must be an object that maps EC<n> to a value"
    bad = [k for k in cells if not EC_KEY.fullmatch(k)]
    return f"cell keys {', '.join(bad)} do not match EC<n>" if bad else None


def t_pair_i_j(el, m):
    if not (is_int(el.get("i"), 1, 99) and is_int(el.get("j"), 1, 99)):
        return "fields i and j must be integers from 1 to 99"


def t_pair_order(el, m):
    if not (is_int(el.get("i")) and is_int(el.get("j"))):
        return SKIP
    if el["i"] >= el["j"]:
        return f"i must be below j, got i={el['i']} and j={el['j']}"


def t_pair_consistent(el, m):
    out, judged = [], False
    if isinstance(el.get("pair_key"), str) and is_int(el.get("i")) and is_int(el.get("j")):
        judged = True
        if el["pair_key"] != f"EC{int(el['i'])}_EC{int(el['j'])}":
            out.append("pair_key does not match i and j")
    if el.get("symbol") in SYMBOLS and is_int(el.get("integer_value")):
        judged = True
        if SYMBOLS[el["symbol"]] != el["integer_value"]:
            out.append("integer_value does not map to symbol")
    return "; ".join(out) if out else (None if judged else SKIP)


def t_pair_on_axis(el, m):
    axis = get(m.d, "roof_correlations", "ec_axis") if m else None
    if not (is_int(el.get("i")) and is_int(el.get("j")) and isinstance(axis, list)):
        return SKIP
    if el["i"] not in axis or el["j"] not in axis:
        return "i or j is not on ec_axis"


def t_target(el, m):
    out = []
    if not is_int(el.get("ec_id"), 1, 99):
        out.append("field ec_id must be an integer from 1 to 99")
    if not is_str(el.get("unit"), 1):
        out.append("field unit must be a non-empty string")
    v = el.get("target")
    if not (is_num(v) or isinstance(v, str)):
        out.append("field target must be a number or a string")
    return "; ".join(out) or None


def t_constant_ref(el, m):
    if "constant_ref" not in el or not (el["constant_ref"] is None or is_str(el["constant_ref"], pat=UPPER_SNAKE)):
        return "field constant_ref must be null or match [A-Z][A-Z0-9_]+"


def t_back_row(el, m):
    out = []
    if not is_str(el.get("pc_id"), pat=PC_ID):
        out.append("field pc_id must match PC.N")
    out += [f"field {f} must be an integer from 1 to 5" for f in ("a_low", "a_high", "a_target") if not is_int(el.get(f), 1, 5)]
    r = el.get("competitor_ratings")
    if not (isinstance(r, dict) and all(is_str(k, pat=COMP_ID) and is_int(v, 1, 5) for k, v in r.items())):
        out.append("field competitor_ratings must map C.N to an integer from 1 to 5")
    if not is_str(el.get("rationale"), 10):
        out.append("field rationale must be a string of at least 10 characters")
    return "; ".join(out) or None


def t_back_order(el, m):
    if not all(is_int(el.get(f)) for f in ("a_low", "a_high", "a_target")):
        return SKIP
    if el["a_low"] > el["a_high"]:
        return f"a_low {el['a_low']} is above a_high {el['a_high']}"
    if not el["a_low"] <= el["a_target"] <= el["a_high"]:
        return f"a_target {el['a_target']} is outside {el['a_low']} to {el['a_high']}"


def t_base_row(el, m):
    out = []
    if not is_int(el.get("ec_id"), 1, 99):
        out.append("field ec_id must be an integer from 1 to 99")
    v = el.get("competitor_values")
    if not (isinstance(v, dict) and all(is_str(k, pat=COMP_ID) and is_str(x, 1) for k, x in v.items())):
        out.append("field competitor_values must map C.N to a non-empty string")
    return "; ".join(out) or None


def t_cell_explained(el, m):
    if nonzero(el.get("value")) and not is_str(el.get("rationale"), 1):
        return "a nonzero cell needs a rationale"


def t_importance(el, m):
    v = el.get("importance")
    if not (isinstance(v, dict) and all(is_num(v.get(k)) for k in ("positive", "negative", "total"))):
        return "field importance must hold the numbers positive, negative and total"


def t_importance_sum(el, m):
    v = el.get("importance")
    if not (isinstance(v, dict) and all(is_num(v.get(k)) for k in ("positive", "negative", "total"))):
        return SKIP
    if abs(v["positive"] + v["negative"] - v["total"]) > 1e-9 * max(1.0, abs(v["total"])):
        return "importance positive plus negative does not equal total"


def t_filled(el, m):
    v = el.get("competitor_values")
    if not isinstance(v, dict):
        return "field competitor_values is missing"
    gaps = [c for c in (m.comp_ids if m else []) if not is_str(v.get(c), 1) or v[c].strip() in ("", "0")]
    return f"competitors {', '.join(gaps)} have no value or N/A" if gaps else None


ELEMENT = {}  # rule id: (kind, test, solo). A solo test needs only the element, so apply can run it on a record body.


def el_rule(rid, kind, test, solo=True):
    ELEMENT[rid] = (kind, test, solo)


# Phase 1, customer requirements.
el_rule("HOQ.R010", "pc", t_str("pc_id", pat=PC_ID))
el_rule("HOQ.R011", "pc", t_str("full_attribute", 10))
el_rule("HOQ.R012", "pc", t_str("short_name", 2, 40))
el_rule("HOQ.R013", "pc", t_num("relative_importance", 0, 1))
el_rule("HOQ.R014", "pc", t_enum("direction_of_change", ARROWS))
el_rule("HOQ.R015", "pc", t_nfr_refs)
el_rule("HOQ.R016", "pc", t_str("derivation_note", 10))
# Phase 2, engineering characteristics.
el_rule("HOQ.R022", "ec", t_int("ec_id", 1, 99))
el_rule("HOQ.R023", "ec", t_str("name", 2, 60))
el_rule("HOQ.R024", "ec", t_str("unit", 1))
el_rule("HOQ.R025", "ec", t_enum("direction_of_change", ARROWS))
el_rule("HOQ.R026", "ec", t_derivation)
el_rule("HOQ.R027", "ec", t_constant_name)
# Phase 3, relationship matrix.
el_rule("HOQ.R030", "cell", t_cell_value)
el_rule("HOQ.R031", "mrow", t_matrix_row)
# Phase 4, roof.
el_rule("HOQ.R043", "pair", t_str("pair_key", pat=PAIR_KEY))
el_rule("HOQ.R044", "pair", t_pair_i_j)
el_rule("HOQ.R045", "pair", t_enum("symbol", tuple(SYMBOLS)))
el_rule("HOQ.R046", "pair", t_int("integer_value", -2, 2))
el_rule("HOQ.R047", "pair", t_str("rationale", 10))
el_rule("HOQ.R048", "pair", t_pair_order)
el_rule("HOQ.R049", "pair", t_pair_consistent)
el_rule("HOQ.R051", "pair", t_pair_on_axis, solo=False)
# Phase 5, targets.
el_rule("HOQ.R055", "target", t_target)
el_rule("HOQ.R056", "target", t_str("external_threshold", 1))
el_rule("HOQ.R057", "target", t_int("technical_difficulty", 1, 5))
el_rule("HOQ.R058", "target", t_int("estimated_cost", 1, 5))
el_rule("HOQ.R059", "target", t_constant_ref)
el_rule("HOQ.R060", "target", t_str("derivation_note", 5))
# Phase 6, benchmarks.
el_rule("HOQ.R063", "back", t_back_row)
el_rule("HOQ.R064", "back", t_back_order)
el_rule("HOQ.R065", "base", t_base_row)
# Method note rules.
el_rule("HOQ.R101", "cell", t_cell_explained)
el_rule("HOQ.R103", "ec", t_importance)
el_rule("HOQ.R104", "ec", t_importance_sum)
el_rule("HOQ.R106", "base", t_filled, solo=False)


def run_element_rule(m, rid):
    kind, test, _ = ELEMENT[rid]
    items = m.cells if kind == "cell" else m.elems[kind]
    if not items and kind in CONTAINER and m.ptr.get(kind) is None:
        return [CONTAINER[kind]]
    failing, judged = [], 0
    for label, el in items:
        res = test(el, m)
        if res is SKIP:
            continue
        judged += 1
        if res:
            failing.append(label)
    if items and not judged:
        raise NotRun(f"no {NAMES[kind]} holds the fields this rule compares")
    return SC.uniq(failing)


def duplicates(items, key):
    count = {}
    for label, el in items:
        k = key(el)
        if k is not None:
            count[k] = count.get(k, 0) + 1
    return SC.uniq(label for label, el in items if key(el) is not None and count[key(el)] > 1)


def r020(m):
    return duplicates(m.elems["pc"], lambda el: el.get("pc_id") if isinstance(el.get("pc_id"), str) else None)


def r028(m):
    return duplicates(m.elems["ec"], lambda el: int(el["ec_id"]) if is_int(el.get("ec_id")) else None)


def r061(m):
    return duplicates(m.elems["target"], lambda el: ec_num(el.get("ec_id")))


def r052(m):
    pairs = m.elems["pair"]
    if pairs and not any(isinstance(el.get("pair_key"), str) for _, el in pairs):
        raise NotRun("no pair holds a pair_key")
    return duplicates(pairs, lambda el: el.get("pair_key") if isinstance(el.get("pair_key"), str) else None)


def matrix(m):
    rm = m.d.get("relationship_matrix")
    return rm if isinstance(rm, dict) else {}


def floor_pct(m):
    f = matrix(m).get("sparsity_floor_pct")
    return f if is_num(f) else 25


def r037(m):
    if m.rowset is None or m.eco is None:
        raise NotRun("the matrix has no pc_order or ec_order, see HOQ.R032")
    flagged = {ec_num(f.get("ec_id")) for f in matrix(m).get("flagged_ec_no_pc") or [] if isinstance(f, dict)}
    rows = set(m.rowset)
    hit = {n for (pc, n), v in m.val.items() if pc in rows and nonzero(v)}
    return [m.ec_label(n) for n in m.eco if n not in hit and n not in flagged]


def r038(m):
    if m.rowset is None or m.eco is None:
        raise NotRun("the matrix has no rows, pc_order or ec_order, see HOQ.R031 and HOQ.R032")
    cols = set(m.eco)
    hit = {pc for (pc, n), v in m.val.items() if n in cols and nonzero(v)}
    return [pc for pc in m.rowset if pc not in hit]


def r091(m):
    return engine_rule(m, "qfd_pc_latency_priority")


def r092(m):
    return engine_rule(m, "qfd_pc_security_priority")


def r093(m):
    return engine_rule(m, "qfd_pc_cost_priority")


def r099(m):
    names = {clean(el.get(k), 999).lower() for _, el in m.elems["pc"] for k in ("short_name", "full_attribute") if isinstance(el.get(k), str)}
    return [label for label, el in m.elems["ec"]
            if t_derivation(el, m) or (isinstance(el.get("name"), str) and clean(el["name"], 999).lower() in names)]


def r083(m):
    """Every PC and every EC row has at least one nonzero cell. Unlike HOQ.R037 and R038 it covers rows outside pc_order and ec_order."""
    hit = [(pc, n) for (pc, n), v in m.val.items() if nonzero(v)]
    rows, cols = {pc for pc, _ in hit}, {n for _, n in hit}
    return ([label for label, el in m.elems["pc"] if el.get("pc_id") not in rows]
            + [label for label, el in m.elems["ec"] if ec_num(el.get("ec_id")) not in cols])


def r084(m):
    """Each competitor has a rating on every PC, on the back porch row of that PC."""
    rated = {el.get("pc_id"): el.get("competitor_ratings") for _, el in m.elems["back"]}
    out = []
    for cid in m.comp_ids:
        for pc in sorted(m.pc_ids):
            r = rated.get(pc)
            if not (isinstance(r, dict) and is_int(r.get(cid), 1, 5)):
                out.append(cid)
    return SC.uniq(out)


def r088(m):
    """One entry per merge key: pc_id, ec_id, the matrix row pc_id, the cell (pc_id, ec_id), the sorted roof pair (i, j) and the competitor name."""
    rm = matrix(m)
    rows = [(el["pc_id"], el) for el in rm.get("rows") or [] if isinstance(el, dict) and isinstance(el.get("pc_id"), str)]
    cells = [(f"REL.{pc_key(r)}.EC.{ec_num(r.get('ec_id'))}", r) for r in rm.get("nonzero_cells") or []
             if isinstance(r, dict) and pc_key(r) is not None and ec_num(r.get("ec_id")) is not None]
    pairs = [(label, el) for label, el in m.elems["pair"] if is_int(el.get("i")) and is_int(el.get("j"))]
    comps = [(c.get("competitor_id") if isinstance(c.get("competitor_id"), str) else c["name"], c) for c in m.comps
             if isinstance(c.get("name"), str)]
    return SC.uniq(r020(m) + r028(m)
                   + duplicates(rows, lambda el: el["pc_id"])
                   + duplicates(cells, lambda r: (pc_key(r), ec_num(r.get("ec_id"))))
                   + duplicates(pairs, lambda el: (min(el["i"], el["j"]), max(el["i"], el["j"])))
                   + duplicates(comps, lambda c: c["name"]))


RECORD = {"HOQ.R020": r020, "HOQ.R028": r028, "HOQ.R037": r037, "HOQ.R038": r038, "HOQ.R052": r052, "HOQ.R061": r061,
          "HOQ.R083": r083, "HOQ.R084": r084, "HOQ.R088": r088,
          "HOQ.R091": r091, "HOQ.R092": r092, "HOQ.R093": r093, "HOQ.R099": r099}


# ---------------------------------------------------------------- the engine rules, m6-qfd.json

def engine_inputs(m):
    v = m.d.get("engine_inputs")
    return v if isinstance(v, dict) else {}


def tree_value(decision, inputs):
    """The value the engine's decision tree gives for the inputs. The first rule whose conditions all hold wins."""
    for rule in decision["function"]["rules"]:
        if "default" in rule:
            return rule["default"]["value"]
        ok = True
        for key, want in rule["if"].items():
            if key.endswith("_contains"):
                have = inputs.get(key[:-9])
                ok = ok and want in (have if isinstance(have, list) else [have])
            elif key.endswith("_in"):
                ok = ok and inputs.get(key[:-3]) in want
            else:
                ok = ok and inputs.get(key) == want
        if ok:
            return rule["value"]
    return None


def engine_key(decision):
    return re.search(r"customer_priorities\[(.+)\]", decision["target_field"]).group(1)


def engine_rule(m, decision_id):
    decision = next(d for d in m.engine["decisions"] if d["decision_id"] == decision_id)
    names = [i["name"] for i in decision["inputs"]]
    inputs = engine_inputs(m)
    missing = [n for n in names if inputs.get(n) is None]
    if missing:
        raise NotRun(f"engine_inputs lacks {', '.join(missing)}, which the engine file reads")
    key = engine_key(decision)
    have = (m.d.get("customer_priorities") or {}).get(key) if isinstance(m.d.get("customer_priorities"), dict) else None
    return [] if have == tree_value(decision, inputs) and have is not None else [key]


# ---------------------------------------------------------------- stage rules

STAGE_RULES = {}


def stage_rule(rid):
    def deco(fn):
        STAGE_RULES[rid] = fn
        return fn
    return deco


def at(*path):
    return "/" + "/".join(path)


def wrapper(m, key, rows_key=None):
    w = m.d.get(key)
    if not isinstance(w, dict):
        return [f"{at(key)} is not an object"]
    out = [at(key, "_phase")] if w.get("_phase") != PHASES[key] else []
    if rows_key and not (isinstance(w.get(rows_key), list) and w[rows_key]):
        out.append(at(key, rows_key))
    return out


def strings(m, parent, fields):
    p = get(m.d, *parent) if parent else m.d
    if not isinstance(p, dict):
        return [at(*parent) if parent else "(root)"]
    return [at(*parent, f) for f in fields if not isinstance(p.get(f), str)]


@stage_rule("HOQ.R001")
def r001(m):
    return [] if m.d.get("_schema") == "module-6.hoq.v1" else [at("_schema")]


@stage_rule("HOQ.R002")
def r002(m):
    return strings(m, (), ("_output_path",))


@stage_rule("HOQ.R003")
def r003(m):
    return strings(m, ("_upstream_refs",), ("nfrs", "constants", "decision_network", "kb_8_atlas_root"))


@stage_rule("HOQ.R004")
def r004(m):
    return [] if is_str(m.d.get("_winning_concept"), 1) else [at("_winning_concept")]


@stage_rule("HOQ.R005")
def r005(m):
    return strings(m, (), ("produced_at", "produced_by", "system_name"))


@stage_rule("HOQ.R006")
def r006(m):
    return strings(m, ("metadata",), ("project_title", "developed_by", "last_updated"))


@stage_rule("HOQ.R007")
def r007(m):
    return [at(k) for k in PHASES if not isinstance(m.d.get(k), dict)]


@stage_rule("HOQ.R008")
def r008(m):
    rows = m.d.get("competitor_pain_fulfillment")
    if rows is None:
        return []  # optional in hoq.v1
    if not isinstance(rows, list):
        return [at("competitor_pain_fulfillment")]
    out = []
    for i, r in enumerate(rows):
        r = r if isinstance(r, dict) else {}
        sc = r.get("scores")
        ok = (is_str(r.get("pain_id"), 1, 20, PAIN_ID) and is_num(r.get("pain_weight")) and 0 <= r["pain_weight"] <= 10
              and isinstance(sc, dict) and all(is_str(k, pat=PAIN_COMP) and is_int(v, 1, 10) for k, v in sc.items())
              and is_int(r.get("proposed_product_score"), 1, 10) and is_str(r.get("proposed_product_advantage"), 20, 500))
        if not ok:
            out.append(at("competitor_pain_fulfillment", str(i)))
    return out


@stage_rule("HOQ.R009")
def r009(m):
    return wrapper(m, "customer_requirements", "rows")


@stage_rule("HOQ.R017")
def r017(m):
    w = get(m.d, "customer_requirements", "weights_check")
    if not isinstance(w, dict):
        return [at("customer_requirements", "weights_check")]
    base = ("customer_requirements", "weights_check")
    out = [at(*base, "sum")] if not is_num(w.get("sum")) else []
    out += [at(*base, "passes")] if not isinstance(w.get("passes"), bool) else []
    out += [at(*base, "tolerance")] if "tolerance" in w and not is_num(w["tolerance"]) else []
    out += [at(*base, "note")] if "note" in w and not isinstance(w["note"], str) else []
    return out


def weight_problems(m, tol):
    rows = m.elems["pc"]
    if not rows:
        raise NotRun("no customer requirement rows, see HOQ.R009")
    out = [f"{label}: no relative_importance, so the sum does not cover every row" for label, el in rows
           if not is_num(el.get("relative_importance"))]
    total = sum(el["relative_importance"] for _, el in rows if is_num(el.get("relative_importance")))
    if abs(total - 1.0) > tol:
        out.append(f"{at('customer_requirements', 'rows')}: sum {total:.4f}, tolerance {tol}")
    return out


@stage_rule("HOQ.R018")
def r018(m):
    w = get(m.d, "customer_requirements", "weights_check")
    return weight_problems(m, w["tolerance"] if isinstance(w, dict) and is_num(w.get("tolerance")) else 1e-3)


@stage_rule("HOQ.R085")
def r085(m):
    return weight_problems(m, 1e-3)  # the row says hoq.v1 uses 0.001 and that it wins, so the declared tolerance cannot widen it


@stage_rule("HOQ.R019")
def r019(m):
    w = get(m.d, "customer_requirements", "weights_check")
    if not (isinstance(w, dict) and is_num(w.get("sum"))):
        raise NotRun("weights_check.sum is missing, see HOQ.R017")
    total = sum(el["relative_importance"] for _, el in m.elems["pc"] if is_num(el.get("relative_importance")))
    return [] if abs(w["sum"] - total) <= 1e-9 else [f"declared {w['sum']}, computed {total}"]


@stage_rule("HOQ.R021")
def r021(m):
    return wrapper(m, "engineering_characteristics", "rows")


@stage_rule("HOQ.R029")
def r029(m):
    return wrapper(m, "relationship_matrix")


@stage_rule("HOQ.R032")
def r032(m):
    rm = matrix(m)
    out = []
    po, eo = rm.get("pc_order"), rm.get("ec_order")
    if not (isinstance(po, list) and po and all(is_str(p, pat=PC_ID) for p in po) and len(set(po)) == len(po)):
        out.append(at("relationship_matrix", "pc_order"))
    if not (isinstance(eo, list) and eo and all(is_int(e, 1, 99) for e in eo) and len(set(eo)) == len(eo)):
        out.append(at("relationship_matrix", "ec_order"))
    return out


@stage_rule("HOQ.R033")
def r033(m):
    f = matrix(m).get("sparsity_floor_pct")  # default 25 when absent
    return [] if f is None or (is_num(f) and 0 <= f <= 100) else [at("relationship_matrix", "sparsity_floor_pct")]


@stage_rule("HOQ.R034")
def r034(m):
    f = matrix(m).get("flagged_ec_no_pc")  # default [] when absent
    if f is None:
        return []
    if not isinstance(f, list):
        return [at("relationship_matrix", "flagged_ec_no_pc")]
    return [at("relationship_matrix", "flagged_ec_no_pc", str(i)) for i, x in enumerate(f)
            if not (isinstance(x, dict) and is_int(x.get("ec_id"), 1, 99) and is_str(x.get("rationale"), 10))]


@stage_rule("HOQ.R035")
def r035(m):
    s = matrix(m).get("stats")
    base = ("relationship_matrix", "stats")
    if not isinstance(s, dict):
        return [at(*base)]
    out = [at(*base, k) for k in ("total_cells", "nonzero_cells") if not (is_int(s.get(k)) and s[k] >= 0)]
    out += [at(*base, "sparsity_pct")] if not is_num(s.get("sparsity_pct")) else []
    out += [at(*base, "meets_sparsity_threshold")] if not isinstance(s.get("meets_sparsity_threshold"), bool) else []
    out += [at(*base, "rows_without_nonzero")] if not (isinstance(s.get("rows_without_nonzero"), list) and all(isinstance(x, str) for x in s["rows_without_nonzero"])) else []
    out += [at(*base, "cols_without_nonzero")] if not (isinstance(s.get("cols_without_nonzero"), list) and all(is_int(x) for x in s["cols_without_nonzero"])) else []
    return out


@stage_rule("HOQ.R036")
def r036(m):
    rows, po = matrix(m).get("rows"), matrix(m).get("pc_order")
    if not (isinstance(rows, list) and isinstance(po, list)):
        raise NotRun("rows or pc_order is missing, see HOQ.R031 and HOQ.R032")
    out = [at("relationship_matrix", "rows") + f" has {len(rows)} entries, pc_order has {len(po)}"] if len(rows) != len(po) else []
    out += [f"{r.get('pc_id') if isinstance(r, dict) else r} is not in pc_order" for r in rows
            if not (isinstance(r, dict) and r.get("pc_id") in po)]
    return out


def computed_stats(m):
    if m.rowset is None or m.eco is None:
        raise NotRun("the matrix has no rows, pc_order or ec_order, see HOQ.R031 and HOQ.R032")
    total = len(m.rowset) * len(m.eco)
    rows, cols = set(m.rowset), set(m.eco)
    nz = sum(1 for (pc, n), v in m.val.items() if pc in rows and n in cols and nonzero(v))
    return total, nz


def declared_stats(m, *keys):
    s = matrix(m).get("stats")
    if not (isinstance(s, dict) and all(k in s for k in keys) and all(is_num(s[k]) or isinstance(s[k], bool) for k in keys)):
        raise NotRun("stats is missing or incomplete, see HOQ.R035")
    return s


@stage_rule("HOQ.R039")
def r039(m):
    s = declared_stats(m, "total_cells", "nonzero_cells", "sparsity_pct")
    total, nz = computed_stats(m)
    pct = 0 if total == 0 else (1 - nz / total) * 100
    out = [at("relationship_matrix", "stats", k) + f": declared {s[k]}, computed {c}"
           for k, c in (("total_cells", total), ("nonzero_cells", nz)) if s[k] != c]
    if abs(s["sparsity_pct"] - pct) > 0.5:
        out.append(at("relationship_matrix", "stats", "sparsity_pct") + f": declared {s['sparsity_pct']}, computed {pct:.2f}")
    return out


@stage_rule("HOQ.R040")
def r040(m):
    s = declared_stats(m, "meets_sparsity_threshold")
    total, nz = computed_stats(m)
    meets = nz / max(1, total) >= floor_pct(m) / 100
    return [] if s["meets_sparsity_threshold"] == meets else [
        at("relationship_matrix", "stats", "meets_sparsity_threshold") + f": declared {s['meets_sparsity_threshold']}, computed {meets}"]


@stage_rule("HOQ.R041")
def r041(m):
    return wrapper(m, "roof_correlations")


@stage_rule("HOQ.R042")
def r042(m):
    a = get(m.d, "roof_correlations", "ec_axis")
    return [] if isinstance(a, list) and len(a) >= 2 and all(is_int(e, 1, 99) for e in a) else [at("roof_correlations", "ec_axis")]


@stage_rule("HOQ.R050")
def r050(m):
    s = get(m.d, "roof_correlations", "stats")
    base = ("roof_correlations", "stats")
    if not isinstance(s, dict):
        return [at(*base)]
    out = [at(*base, k) for k in ("total_lower_triangle_pairs", "nonzero_pairs") if not (is_int(s.get(k)) and s[k] >= 0)]
    out += [at(*base, "nonzero_pct")] if not is_num(s.get("nonzero_pct")) else []
    t = s.get("tradeoffs_flagged_for_design_targets")  # default [] when absent
    if t is not None and not (isinstance(t, list) and all(is_str(x, pat=PAIR_KEY) for x in t)):
        out.append(at(*base, "tradeoffs_flagged_for_design_targets"))
    return out


def roof_numbers(m):
    axis = get(m.d, "roof_correlations", "ec_axis")
    if not (isinstance(axis, list) and all(is_int(e) for e in axis)):
        raise NotRun("ec_axis is missing, see HOQ.R042")
    n = len(axis)
    nz = sum(1 for _, el in m.elems["pair"] if is_int(el.get("integer_value")) and el["integer_value"] != 0)
    return n * (n - 1) // 2, nz


@stage_rule("HOQ.R053")
def r053(m):
    s = get(m.d, "roof_correlations", "stats")
    if not (isinstance(s, dict) and all(is_num(s.get(k)) for k in ("total_lower_triangle_pairs", "nonzero_pairs", "nonzero_pct"))):
        raise NotRun("roof stats is missing or incomplete, see HOQ.R050")
    total, nz = roof_numbers(m)
    pct = 0 if total == 0 else nz / total * 100
    base = ("roof_correlations", "stats")
    out = [at(*base, k) + f": declared {s[k]}, computed {c}" for k, c in (("total_lower_triangle_pairs", total), ("nonzero_pairs", nz)) if s[k] != c]
    if abs(s["nonzero_pct"] - pct) > 0.5:
        out.append(at(*base, "nonzero_pct") + f": declared {s['nonzero_pct']}, computed {pct:.2f}")
    return out


@stage_rule("HOQ.R054")
def r054(m):
    return wrapper(m, "target_values", "rows")


@stage_rule("HOQ.R062")
def r062(m):
    c = get(m.d, "competitive_benchmarks", "competitors")
    base = ("competitive_benchmarks", "competitors")
    if not isinstance(c, list):
        return [at(*base)]
    out = [at(*base) + f" has {len(c)} entries, at least 2 are needed"] if len(c) < 2 else []
    out += [at(*base, str(i)) for i, x in enumerate(c) if not (
        isinstance(x, dict) and is_str(x.get("competitor_id"), pat=COMP_ID) and is_str(x.get("name"), 1)
        and "atlas_entry_ref" in x and (x["atlas_entry_ref"] is None or isinstance(x["atlas_entry_ref"], str)))]
    return out


@stage_rule("HOQ.R066")
def r066(m):
    out = wrapper(m, "competitive_benchmarks")
    w = m.d.get("competitive_benchmarks")
    if isinstance(w, dict):
        out += [at("competitive_benchmarks", k) for k in ("back_porch", "basement_competitors") if not (isinstance(w.get(k), list) and w[k])]
    return out


@stage_rule("HOQ.R067")
def r067(m):
    if not isinstance(get(m.d, "competitive_benchmarks", "competitors"), list):
        raise NotRun("no competitors list, see HOQ.R062")
    out = [f"{c} is used by more than one competitor" for c in SC.uniq(i for i in m.comp_ids if m.comp_ids.count(i) > 1)]
    known = set(m.comp_ids)
    for label, el in m.elems["back"]:
        out += [f"{label} rates unknown competitor {c}" for c in (el.get("competitor_ratings") or {}) if c not in known] \
            if isinstance(el.get("competitor_ratings"), dict) else []
    for label, el in m.elems["base"]:
        out += [f"{label} cites unknown competitor {c}" for c in (el.get("competitor_values") or {}) if c not in known] \
            if isinstance(el.get("competitor_values"), dict) else []
    return out


@stage_rule("HOQ.R068")
def r068(m):
    if not m.elems["pc"] or not m.elems["ec"]:
        raise NotRun("no customer requirement or engineering characteristic rows, see HOQ.R009 and HOQ.R021")
    rm = matrix(m)
    out = [f"pc_order {p} is not a customer requirement" for p in rm.get("pc_order") or [] if isinstance(p, str) and p not in m.pc_ids]
    out += [f"ec_order EC.{e} is not an engineering characteristic" for e in rm.get("ec_order") or [] if is_int(e) and e not in m.ec_ids]
    out += [f"ec_axis EC.{e} is not an engineering characteristic" for e in get(m.d, "roof_correlations", "ec_axis") or [] if is_int(e) and e not in m.ec_ids] \
        if isinstance(get(m.d, "roof_correlations", "ec_axis"), list) else []
    out += [f"{label} cites an unknown EC" for label, el in m.elems["target"] if ec_num(el.get("ec_id")) not in m.ec_ids and ec_num(el.get("ec_id")) is not None]
    out += [f"{label} cites an unknown EC" for label, el in m.elems["base"] if ec_num(el.get("ec_id")) not in m.ec_ids and ec_num(el.get("ec_id")) is not None]
    out += [f"{label} cites an unknown PC" for label, el in m.elems["back"] if isinstance(el.get("pc_id"), str) and el["pc_id"] not in m.pc_ids]
    return out


def coverage(m, kind, blocker):
    if not m.elems["ec"]:
        raise NotRun("no engineering characteristic rows, see HOQ.R021")
    if m.ptr[kind] is None:
        raise NotRun(f"no {kind} rows, see {blocker}")
    have = {ec_num(el.get("ec_id")) for _, el in m.elems[kind]}
    return [f"{m.ec_label(n)} has no row" for n in sorted(m.ec_ids) if n not in have]


@stage_rule("HOQ.R069")
def r069(m):
    return coverage(m, "target", "HOQ.R054")


@stage_rule("HOQ.R070")
def r070(m):
    return coverage(m, "base", "HOQ.R066")


@stage_rule("HOQ.R073")
def r073(m):
    u = m.d.get("_upstream_refs")
    u = u if isinstance(u, dict) else {}
    return [at("_upstream_refs", k) for k in ("nfrs", "constants", "decision_network", "kb_8_atlas_root") if not is_str(u.get(k), 1)]


@stage_rule("HOQ.R090")
def r090(m):
    cp = m.d.get("customer_priorities")
    if not isinstance(cp, dict):
        return [at("customer_priorities")]
    out = []
    for decision in m.engine["decisions"]:
        lo, hi = map(int, re.search(r"priority_(\d)to(\d)", decision["function"]["rules"][0]["units"]).groups())
        if not is_int(cp.get(engine_key(decision)), lo, hi):
            out.append(at("customer_priorities", engine_key(decision)))
    return out


# Method note rules. The source docs name no field, so the fields are the ones the design already holds.

def score_columns(m):
    return ["a_low", "a_high", "a_target"] + list(m.comp_ids)


def scores(m):
    v = get(m.d, "competitive_benchmarks", "weighted_performance_score")
    return v if v is not None else get(m.d, "benchmarks", "weighted_performance_score")


@stage_rule("HOQ.R095")
def r095(m):
    s = scores(m)
    if not isinstance(s, dict):
        return ["weighted_performance_score is " + ("null" if s is None else "not an object of column scores")]
    return [f"weighted_performance_score has no number for {c}" for c in score_columns(m) if not is_num(s.get(c))]


@stage_rule("HOQ.R096")
def r096(m):
    rated = {el.get("pc_id"): el.get("competitor_ratings") for _, el in m.elems["back"]}
    out, full = [], 0
    for c in m.comp_ids:
        gaps = [pc for pc in sorted(m.pc_ids) if not (isinstance(rated.get(pc), dict) and is_int(rated[pc].get(c)))]
        out += [f"{c} is not rated on {pc}" for pc in gaps]
        full += 0 if gaps or not m.pc_ids else 1
    if full < 2:
        out.append(f"{full} competitors are rated on every performance criterion, at least 2 are needed")
    return out


@stage_rule("HOQ.R097")
def r097(m):
    for _, el in m.elems["back"]:
        r = el.get("competitor_ratings")
        if is_int(el.get("a_target")) and isinstance(r, dict) and any(is_int(v) and v > el["a_target"] for v in r.values()):
            return []
    return ["no back porch row has a competitor rating above a_target"]


@stage_rule("HOQ.R098")
def r098(m):
    n = sum(1 for _, el in m.elems["back"] if is_int(el.get("a_low")) and is_int(el.get("a_high")))
    return [] if n >= 3 else [f"{n} back porch rows hold a_low and a_high, 3 are needed to name the 3 largest gaps"]


@stage_rule("HOQ.R100")
def r100(m):
    total, nz = computed_stats(m)
    return [] if total and (total - nz) * 2 > total else [f"{total - nz} of {total} cells are zero, more than half are needed"]


@stage_rule("HOQ.R102")
def r102(m):
    total, nz = roof_numbers(m)
    pct = 0 if total == 0 else nz / total * 100
    out = [] if 10 <= pct <= 15 else [f"{nz} of {total} roof pairs hold a nonzero integer_value, {pct:.1f} percent, outside 10 to 15"]
    out += [label for label, el in m.elems["pair"] if is_int(el.get("integer_value")) and el["integer_value"] != 0 and not is_str(el.get("rationale"), 1)]
    return out


@stage_rule("HOQ.R108")
def r108(m):
    r = m.d.get("reevaluation")
    if not isinstance(r, dict):
        return [at("reevaluation")]
    out = [] if is_str(r.get("reason"), 1) or (isinstance(r.get("changes"), list) and r["changes"]) else [at("reevaluation", "reason")]
    ch = r.get("changes")
    if ch is not None and not isinstance(ch, list):
        return out + [at("reevaluation", "changes")]
    for i, c in enumerate(ch or []):
        if not (isinstance(c, dict) and "old_value" in c and "new_value" in c and is_str(c.get("reason"), 1)):
            out.append(at("reevaluation", "changes", str(i)))
    return out


def difficulty(m, n):
    for _, el in m.elems["ec"]:
        if ec_num(el.get("ec_id")) == n and is_int(el.get("technical_difficulty")):
            return int(el["technical_difficulty"])
    found = [int(el["technical_difficulty"]) for _, el in m.elems["target"] if ec_num(el.get("ec_id")) == n and is_int(el.get("technical_difficulty"))]
    return max(found) if found else None


@stage_rule("HOQ.R111")
def r111(m):
    level = {n: difficulty(m, n) for n in m.ec_ids}
    level = {n: v for n, v in level.items() if v is not None}
    if not level:
        raise NotRun("no engineering characteristic has a technical_difficulty")
    cut = sorted(level.values(), reverse=True)[:3][-1]
    hardest = sorted(n for n, v in level.items() if v >= cut)
    scenes = [s for s in (m.d.get("contingencies") if isinstance(m.d.get("contingencies"), list) else [])
              if isinstance(s, dict) and isinstance(s.get("ec_ids"), list) and s["ec_ids"]]
    covered = {ec_num(e) for s in scenes for e in s["ec_ids"]}
    out = [f"{m.ec_label(n)} is among the hardest and no scenario names it" for n in hardest if n not in covered]
    if len(scenes) < 2:
        out.append(f"{len(scenes)} scenarios trace their impacts, at least 2 are needed")
    return out


@stage_rule("HOQ.R112")
def r112(m):
    s = scores(m)
    s = s if isinstance(s, dict) else {}
    out = [] if is_num(s.get("a_target")) else ["weighted_performance_score has no number for a_target"]
    if not any(is_num(s.get(c)) for c in m.comp_ids):
        out.append("no competitor has a weighted_performance_score to compare with a_target")
    return out


@stage_rule("HOQ.R114")
def r114(m):
    if m.up is None:
        raise NotRun(f"check needs --upstream {UP_STAGE}=<copy>")
    ids = set()
    for rows in (get(m.up, "m6_handoff", "nfr_inputs"), m.up.get("requirement_allocations")):
        ids |= {r["id"] for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)} if isinstance(rows, list) else set()
    if not ids:
        raise NotRun("the upstream copy lists no requirement ids")
    return [f"{label}: {ref} is not in the requirements of {UP_STAGE}" for label, el in m.elems["pc"]
            for ref in (el.get("nfr_refs") if isinstance(el.get("nfr_refs"), list) else []) if not (isinstance(ref, str) and ref in ids)]


AGGREGATE = "HOQ.R071"  # hoqV1Schema.parse and the cross-phase check: evaluated in contract_check, after the rules it reads
SCHEMA_RULES = [f"HOQ.R{n:03d}" for n in range(1, 71)]


def cells_outside_ec_order(m):
    rm = matrix(m)
    eo = rm.get("ec_order")
    if not isinstance(eo, list):
        return []
    return [label for label, el in m.cells if ec_num(el.get("ec_id")) is not None and ec_num(el["ec_id"]) not in eo]


# ---------------------------------------------------------------- the contract commands

def all_rules():
    return sorted(set(ELEMENT) | set(RECORD) | set(STAGE_RULES) | {AGGREGATE})


def evaluate(m, rid):
    """(class, failures) of one rule. Raises NotRun when it cannot be judged."""
    if rid in ELEMENT:
        return "record", run_element_rule(m, rid)
    if rid in RECORD:
        return "record", RECORD[rid](m)
    return "stage", STAGE_RULES[rid](m)


def contract_check(args, report):
    d = SC.one_doc(args.docs, COPY_FILE)
    if not isinstance(d, dict):
        raise SC.BadInput("the house of quality file is not a JSON object")
    up = None
    if UP_STAGE in args.upstream:
        up = SC.one_doc(SC.copy_docs(args.upstream[UP_STAGE]), UP_FILE)
        if not isinstance(up, dict):
            raise SC.BadInput(f"the {UP_STAGE} file is not a JSON object")
    try:
        engine = json.loads(ENGINE_FILE.read_text())
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned engine file {ENGINE_FILE.name} cannot be read: {e}")
    report.source(ENGINE_SOURCE, C1V_COMMIT, SC.sha256_bytes(ENGINE_FILE))
    m = Model(d, report.changed, up, engine)
    outcome = {}
    try:
        for rid in all_rules():
            row = rid
            if rid == AGGREGATE:
                bad = [r for r in SCHEMA_RULES if outcome.get(r) != "pass"]
                extra = cells_outside_ec_order(m)
                report.rule(rid, row, "stage", ([f"hoqV1Schema.parse and the cross-phase check fail: {len(bad)} of {len(SCHEMA_RULES)} rules do not pass, first {bad[0]}"] if bad else [])
                            + [f"{c} is outside ec_order" for c in extra])
                continue
            cls = RULE_CLASS[rid]
            try:
                _, failing = evaluate(m, rid)
            except NotRun as e:
                outcome[rid] = "not_run"
                report.not_run(rid, row, cls, str(e))
                continue
            outcome[rid] = "fail" if failing else "pass"
            if cls == "record":
                report.per_record(rid, row, failing)
            else:
                report.rule(rid, row, "stage", failing)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise SC.BadInput(f"the copy has a shape the checks cannot read: {type(e).__name__} {e}")


# apply

STAT_TYPES = {  # the field of a stats or weights_check object a WGT or MSTAT record sets: (test, words)
    "sum": (is_num, "a number"), "passes": (lambda v: isinstance(v, bool), "true or false"), "tolerance": (is_num, "a number"),
    "total_cells": (lambda v: is_int(v, 0), "an integer of 0 or more"), "nonzero_cells": (lambda v: is_int(v, 0), "an integer of 0 or more"),
    "sparsity_pct": (is_num, "a number"), "meets_sparsity_threshold": (lambda v: isinstance(v, bool), "true or false"),
    "rows_without_nonzero": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "a list of strings"),
    "cols_without_nonzero": (lambda v: isinstance(v, list) and all(is_int(x) for x in v), "a list of integers"),
    "total_lower_triangle_pairs": (lambda v: is_int(v, 0), "an integer of 0 or more"), "nonzero_pairs": (lambda v: is_int(v, 0), "an integer of 0 or more"),
    "nonzero_pct": (is_num, "a number"),
    "tradeoffs_flagged_for_design_targets": (lambda v: isinstance(v, list) and all(is_str(x, pat=PAIR_KEY) for x in v), "a list of EC pair keys"),
}
ID_FORMS = (("pc", rx(r"PC\.(\d+)")), ("ec", rx(r"(?:EC\.)?(\d+)")), ("cell", rx(r"REL\.(PC\.\d+)\.EC\.(\d+)")),
            ("target", rx(r"TGT\.(DN\.\d+)\.EC\.(\d+)")), ("target_ec", rx(r"TGT\.EC\.(\d+)")),
            ("base", rx(r"BASE\.EC\.(\d+)")), ("back", rx(r"BP\.(PC\.\d+)")),
            ("weights", rx(r"WGT\.(sum|passes|tolerance)")),
            ("stats", rx(r"MSTAT\.(total_cells|nonzero_cells|sparsity_pct|meets_sparsity_threshold|rows_without_nonzero|cols_without_nonzero)")),
            ("order", rx(r"ORDER\.EC\.(\d+)|ORDER\.(PC\.\d+)|RAXIS\.EC\.(\d+)")), ("row", rx(r"ROW\.(PC\.\d+)")),
            ("pair", rx(r"ROOF\.(EC\d{1,2}_EC\d{1,2})")),
            ("roof_stat", rx(r"RSTAT\.(total_lower_triangle_pairs|nonzero_pairs|nonzero_pct|tradeoffs_flagged_for_design_targets)")),
            ("interpretation", rx(r"INT-\d+")))
ELEMENT_KIND = {"pc": "pc", "ec": "ec", "cell": "cell", "target": "target", "target_ec": "target", "base": "base", "back": "back",
                "row": "mrow", "pair": "pair"}
ID_WORDS = ("PC.n, EC.n, n, REL.PC.n.EC.n, TGT.DN.n.EC.n, TGT.EC.n, BASE.EC.n, BP.PC.n, WGT.field, MSTAT.field, "
            "ORDER.EC.n, ORDER.PC.n, ROW.PC.n, RAXIS.EC.n, ROOF.EC<i>_EC<j>, RSTAT.field, INT-n")


def record_kind(rid):
    for kind, pat in ID_FORMS:
        mm = pat.fullmatch(rid)
        if mm:
            return kind, mm.groups()
    return None, ()


def element_of(kind, rid, groups, body):
    """The record body as the element the rules judge. merge.py fills the id field of a PC, EC, target row, basement row
    and back porch row from the record ID. A relationship or a decision node target carries its own keys."""
    if kind == "pc":
        return {**body, "pc_id": rid}
    if kind in ("ec", "target_ec", "base"):
        return {**body, "ec_id": int(groups[-1])}
    if kind in ("back", "row"):
        return {**body, "pc_id": groups[0]}
    if kind == "pair":
        return {**body, "pair_key": groups[0]}
    return dict(body)


def id_problems(rid, kind, groups, body):
    """A field the body holds for the ID must agree with the ID."""
    want = {"pc": {"pc_id": rid}, "back": {"pc_id": groups[0]} if groups else {}, "row": {"pc_id": groups[0]} if groups else {},
            "pair": {"pair_key": groups[0]} if groups else {}}.get(kind, {})
    out = [f"{rid}: field {f} is {body[f]}, the record ID differs" for f, v in want.items() if f in body and body[f] != v]
    if kind in ("ec", "cell", "target", "target_ec", "base") and "ec_id" in body and ec_num(body["ec_id"]) != int(groups[-1]):
        out.append(f"{rid}: field ec_id is {body['ec_id']}, the record ID differs")
    if kind == "cell" and "pc_id" in body and body["pc_id"] != groups[0]:
        out.append(f"{rid}: field pc_id is {body['pc_id']}, the record ID differs")
    if kind == "target" and "decision_node_id" in body and body["decision_node_id"] != groups[0]:
        out.append(f"{rid}: field decision_node_id is {body['decision_node_id']}, the record ID differs")
    return out


def value_problems(r, kind, groups):
    """WGT and MSTAT records set one field of a map. merge.py stores body.value under the field, so the action is revise."""
    rid, out = r["id"], []
    if r.get("action", "add") != "revise":
        out.append(f"{rid}: the action must be revise, the field is already there")
    if "value" not in r["body"]:
        out.append(f"{rid}: field value is missing")
    else:
        test, words = STAT_TYPES[groups[0]]
        if not test(r["body"]["value"]):
            out.append(f"{rid}: field value must be {words}")
    return out


def apply(records, args):
    """Every record gets the shape check. A record of a kind with element rules gets each solo rule of its element."""
    out = SC.record_shape_problems(records)
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            continue
        rid = r["id"]
        if r.get("kind") == "stage_effect":
            continue
        kind, groups = record_kind(rid)
        if kind is None:
            out.append(f"{rid}: the ID matches none of {ID_WORDS}")
            continue
        if r.get("action", "add") == "retire" or not isinstance(r.get("body"), dict) or kind == "interpretation":
            continue
        if kind == "order":  # one value of ec_order or pc_order. merge.py adds or removes it, so there is nothing to revise.
            if r.get("action", "add") not in ("add", "retire"):
                out.append(f"{rid}: the action must be add or retire, a value of a list has no body to revise")
            continue
        if kind in ("weights", "stats", "roof_stat"):
            out += value_problems(r, kind, groups)
            continue
        out += id_problems(rid, kind, groups, r["body"])
        el = element_of(kind, rid, groups, r["body"])
        if kind == "row" and isinstance(el.get("cells"), dict):
            for key, v in el["cells"].items():  # each cell of the row is a cell of the matrix
                msg = t_cell_value({"value": v}, None)
                if msg:
                    out.append(f"{rid}: HOQ.R030 cell {key} {msg}")
        for rule, (k, test, solo) in sorted(ELEMENT.items()):
            if k == ELEMENT_KIND[kind] and solo:
                msg = test(el, None)
                if msg and msg is not SKIP:
                    out.append(f"{rid}: {rule} {msg}")
    return out


# draw

FRAMES = ("Roof", "Relationship matrix", "Importance row", "Target row")


def target_text(m, n):
    for _, el in m.elems["target"]:
        if ec_num(el.get("ec_id")) == n and (is_num(el.get("target")) or isinstance(el.get("target"), str)):
            return clean(el["target"], 20)
    for _, el in m.elems["ec"]:
        t = el.get("target") if ec_num(el.get("ec_id")) == n else None
        if isinstance(t, dict) and t.get("value") is not None:
            return clean(f"{t.get('operator', '')} {t['value']}", 20).strip()
        if is_num(t) or isinstance(t, str):
            return clean(t, 20)
    return "none"


def frame_nodes(d):
    """The nodes of each frame as (id, label) lists, in frame order. One node per roof pair, nonzero cell and EC."""
    m = Model(d)
    roof = [(label, f"{label} {el.get('symbol') or el.get('integer_value') or el.get('value') or ''}".strip()) for label, el in m.elems["pair"]]
    one = {}
    for label, el in m.cells:
        one[label] = el  # a cell can sit in rows[].cells and in a nonzero_cells record. It is one cell, and the record wins.
    cells = [(label, f"{label[4:]} {el['value']:+g}") for label, el in one.items() if nonzero(el.get("value"))]
    ecs = [(m.ec_label(n), el) for _, el in m.elems["ec"] for n in [ec_num(el.get("ec_id"))] if n is not None]
    imp = []
    for label, el in ecs:
        v = el.get("importance")
        total = v.get("total") if isinstance(v, dict) and is_num(v.get("total")) else None
        imp.append((label, f"{label} {clean(el.get('name', ''), 40)}: importance " + ("none" if total is None else f"{total:.3g}")))
    tgt = [(label, f"{label} {clean(el.get('name', ''), 40)}: target {target_text(m, ec_num(el.get('ec_id')))}") for label, el in ecs]
    return [roof, cells, imp, tgt]


def draw_dsl(d):
    q = lambda s: '"' + clean(s, 200) + '"'
    out = ["flowchart right", "title: House of Quality", "icons: off"]
    used = set(re.sub(r"[^a-z0-9]+", "-", f.lower()).strip("-") for f in FRAMES) | {"house-of-quality"}
    for frame, nodes, prefix in zip(FRAMES, frame_nodes(d), ("roof", "rel", "imp", "tgt")):
        out.append(f'group {q(frame)} {{')
        for i, (label, text) in enumerate(nodes, 1):
            base = prefix + "-" + re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
            nid = base if base not in used else f"{base}-{i}"
            while nid in used:
                nid += "x"
            used.add(nid)
            out.append(f"  {nid} = {q(text)} [#eeeeee]")
        out.append("}")
    return "\n".join(out) + "\n"


def contract_draw(args):
    d = SC.one_doc(args.docs, COPY_FILE)
    if not isinstance(d, dict):
        raise SC.BadInput("the house of quality file is not a JSON object")
    return SC.scene_from_ofk([("House of Quality", draw_dsl(d))], "House of Quality")


def main(argv=None):
    print(f"{STAGE} has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


if __name__ == "__main__":
    sys.exit(SC.main(STAGE, sys.argv[1:], main, apply=apply, check=contract_check, draw=contract_draw))
