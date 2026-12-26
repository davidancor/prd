#!/usr/bin/env python3
"""Form-function stage script. Python 3 standard library plus jsonschema.

  form_function.py apply --manifest M --cr CR-n --records R.json --out-dir PLANS
  form_function.py check --copy COPY --report REPORT.json [--upstream ffbd=C] [--upstream fmea=C] [--upstream requirements=C]
  form_function.py draw  --copy COPY --out form-function-<stamp>.openflow.json

The calling form is in ../../change/references/stage-contract.md. The rules are the form-function rows of the G-1 table
(`FF.R001` to `FF.R249`), the two allocation rules `FF.A1` and `FF.A2`, and the schema rules `FF.S1` and `FF.S1.root`.
Every rule tests the c1v field names and shapes as the c1v source states them. The sources are in ../references/sources.md.
There are no older commands.
"""
import collections
from dataclasses import dataclass
import math
import pathlib
import re
import sys
import types
from typing import Callable

_HERE = str(pathlib.Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from ff_core import (  # noqa: E402
    BLOCK_KINDS, C1V_COMMIT, CELL_RECORD, DSM_FORMULA, ENGINE_DIR,
    ENGINE_SOURCES, EXTRA, FN_SHAPE, FORM_ID, FORM_SHAPE, MAP_TAG, P1, P2, P3,
    P4, P5, P6, PRD_COMMIT, PREFIX, RE, RECORD_ID, ROW, ROWS, SC, SCHEMA_FILE,
    SCHEMA_SOURCE, STAGE, TAGS, Ctx, clip, lists, lst, obj, owner_id,
    read_schema, schema_errors, sp,
)
from ff_engine_rules import build_engine_rules  # noqa: E402
from ff_map_rules import build_map_rules  # noqa: E402
from ff_phase_rules import build_phase_rules  # noqa: E402

RULES = types.MappingProxyType({**build_map_rules(), **build_phase_rules(), **build_engine_rules()})

__all__ = (
    "BLOCK_KINDS", "DSM_FORMULA", "ENGINE_DIR", "EXTRA", "MAP_TAG",
    "P1", "P2", "P3", "P4", "P5", "P6", "ROW", "ROWS", "RULES",
    "SCHEMA_SOURCE", "SPEC", "STAGE", "TAGS",
    "apply", "contract_check", "contract_draw", "not_built",
)


def _pointer(err):
    return "/" + "/".join(str(p) for p in err.absolute_path)


def schema_rules(report, ctx, jsonschema):
    """FF.S1 and FF.S1.root: the map against the pinned schema, with unknown keys ignored."""
    raw = read_schema()
    report.source(SCHEMA_SOURCE, PRD_COMMIT, SC.sha256_bytes(SCHEMA_FILE))
    ids, root = [], []
    for err in schema_errors(jsonschema, SC.zod_view(raw), ctx.M):
        owner = owner_id(ctx.M, _pointer(err))
        if owner == "(root)" or owner.startswith("/"):
            root.append(clip(f"{_pointer(err)}: {err.message}", 200))
        else:
            ids.append(owner)
    report.per_record(f"{PREFIX}.S1", f"{PREFIX}.S1", SC.uniq(ids))
    report.rule(f"{PREFIX}.S1.root", f"{PREFIX}.S1.root", "stage", SC.uniq(root))
    for name in ENGINE_SOURCES:
        report.source("skills/form-function/references/engines/" + name, C1V_COMMIT, SC.sha256_bytes(ENGINE_DIR / name))


def _wrap_rule(rid, cls, fn):
    def check(ctx):
        try:
            items = fn(ctx)
        except (RE.NotRun, SC.BadInput):
            raise
        except Exception as exc:
            raise RE.NotRun(f"{rid} could not read the copy: {type(exc).__name__}: {clip(exc)}") from exc
        pairs = [(x, "") if isinstance(x, str) else (str(x[0]), str(x[1])) for x in items]
        if cls == "record":
            return SC.uniq(i for i, _ in pairs)
        return SC.uniq(f"{i}: {w}" if w else i for i, w in pairs)
    return RE.RuleSpec(rule_id=rid, scope=cls, guide_row=rid, check=check)


def contract_check(args, report):
    jsonschema = SC.load_jsonschema()
    ctx = Ctx(args)
    alloc_specs = [_wrap_rule(rid, EXTRA[rid], RULES[rid]) for rid in ("FF.A1", "FF.A2")]
    RE.run_rules(report, alloc_specs, ctx)
    schema_rules(report, ctx, jsonschema)
    row_specs = [_wrap_rule(rid, cls, RULES[rid]) for rid, cls in ROWS if rid in RULES]
    RE.run_rules(report, row_specs, ctx)


# ---------------------------------------------------------------- apply

ALLOCATION_BODY = obj(
    {"functions": lst(FN_SHAPE, 1)},
    {"primary_form": ("nullable", FORM_SHAPE), "candidate_forms": lst(FORM_SHAPE), "participating_forms": lst(FORM_SHAPE)},
)


def item_problems(jsonschema, item, rid_body):
    rid, body = rid_body
    return [
        f"{rid}: {'/'.join(str(p) for p in e.absolute_path) + ': ' if e.absolute_path else ''}{clip(e.message, 200)}"
        for e in schema_errors(jsonschema, item, body)
    ]


class Items:
    """The pinned map schema as apply reads it: item schema lookup and validation."""

    def __init__(self):
        self.jsonschema = SC.load_jsonschema()
        self.props = read_schema()["properties"]

    def of(self, phase, key):
        node = self.props[phase]["properties"][key] if phase else self.props[key]
        return SC.zod_view(node["items"])

    def problems(self, item, rid, body):
        return item_problems(self.jsonschema, item, (rid, body))


def shape_problems(rid, body, shape):
    return [f"{rid}: {p}" for p in sp(body, shape)]


def form_problems(rid, body, items):
    out = [f"{rid}: id: the body holds {body['id']}"] if body.get("id", rid) != rid else []
    return out + items.problems(items.of("phase_1_form_inventory", "forms"), rid, {**body, "id": rid})


def cell_problems(rid, body, items):
    out = [f"{rid}: the ID is not MAP.<function_id>.<form_id> of the body"] if rid != f"MAP.{body.get('function_id')}.{body.get('form_id')}" else []
    return out + items.problems(items.of("phase_3_concept_mapping_matrix", "cells"), rid, body)


def allocation_problems(rid, body, _items):
    problems = sp(body, ALLOCATION_BODY)
    if not body.get("primary_form") and not body.get("candidate_forms"):
        problems.append("no primary_form and no candidate_forms: an unresolved allocation names its candidates")
    return [f"{rid}: {p}" for p in problems]


def path_problems(rid, body, _items):
    out = shape_problems(rid, body, obj({"function": FN_SHAPE, "form": FORM_SHAPE}, {"relationship": "str", "rationale": "str"}))
    if rid != f"CPATH.{body.get('function')}.{body.get('form')}":
        out.append(f"{rid}: the ID is not CPATH.{body.get('function')}.{body.get('form')}, the ID the body gives")
    return out


def basis_problems(rid, body, items):
    out = []
    if rid != f"CELL.{body.get('function_id')}.{body.get('form_id')}":
        out.append(f"{rid}: the ID is not CELL.{body.get('function_id')}.{body.get('form_id')}, the ID the body gives")
    out += items.problems(items.of("phase_3_concept_mapping_matrix", "cells"), rid, body)
    return out + shape_problems(rid, body, obj({"basis": ("minlen", 1)}))


def part_problems(rid, body, _items):
    out = shape_problems(rid, body, obj({"form": FORM_SHAPE, "part": ("minlen", 1)}, {"class": "str", "source": "str", "quote": "str", "quote_in_register": "bool"}))
    if not rid.startswith(f"PART.{body.get('form')}."):
        out.append(f"{rid}: the ID does not start with PART.{body.get('form')}.")
    return out


def audit_problems(rid, body, items):
    out = [f"{rid}: decision_id: the body holds {body['decision_id']}"] if body.get("decision_id", rid) != rid else []
    return out + items.problems(items.of(None, "decision_audit"), rid, {**body, "decision_id": rid})


@dataclass(frozen=True)
class PhaseRecordSpec:
    phase: str
    key: str
    build: Callable[[str, dict], str]
    element: Callable[[str, dict], dict]


def phase_record(spec: PhaseRecordSpec):
    def problems(rid, body, items):
        want = spec.build(rid, body)
        out = [f"{rid}: the ID is not {want}, the ID the body gives"] if rid != want else []
        return out + items.problems(items.of(spec.phase, spec.key), rid, spec.element(rid, body))
    return problems


MAP_RECORDS = (
    (FORM_ID, form_problems),
    (CELL_RECORD, cell_problems),
    (re.compile(r"^ALC\."), allocation_problems),
    (re.compile(r"^CPATH\."), path_problems),
    (re.compile(r"^CELL\."), basis_problems),
    (re.compile(r"^PART\."), part_problems),
    (re.compile(r"^M5-D"), audit_problems),
    (re.compile(r"^INV\.F\.\d+(\.\d+)*$"),
     phase_record(PhaseRecordSpec("phase_2_function_inventory", "functions", lambda r, _b: r, lambda r, b: {**b, "id": r[len("INV."):]}))),
    (re.compile(r"^SCORE\.F\."),
     phase_record(PhaseRecordSpec("phase_4_concept_quality_scoring", "scored_cells", lambda _r, b: f"SCORE.{b.get('function_id')}.{b.get('form_id')}", lambda _r, b: b))),
    (re.compile(r"^OP\.F\."),
     phase_record(PhaseRecordSpec("phase_5_operand_process_catalog", "entries", lambda _r, b: f"OP.{b.get('function_id')}.{b.get('operand')}.{b.get('process')}", lambda _r, b: b))),
    (re.compile(r"^ALT\.F\."),
     phase_record(PhaseRecordSpec("phase_6_concept_alternatives", "decompositions", lambda _r, b: f"ALT.{b.get('function_id')}", lambda _r, b: b))),
)


def apply(records, _args):
    items = Items()
    out = SC.record_shape_problems(records, RECORD_ID)
    for r in records:
        if not (isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("body"), dict)):
            continue
        rid, body = r["id"], r["body"]
        if r.get("action", "add") == "retire" or r.get("kind") == "stage_effect":
            continue
        for pattern, problems in MAP_RECORDS:
            if pattern.match(rid):
                out += problems(rid, body, items)
                break
    return out


