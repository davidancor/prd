#!/usr/bin/env python3
"""Owning script of the use-case-behavior stage. Python 3 standard library plus jsonschema.

  activity_diagram.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  activity_diagram.py check --copy <merged copy> --report <report.json> [--upstream use-cases=<copy>]
  activity_diagram.py check --package <folder> --report <report.json> [--upstream use-cases=<copy>]

The contract is in ../../change/references/stage-contract.md. The rules are the G-1 rows of the
use-case-behavior stage, listed in ../references/checks.md. `draw` is not built. There is no older command.

The copy holds use-case-behaviors-*.json. Its behaviors sit at /ucbds, the c1v name, and at /records,
the merge target of stages.json. Both lists are judged. Inside a behavior the rules read only the c1v field names of the phase 3,
4 and 5 schemas in ../references/. A behavior in another shape fails those rules. That is the finding.
The canvas of activity diagrams is not a stage artifact, so the rows that read a drawing are not_run.
"""
import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
REFS = HERE.parent / "references"
STAGE, PREFIX = "use-case-behavior", "UCB"
ARTIFACT, UPSTREAM = "use-case-behaviors-*.json", "use-cases"
SCHEMA_COMMIT = "cfa37cd7"
SCHEMA_SOURCE = "skills/activity-diagram/references/"
SCHEMA_FILES = {3: "phase-3-ucbd-setup.schema.json", 4: "phase-4-start-end-conditions.schema.json",
                5: "phase-5-ucbd-step-flow.schema.json", 10: "phase-10-sysml-activity.schema.json"}
READ_AT_CHECK = (3, 4, 5)  # the phase 10 copy is pinned for the drawing rows, which are not_run
BEHAVIOR_ID = r"^(p|cr)\d+-"  # the live merge target of stages.json, /records
MODULE_ID = r"^(UC\d{2}|CC)$"  # the proposed merge target, /ucbds keyed by uc_id, the uc_id itself is the record ID
RECORD_ID = r"^((p|cr)\d+-.+|(UC\d{2}|CC)|EFF\.use-case-behavior\.CR-\d+)$"
CANVAS_REASON = "the activity canvas is not a stage artifact"
CONTEXT_REASON = "the context diagram is not an upstream copy of this stage"
BLOCKED_REASON = "UCB.R23 failed, so system and external steps cannot be told apart"
NO_METADATA_REASON = "the file has no metadata object, see UCB.R04 and UCB.R06"

# G-1 row number -> class. The guide_row of a rule is its rule ID. Rows with no rule are left out:
# 8, 69, 70, 71 and 72 judge spreadsheet and slide exports, not a design file. 55, 59, 61 and 63 need a judgment. See ../references/checks.md.
ROWS = {
    1: "stage",
    2: "stage",
    3: "stage",
    4: "stage",
    5: "stage",
    6: "stage",
    7: "stage",
    9: "stage",
    10: "record",
    11: "record",
    12: "record",
    13: "record",
    14: "record",
    15: "record",
    16: "record",
    17: "record",
    18: "record",
    19: "record",
    20: "record",
    21: "record",
    22: "record",
    23: "record",
    24: "record",
    25: "record",
    26: "record",
    27: "record",
    28: "record",
    29: "record",
    30: "record",
    31: "stage",
    32: "record",
    33: "record",
    34: "record",
    35: "record",
    36: "record",
    37: "record",
    38: "stage",
    39: "stage",
    40: "stage",
    41: "record",
    42: "record",
    43: "record",
    44: "record",
    45: "record",
    46: "record",
    47: "record",
    48: "record",
    49: "record",
    50: "stage",
    51: "record",
    52: "stage",
    53: "record",
    54: "record",
    56: "record",
    57: "record",
    58: "record",
    60: "record",
    62: "record",
    64: "record",
    65: "stage",
    66: "stage",
    67: "stage",
    68: "stage",
}
CANVAS_ROWS = tuple(range(31, 54)) + (64, 65, 66)
NOT_RUN = {**{n: CANVAS_REASON for n in CANVAS_ROWS}, 57: CONTEXT_REASON}


def rule_id(n):
    return f"{PREFIX}.R{n:02d}"


