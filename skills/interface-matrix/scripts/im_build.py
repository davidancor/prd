"""Build the interface-specs-v1 JSON document from the five upstream copies and spec."""
from dataclasses import dataclass
import re
from typing import Any

from im_upstream import (
    BINDABLE, CHAIN_FIELDS, EXTERNAL_FIELDS, INTEGER, INTERFACE_FIELDS, INTERFACE_ROWS,
    NO_TRANSPORT, OBJECTS, OWNER_FIELDS, SC, STAGE, UPSTREAM, Upstream,
    cite, empty, tab_name,
)

_INTERFACE_ORDER = (
    "producer", "consumer", "payload_name", "protocol", "sync_style", "sla", "retry", "timeout_ms",
    "circuit_breaker", "auth", "error_handling", "evidence_kind", "sync_styles", "payload",
    "form_pairs", "failure_modes", "criticality", "champion", "due_dates",
)


@dataclass(frozen=True)
class BuildMeta:
    paths: Any
    up: Any
    stamp: str
    spec_name: str
    map_name: str


def _check_spec_values(spec, u):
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


def _check_subsystem_groups(subs, groups, ext):
    seen, owner = set(), {}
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


def _check_tab_names(subs, ext_spec):
    ext = ext_spec.get("id", "EXT")
    tabs = set()
    for s in subs + [{"id": ext, "name": ext_spec.get("name", "External actors")}]:
        tab = tab_name(s)
        if tab in tabs or tab in ("Instructions", "System") or re.search(r"[\[\]:*?/\\]", tab):
            raise SC.BadInput(f"the tab name {tab} is taken or holds a character a sheet name cannot hold")
        tabs.add(tab)


def check_spec(spec, smap, u):
    if not isinstance(spec, dict) or not isinstance(spec.get("sync_style_of_flow_class"), dict):
        raise SC.BadInput("the spec needs a sync_style_of_flow_class map")
    _check_spec_values(spec, u)
    groups = [s["id"] for s in u.n2.get("subsystems", [])]
    subs = smap.get("subsystems") if isinstance(smap, dict) else None
    if not isinstance(subs, list) or not subs:
        raise SC.BadInput("the subsystem map needs a list of subsystems")
    ext_spec = spec.get("external_tab") or {}
    _check_subsystem_groups(subs, groups, ext_spec.get("id", "EXT"))
    _check_tab_names(subs, ext_spec)


class Fields:
    """The values, cites and Estimate marks of one record, set field by field."""

    def __init__(self, fields):
        self.fields, self.values, self.sources, self.marks = fields, {}, {}, set()

    def put(self, field, value, sources):
        self.values[field] = value
        if not empty(value):
            self.sources[field] = sources

    def mark_estimate(self, field):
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


def _populate_interface_core(rec, i, u_spec):
    u, spec = u_spec
    iid, n2 = i["id"], cite("n2", [i["id"]])
    fids = [str(f) for f in i.get("source_flow_ids") or []]
    styles, with_class = styles_of(u, spec, fids)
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
    return fids, styles


def _populate_interface_sla_and_bindings(rec, fids_styles, ctx):
    fids, styles = fids_styles
    u, spec, target = ctx
    timed = {f: u.p95(f) for f in fids if u.p95(f) is not None}
    p95 = max(timed.values()) if timed else None
    guess = any(u.estimated(f) for f in timed)
    rec.put("sla.p95_latency_ms", p95, cite("data-flows", timed))
    deriv = {"formula": "p95_latency_ms is the largest p95_chain_ms of the data flows of the interface",
             "inputs": timed, "kb_source": "inline", "result": p95} if timed else None
    rec.put("sla.math_derivation", deriv, cite("data-flows", timed))
    if guess:
        rec.mark_estimate("sla.p95_latency_ms")
        rec.mark_estimate("sla.math_derivation")
    for f in BINDABLE + ("retry.strategy", "retry.retry_on") + tuple(f for f, _, _ in INTERFACE_ROWS if f.startswith("error_handling.")):
        rec.put(f, [] if f == "retry.retry_on" else None, [])
    rec.put("sla.throughput_ceiling_rps", None, [])
    _apply_bindings(rec, styles, ctx)


