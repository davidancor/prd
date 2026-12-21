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
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state  # noqa: E402


def parse_regenerated(values, absorbs_folded=False):
    out = []
    for v in values:
        new, _, old = v.partition("=")
        if not os.path.exists(new):
            raise SystemExit(f"regenerated file {new} does not exist")
        out.append({"path": os.path.abspath(new), "sha256": L.sha256_file(new), "kind": "regenerated",
                    "replaces": [os.path.abspath(o) for o in old.split(",") if o]}
                   | ({"absorbs_folded": True} if absorbs_folded else {}))
    return out


def build_delta(manifest, cr, stage, records, regenerated=(), note="", produced_by="prd:change",
                manifest_path=None, stages_path=L.STAGES_PATH, stamp=None):
    _, order, edges = L.load_stages(stages_path)
    if stage not in order:
        raise SystemExit(f"unknown stage {stage}")
    if not records and not regenerated:
        raise SystemExit("a delta needs records, a regenerated artifact, or both")
    L.fill_stages(manifest, stages_path)
    stage_arts = {s["id"]: s["artifacts"] for s in manifest["stages"]}
    known = {a["path"] for a in stage_arts[stage]}
    for g in regenerated:
        for r in g["replaces"]:
            if r not in known:
                raise SystemExit(f"{r} is not an artifact of stage {stage}")
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            raise SystemExit(f"record {i} is not an object")
        bad = L.action_problem(r)
        if bad:
            raise SystemExit(bad)
        if r.get("plan_path"):
            if not os.path.exists(r["plan_path"]):
                raise SystemExit(f"{r.get('id')}: plan file {r['plan_path']} does not exist. Write it first.")
            r["plan_sha256"] = L.sha256_file(r["plan_path"])
    st = compute_state(manifest, cr, stages_path=stages_path)
    ups = [a for a, b in edges if b == stage]
    for u in ups:
        if u in st["stale"]:
            raise SystemExit(f"BLOCKED: upstream stage {u} is stale. Run it first.")
    upstream = []
    for u in ups:
        for a in st["current"](u):
            pages = next((b.get("pages") for b in stage_arts[u] if b["path"] == a["path"]), None)
            upstream.append({"stage": u, "path": a["path"], "sha256": a["sha256"], **({"pages": pages} if pages else {})})
    doc = {"_schema": L.DELTA_SCHEMA, "cr": cr["id"], "stage": stage, "produced_at": stamp or L.utc_stamp(),
           "produced_by": produced_by, "upstream": upstream, "note": note, "records": list(records)}
    if manifest_path:
        doc["baseline_manifest"] = os.path.abspath(manifest_path)
    if regenerated:
        doc["regenerated"] = list(regenerated)
    return doc


def main():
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
    args = ap.parse_args()
    m = L.load_manifest(args.manifest)
    cr = L.load_cr(args.cr)
    records = json.load(open(args.records)) if args.records else []
    if not isinstance(records, list):
        raise SystemExit("records must be a list")
    doc = build_delta(m, cr, args.stage, records, parse_regenerated(args.regenerated, args.absorbs_folded), args.note,
                      args.produced_by, args.manifest)
    out = os.path.join(args.out_dir, f"change-delta-{args.stage}-{cr['id']}-{doc['produced_at']}.json")
    L.write_new(out, json.dumps(doc, indent=1) + "\n")
    print(out)


if __name__ == "__main__":
    main()
