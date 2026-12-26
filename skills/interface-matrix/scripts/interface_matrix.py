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
import json
import os
import shutil
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from im_build import (  # noqa: E402
    BuildMeta, Fields, budget_spec, build_doc, chain_spec, chain_sum, check_spec,
    external_spec, interface_spec, styles_of,
)
from im_export import (  # noqa: E402
    by, cell, counts, date_of, export, field_counts, markdown, matrix_rows,
    md_cell, md_tables, within, write_workbook,
)
from im_rules import (  # noqa: E402
    RuleContext, chain_problems, cite_problems, excused, fields_of, guard_record,
    guard_stage, missing, not_run_record, not_run_stage, owner_problems, records,
    row_rules, rule_r8, rule_r9, rule_r12, rule_r14, rule_r15, rule_r16, rule_s1,
    run_rules, schema_problems, schema_view, tab_of, value_problems,
)
from im_upstream import (  # noqa: E402
    BINDABLE, CHAIN_FIELDS, EXTERNAL_FIELDS, EXTERNAL_ROWS, HERE, ID_PATTERN,
    INSTRUCTIONS, INTEGER, INTERFACE_FIELDS, INTERFACE_ROWS, NO_TRANSPORT, OBJECTS,
    OWNER_FIELDS, PREFIX, SC, SCHEMA_COMMIT, SCHEMA_PATH, SCHEMA_REL, SHARED_ID,
    SPECS_FILE, STAGE, STAMP, SUB_HEAD, SYSTEM_HEAD, UPSTREAM, WIDER, Upstream,
    at, cite, empty, fmt, has_key, id_index, load_jsonschema, load_openpyxl,
    number, one, read_json, tab_name,
)

CHECK_FLAGS = (("--subsystem-map", {}), ("--workbook", {}), ("--markdown", {}))


def contract_check(args, report):
    _, doc = one(args.docs, SPECS_FILE)
    up = {s: SC.copy_docs(p) for s, p in args.upstream.items() if s in UPSTREAM}
    smap = read_json(args.subsystem_map, "the subsystem map") if args.subsystem_map else None
    for flag, p in (("--workbook", args.workbook), ("--markdown", args.markdown)):
        if p and not os.path.isfile(p):
            raise SC.BadInput(f"{flag} {p} does not exist")
    run_rules(report, doc, RuleContext(up=up, workbook=args.workbook, markdown=args.markdown, subsystem_map=smap))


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


def _classify_record(eid, body):
    if eid.startswith("IF-"):
        return {**body, "interface_id": eid}, "interface", True
    if eid.startswith("EXT-"):
        return {**body, "id": eid}, "external", False
    if eid.startswith(("SF-", "CL-")):
        return {**body, "chain_id": eid}, "chain", True
    if eid.startswith("BA."):
        return {**body, "id": eid}, "budget", False
    return None, None, False


def _record_apply_problems(r):
    if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not isinstance(r.get("body"), dict):
        return []
    rid, body = r["id"], r["body"]
    if r.get("action", "add") == "retire" or rid.startswith("EFF."):
        return []
    rec, kind, check_schema = _classify_record(element_id(rid), body)
    if kind is None:
        return []
    out = [f"{rid}: {p} (IM.S1)" for p in schema_problems(rec, kind)] if check_schema else []
    out += [f"{rid}: {p} (IM.R10)" for p in value_problems(rec, kind)]
    if kind in ("interface", "external"):
        out += [f"{rid}: {p} (IM.R13)" for p in owner_problems(rec)]
    return out


def contract_apply(records_in, args):
    """The problems of the records of one change. An empty list lets the delta be written.

    A problem line names the record ID as the delta holds it. The element is built and judged under its own ID."""
    problems = bare_id_problems(records_in, SC.record_shape_problems(records_in, ID_PATTERN))
    load_jsonschema()
    for r in records_in:
        problems += _record_apply_problems(r)
    return problems


def stamp_of(value):
    s = value or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not STAMP.match(s):
        raise SC.BadInput(f"--stamp must be YYYYMMDDTHHMMSSZ, got {s}")
    return s


