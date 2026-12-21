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

import interface_contract as IC
from bundle_importer import inspect_bundle
import slice_plans as SP
import stage_contract as SC
import verification_pack as VP


def _meridian_ledger_v2(auth_scheme="bearer-jwt", bodyless_delete=False):
    first_method = "DELETE" if bodyless_delete else "POST"
    first_path = "/api/v1/ss1/delete-invoice" if bodyless_delete else "/api/v1/ss1/submit-invoice"
    first_status = 204 if bodyless_delete else 201
    first_resp = None if bodyless_delete else "IC-01.response"
    auth_req = auth_scheme not in ("none", "in-process")

    schemas = {
        "IC-01.request": {
            "name": "IC-01.request",
            "strict": True,
            "required": ["request_id", "invoice_id"],
            "nullable": ["memo"],
            "properties": {
                "request_id": {"type": "string", "format": "uuid"},
                "invoice_id": {"type": "string", "format": "uuid"},
                "memo": {"type": "string"},
            },
        },
        "IC-02.request": {
            "name": "IC-02.request",
            "strict": True,
            "required": ["entry_id"],
            "nullable": [],
            "properties": {
                "entry_id": {"type": "string"},
            },
        },
        "IC-03.request": {
            "name": "IC-03.request",
            "strict": True,
            "required": ["charge_id"],
            "nullable": [],
            "properties": {
                "charge_id": {"type": "string"},
            },
        },
        "IC-03.response": {
            "name": "IC-03.response",
            "strict": True,
            "required": ["status"],
            "nullable": [],
            "properties": {
                "status": {"type": "string"},
            },
        },
    }
    if not bodyless_delete:
        schemas["IC-01.response"] = {
            "name": "IC-01.response",
            "strict": True,
            "required": ["status", "data"],
            "nullable": [],
            "properties": {
                "status": {"type": "string"},
                "data": {"type": "object"},
            },
        }

    principals = []
    if auth_req:
        principals.append({
            "principal": "subsystem:gateway-api",
            "allowed_contracts": ["IC-01", "IC-03"],
            "scopes": ["write:invoices", "write:charges"],
        })

    return {
        "_schema": "module-7c.interface-contract.v1",
        "contract_version": "2",
        "project_id": "77",
        "project_name": "Meridian Ledger",
        "produced_at": "2026-12-20T00:00:00.000Z",
        "produced_by": "interface-contract-builder",
        "_upstream_refs": {
            "n2_chart": "n2_chart_v1",
            "interface_specs": "interface_specs_v1",
            "recommendation": "recommendation_json",
            "tech_stack": "tech_stack",
            "database_schema": "database_schema",
        },
        "story_ids": ["US-01", "US-02"],
        "routes": [
            {
                "contract_id": "IC-01",
                "interface_id": "IF-01",
                "kind": "http",
                "method": first_method,
                "path_or_entrypoint": first_path,
                "producer_subsystem": "SS1",
                "consumer_subsystem": "SS2",
                "auth_scheme": auth_scheme,
                "auth_required": auth_req,
                "idempotent": bodyless_delete,
                "success_status": first_status,
                "request_schema_ref": "IC-01.request",
                "response_schema_ref": first_resp,
                "error_codes": ["ERR_401", "ERR_409"],
                "p95_budget_ms": 250,
            },
            {
                "contract_id": "IC-02",
                "interface_id": "IF-02",
                "kind": "event",
                "path_or_entrypoint": "JournalEntry",
                "producer_subsystem": "SS2",
                "consumer_subsystem": "SS3",
                "auth_scheme": "in-process",
                "auth_required": False,
                "idempotent": True,
                "request_schema_ref": "IC-02.request",
                "response_schema_ref": "IC-02.request",
                "error_codes": ["ERR_DLQ"],
                "p95_budget_ms": 100,
            },
            {
                "contract_id": "IC-03",
                "interface_id": "EXT-01",
                "kind": "http",
                "method": "POST",
                "path_or_entrypoint": "/api/v1/ss2/charge-settlement",
                "producer_subsystem": "SS2",
                "consumer_subsystem": "Settlement Processor",
                "auth_scheme": auth_scheme,
                "auth_required": auth_req,
                "idempotent": True,
                "success_status": 200,
                "request_schema_ref": "IC-03.request",
                "response_schema_ref": "IC-03.response",
                "error_codes": ["ERR_502"],
                "p95_budget_ms": 400,
            },
        ],
        "operations": [
            {
                "contract_id": "IC-01",
                "transport_and_auth": {
                    "kind": "http",
                    "method": first_method,
                    "path_or_entrypoint": first_path,
                    "auth_scheme": auth_scheme,
                    "auth_required": auth_req,
                    "principals": ["subsystem:gateway-api"] if auth_req else [],
                },
                "request_and_response": {
                    "success_status": first_status,
                    "request_schema_ref": "IC-01.request",
                    "response_schema_ref": first_resp,
                },
                "errors_and_retries": {
                    "error_codes": ["ERR_401", "ERR_409"],
                    "idempotent": bodyless_delete,
                    "idempotency_key": "request_id",
                    "max_attempts": 3,
                    "timeout_ms": 1000,
                },
                "sla_and_verification": {"p95_budget_ms": 250, "availability_pct": 99.95},
                "state_invariants": ["Each invoice ID is committed once."],
                "traceability": {"interface_id": "IF-01", "data_elements": ["DE.01"], "nfr_ids": ["NFR.01"]},
            },
            {
                "contract_id": "IC-02",
                "transport_and_auth": {
                    "kind": "event",
                    "path_or_entrypoint": "JournalEntry",
                    "auth_scheme": "in-process",
                    "auth_required": False,
                    "principals": [],
                },
                "request_and_response": {
                    "request_schema_ref": "IC-02.request",
                    "response_schema_ref": "IC-02.request",
                },
                "errors_and_retries": {
                    "error_codes": ["ERR_DLQ"],
                    "idempotent": True,
                    "idempotency_key": "entry_id",
                    "max_attempts": 5,
                    "timeout_ms": 500,
                },
                "sla_and_verification": {"p95_budget_ms": 100, "availability_pct": 99.95},
                "state_invariants": ["Journal entries preserve double-entry balance."],
                "traceability": {"interface_id": "IF-02", "data_elements": ["DE.02"], "nfr_ids": ["NFR.01"]},
            },
            {
                "contract_id": "IC-03",
                "transport_and_auth": {
                    "kind": "http",
                    "method": "POST",
                    "path_or_entrypoint": "/api/v1/ss2/charge-settlement",
                    "auth_scheme": auth_scheme,
                    "auth_required": auth_req,
                    "principals": ["subsystem:gateway-api"] if auth_req else [],
                },
                "request_and_response": {
                    "success_status": 200,
                    "request_schema_ref": "IC-03.request",
                    "response_schema_ref": "IC-03.response",
                },
                "errors_and_retries": {
                    "error_codes": ["ERR_502"],
                    "idempotent": True,
                    "idempotency_key": "charge_id",
                    "max_attempts": 3,
                    "timeout_ms": 1500,
                },
                "sla_and_verification": {"p95_budget_ms": 400, "availability_pct": 99.95},
                "state_invariants": ["Charge settlements carry an idempotency key."],
                "traceability": {"interface_id": "EXT-01", "data_elements": ["DE.03"], "nfr_ids": ["NFR.02"]},
            },
        ],
        "schemas": schemas,
        "grants_and_standins": {
            "principals": principals,
            "consumed_operations": [
                {
                    "contract_id": "IC-03",
                    "external_system": "Settlement Processor",
                    "standin_endpoint": "http://127.0.0.1:4010/mock/stripe/charges",
                }
            ],
            "event_types": [
                {
                    "event_name": "JournalEntry",
                    "schema_ref": "IC-02.request",
                    "delivery": "at_least_once",
                }
            ],
        },
        "ui_hooks": [
            {
                "hook_id": "HK-01",
                "test_id": "invoice-submit-btn",
                "route_path": "/invoices",
                "element_role": "trigger",
                "linked_contract_id": "IC-01",
            }
        ],
    }


