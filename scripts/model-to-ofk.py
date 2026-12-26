#!/usr/bin/env python3
"""Turn a scope model JSON into OpenFlow DSL, one frame per view.

  python3 model-to-ofk.py <model.json|dir> check
  python3 model-to-ofk.py <model.json|dir> context|actors|include|extend|diagram|functions [--out DIR]
  python3 model-to-ofk.py <model.json|dir> context|actors|include|extend|diagram|functions --viewer <viewer> [--out-dir DIR]

`check` prints model errors and exits 1 if any. A view prints its DSL to stdout,
or writes <view>[-N].dsl files to --out. Views over MAX_NODES split into parts.
Accepts either a combined use-case-model.json or split context-model.json + use-case-model.json.
With --viewer mermaid, plantuml, drawio, excalidraw, custom or none, a view writes
<view>-<stamp>.openflow.json and the viewer file with the same stem to --out-dir
(the current folder when --out-dir is absent), and needs no Node. --viewer openflowkit
is the same as no --viewer. The viewers are in ../skills/change/scripts/diagram_adapters.py.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "change" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import prd_scope_model as SM  # noqa: E402

VIEWS = ("context", "actors", "include", "extend", "diagram", "functions")
_CTX_KEYS = ("system", "externals", "interactions")
_UC_KEYS = ("actors", "use_cases", "includes", "extends", "external_facts")


def _merge_missing(base: dict, sibling: dict, keys: tuple[str, ...]) -> dict:
    merged = dict(base)
    for key in keys:
        if not merged.get(key) and sibling.get(key):
            merged[key] = sibling[key]
    return merged


def _find_in_dir(folder: Path, exact: str, pattern: str) -> Path | None:
    direct = folder / exact
    if direct.is_file():
        return direct
    stamped = sorted(p for p in folder.glob(pattern) if p.is_file())
    return stamped[-1] if stamped else None


def _is_context_only_file(path: Path, raw: dict) -> bool:
    schema = raw.get("schema") or raw.get("_schema")
    if schema == SM.CONTEXT_SCHEMA:
        return True
    if any(k in raw for k in _UC_KEYS):
        return False
    return (
        path.name == SM.CONTEXT_FILE
        or path.name.startswith("context-model-")
        or "externals" in raw
        or "interactions" in raw
        or "system" in raw
    )


def load(path: str | Path) -> dict:
    p = Path(path)
    if p.is_dir():
        ctx_p = _find_in_dir(p, SM.CONTEXT_FILE, "context-model-*.json")
        uc_p = _find_in_dir(p, SM.USE_CASE_FILE, "use-case-model-*.json")
        doc: dict = {}
        if ctx_p is not None:
            doc = _merge_missing(doc, json.loads(ctx_p.read_text(encoding="utf-8")), _CTX_KEYS)
        if uc_p is not None:
            doc = _merge_missing(doc, json.loads(uc_p.read_text(encoding="utf-8")), _UC_KEYS + ("system",))
        return doc
    doc = json.loads(p.read_text(encoding="utf-8"))
    if p.name == SM.CONTEXT_FILE and (p.parent / SM.USE_CASE_FILE).is_file():
        doc = _merge_missing(doc, json.loads((p.parent / SM.USE_CASE_FILE).read_text(encoding="utf-8")), _UC_KEYS)
    elif p.name == SM.USE_CASE_FILE and (p.parent / SM.CONTEXT_FILE).is_file():
        doc = _merge_missing(doc, json.loads((p.parent / SM.CONTEXT_FILE).read_text(encoding="utf-8")), _CTX_KEYS)
    return doc


def check(raw: dict) -> list[str]:
    return SM.check_combined_model(raw)


def _check_path(path: str | Path) -> list[str]:
    p = Path(path)
    if p.is_file():
        raw = json.loads(p.read_text(encoding="utf-8"))
        if _is_context_only_file(p, raw):
            return SM.check_context_model(raw)
    elif p.is_dir():
        ctx_p = _find_in_dir(p, SM.CONTEXT_FILE, "context-model-*.json")
        uc_p = _find_in_dir(p, SM.USE_CASE_FILE, "use-case-model-*.json")
        if ctx_p is not None and uc_p is None:
            return SM.check_context_model(json.loads(ctx_p.read_text(encoding="utf-8")))
    return check(load(p))


def build_frames(raw: dict, view: str) -> list[list[str]]:
    if view == "context":
        return SM.ContextModel.from_dict(raw).to_ofk_frames()
    sys_name = str((raw.get("system") or {}).get("name") or "")
    return SM.UseCases.from_dict(raw).to_ofk_frames(view, sys_name)


def _flag(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def _write_viewer(adapters: object, spec: dict, frames: list[list[str]]) -> None:
    pages = []
    for n, lines in enumerate(frames, 1):
        graph = adapters.parse_dsl("\n".join(lines) + "\n")
        pages.append((graph["title"] or f"{spec['view']} {n}", graph))
    title = f"{spec['sys_name']} {spec['view']}".strip()
    scene = adapters.scene_from_graphs(pages, title)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stem = Path(spec["out_dir"]) / f"{spec['view']}-{stamp}"
    viewer = spec["viewer"]
    target = stem.with_suffix(adapters.EXTENSIONS[viewer]) if viewer in adapters.EXTENSIONS else None
    adapters.SC.write_new(f"{stem}.openflow.json", json.dumps(scene, indent=1) + "\n")
    if viewer == "custom":
        adapters.run_custom(spec["command"], pages, str(target))
    elif target:
        adapters.SC.write_new(str(target), adapters.WRITERS[viewer](pages))
    print(f"{stem}.openflow.json")
    if target:
        print(target)


def _resolve_viewer_spec(adapters: object, argv: list[str], raw: dict) -> dict | None:
    if "--viewer" not in argv:
        raise adapters.BadInput("--out-dir needs --viewer")
    viewer_arg = _flag(argv, "--viewer")
    if not viewer_arg:
        raise adapters.BadInput("--viewer needs a value")
    viewer, command = adapters.resolve_viewer(viewer_arg, str(Path.cwd()))
    if viewer == "openflowkit":
        return None
    return {
        "view": argv[2],
        "viewer": viewer,
        "command": command,
        "out_dir": _flag(argv, "--out-dir") or ".",
        "sys_name": str((raw.get("system") or {}).get("name") or ""),
    }


class BadInputError(Exception):
    """Raised on invalid viewer CLI arguments."""


def _handle_viewer(argv: list[str], raw: dict, frames: list[list[str]]) -> bool:
    if "--viewer" not in argv and "--out-dir" not in argv:
        return False
    import diagram_adapters as adapters  # noqa: E402
    try:
        spec = _resolve_viewer_spec(adapters, argv, raw)
        if spec is None:
            return False
        _write_viewer(adapters, spec, frames)
        return True
    except adapters.BadInput as err:
        raise BadInputError(str(err)) from err


def _write_dsl_out(frames: list[list[str]], view: str, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for n, lines in enumerate(frames, 1):
        name = f"{view}-{n}.dsl" if len(frames) > 1 else f"{view}.dsl"
        target = out_dir / name
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(target)


def main(argv: list[str]) -> None:
    if len(argv) < 3 or argv[2] not in ("check", *VIEWS):
        sys.exit(__doc__)
    if argv[2] == "check":
        errs = _check_path(argv[1])
        print("\n".join(errs) or "ok")
        sys.exit(1 if errs else 0)
    raw = load(argv[1])
    frames = build_frames(raw, argv[2])
    try:
        if _handle_viewer(argv, raw, frames):
            return
    except BadInputError as err:
        print(f"BAD INPUT model-to-ofk: {err}", file=sys.stderr)
        sys.exit(2)
    if "--out" in argv:
        _write_dsl_out(frames, argv[2], Path(argv[argv.index("--out") + 1]))
    else:
        print("\n\n".join("\n".join(lines) for lines in frames))


if __name__ == "__main__":
    main(sys.argv)
