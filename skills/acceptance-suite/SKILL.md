---
name: acceptance-suite
description: Write, check or build the acceptance suite of a design after requirements, N² and the test strategy. Use for one binary test row per functional requirement, NFR and interface, each with one cite, the test level that runs it and one pass condition whose number comes from its source, or a disposition that says why the record gets no row. Produces acceptance-suite-v1 JSON and a markdown table.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Acceptance suite

An acceptance suite holds one test per requirement, NFR and interface. Each test row cites one record, names the level of the test strategy that runs it, and states one pass condition, pass or fail. A record that gets no row gets a disposition with the reason.

The agent writes one JSON file per run, `acceptance-suite-v1-<stamp>.json`. The script builds the markdown from it and checks both. It never edits an upstream file.

## Inputs

Upstream copies, all read in full:

- `requirements`: functional requirements, NFRs and constants. Each requirement and NFR gets a row or a disposition. A number in a pass condition comes from a constant or from the NFR.
- `n2`: the interfaces of the N² chart. Only `AS.R1` reads it. A row or a disposition cites an interface of the interface-matrix copy, not of N².
- `test-strategy`: the test levels. A row names the level that runs it.
- `interface-matrix`, when it exists: the interface rows. Each interface and external interface gets a test row or a disposition.
- `api-design`, when it exists: operations and error codes. A pass condition may take a status from it.

Project input:

- `markdown`: the markdown that `build` wrote from the copy. Rule `AS.R7` parses it.

Read `references/checks.md` before you write the file. It states each rule and the exact forms the check reads.

## The file

| Key | Holds |
|---|---|
| `test_rows` | `TR-n`: one cite, `level`, and `pass_condition` with `text` and `values` |
| `reviews` | The independent reads: `kind`, `row_ids` and `tests` |
| `dispositions` | `TD-n`: one cite of a requirement, an NFR or an interface, and the `reason` |

A cite is `{stage, id}` or `{stage, pointer}`.

The words of a pass condition come from the acceptance check of the cited requirement, rewritten as one observable condition. A pass condition that copies the whole acceptance check, with several conditions joined by "and", fails the read below.

A pass condition is one condition, pass or fail. Its text holds at most one number, and that number is a value with its source, in the forms of `checks.md`. A value with no source number is `null` and marked `Estimate`, and the text then states no number. Nothing is invented to fill it.

## Steps

Script paths are relative to this skill folder.

1. Read every upstream copy in full. List the requirements, the NFRs, the interfaces, the constants and the levels of the test strategy.
2. Write one test row per requirement, NFR and interface. Cite the one record, name the level, and take the number of the pass condition from its source.
3. Give every requirement, NFR and interface that gets no row a disposition with its reason.
4. Build the markdown into a new folder. Read each failure. Fix the JSON, never the markdown, and build into another folder.
5. Run the check with every upstream copy and the markdown. Fix each failing record, then build and check again.
6. Hand the built folder to a reader that did not write the rows. For each test row it asks: does the pass condition hold one condition, can an observer run or read it, does it promise nothing that removes a remainder of its source, and does it say what the cited record says. Check each finding against the source, apply the ones that hold, and add `reviews: [{kind: "independent", row_ids, tests}]` to the JSON. `row_ids` lists every test row the reader read, changed or not. `tests` names `one_obligation`, `observer_check`, `no_promise_away` and `faithful`. `AS.R9` fails each row that no such review covers. The author of a row cannot do this pass.

```sh
python3 "<this skill's base directory>/scripts/acceptance_suite.py" build --copy <acceptance-suite-v1-stamp.json> --out-dir <new folder>
python3 "<this skill's base directory>/scripts/acceptance_suite.py" check --copy <copy> --report <report.json> --upstream requirements=<copy> --upstream n2=<copy> --upstream test-strategy=<copy> [--upstream interface-matrix=<copy>] [--upstream api-design=<copy>] --markdown <built markdown>
```

Run the scripts with the one Python that has `jsonschema`. Do not use `python3 -I` when `jsonschema` is a user-site install.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/acceptance_suite.py" check --copy <merged copy> --report <report.json> --upstream <stage>=<copy>... --markdown <file>
python3 "<this skill's base directory>/scripts/acceptance_suite.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

`references/stage-row-proposed.json` holds the stage row, the edges and the merge targets this stage needs in `stages.json`.

The change record of a disposition carries the prefix `ACC.`, as in `ACC.TD-5`. The element in the file keeps `TD-5`. `test-strategy` holds `TD-<n>` too, and `change` allows a record ID once in a change. `apply` refuses the bare form and names the prefixed one. A test row keeps `TR-<n>`. A change carries the independent read of the rows it adds as a record `ACC.RV-<n>` of kind `review`, and the element in the file keeps `RV-<n>`.

`draw` is not built. It exits 2.

## Outputs

| File | Contents |
|---|---|
| `acceptance-suite-v1-<stamp>.json` | The authored file |
| `acceptance-suite-<stamp>.md` | The counts line, then one table row per test row and disposition |
| `<report>.json` | The check report, in the stage report schema |

## Report

- Give the check verdict, then the counts of test rows and dispositions.
- List each failing rule with its record IDs and the printed reason.
- List each rule that did not run and the missing input.
- Link the JSON, the markdown and the report with absolute paths.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures in `scripts/fixtures/` are made by hand, for a made-up bakery app. `clean/` passes every rule. Its test-strategy copy is the clean file of that stage. Each file in `negative/` changes the clean copy and fails one rule:

| Fixture | Fails |
|---|---|
| `requirement-uncovered.json` | `AS.R3`, a requirement with no test row and no disposition |
| `row-two-cites.json` | `AS.R4`, a test row that cites two requirements |
| `number-differs.json` | `AS.R5`, a pass condition whose number differs from its NFR |
