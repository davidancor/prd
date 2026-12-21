"""The stage contract, shared by every stage script. Python 3 standard library only.

One calling form for every stage:

  <stage-script> apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  <stage-script> check --copy <merged copy> --report <report.json> [--upstream <stage>=<copy>]...
  <stage-script> draw  --copy <merged copy> --out <stage>-<stamp>.openflow.json [--viewer <viewer>]

Exit codes: 0 pass, 1 fail, 2 bad input. The text is in ../references/stage-contract.md.

A stage script hands its command line to main(). A command in the contract form goes to the
handler the script gave. Every other command goes to the script's own main, unchanged.
"""
import argparse
import decimal
import fnmatch
import glob
import hashlib
import json
import os
import re
import sys
import tempfile

REPORT_SCHEMA = "prd.stage-report.v1"
PROVENANCE = "merge-provenance.json"
OUT_OF_SCOPE = "out-of-scope.json"
OUT_OF_SCOPE_SCHEMA = "prd.out-of-scope.v1"
REPORT_SCHEMA_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references",
                                  "stage-report.schema.json")
CLASSES = ("record", "stage")
DRAWING_NAME = re.compile(r"^[a-z0-9-]+-\d{8}T\d{6}Z\.openflow\.json$")
PASS, FAIL, BAD_INPUT = 0, 1, 2


class BadInput(Exception):
    """The command cannot run on what it was given. Exit code 2."""


# RFC 8785 canonical JSON. Equal to c1v canonicalStringify for JSON data.

def _number(v):
    if isinstance(v, int):
        if abs(v) <= 2 ** 53:
            return str(v)
        v = float(v)  # JavaScript holds every number as a double.
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError("NaN and Infinity have no canonical JSON form")
    if v == 0:
        return "0"
    sign, digits, exp = decimal.Decimal(repr(v)).as_tuple()
    s = "".join(map(str, digits)).rstrip("0") or "0"
    exp += len(digits) - len(s)
    k, n = len(s), len(s) + exp  # n is the place of the decimal point, as in ECMAScript Number::toString.
    if k <= n <= 21:
        text = s + "0" * (n - k)
    elif 0 < n <= 21:
        text = s[:n] + "." + s[n:]
    elif -6 < n <= 0:
        text = "0." + "0" * -n + s
    else:
        e = n - 1
        text = s[0] + ("." + s[1:] if k > 1 else "") + "e" + ("+" if e >= 0 else "-") + str(abs(e))
    return ("-" if sign else "") + text


_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _string(s):
    out = ['"']
    for ch in s:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ch < " " or "\ud800" <= ch <= "\udfff":
            out.append("\\u%04x" % ord(ch))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def canonical(value):
    """The RFC 8785 text of a JSON value. Key order and number spelling in the source file do not matter."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical(v) for v in value) + "]"
    if isinstance(value, dict):
        for k in value:
            if not isinstance(k, str):
                raise ValueError(f"object key {k!r} is not a string")
        keys = sorted(value, key=lambda k: k.encode("utf-16-be", "surrogatepass"))
        return "{" + ",".join(_string(k) + ":" + canonical(value[k]) for k in keys) + "}"
    raise ValueError(f"{type(value).__name__} is not a JSON value")


def sha256_canonical(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def sha256_bytes(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# The merged copy. A folder from change/merge.py, or one JSON file.

def copy_docs(path):
    """Map of file name to parsed JSON, for each data file of the copy. The provenance file, the out-of-scope file and drawings are not data."""
    if os.path.isfile(path):
        names = [path]
    elif os.path.isdir(path):
        names = sorted(p for p in glob.glob(os.path.join(path, "*.json"))
                       if os.path.basename(p) not in (PROVENANCE, OUT_OF_SCOPE) and not p.endswith(".openflow.json"))
    else:
        raise BadInput(f"copy {path} does not exist")
    if not names:
        raise BadInput(f"copy {path} holds no data file")
    docs = {}
    for p in names:
        try:
            with open(p) as f:
                docs[os.path.basename(p)] = json.load(f)
        except ValueError as e:
            raise BadInput(f"{p} is not JSON: {e}")
    return docs


def read_object(path, what):
    """The parsed JSON object in a file. Bad input, naming the file, when it cannot be read or is not an object."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise BadInput(f"{what} {os.path.basename(path)} cannot be read as JSON: {e}")
    if not isinstance(doc, dict):
        raise BadInput(f"{what} {os.path.basename(path)} is not a JSON object")
    return doc


