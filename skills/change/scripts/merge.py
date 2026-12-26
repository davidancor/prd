"""Write one merged copy of a stage: its baseline plus every delta, for the stage's generator to read.

  python3 merge.py --manifest <change-links.json> --stage <id> [--cr <change-request.json>] --out-dir <dir>

Sources, in order: the stage's baseline and regenerated artifacts in the manifest, the folded
deltas in the manifest, then the newest delta of --cr. Each record goes to the first matching
target in stages.json merge_targets (and subsequent targets when and_next is set).
The merged copy is a generator input, never a stage artifact.
"""
from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass
import fnmatch
import json
import os
import re
import shutil
import sys
import tempfile
from types import MappingProxyType
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state  # noqa: E402

STAGE_FILES = "stage-files.json"
PROVENANCE = "merge-provenance.json"
EFFECTS = "stage-effects.json"
EFFECTS_TARGET = MappingProxyType({"effects": True, "pointer": "/records"})
_MERGE_KEYS = ("stage", "cr", "stages_path")
_WRITE_COPY_KEYS = ("stage", "cr", "folder", "stages_path")


@dataclass(frozen=True)
class RecordTarget:
    """First data target of a record, whether its element exists in docs, and its current keys."""

    target: dict
    artifact: str
    element_id: str
    mode: str
    exists: bool
    existing_keys: frozenset[str]
    id_key: Optional[str]


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def element_id(target, rid):
    pre = target.get("strip_prefix", "")
    return rid[len(pre):] if pre and rid.startswith(pre) else rid


def find(lst, key, eid):
    return next((i for i, e in enumerate(lst) if isinstance(e, dict) and str(e.get(key)) == eid), None)


def typed_id(lst, key, eid):
    """Keep the element's ID type. House of Quality ec_id values are integers."""
    ints = [e.get(key) for e in lst if isinstance(e, dict) and isinstance(e.get(key), int)]
    return int(eid) if ints and eid.isdigit() else eid


def target_for(targets, docs, rid):
    """The first data target of a record, or None when the record lands in stage-effects.json."""
    for target in targets:
        if re.match(target["ids"], rid):
            if target.get("effects"):
                return None
            name = next((n for n in docs if fnmatch.fnmatch(n, target["artifact"])), None)
            return (target, name) if name else None
    return None


def _holds(doc, target):
    """True when the file has the place a target writes to."""
    try:
        place = L.json_pointer(doc, target["pointer"])
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    is_map = ("value_key" in target or target.get("mode") == "map_key") and target.get("mode") != "list_item"
    return isinstance(place, dict) if is_map else isinstance(place, (list, dict))


def targets_for(targets, docs, rid):
    """Every (target, artifact name) a record lands in, respecting if_present and and_next."""
    out = []
    for target in targets:
        if not re.match(target["ids"], rid):
            continue
        if target.get("effects"):
            out.append((target, EFFECTS))
        else:
            name = next((n for n in docs if fnmatch.fnmatch(n, target["artifact"])), None)
            if not name or (target.get("if_present") and not _holds(docs[name], target)):
                continue
            out.append((target, name))
        if not target.get("and_next"):
            break
    return out


def same(a, b, fields):
    return all(a.get(f) == b.get(f) for f in fields)


def _inspect_list_target(place, target, record):
    eid = element_id(target, str(record["id"]))
    mode = target.get("mode", "list")
    keys = target.get("keys")
    if keys:
        body = record.get("body") or {}
        idx = next((i for i, e in enumerate(place) if isinstance(e, dict) and same(e, body, keys)), None)
        id_key = None
    else:
        id_key = target.get("id_key", "id")
        idx = find(place, id_key, eid)
    existing = frozenset(place[idx].keys()) if idx is not None and isinstance(place[idx], dict) else frozenset()
    return mode, idx is not None, existing, id_key


def _inspect_place(place, target, record):
    eid = element_id(target, str(record["id"]))
    mode = target.get("mode")
    if mode == "list_item":
        ok_int = target.get("as") != "int" or eid.isdigit()
        val = int(eid) if target.get("as") == "int" and eid.isdigit() else eid
        return "list_item", isinstance(place, list) and ok_int and val in place, frozenset(), None
    if mode == "set_field":
        return "set_field", False, frozenset(), target.get("id_key", "id")
    if mode == "map_key" or isinstance(place, dict):
        kind = "map_key" if mode == "map_key" else "value_key"
        exists = isinstance(place, dict) and eid in place
        keys = frozenset(place[eid].keys()) if exists and isinstance(place[eid], dict) else frozenset()
        return kind, exists, keys, None
    if isinstance(place, list):
        return _inspect_list_target(place, target, record)
    return None


