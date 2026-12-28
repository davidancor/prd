"""Tests for module-7c version 2 contract reader, OpenAPI bijection, bindings, and offline ZIP import."""
import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
VP_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "verification-pack", "scripts"))
SP_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "slice-plans", "scripts"))
CHANGE_SCRIPTS = os.path.normpath(os.path.join(SKILL_DIR, "..", "change", "scripts"))
for p in (HERE, VP_SCRIPTS, SP_SCRIPTS, CHANGE_SCRIPTS):
    if p not in sys.path:
        sys.path.insert(0, p)

import interface_contract as IC  # noqa: E402
from bundle_importer import inspect_bundle  # noqa: E402
import slice_plans as SP  # noqa: E402
import stage_contract as SC  # noqa: E402
import verification_pack as VP  # noqa: E402


def _read_json(path):
    with open(path) as f:
        return json.load(f)


def _write_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


def _meridian_schemas(bodyless_delete):
    schemas = {
        "IC-01.request": {
            "name": "IC-01.request", "strict": True,
            "required": ["request_id", "invoice_id"], "nullable": ["memo"],
            "properties": {
                "request_id": {"type": "string", "format": "uuid"},
                "invoice_id": {"type": "string", "format": "uuid"},
                "memo": {"type": "string"},
            },
        },
        "IC-02.request": {
            "name": "IC-02.request", "strict": True, "required": ["entry_id"], "nullable": [],
            "properties": {"entry_id": {"type": "string"}},
        },
        "IC-03.request": {
            "name": "IC-03.request", "strict": True, "required": ["charge_id"], "nullable": [],
            "properties": {"charge_id": {"type": "string"}},
        },
        "IC-03.response": {
            "name": "IC-03.response", "strict": True, "required": ["status"], "nullable": [],
            "properties": {"status": {"type": "string"}},
        },
    }
    if not bodyless_delete:
        schemas["IC-01.response"] = {
            "name": "IC-01.response", "strict": True, "required": ["status", "data"], "nullable": [],
            "properties": {"status": {"type": "string"}, "data": {"type": "object"}},
        }
    return schemas


def _meridian_routes(auth_scheme, bodyless_delete):
    auth_req = auth_scheme not in ("none", "in-process")
    return [
        {
            "contract_id": "IC-01", "interface_id": "IF-01", "kind": "http",
            "method": "DELETE" if bodyless_delete else "POST",
            "path_or_entrypoint": "/api/v1/ss1/delete-invoice" if bodyless_delete else "/api/v1/ss1/submit-invoice",
            "producer_subsystem": "SS1", "consumer_subsystem": "SS2",
            "auth_scheme": auth_scheme, "auth_required": auth_req, "idempotent": bodyless_delete,
            "success_status": 204 if bodyless_delete else 201,
            "request_schema_ref": "IC-01.request", "response_schema_ref": None if bodyless_delete else "IC-01.response",
            "error_codes": ["ERR_401", "ERR_409"], "p95_budget_ms": 250,
        },
        {
            "contract_id": "IC-02", "interface_id": "IF-02", "kind": "event",
            "path_or_entrypoint": "JournalEntry", "producer_subsystem": "SS2", "consumer_subsystem": "SS3",
            "auth_scheme": "in-process", "auth_required": False, "idempotent": True,
            "request_schema_ref": "IC-02.request", "response_schema_ref": "IC-02.request",
            "error_codes": ["ERR_DLQ"], "p95_budget_ms": 100,
        },
        {
            "contract_id": "IC-03", "interface_id": "EXT-01", "kind": "http",
            "method": "POST", "path_or_entrypoint": "/api/v1/ss2/charge-settlement",
            "producer_subsystem": "SS2", "consumer_subsystem": "Settlement Processor",
            "auth_scheme": auth_scheme, "auth_required": auth_req, "idempotent": True,
            "success_status": 200, "request_schema_ref": "IC-03.request", "response_schema_ref": "IC-03.response",
            "error_codes": ["ERR_502"], "p95_budget_ms": 400,
        },
    ]


