"""Tests for release-check.py. Each test builds a small tree in a temp folder."""
import contextlib
import importlib.util
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location('release_check', Path(__file__).with_name('release-check.py'))
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

README = "# prd\n\n/plugin marketplace add owner/repo\n/plugin install prd@prd\n"
PRIVATE = "O" + "AF"
HOME = "/" + "Users/someone/file.json"
SKILL = '''---
name: {name}
description: Check a design and report its unresolved decisions.
license: MIT
compatibility: Python >=3.10 with jsonschema.
metadata:
  author: David Ancor
  version: "0.14.0"
---

# Design check
'''


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.write("LICENSE", "MIT License\n\nCopyright (c) 2026\n")
        self.write("NOTICE", "Public dependency notices.\n")
        self.write("README.md", README)
        for name in ['x'] + [f'skill-{n:02}' for n in range(1, 25)]:
            self.write(f"skills/{name}/SKILL.md", SKILL.format(name=name))

    def write(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def failed(self, *flags):
        results = rc.static_checks(str(self.root))
        return {rid for rid, _, problems in results if problems}

    def run_main(self, *flags):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = rc.main(["--root", str(self.root), *flags])
        return code, out.getvalue()

    def test_a_clean_tree_passes_every_static_check(self):
        self.assertEqual(self.failed(), set())
        self.assertEqual(self.run_main()[0], 0)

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

    def test_the_private_project_fails_rc4_in_content_and_in_a_file_name(self):
        self.write("skills/x/notes.md", "From the " + PRIVATE + " design.\n")
        self.assertEqual(self.failed(), {"RC4"})
        self.write("skills/x/notes.md", "In -Users-" + "david" + "ancor-Projects.\n")
        self.assertEqual(self.failed(), {"RC4"})
        self.write("skills/x/notes.md", "Clean.\n")
        self.write("README.md", README.replace("owner/repo", "david" + "ancor/prd"))
        self.assertEqual(self.failed(), set())
        self.write("README.md", README)
        self.write("skills/x/examples/" + PRIVATE.lower() + "-2026/spec.json", "{}\n")
        self.assertEqual(self.failed(), {"RC4"})

    def test_a_key_fails_rc5(self):
        self.write("skills/x/env.txt", "KEY=" + "sk-ant-" + "a" * 30 + "\n")
        self.assertEqual(self.failed(), {"RC5"})

    def test_product_names_fail_rc4(self):
        for value in ["Product " + "Helper", "prd." + "c1v.ai"]:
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
            ('metadata:\n  author: David Ancor\n  version: "0.14.0"', 'metadata: []'),
            ('  author: David Ancor\n', ''),
            ('  version: "0.14.0"', '  version: 14'),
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

    def test_the_example_flag_fails_when_the_runner_is_missing_and_follows_its_exit_code(self):
        self.assertEqual(self.run_main("--example")[0], 1)
        self.write(rc.EXAMPLE_RUNNER, "import sys\nsys.exit(0)\n")
        self.assertEqual(self.run_main("--example")[0], 0)
        self.write(rc.EXAMPLE_RUNNER, "import sys\nsys.exit(3)\n")
        self.assertEqual(self.run_main("--example")[0], 1)


if __name__ == '__main__':
    unittest.main()
