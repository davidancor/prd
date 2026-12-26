"""G-1 rule engine core, schema fragment evaluators, and G1Context for ffbd.py."""
from __future__ import annotations

from dataclasses import dataclass
import fnmatch
import json
import pathlib
import re
import sys
import types
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
import ffbd_checks as FC  # noqa: E402

NotRun = RE.NotRun

REFS = HERE.parent / "references"
PHASE_SLUGS = types.MappingProxyType({
    "0a": "phase-0a-ingest-m2-handoff",
    "6": "phase-6-shortcuts-reference-blocks",
    "11": "phase-11-ffbd-to-decision-matrix",
})
ENGINE_FILE = REFS / "m3-ffbd.json"
ENGINE_SOURCE = "skills/ffbd/references/m3-ffbd.json"
GATE_ID = re.compile(r"^(OR|AND|IT)\.\d+$")
ENVELOPE = types.MappingProxyType({
    "_schema": ("only", "type"),
    "_output_path": True,
    "_phase_status": True,
    "metadata": True,
})

G1_ROWS = types.MappingProxyType({
    "FFBD.R01": "stage", "FFBD.R02": "stage", "FFBD.R03": "stage", "FFBD.R04": "stage", "FFBD.R05": "stage",
    "FFBD.R06": "stage", "FFBD.R07": "stage", "FFBD.R08": "record", "FFBD.R09": "record", "FFBD.R10": "record",
    "FFBD.R11": "record", "FFBD.R12": "record", "FFBD.R13": "record", "FFBD.R14": "record", "FFBD.R15": "record",
    "FFBD.R16": "record", "FFBD.R17": "record", "FFBD.R18": "record", "FFBD.R19": "stage", "FFBD.R20": "record",
    "FFBD.R21": "record", "FFBD.R22": "record", "FFBD.R23": "record", "FFBD.R24": "record", "FFBD.R25": "stage",
    "FFBD.R26": "stage", "FFBD.R27": "stage", "FFBD.R28": "record",
    "FFBD.R40": "stage", "FFBD.R41": "stage", "FFBD.R42": "stage", "FFBD.R43": "record", "FFBD.R44": "record",
    "FFBD.R45": "record", "FFBD.R46": "record", "FFBD.R47": "record", "FFBD.R48": "record", "FFBD.R49": "record",
    "FFBD.R50": "record", "FFBD.R51": "record", "FFBD.R52": "record", "FFBD.R53": "record", "FFBD.R54": "record",
    "FFBD.R55": "record", "FFBD.R56": "stage", "FFBD.R57": "record", "FFBD.R58": "record", "FFBD.R59": "stage",
    "FFBD.R60": "stage", "FFBD.R61": "stage", "FFBD.R62": "stage", "FFBD.R63": "record", "FFBD.R64": "record",
    "FFBD.R65": "record", "FFBD.R66": "record", "FFBD.R67": "record", "FFBD.R68": "stage", "FFBD.R69": "stage",
    "FFBD.R70": "stage", "FFBD.R71": "stage",
    "FFBD.R72": "stage", "FFBD.R73": "stage", "FFBD.R74": "stage", "FFBD.R75": "stage", "FFBD.R76": "record",
    "FFBD.R77": "record", "FFBD.R78": "record", "FFBD.R79": "record", "FFBD.R80": "record", "FFBD.R81": "record",
    "FFBD.R82": "record", "FFBD.R83": "record", "FFBD.R84": "record", "FFBD.R85": "record", "FFBD.R86": "record",
    "FFBD.R87": "stage", "FFBD.R88": "stage", "FFBD.R89": "record", "FFBD.R90": "record", "FFBD.R91": "record",
    "FFBD.R92": "record", "FFBD.R93": "record", "FFBD.R94": "record", "FFBD.R95": "record", "FFBD.R96": "record",
    "FFBD.R97": "record", "FFBD.R98": "stage", "FFBD.R99": "stage", "FFBD.R100": "stage", "FFBD.R101": "stage",
    "FFBD.R102": "stage", "FFBD.R103": "stage", "FFBD.R104": "stage", "FFBD.R105": "stage", "FFBD.R106": "stage",
    "FFBD.R107": "stage",
    "FFBD.R108": "stage", "FFBD.R110": "record", "FFBD.R111": "record", "FFBD.R112": "record", "FFBD.R114": "record",
    "FFBD.R115": "record", "FFBD.R116": "record", "FFBD.R117": "record", "FFBD.R118": "record", "FFBD.R119": "stage",
    "FFBD.R120": "stage", "FFBD.R121": "stage", "FFBD.R122": "stage", "FFBD.R124": "record", "FFBD.R125": "record",
    "FFBD.R126": "record", "FFBD.R128": "record", "FFBD.R129": "stage", "FFBD.R132": "stage", "FFBD.R134": "record",
})