class NotRun(Exception):
    """A rule that cannot be judged. The text is the reason in the report."""


# jsonschema and the pinned schemas

_JS, _SCHEMAS, _VALIDATORS = [], {}, {}


def load_jsonschema():
    if not _JS:
        try:
            import jsonschema
        except ImportError:
            raise SC.BadInput("the jsonschema module is missing")
        except Exception as e:  # under `python3 -I` the jsonschema of /usr/local/bin/python3 fails with a TypeError
            raise SC.BadInput(f"the jsonschema module did not import: {type(e).__name__}: {e}")
        _JS.append(jsonschema)
    return _JS[0]


def schema(phase):
    """A pinned c1v schema, in the Zod view: unknown keys are ignored."""
    if phase not in _SCHEMAS:
        _SCHEMAS[phase] = SC.zod_view(json.loads((REFS / SCHEMA_FILES[phase]).read_text()))
    return _SCHEMAS[phase]


def descend(node, keys):
    for k in keys:
        if node.get("type") == "array":
            node = node["items"]
        node = node["properties"][k]
    return node


def item_field(phase, *keys):
    """The sub-schema of one field of a ucbds item, in the schema of the phase the row cites."""
    return descend(schema(phase)["properties"]["ucbds"]["items"], keys)


def root_field(*keys):
    return descend(schema(5), keys)


def validator(sub):
    """One validator per sub-schema. The cache keeps the sub-schema, so its id is never reused."""
    if id(sub) not in _VALIDATORS:
        _VALIDATORS[id(sub)] = (sub, load_jsonschema().Draft7Validator(sub))
    return _VALIDATORS[id(sub)][1]


def ok(sub, value):
    return validator(sub).is_valid(value)


def text(v):
    return isinstance(v, str) and v.strip() != ""


def ok_text(sub, value):
    """The sub-schema holds, and a string is not blank."""
    return ok(sub, value) and (sub.get("type") != "string" or text(value))


def pointer(base, error):
    return base + "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in error.absolute_path)


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


# Rules about the artifact. Each takes the document and returns the failing pointers.

def root_required(key):
    def run(doc):
        if key not in doc:
            return [f"/{key} is missing"]
        return [] if ok_text(root_field(key), doc[key]) else [f"/{key} is not valid"]
    return run


def metadata_fields(keys=None, required=True):
    """The metadata keys of the row. keys=None means every required key except phase_number, which R04 judges."""
    def run(doc):
        names = keys or [k for k in root_field("metadata")["required"] if k != "phase_number"]
        meta, out = doc.get("metadata"), []
        for k in names:
            if not isinstance(meta, dict) or k not in meta:
                if required:
                    out.append(f"/metadata/{k} is missing")
            elif not ok_text(root_field("metadata", k), meta[k]):
                out.append(f"/metadata/{k} is not valid")
        return out
    return run


def r07(doc):
    return [] if isinstance(doc.get("ucbds"), list) else ["/ucbds is missing or is not a list"]


def r09(doc):
    if "_insertions" not in doc:
        return []
    errors = validator(root_field("_insertions")).iter_errors(doc["_insertions"])
    return [pointer("/_insertions", e) + ": " + e.message[:200] for e in sorted(errors, key=lambda e: str(list(e.absolute_path)))]


def r68(doc):
    """No needs_user_input flag set, and no TODO or TBD word in any text of the artifact."""
    out = []

    def walk(v, where):
        if isinstance(v, dict):
            for k, x in v.items():
                here = where + "/" + k.replace("~", "~0").replace("/", "~1")
                if k == "needs_user_input" and x is True:
                    out.append(here)
                walk(x, here)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{where}/{i}")
        elif isinstance(v, str) and re.search(r"\b(TODO|TBD)\b", v):
            out.append(where)
    walk(doc, "")
    return out


ROOT_RULES = {
    1: root_required("_schema"), 2: root_required("_output_path"), 3: root_required("_phase_status"),
    4: metadata_fields(["phase_number"]), 5: metadata_fields(["revision"], required=False),
    6: metadata_fields(),
    7: r07, 9: r09, 68: r68,
}


# Rules about one behavior. Each takes the behavior and returns the problems. An empty list is a pass.

