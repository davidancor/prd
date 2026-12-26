"""Tests for skills/interface-contract/scripts/interface_contract.py."""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import interface_contract as IC

CLEAN_SPEC = os.path.join(HERE, "fixtures", "clean", "spec.json")
CLEAN_API = os.path.join(HERE, "fixtures", "clean", "api-design-v1.json")


def _load_json(path):
    with open(path) as f:
        return json.load(f)


def _write_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


def _rule_map(report):
    return {r["rule_id"]: r for r in report["rules"]}


class InterfaceContractTests(unittest.TestCase):
    def _build_clean(self, tmp, upstream=None):
        argv = ["build", "--spec", CLEAN_SPEC, "--out-dir", tmp, "--stamp", "20261201T120000Z"]
        if upstream:
            argv.extend(["--upstream", f"api-design={upstream}"])
        rc = IC.main(argv)
        self.assertEqual(rc, 0)
        return (
            os.path.join(tmp, "interface-contract-20261201T120000Z.json"),
            os.path.join(tmp, "interface-contract-20261201T120000Z.md"),
        )

    def _run_check(self, contract_path, tmp, **opts):
        report_path = os.path.join(tmp, f"report-{len(os.listdir(tmp))}.json")
        argv = ["check", "--copy", contract_path, "--report", report_path]
        if opts.get("md_path"):
            argv.extend(["--markdown", opts["md_path"]])
        if opts.get("upstream"):
            argv.extend(["--upstream", f"api-design={opts['upstream']}"])
        if opts.get("require_upstream"):
            argv.append("--require-upstream")
        rc = IC.main(argv)
        return rc, _load_json(report_path)

    def test_clean_standalone_build_and_check_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            rc, rep = self._run_check(jpath, tmp, md_path=mpath)
            self.assertEqual(rc, 0)
            self.assertEqual(rep["verdict"], "pass")
            self.assertEqual(rep["counts"], {"record_failures": 0, "stage_failures": 0})

    def test_clean_upstream_aligned_build_and_check_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp, upstream=CLEAN_API)
            rc, rep = self._run_check(jpath, tmp, md_path=mpath, upstream=CLEAN_API)
            self.assertEqual(rc, 0)
            self.assertEqual(rep["verdict"], "pass")

    def test_upstream_build_autofills_route_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = _load_json(CLEAN_SPEC)
            spec["routes"][0] = {"operation_id": "TKT.001"}
            spath = os.path.join(tmp, "spec.json")
            _write_json(spath, spec)
            rc = IC.main([
                "build", "--spec", spath, "--upstream", f"api-design={CLEAN_API}",
                "--out-dir", tmp, "--stamp", "20261201T120001Z",
            ])
            self.assertEqual(rc, 0)
            out = _load_json(os.path.join(tmp, "interface-contract-20261201T120001Z.json"))
            r0 = out["routes"][0]
            self.assertEqual(r0["method"], "POST")
            self.assertEqual(r0["path"], "/v1/tickets/escalate")
            self.assertEqual(r0["success_status"], 200)
            self.assertEqual(r0["error_statuses"], [400, 403, 404, 409])

    def test_build_refuses_overwrite_and_draw_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._build_clean(tmp)
            rc_dup = IC.main([
                "build", "--spec", CLEAN_SPEC, "--out-dir", tmp, "--stamp", "20261201T120000Z"
            ])
            self.assertEqual(rc_dup, 2)
            rc_draw = IC.main([
                "draw", "--copy", os.path.join(tmp, "interface-contract-20261201T120000Z.json"),
                "--out", os.path.join(tmp, "interface-contract-20261201T120000Z.openflow.json"),
            ])
            self.assertEqual(rc_draw, 2)

    def test_export_produces_matching_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, _ = self._build_clean(tmp)
            rc = IC.main(["export", "--copy", jpath, "--out-dir", tmp, "--stamp", "20261201T120002Z"])
            self.assertEqual(rc, 0)
            mpath = os.path.join(tmp, "interface-contract-20261201T120002Z.md")
            rc_chk, rep = self._run_check(jpath, tmp, md_path=mpath)
            self.assertEqual(rc_chk, 0)
            self.assertEqual(_rule_map(rep)["IC.R8"]["status"], "pass")

    def test_r1_fails_on_bad_schema_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["contract_version"] = "2"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["IC.R1"]["status"], "fail")

    def test_r2_fails_when_non_existing_route_lacks_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            del doc["schemas"]["TKT.001.response.200"]
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertIn("TKT.001", _rule_map(rep)["IC.R2.baseline"]["evidence"])

    def test_r3_fails_on_missing_strict_or_nullable_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            del doc["schemas"]["TKT.001.request"]["strict"]
            doc["schemas"]["TKT.001.response.200"]["properties"]["escalated_at"] = "iso8601"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            ev = _rule_map(rep)["IC.R3.baseline"]["evidence"]
            self.assertIn("TKT.001.request", ev)
            self.assertIn("TKT.001.response.200", ev)

    def test_r4_fails_on_unknown_op_and_bad_standin_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["grants_and_standins"]["principals"][0]["operations"].append("TKT.999")
            doc["grants_and_standins"]["standin_endpoints"][0]["path"] = "no-leading-slash"
            del doc["grants_and_standins"]["standin_endpoints"][0]["content_type"]
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            ev = _rule_map(rep)["IC.R4.baseline"]["evidence"]
            self.assertIn("principal:service:dispatcher", ev)
            self.assertIn("standin:pager-webhook", ev)

    def test_r5_bans_css_and_dom_selectors_in_test_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["ui_hooks"]["test_ids"]["escalate_button"] = '[data-action-id="1"] > button.primary'
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertIn("/tickets#escalate_button", _rule_map(rep)["IC.R5.baseline"]["evidence"])

    def test_r6_blocks_leaked_behavioral_assertions(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["expected_behavior"] = "must return when ticket is already closed"
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            self.assertEqual(_rule_map(rep)["IC.R6"]["status"], "fail")

    def test_r7_catches_upstream_path_and_type_contradictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            doc = _load_json(jpath)
            doc["routes"][0]["path"] = "/v1/tickets/wrong"
            doc["schemas"]["TKT.001.request"]["properties"]["workspace_id"] = "integer"
            doc["grants_and_standins"]["consumed_operations"].append("TKT.404")
            bad = os.path.join(tmp, "bad.json")
            _write_json(bad, doc)
            rc, rep = self._run_check(bad, tmp, md_path=mpath, upstream=CLEAN_API)
            self.assertEqual(rc, 1)
            ev = " ".join(_rule_map(rep)["IC.R7"]["evidence"])
            self.assertIn("TKT.001: path", ev)
            self.assertIn("TKT.001.request.workspace_id", ev)
            self.assertIn("consumed_operations.TKT.404", ev)

    def test_r7_catches_missing_required_field_in_openapi_style_upstream(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            api_doc = _load_json(CLEAN_API)
            api_doc["operations"][0]["request"] = {
                "type": "object",
                "properties": {
                    "workspace_id": {"type": "string"},
                    "ticket_id": {"type": "string"},
                    "state": {"type": "string"},
                },
                "required": ["workspace_id", "ticket_id", "state"],
            }
            api_path = os.path.join(tmp, "api-openapi-style.json")
            _write_json(api_path, api_doc)
            rc, rep = self._run_check(jpath, tmp, md_path=mpath, upstream=api_path)
            self.assertEqual(rc, 1)
            ev = " ".join(_rule_map(rep)["IC.R7"]["evidence"])
            self.assertIn("TKT.001.request.state: required in upstream api-design, missing in contract", ev)

    def test_r8_not_run_without_markdown_and_fails_on_stale_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            rc_nr, rep_nr = self._run_check(jpath, tmp)
            self.assertEqual(rc_nr, 1)
            self.assertTrue(_rule_map(rep_nr)["IC.R8"].get("not_run"))

            stale = os.path.join(tmp, "stale.md")
            with open(stale, "w") as f:
                f.write("# Stale\n\nCounts: routes=99, schemas=0\n")
            rc_bad, rep_bad = self._run_check(jpath, tmp, md_path=stale)
            self.assertEqual(rc_bad, 1)
            self.assertEqual(_rule_map(rep_bad)["IC.R8"]["status"], "fail")

    def test_apply_validates_record_ids_and_route_body(self):
        good = [{
            "id": "IC.RT.TKT.001",
            "action": "add",
            "up": ["API.001"],
            "body": {
                "operation_id": "TKT.001",
                "method": "POST",
                "path": "/v1/tickets/escalate",
                "query_params": [],
                "success_status": 200,
                "error_statuses": [400],
            },
        }]
        self.assertEqual(IC.validate_apply(good, None), [])

        bad = copy.deepcopy(good)
        bad[0]["id"] = "BARE.001"
        self.assertTrue(IC.validate_apply(bad, None))

    SCRIPT_ROUTE = {
        "operation_id": "TKT.CLI.001",
        "kind": "script",
        "command": "tickets escalate",
        "arguments": [{"name": "--ticket-id", "required": True}, {"name": "--dry-run", "required": False}],
        "exit_codes": [{"code": 0, "meaning": "The ticket was escalated."}, {"code": 2, "meaning": "The ticket id is unknown."}],
        "output": "One line, ESCALATED followed by the ticket id.",
    }
    FILE_ROUTE = {"operation_id": "TKT.FILE.001", "kind": "file", "path": "out/escalations", "schema": "tickets.escalations.v1"}

    def _build_spec_with(self, tmp, routes=(), standins=()):
        spec = _load_json(CLEAN_SPEC)
        spec["routes"] += copy.deepcopy(list(routes))
        spec["grants_and_standins"]["standin_endpoints"] += copy.deepcopy(list(standins))
        spath = os.path.join(tmp, "spec.json")
        _write_json(spath, spec)
        rc = IC.main(["build", "--spec", spath, "--out-dir", tmp, "--stamp", "20261201T120000Z"])
        self.assertEqual(rc, 0)
        return (os.path.join(tmp, "interface-contract-20261201T120000Z.json"),
                os.path.join(tmp, "interface-contract-20261201T120000Z.md"))

    def test_check_passes_a_contract_with_a_script_route_and_a_file_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_spec_with(tmp, routes=[self.SCRIPT_ROUTE, self.FILE_ROUTE])
            rc, rep = self._run_check(jpath, tmp, md_path=mpath)
            self.assertEqual(rep["verdict"], "pass", [r for r in rep["rules"] if r["status"] == "fail"])
            self.assertEqual(rc, 0)

    def test_check_fails_a_script_route_with_no_exit_codes_and_names_the_field(self):
        script = {k: v for k, v in self.SCRIPT_ROUTE.items() if k != "exit_codes"}
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_spec_with(tmp, routes=[script])
            rc, rep = self._run_check(jpath, tmp, md_path=mpath)
            self.assertEqual(rc, 1)
            evidence = " ".join(e for r in rep["rules"] if r["status"] == "fail" for e in r.get("evidence", []))
            self.assertIn("exit_codes", evidence)

    def test_check_passes_a_file_stand_in_with_a_path_and_a_schema(self):
        standin = {"name": "escalation-log", "kind": "file", "path": "out/escalations", "schema": "tickets.escalations.v1"}
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_spec_with(tmp, standins=[standin])
            rc, rep = self._run_check(jpath, tmp, md_path=mpath)
            self.assertEqual(rep["verdict"], "pass", [r for r in rep["rules"] if r["status"] == "fail"])
            self.assertEqual(rc, 0)

    def test_apply_accepts_a_script_route_record(self):
        record = [{"id": "IC.RT.TKT.CLI.001", "action": "add", "up": ["API.001"], "body": copy.deepcopy(self.SCRIPT_ROUTE)}]
        self.assertEqual(IC.validate_apply(record, None), [])

    def test_apply_reports_a_route_record_whose_body_names_another_operation(self):
        record = [{"id": "IC.RT.TKT.CLI.001", "action": "revise", "up": ["API.001"], "body": {**self.SCRIPT_ROUTE, "operation_id": "TKT.CLI.002"}}]
        problems = IC.validate_apply(record, None)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("IC.RT.TKT.CLI.001:") and "TKT.CLI.002" in problems[0], problems)

    def test_check_through_the_command_the_fold_runs_reports_ic_r7_not_run_without_an_api_design(self):
        with open(os.path.join(SKILL_DIR, "..", "change", "stages.json")) as f:
            entry = next(s for s in json.load(f)["stages"] if s["id"] == "interface-contract")
        with tempfile.TemporaryDirectory() as tmp:
            jpath, mpath = self._build_clean(tmp)
            report = os.path.join(tmp, "bad.json")
            fill = {"{python}": sys.executable, "{script}": os.path.join(HERE, "interface_contract.py"),
                    "{copy}": jpath, "{report}": report}
            cmd = [fill.get(x, x) for x in entry["check_command"]] + ["--markdown", mpath]
            subprocess.run(cmd, capture_output=True, text=True)
            self.assertTrue(_rule_map(_load_json(report))["IC.R7"].get("not_run"))

    def test_no_private_project_strings_in_skill_directory(self):
        forbidden = [
            re.compile(r"\b" + "".join(["o", "a", "f"]) + r"\b", re.IGNORECASE),
            re.compile("".join(["glp", "helper"]), re.IGNORECASE),
            re.compile(r"\b" + "".join(["ka", "sa"]) + r"\b", re.IGNORECASE),
            re.compile(r"\b" + "".join(["c1", "v"]) + r"\b", re.IGNORECASE),
        ]
        self_path = os.path.abspath(__file__)
        hits = []
        for root, _, files in os.walk(SKILL_DIR):
            if "__pycache__" in root:
                continue
            for name in files:
                fpath = os.path.join(root, name)
                if os.path.abspath(fpath) == self_path:
                    continue
                with open(fpath, errors="ignore") as f:
                    text = f.read()
                for pat in forbidden:
                    if pat.search(text):
                        hits.append(f"{os.path.relpath(fpath, SKILL_DIR)}: matched {pat.pattern}")
        self.assertEqual(hits, [], "Private project strings leaked into plugin skill: " + "; ".join(hits))


if __name__ == "__main__":
    unittest.main()
