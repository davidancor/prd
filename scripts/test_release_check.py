"""Tests for release-check.py. Each test builds a small tree in a temp folder."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location('release_check', Path(__file__).with_name('release-check.py'))
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

PUBLIC_REPO = rc.PUBLIC_REPO
README = f"# prd\n\n/plugin marketplace add {PUBLIC_REPO}\n/plugin install prd@prd\n"
MIT_LICENSE = """MIT License

Copyright (c) 2026 Test Author

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
NOTICE = """Third-party notices

OpenAPI 3.1 JSON Schema
Copyright The Linux Foundation.

This product includes an unmodified OpenAPI 3.1 JSON Schema from the OpenAPI Initiative.
Bundled file: skills/api-design/references/oas-3.1-schema-2022-10-07.json
Source: https://spec.openapis.org/oas/3.1/schema/2022-10-07

Licensed under the Apache License, Version 2.0.
https://www.apache.org/licenses/LICENSE-2.0
"""
PRIVATE = "O" + "AF"
HOME = "/" + "Users/someone/file.json"
SESSION_TEMP = "/private/tmp/" + "claude-501"
VERSION = "0.15.0"
SKILL = '''---
name: {name}
description: Check a design and report its unresolved decisions.
license: MIT
compatibility: Python >=3.10 with jsonschema.
metadata:
  author: David Ancor
  version: "0.15.0"
---

# Design check
'''


def release_fixture(readme):
    manifests = {
        ".claude-plugin/plugin.json": {"name": "prd", "version": VERSION, "description": "28 systems-engineering skills",
                                       "skills": "./skills/"},
        ".claude-plugin/marketplace.json": {
            "metadata": {"description": "28 systems-engineering skills"},
            "plugins": [{"name": "prd", "source": "./", "description": f"Version {VERSION}: 28 skills"}],
        },
        "gemini-extension.json": {"version": VERSION, "description": "28 systems-engineering skills"},
    }
    return {
        "LICENSE": MIT_LICENSE,
        "NOTICE": NOTICE,
        "README.md": readme,
        "pyproject.toml": f'[project]\nversion = "{VERSION}"\n',
        **{path: json.dumps(manifest) for path, manifest in manifests.items()},
        **{f"skills/{name}/SKILL.md": SKILL.format(name=name)
           for name in ['x'] + [f'skill-{n:02}' for n in range(1, 28)]},
    }


