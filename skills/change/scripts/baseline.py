"""P0: turn a project's links spec into one stamped link manifest.

Every stage artifact gets path plus sha256. Every stage-to-stage link gets the upstream pins
plus the evidence the downstream file itself records, verified against the live bytes.
Nothing is edited in place. The manifest is a new file.

  python3 baseline.py --spec <links-spec.json> --out-dir <plans dir>
Exit 1 when a link's evidence does not match the live file and the spec declares no exception.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402

PATH_RE = re.compile(r"[\w./~-]+\.(?:openflow\.json|json|md)")


def file_hash_of(art):
    return L.sha256_file(art["path"])


def verify_evidence(ev, up_arts):
    """Return (status, detail). status is 'verified' or 'mismatch'."""
    doc = None if ev["artifact"].endswith(".md") else json.load(open(ev["artifact"]))
    kind = ev["kind"]
    live_file = {file_hash_of(a): a["path"] for a in up_arts}
    if kind == "sha256":
        val = L.json_pointer(doc, ev["pointer"])
        if val in live_file:
            return "verified", f"pin {val[:12]} equals live {os.path.basename(live_file[val])}"
        return "mismatch", f"pin {val[:12]} matches no live upstream artifact"
    if kind == "path":
        val = L.json_pointer(doc, ev["pointer"])
        named = PATH_RE.findall(val)
        resolved = ev["resolved"]
        if not any(os.path.basename(n) == os.path.basename(resolved) for n in named):
            return "mismatch", f"field names {named}, spec resolves to {resolved}"
        if not os.path.exists(resolved):
            return "mismatch", f"resolved path {resolved} does not exist"
        h = L.sha256_file(resolved)
        if h in live_file:
            same = os.path.abspath(resolved) == os.path.abspath(live_file[h])
            return "verified", ("path is the live file" if same else
                                f"path names a moved copy, bytes equal to live {os.path.basename(live_file[h])}")
        return "mismatch", f"named file {os.path.basename(resolved)} ({h[:12]}) differs from every live upstream artifact"
    if kind == "path+sha256":
        obj = L.json_pointer(doc, ev["pointer"])
        p, h = obj["path"], obj["sha256"]
        if not os.path.exists(p) or L.sha256_file(p) != h:
            return "mismatch", f"pinned copy {p} missing or changed"
        if h in live_file:
            return "verified", "pinned copy bytes equal to live"
        ignore = set(ev.get("ignore_keys", []))
        copy = json.load(open(p))
        for a in up_arts:
            live = json.load(open(a["path"]))
            if isinstance(live, dict) and isinstance(copy, dict) and \
               {k: v for k, v in copy.items() if k not in ignore} == {k: v for k, v in live.items() if k not in ignore}:
                return "verified", (f"pinned copy {os.path.basename(p)} equals live {os.path.basename(a['path'])} "
                                    f"except keys {sorted(ignore)}")
        return "mismatch", f"pinned copy {os.path.basename(p)} differs from every live upstream artifact"
    if kind == "markdown-link":
        text = open(ev["artifact"]).read()
        hits = [a["path"] for a in up_arts if a["path"] in text]
        if hits:
            return "verified", f"links {', '.join(os.path.basename(h) for h in hits)}"
        return "mismatch", "no upstream path in the markdown"
    raise SystemExit(f"unknown evidence kind {kind}")


def resolve_paths(spec, base):
    """Make every path of the spec absolute. A relative path is read from the folder that holds the spec."""
    def fix(holder, key):
        if isinstance(holder.get(key), str):
            holder[key] = os.path.normpath(os.path.join(base, holder[key]))
    fix(spec, "root")
    for arts in spec.get("stages", {}).values():
        for a in arts:
            fix(a, "path")
    for l in spec.get("links", []):
        for ev in l.get("evidence", []):
            fix(ev, "artifact")
            fix(ev, "resolved")
    for x in spec.get("external", []):
        fix(x, "path")
        for p in x.get("pinned_by", []):
            fix(p, "artifact")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--stages", default=L.STAGES_PATH)
    args = ap.parse_args()

    spec = json.load(open(args.spec))
    resolve_paths(spec, os.path.dirname(os.path.abspath(args.spec)))
    sdoc, order, edges = L.load_stages(args.stages)
    errors = []

    stages = []
    for sid in order:
        arts = spec["stages"].get(sid)
        if not arts:
            errors.append(f"stage {sid} has no artifacts in the spec")
            continue
        out = []
        for a in arts:
            if not os.path.exists(a["path"]):
                errors.append(f"{sid}: missing {a['path']}")
                continue
            rec = {"path": a["path"], "sha256": L.artifact_hash(a)}
            if a.get("pages"):
                rec["pages"] = a["pages"]
                rec["file_sha256"] = L.sha256_file(a["path"])
            if a.get("note"):
                rec["note"] = a["note"]
            out.append(rec)
        stages.append({"id": sid, "n": order.index(sid) + 1,
                       "skill": next(s["skill"] for s in sdoc["stages"] if s["id"] == sid), "artifacts": out})
    by_id = {s["id"]: s for s in stages}

    spec_edges = {(l["from"], l["to"]) for l in spec["links"]}
    for e in edges:
        if e not in spec_edges:
            errors.append(f"stage graph edge {e[0]} -> {e[1]} has no link in the spec")
    for e in spec_edges - set(edges):
        errors.append(f"spec link {e[0]} -> {e[1]} is not in stages.json")

    out_links, exceptions = [], []
    for l in spec["links"]:
        up = by_id[l["from"]]["artifacts"]
        results = []
        for ev in l.get("evidence", []):
            try:
                status, detail = verify_evidence(ev, up)
            except ValueError as e:
                status, detail = "mismatch", f"evidence pointer {ev.get('pointer')!r} in {os.path.basename(ev['artifact'])}: {e}"
            results.append({**ev, "status": status, "detail": detail})
        mism = [r for r in results if r["status"] == "mismatch"]
        if l["class"] == "inferred":
            status = "inferred"
            if not l.get("note"):
                errors.append(f"{l['from']} -> {l['to']}: inferred link needs a note")
        elif not results:
            status = "error"
            errors.append(f"{l['from']} -> {l['to']}: class {l['class']} needs evidence")
        elif mism and l.get("exception"):
            status = "exception"
            exceptions.append({"link": f"{l['from']} -> {l['to']}", "exception": l["exception"],
                               "observed": [r["detail"] for r in mism]})
        elif mism:
            status = "error"
            errors.append(f"{l['from']} -> {l['to']}: " + "; ".join(r["detail"] for r in mism))
        else:
            status = "verified"
            if l.get("exception"):
                errors.append(f"{l['from']} -> {l['to']}: exception declared but the evidence verifies, remove it")
        out_links.append({"from": l["from"], "to": l["to"], "class": l["class"], "status": status,
                          "pin": [{k: a[k] for k in ("path", "sha256", "pages") if k in a} for a in up],
                          "evidence": results, **({"note": l["note"]} if l.get("note") else {})})

    for s in spec.get("stage_exceptions", []):
        exceptions.append(s)

    external = []
    for x in spec.get("external", []):
        live = L.sha256_file(x["path"]) if os.path.exists(x["path"]) else None
        try:
            pinned_by = [{**p, "sha256": L.json_pointer(json.load(open(p["artifact"])), p["pointer"])} for p in x["pinned_by"]]
        except ValueError as e:
            errors.append(f"external {x['path']}: {e}")
            continue
        pins = sorted({p["sha256"] for p in pinned_by})
        external.append({"path": x["path"], "live_sha256": live, "pinned_sha256": pins,
                         "status": "same" if pins == [live] else "differs",
                         "pinned_by": pinned_by, "role": x.get("role", "")})

    stamp = L.utc_stamp()
    manifest = {
        "_schema": L.MANIFEST_SCHEMA,
        "project": spec["project"],
        "produced_at": stamp,
        "produced_by": "prd/skills/change/scripts/baseline.py",
        "spec": {"path": os.path.abspath(args.spec), "sha256": L.sha256_file(args.spec)},
        "stages_table": {"path": os.path.abspath(args.stages), "sha256": L.sha256_file(args.stages)},
        "root": spec["root"],
        "stages": stages,
        "links": out_links,
        "exceptions": exceptions,
        "external": external,
        "external_note": "External inputs are authority and source files outside the stage chain. A difference is reported, not a stale stage. A ruling change enters the design as a change request.",
        "errors": errors,
    }
    out = os.path.join(args.out_dir, f"change-links-{spec['project']}-{stamp}.json")
    L.write_new(out, json.dumps(manifest, indent=1) + "\n")
    counts = {}
    for l in out_links:
        counts[l["status"]] = counts.get(l["status"], 0) + 1
    print(out)
    print(f"stages {len(stages)}, links {len(out_links)} {counts}, exceptions {len(exceptions)}, "
          f"external {len(external)} ({sum(x['status'] == 'differs' for x in external)} differ), errors {len(errors)}")
    for e in errors:
        print("ERROR", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
