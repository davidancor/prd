"""Schema lookups, root rules, and per-record rules for the use-case-behavior stage."""
import functools
import json
import pathlib
import re
import types

import stage_contract as SC

HERE = pathlib.Path(__file__).resolve().parent
REFS = HERE.parent / "references"
STAGE, PREFIX = "use-case-behavior", "UCB"
ARTIFACT, UPSTREAM = "use-case-behaviors-*.json", "use-cases"
SCHEMA_COMMIT = "cfa37cd7"
SCHEMA_SOURCE = "skills/activity-diagram/references/"
SCHEMA_FILES = types.MappingProxyType({
    3: "phase-3-ucbd-setup.schema.json",
    4: "phase-4-start-end-conditions.schema.json",
    5: "phase-5-ucbd-step-flow.schema.json",
    10: "phase-10-sysml-activity.schema.json",
})
READ_AT_CHECK = (3, 4, 5)
SCHEMA_PATHS = tuple(str(REFS / SCHEMA_FILES[p]) for p in READ_AT_CHECK)
BEHAVIOR_ID = r"^(p|cr)\d+-"
MODULE_ID = r"^(UC\d{2}|CC)$"
RECORD_ID = r"^((p|cr)\d+-.+|(UC\d{2}|CC)|EFF\.use-case-behavior\.CR-\d+)$"
CANVAS_REASON = "the activity canvas is not a stage artifact"
CONTEXT_REASON = "the context diagram is not an upstream copy of this stage"
BLOCKED_REASON = "UCB.R23 failed, so system and external steps cannot be told apart"
NO_METADATA_REASON = "the file has no metadata object, see UCB.R04 and UCB.R06"

ROWS = types.MappingProxyType({
    1: "stage", 2: "stage", 3: "stage", 4: "stage", 5: "stage", 6: "stage", 7: "stage", 9: "stage",
    10: "record", 11: "record", 12: "record", 13: "record", 14: "record", 15: "record", 16: "record",
    17: "record", 18: "record", 19: "record", 20: "record", 21: "record", 22: "record", 23: "record",
    24: "record", 25: "record", 26: "record", 27: "record", 28: "record", 29: "record", 30: "record",
    31: "stage", 32: "record", 33: "record", 34: "record", 35: "record", 36: "record", 37: "record",
    38: "stage", 39: "stage", 40: "stage", 41: "record", 42: "record", 43: "record", 44: "record",
    45: "record", 46: "record", 47: "record", 48: "record", 49: "record", 50: "stage", 51: "record",
    52: "stage", 53: "record", 54: "record", 56: "record", 57: "record", 58: "record", 60: "record",
    62: "record", 64: "record", 65: "stage", 66: "stage", 67: "stage", 68: "stage",
})
CANVAS_ROWS = tuple(range(31, 54)) + (64, 65, 66)
NOT_RUN = types.MappingProxyType({**{n: CANVAS_REASON for n in CANVAS_ROWS}, 57: CONTEXT_REASON})


def rule_id(n):
    return f"{PREFIX}.R{n:02d}"


def load_jsonschema():
    return SC.load_jsonschema()


@functools.lru_cache(maxsize=None)
def schema(phase):
    """A pinned c1v schema, in the Zod view: unknown keys are ignored."""
    return SC.zod_view(json.loads((REFS / SCHEMA_FILES[phase]).read_text(encoding="utf-8")))


@functools.lru_cache(maxsize=None)
def _subschema(phase, path):
    node = schema(phase)
    for key in path:
        if key == "[]":
            node = node["items"]
        else:
            if node.get("type") == "array":
                node = node["items"]
            node = node["properties"][key]
    return node


@functools.lru_cache(maxsize=None)
def _validator_at(phase, path):
    return SC.load_jsonschema().Draft7Validator(_subschema(phase, path))


def _ok(phase, path, value):
    return _validator_at(phase, path).is_valid(value)


def text(value):
    return isinstance(value, str) and value.strip() != ""


def _ok_text(phase, path, value):
    return _ok(phase, path, value) and (_subschema(phase, path).get("type") != "string" or text(value))


def pointer(base, error):
    return base + "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in error.absolute_path)


def natkey(value):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(value))]


def _root_required(key):
    path = (key,)

    def run(doc):
        if key not in doc:
            return [f"/{key} is missing"]
        return [] if _ok_text(5, path, doc[key]) else [f"/{key} is not valid"]

    return run


def _metadata_fields(keys=None, required=True):
    def run(doc):
        names = keys or [k for k in _subschema(5, ("metadata",))["required"] if k != "phase_number"]
        meta, out = doc.get("metadata"), []
        for k in names:
            if not isinstance(meta, dict) or k not in meta:
                if required:
                    out.append(f"/metadata/{k} is missing")
            elif not _ok_text(5, ("metadata", k), meta[k]):
                out.append(f"/metadata/{k} is not valid")
        return out

    return run


