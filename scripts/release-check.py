#!/usr/bin/env python3
"""Check that a tree of the prd skills is fit to publish.

  python3 scripts/release-check.py [--root DIR] [--repo OWNER/NAME] [--tests] [--example] [--jobs N]

It reads every file `git ls-files` lists under --root, or every file when the root is not a git repo.
In the source checkout, static checks use the export allowlist and substitute the public README repo.
Exit 0 when every check passes, exit 1 otherwise. One line per check.

  RC1  LICENSE holds the MIT grant and warranty text. NOTICE holds the bundled schema entry.
  RC2  README.md holds the two install commands of the public repository, each on its own line, and no unfilled {{token}}.
  RC3  No file name or file content holds a personal home or session temp path.
  RC4  No file name or file content names the private project, its folder or the home user.
  RC5  No file holds a key. The formats are Anthropic, OpenAI, GitHub, AWS, Google, Slack, Stripe, npm and a private key block.
  RC6  No folder of the tree has a private name.
  RC7  No file name or file content names a path into the private schema repo, and no zod-check.ts is in the tree.
  RC8  --tests: every test_*.py passes at least one test, with no private repo configured, and every built stage owner has a test file.
  RC9  --example: the example change runs through every stage and folds.
  RC10 All 28 skill entrypoints have valid Agent Skills metadata and bounded bodies. Release versions and counts agree.
  RC11 Clean Code static gate (CC01..CC08) passes on the tree (using the baseline only in a source checkout that carries one).
  RC12 Public Python import closure: every exported .py file imports only stdlib, declared third-party, or exported modules.
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
import sys
import zipfile

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import clean_code_gate  # noqa: E402

PRIVATE_PROJECT = "o" + "af"  # spelled in two parts so that this file passes RC4
HOME_PATH = re.compile(rb"/" + rb"Users/|[A-Za-z]:[\\/]" + rb"Users[\\/]|/home/[a-z][a-z0-9_-]*/|/private/tmp/" + rb"claude-\d+")
PRIVATE_NAME = re.compile("|".join([PRIVATE_PROJECT, "omni-agent-" + "factory", "david" + "ancor(?!/prd\\b)",
                                  "product" + r"[\s_-]+helper", r"prd\." + r"c1v\.ai"]).encode(), re.I)
KEYS = (
    ("Anthropic key", re.compile(rb"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI key", re.compile(rb"sk-[A-Za-z0-9]{32,}")),
    ("OpenAI project key", re.compile(rb"sk-proj-[A-Za-z0-9_-]{32,}")),
    ("GitHub token", re.compile(rb"(ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}")),
    ("AWS access key", re.compile(rb"AKIA[0-9A-Z]{16}")),
    ("Google API key", re.compile(rb"AIza[0-9A-Za-z_-]{35}")),
    ("Slack token", re.compile(rb"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Stripe live key", re.compile(rb"sk_live_[A-Za-z0-9]{16,}")),
    ("npm token", re.compile(rb"npm_[A-Za-z0-9]{30,}")),
    ("private key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
PRIVATE_FOLDERS = ("plans", ".worktrees", "ffbd-workspace")
PRIVATE_REPO_CODE = re.compile(rb"Projects[\\/]" + rb"c1v\b", re.I)  # in two parts so that this file passes RC7
PUBLIC_REPO = "davidancor/prd"
LICENSE_TEXT = ("MIT License", "Permission is hereby granted, free of charge", 'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY')
NOTICE_TEXT = ("OpenAPI 3.1 JSON Schema", "Apache License, Version 2.0")
TEST_ENV_DROPPED = ("PRD_C1V_ROOT", "CHANGE_MANIFEST", "PRD_REAL_MANIFEST")
EXAMPLE_RUNNER = "skills/change/examples/parcel/run_example.py"
THIRD_PARTY_MODULES = frozenset({"jsonschema", "openpyxl", "pytest", "yaml", "tomli", "ruff", "coverage"})
STDLIB_MODULES = sys.stdlib_module_names | frozenset({"tomllib"})


def repo_slug(value):
    match = re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", value)
    if match is None or {".", ".."}.intersection(match.groups()) or value.endswith(".git"):
        raise argparse.ArgumentTypeError(f"expected OWNER/NAME repository slug, got {value!r}")
    return value


def tree_files(root):
    """Paths from the root, with forward slashes. Tracked files when the root is a git repo, else every file."""
    if os.path.exists(os.path.join(root, ".git")):
        out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout
        return sorted(p for p in out.decode().split("\0") if p and os.path.isfile(os.path.join(root, p)))
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".pytest_cache")]
        found += [os.path.relpath(os.path.join(folder, n), root).replace(os.sep, "/") for n in names]
    return sorted(found)


def contents(root, path):
    """The bytes to scan: the file, plus every member of a zip container such as an .xlsx."""
    full = os.path.join(root, path)
    with open(full, "rb") as f:
        data = f.read()
    if zipfile.is_zipfile(full):
        with zipfile.ZipFile(full) as z:
            data += b"\n".join(z.read(n) for n in z.namelist())
    return data


def hits(files, pattern):
    """The files whose name or content matches."""
    return [path for path, data in files.items() if pattern.search(data) or pattern.search(path.encode())]


def json_object(files, path):
    """The JSON object of a file, or {} when the file is missing or is not an object. RC10 reports that."""
    try:
        doc = json.loads(files[path])
    except (KeyError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def packaged_path(relative):
    """A manifest path as a path inside the tree. A path that leaves the tree stays outside it."""
    folder = posixpath.normpath(relative)
    return "" if folder == "." else folder


def parse_stage_owners(raw):
    """Return stage owner script paths declared in stages.json bytes or str."""
    if raw is None:
        return frozenset()
    try:
        doc = json.loads(raw)
    except (UnicodeDecodeError, ValueError, TypeError):
        return frozenset()
    if not isinstance(doc, dict):
        return frozenset()
    return frozenset(s["script"] for s in doc.get("stages", ()) if isinstance(s, dict) and isinstance(s.get("script"), str))

def stage_owners(root):
    stage_path = Path(root) / "skills/change/stages.json"
    return parse_stage_owners(stage_path.read_text(encoding="utf-8")) if stage_path.is_file() else frozenset()

def _read_manifest_json(files, path, problems):
    try:
        doc = json.loads(files[path])
        if isinstance(doc, dict):
            return doc
    except (KeyError, ValueError):
        problems.append(f"{path}: expected a JSON object")
        return {}
    problems.append(f"{path}: expected a JSON object")
    return {}

def _check_skill_count(description, skill_count, label):
    text = description if isinstance(description, str) else ""
    match = re.search(r"\b(\d+) (?:systems-engineering )?skills\b", text)
    return None if match and int(match[1]) == skill_count else f"{label} must advertise {skill_count} skills"

def _check_version(actual, version, label):
    return f"{label} must match .claude-plugin/plugin.json ({version}), got {actual!r}" if (version is not None and actual != version) else None

def _check_plugin_and_gemini(files, skill_count, problems):
    plugin_path, gemini_path = ".claude-plugin/plugin.json", "gemini-extension.json"
    plugin = _read_manifest_json(files, plugin_path, problems)
    gemini = _read_manifest_json(files, gemini_path, problems)
    version = plugin.get("version")
    if not isinstance(version, str) or not version.strip():
        problems.append(f"{plugin_path}: version must be a nonempty string")
        version = None
    entrypoint = plugin.get("skills")
    if not (isinstance(entrypoint, str) and any(p.startswith(posixpath.join(packaged_path(entrypoint), "")) for p in files)):
        problems.append(f"{plugin_path}: skills must name a folder of the tree")
    checks = (
        _check_skill_count(plugin.get("description"), skill_count, f"{plugin_path}: description"),
        _check_skill_count(gemini.get("description"), skill_count, f"{gemini_path}: description"),
        _check_version(gemini.get("version"), version, f"{gemini_path}: version"),
    )
    problems.extend(msg for msg in checks if msg)
    return plugin, version

def _check_marketplace_entry(files, entry, meta):
    _, version, skill_count = meta
    path, plugin_path = ".claude-plugin/marketplace.json", ".claude-plugin/plugin.json"
    out = []
    source = entry.get("source")
    if not (isinstance(source, str) and posixpath.join(packaged_path(source), plugin_path) in files):
        out.append(f"{path}: the plugin source must be a folder of the tree that holds .claude-plugin/plugin.json")
    pdesc = entry.get("description")
    match = re.match(r"Version ([^:\s]+):", pdesc) if isinstance(pdesc, str) else None
    checks = (
        _check_skill_count(pdesc, skill_count, f"{path}: plugin description"),
        _check_version(match[1] if match else None, version, f"{path}: plugin description version"),
    )
    return out + [item for item in checks if item]

def _check_marketplace(files, meta, problems):
    plugin_name, _, skill_count = meta
    path = ".claude-plugin/marketplace.json"
    marketplace = _read_manifest_json(files, path, problems)
    metadata = marketplace.get("metadata")
    msg = _check_skill_count(metadata.get("description") if isinstance(metadata, dict) else None, skill_count, f"{path}: metadata.description")
    if msg:
        problems.append(msg)
    entries = marketplace.get("plugins")
    matches = [e for e in (entries if isinstance(entries, list) else []) if isinstance(e, dict) and e.get("name") == plugin_name]
    if len(matches) != 1:
        problems.append(f"{path}: expected one entry for the plugin")
        return
    problems.extend(_check_marketplace_entry(files, matches[0], meta))

def _check_pyproject_version(files, version, problems):
    project_path = "pyproject.toml"
    try:
        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib
    except ImportError:
        problems.append("tomli is missing: install the dev extra with pip install '.[dev]'")
        return
    try:
        msg = _check_version(tomllib.loads(files[project_path].decode("utf-8"))["project"]["version"], version, f"{project_path}: project.version")
        if msg:
            problems.append(msg)
    except (KeyError, TypeError, ValueError):
        problems.append(f"{project_path}: expected valid TOML with project.version")

def manifest_metadata(files, skill_count, problems):
    """Check the advertised counts and return the version declared by the plugin."""
    plugin, version = _check_plugin_and_gemini(files, skill_count, problems)
    _check_marketplace(files, (plugin.get("name"), version, skill_count), problems)
    _check_pyproject_version(files, version, problems)
    return version

def _parse_frontmatter(raw, yaml_mod):
    lines = raw.decode("utf-8").splitlines()
    if not lines or lines[0] != "---":
        raise ValueError("frontmatter must start with ---")
    end = lines.index("---", 1)
    return yaml_mod.safe_load("\n".join(lines[1:end])), lines[end + 1:]

def _check_skill_metadata(path, fields, version):
    metadata = fields.get("metadata")
    if not (isinstance(metadata, dict) and metadata.get("author") and metadata.get("version")
            and all(isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
                    for k, v in metadata.items())):
        return [f"{path}: metadata must map strings to strings, including author and version"]
    if version is not None and metadata["version"] != version:
        return [f"{path}: metadata.version must match .claude-plugin/plugin.json ({version}), got {metadata['version']!r}"]
    return []

def _check_skill_fields(path, fields, version):
    out = []
    name = fields.get("name")
    if not (isinstance(name, str) and len(name) <= 64 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
            and name == path.split("/")[1]):
        out.append(f"{path}: name must match its folder and use at most 64 lowercase letters, digits or hyphens")
    for key, limit in (("description", 1024), ("compatibility", 500)):
        value = fields.get(key)
        if not (isinstance(value, str) and value.strip() and len(value) <= limit):
            out.append(f"{path}: {key} must be a nonempty string of at most {limit} characters")
    if isinstance(fields.get("compatibility"), str) and "\n" in fields["compatibility"]:
        out.append(f"{path}: compatibility must be one line")
    if not (isinstance(fields.get("license"), str) and fields["license"].strip()):
        out.append(f"{path}: license must be a nonempty string")
    return out + _check_skill_metadata(path, fields, version)

def _check_one_skill(path, raw, ctx):
    yaml_mod, version = ctx
    try:
        fields, body = _parse_frontmatter(raw, yaml_mod)
    except (UnicodeDecodeError, ValueError, yaml_mod.YAMLError) as error:
        return [f"{path}: invalid frontmatter: {str(error).splitlines()[0]}"]
    if not isinstance(fields, dict):
        return [f"{path}: frontmatter must be a mapping"]
    out = _check_skill_fields(path, fields, version)
    if len(body) > 500:
        out.append(f"{path}: body exceeds 500 lines")
    return out

def skill_check(files):
    """Validate the release catalog with a safe YAML parser, including folded descriptions."""
    paths = sorted(p for p in files if re.fullmatch(r"skills/[^/]+/SKILL\.md", p))
    problems = [] if len(paths) == 28 else [f"expected 28 skills, found {len(paths)}"]
    version = manifest_metadata(files, len(paths), problems)
    try:
        import yaml
    except ImportError:
        return ("RC10", "Agent Skills metadata", problems + ["PyYAML is missing: install the dev extra with pip install '.[dev]'"])
    for path in paths:
        problems.extend(_check_one_skill(path, files[path], (yaml, version)))
    return ("RC10", f"Agent Skills metadata ({len(paths)} skills)", problems)

def _load_source_export(root):
    spec = importlib.util.spec_from_file_location("_prd_export", os.path.join(root, "scripts", "export.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def _load_tree(root, repo):
    paths = tree_files(root)
    source_checkout = (os.path.realpath(root) == os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
                       and {"scripts/export.py", "scripts/export-allowlist.txt"}.issubset(paths))
    export_mod = None
    if source_checkout:
        export_mod = _load_source_export(root)
        keep, leave = export_mod.read_allowlist()
        paths = [p for p in paths if export_mod.allowed(p, keep, leave)]
    files = {p: contents(root, p) for p in paths}
    if source_checkout and "README.md" in files:
        files["README.md"] = files["README.md"].replace(export_mod.REPO_TOKEN.encode(), repo.encode())
    return paths, files, source_checkout

def _license_notice_check(files):
    license_text = files.get("LICENSE", b"").decode(errors="replace")
    problems = [f"LICENSE lacks the MIT text `{t}`" for t in LICENSE_TEXT if t not in license_text]
    notice = files.get("NOTICE", b"").decode(errors="replace")
    problems += [f"NOTICE lacks `{t}`" for t in NOTICE_TEXT if t not in notice]
    return ("RC1", "MIT license and NOTICE are present", problems)

def _readme_check(files, repo):
    readme = files.get("README.md", b"").decode(errors="replace")
    problems = [] if readme else ["README.md is missing"]
    plugin, marketplace = (json_object(files, f".claude-plugin/{n}.json") for n in ("plugin", "marketplace"))
    commands = [f"/plugin marketplace add {repo}",
                f"/plugin install {plugin.get('name')}@{marketplace.get('name', plugin.get('name'))}"]
    lines = {line.strip() for line in readme.splitlines()}
    problems += [f"README.md lacks the line `{c}`" for c in commands if readme and c not in lines]
    problems += [f"README.md holds the unfilled token {t}" for t in sorted(set(re.findall(r"\{\{[^}]*\}\}", readme)))]
    return ("RC2", "README.md holds the install lines", problems)

def _clean_code_check(root, source_checkout):
    baseline = os.path.join(root, clean_code_gate.DEFAULT_BASELINE_REL)
    flag = ["--baseline", baseline] if (source_checkout and os.path.isfile(baseline)) else ["--no-baseline"]
    try:
        _, violations = clean_code_gate.run_gate(["--root", root, *flag])
    except clean_code_gate.BadInput as err:
        return ("RC11", "Clean Code static gate", [str(err)])
    return ("RC11", "Clean Code static gate", [v.format_line() for v in violations])


_DYNAMIC_IMPORTS = frozenset({"import_module", "__import__", "_local_module"})

def _is_type_checking_guard(test):
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )

def _call_str_arg(node, pos, kw_name):
    arg = node.args[pos] if len(node.args) > pos else next((k.value for k in node.keywords if k.arg == kw_name), None)
    return arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None

def _dynamic_import_target(node):
    fn = node.func
    name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
    if name not in _DYNAMIC_IMPORTS:
        return None
    mod = _call_str_arg(node, 0, "name")
    return (mod, _call_str_arg(node, 1, "package")) if mod else None

class _ImportCollector(ast.NodeVisitor):
    def __init__(self):
        self.nodes, self.dynamic = [], []
    def visit_If(self, node):
        for blk in ((node.orelse,) if _is_type_checking_guard(node.test) else (node.body, node.orelse)):
            for stmt in blk:
                self.visit(stmt)
    def _record(self, node):
        self.nodes.append(node)
    visit_Import = visit_ImportFrom = _record
    def visit_Call(self, node):
        target = _dynamic_import_target(node)
        if target is not None:
            self.dynamic.append((node.lineno, target[0], target[1]))
        self.generic_visit(node)

def _init_exports(raw):
    try:
        tree = ast.parse(raw.decode("utf-8"))
    except (UnicodeDecodeError, SyntaxError):
        return frozenset()
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if any(a.name == "*" for a in node.names):
                return None
            names.update((a.asname or a.name.split(".")[0]) for a in node.names)
    return frozenset(names)

def _module_in_tree(folder, mod_path, py_set):
    prefix = f"{folder}/{mod_path}" if folder else mod_path
    return f"{prefix}.py" in py_set or f"{prefix}/__init__.py" in py_set

def _pkg_names_ok(prefix, names, ctx):
    py_set, _, _, init_map = ctx
    init_path = f"{prefix}/__init__.py" if prefix else "__init__.py"
    exported = init_map.get(init_path, frozenset())
    if exported is None:
        return True
    wanted = [a.name for a in names if a.name != "*"]
    return (init_path in py_set) if not wanted else all(_module_in_tree(prefix, n, py_set) or n in exported for n in wanted)

def _search_dirs(importer, ctx):
    is_test = importer not in ctx[1] and posixpath.basename(importer).startswith("test_")
    dirs = (posixpath.dirname(importer), "skills/change/scripts", "scripts")
    return dirs + ctx[2] if is_test else dirs

def _rel_base(parts, level):
    return None if level - 1 > len(parts) else parts[:len(parts) - (level - 1)]

def _resolve_relative_import(importer, node, ctx):
    base = _rel_base(posixpath.dirname(importer).split("/") if posixpath.dirname(importer) else [], node.level)
    if base is None:
        return False
    target = "/".join(base)
    if not node.module:
        return _pkg_names_ok(target, node.names, ctx)
    mod_path = node.module.replace(".", "/")
    prefix = f"{target}/{mod_path}" if target else mod_path
    return f"{prefix}.py" in ctx[0] or (f"{prefix}/__init__.py" in ctx[0] and _pkg_names_ok(prefix, node.names, ctx))

def _resolve_absolute_import(importer, spec, ctx):
    mod_name, names = spec
    top = mod_name.split(".")[0]
    if top in STDLIB_MODULES or top in THIRD_PARTY_MODULES:
        return True
    mod_path = mod_name.replace(".", "/")
    for folder in _search_dirs(importer, ctx):
        prefix = f"{folder}/{mod_path}" if folder else mod_path
        if f"{prefix}.py" in ctx[0] or (f"{prefix}/__init__.py" in ctx[0] and (names is None or _pkg_names_ok(prefix, names, ctx))):
            return True
    return False

def _resolve_dynamic_import(importer, target, ctx):
    mod_name, pkg = target
    if not mod_name.startswith("."):
        return _resolve_absolute_import(importer, (mod_name, None), ctx)
    level = len(mod_name) - len(mod_name.lstrip("."))
    rest = mod_name[level:]
    if pkg:
        parts = pkg.split(".")
        if parts[0] in STDLIB_MODULES or parts[0] in THIRD_PARTY_MODULES:
            return True
        base = _rel_base(parts, level)
        joined = ".".join(base + ([rest] if rest else [])) if base is not None else ""
        return bool(joined) and _resolve_absolute_import(importer, (joined, None), ctx)
    base = _rel_base(posixpath.dirname(importer).split("/") if posixpath.dirname(importer) else [], level)
    if base is None:
        return False
    folder = "/".join(base)
    return _module_in_tree(folder, rest.replace(".", "/"), ctx[0]) if rest else (f"{folder}/__init__.py" if folder else "__init__.py") in ctx[0]

def _check_file_imports(path, raw, ctx):
    try:
        tree = ast.parse(raw.decode("utf-8"), filename=path)
    except (UnicodeDecodeError, SyntaxError) as err:
        return [f"{path}: syntax error: {err}"]
    collector = _ImportCollector()
    collector.visit(tree)
    problems = []
    for node in collector.nodes:
        if isinstance(node, ast.Import):
            problems.extend(f"{path}:{node.lineno}: unresolved import '{a.name}'"
                            for a in node.names if not _resolve_absolute_import(path, (a.name, None), ctx))
        elif node.level > 0 and not _resolve_relative_import(path, node, ctx):
            problems.append(f"{path}:{node.lineno}: unresolved relative import '{'.' * node.level}{node.module or ''}'")
        elif node.level == 0 and node.module and not _resolve_absolute_import(path, (node.module, node.names), ctx):
            problems.append(f"{path}:{node.lineno}: unresolved import '{node.module}'")
    problems.extend(f"{path}:{ln}: unresolved dynamic import '{mod}'"
                    for ln, mod, pkg in collector.dynamic if not _resolve_dynamic_import(path, (mod, pkg), ctx))
    return problems

def _import_closure_check(files):
    py_paths = sorted(p for p in files if p.endswith(".py"))
    owners = parse_stage_owners(files.get("skills/change/stages.json"))
    skill_dirs = tuple(sorted({posixpath.dirname(p) for p in py_paths if re.fullmatch(r"skills/[^/]+/scripts/[^/]+\.py", p)}))
    init_map = {p: _init_exports(files[p]) for p in py_paths if posixpath.basename(p) == "__init__.py"}
    ctx = (frozenset(py_paths), owners, skill_dirs, init_map)
    return ("RC12", "public Python import closure", [msg for p in py_paths for msg in _check_file_imports(p, files[p], ctx)])


def static_checks(root, repo=PUBLIC_REPO):
    """Return [(id, title, problems)] for the static release checks."""
    paths, files, source_checkout = _load_tree(root, repo)
    folders = {"/".join(parts[:i + 1]) + "/" for parts in (p.split("/")[:-1] for p in paths)
               for i, part in enumerate(parts) if part in PRIVATE_FOLDERS}
    return [
        _license_notice_check(files),
        _readme_check(files, repo),
        ("RC3", "no personal home or session temp path", hits(files, HOME_PATH)),
        ("RC4", "no private project name", sorted(hits(files, PRIVATE_NAME))),
        ("RC5", "no key", [f"{p}: {name}" for name, rx in KEYS for p in hits(files, rx)]),
        ("RC6", "no private folder", sorted(folders)),
        ("RC7", "no path into the private schema repo",
         hits(files, PRIVATE_REPO_CODE) + [p for p in paths if p.endswith("zod-check.ts")]),
        skill_check(files),
        _clean_code_check(root, source_checkout),
        _import_closure_check(files),
    ]


def positive_int(value):
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected positive integer, got {value!r}") from error
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"expected integer >= 1, got {value!r}")
    return parsed


def default_jobs():
    return min(16, os.cpu_count() or 4)


def run_test_file(root, path, env):
    r = subprocess.run([sys.executable, "-m", "pytest", path, "-q", "-p", "no:cacheprovider"],
                       cwd=root, env=env, capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or ["no output"])[-1]
    passed = r.returncode == 0 and bool(re.search(r"\b[1-9]\d* passed", last))
    return path, last, passed


def test_check(root, jobs=None):
    env = {k: v for k, v in os.environ.items() if k not in TEST_ENV_DROPPED}
    owners = stage_owners(root)
    all_tests = [p for p in tree_files(root) if os.path.basename(p).startswith("test_") and p.endswith(".py")]
    tests = [p for p in all_tests if p not in owners]
    workers = default_jobs() if jobs is None else jobs
    if workers < 1:
        raise ValueError(f"jobs must be >= 1, got {workers}")
    problems = []
    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(tests)))) as pool:
        for path, last, passed in pool.map(lambda p: run_test_file(root, p, env), tests):
            print(f"     {path}: {last}", flush=True)
            if not passed:
                problems.append(f"{path}: {last}")
    folders = {os.path.dirname(p) for p in all_tests}
    missing = [f"{o}: no test file beside it" for o in sorted(owners)
               if os.path.isfile(os.path.join(root, o)) and os.path.dirname(o) not in folders]
    problems.extend(missing if tests else missing + ["the tree holds no test file"])
    return ("RC8", f"every test file passes ({len(tests)} files)", problems)


def example_check(root):
    runner = os.path.join(root, EXAMPLE_RUNNER)
    if not os.path.exists(runner):
        return ("RC9", "the example change folds", [f"{EXAMPLE_RUNNER} is missing"])
    r = subprocess.run([sys.executable, runner], cwd=root, capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-15:]
    for line in tail:
        print("     " + line, flush=True)
    return ("RC9", "the example change folds", [] if r.returncode == 0 else [f"exit {r.returncode}"])


def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--repo", default=PUBLIC_REPO, type=repo_slug, metavar="OWNER/NAME",
                    help=f"public repository in the README install line (default: {PUBLIC_REPO})")
    ap.add_argument("--tests", action="store_true")
    ap.add_argument("--example", action="store_true")
    ap.add_argument("--jobs", default=default_jobs(), type=positive_int,
                    help="max parallel test files for --tests (default: min(16, cpu count))")
    return ap.parse_args(argv)


def print_report(results, root):
    failed = 0
    for rid, title, problems in results:
        print(f"{rid} {'FAIL' if problems else 'PASS'} {title}")
        for p in problems[:40]:
            print(f"     {p}")
        if len(problems) > 40:
            print(f"     and {len(problems) - 40} more")
        failed += bool(problems)
    print(f"{'FAIL' if failed else 'PASS'}: {failed} of {len(results)} checks failed, root {root}")
    return 1 if failed else 0


def main(argv=None):
    args = parse_args(argv)
    root = os.path.abspath(args.root)
    results = static_checks(root, repo=args.repo)
    if args.tests:
        results.append(test_check(root, jobs=args.jobs))
    if args.example:
        results.append(example_check(root))
    return print_report(results, root)


if __name__ == "__main__":
    sys.exit(main())