def copy_sha256(path):
    """The one hash of a merged copy. draw writes it as source_sha256 and fold.py recomputes it."""
    return sha256_canonical(copy_docs(path))


def change_records(path):
    """IDs the open change adds, revises or retires in this copy. Empty for a baseline copy or a single file."""
    prov = os.path.join(path, PROVENANCE) if os.path.isdir(path) else None
    if not prov or not os.path.exists(prov):
        return []
    with open(prov) as f:
        return [str(i) for i in json.load(f).get("change_records", [])]


def one_file(docs, pattern):
    """The name and document of the copy file whose name matches the glob pattern. Bad input when none or several match.

    A pattern such as n2-spec-*.json also picks n2-spec.json, the name a builder writes before a stamp is added.
    """
    unstamped = pattern[:-len("-*.json")] + ".json" if pattern.endswith("-*.json") else None
    hits = [n for n in docs if fnmatch.fnmatch(n, pattern) or n == unstamped]
    if len(hits) != 1:
        found = f"found {len(hits)}" + (": " + ", ".join(hits) if hits else "")
        raise BadInput(f"the copy needs one file named {pattern}, {found}")
    return hits[0], docs[hits[0]]


def one_doc(docs, pattern):
    """The document of the copy file whose name matches the glob pattern."""
    return one_file(docs, pattern)[1]


def uniq(seq):
    """The items of seq once each, in first-seen order."""
    seen, out = set(), []
    for s in seq:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def read_json(path, what):
    try:
        with open(path) as f:
            return json.load(f)
    except OSError as e:
        raise BadInput(f'{what} {path} cannot be read: {e.strerror}')
    except ValueError as e:
        raise BadInput(f'{what} {path} is not JSON: {e}')


def load_jsonschema():
    try:
        import jsonschema
    except ImportError:
        raise BadInput("the jsonschema module is missing")
    except Exception as e:  # the jsonschema of /usr/local/bin/python3 fails with a TypeError when run isolated
        raise BadInput(f"the jsonschema module did not import: {type(e).__name__}: {e}")
    return jsonschema


def out_of_scope_rules(copy_path):
    """Map of rule ID to {section, reason, owner} from out-of-scope.json in the copy folder. Empty when the copy has none."""
    path = os.path.join(copy_path, OUT_OF_SCOPE)
    if not os.path.isdir(copy_path) or not os.path.exists(path):
        return {}
    doc = read_object(path, "out-of-scope file")
    sections = doc.get("sections")
    if doc.get("_schema") != OUT_OF_SCOPE_SCHEMA or not isinstance(sections, list):
        raise BadInput(f"{OUT_OF_SCOPE} needs _schema {OUT_OF_SCOPE_SCHEMA} and a list of sections")
    out = {}
    for i, section in enumerate(sections):
        fields = ("section", "reason", "owner")
        rules = section.get("rules") if isinstance(section, dict) else None
        if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules) \
                or not all(isinstance(section.get(k), str) and section[k] for k in fields):
            raise BadInput(f"{OUT_OF_SCOPE} sections/{i} needs a section, a reason, an owner and a list of rule IDs")
        out.update({rule: {k: section[k] for k in fields} for rule in rules})
    return out


# The check report.

