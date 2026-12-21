# Acceptance suite checks

`check --copy <copy> --report <report.json>` runs every rule below on a merged copy. The copy holds one `acceptance-suite-v1-<stamp>.json`.

Exit codes are 0 for pass, 1 for any failing rule, and 2 for bad input. Bad input is a missing required upstream copy, a copy with no authored file, a markdown file that cannot be read, a report that already exists, or a missing `jsonschema` module. No report is written on bad input.

The `guide_row` of each entry is the rule ID, such as `AS.R3`. The trace of each rule stays in the private files of the maintainer.

## Inputs

| Flag | Required | Read by |
|---|---|---|
| `--upstream requirements=<copy>` | yes | R1, R3 requirements and NFRs, R4, R5 values, R8 |
| `--upstream n2=<copy>` | yes | R1 |
| `--upstream test-strategy=<copy>` | yes | R1, R2 levels |
| `--upstream interface-matrix=<copy>` | no | R1, R3 interfaces, R4, R8 |
| `--upstream api-design=<copy>` | no | R1, R5 values |
| `--markdown <file>` | no | R7 |

`markdown` is the file that `build` wrote.

## Records of the upstream copies

| Kind | Where |
|---|---|
| Requirement | `functional_requirements` or `rows` of `requirements-<n>.json` |
| NFR | `nonfunctional_requirements` or `nfrs` of `requirements-<n>.json` |
| Constant | `parameters` of `constants-*.json` |
| Level | `levels` of `test-strategy-v1-<n>.json` |
| Interface | `interfaces` of the interface-matrix copy, by `interface_id` or `id`, then `external_interfaces` by `id` |

A record ID of a copy is a value under an `id` key, or a map key shaped like an ID. For the interface-matrix copy, `interface_id` counts too. A value under another key, such as `legacy_id`, is not a record ID.

## Record and stage rules

Records are the elements of `test_rows` and `dispositions`. A record rule reports two entries, as `Report.per_record` writes them. `<ID>` judges the records of the open change, which `merge-provenance.json` lists. `<ID>.baseline` counts every other failing record. `check` prints one line per failing record with the reason, such as `AS.R5 TR-3: offline_minutes: 45 differs from 30 at the source`.

| Rule | Class | Passes when |
|---|---|---|
| `AS.S1` | record | The file validates against `acceptance-suite.schema.json` through `stage_contract.zod_view`. An error inside a record is named by its ID. An error outside the records is named by its JSON pointer and counts under `.baseline`. The schema types the fields. The rules below own their presence and counts. |
| `AS.R1` | record | Every cite resolves. A cite names one of the five upstream stages. Its `id` is a record ID of that copy, and its `pointer` resolves in a file of that copy. With both, the element at the pointer holds that ID, or the last pointer part is the ID. |
| `AS.R2` | record | The level a test row names is a level of the test-strategy copy. |
| `AS.R3` | stage | Every requirement, NFR and interface is cited by exactly one test row, or by no row and by a disposition with a reason. Interfaces are judged only when the interface-matrix copy is given. Evidence is the IDs that fail, in upstream order. |
| `AS.R4` | record | A test row cites exactly one record, and that record is a requirement, an NFR or an interface. Its pass condition holds at most one value. |
| `AS.R5` | record | Each number in the text of a pass condition is a value of the row. Each value equals the number at its source. |
| `AS.R6` | record | Record IDs are unique in the file. No ID that a folded change retired is added again. The second part reads `applied` in `merge-provenance.json`. |
| `AS.R7` | stage | The markdown holds the counts line of the file, and per section one row per record in file order. Each row holds its field: the pass condition of a test row, the reason of a disposition. Evidence is text, one item per difference. |
| `AS.R8` | record | A disposition cites exactly one record, and that record is a requirement, an NFR or an interface. |
| `AS.R9` | record | An independent read covers the test row. The file holds `reviews: [{kind: "independent", row_ids, tests}]`, and a row counts as read only when a review lists its ID and names all four tests, `one_obligation`, `observer_check`, `no_promise_away` and `faithful`. A row that no review covers is a gap. |

A cite that does not resolve fails `AS.R1` only. A cite to an absent copy is not judged by `AS.R4` or `AS.R8`. A value of an absent copy is not judged by `AS.R5`.

