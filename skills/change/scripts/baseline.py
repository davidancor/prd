"""P0: turn a project's links spec into one stamped link manifest.

Every stage artifact gets path plus sha256. Every stage-to-stage link gets the upstream pins
plus the evidence the downstream file itself records, verified against the live bytes.
Nothing is edited in place. The manifest is a new file.

  python3 baseline.py --spec <links-spec.json> --out-dir <plans dir>
Exit 1 when a link's evidence does not match the live file and the spec declares no exception.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402

PATH_RE = re.compile(r"[\w./~-]+\.(?:openflow\.json|json|md)")
_EXTERNAL_NOTE = (
    "External inputs are authority and source files outside the stage chain. "
    "A difference is reported, not a stale stage. A ruling change enters the design as a change request."
)


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def file_hash_of(art):
    return L.sha256_file(art["path"])


def _verify_sha256(doc, ev, live_file):
    val = L.json_pointer(doc, ev["pointer"])
    if val in live_file:
        return "verified", f"pin {val[:12]} equals live {os.path.basename(live_file[val])}"
    return "mismatch", f"pin {val[:12]} matches no live upstream artifact"


def _verify_path(doc, ev, live_file):
    val = L.json_pointer(doc, ev["pointer"])
    named = PATH_RE.findall(val)
    resolved = ev["resolved"]
    if not any(os.path.basename(n) == os.path.basename(resolved) for n in named):
        return "mismatch", f"field names {named}, spec resolves to {resolved}"
    if not os.path.exists(resolved):
        return "mismatch", f"resolved path {resolved} does not exist"
    digest = L.sha256_file(resolved)
    if digest in live_file:
        same = os.path.abspath(resolved) == os.path.abspath(live_file[digest])
        detail = "path is the live file" if same else f"path names a moved copy, bytes equal to live {os.path.basename(live_file[digest])}"
        return "verified", detail
    return "mismatch", f"named file {os.path.basename(resolved)} ({digest[:12]}) differs from every live upstream artifact"


def _verify_path_sha256(doc, ev, up_arts):
    live_file = {file_hash_of(a): a["path"] for a in up_arts}
    obj = L.json_pointer(doc, ev["pointer"])
    path, digest = obj["path"], obj["sha256"]
    if not os.path.exists(path) or L.sha256_file(path) != digest:
        return "mismatch", f"pinned copy {path} missing or changed"
    if digest in live_file:
        return "verified", "pinned copy bytes equal to live"
    ignore = set(ev.get("ignore_keys", []))
    copied = _read_json(path)
    for art in up_arts:
        live = _read_json(art["path"])
        if isinstance(live, dict) and isinstance(copied, dict):
            left = {k: v for k, v in copied.items() if k not in ignore}
            right = {k: v for k, v in live.items() if k not in ignore}
            if left == right:
                return "verified", f"pinned copy {os.path.basename(path)} equals live {os.path.basename(art['path'])} except keys {sorted(ignore)}"
    return "mismatch", f"pinned copy {os.path.basename(path)} differs from every live upstream artifact"


def _verify_markdown_link(ev, up_arts):
    with open(ev["artifact"], encoding="utf-8") as fh:
        text = fh.read()
    hits = [a["path"] for a in up_arts if a["path"] in text]
    if hits:
        return "verified", f"links {', '.join(os.path.basename(h) for h in hits)}"
    return "mismatch", "no upstream path in the markdown"


def verify_evidence(ev, up_arts):
    """Return (status, detail). status is 'verified' or 'mismatch'."""
    doc = None if ev["artifact"].endswith(".md") else _read_json(ev["artifact"])
    kind = ev["kind"]
    live_file = {file_hash_of(a): a["path"] for a in up_arts}
    if kind == "sha256":
        return _verify_sha256(doc, ev, live_file)
    if kind == "path":
        return _verify_path(doc, ev, live_file)
    if kind == "path+sha256":
        return _verify_path_sha256(doc, ev, up_arts)
    if kind == "markdown-link":
        return _verify_markdown_link(ev, up_arts)
    raise L.ChangeError(f"unknown evidence kind {kind}")


def _fix_rel(holder, key, base):
    if isinstance(holder.get(key), str):
        holder[key] = os.path.normpath(os.path.join(base, holder[key]))


def resolve_paths(spec, base):
    """Make every path of the spec absolute relative to base."""
    _fix_rel(spec, "root", base)
    for arts in spec.get("stages", {}).values():
        for art in arts:
            _fix_rel(art, "path", base)
    for link in spec.get("links", []):
        for ev in link.get("evidence", []):
            _fix_rel(ev, "artifact", base)
            _fix_rel(ev, "resolved", base)
    for ext in spec.get("external", []):
        _fix_rel(ext, "path", base)
        for pin in ext.get("pinned_by", []):
            _fix_rel(pin, "artifact", base)


def _stage_artifact_entry(sid, art, errors):
    if not os.path.exists(art["path"]):
        errors.append(f"{sid}: missing {art['path']}")
        return None
    rec = {"path": art["path"], "sha256": L.artifact_hash(art)}
    if art.get("pages"):
        rec["pages"] = art["pages"]
        rec["file_sha256"] = L.sha256_file(art["path"])
    if art.get("note"):
        rec["note"] = art["note"]
    return rec


def _collect_stages(spec, sdoc_order, errors):
    sdoc, order = sdoc_order
    stages = []
    for sid in order:
        arts = spec["stages"].get(sid)
        if not arts:
            errors.append(f"stage {sid} has no artifacts in the spec")
            continue
        entries = [rec for a in arts if (rec := _stage_artifact_entry(sid, a, errors)) is not None]
        skill = next(s["skill"] for s in sdoc["stages"] if s["id"] == sid)
        stages.append({"id": sid, "n": order.index(sid) + 1, "skill": skill, "artifacts": entries})
    return stages


def _classify_link(link, results, state):
    errors, exceptions = state
    mism = [r for r in results if r["status"] == "mismatch"]
    tag = f"{link['from']} -> {link['to']}"
    if link["class"] == "inferred":
        if not link.get("note"):
            errors.append(f"{tag}: inferred link needs a note")
        return "inferred"
    if not results:
        errors.append(f"{tag}: class {link['class']} needs evidence")
        return "error"
    if mism and link.get("exception"):
        exceptions.append({"link": tag, "exception": link["exception"], "observed": [r["detail"] for r in mism]})
        return "exception"
    if mism:
        errors.append(f"{tag}: " + "; ".join(r["detail"] for r in mism))
        return "error"
    if link.get("exception"):
        errors.append(f"{tag}: exception declared but the evidence verifies, remove it")
    return "verified"


def _verify_one_link(link, up, state):
    results = []
    for ev in link.get("evidence", []):
        try:
            status, detail = verify_evidence(ev, up)
        except ValueError as exc:
            status = "mismatch"
            detail = f"evidence pointer {ev.get('pointer')!r} in {os.path.basename(ev['artifact'])}: {exc}"
        results.append({**ev, "status": status, "detail": detail})
    status = _classify_link(link, results, state)
    pins = [{k: a[k] for k in ("path", "sha256", "pages") if k in a} for a in up]
    return {
        "from": link["from"], "to": link["to"], "class": link["class"], "status": status,
        "pin": pins, "evidence": results, **({"note": link["note"]} if link.get("note") else {}),
    }


def _verify_links(spec, by_id, edges_state):
    edges, errors, exceptions = edges_state
    spec_edges = {(link["from"], link["to"]) for link in spec["links"]}
    for a, b in edges:
        if (a, b) not in spec_edges:
            errors.append(f"stage graph edge {a} -> {b} has no link in the spec")
    for a, b in spec_edges - set(edges):
        errors.append(f"spec link {a} -> {b} is not in stages.json")
    return [_verify_one_link(link, by_id[link["from"]]["artifacts"], (errors, exceptions)) for link in spec["links"]]


def _collect_external(spec, errors):
    external = []
    for ext in spec.get("external", []):
        live = L.sha256_file(ext["path"]) if os.path.exists(ext["path"]) else None
        try:
            pinned_by = [
                {**p, "sha256": L.json_pointer(_read_json(p["artifact"]), p["pointer"])}
                for p in ext["pinned_by"]
            ]
        except ValueError as exc:
            errors.append(f"external {ext['path']}: {exc}")
            continue
        pins = sorted({p["sha256"] for p in pinned_by})
        external.append({
            "path": ext["path"], "live_sha256": live, "pinned_sha256": pins,
            "status": "same" if pins == [live] else "differs",
            "pinned_by": pinned_by, "role": ext.get("role", ""),
        })
    return external


def _build_baseline(spec_path, stages_path):
    spec = _read_json(spec_path)
    resolve_paths(spec, os.path.dirname(os.path.abspath(spec_path)))
    sdoc, order, edges = L.load_stages(stages_path)
    errors = []
    stages = _collect_stages(spec, (sdoc, order), errors)
    exceptions = []
    out_links = _verify_links(spec, {s["id"]: s for s in stages}, (edges, errors, exceptions))
    exceptions.extend(spec.get("stage_exceptions", []))
    external = _collect_external(spec, errors)
    stamp = L.utc_stamp()
    return {
        "_schema": L.MANIFEST_SCHEMA, "project": spec["project"], "produced_at": stamp,
        "produced_by": "prd/skills/change/scripts/baseline.py",
        "spec": {"path": os.path.abspath(spec_path), "sha256": L.sha256_file(spec_path)},
        "stages_table": {"path": os.path.abspath(stages_path), "sha256": L.sha256_file(stages_path)},
        "root": spec["root"], "stages": stages, "links": out_links, "exceptions": exceptions,
        "external": external, "external_note": _EXTERNAL_NOTE, "errors": errors,
    }


def _print_summary(out, manifest):
    counts = {}
    for link in manifest["links"]:
        counts[link["status"]] = counts.get(link["status"], 0) + 1
    differ = sum(x["status"] == "differs" for x in manifest["external"])
    print(out)
    print(
        f"stages {len(manifest['stages'])}, links {len(manifest['links'])} {counts}, "
        f"exceptions {len(manifest['exceptions'])}, external {len(manifest['external'])} ({differ} differ), "
        f"errors {len(manifest['errors'])}"
    )
    for err in manifest["errors"]:
        print("ERROR", err)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--stages", default=L.STAGES_PATH)
    args = ap.parse_args()
    try:
        manifest = _build_baseline(args.spec, args.stages)
        out = os.path.join(args.out_dir, f"change-links-{manifest['project']}-{manifest['produced_at']}.json")
        L.write_new(out, json.dumps(manifest, indent=1) + "\n")
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    _print_summary(out, manifest)
    sys.exit(1 if manifest["errors"] else 0)


if __name__ == "__main__":
    main()