def _meridian_operations(auth_scheme, bodyless_delete):
    auth_req = auth_scheme not in ("none", "in-process")
    principals = ["subsystem:gateway-api"] if auth_req else []
    first_method = "DELETE" if bodyless_delete else "POST"
    first_path = "/api/v1/ss1/delete-invoice" if bodyless_delete else "/api/v1/ss1/submit-invoice"
    first_status = 204 if bodyless_delete else 201
    first_resp = None if bodyless_delete else "IC-01.response"
    return [
        {
            "contract_id": "IC-01",
            "transport_and_auth": {"kind": "http", "method": first_method, "path_or_entrypoint": first_path, "auth_scheme": auth_scheme, "auth_required": auth_req, "principals": principals},
            "request_and_response": {"success_status": first_status, "request_schema_ref": "IC-01.request", "response_schema_ref": first_resp},
            "errors_and_retries": {"error_codes": ["ERR_401", "ERR_409"], "idempotent": bodyless_delete, "idempotency_key": "request_id", "max_attempts": 3, "timeout_ms": 1000},
            "sla_and_verification": {"p95_budget_ms": 250, "availability_pct": 99.95},
            "state_invariants": ["Each invoice ID is committed once."],
            "traceability": {"interface_id": "IF-01", "data_elements": ["DE.01"], "nfr_ids": ["NFR.01"]},
        },
        {
            "contract_id": "IC-02",
            "transport_and_auth": {"kind": "event", "path_or_entrypoint": "JournalEntry", "auth_scheme": "in-process", "auth_required": False, "principals": []},
            "request_and_response": {"request_schema_ref": "IC-02.request", "response_schema_ref": "IC-02.request"},
            "errors_and_retries": {"error_codes": ["ERR_DLQ"], "idempotent": True, "idempotency_key": "entry_id", "max_attempts": 5, "timeout_ms": 500},
            "sla_and_verification": {"p95_budget_ms": 100, "availability_pct": 99.95},
            "state_invariants": ["Journal entries preserve double-entry balance."],
            "traceability": {"interface_id": "IF-02", "data_elements": ["DE.02"], "nfr_ids": ["NFR.01"]},
        },
        {
            "contract_id": "IC-03",
            "transport_and_auth": {"kind": "http", "method": "POST", "path_or_entrypoint": "/api/v1/ss2/charge-settlement", "auth_scheme": auth_scheme, "auth_required": auth_req, "principals": principals},
            "request_and_response": {"success_status": 200, "request_schema_ref": "IC-03.request", "response_schema_ref": "IC-03.response"},
            "errors_and_retries": {"error_codes": ["ERR_502"], "idempotent": True, "idempotency_key": "charge_id", "max_attempts": 3, "timeout_ms": 1500},
            "sla_and_verification": {"p95_budget_ms": 400, "availability_pct": 99.95},
            "state_invariants": ["Charge settlements carry an idempotency key."],
            "traceability": {"interface_id": "EXT-01", "data_elements": ["DE.03"], "nfr_ids": ["NFR.02"]},
        },
    ]


def _meridian_ledger_v2(auth_scheme="bearer-jwt", bodyless_delete=False):
    auth_req = auth_scheme not in ("none", "in-process")
    principals = [{
        "principal": "subsystem:gateway-api",
        "allowed_contracts": ["IC-01", "IC-03"],
        "scopes": ["write:invoices", "write:charges"],
    }] if auth_req else []
    return {
        "_schema": "module-7c.interface-contract.v1", "contract_version": "2",
        "project_id": "77", "project_name": "Meridian Ledger",
        "produced_at": "2026-12-20T00:00:00.000Z", "produced_by": "interface-contract-builder",
        "_upstream_refs": {
            "n2_chart": "n2_chart_v1", "interface_specs": "interface_specs_v1",
            "recommendation": "recommendation_json", "tech_stack": "tech_stack", "database_schema": "database_schema",
        },
        "story_ids": ["US-01", "US-02"],
        "routes": _meridian_routes(auth_scheme, bodyless_delete),
        "operations": _meridian_operations(auth_scheme, bodyless_delete),
        "schemas": _meridian_schemas(bodyless_delete),
        "grants_and_standins": {
            "principals": principals,
            "consumed_operations": [{"contract_id": "IC-03", "external_system": "Settlement Processor", "standin_endpoint": "http://127.0.0.1:4010/mock/stripe/charges"}],
            "event_types": [{"event_name": "JournalEntry", "schema_ref": "IC-02.request", "delivery": "at_least_once"}],
        },
        "ui_hooks": [{"hook_id": "HK-01", "test_id": "invoice-submit-btn", "route_path": "/invoices", "element_role": "trigger", "linked_contract_id": "IC-01"}],
    }


