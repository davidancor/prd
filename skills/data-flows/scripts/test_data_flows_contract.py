"""Tests for data_flows.py. Run: python3 test_data_flows_contract.py

The proof that the older commands, build and check, did not change reads the private example and a snapshot
recorded from it. It is in test_private_data_flows.py. No test needs the c1v checkout.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "data_flows.py")
CHANGE = os.path.join(os.path.dirname(SKILL), "change")


def load(path):
    with open(path) as f:
        return json.load(f)


def dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)


def run(script, *args, python=("-B",)):
    """The older S1 imports jsonschema, which sits in the user site that -I hides. Pass -I -S to hide it on purpose."""
    r = subprocess.run([sys.executable, *python, script, *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


# The stage contract: check, apply and draw.

SYNC_STEPS = [{"step": "client to the gateway", "ms": 200, "tag": "MEASURED log, p95 of 20 requests"},
              {"step": "handler", "ms": 50, "tag": "ESTIMATE: one in-memory check"}]


def flow(n, name, source, sink, flow_class, use_cases, **more):
    return {"id": f"DE.{n:02d}", "name": name, "description": f"{name} moves", "source": source, "sink": sink,
            "payload": name.replace(" ", ""), "fields": ["metric:string", "note?:string"], "criticality": "high",
            "pii_class": "none", "flow_class": flow_class, "use_cases": use_cases, "store": "Postgres", **more}


SPEC = {
    "system_name": "Fixture system", "produced_by": "test",
    "upstream": {"scope_tree": "pending", "context_diagram": "pending"},
    "store_process": "P.1",
    "processes": [{"id": "P.1", "name": "Gateway"}, {"id": "P.2", "name": "Agent"}],
    "externals": [{"id": "EXT.01", "name": "Owner", "kind": "person"}, {"id": "EXT.02", "name": "Mail system"}],
    "use_cases": {"expected": ["1", "2"]},
    "records": {"required": ["goals", "drafts"]},
    "sync_chains": {"write": SYNC_STEPS, "read": SYNC_STEPS},
    "traces": [{"name": "goal to rows", "hops": ["Goals", "Goal rows"]},
               {"name": "draft to view", "hops": ["Draft", "Draft view"]}],
    "flows": [
        flow(1, "Goals", "EXT.01", "P.1", "user_facing_sync", ["1"], writes=["goals"], chain="write"),
        flow(2, "Goal rows", "P.1", "P.2", "background_async", ["1"], reads=["goals"]),
        flow(3, "Draft", "P.2", "P.1", "background_async", ["2"], writes=["drafts"]),
        flow(4, "Draft view", "P.1", "EXT.01", "user_facing_sync", ["2"], reads=["drafts"], chain="read"),
        flow(5, "Mail", "P.1", "EXT.02", "background_async", ["2"]),
    ],
}
COPY_NAME = "data-flows-v1-20261115T000000Z.json"
NEXT = flow(6, "Reminder", "P.1", "EXT.02", "background_async", ["2"])


def entry_of(spec_flow):
    """The built entry of one spec flow, as make_doc writes it."""
    sys.path.insert(0, HERE)
    import data_flows as DF
    return DF.make_doc({**SPEC, "flows": [spec_flow]}, DF.pathlib.Path("."))["entries"][0]


class Project:
    """A built fixture, and copies of it with chosen changes. Each copy is a folder, as merge.py writes."""

    def __init__(self, root):
        self.root, self.n = root, 0
        self.spec_path = os.path.join(root, "spec.json")
        dump(self.spec_path, SPEC)
        built = os.path.join(root, "built")
        rc, out, err = run(SCRIPT, "build", "--spec", self.spec_path, "--out", built)
        assert rc == 0 and "VERDICT PASS" in out, (rc, out, err)  # S1 passes against the pinned schema copy
        self.doc = load(os.path.join(built, "data-flows-v1.json"))

    def copy(self, mutate=None, changed=()):
        """A copy folder. mutate(doc) edits the flows file first. changed lists the IDs of the open change."""
        self.n += 1
        doc = json.loads(json.dumps(self.doc))
        if mutate:
            mutate(doc)
        folder = os.path.join(self.root, f"copy-{self.n}")
        dump(os.path.join(folder, COPY_NAME), doc)
        dump(os.path.join(folder, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "change_records": list(changed)})
        return folder

    def spec(self, mutate):
        spec = json.loads(json.dumps(SPEC))
        mutate(spec)
        self.n += 1
        path = os.path.join(self.root, f"spec-{self.n}.json")
        dump(path, spec)
        return path

    def check(self, copy, spec="default", extra=(), python=("-B",)):
        """Run the contract check. Returns (exit code, report or None, stdout, stderr).

        The report is cut to the older rules, D1 to D14 and S1. The G-1 rules DF.R01 and up are tested in
        test_data_flows_g1.py, and this built fixture is not in c1v shape, so some of them fail on it. A report
        that was written keeps the exit code its older rules give.
        """
        report = os.path.join(self.root, f"report-{self.n}.json")
        self.n += 1
        spec = self.spec_path if spec == "default" else spec
        cmd = [sys.executable, *python, SCRIPT, "check", "--copy", copy, "--report", report,
               *(["--spec", spec] if spec else []), *extra]
        r = subprocess.run(cmd, capture_output=True, text=True)
        code, doc = r.returncode, (load(report) if os.path.exists(report) else None)
        if doc is not None and code in (0, 1):
            doc = older_rules(doc)
            code = 1 if doc["verdict"] == "fail" else 0
        return code, doc, r.stdout, r.stderr


def older_rules(report):
    """The report without the G-1 rules, with its counts and verdict worked out again from the rules that are left."""
    rules = [r for r in report["rules"] if not re.match(r"^DF\.R\d\d", r["rule_id"])]

    def count(cls):
        return sum(max(1, len(r["evidence"])) for r in rules if r["class"] == cls and r["status"] == "fail")
    counts = {"record_failures": count("record"), "stage_failures": count("stage")}
    return {**report, "rules": rules, "counts": counts, "verdict": "fail" if any(counts.values()) else "pass"}


def rules_of(report, base):
    """The rules of one old check: <base>, <base>.baseline and <base>.root."""
    return [r for r in report["rules"] if r["rule_id"] == base or r["rule_id"].startswith(base + ".")]


def failing(report, base):
    return [r for r in rules_of(report, base) if r["status"] == "fail"]


class ContractCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.p = Project(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)


class CheckTests(ContractCase):
    def test_clean_fixture_exits_0_and_the_report_follows_the_schema(self):
        import jsonschema
        rc, report, out, err = self.p.check(self.p.copy())
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["counts"], {"record_failures": 0, "stage_failures": 0})
        jsonschema.validate(report, load(os.path.join(CHANGE, "references", "stage-report.schema.json")))
        self.assertEqual([r["rule_id"] for r in report["rules"]], [
            "DF.D1", "DF.D1.baseline", "DF.D2", "DF.D2.baseline", "DF.D3", "DF.D3.baseline", "DF.D3.root",
            "DF.D4", "DF.D4.baseline", "DF.D5", "DF.D5.baseline", "DF.D6", "DF.D6.baseline", "DF.D6.root",
            "DF.D7", "DF.D8", "DF.D9", "DF.D10", "DF.D11", "DF.D11.baseline", "DF.D12",
            "DF.D13", "DF.D13.baseline", "DF.D14", "DF.D14.baseline", "DF.S1", "DF.S1.baseline", "DF.S1.root"])
        for r in report["rules"]:
            self.assertEqual(r["guide_row"], r["rule_id"].removesuffix(".baseline"))

    def test_report_names_the_pinned_schema_and_the_script(self):
        _, report, _, _ = self.p.check(self.p.copy())
        ref = os.path.join(SKILL, "references", "phase-2-5-data-flows.schema.json")
        import hashlib
        with open(ref, "rb") as f:
            want = hashlib.sha256(f.read()).hexdigest()
        schema = "skills/data-flows/references/phase-2-5-data-flows.schema.json"
        self.assertEqual([s for s in report["sources"] if s["path"] == schema],
                         [{"path": schema, "commit": "cfa37cd7", "sha256": want}])  # the engine files are checked in test_data_flows_g1.py
        with open(SCRIPT, "rb") as f:
            self.assertEqual(report["check_id"], hashlib.sha256(f.read()).hexdigest())

    def test_bad_old_record_is_a_stage_failure_while_the_change_lists_another(self):
        def bad(doc):
            doc["entries"][0]["criticality"] = "urgent"
        rc, report, _, _ = self.p.check(self.p.copy(bad, changed=["DE.04"]))
        self.assertEqual(rc, 1)
        self.assertEqual(report["counts"]["record_failures"], 0)
        self.assertGreater(report["counts"]["stage_failures"], 0)
        self.assertEqual(next(r for r in report["rules"] if r["rule_id"] == "DF.D3.baseline")["evidence"], ["DE.01"])

    def test_same_bad_record_listed_in_the_change_is_a_record_failure(self):
        def bad(doc):
            doc["entries"][0]["criticality"] = "urgent"
        rc, report, _, _ = self.p.check(self.p.copy(bad, changed=["DE.01"]))
        self.assertEqual(rc, 1)
        self.assertGreater(report["counts"]["record_failures"], 0)
        by = {r["rule_id"]: r for r in report["rules"]}
        self.assertEqual((by["DF.D3"]["class"], by["DF.D3"]["status"], by["DF.D3"]["evidence"]), ("record", "fail", ["DE.01"]))
        self.assertEqual(by["DF.S1"]["evidence"], ["DE.01"])

    def test_each_old_check_still_fails_its_rule(self):
        def doc_edit(fn):
            return lambda p: (p.copy(fn), "default")

        def spec_edit(fn):
            return lambda p: (p.copy(), p.spec(fn))

        def drop_steps(doc):
            n = json.loads(doc["entries"][0]["notes"])
            del n["p95_steps_ms"]
            doc["entries"][0]["notes"] = json.dumps(n)

        def slow(doc):
            n = json.loads(doc["entries"][0]["notes"])
            n["p95_steps_ms"][0]["ms"] = 2000
            n["p95_chain_ms"] = 2050
            doc["entries"][0]["notes"] = json.dumps(n)

        cases = {
            "D1": doc_edit(lambda d: d["entries"][1].update(id="DE.01")),
            "D2": doc_edit(lambda d: d["processes"].update({"F.9": "A function"})),
            "D3": doc_edit(lambda d: d["entries"][0].update(criticality="urgent")),
            "D4": doc_edit(lambda d: d["entries"][0].update(sink="P.99")),
            "D5": doc_edit(lambda d: d["entries"][0].update(notes="not json")),
            "D6": doc_edit(lambda d: d["flow_classifications"].update({"DE.01": "batch"})),
            "D7": spec_edit(lambda s: s["use_cases"].update(expected=["1", "2", "3"])),
            "D8": spec_edit(lambda s: s["records"].update(required=["goals", "drafts", "ghost"])),
            "D9": spec_edit(lambda s: s["records"].update(required=["goals", "drafts", "ghost"])),
            "D10": doc_edit(lambda d: d["processes"].update({"P.3": "Lonely"})),
            "D11": spec_edit(lambda s: s.update(store_process="P.2")),
            "D12": spec_edit(lambda s: s["traces"][0].update(hops=["Goals", "Draft"])),
            "D13": doc_edit(drop_steps),
            "D14": doc_edit(slow),
            "S1": doc_edit(lambda d: d["entries"][2]["payload_shape"].update(format_hint=5)),
        }
        for cid, make in cases.items():
            with self.subTest(cid):
                copy, spec = make(self.p)
                rc, report, out, err = self.p.check(copy, spec)
                self.assertEqual(rc, 1, out + err)
                self.assertTrue(failing(report, "DF." + cid), [r["rule_id"] for r in report["rules"] if r["status"] == "fail"])

    def test_a_check_that_needs_the_spec_is_a_failing_stage_rule_without_it(self):
        rc, report, _, _ = self.p.check(self.p.copy(), spec=None)
        self.assertEqual(rc, 1)
        for cid in ("D7", "D8", "D9", "D11", "D12"):
            with self.subTest(cid):
                bad = failing(report, "DF." + cid)
                self.assertEqual([r["class"] for r in bad], ["stage"])
                self.assertIn("--spec", bad[0]["evidence"][0])
        for cid in ("D1", "D2", "D3", "D4", "D5", "D6", "D10", "D13", "D14", "S1"):
            self.assertEqual(failing(report, "DF." + cid), [], cid)

    def test_root_errors_of_the_schema_are_one_stage_rule(self):
        rc, report, _, _ = self.p.check(self.p.copy(lambda d: d.pop("_upstream_refs")))
        by = {r["rule_id"]: r for r in report["rules"]}
        self.assertEqual((by["DF.S1.root"]["class"], by["DF.S1.root"]["status"]), ("stage", "fail"))
        self.assertIn("_upstream_refs", by["DF.S1.root"]["evidence"][0])
        self.assertEqual(by["DF.S1"]["status"], "pass")

    def test_keys_that_zod_strips_do_not_fail_the_schema(self):
        self.assertTrue({"flow_classifications", "data_element_assignments", "processes", "externals"} <= set(self.p.doc))
        _, report, _, _ = self.p.check(self.p.copy())
        self.assertEqual(failing(report, "DF.S1"), [])

    def test_odd_shapes_fail_a_rule_and_never_crash(self):
        def odd(doc):
            doc["entries"][0]["payload_shape"]["fields"] = None
            doc["entries"][1]["name"] = ["not", "a", "string"]
            doc["entries"].append("not an object")
            doc["entries"].append({})
            doc["processes"] = ["not", "a", "map"]
        rc, report, out, err = self.p.check(self.p.copy(odd))
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn("Traceback", err)
        self.assertTrue(failing(report, "DF.D3"))

    def test_entries_with_no_usable_id_are_named_by_pointer(self):
        def odd(doc):
            doc["entries"].append({})
        _, report, _, _ = self.p.check(self.p.copy(odd))
        self.assertIn("/entries/5", next(r for r in report["rules"] if r["rule_id"] == "DF.D3.baseline")["evidence"])

    def test_an_id_that_repeats_fails_d1_once_for_the_id(self):
        _, report, _, _ = self.p.check(self.p.copy(lambda d: d["entries"][1].update(id="DE.01"), changed=["DE.01"]))
        self.assertEqual(next(r for r in report["rules"] if r["rule_id"] == "DF.D1")["evidence"], ["DE.01"])

    def test_two_flows_with_one_name_fail_d1_for_both(self):
        _, report, _, _ = self.p.check(self.p.copy(lambda d: d["entries"][1].update(name="Goals")))
        self.assertEqual(next(r for r in report["rules"] if r["rule_id"] == "DF.D1.baseline")["evidence"], ["DE.01", "DE.02"])

    def test_upstream_copies_are_accepted_and_not_needed(self):
        rc, report, out, err = self.p.check(self.p.copy(), extra=["--upstream", "context-diagram=" + self.p.copy()])
        self.assertEqual((rc, report["verdict"]), (0, "pass"), out + err)

    def test_single_file_copy_works(self):
        folder = self.p.copy()
        rc, report, out, err = self.p.check(os.path.join(folder, COPY_NAME))
        self.assertEqual((rc, report["verdict"]), (0, "pass"), out + err)

    def test_missing_jsonschema_exits_2_and_writes_no_report(self):
        # python -S leaves out site-packages, so the import of jsonschema fails as it does on a bare interpreter.
        rc, report, out, err = self.p.check(self.p.copy(), python=("-I", "-S", "-B"))
        self.assertEqual(rc, 2)
        self.assertIsNone(report)
        self.assertIn("the jsonschema module is missing", err)

    def test_bad_input_exits_2(self):
        folder = self.p.copy()
        rc, report, _, err = self.p.check(os.path.join(self.tmp, "nowhere"))
        self.assertEqual((rc, report), (2, None))
        rc, report, _, err = self.p.check(folder, spec=os.path.join(self.tmp, "no-spec.json"))
        self.assertEqual((rc, report), (2, None))
        self.assertIn("spec", err)
        empty = os.path.join(self.tmp, "empty")
        dump(os.path.join(empty, "other.json"), {})
        rc, report, _, err = self.p.check(empty)
        self.assertEqual((rc, report), (2, None))
        self.assertIn("data-flows-v1-*.json", err)

    def test_an_existing_report_is_never_overwritten(self):
        folder = self.p.copy()
        report = os.path.join(self.tmp, "kept.json")
        with open(report, "w") as f:
            f.write("keep")
        r = subprocess.run([sys.executable, "-B", SCRIPT, "check", "--copy", folder, "--report", report,
                            "--spec", self.p.spec_path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        with open(report) as f:
            self.assertEqual(f.read(), "keep")


def not_run_of(report):
    return {r["rule_id"]: r for r in report["rules"] if r.get("not_run")}


class NotRunTests(ContractCase):
    """A rule that could not be judged carries not_run. A rule that ran and failed never does."""

    SPEC_REASONS = {
        "DF.D7": "no --spec, so the expected use case list is unknown",
        "DF.D8": "no --spec, so the reference and required records are unknown",
        "DF.D9": "no --spec, so the required records are unknown",
        "DF.D11.baseline": "no --spec, so the gateway rule is unknown",
        "DF.D12": "no --spec, so there are no traces",
    }

    def test_rules_that_need_the_spec_are_not_run_without_it(self):
        rc, report, _, _ = self.p.check(self.p.copy(), spec=None)
        self.assertEqual(rc, 1)
        got = not_run_of(report)
        self.assertEqual(sorted(got), sorted(self.SPEC_REASONS))
        for rid, reason in self.SPEC_REASONS.items():
            r = got[rid]
            self.assertEqual((r["status"], r["class"], r["evidence"], r["not_run"]), ("fail", "stage", [reason], True), rid)
        by = {r["rule_id"]: r for r in report["rules"]}
        self.assertEqual((by["DF.D11"]["status"], by["DF.D11"]["class"], "not_run" in by["DF.D11"]), ("pass", "record", False))

    def test_every_not_run_rule_counts_one_stage_failure_and_keeps_its_id(self):
        _, clean, _, _ = self.p.check(self.p.copy())
        rc, report, _, _ = self.p.check(self.p.copy(), spec=None)
        self.assertEqual([r["rule_id"] for r in report["rules"]], [r["rule_id"] for r in clean["rules"]])
        self.assertEqual(report["counts"], {"record_failures": 0, "stage_failures": 5})

    def test_a_report_with_not_run_rules_follows_the_report_schema(self):
        import jsonschema
        _, report, _, _ = self.p.check(self.p.copy(), spec=None)
        jsonschema.validate(report, load(os.path.join(CHANGE, "references", "stage-report.schema.json")))

    def test_endpoints_that_neither_file_nor_spec_declare_leave_three_rules_not_run(self):
        def bare(doc):
            del doc["processes"], doc["externals"]
        _, report, _, _ = self.p.check(self.p.copy(bare), spec=None)
        got = not_run_of(report)
        for rid, reason in {"DF.D2.baseline": "the file and the spec declare no processes and no externals",
                            "DF.D4.baseline": "the file and the spec declare no endpoints",
                            "DF.D10": "the file and the spec declare no processes"}.items():
            self.assertEqual(got[rid]["evidence"], [reason], rid)
        for rid in ("DF.D2", "DF.D4"):
            self.assertEqual(next(r for r in report["rules"] if r["rule_id"] == rid)["status"], "pass")

    def test_a_check_that_cannot_read_the_copy_is_not_run_under_every_rule_id_of_that_check(self):
        def odd(doc):
            doc["entries"][0]["payload_shape"]["fields"] = None
            doc["entries"][1]["name"] = ["not", "a", "string"]
        _, report, _, _ = self.p.check(self.p.copy(odd))
        got = not_run_of(report)
        # D1 and D12 both index flows by name, and a list is no name
        self.assertEqual(sorted(got), ["DF.D1.baseline", "DF.D12", "DF.D3.baseline", "DF.D3.root"])
        for r in got.values():
            self.assertEqual(len(r["evidence"]), 1)
            self.assertIn("could not read the copy", r["evidence"][0])
        self.assertIn("D3", got["DF.D3.root"]["evidence"][0])
        self.assertIn("unhashable", got["DF.D1.baseline"]["evidence"][0])

    def test_a_rule_that_ran_and_failed_is_never_marked(self):
        def broken(doc):
            doc["entries"][0]["criticality"] = "urgent"
            doc["entries"][1]["sink"] = "P.99"
        spec = self.p.spec(lambda s: s["use_cases"].update(expected=["1", "2", "3"]))
        rc, report, _, _ = self.p.check(self.p.copy(broken, changed=["DE.01"]), spec)
        self.assertEqual(rc, 1)
        self.assertTrue(failing(report, "DF.D3") and failing(report, "DF.D4") and failing(report, "DF.D7"))
        self.assertEqual(not_run_of(report), {})
        self.assertEqual([r["rule_id"] for r in report["rules"] if "not_run" in r], [])

    def test_a_clean_run_marks_nothing_and_a_passing_d11_without_a_store_process_is_not_marked(self):
        _, report, _, _ = self.p.check(self.p.copy())
        self.assertEqual([r["rule_id"] for r in report["rules"] if "not_run" in r], [])
        spec = self.p.spec(lambda s: s.pop("store_process"))
        _, report, _, _ = self.p.check(self.p.copy(), spec)
        by = {r["rule_id"]: r for r in report["rules"]}
        self.assertEqual((by["DF.D11.baseline"]["status"], "not_run" in by["DF.D11.baseline"]), ("pass", False))

    def test_the_missing_jsonschema_module_stays_exit_2_and_not_a_not_run_rule(self):
        rc, report, _, err = self.p.check(self.p.copy(), spec=None, python=("-I", "-S", "-B"))
        self.assertEqual((rc, report), (2, None))


class ApplyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, HERE)
        import data_flows as DF
        cls.DF = DF
        cls.body = {k: v for k, v in entry_of(NEXT).items() if k != "id"}

    def record(self, rid="DE.06", action="add", **body):
        return {"id": rid, "action": action, "kind": "data_flow", "up": ["EXT.02", "CR-1"], "body": {**self.body, **body}}

    def problems(self, *records):
        return self.DF.contract_apply(list(records), None)

    def test_a_good_flow_record_is_accepted(self):
        self.assertEqual(self.problems(self.record()), [])

    def test_a_revise_record_is_accepted(self):
        self.assertEqual(self.problems(self.record("DE.01", "revise")), [])

    def test_a_missing_required_field_is_named_with_the_record(self):
        rec = self.record()
        del rec["body"]["payload_shape"]
        got = self.problems(rec)
        self.assertEqual(len(got), 1, got)
        self.assertIn("DE.06", got[0])
        self.assertIn("payload_shape", got[0])

    def test_every_missing_field_gets_its_own_problem(self):
        rec = self.record()
        for k in ("criticality", "pii_class", "sink"):
            del rec["body"][k]
        got = self.problems(rec)
        self.assertEqual(len(got), 3, got)
        for k in ("criticality", "pii_class", "sink"):
            self.assertEqual(len([g for g in got if k in g]), 1, k)

    def test_a_revise_record_must_hold_the_whole_element(self):
        rec = self.record("DE.01", "revise")
        del rec["body"]["encryption_in_transit_required"]
        got = self.problems(rec)
        self.assertEqual(len(got), 1, got)
        self.assertIn("DE.01", got[0])
        self.assertIn("encryption_in_transit_required", got[0])

    def test_an_enum_value_and_a_type_are_checked(self):
        got = self.problems(self.record(criticality="urgent", encryption_at_rest_required="yes"))
        self.assertEqual(len(got), 2, got)
        self.assertTrue(any("criticality" in g and "urgent" in g for g in got))
        self.assertTrue(any("encryption_at_rest_required" in g for g in got))

    def test_a_nested_field_names_its_path(self):
        got = self.problems(self.record(payload_shape={"name": "X", "fields": [{"name": "a"}]}))
        self.assertEqual(len(got), 1, got)
        self.assertIn("payload_shape/fields/0", got[0])
        self.assertIn("type", got[0])

    def test_an_id_with_one_digit_breaks_the_schema_pattern(self):
        got = self.problems(self.record("DE.6"))
        self.assertEqual(len(got), 1, got)
        self.assertIn("DE.6", got[0])
        self.assertIn("id", got[0])

    def test_fields_the_schema_does_not_know_are_ignored_as_zod_ignores_them(self):
        rec = self.record(design_calls=["x"], flow_classification="batch", data_element_assignment={"store": "S"},
                          before={"name": "old"}, id="DE.06", context_node="n")
        self.assertEqual(self.problems(rec), [])

    def test_notes_may_be_an_object_because_the_merge_encodes_it(self):
        self.assertEqual(self.problems(self.record(notes={"use_cases": ["2"], "store": "Postgres"})), [])

    def test_a_retire_record_needs_no_body(self):
        self.assertEqual(self.problems({"id": "DE.06", "action": "retire", "kind": "data_flow", "up": ["CR-1"]}), [])

    def test_an_external_needs_a_name_because_the_merge_reads_it(self):
        ok = {"id": "EXT.23", "action": "add", "kind": "external", "up": ["CR-1"], "body": {"name": "Billing system"}}
        self.assertEqual(self.problems(ok), [])
        got = self.problems({**ok, "body": {"context_node": "n"}})
        self.assertEqual(len(got), 1, got)
        self.assertIn("EXT.23", got[0])
        self.assertIn("name", got[0])

    def test_a_stage_effect_record_gets_only_the_shape_check(self):
        eff = {"id": "EFF.data-flows.CR-51", "action": "add", "kind": "stage_effect", "up": ["CR-51"], "body": {"effect": "none"}}
        self.assertEqual(self.problems(eff), [])
        self.assertTrue(self.problems({**eff, "up": []}))

    def test_an_id_of_another_stage_is_refused(self):
        got = self.problems({"id": "FR-0001", "action": "add", "up": ["CR-1"], "body": {}})
        self.assertEqual(len(got), 1, got)
        self.assertIn("FR-0001", got[0])

    def test_every_bad_record_is_reported_in_one_run(self):
        a, b = self.record(criticality="urgent"), self.record("DE.07", sink=5)
        self.assertEqual(len(self.problems(a, b)), 2)


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class DrawTests(ContractCase):
    def draw(self, copy, name="data-flows-20261115T120000Z.openflow.json", *extra):
        out = os.path.join(self.tmp, name)
        r = subprocess.run([sys.executable, "-B", SCRIPT, "draw", "--copy", copy, "--out", out, *extra],
                           capture_output=True, text=True)
        return r.returncode, out, r.stdout, r.stderr

    def test_draw_writes_a_file_carrying_the_hash_of_the_copy(self):
        sys.path.insert(0, os.path.join(CHANGE, "scripts"))
        import stage_contract as SC
        copy = self.p.copy()
        rc, out, stdout, stderr = self.draw(copy, "data-flows-20261115T120001Z.openflow.json", "--spec", self.p.spec_path)
        self.assertEqual(rc, 0, stdout + stderr)
        doc = load(out)
        self.assertEqual(doc["source_sha256"], SC.copy_sha256(copy))
        self.assertEqual(len(doc["pages"]), 1)
        nodes = doc["pages"][0]["nodes"]
        labels = " ".join(n["content"].get("label", "") for n in nodes)
        for text in ("P.1 Gateway", "EXT.01 Owner", "EXT.02 Mail system"):
            self.assertIn(text, labels)

    def test_draw_works_without_the_spec(self):
        rc, out, stdout, stderr = self.draw(self.p.copy(), "data-flows-20261115T120002Z.openflow.json")
        self.assertEqual(rc, 0, stdout + stderr)
        self.assertEqual(len(load(out)["pages"]), 1)

    def test_draw_never_overwrites(self):
        copy = self.p.copy()
        self.assertEqual(self.draw(copy, "data-flows-20261115T120003Z.openflow.json")[0], 0)
        rc, _, _, stderr = self.draw(copy, "data-flows-20261115T120003Z.openflow.json")
        self.assertEqual(rc, 2)
        self.assertIn("refusing to overwrite", stderr)


class ApplyCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        sys.path.insert(0, os.path.join(CHANGE, "scripts"))
        from test_change import Fixture, CR_ID
        import links as L
        f = Fixture(self.tmp)
        self.manifest = os.path.join(self.tmp, "change-links-fix-20261114T000000Z.json")
        dump(self.manifest, f.manifest)
        self.plans = self.tmp  # deltas are found under the manifest root
        dump(os.path.join(self.plans, f"change-request-{CR_ID}-20261114T000000Z.json"), f.cr)
        f.write_delta("context-diagram", [f.chain_record("context-diagram")])  # data flows waits for its upstream stage
        self.cr = CR_ID
        self.body = {k: v for k, v in entry_of(NEXT).items() if k != "id"}

    def apply(self, records, cr=None):
        path = os.path.join(self.tmp, "records.json")
        dump(path, records)
        r = subprocess.run([sys.executable, "-B", SCRIPT, "apply", "--manifest", self.manifest, "--cr", cr or self.cr,
                            "--records", path, "--out-dir", self.plans], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def deltas(self):
        return [n for n in os.listdir(self.plans) if n.startswith("change-delta-data-flows-")]

    def test_a_good_record_writes_the_delta(self):
        rec = {"id": "DE.06", "action": "add", "kind": "data_flow", "up": ["EXT.02", self.cr], "body": self.body}
        rc, out, err = self.apply([rec])
        self.assertEqual(rc, 0, out + err)
        (name,) = self.deltas()
        self.assertTrue(name.startswith(f"change-delta-data-flows-{self.cr}-"))
        delta = load(os.path.join(self.plans, name))
        self.assertEqual([r["id"] for r in delta["records"]], ["DE.06"])

    def test_a_record_with_a_missing_field_exits_1_names_it_and_writes_nothing(self):
        body = dict(self.body)
        del body["payload_shape"]
        rc, out, err = self.apply([{"id": "DE.06", "action": "add", "kind": "data_flow", "up": [self.cr], "body": body}])
        self.assertEqual(rc, 1)
        self.assertIn("DE.06", out)
        self.assertIn("payload_shape", out)
        self.assertEqual(self.deltas(), [])

    def test_a_missing_change_request_exits_2(self):
        rc, out, err = self.apply([{"id": "DE.06", "action": "add", "up": ["CR-9"], "body": self.body}], cr="CR-9")
        self.assertEqual(rc, 2)
        self.assertEqual(self.deltas(), [])


# W2-F4: the default output path.

class OutputPathTests(ContractCase):
    def test_a_build_with_no_output_path_writes_a_path_that_passes_rule_df_r02(self):
        folder = self.p.copy()
        report = os.path.join(self.tmp, "r02-report.json")
        subprocess.run([sys.executable, "-B", SCRIPT, "check", "--copy", folder, "--report", report, "--spec", self.p.spec_path],
                       capture_output=True, text=True)
        rule = next(r for r in load(report)["rules"] if r["rule_id"] == "DF.R02")
        self.assertEqual((rule["status"], rule["evidence"]), ("pass", []))


# LT-4: the level 0 drawing, on the converter that ships in diagram_adapters and on the OpenFlowKit tool.

sys.path.insert(0, os.path.join(CHANGE, "scripts"))
import diagram_adapters as ADAPTERS  # noqa: E402
import diagram_geometry as GEOMETRY  # noqa: E402

NPX = shutil.which("npx")

def example_spec():
    for root, _, files in os.walk(os.path.join(SKILL, "examples")):
        if "data-flows-spec.json" in files:
            return os.path.join(root, "data-flows-spec.json")


def build_level0(root, spec_path):
    out = os.path.join(root, "built-" + str(abs(hash(spec_path))))
    rc, so, se = run(SCRIPT, "build", "--spec", spec_path, "--out", out)
    assert rc in (0, 1), (rc, so, se)
    return os.path.join(out, "ofk", "level0.ofk")


def openflowkit(*args):
    return subprocess.run([NPX, "-y", "openflowkit", *args], capture_output=True, text=True, timeout=300)


def real_scene(dsl_path, root):
    out = os.path.join(root, os.path.basename(os.path.dirname(os.path.dirname(dsl_path))) + ".openflow.json")
    done = openflowkit("convert", dsl_path, "-o", out)
    assert done.returncode == 0, done.stdout + done.stderr
    return load(out)


class LevelZeroDrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        dump(os.path.join(cls.tmp, "fixture-spec.json"), SPEC)
        cls.drawings = {"fixture": build_level0(cls.tmp, os.path.join(cls.tmp, "fixture-spec.json"))}
        if example_spec():
            cls.drawings["example"] = build_level0(cls.tmp, example_spec())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def dsl(self, name):
        with open(self.drawings[name]) as f:
            return f.read()

    def built_in_scene(self, name):
        return ADAPTERS.scene_from_graphs([("Level 0", ADAPTERS.parse_dsl(self.dsl(name)))], "level 0")

    def test_the_level_0_dsl_pins_every_process_external_and_store(self):
        for name in self.drawings:
            lines = [l.strip() for l in self.dsl(name).splitlines() if re.match(r"\s*\w+ = \"", l) and not l.strip().startswith("group")]
            with self.subTest(name):
                self.assertGreater(len(lines), 3)
                self.assertEqual([l for l in lines if "pin:" not in l], [])

    def test_the_level_0_dsl_names_both_port_sides_of_every_edge(self):
        for name in self.drawings:
            edges = [l for l in self.dsl(name).splitlines() if re.search(r"\s<?->\s", l)]
            with self.subTest(name):
                self.assertGreater(len(edges), 3)
                self.assertEqual([l for l in edges if not re.search(r"\[[^\]]*from:\s*\w+[^\]]*to:\s*\w+[^\]]*\]\s*$", l)], [])

    def test_the_built_in_converter_draws_level_0_with_no_overlap_and_inside_the_canvas(self):
        for name in self.drawings:
            with self.subTest(name):
                self.assertEqual(GEOMETRY.check_geometry(self.built_in_scene(name)), [])

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_openflowkit_validate_prints_no_diagnostic_and_no_loss_for_level_0(self):
        for name, path in self.drawings.items():
            done = openflowkit("validate", path, "--json")
            with self.subTest(name):
                result = json.loads(done.stdout)
                self.assertEqual((done.returncode, result["diagnostics"], result["losses"]), (0, [], []))

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_the_openflowkit_scene_of_level_0_has_no_overlap_and_stays_inside_the_canvas(self):
        for name, path in self.drawings.items():
            with self.subTest(name):
                self.assertEqual(GEOMETRY.check_geometry(real_scene(path, self.tmp)), [])

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_every_arrow_of_the_openflowkit_scene_leaves_and_enters_on_a_named_side(self):
        for name, path in self.drawings.items():
            loose = [c["id"] for c in real_scene(path, self.tmp)["pages"][0]["connectors"]
                     if not all(end["portId"] or (end["anchor"] or {}).get("side") for end in (c["source"], c["target"]))]
            with self.subTest(name):
                self.assertEqual(loose, [])


# LT-4: the drawing check. check --copy --drawing <scene> adds the stage rule DF.DRAW.

STORE_SPEC_DRAWING = {"stores": [{"id": "st_pg", "name": "Postgres"}],
                      "store_edges": [{"from": "P.1", "to": "st_pg", "label": "reads", "dir": "both"}]}


class DrawingCheckTests(ContractCase):
    def drawn(self, spec_path, viewer="none"):
        folder = self.p.copy()
        self.p.n += 1
        scene_path = os.path.join(self.tmp, f"draw-{self.p.n}", "data-flows-20261204T000000Z.openflow.json")
        os.makedirs(os.path.dirname(scene_path))
        rc, out, err = run(SCRIPT, "draw", "--copy", folder, "--spec", spec_path, "--viewer", viewer, "--out", scene_path)
        self.assertEqual(rc, 0, out + err)
        return folder, scene_path, load(scene_path)

    def draw_rule(self, folder, scene, spec_path):
        self.p.n += 1
        scene_path = os.path.join(self.tmp, f"scene-{self.p.n}.json")
        dump(scene_path, scene)
        report = os.path.join(self.tmp, f"draw-report-{self.p.n}.json")
        r = subprocess.run([sys.executable, "-B", SCRIPT, "check", "--copy", folder, "--report", report, "--spec", spec_path,
                            "--drawing", scene_path], capture_output=True, text=True)
        self.assertTrue(os.path.exists(report), r.stdout + r.stderr)
        return next((x for x in load(report)["rules"] if x["rule_id"] == "DF.DRAW"), None)

    def store_spec(self):
        return self.p.spec(lambda s: s.update(drawing=STORE_SPEC_DRAWING))

    @staticmethod
    def node(scene, label_start):
        return next(n for n in scene["pages"][0]["nodes"] if n["content"].get("label", "").startswith(label_start))

    def test_the_mermaid_file_of_level_0_holds_the_flow_ids_alone_on_every_arrow_label(self):
        _, scene_path, _ = self.drawn(self.p.spec_path, viewer="mermaid")
        with open(scene_path[:-len(".openflow.json")] + ".mmd") as f:
            text = f.read()
        labels = re.findall(r'-->\|"([^"]*)"\|', text)
        self.assertGreater(len(labels), 3)
        self.assertEqual([l for l in labels if "[from:" in l or "#quot;" in l or '"' in l], [])
        self.assertIn("DE 01", labels)

    def test_the_drawing_of_a_built_copy_passes_the_drawing_rule(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual((rule["status"], rule["class"], rule["evidence"]), ("pass", "stage", []))

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_the_openflowkit_drawing_of_a_built_copy_passes_the_drawing_rule(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec, viewer="openflowkit")
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual((rule["status"], rule["evidence"]), ("pass", []))

    def test_a_process_drawn_as_a_rectangle_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "P.2")["content"]["shape"] = "rectangle"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("P.2" in e for e in rule["evidence"]), rule["evidence"])

    def test_an_external_drawn_as_an_ellipse_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "EXT.01")["content"]["shape"] = "ellipse"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("EXT.01" in e for e in rule["evidence"]), rule["evidence"])

    def test_a_data_store_that_is_not_a_cylinder_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "Postgres")["content"]["shape"] = "rectangle"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("Postgres" in e for e in rule["evidence"]), rule["evidence"])

    def test_a_declared_data_store_missing_from_the_drawing_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        gone = self.node(scene, "Postgres")["id"]
        scene["pages"][0]["nodes"] = [n for n in scene["pages"][0]["nodes"] if n["id"] != gone]
        scene["pages"][0]["connectors"] = [c for c in scene["pages"][0]["connectors"] if gone not in (c["source"]["nodeId"], c["target"]["nodeId"])]
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("Postgres" in e for e in rule["evidence"]), rule["evidence"])

    def test_an_external_with_no_arrow_fails_and_names_it(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        orphan = self.node(scene, "EXT.02")["id"]
        scene["pages"][0]["connectors"] = [c for c in scene["pages"][0]["connectors"] if orphan not in (c["source"]["nodeId"], c["target"]["nodeId"])]
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("EXT.02" in e for e in rule["evidence"]), rule["evidence"])

    def test_an_arrow_labelled_with_prose_fails_and_names_the_arrow(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        arrow = next(c for c in scene["pages"][0]["connectors"] if c["labels"] and c["labels"][0]["text"].startswith("DE "))
        arrow["labels"][0]["text"] = "The gateway hands the validated goal rows to the agent so that it can write the next draft for the owner"
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any(arrow["id"] in e for e in rule["evidence"]), rule["evidence"])

    def test_two_nodes_of_one_group_that_overlap_fail_and_name_both(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        one, two = self.node(scene, "P.1"), self.node(scene, "P.2")
        two["transform"]["translation"] = dict(one["transform"]["translation"])
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any(one["id"] in e and two["id"] in e for e in rule["evidence"]), rule["evidence"])

    def test_two_arrows_whose_labels_sit_on_each_other_fail_and_name_both(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        arrow = next(c for c in scene["pages"][0]["connectors"] if c["labels"])
        twin = json.loads(json.dumps(arrow))
        twin["id"] = "twin-of-" + arrow["id"]
        scene["pages"][0]["connectors"].append(twin)
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any(arrow["id"] in e and twin["id"] in e for e in rule["evidence"]), rule["evidence"])

    def test_a_process_label_wider_than_its_shape_fails_and_names_the_process(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "P.2")["size"]["width"] = 40
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("P.2" in e for e in rule["evidence"]), rule["evidence"])

    def test_a_data_store_label_wider_than_its_shape_fails_and_names_the_store(self):
        spec = self.store_spec()
        folder, _, scene = self.drawn(spec)
        self.node(scene, "Postgres")["size"]["width"] = 30
        rule = self.draw_rule(folder, scene, spec)
        self.assertEqual(rule["status"], "fail")
        self.assertTrue(any("Postgres" in e for e in rule["evidence"]), rule["evidence"])


# LT-4, second round: the level 0 drawing of a dense system. The fixture holds 6 processes, 8 externals, 2 stores and 25 arrows
# that carry 87 flows, with one process name of 76 characters and one group, Agents, whose three members all call P.5.

def dense_spec():
    groups = {"P.2": "Agents", "P.3": "Agents", "P.4": "Agents"}
    names = {"P.1": "Gateway", "P.2": "Planner Agent", "P.3": "Writer Agent", "P.4": "Review Agent", "P.5": "Model proxy",
             "P.6": "Nightly scheduler that wakes every tenant job in order and records its result"}
    externals = [("EXT.01", "Owner", "person"), ("EXT.02", "Approver", "person"), ("EXT.03", "Operator", "person"),
                 ("EXT.04", "Mail system", None), ("EXT.05", "Billing service", None), ("EXT.06", "Calendar service", None),
                 ("EXT.07", "Search index and the public web pages that it keeps up to date", None), ("EXT.08", "Chat service", None)]
    pairs = [("EXT.02", "P.1"), ("P.1", "EXT.02"), ("EXT.03", "P.1"), ("P.1", "EXT.03"), ("P.1", "P.3"), ("P.3", "P.1"),
             ("P.1", "P.4"), ("P.4", "P.1"), ("P.2", "P.5"), ("P.3", "P.5"), ("P.4", "P.5"), ("P.5", "EXT.07"), ("EXT.07", "P.2"),
             ("P.6", "P.1"), ("P.1", "EXT.04"), ("P.1", "EXT.05"), ("EXT.05", "P.1"), ("P.6", "EXT.06"), ("EXT.06", "P.6"),
             ("EXT.08", "P.1")]
    flows = [dict(f) for f in SPEC["flows"][:4]]
    for n, (source, sink) in enumerate(pairs, 5):
        flows.append(flow(n, f"Flow {n}", source, sink, "background_async", ["1"]))
    repeats = [("EXT.01", "P.1"), ("P.1", "EXT.01")] + pairs[:6] + [("P.6", "P.1")]
    for n, (source, sink) in enumerate(repeats * 7, len(flows) + 1):
        flows.append(flow(n, f"Flow {n}", source, sink, "background_async", ["1"]))
    drawing = {"stores": [{"id": "st_main", "name": "Main database"}, {"id": "st_files", "name": "File storage"}],
               "store_edges": [{"from": "P.1", "to": "st_main", "label": "every row", "dir": "both"},
                               {"from": "P.1", "to": "st_files", "label": "files", "dir": "both"},
                               {"from": "st_main", "to": "P.5", "label": "keys"}],
               "fan_in": [{"group": "Agents", "to": "P.5", "label": "every worker job start"}]}
    return {**SPEC, "flows": flows, "drawing": drawing,
            "processes": [{"id": k, "name": v, **({"group": groups[k]} if k in groups else {})} for k, v in names.items()],
            "externals": [{"id": i, "name": n, **({"kind": k} if k else {})} for i, n, k in externals]}


def drawn_level0(root, name, spec, viewer):
    """Build spec, make a copy folder of it as merge.py does, and run draw. Returns the built doc, the scene file, the scene, the copy folder and the spec file."""
    work = os.path.join(root, f"{name}-{viewer}")
    spec_path = os.path.join(work, "spec.json")
    dump(spec_path, spec)
    rc, out, err = run(SCRIPT, "build", "--spec", spec_path, "--out", os.path.join(work, "built"))
    assert rc == 0 and "VERDICT PASS" in out, (rc, out, err)
    doc = load(os.path.join(work, "built", "data-flows-v1.json"))
    folder = os.path.join(work, "copy")
    dump(os.path.join(folder, COPY_NAME), doc)
    dump(os.path.join(folder, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "change_records": []})
    scene_path = os.path.join(work, "data-flows-20261204T000000Z.openflow.json")
    rc, out, err = run(SCRIPT, "draw", "--copy", folder, "--spec", spec_path, "--viewer", viewer, "--out", scene_path)
    assert rc == 0, (out, err)
    return types.SimpleNamespace(doc=doc, path=scene_path, scene=load(scene_path), folder=folder, spec=spec_path)


def svg_of_scene(scene_path):
    """The SVG that the OpenFlowKit tool exports from the scene file that draw wrote."""
    done = openflowkit("op", "export", "--doc", scene_path, "--args", '{"format":"svg"}')
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)["output"]["files"][0]["text"]


def svg_label_boxes(svg):
    """{connector id: (x, y, width, height)} of the box that the tool draws behind each arrow label."""
    boxes = {}
    for m in re.finditer(r'<g data-connector-id="([^"]+)">(.*?)</g>', svg, re.S):
        box = re.search(r'<path[^>]*/><rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="([\d.]+)"', m.group(2))
        if box:
            boxes[m.group(1).replace("&gt;", ">")] = tuple(float(v) for v in box.groups())
    return boxes


def de_numbers(text):
    """The DE numbers that an arrow label names, with a-b and `a to b` read as runs. Returns a set of ints."""
    found = set()
    for first, last in re.findall(r"(\d+)\s*(?:-|to)\s*(\d+)", text):
        found.update(range(int(first), int(last) + 1))
    return found | {int(n) for n in re.findall(r"\d+", re.sub(r"(\d+)\s*(?:-|to)\s*(\d+)", "", text))}


LABEL_PX = 7  # Inter at 14 px, weight 600, is 7.5 px a character or more, so 7 is a floor that a correct drawing clears


class LevelZeroReadableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.drawings = {}
        for viewer in ("none", "openflowkit") if NPX else ("none",):
            for name, spec in (("fixture", SPEC), ("dense", dense_spec())):
                cls.drawings[(name, viewer)] = drawn_level0(cls.tmp, name, spec, viewer)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    @staticmethod
    def labels(scene):
        return {n["id"]: n["content"].get("label", "") for n in scene["pages"][0]["nodes"]}

    def test_every_ellipse_and_cylinder_is_wide_enough_for_its_label(self):
        for key, drawn in self.drawings.items():
            narrow = [n["content"]["label"] for n in drawn.scene["pages"][0]["nodes"]
                      if n["content"].get("shape") in ("ellipse", "cylinder") and n["size"]["width"] < LABEL_PX * len(n["content"]["label"])]
            with self.subTest(key):
                self.assertEqual(narrow, [])

    @unittest.skipUnless(NPX, "npx is not on the path, so the OpenFlowKit tool cannot run")
    def test_no_two_arrow_labels_overlap_in_the_openflowkit_export(self):
        for key, drawn in self.drawings.items():
            if key[1] != "openflowkit":
                continue
            boxes = sorted(svg_label_boxes(svg_of_scene(drawn.path)).items())
            hits = [(a, b) for i, (a, (x1, y1, w1, h1)) in enumerate(boxes) for b, (x2, y2, w2, h2) in boxes[i + 1:]
                    if x1 < x2 + w2 and x2 < x1 + w1 and y1 < y2 + h2 and y2 < y1 + h1]
            with self.subTest(key):
                self.assertEqual(hits, [])

    def test_the_drawing_rule_passes_on_a_drawing_the_builder_laid_out(self):
        for key, drawn in self.drawings.items():
            report = os.path.join(self.tmp, f"report-{key[0]}-{key[1]}.json")
            run(SCRIPT, "check", "--copy", drawn.folder, "--spec", drawn.spec, "--drawing", drawn.path, "--report", report)
            rule = next(r for r in load(report)["rules"] if r["rule_id"] == "DF.DRAW")
            with self.subTest(key):
                self.assertEqual((rule["status"], rule["evidence"]), ("pass", []))


if __name__ == "__main__":
    unittest.main()
