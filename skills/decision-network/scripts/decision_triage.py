#!/usr/bin/env python3
"""Decision triage stage script. Python 3 standard library only.

  decision_triage.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  decision_triage.py check --copy <merged copy> --report <report.json> --upstream decision-network=<copy>

The triage rows order the decisions of the decision network by impact and sensitivity. The rules are the G-1 rows of the decision-triage
section that name a field, reported under their row IDs, plus TRI.A1: every decision of the decision network has a triage row.
No c1v schema file defines a triage artifact. The rows map the decision-organization rules of the c1v tradespace schema by analogy.
The calling form and the exit codes are in ../../change/references/stage-contract.md.
"""
from dataclasses import dataclass
import math
import pathlib
import re
import sys
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
import stage_contract as SC  # noqa: E402
from rule_engine import NotRun, RuleSpec, run_rules  # noqa: E402

STAGE, PREFIX = "decision-triage", "TRI"
COPY_FILE, UP_FILE = "decision-triage-*.json", "decision-network-[0-9]*.json"
RECORD_ID = re.compile(r"^(DEC-\d+|TRI\.DEC-\d+|TRI\.[A-Z]+\.\d+)$")
QUADRANTS = (
    "q1_high_impact_high_sensitivity",
    "q2_high_impact_low_sensitivity",
    "q3_low_impact_high_sensitivity",
    "q4_low_impact_low_sensitivity",
)


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def is_int(v):
    """A JSON integer. 1.0 counts, as it does for Zod .int() and for the contract hash."""
    return (isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, float) and math.isfinite(v) and v.is_integer())


def unit(v):
    return is_num(v) and 0 <= v <= 1


def rows_of(docs):
    doc = SC.one_doc(docs, COPY_FILE)
    if not isinstance(doc, dict):
        raise SC.BadInput("the decision triage file is not a JSON object")
    rows = doc.get("rows")
    if not isinstance(rows, list) or not rows:
        raise NotRun("/rows is missing or empty")
    return [r if isinstance(r, dict) else {} for r in rows]


def rid_of(r, i):
    return r["id"] if isinstance(r.get("id"), str) and r["id"] else f"/rows/{i}"


ELEMENT_TESTS = types.MappingProxyType({
    "TRI.R01": lambda r: isinstance(r.get("decision_id"), str) and r["decision_id"] != "",
    "TRI.R02": lambda r: unit(r.get("impact_score")),
    "TRI.R03": lambda r: unit(r.get("sensitivity_score")),
    "TRI.R04": lambda r: r.get("quadrant") in QUADRANTS,
})
RANK = types.MappingProxyType({q: i for i, q in enumerate(QUADRANTS)})


def check_elements(docs):
    rows = rows_of(docs)
    return {rid: [rid_of(r, i) for i, r in enumerate(rows) if not test(r)] for rid, test in ELEMENT_TESTS.items()}, rows


def duplicate_decisions(rows):
    """TRI.R01, one entry per decision: a decision_id that an earlier row already holds fails the later row."""
    seen, out = set(), []
    for i, r in enumerate(rows):
        d = r.get("decision_id")
        if not isinstance(d, str):
            continue
        if d in seen:
            out.append(rid_of(r, i))
        seen.add(d)
    return out


def quadrants_known(rows):
    if any(r.get("quadrant") not in QUADRANTS for r in rows):
        raise NotRun("a row has no valid quadrant, TRI.R04 fails")


def r05(rows):
    """The last q1 row must not come after the first q4 row."""
    quadrants_known(rows)
    qs = [r["quadrant"] for r in rows]
    last_q1 = max((i for i, q in enumerate(qs) if q == QUADRANTS[0]), default=-1)
    first_q4 = next((i for i, q in enumerate(qs) if q == QUADRANTS[3]), -1)
    if last_q1 >= 0 and first_q4 >= 0 and last_q1 > first_q4:
        return [rid_of(rows[last_q1], last_q1), rid_of(rows[first_q4], first_q4)]
    return []


