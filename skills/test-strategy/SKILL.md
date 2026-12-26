---
name: test-strategy
description: Write, check or build the test strategy of a design after requirements, use cases, FMEA, the decision network and N². Use for test gates by cost with a time budget each, test levels and their commands, acceptance flows with one command and one printed result, and the reason a level runs in no gate. Each record has an ID and cites the design. The test row of each requirement, NFR and interface is in acceptance-suite. Produces test-strategy-v1 JSON and a markdown table.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Test strategy

A test strategy says what runs when, how long it may take, and which flows prove the use cases. Each gate runs a set of test levels at one moment, such as before a commit or before a merge. Each acceptance flow is one command with one printed result. A level that runs in no gate gets a disposition that says why.

The binary test row of each requirement, NFR and interface is in `acceptance-suite`, which reads this stage for the level that runs each row. The split is of 2026-11-17.

The agent writes one JSON file per run, `test-strategy-v1-<stamp>.json`. The script builds the markdown from it and checks both. It never edits an upstream file.

## Inputs

Upstream copies, all read in full:

- `requirements`: functional requirements, NFRs, constants and budgets. A gate cites a budget, a constant or an NFR, and takes its time budget from a constant. A flow may cite the requirement it proves.
- `use-cases`: use cases. A flow cites the use case it proves.
- `fmea`: failure modes. A record may cite the failure mode a test guards.
- `decision-network`: decisions. A gate, a level or a flow cites the decision that picked it.
- `n2`: interfaces of the N² chart. A record may cite one.
- `interface-matrix`, when it exists: the interface rows. A flow may cite the interface it crosses.
- `coding-guidelines`, when it exists: the counted and fixed rules. A gate cites the `CG-n` rules it runs and never restates their limits.
- `api-design`, when it exists: operations and error codes. A flow may cite the operation it calls.

Project inputs:

- `tooling`: the rows of the linter, the test framework and the stack, each with `id`, `category`, `product` and `version`. It is the same input that `coding-guidelines` reads. A level cites the row of the framework that runs it, and the row of the stack it needs.
- `markdown`: the markdown that `build` wrote from the copy. Rule `TS.R10` parses it.

Read `references/checks.md` before you write the file. It states each rule and the exact forms the check reads.

## The file

| Key | Holds |
|---|---|
| `gates` | `TG-n`: `moment`, `levels`, `time_budget`, `cites`, and `enforces` for the rules of the coding guidelines |
| `levels` | `TL-n`: `name`, `command`, `needs_stack`, `cites`, and `measured` for one run |
| `flows` | `TF-n`: `command`, `expect`, `cites`, and `level` for the level that runs it |
| `dispositions` | `TD-n`: one cite of a level of this file, and the `reason` |
| `placements` | `TP-n`: `test`, `level` and `gate` for a build control test placed in a level that the gate runs |

A cite is `{stage, id}`, `{stage, pointer}`, `{input, id}` for a project input row, or `{level}` for a level of this file.

A time budget is a number with a unit of `ms`, `s` or `min`, and its source: `stage` and `id`, or `stage` and `pointer`. A budget with no source number is `{"value": null, "basis": "Estimate"}`. Nothing is invented to fill it. A budget from runs is `{"value": 12, "unit": "s", "basis": "Measured"}` and needs no source stage. Each level of its gate carries `measured`: `value`, `unit`, `command`, `date` and `machine`. The budget is at least the sum of those times.

Gates go from the cheapest to the most costly. A later gate has a time budget at or over the one before it.

## Steps

Script paths are relative to this skill folder.

1. Read every upstream copy in full. List the use cases, the requirements, the budgets and constants, the decisions and the counted rules.
2. Write the levels. Each one names its command, says whether it needs a running stack, and cites its tooling row.
3. Write the gates, from the cheapest to the most costly. Each one lists its levels, cites a budget, a constant or an NFR, and takes its time budget from a constant or marks it `Estimate`.
4. Write the acceptance flows first, as failing tests. Each one is one command and one printed result, and cites the use case, requirement or decision it proves.
5. Give every level that runs in no gate a disposition with its reason.
6. Build the markdown into a new folder. Read each failure. Fix the JSON, never the markdown, and build into another folder.
7. Run the check with every upstream copy, the tooling input and the markdown. Fix each failing record, then build and check again.

```sh
python3 "<this skill's base directory>/scripts/test_strategy.py" build --copy <test-strategy-v1-stamp.json> --out-dir <new folder>
python3 "<this skill's base directory>/scripts/test_strategy.py" check --copy <copy> --report <report.json> --upstream requirements=<copy> --upstream use-cases=<copy> --upstream fmea=<copy> --upstream decision-network=<copy> --upstream n2=<copy> [--upstream interface-matrix=<copy>] [--upstream coding-guidelines=<copy>] [--upstream api-design=<copy>] --tooling <tooling.json> --markdown <built markdown>
```

Run the scripts with the one Python that has `jsonschema`. Do not use `python3 -I` when `jsonschema` is a user-site install.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/test_strategy.py" check --copy <merged copy> --report <report.json> --upstream <stage>=<copy>... --tooling <file> --markdown <file>
python3 "<this skill's base directory>/scripts/test_strategy.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

`references/stage-row-proposed.json` holds the stage row, the edges and the merge targets this stage needs in `stages.json`. Lane P adds them. Until then, `apply` refuses a bad record with exit 1, and stops on a good one with exit 2 and `unknown stage test-strategy`.

`draw` is not built. It exits 2.

## Outputs

| File | Contents |
|---|---|
| `test-strategy-v1-<stamp>.json` | The authored file |
| `test-strategy-<stamp>.md` | The counts line, then one table row per gate, level, flow and disposition |
| `<report>.json` | The check report, in the stage report schema |

## Report

- Give the check verdict, then the counts of gates, levels, flows and dispositions.
- List each failing rule with its record IDs and the printed reason.
- List each rule that did not run and the missing input.
- Link the JSON, the markdown and the report with absolute paths.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures in `scripts/fixtures/` are made by hand, for a made-up bakery app. `clean/` passes every rule. Each file in `negative/` changes the clean copy and fails one rule:

| Fixture | Fails |
|---|---|
| `gate-no-cite.json` | `TS.R2`, a gate with no cite |
| `flow-no-expect.json` | `TS.R4`, a flow with a command and no expected result |
| `gate-unknown-level.json` | `TS.R3`, a gate that lists a level the file does not hold |
