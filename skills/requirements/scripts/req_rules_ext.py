"""Requirements stage rules REQ.R101..REQ.R182 (engine, needs/goals, writing, traceability, artifacts)."""
from __future__ import annotations

import pathlib
import re
import sys

_HERE = str(pathlib.Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from req_core import (  # noqa: E402
    ALL3, AUDIT, FLOWS_FILE, ISO_DATE, NEEDS_GOALS, P, POP, TEXTED, FieldQuery,
    NotRun, all_req_ids, artifact, as_list, dicts, engine_decisions, engine_file,
    engine_map, field_issues, is_num, js_str, pinned, rid_of, str_list,
    strings_of, system_steps, text_ok, tv, typed,
)

GOAL_KEYS = ("addresses_need", "achievable_with_budget", "measurable", "tradable_under_constraint", "agreed_among_stakeholders")
VAGUE = re.compile(r"\b(quickly|fast|efficiently|as needed|when appropriate|appropriate)\b", re.I)
OPINION = re.compile(r"\b(user-friendly|intuitive|elegant|beautiful|easy to use|seamless|robust|reliable)\b", re.I)
CONSTANT_TOKEN = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
INLINE_NUMBER = re.compile(r"(?<![A-Za-z0-9_.\-])\d+(?:[.,]\d+)*(?![A-Za-z0-9_])")
NUMBER_WORDS = frozenset({
    "ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN",
    "ELEVEN", "TWELVE", "TWENTY", "THIRTY", "FORTY", "FIFTY", "SIXTY", "HUNDRED", "THOUSAND", "MILLION",
})
TECH_NAMES = frozenset({"postgres", "kafka", "redis"})
FUNCTION_NAME = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*){1,3}$")
DELVING_KEYS = ("contractor_test_gaps", "lens_gaps", "category_gaps", "new_requirements_added", "new_constants_needed", "ucbd_updates_needed")
TEMPLATE_FIELDS = (
    "project_name", "document_id", "document_type", "status", "last_update", "target_release",
    "confidentiality", "created_date", "target_release_2", "author", "approvers", "stakeholders",
    "supersedes", "linked_ticket", "parent_okr", "regulatory_refs",
)
DIMENSIONS = ("benefit_intensity", "detriment", "urgency", "awareness", "coupling", "supply_availability")


def _rule_values(spec):
    return {(r.get("default", r))["rule_id"]: (r.get("default", r))["value"] for r in spec["function"]["rules"]}


def _engine_target_fn(target):
    def run(c):
        decisions = c.engine()
        values = _rule_values(engine_decisions()[target])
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
    return run


def _decision_id(d, i):
    return str(d["decision_id"]) if isinstance(d.get("decision_id"), str) else f"#{i}"


def _final_confidence_ok(d):
    mods = d.get("modifiers_applied")
    if not (is_num(d.get("base_confidence")) and is_num(d.get("final_confidence")) and isinstance(mods, list)
            and all(isinstance(m, dict) and is_num(m.get("delta")) for m in mods)):
        return False
    return abs(min(1.0, max(0.0, d["base_confidence"] + sum(m["delta"] for m in mods))) - d["final_confidence"]) <= 1e-9


def _threshold_of(d):
    spec = engine_decisions().get(d.get("target_field")) if isinstance(d.get("target_field"), str) else None
    return (spec or {}).get("auto_fill_threshold", 0.9)


def _routed_ok(d):
    if not (is_num(d.get("final_confidence")) and isinstance(d.get("auto_filled"), bool) and isinstance(d.get("needs_user_input"), bool)):
        return False
    meets = d["final_confidence"] >= _threshold_of(d) - 1e-9
    return d["auto_filled"] == meets and d["needs_user_input"] == (not meets)


def _recorded_ok(d):
    return (isinstance(d.get("target_field"), str) and "matched_rule_id" in d and (d["matched_rule_id"] is None or isinstance(d["matched_rule_id"], str))
            and isinstance(d.get("inputs_used"), dict) and isinstance(d.get("modifiers_applied"), list) and is_num(d.get("final_confidence"))
            and isinstance(d.get("math_trace"), str))


def _options_ok(d):
    if d.get("needs_user_input") is not True:
        return True
    opts = d.get("computed_options")
    return isinstance(opts, list) and len(opts) <= 3 and all(
        isinstance(o, dict) and (is_num(o.get("value")) or isinstance(o.get("value"), str)) and is_num(o.get("confidence"))
        and isinstance(o.get("rationale"), str) for o in opts)


