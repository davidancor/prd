"""Unit tests for skills/change/scripts/rule_engine.py."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402


class _FakeReport:
    def __init__(self) -> None:
        self.recorded: list[tuple] = []

    def rule(self, *args) -> None:
        self.recorded.append(("rule", *args))

    def per_record(self, *args) -> None:
        self.recorded.append(("per_record", *args))

    def not_run(self, *args) -> None:
        self.recorded.append(("not_run", *args))


class TestRuleEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def _write_json(self, folder: str, name: str, doc: object) -> str:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return path

    def test_not_run_carries_reason_and_str(self) -> None:
        exc = RE.NotRun("upstream context-diagram missing")
        self.assertEqual(exc.reason, "upstream context-diagram missing")
        self.assertEqual(str(exc), "upstream context-diagram missing")

    def test_rule_spec_guide_row_fallback(self) -> None:
        explicit = RE.RuleSpec(rule_id="R1", title="Title", guide_row="Row 1")
        titled = RE.RuleSpec(rule_id="R2", title="Title only")
        bare = RE.RuleSpec(rule_id="R3")
        self.assertEqual(explicit.resolved_guide_row(), "Row 1")
        self.assertEqual(titled.resolved_guide_row(), "Title only")
        self.assertEqual(bare.resolved_guide_row(), "R3")

    def test_run_rules_routes_stage_record_and_not_run(self) -> None:
        copy_dir = os.path.join(self.tmp, "copy")
        self._write_json(copy_dir, "context-model.json", {"system": {"name": "Shop"}})
        self._write_json(copy_dir, SC.PROVENANCE, {"change_records": ["EXT-2"]})
        report = SC.Report("context-diagram", __file__, copy_dir)

        def fail_not_run(_ctx):
            raise RE.NotRun("missing upstream")

        specs = (
            RE.RuleSpec("S.1", "stage", "Stage ok", lambda _c: [], "row-s1"),
            RE.RuleSpec("S.2", "stage", "Stage bad", lambda _c: ["/x"], "row-s2"),
            RE.RuleSpec("R.1", "record", "Rec check", lambda c: c["bad"], "row-r1"),
            RE.RuleSpec("S.3", "stage", "Skipped stage", fail_not_run, "row-s3"),
            RE.RuleSpec("R.2", "record", "Skipped rec", fail_not_run, "row-r2"),
        )
        RE.run_rules(report, specs, {"bad": ["EXT-1", "EXT-2"]})
        by_id = {r["rule_id"]: r for r in report.rules}
        self.assertEqual(by_id["S.1"]["status"], "pass")
        self.assertEqual(by_id["S.2"]["evidence"], ["/x"])
        self.assertEqual(by_id["R.1"]["evidence"], ["EXT-2"])
        self.assertEqual(by_id["R.1.baseline"]["evidence"], ["EXT-1"])
        self.assertTrue(by_id["S.3"]["not_run"])
        self.assertTrue(by_id["R.2.baseline"]["not_run"])

    def test_per_record_and_invalid_scope(self) -> None:
        fake = _FakeReport()
        spec = RE.RuleSpec(rule_id="R.9", scope="record", guide_row="row-9")
        RE.per_record(fake, spec, ("A", "B"))
        self.assertEqual(fake.recorded, [("per_record", "R.9", "row-9", ["A", "B"])])

        bad = RE.RuleSpec(rule_id="BAD", scope="unknown")
        with self.assertRaises(ValueError):
            RE.run_rules(fake, (bad,), {})

    def test_validate_json_schema_uses_zod_view_and_reports_errors(self) -> None:
        schema_path = SC.REPORT_SCHEMA_FILE
        valid_doc = SC.not_built_report("fmea", "skills/fmea/scripts/fmea.py")
        valid_doc["extra_key_allowed_by_zod_view"] = True
        self.assertEqual(RE.validate_json_schema(valid_doc, schema_path), [])

        invalid_doc = {"_schema": "wrong"}
        errors = RE.validate_json_schema(invalid_doc, schema_path)
        self.assertTrue(errors)
        self.assertTrue(any("/_schema" in e or "required" in e for e in errors))

    def test_upstream_store_reads_caches_and_raises_not_run(self) -> None:
        up_dir = os.path.join(self.tmp, "up-ctx")
        self._write_json(up_dir, "context-model.json", {"system": {"name": "Shop"}})
        store = RE.UpstreamStore({"context-diagram": up_dir})

        self.assertTrue(store.has("context-diagram"))
        self.assertFalse(store.has("use-cases"))
        self.assertEqual(store.path("context-diagram"), up_dir)
        self.assertIs(store.docs("context-diagram"), store.docs("context-diagram"))
        doc = store.one_doc("context-diagram", "context-model-*.json")
        self.assertEqual(doc["system"]["name"], "Shop")

        with self.assertRaises(RE.NotRun):
            store.path("use-cases")
        with self.assertRaises(RE.NotRun):
            store.one_doc("context-diagram", "use-case-model-*.json")

    def test_upstream_store_ambiguous_match_raises_bad_input(self) -> None:
        up_dir = os.path.join(self.tmp, "up-dup")
        for idx in (1, 2):
            self._write_json(up_dir, f"context-model-{idx}.json", {"a": idx})
        store = RE.UpstreamStore({"context-diagram": up_dir})
        with self.assertRaises(SC.BadInput):
            store.one_doc("context-diagram", "context-model-*.json")

    def test_rule_spec_default_check_is_noop(self) -> None:
        spec = RE.RuleSpec(rule_id="DEFAULT.1")
        self.assertEqual((spec.scope, spec.check({"any": 1})), ("stage", []))

    def test_run_rules_passes_none_record_result_as_empty(self) -> None:
        fake = _FakeReport()
        spec = RE.RuleSpec(rule_id="REC.NONE", scope="record", check=lambda _c: None, guide_row="row-none")
        RE.run_rules(fake, (spec,), {})
        self.assertEqual(fake.recorded, [("per_record", "REC.NONE", "row-none", [])])

    def test_upstream_store_empty_path_treated_as_absent(self) -> None:
        store = RE.UpstreamStore({"fmea": ""})
        self.assertFalse(store.has("fmea"))
        with self.assertRaises(RE.NotRun):
            store.path("fmea")

    def test_upstream_store_exact_pattern_without_wildcard(self) -> None:
        up_dir = os.path.join(self.tmp, "up-exact")
        self._write_json(up_dir, "context-model.json", {"system": {"name": "Exact"}})
        store = RE.UpstreamStore({"context-diagram": up_dir})
        self.assertEqual(store.one_doc("context-diagram", "context-model.json")["system"]["name"], "Exact")

    def test_validate_json_schema_caches_loaded_schema(self) -> None:
        RE._load_zod_schema.cache_clear()
        doc = SC.not_built_report("fmea", "skills/fmea/scripts/fmea.py")
        self.assertEqual(RE.validate_json_schema(doc, SC.REPORT_SCHEMA_FILE), [])
        self.assertEqual(RE.validate_json_schema(doc, SC.REPORT_SCHEMA_FILE), [])
        self.assertGreaterEqual(RE._load_zod_schema.cache_info().hits, 1)

    def test_is_trivial_shell_command_catches_wrappers_and_allows_real_runners(self) -> None:
        trivial_cmds = (
            "", "   ", None, "true", "/usr/bin/true", ":", "echo ok", "printf ok", "exit 0",
            "(true)", "{ true; }", "! false", "env -i true", "sh -ec 'exit 0'", 'bash -lc "exit 0"',
            "eval true", "time true", "test 1 -eq 1", "[ 1 -eq 1 ]", "python3 -c 'pass'",
            "TODO: add later", "TBD", "python3 -m pytest -q || true", "python3 -m pytest -q ; true",
            "exit 0 && python3 -m pytest -q", "python3 -m pytest -q &",
        )
        for cmd in trivial_cmds:
            self.assertTrue(RE.is_trivial_shell_command(cmd), repr(cmd))
        real_cmds = (
            "python3 -m pytest -q",
            "echo running && python3 -m pytest -q",
            "cd app && npm test -- price-import",
            "python3 skills/change/scripts/impact.py --manifest <m> --cr <cr>",
        )
        for cmd in real_cmds:
            self.assertFalse(RE.is_trivial_shell_command(cmd), repr(cmd))

    def test_activate_regenerated_changes_tracks_first_file_and_modified_records(self) -> None:
        old_p = self._write_json(self.tmp, "a.json", {"items": [{"id": "R1", "v": 1}, {"id": "R2", "v": 1}]})
        new_p = self._write_json(self.tmp, "c.json", {"items": [{"id": "R1", "v": 1}, {"id": "R2", "v": 2}, {"id": "R3", "v": 1}]})
        delta_p = self._write_json(self.tmp, "d.json", {
            "_schema": "prd.change-delta.v1", "stage": "fmea", "cr": "CR-1", "records": [],
            "regenerated": [{"path": new_p, "sha256": "0" * 64, "replaces": [old_p]}],
        })
        copy_dir = os.path.join(self.tmp, "copy-regen")
        self._write_json(copy_dir, "c.json", {"items": []})
        self._write_json(copy_dir, SC.PROVENANCE, {
            "cr": "CR-1", "change_records": [], "sources": [{"path": new_p}, {"path": delta_p}],
        })
        rep = SC.Report("fmea", __file__, copy_dir)
        RE.activate_regenerated_changes(rep, lambda d: {x["id"]: x for x in d.get("items", ())})
        self.assertEqual(rep.changed, ["R2", "R3"])


if __name__ == "__main__":
    unittest.main()
