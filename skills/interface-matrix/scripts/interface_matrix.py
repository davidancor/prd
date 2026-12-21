#!/usr/bin/env python3
"""The interface-matrix stage of prd: one formal spec per N2 interface, the subsystem tabs and the budget allocation.

  interface_matrix.py build  --upstream <stage>=<copy>... --spec <spec.json> --subsystem-map <map.json> --out-dir <dir> [--stamp <stamp>]
  interface_matrix.py export --copy <file or copy> --out-dir <dir> [--stamp <stamp>]
  interface_matrix.py check  --copy <copy> --report <report.json> --upstream <stage>=<copy>...
                             [--subsystem-map <map.json>] [--workbook <xlsx>] [--markdown <md>]
  interface_matrix.py apply  --manifest <m> --cr <id> --records <r.json> --out-dir <plans>

build reads the five upstream copies and writes interface-specs-v1-<stamp>.json. It then builds
interface-matrix-<stamp>.xlsx and interface-matrix-<stamp>.md from that file alone, as export does.
draw is not built. The workbook and the markdown are the views.
Exit codes: 0 pass, 1 fail, 2 bad input. The rules are in ../references/checks.md.
"""
import argparse
import datetime
import functools
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "change", "scripts"))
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
WIDER = {r"^IF\.[0-9]{2}$": r"^IF[-.][0-9]{2,}$", r"^NFR\.[0-9]{2,}$": r"^NFR[-.][0-9]{2,}$"}

# One matrix row per field: (field, row label, units).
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
BINDABLE = ("sla.availability_pct", "sla.throughput_ceiling_rps", "retry.max_attempts", "retry.backoff_ms", "timeout_ms",
            "circuit_breaker.error_rate_threshold_pct", "circuit_breaker.min_requests_before_trip",
            "circuit_breaker.open_state_duration_ms")
INTEGER = ("retry.max_attempts", "retry.backoff_ms", "timeout_ms", "circuit_breaker.min_requests_before_trip",
           "circuit_breaker.open_state_duration_ms")
OBJECTS = ("sla", "retry", "circuit_breaker", "error_handling")  # empty when every field inside is empty
SUB_HEAD = ("Value", "Units", "Provisional", "Updated", "Source", "Owner", "Review Due", "Target Date", "Item #")
SYSTEM_HEAD = ("Calculated Total", "Reported Total", "Target Budget", "Units", "Provisional", "Updated", "Source",
               "Owner", "Over Target", "Item #", "Shared Resource")
INSTRUCTIONS = (
    "Each subsystem has a tab showing the interfaces it provides. Outside parties have their own tab. "
    "Provided To identifies consumers. Received From identifies providers. Value and Units describe each item. "
    "An X in Provisional marks an estimate or an unresolved value. Updated records the build date. "
    "Source names the design records behind the value. Owner, Review Due and Target Date retain recorded responsibility and dates. "
    "The System tab shows subsystem budget allocations. Rebuild this workbook from its JSON source instead of editing cells.")


# ---------------------------------------------------------------- small helpers

def empty(v):
    return v is None or v == [] or v == "" or v == {}


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


_KEY = re.compile(r"^([^\[]+)\[(.+)\]$")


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


def one(docs, *patterns):
    """(file name, document) of the one copy file that matches a pattern."""
    import fnmatch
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


# ---------------------------------------------------------------- the upstream copies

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
        v = self.par[cid].get("value")
        if isinstance(v, str) and v.strip()[:1] in "{[":
            try:
                v = json.loads(v)
            except ValueError:
                pass
        if "key" in binding:
            v = v.get(binding["key"]) if isinstance(v, dict) else None
        if "index" in binding:
            i = binding["index"]
            if not isinstance(i, int) or isinstance(i, bool) or i < 0:
                raise SC.BadInput(f"{what}: index must be a whole number from 0, got {json.dumps(i)}")
            v = v[i] if isinstance(v, list) and len(v) > i else None
        if not number(v):
            return None
        if "scale" in binding:
            v = round(v * binding["scale"], 6)
        return v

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


# ---------------------------------------------------------------- the build

def check_spec(spec, smap, u):
    if not isinstance(spec, dict) or not isinstance(spec.get("sync_style_of_flow_class"), dict):
        raise SC.BadInput("the spec needs a sync_style_of_flow_class map")
    for i, b in enumerate(spec.get("values", [])):
        what = f"spec values/{i}"
        if b.get("field") not in BINDABLE:
            raise SC.BadInput(f"{what}: field {b.get('field')} cannot take a constant. It must be one of {', '.join(BINDABLE)}")
        a = b.get("applies_to", "all")
        if a != "all" and not (isinstance(a, dict) and set(a) == {"sync_style_in"} and isinstance(a["sync_style_in"], list)):
            raise SC.BadInput(f"{what}: applies_to must be all or {{\"sync_style_in\": [...]}}")
        u.constant(b, what)
    if spec.get("latency_target"):
        u.constant(spec["latency_target"], "spec latency_target")
    for i, b in enumerate(spec.get("system_budgets", [])):
        what = f"spec system_budgets/{i}"
        if not re.match(r"^BA\.\d+$", str(b.get("id"))):
            raise SC.BadInput(f"{what}: the id must be BA.<n>")
        if b.get("allocate") not in (None, "max_p95"):
            raise SC.BadInput(f"{what}: allocate must be max_p95 or absent")
        u.constant(b, what)
    groups = [s["id"] for s in u.n2.get("subsystems", [])]
    subs = smap.get("subsystems") if isinstance(smap, dict) else None
    if not isinstance(subs, list) or not subs:
        raise SC.BadInput("the subsystem map needs a list of subsystems")
    ext = (spec.get("external_tab") or {}).get("id", "EXT")
    seen, owner, tabs = set(), {}, set()
    for s in subs:
        sid, name = s.get("id"), s.get("name")
        if not isinstance(sid, str) or not sid or not isinstance(name, str) or not isinstance(s.get("groups"), list):
            raise SC.BadInput(f"subsystem {sid}: it needs an id, a name and a list of groups")
        if sid in seen or sid == ext:
            raise SC.BadInput(f"subsystem {sid} is named twice")
        seen.add(sid)
        for g in s["groups"]:
            if g not in groups:
                raise SC.BadInput(f"subsystem {sid}: group {g} is not an N2 subsystem")
            if g in owner:
                raise SC.BadInput(f"group {g} is in subsystems {owner[g]} and {sid}")
            owner[g] = sid
    for g in groups:
        if g not in owner:
            raise SC.BadInput(f"group {g} is in no subsystem of the map")
    for s in subs + [{"id": ext, "name": (spec.get("external_tab") or {}).get("name", "External actors")}]:
        tab = tab_name(s)
        if tab in tabs or tab in ("Instructions", "System") or re.search(r"[\[\]:*?/\\]", tab):
            raise SC.BadInput(f"the tab name {tab} is taken or holds a character a sheet name cannot hold")
        tabs.add(tab)


def tab_name(s):
    return f"{s['id']} {s['name']}"[:31]


class Fields:
    """The values, cites and Estimate marks of one record, set field by field."""

    def __init__(self, fields):
        self.fields, self.values, self.sources, self.marks = fields, {}, {}, set()

    def put(self, field, value, sources, estimate=False):
        self.values[field] = value
        if not empty(value):
            self.sources[field] = sources
        if estimate:
            self.marks.add(field)

    def nested(self, keep=("payload", "due_dates")):
        out = {}
        for field in self.fields:
            parts = field.split(".")
            node = out
            for p in parts[:-1]:
                node = node.setdefault(p, {})
            node[parts[-1]] = self.values.get(field)
        for name in OBJECTS:
            if name in out and name not in keep and all(empty(v) for v in out[name].values()):
                out[name] = None
        return out

    def tail(self):
        est = [f for f in self.fields if f in self.marks or empty(self.values.get(f))]
        return {"sources": {f: self.sources[f] for f in self.fields if f in self.sources}, "estimate": est}