def _question_ok(d):
    if d.get("matched_rule_id") is not None and d.get("needs_user_input") is not True:
        return True
    fallback = (engine_decisions().get(d.get("target_field")) or {}).get("fallback", {}) if isinstance(d.get("target_field"), str) else {}
    q = d.get("question_id")
    return text_ok(q) and (not fallback.get("question_id") or q == fallback["question_id"])


def _r112(c):
    targets = {d["target_field"] for d in engine_file("m2-nfr")["decisions"]}
    out = []
    for i, d in enumerate(c.engine()):
        if d.get("target_field") not in targets or d.get("value") is None:
            continue
        hits = [n for n in c.nfr if n.get("engine_target_field") == d["target_field"]]
        if len(hits) != 1 or tv(hits[0]) is None or js_str(tv(hits[0]).get("value")) != js_str(d["value"]):
            out.append(_decision_id(d, i))
    return out


def _r114(c):
    flows = dicts(c.upstream_one("data-flows", FLOWS_FILE).get("entries"))
    cited = {n["derived_from"]["ref"] for n in c.nfr if typed(n, "data_flow")}
    return [str(f.get("id")) for f in flows if (f.get("pii_class") not in (None, "none") or f.get("criticality") in ("high", "critical"))
            and f.get("id") not in cited]


def _r115(c):
    parsed = [(int(m.group(1)), i) for i, n in enumerate(c.nfr)
              for m in (re.match(r"^NFR\.(\d+)$", n["req_id"]) if isinstance(n.get("req_id"), str) else None,) if m]
    in_order = {i for rank, (num, i) in enumerate(sorted(parsed), 1) if num == rank}
    return [rid_of(n, i) for i, n in enumerate(c.nfr) if i not in in_order]


def _r117(c):
    c.engine()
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


def _r119(c):
    status = c.con.get("status")
    if status not in ("ok", "needs_user_input"):
        return [f"{c.con_name}: status is {status!r}, not ok or needs_user_input"]
    targets = [d["target_field"] for d in engine_file("m2-constants")["decisions"]]
    engine = {d.get("target_field"): d for d in c.engine()}
    ready = all(t in engine and engine[t].get("status") == "ready" for t in targets)
    return [] if (status == "ok") == ready else [f"{c.con_name}: status is {status} while {'every' if ready else 'not every'} engine decision is ready"]


def _cw_items(c, key):
    return [(n, d, i, x) for n, d in artifact(c, "needs_goals") for i, x in enumerate(as_list(d.get(key)))]


def _cw_schema(key):
    return pinned(NEEDS_GOALS)["properties"][key]["items"]


def _cw_id(loc, x, idkey):
    n, key, i = loc
    return f"{n}#{x.get(idkey)}" if isinstance(x, dict) and isinstance(x.get(idkey), str) else f"{n}#/{key}/{i}"


def _cw_fn(key_id, test):
    key, idkey = key_id
    return lambda c: [_cw_id((n, key, i), x, idkey) for n, d, i, x in _cw_items(c, key) if not (isinstance(x, dict) and test(x, d))]


def _cw_fields_fn(key_id, names):
    key, _idkey = key_id
    return _cw_fn(key_id, lambda x, _d: not field_issues(x, FieldQuery(_cw_schema(key), names)))


