"""Phase-document rules (FF.R064..FF.R149) and method rows (FF.R180..FF.R211): Function taxonomy, maps, concepts."""
import collections
import math
import re
import types

from ff_core import (
    BLOCK_KINDS, BLUEPRINTS, CARDINALITIES, CLUSTER_BASES, DSM_FORMULA,
    ENVELOPE, FREL_KINDS, GLOSSARY, INTERACTION_KINDS, MATH_DERIVATION,
    MISSING, NAMING, NON_IDEALITIES, OPERAND_INTERACTIONS, OPERAND_SPEC,
    PO_CELLS, PROCESS_SPEC, REVIEW_STATES, SOURCE_REF, STRUCTURE_EXCEPTIONS,
    TAGS, ElemSpec, at, clip, elem_fn, ident_key, ident_ptr, is_int, is_num,
    lists, lst, obj, shape_enum, sp, value_fn,
)

T1E, T2I, T3M, T4C = "/form_entities", "/internal_functions", "/form_function_maps", "/concepts"
T5Q, T5L1, T5L2 = "/synthesis_question_coverage", "/level_1_expansions", "/level_2_expansions"
ENT_ID = ident_key("object_id")
SPEC_FIELDS = ("passing_operand_id", "passing_process_id", "self_instrument_id", "context_instrument_id")

PRIMARY = obj({
    k: "str" for k in (
        "operand", "value_related_attribute", "value_related_state", "process",
        "instrument_form_ref", "boundary_interface_ref", "replacement_test_answer",
    )
})
CLUSTER = obj({"cluster_name": "str", "entity_ids": lst("str", 1)})
_LISTS1 = types.MappingProxyType({
    k: lst("str") for k in (
        "level_1_internal_operands", "level_1_form_decomposition", "non_idealities",
        "supporting_processes", "supporting_form", "interfaces",
    )
})


def _tag_fn(key, mode="with_glossary"):
    def fn(c):
        doc = c.tagged(key)
        if doc is None:
            return [(TAGS[key], "no document in the copy carries this _schema")]
        req = {"_schema": ("lit", TAGS[key]), **ENVELOPE}
        if mode == "with_glossary":
            req["glossary_refs"] = GLOSSARY
        why = sp(doc, obj(req))
        return [(TAGS[key], clip("; ".join(why)))] if why else []
    return fn


def _count_fn(home_ptr, test, message):
    home, ptr = home_ptr

    def fn(c):
        val = at(c.home(home), ptr)
        return [] if isinstance(val, list) and test(val) else [(ptr, message)]
    return fn


def _level_of(e):
    return e.get("decomposition_level") if isinstance(e, dict) else None


def _entities(c):
    return lists(c.home("T1"), T1E)


def _interfaces(c):
    return lists(c.home("T1"), "/interfaces")


def _relationships(e):
    rs = e.get("formal_relationships")
    return [r for r in rs if isinstance(r, dict)] if isinstance(rs, list) else []


def _complete(d):
    return d.get("_phase_status") == "complete"


def _r065(c):
    es = _entities(c)
    levels = [_level_of(e) for e in es]
    if len(es) >= 2 and 0 in levels and 1 in levels:
        return []
    return [(T1E, f"{len(es)} entities, Level-0 count {levels.count(0)}, Level-1 count {levels.count(1)}")]


def _r066(c):
    es = _entities(c)
    dup = {i for i, n in collections.Counter(e.get("object_id") for e in es).items() if n > 1}
    return [
        (str(e.get("object_id", f"{T1E}/{i}")), "object_id is not a unique string")
        for i, e in enumerate(es) if not (isinstance(e.get("object_id"), str) and e["object_id"]) or e["object_id"] in dup
    ]


def _r069(c):
    es = _entities(c)
    ids = {e.get("object_id") for e in es}
    out = []
    for i, e in enumerate(es):
        p = e.get("parent_entity_id", MISSING)
        if (_level_of(e) == 0) != (p is None) or (p is not None and (not isinstance(p, str) or p not in ids)):
            out.append((str(e.get("object_id", f"{T1E}/{i}")), f"parent_entity_id is {clip(p, 40)!r} at level {_level_of(e)}"))
    return out


def _r076(c):
    return [] if any(e.get("is_physical") is True for e in _entities(c)) else [(T1E, "no entity is physical")]


