#!/usr/bin/env python3
"""Decision network stage script. Python 3 standard library plus jsonschema.

  decision_network.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  decision_network.py check --copy <merged copy> --report <report.json> [--upstream <stage>=<copy>]...
  decision_network.py draw  --copy <merged copy> --out decision-network-<YYYYMMDDTHHMMSSZ>.openflow.json

The stage covers the network only: decisions, dependency edges and constraints. All scoring belongs to decision-matrix.
The rules are the G-1 rows of the decision-network section, each reported under its own row ID, plus DN.A1, DN.S1 and DN.S1.root.
The calling form and the exit codes are in ../../change/references/stage-contract.md. Where each rule reads is in ../references/checks.md.
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "change" / "scripts"))
sys.path.insert(0, str(HERE))
import stage_contract as SC  # noqa: E402
from rule_engine import NotRun, RuleSpec, run_rules  # noqa: E402
from dn_core import (  # noqa: E402, F401
    FOUNDATIONS, G1_ROWS, LITERAL_DOCS, MAIN_FILE, NO_RULE, PHASE_DOCS, PHASE_SCHEMAS, PRD_COMMIT,
    PREFIX, RECORD_ID, REFS, SCHEMA_COMMIT, STAGE, Ctx, Rule, W, element_ok, is_int, jsonptr,
)
from dn_rules_core import CORE_RULES  # noqa: E402
from dn_rules_extra import ENGINE_TARGETS, EXTRA_RULES  # noqa: E402, F401

RULES = (*CORE_RULES, *EXTRA_RULES)
SCHEMA_FILES = tuple(
    str(REFS / name)
    for name in sorted({f"{FOUNDATIONS}.schema.json", "m4-decision-network.json", *PHASE_SCHEMAS.values()})
)


def schema_errors(jsonschema, schema, doc):
    validator = jsonschema.validators.validator_for(schema)(schema)
    return sorted(validator.iter_errors(doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def _safe_rule_runner(rule):
    def check(ctx):
        try:
            return rule.run(ctx)
        except NotRun:
            raise
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
            raise NotRun(f"the rule could not read the copy: {type(exc).__name__} {exc}") from exc

    return check


RULE_SPECS = tuple(RuleSpec(rule.rid, rule.cls, rule.rid, _safe_rule_runner(rule)) for rule in RULES)


def s1(ctx, report, jsonschema):
    """DN.S1 and DN.S1.root: the copy against the pinned foundations schema, through zod_view as apply does."""
    path = REFS / f"{FOUNDATIONS}.schema.json"
    schema = SC.zod_view(json.loads(path.read_text(encoding="utf-8")))
    report.source(f"skills/decision-network/references/{path.name}", PRD_COMMIT, SC.sha256_bytes(path))
    by_element, at_root = [], []
    for err in schema_errors(jsonschema, schema, ctx.root):
        where = list(err.absolute_path)
        lst = ctx.root.get(where[0]) if where and where[0] in ("decisions", "constraints") else None
        el = lst[where[1]] if len(where) > 1 and isinstance(lst, list) and is_int(where[1]) and where[1] < len(lst) else None
        eid = el.get("id") if isinstance(el, dict) else None
        if isinstance(eid, str) and eid:
            by_element.append(eid)
        else:
            at_root.append((jsonptr(*where) if where else "(root)") + ": " + err.message[:300])
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", SC.uniq(by_element))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", at_root)


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    ctx = Ctx(args.docs)
    run_rules(report, RULE_SPECS, ctx)
    s1(ctx, report, jsonschema)
    for name in sorted(set(PHASE_SCHEMAS.values())):
        report.source(f"skills/decision-network/references/{name}", PRD_COMMIT, SC.sha256_bytes(REFS / name))
    report.source("skills/decision-network/references/m4-decision-network.json", SCHEMA_COMMIT, SC.sha256_bytes(REFS / "m4-decision-network.json"))


def element_schema_problems(rid, el, lst):
    jsonschema = SC.load_jsonschema()
    item = SC.zod_view(json.loads((REFS / f"{FOUNDATIONS}.schema.json").read_text(encoding="utf-8")))["properties"][lst]["items"]
    return [
        f"{rid}: {PREFIX}.S1 {'/'.join(str(p) for p in err.absolute_path) + ': ' if err.absolute_path else ''}{err.message[:200]}"
        for err in schema_errors(jsonschema, item, el)
    ]


def _list_for_id(rid):
    if rid.startswith("DN."):
        return "decisions"
    if rid.startswith("EDGE-"):
        return "dependency_edges"
    return "decision_audit" if rid.startswith("AUD.") else "constraints"


def _apply_one_record(rec):
    rid = rec.get("id")
    if not isinstance(rid, str) or rec.get("kind") == "stage_effect" or rec.get("action", "add") == "retire":
        return []
    if not RECORD_ID.match(rid):
        return [f"{rid}: the ID does not match {RECORD_ID.pattern}"]
    body = rec.get("body")
    if not isinstance(body, dict):
        return []
    if rid.startswith(("P15N.", "DSMN.")):
        return [f"{rid}: a nodes list record is add or retire"] if rec.get("action", "add") != "add" else []
    if rid.startswith("DNRA."):
        return [f"{rid}: field functions must map requirement IDs to their function lists"] if not isinstance(body.get("functions"), dict) else []
    lst = _list_for_id(rid)
    el = {**body, "row_id": rid[len("AUD."):]} if lst == "decision_audit" else {**body, "id": rid}
    errs = [f"{rid}: {rule.rid} fails ({rule.rid})" for rule in RULES if rule.lst == lst and rule.fn and not element_ok(rule.fn, el, None)]
    return errs + (element_schema_problems(rid, el, lst) if lst in ("decisions", "constraints") else [])


def apply(records, _args):
    """A record of a stage list gets every self-contained record rule. Stage effects and allocation patches get shape check only."""
    out = SC.record_shape_problems(records, None)
    for rec in records:
        if isinstance(rec, dict):
            out.extend(_apply_one_record(rec))
    return out


def draw_dsl(root):
    """One node per decision and one connector per dependency edge."""
    ds = [d for d in root.get("decisions", []) if isinstance(d, dict) and isinstance(d.get("id"), str)]
    es = [e for e in root.get("dependency_edges", []) if isinstance(e, dict)]
    ids = {d["id"] for d in ds}
    loose = [str(e.get("id")) for e in es if e.get("from") not in ids or e.get("to") not in ids]
    if loose:
        raise SC.BadInput("these edges name a decision the copy does not hold: " + ", ".join(loose))
    title = f"{root.get('system_name', 'System')} decision network"
    out = ["flowchart right", "icons: off"]
    for d in ds:
        label = '"' + f"{d['id']} {d.get('name') or d.get('title') or ''}".replace('"', "'") + '"'
        out.append(f"{d['id'].lower().replace('.', '-')} = {label} [#e0e0e0]")
    for e in es:
        rel = (' : "' + str(e["relation"]).replace('"', "'") + '"') if isinstance(e.get("relation"), str) else ""
        out.append(f"{e['from'].lower().replace('.', '-')} -> {e['to'].lower().replace('.', '-')}{rel}")
    return title, "\n".join(out) + "\n"


def contract_draw(args):
    ctx = Ctx(args.docs)
    title, dsl = draw_dsl(ctx.root)
    return SC.scene_from_ofk([(title, dsl)], title)


def _no_older_command(_argv=None):
    print("decision_network.py has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=_no_older_command,
    schema_files=SCHEMA_FILES,
)


def main(argv=None):
    return SC.run(SPEC, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