@dataclass(frozen=True)
class G1Context:
    jsonschema: Any
    doc: dict
    phase: dict
    schema: dict
    m: FC.Model
    changed: frozenset[str]
    flow_ids: set[str]
    uc_ids: set[str] | None
    plane: dict
    engine: dict
    funcs: list[dict]
    arrows: list[dict]
    gates: list[dict]


@dataclass(frozen=True)
class G1Inputs:
    args: Any
    doc: dict
    model: FC.Model
    jsonschema: Any
    report: SC.Report
    entries: list[dict]
    plane: dict


def drop_words(schema, words):
    if isinstance(schema, dict):
        return {k: drop_words(v, words) for k, v in schema.items() if k not in words}
    if isinstance(schema, list):
        return [drop_words(v, words) for v in schema]
    return schema


def restrict(schema, keep):
    """The part of a pinned object schema that a keep spec names."""
    if keep is True:
        return schema
    if isinstance(keep, tuple):
        words = set(keep[1:])
        return {k: v for k, v in schema.items() if k in words} if keep[0] == "only" else drop_words(schema, words)
    if schema.get("type") == "array":
        sizes = () if keep.get("#len") else ("minItems", "maxItems")
        rest = {k: v for k, v in keep.items() if k != "#len"}
        return {**{k: v for k, v in schema.items() if k != "items" and k not in sizes}, "items": restrict(schema["items"], rest)}
    props = schema["properties"]
    return {"type": "object", "properties": {k: restrict(props[k], v) for k, v in keep.items()},
            "required": [k for k in schema.get("required", []) if k in keep]}


def frag_errors(js_schema, keep, instance):
    jsonschema, schema = js_schema
    s = restrict(schema, keep)
    return sorted(jsonschema.validators.validator_for(s)(s).iter_errors(instance),
                  key=lambda e: ([str(p) for p in e.absolute_path], e.message))


def error_text(jsonschema, e):
    if e.validator in ("anyOf", "oneOf") and e.context:
        e = jsonschema.exceptions.best_match(e.context)
    return e.message[:160]


def pointer(path, doc="ffbd"):
    return ("" if doc == "ffbd" else f"phase-{doc}:") + "/" + "/".join(str(p) for p in path)


def arrow_owner(a, index, changed=()):
    """The ID that stands for one arrow."""
    if not isinstance(a, dict):
        return f"/arrows/{index}"
    own = [a["id"]] if isinstance(a.get("id"), str) else []
    ends = [a[end] for end in ("from", "to") if isinstance(a.get(end), str) and FC.FUNCTION_ID.match(a[end])]
    named = [x for x in own + ends if x in changed]
    return named[0] if named else (ends + own + [f"/arrows/{index}"])[0]


def element_id(c, doc_elem, path):
    doc, elem = doc_elem
    i = 0
    for key in elem:
        if i + 1 < len(path) and path[i] == key and isinstance(path[i + 1], int):
            i += 2
        else:
            return pointer(path, doc)
    node = c.doc if doc == "ffbd" else c.phase[doc]
    for p in path[:i]:
        node = node[p]
    if doc == "ffbd" and isinstance(node, dict):
        if elem == ("arrows",):
            return arrow_owner(node, path[1], c.changed)
        if isinstance(node.get("id"), str):
            return node["id"]
    return pointer(path[:i], doc)


