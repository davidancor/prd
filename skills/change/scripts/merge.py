"""Write one merged copy of a stage: its baseline plus every delta, for the stage's generator to read.

  python3 merge.py --manifest <change-links.json> --stage <id> [--cr <change-request.json>] --out-dir <dir>

Sources, in order: the stage's baseline and regenerated artifacts in the manifest, the folded
deltas in the manifest, then the newest delta of --cr. A file that delta registered with
delta.py --regenerated takes the place of the files it replaces, as it will after the fold. Each record goes to the first target in
stages.json merge_targets whose 'ids' pattern matches its ID:
  add     appends {body, id}. Fails if the ID is already there.
  revise  replaces the element with that ID by {body, id}. Fails if it is missing.
  retire  removes the element with that ID.
A target may set 'strip_prefix': the element ID is the record ID without it, so ALC.FR-0515
lands on element FR-0515. A target with 'mode': 'upsert' lets an add replace an element that
already exists. A target with 'json_string' lists fields stored as a JSON string, so an object
body value is encoded. A target with 'split' maps a body field to a top-level map: the field leaves
the element and lands in that map under the element ID, and a retire clears it. A target whose
pointer is a map, not a list, stores the body's 'value_key' field under the ID. More target forms: 'keys' names the body fields that identify an element with no ID. 'drop'
lists body fields left out of this target. 'and_next' sends the record on to the next matching
target too. 'append' and 'remove' map a body field that holds a list to a top-level list: the
items are added to it or taken out of it, compared by the 'match' fields, and the field leaves
the element. 'ends' names the fields of that list that hold an element ID, so a retire takes
those items out. 'mode': 'set_field' reads body['map'] as element ID -> value and sets 'field'
on each element. 'if_present': true skips a target when the file lacks its
place, so a stage can list the target of a new file shape before the target of the old one.
'mode': 'list_item' adds or retires one plain value in a list of strings or numbers: the value is
the record ID without 'strip_prefix', as a number with 'as': 'int'.
'effects': true sends the record to stage-effects.json, the place for a record
that states an effect and holds no stage data. A record of kind stage_effect goes there by itself.
A record of the open change that cannot be applied is an error and stops the merge. A record of
a folded change that cannot be applied is listed under 'folded_errors' and the merge goes on:
history cannot be rewritten, and fold.py counts each one as a stage failure.
A regenerated artifact folded with 'absorbs_folded' already holds every delta
folded before it, so those deltas, and the delta of the same change, are skipped and listed as absorbed.
Writes merged-<stage>-<CR>-<stamp>/<artifact name> for each JSON artifact of the stage, plus
merge-provenance.json with every source hash, every applied record, every record not merged and
'change_records', the IDs of --cr in this stage. A stage with no merge target also gets
stage-files.json: its artifacts with their hashes, and every record. Canvases and markdown are
listed there, never copied. The folder is the --copy of references/stage-contract.md.
The merged copy is a generator input, never a stage artifact. Register the generator's output
with delta.py --regenerated.
"""
import argparse
import copy
import fnmatch
import json
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state  # noqa: E402


STAGE_FILES = "stage-files.json"
PROVENANCE = "merge-provenance.json"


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
    """The first data target of a record, for check.py T8. None when the record lands in stage-effects.json."""
    for t in targets:
        if re.match(t["ids"], rid):
            if t.get("effects"):
                return None
            name = next((n for n in docs if fnmatch.fnmatch(n, t["artifact"])), None)
            if name:
                return t, name
            return None
    return None


EFFECTS = "stage-effects.json"
EFFECTS_TARGET = {"effects": True, "pointer": "/records"}


def targets_for(targets, docs, rid):
    """Every (target, artifact name) a record lands in. The first target whose 'ids' match and whose artifact is in
    the copy, then the next matching one while the one before sets 'and_next'."""
    out = []
    for t in targets:
        if not re.match(t["ids"], rid):
            continue
        if t.get("effects"):
            out.append((t, EFFECTS))
        else:
            name = next((n for n in docs if fnmatch.fnmatch(n, t["artifact"])), None)
            if not name:
                continue
            if t.get("if_present") and not _holds(docs[name], t):
                continue
            out.append((t, name))
        if not t.get("and_next"):
            break
    return out