def _r077(c):
    n = sum(1 for e in _entities(c) if _level_of(e) == 0)
    return [] if n == 1 else [(T1E, f"{n} Level-0 entities, exactly one needed")]


def _r078(c):
    es = _entities(c)
    ids = {e.get("object_id") for e in es}
    return [
        (f"{e.get('object_id')} to {r.get('target_entity_id')}", "the target is not an entity")
        for e in es for r in _relationships(e) if r.get("target_entity_id") not in ids
    ]


def _r079(c):
    return [
        (str(e.get("object_id")), "an integral entity with no formal relationship")
        for e in _entities(c) if e.get("decomposability") == "integral" and not e.get("formal_relationships")
    ]


def _r087(c):
    v = at(c.home("T2"), "/secondary_external_functions")
    if v is MISSING:
        return []
    why = sp(v, lst(PRIMARY))
    return [("/secondary_external_functions", clip("; ".join(why)))] if why else []


def _r094(c):
    d = c.home("T2")
    rows = lists(d, "/po_array")
    ids = [r.get("process_id") for r in rows]
    out = [
        (str(r.get("process_id", f"/po_array/{i}")), "a row needs one process_id and a cells map")
        for i, r in enumerate(rows)
        if not isinstance(r.get("process_id"), str) or not isinstance(r.get("cells"), dict) or ids.count(r.get("process_id")) > 1
    ]
    out += [(str(f.get("function_id")), "no PO array row") for f in lists(d, T2I) if f.get("function_id") not in ids]
    pd = d.get("po_array_derivation")
    if not (isinstance(pd, dict) and pd.get("result_kind") == "matrix"):
        out.append(("/po_array_derivation", "is missing or not a matrix derivation"))
    return out


def _r096(c):
    d = c.home("T2")
    pef = d.get("primary_external_function")
    op = pef.get("operand") if isinstance(pef, dict) else None
    return [] if any(s.get("operand_id") == op for s in lists(d, "/value_pathway")) else [("/value_pathway", "no step reaches the primary operand")]


def _r097(c):
    rows = lists(c.home("T2"), "/po_array")
    out = []
    for row in rows:
        cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
        for operand, cell in cells.items():
            if cell == "c'" and not any(
                o.get("process_id") != row.get("process_id") and isinstance(o.get("cells"), dict)
                and o["cells"].get(operand) in ("a", "d", "I") for o in rows
            ):
                out.append((f"{row.get('process_id')} {operand}", "a created operand has no downstream affect, destroy or instrument"))
    return out


def _r111(c):
    es = lists(c.home("T3"), "/full_dsm_block_derivations")
    out = [] if len(es) == 9 else [("/full_dsm_block_derivations", f"{len(es)} derivations, exactly 9 needed")]
    out += [
        (f"/full_dsm_block_derivations/{i}", "the derivation is not a matrix derivation")
        for i, e in enumerate(es) if not (isinstance(e.get("derivation"), dict) and e["derivation"].get("result_kind") == "matrix")
    ]
    return out


def _r112(c):
    kinds = {e.get("block_kind") for e in lists(c.home("T3"), "/full_dsm_block_derivations")}
    return [] if len(kinds) == 9 else [("/full_dsm_block_derivations", f"{len(kinds)} distinct block kinds, 9 needed")]


def _r113(c):
    d = at(c.home("T3"), "/dsm_projection_chain_derivation")
    if d is MISSING:
        return [("/dsm_projection_chain_derivation", "is missing")]
    why = sp(d, MATH_DERIVATION)
    if isinstance(d, dict) and d.get("result_kind") == "matrix":
        why.append("the chain derivation is a matrix derivation, it should be scalar")
    text = " ".join([str(d.get("formula", ""))] + [f"{k} {v}" for k, v in (d.get("inputs") or {}).items()]) if isinstance(d, dict) else ""
    miss = [k for k in BLOCK_KINDS if not re.search(rf"\b{k}\b", text)]
    if miss:
        why.append("it does not refer to the block kinds " + ", ".join(miss))
    return [("/dsm_projection_chain_derivation", clip("; ".join(why)))] if why else []


def _r114(c):
    out = []
    for i, e in enumerate(lists(c.home("T3"), "/operand_interactions")):
        subs, ints = OPERAND_INTERACTIONS.get(e.get("category"), (None, None))
        if subs is None or e.get("sub_category") not in subs or e.get("interaction") not in ints:
            out.append((f"/operand_interactions/{i}", f"{e.get('category')}/{e.get('sub_category')}/{e.get('interaction')} is not an allowed operand interaction"))
    return out


