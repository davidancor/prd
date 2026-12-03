"""Tests for prd:change. Run: python3 test_change.py

The synthetic tests build a tiny project on the real stage graph in a temp folder.
The real-design test runs when CHANGE_MANIFEST names a real manifest and CHANGE_MANIFEST_OLD_ROOT names
the path prefix of its artifacts. It copies every artifact to a temp folder and edits only the copies.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
from impact import compute_state  # noqa: E402
from check import check  # noqa: E402

_, ORDER, EDGES = L.load_stages()
CR_ID = "CR-1"
_REAL_ROOT = L.PRD_ROOT


def setUpModule():
    # These tests cover trace and fold. No stage script exists in an empty root, so every stage reads as
    # not built and the gate never refuses. test_gate.py covers the gate.
    L.PRD_ROOT = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(L.PRD_ROOT)
    L.PRD_ROOT = _REAL_ROOT


def ups(sid):
    return [a for a, b in EDGES if b == sid]


class Fixture:
    """One artifact per stage, the real stage graph, a manifest built in memory."""

    def __init__(self, root):
        self.root = root
        self.stamp = 0
        stages = []
        for sid in ORDER:
            if sid == L.SLICE_STAGE:
                path = os.path.join(root, "slice-1.md")
                open(path, "w").write("# Slice 1\n[handoff](%s)\n" % os.path.join(root, "architecture-handoff.json"))
            else:
                path = os.path.join(root, f"{sid}.json")
                body = {"items": [{"id": f"{sid}-1"}]}
                if sid == "architecture-handoff":
                    body["slices"] = [{"id": "S1"}, {"id": "S2"}]
                json.dump(body, open(path, "w"))
            stages.append({"id": sid, "n": len(stages) + 1, "skill": "x",
                           "artifacts": [{"path": path, "sha256": L.sha256_file(path)}]})
        by = {s["id"]: s for s in stages}
        self.manifest = {"_schema": L.MANIFEST_SCHEMA, "root": root, "stages": stages,
                         "links": [{"from": a, "to": b, "class": "pinned", "status": "verified",
                                    "pin": by[a]["artifacts"]} for a, b in EDGES],
                         "exceptions": [], "errors": []}
        self.cr = {"_schema": L.CR_SCHEMA, "id": CR_ID, "entry_stages": ["context-diagram"]}

    def write_delta(self, sid, records, manifest=None, cr=None, regenerated=(), stages_path=L.STAGES_PATH):
        from delta import build_delta
        manifest, cr = manifest or self.manifest, cr or self.cr
        self.stamp += 1
        stamp = f"20261114T{self.stamp:06d}Z"
        doc = build_delta(manifest, cr, sid, records, list(regenerated), stamp=stamp, stages_path=stages_path)
        path = os.path.join(self.root, f"change-delta-{sid}-{cr['id']}-{stamp}.json")
        json.dump(doc, open(path, "w"))
        return path

    def chain_record(self, sid, extra_up=()):
        up = [CR_ID] if sid in self.cr["entry_stages"] else [f"{u}-cr" for u in ups(sid)]
        rec = {"id": f"{sid}-cr", "action": "add", "up": up + list(extra_up)}
        if sid == L.SLICE_STAGE:
            plan = os.path.join(self.root, f"slice-1-cr-{self.stamp}.md")
            open(plan, "w").write("# Slice 1, CR-1 addendum\n")
            rec.update(slice="S1", plan_path=plan)
        return rec

    def run_full_change(self, start=None, overrides=None):
        overrides = overrides or {}
        go = False
        for sid in ORDER:
            go = go or start is None or sid == start
            if go:
                self.write_delta(sid, overrides.get(sid, [self.chain_record(sid)]))


class BaselineSpecTests(unittest.TestCase):
    """baseline.py reads a links spec whose paths are relative to the spec's own folder."""

    def test_relative_paths_resolve_against_the_folder_of_the_spec(self):
        import subprocess
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        project = os.path.join(tmp, "project")
        os.makedirs(os.path.join(project, "design"))
        for sid in ORDER:
            json.dump({"items": [{"id": f"{sid}-1"}]}, open(os.path.join(project, "design", f"{sid}.json"), "w"))
        spec = {"_schema": "prd.change-links-spec.v1", "project": "rel", "root": ".",
                "stages": {sid: [{"path": f"design/{sid}.json"}] for sid in ORDER},
                "links": [{"from": a, "to": b, "class": "inferred", "note": "test"} for a, b in EDGES]}
        spec_path = os.path.join(project, "links-spec.json")
        json.dump(spec, open(spec_path, "w"))
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        here = os.path.dirname(os.path.abspath(__file__))
        r = subprocess.run([sys.executable, os.path.join(here, "baseline.py"), "--spec", spec_path, "--out-dir", out],
                           capture_output=True, text=True, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        manifest = json.load(open(r.stdout.splitlines()[0]))
        real = os.path.realpath(project)
        self.assertEqual(os.path.realpath(manifest["root"]), real)
        for stage in manifest["stages"]:
            path = stage["artifacts"][0]["path"]
            self.assertTrue(os.path.isabs(path), path)
            self.assertEqual(os.path.realpath(path), os.path.join(real, "design", f"{stage['id']}.json"))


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
            f = Fixture(tempfile.mkdtemp())
            path = f.manifest["stages"][ORDER.index(sid)]["artifacts"][0]["path"]
            open(path, "a").write("\n")
            st = compute_state(f.manifest)
            self.assertEqual(st["changed"], [sid])
            self.assertEqual(set(st["stale"]), L.downstream(EDGES, [sid]), sid)
            shutil.rmtree(f.root)

    def test_behavior_edit_does_not_stale_parallel_branch(self):
        path = self.f.manifest["stages"][ORDER.index("use-case-behavior")]["artifacts"][0]["path"]
        open(path, "a").write("\n")
        st = compute_state(self.f.manifest)
        self.assertEqual(st["stale"], ["requirements", "form-function", "decision-network", "decision-triage",
                                       "house-of-quality", "class-model", "interface-matrix", "data-schema", "api-design",
                                       "interface-contract", "coding-guidelines", "test-strategy", "acceptance-suite",
                                       "architecture-handoff", "slice-plans"])
        for sid in ("context-diagram", "use-cases", "data-flows", "decomposition", "ffbd", "n2", "fmea"):
            self.assertNotIn(sid, st["stale"])

    def test_entry_stage_stales_all_until_deltas_land(self):
        st = compute_state(self.f.manifest, self.f.cr)
        self.assertEqual(st["stale"], ORDER)
        self.f.run_full_change()
        st = compute_state(self.f.manifest, self.f.cr)
        self.assertEqual(st["stale"], [])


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
        # A requirements record that no downstream record cites does not reach a slice.
        orphan = {"id": "FR-9001", "action": "add", "up": ["use-case-behavior-cr"]}
        self.f.run_full_change(overrides={"requirements": [self.f.chain_record("requirements"), orphan]})
        found = self.codes()
        self.assertIn(("T3", "requirements FR-9001 reaches no slice plan"), found)
        # Fix: form-function cites it, and every stage below re-runs on the new hashes.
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
        open(path, "a").write("\n")
        self.assertTrue(any(c == "P1" for c, _ in self.codes()))

    def test_added_id_that_exists_fails(self):
        rec = self.f.chain_record("fmea")
        rec["id"] = "fmea-1"
        self.f.run_full_change(overrides={"fmea": [rec]})
        self.assertIn(("T5", "fmea fmea-1 is added but already exists in the stage"), self.codes())


class IdReaderTests(unittest.TestCase):
    def test_reads_id_keys_and_id_shaped_map_keys(self):
        doc = {"processes": {"P.1": "tenant-api"}, "externals": {"EXT.01": "Owner"},
               "engineering_characteristics": [{"ec_id": 1, "primary_pc_ids": ["PC.01"]}],
               "entries": [{"id": "DE.01", "name": "x"}], "flag": {"is_id": True}}
        ids = L.collect_ids(doc)
        self.assertTrue({"P.1", "EXT.01", "1", "DE.01"} <= ids)
        self.assertNotIn("True", ids)


class DeltaScriptTests(unittest.TestCase):
    """delta.py pins the current upstream hashes and refuses a stale upstream."""

    def setUp(self):
        import subprocess
        self.run = subprocess.run
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        self.m = os.path.join(self.tmp, "m.json")
        self.c = os.path.join(self.tmp, "cr.json")
        json.dump(self.f.manifest, open(self.m, "w"))
        json.dump(self.f.cr, open(self.c, "w"))
        self.script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "delta.py")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def delta(self, stage, records):
        rp = os.path.join(self.tmp, f"rec-{stage}.json")
        json.dump(records, open(rp, "w"))
        return self.run([sys.executable, self.script, "--manifest", self.m, "--cr", self.c, "--stage", stage,
                         "--records", rp, "--out-dir", self.tmp], capture_output=True, text=True)

    def test_refuses_stale_upstream(self):
        r = self.delta("use-cases", [{"id": "uc-x", "up": ["CR-1"]}])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("BLOCKED: upstream stage context-diagram is stale", r.stdout + r.stderr)

    def test_pins_current_upstream(self):
        r = self.delta("context-diagram", [{"id": "ctx-x", "up": ["CR-1"]}])
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.delta("use-cases", [{"id": "uc-x", "up": ["ctx-x"]}])
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.load(open(r.stdout.strip()))
        paths = {os.path.basename(p["path"]) for p in d["upstream"]}
        self.assertEqual(paths, {"context-diagram.json", os.path.basename(
            [p for p in os.listdir(self.tmp) if p.startswith("change-delta-context-diagram")][0])})


