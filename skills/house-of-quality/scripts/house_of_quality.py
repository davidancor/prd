#!/usr/bin/env python3
"""House of Quality stage script in the stage contract form. Python 3 standard library only.

  house_of_quality.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  house_of_quality.py check --copy <merged copy> --report <report.json> [--upstream decision-network=<copy>]
  house_of_quality.py draw  --copy <merged copy> --out house-of-quality-<YYYYMMDDTHHMMSSZ>.openflow.json
"""

from dataclasses import dataclass
import json
import pathlib
import re
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
from hoq_elements import ELEMENT, RECORD, run_element_rule, t_cell_value  # noqa: E402
from hoq_model import (  # noqa: E402
    C1V_COMMIT, COPY_FILE, ENGINE_SOURCE, NO_RULE, PAIR_KEY, PREFIX, RULE_CLASS,
    SKIP, STAGE, UP_FILE, UP_STAGE, Model, ModelContext, NotRun, clean, ec_num,
    is_int, is_num, is_str, nonzero, rx,
)
from hoq_stage_rules import (  # noqa: E402
    AGGREGATE, SCHEMA_RULES, STAGE_RULES, cells_outside_ec_order,
)

ENGINE_FILE = HERE.parent / "references" / "m6-qfd.json"

__all__ = (
    "AGGREGATE", "C1V_COMMIT", "COPY_FILE", "ELEMENT", "ENGINE_FILE", "ENGINE_SOURCE",
    "NO_RULE", "NotRun", "PREFIX", "RECORD", "RULE_CLASS", "SCHEMA_RULES", "SPEC",
    "STAGE", "STAGE_RULES", "UP_FILE", "UP_STAGE", "Model", "ModelContext",
    "all_rules", "apply", "contract_check", "contract_draw", "draw_dsl", "evaluate", "main",
)


def all_rules():
    return sorted(set(ELEMENT) | set(RECORD) | set(STAGE_RULES) | {AGGREGATE})


def evaluate(m, rid):
    """(class, failures) of one rule. Raises NotRun when it cannot be judged."""
    if rid in ELEMENT:
        return "record", run_element_rule(m, rid)
    if rid in RECORD:
        return "record", RECORD[rid](m)
    return "stage", STAGE_RULES[rid](m)


def _load_check_inputs(args):
    d = SC.one_doc(args.docs, COPY_FILE)
    if not isinstance(d, dict):
        raise SC.BadInput("the house of quality file is not a JSON object")
    up = None
    if UP_STAGE in args.upstream:
        up = SC.one_doc(SC.copy_docs(args.upstream[UP_STAGE]), UP_FILE)
        if not isinstance(up, dict):
            raise SC.BadInput(f"the {UP_STAGE} file is not a JSON object")
    try:
        engine = json.loads(ENGINE_FILE.read_text())
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned engine file {ENGINE_FILE.name} cannot be read: {e}")
    return d, up, engine


def _aggregate_failures(m, outcome):
    bad = [r for r in SCHEMA_RULES if outcome.get(r) != "pass"]
    extra = cells_outside_ec_order(m)
    head = ([f"hoqV1Schema.parse and the cross-phase check fail: {len(bad)} of {len(SCHEMA_RULES)} rules do not pass, first {bad[0]}"]
            if bad else [])
    return head + [f"{c} is outside ec_order" for c in extra]


def _make_rule_spec(rid, outcome):
    if rid == AGGREGATE:
        return RE.RuleSpec(rule_id=rid, scope="stage", guide_row=rid, check=lambda m: _aggregate_failures(m, outcome))

    def run(m):
        try:
            _, failing = evaluate(m, rid)
        except NotRun:
            outcome[rid] = "not_run"
            raise
        outcome[rid] = "fail" if failing else "pass"
        return failing

    return RE.RuleSpec(rule_id=rid, scope=RULE_CLASS[rid], guide_row=rid, check=run)


def contract_check(args, report):
    d, up, engine = _load_check_inputs(args)
    report.source(ENGINE_SOURCE, C1V_COMMIT, SC.sha256_bytes(ENGINE_FILE))
    m = Model(d, ModelContext(tuple(report.changed), up, engine))
    outcome = {}
    specs = [_make_rule_spec(rid, outcome) for rid in all_rules()]
    try:
        RE.run_rules(report, specs, m)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise SC.BadInput(f"the copy has a shape the checks cannot read: {type(e).__name__} {e}")


