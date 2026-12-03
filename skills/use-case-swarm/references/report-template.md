# Report template

This file holds the skeleton for the one report the parent writes after the merge and draw phases. It also holds the shape of the chat summary and the HTML render. Fill every `<placeholder>`. Keep every heading. If a section has no rows, write `None.` under it.

## Output paths

- Report: `plans/<slug>-ucd-review-<YYYY-MM-DD>.md` in the target repo root, the folder that holds `plans/system-design/`.
- `<slug>` names the system or frame under review, in lowercase words joined by hyphens.
- If that file exists, add `-<HHMM>` before `.md` so no earlier report is overwritten.
- HTML sibling: the same name with `.html`, beside the report.
- Render the Markdown report as standalone HTML with a Markdown renderer that can apply the report stylesheet.

## Fill rules

- Quote the user words verbatim inside the `>` block. Never paraphrase inside a quote.
- Cite code as `path:line`. Define path shorthand once, on the shorthand line, and use it in every table.
- Copy each verdict and headline from the worker report. Do not soften a verdict.
- Hard facts list only what you opened today or what a named worker opened. Nothing from memory.
- List every error in the brief under its own heading, owned by the parent. Add no AI or Claude attribution.

## Table cell rules

- `Canvas` cell: quote the oval label exactly. Mark a drawn default as "(default, pending <user>)".
- `Code today` cell: cite `path:line` and say what the code does. Write `Not built.` when no code exists.
- Write `partial` first when only part of the step exists, then name the part.
- `Ran` cell: give the count with its source line. Write `no record` when no source covers the step.
- With no usage source at all, write `no record` in every `Ran` cell and say so once under the first table.

## Report skeleton

```markdown
# <System or frame name> Use Case Diagram review, <YYYY-MM-DD>

<N> <model name> workers reviewed <the frame> against <the sources>. Each worker covered one <slice kind>. Verdicts: <n> `PASS`, <n> `ISSUES`, <n> `BLOCKED`. The findings are drawn on the canvas as <n> frames. The open decisions are listed for <user>.

Path shorthand in this file. `<ALIAS>` is `<absolute repo path>`. `<ALIAS>` is `<absolute repo path>`. `<ALIAS>` is `<usage review path>`, cited by line.

## What <user> asked

> <the user words, verbatim, unedited>

<The numbered examples in short form, one sentence each. Point to the brief for the full quotes.>

Added after the first <n> workers started: "<late instruction, verbatim>". Delete this line if nothing was added.

## What is on the canvas now

| Frame | Title | Actors | Ovals |
|---|---|---|---|
| `<frame id>` | Use Case Diagram, <overview title> | <actor count> | <oval count> |
| `<frame id>` | Use Case Diagram, <function> | <actor names> | <oval count> |

<Say which frame is the overview. Say which base frames the function frames take include and extend ovals from. State the approval oval wording and the oval style check. Confirm any word the user banned appears in no frame.>

Pre-swarm snapshot: `<absolute path>`. Post-swarm canvas: `<absolute path>`, with an `.svg` beside it.

## Verdicts

| Worker | Slice | Verdict | Headline |
|---|---|---|---|
| <n> | <slice name> | `PASS`, `ISSUES` or `BLOCKED` | <the finding that matters most, one sentence> |

<Name any worker that dropped out. Name any worker that wrote outside its two files, with the path.>

## Function by function

Each table follows one function. Columns hold the user step, the canvas label, the code today, and whether it ran in the <n>-day window.

### <Function name>, <example numbers>

| Step | Canvas | Code today | Ran |
|---|---|---|---|
| <step as the user stated it> | "<oval label>" | `<path:line>` and what it does | <count>, `<source:line>` |
| <next step> | "<oval label>" | Not built. | no record |

<One sentence under the table for any cause that spans rows, such as one gate that blocks three steps.>

### <Next function name>, <example numbers>

## Decisions for <user>

Each one is drawn with a default. Flip any.

| Decision | Default drawn | Evidence |
|---|---|---|
| <what the words leave open, both readings> | <the reading drawn on the canvas> | `<path:line>` or worker <n> reading, unconfirmed |

## Hard facts the swarm surfaced

Each fact was opened today or by the named worker.

| Fact | Evidence | Checked by |
|---|---|---|
| <one fact the user may not know> | `<path:line>` | Opened today |
| <next fact> | `<path:line>` | Worker <n> |

## Errors in the brief, owned here

- <What the brief said>. <What is true>, with `<path:line>`.
- <Next error>. Mark any claim you could not verify as unverified today.

## Files

- Worker reports and DSL slices: `<scratch folder>`, files `worker-1` to `worker-<n>`, plus `merged/`.
- The brief: same folder, `BRIEF.md`.
- Stray files outside worker scope, awaiting the go of <user> to delete: `<absolute paths>`.
- Base frame wording left alone for <user> to rule on: `<frame id>`, <what it says>.
```

## Chat summary shape

After the report and the HTML exist, reply with a short summary. Every path in it is absolute.

```text
<N> workers ran. <Verdict count line, such as "all five ISSUES">.

- Worker 1, <slice>: <verdict>. <headline, one sentence>
- Worker 2, <slice>: <verdict>. <headline, one sentence>

Canvas, <canvas name>, <n> frames:

- `<frame id>`: <title>
- `<frame id>`: <title>

<n> decisions, each drawn with a default. The top two are <decision 1> and <decision 2>.

Report: `<absolute path to the .md file>`
HTML: `<absolute path to the .html file>`
Snapshots: `<absolute pre path>` and `<absolute post path>`
```

- Line one gives the worker count and the verdicts. It never opens with a greeting or "Let me".
- One line per verdict. Group workers that share a verdict when there are more than five.
- Past five frames, split the canvas list in two with a short line between them.
- Name the top two decisions by the choice they flip, not by row number.
- End on the paths. Add no closing offer of more help.

## HTML render

- Render the finished Markdown to a sibling `.html` file and open it in a browser to verify the layout.
- Check the open page for bordered table cells and dark mode.
- Re-render after any later edit to the report. Never edit the HTML by hand.
