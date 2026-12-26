"""Requirements stage rules REQ.R001..REQ.R078 (envelope, rows, audit, delve, final review, handoff packet)."""
from __future__ import annotations

import math
import pathlib
import re
import sys

_HERE = str(pathlib.Path(__file__).resolve().parent)
_CHANGE_SCRIPTS = str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts")
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)

import stage_contract as SC  # noqa: E402
from req_core import (  # noqa: E402
    ALL3, AUDIT, BASE, FINAL, HANDOFF, ISO_8601, P, POP, FieldQuery, NotRun,
    artifact, as_list, audit_row, con_row, delve_row, derived_types, engine_map,
    field_issues, fr_row, is_num, js_str, math_schema, nested_issues, nfr_row,
    pinned, problem, rid_of, tv, typed,
)

PRIMITIVES = ("actions_per_uc", "bytes_in_per_action", "bytes_out_per_action", "freq_per_dau")


def _source_refs(r):
    refs = [r["source_ucbd"]] if isinstance(r.get("source_ucbd"), dict) else []
    return refs + [x for x in as_list(r.get("also_appears_in")) if isinstance(x, dict)]


def _derivation(r):
    md = r.get("math_derivation")
    if not isinstance(md, dict):
        return None, {}, None
    return md.get("formula") if isinstance(md.get("formula"), str) else "", md.get("inputs") if isinstance(md.get("inputs"), dict) else {}, md.get("result")


def _first_set(d, *keys):
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def _littles_law_ok(r, _c):
    _, inputs, result = _derivation(r)
    lam, w = _first_set(inputs, "lambda", "arrival_rate"), _first_set(inputs, "W", "wait_time")
    if not (is_num(lam) and is_num(w) and is_num(result)):
        return True
    expected = lam * w
    return abs(result - expected) <= max(1, abs(expected)) * 0.01


def _component_availabilities(inputs):
    raw = inputs.get("componentAvailabilities")
    if not isinstance(raw, str):
        return None
    parts = [s.strip() for s in raw.split(",") if s.strip()]
    try:
        nums = [float(s) for s in parts]
    except ValueError:
        return None
    return nums if nums and all(math.isfinite(n) for n in nums) else None


def _series_ok(r, _c):
    formula, inputs, result = _derivation(r)
    comps = _component_availabilities(inputs)
    if not (formula is not None and comps and is_num(result)
            and (re.search(r"Π\s*A_?i", formula, re.I) or re.search(r"series\s+availability", formula, re.I))):
        return True
    return abs(result - math.prod(comps)) <= 1e-6


def _parallel_ok(r, _c):
    formula, inputs, result = _derivation(r)
    comps = _component_availabilities(inputs)
    if not (formula is not None and comps and is_num(result)
            and (re.search(r"1\s*[-−]\s*Π\(?\s*1\s*[-−]\s*A_?i", formula, re.I) or re.search(r"parallel\s+availability", formula, re.I))):
        return True
    return abs(result - (1 - math.prod(1 - a for a in comps))) <= 1e-6


def _constant_ref_ok(r, c):
    t = tv(r)
    if t is None:
        return True
    ref_ = t.get("constant_ref")
    hit = next((p for p in c.par if isinstance(ref_, str) and p.get("constant_name") == ref_), None)
    return hit is not None and js_str(hit.get("value")) == js_str(t.get("value"))


def _narrated_number_ok(r, c):
    t, field = tv(r), r.get("engine_target_field")
    engine = engine_map(c)
    if not isinstance(field, str) or field not in engine or t is None or t.get("value") is None:
        return True
    return js_str(t["value"]) == js_str(engine[field].get("value"))


def _audit_pass_ok(r, _c):
    if not isinstance(r.get("audit_pass"), bool):
        return False
    blocking = any(isinstance(v, dict) and v.get("severity") in ("error", "critical") for v in as_list(r.get("violations")))
    return r["audit_pass"] == (not blocking)


def _severities():
    return audit_row()["properties"]["violations"]["items"]["properties"]["severity"]["enum"]


def _envelope_fn(names, path=()):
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
            out += [f"{name}: {p}" for p in field_issues(obj, FieldQuery(sch, names))]
        return out
    return run


def _root_fn(source, names):
    return lambda c: [f"{c.req_name}: {p}" for p in field_issues(c.req, FieldQuery(pinned(source), names))]


