#!/usr/bin/env python3
"""Ask which diagram viewer you want and whether the project is new or existing, then save the answers.

  python3 scripts/onboard.py [--project DIR]
  python3 scripts/onboard.py --viewer openflowkit --mode new [--project DIR] [--yes]
  python3 scripts/onboard.py --viewer custom --custom-command "my-tool" --mode existing

It writes plans/system-design/prd-settings.json in the current folder, or in --project, and prints the next step.
With --viewer and --mode both given it asks nothing. With no terminal and a missing answer it exits 2
and names the missing flags. It asks before it replaces an existing settings file, unless --yes is set.
Exit 0 on success, 1 when it leaves an existing file as it was, 2 when an answer is missing or not valid.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

SETTINGS_PATH = os.path.join("plans", "system-design", "prd-settings.json")

VIEWERS = [
    ("openflowkit", "OpenFlowKit canvas at app.openflowkit.com (default)"),
    ("mermaid", "a .mmd file"),
    ("plantuml", "a .puml file"),
    ("drawio", "a .drawio file"),
    ("excalidraw", "a .excalidraw file"),
    ("custom", "your own command"),
    ("none", "no drawings"),
]
MODES = [
    ("new", "building a new project from scratch"),
    ("existing", "learning an existing project"),
]
DEFAULT_VIEWER = "openflowkit"
CUSTOM_RULE = "The command must accept the neutral graph JSON on stdin and write the file named by its first argument."


class Stop(Exception):
    """The run ends with this message and exit code."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def ask(stdin, stdout, prompt):
    stdout.write(prompt)
    stdout.flush()
    line = stdin.readline()
    if line == "":
        raise Stop("\nNo answer, so nothing was written.", 1)
    return line.strip()


def choose(stdin, stdout, question, options, default=None):
    """Print the options, read an answer by number or name, and ask again until it is one of them."""
    stdout.write(f"\n{question}\n")
    for i, (key, text) in enumerate(options, 1):
        stdout.write(f"  {i}. {key} - {text}\n")
    names = [key for key, _ in options]
    hint = f"Enter for {default}" if default else "type a number or a name"
    while True:
        answer = ask(stdin, stdout, f"Your choice ({hint}): ").lower()
        if not answer and default:
            return default
        if answer in names:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            return names[int(answer) - 1]
        stdout.write(f"Not one of: {', '.join(names)}.\n")


def ask_command(stdin, stdout):
    stdout.write(f"\n{CUSTOM_RULE}\n")
    while True:
        command = ask(stdin, stdout, "Your command: ")
        if command:
            return command
        stdout.write("A custom viewer needs a command.\n")


def settings_path(project):
    return os.path.normpath(os.path.join(project, SETTINGS_PATH))


def confirm_overwrite(stdin, stdout, path):
    try:
        with open(path) as f:
            old = json.load(f)
        held = f"viewer {old.get('viewer')}, mode {old.get('mode')}"
    except (OSError, ValueError, AttributeError):
        held = "text that is not settings"
    answer = ask(stdin, stdout, f"\n{path} already holds {held}. Replace it? [y/N] ").lower()
    return answer in ("y", "yes")


def notes(viewer):
    """The lines that tell the user what the chosen viewer needs."""
    if viewer == "openflowkit":
        if shutil.which("npx"):
            return ["npx found: drawings use the OpenFlowKit command line."]
        return ["npx not found. Drawings still work, through the built-in converter, and you open the canvas file at app.openflowkit.com."]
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


def run(args, stdin, stdout):
    if not os.path.isdir(args.project):
        raise Stop(f"{args.project} is not a folder.", 2)
    if args.custom_command is not None and args.viewer not in (None, "custom"):
        raise Stop("--custom-command goes only with --viewer custom.", 2)
    viewer, mode, command = args.viewer, args.mode, args.custom_command
    if viewer == "custom" and not command:
        raise Stop("--viewer custom needs --custom-command.", 2)
    tty = stdin.isatty()
    if not tty:
        missing = [flag for flag, value in (("--viewer", viewer), ("--mode", mode)) if not value]
        if missing:
            raise Stop(f"No terminal to ask in. Missing: {', '.join(missing)}.", 2)
    if not viewer:
        viewer = choose(stdin, stdout, "Which diagram viewer do you want?", VIEWERS, DEFAULT_VIEWER)
    if viewer == "custom" and not command:
        command = ask_command(stdin, stdout)
    if viewer != "custom":
        command = None
    if not mode:
        mode = choose(stdin, stdout, "Are you building a new project from scratch, or learning an existing project?", MODES)

    path = settings_path(args.project)
    if os.path.exists(path) and not args.yes:
        if not tty:
            raise Stop(f"{path} exists. Run again with --yes to replace it.", 1)
        if not confirm_overwrite(stdin, stdout, path):
            raise Stop(f"Left {path} as it was.", 1)
    settings = {"version": 1, "viewer": viewer, "mode": mode, "custom_command": command}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomically(path, json.dumps(settings) + "\n")

    stdout.write(f"\nSaved {path}\n")
    for line in notes(viewer) + [""] + next_steps(mode):
        stdout.write(line + "\n")


def main(argv=None, stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        run(args, stdin, stdout)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return stop.code
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
