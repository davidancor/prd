"""Write a new manifest that stores the count of stage failures for every stage, with no change open.

  python3 seed.py --manifest <change-links.json> --out-dir <plans dir> [--stage-input <stage>.<name>=<value>]...

Runs each stage's check on its baseline copy. Writes one stage report per built stage and
change-links-<project>-<stamp>.json with stage_failures, stage_reports and seeded_from.
fold.py measures the count before a change by itself, so a seed is never required. Use it to see
every count at once.
Exit 1 when a check reports bad input. Nothing is written then.
"""
from __future__ import annotations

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

_SEED_KEYS = ("manifest_path", "stages_path", "prd_root", "out_dir", "stage_inputs")


def _unpack_seed_args(args, options):
    opts = {"stages_path": L.STAGES_PATH, "prd_root": None, "out_dir": None, "stage_inputs": None}
    if len(args) > len(_SEED_KEYS):
        raise TypeError("seed() takes at most 6 positional arguments")
    for key, val in zip(_SEED_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _SEED_KEYS:
            raise TypeError(f"seed() got an unexpected keyword argument {key!r}")
        opts[key] = val
    if "manifest_path" not in opts:
        raise TypeError("seed() missing required argument: 'manifest_path'")
    return opts


def _measure_all_stages(gate, folders):
    counts, drawings, reports, errors = {}, {}, {}, []
    for sid in gate.order:
        measured, err = gate.measure(sid, None, folders)
        if err:
            errors.append(err)
            continue
        counts[sid] = measured["stored"]
        if measured["drawing"]:
            drawings[sid] = measured["drawing"]
        if measured["doc"]["check_id"] not in SC.NO_CHECK:
            reports[sid] = measured["doc"]
    return counts, drawings, reports, errors


def _build_seeded_manifest(manifest, opts, results):
    counts, drawings, reports, gate_inputs = results
    out_dir, manifest_path = opts["out_dir"], opts["manifest_path"]
    new_manifest = copy.deepcopy(manifest)
    stamp = L.utc_stamp()
    new_manifest["stage_failures"] = counts
    if drawings or manifest.get("drawings"):
        new_manifest["drawings"] = {**manifest.get("drawings", {}), **drawings}
    if gate_inputs:
        new_manifest["stage_inputs"] = gate_inputs
    new_manifest["stage_reports"] = save_reports(reports, out_dir, "baseline", stamp) if out_dir else {}
    pinned = new_manifest.setdefault("pinned_files", [])
    for sid, rec in new_manifest["stage_reports"].items():
        pinned.append({"path": rec["path"], "sha256": rec["sha256"], "role": f"stage report, {sid}, seed"})
    new_manifest["produced_at"] = stamp
    new_manifest["produced_by"] = "prd/skills/change/scripts/seed.py"
    new_manifest["seeded_from"] = {"path": os.path.abspath(manifest_path), "sha256": L.sha256_file(manifest_path)}
    return new_manifest


def seed(manifest, *args, **options):
    """Run every stage baseline check and return a seeded manifest copy."""
    opts = _unpack_seed_args(args, options)
    out_dir = opts["out_dir"]
    stale = L.stale_base_issue(manifest, opts["manifest_path"], [out_dir] if out_dir else [])
    if stale:
        raise L.ChangeError("BLOCKED: " + stale[1])
    issues, _ = check(manifest, stages_path=opts["stages_path"])
    if issues:
        raise L.ChangeError("the baseline check does not pass: " + "; ".join(f"{c} {t}" for c, t in issues[:5]))
    gate = Gate(manifest, opts["stages_path"], opts["prd_root"], opts["stage_inputs"])
    try:
        folders = [f for f in (manifest.get("root"), out_dir) if f]
        counts, drawings, reports, errors = _measure_all_stages(gate, folders)
    finally:
        gate.close()
    if errors:
        raise L.ChangeError("BLOCKED: " + "; ".join(errors))
    return _build_seeded_manifest(manifest, opts, (counts, drawings, reports, gate.inputs))


def _print_seeded(out, new_manifest):
    print(out)
    tags = {"not-built": ", not built", "no-file": ", no file"}
    for sid, val in new_manifest["stage_failures"].items():
        note = tags.get(val["check_id"], "")
        extra = f", {val['not_run']} rules did not run" if val.get("not_run") else ""
        print(f"  {sid}: {val['count']} stage failures{note}{extra}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--stage-input", action="append", default=[], metavar="STAGE.NAME=VALUE")
    args = ap.parse_args()
    try:
        manifest = L.load_manifest(args.manifest)
        new_manifest = seed(manifest, args.manifest, out_dir=args.out_dir, stage_inputs=parse_stage_inputs(args.stage_input))
        out = os.path.join(args.out_dir, f"change-links-{new_manifest['project']}-{new_manifest['produced_at']}.json")
        L.write_new(out, json.dumps(new_manifest, indent=1) + "\n")
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    _print_seeded(out, new_manifest)


if __name__ == "__main__":
    main()