def _artifact_fn(name, schema_name, spec):
    names, path = spec
    return lambda c: [p for n, d in artifact(c, name) for p in nested_issues(d, FieldQuery(pinned(schema_name), names, path, f"{n}: "))]


def _carried_items(c):
    return [(n, i, x) for n, d in artifact(c, "ingest") for i, x in enumerate(as_list(d.get("carried_constants")))]


def _r010(c):
    out = []
    for n, i, x in _carried_items(c):
        ok = (isinstance(x, dict) and isinstance(x.get("name"), str) and (isinstance(x.get("value"), str) or is_num(x.get("value")))
              and ("unit" not in x or isinstance(x["unit"], str)))
        if not ok:
            out.append(f"{n}#/carried_constants/{i}: needs a name, a value (number or string) and an optional unit string")
    return out


def _r011(c):
    pattern = re.compile(pinned("phase-0-ingest")["properties"]["carried_constants"]["items"]["properties"]["name"]["pattern"])
    return [f"{n}#/carried_constants/{i}" for n, i, x in _carried_items(c)
            if not (isinstance(x, dict) and isinstance(x.get("name"), str) and pattern.search(x["name"]))]


def _r043(c):
    out = [] if isinstance(c.req.get("nfrs"), list) else [f"{c.req_name}: no nfrs array. The records sit under /nonfunctional_requirements"]
    if "system_name" in c.req and not isinstance(c.req["system_name"], str):
        out.append(f"{c.req_name}: system_name is not a string")
    return out


def _r061(c):
    if not is_num(c.req.get("coverage_score")):
        raise NotRun("R060 blocks it: the requirements file has no numeric coverage_score")
    return [] if 0 <= c.req["coverage_score"] <= 1 else [f"{c.req_name}: coverage_score {c.req['coverage_score']} is outside 0 to 1"]


def _flags(c):
    return [(n, i, f) for n, d in artifact(c, "final") for i, f in enumerate(as_list(d.get("review_flags")))]


def _r066(c):
    return [f"{n}#/review_flags/{i}: a flag needs flag_id, severity and message as strings, a target reference and a suggested_fix string if present"
            for n, i, f in _flags(c)
            if not (isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ("flag_id", "severity", "message"))
                    and ("suggested_fix" not in f or isinstance(f["suggested_fix"], str))
                    and ("target" not in f or (isinstance(f["target"], dict) and all(isinstance(f["target"].get(k), str)
                                                                                     for k in ("phase", "artifact", "relationship")))))]


def _r067(c):
    allowed = pinned(FINAL)["properties"]["review_flags"]["items"]["properties"]["severity"]["enum"]
    return [f"{n}#/review_flags/{i}: severity is not one of {', '.join(allowed)}" for n, i, f in _flags(c)
            if not (isinstance(f, dict) and f.get("severity") in allowed)]


def _r068(c):
    out = []
    for n, d in artifact(c, "final"):
        out += [f"{n}: {p}" for p in field_issues(d, FieldQuery(pinned(FINAL), ("reviewer", "reviewed_at")))]
        if isinstance(d.get("reviewed_at"), str) and not ISO_8601.match(d["reviewed_at"]):
            out.append(f"{n}: reviewed_at is not an ISO-8601 time")
    return out


def _r070(c):
    out = []
    for n, d in artifact(c, "packet"):
        out += nested_issues(d, FieldQuery(pinned(HANDOFF), PRIMITIVES, ("operational_primitives",), f"{n}: "))
        for prim in PRIMITIVES:
            out += nested_issues(d, FieldQuery(pinned(HANDOFF), ("value", "unit", "math_derivation"), ("operational_primitives", prim), f"{n}: {prim} "))
    return SC.uniq(out)


def _r071(c):
    return SC.uniq([p for n, d in artifact(c, "packet") for prim in PRIMITIVES
                    for p in nested_issues(d, FieldQuery(pinned(HANDOFF), ("value",), ("operational_primitives", prim), f"{n}: {prim} "))])


def _data_object_fn(field):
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
                out += [f"{n}#/data_objects/{i}: {p}" for p in (field_issues(o, FieldQuery(schema, (field,))) if isinstance(o, dict) else ["is not an object"])]
        return out
    return run


def _add_record(rules, per, entry):
    rid, kinds, test, intrinsic = entry
    per[rid] = (kinds, test, intrinsic)
    rules[rid] = lambda c: [rid_of(r, i) for k in kinds for i, r in enumerate(POP[k](c)) if not test(r, c)]


