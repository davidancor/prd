#!/usr/bin/env python3
"""FFBD builder and checker. Python 3 standard library, plus jsonschema for S1. Run with `python3`, without `-I`.

  ffbd.py build --spec S.json --flows F.json --out DIR [--decomposition D.json] [--schema-root PATH] [--report PATH]
  ffbd.py check --ffbd X.json --flows F.json [--spec S.json] [--decomposition D.json] [--schema-root PATH] [--page P.md] [--report PATH]

`build` writes DIR/ffbd-v1.json, DIR/ffbd.md and DIR/ofk/<diagram>.ofk, then runs every check.
S1 reads the pinned schema copy. `--schema-root` is accepted and ignored.
Exit code: 0 PASS, 1 ISSUES, 2 BLOCKED (K1 to K4 fail), 3 refused or bad spec.
The spec format is in ../references/spec-format.md and the checks are in ../references/checks.md.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stage_contract as SC  # noqa: E402
from ffbd_build import draw_pages as draw_pages, make_artifact as make_artifact, ofk as ofk  # noqa: E402
import ffbd_build as FB  # noqa: E402
import ffbd_checks as FC  # noqa: E402
import ffbd_g1_core as FGC  # noqa: E402
import ffbd_g1_rules as FGR  # noqa: E402

STAGE = "ffbd"
CHECK_FLAGS = (
    ("--spec", {"default": None, "help": "the FFBD spec, for the declarations the JSON cannot hold"}),
    ("--page", {"default": None, "help": "ffbd.md, for the line `Cut approved: no`"}),
)
CONTRACT_CHECKS = FC.CONTRACT_CHECKS
G1_RULES = FGR.G1_RULES
G1_ROWS = FGC.G1_ROWS
PHASE_SLUGS = FGC.PHASE_SLUGS
GAP = FC.GAP
Model = FC.Model
k2, k5, k7, k15, s1 = FC.k2, FC.k5, FC.k7, FC.k15, FC.s1
contract_apply = FGR.contract_apply
contract_draw = FB.contract_draw


def _read_input(path, flag, parse):
    if path is None:
        return None
    try:
        with open(path) as f:
            return json.load(f) if parse else f.read()
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"{flag} {path} cannot be read: {e}")


def _upstream_doc(args, stage, pattern):
    if stage not in args.upstream:
        raise SC.BadInput(f"the check needs --upstream {stage}=<copy>")
    return SC.one_doc(SC.copy_docs(args.upstream[stage]), pattern)


def _load_contract_docs(args):
    doc = SC.one_doc(args.docs, "ffbd-v1-*.json")
    flows = _upstream_doc(args, "data-flows", "data-flows-v1-*.json")
    plane = _upstream_doc(args, "decomposition", "decomposition-plane-v1-*.json")
    spec = _read_input(args.spec, "--spec", True)
    page = _read_input(args.page, "--page", False)
    if (not isinstance(doc, dict) or not isinstance(flows, dict) or not isinstance(flows.get("entries"), list)
            or not isinstance(plane, dict) or not (spec is None or isinstance(spec, dict))):
        raise SC.BadInput("the ffbd copy, the data-flows copy with an entries list, the plane and the spec must be JSON objects")
    entries = [e for e in flows["entries"] if isinstance(e, dict) and isinstance(e.get("id"), str)]
    try:
        model = FC.Model(FC.readable(doc), {"entries": entries}, FC.ModelExtras(spec=spec, decomp=plane, page_text=page))
    except (KeyError, TypeError, AttributeError) as e:
        raise SC.BadInput(f"the inputs cannot be read: {type(e).__name__} {e}")
    return doc, entries, plane, model, spec is not None


def _k13_contract(m, have_spec):
    if not have_spec and any(a["kind"] == "precedes" for a in m.arrows):
        return GAP("needs --spec: kind_reason is held only in the spec")
    return FC.k13(m)


def _k15_contract(m, have_spec):
    status = m.decomp.get("_phase_status")
    if not have_spec and m.page_text is None and status != "complete":
        return GAP(f"needs --spec or --page: decomposition _phase_status is {status}")
    return FC.k15(m)


def _schema_rules(report, doc, jsonschema):
    with open(FC.SCHEMA_FILE) as f:
        schema = SC.zod_view(json.load(f))
    report.source(FC.SCHEMA_SOURCE, FC.C1V_COMMIT, SC.sha256_bytes(FC.SCHEMA_FILE))
    validator = jsonschema.validators.validator_for(schema)(schema)
    records, root = [], []
    for e in validator.iter_errors(doc):
        path = list(e.absolute_path)
        fn = doc["functions"][path[1]] if len(path) > 1 and path[0] == "functions" and isinstance(path[1], int) else None
        if isinstance(fn, dict) and isinstance(fn.get("id"), str):
            records.append(fn["id"])
        else:
            root.append(f"/{'/'.join(str(p) for p in path)} {e.message[:160]}")
    report.per_record("FFBD.S1", "FFBD.S1", SC.uniq(records))
    report.rule("FFBD.S1.root", "FFBD.S1.root", "stage", SC.uniq(root))


def _run_old_contract_checks(report, model, have_spec):
    special = {"K13": lambda: _k13_contract(model, have_spec), "K15": lambda: _k15_contract(model, have_spec)}
    for cid, fn in CONTRACT_CHECKS:
        rule_id = f"FFBD.{cid}"
        try:
            res = special.get(cid, lambda fn=fn: fn(model))()
        except Exception as e:
            res = GAP(f"{cid} could not read the copy: {type(e).__name__}: {e}")
        rule_class = "record" if cid in FC.PER_RECORD else "stage"
        if res["status"] == "GAP":
            report.not_run(rule_id, rule_id, rule_class, res["reason"])
        elif cid in FC.PER_RECORD:
            report.per_record(rule_id, rule_id, SC.uniq(i.split(" ", 1)[0] for i in res["items"]))
        else:
            report.rule(rule_id, rule_id, rule_class, SC.uniq(res["items"]))


def contract_check(args, report):
    jsonschema = FC.jsonschema_module()
    doc, entries, plane, model, have_spec = _load_contract_docs(args)
    _run_old_contract_checks(report, model, have_spec)
    _schema_rules(report, doc, jsonschema)
    ctx = FGC.g1_context(FGC.G1Inputs(args, doc, model, jsonschema, report, entries, plane))
    FGC.run_g1(report, ctx, G1_RULES)


def _build_legacy_parser():
    p = argparse.ArgumentParser(prog="ffbd.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    for flag, kw in (("--spec", {"required": True}), ("--flows", {"required": True}), ("--out", {"required": True}),
                     ("--decomposition", {}), ("--schema-root", {"help": "Accepted and ignored. S1 reads the pinned schema copy."}), ("--report", {})):
        b.add_argument(flag, **kw)
    c = sub.add_parser("check")
    for flag, kw in (("--ffbd", {"required": True}), ("--flows", {"required": True}), ("--spec", {}), ("--decomposition", {}),
                     ("--schema-root", {"help": "Accepted and ignored. S1 reads the pinned schema copy."}), ("--page", {}), ("--report", {})):
        c.add_argument(flag, **kw)
    i = sub.add_parser("init")
    for flag, kw in (("--functions", {"required": True}), ("--decomposition", {}), ("--out", {"required": True})):
        i.add_argument(flag, **kw)
    return p


def _legacy_main(argv=None):
    args = _build_legacy_parser().parse_args(argv)
    return {"init": FB.cmd_init, "build": FB.cmd_build, "check": FB.cmd_check}[args.cmd](args)


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=_legacy_main,
    check_flags=CHECK_FLAGS,
    schema_files=(
        str(FC.SCHEMA_FILE),
        *(str(FGC.REFS / f"{s}.schema.json") for s in FGC.PHASE_SLUGS.values()),
    ),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
