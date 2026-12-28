# Sources

The stage schema is owned by prd. It replaces an earlier output with no ID or cite field on any row. No external schema is copied or read at check time.

The `guide_row` of each rule in a report is the rule ID. The source of each rule stays in the private files of the maintainer.

## Local files

| File | Read by |
|---|---|
| `coding-guidelines.schema.json` | `CG.S1`, `apply` |
| `conventions.md` | `CG.R1`, `CG.R13` |

Each report lists both files under `sources`, with the sha256 of the file the check read and an empty commit, because prd owns them.

## Where the method comes from

- A generator recon on 2026-11-17 supplied fields, enforcement kinds, rules `CG.S1` to `CG.R9`, and defects from recorded responses.
- A worked case from one client design, 2026-11-17: twelve naming rules, nine lint rules, a trial linter config, and the calls on counted rules. Its decisions 8 and 9 give `tracking`, `limit` and rule `CG.R10`. Its rule that no linter rule is on without an ID gives rule `CG.R11`. The case is a draft and has not run in its code repo.
- The hand specs of that design for the class model, the data schema and the API design. Their naming keys are the fields rule `CG.R12` reads. A guideline cites them and never restates them.
- Three naming rulings of a design review of that design: one rule for key column names, one owner class per operation, and one rename map.
- The brief of this stage added `CG.R10` to `CG.R12`, the project input `tooling`, the convention list, and the five negative fixtures.

No rule comes from the naming table of the earlier output. That table was the same in 9 of 9 recorded responses, whatever the stack.

## Defects the checks block

The recon found each defect in the earlier generator. Each row names the rule that fails it here.

| Defect | Rule |
|---|---|
| The generator took no NFR, failure mode, decision or data flow as input | `CG.R1`, `CG.R6`, and the required upstream copies |
| Rows had no ID, so nothing later could cite one | `CG.S1`, `CG.R7` |
| A failed model call saved a default set as a real result | The script writes nothing on a failure, and a value with no source stays `null` as `Estimate` |
| Only 6 of 43 forbidden rows named a configured lint rule | `CG.R3`, `CG.R11` |
| The linter was one tool, and many rule names came from another | `CG.R8` |
| A lint rule value said that code review enforces it | The enforcement kind `review` needs a reason, and `CG.R9` counts it |
| Three sources gave three limits for one function length, and no number pointed to a constant | `CG.R5` |
| Config helper functions had no caller, and nothing checked the config | `build` writes the config, and `CG.R11` checks it |
| No test compared a forbidden row with the lint rules | `CG.R11` and the negative fixtures |

## Stronger than the recon proposed

- `CG.R5` also reads the numbers in the linter options. A complexity limit with no source was one of the recon's defects.
- `CG.R11` builds the expected config from the rules and compares it with the config in the copy, so a stale config fails.
- `CG.R1` resolves a cite through its pointer when it has one. A value under a key such as `legacy_id` is not a record ID.
