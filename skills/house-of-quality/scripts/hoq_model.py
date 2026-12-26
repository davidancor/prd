"""House of Quality model, immutable rule metadata, and low-level helpers."""
from __future__ import annotations

from dataclasses import dataclass
import math
import pathlib
import re
import sys
import types

_CHANGE_SCRIPTS = str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402

STAGE, PREFIX = "house-of-quality", "HOQ"
COPY_FILE, UP_STAGE, UP_FILE = "house-of-quality-*.json", "decision-network", "decision-network-*.json"
C1V_COMMIT = "cfa37cd7"
ENGINE_SOURCE = "skills/house-of-quality/references/m6-qfd.json"
NotRun = RE.NotRun
SKIP = object()

_RECORD_RULE_NUMS = frozenset({
    10, 11, 12, 13, 14, 15, 16, 20, 22, 23, 24, 25, 26, 27, 28, 30, 31, 37, 38,
    43, 44, 45, 46, 47, 48, 49, 51, 52, 55, 56, 57, 58, 59, 60, 61, 63, 64, 65,
    72, 76, 78, 79, 80, 81, 83, 84, 88, 91, 92, 93, 99, 101, 103, 104, 106, 107, 116,
})
RULE_CLASS = types.MappingProxyType({
    f"HOQ.R{n:03d}": ("record" if n in _RECORD_RULE_NUMS else "stage")
    for n in range(1, 120)
})

NO_RULE = types.MappingProxyType({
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
})

ARROWS = ("↑", "↓", "target")
SYMBOLS = types.MappingProxyType({"++": 2, "+": 1, "0": 0, "-": -1, "--": -2})
PHASES = types.MappingProxyType({
    "customer_requirements": "module-6.phase-1.customer-requirements.v1",
    "engineering_characteristics": "module-6.phase-2.engineering-characteristics.v1",
    "relationship_matrix": "module-6.phase-3.relationship-matrix.v1",
    "roof_correlations": "module-6.phase-4.roof-correlations.v1",
    "target_values": "module-6.phase-5.target-values.v1",
    "competitive_benchmarks": "module-6.phase-6.competitive-benchmarks.v1",
})


def rx(pattern):
    return re.compile(pattern, re.ASCII)


PC_ID, NFR_REF, EC_KEY = rx(r"PC\.\d{1,2}"), rx(r"NFR\.\d{2,}"), rx(r"EC\d{1,2}")
PAIR_KEY, COMP_ID, UPPER_SNAKE = rx(r"EC(\d{1,2})_EC(\d{1,2})"), rx(r"C\.\d{1,2}"), rx(r"[A-Z][A-Z0-9_]+")
PAIN_ID, PAIN_COMP, PAIR_CELL = rx(r"S\d+"), rx(r"C\d+"), rx(r"EC(\d{1,2})")


@dataclass(frozen=True)
class StrBounds:
    """Length and pattern constraints for string checks."""

    lo: int = 0
    hi: int | None = None
    pat: re.Pattern | None = None


@dataclass(frozen=True)
class ModelContext:
    """Optional check context attached to a Model instance."""

    changed: tuple[str, ...] = ()
    upstream: dict | None = None
    engine: dict | None = None


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def is_int(v, lo=None, hi=None):
    return is_num(v) and float(v).is_integer() and (lo is None or v >= lo) and (hi is None or v <= hi)


def jslen(s):
    return len(s.encode("utf-16-le")) // 2


def is_str(v, bounds: StrBounds | int = 0, pat=None):
    if not isinstance(v, str):
        return False
    b = bounds if isinstance(bounds, StrBounds) else StrBounds(lo=bounds, pat=pat)
    n = jslen(v)
    return n >= b.lo and (b.hi is None or n <= b.hi) and (b.pat is None or b.pat.fullmatch(v) is not None)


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


def at(*path):
    return "/" + "/".join(path)


def matrix(m):
    rm = m.d.get("relationship_matrix")
    return rm if isinstance(rm, dict) else {}


def floor_pct(m):
    f = matrix(m).get("sparsity_floor_pct")
    return f if is_num(f) else 25


def duplicates(items, key):
    counts = {}
    for _label, el in items:
        k = key(el)
        if k is not None:
            counts[k] = counts.get(k, 0) + 1
    return SC.uniq(label for label, el in items if key(el) is not None and counts[key(el)] > 1)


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


