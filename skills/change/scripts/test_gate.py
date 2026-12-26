"""Tests for the stage copy, merge targets, fold gate, seed and interpreter. Run: python3 test_gate.py

Drawing, regenerated, stale-base, new-stage and real-design tests live in test_gate_drawing.py.
"""
import contextlib
import glob
import json
import os
import re
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import links as L  # noqa: E402
import stage_contract as SC  # noqa: E402
from change_fixtures import Fixture, ORDER, EDGES, CR_ID, writes_die_half_way  # noqa: E402

CHANGE_ERR = (L.ChangeError,)

FAKE = textwrap.dedent('''
    import json, os, sys
    sys.path.insert(0, %(here)r)
    import stage_contract as SC
    STAGE = %(stage)r

    def check(args, report):
        doc = SC.one_doc(args.docs, STAGE + ".json")
        if doc.get("crash"):
            raise SC.BadInput("the copy asked for a crash")
        if args.need:
            doc_need = args.need
            if not os.path.exists(doc_need):
                raise SC.BadInput("project input is missing")
        report.per_record("X.R1", "fixture", [e["id"] for e in doc["items"] if e.get("bad")])
        report.rule("X.S1", "fixture", "stage", ["/stage_bad/%%d" %% i for i in range(doc.get("stage_bad", 0))])
        report.rule("X.UP", "fixture", "stage", [u for u in %(ups)r if u not in args.upstream])
        report.rule("X.S2", "fixture", "stage", [e["id"] for e in doc["items"] if e.get("heavy")])
        if doc.get("blocked") or any(e.get("blocks") for e in doc["items"]):
            report.not_run("X.S3", "fixture", "stage", "X.S1 must pass first")
        else:
            report.rule("X.S3", "fixture", "stage", ["/deep/%%d" %% i for i in range(doc.get("deep_bad", 0))])

    def draw(args):
        return {"format": "openflowkit.scene", "pages": [{"id": "p1", "nodes": []}]}

    if __name__ == "__main__":
        spec = SC.StageSpec(stage=STAGE, script=__file__, other_commands=lambda argv: 3, check=check, draw=draw,
                            check_flags=(("--need", {"default": None}),))
        sys.exit(SC.run(spec, sys.argv[1:]))
''')


def dump(path, doc):
    with open(path, "w") as f:
        json.dump(doc, f)


def load(path):
    with open(path) as f:
        return json.load(f)


class GateFixture(Fixture):
    """The Fixture project, a stages file with one merge target per stage, and fake scripts for chosen stages."""

    def __init__(self, root, built=("fmea", "ffbd"), drawing=()):
        super().__init__(root)
        self.prd = os.path.join(root, "prd")
        d = load(L.STAGES_PATH)
        d["interpreter"] = sys.executable
        d["merge_targets"] = {sid: [{"artifact": f"{sid}.json", "pointer": "/items", "ids": f"^{sid}-n\\d+$"}]
                              for sid in ORDER if sid not in ("architecture-handoff", L.SLICE_STAGE)}
        for s in d["stages"]:
            sid = s["id"]
            s["script"] = f"skills/{sid}/scripts/stage.py"
            s["check_command"] = ["{python}", "{script}", "check", "--copy", "{copy}", "--report", "{report}"]
            s["drawing"] = sid in drawing
            s["inputs"] = ["need"] if sid == "n2" else []
            if sid in built:
                p = os.path.join(self.prd, s["script"])
                os.makedirs(os.path.dirname(p))
                with open(p, "w") as f:
                    f.write(FAKE % {"here": HERE, "stage": sid, "ups": [a for a, b in EDGES if b == sid]})
        self.stages = os.path.join(root, "stages.json")
        dump(self.stages, d)
        self.manifest_path = os.path.join(root, "change-links-fix-20261114T000000Z.json")
        self.manifest["project"] = "fix"
        dump(self.manifest_path, self.manifest)
        self.cr_path = os.path.join(root, f"change-request-{CR_ID}-20261114T000000Z.json")
        dump(self.cr_path, self.cr)

    def edit_baseline(self, sid, **fields):
        """Rewrite a baseline artifact and repin it, as if the project had always looked this way."""
        art = self.manifest["stages"][ORDER.index(sid)]["artifacts"][0]
        doc = load(art["path"])
        doc.update(fields)
        dump(art["path"], doc)
        art["sha256"] = L.sha256_file(art["path"])
        for link in self.manifest["links"]:
            for pin in link["pin"]:
                if pin["path"] == art["path"]:
                    pin["sha256"] = art["sha256"]
        dump(self.manifest_path, self.manifest)

    def change(self, extra=None):
        """Run the full change. extra maps a stage to more records, each with an ID <stage>-n<digits>."""
        extra = extra or {}
        for sid in ORDER:
            cited = [r["id"] for u, b in EDGES if b == sid for r in extra.get(u, [])]
            recs = [self.chain_record(sid, extra_up=cited)]
            for r in extra.get(sid, []):
                recs.append({"action": "add", "up": recs[0]["up"], **r})
            self.write_delta(sid, recs, stages_path=self.stages)

    def fold(self, **kw):
        from fold import fold
        return fold(self.manifest, self.manifest_path, self.cr, self.cr_path, [], stages_path=self.stages,
                    prd_root=self.prd, out_dir=self.root, **kw)


