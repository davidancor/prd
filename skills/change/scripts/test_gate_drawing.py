"""Tests for drawing rules, drawing binding, regenerated files, stale bases, new stages and real designs.

Split from test_gate.py to keep each test module focused and compact. Run: python3 test_gate_drawing.py
"""
import contextlib
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_gate import (  # noqa: E402
    Base, CHANGE_ERR, CR_ID, EDGES, FAKE, GateFixture, L, ORDER, SC, dump, load,
)


class DrawingTests(Base):
    drawing = ("ffbd",)

    def draw(self, cr=True, stamp="20261115T000000Z"):
        from merge import write_copy
        folder = write_copy(self.f.manifest, "ffbd", self.f.cr if cr else None,
                            os.path.join(self.tmp, f"copy-{stamp}"), stages_path=self.f.stages)
        out = os.path.join(self.tmp, f"ffbd-{stamp}.openflow.json")
        subprocess.run([sys.executable, os.path.join(self.f.prd, "skills/ffbd/scripts/stage.py"), "draw",
                        "--copy", folder, "--out", out], check=True, capture_output=True)
        return out

    def test_stage_never_drawn_counts_one_stage_failure_and_folds(self):
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"]["ffbd"]["count"]), ([], 1))
        self.assertNotIn("ffbd", new.get("drawings", {}))

    def test_matching_drawing_is_listed_and_clears_the_failure(self):
        self.f.change({"ffbd": [{"id": "ffbd-n1", "body": {"x": 1.0}}]})
        out = self.draw()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        d = new["drawings"]["ffbd"]
        self.assertEqual((d["path"], d["sha256"]), (out, L.sha256_file(out)))
        self.assertEqual(d["source_sha256"], SC.drawing_source(out))
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 0)

    def test_data_change_with_no_redraw_refuses_the_fold(self):
        old = self.draw(cr=False)
        self.f.manifest["drawings"] = {"ffbd": {"path": old, "sha256": L.sha256_file(old),
                                                "source_sha256": SC.drawing_source(old)}}
        self.f.change({"ffbd": [{"id": "ffbd-n1", "body": {"x": 1}}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G4"])
        self.assertIn("ffbd data changed and no drawing matches", issues[0][1])

    def test_key_reorder_with_no_value_change_still_folds(self):
        self.f.change({"ffbd": [{"id": "ffbd-n1", "body": {"a": 1, "b": 2.0}}]})
        self.draw()
        path = sorted(p for p in os.listdir(self.tmp) if p.startswith("change-delta-ffbd-"))[-1]
        path = os.path.join(self.tmp, path)
        doc = load(path)
        doc["records"][-1]["body"] = {"b": 2, "a": 1.0}
        dump(path, doc)
        for sid in ORDER[ORDER.index("ffbd") + 1:]:
            cited = ["ffbd-n1"] if ("ffbd", sid) in EDGES else []
            self.f.write_delta(sid, [self.f.chain_record(sid, extra_up=cited)], stages_path=self.f.stages)
        old = self.draw(cr=False, stamp="20261114T000000Z")
        self.f.manifest["drawings"] = {"ffbd": {"path": old, "sha256": L.sha256_file(old),
                                                "source_sha256": SC.drawing_source(old)}}
        self.assertEqual(self.f.fold()[1], [])

    def test_edited_drawing_no_longer_counts(self):
        self.f.change()
        out = self.draw()
        doc = load(out)
        doc["source_sha256"] = "f" * 64
        dump(out, doc)
        new, _ = self.f.fold()
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 1)

    def test_drawing_with_no_pages_does_not_count_though_its_source_hash_matches(self):
        self.f.change()
        out = self.draw()
        doc = load(out)
        del doc["pages"]
        dump(out, doc)
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"]["ffbd"]["count"]), ([], 1))
        self.assertNotIn("ffbd", new.get("drawings", {}))

    def test_drawing_with_an_empty_page_list_does_not_count_though_its_source_hash_matches(self):
        self.f.change()
        out = self.draw()
        doc = load(out)
        doc["pages"] = []
        dump(out, doc)
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"]["ffbd"]["count"]), ([], 1))
        self.assertNotIn("ffbd", new.get("drawings", {}))


FAKE_VISUAL = textwrap.dedent('''
    import json, os, sys
    sys.path.insert(0, %(here)r)
    import stage_contract as SC
    STAGE = %(stage)r

    def check(args, report):
        SC.one_doc(args.docs, STAGE + ".json")
        if not args.drawing:
            report.not_run("X.VIS", "fixture", "stage", "no drawing passed")
            return
        with open(args.drawing) as f:
            scene = json.load(f)
        bad = [p["id"] for p in scene.get("pages", []) if p.get("visual_bad")]
        report.rule("X.VIS", "fixture", "stage", bad)

    def draw(args):
        doc = SC.one_doc(args.docs, STAGE + ".json")
        bad = any(e.get("visual_bad") for e in doc.get("items", []))
        return {"format": "openflowkit.scene", "pages": [{"id": "p1", "nodes": [], "visual_bad": bad}]}

    if __name__ == "__main__":
        spec = SC.StageSpec(stage=STAGE, script=__file__, other_commands=lambda argv: 3, check=check, draw=draw,
                            check_flags=(("--drawing", {"default": None}),))
        sys.exit(SC.run(spec, sys.argv[1:]))
''')


class DrawingBindingTests(Base):
    """Gate.measure() resolves the copy-matched drawing before check() and passes --drawing."""
    built = ("ffbd",)
    drawing = ("ffbd",)

    def setUp(self):
        super().setUp()
        d = load(self.f.stages)
        for s in d["stages"]:
            if s["id"] == "ffbd":
                s["drawing_check"] = True
        dump(self.f.stages, d)
        p = os.path.join(self.f.prd, "skills/ffbd/scripts/stage.py")
        with open(p, "w") as f:
            f.write(FAKE_VISUAL % {"here": HERE, "stage": "ffbd"})

    def draw(self, cr=True, stamp="20261115T000000Z", folder=None):
        from merge import write_copy
        copy_dir = write_copy(self.f.manifest, "ffbd", self.f.cr if cr else None,
                              os.path.join(self.tmp, f"copy-{stamp}"), stages_path=self.f.stages)
        out = os.path.join(folder or self.tmp, f"ffbd-{stamp}.openflow.json")
        subprocess.run([sys.executable, os.path.join(self.f.prd, "skills/ffbd/scripts/stage.py"), "draw",
                        "--copy", copy_dir, "--out", out], check=True, capture_output=True)
        return out

    def test_measure_binds_drawing_before_check_and_fails_g3_on_visual_regression(self):
        base_dir = os.path.join(self.tmp, "archived-baseline")
        os.makedirs(base_dir)
        base_draw = self.draw(cr=False, stamp="20261114T000000Z", folder=base_dir)
        self.f.manifest["drawings"] = {
            "ffbd": {"path": base_draw, "sha256": L.sha256_file(base_draw), "source_sha256": SC.drawing_source(base_draw)}
        }
        self.f.change({"ffbd": [{"id": "ffbd-n1", "body": {"visual_bad": True}}]})
        self.draw(cr=True, stamp="20261115T000000Z")
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G3"])
        self.assertIn("X.VIS", issues[0][1])

    def test_measure_binds_baseline_pinned_drawing_and_passes_clean_visual_cr(self):
        base_dir = os.path.join(self.tmp, "archived-baseline")
        os.makedirs(base_dir)
        base_draw = self.draw(cr=False, stamp="20261114T000000Z", folder=base_dir)
        self.f.manifest["drawings"] = {
            "ffbd": {"path": base_draw, "sha256": L.sha256_file(base_draw), "source_sha256": SC.drawing_source(base_draw)}
        }
        self.f.change({"ffbd": [{"id": "ffbd-n1", "body": {"visual_bad": False}}]})
        cr_draw = self.draw(cr=True, stamp="20261115T000000Z")
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["drawings"]["ffbd"]["path"], os.path.abspath(cr_draw))
        self.assertEqual((new["stage_failures"]["ffbd"]["count"], new["stage_failures"]["ffbd"]["not_run"]), (0, 0))

    def test_drawing_rejected_in_manifest_stage_inputs_and_incoming_stage_inputs(self):
        from gate import Gate
        with self.assertRaises(CHANGE_ERR) as ctx:
            Gate(self.f.manifest, self.f.stages, self.f.prd, stage_inputs={"ffbd": {"drawing": "/tmp/x.openflow.json"}})
        self.assertIn("Gate.measure()", str(ctx.exception))
        self.f.manifest["stage_inputs"] = {"ffbd": {"drawing": "/tmp/x.openflow.json"}}
        with self.assertRaises(CHANGE_ERR) as ctx2:
            Gate(self.f.manifest, self.f.stages, self.f.prd)
        self.assertIn("Gate.measure()", str(ctx2.exception))
        self.f.manifest["stage_inputs"] = {"ffbd": {"drawin": "/tmp/x.openflow.json"}}
        with self.assertRaises(CHANGE_ERR) as ctx3:
            Gate(self.f.manifest, self.f.stages, self.f.prd)
        self.assertIn("declares no input named drawin", str(ctx3.exception))

    def test_edited_pinned_drawing_is_not_bound_with_stale_hash(self):
        from gate import Gate
        base_dir = os.path.join(self.tmp, "archived-baseline")
        os.makedirs(base_dir)
        base_draw = self.draw(cr=False, stamp="20261114T000000Z", folder=base_dir)
        self.f.manifest["drawings"] = {
            "ffbd": {"path": base_draw, "sha256": L.sha256_file(base_draw), "source_sha256": SC.drawing_source(base_draw)}
        }
        doc = load(base_draw)
        doc["pages"][0]["visual_bad"] = True
        dump(base_draw, doc)
        gate = Gate(self.f.manifest, self.f.stages, self.f.prd)
        self.addCleanup(gate.close)
        measure, err = gate.measure("ffbd", None, [])
        self.assertIsNone(err)
        self.assertIsNone(measure["drawing"])
        self.assertTrue(measure["stale_drawing"])
        gate2 = Gate(self.f.manifest, self.f.stages, self.f.prd)
        self.addCleanup(gate2.close)
        rediscovered, err2 = gate2.measure("ffbd", None, [base_dir])
        self.assertIsNone(err2)
        self.assertEqual(rediscovered["drawing"]["sha256"], L.sha256_file(base_draw))


class RegeneratedTests(Base):
    """A change may replace a whole stage file with delta.py --regenerated. The copy, check and drawing read it."""

    def regenerate(self, sid, doc, **opts):
        from delta import parse_regenerated
        absorbs, records = opts.get("absorbs", False), opts.get("records")
        folder = os.path.join(self.tmp, "regen")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{sid}.json")
        dump(path, doc)
        old = self.f.manifest["stages"][ORDER.index(sid)]["artifacts"][0]["path"]
        for s in ORDER:
            recs = [self.f.chain_record(s)] if s != sid or records is None else records
            regen = parse_regenerated([f"{path}={old}"], absorbs) if s == sid else ()
            self.f.write_delta(s, recs, regenerated=regen, stages_path=self.f.stages)
        return path

    def test_copy_of_the_open_change_holds_the_regenerated_file_not_the_one_it_replaces(self):
        from merge import write_copy
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-2", "note": "regenerated"}]})
        folder = write_copy(self.f.manifest, "fmea", self.f.cr, os.path.join(self.tmp, "c"), stages_path=self.f.stages)
        self.assertEqual([e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]], ["fmea-1", "fmea-2"])
        base = write_copy(self.f.manifest, "fmea", None, os.path.join(self.tmp, "b"), stages_path=self.f.stages)
        self.assertEqual([e["id"] for e in load(os.path.join(base, "fmea.json"))["items"]], ["fmea-1"])

    def test_regenerated_file_failures_refuse_fold(self):
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}], "stage_bad": 2})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G3"])
        self.assertIn("fmea stage failures rose from 0 to 2", issues[0][1])
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-7", "bad": True}]})
        new2, issues2 = self.f.fold()
        self.assertIsNone(new2)
        self.assertEqual([c for c, _ in issues2][0][:1], "G")
        self.assertIn("fmea", issues2[0][1])

    def test_clean_regenerated_file_folds_and_the_next_copy_reads_it(self):
        from merge import write_copy
        path = self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-2"}]})
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        folder = write_copy(new, "fmea", None, os.path.join(self.tmp, "after"), stages_path=self.f.stages)
        self.assertEqual([e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]], ["fmea-1", "fmea-2"])
        self.assertIn(path, [a["path"] for a in new["stages"][ORDER.index("fmea")]["artifacts"]])

    def test_record_of_the_same_delta_applies_or_absorbs_on_regenerated_file(self):
        from merge import merge, write_copy
        recs = [self.f.chain_record("fmea"),
                {"id": "fmea-n3", "action": "add", "up": [f"{u}-cr" for u, b in EDGES if b == "fmea"], "body": {"x": 1}}]
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-2"}]}, records=recs)
        folder = write_copy(self.f.manifest, "fmea", self.f.cr, os.path.join(self.tmp, "c"), stages_path=self.f.stages)
        self.assertEqual([e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]], ["fmea-1", "fmea-2", "fmea-n3"])
        self.assertIn("fmea-n3", SC.change_records(folder))
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-n3", "x": 1}]}, absorbs=True, records=recs)
        docs, prov = merge(self.f.manifest, "fmea", self.f.cr, stages_path=self.f.stages)
        self.assertEqual((prov["errors"], [e["id"] for e in docs["fmea.json"]["items"]]), ([], ["fmea-1", "fmea-n3"]))
        self.assertIn("fmea-n3", prov["change_records"])

    def test_drawing_is_matched_against_the_regenerated_data(self):
        from merge import write_copy
        f = GateFixture(tempfile.mkdtemp(), built=("ffbd",), drawing=("ffbd",))
        self.addCleanup(shutil.rmtree, f.root)
        self.f, self.tmp = f, f.root
        old_copy = write_copy(f.manifest, "ffbd", None, os.path.join(f.root, "c0"), stages_path=f.stages)
        old = os.path.join(f.root, "ffbd-20261114T000000Z.openflow.json")
        subprocess.run([sys.executable, os.path.join(f.prd, "skills/ffbd/scripts/stage.py"), "draw", "--copy", old_copy,
                        "--out", old], check=True, capture_output=True)
        f.manifest["drawings"] = {"ffbd": {"path": old, "sha256": L.sha256_file(old), "source_sha256": SC.drawing_source(old)}}
        self.regenerate("ffbd", {"items": [{"id": "ffbd-1"}, {"id": "ffbd-2"}]})
        _, issues = f.fold()
        self.assertEqual([c for c, _ in issues], ["G4"])


