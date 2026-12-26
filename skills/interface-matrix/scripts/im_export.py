"""Matrix row projection, workbook export, and markdown export for prd:interface-matrix."""
from dataclasses import dataclass
import os
import re
from typing import Any

from im_upstream import (
    EXTERNAL_ROWS, INSTRUCTIONS, INTERFACE_FIELDS, INTERFACE_ROWS, SC, SUB_HEAD, SYSTEM_HEAD,
    at, empty, fmt, load_openpyxl, number,
)


def _cell_dict(v):
    if "formula" in v:
        return f"{v['formula']}. Result {fmt(v.get('result'))}"
    if "fields" in v:
        return f"{v.get('name', '')}: " + ", ".join(str(f.get("name")) for f in v.get("fields", []) if isinstance(f, dict))
    return SC.canonical(v)


def _cell_seq(v):
    if all(isinstance(x, list) and len(x) == 2 for x in v):
        return ", ".join(f"{a} to {b}" for a, b in v)
    if all(isinstance(x, dict) for x in v):
        return ", ".join(" ".join(fmt(x[k]) for k in sorted(x)) for x in v)
    return ", ".join(fmt(x) for x in v)


def cell(v):
    """The text or number one workbook cell holds for a value."""
    if empty(v):
        return None
    if isinstance(v, bool):
        return "yes" if v else "no"
    if number(v) or isinstance(v, str):
        return v
    return _cell_dict(v) if isinstance(v, dict) else _cell_seq(v)


def by(sources):
    out = {}
    for c in sources or []:
        if isinstance(c, dict):
            out.setdefault(str(c.get("stage")), []).append(str(c.get("id")))
    return "; ".join(f"{s} {', '.join(ids)}" for s, ids in out.items()) or None


def date_of(doc):
    s = str(doc.get("produced_at", ""))
    return f"{s[0:4]}-{s[4:6]}-{s[6:8]}" if re.match(r"^\d{8}", s) else s


@dataclass(frozen=True)
class _RowSpec:
    tab: Any
    rec: dict
    rid: Any
    kind: str
    label: str
    field: Any = None
    value: Any = None
    units: str = ""
    to: tuple = ()
    frm: tuple = ()
    sources: Any = None
    estimate: bool = False


class _MatrixBuilder:
    def __init__(self, doc):
        subs = [s for s in doc.get("subsystems") or [] if isinstance(s, dict)]
        self.doc = doc
        self.tabs = {s.get("id"): [] for s in subs}
        self.owner = {g: s.get("id") for s in subs for g in s.get("groups", [])}
        self.ext = next((s.get("id") for s in subs if s.get("external")), None)
        self.names = {s.get("id"): s.get("tab") for s in subs}
        self.day = date_of(doc)

    def _append(self, spec):
        due = spec.rec.get("due_dates") if isinstance(spec.rec.get("due_dates"), dict) else {}
        self.tabs.setdefault(spec.tab, []).append({
            "tab": spec.tab, "kind": spec.kind, "label": spec.label, "record": spec.rid,
            "field": spec.field, "value": spec.value, "units": spec.units if spec.value is not None and spec.units else None,
            "estimate": spec.estimate, "last_updated": self.day, "last_updated_by": by(spec.sources),
            "champion": spec.rec.get("champion"), "estimate_update_due": due.get("estimate_update"),
            "actual_due": due.get("actual"), "provided_to": list(spec.to), "received_from": list(spec.frm),
        })

    def _add_group(self, target, rec, row_meta):
        tab, rid, label, to = target
        rows, first_field = row_meta
        src, est = rec.get("sources") or {}, rec.get("estimate") or []
        self._append(_RowSpec(tab, rec, rid, "group", label, to=tuple(to), sources=src.get(first_field)))
        for field, text, units in rows:
            self._append(_RowSpec(
                tab, rec, rid, "spec", text, field=field, value=cell(at(rec, field)), units=units,
                to=tuple(to), sources=src.get(field), estimate=field in est,
            ))

    def _add_interfaces(self):
        crossing = []
        for i in self.doc.get("interfaces") or []:
            p, c = self.owner.get(i.get("producer")), self.owner.get(i.get("consumer"))
            to = [c] if c is not None and c != p else []
            label = f"{i.get('interface_id')} {i.get('payload_name')}"
            self._add_group((p, i.get("interface_id"), label, to), i, (INTERFACE_ROWS, "payload_name"))
            if to:
                crossing.append((c, p, i))
        return crossing

    def _add_externals(self):
        inbound = []
        for e in self.doc.get("external_interfaces") or []:
            g = self.owner.get(e.get("subsystem"))
            if e.get("direction") == "inbound":
                tab, to, word = self.ext, [g] if g is not None else [], "from"
                if g is not None:
                    inbound.append((g, e))
            else:
                tab, to, word = g, [self.ext] if self.ext is not None else [], "to"
            label = f"{e.get('id')} {e.get('name')}, {word} {e.get('external_actor')}"
            self._add_group((tab, e.get("id"), label, to), e, (EXTERNAL_ROWS, "name"))
        return inbound

    def build(self):
        crossing = self._add_interfaces()
        inbound = self._add_externals()
        for c, p, i in crossing:
            self._append(_RowSpec(
                c, i, i.get("interface_id"), "received", f"Received: {i.get('interface_id')} {i.get('payload_name')}",
                value=f"See the tab {self.names.get(p)}", frm=(p,), sources=(i.get("sources") or {}).get("payload_name"),
            ))
        for g, e in inbound:
            self._append(_RowSpec(
                g, e, e.get("id"), "received", f"Received: {e.get('id')} {e.get('name')}, from {e.get('external_actor')}",
                value=f"See the tab {self.names.get(self.ext)}", frm=(self.ext,), sources=(e.get("sources") or {}).get("name"),
            ))
        return self.tabs


