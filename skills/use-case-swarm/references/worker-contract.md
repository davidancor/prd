# Worker contract

Each worker in a `use-case-swarm` run writes two files. The parent merges the slices into frames and the reports into one report. This file defines both files, the three verdict words, and the check a worker runs before it reports.

The brief gives the worker number, the slug, the slice, the two output paths and the writing rules. `brief-template.md` shows how the parent writes it.

## Scope rule

A worker writes exactly two files, the report and the slice, at the paths the brief gives. Nothing else.

- Copy each output path from the brief. Never retype it.
- Never edit, create or delete a file in any repo you read. Repos are read only.
- Never write a probe file to test a path, a command or the validator.
- Never delete a stray file you wrote. Report it and wait for the user to say go.

In the 2026-11-08 run, two workers each wrote a 1-byte file outside their scope. The files were `<agent-temp-root>/-Users-<user>/Projects/<project>/placeholder` and `placeholder.txt`. That folder resembles the temp folder name `-Users-<user>-Projects-<project>` with slashes where the hyphens belong. Only one worker reported its file.

## Report file

The report is a markdown file with these parts in this order. Define each path shorthand once, as an absolute path, under the verdict line.

```
# Worker <n>, <slug>
Verdict: <PASS, ISSUES or BLOCKED>. <one sentence of reason>
Path shorthand: <alias = absolute path>, one alias per line
## Step table
## Findings
## Gaps
## Defaults drawn
## Rulings needed
## Notes for the merge
## Brief corrections
## Files written
```

| Section | Holds |
|---|---|
| `## Step table` | One row per step. The columns are in the next table. |
| `## Findings` | Up to five one-line findings, each with evidence. Gaps in the frame first, then hard facts. |
| `## Gaps` | Three lists, described below. One line each, with evidence. |
| `## Defaults drawn` | A table with three columns: question, default drawn, source of the doubt. |
| `## Rulings needed` | Questions only the user can decide, with the options found and each source quoted. |
| `## Notes for the merge` | One line per slice id that has no base id. One line per choice the merger may want to undo. |
| `## Brief corrections` | Claims in the brief that the worker's own reading contradicts, with `path:line`. Write `none` if empty. |
| `## Files written` | The two absolute paths, the validator line, the sweep output, and any stray file. |

A hard fact is something the user may not know. Examples are a scheduled job that is installed and not loaded, or a rule that conflicts with the user's words.

### Step table

Write one row per step the user described in the slice. Add one row per step the base frames model for the slice's agents that the user did not name. Order the user's steps as the user did.

| Column | The cell holds |
|---|---|
| `Step` | A short name, then the user's words in quotes, or "not named" |
| `Canvas label` | The base use case number and its wording, or "none" |
| `Code today` | A `path:line` the worker opened, or "not built" with the search term and root |
| `Ran` | The count, the window and the record line, or "no record" |

- Every `path:line` is one the worker opened. A guessed path fails the report.
- Write "not built" only after a search. Name the term and the folder searched.
- The `Ran` cell cites a record the worker opened, such as a usage review line, log line or database row.
- Never infer a run from a file date. A job that fired and wrote nothing reads "fired, no output".
- A job that is installed and not loaded reads "not loaded".

Status words follow `<this skill's base directory>/../../references/use-case-model.md`. Use `built`, `proposed` and `no-code` for a use case. Use "not built" for code that does not exist. Never write "wrong" or "broken" for absent code, because the use cases are a target-state plan. A step the frame under review lacks is "not on the canvas". Mark a canvas item that has no code "plan only".

### Gaps

| List | Each line holds |
|---|---|
| Named by the user, not on the canvas | The user's words and the frame searched |
| On the canvas, not in the user's words, not in code | The use case and why no code exists. Mark it "plan only". |
| Named by the user and on the canvas, wording differs | Both wordings, quoted |

### Defaults and rulings

A default is a choice the worker draws so the slice is complete. A default never overrides a binding ruling in the brief. Show a default number or threshold as a default, never as a ruled fact.

A ruling needed is a question only the user can decide. Where two sources disagree, quote both and do not pick a winner. Add the default drawn for it, if any.

## Verdict words

The verdict is one word. Write no hybrid such as "PASS with notes".

