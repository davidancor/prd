"""Tests for stage_contract.py: the canonical hash, the copy reader, the report and the command dispatch."""
import contextlib
import io
import json
import os
import shlex
import shutil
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
    ("0000000000000000", "0"), ("8000000000000000", "0"),
    ("0000000000000001", "5e-324"), ("8000000000000001", "-5e-324"),
    ("7fefffffffffffff", "1.7976931348623157e+308"), ("ffefffffffffffff", "-1.7976931348623157e+308"),
    ("4340000000000000", "9007199254740992"), ("c340000000000000", "-9007199254740992"),
    ("4430000000000000", "295147905179352830000"),
    ("44b52d02c7e14af5", "9.999999999999997e+22"), ("44b52d02c7e14af6", "1e+23"),
    ("44b52d02c7e14af7", "1.0000000000000001e+23"),
    ("444b1ae4d6e2ef4e", "999999999999999700000"), ("444b1ae4d6e2ef4f", "999999999999999900000"),
    ("444b1ae4d6e2ef50", "1e+21"),
    ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"), ("3eb0c6f7a0b5ed8d", "0.000001"),
    ("41b3de4355555553", "333333333.3333332"), ("41b3de4355555554", "333333333.33333325"),
    ("41b3de4355555555", "333333333.3333333"), ("41b3de4355555556", "333333333.3333334"),
    ("41b3de4355555557", "333333333.33333343"),
    ("becbf647612f3696", "-0.0000033333333333333333"),
    ("43143ff3c1cb0959", "1424953923781206.2"),
]


def dump(path, doc):
    with open(path, "w") as f:
        json.dump(doc, f)


def load(path):
    with open(path) as f:
        return json.load(f)


def bits(h):
    import struct
    return struct.unpack(">d", bytes.fromhex(h))[0]


