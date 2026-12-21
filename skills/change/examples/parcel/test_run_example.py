"""Tests for run_example.py. Each test runs the runner on a copy of the skills with one stage owner removed."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PRD_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
RUNNER = "skills/change/examples/parcel/run_example.py"
FIRST_STEP = "baseline.py"


class RunExampleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        shutil.copytree(os.path.join(PRD_ROOT, "skills"), os.path.join(self.root, "skills"),
                        ignore=shutil.ignore_patterns("__pycache__"))

    def run_without_owner(self, owner, *flags):
        os.unlink(os.path.join(self.root, owner))
        r = subprocess.run([sys.executable, os.path.join(self.root, RUNNER), *flags],
                           cwd=self.root, capture_output=True, text=True, timeout=600)
        return r.returncode, r.stdout + r.stderr

    def test_a_missing_owner_of_a_stage_without_a_drawing_stops_the_run_before_its_first_step(self):
        owner = "skills/api-design/scripts/api_design.py"
        code, out = self.run_without_owner(owner)
        self.assertEqual(code, 1)
        self.assertIn(owner, out)
        self.assertNotIn(FIRST_STEP, out)

    def test_a_missing_owner_of_a_drawing_stage_stops_the_run_before_its_first_step(self):
        owner = "skills/class-model/scripts/class_model.py"
        code, out = self.run_without_owner(owner)
        self.assertEqual(code, 1)
        self.assertIn(owner, out)
        self.assertNotIn(FIRST_STEP, out)

    def test_a_missing_owner_stops_the_run_with_no_draw_too(self):
        owner = "skills/class-model/scripts/class_model.py"
        code, out = self.run_without_owner(owner, "--no-draw")
        self.assertEqual(code, 1)
        self.assertIn(owner, out)
        self.assertNotIn(FIRST_STEP, out)


if __name__ == "__main__":
    unittest.main()
