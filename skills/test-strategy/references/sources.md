# Sources

The stage schema is owned by prd. No outside schema fits this stage, and no outside file is copied or read at check time.

The `guide_row` of each rule in a report is the rule ID. The source of each rule stays in the private files of the maintainer.

## Local files

| File | Read by |
|---|---|
| `test-strategy.schema.json` | `TS.S1`, `apply` |

Each report lists it under `sources`, with the sha256 of the file the check read and an empty commit, because prd owns it.

## Where the method comes from

- A worked case from one client design, 2026-11-17: three gates by cost, a time budget per gate, a pipeline of named steps, a list of left-out test files with the finding behind each, and 25 acceptance flows, each one command or event with one printed result. It gave the gates, the levels, the flows, rules `TS.R2`, `TS.R4` and `TS.R8`, and the call that the file cites counted lint rules and never restates them. The case is a draft. Part of it runs in its code repo.
- A recon of a generator that writes one binary test per requirement, NFR and interface row, with no model call. It gave the test rows, which are in `prd:acceptance-suite` since 2026-11-17.
- The plan of this stage gave the parts of the file and the three first checks: every gate cites a budget or an NFR, every flow names a command and an expected result, every requirement, NFR and interface row has a test row or a reason. The third check is `AS.R3` of acceptance-suite.
- The brief of this stage gave rules `TS.R1` to `TS.R10`, the upstream stages, the project input `tooling` and six negative fixtures. Three of those fixtures and rules `TS.R5` to `TS.R7` moved to acceptance-suite, see `checks.md`.
- The coding-guidelines stage gave the value forms of the time budget, the not-run form of absent copies, and the layout of this skill.

## Defects the checks block

| Defect | Rule |
|---|---|
| A gate states a time with no source, so nothing ties it to a budget | `TS.R2` |
| A flow is an event with no command, or a command with no printed result, so no script can run it | `TS.R4` |
| A costly gate runs before a cheaper one | `TS.R8` |
| The markdown that a reader reads differs from the file the check judges | `TS.R10` |
| A test level runs in no gate, and no one decided to leave it out | `TS.R3` |
| A value with no source is filled with a made-up number | A value with no source stays `null` as `Estimate` |
