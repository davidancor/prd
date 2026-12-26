"""Upstream artifact loaders and indexers for verification_pack."""
from dataclasses import dataclass
import os
import sys
import types
from typing import Any, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
CHANGE_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import stage_contract as SC  # noqa: E402
from prd_scope_model import UseCases, parse_uc_ref  # noqa: E402


@dataclass(frozen=True)
class UpstreamBundle:
    """Loaded and indexed upstream artifacts available during verification-pack checks."""

    ic: Optional[dict[str, Any]]
    acc: Optional[dict[str, Any]]
    as_rows: Optional[dict[str, Any]]
    fmea_ids: Optional[frozenset[str]]
    uc_model: Any


def load_single_upstream(copy_path, pattern, label):
    """Load one upstream document from copy_path matching pattern."""
    docs = SC.copy_docs(copy_path)
    if len(docs) == 1:
        return next(iter(docs.values()))
    try:
        return SC.one_doc(docs, pattern)
    except SC.BadInput as exc:
        raise SC.BadInput(f"upstream {label} at {copy_path}: {exc}") from exc


def _index_v1_routes(doc, ops, op_kinds):
    cli_cmds = set()
    for route in doc.get("routes") or []:
        if not isinstance(route, dict):
            continue
        cid = route.get("contract_id")
        kind = route.get("kind", "http")
        if isinstance(cid, str) and cid:
            ops.add(cid)
            op_kinds[cid] = kind
        if kind == "script" and isinstance(route.get("path_or_entrypoint"), str):
            cli_cmds.add(route["path_or_entrypoint"])
    grants = doc.get("grants_and_standins") or {}
    if isinstance(grants, dict):
        for cop in grants.get("consumed_operations") or []:
            if isinstance(cop, dict) and isinstance(cop.get("contract_id"), str):
                ops.add(cop["contract_id"])
                op_kinds.setdefault(cop["contract_id"], "http")
    return cli_cmds


def _index_v1_hooks(doc):
    pages, all_test_ids = {}, set()
    for hook in doc.get("ui_hooks") or []:
        if not isinstance(hook, dict):
            continue
        page, tid = hook.get("route_path"), hook.get("test_id")
        if isinstance(page, str) and page:
            entry = pages.setdefault(page, {"test_ids": set(), "required_labels": set()})
            if isinstance(tid, str) and tid:
                entry["test_ids"].add(tid)
        if isinstance(tid, str) and tid:
            all_test_ids.add(tid)
    return pages, all_test_ids


def _index_v1_contract(doc):
    ops, op_kinds = set(), {}
    cli_cmds = _index_v1_routes(doc, ops, op_kinds)
    pages, all_test_ids = _index_v1_hooks(doc)
    return {
        "sha256": SC.sha256_canonical(doc),
        "version": str(doc.get("contract_version", "1")),
        "operations": ops,
        "operation_kinds": op_kinds,
        "cli_commands": cli_cmds,
        "pages": pages,
        "all_test_ids": all_test_ids,
        "all_labels": set(),
    }


def _index_legacy_routes(doc, ops, op_kinds):
    cli_cmds = set()
    for route in doc.get("routes") or []:
        if isinstance(route, dict) and isinstance(route.get("operation_id"), str):
            oid, kind = route["operation_id"], route.get("kind", "http")
            ops.add(oid)
            op_kinds[oid] = kind
            if kind == "script" and isinstance(route.get("command"), str):
                cli_cmds.add(route["command"])
    grants = doc.get("grants_and_standins") or {}
    if isinstance(grants, dict):
        for op_id in grants.get("consumed_operations") or []:
            if isinstance(op_id, str):
                ops.add(op_id)
                op_kinds.setdefault(op_id, "http")
    for cmd in doc.get("cli_commands") or []:
        if isinstance(cmd, dict) and isinstance(cmd.get("command"), str):
            cli_cmds.add(cmd["command"])
        elif isinstance(cmd, str):
            cli_cmds.add(cmd)
    return cli_cmds


def _index_legacy_hooks(doc):
    hooks = doc.get("ui_hooks")
    hook_list = [hooks] if isinstance(hooks, dict) else (
        [h for h in hooks if isinstance(h, dict)] if isinstance(hooks, list) else []
    )
    pages, all_test_ids, all_labels = {}, set(), set()
    for hook in hook_list:
        page = hook.get("page")
        raw_tids = hook.get("test_ids")
        raw_labels = hook.get("required_labels")
        tids = set(raw_tids.values()) if isinstance(raw_tids, dict) else set()
        labels = set(raw_labels.values()) if isinstance(raw_labels, dict) else set()
        if isinstance(page, str):
            pages[page] = {"test_ids": tids, "required_labels": labels}
        all_test_ids.update(tids)
        all_labels.update(labels)
    return pages, all_test_ids, all_labels


def index_interface_contract(doc):
    """Index operations, CLI commands, and UI hooks from an interface-contract document."""
    if isinstance(doc, dict) and doc.get("_schema") == "module-7c.interface-contract.v1":
        return _index_v1_contract(doc)
    ops, op_kinds = set(), {}
    cli_cmds = _index_legacy_routes(doc, ops, op_kinds) if isinstance(doc, dict) else set()
    pages, all_test_ids, all_labels = _index_legacy_hooks(doc) if isinstance(doc, dict) else ({}, set(), set())
    return {
        "sha256": SC.sha256_canonical(doc) if isinstance(doc, dict) else None,
        "version": str(doc.get("contract_version", "1")) if isinstance(doc, dict) else None,
        "operations": ops,
        "operation_kinds": op_kinds,
        "cli_commands": cli_cmds,
        "pages": pages,
        "all_test_ids": all_test_ids,
        "all_labels": all_labels,
    }