def _apply_bindings(rec, styles, ctx):
    u, spec, target = ctx
    sla_constants = [spec["latency_target"]["constant"]] if target is not None else []
    for b in spec.get("values", []):
        a = b.get("applies_to", "all")
        if a != "all" and not set(styles) & set(a["sync_style_in"]):
            continue
        v = u.constant(b, b["field"])
        if v is not None and b["field"] in INTEGER and float(v).is_integer():
            v = int(v)
        rec.put(b["field"], v, cite("requirements", [b["constant"]]))
        if b.get("estimate"):
            rec.mark_estimate(b["field"])
        if v is not None and b["field"].startswith("sla.") and b["constant"] not in sla_constants:
            sla_constants.append(b["constant"])
    nfrs = [n for c in sla_constants for n in u.nfrs(c)]
    rec.put("sla.derivation_sources", [{"kind": "nfr", "nfr_id": n} for n in dict.fromkeys(nfrs)],
            cite("requirements", [c for c in sla_constants if u.nfrs(c)]))


def interface_spec(i, u, spec_target):
    spec, target = spec_target
    iid, n2 = i["id"], cite("n2", [i["id"]])
    rec = Fields(INTERFACE_FIELDS)
    fids, styles = _populate_interface_core(rec, i, (u, spec))
    _populate_interface_sla_and_bindings(rec, (fids, styles), (u, spec, target))
    rec.put("failure_modes", u.controls.get(iid, []), cite("form-function", u.controls.get(iid, [])))
    rec.put("criticality", i.get("criticality"), n2)
    if (i.get("criticality_basis") or {}).get("status") == "unassessed_placeholder":
        rec.mark_estimate("criticality")
    for f in OWNER_FIELDS:
        rec.put(f, None, [])
    body = rec.nested()
    head = {"interface_id": iid, "n2_row_ref": f"{u.n2_name}#{iid}"}
    return {**head, **{k: body[k] for k in _INTERFACE_ORDER}, **rec.tail()}


def external_spec(e, u, spec):
    eid, n2 = e["id"], cite("n2", [e["id"]])
    fid = e.get("source_flow_id")
    styles, with_class = styles_of(u, spec, [fid] if fid else [])
    p95 = u.p95(fid) if fid else None
    rec = Fields(EXTERNAL_FIELDS)
    for f in ("subsystem", "direction", "external_actor", "name", "criticality"):
        rec.put(f, e.get(f), n2)
    rec.put("flow", fid, n2)
    rec.put("payload_shape", e.get("payload_shape") or None, n2)
    rec.put("sync_style", styles[0] if len(styles) == 1 else None, cite("data-flows", with_class))
    proto = e.get("protocol")
    rec.put("protocol", None if proto in NO_TRANSPORT else proto, n2)
    rec.put("p95_latency_ms", p95, cite("data-flows", [fid] if p95 is not None else []))
    if bool(fid) and u.estimated(fid):
        rec.mark_estimate("p95_latency_ms")
    rec.put("form_pairs", u.ext_pairs.get(eid, []), cite("form-function", [eid]))
    rec.put("failure_modes", u.controls.get(eid, []), cite("form-function", u.controls.get(eid, [])))
    for f in OWNER_FIELDS:
        rec.put(f, None, [])
    return {"id": eid, **rec.nested(), **rec.tail()}


def chain_sum(hops, p95):
    """(sum, hops with no p95). The sum is None when one hop has no p95. Each hop counts each time it occurs."""
    missing = [h for h in dict.fromkeys(hops) if p95.get(h) is None]
    return (None if missing or not hops else sum(p95[h] for h in hops)), missing


