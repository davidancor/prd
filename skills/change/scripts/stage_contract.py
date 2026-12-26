"""Shared stage contract (apply/check/draw, exit codes 0/1/2). Python 3 stdlib only. Spec: ../references/stage-contract.md."""
import argparse, contextvars, decimal, fnmatch, glob, hashlib, json, os, re, sys, types
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

REPORT_SCHEMA, PROVENANCE = "prd.stage-report.v1", "merge-provenance.json"
OUT_OF_SCOPE, OUT_OF_SCOPE_SCHEMA = "out-of-scope.json", "prd.out-of-scope.v1"
REPORT_SCHEMA_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references", "stage-report.schema.json")
CLASSES, NO_CHECK = ("record", "stage"), ("not-built", "no-file")
DRAWING_NAME = re.compile(r"^[a-z0-9-]+-\d{8}T\d{6}Z\.openflow\.json$")
PASS, FAIL, BAD_INPUT = 0, 1, 2
REVIEW_TESTS = ("one_obligation", "observer_check", "no_promise_away", "faithful")
EXIT = types.MappingProxyType({"PASS": 0, "ISSUES": 1, "BLOCKED": 2})
_ESCAPES = types.MappingProxyType({'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"})
_JSON_TYPES = types.MappingProxyType({"object": dict, "array": list, "string": str, "integer": int})
_SKIP_PY = frozenset({"change_fixtures.py"})


class BadInput(Exception):
    """The command cannot run on what it was given. Exit code 2."""


def _local_module(name):
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    return __import__(name)


# RFC 8785 canonical JSON and closure-based hashing.
def _format_decimal(s, n):
    k = len(s)
    if k <= n <= 21:
        return s + "0" * (n - k)
    if 0 < n <= 21:
        return s[:n] + "." + s[n:]
    if -6 < n <= 0:
        return "0." + "0" * -n + s
    e = n - 1
    return s[0] + ("." + s[1:] if k > 1 else "") + "e" + ("+" if e >= 0 else "-") + str(abs(e))
def _number(v):
    if isinstance(v, int):
        if abs(v) <= 2 ** 53:
            return str(v)
        v = float(v)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError("NaN and Infinity have no canonical JSON form")
    if v == 0:
        return "0"
    sign, digits, exp = decimal.Decimal(repr(v)).as_tuple()
    s = "".join(map(str, digits)).rstrip("0") or "0"
    return ("-" if sign else "") + _format_decimal(s, exp + len(digits))
def _string(s):
    return '"' + "".join(_ESCAPES[c] if c in _ESCAPES else ("\\u%04x" % ord(c) if c < " " or "\ud800" <= c <= "\udfff" else c) for c in s) + '"'
def _canonical_object(value):
    bad = next((k for k in value if not isinstance(k, str)), None)
    if bad is not None:
        raise ValueError(f"object key {bad!r} is not a string")
    keys = sorted(value, key=lambda k: k.encode("utf-16-be", "surrogatepass"))
    return "{" + ",".join(_string(k) + ":" + canonical(value[k]) for k in keys) + "}"
def canonical(value):
    if value is None or isinstance(value, bool):
        return "null" if value is None else ("true" if value else "false")
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical(v) for v in value) + "]"
    if isinstance(value, dict):
        return _canonical_object(value)
    raise ValueError(f"{type(value).__name__} is not a JSON value")
def sha256_canonical(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()
def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()
def sha256_bytes(path):
    return hashlib.sha256(_read_bytes(path)).hexdigest()
def _py_members(folder, exclude=()):
    if not os.path.isdir(folder):
        return ()
    skip = _SKIP_PY | set(exclude)
    return tuple(sorted(n for n in os.listdir(folder) if n.endswith(".py") and not n.startswith("test_") and n not in skip and os.path.isfile(os.path.join(folder, n))))
def _schema_label(skill_dir, real_schema):
    try:
        rel = os.path.relpath(real_schema, skill_dir)
    except ValueError:
        return os.path.basename(real_schema)
    if rel == ".." or rel.startswith(".." + os.sep):
        return os.path.basename(real_schema)
    return rel.replace(os.sep, "/")
def compute_check_id(script_path: str, schema_files: Sequence[str] = ()) -> str:
    """Deterministic sha256 over the entrypoint, non-test sibling .py files, kernel .py files, and pinned schemas."""
    real = os.path.realpath(script_path)
    h = hashlib.sha256(_read_bytes(real))
    sdir, base = os.path.dirname(real), os.path.basename(real)
    skill_dir = os.path.dirname(sdir)
    for name in _py_members(sdir, (base,)):
        h.update(name.encode("utf-8") + b"\0" + _read_bytes(os.path.join(sdir, name)))
    kdir = os.path.dirname(os.path.realpath(__file__))
    for name in _py_members(kdir):
        h.update(f"kernel:{name}\0".encode("utf-8") + _read_bytes(os.path.join(kdir, name)))
    pinned = sorted((_schema_label(skill_dir, rs), rs) for rs in (os.path.realpath(p) for p in schema_files))
    for label, real_schema in pinned:
        h.update(f"schema:{label}\0".encode("utf-8") + _read_bytes(real_schema))
    return h.hexdigest()


# The merged copy.
def _load_copy_file(path):
    try:
        with open(path) as f:
            return json.load(f)
    except ValueError as e:
        raise BadInput(f"{path} is not JSON: {e}")
def copy_docs(path):
    if os.path.isfile(path):
        names = [path]
    elif os.path.isdir(path):
        names = sorted(p for p in glob.glob(os.path.join(path, "*.json")) if os.path.basename(p) not in (PROVENANCE, OUT_OF_SCOPE) and not p.endswith(".openflow.json"))
    else:
        raise BadInput(f"copy {path} does not exist")
    if not names:
        raise BadInput(f"copy {path} holds no data file")
    return {os.path.basename(p): _load_copy_file(p) for p in names}
def read_json(path, what):
    try:
        with open(path) as f:
            return json.load(f)
    except OSError as e:
        raise BadInput(f"{what} {path} cannot be read: {e.strerror}")
    except ValueError as e:
        raise BadInput(f"{what} {path} is not JSON: {e}")
def read_object(path, what):
    doc = read_json(path, what)
    if not isinstance(doc, dict):
        raise BadInput(f"{what} {os.path.basename(path)} is not a JSON object")
    return doc
def copy_sha256(path):
    return sha256_canonical(copy_docs(path))
def change_records(path):
    prov = os.path.join(path, PROVENANCE) if os.path.isdir(path) else None
    if not prov or not os.path.exists(prov):
        return []
    with open(prov) as f:
        return [str(i) for i in json.load(f).get("change_records", [])]
def one_file(docs, pattern):
    unstamped = pattern[:-len("-*.json")] + ".json" if pattern.endswith("-*.json") else None
    hits = [n for n in docs if fnmatch.fnmatch(n, pattern) or n == unstamped]
    if len(hits) != 1:
        raise BadInput(f"the copy needs one file named {pattern}, found {len(hits)}" + (": " + ", ".join(hits) if hits else ""))
    return hits[0], docs[hits[0]]
def one_doc(docs, pattern):
    return one_file(docs, pattern)[1]
def uniq(seq):
    return list(dict.fromkeys(seq))
def load_jsonschema():
    try:
        import jsonschema
    except ImportError:
        raise BadInput("the jsonschema module is missing")
    except Exception as e:
        raise BadInput(f"the jsonschema module did not import: {type(e).__name__}: {e}")
    return jsonschema
def out_of_scope_rules(copy_path):
    path = os.path.join(copy_path, OUT_OF_SCOPE)
    if not os.path.isdir(copy_path) or not os.path.exists(path):
        return {}
    doc = read_object(path, "out-of-scope file")
    sections, fields = doc.get("sections"), ("section", "reason", "owner")
    if doc.get("_schema") != OUT_OF_SCOPE_SCHEMA or not isinstance(sections, list):
        raise BadInput(f"{OUT_OF_SCOPE} needs _schema {OUT_OF_SCOPE_SCHEMA} and a list of sections")
    out = {}
    for i, sec in enumerate(sections):
        rules = sec.get("rules") if isinstance(sec, dict) else None
        if not (isinstance(rules, list) and all(isinstance(r, str) for r in rules) and all(isinstance(sec.get(k), str) and sec[k] for k in fields)):
            raise BadInput(f"{OUT_OF_SCOPE} sections/{i} needs a section, a reason, an owner and a list of rule IDs")
        out.update({rule: {k: sec[k] for k in fields} for rule in rules})
    return out


# The check report.
def _unpack_rule_args(rule_id, args, name):
    if len(args) == 2:
        return rule_id, args[0], args[1]
    if len(args) == 3:
        return args[0], args[1], args[2]
    raise TypeError(f"{name}() takes 3 or 4 arguments ({len(args) + 2} given)")


class Report:
    def __init__(self, stage, script_path, copy_path):
        self.stage, self.script, self.copy_path = stage, os.path.abspath(script_path), os.path.abspath(copy_path)
        self.changed, self.out_of_scope = change_records(copy_path), out_of_scope_rules(copy_path)
        self.schema_files, self.rules, self.sources = (), [], []
    def pin_schemas(self, schema_files):
        self.schema_files = tuple(schema_files)
    def source(self, path, commit="", sha256=""):
        self.sources.append({"path": path, "commit": commit, "sha256": sha256})
    def rule(self, rule_id, *args):
        guide_row, rule_class, failures = _unpack_rule_args(rule_id, args, "rule")
        if rule_class not in CLASSES:
            raise ValueError(f"{rule_id}: class {rule_class} is not record or stage")
        if any(r["rule_id"] == rule_id for r in self.rules):
            raise ValueError(f"rule {rule_id} is reported twice")
        evidence = [] if failures in (True, False, None) else [str(x) for x in failures]
        self.rules.append({"rule_id": rule_id, "guide_row": guide_row, "class": rule_class,
                           "status": "fail" if (failures is True or bool(evidence)) else "pass", "evidence": evidence})
    def not_run(self, rule_id, *args):
        guide_row, rule_class, reason = _unpack_rule_args(rule_id, args, "not_run")
        if rule_class == "record":
            self.rule(rule_id, guide_row, "record", [])
            rule_id += ".baseline"
        self.rule(rule_id, guide_row, "stage", [str(reason)])
        self.rules[-1]["not_run"] = True
    def per_record(self, rule_id, guide_row, failing_ids):
        failing, new = [str(i) for i in failing_ids], set(self.changed)
        self.rule(rule_id, guide_row, "record", [i for i in failing if i in new])
        self.rule(rule_id + ".baseline", guide_row, "stage", [i for i in failing if i not in new])
    def left_out(self, rule):
        scope = self.out_of_scope.get(rule["rule_id"]) or self.out_of_scope.get(rule["rule_id"].removesuffix(".baseline"))
        if not scope:
            return rule
        return {"rule_id": rule["rule_id"], "guide_row": rule["guide_row"], "class": rule["class"],
                "status": "out_of_scope", "evidence": [], "out_of_scope": scope}
    def doc(self):
        rules = [self.left_out(r) for r in self.rules]
        rec = sum(max(1, len(r["evidence"])) for r in rules if r["class"] == "record" and r["status"] == "fail")
        stg = sum(max(1, len(r["evidence"])) for r in rules if r["class"] == "stage" and r["status"] == "fail")
        return {"_schema": REPORT_SCHEMA, "stage": self.stage, "script": self.script,
                "check_id": compute_check_id(self.script, self.schema_files),
                "copy": {"path": self.copy_path, "sha256": copy_sha256(self.copy_path)},
                "change_records": list(self.changed), "sources": list(self.sources), "rules": rules,
                "counts": {"record_failures": rec, "stage_failures": stg}, "verdict": "fail" if rec or stg else "pass"}


def _synthetic_report(stage, script, meta):
    check_id, rid, guide_row, reason = meta
    return {"_schema": REPORT_SCHEMA, "stage": stage, "script": script, "check_id": check_id,
            "copy": {"path": "", "sha256": ""}, "change_records": [], "sources": [],
            "rules": [{"rule_id": rid, "guide_row": guide_row, "class": "stage", "status": "fail", "evidence": [reason]}],
            "counts": {"record_failures": 0, "stage_failures": 1}, "verdict": "fail"}
def not_built_report(stage, script):
    rid = stage.upper().replace("-", "_") + ".NOT_BUILT"
    return _synthetic_report(stage, script, ("not-built", rid, rid, f"{script} is not built"))
def no_file_report(stage, script):
    rid = stage.upper().replace("-", "_") + ".NO_FILE"
    return _synthetic_report(stage, script, ("no-file", rid, "prd stage contract", "the project has no file of this stage"))
def _schema_type_error(value, schema, here):
    kind = schema.get("type")
    if kind and (not isinstance(value, _JSON_TYPES[kind]) or (kind == "integer" and isinstance(value, bool))):
        return [f"{here} is not a {kind}"]
    if "const" in schema and value != schema["const"]:
        return [f"{here} is not {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{here} is {value!r}, not one of {schema['enum']}"]
    return None
def _schema_container_problems(value, schema, path):
    if isinstance(value, dict):
        sub, props = (path + "/") if path else "", schema.get("properties", {})
        out = [f"{sub}{k} is missing" for k in schema.get("required", []) if k not in value]
        for k, item in value.items():
            out += _schema_problems(item, props[k], sub + k) if k in props else ([f"{sub}{k} is not a key the schema lists"] if schema.get("additionalProperties") is False else [])
        return out
    if isinstance(value, list) and "items" in schema:
        return [p for i, item in enumerate(value) for p in _schema_problems(item, schema["items"], f"{path}/{i}" if path else str(i))]
    return []
def _schema_problems(value, schema, path):
    here = path or "the report"
    err = _schema_type_error(value, schema, here)
    if err is not None:
        return err
    out = []
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(f"{here} is empty")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{here} does not match {schema['pattern']}")
    elif isinstance(value, int) and value < schema.get("minimum", value):
        out.append(f"{here} is below {schema['minimum']}")
    return out + _schema_container_problems(value, schema, path)
def _rule_problems(i, r, seen):
    rid = r.get("rule_id")
    out = [m for cond, m in (
        ("not_run" in r and (r["not_run"] is not True or r.get("status") != "fail" or r.get("class") != "stage"),
         f"rules/{i}/not_run may only be true, on a failing stage rule"),
        (("out_of_scope" in r) != (r.get("status") == "out_of_scope"),
         f"rules/{i}/out_of_scope must be present exactly when the status is out_of_scope"),
        (rid in seen, f"rules/{i}/rule_id {rid} repeats"),
    ) if cond]
    seen.add(rid)
    return out
def report_problems(doc):
    if not isinstance(doc, dict):
        return ["the report is not an object"]
    with open(REPORT_SCHEMA_FILE) as f:
        out = _schema_problems(doc, json.load(f), "")
    seen = set()
    return out + [p for i, r in enumerate(doc["rules"] if isinstance(doc.get("rules"), list) else []) if isinstance(r, dict) for p in _rule_problems(i, r, seen)]
def zod_view(schema):
    if isinstance(schema, dict):
        return {k: zod_view(v) for k, v in schema.items() if not (k == "additionalProperties" and v is False)}
    return [zod_view(v) for v in schema] if isinstance(schema, list) else schema
def write_new(path, text):
    if os.path.exists(path):
        raise BadInput(f"refusing to overwrite {path}")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "x") as f:
        f.write(text)
def drawing_source(path):
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc.get("source_sha256") if isinstance(doc, dict) else None


# Drawing context, StageSpec, and scene builders.
@dataclass(frozen=True)
class DrawContext:
    viewer: str
    command: Optional[str] = None
    def scene_from_ofk(self, diagrams, name):
        return scene_from_ofk(diagrams, name, ctx=self)


@dataclass(frozen=True)
class StageSpec:
    stage: str
    script: str
    apply: Optional[Callable] = None
    check: Optional[Callable] = None
    draw: Optional[Callable] = None
    other_commands: Optional[Callable] = None
    check_flags: tuple = ()
    draw_flags: tuple = ()
    schema_files: tuple[str, ...] = ()


_DRAW_CTX: contextvars.ContextVar[Optional[DrawContext]] = contextvars.ContextVar("_DRAW_CTX", default=None)

def _adapters():
    return _local_module("diagram_adapters")
def _diagram_scene():
    return _local_module("diagram_scene")
def scene_from_ofk(diagrams, name, ctx=None):
    if not diagrams:
        raise BadInput("nothing to draw")
    active = ctx or _DRAW_CTX.get() or DrawContext(*_adapters().resolve_viewer(None, os.getcwd()))
    return _diagram_scene().build_scene(diagrams, name, active.viewer)


# Older stage report helpers and independent reads.
def pass_result(detail=""):
    return {"status": "PASS", "items": [], "detail": detail}
def fail_result(items, note=""):
    return {"status": "FAIL", "items": items, "note": note}
def gap_result(reason):
    return {"status": "GAP", "items": [], "reason": reason}
def check_lines(res, check_ids, limit):
    def fmt(cid, r):
        if r["status"] == "PASS":
            return f"{cid} PASS" + (f" {r['detail']}" if r.get("detail") else "")
        if r["status"] == "GAP":
            return f"{cid} GAP {r['reason']}"
        it, more = r["items"], f" (+{len(r['items']) - limit} more)" if len(r["items"]) > limit else ""
        return f"{cid} FAIL {len(it)}: " + "; ".join(it[:limit]) + more + (f" [{r['note']}]" if r.get("note") else "")
    return [fmt(cid, res[cid]) for cid in check_ids]
def checks_json(res, check_ids):
    return {cid: {"status": res[cid]["status"], "count": len(res[cid]["items"]), "items": res[cid]["items"],
                  **{k: res[cid][k] for k in ("reason", "detail", "note") if res[cid].get(k)}} for cid in check_ids}
def unread_rows(reviews, row_ids):
    read = {i for r in (reviews if isinstance(reviews, list) else []) if isinstance(r, dict) and r.get("kind") == "independent"
            and isinstance(r.get("tests"), list) and all(t in r["tests"] for t in REVIEW_TESTS)
            for i in (r.get("row_ids") if isinstance(r.get("row_ids"), list) else []) if isinstance(i, str)}
    return [i for i in row_ids if i not in read]


# Command dispatch.
def upstream_paths(values):
    out = {}
    for v in values:
        stage, sep, path = v.partition("=")
        if not sep or not stage or not path:
            raise BadInput(f"--upstream wants <stage>=<copy>, got {v}")
        out[stage] = path
    return out
def _parser(prog, command, extra):
    ap = argparse.ArgumentParser(prog=f"{prog} {command}", allow_abbrev=False)
    if command == "apply":
        for flag in ("--manifest", "--cr", "--records", "--out-dir"):
            ap.add_argument(flag, required=True)
        ap.add_argument("--note", default="")
    else:
        ap.add_argument("--copy", required=True)
        ap.add_argument("--report" if command == "check" else "--out", required=True)
        ap.add_argument("--upstream", action="append", default=[])
        if command == "draw":
            ap.add_argument("--viewer", default=None)
    for flag, kw in extra:
        ap.add_argument(flag, **kw)
    return ap
def is_contract_form(argv):
    return bool(argv) and (argv[0] in ("apply", "draw") or (argv[0] == "check" and "--copy" in argv))
def _run_check(spec, args, handler):
    report = Report(spec.stage, spec.script, args.copy)
    report.pin_schemas(spec.schema_files)
    handler(args, report)
    doc = report.doc()
    problems = report_problems(doc)
    if problems:
        raise BadInput("the report breaks its schema: " + "; ".join(problems))
    write_new(args.report, json.dumps(doc, indent=1) + "\n")
    c, left_out = doc["counts"], sum(r["status"] == "out_of_scope" for r in doc["rules"])
    print(f"{doc['verdict'].upper()} {spec.stage}: {len(doc['rules'])} rules, record failures {c['record_failures']}, stage failures {c['stage_failures']}, out of scope {left_out}. {args.report}")
    return FAIL if doc["verdict"] == "fail" else PASS
def _run_draw(spec, args, handler):
    if not DRAWING_NAME.match(os.path.basename(args.out)):
        raise BadInput(f"--out must be named <stage>-<YYYYMMDDTHHMMSSZ>.openflow.json, got {os.path.basename(args.out)}")
    ctx = DrawContext(*_adapters().resolve_viewer(args.viewer, os.getcwd()))
    args.draw_ctx, token = ctx, _DRAW_CTX.set(ctx)
    try:
        scene = handler(args)
    finally:
        _DRAW_CTX.reset(token)
    if not isinstance(scene, dict):
        raise BadInput(f"{os.path.basename(spec.script)} draw returned no document")
    pages, scene["source_sha256"] = scene.pop("_pages", None), copy_sha256(args.copy)
    viewer_file = _diagram_scene().write_drawing(args.out, scene, (ctx.viewer, ctx.command, pages))
    print(f"PASS {spec.stage}: drawing {args.out}, source_sha256 {scene['source_sha256']}" + (f", viewer file {viewer_file}" if viewer_file else ""))
    return PASS
def _dispatch(spec, command, rest):
    prog, handler = os.path.basename(spec.script), getattr(spec, command)
    extra = spec.check_flags if command == "check" else (spec.draw_flags if command == "draw" else ())
    try:
        args = _parser(prog, command, extra).parse_args(rest)
    except SystemExit:
        return BAD_INPUT
    if handler is None:
        raise BadInput(f"{prog} {command} is not built")
    if command == "apply":
        return _apply(spec.stage, args, handler)
    args.upstream, args.docs = upstream_paths(args.upstream), copy_docs(args.copy)
    return _run_check(spec, args, handler) if command == "check" else _run_draw(spec, args, handler)
def run(spec: StageSpec, argv: Optional[Sequence[str]] = None) -> int:
    """Run one stage script command from a StageSpec and return its exit code."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    if not is_contract_form(args_list):
        if spec.other_commands is not None:
            return spec.other_commands(args_list)
        print(f"BAD INPUT {spec.stage}: unrecognized command", file=sys.stderr)
        return BAD_INPUT
    try:
        return _dispatch(spec, args_list[0], args_list[1:])
    except BadInput as e:
        print(f"BAD INPUT {spec.stage} {args_list[0]}: {e}", file=sys.stderr)
        return BAD_INPUT
def _load_apply_inputs(args, links_mod):
    errs = (OSError, ValueError, links_mod.ChangeError, SystemExit)
    try:
        manifest = links_mod.load_manifest(args.manifest)
        with open(args.records) as f:
            records = json.load(f)
    except errs as e:
        raise BadInput(str(e))
    if not isinstance(records, list) or not records:
        raise BadInput("records must be a list with at least one record")
    found = sorted(glob.glob(os.path.join(args.out_dir, f"change-request-{args.cr}-*.json")))
    if not found:
        raise BadInput(f"no change-request-{args.cr}-*.json in {args.out_dir}")
    try:
        return manifest, records, links_mod.load_cr(found[-1])
    except errs as e:
        raise BadInput(str(e))
def _apply(stage, args, validate):
    L, build_delta = _local_module("links"), _local_module("delta").build_delta
    manifest, records, cr = _load_apply_inputs(args, L)
    problems = list(validate(records, args) or [])
    if problems:
        print(f"FAIL {stage} apply: {len(problems)} record problems. No delta written.\n" + "\n".join(f"  {p}" for p in problems))
        return FAIL
    errs = (OSError, ValueError, L.ChangeError, SystemExit)
    try:
        doc = build_delta(manifest, cr, stage, records, note=args.note, produced_by=f"prd stage script, {stage}", manifest_path=args.manifest)
    except errs as e:
        raise BadInput(str(e))
    out = os.path.join(args.out_dir, f"change-delta-{stage}-{cr['id']}-{doc['produced_at']}.json")
    write_new(out, json.dumps(doc, indent=1) + "\n")
    print(f"PASS {stage} apply: {len(records)} records. {out}")
    return PASS
def _record_problems(i, r, pattern):
    if not isinstance(r, dict):
        return [f"records/{i} is not an object"]
    rid = r.get("id")
    if not isinstance(rid, str) or not rid:
        return [f"records/{i} has no id"]
    act = r.get("action", "add")
    return [msg for bad, msg in (
        (act not in ("add", "revise", "retire"), f"{rid}: action {r.get('action')!r} is not add, revise or retire"),
        (not isinstance(r.get("up"), list) or not r.get("up"), f"{rid}: no up-links"),
        (act != "retire" and r.get("kind") != "stage_effect" and not isinstance(r.get("body"), dict), f"{rid}: no body"),
        (bool(pattern and not pattern.match(rid)), f"{rid}: the ID does not match {pattern.pattern}" if pattern else ""),
    ) if bad]
def record_shape_problems(records, id_pattern=None):
    pattern = re.compile(id_pattern) if id_pattern else None
    return [p for i, r in enumerate(records) for p in _record_problems(i, r, pattern)]
