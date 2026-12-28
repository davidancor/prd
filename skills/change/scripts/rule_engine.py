"""Declarative rule engine shared by stage check scripts.

Stdlib-only plus lazy jsonschema loading via stage_contract.load_jsonschema().
Provides NotRun, RuleSpec, run_rules, per_record, validate_json_schema, UpstreamStore,
is_trivial_shell_command, and activate_regenerated_changes.
"""
from __future__ import annotations

from dataclasses import dataclass
import fnmatch
import functools
import json
import os
import re
import shlex
import sys
from typing import Any, Callable, Iterable, Mapping, Optional, Union

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import stage_contract as SC  # noqa: E402

VALID_SCOPES = frozenset({"stage", "record"})
_DELTA_SCHEMA = "prd.change-delta.v1"
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PYTHON_BIN_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
_INLINE_RUNNER_TOKENS = ("pytest", "unittest", "assert ")
_EXTRA_WORDCHARS = "".join(chr(c) for c in range(33, 127) if chr(c) not in ";|&()'\"\\#")
_PLACEHOLDER_WORDS = frozenset({"tbd", "todo", "fixme", "placeholder", "bind_on_first_boot", "changeme"})
_SHELL_BINS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_SIMPLE_WRAPPERS = frozenset({"command", "builtin", "exec", "nohup", "time", "stdbuf"})
_ENV_ARG_FLAGS = frozenset({"-u", "-C", "--unset", "--chdir"})
_NOOP_HEADS = frozenset({
    "true", "false", ":", "echo", "printf", "exit", "return", "noop",
    "test", "[", "[[", "pwd", "cd", "export", "set", "unset", "alias",
    "uname", "whoami", "date", "sleep", "cat", "head", "tail", "wc", "ls", "dir",
})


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


def _shell_tokens(command: str) -> list[str] | None:
    joined = " ; ".join(line for line in command.splitlines() if line.strip())
    if not joined:
        return []
    lexer = shlex.shlex(joined, posix=True, punctuation_chars=";|&()")
    lexer.wordchars += _EXTRA_WORDCHARS
    try:
        return list(lexer)
    except ValueError:
        return None


def _split_top_level(tokens: list[str], seps: frozenset[str]) -> list[tuple[str, list[str]]]:
    parts: list[tuple[str, list[str]]] = []
    cur: list[str] = []
    depth, last_op = 0, ""
    for tok in tokens:
        if tok in ("(", "{"):
            depth += 1
        elif tok in (")", "}") and depth > 0:
            depth -= 1
        if depth == 0 and tok in seps:
            parts.append((last_op, cur))
            cur, last_op = [], tok
        else:
            cur.append(tok)
    parts.append((last_op, cur))
    return parts


def _step_wrapper(tokens: list[str]) -> tuple[list[str] | None, str | None]:
    head = os.path.basename(tokens[0])
    if tokens[0] == "!" or _ENV_ASSIGN_RE.match(tokens[0]):
        return tokens[1:], None
    if head == "env":
        idx = 1
        while idx < len(tokens) and (tokens[idx].startswith("-") or _ENV_ASSIGN_RE.match(tokens[idx])):
            if tokens[idx] in ("-S", "--split-string") and idx + 1 < len(tokens):
                return [], tokens[idx + 1]
            idx += 2 if tokens[idx] in _ENV_ARG_FLAGS else 1
        return tokens[idx:], None
    if head in _SIMPLE_WRAPPERS or head in ("nice", "timeout"):
        idx = 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            idx += 2 if tokens[idx] in ("-n", "-k", "-s") else 1
        return tokens[idx + (1 if head == "timeout" else 0):], None
    return None, None


def _unwrap_tokens(tokens: list[str]) -> tuple[list[str], str | None]:
    cur = list(tokens)
    while cur:
        nxt, sub = _step_wrapper(cur)
        if sub is not None:
            return [], sub
        if nxt is None:
            return cur, None
        cur = nxt
    return [], None


def _eval_shell_or_inline(head: str, rest: list[str]) -> bool | None:
    if head == "eval":
        return is_trivial_shell_command(" ".join(rest))
    if head in _SHELL_BINS:
        for i, tok in enumerate(rest):
            if tok == "--command" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
                return True if i + 1 >= len(rest) else is_trivial_shell_command(rest[i + 1])
        return not any(not tok.startswith("-") for tok in rest)
    if _PYTHON_BIN_RE.match(head) and "-c" in rest:
        idx = rest.index("-c")
        code = rest[idx + 1] if idx + 1 < len(rest) else ""
        return not any(marker in code for marker in _INLINE_RUNNER_TOKENS)
    if head == "node" and ("-e" in rest or "--eval" in rest):
        flag = "-e" if "-e" in rest else "--eval"
        idx = rest.index(flag)
        code = rest[idx + 1] if idx + 1 < len(rest) else ""
        return "assert" not in code and "test" not in code
    return None


