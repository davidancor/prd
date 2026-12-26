"""Exercise the terminal onboarding: the flag run, the questions, the refusals, --doctor and the settings file."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        self.assertEqual(
            self.file.read_text(),
            '{"version": 1, "viewer": "mermaid", "mode": "existing", "custom_command": null}\n',
        )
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
        self.assertEqual(
            self.file.read_text(),
            '{"version": 1, "viewer": "openflowkit", "mode": "new", "custom_command": null}\n',
        )

    def test_an_answer_by_number_or_by_name_and_a_bad_answer_is_asked_again(self):
        code, out = self.asked("9\nplantuml\nlater\n2\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(
            json.loads(self.file.read_text()),
            {"version": 1, "viewer": "plantuml", "mode": "existing", "custom_command": None},
        )
        self.assertIn("Not one of:", out)

    def test_the_questions_list_the_viewers_in_order_with_the_file_each_opens(self):
        _, out = self.asked("\nnew\n")
        viewers = ["openflowkit", "mermaid", "plantuml", "drawio", "excalidraw", "custom", "none"]
        at = [out.index(f"{i}. {name}") for i, name in enumerate(viewers, 1)]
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
        expected = [
            ".env.example", ".mcp.json", "/prd:use-case-brainstorm",
            "$use-case-brainstorm", "existing user stories and routes",
        ]
        for text in expected:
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
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--project", str(self.root / "absent"), "--viewer", "none", "--mode", "new"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.root / "absent").exists())

    def test_the_default_project_is_the_current_folder(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--viewer", "excalidraw", "--mode", "new"],
                           cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.file.read_text())["viewer"], "excalidraw")

    def test_doctor_healthy_run_reports_environment_without_writing_settings(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text('{"version": 1, "viewer": "mermaid", "mode": "existing", "custom_command": null}\n')
        out = io.StringIO()
        with mock.patch.object(onboard.importlib.util, "find_spec", return_value=object()):
            code = onboard.main(["--doctor", "--project", str(self.root)], stdin=io.StringIO(), stdout=out)
        text = out.getvalue()
        self.assertEqual(code, 0, text)
        for token in ("Python:", "(ok)", "jsonschema: installed", "openpyxl: installed",
                      str(self.file), "viewer=mermaid, mode=existing", "native Python writer"):
            self.assertIn(token, text)

    def test_doctor_missing_packages_exits_1_and_prints_venv_and_prd_python_setup(self):
        out = io.StringIO()
        with mock.patch.object(onboard.importlib.util, "find_spec",
                               side_effect=lambda name: None if name == "openpyxl" else object()):
            code = onboard.main(["--doctor", "--project", str(self.root)], stdin=io.StringIO(), stdout=out)
        text = out.getvalue()
        self.assertEqual(code, 1, text)
        self.assertFalse(self.file.exists())
        for token in ("jsonschema: installed", "openpyxl: missing", ".venv", "PRD_PYTHON", "Settings: absent"):
            self.assertIn(token, text)

    def test_doctor_python_below_310_exits_1(self):
        out = io.StringIO()
        with mock.patch.object(onboard.sys, "version_info", (3, 9, 18)), \
             mock.patch.object(onboard.importlib.util, "find_spec", return_value=object()):
            code = onboard.main(["--doctor", "--project", str(self.root)], stdin=io.StringIO(), stdout=out)
        text = out.getvalue()
        self.assertEqual(code, 1, text)
        self.assertIn("Python: 3.9.18 (requires >= 3.10)", text)
        self.assertIn("PRD_PYTHON", text)

    def test_normal_onboarding_notes_missing_runtime_packages(self):
        out = io.StringIO()
        with mock.patch.object(onboard.importlib.util, "find_spec", return_value=None):
            code = onboard.main(
                ["--project", str(self.root), "--viewer", "mermaid", "--mode", "existing"],
                stdin=io.StringIO(), stdout=out,
            )
        text = out.getvalue()
        self.assertEqual(code, 0, text)
        self.assertTrue(self.file.exists())
        self.assertIn("Missing Python package(s): jsonschema, openpyxl.", text)
        self.assertIn("PRD_PYTHON", text)

    def _make_git_repo(self, name, kind):
        outer = self.root / f"{name}-{kind}"
        outer_settings = outer / SETTINGS
        outer_settings.parent.mkdir(parents=True)
        outer_settings.write_text('{"version": 1, "viewer": "none", "mode": "new", "custom_command": null}\n')
        repo = outer / "repo"
        sub = repo / "packages" / "web"
        sub.mkdir(parents=True)
        if kind == "dir":
            (repo / ".git").mkdir()
        else:
            (repo / ".git").write_text("gitdir: ../real.git\n")
        return repo, sub

    def test_monorepo_settings_discovery_stops_at_git_dir_and_git_file_boundaries(self):
        for kind in ("dir", "file"):
            with self.subTest(git_kind=kind):
                _, sub = self._make_git_repo("stop", kind)
                self.assertIsNone(onboard.find_settings(str(sub)))
                out = io.StringIO()
                with mock.patch.object(onboard.importlib.util, "find_spec", return_value=object()):
                    code = onboard.main(["--doctor", "--project", str(sub)], stdin=io.StringIO(), stdout=out)
                self.assertEqual(code, 0)
                self.assertIn("Settings: absent", out.getvalue())

    def test_monorepo_settings_discovery_reuses_ancestor_settings_in_doctor_and_onboard(self):
        for kind in ("dir", "file"):
            with self.subTest(git_kind=kind):
                repo, sub = self._make_git_repo("reuse", kind)
                repo_settings = repo / SETTINGS
                repo_settings.parent.mkdir(parents=True)
                repo_settings.write_text('{"version": 1, "viewer": "drawio", "mode": "existing", "custom_command": null}\n')
                self.assertEqual(onboard.find_settings(str(sub)), os.path.abspath(str(repo_settings)))
                out = io.StringIO()
                with mock.patch.object(onboard.importlib.util, "find_spec", return_value=object()):
                    code = onboard.main(["--doctor", "--project", str(sub)], stdin=io.StringIO(), stdout=out)
                self.assertEqual(code, 0)
                self.assertIn(str(repo_settings), out.getvalue())
                self.assertIn("viewer=drawio, mode=existing", out.getvalue())
                err = io.StringIO()
                with mock.patch.object(onboard.sys, "stderr", err):
                    code = onboard.main(["--project", str(sub), "--viewer", "mermaid", "--mode", "new"],
                                        stdin=io.StringIO(), stdout=io.StringIO())
                self.assertEqual((code, "--yes" in err.getvalue(), (sub / SETTINGS).exists()), (1, True, False))
                code = onboard.main(["--project", str(sub), "--viewer", "mermaid", "--mode", "new", "--yes"],
                                    stdin=io.StringIO(), stdout=io.StringIO())
                self.assertEqual((code, (sub / SETTINGS).exists()), (0, False))
                self.assertEqual(json.loads(repo_settings.read_text())["viewer"], "mermaid")

    def test_promo_hint_prints_on_tty_stderr_only_for_new_mode_and_respects_opt_out(self):
        env_clean = {k: v for k, v in os.environ.items() if k != "PRD_NO_PROMO"}
        # Case 1: mode=new + TTY stderr + no PRD_NO_PROMO -> printed on stderr, not stdout.
        out, err = io.StringIO(), Terminal()
        with mock.patch.dict(os.environ, env_clean, clear=True), mock.patch.object(onboard.sys, "stderr", err):
            code = onboard.main(["--project", str(self.root), "--viewer", "mermaid", "--mode", "new", "--yes"],
                                stdin=Terminal(), stdout=out)
        self.assertEqual(code, 0)
        self.assertIn("https://c1v.ai", err.getvalue())
        self.assertNotIn("https://c1v.ai", out.getvalue())
        # Case 2: non-TTY stderr -> silent.
        err_pipe = io.StringIO()
        with mock.patch.dict(os.environ, env_clean, clear=True), mock.patch.object(onboard.sys, "stderr", err_pipe):
            code = onboard.main(["--project", str(self.root), "--viewer", "mermaid", "--mode", "new", "--yes"],
                                stdin=Terminal(), stdout=io.StringIO())
        self.assertEqual((code, err_pipe.getvalue()), (0, ""))
        # Case 3: PRD_NO_PROMO=1 -> silent even on TTY stderr.
        err_optout = Terminal()
        with mock.patch.dict(os.environ, {**env_clean, "PRD_NO_PROMO": "1"}, clear=True), \
             mock.patch.object(onboard.sys, "stderr", err_optout):
            code = onboard.main(["--project", str(self.root), "--viewer", "mermaid", "--mode", "new", "--yes"],
                                stdin=Terminal(), stdout=io.StringIO())
        self.assertEqual((code, err_optout.getvalue()), (0, ""))
        # Case 4: mode=existing -> silent even on TTY stderr.
        err_existing = Terminal()
        with mock.patch.dict(os.environ, env_clean, clear=True), mock.patch.object(onboard.sys, "stderr", err_existing):
            code = onboard.main(["--project", str(self.root), "--viewer", "mermaid", "--mode", "existing", "--yes"],
                                stdin=Terminal(), stdout=io.StringIO())
        self.assertEqual((code, err_existing.getvalue()), (0, ""))


if __name__ == "__main__":
    unittest.main()
