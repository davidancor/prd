"""Core model, older D1..D14 + S1 checks, and schema helpers for data_flows.py."""
from __future__ import annotations

import collections
import hashlib
import json
import pathlib
import re
import sys
from typing import NamedTuple

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)
import stage_contract as SC  # noqa: E402

SCHEMA = "module-1.phase-2-5-data-flows.v1"
CHECK_IDS = tuple(f"D{i}" for i in range(1, 15)) + ("S1",)
BLOCKING = ("D1", "D2", "D3", "D4", "D5")
ID_RE = re.compile(r"^DE\.\d{2,}$")
P_RE = re.compile(r"^P\.\d+$")
X_RE = re.compile(r"^EXT\.\d{2,}$")
CLASSES = ("user_facing_sync", "background_async", "batch")
CRITICALITY = ("low", "medium", "high", "critical")
PII = ("none", "indirect", "direct", "sensitive")
TAGS = ("MEASURED", "SOURCED", "ESTIMATE")
SYNC = "user_facing_sync"
SYNC_LIMIT_MS = 1000
FLOWS_FILE = "data-flows-v1-*.json"
SCHEMA_FILE = HERE.parent / "references" / "phase-2-5-data-flows.schema.json"
SCHEMA_SOURCE = "skills/data-flows/references/phase-2-5-data-flows.schema.json"
C1V_COMMIT = "cfa37cd7"
PER_RECORD = ("D1", "D2", "D3", "D4", "D5", "D6", "D11", "D13", "D14")
ROOT_ALSO = ("D3", "D6")
SCHEMA_PROBLEM_LIMIT = 300
CANON_OUTPUT = "system-design/module-1/data_flows.v1.json"
REF_KEYS = ("scope_tree", "context_diagram")
FIELD_TYPES = ("string", "number", "json", "binary")

PASS, FAIL, GAP = SC.pass_result, SC.fail_result, SC.gap_result


class CheckSummary(NamedTuple):
    res: dict
    counts: dict
    verdict: str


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


class Model:
    """The flows file, plus the declarations that only the spec carries."""

    def __init__(self, doc, spec=None):
        self.doc, self.spec = doc, spec
        raw = doc.get("entries")
        self.entries = [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []
        self.index = {id(e): k for k, e in enumerate(raw) if isinstance(e, dict)} if isinstance(raw, list) else {}
        self.notes = {id(e): _parse_note(e) for e in self.entries}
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


def _parse_note(entry):
    try:
        parsed = json.loads(entry.get("notes", ""))
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def fid(e):
    return e.get("id", "?") if isinstance(e, dict) else "?"


def subject(e, pos):
    """What names entry number pos in a contract report: its ID, or its JSON pointer when it has no usable ID."""
    i = e.get("id") if isinstance(e, dict) else None
    return i if isinstance(i, str) and i else f"/entries/{pos}"


class Item(str):
    """A failure text that also names the records it is about. The contract check reads the subjects."""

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
            first = seen[s]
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


def _d3_header(d):
    items = [f"_schema must be {SCHEMA}"] if d.get("_schema") != SCHEMA else []
    items += [f"{k} must be a string" for k in ("_output_path", "produced_at", "produced_by", "system_name")
              if not isinstance(d.get(k), str)]
    refs = d.get("_upstream_refs")
    if not isinstance(refs, dict):
        items.append("_upstream_refs must be an object")
    else:
        items += [f"_upstream_refs.{k} must be a string" for k in ("scope_tree", "context_diagram")
                  if not isinstance(refs.get(k), str)]
    if "coverage_notes" in d and not (isinstance(d["coverage_notes"], list) and all(isinstance(x, str) for x in d["coverage_notes"])):
        items.append("coverage_notes must be a list of strings")
    return items


def _d3_payload(i, who, ps):
    if not isinstance(ps, dict) or not isinstance(ps.get("name"), str):
        return [Item(f"{i}: payload_shape needs a name", who)]
    items = []
    for f in ps.get("fields", []):
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("type"), str):
            items.append(Item(f"{i}: a payload field needs a name and a type", who))
        elif "optional" in f and not isinstance(f["optional"], bool):
            items.append(Item(f"{i}: payload field {f['name']} optional must be true or false", who))
    return items


