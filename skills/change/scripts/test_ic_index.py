"""Unit tests for skills/change/scripts/ic_index.py."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
VP_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "verification-pack", "scripts"))
for folder in (HERE, VP_SCRIPTS):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import ic_index  # noqa: E402
import stage_contract as SC  # noqa: E402
import vp_upstream as VPU  # noqa: E402


def _native_contract() -> dict:
    return {
        "contract_version": "1",
        "routes": [
            {"operation_id": "TKT.001", "method": "post", "path": "/v1/tickets/escalate"},
            {"operation_id": "TKT.002", "method": " GET ", "path": "/v1/tickets/{id}"},
            {"operation_id": "TKT.003", "method": "PATCH", "path": "/v1/tickets/{id}"},
            {"operation_id": "TKT.004", "kind": "script", "command": "bin/dispatch-tickets"},
            {"operation_id": "TKT.005", "kind": "event", "method": ""},
        ],
        "grants_and_standins": {
            "consumed_operations": ["EXT.001"],
        },
        "cli_commands": [
            {"command": "bin/check-queue"},
            "bin/drain-queue",
        ],
        "ui_hooks": {
            "page": "/tickets",
            "test_ids": {
                "escalate_button": "escalate-ticket-btn",
                "confirm_button": "confirm-escalate-btn",
            },
            "required_labels": {
                "escalate_button": "Escalate ticket",
                "status_heading": "Escalated",
            },
        },
    }


def _v2_contract() -> dict:
    return {
        "_schema": "module-7c.interface-contract.v1",
        "contract_version": "2",
        "routes": [
            {"contract_id": "IC-01", "kind": "http", "method": "post", "path_or_entrypoint": "/api/v1/invoices"},
            {"contract_id": "IC-02", "kind": "http", "method": "PUT", "path_or_entrypoint": "/api/v1/invoices/{id}"},
            {"contract_id": "IC-03", "kind": "http", "method": "patch", "path_or_entrypoint": "/api/v1/invoices/{id}"},
            {"contract_id": "IC-04", "kind": "http", "method": "DELETE", "path_or_entrypoint": "/api/v1/invoices/{id}"},
            {"contract_id": "IC-05", "kind": "http", "method": "get", "path_or_entrypoint": "/api/v1/invoices"},
            {"contract_id": "IC-06", "kind": "event", "path_or_entrypoint": "InvoicePosted"},
            {"contract_id": "IC-07", "kind": "script", "path_or_entrypoint": "bin/reconcile-ledger"},
        ],
        "grants_and_standins": {
            "consumed_operations": [
                {"contract_id": "IC-08", "external_system": "Clearing"},
            ],
        },
        "ui_hooks": [
            {
                "hook_id": "HK-01",
                "route_path": "/invoices",
                "test_id": "invoice-submit-btn",
                "label": "  Submit invoice  ",
                "linked_contract_id": "IC-01",
            },
            {
                "hook_id": "HK-02",
                "route_path": "/invoices",
                "test_id": "",
                "label": "Void invoice",
                "required_labels": ["Confirm void"],
                "linked_contract_id": "IC-04",
            },
            {
                "hook_id": "HK-03",
                "route_path": "/ledger",
                "required_labels": {"export_cta": "Export ledger"},
            },
        ],
    }


class TestIcIndex(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_write_http_methods_constant(self) -> None:
        self.assertEqual(ic_index.WRITE_HTTP_METHODS, frozenset({"POST", "PUT", "PATCH", "DELETE"}))

    def test_native_v1_contract_indexing(self) -> None:
        doc = _native_contract()
        idx = ic_index.index_interface_contract(doc)
        self.assertEqual(idx["sha256"], SC.sha256_canonical(doc))
        self.assertEqual(idx["version"], "1")
        self.assertEqual(idx["operations"], {"TKT.001", "TKT.002", "TKT.003", "TKT.004", "TKT.005", "EXT.001"})
        self.assertEqual(idx["operation_kinds"]["TKT.001"], "http")
        self.assertEqual(idx["operation_kinds"]["TKT.004"], "script")
        self.assertEqual(idx["operation_kinds"]["TKT.005"], "event")
        self.assertEqual(idx["operation_kinds"]["EXT.001"], "http")
        self.assertEqual(idx["operation_methods"], {"TKT.001": "POST", "TKT.002": "GET", "TKT.003": "PATCH"})
        self.assertEqual(idx["write_operations"], {"TKT.001", "TKT.003"})
        self.assertEqual(idx["cli_commands"], {"bin/dispatch-tickets", "bin/check-queue", "bin/drain-queue"})
        self.assertEqual(idx["pages"]["/tickets"]["test_ids"], {"escalate-ticket-btn", "confirm-escalate-btn"})
        self.assertEqual(idx["pages"]["/tickets"]["required_labels"], {"Escalate ticket", "Escalated"})
        self.assertEqual(idx["all_test_ids"], {"escalate-ticket-btn", "confirm-escalate-btn"})
        self.assertEqual(idx["all_labels"], {"Escalate ticket", "Escalated"})
        self.assertEqual(idx["hook_contracts"], {})

    def test_native_v1_ui_hooks_list_with_list_values(self) -> None:
        doc = {
            "contract_version": "1",
            "routes": [],
            "ui_hooks": [
                {"page": "/board", "test_ids": ["create-card-btn"], "required_labels": ["Create card"]},
                {"page": "/board", "test_ids": {"del": "delete-card-btn"}, "required_labels": {"del": "Delete card"}},
            ],
        }
        idx = ic_index.index_interface_contract(doc)
        self.assertEqual(idx["pages"]["/board"]["test_ids"], {"create-card-btn", "delete-card-btn"})
        self.assertEqual(idx["pages"]["/board"]["required_labels"], {"Create card", "Delete card"})
        self.assertEqual(idx["all_test_ids"], {"create-card-btn", "delete-card-btn"})
        self.assertEqual(idx["all_labels"], {"Create card", "Delete card"})

    def test_module_7c_v2_contract_indexing(self) -> None:
        doc = _v2_contract()
        idx = ic_index.index_interface_contract(doc)
        self.assertEqual(idx["sha256"], SC.sha256_canonical(doc))
        self.assertEqual(idx["version"], "2")
        self.assertEqual(idx["operations"], {"IC-01", "IC-02", "IC-03", "IC-04", "IC-05", "IC-06", "IC-07", "IC-08"})
        self.assertEqual(idx["operation_kinds"]["IC-06"], "event")
        self.assertEqual(idx["operation_kinds"]["IC-07"], "script")
        self.assertEqual(idx["operation_kinds"]["IC-08"], "http")
        self.assertEqual(
            idx["operation_methods"],
            {"IC-01": "POST", "IC-02": "PUT", "IC-03": "PATCH", "IC-04": "DELETE", "IC-05": "GET"},
        )
        self.assertEqual(idx["write_operations"], {"IC-01", "IC-02", "IC-03", "IC-04"})
        self.assertEqual(idx["cli_commands"], {"bin/reconcile-ledger"})
        self.assertEqual(idx["pages"]["/invoices"]["test_ids"], {"invoice-submit-btn"})
        self.assertEqual(idx["pages"]["/invoices"]["required_labels"], {"Submit invoice", "Void invoice", "Confirm void"})
        self.assertEqual(idx["pages"]["/ledger"]["required_labels"], {"Export ledger"})
        self.assertEqual(idx["all_test_ids"], {"invoice-submit-btn"})
        self.assertEqual(idx["all_labels"], {"Submit invoice", "Void invoice", "Confirm void", "Export ledger"})
        self.assertEqual(
            idx["hook_contracts"],
            {"invoice-submit-btn": "IC-01", "Submit invoice": "IC-01", "Void invoice": "IC-04", "Confirm void": "IC-04"},
        )
        self.assertEqual(
            idx["page_hook_contracts"]["/invoices"],
            {
                ("ui_test_id", "invoice-submit-btn"): {"IC-01"},
                ("required_label", "Submit invoice"): {"IC-01"},
                ("required_label", "Void invoice"): {"IC-04"},
                ("required_label", "Confirm void"): {"IC-04"},
            },
        )

    def test_non_dict_fallback_returns_empty_index(self) -> None:
        for raw in (None, [], "not-a-dict", 42):
            idx = ic_index.index_interface_contract(raw)
            self.assertIsNone(idx["sha256"])
            self.assertIsNone(idx["version"])
            self.assertEqual(idx["operations"], set())
            self.assertEqual(idx["operation_kinds"], {})
            self.assertEqual(idx["operation_methods"], {})
            self.assertEqual(idx["write_operations"], set())
            self.assertEqual(idx["cli_commands"], set())
            self.assertEqual(idx["pages"], {})
            self.assertEqual(idx["all_test_ids"], set())
            self.assertEqual(idx["all_labels"], set())
            self.assertEqual(idx["hook_contracts"], {})
            self.assertEqual(idx["page_hook_contracts"], {})

    def test_v2_operations_transport_and_page_scoped_hook_collisions(self) -> None:
        v2 = {
            "_schema": "module-7c.interface-contract.v1",
            "contract_version": "2",
            "routes": [
                {"contract_id": "IC-01", "kind": "http", "method": "post", "path_or_entrypoint": "/api/submit"},
                {"contract_id": "IC-02", "kind": "http", "method": "GET", "path_or_entrypoint": "/api/list"},
                {"contract_id": "IC-03", "kind": "http", "method": "DELETE", "path_or_entrypoint": "/api/item"},
            ],
            "operations": [
                {"contract_id": "IC-04", "transport_and_auth": {"kind": "http", "method": "patch"}},
                {"contract_id": "IC-05", "transport_and_auth": {"kind": "script", "path_or_entrypoint": "bin/sync"}},
            ],
            "ui_hooks": [
                {"route_path": "/tickets", "test_id": "shared-btn", "label": "Escalate", "linked_contract_id": "IC-01"},
                {"route_path": "/invoices", "test_id": "shared-btn", "required_labels": ["Pay now"], "linked_contract_id": "IC-04"},
            ],
        }
        idx = ic_index.index_interface_contract(v2)
        self.assertEqual(idx["operation_methods"], {"IC-01": "POST", "IC-02": "GET", "IC-03": "DELETE", "IC-04": "PATCH"})
        self.assertEqual(idx["write_operations"], {"IC-01", "IC-03", "IC-04"})
        self.assertIn("IC-04", idx["operations"])
        self.assertIn("bin/sync", idx["cli_commands"])
        self.assertEqual(idx["hook_contracts"]["shared-btn"], "IC-01")
        self.assertEqual(idx["hook_contracts"]["Escalate"], "IC-01")
        self.assertEqual(idx["hook_contracts"]["Pay now"], "IC-04")
        self.assertEqual(idx["page_hook_contracts"]["/tickets"][("ui_test_id", "shared-btn")], {"IC-01"})
        self.assertEqual(idx["page_hook_contracts"]["/invoices"][("ui_test_id", "shared-btn")], {"IC-04"})
        self.assertEqual(idx["page_hook_contracts"]["/invoices"][("required_label", "Pay now")], {"IC-04"})

    def test_vp_upstream_reexports_and_wraps_missing_upstream_doc(self) -> None:
        self.assertIs(VPU.index_interface_contract, ic_index.index_interface_contract)
        empty_stage = os.path.join(self.tmp, "wrong-dir")
        os.makedirs(empty_stage)
        with open(os.path.join(empty_stage, "fmea.json"), "w", encoding="utf-8") as fh:
            json.dump({"unrelated": True}, fh)
        with self.assertRaises(SC.BadInput) as ctx:
            VPU.load_upstreams({"interface-contract": empty_stage})
        self.assertIn("upstream interface-contract at", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