def styles_of(u, spec, fids):
    m = spec["sync_style_of_flow_class"]
    with_class = [f for f in fids if u.classes.get(f)]
    return sorted({m.get(u.classes[f], u.classes[f]) for f in with_class}), with_class


def interface_spec(i, u, spec, target):
    iid = i["id"]
    n2 = cite("n2", [iid])
    fids = [str(f) for f in i.get("source_flow_ids") or []]
    styles, with_class = styles_of(u, spec, fids)
    timed = {f: u.p95(f) for f in fids if u.p95(f) is not None}
    p95 = max(timed.values()) if timed else None
    rec = Fields(INTERFACE_FIELDS)
    rec.put("producer", i.get("from"), n2)
    rec.put("consumer", i.get("to"), n2)
    rec.put("payload_name", i.get("name"), n2)
    rec.put("evidence_kind", i.get("evidence_kind"), n2)
    rec.put("payload.flows", fids, n2)
    rec.put("payload.records", [r["record"] if isinstance(r, dict) else r for r in i.get("records", [])], n2)
    rec.put("form_pairs", u.pairs.get(iid, []), cite("form-function", [iid]))
    rec.put("sync_style", styles[0] if len(styles) == 1 else None, cite("data-flows", with_class))
    rec.put("sync_styles", styles, cite("data-flows", with_class))
    proto = i.get("protocol")
    rec.put("protocol", None if proto in NO_TRANSPORT else proto, n2)
    rec.put("auth", None, [])
    guess = any(u.estimated(f) for f in timed)  # a p95 step of a cited flow is tagged ESTIMATE
    rec.put("sla.p95_latency_ms", p95, cite("data-flows", timed), estimate=guess)
    rec.put("sla.math_derivation", {"formula": "p95_latency_ms is the largest p95_chain_ms of the data flows of the interface",
                                    "inputs": timed, "kb_source": "inline", "result": p95} if timed else None,
            cite("data-flows", timed), estimate=guess)
    sla_constants = [spec["latency_target"]["constant"]] if target is not None else []
    for f in BINDABLE + ("retry.strategy", "retry.retry_on") + tuple(f for f, _, _ in INTERFACE_ROWS if f.startswith("error_handling.")):
        rec.put(f, [] if f == "retry.retry_on" else None, [])
    rec.put("sla.throughput_ceiling_rps", None, [])
    for b in spec.get("values", []):
        a = b.get("applies_to", "all")
        if a != "all" and not set(styles) & set(a["sync_style_in"]):
            continue
        v = u.constant(b, b["field"])
        if v is not None and b["field"] in INTEGER and float(v).is_integer():
            v = int(v)
        rec.put(b["field"], v, cite("requirements", [b["constant"]]), estimate=bool(b.get("estimate")))
        if v is not None and b["field"].startswith("sla.") and b["constant"] not in sla_constants:
            sla_constants.append(b["constant"])
    nfrs = [n for c in sla_constants for n in u.nfrs(c)]
    rec.put("sla.derivation_sources", [{"kind": "nfr", "nfr_id": n} for n in dict.fromkeys(nfrs)],
            cite("requirements", [c for c in sla_constants if u.nfrs(c)]))
    rec.put("failure_modes", u.controls.get(iid, []), cite("form-function", u.controls.get(iid, [])))
    basis = (i.get("criticality_basis") or {}).get("status")
    rec.put("criticality", i.get("criticality"), n2, estimate=basis == "unassessed_placeholder")
    for f in OWNER_FIELDS:
        rec.put(f, None, [])
    body = rec.nested()
    head = {"interface_id": iid, "n2_row_ref": f"{u.n2_name}#{iid}"}
    order = ("producer", "consumer", "payload_name", "protocol", "sync_style", "sla", "retry", "timeout_ms", "circuit_breaker",
             "auth", "error_handling", "evidence_kind", "sync_styles", "payload", "form_pairs", "failure_modes", "criticality",
             "champion", "due_dates")
    return {**head, **{k: body[k] for k in order}, **rec.tail()}


def external_spec(e, u, spec):
    eid = e["id"]
    n2 = cite("n2", [eid])
    fid = e.get("source_flow_id")
    styles, with_class = styles_of(u, spec, [fid] if fid else [])
    p95 = u.p95(fid) if fid else None
    rec = Fields(EXTERNAL_FIELDS)
    for f in ("subsystem", "direction", "external_actor", "name"):
        rec.put(f, e.get(f), n2)
    rec.put("flow", fid, n2)
    rec.put("payload_shape", e.get("payload_shape") or None, n2)
    rec.put("sync_style", styles[0] if len(styles) == 1 else None, cite("data-flows", with_class))
    proto = e.get("protocol")
    rec.put("protocol", None if proto in NO_TRANSPORT else proto, n2)
    rec.put("p95_latency_ms", p95, cite("data-flows", [fid] if p95 is not None else []), estimate=bool(fid) and u.estimated(fid))
    rec.put("criticality", e.get("criticality"), n2)
    rec.put("form_pairs", u.ext_pairs.get(eid, []), cite("form-function", [eid]))
    rec.put("failure_modes", u.controls.get(eid, []), cite("form-function", u.controls.get(eid, [])))
    for f in OWNER_FIELDS:
        rec.put(f, None, [])
    return {"id": eid, **rec.nested(), **rec.tail()}


def chain_sum(hops, p95):
    """(sum, hops with no p95). The sum is None when one hop has no p95. Each hop counts each time it occurs."""
    missing = [h for h in dict.fromkeys(hops) if p95.get(h) is None]
    return (None if missing or not hops else sum(p95[h] for h in hops)), missing


def chain_spec(c, p95, guessed, target, target_cite):
    total, missing = chain_sum(c.get("hops", []), p95)
    rec = Fields(CHAIN_FIELDS)
    n2 = cite("n2", [c["id"]])
    guess = any(h in guessed for h in c.get("hops", []))  # the sum of an Estimate is an Estimate
    rec.put("hops", list(c.get("hops", [])), n2)
    rec.put("sum_p95_latency_ms", total, n2, estimate=guess)
    rec.put("user_facing_nfr_p95_ms", target, target_cite)
    rec.put("budget_ok", None if total is None or target is None else total <= target, n2 + target_cite, estimate=guess)
    return {"chain_id": c["id"], "name": c.get("name", ""), **rec.nested(), "hops_without_p95": missing, **rec.tail()}


def budget_spec(b, u, subs, interfaces):
    alloc = b.get("allocate") == "max_p95"
    keys = [s["id"] for s in subs] if alloc else []
    rec = Fields(("constant", "target") + tuple(f"per_subsystem[{k}]" for k in keys) + ("true_total",))
    rec.put("constant", b["constant"], cite("requirements", [b["constant"]]))
    rec.put("target", u.constant(b, b["id"]), cite("requirements", [b["constant"]]))
    per, every = {}, []
    for s in subs if alloc else []:
        mine = [i for i in interfaces if i["producer"] in s["groups"]]
        vals = [i["sla"]["p95_latency_ms"] if i["sla"] else None for i in mine]
        per[s["id"]] = max(vals) if mine and None not in vals else None
        rec.put(f"per_subsystem[{s['id']}]", per[s["id"]], cite(STAGE, [i["interface_id"] for i in mine]))
        every += mine
    total = max(per.values()) if alloc and per and None not in per.values() else None
    rec.put("true_total", total, cite(STAGE, [i["interface_id"] for i in every]))
    return {"id": b["id"], "name": b.get("name", ""), "units": b.get("units", ""), "combine": "MAX" if alloc else None,
            "constant": b["constant"], "target": rec.values["target"], "per_subsystem": per, "true_total": total, **rec.tail()}