class Report:
    def __init__(self, stage, script_path, copy_path):
        self.stage = stage
        self.script = os.path.abspath(script_path)
        self.copy_path = os.path.abspath(copy_path)
        self.changed = change_records(copy_path)
        self.out_of_scope = out_of_scope_rules(copy_path)
        self.rules = []
        self.sources = []

    def source(self, path, commit="", sha256=""):
        """Name one file of the standard this check read, with the commit and hash it was pinned at."""
        self.sources.append({"path": path, "commit": commit, "sha256": sha256})

    def rule(self, rule_id, guide_row, rule_class, failures):
        """Add one rule. failures is a list of record IDs or JSON pointers, or True for a failure with none."""
        if rule_class not in CLASSES:
            raise ValueError(f"{rule_id}: class {rule_class} is not record or stage")
        if any(r["rule_id"] == rule_id for r in self.rules):
            raise ValueError(f"rule {rule_id} is reported twice")
        evidence = [] if failures in (True, False, None) else [str(x) for x in failures]
        failed = failures is True or bool(evidence)
        self.rules.append({"rule_id": rule_id, "guide_row": guide_row, "class": rule_class,
                           "status": "fail" if failed else "pass", "evidence": evidence})

    def not_run(self, rule_id, guide_row, rule_class, reason):
        """Add a rule that could not be judged: another rule blocks it, or a project input is missing.

        It is a counted stage failure, marked not_run. fold.py leaves a rule out of the count comparison
        when it did not run before the change or after it, so a fix that lets a rule run is never refused.
        For class 'record' the two entries of per_record are written, and the .baseline one carries the mark.
        """
        if rule_class == "record":
            self.rule(rule_id, guide_row, "record", [])
            rule_id += ".baseline"
        self.rule(rule_id, guide_row, "stage", [str(reason)])
        self.rules[-1]["not_run"] = True

    def per_record(self, rule_id, guide_row, failing_ids):
        """A rule about single records. Records of the open change fail the record class.
        Every other failing record counts under the stage rule <rule_id>.baseline."""
        failing = [str(i) for i in failing_ids]
        new = set(self.changed)
        self.rule(rule_id, guide_row, "record", [i for i in failing if i in new])
        self.rule(rule_id + ".baseline", guide_row, "stage", [i for i in failing if i not in new])

    def left_out(self, rule):
        """The rule as the report holds it. A rule of a section the copy records as out of scope is not judged."""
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
                "check_id": sha256_bytes(self.script),
                "copy": {"path": self.copy_path, "sha256": copy_sha256(self.copy_path)},
                "change_records": list(self.changed), "sources": list(self.sources), "rules": rules,
                "counts": {"record_failures": rec, "stage_failures": stg},
                "verdict": "fail" if rec or stg else "pass"}


def not_built_report(stage, script):
    """The report of a stage whose script does not exist yet. One stage failure, so the gap is counted, never hidden."""
    rid = stage.upper().replace("-", "_") + ".NOT_BUILT"
    return {"_schema": REPORT_SCHEMA, "stage": stage, "script": script, "check_id": "not-built",
            "copy": {"path": "", "sha256": ""}, "change_records": [], "sources": [],
            "rules": [{"rule_id": rid, "guide_row": rid,
                       "class": "stage", "status": "fail", "evidence": [f"{script} is not built"]}],
            "counts": {"record_failures": 0, "stage_failures": 1}, "verdict": "fail"}


def no_file_report(stage, script):
    """The report of a built stage in a project that has no file of it yet. The script does not run on an empty copy.

    One stage failure, so the gap is counted, never hidden. The change that brings the first file has no count to
    compare with, so gate.py stores the count of that file and compares from the next change on.
    """
    return {"_schema": REPORT_SCHEMA, "stage": stage, "script": script, "check_id": "no-file",
            "copy": {"path": "", "sha256": ""}, "change_records": [], "sources": [],
            "rules": [{"rule_id": stage.upper().replace("-", "_") + ".NO_FILE", "guide_row": "prd stage contract",
                       "class": "stage", "status": "fail", "evidence": ["the project has no file of this stage"]}],
            "counts": {"record_failures": 0, "stage_failures": 1}, "verdict": "fail"}


# Reports that gate.py writes in place of a stage script. They hold no rule of the stage.
NO_CHECK = ("not-built", "no-file")


_JSON_TYPES = {"object": dict, "array": list, "string": str, "integer": int}