class StaleBaseTests(Base):
    """Two folds from one base would fork the manifest chain. A fold from any manifest but the newest is refused."""

    def other(self, stamp, **opts):
        project = opts.get("project", "fix")
        schema = opts.get("schema", L.MANIFEST_SCHEMA)
        folder = opts.get("folder") or self.tmp
        produced_at = opts.get("produced_at") or stamp
        path = os.path.join(folder, f"change-links-{project}-{stamp}.json")
        dump(path, {**self.f.manifest, "_schema": schema, "project": project, "produced_at": produced_at})
        return path

    def test_fold_from_newest_or_unrelated_manifest_folds(self):
        self.other("20261113T000000Z")
        self.other("20261115T000000Z", project="other")
        self.other("20261115T000000Z", project="fix-two")
        self.other("20261115T000000Z", schema="something.else.v1")
        with open(os.path.join(self.tmp, "change-links-fix-20261116T000000Z.json"), "w") as f:
            f.write("not json")
        self.other("20261199T999999Z", produced_at="20261113T000000Z")
        self.f.change()
        self.assertEqual(self.f.fold()[1], [])

    def test_newer_manifest_refuses_fold_before_checks_and_in_out_dir(self):
        newer = self.other("20261114T000001Z")
        self.f.edit_baseline("ffbd", crash=True)
        self.f.change()
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["C2"])
        self.assertIn(os.path.basename(newer), issues[0][1])
        self.assertIn("change-links-fix-20261114T000000Z.json", issues[0][1])
        os.remove(newer)
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        self.other("20261115T000000Z", folder=out)
        from fold import fold
        _, issues2 = fold(self.f.manifest, self.f.manifest_path, self.f.cr, self.f.cr_path, [],
                          stages_path=self.f.stages, prd_root=self.f.prd, out_dir=out)
        self.assertEqual([c for c, _ in issues2], ["C2"])

    def test_trace_check_baseline_check_and_seed_on_stale_base(self):
        from check import check
        from seed import seed
        self.other("20261114T000001Z")
        self.f.change()
        codes = [c for c, _ in check(self.f.manifest, self.f.cr, stages_path=self.f.stages,
                                     manifest_path=self.f.manifest_path)[0]]
        self.assertEqual(codes, ["C2"])
        self.assertEqual(check(self.f.manifest, self.f.cr, stages_path=self.f.stages)[0], [])
        self.assertEqual(check(self.f.manifest, stages_path=self.f.stages, manifest_path=self.f.manifest_path)[0], [])
        with self.assertRaises(CHANGE_ERR):
            seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)

    def test_folded_manifest_and_later_produced_at_refuse_old_base(self):
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        dump(os.path.join(self.tmp, f"change-links-fix-{new['produced_at']}.json"), new)
        again, issues2 = self.f.fold()
        self.assertIsNone(again)
        self.assertEqual([c for c, _ in issues2], ["C2"])
        os.remove(os.path.join(self.tmp, f"change-links-fix-{new['produced_at']}.json"))
        self.other("20261113T000000Z", produced_at="20261115T000000Z")
        self.assertEqual([c for c, _ in self.f.fold()[1]], ["C2"])

    def test_fold_publishes_nothing_when_another_fold_published_after_its_check(self):
        import fold as F
        self.f.change()
        real = F.fold

        def fold_then_lose_the_race(*args, **kw):
            result = real(*args, stages_path=self.f.stages, prd_root=self.f.prd, **kw)
            self.other("20261120T000000Z")
            return result

        argv = ["fold.py", "--manifest", self.f.manifest_path, "--cr", self.f.cr_path, "--out-dir", self.tmp]
        with mock.patch.object(F, "fold", fold_then_lose_the_race), mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                F.main()
        self.assertEqual(ctx.exception.code, 1)
        written = sorted(os.path.basename(p) for p in glob.glob(os.path.join(self.tmp, "change-links-fix-*.json")))
        self.assertEqual(written, ["change-links-fix-20261114T000000Z.json", "change-links-fix-20261120T000000Z.json"])


