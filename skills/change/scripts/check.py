"""Gate for a change run. Exit 0 PASS, exit 1 ISSUES.

  python3 check.py --manifest <change-links.json> [--cr <change-request.json>] [--rebase OLD=NEW]

Without --cr it checks the baseline: no stage artifact edited, no stage stale, every link
verified, inferred or a declared exception.
With --cr it also checks the change:
  P1  no baseline artifact edited in place
  P2  every delta pins the current hash of each upstream artifact it read
  P3  no stage left stale
  T1  every record has up-links, and each resolves to the change request or an ID in an upstream stage
  T2  every record reaches the change request by its up-links
  T3  every record reaches a slice-plans record through the records that cite it
  T4  each slice-plans record names a slice the handoff defines, and its plan file exists
  T5  an added ID is new to its stage, a revised or retired ID exists in it. A revise or retire whose merge
      target strips a prefix is judged by the element it lands on, in the list of that target
  T6  record IDs are unique across the change
  T7  every record added at a stage named in stages.json must_be_cited_by is cited by a record
      of the named stage
  T8  a revise record, or an upsert add that replaces an element, holds every key of the element
      it replaces. Checked only where stages.json merge_targets names the target
  C1  the change request is not already folded into this manifest
  C2  this manifest is the newest change-links manifest of its project, so the change does not fork the chain
Also with or without --cr: P1 covers the files fold.py pinned, such as the change report and index.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state, parse_rebase  # noqa: E402


def first_data_target(targets, docs, rid):
    """The (target, artifact name) of a record that merge.py writes first, or None when it lands in stage-effects.json."""
    from merge import targets_for
    hits = targets_for(targets, docs, rid)
    return hits[0] if hits and not hits[0][0].get("effects") else None


def prefixed_element(manifest, sdoc, sid, rid, merged, stages_path):
    """T5. True when a record whose merge target strips a prefix names an element that is in the target's list.

    Such a target holds its elements under the IDs of another stage or of another list, so the record ID carries a
    prefix and the element does not. The element is looked up in the list of that target only, because another list
    of the stage may hold the same ID. None for any other record, and for a target that is not a list of elements:
    T5 then reads the record ID alone.
    """
    from merge import merge, element_id, find
    targets = sdoc.get("merge_targets", {}).get(sid)
    if not targets:
        return None
    if sid not in merged:
        merged[sid] = merge(manifest, sid, None, stages_path=stages_path)[0]
    hit = first_data_target(targets, merged[sid], rid)
    if not hit:
        return None
    t, name = hit
    pre = t.get("strip_prefix", "")
    if not pre or not rid.startswith(pre) or t.get("mode") in ("set_field", "list_item") or t.get("value_key"):
        return None
    try:
        lst = L.json_pointer(merged[sid][name], t["pointer"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if not isinstance(lst, list):
        return None
    return find(lst, t.get("id_key", "id"), element_id(t, rid)) is not None


def whole_record_issues(manifest, records, where, sdoc, stages_path):
    """T8. A revise replaces the whole element, so its body must keep every key the element has now."""
    from merge import merge, element_id, find
    out, merged = [], {}
    for rid, r in records.items():
        sid = where[rid]
        targets = sdoc.get("merge_targets", {}).get(sid)
        if not targets:
            continue
        if sid not in merged:
            merged[sid] = merge(manifest, sid, None, stages_path=stages_path)[0]
        docs = merged[sid]
        hit = first_data_target(targets, docs, rid)
        if not hit:
            continue
        t, name = hit
        act = r.get("action", "add")
        if act == "retire" or (act == "add" and t.get("mode") != "upsert"):
            continue
        key = t.get("id_key", "id")
        lst = L.json_pointer(docs[name], t["pointer"])
        idx = find(lst, key, element_id(t, rid))
        if idx is None:
            continue
        missing = sorted(set(lst[idx]) - set(r.get("body", {})) - {key})
        if missing:
            out.append(("T8", f"{sid} {rid} body drops {len(missing)} keys of the element it replaces: "
                              + ", ".join(missing[:8]) + (" ..." if len(missing) > 8 else "")))
    return out


def check(manifest, cr=None, rebase=None, stages_path=L.STAGES_PATH, manifest_path=None):
    issues = []
    if cr and manifest_path:
        stale = L.stale_base_issue(manifest, manifest_path)
        if stale:
            return [stale], compute_state(manifest, None, rebase=rebase, stages_path=stages_path)
    if cr and cr["id"] in {c["id"] for c in manifest.get("closed_changes", [])}:
        return [("C1", f"{cr['id']} is already folded into this manifest. Check it against the manifest it was folded from.")], \
            compute_state(manifest, None, rebase=rebase, stages_path=stages_path)
    st = compute_state(manifest, cr, rebase=rebase, stages_path=stages_path)
    for sid, paths in st["edited_in_place"].items():
        issues.append(("P1", f"{sid} artifact edited in place: " + ", ".join(os.path.basename(p) for p in paths)))
    for p in st["pinned_edited"]:
        issues.append(("P1", f"pinned file edited or missing: {os.path.basename(p)}"))
    for l in manifest["links"]:
        if l["status"] not in ("verified", "inferred", "exception"):
            issues.append(("B1", f"link {l['from']} -> {l['to']} status {l['status']}"))
    if manifest.get("errors"):
        issues.append(("B2", f"manifest carries {len(manifest['errors'])} baseline errors"))
    if not cr:
        for sid in st["stale"]:
            issues.append(("P3", f"{sid} stale: " + "; ".join(st["reasons"][sid])))
        return issues, st

    order, edges, deltas = st["order"], st["edges"], st["deltas"]
    stages = {s["id"]: s for s in manifest["stages"]}
    for sid, ds in deltas.items():
        for d in ds:
            for p in d["doc"].get("upstream", []):
                if os.path.exists(L.rebased(p["path"], rebase)):
                    live = None
                    for a in stages.get(p.get("stage", ""), {}).get("artifacts", []):
                        if a["path"] == p["path"]:
                            live = L.artifact_hash(a, rebase)
                    if live is None:
                        live = L.sha256_file(L.rebased(p["path"], rebase))
                    if live != p["sha256"]:
                        issues.append(("P2", f"{os.path.basename(d['path'])} pins an old hash of {os.path.basename(p['path'])}"))
                else:
                    issues.append(("P2", f"{os.path.basename(d['path'])} pins a missing file {p['path']}"))
    regen_ids = {}
    for sid, ds in deltas.items():
        for d in ds:
            for g in d["doc"].get("regenerated", []):
                gp = L.rebased(g["path"], rebase)
                if not os.path.exists(gp) or L.sha256_file(gp) != g["sha256"]:
                    issues.append(("P2", f"regenerated {os.path.basename(g['path'])} changed after its delta"))
                    continue
                regen_ids.setdefault(sid, set()).update(L.stage_ids({"path": g["path"]}, rebase))
    for sid in st["stale"]:
        issues.append(("P3", f"{sid} stale: " + "; ".join(st["reasons"][sid])))

    sdoc = json.load(open(stages_path))
    base_ids = {sid: set().union(*[L.stage_ids(a, rebase) for a in s["artifacts"]]) for sid, s in stages.items()}
    records, where = {}, {}
    for sid in order:
        for d in deltas.get(sid, []):
            for r in d["doc"].get("records", []):
                if r["id"] in records:
                    issues.append(("T6", f"record {r['id']} appears twice"))
                records[r["id"]] = r
                where[r["id"]] = sid
    delta_ids = {sid: {rid for rid, s in where.items() if s == sid} | regen_ids.get(sid, set()) for sid in order}

    t5_merged = {}
    for rid, r in records.items():
        sid = where[rid]
        act = r.get("action", "add")
        if act == "add" and rid in base_ids[sid]:
            issues.append(("T5", f"{sid} {rid} is added but already exists in the stage"))
        # An add of a prefixed record whose element exists is refused by merge.py, which knows every target form.
        if act in ("revise", "retire") and rid not in base_ids[sid] and not prefixed_element(
                manifest, sdoc, sid, rid, t5_merged, stages_path):
            issues.append(("T5", f"{sid} {rid} is {act}d but the stage has no such ID"))
        up = r.get("up", [])
        if not up:
            issues.append(("T1", f"{sid} {rid} has no up-links"))
        anc = L.ancestors(edges, sid)
        for u in up:
            if u == cr["id"]:
                continue
            ok = any(u in base_ids[a] or u in delta_ids[a] for a in anc)
            if not ok:
                issues.append(("T1", f"{sid} {rid} up-link {u} is in no upstream stage"))

    reach_cr = {}

    def reaches_cr(rid, seen=()):
        if rid in reach_cr:
            return reach_cr[rid]
        r = records[rid]
        ok = cr["id"] in r.get("up", []) or any(
            u in records and u not in seen and reaches_cr(u, seen + (rid,)) for u in r.get("up", []))
        reach_cr[rid] = ok
        return ok

    cited_by = {}
    for rid, r in records.items():
        for u in r.get("up", []):
            cited_by.setdefault(u, set()).add(rid)

    reach_slice = {}

    def reaches_slice(rid, seen=()):
        if rid in reach_slice:
            return reach_slice[rid]
        ok = where[rid] == L.SLICE_STAGE or any(
            c not in seen and reaches_slice(c, seen + (rid,)) for c in cited_by.get(rid, ()))
        reach_slice[rid] = ok
        return ok

    handoff_ids = base_ids.get("architecture-handoff", set()) | delta_ids.get("architecture-handoff", set())
    for rid, r in records.items():
        sid = where[rid]
        if not reaches_cr(rid):
            issues.append(("T2", f"{sid} {rid} does not reach {cr['id']} by its up-links"))
        if not reaches_slice(rid):
            issues.append(("T3", f"{sid} {rid} reaches no slice plan"))
        if sid == L.SLICE_STAGE:
            if r.get("slice") not in handoff_ids:
                issues.append(("T4", f"{rid} names slice {r.get('slice')}, which the handoff does not define"))
            pp = r.get("plan_path")
            if not pp or not os.path.exists(L.rebased(pp, rebase)):
                issues.append(("T4", f"{rid} plan file missing: {pp}"))
            elif not r.get("plan_sha256"):
                issues.append(("T4", f"{rid} has no plan_sha256. Write slice plan deltas with delta.py."))
            elif L.sha256_file(L.rebased(pp, rebase)) != r["plan_sha256"]:
                issues.append(("T4", f"{rid} plan file edited after its delta: {os.path.basename(pp)}"))
    for stage, rule in sdoc.get("must_be_cited_by", {}).items():
        citer, pattern = rule["by"], re.compile(rule.get("ids", ".*"))
        citing = {u for rid, r in records.items() if where[rid] == citer for u in r.get("up", [])}
        for rid, r in records.items():
            if where[rid] == stage and r.get("action", "add") == "add" and pattern.match(rid) and rid not in citing:
                issues.append(("T7", f"{stage} {rid} is cited by no {citer} record"))
    issues += whole_record_issues(manifest, records, where, sdoc, stages_path)
    for e in cr.get("entry_stages", []):
        if e not in deltas:
            issues.append(("P3", f"entry stage {e} has no delta"))
    return issues, st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr")
    ap.add_argument("--rebase")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    m = L.load_manifest(args.manifest)
    cr = L.load_cr(args.cr) if args.cr else None
    issues, st = check(m, cr, parse_rebase(args.rebase), manifest_path=args.manifest)
    n_rec = sum(len(d["doc"].get("records", [])) for ds in st["deltas"].values() for d in ds)
    summary = {"verdict": "ISSUES" if issues else "PASS", "issues": [{"check": c, "detail": t} for c, t in issues],
               "stages": len(m["stages"]), "links": len(m["links"]),
               "link_status": {s: sum(l["status"] == s for l in m["links"]) for s in ("verified", "inferred", "exception")},
               "exceptions": len(m.get("exceptions", [])), "stale": st["stale"], "changed": st["changed"],
               "delta_files": sum(len(v) for v in st["deltas"].values()), "change_records": n_rec}
    if args.json:
        print(json.dumps(summary, indent=1))
    else:
        print(summary["verdict"], f"stages {summary['stages']}, links {summary['links']} {summary['link_status']}, "
              f"exceptions {summary['exceptions']}, delta files {summary['delta_files']}, records {n_rec}")
        print("changed:", ", ".join(st["changed"]) or "none", "| stale:", ", ".join(st["stale"]) or "none")
        for c, t in issues:
            print(c, t)
    sys.exit(1 if issues else 0)


if __name__ == "__main__":
    main()