CR2 = {"_schema": L.CR_SCHEMA, "id": "CR-2", "entry_stages": ["requirements"]}


class FoldAndHashTests(unittest.TestCase):
    """Change 1: fold a closed change. Change 2: T7. Change 3: hashes on hand-written files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        self.f.manifest["project"] = "fx"
        self.mpath = os.path.join(self.tmp, "m0.json")
        json.dump(self.f.manifest, open(self.mpath, "w"))
        self.crpath = os.path.join(self.tmp, "cr1.json")
        json.dump(self.f.cr, open(self.crpath, "w"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cr2_chain(self, manifest):
        # The change enters at requirements. A stage that does not read it, such as class-model, is not in the chain.
        chain = ["requirements"] + [s for s in ORDER if s in L.downstream(EDGES, ["requirements"])]
        for sid in chain:
            if sid == "requirements":
                up = ["CR-2", "use-case-behavior-cr"]
            else:
                up = [f"{u}-cr2" for u in ups(sid) if u in chain]
            rec = {"id": f"{sid}-cr2", "action": "add", "up": up}
            if sid == L.SLICE_STAGE:
                plan = os.path.join(self.tmp, "slice-1-cr2.md")
                open(plan, "w").write("# Slice 1, CR-2 addendum\n")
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
        self.f.write_delta("requirements", [{"id": "requirements-cr", "action": "add", "up": ["CR-2"]}],
                           manifest=new, cr=CR2)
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

    def test_pinned_report_edit_fails(self):
        report = os.path.join(self.tmp, "change-report.md")
        open(report, "w").write("# Report\n")
        new = self.folded([report])
        self.assertEqual(check(new)[0], [])
        open(report, "a").write("edited\n")
        self.assertIn(("P1", "pinned file edited or missing: change-report.md"), check(new)[0])

    def test_addendum_edit_after_delta_fails(self):
        self.f.run_full_change()
        self.assertEqual(check(self.f.manifest, self.f.cr)[0], [])
        st = compute_state(self.f.manifest, self.f.cr)
        plan = st["deltas"][L.SLICE_STAGE][-1]["doc"]["records"][0]["plan_path"]
        open(plan, "a").write("edited in place\n")
        found, _ = check(self.f.manifest, self.f.cr)
        self.assertIn(("T4", f"slice-plans-cr plan file edited after its delta: {os.path.basename(plan)}"), found)

    def test_requirement_cited_only_by_handoff_fails_t7(self):
        extra = {"id": "FR-9002", "action": "add", "up": ["use-case-behavior-cr"]}
        hand = self.f.chain_record("architecture-handoff", extra_up=["FR-9002"])
        self.f.run_full_change(overrides={"requirements": [self.f.chain_record("requirements"), extra],
                                          "architecture-handoff": [hand]})
        found, _ = check(self.f.manifest, self.f.cr)
        self.assertIn(("T7", "requirements FR-9002 is cited by no form-function record"), found)
        self.assertNotIn(("T3", "requirements FR-9002 reaches no slice plan"), found)


class MergeRegenerateTests(unittest.TestCase):
    """Change 4: merge a stage, rerun a generator on the merged copy, register its output."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        d = json.load(open(L.STAGES_PATH))
        d["merge_targets"] = {"requirements": [{"artifact": "requirements.json", "pointer": "/items", "ids": "^FR-\\d+$"}]}
        self.stages = os.path.join(self.tmp, "stages.json")
        json.dump(d, open(self.stages, "w"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def generate_handoff(self, merged_requirements):
        """Stand-in for build_handoff.py: one assignment per requirement, all to S1."""
        out = os.path.join(self.tmp, "architecture-handoff-20261114T999999Z.json")
        reqs = [e for e in merged_requirements["items"] if e["id"].startswith("FR-")]
        json.dump({"slices": [{"id": "S1"}, {"id": "S2"}],
                   "requirements": [{"id": e["id"], "slice": "S1", "statement": e.get("statement")} for e in reqs]},
                  open(out, "w"))
        return out

    def test_generator_rerun_on_merged_requirements(self):
        from merge import merge
        from fold import fold
        new_fr = {"id": "FR-0001", "action": "add", "up": ["use-case-behavior-cr"],
                  "body": {"statement": "The system shall show parcels held for pickup."}}
        over = {"requirements": [self.f.chain_record("requirements"), new_fr],
                "form-function": [self.f.chain_record("form-function", extra_up=["FR-0001"])]}
        for sid in ORDER[:ORDER.index("architecture-handoff")]:
            self.f.write_delta(sid, over.get(sid, [self.f.chain_record(sid)]), stages_path=self.stages)

        docs, prov = merge(self.f.manifest, "requirements", self.f.cr, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual([a["id"] for a in prov["applied"]], ["FR-0001"])
        self.assertEqual([n["id"] for n in prov["not_merged"]], ["requirements-cr"])
        merged = docs["requirements.json"]
        self.assertIn("FR-0001", [e["id"] for e in merged["items"]])
        base = json.load(open(self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]["path"]))
        self.assertNotIn("FR-0001", [e["id"] for e in base["items"]], "merge never edits the baseline")

        out = self.generate_handoff(merged)
        old = self.f.manifest["stages"][ORDER.index("architecture-handoff")]["artifacts"][0]["path"]
        regen = [{"path": out, "sha256": L.sha256_file(out), "kind": "regenerated", "replaces": [old]}]
        hand = self.f.chain_record("architecture-handoff", extra_up=["FR-0001"])
        self.f.write_delta("architecture-handoff", [hand], regenerated=regen, stages_path=self.stages)
        self.f.write_delta(L.SLICE_STAGE, [self.f.chain_record(L.SLICE_STAGE)], stages_path=self.stages)

        self.assertIn("FR-0001", [r["id"] for r in json.load(open(out))["requirements"]])
        self.assertEqual(check(self.f.manifest, self.f.cr, stages_path=self.stages)[0], [])
        st = compute_state(self.f.manifest, self.f.cr, stages_path=self.stages)
        self.assertNotIn(old, [a["path"] for a in st["current"]("architecture-handoff")])

        mpath = os.path.join(self.tmp, "m0.json")
        json.dump(self.f.manifest, open(mpath, "w"))
        crp = os.path.join(self.tmp, "cr.json")
        json.dump(self.f.cr, open(crp, "w"))
        folded, issues = fold(self.f.manifest, mpath, self.f.cr, crp, [], stages_path=self.stages)
        self.assertEqual(issues, [])
        hand_arts = next(s for s in folded["stages"] if s["id"] == "architecture-handoff")["artifacts"]
        self.assertEqual([a.get("kind") for a in hand_arts], ["regenerated", "delta"])
        self.assertEqual(check(folded, stages_path=self.stages)[0], [])

    def test_regenerated_edit_fails(self):
        for sid in ORDER[:ORDER.index("architecture-handoff")]:
            self.f.write_delta(sid, [self.f.chain_record(sid)])
        out = self.generate_handoff({"items": []})
        old = self.f.manifest["stages"][ORDER.index("architecture-handoff")]["artifacts"][0]["path"]
        regen = [{"path": out, "sha256": L.sha256_file(out), "kind": "regenerated", "replaces": [old]}]
        self.f.write_delta("architecture-handoff", [self.f.chain_record("architecture-handoff")], regenerated=regen)
        self.f.write_delta(L.SLICE_STAGE, [self.f.chain_record(L.SLICE_STAGE)])
        open(out, "a").write(" ")
        self.assertIn(("P2", f"regenerated {os.path.basename(out)} changed after its delta"),
                      check(self.f.manifest, self.f.cr)[0])

    def test_merge_add_of_existing_id_is_an_error(self):
        from merge import merge
        dup = {"id": "FR-0001", "action": "add", "up": ["use-case-behavior-cr"]}
        path = self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]["path"]
        json.dump({"items": [{"id": "FR-0001"}]}, open(path, "w"))
        self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]["sha256"] = L.sha256_file(path)
        for sid in ORDER[:ORDER.index("requirements") + 1]:
            recs = [self.f.chain_record(sid)] + ([dup] if sid == "requirements" else [])
            self.f.write_delta(sid, recs, stages_path=self.stages)
        _, prov = merge(self.f.manifest, "requirements", self.f.cr, stages_path=self.stages)
        self.assertEqual(prov["errors"], ["FR-0001 is added but requirements.json/items already has it"])


