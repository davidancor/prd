---
name: fmea
description: Use when building, extending, re-scoring or reviewing an FMEA or failure mode register after the N² chart and FFBD. Triggers include "what can fail", failure modes, risk register, RPN, severity, likelihood, detectability, "the N² changed, does the FMEA still cover it", unrated rows to score, and an owner disputing a score or asking where a row comes from. Reads the PRD data flows, FFBD and N² chart and produces the pinned stage fmea-early.v1 register with an evidence file, an HTML page and drawing frames.
license: MIT
compatibility: Python >=3.10 with jsonschema and openpyxl for workbook export. A diagram viewer is optional.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# FMEA

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A failure mode register answers one question per row: what can fail here, why, what happens next, and how would we know.

The rows are your judgment. The script owns everything a machine can decide: which targets need a row, where each row comes from, the counts, the RPN, the band and the checks. Never type a count or a band by hand.

## Inputs

- `n2_chart.v1` from `n2`. It supplies the cells, external exchanges and loops.
- `module-3.ffbd.v1` from `ffbd`. It supplies the leaf functions.
- Data flows from `data-flows`, for flow names.
- A rating scales file with a `baseline` and severity bands expressed in the project's consequences. See `skills/change/examples/parcel/design/inputs/rating-scales-20260110.json` for a worked example. `references/checks.md` and `references/sources.md` describe the change checks and their inputs.
- The project's rulings file, when the owner's words will change a row.

Stop with `BLOCKED` when an input is absent or the wrong kind of file. An earlier register is never a substitute for the current chart.

Read `references/spec-format.md` and `references/row-test.md` before writing a row. Read `references/checks.md` when a check fails.

## Commands

Script paths are relative to this skill directory. Run them with `python3`.

```sh
python3 "<this skill's base directory>/scripts/fmea.py" init --n2 <chart> --ffbd <ffbd> --flows <flows> --scales <scales> --project-id <id> [--rulings <file>] --out <spec.json>
python3 "<this skill's base directory>/scripts/fmea.py" init ... --from-register <fmea-early-v1.json> --out <spec.json>
python3 "<this skill's base directory>/scripts/fmea.py" build --spec <spec.json> --out <project>/plans/system-design/fmea-<YYYYMMDDTHHMMSSZ>
python3 "<this skill's base directory>/scripts/fmea.py" check --spec <spec.json> [--register <fmea-early-v1.json>]
python3 "<this skill's base directory>/scripts/fmea.py" add --spec <spec.json> --n2 <newer chart> [--ffbd <newer ffbd>] --out <new-spec.json>
python3 "<this skill's base directory>/scripts/fmea.py" review --spec <spec.json> --review <review.json> [--rulings <file>] --out <new-spec.json>
python3 "<this skill's base directory>/scripts/fmea.py" triage --spec <spec.json> --words "<owner ruling, verbatim>" --date <YYYY-MM-DD> --out <new-spec.json>
```

No command overwrites a file. Each step writes a new spec or a new stamped folder.

`change` runs three more commands, the stage contract of `../change/references/stage-contract.md`:

```sh
python3 "<this skill's base directory>/scripts/fmea.py" check --copy <merged copy> --report <report.json> --upstream n2=<copy> --upstream ffbd=<copy> --upstream data-flows=<copy> [--scales <rating-scales.json>] [--rulings <file>]
python3 "<this skill's base directory>/scripts/fmea.py" apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/scripts/fmea.py" draw --copy <merged copy> --out fmea-<YYYYMMDDTHHMMSSZ>.openflow.json --upstream n2=<copy> --upstream ffbd=<copy> --upstream data-flows=<copy> --scales <rating-scales.json>
```

The contract `check` reads the three upstream copies, never the paths pinned in the spec. `references/checks.md` lists its rules. A missing `jsonschema` module exits 2. `apply` checks each `FM.<n>` record body against the element of the pinned schema and against the record rules of `check` that a body alone decides. It checks `RES.FM.<n>` residual rows against the pinned residual schema and the residual record rules, and `REV.<n>` reviews for shape. It checks `EFF.fmea.<CR>` stage effects for shape only.

Exit code 1 means `ISSUES`, a verdict, not a crash. Run plain `python3`. `python3 -I` hides a user-site `jsonschema` and turns S1 into a gap.

## Which path

