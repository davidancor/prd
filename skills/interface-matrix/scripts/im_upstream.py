"""Constants, upstream loaders, and small value helpers for prd:interface-matrix."""
import fnmatch
import json
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_CHANGE_SCRIPTS = os.path.join(HERE, "..", "..", "change", "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import stage_contract as SC  # noqa: E402

STAGE = "interface-matrix"
UPSTREAM = ("n2", "form-function", "data-flows", "requirements", "decision-network")
SCHEMA_PATH = os.path.join(HERE, "..", "references", "interface-specs-v1.schema.json")
SCHEMA_REL = "skills/interface-matrix/references/interface-specs-v1.schema.json"
SCHEMA_COMMIT = "cfa37cd79d778854d2f3af6edaef6958569cffed"
SPECS_FILE = "interface-specs-v1*.json"
# n2 holds IF-, EXT-, SF- and CL- records too, and check.py T6 allows a record ID once in a change. So the change record of each of
# these four kinds carries PREFIX, as IM.IF-43. The element in the file keeps the bare ID.
PREFIX = "IM."
SHARED_ID = re.compile(r"^(IF|EXT|SF|CL)-\d+$")
ID_PATTERN = r"^(IM\.IF-\d+|IM\.EXT-\d+|IM\.SF-\d+|IM\.CL-\d+|BA\.\d+|EFF\.interface-matrix\..+)$"
STAMP = re.compile(r"^\d{8}T\d{6}Z$")
# The two texts the n2 builder writes when it knows no transport. They are no value.
NO_TRANSPORT = ("Transport not specified.", "Functional exchange. Transport not specified.")
WIDER = types.MappingProxyType({r"^IF\.[0-9]{2}$": r"^IF[-.][0-9]{2,}$", r"^NFR\.[0-9]{2,}$": r"^NFR[-.][0-9]{2,}$"})

INTERFACE_ROWS = (
    ("evidence_kind", "Interface kind", ""),
    ("payload.flows", "Payload, data flows", ""),
    ("payload.records", "Records", ""),
    ("form_pairs", "Forms, provider to consumer", ""),
    ("sync_style", "Sync style", ""),
    ("sync_styles", "Sync styles of the flows", ""),
    ("protocol", "Transport", ""),
    ("auth", "Auth", ""),
    ("sla.p95_latency_ms", "Response time, p95", "ms"),
    ("sla.availability_pct", "Availability", "%"),
    ("sla.throughput_ceiling_rps", "Throughput ceiling", "requests per second"),
    ("sla.derivation_sources", "SLA source", ""),
    ("sla.math_derivation", "SLA derivation", ""),
    ("retry.max_attempts", "Retry, total attempts", "attempts"),
    ("retry.backoff_ms", "Retry, first wait", "ms"),
    ("retry.strategy", "Retry strategy", ""),
    ("retry.retry_on", "Retry on", ""),
    ("timeout_ms", "Request timeout", "ms"),
    ("circuit_breaker.error_rate_threshold_pct", "Circuit breaker, error rate to open", "%"),
    ("circuit_breaker.min_requests_before_trip", "Circuit breaker, requests before it opens", "requests"),
    ("circuit_breaker.open_state_duration_ms", "Circuit breaker, open time", "ms"),
    ("error_handling.error_schema_ref", "Error schema", ""),
    ("error_handling.status_codes", "Error status codes", ""),
    ("error_handling.idempotency", "Idempotency", ""),
    ("failure_modes", "Failure modes", ""),
    ("criticality", "Criticality", ""),
)
EXTERNAL_ROWS = (
    ("flow", "Data flow", ""),
    ("payload_shape", "Payload shape", ""),
    ("sync_style", "Sync style", ""),
    ("protocol", "Transport", ""),
    ("p95_latency_ms", "Response time, p95", "ms"),
    ("criticality", "Criticality", ""),
    ("form_pairs", "Forms, provider to consumer", ""),
    ("failure_modes", "Failure modes", ""),
)
OWNER_FIELDS = ("champion", "due_dates.estimate_update", "due_dates.actual")
INTERFACE_FIELDS = ("producer", "consumer", "payload_name") + tuple(f for f, _, _ in INTERFACE_ROWS) + OWNER_FIELDS
EXTERNAL_FIELDS = ("subsystem", "direction", "external_actor", "name") + tuple(f for f, _, _ in EXTERNAL_ROWS) + OWNER_FIELDS
CHAIN_FIELDS = ("hops", "sum_p95_latency_ms", "user_facing_nfr_p95_ms", "budget_ok")
BINDABLE = (
    "sla.availability_pct", "sla.throughput_ceiling_rps", "retry.max_attempts", "retry.backoff_ms", "timeout_ms",
    "circuit_breaker.error_rate_threshold_pct", "circuit_breaker.min_requests_before_trip",
    "circuit_breaker.open_state_duration_ms",
)
INTEGER = (
    "retry.max_attempts", "retry.backoff_ms", "timeout_ms", "circuit_breaker.min_requests_before_trip",
    "circuit_breaker.open_state_duration_ms",
)
OBJECTS = ("sla", "retry", "circuit_breaker", "error_handling")
SUB_HEAD = ("Value", "Units", "Provisional", "Updated", "Source", "Owner", "Review Due", "Target Date", "Item #")
SYSTEM_HEAD = (
    "Calculated Total", "Reported Total", "Target Budget", "Units", "Provisional", "Updated", "Source",
    "Owner", "Over Target", "Item #", "Shared Resource",
)
INSTRUCTIONS = (
    "Each subsystem has a tab showing the interfaces it provides. Outside parties have their own tab. "
    "Provided To identifies consumers. Received From identifies providers. Value and Units describe each item. "
    "An X in Provisional marks an estimate or an unresolved value. Updated records the build date. "
    "Source names the design records behind the value. Owner, Review Due and Target Date retain recorded responsibility and dates. "
    "The System tab shows subsystem budget allocations. Rebuild this workbook from its JSON source instead of editing cells."
)

_KEY = re.compile(r"^([^\[]+)\[(.+)\]$")


def empty(v):
    return v is None or v == [] or v == "" or v == {}


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def at(rec, field):
    """The value of a field path, or None. 'sla.p95_latency_ms' walks into objects. 'per_subsystem[SS.1]' reads one map key."""
    m = _KEY.match(field)
    parts = [m.group(1), m.group(2)] if m else field.split(".")
    for p in parts:
        if not isinstance(rec, dict) or p not in rec:
            return None
        rec = rec[p]
    return rec


def has_key(rec, field):
    parts = field.split(".")
    for p in parts[:-1]:
        rec = rec.get(p) if isinstance(rec, dict) else None
    return isinstance(rec, dict) and parts[-1] in rec


def cite(stage, ids):
    out = []
    for i in ids:
        c = {"stage": stage, "id": str(i)}
        if c not in out:
            out.append(c)
    return out


def fmt(v):
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def tab_name(s):
    return f"{s['id']} {s['name']}"[:31]


def one(docs, *patterns):
    """(file name, document) of the one copy file that matches a pattern."""
    hits = sorted(n for n in docs if any(fnmatch.fnmatch(n, p) for p in patterns))
    if len(hits) != 1:
        raise SC.BadInput(f"the copy needs one file named {' or '.join(patterns)}, found {len(hits)}")
    return hits[0], docs[hits[0]]


def read_json(path, what):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"{what} {path} cannot be read: {e}")


