"""Check rules IM.S1 and IM.R1..IM.R16 for prd:interface-matrix."""
from dataclasses import dataclass
import functools
import json
import re
from typing import Any

from im_build import chain_sum
from im_export import counts, field_counts, matrix_rows, md_cell, md_tables, within
from im_upstream import (
    CHAIN_FIELDS, EXTERNAL_FIELDS, INTERFACE_FIELDS, SC, SCHEMA_COMMIT, SCHEMA_PATH, SCHEMA_REL,
    STAGE, SUB_HEAD, SYSTEM_HEAD, UPSTREAM, WIDER,
    at, empty, id_index, load_jsonschema, load_openpyxl, number, one,
)


@dataclass(frozen=True)
class RuleContext:
    up: Any
    workbook: Any = None
    markdown: Any = None
    subsystem_map: Any = None


def _guard(report, rule_and_scope, fn):
    rule_id, per_record = rule_and_scope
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


def guard_stage(report, rule_id, fn):
    """Run one stage rule. An unexpected error fails the rule instead of crashing check."""
    _guard(report, (rule_id, False), fn)


def guard_record(report, rule_id, fn):
    """Run one per-record rule. An unexpected error fails the baseline instead of crashing check."""
    _guard(report, (rule_id, True), fn)


def missing(up, stages):
    return [s for s in stages if s not in up]


def not_run_stage(report, rule_id, stages):
    report.not_run(rule_id, rule_id, "stage", f"not evaluated: no --upstream copy of {', '.join(stages)}")


def not_run_record(report, rule_id, stages):
    report.not_run(rule_id, rule_id, "record", f"not evaluated: no --upstream copy of {', '.join(stages)}")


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
    """True when a schema error sits on an empty value that the record marks Estimate."""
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


def _where(r):
    return f"{r['tab']} {r['record']} {r['label']}"


def _check_r1_rows(report, rows, known):
    bad = []
    for r in rows:
        if r["tab"] is None:
            bad.append(f"{r['record']} {r['label']}: on no tab")
        if not r["label"] or r["kind"] not in ("group", "spec", "received"):
            bad.append(f"{_where(r)}: no label or kind")
        bad += [f"{_where(r)}: names the tab {x}, which does not exist"
                for x in r["provided_to"] + r["received_from"] if x not in known]
        if r["value"] is not None and not (number(r["value"]) or isinstance(r["value"], str)):
            bad.append(f"{_where(r)}: the value is not text or a number")
        if r["units"] and r["value"] is None:
            bad.append(f"{_where(r)}: units with no value")
    report.rule("IM.R1", "IM.R1", "stage", bad)


def _check_r2_r4_coverage(report, doc, tabs_up):
    tabs, up = tabs_up
    _, n2 = one(up["n2"], "n2-chart-*.json")
    owner = tab_of(doc)
    ext = next((s.get("id") for s in doc.get("subsystems") or [] if s.get("external")), None)

    def count(tab, rid, kind):
        return 0 if tab is None else sum(1 for r in tabs.get(tab, []) if r["record"] == rid and r["kind"] == kind)

    r2 = [i["id"] for i in n2.get("interfaces", []) if count(owner.get(i["from"]), i["id"], "group") != 1]
    r3 = [i["id"] for i in n2.get("interfaces", [])
          if (None in (owner.get(i["from"]), owner.get(i["to"])) or owner.get(i["from"]) != owner.get(i["to"]))
          and count(owner.get(i["to"]), i["id"], "received") != 1]
    r4 = [e["id"] for e in n2.get("external_interfaces", [])
          if count(ext if e.get("direction") == "inbound" else owner.get(e.get("subsystem")), e["id"], "group") != 1]
    report.rule("IM.R2", "IM.R2", "stage", r2)
    report.rule("IM.R3", "IM.R3", "stage", r3)
    report.rule("IM.R4", "IM.R4", "stage", r4)