class NewStageTests(Base):
    """stages.json gains a stage after a project's manifest was written."""

    def add_stage(self):
        d = load(self.f.stages)
        d["stages"].insert(13, {"id": "ai-architecture", "skill": "prd:ai-design, prd:ai-safety", "artifact": "x",
                                "script": "skills/ai-design/scripts/stage.py", "drawing": False, "inputs": [],
                                "check_command": ["{python}", "{script}", "check", "--copy", "{copy}", "--report", "{report}"]})
        for n, s in enumerate(d["stages"], 1):
            s["n"] = n
        d["edges"] += [{"from": "house-of-quality", "to": "ai-architecture", "class": "pinned"},
                       {"from": "ai-architecture", "to": "architecture-handoff", "class": "pinned"}]
        dump(self.f.stages, d)

    def test_old_manifest_still_computes_state(self):
        from impact import compute_state
        from check import check
        self.add_stage()
        st = compute_state(self.f.manifest, stages_path=self.f.stages)
        self.assertEqual(st["stale"], [])
        self.assertEqual(check(self.f.manifest, stages_path=self.f.stages)[0], [])
        self.assertEqual([s["id"] for s in self.f.manifest["stages"]].count("ai-architecture"), 1)

    def test_change_can_add_records_to_the_new_stage_and_fold(self):
        self.add_stage()
        _, order, edges = L.load_stages(self.f.stages)
        for sid in order:
            up = [CR_ID] if sid == "context-diagram" else [f"{u}-cr" for u, b in edges if b == sid]
            rec = {"id": f"{sid}-cr", "action": "add", "up": up}
            if sid == L.SLICE_STAGE:
                plan = os.path.join(self.tmp, "slice-1-cr.md")
                with open(plan, "w") as f:
                    f.write("# addendum\n")
                rec.update(slice="S1", plan_path=plan)
            self.f.write_delta(sid, [rec], stages_path=self.f.stages)
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        stage = next(s for s in new["stages"] if s["id"] == "ai-architecture")
        self.assertEqual([a["kind"] for a in stage["artifacts"]], ["delta"])
        self.assertEqual(new["stage_failures"]["ai-architecture"], {"count": 1, "check_id": "not-built", "not_run": 0})
        self.assertIn(("house-of-quality", "ai-architecture"), [(link["from"], link["to"]) for link in new["links"]])