def r07(doc):
    return [] if isinstance(doc.get("ucbds"), list) else ["/ucbds is missing or is not a list"]


def r09(doc):
    if "_insertions" not in doc:
        return []
    errors = _validator_at(5, ("_insertions",)).iter_errors(doc["_insertions"])
    ordered = sorted(errors, key=lambda e: str(list(e.absolute_path)))
    return [pointer("/_insertions", e) + ": " + e.message[:200] for e in ordered]


def _walk_unresolved(value, where, out):
    if isinstance(value, dict):
        for k, item in value.items():
            here = where + "/" + k.replace("~", "~0").replace("/", "~1")
            if k == "needs_user_input" and item is True:
                out.append(here)
            _walk_unresolved(item, here, out)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _walk_unresolved(item, f"{where}/{i}", out)
    elif isinstance(value, str) and re.search(r"\b(TODO|TBD)\b", value):
        out.append(where)


def r68(doc):
    """No needs_user_input flag set, and no TODO or TBD word in any text of the artifact."""
    out = []
    _walk_unresolved(doc, "", out)
    return out


ROOT_RULES = types.MappingProxyType({
    1: _root_required("_schema"),
    2: _root_required("_output_path"),
    3: _root_required("_phase_status"),
    4: _metadata_fields(("phase_number",)),
    5: _metadata_fields(("revision",), required=False),
    6: _metadata_fields(),
    7: r07,
    9: r09,
    68: r68,
})


def steps_of(rec):
    steps = rec.get("steps")
    return steps if isinstance(steps, list) else None


def _item_path(*keys):
    return ("ucbds", "[]", *keys)


def _required_text(phase, key):
    path = _item_path(key)

    def run(rec):
        if key not in rec:
            return [f"{key} is missing"]
        return [] if _ok_text(phase, path, rec[key]) else [f"{key} is not valid"]

    return run


def _required_keys(where, obj, spec):
    phase, path, loose = spec
    if not isinstance(obj, dict):
        return [f"{where} is not an object"]
    out = []
    for k in _subschema(phase, path).get("required", ()):
        if k not in obj:
            out.append(f"{where}/{k} is missing")
        elif k in loose:
            out += [] if text(obj[k]) else [f"{where}/{k} is not valid"]
        elif not _ok_text(phase, (*path, k), obj[k]):
            out.append(f"{where}/{k} is not valid")
    return out


def _optional_keys(where, obj, spec):
    phase, path = spec
    if not isinstance(obj, dict):
        return []
    sub = _subschema(phase, path)
    skip = set(sub.get("required", ()))
    return [
        f"{where}/{k} is not valid"
        for k in sub["properties"]
        if k not in skip and k in obj and not _ok(phase, (*path, k), obj[k])
    ]


def _optional_list(key, each):
    def run(rec):
        if key not in rec:
            return []
        if not isinstance(rec[key], list):
            return [f"{key} is not a list"]
        return [p for i, item in enumerate(rec[key]) for p in each(f"{key}/{i}", item)]

    return run


def r15(rec):
    path = _item_path("also_appears_in", "[]")
    req_spec, opt_spec = (3, path, ("relationship",)), (3, path)
    return _optional_list("also_appears_in", lambda w, x: _required_keys(w, x, req_spec) + _optional_keys(w, x, opt_spec))(rec)


def r16(rec):
    path = _item_path("also_appears_in", "relationship")
    allowed = ", ".join(_subschema(3, path)["enum"])
    items = rec.get("also_appears_in") if isinstance(rec.get("also_appears_in"), list) else ()
    return [
        f"also_appears_in/{i}/relationship is not one of {allowed}"
        for i, item in enumerate(items)
        if isinstance(item, dict) and "relationship" in item and not _ok(3, path, item["relationship"])
    ]


def _condition_clauses(key):
    spec = (4, _item_path(key, "[]"), ())
    return _optional_list(key, lambda w, x: _required_keys(w, x, spec))


def condition_sources(rec):
    out = []
    for key in ("preconditions", "postconditions"):
        spec = (4, _item_path(key, "[]"))
        items = rec.get(key) if isinstance(rec.get(key), list) else ()
        for i, item in enumerate(items):
            out += _optional_keys(f"{key}/{i}", item, spec)
    return out


def r20(rec):
    path = _item_path("exit_criteria")
    return [] if "exit_criteria" not in rec or _ok(4, path, rec["exit_criteria"]) else ["exit_criteria is not valid"]


def r21(rec):
    return [] if steps_of(rec) else ["steps is missing, is not a list or is empty"]


def _each_step(check, need_list=True):
    def run(rec):
        steps = steps_of(rec)
        if steps is None:
            return ["steps is not a list"] if need_list else []
        return [
            p
            for i, step in enumerate(steps)
            for p in (check(f"steps/{i}", step) if isinstance(step, dict) else [f"steps/{i} is not an object"])
        ]

    return run


