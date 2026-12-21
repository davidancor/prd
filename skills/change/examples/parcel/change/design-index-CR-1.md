# Design index, parcel service, after CR-1

This index lists the files of each stage after CR-1 is folded. Paths are relative to the example folder. A run writes one delta per stage as `change/change-delta-<stage>-CR-1-<stamp>.json`. The new manifest lists each delta with its hash.

| Stage | Files after CR-1 |
|---|---|
| context-diagram | `design/parcel-design-2026-01-10.openflow.json` page 1, and the delta. CR-1 draws on `change/parcel-change-CR-1-2026-01-12.openflow.json`. |
| use-cases | `design/parcel-design-2026-01-10.openflow.json` pages 2 and 3, and the delta. UC04 is drawn on the change canvas. |
| data-flows | `design/data-flows-v1-2026-01-10.json`, `design/data-flows-runtime-envelope-2026-01-10.json`, and the delta. |
| decomposition | `change/regenerated/decomposition-plane-v1-2026-01-20.json` in place of the baseline plane, `design/decomposition-functions-v1-2026-01-10.json`, and the delta. |
| ffbd | `design/ffbd-v1-2026-01-10.json`, and the delta. |
| n2 | `change/regenerated/n2-spec-2026-01-20.json` and `change/regenerated/n2-chart-2026-01-20.json` in place of the baseline pair, and the delta. |
| use-case-behavior | `design/use-case-behaviors-2026-01-10.json`, and the delta. |
| fmea | `change/regenerated/fmea-spec-2026-01-20.json` in place of the baseline spec, and the delta. |
| requirements | `design/requirements-20260110.json`, the constants, budgets and decisions files, five phase documents, and the delta. |
| form-function | `design/form-function-map-v1-20260110.json`, `design/requirement-allocation-20260110.json`, five phase documents, and the delta. |
| decision-network | `design/decision-network-20260110.json`, `design/decision-dsm-20260110.json`, four side documents, and the delta. |
| decision-triage | `design/decision-triage-20260110.json`, and the delta. |
| house-of-quality | `design/house-of-quality-20260110.json`, and the delta. |
| class-model | `design/class-model-v1-2026-01-10.json`, and the delta. |
| interface-matrix | `design/interface-specs-v1-20260110T090000Z.json`, and the delta. |
| data-schema | `design/data-schema-v1-2026-01-10.json`, and the delta. |
| api-design | `design/api-design-v1-20260110T090000Z.json`, and the delta. |
| interface-contract | `design/interface-contract-20260110T090000Z.json`, its Markdown export, and the pickup point effect record in the delta. |
| coding-guidelines | `design/coding-guidelines-v1-20260110T090000Z.json`, `design/lint-config-biome-20260110T090000Z.json`, and the delta. |
| test-strategy | `design/test-strategy-v1-20260110T090000Z.json`, and the delta. |
| acceptance-suite | `design/acceptance-suite-v1-20260110T090000Z.json`, and the delta. |
| verification-pack | `design/verification-pack-v1-20260110T090000Z.json`, and the delta. |
| architecture-handoff | `design/architecture-handoff-20260110.json`, and the delta. |
| slice-plans | `design/slice-plans-v1-20260110T090000Z.json`, `design/slices/slice-1.md` to `slice-3.md`, and the delta. The delta names `change/slice-2-addendum-CR-1.md`. |

The change request is `change/change-request-CR-1-20260112T090000Z.json`. The change report is `change/change-report-CR-1.md`. The fold pins all three files.

Each drawing stage also gets one drawing, `change/<stage>-<stamp>.openflow.json`, unless the run skips the drawings.
