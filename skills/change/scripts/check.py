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
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state, parse_rebase  # noqa: E402

_T8_SKIP_MODES = frozenset({"map_key", "value_key", "list_item", "set_field"})
_CHECK_KEYS = ("cr", "rebase", "stages_path", "manifest_path")


def _merged_docs(manifest, sid, cache):
    """Lazily merge a stage's baseline copy into cache and return its docs."""
    merged, stages_path = cache
    if sid not in merged:
        from merge import merge
        merged[sid] = merge(manifest, sid, None, stages_path=stages_path)[0]
    return merged[sid]


def _inspect_stage_record(manifest, sdoc, spec):
    """Return merge.RecordTarget for one record, or None if no data target matches."""
    sid, record, cache = spec
    targets = sdoc.get("merge_targets", {}).get(sid)
    if not targets:
        return None
    from merge import inspect_record
    return inspect_record(_merged_docs(manifest, sid, cache), targets, record)


def _t5_issue(sid, record, lookup):
    """T5 via merge.inspect_record when available, falling back to base_ids."""
    info, stage_base_ids = lookup
    rid, act = str(record["id"]), record.get("action", "add")
    if act == "add":
        is_upsert = info is not None and info.mode == "upsert"
        direct_hit = info is not None and not info.target.get("strip_prefix") and not is_upsert and info.exists
        if (rid in stage_base_ids and not is_upsert) or direct_hit:
            return ("T5", f"{sid} {rid} is added but already exists in the stage")
        return None
    if act in ("revise", "retire"):
        exists = info.exists if info is not None else (rid in stage_base_ids)
        if not exists:
            return ("T5", f"{sid} {rid} is {act}d but the stage has no such ID")
    return None


def _t8_issue(sid, record, info):
    """T8 whole-record key retention on list-of-dict revise and upsert targets."""
    act = record.get("action", "add")
    if act == "retire" or info is None or not info.exists:
        return None
    if info.mode in _T8_SKIP_MODES or (act == "add" and info.mode != "upsert"):
        return None
    drop = {info.id_key} if info.id_key else set()
    missing = sorted(info.existing_keys - set(record.get("body", {})) - drop)
    if not missing:
        return None
    shown = ", ".join(missing[:8]) + (" ..." if len(missing) > 8 else "")
    return ("T8", f"{sid} {record['id']} body drops {len(missing)} keys of the element it replaces: {shown}")


def whole_record_issues(manifest, ctx, merged=None):
    """T8. A revise replaces the whole element, so its body must keep every key the element has now."""
    records, where, sdoc, stages_path = ctx
    out, cache = [], ({} if merged is None else merged, stages_path)
    for rid, rec in records.items():
        sid = where[rid]
        info = _inspect_stage_record(manifest, sdoc, (sid, rec, cache))
        issue = _t8_issue(sid, rec, info)
        if issue:
            out.append(issue)
    return out


