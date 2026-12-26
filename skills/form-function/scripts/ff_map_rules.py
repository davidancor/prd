"""Form-function map rules (FF.R001..FF.R062) and allocation rules (FF.A1, FF.A2)."""
import collections
import re

from ff_core import (
    Blocked, CITATION_SOURCES, EPS, FMEA_FILE, FMEA_ID, FN_SHAPE, FORM_KINDS,
    FORM_SHAPE, MAP_TAG, MATRIX_DERIVATION, P1, P2, P3, P4, P5, P6, RELATIONS,
    REQ_FILE, SC, SCORED, TAGS, UNCERTAINTY, ElemSpec, all_forms, at, clip,
    derivation, elem_fn, ffbd_functions, forms_fn, ident_map, is_int, is_num,
    joined, lists, lst, obj, owner_id, quality, shape_enum, sp, value_fn,
)


def _citations(cell):
    q = cell.get("concept_quality") if isinstance(cell, dict) else None
    d = q.get("math_derivation_v2") if isinstance(q, dict) else None
    cs = d.get("citations") if isinstance(d, dict) else None
    return cs if isinstance(cs, list) else []


def _source_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "source":
                yield v
            yield from _source_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _source_keys(v)


def _r006(c):
    out = []
    for i, cell in enumerate(lists(c.M, SCORED)):
        if any(s not in CITATION_SOURCES for s in _source_keys(cell.get("concept_quality"))):
            out.append((owner_id(c.M, f"{SCORED}/{i}"), "a source tag on the Q path is not one of the allowed sources"))
    return out


def _r012(c):
    out = []
    for i, cell in enumerate(lists(c.M, SCORED)):
        q = cell.get("concept_quality")
        if not (isinstance(q, dict) and all(is_num(q.get(k)) for k in ("specificity", "coupling", "Q"))):
            out.append((owner_id(c.M, f"{SCORED}/{i}"), "specificity, coupling or Q is not a number"))
        elif abs(q["Q"] - q["specificity"] * (1 - q["coupling"])) > EPS:
            out.append((owner_id(c.M, f"{SCORED}/{i}"), f"Q {q['Q']} is not specificity times one minus coupling"))
    return out


def _has_citation(source):
    def fn(c):
        out = []
        for i, cell in enumerate(lists(c.M, SCORED)):
            if not any(isinstance(x, dict) and x.get("source") == source for x in _citations(cell)):
                out.append((owner_id(c.M, f"{SCORED}/{i}"), f"no {source} citation"))
        return out
    return fn


def _r020(c):
    out = []
    for i, row in enumerate(lists(c.M, "/decision_audit")):
        ids = row.get("kb_chunk_ids", [])
        if not (isinstance(ids, list) and all(isinstance(x, str) for x in ids)):
            out.append((owner_id(c.M, f"/decision_audit/{i}"), "kb_chunk_ids is not a list of strings"))
        elif row.get("phase") == 4 and not ids:
            out.append((owner_id(c.M, f"/decision_audit/{i}"), "a phase 4 math row lists no source chunk id"))
    return out


def _derivations(c):
    out = []
    t2, t3 = c.tagged("T2"), c.tagged("T3")
    if t2 is None and t3 is None:
        raise Blocked(f"the copy holds no document tagged {TAGS['T2']} or {TAGS['T3']}")
    if isinstance(t2, dict) and "po_array_derivation" in t2:
        out.append(("po_array_derivation", t2["po_array_derivation"]))
    if isinstance(t3, dict):
        items = t3.get("full_dsm_block_derivations")
        for i, e in enumerate(items if isinstance(items, list) else []):
            out.append((f"full_dsm_block_derivations/{i}", e.get("derivation") if isinstance(e, dict) else None))
    return out


def _matrix_rule(check):
    return lambda c: [(label, clip(why)) for label, d in _derivations(c) for why in [check(d)] if why]


def _r021_check(d):
    why = sp(d, MATRIX_DERIVATION)
    if not why and len(d["result_shape"]) != 2:
        why = ["result_shape is not a pair"]
    return "; ".join(why)


def _shape_rows(d):
    if (
        not isinstance(d, dict)
        or not isinstance(d.get("result_matrix"), list)
        or not isinstance(d.get("result_shape"), list)
        or len(d["result_shape"]) != 2
    ):
        return "the derivation holds no result_matrix and result_shape"
    return ""


def _r022_check(d):
    return _shape_rows(d) or (
        "" if d["result_shape"][0] == len(d["result_matrix"])
        else f"shape rows {d['result_shape'][0]} differ from {len(d['result_matrix'])} matrix rows"
    )


