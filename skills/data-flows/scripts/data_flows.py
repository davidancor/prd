#!/usr/bin/env python3
"""Data flows builder and checker for module-1.phase-2-5-data-flows.v1. Python 3 standard library, plus jsonschema for S1. Run with `python3 -B`, without `-I`.

  data_flows.py build --spec S.json --out DIR [--schema-root PATH] [--report PATH]
  data_flows.py check --flows F.json [--spec S.json] [--schema-root PATH] [--report PATH]
  data_flows.py check --copy COPY --report REPORT [--spec S.json] [--upstream STAGE=COPY]...
  data_flows.py apply --manifest M --cr ID --records R.json --out-dir PLANS
  data_flows.py draw --copy COPY --out data-flows-<YYYYMMDDTHHMMSSZ>.openflow.json [--spec S.json]

`build` writes DIR/data-flows-v1.json, DIR/data-flows.md and DIR/ofk/level0.ofk, then runs every check.
S1 reads the pinned schema copy. `--schema-root` is accepted and ignored.
`check` reads the flows file. The spec adds only what the file cannot hold, and a check that needs it is a GAP without `--spec`.
Exit code: 0 PASS, 1 ISSUES, 2 BLOCKED (D1 to D5 fail), 3 refused or bad spec.
The spec format is in ../references/spec-format.md and the checks are in ../references/checks.md.
`check --copy`, `apply` and `draw` are the stage contract of prd:change, in ../../change/references/stage-contract.md.
They exit 0 pass, 1 fail, 2 bad input.
"""
import argparse
import collections
import datetime
import hashlib
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "change" / "scripts"))
sys.path.insert(0, str(HERE))
import stage_contract as SC  # noqa: E402
import diagram_geometry as GEOMETRY  # noqa: E402
import level0_geometry as LEVEL0  # noqa: E402
SCHEMA = "module-1.phase-2-5-data-flows.v1"
CHECK_IDS = [f"D{i}" for i in range(1, 15)] + ["S1"]
BLOCKING = ["D1", "D2", "D3", "D4", "D5"]
ID_RE = re.compile(r"^DE\.\d{2,}$")
P_RE = re.compile(r"^P\.\d+$")
X_RE = re.compile(r"^EXT\.\d{2,}$")
CLASSES = ("user_facing_sync", "background_async", "batch")
CRITICALITY = ("low", "medium", "high", "critical")
PII = ("none", "indirect", "direct", "sensitive")
TAGS = ("MEASURED", "SOURCED", "ESTIMATE")
SYNC = "user_facing_sync"
SYNC_LIMIT_MS = 1000
REQUIRED_SPEC_KEYS = ["system_name", "produced_by", "upstream", "processes", "externals", "use_cases", "flows"]
REQUIRED_FLOW_KEYS = ["id", "name", "description", "source", "sink", "payload", "fields", "criticality", "pii_class",
                      "flow_class", "use_cases", "store"]


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def load(path):
    data = json.loads(pathlib.Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a JSON object")
    return data


def nid(k):
    return re.sub(r"\W+", "_", k.lower())


def expand_ids(items):
    """Use case ids as text. A string such as 1-52 is a range."""
    out = []
    for it in items:
        s = str(it)
        m = re.match(r"^(\d+)-(\d+)$", s)
        out += [str(n) for n in range(int(m.group(1)), int(m.group(2)) + 1)] if m else [s]
    return out


# ---------------------------------------------------------------- model

class Model:
    """The flows file, plus the declarations that only the spec carries."""

    def __init__(self, doc, spec=None):
        self.doc, self.spec = doc, spec
        raw = doc.get("entries")
        self.entries = [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []
        self.index = {id(e): k for k, e in enumerate(raw) if isinstance(e, dict)} if isinstance(raw, list) else {}
        self.notes = {}
        for e in self.entries:
            try:
                n = json.loads(e.get("notes", ""))
            except (TypeError, ValueError):
                n = None
            self.notes[id(e)] = n if isinstance(n, dict) else None
        self.procs = self._declared("processes")
        self.exts = self._declared("externals")

    def _declared(self, key):
        v = self.doc.get(key)
        if isinstance(v, dict):
            return v
        if self.spec and isinstance(self.spec.get(key), list):
            return {x["id"]: x.get("name", "") for x in self.spec[key] if isinstance(x, dict) and "id" in x}
        return None

    def note(self, e):
        return self.notes[id(e)]

    def ref(self, e):
        return subject(e, self.index[id(e)])

    def good(self):
        """Entries with notes that parse, as pairs."""
        return [(e, self.note(e)) for e in self.entries if self.note(e) is not None]


def fid(e):
    return e.get("id", "?") if isinstance(e, dict) else "?"


def subject(e, pos):
    """What names entry number pos in a contract report: its ID, or its JSON pointer when it has no usable ID."""
    i = e.get("id") if isinstance(e, dict) else None
    return i if isinstance(i, str) and i else f"/entries/{pos}"


# ---------------------------------------------------------------- checks

PASS, FAIL, GAP = SC.pass_result, SC.fail_result, SC.gap_result


class Item(str):
    """A failure text that also names the records it is about. The contract check reads the subjects.
    It prints as plain text, so the output of the older commands does not change."""

    def __new__(cls, text, *subjects):
        item = super().__new__(cls, text)
        item.subjects = subjects
        return item


def uniq(seq):
    seen, out = {}, []
    for s in seq:
        if s not in seen:
            seen[s] = s
            out.append(s)
        elif getattr(s, "subjects", None):
            first = seen[s]  # equal text from another record: keep one line, and keep every subject
            first.subjects += tuple(x for x in s.subjects if x not in first.subjects)
    return out


def verdict_of(items, note=""):
    return FAIL(uniq(items), note) if items else PASS()


def d1(m):
    items, seen, last = [], set(), -1
    for e in m.entries:
        i = e.get("id")
        if not isinstance(i, str) or not ID_RE.match(i):
            items.append(Item(f"id {i!r} does not match DE.NN", m.ref(e)))
            continue
        if i in seen:
            items.append(Item(f"{i} is used twice", i))
            continue
        seen.add(i)
        n = int(i[3:])
        if n <= last:
            items.append(Item(f"{i} is not above the id before it", i))
        last = max(last, n)
    names = collections.Counter(e.get("name") for e in m.entries)
    items += [Item(f"flow name {n!r} is used {c} times", *[m.ref(e) for e in m.entries if e.get("name") == n])
              for n, c in names.items() if c > 1]
    return verdict_of(items)


def d2(m):
    if m.procs is None and m.exts is None:
        return GAP("the file and the spec declare no processes and no externals")
    items = []
    for k in m.procs or {}:
        if k.startswith("F."):
            items.append(Item(f"process {k}: F.N is reserved for FFBD functions, use P.N", k))
        elif not P_RE.match(k):
            items.append(Item(f"process id {k!r} does not match P.N", k))
    for k in m.exts or {}:
        if not X_RE.match(k):
            items.append(Item(f"external id {k!r} does not match EXT.NN", k))
    items += [Item(f"{k} is both a process and an external", k) for k in (m.procs or {}) if k in (m.exts or {})]
    return verdict_of(items)


def d3(m):
    d, items = m.doc, []
    if d.get("_schema") != SCHEMA:
        items.append(f"_schema must be {SCHEMA}")
    for k in ("_output_path", "produced_at", "produced_by", "system_name"):
        if not isinstance(d.get(k), str):
            items.append(f"{k} must be a string")
    refs = d.get("_upstream_refs")
    if not isinstance(refs, dict):
        items.append("_upstream_refs must be an object")
    else:
        items += [f"_upstream_refs.{k} must be a string" for k in ("scope_tree", "context_diagram")
                  if not isinstance(refs.get(k), str)]
    if "coverage_notes" in d and not (isinstance(d["coverage_notes"], list) and all(isinstance(x, str) for x in d["coverage_notes"])):
        items.append("coverage_notes must be a list of strings")
    raw = d.get("entries")
    if not isinstance(raw, list) or not raw:
        items.append("entries must be a non-empty list")
        return FAIL(items)
    for pos, e in enumerate(raw):
        if not isinstance(e, dict):
            items.append(Item("an entry is not an object", subject(e, pos)))
            continue
        i, who = fid(e), subject(e, pos)
        items += [Item(f"{i}: {k} must be a string", who) for k in ("name", "description", "source", "sink") if not isinstance(e.get(k), str)]
        if e.get("criticality") not in CRITICALITY:
            items.append(Item(f"{i}: criticality {e.get('criticality')!r} is not one of {', '.join(CRITICALITY)}", who))
        if e.get("pii_class") not in PII:
            items.append(Item(f"{i}: pii_class {e.get('pii_class')!r} is not one of {', '.join(PII)}", who))
        items += [Item(f"{i}: {k} must be true or false", who) for k in ("encryption_at_rest_required", "encryption_in_transit_required")
                  if not isinstance(e.get(k), bool)]
        if "notes" in e and not isinstance(e["notes"], str):
            items.append(Item(f"{i}: notes must be a string", who))
        ps = e.get("payload_shape")
        if not isinstance(ps, dict) or not isinstance(ps.get("name"), str):
            items.append(Item(f"{i}: payload_shape needs a name", who))
            continue
        for f in ps.get("fields", []):
            if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("type"), str):
                items.append(Item(f"{i}: a payload field needs a name and a type", who))
            elif "optional" in f and not isinstance(f["optional"], bool):
                items.append(Item(f"{i}: payload field {f['name']} optional must be true or false", who))
    return verdict_of(items)


def d4(m):
    if m.procs is None and m.exts is None:
        return GAP("the file and the spec declare no endpoints")
    known = set(m.procs or {}) | set(m.exts or {})
    items = []
    for e in m.entries:
        for end in ("source", "sink"):
            if e.get(end) not in known:
                items.append(Item(f"{fid(e)} {e.get('name')}: {end} {e.get(end)!r} is not a declared process or external", m.ref(e)))
    return verdict_of(items)


def d5(m):
    items = []
    for e in m.entries:
        n, i, who = m.note(e), fid(e), m.ref(e)
        if n is None:
            items.append(Item(f"{i}: notes is not a JSON object", who))
            continue
        uc = n.get("use_cases")
        if not isinstance(uc, list) or not uc:
            items.append(Item(f"{i}: notes.use_cases must be a non-empty list", who))
        if not isinstance(n.get("store"), str) or not n.get("store"):
            items.append(Item(f"{i}: notes.store must be a non-empty string", who))
        if not isinstance(n.get("flow_class"), str):
            items.append(Item(f"{i}: notes.flow_class must be a string", who))
        for k in ("reads", "writes"):
            if not (isinstance(n.get(k), list) and all(isinstance(x, str) for x in n[k])):
                items.append(Item(f"{i}: notes.{k} must be a list of record names", who))
    return verdict_of(items)


def d6(m):
    items = []
    ids = {fid(e) for e in m.entries}
    for e, n in m.good():
        if n.get("flow_class") not in CLASSES:
            items.append(Item(f"{fid(e)}: flow_class {n.get('flow_class')!r} is not one of {', '.join(CLASSES)}", m.ref(e)))
    fc, da = m.doc.get("flow_classifications"), m.doc.get("data_element_assignments")
    if not isinstance(fc, dict):
        items.append("flow_classifications is missing")
    else:
        want = {fid(e): n.get("flow_class") for e, n in m.good()}
        items += [Item(f"flow_classifications {k}: {fc.get(k)!r}, notes say {v!r}", k) for k, v in want.items() if fc.get(k) != v]
        items += [Item(f"flow_classifications names {k}, which is not a flow", k) for k in fc if k not in ids]
    if not isinstance(da, dict):
        items.append("data_element_assignments is missing")
    else:
        want = {fid(e): {"store": n.get("store"), "writer": e.get("source"), "reader": e.get("sink")} for e, n in m.good()}
        items += [Item(f"data_element_assignments {k} differs from the flow's store, source and sink", k) for k, v in want.items() if da.get(k) != v]
        items += [Item(f"data_element_assignments names {k}, which is not a flow", k) for k in da if k not in ids]
    return verdict_of(items)


def d7(m):
    exp = (m.spec or {}).get("use_cases", {}).get("expected") if m.spec else None
    if exp is None:
        return GAP("no --spec, so the expected use case list is unknown")
    expected = expand_ids(exp)
    named = collections.defaultdict(list)
    for e, n in m.good():
        for u in n.get("use_cases") or []:
            named[str(u)].append(fid(e))
    items = [f"use case {u} has no flow" for u in expected if u not in named]
    items += [f"use case {u} is named by {', '.join(ids[:3])} and is not in the expected list" for u, ids in named.items() if u not in expected]
    return verdict_of(items)


def record_sets(m):
    writers, readers = set(), set()
    for _, n in m.good():
        writers |= {r for r in n.get("writes") or [] if isinstance(r, str)}
        readers |= {r for r in n.get("reads") or [] if isinstance(r, str)}
    return writers, readers


def records_spec(m):
    r = m.spec.get("records", {})
    return set(r.get("required", [])), set(r.get("reference", [])), set(r.get("outside_gateway", []))


def d8(m):
    if not m.spec:
        return GAP("no --spec, so the reference and required records are unknown")
    required, reference, _ = records_spec(m)
    writers, readers = record_sets(m)
    return verdict_of([f"record {r} has no writer flow" for r in sorted(required | writers | readers)
                       if r not in writers and r not in reference])


def d9(m):
    if not m.spec:
        return GAP("no --spec, so the required records are unknown")
    required, _, _ = records_spec(m)
    writers, readers = record_sets(m)
    return verdict_of([f"record {r} has no reader flow" for r in sorted(required | writers | readers) if r not in readers])


def d10(m):
    if m.procs is None:
        return GAP("the file and the spec declare no processes")
    items = []
    for p in m.procs:
        if not any(e.get("sink") == p for e in m.entries):
            items.append(f"{p} has no inbound flow")
        if not any(e.get("source") == p for e in m.entries):
            items.append(f"{p} has no outbound flow")
    return verdict_of(items)


def d11(m):
    if not m.spec:
        return GAP("no --spec, so the gateway rule is unknown")
    gw = m.spec.get("store_process")
    if not gw:
        return PASS("the spec names no store process, so the rule does not apply")
    _, _, outside = records_spec(m)
    items = []
    for e, n in m.good():
        recs = (set(n.get("reads") or []) | set(n.get("writes") or [])) - outside
        if recs and gw not in (e.get("source"), e.get("sink")):
            items.append(Item(f"{fid(e)} {e.get('name')}: touches {sorted(recs)} without {gw} at either end", m.ref(e)))
    return verdict_of(items)


def d12(m):
    if not m.spec:
        return GAP("no --spec, so there are no traces")
    traces = m.spec.get("traces", [])
    items = [f"the spec holds {len(traces)} traces, and two are required"] if len(traces) < 2 else []
    by_name = {e.get("name"): e for e in m.entries}
    for t in traces:
        prev = None
        for h in t.get("hops", []):
            brk = h.startswith("~")
            h = h[1:] if brk else h
            e = by_name.get(h)
            if e is None:
                items.append(f"trace {t.get('name')!r}: no flow named {h!r}")
                prev = None
                continue
            if prev is not None and not brk and e.get("source") != prev.get("sink"):
                items.append(f"trace {t.get('name')!r}: {prev.get('name')} ends at {prev.get('sink')}, {h} starts at {e.get('source')}")
            prev = e
    return verdict_of(items)


def sync_flows(m):
    return [(e, n) for e, n in m.good() if n.get("flow_class") == SYNC]


def d13(m):
    items = []
    for e, n in sync_flows(m):
        i, steps = fid(e), n.get("p95_steps_ms")
        if not isinstance(steps, list) or not steps:
            items.append(Item(f"{i} {e.get('name')}: sync flow with no p95 steps", m.ref(e)))
            continue
        ok = True
        for s in steps:
            if not (isinstance(s, dict) and isinstance(s.get("step"), str) and isinstance(s.get("ms"), (int, float))
                    and s["ms"] >= 0 and isinstance(s.get("tag"), str) and s["tag"].startswith(TAGS)):
                items.append(Item(f"{i}: a p95 step needs a step name, ms of 0 or more, and a tag that starts with {', '.join(TAGS)}", m.ref(e)))
                ok = False
                break
        if not ok:
            continue
        if all(s["tag"].startswith("ESTIMATE") for s in steps):
            items.append(Item(f"{i} {e.get('name')}: chain is all ESTIMATE", m.ref(e)))
        if n.get("p95_chain_ms") != sum(s["ms"] for s in steps):
            items.append(Item(f"{i}: p95_chain_ms is not the sum of the steps", m.ref(e)))
    return verdict_of(items)


def d14(m):
    items = []
    for e, n in sync_flows(m):
        steps = n.get("p95_steps_ms")
        if isinstance(steps, list) and all(isinstance(s, dict) and isinstance(s.get("ms"), (int, float)) for s in steps):
            total = sum(s["ms"] for s in steps)
            if total > SYNC_LIMIT_MS:
                items.append(Item(f"{fid(e)} {e.get('name')}: chain is {total} ms, over {SYNC_LIMIT_MS} ms", m.ref(e)))
    return verdict_of(items)


def s1(flows_path):
    """S1: the file against the pinned schema copy, in the view of DF.S1. Without jsonschema it is a GAP."""
    try:
        jsonschema = need_jsonschema()
        schema, _ = pinned_schema()
    except SC.BadInput as e:
        return GAP(str(e))
    doc = json.loads(pathlib.Path(flows_path).read_text())
    errors = sorted(jsonschema.Draft7Validator(schema).iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path])
    if not errors:
        return PASS(f"matches {SCHEMA_FILE.name}")
    return FAIL([("/" + "/".join(map(str, e.absolute_path)) if e.absolute_path else "(file)") + ": " + e.message[:SCHEMA_PROBLEM_LIMIT]
                 for e in errors])


