"""G-1 rules (DF.R01..DF.R40) and contract apply validation for data_flows.py."""
from __future__ import annotations

import collections
import datetime
import hashlib
import json
import pathlib
import re
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
import df_checks as DFC  # noqa: E402

NotRun = RE.NotRun

ENGINE_FILES = ("m1-data-flows.json", "m1-flow-classes.json")
ENVELOPE_SCHEMA = "data_flows.runtime-envelope.v1"
ISO_8601 = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$")
ARTIFACT_PATH = re.compile(r"\S+\.json")
TARGET_FIELD = re.compile(r"^data_flows\[([^\]]+)\]\.classification$")
ENTITY_ID = re.compile(r"^[a-z][a-z0-9_-]*$")
CLASS_PREFIX = types.MappingProxyType({
    "auth-pii": "DF.AUTH.", "content": "DF.CONTENT.", "telemetry": "DF.TELEMETRY.",
    "payment": "DF.PAY.", "standard": "DF.STANDARD.",
})
SYSTEM_TOKENS = types.MappingProxyType({
    "system_auth_flow": "auth-pii", "user_auth": "auth-pii", "system_telemetry_flow": "telemetry",
    "telemetry": "telemetry", "system_payment_flow": "payment", "payment": "payment",
})
CLASSIFICATION_KEYS = ("value", "confidence", "status", "matched_rule_id", "grounding")
AUTO_FILL_THRESHOLD = 0.90
CONFIDENCE_EPSILON = 1e-9
USER_STATUS = "needs_user_input"
APPLY_IDS = r"^(DE\.\d+|EXT\.\d+|EFF\.data-flows\.\S+|CLS\.data_flows\[[^\]]+\]\.classification)$"
FLOW_RULES = ("DF.R10", "DF.R11", "DF.R16")
DECISION_RULES = ("DF.R25", "DF.R26", "DF.R27", "DF.R28", "DF.R29", "DF.R30", "DF.R32", "DF.R35", "DF.R39")
APPLY_TEXT = types.MappingProxyType({
    "DF.R10": "the name must be a non-empty string",
    "DF.R11": "the description must be one line",
    "DF.R16": "a field type must be string, number, json, binary or ref<...>",
    "DF.R25": "the value of an authentication decision must be a DF.AUTH value of the engine file",
    "DF.R26": "the value of a payment decision must be a DF.PAY value of the engine file",
    "DF.R27": "the value of a telemetry decision must be a DF.TELEMETRY value of the engine file",
    "DF.R28": "the value of a content decision must be a DF.CONTENT value of the template",
    "DF.R29": "the value of a standard decision must be a DF.STANDARD value of the template",
    "DF.R30": "the value must start with DF.AUTH., DF.CONTENT., DF.TELEMETRY., DF.PAY. or DF.STANDARD.",
    "DF.R32": "a confidence under 0.90 needs the status needs_user_input",
    "DF.R35": "the entity id must match ^[a-z][a-z0-9_-]*$",
    "DF.R39": "a decision needs the keys value, confidence, status, matched_rule_id and grounding",
})


def pinned_engine(name):
    """One pinned engine file, as a dict, and its SHA-256."""
    path = HERE.parent / "references" / name
    try:
        raw = path.read_bytes()
        return json.loads(raw), hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned engine file {path} cannot be read: {e}")


def rule_values(rules):
    return {r["value"] if "value" in r else r["default"]["value"] for r in rules}


def engine_values():
    """The values each class may take: R25 to R27 read the older engine file, R28 and R29 the template."""
    old, _ = pinned_engine("m1-data-flows.json")
    tpl, _ = pinned_engine("m1-flow-classes.json")
    by_decision = {"df_user_auth_flow": "auth-pii", "df_payment_flow": "payment", "df_telemetry_flow": "telemetry"}
    out = {by_decision[d["decision_id"]]: rule_values(d["function"]["rules"]) for d in old["decisions"] if d["decision_id"] in by_decision}
    out.update({k: rule_values(tpl["classes"][k]["function"]["rules"]) for k in ("content", "standard")})
    return out


