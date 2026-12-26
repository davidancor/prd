"""Canonical scope domain model for context-diagram (stage 1) and use-cases (stage 2).

Stdlib-only, Python 3.10+. Owns UcRef parsing, ContextModel and UseCases reading and
legacy normalization, combined model validation, and re-exports view helpers from prd_scope_views.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from types import MappingProxyType
from typing import Iterable, Optional, Union

import prd_scope_views as _views

CONTEXT_SCHEMA = "prd.context-model.v1"
USE_CASE_SCHEMA = "prd.use-case-model.v1"
CONTEXT_FILE = "context-model.json"
USE_CASE_FILE = "use-case-model.json"

EXTERNAL_KINDS = ("person", "system", "organization", "regulator", "data")
INTERACTION_DIRS = ("in", "out", "inout")
ACTOR_KINDS = ("human", "agent", "external-system")
ITEM_STATUSES = ("built", "proposed", "no-code")
EXTEND_KINDS = ("operating", "user")
DERIVATION_KINDS = (
    "context_diagram_derived",
    "stakeholder_request",
    "internal",
    "delving",
)

# Re-exports from prd_scope_views for existing callers.
MAX_NODES = _views.MAX_NODES
INCLUDE_TITLE = _views.INCLUDE_TITLE
EXTERNAL_WIDTH = _views.EXTERNAL_WIDTH
EXTERNAL_HEIGHT = _views.EXTERNAL_HEIGHT
ROW_PITCH = _views.ROW_PITCH
COLUMN_GAP = _views.COLUMN_GAP
FRAME_PAD_X = _views.FRAME_PAD_X
FRAME_PAD_TOP = _views.FRAME_PAD_TOP
TITLE_BAND = _views.TITLE_BAND
SYSTEM_LABEL = _views.SYSTEM_LABEL
NOT_BOX_KINDS = _views.NOT_BOX_KINDS
NOTE_FILL = _views.NOTE_FILL
BW_COLORS = _views.BW_COLORS
RELATIONS = _views.RELATIONS
load_scene = _views.load_scene
inspect_context_scene = _views.inspect_context_scene
inspect_use_case_scene = _views.inspect_use_case_scene

_LEGACY_EXT_KINDS = MappingProxyType({
    "actor": "person",
    "service": "system",
    "external_system": "system",
    "infrastructure": "system",
    "environment": "organization",
    "regulation": "regulator",
})
_LEGACY_DIRS = MappingProxyType({"inbound": "in", "outbound": "out", "bidirectional": "inout"})
_LEGACY_STATUSES = MappingProxyType({"validated": "built", "implemented": "built", "draft": "proposed"})
_LEGACY_ACTOR_ROLES = MappingProxyType({
    "person": "human",
    "user": "human",
    "human": "human",
    "agent": "agent",
    "system": "external-system",
    "external_system": "external-system",
    "external-system": "external-system",
    "service": "external-system",
})

_UC_RE = re.compile(r"^(?:uc-?)?([0-9]+)$", re.IGNORECASE)
_INC_RE = re.compile(r"^i([0-9]+)$", re.IGNORECASE)
_EXT_RE = re.compile(r"^e([0-9]+)$", re.IGNORECASE)


@dataclass(frozen=True, order=True)
class UcRef:
    """Canonical reference to a base use case, include, extend, or cross-cutting item."""

    kind: str
    num: int

    def canonical_id(self) -> str:
        if self.kind == "uc":
            return f"uc-{self.num:02d}" if self.num < 100 else f"uc-{self.num}"
        if self.kind == "inc":
            return f"I{self.num}"
        if self.kind == "ext":
            return f"E{self.num}"
        if self.kind == "cc":
            return "CC"
        raise ValueError(f"unknown UcRef kind: {self.kind!r}")

    def short_uc_id(self) -> str:
        if self.kind == "uc" and self.num < 100:
            return f"UC{self.num:02d}"
        return self.canonical_id()

    def cite_aliases(self) -> tuple[str, ...]:
        if self.kind == "uc":
            num = self.num
            pad = f"{num:02d}" if num < 100 else str(num)
            items = (f"uc-{pad}", f"UC{pad}", f"UC{num}", f"UC-{num}", f"uc{pad}", str(num), pad)
            return tuple(dict.fromkeys(items))
        return (self.canonical_id(),)


def _parse_uc_token(token: str) -> Optional[UcRef]:
    if not token:
        return None
    if token.lower() == "cc":
        return UcRef("cc", 0)
    for kind, pattern in (("uc", _UC_RE), ("inc", _INC_RE), ("ext", _EXT_RE)):
        match = pattern.fullmatch(token)
        if match:
            num = int(match.group(1))
            return UcRef(kind, num) if num >= 1 else None
    return None


def parse_uc_ref(raw: object) -> Optional[UcRef]:
    """Parse a strict use-case, include, extend, or CC token into UcRef, or None."""
    if isinstance(raw, UcRef):
        return raw
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return UcRef("uc", raw) if raw >= 1 else None
    if isinstance(raw, str):
        return _parse_uc_token(raw.strip())
    return None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object in {path}")
    return data


def _normalize_status(value: object) -> object:
    if isinstance(value, str):
        return _LEGACY_STATUSES.get(value.strip().lower(), value)
    return value


def _normalize_dir(item: dict) -> object:
    raw_dir = item.get("dir") if "dir" in item and item.get("dir") is not None else item.get("direction")
    if isinstance(raw_dir, str):
        return _LEGACY_DIRS.get(raw_dir, raw_dir)
    return raw_dir


def _normalize_external(ext: dict) -> dict:
    item = dict(ext)
    name = str(ext.get("name", ""))
    if "id" not in ext:
        item["id"] = _slug(name)
    item["name"] = name
    raw_kind = ext.get("kind") if "kind" in ext and ext.get("kind") is not None else ext.get("category")
    item["kind"] = _LEGACY_EXT_KINDS.get(raw_kind, raw_kind) if isinstance(raw_kind, str) else raw_kind
    return item


_IFX_RE = re.compile(r"^IFX\.(.+)\.(\d+)$")


def _resolve_model_file(path: Path, candidates: tuple[tuple[str, str], ...]) -> Path:
    if not path.is_dir():
        return path
    for exact, pattern in candidates:
        direct = path / exact
        if direct.is_file():
            return direct
        stamped = sorted(p for p in path.glob(pattern) if p.is_file())
        if stamped:
            return stamped[-1]
    return path / candidates[0][0]


def _seed_interaction_ids(raw_top: list, externals: list[dict]) -> tuple[set[str], dict[str, int]]:
    used: set[str] = set()
    counts: dict[str, int] = {}
    items = [x for x in raw_top if isinstance(x, dict)]
    for ext in externals:
        items.extend(x for x in (ext.get("interactions") or []) if isinstance(x, dict))
    for item in items:
        iid = item.get("id")
        if isinstance(iid, str) and iid.strip():
            clean = iid.strip()
            used.add(clean)
            match = _IFX_RE.fullmatch(clean)
            if match:
                ext_id, num = match.group(1), int(match.group(2))
                counts[ext_id] = max(counts.get(ext_id, 0), num)
    return used, counts


def _make_interaction_row(raw_item: dict, ext_id: str, state: tuple[set[str], dict[str, int]]) -> dict:
    used_ids, counts = state
    row = dict(raw_item)
    row["external_id"] = ext_id
    row["dir"] = _normalize_dir(raw_item)
    if not (isinstance(row.get("id"), str) and row["id"].strip()) and ext_id.strip():
        n = counts.get(ext_id, 0) + 1
        while f"IFX.{ext_id}.{n}" in used_ids:
            n += 1
        counts[ext_id] = n
        candidate = f"IFX.{ext_id}.{n}"
        used_ids.add(candidate)
        row["id"] = candidate
    return row


def _find_duplicate_ids(interactions: list[dict]) -> list[str]:
    seen: set[str] = set()
    dups: list[str] = []
    for row in interactions:
        iid = row.get("id")
        if isinstance(iid, str) and iid.strip():
            clean = iid.strip()
            if clean in seen and clean not in dups:
                dups.append(clean)
            seen.add(clean)
    return dups


def _flatten_interactions(raw_top: list, externals: list[dict]) -> list[dict]:
    out: list[dict] = []
    state = _seed_interaction_ids(raw_top, externals)
    seen_top: set[tuple[str, str, object]] = set()
    for it in (x for x in raw_top if isinstance(x, dict)):
        ext_id = str(it.get("external_id", ""))
        row = _make_interaction_row(it, ext_id, state)
        out.append(row)
        seen_top.add((ext_id, str(row.get("label", "")), row.get("dir")))
    for ext in externals:
        ext_id = ext["id"] if isinstance(ext.get("id"), str) else ""
        for it in (x for x in (ext.get("interactions") or []) if isinstance(x, dict)):
            if (ext_id, str(it.get("label", "")), _normalize_dir(it)) not in seen_top:
                out.append(_make_interaction_row(it, ext_id, state))
    return out


class ContextModel:
    """Normalized Stage 1 context-model.json (prd.context-model.v1) reader and view builder."""

    def __init__(self, raw: dict, sections: dict) -> None:
        self.raw = raw
        self.system: dict = sections.get("system", {})
        self.externals: list[dict] = sections.get("externals", [])
        self.interactions: list[dict] = sections.get("interactions", [])
        self.duplicate_interaction_ids: list[str] = sections.get("duplicate_interaction_ids", [])

    @classmethod
    def from_dict(cls, raw: dict) -> "ContextModel":
        doc = raw if isinstance(raw, dict) else {}
        sys_raw = doc.get("system")
        system = dict(sys_raw) if isinstance(sys_raw, dict) else {}
        externals = [_normalize_external(e) for e in (doc.get("externals") or []) if isinstance(e, dict)]
        top_ints = doc.get("interactions") if isinstance(doc.get("interactions"), list) else []
        interactions = _flatten_interactions(top_ints, externals)
        dups = _find_duplicate_ids(interactions)
        return cls(
            doc,
            {
                "system": system,
                "externals": externals,
                "interactions": interactions,
                "duplicate_interaction_ids": dups,
            },
        )

    @classmethod
    def read(cls, path_or_dir: Union[str, Path]) -> "ContextModel":
        target = _resolve_model_file(
            Path(path_or_dir),
            ((CONTEXT_FILE, "context-model-*.json"), (USE_CASE_FILE, "use-case-model-*.json")),
        )
        return cls.from_dict(_read_json(target))

    def external_ids(self) -> set[str]:
        return {e["id"] for e in self.externals if isinstance(e.get("id"), str) and e["id"].strip()}

    def interactions_for(self, external_id: str) -> list[dict]:
        return [it for it in self.interactions if it.get("external_id") == external_id]

    def stage_cite_ids(self) -> set[str]:
        ids: set[str] = set()
        if self.system.get("name"):
            ids.add("SYS.name")
        if self.system.get("source"):
            ids.add("SYS.source")
        for ext in self.externals:
            eid = ext.get("id")
            if isinstance(eid, str) and eid.strip():
                ids.update((f"CTX.{eid}", eid))
        for it in self.interactions:
            iid = it.get("id")
            if isinstance(iid, str) and iid:
                ids.add(iid)
        return ids

    def to_ofk_frames(self) -> list[list[str]]:
        return _views.context_to_ofk_frames(self)

    def to_ofk_diagrams(self) -> list[tuple[str, str]]:
        return _views.context_to_ofk_diagrams(self)


def _normalize_actor(actor: dict) -> dict:
    item = dict(actor)
    item["name"] = str(actor.get("name") or actor.get("label") or "")
    if not item.get("kind") and isinstance(actor.get("role"), str):
        role = actor["role"].strip()
        item["kind"] = _LEGACY_ACTOR_ROLES.get(role.lower(), role)
    if "status" in item:
        item["status"] = _normalize_status(item["status"])
    return item


def _normalize_cond_list(uc: dict, plural: str, singular: str) -> list[str]:
    if isinstance(uc.get(plural), list):
        return list(uc[plural])
    if isinstance(uc.get(singular), str) and uc[singular].strip():
        return [uc[singular]]
    return []


def _normalize_use_case(uc: dict) -> dict:
    item = dict(uc)
    item["goal"] = str(uc.get("goal") or uc.get("name") or "")
    item["pre"] = (
        list(uc["pre"])
        if isinstance(uc.get("pre"), list)
        else (uc["pre"] if "pre" in uc else _normalize_cond_list(uc, "preconditions", "precondition"))
    )
    item["post"] = (
        list(uc["post"])
        if isinstance(uc.get("post"), list)
        else (uc["post"] if "post" in uc else _normalize_cond_list(uc, "postconditions", "postcondition"))
    )
    if "status" in item:
        item["status"] = _normalize_status(item["status"])
    return item


def _normalize_fact(fact: object) -> Optional[dict]:
    if isinstance(fact, dict):
        return {"id": str(fact.get("id", "")), "text": str(fact.get("text", "")), **fact}
    if isinstance(fact, str):
        return {"id": "", "text": fact}
    return None


def _normalize_rel(rel: dict) -> dict:
    item = dict(rel)
    if "status" in item:
        item["status"] = _normalize_status(item["status"])
    return item


class UseCases:
    """Normalized Stage 2 use-case-model.json (prd.use-case-model.v1) reader and view builder."""

    def __init__(self, raw: dict, sections: dict) -> None:
        self.raw = raw
        self.actors: list[dict] = sections.get("actors", [])
        self.use_cases: list[dict] = sections.get("use_cases", [])
        self.includes: list[dict] = sections.get("includes", [])
        self.extends: list[dict] = sections.get("extends", [])
        self.external_facts: list[dict] = sections.get("external_facts", [])

    @classmethod
    def from_dict(cls, raw: dict) -> "UseCases":
        doc = raw if isinstance(raw, dict) else {}
        sections = {
            "actors": [_normalize_actor(a) for a in (doc.get("actors") or []) if isinstance(a, dict)],
            "use_cases": [_normalize_use_case(u) for u in (doc.get("use_cases") or []) if isinstance(u, dict)],
            "includes": [_normalize_rel(i) for i in (doc.get("includes") or []) if isinstance(i, dict)],
            "extends": [_normalize_rel(e) for e in (doc.get("extends") or []) if isinstance(e, dict)],
            "external_facts": [f for x in (doc.get("external_facts") or []) if (f := _normalize_fact(x)) is not None],
        }
        return cls(doc, sections)

    @classmethod
    def read(cls, path_or_dir: Union[str, Path]) -> "UseCases":
        target = _resolve_model_file(Path(path_or_dir), ((USE_CASE_FILE, "use-case-model-*.json"),))
        return cls.from_dict(_read_json(target))

    def base_refs(self) -> set[UcRef]:
        refs: set[UcRef] = set()
        for uc in self.use_cases:
            ref = parse_uc_ref(uc.get("id"))
            if ref is not None and ref.kind == "uc":
                refs.add(ref)
        return refs

    def all_refs(self) -> set[UcRef]:
        refs = self.base_refs()
        for item in self.includes + self.extends:
            ref = parse_uc_ref(item.get("id"))
            if ref is not None:
                refs.add(ref)
        return refs

    def actor_ids(self) -> set[str]:
        return {a["id"] for a in self.actors if isinstance(a.get("id"), str) and a["id"]}

    def has_base_uc(self, value: object) -> bool:
        ref = parse_uc_ref(value)
        return ref is not None and ref.kind == "uc" and ref in self.base_refs()

    def unknown_base_refs(self, values: Iterable[object]) -> list[str]:
        return [str(v) for v in values if not self.has_base_uc(v)]

    def unknown_behavior_refs(self, values: Iterable[object], allow_cc: object = None) -> list[str]:
        include_cc = True if allow_cc is None else bool(allow_cc)
        known = self.all_refs()
        out: list[str] = []
        for value in values:
            ref = parse_uc_ref(value)
            ok = ref is not None and (ref in known or (include_cc and ref == UcRef("cc", 0)))
            if not ok:
                out.append(str(value))
        return out

    def stage_cite_ids(self) -> set[str]:
        ids: set[str] = set()
        for actor in self.actors:
            aid = actor.get("id")
            if isinstance(aid, str) and aid:
                ids.update((aid, aid if aid.startswith("ACT.") else f"ACT.{aid}"))
        for uc in self.use_cases:
            self._collect_uc_cites(uc, ids)
        for rel in self.includes + self.extends:
            self._collect_rel_cites(rel, ids)
        for fact in self.external_facts:
            fid = fact.get("id")
            if isinstance(fid, str) and fid.startswith("FACT."):
                ids.add(fid)
        return ids

    @staticmethod
    def _collect_rel_cites(rel: dict, ids: set[str]) -> None:
        rid = rel.get("id")
        if isinstance(rid, str) and rid:
            ids.add(rid)
        ref = parse_uc_ref(rid)
        if ref is not None:
            ids.add(ref.canonical_id())

    @staticmethod
    def _collect_uc_cites(uc: dict, ids: set[str]) -> None:
        raw_id = uc.get("id")
        if isinstance(raw_id, str) and raw_id:
            ids.add(raw_id)
        ref = parse_uc_ref(raw_id)
        if ref is not None:
            ids.update(ref.cite_aliases())
        uc_id = uc.get("uc_id")
        if isinstance(uc_id, str) and uc_id:
            ids.add(uc_id)

    def to_ofk_frames(self, view: str = "actors", system_name: str = "") -> list[list[str]]:
        return _views.use_cases_to_ofk_frames(self, view, system_name)

    def to_ofk_diagrams(self, system_name: str = "") -> list[tuple[str, str]]:
        return _views.use_cases_to_ofk_diagrams(self, system_name)


def _participating_actor_ids(uc: UseCases) -> set[str]:
    used: set[str] = set()
    for item in uc.use_cases:
        actor = item.get("actor")
        if isinstance(actor, str) and actor.strip():
            used.add(actor.strip().lower())
        for key in ("secondary_actors", "receivers"):
            vals = item.get(key)
            if isinstance(vals, list):
                used.update(v.strip().lower() for v in vals if isinstance(v, str) and v.strip())
    return used


def _check_use_case_part(uc: UseCases) -> list[str]:
    errs: list[str] = []
    actors = uc.actor_ids()
    ucs = {u["id"] for u in uc.use_cases if u.get("id")}
    for actor in uc.actors:
        if not actor.get("source"):
            errs.append(f"actor {actor['id']}: no source")
    for item in uc.use_cases:
        if item.get("actor") not in actors:
            errs.append(f"{item['id']}: actor {item.get('actor')} is not in actors")
        if not item.get("source"):
            errs.append(f"{item['id']}: no source")
    used = _participating_actor_ids(uc)
    for actor_id in sorted(a for a in actors if a.strip().lower() not in used):
        errs.append(f"actor {actor_id}: has no use case")
    errs.extend(_check_preconditions_and_rels(uc, ucs))
    return errs


def _check_preconditions(uc: UseCases) -> list[str]:
    posts = {
        p.strip().lower()
        for item in uc.use_cases
        if isinstance(item.get("post"), list)
        for p in item["post"]
        if isinstance(p, str)
    }
    facts = {f["text"].strip().lower() for f in uc.external_facts if f.get("text")}
    allowed = posts | facts
    return [
        f"{item['id']}: precondition '{p}' is no use case's postcondition and no external fact"
        for item in uc.use_cases
        if isinstance(item.get("pre"), list)
        for p in item["pre"]
        if isinstance(p, str) and p.strip().lower() not in allowed
    ]


def _check_preconditions_and_rels(uc: UseCases, ucs: set[str]) -> list[str]:
    errs = _check_preconditions(uc)
    for inc in uc.includes:
        for base in inc.get("included_by") or []:
            if base != "*" and base not in ucs and not uc.has_base_uc(base):
                errs.append(f"include {inc['id']}: base {base} is not a use case")
    for rel in uc.includes + uc.extends:
        if not rel.get("source") and rel.get("status") != "proposed":
            errs.append(f"{rel['id']}: no source and not marked proposed")
    for ext in uc.extends:
        if not ext.get("condition"):
            errs.append(f"extend {ext['id']}: no condition")
        for base in ext.get("extends") or []:
            if base not in ucs and not uc.has_base_uc(base):
                errs.append(f"extend {ext['id']}: base {base} is not a use case")
    return errs


def _has_context_part(raw: dict) -> bool:
    schema = raw.get("schema") or raw.get("_schema")
    return schema == CONTEXT_SCHEMA or "externals" in raw or "interactions" in raw


def _check_context_part(ctx: ContextModel) -> list[str]:
    errs: list[str] = []
    names = [x["name"] for x in ctx.externals]
    if not 6 <= len(names) <= 20:
        errs.append(f"context: {len(names)} externals, the gate is 6 to 20")
    if len(set(names)) != len(names):
        errs.append("context: duplicate external names")
    for ext in ctx.externals:
        rows = ctx.interactions_for(ext["id"]) if isinstance(ext.get("id"), str) else []
        if not rows:
            errs.append(f"external {ext['name']}: no interaction")
        for it in rows:
            lbl = str(it.get("label", ""))
            if lbl != lbl.lower():
                errs.append(f"external {ext['name']}: label '{lbl}' is not lowercase")
    return errs


def check_context_model(raw: dict) -> list[str]:
    """Validate a standalone context-model.json document."""
    return _check_context_part(ContextModel.from_dict(raw))


def check_combined_model(raw: dict) -> list[str]:
    """Validate a combined or split scope model for scripts/model-to-ofk.py."""
    errs = _check_use_case_part(UseCases.from_dict(raw))
    if _has_context_part(raw):
        errs.extend(_check_context_part(ContextModel.from_dict(raw)))
    return errs