def _r116(c):
    v = at(c.home("T3"), "/form_count_ratio")
    return [] if is_num(v) and v <= 3.0 else [("/form_count_ratio", f"{v!r} is not a number of 3.0 or less")]


def _r117(c):
    d = c.home("T3")
    if not _complete(d):
        return []
    return [(str(m.get("map_id")), "a process has no instrument in a complete phase") for m in lists(d, T3M) if m.get("mapping_cardinality") == "no_instrument"]


def _r118(c):
    a = at(c.home("T3"), "/architecture_layers")
    if not isinstance(a, dict) or not isinstance(a.get("supporting_processes"), list) or not isinstance(a.get("supporting_instruments"), list):
        return [("/architecture_layers", "holds no supporting layers")]
    n, m = len(a["supporting_processes"]), len(a["supporting_instruments"])
    return [] if n == m else [("/architecture_layers", f"{n} supporting process layers and {m} supporting instrument layers")]


def _dsm_graph(dsm):
    part, edges = {}, set()
    for kind in BLOCK_KINDS:
        for row, cols in (dsm.get(kind) or {}).items():
            part[f"{kind[0]}:{row}"] = kind[0]
            for col, cell in (cols or {}).items():
                if cell and cell != "0":
                    u, v = f"{kind[0]}:{row}", f"{kind[1]}:{col}"
                    part[u], part[v] = kind[0], kind[1]
                    edges.add((u, v) if u < v else (v, u))
    return part, edges


def modularity(dsm):
    """Newman modularity of the nine block DSM, or None when the DSM holds no edge."""
    part, edges = _dsm_graph(dsm)
    if not edges:
        return None
    deg, adj = collections.Counter(), collections.defaultdict(collections.Counter)
    for u, v in edges:
        deg[u] += 1
        deg[v] += 1
        adj[u][v] += 1
        adj[v][u] += 1
    two_m = 2 * len(edges)
    q = sum(adj[i][j] - deg[i] * deg[j] / two_m for i in part for j in part if part[i] == part[j])
    return q / two_m


def _r119(c):
    d = c.home("T3")
    if not _complete(d) or not isinstance(d.get("full_dsm"), dict):
        return []
    try:
        q = modularity(d["full_dsm"])
    except (AttributeError, TypeError):
        return [("/full_dsm", "the blocks cannot be read")]
    return [] if q is None or q >= 0.2 else [("/full_dsm", f"modularity Q {q:.3f} is under 0.20")]


def _r130(c):
    d, out = c.home("T4"), []
    for k in ("hierarchy_up", "hierarchy_down"):
        if k in d:
            why = sp(d[k], obj({"level_name": "str", "functional_intent": "str"}))
            if why:
                out.append((f"/{k}", clip("; ".join(why))))
    return out


def _r131(c):
    d = c.home("T4")
    sn = at(d, "/solution_neutral_function/solution_neutral_process")
    if not isinstance(sn, str):
        return [("/solution_neutral_function/solution_neutral_process", "is missing")]
    return [
        (str(e.get("concept_id")), "its specific process equals the solution-neutral process")
        for e in lists(d, T4C) if isinstance(e.get("specific_process"), str) and e["specific_process"].lower().strip() == sn.lower().strip()
    ]


def _r132(c):
    d = c.home("T4")
    seq, first = at(d, "/concept_of_operations/sequence"), lists(d, T4C)[0:1]
    if not isinstance(seq, list) or not first or not isinstance(first[0].get("concept_name"), str):
        return [("/concept_of_operations/sequence", "cannot be compared with the first concept name")]
    joined_seq = " ".join(str(x) for x in seq).lower().strip()
    return [("/concept_of_operations/sequence", "the sequence only repeats the concept name")] if joined_seq == first[0]["concept_name"].lower().strip() else []


def _r133(c):
    ops = at(c.home("T4"), "/concept_of_operations")
    if isinstance(ops, dict) and ops.get("good_or_service") == "service" and not ops.get("ownership_inversion_note"):
        return [("/concept_of_operations/ownership_inversion_note", "a service documents no ownership inversion")]
    return []


def _r147(c):
    d = c.home("T5")
    if _complete(d) and d.get("modularization_review_state") != "approved":
        return [("/modularization_review_state", f"{d.get('modularization_review_state')!r} on a complete phase")]
    return []