| The user has | Start with |
|---|---|
| Inputs and no register | `init`, then fill every row. |
| A register with no spec | `init --from-register` against the chart that register was built on. Then do the import pass below. |
| A newer N² or FFBD | `add`, on a spec whose import pass is done. It moves rows by group pair and adds an empty row for each uncovered target. |
| Unrated rows | Fill the three scores and three basis sentences in the spec. |
| An owner or reviewer comment on rows | `review` with a review file. |

When two charts sit beside a register and the request does not say which is current, import against the one the register cites in `_upstream_refs`, and tell the user a newer chart exists.

## The import pass

An imported register has no spec fields. Before any other work on it:

1. For each row in `rows_needing_exchanges`, read the row against its cell and set `exchanges` to the one it describes. This maps the row. It does not change it, so it is allowed in every task, including an owner review.
2. Read the `uncovered` list again with `check`. What remains is real: targets the old register never had a row for. Report them even when the request is about something else.
3. Carried rows usually lack `local_effect`, `detection_method` and basis sentences, so K6 fails on them. Report that count. Fill those fields only on rows the task asks you to write or re-score. Never invent a basis for a score someone else gave.

Running `add` before step 1 creates empty rows that duplicate the unmapped ones.

## What needs a row

`init` writes one empty row for each leaf function, each exchange of each N² cell, each external exchange and each loop.

A cell is not one target. It carries one exchange per control label and one per direct data flow. A cell with a row for "route assigned" and none for "damaged, return to sender" is half covered, and the half without a row is the one nobody thought about. An imported register usually has exactly these holes, so run the import even when the request is about something else and report what it lists.

When you cannot write a real row for a target, record it in `gaps` with the reason. Do not delete the slot and do not write filler to close it.

## Writing a row

Write the failure of this exchange or function, not a general risk of the system. Name the mechanism in the cause: which step reads, writes or skips what. A cause that could sit under any row is not a cause.

Check the other rows on the same target and its neighbours first. A new row that restates an existing cause adds a number and no information.

## The source of each cause

Give every cause a `cause_source` from the five sources below. Classify the cause, never the effect.

| Source | Means | In software |
|---|---|---|
| `Man` | Human | A person misconfigures, mis-clicks, enters wrong data or skips a step. |
| `Machine` | Infrastructure | Our own server, database, queue or scheduler crashes, restarts or loses state. |
| `Method` | Process | Our own logic or procedure is wrong or missing. |
| `Material` | Dependencies | A provider, model, library, token or outside data changes, expires or returns wrong results. |
| `Environment` | Operating conditions | Load, two actors at once, clock differences, outside automation acting on the system. |

Walk all five for each target before settling on a cause. A register whose causes are almost all `Method` shows the walk was skipped: it lists our own bugs and misses the failures good code cannot remove.

## Code causes go to the build checklist

A `Method` cause is a statement about code we have not written well. A failure the product alone can prevent is the same kind of thing, whatever its cause source: a reordered mockup pick, a stale brief, a task that cannot resume. The owner may rule that those rows leave the FMEA. Run `triage` with his words. A row moves when its cause is `Method` or its `controllability` is `preventable`. It becomes a build checklist item: what the code must do, from its corrective action, and the test that proves it, from its detection method.

Set `controllability` on each `Man`, `Machine`, `Material` and `Environment` row, and apply the row test of `references/row-test.md` to every row. A target with no credible failure takes a `no_credible_failure` entry that quotes the baseline, not a filler row.

A checklist item still covers its target, so K3 does not reopen it. Tell the owner how many severity 4 items moved. They are off the risk sheet, and the checklist is now the only place that protects against them.

## Rating

State the baseline before the first score: stage, volume, client count, and the controls that exist today. Rate against that product, not against the worst product it could become. An inflated score costs the reader's trust in every other row.

Each score gets a basis sentence in the row, in the spec. A reason kept in a side note or in the chat is lost to the next reader.

- **Severity** matches the stated effect to a band of the project's scale.
- **Likelihood** rates the failure, not its trigger. Count how often the triggering step runs, then the share of runs where the defect bites, then pick the band. 300 notices a day is the trigger. A wrong number on a notice is the failure. With no measured defect rate, state the share you assume and write "I assume" in the basis, so the owner can correct one number and move the band. State once, in the baseline, how many working days a week you count.
- **Detectability** names who or what sees the failure and how soon. When the first signal is a customer, the score is 4 or 5.