# ---------------------------------------------------------------- draw

_RELATION_FILLS = types.MappingProxyType({"primary": "#e0e0e0", "secondary": "#eeeeee", "fallback": "#f5f5f5"})


def _node_id(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _quoted(s):
    return '"' + str(s).replace('"', "'") + '"'


def _unique_id(used, base):
    n, cand = 1, base
    while cand in used:
        n += 1
        cand = f"{base}-{n}"
    used.add(cand)
    return cand


def _form_groups(M, A):
    forms = lists(M, P1 + "/forms")
    names = {f.get("id"): f.get("name", "") for f in lists(A, "/forms")}
    names.update({f.get("id"): f.get("name", "") for f in forms})
    by_form = collections.OrderedDict((f.get("id"), []) for f in forms)
    for cell in lists(M, P3 + "/cells"):
        by_form.setdefault(cell.get("form_id"), []).append(cell)
    return names, by_form


def draw_dsl(M, A):
    """One page: a frame for each form and a node for each concept cell."""
    names, by_form = _form_groups(M, A)
    used, out = set(), ["flowchart right", f"title: {M.get('system_name', 'Form-function')} forms against functions", "icons: off"]
    for form_id, mine in by_form.items():
        if not mine:
            continue
        out.append(f"group {_unique_id(used, _node_id('frame ' + str(form_id)))} = {_quoted(str(form_id) + ' ' + str(names.get(form_id, '')).strip())} {{")
        for cell in mine:
            cid = _unique_id(used, _node_id(f"cell {cell.get('function_id')} {form_id}"))
            lbl = _quoted(f"{cell.get('function_id')} {cell.get('relation', '')}")
            out.append(f"  {cid} = {lbl} [{_RELATION_FILLS.get(cell.get('relation'), '#eeeeee')}]")
        out.append("}")
    return "\n".join(out) + "\n"


def grid_layout(scene, gap=40):
    """Lay the form frames of the one page out in a grid, keeping children relative to each frame."""
    page = scene["pages"][0]
    root = next(n for n in page["nodes"] if n.get("parentId") is None)
    frames = [n for n in page["nodes"] if n.get("kind") == "frame" and n.get("parentId") == root["id"]]
    if not frames:
        return scene
    cols = math.ceil(math.sqrt(len(frames)))
    col_w = max(f["size"]["width"] for f in frames)
    x0, y0, row_y, row_h, widest = 28, 72, 72, 0, 0
    for i, frame in enumerate(frames):
        if i and i % cols == 0:
            row_y, row_h = row_y + row_h + gap, 0
        col = i % cols
        frame["transform"]["translation"].update(x=x0 + col * (col_w + gap), y=row_y)
        row_h = max(row_h, frame["size"]["height"])
        widest = max(widest, x0 + col * (col_w + gap) + frame["size"]["width"])
    root["size"] = {"width": widest + x0, "height": row_y + row_h + y0 // 2}
    return scene


def contract_draw(args):
    c = Ctx(args)
    scene = SC.scene_from_ofk([("Forms against functions", draw_dsl(c.M, c.A))], f"{c.M.get('system_name', 'Form-function')} form-function")
    return grid_layout(scene)


def not_built(_argv):
    print("form_function.py has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=not_built,
    schema_files=(str(SCHEMA_FILE), *(str(ENGINE_DIR / n) for n in ENGINE_SOURCES)),
)


if __name__ == "__main__":
    sys.exit(SC.run(SPEC, sys.argv[1:]))