def _r120(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        if d.get("_schema") != pinned(NEEDS_GOALS)["properties"]["_schema"]["const"]:
            out.append(f"{n}: _schema is {d.get('_schema')!r}")
        out += [f"{n}: {k} needs at least one entry" for k in ("beneficiaries", "stakeholders", "needs", "goals")
                if not (isinstance(d.get(k), list) and d[k])]
    return out


def _r127(c):
    flow = [_cw_id((n, "value_flows", i), x, "flow_id") for n, _d, i, x in _cw_items(c, "value_flows")
            if not (isinstance(x, dict) and not field_issues(x, FieldQuery(_cw_schema("value_flows"), ("flow_id", "from_stakeholder_id", "to_stakeholder_id", "description", "weight"))))]
    loop = [_cw_id((n, "value_loops", i), x, "loop_id") for n, _d, i, x in _cw_items(c, "value_loops")
            if not (isinstance(x, dict) and not field_issues(x, FieldQuery(_cw_schema("value_loops"), ("loop_id", "loop_weight_product", "closed", "rationale")))
                    and str_list(x.get("flow_ids")))]
    return flow + loop


def _r130(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        known = {f["flow_id"] for f in dicts(d.get("value_flows")) if isinstance(f.get("flow_id"), str)}
        out += [f"{n}: loop {lp.get('loop_id')} names flow {fid}, which is not a value flow" for lp in dicts(d.get("value_loops"))
                for fid in as_list(lp.get("flow_ids")) if not isinstance(fid, str) or fid not in known]
    return out


def _r137(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        ps = d.get("problem_statement")
        if not isinstance(ps, dict):
            out.append(f"{n}: problem_statement is missing")
            continue
        out += [f"{n}: problem_statement {p}" for p in field_issues(ps, FieldQuery(pinned(NEEDS_GOALS)["properties"]["problem_statement"],
                                                                                  ("f16_numeric_grounding", "numeric_anchors", "rationale")))]
        if not isinstance(ps.get("statement"), str):
            out.append(f"{n}: problem_statement statement is missing")
    return out


def _r140(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        goals = dicts(d.get("goals"))
        ratio = sum(1 for g in goals if as_list(g.get("inconsistent_with"))) / len(goals) if goals else 0
        if len(goals) > 7 and ratio > 0.3:
            out.append(f"{n}: {len(goals)} goals, {round(ratio * 100)} percent inconsistent")
    return out


def _complete(d):
    return d.get("_phase_status") == "complete"


def _function_name_ok(name):
    return bool(FUNCTION_NAME.match(name)) and not (TECH_NAMES & set(name.split("_")))


def _name_states_meaning(name):
    return not any(t.isdigit() or t in NUMBER_WORDS for t in name.split("_"))


def _r147(c):
    if not isinstance(c.req.get("retired_indexes"), list):
        raise NotRun("R148 blocks it: the requirements file has no retired_indexes list to compare with")
    retired = {i for x in c.req["retired_indexes"] for i in (x.get("index") if isinstance(x, dict) else x,) if isinstance(i, str)}
    return [f"{rid_of(r, i)}: {r['req_id']} is retired and in use again" for k in TEXTED for i, r in enumerate(POP[k](c))
            if isinstance(r.get("req_id"), str) and r["req_id"] in retired]


def _r148(c):
    items = c.req.get("retired_indexes")
    if not isinstance(items, list):
        return [f"{c.req_name}: no retired_indexes array"]
    return [f"{c.req_name}#/retired_indexes/{i}: needs an index and a reason" for i, x in enumerate(items)
            if not (isinstance(x, dict) and text_ok(x.get("index")) and text_ok(x.get("reason")))]


def _r149(c):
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


def _r151(c):
    named = [(rid_of(r, i), r["abstract_function_name"]) for i, r in enumerate(c.fr) if isinstance(r.get("abstract_function_name"), str)]
    if not named:
        raise NotRun("R150 blocks it: no FR row has an abstract_function_name")
    return [i for i, n in named if not _function_name_ok(n)]


def _r157(c):
    named = [(rid_of(r, i), r["constant_name"]) for i, r in enumerate(c.par) if isinstance(r.get("constant_name"), str)]
    if not named:
        raise NotRun("R047 blocks it: no constant row has a constant_name")
    return [i for i, n in named if not _name_states_meaning(n)]


def _r158(c):
    items = c.con.get("conflicts_detected")
    if not isinstance(items, list):
        return [f"{c.con_name}: no conflicts_detected array"]
    names = {r["constant_name"] for r in c.par if isinstance(r.get("constant_name"), str)}
    return [f"{c.con_name}#/conflicts_detected/{i}: needs a concept, two or more constants that exist, and a question" for i, x in enumerate(items)
            if not (isinstance(x, dict) and text_ok(x.get("concept")) and text_ok(x.get("question")) and str_list(x.get("constants"))
                    and len(x["constants"]) >= 2 and set(x["constants"]) <= names)]


def _r159(c):
    req_ids = {r["req_id"] for k in TEXTED for r in POP[k](c) if isinstance(r.get("req_id"), str)}
    names = {r.get("constant_name") for r in c.par if isinstance(r.get("constant_name"), str)}
    texts = [r["text"] for k in TEXTED for r in POP[k](c) if isinstance(r.get("text"), str)]
    out = [rid_of(p, i) for i, p in enumerate(c.par)
           if not (isinstance(p.get("constant_name"), str) and any(re.search(rf"\b{re.escape(p['constant_name'])}\b", t) for t in texts)
                   and str_list(p.get("referenced_by")) and p["referenced_by"] and set(p["referenced_by"]) <= req_ids)]
    out += [rid_of(r, i) for k in TEXTED for i, r in enumerate(POP[k](c))
            if isinstance(r.get("text"), str) and any(t not in names for t in CONSTANT_TOKEN.findall(r["text"]))]
    return out


def _r162_rev(c):
    steps = system_steps(c)
    lacking = sum(1 for r in c.fr if not isinstance(r.get("text"), str))
    if lacking:
        raise NotRun(f"blocked by REQ.R013: {lacking} requirements have no text")
    texts = {" ".join(r["text"].split()) for r in c.fr}
    return [f"{rec}/{st}" for rec, st, action in steps if not (isinstance(action, str) and " ".join(action.split()) in texts)]


def _r163(c):
    known, out = all_req_ids(c), []
    for n, d in artifact(c, "delving"):
        gaps = d.get("contractor_test_gaps")
        if not isinstance(gaps, list):
            out.append(f"{n}: no contractor_test_gaps list")
            continue
        out += [f"{n}#/contractor_test_gaps/{i}: a gap needs new requirements that exist" for i, g in enumerate(gaps)
                if not (isinstance(g, dict) and str_list(g.get("new_requirements")) and g["new_requirements"] and set(g["new_requirements"]) <= known)]
    return out


def _r168(c):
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


def _r169(c):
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


def _r170(c):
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


def _r172(c):
    out = []
    for n, d in artifact(c, "context"):
        b = d.get("boundary")
        out += [f"{n}: {k} is missing" for k in ("system_name", "system_description") if not text_ok(d.get(k))]
        out += [f"{n}: {k} is missing or not a list" for k in ("use_cases", "scope_tree_functions") if not isinstance(d.get(k), list)]
        if not (isinstance(b, dict) and text_ok(b.get("the_system")) and isinstance(b.get("external_actors"), list)):
            out.append(f"{n}: boundary needs the_system and an external_actors list")
    return out


def _r178(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        named = {i for g in dicts(d.get("goals")) for i in as_list(g.get("source_need_ids")) if isinstance(i, str)}
        out += [f"{n}: must-have need {x.get('need_id')} is named by no goal" for x in dicts(d.get("needs"))
                if x.get("kano_category") == "must_have" and x.get("need_id") not in named]
    return out


def _r179(c):
    out = []
    for n, d in artifact(c, "needs_goals"):
        used = {f.get(k) for f in dicts(d.get("value_flows")) for k in ("from_stakeholder_id", "to_stakeholder_id") if isinstance(f.get(k), str)}
        out += [f"{n}: stakeholder {x.get('stakeholder_id')} is in no value flow and is not pre-operational" for x in dicts(d.get("stakeholders"))
                if x.get("stakeholder_id") not in used and x.get("pre_operational") is not True]
    return out


def _text_screen(rules, per, entry):
    rid, test = entry

    def run(c):
        rows = [(rid_of(r, i), r["text"]) for k in TEXTED for i, r in enumerate(POP[k](c)) if isinstance(r.get("text"), str)]
        if not rows:
            raise NotRun("R013 and R033 block it: no FR or NFR row has a text field")
        return [i for i, t in rows if not test(t)]

    rules[rid] = run
    per[rid] = (TEXTED, lambda r, _c: not isinstance(r.get("text"), str) or test(r["text"]), True)


def _add_record(rules, per, entry):
    rid, kinds, test = entry
    per[rid] = (kinds, test, True)
    rules[rid] = lambda c: [rid_of(r, i) for k in kinds for i, r in enumerate(POP[k](c)) if not test(r, c)]


def _register_engine_rules(rules, per):
    for row, target in (("101", "nfr.p95_latency_ms"), ("102", "nfr.throughput_qps"), ("103", "nfr.availability_target"),
                        ("104", "constants.pii_retention_days"), ("105", "constants.session_ttl_minutes"), ("106", "constants.rate_limit_per_min")):
        rules[P + row] = _engine_target_fn(target)
    for row, test in (("107", _final_confidence_ok), ("108", _routed_ok), ("109", _recorded_ok), ("110", _options_ok), ("111", _question_ok),
                      ("118", lambda d: d.get("status") != "needs_user_input" or (isinstance(d.get("computed_options"), list) and bool(d["computed_options"]) and text_ok(d.get("math_trace"))))):
        rules[P + row] = lambda c, t=test: [_decision_id(d, i) for i, d in enumerate(c.engine()) if not t(d)]
    rules[P + "112"], rules[P + "114"], rules[P + "115"], rules[P + "117"], rules[P + "119"] = _r112, _r114, _r115, _r117, _r119
    _add_record(rules, per, (P + "116", ("NFR",), lambda r, _c: isinstance(r.get("text"), str) and r["text"].startswith("The system shall ")))


def _register_cw_field_rules(rules):
    rules[P + "120"], rules[P + "127"], rules[P + "130"], rules[P + "137"], rules[P + "140"] = _r120, _r127, _r130, _r137, _r140
    for rid, key_id, names in (
        (P + "121", ("beneficiaries", "beneficiary_id"), ("beneficiary_id", "label", "value_proposition", "is_charitable")),
        (P + "122", ("stakeholders", "stakeholder_id"), ("stakeholder_id", "label", "rationale", "beneficiary_id")),
        (P + "123", ("stakeholders", "stakeholder_id"), ("category",)),
        (P + "124", ("needs", "need_id"), ("need_id", "label", "stakeholder_ids", "sn_triad", "expressed", "latent", "raw_quote", "interpreted", "prioritized")),
        (P + "125", ("needs", "need_id"), ("kano",)), (P + "126", ("needs", "need_id"), ("dimensions_count",)),
        (P + "128", ("value_flows", "flow_id"), ("kind",)), (P + "129", ("value_loops", "loop_id"), ("flow_ids",)),
    ):
        rules[rid] = _cw_fields_fn(key_id, names)


def _register_cw_pred_rules(rules):
    for rid, key_id, test in (
        (P + "131", ("goals", "goal_id"), lambda x, _d: not field_issues(x, FieldQuery(_cw_schema("goals"), ("goal_id", "label", "statement", "tradable", "overspecification_check", "inconsistent_with"))) and isinstance(x.get("criteria"), list)),
        (P + "132", ("goals", "goal_id"), lambda x, _d: isinstance(x.get("criteria"), list) and len(x["criteria"]) == 5),
        (P + "133", ("goals", "goal_id"), lambda x, _d: isinstance(x.get("criteria"), list) and all(isinstance(k, dict) and not field_issues(k, FieldQuery(_cw_schema("goals")["properties"]["criteria"]["items"], ("key",))) for k in x["criteria"])),
        (P + "134", ("goals", "goal_id"), lambda x, _d: isinstance(x.get("criteria"), list) and set(GOAL_KEYS) <= {k.get("key") for k in x["criteria"] if isinstance(k, dict)}),
        (P + "177", ("goals", "goal_id"), lambda x, _d: str_list(x.get("source_need_ids")) and bool(x["source_need_ids"])),
        (P + "180", ("value_loops", "loop_id"), lambda x, _d: str_list(x.get("path")) and bool(x["path"]) and x.get("closes_at_stakeholder_id") == x["path"][0]),
        (P + "181", ("needs", "need_id"), lambda x, _d: isinstance(x.get("dimensions"), dict) and all(is_num(x["dimensions"].get(k)) and 0 <= x["dimensions"][k] <= 1 for k in DIMENSIONS)),
    ):
        rules[rid] = _cw_fn(key_id, test)
    rules[P + "135"] = lambda c: [f"{n}: goal {g.get('goal_id')} has a criterion that is not satisfied" for n, d in artifact(c, "needs_goals") if _complete(d) for g in dicts(d.get("goals")) if not all(isinstance(k, dict) and k.get("satisfied") is True for k in as_list(g.get("criteria")))]
    rules[P + "136"] = lambda c: [f"{n}: a must-have need and no goal" for n, d in artifact(c, "needs_goals") if _complete(d) and any(x.get("kano") == "must_have" for x in dicts(d.get("needs"))) and len(as_list(d.get("goals"))) < 1]
    rules[P + "138"] = lambda c: [f"{n}: the problem statement is shorter than 20 characters or missing" for n, d in artifact(c, "needs_goals") if not (isinstance(d.get("problem_statement"), dict) and isinstance(d["problem_statement"].get("statement"), str) and len(d["problem_statement"]["statement"]) >= 20)]
    rules[P + "139"] = lambda c: [f"{n}: F-16 grounding is true and numeric_anchors is empty" for n, d in artifact(c, "needs_goals") if _complete(d) and isinstance(d.get("problem_statement"), dict) and d["problem_statement"].get("f16_numeric_grounding") is True and not as_list(d["problem_statement"].get("numeric_anchors"))]


def _register_writing_rules(rules, per):
    for entry in (
        (P + "141", ("FR",), lambda r, _c: isinstance(r.get("text"), str) and r["text"].startswith("The system shall ")),
        (P + "150", ("FR",), lambda r, _c: text_ok(r.get("abstract_function_name"))),
        (P + "153", ("PAR",), lambda r, _c: r.get("estimate_final") in ("Estimate", "Final")),
        (P + "154", ("PAR",), lambda r, _c: isinstance(r.get("date_update"), str) and bool(ISO_DATE.match(r["date_update"]))),
        (P + "155", ("PAR",), lambda r, _c: r.get("estimate_final") != "Final" or (isinstance(r.get("final_date"), str) and bool(ISO_DATE.match(r["final_date"])))),
        (P + "156", ("PAR",), lambda r, _c: text_ok(r.get("source")) and text_ok(r.get("owned_by")) and isinstance(r.get("notes"), str)),
        (P + "160", ("PAR",), lambda r, _c: isinstance(r.get("needs_user_input"), bool) and (r["needs_user_input"] or r.get("estimate_final") == "Final")),
        (P + "161", ALL3, lambda r, _c: not any(re.search(r"\b(TODO|TBD)\b", t) for t in strings_of(r))),
        (P + "162", ("FR",), lambda r, _c: isinstance(r.get("source_ucbd"), dict) and text_ok(r["source_ucbd"].get("artifact"))),
        (P + "175", AUDIT, lambda r, _c: isinstance(r.get("rewrite_history"), list) and all(isinstance(x, dict) and isinstance(x.get("original"), str) and isinstance(x.get("reason"), str) for x in r["rewrite_history"])),
    ):
        _add_record(rules, per, entry)
    for entry in ((P + "143", lambda t: not VAGUE.search(t)), (P + "144", lambda t: not OPINION.search(t)),
                  (P + "152", lambda t: not INLINE_NUMBER.search(CONSTANT_TOKEN.sub(" ", t)))):
        _text_screen(rules, per, entry)


def _register_artifact_rules(rules, per):
    per[P + "151"] = (("FR",), lambda r, _c: not isinstance(r.get("abstract_function_name"), str) or _function_name_ok(r["abstract_function_name"]), True)
    per[P + "157"] = (("PAR",), lambda r, _c: not isinstance(r.get("constant_name"), str) or _name_states_meaning(r["constant_name"]), True)
    rules.update({
        P + "147": _r147, P + "148": _r148, P + "149": _r149, P + "151": _r151, P + "157": _r157, P + "158": _r158,
        P + "159": _r159, P + "162.reverse": _r162_rev, P + "163": _r163, P + "168": _r168, P + "169": _r169,
        P + "170": _r170, P + "172": _r172, P + "178": _r178, P + "179": _r179,
        P + "166": lambda c: [f"{n}: {k} is missing or not a list" for n, d in artifact(c, "delving") for k in DELVING_KEYS if not isinstance(d.get(k), list)],
        P + "167": lambda c: [f"{n}: {k} is missing or has the wrong type" for n, d in artifact(c, "review") for k, kind in (("checklist_results", dict), ("deliverable_inventory", dict), ("metrics", dict), ("ready_for_module_3", bool)) if not isinstance(d.get(k), kind)],
        P + "171": lambda c: [f"{n}: hard_constraints is missing or not a list of strings" for n, d in artifact(c, "context") if not str_list(d.get("hard_constraints"))],
        P + "174": lambda c: [f"{c.req_name}: metadata.{k} is missing or not a string" for k in TEMPLATE_FIELDS if not isinstance((c.req.get("metadata") if isinstance(c.req.get("metadata"), dict) else {}).get(k), str)],
        P + "182": lambda c: [f"{n}: problem_statement.is_solution_neutral is missing or not a boolean" for n, d in artifact(c, "needs_goals") if not (isinstance(d.get("problem_statement"), dict) and isinstance(d["problem_statement"].get("is_solution_neutral"), bool))],
    })


def build_ext_rules():
    """Return (rules_dict, per_dict) for REQ.R101..REQ.R182."""
    rules, per = {}, {}
    _register_engine_rules(rules, per)
    _register_cw_field_rules(rules)
    _register_cw_pred_rules(rules)
    _register_writing_rules(rules, per)
    _register_artifact_rules(rules, per)
    return rules, per
