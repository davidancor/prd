"""Engine decision rules (FF.R150..FF.R179) for form_function.py."""
import functools
import json
import re
import types

from ff_core import (
    Blocked, ENGINE_DIR, MISSING, SC, STATUS_VALUES, TAGS, TOP_LEVEL, at, clip,
    ffbd_functions, is_num, lst, obj, shape_enum, sp,
)

STATIC_CLASS = types.MappingProxyType({
    "ff_persistence_layer": "persistence",
    "ff_compute_runtime": "compute",
    "ff_llm_provider": "llm",
})
TARGET = re.compile(r"^form_function_map\[(F\.\d+(?:\.\d+)*)\]\.chosen_form$")
KEYWORDS = (
    ("llm", ("llm", "gpt", "claude", "summariz", "classify", "embed", "rerank")),
    ("persistence", ("store", "persist", "registry", "database", "memory", "onboard", "maintain", "access", "collect")),
    ("compute", ("run", "gate", "generat", "regenerat", "process", "transform", "render", "comput", "dedup", "enforc", "valid")),
    ("interface", ("search", "fetch", "ingest", "publish", "email", "notify", "webhook", "approv", "serve", "deliver")),
)
FORM_ASSIGNMENT = obj({
    "value": "str", "confidence": ("range", 0, 1), "status": shape_enum(*STATUS_VALUES),
    "matched_rule_id": ("nullable", "str"), "grounding": shape_enum("final", "estimate"),
})
_FORM_ASSIGNMENT_NOVAL = obj({k: s for k, s in FORM_ASSIGNMENT[1].items() if k != "value"})