def frag(keep, elem=None, extras=None):
    """A rule from a keep spec. extras is optional (doc, more) tuple."""
    doc, more = extras if extras is not None else ("ffbd", None)

    def run(c):
        target = c.doc if doc == "ffbd" else c.phase[doc]
        out = []
        for e in frag_errors((c.jsonschema, c.schema[doc]), keep, target):
            path = list(e.absolute_path)
            out.append(element_id(c, (doc, elem), path) if elem else f"{pointer(path, doc) if path else '(root)'} {error_text(c.jsonschema, e)}")
        return out + (more(c) if more else [])

    return run


def listed(value):
    return [(i, x) for i, x in enumerate(value) if isinstance(x, dict)] if isinstance(value, list) else []


def fid(f, i):
    return f["id"] if isinstance(f.get("id"), str) else f"/functions/{i}"


def gate_id(g, i):
    return g["id"] if isinstance(g.get("id"), str) else f"/logic_gates/{i}"


def input_items(f):
    return [x for x in f["inputs"] if isinstance(x, dict)] if isinstance(f.get("inputs"), list) else []


def find_phase(docs, key):
    want = {f"module-3.{PHASE_SLUGS[key]}", f"module-3.{PHASE_SLUGS[key]}.v1"}
    return next((docs[n] for n in sorted(docs) if isinstance(docs[n], dict) and docs[n].get("_schema") in want), None)


def optional_upstream_doc(args, stage, pattern):
    if stage not in args.upstream:
        return None
    docs = SC.copy_docs(args.upstream[stage])
    unstamped = pattern[:-len("-*.json")] + ".json"
    if not any(fnmatch.fnmatch(n, pattern) or n == unstamped for n in docs):
        return None
    return SC.one_doc(docs, pattern)


def use_case_ids(functions_doc):
    ids = set()
    if isinstance(functions_doc, dict) and isinstance(functions_doc.get("functions"), list):
        for f in functions_doc["functions"]:
            if isinstance(f, dict) and isinstance(f.get("use_cases"), list):
                ids.update(str(u) for u in f["use_cases"])
    return ids or None


def g1_context(inputs):
    schema = {}
    for key, name in (("ffbd", "ffbd-v1.schema.json"),) + tuple((k, f"{s}.schema.json") for k, s in PHASE_SLUGS.items()):
        with open(REFS / name) as f:
            schema[key] = SC.zod_view(json.load(f))
        if key != "ffbd":
            inputs.report.source(f"skills/ffbd/references/{name}", FC.C1V_COMMIT, SC.sha256_bytes(REFS / name))
    with open(ENGINE_FILE) as f:
        engine = json.load(f)
    inputs.report.source(ENGINE_SOURCE, FC.C1V_COMMIT, SC.sha256_bytes(ENGINE_FILE))
    phase = {k: find_phase(inputs.args.docs, k) for k in PHASE_SLUGS}
    uc = use_case_ids(optional_upstream_doc(inputs.args, "decomposition", "decomposition-functions-v1-*.json"))
    m = inputs.model
    return G1Context(
        jsonschema=inputs.jsonschema, doc=inputs.doc, phase=phase, schema=schema, m=m,
        changed=frozenset(inputs.report.changed), flow_ids={e["id"] for e in inputs.entries},
        uc_ids=uc, plane=inputs.plane, engine=engine,
        funcs=m.ffbd["functions"], arrows=m.arrows, gates=m.ffbd["logic_gates"],
    )


def _wrap_g1_rule(entry):
    _, evaluator, phase, exists = entry

    def _check(c):
        if phase and c.phase[phase] is None:
            reason = f"the copy holds no module-3.{PHASE_SLUGS[phase]} document"
            if exists:
                return [reason]
            raise NotRun(reason)
        try:
            return SC.uniq(evaluator(c))
        except NotRun:
            raise
        except Exception as exc:
            raise NotRun(f"could not read the copy: {type(exc).__name__}: {exc}") from exc

    return _check


def run_g1(report, c, rules):
    specs = tuple(
        RE.RuleSpec(rule_id=entry[0], scope=G1_ROWS[entry[0]], guide_row=entry[0], check=_wrap_g1_rule(entry))
        for entry in rules
    )
    RE.run_rules(report, specs, c)