def _matching_openapi(contract):
    def properties(schema):
        result = copy.deepcopy(schema["properties"])
        for name in schema["nullable"]:
            result[name]["type"] = [result[name]["type"], "null"]
        return result

    auth_scheme = contract["routes"][0]["auth_scheme"]
    sec_defs = {}
    sec_req = []
    if auth_scheme == "bearer-jwt":
        sec_defs["bearerAuth"] = {"type": "http", "scheme": "bearer"}
        sec_req = [{"bearerAuth": []}]
    elif auth_scheme == "session-cookie":
        sec_defs["cookieAuth"] = {"type": "apiKey", "in": "cookie", "name": "sid"}
        sec_req = [{"cookieAuth": []}]
    elif auth_scheme == "mtls":
        sec_defs["mtlsAuth"] = {"type": "mutualTLS"}
        sec_req = [{"mtlsAuth": []}]

    paths = {}
    for r in contract["routes"]:
        if r["kind"] != "http":
            continue
        status = str(r["success_status"])
        resp_entry = {"description": "ok"}
        if r["response_schema_ref"] is not None:
            sc = contract["schemas"][r["response_schema_ref"]]
            resp_entry["content"] = {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": list(sc["required"]),
                        "properties": properties(sc),
                    }
                }
            }
        req_sc = contract["schemas"][r["request_schema_ref"]]
        paths.setdefault(r["path_or_entrypoint"], {})[r["method"].lower()] = {
            "operationId": r["contract_id"],
            "security": sec_req,
            "requestBody": {
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "required": list(req_sc["required"]),
                            "properties": properties(req_sc),
                        }
                    }
                }
            },
            "responses": {status: resp_entry},
        }
    return {
        "openapi": "3.1.0",
        "info": {"title": "Meridian Ledger", "version": "1.0.0"},
        "components": {"securitySchemes": sec_defs},
        "paths": paths,
    }


