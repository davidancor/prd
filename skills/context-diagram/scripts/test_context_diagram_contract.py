"""Tests for the G-1 rules of the context-diagram stage. Run: python3 test_context_diagram_contract.py

The fixture is one small context diagram written in c1v shape: a boundary frame with one box, six externals,
a record of each external that holds name, category and interactions, and lowercase interactions drawn as
connectors. Every rule passes on it, except the rules that ask for a data file the design does not have.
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
SCRIPT = os.path.join(HERE, "context_diagram.py")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "change", "scripts"))
import context_diagram as CD  # noqa: E402
import fold_lab  # noqa: E402
import scope_model as M  # noqa: E402

PAGE = "page-1"
NO_DATA_FILE = {"CTX.R01": "mermaidSyntax", "CTX.R02": "validation", "CTX.R03": "generatedAt",
                "CTX.R27": "systemBoundaries.internal and systemBoundaries.external",
                "CTX.R29": "systemBoundaries.inScope", "CTX.R31": "stakeholder_list"}
NO_RULE = ("CTX.R04", "CTX.R05", "CTX.R06", "CTX.R14", "CTX.R28", "CTX.R30", "CTX.R32", "CTX.R33", "CTX.R34")

ELEMENTS = [  # id, name, category
    ("customer", "CUSTOMER", "actor"), ("bank-api", "BANK API", "service"), ("courier", "COURIER", "system"),
    ("regulator", "REGULATOR", "regulation"), ("warehouse", "WAREHOUSE", "infrastructure"), ("sensor", "SENSOR", "environment")]


def node(nid, kind="process", parent=None, label="", **appearance):
    n = {"id": nid, "kind": kind, "parentId": parent, "content": {"label": label}, "appearance": appearance, "metadata": {}}
    if kind == "process":
        n["content"]["shape"] = "rectangle"
        n["appearance"] = {"fill": "#ffffff", "stroke": "#000000", "textColor": "#000000", **appearance}
    return n


def connector(cid, source, target, text):
    return {"id": cid, "source": {"nodeId": source}, "target": {"nodeId": target}, "appearance": {"markerEnd": "arrow"},
            "labels": [{"id": cid + ":label", "text": text}] if text else []}


def add_element(nodes, conns, records, eid, name, cat, parent="d1"):
    nodes.append(node(eid, "process", parent, name))
    conns += [connector(f"edge:{eid}->core:1", eid, "core", "sends a request"),
              connector(f"edge:core->{eid}:1", "core", eid, "returns a reply")]
    records.append({"id": eid, "action": "add", "kind": "system", "up": ["CR-1"],
                    "body": {"name": name, "category": cat,
                             "interactions": [{"label": "sends a request", "direction": "inbound"},
                                              {"label": "returns a reply", "direction": "outbound"}]},
                    "canvas": {"page": PAGE, "frame": parent, "node": eid}})


def clean():
    """The clean fixture as a dict: the canvas, the records and the names of the change records."""
    nodes = [node("d1", "frame"), node("sys", "frame", "d1", "THE SYSTEM"), node("core", "process", "sys", "THE SYSTEM")]
    nodes[0]["metadata"] = {"dsl": {"family": "flowchart", "source": "flowchart right"}}
    conns, records = [], []
    for eid, name, cat in ELEMENTS:
        add_element(nodes, conns, records, eid, name, cat)
    return {"nodes": nodes, "connectors": conns, "records": records, "changed": []}


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def check(self, design, upstream=None):
        folder = tempfile.mkdtemp(dir=self.tmp)
        canvas = os.path.join(folder, "ctx.openflow.json")
        with open(canvas, "w") as f:
            json.dump({"pages": [{"id": PAGE, "nodes": design["nodes"], "connectors": design["connectors"]}]}, f)
        records = copy.deepcopy(design["records"])
        for r in records:
            if "canvas" in r:
                r["canvas"]["path"] = canvas
        with open(os.path.join(folder, "stage-files.json"), "w") as f:
            json.dump({"_schema": "prd.stage-files.v1", "stage": "context-diagram",
                       "artifacts": [{"path": canvas, "sha256": "x", "kind": "baseline", "pages": [PAGE]}],
                       "records": records}, f)
        with open(os.path.join(folder, "merge-provenance.json"), "w") as f:
            json.dump({"change_records": design["changed"]}, f)
        out = os.path.join(folder, "out", "report.json")
        r = subprocess.run([sys.executable, SCRIPT, "check", "--copy", folder, "--report", out], capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        with open(out) as f:
            doc = json.load(f)
        return {x["rule_id"]: x for x in doc["rules"]}

    def failed(self, rules, rid):
        """A record rule fails under its own id for the open change and under .baseline for the rest."""
        return [r for r in (rules.get(rid), rules.get(rid + ".baseline")) if r and r["status"] == "fail"]

    def test_every_rule_with_a_row_is_reported_once_and_the_rows_without_a_rule_are_listed(self):
        rules = self.check(clean())
        ids = {r.split(".")[1] for r in rules if r.split(".")[1].startswith("R")}
        want = {f"R{n:02d}" for n in range(1, 35)} - {r.split(".")[1] for r in NO_RULE}
        self.assertEqual(ids, want)
        self.assertEqual(sorted(n for n, *_ in CD.RULES), sorted(int(r[1:]) for r in want))
        for r in rules.values():
            if r["rule_id"].split(".")[1].startswith("R"):
                self.assertEqual(r["guide_row"], r["rule_id"].removesuffix(".baseline"))

    def test_the_clean_fixture_passes_every_rule_that_a_canvas_can_pass(self):
        rules = self.check(clean())
        bad = {k: v["evidence"] for k, v in rules.items() if v["status"] == "fail" and k not in NO_DATA_FILE}
        self.assertEqual(bad, {})
        for rid, field in NO_DATA_FILE.items():
            self.assertEqual(rules[rid]["status"], "fail")
            self.assertEqual(rules[rid]["evidence"], [f"no data file: the canvas holds no {field}"])

    def test_each_rule_fails_when_the_fixture_breaks_it_one_way(self):
        def set_name(d, eid, name):
            for r in d["records"]:
                if r["id"] == eid:
                    r["body"]["name"] = name
            [n for n in d["nodes"] if n["id"] == eid][0]["content"]["label"] = name

        def box(d, **kw):
            d["nodes"].append({**node("extra", "process", kw.pop("parent", "d1"), "EXTRA"), **kw})

        def rename(d, old, new):
            for n in d["nodes"]:
                n["id"] = new if n["id"] == old else n["id"]
            for c in d["connectors"]:
                c["id"] = c["id"].replace(old, new)
                for end in ("source", "target"):
                    c[end]["nodeId"] = new if c[end]["nodeId"] == old else c[end]["nodeId"]
            for r in d["records"]:
                if r["id"] == old:
                    r["id"] = new
                    r["canvas"]["node"] = new

        def drop(d, eid):
            d["nodes"] = [n for n in d["nodes"] if n["id"] != eid]
            d["connectors"] = [c for c in d["connectors"] if eid not in (c["source"]["nodeId"], c["target"]["nodeId"])]
            d["records"] = [r for r in d["records"] if r["id"] != eid]

        def body(d, **kw):
            d["records"][0]["body"].update(kw)

        def interaction(d, **kw):
            d["records"][0]["body"]["interactions"] = [{"label": "sends a request", "direction": "inbound", **kw}]

        def label(d, text):
            d["connectors"][0]["labels"][0]["text"] = text

        def add_connectors(d, n):
            for i in range(n):
                d["connectors"].append(connector(f"edge:more{i}", "customer", "core", "sends more"))

        def inside_node(d):  # the record of an external points at a box inside the boundary
            d["nodes"].append(node("inner", "process", "sys", "INNER"))
            d["records"][0]["canvas"]["node"] = "inner"
            d["records"][0]["id"] = "inner"

        def many(d):
            for i in range(15):
                d["nodes"].append(node(f"x{i}", "process", "d1", f"X{i}"))

        mutations = {
            "CTX.R07": lambda d: box(d, id=" "),
            "CTX.R08": lambda d: rename(d, "bank-api", "Bank_API"),
            "CTX.R09": lambda d: body(d, name=""),
            "CTX.R10": lambda d: body(d, category="vendor"),
            "CTX.R11": lambda d: body(d, interactions=[]),
            "CTX.R12": lambda d: interaction(d, label=""),
            "CTX.R13": lambda d: interaction(d, direction="in"),
            "CTX.R15": lambda d: box(d, parent="sys"),
            "CTX.R16": inside_node,
            "CTX.R17": lambda d: add_connectors(d, 3),
            "CTX.R18": lambda d: label(d, "Sends A Request"),
            "CTX.R19": lambda d: drop(d, "sensor"),
            "CTX.R20": lambda d: label(d, "interacts with system"),
            "CTX.R21": lambda d: set_name(d, "courier", "Courier"),
            "CTX.R22": lambda d: [n for n in d["nodes"] if n["id"] == "sys"][0]["content"].update(label="ORDERS PLATFORM"),
            "CTX.R23": lambda d: set_name(d, "courier", "CUSTOMER"),
            "CTX.R24": lambda d: [r["body"].update(category="actor") for r in d["records"]],
            "CTX.R25": lambda d: set_name(d, "customer", "USERS"),
            "CTX.R26": lambda d: [n for n in d["nodes"] if n["id"] == "courier"][0]["content"].update(shape="rounded"),
        }
        self.assertEqual(set(mutations) | set(NO_DATA_FILE), {f"CTX.R{n:02d}" for n, *_ in CD.RULES})
        for rid, mutate in mutations.items():
            with self.subTest(rule=rid):
                d = clean()
                mutate(d)
                self.assertTrue(self.failed(self.check(d), rid), f"{rid} did not fail")
        d = clean()
        many(d)
        self.assertTrue(self.failed(self.check(d), "CTX.R19"), "more than 20 elements must fail CTX.R19")
        d = clean()
        box(d, parent="sys")
        d["nodes"].append(node("second", "frame", "d1", "OTHER"))
        self.assertTrue(self.failed(self.check(d), "CTX.R15"))
        d = clean()
        d["nodes"].append(node("g2", "frame", "d1", "THE SYSTEM"))
        self.assertIn("2 system frames on one page", " ".join(self.check(d)["CTX.R15"]["evidence"]))
        d = clean()
        label(d, "x" * 61)
        self.assertTrue(self.failed(self.check(d), "CTX.R18"), "a label over 60 characters must fail CTX.R18")
        d = clean()
        d["records"][0]["body"]["name"] = "Customer"
        d["nodes"][3]["content"]["label"] = "CUSTOMER"
        self.assertTrue(self.failed(self.check(d), "CTX.R21"), "the record name decides, not the box label")
        d = clean()
        d["nodes"][3]["appearance"]["stroke"] = "#cbd5e1"
        self.assertTrue(self.failed(self.check(d), "CTX.R26"), "a grey stroke is not black and white")

    def test_a_system_box_with_nine_children_fails_the_one_box_rule_and_notes_do_not_count(self):
        d = clean()
        for i in range(8):
            d["nodes"].append(node(f"part{i}", "process", "sys", f"PART {i}"))
        self.assertEqual(self.check(d)["CTX.R15"]["evidence"], ["sys: 9 boxes inside the system boundary, the source allows 1"])
        d = clean()
        for i in range(8):
            d["nodes"].append(node(f"memo{i}", "process", "sys", "pending", fill="#fef9c3"))
        self.assertEqual(self.check(d)["CTX.R15"]["status"], "pass")

    def test_a_failing_record_of_the_open_change_fails_the_record_rule_and_an_old_one_the_baseline_rule(self):
        d = clean()
        d["records"][0]["body"]["name"] = ""
        d["changed"] = ["customer"]
        rules = self.check(d)
        self.assertEqual((rules["CTX.R09"]["status"], rules["CTX.R09"]["evidence"]), ("fail", ["customer"]))
        self.assertEqual(rules["CTX.R09.baseline"]["status"], "pass")
        d["changed"] = ["bank-api"]
        rules = self.check(d)
        self.assertEqual(rules["CTX.R09"]["status"], "pass")
        self.assertEqual(rules["CTX.R09.baseline"]["evidence"], ["customer"])

    def test_a_rule_that_another_rule_blocks_is_marked_not_run(self):
        d = clean()
        for r in d["records"]:
            r["body"].pop("interactions")
            r["body"].pop("category")
        rules = self.check(d)
        for rid in ("CTX.R12.baseline", "CTX.R13.baseline", "CTX.R25.baseline"):
            self.assertTrue(rules[rid].get("not_run"), rid)
        d = clean()
        d["nodes"] = [n for n in d["nodes"] if n["id"] not in ("sys", "core")]
        d["connectors"] = []
        rules = self.check(d)
        self.assertTrue(rules["CTX.R15.baseline" if "CTX.R15.baseline" in rules else "CTX.R15"].get("not_run"))
        self.assertEqual(rules["CTX.R22"]["status"], "fail")

    def test_the_notes_the_inspiration_images_and_the_internal_edges_are_not_elements_or_interactions(self):
        d = clean()
        d["nodes"].append(node("note1", "process", "d1", "pending owner review", fill="#fef9c3"))
        d["nodes"].append(node("note2", "process", "d1", "pending", fill="#ffffff"))
        d["nodes"][-1]["metadata"] = {"dsl": {"id": "note2", "color": "yellow"}}
        d["nodes"].append({"id": "pic", "kind": "image", "parentId": None, "content": {"label": "x"}, "appearance": {}, "metadata": {"inspo": True}})
        d["nodes"].append(node("inner2", "process", "sys", "PART"))
        d["connectors"] += [connector("edge:customer->note1", "customer", "note1", ""),
                            connector("edge:core->inner2", "core", "inner2", "Internal Call")]
        files = {"artifacts": [], "records": []}
        folder = tempfile.mkdtemp(dir=self.tmp)
        path = os.path.join(folder, "c.openflow.json")
        with open(path, "w") as f:
            json.dump({"pages": [{"id": PAGE, "nodes": d["nodes"], "connectors": d["connectors"]}]}, f)
        files["artifacts"] = [{"path": path, "pages": [PAGE]}]
        m = M.context_model(files, M.Canvases())
        self.assertEqual(sorted(e.id for e in m.elements), sorted(e[0] for e in ELEMENTS))
        self.assertEqual(len(m.interactions), 12)
        self.assertEqual(len(m.systems[0]["boxes"]), 2)

    def test_a_revise_record_replaces_the_baseline_element_and_a_retire_record_removes_it(self):
        d = clean()
        d["records"].append({"id": "customer", "action": "retire", "kind": "system", "up": ["CR-2"]})
        rules = self.check(d)
        self.assertEqual(rules["CTX.R19"]["evidence"], ["5 external elements, the source allows 6 to 20"])
        files = {"records": [{"id": "a", "kind": "system", "body": {}}, {"id": "a", "action": "retire", "kind": "system"}]}
        self.assertEqual(M.live_records(files), [])

    def test_the_rule_ids_are_unique_and_the_unreadable_shapes_exit_with_bad_input(self):
        rules = self.check(clean())
        self.assertEqual(len(rules), len(set(rules)))
        folder = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(folder, "stage-files.json"), "w") as f:
            json.dump({"artifacts": [{"path": "/nowhere.openflow.json", "pages": ["p"]}], "records": [{"id": "x", "kind": "system", "body": 5}]}, f)
        r = subprocess.run([sys.executable, SCRIPT, "check", "--copy", folder, "--report", os.path.join(folder, "r.json")],
                           capture_output=True, text=True)
        self.assertIn(r.returncode, (1, 2))


def weight(measure, skip=()):
    """The stage failures of a run as the gate counts them: one per evidence item, a rule that did not run left out."""
    rules = measure["report"]["rules"]
    return {r["rule_id"]: max(1, len(r["evidence"])) for r in rules
            if r["class"] == "stage" and r["status"] == "fail" and r["rule_id"] not in skip}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind goes through the real apply, the real merge and the real check, as fold.py does.

    The stage has no merge target, so merge.py writes every record into stage-files.json of the copy.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def lab(self):
        root = tempfile.mkdtemp(dir=self.tmp)
        lab = fold_lab.Lab(root, "context-diagram")
        d = clean()
        add_element(d["nodes"], d["connectors"], d["records"], "kiosk", "KIOSK", "environment")
        base = lab.canvas("ctx-base", {PAGE: {"nodes": d["nodes"], "connectors": d["connectors"]}})
        lab.stage("context-diagram", base, [PAGE], d["records"])
        nodes = [node("cd", "frame"), node("thesystem", "frame", "cd", "THE SYSTEM"), node("core", "process", "thesystem", "THE SYSTEM"),
                 node("new-partner", "process", "cd", "NEW PARTNER"), node("courier", "process", "cd", "COURIER"),
                 {**node("memo1", "sticky", "cd", "pending"), "kind": "sticky"}]
        nodes[0]["metadata"] = {"dsl": {"family": "flowchart", "source": "flowchart right"}}
        conns = [connector("edge:new-partner->core:1", "new-partner", "core", "sends a request"),
                 connector("edge:core->new-partner:1", "core", "new-partner", "returns a reply"),
                 connector("edge:courier->core:2", "courier", "core", "confirms a pickup")]
        chg = lab.canvas("ctx-change", {PAGE: {"nodes": nodes, "connectors": conns}})
        lab.write()
        return lab, chg

    def records(self, chg):
        def at(**k):
            return {"path": chg, "page": PAGE, "frame": "cd", **k}

        def body(name, cat, *pairs):
            return {"name": name, "category": cat, "interactions": [{"label": a, "direction": b} for a, b in pairs]}

        interface = lambda n, edge, label, direction: {  # noqa: E731
            "id": f"IFX.new-partner.{n}", "action": "add", "kind": "interface", "up": ["CR-9", "new-partner"],
            "body": {"label": label, "direction": direction}, "canvas": at(edge=edge)}
        return {
            "system add": [{"id": "new-partner", "action": "add", "kind": "system", "up": ["CR-9"],
                            "body": body("NEW PARTNER", "service", ("sends a request", "inbound"), ("returns a reply", "outbound")),
                            "canvas": at(node="new-partner")},
                           interface(1, "edge:new-partner->core:1", "sends a request", "inbound"),
                           interface(2, "edge:core->new-partner:1", "returns a reply", "outbound")],
            "interface add": [{"id": "IFX.courier.3", "action": "add", "kind": "interface", "up": ["CR-9", "courier"],
                               "body": {"label": "confirms a pickup", "direction": "inbound"}, "canvas": at(edge="edge:courier->core:2")}],
            "system revise": [{"id": "courier", "action": "revise", "kind": "system", "up": ["CR-9"],
                               "body": body("COURIER", "system", ("sends a request", "inbound"), ("returns a reply", "outbound")),
                               "canvas": at(node="courier")}],
            "system retire": [{"id": "kiosk", "action": "retire", "kind": "system", "up": ["CR-9"]}],
            "note revise": [{"id": "memo1", "action": "revise", "kind": "note", "up": ["CR-9"],
                             "body": {"before": "pending", "after": "pending a ruling"}, "canvas": at(node="memo1")}],
            "stage effect": [{"id": "EFF.context-diagram.CR-9", "action": "add", "kind": "stage_effect", "up": ["CR-9"],
                              "body": {"note": "no change to the context diagram"}}]}

    def test_each_record_kind_is_accepted_lands_in_the_copy_and_passes_the_rules(self):
        for name in ("system add", "interface add", "system revise", "system retire", "note revise", "stage effect"):
            with self.subTest(kind=name):
                lab, chg = self.lab()
                recs = self.records(chg)[name]
                code, out = lab.apply("context-diagram", recs)
                self.assertEqual(code, 0, out)
                new, old = lab.measure("context-diagram", True), lab.measure("context-diagram", False)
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
        older = {"id": "mautic", "action": "add", "kind": "system", "up": ["CR-9"],
               "body": {"name": "MAUTIC", "role": "The email tool", "boundary": "external", "design_calls": ["CR-9.a"]},
               "canvas": {"path": chg, "page": PAGE, "frame": "cd", "node": "new-partner"}}
        partial = {**good["system revise"][0], "body": {"name": "COURIER"}}
        inside = {**good["system add"][0], "id": "inner", "canvas": {"path": chg, "page": PAGE, "frame": "cd", "node": "core"}}
        return {"a system with no interface record": good["system add"][:1], "a record in the older shape": [older],
                "a revise with a partial body": [partial], "a system drawn inside the boundary": [inside]}

    def apply_and_check(self, records):
        """The real apply and the real check on the same records. Returns (apply code, apply output, apply's refusals, check's failing record rules)."""
        lab, chg = self.lab()
        recs = records(chg)
        code, out = lab.apply("context-diagram", recs)
        if code != 0:
            self.assertEqual(lab.deltas("context-diagram"), [], "a refusal must write no delta")
            lab.force("context-diagram", recs)
        new = lab.measure("context-diagram", True)
        checked = {(i, r["rule_id"]) for r in new["report"]["rules"] if r["class"] == "record" and r["status"] == "fail" for i in r["evidence"]}
        return code, out, lab.refusals(out), checked

    def test_apply_refuses_what_the_record_rules_refuse_and_names_the_rules(self):
        for name in ("system add", "interface add", "system revise", "system retire", "note revise", "stage effect"):
            with self.subTest(kind=name):
                code, out, refused, checked = self.apply_and_check(lambda chg, n=name: self.records(chg)[n])
                self.assertEqual((code, refused, checked), (0, set(), set()), out)
        for name in self.broken("x"):
            with self.subTest(kind=name):
                code, out, refused, checked = self.apply_and_check(lambda chg, n=name: self.broken(chg)[n])
                self.assertEqual(code, 1, out)
                self.assertTrue(refused, out)
                self.assertEqual(refused, checked)

    def test_a_new_system_with_no_interface_record_is_refused_by_the_interaction_count(self):
        code, out, refused, _ = self.apply_and_check(lambda chg: self.records(chg)["system add"][:1])
        self.assertEqual((code, refused), (1, {("new-partner", "CTX.R17")}), out)

    def test_the_ids_of_the_older_interface_records_are_accepted_by_apply(self):
        lab, chg = self.lab()
        rec = self.records(chg)["interface add"][0]
        rec["id"] = "cr9:edge:courier->core:2"
        code, out = lab.apply("context-diagram", [rec])
        self.assertEqual(code, 0, out)

    def test_a_record_in_the_older_shape_is_refused_and_the_message_names_the_rules(self):
        code, out, refused, _ = self.apply_and_check(lambda chg: self.broken(chg)["a record in the older shape"])
        self.assertEqual(code, 1, out)
        self.assertEqual(refused, {("mautic", "CTX.R10"), ("mautic", "CTX.R11"), ("mautic", "CTX.R17")})
        self.assertIn("No delta written", out)


if __name__ == "__main__":
    unittest.main()
