"""Core unit tests for prd:change: baseline, impact, check, delta, fold, write_new, json_pointer.

Re-exports Fixture, ORDER, EDGES, CR_ID, writes_die_half_way, ups, and without_fcntl from
change_fixtures.py so test_gate.py, test_check.py, and downstream stage tests keep working.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import links as L  # noqa: E402
from change_fixtures import (  # noqa: E402, F401
    CR_ID,
    EDGES,
    Fixture,
    ORDER,
    REAL_ROOT,
    append_text,
    read_json,
    read_text,
    ups,
    without_fcntl,
    write_json,
    write_text,
    writes_die_half_way,
)
from check import check  # noqa: E402
from impact import compute_state  # noqa: E402

CR2 = {"_schema": L.CR_SCHEMA, "id": "CR-2", "entry_stages": ["requirements"]}


def setUpModule():
    # These tests cover trace and fold. No stage script exists in an empty root, so every stage reads as
    # not built and the gate never refuses. test_gate.py covers the gate.
    L.PRD_ROOT = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(L.PRD_ROOT)
    L.PRD_ROOT = REAL_ROOT


class BaselineSpecTests(unittest.TestCase):
    """baseline.py reads a links spec whose paths are relative to the spec's own folder."""

    def test_relative_paths_resolve_against_the_folder_of_the_spec(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        project = os.path.join(tmp, "project")
        os.makedirs(os.path.join(project, "design"))
        for sid in ORDER:
            write_json(os.path.join(project, "design", f"{sid}.json"), {"items": [{"id": f"{sid}-1"}]})
        spec = {
            "_schema": "prd.change-links-spec.v1", "project": "rel", "root": ".",
            "stages": {sid: [{"path": f"design/{sid}.json"}] for sid in ORDER},
            "links": [{"from": a, "to": b, "class": "inferred", "note": "test"} for a, b in EDGES],
        }
        spec_path = os.path.join(project, "links-spec.json")
        write_json(spec_path, spec)
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        done = subprocess.run(
            [sys.executable, os.path.join(HERE, "baseline.py"), "--spec", spec_path, "--out-dir", out],
            capture_output=True, text=True, cwd=tmp,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        manifest = read_json(done.stdout.splitlines()[0])
        real = os.path.realpath(project)
        self.assertEqual(os.path.realpath(manifest["root"]), real)
        for stage in manifest["stages"]:
            path = stage["artifacts"][0]["path"]
            self.assertTrue(os.path.isabs(path), path)
            self.assertEqual(os.path.realpath(path), os.path.join(real, "design", f"{stage['id']}.json"))


class BaselineEvidenceTests(unittest.TestCase):
    """A link whose evidence pointer is malformed is reported as an error of that link, exiting 1."""

    def test_a_malformed_evidence_pointer_is_reported_by_its_link_and_exits_1(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for sid in ORDER:
            write_json(os.path.join(tmp, f"{sid}.json"), {"items": [{"id": f"{sid}-1"}], "pin": "x"})
        first, second = EDGES[0]
        links = [{"from": a, "to": b, "class": "inferred", "note": "test"} for a, b in EDGES]
        links[0] = {
            "from": first, "to": second, "class": "pinned",
            "evidence": [{"kind": "sha256", "artifact": os.path.join(tmp, f"{second}.json"), "pointer": "pin"}],
        }
        spec = {
            "_schema": "prd.change-links-spec.v1", "project": "bad", "root": tmp,
            "stages": {sid: [{"path": os.path.join(tmp, f"{sid}.json")}] for sid in ORDER}, "links": links,
        }
        spec_path = os.path.join(tmp, "links-spec.json")
        write_json(spec_path, spec)
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        done = subprocess.run(
            [sys.executable, os.path.join(HERE, "baseline.py"), "--spec", spec_path, "--out-dir", out],
            capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertTrue(
            any(line.startswith("ERROR") and f"{first} -> {second}" in line and "pin" in line for line in done.stdout.splitlines()),
            done.stdout,
        )


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_clean_baseline_has_nothing_stale(self):
        st = compute_state(self.f.manifest)
        self.assertEqual(st["changed"], [])
        self.assertEqual(st["stale"], [])

    def test_fake_edit_marks_exactly_downstream(self):
        for sid in ORDER:
            fx = Fixture(tempfile.mkdtemp())
            path = fx.manifest["stages"][ORDER.index(sid)]["artifacts"][0]["path"]
            append_text(path, "\n")
            st = compute_state(fx.manifest)
            self.assertEqual(st["changed"], [sid])
            self.assertEqual(set(st["stale"]), L.downstream(EDGES, [sid]), sid)
            shutil.rmtree(fx.root)

    def test_behavior_edit_does_not_stale_parallel_branch(self):
        path = self.f.manifest["stages"][ORDER.index("use-case-behavior")]["artifacts"][0]["path"]
        append_text(path, "\n")
        st = compute_state(self.f.manifest)
        self.assertEqual(
            st["stale"],
            [
                "requirements", "form-function", "decision-network", "decision-triage",
                "house-of-quality", "class-model", "interface-matrix", "data-schema", "api-design",
                "interface-contract", "coding-guidelines", "test-strategy", "acceptance-suite",
                "verification-pack", "architecture-handoff", "slice-plans",
            ],
        )
        for sid in ("context-diagram", "use-cases", "data-flows", "decomposition", "ffbd", "n2", "fmea"):
            self.assertNotIn(sid, st["stale"])

    def test_entry_stage_stales_all_until_deltas_land(self):
        st = compute_state(self.f.manifest, self.f.cr)
        self.assertEqual(st["stale"], ORDER)
        self.f.run_full_change()
        st = compute_state(self.f.manifest, self.f.cr)
        self.assertEqual(st["stale"], [])

    def run_impact_writing_briefs(self, out_dir):
        import impact
        manifest, cr = os.path.join(self.tmp, "m.json"), os.path.join(self.tmp, "cr.json")
        write_json(manifest, self.f.manifest)
        write_json(cr, self.f.cr)
        argv = ["impact.py", "--manifest", manifest, "--cr", cr, "--write-briefs", out_dir]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            impact.main()

    def test_an_interrupted_brief_write_leaves_no_partial_brief_and_a_second_run_succeeds(self):
        out_dir = os.path.join(self.tmp, "briefs")
        os.makedirs(out_dir)
        with writes_die_half_way("change-impact"), contextlib.suppress(OSError, L.ChangeError, SystemExit):
            self.run_impact_writing_briefs(out_dir)
        self.run_impact_writing_briefs(out_dir)
        briefs = [n for n in os.listdir(out_dir) if n.startswith("change-impact")]
        self.assertEqual(len(briefs), 1, briefs)
        want = read_text(os.path.join(out_dir, briefs[0]))
        for name in os.listdir(out_dir):
            self.assertEqual(read_text(os.path.join(out_dir, name)), want, name)


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def codes(self):
        issues, _ = check(self.f.manifest, self.f.cr)
        return issues

    def test_baseline_passes(self):
        issues, _ = check(self.f.manifest)
        self.assertEqual(issues, [])

    def test_full_change_passes(self):
        self.f.run_full_change()
        self.assertEqual(self.codes(), [])

    def test_planted_dangling_record_fails_then_fix_passes(self):
        orphan = {"id": "FR-9001", "action": "add", "up": ["use-case-behavior-cr"]}
        self.f.run_full_change(overrides={"requirements": [self.f.chain_record("requirements"), orphan]})
        self.assertIn(("T3", "requirements FR-9001 reaches no slice plan"), self.codes())
        ff = self.f.chain_record("form-function", extra_up=["FR-9001"])
        self.f.run_full_change(start="form-function", overrides={"form-function": [ff]})
        self.assertEqual(self.codes(), [])

    def test_planted_bad_uplink_fails(self):
        bad = self.f.chain_record("ffbd", extra_up=["F.99"])
        self.f.run_full_change(overrides={"ffbd": [bad]})
        self.assertIn(("T1", "ffbd ffbd-cr up-link F.99 is in no upstream stage"), self.codes())

    def test_uplink_to_downstream_stage_fails(self):
        bad = self.f.chain_record("data-flows", extra_up=["requirements-1"])
        self.f.run_full_change(overrides={"data-flows": [bad]})
        self.assertIn(("T1", "data-flows data-flows-cr up-link requirements-1 is in no upstream stage"), self.codes())

    def test_unknown_slice_fails(self):
        rec = self.f.chain_record(L.SLICE_STAGE)
        rec["slice"] = "S42"
        self.f.run_full_change(overrides={L.SLICE_STAGE: [rec]})
        self.assertIn(("T4", "slice-plans-cr names slice S42, which the handoff does not define"), self.codes())

    def test_rewritten_upstream_delta_stales_downstream(self):
        self.f.run_full_change()
        self.f.write_delta("fmea", [self.f.chain_record("fmea")])
        found = self.codes()
        self.assertTrue(any(c == "P3" and t.startswith("requirements stale") for c, t in found), found)

    def test_edit_in_place_fails(self):
        self.f.run_full_change()
        path = self.f.manifest["stages"][ORDER.index("n2")]["artifacts"][0]["path"]
        append_text(path, "\n")
        self.assertTrue(any(c == "P1" for c, _ in self.codes()))

    def test_added_id_that_exists_fails(self):
        rec = self.f.chain_record("fmea")
        rec["id"] = "fmea-1"
        self.f.run_full_change(overrides={"fmea": [rec]})
        self.assertIn(("T5", "fmea fmea-1 is added but already exists in the stage"), self.codes())


class IdReaderTests(unittest.TestCase):
    def test_reads_id_keys_and_id_shaped_map_keys(self):
        doc = {
            "processes": {"P.1": "tenant-api"}, "externals": {"EXT.01": "Owner"},
            "engineering_characteristics": [{"ec_id": 1, "primary_pc_ids": ["PC.01"]}],
            "entries": [{"id": "DE.01", "name": "x"}], "flag": {"is_id": True},
        }
        ids = L.collect_ids(doc)
        self.assertTrue({"P.1", "EXT.01", "1", "DE.01"} <= ids)
        self.assertNotIn("True", ids)


class DeltaScriptTests(unittest.TestCase):
    """delta.py pins the current upstream hashes and refuses a stale upstream."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        self.m = os.path.join(self.tmp, "m.json")
        self.c = os.path.join(self.tmp, "cr.json")
        write_json(self.m, self.f.manifest)
        write_json(self.c, self.f.cr)
        self.script = os.path.join(HERE, "delta.py")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def delta(self, stage, records):
        rp = os.path.join(self.tmp, f"rec-{stage}.json")
        write_json(rp, records)
        return subprocess.run(
            [sys.executable, self.script, "--manifest", self.m, "--cr", self.c,
             "--stage", stage, "--records", rp, "--out-dir", self.tmp],
            capture_output=True, text=True,
        )

    def test_refuses_stale_upstream(self):
        done = self.delta("use-cases", [{"id": "uc-x", "up": ["CR-1"]}])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("BLOCKED: upstream stage context-diagram is stale", done.stdout + done.stderr)

    def test_pins_current_upstream(self):
        done = self.delta("context-diagram", [{"id": "ctx-x", "up": ["CR-1"]}])
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.delta("use-cases", [{"id": "uc-x", "up": ["ctx-x"]}])
        self.assertEqual(done.returncode, 0, done.stderr)
        doc = read_json(done.stdout.strip())
        paths = {os.path.basename(p["path"]) for p in doc["upstream"]}
        ctx_art = os.path.basename(self.f.manifest["stages"][ORDER.index("context-diagram")]["artifacts"][0]["path"])
        delta_name = os.path.basename([p for p in os.listdir(self.tmp) if p.startswith("change-delta-context-diagram")][0])
        self.assertEqual(paths, {ctx_art, delta_name})

    def test_refuses_a_record_with_an_unknown_action_and_writes_no_delta(self):
        done = self.delta("context-diagram", [{"id": "ctx-x", "action": "rename", "up": ["CR-1"]}])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ctx-x", done.stdout + done.stderr)
        self.assertIn("rename", done.stdout + done.stderr)
        self.assertEqual([p for p in os.listdir(self.tmp) if p.startswith("change-delta-")], [])

    def test_build_delta_refuses_a_record_with_an_unknown_action(self):
        from delta import build_delta
        with self.assertRaises(L.ChangeError) as ctx:
            build_delta(self.f.manifest, self.f.cr, "context-diagram", [{"id": "ctx-x", "action": "rename", "up": ["CR-1"]}])
        self.assertIn("ctx-x", str(ctx.exception))
        self.assertIn("rename", str(ctx.exception))


class FoldAndHashTests(unittest.TestCase):
    """Change 1: fold a closed change. Change 2: T7. Change 3: hashes on hand-written files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        self.f.manifest["project"] = "fx"
        self.mpath = os.path.join(self.tmp, "m0.json")
        write_json(self.mpath, self.f.manifest)
        self.crpath = os.path.join(self.tmp, "cr1.json")
        write_json(self.crpath, self.f.cr)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cr2_chain(self, manifest):
        chain = ["requirements"] + [s for s in ORDER if s in L.downstream(EDGES, ["requirements"])]
        for sid in chain:
            up = ["CR-2", "use-case-behavior-cr"] if sid == "requirements" else [f"{u}-cr2" for u in ups(sid) if u in chain]
            rec = {"id": f"{sid}-cr2", "action": "add", "up": up}
            if sid == L.SLICE_STAGE:
                plan = os.path.join(self.tmp, "slice-1-cr2.md")
                write_text(plan, "# Slice 1, CR-2 addendum\n")
                rec.update(slice="S1", plan_path=plan)
            self.f.write_delta(sid, [rec], manifest=manifest, cr=CR2)

    def folded(self, pins=()):
        from fold import fold
        self.f.run_full_change()
        new, issues = fold(self.f.manifest, self.mpath, self.f.cr, self.crpath, list(pins))
        self.assertEqual(issues, [])
        return new

    def test_cr2_cannot_see_cr1_before_fold(self):
        self.f.run_full_change()
        self.cr2_chain(self.f.manifest)
        found, _ = check(self.f.manifest, CR2)
        self.assertIn(("T1", "requirements requirements-cr2 up-link use-case-behavior-cr is in no upstream stage"), found)

    def test_cr2_sees_cr1_after_fold(self):
        new = self.folded()
        self.assertEqual(check(new)[0], [])
        self.cr2_chain(new)
        self.assertEqual(check(new, CR2)[0], [])

    def test_fold_catches_id_reuse_across_changes(self):
        new = self.folded()
        self.cr2_chain(new)
        self.f.write_delta("requirements", [{"id": "requirements-cr", "action": "add", "up": ["CR-2"]}], manifest=new, cr=CR2)
        found, _ = check(new, CR2)
        self.assertIn(("T5", "requirements requirements-cr is added but already exists in the stage"), found)

    def test_fold_refuses_failing_change(self):
        from fold import fold
        self.f.run_full_change(overrides={"ffbd": [self.f.chain_record("ffbd", extra_up=["F.99"])]})
        new, issues = fold(self.f.manifest, self.mpath, self.f.cr, self.crpath, [])
        self.assertIsNone(new)
        self.assertTrue(issues)

    def test_folded_change_cannot_be_rechecked(self):
        new = self.folded()
        self.assertEqual(check(new, self.f.cr)[0][0][0], "C1")

    def test_fold_runs_on_a_platform_with_no_fcntl_module(self):
        self.f.run_full_change()
        with without_fcntl():
            import fold
            argv = ["fold.py", "--manifest", self.mpath, "--cr", self.crpath, "--out-dir", self.tmp]
            out = io.StringIO()
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
                fold.main()
        self.assertIn(f"folded {CR_ID}", out.getvalue())
        self.assertEqual(len([n for n in os.listdir(self.tmp) if n.startswith("change-links-fx-")]), 1)

    @unittest.skipIf(importlib.util.find_spec("fcntl") is None, "this platform has no fcntl")
    def test_a_second_fold_waits_while_the_project_lock_is_held(self):
        import fold
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import fold\n"
            "with fold.project_lock(sys.argv[2], 'fx'):\n    print('held', flush=True)\n"
        )
        with fold.project_lock(self.tmp, "fx"):
            other = subprocess.Popen(
                [sys.executable, "-c", code, HERE, self.tmp],
                stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.addCleanup(other.kill)
            with self.assertRaises(subprocess.TimeoutExpired):
                other.wait(timeout=1.5)
        self.assertEqual(other.communicate(timeout=20)[0].strip(), "held")

    def test_pinned_report_edit_fails(self):
        report = os.path.join(self.tmp, "change-report.md")
        write_text(report, "# Report\n")
        new = self.folded([report])
        self.assertEqual(check(new)[0], [])
        append_text(report, "edited\n")
        self.assertIn(("P1", "pinned file edited or missing: change-report.md"), check(new)[0])

    def test_addendum_edit_after_delta_fails(self):
        self.f.run_full_change()
        self.assertEqual(check(self.f.manifest, self.f.cr)[0], [])
        st = compute_state(self.f.manifest, self.f.cr)
        plan = st["deltas"][L.SLICE_STAGE][-1]["doc"]["records"][0]["plan_path"]
        append_text(plan, "edited in place\n")
        found, _ = check(self.f.manifest, self.f.cr)
        self.assertIn(("T4", f"slice-plans-cr plan file edited after its delta: {os.path.basename(plan)}"), found)

    def test_requirement_cited_only_by_handoff_fails_t7(self):
        extra = {"id": "FR-9002", "action": "add", "up": ["use-case-behavior-cr"]}
        hand = self.f.chain_record("architecture-handoff", extra_up=["FR-9002"])
        self.f.run_full_change(
            overrides={"requirements": [self.f.chain_record("requirements"), extra], "architecture-handoff": [hand]}
        )
        found, _ = check(self.f.manifest, self.f.cr)
        self.assertIn(("T7", "requirements FR-9002 is cited by no form-function record"), found)
        self.assertNotIn(("T3", "requirements FR-9002 reaches no slice plan"), found)


class WriteNewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "change-delta-x.json")
        self.text = json.dumps({"records": list(range(50))}, indent=1) + "\n"

    def interrupted_write(self):
        with writes_die_half_way("change-delta-x"), contextlib.suppress(OSError, L.ChangeError, SystemExit):
            L.write_new(self.path, self.text)

    def test_interrupted_write_leaves_no_partial_file_at_the_final_path(self):
        self.interrupted_write()
        found = read_text(self.path) if os.path.exists(self.path) else None
        self.assertIn(found, (None, self.text))

    def test_write_after_an_interrupted_write_succeeds(self):
        self.interrupted_write()
        L.write_new(self.path, self.text)
        self.assertEqual(read_text(self.path), self.text)


class JsonPointerTests(unittest.TestCase):
    def test_a_slash_selects_the_empty_key(self):
        self.assertEqual(L.json_pointer({"": 1, "a": 2}, "/"), 1)

    def test_a_negative_array_index_is_refused(self):
        with self.assertRaises(ValueError):
            L.json_pointer({"a": [1, 2, 3]}, "/a/-1")

    def test_an_array_index_with_a_leading_zero_is_refused(self):
        with self.assertRaises(ValueError):
            L.json_pointer({"a": [1, 2, 3]}, "/a/01")

    def test_a_pointer_that_does_not_start_with_a_slash_is_refused(self):
        with self.assertRaises(ValueError):
            L.json_pointer({"a": {"b": 1}}, "a/b")

    def test_an_unknown_escape_is_refused(self):
        with self.assertRaises(ValueError):
            L.json_pointer({"a~2": 1}, "/a~2")

    def test_a_trailing_slash_looks_up_the_empty_key(self):
        with self.assertRaises(KeyError):
            L.json_pointer({"a": {"b": 1}}, "/a/")


class _TtyBuffer(io.StringIO):
    def isatty(self):
        return True


class FoldPromoHintTests(unittest.TestCase):
    """fold.py prints a one-line https://c1v.ai hint only on TTY output without PRD_NO_PROMO."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.f = Fixture(self.tmp)
        self.f.manifest["project"] = "fx"
        self.mpath = os.path.join(self.tmp, "m0.json")
        write_json(self.mpath, self.f.manifest)
        self.crpath = os.path.join(self.tmp, "cr1.json")
        write_json(self.crpath, self.f.cr)
        self.f.run_full_change()

    def _run_fold(self, stream, env_overrides):
        import fold
        argv = ["fold.py", "--manifest", self.mpath, "--cr", self.crpath, "--out-dir", self.tmp]
        env = {k: v for k, v in os.environ.items() if k != "PRD_NO_PROMO"}
        env.update(env_overrides)
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", argv):
            with contextlib.redirect_stdout(stream):
                fold.main()
        return stream.getvalue().splitlines()

    def test_tty_stdout_without_no_promo_prints_c1v_hint(self):
        lines = self._run_fold(_TtyBuffer(), {})
        self.assertEqual(len(lines), 4, lines)
        self.assertTrue(os.path.basename(lines[0]).startswith("change-links-fx-"), lines[0])
        self.assertIn("https://c1v.ai", lines[3])
        self.assertIn("PRD_NO_PROMO=1", lines[3])

    def test_non_tty_stdout_suppresses_c1v_hint(self):
        lines = self._run_fold(io.StringIO(), {})
        self.assertEqual(len(lines), 3, lines)
        self.assertFalse(any("https://c1v.ai" in line for line in lines), lines)

    def test_tty_stdout_with_no_promo_suppresses_c1v_hint(self):
        lines = self._run_fold(_TtyBuffer(), {"PRD_NO_PROMO": "1"})
        self.assertEqual(len(lines), 3, lines)
        self.assertFalse(any("https://c1v.ai" in line for line in lines), lines)


if __name__ == "__main__":
    unittest.main(verbosity=2)
