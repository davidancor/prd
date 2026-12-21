# Use case behavior checks

`scripts/activity_diagram.py check` runs the rules below on a merged copy of the stage. Each rule reports under its G-1 row id, such as `UCB.R22`. The rule ID is also its `guide_row`. The c1v source line of the row stays in private files.

The rules follow the c1v phase 3, 4 and 5 UCBD schemas. They read the c1v field names exactly. A behavior with other field names fails the rule. That is the finding, not a defect of the check.

## Where the behaviors sit

- The copy file is `use-case-behaviors-*.json`.
- The behaviors are at `/ucbds`, the c1v name, and at `/records`, the merge target of `stages.json`. Both lists are judged.
- A failing behavior is named by its `id`, the element ID that `merge.py` writes. Without an `id` it is named by `uc_id`.
- Rule `UCB.R07` alone judges the array name.

## Record rules and stage rules

A record rule uses `per_record`. It reports `UCB.Rnn` for behaviors of the open change and `UCB.Rnn.baseline` for every other failing behavior. A stage rule covers the whole file.

A rule that lists an optional field passes when the field is absent. It fails when the field is present and wrong. This is how the Zod source reads a field with `.optional()` or `.default()`.

A string that a row says the behavior "carries" must not be blank.

## Rules that run

| Rule | Class | What fails it |
|---|---|---|
| `R01`, `R02` | stage | `_schema` or `_output_path` is missing or blank. |
| `R03` | stage | `_phase_status` is not `planned`, `in_progress`, `complete` or `needs_revision`. |
| `R04` | stage | `metadata.phase_number` is missing or not an integer from 0 to 12. |
| `R05` | stage | `metadata.revision` is present and is not an integer of 0 or more. `not_run` when `metadata` is not an object. |
| `R06` | stage | One of the 8 other required `metadata` fields is missing or has the wrong type. |
| `R07` | stage | `/ucbds` is not a list. |
| `R09` | stage | `_insertions` is present and an item lacks `phase_slug`, `field_path`, `introduced_in` or `rationale`. |
| `R10` | record | `uc_id` is missing or does not match `UC` and two digits, or `CC`. |
| `R11`, `R12`, `R13`, `R14` | record | `uc_name`, `actor`, `trigger` or `actor_goal` is missing or blank. |
| `R15` | record | An `also_appears_in` item lacks `phase`, `artifact` or `relationship`, or has a `note` that is not a string. |
| `R16` | record | A `relationship` is not `sourced_from`, `also_appears_in`, `derived_from` or `refines`. |
| `R17`, `R18` | record | A precondition or postcondition is not an object with a `clause` string. |
| `R19` | record | A condition `source` is present and is not a string. |
| `R20` | record | `exit_criteria` is present and is not a list of strings. |
| `R21` | record | `steps` is missing, is not a list, or is empty. |
| `R22` | record | A step lacks `step_number`, or it is not a positive integer. |
| `R23` | record | A step `actor` is not `actor`, `system` or `external`. |
| `R24` | record | A step lacks `action`, or it is blank. |
| `R25` | record | `system_response`, `notes` or `step_budget_math` is present with the wrong type. |
| `R26` | record | `alternate_branch` is present and is not a string. |
| `R27` | record | `step_budget_ms` is present and is not a number above 0. |
| `R28` | record | A step sets `step_budget_ms` and has no `step_budget_math`. |
| `R29` | record | A `step_budget_math` lacks `formula` or `kb_source`. |
| `R30` | record | A `step_budget_math` has `inputs`, `kb_section` or `result` of the wrong type. |
| `R54` | record | A step with actor `system` has an action that does not start with `The system shall `. |
| `R56` | record | A step with actor `external` does not follow a step with actor `system`. |
| `R58` | record | `notes` holds no non-blank note. |
| `R60` | record | `preconditions` holds more than 4 items. |
| `R62` | record | `steps` holds more than 16 items. |
| `R67` | stage | A use case of the use-cases copy has no behavior with its `uc_id`. |
| `R68` | stage | A `needs_user_input` key is true, or a text holds the word `TODO` or `TBD`. |
| `S1`, `S1.root` | record, stage | A behavior breaks the phase 5 item schema. Or the file breaks the phase 5 root schema. |
| `S2` | stage | An ID is used by two behaviors, in one list or in both. |

`S1`, `S1.root` and `S2` are not G-1 rows. `S1` and `S1.root` validate the whole copy against the phase 5 schema, as the other stage scripts do.

## Record ids and merge targets

