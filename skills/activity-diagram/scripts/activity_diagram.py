#!/usr/bin/env python3
"""Owning script of the use-case-behavior stage. Python 3 standard library plus jsonschema.

  activity_diagram.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  activity_diagram.py check --copy <merged copy> --report <report.json> [--upstream use-cases=<copy>]
  activity_diagram.py check --package <folder> --report <report.json> [--upstream use-cases=<copy>]

The contract is in ../../change/references/stage-contract.md. The rules are the G-1 rows of the
use-case-behavior stage, listed in ../references/checks.md. `draw` is not built. There is no older command.
"""
import argparse
from dataclasses import dataclass
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "change" / "scripts"))
sys.path.insert(0, str(HERE))
import stage_contract as SC  # noqa: E402
from prd_scope_model import UseCases, parse_uc_ref  # noqa: E402
from rule_engine import NotRun, RuleSpec, run_rules  # noqa: E402
from ad_rules import (  # noqa: E402, F401
    ARTIFACT, BEHAVIOR_ID, BLOCKED_REASON, CANVAS_REASON, CANVAS_ROWS, CHAIN_RULES, CONTEXT_REASON,
    MODULE_ID, NO_METADATA_REASON, NOT_RUN, PREFIX, READ_AT_CHECK, RECORD_ID, RECORD_RULES, REFS,
    ROOT_RULES, ROWS, SCHEMA_COMMIT, SCHEMA_FILES, SCHEMA_PATHS, SCHEMA_SOURCE, STAGE, UPSTREAM,
    load_jsonschema, natkey, record_problems, rule_id, schema, schema_item_errors, schema_root_errors, text,
)


@dataclass(frozen=True)
class _CheckCtx:
    doc: dict
    recs: list
    found: list
    blocked: bool
    args: object


def _has_model_file(copy):
    p = pathlib.Path(copy)
    if p.is_file():
        return p.name != "stage-files.json"
    if not p.is_dir():
        return False
    if (p / "use-case-model.json").is_file() or any(p.glob("use-case-model-*.json")):
        return True
    if (p / "stage-files.json").is_file():
        return False
    return any(isinstance(d, dict) and isinstance(d.get("use_cases"), list) for d in SC.copy_docs(copy).values())


def _model_use_case_ids(copy):
    try:
        uc_model = UseCases.read(copy)
    except (OSError, ValueError) as exc:
        raise SC.BadInput(f"use-cases model cannot be read: {exc}") from exc
    ids = [str(u["id"]) for u in uc_model.use_cases if isinstance(u, dict) and u.get("id") is not None]
    if not ids:
        ids = [ref.canonical_id() for ref in sorted(uc_model.base_refs(), key=lambda r: (r.kind, r.num))]
    return sorted(SC.uniq(ids), key=natkey)


def _legacy_canvas_ids(files):
    ids = []
    for artifact in files.get("artifacts", ()):
        path = str(artifact.get("path", ""))
        if not path.endswith(".openflow.json"):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                canvas = json.load(fh)
        except (OSError, ValueError) as exc:
            raise NotRun(f"canvas {pathlib.Path(path).name} cannot be read: {exc.__class__.__name__}") from exc
        for page in canvas.get("pages", ()):
            if artifact.get("pages") is None or page.get("id") in artifact["pages"]:
                ids += [n["id"] for n in page.get("nodes", ()) if re.fullmatch(r"uc-?\d+", str(n.get("id")), re.I)]
    return ids


def _legacy_use_case_ids(copy):
    files = SC.one_doc(SC.copy_docs(copy), "stage-files.json")
    ids = _legacy_canvas_ids(files)
    for rec in files.get("records", ()):
        if rec.get("kind") == "use_case" and rec.get("id"):
            ids = [i for i in ids if i != rec["id"]] if rec.get("action") == "retire" else ids + [rec["id"]]
    return sorted(SC.uniq(ids), key=natkey)


def use_case_ids(copy):
    """The ids of the use cases of the use-cases copy, preferring use-case-model.json via UseCases.read."""
    return _model_use_case_ids(copy) if _has_model_file(copy) else _legacy_use_case_ids(copy)


