"""Tests for skills/change/scripts/prd_scope_model.py."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import diagram_adapters as DA  # noqa: E402
import prd_scope_model as SM  # noqa: E402


def _canonical_context(count: int = 6) -> dict:
    kinds = SM.EXTERNAL_KINDS
    externals = [
        {"id": f"ext-{i}", "name": f"External {i}", "kind": kinds[i % len(kinds)], "source": "brief.md:1"}
        for i in range(count)
    ]
    interactions = [
        {"id": f"IFX.ext-{i}.1", "external_id": f"ext-{i}", "label": "sends request", "dir": "in"}
        for i in range(count)
    ] + [
        {"id": f"IFX.ext-{i}.2", "external_id": f"ext-{i}", "label": "receives response", "dir": "out"}
        for i in range(count)
    ]
    return {
        "_schema": SM.CONTEXT_SCHEMA,
        "system": {"name": "Parcel", "source": "brief.md:1"},
        "externals": externals,
        "interactions": interactions,
    }


def _canonical_use_cases() -> dict:
    return {
        "_schema": SM.USE_CASE_SCHEMA,
        "actors": [
            {"id": "sender", "name": "Business Sender", "kind": "human", "status": "built", "source": "brief.md:2"},
            {"id": "carrier", "name": "Carrier API", "kind": "external-system", "status": "built", "source": "brief.md:3"},
        ],
        "use_cases": [
            {
                "id": "uc-01",
                "actor": "sender",
                "goal": "creates a shipment",
                "pre": ["The address exists"],
                "post": ["A shipment is created"],
                "source": "brief.md:10",
                "status": "built",
                "function": "Shipping",
                "receivers": ["carrier"],
            },
            {
                "id": "uc-02",
                "actor": "carrier",
                "goal": "reports parcel scan",
                "pre": ["A shipment is created"],
                "post": ["Tracking is updated"],
                "source": "brief.md:12",
                "status": "proposed",
                "function": "Tracking",
                "pending_ruling": "R-04",
            },
        ],
        "external_facts": [{"id": "FACT.addr", "text": "The address exists"}],
        "includes": [
            {"id": "I1", "name": "Validate address", "included_by": ["1"], "source": "brief.md:15"},
            {"id": "I2", "name": "Log event", "included_by": ["*"], "scope": "all", "source": "brief.md:16"},
        ],
        "extends": [
            {"id": "E1", "condition": "Address is invalid", "extends": ["UC01"], "behavior": "Ask for fix", "kind": "operating", "source": "brief.md:18"},
        ],
    }


def _scene_from_frames(frames: list[list[str]], name: str = "Test") -> dict:
    pages = []
    for idx, frame in enumerate(frames, 1):
        graph = DA.parse_dsl("\n".join(frame) + "\n")
        pages.append((graph["title"] or f"Page {idx}", graph))
    return DA.scene_from_graphs(pages, name)


class TestUcRefAndParsing(unittest.TestCase):
    def test_uc_ref_formats(self) -> None:
        r1 = SM.UcRef("uc", 1)
        self.assertEqual(r1.canonical_id(), "uc-01")
        self.assertEqual(r1.short_uc_id(), "UC01")
        self.assertEqual(set(r1.cite_aliases()), {"uc-01", "UC01", "UC1", "UC-1", "uc01", "1", "01"})

        r100 = SM.UcRef("uc", 100)
        self.assertEqual(r100.canonical_id(), "uc-100")
        self.assertEqual(r100.short_uc_id(), "uc-100")

        self.assertEqual(SM.UcRef("inc", 3).canonical_id(), "I3")
        self.assertEqual(SM.UcRef("ext", 4).canonical_id(), "E4")
        self.assertEqual(SM.UcRef("cc", 0).canonical_id(), "CC")
        with self.assertRaises(ValueError):
            SM.UcRef("bad", 1).canonical_id()

    def test_parse_uc_ref_valid_tokens(self) -> None:
        cases = [
            (SM.UcRef("uc", 5), SM.UcRef("uc", 5)),
            (1, SM.UcRef("uc", 1)),
            (100, SM.UcRef("uc", 100)),
            ("1", SM.UcRef("uc", 1)),
            ("01", SM.UcRef("uc", 1)),
            ("uc-01", SM.UcRef("uc", 1)),
            ("uc01", SM.UcRef("uc", 1)),
            ("UC01", SM.UcRef("uc", 1)),
            ("UC1", SM.UcRef("uc", 1)),
            ("UC-1", SM.UcRef("uc", 1)),
            ("uc-100", SM.UcRef("uc", 100)),
            ("I1", SM.UcRef("inc", 1)),
            ("i1", SM.UcRef("inc", 1)),
            ("I01", SM.UcRef("inc", 1)),
            ("E1", SM.UcRef("ext", 1)),
            ("e1", SM.UcRef("ext", 1)),
            ("E01", SM.UcRef("ext", 1)),
            ("CC", SM.UcRef("cc", 0)),
            (" cc ", SM.UcRef("cc", 0)),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(SM.parse_uc_ref(raw), expected)

    def test_parse_uc_ref_strict_rejections(self) -> None:
        invalid = [
            True, False, 0, -1, 1.5, None, [], {},
            "", "   ", "0", "00", "uc-0", "I0", "E0",
            "actor1", "a-sender", "ACT.sender",
            "INC-1", "EXT-1", "DE.01", "FR-0001", "UC-1a",
        ]
        for raw in invalid:
            with self.subTest(raw=raw):
                self.assertIsNone(SM.parse_uc_ref(raw))


class TestContextModel(unittest.TestCase):
    def test_canonical_read_and_cites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / SM.CONTEXT_FILE).write_text(json.dumps(_canonical_context(6)), encoding="utf-8")
            ctx = SM.ContextModel.read(root)
            self.assertEqual(len(ctx.external_ids()), 6)
            self.assertEqual(len(ctx.interactions_for("ext-0")), 2)
            cites = ctx.stage_cite_ids()
            self.assertTrue({"SYS.name", "SYS.source", "CTX.ext-0", "ext-0", "IFX.ext-0.1"} <= cites)

    def test_legacy_directory_fallback_and_normalization(self) -> None:
        legacy = {
            "system": {"name": "LegacySys"},
            "externals": [
                {"name": "Buyer", "category": "actor", "interactions": [{"label": "buys", "direction": "inbound"}]},
                {"name": "Bank API", "category": "service", "interactions": [{"label": "syncs", "direction": "bidirectional"}]},
                {"name": "Cloud", "category": "infrastructure", "interactions": [{"label": "hosts", "direction": "outbound"}]},
                {"name": "Market", "category": "environment", "interactions": [{"label": "signals", "direction": "inbound"}]},
                {"name": "SEC", "category": "regulation", "interactions": [{"label": "audits", "direction": "outbound"}]},
                {"name": "Odd", "category": "bogus_cat", "interactions": [{"label": "pings", "direction": "sideways"}]},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / SM.USE_CASE_FILE).write_text(json.dumps(legacy), encoding="utf-8")
            ctx = SM.ContextModel.read(root)
            kinds = {e["id"]: e["kind"] for e in ctx.externals}
            self.assertEqual(kinds["buyer"], "person")
            self.assertEqual(kinds["bank-api"], "system")
            self.assertEqual(kinds["cloud"], "system")
            self.assertEqual(kinds["market"], "organization")
            self.assertEqual(kinds["sec"], "regulator")
            self.assertEqual(kinds["odd"], "bogus_cat")
            dirs = {it["external_id"]: it["dir"] for it in ctx.interactions}
            self.assertEqual(dirs["buyer"], "in")
            self.assertEqual(dirs["bank-api"], "inout")
            self.assertEqual(dirs["cloud"], "out")
            self.assertEqual(dirs["odd"], "sideways")
            self.assertIn("IFX.buyer.1", ctx.stage_cite_ids())

    def test_dedup_top_level_and_inline_interactions_and_inout_arrows(self) -> None:
        raw = {
            "system": {"name": "Dual"},
            "externals": [
                {
                    "id": "bank",
                    "name": "Bank",
                    "kind": "system",
                    "interactions": [
                        {"label": "transfers funds", "dir": "inout"},
                        {"label": "extra ping", "dir": "in"},
                    ],
                }
            ],
            "interactions": [{"id": "IFX.bank.1", "external_id": "bank", "label": "transfers funds", "dir": "inout"}],
        }
        ctx = SM.ContextModel.from_dict(raw)
        rows = ctx.interactions_for("bank")
        self.assertEqual(len(rows), 2)
        dsl = "\n".join(ctx.to_ofk_frames()[0])
        self.assertIn("x00 -> core : transfers funds, extra ping", dsl)
        self.assertIn("core -> x00 : transfers funds", dsl)
        diagrams = ctx.to_ofk_diagrams()
        self.assertEqual(len(diagrams), 1)
        self.assertEqual(diagrams[0][0], "Context diagram")

    def test_explicit_blank_or_non_string_external_id_is_preserved(self) -> None:
        raw = {
            "system": {"name": "Edge"},
            "externals": [
                {"id": " ", "name": "Business sender", "kind": "person", "interactions": [{"label": "pings", "dir": "in"}]},
                {"id": None, "name": "Null id ext", "kind": "system", "interactions": [{"label": "syncs", "dir": "out"}]},
                {"name": "Legacy omitted", "kind": "system", "interactions": [{"label": "reads", "dir": "in"}]},
            ],
        }
        ctx = SM.ContextModel.from_dict(raw)
        self.assertEqual(ctx.externals[0]["id"], " ")
        self.assertIsNone(ctx.externals[1]["id"])
        self.assertEqual(ctx.externals[2]["id"], "legacy-omitted")
        self.assertEqual(ctx.external_ids(), {"legacy-omitted"})
        self.assertIn("IFX.legacy-omitted.1", ctx.stage_cite_ids())

    def test_stamped_directory_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            older = _canonical_context(6)
            older["system"]["name"] = "Older"
            newer = _canonical_context(6)
            newer["system"]["name"] = "Newer"
            (root / "context-model-20260110.json").write_text(json.dumps(older), encoding="utf-8")
            (root / "context-model-20260120.json").write_text(json.dumps(newer), encoding="utf-8")
            self.assertEqual(SM.ContextModel.read(root).system["name"], "Newer")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "use-case-model-20260110.json").write_text(json.dumps(_canonical_context(6)), encoding="utf-8")
            self.assertEqual(len(SM.ContextModel.read(root).external_ids()), 6)

    def test_collision_free_ifx_synthesis_and_duplicate_id_tracking(self) -> None:
        doc = {
            "system": {"name": "S"},
            "externals": [{"id": "bank", "name": "Bank", "kind": "system"}],
            "interactions": [
                {"id": "IFX.bank.1", "external_id": "bank", "label": "pays", "dir": "out"},
                {"external_id": "bank", "label": "refunds", "dir": "in"},
            ],
        }
        ctx = SM.ContextModel.from_dict(doc)
        self.assertEqual([r["id"] for r in ctx.interactions], ["IFX.bank.1", "IFX.bank.2"])
        self.assertEqual(ctx.duplicate_interaction_ids, [])

        gap = copy.deepcopy(doc)
        gap["interactions"].insert(1, {"id": "IFX.bank.3", "external_id": "bank", "label": "settles", "dir": "in"})
        ctx_gap = SM.ContextModel.from_dict(gap)
        self.assertEqual([r["id"] for r in ctx_gap.interactions], ["IFX.bank.1", "IFX.bank.3", "IFX.bank.4"])
        self.assertEqual(ctx_gap.duplicate_interaction_ids, [])

        dup = copy.deepcopy(doc)
        dup["interactions"][1]["id"] = "IFX.bank.1"
        ctx_dup = SM.ContextModel.from_dict(dup)
        self.assertEqual(ctx_dup.duplicate_interaction_ids, ["IFX.bank.1"])


class TestUseCases(unittest.TestCase):
    def test_canonical_refs_and_cites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / SM.USE_CASE_FILE).write_text(json.dumps(_canonical_use_cases()), encoding="utf-8")
            uc = SM.UseCases.read(root)
            self.assertEqual(uc.base_refs(), {SM.UcRef("uc", 1), SM.UcRef("uc", 2)})
            self.assertEqual(
                uc.all_refs(),
                {SM.UcRef("uc", 1), SM.UcRef("uc", 2), SM.UcRef("inc", 1), SM.UcRef("inc", 2), SM.UcRef("ext", 1)},
            )
            self.assertTrue(uc.has_base_uc("1"))
            self.assertTrue(uc.has_base_uc("UC-02"))
            self.assertFalse(uc.has_base_uc("I1"))
            self.assertFalse(uc.has_base_uc("CC"))
            self.assertEqual(uc.unknown_base_refs(["1", "uc-02", "I1", "99"]), ["I1", "99"])
            self.assertEqual(uc.unknown_behavior_refs(["1", "I1", "E1", "CC", "99"], allow_cc=True), ["99"])
            self.assertEqual(uc.unknown_behavior_refs(["1", "I1", "E1", "CC"], allow_cc=False), ["CC"])
            cites = uc.stage_cite_ids()
            self.assertTrue({"ACT.sender", "sender", "uc-01", "UC01", "1", "I1", "E1", "FACT.addr"} <= cites)

    def test_legacy_normalization(self) -> None:
        raw = {
            "actors": [{"id": "u1", "label": "Shopper", "role": "person", "status": "validated", "source": "doc"}],
            "use_cases": [
                {
                    "id": "1",
                    "actor": "u1",
                    "name": "buys item",
                    "precondition": "Cart is ready",
                    "postconditions": ["Order is placed"],
                    "status": "draft",
                    "source": "doc",
                }
            ],
            "external_facts": ["Cart is ready"],
        }
        uc = SM.UseCases.from_dict(raw)
        self.assertEqual(uc.actors[0]["name"], "Shopper")
        self.assertEqual(uc.actors[0]["kind"], "human")
        self.assertEqual(uc.actors[0]["status"], "built")
        self.assertEqual(uc.use_cases[0]["goal"], "buys item")
        self.assertEqual(uc.use_cases[0]["pre"], ["Cart is ready"])
        self.assertEqual(uc.use_cases[0]["post"], ["Order is placed"])
        self.assertEqual(uc.use_cases[0]["status"], "proposed")
        self.assertEqual(uc.external_facts, [{"id": "", "text": "Cart is ready"}])
        self.assertEqual(SM.check_combined_model(raw), [])

    def test_explicit_non_list_pre_or_post_is_preserved(self) -> None:
        raw = {
            "actors": [{"id": "u1", "name": "Shopper", "kind": "human", "source": "doc"}],
            "use_cases": [
                {"id": "uc-01", "actor": "u1", "goal": "buys", "pre": "bad pre", "post": "not a list", "source": "doc"},
                {"id": "uc-02", "actor": "u1", "goal": "pays", "pre": None, "post": 42, "source": "doc"},
            ],
        }
        uc = SM.UseCases.from_dict(raw)
        self.assertEqual(uc.use_cases[0]["pre"], "bad pre")
        self.assertEqual(uc.use_cases[0]["post"], "not a list")
        self.assertIsNone(uc.use_cases[1]["pre"])
        self.assertEqual(uc.use_cases[1]["post"], 42)
        self.assertEqual(SM.check_combined_model(raw), [])

    def test_all_views_and_diagrams_render_cleanly(self) -> None:
        uc = SM.UseCases.from_dict(_canonical_use_cases())
        for view in ("actors", "include", "extend", "diagram", "functions"):
            frames = uc.to_ofk_frames(view, "Parcel")
            self.assertTrue(frames, f"view {view} returned no frames")
            scene = _scene_from_frames(frames, view)
            res = SM.inspect_use_case_scene(scene)
            self.assertEqual(res, {"UC.R42": [], "UC.R43": []}, f"view {view} failed: {res}")
        fn_dsl = "\n".join("\n".join(f) for f in uc.to_ofk_frames("functions"))
        self.assertIn("pending: R-04", fn_dsl)
        self.assertIn("u_uc_01 -> a_carrier", fn_dsl)
        diagrams = uc.to_ofk_diagrams("Parcel")
        self.assertGreaterEqual(len(diagrams), 5)

        no_fn = copy.deepcopy(_canonical_use_cases())
        for u in no_fn["use_cases"]:
            u.pop("function", None)
        self.assertEqual(SM.UseCases.from_dict(no_fn).to_ofk_frames("functions"), [])

    def test_stamped_directory_read_and_strict_fact_cites(self) -> None:
        raw = _canonical_use_cases()
        raw["external_facts"].append({"id": "bare-fact", "text": "Bare fact"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "use-case-model-20260110.json").write_text(json.dumps(raw), encoding="utf-8")
            uc = SM.UseCases.read(root)
        cites = uc.stage_cite_ids()
        self.assertIn("FACT.addr", cites)
        self.assertNotIn("FACT.bare-fact", cites)
        self.assertNotIn("bare-fact", cites)


class TestCheckCombinedModel(unittest.TestCase):
    def test_six_to_twenty_gate(self) -> None:
        self.assertEqual(SM.check_combined_model(_canonical_context(6)), [])
        self.assertEqual(SM.check_combined_model(_canonical_context(20)), [])
        errs_0 = SM.check_combined_model(_canonical_context(0))
        self.assertTrue(any("6 to 20" in e for e in errs_0), errs_0)
        self.assertTrue(any("6 to 20" in e for e in SM.check_context_model({})))
        errs_5 = SM.check_combined_model(_canonical_context(5))
        self.assertTrue(any("6 to 20" in e for e in errs_5), errs_5)
        errs_21 = SM.check_combined_model(_canonical_context(21))
        self.assertTrue(any("6 to 20" in e for e in errs_21), errs_21)

    def test_secondary_and_receiver_actors_count_as_participating(self) -> None:
        raw = {
            "actors": [
                {"id": "sender", "name": "Sender", "kind": "human", "source": "brief"},
                {"id": "depot", "name": "Depot", "kind": "human", "source": "brief"},
                {"id": "bank", "name": "Bank", "kind": "external-system", "source": "brief"},
            ],
            "use_cases": [
                {
                    "id": "uc-01",
                    "actor": "sender",
                    "goal": "sends parcel",
                    "pre": [],
                    "post": [],
                    "source": "brief",
                    "secondary_actors": ["depot"],
                    "receivers": ["bank"],
                }
            ],
        }
        self.assertEqual(SM.check_combined_model(raw), [])
        raw["actors"].append({"id": "idle", "name": "Idle", "kind": "human", "source": "brief"})
        errs = SM.check_combined_model(raw)
        self.assertTrue(any("actor idle: has no use case" in e for e in errs), errs)


class TestSceneInspection(unittest.TestCase):
    def test_context_scene_pass_and_failures(self) -> None:
        ctx = SM.ContextModel.from_dict(_canonical_context(6))
        scene = _scene_from_frames(ctx.to_ofk_frames(), "Context")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ctx.openflow.json"
            p.write_text(json.dumps(scene), encoding="utf-8")
            loaded = SM.load_scene(p)
        self.assertEqual(
            SM.inspect_context_scene(loaded, ctx),
            {"CTX.R15": [], "CTX.R16": [], "CTX.R21": [], "CTX.R22": [], "CTX.R26": []},
        )

        # CTX.R15 + CTX.R22: missing system frame
        no_sys = copy.deepcopy(scene)
        no_sys["pages"][0]["nodes"] = [
            n for n in no_sys["pages"][0]["nodes"]
            if n["content"].get("label") not in ("THE SYSTEM", "PARCEL")
        ]
        res = SM.inspect_context_scene(no_sys, ctx)
        self.assertTrue(res["CTX.R15"])
        self.assertTrue(res["CTX.R22"])

        # CTX.R15 + CTX.R16: external moved inside THE SYSTEM
        inside = copy.deepcopy(scene)
        sys_id = next(n["id"] for n in inside["pages"][0]["nodes"] if n["content"].get("label") == "THE SYSTEM")
        ext_node = next(n for n in inside["pages"][0]["nodes"] if n["id"] == "x00")
        ext_node["parentId"] = sys_id
        res = SM.inspect_context_scene(inside, ctx)
        self.assertTrue(res["CTX.R15"])
        self.assertTrue(res["CTX.R16"])

        # CTX.R21: lowercase external label
        lower = copy.deepcopy(scene)
        next(n for n in lower["pages"][0]["nodes"] if n["id"] == "x00")["content"]["label"] = "External 0"
        self.assertTrue(SM.inspect_context_scene(lower, ctx)["CTX.R21"])

        # CTX.R22: wrong system frame label
        wrong_sys = copy.deepcopy(scene)
        next(n for n in wrong_sys["pages"][0]["nodes"] if n["content"].get("label") == "THE SYSTEM")["content"]["label"] = "PARCEL APP"
        self.assertTrue(SM.inspect_context_scene(wrong_sys, ctx)["CTX.R22"])

        # CTX.R26: colored or rounded external
        colored = copy.deepcopy(scene)
        next(n for n in colored["pages"][0]["nodes"] if n["id"] == "x00")["appearance"]["fill"] = "#dbeafe"
        self.assertTrue(SM.inspect_context_scene(colored, ctx)["CTX.R26"])

    def test_use_case_scene_failures_and_non_uc_exclusions(self) -> None:
        uc = SM.UseCases.from_dict(_canonical_use_cases())
        scene = _scene_from_frames(uc.to_ofk_frames("diagram", "Parcel"), "Use Cases")
        self.assertEqual(SM.inspect_use_case_scene(scene), {"UC.R42": [], "UC.R43": []})

        # UC.R42: bad label between two use cases
        bad_rel = copy.deepcopy(scene)
        bad_rel["pages"][0]["connectors"].append({
            "id": "bad-edge",
            "source": {"nodeId": "u_uc_01"},
            "target": {"nodeId": "u_uc_02"},
            "labels": [{"id": "l1", "text": "feeds"}],
        })
        self.assertEqual(len(SM.inspect_use_case_scene(bad_rel)["UC.R42"]), 1)

        # Non-UC diamond gate and yellow note should NOT trigger UC.R42 or UC.R43
        with_gate = copy.deepcopy(scene)
        root_id = next(n["id"] for n in with_gate["pages"][0]["nodes"] if n["parentId"] is None)
        with_gate["pages"][0]["nodes"].append({
            "id": "gate1", "kind": "process", "parentId": root_id,
            "content": {"label": "Approval gate", "shape": "diamond"},
            "appearance": {"fill": "#ffffff", "stroke": "#000000", "textColor": "#000000"},
            "metadata": {},
        })
        with_gate["pages"][0]["connectors"].append({
            "id": "gate-edge", "source": {"nodeId": "u_uc_01"}, "target": {"nodeId": "gate1"}, "labels": [],
        })
        self.assertEqual(SM.inspect_use_case_scene(with_gate), {"UC.R42": [], "UC.R43": []})

        # UC.R43: actor inside THE SYSTEM (both shape=person and kind=architecture) and UC outside
        bad_bounds = copy.deepcopy(scene)
        sys_id = next(n["id"] for n in bad_bounds["pages"][0]["nodes"] if n["content"].get("label") == "THE SYSTEM")
        actor = next(n for n in bad_bounds["pages"][0]["nodes"] if n["id"] == "a_sender")
        actor["parentId"] = sys_id
        actor2 = next(n for n in bad_bounds["pages"][0]["nodes"] if n["id"] == "a_carrier")
        actor2["kind"] = "architecture"
        actor2["parentId"] = sys_id
        uc_node = next(n for n in bad_bounds["pages"][0]["nodes"] if n["id"] == "u_uc_01")
        uc_node["parentId"] = root_id
        r43 = SM.inspect_use_case_scene(bad_bounds)["UC.R43"]
        self.assertEqual(len(r43), 3)


if __name__ == "__main__":
    unittest.main()