def _stage_and_copy(doc, out_dir, stamp):
    out = os.path.join(out_dir, doc["_output_path"])
    xlsx = os.path.join(out_dir, f"interface-matrix-{stamp}.xlsx")
    md = os.path.join(out_dir, f"interface-matrix-{stamp}.md")
    for p in (out, xlsx, md):
        if os.path.exists(p):
            raise SC.BadInput(f"refusing to overwrite {p}")
    load_openpyxl()
    with tempfile.TemporaryDirectory() as staging:
        staged = os.path.join(staging, doc["_output_path"])
        SC.write_new(staged, json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        with open(staged) as f:
            written = json.load(f)  # the exports read the written file, never the build state
        staged_xlsx, staged_md = export(written, staging, stamp)
        os.makedirs(out_dir, exist_ok=True)
        for src, dst in ((staged, out), (staged_xlsx, xlsx), (staged_md, md)):
            shutil.copyfile(src, dst)
    return written, out, xlsx, md


def cmd_build(a):
    paths = SC.upstream_paths(a.upstream)
    lacking = [s for s in UPSTREAM if s not in paths]
    if lacking:
        raise SC.BadInput(f"build needs an --upstream copy of {', '.join(lacking)}")
    up = {s: SC.copy_docs(paths[s]) for s in UPSTREAM}
    spec = read_json(a.spec, "the spec")
    smap = read_json(a.subsystem_map, "the subsystem map")
    stamp = stamp_of(a.stamp)
    meta = BuildMeta(paths=paths, up=up, stamp=stamp, spec_name=os.path.basename(a.spec), map_name=os.path.basename(a.subsystem_map))
    written, out, xlsx, md = _stage_and_copy(build_doc(spec, smap, meta), a.out_dir, stamp)
    c = dict(counts(written))
    print(f"BUILT {STAGE}: {c['Interfaces']} interfaces, {c['External interfaces']} external interfaces, "
          f"{c['Chains']} chains, {c['Matrix rows']} matrix rows.\n{out}\n{xlsx}\n{md}")
    return SC.PASS


def cmd_export(a):
    _, doc = one(SC.copy_docs(a.copy), SPECS_FILE)
    xlsx, md = export(doc, a.out_dir, stamp_of(a.stamp))
    print(f"EXPORTED {STAGE}:\n{xlsx}\n{md}")
    return SC.PASS


def _other_parser():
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
    return ap


def other_commands(argv):
    try:
        a = _other_parser().parse_args(argv)
    except SystemExit:
        return SC.BAD_INPUT
    try:
        return cmd_build(a) if a.command == "build" else cmd_export(a)
    except SC.BadInput as err:
        print(f"BAD INPUT {STAGE} {a.command}: {err}", file=sys.stderr)
        return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=None,
    other_commands=other_commands,
    check_flags=CHECK_FLAGS,
    schema_files=(SCHEMA_PATH,),
)


def main(argv=None):
    return SC.run(SPEC, argv)


__all__ = (
    "BINDABLE", "BuildMeta", "CHAIN_FIELDS", "CHECK_FLAGS", "EXTERNAL_FIELDS", "EXTERNAL_ROWS",
    "Fields", "HERE", "ID_PATTERN", "INSTRUCTIONS", "INTEGER", "INTERFACE_FIELDS",
    "INTERFACE_ROWS", "NO_TRANSPORT", "OBJECTS", "OWNER_FIELDS", "PREFIX", "RuleContext",
    "SC", "SCHEMA_COMMIT", "SCHEMA_PATH", "SCHEMA_REL", "SHARED_ID", "SPEC", "SPECS_FILE",
    "STAGE", "STAMP", "SUB_HEAD", "SYSTEM_HEAD", "UPSTREAM", "Upstream", "WIDER", "at",
    "bare_id_problems", "budget_spec", "build_doc", "by", "cell", "chain_problems",
    "chain_spec", "chain_sum", "check_spec", "cite", "cite_problems", "cmd_build",
    "cmd_export", "contract_apply", "contract_check", "counts", "date_of", "element_id",
    "empty", "excused", "export", "external_spec", "field_counts", "fields_of", "fmt",
    "guard_record", "guard_stage", "has_key", "id_index", "interface_spec", "load_jsonschema",
    "load_openpyxl", "main", "markdown", "matrix_rows", "md_cell", "md_tables", "missing",
    "not_run_record", "not_run_stage", "number", "one", "other_commands", "owner_problems",
    "read_json", "records", "row_rules", "rule_r8", "rule_r9", "rule_r12", "rule_r14",
    "rule_r15", "rule_r16", "rule_s1", "run_rules", "schema_problems", "schema_view",
    "stamp_of", "styles_of", "tab_name", "tab_of", "value_problems", "within", "write_workbook",
)


if __name__ == "__main__":
    sys.exit(main())