KINDS = types.MappingProxyType({
    "pc": (("customer_requirements", "rows"), ("performance_criteria",)),
    "ec": (("engineering_characteristics", "rows"), ("engineering_characteristics",)),
    "mrow": (("relationship_matrix", "rows"),),
    "pair": (("roof_correlations", "pairs"),),
    "target": (("target_values", "rows"), ("architecture_targets",)),
    "back": (("competitive_benchmarks", "back_porch"), ("benchmarks", "performance_rows")),
    "base": (("competitive_benchmarks", "basement_competitors"), ("benchmarks", "engineering_rows")),
})
LABELS = types.MappingProxyType({
    "pc": label_pc, "ec": label_ec, "mrow": label_mrow, "pair": label_pair,
    "target": label_target, "back": label_back, "base": label_base,
})
NAMES = types.MappingProxyType({
    "pc": "customer requirement", "ec": "engineering characteristic", "mrow": "matrix row",
    "pair": "roof pair", "target": "target row", "back": "back porch row",
    "base": "basement row", "cell": "matrix cell",
})
CONTAINER = types.MappingProxyType({
    "mrow": "/relationship_matrix/rows",
    "back": "/competitive_benchmarks/back_porch",
    "base": "/competitive_benchmarks/basement_competitors",
})


def _record_cell(entry, out_cells, out_val):
    label, pc, n, el, from_record = entry
    out_cells.append((label, el))
    if is_num(el.get("value")):
        out_val[(pc, n)] = el["value"] if from_record else out_val.get((pc, n), el["value"])


def _row_cells(rows, why):
    out = []
    for i, raw in enumerate(rows):
        row = raw if isinstance(raw, dict) else {}
        pc = pc_key(row)
        for key, v in (row.get("cells") if isinstance(row.get("cells"), dict) else {}).items():
            mm = PAIR_CELL.fullmatch(key)
            n = int(mm.group(1)) if mm else None
            label = f"REL.{pc}.EC.{n}" if isinstance(pc, str) and n is not None else f"/relationship_matrix/rows/{i}/{key}"
            out.append((label, pc, n, {"pc_id": pc, "ec_id": n, "value": v, "rationale": why.get((pc, n))}, False))
    return out


class Model:
    """One house-of-quality file read as hoq.v1. Elements are (label, dict) pairs."""

    def __init__(self, d, ctx: ModelContext | None = None):
        c = ctx or ModelContext()
        self.d, self.changed, self.up, self.engine = d, set(c.changed), c.upstream, c.engine
        self.ptr, self.elems = {}, {}
        for kind, candidates in KINDS.items():
            ptr, items = locate(d, *candidates)
            self.ptr[kind] = ptr
            label = LABELS[kind]
            self.elems[kind] = [(label(self, el, f"{ptr}/{i}"), el) for i, it in enumerate(items or [])
                                for el in (it if isinstance(it, dict) else {},)]
        self.pc_ids = {el["pc_id"] for _, el in self.elems["pc"] if isinstance(el.get("pc_id"), str)}
        self.ec_ids = {n for _, el in self.elems["ec"] for n in (ec_num(el.get("ec_id")),) if n is not None}
        comps = get(d, "competitive_benchmarks", "competitors")
        self.comps = [x for x in comps if isinstance(x, dict)] if isinstance(comps, list) else []
        self.comp_ids = [x["competitor_id"] for x in self.comps if isinstance(x.get("competitor_id"), str)]
        self.cells, self.val = self._cells()
        self.rowset, self.eco = self._axes()

    def ec_label(self, n):
        for candidate in (f"EC.{n}", str(n)):
            if candidate in self.changed:
                return candidate
        return f"EC.{n}"

    def _cells(self):
        rm = self.d.get("relationship_matrix")
        rm = rm if isinstance(rm, dict) else {}
        raw_rec = rm.get("nonzero_cells") if isinstance(rm.get("nonzero_cells"), list) else []
        records = [r if isinstance(r, dict) else {} for r in raw_rec]
        why = {}
        for r in records:
            why.setdefault((pc_key(r), ec_num(r.get("ec_id"))), r.get("rationale"))
        cells, val = [], {}
        rows = rm.get("rows") if isinstance(rm.get("rows"), list) else []
        for entry in _row_cells(rows, why):
            _record_cell(entry, cells, val)
        for i, r in enumerate(records):
            pc, n = pc_key(r), ec_num(r.get("ec_id"))
            label = f"REL.{pc}.EC.{n}" if isinstance(pc, str) and n is not None else f"/relationship_matrix/nonzero_cells/{i}"
            _record_cell((label, pc, n, r, True), cells, val)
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