def build_doc(paths, up, spec, smap, stamp, spec_name, map_name):
    u = Upstream(up)
    check_spec(spec, smap, u)
    target = u.constant(spec["latency_target"], "spec latency_target") if spec.get("latency_target") else None
    target_cite = cite("requirements", [spec["latency_target"]["constant"]]) if spec.get("latency_target") else []
    ext_tab = spec.get("external_tab") or {}
    subs = [{"id": s["id"], "name": s["name"], "groups": list(s["groups"]), "tab": tab_name(s)} for s in smap["subsystems"]]
    ext = {"id": ext_tab.get("id", "EXT"), "name": ext_tab.get("name", "External actors"), "groups": [], "external": True}
    ext["tab"] = tab_name(ext)
    interfaces = [interface_spec(i, u, spec, target) for i in u.n2.get("interfaces", [])]
    p95 = {i["interface_id"]: (i["sla"] or {}).get("p95_latency_ms") for i in interfaces}
    guessed = {i["interface_id"] for i in interfaces if "sla.p95_latency_ms" in i["estimate"]}
    chains = [chain_spec(c, p95, guessed, target, target_cite) for c in u.n2.get("system_flows", []) + u.n2.get("control_loops", [])]
    return {
        "_schema": "module-7b.interface-specs.v1",
        "_output_path": f"interface-specs-v1-{stamp}.json",
        "_note": "Built by the prd interface-matrix stage. A field with no source in the five upstream stages is empty, "
                 "and the estimate list of its record names it. Every other output is built from this file.",
        "_upstream_refs": {"n2_matrix": u.n2_name, "nfrs": u.req_name, "fmea_early": "", "decision_network": u.dn_name},
        "produced_at": stamp,
        "produced_by": "prd interface-matrix build",
        "system_name": spec.get("system_name") or u.n2.get("project_name", ""),
        "upstream": [{"stage": s, "files": sorted(up[s]), "copy_sha256": SC.copy_sha256(paths[s])} for s in UPSTREAM],
        "inputs": {"spec": {"file": spec_name, "sha256": SC.sha256_canonical(spec)},
                   "subsystem_map": {"file": map_name, "sha256": SC.sha256_canonical(smap)}},
        "subsystems": subs + [ext],
        "interfaces": interfaces,
        "external_interfaces": [external_spec(e, u, spec) for e in u.n2.get("external_interfaces", [])],
        "chain_budgets": chains,
        "budget_allocation": [budget_spec(b, u, subs, interfaces) for b in spec.get("system_budgets", [])],
    }


# ---------------------------------------------------------------- the matrix rows, built from the file alone

def cell(v):
    """The text or number one workbook cell holds for a value."""
    if empty(v):
        return None
    if isinstance(v, bool):
        return "yes" if v else "no"
    if number(v) or isinstance(v, str):
        return v
    if isinstance(v, dict):
        if "formula" in v:
            return f"{v['formula']}. Result {fmt(v.get('result'))}"
        if "fields" in v:
            return f"{v.get('name', '')}: " + ", ".join(str(f.get("name")) for f in v.get("fields", []) if isinstance(f, dict))
        return SC.canonical(v)
    if all(isinstance(x, list) and len(x) == 2 for x in v):
        return ", ".join(f"{a} to {b}" for a, b in v)
    if all(isinstance(x, dict) for x in v):
        return ", ".join(" ".join(fmt(x[k]) for k in sorted(x)) for x in v)
    return ", ".join(fmt(x) for x in v)


def by(sources):
    out = {}
    for c in sources or []:
        if isinstance(c, dict):
            out.setdefault(str(c.get("stage")), []).append(str(c.get("id")))
    return "; ".join(f"{s} {', '.join(ids)}" for s, ids in out.items()) or None


def date_of(doc):
    s = str(doc.get("produced_at", ""))
    return f"{s[0:4]}-{s[4:6]}-{s[6:8]}" if re.match(r"^\d{8}", s) else s


def matrix_rows(doc):
    """{tab id: [row]}. One group row and one row per field for each interface and external interface, on the tab of
    its provider, and one Received row on the tab of its consumer. A row placed on no tab goes under None."""
    subs = [s for s in doc.get("subsystems") or [] if isinstance(s, dict)]
    tabs = {s.get("id"): [] for s in subs}
    owner = {g: s.get("id") for s in subs for g in s.get("groups", [])}
    ext = next((s.get("id") for s in subs if s.get("external")), None)
    names = {s.get("id"): s.get("tab") for s in subs}
    day = date_of(doc)

    def add(tab, rec, rid, kind, label, field=None, value=None, units="", to=(), frm=(), sources=None, estimate=False):
        due = rec.get("due_dates") if isinstance(rec.get("due_dates"), dict) else {}
        tabs.setdefault(tab, []).append({
            "tab": tab, "kind": kind, "label": label, "record": rid, "field": field, "value": value,
            "units": units if value is not None and units else None, "estimate": estimate, "last_updated": day,
            "last_updated_by": by(sources), "champion": rec.get("champion"), "estimate_update_due": due.get("estimate_update"),
            "actual_due": due.get("actual"), "provided_to": list(to), "received_from": list(frm)})

    def group(tab, rec, rid, label, rows, to, first_field):
        src, est = rec.get("sources") or {}, rec.get("estimate") or []
        add(tab, rec, rid, "group", label, to=to, sources=src.get(first_field))
        for field, text, units in rows:
            add(tab, rec, rid, "spec", text, field, cell(at(rec, field)), units, to=to, sources=src.get(field),
                estimate=field in est)

    crossing = []
    for i in doc.get("interfaces") or []:
        p, c = owner.get(i.get("producer")), owner.get(i.get("consumer"))
        to = [c] if c is not None and c != p else []
        group(p, i, i.get("interface_id"), f"{i.get('interface_id')} {i.get('payload_name')}", INTERFACE_ROWS, to, "payload_name")
        if to:
            crossing.append((c, p, i))
    inbound = []
    for e in doc.get("external_interfaces") or []:
        g = owner.get(e.get("subsystem"))
        if e.get("direction") == "inbound":
            tab, to, word = ext, [g] if g is not None else [], "from"
            if g is not None:
                inbound.append((g, e))
        else:
            tab, to, word = g, [ext] if ext is not None else [], "to"
        group(tab, e, e.get("id"), f"{e.get('id')} {e.get('name')}, {word} {e.get('external_actor')}", EXTERNAL_ROWS, to, "name")
    for c, p, i in crossing:
        add(c, i, i.get("interface_id"), "received", f"Received: {i.get('interface_id')} {i.get('payload_name')}",
            value=f"See the tab {names.get(p)}", frm=[p], sources=(i.get("sources") or {}).get("payload_name"))
    for g, e in inbound:
        add(g, e, e.get("id"), "received", f"Received: {e.get('id')} {e.get('name')}, from {e.get('external_actor')}",
            value=f"See the tab {names.get(ext)}", frm=[ext], sources=(e.get("sources") or {}).get("name"))
    return tabs


# ---------------------------------------------------------------- the two exports