class Base(unittest.TestCase):
    built, drawing = ("fmea", "ffbd"), ()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.f = GateFixture(self.tmp, self.built, self.drawing)


class CopyTests(Base):
    def test_copy_holds_every_data_artifact_and_names_the_change_records(self):
        from merge import write_copy
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"x": 1}}]})
        folder = write_copy(self.f.manifest, "fmea", self.f.cr, os.path.join(self.tmp, "c1"), stages_path=self.f.stages)
        self.assertEqual(sorted(os.listdir(folder)), ["fmea.json", "merge-provenance.json"])
        self.assertIn("fmea-n1", [e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]])
        self.assertEqual(sorted(SC.change_records(folder)), ["fmea-cr", "fmea-n1"])

    def test_baseline_copy_has_no_change_records(self):
        from merge import write_copy
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {}}]})
        folder = write_copy(self.f.manifest, "fmea", None, os.path.join(self.tmp, "c0"), stages_path=self.f.stages)
        self.assertEqual(SC.change_records(folder), [])
        self.assertEqual([e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]], ["fmea-1"])

    def test_copy_hash_is_stable_and_follows_the_data(self):
        from merge import write_copy
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"x": 1}}]})
        a = write_copy(self.f.manifest, "fmea", self.f.cr, os.path.join(self.tmp, "a"), stages_path=self.f.stages)
        b = write_copy(self.f.manifest, "fmea", self.f.cr, os.path.join(self.tmp, "b"), stages_path=self.f.stages)
        c = write_copy(self.f.manifest, "fmea", None, os.path.join(self.tmp, "c"), stages_path=self.f.stages)
        self.assertEqual(SC.copy_sha256(a), SC.copy_sha256(b))
        self.assertNotEqual(SC.copy_sha256(a), SC.copy_sha256(c))

    def test_stage_with_no_merge_target_gets_a_file_list_with_its_records(self):
        from merge import write_copy
        self.f.change()
        folder = write_copy(self.f.manifest, "architecture-handoff", self.f.cr, os.path.join(self.tmp, "u"), stages_path=self.f.stages)
        doc = load(os.path.join(folder, "stage-files.json"))
        self.assertEqual(doc["_schema"], "prd.stage-files.v1")
        art = self.f.manifest["stages"][ORDER.index("architecture-handoff")]["artifacts"][0]
        self.assertEqual([(a["path"], a["sha256"]) for a in doc["artifacts"]], [(art["path"], art["sha256"])])
        self.assertEqual([r["id"] for r in doc["records"]], ["architecture-handoff-cr"])
        self.assertEqual(doc["records"][0]["cr"], CR_ID)
        self.assertEqual(SC.change_records(folder), ["architecture-handoff-cr"])

    def test_canvas_artifact_keeps_its_pages_and_page_hash_in_the_file_list(self):
        from merge import write_copy
        canvas = os.path.join(self.tmp, "canvas.openflow.json")
        dump(canvas, {"pages": [{"id": "page-1", "nodes": [{"id": "uc1"}]}, {"id": "page-2", "nodes": []}]})
        st = self.f.manifest["stages"][ORDER.index("architecture-handoff")]
        st["artifacts"] = [{"path": canvas, "pages": ["page-1"], "sha256": L.sha256_pages(canvas, ["page-1"])}]
        folder = write_copy(self.f.manifest, "architecture-handoff", None, os.path.join(self.tmp, "u"), stages_path=self.f.stages)
        doc = load(os.path.join(folder, "stage-files.json"))
        self.assertEqual(doc["artifacts"][0]["pages"], ["page-1"])
        before = SC.copy_sha256(folder)
        dump(canvas, {"pages": [{"id": "page-1", "nodes": [{"id": "uc1"}, {"id": "uc2"}]}, {"id": "page-2", "nodes": []}]})
        st["artifacts"][0]["sha256"] = L.sha256_pages(canvas, ["page-1"])
        again = write_copy(self.f.manifest, "architecture-handoff", None, os.path.join(self.tmp, "u2"), stages_path=self.f.stages)
        self.assertNotEqual(SC.copy_sha256(again), before)

    def test_write_copy_refuses_a_folder_that_exists(self):
        from merge import write_copy
        os.makedirs(os.path.join(self.tmp, "c"))
        with self.assertRaises(CHANGE_ERR):
            write_copy(self.f.manifest, "fmea", None, os.path.join(self.tmp, "c"), stages_path=self.f.stages)

    def test_two_artifacts_with_one_file_name_are_refused_naming_both_paths(self):
        from merge import write_copy
        arts = self.f.manifest["stages"][ORDER.index("fmea")]["artifacts"]
        first = arts[0]["path"]
        second = os.path.join(self.tmp, "older", "fmea.json")
        os.makedirs(os.path.dirname(second))
        dump(second, {"items": [{"id": "fmea-2"}]})
        arts.append({"path": second, "sha256": L.sha256_file(second)})
        folder = os.path.join(self.tmp, "copy")
        with self.assertRaises(CHANGE_ERR) as ctx:
            write_copy(self.f.manifest, "fmea", None, folder, stages_path=self.f.stages)
        self.assertIn(first, str(ctx.exception))
        self.assertIn(second, str(ctx.exception))
        self.assertFalse(os.path.exists(folder))

    def test_copy_interrupted_while_writing_its_provenance_leaves_no_unreadable_provenance(self):
        from merge import write_copy, PROVENANCE
        folder = os.path.join(self.tmp, "copy")
        with writes_die_half_way(PROVENANCE), contextlib.suppress(OSError, *CHANGE_ERR):
            write_copy(self.f.manifest, "fmea", None, folder, stages_path=self.f.stages)
        if os.path.exists(folder):
            self.assertIsInstance(load(os.path.join(folder, PROVENANCE)), dict)