class NewBuiltStageTests(NewStageTests):
    """The new stage has a script, and the project has no file of it yet."""
    built = ("fmea", "ffbd", "architecture-handoff")
    NEW = "ai-architecture"
    test_change_can_add_records_to_the_new_stage_and_fold = None

    def setUp(self):
        super().setUp()
        self.add_stage()
        d = load(self.f.stages)
        d["merge_targets"][self.NEW] = [{"artifact": f"{self.NEW}.json", "pointer": "/items", "ids": f"^{self.NEW}-n\\d+$"}]
        dump(self.f.stages, d)
        p = os.path.join(self.f.prd, "skills/ai-design/scripts/stage.py")
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as f:
            f.write(FAKE % {"here": HERE, "stage": self.NEW, "ups": ["house-of-quality"]})

    def add_stage(self):
        if self.NEW not in [s["id"] for s in load(self.f.stages)["stages"]]:
            super().add_stage()

    def change(self, first_file=None, records=()):
        from delta import parse_regenerated
        _, order, edges = L.load_stages(self.f.stages)
        for sid in order:
            up = [CR_ID] if sid == "context-diagram" else [f"{u}-cr" for u, b in edges if b == sid]
            rec = {"id": f"{sid}-cr", "action": "add", "up": up}
            if (self.NEW, sid) in edges and first_file is not None:
                rec["up"] = up + [r["id"] for r in records]
            recs, regen = [rec], ()
            if sid == L.SLICE_STAGE:
                plan = os.path.join(self.tmp, "slice-1-cr.md")
                with open(plan, "w") as f:
                    f.write("# addendum\n")
                rec.update(slice="S1", plan_path=plan)
            if sid == self.NEW:
                rec["kind"] = "stage_effect"
                if first_file is not None:
                    path = os.path.join(self.tmp, f"{self.NEW}.json")
                    dump(path, first_file)
                    regen = parse_regenerated([path])
                    recs += [{"action": "add", "up": up, **r} for r in records]
            self.f.write_delta(sid, recs, regenerated=regen, stages_path=self.f.stages)

    def test_check_of_a_stage_with_no_file_is_one_counted_stage_failure(self):
        from gate import Gate
        gate = Gate(self.f.manifest, self.f.stages, self.f.prd)
        self.addCleanup(gate.close)
        doc, err = gate.check(self.NEW, None)
        self.assertIsNone(err)
        self.assertEqual(doc["check_id"], "no-file")
        self.assertEqual([(r["rule_id"], r["class"], r["status"]) for r in doc["rules"]],
                         [("AI_ARCHITECTURE.NO_FILE", "stage", "fail"), ("AI_ARCHITECTURE.MERGE", "stage", "pass")])
        self.assertEqual(SC.report_problems(doc), [])

    def test_effect_only_and_downstream_stage_without_copy_fold(self):
        self.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"][self.NEW], {"count": 1, "check_id": "no-file", "not_run": 0})
        self.assertNotIn(self.NEW, new.get("stage_reports", {}))
        self.assertRegex(new["stage_failures"]["architecture-handoff"]["check_id"], "^[0-9a-f]{64}$")

    def test_first_file_folds_and_bad_record_or_no_file_data_refuses(self):
        self.change(first_file={"items": [{"id": f"{self.NEW}-n1"}], "stage_bad": 3},
                    records=[{"id": f"{self.NEW}-n2", "body": {"x": 1}}])
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"][self.NEW]["count"]), ([], 3))
        self.assertRegex(new["stage_failures"][self.NEW]["check_id"], "^[0-9a-f]{64}$")
        self.change(first_file={"items": []}, records=[{"id": f"{self.NEW}-n2", "body": {"bad": True}}])
        new2, issues2 = self.f.fold()
        self.assertIsNone(new2)
        self.assertEqual([c for c, _ in issues2], ["G2"])
        self.change()
        _, _, edges = L.load_stages(self.f.stages)
        up = [f"{u}-cr" for u, b in edges if b == self.NEW]
        self.f.write_delta(self.NEW, [{"id": f"{self.NEW}-cr", "action": "add", "up": up, "kind": "stage_effect"},
                                      {"id": f"{self.NEW}-n1", "action": "add", "up": up, "body": {"x": 1}}],
                           stages_path=self.f.stages)
        new3, issues3 = self.f.fold()
        self.assertIsNone(new3)
        self.assertIn(self.NEW, issues3[0][1])


