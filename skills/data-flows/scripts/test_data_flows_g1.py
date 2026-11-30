"""Tests for the G-1 rules of data_flows.py, the DF.R01 to DF.R46 rows. Run: python3 test_data_flows_g1.py

The fixture is written in c1v shape: a data_flows.v1 file with only the keys of the generated schema, and a
data_flows.runtime-envelope.v1 file that holds the classification map. Every G-1 rule passes on it. Each rule has one
test that breaks the fixture in the one way the rule forbids. The tests read no file outside this repository.
"""
import copy
import hashlib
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
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(CHANGE, "scripts"))
import data_flows as DF  # noqa: E402
import stage_contract as SC  # noqa: E402

# Every rule written, with its class. The guide_row of a rule is its ID.
RULES = {
    "DF.R01": "stage",
    "DF.R02": "stage",
    "DF.R03": "stage",
    "DF.R04": "stage",
    "DF.R06": "stage",
    "DF.R07": "stage",
    "DF.R08": "stage",
    "DF.R09": "record",
    "DF.R10": "record",
    "DF.R11": "record",
    "DF.R12": "record",
    "DF.R14": "record",
    "DF.R15": "record",
    "DF.R16": "record",
    "DF.R17": "record",
    "DF.R18": "record",
    "DF.R19": "record",
    "DF.R20": "record",
    "DF.R21": "record",
    "DF.R25": "record",
    "DF.R26": "record",
    "DF.R27": "record",
    "DF.R28": "record",
    "DF.R29": "record",
    "DF.R30": "record",
    "DF.R32": "record",
    "DF.R33": "stage",
    "DF.R35": "record",
    "DF.R36": "stage",
    "DF.R37": "stage",
    "DF.R38": "stage",
    "DF.R39": "record",
    "DF.R40": "stage",
}
# The rules that read the runtime envelope. Without that file they are not_run.
ENVELOPE_RULES = ["DF.R25", "DF.R26", "DF.R27", "DF.R28", "DF.R29", "DF.R30", "DF.R32", "DF.R33", "DF.R35",
                  "DF.R38", "DF.R39", "DF.R40"]
FLOWS_NAME = "data-flows-v1-20261115T000000Z.json"
ENV_NAME = "data-flows-runtime-envelope-20261115T000000Z.json"
CANON_PATH = "system-design/module-1/data_flows.v1.json"
KEY = "data_flows[{}].classification"


def fields_a():
    return [{"name": "text", "type": "string", "optional": False}, {"name": "project_id", "type": "ref<projects>", "optional": False}]


def entry(n, name, payload, fields, **more):
    return {"id": f"DE.{n:02d}", "name": name, "description": f"{name} moves across this edge.", "source": "FOUNDERS",
            "sink": "SpecGen.FromIdea.Intake", "payload_shape": {"name": payload, "fields": fields},
            "criticality": "high", "encryption_at_rest_required": True, "encryption_in_transit_required": True,
            "pii_class": "indirect", **more}


def clean_doc():
    e1 = entry(1, "Founder idea prompt", "OneSentenceIdea", fields_a(), notes="A plain note.")
    e1["payload_shape"]["format_hint"] = "json"
    e2 = entry(2, "Draft spec", "DraftSpec", [{"name": "body", "type": "json", "optional": False},
                                              {"name": "attachment", "type": "binary", "optional": True},
                                              {"name": "score", "type": "number"}], criticality="low", pii_class="none")
    e3 = entry(3, "Idea resubmitted", "OneSentenceIdea", fields_a())
    return {"_schema": "module-1.phase-2-5-data-flows.v1", "_output_path": CANON_PATH,
            "_upstream_refs": {"scope_tree": "system-design/module-1/scope_tree.json",
                               "context_diagram": "system-design/module-1/context_diagram.json"},
            "produced_at": "2026-04-24T12:00:00-04:00", "produced_by": "c1v-m3-ffbd-n2-fmea-early@wave-2-early/m1-data-flows",
            "system_name": "c1v", "entries": [e1, e2, e3], "coverage_notes": ["3 flows."]}


def decision(value, confidence=0.9, status="ready", rule="some_rule", grounding="final"):
    return {"value": value, "confidence": confidence, "status": status, "matched_rule_id": rule, "grounding": grounding}


def clean_env():
    fc = {KEY.format("system_auth_flow"): decision("DF.AUTH.STANDARD", rule="auth_standard"),
          KEY.format("system_telemetry_flow"): decision("DF.TELEMETRY.OTEL", rule="telemetry_default", grounding="estimate"),
          KEY.format("system_payment_flow"): decision("DF.PAY.PCI_SCOPE", 0.97, rule="payment_pci"),
          KEY.format("invoices"): decision("DF.PAY.PCI_SCOPE", 0.97, rule="payment_pci"),
          KEY.format("blog_post"): decision("DF.CONTENT.STANDARD", rule="content_standard"),
          KEY.format("goals"): decision("DF.STANDARD.GENERAL", rule="standard_default"),
          KEY.format("profile_email"): decision(None, 0.7, "needs_user_input", None, "estimate")}
    return {"_schema": "data_flows.runtime-envelope.v1", "_output_path": "runtime://project/1/data_flows.v1.json",
            "nfr_engine_contract_version": "v1", "payload": {"flow_classifications": fc}}


def dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.n = 0

    def copy_folder(self, doc=None, env="clean", changed=()):
        """A copy folder as merge.py writes it. env is an envelope document, 'clean' for the fixture, or None for no file."""
        self.n += 1
        folder = os.path.join(self.tmp, f"copy-{self.n}")
        dump(os.path.join(folder, FLOWS_NAME), clean_doc() if doc is None else doc)
        if env == "clean":
            env = clean_env()
        if env is not None:
            dump(os.path.join(folder, ENV_NAME), env)
        dump(os.path.join(folder, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "change_records": list(changed)})
        return folder

    def run_check(self, doc=None, env="clean", changed=()):
        folder = self.copy_folder(doc, env, changed)
        report = SC.Report("data-flows", DF.__file__, folder)
        DF.contract_check(types.SimpleNamespace(docs=SC.copy_docs(folder), spec=None, upstream={}, copy=folder), report)
        return {r["rule_id"]: r for r in report.rules}, report

    def run_mutation(self, mutate, env_mutate=None, changed=()):
        doc, env = clean_doc(), clean_env()
        if mutate:
            mutate(doc)
        if env_mutate:
            env_mutate(env)
        return self.run_check(doc, env, changed)[0]