class DataFlowsMergeTests(unittest.TestCase):
    """A data flow lives in four places: the entry, its notes string, and two top-level maps."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        d = json.load(open(L.STAGES_PATH))
        d["merge_targets"] = {"data-flows": [dict(t, artifact="data-flows.json") for t in d["merge_targets"]["data-flows"]]}
        self.stages = os.path.join(self.tmp, "stages.json")
        json.dump(d, open(self.stages, "w"))
        art = self.f.manifest["stages"][ORDER.index("data-flows")]["artifacts"][0]
        json.dump({"entries": [{"id": "DE.01", "notes": "{\"flow_class\": \"batch\"}"}],
                   "flow_classifications": {"DE.01": "batch"},
                   "data_element_assignments": {"DE.01": {"store": "Postgres", "writer": "P.1", "reader": "P.2"}},
                   "processes": {"P.1": "tenant-api"}, "externals": {"EXT.01": "Business Owner"}}, open(art["path"], "w"))
        art["sha256"] = L.sha256_file(art["path"])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def merged(self, records):
        from merge import merge
        for sid in ORDER[:ORDER.index("data-flows") + 1]:
            self.f.write_delta(sid, [self.f.chain_record(sid)] + (records if sid == "data-flows" else []),
                               stages_path=self.stages)
        docs, prov = merge(self.f.manifest, "data-flows", self.f.cr, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        return docs["data-flows.json"]

    def test_new_flow_lands_in_entry_and_both_maps(self):
        da = {"store": "Postgres", "writer": "P.1", "reader": "EXT.21"}
        flow = {"id": "DE.02", "action": "add", "up": ["data-flows-cr"],
                "body": {"name": "n", "notes": {"flow_class": "user_facing_sync"},
                         "flow_classification": "user_facing_sync", "data_element_assignment": da}}
        ext = {"id": "EXT.21", "action": "add", "up": ["data-flows-cr"], "body": {"name": "Mautic", "context_node": "mautic"}}
        doc = self.merged([flow, ext])
        entry = next(e for e in doc["entries"] if e["id"] == "DE.02")
        self.assertEqual(entry, {"name": "n", "notes": "{\"flow_class\": \"user_facing_sync\"}", "id": "DE.02"})
        self.assertEqual(doc["flow_classifications"]["DE.02"], "user_facing_sync")
        self.assertEqual(doc["data_element_assignments"]["DE.02"], da)
        self.assertEqual(doc["externals"], {"EXT.01": "Business Owner", "EXT.21": "Mautic"})

    def test_revise_without_map_fields_keeps_maps_and_retire_clears_them(self):
        rev = {"id": "DE.01", "action": "revise", "up": ["data-flows-cr"], "body": {"notes": "{\"flow_class\": \"batch\"}"}}
        self.assertEqual(self.merged([rev])["flow_classifications"], {"DE.01": "batch"})
        self.setUp()
        doc = self.merged([{"id": "DE.01", "action": "retire", "up": ["data-flows-cr"]}])
        self.assertEqual((doc["entries"], doc["flow_classifications"], doc["data_element_assignments"]), ([], {}, {}))


class BehaviorMergeTests(unittest.TestCase):
    """A behavior added by a change is named cr<N>-uc<N>. It merges like a page behavior p<N>-."""

    def test_change_added_behavior_is_added_then_revised(self):
        from merge import merge
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        f = Fixture(tmp)
        d = json.load(open(L.STAGES_PATH))
        d["merge_targets"] = {"use-case-behavior": [dict(t, artifact="use-case-behavior.json")
                                                    for t in d["merge_targets"]["use-case-behavior"]]}
        stages = os.path.join(tmp, "stages.json")
        json.dump(d, open(stages, "w"))
        art = f.manifest["stages"][ORDER.index("use-case-behavior")]["artifacts"][0]
        json.dump({"records": [{"id": "p02-uc46", "flow": "old"}]}, open(art["path"], "w"))
        art["sha256"] = L.sha256_file(art["path"])
        recs = [{"id": "cr15-uc64", "action": "add", "up": ["use-case-behavior-cr"], "body": {"flow": "a"}},
                {"id": "cr15-uc64", "action": "revise", "up": ["use-case-behavior-cr"], "body": {"flow": "b"}},
                {"id": "p02-uc46", "action": "revise", "up": ["use-case-behavior-cr"], "body": {"flow": "new"}}]
        for sid in ORDER[:ORDER.index("use-case-behavior") + 1]:
            f.write_delta(sid, [f.chain_record(sid)] + (recs if sid == "use-case-behavior" else []), stages_path=stages)
        docs, prov = merge(f.manifest, "use-case-behavior", f.cr, stages_path=stages)
        self.assertEqual(prov["errors"], [])
        self.assertNotIn("cr15-uc64", [n["id"] for n in prov["not_merged"]])
        self.assertEqual(docs["use-case-behavior.json"]["records"],
                         [{"flow": "new", "id": "p02-uc46"}, {"flow": "b", "id": "cr15-uc64"}])


class WholeRecordTests(unittest.TestCase):
    """Change 5: a revise holds the whole record, prefixed IDs land on their element, absorbed deltas skip."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        d = json.load(open(L.STAGES_PATH))
        d["merge_targets"] = {"requirements": [
            {"artifact": "requirements.json", "pointer": "/items", "ids": "^FR-\\d+$"},
            {"artifact": "requirements.json", "pointer": "/items", "ids": "^ALC\\.FR-\\d+$", "strip_prefix": "ALC.", "mode": "upsert"}]}
        self.stages = os.path.join(self.tmp, "stages.json")
        json.dump(d, open(self.stages, "w"))
        self.req = self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]
        json.dump({"items": [{"id": "FR-0001", "statement": "old", "acceptance_check": "a", "source": "s"}]}, open(self.req["path"], "w"))
        self.req["sha256"] = L.sha256_file(self.req["path"])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_with(self, extra):
        for sid in ORDER:
            recs = [self.f.chain_record(sid)]
            if sid == "requirements":
                recs += extra
            if sid == "form-function":
                recs = [self.f.chain_record(sid, extra_up=[r["id"] for r in extra])]
            self.f.write_delta(sid, recs, stages_path=self.stages)
        return check(self.f.manifest, self.f.cr, stages_path=self.stages)[0]

    def test_partial_revise_fails_t8(self):
        part = {"id": "FR-0001", "action": "revise", "up": ["use-case-behavior-cr"], "body": {"statement": "new"}}
        found = self.run_with([part])
        self.assertIn(("T8", "requirements FR-0001 body drops 2 keys of the element it replaces: acceptance_check, source"), found)

    def test_whole_revise_passes_t8(self):
        whole = {"id": "FR-0001", "action": "revise", "up": ["use-case-behavior-cr"],
                 "body": {"statement": "new", "acceptance_check": "a", "source": "s"}}
        self.assertEqual([i for i in self.run_with([whole]) if i[0] == "T8"], [])

    def spec_target(self):
        """A second prefixed target with no upsert, as a stage that holds rows under the IDs of another stage."""
        d = json.load(open(self.stages))
        d["merge_targets"]["requirements"].append(
            {"artifact": "requirements.json", "pointer": "/items", "ids": "^SPEC\\.FR-\\d+$", "strip_prefix": "SPEC."})
        json.dump(d, open(self.stages, "w"))

    def t5(self, record):
        return [i for i in self.run_with([{"up": ["use-case-behavior-cr"], **record}]) if i[0] == "T5"]

    def test_prefixed_revise_and_retire_resolve_to_the_element(self):
        self.spec_target()
        whole = {"statement": "new", "acceptance_check": "a", "source": "s"}
        self.assertEqual(self.t5({"id": "SPEC.FR-0001", "action": "revise", "body": whole}), [])

    def test_prefixed_retire_resolves_to_the_element(self):
        self.spec_target()
        self.assertEqual(self.t5({"id": "SPEC.FR-0001", "action": "retire"}), [])

    def test_prefixed_revise_of_a_missing_element_fails_t5(self):
        self.spec_target()
        self.assertEqual(self.t5({"id": "SPEC.FR-0009", "action": "revise", "body": {"statement": "x"}}),
                         [("T5", "requirements SPEC.FR-0009 is revised but the stage has no such ID")])

    def test_prefixed_add_of_an_element_that_exists_is_refused_by_the_merge(self):
        from merge import merge
        self.spec_target()
        self.assertEqual(self.t5({"id": "SPEC.FR-0001", "action": "add", "body": {"statement": "x"}}), [])
        _, prov = merge(self.f.manifest, "requirements", self.f.cr, stages_path=self.stages)
        self.assertEqual(len(prov["errors"]), 1)
        self.assertIn("SPEC.FR-0001 is added but", prov["errors"][0])

    def test_prefixed_add_of_a_new_element_passes_t5(self):
        self.spec_target()
        self.assertEqual(self.t5({"id": "SPEC.FR-0002", "action": "add", "body": {"statement": "x"}}), [])

    def test_prefixed_add_is_judged_in_the_list_of_its_own_target(self):
        """FR-0001 is in /items. A group of the same ID in /groups is new, as GROUP.C9 beside cluster C9 is."""
        d = json.load(open(self.stages))
        d["merge_targets"]["requirements"].append(
            {"artifact": "requirements.json", "pointer": "/groups", "ids": "^GROUP\\.FR-\\d+$", "strip_prefix": "GROUP."})
        json.dump(d, open(self.stages, "w"))
        doc = json.load(open(self.req["path"]))
        doc["groups"] = []
        json.dump(doc, open(self.req["path"], "w"))
        self.req["sha256"] = L.sha256_file(self.req["path"])
        self.assertEqual(self.t5({"id": "GROUP.FR-0001", "action": "add", "body": {"name": "g"}}), [])
        self.assertEqual(self.t5({"id": "GROUP.FR-0001", "action": "retire"}),
                         [("T5", "requirements GROUP.FR-0001 is retired but the stage has no such ID")])

    def test_prefixed_record_of_a_map_target_keeps_the_record_id_rule(self):
        d = json.load(open(self.stages))
        d["merge_targets"]["requirements"].append(
            {"artifact": "requirements.json", "pointer": "/names", "ids": "^NAME\\.FR-\\d+$", "strip_prefix": "NAME.", "value_key": "word"})
        json.dump(d, open(self.stages, "w"))
        doc = json.load(open(self.req["path"]))
        doc["names"] = {"FR-0001": "old"}
        json.dump(doc, open(self.req["path"], "w"))
        self.req["sha256"] = L.sha256_file(self.req["path"])
        self.assertEqual(self.t5({"id": "NAME.FR-0001", "action": "add", "body": {"word": "new"}}), [])

    def test_prefixed_upsert_add_of_an_element_that_exists_passes_t5(self):
        self.assertEqual(self.t5({"id": "ALC.FR-0001", "action": "add", "body": {"statement": "x"}}), [])

    def test_prefixed_upsert_replaces_element_and_is_checked(self):
        from merge import merge
        up = {"id": "ALC.FR-0001", "action": "add", "up": ["use-case-behavior-cr"], "body": {"statement": "x"}}
        found = self.run_with([up])
        self.assertIn(("T8", "requirements ALC.FR-0001 body drops 2 keys of the element it replaces: acceptance_check, source"), found)
        docs, prov = merge(self.f.manifest, "requirements", self.f.cr, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual([(a["id"], a["action"]) for a in prov["applied"]], [("ALC.FR-0001", "upsert")])
        self.assertEqual(docs["requirements.json"]["items"], [{"statement": "x", "id": "FR-0001"}])

    def test_absorbing_regenerated_artifact_skips_earlier_folded_deltas(self):
        from merge import merge
        early = {"id": "FR-0002", "action": "add", "up": ["use-case-behavior-cr"], "body": {"statement": "folded"}}
        path = os.path.join(self.tmp, "change-delta-requirements-CR-0-20261114T000001Z.json")
        json.dump({"_schema": L.DELTA_SCHEMA, "cr": "CR-0", "stage": "requirements", "upstream": [], "records": [early]}, open(path, "w"))
        regen = os.path.join(self.tmp, "requirements-regen.json")
        json.dump({"items": [{"id": "FR-0001"}, {"id": "FR-0002", "statement": "folded"}]}, open(regen, "w"))
        arts = [{"path": path, "sha256": L.sha256_file(path), "kind": "delta", "cr": "CR-0"},
                {"path": regen, "sha256": L.sha256_file(regen), "kind": "regenerated", "cr": "CR-0", "absorbs_folded": True}]
        stage = self.f.manifest["stages"][ORDER.index("requirements")]
        stage["artifacts"] = arts
        d = json.load(open(self.stages))
        d["merge_targets"]["requirements"][0]["artifact"] = "requirements*.json"
        json.dump(d, open(self.stages, "w"))
        docs, prov = merge(self.f.manifest, "requirements", None, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual(prov["absorbed"], [path])
        self.assertEqual(prov["applied"], [])
        stage["artifacts"][1].pop("absorbs_folded")
        _, prov = merge(self.f.manifest, "requirements", None, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual(prov["folded_errors"], ["FR-0002 is added but requirements-regen.json/items already has it"])


    def test_own_delta_of_absorbing_regenerated_artifact_is_absorbed(self):
        from merge import merge
        regen = os.path.join(self.tmp, "requirements-regen.json")
        json.dump({"items": [{"id": "FR-0001"}, {"id": "FR-0003"}]}, open(regen, "w"))
        own = os.path.join(self.tmp, "change-delta-requirements-CR-9-20261114T000002Z.json")
        json.dump({"_schema": L.DELTA_SCHEMA, "cr": "CR-9", "stage": "requirements", "upstream": [],
                   "records": [{"id": "FR-0003", "action": "add", "up": ["CR-9"], "body": {}}]}, open(own, "w"))
        later = os.path.join(self.tmp, "change-delta-requirements-CR-10-20261114T000003Z.json")
        json.dump({"_schema": L.DELTA_SCHEMA, "cr": "CR-10", "stage": "requirements", "upstream": [],
                   "records": [{"id": "FR-0004", "action": "add", "up": ["CR-10"], "body": {}}]}, open(later, "w"))
        stage = self.f.manifest["stages"][ORDER.index("requirements")]
        stage["artifacts"] = [{"path": regen, "sha256": L.sha256_file(regen), "kind": "regenerated", "cr": "CR-9", "absorbs_folded": True},
                              {"path": own, "sha256": L.sha256_file(own), "kind": "delta", "cr": "CR-9"},
                              {"path": later, "sha256": L.sha256_file(later), "kind": "delta", "cr": "CR-10"}]
        d = json.load(open(self.stages))
        d["merge_targets"]["requirements"][0]["artifact"] = "requirements*.json"
        json.dump(d, open(self.stages, "w"))
        docs, prov = merge(self.f.manifest, "requirements", None, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual(prov["absorbed"], [own])
        self.assertEqual([a["id"] for a in prov["applied"]], ["FR-0004"])

@unittest.skipUnless(os.environ.get("CHANGE_MANIFEST") and os.environ.get("CHANGE_MANIFEST_OLD_ROOT"),
                     "set CHANGE_MANIFEST and CHANGE_MANIFEST_OLD_ROOT to run on a real design")
class RealManifestTests(unittest.TestCase):
    """Copy the real artifacts, edit a copy, and confirm the stale set on the real graph."""

    @classmethod
    def setUpClass(cls):
        cls.m = L.load_manifest(os.environ["CHANGE_MANIFEST"])
        cls.tmp = tempfile.mkdtemp()
        cls.old = os.environ["CHANGE_MANIFEST_OLD_ROOT"]
        cls.new = os.path.join(cls.tmp, "root") + "/"
        for s in cls.m["stages"]:
            for a in s["artifacts"]:
                dst = L.rebased(a["path"], (cls.old, cls.new))
                if not os.path.exists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(a["path"], dst)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def state(self):
        return compute_state(self.m, rebase=(self.old, self.new))

    def copy_of(self, stage, i=0):
        a = next(s for s in self.m["stages"] if s["id"] == stage)["artifacts"][i]
        return L.rebased(a["path"], (self.old, self.new))

    def test_copies_are_clean(self):
        self.assertEqual(self.state()["stale"], [])

    def test_behavior_edit_on_real_graph(self):
        p = self.copy_of("use-case-behavior")
        keep = open(p, "rb").read()
        try:
            d = json.loads(keep)
            d["records"][0]["trigger"] += " Edited by test."
            open(p, "w").write(json.dumps(d))
            st = self.state()
            self.assertEqual(st["changed"], ["use-case-behavior"])
            self.assertEqual(st["stale"], ["requirements", "form-function", "decision-network", "decision-triage",
                                           "house-of-quality", "architecture-handoff", "slice-plans"])
        finally:
            open(p, "wb").write(keep)

    def test_canvas_page_edits(self):
        p = self.copy_of("context-diagram")
        keep = open(p, "rb").read()
        try:
            d = json.loads(keep)
            next(pg for pg in d["pages"] if pg["id"] == "page-16")["name"] += " edited"
            open(p, "w").write(json.dumps(d))
            self.assertEqual(self.state()["stale"], [], "a page no stage reads must stale nothing")
            next(pg for pg in d["pages"] if pg["id"] == "page-3")["name"] += " edited"
            open(p, "w").write(json.dumps(d))
            st = self.state()
            self.assertEqual(st["changed"], ["use-cases"])
            self.assertEqual(set(st["stale"]), L.downstream(EDGES, ["use-cases"]))
            self.assertNotIn("data-flows", st["stale"])
        finally:
            open(p, "wb").write(keep)


if __name__ == "__main__":
    unittest.main(verbosity=2)