@functools.lru_cache(maxsize=None)
def engine(name):
    try:
        return json.loads((ENGINE_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SC.BadInput(f"the pinned engine file {name} cannot be read: {exc}") from exc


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


@functools.lru_cache(maxsize=None)
def class_of_rule():
    tpl_path = ENGINE_DIR / "templates" / "m5-form-classes.json"
    if not tpl_path.exists():
        return types.MappingProxyType({})
    return types.MappingProxyType({rid: cls for cls, spec in class_specs().items() for rid in rule_table(spec)})


def eval_decisions(c):
    e = c.home("E")
    ev = e.get("engine_evaluation")
    ds = ev.get("decisions") if isinstance(ev, dict) else None
    return [d for d in ds if isinstance(d, dict)] if isinstance(ds, list) else []


def spec_of(d):
    did = d.get("decision_id")
    if did in static_specs():
        return "static", STATIC_CLASS[did], static_specs()[did]
    if did in morph_specs():
        return "morph", None, morph_specs()[did]
    cls = class_of_rule().get(d.get("matched_rule_id"))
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


def _applied_modifiers_delta(applied, declared):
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
    return out, total


def confidence_problems(d, spec):
    declared = {m["when"]: m for m in spec.get("confidence_modifiers", [])}
    applied = d.get("modifiers_applied")
    if not isinstance(applied, list) or not is_num(d.get("base_confidence")) or not is_num(d.get("final_confidence")):
        return ["modifiers_applied, base_confidence or final_confidence is missing"]
    out, total = _applied_modifiers_delta(applied, declared)
    expect = min(1.0, max(0.0, d["base_confidence"] + total))
    if abs(d["final_confidence"] - expect) > 1e-9:
        out.append(f"final_confidence {d['final_confidence']} is not {round(expect, 6)}")
    default_id = next((r["default"]["rule_id"] for r in spec["function"]["rules"] if "default" in r), None)
    if (
        "rule_default_branch" in declared
        and d.get("matched_rule_id") == default_id
        and not any(isinstance(m, dict) and m.get("modifier") == "rule_default_branch" for m in applied)
    ):
        out.append("the default branch carries no rule_default_branch modifier")
    return out


def threshold_problem(d, spec, mode="ready_only"):
    thr = spec.get("auto_fill_threshold", 0.9)
    f = d.get("final_confidence")
    if not is_num(f):
        return ["final_confidence is missing"]
    if d.get("status") == "ready" and f < thr - 1e-9:
        return [f"ready at {f}, under the threshold {thr}"]
    if mode == "both" and f >= thr - 1e-9 and d.get("status") != "ready":
        return [f"{f} meets the threshold {thr} and the status is {d.get('status')}"]
    return []


def _family_rule(classes, check):
    return lambda c: [(dec_id(d), clip("; ".join(w))) for d, spec in form_decisions(c, classes) for w in [check(d, spec)] if w]


def _r157(c):
    out = []
    for d in eval_decisions(c):
        s = spec_of(d)
        if s and (w := threshold_problem(d, s[2])):
            out.append((dec_id(d), "; ".join(w)))
    return out


def _morph_rule(ids, check):
    def fn(c):
        out = []
        for d in eval_decisions(c):
            if d.get("decision_id") in ids:
                w = check(d, morph_specs()[d["decision_id"]])
                if w:
                    out.append((dec_id(d), clip("; ".join(w))))
        return out
    return fn


def _morph_value(d, spec):
    want_units = rule_table(spec).get(d.get("matched_rule_id"), {}).get("units")
    return follows_rule(d, spec) + ([] if d.get("units") in (None, want_units) else ["units differ"])


def _morph_confidence(d, spec):
    return confidence_problems(d, spec) + threshold_problem(d, spec, mode="both")


def _per_function(c):
    return [d for d in eval_decisions(c) if d.get("decision_id") not in morph_specs()]


def _target_function(d):
    m = TARGET.match(d.get("target_field", "")) if isinstance(d.get("target_field"), str) else None
    return m.group(1) if m else None


def _r163(c):
    top = {f for f in ffbd_functions(c) if TOP_LEVEL.match(f)}
    got = [_target_function(d) for d in _per_function(c)]
    out = [(f, "a top-level function with no decision") for f in sorted(top) if f not in got]
    return out + [(str(f), "a decision for a function that is not top-level") for f in got if f is not None and not TOP_LEVEL.match(f)]


def _r164(c):
    out = []
    for d in _per_function(c):
        f = _target_function(d)
        if f is None or d.get("decision_id") != "ff_" + f.replace(".", "_"):
            out.append((dec_id(d), f"decision_id {d.get('decision_id')!r} and target_field {d.get('target_field')!r} do not follow ff_F_N and form_function_map[F.N].chosen_form"))
    return out


def _r165(c):
    rule_classes = class_of_rule()
    return [
        (dec_id(d), f"matched rule {d.get('matched_rule_id')!r} belongs to none of the five form classes")
        for d in _per_function(c) if d.get("matched_rule_id") not in rule_classes
    ]


def _classify(name, description=""):
    hay = f"{name} {description or ''}"
    for cls, words in KEYWORDS:
        if any(re.search(r"\b" + w, hay, re.I) for w in words):
            return cls
    return "standard"


def _r166(c):
    fns, rule_classes = ffbd_functions(c), class_of_rule()
    out = []
    for d in _per_function(c):
        f, got = _target_function(d), rule_classes.get(d.get("matched_rule_id"))
        if f in fns and got is not None:
            want = _classify(str(fns[f].get("name", "")), fns[f].get("description"))
            if got != want and not (want == "llm" and got == "compute"):
                out.append((dec_id(d), f"the keyword table gives {want} for {f} and the matched rule is of class {got}"))
    return out


_CLASS_SPEC_SHAPE = obj(
    {"inputs": lst(obj({"name": "str", "source": "str"})), "function": obj({"type": ("lit", "decision_tree"), "rules": lst("any", 1)}),
     "auto_fill_threshold": ("range", 0, 1)},
    {"confidence_modifiers": lst(obj({"when": "str", "delta": "num"}), 0)},
)


def _class_spec_problems(v):
    rules = v.get("function", {}).get("rules") if isinstance(v, dict) and isinstance(v.get("function"), dict) else None
    why = sp(v, _CLASS_SPEC_SHAPE)
    if not why and not any(isinstance(r, dict) and "default" in r for r in rules):
        why.append("the rule list has no default rule")
    return why


def _r169(c):
    d = c.template_doc()
    if d is None:
        return [("(copy)", "the copy holds no class template document")]
    classes, want = d["classes"], ("persistence", "compute", "llm", "interface", "standard")
    out = [(k, "is not one of the five form classes") for k in classes if k not in want]
    out += [(k, "the template defines no such class") for k in want if k not in classes]
    for k in want:
        if k in classes and (why := _class_spec_problems(classes[k])):
            out.append((k, clip("; ".join(why))))
    return out


def _r170(c):
    e = c.tagged("E")
    if e is None:
        return [(TAGS["E"], "no document in the copy carries this _schema")]
    fa = at(e, "/payload/form_assignments")
    if not isinstance(fa, dict):
        return [("/payload/form_assignments", "is missing or not an object")]
    want = {f"form_function_map[{f}].chosen_form" for f in ffbd_functions(c) if TOP_LEVEL.match(f)}
    out = [(k, "a top-level function with no form assignment") for k in sorted(want) if k not in fa]
    return out + [(k, "an assignment that is not for a top-level function") for k in fa if k not in want]


def _r171(c):
    fa = at(c.home("E"), "/payload/form_assignments")
    if not isinstance(fa, dict):
        return [("/payload/form_assignments", "is missing or not an object")]
    return [
        (k, "carries no chosen form as value") for k, v in fa.items()
        if (isinstance(v, dict) and v.get("status") == "ready" and not (isinstance(v.get("value"), str) and v["value"])) or not isinstance(v, dict)
    ]


def _r172(c):
    fa = at(c.home("E"), "/payload/form_assignments")
    if not isinstance(fa, dict):
        return [("/payload/form_assignments", "is missing or not an object")]
    return [(k, clip("; ".join(w))) for k, v in fa.items() for w in [sp(v, _FORM_ASSIGNMENT_NOVAL)] if w]


def _r173(c):
    out = []
    for k, s in (("scale_tier", shape_enum("low", "medium", "high", "extreme")), ("archetype", ("nullable", "str"))):
        v = at(c.home("E"), f"/payload/{k}")
        w = ["is missing"] if v is MISSING else sp(v, s, k)
        if w:
            out.append((k, clip("; ".join(w))))
    return out


def _r174(c):
    alt = obj({"alternative_id": "str", "name": "str", "source": shape_enum("starter_stack", "ladder_rung", "existing")}, {"monthly_cost_usd": "num"})
    out = []
    for k, s in (("m5p5_candidates", lst("any")), ("m5p5_excluded", lst("any")), ("injected_alt_set", lst(alt))):
        v = at(c.home("E"), f"/payload/{k}")
        w = ["is missing"] if v is MISSING else sp(v, s, k)
        if w:
            out.append((k, clip("; ".join(w))))
    return out


def _r175(c):
    ev = at(c.home("E"), "/engine_evaluation")
    if not isinstance(ev, dict):
        return [("/engine_evaluation", "is missing")]
    out = []
    if not (isinstance(ev.get("errors"), list) and not ev["errors"]):
        out.append(("/engine_evaluation/errors", "is not an empty list"))
    if not (isinstance(ev.get("decisions"), list) and ev["decisions"]):
        out.append(("/engine_evaluation/decisions", "is empty"))
    return out


def _rule_values(cls, prefixes):
    def fn(c):
        ids = {r for r in rule_table(class_specs()[cls]) if any(r.startswith(p) for p in prefixes)}
        rule_classes = class_of_rule()
        out = []
        for d in eval_decisions(c):
            m = d.get("matched_rule_id")
            if m in ids:
                want = rule_table(class_specs()[rule_classes[m]])[m]["value"]
                if d.get("value") != want:
                    out.append((dec_id(d), f"rule {m} gives {want!r}, the decision holds {clip(d.get('value'), 40)!r}"))
        return out
    return fn


def _r179(c):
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
        out += [
            (dec_id(x), "no rule fits and the decision is not surfaced to the user")
            for x in eval_decisions(c) if x.get("matched_rule_id") is None and x.get("status") == "ready"
        ]
    return out


_ENGINE_RULES = (
    ("FF.R150", _family_rule({"persistence"}, follows_rule)),
    ("FF.R151", _family_rule({"compute"}, follows_rule)),
    ("FF.R152", _family_rule({"llm"}, follows_rule)),
    ("FF.R153", _family_rule(None, lambda d, _s: [] if d.get("missing_inputs") == [] else [f"missing_inputs is {clip(d.get('missing_inputs'), 60)}"])),
    ("FF.R154", _family_rule({"persistence"}, confidence_problems)),
    ("FF.R155", _family_rule({"compute"}, confidence_problems)),
    ("FF.R156", _family_rule({"llm"}, confidence_problems)),
    ("FF.R157", _r157),
    ("FF.R158", _morph_rule({"morpho_persistence_count_alternatives"}, _morph_value)),
    ("FF.R159", _morph_rule({"morpho_compute_count_alternatives"}, _morph_value)),
    ("FF.R160", _morph_rule({"morpho_total_combinations"}, lambda d, s: _morph_value(d, s) + ([] if d.get("status") != "ready" or d.get("value") in (240, 80, 24) else ["value is not 240, 80 or 24"]))),
    ("FF.R161", _morph_rule({"morpho_persistence_count_alternatives", "morpho_compute_count_alternatives"}, _morph_confidence)),
    ("FF.R162", _morph_rule({"morpho_total_combinations"}, _morph_confidence)),
    ("FF.R163", _r163), ("FF.R164", _r164), ("FF.R165", _r165), ("FF.R166", _r166),
    ("FF.R169", _r169), ("FF.R170", _r170), ("FF.R171", _r171), ("FF.R172", _r172),
    ("FF.R173", _r173), ("FF.R174", _r174), ("FF.R175", _r175),
    ("FF.R176", _rule_values("persistence", ("persistence_vector",))),
    ("FF.R177", _rule_values("interface", ("interface_sync_edge", "interface_async", "interface_container"))),
    ("FF.R178", _rule_values("standard", ("standard_",))),
    ("FF.R179", _r179),
)


def build_engine_rules():
    """Return rule dict for FF.R150..FF.R179."""
    return dict(_ENGINE_RULES)
