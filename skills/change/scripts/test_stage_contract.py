"""Tests for stage_contract.py: canonical hash, copy reader, report, StageSpec, DrawContext and check_id."""
import contextlib
import io
import json
import os
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stage_contract as SC  # noqa: E402

REPORT_SCHEMA = os.path.join(os.path.dirname(HERE), "references", "stage-report.schema.json")

# RFC 8785 appendix B: IEEE 754 bits, expected text.
RFC_NUMBERS = [
    ("0000000000000000", "0"), ("8000000000000000", "0"), ("0000000000000001", "5e-324"),
    ("8000000000000001", "-5e-324"), ("7fefffffffffffff", "1.7976931348623157e+308"),
    ("ffefffffffffffff", "-1.7976931348623157e+308"), ("4340000000000000", "9007199254740992"),
    ("c340000000000000", "-9007199254740992"), ("4430000000000000", "295147905179352830000"),
    ("44b52d02c7e14af5", "9.999999999999997e+22"), ("44b52d02c7e14af6", "1e+23"),
    ("44b52d02c7e14af7", "1.0000000000000001e+23"), ("444b1ae4d6e2ef4e", "999999999999999700000"),
    ("444b1ae4d6e2ef4f", "999999999999999900000"), ("444b1ae4d6e2ef50", "1e+21"),
    ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"), ("3eb0c6f7a0b5ed8d", "0.000001"),
    ("41b3de4355555553", "333333333.3333332"), ("41b3de4355555554", "333333333.33333325"),
    ("41b3de4355555555", "333333333.3333333"), ("41b3de4355555556", "333333333.3333334"),
    ("41b3de4355555557", "333333333.33333343"), ("becbf647612f3696", "-0.0000033333333333333333"),
    ("43143ff3c1cb0959", "1424953923781206.2"),
]


def dump(path, doc):
    with open(path, "w") as f:
        json.dump(doc, f)


def load(path):
    with open(path) as f:
        return json.load(f)


def read_text(path):
    with open(path) as f:
        return f.read()


def write_text(path, text):
    with open(path, "w") as f:
        f.write(text)


def bits(h):
    return struct.unpack(">d", bytes.fromhex(h))[0]


class Canonical(unittest.TestCase):
    def test_rfc8785_numbers(self):
        for h, want in RFC_NUMBERS:
            self.assertEqual(SC.canonical(bits(h)), want, h)

    def test_float_that_is_whole_writes_like_javascript(self):
        for val, want in ((1.0, "1"), (-0.0, "0"), (1e21, "1e+21"), (1e-7, "1e-7"), (100.0, "100"), (0.1, "0.1")):
            self.assertEqual(SC.canonical(val), want)

    def test_int_above_2_53_rounds_like_a_double(self):
        self.assertEqual(SC.canonical(2 ** 53 + 1), "9007199254740992")
        self.assertEqual(SC.canonical(10 ** 22), "1e+22")
        self.assertEqual(SC.canonical(123), "123")

    def test_nan_and_infinity_are_refused(self):
        for v in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                SC.canonical(v)

    def test_keys_sort_by_utf16_code_units(self):
        doc = {"€": "Euro Sign", "\r": "Carriage Return", "דּ": "Hebrew Letter Dalet With Dagesh",
               "1": "One", "\U0001f600": "Emoji: Grinning Face", "\u0080": "Control", "ö": "Latin Small Letter O With Diaeresis"}
        text = SC.canonical(doc)
        order = [json.loads(text)[k] for k in json.loads(text)]
        self.assertEqual(order, ["Carriage Return", "One", "Control", "Latin Small Letter O With Diaeresis", "Euro Sign",
                                 "Emoji: Grinning Face", "Hebrew Letter Dalet With Dagesh"])

    def test_strings_escape_like_json_stringify(self):
        self.assertEqual(SC.canonical("a\"b\\c\n\x01é\u2028"), '"a\\"b\\\\c\\n\\u0001é\u2028"')
        self.assertEqual(SC.canonical("\x7f/"), '"\x7f/"')

    def test_no_spaces_and_literals(self):
        self.assertEqual(SC.canonical({"b": [1, True, None, False], "a": {}}), '{"a":{},"b":[1,true,null,false]}')

    def test_key_order_does_not_change_the_hash(self):
        self.assertEqual(SC.sha256_canonical({"a": 1, "b": [1.0, 2]}), SC.sha256_canonical({"b": [1, 2.0], "a": 1.0}))

    def test_non_string_key_is_refused(self):
        with self.assertRaises(ValueError):
            SC.canonical({1: "x"})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_equals_javascript_on_mixed_values(self):
        values = [0.1, 1.0, -0.0, 1e21, 1e-7, 2 ** 53 + 1, 123456789012345680000, 5e-324, 0.000001, 1.5e300,
                  "é\n\"\\\u2028\U0001f600", {"ö": [1, 2.50, {"z": None, "a": True}], "A": "x", "\U0001f600": 1, "דּ": 2}]
        js = ("const c=v=>v===null||typeof v!=='object'?JSON.stringify(v):Array.isArray(v)?`[${v.map(c).join(',')}]`:"
              "`{${Object.keys(v).sort().map(k=>`${JSON.stringify(k)}:${c(v[k])}`).join(',')}}`;"
              "process.stdout.write(c(JSON.parse(require('fs').readFileSync(0,'utf8'))))")
        out = subprocess.run(["node", "-e", js], input=json.dumps(values), capture_output=True, text=True, check=True).stdout
        self.assertEqual(SC.canonical(values), out)