def _openapi_security(auth_scheme):
    table = {
        "bearer-jwt": ({"bearerAuth": {"type": "http", "scheme": "bearer"}}, [{"bearerAuth": []}]),
        "session-cookie": ({"cookieAuth": {"type": "apiKey", "in": "cookie", "name": "sid"}}, [{"cookieAuth": []}]),
        "mtls": ({"mtlsAuth": {"type": "mutualTLS"}}, [{"mtlsAuth": []}]),
    }
    return table.get(auth_scheme, ({}, []))


def _openapi_json_schema(sc):
    props = copy.deepcopy(sc["properties"])
    for name in sc["nullable"]:
        props[name]["type"] = [props[name]["type"], "null"]
    return {"type": "object", "required": list(sc["required"]), "properties": props}


def _matching_openapi(contract):
    sec_defs, sec_req = _openapi_security(contract["routes"][0]["auth_scheme"])
    paths = {}
    for r in contract["routes"]:
        if r["kind"] != "http":
            continue
        resp_entry = {"description": "ok"}
        if r["response_schema_ref"] is not None:
            resp_entry["content"] = {"application/json": {"schema": _openapi_json_schema(contract["schemas"][r["response_schema_ref"]])}}
        req_schema = _openapi_json_schema(contract["schemas"][r["request_schema_ref"]])
        paths.setdefault(r["path_or_entrypoint"], {})[r["method"].lower()] = {
            "operationId": r["contract_id"], "security": sec_req,
            "requestBody": {"content": {"application/json": {"schema": req_schema}}},
            "responses": {str(r["success_status"]): resp_entry},
        }
    return {
        "openapi": "3.1.0", "info": {"title": "Meridian Ledger", "version": "1.0.0"},
        "components": {"securitySchemes": sec_defs}, "paths": paths,
    }


def _sample_vp_doc(c_sha, suite_sha):
    return {
        "_schema": "prd.verification-pack.v1", "app_slug": "meridian-ledger", "app_name": "Meridian Ledger",
        "status": "design-seed", "harness_name": "browser and HTTP client",
        "interface_contract": {"version": "2", "sha256": c_sha},
        "acceptance_suite": {
            "suite_sha": suite_sha,
            "binding_map": [
                {"test_row_id": "TR-1", "obligation_id": "OBL-US-01-AC-1", "test_sha": "1" * 64, "source_kind": "story_ac", "source_ref": "US-01#AC-1", "verify_kind": "design_test"},
                {"test_row_id": "TR-2", "obligation_id": "OBL-IF-02", "test_sha": "2" * 64, "source_kind": "interface_spec", "source_ref": "IF-02", "verify_kind": "design_test"},
            ],
        },
        "runtime_slots": {
            "launch_command": "BIND_ON_FIRST_BOOT", "readiness_signal": "BIND_ON_FIRST_BOOT",
            "doctor_command": "BIND_ON_FIRST_BOOT", "cleanup_command": "BIND_ON_FIRST_BOOT", "evidence_dir": "BIND_ON_FIRST_BOOT",
        },
        "test_bindings": [
            {"test_row_id": "TR-1", "surface": "api", "operation_id": "IC-01", "disposition": None},
            {"test_row_id": "TR-2", "surface": "event", "operation_id": "IC-02", "disposition": None},
        ],
        "features": [{
            "id": "VP.FT.submit-invoice", "slug": "submit-invoice", "title": "Submit invoice",
            "summary": "Submit and persist an invoice", "use_case_ids": ["UC-01"],
            "sub_features": [{"id": "submit-main", "description": "Submit invoice", "test_row_ids": ["TR-1", "TR-2"], "verdict": "NOT_YET_VERIFIED"}],
            "entry_points": [{"label": "Submit invoice", "operation_id": "IC-01"}],
            "preconditions": ["App running"],
            "steps": [{"label": "IC-01", "action": "POST /api/v1/ss1/submit-invoice", "handle_kind": "operation_id", "handle": "IC-01", "observable_result": "201 Created"}],
            "gotchas": [],
        }],
        "formal_verification_candidates": [],
    }