| Word | Use when | Evidence the report holds |
|---|---|---|
| `PASS` | Every step in the slice is on the canvas in the user's verbs, and no source conflicts. | Each row has an opened `path:line` or a searched "not built". The slice validates. |
| `ISSUES` | A step the user named is not on the canvas, its wording differs, or two sources disagree. | Per finding, the user's words, the frame text or "absent", and a frame id or `path:line`. |
| `BLOCKED` | The worker cannot finish the table, or the slice still fails the validator. | The command run, the literal error text, and the rows finished. Write both files anyway. |

Code that is not built never sets a verdict by itself. A slice whose steps all sit on the canvas is `PASS` even when no code exists. A finding that the frame under review lacks a step the user named counts as an issue.

## Slice file

The slice is OpenFlow DSL for one function. Each slice becomes one function frame at merge, so ids need to be unique only inside the slice. `merge-and-draw.md` covers the merge and the layout facts. Use `use-case-relationships` to decide include or extend.

```
%% ofk 1
flowchart right
title: Use Case Diagram, <function>
appearance: paper
icons: off

group "uc.<FUNCTION>" [outline] {
  agent = "<Agent name>" [person, pin: 0,300]
  group "The System" [outline] {
    a = "<verb phrase>" [ellipse, outline, width: 320, height: 80, pin: 260,0]
    inc = "<shared step>" [ellipse, outline, width: 320, height: 80, pin: 720,0]
    ext = "<condition>" [ellipse, outline, width: 320, height: 80, pin: 720,120]
  }
}

agent -- a [from: right, to: left]
a --> inc : <<include>> [from: right, to: left]
ext --> a : <<extend>> [from: left, to: right]
```

| Part | Rule |
|---|---|
| Title | `Use Case Diagram, <function>`. The function is lowercase words, such as `social loop`. |
| Groups | One outer `uc.<FUNCTION>` group for actors and one inner `The System` group for every oval. `<FUNCTION>` is upper case with underscores. |
| Actors | `[person, pin: x,y]`. An actor that starts a goal sits in the left column at `x=0`. |
| Right actors | An actor that receives or consumes sits right of the last oval column. Link it with `[from: left, to: right]`. |
| Two sides | An actor drawn on both sides gets two ids and one label, such as `op` and `op_r`. |
| Use cases | `[ellipse, outline, width: 320, height: 80, pin: x,y]`. Every oval has a `pin`. |
| Labels | A verb phrase under 9 words, in the user's verbs. Add `desc:` only to name a tool or data. |
| Approval | Draw one approval oval for every channel, worded as the brief says. |
| Other arrows | Use `<<feeds>>` or `<<precondition>>` only for a feed or precondition the base frames list. |

| Layout and ids | Rule |
|---|---|
| Grid | Keep rows 120 apart and columns at least 420 apart. Put includes and extends in a column beside their base, never the same column. |
| Same column | Never link two ovals in one column with `[from: right, to: left]`. The arrow strikes through the label. |
| Ids | Lowercase letters, digits and underscore, starting with a letter. Seed from the base id, such as `i5`, `e37`, `u15`. |
| Reserved ids | Never use a shape word of the DSL as an id. In OpenFlowKit, `list_diagram_node_types` lists them, such as `queue`, `note`, `doc` and `tag`. |

The validator drops a line that starts with `note`. The 2026-11-08 run found that `queue` as an id also breaks a drawing.

Write the slice to its assigned path. The slice is OpenFlow DSL, so the OpenFlowKit validator checks it. Run `cd <target repo root> && npx -y openflowkit validate <slice path>`. Fix errors until the last line starts with `ok`. Paste that line under `## Files written`, with any dash changed to a comma.

## Check before you report

Run these five steps after the validator passes and before you write `## Files written`.

1. List every file you created or changed this session. Probe and test files count. The list must hold exactly your two assigned paths.
2. Run `ls -l` on both assigned paths. Both must exist and be larger than 1 byte.
3. Run `find <temp root> -type f -size -2c -mmin -180`. The temp root is the top folder that holds the scratchpad, `<agent-temp-root>`, such as `/tmp/<agent-session>`. Any hit you wrote is a stray.
4. Run `git status --short` in each git repo you read. Any entry you caused is a stray.
5. Report each stray under `## Files written` with its path and size. Do not delete it or move it.

A hit you did not write is not yours to report. The parent runs the validator on every slice and the same sweep after the last worker returns. A report with a missing section or a failing slice goes back to its worker.