def _schema_problems(value, schema, path):
    """Problems of one value against the keywords the report schema uses: type, const, enum, pattern, minLength,
    minimum, required, properties, additionalProperties and items."""
    here = path or "the report"
    kind = schema.get("type")
    if kind and (not isinstance(value, _JSON_TYPES[kind]) or (kind == "integer" and isinstance(value, bool))):
        return [f"{here} is not a {kind}"]
    if "const" in schema and value != schema["const"]:
        return [f"{here} is not {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{here} is {value!r}, not one of {schema['enum']}"]
    out = []
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(f"{here} is empty")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{here} does not match {schema['pattern']}")
    if isinstance(value, int) and value < schema.get("minimum", value):
        out.append(f"{here} is below {schema['minimum']}")
    if isinstance(value, dict):
        sub = (path + "/") if path else ""
        out += [f"{sub}{key} is missing" for key in schema.get("required", []) if key not in value]
        for key, item in value.items():
            if key in schema.get("properties", {}):
                out += _schema_problems(item, schema["properties"][key], sub + key)
            elif schema.get("additionalProperties") is False:
                out.append(f"{sub}{key} is not a key the schema lists")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            out += _schema_problems(item, schema["items"], f"{path}/{i}" if path else str(i))
    return out


def report_problems(doc):
    """Every way a report breaks ../references/stage-report.schema.json, or repeats a rule ID, or marks a rule wrongly."""
    if not isinstance(doc, dict):
        return ["the report is not an object"]
    with open(REPORT_SCHEMA_FILE) as f:
        out = _schema_problems(doc, json.load(f), "")
    seen = set()
    for i, r in enumerate(doc["rules"] if isinstance(doc.get("rules"), list) else []):
        if not isinstance(r, dict):
            continue
        if "not_run" in r and (r["not_run"] is not True or r.get("status") != "fail" or r.get("class") != "stage"):
            out.append(f"rules/{i}/not_run may only be true, on a failing stage rule")
        if ("out_of_scope" in r) != (r.get("status") == "out_of_scope"):
            out.append(f"rules/{i}/out_of_scope must be present exactly when the status is out_of_scope")
        if r.get("rule_id") in seen:
            out.append(f"rules/{i}/rule_id {r.get('rule_id')} repeats")
        seen.add(r.get("rule_id"))
    return out


def zod_view(schema):
    """A copy of a JSON Schema that ignores unknown keys, as the Zod source it was generated from does.

    Every stage validates through this view, in check and in apply. Missing fields, wrong types and enums still fail.
    """
    if isinstance(schema, dict):
        return {k: zod_view(v) for k, v in schema.items() if not (k == "additionalProperties" and v is False)}
    if isinstance(schema, list):
        return [zod_view(v) for v in schema]
    return schema


def write_new(path, text):
    """Refuse to overwrite. Every output gets a new name."""
    if os.path.exists(path):
        raise BadInput(f"refusing to overwrite {path}")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "x") as f:
        f.write(text)


