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
Writes change-links-<project>-<stamp>.json:
- each changed stage lists its newest delta file as an artifact, with its hash,
- the change request and every --pin file are pinned, so a later edit fails P1,
- the change is listed under closed_changes, with the stage reports it passed,
- stage_failures holds the new count of each checked stage, drawings the drawing of each drawn stage.
The old manifest stays as it is.
"""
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


def fold(manifest, manifest_path, cr, cr_path, pins, stages_path=L.STAGES_PATH, prd_root=None, out_dir=None,
         stage_inputs=None):
    stale = L.stale_base_issue(manifest, manifest_path, [out_dir] if out_dir else [])
    if stale:
        return None, [stale]
    issues, st = check(manifest, cr, stages_path=stages_path)
    if issues:
        return None, issues
    gate = Gate(manifest, stages_path, prd_root, stage_inputs)
    try:
        folders = [f for f in (manifest.get("root"), out_dir) if f]
        issues, counts, drawings, reports = gate.run(cr, set(st["deltas"]), folders)
    finally:
        gate.close()
    if issues:
        return None, issues
    new = copy.deepcopy(manifest)
    stages = {s["id"]: s for s in new["stages"]}
    folded = []
    for sid, ds in st["deltas"].items():
        d = ds[-1]
        regen = d["doc"].get("regenerated", [])
        replaced = {r for g in regen for r in g.get("replaces", [])}
        stages[sid]["artifacts"] = [a for a in stages[sid]["artifacts"] if a["path"] not in replaced]
        for g in regen:
            stages[sid]["artifacts"].append({"path": g["path"], "sha256": g["sha256"], "kind": "regenerated",
                                             "cr": cr["id"], "replaces": g.get("replaces", [])}
                                            | ({"absorbs_folded": True} if g.get("absorbs_folded") else {}))
        stages[sid]["artifacts"].append({"path": d["path"], "sha256": d["sha256"], "kind": "delta", "cr": cr["id"]})
        folded.append(d["path"])
    for l in new["links"]:
        l["pin"] = [{k: a[k] for k in ("path", "sha256", "pages") if k in a} for a in stages[l["from"]]["artifacts"]]
    stamp = L.utc_stamp()
    new["stage_failures"] = {**manifest.get("stage_failures", {}), **counts}
    if drawings or manifest.get("drawings"):
        new["drawings"] = {**manifest.get("drawings", {}), **drawings}
    if gate.inputs:
        new["stage_inputs"] = gate.inputs
    saved = save_reports(reports, out_dir, cr["id"], stamp) if out_dir else {}
    pinned = new.setdefault("pinned_files", [])
    for sid, r in saved.items():
        pinned.append({"path": r["path"], "sha256": r["sha256"], "role": f"stage report, {sid}", "cr": cr["id"]})
    for p, role in [(cr_path, "change request")] + [(p, "pinned by fold") for p in pins]:
        pinned.append({"path": os.path.abspath(p), "sha256": L.sha256_file(p), "role": role, "cr": cr["id"]})
    new.setdefault("closed_changes", []).append({
        "id": cr["id"], "request": {"path": os.path.abspath(cr_path), "sha256": L.sha256_file(cr_path)},
        "deltas": folded, "superseded": [p for ps in st["superseded"].values() for p in ps], "folded_at": stamp,
        "stage_reports": saved})
    new["produced_at"] = stamp
    new["produced_by"] = "prd/skills/change/scripts/fold.py"
    new["folded_from"] = {"path": os.path.abspath(manifest_path), "sha256": L.sha256_file(manifest_path)}
    return new, []


@contextlib.contextmanager
def project_lock(out_dir, project):
    """One fold at a time publishes for a project. A platform with no fcntl, such as Windows, takes no lock."""
    with open(os.path.join(out_dir, f".change-links-{project}.lock"), "w") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def parse_stage_inputs(values):
    out = {}
    for v in values:
        key, sep, value = v.partition("=")
        stage, dot, name = key.partition(".")
        if not sep or not dot or not stage or not name:
            raise SystemExit(f"--stage-input wants <stage>.<name>=<value>, got {v}")
        out.setdefault(stage, {})[name] = value
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--pin", action="append", default=[])
    ap.add_argument("--stage-input", action="append", default=[], metavar="STAGE.NAME=VALUE")
    args = ap.parse_args()
    for p in args.pin:
        if not os.path.exists(p):
            raise SystemExit(f"--pin file {p} does not exist")
    m = L.load_manifest(args.manifest)
    cr = L.load_cr(args.cr)
    new, issues = fold(m, args.manifest, cr, args.cr, args.pin, out_dir=args.out_dir,
                       stage_inputs=parse_stage_inputs(args.stage_input))
    if issues:
        gate = any(c.startswith("G") for c, _ in issues)
        why = "the base manifest is stale." if issues[0][0] == "C2" else \
            "a stage check refuses the fold." if gate else "check.py does not pass."
        print("BLOCKED: " + why + " Nothing folded.")
        for c, t in issues:
            print(c, t)
        sys.exit(1)
    out = os.path.join(args.out_dir, f"change-links-{new['project']}-{new['produced_at']}.json")
    with project_lock(args.out_dir, new["project"]):
        stale = L.stale_base_issue(m, args.manifest, [args.out_dir])
        if stale:
            print("BLOCKED: the base manifest is stale. Nothing folded.")
            print(*stale)
            sys.exit(1)
        L.write_new(out, json.dumps(new, indent=1) + "\n")
    print(out)
    print(f"folded {cr['id']}: {len(new['closed_changes'][-1]['deltas'])} delta files, {len(args.pin) + 1} files pinned")
    print("stage failures: " + ", ".join(f"{s} {v['count']}" for s, v in new["stage_failures"].items()))


if __name__ == "__main__":
    main()