`apply` accepts three record ID shapes. Each lands where the check reads it.

| Record ID | Target | Element |
|---|---|---|
| `p<n>-<key>`, `cr<n>-uc<m>` | `/records`, live in `stages.json` | The body plus `id`. |
| `UC<nn>`, `CC` | `/ucbds` with `id_key` `uc_id`, proposed | The body plus `uc_id`. The body leaves `uc_id` out. |
| `EFF.use-case-behavior.CR-<n>` | `stage-effects.json` | A stage effect. The check ignores it. |

The proposal is `scripts/fixtures/use-case-behavior-merge-targets.json`. Until `stages.json` holds it, a record `UC<nn>` is in `unread_change_records` and gate G5 refuses it.

A new use case needs a companion behavior record whose `uc_id` joins it. Without one, `UCB.R67` rises by one and gate G3 refuses the fold.

`apply` runs every record rule and the item schema on the element, so a record that it accepts passes the record rules of `check`.

## Reading notes

- R12. The row says "names the primary actor". The source field is `actor`. The recon evidence read `primary_actor`, which c1v does not have.
- R05. The source is `.default(0)`, so an absent `revision` is valid. With no `metadata` object there is nothing to judge, so the rule is `not_run`.
- R21. The rule needs a non-empty list. The Zod array also allows an empty one.
- R54 and R56 name "column B" and "other actors". The rules read them onto the Zod step list, where the system column is actor `system` and the other actors are `external`. The two rules wait for R23. When R23 fails anywhere, they are `not_run` with the reason "UCB.R23 failed, so system and external steps cannot be told apart".
- R58. The `notes` list is the UCBD field of the c1v output format. The Zod step list has no UCBD note.
- R62. A diagram holds at most 16 steps. More steps usually mean the use case should split. The rule keeps 16 as the limit.
- R67. The row says "exactly one". The source line says "has a", so the rule asks for at least one. The join is `uc_id` only.
- R68. The source names `needs_user_input: true` and `TODO` or `TBD` placeholders. The rule reads every text of the file.

## R67 and the use-cases copy

The rule reads `--upstream use-cases=<copy>`. A use case is a node `uc<N>` on a page that `stage-files.json` lists for a canvas, or a record of kind `use_case`. A record with action `retire` removes it.

The behavior id of use case `uc72` is `UC72`. The same number under another spelling, such as `uc1` and `uc01`, is one use case. An id with no `uc<N>` form, such as `i16`, or a number above 99 has no `UCnn` form. Such a use case always fails the rule.

Without `--upstream`, or with a canvas that cannot be read, the rule is `not_run`. An upstream copy with no `stage-files.json` is bad input and exits 2.

## Rules that are `not_run`

| Rows | Reason |
|---|---|
| `R31` to `R53`, `R64`, `R65`, `R66` | The activity canvas is not a stage artifact. |
| `R57` | The context diagram is not an upstream copy of this stage. |
| `R05` | The file has no `metadata` object, see R04 and R06. |
| `R54`, `R56` | UCB.R23 failed, so system and external steps cannot be told apart. |

The rows `R31` to `R53` come from the phase 10 schema and the SysML agent. They judge nodes, edges, swimlanes and concurrency of a drawing. `R64` to `R66` judge the drawing and its manifest. These rows run when the canvas becomes a stage artifact.

## Rows with no rule

| Row | Reason |
|---|---|
| `R08`, `R69`, `R70`, `R71`, `R72` | Not a design rule. They judge spreadsheet and slide exports, not a design file. |
| `R55` | Whether a step names a component needs a reader. No list of technology names is in the source. |
| `R59` | The source test is whether a clause can be written as a boolean. That needs a reader. |
| `R61` | A transitional ending is a handoff to another use case. Only a reader can tell. |
| `R63` | In the Zod step list the system column is the one `system` value of the actor enum. Rule R23 holds it. |

## Fresh package

`check --package <folder> --report <file> --upstream use-cases=<copy>` judges a package of `behaviors.json` (`{"records": [...]}`) and `verification.json`. It reads no `--copy`.

| Rule | Fails when |
|---|---|
| `P1` | A behavior ID is used twice. |
| `P2` | A use case of the upstream copy has no behavior with its `uc_id`. It is `not_run` when the copy is not passed. |
| `P3` | A behavior is in no independent review that names all four tests, `one_obligation`, `observer_check`, `no_promise_away` and `faithful`. |

`verification.json` holds `reviews: [{kind: "independent", row_ids, tests}]`, and `row_ids` lists behavior IDs.