def _step_required(key, as_text=False):
    path = _item_path("steps", key)

    def check(where, step):
        if key not in step:
            return [f"{where}/{key} is missing"]
        valid = _ok_text(5, path, step[key]) if as_text else _ok(5, path, step[key])
        return [] if valid else [f"{where}/{key} is not valid"]

    return _each_step(check)


def _step_optional(*keys):
    paths = tuple((k, _item_path("steps", k)) for k in keys)
    return _each_step(
        lambda w, st: [f"{w}/{k} is not valid" for k, p in paths if k in st and not _ok(5, p, st[k])],
        False,
    )


def r25(rec):
    paths = tuple((k, _item_path("steps", k)) for k in ("system_response", "notes"))

    def check(where, step):
        errs = [f"{where}/{k} is not valid" for k, p in paths if k in step and not _ok(5, p, step[k])]
        if "step_budget_math" in step and not isinstance(step["step_budget_math"], dict):
            errs.append(f"{where}/step_budget_math is not an object")
        return errs

    return _each_step(check, False)(rec)


def r28(rec):
    return _each_step(
        lambda w, st: [f"{w}/step_budget_math is missing while step_budget_ms is set"]
        if "step_budget_ms" in st and "step_budget_math" not in st else [],
        False,
    )(rec)


def r29(rec):
    spec = (5, _item_path("steps", "step_budget_math"), ())
    return _each_step(
        lambda w, st: _required_keys(w + "/step_budget_math", st["step_budget_math"], spec)
        if "step_budget_math" in st else [],
        False,
    )(rec)


def r30(rec):
    spec = (5, _item_path("steps", "step_budget_math"))
    return _each_step(
        lambda w, st: _optional_keys(w + "/step_budget_math", st["step_budget_math"], spec)
        if "step_budget_math" in st else [],
        False,
    )(rec)


def r54(rec):
    return [
        f"steps/{i} is a system step that does not start with 'The system shall '"
        for i, st in enumerate(steps_of(rec) or ())
        if isinstance(st, dict) and st.get("actor") == "system"
        and not (isinstance(st.get("action"), str) and st["action"].startswith("The system shall "))
    ]


def r56(rec):
    steps = steps_of(rec) or ()
    return [
        f"steps/{i} is an external step that does not follow a system step"
        for i, st in enumerate(steps)
        if isinstance(st, dict) and st.get("actor") == "external"
        and not (i > 0 and isinstance(steps[i - 1], dict) and steps[i - 1].get("actor") == "system")
    ]


def r58(rec):
    notes = rec.get("notes")
    return [] if isinstance(notes, list) and any(text(x) for x in notes) else ["notes holds no note"]


def r60(rec):
    pre = rec.get("preconditions")
    return [f"{len(pre)} preconditions, the most is 4"] if isinstance(pre, list) and len(pre) > 4 else []


def r62(rec):
    steps = steps_of(rec)
    return [f"{len(steps)} steps, the most is 16"] if steps is not None and len(steps) > 16 else []


RECORD_RULES = types.MappingProxyType({
    10: _required_text(3, "uc_id"),
    11: _required_text(3, "uc_name"),
    12: _required_text(3, "actor"),
    13: _required_text(3, "trigger"),
    14: _required_text(3, "actor_goal"),
    15: r15,
    16: r16,
    17: _condition_clauses("preconditions"),
    18: _condition_clauses("postconditions"),
    19: condition_sources,
    20: r20,
    21: r21,
    22: _step_required("step_number"),
    23: _step_required("actor"),
    24: _step_required("action", True),
    25: r25,
    26: _step_optional("alternate_branch"),
    27: _step_optional("step_budget_ms"),
    28: r28,
    29: r29,
    30: r30,
    58: r58,
    60: r60,
    62: r62,
})
CHAIN_RULES = types.MappingProxyType({54: r54, 56: r56})


def record_problems(rec):
    """Every record rule of one behavior: row number -> problems. Chain rules run only when R23 holds."""
    out = {n: fn(rec) for n, fn in RECORD_RULES.items()}
    if not out[23]:
        out.update({n: fn(rec) for n, fn in CHAIN_RULES.items()})
    return out


def schema_item_errors(rec):
    errors = _validator_at(5, ("ucbds", "[]")).iter_errors(rec)
    return sorted(errors, key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def schema_root_errors(doc):
    root_doc = {k: v for k, v in doc.items() if k != "records"}
    if isinstance(root_doc.get("ucbds"), list):
        root_doc["ucbds"] = []
    errors = sorted(_validator_at(5, ()).iter_errors(root_doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))
    return [
        ("/" + "/".join(str(w) for w in e.absolute_path) if e.absolute_path else "(root)") + ": " + e.message[:300]
        for e in errors
    ]