def _unpack_check_args(args, options):
    opts = {"cr": None, "rebase": None, "stages_path": L.STAGES_PATH, "manifest_path": None}
    if len(args) > len(_CHECK_KEYS):
        raise TypeError("check() takes at most 5 positional arguments")
    for key, val in zip(_CHECK_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _CHECK_KEYS:
            raise TypeError(f"check() got an unexpected keyword argument {key!r}")
        opts[key] = val
    return opts


def _baseline_issues(manifest, st):
    issues = []
    for sid, paths in st["edited_in_place"].items():
        issues.append(("P1", f"{sid} artifact edited in place: " + ", ".join(os.path.basename(p) for p in paths)))
    for path in st["pinned_edited"]:
        issues.append(("P1", f"pinned file edited or missing: {os.path.basename(path)}"))
    for link in manifest["links"]:
        if link["status"] not in ("verified", "inferred", "exception"):
            issues.append(("B1", f"link {link['from']} -> {link['to']} status {link['status']}"))
    if manifest.get("errors"):
        issues.append(("B2", f"manifest carries {len(manifest['errors'])} baseline errors"))
    return issues


def _live_upstream_hash(pin, stages, rebase):
    for art in stages.get(pin.get("stage", ""), {}).get("artifacts", []):
        if art["path"] == pin["path"]:
            return L.artifact_hash(art, rebase)
    return L.sha256_file(L.rebased(pin["path"], rebase))


def _check_p2_and_regen(deltas, stages, rebase):
    issues, regen_ids = [], {}
    for sid, ds in deltas.items():
        for delta in ds:
            for pin in delta["doc"].get("upstream", []):
                if not os.path.exists(L.rebased(pin["path"], rebase)):
                    issues.append(("P2", f"{os.path.basename(delta['path'])} pins a missing file {pin['path']}"))
                elif _live_upstream_hash(pin, stages, rebase) != pin["sha256"]:
                    issues.append(("P2", f"{os.path.basename(delta['path'])} pins an old hash of {os.path.basename(pin['path'])}"))
            for regen in delta["doc"].get("regenerated", []):
                gp = L.rebased(regen["path"], rebase)
                if not os.path.exists(gp) or L.sha256_file(gp) != regen["sha256"]:
                    issues.append(("P2", f"regenerated {os.path.basename(regen['path'])} changed after its delta"))
                else:
                    regen_ids.setdefault(sid, set()).update(L.stage_ids({"path": regen["path"]}, rebase))
    return issues, regen_ids


def _collect_records(order, deltas):
    records, where, issues = {}, {}, []
    for sid in order:
        for delta in deltas.get(sid, []):
            for rec in delta["doc"].get("records", []):
                if rec["id"] in records:
                    issues.append(("T6", f"record {rec['id']} appears twice"))
                records[rec["id"]] = rec
                where[rec["id"]] = sid
    return records, where, issues


def _check_t1_t5(manifest, ctx, t5_merged):
    records, where, sdoc, edges, cr_id, base_ids, delta_ids, stages_path = ctx
    issues, t5_cache = [], (t5_merged, stages_path)
    for rid, rec in records.items():
        sid = where[rid]
        info = _inspect_stage_record(manifest, sdoc, (sid, rec, t5_cache))
        t5 = _t5_issue(sid, rec, (info, base_ids[sid]))
        if t5:
            issues.append(t5)
        up = rec.get("up", [])
        if not up:
            issues.append(("T1", f"{sid} {rid} has no up-links"))
        anc = L.ancestors(edges, sid)
        for uplink in up:
            if uplink != cr_id and not any(uplink in base_ids[a] or uplink in delta_ids[a] for a in anc):
                issues.append(("T1", f"{sid} {rid} up-link {uplink} is in no upstream stage"))
    return issues


def _build_reachability(records, where, cr_id):
    cited_by = {}
    for rid, rec in records.items():
        for uplink in rec.get("up", []):
            cited_by.setdefault(uplink, set()).add(rid)
    reach_cr, reach_slice = {}, {}

    def reaches_cr(rid, seen=()):
        if rid not in reach_cr:
            ups = records[rid].get("up", [])
            reach_cr[rid] = cr_id in ups or any(u in records and u not in seen and reaches_cr(u, seen + (rid,)) for u in ups)
        return reach_cr[rid]

    def reaches_slice(rid, seen=()):
        if rid not in reach_slice:
            reach_slice[rid] = where[rid] == L.SLICE_STAGE or any(c not in seen and reaches_slice(c, seen + (rid,)) for c in cited_by.get(rid, ()))
        return reach_slice[rid]

    return reaches_cr, reaches_slice


def _check_slice_record(rid, rec, ctx):
    handoff_ids, rebase = ctx
    issues = []
    if rec.get("slice") not in handoff_ids:
        issues.append(("T4", f"{rid} names slice {rec.get('slice')}, which the handoff does not define"))
    pp = rec.get("plan_path")
    if not pp or not os.path.exists(L.rebased(pp, rebase)):
        issues.append(("T4", f"{rid} plan file missing: {pp}"))
    elif not rec.get("plan_sha256"):
        issues.append(("T4", f"{rid} has no plan_sha256. Write slice plan deltas with delta.py."))
    elif L.sha256_file(L.rebased(pp, rebase)) != rec["plan_sha256"]:
        issues.append(("T4", f"{rid} plan file edited after its delta: {os.path.basename(pp)}"))
    return issues


def _check_trace_and_t7(records, where, ctx):
    sdoc, cr_id, handoff_ids, rebase = ctx
    reaches_cr, reaches_slice = _build_reachability(records, where, cr_id)
    issues = []
    for rid, rec in records.items():
        sid = where[rid]
        if not reaches_cr(rid):
            issues.append(("T2", f"{sid} {rid} does not reach {cr_id} by its up-links"))
        if not reaches_slice(rid):
            issues.append(("T3", f"{sid} {rid} reaches no slice plan"))
        if sid == L.SLICE_STAGE:
            issues.extend(_check_slice_record(rid, rec, (handoff_ids, rebase)))
    for stage, rule in sdoc.get("must_be_cited_by", {}).items():
        citer, pattern = rule["by"], re.compile(rule.get("ids", ".*"))
        citing = {u for rid, r in records.items() if where[rid] == citer for u in r.get("up", [])}
        for rid, rec in records.items():
            if where[rid] == stage and rec.get("action", "add") == "add" and pattern.match(rid) and rid not in citing:
                issues.append(("T7", f"{stage} {rid} is cited by no {citer} record"))
    return issues


def _check_change_issues(manifest, cr, ctx):
    st, rebase, stages_path = ctx
    order, edges, deltas = st["order"], st["edges"], st["deltas"]
    stages = {s["id"]: s for s in manifest["stages"]}
    issues, regen_ids = _check_p2_and_regen(deltas, stages, rebase)
    issues += [("P3", f"{sid} stale: " + "; ".join(st["reasons"][sid])) for sid in st["stale"]]
    with open(stages_path, encoding="utf-8") as fh:
        sdoc = json.load(fh)
    base_ids = {sid: set().union(*[L.stage_ids(a, rebase) for a in s["artifacts"]]) for sid, s in stages.items()}
    records, where, t6 = _collect_records(order, deltas)
    issues += t6
    delta_ids = {sid: {rid for rid, s in where.items() if s == sid} | regen_ids.get(sid, set()) for sid in order}
    t5_merged = {}
    issues += _check_t1_t5(manifest, (records, where, sdoc, edges, cr["id"], base_ids, delta_ids, stages_path), t5_merged)
    handoff_ids = base_ids.get("architecture-handoff", set()) | delta_ids.get("architecture-handoff", set())
    issues += _check_trace_and_t7(records, where, (sdoc, cr["id"], handoff_ids, rebase))
    issues += whole_record_issues(manifest, (records, where, sdoc, stages_path), merged=t5_merged)
    issues += [("P3", f"entry stage {e} has no delta") for e in cr.get("entry_stages", []) if e not in deltas]
    return issues


def check(manifest, *args, **options):
    """Run baseline and optional change checks against manifest."""
    opts = _unpack_check_args(args, options)
    cr, rebase, stages_path, manifest_path = opts["cr"], opts["rebase"], opts["stages_path"], opts["manifest_path"]
    if cr and manifest_path:
        stale = L.stale_base_issue(manifest, manifest_path)
        if stale:
            return [stale], compute_state(manifest, None, rebase=rebase, stages_path=stages_path)
    if cr and cr["id"] in {c["id"] for c in manifest.get("closed_changes", [])}:
        msg = f"{cr['id']} is already folded into this manifest. Check it against the manifest it was folded from."
        return [("C1", msg)], compute_state(manifest, None, rebase=rebase, stages_path=stages_path)
    st = compute_state(manifest, cr, rebase=rebase, stages_path=stages_path)
    issues = _baseline_issues(manifest, st)
    if not cr:
        issues += [("P3", f"{sid} stale: " + "; ".join(st["reasons"][sid])) for sid in st["stale"]]
        return issues, st
    issues += _check_change_issues(manifest, cr, (st, rebase, stages_path))
    return issues, st


def _build_summary(manifest, issues, st):
    n_rec = sum(len(d["doc"].get("records", [])) for ds in st["deltas"].values() for d in ds)
    return {
        "verdict": "ISSUES" if issues else "PASS",
        "issues": [{"check": c, "detail": t} for c, t in issues],
        "stages": len(manifest["stages"]),
        "links": len(manifest["links"]),
        "link_status": {s: sum(lk["status"] == s for lk in manifest["links"]) for s in ("verified", "inferred", "exception")},
        "exceptions": len(manifest.get("exceptions", [])),
        "stale": st["stale"],
        "changed": st["changed"],
        "delta_files": sum(len(v) for v in st["deltas"].values()),
        "change_records": n_rec,
    }


def _print_summary(summary, st, opts):
    issues, as_json = opts
    if as_json:
        print(json.dumps(summary, indent=1))
        return
    print(
        summary["verdict"],
        f"stages {summary['stages']}, links {summary['links']} {summary['link_status']}, "
        f"exceptions {summary['exceptions']}, delta files {summary['delta_files']}, records {summary['change_records']}",
    )
    print("changed:", ", ".join(st["changed"]) or "none", "| stale:", ", ".join(st["stale"]) or "none")
    for code, detail in issues:
        print(code, detail)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--cr")
    ap.add_argument("--rebase")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        manifest = L.load_manifest(args.manifest)
        cr = L.load_cr(args.cr) if args.cr else None
        issues, st = check(manifest, cr, parse_rebase(args.rebase), manifest_path=args.manifest)
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    summary = _build_summary(manifest, issues, st)
    _print_summary(summary, st, (issues, args.json))
    sys.exit(1 if issues else 0)


if __name__ == "__main__":
    main()