def row_rules(report, doc, tabs_up):
    """IM.R1 to IM.R7, the seven checks of the hand build, on the rows built from the file."""
    tabs, up = tabs_up
    known = {t for t in tabs if t is not None}
    rows = [r for t in tabs.values() for r in t]
    guard_stage(report, "IM.R1", lambda: _check_r1_rows(report, rows, known))
    if missing(up, ["n2"]):
        for rid in ("IM.R2", "IM.R3", "IM.R4"):
            not_run_stage(report, rid, ["n2"])
    else:
        guard_stage(report, "IM.R2", lambda: _check_r2_r4_coverage(report, doc, (tabs, up)))
        for rid in ("IM.R3", "IM.R4"):
            if rid not in {r["rule_id"] for r in report.rules}:
                report.rule(rid, rid, "stage", ["not evaluated: IM.R2 could not read the file"])
    guard_stage(report, "IM.R5", lambda: report.rule("IM.R5", "IM.R5", "stage", [
        f"{_where(r)}: provides to its own tab" for r in rows if r["tab"] in r["provided_to"] + r["received_from"]]))
    guard_stage(report, "IM.R6", lambda: report.rule("IM.R6", "IM.R6", "stage", [
        _where(r) for r in rows if r["value"] is not None and not r["last_updated_by"]]))
    guard_stage(report, "IM.R7", lambda: report.rule("IM.R7", "IM.R7", "stage", [
        _where(r) for r in rows if r["kind"] == "spec" and r["value"] is None and not r["estimate"]]))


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


def _need(out, value, pool_what):
    pool, what = pool_what
    if str(value) not in pool:
        out.append(f"{what} {value} is in no upstream copy")


def _cite_common(rec, ids):
    out = []
    ff, req = ids["form-function"], ids["requirements"]
    for field, lst in (rec.get("sources") or {}).items():
        for c in lst if isinstance(lst, list) else [lst]:
            if not isinstance(c, dict) or c.get("stage") not in ids:
                out.append(f"{field}: the cite {c} names no upstream stage")
            else:
                _need(out, c.get("id"), (ids[c["stage"]], f"{field}: {c['stage']}"))
    for p in rec.get("form_pairs") or []:
        for f in p if isinstance(p, list) else [p]:
            if f is not None:
                _need(out, f, (ff, "form"))
    for f in rec.get("failure_modes") or []:
        _need(out, f, (ff | req, "failure mode"))
    return out


def _cite_interface(rec, ids, n2_files):
    out = []
    n2, df, ff, req = ids["n2"], ids["data-flows"], ids["form-function"], ids["requirements"]
    for f in ("interface_id", "producer", "consumer"):
        _need(out, rec.get(f), (n2, f))
    name, _, rid = str(rec.get("n2_row_ref", "")).partition("#")
    if name not in n2_files or rid not in n2:
        out.append(f"n2_row_ref {rec.get('n2_row_ref', '')} names no file and row of the n2 copy")
    for f in at(rec, "payload.flows") or []:
        _need(out, f, (df, "flow"))
    for d in at(rec, "sla.derivation_sources") or []:
        if not isinstance(d, dict):
            out.append(f"derivation source {d} is not an object")
        elif d.get("kind") == "nfr":
            _need(out, d.get("nfr_id"), (req, "NFR"))
        elif d.get("kind") == "fmea":
            _need(out, d.get("fmea_row_id"), (ff | req, "FMEA row"))
        else:
            out.append(f"derivation source of kind {d.get('kind')} names nothing an upstream copy holds")
    return out


def cite_problems(rec, kind, ids_and_n2):
    """IM.R9 for one record: every cite that no upstream copy holds."""
    ids, n2_files = ids_and_n2
    out = _cite_common(rec, ids)
    if kind == "interface":
        return out + _cite_interface(rec, ids, n2_files)
    if kind == "external":
        _need(out, rec.get("id"), (ids["n2"], "id"))
        _need(out, rec.get("subsystem"), (ids["n2"], "subsystem"))
        if rec.get("flow") is not None:
            _need(out, rec.get("flow"), (ids["data-flows"], "flow"))
    elif kind == "chain":
        _need(out, rec.get("chain_id"), (ids["n2"], "chain"))
        for h in rec.get("hops") or []:
            _need(out, h, (ids["n2"], "hop"))
    return out


def rule_r9(report, doc, up):
    ids = {s: id_index(up[s]) for s in UPSTREAM}
    ids[STAGE] = {str(r) for r, _, _ in records(doc)}
    bad = [rid for rid, kind, rec in records(doc) if cite_problems(rec, kind, (ids, set(up["n2"])))]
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


def _check_wb_sub_tabs(wb, doc, tabs):
    subs = doc.get("subsystems") or []
    n = len(subs)
    bad, groups = [], {"interface": 0, "external": 0}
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
            first = str(ws.cell(r, n + 10).value or "").split(" ")[0]
            groups["interface"] += int(first in ifs)
            groups["external"] += int(first in exts)
    return bad, groups, len(ifs), len(exts)


