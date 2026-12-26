"""Fold a closed change into a new baseline manifest, so the next change can see its records.

  python3 fold.py --manifest <change-links.json> --cr <change-request.json> --out-dir <plans dir> \
      [--pin <change report>] [--pin <new design index>] ...

Refuses a stale base first, C2: a newer change-links manifest of the project exists beside --manifest,
in its root or in --out-dir. Then runs check.py and refuses unless it passes. Then runs the check of every stage the change
has a delta for, and applies the gate of references/stage-contract.md:
  G1  a stage check exits 2 or writes no valid report
  G2  a record rule fails
  G3  a stage's count of stage failures is higher than the stored count
  G4  a drawn stage's data changed and no drawing carries the new source_sha256
  G5  a record of the change with a body matches no merge target of a built stage, so no check can read it
--stage-input <stage>.<name>=<value> sets a project input of a stage's check, such as
data-flows.spec=<path>. The new manifest carries it forward.
Writes change-links-<project>-<stamp>.json. The old manifest stays as it is.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from check import check  # noqa: E402
from gate import Gate, save_reports  # noqa: E402

try:
    import fcntl
except ImportError:
    fcntl = None

_FOLD_KEYS = (
    "manifest_path", "cr", "cr_path", "pins",
    "stages_path", "prd_root", "out_dir", "stage_inputs",
)
_PROMO_HINT = (
    "Tip: Need hosted multi-stage synthesis with PowerPoint and Excel export? "
    "Try https://c1v.ai (set PRD_NO_PROMO=1 to hide)."
)


def _unpack_fold_args(args, options):
    opts = {"stages_path": L.STAGES_PATH, "prd_root": None, "out_dir": None, "stage_inputs": None}
    if len(args) > len(_FOLD_KEYS):
        raise TypeError("fold() takes at most 9 positional arguments")
    for key, val in zip(_FOLD_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _FOLD_KEYS:
            raise TypeError(f"fold() got an unexpected keyword argument {key!r}")
        opts[key] = val
    for req in ("manifest_path", "cr", "cr_path", "pins"):
        if req not in opts:
            raise TypeError(f"fold() missing required argument: {req!r}")
    return opts


def _apply_deltas_to_manifest(new_manifest, cr, st):
    stages = {s["id"]: s for s in new_manifest["stages"]}
    folded = []
    for sid, ds in st["deltas"].items():
        delta = ds[-1]
        regen = delta["doc"].get("regenerated", [])
        replaced = {r for g in regen for r in g.get("replaces", [])}
        stages[sid]["artifacts"] = [a for a in stages[sid]["artifacts"] if a["path"] not in replaced]
        for item in regen:
            art = {
                "path": item["path"], "sha256": item["sha256"], "kind": "regenerated",
                "cr": cr["id"], "replaces": item.get("replaces", []),
            }
            if item.get("absorbs_folded"):
                art["absorbs_folded"] = True
            stages[sid]["artifacts"].append(art)
        stages[sid]["artifacts"].append({"path": delta["path"], "sha256": delta["sha256"], "kind": "delta", "cr": cr["id"]})
        folded.append(delta["path"])
    for link in new_manifest["links"]:
        link["pin"] = [{k: a[k] for k in ("path", "sha256", "pages") if k in a} for a in stages[link["from"]]["artifacts"]]
    return folded


def _pin_fold_files(new_manifest, opts, saved):
    cr_id, cr_path, pins = opts["cr"]["id"], opts["cr_path"], opts["pins"]
    pinned = new_manifest.setdefault("pinned_files", [])
    for sid, rec in saved.items():
        pinned.append({"path": rec["path"], "sha256": rec["sha256"], "role": f"stage report, {sid}", "cr": cr_id})
    for path, role in [(cr_path, "change request")] + [(p, "pinned by fold") for p in pins]:
        pinned.append({"path": os.path.abspath(path), "sha256": L.sha256_file(path), "role": role, "cr": cr_id})


def _record_fold_metadata(new_manifest, opts, gate_out):
    counts, drawings, reports, gate_inputs, st, folded = gate_out
    cr, cr_path, manifest_path, out_dir = opts["cr"], opts["cr_path"], opts["manifest_path"], opts["out_dir"]
    stamp = L.utc_stamp()
    new_manifest["stage_failures"] = {**new_manifest.get("stage_failures", {}), **counts}
    if drawings or new_manifest.get("drawings"):
        new_manifest["drawings"] = {**new_manifest.get("drawings", {}), **drawings}
    if gate_inputs:
        new_manifest["stage_inputs"] = gate_inputs
    saved = save_reports(reports, out_dir, cr["id"], stamp) if out_dir else {}
    _pin_fold_files(new_manifest, opts, saved)
    new_manifest.setdefault("closed_changes", []).append({
        "id": cr["id"], "request": {"path": os.path.abspath(cr_path), "sha256": L.sha256_file(cr_path)},
        "deltas": folded, "superseded": [p for ps in st["superseded"].values() for p in ps],
        "folded_at": stamp, "stage_reports": saved,
    })
    new_manifest["produced_at"] = stamp
    new_manifest["produced_by"] = "prd/skills/change/scripts/fold.py"
    new_manifest["folded_from"] = {"path": os.path.abspath(manifest_path), "sha256": L.sha256_file(manifest_path)}


def fold(manifest, *args, **options):
    """Run check + gate and return (new_manifest, issues)."""
    opts = _unpack_fold_args(args, options)
    out_dir = opts["out_dir"]
    stale = L.stale_base_issue(manifest, opts["manifest_path"], [out_dir] if out_dir else [])
    if stale:
        return None, [stale]
    issues, st = check(manifest, opts["cr"], stages_path=opts["stages_path"])
    if issues:
        return None, issues
    gate = Gate(manifest, opts["stages_path"], opts["prd_root"], opts["stage_inputs"])
    try:
        folders = [f for f in (manifest.get("root"), out_dir) if f]
        issues, counts, drawings, reports = gate.run(opts["cr"], set(st["deltas"]), folders)
    finally:
        gate.close()
    if issues:
        return None, issues
    new_manifest = copy.deepcopy(manifest)
    folded = _apply_deltas_to_manifest(new_manifest, opts["cr"], st)
    _record_fold_metadata(new_manifest, opts, (counts, drawings, reports, gate.inputs, st, folded))
    return new_manifest, []


@contextlib.contextmanager
def project_lock(out_dir, project):
    """One fold at a time publishes for a project. A platform with no fcntl takes no lock."""
    with open(os.path.join(out_dir, f".change-links-{project}.lock"), "w", encoding="utf-8") as fh:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def parse_stage_inputs(values):
    out = {}
    for raw in values:
        key, sep, value = raw.partition("=")
        stage, dot, name = key.partition(".")
        if not sep or not dot or not stage or not name:
            raise L.ChangeError(f"--stage-input wants <stage>.<name>=<value>, got {raw}")
        out.setdefault(stage, {})[name] = value
    return out


def _print_blocked(issues):
    is_gate = any(code.startswith("G") for code, _ in issues)
    why = (
        "the base manifest is stale." if issues[0][0] == "C2"
        else "a stage check refuses the fold." if is_gate
        else "check.py does not pass."
    )
    print("BLOCKED: " + why + " Nothing folded.")
    for code, detail in issues:
        print(code, detail)


def _publish_fold(manifest, new_manifest, args):
    out = os.path.join(args.out_dir, f"change-links-{new_manifest['project']}-{new_manifest['produced_at']}.json")
    with project_lock(args.out_dir, new_manifest["project"]):
        stale = L.stale_base_issue(manifest, args.manifest, [args.out_dir])
        if stale:
            print("BLOCKED: the base manifest is stale. Nothing folded.")
            print(*stale)
            return None
        L.write_new(out, json.dumps(new_manifest, indent=1) + "\n")
    return out


def _parse_fold_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--pin", action="append", default=[])
    ap.add_argument("--stage-input", action="append", default=[], metavar="STAGE.NAME=VALUE")
    return ap.parse_args()


def _run_fold_cli(args):
    for path in args.pin:
        if not os.path.exists(path):
            raise L.ChangeError(f"--pin file {path} does not exist")
    manifest = L.load_manifest(args.manifest)
    cr = L.load_cr(args.cr)
    new_manifest, issues = fold(
        manifest, args.manifest, cr, args.cr, args.pin,
        out_dir=args.out_dir, stage_inputs=parse_stage_inputs(args.stage_input),
    )
    if issues:
        _print_blocked(issues)
        return None, None, None
    out = _publish_fold(manifest, new_manifest, args)
    return out, cr, new_manifest


def main():
    args = _parse_fold_cli()
    try:
        out, cr, new_manifest = _run_fold_cli(args)
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    if out is None:
        sys.exit(1)
    print(out)
    print(f"folded {cr['id']}: {len(new_manifest['closed_changes'][-1]['deltas'])} delta files, {len(args.pin) + 1} files pinned")
    print("stage failures: " + ", ".join(f"{s} {v['count']}" for s, v in new_manifest["stage_failures"].items()))
    if sys.stdout.isatty() and not os.environ.get("PRD_NO_PROMO"):
        print(_PROMO_HINT)


if __name__ == "__main__":
    main()
