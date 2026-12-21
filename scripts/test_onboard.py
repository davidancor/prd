"""Exercise the terminal onboarding: the flag run, the questions, the refusals and the settings file."""
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("onboard.py")
spec = importlib.util.spec_from_file_location("onboard", SCRIPT)
onboard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(onboard)

SETTINGS = Path("plans") / "system-design" / "prd-settings.json"


class Terminal(io.StringIO):
    """Piped answers that the script treats as a terminal."""

    def isatty(self):
        return True


class OnboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.file = self.root / SETTINGS

    def flags(self, *args):
        """A run with no terminal, as in a script or a pipe."""
        return subprocess.run([sys.executable, str(SCRIPT), "--project", str(self.root), *args],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def asked(self, answers, *args):
        """A run at a terminal, with the answers typed in. Returns (exit code, what it printed)."""
        out = io.StringIO()
        code = onboard.main(["--project", str(self.root), *args], stdin=Terminal(answers), stdout=out)
        return code, out.getvalue()

    def test_flag_run_writes_the_exact_json_and_asks_nothing(self):
        r = self.flags("--viewer", "mermaid", "--mode", "existing")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.file.read_text(), '{"version": 1, "viewer": "mermaid", "mode": "existing", "custom_command": null}\n')
        self.assertNotIn("Your choice", r.stdout)

    def test_flag_run_with_a_custom_command_keeps_it(self):
        r = self.flags("--viewer", "custom", "--mode", "new", "--custom-command", "my-tool --fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.file.read_text()),
                         {"version": 1, "viewer": "custom", "mode": "new", "custom_command": "my-tool --fast"})
        self.assertIn("neutral graph JSON on stdin", r.stdout)

    def test_enter_picks_openflowkit_and_the_mode_answer_is_kept(self):
        code, out = self.asked("\nnew\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.file.read_text(), '{"version": 1, "viewer": "openflowkit", "mode": "new", "custom_command": null}\n')

    def test_an_answer_by_number_or_by_name_and_a_bad_answer_is_asked_again(self):
        code, out = self.asked("9\nplantuml\nlater\n2\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(self.file.read_text()), {"version": 1, "viewer": "plantuml", "mode": "existing", "custom_command": None})
        self.assertIn("Not one of:", out)

    def test_the_questions_list_the_viewers_in_order_with_the_file_each_opens(self):
        _, out = self.asked("\nnew\n")
        at = [out.index(f"{i}. {name}") for i, name in enumerate(["openflowkit", "mermaid", "plantuml", "drawio", "excalidraw", "custom", "none"], 1)]
        self.assertEqual(at, sorted(at))
        for text in ["app.openflowkit.com", ".mmd", ".puml", ".drawio", ".excalidraw", "your own command", "no drawings"]:
            self.assertIn(text, out)

    def test_a_custom_choice_asks_for_the_command(self):
        code, out = self.asked("custom\n\nmy-tool\nnew\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(self.file.read_text())["custom_command"], "my-tool")
        self.assertIn("A custom viewer needs a command.", out)

    def test_the_last_lines_name_the_next_step_for_each_mode(self):
        _, new = self.asked("\nnew\n")
        self.assertIn("run context-diagram and describe the idea", new)
        self.assertIn("/prd:context-diagram", new)
        self.assertIn("$context-diagram", new)
        self.file.unlink()
        _, existing = self.asked("\nexisting\n")
        for text in [".env.example", ".mcp.json", "/prd:use-case-brainstorm", "$use-case-brainstorm", "existing user stories and routes"]:
            self.assertIn(text, existing)

    def test_the_openflowkit_check_says_whether_npx_was_found(self):
        original = onboard.shutil.which
        self.addCleanup(setattr, onboard.shutil, "which", original)
        onboard.shutil.which = lambda name: "/bin/npx"
        self.assertIn("npx found", self.asked("\nnew\n")[1])
        self.file.unlink()
        onboard.shutil.which = lambda name: None
        self.assertIn("built-in converter", self.asked("\nnew\n")[1])

    def test_an_existing_file_is_refused_without_yes_and_replaced_with_it(self):
        self.assertEqual(self.flags("--viewer", "mermaid", "--mode", "new").returncode, 0)
        before = self.file.read_text()
        r = self.flags("--viewer", "drawio", "--mode", "new")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--yes", r.stderr)
        self.assertEqual(self.file.read_text(), before)
        r = self.flags("--viewer", "drawio", "--mode", "new", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.file.read_text())["viewer"], "drawio")

    def test_at_a_terminal_an_existing_file_is_replaced_only_on_yes(self):
        self.flags("--viewer", "mermaid", "--mode", "new")
        before = self.file.read_text()
        code, out = self.asked("n\n", "--viewer", "none", "--mode", "new")
        self.assertEqual(code, 1)
        self.assertEqual(self.file.read_text(), before)
        self.assertIn("viewer mermaid, mode new", out)
        code, _ = self.asked("y\n", "--viewer", "none", "--mode", "new")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.file.read_text())["viewer"], "none")

    def test_a_failed_replacement_leaves_the_old_settings_readable_and_no_temporary_file(self):
        self.flags("--viewer", "mermaid", "--mode", "new")
        before = self.file.read_text()
        original = onboard.json.dumps

        def interrupted(*args, **kwargs):
            raise OSError("write interrupted")

        self.addCleanup(setattr, onboard.json, "dumps", original)
        onboard.json.dumps = interrupted
        with self.assertRaises(OSError):
            self.asked("", "--viewer", "drawio", "--mode", "new", "--yes")
        self.assertEqual(self.file.read_text(), before)
        self.assertEqual(sorted(p.name for p in self.file.parent.iterdir()), [self.file.name])

    def test_each_entry_skill_tells_the_agent_to_run_onboarding_when_settings_are_missing(self):
        skills = SCRIPT.parent.parent / "skills"
        for name in ["context-diagram", "use-case-brainstorm", "change"]:
            text = (skills / name / "SKILL.md").read_text()
            for literal in ["plans/system-design/prd-settings.json", "scripts/onboard.py", "--viewer", "--mode"]:
                with self.subTest(skill=name, literal=literal):
                    self.assertIn(literal, text)

    def test_a_missing_flag_with_no_terminal_exits_2_and_names_it(self):
        r = self.flags("--viewer", "mermaid")
        self.assertEqual((r.returncode, "--mode" in r.stderr, "--viewer" in r.stderr), (2, True, False))
        r = self.flags()
        self.assertEqual(r.returncode, 2)
        self.assertIn("--viewer, --mode", r.stderr)
        self.assertFalse(self.file.exists())

    def test_an_unknown_viewer_is_refused(self):
        r = self.flags("--viewer", "visio", "--mode", "new")
        self.assertEqual(r.returncode, 2)
        self.assertIn("visio", r.stderr)
        self.assertFalse(self.file.exists())

    def test_a_custom_viewer_with_no_command_is_refused(self):
        r = self.flags("--viewer", "custom", "--mode", "new")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--custom-command", r.stderr)
        self.assertFalse(self.file.exists())

    def test_a_custom_flag_with_no_command_is_refused_even_at_a_terminal(self):
        code, _ = self.asked("my-tool\n", "--viewer", "custom", "--mode", "new")
        self.assertEqual(code, 2)
        self.assertFalse(self.file.exists())

    def test_a_command_with_another_viewer_is_refused(self):
        r = self.flags("--viewer", "mermaid", "--mode", "new", "--custom-command", "my-tool")
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.file.exists())

    def test_a_project_folder_that_does_not_exist_is_refused(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--project", str(self.root / "absent"), "--viewer", "none", "--mode", "new"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.root / "absent").exists())

    def test_the_default_project_is_the_current_folder(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--viewer", "excalidraw", "--mode", "new"],
                           cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.file.read_text())["viewer"], "excalidraw")


if __name__ == "__main__":
    unittest.main()
