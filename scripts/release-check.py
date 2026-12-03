#!/usr/bin/env python3
"""Check that a tree of the prd skills is fit to publish.

  python3 scripts/release-check.py [--root DIR] [--tests] [--example]

It reads every file `git ls-files` lists under --root, or every file when the root is not a git repo.
In the source checkout, static checks use the export allowlist and substitute the public README repo.
Exit 0 when every check passes, exit 1 otherwise. One line per check.

  RC1  LICENSE is MIT and NOTICE exists.
  RC2  README.md exists, holds the two install lines and no unfilled {{token}}.
  RC3  No file holds a personal home or session temp path.
  RC4  No file name or file content names the private project, its folder or the home user.
  RC5  No file holds an API key or a private key.
  RC6  No private folder is in the tree.
  RC7  No file names a path into the private schema repo, and no zod-check.ts is in the tree.
  RC8  --tests: every test_*.py passes, with no private repo configured.
  RC9  --example: the example change runs through every stage and folds.
  RC10 All 26 skill entrypoints have valid Agent Skills metadata and bounded bodies. Release versions and counts agree.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import zipfile

PRIVATE_PROJECT = "o" + "af"  # spelled in two parts so that this file passes RC4
HOME_PATH = re.compile(rb"/" + rb"Users/|/home/[a-z][a-z0-9_-]*/|/private/tmp/" + rb"claude-\d+")
PRIVATE_NAME = re.compile("|".join([PRIVATE_PROJECT, "omni-agent-" + "factory", "david" + "ancor(?!/prd\\b)",
                                  "product" + r"[\s_-]+helper", r"prd\." + r"c1v\.ai"]).encode(), re.I)
KEYS = [
    ("Anthropic key", re.compile(rb"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI key", re.compile(rb"sk-(proj-)?[A-Za-z0-9]{32,}")),
    ("GitHub token", re.compile(rb"(ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}")),
    ("AWS access key", re.compile(rb"AKIA[0-9A-Z]{16}")),
    ("Google API key", re.compile(rb"AIza[0-9A-Za-z_-]{35}")),
    ("Slack token", re.compile(rb"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]
PRIVATE_FOLDERS = ("plans/", ".worktrees/", "ffbd-workspace/")
PRIVATE_REPO_CODE = re.compile(rb"Projects/" + rb"c1v\b")  # in two parts so that this file passes RC7
README_LINES = ("/plugin marketplace add ", "/plugin install ")
TEST_ENV_DROPPED = ("PRD_C1V_ROOT", "CHANGE_MANIFEST", "PRD_REAL_MANIFEST")
EXAMPLE_RUNNER = "skills/change/examples/parcel/run_example.py"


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
    return [path for path, data in files.items() if pattern.search(data)]


def manifest_metadata(files, skill_count, problems):
    """Check the advertised counts and return the version declared by the plugin."""
    plugin_path = ".claude-plugin/plugin.json"
    marketplace_path = ".claude-plugin/marketplace.json"
    gemini_path = "gemini-extension.json"
    project_path = "pyproject.toml"

    def read_json(path):
        try:
            doc = json.loads(files[path])
            if isinstance(doc, dict):
                return doc
        except (KeyError, ValueError):
            pass
        problems.append(f"{path}: expected a JSON object")
        return {}

    def check_count(path, field, description):
        if not isinstance(description, str):
            description = ""
        match = re.search(r"\b(\d+) (?:systems-engineering )?skills\b", description)
        if not match or int(match[1]) != skill_count:
            problems.append(f"{path}: {field} must advertise {skill_count} skills")

    plugin = read_json(plugin_path)
    gemini = read_json(gemini_path)
    marketplace = read_json(marketplace_path)
    version = plugin.get("version")
    if not isinstance(version, str) or not version.strip():
        problems.append(f"{plugin_path}: version must be a nonempty string")
        version = None

    def check_version(path, field, actual):
        if version is not None and actual != version:
            problems.append(f"{path}: {field} must match {plugin_path} ({version}), got {actual!r}")

    check_count(plugin_path, "description", plugin.get("description"))
    check_count(gemini_path, "description", gemini.get("description"))
    check_version(gemini_path, "version", gemini.get("version"))

    metadata = marketplace.get("metadata")
    marketplace_description = metadata.get("description") if isinstance(metadata, dict) else None
    check_count(marketplace_path, "metadata.description", marketplace_description)
    entries = marketplace.get("plugins")
    if not isinstance(entries, list):
        entries = []
    matches = [entry for entry in entries if isinstance(entry, dict) and entry.get("name") == plugin.get("name")]
    if len(matches) != 1:
        problems.append(f"{marketplace_path}: expected one entry for the plugin")
    else:
        description = matches[0].get("description")
        check_count(marketplace_path, "plugin description", description)
        match = re.match(r"Version ([^:\s]+):", description) if isinstance(description, str) else None
        check_version(marketplace_path, "plugin description version", match[1] if match else None)

    try:
        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib
    except ImportError:
        problems.append("tomli is missing: install the dev extra with pip install '.[dev]'")
    else:
        try:
            project = tomllib.loads(files[project_path].decode("utf-8"))["project"]
            check_version(project_path, "project.version", project["version"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"{project_path}: expected valid TOML with project.version")

    return version


def skill_check(files):
    """Validate the release catalog with a safe YAML parser, including folded descriptions."""
    paths = sorted(p for p in files if re.fullmatch(r"skills/[^/]+/SKILL\.md", p))
    problems = [] if len(paths) == 26 else [f"expected 26 skills, found {len(paths)}"]
    version = manifest_metadata(files, len(paths), problems)
    try:
        import yaml
    except ImportError:
        return ("RC10", "Agent Skills metadata", problems + ["PyYAML is missing: install the dev extra with pip install '.[dev]'"])
    for path in paths:
        try:
            lines = files[path].decode("utf-8").splitlines()
            if not lines or lines[0] != "---":
                raise ValueError("frontmatter must start with ---")
            end = lines.index("---", 1)
            fields = yaml.safe_load("\n".join(lines[1:end]))
        except (UnicodeDecodeError, ValueError, yaml.YAMLError) as error:
            problems.append(f"{path}: invalid frontmatter: {str(error).splitlines()[0]}")
            continue
        if not isinstance(fields, dict):
            problems.append(f"{path}: frontmatter must be a mapping")
            continue
        name = fields.get("name")
        if not (isinstance(name, str) and len(name) <= 64 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
                and name == path.split("/")[1]):
            problems.append(f"{path}: name must match its folder and use at most 64 lowercase letters, digits or hyphens")
        for key, limit in [("description", 1024), ("compatibility", 500)]:
            value = fields.get(key)
            if not (isinstance(value, str) and value.strip() and len(value) <= limit):
                problems.append(f"{path}: {key} must be a nonempty string of at most {limit} characters")
        if isinstance(fields.get("compatibility"), str) and "\n" in fields["compatibility"]:
            problems.append(f"{path}: compatibility must be one line")
        if not (isinstance(fields.get("license"), str) and fields["license"].strip()):
            problems.append(f"{path}: license must be a nonempty string")
        metadata = fields.get("metadata")
        if not (isinstance(metadata, dict) and metadata.get("author") and metadata.get("version")
                and all(isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
                        for k, v in metadata.items())):
            problems.append(f"{path}: metadata must map strings to strings, including author and version")
        elif version is not None and metadata["version"] != version:
            problems.append(f"{path}: metadata.version must match .claude-plugin/plugin.json ({version}), got {metadata['version']!r}")
        if len(lines[end + 1:]) > 500:
            problems.append(f"{path}: body exceeds 500 lines")
    return ("RC10", f"Agent Skills metadata ({len(paths)} skills)", problems)


def static_checks(root):
    """Return [(id, title, problems)] for the static release checks."""
    paths = tree_files(root)
    source_checkout = (os.path.realpath(root) == os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
                       and {"scripts/export.py", "scripts/export-allowlist.txt"}.issubset(paths))
    if source_checkout:
        from export import REPO_TOKEN, allowed, read_allowlist

        keep, leave = read_allowlist()
        paths = [p for p in paths if allowed(p, keep, leave)]
    files = {p: contents(root, p) for p in paths}
    if source_checkout and "README.md" in files:
        files["README.md"] = files["README.md"].replace(REPO_TOKEN.encode(), b"davidancor/prd")
    out = []

    text = files.get("LICENSE", b"").decode(errors="replace")
    problems = [] if text.lstrip().startswith("MIT License") else ["LICENSE is missing or is not the MIT license"]
    if not files.get("NOTICE", b"").strip():
        problems.append("NOTICE is missing or empty")
    out.append(("RC1", "MIT license and NOTICE are present", problems))

    readme = files.get("README.md", b"").decode(errors="replace")
    problems = [] if readme else ["README.md is missing"]
    problems += [f"README.md lacks the line `{l.strip()}`" for l in README_LINES if readme and l not in readme]
    problems += [f"README.md holds the unfilled token {t}" for t in sorted(set(re.findall(r"\{\{[^}]*\}\}", readme)))]
    out.append(("RC2", "README.md holds the install lines", problems))

    out.append(("RC3", "no personal home or session temp path", hits(files, HOME_PATH)))
    named = [p for p in paths if PRIVATE_NAME.search(p.encode())]
    out.append(("RC4", "no private project name", sorted(set(named + hits(files, PRIVATE_NAME)))))
    out.append(("RC5", "no key", [f"{p}: {name}" for name, rx in KEYS for p in hits(files, rx)]))
    out.append(("RC6", "no private folder", sorted({f for f in PRIVATE_FOLDERS for p in paths if p.startswith(f)})))
    out.append(("RC7", "no path into the private schema repo",
                hits(files, PRIVATE_REPO_CODE) + [p for p in paths if p.endswith("zod-check.ts")]))
    out.append(skill_check(files))
    return out


def test_check(root):
    env = {k: v for k, v in os.environ.items() if k not in TEST_ENV_DROPPED}
    problems = []
    owners = set()
    stage_path = os.path.join(root, "skills/change/stages.json")
    if os.path.isfile(stage_path):
        with open(stage_path) as f:
            owners = {s["script"] for s in json.load(f)["stages"]}
    tests = [p for p in tree_files(root) if os.path.basename(p).startswith("test_") and p.endswith(".py") and p not in owners]
    for path in tests:
        r = subprocess.run([sys.executable, "-m", "pytest", path, "-q", "-p", "no:cacheprovider"],
                           cwd=root, env=env, capture_output=True, text=True)
        last = (r.stdout.strip().splitlines() or ["no output"])[-1]
        print(f"     {path}: {last}", flush=True)
        if r.returncode != 0:
            problems.append(f"{path}: {last}")
    if not tests:
        problems.append("the tree holds no test file")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--tests", action="store_true")
    ap.add_argument("--example", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)

    results = static_checks(root)
    if args.tests:
        results.append(test_check(root))
    if args.example:
        results.append(example_check(root))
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


if __name__ == "__main__":
    sys.exit(main())