def write_workbook(doc, path):
    openpyxl = load_openpyxl()
    from openpyxl.styles import Font
    if os.path.exists(path):
        raise SC.BadInput(f"refusing to overwrite {path}")
    tabs = matrix_rows(doc)
    subs = doc["subsystems"]
    n, day = len(subs), date_of(doc)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Instructions"
    ws["B5"] = f"Interface matrix, {doc.get('system_name', '')}"
    ws["B6"] = f"Built from {doc.get('_output_path', '')}, {day}"
    ws["B8"] = "Instructions:"
    ws["B9"] = INSTRUCTIONS
    inside = [s for s in subs if not s.get("external")]
    k = len(inside)
    ws = wb.create_sheet("System")
    ws["A1"] = "Interface matrix: the budget allocation per subsystem"
    for j, h in enumerate(("System",) + tuple(s["tab"] for s in inside) + SYSTEM_HEAD, start=1):
        ws.cell(3, j, h)
    from openpyxl.utils import get_column_letter
    for r, b in enumerate(doc.get("budget_allocation", []), start=4):
        est = b.get("estimate") or []
        for j, s in enumerate(inside, start=2):
            ws.cell(r, j, (b.get("per_subsystem") or {}).get(s["id"]))
        if b.get("combine"):
            ws.cell(r, k + 2, f"={b['combine']}({get_column_letter(2)}{r}:{get_column_letter(k + 1)}{r})")
        ws.cell(r, k + 3, b.get("true_total"))
        ws.cell(r, k + 4, b.get("target"))
        ws.cell(r, k + 5, b.get("units") or None)
        ws.cell(r, k + 6, "X" if est else None)
        ws.cell(r, k + 7, day)
        ws.cell(r, k + 8, by((b.get("sources") or {}).get("target") or (b.get("sources") or {}).get("constant")))
        over = None if b.get("true_total") is None or b.get("target") is None else b["true_total"] > b["target"]
        ws.cell(r, k + 10, "not known" if over is None else ("over" if over else "no"))
        ws.cell(r, k + 11, r - 3)
        ws.cell(r, k + 12, b.get("name"))
    for s in subs:
        ws = wb.create_sheet(s["tab"])
        ws["A1"] = f"Interface matrix: {s['tab']}"
        for j, h in enumerate(tuple(x["tab"] for x in subs) + SUB_HEAD + ("Group", "Item"), start=1):
            ws.cell(3, j, h)
        for r, row in enumerate(tabs.get(s["id"], []), start=4):
            for j, other in enumerate(subs, start=1):
                if other["id"] in row["provided_to"]:
                    ws.cell(r, j, "Provided To")
                elif other["id"] in row["received_from"]:
                    ws.cell(r, j, "Received From")
            ws.cell(r, n + 1, row["value"])
            ws.cell(r, n + 2, row["units"])
            ws.cell(r, n + 3, "X" if row["estimate"] else None)
            ws.cell(r, n + 4, row["last_updated"])
            ws.cell(r, n + 5, row["last_updated_by"])
            ws.cell(r, n + 6, row["champion"])
            ws.cell(r, n + 7, row["estimate_update_due"])
            ws.cell(r, n + 8, row["actual_due"])
            ws.cell(r, n + 9, r - 3)
            if row["kind"] == "spec":
                ws.cell(r, n + 11, row["label"])
            else:
                ws.cell(r, n + 10, row["label"]).font = Font(bold=True)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)


def counts(doc):
    """The counts the markdown states and IM.R14 recomputes. Empty is allowed and counted here."""
    ifs, exts = doc.get("interfaces") or [], doc.get("external_interfaces") or []
    chains = doc.get("chain_budgets") or []
    tabs = matrix_rows(doc)
    return [("Interfaces", len(ifs)), ("External interfaces", len(exts)), ("Chains", len(chains)),
            ("Chains not known", sum(1 for c in chains if c.get("sum_p95_latency_ms") is None)),
            ("Subsystem tabs", len(doc.get("subsystems") or [])), ("Matrix rows", sum(len(t) for t in tabs.values())),
            ("Interfaces with no champion", sum(1 for i in ifs if empty(i.get("champion")))),
            ("External interfaces with no champion", sum(1 for e in exts if empty(e.get("champion")))),
            ("Records with no estimated update due date", sum(1 for r in ifs + exts if empty(at(r, "due_dates.estimate_update")))),
            ("Records with no actual due date", sum(1 for r in ifs + exts if empty(at(r, "due_dates.actual"))))]


def field_counts(doc):
    ifs = doc.get("interfaces") or []
    return [(f, sum(1 for i in ifs if not empty(at(i, f))), sum(1 for i in ifs if empty(at(i, f)))) for f in INTERFACE_FIELDS]


def md_cell(v):
    return fmt(v).replace("|", "/").replace("\n", " ")


def within(c):
    ok = c.get("budget_ok")
    return "not known" if ok is None else ("yes" if ok else "no")