def _extract_binding_map(doc):
    if not isinstance(doc, dict):
        return None
    ledger = doc.get("obligation_bindings")
    if isinstance(ledger, dict) and isinstance(ledger.get("entries"), list):
        return [e for e in ledger["entries"] if isinstance(e, dict) and isinstance(e.get("test_sha"), str)]
    if isinstance(doc.get("binding_map"), list):
        return doc["binding_map"]
    nested = doc.get("acceptance_suite")
    if isinstance(nested, dict) and isinstance(nested.get("binding_map"), list):
        return nested["binding_map"]
    return None


def index_acceptance_suite(doc):
    """Index test rows, compiled tests by sha, and binding map entries from an acceptance suite."""
    rows, tests_by_sha = {}, {}
    suite_sha = doc.get("suite_sha") if isinstance(doc, dict) else None
    for row in (doc.get("test_rows") if isinstance(doc, dict) else None) or []:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            rows[row["id"]] = row
    for test in (doc.get("tests") if isinstance(doc, dict) else None) or []:
        if isinstance(test, dict) and isinstance(test.get("test_sha"), str):
            tests_by_sha[test["test_sha"]] = test
    for entry in _extract_binding_map(doc) or []:
        if isinstance(entry, dict) and isinstance(entry.get("test_row_id"), str):
            rows[entry["test_row_id"]] = entry
    return {"rows": rows, "suite_sha": suite_sha, "tests_by_sha": tests_by_sha}


def _resolve_use_case_model_path(copy_path):
    if os.path.isfile(copy_path):
        return None if os.path.basename(copy_path) == "stage-files.json" else copy_path
    if not os.path.isdir(copy_path):
        return None
    names = sorted(n for n in os.listdir(copy_path) if os.path.isfile(os.path.join(copy_path, n)))
    models = [
        n for n in names
        if (n == "use-case-model.json" or (n.startswith("use-case-model-") and n.endswith(".json")))
        and not n.endswith(".openflow.json")
    ]
    if len(models) == 1:
        return os.path.join(copy_path, models[0])
    if len(models) > 1:
        raise SC.BadInput(f"upstream use-cases at {copy_path}: multiple use-case-model files: {', '.join(models)}")
    if "stage-files.json" in names:
        return None
    hits = [n for n, d in SC.copy_docs(copy_path).items() if isinstance(d, dict) and isinstance(d.get("use_cases"), list)]
    return os.path.join(copy_path, hits[0]) if len(hits) == 1 else None


def _legacy_base_uc_refs(copy_path):
    docs = SC.copy_docs(copy_path)
    files = docs.get("stage-files.json") if isinstance(docs.get("stage-files.json"), dict) else {}
    ids = []
    for rec in files.get("records") or []:
        if isinstance(rec, dict) and rec.get("kind") == "use_case" and rec.get("id") is not None:
            rid = str(rec["id"])
            ids = [item for item in ids if item != rid] if rec.get("action") == "retire" else ids + [rid]
    refs = set()
    for item in ids:
        ref = parse_uc_ref(item)
        if ref is not None and ref.kind == "uc":
            refs.add(ref)
    return frozenset(refs)


def load_use_cases(copy_path):
    """Load upstream use cases via UseCases.read or legacy stage-files.json fallback."""
    model_path = _resolve_use_case_model_path(copy_path)
    if model_path is None:
        return _legacy_base_uc_refs(copy_path)
    try:
        return UseCases.read(model_path)
    except (OSError, ValueError) as exc:
        raise SC.BadInput(f"upstream use-cases at {copy_path}: {exc}") from exc


def unknown_base_uc_refs(uc_ids, uc_state):
    """Return raw use-case references that do not name a known base use case."""
    if isinstance(uc_state, UseCases):
        return uc_state.unknown_base_refs(uc_ids)
    out = []
    for raw in uc_ids:
        ref = parse_uc_ref(raw)
        if ref is None or ref.kind != "uc" or ref not in uc_state:
            out.append(str(raw))
    return out


def index_fmea(doc):
    """Return the set of FMEA row/mode IDs declared in doc."""
    ids = set()
    for key in ("rows", "failure_modes"):
        for row in doc.get(key) or []:
            if isinstance(row, dict):
                rid = row.get("id") or row.get("mode_id")
                if isinstance(rid, str):
                    ids.add(rid)
    return frozenset(ids)


def load_upstreams(upstream_map):
    """Load and index every configured upstream stage for verification-pack check."""
    up = types.MappingProxyType(dict(upstream_map))
    ic_doc = load_single_upstream(up["interface-contract"], "interface-contract*.json", "interface-contract") if "interface-contract" in up else None
    as_doc = load_single_upstream(up["acceptance-suite"], "acceptance-suite*.json", "acceptance-suite") if "acceptance-suite" in up else None
    fmea_doc = load_single_upstream(up["fmea"], "fmea*.json", "fmea") if "fmea" in up else None
    ic_index = index_interface_contract(ic_doc) if ic_doc is not None else None
    as_index = index_acceptance_suite(as_doc) if as_doc is not None else None
    fmea_ids = index_fmea(fmea_doc) if fmea_doc is not None else None
    uc_model = load_use_cases(up["use-cases"]) if "use-cases" in up else None
    return UpstreamBundle(
        ic=ic_index,
        acc=as_index,
        as_rows=as_index["rows"] if as_index is not None else None,
        fmea_ids=fmea_ids,
        uc_model=uc_model,
    )
