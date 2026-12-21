"""Tests for ffbd.py. Run: /usr/local/bin/python3 test_ffbd_contract.py

The proof that the older commands did not change, and the older S1 tests, read the private example.
They are in test_private_ffbd.py.

The classes here test the contract form: check, apply and draw. They build a small project in a temp folder.
The older and the contract commands run without -I. The jsonschema module sits in the user site folder, which -I hides.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "ffbd.py")


# ---------------------------------------------------------------- the contract form

import itertools  # noqa: E402
import pathlib  # noqa: E402
import shutil  # noqa: E402
from unittest import mock  # noqa: E402

CHANGE = os.path.join(os.path.dirname(SKILL), "change")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(CHANGE, "scripts"))
import ffbd  # noqa: E402
import stage_contract as SC  # noqa: E402

REPORT_SCHEMA = os.path.join(CHANGE, "references", "stage-report.schema.json")
PINNED = os.path.join(SKILL, "references", "ffbd-v1.schema.json")
STAMP = itertools.count(1)


def dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)


def load(path):
    with open(path) as f:
        return json.load(f)


def mini_spec(extra_leaf=False):
    """Two groups, three functions, one direct flow, no gates. Every check passes with this spec."""
    spec = {
        "system_name": "Mini system", "produced_by": "test", "cut_approved": True, "cut_approval_quote": "Approved.",
        "upstream": {"scope_tree": "s", "context_diagram": "c", "data_flows": "d"},
        "flow_rules": {"source_field": "source", "sink_field": "sink", "store_process": "P.1", "external_prefix": "EXT"},
        "status_legend": {"green": "sure", "yellow": "unsure", "red": "unknown"},
        "top": {"id": "F.0", "title": "Mini system"},
        "groups": [{"id": "F.1", "name": "Take the order", "decomp_ref": "C1", "entry": True},
                   {"id": "F.2", "name": "Ship the order", "decomp_ref": "C2", "exit": True}],
        "functions": [
            {"id": "F.1.1", "name": "Read the order", "decomp_ref": "C1.1", "use_cases": ["1"], "flows": ["DE.01"],
             "status": "green", "entry": True},
            {"id": "F.1.2", "name": "Price the order", "decomp_ref": "C1.2", "use_cases": ["1"], "flows": ["DE.02"],
             "status": "green"},
            {"id": "F.2.1", "name": "Pack the order", "decomp_ref": "C2.1", "use_cases": ["3"], "flows": ["DE.03"],
             "status": "green", "exit": True}],
        "direct_flows": [{"flow": "DE.02", "from": "F.1.2", "to": "F.2.1"}],
        "gates": [],
        "arrows": [{"from": "F.1", "to": "F.2", "kind": "trigger"},
                   {"from": "F.1.1", "to": "F.1.2", "kind": "trigger"},
                   {"from": "F.1.2", "to": "F.2.1", "kind": "trigger"}],
        "cross_cutting": [], "data_blocks": []}
    if extra_leaf:
        # F.1.3 is a good record in every way except that it has no arrow in or out and no entry or exit.
        spec["functions"].insert(2, {"id": "F.1.3", "name": "Log the order", "decomp_ref": "C1.3", "use_cases": ["1"],
                                     "flows": ["DE.04"], "status": "green"})
    return spec


def mini_flows(extra_leaf=False):
    entries = [{"id": "DE.01", "source": "EXT.01", "sink": "P.1"},
               {"id": "DE.02", "source": "P.1", "sink": "P.2"},
               {"id": "DE.03", "source": "P.1", "sink": "EXT.02"}]
    if extra_leaf:
        entries.append({"id": "DE.04", "source": "EXT.01", "sink": "P.1"})
    return {"entries": entries}


def mini_plane(status="complete", extra_leaf=False):
    c1 = ["C1.1 Read the order", "C1.2 Price the order"] + (["C1.3 Log the order"] if extra_leaf else [])
    return {"_phase_status": status,
            "level_1_clusters": [{"cluster_id": "C1", "name": "Take the order", "entities": c1},
                                 {"cluster_id": "C2", "name": "Ship the order", "entities": ["C2.1 Pack the order"]}]}


class Project:
    """A merged copy of ffbd, and the upstream copies of data-flows and decomposition, in a temp folder."""

    def __init__(self, tmp, spec=None, flows=None, plane=None, mutate=None, changed=(), extra_leaf=False):
        self.tmp = tmp
        self.spec = spec or mini_spec(extra_leaf)
        flows = flows or mini_flows(extra_leaf)
        art = ffbd.make_artifact(self.spec, flows, pathlib.Path(tmp) / "out")
        if mutate:
            mutate(art)
        self.art = art
        self.copy = os.path.join(tmp, "ffbd-copy")
        dump(os.path.join(self.copy, "ffbd-v1-2026-01-01.json"), art)
        dump(os.path.join(self.copy, "merge-provenance.json"), {"_schema": "prd.change-merge.v1", "stage": "ffbd",
                                                                 "change_records": list(changed)})
        self.flows = os.path.join(tmp, "flows-copy")
        dump(os.path.join(self.flows, "data-flows-v1-2026-01-01.json"), flows)
        self.plane = os.path.join(tmp, "plane-copy")
        dump(os.path.join(self.plane, "decomposition-plane-v1-2026-01-01.json"), plane or mini_plane(extra_leaf=extra_leaf))
        dump(os.path.join(self.plane, "decomposition-functions-v1-2026-01-01.json"), {"_schema": "other"})
        dump(os.path.join(self.plane, "stage-files.json"), {"files": []})
        self.spec_path = os.path.join(tmp, "ffbd-spec.json")
        dump(self.spec_path, self.spec)

    def run_check(self, spec=True, page=None, upstream=("data-flows", "decomposition"), python=("",)):
        report = os.path.join(self.tmp, f"report-{next(STAMP)}.json")
        up = {"data-flows": self.flows, "decomposition": self.plane}
        argv = [sys.executable] + [a for a in python if a] + [SCRIPT, "check", "--copy", self.copy, "--report", report]
        for u in upstream:
            argv += ["--upstream", f"{u}={up[u]}"]
        if spec:
            argv += ["--spec", self.spec_path]
        if page:
            argv += ["--page", page]
        r = subprocess.run(argv, capture_output=True, text=True)
        return Result(r.returncode, r.stdout, r.stderr, report)


G1_RULE = re.compile(r"^FFBD\.R\d+(\.baseline)?$")  # the G-1 rules. test_ffbd_g1.py tests them. The mini project is too small for them.


class Result:
    def __init__(self, code, out, err, path):
        self.code, self.out, self.err, self.path = code, out, err, path
        self.report = load(path) if os.path.exists(path) else None

    def rules(self):
        return {r["rule_id"]: r for r in self.report["rules"]}

    def failing(self, g1=False):
        return {r["rule_id"]: r["evidence"] for r in self.report["rules"]
                if r["status"] == "fail" and (g1 or not G1_RULE.match(r["rule_id"]))}

    def counts(self):
        """The counts of the report, from the rules that are not G-1 rules."""
        rules = [r for r in self.report["rules"] if not G1_RULE.match(r["rule_id"])]
        n = lambda cls: sum(max(1, len(r["evidence"])) for r in rules if r["class"] == cls and r["status"] == "fail")
        return {"record_failures": n("record"), "stage_failures": n("stage")}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)


class ContractCheck(Base):
    def test_clean_copy_exits_0_and_the_report_follows_the_schema(self):
        import jsonschema
        r = Project(self.tmp).run_check()
        self.assertEqual(r.err, "")  # The mini project has 2 groups, so the G-1 rules fail on it. Every older rule passes.
        self.assertEqual(r.failing(), {})
        jsonschema.validate(r.report, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(r.report), [])
        self.assertEqual(r.report["stage"], "ffbd")
        self.assertEqual(r.counts(), {"record_failures": 0, "stage_failures": 0})

    def test_every_old_check_is_a_rule_with_its_guide_row(self):
        r = Project(self.tmp).run_check()
        ids = set(r.rules())
        for k in [f"K{i}" for i in range(1, 16)] + ["S1"]:
            self.assertTrue({f"FFBD.{k}", f"FFBD.{k}.baseline"} & ids, k)
            row = f"FFBD.{k}"
            self.assertIn(row, {x["guide_row"] for x in r.report["rules"]})
        self.assertTrue(all(i.startswith("FFBD.") for i in ids))
        self.assertIn("FFBD.S1.root", ids)

    def test_the_report_names_the_pinned_schema_it_read(self):
        r = Project(self.tmp).run_check()
        (src,) = [s for s in r.report["sources"] if s["path"].endswith("ffbd-v1.schema.json")]
        self.assertEqual(src["path"], "skills/ffbd/references/ffbd-v1.schema.json")
        self.assertEqual(src["commit"], "cfa37cd7")
        self.assertEqual(src["sha256"], SC.sha256_bytes(PINNED))

    def test_old_bad_record_outside_the_change_is_a_stage_failure_only(self):
        p = Project(self.tmp, extra_leaf=True, changed=["F.1.2"])
        r = p.run_check()
        self.assertEqual(r.code, 1, r.out + r.err)
        self.assertEqual(r.counts()["record_failures"], 0)
        self.assertEqual(r.failing(), {"FFBD.K5.baseline": ["F.1.3"]})
        self.assertGreater(r.counts()["stage_failures"], 0)

    def test_the_same_bad_record_in_the_change_is_a_record_failure(self):
        r = Project(self.tmp, extra_leaf=True, changed=["F.1.3"]).run_check()
        self.assertEqual(r.code, 1, r.out + r.err)
        self.assertEqual(r.failing(), {"FFBD.K5": ["F.1.3"]})
        self.assertEqual(r.counts(), {"record_failures": 1, "stage_failures": 0})

    def test_one_function_that_has_no_entry_and_no_exit_is_one_piece_of_evidence(self):
        r = Project(self.tmp, extra_leaf=True, changed=["F.1.3"]).run_check()
        self.assertEqual(r.rules()["FFBD.K5"]["evidence"], ["F.1.3"])

    def test_each_broken_old_check_fails_its_own_rule(self):
        def arrow(a, **kw):
            return {"from": kw.get("f"), "to": kw.get("t"), "kind": kw.get("k", "trigger")}

        def rename(a):
            next(f for f in a["functions"] if f["id"] == "F.1.2")["name"] = "Quote the order"

        def drop_flow(a):
            next(f for f in a["functions"] if f["id"] == "F.2.1")["outputs"] = []

        def unknown_flow(a):
            next(f for f in a["functions"] if f["id"] == "F.1.1")["inputs"].append({"kind": "data_flow", "ref": "DE.99"})

        def gate_no_guard(a):
            a["logic_gates"].append({"id": "OR.1", "kind": "OR", "open_pos": "node OR.1", "close_pos": "node OR.1.close",
                                     "purpose": "p"})
            a["arrows"] += [arrow(a, f="F.1.1", t="OR.1"), arrow(a, f="OR.1", t="F.1.2"),
                            arrow(a, f="OR.1", t="OR.1.close"), arrow(a, f="OR.1.close", t="F.1.2")]

        def unclosed_gate(a):
            gate_no_guard(a)
            a["logic_gates"][0]["guard"] = "g"
            a["arrows"][:] = [x for x in a["arrows"] if "OR.1.close" not in (x["from"], x["to"])]

        def cycle(a):
            a["arrows"].append(arrow(a, f="F.1.2", t="F.1.1"))

        def drop_low(a):
            a["arrows"][:] = [x for x in a["arrows"] if (x["from"], x["to"]) != ("F.1.2", "F.2.1")]

        def two_exits(a):
            a["arrows"].append(arrow(a, f="F.1.1", t="F.2.1"))

        def or_name(a):
            next(f for f in a["functions"] if f["id"] == "F.1.1")["name"] = "Read or reject the order"

        def cc(a):
            a["cross_cutting_pervasive"].append({"id": "CC.1", "name": "n", "applies_to": "a"})

        def precedes(a):
            a["arrows"].append(arrow(a, f="F.1.1", t="F.1.2", k="precedes"))

        cases = {
            "K1": (rename, {}), "K2": (drop_flow, {}), "K3": (unknown_flow, {}),
            "K4": (lambda a: a["arrows"].append(arrow(a, f="F.1.2", t="F.9.9")), {}),
            "K6": (unclosed_gate, {}), "K7": (gate_no_guard, {}), "K8": (cycle, {}), "K9": (drop_low, {}),
            "K10": (drop_low, {}), "K11": (two_exits, {}), "K12": (or_name, {}), "K13": (precedes, {}),
            "K14": (cc, {}), "K15": (None, {"plane": mini_plane("in_progress"), "spec": False}),
        }
        for rule, (mutate, kw) in cases.items():
            with self.subTest(rule):
                tmp = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, tmp)
                spec = mini_spec()
                if kw.get("spec") is False:
                    spec["cut_approved"] = False
                p = Project(tmp, spec=spec, plane=kw.get("plane"), mutate=mutate, changed=["F.1.1", "F.1.2", "F.2.1"])
                r = p.run_check(page=None)
                self.assertEqual(r.code, 1, r.out + r.err)
                fails = {k.replace(".baseline", "") for k in r.failing()}
                self.assertIn(f"FFBD.{rule}", fails, r.failing())

    def test_k11_and_k12_name_functions_of_the_change_under_the_record_class(self):
        def two_exits(a):
            a["arrows"].append({"from": "F.1.1", "to": "F.2.1", "kind": "trigger"})

        def or_name(a):
            next(f for f in a["functions"] if f["id"] == "F.1.1")["name"] = "Read or reject the order"
        r = Project(self.tmp, mutate=two_exits, changed=["F.1.1"]).run_check()
        self.assertEqual(r.failing()["FFBD.K11"], ["F.1.1"])
        other = Project(tempfile.mkdtemp(), mutate=or_name, changed=["F.1.1"])
        self.addCleanup(shutil.rmtree, other.tmp)
        self.assertEqual(other.run_check().failing()["FFBD.K12"], ["F.1.1"])

    def test_kind_reason_lives_only_in_the_spec_so_k13_needs_it(self):
        def precedes(a):
            a["arrows"].append({"from": "F.1.1", "to": "F.1.2", "kind": "precedes"})
        spec = mini_spec()
        spec["arrows"].append({"from": "F.1.1", "to": "F.1.2", "kind": "precedes", "kind_reason": "a day later"})
        p = Project(self.tmp, spec=spec, mutate=precedes)
        self.assertNotIn("FFBD.K13", p.run_check().failing())
        r = p.run_check(spec=False)
        self.assertEqual(r.rules()["FFBD.K13"]["status"], "fail")
        self.assertIn("--spec", r.rules()["FFBD.K13"]["evidence"][0])

    def test_k13_passes_without_the_spec_when_no_arrow_is_precedes(self):
        r = Project(self.tmp).run_check(spec=False)
        self.assertEqual(r.rules()["FFBD.K13"]["status"], "pass")

    def test_cut_approval_needs_the_spec_or_the_page_unless_the_decomposition_is_complete(self):
        spec = mini_spec()
        spec["cut_approved"] = False
        p = Project(self.tmp, spec=spec, plane=mini_plane("in_progress"))
        r = p.run_check()
        self.assertEqual(r.rules()["FFBD.K15"]["status"], "fail")
        page = os.path.join(self.tmp, "ffbd.md")
        with open(page, "w") as f:
            f.write("# FFBD\n\nCut approved: no. The user has not approved it.\n")
        self.assertEqual(p.run_check(page=page).rules()["FFBD.K15"]["status"], "pass")
        r = p.run_check(spec=False)
        self.assertIn("--spec", r.rules()["FFBD.K15"]["evidence"][0])
        self.assertIn("--page", r.rules()["FFBD.K15"]["evidence"][0])
        done = Project(tempfile.mkdtemp(), plane=mini_plane("complete"))
        self.addCleanup(shutil.rmtree, done.tmp)
        self.assertEqual(done.run_check(spec=False).rules()["FFBD.K15"]["status"], "pass")

    def test_spec_exemptions_change_k5(self):
        p = Project(self.tmp)
        self.assertEqual(p.run_check().rules()["FFBD.K5.baseline"]["status"], "pass")
        no_spec = p.run_check(spec=False)
        self.assertEqual(no_spec.rules()["FFBD.K5.baseline"]["evidence"], ["F.1", "F.1.1", "F.2", "F.2.1"])

    def test_a_missing_upstream_copy_is_bad_input_and_writes_no_report(self):
        p = Project(self.tmp)
        for missing in ("data-flows", "decomposition"):
            r = p.run_check(upstream=[u for u in ("data-flows", "decomposition") if u != missing])
            self.assertEqual(r.code, 2, missing)
            self.assertIsNone(r.report)
            self.assertIn(missing, r.err)

    def test_two_decomposition_functions_files_are_bad_input_naming_both(self):
        p = Project(self.tmp)
        for stamp in ("2026-01-01", "2026-01-02"):
            dump(os.path.join(p.plane, f"decomposition-functions-v1-{stamp}.json"), {"functions": []})
        os.replace(os.path.join(p.plane, "decomposition-functions-v1-2026-01-01.json"),
                   os.path.join(p.plane, "decomposition-functions-v1-2026-01-03.json"))
        r = p.run_check()
        self.assertEqual(r.code, 2, r.out + r.err)
        self.assertNotIn("Traceback", r.err)
        self.assertIn("decomposition-functions-v1-2026-01-02.json", r.err)
        self.assertIn("decomposition-functions-v1-2026-01-03.json", r.err)

    def test_an_upstream_copy_without_its_file_is_bad_input(self):
        p = Project(self.tmp)
        os.remove(os.path.join(p.plane, "decomposition-plane-v1-2026-01-01.json"))
        r = p.run_check()
        self.assertEqual((r.code, r.report), (2, None))

    def test_no_report_is_overwritten(self):
        p = Project(self.tmp)
        r = p.run_check()
        again = subprocess.run([sys.executable, SCRIPT, "check", "--copy", p.copy, "--report", r.path,
                                "--upstream", f"data-flows={p.flows}", "--upstream", f"decomposition={p.plane}",
                                "--spec", p.spec_path], capture_output=True, text=True)
        self.assertEqual(again.returncode, 2)

    def test_the_flags_the_stage_adds_are_spec_and_page(self):
        r = subprocess.run([sys.executable, SCRIPT, "check", "--copy", self.tmp, "--report", "x", "--bogus"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--spec", ffbd.CHECK_FLAGS[0][0])
        self.assertEqual([f for f, _ in ffbd.CHECK_FLAGS], ["--spec", "--page"])


class SchemaRule(Base):
    def test_a_schema_error_in_one_record_goes_to_that_record(self):
        def drop(a):
            del next(f for f in a["functions"] if f["id"] == "F.1.2")["delves_to"]
        r = Project(self.tmp, mutate=drop, changed=["F.1.2"]).run_check()
        self.assertEqual(r.failing()["FFBD.S1"], ["F.1.2"])
        self.assertEqual(r.counts()["record_failures"], 1)
        r = Project(tempfile.mkdtemp(), mutate=drop, changed=["F.1.1"]).run_check()
        self.addCleanup(shutil.rmtree, os.path.dirname(r.path))
        self.assertEqual(r.failing()["FFBD.S1.baseline"], ["F.1.2"])
        self.assertEqual(r.counts()["record_failures"], 0)

    def test_a_record_with_several_errors_is_named_once(self):
        def wreck(a):
            f = next(f for f in a["functions"] if f["id"] == "F.1.2")
            del f["delves_to"]
            f["uncertainty"] = "blue"
        r = Project(self.tmp, mutate=wreck, changed=["F.1.2"]).run_check()
        self.assertEqual(r.failing()["FFBD.S1"], ["F.1.2"])

    def test_an_unknown_key_alone_passes_s1_as_it_does_in_apply(self):
        def extra(a):
            f = next(f for f in a["functions"] if f["id"] == "F.1.2")
            f.update(design_calls=["CR-1.a"], note="n", before="b", decomposition_id="C1.2")
            a["arrows"][0]["note"] = "an arrow note"
            a["logic_gates"].append({"id": "OR.1", "kind": "OR", "open_pos": "o", "close_pos": "c", "purpose": "p",
                                     "guard": "g", "extra": 1})
            a["extra_root_key"] = 1
        for changed, rules in ((["F.1.2"], ("FFBD.S1", "FFBD.S1.baseline", "FFBD.S1.root")),
                               (["F.1.1"], ("FFBD.S1", "FFBD.S1.baseline", "FFBD.S1.root"))):
            tmp = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, tmp)
            r = Project(tmp, mutate=extra, changed=changed).run_check()
            for rule in rules:
                self.assertEqual(r.rules()[rule]["status"], "pass", (changed, rule, r.rules()[rule]["evidence"]))

    def test_an_unknown_key_does_not_hide_a_missing_required_field(self):
        def both(a):
            f = next(f for f in a["functions"] if f["id"] == "F.1.2")
            f["design_calls"] = ["CR-1.a"]
            del f["delves_to"]
        r = Project(self.tmp, mutate=both, changed=["F.1.2"]).run_check()
        self.assertEqual(r.failing()["FFBD.S1"], ["F.1.2"])

    def test_the_pinned_schema_file_itself_still_bans_unknown_keys(self):
        self.assertIs(load(PINNED)["properties"]["functions"]["items"]["additionalProperties"], False)

    def test_a_root_error_is_one_stage_rule_with_a_pointer(self):
        def drop(a):
            del a["_output_path"]
            a["arrows"][0]["kind"] = "maybe"
        r = Project(self.tmp, mutate=drop).run_check()
        evidence = r.failing()["FFBD.S1.root"]
        self.assertTrue(any("_output_path" in e for e in evidence), evidence)
        self.assertTrue(any(e.startswith("/arrows/0/kind") for e in evidence), evidence)
        self.assertNotIn("FFBD.S1", r.failing())

    def test_a_function_without_an_id_goes_to_the_root_rule_by_pointer(self):
        def anon(a):
            a["functions"].append({"name": "No id", "uncertainty": "green", "delves_to": None})
        r = Project(self.tmp, mutate=anon).run_check()
        self.assertTrue(any(e.startswith("/functions/5") for e in r.failing()["FFBD.S1.root"]), r.failing())

    def test_malformed_records_are_failing_rules_and_never_a_traceback(self):
        def wreck(a):
            a["functions"].append("not an object")
            a["functions"].append({"id": "F.9", "name": 7, "uncertainty": "green", "delves_to": None, "inputs": 3})
            a["arrows"].append({"from": "F.1.1"})
            a["arrows"].append("x")
            a["logic_gates"].append({"purpose": "no id"})
        r = Project(self.tmp, mutate=wreck).run_check()
        self.assertNotIn("Traceback", r.err)
        self.assertEqual(r.code, 1, r.out + r.err)
        self.assertEqual(r.rules()["FFBD.S1.root"]["status"], "fail")

    def test_the_pinned_file_is_the_c1v_generated_schema(self):
        sources = load(PINNED)
        self.assertEqual(sources["properties"]["_schema"]["const"], "module-3.ffbd.v1")
        with open(os.path.join(SKILL, "references", "sources.md")) as f:
            text = f.read()
        self.assertIn(SC.sha256_bytes(PINNED), text)
        self.assertIn("cfa37cd7", text)


class NotRun(Base):
    """A rule that could not be judged is a failing stage rule marked not_run, with the reason as its one evidence item."""

    def doc_of(self, checks, project=None, spec=None, page=None):
        """Run contract_check in this process with the given (check id, function) list."""
        p = project or Project(self.tmp)
        args = argparse.Namespace(docs=SC.copy_docs(p.copy), upstream={"data-flows": p.flows, "decomposition": p.plane},
                                  spec=spec, page=page)
        report = SC.Report("ffbd", SCRIPT, p.copy)
        with mock.patch.object(ffbd, "CONTRACT_CHECKS", checks), mock.patch.object(ffbd, "G1_RULES", []):
            ffbd.contract_check(args, report)
        return report.doc()

    def assert_not_run(self, rule, reason_part):
        self.assertIs(rule.get("not_run"), True, rule)
        self.assertEqual((rule["status"], rule["class"]), ("fail", "stage"))
        self.assertEqual(len(rule["evidence"]), 1)
        self.assertIn(reason_part, rule["evidence"][0])

    def test_k13_without_a_spec_is_not_run(self):
        def precedes(a):
            a["arrows"].append({"from": "F.1.1", "to": "F.1.2", "kind": "precedes"})
        r = Project(self.tmp, mutate=precedes).run_check(spec=False)
        self.assert_not_run(r.rules()["FFBD.K13"], "needs --spec")
        self.assertEqual(r.code, 1)

    def test_k15_without_a_spec_or_a_page_is_not_run(self):
        r = Project(self.tmp, plane=mini_plane("in_progress")).run_check(spec=False)
        self.assert_not_run(r.rules()["FFBD.K15"], "needs --spec or --page")

    def test_a_not_run_rule_counts_one_stage_failure(self):
        doc = self.doc_of([("K15", ffbd.k15)], project=Project(self.tmp, plane=mini_plane("in_progress")))
        self.assertEqual(doc["counts"], {"record_failures": 0, "stage_failures": 1})

    def test_the_report_with_a_not_run_rule_follows_the_schema(self):
        import jsonschema
        r = Project(self.tmp, plane=mini_plane("in_progress")).run_check(spec=False)
        jsonschema.validate(r.report, load(REPORT_SCHEMA))
        self.assertEqual(SC.report_problems(r.report), [])

    def test_a_rule_that_ran_and_failed_is_not_marked(self):
        def break_all(a):
            a["arrows"].append({"from": "F.1.1", "to": "F.1.2", "kind": "precedes"})
            a["arrows"].append({"from": "F.1.2", "to": "F.9.9", "kind": "trigger"})
            del next(f for f in a["functions"] if f["id"] == "F.1.2")["delves_to"]
        r = Project(self.tmp, mutate=break_all, changed=["F.1.2"]).run_check()
        self.assertGreater(len(r.failing()), 3)
        self.assertEqual([x["rule_id"] for x in r.report["rules"] if "not_run" in x and not G1_RULE.match(x["rule_id"])], [])
        self.assertEqual(r.rules()["FFBD.K13"]["status"], "fail")

    def test_a_passing_rule_is_never_marked(self):
        r = Project(self.tmp).run_check()
        self.assertEqual([x["rule_id"] for x in r.report["rules"] if "not_run" in x and not G1_RULE.match(x["rule_id"])], [])

    def test_a_gap_from_an_old_check_is_not_run(self):
        doc = self.doc_of([("K1", lambda m: ffbd.GAP("no --decomposition")), ("K2", ffbd.k2)])
        rules = {r["rule_id"]: r for r in doc["rules"]}
        self.assert_not_run(rules["FFBD.K1"], "no --decomposition")
        self.assertNotIn("not_run", rules["FFBD.K2"])

    def test_a_check_that_raises_is_not_run_with_its_error(self):
        def boom(m):
            raise KeyError("kind")
        doc = self.doc_of([("K4", boom), ("K7", ffbd.k7)])
        rules = {r["rule_id"]: r for r in doc["rules"]}
        self.assert_not_run(rules["FFBD.K4"], "could not read the copy: KeyError")
        self.assertNotIn("not_run", rules["FFBD.K7"])

    def test_a_per_record_rule_that_cannot_run_is_not_run_on_the_baseline_entry(self):
        def boom(m):
            raise TypeError("x")
        doc = self.doc_of([("K5", boom)])
        rules = {r["rule_id"]: r for r in doc["rules"]}
        self.assertEqual((rules["FFBD.K5"]["class"], rules["FFBD.K5"]["status"]), ("record", "pass"))
        self.assertNotIn("not_run", rules["FFBD.K5"])
        self.assert_not_run(rules["FFBD.K5.baseline"], "could not read the copy: TypeError")

    def test_a_missing_jsonschema_module_stays_bad_input(self):
        p = Project(self.tmp)
        with mock.patch.dict(sys.modules, {"jsonschema": None}):
            with self.assertRaises(SC.BadInput):
                self.doc_of([], project=p)

    def test_a_check_that_found_failures_is_not_marked_even_when_it_is_per_record(self):
        p = Project(self.tmp, extra_leaf=True, changed=["F.1.3"])
        doc = self.doc_of([("K5", ffbd.k5)], project=p, spec=p.spec_path)
        rules = {r["rule_id"]: r for r in doc["rules"]}
        self.assertEqual(rules["FFBD.K5"]["evidence"], ["F.1.3"])
        self.assertNotIn("not_run", rules["FFBD.K5"])


class MissingModule(Base):
    def test_a_missing_jsonschema_module_is_exit_2_and_no_report(self):
        p = Project(self.tmp)
        probe = subprocess.run([sys.executable, "-I", "-S", "-c", "import jsonschema"], capture_output=True)
        if probe.returncode == 0:
            self.skipTest("jsonschema is on the path even under -I -S")
        r = p.run_check(python=("-I", "-S"))
        self.assertEqual(r.code, 2, r.out + r.err)
        self.assertIsNone(r.report)
        self.assertIn("the jsonschema module is missing", r.err)

    def test_a_double_for_the_missing_module_raises_bad_input(self):
        p = Project(self.tmp)
        args = mock.Mock(docs=SC.copy_docs(p.copy), upstream={"data-flows": p.flows, "decomposition": p.plane},
                         spec=None, page=None)
        report = SC.Report("ffbd", SCRIPT, p.copy)
        with mock.patch.dict(sys.modules, {"jsonschema": None}):
            with self.assertRaises(SC.BadInput) as cm:
                ffbd.contract_check(args, report)
        self.assertIn("the jsonschema module is missing", str(cm.exception))
        with mock.patch.dict(sys.modules, {"jsonschema": None}):
            with self.assertRaises(SC.BadInput):
                ffbd.contract_apply([{"id": "F.1.1", "action": "add", "up": ["CR-1"], "body": {}}], mock.Mock())


class Apply(Base):
    """apply writes the delta file only when every record is valid."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, os.path.join(CHANGE, "scripts"))
        from test_change import Fixture
        self.f = Fixture(self.tmp)
        self.f.cr["entry_stages"] = ["ffbd"]
        self.manifest = os.path.join(self.tmp, "change-links-fix-20261114T000000Z.json")
        dump(self.manifest, self.f.manifest)
        dump(os.path.join(self.tmp, "change-request-CR-1-20261114T000000Z.json"), self.f.cr)

    def good(self, **kw):
        body = {"name": "Log the order", "type": "functional", "uncertainty": "green", "delves_to": None,
                "inputs": [{"kind": "data_flow", "ref": "DE.04"}], "outputs": [], "source_uc": "1", "source_cc": [],
                "design_calls": ["CR-1.a"], "note": "extra keys are ignored", "arrows": [{"from": "F.1.2", "to": "F.1.3", "kind": "trigger"}]}
        body.update(kw)
        return {"id": "F.1.3", "action": "add", "kind": "function", "up": ["CR-1"], "body": body}

    def apply(self, records):
        path = os.path.join(self.tmp, "records.json")
        dump(path, records)
        r = subprocess.run([sys.executable, SCRIPT, "apply", "--manifest", self.manifest, "--cr", "CR-1",
                            "--records", path, "--out-dir", self.tmp], capture_output=True, text=True)
        deltas = sorted(pathlib.Path(self.tmp).glob("change-delta-ffbd-CR-1-*.json"))
        return r.returncode, r.stdout, r.stderr, deltas

    def test_a_good_record_writes_the_delta_and_ignores_extra_keys(self):
        code, out, err, deltas = self.apply([self.good()])
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(len(deltas), 1)
        self.assertEqual(load(str(deltas[0]))["records"][0]["id"], "F.1.3")

    def test_a_missing_required_field_is_refused_and_named(self):
        rec = self.good()
        del rec["body"]["delves_to"]
        code, out, err, deltas = self.apply([rec])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(deltas, [])
        self.assertIn("F.1.3", out)
        self.assertIn("delves_to", out)

    def test_a_wrong_type_and_a_wrong_enum_are_named(self):
        code, out, err, deltas = self.apply([self.good(uncertainty="blue", name=7)])
        self.assertEqual((code, deltas), (1, []))
        self.assertIn("uncertainty", out)
        self.assertIn("name", out)

    def test_a_revise_record_is_checked_like_an_add(self):
        rec = self.good()
        rec["action"] = "revise"
        del rec["body"]["name"]
        code, out, _, deltas = self.apply([rec])
        self.assertEqual((code, deltas), (1, []))
        self.assertIn("name", out)

    def test_a_nested_error_names_its_path(self):
        code, out, _, _ = self.apply([self.good(inputs=[{"kind": "data_flow", "ref": "bad"}])])
        self.assertEqual(code, 1)
        self.assertIn("inputs", out)

    def test_the_id_is_checked_against_the_stage_scheme(self):
        rec = self.good()
        rec["id"] = "X.1"
        code, out, _, deltas = self.apply([rec])
        self.assertEqual((code, deltas), (1, []))
        self.assertIn("X.1", out)

    def test_an_arrow_record_gets_the_arrow_schema_and_a_stage_effect_only_the_shape_check(self):
        arrow = {"id": "ARW.1", "action": "add", "kind": "arrow", "up": ["CR-1"], "body": {"from": "F.1.1", "to": "F.1.2", "kind": "trigger"}}
        effect = {"id": "EFF.ffbd.CR-1", "action": "add", "kind": "stage_effect", "up": ["CR-1"],
                  "body": {"effect": "No function changes."}}
        code, out, err, deltas = self.apply([arrow, effect])
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(len(deltas), 1)

    def test_shape_problems_still_come_first(self):
        rec = self.good()
        del rec["up"]
        code, out, _, deltas = self.apply([rec])
        self.assertEqual((code, deltas), (1, []))
        self.assertIn("no up-links", out)

    def test_a_retire_record_needs_no_body(self):
        rec = {"id": "F.1.3", "action": "retire", "kind": "function", "up": ["CR-1"]}
        code, out, err, deltas = self.apply([rec])
        self.assertEqual((code, err), (0, ""), out)