## Where each rule came from

On 2026-11-17 the test rows became a stage of their own. The rules moved from the test-strategy stage and took new numbers. The cite and ID rules are in both stages.

| Rule here | Rule of test-strategy before the split |
|---|---|
| `AS.S1` | `TS.S1`, the part for test rows and their dispositions |
| `AS.R1` | `TS.R1`, kept in both stages |
| `AS.R2` | The row part of `TS.R3` |
| `AS.R3` | `TS.R5`, retired there |
| `AS.R4` | `TS.R6`, retired there |
| `AS.R5` | `TS.R7`, retired there |
| `AS.R6` | `TS.R9`, kept in both stages |
| `AS.R7` | The row part of `TS.R10` |
| `AS.R8` | The part of `TS.R11` for dispositions of requirements, NFRs and interfaces |
| `AS.R9` | New in this stage. It is the step `K11` of `fmea` takes |

## Rules that could not run

A rule that lacks an input is reported with `Report.not_run`. It is a failing `stage` entry marked `not_run`, so `fold.py` counts it and leaves it out of the before and after comparison.

| Entry | When | Evidence |
|---|---|---|
| `AS.R1.<stage>` | An optional copy is absent, and a record cites it or reads a value from it | `no --upstream <stage>=<copy>, cited by <IDs>` |
| `AS.R3.interface-matrix` | The interface-matrix copy is absent | `no --upstream interface-matrix=<copy>, so no interface is judged` |
| `AS.R7` | `--markdown` is absent | `no --markdown input, so the markdown is not read` |

R1 still judges the cites to the copies that are given. R3 still judges the requirements and NFRs.

## Numbers, rule AS.R5

A number is a run of digits, with an optional comma group such as `2,000` and an optional decimal part. Text in backticks is code and holds no number. A digit that touches a letter, a dot, a hyphen or a slash before it, or a letter, hyphen or slash after it, is part of a name. So `ERR.01`, `NFR-3`, `TR-12`, `/v2/`, `md5` and `p95` hold no number.

A value entry names its source in one of three forms.

- `stage` and `id`, with an optional `key`. For `requirements`, the ID is the `id` or the `name` of a constant in `constants-*.json` first. Otherwise it is the one element of the copy with that ID, such as an NFR. The number is the element's `value`. A `value` that is a JSON string of an object is parsed. `key` is a slash path into the value, or into the element when it has no `value`, such as `numeric_target/value` of an NFR.
- `stage` and `pointer`. The pointer must resolve in exactly one file of the copy. `key` walks into the value the same way.
- `value: null` with `basis: "Estimate"`. The source holds no number yet. The text then states no number for it.

A source value that is not a number, such as `unresolved`, fails a value that states one.

## apply

`apply` checks each record's shape and its schema, and then the rules that read no other stage.

The change record of a disposition carries the prefix `ACC.`, as in `ACC.TD-5`. `test-strategy` holds `TD-<n>` too, and rule `T6` of `prd:change` allows a record ID once in a change. The element in the file keeps `TD-5`. `apply` refuses the bare form and names the prefixed one. A problem line of `apply` names the record ID. A rule of `check` names the element. A test row keeps `TR-<n>`.

| Record ID | Element ID | Lands in | Checked against |
|---|---|---|---|
| `TR-<n>` | `TR-<n>` | `/test_rows` | `definitions/test_row`, then R4: one cite and at most one value |
| `ACC.TD-<n>` | `TD-<n>` | `/dispositions` | `definitions/disposition`, then R8: one cite |
| `ACC.RV-<n>` | `RV-<n>` | `/reviews` | `definitions/review`, the independent read that R9 looks for |
| `EFF.acceptance-suite.<CR>` | none | `stage-effects.json` | The shape only |

A record that `apply` accepts can still fail a record rule that reads another stage, so run `check` on the merged copy next. `stage-row-proposed.json` holds these targets.

## build

`build --copy <file or copy> --out-dir <dir> [--stamp <stamp>]` writes `acceptance-suite-<stamp>.md`. It refuses with exit 1 and writes nothing when the file breaks the schema. It reads the markdown back with the parser of R7 before it writes. It never overwrites a file.

## draw

Not built. `draw` exits 2 with `acceptance_suite.py draw is not built`.