def chain_spec(c, latency, target_info):
    p95, guessed = latency
    target, target_cite = target_info
    total, missing = chain_sum(c.get("hops", []), p95)
    rec = Fields(CHAIN_FIELDS)
    n2 = cite("n2", [c["id"]])
    guess = any(h in guessed for h in c.get("hops", []))
    rec.put("hops", list(c.get("hops", [])), n2)
    rec.put("sum_p95_latency_ms", total, n2)
    rec.put("user_facing_nfr_p95_ms", target, target_cite)
    rec.put("budget_ok", None if total is None or target is None else total <= target, n2 + target_cite)
    if guess:
        rec.mark_estimate("sum_p95_latency_ms")
        rec.mark_estimate("budget_ok")
    return {"chain_id": c["id"], "name": c.get("name", ""), **rec.nested(), "hops_without_p95": missing, **rec.tail()}


def budget_spec(b, u, subs_and_ifs):
    subs, interfaces = subs_and_ifs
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
    return {
        "id": b["id"], "name": b.get("name", ""), "units": b.get("units", ""), "combine": "MAX" if alloc else None,
        "constant": b["constant"], "target": rec.values["target"], "per_subsystem": per, "true_total": total, **rec.tail(),
    }


def _build_subsystems(spec, smap):
    ext_tab = spec.get("external_tab") or {}
    subs = [{"id": s["id"], "name": s["name"], "groups": list(s["groups"]), "tab": tab_name(s)} for s in smap["subsystems"]]
    ext = {"id": ext_tab.get("id", "EXT"), "name": ext_tab.get("name", "External actors"), "groups": [], "external": True}
    ext["tab"] = tab_name(ext)
    return subs, ext


def _doc_header(u, spec, smap_meta):
    smap, meta = smap_meta
    return {
        "_schema": "module-7b.interface-specs.v1",
        "_output_path": f"interface-specs-v1-{meta.stamp}.json",
        "_note": "Built by the prd interface-matrix stage. A field with no source in the five upstream stages is empty, "
                 "and the estimate list of its record names it. Every other output is built from this file.",
        "_upstream_refs": {"n2_matrix": u.n2_name, "nfrs": u.req_name, "fmea_early": "", "decision_network": u.dn_name},
        "produced_at": meta.stamp,
        "produced_by": "prd interface-matrix build",
        "system_name": spec.get("system_name") or u.n2.get("project_name", ""),
        "upstream": [{"stage": s, "files": sorted(meta.up[s]), "copy_sha256": SC.copy_sha256(meta.paths[s])} for s in UPSTREAM],
        "inputs": {"spec": {"file": meta.spec_name, "sha256": SC.sha256_canonical(spec)},
                   "subsystem_map": {"file": meta.map_name, "sha256": SC.sha256_canonical(smap)}},
    }


def build_doc(spec, smap, meta):
    u = Upstream(meta.up)
    check_spec(spec, smap, u)
    target = u.constant(spec["latency_target"], "spec latency_target") if spec.get("latency_target") else None
    target_cite = cite("requirements", [spec["latency_target"]["constant"]]) if spec.get("latency_target") else []
    subs, ext = _build_subsystems(spec, smap)
    interfaces = [interface_spec(i, u, (spec, target)) for i in u.n2.get("interfaces", [])]
    p95 = {i["interface_id"]: (i["sla"] or {}).get("p95_latency_ms") for i in interfaces}
    guessed = {i["interface_id"] for i in interfaces if "sla.p95_latency_ms" in i["estimate"]}
    chains = [chain_spec(c, (p95, guessed), (target, target_cite))
              for c in u.n2.get("system_flows", []) + u.n2.get("control_loops", [])]
    return {
        **_doc_header(u, spec, (smap, meta)),
        "subsystems": subs + [ext],
        "interfaces": interfaces,
        "external_interfaces": [external_spec(e, u, spec) for e in u.n2.get("external_interfaces", [])],
        "chain_budgets": chains,
        "budget_allocation": [budget_spec(b, u, (subs, interfaces)) for b in spec.get("system_budgets", [])],
    }
