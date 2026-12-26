"""House of Quality stage-level rules (HOQ.R001..HOQ.R114) and aggregate check."""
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
from hoq_elements import engine_key  # noqa: E402
from hoq_model import (  # noqa: E402
    COMP_ID, PAIN_COMP, PAIN_ID, PAIR_KEY, PC_ID, PHASES, UP_STAGE, NotRun,
    StrBounds, at, ec_num, floor_pct, get, is_int, is_num, is_str, matrix, nonzero,
)

AGGREGATE = "HOQ.R071"
SCHEMA_RULES = tuple(f"HOQ.R{n:03d}" for n in range(1, 71))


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


def r001(m):
    return [] if m.d.get("_schema") == "module-6.hoq.v1" else [at("_schema")]


def r002(m):
    return strings(m, (), ("_output_path",))


def r003(m):
    return strings(m, ("_upstream_refs",), ("nfrs", "constants", "decision_network", "kb_8_atlas_root"))


def r004(m):
    return [] if is_str(m.d.get("_winning_concept"), 1) else [at("_winning_concept")]


def r005(m):
    return strings(m, (), ("produced_at", "produced_by", "system_name"))


def r006(m):
    return strings(m, ("metadata",), ("project_title", "developed_by", "last_updated"))


def r007(m):
    return [at(k) for k in PHASES if not isinstance(m.d.get(k), dict)]


def r008(m):
    rows = m.d.get("competitor_pain_fulfillment")
    if rows is None:
        return []
    if not isinstance(rows, list):
        return [at("competitor_pain_fulfillment")]
    out = []
    for i, raw in enumerate(rows):
        r = raw if isinstance(raw, dict) else {}
        sc = r.get("scores")
        ok = (is_str(r.get("pain_id"), StrBounds(1, 20, PAIN_ID)) and is_num(r.get("pain_weight")) and 0 <= r["pain_weight"] <= 10
              and isinstance(sc, dict) and all(is_str(k, pat=PAIN_COMP) and is_int(v, 1, 10) for k, v in sc.items())
              and is_int(r.get("proposed_product_score"), 1, 10) and is_str(r.get("proposed_product_advantage"), StrBounds(20, 500)))
        if not ok:
            out.append(at("competitor_pain_fulfillment", str(i)))
    return out


def r009(m):
    return wrapper(m, "customer_requirements", "rows")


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


def r018(m):
    w = get(m.d, "customer_requirements", "weights_check")
    return weight_problems(m, w["tolerance"] if isinstance(w, dict) and is_num(w.get("tolerance")) else 1e-3)


def r085(m):
    return weight_problems(m, 1e-3)


def r019(m):
    w = get(m.d, "customer_requirements", "weights_check")
    if not (isinstance(w, dict) and is_num(w.get("sum"))):
        raise NotRun("weights_check.sum is missing, see HOQ.R017")
    total = sum(el["relative_importance"] for _, el in m.elems["pc"] if is_num(el.get("relative_importance")))
    return [] if abs(w["sum"] - total) <= 1e-9 else [f"declared {w['sum']}, computed {total}"]


def r021(m):
    return wrapper(m, "engineering_characteristics", "rows")


def r029(m):
    return wrapper(m, "relationship_matrix")


def r032(m):
    rm = matrix(m)
    out = []
    po, eo = rm.get("pc_order"), rm.get("ec_order")
    if not (isinstance(po, list) and po and all(is_str(p, pat=PC_ID) for p in po) and len(set(po)) == len(po)):
        out.append(at("relationship_matrix", "pc_order"))
    if not (isinstance(eo, list) and eo and all(is_int(e, 1, 99) for e in eo) and len(set(eo)) == len(eo)):
        out.append(at("relationship_matrix", "ec_order"))
    return out


def r033(m):
    f = matrix(m).get("sparsity_floor_pct")
    return [] if f is None or (is_num(f) and 0 <= f <= 100) else [at("relationship_matrix", "sparsity_floor_pct")]


def r034(m):
    f = matrix(m).get("flagged_ec_no_pc")
    if f is None:
        return []
    if not isinstance(f, list):
        return [at("relationship_matrix", "flagged_ec_no_pc")]
    return [at("relationship_matrix", "flagged_ec_no_pc", str(i)) for i, x in enumerate(f)
            if not (isinstance(x, dict) and is_int(x.get("ec_id"), 1, 99) and is_str(x.get("rationale"), 10))]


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


