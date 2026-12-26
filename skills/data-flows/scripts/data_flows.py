#!/usr/bin/env python3
"""Data flows builder and checker for module-1.phase-2-5-data-flows.v1. Python 3 standard library, plus jsonschema for S1. Run with `python3 -B`, without `-I`.

  data_flows.py build --spec S.json --out DIR [--schema-root PATH] [--report PATH]
  data_flows.py check --flows F.json [--spec S.json] [--schema-root PATH] [--report PATH]
  data_flows.py check --copy COPY --report REPORT [--spec S.json] [--upstream STAGE=COPY]...
  data_flows.py apply --manifest M --cr ID --records R.json --out-dir PLANS
  data_flows.py draw --copy COPY --out data-flows-<YYYYMMDDTHHMMSSZ>.openflow.json [--spec S.json]

`build` writes DIR/data-flows-v1.json, DIR/data-flows.md and DIR/ofk/level0.ofk, then runs every check.
S1 reads the pinned schema copy. `--schema-root` is accepted and ignored.
`check` reads the flows file. The spec adds only what the file cannot hold, and a check that needs it is a GAP without `--spec`.
Exit code: 0 PASS, 1 ISSUES, 2 BLOCKED (D1 to D5 fail), 3 refused or bad spec.
The spec format is in ../references/spec-format.md and the checks are in ../references/checks.md.
`check --copy`, `apply` and `draw` are the stage contract of prd:change, in ../../change/references/stage-contract.md.
They exit 0 pass, 1 fail, 2 bad input.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stage_contract as SC  # noqa: E402
import df_build as DFB  # noqa: E402
import df_checks as DFC  # noqa: E402
import df_g1 as DFG  # noqa: E402

STAGE = "data-flows"
SCHEMA = DFC.SCHEMA
SCHEMA_FILE = DFC.SCHEMA_FILE
SCHEMA_SOURCE = DFC.SCHEMA_SOURCE
CANON_OUTPUT = DFC.CANON_OUTPUT
REF_KEYS = DFC.REF_KEYS
CRITICALITY = DFC.CRITICALITY
PII = DFC.PII
ID_RE = DFC.ID_RE
CLASS_PREFIX = DFG.CLASS_PREFIX
CHECK_FLAGS = (
    ("--spec", {"default": None, "help": "the data flows spec, for checks D7, D8, D9, D11 and D12"}),
    ("--drawing", {"default": None, "help": "the level 0 .openflow.json that draw wrote, for rule DF.DRAW"}),
)
DRAW_FLAGS = (
    ("--spec", {"default": None, "help": "the spec, for groups, people and stores in the drawing"}),
)

engine_values = DFG.engine_values
make_doc = DFB.make_doc
level0 = DFB.level0
s1 = DFC.s1
contract_apply = DFG.contract_apply
contract_draw = DFB.contract_draw


def contract_check(args, report):
    """check --copy: every older check on the merged copy, then the pinned schema, then the G-1 rules."""
    jsonschema = DFC.need_jsonschema()
    doc, spec = DFC.load_flows(args.docs), DFC.load_spec(args.spec)
    m = DFC.Model(doc, spec)
    for cid, fn in zip(DFC.CHECK_IDS, DFC.DCHECKS):
        DFC.add_rule(report, cid, DFC.safe(fn, m))
    errors = DFC.schema_errors(doc, jsonschema)
    DFC.schema_rules(report, doc, errors)
    DFG.g1_check(report, args.docs, (doc, errors))
    if getattr(args, "drawing", None):
        stores = (spec or {}).get("drawing", {}).get("stores", [])
        report.rule("DF.DRAW", "DF.DRAW", "stage", DFB.drawing_problems(DFB.load_scene(args.drawing), stores))


def _legacy_main(argv=None):
    p = argparse.ArgumentParser(prog="data_flows.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--spec", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    b.add_argument("--report")
    c = sub.add_parser("check")
    c.add_argument("--flows", required=True)
    c.add_argument("--spec")
    c.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    c.add_argument("--report")
    args = p.parse_args(argv)
    try:
        return DFB.cmd_build(args) if args.cmd == "build" else DFB.cmd_check(args)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"cannot read input: {e}", file=sys.stderr)
        return 3


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=_legacy_main,
    check_flags=CHECK_FLAGS,
    draw_flags=DRAW_FLAGS,
    schema_files=(str(SCHEMA_FILE),),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