class Copy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def put(self, name, doc):
        p = os.path.join(self.tmp, name)
        dump(p, doc)
        return p

    def test_folder_hash_leaves_out_the_provenance(self):
        self.put("ffbd-v1-2026-11-12.json", {"functions": [{"id": "F.1"}]})
        a = SC.copy_sha256(self.tmp)
        self.put("merge-provenance.json", {"cr": "CR-1", "change_records": ["F.9"], "sources": [{"path": "x"}]})
        self.assertEqual(SC.copy_sha256(self.tmp), a)
        self.put("ffbd-v1-2026-11-12.json", {"functions": [{"id": "F.2"}]})
        self.assertNotEqual(SC.copy_sha256(self.tmp), a)

    def test_one_file_and_its_folder_hash_the_same(self):
        p = self.put("n2-chart-1.json", {"interfaces": []})
        self.assertEqual(SC.copy_sha256(p), SC.copy_sha256(self.tmp))

    def test_reformatting_a_file_does_not_change_the_hash(self):
        p = self.put("a.json", {"b": 1, "a": [1.0]})
        a = SC.copy_sha256(self.tmp)
        write_text(p, '{\n  "a": [1],\n  "b": 1.0\n}')
        self.assertEqual(SC.copy_sha256(self.tmp), a)

    def test_change_records_come_from_the_provenance(self):
        self.put("a.json", {})
        self.assertEqual(SC.change_records(self.tmp), [])
        self.put("merge-provenance.json", {"cr": "CR-1", "change_records": ["FM.9", "FM.10"]})
        self.assertEqual(SC.change_records(self.tmp), ["FM.9", "FM.10"])

    def test_missing_copy_and_empty_folder_are_bad_input(self):
        with self.assertRaises(SC.BadInput):
            SC.copy_docs(os.path.join(self.tmp, "nope"))
        with self.assertRaises(SC.BadInput):
            SC.copy_docs(self.tmp)


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        dump(os.path.join(self.tmp, "fmea-spec-1.json"), {"rows": [{"id": "FM.1"}, {"id": "FM.2"}]})
        dump(os.path.join(self.tmp, "merge-provenance.json"), {"cr": "CR-9", "change_records": ["FM.2"]})

    def report(self):
        return SC.Report("fmea", __file__, self.tmp)

    def test_sample_report_validates_against_the_schema_file(self):
        import jsonschema
        r = self.report()
        r.rule("FMEA.K1", "FMEA.K1", "stage", [])
        r.rule("FMEA.K2", "FMEA.K2", "stage", ["FM.1"])
        doc = r.doc()
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(doc)
        self.assertEqual(SC.report_problems(doc), [])
        self.assertEqual(doc["verdict"], "fail")
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 1})
        self.assertEqual(doc["change_records"], ["FM.2"])
        self.assertEqual(doc["copy"]["sha256"], SC.copy_sha256(self.tmp))
        self.assertEqual(doc["check_id"], SC.compute_check_id(__file__))

    def test_rule_and_not_run_support_three_arg_form_defaulting_guide_row(self):
        r = self.report()
        r.rule("FMEA.K1", "stage", [])
        r.not_run("FMEA.K5", "stage", "blocked")
        by = {e["rule_id"]: e for e in r.doc()["rules"]}
        self.assertEqual(by["FMEA.K1"]["guide_row"], "FMEA.K1")
        self.assertEqual((by["FMEA.K5"]["guide_row"], by["FMEA.K5"]["not_run"]), ("FMEA.K5", True))
        with self.assertRaises(TypeError):
            r.rule("FMEA.BAD", "only-one")

    def test_per_record_rule_splits_old_rows_from_change_rows(self):
        r = self.report()
        r.per_record("FMEA.R12", "FMEA.R12", ["FM.1"])
        doc = r.doc()
        by = {e["rule_id"]: e for e in doc["rules"]}
        self.assertEqual((by["FMEA.R12"]["class"], by["FMEA.R12"]["status"]), ("record", "pass"))
        self.assertEqual((by["FMEA.R12.baseline"]["class"], by["FMEA.R12.baseline"]["status"], by["FMEA.R12.baseline"]["evidence"]),
                         ("stage", "fail", ["FM.1"]))
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 1})

    def test_per_record_rule_fails_the_record_class_on_a_change_row(self):
        r = self.report()
        r.per_record("FMEA.R12", "FMEA.R12", ["FM.2", "FM.1"])
        doc = r.doc()
        by = {e["rule_id"]: e for e in doc["rules"]}
        self.assertEqual((by["FMEA.R12"]["status"], by["FMEA.R12"]["evidence"]), ("fail", ["FM.2"]))
        self.assertEqual(doc["counts"], {"record_failures": 1, "stage_failures": 1})

    def test_stage_failures_count_evidence_items(self):
        r = self.report()
        r.rule("FMEA.K2", "x", "stage", ["FM.1", "FM.2", "FM.3"])
        r.rule("FMEA.K3", "x", "stage", True)
        self.assertEqual(r.doc()["counts"]["stage_failures"], 4)

    def test_rule_that_could_not_run_is_a_counted_failure_marked_not_run(self):
        import jsonschema
        r = self.report()
        r.not_run("FMEA.K5", "x", "stage", "K2 must pass first")
        r.rule("FMEA.K2", "x", "stage", ["FM.1"])
        doc = r.doc()
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(doc)
        self.assertEqual(SC.report_problems(doc), [])
        k5 = {e["rule_id"]: e for e in doc["rules"]}["FMEA.K5"]
        self.assertEqual((k5["status"], k5["not_run"], k5["evidence"]), ("fail", True, ["K2 must pass first"]))
        self.assertNotIn("not_run", {e["rule_id"]: e for e in doc["rules"]}["FMEA.K2"])
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 2})

    def test_per_record_rule_that_could_not_run_marks_both_entries(self):
        r = self.report()
        r.not_run("FMEA.K6", "x", "record", "needs --scales")
        by = {e["rule_id"]: e for e in r.doc()["rules"]}
        self.assertEqual((by["FMEA.K6"]["class"], by["FMEA.K6"]["status"]), ("record", "pass"))
        self.assertEqual((by["FMEA.K6.baseline"]["class"], by["FMEA.K6.baseline"]["not_run"]), ("stage", True))

    def test_rule_id_cannot_repeat_and_problems_name_bad_field(self):
        r = self.report()
        r.rule("FMEA.K1", "x", "stage", [])
        with self.assertRaises(ValueError):
            r.rule("FMEA.K1", "x", "stage", [])
        doc = r.doc()
        doc["rules"] = [{"rule_id": "A", "guide_row": "x", "class": "other", "status": "pass", "evidence": []}]
        self.assertTrue(any("class" in p for p in SC.report_problems(doc)))

    def test_not_built_report_is_one_stage_failure(self):
        doc = SC.not_built_report("handoff", "skills/handoff/scripts/handoff.py")
        import jsonschema
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(doc)
        self.assertEqual(doc["check_id"], "not-built")
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 1})
        self.assertEqual(doc["rules"][0]["rule_id"], "HANDOFF.NOT_BUILT")
        self.assertIn("not built", doc["rules"][0]["evidence"][0])


class Dispatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.calls = []

    def legacy(self, argv):
        self.calls.append(("legacy", list(argv)))
        return 3

    def run_main(self, argv, **handlers):
        spec = SC.StageSpec(stage="ffbd", script=__file__, other_commands=self.legacy, **handlers)
        return SC.run(spec, argv)

    def test_legacy_commands_keep_their_exit_code(self):
        self.assertEqual(self.run_main(["check", "--ffbd", "x.json", "--flows", "f.json"]), 3)
        self.assertEqual(self.calls, [("legacy", ["check", "--ffbd", "x.json", "--flows", "f.json"])])
        self.assertEqual(self.run_main(["build", "--spec", "s.json"]), 3)

    def test_contract_check_writes_the_report_and_maps_verdict(self):
        dump(os.path.join(self.tmp, "ffbd-v1-1.json"), {"functions": []})
        out = os.path.join(self.tmp, "r", "report.json")
        code = self.run_main(["check", "--copy", self.tmp, "--report", out],
                             check=lambda a, r: r.rule("FFBD.K1", "x", "stage", ["F.1"]))
        self.assertEqual((code, load(out)["stage"], self.calls), (1, "ffbd", []))
        out2 = os.path.join(self.tmp, "r", "pass.json")
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out2],
                                       check=lambda a, r: r.rule("FFBD.K1", "x", "stage", [])), 0)

    def test_bad_input_and_overwrite_map_to_2(self):
        out = os.path.join(self.tmp, "report.json")
        dump(os.path.join(self.tmp, "a.json"), {})

        def fail_check(args, report):
            raise SC.BadInput("flows file is missing")
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out], check=fail_check), 2)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(self.run_main(["check", "--copy", os.path.join(self.tmp, "nope"), "--report", out],
                                       check=lambda a, r: None), 2)
        ok = lambda a, r: r.rule("FFBD.K1", "x", "stage", [])
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out], check=ok), 0)
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out], check=ok), 2)

    def test_upstream_copies_and_extra_flags_reach_the_handler(self):
        dump(os.path.join(self.tmp, "a.json"), {})
        seen = {}
        self.run_main(["check", "--copy", self.tmp, "--report", os.path.join(self.tmp, "r.json"),
                       "--upstream", "data-flows=/x/flows", "--upstream", "decomposition=/x/dec", "--extra", "value"],
                      check=lambda args, r: seen.update(upstream=args.upstream, extra=args.extra),
                      check_flags=[("--extra", {})])
        self.assertEqual(seen, {"upstream": {"data-flows": "/x/flows", "decomposition": "/x/dec"}, "extra": "value"})

    def test_draw_missing_handler_source_sha256_and_name_check(self):
        self.assertEqual(self.run_main(["draw", "--copy", self.tmp, "--out", os.path.join(self.tmp, "ffbd-1.openflow.json")]), 2)
        dump(os.path.join(self.tmp, "ffbd-v1-1.json"), {"functions": [1.0]})
        out = os.path.join(self.tmp, "ffbd-20261115T000000Z.openflow.json")
        self.assertEqual(self.run_main(["draw", "--copy", self.tmp, "--out", out],
                                       draw=lambda a: {"format": "openflowkit.scene", "pages": []}), 0)
        self.assertEqual(load(out)["source_sha256"], SC.copy_sha256(self.tmp))
        self.assertEqual(SC.drawing_source(out), SC.copy_sha256(self.tmp))
        self.assertEqual(self.run_main(["draw", "--copy", self.tmp, "--out", os.path.join(self.tmp, "picture.json")],
                                       draw=lambda a: {"pages": []}), 2)