def _holds(doc, t):
    """True when the file has the place a target writes to, as a list or, for a map target, an object."""
    try:
        place = L.json_pointer(doc, t["pointer"])
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    return isinstance(place, dict) if "value_key" in t and t.get("mode") != "list_item" else isinstance(place, (list, dict))


def same(a, b, fields):
    return all(a.get(f) == b.get(f) for f in fields)


def apply_record(doc, name, t, r, errors):
    """Apply one record to one target of one artifact. Returns the action applied, or None after an error."""
    rid = str(r["id"])
    try:
        return _apply_record(doc, name, t, r, errors)
    except (KeyError, IndexError, TypeError, ValueError):
        # A pointer of the target that the file does not hold. The copy of doc may be half changed, so it is an error.
        pointers = [t["pointer"]] + [p for k in ("split", "append", "remove") for p in t.get(k, {}).values()]
        missing = next((p for p in pointers if not _has(doc, p)), t["pointer"])
        errors.append(f"{rid} has the target {name}{missing}, which the file lacks")
        return None


def _has(doc, pointer):
    try:
        L.json_pointer(doc, pointer)
        return True
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def _apply_record(doc, name, t, r, errors):
    rid, act = str(r["id"]), r.get("action", "add")
    where = f"{name}{t['pointer']}"
    lst = L.json_pointer(doc, t["pointer"])
    eid = element_id(t, rid)
    if t.get("mode") == "list_item":
        # The list holds plain values, not objects. The value is the record ID without the prefix.
        value = int(eid) if t.get("as") == "int" else eid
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
    if t.get("mode") == "set_field":
        # One record patches one field of many elements: body[map] is element ID -> new value.
        key, bad = t.get("id_key", "id"), []
        for target_id, value in r.get("body", {}).get(t["map"], {}).items():
            idx = find(lst, key, target_id)
            if idx is None:
                bad.append(target_id)
            else:
                lst[idx][t["field"]] = copy.deepcopy(value)
        if bad:
            errors.append(f"{rid} sets {t['field']} on elements {where} lacks: " + ", ".join(bad[:8]))
            return None
        return "set_field"
    if isinstance(lst, dict):
        if act in ("retire", "revise") and eid not in lst:
            errors.append(f"{rid} is {act}d but {where} lacks it")
            return None
        if act == "add" and eid in lst:
            errors.append(f"{rid} is added but {where} already has it")
            return None
        if act == "retire":
            del lst[eid]
        else:
            lst[eid] = r.get("body", {}).get(t["value_key"])
        return act
    body = copy.deepcopy(r.get("body", {}))
    for field in t.get("drop", []):
        body.pop(field, None)
    for field in t.get("json_string", []):
        if field in body and not isinstance(body[field], str):
            body[field] = json.dumps(body[field])
    for field, ptr in t.get("split", {}).items():
        side = L.json_pointer(doc, ptr)
        if act == "retire":
            side.pop(eid, None)
        elif field in body:
            side[eid] = body.pop(field)
    match = t.get("match", [])
    for field, ptr in t.get("remove", {}).items():
        side = L.json_pointer(doc, ptr)
        for gone in body.pop(field, []):
            idx = next((i for i, e in enumerate(side) if same(e, gone, match)), None)
            if idx is None:
                errors.append(f"{rid} replaces an arrow that {ptr} lacks: " + json.dumps({f: gone.get(f) for f in match}))
                return None
            del side[idx]
    for field, ptr in t.get("append", {}).items():
        side = L.json_pointer(doc, ptr)
        if act == "retire":
            side[:] = [e for e in side if eid not in [e.get(f) for f in t.get("ends", [])]]
        for item in body.pop(field, []):
            if not any(same(e, item, match) for e in side):
                side.append(item)
    keys = t.get("keys")
    if keys:
        # The element has no ID of its own. Its key fields in the body identify it.
        idx = next((i for i, e in enumerate(lst) if isinstance(e, dict) and same(e, body, keys)), None)
        elem = body
    else:
        key = t.get("id_key", "id")
        idx = find(lst, key, eid)
        elem = {**body, key: typed_id(lst, key, eid)}
    if act == "add" and idx is not None and t.get("mode") == "upsert":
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