def _sample_sp_doc(c_sha, suite_sha, vp_sha):
    return {
        "_schema": "prd.slice-plans.v1", "project": "Meridian Ledger",
        "interface_contract": {"version": "2", "sha256": c_sha}, "verification_pack": {"version": "1", "sha256": vp_sha},
        "acceptance_suite": {"suite_sha": suite_sha},
        "handoff_contract": {
            "day0_freeze": {"freeze_before_wave_1": True, "contract_path": "interface-contract.json", "verification_pack_path": "verification-pack.json"},
            "pivot_policy": {"contract_first_change_impact": True, "impact_command": "python3 skills/change/scripts/impact.py --manifest <m> --cr <cr>"},
            "ux_audit": {"adversarial_buyer_agent": "independent-buyer-reviewer", "builder_self_approval_forbidden": True},
            "integration_sweep": {"cross_lane_enabled": True, "runs_after_each_wave": True, "command": "python3 -m pytest tests/integration -q"},
            "clock_ticks": {"virtual_clock_required": True, "offsets": ["+24h", "+7d", "+14d"]},
            "ssr_budget": {"max_sequential_rounds": 2, "enforced_in_ci": True},
            "qa_tenant_isolation": {"forbid_shared_or_prod_tenants": True, "dedicated_tenant_prefix": "qa-meridian-", "teardown_on_exit": True},
            "vm_dispatch": {"fail_closed": True, "on_runner_unavailable": "abort", "require_zero_exit_and_artifact_proof": True},
        },
        "slices": [
            {
                "id": "SL.0", "title": "Scaffold", "slice_kind": "scaffold", "layer_scope": "scaffold",
                "depends_on": [], "use_case_ids": [], "feature_slugs": [], "acceptance_test_ids": [],
                "interface_contract_ops": [], "ui_hooks": [], "shared_infra_refs": ["db"],
                "new_tables_count": 1, "new_operations_count": 0, "reuse_ratio": 0.0,
                "prebuild_contract_and_tests_required": True, "grounds_verification_skill": True,
                "build_steps": [{"layer": "scaffold", "summary": "Boot"}], "external_checks": [],
            },
            {
                "id": "SL.1", "title": "Path 1", "slice_kind": "core_spine", "layer_scope": "vertical_path",
                "depends_on": ["SL.0"], "use_case_ids": ["UC-01"], "feature_slugs": ["submit-invoice"],
                "acceptance_test_ids": ["TR-1", "TR-2"], "interface_contract_ops": ["IC-01", "IC-02"],
                "ui_hooks": ["invoice-submit-btn"], "shared_infra_refs": ["auth"],
                "new_tables_count": 0, "new_operations_count": 2, "reuse_ratio": 0.0,
                "prebuild_contract_and_tests_required": True, "grounds_verification_skill": False,
                "build_steps": [
                    {"layer": "schema", "summary": "Tables"}, {"layer": "api", "summary": "Routes"},
                    {"layer": "ui", "summary": "Screen"}, {"layer": "acceptance_flow", "summary": "Run TR-1 and TR-2"},
                    {"layer": "feature_map", "summary": "Record"},
                ],
                "external_checks": [],
            },
        ],
        "deferred": [],
    }