def g1(rules):
    return {k: v for k, v in rules.items() if re.match(r"^DF\.R\d\d", k)}


def family(rules, rid):
    return [r for k, r in rules.items() if k == rid or k.startswith(rid + ".")]


def failed(rules, rid):
    return [r for r in family(rules, rid) if r["status"] == "fail"]


def fc_of(env):
    return env["payload"]["flow_classifications"]


class CleanFixtureTests(Base):
    def test_every_g1_rule_passes_on_the_c1v_shape_fixture(self):
        rules, _ = self.run_check()
        bad = {k: v["evidence"] for k, v in g1(rules).items() if v["status"] != "pass"}
        self.assertEqual(bad, {})
        self.assertEqual([k for k, v in g1(rules).items() if v.get("not_run")], [])

    def test_each_rule_is_reported_under_its_row_id_class_and_guide_row(self):
        rules, _ = self.run_check()
        for rid, cls in RULES.items():
            with self.subTest(rid):
                self.assertEqual(rules[rid]["class"], cls if cls == "stage" else "record")
                self.assertEqual(rules[rid]["guide_row"], rid)
                if cls == "record":
                    self.assertEqual(rules[rid + ".baseline"]["class"], "stage")
                    self.assertEqual(rules[rid + ".baseline"]["guide_row"], rid)

    def test_no_rule_is_written_for_the_rows_that_cannot_be_checked(self):
        rules, _ = self.run_check()
        for rid in ("DF.R05", "DF.R13", "DF.R22", "DF.R23", "DF.R24", "DF.R31", "DF.R34", "DF.R41", "DF.R42", "DF.R43", "DF.R44", "DF.R45", "DF.R46"):
            self.assertEqual(family(rules, rid), [], rid)

    def test_the_older_rules_keep_their_ids(self):
        rules, _ = self.run_check()
        for rid in ("DF.D1", "DF.D3", "DF.D3.root", "DF.D5", "DF.D6", "DF.D13", "DF.S1", "DF.S1.root"):
            self.assertIn(rid, rules)

    def test_the_report_names_the_two_pinned_engine_files_and_the_schema(self):
        _, report = self.run_check()
        by_path = {s["path"]: s for s in report.sources}
        for name in ("m1-data-flows.json", "m1-flow-classes.json"):
            path = "skills/data-flows/references/" + name
            with open(os.path.join(SKILL, "references", name), "rb") as f:
                want = hashlib.sha256(f.read()).hexdigest()
            self.assertEqual(by_path[path], {"path": path, "commit": "cfa37cd7", "sha256": want})
        self.assertIn(DF.SCHEMA_SOURCE, by_path)


# Rule id -> (mutation of the data file, mutation of the envelope). Each breaks the fixture in the one way the rule forbids.
def entry0(fn):
    return lambda d: fn(d["entries"][0])


def decision_of(token, fn):
    return lambda e: fn(fc_of(e)[KEY.format(token)])


MUTATIONS = {
    "DF.R01": (lambda d: d.update(_schema="module-1.phase-2-5-data-flows.v2"), None),
    "DF.R02": (lambda d: d.update(_output_path="plans/system-design/data-flows-v1-2026-11-12.json"), None),
    "DF.R03": (lambda d: d["_upstream_refs"].update(scope_tree="pending M3"), None),
    "DF.R04": (lambda d: d.update(produced_at="12 November 2026"), None),
    "DF.R06": (lambda d: d.update(system_name=7), None),
    "DF.R07": (lambda d: d.update(entries=[]), None),
    "DF.R08": (lambda d: d.update(coverage_notes=["fine", 3]), None),
    "DF.R09": (lambda d: d["entries"][1].update(id="DE.2"), None),
    "DF.R10": (entry0(lambda e: e.update(name="")), None),
    "DF.R11": (entry0(lambda e: e.update(description="First line.\nSecond line.")), None),
    "DF.R12": (entry0(lambda e: e.update(sink=None)), None),
    "DF.R14": (lambda d: d["entries"][2]["payload_shape"].update(fields=[{"name": "other", "type": "json"}]), None),
    "DF.R15": (entry0(lambda e: e["payload_shape"].update(fields=[{"name": "text"}])), None),
    "DF.R16": (entry0(lambda e: e["payload_shape"]["fields"][0].update(type="timestamp")), None),
    "DF.R17": (entry0(lambda e: e["payload_shape"].update(format_hint=5)), None),
    "DF.R18": (entry0(lambda e: e.update(criticality="urgent")), None),
    "DF.R19": (entry0(lambda e: e.update(encryption_in_transit_required="yes")), None),
    "DF.R20": (entry0(lambda e: e.update(pii_class="secret")), None),
    "DF.R21": (entry0(lambda e: e.update(notes=["not", "a", "string"])), None),
    "DF.R25": (None, decision_of("system_auth_flow", lambda x: x.update(value="DF.AUTH.WEIRD"))),
    "DF.R26": (None, decision_of("system_payment_flow", lambda x: x.update(value="DF.PAY.PROVIDER_DELEGATED"))),
    "DF.R27": (None, decision_of("system_telemetry_flow", lambda x: x.update(value="DF.TELEMETRY.WEIRD"))),
    "DF.R28": (None, decision_of("blog_post", lambda x: x.update(value="DF.CONTENT.WEIRD"))),
    "DF.R29": (None, decision_of("goals", lambda x: x.update(value="DF.STANDARD.WEIRD"))),
    "DF.R30": (None, decision_of("goals", lambda x: x.update(value="background_async"))),
    "DF.R32": (None, decision_of("goals", lambda x: x.update(confidence=0.5))),
    "DF.R33": (None, lambda e: fc_of(e).pop(KEY.format("system_telemetry_flow"))),
    "DF.R35": (None, lambda e: fc_of(e).update({KEY.format("Goals Table"): decision("DF.STANDARD.GENERAL")})),
    "DF.R36": (entry0(lambda e: e.update(criticality="urgent")), None),
    "DF.R37": (lambda d: d["_upstream_refs"].update(context_diagram=""), None),
    "DF.R38": (None, lambda e: fc_of(e).update({"DE.01": decision("DF.STANDARD.GENERAL")})),
    "DF.R39": (None, decision_of("goals", lambda x: x.pop("grounding"))),
    "DF.R40": (None, lambda e: e["payload"].update(flow_classifications={})),
}