def _check_wb_system(wb, doc, subs):
    if "System" not in wb.sheetnames:
        return []
    inside = [s for s in subs if not s.get("external")]
    ws, k, bad = wb["System"], len(inside), []
    head = [ws.cell(3, c).value for c in range(1, ws.max_column + 1)]
    if head != ["System"] + [s["tab"] for s in inside] + list(SYSTEM_HEAD):
        bad.append("System: the header row is not in the column order")
    have = sum(1 for r in range(4, ws.max_row + 1) if ws.cell(r, k + 12).value)
    if have != len(doc.get("budget_allocation") or []):
        bad.append(f"System: the workbook holds {have} budget rows, the JSON {len(doc.get('budget_allocation') or [])}")
    return bad


def rule_r12(report, doc, path):
    openpyxl = load_openpyxl()
    try:
        wb = openpyxl.load_workbook(path)
    except Exception as e:  # noqa: BLE001
        report.rule("IM.R12", "IM.R12", "stage", [f"the workbook cannot be opened: {type(e).__name__}: {e}"[:300]])
        return
    subs = doc.get("subsystems") or []
    want = ["Instructions", "System"] + [s["tab"] for s in subs]
    bad = [] if wb.sheetnames == want else [f"the tabs are {wb.sheetnames}, the JSON gives {want}"]
    sub_bad, groups, n_ifs, n_exts = _check_wb_sub_tabs(wb, doc, matrix_rows(doc))
    bad += sub_bad
    if groups["interface"] != n_ifs:
        bad.append(f"the workbook holds {groups['interface']} interface groups, the JSON {n_ifs}")
    if groups["external"] != n_exts:
        bad.append(f"the workbook holds {groups['external']} external interface groups, the JSON {n_exts}")
    report.rule("IM.R12", "IM.R12", "stage", bad + _check_wb_system(wb, doc, subs))


def _check_md_counts(doc, t):
    bad = [f"no section {h}" for h in ("Counts", "Values per field", "Interfaces", "External interfaces", "Chains") if h not in t]
    have = {r[0]: r[1] for r in t.get("Counts", []) if len(r) > 1}
    for label, value in counts(doc):
        if have.get(label) != md_cell(value):
            bad.append(f"Counts {label}: the markdown says {have.get(label)}, the JSON gives {md_cell(value)}")
    have_f = {r[0]: r[1:3] for r in t.get("Values per field", []) if len(r) > 2}
    for f, a, b in field_counts(doc):
        if have_f.get(f) != [str(a), str(b)]:
            bad.append(f"Values per field {f}: the markdown says {have_f.get(f)}, the JSON gives {[a, b]}")
    return bad


def _check_md_records(doc, t):
    bad = []
    for head, lst, key in (("Interfaces", doc.get("interfaces") or [], "interface_id"),
                           ("External interfaces", doc.get("external_interfaces") or [], "id")):
        got, want = [r[0] for r in t.get(head, [])], [md_cell(x.get(key)) for x in lst]
        if got != want:
            bad.append(f"{head}: the markdown lists {len(got)} IDs, the JSON {len(want)}, or in another order")
    rows = {r[0].split(" ")[0]: r for r in t.get("Chains", [])}
    for c in doc.get("chain_budgets") or []:
        r, total = rows.get(c.get("chain_id")), c.get("sum_p95_latency_ms")
        want_total = "not known" if total is None else md_cell(total)
        if r is None or len(r) < 5:
            bad.append(f"{c.get('chain_id')} has no line in Chains")
        elif r[2] != want_total or r[4] != within(c):
            bad.append(f"{c.get('chain_id')}: the markdown says {r[2]}, {r[4]}, the JSON gives {want_total}, {within(c)}")
    return bad


def rule_r14(report, doc, path):
    try:
        with open(path) as f:
            t = md_tables(f.read())
    except OSError as e:
        report.rule("IM.R14", "IM.R14", "stage", [f"the markdown cannot be read: {e}"])
        return
    report.rule("IM.R14", "IM.R14", "stage", _check_md_counts(doc, t) + _check_md_records(doc, t))