def is_data(art):
    """A JSON artifact that is not a canvas. Canvases and markdown are listed in stage-files.json, never copied."""
    return art["path"].endswith(".json") and not art["path"].endswith(".openflow.json") and not art.get("pages")


def merge(manifest, stage, cr=None, stages_path=L.STAGES_PATH):
    sdoc = json.load(open(stages_path))
    L.fill_stages(manifest, stages_path)
    targets = sdoc.get("merge_targets", {}).get(stage) or []
    arts = list(next(s for s in manifest["stages"] if s["id"] == stage)["artifacts"])
    open_paths = set()
    if cr:
        # Lay the open change over the stage the way fold.py will: a regenerated file takes the place of the
        # files it replaces, and the change's delta comes after it. The copy is then what the fold would leave.
        st = compute_state(manifest, cr, stages_path=stages_path)
        for d in st["deltas"].get(stage, []):
            regen = d["doc"].get("regenerated", [])
            replaced = {r for g in regen for r in g.get("replaces", [])}
            arts = [a for a in arts if a["path"] not in replaced]
            for g in regen:
                arts.append({"path": g["path"], "sha256": g["sha256"], "kind": "regenerated", "cr": cr["id"],
                             **({"absorbs_folded": True} if g.get("absorbs_folded") else {})})
            arts.append({"path": d["path"], "sha256": d["sha256"], "kind": "delta", "cr": cr["id"]})
            open_paths.add(d["path"])
    cut = max([i for i, a in enumerate(arts) if a.get("kind") == "regenerated" and a.get("absorbs_folded")], default=-1)
    cut_cr = arts[cut].get("cr") if cut >= 0 else None
    # fold.py lists a change's regenerated file before its own delta. That delta is in the file too.
    gone = lambda i, a: a.get("kind") == "delta" and (i < cut or (cut_cr and a.get("cr") == cut_cr))
    absorbed = [a["path"] for i, a in enumerate(arts) if gone(i, a)]
    bases = [a for a in arts if a.get("kind") != "delta"]
    delta_docs = [(a["path"], json.load(open(a["path"]))) for i, a in enumerate(arts)
                  if a.get("kind") == "delta" and not gone(i, a)]
    # The records of the open change are its change records, also when its own regenerated file absorbed them.
    open_docs = [(a["path"], json.load(open(a["path"]))) for a in arts if a["path"] in open_paths]

    docs, sources, origin = {}, [], {}
    for a in bases:
        if is_data(a):
            name = os.path.basename(a["path"])
            if name in origin:
                raise SystemExit(f"{stage}: two artifacts share the file name {name}: {origin[name]} and {a['path']}. "
                                 "A merged copy holds one file per name.")
            origin[name] = a["path"]
            docs[name] = json.load(open(a["path"]))
            sources.append({"path": a["path"], "sha256": L.sha256_file(a["path"])})
    for p, _ in delta_docs:
        sources.append({"path": p, "sha256": L.sha256_file(p)})

    applied, not_merged, errors, folded_errors, unread = [], [], [], [], []
    for pattern in sorted({t["artifact"] for t in targets if "artifact" in t}):
        names = [n for n in docs if fnmatch.fnmatch(n, pattern)]
        if len(names) > 1:
            errors.append(f"the copy holds {len(names)} files for {pattern}: " + ", ".join(names))
    for p, d in delta_docs:
        # A record of a folded change that no longer applies is history. It is reported and never stops a merge.
        sink = errors if p in open_paths else folded_errors
        for r in d.get("records", []):
            rid, act = str(r["id"]), r.get("action", "add")
            bad = L.action_problem(r)
            if bad:
                sink.append(bad)
                continue
            hits = targets_for(targets, docs, rid)
            if not hits and r.get("kind") == "stage_effect" and targets:
                hits = [(EFFECTS_TARGET, EFFECTS)]
            if not hits:
                not_merged.append({"id": rid, "delta": os.path.basename(p)})
                if p in open_paths and r.get("body"):
                    unread.append(rid)
                continue
            before = {n: copy.deepcopy(docs[n]) for n in {n for _, n in hits} if n in docs}
            rejected, done_hits = [], []
            for t, name in hits:
                if name == EFFECTS:
                    docs.setdefault(EFFECTS, {"_schema": "prd.stage-effects.v1", "stage": stage, "records": []})
                    docs[EFFECTS]["records"].append({"id": rid, "kind": r.get("kind"), "action": act,
                                                     "body": r.get("body", {}), "cr": d.get("cr")})
                    done = act
                else:
                    done = apply_record(docs[name], name, t, r, rejected)
                if done:
                    done_hits.append({"id": rid, "action": done, "artifact": name, "pointer": t.get("pointer", "/records"),
                                      "delta": os.path.basename(p)})
            if rejected:
                for n in {n for _, n in hits}:
                    if n in before:
                        docs[n] = before[n]
                    else:
                        docs.pop(n, None)
                sink.extend(rejected)
            else:
                applied.extend(done_hits)
    changed = []
    for _, d in open_docs:
        for r in d.get("records", []):
            rid = str(r["id"])
            hits = [h for h in targets_for(targets, docs, rid) if not h[0].get("effects")]
            for i in [rid] + [element_id(t, rid) for t, _ in hits]:
                if i not in changed:
                    changed.append(i)
    if not targets:
        unread = []  # stage-files.json below holds every record, so the check reads them all
        # No record of this stage lands in a data file. The copy lists the stage's files and every record instead.
        docs[STAGE_FILES] = {
            "_schema": "prd.stage-files.v1", "stage": stage,
            "artifacts": [{"path": a["path"], "sha256": L.artifact_hash(a), "kind": a.get("kind", "baseline"),
                           **({"pages": a["pages"]} if a.get("pages") else {})} for a in bases],
            "records": [{**r, "cr": d.get("cr"), "delta": os.path.basename(p)} for p, d in delta_docs
                        for r in d.get("records", [])]}
        not_merged = []
    prov = {"_schema": "prd.change-merge.v1", "stage": stage, "cr": cr["id"] if cr else None,
            "sources": sources, "absorbed": absorbed, "applied": applied, "not_merged": not_merged, "errors": errors,
            "folded_errors": folded_errors, "change_records": changed, "unread_change_records": unread}
    return docs, prov