class RuleTests(Base):
    def test_the_mutation_table_covers_every_rule(self):
        self.assertEqual(sorted(MUTATIONS), sorted(RULES))

    def test_each_rule_fails_when_the_fixture_breaks_the_one_way_it_forbids(self):
        for rid, (doc_edit, env_edit) in MUTATIONS.items():
            with self.subTest(rid):
                rules = self.run_mutation(doc_edit, env_edit)
                self.assertTrue(failed(rules, rid), f"{rid} did not fail")
                self.assertEqual([r["rule_id"] for r in failed(rules, rid) if r.get("not_run")], [], f"{rid} was not_run, not judged")

    def test_a_record_rule_fails_the_record_class_for_a_record_of_the_open_change(self):
        rules = self.run_mutation(entry0(lambda e: e.update(criticality="urgent")), changed=["DE.01"])
        self.assertEqual((rules["DF.R18"]["status"], rules["DF.R18"]["evidence"]), ("fail", ["DE.01"]))
        self.assertEqual(rules["DF.R18.baseline"]["status"], "pass")
        rules = self.run_mutation(entry0(lambda e: e.update(criticality="urgent")), changed=["DE.02"])
        self.assertEqual((rules["DF.R18"]["status"], rules["DF.R18.baseline"]["evidence"]), ("pass", ["DE.01"]))

    def test_a_decision_keyed_by_a_flow_id_is_a_record_failure_when_that_flow_changes(self):
        env_edit = lambda e: fc_of(e).update({"DE.07": decision("background_async")})  # noqa: E731
        rules = self.run_mutation(None, env_edit, changed=["DE.07"])
        self.assertEqual(rules["DF.R30"]["evidence"], ["DE.07"])

    def test_a_flow_with_a_bad_enum_value_breaks_its_own_row_and_the_schema_row_only(self):
        rules = self.run_mutation(entry0(lambda e: e.update(pii_class="secret")))
        self.assertEqual(sorted({k.split(".baseline")[0] for k in g1(rules) if rules[k]["status"] == "fail"}), ["DF.R20", "DF.R36"])

    def test_enum_rows_name_the_flow_that_breaks_them(self):
        rules = self.run_mutation(lambda d: d["entries"][1].update(criticality="urgent", pii_class="secret"))
        self.assertEqual(rules["DF.R18.baseline"]["evidence"], ["DE.02"])
        self.assertEqual(rules["DF.R20.baseline"]["evidence"], ["DE.02"])


class SchemaRowTests(Base):
    def test_r09_names_an_id_out_of_order_and_an_entry_that_is_not_an_object(self):
        def swap(d):
            d["entries"][0], d["entries"][1] = d["entries"][1], d["entries"][0]
        self.assertEqual(self.run_mutation(swap)["DF.R09.baseline"]["evidence"], ["DE.01"])
        rules = self.run_mutation(lambda d: d["entries"].append("not an object"))
        self.assertEqual(rules["DF.R09.baseline"]["evidence"], ["/entries/3"])

    def test_r09_accepts_a_gap_in_the_numbers_and_three_digits(self):
        def gap(d):
            d["entries"][2]["id"] = "DE.100"
        self.assertEqual(self.run_mutation(gap)["DF.R09"]["status"], "pass")

    def test_r14_names_every_flow_of_a_payload_name_with_two_shapes(self):
        rules = self.run_mutation(lambda d: d["entries"][2]["payload_shape"].update(fields=[]))
        self.assertEqual(rules["DF.R14.baseline"]["evidence"], ["DE.01", "DE.03"])

    def test_r14_treats_a_missing_optional_as_false(self):
        def edit(d):
            d["entries"][2]["payload_shape"]["fields"] = [{"name": "text", "type": "string"}, {"name": "project_id", "type": "ref<projects>"}]
        self.assertEqual(self.run_mutation(edit)["DF.R14"]["status"], "pass")

    def test_r16_takes_the_four_hints_and_ref(self):
        for t, ok in (("string", True), ("number", True), ("json", True), ("binary", True), ("ref<goals>", True),
                      ("ref<>", False), ("boolean", False), ("date", False), ("String", False)):
            with self.subTest(t):
                rules = self.run_mutation(entry0(lambda e, t=t: e["payload_shape"]["fields"][0].update(type=t)))
                self.assertEqual(rules["DF.R16.baseline"]["status"], "pass" if ok else "fail")

    def test_r04_takes_iso_8601_with_a_zone_or_none(self):
        for v, ok in (("2026-11-12T22:53:05+00:00", True), ("2026-11-12T22:53:05Z", True), ("2026-11-12T22:53:05.123Z", True),
                      ("2026-11-12T22:53", True), ("2026-11-12", False), ("2026-13-12T00:00:00Z", False), ("", False)):
            with self.subTest(v):
                self.assertEqual(self.run_mutation(lambda d, v=v: d.update(produced_at=v))["DF.R04"]["status"], "pass" if ok else "fail")

    def test_r02_takes_a_prefix_before_the_canonical_path(self):
        self.assertEqual(self.run_mutation(lambda d: d.update(_output_path="./" + CANON_PATH))["DF.R02"]["status"], "pass")
        self.assertEqual(self.run_mutation(lambda d: d.update(_output_path=CANON_PATH + ".bak"))["DF.R02"]["status"], "fail")

    def test_r03_wants_two_keys_that_are_paths_and_ignores_a_third(self):
        self.assertEqual(self.run_mutation(lambda d: d["_upstream_refs"].update(extra="a sentence"))["DF.R03"]["status"], "pass")
        self.assertEqual(self.run_mutation(lambda d: d["_upstream_refs"].pop("context_diagram"))["DF.R03"]["status"], "fail")
        sentence = "OpenFlowKit doc page-1, saved in plans/a.openflow.json"
        self.assertEqual(self.run_mutation(lambda d: d["_upstream_refs"].update(context_diagram=sentence))["DF.R03"]["status"], "fail")
        self.assertEqual(self.run_mutation(lambda d: d["_upstream_refs"].update(context_diagram="plans/a.openflow.json"))["DF.R03"]["status"], "pass")

    def test_r08_accepts_a_missing_list_because_the_schema_defaults_it(self):
        self.assertEqual(self.run_mutation(lambda d: d.pop("coverage_notes"))["DF.R08"]["status"], "pass")

    def test_r17_accepts_a_missing_hint(self):
        self.assertEqual(self.run_mutation(entry0(lambda e: e["payload_shape"].pop("format_hint")))["DF.R17.baseline"]["status"], "pass")

    def test_r21_accepts_a_string_that_holds_json_text(self):
        rules = self.run_mutation(entry0(lambda e: e.update(notes=json.dumps({"use_cases": [1], "store": "Postgres"}))))
        self.assertEqual(rules["DF.R21"]["status"], "pass")

    def test_unknown_keys_are_ignored_at_every_level_as_the_stage_contract_says(self):
        def extra(d):
            d.update(flow_classifications={}, processes={}, externals={}, data_element_assignments={})
            d["_upstream_refs"]["extra"] = "x"
            d["entries"][0].update(design_calls=["x"], before={})
            d["entries"][0]["payload_shape"]["extra"] = 1
            d["entries"][0]["payload_shape"]["fields"][0]["example"] = "x"
        rules = self.run_mutation(extra)
        self.assertEqual([k for k, r in g1(rules).items() if r["status"] == "fail"], [])
        self.assertEqual(failed(rules, "DF.S1"), [])

    def test_r36_pairs_with_s1_and_names_the_pointer(self):
        rules = self.run_mutation(entry0(lambda e: e.update(criticality="urgent")))
        self.assertEqual(rules["DF.R36"]["evidence"], ["/entries/0/criticality"])
        self.assertTrue(failed(rules, "DF.S1"))

    def test_r37_names_each_input_the_agent_takes_that_is_missing(self):
        def edit(d):
            d["produced_by"] = ""
            d["_upstream_refs"]["scope_tree"] = "pending M3"
        self.assertEqual(self.run_mutation(edit)["DF.R37"]["evidence"], ["/_upstream_refs/scope_tree", "/produced_by"])