def is_str(v):
    return isinstance(v, str) and bool(v.strip())


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def iso_timestamp(v):
    if not (isinstance(v, str) and ISO_8601.match(v)):
        return False
    try:
        datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def value_of(v):
    return v.get("value") if isinstance(v, dict) else v


def decision_class(key, value):
    """The class a decision belongs to: the class of a system flow by its token, else the class whose prefix its value carries."""
    m = TARGET_FIELD.match(key)
    if m and m.group(1) in SYSTEM_TOKENS:
        return SYSTEM_TOKENS[m.group(1)]
    if isinstance(value, str):
        return next((c for c, p in CLASS_PREFIX.items() if value.startswith(p)), None)
    return None


class G1:
    """What the G-1 rules read: the flows file, and the runtime envelope when the copy holds one."""

    def __init__(self, docs, doc, errors=None):
        self.doc, self.errors = doc, errors
        self.raw = doc.get("entries") if isinstance(doc.get("entries"), list) else []
        self.entries = [(pos, e) for pos, e in enumerate(self.raw) if isinstance(e, dict)]
        hits = sorted(n for n, d in docs.items() if isinstance(d, dict) and d.get("_schema") == ENVELOPE_SCHEMA)
        if len(hits) > 1:
            raise SC.BadInput(f"the copy holds {len(hits)} files with _schema {ENVELOPE_SCHEMA}: {', '.join(hits)}")
        self.env = docs[hits[0]] if hits else None
        self.values = None

    def envelope_map(self):
        """payload.flow_classifications as a dict, or None when the envelope has none. NotRun when absent."""
        if self.env is None:
            raise NotRun(f"the copy holds no {ENVELOPE_SCHEMA} file")
        payload = self.env.get("payload")
        fc = payload.get("flow_classifications") if isinstance(payload, dict) else None
        return fc if isinstance(fc, dict) else None

    def decisions(self):
        fc = self.envelope_map()
        if fc is None:
            raise NotRun("the envelope holds no payload.flow_classifications object")
        return list(fc.items())

    def class_values(self):
        if self.values is None:
            self.values = engine_values()
        return self.values

    def subjects(self, ok, entries=None):
        return [DFC.subject(e, pos) for pos, e in (self.entries if entries is None else entries) if not ok(e)]


def payload_of(e):
    ps = e.get("payload_shape")
    return ps if isinstance(ps, dict) else None


def field_list(ps):
    f = ps.get("fields", [])
    return f if isinstance(f, list) else None


def root_rule(ok, pointer):
    return lambda c: [] if ok(c.doc) else [pointer]


def entry_rule(ok):
    return lambda c: c.subjects(ok)


def enum_rule(field, values):
    return entry_rule(lambda e: e.get(field) in values)


def payload_rule(ok):
    return lambda c: c.subjects(lambda e: ok(payload_of(e)), [(p, e) for p, e in c.entries if payload_of(e) is not None])


def output_path_is_canonical(c):
    v = c.doc.get("_output_path")
    return [] if isinstance(v, str) and (v == DFC.CANON_OUTPUT or v.endswith("/" + DFC.CANON_OUTPUT)) else ["/_output_path"]


def upstream_refs_are_artifact_paths(c):
    refs = c.doc.get("_upstream_refs")
    if not isinstance(refs, dict):
        return ["/_upstream_refs"]
    return [f"/_upstream_refs/{k}" for k in DFC.REF_KEYS if not (isinstance(refs.get(k), str) and ARTIFACT_PATH.fullmatch(refs[k]))]


def coverage_notes_are_text(c):
    notes = c.doc.get("coverage_notes", [])
    return [] if isinstance(notes, list) and all(isinstance(n, str) for n in notes) else ["/coverage_notes"]


def entry_ids_follow_list_order(c):
    out, last = [], -1
    for pos, e in enumerate(c.raw):
        if not isinstance(e, dict):
            out.append(f"/entries/{pos}")
            continue
        i = e.get("id")
        if not (isinstance(i, str) and DFC.ID_RE.match(i)) or int(i[3:]) <= last:
            out.append(DFC.subject(e, pos))
        else:
            last = int(i[3:])
    return out