def steps_of(rec):
    s = rec.get("steps")
    return s if isinstance(s, list) else None


def required_text(phase, key):
    sub = item_field(phase, key)

    def run(rec):
        if key not in rec:
            return [f"{key} is missing"]
        return [] if ok_text(sub, rec[key]) else [f"{key} is not valid"]
    return run


def required_keys(where, obj, sub, loose=()):
    """The required keys of sub are present and valid. A key in loose may hold any string."""
    if not isinstance(obj, dict):
        return [f"{where} is not an object"]
    out = []
    for k in sub.get("required", []):
        if k not in obj:
            out.append(f"{where}/{k} is missing")
        elif k in loose:
            out += [] if text(obj[k]) else [f"{where}/{k} is not valid"]
        elif not ok_text(sub["properties"][k], obj[k]):
            out.append(f"{where}/{k} is not valid")
    return out


def optional_keys(where, obj, sub, only=None):
    """Each optional key of sub that is present is valid. Required keys are not judged here."""
    if not isinstance(obj, dict):
        return []
    skip = set(sub.get("required", []))
    return [f"{where}/{k} is not valid" for k, p in sub["properties"].items()
            if k not in skip and (only is None or k in only) and k in obj and not ok(p, obj[k])]


def optional_list(key, each):
    """key may be absent. When present it is a list and each item gets the problems of each(where, item)."""
    def run(rec):
        if key not in rec:
            return []
        if not isinstance(rec[key], list):
            return [f"{key} is not a list"]
        return [p for i, x in enumerate(rec[key]) for p in each(f"{key}/{i}", x)]
    return run


def r15(rec):
    sub = item_field(3, "also_appears_in")["items"]  # R16 judges the relationship value, so it is loose here
    return optional_list("also_appears_in", lambda w, x: required_keys(w, x, sub, loose=("relationship",)) + optional_keys(w, x, sub))(rec)


def r16(rec):
    sub = item_field(3, "also_appears_in", "relationship")
    return [f"also_appears_in/{i}/relationship is not one of {', '.join(sub['enum'])}"
            for i, x in enumerate(rec.get("also_appears_in") if isinstance(rec.get("also_appears_in"), list) else [])
            if isinstance(x, dict) and "relationship" in x and not ok(sub, x["relationship"])]


def condition_clauses(key):
    sub = item_field(4, key)["items"]
    return optional_list(key, lambda w, x: required_keys(w, x, sub))


def condition_sources(rec):
    out = []
    for key in ("preconditions", "postconditions"):
        sub = item_field(4, key)["items"]
        for i, x in enumerate(rec.get(key) if isinstance(rec.get(key), list) else []):
            out += optional_keys(f"{key}/{i}", x, sub)
    return out


def r20(rec):
    return [] if "exit_criteria" not in rec or ok(item_field(4, "exit_criteria"), rec["exit_criteria"]) else ["exit_criteria is not valid"]


def r21(rec):
    s = steps_of(rec)
    return [] if s else ["steps is missing, is not a list or is empty"]


def each_step(check, need_list=True):
    """check(where, step) gives the problems of one step. A record with no step list fails when need_list."""
    def run(rec):
        s = steps_of(rec)
        if s is None:
            return ["steps is not a list"] if need_list else []
        return [p for i, st in enumerate(s) for p in (check(f"steps/{i}", st) if isinstance(st, dict) else [f"steps/{i} is not an object"])]
    return run


def step_required(key, as_text=False):
    sub = item_field(5, "steps", key)

    def check(where, st):
        if key not in st:
            return [f"{where}/{key} is missing"]
        return [] if (ok_text(sub, st[key]) if as_text else ok(sub, st[key])) else [f"{where}/{key} is not valid"]
    return each_step(check)


def step_optional(*keys):
    subs = {k: item_field(5, "steps", k) for k in keys}
    return each_step(lambda w, st: [f"{w}/{k} is not valid" for k, sub in subs.items() if k in st and not ok(sub, st[k])], False)