DCHECKS = [d1, d2, d3, d4, d5, d6, d7, d8, d9, d10, d11, d12, d13, d14]


def run_checks(m, flows_path):
    res = {f"D{i}": fn(m) for i, fn in enumerate(DCHECKS, 1)}
    res["S1"] = s1(flows_path)
    classes = collections.Counter(n.get("flow_class") for _, n in m.good())
    covered = {str(u) for _, n in m.good() for u in n.get("use_cases") or []}
    counts = {"flows": len(m.entries), "processes": len(m.procs or {}), "externals": len(m.exts or {}),
              "classes": dict(sorted(classes.items(), key=lambda kv: str(kv[0]))), "use_cases_named": len(covered),
              "records": len(set().union(*record_sets(m)))}
    if any(res[k]["status"] == "FAIL" for k in BLOCKING):
        verdict = "BLOCKED"
    elif all(r["status"] == "PASS" for r in res.values()):
        verdict = "PASS"
    else:
        verdict = "ISSUES"
    return res, counts, verdict


def report_lines(res, counts, verdict, limit=20):
    out = SC.check_lines(res, CHECK_IDS, limit)
    c = counts
    cl = ", ".join(f"{k} {v}" for k, v in c["classes"].items())
    out.append(f"COUNTS flows {c['flows']}, processes {c['processes']}, externals {c['externals']}, "
               f"classes ({cl}), use cases named {c['use_cases_named']}, records {c['records']}")
    out.append(f"VERDICT {verdict}")
    return out


