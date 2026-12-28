---
name: design-review
description: Independently review names, classes, data schemas and API operations after their stage checks. Use a review packet to record evidenced findings, repair targets and collisions. Run in a session that did not author the design.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Design review

The stage checks count, parse and match records. Some defects need a reader: a name that says the wrong thing, a class that holds two things, a column that holds a moment as a day. This skill gives the reader one rule list, one packet of records per rule, and one check of the reader's findings.

It is not a stage. It has no `apply` and no `draw`, and `stages.json` has no row for it. It changes no stage file. A fix lands in a stage spec, a build rule or an upstream stage, never in an output file.

## Inputs

- The stage files under review: `class-model`, `data-schema` and `api-design`, and `decomposition` for function names. Give each one as a file or a merged copy folder.
- The data flows the stage files cite, with `--context data-flows=<file>`. Six rules judge what a flow shows, so they do not run without it.
- The session that wrote each stage file. No stage file holds it, so you give it with `--author-session`. Read it from the session that ran the build, by a direct query.
- Your own session ID. You must not be the session that wrote a stage file.

Read `references/checks.md` for the packet, the record names and the check rules. Read the three rule files before you judge.

## Steps

Script paths are relative to this skill folder.

1. Prepare one packet for every stage file under review, in one run.

   ```sh
   python3 "<this skill's base directory>/scripts/design_review.py" prepare --stage class-model=<file> --stage data-schema=<file> --stage api-design=<file> --author-session class-model=<session> --author-session data-schema=<session> --author-session api-design=<session> --context data-flows=<file> --out <plans>/design-review-packet-<YYYYMMDDTHHMMSSZ>.json
   ```

2. Judge each rule on its packet rows only, with the packet's `context` for what a flow shows. Never open a stage file by hand to find records. If a rule needs a field the packet does not show, fix `prepare` first, with a test.
3. Write every finding to one findings file, `design-review-<YYYYMMDDTHHMMSSZ>.json`. Copy the `packet_sha256` line that `prepare` prints into the file. Give each rule a verdict: `findings`, or `no_finding` with the count of rows you judged.
4. Write the collision table before any finding is final. Then run the check.

   ```sh
   python3 "<this skill's base directory>/scripts/design_review.py" check --findings <findings.json> --packet <packet.json> --report <report.json>
   ```

5. Fix each failing rule in the findings file and check again. When only `DR.K8` fails, build the markdown and check with it.

   ```sh
   python3 "<this skill's base directory>/scripts/design_review.py" build --findings <findings.json> --packet <packet.json> --out <plans>/design-review-<YYYYMMDDTHHMMSSZ>.md
   python3 "<this skill's base directory>/scripts/design_review.py" check --findings <findings.json> --packet <packet.json> --report <report-2.json> --markdown <plans>/design-review-<YYYYMMDDTHHMMSSZ>.md
   ```

Use the Python that has `jsonschema`. Every command refuses to overwrite a file.

## How to judge a rule

- Apply the rule's `Test` line to each row. The `Break` and `Fix` lines show one case. They are not the only case.
- Judge every row. A rule with no finding still needs its count, so a skipped rule fails `DR.K6`.
- One finding may name several records of one stage, such as two operation names that use two words for one act.
- A rule's `Test` says when a stage rule already covers part of it. Do not report that part again. The table "Moved to a stage check" of each rule file names the owner.
- A word or a name that the owner ruled stays. Write the conflict into the fix, and leave the pick to the owner.

## What a finding holds

| Field | Write |
|---|---|
| `id` | `DF-n`, in order |
| `rule_id` | The rule you applied |
| `stage`, `records` | The stage of the records, and each record by its name in the packet |
| `evidence` | For each record, a quote of one field value: `record`, `field`, `quote`. Quote the text as it stands |
| `severity` | `high` when the design breaks a build, a key or a write. `medium` when a reader or a join is misled. `low` for wording |
| `fix_lands` | `spec`, `build-rule` or `upstream:<stage>` |
| `fix` | The change, in one or two sentences |

Where the fix lands:

- `spec`: the hand spec of the stage under review.
- `build-rule`: a rule of the stage's build script. Pick it when one rule makes the defect in many records.
- `upstream:<stage>`: an earlier stage, through a change record. Pick it when the stage only copies the defect, such as a type it takes from a data flow.
- Never an output file. The next build would erase a hand edit.

## The collision table

Findings from one session can still fight. Two fixes on one thing can land in two places, or ask for two shapes.

1. List each pair of findings on one thing with two fix targets. `DR.K5` names each pair you missed. "One thing" is in `checks.md`.
2. Add any pair the script cannot see: two fixes that ask for opposite shapes of one record, or one fix that makes another stale.
3. Rule each row in one or two sentences. Say which finding carries the change and what closes the other.
4. Mark a row `open` when the pick belongs to the owner. A finding in an open row is not final.

Rulings that held in practice:

- The class model leads and the schema follows. Where a class fix and a schema fix mend one thing, the class fix is the fix. The schema finding closes when the next build shows the defect gone.
- A type a flow carries is fixed in the flow. No schema type override goes beside it.
- A built table keeps its built constraints. A split that would break a guarded update of one row waits for a build row.
- One key column rule lives in the build. The class model holds roles, not key names.
- Each function gets one owner class for its main write. Its operation is named for its effect on that class.
- A new class or table name waits for a search of the code, the project words and the decision records.

## Sessions

The session that builds a stage file does not score it. `DR.K7` fails when the reviewer session equals the author session of any stage file, or when either is empty.

## Files

| File | Holds |
|---|---|
| `references/rules-names.md`, `rules-classes.md`, `rules-schema.md` | The review rules, `DR.N`, `DR.C` and `DR.S` |
| `references/checks.md` | The packet, the record names and the check rules `DR.K0` to `DR.K8` |
| `references/design-review.schema.json` | The schema of the findings file |
| `references/sources.md` | Where the rules and fixtures come from |
| `scripts/design_review.py` | `prepare`, `check` and `build` |
| `scripts/fixtures/` | A made-up tool library: four stage files, its data flows, good findings and six negatives |
