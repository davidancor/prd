"""Upstream artifact loaders and indexers for verification_pack."""
from dataclasses import dataclass
import os
import sys
from typing import Any, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
CHANGE_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "change", "scripts"))
if CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, CHANGE_SCRIPTS)

import ic_index  # noqa: E402
import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
from prd_scope_model import UseCases, parse_uc_ref  # noqa: E402

index_interface_contract = ic_index.index_interface_contract


@dataclass(frozen=True)
class UpstreamBundle:
    """Loaded and indexed upstream artifacts available during verification-pack checks."""

    ic: Optional[dict[str, Any]]
    acc: Optional[dict[str, Any]]
    as_rows: Optional[dict[str, Any]]
    fmea_ids: Optional[frozenset[str]]
    uc_model: Any


def _read_stage_doc(store, stage, pattern):
    if not store.has(stage):
        return None
    copy_path = store.path(stage)
    try:
        return store.one_doc(stage, pattern)
    except RE.NotRun as exc:
        if os.path.isfile(copy_path):
            return next(iter(store.docs(stage).values()))
        raise SC.BadInput(f"upstream {stage} at {copy_path}: {exc}") from exc
    except SC.BadInput as exc:
        raise SC.BadInput(f"upstream {stage} at {copy_path}: {exc}") from exc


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
    store = RE.UpstreamStore(upstream_map)
    ic_doc = _read_stage_doc(store, "interface-contract", "interface-contract*.json")
    as_doc = _read_stage_doc(store, "acceptance-suite", "acceptance-suite*.json")
    fmea_doc = _read_stage_doc(store, "fmea", "fmea*.json")
    ic_indexed = index_interface_contract(ic_doc) if ic_doc is not None else None
    as_indexed = index_acceptance_suite(as_doc) if as_doc is not None else None
    fmea_ids = index_fmea(fmea_doc) if fmea_doc is not None else None
    uc_model = load_use_cases(store.path("use-cases")) if store.has("use-cases") else None
    return UpstreamBundle(
        ic=ic_indexed,
        acc=as_indexed,
        as_rows=as_indexed["rows"] if as_indexed is not None else None,
        fmea_ids=fmea_ids,
        uc_model=uc_model,
    )