def payload_name_has_one_shape(c):
    shapes = collections.defaultdict(set)
    for _, e in c.entries:
        ps = payload_of(e)
        if ps is not None and is_str(ps.get("name")):
            fields = field_list(ps)
            norm = [[f.get("name"), f.get("type"), f.get("optional", False)] for f in fields if isinstance(f, dict)] \
                if fields is not None and all(isinstance(f, dict) for f in fields) else fields
            shapes[ps["name"]].add(json.dumps(norm, sort_keys=True, default=str))
    return [DFC.subject(e, pos) for pos, e in c.entries
            if (ps := payload_of(e)) is None or not is_str(ps.get("name")) or len(shapes[ps["name"]]) > 1]


def good_field(f):
    return isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("type"), str) \
        and (("optional" not in f) or isinstance(f["optional"], bool))


def payload_fields_are_shaped(c):
    return c.subjects(lambda e: (lambda fl: fl is not None and all(good_field(f) for f in fl))(field_list(payload_of(e))),
                      [(p, e) for p, e in c.entries if payload_of(e) is not None])


def good_type(t):
    return t in DFC.FIELD_TYPES or bool(re.fullmatch(r"ref<.+>", t))


def field_types_are_known(c):
    def ok(ps):
        fl = field_list(ps) or []
        return all(good_type(f["type"]) for f in fl if isinstance(f, dict) and isinstance(f.get("type"), str))
    return payload_rule(ok)(c)


def schema_pointers(errors):
    out = []
    for e in errors:
        path = [str(p) for p in e.absolute_path]
        if e.validator == "required" and isinstance(e.instance, dict):
            out += ["/" + "/".join(path + [k]) for k in e.validator_value if k not in e.instance]
        else:
            out.append("/" + "/".join(path) if path else "(file)")
    return sorted(set(out))


def agent_inputs_are_recorded(c):
    d = c.doc
    out = [f"/{k}" for k in ("system_name", "produced_by", "_output_path") if not is_str(d.get(k))]
    refs = d.get("_upstream_refs")
    for k in DFC.REF_KEYS:
        v = refs.get(k) if isinstance(refs, dict) else None
        if not (isinstance(v, str) and ARTIFACT_PATH.fullmatch(v)):
            out.append(f"/_upstream_refs/{k}")
    return out


def classified(c):
    got = [(k, v) for k, v in c.decisions() if value_of(v) is not None]
    if not got:
        raise NotRun("no decision of the classification map carries a value")
    return got


def class_rule(cls):
    def rule(c):
        judged = [(k, value_of(v)) for k, v in classified(c) if decision_class(k, value_of(v)) == cls]
        if not judged:
            raise NotRun(f"no classified decision belongs to class {cls}")
        allowed = c.class_values()[cls]
        return [k for k, value in judged if not (isinstance(value, str) and value in allowed)]
    return rule


def decision_values_use_a_class_prefix(c):
    return [k for k, v in classified(c) if not (isinstance(value_of(v), str) and any(value_of(v).startswith(p) for p in CLASS_PREFIX.values()))]


def low_confidence_is_user_decided(c):
    judged = [(k, v) for k, v in c.decisions() if isinstance(v, dict) and is_number(v.get("confidence"))]
    if not judged:
        raise NotRun("no decision of the classification map carries a numeric confidence")
    return [k for k, v in judged if v["confidence"] < AUTO_FILL_THRESHOLD - CONFIDENCE_EPSILON and v.get("status") != USER_STATUS]


def is_system_key(key):
    m = TARGET_FIELD.match(key)
    return bool(m) and m.group(1) in SYSTEM_TOKENS


def system_decisions_exist(c):
    got = c.decisions()
    need = ["system_auth_flow", "system_telemetry_flow"]
    if any(decision_class(k, value_of(v)) == "payment" and not is_system_key(k) for k, v in got):
        need.append("system_payment_flow")
    keys = {k for k, _ in got}
    return [f"data_flows[{t}].classification" for t in need if f"data_flows[{t}].classification" not in keys]