STAT_TYPES = types.MappingProxyType({
    "sum": (is_num, "a number"),
    "passes": (lambda v: isinstance(v, bool), "true or false"),
    "tolerance": (is_num, "a number"),
    "total_cells": (lambda v: is_int(v, 0), "an integer of 0 or more"),
    "nonzero_cells": (lambda v: is_int(v, 0), "an integer of 0 or more"),
    "sparsity_pct": (is_num, "a number"),
    "meets_sparsity_threshold": (lambda v: isinstance(v, bool), "true or false"),
    "rows_without_nonzero": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "a list of strings"),
    "cols_without_nonzero": (lambda v: isinstance(v, list) and all(is_int(x) for x in v), "a list of integers"),
    "total_lower_triangle_pairs": (lambda v: is_int(v, 0), "an integer of 0 or more"),
    "nonzero_pairs": (lambda v: is_int(v, 0), "an integer of 0 or more"),
    "nonzero_pct": (is_num, "a number"),
    "tradeoffs_flagged_for_design_targets": (lambda v: isinstance(v, list) and all(is_str(x, pat=PAIR_KEY) for x in v), "a list of EC pair keys"),
})
ID_FORMS = (
    ("pc", rx(r"PC\.(\d+)")),
    ("ec", rx(r"(?:EC\.)?(\d+)")),
    ("cell", rx(r"REL\.(PC\.\d+)\.EC\.(\d+)")),
    ("target", rx(r"TGT\.(DN\.\d+)\.EC\.(\d+)")),
    ("target_ec", rx(r"TGT\.EC\.(\d+)")),
    ("base", rx(r"BASE\.EC\.(\d+)")),
    ("back", rx(r"BP\.(PC\.\d+)")),
    ("weights", rx(r"WGT\.(sum|passes|tolerance)")),
    ("stats", rx(r"MSTAT\.(total_cells|nonzero_cells|sparsity_pct|meets_sparsity_threshold|rows_without_nonzero|cols_without_nonzero)")),
    ("order", rx(r"ORDER\.EC\.(\d+)|ORDER\.(PC\.\d+)|RAXIS\.EC\.(\d+)")),
    ("row", rx(r"ROW\.(PC\.\d+)")),
    ("pair", rx(r"ROOF\.(EC\d{1,2}_EC\d{1,2})")),
    ("roof_stat", rx(r"RSTAT\.(total_lower_triangle_pairs|nonzero_pairs|nonzero_pct|tradeoffs_flagged_for_design_targets)")),
    ("interpretation", rx(r"INT-\d+")),
)
ELEMENT_KIND = types.MappingProxyType({
    "pc": "pc", "ec": "ec", "cell": "cell", "target": "target", "target_ec": "target",
    "base": "base", "back": "back", "row": "mrow", "pair": "pair",
})
ID_WORDS = (
    "PC.n, EC.n, n, REL.PC.n.EC.n, TGT.DN.n.EC.n, TGT.EC.n, BASE.EC.n, BP.PC.n, WGT.field, MSTAT.field, "
    "ORDER.EC.n, ORDER.PC.n, ROW.PC.n, RAXIS.EC.n, ROOF.EC<i>_EC<j>, RSTAT.field, INT-n"
)


@dataclass(frozen=True)
class ParsedRecord:
    """Parsed identity and body of one apply record."""

    rid: str
    kind: str
    groups: tuple[str, ...]
    body: dict


def record_kind(rid):
    for kind, pat in ID_FORMS:
        mm = pat.fullmatch(rid)
        if mm:
            return kind, mm.groups()
    return None, ()


def element_of(rec: ParsedRecord):
    """The record body as the element the rules judge."""
    if rec.kind == "pc":
        return {**rec.body, "pc_id": rec.rid}
    if rec.kind in ("ec", "target_ec", "base"):
        return {**rec.body, "ec_id": int(rec.groups[-1])}
    if rec.kind in ("back", "row"):
        return {**rec.body, "pc_id": rec.groups[0]}
    if rec.kind == "pair":
        return {**rec.body, "pair_key": rec.groups[0]}
    return dict(rec.body)


def id_problems(rec: ParsedRecord):
    """A field the body holds for the ID must agree with the ID."""
    want = {"pc": {"pc_id": rec.rid}, "back": {"pc_id": rec.groups[0]} if rec.groups else {},
            "row": {"pc_id": rec.groups[0]} if rec.groups else {},
            "pair": {"pair_key": rec.groups[0]} if rec.groups else {}}.get(rec.kind, {})
    out = [f"{rec.rid}: field {f} is {rec.body[f]}, the record ID differs" for f, v in want.items() if f in rec.body and rec.body[f] != v]
    if rec.kind in ("ec", "cell", "target", "target_ec", "base") and "ec_id" in rec.body and ec_num(rec.body["ec_id"]) != int(rec.groups[-1]):
        out.append(f"{rec.rid}: field ec_id is {rec.body['ec_id']}, the record ID differs")
    if rec.kind == "cell" and "pc_id" in rec.body and rec.body["pc_id"] != rec.groups[0]:
        out.append(f"{rec.rid}: field pc_id is {rec.body['pc_id']}, the record ID differs")
    if rec.kind == "target" and "decision_node_id" in rec.body and rec.body["decision_node_id"] != rec.groups[0]:
        out.append(f"{rec.rid}: field decision_node_id is {rec.body['decision_node_id']}, the record ID differs")
    return out


