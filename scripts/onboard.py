#!/usr/bin/env python3
"""Ask which diagram viewer you want and whether the project is new or existing, then save the answers.

  python3 scripts/onboard.py [--project DIR]
  python3 scripts/onboard.py --viewer openflowkit --mode new [--project DIR] [--yes]
  python3 scripts/onboard.py --viewer custom --custom-command "my-tool" --mode existing
  python3 scripts/onboard.py --doctor [--project DIR]

It writes plans/system-design/prd-settings.json in the current folder, or in --project (reusing an
existing settings file found in an ancestor up to the enclosing .git boundary), and prints the next step.
With --viewer and --mode both given it asks nothing. With no terminal and a missing answer it exits 2
and names the missing flags. It asks before it replaces an existing settings file, unless --yes is set.
With --doctor it inspects Python, required packages, settings discovery and viewer prerequisites.
Exit 0 on success, 1 when it leaves an existing file as it was or --doctor finds missing prerequisites,
2 when an answer is missing or not valid.
"""
import argparse
from dataclasses import dataclass
import importlib.util
import json
import os
import shlex
import shutil
import sys
import tempfile

SETTINGS_PATH = os.path.join("plans", "system-design", "prd-settings.json")
MIN_PYTHON = (3, 10)
REQUIRED_PACKAGES = ("jsonschema", "openpyxl")

VIEWERS = (
    ("openflowkit", "OpenFlowKit canvas at app.openflowkit.com (default)"),
    ("mermaid", "a .mmd file"),
    ("plantuml", "a .puml file"),
    ("drawio", "a .drawio file"),
    ("excalidraw", "a .excalidraw file"),
    ("custom", "your own command"),
    ("none", "no drawings"),
)
MODES = (
    ("new", "building a new project from scratch"),
    ("existing", "learning an existing project"),
)
DEFAULT_VIEWER = "openflowkit"
CUSTOM_RULE = "The command must accept the neutral graph JSON on stdin and write the file named by its first argument."
PROMO_HINT = (
    "Tip: Want hosted multi-stage synthesis with PowerPoint and Excel export? "
    "Try https://c1v.ai (set PRD_NO_PROMO=1 to hide).\n"
)


@dataclass(frozen=True)
class TerminalIO:
    stdin: object
    stdout: object


@dataclass(frozen=True)
class ChoicePrompt:
    question: str
    options: tuple
    default: object = None


@dataclass(frozen=True)
class RuntimeStatus:
    python_version: tuple
    python_ok: bool
    packages: tuple

    @property
    def missing(self):
        return tuple(name for name, installed in self.packages if not installed)

    @property
    def healthy(self):
        return self.python_ok and not self.missing


