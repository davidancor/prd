# Test strategy checks

`check --copy <copy> --report <report.json>` runs every rule below on a merged copy. The copy holds one `test-strategy-v1-<stamp>.json`.

Exit codes are 0 for pass, 1 for any failing rule, and 2 for bad input. Bad input is a missing required upstream copy, a copy with no authored file, an input file that cannot be read, a report that already exists, or a missing `jsonschema` module. No report is written on bad input.

The `guide_row` of each entry is the rule ID, such as `TS.R2`. The trace of each rule stays in the private files of the maintainer.

## Inputs

| Flag | Required | Read by |
|---|---|---|
| `--upstream requirements=<copy>` | yes | R1, R2 budgets, constants and NFRs, R11 requirements and decisions |
| `--upstream use-cases=<copy>` | yes | R1, R11 |
| `--upstream fmea=<copy>`, `n2` | yes | R1 |
| `--upstream decision-network=<copy>` | yes | R1, R11 decisions |
| `--upstream interface-matrix=<copy>` | no | R1 |
| `--upstream coding-guidelines=<copy>` | no | R1, the `enforces` cites of a gate |
| `--upstream api-design=<copy>` | no | R1 |
| `--tooling <file>` | no | R1 input cites |
| `--markdown <file>` | no | R10 |

`tooling` is a JSON object that holds `rows`, each with `id`, `category`, `product` and `version`. `markdown` is the file that `build` wrote.

## Records of the upstream copies

| Kind | Where |
|---|---|
| Requirement | `functional_requirements` or `rows` of `requirements-<n>.json` |
| NFR | `nonfunctional_requirements` or `nfrs` of `requirements-<n>.json` |
| Constant, budget | `parameters` of `constants-*.json`, `budgets` of `budgets-*.json` |
| Decision | `decisions` of `decision-network-*.json`, or the elements of `decisions-*.json` in the requirements copy |
| Use case | any record ID of the use-cases copy |

A record ID of a copy is a value under an `id` key, or a map key shaped like an ID. For the interface-matrix copy, `interface_id` counts too. A value under another key, such as `legacy_id`, is not a record ID.

## Record and stage rules

Records are the elements of `gates`, `levels`, `flows`, `dispositions` and `placements`. A record rule reports two entries, as `Report.per_record` writes them. `<ID>` judges the records of the open change, which `merge-provenance.json` lists. `<ID>.baseline` counts every other failing record. `check` prints one line per failing record with the reason, such as `TS.R2 TG-2: time budget: 12 differs from 10 at the source`.

| Rule | Class | Passes when |
|---|---|---|
| `TS.S1` | record | The file validates against `test-strategy.schema.json` through `stage_contract.zod_view`. An error inside a record is named by its ID. An error outside the records is named by its JSON pointer and counts under `.baseline`. The schema types the fields. The rules below own their presence and counts. |
| `TS.R1` | record | Every cite resolves. A stage cite names one of the eight upstream stages. Its `id` is a record ID of that copy, and its `pointer` resolves in a file of that copy. With both, the element at the pointer holds that ID, or the last pointer part is the ID. An input cite names a row of the input. A level cite names a level of the file. The `enforces` cites of a gate count. |
| `TS.R2` | record | A gate cites a budget, a constant or an NFR of the requirements copy. It has a time budget: a number with a unit and a source that holds that number, a measured number (see below), or `null` marked `Estimate`. |
| `TS.R3` | record | Every level that a gate lists is a level of the file. Every level is in a gate, or a disposition with a reason cites it. A placement names a gate of the file and a level that the gate lists. |
| `TS.R4` | record | Every flow names a command and an expected result, and neither is blank. A flow that names a `level` names a level of the file. |
| `TS.R8` | stage | Each gate with a number has a time budget at or over the last gate before it with a number, in seconds. A gate marked `Estimate` is skipped, and `check` prints it. Evidence is one text item per gate out of order. |
| `TS.R9` | record | Record IDs are unique in the file. No ID that a folded change retired is added again. The second part reads `applied` in `merge-provenance.json`. |
| `TS.R10` | stage | The markdown holds the counts line of the file, and per section one row per record in file order. Each row holds its field: the moment of a gate, the command of a level, the command and the result of a flow, the reason of a disposition. Evidence is text, one item per difference. |
| `TS.R11` | record | Every level and flow has a cite. A flow cites a use case, a requirement or a decision. A disposition cites exactly one level of the file. |