class EnvelopeRowTests(Base):
    def test_without_the_envelope_every_envelope_rule_is_not_run_with_the_reason(self):
        rules, _ = self.run_check(env=None)
        for rid in ENVELOPE_RULES:
            with self.subTest(rid):
                bad = failed(rules, rid)
                self.assertEqual(len(bad), 1, bad)
                self.assertEqual((bad[0]["class"], bad[0]["status"], bad[0]["not_run"]), ("stage", "fail", True))
                self.assertEqual(bad[0]["evidence"], ["the copy holds no data_flows.runtime-envelope.v1 file"])
        for rid in set(RULES) - set(ENVELOPE_RULES):
            self.assertEqual(failed(rules, rid), [], rid)

    def test_a_record_rule_that_is_not_run_keeps_its_record_entry_and_marks_the_baseline_one(self):
        rules, _ = self.run_check(env=None)
        self.assertEqual((rules["DF.R30"]["status"], "not_run" in rules["DF.R30"]), ("pass", False))
        self.assertTrue(rules["DF.R30.baseline"]["not_run"])

    def test_the_root_map_of_the_data_file_is_never_read(self):
        doc = clean_doc()
        doc["flow_classifications"] = fc_of(clean_env())
        rules, _ = self.run_check(doc, env=None)
        self.assertTrue(rules["DF.R30.baseline"]["not_run"])

    def test_two_envelope_files_are_bad_input(self):
        folder = self.copy_folder()
        dump(os.path.join(folder, "data-flows-runtime-envelope-20261115T000001Z.json"), clean_env())
        with self.assertRaises(SC.BadInput):
            DF.contract_check(types.SimpleNamespace(docs=SC.copy_docs(folder), spec=None, upstream={}, copy=folder),
                              SC.Report("data-flows", DF.__file__, folder))

    def test_r25_to_r29_are_not_run_when_no_decision_belongs_to_the_class(self):
        rules = self.run_mutation(None, lambda e: [fc_of(e).pop(KEY.format(t)) for t in ("system_payment_flow", "invoices")])
        self.assertTrue(rules["DF.R26.baseline"]["not_run"])
        self.assertEqual(rules["DF.R25"]["status"], "pass")

    def test_a_system_token_binds_its_class_whatever_the_value_says(self):
        rules = self.run_mutation(None, decision_of("system_auth_flow", lambda x: x.update(value="DF.PAY.NONE")))
        self.assertEqual(rules["DF.R25.baseline"]["evidence"], [KEY.format("system_auth_flow")])

    def test_r26_takes_the_values_of_the_engine_file_and_not_the_template_ones(self):
        for v, ok in (("DF.PAY.PCI_SCOPE", True), ("DF.PAY.STRIPE_DELEGATED", True), ("DF.PAY.NONE", True),
                      ("DF.PAY.PROVIDER_DELEGATED", False), ("DF.PAY.EXTERNAL_PROVIDER", False)):
            with self.subTest(v):
                rules = self.run_mutation(None, decision_of("invoices", lambda x, v=v: x.update(value=v)))
                self.assertEqual(rules["DF.R26.baseline"]["status"], "pass" if ok else "fail")

    def test_r27_takes_sentry_and_r28_r29_take_the_template_values(self):
        for rid, token, v, ok in (("DF.R27", "system_telemetry_flow", "DF.TELEMETRY.SENTRY", True),
                                  ("DF.R27", "system_telemetry_flow", "DF.TELEMETRY.SAMPLED", True),
                                  ("DF.R28", "blog_post", "DF.CONTENT.DISTRIBUTED", True),
                                  ("DF.R28", "blog_post", "DF.CONTENT.SENSITIVE", True),
                                  ("DF.R29", "goals", "DF.STANDARD.DISTRIBUTED", True),
                                  ("DF.R29", "goals", "DF.STANDARD.SENSITIVE", True),
                                  ("DF.R29", "goals", "DF.STANDARD.OTHER", False)):
            with self.subTest(v):
                rules = self.run_mutation(None, decision_of(token, lambda x, v=v: x.update(value=v)))
                self.assertEqual(rules[rid + ".baseline"]["status"], "pass" if ok else "fail")

    def test_every_pinned_value_starts_with_the_prefix_of_its_class(self):
        for cls, values in DF.engine_values().items():
            self.assertTrue(values, cls)
            for v in values:
                self.assertTrue(v.startswith(DF.CLASS_PREFIX[cls]), v)

    def test_r30_skips_a_decision_that_has_no_value_yet(self):
        rules, _ = self.run_check()
        self.assertEqual(rules["DF.R30.baseline"]["evidence"], [])

    def test_r32_uses_the_epsilon_of_the_threshold_test(self):
        rules = self.run_mutation(None, decision_of("goals", lambda x: x.update(confidence=0.8999999999999999)))
        self.assertEqual(rules["DF.R32.baseline"]["status"], "pass")
        rules = self.run_mutation(None, decision_of("goals", lambda x: x.update(confidence=0.899)))
        self.assertEqual(rules["DF.R32.baseline"]["evidence"], [KEY.format("goals")])

    def test_r32_is_met_by_a_low_decision_that_goes_to_the_user(self):
        rules, _ = self.run_check()
        self.assertEqual(rules["DF.R32.baseline"]["status"], "pass")

    def test_r32_is_not_run_when_no_decision_has_a_confidence(self):
        def edit(e):
            for d in fc_of(e).values():
                d.pop("confidence")
        self.assertTrue(self.run_mutation(None, edit)["DF.R32.baseline"]["not_run"])

    def test_r33_wants_a_payment_decision_only_when_a_payment_entity_exists(self):
        rules = self.run_mutation(None, lambda e: fc_of(e).pop(KEY.format("system_payment_flow")))
        self.assertEqual(rules["DF.R33"]["evidence"], [KEY.format("system_payment_flow")])
        rules = self.run_mutation(None, lambda e: [fc_of(e).pop(KEY.format(t)) for t in ("system_payment_flow", "invoices")])
        self.assertEqual(rules["DF.R33"]["status"], "pass")

    def test_r35_names_the_decision_and_is_not_run_when_no_key_has_the_target_field_form(self):
        rules = self.run_mutation(None, lambda e: fc_of(e).update({KEY.format("1st"): decision("DF.STANDARD.GENERAL")}))
        self.assertEqual(rules["DF.R35.baseline"]["evidence"], [KEY.format("1st")])
        rules = self.run_mutation(None, lambda e: e["payload"].update(flow_classifications={"DE.01": decision("DF.STANDARD.GENERAL")}))
        self.assertTrue(rules["DF.R35.baseline"]["not_run"])

    def test_r38_names_every_key_that_is_not_a_target_field(self):
        rules = self.run_mutation(None, lambda e: fc_of(e).update({"DE.01": {}, "goals": {}}))
        self.assertEqual(rules["DF.R38"]["evidence"], ["DE.01", "goals"])

    def test_r39_names_the_missing_keys_and_a_bare_string(self):
        rules = self.run_mutation(None, lambda e: fc_of(e).update({KEY.format("goals"): "DF.STANDARD.GENERAL"}))
        self.assertEqual(rules["DF.R39.baseline"]["evidence"], [KEY.format("goals")])
        rules = self.run_mutation(None, decision_of("goals", lambda x: x.pop("matched_rule_id")))
        self.assertEqual(rules["DF.R39.baseline"]["evidence"], [KEY.format("goals")])

    def test_r39_accepts_a_null_rule_id_and_a_null_value(self):
        rules, _ = self.run_check()
        self.assertEqual(rules["DF.R39.baseline"]["status"], "pass")

    def test_r40_fails_when_every_decision_is_awaiting_the_user(self):
        def edit(e):
            for d in fc_of(e).values():
                d.update(value=None, status="needs_user_input", confidence=0.1)
        rules = self.run_mutation(None, edit)
        self.assertEqual(rules["DF.R40"]["status"], "fail")
        self.assertTrue(rules["DF.R30.baseline"]["not_run"])