def _add_schema_field(rules, per, entry):
    rid, kinds, row_schema, names = entry
    _add_record(rules, per, (rid, kinds, lambda r, _c: not field_issues(r, FieldQuery(row_schema(), names)), True))


def _register_envelope_rules(rules):
    for rid, names, path in (
        (P + "001", ("_schema", "_output_path"), ()), (P + "002", ("_phase_status",), ()),
        (P + "003", ("phase_slug", "phase_name", "schema_version"), ("metadata",)),
        (P + "004", ("phase_number",), ("metadata",)), (P + "005", ("project_id", "project_name"), ("metadata",)),
        (P + "006", ("author", "generated_at", "generator", "revision"), ("metadata",)), (P + "007", ("_insertions",), ()),
    ):
        rules[rid] = _envelope_fn(names, path)
    rules[P + "009"] = lambda c: [f"{n}: {p}" for n, d in artifact(c, "ingest") for p in field_issues(d, FieldQuery(pinned("phase-0-ingest"), ("intake_summary",)))]
    rules[P + "010"], rules[P + "011"] = _r010, _r011
    rules[P + "031"] = lambda c: [] if isinstance(c.req.get("rows"), list) else [f"{c.req_name}: no rows array. The records sit under /functional_requirements"]


_BASE_RECORD_SPECS = (
    (P + "015", BASE, lambda r, _c: "source_ucbd" not in r or isinstance(r["source_ucbd"], dict), True),
    (P + "016", BASE, lambda r, _c: all(all(isinstance(x.get(k), str) for k in ("phase", "artifact", "relationship"))
                                        and ("note" not in x or isinstance(x["note"], str)) for x in _source_refs(r)), True),
    (P + "017", BASE, lambda r, _c: all(x.get("relationship") in fr_row()["properties"]["source_ucbd"]["properties"]["relationship"]["enum"]
                                        for x in _source_refs(r)), True),
    (P + "018", BASE, lambda r, _c: "also_appears_in" not in r or (isinstance(r["also_appears_in"], list) and all(isinstance(x, dict) for x in r["also_appears_in"])), True),
    (P + "019", ALL3, lambda r, _c: "math_derivation" not in r or isinstance(r["math_derivation"], dict), True),
    (P + "020", ALL3, lambda r, _c: "math_derivation" not in r or problem(math_schema(), r["math_derivation"]) is None, True),
    (P + "021", ("FR",), lambda r, _c: "derived_from" not in r or (isinstance(r["derived_from"], dict) and r["derived_from"].get("type") in derived_types()), True),
    (P + "022", ALL3, lambda r, _c: not typed(r, "fmea") or re.search(derived_types()["fmea"], r["derived_from"]["ref"]), True),
    (P + "023", ALL3, lambda r, _c: not typed(r, "data_flow") or re.search(derived_types()["data_flow"], r["derived_from"]["ref"]), True),
    (P + "024", ALL3, lambda r, _c: not typed(r, "functional_requirement") or re.search(derived_types()["functional_requirement"], r["derived_from"]["ref"]), True),
    (P + "025", ALL3, lambda r, _c: "derived_from" not in r or (isinstance(r["derived_from"], dict) and r["derived_from"].get("type") in derived_types()
                                                                and isinstance(r["derived_from"].get("ref"), str)), True),
    (P + "026", BASE, lambda r, _c: r.get("requirement_class") not in ("performance", "reliability", "scalability", "capacity") or isinstance(r.get("math_derivation"), dict), True),
    (P + "027", ALL3, _littles_law_ok, True), (P + "028", ALL3, _series_ok, True), (P + "029", ALL3, _parallel_ok, True),
)


def _register_base_record_rules(rules, per):
    for entry in ((P + "012", ("FR",), fr_row, ("req_id",)), (P + "013", ("FR",), fr_row, ("text",)),
                  (P + "014", ("FR",), fr_row, ("requirement_class",))):
        _add_schema_field(rules, per, entry)
    for entry in _BASE_RECORD_SPECS:
        _add_record(rules, per, entry)


