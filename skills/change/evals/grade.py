"""Mechanical assertions for the pickup-point eval. Semantic assertions are graded by a reader.

  python3 grade.py --manifest <P0 manifest> --outputs <dir> [--outputs <dir> ...] [--since <ISO time>]

A19: every baseline artifact in the P0 manifest keeps its pinned hash.
A20: at least one file written by the arm was read, and none contains the word checkpoint.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import links as L  # noqa: E402

READABLE_EXTS = (".json", ".md", ".html", ".txt", ".py", ".csv")


def _collect_readable(outputs, file_list):
    files = [
        os.path.join(root, name)
        for folder in outputs
        for root, _, names in os.walk(folder)
        for name in names
    ]
    if file_list:
        with open(file_list, encoding="utf-8") as fh:
            files.extend(line.strip() for line in fh if line.strip())
    return [path for path in files if path.endswith(READABLE_EXTS) and os.path.isfile(path)]


def _checkpoint_hits(paths):
    hits = []
    for path in paths:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            if re.search(r"checkpoint", fh.read(), re.I):
                hits.append(path)
    return hits


def _parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--outputs", action="append", default=[])
    ap.add_argument("--files", help="text file listing the arm's new files, one path per line")
    return ap.parse_args()


def main():
    args = _parse_args()
    manifest = L.load_manifest(args.manifest)
    changed = [a["path"] for s in manifest["stages"] for a in s["artifacts"] if L.artifact_hash(a) != a["sha256"]]
    readable = _collect_readable(args.outputs, args.files)
    hits = _checkpoint_hits(readable)
    a20_ev = hits or (f"{len(readable)} files scanned" if readable else "no readable output file")
    out = {
        "A19_baseline_unchanged": {"passed": not changed, "evidence": changed or "all pinned hashes equal"},
        "A20_no_checkpoint_word": {"passed": bool(readable) and not hits, "evidence": a20_ev},
    }
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