def report_json(res, counts, verdict):
    return {"checks": SC.checks_json(res, CHECK_IDS), "counts": counts, "verdict": verdict}



def finish(res, counts, verdict, report_path):
    print("\n".join(report_lines(res, counts, verdict)))
    if report_path:
        pathlib.Path(report_path).write_text(json.dumps(report_json(res, counts, verdict), indent=2) + "\n")
    return SC.EXIT[verdict]


# ---------------------------------------------------------------- build

def validate_spec(spec):
    errs = [f"spec key missing: {k}" for k in REQUIRED_SPEC_KEYS if k not in spec]
    if errs:
        return errs
    if "expected" not in spec["use_cases"]:
        errs.append("use_cases.expected is required")
    for key in ("processes", "externals"):
        for x in spec[key]:
            if not x.get("id") or not x.get("name"):
                errs.append(f"{key}: an entry needs id and name")
    chains = spec.get("sync_chains", {})
    for f in spec["flows"]:
        miss = [k for k in REQUIRED_FLOW_KEYS if k not in f]
        if miss:
            errs.append(f"flow {f.get('id') or f.get('name') or '?'}: missing {', '.join(miss)}")
            continue
        if f.get("chain") and f["chain"] not in chains:
            errs.append(f"{f['id']}: chain {f['chain']!r} is not in sync_chains")
        for fld in f["fields"]:
            if ":" not in fld:
                errs.append(f"{f['id']}: field {fld!r} must be name:type")
    dr = spec.get("drawing", {})
    stores = {x.get("id") for x in dr.get("stores", [])}
    for x in dr.get("stores", []):
        if not re.match(r"^[A-Za-z_]\w*$", str(x.get("id", ""))) or not x.get("name"):
            errs.append(f"drawing.stores: {x!r} needs a one-word id and a name")
    nodes = {x.get("id") for x in spec["processes"] + spec["externals"]} | stores
    for ed in dr.get("store_edges", []):
        if not all(ed.get(k) for k in ("from", "to", "label")) or ed["from"] not in nodes or ed["to"] not in nodes:
            errs.append(f"drawing.store_edges: {ed!r} needs label, and from and to must be declared nodes")
    for fi in dr.get("fan_in", []):
        if not all(fi.get(k) for k in ("group", "to", "label")):
            errs.append(f"drawing.fan_in: {fi!r} needs group, to and label")
    for k, n in collections.Counter(f.get("id") for f in spec["flows"]).items():
        if n > 1:
            errs.append(f"duplicate flow id {k}")
    for k, n in collections.Counter(f.get("name") for f in spec["flows"]).items():
        if n > 1:
            errs.append(f"duplicate flow name {k}")
    return errs


def parse_field(text):
    name, typ = text.split(":", 1)
    optional = name.endswith("?")
    return {"name": name[:-1] if optional else name, "type": typ, "optional": optional}


def trace_ids(spec, by_name):
    lines = []
    for t in spec.get("traces", []):
        ids = [by_name[h[1:] if h.startswith("~") else h]["id"] for h in t.get("hops", [])
               if (h[1:] if h.startswith("~") else h) in by_name]
        lines.append(f"Trace, {t.get('name')}: {' > '.join(ids)}")
    return lines


