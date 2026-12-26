"""House of Quality element-level, record-level, and decision-engine rules."""
from __future__ import annotations

import pathlib
import re
import sys
import types

_HERE = str(pathlib.Path(__file__).resolve().parent)
_CHANGE_SCRIPTS = str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts")
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)

import stage_contract as SC  # noqa: E402
from hoq_model import (  # noqa: E402
    ARROWS, COMP_ID, CONTAINER, EC_KEY, NAMES, NFR_REF, PAIR_KEY, PC_ID, SKIP,
    SYMBOLS, UPPER_SNAKE, NotRun, StrBounds, clean, duplicates, ec_num, get,
    is_int, is_num, is_str, matrix, nonzero, pc_key,
)


def describe(bounds: StrBounds):
    if bounds.pat is not None:
        return f" matching {bounds.pat.pattern}"
    if bounds.hi is not None:
        return f" of {bounds.lo} to {bounds.hi} characters"
    return f" of at least {bounds.lo} characters" if bounds.lo else ""


def t_str(field, bounds: StrBounds | int = 0, pat=None):
    b = bounds if isinstance(bounds, StrBounds) else StrBounds(lo=bounds, pat=pat)

    def test(el, m):
        if not is_str(el.get(field), b):
            return f"field {field} must be a string{describe(b)}"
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


ELEMENT = types.MappingProxyType({
    "HOQ.R010": ("pc", t_str("pc_id", pat=PC_ID), True),
    "HOQ.R011": ("pc", t_str("full_attribute", 10), True),
    "HOQ.R012": ("pc", t_str("short_name", StrBounds(2, 40)), True),
    "HOQ.R013": ("pc", t_num("relative_importance", 0, 1), True),
    "HOQ.R014": ("pc", t_enum("direction_of_change", ARROWS), True),
    "HOQ.R015": ("pc", t_nfr_refs, True),
    "HOQ.R016": ("pc", t_str("derivation_note", 10), True),
    "HOQ.R022": ("ec", t_int("ec_id", 1, 99), True),
    "HOQ.R023": ("ec", t_str("name", StrBounds(2, 60)), True),
    "HOQ.R024": ("ec", t_str("unit", 1), True),
    "HOQ.R025": ("ec", t_enum("direction_of_change", ARROWS), True),
    "HOQ.R026": ("ec", t_derivation, True),
    "HOQ.R027": ("ec", t_constant_name, True),
    "HOQ.R030": ("cell", t_cell_value, True),
    "HOQ.R031": ("mrow", t_matrix_row, True),
    "HOQ.R043": ("pair", t_str("pair_key", pat=PAIR_KEY), True),
    "HOQ.R044": ("pair", t_pair_i_j, True),
    "HOQ.R045": ("pair", t_enum("symbol", tuple(SYMBOLS)), True),
    "HOQ.R046": ("pair", t_int("integer_value", -2, 2), True),
    "HOQ.R047": ("pair", t_str("rationale", 10), True),
    "HOQ.R048": ("pair", t_pair_order, True),
    "HOQ.R049": ("pair", t_pair_consistent, True),
    "HOQ.R051": ("pair", t_pair_on_axis, False),
    "HOQ.R055": ("target", t_target, True),
    "HOQ.R056": ("target", t_str("external_threshold", 1), True),
    "HOQ.R057": ("target", t_int("technical_difficulty", 1, 5), True),
    "HOQ.R058": ("target", t_int("estimated_cost", 1, 5), True),
    "HOQ.R059": ("target", t_constant_ref, True),
    "HOQ.R060": ("target", t_str("derivation_note", 5), True),
    "HOQ.R063": ("back", t_back_row, True),
    "HOQ.R064": ("back", t_back_order, True),
    "HOQ.R065": ("base", t_base_row, True),
    "HOQ.R101": ("cell", t_cell_explained, True),
    "HOQ.R103": ("ec", t_importance, True),
    "HOQ.R104": ("ec", t_importance_sum, True),
    "HOQ.R106": ("base", t_filled, False),
})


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


def r083(m):
    """Every PC and every EC row has at least one nonzero cell."""
    hit = [(pc, n) for (pc, n), v in m.val.items() if nonzero(v)]
    rows, cols = {pc for pc, _ in hit}, {n for _, n in hit}
    return ([label for label, el in m.elems["pc"] if el.get("pc_id") not in rows]
            + [label for label, el in m.elems["ec"] if ec_num(el.get("ec_id")) not in cols])


def r084(m):
    """Each competitor has a rating on every PC, on the back porch row of that PC."""
    rated = {el.get("pc_id"): el.get("competitor_ratings") for _, el in m.elems["back"]}
    out = [cid for cid in m.comp_ids for pc in sorted(m.pc_ids)
           if not (isinstance(rated.get(pc), dict) and is_int(rated[pc].get(cid), 1, 5))]
    return SC.uniq(out)


def r088(m):
    """One entry per merge key: pc_id, ec_id, matrix row pc_id, cell (pc_id, ec_id), sorted roof pair (i, j), competitor name."""
    rm = matrix(m)
    rows = [(el["pc_id"], el) for el in rm.get("rows") or [] if isinstance(el, dict) and isinstance(el.get("pc_id"), str)]
    cells = [(f"REL.{pc_key(r)}.EC.{ec_num(r.get('ec_id'))}", r) for r in rm.get("nonzero_cells") or []
             if isinstance(r, dict) and pc_key(r) is not None and ec_num(r.get("ec_id")) is not None]
    pairs = [(label, el) for label, el in m.elems["pair"] if is_int(el.get("i")) and is_int(el.get("j"))]
    comps = [(c.get("competitor_id") if isinstance(c.get("competitor_id"), str) else c["name"], c)
             for c in m.comps if isinstance(c.get("name"), str)]
    return SC.uniq(r020(m) + r028(m) + duplicates(rows, lambda el: el["pc_id"])
                   + duplicates(cells, lambda r: (pc_key(r), ec_num(r.get("ec_id"))))
                   + duplicates(pairs, lambda el: (min(el["i"], el["j"]), max(el["i"], el["j"])))
                   + duplicates(comps, lambda c: c["name"]))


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


RECORD = types.MappingProxyType({
    "HOQ.R020": r020, "HOQ.R028": r028, "HOQ.R037": r037, "HOQ.R038": r038,
    "HOQ.R052": r052, "HOQ.R061": r061, "HOQ.R083": r083, "HOQ.R084": r084,
    "HOQ.R088": r088, "HOQ.R091": r091, "HOQ.R092": r092, "HOQ.R093": r093,
    "HOQ.R099": r099,
})