def _r023_check(d):
    if _shape_rows(d):
        return _shape_rows(d)
    first = len(d["result_matrix"][0]) if d["result_matrix"] and isinstance(d["result_matrix"][0], list) else 0
    return "" if d["result_shape"][1] == first else f"shape columns {d['result_shape'][1]} differ from {first} matrix columns"


def _phase_fn(base_spec):
    base, number, coll = base_spec

    def fn(c):
        block = at(c.M, base)
        if not isinstance(block, dict):
            return [(base, "is missing or not an object")]
        out = []
        if block.get("phase") != number or not is_int(block.get("phase")):
            out.append((base + "/phase", f"is {block.get('phase')!r}, not {number}"))
        if not (isinstance(block.get(coll), list) and block[coll]):
            out.append((f"{base}/{coll}", "is not a list with at least one item"))
        return out
    return fn


def _r029(c):
    rows = lists(c.upstream("fmea", FMEA_FILE), "/rows")
    linked = {f.get("redundancy_source_fm") for f in lists(c.M, P1 + "/forms")}
    out = []
    for r in rows:
        mit = r.get("candidate_mitigation")
        if isinstance(mit, str) and re.search(r"multi-provider|fallback|redundant", mit, re.I) and r.get("id") not in linked:
            out.append((str(r.get("id")), "its mitigation asks for redundancy and no form names it in redundancy_source_fm"))
    return out


def _r031(c):
    known = ffbd_functions(c)
    return [(str(f.get("id")), "not in the ffbd functions") for f in lists(c.M, P2 + "/functions") if f.get("id") not in known]


def _r032(c):
    have = {f.get("id") for f in lists(c.M, P2 + "/functions")}
    return [(fid, "an ffbd function missing from the inventory") for fid in ffbd_functions(c) if fid not in have]


def _r034(c):
    known = ffbd_functions(c)
    out = []
    for f in lists(c.M, P2 + "/functions"):
        u = f.get("uncertainty")
        if u not in UNCERTAINTY:
            out.append((str(f.get("id")), f"uncertainty {clip(u, 30)!r} is not green, yellow or red"))
        elif f.get("id") in known and known[f["id"]].get("uncertainty") != u:
            out.append((str(f.get("id")), f"uncertainty {u} differs from the ffbd value {known[f['id']].get('uncertainty')}"))
    return out


def _r038(c):
    cells = lists(c.M, P3 + "/cells")
    fns = SC.uniq([f.get("id") for f in lists(c.M, P2 + "/functions")] + [x.get("function_id") for x in cells])
    out = []
    for fid in fns:
        n = sum(1 for x in cells if x.get("function_id") == fid and x.get("relation") == "primary")
        if n != 1:
            out.append((str(fid), f"{n} primary cells, exactly one needed"))
    return out


def _form_ids(c):
    return {f.get("id") for f in lists(c.M, P1 + "/forms")}


def _function_ids(c):
    return {f.get("id") for f in lists(c.M, P2 + "/functions")}


def _pair_counts(c, coll):
    return collections.Counter((x.get("function_id"), x.get("form_id")) for x in lists(c.M, coll))


def _r051(c):
    realized = {x for f in lists(c.M, P1 + "/forms") if isinstance(f.get("realizes_functions"), list) for x in f["realizes_functions"]}
    return [(str(f), "no form realizes it") for f in sorted(_function_ids(c), key=str) if f not in realized]


def _r052(c):
    used = {x.get("function_id") for x in lists(c.M, P3 + "/cells")}
    return [(str(f), "appears in no mapping cell") for f in sorted(_function_ids(c), key=str) if f not in used]


def _r053(c):
    used = {x.get("form_id") for x in lists(c.M, P3 + "/cells")}
    return [(str(f), "appears in no mapping cell") for f in sorted(_form_ids(c), key=str) if f not in used]


def _r054(c):
    fns = _function_ids(c)
    return [
        (f"{f.get('id')} realizes {x}", "not in the function inventory")
        for _, f in all_forms(c) if isinstance(f.get("realizes_functions"), list) for x in f["realizes_functions"] if x not in fns
    ]


def _r055(c):
    fns = _function_ids(c)
    return [
        (owner_id(c.M, f"{P3}/cells/{i}"), f"function {x.get('function_id')} is not in the inventory")
        for i, x in enumerate(lists(c.M, P3 + "/cells")) if x.get("function_id") not in fns
    ]


def _r056(c):
    forms = _form_ids(c)
    return [
        (owner_id(c.M, f"{P3}/cells/{i}"), f"form {x.get('form_id')} is not in the form inventory")
        for i, x in enumerate(lists(c.M, P3 + "/cells")) if x.get("form_id") not in forms
    ]


def _r057(c):
    p4 = _pair_counts(c, SCORED)
    return [(f"MAP.{k[0]}.{k[1]}", f"{p4.get(k, 0)} scored cells, exactly one needed") for k in _pair_counts(c, P3 + "/cells") if p4.get(k, 0) != 1]


