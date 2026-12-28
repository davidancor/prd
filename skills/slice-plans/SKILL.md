---
name: slice-plans
description: Build, export, and check a vertical-path release plan (slice-plans-v1 JSON + BUILD-PLAN.md) ranked by Slice 0 scaffold and first-boot proof, Path 1 core vertical spine, Path 2 smallest high-reuse proof, and disjoint parallel paths. Replaces flat horizontal FFBD layer waves.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Slice plans

A slice plan turns a verified design into a ranked sequence of thin, testable vertical releases rather than horizontal technical waves.

- **Slice 0 (`SL.0`, `scaffold`)**: local boot, automated QA gate, Day-0 contract/test freeze (`prebuild_contract_and_tests_required: true`), and first-boot grounding that flips `verify-<app>/SKILL.md` from `design-seed` to `proven`.
- **Path 1 (`SL.1`, `core_spine`)**: one primary end-to-end user journey plus only the minimal shared platform functions that journey calls.
- **Path 2 (`SL.2`, `reuse_proof`)**: the smallest remaining journey with the fewest new tables and operations and the highest reuse of Path 1, proving generalization before parallel fan-out.
- **Paths 3..N (`SL.3+`, `parallel_path`)**: independent end-to-end journeys built in parallel once Path 2 lands, each transitively reaching `SL.0` through a cycle-free `depends_on` DAG.

Every `prd.slice-plans.v1` document pins `interface_contract` (`version`, `sha256`), `verification_pack` (`version`, `sha256`), and `handoff_contract` (`day0_freeze`, `pivot_policy`, `ux_audit`, `integration_sweep`, `clock_ticks`, `ssr_budget`, `qa_tenant_isolation`, `vm_dispatch`). Plans with zero `ui_hooks` and zero `"ui"` build steps may set `ux_audit` and `ssr_budget` to `null`; UI-bearing plans require both objects.

Inside every vertical path, tasks run bottom-up (`schema` -> `api` with tests -> `ui` -> `acceptance_flow` -> `feature_map`), wire contracts and held-back tests freeze before builders start, and external provider checks split into blocking stand-in tests versus non-blocking `TBD` live checks.

## Steps

```sh
python3 "<this skill's base directory>/scripts/slice_plans.py" build --spec <spec.json> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/slice_plans.py" export --copy <slice-plans.json> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/slice_plans.py" check --copy <copy> --report <report.json> [--markdown <BUILD-PLAN.md>] [--require-upstream] [--upstream interface-contract=<copy>] [--upstream verification-pack=<copy>] [--upstream acceptance-suite=<copy>]
```

## Contract form

```sh
python3 "<this skill's base directory>/scripts/slice_plans.py" check --copy <merged copy> --report <report.json> [--require-upstream] [--upstream <stage>=<copy>...] [--markdown <file>]
python3 "<this skill's base directory>/scripts/slice_plans.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

- `draw` is not built and exits 2.
- Record IDs for `apply` use `SL.<n>`, `SP.<interface_contract|verification_pack|acceptance_suite|handoff_contract>`, or `EFF.slice-plans.<CR>`.
- `SP.R8` runs as a `record`-scoped rule covering Day-0 pins, `--require-upstream`, slice handle resolution, `SL.0` DAG reachability, and `handoff_contract` invariants.
- `SP.R9` checks `BUILD-PLAN.md` parity via `sp_markdown.py` and reports `not_run` when `--markdown` is omitted.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```