def r06(rows):
    """Each row has an integer decide_order, and every row of an earlier quadrant has a smaller decide_order than later ones."""
    out = []
    for i, r in enumerate(rows):
        if not is_int(r.get("decide_order")) or r.get("quadrant") not in QUADRANTS:
            out.append(rid_of(r, i))
            continue
        if any(
            is_int(s.get("decide_order")) and s.get("quadrant") in QUADRANTS
            and RANK[s["quadrant"]] > RANK[r["quadrant"]]
            and s["decide_order"] <= r["decide_order"]
            for s in rows
        ):
            out.append(rid_of(r, i))
    return out


def a1(args):
    if "decision-network" not in args.upstream:
        raise SC.BadInput("check needs --upstream decision-network=<copy>")
    up = SC.one_doc(SC.copy_docs(args.upstream["decision-network"]), UP_FILE)
    if not isinstance(up, dict) or not isinstance(up.get("decisions"), list):
        raise SC.BadInput("the decision network copy has no decisions list")
    ids = [d["id"] for d in up["decisions"] if isinstance(d, dict) and isinstance(d.get("id"), str)]
    try:
        rows = rows_of(args.docs)
    except NotRun:
        rows = []
    have = {r["decision_id"] for r in rows if isinstance(r.get("decision_id"), str)}
    return [d for d in ids if d not in have]


@dataclass(frozen=True)
class _TriageCtx:
    args: object
    rows: list | None
    found: dict | None
    blocked: str | None


def _elem_rule(rid):
    def check(ctx):
        if ctx.blocked:
            raise NotRun(ctx.blocked)
        return ctx.found[rid]
    return check


def _rows_rule(fn):
    def check(ctx):
        if ctx.blocked:
            raise NotRun(ctx.blocked)
        return fn(ctx.rows)
    return check


TRIAGE_SPECS = (
    RuleSpec("TRI.R01", "record", "TRI.R01", _elem_rule("TRI.R01")),
    RuleSpec("TRI.R02", "record", "TRI.R02", _elem_rule("TRI.R02")),
    RuleSpec("TRI.R03", "record", "TRI.R03", _elem_rule("TRI.R03")),
    RuleSpec("TRI.R04", "record", "TRI.R04", _elem_rule("TRI.R04")),
    RuleSpec("TRI.R05", "stage", "TRI.R05", _rows_rule(r05)),
    RuleSpec("TRI.R06", "record", "TRI.R06", _rows_rule(r06)),
    RuleSpec("TRI.A1", "stage", "TRI.A1", lambda ctx: a1(ctx.args)),
)


def contract_check(args, report):
    try:
        found, rows = check_elements(args.docs)
        found["TRI.R01"] = sorted(set(found["TRI.R01"]) | set(duplicate_decisions(rows)), key=str)
        ctx = _TriageCtx(args, rows, found, None)
    except NotRun as exc:
        ctx = _TriageCtx(args, None, None, str(exc))
    run_rules(report, TRIAGE_SPECS, ctx)


def apply(records, _args):
    """A row record gets the element tests. Stage effects get the shape check only. Cross-row rules run in check."""
    out = SC.record_shape_problems(records, None)
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or r.get("kind") == "stage_effect" or r.get("action", "add") == "retire":
            continue
        if not RECORD_ID.match(r["id"]):
            out.append(f"{r['id']}: the ID does not match {RECORD_ID.pattern}")
        elif r["id"].startswith("DEC-") and r.get("action", "add") == "add":
            out.append(f"{r['id']}: the requirements stage owns DEC-<n>, and one ID has one home stage in a change. Write the row as TRI.{r['id']}.")
        elif isinstance(r.get("body"), dict):
            row = {**r["body"], "id": r["id"].replace("TRI.", "", 1)}
            out += [f"{r['id']}: {rid} fails ({rid})" for rid, test in ELEMENT_TESTS.items() if not test(row)]
            if not is_int(row.get("decide_order")):
                out.append(f"{r['id']}: TRI.R06 fails (TRI.R06)")
    return out


def _no_older_command(_argv=None):
    print("decision_triage.py has only the stage contract commands: apply and check", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    other_commands=_no_older_command,
)


def main(argv=None):
    return SC.run(SPEC, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