def rule_r15(report, doc, smap_up):
    smap, up = smap_up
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
    for lst, key, n2_lst, what in (
        (doc.get("interfaces") or [], "interface_id", n2.get("interfaces", []), "spec"),
        (doc.get("external_interfaces") or [], "id", n2.get("external_interfaces", []), "record"),
        (doc.get("chain_budgets") or [], "chain_id", n2.get("system_flows", []) + n2.get("control_loops", []), "chain budget"),
    ):
        have, want = [r.get(key) for r in lst], [x["id"] for x in n2_lst]
        bad += [f"{x} has no {what}" for x in want if have.count(x) != 1]
        bad += [f"{x} is not in the N2 chart" for x in have if x not in want]
    n2_if = {i["id"]: i for i in n2.get("interfaces", [])}
    for i in doc.get("interfaces") or []:
        m = n2_if.get(i.get("interface_id"))
        if m and (i.get("producer"), i.get("consumer")) != (m.get("from"), m.get("to")):
            bad.append(f"{i.get('interface_id')} runs {i.get('producer')} to {i.get('consumer')}, the N2 chart says {m.get('from')} to {m.get('to')}")
    report.rule("IM.R16", "IM.R16", "stage", bad)


def _run_s1_and_rows(report, doc, up):
    guard_record(report, "IM.S1", lambda: rule_s1(report, doc))
    if "IM.S1.root" not in {r["rule_id"] for r in report.rules}:
        report.rule("IM.S1.root", "IM.S1.root", "stage", ["not evaluated: IM.S1 could not read the file"])
    try:
        tabs = matrix_rows(doc)
    except Exception as e:  # noqa: BLE001
        report.rule("IM.R1", "IM.R1", "stage", [f"the rows cannot be built: {type(e).__name__}: {e}"[:300]])
        for rid in ("IM.R2", "IM.R3", "IM.R4", "IM.R5", "IM.R6", "IM.R7"):
            report.rule(rid, rid, "stage", ["not evaluated: the rows cannot be built"])
        return
    row_rules(report, doc, (tabs, up))


def _run_r8_to_r11(report, doc, up):
    if missing(up, ["form-function"]):
        not_run_stage(report, "IM.R8", ["form-function"])
    else:
        guard_stage(report, "IM.R8", lambda: rule_r8(report, doc, up))
    if missing(up, UPSTREAM):
        not_run_record(report, "IM.R9", missing(up, UPSTREAM))
    else:
        guard_record(report, "IM.R9", lambda: rule_r9(report, doc, up))
    guard_record(report, "IM.R10", lambda: report.per_record("IM.R10", "IM.R10", [
        rid for rid, kind, rec in records(doc) if value_problems(rec, kind)]))

    def r11():
        p95 = {i.get("interface_id"): at(i, "sla.p95_latency_ms") for i in doc.get("interfaces") or []}
        report.per_record("IM.R11", "IM.R11", [c.get("chain_id") for c in doc.get("chain_budgets") or [] if chain_problems(c, p95)])

    guard_record(report, "IM.R11", r11)


def _run_r12_to_r16(report, doc, ctx):
    if ctx.workbook is None:
        report.not_run("IM.R12", "IM.R12", "stage", "not evaluated: no --workbook")
    else:
        guard_stage(report, "IM.R12", lambda: rule_r12(report, doc, ctx.workbook))
    guard_record(report, "IM.R13", lambda: report.per_record("IM.R13", "IM.R13", [
        rid for rid, kind, rec in records(doc) if kind in ("interface", "external") and owner_problems(rec)]))
    if ctx.markdown is None:
        report.not_run("IM.R14", "IM.R14", "stage", "not evaluated: no --markdown")
    else:
        guard_stage(report, "IM.R14", lambda: rule_r14(report, doc, ctx.markdown))
    if ctx.subsystem_map is None:
        report.not_run("IM.R15", "IM.R15", "stage", "not evaluated: no --subsystem-map")
    else:
        guard_stage(report, "IM.R15", lambda: rule_r15(report, doc, (ctx.subsystem_map, ctx.up)))
    if missing(ctx.up, ["n2"]):
        not_run_stage(report, "IM.R16", ["n2"])
    else:
        guard_stage(report, "IM.R16", lambda: rule_r16(report, doc, ctx.up))


def run_rules(report, doc, ctx):
    """Every rule of the stage, in rule order."""
    opts = ctx if isinstance(ctx, RuleContext) else RuleContext(up=ctx)
    report.source(SCHEMA_REL, SCHEMA_COMMIT, SC.sha256_bytes(SCHEMA_PATH))
    load_jsonschema()
    _run_s1_and_rows(report, doc, opts.up)
    _run_r8_to_r11(report, doc, opts.up)
    _run_r12_to_r16(report, doc, opts)