Under time pressure the scores still come one row at a time. A fast pass that gives most rows one score set fails K9, and a demo with a wrong HIGH row costs more than a late file.

## Independent review

After the build passes its data checks, hand the built folder and the chart to a fresh reader that did not write the rows. Ask it, for every row: does the failure describe this exact exchange, does the chart support each claim in the cause, does it repeat another row, and does each score match its own basis and the scale.

Give the reader the target mapping from `references/sources.md` and the scales file, or it will misread external and loop rows. Check each finding against the chart yourself. Apply the ones that hold through `review` with `kind: independent`, a `note` on each change, and `row_ids` listing every row it read, changed or not. The author of a row cannot do this pass. K11 stays a gap until it is done.

## Owner review

The owner's words are a ruling. Apply them with `review`, `kind: owner`.

1. Copy his message about the row into `words`, character for character, as one string, from his first word about the row to his last. Leave out file paths and requests about other things. Do not split it into parts and do not tidy it.
2. Add the same string to the project's rulings file as one entry, with the date.
3. Change only what he ruled on. When he says "unlikely" and gives no number, pick the band, say in the basis that the number is your reading, and tell him.
4. Leave the cause and the failure text alone unless his words change them. When his words state a fact that contradicts the row, the row is wrong: change that field in the same review, so the history holds the old and new text beside his words, and tell him which sentence changed. When you only suspect a conflict, leave the text and ask him.
5. When he asks where a row comes from, answer from the row's source: the flow, the N² id and the function. The page and the `notes` field of each register row carry it.

No other row changes in an owner review.

## Outputs

| File | Contents |
|---|---|
| `fmea-spec.json` | The rows, gaps and reviews, with resolved input paths. |
| `fmea-early-v1.json` | The strict pinned stage register. Each row's `notes` holds its source. |
| `fmea-evidence.json` | Per row: source, exchanges, basis sentences, owner words and change history. |
| `fmea.html` | The FMEA sheet as a page: its sixteen columns, the risk grid, and each row's source and basis behind its failure mode. |
| `build-checklist.html` | After `triage`: one line per code cause, with what the code must do and its test. |
| `fmea.xlsx` | The same table filled into the bundled workbook template at `references/FMEA-template.xlsx`. |
| `fmea-N.ofk`, `fmea-draw.json` | One drawing frame per group and one for loops. |
| `check-report.json` | Every check with its status and the rows that caused it. |

## Drawing and verification

Read `openflowkit-ops` first. The OpenFlowKit path draws in file mode: `openflow_create`, one `create_diagram` per frame with the document id, `openflow_save` to a new stamped file. Saved frames come out too tall, so set each frame size to its child extent plus 28, reopen the file and export the SVG.

With another viewer, run `fmea.py draw` with `--viewer <v>`, then open the file it writes beside the `.openflow.json`.

Complete R1, R2 and R3 from `references/checks.md` before reporting the drawing as verified.

## Report

Give the verdict first. `ISSUES` with its reasons is a complete answer. Never reach `PASS` by removing a target or loosening a check.

- State rated rows, targets, uncovered targets and gaps, from `check-report.json`.
- List each failed check with the rows that caused it.
- Say which scores are first estimates that no review has examined.
- Quote any owner ruling applied, and name the rows it changed.
- Link the spec, register, page and check report with absolute paths.

## Worked example and tests

The baseline in `skills/change/examples/parcel/` includes a rated Parcel FMEA. Its change walkthrough lists the known gaps.

```sh
python3 "<this skill's base directory>/scripts/test_fmea.py"
python3 "<this skill's base directory>/scripts/fmea.py" build --spec "<this skill's base directory>/../change/examples/parcel/design/fmea-spec-2026-01-10.json" --out <new-stamped-folder>
```

`jsonschema` provides S1. Without it S1 reports `GAP`. Install it with `pip install jsonschema`.

## In a change

Rate each new row the way this skill rates every row: a count over a period for likelihood, and a basis sentence for each score. `fmea.py apply` and the record rules of `fmea.py check` refuse a new row without them. An old row that lacks them is counted as a stage failure and does not block a fold.

Give each new row a corrective action with adjusted ratings, an effort in hours, a troubleshooting text, and the c1v names `failure_effects` and `mmmme`. `apply` refuses a row without them. A new row also needs a `REV.<n>` record from an independent reader, or `FMEA.K11` rises by one. `references/checks.md` lists the record kinds.