class LiveNewStageTests(unittest.TestCase):
    """A manifest written before a built stage was added. The gate runs the real check on an empty copy."""

    NEW = ["class-model", "interface-matrix", "data-schema", "api-design", "coding-guidelines", "test-strategy",
           "acceptance-suite"]

    def test_real_table_holds_the_new_stages_in_reading_order(self):
        _, order, edges = L.load_stages()
        for sid in self.NEW:
            self.assertIn(sid, order)
        for a, b in edges:
            self.assertLess(order.index(a), order.index(b), f"{a} -> {b}")
        self.assertEqual(order[-2:], ["architecture-handoff", L.SLICE_STAGE])

    def test_each_new_script_takes_every_flag_the_real_table_gives_it(self):
        sdoc, _, edges = L.load_stages()
        for s in sdoc["stages"]:
            if s["id"] not in self.NEW:
                continue
            cmd = [sys.executable, os.path.join(L.PRD_ROOT, s["script"]), "check", "--copy", "/no/such/copy", "--report", "/no/r.json"]
            for u in [a for a, b in edges if b == s["id"]]:
                cmd += ["--upstream", f"{u}=/no/such/copy"]
            for name in s["inputs"]:
                cmd += [f"--{name}", "/no/such/file"]
            if s.get("drawing_check"):
                cmd += ["--drawing", "/no/such/file"]
            with self.subTest(stage=s["id"]):
                r = subprocess.run(cmd, capture_output=True, text=True)
                self.assertNotIn("unrecognized arguments", r.stderr)
                self.assertIn("copy /no/such/copy does not exist", r.stderr)

    def test_drawing_check_stages_auto_bind_drawing_not_inputs(self):
        sdoc, _, _ = L.load_stages()
        by_id = {s["id"]: s for s in sdoc["stages"]}
        for sid in ("context-diagram", "use-cases", "class-model", "data-schema"):
            with self.subTest(stage=sid):
                self.assertTrue(by_id[sid].get("drawing"))
                self.assertTrue(by_id[sid].get("drawing_check"))
                self.assertNotIn("drawing", by_id[sid].get("inputs", []))

    def test_each_new_stage_reports_on_a_manifest_that_has_no_file_of_it(self):
        from gate import Gate
        _, order, _ = L.load_stages()
        old = [sid for sid in order if sid not in self.NEW]
        manifest = {"stages": [{"id": sid, "n": n, "skill": "x", "artifacts": []} for n, sid in enumerate(old, 1)],
                    "links": []}
        gate = Gate(manifest)
        self.addCleanup(gate.close)
        for sid in self.NEW:
            with self.subTest(stage=sid):
                self.assertIsNotNone(gate.script(sid)[1], "the stage script is not built")
                doc, err = gate.check(sid, None)
                self.assertIsNone(err)
                self.assertEqual((doc["stage"], doc["check_id"]), (sid, "no-file"))