def _eval_simple(tokens: list[str]) -> tuple[bool, bool]:
    cur, sub = _unwrap_tokens(tokens)
    if sub is not None:
        return is_trivial_shell_command(sub), False
    if not cur:
        return True, False
    head, rest = os.path.basename(cur[0]), cur[1:]
    low = head.rstrip(":").lower()
    if low in _PLACEHOLDER_WORDS:
        return True, False
    if head in ("exit", "return"):
        return True, True
    nested = _eval_shell_or_inline(head, rest)
    if nested is not None:
        return nested, False
    return head in _NOOP_HEADS, False


def _eval_pipe_or_group(tokens: list[str]) -> tuple[bool, bool]:
    if not tokens:
        return True, False
    pipes = _split_top_level(tokens, frozenset({"|"}))
    if len(pipes) > 1:
        evals = [_eval_pipe_or_group(seg) for _, seg in pipes]
        return any(triv for triv, _ in evals), False
    if len(tokens) >= 2 and ((tokens[0] == "(" and tokens[-1] == ")") or (tokens[0] == "{" and tokens[-1] == "}")):
        inner = tokens[1:-1]
        if not any(d == 0 and tok in ("(", "{") for d, tok in _depth_scan(inner)):
            return _eval_seq(inner)[0], False
        return _eval_seq(inner)[0], False
    return _eval_simple(tokens)


def _depth_scan(tokens: list[str]) -> list[tuple[int, str]]:
    depth, out = 0, []
    for tok in tokens:
        out.append((depth, tok))
        if tok in ("(", "{"):
            depth += 1
        elif tok in (")", "}") and depth > 0:
            depth -= 1
    return out


def _eval_and_or(tokens: list[str]) -> tuple[bool, bool]:
    parts = _split_top_level(tokens, frozenset({"&&", "||"}))
    triv, early = _eval_pipe_or_group(parts[0][1])
    for op, seg in parts[1:]:
        r_triv, r_early = _eval_pipe_or_group(seg)
        if op == "||":
            triv = triv or r_triv
            early = early and r_early
        else:
            triv = True if early else (triv and r_triv)
            early = early or r_early
    return triv, early


def _eval_seq(tokens: list[str]) -> tuple[bool, bool]:
    parts = [seg for _, seg in _split_top_level(tokens, frozenset({";"})) if seg]
    if not parts:
        return True, False
    for seg in parts[:-1]:
        if _eval_and_or(seg)[1]:
            return True, True
    return _eval_and_or(parts[-1])


def is_trivial_shell_command(command: Any) -> bool:
    """Return True when command is empty, a placeholder, or guaranteed to run zero real checks."""
    if not isinstance(command, str) or not command.strip():
        return True
    first = command.strip().split()[0].rstrip(":").lower()
    if first in _PLACEHOLDER_WORDS:
        return True
    tokens = _shell_tokens(command)
    if tokens is None or not tokens or "&" in tokens:
        return True
    return _eval_seq(tokens)[0]


def _read_json_dict(path: Any) -> dict[str, Any] | None:
    if not isinstance(path, (str, os.PathLike)) or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _open_regen_entries(copy_path: str) -> list[dict[str, Any]]:
    if not copy_path or not os.path.isdir(copy_path):
        return []
    prov = _read_json_dict(os.path.join(copy_path, SC.PROVENANCE))
    open_cr = prov.get("cr") if isinstance(prov, dict) else None
    if not isinstance(open_cr, str) or not open_cr.strip():
        return []
    entries: list[dict[str, Any]] = []
    for src in prov.get("sources") or ():
        doc = _read_json_dict(src.get("path") if isinstance(src, dict) else None)
        if doc is not None and doc.get("_schema") == _DELTA_SCHEMA and doc.get("cr") == open_cr:
            entries.extend(item for item in (doc.get("regenerated") or ()) if isinstance(item, dict))
    return entries


def regenerated_change_ids(
    copy_path: str,
    extract_fn: Callable[[dict[str, Any]], dict[str, Any]],
) -> list[str]:
    """Return record IDs added or modified by open-CR regenerated artifacts in copy_path."""
    changed: list[str] = []
    for item in _open_regen_entries(copy_path):
        new_doc = _read_json_dict(item.get("path"))
        if new_doc is None:
            continue
        new_map = {k: SC.canonical(v) for k, v in extract_fn(new_doc).items()}
        replaces = [p for p in (item.get("replaces") or ()) if isinstance(p, str)]
        if not replaces:
            changed.extend(k for k in new_map if k not in changed)
            continue
        old_map: dict[str, str] = {}
        for old_path in replaces:
            old_doc = _read_json_dict(old_path)
            if old_doc is not None:
                old_map.update({k: SC.canonical(v) for k, v in extract_fn(old_doc).items()})
        for key in list(new_map) + [k for k in old_map if k not in new_map]:
            if old_map.get(key) != new_map.get(key) and key not in changed:
                changed.append(key)
    return changed


def activate_regenerated_changes(
    report: Any,
    extract_fn: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    """Append record IDs introduced or modified via open-CR regeneration onto report.changed."""
    for rid in regenerated_change_ids(report.copy_path, extract_fn):
        if rid not in report.changed:
            report.changed.append(rid)