def _r148(c):
    d = c.home("T5")
    if not _complete(d):
        return []
    return [(str(r.get("question_id")), "still awaits input on a complete phase") for r in lists(d, T5Q) if r.get("awaiting_input")]


def _r149(c):
    total = sum(
        len(e[k]) for e in lists(c.home("T5"), T5L2)
        for k in ("level_2_internal_processes", "level_2_internal_operands", "level_2_form_decomposition")
        if isinstance(e.get(k), list)
    )
    return [] if total <= 100 else [(T5L2, f"{total} Level-2 entities, above 100")]


def _r180(c):
    es = _entities(c)
    l0, l1 = [e for e in es if _level_of(e) == 0], [e for e in es if _level_of(e) == 1]
    root = l0[0].get("object_id") if len(l0) == 1 else None
    out = [] if 4 <= len(l1) <= 9 else [(T1E, f"{len(l1)} Level-1 entities, 4 to 9 needed")]
    return out + [(str(e.get("object_id")), "its parent is not the Level-0 entity") for e in l1 if root is None or e.get("parent_entity_id") != root]


def _r181(c):
    es = _entities(c)
    l1 = {e.get("object_id") for e in es if _level_of(e) == 1}
    has_child = {e.get("parent_entity_id") for e in es if _level_of(e) == 2}
    return [
        (str(e.get("object_id")), "relates to more than one other Level-1 entity and has no Level-2 child")
        for e in es if _level_of(e) == 1
        and len({r.get("target_entity_id") for r in _relationships(e) if r.get("target_entity_id") in l1 and r.get("target_entity_id") != e.get("object_id")}) > 1
        and e.get("object_id") not in has_child
    ]


def _r183(c):
    es = _entities(c)
    level = {e.get("object_id"): _level_of(e) for e in es}
    return [
        (str(e.get("object_id")), f"its relationship to {r.get('target_entity_id')} skips a decomposition level")
        for e in es for r in _relationships(e)
        if r.get("target_entity_id") in level and is_int(level[r["target_entity_id"]]) and is_int(_level_of(e))
        and abs(level[r["target_entity_id"]] - _level_of(e)) > 1
    ]


def _r185(c):
    d = c.home("T1")
    outside = {a.get("entity_id") for a in lists(d, "/accompanying_systems")} - {e.get("object_id") for e in _entities(c)}
    have = {(i.get("boundary_side_entity_id"), i.get("external_entity_id")) for i in _interfaces(c)}
    return [
        (f"{e.get('object_id')} to {r.get('target_entity_id')}", "crosses the boundary and has no interface record")
        for e in _entities(c) for r in _relationships(e)
        if r.get("target_entity_id") in outside and (e.get("object_id"), r.get("target_entity_id")) not in have
    ]


def _r186(c):
    acc = {a.get("entity_id") for a in lists(c.home("T1"), "/accompanying_systems")}
    return [
        (str(i.get("interface_id")), f"external entity {i.get('external_entity_id')} is not an accompanying system")
        for i in _interfaces(c) if i.get("external_entity_id") not in acc
    ]


def _r188(c):
    es = _entities(c)
    level = {e.get("object_id"): _level_of(e) for e in es}
    out = []
    for e in es:
        same = sum(1 for r in _relationships(e) if level.get(r.get("target_entity_id")) == _level_of(e))
        kids = {k.get("object_id") for k in es if k.get("parent_entity_id") == e.get("object_id")}
        inner = sum(len([r for r in _relationships(k) if r.get("target_entity_id") in kids]) for k in es if k.get("object_id") in kids)
        want = "discrete" if same <= 1 else "modular" if inner >= 3 and same <= 2 else "integral"
        if e.get("decomposability") != want:
            out.append((str(e.get("object_id")), f"{e.get('decomposability')!r}, the rule gives {want} for {same} same-level relationships and {inner} inner ones"))
    return out


def _r190(c):
    n = len(lists(c.home("T2"), T2I))
    return [] if 4 <= n <= 9 else [(T2I, f"{n} internal functions, 4 to 9 needed")]