def write_copy(manifest, stage, cr, folder, stages_path=L.STAGES_PATH):
    """Write the merged copy of a stage into a new folder and return the folder. This is the --copy of the stage contract."""
    docs, prov = merge(manifest, stage, cr, stages_path=stages_path)
    if prov["errors"]:
        raise SystemExit(f"merge of {stage} failed: " + "; ".join(prov["errors"]))
    if os.path.exists(folder):
        raise SystemExit(f"refusing to overwrite {folder}")
    parent = os.path.dirname(os.path.abspath(folder))
    os.makedirs(parent, exist_ok=True)
    staged = tempfile.mkdtemp(dir=parent, prefix=os.path.basename(folder) + ".", suffix=".tmp")
    try:
        for name, d in docs.items():
            L.write_new(os.path.join(staged, name), json.dumps(d, indent=1) + "\n")
        L.write_new(os.path.join(staged, PROVENANCE), json.dumps(prov, indent=1) + "\n")
        os.rename(staged, folder)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return folder


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--cr")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    m = L.load_manifest(args.manifest)
    cr = L.load_cr(args.cr) if args.cr else None
    _, prov = merge(m, args.stage, cr)
    if prov["errors"]:
        for e in prov["errors"]:
            print("ERROR", e)
        sys.exit(1)
    folder = write_copy(m, args.stage, cr, os.path.join(args.out_dir, f"merged-{args.stage}-{prov['cr'] or 'baseline'}-{L.utc_stamp()}"))
    print(folder)
    print(f"applied {len(prov['applied'])}, not merged {len(prov['not_merged'])}, "
          f"errors in folded changes {len(prov['folded_errors'])}")
    for e in prov["folded_errors"]:
        print("FOLDED ERROR", e)


if __name__ == "__main__":
    main()