def r039(m):
    s = declared_stats(m, "total_cells", "nonzero_cells", "sparsity_pct")
    total, nz = computed_stats(m)
    pct = 0 if total == 0 else (1 - nz / total) * 100
    out = [at("relationship_matrix", "stats", k) + f": declared {s[k]}, computed {c}"
           for k, c in (("total_cells", total), ("nonzero_cells", nz)) if s[k] != c]
    if abs(s["sparsity_pct"] - pct) > 0.5:
        out.append(at("relationship_matrix", "stats", "sparsity_pct") + f": declared {s['sparsity_pct']}, computed {pct:.2f}")
    return out


def r040(m):
    s = declared_stats(m, "meets_sparsity_threshold")
    total, nz = computed_stats(m)
    meets = nz / max(1, total) >= floor_pct(m) / 100
    return [] if s["meets_sparsity_threshold"] == meets else [
        at("relationship_matrix", "stats", "meets_sparsity_threshold") + f": declared {s['meets_sparsity_threshold']}, computed {meets}"]


def r041(m):
    return wrapper(m, "roof_correlations")


def r042(m):
    a = get(m.d, "roof_correlations", "ec_axis")
    return [] if isinstance(a, list) and len(a) >= 2 and all(is_int(e, 1, 99) for e in a) else [at("roof_correlations", "ec_axis")]


def r050(m):
    s = get(m.d, "roof_correlations", "stats")
    base = ("roof_correlations", "stats")
    if not isinstance(s, dict):
        return [at(*base)]
    out = [at(*base, k) for k in ("total_lower_triangle_pairs", "nonzero_pairs") if not (is_int(s.get(k)) and s[k] >= 0)]
    out += [at(*base, "nonzero_pct")] if not is_num(s.get("nonzero_pct")) else []
    t = s.get("tradeoffs_flagged_for_design_targets")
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


def r054(m):
    return wrapper(m, "target_values", "rows")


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


def r066(m):
    out = wrapper(m, "competitive_benchmarks")
    w = m.d.get("competitive_benchmarks")
    if isinstance(w, dict):
        out += [at("competitive_benchmarks", k) for k in ("back_porch", "basement_competitors") if not (isinstance(w.get(k), list) and w[k])]
    return out


def r067(m):
    if not isinstance(get(m.d, "competitive_benchmarks", "competitors"), list):
        raise NotRun("no competitors list, see HOQ.R062")
    out = [f"{c} is used by more than one competitor" for c in SC.uniq(i for i in m.comp_ids if m.comp_ids.count(i) > 1)]
    known = set(m.comp_ids)
    for label, el in m.elems["back"]:
        if isinstance(el.get("competitor_ratings"), dict):
            out += [f"{label} rates unknown competitor {c}" for c in el["competitor_ratings"] if c not in known]
    for label, el in m.elems["base"]:
        if isinstance(el.get("competitor_values"), dict):
            out += [f"{label} cites unknown competitor {c}" for c in el["competitor_values"] if c not in known]
    return out


def r068(m):
    if not m.elems["pc"] or not m.elems["ec"]:
        raise NotRun("no customer requirement or engineering characteristic rows, see HOQ.R009 and HOQ.R021")
    rm = matrix(m)
    axis = get(m.d, "roof_correlations", "ec_axis")
    out = [f"pc_order {p} is not a customer requirement" for p in rm.get("pc_order") or [] if isinstance(p, str) and p not in m.pc_ids]
    out += [f"ec_order EC.{e} is not an engineering characteristic" for e in rm.get("ec_order") or [] if is_int(e) and e not in m.ec_ids]
    out += [f"ec_axis EC.{e} is not an engineering characteristic" for e in (axis if isinstance(axis, list) else ()) if is_int(e) and e not in m.ec_ids]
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


def r069(m):
    return coverage(m, "target", "HOQ.R054")


def r070(m):
    return coverage(m, "base", "HOQ.R066")