def value_problems(r, groups):
    """WGT, MSTAT, and RSTAT records set one field of a map via revise."""
    rid, out = r["id"], []
    if r.get("action", "add") != "revise":
        out.append(f"{rid}: the action must be revise, the field is already there")
    if "value" not in r["body"]:
        out.append(f"{rid}: field value is missing")
    else:
        test, words = STAT_TYPES[groups[0]]
        if not test(r["body"]["value"]):
            out.append(f"{rid}: field value must be {words}")
    return out


def _apply_element_checks(rec: ParsedRecord):
    out = id_problems(rec)
    el = element_of(rec)
    if rec.kind == "row" and isinstance(el.get("cells"), dict):
        for key, v in el["cells"].items():
            msg = t_cell_value({"value": v}, None)
            if msg:
                out.append(f"{rec.rid}: HOQ.R030 cell {key} {msg}")
    for rule, (k, test, solo) in sorted(ELEMENT.items()):
        if k == ELEMENT_KIND[rec.kind] and solo:
            msg = test(el, None)
            if msg and msg is not SKIP:
                out.append(f"{rec.rid}: {rule} {msg}")
    return out


def _check_one_record(r):
    if not isinstance(r, dict) or not isinstance(r.get("id"), str) or r.get("kind") == "stage_effect":
        return []
    rid = r["id"]
    kind, groups = record_kind(rid)
    if kind is None:
        return [f"{rid}: the ID matches none of {ID_WORDS}"]
    if r.get("action", "add") == "retire" or not isinstance(r.get("body"), dict) or kind == "interpretation":
        return []
    if kind == "order":
        return [f"{rid}: the action must be add or retire, a value of a list has no body to revise"] if r.get("action", "add") not in ("add", "retire") else []
    if kind in ("weights", "stats", "roof_stat"):
        return value_problems(r, groups)
    return _apply_element_checks(ParsedRecord(rid, kind, groups, r["body"]))


def apply(records, args):
    """Every record gets the shape check. A record of a kind with element rules gets each solo rule of its element."""
    out = SC.record_shape_problems(records)
    for r in records:
        out.extend(_check_one_record(r))
    return out


FRAMES = ("Roof", "Relationship matrix", "Importance row", "Target row")


def target_text(m, n):
    for _, el in m.elems["target"]:
        if ec_num(el.get("ec_id")) == n and (is_num(el.get("target")) or isinstance(el.get("target"), str)):
            return clean(el["target"], 20)
    for _, el in m.elems["ec"]:
        t = el.get("target") if ec_num(el.get("ec_id")) == n else None
        if isinstance(t, dict) and t.get("value") is not None:
            return clean(f"{t.get('operator', '')} {t['value']}", 20).strip()
        if is_num(t) or isinstance(t, str):
            return clean(t, 20)
    return "none"


def frame_nodes(d):
    """The nodes of each frame as (id, label) lists, in frame order. One node per roof pair, nonzero cell and EC."""
    m = Model(d)
    roof = [(label, f"{label} {el.get('symbol') or el.get('integer_value') or el.get('value') or ''}".strip()) for label, el in m.elems["pair"]]
    one = dict(m.cells)
    cells = [(label, f"{label[4:]} {el['value']:+g}") for label, el in one.items() if nonzero(el.get("value"))]
    ecs = [(m.ec_label(n), el) for _, el in m.elems["ec"] for n in (ec_num(el.get("ec_id")),) if n is not None]
    imp = []
    for label, el in ecs:
        v = el.get("importance")
        total = v.get("total") if isinstance(v, dict) and is_num(v.get("total")) else None
        imp.append((label, f"{label} {clean(el.get('name', ''), 40)}: importance " + ("none" if total is None else f"{total:.3g}")))
    tgt = [(label, f"{label} {clean(el.get('name', ''), 40)}: target {target_text(m, ec_num(el.get('ec_id')))}") for label, el in ecs]
    return [roof, cells, imp, tgt]


def draw_dsl(d):
    def q(s):
        return '"' + clean(s, 200) + '"'

    out = ["flowchart right", "title: House of Quality", "icons: off"]
    used = {re.sub(r"[^a-z0-9]+", "-", f.lower()).strip("-") for f in FRAMES} | {"house-of-quality"}
    for frame, nodes, prefix in zip(FRAMES, frame_nodes(d), ("roof", "rel", "imp", "tgt")):
        out.append(f"group {q(frame)} {{")
        for i, (label, text) in enumerate(nodes, 1):
            base = prefix + "-" + re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
            nid = base if base not in used else f"{base}-{i}"
            while nid in used:
                nid += "x"
            used.add(nid)
            out.append(f"  {nid} = {q(text)} [#eeeeee]")
        out.append("}")
    return "\n".join(out) + "\n"


def contract_draw(args):
    d = SC.one_doc(args.docs, COPY_FILE)
    if not isinstance(d, dict):
        raise SC.BadInput("the house of quality file is not a JSON object")
    return SC.scene_from_ofk([("House of Quality", draw_dsl(d))], "House of Quality")


def main(argv=None):
    print(f"{STAGE} has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=main,
    schema_files=(str(ENGINE_FILE),),
)


if __name__ == "__main__":
    sys.exit(SC.run(SPEC, sys.argv[1:]))