def r25(rec):
    subs = {k: item_field(5, "steps", k) for k in ("system_response", "notes")}
    return each_step(lambda w, st: [f"{w}/{k} is not valid" for k, sub in subs.items() if k in st and not ok(sub, st[k])]
                     + ([f"{w}/step_budget_math is not an object"] if "step_budget_math" in st and not isinstance(st["step_budget_math"], dict) else []),
                     False)(rec)


def r28(rec):
    return each_step(lambda w, st: [f"{w}/step_budget_math is missing while step_budget_ms is set"]
                     if "step_budget_ms" in st and "step_budget_math" not in st else [], False)(rec)


def r29(rec):
    sub = item_field(5, "steps", "step_budget_math")
    return each_step(lambda w, st: required_keys(w + "/step_budget_math", st["step_budget_math"], sub)
                     if "step_budget_math" in st else [], False)(rec)


def r30(rec):
    sub = item_field(5, "steps", "step_budget_math")
    return each_step(lambda w, st: optional_keys(w + "/step_budget_math", st["step_budget_math"], sub)
                     if "step_budget_math" in st else [], False)(rec)


def r54(rec):
    return [f"steps/{i} is a system step that does not start with 'The system shall '"
            for i, st in enumerate(steps_of(rec) or []) if isinstance(st, dict) and st.get("actor") == "system"
            and not (isinstance(st.get("action"), str) and st["action"].startswith("The system shall "))]


def r56(rec):
    steps = steps_of(rec) or []
    return [f"steps/{i} is an external step that does not follow a system step"
            for i, st in enumerate(steps) if isinstance(st, dict) and st.get("actor") == "external"
            and not (i > 0 and isinstance(steps[i - 1], dict) and steps[i - 1].get("actor") == "system")]


def r58(rec):
    n = rec.get("notes")
    return [] if isinstance(n, list) and any(text(x) for x in n) else ["notes holds no note"]


def r60(rec):
    p = rec.get("preconditions")
    return [f"{len(p)} preconditions, the most is 4"] if isinstance(p, list) and len(p) > 4 else []


def r62(rec):
    s = steps_of(rec)
    return [f"{len(s)} steps, the most is 16"] if s is not None and len(s) > 16 else []


RECORD_RULES = {
    10: required_text(3, "uc_id"), 11: required_text(3, "uc_name"), 12: required_text(3, "actor"),
    13: required_text(3, "trigger"), 14: required_text(3, "actor_goal"), 15: r15, 16: r16,
    17: condition_clauses("preconditions"), 18: condition_clauses("postconditions"), 19: condition_sources,
    20: r20, 21: r21, 22: step_required("step_number"), 23: step_required("actor"), 24: step_required("action", True),
    25: r25, 26: step_optional("alternate_branch"), 27: step_optional("step_budget_ms"), 28: r28, 29: r29, 30: r30,
    58: r58, 60: r60, 62: r62,
}
CHAIN_RULES = {54: r54, 56: r56}  # these pick steps by the actor enum, so R23 must hold first


def record_problems(rec):
    """Every record rule of one behavior: row number -> problems. The chain rules run only when R23 holds."""
    out = {n: fn(rec) for n, fn in RECORD_RULES.items()}
    if not out[23]:
        out.update({n: fn(rec) for n, fn in CHAIN_RULES.items()})
    return out


# Rules that read the use-cases copy

def use_case_ids(copy):
    """The ids of the use cases of the use-cases copy: canvas nodes uc<N> on the listed pages, and use_case records."""
    files = SC.one_doc(SC.copy_docs(copy), "stage-files.json")
    ids = []
    for a in files.get("artifacts", []):
        path = str(a.get("path", ""))
        if not path.endswith(".openflow.json"):
            continue
        try:
            with open(path) as f:
                canvas = json.load(f)
        except (OSError, ValueError) as e:
            raise NotRun(f"canvas {pathlib.Path(path).name} cannot be read: {e.__class__.__name__}")
        for page in canvas.get("pages", []):
            if a.get("pages") is None or page.get("id") in a["pages"]:
                ids += [n["id"] for n in page.get("nodes", []) if re.fullmatch(r"uc-?\d+", str(n.get("id")))]
    for r in files.get("records", []):
        if r.get("kind") == "use_case" and r.get("id"):
            ids = [i for i in ids if i != r["id"]] if r.get("action") == "retire" else ids + [r["id"]]
    return sorted(SC.uniq(ids), key=natkey)


