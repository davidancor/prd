"""Tests for the stage copy, the fold gate, the drawing rule and the seed. Run: python3 test_gate.py

A fake stage script stands in for the real ones. It reads flags from the copy it checks:
  an item with "bad": true fails a per-record rule,
  "stage_bad": n at the top level fails a stage rule with n evidence items,
  "crash": true exits 2.
"""
import json
import os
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
from test_change import Fixture, ORDER, EDGES, CR_ID, writes_die_half_way  # noqa: E402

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
        sys.exit(SC.main(STAGE, sys.argv[1:], lambda argv: 3, check=check, draw=draw,
                         check_flags=[("--need", {"default": None})]))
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
                              for sid in ORDER if sid not in ("use-cases", L.SLICE_STAGE)}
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
        for l in self.manifest["links"]:
            for p in l["pin"]:
                if p["path"] == art["path"]:
                    p["sha256"] = art["sha256"]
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
        folder = write_copy(self.f.manifest, "use-cases", self.f.cr, os.path.join(self.tmp, "u"), stages_path=self.f.stages)
        doc = load(os.path.join(folder, "stage-files.json"))
        self.assertEqual(doc["_schema"], "prd.stage-files.v1")
        art = self.f.manifest["stages"][ORDER.index("use-cases")]["artifacts"][0]
        self.assertEqual([(a["path"], a["sha256"]) for a in doc["artifacts"]], [(art["path"], art["sha256"])])
        self.assertEqual([r["id"] for r in doc["records"]], ["use-cases-cr"])
        self.assertEqual(doc["records"][0]["cr"], CR_ID)
        self.assertEqual(SC.change_records(folder), ["use-cases-cr"])

    def test_canvas_artifact_keeps_its_pages_and_page_hash_in_the_file_list(self):
        from merge import write_copy
        canvas = os.path.join(self.tmp, "canvas.openflow.json")
        dump(canvas, {"pages": [{"id": "page-1", "nodes": [{"id": "uc1"}]}, {"id": "page-2", "nodes": []}]})
        st = self.f.manifest["stages"][ORDER.index("use-cases")]
        st["artifacts"] = [{"path": canvas, "pages": ["page-1"], "sha256": L.sha256_pages(canvas, ["page-1"])}]
        folder = write_copy(self.f.manifest, "use-cases", None, os.path.join(self.tmp, "u"), stages_path=self.f.stages)
        doc = load(os.path.join(folder, "stage-files.json"))
        self.assertEqual(doc["artifacts"][0]["pages"], ["page-1"])
        before = SC.copy_sha256(folder)
        dump(canvas, {"pages": [{"id": "page-1", "nodes": [{"id": "uc1"}, {"id": "uc2"}]}, {"id": "page-2", "nodes": []}]})
        st["artifacts"][0]["sha256"] = L.sha256_pages(canvas, ["page-1"])
        again = write_copy(self.f.manifest, "use-cases", None, os.path.join(self.tmp, "u2"), stages_path=self.f.stages)
        self.assertNotEqual(SC.copy_sha256(again), before)

    def test_write_copy_refuses_a_folder_that_exists(self):
        from merge import write_copy
        os.makedirs(os.path.join(self.tmp, "c"))
        with self.assertRaises(SystemExit):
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
        with self.assertRaises(SystemExit) as ctx:
            write_copy(self.f.manifest, "fmea", None, folder, stages_path=self.f.stages)
        self.assertIn(first, str(ctx.exception))
        self.assertIn(second, str(ctx.exception))
        self.assertFalse(os.path.exists(folder))

    def test_copy_interrupted_while_writing_its_provenance_leaves_no_unreadable_provenance(self):
        from merge import write_copy, PROVENANCE
        folder = os.path.join(self.tmp, "copy")
        with writes_die_half_way(PROVENANCE):
            try:
                write_copy(self.f.manifest, "fmea", None, folder, stages_path=self.f.stages)
            except (OSError, SystemExit):
                pass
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
        docs, prov = merge(self.f.manifest, sid, self.f.cr if cr else None, stages_path=self.f.stages)
        return docs, prov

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
        docs, prov = self.merged("fmea", [{"id": "ODD-1", "kind": "failure_mode", "body": {}}])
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
        docs, prov = self.merged("ffbd", [{"id": "ffbd-1", "action": "retire"}])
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

    def test_target_list_the_file_lacks_is_an_error_not_a_crash(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/no/such/list", "ids": "^fmea-n\\d+$"}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual(prov["errors"], ["fmea-n1 has the target fmea.json/no/such/list, which the file lacks"])

    def test_side_list_the_file_lacks_is_an_error_not_a_crash(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$",
                               "append": {"arrows": "/arrows"}, "match": ["from", "to"]}])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"arrows": [{"from": "a", "to": "b"}]}}])
        self.assertEqual(len(prov["errors"]), 1)
        self.assertIn("/arrows", prov["errors"][0])

    def test_target_marked_if_present_is_skipped_when_the_file_lacks_its_list(self):
        """One stage, two file shapes. The new-shape target comes first and steps aside for a file in the old shape."""
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/new/rows", "ids": "^fmea-n\\d+$", "if_present": True},
                              {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$"}])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual(prov["errors"], [])
        self.assertEqual([a["pointer"] for a in prov["applied"] if a["id"] == "fmea-n1"], ["/items"])

    def test_target_marked_if_present_takes_the_record_when_the_file_has_its_list(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/new/rows", "ids": "^fmea-n\\d+$", "if_present": True},
                              {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$"}], new={"rows": []})
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual([a["pointer"] for a in prov["applied"] if a["id"] == "fmea-n1"], ["/new/rows"])
        self.assertEqual(docs["fmea.json"]["new"]["rows"], [{"x": 1, "id": "fmea-n1"}])

    def test_if_present_target_with_and_next_lands_in_both_or_only_the_old_place(self):
        t = [{"artifact": "fmea.json", "pointer": "/rows", "ids": "^fmea-n\\d+$", "if_present": True, "and_next": True},
             {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$"}]
        self.targets("fmea", t)
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {}}])
        self.assertEqual([a["pointer"] for a in prov["applied"] if a["id"] == "fmea-n1"], ["/items"])

    def test_if_present_target_whose_place_is_another_container_kind_is_skipped(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/shape/rows", "ids": "^fmea-n\\d+$", "if_present": True},
                              {"artifact": "fmea.json", "pointer": "/shape", "ids": "^fmea-n\\d+$"}], shape=[])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {}}])
        self.assertEqual(prov["errors"], [])
        self.assertEqual(docs["fmea.json"]["shape"], [{"id": "fmea-n1"}])

    def test_list_item_target_adds_and_removes_a_plain_value(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/order", "ids": "^ORDER\\.EC\\.\\d+$", "mode": "list_item",
                               "strip_prefix": "ORDER.EC.", "as": "int"},
                              {"artifact": "fmea.json", "pointer": "/nodes", "ids": "^NODE\\.", "mode": "list_item",
                               "strip_prefix": "NODE."}], order=[1, 2], nodes=["DN.01"])
        docs, prov = self.merged("fmea", [{"id": "ORDER.EC.3", "kind": "order", "body": {"why": "new characteristic"}},
                                          {"id": "ORDER.EC.1", "action": "retire", "kind": "order"},
                                          {"id": "NODE.DN.13", "kind": "node", "body": {"why": "new decision"}}])
        self.assertEqual(prov["errors"], [])
        self.assertEqual(docs["fmea.json"]["order"], [2, 3])
        self.assertEqual(docs["fmea.json"]["nodes"], ["DN.01", "DN.13"])
        self.assertEqual(prov["unread_change_records"], [])

    def test_list_item_add_of_a_value_that_is_there_and_retire_of_one_that_is_not_are_errors(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/nodes", "ids": "^NODE\\.", "mode": "list_item",
                               "strip_prefix": "NODE."}], nodes=["DN.01"])
        _, prov = self.merged("fmea", [{"id": "NODE.DN.01", "kind": "node", "body": {"x": 1}},
                                       {"id": "NODE.DN.09", "action": "retire", "kind": "node"},
                                       {"id": "NODE.DN.02", "action": "revise", "kind": "node", "body": {"x": 1}}])
        self.assertEqual(len(prov["errors"]), 3)

    def test_set_field_on_a_missing_element_is_an_error(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/allocations", "ids": "^fmea-n\\d+$",
                               "mode": "set_field", "map": "functions", "field": "functions"}], allocations=[])
        _, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"functions": {"NFR-1": ["F.1"]}}}])
        self.assertIn("NFR-1", prov["errors"][0])


    def test_rejected_duplicate_leaves_the_side_map_unchanged(self):
        self.targets("fmea", [{"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$",
                               "split": {"note": "/notes"}}],
                     items=[{"id": "fmea-1"}, {"id": "fmea-n1"}], notes={})
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"note": "second"}}])
        self.assertEqual(len(prov["errors"]), 1)
        self.assertEqual(docs["fmea.json"]["notes"], {})

    def test_record_rejected_by_its_second_target_is_not_kept_by_the_first(self):
        self.targets("fmea", [
            {"artifact": "fmea.json", "pointer": "/items", "ids": "^fmea-n\\d+$", "and_next": True},
            {"artifact": "fmea.json", "pointer": "/others", "ids": "^fmea-n\\d+$"}],
            items=[{"id": "fmea-1"}], others=[{"id": "fmea-n1"}])
        docs, prov = self.merged("fmea", [{"id": "fmea-n1", "body": {"x": 1}}])
        self.assertEqual(len(prov["errors"]), 1)
        self.assertEqual(docs["fmea.json"]["items"], [{"id": "fmea-1"}])
        self.assertEqual([a for a in prov["applied"] if a["id"] == "fmea-n1"], [])

    def test_existing_delta_with_an_unknown_action_is_an_error_and_applies_nothing(self):
        import glob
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
        self.assertIn(("house-of-quality", "ai-architecture"), [(l["from"], l["to"]) for l in new["links"]])