def _register_schema_field_rules(rules, per):
    for entry in (
        (P + "032", ("NFR",), nfr_row, ("req_id",)), (P + "033", ("NFR",), nfr_row, ("text",)),
        (P + "034", ("NFR",), nfr_row, ("requirement_class",)), (P + "035", ("NFR",), nfr_row, ("derived_from",)),
        (P + "036", ("NFR",), nfr_row, ("target_value",)), (P + "038", ("NFR",), nfr_row, ("verification_method",)),
        (P + "039", ("NFR",), nfr_row, ("rationale",)), (P + "040", ("NFR",), nfr_row, ("status",)),
        (P + "041", ("NFR",), nfr_row, ("supersedes_v2",)), (P + "042", ("NFR",), nfr_row, ("engine_target_field",)),
        (P + "047", ("PAR",), con_row, ("constant_name",)), (P + "048", ("PAR",), con_row, ("value",)),
        (P + "049", ("PAR",), con_row, ("unit",)), (P + "051", ("PAR",), con_row, ("software_arch_decision",)),
        (P + "053", ("PAR",), con_row, ("req_id", "text", "requirement_class")),
        (P + "058", AUDIT, delve_row, ("fix_applied",)), (P + "059", AUDIT, delve_row, ("delve_notes",)),
    ):
        _add_schema_field(rules, per, entry)


def _register_nfr_and_audit_rules(rules, per):
    for entry in (
        (P + "037", ("NFR",), _constant_ref_ok, False),
        (P + "044", ("NFR",), lambda r, c: "engine_target_field" not in r or (isinstance(r["engine_target_field"], str) and r["engine_target_field"] in engine_map(c)), False),
        (P + "045", ("NFR",), lambda r, _c: "engine_target_field" not in r or (tv(r) is not None and tv(r).get("value") is not None), True),
        (P + "046", ("NFR",), _narrated_number_ok, False),
        (P + "050", ("PAR",), lambda r, _c: "software_arch_decision" not in r or isinstance(r["software_arch_decision"], dict), True),
        (P + "054", AUDIT, _audit_pass_ok, True),
        (P + "055", AUDIT, lambda r, _c: "violations" not in r or (isinstance(r["violations"], list) and all(isinstance(v, dict) and all(isinstance(v.get(k), str) for k in ("rule_id", "severity", "message")) for v in r["violations"])), True),
        (P + "056", AUDIT, lambda r, _c: all(isinstance(v, dict) and v.get("severity") in _severities() for v in as_list(r.get("violations"))), True),
    ):
        _add_record(rules, per, entry)
    rules[P + "043"] = _r043
    rules[P + "052"] = lambda c: [f"{c.con_name}: {p}" for p in field_issues(c.con, FieldQuery(pinned("phase-8-constants-table"), ("constants_namespace",)))]
    rules[P + "057"] = _root_fn("phase-7-rules-audit", ("audit_rule_set_version",))
    rules[P + "060"] = lambda c: [] if is_num(c.req.get("coverage_score")) else [f"{c.req_name}: coverage_score is missing or not a number"]
    rules[P + "061"] = _r061
    rules[P + "062"] = _root_fn("phase-9-delve-and-fix", ("coverage_math",))
    rules[P + "063"] = _root_fn("phase-9-delve-and-fix", ("uncovered_ucs",))


def _register_review_and_packet_rules(rules):
    rules[P + "064"] = _artifact_fn("final", FINAL, (("verdict",), ()))
    rules[P + "065"] = _artifact_fn("final", FINAL, (("verdict_rationale",), ()))
    rules[P + "066"], rules[P + "067"], rules[P + "068"] = _r066, _r067, _r068
    rules[P + "069"] = _artifact_fn("packet", HANDOFF, (("uc_id",), ()))
    rules[P + "070"], rules[P + "071"] = _r070, _r071
    for row, field in (("072", "duration_s"), ("073", "actions_count"), ("074", "burstiness"), ("075", "think_time_s")):
        rules[P + row] = _artifact_fn("packet", HANDOFF, ((field,), ("operational_primitives", "session_shape")))
    for row, field in (("076", "name"), ("077", "avg_size_bytes"), ("078", "persistence")):
        rules[P + row] = _data_object_fn(field)


def build_core_rules():
    """Return (rules_dict, per_dict) for REQ.R001..REQ.R078."""
    rules, per = {}, {}
    _register_envelope_rules(rules)
    _register_base_record_rules(rules, per)
    _register_schema_field_rules(rules, per)
    _register_nfr_and_audit_rules(rules, per)
    _register_review_and_packet_rules(rules)
    return rules, per