def behavior_uc_id(use_case):
    """UC72 for use case uc72. The c1v pattern has no form for another id, such as i16, or for 100 and up."""
    m = re.fullmatch(r"uc-?(\d{1,2})", use_case)
    return f"UC{int(m.group(1)):02d}" if m else None


def r67(recs, args):
    if UPSTREAM not in args.upstream:
        raise NotRun(f"check needs --upstream {UPSTREAM}=<copy>")
    have = {r.get("uc_id") for _, r in recs}
    out, seen = [], set()
    for uc in use_case_ids(args.upstream[UPSTREAM]):
        want = behavior_uc_id(uc)
        if (want or uc) in seen:  # the canvas draws a use case again under uc1 and uc01
            continue
        seen.add(want or uc)
        if want is None:
            out.append(f"{uc}: the id has no UCnn form, so no behavior record can carry it")
        elif want not in have:
            out.append(f"{uc}: no behavior record has uc_id {want}")
    return out


# The schema rule

def schema_item_errors(rec):
    sub = schema(5)["properties"]["ucbds"]["items"]
    return sorted(validator(sub).iter_errors(rec), key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def behaviors(doc):
    """(id, behavior) pairs of /ucbds and then /records. The id is the element ID of the merge, else the uc_id, else the position."""
    pairs = []
    for key in ("ucbds", "records"):
        if isinstance(doc.get(key), list):
            for i, r in enumerate(doc[key]):
                rec = r if isinstance(r, dict) else {}  # a stray value fails the schema rule
                pairs.append((next((rec[k] for k in ("id", "uc_id") if text(rec.get(k))), f"{key}/{i}"), rec))
    return pairs


def repeated(ids):
    """The ids that occur more than once, in the order of their second use."""
    seen, out = set(), []
    for i in ids:
        if i in seen and i not in out:
            out.append(i)
        seen.add(i)
    return out


def contract_check(args, report):
    load_jsonschema()
    doc = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(doc, dict):
        raise SC.BadInput("the use case behaviors file is not a JSON object")
    for phase in READ_AT_CHECK:
        report.source(SCHEMA_SOURCE + SCHEMA_FILES[phase], SCHEMA_COMMIT, SC.sha256_bytes(REFS / SCHEMA_FILES[phase]))
    recs = behaviors(doc)
    found = [record_problems(r) for _, r in recs]  # by position, so two behaviors with one id stay apart
    blocked = any(p[23] for p in found)
    for n in sorted(ROWS):
        cls = ROWS[n]
        rid = row = rule_id(n)
        if n in NOT_RUN:
            report.not_run(rid, row, cls, NOT_RUN[n])
        elif n == 5 and not isinstance(doc.get("metadata"), dict):
            report.not_run(rid, row, cls, NO_METADATA_REASON)  # revision has nothing to sit in
        elif n in ROOT_RULES:
            report.rule(rid, row, cls, ROOT_RULES[n](doc))
        elif n in CHAIN_RULES and blocked:
            report.not_run(rid, row, cls, BLOCKED_REASON)
        elif n in RECORD_RULES or n in CHAIN_RULES:
            report.per_record(rid, row, SC.uniq(r for (r, _), p in zip(recs, found) if p.get(n)))
        elif n == 67:
            try:
                report.rule(rid, row, cls, r67(recs, args))
            except NotRun as e:
                report.not_run(rid, row, cls, str(e))
        else:
            raise ValueError(f"row {n} has no rule")
    item_bad = [rid for rid, r in recs if schema_item_errors(r)]
    root_doc = {k: v for k, v in doc.items() if k != "records"}
    if isinstance(root_doc.get("ucbds"), list):
        root_doc["ucbds"] = []  # each behavior is judged on its own, above
    at_root = [("/" + "/".join(str(w) for w in e.absolute_path) if e.absolute_path else "(root)") + ": " + e.message[:300]
               for e in sorted(validator(schema(5)).iter_errors(root_doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))]
    report.rule(f"{PREFIX}.S2", f"{PREFIX}.S2", "stage", repeated(r for r, _ in recs))
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", SC.uniq(item_bad))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", at_root)