@unittest.skipUnless(shutil.which("npx"), "npx is not installed")
class Draw(Base):
    def test_draw_writes_one_page_per_diagram_with_the_copy_hash(self):
        p = Project(self.tmp)
        out = os.path.join(self.tmp, "ffbd-20261115T000000Z.openflow.json")
        r = subprocess.run([sys.executable, SCRIPT, "draw", "--copy", p.copy, "--out", out],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        doc = load(out)
        self.assertEqual(doc["source_sha256"], SC.copy_sha256(p.copy))
        self.assertEqual([pg["name"] for pg in doc["pages"]],
                         ["F.0 Mini system", "F.1 Take the order", "F.2 Ship the order"])
        self.assertEqual(doc["name"], "Mini system FFBD")


class DrawText(Base):
    """The DSL text is built without Node, so these run everywhere."""

    def test_a_gate_with_no_home_diagram_does_not_stop_the_drawing(self):
        def orphan(a):
            a["logic_gates"].append({"id": "OR.1", "kind": "OR", "open_pos": "node OR.1", "close_pos": "node OR.1.close",
                                     "guard": "g", "purpose": "p"})
            a["arrows"] += [{"from": "OR.1", "to": "F.1.1", "kind": "trigger"}, {"from": "OR.1", "to": "F.2.1", "kind": "trigger"}]
        art = Project(self.tmp, mutate=orphan).art
        m = ffbd.Model(art, {"entries": []})
        self.assertNotIn("OR.1", m.home)
        text = ffbd.ofk(m, "F.1", "t")
        self.assertIn("or-1", text)

    def test_a_function_with_no_known_colour_is_drawn_grey(self):
        def blank(a):
            next(f for f in a["functions"] if f["id"] == "F.1.2")["uncertainty"] = "blue"
        art = Project(self.tmp, mutate=blank).art
        m = ffbd.Model(art, {"entries": []})
        self.assertIn('f-1-2 = "F.1.2 Price the order" [#eeeeee]', ffbd.ofk(m, "F.1", "t"))

    def test_the_pages_are_the_diagrams_that_have_arrows(self):
        pages = ffbd.draw_pages(Project(self.tmp).art)
        self.assertEqual([name for name, _ in pages], ["F.0 Mini system", "F.1 Take the order", "F.2 Ship the order"])
        self.assertTrue(all(text.startswith("flowchart") for _, text in pages))


def with_gate(open_node):
    """A closed OR gate on F.1 whose open end is spelled open_node, the bare id or OR.1.open."""
    def mutate(a):
        a["logic_gates"].append({"id": "OR.1", "kind": "OR", "open_pos": "node OR.1", "close_pos": "node OR.1.close",
                                 "guard": "g", "purpose": "p", "diagram": "F.1"})
        a["arrows"][:] = [x for x in a["arrows"] if (x["from"], x["to"]) != ("F.1.1", "F.1.2")]
        a["arrows"] += [{"from": "F.1.1", "to": open_node, "kind": "trigger"},
                        {"from": open_node, "to": "F.1.2", "kind": "trigger", "label": "yes"},
                        {"from": open_node, "to": "OR.1.close", "kind": "trigger", "label": "no"},
                        {"from": "OR.1.close", "to": "F.1.2", "kind": "trigger"}]
    return mutate


class OpeningNodeSpelling(Base):
    def test_a_gate_opened_at_its_dot_open_node_passes_the_same_checks_as_the_bare_id(self):
        bare = Project(self.tmp, mutate=with_gate("OR.1")).run_check()
        spelled = Project(os.path.join(self.tmp, "b"), mutate=with_gate("OR.1.open")).run_check()
        self.assertEqual(sorted(bare.failing()), sorted(spelled.failing()))

    def test_a_dot_open_arrow_end_is_a_known_node_for_k4(self):
        spelled = Project(self.tmp, mutate=with_gate("OR.1.open")).run_check()
        self.assertNotIn("FFBD.K4", spelled.failing())

    def test_a_gate_opened_at_its_dot_open_node_is_not_reported_unopened(self):
        spelled = Project(self.tmp, mutate=with_gate("OR.1.open")).run_check()
        self.assertNotIn("FFBD.K6", spelled.failing())


class BuildCanBeRetried(Base):
    def setUp(self):
        super().setUp()
        self.spec, self.flows = os.path.join(self.tmp, "spec.json"), os.path.join(self.tmp, "flows.json")
        self.plane, self.out = os.path.join(self.tmp, "plane.json"), os.path.join(self.tmp, "out")
        dump(self.spec, mini_spec())
        dump(self.flows, mini_flows())
        dump(self.plane, mini_plane())

    def build(self):
        argv = [sys.executable, SCRIPT, "build", "--spec", self.spec, "--flows", self.flows,
                "--decomposition", self.plane, "--out", self.out]
        return subprocess.run(argv, capture_output=True, text=True)

    def test_a_build_that_fails_on_the_decomposition_leaves_no_ffbd_file_behind(self):
        with open(self.plane, "w") as f:
            f.write("{not json")
        failed = self.build()
        self.assertNotEqual(failed.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.out, "ffbd-v1.json")), failed.stdout + failed.stderr)

    def test_a_build_retried_into_the_same_folder_after_a_failure_succeeds(self):
        with open(self.plane, "w") as f:
            f.write("{not json")
        self.build()
        dump(self.plane, mini_plane())
        retry = self.build()
        self.assertEqual(retry.returncode, 0, retry.stdout + retry.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.out, "ffbd-v1.json")))

    def test_a_build_still_refuses_to_overwrite_a_finished_build(self):
        self.assertEqual(self.build().returncode, 0)
        before = load(os.path.join(self.out, "ffbd-v1.json"))
        again = self.build()
        self.assertEqual(again.returncode, 3, again.stdout + again.stderr)
        self.assertEqual(load(os.path.join(self.out, "ffbd-v1.json")), before)


if __name__ == "__main__":
    unittest.main()
