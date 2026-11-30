"""List the stages a change makes stale, in stage order, with what each one must read.

  python3 impact.py --manifest <change-links.json> [--cr <change-request.json>] [--entry stage,...] [--json] [--rebase OLD=NEW]

A stage is changed when a manifest artifact's bytes differ from its pin, when it has a delta
file for the change request, or when it is named as an entry stage.
A stage is stale when an upstream stage changed or is stale, and the stage has no delta that
pins the current upstream artifacts. Staleness runs down the whole graph.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402


def compute_state(manifest, cr=None, entry=(), rebase=None, stages_path=L.STAGES_PATH):
    _, order, edges = L.load_stages(stages_path)
    L.fill_stages(manifest, stages_path)
    stages = {s["id"]: s for s in manifest["stages"]}
    edited = {}
    for sid, s in stages.items():
        for a in s["artifacts"]:
            if L.artifact_hash(a, rebase) != a["sha256"]:
                edited.setdefault(sid, []).append(a["path"])

    pinned_edited = [p["path"] for p in manifest.get("pinned_files", [])
                     if not os.path.exists(L.rebased(p["path"], rebase))
                     or L.sha256_file(L.rebased(p["path"], rebase)) != p["sha256"]]

    deltas = {}
    if cr:
        root = L.rebased(manifest["root"], rebase)
        for p, d in L.find_deltas(root, cr["id"]):
            deltas.setdefault(d["stage"], []).append({"path": p, "sha256": L.sha256_file(p), "doc": d})
    # The newest delta of a stage is the stage's answer to the change. Earlier ones are history.
    superseded = {sid: [d["path"] for d in ds[:-1]] for sid, ds in deltas.items() if len(ds) > 1}
    deltas = {sid: ds[-1:] for sid, ds in deltas.items()}
    entry = set(entry) | set((cr or {}).get("entry_stages", []))

    def current(sid):
        regen = [g for d in deltas.get(sid, []) for g in d["doc"].get("regenerated", [])]
        replaced = {r for g in regen for r in g.get("replaces", [])}
        arts = [{"path": a["path"], "sha256": L.artifact_hash(a, rebase)} for a in stages[sid]["artifacts"]
                if a["path"] not in replaced]
        arts += [{"path": g["path"], "sha256": g["sha256"]} for g in regen]
        arts += [{"path": d["path"], "sha256": d["sha256"]} for d in deltas.get(sid, [])]
        return arts

    changed = set(edited) | set(deltas)
    stale, reasons = [], {}
    for sid in order:
        why = []
        if sid in entry and sid not in deltas:
            why.append("entry stage with no delta yet")
        ups = [a for a, b in edges if b == sid]
        latest = deltas[sid][-1]["doc"] if sid in deltas else None
        pinned = {(p["path"], p["sha256"]) for p in (latest or {}).get("upstream", [])}
        for u in ups:
            if u in stale:
                why.append(f"upstream {u} is stale")
            elif u in changed:
                missing = [a["path"] for a in current(u) if (a["path"], a["sha256"]) not in pinned]
                if latest is None:
                    why.append(f"upstream {u} changed")
                elif missing:
                    why.append(f"delta does not pin current {u}: " + ", ".join(os.path.basename(m) for m in missing))
        if why:
            stale.append(sid)
            reasons[sid] = why

    briefs = {}
    for sid in stale:
        ups = [a for a, b in edges if b == sid]
        up_records = []
        for u in ups:
            for d in deltas.get(u, []):
                up_records += [r["id"] for r in d["doc"].get("records", [])]
        briefs[sid] = {"stage": sid, "skill": stages[sid]["skill"], "reasons": reasons[sid],
                       "read": {u: current(u) for u in ups}, "upstream_change_records": up_records,
                       "baseline_artifacts": [a["path"] for a in stages[sid]["artifacts"]]}
    return {"order": order, "edges": edges, "edited_in_place": edited, "deltas": deltas,
            "changed": sorted(changed, key=order.index), "stale": stale, "reasons": reasons,
            "briefs": briefs, "current": current, "superseded": superseded,
            "pinned_edited": pinned_edited}


def write_briefs(out_dir, cr, st):
    cid = cr["id"] if cr else "no-cr"
    lines = [f"# Change impact, {cid}", ""]
    if cr:
        lines += ["David's words:", ""] + [f"> {w['quote']} ({w['date']})" for w in cr.get("words", [])] + [""]
    lines += [f"Changed stages: {', '.join(st['changed']) or 'none'}.",
              f"Stale stages, run in this order: {', '.join(st['stale']) or 'none'}.", ""]
    for sid in st["stale"]:
        b = st["briefs"][sid]
        lines += [f"## Delta brief: {sid}", "", f"Skill: {b['skill']}.", "",
                  "Why it is stale:", ""] + [f"- {r}" for r in b["reasons"]] + ["", "Read these upstream files:", ""]
        for u, arts in b["read"].items():
            lines += [f"- {u}: `{a['path']}`" for a in arts]
        lines += ["", "Baseline artifacts of this stage, read only, never edited:", ""]
        lines += [f"- `{p}`" for p in b["baseline_artifacts"]]
        if b["upstream_change_records"]:
            lines += ["", "Upstream change records to carry down: " + ", ".join(b["upstream_change_records"]) + "."]
        lines += ["", "Write the new records with `scripts/delta.py`. Each record cites its up-links.", ""]
    out = os.path.join(out_dir, f"change-impact-{cid}-{L.utc_stamp()}.md")
    L.write_new(out, "\n".join(lines) + "\n")
    return out


def parse_rebase(s):
    if not s:
        return None
    old, new = s.split("=", 1)
    return (old, new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr")
    ap.add_argument("--entry", default="")
    ap.add_argument("--rebase")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write-briefs", metavar="DIR", help="write change-impact-<CR>-<stamp>.md with one delta brief per stale stage")
    args = ap.parse_args()
    m = L.load_manifest(args.manifest)
    cr = L.load_cr(args.cr) if args.cr else None
    entry = [e for e in args.entry.split(",") if e]
    st = compute_state(m, cr, entry, parse_rebase(args.rebase))
    out = {"changed": st["changed"], "edited_in_place": st["edited_in_place"], "stale": st["stale"],
           "briefs": st["briefs"]}
    if args.write_briefs:
        print(write_briefs(args.write_briefs, cr, st))
    if args.json:
        print(json.dumps(out, indent=1))
        return
    print("changed:", ", ".join(st["changed"]) or "none")
    for sid, paths in st["edited_in_place"].items():
        print(f"  edited in place: {sid}: " + ", ".join(os.path.basename(p) for p in paths))
    print("stale, in stage order:", ", ".join(st["stale"]) or "none")
    for sid in st["stale"]:
        print(f"  {sid}: " + "; ".join(st["reasons"][sid]))


if __name__ == "__main__":
    main()