A rule that another rule owns does not fail the same record twice. A cite of a flow that does not resolve fails `TS.R1` only. A gate whose only budget, constant or NFR cite does not resolve fails `TS.R1` and `TS.R2`, because it then cites no budget. A value of an absent copy is not judged by `TS.R2`.

## Retired rule numbers

On 2026-11-17 the test rows became a stage of their own, `prd:acceptance-suite`. These numbers left this stage. They are not reused here.

| Number | Now |
|---|---|
| `TS.R5` | Retired. `AS.R3` of acceptance-suite: each requirement, NFR and interface has one test row or a disposition |
| `TS.R6` | Retired. `AS.R4`: a test row cites one requirement, NFR or interface and holds one value |
| `TS.R7` | Retired. `AS.R5`: each number of a pass condition equals its source |
| `TS.R3` | Kept for gates and levels. The part for the level a test row names is `AS.R2` |
| `TS.R10` | Kept for the gate, level, flow and disposition sections. The test row section is `AS.R7` |
| `TS.R11` | Kept for levels, flows and the dispositions of levels. The disposition of a requirement, NFR or interface is `AS.R8` |

`TS.R1` and `TS.R9` are kept here, and acceptance-suite has its own as `AS.R1` and `AS.R6`.

## Rules that could not run

A rule that lacks an input is reported with `Report.not_run`. It is a failing `stage` entry marked `not_run`, so `fold.py` counts it and leaves it out of the before and after comparison.

| Entry | When | Evidence |
|---|---|---|
| `TS.R1.<stage>` | An optional copy is absent, and a record cites it or reads a value from it | `no --upstream <stage>=<copy>, cited by <IDs>` |
| `TS.R1.tooling` | `--tooling` is absent, and a record cites it | `no --tooling input, cited by <IDs>` |
| `TS.R10` | `--markdown` is absent | `no --markdown input, so the markdown is not read` |

R1 still judges the cites to the copies that are given.

## Time budget sources, rule TS.R2

A gate time budget names its source in one of four forms.

- `stage` and `id`, with an optional `key`. For `requirements`, the ID is the `id` or the `name` of a constant in `constants-*.json` first. Otherwise it is the one element of the copy with that ID, such as an NFR. The number is the element's `value`. A `value` that is a JSON string of an object is parsed. `key` is a slash path into the value, or into the element when it has no `value`, such as `numeric_target/value` of an NFR.
- `stage` and `pointer`. The pointer must resolve in exactly one file of the copy. `key` walks into the value the same way.
- `value: null` with `basis: "Estimate"`. The source holds no number yet.
- `basis: "Measured"` with a number and a unit, and no stage. The number is at least the sum of the `measured` times of the levels of the gate. A level of the gate with no `measured` fails the gate.

A source value that is not a number, such as `unresolved`, fails a time budget that states one.

## Units, rule TS.R8

A time budget has a unit of `ms`, `s` or `min`. R8 compares budgets in seconds, so `5 s` before `10 min` passes, and `10 min` before `5 s` fails. Equal budgets pass. A gate with no budget number or no unit is skipped by R8. R2 fails it.

## apply

`apply` checks each record's shape and its schema, and then the rules that read no other stage.

| ID | Lands in | Checked against |
|---|---|---|
| `TG-<n>` | `/gates` | `definitions/gate`, then R2: a cite of the requirements copy and the form of the time budget |
| `TL-<n>` | `/levels` | `definitions/level`, then R11: a cite |
| `TF-<n>` | `/flows` | `definitions/flow`, then R4 and R11: a cite |
| `TD-<n>` | `/dispositions` | `definitions/disposition`, then R11: one cite of a level |
| `TP-<n>` | `/placements` | `definitions/placement` |
| `EFF.test-strategy.<CR>` | `stage-effects.json` | The shape only |

A record that `apply` accepts can still fail a record rule that reads another stage, so run `check` on the merged copy next. `stage-row-proposed.json` holds these targets. Until lane P adds the stage row to `stages.json`, `apply` refuses a bad record with exit 1 and stops on a good one with exit 2, `unknown stage test-strategy`.

## build

`build --copy <file or copy> --out-dir <dir> [--stamp <stamp>]` writes `test-strategy-<stamp>.md`. It refuses with exit 1 and writes nothing when the file breaks the schema. It reads the markdown back with the parser of R10 before it writes. It never overwrites a file.

## draw

Not built. `draw` exits 2 with `test_strategy.py draw is not built`.