def r073(m):
    u = m.d.get("_upstream_refs")
    u = u if isinstance(u, dict) else {}
    return [at("_upstream_refs", k) for k in ("nfrs", "constants", "decision_network", "kb_8_atlas_root") if not is_str(u.get(k), 1)]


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


def score_columns(m):
    return ["a_low", "a_high", "a_target"] + list(m.comp_ids)


def scores(m):
    v = get(m.d, "competitive_benchmarks", "weighted_performance_score")
    return v if v is not None else get(m.d, "benchmarks", "weighted_performance_score")


def r095(m):
    s = scores(m)
    if not isinstance(s, dict):
        return ["weighted_performance_score is " + ("null" if s is None else "not an object of column scores")]
    return [f"weighted_performance_score has no number for {c}" for c in score_columns(m) if not is_num(s.get(c))]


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


def r097(m):
    for _, el in m.elems["back"]:
        r = el.get("competitor_ratings")
        if is_int(el.get("a_target")) and isinstance(r, dict) and any(is_int(v) and v > el["a_target"] for v in r.values()):
            return []
    return ["no back porch row has a competitor rating above a_target"]


def r098(m):
    n = sum(1 for _, el in m.elems["back"] if is_int(el.get("a_low")) and is_int(el.get("a_high")))
    return [] if n >= 3 else [f"{n} back porch rows hold a_low and a_high, 3 are needed to name the 3 largest gaps"]


def r100(m):
    total, nz = computed_stats(m)
    return [] if total and (total - nz) * 2 > total else [f"{total - nz} of {total} cells are zero, more than half are needed"]


def r102(m):
    total, nz = roof_numbers(m)
    pct = 0 if total == 0 else nz / total * 100
    out = [] if 10 <= pct <= 15 else [f"{nz} of {total} roof pairs hold a nonzero integer_value, {pct:.1f} percent, outside 10 to 15"]
    out += [label for label, el in m.elems["pair"] if is_int(el.get("integer_value")) and el["integer_value"] != 0 and not is_str(el.get("rationale"), 1)]
    return out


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


def r111(m):
    level = {n: v for n in m.ec_ids if (v := difficulty(m, n)) is not None}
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


def r112(m):
    s = scores(m)
    s = s if isinstance(s, dict) else {}
    out = [] if is_num(s.get("a_target")) else ["weighted_performance_score has no number for a_target"]
    if not any(is_num(s.get(c)) for c in m.comp_ids):
        out.append("no competitor has a weighted_performance_score to compare with a_target")
    return out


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


def cells_outside_ec_order(m):
    eo = matrix(m).get("ec_order")
    if not isinstance(eo, list):
        return []
    return [label for label, el in m.cells if ec_num(el.get("ec_id")) is not None and ec_num(el["ec_id"]) not in eo]


STAGE_RULES = types.MappingProxyType({
    "HOQ.R001": r001, "HOQ.R002": r002, "HOQ.R003": r003, "HOQ.R004": r004,
    "HOQ.R005": r005, "HOQ.R006": r006, "HOQ.R007": r007, "HOQ.R008": r008,
    "HOQ.R009": r009, "HOQ.R017": r017, "HOQ.R018": r018, "HOQ.R019": r019,
    "HOQ.R021": r021, "HOQ.R029": r029, "HOQ.R032": r032, "HOQ.R033": r033,
    "HOQ.R034": r034, "HOQ.R035": r035, "HOQ.R036": r036, "HOQ.R039": r039,
    "HOQ.R040": r040, "HOQ.R041": r041, "HOQ.R042": r042, "HOQ.R050": r050,
    "HOQ.R053": r053, "HOQ.R054": r054, "HOQ.R062": r062, "HOQ.R066": r066,
    "HOQ.R067": r067, "HOQ.R068": r068, "HOQ.R069": r069, "HOQ.R070": r070,
    "HOQ.R073": r073, "HOQ.R085": r085, "HOQ.R090": r090, "HOQ.R095": r095,
    "HOQ.R096": r096, "HOQ.R097": r097, "HOQ.R098": r098, "HOQ.R100": r100,
    "HOQ.R102": r102, "HOQ.R108": r108, "HOQ.R111": r111, "HOQ.R112": r112,
    "HOQ.R114": r114,
})