def matrix_rows(doc):
    """{tab id: [row]}. One group row and one row per field for each interface and external interface, on the tab of
    its provider, and one Received row on the tab of its consumer. A row placed on no tab goes under None."""
    return _MatrixBuilder(doc).build()


def _write_instructions(wb, doc, day):
    ws = wb.active
    ws.title = "Instructions"
    ws["B5"] = f"Interface matrix, {doc.get('system_name', '')}"
    ws["B6"] = f"Built from {doc.get('_output_path', '')}, {day}"
    ws["B8"] = "Instructions:"
    ws["B9"] = INSTRUCTIONS


def _write_system_row(ws, row_idx, meta):
    from openpyxl.utils import get_column_letter
    b, inside, day = meta
    k = len(inside)
    for j, s in enumerate(inside, start=2):
        ws.cell(row_idx, j, (b.get("per_subsystem") or {}).get(s["id"]))
    if b.get("combine"):
        ws.cell(row_idx, k + 2, f"={b['combine']}({get_column_letter(2)}{row_idx}:{get_column_letter(k + 1)}{row_idx})")
    over = None if b.get("true_total") is None or b.get("target") is None else b["true_total"] > b["target"]
    src = by((b.get("sources") or {}).get("target") or (b.get("sources") or {}).get("constant"))
    tail = (
        (3, b.get("true_total")), (4, b.get("target")), (5, b.get("units") or None),
        (6, "X" if (b.get("estimate") or []) else None), (7, day), (8, src),
        (10, "not known" if over is None else ("over" if over else "no")), (11, row_idx - 3), (12, b.get("name")),
    )
    for offset, val in tail:
        ws.cell(row_idx, k + offset, val)


def _write_system_sheet(wb, doc, inside_day):
    inside, day = inside_day
    ws = wb.create_sheet("System")
    ws["A1"] = "Interface matrix: the budget allocation per subsystem"
    for j, h in enumerate(("System",) + tuple(s["tab"] for s in inside) + SYSTEM_HEAD, start=1):
        ws.cell(3, j, h)
    for r, b in enumerate(doc.get("budget_allocation", []), start=4):
        _write_system_row(ws, r, (b, inside, day))


def _write_sub_row(ws, row_idx, subs_row):
    from openpyxl.styles import Font
    subs, row = subs_row
    n = len(subs)
    for j, other in enumerate(subs, start=1):
        if other["id"] in row["provided_to"]:
            ws.cell(row_idx, j, "Provided To")
        elif other["id"] in row["received_from"]:
            ws.cell(row_idx, j, "Received From")
    vals = (
        row["value"], row["units"], "X" if row["estimate"] else None, row["last_updated"],
        row["last_updated_by"], row["champion"], row["estimate_update_due"], row["actual_due"], row_idx - 3,
    )
    for offset, val in enumerate(vals, start=1):
        ws.cell(row_idx, n + offset, val)
    if row["kind"] == "spec":
        ws.cell(row_idx, n + 11, row["label"])
    else:
        ws.cell(row_idx, n + 10, row["label"]).font = Font(bold=True)


def _write_sub_sheet(wb, sub, subs_and_rows):
    subs, rows = subs_and_rows
    ws = wb.create_sheet(sub["tab"])
    ws["A1"] = f"Interface matrix: {sub['tab']}"
    for j, h in enumerate(tuple(x["tab"] for x in subs) + SUB_HEAD + ("Group", "Item"), start=1):
        ws.cell(3, j, h)
    for r, row in enumerate(rows, start=4):
        _write_sub_row(ws, r, (subs, row))


def write_workbook(doc, path):
    openpyxl = load_openpyxl()
    if os.path.exists(path):
        raise SC.BadInput(f"refusing to overwrite {path}")
    tabs, subs, day = matrix_rows(doc), doc["subsystems"], date_of(doc)
    wb = openpyxl.Workbook()
    _write_instructions(wb, doc, day)
    _write_system_sheet(wb, doc, ([s for s in subs if not s.get("external")], day))
    for s in subs:
        _write_sub_sheet(wb, s, (subs, tabs.get(s["id"], [])))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)