def _r058(c):
    p3 = _pair_counts(c, P3 + "/cells")
    return [(f"SCORE.{k[0]}.{k[1]}", "no phase 3 cell") for k in _pair_counts(c, SCORED) if k not in p3]


def _r059(c):
    fns = _function_ids(c)
    return [
        (owner_id(c.M, f"{P5}/entries/{i}"), f"function {x.get('function_id')} is not in the inventory")
        for i, x in enumerate(lists(c.M, P5 + "/entries")) if x.get("function_id") not in fns
    ]


def _r060(c):
    fns = _function_ids(c)
    return [
        (owner_id(c.M, f"{P6}/decompositions/{i}"), f"function {x.get('function_id')} is not in the inventory")
        for i, x in enumerate(lists(c.M, P6 + "/decompositions")) if x.get("function_id") not in fns
    ]


def _r061(c):
    forms = _form_ids(c)
    return [
        (owner_id(c.M, f"{P6}/decompositions/{i}"), f"alternative form {a.get('form_id')} is not in the form inventory")
        for i, x in enumerate(lists(c.M, P6 + "/decompositions")) if isinstance(x.get("alternatives"), list)
        for a in x["alternatives"] if isinstance(a, dict) and a.get("form_id") not in forms
    ]


def _r062(c):
    forms = lists(c.M, P1 + "/forms")
    cover = collections.Counter(x for f in forms if isinstance(f.get("realizes_functions"), list) for x in f["realizes_functions"])
    return [
        (str(f.get("id")), f"{f['redundancy_source_fm']} makes it redundant and no sibling form covers its functions")
        for f in forms if f.get("redundancy_source_fm") and not any(cover[x] >= 2 for x in f.get("realizes_functions", []))
    ]


def _a1(c):
    req = c.upstream("requirements", REQ_FILE)
    wanted = [r.get("id") for key in ("functional_requirements", "nonfunctional_requirements") for r in lists(req, "/" + key)]
    have = {r.get("id") for r in lists(c.A, "/requirements")}
    return [(f"ALC.{i}", "the requirement has no allocation record") for i in wanted if i not in have]


def _a2(c):
    forms = {f.get("id") for f in lists(c.M, P1 + "/forms")} | {f.get("id") for f in lists(c.A, "/forms")}
    used = {x.get("form_id") for x in lists(c.M, P3 + "/cells")}
    return [(str(f), "the form has no function in the concept cells") for f in sorted(forms - used, key=str)]


_MAP_ELEM_SPECS = (
    ("FF.R001", ElemSpec("M", (
        (P2 + "/functions", obj({"id": FN_SHAPE})), (P3 + "/cells", obj({"function_id": FN_SHAPE})),
        (SCORED, obj({"function_id": FN_SHAPE})), (P5 + "/entries", obj({"function_id": FN_SHAPE})),
        (P6 + "/decompositions", obj({"function_id": FN_SHAPE})),
    ), ident_map)),
    ("FF.R005", ElemSpec("M", ((SCORED, derivation(obj({"citations": lst(obj({"source": shape_enum(*CITATION_SOURCES)}))}))),), ident_map)),
    ("FF.R007", ElemSpec("M", ((SCORED, derivation(obj({"citations": lst(obj({"locator": "str"}))}))),), ident_map)),
    ("FF.R008", ElemSpec("M", ((SCORED, derivation(obj({"citations": lst(obj({"formula_ref": "str"}))}))),), ident_map)),
    ("FF.R009", ElemSpec("M", ((SCORED, quality(obj({"specificity": ("range", 0, 1)}))),), ident_map)),
    ("FF.R010", ElemSpec("M", ((SCORED, quality(obj({"coupling": ("range", 0, 1)}))),), ident_map)),
    ("FF.R011", ElemSpec("M", ((SCORED, quality(obj({"Q": ("range", 0, 1)}))),), ident_map)),
    ("FF.R013", ElemSpec("M", ((SCORED, derivation(obj({"formula": ("lit", "Q = specificity * (1 - coupling)")}))),), ident_map)),
    ("FF.R014", ElemSpec("M", ((SCORED, derivation(obj({"citations": lst("any", 2)}))),), ident_map)),
    ("FF.R017", ElemSpec("M", ((SCORED, derivation(obj({"engine": ("lit", "NFREngineInterpreter")}))),), ident_map)),
    ("FF.R018", ElemSpec("M", (("/decision_audit", obj({"decision_id": "str", "subject": "str", "rationale": "str"})),), ident_map, mode="optional")),
    ("FF.R019", ElemSpec("M", (("/decision_audit", obj({"phase": ("irange", 1, 7)})),), ident_map, mode="optional")),
    ("FF.R033", ElemSpec("M", ((P2 + "/functions", obj({"name": "str"})),), ident_map)),
    ("FF.R035", ElemSpec("M", ((P2 + "/functions", obj({}, {"source_uc": "str"})),), ident_map)),
    ("FF.R037", ElemSpec("M", ((P3 + "/cells", obj({"relation": shape_enum(*RELATIONS)})),), ident_map)),
    ("FF.R040", ElemSpec("M", ((SCORED, obj({"function_id": "str", "form_id": "str", "concept_quality": obj({"specificity": "num", "coupling": "num", "Q": "num"})})),), ident_map)),
    ("FF.R042", ElemSpec("M", ((P5 + "/entries", obj({"function_id": "str", "operand": "str", "process": "str"})),), ident_map)),
    ("FF.R043", ElemSpec("M", ((P5 + "/entries", obj({}, {"kb_ref": "str"})),), ident_map)),
    ("FF.R045", ElemSpec("M", ((P6 + "/decompositions", obj({"alternatives": lst("any", 2)})),), ident_map)),
    ("FF.R046", ElemSpec("M", ((P6 + "/decompositions", obj({"alternatives": lst(obj({"dominance_rationale": ("minlen", 10)}))})),), ident_map)),
)