REAL_MANIFEST = os.environ.get("PRD_REAL_MANIFEST")
C1V_ROOT = os.environ.get("PRD_C1V_ROOT")


@unittest.skipUnless(REAL_MANIFEST and os.path.exists(REAL_MANIFEST), "set PRD_REAL_MANIFEST to a real change-links manifest")
class RealDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from merge import merge
        cls.manifest = L.load_manifest(REAL_MANIFEST)
        _, cls.order, _ = L.load_stages()
        cls.merged = {sid: merge(cls.manifest, sid) for sid in cls.order}

    def test_every_built_stage_merges_with_no_record_skipped(self):
        table = {s["id"]: s for s in load(L.STAGES_PATH)["stages"]}
        for sid, (_, prov) in self.merged.items():
            self.assertEqual(prov["errors"], [], sid)
            if os.path.exists(os.path.join(L.PRD_ROOT, table[sid]["script"])):
                self.assertEqual(prov["not_merged"], [], sid)

    def test_merged_ffbd_holds_the_arrows_of_a_function_a_change_added(self):
        docs, _ = self.merged["ffbd"]
        ffbd = next(d for n, d in docs.items() if n.startswith("ffbd-v1"))
        added = [f["id"] for f in ffbd["functions"] if f["id"] == "F.3.10"]
        if not added:
            self.skipTest("this design has no F.3.10")
        ends = [(a["from"], a["to"]) for a in ffbd["arrows"] if "F.3.10" in (a["from"], a["to"])]
        self.assertEqual(sorted(ends), [("F.3.10", "F.3.7"), ("F.7.7", "F.3.10")])
        self.assertEqual([f["id"] for f in ffbd["functions"] if "arrows" in f or "replaces_arrows" in f], [])

    @unittest.skipUnless(C1V_ROOT and os.path.exists(os.path.join(C1V_ROOT, "node_modules/.bin/tsx")),
                         "set PRD_C1V_ROOT to the c1v app folder, which holds node_modules/.bin/tsx")
    def test_python_hash_equals_c1v_sha256Of_on_every_merged_copy(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        want = {}
        for sid, (docs, _) in self.merged.items():
            dump(os.path.join(tmp, f"{sid}.docs.json"), docs)
            want[sid] = SC.sha256_canonical(docs)
        r = subprocess.run([os.path.join(C1V_ROOT, "node_modules/.bin/tsx"), os.path.join(HERE, "c1v-hash.ts"), C1V_ROOT, tmp],
                           capture_output=True, text=True, cwd=C1V_ROOT, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(json.loads(r.stdout), want)


if __name__ == "__main__":
    unittest.main()