def make_doc(spec, out_dir):
    chains = spec.get("sync_chains", {})
    entries, by_name = [], {}
    for f in spec["flows"]:
        note = {"use_cases": f["use_cases"], "store": f["store"], "flow_class": f["flow_class"],
                "reads": f.get("reads", []), "writes": f.get("writes", [])}
        if f.get("chain"):
            steps = chains[f["chain"]]
            note["p95_steps_ms"] = [{"step": s["step"], "ms": s["ms"], "tag": s["tag"]} for s in steps]
            note["p95_chain_ms"] = sum(s["ms"] for s in steps)
        entries.append({
            "id": f["id"], "name": f["name"], "description": f["description"],
            "source": f["source"], "sink": f["sink"],
            "payload_shape": {"name": f["payload"], "fields": [parse_field(x) for x in f["fields"]]},
            "criticality": f["criticality"],
            "encryption_at_rest_required": f["pii_class"] != "none" or f["criticality"] == "critical",
            "encryption_in_transit_required": True,
            "pii_class": f["pii_class"],
            "notes": json.dumps(note),
        })
        by_name[f["name"]] = entries[-1]
    expected = set(expand_ids(spec["use_cases"]["expected"]))
    covered = {str(u) for f in spec["flows"] for u in f["use_cases"]} & expected
    cover_text = spec["use_cases"].get("coverage_text", "Use cases covered: {covered} of {total}.")
    notes = [f"{len(entries)} flows, {len(spec['processes'])} processes, {len(spec['externals'])} externals.",
             cover_text.format(covered=len(covered), total=len(expected))]
    notes += spec.get("notes", []) + trace_ids(spec, by_name)
    up = spec["upstream"]
    return {
        "_schema": SCHEMA,
        "_output_path": spec.get("output_path", CANON_OUTPUT),
        "_upstream_refs": {"scope_tree": up.get("scope_tree", ""), "context_diagram": up.get("context_diagram", "")},
        "produced_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "produced_by": spec["produced_by"],
        "system_name": spec["system_name"],
        "entries": entries,
        "coverage_notes": notes,
        "flow_classifications": {e["id"]: f["flow_class"] for e, f in zip(entries, spec["flows"])},
        "data_element_assignments": {e["id"]: {"store": f["store"], "writer": f["source"], "reader": f["sink"]}
                                     for e, f in zip(entries, spec["flows"])},
        "processes": {p["id"]: p["name"] for p in spec["processes"]},
        "externals": {x["id"]: x["name"] for x in spec["externals"]},
    }


PER_COLUMN, PER_COLUMN_EXTERNAL = 5, 8
LABEL_LIMIT = 60


def de_label(ids):
    """The DE ids of one arrow, with each run of three or more consecutive numbers written as first-last."""
    out, run = [], []
    for i in sorted(ids, key=natkey):
        if run and int(i) == int(run[-1]) + 1:
            run.append(i)
            continue
        out += [f"{run[0]}-{run[-1]}"] if len(run) > 2 else run
        run = [i]
    out += [f"{run[0]}-{run[-1]}"] if len(run) > 2 else run
    return "DE " + ", ".join(out)


def level0(doc, spec):
    """Level 0 DFD as OpenFlow DSL, one edge per source and sink pair, labelled with its DE ids. Returns (DSL, edge count, plan).

    Every node is pinned at the top level, because the viewer places a frame its own way and enlarges it. The people stand
    at x 0, the processes and stores in bands right of them, and the outside systems right of the last band. The plan is the
    path and label position of each edge, which `draw` writes into the scene.
    """
    dr = spec.get("drawing", {})
    P, X = doc["processes"], doc["externals"]
    pgroup = {p["id"]: p.get("group") for p in spec["processes"]}
    stores = dr.get("stores", [])
    node = lambda k: nid(k) if (k in P or k in X) else k
    title = lambda t: f"title_{nid(t)}"
    people = [x["id"] for x in spec["externals"] if x.get("kind") == "person"]
    bands = [("PEOPLE", "rect", [nid(k) for k in people], PER_COLUMN_EXTERNAL)]
    bands += [("THE PLATFORM", "ellipse", [nid(k) for k in P if not pgroup[k]], PER_COLUMN)]
    bands += [(g.upper(), "ellipse", [nid(k) for k in P if pgroup[k] == g], PER_COLUMN) for g in uniq(g for g in pgroup.values() if g)]
    bands += [("DATA STORES", "cylinder", [s["id"] for s in stores], PER_COLUMN)]
    bands += [("OUTSIDE SYSTEMS", "rect", [nid(k) for k in X if k not in people], PER_COLUMN_EXTERNAL)]
    heads = {title(t): t for t, _, ids, _ in bands if ids}
    bands = [(title(t), shape, ids, per_column) for t, shape, ids, per_column in bands if ids]
    labels = {**{nid(k): f"{k} {X[k]}" for k in X}, **{nid(k): f"{k} {P[k]}" for k in P}, **{s["id"]: s["name"] for s in stores}, **heads}

    arrows = []
    pairs = collections.OrderedDict()
    for e in doc["entries"]:
        pairs.setdefault((e["source"], e["sink"]), []).append(e["id"].replace("DE.", ""))
    fans = {(f["group"], f["to"]): (f, []) for f in dr.get("fan_in", [])}
    for (s_, t), ids in pairs.items():
        if (pgroup.get(s_), t) in fans:
            fans[(pgroup[s_], t)][1].extend(ids)
            continue
        arrows.append((nid(s_), nid(t), de_label(ids), "->"))
    for (g, t), (f, ids) in fans.items():
        if ids:
            ids = sorted(ids, key=natkey)
            arrows.append((title(g.upper()), nid(t), f"DE {ids[0]} to {ids[-1]}, {f['label']}", "->"))
    for ed in dr.get("store_edges", []):
        arrows.append((node(ed["from"]), node(ed["to"]), ed["label"], "<->" if ed.get("dir") == "both" else "->"))
    drawing = LEVEL0.plan(bands, labels, [a[:3] for a in arrows])
    box = drawing["boxes"]
    pin = lambda k: "pin: %d,%d, width: %d, height: %d" % tuple(box[k])

    L = ["%% ofk 1", "flowchart right", f"title: {dr.get('title', 'Data flow diagram, level 0 (' + doc['system_name'] + ')')}",
         "appearance: paper", "icons: off", ""]
    L += [f'{nid(k)} = "{k} {X[k]}" [rect, {pin(nid(k))}]' for k in X]
    L += [f'{nid(k)} = "{k} {P[k]}" [ellipse, blue, {pin(nid(k))}]' for k in P]
    L += [f'{s["id"]} = "{s["name"]}" [cylinder, gray, {pin(s["id"])}]' for s in stores]
    L += [f'{k} = "{t}" [rect, outline, {pin(k)}]' for k, t in heads.items() ]
    L.append("")
    seen = collections.Counter()
    for (s_, t, label, op), route in zip(arrows, drawing["routes"]):
        seen[(s_, t)] += 1
        route["connector"] = f"edge:{s_}->{t}:{seen[(s_, t)]}"
        L.append(f'{s_} {op} {t} : "{label}" [from: {route["sides"][0]}, to: {route["sides"][1]}]')
    return "\n".join(L) + "\n", len(arrows), drawing


