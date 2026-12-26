"""Shared helpers for the prd:change scripts: hashing, stage graph, manifest and delta loading, ID sets."""
from __future__ import annotations

import datetime
import glob
import hashlib
import json
import os
import re
import sys

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import prd_scope_model as SM  # noqa: E402

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The prd root. Each stage's 'script' in stages.json is a path from here.
PRD_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))
STAGES_PATH = os.path.join(SKILL_DIR, "stages.json")
DELTA_SCHEMA = "prd.change-delta.v1"
CR_SCHEMA = "prd.change-request.v1"
MANIFEST_SCHEMA = "prd.change-links.v1"
ACTIONS = ("add", "revise", "retire")
SLICE_STAGE = "slice-plans"
# A map keyed by IDs, such as data-flows processes {"P.1": ...} and externals {"EXT.01": ...}.
ID_KEY = re.compile(r"^[A-Z][A-Z0-9]{0,5}[.-]\d+(?:\.\d+)*$")
_STAGES_NOTE = "stages.json gained this edge after the baseline manifest was written"


class ChangeError(Exception):
    """Domain error raised by prd:change library helpers and converted to SystemExit in CLI main()."""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canvas_pages(path, page_ids):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    found = {p.get("id"): p for p in doc.get("pages", [])}
    missing = [p for p in page_ids if p not in found]
    if missing:
        raise ChangeError(f"{path}: pages not found: {missing}")
    return [found[p] for p in page_ids]