def _r192(c):
    t1, t2 = c.home("T1"), c.home("T2")
    ids = {e.get("object_id") for e in _entities(c) if _level_of(e) in (0, 1)}
    p = t2.get("primary_external_function") if isinstance(t2.get("primary_external_function"), dict) else {}
    out = []
    if p.get("instrument_form_ref") not in ids:
        out.append(("primary_external_function/instrument_form_ref", "is not a Level-0 or Level-1 form entity"))
    if p.get("boundary_interface_ref") not in {i.get("interface_id") for i in lists(t1, "/interfaces")}:
        out.append(("primary_external_function/boundary_interface_ref", "is not an interface of the form taxonomy"))
    return out


def _r197(c):
    maps = {m.get("process_id"): m for m in lists(c.home("T3"), T3M)}
    out = []
    for f in lists(c.home("T2"), T2I):
        m = maps.get(f.get("function_id"))
        if m is None:
            out.append((str(f.get("function_id")), "no form-function map entry"))
        elif not (isinstance(m.get("operand_id"), str) and m["operand_id"] and m.get("mapping_cardinality") in CARDINALITIES):
            out.append((str(f.get("function_id")), "its map entry has no operand or no mapping cardinality"))
    return out


def _r198(c):
    t1, t2, t3 = c.home("T1"), c.home("T2"), c.home("T3")
    forms = {m.get("process_id"): set(m.get("instrument_form_ids") or []) for m in lists(t3, T3M) if isinstance(m.get("instrument_form_ids"), list)}
    exc = {m.get("process_id") for m in lists(t3, T3M) if m.get("structure_exception") not in (None, "none")}
    links = {(e.get("object_id"), r.get("target_entity_id")) for e in lists(t1, T1E) for r in _relationships(e) if r.get("kind") == "connection"}
    links |= {(b, a) for a, b in links}
    out = []
    for it in lists(t2, "/functional_interactions"):
        a, b = it.get("from_process_id"), it.get("to_process_id")
        if not any((x, y) in links for x in forms.get(a, ()) for y in forms.get(b, ())) and a not in exc and b not in exc:
            out.append((str(it.get("interaction_id")), "no connection between the instrument forms and no named exception"))
    return out


def _r199(c):
    specs = {s.get("interface_id"): s for s in lists(c.home("T3"), "/interfaces")}
    out = []
    for i in _interfaces(c):
        s = specs.get(i.get("interface_id"))
        if s is None or not all(isinstance(s.get(k), str) and s[k] for k in SPEC_FIELDS) or s.get("interface_kind") not in ("androgynous", "compatible"):
            out.append((str(i.get("interface_id")), "no complete interface spec"))
    return out


def _r200(c):
    b = at(c.home("T3"), "/operational_behavior")
    if isinstance(b, dict) and b.get("timing_constraints") and b.get("clock_time_critical") is not True:
        return [("/operational_behavior/timing_constraints", "filled while clock_time_critical is not true")]
    return []


def _r201(c):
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


def _r204(c):
    have = {e.get("source_process_id") for e in lists(c.home("T4"), T4C)}
    return [(str(f.get("function_id")), "no concept record") for f in lists(c.home("T2"), T2I) if f.get("function_id") not in have]


def _r208(c):
    l2 = {e.get("source_process_id") for e in lists(c.home("T5"), T5L2)}
    return [
        (p, "a Level-1 process with no Level-2 expansion")
        for e in lists(c.home("T5"), T5L1)
        for p in (e.get("level_1_internal_processes") if isinstance(e.get("level_1_internal_processes"), list) else [])
        if p not in l2
    ]


def _r209(c):
    t3, t4, t5 = c.home("T3"), c.home("T4"), c.home("T5")
    concepts = {e.get("concept_id") for e in lists(t4, T4C)}
    l1proc = {p for e in lists(t5, T5L1) for p in (e.get("level_1_internal_processes") or []) if isinstance(p, str)}
    entities_ = {e.get("object_id") for e in _entities(c)}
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


def _r211(c):
    v = at(c.home("T5"), "/clustering_analysis/representation/cell_suppression_applied")
    return [] if v is True else [("/clustering_analysis/representation/cell_suppression_applied", f"is {v if v is not MISSING else 'missing'}, not true")]


