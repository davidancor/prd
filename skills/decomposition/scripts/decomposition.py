#!/usr/bin/env python3
"""Decomposition builder and checker. Python 3 standard library, plus jsonschema for S1. Run with `python3`, without `-I`.

  decomposition.py build --spec S.json --flows F.json --out DIR [--schema-root PATH] [--report PATH]
  decomposition.py check --decomposition D.json --functions X.json --flows F.json [--schema-root PATH] [--report PATH]

`build` writes DIR/decomposition-plane-v1.json, DIR/decomposition-functions-v1.json and DIR/decomposition-plane.md,
then runs every check. It refuses a DIR that already holds any of them. When P1 to P4 fail it writes nothing.
S1 reads the pinned schema copy. `--schema-root` is accepted and ignored.
Exit code: 0 PASS, 1 ISSUES, 2 BLOCKED (P1 to P4 fail), 3 refused or bad spec.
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
import decomp_build as DB  # noqa: E402
import decomp_checks as DC  # noqa: E402
import decomp_g1 as DG  # noqa: E402

STAGE, PREFIX = DC.STAGE, DC.PREFIX
SCHEMA_FILE = DC.SCHEMA_FILE
SCHEMA_SOURCE = DC.SCHEMA_SOURCE
G1_RULES = DG.G1_RULES

apply = DG.apply
s1 = DC.s1
contract_draw = DB.contract_draw


def _report_old_checks(report, res):
    for cid in DC.CHECK_IDS:
        if cid == "S1":
            continue
        r, rid = res[cid], f"{PREFIX}.{cid}"
        if r["status"] == "GAP":
            report.not_run(rid, rid, "record" if cid in DC.RECORD_CHECKS else "stage", r["reason"])
        elif cid in DC.RECORD_CHECKS and (r["status"] == "PASS" or "ids" in r):
            report.per_record(rid, rid, r.get("ids", []))
        else:
            report.rule(rid, rid, "stage", r["items"])


def _report_schema_s1(report, D, jsonschema):
    schema = SC.zod_view(json.loads(DC.SCHEMA_FILE.read_text()))
    report.source(DC.SCHEMA_SOURCE, DC.SCHEMA_COMMIT, SC.sha256_bytes(DC.SCHEMA_FILE))
    clusters, by_cluster, at_root = D.get("level_1_clusters"), [], []
    for e in DC.schema_errors(jsonschema, schema, D):
        where = list(e.absolute_path)
        cluster = (clusters[where[1]] if len(where) > 1 and where[0] == "level_1_clusters"
                   and isinstance(clusters, list) and isinstance(where[1], int) else None)
        cid = cluster.get("cluster_id") if isinstance(cluster, dict) else None
        if isinstance(cid, str) and cid:
            by_cluster.append(cid)
        else:
            at_root.append(("/" + "/".join(str(w) for w in where) if where else "(root)") + ": " + e.message[:300])
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", SC.uniq(by_cluster))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", at_root)


def _load_contract_inputs(args):
    D, X = SC.one_doc(args.docs, DC.PLANE_FILE), SC.one_doc(args.docs, DC.FUNCS_FILE)
    if "data-flows" not in args.upstream:
        raise SC.BadInput("check needs --upstream data-flows=<copy>")
    F = SC.one_doc(SC.copy_docs(args.upstream["data-flows"]), DC.FLOWS_FILE)
    for name, doc in (("decomposition plane", D), ("functions", X), ("flow", F)):
        if not isinstance(doc, dict):
            raise SC.BadInput(f"the {name} file is not a JSON object")
    return D, X, F


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    D, X, F = _load_contract_inputs(args)
    try:
        res, m = DC.run_rules((D, X, F), None)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise SC.BadInput(f"the copy has a shape the checks cannot read: {type(e).__name__} {e}")
    _report_old_checks(report, res)
    _report_schema_s1(report, D, jsonschema)
    DG.g1_rules(report, DG.G1((jsonschema, D, X), m))


def _legacy_main(argv=None):
    p = argparse.ArgumentParser(prog="decomposition.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--spec", required=True)
    b.add_argument("--flows", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    b.add_argument("--report")
    c = sub.add_parser("check")
    c.add_argument("--decomposition", required=True)
    c.add_argument("--functions", required=True)
    c.add_argument("--flows", required=True)
    c.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    c.add_argument("--report")
    args = p.parse_args(argv)
    return DB.cmd_build(args) if args.cmd == "build" else DB.cmd_check(args)


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=_legacy_main,
    schema_files=(str(DC.SCHEMA_FILE),),
)


def main(argv=None):
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