def _d3_entry(pos, e):
    if not isinstance(e, dict):
        return [Item("an entry is not an object", subject(e, pos))]
    i, who = fid(e), subject(e, pos)
    items = [Item(f"{i}: {k} must be a string", who) for k in ("name", "description", "source", "sink")
             if not isinstance(e.get(k), str)]
    if e.get("criticality") not in CRITICALITY:
        items.append(Item(f"{i}: criticality {e.get('criticality')!r} is not one of {', '.join(CRITICALITY)}", who))
    if e.get("pii_class") not in PII:
        items.append(Item(f"{i}: pii_class {e.get('pii_class')!r} is not one of {', '.join(PII)}", who))
    items += [Item(f"{i}: {k} must be true or false", who) for k in ("encryption_at_rest_required", "encryption_in_transit_required")
              if not isinstance(e.get(k), bool)]
    if "notes" in e and not isinstance(e["notes"], str):
        items.append(Item(f"{i}: notes must be a string", who))
    return items + _d3_payload(i, who, e.get("payload_shape"))


def d3(m):
    items = _d3_header(m.doc)
    raw = m.doc.get("entries")
    if not isinstance(raw, list) or not raw:
        items.append("entries must be a non-empty list")
        return FAIL(items)
    for pos, e in enumerate(raw):
        items.extend(_d3_entry(pos, e))
    return verdict_of(items)


def d4(m):
    if m.procs is None and m.exts is None:
        return GAP("the file and the spec declare no endpoints")
    known = set(m.procs or {}) | set(m.exts or {})
    items = [
        Item(f"{fid(e)} {e.get('name')}: {end} {e.get(end)!r} is not a declared process or external", m.ref(e))
        for e in m.entries for end in ("source", "sink") if e.get(end) not in known
    ]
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
    items, ids = [], {fid(e) for e in m.entries}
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


def _bad_p95_step(s):
    return not (isinstance(s, dict) and isinstance(s.get("step"), str) and isinstance(s.get("ms"), (int, float))
                and s["ms"] >= 0 and isinstance(s.get("tag"), str) and s["tag"].startswith(TAGS))


def d13(m):
    items = []
    for e, n in sync_flows(m):
        i, steps = fid(e), n.get("p95_steps_ms")
        if not isinstance(steps, list) or not steps:
            items.append(Item(f"{i} {e.get('name')}: sync flow with no p95 steps", m.ref(e)))
            continue
        if any(_bad_p95_step(s) for s in steps):
            items.append(Item(f"{i}: a p95 step needs a step name, ms of 0 or more, and a tag that starts with {', '.join(TAGS)}", m.ref(e)))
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


def need_jsonschema():
    try:
        import jsonschema
    except Exception as e:
        raise SC.BadInput(f"the jsonschema module is missing ({type(e).__name__}: {e})")
    return jsonschema


def pinned_schema():
    """The pinned schema, as a dict, with the SHA-256 of the file."""
    try:
        raw = SCHEMA_FILE.read_bytes()
        return SC.zod_view(json.loads(raw)), hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError) as e:
        raise SC.BadInput(f"the pinned schema {SCHEMA_FILE} cannot be read: {e}")


def schema_errors(doc, jsonschema):
    """Every place the copy breaks the pinned schema, in the view that ignores unknown keys."""
    schema, _ = pinned_schema()
    return sorted(jsonschema.Draft7Validator(schema).iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path])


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


DCHECKS = (d1, d2, d3, d4, d5, d6, d7, d8, d9, d10, d11, d12, d13, d14)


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
    return CheckSummary(res, counts, verdict)


def report_lines(summary, limit=20):
    out = SC.check_lines(summary.res, CHECK_IDS, limit)
    c = summary.counts
    cl = ", ".join(f"{k} {v}" for k, v in c["classes"].items())
    out.append(f"COUNTS flows {c['flows']}, processes {c['processes']}, externals {c['externals']}, "
               f"classes ({cl}), use cases named {c['use_cases_named']}, records {c['records']}")
    out.append(f"VERDICT {summary.verdict}")
    return out


def report_json(summary):
    return {"checks": SC.checks_json(summary.res, CHECK_IDS), "counts": summary.counts, "verdict": summary.verdict}


def finish(summary, report_path):
    print("\n".join(report_lines(summary)))
    if report_path:
        pathlib.Path(report_path).write_text(json.dumps(report_json(summary), indent=2) + "\n")
    return SC.EXIT[summary.verdict]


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