class Canonical(unittest.TestCase):
    def test_rfc8785_numbers(self):
        for h, want in RFC_NUMBERS:
            self.assertEqual(SC.canonical(bits(h)), want, h)

    def test_float_that_is_whole_writes_like_javascript(self):
        self.assertEqual(SC.canonical(1.0), "1")
        self.assertEqual(SC.canonical(-0.0), "0")
        self.assertEqual(SC.canonical(1e21), "1e+21")
        self.assertEqual(SC.canonical(1e-7), "1e-7")
        self.assertEqual(SC.canonical(100.0), "100")
        self.assertEqual(SC.canonical(0.1), "0.1")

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
        self.assertEqual(SC.canonical("a\"b\\c\n\x01é "), '"a\\"b\\\\c\\n\\u0001é "')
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
                  "é\n\"\\ \U0001f600", {"ö": [1, 2.50, {"z": None, "a": True}], "A": "x", "\U0001f600": 1, "דּ": 2}]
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
        with open(p, "w") as f:
            f.write('{\n  "a": [1],\n  "b": 1.0\n}')
        self.assertEqual(SC.copy_sha256(self.tmp), a)

    def test_change_records_come_from_the_provenance(self):
        self.put("a.json", {})
        self.assertEqual(SC.change_records(self.tmp), [])
        self.put("merge-provenance.json", {"cr": "CR-1", "change_records": ["FM.9", "FM.10"]})
        self.assertEqual(SC.change_records(self.tmp), ["FM.9", "FM.10"])

    def test_missing_copy_is_bad_input(self):
        with self.assertRaises(SC.BadInput):
            SC.copy_docs(os.path.join(self.tmp, "nope"))

    def test_folder_with_no_data_file_is_bad_input(self):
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
        self.assertEqual(doc["check_id"], SC.sha256_bytes(__file__))

    def test_per_record_rule_splits_old_rows_from_change_rows(self):
        r = self.report()
        r.per_record("FMEA.R12", "FMEA.R12", ["FM.1"])
        doc = r.doc()
        by = {e["rule_id"]: e for e in doc["rules"]}
        self.assertEqual(by["FMEA.R12"]["class"], "record")
        self.assertEqual(by["FMEA.R12"]["status"], "pass")
        self.assertEqual(by["FMEA.R12.baseline"]["class"], "stage")
        self.assertEqual(by["FMEA.R12.baseline"]["status"], "fail")
        self.assertEqual(by["FMEA.R12.baseline"]["evidence"], ["FM.1"])
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 1})

    def test_per_record_rule_fails_the_record_class_on_a_change_row(self):
        r = self.report()
        r.per_record("FMEA.R12", "FMEA.R12", ["FM.2", "FM.1"])
        doc = r.doc()
        by = {e["rule_id"]: e for e in doc["rules"]}
        self.assertEqual(by["FMEA.R12"]["status"], "fail")
        self.assertEqual(by["FMEA.R12"]["evidence"], ["FM.2"])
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

    def test_rule_id_cannot_repeat(self):
        r = self.report()
        r.rule("FMEA.K1", "x", "stage", [])
        with self.assertRaises(ValueError):
            r.rule("FMEA.K1", "x", "stage", [])

    def test_problems_list_names_a_bad_field(self):
        doc = self.report().doc()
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
        return SC.main("ffbd", argv, self.legacy, **handlers)

    def test_legacy_check_keeps_its_own_exit_code(self):
        self.assertEqual(self.run_main(["check", "--ffbd", "x.json", "--flows", "f.json"]), 3)
        self.assertEqual(self.calls, [("legacy", ["check", "--ffbd", "x.json", "--flows", "f.json"])])

    def test_legacy_build_is_untouched(self):
        self.assertEqual(self.run_main(["build", "--spec", "s.json"]), 3)

    def test_contract_check_writes_the_report_and_maps_fail_to_1(self):
        dump(os.path.join(self.tmp, "ffbd-v1-1.json"), {"functions": []})
        out = os.path.join(self.tmp, "r", "report.json")

        def check(args, report):
            report.rule("FFBD.K1", "x", "stage", ["F.1"])
        code = self.run_main(["check", "--copy", self.tmp, "--report", out], check=check)
        self.assertEqual(code, 1)
        self.assertEqual(load(out)["stage"], "ffbd")
        self.assertEqual(self.calls, [])

    def test_contract_check_passes_with_0(self):
        dump(os.path.join(self.tmp, "a.json"), {})
        out = os.path.join(self.tmp, "report.json")
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out],
                                       check=lambda a, r: r.rule("FFBD.K1", "x", "stage", [])), 0)

    def test_bad_input_maps_to_2_and_writes_no_report(self):
        out = os.path.join(self.tmp, "report.json")

        def check(args, report):
            raise SC.BadInput("flows file is missing")
        dump(os.path.join(self.tmp, "a.json"), {})
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out], check=check), 2)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(self.run_main(["check", "--copy", os.path.join(self.tmp, "nope"), "--report", out],
                                       check=lambda a, r: None), 2)

    def test_report_is_never_overwritten(self):
        dump(os.path.join(self.tmp, "a.json"), {})
        out = os.path.join(self.tmp, "report.json")
        ok = lambda a, r: r.rule("FFBD.K1", "x", "stage", [])
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out], check=ok), 0)
        self.assertEqual(self.run_main(["check", "--copy", self.tmp, "--report", out], check=ok), 2)

    def test_upstream_copies_and_extra_flags_reach_the_handler(self):
        dump(os.path.join(self.tmp, "a.json"), {})
        seen = {}

        def check(args, report):
            seen.update(upstream=args.upstream, extra=args.extra)
        self.run_main(["check", "--copy", self.tmp, "--report", os.path.join(self.tmp, "r.json"),
                       "--upstream", "data-flows=/x/flows", "--upstream", "decomposition=/x/dec", "--extra", "value"],
                      check=check, check_flags=[("--extra", {})])
        self.assertEqual(seen, {"upstream": {"data-flows": "/x/flows", "decomposition": "/x/dec"}, "extra": "value"})

    def test_missing_handler_is_not_built(self):
        self.assertEqual(self.run_main(["draw", "--copy", self.tmp, "--out", os.path.join(self.tmp, "ffbd-1.openflow.json")]), 2)

    def test_draw_stamps_source_sha256_at_the_top_level(self):
        dump(os.path.join(self.tmp, "ffbd-v1-1.json"), {"functions": [1.0]})
        out = os.path.join(self.tmp, "ffbd-20261115T000000Z.openflow.json")

        def draw(args):
            return {"format": "openflowkit.scene", "pages": []}
        self.assertEqual(self.run_main(["draw", "--copy", self.tmp, "--out", out], draw=draw), 0)
        doc = load(out)
        self.assertEqual(doc["source_sha256"], SC.copy_sha256(self.tmp))
        self.assertEqual(SC.drawing_source(out), SC.copy_sha256(self.tmp))

    def test_draw_name_must_follow_the_contract(self):
        dump(os.path.join(self.tmp, "a.json"), {})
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
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = SC.main("ffbd", ["draw", "--copy", self.copy, "--out", self.out, *extra], lambda argv: 3,
                           draw=handler or (lambda args: SC.scene_from_ofk([("Page", self.DSL)], "Probe")))
        return code, stdout.getvalue(), stderr.getvalue()

    def settings(self, doc):
        path = os.path.join(self.tmp, "plans", "system-design", "prd-settings.json")
        os.makedirs(os.path.dirname(path))
        dump(path, doc)

    def test_a_viewer_file_lands_beside_the_scene_and_the_pass_line_names_it(self):
        for viewer, ext in (("mermaid", ".mmd"), ("plantuml", ".puml"), ("drawio", ".drawio"), ("excalidraw", ".excalidraw")):
            self.out = os.path.join(self.tmp, viewer, "ffbd-20261115T000000Z.openflow.json")
            self.stem = self.out[:-len(".openflow.json")]
            code, stdout, _ = self.run_draw("--viewer", viewer)
            with self.subTest(viewer):
                self.assertEqual(code, 0, stdout)
                self.assertEqual(sorted(os.listdir(os.path.dirname(self.out))), sorted([os.path.basename(self.out), os.path.basename(self.stem) + ext]))
                self.assertTrue(stdout.rstrip().endswith(f"viewer file {self.stem}{ext}"), stdout)
                scene = load(self.out)
                self.assertNotIn("_pages", scene)
                self.assertEqual(scene["source_sha256"], SC.copy_sha256(self.copy))
                self.assertIsNone(SC._VIEWER)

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
        with open(self.stem + ".mmd", "w") as f:
            f.write("mine")
        code, _, stderr = self.run_draw("--viewer", "mermaid")
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", stderr)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(open(self.stem + ".mmd").read(), "mine")

    def test_a_viewer_that_fails_leaves_no_scene(self):
        self.settings({"viewer": "custom", "custom_command": "no-such-command-anywhere"})
        code, _, stderr = self.run_draw()
        self.assertEqual(code, 2)
        self.assertIn("did not run", stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_a_scene_with_no_pages_writes_no_viewer_file_and_passes(self):
        code, stdout, _ = self.run_draw("--viewer", "mermaid", handler=lambda args: {"format": "openflowkit.scene", "pages": []})
        self.assertEqual(code, 0)
        self.assertEqual(os.listdir(os.path.dirname(self.out)), [os.path.basename(self.out)])
        self.assertNotIn("viewer file", stdout)

    def test_the_viewer_is_a_draw_flag_only(self):
        code = None
        with contextlib.redirect_stderr(io.StringIO()):
            code = SC.main("ffbd", ["check", "--copy", self.copy, "--report", os.path.join(self.tmp, "r.json"), "--viewer", "mermaid"],
                           lambda argv: 3, check=lambda args, report: None)
        self.assertEqual(code, 2)

    def test_the_settings_file_picks_the_viewer_when_there_is_no_flag(self):
        self.settings({"version": 1, "viewer": "plantuml", "mode": "new", "custom_command": None})
        code, stdout, _ = self.run_draw()
        self.assertEqual(code, 0, stdout)
        self.assertTrue(os.path.exists(self.stem + ".puml"))

    def test_a_custom_viewer_runs_the_command_of_the_settings_file(self):
        script = os.path.join(self.tmp, "convert_script")
        with open(script, "w") as f:
            f.write("import json, sys\ndoc = json.load(sys.stdin)\nopen(sys.argv[1], 'w').write(doc['pages'][0]['name'])\n")
        self.settings({"viewer": "custom", "custom_command": f"{shlex.quote(sys.executable)} {shlex.quote(script)}"})
        code, stdout, _ = self.run_draw()
        self.assertEqual(code, 0, stdout)
        self.assertEqual(open(self.stem + ".out").read(), "Page")
        self.assertTrue(stdout.rstrip().endswith(f"viewer file {self.stem}.out"))

    def test_the_flag_beats_the_settings_file(self):
        self.settings({"viewer": "plantuml"})
        code, stdout, _ = self.run_draw("--viewer", "mermaid")
        self.assertEqual(code, 0, stdout)
        self.assertTrue(os.path.exists(self.stem + ".mmd"))
        self.assertFalse(os.path.exists(self.stem + ".puml"))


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

    def test_a_viewer_other_than_openflowkit_never_runs_npx(self):
        with mock.patch.object(SC, "_VIEWER", ("mermaid", None)), mock.patch("subprocess.run", side_effect=AssertionError("npx must not run")):
            scene = SC.scene_from_ofk([("One", 'flowchart right\na = "A"\n')], "Probe")
        self.assertEqual(len(scene["_pages"]), 1)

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
        self.assertEqual(scene["format"], "openflowkit.scene")
        self.assertEqual(scene["name"], "Probe")
        self.assertEqual([p["name"] for p in scene["pages"]], ["First", "Second"])
        self.assertEqual(len({p["id"] for p in scene["pages"]}), 2)
        self.assertTrue(all(p["id"].startswith(scene["id"] + ":page-") for p in scene["pages"]))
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


if __name__ == "__main__":
    unittest.main()
