"""Tests for the G-1 rules of the use-cases stage. Run: python3 test_use_cases_contract.py

The fixture is one small use case model written in c1v shape: an inventory page of three use cases in two actor
frames, one use case diagram page, a record of each use case and of each actor that holds the c1v fields, and an
upstream context diagram that names the same two actors. Every rule passes on it, except the rules that ask for
a data file the design does not have.
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(HERE, "use_cases.py")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILLS, "change", "scripts"))
sys.path.insert(0, os.path.join(SKILLS, "context-diagram", "scripts"))
import fold_lab  # noqa: E402
import use_cases as UC  # noqa: E402
import scope_model as M  # noqa: E402

NO_DATA_FILE = {"UC.R20": "priority table", "UC.R28": "overlap_math"}
NO_RULE = ("UC.R15", "UC.R23", "UC.R24", "UC.R25", "UC.R26", "UC.R27", "UC.R33")


def node(nid, kind="process", parent=None, label="", shape=None):
    return {"id": nid, "kind": kind, "parentId": parent, "content": {"label": label, **({"shape": shape} if shape else {})}, "appearance": {},
            "metadata": {"dsl": {"source": "flowchart"}} if kind == "frame" and parent is None else {}}


def connector(cid, source, target, text=""):
    return {"id": cid, "source": {"nodeId": source}, "target": {"nodeId": target},
            "labels": [{"id": cid + ":label", "text": text}] if text else []}


def use_case_body(actor):
    return {
        "name": "Place an order", "description": "The actor places an order.", "actor": actor,
        "trigger": "The actor opens the order page", "outcome": "An order exists",
        "preconditions": ["The actor is signed in"], "postconditions": ["The order is stored"],
        "mainFlow": [{"stepNumber": 1, "actor": actor, "action": "enters the order", "systemResponse": "shows a total"}],
        "alternativeFlows": [{"id": "AF1", "name": "Out of stock", "branchPoint": 1, "condition": "The item is out of stock",
                              "steps": [{"stepNumber": 1, "actor": "System", "action": "refuses the order"}], "rejoinsAt": None}],
        "acceptanceCriteria": ["The order shows in the list"], "priority": "must", "status": "draft",
        "uc_id": "UC01", "goal": "The actor places an order", "precondition": None, "postcondition": None,
        "source": "internal", "secondary_actors": ["Operator"], "includes": ["uc-02"], "extends": ["uc-03"],
        "business_importance": 5, "business_importance_rationale": "The shop cannot open without it.",
        "user_frequency": 4, "user_frequency_rationale": "Every day.", "functional_uniqueness": 3,
        "functional_uniqueness_rationale": "It touches payment.", "priority_score": 12,
        "priority_math": {"formula": "importance + frequency + uniqueness", "inputs": {"importance": 5}, "kb_source": "inline"},
        "selected_for_first_pass": True}


def clean():
    inventory = [node("d", "frame"),
                 node("g-owner", "frame", "d", "Business Owner"), node("owner", "architecture", "g-owner", "Business Owner"),
                 node("uc-01", "process", "g-owner", "1. places an order"), node("uc-02", "process", "g-owner", "2. pays"),
                 node("g-op", "frame", "d", "Operator"), node("operator", "architecture", "g-op", "Operator"),
                 node("uc-03", "process", "g-op", "3. ships")]
    diagram = [node("d3", "frame"), node("ucframe", "frame", "d3", "uc.OWNER"), node("sys3", "frame", "ucframe", "The System"),
               node("actor3", "architecture", "ucframe", "Business Owner"), node("e1", "process", "sys3", "Place an order", "ellipse"),
               node("e2", "process", "sys3", "Pay", "ellipse")]
    records = [{"id": uc, "action": "revise", "kind": "use_case", "up": ["CR-1"], "body": use_case_body(a),
                "canvas": {"page": "page-2", "frame": "d", "group_frame": g, "node": uc}}
               for uc, a, g in (("uc-01", "Business Owner", "g-owner"), ("uc-02", "Business Owner", "g-owner"), ("uc-03", "Operator", "g-op"))]
    records += [{"id": a, "action": "add", "kind": "actor", "up": ["CR-1"],
                 "body": {"label": n, "name": n, "role": "uses the shop", "source_kind": "stated", "description": "A person.",
                          "goals": ["sell"], "painPoints": ["no time"]},
                 "canvas": {"page": "page-2", "frame": "d", "node": a}} for a, n in (("owner", "Business Owner"), ("operator", "Operator"))]
    return {"pages": {"page-2": {"nodes": inventory, "connectors": [
                connector("c1", "owner", "uc-01"), connector("c2", "uc-01", "uc-02", "include"), connector("c3", "uc-03", "uc-01", "extend")]},
                      "page-3": {"nodes": diagram, "connectors": [connector("c4", "actor3", "e1"), connector("c5", "e1", "e2", "<<include>>")]}},
            "records": records, "changed": [],
            "context": [node("cd", "frame"), node("cs", "frame", "cd", "THE SYSTEM"), node("core", "process", "cs", "THE SYSTEM"),
                        node("x1", "process", "cd", "Business Owner"), node("x2", "process", "cd", "Operator")]}


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def write(self, name, stage, pages, records, changed=()):
        folder = tempfile.mkdtemp(dir=self.tmp)
        canvas = os.path.join(folder, name + ".openflow.json")
        with open(canvas, "w") as f:
            json.dump({"pages": [{"id": p, **body} for p, body in pages.items()]}, f)
        records = copy.deepcopy(records)
        for r in records:
            if "canvas" in r:
                r["canvas"]["path"] = canvas
        with open(os.path.join(folder, "stage-files.json"), "w") as f:
            json.dump({"_schema": "prd.stage-files.v1", "stage": stage, "records": records,
                       "artifacts": [{"path": canvas, "sha256": "x", "kind": "baseline", "pages": list(pages)}]}, f)
        with open(os.path.join(folder, "merge-provenance.json"), "w") as f:
            json.dump({"change_records": list(changed)}, f)
        return folder

    def check(self, d, upstream=True):
        folder = self.write("uc", "use-cases", d["pages"], d["records"], d["changed"])
        cmd = [sys.executable, SCRIPT, "check", "--copy", folder, "--report", os.path.join(folder, "out", "report.json")]
        if upstream:
            ctx = self.write("ctx", "context-diagram", {"page-1": {"nodes": d["context"], "connectors": []}}, [])
            cmd += ["--upstream", f"context-diagram={ctx}"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        with open(os.path.join(folder, "out", "report.json")) as f:
            return {x["rule_id"]: x for x in json.load(f)["rules"]}

    def failed(self, rules, rid):
        return [r for r in (rules.get(rid), rules.get(rid + ".baseline")) if r and r["status"] == "fail"]

    def test_every_row_has_one_rule_or_is_listed_without_one(self):
        rules = self.check(clean())
        ids = {r.split(".")[1] for r in rules if r.split(".")[1].startswith("R")}
        want = {f"R{n:02d}" for n in range(1, 48)} - {r.split(".")[1] for r in NO_RULE}
        self.assertEqual(ids, want)
        self.assertEqual(sorted(n for n, *_ in UC.RULES), sorted(int(r[1:]) for r in want))
        for r in rules.values():
            if r["rule_id"].split(".")[1].startswith("R"):
                self.assertEqual(r["guide_row"], r["rule_id"].removesuffix(".baseline"))

    def test_the_clean_fixture_passes_every_rule_that_a_canvas_can_pass(self):
        rules = self.check(clean())
        bad = {k: v["evidence"][:3] for k, v in rules.items()
               if v["status"] == "fail" and k not in NO_DATA_FILE}
        self.assertEqual(bad, {})
        for rid, field in NO_DATA_FILE.items():
            self.assertEqual(rules[rid]["evidence"], [f"no data file: the canvas holds no {field}"])
        self.assertNotIn("UC.R15", rules)  # the schema rule of the contract ignores unknown keys, so the row has no rule

    def test_each_rule_fails_when_the_fixture_breaks_it_one_way(self):
        def body(d, **kw):
            d["records"][0]["body"].update(kw)

        def drop(key):
            return lambda d: d["records"][0]["body"].pop(key)

        def add_use_cases(d, n):
            for i in range(n):
                d["records"].append({"id": f"uc-{100 + i}", "action": "add", "kind": "use_case", "up": ["CR-1"],
                                     "body": use_case_body("Operator")})

        def another_actor(d):
            d["pages"]["page-2"]["nodes"] += [node("g-op2", "frame", "d", "Operator"), node("operator2", "architecture", "g-op2", "Operator"),
                                              node("uc-04", "process", "g-op2", "4. packs")]

        def actors(d, n):
            for i in range(n):
                d["pages"]["page-2"]["nodes"] += [node(f"ga{i}", "frame", "d", f"A{i}"), node(f"a{i}", "architecture", f"ga{i}", f"A{i}"),
                                                  node(f"uc-2{i}", "process", f"ga{i}", f"2{i}. acts")]

        def actor_body(d, **kw):
            [r for r in d["records"] if r["id"] == "owner"][0]["body"].update(kw)

        def no_goals(d):
            for r in d["records"]:
                if r["kind"] == "actor":
                    r["body"].pop("goals")

        def edge_label(d, text):
            d["pages"]["page-2"]["connectors"][1]["labels"][0]["text"] = text

        def actor_inside(d):
            d["pages"]["page-3"]["nodes"].append(node("actor4", "architecture", "sys3", "Operator"))

        def another_external(d):
            d["context"].append(node("x3", "process", "cd", "Auditor"))

        def stranger(d):
            body(d, actor="Stranger")

        def not_selected(d):
            d["records"][0]["body"].update(selected_for_first_pass=False)

        mutations = {
            "UC.R01": lambda d: d["records"].append({"id": 5, "action": "add", "kind": "use_case", "up": ["CR-1"], "body": {}}),
            "UC.R02": drop("name"), "UC.R03": drop("description"), "UC.R04": drop("actor"), "UC.R05": drop("trigger"),
            "UC.R06": drop("outcome"), "UC.R07": lambda d: body(d, preconditions=[1]), "UC.R08": lambda d: body(d, postconditions="x"),
            "UC.R09": lambda d: body(d, mainFlow="x"),
            "UC.R10": lambda d: body(d, mainFlow=[{"stepNumber": 1, "actor": "a"}]),
            "UC.R11": lambda d: body(d, alternativeFlows=[{"id": "AF1", "branchPoint": 1, "condition": "c", "steps": []}]),
            "UC.R12": lambda d: body(d, acceptanceCriteria=[1]), "UC.R13": lambda d: body(d, priority="urgent"),
            "UC.R14": lambda d: body(d, status="done"), "UC.R16": drop("description"), "UC.R17": lambda d: body(d, uc_id="uc01"),
            "UC.R18": lambda d: add_use_cases(d, 97),
            "UC.R19": lambda d: d["records"].append({"id": "UC01", "action": "add", "kind": "use_case", "up": ["CR-1"], "body": use_case_body("Operator")}),
            "UC.R21": lambda d: body(d, priority_score=-1),
            "UC.R22": lambda d: body(d, priority_math={"formula": "x"}),
            "UC.R29": lambda d: actor_body(d, source_kind="guessed"), "UC.R30": lambda d: body(d, goal="g" * 121),
            "UC.R32": lambda d: [r["body"].pop("role") for r in d["records"] if r["id"] == "owner"],
            "UC.R34": no_goals,
            "UC.R35": lambda d: d["records"].append({**copy.deepcopy(d["records"][0]), "action": "add"}),
            "UC.R36": another_actor, "UC.R37": drop("actor"), "UC.R38": lambda d: body(d, source="guess"),
            "UC.R39": lambda d: body(d, secondary_actors="x"), "UC.R40": lambda d: body(d, includes=["nope"]),
            "UC.R41": lambda d: body(d, extends=["nope"]), "UC.R42": lambda d: edge_label(d, "feeds"),
            "UC.R43": actor_inside, "UC.R44": another_external, "UC.R45": stranger,
            "UC.R46": drop("business_importance"), "UC.R47": not_selected,
        }
        self.assertEqual(set(mutations) | set(NO_DATA_FILE) | {"UC.R31"}, {f"UC.R{n:02d}" for n, *_ in UC.RULES})
        for rid, mutate in mutations.items():
            with self.subTest(rule=rid):
                d = clean()
                mutate(d)
                self.assertTrue(self.failed(self.check(d), rid), f"{rid} did not fail")
        for name, mutate in (("use cases", lambda d: add_use_cases(d, 25)), ("actors", lambda d: actors(d, 11))):
            with self.subTest(rule="UC.R31", over=name):
                d = clean()
                mutate(d)
                self.assertTrue(self.failed(self.check(d), "UC.R31"))
        d = clean()
        d["pages"]["page-3"]["nodes"].append(node("e3", "process", "ucframe", "Ship", "ellipse"))
        self.assertIn("a use case sits outside", " ".join(self.check(d)["UC.R43"]["evidence"]))
        d = clean()  # a gate and a note are not use cases, so a relation drawn to them is not judged
        d["pages"]["page-2"]["nodes"] += [node("gate0", "process", "d", "Content approval", "diamond"),
                                          node("note0", "process", "d", "pending owner review", "rounded")]
        d["pages"]["page-2"]["connectors"] += [connector("c6", "uc-01", "gate0", "then"), connector("c7", "uc-02", "note0", "")]
        self.assertEqual(self.check(d)["UC.R42"]["status"], "pass")
        d = clean()
        d["records"][0]["body"].update(secondary_actors=[1])
        self.assertTrue(self.failed(self.check(d), "UC.R39"))

    def test_a_failing_record_of_the_open_change_fails_the_record_rule_and_an_old_one_the_baseline_rule(self):
        d = clean()
        d["records"][0]["body"].pop("name")
        d["changed"] = ["uc-01"]
        rules = self.check(d)
        self.assertEqual((rules["UC.R02"]["status"], rules["UC.R02"]["evidence"]), ("fail", ["uc-01"]))
        self.assertEqual(rules["UC.R02.baseline"]["status"], "pass")
        d["changed"] = ["uc-02"]
        self.assertEqual(self.check(d)["UC.R02.baseline"]["evidence"], ["uc-01"])

    def test_a_rule_that_an_input_or_another_rule_blocks_is_marked_not_run(self):
        rules = self.check(clean(), upstream=False)
        self.assertTrue(rules["UC.R44"].get("not_run") and "context-diagram" in rules["UC.R44"]["evidence"][0])
        self.assertTrue(rules["UC.R45.baseline"].get("not_run"))
        d = clean()
        for r in d["records"]:
            r["body"].pop("mainFlow", None)
        self.assertTrue(self.check(d)["UC.R10.baseline"].get("not_run"))
        rules = self.check({"pages": {"page-2": {"nodes": [], "connectors": []}}, "records": [], "changed": [], "context": []})
        for rid in ("UC.R29.baseline", "UC.R32.baseline", "UC.R34"):
            self.assertTrue(rules[rid].get("not_run"), rid)

    def test_a_use_case_node_of_a_diagram_page_is_not_an_inventory_use_case(self):
        files = {"artifacts": [], "records": []}
        d = clean()
        d["pages"]["page-3"]["nodes"].append(node("uc1", "process", "sys3", "Set goals"))
        folder = self.write("uc", "use-cases", d["pages"], [])
        with open(os.path.join(folder, "stage-files.json")) as f:
            files = json.load(f)
        m = M.use_case_model(files, M.Canvases())
        self.assertEqual([i.id for i in m.items], ["uc-01", "uc-02", "uc-03"])
        self.assertEqual([a["label"] for a in m.actors], ["Business Owner", "Operator"])

    def test_a_retire_record_removes_a_use_case_and_a_revise_record_replaces_its_fields(self):
        d = clean()
        d["records"].append({"id": "uc-03", "action": "retire", "kind": "use_case", "up": ["CR-2"]})
        folder = self.write("uc", "use-cases", d["pages"], d["records"])
        with open(os.path.join(folder, "stage-files.json")) as f:
            m = M.use_case_model(json.load(f), M.Canvases())
        self.assertEqual([i.id for i in m.items], ["uc-01", "uc-02"])
        self.assertEqual(m.items[0].fields["name"], "Place an order")
        self.assertEqual(m.created["uc-01"], 1)

    def test_the_rule_ids_are_unique(self):
        rules = self.check(clean())
        self.assertEqual(len(rules), len(set(rules)))


def weight(measure, skip=()):
    """The stage failures of a run as the gate counts them: one per evidence item, a rule that did not run left out."""
    return {r["rule_id"]: max(1, len(r["evidence"])) for r in measure["report"]["rules"]
            if r["class"] == "stage" and r["status"] == "fail" and r["rule_id"] not in skip}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind goes through the real apply, the real merge and the real check, as fold.py does.

    The stage has no merge target, so merge.py writes every record into stage-files.json of the copy.
    The check reads the upstream context diagram, so both stages go through the merge.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def lab(self):
        root = tempfile.mkdtemp(dir=self.tmp)
        lab = fold_lab.Lab(root, "use-cases")
        d = clean()
        ctx = lab.canvas("ctx-base", {"page-1": {"nodes": d["context"], "connectors": []}})
        lab.stage("context-diagram", ctx, ["page-1"])
        d["pages"]["page-2"]["nodes"].append(node("uc-04", "process", "g-owner", "4. exports the orders"))
        d["records"].append({**d["records"][0], "id": "uc-04", "canvas": {**d["records"][0]["canvas"], "node": "uc-04"}})
        base = lab.canvas("uc-base", d["pages"])
        lab.stage("use-cases", base, list(d["pages"]), d["records"])
        nodes = [node("d", "frame"), node("g-owner", "frame", "d", "Business Owner"), node("owner", "architecture", "g-owner", "Business Owner"),
                 node("uc-05", "process", "g-owner", "5. refunds an order"), node("uc-01rev", "process", "g-owner", "1. places an order"),
                 node("g-ops", "frame", "d", "Operations"), node("ops", "architecture", "g-ops", "Operations")]
        chg = lab.canvas("uc-change", {"page-1": {"nodes": nodes, "connectors": []}})
        lab.write()
        return lab, chg

    def records(self, chg):
        def at(**k):
            return {"path": chg, "page": "page-1", "frame": "d", **k}

        def actor(rid, label, node_id, action):
            return {"id": rid, "action": action, "kind": "actor", "up": ["CR-9"],
                    "body": {"label": label, "name": label, "role": "uses the shop", "source_kind": "stated", "description": "A person.",
                             "goals": ["sell"], "painPoints": ["no time"]}, "canvas": at(node=node_id)}
        return {
            "use case add": [{"id": "uc-05", "action": "add", "kind": "use_case", "up": ["CR-9"], "body": use_case_body("Business Owner"),
                              "canvas": at(group_frame="g-owner", node="uc-05")}],
            "use case revise": [{"id": "uc-01", "action": "revise", "kind": "use_case", "up": ["CR-9"], "body": use_case_body("Business Owner"),
                                 "canvas": at(group_frame="g-owner", node="uc-01rev")}],
            "use case retire": [{"id": "uc-04", "action": "retire", "kind": "use_case", "up": ["CR-9"]}],
            "actor add": [actor("ops", "Operations", "ops", "add")],
            "actor revise": [actor("owner", "Business Owner", "owner", "revise")],
            "stage effect": [{"id": "EFF.use-cases.CR-9", "action": "add", "kind": "stage_effect", "up": ["CR-9"],
                              "body": {"note": "no change to the use cases"}}]}

    def test_each_record_kind_is_accepted_lands_in_the_copy_and_passes_the_rules(self):
        for name in ("use case add", "use case revise", "use case retire", "actor add", "actor revise", "stage effect"):
            with self.subTest(kind=name):
                lab, chg = self.lab()
                recs = self.records(chg)[name]
                code, out = lab.apply("use-cases", recs)
                self.assertEqual(code, 0, out)
                new = lab.measure("use-cases", True, ("context-diagram",))
                old = lab.measure("use-cases", False, ("context-diagram",))
                self.assertEqual((new["prov"]["errors"], new["prov"]["unread_change_records"]), ([], []))
                self.assertEqual(new["prov"]["change_records"], [r["id"] for r in recs])
                with open(os.path.join(new["copy"], "stage-files.json")) as f:
                    landed = [r["id"] for r in json.load(f)["records"]]
                self.assertEqual([r["id"] for r in recs if r["id"] not in landed], [])
                self.assertEqual(new["report"]["counts"]["record_failures"], 0, new["failing"])
                skip = new["not_run"] | old["not_run"]
                self.assertLessEqual(sum(weight(new, skip).values()), sum(weight(old, skip).values()),
                                     {k: v for k, v in weight(new, skip).items() if weight(old, skip).get(k) != v})

    def broken(self, chg):
        """Records that the record rules refuse, each broken one way."""
        good = self.records(chg)

        def with_body(name, **change):
            rec = {**good[name][0]}
            rec["body"] = {**rec["body"], **change}
            return [rec]
        older = [{"id": "uc-05", "action": "add", "kind": "use_case", "up": ["CR-9"],
                "body": {"number": 5, "label": "refunds an order", "actor": "Business Owner", "goal": "The owner refunds an order.",
                         "design_calls": ["CR-9.a"]},
                "canvas": {"path": chg, "page": "page-1", "frame": "d", "group_frame": "g-owner", "node": "uc-05"}}]
        partial = [{**good["use case revise"][0], "body": {"name": "Place an order"}}]
        no_role = [{**good["actor add"][0]}]
        no_role[0]["body"] = {k: v for k, v in no_role[0]["body"].items() if k != "role"}
        return {"a record in the older shape": older, "a revise with a partial body": partial,
                "a source outside the enum": with_body("use case add", source="guess"),
                "an include that names no use case": with_body("use case add", includes=["nope"]),
                "an actor with no role": no_role}

    def apply_and_check(self, records):
        """The real apply and the real check on the same records. Returns (apply code, apply output, apply's refusals, check's failing record rules).

        apply has no upstream copy, so UC.R45 does not run there and is left out of both sides.
        """
        lab, chg = self.lab()
        recs = records(chg)
        code, out = lab.apply("use-cases", recs)
        if code != 0:
            self.assertEqual(lab.deltas("use-cases"), [], "a refusal must write no delta")
            lab.force("use-cases", recs)
        new = lab.measure("use-cases", True, ("context-diagram",))
        checked = {(i, r["rule_id"]) for r in new["report"]["rules"] if r["class"] == "record" and r["status"] == "fail"
                   and r["rule_id"] != "UC.R45" for i in r["evidence"]}
        return code, out, lab.refusals(out), checked

    def test_apply_refuses_what_the_record_rules_refuse_and_names_the_rules(self):
        for name in ("use case add", "use case revise", "use case retire", "actor add", "actor revise", "stage effect"):
            with self.subTest(kind=name):
                code, out, refused, checked = self.apply_and_check(lambda chg, n=name: self.records(chg)[n])
                self.assertEqual((code, refused, checked), (0, set(), set()), out)
        for name in self.broken("x"):
            with self.subTest(kind=name):
                code, out, refused, checked = self.apply_and_check(lambda chg, n=name: self.broken(chg)[n])
                self.assertEqual(code, 1, out)
                self.assertTrue(refused, out)
                self.assertEqual(refused, checked)

    def test_a_record_in_the_older_shape_is_refused_and_the_message_names_the_rules(self):
        code, out, refused, _ = self.apply_and_check(lambda chg: self.broken(chg)["a record in the older shape"])
        self.assertEqual(code, 1, out)
        self.assertGreater(len(refused), 15)
        for rid in ("UC.R02", "UC.R03", "UC.R05", "UC.R17", "UC.R38"):
            self.assertIn(("uc-05", rid), refused)
        self.assertIn("No delta written", out)

    def test_a_use_case_that_names_no_drawn_node_is_refused_by_apply(self):
        lab, chg = self.lab()
        rec = self.records(chg)["use case add"][0]
        rec["canvas"]["node"] = "nowhere"
        self.assertEqual(lab.apply("use-cases", [rec])[0], 1)


if __name__ == "__main__":
    unittest.main()