def behavior_uc_id(use_case):
    """UC72 for base use case 72, uc-72, or UC72. Returns None for non-base IDs or numbers >= 100."""
    ref = parse_uc_ref(use_case)
    if ref is None or ref.kind != "uc" or not (1 <= ref.num <= 99):
        return None
    return ref.short_uc_id()


def _behavior_base_refs(recs):
    refs = set()
    for _, rec in recs:
        ref = parse_uc_ref(rec.get("uc_id"))
        if ref is not None and ref.kind == "uc":
            refs.add(ref)
    return refs


def r67(recs, args):
    if UPSTREAM not in args.upstream:
        raise NotRun(f"check needs --upstream {UPSTREAM}=<copy>")
    have = _behavior_base_refs(recs)
    out, seen = [], set()
    for uc in use_case_ids(args.upstream[UPSTREAM]):
        want = behavior_uc_id(uc)
        ref = parse_uc_ref(uc) if want is not None else None
        key = want or uc
        if key in seen:
            continue
        seen.add(key)
        if want is None:
            out.append(f"{uc}: the id has no UCnn form, so no behavior record can carry it")
        elif ref not in have:
            out.append(f"{uc}: no behavior record has uc_id {want}")
    return out


def behaviors(doc):
    """(id, behavior) pairs of /ucbds and then /records."""
    pairs = []
    for key in ("ucbds", "records"):
        if isinstance(doc.get(key), list):
            for i, rec in enumerate(doc[key]):
                item = rec if isinstance(rec, dict) else {}
                pairs.append((next((item[k] for k in ("id", "uc_id") if text(item.get(k))), f"{key}/{i}"), item))
    return pairs


def repeated(ids):
    """The ids that occur more than once, in the order of their second use."""
    seen, out = set(), []
    for item_id in ids:
        if item_id in seen and item_id not in out:
            out.append(item_id)
        seen.add(item_id)
    return out


def _check_r05(ctx):
    if not isinstance(ctx.doc.get("metadata"), dict):
        raise NotRun(NO_METADATA_REASON)
    return ROOT_RULES[5](ctx.doc)


def _check_chain(row_num):
    def check(ctx):
        if ctx.blocked:
            raise NotRun(BLOCKED_REASON)
        return SC.uniq(r for (r, _), p in zip(ctx.recs, ctx.found) if p.get(row_num))
    return check


def _row_checker(row_num):
    if row_num in NOT_RUN:
        reason = NOT_RUN[row_num]
        return lambda _ctx: (_ for _ in ()).throw(NotRun(reason))
    if row_num == 5:
        return _check_r05
    if row_num in ROOT_RULES:
        fn = ROOT_RULES[row_num]
        return lambda ctx: fn(ctx.doc)
    if row_num in CHAIN_RULES:
        return _check_chain(row_num)
    if row_num in RECORD_RULES:
        return lambda ctx: SC.uniq(r for (r, _), p in zip(ctx.recs, ctx.found) if p.get(row_num))
    if row_num == 67:
        return lambda ctx: r67(ctx.recs, ctx.args)
    raise ValueError(f"row {row_num} has no rule")


def _build_contract_specs():
    specs = [RuleSpec(rule_id(n), ROWS[n], rule_id(n), _row_checker(n)) for n in sorted(ROWS)]
    specs.extend((
        RuleSpec(f"{PREFIX}.S2", "stage", f"{PREFIX}.S2", lambda ctx: repeated(r for r, _ in ctx.recs)),
        RuleSpec(f"{PREFIX}.S1", "record", f"{PREFIX}.S1", lambda ctx: SC.uniq(rid for rid, r in ctx.recs if schema_item_errors(r))),
        RuleSpec(f"{PREFIX}.S1.root", "stage", f"{PREFIX}.S1.root", lambda ctx: schema_root_errors(ctx.doc)),
    ))
    return tuple(specs)


CONTRACT_SPECS = _build_contract_specs()


def contract_check(args, report):
    load_jsonschema()
    doc = SC.one_doc(args.docs, ARTIFACT)
    if not isinstance(doc, dict):
        raise SC.BadInput("the use case behaviors file is not a JSON object")
    for phase in READ_AT_CHECK:
        report.source(SCHEMA_SOURCE + SCHEMA_FILES[phase], SCHEMA_COMMIT, SC.sha256_bytes(REFS / SCHEMA_FILES[phase]))
    recs = behaviors(doc)
    found = [record_problems(r) for _, r in recs]
    ctx = _CheckCtx(doc, recs, found, any(p[23] for p in found), args)
    run_rules(report, CONTRACT_SPECS, ctx)


