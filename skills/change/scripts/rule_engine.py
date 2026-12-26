"""Declarative rule engine shared by stage check scripts.

Stdlib-only plus lazy jsonschema loading via stage_contract.load_jsonschema().
Provides NotRun, RuleSpec, run_rules, per_record, validate_json_schema, and UpstreamStore.
"""
from __future__ import annotations

from dataclasses import dataclass
import fnmatch
import functools
import json
import os
import sys
from typing import Any, Callable, Iterable, Mapping, Optional, Union

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import stage_contract as SC  # noqa: E402

VALID_SCOPES = frozenset({"stage", "record"})


def _noop_check(_context: Any) -> list[str]:
    return []


class NotRun(Exception):
    """Raised by a rule check when a prerequisite or upstream input is unavailable."""

    def __init__(self, reason: str) -> None:
        self.reason = str(reason)
        super().__init__(self.reason)


@dataclass(frozen=True)
class RuleSpec:
    """Declarative specification of one stage or per-record check rule."""

    rule_id: str
    scope: str = "stage"
    title: str = ""
    check: Callable[[Any], Any] = _noop_check
    guide_row: Optional[str] = None

    def resolved_guide_row(self) -> str:
        """Return the guide_row string to record in the stage report."""
        if self.guide_row is not None:
            return self.guide_row
        return self.title or self.rule_id


def per_record(report: Any, spec: RuleSpec, failing_ids: Iterable[Any]) -> None:
    """Record a per-record rule outcome on report using spec metadata."""
    report.per_record(spec.rule_id, spec.resolved_guide_row(), list(failing_ids))


def _run_one_rule(report: Any, spec: RuleSpec, context: Any) -> None:
    if spec.scope not in VALID_SCOPES:
        raise ValueError(f"{spec.rule_id}: invalid rule scope {spec.scope!r}")
    row = spec.resolved_guide_row()
    try:
        result = spec.check(context)
    except NotRun as exc:
        report.not_run(spec.rule_id, row, spec.scope, exc.reason)
        return
    if spec.scope == "record":
        per_record(report, spec, result or ())
        return
    report.rule(spec.rule_id, row, "stage", result)


def run_rules(report: Any, specs: Iterable[RuleSpec], context: Any) -> None:
    """Evaluate every RuleSpec against context and record outcomes on report."""
    for spec in specs:
        _run_one_rule(report, spec, context)


@functools.lru_cache(maxsize=64)
def _load_zod_schema(abs_path: str) -> dict[str, Any]:
    with open(abs_path, encoding="utf-8") as fh:
        raw = json.load(fh)
    return SC.zod_view(raw)


def _format_schema_error(error: Any) -> str:
    parts = [str(p) for p in error.absolute_path]
    pointer = "/" + "/".join(parts) if parts else "/"
    return f"{pointer}: {error.message}"


def validate_json_schema(
    instance: Any,
    schema_path: Union[str, os.PathLike[str]],
) -> list[str]:
    """Validate instance against schema_path using zod_view and cached schema loading."""
    abs_path = os.path.abspath(os.fspath(schema_path))
    schema = _load_zod_schema(abs_path)
    jsonschema = SC.load_jsonschema()
    validator_cls = jsonschema.validators.validator_for(schema)
    validator = validator_cls(schema)
    errors = sorted(
        validator.iter_errors(instance),
        key=lambda err: (list(str(p) for p in err.absolute_path), err.message),
    )
    return [_format_schema_error(err) for err in errors]


def _matching_files(docs: Mapping[str, Any], pattern: str) -> list[str]:
    unstamped = (
        pattern[:-len("-*.json")] + ".json"
        if pattern.endswith("-*.json")
        else None
    )
    return [
        name for name in docs
        if fnmatch.fnmatch(name, pattern) or name == unstamped
    ]


class UpstreamStore:
    """Lazy reader for --upstream stage copies that raises NotRun when missing."""

    def __init__(self, upstream_map: Mapping[str, str]) -> None:
        self._paths = dict(upstream_map)
        self._docs_cache: dict[str, dict[str, Any]] = {}

    def has(self, stage: str) -> bool:
        """Return True when stage is present with a non-empty path."""
        return bool(self._paths.get(stage))

    def path(self, stage: str) -> str:
        """Return the copy path for stage, or raise NotRun when absent."""
        value = self._paths.get(stage)
        if not value:
            raise NotRun(f"upstream stage {stage} is not provided")
        return value

    def docs(self, stage: str) -> dict[str, Any]:
        """Return parsed JSON documents for stage, caching per stage."""
        if stage not in self._docs_cache:
            copy_path = self.path(stage)
            self._docs_cache[stage] = SC.copy_docs(copy_path)
        return self._docs_cache[stage]

    def one_doc(self, stage: str, pattern: str) -> Any:
        """Return the single document matching pattern in stage, or raise NotRun if absent."""
        stage_docs = self.docs(stage)
        if not _matching_files(stage_docs, pattern):
            raise NotRun(f"upstream {stage} has no file matching {pattern}")
        return SC.one_doc(stage_docs, pattern)
