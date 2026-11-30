#!/usr/bin/env python3
"""Owning script of the use-cases stage. The use case frames on the OpenFlowKit canvas are the source.

  use_cases.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  use_cases.py check --copy <merged copy> --report <report.json> [--upstream context-diagram=<copy>]

The contract is in ../../change/references/stage-contract.md. The copy holds stage-files.json: the
stage's canvases and every use case record. No canvas is merged. The check opens each canvas a
record names. prd:use-case-brainstorm, prd:use-case-relationships and prd:use-case-swarm call this script too.

Rules UC.R01 to UC.R47 come from the G-1 recon of the c1v standard. The id of each row
is in RULES below. Rules UC.C1 and UC.C2 come from the stage contract. The comment above RULES lists the
rows that have no rule and says why.
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "change" / "scripts"))
sys.path.insert(0, str(HERE.parents[1] / "context-diagram" / "scripts"))
import stage_contract as SC  # noqa: E402
import scope_model as M  # noqa: E402

STAGE, PREFIX = "use-cases", "UC"
ID_PATTERN = r"^(uc\d+|EFF\.use-cases\..+|[A-Za-z][A-Za-z0-9.-]*)$"

REFS = HERE.parent / "references"
ENHANCED_FILE, BASE_FILE = REFS / "enhanced-use-case.schema.json", REFS / "use-case.schema.json"
SCHEMA_COMMIT = "cfa37cd7"

UC_ID = re.compile(r"^(UC[0-9]{2}|CC)$")
SEED_ID = re.compile(r"^uc-\d{2,3}$")
ACTOR_ID = re.compile(r"^[a-z][a-z0-9_-]*$")
SOURCES = ("context_diagram_derived", "stakeholder_request", "internal", "delving")
RELATIONS = ("include", "extend")
RUBRIC = ("business_importance", "user_frequency", "functional_uniqueness")


def jsonschema_module():
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput("the jsonschema module is missing")
    return jsonschema


def is_text(v):
    return isinstance(v, str) and bool(v.strip())


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def no_data_file(field):
    return [f"no data file: the canvas holds no {field}"]


def validator(schema):
    return jsonschema_module().Draft7Validator(SC.zod_view(schema))


def schemas():
    """The pinned c1v enhanced use case schema and base use case schema."""
    with open(ENHANCED_FILE) as f:
        enhanced = json.load(f)
    with open(BASE_FILE) as f:
        base = json.load(f)
    return enhanced, base


def property_rule(name, container_only=False):
    """One property of the enhanced use case schema: the item must hold it and it must be valid."""
    def rule(m):
        schema = {"type": "array"} if container_only else m.enhanced["properties"][name]
        v = validator(schema)
        return [i.id for i in m.items if name not in i.fields or any(v.iter_errors(i.fields[name]))]
    return rule


def r10(m):
    flows = [i for i in m.items if isinstance(i.fields.get("mainFlow"), list)]
    if not flows:
        return M.NotRun("UC.R09 blocks it: no use case holds a mainFlow list, so no step can be read")
    v = validator(m.enhanced["properties"]["mainFlow"]["items"])
    return [i.id for i in flows if any(any(v.iter_errors(s)) for s in i.fields["mainFlow"])]


def r16(m):
    need = m.base["required"]
    return [i.id for i in m.items if not all(is_text(i.fields.get(k)) for k in need)]


def r17(m):
    return [i.id for i in m.items if not (isinstance(i.fields.get("uc_id"), str) and UC_ID.match(i.fields["uc_id"]))]


def r18(m):
    n = len(m.items)
    return [] if n <= 99 else [f"{n} use cases, the UC99 cap allows 99"]


def r19(m):
    return [i.id for i in m.items if not SEED_ID.match(str(i.id))]


def r20(m):
    return no_data_file("priority table")


def r21(m):
    return [i.id for i in m.items if not (is_number(i.fields.get("priority_score")) and i.fields["priority_score"] >= 0)]


def r22(m):
    def ok(v):
        return isinstance(v, dict) and is_text(v.get("formula")) and is_text(v.get("kb_source")) \
            and isinstance(v.get("inputs", {}), dict)
    return [i.id for i in m.items if not ok(i.fields.get("priority_math"))]


def r28(m):
    return no_data_file("overlap_math")


def actor_rule(check):
    def rule(m):
        if not m.actors:
            return M.NotRun("no actor is drawn on any listed page")
        return [a["id"] for a in m.actors if not check(a["fields"])]
    return rule


r29 = actor_rule(lambda f: isinstance(f.get("id"), str) and bool(ACTOR_ID.match(f["id"]))
                 and isinstance(f.get("label"), str) and len(f["label"]) <= 64
                 and isinstance(f.get("role"), str) and len(f["role"]) <= 120
                 and f.get("source_kind") in ("stated", "inferred", "category"))
r32 = actor_rule(lambda f: is_text(f.get("name")) and is_text(f.get("role")) and is_text(f.get("description")))


def r30(m):
    def nullable(v):
        return v is None or (isinstance(v, str) and len(v) <= 160)
    return [i.id for i in m.items
            if not (isinstance(i.fields.get("actor"), str) and isinstance(i.fields.get("goal"), str)
                    and len(i.fields["goal"]) <= 120 and "precondition" in i.fields and "postcondition" in i.fields
                    and nullable(i.fields["precondition"]) and nullable(i.fields["postcondition"]))]


def r31(m):
    out = []
    for n, name, low, high in ((len(m.actors), "actors", 2, 12), (len(m.items), "use cases", 3, 24)):
        if not low <= n <= high:
            out.append(f"{n} {name}, the seed allows {low} to {high}")
    return out


def r34(m):
    if not m.actors:
        return M.NotRun("no actor is drawn on any listed page")
    out = []
    for field in ("goals", "painPoints"):
        if not any(isinstance(a["fields"].get(field), list) and a["fields"][field] for a in m.actors):
            out.append(f"no actor has {field}")
    return out


def r35(m):
    return [f"{k} is created {n} times, a merge keeps one use case per id" for k, n in m.created.items() if n > 1]


def r36(m):
    names = {}
    for a in m.actors:
        names.setdefault(a["label"], []).append(a["id"])
    return [f"actor name {n!r} is drawn {len(ids)} times: {', '.join(ids)}" for n, ids in names.items() if len(ids) > 1]


def r37(m):
    return [i.id for i in m.items if not (isinstance(i.id, str) and isinstance(i.fields.get("actor"), str))]


def r38(m):
    return [i.id for i in m.items if i.fields.get("source") not in SOURCES]


def r39(m):
    return [i.id for i in m.items
            if "secondary_actors" in i.fields
            and not (isinstance(i.fields["secondary_actors"], list) and all(isinstance(x, str) for x in i.fields["secondary_actors"]))]


def id_list_rule(field):
    def rule(m):
        known = {i.id for i in m.items}
        return [i.id for i in m.items
                if field in i.fields and not (isinstance(i.fields[field], list) and all(x in known for x in i.fields[field]))]
    return rule


r40, r41 = id_list_rule("includes"), id_list_rule("extends")


def r42(m):
    out = []
    for path, pid in m.pages:
        page = m.cv.page(path, pid)
        if page is None:
            continue
        for c in page.connectors:
            ends = [page.nodes.get(x) for x in page.ends(c)]
            if not all(n is not None and page.is_use_case_box(n) for n in ends):
                continue
            texts = [re.sub(r"[<>\s]", "", t.lower()) for t in page.texts(c)]
            if not texts or any(t not in RELATIONS for t in texts):
                out.append(f"{page.id}/{c.get('id')}")
    return out


def r43(m):
    out = []
    for path, pid in m.pages:
        page = m.cv.page(path, pid)
        frames = page.labelled(M.SYSTEM_LABEL) if page else []
        for nid, n in (page.nodes.items() if frames else []):
            inside = page.inside(nid, frames) and nid not in frames
            if n.get("kind") == "architecture" and inside:
                out.append(f"{page.id}/{nid}: an actor sits inside the system boundary")
            elif page.is_use_case_box(n) and not inside:
                out.append(f"{page.id}/{nid}: a use case sits outside the system boundary")
    return out


def externals(m):
    if m.context is None:
        return M.NotRun("no --upstream context-diagram=<copy> was given, so the externals are unknown")
    return {e.name.strip().lower(): e for e in m.context.elements if e.name.strip()}


def primary(i):
    a = i.fields.get("actor")
    return (a if isinstance(a, str) else i.actor_label or "").strip().lower()


def r44(m):
    ext = externals(m)
    if isinstance(ext, M.NotRun):
        return ext
    named = set()
    for i in m.items:
        named.add(primary(i))
        if isinstance(i.fields.get("secondary_actors"), list):
            named |= {str(x).strip().lower() for x in i.fields["secondary_actors"]}
    return [f"{e.evidence} ({e.name}) is the actor of no use case" for k, e in ext.items() if k not in named]


def r45(m):
    ext = externals(m)
    if isinstance(ext, M.NotRun):
        return ext
    return [i.id for i in m.items if primary(i) not in ext]


def r46(m):
    def ok(f):
        scores = [f.get(k) for k in RUBRIC]
        return all(isinstance(s, int) and not isinstance(s, bool) and 1 <= s <= 5 for s in scores) \
            and all(is_text(f.get(k + "_rationale")) for k in RUBRIC) and f.get("priority_score") == sum(scores)
    return [i.id for i in m.items if not ok(i.fields)]


def r47(m):
    return [i.id for i in m.items if not (i.fields.get("selected_for_first_pass") is True or is_text(i.fields.get("reason_deferred")))]


# Every row of the G-1 recon that has a rule. A row is (number, class, function).
# Rows with no rule: R23, R24 and R25 (decomposition_depth is optional and carried_constants has a default),
# R26 and R27 (uc_overlap_matrix has a default of []), R33 (the five actor fields are optional), R15 (additionalProperties
# false in the enhanced use case schema contradicts the schema rule of the stage contract: unknown keys are ignored in every stage).
RULES = [
    (1, "record", property_rule("id")),
    (2, "record", property_rule("name")),
    (3, "record", property_rule("description")),
    (4, "record", property_rule("actor")),
    (5, "record", property_rule("trigger")),
    (6, "record", property_rule("outcome")),
    (7, "record", property_rule("preconditions")),
    (8, "record", property_rule("postconditions")),
    (9, "record", property_rule("mainFlow", container_only=True)),
    (10, "record", r10),
    (11, "record", property_rule("alternativeFlows")),
    (12, "record", property_rule("acceptanceCriteria")),
    (13, "record", property_rule("priority")),
    (14, "record", property_rule("status")),
    (16, "record", r16),
    (17, "record", r17),
    (18, "stage", r18),
    (19, "record", r19),
    (20, "stage", r20),
    (21, "record", r21),
    (22, "record", r22),
    (28, "stage", r28),
    (29, "record", r29),
    (30, "record", r30),
    (31, "stage", r31),
    (32, "record", r32),
    (34, "stage", r34),
    (35, "stage", r35),
    (36, "stage", r36),
    (37, "record", r37),
    (38, "record", r38),
    (39, "record", r39),
    (40, "record", r40),
    (41, "record", r41),
    (42, "stage", r42),
    (43, "stage", r43),
    (44, "stage", r44),
    (45, "record", r45),
    (46, "record", r46),
    (47, "stage", r47),
]


class Model:
    """The use cases and actors of M.use_case_model, with the schemas and the upstream context diagram."""


def build_model(args, files):
    cv = M.Canvases()
    base = M.use_case_model(files, cv)
    m = Model()
    m.items, m.actors, m.created, m.cv = base.items, base.actors, base.created, cv
    m.pages = M.listed_pages(files)
    m.enhanced, m.base = schemas()
    m.context = None
    path = args.upstream.get("context-diagram")
    if path:
        up = SC.one_doc(SC.copy_docs(path), "stage-files.json")
        m.context = M.context_model(up, cv)
    return m


def more_rules(args, report, files):
    try:
        m = build_model(args, files)
        for name in (ENHANCED_FILE, BASE_FILE):
            report.source("skills/use-case-qa/references/" + name.name, SCHEMA_COMMIT, SC.sha256_bytes(name))
        M.run_table(report, PREFIX, RULES, m)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise SC.BadInput(f"the copy has a shape the checks cannot read: {type(e).__name__} {e}")


def main(argv=None):
    return SC.canvas_stage(STAGE, PREFIX, sys.argv[1:] if argv is None else argv, ID_PATTERN, script=__file__,
                           more_rules=more_rules)


if __name__ == "__main__":
    sys.exit(main())
