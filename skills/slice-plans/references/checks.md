# Slice plans checks

`scripts/slice_plans.py check` runs all seven rules below on a `slice-plans-v1-*.json` copy and writes a `prd.stage-report.v1` report.

| Rule | Class | Guide row | What it checks | Failure evidence |
|---|---|---|---|---|
| `SP.R1` | `stage` | `SP.R1` | JSON validates against `references/slice-plans.schema.json` through `stage_contract.zod_view`, and `slices[0]` is `SL.0` (`slice_kind == "scaffold"`) with `grounds_verification_skill == true`. | Schema error or invalid Slice 0. |
| `SP.R2` | `record` | `SP.R2` | No non-scaffold slice uses a horizontal layer scope (`tables_only`, `apis_only`, `ui_only`, `ffbd_group_only`); every vertical slice carries non-empty `use_case_ids` and `acceptance_test_ids`. | `SL.n` of each horizontal or un-testable slice. |
| `SP.R3` | `stage` | `SP.R3` | `slices[1]` (`SL.1`) is `slice_kind == "core_spine"`, depends only on `["SL.0"]`, and lists bounded `shared_infra_refs` (never `"all"` or `"*"`). | Reason `SL.1` fails the core-spine contract. |
| `SP.R4` | `stage` | `SP.R4` | When 2 or more vertical paths exist, `slices[2]` (`SL.2`) is `slice_kind == "reuse_proof"`, depends on `SL.1`, and has new effort (`new_tables_count + new_operations_count`) at or below every later `parallel_path` slice and `reuse_ratio` at or above every later `parallel_path` slice (unless `rank_override_reason` is non-empty). | Ranking violation naming the out-of-order slice. |
| `SP.R5` | `record` | `SP.R5` | Every vertical slice orders `build_steps` bottom-up (`schema` -> `api` -> `ui` -> `acceptance_flow` -> `feature_map`, skipping inapplicable layers without reversing order), requires `prebuild_contract_and_tests_required == true`, and declares at least one contract operation or UI hook. | `SL.n` of each slice breaking bottom-up or pre-build contract order. |
| `SP.R6` | `record` | `SP.R6` | Every `external_checks[]` entry keeps `standin_blocks_merge == true` and `live_blocks_merge == false`, preventing external live publishing or delayed confirmations from blocking merges while stand-ins remain mandatory. | `SL.n` of each slice with inverted stand-in or live merge gating. |
| `SP.R7` | `stage` | `SP.R7` | When `--upstream verification-pack=<copy>` and/or `--upstream acceptance-suite=<copy>` are passed, every feature slug in `verification-pack` and every `TR-n` in `acceptance-suite` appears in at least one slice or in `deferred[]` with a reason. Also validates `--markdown <BUILD-PLAN.md>` slice count parity when passed. | Missing feature slug, missing `TR-n`, or markdown count mismatch. |