class NewBuiltStageTests(NewStageTests):
    """The new stage has a script, and the project has no file of it yet."""
    built = ("fmea", "ffbd", "architecture-handoff")
    NEW = "ai-architecture"
    test_change_can_add_records_to_the_new_stage_and_fold = None  # the not-built case of the parent class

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
        """A full change. At the new stage: an effect record, or the first file of the stage with data records."""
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

    def test_change_that_states_only_an_effect_at_the_new_stage_folds(self):
        self.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"][self.NEW], {"count": 1, "check_id": "no-file", "not_run": 0})
        self.assertNotIn(self.NEW, new.get("stage_reports", {}))

    def test_stage_that_reads_the_new_stage_is_checked_without_a_copy_of_it(self):
        self.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertRegex(new["stage_failures"]["architecture-handoff"]["check_id"], "^[0-9a-f]{64}$")

    def test_first_file_of_the_new_stage_folds_and_its_stage_failures_are_stored(self):
        self.change(first_file={"items": [{"id": f"{self.NEW}-n1"}], "stage_bad": 3},
                    records=[{"id": f"{self.NEW}-n2", "body": {"x": 1}}])
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"][self.NEW]["count"], 3)
        self.assertRegex(new["stage_failures"][self.NEW]["check_id"], "^[0-9a-f]{64}$")

    def test_first_file_with_a_bad_record_refuses_the_fold(self):
        self.change(first_file={"items": []}, records=[{"id": f"{self.NEW}-n2", "body": {"bad": True}}])
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G2"])

    def test_data_record_with_no_file_to_land_in_refuses_the_fold(self):
        self.change()
        _, _, edges = L.load_stages(self.f.stages)
        up = [f"{u}-cr" for u, b in edges if b == self.NEW]
        self.f.write_delta(self.NEW, [{"id": f"{self.NEW}-cr", "action": "add", "up": up, "kind": "stage_effect"},
                                      {"id": f"{self.NEW}-n1", "action": "add", "up": up, "body": {"x": 1}}],
                           stages_path=self.f.stages)
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertIn(self.NEW, issues[0][1])


