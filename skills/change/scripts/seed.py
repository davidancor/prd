"""Write a new manifest that stores the count of stage failures for every stage, with no change open.

  python3 seed.py --manifest <change-links.json> --out-dir <plans dir> [--stage-input <stage>.<name>=<value>]...

Runs each stage's check on its baseline copy. Writes one stage report per built stage and
change-links-<project>-<stamp>.json with stage_failures, stage_reports and seeded_from.
fold.py measures the count before a change by itself, so a seed is never required. Use it to see
every count at once.
Exit 1 when a check reports bad input. Nothing is written then.
"""
import argparse
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
import stage_contract as SC  # noqa: E402
from check import check  # noqa: E402
from fold import parse_stage_inputs  # noqa: E402
from gate import Gate, save_reports  # noqa: E402


def seed(manifest, manifest_path, stages_path=L.STAGES_PATH, prd_root=None, out_dir=None, stage_inputs=None):
    stale = L.stale_base_issue(manifest, manifest_path, [out_dir] if out_dir else [])
    if stale:
        raise SystemExit("BLOCKED: " + stale[1])
    issues, _ = check(manifest, stages_path=stages_path)
    if issues:
        raise SystemExit("the baseline check does not pass: " + "; ".join(f"{c} {t}" for c, t in issues[:5]))
    gate = Gate(manifest, stages_path, prd_root, stage_inputs)
    counts, drawings, reports, errors = {}, {}, {}, []
    try:
        folders = [f for f in (manifest.get("root"), out_dir) if f]
        for sid in gate.order:
            m, err = gate.measure(sid, None, folders)
            if err:
                errors.append(err)
                continue
            counts[sid] = m["stored"]
            if m["drawing"]:
                drawings[sid] = m["drawing"]
            if m["doc"]["check_id"] not in SC.NO_CHECK:
                reports[sid] = m["doc"]
    finally:
        gate.close()
    if errors:
        raise SystemExit("BLOCKED: " + "; ".join(errors))
    new = copy.deepcopy(manifest)
    stamp = L.utc_stamp()
    new["stage_failures"] = counts
    if drawings or manifest.get("drawings"):
        new["drawings"] = {**manifest.get("drawings", {}), **drawings}
    if gate.inputs:
        new["stage_inputs"] = gate.inputs
    new["stage_reports"] = save_reports(reports, out_dir, "baseline", stamp) if out_dir else {}
    pinned = new.setdefault("pinned_files", [])
    for sid, r in new["stage_reports"].items():
        pinned.append({"path": r["path"], "sha256": r["sha256"], "role": f"stage report, {sid}, seed"})
    new["produced_at"] = stamp
    new["produced_by"] = "prd/skills/change/scripts/seed.py"
    new["seeded_from"] = {"path": os.path.abspath(manifest_path), "sha256": L.sha256_file(manifest_path)}
    return new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--stage-input", action="append", default=[], metavar="STAGE.NAME=VALUE")
    args = ap.parse_args()
    m = L.load_manifest(args.manifest)
    new = seed(m, args.manifest, out_dir=args.out_dir, stage_inputs=parse_stage_inputs(args.stage_input))
    out = os.path.join(args.out_dir, f"change-links-{new['project']}-{new['produced_at']}.json")
    L.write_new(out, json.dumps(new, indent=1) + "\n")
    print(out)
    for sid, v in new["stage_failures"].items():
        print(f"  {sid}: {v['count']} stage failures" + ({"not-built": ", not built", "no-file": ", no file"}.get(v["check_id"], ""))
              + (f", {v['not_run']} rules did not run" if v.get("not_run") else ""))


if __name__ == "__main__":
    main()
