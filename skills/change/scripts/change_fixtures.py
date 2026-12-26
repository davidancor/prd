"""Shared synthetic project fixtures and file helpers for prd:change tests.

Stdlib-only, Python 3.10+. Re-exported by test_change.py for test_gate.py and stage test suites.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import links as L  # noqa: E402

_, ORDER, EDGES = L.load_stages()
CR_ID = "CR-1"
REAL_ROOT = L.PRD_ROOT
_DELTA_KEYS = ("manifest", "cr", "regenerated", "stages_path")


def write_json(path, doc):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def append_text(path, text):
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text)


def ups(sid):
    """Immediate upstream stage IDs for sid in the real stage graph."""
    return [a for a, b in EDGES if b == sid]


class _HalfWriter:
    def __init__(self, handle):
        self.handle = handle

    def write(self, text):
        self.handle.write(text[:len(text) // 2])
        self.handle.flush()
        raise OSError("disk full")

    def __getattr__(self, attr):
        return getattr(self.handle, attr)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.handle.close()
        return False


@contextlib.contextmanager
def writes_die_half_way(name_part):
    """Make writes whose path contains name_part fail mid-write with OSError."""
    real_open = open

    def flaky(path, *args, **kw):
        mode = args[0] if args else kw.get("mode", "r")
        handle = real_open(path, *args, **kw)
        if name_part in str(path) and ("x" in mode or "w" in mode):
            return _HalfWriter(handle)
        return handle

    with mock.patch("builtins.open", flaky):
        yield


@contextlib.contextmanager
def without_fcntl():
    """Make `import fcntl` fail, as on Windows, and let fold.py import afresh."""
    saved = {name: sys.modules.pop(name) for name in ("fcntl", "fold") if name in sys.modules}
    sys.modules["fcntl"] = None
    try:
        yield
    finally:
        sys.modules.pop("fcntl", None)
        sys.modules.pop("fold", None)
        sys.modules.update(saved)


def _unpack_write_delta(args, options):
    opts = {"manifest": None, "cr": None, "regenerated": (), "stages_path": L.STAGES_PATH}
    for key, val in zip(_DELTA_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _DELTA_KEYS:
            raise TypeError(f"write_delta() got an unexpected keyword argument {key!r}")
        opts[key] = val
    return opts


def _seed_stage_file(root, sid):
    if sid == L.SLICE_STAGE:
        path = os.path.join(root, "slice-1.md")
        handoff = os.path.join(root, "architecture-handoff.json")
        write_text(path, f"# Slice 1\n[handoff]({handoff})\n")
        return path
    path = os.path.join(root, f"{sid}.json")
    body = {"items": [{"id": f"{sid}-1"}]}
    if sid == "architecture-handoff":
        body["slices"] = [{"id": "S1"}, {"id": "S2"}]
    write_json(path, body)
    return path


class Fixture:
    """One artifact per stage, the real stage graph, a manifest built in memory."""

    def __init__(self, root):
        self.root = root
        self.stamp = 0
        stages = []
        for idx, sid in enumerate(ORDER, 1):
            path = _seed_stage_file(root, sid)
            stages.append({"id": sid, "n": idx, "skill": "x", "artifacts": [{"path": path, "sha256": L.sha256_file(path)}]})
        by_id = {s["id"]: s for s in stages}
        links = [{"from": a, "to": b, "class": "pinned", "status": "verified", "pin": by_id[a]["artifacts"]} for a, b in EDGES]
        self.manifest = {
            "_schema": L.MANIFEST_SCHEMA, "root": root, "stages": stages,
            "links": links, "exceptions": [], "errors": [],
        }
        self.cr = {"_schema": L.CR_SCHEMA, "id": CR_ID, "entry_stages": ["context-diagram"]}

    def write_delta(self, sid, *args, **options):
        """Write one stamped delta file for sid and return its path."""
        from delta import build_delta
        records = args[0] if args else options.pop("records")
        opts = _unpack_write_delta(args[1:], options)
        manifest = opts["manifest"] or self.manifest
        cr = opts["cr"] or self.cr
        self.stamp += 1
        stamp = f"20261114T{self.stamp:06d}Z"
        doc = build_delta(
            manifest, cr, sid, records, list(opts["regenerated"]),
            stamp=stamp, stages_path=opts["stages_path"],
        )
        path = os.path.join(self.root, f"change-delta-{sid}-{cr['id']}-{stamp}.json")
        write_json(path, doc)
        return path

    def chain_record(self, sid, extra_up=()):
        up = [CR_ID] if sid in self.cr["entry_stages"] else [f"{u}-cr" for u in ups(sid)]
        rec = {"id": f"{sid}-cr", "action": "add", "up": up + list(extra_up)}
        if sid == L.SLICE_STAGE:
            plan = os.path.join(self.root, f"slice-1-cr-{self.stamp}.md")
            write_text(plan, "# Slice 1, CR-1 addendum\n")
            rec.update(slice="S1", plan_path=plan)
        return rec

    def run_full_change(self, start=None, overrides=None):
        overrides = overrides or {}
        go = False
        for sid in ORDER:
            go = go or start is None or sid == start
            if go:
                self.write_delta(sid, overrides.get(sid, [self.chain_record(sid)]))
