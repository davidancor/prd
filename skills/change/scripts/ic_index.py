"""Shared indexer for native v1 and module-7c v2 interface-contract documents."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import sys
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import stage_contract as SC  # noqa: E402

MODULE_7C_SCHEMA = "module-7c.interface-contract.v1"
WRITE_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_V2_ROUTE_FIELDS = ("contract_id", "path_or_entrypoint", "contract_id")
_LEGACY_ROUTE_FIELDS = ("operation_id", "command", "")


@dataclass(frozen=True)
class _RouteIndex:
    operations: set[str] = field(default_factory=set)
    operation_kinds: dict[str, str] = field(default_factory=dict)
    operation_methods: dict[str, str] = field(default_factory=dict)
    write_operations: set[str] = field(default_factory=set)
    cli_commands: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _HookIndex:
    pages: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    all_test_ids: set[str] = field(default_factory=set)
    all_labels: set[str] = field(default_factory=set)
    hook_contracts: dict[str, str] = field(default_factory=dict)
    page_hook_contracts: dict[str, dict[tuple[str, str], set[str]]] = field(default_factory=dict)

    def add_page(self, page: Any, tids: set[str], labels: set[str]) -> None:
        if isinstance(page, str) and page:
            entry = self.pages.setdefault(page, {"test_ids": set(), "required_labels": set()})
            entry["test_ids"].update(tids)
            entry["required_labels"].update(labels)
        self.all_test_ids.update(tids)
        self.all_labels.update(labels)

    def add_links(self, page: Any, linked: str, handles: tuple[set[str], set[str]]) -> None:
        if not linked:
            return
        tids, labels = handles
        pkey = page if isinstance(page, str) else ""
        bucket = self.page_hook_contracts.setdefault(pkey, {})
        for tok in sorted(tids):
            self.hook_contracts.setdefault(tok, linked)
            bucket.setdefault(("ui_test_id", tok), set()).add(linked)
        for lbl in sorted(labels):
            self.hook_contracts.setdefault(lbl, linked)
            bucket.setdefault(("required_label", lbl), set()).add(linked)


def _clean_str(val: Any) -> str:
    return val.strip() if isinstance(val, str) and val.strip() else ""


def _extract_strings(raw: Any) -> set[str]:
    values = raw.values() if isinstance(raw, dict) else (raw if isinstance(raw, (list, tuple)) else ())
    return {item.strip() for item in values if isinstance(item, str) and item.strip()}


def _route_kind(route: dict[str, Any]) -> str:
    kind = route.get("kind")
    return kind if isinstance(kind, str) and kind else "http"


def _record_route_op(routes: _RouteIndex, op_id: str, route: dict[str, Any]) -> str:
    kind = _route_kind(route)
    routes.operations.add(op_id)
    routes.operation_kinds[op_id] = kind
    method = _clean_str(route.get("method")).upper()
    if method:
        routes.operation_methods[op_id] = method
        if method in WRITE_HTTP_METHODS:
            routes.write_operations.add(op_id)
    return kind


def _add_consumed(routes: _RouteIndex, doc: dict[str, Any], field_name: str = "") -> None:
    grants = doc.get("grants_and_standins")
    consumed = grants.get("consumed_operations") if isinstance(grants, dict) else None
    for item in consumed if isinstance(consumed, list) else ():
        op_id = item.get(field_name) if (field_name and isinstance(item, dict)) else (item if not field_name else None)
        if isinstance(op_id, str) and op_id:
            routes.operations.add(op_id)
            routes.operation_kinds.setdefault(op_id, "http")


def _add_v2_operations(routes: _RouteIndex, doc: dict[str, Any]) -> None:
    for op in doc.get("operations") if isinstance(doc.get("operations"), list) else ():
        if not isinstance(op, dict) or not isinstance(op.get("contract_id"), str) or not op["contract_id"]:
            continue
        cid = op["contract_id"]
        ta = op.get("transport_and_auth") if isinstance(op.get("transport_and_auth"), dict) else {}
        kind = _route_kind(ta)
        routes.operations.add(cid)
        routes.operation_kinds.setdefault(cid, kind)
        method = _clean_str(ta.get("method")).upper()
        if method and cid not in routes.operation_methods:
            routes.operation_methods[cid] = method
            if method in WRITE_HTTP_METHODS:
                routes.write_operations.add(cid)
        cmd = ta.get("path_or_entrypoint")
        if kind == "script" and isinstance(cmd, str) and cmd:
            routes.cli_commands.add(cmd)


def _index_routes(doc: dict[str, Any], fields: tuple[str, str, str]) -> _RouteIndex:
    id_key, cmd_key, consumed_key = fields
    idx = _RouteIndex()
    for route in doc.get("routes") if isinstance(doc.get("routes"), list) else ():
        if not isinstance(route, dict):
            continue
        op_id = route.get(id_key)
        kind = _record_route_op(idx, op_id, route) if isinstance(op_id, str) and op_id else _route_kind(route)
        cmd = route.get(cmd_key)
        if kind == "script" and isinstance(cmd, str) and cmd:
            idx.cli_commands.add(cmd)
    _add_consumed(idx, doc, consumed_key)
    if consumed_key:
        _add_v2_operations(idx, doc)
    else:
        for cmd in doc.get("cli_commands") if isinstance(doc.get("cli_commands"), list) else ():
            val = cmd.get("command") if isinstance(cmd, dict) else cmd
            if isinstance(val, str) and val:
                idx.cli_commands.add(val)
    return idx


def _index_v2_hooks(doc: dict[str, Any]) -> _HookIndex:
    idx = _HookIndex()
    for hook in doc.get("ui_hooks") if isinstance(doc.get("ui_hooks"), list) else ():
        if not isinstance(hook, dict):
            continue
        tid, label = _clean_str(hook.get("test_id")), _clean_str(hook.get("label"))
        tids = {tid} if tid else set()
        labels = _extract_strings(hook.get("required_labels"))
        if label:
            labels.add(label)
        page = hook.get("route_path")
        idx.add_page(page, tids, labels)
        idx.add_links(page, _clean_str(hook.get("linked_contract_id")), (tids, labels))
    return idx


def _index_legacy_hooks(doc: dict[str, Any]) -> _HookIndex:
    idx = _HookIndex()
    hooks = doc.get("ui_hooks")
    hook_list = [hooks] if isinstance(hooks, dict) else (
        [h for h in hooks if isinstance(h, dict)] if isinstance(hooks, list) else []
    )
    for hook in hook_list:
        idx.add_page(hook.get("page"), _extract_strings(hook.get("test_ids")), _extract_strings(hook.get("required_labels")))
    return idx


def _build_result(doc: Any, routes: _RouteIndex, hooks: _HookIndex) -> dict[str, Any]:
    is_dict = isinstance(doc, dict)
    return {
        "sha256": SC.sha256_canonical(doc) if is_dict else None,
        "version": str(doc.get("contract_version", "1")) if is_dict else None,
        "operations": routes.operations,
        "operation_kinds": routes.operation_kinds,
        "operation_methods": routes.operation_methods,
        "write_operations": routes.write_operations,
        "cli_commands": routes.cli_commands,
        "pages": hooks.pages,
        "all_test_ids": hooks.all_test_ids,
        "all_labels": hooks.all_labels,
        "hook_contracts": hooks.hook_contracts,
        "page_hook_contracts": hooks.page_hook_contracts,
    }


def index_interface_contract(doc: Any) -> dict[str, Any]:
    """Index operations, HTTP methods, CLI commands, and UI hooks from a contract document."""
    if not isinstance(doc, dict):
        return _build_result(doc, _RouteIndex(), _HookIndex())
    if doc.get("_schema") == MODULE_7C_SCHEMA:
        return _build_result(doc, _index_routes(doc, _V2_ROUTE_FIELDS), _index_v2_hooks(doc))
    return _build_result(doc, _index_routes(doc, _LEGACY_ROUTE_FIELDS), _index_legacy_hooks(doc))