def inspect_record(docs: dict, targets: list, record: dict) -> Optional[RecordTarget]:
    """Locate a record's first data target, whether its element exists in docs, and its current keys."""
    rid = str(record["id"])
    hits = targets_for(targets, docs, rid)
    if not hits or hits[0][0].get("effects"):
        return None
    target, name = hits[0]
    try:
        place = L.json_pointer(docs[name], target["pointer"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    found = _inspect_place(place, target, record)
    if found is None:
        return None
    mode, exists, existing_keys, id_key = found
    return RecordTarget(
        target=target, artifact=name, element_id=element_id(target, rid),
        mode=mode, exists=exists, existing_keys=existing_keys, id_key=id_key,
    )


def _has(doc, pointer):
    try:
        L.json_pointer(doc, pointer)
        return True
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def apply_record(doc, *args):
    """Apply one record to one target: apply_record(doc, name, target, record, errors)."""
    name, target, record, errors = args
    rid = str(record["id"])
    try:
        return _apply_record(doc, (name, target, record), errors)
    except (KeyError, IndexError, TypeError, ValueError):
        pointers = [target["pointer"]] + [p for k in ("split", "append", "remove") for p in target.get(k, {}).values()]
        missing = next((p for p in pointers if not _has(doc, p)), target["pointer"])
        errors.append(f"{rid} has the target {name}{missing}, which the file lacks")
        return None


def _dict_value(target, eid, body):
    if "value_key" in target:
        return body.get(target["value_key"])
    if eid in body:
        return body[eid]
    return body.get("value")


def _apply_list_item(lst, spec, errors):
    target, record, where = spec
    rid, act = str(record["id"]), record.get("action", "add")
    eid = element_id(target, rid)
    value = int(eid) if target.get("as") == "int" else eid
    if not isinstance(lst, list):
        raise TypeError(where)
    if act == "add":
        if value in lst:
            errors.append(f"{rid} is added but {where} already holds {value}")
            return None
        lst.append(value)
    elif act == "retire":
        if value not in lst:
            errors.append(f"{rid} is retired but {where} lacks {value}")
            return None
        lst.remove(value)
    else:
        errors.append(f"{rid}: a plain value in {where} can be added or retired, not revised")
        return None
    return act


def _apply_set_field(lst, spec, errors):
    target, record, where = spec
    rid, key, bad = str(record["id"]), target.get("id_key", "id"), []
    for target_id, value in record.get("body", {}).get(target["map"], {}).items():
        idx = find(lst, key, target_id)
        if idx is None:
            bad.append(target_id)
        else:
            lst[idx][target["field"]] = copy.deepcopy(value)
    if bad:
        errors.append(f"{rid} sets {target['field']} on elements {where} lacks: " + ", ".join(bad[:8]))
        return None
    return "set_field"


def _apply_map(place, spec, errors):
    target, record, where = spec
    rid, act = str(record["id"]), record.get("action", "add")
    eid = element_id(target, rid)
    if act in ("retire", "revise") and eid not in place:
        errors.append(f"{rid} is {act}d but {where} lacks it")
        return None
    if act == "add" and eid in place:
        errors.append(f"{rid} is added but {where} already has it")
        return None
    if act == "retire":
        del place[eid]
    else:
        place[eid] = _dict_value(target, eid, record.get("body") or {})
    return act


def _prepare_body(doc, spec):
    target, body, eid, act = spec
    for field in target.get("drop", []):
        body.pop(field, None)
    for field in target.get("json_string", []):
        if field in body and not isinstance(body[field], str):
            body[field] = json.dumps(body[field])
    for field, ptr in target.get("split", {}).items():
        side = L.json_pointer(doc, ptr)
        if act == "retire":
            side.pop(eid, None)
        elif field in body:
            side[eid] = body.pop(field)
    return body


def _apply_arrows(doc, spec, errors):
    target, body, eid, rid, act = spec
    match = target.get("match", [])
    for field, ptr in target.get("remove", {}).items():
        side = L.json_pointer(doc, ptr)
        for gone in body.pop(field, []):
            idx = next((i for i, e in enumerate(side) if same(e, gone, match)), None)
            if idx is None:
                errors.append(f"{rid} replaces an arrow that {ptr} lacks: " + json.dumps({f: gone.get(f) for f in match}))
                return False
            del side[idx]
    for field, ptr in target.get("append", {}).items():
        side = L.json_pointer(doc, ptr)
        if act == "retire":
            side[:] = [e for e in side if eid not in [e.get(f) for f in target.get("ends", [])]]
        for item in body.pop(field, []):
            if not any(same(e, item, match) for e in side):
                side.append(item)
    return True


def _commit_list_entry(lst, spec, errors):
    idx, elem, target, rid, act, where = spec
    if act == "add" and idx is not None and target.get("mode") == "upsert":
        lst[idx] = elem
        return "upsert"
    if act == "add":
        if idx is not None:
            errors.append(f"{rid} is added but {where} already has it")
            return None
        lst.append(elem)
    elif act == "revise":
        if idx is None:
            errors.append(f"{rid} is revised but {where} lacks it")
            return None
        lst[idx] = elem
    elif act == "retire":
        if idx is None:
            errors.append(f"{rid} is retired but {where} lacks it")
            return None
        del lst[idx]
    return act


def _apply_list_entry(doc, spec, errors):
    lst, target, record, where = spec
    rid, act = str(record["id"]), record.get("action", "add")
    eid = element_id(target, rid)
    body = _prepare_body(doc, (target, copy.deepcopy(record.get("body", {})), eid, act))
    if not _apply_arrows(doc, (target, body, eid, rid, act), errors):
        return None
    keys = target.get("keys")
    if keys:
        idx = next((i for i, e in enumerate(lst) if isinstance(e, dict) and same(e, body, keys)), None)
        elem = body
    else:
        key = target.get("id_key", "id")
        idx = find(lst, key, eid)
        elem = {**body, key: typed_id(lst, key, eid)}
    return _commit_list_entry(lst, (idx, elem, target, rid, act, where), errors)


def _apply_record(doc, spec, errors):
    name, target, record = spec
    where = f"{name}{target['pointer']}"
    lst = L.json_pointer(doc, target["pointer"])
    mode = target.get("mode")
    if mode == "list_item":
        return _apply_list_item(lst, (target, record, where), errors)
    if mode == "set_field":
        return _apply_set_field(lst, (target, record, where), errors)
    if mode == "map_key" and not isinstance(lst, dict):
        raise TypeError(where)
    if isinstance(lst, dict):
        return _apply_map(lst, (target, record, where), errors)
    return _apply_list_entry(doc, (lst, target, record, where), errors)


def is_data(art):
    """A JSON artifact that is not a canvas."""
    return art["path"].endswith(".json") and not art["path"].endswith(".openflow.json") and not art.get("pages")


def _unpack_args(args, options, keys):
    opts = {}
    if len(args) > len(keys):
        raise TypeError(f"expected at most {len(keys) + 1} positional arguments")
    for key, val in zip(keys, args):
        opts[key] = val
    for key, val in options.items():
        if key not in keys:
            raise TypeError(f"unexpected keyword argument {key!r}")
        opts[key] = val
    return opts


def _resolve_stage_artifacts(manifest, stage, cr_and_path):
    cr, stages_path = cr_and_path
    arts = list(next(s for s in manifest["stages"] if s["id"] == stage)["artifacts"])
    open_paths = set()
    if cr:
        st = compute_state(manifest, cr, stages_path=stages_path)
        for delta in st["deltas"].get(stage, []):
            regen = delta["doc"].get("regenerated", [])
            replaced = {r for g in regen for r in g.get("replaces", [])}
            arts = [a for a in arts if a["path"] not in replaced]
            for item in regen:
                entry = {"path": item["path"], "sha256": item["sha256"], "kind": "regenerated", "cr": cr["id"]}
                if item.get("absorbs_folded"):
                    entry["absorbs_folded"] = True
                arts.append(entry)
            arts.append({"path": delta["path"], "sha256": delta["sha256"], "kind": "delta", "cr": cr["id"]})
            open_paths.add(delta["path"])
    return arts, open_paths


def _load_stage_sources(stage, bases, delta_docs):
    docs, sources, origin = {}, [], {}
    for art in bases:
        if is_data(art):
            name = os.path.basename(art["path"])
            if name in origin:
                raise L.ChangeError(
                    f"{stage}: two artifacts share the file name {name}: {origin[name]} and {art['path']}. "
                    "A merged copy holds one file per name."
                )
            origin[name] = art["path"]
            docs[name] = _read_json(art["path"])
            sources.append({"path": art["path"], "sha256": L.sha256_file(art["path"])})
    for path, _ in delta_docs:
        sources.append({"path": path, "sha256": L.sha256_file(path)})
    return docs, sources


def _append_effect(docs, stage, item):
    rid, act, rec, doc_delta = item
    docs.setdefault(EFFECTS, {"_schema": "prd.stage-effects.v1", "stage": stage, "records": []})
    docs[EFFECTS]["records"].append({
        "id": rid, "kind": rec.get("kind"), "action": act,
        "body": rec.get("body", {}), "cr": doc_delta.get("cr"),
    })
    return act


def _rollback_docs(docs, before, names):
    for name in names:
        if name in before:
            docs[name] = before[name]
        else:
            docs.pop(name, None)


def _apply_hits(docs, stage, item):
    path, doc_delta, record, hits = item
    rid, act = str(record["id"]), record.get("action", "add")
    hit_names = {n for _, n in hits}
    before = {n: copy.deepcopy(docs[n]) for n in hit_names if n in docs}
    rejected, done_hits = [], []
    for target, name in hits:
        done = _append_effect(docs, stage, (rid, act, record, doc_delta)) if name == EFFECTS else apply_record(docs[name], name, target, record, rejected)
        if done:
            done_hits.append({"id": rid, "action": done, "artifact": name, "pointer": target.get("pointer", "/records"), "delta": os.path.basename(path)})
    if rejected:
        _rollback_docs(docs, before, hit_names)
    return done_hits, rejected


def _check_ambiguous_targets(docs, targets):
    errors = []
    for pattern in sorted({t["artifact"] for t in targets if "artifact" in t}):
        names = [n for n in docs if fnmatch.fnmatch(n, pattern)]
        if len(names) > 1:
            errors.append(f"the copy holds {len(names)} files for {pattern}: " + ", ".join(names))
    return errors


def _apply_delta_record(docs, ctx, item):
    stage, targets, open_paths, buckets = ctx
    path, delta, rec = item
    applied, not_merged, errors, folded_errors, unread = buckets
    sink = errors if path in open_paths else folded_errors
    rid = str(rec["id"])
    bad = L.action_problem(rec)
    if bad:
        sink.append(bad)
        return
    hits = targets_for(targets, docs, rid)
    if not hits and rec.get("kind") == "stage_effect" and targets:
        hits = [(EFFECTS_TARGET, EFFECTS)]
    if not hits:
        not_merged.append({"id": rid, "delta": os.path.basename(path)})
        if path in open_paths and rec.get("body"):
            unread.append(rid)
        return
    done_hits, rejected = _apply_hits(docs, stage, (path, delta, rec, hits))
    (sink if rejected else applied).extend(rejected or done_hits)


def _apply_all_deltas(docs, ctx, delta_docs):
    stage, targets, open_paths = ctx
    buckets = ([], [], _check_ambiguous_targets(docs, targets), [], [])
    for path, delta in delta_docs:
        for rec in delta.get("records", []):
            _apply_delta_record(docs, (stage, targets, open_paths, buckets), (path, delta, rec))
    return buckets


def _collect_changed_ids(open_docs, targets, docs):
    changed = []
    for _, delta in open_docs:
        for rec in delta.get("records", []):
            rid = str(rec["id"])
            hits = [h for h in targets_for(targets, docs, rid) if not h[0].get("effects")]
            for item_id in [rid] + [element_id(t, rid) for t, _ in hits]:
                if item_id not in changed:
                    changed.append(item_id)
    return changed


def _stage_files_doc(stage, bases, delta_docs):
    return {
        "_schema": "prd.stage-files.v1",
        "stage": stage,
        "artifacts": [
            {
                "path": a["path"], "sha256": L.artifact_hash(a), "kind": a.get("kind", "baseline"),
                **({"pages": a["pages"]} if a.get("pages") else {}),
            }
            for a in bases
        ],
        "records": [
            {**r, "cr": d.get("cr"), "delta": os.path.basename(p)}
            for p, d in delta_docs
            for r in d.get("records", [])
        ],
    }


def _partition_artifacts(arts, open_paths):
    cut = max([i for i, a in enumerate(arts) if a.get("kind") == "regenerated" and a.get("absorbs_folded")], default=-1)
    cut_cr = arts[cut].get("cr") if cut >= 0 else None
    gone = lambda i, a: a.get("kind") == "delta" and (i < cut or (cut_cr and a.get("cr") == cut_cr))
    absorbed = [a["path"] for i, a in enumerate(arts) if gone(i, a)]
    bases = [a for a in arts if a.get("kind") != "delta"]
    delta_docs = [(a["path"], _read_json(a["path"])) for i, a in enumerate(arts) if a.get("kind") == "delta" and not gone(i, a)]
    open_docs = [(a["path"], _read_json(a["path"])) for a in arts if a["path"] in open_paths]
    return absorbed, bases, delta_docs, open_docs


def merge(manifest, *args, **options):
    """Merge a stage's baseline artifacts and deltas: merge(manifest, stage, cr=None, stages_path=...)."""
    opts = _unpack_args(args, options, _MERGE_KEYS)
    stage, cr, stages_path = opts["stage"], opts.get("cr"), opts.get("stages_path", L.STAGES_PATH)
    sdoc = _read_json(stages_path)
    L.fill_stages(manifest, stages_path)
    targets = sdoc.get("merge_targets", {}).get(stage) or []
    arts, open_paths = _resolve_stage_artifacts(manifest, stage, (cr, stages_path))
    absorbed, bases, delta_docs, open_docs = _partition_artifacts(arts, open_paths)
    docs, sources = _load_stage_sources(stage, bases, delta_docs)
    applied, not_merged, errors, folded_errors, unread = _apply_all_deltas(docs, (stage, targets, open_paths), delta_docs)
    changed = _collect_changed_ids(open_docs, targets, docs)
    if not targets:
        unread, not_merged = [], []
        docs[STAGE_FILES] = _stage_files_doc(stage, bases, delta_docs)
    prov = {
        "_schema": "prd.change-merge.v1", "stage": stage, "cr": cr["id"] if cr else None,
        "sources": sources, "absorbed": absorbed, "applied": applied, "not_merged": not_merged,
        "errors": errors, "folded_errors": folded_errors, "change_records": changed, "unread_change_records": unread,
    }
    return docs, prov


def write_copy(manifest, *args, **options):
    """Write the merged copy into a new folder: write_copy(manifest, stage, cr, folder, stages_path=...)."""
    opts = _unpack_args(args, options, _WRITE_COPY_KEYS)
    stage, cr, folder = opts["stage"], opts["cr"], opts["folder"]
    stages_path = opts.get("stages_path", L.STAGES_PATH)
    docs, prov = merge(manifest, stage, cr, stages_path=stages_path)
    if prov["errors"]:
        raise L.ChangeError(f"merge of {stage} failed: " + "; ".join(prov["errors"]))
    if os.path.exists(folder):
        raise L.ChangeError(f"refusing to overwrite {folder}")
    parent = os.path.dirname(os.path.abspath(folder))
    os.makedirs(parent, exist_ok=True)
    staged = tempfile.mkdtemp(dir=parent, prefix=os.path.basename(folder) + ".", suffix=".tmp")
    try:
        for name, doc in docs.items():
            L.write_new(os.path.join(staged, name), json.dumps(doc, indent=1) + "\n")
        L.write_new(os.path.join(staged, PROVENANCE), json.dumps(prov, indent=1) + "\n")
        os.rename(staged, folder)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return folder


def _parse_merge_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--cr")
    ap.add_argument("--out-dir", required=True)
    return ap.parse_args()


def main():
    args = _parse_merge_cli()
    try:
        manifest = L.load_manifest(args.manifest)
        cr = L.load_cr(args.cr) if args.cr else None
        _, prov = merge(manifest, args.stage, cr)
        if prov["errors"]:
            for err in prov["errors"]:
                print("ERROR", err)
            sys.exit(1)
        out_name = f"merged-{args.stage}-{prov['cr'] or 'baseline'}-{L.utc_stamp()}"
        folder = write_copy(manifest, args.stage, cr, os.path.join(args.out_dir, out_name))
    except L.ChangeError as exc:
        raise SystemExit(str(exc))
    print(folder)
    print(f"applied {len(prov['applied'])}, not merged {len(prov['not_merged'])}, errors in folded changes {len(prov['folded_errors'])}")
    for err in prov["folded_errors"]:
        print("FOLDED ERROR", err)


if __name__ == "__main__":
    main()