def write_page(doc, spec, res, counts, verdict, out_dir, built, spec_name):
    P, X = doc["processes"], doc["externals"]
    ends = {**P, **X}
    L = [f"# Data flows v1, {doc['system_name']}", "",
         f"Built by `data_flows.py build` from `{spec_name}` at {built}. Schema `{SCHEMA}`.", "",
         "## Processes", "", "| Id | Process |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in P.items()]
    L += ["", "## External entities", "", "| Id | Entity |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in X.items()]
    L += ["", "## Flows", "",
          "| Id | Flow | Source | Sink | Class | Criticality | PII | Use cases | Store | p95 chain |", "|---|---|---|---|---|---|---|---|---|---|"]
    for e in doc["entries"]:
        n = json.loads(e["notes"])
        chain = f"{n['p95_chain_ms']} ms" if "p95_chain_ms" in n else ""
        L.append(f"| {e['id']} | {e['name']} | {e['source']} {ends.get(e['source'], '')} | {e['sink']} {ends.get(e['sink'], '')} | "
                 f"{n['flow_class']} | {e['criticality']} | {e['pii_class']} | {', '.join(map(str, n['use_cases']))} | {n['store']} | {chain} |")
    for name, steps in spec.get("sync_chains", {}).items():
        L += ["", f"## Sync chain, {name}", "", "| Step | p95 ms | Tag |", "|---|---|---|"]
        L += [f"| {s['step']} | {s['ms']} | {s['tag']} |" for s in steps]
    L += ["", "## Checks", "", "```text"] + report_lines(res, counts, verdict) + ["```", "", "## Coverage notes", ""]
    L += [f"- {n}" for n in doc["coverage_notes"]]
    (out_dir / "data-flows.md").write_text("\n".join(L) + "\n")


def cmd_build(args):
    out_dir = pathlib.Path(args.out)
    for name in ("data-flows-v1.json", "data-flows.md", "ofk"):
        if (out_dir / name).exists():
            print(f"refused: {out_dir / name} already exists. Use a fresh folder.", file=sys.stderr)
            return 3
    spec = load(args.spec)
    errs = validate_spec(spec)
    if errs:
        print("spec errors:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 3
    doc = make_doc(spec, out_dir)
    dsl, edges, _ = level0(doc, spec)
    out_dir.mkdir(parents=True, exist_ok=True)
    flows_path = out_dir / "data-flows-v1.json"
    flows_path.write_text(json.dumps(doc, indent=2) + "\n")
    m = Model(doc, spec)
    res, counts, verdict = run_checks(m, flows_path)
    built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    write_page(doc, spec, res, counts, verdict, out_dir, built, pathlib.Path(args.spec).name)
    (out_dir / "ofk").mkdir()
    (out_dir / "ofk" / "level0.ofk").write_text(dsl)
    nodes = len(doc["processes"]) + len(doc["externals"]) + len(spec.get("drawing", {}).get("stores", []))
    print(f"wrote 3 files in {out_dir}: data-flows-v1.json, data-flows.md, ofk/level0.ofk")
    print(f"level 0: {nodes} nodes, {edges} edges")
    return finish(res, counts, verdict, args.report)


def cmd_check(args):
    doc = load(args.flows)
    spec = load(args.spec) if args.spec else None
    m = Model(doc, spec)
    res, counts, verdict = run_checks(m, args.flows)
    return finish(res, counts, verdict, args.report)


# ---------------------------------------------------------------- stage contract

FLOWS_FILE = "data-flows-v1-*.json"
SCHEMA_FILE = HERE.parent / "references" / "phase-2-5-data-flows.schema.json"
SCHEMA_SOURCE = "skills/data-flows/references/phase-2-5-data-flows.schema.json"
C1V_COMMIT = "cfa37cd7"
PER_RECORD = ("D1", "D2", "D3", "D4", "D5", "D6", "D11", "D13", "D14")  # every failing item names the flows or endpoints it is about
ROOT_ALSO = ("D3", "D6")  # these can also fail on the file as a whole, which is one more stage rule, <rule>.root
APPLY_IDS = r"^(DE\.\d+|EXT\.\d+|EFF\.data-flows\.\S+|CLS\.data_flows\[[^\]]+\]\.classification)$"
SCHEMA_PROBLEM_LIMIT = 300


def need_jsonschema():
    try:
        import jsonschema
    except Exception as e:  # python3 -I drops the user site, and jsonschema then fails with a TypeError, not an ImportError
        raise SC.BadInput(f"the jsonschema module is missing ({type(e).__name__}: {e})")
    return jsonschema


def pinned_schema():
    """The pinned schema, as a dict, with the SHA-256 of the file."""
    try:
        raw = SCHEMA_FILE.read_bytes()
        return SC.zod_view(json.loads(raw)), hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned schema {SCHEMA_FILE} cannot be read: {e}")


def load_flows(docs):
    doc = SC.one_doc(docs, FLOWS_FILE)
    if not isinstance(doc, dict):
        raise SC.BadInput(f"the copy file named {FLOWS_FILE} is not a JSON object")
    return doc


def load_spec(path):
    if not path:
        return None
    try:
        return load(path)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the spec {path} cannot be read: {e}")


def safe(fn, m):
    """Run one older check. A copy it cannot read is a failing rule, never a pass and never a crash."""
    try:
        return fn(m)
    except (TypeError, KeyError, AttributeError, ValueError) as e:
        return GAP(f"{fn.__name__.upper()} could not read the copy, {type(e).__name__}: {e}")


def add_rule(report, cid, res):
    """Report the result of one older check as contract rules. A GAP is a rule that was not run, with its reason."""
    rid = f"DF.{cid}"
    items = res["items"] if res["status"] == "FAIL" else []
    if res["status"] == "GAP":
        report.not_run(rid, rid, "record" if cid in PER_RECORD else "stage", res["reason"])
        if cid in ROOT_ALSO:
            report.not_run(rid + ".root", rid + ".root", "stage", res["reason"])
        return
    if cid not in PER_RECORD:
        report.rule(rid, rid, "stage", [str(i) for i in items])
        return
    whole = [str(i) for i in items if not getattr(i, "subjects", ())]
    if whole and cid not in ROOT_ALSO:
        raise ValueError(f"{cid} reported a failure that names no record")
    report.per_record(rid, rid, uniq(s for i in items for s in getattr(i, "subjects", ())))
    if cid in ROOT_ALSO:
        report.rule(rid + ".root", rid + ".root", "stage", whole)


def schema_errors(doc, jsonschema):
    """Every place the copy breaks the pinned schema, in the view that ignores unknown keys. DF.S1 and DF.R36 both read this list."""
    schema, _ = pinned_schema()
    return sorted(jsonschema.Draft7Validator(schema).iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path])


def schema_rules(report, doc, errors):
    """DF.S1: the copy against the pinned schema. Errors inside one entry name its record. The rest are DF.S1.root."""
    _, sha = pinned_schema()
    report.source(SCHEMA_SOURCE, C1V_COMMIT, sha)
    entries = doc.get("entries")
    records, whole = [], []
    for e in errors:
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] == "entries" and isinstance(entries, list) and isinstance(path[1], int):
            records.append(subject(entries[path[1]], path[1]))
        else:
            whole.append(("/" + "/".join(map(str, path)) if path else "(file)") + ": " + e.message[:SCHEMA_PROBLEM_LIMIT])
    report.per_record("DF.S1", "DF.S1", uniq(records))
    report.rule("DF.S1.root", "DF.S1.root", "stage", whole)


# ---------------------------------------------------------------- G-1 rules
#
# One rule for each row of the data-flows section of the G-1 recon that a check can judge. A row cites the c1v
# line that states the rule, and that line is the rule. The rows with no rule are listed in references/checks.md.
# Rules DF.R01 to DF.R21, DF.R36 and DF.R37 read the flows file. The other rules read the classification map, which
# c1v keeps in a second document, the runtime envelope. A copy with no such file
# leaves them not_run. Rows R22 to R24, which forbid unknown keys, have no rule: the stage contract says every stage ignores them.

class NotRun(Exception):
    """The rule cannot be judged on this copy. The text is the reason."""


ENGINE_FILES = ("m1-data-flows.json", "m1-flow-classes.json")
ENVELOPE_SCHEMA = "data_flows.runtime-envelope.v1"
CANON_OUTPUT = "system-design/module-1/data_flows.v1.json"
REF_KEYS = ("scope_tree", "context_diagram")
FIELD_TYPES = ("string", "number", "json", "binary")
ISO_8601 = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$")
ARTIFACT_PATH = re.compile(r"\S+\.json")
TARGET_FIELD = re.compile(r"^data_flows\[([^\]]+)\]\.classification$")
ENTITY_ID = re.compile(r"^[a-z][a-z0-9_-]*$")
CLASS_PREFIX = {"auth-pii": "DF.AUTH.", "content": "DF.CONTENT.", "telemetry": "DF.TELEMETRY.", "payment": "DF.PAY.",
                "standard": "DF.STANDARD."}
SYSTEM_TOKENS = {"system_auth_flow": "auth-pii", "user_auth": "auth-pii", "system_telemetry_flow": "telemetry",
                 "telemetry": "telemetry", "system_payment_flow": "payment", "payment": "payment"}
CLASSIFICATION_KEYS = ("value", "confidence", "status", "matched_rule_id", "grounding")
AUTO_FILL_THRESHOLD = 0.90
CONFIDENCE_EPSILON = 1e-9  # the tolerance of meetsThreshold in the c1v engine evaluator
USER_STATUS = "needs_user_input"


def pinned_engine(name):
    """One pinned engine file, as a dict, and its SHA-256."""
    path = HERE.parent / "references" / name
    try:
        raw = path.read_bytes()
        return json.loads(raw), hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned engine file {path} cannot be read: {e}")


def rule_values(rules):
    return {r["value"] if "value" in r else r["default"]["value"] for r in rules}


def engine_values():
    """The values each class may take: R25 to R27 read the older engine file, R28 and R29 the template."""
    old, _ = pinned_engine("m1-data-flows.json")
    tpl, _ = pinned_engine("m1-flow-classes.json")
    by_decision = {"df_user_auth_flow": "auth-pii", "df_payment_flow": "payment", "df_telemetry_flow": "telemetry"}
    out = {by_decision[d["decision_id"]]: rule_values(d["function"]["rules"]) for d in old["decisions"] if d["decision_id"] in by_decision}
    out.update({k: rule_values(tpl["classes"][k]["function"]["rules"]) for k in ("content", "standard")})
    return out


def is_str(v):
    return isinstance(v, str) and bool(v.strip())


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def iso_timestamp(v):
    if not (isinstance(v, str) and ISO_8601.match(v)):
        return False
    try:
        datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def value_of(v):
    return v.get("value") if isinstance(v, dict) else v


def decision_class(key, value):
    """The class a decision belongs to: the class of a system flow by its token, else the class whose prefix its value carries."""
    m = TARGET_FIELD.match(key)
    if m and m.group(1) in SYSTEM_TOKENS:
        return SYSTEM_TOKENS[m.group(1)]
    if isinstance(value, str):
        return next((c for c, p in CLASS_PREFIX.items() if value.startswith(p)), None)
    return None


class G1:
    """What the G-1 rules read: the flows file, and the runtime envelope when the copy holds one."""

    def __init__(self, docs, doc, jsonschema, errors=None):
        self.doc, self.jsonschema, self.errors = doc, jsonschema, errors
        self.raw = doc.get("entries") if isinstance(doc.get("entries"), list) else []
        self.entries = [(pos, e) for pos, e in enumerate(self.raw) if isinstance(e, dict)]
        hits = sorted(n for n, d in docs.items() if isinstance(d, dict) and d.get("_schema") == ENVELOPE_SCHEMA)
        if len(hits) > 1:
            raise SC.BadInput(f"the copy holds {len(hits)} files with _schema {ENVELOPE_SCHEMA}: {', '.join(hits)}")
        self.env = docs[hits[0]] if hits else None
        self.values = None

    def envelope_map(self):
        """payload.flow_classifications as a dict, or None when the envelope has none. NotRun when the copy has no envelope."""
        if self.env is None:
            raise NotRun(f"the copy holds no {ENVELOPE_SCHEMA} file")
        payload = self.env.get("payload")
        fc = payload.get("flow_classifications") if isinstance(payload, dict) else None
        return fc if isinstance(fc, dict) else None

    def decisions(self):
        fc = self.envelope_map()
        if fc is None:
            raise NotRun("the envelope holds no payload.flow_classifications object")
        return list(fc.items())

    def class_values(self):
        if self.values is None:
            self.values = engine_values()
        return self.values

    def subjects(self, ok, entries=None):
        return [subject(e, pos) for pos, e in (self.entries if entries is None else entries) if not ok(e)]


def payload_of(e):
    ps = e.get("payload_shape")
    return ps if isinstance(ps, dict) else None


def field_list(ps):
    """The fields of a payload shape as a list of objects, None when the key holds something else. An absent key is the default, an empty list."""
    f = ps.get("fields", [])
    return f if isinstance(f, list) else None


def root_rule(ok, pointer):
    return lambda c: [] if ok(c.doc) else [pointer]


def entry_rule(ok):
    return lambda c: c.subjects(ok)


def enum_rule(field, values):
    return entry_rule(lambda e: e.get(field) in values)


def payload_rule(ok):
    """A rule on payload_shape. A flow with no object there is named by R14."""
    return lambda c: c.subjects(lambda e: ok(payload_of(e)), [(p, e) for p, e in c.entries if payload_of(e) is not None])


def output_path_is_canonical(c):
    v = c.doc.get("_output_path")
    return [] if isinstance(v, str) and (v == CANON_OUTPUT or v.endswith("/" + CANON_OUTPUT)) else ["/_output_path"]


def upstream_refs_are_artifact_paths(c):
    refs = c.doc.get("_upstream_refs")
    if not isinstance(refs, dict):
        return ["/_upstream_refs"]
    return [f"/_upstream_refs/{k}" for k in REF_KEYS if not (isinstance(refs.get(k), str) and ARTIFACT_PATH.fullmatch(refs[k]))]


def coverage_notes_are_text(c):
    notes = c.doc.get("coverage_notes", [])
    return [] if isinstance(notes, list) and all(isinstance(n, str) for n in notes) else ["/coverage_notes"]


def entry_ids_follow_list_order(c):
    """The id pattern of the schema, and the list order of its 'DE.NN list, ordered' line."""
    out, last = [], -1
    for pos, e in enumerate(c.raw):
        if not isinstance(e, dict):
            out.append(f"/entries/{pos}")
            continue
        i = e.get("id")
        if not (isinstance(i, str) and ID_RE.match(i)):
            out.append(subject(e, pos))
        elif int(i[3:]) <= last:
            out.append(subject(e, pos))
        else:
            last = int(i[3:])
    return out


def payload_name_has_one_shape(c):
    """A payload type name is a string, and one name stands for one shape."""
    shapes = collections.defaultdict(set)
    for pos, e in c.entries:
        ps = payload_of(e)
        if ps is not None and is_str(ps.get("name")):
            fields = field_list(ps)
            norm = [[f.get("name"), f.get("type"), f.get("optional", False)] for f in fields if isinstance(f, dict)] \
                if fields is not None and all(isinstance(f, dict) for f in fields) else fields
            shapes[ps["name"]].add(json.dumps(norm, sort_keys=True, default=str))
    out = []
    for pos, e in c.entries:
        ps = payload_of(e)
        if ps is None or not is_str(ps.get("name")) or len(shapes[ps["name"]]) > 1:
            out.append(subject(e, pos))
    return out


def good_field(f):
    return isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("type"), str) \
        and (("optional" not in f) or isinstance(f["optional"], bool))


