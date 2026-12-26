#!/usr/bin/env python3
"""Owning script of the context-diagram stage (prd.context-model.v1).

  context_diagram.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  context_diagram.py check --copy <merged copy> --report <report.json> [--drawing <scene.openflow.json>]
  context_diagram.py draw  --copy <merged copy> --out context-diagram-<YYYYMMDDTHHMMSSZ>.openflow.json [--viewer <v>]

The stage contract is in ../../change/references/stage-contract.md.
Rules CTX.R01 to CTX.R34 come from the G-1 recon of the c1v standard; active rules are in
RULES and rows without a rule are documented in NO_RULE.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys
import types
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "change" / "scripts"))
import prd_scope_model as SM  # noqa: E402
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402

STAGE, PREFIX = "context-diagram", "CTX"
ARTIFACT = "context-model-*.json"
KEBAB_STR = r"[a-z0-9]+(?:-[a-z0-9]+)*"
KEBAB = re.compile(rf"^{KEBAB_STR}$")
ID_PATTERN = (
    rf"^(SYS\.(name|source)|CTX\.{KEBAB_STR}|IFX\.{KEBAB_STR}\.\d+|EFF\.context-diagram\..+)$"
)
CATCH_ALLS = (
    "interacts with system",
    "interacts with the system",
    "interacts with",
    "boundary interface",
)
GENERIC_ACTORS = ("users", "customers", "passengers", "people")
DRAWING_REASON = "check needs --drawing <the drawing of this JSON>"
CHECK_FLAGS = (("--drawing", {"default": None}),)

NO_RULE = types.MappingProxyType({
    "CTX.R01": "no rule: mermaidSyntax belongs to c1v's host wrapper, not prd.context-model.v1",
    "CTX.R02": "no rule: validation belongs to c1v's host wrapper, not prd.context-model.v1",
    "CTX.R03": "no rule: generatedAt belongs to c1v's host wrapper, not prd.context-model.v1",
    "CTX.R04": "no rule: optional in the source schema",
    "CTX.R05": "no rule: optional in the source schema",
    "CTX.R06": "no rule: optional in the source schema",
    "CTX.R14": "no rule: optional in the source schema",
    "CTX.R27": "no rule: systemBoundaries.internal and systemBoundaries.external belong to c1v's host wrapper, not prd.context-model.v1",
    "CTX.R28": "no rule: optional in the source schema",
    "CTX.R29": "no rule: systemBoundaries.inScope belongs to c1v's host wrapper, not prd.context-model.v1",
    "CTX.R30": "no rule: needs human judgment to tell an adjective from a thing",
    "CTX.R31": "no rule: stakeholder_list belongs to c1v's host wrapper, not prd.context-model.v1",
    "CTX.R32": "no rule: optional in the source schema",
    "CTX.R33": "no rule: optional in the source schema",
    "CTX.R34": "no rule: optional in the source schema",
})

VISUAL_RULES = types.MappingProxyType({
    "CTX.R15": "stage",
    "CTX.R16": "record",
    "CTX.R21": "record",
    "CTX.R22": "stage",
    "CTX.R26": "record",
})


class _CheckCtx(NamedTuple):
    model: SM.ContextModel
    visual: dict[str, list[str]] | None


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _ext_id(ext: dict, idx: int) -> str:
    eid = ext.get("id")
    return eid if _is_text(eid) else f"/externals/{idx}"


def _it_id(interaction: dict, idx: int) -> str:
    for key in ("id", "external_id"):
        val = interaction.get(key)
        if _is_text(val):
            return val
    return f"/interactions/{idx}"


def _load_model(docs: dict, copy_path: str | None = None) -> SM.ContextModel:
    if copy_path and Path(copy_path).is_file():
        doc = next(iter(docs.values()))
    else:
        doc = SC.one_doc(docs, ARTIFACT)
    if not isinstance(doc, dict):
        raise SC.BadInput("context model must be a JSON object")
    try:
        return SM.ContextModel.from_dict(doc)
    except (KeyError, TypeError, ValueError) as exc:
        raise SC.BadInput(f"unreadable context model: {exc}") from exc


def r07(model: SM.ContextModel) -> list[str]:
    return [f"/externals/{i}" for i, e in enumerate(model.externals) if not _is_text(e.get("id"))]


def r08(model: SM.ContextModel) -> list[str]:
    return [
        _ext_id(e, i)
        for i, e in enumerate(model.externals)
        if not (isinstance(e.get("id"), str) and KEBAB.match(e["id"]) and len(e["id"]) <= 40)
    ]


def r09(model: SM.ContextModel) -> list[str]:
    return [_ext_id(e, i) for i, e in enumerate(model.externals) if not _is_text(e.get("name"))]


def r10(model: SM.ContextModel) -> list[str]:
    return [
        _ext_id(e, i)
        for i, e in enumerate(model.externals)
        if e.get("kind") not in SM.EXTERNAL_KINDS
    ]


def r11(model: SM.ContextModel) -> list[str]:
    return [
        _ext_id(e, i)
        for i, e in enumerate(model.externals)
        if not (_is_text(e.get("id")) and len(model.interactions_for(e["id"])) >= 1)
    ]


def r12(model: SM.ContextModel) -> list[str]:
    if not model.interactions:
        raise RE.NotRun("CTX.R11 blocks it: no interactions exist to check for labels")
    return [
        _it_id(it, i)
        for i, it in enumerate(model.interactions)
        if not _is_text(it.get("label"))
    ]


def r13(model: SM.ContextModel) -> list[str]:
    if not model.interactions:
        raise RE.NotRun("CTX.R11 blocks it: no interactions exist to check for directions")
    return [
        _it_id(it, i)
        for i, it in enumerate(model.interactions)
        if it.get("dir") not in SM.INTERACTION_DIRS
    ]


def r17(model: SM.ContextModel) -> list[str]:
    return [
        _ext_id(e, i)
        for i, e in enumerate(model.externals)
        if not (_is_text(e.get("id")) and 1 <= len(model.interactions_for(e["id"])) <= 3)
    ]


def r18(model: SM.ContextModel) -> list[str]:
    bad = []
    for i, it in enumerate(model.interactions):
        lbl = it.get("label")
        if isinstance(lbl, str) and (lbl != lbl.lower() or len(lbl) > 60):
            bad.append(_it_id(it, i))
    return bad


def r19(model: SM.ContextModel) -> list[str]:
    n = len(model.externals)
    return [] if 6 <= n <= 20 else [f"{n} external elements, the source allows 6 to 20"]


def r20(model: SM.ContextModel) -> list[str]:
    bad = []
    for i, it in enumerate(model.interactions):
        lbl = it.get("label")
        if isinstance(lbl, str) and lbl.strip().lower() in CATCH_ALLS:
            bad.append(_it_id(it, i))
    return bad


def r23(model: SM.ContextModel) -> list[str]:
    names: dict[str, list[str]] = {}
    for i, e in enumerate(model.externals):
        name = e.get("name")
        if isinstance(name, str) and name.strip():
            names.setdefault(name.strip().lower(), []).append(_ext_id(e, i))
    errs = [f"duplicate name {n}: {', '.join(ids)}" for n, ids in names.items() if len(ids) > 1]
    errs.extend(f"duplicate interaction id {iid}" for iid in model.duplicate_interaction_ids)
    return errs


def r24(model: SM.ContextModel) -> list[str]:
    kinds = {e.get("kind") for e in model.externals if e.get("kind") in SM.EXTERNAL_KINDS}
    return [] if len(kinds) >= 3 else [f"{len(kinds)} kinds, the source recommends 3 or more"]


def r25(model: SM.ContextModel) -> list[str]:
    if not any(e.get("kind") in SM.EXTERNAL_KINDS for e in model.externals):
        raise RE.NotRun("CTX.R10 blocks it: no external carries a valid kind")
    return [
        _ext_id(e, i)
        for i, e in enumerate(model.externals)
        if e.get("kind") == "person"
        and isinstance(e.get("name"), str)
        and e["name"].strip().lower() in GENERIC_ACTORS
    ]


JSON_RULE_FNS = types.MappingProxyType({
    "CTX.R07": r07,
    "CTX.R08": r08,
    "CTX.R09": r09,
    "CTX.R10": r10,
    "CTX.R11": r11,
    "CTX.R12": r12,
    "CTX.R13": r13,
    "CTX.R17": r17,
    "CTX.R18": r18,
    "CTX.R19": r19,
    "CTX.R20": r20,
    "CTX.R23": r23,
    "CTX.R24": r24,
    "CTX.R25": r25,
})

RULES = types.MappingProxyType({
    "CTX.R07": "record",
    "CTX.R08": "record",
    "CTX.R09": "record",
    "CTX.R10": "record",
    "CTX.R11": "record",
    "CTX.R12": "record",
    "CTX.R13": "record",
    "CTX.R15": "stage",
    "CTX.R16": "record",
    "CTX.R17": "record",
    "CTX.R18": "record",
    "CTX.R19": "stage",
    "CTX.R20": "record",
    "CTX.R21": "record",
    "CTX.R22": "stage",
    "CTX.R23": "stage",
    "CTX.R24": "stage",
    "CTX.R25": "record",
    "CTX.R26": "record",
})


def _make_rule_check(rid: str):
    if rid in JSON_RULE_FNS:
        fn = JSON_RULE_FNS[rid]
        return lambda ctx: SC.uniq(fn(ctx.model))

    def _check_visual(ctx: _CheckCtx) -> list[str]:
        if ctx.visual is None:
            raise RE.NotRun(DRAWING_REASON)
        return SC.uniq(ctx.visual.get(rid, []))

    return _check_visual


RULE_SPECS = tuple(
    RE.RuleSpec(rule_id=rid, scope=scope, guide_row=rid, check=_make_rule_check(rid))
    for rid, scope in RULES.items()
)


def _visual_findings(drawing_path: str | None, model: SM.ContextModel, copy_path: str) -> dict[str, list[str]] | None:
    if not drawing_path:
        return None
    try:
        scene = SM.load_scene(drawing_path)
        findings = SM.inspect_context_scene(scene, model)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SC.BadInput(f"drawing {drawing_path} cannot be checked: {exc}") from exc
    src_sha = scene.get("source_sha256")
    if src_sha is not None and str(src_sha).strip():
        want_sha = SC.copy_sha256(copy_path)
        if str(src_sha).strip() != want_sha:
            findings["CTX.R15"].append(
                f"drawing source_sha256 {str(src_sha).strip()} does not match copy_sha256 {want_sha}"
            )
    return findings


def contract_apply(records: list[dict], args: object) -> list[str]:
    return SC.record_shape_problems(records, ID_PATTERN)


def contract_check(args: object, report: SC.Report) -> None:
    model = _load_model(args.docs, args.copy)
    ctx = _CheckCtx(model=model, visual=_visual_findings(args.drawing, model, args.copy))
    RE.run_rules(report, RULE_SPECS, ctx)


def contract_draw(args: object) -> dict:
    model = _load_model(args.docs, args.copy)
    try:
        diagrams = model.to_ofk_diagrams()
    except (KeyError, TypeError, ValueError) as exc:
        raise SC.BadInput(f"context model cannot be drawn: {exc}") from exc
    sys_name = str(model.system.get("name") or "").strip()
    title = f"Context diagram, {sys_name}" if sys_name else "Context diagram"
    return SC.scene_from_ofk(diagrams, title)


def _other_commands(argv: list[str]) -> int:
    print(f"{STAGE} has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=contract_apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=_other_commands,
    check_flags=CHECK_FLAGS,
)


def main(argv: list[str] | None = None) -> int:
    return SC.run(SPEC, argv)


if __name__ == "__main__":
    sys.exit(main())