class MergeTargetTests(Base):
    """Target kinds added for records the merge used to skip."""

    def targets(self, sid, targets, **fields):
        d = load(self.f.stages)
        d["merge_targets"][sid] = targets
        dump(self.f.stages, d)
        if fields:
            self.f.edit_baseline(sid, **fields)

    def merged(self, sid, records, cr=True):
        from merge import merge
        self.f.change({sid: records})
        return merge(self.f.manifest, sid, self.f.cr if cr else None, stages_path=self.f.stages)

    def test_stage_effect_record_lands_in_the_effects_file(self):
        docs, prov = self.merged("fmea", [{"id": "EFF.fmea.CR-1", "kind": "stage_effect", "body": {"note": "no row changes"}}])
        self.assertEqual([n["id"] for n in prov["not_merged"]], ["fmea-cr"])
        self.assertEqual([r["id"] for r in docs["stage-effects.json"]["records"]], ["EFF.fmea.CR-1"])
        self.assertEqual(docs["stage-effects.json"]["records"][0]["cr"], CR_ID)

    def test_effects_target_takes_a_record_by_its_id(self):
        self.targets("fmea", [{"ids": "^fmea-n\\d+$", "effects": True}])
        docs, prov = self.merged("fmea", [{"id": "fmea-n7", "kind": "plane_measures", "body": {"N1": 70}}])
        self.assertEqual([n["id"] for n in prov["not_merged"]], ["fmea-cr"])
        self.assertIn({"id": "fmea-n7", "kind": "plane_measures", "action": "add", "body": {"N1": 70}, "cr": CR_ID},
                      docs["stage-effects.json"]["records"])

    def test_record_with_an_unknown_id_and_another_kind_is_still_not_merged(self):
        _, prov = self.merged("fmea", [{"id": "ODD-1", "kind": "failure_mode", "body": {}}])
        self.assertEqual([n["id"] for n in prov["not_merged"]], ["fmea-cr", "ODD-1"])

    def test_element_with_no_id_is_found_by_its_key_fields(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/cells", "ids": "^fmea-n\\d+$",
                               "keys": ["function_id", "form_id"]}],
                     cells=[{"function_id": "F.1", "form_id": "FR.1", "relation": "primary"}])
        docs, prov = self.merged("fmea", [
            {"id": "fmea-n1", "body": {"function_id": "F.2", "form_id": "FR.1", "relation": "primary"}},
            {"id": "fmea-n2", "action": "revise", "body": {"function_id": "F.1", "form_id": "FR.1", "relation": "support"}}])
        self.assertEqual(prov["errors"], [])
        self.assertEqual(docs["fmea.json"]["cells"], [{"function_id": "F.1", "form_id": "FR.1", "relation": "support"},
                                                      {"function_id": "F.2", "form_id": "FR.1", "relation": "primary"}])

    def test_key_field_add_of_an_existing_element_is_an_error(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/cells", "ids": "^fmea-n\\d+$", "keys": ["a"]}],
                     cells=[{"a": 1}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"a": 1}}])
        self.assertEqual(len(prov["errors"]), 1)

    def test_one_record_lands_in_two_lists_and_drops_a_field_in_the_first(self):
        self.targets("fmea", [
            {"artifact": "fmea.json", "pointer": "/cells", "ids": "^fmea-n\\d+$", "keys": ["f", "g"], "drop": ["basis"],
             "and_next": True},
            {"artifact": "fmea.json", "pointer": "/cell_basis", "ids": "^fmea-n\\d+$", "keys": ["f", "g"]}],
            cells=[], cell_basis=[])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"f": "F.1", "g": "FR.1", "basis": "why"}}])
        self.assertEqual(docs["fmea.json"]["cells"], [{"f": "F.1", "g": "FR.1"}])
        self.assertEqual(docs["fmea.json"]["cell_basis"], [{"f": "F.1", "g": "FR.1", "basis": "why"}])
        self.assertEqual(len([a for a in prov["applied"] if a["id"] == "fmea-n1"]), 2)

    def test_function_arrows_move_to_the_arrow_list_and_replaced_arrows_leave_it(self):
        self.targets("ffbd", [{"artifact": "ffbd.json", "pointer": "/items", "ids": "^ffbd-n\\d+$",
                               "append": {"arrows": "/arrows"}, "remove": {"replaces_arrows": "/arrows"},
                               "match": ["from", "to", "kind"]}],
                     arrows=[{"from": "A", "to": "B", "kind": "precedes"}, {"from": "B", "to": "C", "kind": "precedes"}])
        docs, prov = self.merged("ffbd", [{"id": "ffbd-n1", "body": {
            "name": "New", "arrows": [{"from": "A", "to": "ffbd-n1", "kind": "precedes", "label": "x"},
                                      {"from": "ffbd-n1", "to": "B", "kind": "precedes"},
                                      {"from": "B", "to": "C", "kind": "precedes"}],
            "replaces_arrows": [{"from": "A", "to": "B", "kind": "precedes", "label": "old label"}]}}])
        self.assertEqual(prov["errors"], [])
        doc = docs["ffbd.json"]
        self.assertEqual(doc["items"][-1], {"name": "New", "id": "ffbd-n1"})
        self.assertEqual([(a["from"], a["to"]) for a in doc["arrows"]], [("B", "C"), ("A", "ffbd-n1"), ("ffbd-n1", "B")])

    def test_replaced_arrow_that_is_not_there_is_an_error(self):
        self.targets("ffbd", [{"artifact": "ffbd.json", "pointer": "/items", "ids": "^ffbd-n\\d+$",
                               "remove": {"replaces_arrows": "/arrows"}, "match": ["from", "to", "kind"]}], arrows=[])
        _, prov = self.merged("ffbd", [{"id": "ffbd-n1", "body": {"replaces_arrows": [{"from": "A", "to": "B", "kind": "precedes"}]}}])
        self.assertIn("ffbd-n1 replaces an arrow that /arrows lacks", prov["errors"][0])

    def test_retired_function_takes_its_arrows_with_it(self):
        self.targets("ffbd", [{"artifact": "ffbd.json", "pointer": "/items", "ids": "^ffbd-\\d+$",
                               "append": {"arrows": "/arrows"}, "match": ["from", "to", "kind"], "ends": ["from", "to"]}],
                     arrows=[{"from": "ffbd-1", "to": "B", "kind": "precedes"}, {"from": "B", "to": "C", "kind": "precedes"}])
        docs, _ = self.merged("ffbd", [{"id": "ffbd-1", "action": "retire"}])
        self.assertEqual(docs["ffbd.json"]["arrows"], [{"from": "B", "to": "C", "kind": "precedes"}])

    def test_set_field_record_patches_one_field_of_many_elements(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/allocations", "ids": "^fmea-n\\d+$",
                               "mode": "set_field", "map": "functions", "field": "functions"}],
                     allocations=[{"id": "NFR-1", "functions": [], "keep": 1}, {"id": "NFR-2", "functions": ["F.9"]}])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"functions": {"NFR-1": ["F.1", "F.2"]}, "note": "x"}}])
        self.assertEqual(docs["fmea.json"]["allocations"], [{"id": "NFR-1", "functions": ["F.1", "F.2"], "keep": 1},
                                                            {"id": "NFR-2", "functions": ["F.9"]}])
        self.assertEqual(prov["errors"], [])

    def test_trace_check_reads_a_stage_with_an_effects_target(self):
        from check import check
        self.targets("fmea", [{"ids": "^fmea-n\\d+$", "effects": True},
                              {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-\\d+$"}])
        self.f.change({"fmea": [{"id": "fmea-n7", "action": "revise", "kind": "plane_measures", "body": {"N1": 70}},
                                {"id": "fmea-1", "action": "revise", "body": {}}]})
        codes = [c for c, _ in check(self.f.manifest, self.f.cr, stages_path=self.f.stages)[0]]
        self.assertNotIn("T8", codes)

    def test_missing_target_or_side_list_is_an_error_not_a_crash(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/no/such/list", "ids": "^fmea-n\\d+$"}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual(prov["errors"], ["fmea-n1 has the target fmea.json/no/such/list, which the file lacks"])
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$",
                               "append": {"arrows": "/arrows"}, "match": ["from", "to"]}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"arrows": [{"from": "a", "to": "b"}]}}])
        self.assertEqual(len(prov["errors"]), 1)
        self.assertIn("/arrows", prov["errors"][0])

    def test_if_present_targets_skip_or_match_by_file_shape(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/new/rows", "ids": "^fmea-n\\d+$", "if_present": True},
                              {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$"}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual((prov["errors"], [a["pointer"] for a in prov["applied"] if a["id"] == "fmea-n1"]), ([], ["/items"]))
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/new/rows", "ids": "^fmea-n\\d+$", "if_present": True},
                              {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$"}], new={"rows": []})
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual([a["pointer"] for a in prov["applied"] if a["id"] == "fmea-n1"], ["/new/rows"])
        self.assertEqual(docs["fmea.json"]["new"]["rows"], [{"x": 1, "id": "fmea-n1"}])

    def test_if_present_with_and_next_and_wrong_container_kind(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/rows", "ids": "^fmea-n\\d+$", "if_present": True, "and_next": True},
                              {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$"}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {}}])
        self.assertEqual([a["pointer"] for a in prov["applied"] if a["id"] == "fmea-n1"], ["/items"])
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/shape/rows", "ids": "^fmea-n\\d+$", "if_present": True},
                              {"artifact": "fmea.json", "pointer": "/shape", "ids": "^fmea-n\\d+$"}], shape=[])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {}}])
        self.assertEqual((prov["errors"], docs["fmea.json"]["shape"]), ([], [{"id": "fmea-n1"}]))

    def test_list_item_target_adds_removes_and_validates(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/order", "ids": "^ORDER\\.EC\\.\\d+$", "mode": "list_item",
                               "strip_prefix": "ORDER.EC.", "as": "int"},
                              {"artifact": "fmea.json", "pointer": "/nodes", "ids": "^NODE\\.", "mode": "list_item",
                               "strip_prefix": "NODE."}], order=[1, 2], nodes=["DN.01"])
        docs, prov = self.merged("fmea", [{"id": "ORDER.EC.3", "kind": "order", "body": {"why": "new characteristic"}},
                                          {"id": "ORDER.EC.1", "action": "retire", "kind": "order"},
                                          {"id": "NODE.DN.13", "kind": "node", "body": {"why": "new decision"}}])
        self.assertEqual((prov["errors"], docs["fmea.json"]["order"], docs["fmea.json"]["nodes"]),
                         ([], [2, 3], ["DN.01", "DN.13"]))
        self.assertEqual(prov["unread_change_records"], [])
        _, prov = self.merged("fmea", [{"id": "NODE.DN.01", "kind": "node", "body": {"x": 1}},
                                       {"id": "NODE.DN.09", "action": "retire", "kind": "node"},
                                       {"id": "NODE.DN.02", "action": "revise", "kind": "node", "body": {"x": 1}}])
        self.assertEqual(len(prov["errors"]), 3)

    def test_set_field_missing_and_atomic_rollbacks(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/allocations", "ids": "^fmea-n\\d+$",
                               "mode": "set_field", "map": "functions", "field": "functions"}], allocations=[])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"functions": {"NFR-1": ["F.1"]}}}])
        self.assertIn("NFR-1", prov["errors"][0])
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$",
                               "split": {"note": "/notes"}}], items=[{"id": "fmea-1"}, {"id": "fmea-n1"}], notes={})
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"note": "second"}}])
        self.assertEqual((len(prov["errors"]), docs["fmea.json"]["notes"]), (1, {}))
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$", "and_next": True},
                              {"artifact": "fmea.json", "pointer": "/others", "ids": "^fmea-n\\d+$"}],
                     items=[{"id": "fmea-1"}], others=[{"id": "fmea-n1"}])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual((len(prov["errors"]), docs["fmea.json"]["items"]), (1, [{"id": "fmea-1"}]))
        self.assertEqual([a for a in prov["applied"] if a["id"] == "fmea-n1"], [])

    def test_existing_delta_with_an_unknown_action_is_an_error_and_applies_nothing(self):
        from merge import merge
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"x": 1}}]})
        path = sorted(glob.glob(os.path.join(self.tmp, "change-delta-fmea-*.json")))[-1]
        doc = load(path)
        doc["records"][-1]["action"] = "rename"
        dump(path, doc)
        _, prov = merge(self.f.manifest, "fmea", self.f.cr, stages_path=self.f.stages)
        self.assertEqual(len(prov["errors"]), 1)
        self.assertIn("rename", prov["errors"][0])
        self.assertEqual([a for a in prov["applied"] if a["id"] == "fmea-n1"], [])


