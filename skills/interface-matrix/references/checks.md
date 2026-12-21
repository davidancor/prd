# Interface matrix checks

`check --copy <copy> --report <report.json>` runs every rule below on the copy. The copy holds one `interface-specs-v1*.json` file.

Exit codes are 0 for pass, 1 for a failing rule, and 2 for bad input. A missing `jsonschema` module is bad input. A missing `openpyxl` module is bad input when `--workbook` is given.

A `record` rule judges only the IDs that `merge-provenance.json` lists in `change_records`. Every other failing record counts under `<rule>.baseline`, a `stage` rule.

## Rules

| Rule | Class | Fails when |
|---|---|---|
| `IM.S1`, `IM.S1.baseline` | record, stage | An interface or chain breaks the pinned schema copy. An empty value passes only when the record marks it Estimate. |
| `IM.S1.root` | stage | The file root breaks the pinned schema copy. |
| `IM.R1` | stage | A matrix row has no tab, no label or kind, names a tab that does not exist, holds a value that is not text or a number, or has units with no value. |
| `IM.R2` | stage | An N2 interface has no group, or more than one, on the tab of its provider. |
| `IM.R3` | stage | An N2 interface between two subsystems has no Received row, or more than one, on the tab of its consumer. |
| `IM.R4` | stage | An N2 external interface has no group, or more than one, on its tab. |
| `IM.R5` | stage | A row provides to its own tab or receives from it. |
| `IM.R6` | stage | A row with a value has no Source entry. |
| `IM.R7` | stage | A spec row with no value has no Provisional mark. |
| `IM.R8` | stage | A form pair that form-function lists for an interface or external exchange has no row, or no interface or external exchange of the file has a form pair. |
| `IM.R9`, `IM.R9.baseline` | record, stage | A cite resolves to no ID in the upstream copy it names. A form pair end that is null is no cite. |
| `IM.R10`, `IM.R10.baseline` | record, stage | A value has no source. An empty value has no Estimate mark. A record cites nothing. A source or mark names no field. |
| `IM.R11`, `IM.R11.baseline` | record, stage | A chain sum is a number while a hop has no p95, or the sum is not the sum of its hops, or `budget_ok` does not match the sum and the target. |
| `IM.R12` | stage | The workbook tabs, header row, row counts, interface groups or budget rows differ from the JSON. The check opens the workbook with `openpyxl`. |
| `IM.R13`, `IM.R13.baseline` | record, stage | An interface or external interface lacks the champion field or the two due date fields. Empty values pass. The markdown counts them. |
| `IM.R14` | stage | The markdown lacks a section, or its counts, values per field, ID lists or chain sums differ from the JSON. |
| `IM.R15` | stage | The subsystems differ from the subsystem map, or an N2 group sits in no subsystem or in two. |
| `IM.R16` | stage | An N2 interface, external interface or chain has no record, a record is not in the N2 chart, or an interface runs between other groups than N2 says. |

Workbook headers have no spacer columns. Subsystem tabs end with Group and Item. Provisional uses X for estimates and unresolved values.

`IM.R1` to `IM.R7` are the seven checks of the hand build that this stage replaces, renumbered. `IM.R1` takes the place of the converter check, with the row shape the new workbook writer takes.

## Rules that could not run

A rule reports `not_run` with the reason as evidence when its input is missing. It is a failing `stage` rule and counts one failure.

| Missing input | Rules not run |
|---|---|
| `--upstream n2=` | `IM.R2`, `IM.R3`, `IM.R4`, `IM.R9`, `IM.R16` |
| `--upstream form-function=` | `IM.R8`, `IM.R9` |
| any other upstream copy | `IM.R9` |
| `--workbook` | `IM.R12` |
| `--markdown` | `IM.R14` |
| `--subsystem-map` | `IM.R15` |

A rule that raises on bad data fails, with the error as evidence. It is never `not_run`.

## Record kinds of `apply`

A retire record needs no body. An `EFF.interface-matrix.<CR>` record gets the shape check only.

The change record of an interface, an external interface or a chain carries the prefix `IM.`, as in `IM.IF-43`. `n2` holds the same IDs, and rule `T6` of `prd:change` allows a record ID once in a change. The element in the file keeps its bare ID. `apply` refuses the bare form and names the prefixed one. A problem line of `apply` names the record ID. A rule of `check` names the element.

| Record ID | Element ID | Lands in | Checked against |
|---|---|---|---|
| `IM.IF-<n>` | `IF-<n>` | `/interfaces`, key `interface_id` | `IM.S1`, `IM.R10`, `IM.R13` |
| `IM.EXT-<n>` | `EXT-<n>` | `/external_interfaces` | `IM.R10`, `IM.R13` |
| `IM.SF-<n>`, `IM.CL-<n>` | `SF-<n>`, `CL-<n>` | `/chain_budgets`, key `chain_id` | `IM.S1`, `IM.R10` |
| `BA.<n>` | `BA.<n>` | `/budget_allocation` | `IM.R10` |

`apply` does not run `IM.R9` or `IM.R11`. They read the upstream copies and the other records. Run `check` on the merged copy right after `apply`.

## Negative fixtures

| Fixture | Rule | Record |
|---|---|---|
| `fixtures/negative/hard-coded-cite.json` | `IM.R9` | `IF-02` cites `NFR.04` and `FM.IF-02`, which no upstream copy holds |
| `fixtures/negative/value-without-source.json` | `IM.R10` | `IF-01` gets a timeout with no source and no Estimate mark |
| `fixtures/negative/chain-sum-number.json` | `IM.R11` | `SF-1` sums to a number while `IF-01` has no p95 |
| `fixtures/negative/workbook-one-row-fewer.json` | `IM.R12` | The tab `SS.2 Lending` loses its last row |
