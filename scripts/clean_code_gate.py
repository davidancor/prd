#!/usr/bin/env python3
"""Clean-code static gate enforcing rules CC01..CC08. Python 3.10+ stdlib only."""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tokenize

BASELINE_SCHEMA = "prd.clean-code-baseline.v1"
DEFAULT_BASELINE_REL = "scripts/clean-code-baseline.json"
STAGES_JSON_REL = "skills/change/stages.json"
SKIP_DIRS = frozenset({"__pycache__", ".git", ".venv", ".worktrees", ".verify", "plans"})
NON_CODE_TOKENS = frozenset({
    tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
    tokenize.COMMENT, tokenize.ENDMARKER, tokenize.ENCODING,
})
BROAD_EXCEPTIONS = frozenset({"Exception", "BaseException"})
MUTABLE_CALLS = frozenset({
    "dict", "list", "set", "bytearray", "sorted",
    "defaultdict", "Counter", "OrderedDict", "deque",
})
MUTABLE_ATTR_CALLS = frozenset({
    ("json", "loads"), ("json", "load"),
    ("collections", "defaultdict"), ("collections", "Counter"),
    ("collections", "OrderedDict"), ("collections", "deque"),
    ("copy", "copy"), ("copy", "deepcopy"),
})
NON_FILE_OPEN_RECEIVERS = frozenset({"webbrowser", "urllib"})
EXIT_NAMES = frozenset({"exit", "quit"})
MAX_PROD_LINES, MAX_TEST_LINES, MIN_SIBLING_LINES = 600, 800, 80
MAX_PROD_FN_LINES, MAX_TEST_FN_LINES, MAX_PARAMS = 20, 40, 3


class BadInput(Exception):
    """Raised on invalid CLI arguments or unreadable configuration."""


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str
    symbol: str
    message: str

    def key(self) -> tuple[str, str, str]:
        return (self.path, self.rule, self.symbol)

    def format_line(self) -> str:
        return f"{self.path}:{self.line} {self.rule} {self.message}"


@dataclass(frozen=True)
class FileInfo:
    abs_path: Path
    rel_path: str
    kind: str
    is_stage_sibling: bool


@dataclass(frozen=True)
class ParsedFile:
    info: FileInfo
    lines: tuple[str, ...]
    tree: ast.Module
    code_lines: frozenset[int]
    managed_opens: frozenset[int]