class DrawViewer(unittest.TestCase):
    """The --viewer flag of draw: where the viewer file goes, what the PASS line says, and what is refused."""
    DSL = 'flowchart right\ntitle: Probe\na = "A"\nb = "B"\na -> b : "go"\n'

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.copy = os.path.join(self.tmp, "copy")
        os.makedirs(self.copy)
        dump(os.path.join(self.copy, "ffbd-v1-1.json"), {"functions": [1.0]})
        self.out = os.path.join(self.tmp, "out", "ffbd-20261115T000000Z.openflow.json")
        self.stem = self.out[:-len(".openflow.json")]
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("PRD_VIEWER", None)
        old = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)

    def run_draw(self, *extra, handler=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        draw_fn = handler or (lambda args: SC.scene_from_ofk([("Page", self.DSL)], "Probe"))
        spec = SC.StageSpec(stage="ffbd", script=__file__, other_commands=lambda argv: 3, draw=draw_fn)
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = SC.run(spec, ["draw", "--copy", self.copy, "--out", self.out, *extra])
        return code, stdout.getvalue(), stderr.getvalue()

    def settings(self, doc):
        path = os.path.join(self.tmp, "plans", "system-design", "prd-settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        dump(path, doc)

    def custom_viewer(self, body):
        script = os.path.join(self.tmp, "convert_script")
        write_text(script, body)
        self.settings({"viewer": "custom", "custom_command": f"{shlex.quote(sys.executable)} {shlex.quote(script)}"})

    def final_files(self):
        folder = os.path.dirname(self.out)
        return sorted(n for n in os.listdir(folder) if n.startswith(os.path.basename(self.stem))) if os.path.isdir(folder) else []

    def test_a_viewer_file_lands_beside_the_scene_and_the_pass_line_names_it(self):
        for viewer, ext in (("mermaid", ".mmd"), ("plantuml", ".puml"), ("drawio", ".drawio"), ("excalidraw", ".excalidraw")):
            self.out = os.path.join(self.tmp, viewer, "ffbd-20261115T000000Z.openflow.json")
            self.stem = self.out[:-len(".openflow.json")]
            code, stdout, _ = self.run_draw("--viewer", viewer)
            with self.subTest(viewer):
                self.assertEqual(code, 0, stdout)
                self.assertEqual(sorted(os.listdir(os.path.dirname(self.out))),
                                 sorted([os.path.basename(self.out), os.path.basename(self.stem) + ext]))
                self.assertTrue(stdout.rstrip().endswith(f"viewer file {self.stem}{ext}"), stdout)
                scene = load(self.out)
                self.assertNotIn("_pages", scene)
                self.assertEqual(scene["source_sha256"], SC.copy_sha256(self.copy))
                self.assertIsNone(SC._DRAW_CTX.get())

    def test_none_and_openflowkit_write_no_viewer_file(self):
        for viewer in ("none", "openflowkit"):
            self.out = os.path.join(self.tmp, viewer, "ffbd-20261115T000000Z.openflow.json")
            with self.subTest(viewer), mock.patch("shutil.which", return_value=None):
                code, stdout, _ = self.run_draw("--viewer", viewer)
                self.assertEqual(code, 0, stdout)
                self.assertEqual(os.listdir(os.path.dirname(self.out)), [os.path.basename(self.out)])
                self.assertNotIn("viewer file", stdout)

    def test_an_unknown_viewer_is_bad_input_and_writes_nothing(self):
        code, _, stderr = self.run_draw("--viewer", "visio")
        self.assertEqual(code, 2)
        self.assertIn("visio", stderr)
        self.assertFalse(os.path.exists(os.path.dirname(self.out)))

    def test_a_viewer_file_in_the_way_stops_the_draw_before_the_scene_is_written(self):
        os.makedirs(os.path.dirname(self.out))
        write_text(self.stem + ".mmd", "mine")
        code, _, stderr = self.run_draw("--viewer", "mermaid")
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", stderr)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(read_text(self.stem + ".mmd"), "mine")

    def test_a_viewer_that_fails_or_has_no_pages_behaves_cleanly(self):
        self.settings({"viewer": "custom", "custom_command": "no-such-command-anywhere"})
        code, _, stderr = self.run_draw()
        self.assertEqual((code, os.path.exists(self.out)), (2, False))
        self.assertIn("did not run", stderr)
        code, stdout, _ = self.run_draw("--viewer", "mermaid", handler=lambda args: {"format": "openflowkit.scene", "pages": []})
        self.assertEqual((code, os.listdir(os.path.dirname(self.out))), (0, [os.path.basename(self.out)]))
        self.assertNotIn("viewer file", stdout)

    def test_the_viewer_flag_is_draw_only_and_settings_and_flag_precedence_work(self):
        with contextlib.redirect_stderr(io.StringIO()):
            spec = SC.StageSpec(stage="ffbd", script=__file__, other_commands=lambda argv: 3,
                                check=lambda args, report: None)
            code = SC.run(spec, ["check", "--copy", self.copy, "--report", os.path.join(self.tmp, "r.json"),
                                 "--viewer", "mermaid"])
        self.assertEqual(code, 2)
        self.settings({"version": 1, "viewer": "plantuml", "mode": "new", "custom_command": None})
        code, stdout, _ = self.run_draw()
        self.assertEqual((code, os.path.exists(self.stem + ".puml")), (0, True), stdout)
        self.out = os.path.join(self.tmp, "override", "ffbd-20261115T000000Z.openflow.json")
        self.stem = self.out[:-len(".openflow.json")]
        code, stdout, _ = self.run_draw("--viewer", "mermaid")
        self.assertEqual((code, os.path.exists(self.stem + ".mmd"), os.path.exists(self.stem + ".puml")), (0, True, False))

    def test_a_custom_viewer_runs_the_command_of_the_settings_file(self):
        self.custom_viewer("import json, sys\ndoc = json.load(sys.stdin)\n"
                           "with open(sys.argv[1], 'w') as f: f.write(doc['pages'][0]['name'])\n")
        code, stdout, _ = self.run_draw()
        self.assertEqual((code, read_text(self.stem + ".out")), (0, "Page"), stdout)
        self.assertTrue(stdout.rstrip().endswith(f"viewer file {self.stem}.out"))

    def test_a_viewer_command_that_dies_while_writing_leaves_neither_file_and_a_second_draw_succeeds(self):
        marker = os.path.join(self.tmp, "second-run")
        self.custom_viewer("import os, sys\n"
                           f"if os.path.exists({marker!r}):\n"
                           "    with open(sys.argv[1], 'w') as f: f.write('whole')\n    sys.exit(0)\n"
                           f"with open({marker!r}, 'w'): pass\n"
                           "with open(sys.argv[1], 'w') as f: f.write('half')\nsys.exit(1)\n")
        self.assertEqual((self.run_draw()[0], self.final_files()), (2, []))
        code, stdout, _ = self.run_draw()
        self.assertEqual(code, 0, stdout)
        self.assertEqual(self.final_files(), [os.path.basename(self.out), os.path.basename(self.stem) + ".out"])
        self.assertEqual(read_text(self.stem + ".out"), "whole")

    def test_a_write_error_on_the_viewer_file_leaves_no_scene_and_a_second_draw_succeeds(self):
        real_open = open

        def failing_open(path, *args, **kwargs):
            if ".mmd" in os.path.basename(str(path)) and any(m in (args[0] if args else kwargs.get("mode", "r")) for m in "wx"):
                raise OSError(28, "No space left on device")
            return real_open(path, *args, **kwargs)
        with mock.patch("builtins.open", failing_open), contextlib.suppress(OSError):
            self.run_draw("--viewer", "mermaid")
        self.assertEqual(self.final_files(), [])
        code, stdout, _ = self.run_draw("--viewer", "mermaid")
        self.assertEqual(code, 0, stdout)
        self.assertEqual(self.final_files(), sorted([os.path.basename(self.out), os.path.basename(self.stem) + ".mmd"]))


class ZodView(unittest.TestCase):
    def test_closed_objects_open_at_every_depth_and_the_source_is_untouched(self):
        schema = {"type": "object", "additionalProperties": False, "required": ["a"],
                  "properties": {"a": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                 "properties": {"additionalProperties": {"type": "string"}}}},
                                 "m": {"type": "object", "additionalProperties": {"type": "number"}}}}
        view = SC.zod_view(schema)
        self.assertNotIn("additionalProperties", view)
        self.assertNotIn("additionalProperties", view["properties"]["a"]["items"])
        self.assertEqual(view["properties"]["a"]["items"]["properties"], {"additionalProperties": {"type": "string"}})
        self.assertEqual(view["properties"]["m"]["additionalProperties"], {"type": "number"})
        self.assertEqual(view["required"], ["a"])
        self.assertIs(schema["additionalProperties"], False)

    def test_unknown_key_passes_and_a_missing_required_key_fails(self):
        import jsonschema
        schema = {"type": "object", "additionalProperties": False, "required": ["a"], "properties": {"a": {"type": "integer"}}}
        v = jsonschema.Draft7Validator(SC.zod_view(schema))
        self.assertEqual(list(v.iter_errors({"a": 1, "design_calls": ["CR-1.a"]})), [])
        self.assertEqual(len(list(v.iter_errors({"design_calls": []}))), 1)


