#!/usr/bin/env python3
"""Owning script of the use-cases stage (prd.use-case-model.v1).

  use_cases.py apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
  use_cases.py check --copy <merged copy> --report <report.json> [--upstream context-diagram=<copy>] [--drawing <scene.openflow.json>]
  use_cases.py draw  --copy <merged copy> --out use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json [--upstream context-diagram=<copy>] [--viewer <v>]

The stage contract is in ../../change/references/stage-contract.md.
Rules UC.R01 to UC.R47 come from the G-1 recon of the c1v standard; active rules are in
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

STAGE, PREFIX = "use-cases", "UC"
ARTIFACT = "use-case-model-*.json"
CTX_ARTIFACT = "context-model-*.json"
ID_PATTERN = (
    r"^(ACT\.[a-z][a-z0-9_-]*|uc-\d+|I\d+|E\d+|FACT\.[a-z][a-z0-9_-]*|EFF\.use-cases\..+)$"
)
UC_ID_RE = re.compile(r"^(UC\d{2,3}|CC)$")
SEED_ID_RE = re.compile(r"^uc-\d{2,3}$")
ACTOR_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
FACT_ID_RE = re.compile(r"^FACT\.[a-z][a-z0-9_-]*$")
INC_ID_RE = re.compile(r"^I\d+$")
EXT_ID_RE = re.compile(r"^E\d+$")
DRAWING_REASON = "check needs --drawing <the drawing of this JSON>"
UPSTREAM_REASON = "no --upstream context-diagram=<copy> was given, so the externals are unknown"
CHECK_FLAGS = (("--drawing", {"default": None}),)

NO_RULE = types.MappingProxyType({
    "UC.R03": "no rule: description belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R05": "no rule: trigger belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R06": "no rule: outcome belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R09": "no rule: mainFlow belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R10": "no rule: mainFlow step fields belong to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R11": "no rule: alternativeFlows belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R12": "no rule: acceptanceCriteria belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R13": "no rule: priority enum belongs to c1v's enhanced use-case schema, not prd.use-case-model.v1",
    "UC.R15": "no rule: additionalProperties false contradicts the stage contract rule that unknown keys are ignored",
    "UC.R16": "no rule: base use-case description, trigger, and outcome belong to c1v's enhanced schema, not prd.use-case-model.v1",
    "UC.R20": "no rule: priority table belongs to c1v's host wrapper, not prd.use-case-model.v1",
    "UC.R21": "no rule: priority_score belongs to c1v's prioritization rubric, not prd.use-case-model.v1",
    "UC.R22": "no rule: priority_math belongs to c1v's prioritization rubric, not prd.use-case-model.v1",
    "UC.R23": "no rule: decomposition_depth is optional in the source schema",
    "UC.R24": "no rule: carried_constants has a default in the source schema",
    "UC.R25": "no rule: carried_constants is optional in the source schema",
    "UC.R26": "no rule: uc_overlap_matrix defaults to empty in the source schema",
    "UC.R27": "no rule: uc_overlap_matrix defaults to empty in the source schema",
    "UC.R28": "no rule: overlap_math belongs to c1v's host wrapper, not prd.use-case-model.v1",
    "UC.R32": "no rule: actor role and description belong to c1v's extraction schema, not prd.use-case-model.v1",
    "UC.R33": "no rule: optional actor detail fields in the source schema",
    "UC.R34": "no rule: actor goals and painPoints belong to c1v's extraction schema, not prd.use-case-model.v1",
    "UC.R46": "no rule: prioritization rubric scores belong to c1v's prioritization phase, not prd.use-case-model.v1",
    "UC.R47": "no rule: first-pass selection belongs to c1v's prioritization phase, not prd.use-case-model.v1",
})

VISUAL_RULES = types.MappingProxyType({"UC.R42": "stage", "UC.R43": "stage"})


class _CheckCtx(NamedTuple):
    model: SM.UseCases
    context: SM.ContextModel | None
    visual: dict[str, list[str]] | None = None


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _item_id(item: dict, idx: int, section: str) -> str:
    val = item.get("id")
    return val if _is_text(val) else f"/{section}/{idx}"


def _read_single(docs: dict, pattern: str, path: str | None = None) -> dict:
    doc = next(iter(docs.values())) if path and Path(path).is_file() else SC.one_doc(docs, pattern)
    if not isinstance(doc, dict):
        raise SC.BadInput(f"{pattern} must be a JSON object")
    return doc


def _load_model(docs: dict, copy_path: str | None = None) -> SM.UseCases:
    doc = _read_single(docs, ARTIFACT, copy_path)
    try:
        return SM.UseCases.from_dict(doc)
    except (KeyError, TypeError, ValueError) as exc:
        raise SC.BadInput(f"unreadable use-case model: {exc}") from exc


def _load_context(path: str) -> SM.ContextModel:
    doc = _read_single(SC.copy_docs(path), CTX_ARTIFACT, path)
    try:
        return SM.ContextModel.from_dict(doc)
    except (KeyError, TypeError, ValueError) as exc:
        raise SC.BadInput(f"unreadable upstream context model: {exc}") from exc


def _fact_text(fact: object) -> str:
    if isinstance(fact, str):
        return fact.strip().lower()
    if isinstance(fact, dict):
        for key in ("text", "fact", "statement", "description", "name"):
            if _is_text(fact.get(key)):
                return fact[key].strip().lower()
    return ""


def _known_conditions(model: SM.UseCases) -> set[str]:
    posts = {
        p.strip().lower()
        for u in model.use_cases
        for p in (u.get("post") if isinstance(u.get("post"), list) else [])
        if _is_text(p)
    }
    facts = {_fact_text(f) for f in model.external_facts}
    return (posts | facts) - {""}


def _valid_str_list(value: object, limit: int) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) and len(x) <= limit for x in value)


def _valid_actor(actor: dict) -> bool:
    return (
        isinstance(actor.get("id"), str)
        and bool(ACTOR_ID_RE.match(actor["id"]))
        and _is_text(actor.get("name"))
        and len(actor["name"]) <= 64
        and actor.get("kind") in SM.ACTOR_KINDS
        and actor.get("status") in SM.ITEM_STATUSES
        and _is_text(actor.get("source"))
    )


def _valid_uc_shape(uc: dict) -> bool:
    return (
        isinstance(uc.get("actor"), str)
        and _is_text(uc.get("goal"))
        and len(uc["goal"]) <= 120
        and _valid_str_list(uc.get("pre"), 160)
        and _valid_str_list(uc.get("post"), 160)
    )


def _valid_include(inc: dict, model: SM.UseCases) -> bool:
    bases = inc.get("included_by")
    return (
        isinstance(inc.get("id"), str)
        and bool(INC_ID_RE.match(inc["id"]))
        and _is_text(inc.get("name"))
        and isinstance(bases, list)
        and bool(bases)
        and all(b == "*" or model.has_base_uc(b) for b in bases)
    )


def _valid_extend(ext: dict, model: SM.UseCases) -> bool:
    bases = ext.get("extends")
    return (
        isinstance(ext.get("id"), str)
        and bool(EXT_ID_RE.match(ext["id"]))
        and _is_text(ext.get("condition"))
        and ext.get("kind") in SM.EXTEND_KINDS
        and isinstance(bases, list)
        and bool(bases)
        and all(model.has_base_uc(b) for b in bases)
    )


def _actor_ref_keys(actor: dict) -> set[str]:
    return {actor[k].strip().lower() for k in ("id", "name") if _is_text(actor.get(k))}


def _external_keys(externals: list[dict]) -> set[str]:
    return {
        ext[k].strip().lower()
        for ext in externals
        for k in ("id", "name")
        if _is_text(ext.get(k))
    }


def _matched_external_ids(actor: dict, externals: list[dict]) -> set[str]:
    ext_ids = {ext["id"].strip() for ext in externals if _is_text(ext.get("id"))}
    if _is_text(actor.get("external_id")):
        target = actor["external_id"].strip()
        return {target} if target in ext_ids else set()
    keys = _actor_ref_keys(actor)
    return {
        ext["id"].strip()
        for ext in externals
        if _is_text(ext.get("id")) and _external_keys([ext]) & keys
    }


def _participating_tokens(model: SM.UseCases) -> set[str]:
    tokens: set[str] = set()
    for uc in model.use_cases:
        if _is_text(uc.get("actor")):
            tokens.add(uc["actor"].strip().lower())
        for key in ("secondary_actors", "receivers"):
            vals = uc.get(key)
            if isinstance(vals, list):
                tokens.update(v.strip().lower() for v in vals if _is_text(v))
    return tokens


def r01(ctx: _CheckCtx) -> list[str]:
    return [f"/use_cases/{i}" for i, u in enumerate(ctx.model.use_cases) if not _is_text(u.get("id"))]


def r02(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if not (_is_text(u.get("goal")) or _is_text(u.get("name")))
    ]


def r04(ctx: _CheckCtx) -> list[str]:
    actors = ctx.model.actor_ids()
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if not (_is_text(u.get("actor")) and u["actor"] in actors)
    ]


def _bad_fact_ids(raw_facts: object) -> list[str]:
    if not isinstance(raw_facts, list):
        return []
    return [
        _item_id(fact, i, "external_facts")
        for i, fact in enumerate(raw_facts)
        if isinstance(fact, dict) and not (isinstance(fact.get("id"), str) and FACT_ID_RE.match(fact["id"]))
    ]


def r07(ctx: _CheckCtx) -> list[str]:
    known = _known_conditions(ctx.model)
    bad = _bad_fact_ids(ctx.model.raw.get("external_facts"))
    for i, u in enumerate(ctx.model.use_cases):
        pre = u.get("pre")
        if not isinstance(pre, list) or any(not _is_text(p) or p.strip().lower() not in known for p in pre):
            bad.append(_item_id(u, i, "use_cases"))
    return bad


def r08(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if not (isinstance(u.get("post"), list) and all(_is_text(p) for p in u["post"]))
    ]


def r14(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if u.get("status") not in SM.ITEM_STATUSES
    ]


def r17(ctx: _CheckCtx) -> list[str]:
    bad = []
    for i, u in enumerate(ctx.model.use_cases):
        ref = SM.parse_uc_ref(u.get("id"))
        uc_id = u.get("uc_id")
        uc_id_ok = uc_id is None or (isinstance(uc_id, str) and bool(UC_ID_RE.match(uc_id)))
        if ref is None or ref.kind != "uc" or not uc_id_ok:
            bad.append(_item_id(u, i, "use_cases"))
    return bad


def r18(ctx: _CheckCtx) -> list[str]:
    n = len(ctx.model.use_cases)
    return [] if n <= 99 else [f"{n} use cases, the UC99 cap allows 99"]


def r19(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if not (isinstance(u.get("id"), str) and SEED_ID_RE.match(u["id"]))
    ]


def r29(ctx: _CheckCtx) -> list[str]:
    if not ctx.model.actors:
        raise RE.NotRun("no actors exist in the use-case model")
    return [_item_id(a, i, "actors") for i, a in enumerate(ctx.model.actors) if not _valid_actor(a)]


def r30(ctx: _CheckCtx) -> list[str]:
    return [_item_id(u, i, "use_cases") for i, u in enumerate(ctx.model.use_cases) if not _valid_uc_shape(u)]


def r31(ctx: _CheckCtx) -> list[str]:
    bounds = ((len(ctx.model.actors), "actors", 2, 12), (len(ctx.model.use_cases), "use cases", 3, 24))
    return [f"{n} {name}, the model allows {low} to {high}" for n, name, low, high in bounds if not low <= n <= high]


def r35(ctx: _CheckCtx) -> list[str]:
    counts: dict[str, int] = {}
    for u in ctx.model.use_cases:
        ref = SM.parse_uc_ref(u.get("id"))
        key = ref.canonical_id() if ref is not None else str(u.get("id"))
        counts[key] = counts.get(key, 0) + 1
    return [f"{k} appears {n} times" for k, n in counts.items() if n > 1]


def r36(ctx: _CheckCtx) -> list[str]:
    names: dict[str, list[str]] = {}
    for i, a in enumerate(ctx.model.actors):
        if _is_text(a.get("name")):
            names.setdefault(a["name"].strip().lower(), []).append(_item_id(a, i, "actors"))
    return [f"actor name {n!r} appears {len(ids)} times: {', '.join(ids)}" for n, ids in names.items() if len(ids) > 1]


def r37(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if not (
            isinstance(u.get("id"), str)
            and isinstance(u.get("actor"), str)
            and (u.get("status") == "proposed" or _is_text(u.get("source")))
        )
    ]


def r38(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(u, i, "use_cases")
        for i, u in enumerate(ctx.model.use_cases)
        if u.get("derivation") is not None and u.get("derivation") not in SM.DERIVATION_KINDS
    ]


def r39(ctx: _CheckCtx) -> list[str]:
    bad = []
    for i, u in enumerate(ctx.model.use_cases):
        for key in ("secondary_actors", "receivers"):
            val = u.get(key)
            if val is not None and not (isinstance(val, list) and all(isinstance(x, str) for x in val)):
                bad.append(_item_id(u, i, "use_cases"))
                break
    return bad


def r40(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(inc, i, "includes")
        for i, inc in enumerate(ctx.model.includes)
        if not _valid_include(inc, ctx.model)
    ]


def r41(ctx: _CheckCtx) -> list[str]:
    return [
        _item_id(ext, i, "extends")
        for i, ext in enumerate(ctx.model.extends)
        if not _valid_extend(ext, ctx.model)
    ]


def r44(ctx: _CheckCtx) -> list[str]:
    if ctx.context is None:
        raise RE.NotRun(UPSTREAM_REASON)
    active = _participating_tokens(ctx.model)
    mapped: set[str] = set()
    for a in ctx.model.actors:
        if _actor_ref_keys(a) & active:
            mapped |= _matched_external_ids(a, ctx.context.externals)
    return [
        f"{ext.get('id', '?')} ({ext.get('name', '')}) is mapped by no participating actor"
        for ext in ctx.context.externals
        if not (_is_text(ext.get("id")) and ext["id"].strip() in mapped)
    ]


def r45(ctx: _CheckCtx) -> list[str]:
    if ctx.context is None:
        raise RE.NotRun(UPSTREAM_REASON)
    by_id = {a["id"]: a for a in ctx.model.actors if _is_text(a.get("id"))}
    bad = []
    for i, u in enumerate(ctx.model.use_cases):
        actor = by_id.get(u.get("actor"))
        if actor is None or not _matched_external_ids(actor, ctx.context.externals):
            bad.append(_item_id(u, i, "use_cases"))
    return bad


JSON_RULE_FNS = types.MappingProxyType({
    "UC.R01": r01,
    "UC.R02": r02,
    "UC.R04": r04,
    "UC.R07": r07,
    "UC.R08": r08,
    "UC.R14": r14,
    "UC.R17": r17,
    "UC.R18": r18,
    "UC.R19": r19,
    "UC.R29": r29,
    "UC.R30": r30,
    "UC.R31": r31,
    "UC.R35": r35,
    "UC.R36": r36,
    "UC.R37": r37,
    "UC.R38": r38,
    "UC.R39": r39,
    "UC.R40": r40,
    "UC.R41": r41,
    "UC.R44": r44,
    "UC.R45": r45,
})

RULES = types.MappingProxyType({
    "UC.R01": "record",
    "UC.R02": "record",
    "UC.R04": "record",
    "UC.R07": "record",
    "UC.R08": "record",
    "UC.R14": "record",
    "UC.R17": "record",
    "UC.R18": "stage",
    "UC.R19": "record",
    "UC.R29": "record",
    "UC.R30": "record",
    "UC.R31": "stage",
    "UC.R35": "stage",
    "UC.R36": "stage",
    "UC.R37": "record",
    "UC.R38": "record",
    "UC.R39": "record",
    "UC.R40": "record",
    "UC.R41": "record",
    "UC.R42": "stage",
    "UC.R43": "stage",
    "UC.R44": "stage",
    "UC.R45": "record",
})


def _make_rule_check(rid: str):
    if rid in JSON_RULE_FNS:
        fn = JSON_RULE_FNS[rid]
        return lambda ctx: SC.uniq(fn(ctx))

    def _check_visual(ctx: _CheckCtx) -> list[str]:
        if ctx.visual is None:
            raise RE.NotRun(DRAWING_REASON)
        return SC.uniq(ctx.visual.get(rid, []))

    return _check_visual


RULE_SPECS = tuple(
    RE.RuleSpec(rule_id=rid, scope=scope, guide_row=rid, check=_make_rule_check(rid))
    for rid, scope in RULES.items()
)


def _visual_findings(drawing_path: str | None, copy_path: str) -> dict[str, list[str]] | None:
    if not drawing_path:
        return None
    try:
        scene = SM.load_scene(drawing_path)
        findings = SM.inspect_use_case_scene(scene)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SC.BadInput(f"drawing {drawing_path} cannot be checked: {exc}") from exc
    src_sha = scene.get("source_sha256")
    if src_sha is not None and str(src_sha).strip():
        want_sha = SC.copy_sha256(copy_path)
        if str(src_sha).strip() != want_sha:
            findings["UC.R42"].append(
                f"drawing source_sha256 {str(src_sha).strip()} does not match copy_sha256 {want_sha}"
            )
    return findings


def _upstream_system_name(args: object, model: SM.UseCases) -> str:
    up_path = args.upstream.get("context-diagram")
    if up_path:
        return str(_load_context(up_path).system.get("name") or "").strip()
    raw_sys = model.raw.get("system")
    return str(raw_sys.get("name") or "").strip() if isinstance(raw_sys, dict) else ""


def contract_apply(records: list[dict], args: object) -> list[str]:
    problems = SC.record_shape_problems(records, ID_PATTERN)
    for rec in records:
        if isinstance(rec, dict) and str(rec.get("id", "")).startswith("FACT."):
            body = rec.get("body")
            if isinstance(body, dict) and "id" in body:
                bid = body.get("id")
                if not (isinstance(bid, str) and FACT_ID_RE.match(bid)):
                    problems.append(f"{rec['id']}: body.id {bid!r} does not match {FACT_ID_RE.pattern}")
    return problems


def contract_check(args: object, report: SC.Report) -> None:
    model = _load_model(args.docs, args.copy)
    up_path = args.upstream.get("context-diagram")
    ctx = _CheckCtx(
        model=model,
        context=_load_context(up_path) if up_path else None,
        visual=_visual_findings(args.drawing, args.copy),
    )
    RE.run_rules(report, RULE_SPECS, ctx)


def contract_draw(args: object) -> dict:
    model = _load_model(args.docs, args.copy)
    sys_name = _upstream_system_name(args, model)
    try:
        diagrams = model.to_ofk_diagrams(system_name=sys_name)
    except (KeyError, TypeError, ValueError) as exc:
        raise SC.BadInput(f"use-case model cannot be drawn: {exc}") from exc
    title = f"Use cases, {sys_name}" if sys_name else "Use cases"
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