def markdown(doc):
    L = [f"# Interface matrix, {doc.get('system_name', '')}", "",
         f"Built from `{doc.get('_output_path', '')}`. Every value is read from that file. A value with no source in the "
         "design is empty there, and its record marks it Estimate.", "",
         "## Counts", "", "| Count | Value |", "|---|---|"]
    L += [f"| {a} | {md_cell(b)} |" for a, b in counts(doc)]
    L += ["", "## Values per field", "", "| Field | Interfaces with a value | Interfaces with no value |", "|---|---|---|"]
    L += [f"| {f} | {a} | {b} |" for f, a, b in field_counts(doc)]
    L += ["", "## Interfaces", "",
          "| ID | From | To | Name | Kind | Sync style | p95 ms | Availability % | Retry attempts | Form pairs | Failure modes | Estimate fields |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i in doc.get("interfaces") or []:
        L.append("| " + " | ".join(md_cell(x) for x in (
            i.get("interface_id"), i.get("producer"), i.get("consumer"), i.get("payload_name"), i.get("evidence_kind"),
            ", ".join(i.get("sync_styles") or []) or None, at(i, "sla.p95_latency_ms"), at(i, "sla.availability_pct"),
            at(i, "retry.max_attempts"), len(i.get("form_pairs") or []), len(i.get("failure_modes") or []),
            len(i.get("estimate") or []))) + " |")
    L += ["", "## External interfaces", "",
          "| ID | Group | Direction | Actor | Name | Flow | Sync style | p95 ms | Criticality |", "|---|---|---|---|---|---|---|---|---|"]
    for e in doc.get("external_interfaces") or []:
        L.append("| " + " | ".join(md_cell(e.get(k)) for k in (
            "id", "subsystem", "direction", "external_actor", "name", "flow", "sync_style", "p95_latency_ms", "criticality")) + " |")
    L += ["", "## Chains", "", "| Chain | Hops | Sum of p95, ms | Target, ms | Within target | Hops with no p95 |",
          "|---|---|---|---|---|---|"]
    for c in doc.get("chain_budgets") or []:
        total = c.get("sum_p95_latency_ms")
        L.append(f"| {md_cell(c.get('chain_id'))} {md_cell(c.get('name'))} | {len(c.get('hops') or [])} | "
                 f"{'not known' if total is None else md_cell(total)} | {md_cell(c.get('user_facing_nfr_p95_ms'))} | "
                 f"{within(c)} | {', '.join(c.get('hops_without_p95') or []) or 'none'} |")
    inside = [s for s in doc.get("subsystems") or [] if not s.get("external")]
    L += ["", "## Budget allocation per subsystem", "",
          "| Budget | " + " | ".join(s["id"] for s in inside) + " | True total | Target | Units |",
          "|---|" + "---|" * len(inside) + "---|---|---|"]
    for b in doc.get("budget_allocation") or []:
        per = b.get("per_subsystem") or {}
        L.append(f"| {b.get('id')} {md_cell(b.get('name'))} | " + " | ".join(md_cell(per.get(s["id"])) for s in inside)
                 + f" | {md_cell(b.get('true_total'))} | {md_cell(b.get('target'))} | {md_cell(b.get('units'))} |")
    return "\n".join(L) + "\n"


def md_tables(text):
    """{section heading: [[cell, ...], ...]}, the body rows of the first table under each '## ' heading."""
    out, head = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            head = line[3:].strip()
            out[head] = []
        elif head and line.startswith("|") and not re.match(r"^\|(\s*-+\s*\|)+\s*$", line):
            out[head].append([c.strip() for c in line.strip().strip("|").split("|")])
    return {h: rows[1:] for h, rows in out.items()}


def export(doc, out_dir, stamp):
    xlsx = os.path.join(out_dir, f"interface-matrix-{stamp}.xlsx")
    md = os.path.join(out_dir, f"interface-matrix-{stamp}.md")
    for p in (xlsx, md):
        if os.path.exists(p):
            raise SC.BadInput(f"refusing to overwrite {p}")
    load_openpyxl()
    write_workbook(doc, xlsx)
    SC.write_new(md, markdown(doc))
    return xlsx, md


# ---------------------------------------------------------------- the rules

def guard(report, rule_id, per_record, fn):
    """Run one rule. A rule that raises on bad data fails, with the error as evidence. It never crashes the check."""
    try:
        fn()
    except SC.BadInput:
        raise
    except Exception as e:  # noqa: BLE001
        reason = f"the rule could not read the file: {type(e).__name__}: {e}"[:400]
        done = {r["rule_id"] for r in report.rules}
        if per_record:
            if rule_id not in done:
                report.rule(rule_id, rule_id, "record", [])
            if rule_id + ".baseline" not in done:
                report.rule(rule_id + ".baseline", rule_id, "stage", [reason])
        elif rule_id not in done:
            report.rule(rule_id, rule_id, "stage", [reason])


def missing(up, stages):
    return [s for s in stages if s not in up]


def not_run(report, rule_id, rule_class, stages):
    report.not_run(rule_id, rule_id, rule_class, f"not evaluated: no --upstream copy of {', '.join(stages)}")


@functools.lru_cache(maxsize=None)
def schema_view():
    def widen(node):
        if isinstance(node, dict):
            if node.get("pattern") in WIDER:
                node["pattern"] = WIDER[node["pattern"]]
            for v in node.values():
                widen(v)
        elif isinstance(node, list):
            for v in node:
                widen(v)
        return node
    with open(SCHEMA_PATH) as f:
        return SC.zod_view(widen(json.load(f)))


def excused(error, rec, fields):
    """True when a schema error sits on an empty value that the record marks Estimate. An empty object is excused when
    every field inside it is marked."""
    if not empty(error.instance):
        return False
    path = ".".join(str(p) for p in error.absolute_path)
    est = set(rec.get("estimate") or []) if isinstance(rec.get("estimate"), list) else set()
    if path in est:
        return True
    inner = [f for f in fields if f.startswith(path + ".")]
    return bool(path) and bool(inner) and all(f in est for f in inner)


def schema_problems(rec, kind):
    """S1 for one record: the errors the pinned schema copy finds, less the empty values marked Estimate."""
    js = load_jsonschema()
    props = schema_view()["properties"]
    item, fields = (props["interfaces"]["items"], INTERFACE_FIELDS) if kind == "interface" else (props["chain_budgets"]["items"], CHAIN_FIELDS)
    out = []
    for e in sorted(js.Draft7Validator(item).iter_errors(rec), key=lambda e: [str(p) for p in e.absolute_path]):
        if excused(e, rec, fields):
            continue
        m = re.match(r"'(.+)' is a required property$", e.message)
        out.append(f"missing required field '{m.group(1)}'" if m else
                   f"field {'.'.join(str(p) for p in e.absolute_path) or '(record)'}: {e.message}"[:300])
    return out


def rule_s1(report, doc):
    js = load_jsonschema()
    root = dict(schema_view())
    props = dict(root["properties"])
    props["interfaces"] = {**props["interfaces"], "items": {}}
    props["chain_budgets"] = {**props["chain_budgets"], "items": {}}
    root["properties"] = props
    errors = [f"/{'/'.join(str(p) for p in e.absolute_path)}: {e.message}"[:300]
              for e in js.Draft7Validator(root).iter_errors(doc)]
    bad = [i.get("interface_id", "?") for i in doc.get("interfaces") or [] if not isinstance(i, dict) or schema_problems(i, "interface")]
    bad += [c.get("chain_id", "?") for c in doc.get("chain_budgets") or [] if not isinstance(c, dict) or schema_problems(c, "chain")]
    report.per_record("IM.S1", "IM.S1", list(dict.fromkeys(bad)))
    report.rule("IM.S1.root", "IM.S1.root", "stage", errors)


def tab_of(doc):
    return {g: s.get("id") for s in doc.get("subsystems") or [] for g in s.get("groups", [])}


def row_rules(report, doc, tabs, up):
    """IM.R1 to IM.R7, the seven checks of the hand build, on the rows built from the file."""
    known = set(t for t in tabs if t is not None)
    rows = [r for t in tabs.values() for r in t]

    def where(r):
        return f"{r['tab']} {r['record']} {r['label']}"

    def r1():
        bad = []
        for r in rows:
            if r["tab"] is None:
                bad.append(f"{r['record']} {r['label']}: on no tab")
            if not r["label"] or r["kind"] not in ("group", "spec", "received"):
                bad.append(f"{where(r)}: no label or kind")
            bad += [f"{where(r)}: names the tab {x}, which does not exist" for x in r["provided_to"] + r["received_from"] if x not in known]
            if r["value"] is not None and not (number(r["value"]) or isinstance(r["value"], str)):
                bad.append(f"{where(r)}: the value is not text or a number")
            if r["units"] and r["value"] is None:
                bad.append(f"{where(r)}: units with no value")
        report.rule("IM.R1", "IM.R1", "stage", bad)
    guard(report, "IM.R1", False, r1)

    if missing(up, ["n2"]):
        for rid in ("IM.R2", "IM.R3", "IM.R4"):
            not_run(report, rid, "stage", ["n2"])
    else:
        def coverage():
            _, n2 = one(up["n2"], "n2-chart-*.json")
            owner = tab_of(doc)
            ext = next((s.get("id") for s in doc.get("subsystems") or [] if s.get("external")), None)

            def count(tab, rid, kind):  # a row on no tab is on no tab of the stage
                return 0 if tab is None else sum(1 for r in tabs.get(tab, []) if r["record"] == rid and r["kind"] == kind)
            r2 = [i["id"] for i in n2.get("interfaces", []) if count(owner.get(i["from"]), i["id"], "group") != 1]
            r3 = [i["id"] for i in n2.get("interfaces", []) if (None in (owner.get(i["from"]), owner.get(i["to"]))
                  or owner.get(i["from"]) != owner.get(i["to"])) and count(owner.get(i["to"]), i["id"], "received") != 1]
            r4 = [e["id"] for e in n2.get("external_interfaces", [])
                  if count(ext if e.get("direction") == "inbound" else owner.get(e.get("subsystem")), e["id"], "group") != 1]
            report.rule("IM.R2", "IM.R2", "stage", r2)
            report.rule("IM.R3", "IM.R3", "stage", r3)
            report.rule("IM.R4", "IM.R4", "stage", r4)
        guard(report, "IM.R2", False, coverage)
        for rid in ("IM.R3", "IM.R4"):
            if rid not in {r["rule_id"] for r in report.rules}:
                report.rule(rid, rid, "stage", ["not evaluated: IM.R2 could not read the file"])
    guard(report, "IM.R5", False, lambda: report.rule("IM.R5", "IM.R5", "stage", [
        f"{where(r)}: provides to its own tab" for r in rows if r["tab"] in r["provided_to"] + r["received_from"]]))
    guard(report, "IM.R6", False, lambda: report.rule("IM.R6", "IM.R6", "stage", [
        where(r) for r in rows if r["value"] is not None and not r["last_updated_by"]]))
    guard(report, "IM.R7", False, lambda: report.rule("IM.R7", "IM.R7", "stage", [
        where(r) for r in rows if r["kind"] == "spec" and r["value"] is None and not r["estimate"]]))


def rule_r8(report, doc, up):
    _, alloc = one(up["form-function"], "requirement-allocation-*.json")
    bad = []
    for kind, lst, key in (("internal_interfaces", doc.get("interfaces") or [], "interface_id"),
                           ("external_exchanges", doc.get("external_interfaces") or [], "id")):
        have = {r.get(key): [list(p) for p in r.get("form_pairs") or []] for r in lst}
        for x in alloc.get(kind, []):
            if x["id"] not in have:
                bad.append(f"{x['id']} has no record, so its form pairs have no row")
                continue
            bad += [f"{x['id']} {p[0]} to {p[1]} has no row" for p in x.get("form_pairs", []) if list(p) not in have[x["id"]]]
    if not any(r.get("form_pairs") for r in (doc.get("interfaces") or []) + (doc.get("external_interfaces") or []) if isinstance(r, dict)):
        bad.append("no interface or external exchange has a form pair, so the form-function allocation was not read")
    report.rule("IM.R8", "IM.R8", "stage", bad)


def records(doc):
    """(record ID, kind, record) for each record the file holds."""
    out = [(i.get("interface_id"), "interface", i) for i in doc.get("interfaces") or [] if isinstance(i, dict)]
    out += [(e.get("id"), "external", e) for e in doc.get("external_interfaces") or [] if isinstance(e, dict)]
    out += [(c.get("chain_id"), "chain", c) for c in doc.get("chain_budgets") or [] if isinstance(c, dict)]
    out += [(b.get("id"), "budget", b) for b in doc.get("budget_allocation") or [] if isinstance(b, dict)]
    return out


def cite_problems(rec, kind, ids, n2_files):
    """IM.R9 for one record: every cite that no upstream copy holds."""
    out = []
    n2, df, ff, req = ids["n2"], ids["data-flows"], ids["form-function"], ids["requirements"]

    def need(value, pool, what):
        if str(value) not in pool:
            out.append(f"{what} {value} is in no upstream copy")
    for field, lst in (rec.get("sources") or {}).items():
        for c in lst if isinstance(lst, list) else [lst]:
            if not isinstance(c, dict) or c.get("stage") not in ids:
                out.append(f"{field}: the cite {c} names no upstream stage")
            else:
                need(c.get("id"), ids[c["stage"]], f"{field}: {c['stage']}")
    for p in rec.get("form_pairs") or []:
        for f in p if isinstance(p, list) else [p]:
            if f is not None:  # form-function writes null for an outside party with no form. Null is no cite.
                need(f, ff, "form")
    for f in rec.get("failure_modes") or []:
        need(f, ff | req, "failure mode")
    if kind == "interface":
        for f in ("interface_id", "producer", "consumer"):
            need(rec.get(f), n2, f)
        ref = str(rec.get("n2_row_ref", ""))
        name, _, rid = ref.partition("#")
        if name not in n2_files or rid not in n2:
            out.append(f"n2_row_ref {ref} names no file and row of the n2 copy")
        for f in at(rec, "payload.flows") or []:
            need(f, df, "flow")
        for d in at(rec, "sla.derivation_sources") or []:
            if not isinstance(d, dict):
                out.append(f"derivation source {d} is not an object")
            elif d.get("kind") == "nfr":
                need(d.get("nfr_id"), req, "NFR")
            elif d.get("kind") == "fmea":
                need(d.get("fmea_row_id"), ff | req, "FMEA row")
            else:
                out.append(f"derivation source of kind {d.get('kind')} names nothing an upstream copy holds")
    elif kind == "external":
        need(rec.get("id"), n2, "id")
        need(rec.get("subsystem"), n2, "subsystem")
        if rec.get("flow") is not None:
            need(rec.get("flow"), df, "flow")
    elif kind == "chain":
        need(rec.get("chain_id"), n2, "chain")
        for h in rec.get("hops") or []:
            need(h, n2, "hop")
    return out


def rule_r9(report, doc, up):
    ids = {s: id_index(up[s]) for s in UPSTREAM}
    ids[STAGE] = {str(r) for r, _, _ in records(doc)}
    bad = [rid for rid, kind, rec in records(doc) if cite_problems(rec, kind, ids, set(up["n2"]))]
    report.per_record("IM.R9", "IM.R9", bad)


def fields_of(kind, rec):
    if kind == "interface":
        return INTERFACE_FIELDS
    if kind == "external":
        return EXTERNAL_FIELDS
    if kind == "chain":
        return CHAIN_FIELDS
    return ("constant", "target", "true_total") + tuple(f"per_subsystem[{k}]" for k in rec.get("per_subsystem") or {})


def value_problems(rec, kind):
    """IM.R10 for one record: a value with no cite, an empty value with no Estimate mark, a cite or mark of no field."""
    fields = fields_of(kind, rec)
    src = rec.get("sources") if isinstance(rec.get("sources"), dict) else {}
    est = rec.get("estimate") if isinstance(rec.get("estimate"), list) else []
    out = [] if src else ["the record cites no upstream record"]
    for f in fields:
        if empty(at(rec, f)):
            if f not in est:
                out.append(f"{f} is empty and not marked Estimate")
        elif not (isinstance(src.get(f), list) and src[f]):
            out.append(f"{f} has a value and no source")
    out += [f"sources names {f}, which is not a field" for f in src if f not in fields]
    out += [f"estimate names {f}, which is not a field" for f in est if f not in fields]
    return out


def owner_problems(rec):
    """IM.R13 for one record: the champion and due date fields exist. Empty is allowed and counted in the markdown."""
    out = [] if "champion" in rec else ["no champion field"]
    due = rec.get("due_dates")
    if not isinstance(due, dict) or not all(k in due for k in ("estimate_update", "actual")):
        out.append("no due_dates field with estimate_update and actual")
    return out


def chain_problems(c, p95):
    total, miss = chain_sum(c.get("hops") or [], p95)
    target, out = c.get("user_facing_nfr_p95_ms"), []
    if miss:
        if c.get("sum_p95_latency_ms") is not None:
            out.append(f"the sum is a number, and {', '.join(miss)} has no p95. It must read not known")
        if c.get("budget_ok") is not None:
            out.append("budget_ok is set, and the sum is not known")
        if list(c.get("hops_without_p95") or []) != miss:
            out.append(f"hops_without_p95 must be {miss}")
        return out
    have = c.get("sum_p95_latency_ms")
    if not number(have) or abs(have - total) > 1e-9:
        out.append(f"the sum is {have}, the hops add up to {total}")
    ok = None if not number(target) else total <= target
    if c.get("budget_ok") is not ok:
        out.append(f"budget_ok is {c.get('budget_ok')}, it must be {ok}")
    return out


def rule_r12(report, doc, path):
    openpyxl = load_openpyxl()
    try:
        wb = openpyxl.load_workbook(path)
    except Exception as e:  # noqa: BLE001
        report.rule("IM.R12", "IM.R12", "stage", [f"the workbook cannot be opened: {type(e).__name__}: {e}"[:300]])
        return
    tabs = matrix_rows(doc)
    subs = doc.get("subsystems") or []
    n = len(subs)
    want = ["Instructions", "System"] + [s["tab"] for s in subs]
    bad = [] if wb.sheetnames == want else [f"the tabs are {wb.sheetnames}, the JSON gives {want}"]
    groups = {"interface": 0, "external": 0}
    ifs = {i.get("interface_id") for i in doc.get("interfaces") or []}
    exts = {e.get("id") for e in doc.get("external_interfaces") or []}
    for s in subs:
        if s["tab"] not in wb.sheetnames:
            continue
        ws = wb[s["tab"]]
        head = [ws.cell(3, c).value for c in range(1, ws.max_column + 1)]
        if head != [x["tab"] for x in subs] + list(SUB_HEAD) + ["Group", "Item"]:
            bad.append(f"{s['tab']}: the header row is not in the column order")
        got = [r for r in range(4, ws.max_row + 1) if ws.cell(r, n + 10).value or ws.cell(r, n + 11).value]
        if len(got) != len(tabs.get(s["id"], [])):
            bad.append(f"{s['tab']}: the workbook holds {len(got)} rows, the JSON {len(tabs.get(s['id'], []))}")
        for r in got:
            label = str(ws.cell(r, n + 10).value or "")
            first = label.split(" ")[0]
            if first in ifs:
                groups["interface"] += 1
            elif first in exts:
                groups["external"] += 1
    if groups["interface"] != len(ifs):
        bad.append(f"the workbook holds {groups['interface']} interface groups, the JSON {len(ifs)}")
    if groups["external"] != len(exts):
        bad.append(f"the workbook holds {groups['external']} external interface groups, the JSON {len(exts)}")
    if "System" in wb.sheetnames:
        ws, k = wb["System"], len([s for s in subs if not s.get("external")])
        head = [ws.cell(3, c).value for c in range(1, ws.max_column + 1)]
        if head != ["System"] + [s["tab"] for s in subs if not s.get("external")] + list(SYSTEM_HEAD):
            bad.append("System: the header row is not in the column order")
        have = sum(1 for r in range(4, ws.max_row + 1) if ws.cell(r, k + 12).value)
        if have != len(doc.get("budget_allocation") or []):
            bad.append(f"System: the workbook holds {have} budget rows, the JSON {len(doc.get('budget_allocation') or [])}")
    report.rule("IM.R12", "IM.R12", "stage", bad)


def rule_r14(report, doc, path):
    try:
        with open(path) as f:
            t = md_tables(f.read())
    except OSError as e:
        report.rule("IM.R14", "IM.R14", "stage", [f"the markdown cannot be read: {e}"])
        return
    bad = [f"no section {h}" for h in ("Counts", "Values per field", "Interfaces", "External interfaces", "Chains") if h not in t]
    have = {r[0]: r[1] for r in t.get("Counts", []) if len(r) > 1}
    for label, value in counts(doc):
        if have.get(label) != md_cell(value):
            bad.append(f"Counts {label}: the markdown says {have.get(label)}, the JSON gives {md_cell(value)}")
    have = {r[0]: r[1:3] for r in t.get("Values per field", []) if len(r) > 2}
    for f, a, b in field_counts(doc):
        if have.get(f) != [str(a), str(b)]:
            bad.append(f"Values per field {f}: the markdown says {have.get(f)}, the JSON gives {[a, b]}")
    for head, lst, key in (("Interfaces", doc.get("interfaces") or [], "interface_id"),
                           ("External interfaces", doc.get("external_interfaces") or [], "id")):
        got, want = [r[0] for r in t.get(head, [])], [md_cell(x.get(key)) for x in lst]
        if got != want:
            bad.append(f"{head}: the markdown lists {len(got)} IDs, the JSON {len(want)}, or in another order")
    rows = {r[0].split(" ")[0]: r for r in t.get("Chains", [])}
    for c in doc.get("chain_budgets") or []:
        r = rows.get(c.get("chain_id"))
        total = c.get("sum_p95_latency_ms")
        if r is None or len(r) < 5:
            bad.append(f"{c.get('chain_id')} has no line in Chains")
        elif r[2] != ("not known" if total is None else md_cell(total)) or r[4] != within(c):
            bad.append(f"{c.get('chain_id')}: the markdown says {r[2]}, {r[4]}, the JSON gives "
                       f"{'not known' if total is None else md_cell(total)}, {within(c)}")
    report.rule("IM.R14", "IM.R14", "stage", bad)


def rule_r15(report, doc, smap, up):
    inside = [s for s in doc.get("subsystems") or [] if not s.get("external")]
    have = {s.get("id"): (s.get("name"), list(s.get("groups") or [])) for s in inside}
    want = {s.get("id"): (s.get("name"), list(s.get("groups") or [])) for s in (smap.get("subsystems") or [])}
    bad = [f"{sid}: the file holds {have.get(sid)}, the map {want.get(sid)}" for sid in dict.fromkeys(list(want) + list(have))
           if have.get(sid) != want.get(sid)]
    if "n2" in up:
        _, n2 = one(up["n2"], "n2-chart-*.json")
        for g in n2.get("subsystems", []):
            n = sum(1 for s in inside if g["id"] in (s.get("groups") or []))
            if n != 1:
                bad.append(f"group {g['id']} is in {n} subsystems")
    report.rule("IM.R15", "IM.R15", "stage", bad)


def rule_r16(report, doc, up):
    _, n2 = one(up["n2"], "n2-chart-*.json")
    bad = []
    for lst, key, n2_lst, what in ((doc.get("interfaces") or [], "interface_id", n2.get("interfaces", []), "spec"),
                                   (doc.get("external_interfaces") or [], "id", n2.get("external_interfaces", []), "record"),
                                   (doc.get("chain_budgets") or [], "chain_id",
                                    n2.get("system_flows", []) + n2.get("control_loops", []), "chain budget")):
        have = [r.get(key) for r in lst]
        want = [x["id"] for x in n2_lst]
        bad += [f"{x} has no {what}" for x in want if have.count(x) != 1]
        bad += [f"{x} is not in the N2 chart" for x in have if x not in want]
    n2_if = {i["id"]: i for i in n2.get("interfaces", [])}
    for i in doc.get("interfaces") or []:
        m = n2_if.get(i.get("interface_id"))
        if m and (i.get("producer"), i.get("consumer")) != (m.get("from"), m.get("to")):
            bad.append(f"{i.get('interface_id')} runs {i.get('producer')} to {i.get('consumer')}, the N2 chart says {m.get('from')} to {m.get('to')}")
    report.rule("IM.R16", "IM.R16", "stage", bad)


def run_rules(report, doc, up, workbook=None, markdown=None, subsystem_map=None):
    """Every rule of the stage, in rule order. up maps a stage to the documents of its copy."""
    report.source(SCHEMA_REL, SCHEMA_COMMIT, SC.sha256_bytes(SCHEMA_PATH))
    load_jsonschema()
    guard(report, "IM.S1", True, lambda: rule_s1(report, doc))
    if "IM.S1.root" not in {r["rule_id"] for r in report.rules}:
        report.rule("IM.S1.root", "IM.S1.root", "stage", ["not evaluated: IM.S1 could not read the file"])
    try:
        tabs = matrix_rows(doc)
    except Exception as e:  # noqa: BLE001
        tabs = {None: []}
        report.rule("IM.R1", "IM.R1", "stage", [f"the rows cannot be built: {type(e).__name__}: {e}"[:300]])
    if "IM.R1" in {r["rule_id"] for r in report.rules}:
        for rid in ("IM.R2", "IM.R3", "IM.R4", "IM.R5", "IM.R6", "IM.R7"):
            report.rule(rid, rid, "stage", ["not evaluated: the rows cannot be built"])
    else:
        row_rules(report, doc, tabs, up)
    if missing(up, ["form-function"]):
        not_run(report, "IM.R8", "stage", ["form-function"])
    else:
        guard(report, "IM.R8", False, lambda: rule_r8(report, doc, up))
    if missing(up, UPSTREAM):
        not_run(report, "IM.R9", "record", missing(up, UPSTREAM))
    else:
        guard(report, "IM.R9", True, lambda: rule_r9(report, doc, up))
    guard(report, "IM.R10", True, lambda: report.per_record("IM.R10", "IM.R10", [
        rid for rid, kind, rec in records(doc) if value_problems(rec, kind)]))

    def r11():
        p95 = {i.get("interface_id"): at(i, "sla.p95_latency_ms") for i in doc.get("interfaces") or []}
        report.per_record("IM.R11", "IM.R11", [c.get("chain_id") for c in doc.get("chain_budgets") or [] if chain_problems(c, p95)])
    guard(report, "IM.R11", True, r11)
    if workbook is None:
        report.not_run("IM.R12", "IM.R12", "stage", "not evaluated: no --workbook")
    else:
        guard(report, "IM.R12", False, lambda: rule_r12(report, doc, workbook))
    guard(report, "IM.R13", True, lambda: report.per_record("IM.R13", "IM.R13", [
        rid for rid, kind, rec in records(doc) if kind in ("interface", "external") and owner_problems(rec)]))
    if markdown is None:
        report.not_run("IM.R14", "IM.R14", "stage", "not evaluated: no --markdown")
    else:
        guard(report, "IM.R14", False, lambda: rule_r14(report, doc, markdown))
    if subsystem_map is None:
        report.not_run("IM.R15", "IM.R15", "stage", "not evaluated: no --subsystem-map")
    else:
        guard(report, "IM.R15", False, lambda: rule_r15(report, doc, subsystem_map, up))
    if missing(up, ["n2"]):
        not_run(report, "IM.R16", "stage", ["n2"])
    else:
        guard(report, "IM.R16", False, lambda: rule_r16(report, doc, up))


# ---------------------------------------------------------------- the contract handlers

def contract_check(args, report):
    _, doc = one(args.docs, SPECS_FILE)
    up = {s: SC.copy_docs(p) for s, p in args.upstream.items() if s in UPSTREAM}
    smap = read_json(args.subsystem_map, "the subsystem map") if args.subsystem_map else None
    for flag, p in (("--workbook", args.workbook), ("--markdown", args.markdown)):
        if p and not os.path.isfile(p):
            raise SC.BadInput(f"{flag} {p} does not exist")
    run_rules(report, doc, up, workbook=args.workbook, markdown=args.markdown, subsystem_map=smap)


def element_id(rid):
    """The ID of the element a change record lands on: the record ID without PREFIX. Only the four shared kinds carry it."""
    return rid[len(PREFIX):] if rid.startswith(PREFIX) and SHARED_ID.match(rid[len(PREFIX):]) else rid


def bare_id_problems(records_in, problems):
    """The ID pattern line of a bare IF-, EXT-, SF- or CL- record, as a line that names the prefixed ID to write."""
    for r in records_in:
        rid = r.get("id") if isinstance(r, dict) else None
        if isinstance(rid, str) and SHARED_ID.match(rid):
            line = f"{rid}: the ID does not match {ID_PATTERN}"
            say = f"{rid}: write the record ID as {PREFIX}{rid}. The prefix keeps it apart from the n2 record {rid} in check T6"
            problems = [say if p == line else p for p in problems]
    return problems


def contract_apply(records_in, args):
    """The problems of the records of one change. An empty list lets the delta be written.

    A problem line names the record ID as the delta holds it. The element is built and judged under its own ID."""
    problems = bare_id_problems(records_in, SC.record_shape_problems(records_in, ID_PATTERN))
    load_jsonschema()
    for r in records_in:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not isinstance(r.get("body"), dict):
            continue
        rid, body = r["id"], r["body"]
        eid = element_id(rid)
        if r.get("action", "add") == "retire" or rid.startswith("EFF."):
            continue
        if eid.startswith("IF-"):
            rec, kind = {**body, "interface_id": eid}, "interface"
            problems += [f"{rid}: {p} (IM.S1)" for p in schema_problems(rec, "interface")]
        elif eid.startswith("EXT-"):
            rec, kind = {**body, "id": eid}, "external"
        elif eid.startswith(("SF-", "CL-")):
            rec, kind = {**body, "chain_id": eid}, "chain"
            problems += [f"{rid}: {p} (IM.S1)" for p in schema_problems(rec, "chain")]
        elif eid.startswith("BA."):
            rec, kind = {**body, "id": eid}, "budget"
        else:
            continue
        problems += [f"{rid}: {p} (IM.R10)" for p in value_problems(rec, kind)]
        if kind in ("interface", "external"):
            problems += [f"{rid}: {p} (IM.R13)" for p in owner_problems(rec)]
    return problems


# ---------------------------------------------------------------- the build and export commands

def stamp_of(value):
    s = value or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not STAMP.match(s):
        raise SC.BadInput(f"--stamp must be YYYYMMDDTHHMMSSZ, got {s}")
    return s


def cmd_build(a):
    paths = SC.upstream_paths(a.upstream)
    lacking = [s for s in UPSTREAM if s not in paths]
    if lacking:
        raise SC.BadInput(f"build needs an --upstream copy of {', '.join(lacking)}")
    up = {s: SC.copy_docs(paths[s]) for s in UPSTREAM}
    spec = read_json(a.spec, "the spec")
    smap = read_json(a.subsystem_map, "the subsystem map")
    stamp = stamp_of(a.stamp)
    doc = build_doc(paths, up, spec, smap, stamp, os.path.basename(a.spec), os.path.basename(a.subsystem_map))
    out = os.path.join(a.out_dir, doc["_output_path"])
    for p in (out, os.path.join(a.out_dir, f"interface-matrix-{stamp}.xlsx"), os.path.join(a.out_dir, f"interface-matrix-{stamp}.md")):
        if os.path.exists(p):
            raise SC.BadInput(f"refusing to overwrite {p}")
    load_openpyxl()
    with tempfile.TemporaryDirectory() as staging:
        staged = os.path.join(staging, doc["_output_path"])
        SC.write_new(staged, json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        with open(staged) as f:
            written = json.load(f)  # the exports read the written file, never the build state
        staged_xlsx, staged_md = export(written, staging, stamp)
        os.makedirs(a.out_dir, exist_ok=True)
        for source, target in ((staged, out), (staged_xlsx, os.path.join(a.out_dir, os.path.basename(staged_xlsx))),
                               (staged_md, os.path.join(a.out_dir, os.path.basename(staged_md)))):
            shutil.copyfile(source, target)
    xlsx, md = os.path.join(a.out_dir, os.path.basename(staged_xlsx)), os.path.join(a.out_dir, os.path.basename(staged_md))
    c = dict(counts(written))
    print(f"BUILT {STAGE}: {c['Interfaces']} interfaces, {c['External interfaces']} external interfaces, "
          f"{c['Chains']} chains, {c['Matrix rows']} matrix rows.\n{out}\n{xlsx}\n{md}")
    return SC.PASS


def cmd_export(a):
    _, doc = one(SC.copy_docs(a.copy), SPECS_FILE)
    xlsx, md = export(doc, a.out_dir, stamp_of(a.stamp))
    print(f"EXPORTED {STAGE}:\n{xlsx}\n{md}")
    return SC.PASS


def other_commands(argv):
    ap = argparse.ArgumentParser(prog="interface_matrix.py")
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--upstream", action="append", default=[])
    b.add_argument("--spec", required=True)
    b.add_argument("--subsystem-map", required=True)
    b.add_argument("--out-dir", required=True)
    b.add_argument("--stamp")
    e = sub.add_parser("export")
    e.add_argument("--copy", required=True)
    e.add_argument("--out-dir", required=True)
    e.add_argument("--stamp")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        return cmd_build(a) if a.command == "build" else cmd_export(a)
    except SC.BadInput as err:
        print(f"BAD INPUT {STAGE} {a.command}: {err}", file=sys.stderr)
        return SC.BAD_INPUT


def main(argv):
    return SC.main(STAGE, argv, other_commands, apply=contract_apply, check=contract_check, draw=None,
                   check_flags=(("--subsystem-map", {}), ("--workbook", {}), ("--markdown", {})))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