class PinnedSchemaTests(unittest.TestCase):
    """The ref keys, enums and id pattern in data_flows.py are typed by hand. They must equal what the pinned generated schema names."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(SKILL, "references", "phase-2-5-data-flows.schema.json")) as f:
            cls.schema = json.load(f)

    def test_the_ref_keys_are_the_properties_of_the_pinned_schema(self):
        self.assertEqual(set(DF.REF_KEYS), set(self.schema["properties"]["_upstream_refs"]["properties"]))

    def test_the_enums_and_the_id_pattern_are_those_of_the_pinned_schema(self):
        entry = self.schema["properties"]["entries"]["items"]["properties"]
        self.assertEqual(tuple(entry["criticality"]["enum"]), DF.CRITICALITY)
        self.assertEqual(tuple(entry["pii_class"]["enum"]), DF.PII)
        self.assertEqual(entry["id"]["pattern"], DF.ID_RE.pattern)
        self.assertEqual(self.schema["properties"]["_schema"]["const"], DF.SCHEMA)

    def test_the_canonical_output_path_is_the_one_in_the_schema_description(self):
        self.assertIn(DF.CANON_OUTPUT, self.schema["properties"]["_output_path"]["description"])


class RobustnessTests(Base):
    def test_odd_data_shapes_never_crash_and_never_pass_silently(self):
        def odd(d):
            d["entries"][0]["payload_shape"] = "not an object"
            d["entries"][1]["name"] = ["a", "list"]
            d["entries"][2]["payload_shape"]["fields"] = None
            d["entries"].append(None)
            d["entries"].append({})
            d["_upstream_refs"] = ["not", "an", "object"]
            d["coverage_notes"] = "a string"
        rules = self.run_mutation(odd)
        for rid in ("DF.R03", "DF.R09", "DF.R14", "DF.R15", "DF.R08"):
            self.assertTrue(failed(rules, rid), rid)

    def test_odd_envelope_shapes_never_crash(self):
        for payload in ({"flow_classifications": []}, {"flow_classifications": "x"}, [], {}, None, "x"):
            with self.subTest(repr(payload)):
                env = clean_env()
                env["payload"] = payload
                rules, _ = self.run_check(env=env)
                self.assertTrue(failed(rules, "DF.R38") or failed(rules, "DF.R40"))
        env = clean_env()
        fc_of(env).update({KEY.format("goals"): None, KEY.format("blog_post"): {"value": 5, "confidence": "high", "status": 3}})
        rules, _ = self.run_check(env=env)
        self.assertTrue(failed(rules, "DF.R39"))

    def test_a_decision_value_that_is_a_list_fails_its_class_and_is_not_a_crash(self):
        rules = self.run_mutation(None, decision_of("system_auth_flow", lambda x: x.update(value=["DF.AUTH.STANDARD"])))
        self.assertEqual(rules["DF.R25.baseline"]["evidence"], [KEY.format("system_auth_flow")])
        self.assertFalse(rules["DF.R25.baseline"].get("not_run"))

    def test_the_command_line_writes_the_g1_rules_into_the_report(self):
        folder = self.copy_folder()
        report = os.path.join(self.tmp, "report.json")
        r = subprocess.run([sys.executable, "-B", SCRIPT, "check", "--copy", folder, "--report", report], capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
        with open(report) as f:
            doc = json.load(f)
        got = {x["rule_id"] for x in doc["rules"]}
        self.assertTrue(set(RULES) <= got)
        self.assertEqual(SC.report_problems(doc), [])

    def test_a_copy_with_no_envelope_is_still_a_valid_report(self):
        folder = self.copy_folder(env=None)
        report = os.path.join(self.tmp, "report.json")
        r = subprocess.run([sys.executable, "-B", SCRIPT, "check", "--copy", folder, "--report", report], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        with open(report) as f:
            self.assertEqual(SC.report_problems(json.load(f)), [])


TARGETS_FILE = os.path.join(HERE, "fixtures", "data-flows-merge-targets.json")
STAGES_FILE = os.path.join(CHANGE, "stages.json")
ENV_SEED = {"_schema": "data_flows.runtime-envelope.v1", "payload": {"flow_classifications": {}}}
# A flow as the deltas of the first design write it: a timestamp field, which the type hints of the schema do not list.
TIMESTAMP_FLOW_BODY = {
    "name": "Web sign-in", "description": "A Business Owner signs in on the web.", "source": "EXT.01", "sink": "P.1",
    "payload_shape": {"name": "WebSignIn", "fields": [{"name": "user_id", "type": "ref<users>", "optional": False},
                                                       {"name": "session_expires_at", "type": "timestamp", "optional": False}]},
    "criticality": "critical", "encryption_at_rest_required": True, "encryption_in_transit_required": True,
    "pii_class": "sensitive", "flow_classification": "user_facing_sync",
    "data_element_assignment": {"store": "Postgres", "writer": "P.1", "reader": "P.1"},
    "notes": {"use_cases": [2], "store": "Postgres", "flow_class": "user_facing_sync", "reads": ["users"], "writes": ["sessions"]},
    "design_calls": ["CR-2.a"]}


def load(path):
    with open(path) as f:
        return json.load(f)


def bare(target):
    return {k: v for k, v in target.items() if not k.startswith("_")}


def stage_count(doc):
    """Stage failures as the gate counts them: a rule that was not run is left out."""
    return sum(max(1, len(r["evidence"])) for r in doc["rules"] if r["class"] == "stage" and r["status"] == "fail" and not r.get("not_run"))


def not_run_ids(doc):
    return {r["rule_id"] for r in doc["rules"] if r.get("not_run")}


class FoldPath(unittest.TestCase):
    """One well-formed record of each kind goes from apply through the merge targets to the check, and no rule refuses it.

    The fixture is the file the older build writes, with the three header fields c1v wants and an envelope file. With the
    spec of the contract tests, every older rule and every G-1 rule passes on it. The proposed targets are in
    fixtures/data-flows-merge-targets.json.
    """

    @classmethod
    def setUpClass(cls):
        import merge as MG
        import test_data_flows_contract as CT
        cls.MG = MG
        cls.tmp = tempfile.mkdtemp()
        cls.project = CT.Project(cls.tmp)
        doc = copy.deepcopy(cls.project.doc)
        doc["_output_path"] = CANON_PATH
        doc["_upstream_refs"] = {"scope_tree": "system-design/scope_tree.json", "context_diagram": "system-design/context_diagram.json"}
        cls.doc = doc
        env = clean_env()
        fc_of(env)[KEY.format("ledger")] = decision("DF.STANDARD.GENERAL", rule="standard_default")
        cls.env = env
        cls.proposal = load(TARGETS_FILE)
        cls.targets = [bare(t) for t in cls.proposal]
        cls.live = load(STAGES_FILE)["merge_targets"]["data-flows"]
        cls.example = {t["_example"]["id"]: t["_example"] for t in cls.proposal}
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def merged(self, records, targets=None, env="fixture", doc=None):
        """The fixture files after the records, the IDs that changed, where each record landed, and the merge errors."""
        targets = self.targets if targets is None else targets
        docs = {FLOWS_NAME: copy.deepcopy(self.doc if doc is None else doc)}
        if env is not None:
            docs[ENV_NAME] = copy.deepcopy(self.env if env == "fixture" else env)
        errors, changed, landed = [], [], {}
        for r in records:
            for t, name in self.MG.targets_for(targets, docs, r["id"]):
                landed.setdefault(r["id"], []).append(t.get("pointer", "/records") if name != self.MG.EFFECTS else self.MG.EFFECTS)
                if name != self.MG.EFFECTS:
                    self.MG.apply_record(docs[name], name, t, r, errors)
                for i in [r["id"], self.MG.element_id(t, r["id"])]:
                    if i not in changed:
                        changed.append(i)
        return docs, changed, landed, errors

    def check(self, docs, changed):
        type(self).n += 1
        folder = os.path.join(self.tmp, f"copy-{self.n}")
        for name, d in docs.items():
            dump(os.path.join(folder, name), d)
        dump(os.path.join(folder, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "change_records": changed})
        report = SC.Report("data-flows", DF.__file__, folder)
        DF.contract_check(types.SimpleNamespace(docs=SC.copy_docs(folder), spec=self.project.spec_path, upstream={}, copy=folder), report)
        return report.doc()

    def folds(self, records, targets=None, **kw):
        """apply accepts the records, the merge lands them, and the check shows no record failure and no new stage failure."""
        self.assertEqual(DF.contract_apply(records, None), [])
        docs, changed, landed, errors = self.merged(records, targets, **kw)
        self.assertEqual(errors, [])
        before = self.check(*self.merged([], targets, **kw)[:2])
        after = self.check(docs, changed)
        self.assertEqual(stage_count(before), 0, "the fixture is not clean")
        fails = [(r["rule_id"], r["evidence"]) for r in after["rules"] if r["class"] == "record" and r["status"] == "fail"]
        self.assertEqual((after["counts"]["record_failures"], fails), (0, []))
        self.assertLessEqual(stage_count(after), stage_count(before), [r["rule_id"] for r in after["rules"] if r["status"] == "fail"])
        self.assertLessEqual(not_run_ids(after), not_run_ids(before))
        return docs, changed, landed

    def revise_of(self, rid):
        """A whole-body revise of a flow of the fixture, as the delta writes it."""
        e = next(x for x in self.doc["entries"] if x["id"] == rid)
        body = {k: v for k, v in e.items() if k != "id"}
        body["flow_classification"] = self.doc["flow_classifications"][rid]
        body["data_element_assignment"] = self.doc["data_element_assignments"][rid]
        body["description"] = "The owner sets goals for the period, revised."
        return {"id": rid, "action": "revise", "kind": "data_flow", "up": ["CR-1"], "body": body}

    # The kinds of record, one test each.

    def test_the_example_of_every_target_passes_apply(self):
        self.assertEqual(DF.contract_apply(list(self.example.values()), None), [])

    def test_a_flow_is_added_with_the_live_targets(self):
        docs, changed, landed = self.folds([self.example["DE.06"]], self.live)
        self.assertEqual((landed["DE.06"], changed), (["/entries"], ["DE.06"]))
        entry = docs[FLOWS_NAME]["entries"][-1]
        self.assertEqual(entry["id"], "DE.06")
        self.assertIsInstance(entry["notes"], str)
        self.assertNotIn("flow_classification", entry)
        self.assertEqual(docs[FLOWS_NAME]["flow_classifications"]["DE.06"], "background_async")
        self.assertEqual(docs[FLOWS_NAME]["data_element_assignments"]["DE.06"]["reader"], "EXT.02")

    def test_a_flow_is_revised_with_the_live_targets(self):
        docs, changed, _ = self.folds([self.revise_of("DE.01")], self.live)
        self.assertEqual(next(e for e in docs[FLOWS_NAME]["entries"] if e["id"] == "DE.01")["description"],
                         "The owner sets goals for the period, revised.")
        self.assertEqual(changed, ["DE.01"])

    def test_a_flow_is_retired_with_the_live_targets(self):
        docs, _, _ = self.folds([{"id": "DE.05", "action": "retire", "kind": "data_flow", "up": ["CR-1"]}], self.live)
        self.assertNotIn("DE.05", [e["id"] for e in docs[FLOWS_NAME]["entries"]])
        self.assertNotIn("DE.05", docs[FLOWS_NAME]["flow_classifications"])
        self.assertNotIn("DE.05", docs[FLOWS_NAME]["data_element_assignments"])

    def test_an_external_is_added_and_revised_with_the_live_targets(self):
        docs, _, landed = self.folds([self.example["EXT.03"],
                                      {"id": "EXT.02", "action": "revise", "kind": "external", "up": ["CR-1"], "body": {"name": "Mail system, v2"}}], self.live)
        self.assertEqual(landed["EXT.03"], ["/externals"])
        self.assertEqual((docs[FLOWS_NAME]["externals"]["EXT.03"], docs[FLOWS_NAME]["externals"]["EXT.02"]), ("Billing system", "Mail system, v2"))

    def test_a_decision_is_added_with_the_proposed_target(self):
        docs, changed, landed = self.folds([self.example["CLS.data_flows[receipts].classification"]])
        key = KEY.format("receipts")
        self.assertEqual(landed["CLS." + key], ["/payload/flow_classifications"])
        self.assertEqual(changed, ["CLS." + key, key])
        self.assertEqual(fc_of(docs[ENV_NAME])[key]["value"], "DF.STANDARD.GENERAL")

    def test_a_decision_is_revised_and_a_decision_is_retired_with_the_proposed_target(self):
        revise = {"id": "CLS." + KEY.format("goals"), "action": "revise", "kind": "classification", "up": ["CR-1"],
                  "body": {"decision": decision("DF.STANDARD.DISTRIBUTED", 0.92, rule="standard_high_scale")}}
        retire = {"id": "CLS." + KEY.format("ledger"), "action": "retire", "kind": "classification", "up": ["CR-1"]}
        docs, _, _ = self.folds([revise, retire])
        fc = fc_of(docs[ENV_NAME])
        self.assertEqual((fc[KEY.format("goals")]["value"], KEY.format("ledger") in fc), ("DF.STANDARD.DISTRIBUTED", False))

    def test_the_last_decision_of_a_class_cannot_be_retired_because_its_rule_stops_running(self):
        retire = {"id": "CLS." + KEY.format("blog_post"), "action": "retire", "kind": "classification", "up": ["CR-1"]}
        docs, changed, _, errors = self.merged([retire])
        self.assertEqual(errors, [])
        before, after = self.check(*self.merged([])[:2]), self.check(docs, changed)
        self.assertEqual(not_run_ids(after) - not_run_ids(before), {"DF.R28.baseline"})

    def test_a_payment_decision_needs_the_system_payment_decision_in_the_same_change(self):
        def without_payment(e):
            for t in ("system_payment_flow", "invoices"):
                fc_of(e).pop(KEY.format(t))
        env = clean_env()
        without_payment(env)
        new = {"id": "CLS." + KEY.format("billing"), "action": "add", "kind": "classification", "up": ["CR-1"],
               "body": {"decision": decision("DF.PAY.PCI_SCOPE", 0.97, rule="payment_pci")}}
        system = {"id": "CLS." + KEY.format("system_payment_flow"), "action": "add", "kind": "classification", "up": ["CR-1"],
                  "body": {"decision": decision("DF.PAY.PCI_SCOPE", 0.97, rule="payment_pci")}}
        before = self.check(*self.merged([], env=env)[:2])
        alone = self.check(*self.merged([new], env=env)[:2])
        both = self.check(*self.merged([new, system], env=env)[:2])
        self.assertGreater(stage_count(alone), stage_count(before))
        self.assertLessEqual(stage_count(both), stage_count(before))
        self.assertEqual(both["counts"]["record_failures"], 0)

    def test_a_stage_effect_lands_in_the_effects_file_with_the_proposed_target_and_with_the_live_ones(self):
        rid = "EFF.data-flows.CR-1"
        docs = {FLOWS_NAME: copy.deepcopy(self.doc)}
        self.assertEqual([name for _, name in self.MG.targets_for(self.live, docs, rid)], [self.MG.EFFECTS])
        self.assertEqual([name for _, name in self.MG.targets_for(self.targets, docs, rid)], [self.MG.EFFECTS])
        self.folds([self.example[rid]])

    # What the merge needs.

    def test_a_decision_matches_no_target_while_the_copy_holds_no_envelope_file(self):
        rid = "CLS." + KEY.format("receipts")
        self.assertEqual(self.MG.targets_for(self.targets, {FLOWS_NAME: self.doc}, rid), [])
        self.assertEqual(self.MG.targets_for(self.targets, {FLOWS_NAME: self.doc, ENV_NAME: ENV_SEED}, rid)[0][1], ENV_NAME)

    def test_an_envelope_file_without_the_map_is_a_merge_error_and_an_empty_map_is_enough(self):
        rec = self.example["CLS.data_flows[receipts].classification"]
        _, _, _, errors = self.merged([rec], env={"_schema": ENV_SEED["_schema"], "payload": {}})
        self.assertEqual(len(errors), 1)
        self.assertIn("which the file lacks", errors[0])
        docs, changed, _, errors = self.merged([rec], env=copy.deepcopy(ENV_SEED))
        self.assertEqual(errors, [])
        self.assertEqual(sorted(fc_of(docs[ENV_NAME])), [KEY.format("receipts")])
        self.assertEqual(self.check(docs, changed)["counts"]["record_failures"], 0)

    def test_a_flow_cannot_merge_into_a_file_without_the_two_root_maps_the_live_target_splits_into(self):
        _, _, _, errors = self.merged([self.example["DE.06"]], self.live, doc=clean_doc())
        self.assertEqual(len(errors), 1)
        self.assertIn("which the file lacks", errors[0])

    # Proposed targets against the live list.

    def test_the_stage_targets_are_kept_in_order(self):
        self.assertEqual([t for t in self.targets if t in self.live], self.live)

    def test_the_live_list_holds_the_proposed_targets(self):
        self.assertEqual(self.live, self.targets)

    # A record that a record rule refuses.

    def test_apply_refuses_a_flow_that_breaks_a_record_rule_of_the_check(self):
        def broken(**more):
            body = copy.deepcopy(self.example["DE.06"]["body"])
            body.update(more)
            return [{**self.example["DE.06"], "body": body}]
        for rule, more in (("DF.R10", {"name": ""}), ("DF.R11", {"description": "First.\nSecond."}),
                           ("DF.R16", {"payload_shape": {"name": "Reminder", "fields": [{"name": "at", "type": "timestamp"}]}})):
            with self.subTest(rule):
                got = DF.contract_apply(broken(**more), None)
                self.assertEqual(len(got), 1, got)
                self.assertIn(rule, got[0])
                self.assertIn("DE.06", got[0])

    def test_apply_and_the_check_agree_on_every_rule_that_reads_one_flow(self):
        # DF.R21 is left out: the merge encodes a notes object or list as a JSON string, so the check never sees it.
        for rid in ("DF.R10", "DF.R11", "DF.R12", "DF.R15", "DF.R16", "DF.R17", "DF.R18", "DF.R19", "DF.R20"):
            with self.subTest(rid):
                doc = clean_doc()
                MUTATIONS[rid][0](doc)
                body = {k: v for k, v in doc["entries"][0].items() if k != "id"}
                refused = bool(DF.contract_apply([{"id": "DE.01", "action": "add", "up": ["CR-1"], "body": body}], None))
                self.assertTrue(refused)

    def test_a_flow_with_a_timestamp_field_is_refused_for_its_field_type(self):
        got = DF.contract_apply([{"id": "DE.169", "action": "add", "kind": "data_flow", "up": ["CR-2"], "body": TIMESTAMP_FLOW_BODY}], None)
        self.assertEqual(len(got), 1, got)
        self.assertIn("DF.R16", got[0])
        body = copy.deepcopy(TIMESTAMP_FLOW_BODY)
        body["payload_shape"]["fields"][1]["type"] = "string"
        self.assertEqual(DF.contract_apply([{"id": "DE.169", "action": "add", "kind": "data_flow", "up": ["CR-2"], "body": body}], None), [])

    def test_a_payload_name_with_two_shapes_passes_apply_and_is_a_record_failure_of_the_check(self):
        body = copy.deepcopy(self.example["DE.06"]["body"])
        body["payload_shape"] = {"name": "Goals", "fields": [{"name": "other", "type": "string", "optional": False}]}
        rec = {**self.example["DE.06"], "body": body}
        self.assertEqual(DF.contract_apply([rec], None), [])
        docs, changed, _, _ = self.merged([rec], self.live)
        self.assertIn("DE.06", {e for r in self.check(docs, changed)["rules"] if r["rule_id"] == "DF.R14" for e in r["evidence"]})

    # Decision records.

    def test_apply_accepts_a_decision_and_refuses_one_that_a_decision_rule_refuses(self):
        def rec(**more):
            d = {**decision("DF.STANDARD.GENERAL"), **more}
            return [{"id": "CLS." + KEY.format("receipts"), "action": "add", "kind": "classification", "up": ["CR-1"], "body": {"decision": d}}]
        self.assertEqual(DF.contract_apply(rec(), None), [])
        for rule, more in (("DF.R29", {"value": "DF.STANDARD.WEIRD"}),
                           ("DF.R30", {"value": "background_async"}), ("DF.R32", {"confidence": 0.5})):
            with self.subTest(rule):
                got = DF.contract_apply(rec(**more), None)
                self.assertTrue(any(rule in g for g in got), got)
        gone = {k: v for k, v in rec()[0]["body"]["decision"].items() if k != "grounding"}
        self.assertTrue(any("DF.R39" in g for g in DF.contract_apply([{**rec()[0], "body": {"decision": gone}}], None)))
        self.assertTrue(DF.contract_apply([{**rec()[0], "body": {}}], None))

    def test_apply_refuses_a_decision_with_an_entity_id_the_engine_does_not_allow(self):
        got = DF.contract_apply([{"id": "CLS." + KEY.format("Goals Table"), "action": "add", "up": ["CR-1"],
                                  "body": {"decision": decision("DF.STANDARD.GENERAL")}}], None)
        self.assertTrue(any("DF.R35" in g for g in got), got)

    def test_apply_takes_a_retire_of_a_decision_with_no_body(self):
        self.assertEqual(DF.contract_apply([{"id": "CLS." + KEY.format("goals"), "action": "retire", "up": ["CR-1"]}], None), [])

    def test_a_bad_decision_that_got_past_apply_is_a_record_failure_of_the_open_change(self):
        rec = {"id": "CLS." + KEY.format("receipts"), "action": "add", "up": ["CR-1"], "body": {"decision": decision("DF.STANDARD.WEIRD")}}
        docs, changed, _, errors = self.merged([rec])
        self.assertEqual(errors, [])
        self.assertEqual({r["rule_id"]: r["evidence"] for r in self.check(docs, changed)["rules"] if r["class"] == "record" and r["status"] == "fail"},
                         {"DF.R29": [KEY.format("receipts")]})


if __name__ == "__main__":
    unittest.main()