class GateTests(Base):
    def test_clean_change_folds_and_stores_a_count_per_changed_stage(self):
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(set(new["stage_failures"]), set(ORDER))
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 0)
        self.assertRegex(new["stage_failures"]["fmea"]["check_id"], "^[0-9a-f]{64}$")
        self.assertEqual(new["stage_failures"]["n2"], {"count": 1, "check_id": "not-built", "not_run": 0})

    def test_new_record_that_breaks_a_record_rule_refuses_the_fold(self):
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"bad": True}}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G2"])
        self.assertIn("fmea X.R1: fmea-n1", issues[0][1])

    def test_old_bad_row_and_existing_stage_failure_fold(self):
        self.f.edit_baseline("fmea", items=[{"id": "fmea-1", "bad": True}], stage_bad=1)
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"x": 1}}]})
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"]["fmea"]["count"]), ([], 2))

    def test_change_that_raises_the_stage_count_refuses_the_fold(self):
        self.f.edit_baseline("fmea", stage_bad=1)
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"heavy": True}}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G3"])
        self.assertIn("fmea stage failures rose from 1 to 2", issues[0][1])
        self.assertIn("X.S2", issues[0][1])

    def test_stored_count_is_never_the_yardstick(self):
        """The count before the change is measured in the same fold, with the same script, inputs and targets."""
        self.f.edit_baseline("fmea", stage_bad=2)
        check_id = SC.compute_check_id(os.path.join(self.f.prd, "skills/fmea/scripts/stage.py"))
        self.f.manifest["stage_failures"] = {"fmea": {"count": 0, "check_id": check_id}}
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 2)

    def test_new_project_input_that_raises_the_count_still_folds(self):
        f = GateFixture(tempfile.mkdtemp(), built=("n2",))
        self.addCleanup(shutil.rmtree, f.root)
        f.edit_baseline("n2", blocked=True, deep_bad=5)
        f.change()
        need = os.path.join(f.root, "n2-spec.json")
        dump(need, {})
        _, issues = f.fold(stage_inputs={"n2": {"need": need}})
        self.assertEqual(issues, [])

    def test_fix_that_lets_a_blocked_rule_run_folds_though_the_count_rises(self):
        self.f.edit_baseline("fmea", items=[{"id": "fmea-1"}, {"id": "fmea-n9", "blocks": True}], deep_bad=4)
        self.f.change({"fmea": [{"id": "fmea-n9", "action": "retire"}]})
        new, issues = self.f.fold()
        self.assertEqual(issues, [], "the change removes the block, so four old failures become visible")
        self.assertEqual((new["stage_failures"]["fmea"]["count"], new["stage_failures"]["fmea"]["not_run"]), (4, 0))

    def test_blocked_rule_is_counted_and_blocking_with_regression_refuses(self):
        self.f.edit_baseline("fmea", blocked=True)
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"]["fmea"]["count"], new["stage_failures"]["fmea"]["not_run"]), ([], 1, 1))
        self.f.edit_baseline("fmea", blocked=False)
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"blocks": True, "heavy": True}}]})
        new2, issues2 = self.f.fold()
        self.assertIsNone(new2)
        self.assertEqual([c for c, _ in issues2], ["G3"])

    def test_stored_counts_of_untouched_stages_are_carried(self):
        self.f.manifest["stage_failures"] = {"fmea": {"count": 0, "check_id": "x"}, "elsewhere": {"count": 7, "check_id": "y"}}
        self.f.change()
        new, _ = self.f.fold()
        self.assertEqual(new["stage_failures"]["elsewhere"], {"count": 7, "check_id": "y"})

    def test_bad_input_from_a_check_refuses_the_fold(self):
        self.f.change({"ffbd": [{"id": "ffbd-n1", "body": {}}]})
        self.f.edit_baseline("ffbd", crash=True)
        for sid in ORDER[ORDER.index("ffbd"):]:
            self.f.write_delta(sid, [self.f.chain_record(sid)], stages_path=self.f.stages)
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G1"])
        self.assertIn("ffbd check exited 2", issues[0][1])

    def bad_history(self):
        """A folded delta that revises a row the stage lacks. History cannot be rewritten, so it must not stop later folds."""
        delta = os.path.join(self.tmp, "change-delta-fmea-CR-0-20261113T000000Z.json")
        dump(delta, {"_schema": L.DELTA_SCHEMA, "cr": "CR-0", "stage": "fmea", "upstream": [],
                     "records": [{"id": "fmea-n404", "action": "revise", "up": ["CR-0"], "body": {}}]})
        st = self.f.manifest["stages"][ORDER.index("fmea")]
        st["artifacts"].append({"path": delta, "sha256": L.sha256_file(delta), "kind": "delta", "cr": "CR-0"})
        for link in self.f.manifest["links"]:
            if link["from"] == "fmea":
                link["pin"] = [{"path": a["path"], "sha256": a["sha256"]} for a in st["artifacts"]]
        dump(self.f.manifest_path, self.f.manifest)

    def test_merge_error_in_folded_history_is_a_counted_stage_failure(self):
        from merge import merge
        self.bad_history()
        self.f.change()
        _, prov = merge(self.f.manifest, "fmea", self.f.cr, stages_path=self.f.stages)
        self.assertEqual((prov["errors"], len(prov["folded_errors"])), ([], 1))
        new, issues = self.f.fold()
        self.assertEqual((issues, new["stage_failures"]["fmea"]["count"]), ([], 1))
        report = load(new["closed_changes"][-1]["stage_reports"]["fmea"]["path"])
        rule = {r["rule_id"]: r for r in report["rules"]}["FMEA.MERGE"]
        self.assertEqual((rule["class"], rule["status"]), ("stage", "fail"))
        self.assertIn("fmea-n404", rule["evidence"][0])
        self.assertEqual(report["counts"]["stage_failures"], 1)

    def test_merge_error_in_the_open_change_refuses_the_fold(self):
        self.f.change({"fmea": [{"id": "fmea-n404", "action": "revise", "body": {}}]})
        from check import check
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertTrue(issues)
        if not [c for c, _ in check(self.f.manifest, self.f.cr, stages_path=self.f.stages)[0]]:
            self.assertEqual([c for c, _ in issues], ["G1"])
            self.assertIn("merge of fmea failed", issues[0][1])

    def test_record_of_the_open_change_that_lands_nowhere_refuses_the_fold(self):
        self.f.change({"fmea": [{"id": "ODD-1", "kind": "new_kind", "body": {"x": 1}}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G5"])
        self.assertIn("fmea ODD-1", issues[0][1])
        self.assertIn("stage_effect", issues[0][1])

    def test_unmerged_record_in_a_stage_that_is_not_built_does_not_refuse(self):
        self.f.change({"n2": [{"id": "ODD-2", "kind": "new_kind", "body": {}}]})
        self.assertEqual(self.f.fold()[1], [])

    def test_effect_record_and_the_trace_record_of_a_stage_do_not_refuse(self):
        self.f.change({"fmea": [{"id": "EFF.fmea.CR-1", "kind": "stage_effect", "body": {"note": "none"}}]})
        self.assertEqual(self.f.fold()[1], [])

    def test_unmerged_record_of_a_folded_change_does_not_refuse(self):
        delta = os.path.join(self.tmp, "change-delta-fmea-CR-0-20261113T000000Z.json")
        dump(delta, {"_schema": L.DELTA_SCHEMA, "cr": "CR-0", "stage": "fmea", "upstream": [],
                     "records": [{"id": "ODD-0", "action": "add", "up": ["CR-0"], "body": {}}]})
        st = self.f.manifest["stages"][ORDER.index("fmea")]
        st["artifacts"].append({"path": delta, "sha256": L.sha256_file(delta), "kind": "delta", "cr": "CR-0"})
        for link in self.f.manifest["links"]:
            if link["from"] == "fmea":
                link["pin"] = [{"path": a["path"], "sha256": a["sha256"]} for a in st["artifacts"]]
        dump(self.f.manifest_path, self.f.manifest)
        self.f.change()
        self.assertEqual(self.f.fold()[1], [])

    def test_trace_failure_upstream_copies_and_pinned_reports(self):
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertIn("P3", [c for c, _ in issues])
        self.assertFalse([c for c, _ in issues if c.startswith("G")])
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        reports = new["closed_changes"][-1]["stage_reports"]
        self.assertEqual(set(reports), {"fmea", "ffbd"})
        report = load(reports["fmea"]["path"])
        self.assertEqual({r["rule_id"]: r["status"] for r in report["rules"]}["X.UP"], "pass")
        for sid, r in reports.items():
            self.assertTrue(os.path.basename(r["path"]).startswith(f"stage-report-{sid}-{CR_ID}-"))
            self.assertEqual(L.sha256_file(r["path"]), r["sha256"])
            self.assertIn(r["path"], [p["path"] for p in new["pinned_files"]])

    def test_project_input_reaches_the_check_and_unknown_input_refuses(self):
        f2 = GateFixture(tempfile.mkdtemp(), built=("n2",))
        self.addCleanup(shutil.rmtree, f2.root)
        f2.change()
        need = os.path.join(f2.root, "n2-spec.json")
        _, issues = f2.fold(stage_inputs={"n2": {"need": need}})
        self.assertEqual([c for c, _ in issues], ["G1"])
        dump(need, {})
        new, issues = f2.fold(stage_inputs={"n2": {"need": need}})
        self.assertEqual((issues, new["stage_inputs"]), ([], {"n2": {"need": need}}))
        self.f.change()
        with self.assertRaises(CHANGE_ERR):
            self.f.fold(stage_inputs={"fmea": {"nope": "x"}})


class SeedTests(Base):
    def test_seed_writes_counts_passes_baseline_and_refuses_bad_input(self):
        from seed import seed
        from check import check
        self.f.edit_baseline("fmea", stage_bad=3)
        new = seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)
        self.assertEqual(set(new["stage_failures"]), set(ORDER))
        self.assertEqual((new["stage_failures"]["fmea"]["count"], new["stage_failures"]["ffbd"]["count"]), (3, 0))
        self.assertEqual(new["stage_failures"]["n2"], {"count": 1, "check_id": "not-built", "not_run": 0})
        self.assertEqual(new["seeded_from"]["sha256"], L.sha256_file(self.f.manifest_path))
        self.assertEqual(set(new["stage_reports"]), {"fmea", "ffbd"})
        self.assertEqual(check(new, stages_path=self.f.stages)[0], [])
        self.f.edit_baseline("ffbd", crash=True)
        with self.assertRaises(CHANGE_ERR):
            seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)


class LiveTargetTests(unittest.TestCase):
    """The merge targets in the real stages.json land the record kinds a change can carry."""

    def land(self, stage, docs, records):
        from merge import targets_for, apply_record
        targets = load(L.STAGES_PATH)["merge_targets"][stage]
        errors, landed = [], {}
        for r in records:
            for t, name in targets_for(targets, docs, r["id"]):
                landed.setdefault(r["id"], []).append(t["pointer"])
                apply_record(docs[name], name, t, r, errors)
        return errors, landed

    def test_ffbd_gates_cross_cutting_rows_data_blocks_and_arrows_have_a_target(self):
        docs = {"ffbd-v1-2026-11-12.json": {"functions": [], "arrows": [{"from": "F.1", "to": "F.2", "kind": "precedes"}],
                                             "logic_gates": [], "data_blocks": [], "cross_cutting_pervasive": []}}
        errors, landed = self.land("ffbd", docs, [
            {"id": "OR.20", "body": {"kind": "OR", "open_pos": "node OR.20", "close_pos": "node OR.20.close", "purpose": "p"}},
            {"id": "CC.6", "body": {"name": "Audit", "applies_to": "Every function"}},
            {"id": "DB.orders", "body": {"name": "Orders", "feeds": ["F.1"], "source_actor": "Owner"}},
            {"id": "ARW.F.2.OR.20", "body": {"from": "F.2", "to": "OR.20", "kind": "precedes"}},
            {"id": "ARW.F.1.F.2", "action": "retire", "body": {"from": "F.1", "to": "F.2", "kind": "precedes"}}])
        self.assertEqual(errors, [])
        self.assertEqual(landed, {"OR.20": ["/logic_gates"], "CC.6": ["/cross_cutting_pervasive"], "DB.orders": ["/data_blocks"],
                                  "ARW.F.2.OR.20": ["/arrows"], "ARW.F.1.F.2": ["/arrows"]})
        doc = docs["ffbd-v1-2026-11-12.json"]
        self.assertEqual((doc["logic_gates"][0]["id"], doc["cross_cutting_pervasive"][0]["id"]), ("OR.20", "CC.6"))
        self.assertEqual(doc["data_blocks"], [{"name": "Orders", "feeds": ["F.1"], "source_actor": "Owner"}])
        self.assertEqual(doc["arrows"], [{"from": "F.2", "to": "OR.20", "kind": "precedes"}])

    def test_no_record_id_pattern_of_one_stage_matches_another_stage(self):
        samples = ["SYS.name", "SYS.source", "CTX.carrier", "IFX.carrier.1", "EFF.context-diagram.x",
                   "ACT.sender", "uc-01", "I1", "E1", "FACT.bay-open", "EFF.use-cases.x",
                   "F.1.9", "INV.F.1.9", "FR.06", "FR-0562", "NFR-001", "PAR-01", "BUD-01", "DEC-100", "TRI.DEC-100", "DN.19",
                   "EDGE-044", "C11", "C1.9", "C1", "CC.6", "OR.20", "AND.1", "IT.4", "DB.orders", "ARW.F.1.F.2", "IF-01", "EXT-05",
                   "EXT.21", "DE.158", "FM.230", "MAP.F.1.9.FR.06", "SCORE.F.1.9.FR.06", "OP.F.1.9.Order.take", "ALT.F.1.9",
                   "M5-D05", "ALC.FR-0562", "REL.PC.18.EC.29", "TGT.DN.19.EC.28", "PC.18", "EC.29", "29", "INT-01", "S1",
                   "p3-uc12", "cr12-uc97", "CR1-plane-measures", "DNRA.CR-3",
                   "CL.4", "AS.2", "EN.order_state", "VO.3", "WD.5", "NR.2", "IM.IF-01", "IM.EXT-05", "IM.SF-1", "IM.CL-3",
                   "SF-1", "CL-3", "BA.2", "DS.DB.main", "DB.main", "SR.A1", "KA.3", "EV.state", "TB.12", "XL.1", "DL.1",
                   "NS.1", "API.7", "SC.2", "ERR.4", "AUTH.1", "AC.1", "EX.1", "NA.1", "RN.CL.4", "CG-1", "CGD-1",
                   "TOOL.linter", "TG-1", "TL-1", "TF-1", "TD-1", "ACC.TD-1", "TR-1", "EFF.api-design.x"]
        targets = load(L.STAGES_PATH)["merge_targets"]
        shared = {("FR-0562", "architecture-handoff"), ("NFR-001", "architecture-handoff"), ("FM.230", "architecture-handoff"),
                  ("DEC-100", "decision-triage"), ("C11", "decomposition"), ("C1", "decision-network")}
        for rid in samples:
            homes = sorted({st for st, ts in targets.items() for t in ts if re.match(t["ids"], rid)})
            homes = [h for h in homes if (rid, h) not in shared]
            self.assertLessEqual(len(homes), 1, f"{rid} matches the targets of {homes}")


class InterpreterTests(unittest.TestCase):
    def test_a_stages_json_interpreter_missing_on_this_machine_falls_back_to_the_running_python(self):
        import gate
        here = os.path.abspath(__file__)
        with mock.patch.dict(os.environ):
            os.environ.pop("PRD_PYTHON", None)
            self.assertEqual(gate.interpreter({"interpreter": "/nonexistent/bin/python3"}), sys.executable)
            self.assertEqual(gate.interpreter({"interpreter": here}), here)
            os.environ["PRD_PYTHON"] = "/nonexistent/bin/python3"
            with self.assertRaises(CHANGE_ERR):
                gate.interpreter({"interpreter": here})


if __name__ == "__main__":
    unittest.main()