class LiveNewStageTests(unittest.TestCase):
    """A manifest written before a built stage was added. The gate runs the real check of that stage on an empty copy."""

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
        """The gate adds --upstream per edge and one flag per declared input. A flag a script does not take is exit 2, G1."""
        import subprocess
        sdoc, _, edges = L.load_stages()
        for s in sdoc["stages"]:
            if s["id"] not in self.NEW:
                continue
            cmd = [sys.executable, os.path.join(L.PRD_ROOT, s["script"]), "check", "--copy", "/no/such/copy", "--report", "/no/r.json"]
            for u in [a for a, b in edges if b == s["id"]]:
                cmd += ["--upstream", f"{u}=/no/such/copy"]
            for name in s["inputs"]:
                cmd += [f"--{name}", "/no/such/file"]
            with self.subTest(stage=s["id"]):
                r = subprocess.run(cmd, capture_output=True, text=True)
                self.assertNotIn("unrecognized arguments", r.stderr)
                self.assertIn("copy /no/such/copy does not exist", r.stderr)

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

    def test_old_bad_row_and_a_clean_new_row_fold(self):
        self.f.edit_baseline("fmea", items=[{"id": "fmea-1", "bad": True}])
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"x": 1}}]})
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 1)

    def test_one_existing_stage_failure_and_no_new_one_folds(self):
        self.f.edit_baseline("fmea", stage_bad=1)
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 1)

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
        check_id = SC.sha256_bytes(os.path.join(self.f.prd, "skills/fmea/scripts/stage.py"))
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
        first, issues = f.fold(stage_inputs={"n2": {"need": need}})
        self.assertEqual(issues, [])

    def test_fix_that_lets_a_blocked_rule_run_folds_though_the_count_rises(self):
        self.f.edit_baseline("fmea", items=[{"id": "fmea-1"}, {"id": "fmea-n9", "blocks": True}], deep_bad=4)
        self.f.change({"fmea": [{"id": "fmea-n9", "action": "retire"}]})
        new, issues = self.f.fold()
        self.assertEqual(issues, [], "the change removes the block, so four old failures become visible")
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 4)
        self.assertEqual(new["stage_failures"]["fmea"]["not_run"], 0)

    def test_blocked_rule_is_counted_and_stored(self):
        self.f.edit_baseline("fmea", blocked=True)
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 1)
        self.assertEqual(new["stage_failures"]["fmea"]["not_run"], 1)

    def test_change_that_blocks_a_rule_and_breaks_another_is_refused(self):
        self.f.change({"fmea": [{"id": "fmea-n1", "body": {"blocks": True, "heavy": True}}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G3"])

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
        for l in self.f.manifest["links"]:
            if l["from"] == "fmea":
                l["pin"] = [{"path": a["path"], "sha256": a["sha256"]} for a in st["artifacts"]]
        dump(self.f.manifest_path, self.f.manifest)

    def test_merge_error_in_folded_history_is_a_counted_stage_failure(self):
        from merge import merge
        self.bad_history()
        self.f.change()
        _, prov = merge(self.f.manifest, "fmea", self.f.cr, stages_path=self.f.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual(len(prov["folded_errors"]), 1)
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 1)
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
        """No check can read a record that matches no merge target, so the gate cannot pass it."""
        self.f.change({"fmea": [{"id": "ODD-1", "kind": "new_kind", "body": {"x": 1}}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G5"])
        self.assertIn("fmea ODD-1", issues[0][1])
        self.assertIn("stage_effect", issues[0][1])

    def test_unmerged_record_of_a_folded_change_does_not_refuse(self):
        delta = os.path.join(self.tmp, "change-delta-fmea-CR-0-20261113T000000Z.json")
        dump(delta, {"_schema": L.DELTA_SCHEMA, "cr": "CR-0", "stage": "fmea", "upstream": [],
                     "records": [{"id": "ODD-0", "action": "add", "up": ["CR-0"], "body": {}}]})
        st = self.f.manifest["stages"][ORDER.index("fmea")]
        st["artifacts"].append({"path": delta, "sha256": L.sha256_file(delta), "kind": "delta", "cr": "CR-0"})
        for l in self.f.manifest["links"]:
            if l["from"] == "fmea":
                l["pin"] = [{"path": a["path"], "sha256": a["sha256"]} for a in st["artifacts"]]
        dump(self.f.manifest_path, self.f.manifest)
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])

    def test_unmerged_record_in_a_stage_that_is_not_built_does_not_refuse(self):
        self.f.change({"n2": [{"id": "ODD-2", "kind": "new_kind", "body": {}}]})
        new, issues = self.f.fold()
        self.assertEqual(issues, [])

    def test_effect_record_and_the_trace_record_of_a_stage_do_not_refuse(self):
        self.f.change({"fmea": [{"id": "EFF.fmea.CR-1", "kind": "stage_effect", "body": {"note": "none"}}]})
        self.assertEqual(self.f.fold()[1], [])

    def test_trace_failure_still_refuses_before_any_stage_check_runs(self):
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertIn("P3", [c for c, _ in issues])
        self.assertFalse([c for c, _ in issues if c.startswith("G")])

    def test_check_gets_every_upstream_copy(self):
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        report = load(new["closed_changes"][-1]["stage_reports"]["fmea"]["path"])
        self.assertEqual({r["rule_id"]: r["status"] for r in report["rules"]}["X.UP"], "pass")

    def test_reports_are_written_listed_and_pinned(self):
        self.f.change()
        new, _ = self.f.fold()
        reports = new["closed_changes"][-1]["stage_reports"]
        self.assertEqual(set(reports), {"fmea", "ffbd"})
        for sid, r in reports.items():
            self.assertTrue(os.path.basename(r["path"]).startswith(f"stage-report-{sid}-{CR_ID}-"))
            self.assertEqual(L.sha256_file(r["path"]), r["sha256"])
            self.assertIn(r["path"], [p["path"] for p in new["pinned_files"]])

    def test_project_input_reaches_the_check_and_is_carried_forward(self):
        self.f2 = GateFixture(tempfile.mkdtemp(), built=("n2",))
        self.addCleanup(shutil.rmtree, self.f2.root)
        self.f2.change()
        need = os.path.join(self.f2.root, "n2-spec.json")
        new, issues = self.f2.fold(stage_inputs={"n2": {"need": need}})
        self.assertEqual([c for c, _ in issues], ["G1"])
        dump(need, {})
        new, issues = self.f2.fold(stage_inputs={"n2": {"need": need}})
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_inputs"], {"n2": {"need": need}})

    def test_unknown_project_input_is_refused(self):
        self.f.change()
        with self.assertRaises(SystemExit):
            self.f.fold(stage_inputs={"fmea": {"nope": "x"}})


class DrawingTests(Base):
    drawing = ("ffbd",)

    def draw(self, cr=True, stamp="20261115T000000Z"):
        import subprocess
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
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 1)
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
        new, issues = self.f.fold()
        self.assertEqual(issues, [])

    def test_edited_drawing_no_longer_counts(self):
        self.f.change()
        out = self.draw()
        doc = load(out)
        doc["source_sha256"] = "f" * 64
        dump(out, doc)
        new, issues = self.f.fold()
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 1)


    def test_drawing_with_no_pages_does_not_count_though_its_source_hash_matches(self):
        self.f.change()
        out = self.draw()
        doc = load(out)
        del doc["pages"]
        dump(out, doc)
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 1)
        self.assertNotIn("ffbd", new.get("drawings", {}))

    def test_drawing_with_an_empty_page_list_does_not_count_though_its_source_hash_matches(self):
        self.f.change()
        out = self.draw()
        doc = load(out)
        doc["pages"] = []
        dump(out, doc)
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 1)
        self.assertNotIn("ffbd", new.get("drawings", {}))


