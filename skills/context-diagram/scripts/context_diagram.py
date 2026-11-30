#!/usr/bin/env python3
"""Owning script of the context-diagram stage. The context diagram on the OpenFlowKit canvas is the source.

  context_diagram.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  context_diagram.py check --copy <merged copy> --report <report.json>

The contract is in ../../change/references/stage-contract.md. The copy holds stage-files.json: the
stage's canvas and every context record. No canvas is merged. The check opens each canvas a record names.

Rules CTX.R01 to CTX.R34 come from the G-1 recon of the c1v standard. The id of each row
is in RULES below. Rules CTX.C1 and CTX.C2 come from the stage contract. The comment above RULES lists the
rows that have no rule and says why.
"""
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "change" / "scripts"))
sys.path.insert(0, str(HERE))
import stage_contract as SC  # noqa: E402
import scope_model as M  # noqa: E402

STAGE, PREFIX = "context-diagram", "CTX"
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9.:>-]*$"  # an interface record is named for its edge: cr1:edge:core->mautic:1


CATEGORIES = ("actor", "system", "environment", "infrastructure", "regulation", "service")
DIRECTIONS = ("inbound", "outbound", "bidirectional")
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# The catch-all labels of the c1v agent and the placeholder labels of its dry-run builder
CATCH_ALLS = ("interacts with system", "interacts with the system", "interacts with", "boundary interface")
GENERIC_ACTORS = ("users", "customers", "passengers", "people")


def no_data_file(field):
    return [f"no data file: the canvas holds no {field}"]


def is_text(v):
    return isinstance(v, str) and bool(v.strip())


def r01(m):
    return no_data_file("mermaidSyntax")


def r02(m):
    return no_data_file("validation")


def r03(m):
    return no_data_file("generatedAt")


def r07(m):
    return [e.evidence for e in m.elements if not is_text(e.id)]


def r08(m):
    return [e.evidence for e in m.elements if not (isinstance(e.id, str) and KEBAB.match(e.id) and len(e.id) <= 40)]


def r09(m):
    return [e.evidence for e in m.elements if not is_text(e.fields.get("name"))]


def r10(m):
    return [e.evidence for e in m.elements if e.fields.get("category") not in CATEGORIES]


def r11(m):
    return [e.evidence for e in m.elements
            if not (isinstance(e.fields.get("interactions"), list) and len(e.fields["interactions"]) >= 1)]


def _interaction_rule(field, valid):
    def rule(m):
        lists = [e for e in m.elements if isinstance(e.fields.get("interactions"), list) and e.fields["interactions"]]
        if not lists:
            return M.NotRun("CTX.R11 blocks it: no element holds an interactions array, so no interaction has a "
                            f"{field} to read")
        return [e.evidence for e in lists
                if not all(isinstance(i, dict) and valid(i.get(field)) for i in e.fields["interactions"])]
    return rule


r12 = _interaction_rule("label", is_text)
r13 = _interaction_rule("direction", lambda v: v in DIRECTIONS)


def r15(m):
    if not m.systems:
        return M.NotRun("no system frame is drawn on any listed page, so the boundary cannot be counted")
    out = []
    for s in m.systems:
        if len(s["boxes"]) > 1:
            out.append(f"{s['frame']}: {len(s['boxes'])} boxes inside the system boundary, the source allows 1")
    for page in {id(s["page"]): s["page"] for s in m.systems}.values():
        frames = [s["frame"] for s in m.systems if s["page"] is page]
        if len(frames) > 1:
            out.append(f"{page.id}: {len(frames)} system frames on one page, the source allows 1")
    return out


def r16(m):
    out = []
    for e in m.elements:
        if e.page is None or e.node not in e.page.nodes:
            continue
        frame = M.where(e.record)[3] if e.record else None
        groups = e.page.groups(frame) or e.page.groups()
        if e.page.inside(e.node, groups):
            out.append(e.evidence)
    return out


def r17(m):
    count = {}
    for i in m.interactions:
        count[i.element.id] = count.get(i.element.id, 0) + 1
    return [e.evidence for e in m.elements if not 1 <= count.get(e.id, 0) <= 3]


