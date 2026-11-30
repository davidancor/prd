# Sources

The stage schema is owned by prd. No outside schema fits this stage, and no outside file is copied or read at check time.

The `guide_row` of each rule in a report is the rule ID. The source of each rule stays in the private files of the maintainer.

## Local files

| File | Read by |
|---|---|
| `acceptance-suite.schema.json` | `AS.S1`, `apply` |

Each report lists it under `sources`, with the sha256 of the file the check read and an empty commit, because prd owns it.

## Where the rules come from

- A recon of a generator that writes one binary test per requirement, NFR and interface row, with no model call. It gave the test rows, rules `AS.R3` and `AS.R4`, and the record field list.
- The test-strategy stage held these rows first, as `TS.R5` to `TS.R7` and parts of `TS.R3`, `TS.R10` and `TS.R11`. On 2026-11-17 the rows became a stage of their own. `checks.md` maps each rule to its old number.
- The coding-guidelines stage gave the number tokens and value forms of `AS.R5`, the not-run form of absent copies, and the layout of this skill.

## Defects the checks block

| Defect | Rule |
|---|---|
| A requirement, NFR or interface has no test, and nothing says why | `AS.R3` |
| One test proves two requirements, so a pass hides which one failed | `AS.R4` |
| A pass condition states a number that differs from its requirement | `AS.R5` |
| A row names a test level that the test strategy does not hold | `AS.R2` |
| The markdown that a reader reads differs from the file the check judges | `AS.R7` |
| A value with no source is filled with a made-up number | A value with no source stays `null` as `Estimate` |