def apply(records, args):
    """A behavior record gets every record rule and the item schema. Other records get the shape check only.

    The element is what merge.py writes: the body plus id for a record of /records, plus uc_id for a record of /ucbds."""
    out = SC.record_shape_problems(records, RECORD_ID)
    load_jsonschema()
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not (re.match(BEHAVIOR_ID, r["id"]) or re.match(MODULE_ID, r["id"])):
            continue
        if r.get("action", "add") == "retire" or r.get("kind") == "stage_effect" or not isinstance(r.get("body"), dict):
            continue
        if re.match(MODULE_ID, r["id"]):
            elem = {**r["body"], "uc_id": r["id"]}  # merge.py fills the id_key of /ucbds from the record ID
            if r["body"].get("uc_id", r["id"]) != r["id"]:
                out.append(f"{r['id']}: field uc_id is {r['body']['uc_id']}, the record ID differs")
        else:
            elem = {**r["body"], "id": r["id"]}
        for n, problems in sorted(record_problems(elem).items()):
            out += [f"{r['id']}: {rule_id(n)} {p}" for p in problems]
        for e in schema_item_errors(elem)[:5]:
            out.append(f"{r['id']}: {PREFIX}.S1 /{'/'.join(str(w) for w in e.absolute_path)}: {e.message[:200]}")
    return out


def package_check(argv):
    """check --package DIR --report R.json [--upstream use-cases=DIR]: the rules of a fresh package, behaviors.json and verification.json."""
    try:
        ap = argparse.ArgumentParser(prog="activity_diagram.py check")
        ap.add_argument("command")
        ap.add_argument("--package", required=True)
        ap.add_argument("--report", required=True)
        ap.add_argument("--upstream", action="append", default=[])
        try:
            args = ap.parse_args(argv)
        except SystemExit:
            return SC.BAD_INPUT
        args.upstream = SC.upstream_paths(args.upstream)
        docs = SC.copy_docs(args.package)
        if not isinstance(docs.get("behaviors.json"), dict) or not isinstance(docs["behaviors.json"].get("records"), list):
            raise SC.BadInput(f"{args.package} needs a behaviors.json that holds a records list")
        reviews = docs.get("verification.json", {}).get("reviews") if isinstance(docs.get("verification.json"), dict) else None
        recs = behaviors(docs["behaviors.json"])
        report = SC.Report(STAGE, __file__, args.package)
        report.rule(f"{PREFIX}.P1", f"{PREFIX}.P1", "stage", repeated(r for r, _ in recs))
        try:
            report.rule(f"{PREFIX}.P2", f"{PREFIX}.P2", "stage", r67(recs, args))
        except NotRun as e:
            report.not_run(f"{PREFIX}.P2", f"{PREFIX}.P2", "stage", str(e))
        report.rule(f"{PREFIX}.P3", f"{PREFIX}.P3", "stage", SC.unread_rows(reviews if isinstance(reviews, list) else [], [r for r, _ in recs]))
        doc = report.doc()
        problems = SC.report_problems(doc)
        if problems:
            raise SC.BadInput("the report breaks its schema: " + "; ".join(problems))
        SC.write_new(args.report, json.dumps(doc, indent=1) + "\n")
        c = doc["counts"]
        print(f"{doc['verdict'].upper()} {STAGE}: {len(doc['rules'])} rules, stage failures {c['stage_failures']}. {args.report}")
        return SC.FAIL if doc["verdict"] == "fail" else SC.PASS
    except SC.BadInput as e:
        print(f"BAD INPUT {STAGE} check: {e}", file=sys.stderr)
        return SC.BAD_INPUT


def no_older_command(argv):
    if argv[:1] == ["check"] and "--package" in argv:
        return package_check(argv)
    print(f"{STAGE} has only the stage contract commands: apply and check", file=sys.stderr)
    return SC.BAD_INPUT


def main(argv=None):
    return SC.main(STAGE, sys.argv[1:] if argv is None else argv, no_older_command, apply=apply, check=contract_check, script=__file__)


if __name__ == "__main__":
    sys.exit(main())