def load_stage_scripts(root: Path) -> frozenset[str]:
    stages_path = root / STAGES_JSON_REL
    if not stages_path.is_file():
        return frozenset()
    try:
        with open(stages_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise BadInput(f"invalid stages file {stages_path}: {exc}") from exc
    return frozenset(
        Path(item["script"]).as_posix() for item in data.get("stages", ())
        if isinstance(item, dict) and isinstance(item.get("script"), str)
    )


def classify_file(rel_path: str, abs_path: Path, stage_scripts: frozenset[str]) -> FileInfo:
    norm = Path(rel_path).as_posix()
    is_owner = norm in stage_scripts
    is_test = (not is_owner) and Path(norm).name.startswith("test_")
    parts = Path(norm).parts
    is_sibling = (
        len(parts) == 4 and parts[0] == "skills" and parts[2] == "scripts"
        and parts[3].endswith(".py") and not is_owner and not is_test
    )
    return FileInfo(abs_path, norm, "test" if is_test else "production", is_sibling)


def _git_tracked_py(root: Path) -> list[Path] | None:
    if not (root / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", "*.py"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return [root / p for p in proc.stdout.split("\0") if p and not SKIP_DIRS.intersection(Path(p).parts) and (root / p).is_file()]


def _walk_py_files(target: Path) -> list[Path]:
    found: list[Path] = []
    for cur, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        found.extend(Path(cur) / name for name in sorted(files) if name.endswith(".py"))
    return found


def _expand_requested_paths(root: Path, paths: tuple[str, ...]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        cand = Path(raw) if Path(raw).is_absolute() else root / raw
        if not cand.exists():
            raise BadInput(f"path not found: {raw}")
        found.extend(_walk_py_files(cand) if cand.is_dir() else ([cand] if cand.suffix == ".py" else []))
    return found


def discover_files(root: Path, paths: tuple[str, ...] = ()) -> list[FileInfo]:
    resolved_root = root.resolve()
    if not resolved_root.is_dir():
        raise BadInput(f"root directory not found: {root}")
    stage_scripts = load_stage_scripts(resolved_root)
    if paths:
        raw_files = _expand_requested_paths(resolved_root, paths)
    else:
        tracked = _git_tracked_py(resolved_root)
        raw_files = tracked if tracked is not None else _walk_py_files(resolved_root)
    by_rel: dict[str, FileInfo] = {}
    for item in raw_files:
        abs_p = item.resolve()
        try:
            rel = abs_p.relative_to(resolved_root).as_posix()
        except ValueError:
            rel = abs_p.as_posix()
        by_rel[rel] = classify_file(rel, abs_p, stage_scripts)
    return [by_rel[k] for k in sorted(by_rel)]


def _tokenize_code_lines(source: str, lines: tuple[str, ...]) -> frozenset[int]:
    code_lines: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type not in NON_CODE_TOKENS:
            for ln in range(tok.start[0], tok.end[0] + 1):
                if 1 <= ln <= len(lines) and lines[ln - 1].strip():
                    code_lines.add(ln)
    return frozenset(code_lines)


def _collect_managed_opens(tree: ast.AST) -> frozenset[int]:
    managed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            managed.update(id(item.context_expr) for item in node.items)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "enter_context":
            managed.update(id(arg) for arg in node.args)
            managed.update(id(kw.value) for kw in node.keywords)
    return frozenset(managed)


def parse_file(info: FileInfo) -> ParsedFile | Violation:
    try:
        with tokenize.open(info.abs_path) as fh:
            source = fh.read()
    except (OSError, SyntaxError, UnicodeDecodeError, LookupError) as exc:
        return Violation(info.rel_path, 1, "CC01", "<module>", f"unreadable source: {exc}")
    lines = tuple(source.splitlines())
    try:
        tree = ast.parse(source, filename=info.rel_path)
        code_lines = _tokenize_code_lines(source, lines)
    except (SyntaxError, tokenize.TokenError) as exc:
        return Violation(info.rel_path, getattr(exc, "lineno", None) or 1, "CC01", "<module>", f"syntax error: {exc}")
    return ParsedFile(info, lines, tree, code_lines, _collect_managed_opens(tree))


def _attr_or_name(expr: ast.AST) -> str:
    return expr.id if isinstance(expr, ast.Name) else (expr.attr if isinstance(expr, ast.Attribute) else "")


def _check_cc01(parsed: ParsedFile) -> list[Violation]:
    total = len(parsed.lines)
    if parsed.info.kind == "test":
        if total > MAX_TEST_LINES:
            return [Violation(parsed.info.rel_path, 1, "CC01", "<module>",
                              f"test module has {total} lines (max {MAX_TEST_LINES})")]
        return []
    out: list[Violation] = []
    if total > MAX_PROD_LINES:
        out.append(Violation(parsed.info.rel_path, 1, "CC01", "<module>",
                             f"production module has {total} lines (max {MAX_PROD_LINES})"))
    if parsed.info.is_stage_sibling and total < MIN_SIBLING_LINES:
        out.append(Violation(parsed.info.rel_path, 1, "CC01", "<module>",
                             f"stage helper sibling has {total} lines (min {MIN_SIBLING_LINES})"))
    return out


def _flatten_bitor(expr: ast.AST) -> list[ast.AST]:
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        return _flatten_bitor(expr.left) + _flatten_bitor(expr.right)
    return [expr]


def _is_bool_union(members: list[ast.AST]) -> bool:
    return any(_is_bool_annotation(m) for m in members) and all(
        _is_bool_annotation(m) or (isinstance(m, ast.Constant) and m.value is None)
        or (isinstance(m, ast.Name) and m.id == "None")
        for m in members
    )


def _is_bool_annotation(expr: ast.AST | None) -> bool:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        try:
            expr = ast.parse(expr.value, mode="eval").body
        except SyntaxError:
            return False
    if isinstance(expr, (ast.Name, ast.Attribute)):
        return _attr_or_name(expr) == "bool"
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        return _is_bool_union(_flatten_bitor(expr))
    if not isinstance(expr, ast.Subscript):
        return False
    head, slc = _attr_or_name(expr.value), expr.slice
    if head == "Optional":
        return _is_bool_annotation(slc)
    elts = list(slc.elts) if isinstance(slc, ast.Tuple) else [slc]
    return (head == "Union" and _is_bool_union(elts)) or (
        head == "Annotated" and bool(elts) and _is_bool_annotation(elts[0])
    )


def _is_pass_or_ellipsis(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Pass) or (
        isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis
    )


def _is_silent_broad_stmt(stmt: ast.stmt) -> bool:
    if _is_pass_or_ellipsis(stmt) or isinstance(stmt, ast.Continue):
        return True
    return isinstance(stmt, ast.Return) and (
        stmt.value is None or (isinstance(stmt.value, ast.Constant) and stmt.value.value is None)
    )


def _is_broad_exception(exc_type: ast.AST) -> bool:
    if isinstance(exc_type, ast.Tuple):
        return any(_is_broad_exception(e) for e in exc_type.elts)
    return _attr_or_name(exc_type) in BROAD_EXCEPTIONS


def _is_open_call(node: ast.Call) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id == "open"
    if isinstance(node.func, ast.Attribute) and node.func.attr == "open":
        base = node.func.value
        return not (isinstance(base, ast.Name) and base.id in NON_FILE_OPEN_RECEIVERS)
    return False


def _is_mutable_expr(expr: ast.AST) -> bool:
    if isinstance(expr, (ast.Dict, ast.List, ast.Set, ast.DictComp, ast.ListComp, ast.SetComp)):
        return True
    if not isinstance(expr, ast.Call):
        return False
    if isinstance(expr.func, ast.Name):
        return expr.func.id in MUTABLE_CALLS
    if isinstance(expr.func, ast.Attribute) and isinstance(expr.func.value, ast.Name):
        mod, attr = expr.func.value.id, expr.func.attr
        return (mod == "builtins" and attr in MUTABLE_CALLS) or (mod, attr) in MUTABLE_ATTR_CALLS
    return False


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    if not isinstance(test, ast.Compare) or len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
        return False
    sides = (test.left, test.comparators[0])
    return (any(isinstance(s, ast.Name) and s.id == "__name__" for s in sides)
            and any(isinstance(s, ast.Constant) and s.value == "__main__" for s in sides))


def _is_exit_call(node: ast.Call) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id in EXIT_NAMES
    if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
        mod, attr = node.func.value.id, node.func.attr
        return ((mod == "sys" and attr == "exit") or (mod == "os" and attr == "_exit")
                or (mod == "builtins" and attr in EXIT_NAMES))
    return False


def _is_system_exit_raise(node: ast.Raise) -> bool:
    if node.exc is None:
        return False
    target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    if isinstance(target, ast.Name):
        return target.id == "SystemExit"
    return (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
            and target.value.id == "builtins" and target.attr == "SystemExit")


def _check_module_assign(parsed: ParsedFile, target: ast.AST, value: ast.AST) -> list[Violation]:
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
        if len(target.elts) == len(value.elts):
            return [v for t_e, v_e in zip(target.elts, value.elts) for v in _check_module_assign(parsed, t_e, v_e)]
    if _is_mutable_expr(value):
        name = _attr_or_name(target) or "<module>"
        return [Violation(parsed.info.rel_path, target.lineno, "CC07", name,
                          f"mutable module global '{name}' is forbidden")]
    return []


_CONTROL_STMTS = tuple(
    t for t in (ast.Try, getattr(ast, "TryStar", None), ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)
    if t is not None
)


def _stmt_subblocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    if isinstance(stmt, ast.If):
        blocks = [stmt.orelse]
        if not _is_main_guard(stmt) and _attr_or_name(stmt.test) != "TYPE_CHECKING":
            blocks.insert(0, stmt.body)
        return blocks
    if isinstance(stmt, ast.Match):
        return [case.body for case in stmt.cases]
    if isinstance(stmt, _CONTROL_STMTS):
        blocks = [stmt.body, getattr(stmt, "orelse", []), getattr(stmt, "finalbody", [])]
        blocks.extend(h.body for h in getattr(stmt, "handlers", ()))
        return blocks
    return []


def _check_cc07_module(parsed: ParsedFile, stmts: list[ast.stmt]) -> list[Violation]:
    out: list[Violation] = []
    for stmt in stmts:
        if isinstance(stmt, ast.Assign):
            out.extend(v for t in stmt.targets for v in _check_module_assign(parsed, t, stmt.value))
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            out.extend(_check_module_assign(parsed, stmt.target, stmt.value))
        else:
            out.extend(v for blk in _stmt_subblocks(stmt) for v in _check_cc07_module(parsed, blk))
    return out


class _FileChecker(ast.NodeVisitor):
    def __init__(self, parsed: ParsedFile) -> None:
        self.parsed = parsed
        self.violations: list[Violation] = []
        self._scopes: list[tuple[str, str]] = []
        self._in_entry = False

    def _symbol(self) -> str:
        return ".".join(name for _, name in self._scopes) if self._scopes else "<module>"

    def _add(self, line: int, rule: str, message: str) -> None:
        self.violations.append(Violation(self.parsed.info.rel_path, line, rule, self._symbol(), message))

    def _check_fn_length(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        body = node.body
        has_doc = (isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                   and isinstance(body[0].value.value, str))
        stmts = body[1:] if has_doc else body
        if not stmts:
            return
        start, end = stmts[0].lineno, stmts[-1].end_lineno or stmts[-1].lineno
        count = sum(1 for ln in range(start, end + 1) if ln in self.parsed.code_lines)
        limit = MAX_PROD_FN_LINES if self.parsed.info.kind == "production" else MAX_TEST_FN_LINES
        if count > limit:
            self._add(node.lineno, "CC02", f"{self._symbol()} has {count} code lines (max {limit})")

    def _check_fn_params(self, node: ast.FunctionDef | ast.AsyncFunctionDef, in_class: bool) -> None:
        args = node.args
        pos = list(args.posonlyargs) + list(args.args)
        skip = in_class and bool(pos) and pos[0].arg in ("self", "cls")
        total = len(pos) + len(args.kwonlyargs) + int(args.vararg is not None) + int(args.kwarg is not None) - int(skip)
        if total > MAX_PARAMS:
            self._add(node.lineno, "CC03", f"{self._symbol()} has {total} parameters (max {MAX_PARAMS})")

    def _check_fn_bool_flags(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if self.parsed.info.kind != "production" or node.name.startswith("_"):
            return
        args = node.args
        pos = list(args.posonlyargs) + list(args.args)
        pad: list[ast.AST | None] = [None] * (len(pos) - len(args.defaults)) + list(args.defaults)
        pairs: list[tuple[ast.arg, ast.AST | None]] = list(zip(pos, pad)) + list(zip(args.kwonlyargs, args.kw_defaults))
        pairs.extend((extra, None) for extra in (args.vararg, args.kwarg) if extra is not None)
        for arg, default in pairs:
            is_bool_def = isinstance(default, ast.Constant) and isinstance(default.value, bool)
            if _is_bool_annotation(arg.annotation) or is_bool_def:
                self._add(arg.lineno, "CC04", f"{self._symbol()} has public boolean parameter '{arg.arg}'")

    def _visit_fn(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        in_class = bool(self._scopes) and self._scopes[-1][0] == "class"
        prev_entry = self._in_entry
        self._in_entry = not self._scopes and node.name == "main"
        self._scopes.append(("fn", node.name))
        self._check_fn_length(node)
        self._check_fn_params(node, in_class)
        self._check_fn_bool_flags(node)
        self.generic_visit(node)
        self._in_entry = prev_entry
        self._scopes.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _visit_fn

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        prev_entry = self._in_entry
        self._in_entry = False
        self._scopes.append(("class", node.name))
        self.generic_visit(node)
        self._in_entry = prev_entry
        self._scopes.pop()

    def visit_If(self, node: ast.If) -> None:
        if not self._scopes and _is_main_guard(node):
            self.visit(node.test)
            prev_entry, self._in_entry = self._in_entry, True
            for stmt in node.body:
                self.visit(stmt)
            self._in_entry = prev_entry
            for stmt in node.orelse:
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self._add(node.lineno, "CC05", "bare except is forbidden")
        elif all(_is_pass_or_ellipsis(s) for s in node.body):
            self._add(node.lineno, "CC05", "silent except with pass/... is forbidden")
        elif _is_broad_exception(node.type) and all(_is_silent_broad_stmt(s) for s in node.body):
            self._add(node.lineno, "CC05", "broad except silently swallowing exception is forbidden")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if _is_open_call(node) and id(node) not in self.parsed.managed_opens:
            self._add(node.lineno, "CC06", "open() must be managed by a with statement or enter_context()")
        if self.parsed.info.kind == "production" and not self._in_entry and _is_exit_call(node):
            self._add(node.lineno, "CC08", "process exit call outside main() or __main__ is forbidden")
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        if self.parsed.info.kind == "production":
            self._add(node.lineno, "CC07", f"global statement ({', '.join(node.names)}) is forbidden")
        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        if self.parsed.info.kind == "production" and not self._in_entry and _is_system_exit_raise(node):
            self._add(node.lineno, "CC08", "raise SystemExit outside main() or __main__ is forbidden")
        self.generic_visit(node)


def check_file(info: FileInfo) -> list[Violation]:
    parsed = parse_file(info)
    if isinstance(parsed, Violation):
        return [parsed]
    violations = _check_cc01(parsed)
    if parsed.info.kind == "production":
        violations.extend(_check_cc07_module(parsed, parsed.tree.body))
    checker = _FileChecker(parsed)
    checker.visit(parsed.tree)
    violations.extend(checker.violations)
    return sorted(violations, key=lambda v: (v.path, v.line, v.rule, v.symbol, v.message))


def load_baseline(path: Path) -> Counter[tuple[str, str, str]]:
    if not path.is_file():
        raise BadInput(f"baseline file not found: {path}")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise BadInput(f"invalid baseline file {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise BadInput(f"invalid baseline schema in {path}")
    counts: Counter[tuple[str, str, str]] = Counter()
    for item in data["entries"]:
        if (not isinstance(item, dict) or type(item.get("count")) is not int or item["count"] < 0
                or not all(isinstance(item.get(k), str) for k in ("path", "rule", "symbol"))):
            raise BadInput(f"invalid baseline entry in {path}")
        counts[(item["path"], item["rule"], item["symbol"])] += item["count"]
    return counts


def write_baseline(path: Path, violations: list[Violation]) -> None:
    counts = Counter(v.key() for v in violations)
    entries = [{"count": counts[k], "path": k[0], "rule": k[1], "symbol": k[2]} for k in sorted(counts)]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"_schema": BASELINE_SCHEMA, "entries": entries}, fh, indent=2, sort_keys=True)
        fh.write("\n")


def filter_baseline(violations: list[Violation], baseline: Counter[tuple[str, str, str]]) -> list[Violation]:
    grouped: dict[tuple[str, str, str], list[Violation]] = defaultdict(list)
    for item in violations:
        grouped[item.key()].append(item)
    unbaselined = [
        v for key, items in grouped.items()
        for v in sorted(items, key=lambda x: (x.line, x.message))[baseline.get(key, 0):]
    ]
    return sorted(unbaselined, key=lambda v: (v.path, v.line, v.rule, v.symbol, v.message))


def _resolve_baseline(root: Path, args: argparse.Namespace) -> Counter[tuple[str, str, str]]:
    if args.no_baseline:
        return Counter()
    if args.baseline:
        return load_baseline(Path(args.baseline))
    default_path = root / DEFAULT_BASELINE_REL
    return load_baseline(default_path) if default_path.is_file() else Counter()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Enforce clean-code rules CC01..CC08.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="Repository root.")
    parser.add_argument("--paths", nargs="+", default=(), help="Files or directories to check.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--baseline", default="", help="Baseline JSON path.")
    group.add_argument("--no-baseline", action="store_true", help="Ignore any baseline file.")
    parser.add_argument("--write-baseline", default="", help="Write current violations to baseline JSON.")
    return parser


def run_gate(argv: list[str] | None = None) -> tuple[int, list[Violation]]:
    args = build_parser().parse_args(argv)
    root = Path(args.root)
    violations = [v for info in discover_files(root, tuple(args.paths)) for v in check_file(info)]
    if args.write_baseline:
        write_baseline(Path(args.write_baseline), violations)
        return 0, []
    unbaselined = filter_baseline(violations, _resolve_baseline(root, args))
    return (1 if unbaselined else 0), unbaselined


def main(argv: list[str] | None = None) -> int:
    try:
        code, violations = run_gate(argv)
    except BadInput as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for item in violations:
        print(item.format_line())
    return code


if __name__ == "__main__":
    sys.exit(main())