def payload_fields_are_shaped(c):
    return c.subjects(lambda e: (lambda fl: fl is not None and all(good_field(f) for f in fl))(field_list(payload_of(e))),
                      [(p, e) for p, e in c.entries if payload_of(e) is not None])


def good_type(t):
    return t in FIELD_TYPES or bool(re.fullmatch(r"ref<.+>", t))


def field_types_are_known(c):
    def ok(ps):
        fl = field_list(ps) or []
        return all(good_type(f["type"]) for f in fl if isinstance(f, dict) and isinstance(f.get("type"), str))
    return payload_rule(ok)(c)


def schema_pointers(errors):
    """Every place the file breaks the pinned schema, as a JSON pointer, from the same errors as DF.S1."""
    out = []
    for e in errors:
        path = [str(p) for p in e.absolute_path]
        if e.validator == "required" and isinstance(e.instance, dict):
            out += ["/" + "/".join(path + [k]) for k in e.validator_value if k not in e.instance]
        else:
            out.append("/" + "/".join(path) if path else "(file)")
    return sorted(set(out))


def agent_inputs_are_recorded(c):
    """The five inputs the agent takes, as the file records them: its name, producer, output path and the two upstream refs."""
    d, out = c.doc, []
    out += [f"/{k}" for k in ("system_name", "produced_by", "_output_path") if not is_str(d.get(k))]
    refs = d.get("_upstream_refs")
    for k in REF_KEYS:
        v = refs.get(k) if isinstance(refs, dict) else None
        if not (isinstance(v, str) and ARTIFACT_PATH.fullmatch(v)):
            out.append(f"/_upstream_refs/{k}")
    return out


def classified(c):
    """The decisions that carry a value. A decision with none is waiting for the user."""
    got = [(k, v) for k, v in c.decisions() if value_of(v) is not None]
    if not got:
        raise NotRun("no decision of the classification map carries a value")
    return got