def decision_keys_name_an_entity(c):
    tokens = [(k, TARGET_FIELD.match(k).group(1)) for k, _ in c.decisions() if TARGET_FIELD.match(k)]
    if not tokens:
        raise NotRun("no key of the classification map has the form data_flows[<id>].classification, so no decision names an entity id")
    return [k for k, t in tokens if not ENTITY_ID.match(t)]


def envelope_keys_match_target_field(c):
    fc = c.envelope_map()
    return ["/payload/flow_classifications"] if fc is None else sorted(k for k in fc if not TARGET_FIELD.match(k))


def decisions_hold_classification_keys(c):
    got = c.decisions()
    if not got:
        raise NotRun("the classification map holds no decision")
    return [k for k, v in got if not (isinstance(v, dict) and all(f in v for f in CLASSIFICATION_KEYS))]


def envelope_holds_a_classified_value(c):
    fc = c.envelope_map()
    return [] if fc and any(value_of(v) is not None for v in fc.values()) else ["/payload/flow_classifications"]


_RAW_G1_RULES = (
    ("DF.R01", "stage", root_rule(lambda d: d.get("_schema") == DFC.SCHEMA, "/_schema")),
    ("DF.R02", "stage", output_path_is_canonical),
    ("DF.R03", "stage", upstream_refs_are_artifact_paths),
    ("DF.R04", "stage", root_rule(lambda d: iso_timestamp(d.get("produced_at")), "/produced_at")),
    ("DF.R06", "stage", root_rule(lambda d: isinstance(d.get("system_name"), str), "/system_name")),
    ("DF.R07", "stage", root_rule(lambda d: isinstance(d.get("entries"), list) and bool(d["entries"]), "/entries")),
    ("DF.R08", "stage", coverage_notes_are_text),
    ("DF.R09", "record", entry_ids_follow_list_order),
    ("DF.R10", "record", entry_rule(lambda e: is_str(e.get("name")))),
    ("DF.R11", "record", entry_rule(lambda e: is_str(e.get("description")) and not re.search(r"[\r\n]", e["description"]))),
    ("DF.R12", "record", entry_rule(lambda e: isinstance(e.get("source"), str) and isinstance(e.get("sink"), str))),
    ("DF.R14", "record", payload_name_has_one_shape),
    ("DF.R15", "record", payload_fields_are_shaped),
    ("DF.R16", "record", field_types_are_known),
    ("DF.R17", "record", payload_rule(lambda ps: "format_hint" not in ps or isinstance(ps["format_hint"], str))),
    ("DF.R18", "record", enum_rule("criticality", DFC.CRITICALITY)),
    ("DF.R19", "record", entry_rule(lambda e: all(isinstance(e.get(k), bool) for k in ("encryption_at_rest_required", "encryption_in_transit_required")))),
    ("DF.R20", "record", enum_rule("pii_class", DFC.PII)),
    ("DF.R21", "record", entry_rule(lambda e: "notes" not in e or isinstance(e["notes"], str))),
    ("DF.R25", "record", class_rule("auth-pii")),
    ("DF.R26", "record", class_rule("payment")),
    ("DF.R27", "record", class_rule("telemetry")),
    ("DF.R28", "record", class_rule("content")),
    ("DF.R29", "record", class_rule("standard")),
    ("DF.R30", "record", decision_values_use_a_class_prefix),
    ("DF.R32", "record", low_confidence_is_user_decided),
    ("DF.R33", "stage", system_decisions_exist),
    ("DF.R35", "record", decision_keys_name_an_entity),
    ("DF.R36", "stage", lambda c: schema_pointers(c.errors)),
    ("DF.R37", "stage", agent_inputs_are_recorded),
    ("DF.R38", "stage", envelope_keys_match_target_field),
    ("DF.R39", "record", decisions_hold_classification_keys),
    ("DF.R40", "stage", envelope_holds_a_classified_value),
)