def sha256_pages(path, page_ids):
    """Hash only the named canvas pages, so an edit on one page does not stale stages that read another."""
    body = json.dumps(canvas_pages(path, page_ids), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def artifact_hash(art, rebase=None):
    path = rebased(art["path"], rebase)
    if art.get("pages"):
        return sha256_pages(path, art["pages"])
    return sha256_file(path)


def rebased(path, rebase):
    if rebase:
        old, new = rebase
        if path.startswith(old):
            return new + path[len(old):]
    return path


def load_stages(path=STAGES_PATH):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    order = [s["id"] for s in sorted(doc["stages"], key=lambda s: s["n"])]
    edges = [(e["from"], e["to"]) for e in doc["edges"]]
    return doc, order, edges


def _append_missing_links(manifest, edges, have):
    known = {(link["from"], link["to"]) for link in manifest["links"]}
    for a, b in edges:
        if (a, b) not in known and a in have and b in have:
            manifest["links"].append({
                "from": a, "to": b, "class": "added", "status": "inferred",
                "pin": [], "evidence": [], "note": _STAGES_NOTE,
            })


def fill_stages(manifest, stages_path=STAGES_PATH):
    """Give the manifest empty entries and links for stages and edges stages.json gained after it was written."""
    sdoc, order, edges = load_stages(stages_path)
    have = {s["id"] for s in manifest["stages"]}
    new = [s for s in sdoc["stages"] if s["id"] not in have]
    for stage in new:
        manifest["stages"].append({"id": stage["id"], "n": stage["n"], "skill": stage["skill"], "artifacts": []})
        have.add(stage["id"])
    _append_missing_links(manifest, edges, have)
    if new:
        manifest["stages"].sort(key=lambda s: order.index(s["id"]) if s["id"] in order else len(order))
        for n, stage in enumerate(manifest["stages"], 1):
            stage["n"] = n
    return manifest


def downstream(edges, start):
    """Every stage reachable from the start stages, start excluded."""
    seen, todo = set(), list(start)
    while todo:
        u = todo.pop()
        for a, b in edges:
            if a == u and b not in seen:
                seen.add(b)
                todo.append(b)
    return seen - set(start)


def ancestors(edges, stage):
    seen, todo = set(), [stage]
    while todo:
        u = todo.pop()
        for a, b in edges:
            if b == u and a not in seen:
                seen.add(a)
                todo.append(a)
    return seen


def load_object(path, what):
    """The parsed JSON object in a file. Raises ChangeError naming the file when unreadable or not an object."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ChangeError(f"{what} {path} cannot be read as JSON: {exc}")
    if not isinstance(doc, dict):
        raise ChangeError(f"{what} {path} is not a JSON object")
    return doc


def load_manifest(path):
    manifest = load_object(path, "manifest")
    if manifest.get("_schema") != MANIFEST_SCHEMA:
        raise ChangeError(f"{path}: not a {MANIFEST_SCHEMA} manifest")
    return manifest


def _manifest_candidate_stamp(path, project, name_re):
    match = name_re.match(os.path.basename(path))
    if not match:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("_schema") != MANIFEST_SCHEMA or doc.get("project") != project:
        return None
    return doc.get("produced_at") or match.group(1)


def _scan_manifest_folder(folder, seen, spec):
    project, name_re, pattern, own = spec
    found = []
    for candidate in glob.glob(os.path.join(folder, pattern)):
        abs_p = os.path.abspath(candidate)
        if abs_p in seen:
            continue
        seen.add(abs_p)
        stamp = _manifest_candidate_stamp(abs_p, project, name_re)
        if stamp and stamp > own:
            found.append((stamp, abs_p))
    return found


def newer_manifests(manifest, manifest_path, folders=()):
    """Manifests of the same project that are newer than this one, oldest first, as (stamp, path)."""
    project = manifest.get("project")
    if not project or not manifest_path:
        return []
    name_re = re.compile(r"^change-links-" + re.escape(str(project)) + r"-(\d{8}T\d{6}Z)\.json$")
    here = os.path.abspath(manifest_path)
    mine = name_re.match(os.path.basename(here))
    own = manifest.get("produced_at") or (mine.group(1) if mine else "")
    seen, out = {here}, []
    spec = (project, name_re, f"change-links-{glob.escape(str(project))}-*.json", own)
    for folder in [os.path.dirname(here), manifest.get("root")] + list(folders):
        if folder and os.path.isdir(folder):
            out.extend(_scan_manifest_folder(folder, seen, spec))
    return sorted(out)


def stale_base_issue(manifest, manifest_path, folders=()):
    """The C2 issue for a manifest that is not the newest of its project, or None."""
    newer = newer_manifests(manifest, manifest_path, folders)
    if not newer:
        return None
    return (
        "C2",
        f"{os.path.basename(manifest_path)} is not the newest manifest of project {manifest.get('project')}. "
        f"{len(newer)} newer: {os.path.basename(newer[-1][1])} is the newest. Another change was folded "
        "from this base. Start again from the newest manifest: rerun impact.py and write the deltas against it.",
    )


def load_cr(path):
    cr = load_object(path, "change request")
    if cr.get("_schema") != CR_SCHEMA:
        raise ChangeError(f"{path}: not a {CR_SCHEMA} change request")
    return cr


def find_deltas(root, cr_id):
    """Delta files for one change request, named change-delta-<stage>-<CR>-<stamp>.json under root."""
    out = []
    for path in sorted(glob.glob(os.path.join(root, f"change-delta-*-{cr_id}-*.json"))):
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if doc.get("_schema") == DELTA_SCHEMA and doc.get("cr") == cr_id:
            out.append((path, doc))
    return out


def _is_id_field(key, value):
    is_key = key in ("id", "definition_key") or key.endswith("_id")
    return is_key and isinstance(value, (str, int)) and not isinstance(value, bool)


def collect_ids(obj, out=None):
    """Every value under an 'id' or '*_id' key, plus dict keys shaped like IDs."""
    if out is None:
        out = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            if _is_id_field(key, value):
                out.add(str(value))
            if ID_KEY.match(key):
                out.add(key)
            collect_ids(value, out)
    elif isinstance(obj, list):
        for item in obj:
            collect_ids(item, out)
    return out


def _doc_stage_ids(doc, base):
    if not isinstance(doc, dict):
        return collect_ids(doc)
    schema = doc.get("_schema")
    if schema == DELTA_SCHEMA:
        return {str(r["id"]) for r in doc.get("records", [])}
    if schema == SM.CONTEXT_SCHEMA or base == SM.CONTEXT_FILE:
        return SM.ContextModel.from_dict(doc).stage_cite_ids()
    if schema == SM.USE_CASE_SCHEMA or base == SM.USE_CASE_FILE:
        return SM.UseCases.from_dict(doc).stage_cite_ids()
    return collect_ids(doc)


def stage_ids(art, rebase=None):
    """Collect citeable IDs from a stage artifact, delegating scope models to prd_scope_model."""
    path = rebased(art["path"], rebase)
    if path.endswith(".md"):
        return set()
    if art.get("pages"):
        return collect_ids(canvas_pages(path, art["pages"]))
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    return _doc_stage_ids(doc, os.path.basename(path))


def utc_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def write_new(path, text):
    """Refuse to overwrite. Atomically publish text to path via temp file and hard link."""
    if os.path.exists(path):
        raise ChangeError(f"refusing to overwrite {path}")
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "x", encoding="utf-8") as fh:
            fh.write(text)
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise ChangeError(f"refusing to overwrite {path}")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def action_problem(record):
    """The error text for a record whose action is not one of ACTIONS, or None."""
    act = record.get("action", "add")
    if act not in ACTIONS:
        return f"{record.get('id')}: unknown action {act!r}. Use one of {', '.join(ACTIONS)}."
    return None


def _pointer_step(cur, raw_part):
    if re.search(r"~(?![01])", raw_part):
        raise ValueError("Invalid JSON pointer escape")
    part = raw_part.replace("~1", "/").replace("~0", "~")
    if isinstance(cur, list):
        if not re.fullmatch(r"0|[1-9][0-9]*", part):
            raise ValueError("Array reference needs a nonnegative canonical index")
        return cur[int(part)]
    if isinstance(cur, dict):
        return cur[part]
    raise ValueError("Pointer traverses a scalar")


def json_pointer(doc, pointer):
    """Resolve a JSON pointer by the rules of scripts/check-evidence.py."""
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        raise ValueError("JSON pointer must be empty or start with /")
    cur = doc
    for part in pointer.split("/")[1:]:
        cur = _pointer_step(cur, part)
    return cur