_PHASE_SPECS = (
    ("FF.R024", (P1, 1, "forms")), ("FF.R030", (P2, 2, "functions")), ("FF.R036", (P3, 3, "cells")),
    ("FF.R039", (P4, 4, "scored_cells")), ("FF.R041", (P5, 5, "entries")), ("FF.R044", (P6, 6, "decompositions")),
)

_FORM_SPECS = (
    ("FF.R003", obj({}, {"redundancy_source_fm": ("re", FMEA_ID.pattern)})),
    ("FF.R025", obj({"name": "str"}, {"notes": "str"})),
    ("FF.R026", obj({"kind": shape_enum(*FORM_KINDS)})),
    ("FF.R027", obj({"description": "str"})),
    ("FF.R028", obj({"realizes_functions": lst("str", 1)})),
)

_VALUE_SPECS = (
    ("FF.R047", ("M", ""), obj({"_schema": ("lit", MAP_TAG), "_output_path": "str"}), "(root)"),
    ("FF.R048", ("M", "/_upstream_refs"), obj({"ffbd": "str", "fmea_early": "str", "nfrs": "str"}, {"constants": "str"}), None),
    ("FF.R049", ("M", ""), obj({"produced_at": "str", "produced_by": "str", "system_name": "str"}), "(root)"),
    ("FF.R050", ("M", ""), obj({p[1:]: obj({}) for p in (P1, P2, P3, P4, P5, P6)} | {"decision_audit": lst("any")}), "(root)"),
)

_CUSTOM_MAP_RULES = (
    ("FF.R006", _r006), ("FF.R012", _r012), ("FF.R015", _has_citation("Stevens1974")),
    ("FF.R016", _has_citation("Bass2021")), ("FF.R020", _r020),
    ("FF.R021", _matrix_rule(_r021_check)), ("FF.R022", _matrix_rule(_r022_check)), ("FF.R023", _matrix_rule(_r023_check)),
    ("FF.R029", _r029), ("FF.R031", _r031), ("FF.R032", _r032), ("FF.R034", _r034), ("FF.R038", _r038),
    ("FF.R051", _r051), ("FF.R052", _r052), ("FF.R053", _r053), ("FF.R054", _r054), ("FF.R055", _r055),
    ("FF.R056", _r056), ("FF.R057", _r057), ("FF.R058", _r058), ("FF.R059", _r059), ("FF.R060", _r060),
    ("FF.R061", _r061), ("FF.R062", _r062), ("FF.A1", _a1), ("FF.A2", _a2),
)


def build_map_rules():
    """Return rule dict for FF.R001..FF.R062 and FF.A1..FF.A2."""
    rules = {rid: elem_fn(spec) for rid, spec in _MAP_ELEM_SPECS}
    rules["FF.R002"] = joined(
        forms_fn(obj({"id": FORM_SHAPE})),
        elem_fn(ElemSpec("M", (
            (P3 + "/cells", obj({"form_id": FORM_SHAPE})), (SCORED, obj({"form_id": FORM_SHAPE})),
            (P6 + "/decompositions", obj({"alternatives": lst(obj({"form_id": FORM_SHAPE}))})),
        ), ident_map)),
    )
    rules.update({rid: _phase_fn(spec) for rid, spec in _PHASE_SPECS})
    rules.update({rid: forms_fn(shape) for rid, shape in _FORM_SPECS})
    rules.update({rid: value_fn(hp, shape, label) for rid, hp, shape, label in _VALUE_SPECS})
    rules.update(_CUSTOM_MAP_RULES)
    return rules