def _apply_one_record(rec):
    rid = rec.get("id")
    if not isinstance(rid, str) or not (re.match(BEHAVIOR_ID, rid) or re.match(MODULE_ID, rid)):
        return []
    if rec.get("action", "add") == "retire" or rec.get("kind") == "stage_effect" or not isinstance(rec.get("body"), dict):
        return []
    out = []
    if re.match(MODULE_ID, rid):
        elem = {**rec["body"], "uc_id": rid}
        if rec["body"].get("uc_id", rid) != rid:
            out.append(f"{rid}: field uc_id is {rec['body']['uc_id']}, the record ID differs")
    else:
        elem = {**rec["body"], "id": rid}
    for n, problems in sorted(record_problems(elem).items()):
        out += [f"{rid}: {rule_id(n)} {p}" for p in problems]
    for err in schema_item_errors(elem)[:5]:
        out.append(f"{rid}: {PREFIX}.S1 /{'/'.join(str(w) for w in err.absolute_path)}: {err.message[:200]}")
    return out


def apply(records, _args):
    """A behavior record gets every record rule and the item schema. Other records get the shape check only."""
    out = SC.record_shape_problems(records, RECORD_ID)
    load_jsonschema()
    for rec in records:
        if isinstance(rec, dict):
            out.extend(_apply_one_record(rec))
    return out


def _parse_package_args(argv):
    ap = argparse.ArgumentParser(prog="activity_diagram.py check")
    ap.add_argument("command")
    ap.add_argument("--package", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--upstream", action="append", default=[])
    try:
        return ap.parse_args(argv)
    except SystemExit:
        return None


def _write_package_report(report, out_path):
    doc = report.doc()
    problems = SC.report_problems(doc)
    if problems:
        raise SC.BadInput("the report breaks its schema: " + "; ".join(problems))
    SC.write_new(out_path, json.dumps(doc, indent=1) + "\n")
    counts = doc["counts"]
    print(f"{doc['verdict'].upper()} {STAGE}: {len(doc['rules'])} rules, stage failures {counts['stage_failures']}. {out_path}")
    return SC.FAIL if doc["verdict"] == "fail" else SC.PASS


def _run_package_check(args):
    args.upstream = SC.upstream_paths(args.upstream)
    docs = SC.copy_docs(args.package)
    if not isinstance(docs.get("behaviors.json"), dict) or not isinstance(docs["behaviors.json"].get("records"), list):
        raise SC.BadInput(f"{args.package} needs a behaviors.json that holds a records list")
    reviews = docs.get("verification.json", {}).get("reviews") if isinstance(docs.get("verification.json"), dict) else None
    recs = behaviors(docs["behaviors.json"])
    report = SC.Report(STAGE, __file__, args.package)
    specs = (
        RuleSpec(f"{PREFIX}.P1", "stage", f"{PREFIX}.P1", lambda _: repeated(r for r, _ in recs)),
        RuleSpec(f"{PREFIX}.P2", "stage", f"{PREFIX}.P2", lambda _: r67(recs, args)),
        RuleSpec(f"{PREFIX}.P3", "stage", f"{PREFIX}.P3", lambda _: SC.unread_rows(reviews if isinstance(reviews, list) else [], [r for r, _ in recs])),
    )
    run_rules(report, specs, None)
    return _write_package_report(report, args.report)


def package_check(argv):
    """check --package DIR --report R.json [--upstream use-cases=DIR]: rules of a fresh package."""
    args = _parse_package_args(argv)
    if args is None:
        return SC.BAD_INPUT
    try:
        return _run_package_check(args)
    except SC.BadInput as exc:
        print(f"BAD INPUT {STAGE} check: {exc}", file=sys.stderr)
        return SC.BAD_INPUT


def no_older_command(argv):
    if argv[:1] == ["check"] and "--package" in argv:
        return package_check(argv)
    print(f"{STAGE} has only the stage contract commands: apply and check", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    other_commands=no_older_command,
    schema_files=SCHEMA_PATHS,
)


def main(argv=None):
    return SC.run(SPEC, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