class SeedTests(Base):
    def test_seed_writes_a_count_for_every_stage_without_a_change(self):
        from seed import seed
        self.f.edit_baseline("fmea", stage_bad=3)
        new = seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)
        self.assertEqual(set(new["stage_failures"]), set(ORDER))
        self.assertEqual(new["stage_failures"]["fmea"]["count"], 3)
        self.assertEqual(new["stage_failures"]["ffbd"]["count"], 0)
        self.assertEqual(new["stage_failures"]["n2"], {"count": 1, "check_id": "not-built", "not_run": 0})
        self.assertEqual(new["seeded_from"]["sha256"], L.sha256_file(self.f.manifest_path))
        self.assertEqual(set(new["stage_reports"]), {"fmea", "ffbd"})

    def test_seeded_manifest_passes_the_baseline_check(self):
        from seed import seed
        from check import check
        new = seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)
        self.assertEqual(check(new, stages_path=self.f.stages)[0], [])

    def test_seed_refuses_when_a_check_reports_bad_input(self):
        from seed import seed
        self.f.edit_baseline("ffbd", crash=True)
        with self.assertRaises(SystemExit):
            seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)


class RegeneratedTests(Base):
    """A change may replace a whole stage file with delta.py --regenerated. The copy, the check and the drawing must read it."""

    def regenerate(self, sid, doc, absorbs=False, records=None):
        from delta import parse_regenerated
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

    def test_regenerated_file_with_a_new_stage_failure_refuses_the_fold(self):
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}], "stage_bad": 2})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["G3"])
        self.assertIn("fmea stage failures rose from 0 to 2", issues[0][1])

    def test_regenerated_file_with_a_bad_element_refuses_the_fold(self):
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-7", "bad": True}]})
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues][0][:1], "G")
        self.assertIn("fmea", issues[0][1])

    def test_clean_regenerated_file_folds_and_the_next_copy_reads_it(self):
        from merge import write_copy
        path = self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-2"}]})
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        folder = write_copy(new, "fmea", None, os.path.join(self.tmp, "after"), stages_path=self.f.stages)
        self.assertEqual([e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]], ["fmea-1", "fmea-2"])
        self.assertIn(path, [a["path"] for a in new["stages"][ORDER.index("fmea")]["artifacts"]])

    def test_record_of_the_same_delta_applies_on_top_of_the_regenerated_file(self):
        from merge import write_copy
        recs = [self.f.chain_record("fmea"), {"id": "fmea-n3", "action": "add", "up": [f"{u}-cr" for u, b in EDGES if b == "fmea"],
                                             "body": {"x": 1}}]
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-2"}]}, records=recs)
        folder = write_copy(self.f.manifest, "fmea", self.f.cr, os.path.join(self.tmp, "c"), stages_path=self.f.stages)
        self.assertEqual([e["id"] for e in load(os.path.join(folder, "fmea.json"))["items"]], ["fmea-1", "fmea-2", "fmea-n3"])
        self.assertIn("fmea-n3", SC.change_records(folder))

    def test_absorbing_regenerated_file_of_the_open_change_skips_its_own_records(self):
        from merge import merge
        recs = [self.f.chain_record("fmea"), {"id": "fmea-n3", "action": "add", "up": [f"{u}-cr" for u, b in EDGES if b == "fmea"],
                                             "body": {"x": 1}}]
        self.regenerate("fmea", {"items": [{"id": "fmea-1"}, {"id": "fmea-n3", "x": 1}]}, absorbs=True, records=recs)
        docs, prov = merge(self.f.manifest, "fmea", self.f.cr, stages_path=self.f.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual([e["id"] for e in docs["fmea.json"]["items"]], ["fmea-1", "fmea-n3"])
        self.assertIn("fmea-n3", prov["change_records"])

    def test_drawing_is_matched_against_the_regenerated_data(self):
        f = GateFixture(tempfile.mkdtemp(), built=("ffbd",), drawing=("ffbd",))
        self.addCleanup(shutil.rmtree, f.root)
        self.f = f
        self.tmp = f.root
        import subprocess
        from merge import write_copy
        old_copy = write_copy(f.manifest, "ffbd", None, os.path.join(f.root, "c0"), stages_path=f.stages)
        old = os.path.join(f.root, "ffbd-20261114T000000Z.openflow.json")
        subprocess.run([sys.executable, os.path.join(f.prd, "skills/ffbd/scripts/stage.py"), "draw", "--copy", old_copy,
                        "--out", old], check=True, capture_output=True)
        f.manifest["drawings"] = {"ffbd": {"path": old, "sha256": L.sha256_file(old), "source_sha256": SC.drawing_source(old)}}
        self.regenerate("ffbd", {"items": [{"id": "ffbd-1"}, {"id": "ffbd-2"}]})
        new, issues = f.fold()
        self.assertEqual([c for c, _ in issues], ["G4"])


class StaleBaseTests(Base):
    """Two folds from one base would fork the manifest chain. A fold from any manifest but the newest is refused."""

    def other(self, stamp, project="fix", schema=L.MANIFEST_SCHEMA, folder=None, produced_at=None):
        path = os.path.join(folder or self.tmp, f"change-links-{project}-{stamp}.json")
        dump(path, {**self.f.manifest, "_schema": schema, "project": project, "produced_at": produced_at or stamp})
        return path

    def test_fold_from_the_newest_manifest_folds(self):
        self.other("20261113T000000Z")
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])

    def test_newer_manifest_of_the_project_refuses_the_fold(self):
        newer = self.other("20261114T000001Z")
        self.f.change()
        new, issues = self.f.fold()
        self.assertIsNone(new)
        self.assertEqual([c for c, _ in issues], ["C2"])
        self.assertIn(os.path.basename(newer), issues[0][1])
        self.assertIn("change-links-fix-20261114T000000Z.json", issues[0][1])

    def test_stale_base_is_refused_before_any_stage_check_runs(self):
        self.other("20261114T000001Z")
        self.f.edit_baseline("ffbd", crash=True)
        self.f.change()
        _, issues = self.f.fold()
        self.assertEqual([c for c, _ in issues], ["C2"])

    def test_newer_manifest_in_the_out_dir_counts_too(self):
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        self.other("20261115T000000Z", folder=out)
        self.f.change()
        from fold import fold
        _, issues = fold(self.f.manifest, self.f.manifest_path, self.f.cr, self.f.cr_path, [],
                         stages_path=self.f.stages, prd_root=self.f.prd, out_dir=out)
        self.assertEqual([c for c, _ in issues], ["C2"])

    def test_newer_manifest_of_another_project_does_not_count(self):
        self.other("20261115T000000Z", project="other")
        self.f.change()
        self.assertEqual(self.f.fold()[1], [])

    def test_newer_file_that_is_not_a_manifest_does_not_count(self):
        self.other("20261115T000000Z", schema="something.else.v1")
        with open(os.path.join(self.tmp, "change-links-fix-20261116T000000Z.json"), "w") as f:
            f.write("not json")
        self.f.change()
        self.assertEqual(self.f.fold()[1], [])

    def test_the_stamp_inside_the_file_decides_not_the_file_name(self):
        self.other("20261199T999999Z", produced_at="20261113T000000Z")
        self.f.change()
        self.assertEqual(self.f.fold()[1], [])

    def test_project_name_with_a_dash_is_not_mixed_up_with_a_longer_name(self):
        self.other("20261115T000000Z", project="fix-two")
        self.f.change()
        self.assertEqual(self.f.fold()[1], [])

    def test_trace_check_names_the_stale_base_when_it_knows_the_manifest_path(self):
        from check import check
        self.other("20261114T000001Z")
        self.f.change()
        codes = [c for c, _ in check(self.f.manifest, self.f.cr, stages_path=self.f.stages,
                                     manifest_path=self.f.manifest_path)[0]]
        self.assertEqual(codes, ["C2"])
        self.assertEqual(check(self.f.manifest, self.f.cr, stages_path=self.f.stages)[0], [])

    def test_baseline_check_of_an_older_manifest_is_not_refused(self):
        from check import check
        self.other("20261114T000001Z")
        self.assertEqual(check(self.f.manifest, stages_path=self.f.stages, manifest_path=self.f.manifest_path)[0], [])

    def test_seed_from_a_stale_base_is_refused(self):
        from seed import seed
        self.other("20261114T000001Z")
        with self.assertRaises(SystemExit):
            seed(self.f.manifest, self.f.manifest_path, stages_path=self.f.stages, prd_root=self.f.prd, out_dir=self.tmp)

    def test_folded_manifest_becomes_the_only_base_that_folds(self):
        self.f.change()
        new, issues = self.f.fold()
        self.assertEqual(issues, [])
        dump(os.path.join(self.tmp, f"change-links-fix-{new['produced_at']}.json"), new)
        again, issues = self.f.fold()
        self.assertIsNone(again)
        self.assertEqual([c for c, _ in issues], ["C2"])


    def test_a_manifest_named_older_but_produced_later_still_refuses_the_fold(self):
        self.other("20261113T000000Z", produced_at="20261115T000000Z")
        self.f.change()
        _, issues = self.f.fold()
        self.assertEqual([c for c, _ in issues], ["C2"])

    def test_fold_publishes_nothing_when_another_fold_published_after_its_check(self):
        import contextlib
        import glob
        import io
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
        self.assertEqual(doc["logic_gates"][0]["id"], "OR.20")
        self.assertEqual(doc["cross_cutting_pervasive"][0]["id"], "CC.6")
        self.assertEqual(doc["data_blocks"], [{"name": "Orders", "feeds": ["F.1"], "source_actor": "Owner"}])
        self.assertEqual(doc["arrows"], [{"from": "F.2", "to": "OR.20", "kind": "precedes"}])

    def test_no_record_id_pattern_of_one_stage_matches_another_stage(self):
        """A record ID has one home stage in a change, check.py T6. Two stages that both claim a shape would clash."""
        samples = ["F.1.9", "INV.F.1.9", "FR.06", "FR-0562", "NFR-001", "PAR-01", "BUD-01", "DEC-100", "TRI.DEC-100", "DN.19",
                   "EDGE-044", "C11", "C1.9", "C1", "CC.6", "OR.20", "AND.1", "IT.4", "DB.orders", "ARW.F.1.F.2", "IF-01", "EXT-05",
                   "EXT.21", "DE.158", "FM.230", "MAP.F.1.9.FR.06", "SCORE.F.1.9.FR.06", "OP.F.1.9.Order.take", "ALT.F.1.9",
                   "M5-D05", "ALC.FR-0562", "REL.PC.18.EC.29", "TGT.DN.19.EC.28", "PC.18", "EC.29", "29", "INT-01", "S1",
                   "p3-uc12", "cr12-uc97", "CR1-plane-measures", "DNRA.CR-3",
                   "CL.4", "AS.2", "EN.order_state", "VO.3", "WD.5", "NR.2", "IM.IF-01", "IM.EXT-05", "IM.SF-1", "IM.CL-3",
                   "SF-1", "CL-3", "BA.2", "DS.DB.main", "DB.main", "SR.A1", "KA.3", "EV.state", "TB.12", "XL.1", "DL.1",
                   "NS.1", "API.7", "SC.2", "ERR.4", "AUTH.1", "AC.1", "EX.1", "NA.1", "RN.CL.4", "CG-1", "CGD-1",
                   "TOOL.linter", "TG-1", "TL-1", "TF-1", "TD-1", "ACC.TD-1", "TR-1", "EFF.api-design.x"]
        import re
        targets = load(L.STAGES_PATH)["merge_targets"]
        # Known and kept. The handoff and the triage hold rows about IDs of other stages, under the same ID.
        # C<n> is a decomposition cluster and a decision-network constraint in a real design. The cluster IDs
        # are C1 to C8 and the constraint IDs C01 to C11, so no real pair is equal, but a ninth cluster would be.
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
            self.assertEqual(gate.interpreter({"interpreter": here}), here)  # a path that exists is kept
            os.environ["PRD_PYTHON"] = "/nonexistent/bin/python3"  # an explicit override that is wrong still stops the run
            with self.assertRaises(SystemExit):
                gate.interpreter({"interpreter": here})


REAL_MANIFEST = os.environ.get("PRD_REAL_MANIFEST")
C1V_ROOT = os.environ.get("PRD_C1V_ROOT")  # the c1v app folder. Unset, the tests that need it skip.


@unittest.skipUnless(REAL_MANIFEST and os.path.exists(REAL_MANIFEST), "set PRD_REAL_MANIFEST to a real change-links manifest")
class RealDesignTests(unittest.TestCase):
    """Reads a real design and writes only to a temp folder. Written against a real manifest at CR-50."""

    @classmethod
    def setUpClass(cls):
        from merge import merge
        cls.manifest = L.load_manifest(REAL_MANIFEST)
        _, cls.order, _ = L.load_stages()
        cls.merged = {sid: merge(cls.manifest, sid) for sid in cls.order}

    def test_every_built_stage_merges_with_no_record_skipped(self):
        """A stage with no script has no check, so nothing reads its records yet. Plan 3 builds the handoff and the slice plans."""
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
        import subprocess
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