class Scene(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"PRD_VIEWER": "openflowkit"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_without_npx_the_scene_is_built_in_python_and_carries_its_pages(self):
        a = 'flowchart right\ntitle: First\na = "A"\nb = "B"\na -> b : "go"\n'
        b = 'flowchart right\ntitle: Second\ngroup g = "G" {\n  c = "C"\n}\n'
        with mock.patch("shutil.which", return_value=None), mock.patch("subprocess.run", side_effect=AssertionError("npx must not run")):
            scene = SC.scene_from_ofk([("First", a), ("Second", b)], "Probe")
        self.assertEqual((scene["format"], scene["name"]), ("openflowkit.scene", "Probe"))
        self.assertEqual([p["name"] for p in scene["pages"]], ["First", "Second"])
        self.assertTrue(all(p["id"] == f"{scene['id']}:page-{n}" for n, p in enumerate(scene["pages"], 1)))
        self.assertEqual([(name, g["title"]) for name, g in scene["_pages"]], [("First", "First"), ("Second", "Second")])
        self.assertIn("A", [n["content"].get("label") for p in scene["pages"] for n in p["nodes"]])

    def test_draw_context_and_contextvar_skip_npx_for_non_openflowkit(self):
        dsl = [("One", 'flowchart right\na = "A"\n')]
        with mock.patch("subprocess.run", side_effect=AssertionError("npx must not run")):
            scene = SC.DrawContext("mermaid").scene_from_ofk(dsl, "Probe")
            self.assertEqual(len(scene["_pages"]), 1)
            tok = SC._DRAW_CTX.set(SC.DrawContext("plantuml"))
            try:
                self.assertEqual(len(SC.scene_from_ofk(dsl, "Probe")["_pages"]), 1)
            finally:
                SC._DRAW_CTX.reset(tok)
        self.assertIsNone(SC._DRAW_CTX.get())

    def test_the_environment_picks_the_viewer_when_main_did_not(self):
        with mock.patch.dict(os.environ, {"PRD_VIEWER": "mermaid"}), mock.patch("subprocess.run", side_effect=AssertionError("npx must not run")):
            self.assertIn("_pages", SC.scene_from_ofk([("One", 'flowchart right\na = "A"\n')], "Probe"))

    def test_dsl_the_python_reader_refuses_is_bad_input_without_npx(self):
        with mock.patch("shutil.which", return_value=None), self.assertRaises(SC.BadInput) as raised:
            SC.scene_from_ofk([("Bad", "%% ofk 1\nflowchart right\ntitle: X\nA --> \n")], "Probe")
        self.assertIn("line 4", str(raised.exception))

    @unittest.skipUnless(shutil.which("npx"), "npx is not installed")
    def test_the_npx_path_carries_the_pages_and_skips_them_when_the_python_reader_cannot_parse(self):
        scene = SC.scene_from_ofk([("One", 'flowchart right\ntitle: One\na = "A"\nb = "B"\na -> b\n')], "Probe")
        self.assertEqual([name for name, _ in scene["_pages"]], ["One"])
        scene = SC.scene_from_ofk([("Two", "%% ofk 1\nflowchart right\ntitle: Two\nA[Start] --> B[End]\n")], "Probe")
        self.assertNotIn("_pages", scene)
        self.assertEqual(len(scene["pages"]), 1)

    @unittest.skipUnless(shutil.which("npx"), "npx is not installed")
    def test_two_diagrams_become_two_pages_of_one_document(self):
        a = "%% ofk 1\nflowchart right\ntitle: First\nA[Start] --> B[End]\n"
        b = "%% ofk 1\nflowchart right\ntitle: Second\nC[One] --> D[Two]\n"
        scene = SC.scene_from_ofk([("First", a), ("Second", b)], "Probe")
        self.assertEqual((scene["format"], scene["name"]), ("openflowkit.scene", "Probe"))
        self.assertEqual([p["name"] for p in scene["pages"]], ["First", "Second"])
        self.assertEqual(len({p["id"] for p in scene["pages"]}), 2)
        labels = [n["content"].get("label") for p in scene["pages"] for n in p["nodes"]]
        for want in ("A", "B", "C", "D"):
            self.assertIn(want, labels)

    @unittest.skipUnless(shutil.which("npx"), "npx is not installed")
    def test_broken_dsl_is_bad_input(self):
        with self.assertRaises(SC.BadInput):
            SC.scene_from_ofk([("Bad", "%% ofk 1\nflowchart right\ntitle: X\nA --> \n")], "Probe")

    def test_nothing_to_draw_is_bad_input(self):
        with self.assertRaises(SC.BadInput):
            SC.scene_from_ofk([], "Probe")


class ArtifactNames(unittest.TestCase):
    STAMP = "20261204T010203Z"
    BUILDER_NAMES = [
        ("data-flows-v1-*.json", "data-flows-v1"), ("decomposition-plane-v1-*.json", "decomposition-plane-v1"),
        ("decomposition-functions-v1-*.json", "decomposition-functions-v1"), ("ffbd-v1-*.json", "ffbd-v1"),
        ("n2-spec-*.json", "n2-spec"), ("fmea-spec-*.json", "fmea-spec"),
    ]

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_one_doc_finds_builder_and_stamped_names_and_rejects_duplicates(self):
        for pattern, stem in self.BUILDER_NAMES:
            with self.subTest(pattern=pattern):
                self.assertEqual(SC.one_doc({f"{stem}.json": {"w": 1}}, pattern), {"w": 1})
                self.assertEqual(SC.one_doc({f"{stem}-{self.STAMP}.json": {"w": 2}}, pattern), {"w": 2})
        for docs, pat in (({"ffbd-v1.json": {}, f"ffbd-v1-{self.STAMP}.json": {}}, "ffbd-v1-*.json"),
                          ({f"n2-spec-{self.STAMP}.json": {}, "n2-spec-20261205T000000Z.json": {}}, "n2-spec-*.json")):
            with self.assertRaises(SC.BadInput) as raised:
                SC.one_doc(docs, pat)
            for name in docs:
                self.assertIn(name, str(raised.exception))

    def test_check_accepts_a_copy_that_holds_the_name_the_builder_wrote(self):
        dump(os.path.join(self.tmp, "n2-spec.json"), {"rows": []})
        out, seen = os.path.join(self.tmp, "report.json"), []

        def check(args, report):
            seen.append(SC.one_doc(args.docs, "n2-spec-*.json"))
            report.rule("N2.K1", "N2.K1", "stage", [])
        spec = SC.StageSpec(stage="n2", script=__file__, other_commands=lambda argv: 3, check=check)
        code = SC.run(spec, ["check", "--copy", self.tmp, "--report", out])
        self.assertEqual((code, seen), (0, [{"rows": []}]))


class OutOfScope(unittest.TestCase):
    SECTION = {"section": "synthesis documents", "rules": ["FMEA.K5"],
               "reason": "the first run has no synthesis source", "owner": "design lead"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        dump(os.path.join(self.tmp, "fmea-spec-1.json"), {"rows": [{"id": "FM.1"}]})
        self.report_path = os.path.join(self.tmp, "reports", "report.json")

    def declare(self, *sections):
        dump(os.path.join(self.tmp, "out-of-scope.json"), {"_schema": "prd.out-of-scope.v1", "sections": list(sections)})

    def run_check(self, check):
        out = io.StringIO()
        spec = SC.StageSpec(stage="fmea", script=__file__, other_commands=lambda argv: 3, check=check)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = SC.run(spec, ["check", "--copy", self.tmp, "--report", self.report_path])
        return code, out.getvalue()

    @staticmethod
    def blocked_rule(args, report):
        report.rule("FMEA.K1", "FMEA.K1", "stage", [])
        report.not_run("FMEA.K5", "FMEA.K5", "stage", "needs --scales")

    def test_out_of_scope_section_clears_failure_and_records_metadata(self):
        import jsonschema
        self.declare(self.SECTION)
        code, printed = self.run_check(self.blocked_rule)
        doc = load(self.report_path)
        self.assertEqual((code, doc["verdict"], doc["counts"]), (0, "pass", {"record_failures": 0, "stage_failures": 0}))
        row = {r["rule_id"]: r for r in doc["rules"]}["FMEA.K5"]
        self.assertEqual((row["status"], row["evidence"]), ("out_of_scope", []))
        self.assertEqual(row["out_of_scope"], {"section": "synthesis documents", "reason": "the first run has no synthesis source",
                                               "owner": "design lead"})
        self.assertNotIn("not_run", row)
        jsonschema.Draft7Validator(load(REPORT_SCHEMA)).validate(doc)
        self.assertEqual(SC.report_problems(doc), [])
        self.assertTrue(printed.startswith("PASS fmea: 2 rules, record failures 0, stage failures 0, out of scope 1."), printed)

    def test_per_record_and_outside_rules_and_missing_fields(self):
        self.declare({**self.SECTION, "rules": ["FMEA.R12"]})
        self.run_check(lambda args, report: report.per_record("FMEA.R12", "FMEA.R12", ["FM.1"]))
        by = {r["rule_id"]: r for r in load(self.report_path)["rules"]}
        self.assertEqual((by["FMEA.R12"]["status"], by["FMEA.R12.baseline"]["status"]), ("out_of_scope", "out_of_scope"))
        self.report_path = os.path.join(self.tmp, "reports", "r2.json")
        self.declare(self.SECTION)

        def check_outside(args, report):
            report.rule("FMEA.K2", "FMEA.K2", "stage", ["FM.1"])
            report.not_run("FMEA.K5", "FMEA.K5", "stage", "needs --scales")
        code, _ = self.run_check(check_outside)
        self.assertEqual((code, load(self.report_path)["counts"]["stage_failures"]), (1, 1))
        for drop in ("owner", "reason"):
            self.report_path = os.path.join(self.tmp, "reports", f"bad-{drop}.json")
            self.declare({k: v for k, v in self.SECTION.items() if k != drop})
            self.assertEqual((self.run_check(self.blocked_rule)[0], os.path.exists(self.report_path)), (2, False))


class ReportSchema(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        dump(os.path.join(self.tmp, "fmea-spec-1.json"), {"rows": [{"id": "FM.1"}]})
        r = SC.Report("fmea", __file__, self.tmp)
        r.source("skills/fmea/references/standard.md", "abc1234", "0" * 64)
        r.rule("FMEA.K1", "FMEA.K1", "stage", [])
        self.doc = r.doc()

    def test_schema_problems_detect_invalid_fields(self):
        self.assertEqual(SC.report_problems(self.doc), [])
        cases = [
            (lambda d: d.__setitem__("copy", {}), "copy"),
            (lambda d: d["copy"].__setitem__("sha256", "not-a-hash"), "copy"),
            (lambda d: d.__setitem__("sources", [{"path": "x", "commit": "a"}]), "sources/0"),
            (lambda d: d.__setitem__("sources", ["x"]), "sources/0"),
            (lambda d: d["counts"].__setitem__("stage_failures", -1), "stage_failures"),
            (lambda d: d.__setitem__("check_id", "fmea"), "check_id"),
            (lambda d: d.__setitem__("note", "extra"), "note"),
            (lambda d: d["rules"][0].__setitem__("severity", "high"), "severity"),
        ]
        for mutate, needle in cases:
            doc = json.loads(json.dumps(self.doc))
            mutate(doc)
            probs = SC.report_problems(doc)
            self.assertTrue(any(needle in p for p in probs), (needle, probs))


class ApplyInput(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.manifest = os.path.join(self.tmp, "change-links-p-20261204T000000Z.json")
        dump(self.manifest, {"_schema": "prd.change-links.v1", "stages": [], "links": []})
        self.records = os.path.join(self.tmp, "records.json")
        dump(self.records, [{"id": "F.1", "up": ["CR-9"], "body": {}}])
        self.cr = os.path.join(self.tmp, "change-request-CR-9-20261204T000000Z.json")

    def run_apply(self):
        err = io.StringIO()
        argv = ["apply", "--manifest", self.manifest, "--cr", "CR-9", "--records", self.records, "--out-dir", self.tmp]
        spec = SC.StageSpec(stage="ffbd", script=__file__, other_commands=lambda a: 3,
                            apply=lambda records, args: [])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = SC.run(spec, argv)
        return code, err.getvalue()

    def test_bad_cr_and_bad_manifest_are_bad_input(self):
        write_text(self.cr, "{not json")
        code, err = self.run_apply()
        self.assertEqual(code, 2)
        self.assertIn("BAD INPUT ffbd apply", err)
        dump(self.cr, ["CR-9"])
        self.assertEqual(self.run_apply()[0], 2)
        dump(self.manifest, ["not", "a", "manifest"])
        dump(self.cr, {"_schema": "prd.change-request.v1", "id": "CR-9", "entry_stages": []})
        self.assertEqual(self.run_apply()[0], 2)


class StageSpecAndCheckId(unittest.TestCase):
    """StageSpec, SC.run(), DrawContext binding, and closure-based compute_check_id."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.sdir = os.path.join(self.tmp, "stage_pkg")
        os.makedirs(self.sdir)
        self.entry = os.path.join(self.sdir, "stage_entry.py")
        self.sibling = os.path.join(self.sdir, "helper_mod.py")
        self.test_sib = os.path.join(self.sdir, "test_helper.py")
        self.fixtures = os.path.join(self.sdir, "change_fixtures.py")
        self.schema = os.path.join(self.tmp, "pinned.schema.json")
        write_text(self.entry, "V = 1\n")
        write_text(self.sibling, "H = 1\n")
        write_text(self.test_sib, "T = 1\n")
        write_text(self.fixtures, "F = 1\n")
        dump(self.schema, {"type": "object"})

    def test_compute_check_id_tracks_entry_sibling_kernel_and_schema_and_ignores_tests(self):
        base = SC.compute_check_id(self.entry, (self.schema,))
        write_text(self.test_sib, "T = 2\n")
        write_text(self.fixtures, "F = 2\n")
        self.assertEqual(SC.compute_check_id(self.entry, (self.schema,)), base)
        write_text(self.entry, "V = 2\n")
        after_entry = SC.compute_check_id(self.entry, (self.schema,))
        self.assertNotEqual(after_entry, base)
        write_text(self.sibling, "H = 2\n")
        after_sib = SC.compute_check_id(self.entry, (self.schema,))
        self.assertNotEqual(after_sib, after_entry)
        dump(self.schema, {"type": "object", "additionalProperties": False})
        after_schema = SC.compute_check_id(self.entry, (self.schema,))
        self.assertNotEqual(after_schema, after_sib)
        real_read = SC._read_bytes
        target_kernel = os.path.realpath(SC.__file__)

        def tweaked(path):
            return real_read(path) + (b"\n#x" if os.path.realpath(path) == target_kernel else b"")
        with mock.patch.object(SC, "_read_bytes", side_effect=tweaked):
            self.assertNotEqual(SC.compute_check_id(self.entry, (self.schema,)), after_schema)
        with self.assertRaises(FileNotFoundError):
            SC.compute_check_id(os.path.join(self.sdir, "missing.py"))

    def test_check_id_is_invariant_across_relocation_relative_and_symlink_schemas_and_parser_refuses_abbrev(self):
        reloc = os.path.join(self.tmp, "relocated")
        shutil.copytree(self.sdir, os.path.join(reloc, "stage_pkg"))
        reloc_schema = os.path.join(reloc, "pinned.schema.json")
        shutil.copyfile(self.schema, reloc_schema)
        want = SC.compute_check_id(self.entry, (self.schema,))
        self.assertEqual(SC.compute_check_id(os.path.join(reloc, "stage_pkg", "stage_entry.py"), (reloc_schema,)), want)
        alias = os.path.join(self.tmp, "other.json")
        os.symlink(os.path.basename(self.schema), alias)
        self.assertEqual(SC.compute_check_id(self.entry, (alias,)), want)
        old_cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old_cwd)
        self.assertEqual(SC.compute_check_id(self.entry, (os.path.basename(self.schema),)), want)
        spec = SC.StageSpec(stage="demo", script=self.entry, check=lambda a, r: None, check_flags=(("--drawing", {"default": None}),))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(SC.run(spec, ["check", "--copy", self.tmp, "--report", os.path.join(self.tmp, "r.json"), "--drawin", "x"]), 2)

    def test_run_with_stage_spec_pins_schema_files_and_binds_draw_context(self):
        copy_dir = os.path.join(self.tmp, "copy")
        os.makedirs(copy_dir)
        dump(os.path.join(copy_dir, "demo.json"), {"ok": True})
        rep_path = os.path.join(self.tmp, "rep.json")
        out_path = os.path.join(self.tmp, "demo-20261226T000000Z.openflow.json")
        seen_ctx = []

        def draw_ok(args):
            seen_ctx.append((args.draw_ctx, SC._DRAW_CTX.get()))
            return args.draw_ctx.scene_from_ofk([("P", 'flowchart right\na = "A"\n')], "Demo")
        spec = SC.StageSpec(stage="demo", script=self.entry, check=lambda a, r: r.rule("D.1", "stage", []),
                            draw=draw_ok, other_commands=lambda av: 7, schema_files=(self.schema,))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SC.run(spec, ["check", "--copy", copy_dir, "--report", rep_path]), 0)
            self.assertEqual(SC.run(spec, ["draw", "--copy", copy_dir, "--out", out_path, "--viewer", "mermaid"]), 0)
        self.assertEqual(load(rep_path)["check_id"], SC.compute_check_id(self.entry, (self.schema,)))
        self.assertEqual(seen_ctx, [(SC.DrawContext("mermaid", None), SC.DrawContext("mermaid", None))])
        self.assertIsNone(SC._DRAW_CTX.get())
        with mock.patch.object(sys, "argv", ["stage_entry.py", "legacy"]):
            self.assertEqual(SC.run(spec), 7)

    def test_run_resets_draw_context_when_draw_handler_raises(self):
        copy_dir = os.path.join(self.tmp, "copy")
        os.makedirs(copy_dir)
        dump(os.path.join(copy_dir, "demo.json"), {"ok": True})
        out_path = os.path.join(self.tmp, "demo-20261226T000001Z.openflow.json")

        def draw_fail(args):
            raise SC.BadInput("boom")
        spec = SC.StageSpec(stage="demo", script=self.entry, draw=draw_fail)
        with contextlib.redirect_stderr(io.StringIO()):
            code = SC.run(spec, ["draw", "--copy", copy_dir, "--out", out_path, "--viewer", "mermaid"])
        self.assertEqual(code, 2)
        self.assertIsNone(SC._DRAW_CTX.get())


if __name__ == "__main__":
    unittest.main()