def _write_zip_entries(zip_path, entries):
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def _meridian_bundle_entries():
    contract = _meridian_ledger_v2()
    openapi = _matching_openapi(contract)
    c_bytes = (json.dumps(contract, indent=2) + "\n").encode("utf-8")
    o_bytes = (json.dumps(openapi, indent=2) + "\n").encode("utf-8")
    c_sha = SC.sha256_canonical(contract)
    cov_bytes = (json.dumps({
        "suite_sha": "b" * 64, "interface_contract": {"version": "2", "sha256": c_sha},
        "stories_total": 2, "hitl_count": 0,
    }, indent=2) + "\n").encode("utf-8")
    manifest_bytes = (json.dumps({
        "project_id": 77, "team_id": 1, "generated_at": "2026-12-20T00:00:00.000Z", "bundle_version": "v2",
        "artifacts": [{"kind": "interface_contract_v1", "status": "ready", "sha256": c_sha, "bundle_path": "interface_contract_v1.json", "bytes_size": len(c_bytes)}],
    }, indent=2) + "\n").encode("utf-8")
    return contract, {"manifest.json": manifest_bytes, "interface_contract_v1.json": c_bytes, "openapi.json": o_bytes, "tests/acceptance/coverage.json": cov_bytes}


class Module7cContractAndBundleTests(unittest.TestCase):
    def test_meridian_ledger_v2_auth_modes_and_bodyless_204_pass(self):
        for auth, bodyless in (("bearer-jwt", False), ("session-cookie", False), ("mtls", True)):
            with self.subTest(auth=auth, bodyless=bodyless), tempfile.TemporaryDirectory() as tmp:
                contract = _meridian_ledger_v2(auth_scheme=auth, bodyless_delete=bodyless)
                cpath, opath = os.path.join(tmp, "interface_contract_v1.json"), os.path.join(tmp, "openapi.json")
                _write_json(cpath, contract)
                _write_json(opath, _matching_openapi(contract))
                self.assertEqual(IC.main(["export", "--copy", cpath, "--out-dir", tmp, "--stamp", "20261220T120000Z"]), 0)
                mpath = os.path.join(tmp, "interface-contract-20261220T120000Z.md")
                rep_path = os.path.join(tmp, "report.json")
                rc = IC.main(["check", "--copy", cpath, "--report", rep_path, "--markdown", mpath, "--upstream", f"openapi={opath}"])
                rep = _read_json(rep_path)
                self.assertEqual(rc, 0, rep)
                self.assertEqual(rep["verdict"], "pass")

    def test_rejects_event_in_openapi_bad_204_body_and_auth_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _meridian_ledger_v2()
            openapi = _matching_openapi(contract)
            openapi["paths"]["JournalEntry"] = {"post": {"responses": {"200": {"description": "bad"}}}}
            openapi["paths"]["/api/v1/ss1/submit-invoice"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]["invoice_id"] = {"type": "integer"}
            cpath, opath, rpath = os.path.join(tmp, "interface_contract_v1.json"), os.path.join(tmp, "openapi.json"), os.path.join(tmp, "report.json")
            _write_json(cpath, contract)
            _write_json(opath, openapi)
            self.assertEqual(IC.main(["check", "--copy", cpath, "--report", rpath, "--upstream", f"openapi={opath}"]), 1)
            r7 = next(r for r in _read_json(rpath)["rules"] if r["rule_id"] == "IC.R7")
            ev = " ".join(r7["evidence"])
            self.assertIn("JournalEntry", ev)
            self.assertIn("IC-01.request.invoice_id", ev)

    def test_legacy_v1_fails_verification_by_default_and_allows_explicit_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = copy.deepcopy(_meridian_ledger_v2())
            legacy["contract_version"] = "1"
            del legacy["operations"]
            for r in legacy["routes"]:
                r.pop("auth_scheme", None)
                r.pop("success_status", None)
                if r["kind"] == "event":
                    r["kind"] = "script"
            cpath = os.path.join(tmp, "legacy.json")
            _write_json(cpath, legacy)
            self.assertEqual(IC.main(["check", "--copy", cpath, "--report", os.path.join(tmp, "rep-strict.json")]), 1)
            mpath = os.path.join(tmp, "interface-contract-20261220T120001Z.md")
            self.assertEqual(IC.main(["export", "--copy", cpath, "--out-dir", tmp, "--stamp", "20261220T120001Z"]), 0)
            r_insp = os.path.join(tmp, "rep-insp.json")
            self.assertEqual(IC.main(["check", "--copy", cpath, "--report", r_insp, "--markdown", mpath, "--allow-legacy-inspection"]), 0)

    def _run_vp_check(self, paths, report_path):
        vpath, sdir, cpath, apath = paths
        uc_dir = os.path.join(os.path.dirname(vpath), "use-cases")
        os.makedirs(uc_dir, exist_ok=True)
        _write_json(os.path.join(uc_dir, "use-case-model.json"), {
            "actors": [{"id": "actor1", "name": "Operator", "kind": "human"}],
            "use_cases": [{"id": "uc-01", "actor": "actor1", "goal": "submit an invoice"}],
        })
        return VP.main([
            "check", "--copy", vpath, "--report", report_path, "--skill-dir", sdir,
            "--upstream", f"use-cases={uc_dir}",
            "--upstream", f"interface-contract={cpath}", "--upstream", f"acceptance-suite={apath}",
        ])

    def test_vp_and_sp_validate_obligation_bindings_and_reject_non_http_as_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _meridian_ledger_v2()
            c_sha, suite_sha = SC.sha256_canonical(contract), "a" * 64
            suite_doc = {
                "suite_sha": suite_sha,
                "tests": [
                    {"test_sha": "1" * 64, "source_kind": "story_ac", "source_ref": "US-01#AC-1", "verify_kind": "design_test"},
                    {"test_sha": "2" * 64, "source_kind": "interface_spec", "source_ref": "IF-02", "verify_kind": "design_test"},
                ],
            }
            vp_doc = _sample_vp_doc(c_sha, suite_sha)
            cpath, apath, vpath = os.path.join(tmp, "interface-contract.json"), os.path.join(tmp, "acceptance-suite.json"), os.path.join(tmp, "verification-pack.json")
            _write_json(cpath, contract)
            _write_json(apath, suite_doc)
            _write_json(vpath, vp_doc)
            self.assertEqual(VP.main(["export", "--copy", vpath, "--out-dir", tmp]), 0)
            sdir = os.path.join(tmp, "verify-meridian-ledger")
            r_ok = os.path.join(tmp, "vp-ok.json")
            self.assertEqual(self._run_vp_check((vpath, sdir, cpath, apath), r_ok), 0, _read_json(r_ok))
            bad_vp = copy.deepcopy(vp_doc)
            bad_vp["test_bindings"][1]["surface"] = "api"
            bad_vpath, r_bad = os.path.join(tmp, "vp-bad.json"), os.path.join(tmp, "vp-bad-rep.json")
            _write_json(bad_vpath, bad_vp)
            self.assertEqual(self._run_vp_check((bad_vpath, sdir, cpath, apath), r_bad), 1)
            self.assertIn("TR-2", next(r for r in _read_json(r_bad)["rules"] if r["rule_id"] == "VP.R2.baseline")["evidence"])
            swapped_vp = copy.deepcopy(vp_doc)
            swapped_vp["acceptance_suite"]["binding_map"][0]["source_ref"] = "IF-02"
            swapped_vpath = os.path.join(tmp, "vp-swapped.json")
            _write_json(swapped_vpath, swapped_vp)
            self.assertEqual(self._run_vp_check((swapped_vpath, sdir, cpath, apath), os.path.join(tmp, "vp-swap-rep.json")), 1)
            spath, smd, r_sp = os.path.join(tmp, "slice-plans.json"), os.path.join(tmp, "BUILD-PLAN.md"), os.path.join(tmp, "sp-ok.json")
            sp_doc = _sample_sp_doc(c_sha, suite_sha, SC.sha256_canonical(vp_doc))
            _write_json(spath, sp_doc)
            with open(smd, "w", encoding="utf-8") as fh:
                fh.write(SP.render_build_plan_md(sp_doc))
            self.assertEqual(SP.main([
                "check", "--copy", spath, "--report", r_sp, "--markdown", smd, "--require-upstream",
                "--upstream", f"verification-pack={vpath}", "--upstream", f"interface-contract={cpath}",
            ]), 0, _read_json(r_sp))

    @unittest.skipUnless(os.environ.get("TRACK_D_BUNDLE_FIXTURE"), "generated bundle fixture not supplied")
    def test_import_generated_meridian_bundle_and_reject_semantic_mutations(self):
        fixture = os.environ["TRACK_D_BUNDLE_FIXTURE"]
        clean = inspect_bundle(fixture)
        self.assertEqual(clean["verdict"], "pass", clean)
        with zipfile.ZipFile(fixture) as archive:
            original = {path: archive.read(path) for path in archive.namelist()}

        def swap_tests(doc):
            first, second = doc["acceptance_suite"]["binding_map"][:2]
            first["test_sha"], second["test_sha"] = second["test_sha"], first["test_sha"]

        cases = [
            ("stale", "interface_contract_v1.json", lambda d: d.__setitem__("produced_at", "2026-12-19T00:00:00Z"), "stale suite or contract digest"),
            ("swapped", "artifacts/verification_pack_v1.json", swap_tests, "VP.R2: TR-1"),
            ("duplicate", "interface_contract_v1.json", lambda d: d["routes"].append(copy.deepcopy(d["routes"][0])), "duplicate"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for label, path, mutate, expected in cases:
                with self.subTest(label=label):
                    members = original.copy()
                    doc = json.loads(members[path])
                    mutate(doc)
                    raw = json.dumps(doc).encode()
                    members[path] = raw
                    manifest = json.loads(members["manifest.json"])
                    next(e for e in manifest["members"] if e["path"] == path).update(bytes_size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                    members["manifest.json"] = json.dumps(manifest).encode()
                    archive_path = os.path.join(tmp, f"{label}.zip")
                    _write_zip_entries(archive_path, members)
                    report = inspect_bundle(archive_path)
                    self.assertEqual(report["verdict"], "fail", report)
                    text = "\n".join(report["format_validity"]["errors"] + report["cross_file_agreement"]["errors"])
                    self.assertIn(expected, text.lower() if label == "duplicate" else text)

    def test_import_bundle_zip_passes_clean_and_rejects_tampered_or_unsafe_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract, entries = _meridian_bundle_entries()
            clean_zip, rep_clean = os.path.join(tmp, "clean.zip"), os.path.join(tmp, "bundle-clean.json")
            _write_zip_entries(clean_zip, entries)
            self.assertEqual(IC.main(["import-bundle", "--bundle", clean_zip, "--report", rep_clean]), 0)
            parsed_clean = _read_json(rep_clean)
            self.assertTrue(parsed_clean["format_validity"]["ok"])
            self.assertTrue(parsed_clean["cross_file_agreement"]["ok"])
            tampered_contract = copy.deepcopy(contract)
            tampered_contract["project_name"] = "Altered"
            tampered_entries = {**entries, "interface_contract_v1.json": (json.dumps(tampered_contract, indent=2) + "\n").encode("utf-8")}
            tampered_entries.pop("tests/acceptance/coverage.json")
            tampered_zip, rep_tamp = os.path.join(tmp, "tampered.zip"), os.path.join(tmp, "bundle-tamp.json")
            _write_zip_entries(tampered_zip, tampered_entries)
            self.assertEqual(IC.main(["import-bundle", "--bundle", tampered_zip, "--report", rep_tamp]), 1)
            self.assertFalse(_read_json(rep_tamp)["cross_file_agreement"]["ok"])
            unsafe_zip = os.path.join(tmp, "unsafe.zip")
            _write_zip_entries(unsafe_zip, {"../escape.json": b"{}"})
            self.assertEqual(IC.main(["import-bundle", "--bundle", unsafe_zip, "--report", os.path.join(tmp, "bundle-unsafe.json")]), 2)


if __name__ == "__main__":
    unittest.main()