def class_rule(cls):
    def rule(c):
        judged = [(k, value_of(v)) for k, v in classified(c) if decision_class(k, value_of(v)) == cls]
        if not judged:
            raise NotRun(f"no classified decision belongs to class {cls}")
        allowed = c.class_values()[cls]
        return [k for k, value in judged if not (isinstance(value, str) and value in allowed)]
    return rule


def decision_values_use_a_class_prefix(c):
    return [k for k, v in classified(c) if not (isinstance(value_of(v), str) and any(value_of(v).startswith(p) for p in CLASS_PREFIX.values()))]


def low_confidence_is_user_decided(c):
    judged = [(k, v) for k, v in c.decisions() if isinstance(v, dict) and is_number(v.get("confidence"))]
    if not judged:
        raise NotRun("no decision of the classification map carries a numeric confidence")
    return [k for k, v in judged if v["confidence"] < AUTO_FILL_THRESHOLD - CONFIDENCE_EPSILON and v.get("status") != USER_STATUS]


def is_system_key(key):
    m = TARGET_FIELD.match(key)
    return bool(m) and m.group(1) in SYSTEM_TOKENS


def system_decisions_exist(c):
    """The auth and telemetry decisions always exist. The payment one exists when a decision of another entity has a payment value."""
    got = c.decisions()
    need = ["system_auth_flow", "system_telemetry_flow"]
    if any(decision_class(k, value_of(v)) == "payment" and not is_system_key(k) for k, v in got):
        need.append("system_payment_flow")
    keys = {k for k, _ in got}
    return [f"data_flows[{t}].classification" for t in need if f"data_flows[{t}].classification" not in keys]


def decision_keys_name_an_entity(c):
    tokens = [(k, TARGET_FIELD.match(k).group(1)) for k, _ in c.decisions() if TARGET_FIELD.match(k)]
    if not tokens:
        raise NotRun("no key of the classification map has the form data_flows[<id>].classification, so no decision names an entity id")
    return [k for k, t in tokens if not ENTITY_ID.match(t)]


def envelope_keys_match_target_field(c):
    fc = c.envelope_map()
    return ["/payload/flow_classifications"] if fc is None else sorted(k for k in fc if not TARGET_FIELD.match(k))


def decisions_hold_classification_keys(c):
    got = c.decisions()
    if not got:
        raise NotRun("the classification map holds no decision")
    return [k for k, v in got if not (isinstance(v, dict) and all(f in v for f in CLASSIFICATION_KEYS))]


def envelope_holds_a_classified_value(c):
    fc = c.envelope_map()
    return [] if fc and any(value_of(v) is not None for v in fc.values()) else ["/payload/flow_classifications"]


def g1_rules():
    """(id, class, evaluator) for every G-1 rule. The guide_row of a rule is its ID."""
    return [
        ("DF.R01", "stage", root_rule(lambda d: d.get("_schema") == SCHEMA, "/_schema")),
        ("DF.R02", "stage", output_path_is_canonical),
        ("DF.R03", "stage", upstream_refs_are_artifact_paths),
        ("DF.R04", "stage", root_rule(lambda d: iso_timestamp(d.get("produced_at")), "/produced_at")),
        ("DF.R06", "stage", root_rule(lambda d: isinstance(d.get("system_name"), str), "/system_name")),
        ("DF.R07", "stage", root_rule(lambda d: isinstance(d.get("entries"), list) and bool(d["entries"]), "/entries")),
        ("DF.R08", "stage", coverage_notes_are_text),
        ("DF.R09", "record", entry_ids_follow_list_order),
        ("DF.R10", "record", entry_rule(lambda e: is_str(e.get("name")))),
        ("DF.R11", "record", entry_rule(lambda e: is_str(e.get("description")) and not re.search(r"[\r\n]", e["description"]))),
        ("DF.R12", "record", entry_rule(lambda e: isinstance(e.get("source"), str) and isinstance(e.get("sink"), str))),
        ("DF.R14", "record", payload_name_has_one_shape),
        ("DF.R15", "record", payload_fields_are_shaped),
        ("DF.R16", "record", field_types_are_known),
        ("DF.R17", "record", payload_rule(lambda ps: "format_hint" not in ps or isinstance(ps["format_hint"], str))),
        ("DF.R18", "record", enum_rule("criticality", CRITICALITY)),
        ("DF.R19", "record", entry_rule(lambda e: all(isinstance(e.get(k), bool) for k in ("encryption_at_rest_required", "encryption_in_transit_required")))),
        ("DF.R20", "record", enum_rule("pii_class", PII)),
        ("DF.R21", "record", entry_rule(lambda e: "notes" not in e or isinstance(e["notes"], str))),
        ("DF.R25", "record", class_rule("auth-pii")),
        ("DF.R26", "record", class_rule("payment")),
        ("DF.R27", "record", class_rule("telemetry")),
        ("DF.R28", "record", class_rule("content")),
        ("DF.R29", "record", class_rule("standard")),
        ("DF.R30", "record", decision_values_use_a_class_prefix),
        ("DF.R32", "record", low_confidence_is_user_decided),
        ("DF.R33", "stage", system_decisions_exist),
        ("DF.R35", "record", decision_keys_name_an_entity),
        ("DF.R36", "stage", lambda c: schema_pointers(c.errors)),
        ("DF.R37", "stage", agent_inputs_are_recorded),
        ("DF.R38", "stage", envelope_keys_match_target_field),
        ("DF.R39", "record", decisions_hold_classification_keys),
        ("DF.R40", "stage", envelope_holds_a_classified_value),
    ]


def g1_check(report, docs, doc, jsonschema, errors):
    """Report every G-1 rule. A rule that cannot read the copy, or has nothing to judge, is not_run and never a pass."""
    c = G1(docs, doc, jsonschema, errors)
    for name in ENGINE_FILES:
        report.source("skills/data-flows/references/" + name, C1V_COMMIT, pinned_engine(name)[1])
    for rid, cls, fn in g1_rules():
        try:
            failing = fn(c)
        except NotRun as e:
            report.not_run(rid, rid, cls, str(e))
            continue
        except (TypeError, KeyError, AttributeError, ValueError, IndexError) as e:
            report.not_run(rid, rid, cls, f"{rid} could not read the copy, {type(e).__name__}: {e}")
            continue
        if cls == "record":
            report.per_record(rid, rid, uniq(failing))
        else:
            report.rule(rid, rid, "stage", sorted(set(failing)))


def contract_check(args, report):
    """check --copy: every older check on the merged copy, then the pinned schema, then the G-1 rules."""
    jsonschema = need_jsonschema()
    doc, spec = load_flows(args.docs), load_spec(args.spec)
    m = Model(doc, spec)
    for cid, fn in zip(CHECK_IDS, DCHECKS):
        add_rule(report, cid, safe(fn, m))
    errors = schema_errors(doc, jsonschema)
    schema_rules(report, doc, errors)
    g1_check(report, args.docs, doc, jsonschema, errors)
    if getattr(args, "drawing", None):
        report.rule("DF.DRAW", "DF.DRAW", "stage", drawing_problems(load_scene(args.drawing), (spec or {}).get("drawing", {}).get("stores", [])))


def load_scene(path):
    try:
        return load(path)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the drawing {path} cannot be read: {e}")