def r18(m):
    return [i.key for i in m.interactions if any(t != t.lower() or len(t) > 60 for t in i.texts)]


def r19(m):
    n = len(m.elements)
    return [] if 6 <= n <= 20 else [f"{n} external elements, the source allows 6 to 20"]


def r20(m):
    return [i.key for i in m.interactions if any(t.strip().lower() in CATCH_ALLS for t in i.texts)]


def r21(m):
    return [e.evidence for e in m.elements if not (e.name.strip() and e.name == e.name.upper())]


def r22(m):
    if not m.systems:
        return ["no system frame is drawn on any listed page"]
    out = []
    for s in m.systems:
        label = s["label"].strip() or (s["page"].label(s["boxes"][0]) if len(s["boxes"]) == 1 else "")
        if label.strip().lower() != M.SYSTEM_LABEL:
            out.append(f"{s['frame']}: label {label!r}, the source label is THE SYSTEM")
    return out


def r23(m):
    names = {}
    for e in m.elements:
        if e.name.strip():
            names.setdefault(e.name.strip().lower(), []).append(e.evidence)
    return [f"duplicate name {n}: {', '.join(ids)}" for n, ids in names.items() if len(ids) > 1]


def r24(m):
    n = len({e.fields.get("category") for e in m.elements if e.fields.get("category") in CATEGORIES})
    return [] if n >= 3 else [f"{n} categories, the source recommends 3 or more"]


def r25(m):
    if not any(e.fields.get("category") in CATEGORIES for e in m.elements):
        return M.NotRun("CTX.R10 blocks it: no element carries a category, so no actor can be picked out")
    return [e.evidence for e in m.elements
            if e.fields.get("category") == "actor" and e.name.strip().lower() in GENERIC_ACTORS]


def r26(m):
    out = []
    for e in m.elements:
        n = e.page.nodes.get(e.node) if e.page else None
        if n is None:
            continue
        a = n.get("appearance") or {}
        square = (n.get("content") or {}).get("shape") == "rectangle"
        black_white = M.colour(a.get("fill"), M.BLACK + M.WHITE) and M.colour(a.get("stroke"), M.BLACK + M.WHITE) \
            and M.colour(a.get("textColor"), M.BLACK + M.WHITE)
        if not (square and black_white):
            out.append(e.evidence)
    return out


def r27(m):
    return no_data_file("systemBoundaries.internal and systemBoundaries.external")


def r29(m):
    return no_data_file("systemBoundaries.inScope")


def r31(m):
    return no_data_file("stakeholder_list")


# Every row of the G-1 recon that has a rule. A row is (number, class, function).
# Rows with no rule: R04, R05, R06 (optional), R14 (optional), R28 (optional),
# R30 (needs a human to tell an adjective from a thing), R32, R33 and R34 (optional in the source schemas).
RULES = [
    (1, "stage", r01),
    (2, "stage", r02),
    (3, "stage", r03),
    (7, "record", r07),
    (8, "record", r08),
    (9, "record", r09),
    (10, "record", r10),
    (11, "record", r11),
    (12, "record", r12),
    (13, "record", r13),
    (15, "stage", r15),
    (16, "record", r16),
    (17, "record", r17),
    (18, "record", r18),
    (19, "stage", r19),
    (20, "record", r20),
    (21, "record", r21),
    (22, "stage", r22),
    (23, "stage", r23),
    (24, "stage", r24),
    (25, "record", r25),
    (26, "record", r26),
    (27, "stage", r27),
    (29, "stage", r29),
    (31, "stage", r31),
]


def more_rules(args, report, files):
    cv = M.Canvases()
    try:
        model = M.context_model(files, cv)
        M.run_table(report, PREFIX, RULES, model)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise SC.BadInput(f"the copy has a shape the checks cannot read: {type(e).__name__} {e}")


def main(argv=None):
    return SC.canvas_stage(STAGE, PREFIX, sys.argv[1:] if argv is None else argv, ID_PATTERN, script=__file__,
                           more_rules=more_rules)


if __name__ == "__main__":
    sys.exit(main())
