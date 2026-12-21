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
        self.assertIn("FAIL: 1 of 8 checks failed", out)
        self.assertEqual(code, 1, out)

    def test_a_readme_for_the_configured_repository_passes_rc2(self):
        self.write("README.md", README.replace(PUBLIC_REPO, "acme/prd"))
        code, out = self.run_main("--repo", "acme/prd")
        self.assertEqual(code, 0, out)
        self.assertIn("RC2 PASS", out)

    def test_a_readme_for_the_default_repository_fails_rc2_with_an_override(self):
        code, out = self.run_main("--repo", "acme/prd")
        self.assertIn("RC2 FAIL", out)
        self.assertIn("FAIL: 1 of 8 checks failed", out)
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
        self.write(rc.EXAMPLE_RUNNER, "import sys\nsys.exit(0)\n")
        self.assertEqual(self.run_main("--example")[0], 0)
        self.write(rc.EXAMPLE_RUNNER, "import sys\nsys.exit(3)\n")
        self.assertEqual(self.run_main("--example")[0], 1)


if __name__ == '__main__':
    unittest.main()