_PHASE_ELEM_SPECS = (
    ("FF.R067", ElemSpec("T1", ((T1E, obj({"name": ("re", "^[A-Z]")})),), ENT_ID)),
    ("FF.R068", ElemSpec("T1", ((T1E, obj({"decomposition_level": ("irange", 0, 4)})),), ENT_ID)),
    ("FF.R070", ElemSpec("T1", ((T1E, obj({}, {"attributes": ("map", obj({}, {"states": lst("str")}))})),), ENT_ID)),
    ("FF.R071", ElemSpec("T1", ((T1E, obj({}, {"attributes": ("map", obj({}, {"category": shape_enum("physical", "electrical", "logical")}))})),), ENT_ID)),
    ("FF.R072", ElemSpec("T1", ((T1E, obj({"is_physical": "bool"})),), ENT_ID)),
    ("FF.R073", ElemSpec("T1", ((T1E, obj({"decomposability": shape_enum("discrete", "modular", "integral")})),), ENT_ID)),
    ("FF.R074", ElemSpec("T1", ((T1E, obj({}, {"formal_relationships": lst(obj({"target_entity_id": "str", "kind": "str", "label": "str", "is_physical": "bool"}, {"glossary_ref": SOURCE_REF}))})),), ENT_ID)),
    ("FF.R075", ElemSpec("T1", ((T1E, obj({}, {"formal_relationships": lst(obj({"kind": shape_enum(*FREL_KINDS)}))})),), ENT_ID)),
    ("FF.R080", ElemSpec("T1", (("/interfaces", obj({"interface_id": "str", "boundary_side_entity_id": "str", "external_entity_id": "str", "formal_relationship_ref": "str", "description": "str"})),), ident_key("interface_id"), mode="optional")),
    ("FF.R081", ElemSpec("T1", (("/accompanying_systems", obj({"entity_id": "str", "name": "str", "role": "str"})),), ident_key("entity_id"), mode="optional")),
    ("FF.R082", ElemSpec("T1", (("/use_context_entities", obj({"entity_id": "str", "name": "str", "establishes": "str"})),), ident_key("entity_id"), mode="optional")),
    ("FF.R083", ElemSpec("T1", (("/use_context_entities", obj({"establishes": shape_enum("place", "informs_function", "influences_design")})),), ident_key("entity_id"), mode="optional")),
    ("FF.R088", ElemSpec("T2", ((T2I, obj({"function_id": "str", "process": "str", "operand": "str", "instrument_form_ref": "str"})),), ident_key("function_id"), minimum=1)),
    ("FF.R089", ElemSpec("T2", ((T2I, obj({}, {"blueprint_ref": shape_enum(*BLUEPRINTS)})),), ident_key("function_id"))),
    ("FF.R090", ElemSpec("T2", (("/functional_interactions", obj({k: "str" for k in ("interaction_id", "from_process_id", "to_process_id", "shared_operand", "relationship")})),), ident_key("interaction_id"), mode="optional")),
    ("FF.R091", ElemSpec("T2", (("/functional_interactions", obj({"relationship": shape_enum(*INTERACTION_KINDS)})),), ident_key("interaction_id"), mode="optional")),
    ("FF.R092", ElemSpec("T2", (("/functional_interactions", obj({}, {"interaction_kind": shape_enum("data", "control")})),), ident_key("interaction_id"), mode="optional")),
    ("FF.R093", ElemSpec("T2", (("/po_array", obj({"cells": ("map", shape_enum(*PO_CELLS))})),), ident_key("process_id"), mode="optional")),
    ("FF.R095", ElemSpec("T2", (("/value_pathway", obj({"step_index": ("irange", 0, 10 ** 9), "process_id": "str", "operand_id": "str", "relationship": shape_enum(*INTERACTION_KINDS)})),), ident_ptr, minimum=1)),
    ("FF.R099", ElemSpec("T3", ((T3M, obj({"map_id": "str", "process_id": "str", "operand_id": "str", "pattern_statement": "str", "instrument_form_ids": lst("str")})),), ident_key("map_id"), minimum=1)),
    ("FF.R100", ElemSpec("T3", ((T3M, obj({"mapping_cardinality": shape_enum(*CARDINALITIES)})),), ident_key("map_id"))),
    ("FF.R101", ElemSpec("T3", ((T3M, obj({}, {"structure_exception": shape_enum(*STRUCTURE_EXCEPTIONS)})),), ident_key("map_id"))),
    ("FF.R103", ElemSpec("T3", (("/non_idealities", obj({"kind": "str", "description": "str"}, {"added_operand_ids": lst("str"), "added_process_ids": lst("str"), "added_form_ids": lst("str")})),), ident_ptr, mode="optional")),
    ("FF.R104", ElemSpec("T3", (("/non_idealities", obj({"kind": shape_enum(*NON_IDEALITIES)})),), ident_ptr, mode="optional")),
    ("FF.R105", ElemSpec("T3", (("/interfaces", obj({k: "str" for k in ("interface_id", *SPEC_FIELDS)})),), ident_key("interface_id"), mode="optional")),
    ("FF.R106", ElemSpec("T3", (("/interfaces", obj({"interface_kind": shape_enum("androgynous", "compatible")})),), ident_key("interface_id"), mode="optional")),
    ("FF.R110", ElemSpec("T3", (("/full_dsm_block_derivations", obj({"block_kind": shape_enum(*BLOCK_KINDS)})),), ident_ptr)),
    ("FF.R122", ElemSpec("T4", ((T4C, obj({k: "str" for k in ("concept_id", "specific_operand", "specific_process", "specific_instrument", "operand_specialization_kind", "process_specialization_kind", "concept_naming_convention", "concept_name", "source_process_id")})),), ident_key("concept_id"), minimum=1)),
    ("FF.R123", ElemSpec("T4", ((T4C, obj({"concept_naming_convention": shape_enum(*NAMING)})),), ident_key("concept_id"))),
    ("FF.R124", ElemSpec("T4", ((T4C, obj({"operand_specialization_kind": shape_enum(*OPERAND_SPEC)})),), ident_key("concept_id"))),
    ("FF.R125", ElemSpec("T4", ((T4C, obj({"process_specialization_kind": shape_enum(*PROCESS_SPEC)})),), ident_key("concept_id"))),
    ("FF.R127", ElemSpec("T4", (("/morphological_matrix/integrated_concepts", obj({"concept_name": "str", "aggregate_rationale": "str", "selections": ("map", "str")})),), ident_ptr, minimum=2)),
    ("FF.R135", ElemSpec("T5", ((T5Q, obj({"question_id": "str", "phase_source": "str", "field_reference": "str", "awaiting_input": "bool"}, {"note": "str"})),), ident_key("question_id"))),
    ("FF.R137", ElemSpec("T5", ((T5L1, obj({"expansion_id": "str", "source_concept_id": "str", "inherited_intent": "str", "decomposition_level": ("lit", 1), "level_1_internal_processes": lst("str", 1)}, _LISTS1)),), ident_key("expansion_id"), minimum=1)),
    ("FF.R138", ElemSpec("T5", ((T5L2, obj({"expansion_id": "str", "source_process_id": "str", "inherited_intent": "str", "decomposition_level": ("lit", 2), "level_2_internal_processes": lst("str", 1)}, {k: lst("str") for k in ("level_2_internal_operands", "level_2_form_decomposition")})),), ident_key("expansion_id"), minimum=1)),
    ("FF.R139", ElemSpec("T5", ((T5L1, obj({"decomposition_level": ("irange", 1, 2)})), (T5L2, obj({"decomposition_level": ("irange", 1, 2)}))), ident_key("expansion_id"))),
    ("FF.R194", ElemSpec("T2", (("/functional_interactions", obj({"interaction_kind": shape_enum("data", "control")})),), ident_key("interaction_id"), mode="optional")),
)