def rendezvous_test(own, peer, extra_sleep=0.0):
    return (
        "from pathlib import Path\nimport time\n"
        "def test_ok():\n"
        f"    Path({own!r}).write_text('1', encoding='utf-8')\n"
        "    deadline = time.monotonic() + 5.0\n"
        f"    while not Path({peer!r}).exists() and time.monotonic() < deadline:\n"
        "        time.sleep(0.02)\n"
        f"    assert Path({peer!r}).exists()\n"
        f"    time.sleep({extra_sleep})\n"
    )


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for path, text in release_fixture(README).items():
            self.write(path, text)

    def write(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def failed(self):
        results = rc.static_checks(str(self.root))
        return {rid for rid, _, problems in results if problems}

    def run_main(self, *flags):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = rc.main(["--root", str(self.root), *flags])
        return code, out.getvalue()

    def test_a_clean_tree_passes_every_static_check(self):
        self.assertEqual(rc.PUBLIC_REPO, "davidancor/prd")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("RC2 PASS", out)

    def test_a_missing_or_wrong_license_fails_rc1(self):
        self.write("LICENSE", "All rights reserved.\n")
        self.assertEqual(self.failed(), {"RC1"})

    def test_an_empty_notice_fails_rc1(self):
        self.write("NOTICE", "")
        self.assertEqual(self.failed(), {"RC1"})

    def test_a_readme_without_an_install_line_or_with_a_token_fails_rc2(self):
        self.write("README.md", "# prd\n/plugin install prd@prd\n")
        self.assertEqual(self.failed(), {"RC2"})
        self.write("README.md", README + "Repo: {{REPO}}\n")
        self.assertEqual(self.failed(), {"RC2"})

    def test_a_home_path_fails_rc3(self):
        self.write("skills/x/notes.md", "See " + HOME + "\n")
        self.assertEqual(self.failed(), {"RC3"})

    def test_a_private_session_temp_path_fails_rc3(self):
        self.write("skills/x/notes.md", SESSION_TEMP + "/scratchpad\n")
        self.assertEqual(self.failed(), {"RC3"})
        self.write("skills/x/notes.md", "/tmp/<agent-session>/scratchpad\n")
        self.assertEqual(self.failed(), set())

    def test_the_private_project_fails_rc4_in_content_and_in_a_file_name(self):
        self.write("skills/x/notes.md", "From the " + PRIVATE + " design.\n")
        self.assertEqual(self.failed(), {"RC4"})
        self.write("skills/x/notes.md", "In -Users-" + "david" + "ancor-Projects.\n")
        self.assertEqual(self.failed(), {"RC4"})
        self.write("skills/x/notes.md", "Clean.\n")
        self.assertNotIn("RC4", self.failed())
        self.write("skills/x/examples/" + PRIVATE.lower() + "-2026/spec.json", "{}\n")
        self.assertEqual(self.failed(), {"RC4"})

    def test_a_key_fails_rc5(self):
        self.write("skills/x/env.txt", "KEY=" + "sk-ant-" + "a" * 30 + "\n")
        self.assertEqual(self.failed(), {"RC5"})

    def test_product_names_fail_rc4(self):
        names = ["product" + separator + "helper@0.1.0" for separator in (" ", "-", "_", "_- ")]
        for value in [*names, "prd." + "c1v.ai"]:
            with self.subTest(value=value):
                self.write("skills/x/notes.md", value)
                self.assertEqual(self.failed(), {"RC4"})

    def test_missing_or_malformed_frontmatter_fails_rc10(self):
        for text in ["A skill.\n", "---\nname: x\n", "---\nname: [broken\n---\n", "---\n- x\n---\n"]:
            with self.subTest(text=text):
                self.write("skills/x/SKILL.md", text)
                self.assertEqual(self.failed(), {"RC10"})

    def test_invalid_skill_fields_fail_rc10(self):
        valid = SKILL.format(name='x')
        replacements = [
            ('name: x', 'name: other'),
            ('name: x', 'name: bad_name'),
            ('name: x', 'name: ' + 'x' * 65),
            ('description: Check a design and report its unresolved decisions.', 'description: ""'),
            ('description: Check a design and report its unresolved decisions.', 'description: ' + 'x' * 1025),
            ('license: MIT\n', ''),
            ('compatibility: Python >=3.10 with jsonschema.', 'compatibility: ' + 'x' * 501),
            ('compatibility: Python >=3.10 with jsonschema.\n', ''),
            ('metadata:\n  author: David Ancor\n  version: "0.15.0"', 'metadata: []'),
            ('  author: David Ancor\n', ''),
            ('  version: "0.15.0"', '  version: 14'),
        ]
        for old, new in replacements:
            with self.subTest(field=old):
                self.write("skills/x/SKILL.md", valid.replace(old, new))
                self.assertEqual(self.failed(), {"RC10"})

    def test_yaml_block_descriptions_and_quoted_values_are_supported(self):
        text = SKILL.format(name='x').replace(
            'description: Check a design and report its unresolved decisions.',
            'description: >-\n  Check a design: preserve its source IDs.\n  Report unresolved decisions.')
        self.write("skills/x/SKILL.md", text)
        self.assertEqual(self.failed(), set())

    def test_unsafe_yaml_tags_are_rejected(self):
        self.write("skills/x/SKILL.md", '---\n!!python/object:builtins.object {}\n---\n')
        self.assertEqual(self.failed(), {"RC10"})

    def test_the_body_limit_is_500_lines(self):
        front = SKILL.format(name='x').split('---\n\n')[0] + '---\n'
        self.write("skills/x/SKILL.md", front + 'A line.\n' * 500)
        self.assertEqual(self.failed(), set())
        self.write("skills/x/SKILL.md", front + 'A line.\n' * 501)
        self.assertEqual(self.failed(), {"RC10"})

    def test_an_extra_skill_fails_the_release_catalog_count(self):
        self.write("skills/extra/SKILL.md", SKILL.format(name='extra'))
        self.assertEqual(self.failed(), {"RC10"})

    def test_each_release_version_must_agree(self):
        for path in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
                     "gemini-extension.json", "pyproject.toml", "skills/x/SKILL.md"):
            with self.subTest(path=path):
                original = (self.root / path).read_text()
                self.write(path, original.replace(VERSION, "0.14.0"))
                self.assertEqual(self.failed(), {"RC10"})
                self.write(path, original)

    def test_each_manifest_skill_count_must_match_the_catalog(self):
        for path, advertised in ((".claude-plugin/plugin.json", "28 systems-engineering skills"),
                                 (".claude-plugin/marketplace.json", "28 systems-engineering skills"),
                                 (".claude-plugin/marketplace.json", "28 skills"),
                                 ("gemini-extension.json", "28 systems-engineering skills")):
            with self.subTest(path=path, advertised=advertised):
                original = (self.root / path).read_text()
                self.write(path, original.replace(advertised, advertised.replace("28", "27")))
                self.assertEqual(self.failed(), {"RC10"})
                self.write(path, original)

    def test_a_private_folder_fails_rc6(self):
        self.write("plans/status.md", "Status.\n")
        self.assertEqual(self.failed(), {"RC6"})

    def test_a_path_into_the_schema_repo_or_a_zod_check_file_fails_rc7(self):
        self.write("skills/x/scripts/zod-check.ts", "export {}\n")
        self.assertEqual(self.failed(), {"RC7"})

    def test_a_home_path_inside_a_spreadsheet_is_found(self):
        with zipfile.ZipFile(self.root / "skills/x/template.xlsx", "w") as z:
            z.writestr("docProps/core.xml", "<path>" + HOME + "</path>")
        self.assertEqual(self.failed(), {"RC3"})

    def test_the_tests_flag_runs_each_test_file_and_fails_on_a_failing_one(self):
        self.write("skills/x/scripts/test_ok.py", "def test_ok():\n    assert True\n")
        self.assertEqual(self.run_main("--tests")[0], 0)
        self.write("skills/x/scripts/test_bad.py", "def test_bad():\n    assert False\n")
        code, out = self.run_main("--tests")
        self.assertEqual(code, 1)
        self.assertIn("RC8 FAIL", out)

    def test_stage_owners_are_not_collected_as_pytest_files(self):
        owner = "skills/test-strategy/scripts/test_strategy.py"
        self.write(owner, "raise RuntimeError('stage entrypoint, not a pytest file')\n")
        self.write("skills/change/stages.json", '{"stages": [{"script": "' + owner + '"}]}')
        self.write("skills/x/scripts/test_ok.py", "def test_ok():\n    assert True\n")
        code, out = self.run_main("--tests")
        self.assertEqual(code, 0)
        self.assertNotIn(owner, out)

    def test_a_readme_install_line_for_another_repository_fails_rc2(self):
        self.write("README.md", README.replace(PUBLIC_REPO, "someone/prd"))
        code, out = self.run_main()
        self.assertIn("RC2 FAIL", out)
        self.assertIn("FAIL: 1 of 10 checks failed", out)
        self.assertEqual(code, 1, out)

    def test_a_readme_for_the_configured_repository_passes_rc2(self):
        self.write("README.md", README.replace(PUBLIC_REPO, "acme/prd"))
        code, out = self.run_main("--repo", "acme/prd")
        self.assertEqual(code, 0, out)
        self.assertIn("RC2 PASS", out)

    def test_a_readme_for_the_default_repository_fails_rc2_with_an_override(self):
        code, out = self.run_main("--repo", "acme/prd")
        self.assertIn("RC2 FAIL", out)
        self.assertIn("FAIL: 1 of 10 checks failed", out)
        self.assertEqual(code, 1, out)

    def test_an_invalid_repo_slug_is_rejected_at_the_cli_boundary(self):
        for bad in ("https://github.com/acme/prd", "acme/prd.git", "acme", "../prd", "acme/."):
            with self.subTest(repo=bad):
                with self.assertRaises(SystemExit) as error:
                    rc.main(["--root", str(self.root), "--repo", bad])
                self.assertEqual(error.exception.code, 2)

    def test_a_readme_install_line_for_another_plugin_fails_rc2(self):
        self.write("README.md", README.replace("prd@prd", "other@prd"))
        self.assertEqual(self.failed(), {"RC2"})

    def test_an_install_command_that_continues_past_the_repository_fails_rc2(self):
        self.write("README.md", README.replace(PUBLIC_REPO, PUBLIC_REPO + "-fork"))
        self.assertEqual(self.failed(), {"RC2"})

    def test_an_install_command_named_only_inside_a_sentence_fails_rc2(self):
        self.write("README.md", f"# prd\n\nRun /plugin marketplace add {PUBLIC_REPO} then /plugin install prd@prd to start.\n")
        self.assertEqual(self.failed(), {"RC2"})

    def test_a_license_with_only_the_heading_fails_rc1(self):
        self.write("LICENSE", "MIT License\n\nCopyright (c) 2026\n")
        self.assertEqual(self.failed(), {"RC1"})

    def test_a_license_without_the_warranty_disclaimer_fails_rc1(self):
        self.write("LICENSE", MIT_LICENSE.split("THE SOFTWARE IS PROVIDED")[0])
        self.assertEqual(self.failed(), {"RC1"})

    def test_a_notice_without_the_bundled_schema_entry_fails_rc1(self):
        self.write("NOTICE", "Public dependency notices.\n")
        self.assertEqual(self.failed(), {"RC1"})

    def test_a_marketplace_source_that_is_not_a_folder_fails_rc10(self):
        manifest = json.loads((self.root / ".claude-plugin/marketplace.json").read_text())
        manifest["plugins"][0]["source"] = "./nowhere"
        self.write(".claude-plugin/marketplace.json", json.dumps(manifest))
        self.assertEqual(self.failed(), {"RC10"})

    def test_a_marketplace_source_that_holds_no_packaged_plugin_fails_rc10(self):
        self.write("other/README.md", "Not a plugin.\n")
        manifest = json.loads((self.root / ".claude-plugin/marketplace.json").read_text())
        manifest["plugins"][0]["source"] = "./other"
        self.write(".claude-plugin/marketplace.json", json.dumps(manifest))
        self.assertEqual(self.failed(), {"RC10"})

    def test_a_plugin_whose_skills_entrypoint_is_missing_fails_rc10(self):
        manifest = json.loads((self.root / ".claude-plugin/plugin.json").read_text())
        manifest["skills"] = "./missing-skills/"
        self.write(".claude-plugin/plugin.json", json.dumps(manifest))
        self.assertEqual(self.failed(), {"RC10"})

    def test_each_supported_credential_format_fails_rc5(self):
        formats = {
            "anthropic": "sk-ant-api03-" + "a" * 30,
            "openai": "sk-" + "a" * 48,
            "openai project": "sk-proj-" + "Ab1_-" * 12,
            "github": "ghp_" + "a" * 36,
            "github fine grained": "github_pat_" + "a" * 40,
            "aws": "AKIA" + "A" * 16,
            "google": "AIza" + "a" * 35,
            "slack": "xoxb-" + "1" * 12,
            "private key": "-----BEGIN " + "RSA PRIVATE KEY-----",
            "stripe": "sk_live_" + "a" * 24,
            "npm": "npm_" + "a" * 36,
        }
        for name, value in formats.items():
            with self.subTest(name=name):
                self.write("skills/x/env.txt", "KEY=" + value + "\n")
                self.assertEqual(self.failed(), {"RC5"})

    def test_a_key_inside_a_spreadsheet_fails_rc5(self):
        with zipfile.ZipFile(self.root / "skills/x/template.xlsx", "w") as z:
            z.writestr("docProps/core.xml", "<k>" + "ghp_" + "a" * 36 + "</k>")
        self.assertEqual(self.failed(), {"RC5"})

    def test_a_schema_checkout_path_in_a_file_fails_rc7(self):
        self.write("skills/x/notes.md", "Read ~/Projects" + "/c1v/apps/web for the schema.\n")
        self.assertEqual(self.failed(), {"RC7"})

    def test_a_schema_checkout_path_in_another_case_fails_rc7(self):
        self.write("skills/x/notes.md", "Read ~/projects" + "/C1V/apps/web for the schema.\n")
        self.assertEqual(self.failed(), {"RC7"})

    def test_a_schema_checkout_path_with_backslashes_fails_rc7(self):
        self.write("skills/x/notes.md", "Read Projects" + "\\c1v\\apps for the schema.\n")
        self.assertEqual(self.failed(), {"RC7"})

    def test_a_file_path_inside_the_schema_checkout_fails_rc7(self):
        self.write("skills/x/Projects" + "/c1v/schema.md", "Clean.\n")
        self.assertEqual(self.failed(), {"RC7"})

    def test_a_nested_private_folder_fails_rc6(self):
        for path in ("docs/plans/status.md", "skills/x/.worktrees/a/file.md", "skills/x/ffbd-workspace/a.md"):
            with self.subTest(path=path):
                self.write(path, "Status.\n")
                self.assertEqual(self.failed(), {"RC6"})
                (self.root / path).unlink()

    def test_a_folder_that_only_ends_in_a_private_name_passes_rc6(self):
        self.write("skills/x/floorplans/a.md", "Clean.\n")
        self.assertEqual(self.failed(), set())

    def test_a_home_path_in_a_tracked_file_path_fails_rc3(self):
        self.write("skills/x/" + "home/someone/notes.md", "Clean.\n")
        self.assertEqual(self.failed(), {"RC3"})

    def test_a_home_path_in_a_spreadsheet_member_name_fails_rc3(self):
        with zipfile.ZipFile(self.root / "skills/x/template.xlsx", "w") as z:
            z.writestr("xl/" + "home/someone/data.xml", "<a/>")
        self.assertEqual(self.failed(), {"RC3"})

    def test_a_windows_home_path_fails_rc3(self):
        self.write("skills/x/notes.md", "See C:" + "\\Users\\someone\\file.json\n")
        self.assertEqual(self.failed(), {"RC3"})

    def test_a_test_file_whose_tests_all_skip_fails_rc8(self):
        self.write("skills/x/scripts/test_ok.py", "def test_ok():\n    assert True\n")
        self.write("skills/x/scripts/test_skipped.py",
                   "import pytest\n\n\n@pytest.mark.skip(reason='x')\ndef test_skipped():\n    assert False\n")
        code, out = self.run_main("--tests")
        self.assertEqual(code, 1)
        self.assertIn("RC8 FAIL", out)

    def test_a_stage_owner_with_no_test_file_beside_it_fails_rc8(self):
        self.write("skills/s/scripts/s.py", "print('owner')\n")
        self.write("skills/change/stages.json", '{"stages": [{"script": "skills/s/scripts/s.py"}]}')
        self.write("skills/x/scripts/test_ok.py", "def test_ok():\n    assert True\n")
        code, out = self.run_main("--tests")
        self.assertEqual(code, 1)
        self.assertIn("skills/s/scripts/s.py", out)

    def test_the_example_flag_fails_when_the_runner_is_missing_and_follows_its_exit_code(self):
        self.assertEqual(self.run_main("--example")[0], 1)
        self.write(rc.EXAMPLE_RUNNER, "import sys\nif __name__ == '__main__':\n    sys.exit(0)\n")
        self.assertEqual(self.run_main("--example")[0], 0)
        self.write(rc.EXAMPLE_RUNNER, "import sys\nif __name__ == '__main__':\n    sys.exit(3)\n")
        self.assertEqual(self.run_main("--example")[0], 1)

    def test_jobs_runs_test_files_in_parallel_and_preserves_sorted_output(self):
        self.write("skills/a/scripts/test_ok.py", rendezvous_test("a.md", "other.md", 0.15))
        self.write("skills/b/scripts/test_ok.py", rendezvous_test("other.md", "a.md"))
        self.write("skills/c/scripts/test_ok.py", "def test_ok():\n    assert True\n")
        code, out = self.run_main("--tests", "--jobs", "3")
        self.assertEqual(code, 0, out)
        order = [out.index(f"     skills/{name}/scripts/test_ok.py:") for name in ("a", "b", "c")]
        self.assertEqual(order, sorted(order), out)

    def test_jobs_preserves_sorted_problem_order_when_earlier_file_finishes_last(self):
        slow_fail = "import time\ndef test_bad():\n    time.sleep(0.15)\n    assert False\n"
        fast_fail = "def test_bad():\n    assert False\n"
        self.write("skills/a/scripts/test_bad.py", slow_fail)
        self.write("skills/b/scripts/test_bad.py", fast_fail)
        code, out = self.run_main("--tests", "--jobs", "2")
        self.assertEqual(code, 1, out)
        section = out.split("RC8 FAIL", 1)[1]
        self.assertLess(section.index("skills/a/scripts/test_bad.py"), section.index("skills/b/scripts/test_bad.py"))

    def test_jobs_one_runs_test_files_sequentially(self):
        tmpl = (
            "from pathlib import Path\nimport time\n"
            "def test_ok():\n"
            "    log = Path('status.md')\n"
            "    prev = log.read_text(encoding='utf-8') if log.exists() else ''\n"
            "    log.write_text(prev + '{tag}-start\\n', encoding='utf-8')\n"
            "    time.sleep(0.05)\n"
            "    log.write_text(log.read_text(encoding='utf-8') + '{tag}-end\\n', encoding='utf-8')\n"
        )
        self.write("skills/a/scripts/test_ok.py", tmpl.format(tag="a"))
        self.write("skills/b/scripts/test_ok.py", tmpl.format(tag="b"))
        code, out = self.run_main("--tests", "--jobs", "1")
        self.assertEqual(code, 0, out)
        lines = (self.root / "status.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, ["a-start", "a-end", "b-start", "b-end"])

    def test_invalid_jobs_is_rejected_at_the_cli_boundary(self):
        for bad in ("0", "-1", "abc"):
            with self.subTest(jobs=bad):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        rc.main(["--root", str(self.root), "--jobs", bad])
                self.assertEqual(error.exception.code, 2)

    def test_rc11_enforces_clean_code_without_baseline_in_exported_tree(self):
        self.write("skills/change/stages.json", '{"stages": [{"script": "skills/s/scripts/s.py"}]}\n')
        self.write("skills/s/scripts/s.py", "STATE = {}\n")
        self.assertEqual(self.failed(), {"RC11"})
        # Even if a baseline file sits in a non-source tree, RC11 runs --no-baseline.
        rc.clean_code_gate.write_baseline(
            self.root / rc.clean_code_gate.DEFAULT_BASELINE_REL,
            rc.clean_code_gate.run_gate(["--root", str(self.root), "--no-baseline"])[1],
        )
        self.assertEqual(self.failed(), {"RC11"})
        self.write("skills/s/scripts/s.py", "STATE = ()\n")
        self.assertEqual(self.failed(), set())

    def test_rc11_uses_baseline_only_when_source_checkout_has_one(self):
        self.write("skills/change/stages.json", '{"stages": [{"script": "skills/s/scripts/s.py"}]}\n')
        self.write("skills/s/scripts/s.py", "STATE = {}\n")
        baseline = self.root / rc.clean_code_gate.DEFAULT_BASELINE_REL
        _, violations = rc.clean_code_gate.run_gate(["--root", str(self.root), "--no-baseline"])
        rc.clean_code_gate.write_baseline(baseline, violations)
        self.assertEqual(rc._clean_code_check(str(self.root), True)[2], [])
        self.assertTrue(rc._clean_code_check(str(self.root), False)[2])
        baseline.unlink()
        self.assertTrue(rc._clean_code_check(str(self.root), True)[2])

    def test_rc12_allows_stdlib_third_party_type_checking_and_exported_locals(self):
        self.write("skills/change/stages.json", '{"stages": [{"script": "skills/s/scripts/s.py"}]}\n')
        self.write("skills/change/scripts/stage_contract.py", "X = 1\n" * 80)
        self.write("scripts/onboard.py", "X = 1\n")
        self.write("skills/s/scripts/s.py", (
            "from typing import TYPE_CHECKING\n"
            "import json\nimport tomllib\nimport jsonschema\nimport yaml\n"
            "import stage_contract\nimport onboard\n"
            "if TYPE_CHECKING:\n    import unexported_type_only\n"
            "X = (json, tomllib, jsonschema, yaml, stage_contract, onboard)\n"
        ))
        self.assertEqual(self.failed(), set())

    def test_rc12_rejects_unexported_and_cross_skill_prod_imports(self):
        self.write("skills/change/stages.json", json.dumps({
            "stages": [
                {"script": "skills/a/scripts/a.py"},
                {"script": "skills/b/scripts/b.py"},
                {"script": "skills/test-strategy/scripts/test_strategy.py"},
            ],
        }))
        self.write("skills/a/scripts/a.py", "X = 1\n")
        self.write("skills/b/scripts/b.py", "import missing_private_mod\nX = missing_private_mod\n")
        self.assertEqual(self.failed(), {"RC12"})
        # Production stage script cannot import another non-change skill's script.
        self.write("skills/b/scripts/b.py", "import a\nX = a\n")
        self.assertEqual(self.failed(), {"RC12"})
        # A stage owner named test_*.py is still production, not a test file.
        self.write("skills/b/scripts/b.py", "X = 1\n")
        self.write("skills/test-strategy/scripts/test_strategy.py", "import a\nX = a\n")
        self.assertEqual(self.failed(), {"RC12"})
        # Real test_*.py may import an exported script from another skill.
        self.write("skills/test-strategy/scripts/test_strategy.py", "X = 1\n")
        self.write("skills/b/scripts/test_ok.py", "import a\nX = a\n")
        self.assertEqual(self.failed(), set())

    def test_rc12_validates_relative_imports(self):
        self.write("skills/change/stages.json", json.dumps({
            "stages": [{"script": "skills/s/scripts/s.py"}],
        }))
        self.write("skills/s/scripts/a.py", "X = 1\n" * 80)
        self.write("skills/s/scripts/s.py", "from . import a\nX = a\n")
        self.assertEqual(self.failed(), set())
        self.write("skills/s/scripts/s.py", "from . import absent_mod\nX = absent_mod\n")
        self.assertEqual(self.failed(), {"RC12"})
        self.write("skills/s/scripts/s.py", "from ..... import a\nX = a\n")
        self.assertEqual(self.failed(), {"RC12"})

    def test_rc12_catches_dynamic_dotted_and_relative_submodule_imports(self):
        cases = {
            "import_module": {"s.py": 'from importlib import import_module\nimport_module("missing_sibling")\n'},
            "importlib_attr": {"s.py": 'import importlib\nimportlib.import_module("missing_sibling")\n'},
            "dunder_import": {"s.py": '__import__("missing_sibling")\n'},
            "local_module": {"s.py": '_local_module("missing_sibling")\n'},
            "rel_init": {"pkg/__init__.py": "", "pkg/s.py": "from . import missing_sibling\n"},
            "rel_pkg": {"pkg/__init__.py": "", "s.py": "from .pkg import missing_sibling\n"},
            "rel_parent": {"a/b/s.py": "from ..sub import x\n"},
            "dotted_import": {"pkg/__init__.py": "", "s.py": "import pkg.missing_sibling\n"},
            "dotted_from": {"pkg/__init__.py": "", "s.py": "from pkg.missing_sibling import y\n"},
        }
        for label, tree in cases.items():
            with self.subTest(case=label):
                problems = rc._import_closure_check({p: s.encode() for p, s in tree.items()})[2]
                self.assertTrue(problems, f"expected RC12 finding for {label}")
        good = {
            "pkg/__init__.py": "EXPORTED = 1\n",
            "pkg/b.py": "VAL = 2\n",
            "pkg/s.py": "from . import EXPORTED, b\n",
            "s.py": 'import pkg.b\nfrom pkg.b import VAL\nfrom importlib import import_module\nimport_module("pkg.b")\n',
        }
        self.assertEqual(rc._import_closure_check({p: s.encode() for p, s in good.items()})[2], [])


if __name__ == '__main__':
    unittest.main()