def counts(doc):
    """The counts the markdown states and IM.R14 recomputes. Empty is allowed and counted here."""
    ifs, exts = doc.get("interfaces") or [], doc.get("external_interfaces") or []
    chains = doc.get("chain_budgets") or []
    tabs = matrix_rows(doc)
    return [
        ("Interfaces", len(ifs)), ("External interfaces", len(exts)), ("Chains", len(chains)),
        ("Chains not known", sum(1 for c in chains if c.get("sum_p95_latency_ms") is None)),
        ("Subsystem tabs", len(doc.get("subsystems") or [])), ("Matrix rows", sum(len(t) for t in tabs.values())),
        ("Interfaces with no champion", sum(1 for i in ifs if empty(i.get("champion")))),
        ("External interfaces with no champion", sum(1 for e in exts if empty(e.get("champion")))),
        ("Records with no estimated update due date", sum(1 for r in ifs + exts if empty(at(r, "due_dates.estimate_update")))),
        ("Records with no actual due date", sum(1 for r in ifs + exts if empty(at(r, "due_dates.actual")))),
    ]


def field_counts(doc):
    ifs = doc.get("interfaces") or []
    return [(f, sum(1 for i in ifs if not empty(at(i, f))), sum(1 for i in ifs if empty(at(i, f)))) for f in INTERFACE_FIELDS]


def md_cell(v):
    return fmt(v).replace("|", "/").replace("\n", " ")


def within(c):
    ok = c.get("budget_ok")
    return "not known" if ok is None else ("yes" if ok else "no")


def _md_counts_and_fields(doc):
    lines = [
        f"# Interface matrix, {doc.get('system_name', '')}", "",
        f"Built from `{doc.get('_output_path', '')}`. Every value is read from that file. A value with no source in the "
        "design is empty there, and its record marks it Estimate.", "",
        "## Counts", "", "| Count | Value |", "|---|---|",
    ]
    lines += [f"| {a} | {md_cell(b)} |" for a, b in counts(doc)]
    lines += ["", "## Values per field", "", "| Field | Interfaces with a value | Interfaces with no value |", "|---|---|---|"]
    return lines + [f"| {f} | {a} | {b} |" for f, a, b in field_counts(doc)]


def _md_interfaces_and_externals(doc):
    lines = [
        "", "## Interfaces", "",
        "| ID | From | To | Name | Kind | Sync style | p95 ms | Availability % | Retry attempts | Form pairs | Failure modes | Estimate fields |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i in doc.get("interfaces") or []:
        lines.append("| " + " | ".join(md_cell(x) for x in (
            i.get("interface_id"), i.get("producer"), i.get("consumer"), i.get("payload_name"), i.get("evidence_kind"),
            ", ".join(i.get("sync_styles") or []) or None, at(i, "sla.p95_latency_ms"), at(i, "sla.availability_pct"),
            at(i, "retry.max_attempts"), len(i.get("form_pairs") or []), len(i.get("failure_modes") or []),
            len(i.get("estimate") or []))) + " |")
    lines += ["", "## External interfaces", "",
              "| ID | Group | Direction | Actor | Name | Flow | Sync style | p95 ms | Criticality |", "|---|---|---|---|---|---|---|---|---|"]
    for e in doc.get("external_interfaces") or []:
        lines.append("| " + " | ".join(md_cell(e.get(k)) for k in (
            "id", "subsystem", "direction", "external_actor", "name", "flow", "sync_style", "p95_latency_ms", "criticality")) + " |")
    return lines


def _md_chains(doc):
    lines = ["", "## Chains", "", "| Chain | Hops | Sum of p95, ms | Target, ms | Within target | Hops with no p95 |", "|---|---|---|---|---|---|"]
    for c in doc.get("chain_budgets") or []:
        total = c.get("sum_p95_latency_ms")
        lines.append(
            f"| {md_cell(c.get('chain_id'))} {md_cell(c.get('name'))} | {len(c.get('hops') or [])} | "
            f"{'not known' if total is None else md_cell(total)} | {md_cell(c.get('user_facing_nfr_p95_ms'))} | "
            f"{within(c)} | {', '.join(c.get('hops_without_p95') or []) or 'none'} |"
        )
    return lines


def _md_budgets(doc):
    inside = [s for s in doc.get("subsystems") or [] if not s.get("external")]
    lines = [
        "", "## Budget allocation per subsystem", "",
        "| Budget | " + " | ".join(s["id"] for s in inside) + " | True total | Target | Units |",
        "|---|" + "---|" * len(inside) + "---|---|---|",
    ]
    for b in doc.get("budget_allocation") or []:
        per = b.get("per_subsystem") or {}
        lines.append(
            f"| {b.get('id')} {md_cell(b.get('name'))} | " + " | ".join(md_cell(per.get(s["id"])) for s in inside)
            + f" | {md_cell(b.get('true_total'))} | {md_cell(b.get('target'))} | {md_cell(b.get('units'))} |"
        )
    return lines


def markdown(doc):
    lines = _md_counts_and_fields(doc) + _md_interfaces_and_externals(doc) + _md_chains(doc) + _md_budgets(doc)
    return "\n".join(lines) + "\n"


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