_PHASE_VALUE_SPECS = (
    ("FF.R084", ("T1", "/glossary_refs"), GLOSSARY),
    ("FF.R086", ("T2", "/primary_external_function"), PRIMARY),
    ("FF.R102", ("T3", "/architecture_layers"), obj({"value_operands": lst("str"), "value_processes": lst("str"), "value_instruments": lst("str"), "supporting_processes": lst(lst("str")), "supporting_instruments": lst(lst("str"))})),
    ("FF.R107", ("T3", "/operational_behavior"), obj({"operator": obj({"kind": "str", "role_description": "str"}), "sequence": lst("str"), "clock_time_critical": "bool"}, {"parallel_threads": lst(lst("str")), "timing_constraints": lst("str")})),
    ("FF.R108", ("T3", "/operational_behavior"), obj({"operator": obj({"kind": shape_enum("active", "supervisory", "absent_but_essential")})})),
    ("FF.R109", ("T3", "/full_dsm"), obj({k: ("map", ("map", "str")) for k in BLOCK_KINDS})),
    ("FF.R115", ("T3", "/form_count_ratio"), ("range", 0, math.inf)),
    ("FF.R121", ("T4", "/solution_neutral_function"), obj({k: "str" for k in ("beneficiary", "need", "solution_neutral_operand", "benefit_related_attribute", "solution_neutral_process", "intent_statement")}, {"other_operand_attributes": lst("str"), "process_attributes": lst("str")})),
    ("FF.R126", ("T4", "/morphological_matrix"), obj({"internal_processes": lst("str", 1), "instruments_per_process": ("map", lst("str"))})),
    ("FF.R128", ("T4", "/concept_of_operations"), obj({"sequence": lst("str", 2), "operator_actions": lst(obj({"actor": "str", "action": "str", "step_index": ("irange", 0, 10 ** 9)}))}, {"coordinated_systems": lst("str")})),
    ("FF.R129", ("T4", "/concept_of_operations"), obj({"good_or_service": shape_enum("good", "service")})),
    ("FF.R140", ("T5", "/clustering_analysis"), obj({"basis": "str", "representation": obj({"matrix_source": "str", "cell_suppression_applied": "bool"}), "algorithm": "str", "algorithm_reference": "str", "clusters": lst(CLUSTER, 1), "time_based_vs_coupling_comparison": obj({"first_attempt_clusters": lst(CLUSTER), "coupling_attempt_clusters": lst(CLUSTER), "chosen": "str", "chosen_rationale": "str"})})),
    ("FF.R141", ("T5", "/clustering_analysis"), obj({"basis": shape_enum(*CLUSTER_BASES)})),
    ("FF.R142", ("T5", "/clustering_analysis"), obj({"representation": obj({"matrix_source": shape_enum("po", "pf", "ff")})})),
    ("FF.R143", ("T5", "/clustering_analysis"), obj({"algorithm": shape_enum("thebeau", "other")})),
    ("FF.R144", ("T5", "/clustering_analysis"), obj({"time_based_vs_coupling_comparison": obj({"chosen": shape_enum("time_based", "coupling_based")})})),
    ("FF.R145", ("T5", "/clustering_analysis"), obj({"time_based_vs_coupling_comparison": obj({"chosen_rationale": ("minlen", 1)})})),
    ("FF.R146", ("T5", "/modularization_review_state"), shape_enum(*REVIEW_STATES)),
)