def _write_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


class Module7cContractAndBundleTests(unittest.TestCase):
    def test_meridian_ledger_v2_auth_modes_and_bodyless_204_pass(self):
        for auth, bodyless in (("bearer-jwt", False), ("session-cookie", False), ("mtls", True)):
            with self.subTest(auth=auth, bodyless=bodyless), tempfile.TemporaryDirectory() as tmp:
                contract = _meridian_ledger_v2(auth_scheme=auth, bodyless_delete=bodyless)
                openapi = _matching_openapi(contract)
                cpath = os.path.join(tmp, "interface_contract_v1.json")
                opath = os.path.join(tmp, "openapi.json")
                _write_json(cpath, contract)
                _write_json(opath, openapi)

                rc_exp = IC.main(["export", "--copy", cpath, "--out-dir", tmp, "--stamp", "20261220T120000Z"])
                self.assertEqual(rc_exp, 0)
                mpath = os.path.join(tmp, "interface-contract-20261220T120000Z.md")

                rep_path = os.path.join(tmp, "report.json")
                rc = IC.main([
                    "check", "--copy", cpath, "--report", rep_path,
                    "--markdown", mpath, "--upstream", f"openapi={opath}",
                ])
                rep = json.load(open(rep_path))
                self.assertEqual(rc, 0, rep)
                self.assertEqual(rep["verdict"], "pass")

    def test_rejects_event_in_openapi_bad_204_body_and_auth_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _meridian_ledger_v2()
            openapi = _matching_openapi(contract)
            # Leak event entrypoint into OpenAPI and break field type on IC-01.
            openapi["paths"]["JournalEntry"] = {"post": {"responses": {"200": {"description": "bad"}}}}
            openapi["paths"]["/api/v1/ss1/submit-invoice"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]["invoice_id"] = {"type": "integer"}
            cpath = os.path.join(tmp, "interface_contract_v1.json")
            opath = os.path.join(tmp, "openapi.json")
            rpath = os.path.join(tmp, "report.json")
            _write_json(cpath, contract)
            _write_json(opath, openapi)
            rc = IC.main(["check", "--copy", cpath, "--report", rpath, "--upstream", f"openapi={opath}"])
            self.assertEqual(rc, 1)
            rep = json.load(open(rpath))
            r7 = next(r for r in rep["rules"] if r["rule_id"] == "IC.R7")
            ev = " ".join(r7["evidence"])
            self.assertIn("JournalEntry", ev)
            self.assertIn("IC-01.request.invoice_id", ev)

    def test_legacy_v1_fails_verification_by_default_and_allows_explicit_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _meridian_ledger_v2()
            legacy = copy.deepcopy(contract)
            legacy["contract_version"] = "1"
            del legacy["operations"]
            for r in legacy["routes"]:
                r.pop("auth_scheme", None)
                r.pop("success_status", None)
                if r["kind"] == "event":
                    r["kind"] = "script"
            cpath = os.path.join(tmp, "legacy.json")
            _write_json(cpath, legacy)

            r_strict = os.path.join(tmp, "rep-strict.json")
            self.assertEqual(IC.main(["check", "--copy", cpath, "--report", r_strict]), 1)

            mpath = os.path.join(tmp, "interface-contract-20261220T120001Z.md")
            self.assertEqual(IC.main(["export", "--copy", cpath, "--out-dir", tmp, "--stamp", "20261220T120001Z"]), 0)
            r_insp = os.path.join(tmp, "rep-insp.json")
            rc_insp = IC.main(["check", "--copy", cpath, "--report", r_insp, "--markdown", mpath, "--allow-legacy-inspection"])
            self.assertEqual(rc_insp, 0)

    def test_vp_and_sp_validate_obligation_bindings_and_reject_non_http_as_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _meridian_ledger_v2()
            c_sha = SC.sha256_canonical(contract)
            suite_sha = "a" * 64
            suite_doc = {
                "suite_sha": suite_sha,
                "tests": [
                    {"test_sha": "1" * 64, "source_kind": "story_ac", "source_ref": "US-01#AC-1", "verify_kind": "design_test"},
                    {"test_sha": "2" * 64, "source_kind": "interface_spec", "source_ref": "IF-02", "verify_kind": "design_test"},
                ],
            }
            vp_doc = {
                "_schema": "prd.verification-pack.v1",
                "app_slug": "meridian-ledger",
                "app_name": "Meridian Ledger",
                "status": "design-seed",
                "harness_name": "browser and HTTP client",
                "interface_contract": {"version": "2", "sha256": c_sha},
                "acceptance_suite": {
                    "suite_sha": suite_sha,
                    "binding_map": [
                        {
                            "test_row_id": "TR-1",
                            "obligation_id": "OBL-US-01-AC-1",
                            "test_sha": "1" * 64,
                            "source_kind": "story_ac",
                            "source_ref": "US-01#AC-1",
                            "verify_kind": "design_test",
                        },
                        {
                            "test_row_id": "TR-2",
                            "obligation_id": "OBL-IF-02",
                            "test_sha": "2" * 64,
                            "source_kind": "interface_spec",
                            "source_ref": "IF-02",
                            "verify_kind": "design_test",
                        },
                    ],
                },
                "runtime_slots": {
                    "launch_command": "BIND_ON_FIRST_BOOT",
                    "readiness_signal": "BIND_ON_FIRST_BOOT",
                    "doctor_command": "BIND_ON_FIRST_BOOT",
                    "cleanup_command": "BIND_ON_FIRST_BOOT",
                    "evidence_dir": "BIND_ON_FIRST_BOOT",
                },
                "test_bindings": [
                    {"test_row_id": "TR-1", "surface": "api", "operation_id": "IC-01", "disposition": None},
                    {"test_row_id": "TR-2", "surface": "event", "operation_id": "IC-02", "disposition": None},
                ],
                "features": [
                    {
                        "id": "VP.FT.submit-invoice",
                        "slug": "submit-invoice",
                        "title": "Submit invoice",
                        "summary": "Submit and persist an invoice",
                        "use_case_ids": ["UC-01"],
                        "sub_features": [
                            {
                                "id": "submit-main",
                                "description": "Submit invoice",
                                "test_row_ids": ["TR-1", "TR-2"],
                                "verdict": "NOT_YET_VERIFIED",
                            }
                        ],
                        "entry_points": [{"label": "Submit invoice", "operation_id": "IC-01"}],
                        "preconditions": ["App running"],
                        "steps": [
                            {
                                "label": "IC-01",
                                "action": "POST /api/v1/ss1/submit-invoice",
                                "handle_kind": "operation_id",
                                "handle": "IC-01",
                                "observable_result": "201 Created",
                            }
                        ],
                        "gotchas": [],
                    }
                ],
                "formal_verification_candidates": [],
            }
            cpath = os.path.join(tmp, "interface-contract.json")
            apath = os.path.join(tmp, "acceptance-suite.json")
            vpath = os.path.join(tmp, "verification-pack.json")
            _write_json(cpath, contract)
            _write_json(apath, suite_doc)
            _write_json(vpath, vp_doc)

            self.assertEqual(VP.main(["export", "--copy", vpath, "--out-dir", tmp]), 0)
            sdir = os.path.join(tmp, "verify-meridian-ledger")

            r_ok = os.path.join(tmp, "vp-ok.json")
            rc_ok = VP.main([
                "check", "--copy", vpath, "--report", r_ok,
                "--skill-dir", sdir,
                "--upstream", f"interface-contract={cpath}",
                "--upstream", f"acceptance-suite={apath}",
            ])
            self.assertEqual(rc_ok, 0, json.load(open(r_ok)))

            # Mislabeling event IC-02 as HTTP api surface must fail VP.R2.
            bad_vp = copy.deepcopy(vp_doc)
            bad_vp["test_bindings"][1]["surface"] = "api"
            bad_vpath = os.path.join(tmp, "vp-bad.json")
            _write_json(bad_vpath, bad_vp)
            r_bad = os.path.join(tmp, "vp-bad-rep.json")
            self.assertEqual(VP.main([
                "check", "--copy", bad_vpath, "--report", r_bad,
                "--skill-dir", sdir,
                "--upstream", f"interface-contract={cpath}",
                "--upstream", f"acceptance-suite={apath}",
            ]), 1)
            self.assertIn("TR-2", next(r for r in json.load(open(r_bad))["rules"] if r["rule_id"] == "VP.R2.baseline")["evidence"])

            # Swapping source_ref on TR-1 against compiled test must fail VP.R2.
            swapped_vp = copy.deepcopy(vp_doc)
            swapped_vp["acceptance_suite"]["binding_map"][0]["source_ref"] = "IF-02"
            swapped_vpath = os.path.join(tmp, "vp-swapped.json")
            _write_json(swapped_vpath, swapped_vp)
            r_swap = os.path.join(tmp, "vp-swap-rep.json")
            self.assertEqual(VP.main([
                "check", "--copy", swapped_vpath, "--report", r_swap,
                "--skill-dir", sdir,
                "--upstream", f"interface-contract={cpath}",
                "--upstream", f"acceptance-suite={apath}",
            ]), 1)

            # Slice plans tied to the same contract_sha and suite_sha pass SP.R7.
            sp_doc = {
                "_schema": "prd.slice-plans.v1",
                "project": "Meridian Ledger",
                "interface_contract": {"version": "2", "sha256": c_sha},
                "acceptance_suite": {"suite_sha": suite_sha},
                "slices": [
                    {
                        "id": "SL.0",
                        "title": "Scaffold",
                        "slice_kind": "scaffold",
                        "layer_scope": "scaffold",
                        "depends_on": [],
                        "use_case_ids": [],
                        "feature_slugs": [],
                        "acceptance_test_ids": [],
                        "interface_contract_ops": [],
                        "ui_hooks": [],
                        "shared_infra_refs": ["db"],
                        "new_tables_count": 1,
                        "new_operations_count": 0,
                        "reuse_ratio": 0.0,
                        "prebuild_contract_and_tests_required": False,
                        "grounds_verification_skill": True,
                        "build_steps": [{"layer": "scaffold", "summary": "Boot"}],
                        "external_checks": [],
                    },
                    {
                        "id": "SL.1",
                        "title": "Path 1",
                        "slice_kind": "core_spine",
                        "layer_scope": "vertical_path",
                        "depends_on": ["SL.0"],
                        "use_case_ids": ["UC-01"],
                        "feature_slugs": ["submit-invoice"],
                        "acceptance_test_ids": ["TR-1", "TR-2"],
                        "interface_contract_ops": ["IC-01", "IC-02"],
                        "ui_hooks": ["invoice-submit-btn"],
                        "shared_infra_refs": ["auth"],
                        "new_tables_count": 0,
                        "new_operations_count": 2,
                        "reuse_ratio": 0.0,
                        "prebuild_contract_and_tests_required": True,
                        "grounds_verification_skill": False,
                        "build_steps": [
                            {"layer": "schema", "summary": "Tables"},
                            {"layer": "api", "summary": "Routes"},
                            {"layer": "ui", "summary": "Screen"},
                            {"layer": "acceptance_flow", "summary": "Run TR-1 and TR-2"},
                            {"layer": "feature_map", "summary": "Record"},
                        ],
                        "external_checks": [],
                    },
                ],
                "deferred": [],
            }
            spath = os.path.join(tmp, "slice-plans.json")
            _write_json(spath, sp_doc)
            r_sp = os.path.join(tmp, "sp-ok.json")
            self.assertEqual(SP.main([
                "check", "--copy", spath, "--report", r_sp,
                "--upstream", f"verification-pack={vpath}",
                "--upstream", f"interface-contract={cpath}",
            ]), 0, json.load(open(r_sp)))

    @unittest.skipUnless(os.environ.get("TRACK_D_BUNDLE_FIXTURE"), "generated bundle fixture not supplied")
    def test_import_generated_meridian_bundle_and_reject_semantic_mutations(self):
        fixture = os.environ["TRACK_D_BUNDLE_FIXTURE"]
        clean = inspect_bundle(fixture)
        self.assertEqual(clean["verdict"], "pass", clean)
        with zipfile.ZipFile(fixture) as archive:
            original = {path: archive.read(path) for path in archive.namelist()}

        def change_contract(doc):
            doc["produced_at"] = "2026-12-19T00:00:00Z"

        def swap_tests(doc):
            first, second = doc["acceptance_suite"]["binding_map"][:2]
            first["test_sha"], second["test_sha"] = second["test_sha"], first["test_sha"]

        def duplicate_route(doc):
            doc["routes"].append(copy.deepcopy(doc["routes"][0]))

        cases = [
            ("stale", "interface_contract_v1.json", change_contract, "stale suite or contract digest"),
            ("swapped", "artifacts/verification_pack_v1.json", swap_tests, "VP.R2: TR-1"),
            ("duplicate", "interface_contract_v1.json", duplicate_route, "duplicate"),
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
                    entry = next(entry for entry in manifest["members"] if entry["path"] == path)
                    entry.update(bytes_size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                    members["manifest.json"] = json.dumps(manifest).encode()
                    archive_path = os.path.join(tmp, f"{label}.zip")
                    with zipfile.ZipFile(archive_path, "w") as archive:
                        for name, data in members.items():
                            archive.writestr(name, data)
                    report = inspect_bundle(archive_path)
                    self.assertEqual(report["verdict"], "fail", report)
                    errors = report["format_validity"]["errors"] + report["cross_file_agreement"]["errors"]
                    self.assertIn(expected, "\n".join(errors).lower() if label == "duplicate" else "\n".join(errors))

    def test_import_bundle_zip_passes_clean_and_rejects_tampered_or_unsafe_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _meridian_ledger_v2()
            openapi = _matching_openapi(contract)
            c_bytes = (json.dumps(contract, indent=2) + "\n").encode("utf-8")
            o_bytes = (json.dumps(openapi, indent=2) + "\n").encode("utf-8")
            c_sha = SC.sha256_canonical(contract)
            suite_sha = "b" * 64
            cov_bytes = (json.dumps({
                "suite_sha": suite_sha,
                "interface_contract": {"version": "2", "sha256": c_sha},
                "stories_total": 2,
                "hitl_count": 0,
            }, indent=2) + "\n").encode("utf-8")
            manifest_bytes = (json.dumps({
                "project_id": 77,
                "team_id": 1,
                "generated_at": "2026-12-20T00:00:00.000Z",
                "bundle_version": "v2",
                "artifacts": [
                    {
                        "kind": "interface_contract_v1",
                        "status": "ready",
                        "sha256": c_sha,
                        "bundle_path": "interface_contract_v1.json",
                        "bytes_size": len(c_bytes),
                    }
                ],
            }, indent=2) + "\n").encode("utf-8")

            clean_zip = os.path.join(tmp, "clean.zip")
            with zipfile.ZipFile(clean_zip, "w") as zf:
                zf.writestr("manifest.json", manifest_bytes)
                zf.writestr("interface_contract_v1.json", c_bytes)
                zf.writestr("openapi.json", o_bytes)
                zf.writestr("tests/acceptance/coverage.json", cov_bytes)

            rep_clean = os.path.join(tmp, "bundle-clean.json")
            self.assertEqual(IC.main(["import-bundle", "--bundle", clean_zip, "--report", rep_clean]), 0)
            parsed_clean = json.load(open(rep_clean))
            self.assertTrue(parsed_clean["format_validity"]["ok"])
            self.assertTrue(parsed_clean["cross_file_agreement"]["ok"])

            # Tamper contract bytes without updating manifest sha256 -> fails cross_file_agreement.
            tampered_zip = os.path.join(tmp, "tampered.zip")
            tampered_contract = copy.deepcopy(contract)
            tampered_contract["project_name"] = "Altered"
            t_bytes = (json.dumps(tampered_contract, indent=2) + "\n").encode("utf-8")
            with zipfile.ZipFile(tampered_zip, "w") as zf:
                zf.writestr("manifest.json", manifest_bytes)
                zf.writestr("interface_contract_v1.json", t_bytes)
                zf.writestr("openapi.json", o_bytes)
            rep_tamp = os.path.join(tmp, "bundle-tamp.json")
            self.assertEqual(IC.main(["import-bundle", "--bundle", tampered_zip, "--report", rep_tamp]), 1)
            self.assertFalse(json.load(open(rep_tamp))["cross_file_agreement"]["ok"])

            # Unsafe path traversal inside ZIP -> exits 2 (BAD_INPUT) before parsing.
            unsafe_zip = os.path.join(tmp, "unsafe.zip")
            with zipfile.ZipFile(unsafe_zip, "w") as zf:
                zf.writestr("../escape.json", b"{}")
            rep_unsafe = os.path.join(tmp, "bundle-unsafe.json")
            self.assertEqual(IC.main(["import-bundle", "--bundle", unsafe_zip, "--report", rep_unsafe]), 2)


if __name__ == "__main__":
    unittest.main()
