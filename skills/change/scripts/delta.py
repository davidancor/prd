"""Write one stage's delta file for a change request. The script owns the upstream pins.

  python3 delta.py --manifest <change-links.json> --cr <change-request.json> --stage <id> \
      [--records <records.json>] [--regenerated NEW[=REPLACED,REPLACED]] --out-dir <plans dir> [--note "..."]

records.json is a list of records in the format of references/change-format.md.
--regenerated registers a whole new stage artifact that a generator wrote from a merged copy
(scripts/merge.py). After '=' name the baseline artifacts it replaces. A delta needs records,
a regenerated artifact, or both. Add --absorbs-folded when the generator read the stage's folded
deltas through merge.py, so later merges do not apply them a second time.
The script pins the current hash of every artifact of every upstream stage, baseline, regenerated
and delta, and writes change-delta-<stage>-<CR>-<stamp>.json. It never overwrites.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state  # noqa: E402

_DELTA_KEYS = (
    "cr", "stage", "records", "regenerated", "note",
    "produced_by", "manifest_path", "stages_path", "stamp",
)


def parse_regenerated(values, absorbs_folded=None):
    """Parse --regenerated NEW[=REPLACED,...] flags into delta regenerated entries."""
    out = []
    for raw in values:
        new, _, old = raw.partition("=")
        if not os.path.exists(new):
            raise L.ChangeError(f"regenerated file {new} does not exist")
        entry = {
            "path": os.path.abspath(new),
            "sha256": L.sha256_file(new),
            "kind": "regenerated",
            "replaces": [os.path.abspath(o) for o in old.split(",") if o],
        }
        if absorbs_folded:
            entry["absorbs_folded"] = True
        out.append(entry)
    return out


def _unpack_delta_args(args, options):
    opts = {
        "regenerated": (), "note": "", "produced_by": "prd:change",
        "manifest_path": None, "stages_path": L.STAGES_PATH, "stamp": None,
    }
    if len(args) > len(_DELTA_KEYS):
        raise TypeError(f"build_delta() takes at most {len(_DELTA_KEYS) + 1} positional arguments")
    for key, val in zip(_DELTA_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _DELTA_KEYS:
            raise TypeError(f"build_delta() got an unexpected keyword argument {key!r}")
        opts[key] = val
    for req in ("cr", "stage", "records"):
        if req not in opts:
            raise TypeError(f"build_delta() missing required argument: {req!r}")
    return opts


def _validate_records(records):
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            raise L.ChangeError(f"record {i} is not an object")
        bad = L.action_problem(rec)
        if bad:
            raise L.ChangeError(bad)
        if rec.get("plan_path"):
            if not os.path.exists(rec["plan_path"]):
                raise L.ChangeError(f"{rec.get('id')}: plan file {rec['plan_path']} does not exist. Write it first.")
            rec["plan_sha256"] = L.sha256_file(rec["plan_path"])


def _collect_upstream(manifest, cr, stage_and_edges):
    stage, edges, stages_path = stage_and_edges
    stage_arts = {s["id"]: s["artifacts"] for s in manifest["stages"]}
    st = compute_state(manifest, cr, stages_path=stages_path)
    ups = [a for a, b in edges if b == stage]
    for up in ups:
        if up in st["stale"]:
            raise L.ChangeError(f"BLOCKED: upstream stage {up} is stale. Run it first.")
    upstream = []
    for up in ups:
        for art in st["current"](up):
            pages = next((b.get("pages") for b in stage_arts[up] if b["path"] == art["path"]), None)
            entry = {"stage": up, "path": art["path"], "sha256": art["sha256"]}
            if pages:
                entry["pages"] = pages
            upstream.append(entry)
    return upstream


def _validate_delta_inputs(manifest, opts, order):
    stage, records, regenerated = opts["stage"], opts["records"], opts["regenerated"]
    if stage not in order:
        raise L.ChangeError(f"unknown stage {stage}")
    if not records and not regenerated:
        raise L.ChangeError("a delta needs records, a regenerated artifact, or both")
    L.fill_stages(manifest, opts["stages_path"])
    known = {a["path"] for s in manifest["stages"] if s["id"] == stage for a in s["artifacts"]}
    for item in regenerated:
        for rep in item["replaces"]:
            if rep not in known:
                raise L.ChangeError(f"{rep} is not an artifact of stage {stage}")
    _validate_records(records)


def build_delta(manifest, *args, **options):
    """Build one stage's delta document pinning all current upstream hashes."""
    opts = _unpack_delta_args(args, options)
    cr, stage = opts["cr"], opts["stage"]
    _, order, edges = L.load_stages(opts["stages_path"])
    _validate_delta_inputs(manifest, opts, order)
    upstream = _collect_upstream(manifest, cr, (stage, edges, opts["stages_path"]))
    doc = {
        "_schema": L.DELTA_SCHEMA, "cr": cr["id"], "stage": stage,
        "produced_at": opts["stamp"] or L.utc_stamp(), "produced_by": opts["produced_by"],
        "upstream": upstream, "note": opts["note"], "records": list(opts["records"]),
    }
    if opts["manifest_path"]:
        doc["baseline_manifest"] = os.path.abspath(opts["manifest_path"])
    if opts["regenerated"]:
        doc["regenerated"] = list(opts["regenerated"])
    return doc


def _parse_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr", required=True)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--records")
    ap.add_argument("--regenerated", action="append", default=[])
    ap.add_argument("--absorbs-folded", action="store_true",
                    help="the generator read every folded delta of this stage, so merge.py skips them")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--produced-by", default="prd:change")
    return ap.parse_args()


def main():
    args = _parse_cli()
    try:
        manifest = L.load_manifest(args.manifest)
        cr = L.load_cr(args.cr)
        if args.records:
            with open(args.records, encoding="utf-8") as fh:
                records = json.load(fh)
        else:
            records = []
        if not isinstance(records, list):
            raise L.ChangeError("records must be a list")
        regen = parse_regenerated(args.regenerated, args.absorbs_folded)
        doc = build_delta(manifest, cr, args.stage, records, regen, args.note, args.produced_by, args.manifest)
        out = os.path.join(args.out_dir, f"change-delta-{args.stage}-{cr['id']}-{doc['produced_at']}.json")
        L.write_new(out, json.dumps(doc, indent=1) + "\n")
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    print(out)


if __name__ == "__main__":
    main()