_CUSTOM_PHASE_RULES = (
    ("FF.R064", _tag_fn("T1", mode="no_glossary")), ("FF.R085", _tag_fn("T2")),
    ("FF.R098", _tag_fn("T3")), ("FF.R120", _tag_fn("T4")), ("FF.R134", _tag_fn("T5")),
    ("FF.R136", _count_fn(("T5", T5Q), lambda v: len(v) >= 20, "holds fewer than 20 rows")),
    ("FF.R065", _r065), ("FF.R066", _r066), ("FF.R069", _r069), ("FF.R076", _r076),
    ("FF.R077", _r077), ("FF.R078", _r078), ("FF.R079", _r079), ("FF.R087", _r087),
    ("FF.R094", _r094), ("FF.R096", _r096), ("FF.R097", _r097), ("FF.R111", _r111),
    ("FF.R112", _r112), ("FF.R113", _r113), ("FF.R114", _r114), ("FF.R116", _r116),
    ("FF.R117", _r117), ("FF.R118", _r118), ("FF.R119", _r119), ("FF.R130", _r130),
    ("FF.R131", _r131), ("FF.R132", _r132), ("FF.R133", _r133), ("FF.R147", _r147),
    ("FF.R148", _r148), ("FF.R149", _r149), ("FF.R180", _r180), ("FF.R181", _r181),
    ("FF.R183", _r183), ("FF.R185", _r185), ("FF.R186", _r186), ("FF.R188", _r188),
    ("FF.R190", _r190), ("FF.R192", _r192), ("FF.R197", _r197), ("FF.R198", _r198),
    ("FF.R199", _r199), ("FF.R200", _r200), ("FF.R201", _r201), ("FF.R204", _r204),
    ("FF.R208", _r208), ("FF.R209", _r209), ("FF.R211", _r211),
)


def build_phase_rules():
    """Return rule dict for FF.R064..FF.R149 and FF.R180..FF.R211."""
    rules = {rid: elem_fn(spec) for rid, spec in _PHASE_ELEM_SPECS}
    rules.update({rid: value_fn(hp, shape) for rid, hp, shape in _PHASE_VALUE_SPECS})
    rules.update(_CUSTOM_PHASE_RULES)
    return rules