def _wrap_g1(rid, scope, fn):
    def _run(ctx):
        try:
            failing = fn(ctx)
        except NotRun:
            raise
        except (TypeError, KeyError, AttributeError, ValueError, IndexError) as exc:
            raise NotRun(f"{rid} could not read the copy, {type(exc).__name__}: {exc}") from exc
        return DFC.uniq(failing) if scope == "record" else sorted(set(failing))
    return _run


G1_RULE_SPECS = tuple(
    RE.RuleSpec(rule_id=rid, scope=scope, guide_row=rid, check=_wrap_g1(rid, scope, fn))
    for rid, scope, fn in _RAW_G1_RULES
)
_G1_BY_ID = types.MappingProxyType({rid: fn for rid, _, fn in _RAW_G1_RULES})


def g1_rules():
    """(id, class, evaluator) for every G-1 rule. The guide_row of a rule is its ID."""
    return list(_RAW_G1_RULES)


def g1_check(report, docs, doc_and_errors):
    """Report every G-1 rule. A rule that cannot read the copy, or has nothing to judge, is not_run."""
    doc, errors = doc_and_errors
    ctx = G1(docs, doc, errors)
    for name in ENGINE_FILES:
        report.source("skills/data-flows/references/" + name, DFC.C1V_COMMIT, pinned_engine(name)[1])
    RE.run_rules(report, G1_RULE_SPECS, ctx)


def element_problems(rid, body, validator):
    elem = {**body, "id": rid}
    if "notes" in elem and not isinstance(elem["notes"], str):
        elem["notes"] = json.dumps(elem["notes"])
    out = []
    for e in sorted(validator.iter_errors(elem), key=lambda e: [str(p) for p in e.absolute_path]):
        where = "/".join(map(str, e.absolute_path)) or "record"
        out.append(f"{rid}: {where}: {e.message[:DFC.SCHEMA_PROBLEM_LIMIT]}")
    return out


def rule_problems(rid, c, rule_ids):
    out = []
    for r in rule_ids:
        try:
            failing = _G1_BY_ID[r](c)
        except (NotRun, TypeError, KeyError, AttributeError, ValueError, IndexError):
            continue
        if failing:
            out.append(f"{rid}: {r}: {APPLY_TEXT[r]}")
    return out


def flow_rule_problems(rid, body):
    elem = {**body, "id": rid}
    if "notes" in elem and not isinstance(elem["notes"], str):
        elem["notes"] = json.dumps(elem["notes"])
    return rule_problems(rid, G1({}, {"entries": [elem]}), FLOW_RULES)


def decision_problems(rid, body):
    decision = body.get("decision")
    if not isinstance(decision, dict):
        return [f"{rid}: the body needs a decision object"]
    env = {"_schema": ENVELOPE_SCHEMA, "payload": {"flow_classifications": {rid[len("CLS."):]: decision}}}
    return rule_problems(rid, G1({"envelope": env}, {"entries": []}), DECISION_RULES)


def contract_apply(records, args):
    """apply: the shape of every record, the body of each flow against the pinned schema and the record rules."""
    problems = SC.record_shape_problems(records, APPLY_IDS)
    jsonschema = DFC.need_jsonschema()
    schema, _ = DFC.pinned_schema()
    validator = jsonschema.Draft7Validator(schema["properties"]["entries"]["items"])
    for r in records:
        rid, body = (r.get("id"), r.get("body")) if isinstance(r, dict) else (None, None)
        if not isinstance(rid, str) or r.get("action", "add") == "retire" or not isinstance(body, dict):
            continue
        if re.match(r"^DE\.\d+$", rid):
            problems += element_problems(rid, body, validator) or flow_rule_problems(rid, body)
        elif re.match(r"^EXT\.\d+$", rid) and not (isinstance(body.get("name"), str) and body["name"]):
            problems.append(f"{rid}: name: an external needs a name, because the merge stores that field as the external")
        elif rid.startswith("CLS."):
            problems += decision_problems(rid, body)
    return problems
