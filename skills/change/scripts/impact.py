"""List the stages a change makes stale, in stage order, with what each one must read.

  python3 impact.py --manifest <change-links.json> [--cr <change-request.json>] [--entry stage,...] [--json] [--rebase OLD=NEW]

A stage is changed when a manifest artifact's bytes differ from its pin, when it has a delta
file for the change request, or when it is named as an entry stage.
A stage is stale when an upstream stage changed or is stale, and the stage has no delta that
pins the current upstream artifacts. Staleness runs down the whole graph.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402

_STATE_KEYS = ("cr", "entry", "rebase", "stages_path")


def _unpack_state_args(args, options):
    opts = {"cr": None, "entry": (), "rebase": None, "stages_path": L.STAGES_PATH}
    if len(args) > len(_STATE_KEYS):
        raise TypeError("compute_state() takes at most 5 positional arguments")
    for key, val in zip(_STATE_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _STATE_KEYS:
            raise TypeError(f"compute_state() got an unexpected keyword argument {key!r}")
        opts[key] = val
    return opts


def _edited_artifacts(manifest, stages, rebase):
    edited = {}
    for sid, stage in stages.items():
        for art in stage["artifacts"]:
            if L.artifact_hash(art, rebase) != art["sha256"]:
                edited.setdefault(sid, []).append(art["path"])
    pinned_edited = [
        p["path"]
        for p in manifest.get("pinned_files", [])
        if not os.path.exists(L.rebased(p["path"], rebase))
        or L.sha256_file(L.rebased(p["path"], rebase)) != p["sha256"]
    ]
    return edited, pinned_edited


def _load_cr_deltas(manifest, cr, rebase):
    deltas = {}
    if cr:
        root = L.rebased(manifest["root"], rebase)
        for path, doc in L.find_deltas(root, cr["id"]):
            deltas.setdefault(doc["stage"], []).append({"path": path, "sha256": L.sha256_file(path), "doc": doc})
    superseded = {sid: [d["path"] for d in ds[:-1]] for sid, ds in deltas.items() if len(ds) > 1}
    latest = {sid: ds[-1:] for sid, ds in deltas.items()}
    return latest, superseded


def _make_current_fn(stages, deltas, rebase):
    def current(sid):
        regen = [g for d in deltas.get(sid, []) for g in d["doc"].get("regenerated", [])]
        replaced = {r for g in regen for r in g.get("replaces", [])}
        arts = [
            {"path": a["path"], "sha256": L.artifact_hash(a, rebase)}
            for a in stages[sid]["artifacts"]
            if a["path"] not in replaced
        ]
        arts += [{"path": g["path"], "sha256": g["sha256"]} for g in regen]
        arts += [{"path": d["path"], "sha256": d["sha256"]} for d in deltas.get(sid, [])]
        return arts
    return current


def _stage_stale_reasons(sid, graph_ctx, state_ctx):
    edges, entry, changed, current = graph_ctx
    deltas, stale = state_ctx
    why = []
    if sid in entry and sid not in deltas:
        why.append("entry stage with no delta yet")
    latest = deltas[sid][-1]["doc"] if sid in deltas else None
    pinned = {(p["path"], p["sha256"]) for p in (latest or {}).get("upstream", [])}
    for up in (a for a, b in edges if b == sid):
        if up in stale:
            why.append(f"upstream {up} is stale")
        elif up in changed:
            missing = [a["path"] for a in current(up) if (a["path"], a["sha256"]) not in pinned]
            if latest is None:
                why.append(f"upstream {up} changed")
            elif missing:
                why.append(f"delta does not pin current {up}: " + ", ".join(os.path.basename(m) for m in missing))
    return why


def _build_briefs(stale, stages, ctx):
    edges, reasons, deltas, current = ctx
    briefs = {}
    for sid in stale:
        ups = [a for a, b in edges if b == sid]
        up_records = [
            r["id"]
            for up in ups
            for d in deltas.get(up, [])
            for r in d["doc"].get("records", [])
        ]
        briefs[sid] = {
            "stage": sid, "skill": stages[sid]["skill"], "reasons": reasons[sid],
            "read": {up: current(up) for up in ups}, "upstream_change_records": up_records,
            "baseline_artifacts": [a["path"] for a in stages[sid]["artifacts"]],
        }
    return briefs


def _collect_stale(order, graph_ctx, deltas):
    stale, reasons = [], {}
    for sid in order:
        why = _stage_stale_reasons(sid, graph_ctx, (deltas, stale))
        if why:
            stale.append(sid)
            reasons[sid] = why
    return stale, reasons


def compute_state(manifest, *args, **options):
    """Compute changed stages, stale stages, reasons, and delta briefs for manifest."""
    opts = _unpack_state_args(args, options)
    cr, rebase, stages_path = opts["cr"], opts["rebase"], opts["stages_path"]
    _, order, edges = L.load_stages(stages_path)
    L.fill_stages(manifest, stages_path)
    stages = {s["id"]: s for s in manifest["stages"]}
    edited, pinned_edited = _edited_artifacts(manifest, stages, rebase)
    deltas, superseded = _load_cr_deltas(manifest, cr, rebase)
    entry = set(opts["entry"]) | set((cr or {}).get("entry_stages", []))
    current = _make_current_fn(stages, deltas, rebase)
    changed = set(edited) | set(deltas)
    stale, reasons = _collect_stale(order, (edges, entry, changed, current), deltas)
    briefs = _build_briefs(stale, stages, (edges, reasons, deltas, current))
    return {
        "order": order, "edges": edges, "edited_in_place": edited, "deltas": deltas,
        "changed": sorted(changed, key=order.index), "stale": stale, "reasons": reasons,
        "briefs": briefs, "current": current, "superseded": superseded, "pinned_edited": pinned_edited,
    }


def _brief_lines(sid, brief):
    lines = [
        f"## Delta brief: {sid}", "", f"Skill: {brief['skill']}.", "",
        "Why it is stale:", "",
    ]
    lines += [f"- {r}" for r in brief["reasons"]] + ["", "Read these upstream files:", ""]
    for up, arts in brief["read"].items():
        lines += [f"- {up}: `{a['path']}`" for a in arts]
    lines += ["", "Baseline artifacts of this stage, read only, never edited:", ""]
    lines += [f"- `{p}`" for p in brief["baseline_artifacts"]]
    if brief["upstream_change_records"]:
        lines += ["", "Upstream change records to carry down: " + ", ".join(brief["upstream_change_records"]) + "."]
    lines += ["", "Write the new records with `scripts/delta.py`. Each record cites its up-links.", ""]
    return lines


def write_briefs(out_dir, cr, st):
    cid = cr["id"] if cr else "no-cr"
    lines = [f"# Change impact, {cid}", ""]
    if cr:
        lines += ["Owner's words:", ""] + [f"> {w['quote']} ({w['date']})" for w in cr.get("words", [])] + [""]
    lines += [
        f"Changed stages: {', '.join(st['changed']) or 'none'}.",
        f"Stale stages, run in this order: {', '.join(st['stale']) or 'none'}.",
        "",
    ]
    for sid in st["stale"]:
        lines += _brief_lines(sid, st["briefs"][sid])
    out = os.path.join(out_dir, f"change-impact-{cid}-{L.utc_stamp()}.md")
    L.write_new(out, "\n".join(lines) + "\n")
    return out


def parse_rebase(s):
    if not s:
        return None
    old, new = s.split("=", 1)
    return (old, new)


def _print_state(st, as_json):
    if as_json:
        out = {
            "changed": st["changed"], "edited_in_place": st["edited_in_place"],
            "stale": st["stale"], "briefs": st["briefs"],
        }
        print(json.dumps(out, indent=1))
        return
    print("changed:", ", ".join(st["changed"]) or "none")
    for sid, paths in st["edited_in_place"].items():
        print(f"  edited in place: {sid}: " + ", ".join(os.path.basename(p) for p in paths))
    print("stale, in stage order:", ", ".join(st["stale"]) or "none")
    for sid in st["stale"]:
        print(f"  {sid}: " + "; ".join(st["reasons"][sid]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr")
    ap.add_argument("--entry", default="")
    ap.add_argument("--rebase")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write-briefs", metavar="DIR", help="write change-impact-<CR>-<stamp>.md with one delta brief per stale stage")
    args = ap.parse_args()
    try:
        manifest = L.load_manifest(args.manifest)
        cr = L.load_cr(args.cr) if args.cr else None
        entry = [e for e in args.entry.split(",") if e]
        st = compute_state(manifest, cr, entry, parse_rebase(args.rebase))
        if args.write_briefs:
            print(write_briefs(args.write_briefs, cr, st))
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    _print_state(st, args.json)


if __name__ == "__main__":
    main()