class Stop(Exception):
    """The run ends with this message and exit code."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def check_runtime():
    """Inspect Python version (>= 3.10) and required runtime packages."""
    version = tuple(sys.version_info[:3])
    packages = tuple((name, importlib.util.find_spec(name) is not None) for name in REQUIRED_PACKAGES)
    return RuntimeStatus(version, version >= MIN_PYTHON, packages)


def _setup_lines(status):
    lines = []
    if not status.python_ok:
        found = ".".join(str(part) for part in status.python_version)
        lines.append(f"Python >= 3.10 is required (found {found}). Install Python 3.10+ and set PRD_PYTHON.")
    if status.missing:
        missing = ", ".join(status.missing)
        lines.extend([
            f"Missing Python package(s): {missing}.",
            "Install into a virtual environment and point stage scripts at it:",
            "  python3 -m venv .venv && .venv/bin/python -m pip install ./prd-skills",
            "  # or: .venv/bin/python -m pip install jsonschema openpyxl",
            '  export PRD_PYTHON="$PWD/.venv/bin/python"',
        ])
    return lines


def find_settings(project):
    """Return the nearest prd-settings.json from project up to the enclosing .git boundary, or None."""
    here = os.path.abspath(project)
    while True:
        candidate = os.path.join(here, SETTINGS_PATH)
        if os.path.isfile(candidate):
            return candidate
        if os.path.exists(os.path.join(here, ".git")):
            return None
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def _target_settings_path(project):
    local = settings_path(project)
    found = find_settings(project)
    if found is None or found == os.path.abspath(local):
        return local
    return found


def _read_settings_file(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _custom_viewer_line(command):
    if not isinstance(command, str) or not command.strip():
        return "Viewer: custom (missing custom_command)"
    try:
        parts = shlex.split(command)
    except ValueError:
        return "Viewer: custom (unparseable custom_command)"
    exe = parts[0]
    state = "found" if shutil.which(exe) else "not found on PATH"
    return f"Viewer: custom ({exe} {state})"


def _viewer_prereq_line(viewer, command):
    if viewer == "openflowkit":
        if shutil.which("npx"):
            return "Viewer: openflowkit (npx found; OpenFlowKit CLI available)"
        return "Viewer: openflowkit (npx not found; built-in Python converter will be used)"
    if viewer == "custom":
        return _custom_viewer_line(command)
    if viewer == "none":
        return "Viewer: none (drawings skipped)"
    return f"Viewer: {viewer} (native Python writer, no external tool required)"


def _settings_doctor_info(project):
    found = find_settings(project)
    if not found:
        return "Settings: absent (searched up to .git boundary)", DEFAULT_VIEWER, None
    data = _read_settings_file(found)
    if data is None:
        return f"Settings: {found} (unreadable JSON)", DEFAULT_VIEWER, None
    viewer = data.get("viewer") or DEFAULT_VIEWER
    mode = data.get("mode") or "unset"
    return f"Settings: {found} (viewer={viewer}, mode={mode})", viewer, data.get("custom_command")


def _run_doctor(project, stdout):
    if not os.path.isdir(project):
        raise Stop(f"{project} is not a folder.", 2)
    status = check_runtime()
    ver = ".".join(str(part) for part in status.python_version)
    py_note = "ok" if status.python_ok else "requires >= 3.10"
    lines = [f"Python: {ver} ({py_note})"]
    lines.extend(f"{name}: {'installed' if ok else 'missing'}" for name, ok in status.packages)
    settings_line, viewer, command = _settings_doctor_info(project)
    lines.extend([settings_line, _viewer_prereq_line(viewer, command)])
    setup = _setup_lines(status)
    if setup:
        lines.extend(["", *setup])
    stdout.write("\n".join(lines) + "\n")
    return 0 if status.healthy else 1


def _maybe_print_promo(mode):
    if mode == "new" and sys.stderr.isatty() and not os.environ.get("PRD_NO_PROMO"):
        sys.stderr.write(PROMO_HINT)


def ask(io_stream, prompt):
    io_stream.stdout.write(prompt)
    io_stream.stdout.flush()
    line = io_stream.stdin.readline()
    if line == "":
        raise Stop("\nNo answer, so nothing was written.", 1)
    return line.strip()


def choose(io_stream, prompt):
    """Print the options, read an answer by number or name, and ask again until it is one of them."""
    io_stream.stdout.write(f"\n{prompt.question}\n")
    for i, (key, text) in enumerate(prompt.options, 1):
        io_stream.stdout.write(f"  {i}. {key} - {text}\n")
    names = [key for key, _ in prompt.options]
    hint = f"Enter for {prompt.default}" if prompt.default else "type a number or a name"
    while True:
        answer = ask(io_stream, f"Your choice ({hint}): ").lower()
        if not answer and prompt.default:
            return prompt.default
        if answer in names:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            return names[int(answer) - 1]
        io_stream.stdout.write(f"Not one of: {', '.join(names)}.\n")


def ask_command(io_stream):
    io_stream.stdout.write(f"\n{CUSTOM_RULE}\n")
    while True:
        command = ask(io_stream, "Your command: ")
        if command:
            return command
        io_stream.stdout.write("A custom viewer needs a command.\n")


def settings_path(project):
    return os.path.normpath(os.path.join(project, SETTINGS_PATH))


def confirm_overwrite(io_stream, path):
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        held = f"viewer {old.get('viewer')}, mode {old.get('mode')}"
    except (OSError, ValueError, AttributeError):
        held = "text that is not settings"
    answer = ask(io_stream, f"\n{path} already holds {held}. Replace it? [y/N] ").lower()
    return answer in ("y", "yes")


def notes(viewer):
    """The lines that tell the user what the chosen viewer needs."""
    if viewer == "openflowkit":
        if shutil.which("npx"):
            return ["npx found: drawings use the OpenFlowKit command line."]
        return [
            "npx not found. Drawings still work, through the built-in converter, "
            "and you open the canvas file at app.openflowkit.com."
        ]
    if viewer == "custom":
        return [CUSTOM_RULE]
    if viewer == "none":
        return ["Skip the draw command. If it runs anyway, it writes no viewer file."]
    ext = {"mermaid": ".mmd", "plantuml": ".puml", "drawio": ".drawio", "excalidraw": ".excalidraw"}[viewer]
    return [f"Each drawing writes a {ext} file next to its scene file. Open the {ext} file."]


def invoke(skill):
    return f"   Claude Code: /prd:{skill}    Codex: ${skill}"


def next_steps(mode):
    if mode == "new":
        lines = ["Next step: run context-diagram and describe the idea.", invoke("context-diagram")]
    else:
        lines = [
            "Next steps, inside the repo you want to learn:",
            "1. Run context-diagram. It reads routes, webhooks, SDK clients, .env.example and .mcp.json.",
            invoke("context-diagram"),
            "2. Run use-case-brainstorm. It reads existing user stories and routes.",
            invoke("use-case-brainstorm"),
        ]
    return lines + ["In Cursor and Gemini CLI, ask for the skill by its name."]


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--viewer", type=str.lower, choices=[k for k, _ in VIEWERS])
    ap.add_argument("--mode", type=str.lower, choices=[k for k, _ in MODES])
    ap.add_argument("--custom-command")
    ap.add_argument("--project", default=".", help="the project folder, default the current folder")
    ap.add_argument("--yes", action="store_true", help="replace an existing settings file without asking")
    ap.add_argument("--doctor", action="store_true", help="check Python, packages, settings and viewer setup")
    return ap


def write_atomically(path, text):
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".prd-settings-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise


def _validate_flags(args):
    if not os.path.isdir(args.project):
        raise Stop(f"{args.project} is not a folder.", 2)
    if args.custom_command is not None and args.viewer not in (None, "custom"):
        raise Stop("--custom-command goes only with --viewer custom.", 2)
    if args.viewer == "custom" and not args.custom_command:
        raise Stop("--viewer custom needs --custom-command.", 2)


def _resolve_answers(args, io_stream):
    viewer, mode, command = args.viewer, args.mode, args.custom_command
    if not io_stream.stdin.isatty():
        missing = [flag for flag, value in (("--viewer", viewer), ("--mode", mode)) if not value]
        if missing:
            raise Stop(f"No terminal to ask in. Missing: {', '.join(missing)}.", 2)
    if not viewer:
        viewer = choose(io_stream, ChoicePrompt("Which diagram viewer do you want?", VIEWERS, DEFAULT_VIEWER))
    if viewer == "custom" and not command:
        command = ask_command(io_stream)
    if viewer != "custom":
        command = None
    if not mode:
        question = "Are you building a new project from scratch, or learning an existing project?"
        mode = choose(io_stream, ChoicePrompt(question, MODES))
    return viewer, mode, command


def _confirm_and_write(args, io_stream, settings):
    path = _target_settings_path(args.project)
    if os.path.exists(path) and not args.yes:
        if not io_stream.stdin.isatty():
            raise Stop(f"{path} exists. Run again with --yes to replace it.", 1)
        if not confirm_overwrite(io_stream, path):
            raise Stop(f"Left {path} as it was.", 1)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomically(path, json.dumps(settings) + "\n")
    return path


def run(args, stdin, stdout):
    if args.doctor:
        return _run_doctor(args.project, stdout)
    _validate_flags(args)
    io_stream = TerminalIO(stdin, stdout)
    viewer, mode, command = _resolve_answers(args, io_stream)
    settings = {"version": 1, "viewer": viewer, "mode": mode, "custom_command": command}
    path = _confirm_and_write(args, io_stream, settings)
    stdout.write(f"\nSaved {path}\n")
    lines = notes(viewer) + [""] + next_steps(mode)
    setup = _setup_lines(check_runtime())
    if setup:
        lines = lines + [""] + setup
    for line in lines:
        stdout.write(line + "\n")
    _maybe_print_promo(mode)
    return 0


def main(argv=None, stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        return run(args, stdin, stdout)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return stop.code
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