def drawing_problems(scene, stores):
    """What is wrong with the level 0 scene: a shape that does not match its kind, a missing store, an external with no arrow,
    a long arrow label, and the overlaps and out-of-bounds nodes of the shared geometry check."""
    out = list(GEOMETRY.check_geometry(scene))
    for page in scene["pages"]:
        labels = {n["id"]: n["content"].get("label", "") for n in page["nodes"]}
        out += [f"the label of {labels[i]} is wider than its shape" for i in GEOMETRY.labels_past_shapes({"pages": [page]})]
        out += [f"the labels of arrows {a} and {b} overlap" for a, b in GEOMETRY.overlapping_labels({"pages": [page]})]
        shapes = {n["id"]: n["content"].get("shape") for n in page["nodes"]}
        for node_id, label in labels.items():
            for pattern, shape, kind in ((r"^P\.\d+", "ellipse", "a process"), (r"^EXT\.\d+", "rectangle", "an external")):
                if re.match(pattern, label) and shapes[node_id] != shape:
                    out.append(f"{label.split()[0]} is drawn as a {shapes[node_id]}, and {kind} is a {shape}")
        for store in stores:
            ids = [i for i, label in labels.items() if label == store["name"]]
            if not ids:
                out.append(f"data store {store['name']} is not drawn")
            elif shapes[ids[0]] != "cylinder":
                out.append(f"data store {store['name']} is drawn as a {shapes[ids[0]]}, and a store is a cylinder")
        ends = {end["nodeId"] for c in page["connectors"] for end in (c["source"], c["target"])}
        out += [f"{label.split()[0]} has no arrow" for i, label in labels.items() if re.match(r"^EXT\.\d+", label) and i not in ends]
        for c in page["connectors"]:
            text = c["labels"][0]["text"] if c["labels"] else ""
            if len(text) > LABEL_LIMIT:
                out.append(f"arrow {c['id']} has a label of {len(text)} characters, and the limit is {LABEL_LIMIT}")
    return out


def element_problems(rid, body, validator):
    """The flow record as the merge writes it, against the entries item of the pinned schema."""
    elem = {**body, "id": rid}
    if "notes" in elem and not isinstance(elem["notes"], str):
        elem["notes"] = json.dumps(elem["notes"])  # merge.py encodes it, because stages.json lists notes under json_string
    out = []
    for e in sorted(validator.iter_errors(elem), key=lambda e: [str(p) for p in e.absolute_path]):
        where = "/".join(map(str, e.absolute_path)) or "record"
        out.append(f"{rid}: {where}: {e.message[:SCHEMA_PROBLEM_LIMIT]}")
    return out


FLOW_RULES = ("DF.R10", "DF.R11", "DF.R16")  # the record rules that read one flow and that the pinned schema does not cover
DECISION_RULES = ("DF.R25", "DF.R26", "DF.R27", "DF.R28", "DF.R29", "DF.R30", "DF.R32", "DF.R35", "DF.R39")
APPLY_TEXT = {
    "DF.R10": "the name must be a non-empty string",
    "DF.R11": "the description must be one line",
    "DF.R16": "a field type must be string, number, json, binary or ref<...>",
    "DF.R25": "the value of an authentication decision must be a DF.AUTH value of the engine file",
    "DF.R26": "the value of a payment decision must be a DF.PAY value of the engine file",
    "DF.R27": "the value of a telemetry decision must be a DF.TELEMETRY value of the engine file",
    "DF.R28": "the value of a content decision must be a DF.CONTENT value of the template",
    "DF.R29": "the value of a standard decision must be a DF.STANDARD value of the template",
    "DF.R30": "the value must start with DF.AUTH., DF.CONTENT., DF.TELEMETRY., DF.PAY. or DF.STANDARD.",
    "DF.R32": "a confidence under 0.90 needs the status needs_user_input",
    "DF.R35": "the entity id must match ^[a-z][a-z0-9_-]*$",
    "DF.R39": "a decision needs the keys value, confidence, status, matched_rule_id and grounding",
}


def rule_problems(rid, c, rule_ids):
    """The G-1 rules among rule_ids that the one record breaks. A rule with nothing to judge on one record is skipped."""
    by_id = {r[0]: r[2] for r in g1_rules()}
    out = []
    for r in rule_ids:
        try:
            failing = by_id[r](c)
        except (NotRun, TypeError, KeyError, AttributeError, ValueError, IndexError):
            continue
        if failing:
            out.append(f"{rid}: {r}: {APPLY_TEXT[r]}")
    return out


def flow_rule_problems(rid, body, jsonschema):
    elem = {**body, "id": rid}
    if "notes" in elem and not isinstance(elem["notes"], str):
        elem["notes"] = json.dumps(elem["notes"])
    return rule_problems(rid, G1({}, {"entries": [elem]}, jsonschema), FLOW_RULES)


def decision_problems(rid, body, jsonschema):
    """A decision record holds the decision object under body.decision. The merge stores it under the key that follows CLS."""
    decision = body.get("decision")
    if not isinstance(decision, dict):
        return [f"{rid}: the body needs a decision object"]
    env = {"_schema": ENVELOPE_SCHEMA, "payload": {"flow_classifications": {rid[len("CLS."):]: decision}}}
    return rule_problems(rid, G1({"envelope": env}, {"entries": []}, jsonschema), DECISION_RULES)


def contract_apply(records, args):
    """apply: the shape of every record, the body of each flow against the pinned schema and the record rules of the check."""
    problems = SC.record_shape_problems(records, APPLY_IDS)
    jsonschema = need_jsonschema()
    schema, _ = pinned_schema()
    validator = jsonschema.Draft7Validator(schema["properties"]["entries"]["items"])
    for r in records:
        rid, body = r.get("id") if isinstance(r, dict) else None, r.get("body") if isinstance(r, dict) else None
        if not isinstance(rid, str) or r.get("action", "add") == "retire" or not isinstance(body, dict):
            continue  # record_shape_problems has named these
        if re.match(r"^DE\.\d+$", rid):
            found = element_problems(rid, body, validator)
            problems += found or flow_rule_problems(rid, body, jsonschema)
        elif re.match(r"^EXT\.\d+$", rid) and not (isinstance(body.get("name"), str) and body["name"]):
            problems.append(f"{rid}: name: an external needs a name, because the merge stores that field as the external")
        elif rid.startswith("CLS."):
            problems += decision_problems(rid, body, jsonschema)
    return problems


def contract_draw(args):
    """draw: the level 0 diagram of the copy. The spec adds groups, people and stores, and is optional."""
    doc, spec = load_flows(args.docs), load_spec(args.spec) or {}
    for key in ("processes", "externals"):
        if not isinstance(doc.get(key), dict):
            raise SC.BadInput(f"the copy has no {key} map, so level 0 cannot be drawn")
    drawn = {key: [x for x in spec.get(key, []) if isinstance(x, dict)] for key in ("processes", "externals")}
    for key in drawn:
        known = {x.get("id") for x in drawn[key]}
        drawn[key] += [{"id": k, "name": v} for k, v in doc[key].items() if k not in known]
    try:
        dsl, _, drawing = level0(doc, {"drawing": spec.get("drawing", {}), **drawn})
    except (KeyError, TypeError, AttributeError) as e:
        raise SC.BadInput(f"the copy cannot be drawn, {type(e).__name__}: {e}")
    scene = SC.scene_from_ofk([("Level 0", dsl)], f"Data flows, level 0 ({doc.get('system_name', '')})")
    LEVEL0.route_scene(scene, drawing)
    return scene


def main(argv=None):
    p = argparse.ArgumentParser(prog="data_flows.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--spec", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    b.add_argument("--report")
    c = sub.add_parser("check")
    c.add_argument("--flows", required=True)
    c.add_argument("--spec")
    c.add_argument("--schema-root", help="Accepted and ignored. S1 reads the pinned schema copy.")
    c.add_argument("--report")
    args = p.parse_args(argv)
    try:
        return cmd_build(args) if args.cmd == "build" else cmd_check(args)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"cannot read input: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(SC.main("data-flows", sys.argv[1:], main, apply=contract_apply, check=contract_check, draw=contract_draw,
                     check_flags=[("--spec", {"default": None, "help": "the data flows spec, for checks D7, D8, D9, D11 and D12"}),
                                  ("--drawing", {"default": None, "help": "the level 0 .openflow.json that draw wrote, for rule DF.DRAW"})],
                     draw_flags=[("--spec", {"default": None, "help": "the spec, for groups, people and stores in the drawing"})]))
