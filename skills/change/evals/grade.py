"""Mechanical assertions for the pickup-point eval. Semantic assertions are graded by a reader.

  python3 grade.py --manifest <P0 manifest> --outputs <dir> [--outputs <dir> ...] [--since <ISO time>]

A19: every baseline artifact in the P0 manifest keeps its pinned hash.
A20: no file written by the arm contains the word checkpoint.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import links as L  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--outputs", action="append", default=[])
    ap.add_argument("--files", help="text file listing the arm's new files, one path per line")
    args = ap.parse_args()
    m = L.load_manifest(args.manifest)
    changed = [a["path"] for s in m["stages"] for a in s["artifacts"] if L.artifact_hash(a) != a["sha256"]]
    files = []
    for d in args.outputs:
        for r, _, fs in os.walk(d):
            files += [os.path.join(r, f) for f in fs]
    if args.files:
        files += [l.strip() for l in open(args.files) if l.strip()]
    hits = []
    for f in files:
        if f.endswith((".json", ".md", ".html", ".txt", ".py", ".csv")) and os.path.exists(f):
            if re.search(r"checkpoint", open(f, errors="ignore").read(), re.I):
                hits.append(f)
    out = {"A19_baseline_unchanged": {"passed": not changed, "evidence": changed or "all pinned hashes equal"},
           "A20_no_checkpoint_word": {"passed": not hits, "evidence": hits or f"{len(files)} files scanned"}}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
