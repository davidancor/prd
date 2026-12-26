"""Merge, CLI input, real-manifest, and scope/drawing fitness tests for prd:change."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import links as L  # noqa: E402
from change_fixtures import (  # noqa: E402
    CR_ID,
    EDGES,
    Fixture,
    ORDER,
    REAL_ROOT,
    append_text,
    read_json,
    ups,
    write_json,
    write_text,
)
from check import check  # noqa: E402
from impact import compute_state  # noqa: E402


def setUpModule():
    L.PRD_ROOT = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(L.PRD_ROOT)
    L.PRD_ROOT = REAL_ROOT


class MergeRegenerateTests(unittest.TestCase):
    """Change 4: merge a stage, rerun a generator on the merged copy, register its output."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        doc = read_json(L.STAGES_PATH)
        doc["merge_targets"] = {"requirements": [{"artifact": "requirements.json", "pointer": "/items", "ids": "^FR-\\d+$"}]}
        self.stages = os.path.join(self.tmp, "stages.json")
        write_json(self.stages, doc)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def generate_handoff(self, merged_requirements):
        out = os.path.join(self.tmp, "architecture-handoff-20261114T999999Z.json")
        reqs = [e for e in merged_requirements["items"] if e["id"].startswith("FR-")]
        write_json(
            out,
            {"slices": [{"id": "S1"}, {"id": "S2"}],
             "requirements": [{"id": e["id"], "slice": "S1", "statement": e.get("statement")} for e in reqs]},
        )
        return out

    def _run_to_handoff(self):
        new_fr = {
            "id": "FR-0001", "action": "add", "up": ["use-case-behavior-cr"],
            "body": {"statement": "The system shall show parcels held for pickup."},
        }
        over = {
            "requirements": [self.f.chain_record("requirements"), new_fr],
            "form-function": [self.f.chain_record("form-function", extra_up=["FR-0001"])],
        }
        for sid in ORDER[:ORDER.index("architecture-handoff")]:
            self.f.write_delta(sid, over.get(sid, [self.f.chain_record(sid)]), stages_path=self.stages)

    def test_generator_rerun_on_merged_requirements(self):
        from fold import fold
        from merge import merge
        self._run_to_handoff()
        docs, prov = merge(self.f.manifest, "requirements", self.f.cr, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual([a["id"] for a in prov["applied"]], ["FR-0001"])
        self.assertEqual([n["id"] for n in prov["not_merged"]], ["requirements-cr"])
        merged = docs["requirements.json"]
        self.assertIn("FR-0001", [e["id"] for e in merged["items"]])
        base = read_json(self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]["path"])
        self.assertNotIn("FR-0001", [e["id"] for e in base["items"]], "merge never edits the baseline")

        out = self.generate_handoff(merged)
        old = self.f.manifest["stages"][ORDER.index("architecture-handoff")]["artifacts"][0]["path"]
        regen = [{"path": out, "sha256": L.sha256_file(out), "kind": "regenerated", "replaces": [old]}]
        self.f.write_delta("architecture-handoff", [self.f.chain_record("architecture-handoff", extra_up=["FR-0001"])],
                           regenerated=regen, stages_path=self.stages)
        self.f.write_delta(L.SLICE_STAGE, [self.f.chain_record(L.SLICE_STAGE)], stages_path=self.stages)

        self.assertIn("FR-0001", [r["id"] for r in read_json(out)["requirements"]])
        self.assertEqual(check(self.f.manifest, self.f.cr, stages_path=self.stages)[0], [])
        st = compute_state(self.f.manifest, self.f.cr, stages_path=self.stages)
        self.assertNotIn(old, [a["path"] for a in st["current"]("architecture-handoff")])

        mpath, crp = os.path.join(self.tmp, "m0.json"), os.path.join(self.tmp, "cr.json")
        write_json(mpath, self.f.manifest)
        write_json(crp, self.f.cr)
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
        append_text(out, " ")
        self.assertIn(("P2", f"regenerated {os.path.basename(out)} changed after its delta"), check(self.f.manifest, self.f.cr)[0])

    def test_merge_add_of_existing_id_is_an_error(self):
        from merge import merge
        dup = {"id": "FR-0001", "action": "add", "up": ["use-case-behavior-cr"]}
        path = self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]["path"]
        write_json(path, {"items": [{"id": "FR-0001"}]})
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
        doc = read_json(L.STAGES_PATH)
        doc["merge_targets"] = {"data-flows": [dict(t, artifact="data-flows.json") for t in doc["merge_targets"]["data-flows"]]}
        self.stages = os.path.join(self.tmp, "stages.json")
        write_json(self.stages, doc)
        art = self.f.manifest["stages"][ORDER.index("data-flows")]["artifacts"][0]
        write_json(art["path"], {
            "entries": [{"id": "DE.01", "notes": '{"flow_class": "batch"}'}],
            "flow_classifications": {"DE.01": "batch"},
            "data_element_assignments": {"DE.01": {"store": "Postgres", "writer": "P.1", "reader": "P.2"}},
            "processes": {"P.1": "tenant-api"}, "externals": {"EXT.01": "Business Owner"},
        })
        art["sha256"] = L.sha256_file(art["path"])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def merged(self, records):
        from merge import merge
        for sid in ORDER[:ORDER.index("data-flows") + 1]:
            self.f.write_delta(sid, [self.f.chain_record(sid)] + (records if sid == "data-flows" else []), stages_path=self.stages)
        docs, prov = merge(self.f.manifest, "data-flows", self.f.cr, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        return docs["data-flows.json"]

    def test_new_flow_lands_in_entry_and_both_maps(self):
        da = {"store": "Postgres", "writer": "P.1", "reader": "EXT.21"}
        flow = {
            "id": "DE.02", "action": "add", "up": ["data-flows-cr"],
            "body": {"name": "n", "notes": {"flow_class": "user_facing_sync"},
                     "flow_classification": "user_facing_sync", "data_element_assignment": da},
        }
        ext = {"id": "EXT.21", "action": "add", "up": ["data-flows-cr"], "body": {"name": "Mautic", "context_node": "mautic"}}
        doc = self.merged([flow, ext])
        entry = next(e for e in doc["entries"] if e["id"] == "DE.02")
        self.assertEqual(entry, {"name": "n", "notes": '{"flow_class": "user_facing_sync"}', "id": "DE.02"})
        self.assertEqual(doc["flow_classifications"]["DE.02"], "user_facing_sync")
        self.assertEqual(doc["data_element_assignments"]["DE.02"], da)
        self.assertEqual(doc["externals"], {"EXT.01": "Business Owner", "EXT.21": "Mautic"})

    def test_revise_without_map_fields_keeps_maps_and_retire_clears_them(self):
        rev = {"id": "DE.01", "action": "revise", "up": ["data-flows-cr"], "body": {"notes": '{"flow_class": "batch"}'}}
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
        fx = Fixture(tmp)
        doc = read_json(L.STAGES_PATH)
        doc["merge_targets"] = {
            "use-case-behavior": [dict(t, artifact="use-case-behavior.json") for t in doc["merge_targets"]["use-case-behavior"]]
        }
        stages = os.path.join(tmp, "stages.json")
        write_json(stages, doc)
        art = fx.manifest["stages"][ORDER.index("use-case-behavior")]["artifacts"][0]
        write_json(art["path"], {"records": [{"id": "p02-uc46", "flow": "old"}]})
        art["sha256"] = L.sha256_file(art["path"])
        recs = [
            {"id": "cr15-uc64", "action": "add", "up": ["use-case-behavior-cr"], "body": {"flow": "a"}},
            {"id": "cr15-uc64", "action": "revise", "up": ["use-case-behavior-cr"], "body": {"flow": "b"}},
            {"id": "p02-uc46", "action": "revise", "up": ["use-case-behavior-cr"], "body": {"flow": "new"}},
        ]
        for sid in ORDER[:ORDER.index("use-case-behavior") + 1]:
            fx.write_delta(sid, [fx.chain_record(sid)] + (recs if sid == "use-case-behavior" else []), stages_path=stages)
        docs, prov = merge(fx.manifest, "use-case-behavior", fx.cr, stages_path=stages)
        self.assertEqual(prov["errors"], [])
        self.assertNotIn("cr15-uc64", [n["id"] for n in prov["not_merged"]])
        self.assertEqual(docs["use-case-behavior.json"]["records"], [{"flow": "new", "id": "p02-uc46"}, {"flow": "b", "id": "cr15-uc64"}])


class WholeRecordTests(unittest.TestCase):
    """Change 5: a revise holds the whole record, prefixed IDs land on their element, absorbed deltas skip."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fixture(self.tmp)
        doc = read_json(L.STAGES_PATH)
        doc["merge_targets"] = {
            "requirements": [
                {"artifact": "requirements.json", "pointer": "/items", "ids": "^FR-\\d+$"},
                {"artifact": "requirements.json", "pointer": "/items", "ids": "^ALC\\.FR-\\d+$", "strip_prefix": "ALC.", "mode": "upsert"},
            ]
        }
        self.stages = os.path.join(self.tmp, "stages.json")
        write_json(self.stages, doc)
        self.req = self.f.manifest["stages"][ORDER.index("requirements")]["artifacts"][0]
        write_json(self.req["path"], {"items": [{"id": "FR-0001", "statement": "old", "acceptance_check": "a", "source": "s"}]})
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
        doc = read_json(self.stages)
        doc["merge_targets"]["requirements"].append(
            {"artifact": "requirements.json", "pointer": "/items", "ids": "^SPEC\\.FR-\\d+$", "strip_prefix": "SPEC."}
        )
        write_json(self.stages, doc)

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
        self.assertEqual(
            self.t5({"id": "SPEC.FR-0009", "action": "revise", "body": {"statement": "x"}}),
            [("T5", "requirements SPEC.FR-0009 is revised but the stage has no such ID")],
        )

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
        doc = read_json(self.stages)
        doc["merge_targets"]["requirements"].append(
            {"artifact": "requirements.json", "pointer": "/groups", "ids": "^GROUP\\.FR-\\d+$", "strip_prefix": "GROUP."}
        )
        write_json(self.stages, doc)
        req_doc = read_json(self.req["path"])
        req_doc["groups"] = []
        write_json(self.req["path"], req_doc)
        self.req["sha256"] = L.sha256_file(self.req["path"])
        self.assertEqual(self.t5({"id": "GROUP.FR-0001", "action": "add", "body": {"name": "g"}}), [])
        self.assertEqual(
            self.t5({"id": "GROUP.FR-0001", "action": "retire"}),
            [("T5", "requirements GROUP.FR-0001 is retired but the stage has no such ID")],
        )

    def test_prefixed_record_of_a_map_target_keeps_the_record_id_rule(self):
        doc = read_json(self.stages)
        doc["merge_targets"]["requirements"].append(
            {"artifact": "requirements.json", "pointer": "/names", "ids": "^NAME\\.FR-\\d+$", "strip_prefix": "NAME.", "value_key": "word"}
        )
        write_json(self.stages, doc)
        req_doc = read_json(self.req["path"])
        req_doc["names"] = {"FR-0001": "old"}
        write_json(self.req["path"], req_doc)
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
        write_json(path, {"_schema": L.DELTA_SCHEMA, "cr": "CR-0", "stage": "requirements", "upstream": [], "records": [early]})
        regen = os.path.join(self.tmp, "requirements-regen.json")
        write_json(regen, {"items": [{"id": "FR-0001"}, {"id": "FR-0002", "statement": "folded"}]})
        arts = [
            {"path": path, "sha256": L.sha256_file(path), "kind": "delta", "cr": "CR-0"},
            {"path": regen, "sha256": L.sha256_file(regen), "kind": "regenerated", "cr": "CR-0", "absorbs_folded": True},
        ]
        stage = self.f.manifest["stages"][ORDER.index("requirements")]
        stage["artifacts"] = arts
        doc = read_json(self.stages)
        doc["merge_targets"]["requirements"][0]["artifact"] = "requirements*.json"
        write_json(self.stages, doc)
        _, prov = merge(self.f.manifest, "requirements", None, stages_path=self.stages)
        self.assertEqual((prov["errors"], prov["absorbed"], prov["applied"]), ([], [path], []))
        stage["artifacts"][1].pop("absorbs_folded")
        _, prov = merge(self.f.manifest, "requirements", None, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual(prov["folded_errors"], ["FR-0002 is added but requirements-regen.json/items already has it"])

    def test_own_delta_of_absorbing_regenerated_artifact_is_absorbed(self):
        from merge import merge
        regen = os.path.join(self.tmp, "requirements-regen.json")
        write_json(regen, {"items": [{"id": "FR-0001"}, {"id": "FR-0003"}]})
        own = os.path.join(self.tmp, "change-delta-requirements-CR-9-20261114T000002Z.json")
        write_json(own, {"_schema": L.DELTA_SCHEMA, "cr": "CR-9", "stage": "requirements", "upstream": [],
                         "records": [{"id": "FR-0003", "action": "add", "up": ["CR-9"], "body": {}}]})
        later = os.path.join(self.tmp, "change-delta-requirements-CR-10-20261114T000003Z.json")
        write_json(later, {"_schema": L.DELTA_SCHEMA, "cr": "CR-10", "stage": "requirements", "upstream": [],
                           "records": [{"id": "FR-0004", "action": "add", "up": ["CR-10"], "body": {}}]})
        stage = self.f.manifest["stages"][ORDER.index("requirements")]
        stage["artifacts"] = [
            {"path": regen, "sha256": L.sha256_file(regen), "kind": "regenerated", "cr": "CR-9", "absorbs_folded": True},
            {"path": own, "sha256": L.sha256_file(own), "kind": "delta", "cr": "CR-9"},
            {"path": later, "sha256": L.sha256_file(later), "kind": "delta", "cr": "CR-10"},
        ]
        doc = read_json(self.stages)
        doc["merge_targets"]["requirements"][0]["artifact"] = "requirements*.json"
        write_json(self.stages, doc)
        _, prov = merge(self.f.manifest, "requirements", None, stages_path=self.stages)
        self.assertEqual(prov["errors"], [])
        self.assertEqual(prov["absorbed"], [own])
        self.assertEqual([a["id"] for a in prov["applied"]], ["FR-0004"])


class StageFileFixture(unittest.TestCase):
    """One stage of the fixture project holds a data file under a chosen name and content, on the real stages.json."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.f = Fixture(self.tmp)

    def hold(self, stage, name, doc):
        art = self.f.manifest["stages"][ORDER.index(stage)]["artifacts"][0]
        art["path"] = os.path.join(self.tmp, name)
        write_json(art["path"], doc)
        art["sha256"] = L.sha256_file(art["path"])

    def write_deltas(self, stage, records):
        for sid in ORDER[:ORDER.index(stage) + 1]:
            extra = [{"up": [f"{u}-cr" for u in ups(sid)] or [CR_ID], **r} for r in records] if sid == stage else []
            self.f.write_delta(sid, [self.f.chain_record(sid)] + extra)

    def merged(self, stage, records):
        from merge import merge
        self.write_deltas(stage, records)
        return merge(self.f.manifest, stage, self.f.cr)

    def issues(self, stage, records, kinds):
        self.write_deltas(stage, records)
        return [i for i in check(self.f.manifest, self.f.cr)[0] if i[0] in kinds]


class BuilderNameMergeTests(StageFileFixture):
    """The builders write unstamped file names. The merge and the T8 check find them as they find stamped ones."""

    def test_merge_applies_a_record_to_each_file_name_a_builder_writes(self):
        cases = [
            ("data-flows", "data-flows-v1.json",
             {"entries": [], "externals": {}, "flow_classifications": {}, "data_element_assignments": {}},
             {"id": "DE.02", "action": "add", "body": {"name": "n"}}, "data-flows-v1.json", "entries"),
            ("decomposition", "decomposition-functions-v1.json", {"functions": [], "groups": [], "direct_flows": []},
             {"id": "C1.1", "action": "add", "body": {"name": "n"}}, "decomposition-functions-v1.json", "functions"),
            ("ffbd", "ffbd-v1.json", {"functions": [], "arrows": [], "logic_gates": []},
             {"id": "AND.1", "action": "add", "body": {"name": "n"}}, "ffbd-v1.json", "logic_gates"),
            ("fmea", "fmea-spec.json", {"rows": []},
             {"id": "FM.1", "action": "add", "body": {"name": "n"}}, "fmea-spec.json", "rows"),
        ]
        for stage, name, doc, record, want, key in cases:
            with self.subTest(stage=stage):
                self.setUp()
                self.hold(stage, name, doc)
                docs, prov = self.merged(stage, [{"up": ["x"], **record}])
                self.assertEqual(prov["errors"], [])
                self.assertEqual([a["id"] for a in prov["applied"]], [record["id"]])
                self.assertEqual([e.get("id") for e in docs[want][key]], [record["id"]])

    def test_t8_checks_a_revise_in_a_file_the_builder_named_without_a_stamp(self):
        self.hold("fmea", "fmea-spec.json", {"rows": [{"id": "FM.1", "mode": "m", "effect": "e"}]})
        part = {"id": "FM.1", "action": "revise", "body": {"mode": "m2"}}
        self.assertEqual(self.issues("fmea", [part], {"T8"}), [("T8", "fmea FM.1 body drops 1 keys of the element it replaces: effect")])

    def test_merge_refuses_two_candidate_files_for_one_artifact(self):
        self.hold("fmea", "fmea-spec.json", {"rows": []})
        extra = os.path.join(self.tmp, "fmea-spec-20261204T010203Z.json")
        write_json(extra, {"rows": []})
        stage = self.f.manifest["stages"][ORDER.index("fmea")]
        stage["artifacts"].append({"path": extra, "sha256": L.sha256_file(extra)})
        _, prov = self.merged("fmea", [{"id": "FM.1", "action": "add", "up": ["x"], "body": {"name": "n"}}])
        text = " ".join(prov["errors"])
        self.assertTrue("fmea-spec.json" in text and "fmea-spec-20261204T010203Z.json" in text, prov["errors"])


class RouteIdTests(StageFileFixture):
    """A built interface route is named by operation_id."""

    def setUp(self):
        super().setUp()
        self.hold("interface-contract", "interface-contract.json",
                  {"routes": [{"operation_id": "TKT.001", "method": "GET", "path": "/tickets"}]})
        self.revise = {"id": "IC.RT.TKT.001", "action": "revise",
                       "body": {"operation_id": "TKT.001", "method": "POST", "path": "/tickets"}}

    def test_merge_revises_the_route_that_holds_the_operation_id(self):
        docs, prov = self.merged("interface-contract", [self.revise])
        self.assertEqual(prov["errors"], [])
        self.assertEqual(docs["interface-contract.json"]["routes"], [{"operation_id": "TKT.001", "method": "POST", "path": "/tickets"}])

    def test_t5_finds_the_route_that_a_revise_names(self):
        self.assertEqual(self.issues("interface-contract", [self.revise], {"T5"}), [])

    def test_merge_retires_the_route_that_holds_the_operation_id(self):
        docs, prov = self.merged("interface-contract", [{"id": "IC.RT.TKT.001", "action": "retire"}])
        self.assertEqual((prov["errors"], docs["interface-contract.json"]["routes"]), ([], []))


class LegacyHouseOfQualityTests(StageFileFixture):
    """A House of Quality file of the older shape keeps its characteristics in a list, with no rows key."""

    def setUp(self):
        super().setUp()
        self.hold("house-of-quality", "house-of-quality-1.json",
                  {"engineering_characteristics": [{"ec_id": 3, "name": "latency", "unit": "ms"}]})

    def test_a_whole_revise_of_a_legacy_characteristic_raises_no_t5_or_t8_issue(self):
        whole = {"id": "EC.3", "action": "revise", "body": {"ec_id": 3, "name": "p95 latency", "unit": "ms"}}
        self.assertEqual(self.issues("house-of-quality", [whole], {"T5", "T8"}), [])

    def test_a_partial_revise_of_a_legacy_characteristic_fails_t8_on_the_list_it_lands_in(self):
        part = {"id": "EC.3", "action": "revise", "body": {"ec_id": 3, "name": "p95 latency"}}
        found = self.issues("house-of-quality", [part], {"T5", "T8"})
        self.assertEqual(found, [("T8", "house-of-quality EC.3 body drops 1 keys of the element it replaces: unit")])


class CheckCliInputTests(unittest.TestCase):
    """check.py reads a manifest and a change request from files. A bad file ends with a message."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.manifest = os.path.join(self.tmp, "change-links-p-20261204T000000Z.json")

    def run_check(self, *flags):
        return subprocess.run(
            [sys.executable, os.path.join(HERE, "check.py"), "--manifest", self.manifest, *flags],
            capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

    def test_a_manifest_that_is_not_an_object_ends_with_a_message_and_no_traceback(self):
        write_json(self.manifest, ["not", "a", "manifest"])
        done = self.run_check()
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("manifest", done.stderr)

    def test_a_manifest_that_is_not_json_ends_with_a_message_and_no_traceback(self):
        write_text(self.manifest, "{not json")
        done = self.run_check()
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn(os.path.basename(self.manifest), done.stderr)

    def test_a_change_request_that_is_not_an_object_ends_with_a_message_and_no_traceback(self):
        write_json(self.manifest, {"_schema": L.MANIFEST_SCHEMA, "stages": [], "links": []})
        cr = os.path.join(self.tmp, "change-request-CR-1-20261204T000000Z.json")
        write_json(cr, ["CR-1"])
        done = self.run_check("--cr", cr)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("change request", done.stderr)


class CliInputFileTests(unittest.TestCase):
    """Every script that reads a manifest or a change request ends a bad file with a message naming the file."""

    BAD_FILES = {"missing": None, "not JSON": "{not json", "not an object": "[1, 2]"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.good_manifest = os.path.join(self.tmp, "change-links-p-20261204T000000Z.json")
        write_json(self.good_manifest, {"_schema": L.MANIFEST_SCHEMA, "project": "p", "stages": [], "links": []})
        self.good_cr = os.path.join(self.tmp, "change-request-CR-1-20261204T000000Z.json")
        write_json(self.good_cr, {"_schema": L.CR_SCHEMA, "id": CR_ID})

    def run_script(self, script, *flags):
        return subprocess.run(
            [sys.executable, os.path.join(HERE, script), *flags],
            capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

    def bad_file(self, kind, text):
        path = os.path.join(self.tmp, f"bad-{kind.replace(' ', '-')}.json")
        if text is not None:
            write_text(path, text)
        return path

    def assert_ends_with_a_message_naming(self, done, path):
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn(os.path.basename(path), done.stderr)

    def test_impact_ends_a_bad_manifest_with_a_message_that_names_the_file(self):
        for kind, text in self.BAD_FILES.items():
            with self.subTest(kind=kind):
                path = self.bad_file(kind, text)
                self.assert_ends_with_a_message_naming(self.run_script("impact.py", "--manifest", path), path)

    def test_impact_ends_a_bad_change_request_with_a_message_that_names_the_file(self):
        for kind, text in self.BAD_FILES.items():
            with self.subTest(kind=kind):
                path = self.bad_file(kind, text)
                done = self.run_script("impact.py", "--manifest", self.good_manifest, "--cr", path)
                self.assert_ends_with_a_message_naming(done, path)

    def test_fold_ends_a_bad_manifest_with_a_message_that_names_the_file(self):
        for kind, text in self.BAD_FILES.items():
            with self.subTest(kind=kind):
                path = self.bad_file(kind, text)
                done = self.run_script("fold.py", "--manifest", path, "--cr", self.good_cr, "--out-dir", self.tmp)
                self.assert_ends_with_a_message_naming(done, path)

    def test_fold_ends_a_bad_change_request_with_a_message_that_names_the_file(self):
        for kind, text in self.BAD_FILES.items():
            with self.subTest(kind=kind):
                path = self.bad_file(kind, text)
                done = self.run_script("fold.py", "--manifest", self.good_manifest, "--cr", path, "--out-dir", self.tmp)
                self.assert_ends_with_a_message_naming(done, path)

    def test_check_ends_a_missing_manifest_with_a_message_that_names_the_file(self):
        path = self.bad_file("missing", None)
        self.assert_ends_with_a_message_naming(self.run_script("check.py", "--manifest", path), path)

    def test_check_ends_a_missing_change_request_with_a_message_that_names_the_file(self):
        path = self.bad_file("missing", None)
        done = self.run_script("check.py", "--manifest", self.good_manifest, "--cr", path)
        self.assert_ends_with_a_message_naming(done, path)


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
        for stage in cls.m["stages"]:
            for art in stage["artifacts"]:
                dst = L.rebased(art["path"], (cls.old, cls.new))
                if not os.path.exists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(art["path"], dst)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def state(self):
        return compute_state(self.m, rebase=(self.old, self.new))

    def copy_of(self, stage, i=0):
        art = next(s for s in self.m["stages"] if s["id"] == stage)["artifacts"][i]
        return L.rebased(art["path"], (self.old, self.new))

    def test_copies_are_clean(self):
        self.assertEqual(self.state()["stale"], [])

    def test_behavior_edit_on_real_graph(self):
        path = self.copy_of("use-case-behavior")
        with open(path, "rb") as fh:
            keep = fh.read()
        try:
            doc = json.loads(keep)
            doc["records"][0]["trigger"] += " Edited by test."
            write_json(path, doc)
            st = self.state()
            self.assertEqual(st["changed"], ["use-case-behavior"])
            self.assertEqual(st["stale"], [
                "requirements", "form-function", "decision-network", "decision-triage",
                "house-of-quality", "architecture-handoff", "slice-plans",
            ])
        finally:
            with open(path, "wb") as fh:
                fh.write(keep)

    def test_canvas_page_edits(self):
        path = self.copy_of("context-diagram")
        with open(path, "rb") as fh:
            keep = fh.read()
        try:
            doc = json.loads(keep)
            next(pg for pg in doc["pages"] if pg["id"] == "page-16")["name"] += " edited"
            write_json(path, doc)
            self.assertEqual(self.state()["stale"], [], "a page no stage reads must stale nothing")
            next(pg for pg in doc["pages"] if pg["id"] == "page-3")["name"] += " edited"
            write_json(path, doc)
            st = self.state()
            self.assertEqual(st["changed"], ["use-cases"])
            self.assertEqual(set(st["stale"]), L.downstream(EDGES, ["use-cases"]))
            self.assertNotIn("data-flows", st["stale"])
        finally:
            with open(path, "wb") as fh:
                fh.write(keep)


def _parcel_design_path(name):
    return os.path.join(REAL_ROOT, "skills", "change", "examples", "parcel", "design", name)


def _parcel_change_path(name):
    return os.path.join(REAL_ROOT, "skills", "change", "examples", "parcel", "change", name)


def _set_stage_artifact(fixture, sid, path):
    art = fixture.manifest["stages"][ORDER.index(sid)]["artifacts"][0]
    art["path"] = path
    art["sha256"] = L.sha256_file(path)


class ScopeIsolationAndDrawingFitnessTests(unittest.TestCase):
    """Behavioral fitness tests for split scope files and drawing source_sha256 enforcement."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.f = Fixture(self.tmp)
        self.f.manifest["project"] = "parcel-fit"
        self.ctx_path = os.path.join(self.tmp, "context-model.json")
        self.uc_path = os.path.join(self.tmp, "use-case-model.json")
        shutil.copy2(_parcel_design_path("context-model.json"), self.ctx_path)
        shutil.copy2(_parcel_design_path("use-case-model.json"), self.uc_path)
        _set_stage_artifact(self.f, "context-diagram", self.ctx_path)
        _set_stage_artifact(self.f, "use-cases", self.uc_path)

    def test_stage2_regeneration_leaves_stage1_context_model_sha256_unchanged(self):
        from merge import merge
        before_sha = L.sha256_file(self.ctx_path)
        ctx_recs = read_json(_parcel_change_path("records-context-diagram.json"))
        uc_recs = read_json(_parcel_change_path("records-use-cases.json"))
        cr = {"_schema": L.CR_SCHEMA, "id": CR_ID, "entry_stages": ["context-diagram", "use-cases"]}
        self.f.write_delta("context-diagram", ctx_recs, cr=cr)
        self.f.write_delta("use-cases", uc_recs, cr=cr)
        docs, prov = merge(self.f.manifest, "use-cases", cr)
        self.assertEqual(prov["errors"], [])
        self.assertIn("uc-04", [u["id"] for u in docs["use-case-model.json"]["use_cases"]])
        self.assertEqual(L.sha256_file(self.ctx_path), before_sha)
        uc_only = {"_schema": L.CR_SCHEMA, "id": "CR-2", "entry_stages": ["use-cases"]}
        st = compute_state(self.f.manifest, uc_only)
        self.assertNotIn("context-diagram", st["changed"])
        self.assertNotIn("context-diagram", st["stale"])
        self.assertEqual(L.sha256_file(self.ctx_path), before_sha)

    def _single_stage_stages_file(self, sid):
        sdoc = read_json(L.STAGES_PATH)
        for stage in sdoc["stages"]:
            if stage["id"] != sid:
                stage["script"] = ""
                stage["drawing"] = False
        stages_path = os.path.join(self.tmp, "stages.json")
        write_json(stages_path, sdoc)
        return stages_path

    def test_swapped_drawing_fails_fold_gate(self):
        import stage_contract as SC
        from fold import fold
        from merge import write_copy
        sid = "context-diagram"
        stages_path = self._single_stage_stages_file(sid)
        old_copy = write_copy(self.f.manifest, sid, None, os.path.join(self.tmp, "old-copy"), stages_path)
        old_sha = SC.copy_sha256(old_copy)
        old_draw = os.path.join(self.tmp, f"{sid}-20261226T000001Z.openflow.json")
        swapped_draw = os.path.join(self.tmp, f"{sid}-20261226T000002Z.openflow.json")
        scene = {"format": "openflowkit.scene", "source_sha256": old_sha, "pages": [{"id": "p1", "nodes": []}]}
        for draw_path in (old_draw, swapped_draw):
            write_json(draw_path, scene)
        self.f.manifest["drawings"] = {sid: {"path": old_draw, "sha256": L.sha256_file(old_draw), "source_sha256": old_sha}}
        ctx_recs = read_json(_parcel_change_path("records-context-diagram.json"))
        df_rec = self.f.chain_record("data-flows", extra_up=[r["id"] for r in ctx_recs])
        self.f.run_full_change(overrides={sid: ctx_recs + [self.f.chain_record(sid)], "data-flows": [df_rec]})
        mpath, crpath = os.path.join(self.tmp, "m0.json"), os.path.join(self.tmp, "cr1.json")
        write_json(mpath, self.f.manifest)
        write_json(crpath, self.f.cr)
        folded, issues = fold(self.f.manifest, mpath, self.f.cr, crpath, [], stages_path=stages_path, prd_root=REAL_ROOT)
        self.assertIsNone(folded)
        self.assertTrue(any(code == "G4" for code, _ in issues), issues)


if __name__ == "__main__":
    unittest.main(verbosity=2)
