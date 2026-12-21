"""Tests for grade.py. Each test builds a manifest from the Parcel example in a temp folder."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GRADE = os.path.join(HERE, "grade.py")
SKILL = os.path.dirname(HERE)
EXAMPLE = os.path.join(SKILL, "examples", "parcel")
BASELINE = os.path.join(SKILL, "scripts", "baseline.py")


class GradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = os.path.realpath(tmp.name)
        for name in ("design", "change"):
            shutil.copytree(os.path.join(EXAMPLE, name), os.path.join(self.work, name))
        shutil.copy2(os.path.join(EXAMPLE, "links-spec.json"), os.path.join(self.work, "links-spec.json"))
        r = subprocess.run([sys.executable, BASELINE, "--spec", "links-spec.json", "--out-dir", "change"],
                           cwd=self.work, capture_output=True, text=True)
        self.manifest = os.path.join(self.work, r.stdout.splitlines()[0].strip())

    def write(self, name, text):
        path = os.path.join(self.work, "out", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def grade(self, *args):
        r = subprocess.run([sys.executable, GRADE, "--manifest", self.manifest, *args],
                           cwd=self.work, capture_output=True, text=True)
        return json.loads(r.stdout)["A20_no_checkpoint_word"]

    def test_a20_fails_when_no_output_is_given(self):
        self.assertFalse(self.grade()["passed"])

    def test_a20_fails_when_every_output_folder_is_missing(self):
        self.assertFalse(self.grade("--outputs", os.path.join(self.work, "nowhere"))["passed"])

    def test_a20_fails_when_every_listed_file_is_missing(self):
        listing = self.write("files.txt", os.path.join(self.work, "missing.md") + "\n")
        self.assertFalse(self.grade("--files", listing)["passed"])

    def test_a20_fails_when_the_only_output_is_a_file_type_it_does_not_read(self):
        self.write("picture.png", "no word here")
        self.assertFalse(self.grade("--outputs", os.path.join(self.work, "out"))["passed"])

    def test_a20_counts_only_the_files_it_read(self):
        self.write("note.md", "A clean note.\n")
        self.write("picture.png", "ignored")
        result = self.grade("--outputs", os.path.join(self.work, "out"))
        self.assertEqual((result["passed"], result["evidence"]), (True, "1 files scanned"))

    def test_a20_fails_on_a_file_that_holds_the_word(self):
        path = self.write("note.md", "A Check" + "point note.\n")
        result = self.grade("--outputs", os.path.join(self.work, "out"))
        self.assertEqual((result["passed"], result["evidence"]), (False, [path]))


if __name__ == "__main__":
    unittest.main()
