# Sources

The field layout comes from the module 7 interface specs schema. The `guide_row` of each rule in a report is the rule ID. The source line each rule came from stays in the private files of the maintainer.

## Local copy

| Copy | sha256 |
|---|---|
| `interface-specs-v1.schema.json` | `b54f488a10e2cc0422beaf153dd336c29e65da13436ff15153baa3cbc2e7a41b` |

`interface-specs-v1.schema.json` is a prd copy of the generated source schema at commit `cfa37cd79d778854d2f3af6edaef6958569cffed`. It departs from that file in four descriptions, reworded on 2026-11-17. Three in `math_derivation` name a method note. The one of `n2_row_ref` names no source file. Keys, enums and patterns are unchanged, `kb_source` and `kb-8-atlas` too.

The check reads the bundled copy only. The report lists the copy under `sources` with the commit `cfa37cd7`. To upgrade it, read the new revision with `git show`, compare the contract changes, reword the same descriptions and rerun the tests.

## How the check reads the copy

The check reads the copy through `stage_contract.zod_view`, so unknown keys pass, as in Zod. Two departures from the pinned contract follow from the rules of this stage.

- Two patterns are read wider. `^IF\.[0-9]{2}$` becomes `^IF[-.][0-9]{2,}$` and `^NFR\.[0-9]{2,}$` becomes `^NFR[-.][0-9]{2,}$`. The N2 chart writes `IF-01` and the requirements stage writes `NFR-030`. A cite must name an ID that exists upstream, so the file keeps those IDs.
- An empty value passes `IM.S1` only when its record marks it Estimate. The pinned contract requires a number for `timeout_ms`, an object for `circuit_breaker` and one enum value for `sync_style`. The design gives none of them for most interfaces, and an invented value would break the first rule of this stage.

The refine of the chain budget, `budget_ok` equal to the sum within the target, is not in the JSON Schema. `IM.R11` checks it.

## The source engine

The engine of module 7 picks three protocols from intake values: auth, persistence and telemetry. No prd stage holds the auth and telemetry inputs. The prd data flows hold no persistence input either. So the build applies none of the three decisions. Each stays a gap until a project input or a stage gives its value.

## The source agent

The earlier interface specs agent hard-codes an NFR cite and builds failure mode IDs from an interface ID. `IM.R9` fails both forms. The fixture `negative/hard-coded-cite.json` holds one of each.

## The workbook layout

The workbook uses compact headers without spacer columns. Subsystem tabs end with Group and Item columns. `IM.R1` to `IM.R7` carry the seven row checks of the earlier hand build. The workbook writer is new code.

This stage reads no API design. Transport, auth, error codes and idempotency stay empty until a requirement or a decision gives them.