def load_jsonschema():
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput("the jsonschema module is missing")
    return jsonschema


def load_openpyxl():
    try:
        import openpyxl
    except ImportError:
        raise SC.BadInput("the openpyxl module is missing")
    return openpyxl


def _parse_json_value(v):
    if isinstance(v, str) and v.strip()[:1] in "{[":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


class Upstream:
    """The documents of the five upstream copies, with the lookups the build reads."""

    def __init__(self, up):
        self.up = up
        self.n2_name, self.n2 = one(up["n2"], "n2-chart-*.json")
        alloc_name, self.alloc = one(up["form-function"], "requirement-allocation-*.json")
        for key in ("internal_interfaces", "external_exchanges"):
            if not isinstance(self.alloc.get(key), list):
                raise SC.BadInput(f"the form-function file {alloc_name} holds no {key} list")
        _, df = one(up["data-flows"], "data-flows-v1.json", "data-flows-v1-*.json")
        _, constants = one(up["requirements"], "constants.json", "constants-*.json")
        self.req_name, _ = one(up["requirements"], "requirements.json", "requirements-[0-9]*.json")
        self.dn_name, _ = one(up["decision-network"], "decision-network-*.json")
        self.flows = {e["id"]: e for e in df.get("entries", [])}
        self.classes = df.get("flow_classifications", {}) or {}
        self.par = {p["id"]: p for p in constants.get("parameters", [])}
        self.pairs = {x["id"]: [list(p) for p in x.get("form_pairs", [])] for x in self.alloc.get("internal_interfaces", [])}
        self.ext_pairs = {x["id"]: [list(p) for p in x.get("form_pairs", [])] for x in self.alloc.get("external_exchanges", [])}
        self.controls = {}
        for c in self.alloc.get("controls", []):
            ref = (c.get("target") or {}).get("ref")
            if ref:
                self.controls.setdefault(ref, []).append(c["id"])

    def notes(self, fid):
        notes = (self.flows.get(fid) or {}).get("notes")
        if isinstance(notes, str):
            try:
                notes = json.loads(notes)
            except ValueError:
                notes = None
        return notes if isinstance(notes, dict) else {}

    def p95(self, fid):
        v = self.notes(fid).get("p95_chain_ms")
        return v if number(v) else None

    def estimated(self, fid):
        """True when one p95 step of the flow carries a tag that starts with ESTIMATE."""
        steps = self.notes(fid).get("p95_steps_ms")
        return any(isinstance(s, dict) and str(s.get("tag", "")).upper().startswith("ESTIMATE") for s in steps or [])

    def constant(self, binding, what):
        """The number a spec binding names: the constant, then its key, its index and its scale. None when it holds no number."""
        cid = binding.get("constant")
        if cid not in self.par:
            raise SC.BadInput(f"{what}: constant {cid} is not in the requirements copy")
        v = _parse_json_value(self.par[cid].get("value"))
        if "key" in binding:
            v = v.get(binding["key"]) if isinstance(v, dict) else None
        if "index" in binding:
            i = binding["index"]
            if not isinstance(i, int) or isinstance(i, bool) or i < 0:
                raise SC.BadInput(f"{what}: index must be a whole number from 0, got {json.dumps(i)}")
            v = v[i] if isinstance(v, list) and len(v) > i else None
        if not number(v):
            return None
        return round(v * binding["scale"], 6) if "scale" in binding else v

    def nfrs(self, cid):
        return [r for r in self.par.get(cid, {}).get("requirement_ids", []) if re.match(r"^NFR[-.]\d+$", str(r))]


def id_index(docs):
    """Every record ID one copy holds: the values of its id fields, and the keys of its externals and processes maps."""
    out = set()

    def walk(v, key=None):
        if isinstance(v, dict):
            if key in ("externals", "processes"):
                out.update(str(k) for k in v)
            for k in ("id", "metric_id", "decision_id", "req_id", "interface_id", "chain_id"):
                if isinstance(v.get(k), str):
                    out.add(v[k])
            for k, x in v.items():
                walk(x, k)
        elif isinstance(v, list):
            for x in v:
                walk(x, key)

    walk(docs)
    return out
