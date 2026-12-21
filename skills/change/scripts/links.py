"""Shared helpers for the prd:change scripts: hashing, stage graph, manifest and delta loading, ID sets."""
import glob
import hashlib
import json
import os
import re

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


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canvas_pages(path, page_ids):
    doc = json.load(open(path))
    found = {p.get("id"): p for p in doc.get("pages", [])}
    missing = [p for p in page_ids if p not in found]
    if missing:
        raise SystemExit(f"{path}: pages not found: {missing}")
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
    d = json.load(open(path))
    order = [s["id"] for s in sorted(d["stages"], key=lambda s: s["n"])]
    edges = [(e["from"], e["to"]) for e in d["edges"]]
    return d, order, edges


def fill_stages(manifest, stages_path=STAGES_PATH):
    """Give the manifest an empty entry for each stage that stages.json gained after the manifest was written.

    The change is in memory. fold.py and seed.py write it into the next manifest.
    """
    sdoc, order, edges = load_stages(stages_path)
    have = {s["id"] for s in manifest["stages"]}
    new = [s for s in sdoc["stages"] if s["id"] not in have]
    if not new:
        return manifest
    for s in new:
        manifest["stages"].append({"id": s["id"], "n": s["n"], "skill": s["skill"], "artifacts": []})
    added = {s["id"] for s in new}
    known = {(l["from"], l["to"]) for l in manifest["links"]}
    for a, b in edges:
        if (a, b) not in known and (a in added or b in added):
            manifest["links"].append({"from": a, "to": b, "class": "added", "status": "inferred", "pin": [], "evidence": [],
                                      "note": "stages.json gained this edge after the baseline manifest was written"})
    manifest["stages"].sort(key=lambda s: order.index(s["id"]) if s["id"] in order else len(order))
    for n, s in enumerate(manifest["stages"], 1):
        s["n"] = n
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
    """The parsed JSON object in a file. Ends with a message that names the file when it cannot be read or is not an object."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit(f"{what} {path} cannot be read as JSON: {e}")
    if not isinstance(doc, dict):
        raise SystemExit(f"{what} {path} is not a JSON object")
    return doc


def load_manifest(path):
    m = load_object(path, "manifest")
    if m.get("_schema") != MANIFEST_SCHEMA:
        raise SystemExit(f"{path}: not a {MANIFEST_SCHEMA} manifest")
    return m


def newer_manifests(manifest, manifest_path, folders=()):
    """Manifests of the same project that are newer than this one, oldest first, as (stamp, path).

    A fold from any manifest but the newest forks the chain: two changes would each fold from one base
    and neither would see the other. Looks beside the manifest, in its root and in the given folders.
    The produced_at inside a file decides. The file name only picks the candidates.
    """
    project = manifest.get("project")
    if not project or not manifest_path:
        return []
    name = re.compile(r"^change-links-" + re.escape(str(project)) + r"-(\d{8}T\d{6}Z)\.json$")
    here = os.path.abspath(manifest_path)
    mine = name.match(os.path.basename(here))
    own = manifest.get("produced_at") or (mine.group(1) if mine else "")
    seen, out = {here}, []
    for folder in [os.path.dirname(here), manifest.get("root")] + list(folders):
        if not folder or not os.path.isdir(folder):
            continue
        for p in glob.glob(os.path.join(folder, f"change-links-{glob.escape(str(project))}-*.json")):
            p = os.path.abspath(p)
            m = name.match(os.path.basename(p))
            if p in seen or not m:
                continue
            seen.add(p)
            try:
                with open(p) as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            if not isinstance(doc, dict) or doc.get("_schema") != MANIFEST_SCHEMA or doc.get("project") != project:
                continue
            stamp = doc.get("produced_at") or m.group(1)
            if stamp > own:
                out.append((stamp, p))
    return sorted(out)


def stale_base_issue(manifest, manifest_path, folders=()):
    """The C2 issue for a manifest that is not the newest of its project, or None."""
    newer = newer_manifests(manifest, manifest_path, folders)
    if not newer:
        return None
    return ("C2", f"{os.path.basename(manifest_path)} is not the newest manifest of project {manifest.get('project')}. "
                  f"{len(newer)} newer: {os.path.basename(newer[-1][1])} is the newest. Another change was folded "
                  "from this base. Start again from the newest manifest: rerun impact.py and write the deltas against it.")


def load_cr(path):
    cr = load_object(path, "change request")
    if cr.get("_schema") != CR_SCHEMA:
        raise SystemExit(f"{path}: not a {CR_SCHEMA} change request")
    return cr


def find_deltas(root, cr_id):
    """Delta files for one change request, named change-delta-<stage>-<CR>-<stamp>.json under root."""
    out = []
    for p in sorted(glob.glob(os.path.join(root, f"change-delta-*-{cr_id}-*.json"))):
        d = json.load(open(p))
        if d.get("_schema") == DELTA_SCHEMA and d.get("cr") == cr_id:
            out.append((p, d))
    return out


def collect_ids(obj, out=None):
    """Every value under an 'id' or '*_id' key, plus dict keys shaped like IDs. Generic, so any stage file works."""
    if out is None:
        out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if (k in ("id", "definition_key") or k.endswith("_id")) and isinstance(v, (str, int)) \
                    and not isinstance(v, bool):
                out.add(str(v))
            if ID_KEY.match(k):
                out.add(k)
            collect_ids(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_ids(v, out)
    return out


def stage_ids(art, rebase=None):
    path = rebased(art["path"], rebase)
    if path.endswith(".md"):
        return set()
    if art.get("pages"):
        return collect_ids(canvas_pages(path, art["pages"]))
    doc = json.load(open(path))
    if isinstance(doc, dict) and doc.get("_schema") == DELTA_SCHEMA:
        # A folded delta is a stage artifact. Its IDs are its records, not every id inside a body.
        return {str(r["id"]) for r in doc.get("records", [])}
    return collect_ids(doc)


def utc_stamp():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def write_new(path, text):
    """Refuse to overwrite. Every output gets a new stamped name.

    The text goes to a temporary file first and a hard link publishes it, so the final path holds the whole text or
    nothing, and a second writer of the same path fails instead of replacing it.
    """
    if os.path.exists(path):
        raise SystemExit(f"refusing to overwrite {path}")
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "x") as f:
            f.write(text)
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise SystemExit(f"refusing to overwrite {path}")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def action_problem(record):
    """The error text for a record whose action is not one of ACTIONS, or None."""
    act = record.get("action", "add")
    if act not in ACTIONS:
        return f"{record.get('id')}: unknown action {act!r}. Use one of {', '.join(ACTIONS)}."
    return None


def json_pointer(doc, pointer):
    """Resolve a JSON pointer by the rules of scripts/check-evidence.py: empty tokens are keys, an array index is canonical."""
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        raise ValueError("JSON pointer must be empty or start with /")
    cur = doc
    for part in pointer.split("/")[1:]:
        if re.search(r"~(?![01])", part):
            raise ValueError("Invalid JSON pointer escape")
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", part):
                raise ValueError("Array reference needs a nonnegative canonical index")
            cur = cur[int(part)]
        elif isinstance(cur, dict):
            cur = cur[part]
        else:
            raise ValueError("Pointer traverses a scalar")
    return cur