def drawing_source(path):
    """The source_sha256 a drawing carries, or None."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc.get("source_sha256") if isinstance(doc, dict) else None


# Canvas stages. A record of a canvas stage points at what was drawn. No canvas is merged.

CANVAS_NODE_FIELDS = ("frame", "group_frame", "node")


def canvas_problems(record, cache=None):
    """Why a record's 'canvas' field does not point at something drawn. An empty list when it does.

    The field holds 'path', 'page' and at least one of 'frame', 'group_frame', 'node' (node IDs) or 'edge' (a connector ID).
    """
    cache = {} if cache is None else cache
    c = record.get("canvas")
    if not isinstance(c, dict):
        return ["no canvas field"]
    path, page_id = c.get("path"), c.get("page")
    if not path or not page_id:
        return ["canvas needs a path and a page"]
    if path not in cache:
        try:
            with open(path) as f:
                cache[path] = json.load(f)
        except (OSError, ValueError) as e:
            cache[path] = f"canvas {os.path.basename(str(path))} cannot be read: {e.__class__.__name__}"
    doc = cache[path]
    if isinstance(doc, str):
        return [doc]
    page = next((p for p in doc.get("pages", []) if p.get("id") == page_id), None)
    if page is None:
        return [f"canvas {os.path.basename(path)} has no page {page_id}"]
    nodes = {n.get("id") for n in page.get("nodes", [])}
    edges = {e.get("id") for e in page.get("connectors", [])}
    named = [f for f in CANVAS_NODE_FIELDS + ("edge",) if c.get(f)]
    if not named:
        return ["canvas names no frame, node or edge"]
    out = [f"{f} {c[f]} is not on page {page_id}" for f in CANVAS_NODE_FIELDS if c.get(f) and c[f] not in nodes]
    if c.get("edge") and c["edge"] not in edges:
        out.append(f"edge {c['edge']} is not on page {page_id}")
    return out


def canvas_stage(stage, prefix, argv, id_pattern, other_commands=None, script=None, more_rules=None):
    """The whole script of a canvas stage: apply and check over stage-files.json. Returns the exit code.

    more_rules(args, report, files) adds the stage's own rules. files is the stage-files.json document.
    """
    def drawn(r):
        return r.get("action", "add") != "retire" and r.get("kind") != "stage_effect"

    def check(args, report):
        files = one_doc(args.docs, "stage-files.json")
        cache, unreadable, bad = {}, [], []
        for a in files.get("artifacts", []):
            if not a["path"].endswith(".openflow.json"):
                continue
            try:
                with open(a["path"]) as f:
                    have = {p.get("id") for p in json.load(f).get("pages", [])}
            except (OSError, ValueError):
                unreadable.append(a["path"])
                continue
            unreadable += [f"{a['path']}#{p}" for p in a.get("pages", []) if p not in have]
        for r in files.get("records", []):
            if drawn(r):
                problems = canvas_problems(r, cache)
                if problems:
                    bad.append(str(r["id"]))
        report.rule(f"{prefix}.C1", f"{prefix}.C1", "stage", unreadable)
        report.per_record(f"{prefix}.C2", f"{prefix}.C2", bad)
        if more_rules:
            more_rules(args, report, files)

    def apply(records, args):
        out, cache = record_shape_problems(records, id_pattern), {}
        for r in records:
            if isinstance(r, dict) and r.get("id") and drawn(r):
                out += [f"{r['id']}: {p}" for p in canvas_problems(r, cache)]
        if out or not more_rules:
            return out
        # Run the stage's record rules on the stage as it will be with these records, so apply refuses
        # what check would refuse. A rule that needs an upstream copy does not run here. check runs it.
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import links as L
        from merge import merge, STAGE_FILES
        try:
            files = merge(L.load_manifest(args.manifest), stage, None)[0].get(STAGE_FILES)
        except SystemExit as e:
            raise BadInput(str(e))
        if not isinstance(files, dict):
            return out
        files = {**files, "records": list(files.get("records", [])) + [{**r, "cr": args.cr} for r in records]}
        report = Report(stage, script or __file__, args.out_dir)
        report.changed = [str(r["id"]) for r in records]
        more_rules(argparse.Namespace(**{**vars(args), "upstream": {}}), report, files)
        for rule in report.rules:
            if rule["class"] == "record" and rule["status"] == "fail":
                out += [f"{rid}: {rule['rule_id']} ({rule['guide_row']})" for rid in rule["evidence"]]
        return out

    def no_older_command(argv):
        print(f"{stage} has only the stage contract commands: apply and check", file=sys.stderr)
        return BAD_INPUT

    return main(stage, argv, other_commands or no_older_command, apply=apply, check=check, script=script)


# The viewer of the draw command that is running. main sets it, so scene_from_ofk keeps its signature.
_VIEWER = None


def _adapters():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import diagram_adapters
    return diagram_adapters


def scene_from_ofk(diagrams, name):
    """Turn OpenFlow DSL texts into one .openflow.json document, one page per diagram.

    diagrams is a list of (page name, DSL text). With the viewer openflowkit and npx on the path, this runs
    `npx -y openflowkit validate` and `convert`. With any other viewer, or with no npx, diagram_adapters reads the
    DSL and builds the scene in Python, so a drawing needs no Node. Both paths put the parsed pages on the scene
    under _pages, for the viewer file. main removes that key before it writes the scene.
    """
    import shutil
    import subprocess
    if not diagrams:
        raise BadInput("nothing to draw")
    adapters = _adapters()
    viewer, _ = _VIEWER or adapters.resolve_viewer(None, os.getcwd())
    npx = shutil.which("npx")
    if viewer != "openflowkit" or not npx:
        pages = [(page_name, adapters.parse_dsl(dsl)) for page_name, dsl in diagrams]
        scene = adapters.scene_from_graphs(pages, name)
        scene["_pages"] = pages
        return scene
    scene = None
    with tempfile.TemporaryDirectory() as tmp:
        for i, (page_name, dsl) in enumerate(diagrams, 1):
            src, out = os.path.join(tmp, f"d{i}.ofk"), os.path.join(tmp, f"d{i}.openflow.json")
            with open(src, "w") as f:
                f.write(dsl if dsl.endswith("\n") else dsl + "\n")
            for step in (["validate", src], ["convert", src, "-o", out]):
                try:
                    r = subprocess.run([npx, "-y", "openflowkit"] + step, capture_output=True, text=True,
                                       timeout=300, cwd=tmp)
                except (OSError, subprocess.TimeoutExpired) as e:
                    raise BadInput(f"openflowkit {step[0]} did not run: {e}")
                if r.returncode != 0:
                    raise BadInput(f"openflowkit {step[0]} refused diagram {i}, {page_name}: "
                                   + (r.stdout.strip() + " " + r.stderr.strip())[-600:])
            if not os.path.exists(out):
                raise BadInput(f"openflowkit convert wrote no file for diagram {i}, {page_name}")
            with open(out) as f:
                doc = json.load(f)
            pages = doc["pages"]
            if scene is None:
                scene = {**doc, "name": name, "pages": []}
            for n, page in enumerate(pages, 1):
                for frame in page["nodes"]:  # the real tool sizes a pinned group by its own estimate, which can run far past its children
                    kids = [k for k in page["nodes"] if k["parentId"] == frame["id"]]
                    if frame["parentId"] is None and kids:
                        right = max(k["transform"]["translation"]["x"] + k["size"]["width"] for k in kids) + 40
                        bottom = max(k["transform"]["translation"]["y"] + k["size"]["height"] for k in kids) + 40
                        frame["size"] = {"width": min(frame["size"]["width"], right), "height": min(frame["size"]["height"], bottom)}
                number = len(scene["pages"]) + 1
                scene["pages"].append({**page, "id": f"{scene['id']}:page-{number}",
                                       "name": page_name if len(pages) == 1 else f"{page_name} {n}"})
    try:
        scene["_pages"] = [(page_name, adapters.parse_dsl(dsl)) for page_name, dsl in diagrams]
    except Exception:  # openflowkit accepted the DSL, so the drawing stands even if the Python reader does not know a line
        pass
    else:
        adapters.place_pinned_groups(scene, scene["_pages"])
    return scene


def _write_drawing(out, scene, viewer, command, pages):
    """Writes the scene at out and, for a file viewer, the viewer file with the same stem. Returns the viewer file path or None.

    Both files are built in a folder beside out and moved to their names after every build step has succeeded. The scene
    moves last, so a run that stops earlier leaves neither file and a rerun is not refused as an overwrite.
    """
    adapters = _adapters()
    path = out[:-len(".openflow.json")] + adapters.EXTENSIONS[viewer] if pages and viewer in adapters.EXTENSIONS else None
    for target in (out, path):
        if target and os.path.exists(target):
            raise BadInput(f"refusing to overwrite {target}")
    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".draw-") as stage:
        staged_scene = os.path.join(stage, os.path.basename(out))
        with open(staged_scene, "x") as f:
            f.write(json.dumps(scene, indent=1) + "\n")
        if path:
            staged_viewer = os.path.join(stage, os.path.basename(path))
            if viewer == "custom":
                adapters.run_custom(command, pages, staged_viewer)
            else:
                with open(staged_viewer, "x") as f:
                    f.write(adapters.WRITERS[viewer](pages))
            os.replace(staged_viewer, path)
        os.replace(staged_scene, out)
    return path


# The result of one check of the older stage reports.

EXIT = {"PASS": 0, "ISSUES": 1, "BLOCKED": 2}


def pass_result(detail=""):
    return {"status": "PASS", "items": [], "detail": detail}


def fail_result(items, note=""):
    return {"status": "FAIL", "items": items, "note": note}


def gap_result(reason):
    return {"status": "GAP", "items": [], "reason": reason}


def check_lines(res, check_ids, limit):
    out = []
    for cid in check_ids:
        r = res[cid]
        if r["status"] == "PASS":
            out.append(f"{cid} PASS" + (f" {r['detail']}" if r.get("detail") else ""))
        elif r["status"] == "GAP":
            out.append(f"{cid} GAP {r['reason']}")
        else:
            it = r["items"]
            more = f" (+{len(it) - limit} more)" if len(it) > limit else ""
            note = f" [{r['note']}]" if r.get("note") else ""
            out.append(f"{cid} FAIL {len(it)}: " + "; ".join(it[:limit]) + more + note)
    return out


def checks_json(res, check_ids):
    checks = {}
    for cid in check_ids:
        r = res[cid]
        checks[cid] = {"status": r["status"], "count": len(r["items"]), "items": r["items"]}
        for k in ("reason", "detail", "note"):
            if r.get(k):
                checks[cid][k] = r[k]
    return checks


# Independent reads.

REVIEW_TESTS = ("one_obligation", "observer_check", "no_promise_away", "faithful")


def unread_rows(reviews, row_ids):
    """The rows that no independent review covers with all four tests. A row that nobody read is a gap."""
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
    ap = argparse.ArgumentParser(prog=f"{prog} {command}")
    if command == "apply":
        ap.add_argument("--manifest", required=True)
        ap.add_argument("--cr", required=True, help="the change request ID, such as CR-51")
        ap.add_argument("--records", required=True)
        ap.add_argument("--out-dir", required=True)
        ap.add_argument("--note", default="")
    else:
        ap.add_argument("--copy", required=True)
        ap.add_argument("--report" if command == "check" else "--out", required=True)
        ap.add_argument("--upstream", action="append", default=[])
        if command == "draw":
            ap.add_argument("--viewer", default=None, help="openflowkit, mermaid, plantuml, drawio, excalidraw, custom or none. "
                            "Without it, PRD_VIEWER, then plans/system-design/prd-settings.json, then openflowkit")
    for flag, kw in extra:
        ap.add_argument(flag, **kw)
    return ap


def is_contract_form(argv):
    return bool(argv) and (argv[0] in ("apply", "draw") or (argv[0] == "check" and "--copy" in argv))


def main(stage, argv, other_commands, apply=None, check=None, draw=None, check_flags=(), draw_flags=(), script=None):
    """Run one stage script command and return its exit code.

    apply(records, args) returns a list of problems. An empty list lets the delta file be written.
    check(args, report) adds rules to the report. args.docs holds the copy, args.upstream the other copies.
    draw(args) returns the .openflow.json document as a dict.
    check_flags and draw_flags are (flag, argparse keywords) pairs for the flags a stage adds.
    """
    argv = list(argv)
    if not is_contract_form(argv):
        return other_commands(argv)
    command = argv[0]
    script = script or sys.modules[other_commands.__module__].__file__
    prog = os.path.basename(script)
    handler = {"apply": apply, "check": check, "draw": draw}[command]
    extra = {"apply": (), "check": check_flags, "draw": draw_flags}[command]
    try:
        try:
            args = _parser(prog, command, extra).parse_args(argv[1:])
        except SystemExit:
            return BAD_INPUT
        if handler is None:
            raise BadInput(f"{prog} {command} is not built")
        if command == "apply":
            return _apply(stage, args, handler)
        args.upstream = upstream_paths(args.upstream)
        args.docs = copy_docs(args.copy)
        if command == "check":
            report = Report(stage, script, args.copy)
            handler(args, report)
            doc = report.doc()
            problems = report_problems(doc)
            if problems:
                raise BadInput("the report breaks its schema: " + "; ".join(problems))
            write_new(args.report, json.dumps(doc, indent=1) + "\n")
            c = doc["counts"]
            left_out = sum(r["status"] == "out_of_scope" for r in doc["rules"])
            print(f"{doc['verdict'].upper()} {stage}: {len(doc['rules'])} rules, "
                  f"record failures {c['record_failures']}, stage failures {c['stage_failures']}, "
                  f"out of scope {left_out}. {args.report}")
            return FAIL if doc["verdict"] == "fail" else PASS
        if not DRAWING_NAME.match(os.path.basename(args.out)):
            raise BadInput(f"--out must be named <stage>-<YYYYMMDDTHHMMSSZ>.openflow.json, got {os.path.basename(args.out)}")
        global _VIEWER
        _VIEWER = _adapters().resolve_viewer(args.viewer, os.getcwd())
        try:
            scene = handler(args)
        finally:
            viewer, command = _VIEWER
            _VIEWER = None
        if not isinstance(scene, dict):
            raise BadInput(f"{prog} draw returned no document")
        pages = scene.pop("_pages", None)
        scene["source_sha256"] = copy_sha256(args.copy)
        viewer_file = _write_drawing(args.out, scene, viewer, command, pages)
        print(f"PASS {stage}: drawing {args.out}, source_sha256 {scene['source_sha256']}"
              + (f", viewer file {viewer_file}" if viewer_file else ""))
        return PASS
    except BadInput as e:
        print(f"BAD INPUT {stage} {command}: {e}", file=sys.stderr)
        return BAD_INPUT


def _apply(stage, args, validate):
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import links as L
    from delta import build_delta
    try:
        manifest = L.load_manifest(args.manifest)
        with open(args.records) as f:
            records = json.load(f)
    except (OSError, ValueError, SystemExit) as e:
        raise BadInput(str(e))
    if not isinstance(records, list) or not records:
        raise BadInput("records must be a list with at least one record")
    found = sorted(glob.glob(os.path.join(args.out_dir, f"change-request-{args.cr}-*.json")))
    if not found:
        raise BadInput(f"no change-request-{args.cr}-*.json in {args.out_dir}")
    cr_path = found[-1]
    try:
        cr = L.load_cr(cr_path)
    except SystemExit as e:
        raise BadInput(str(e))
    problems = list(validate(records, args) or [])
    if problems:
        print(f"FAIL {stage} apply: {len(problems)} record problems. No delta written.")
        for p in problems:
            print(" ", p)
        return FAIL
    try:
        doc = build_delta(manifest, cr, stage, records, note=args.note, produced_by=f"prd stage script, {stage}",
                          manifest_path=args.manifest)
    except SystemExit as e:
        raise BadInput(str(e))
    out = os.path.join(args.out_dir, f"change-delta-{stage}-{cr['id']}-{doc['produced_at']}.json")
    write_new(out, json.dumps(doc, indent=1) + "\n")
    print(f"PASS {stage} apply: {len(records)} records. {out}")
    return PASS


def record_shape_problems(records, id_pattern=None):
    """Problems every stage's apply reports: the fields change-format.md requires of a record."""
    out, pattern = [], re.compile(id_pattern) if id_pattern else None
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            out.append(f"records/{i} is not an object")
            continue
        rid = r.get("id")
        if not isinstance(rid, str) or not rid:
            out.append(f"records/{i} has no id")
            continue
        if r.get("action", "add") not in ("add", "revise", "retire"):
            out.append(f"{rid}: action {r.get('action')!r} is not add, revise or retire")
        if not isinstance(r.get("up"), list) or not r.get("up"):
            out.append(f"{rid}: no up-links")
        if r.get("action", "add") != "retire" and r.get("kind") != "stage_effect" and not isinstance(r.get("body"), dict):
            out.append(f"{rid}: no body")
        if pattern and not pattern.match(rid):
            out.append(f"{rid}: the ID does not match {id_pattern}")
    return out
