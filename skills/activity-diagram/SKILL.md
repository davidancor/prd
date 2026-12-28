---
name: activity-diagram
description: Author or review use-case behavior diagrams (UCBDs), including triggers, conditions, actor steps, includes and alternatives, then draw per-use-case SysML activity diagrams in the user's diagram viewer. Use for the behavior stage before requirements extraction, or to redraw an existing activity diagram.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Use-case behavior and activity diagrams

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

One diagram covers one use case. `template.ofk` in this folder is a blank diagram as OpenFlow DSL.

## Choose the work

For new or revised behavior, read [the UCBD contract](references/ucbd.md) before drawing.
For a redraw, preserve the existing behavior and requirement IDs. Change only the requested presentation.
The formal UCBD grid defines behavior. The activity diagram renders that behavior with shorter labels when needed.

## Author and review behavior

1. Establish the current source and system boundary from the project's context and rulings.
2. Inventory selected source use cases and their relationships, including repeated views and explicit exclusions.
3. Author each record using the UCBD contract. Keep proposed steps and unresolved positions visible.
4. Review every condition, actor assignment, include position and alternative ending against its cited source.
5. Produce the behavior JSON, readable grids, coverage ledger and source evidence before drawing.

Use the project's requested output directory. Otherwise use a new timestamped folder under `plans/system-design/`.
Never overwrite the source canvas or replace it with a generated behavior document.

## Draw the behavior

These steps are the OpenFlowKit path. `draw` is not built for this stage, so `--viewer` does not apply here. With another viewer, draw each frame in that viewer from the same behavior records and the same lane and row rules, then open it and check it as in Verify and hand off.

1. Call `whoami`. A live tab draws on the canvas. Without one, call `openflow_create` and pass its `documentId` on every call. See the `openflowkit-ops` skill.
2. Copy `template.ofk`. Fill the use case name, the preconditions, the postconditions and the Notes from the use case.
3. Put the actual primary external actor left, exactly one `The System` lane next, then participating external entities.
   Internal components remain within The System. Internally triggered cases need no invented external actor.
4. Give each row one action and one responsible participant. System statements start with `The system shall `.
   External actor actions use present tense. Preserve full statements beside shortened diagram labels.
5. Call `create_diagram`. Use `update_diagram` with the returned `frameId` for every later change.
6. Check with `screenshot` and `theme: dark`. Every label must sit fully inside its box.

## Layout rules

All positions are absolute `pin: x,y` values, with no groups. Pins inside a `group` are relative to the group, and groups ignore their own pins.

| Item | x | width | height |
|---|---|---|---|
| Lane 1, 2, 3 | 0, 180, 360 | 180 | header 36, body 510 or less |
| Action in a lane | lane x + 10 | 160 | 52 |
| Start dot | lane x + 74 | 30 | 30 |
| Final node | ring 36 with a dot 22, centred 7 px in | | |
| Preconditions, postconditions, Notes | 0 | 540 | 40, 40, 64 |

- Step rows sit 64 to 70 px apart. Six actions fill one 510 px lane.
- Lane bodies stop growing near 510 px. Use linked continuation frames for overflow.
- Add lanes only for participating external entities. More steps never create another actor or System lane.
- A cross-lane flow uses `[from: bottom, to: top]`. That gives the elbow arrow of the worksheet. A same-lane flow needs no anchors.
- For a decision, add a `diamond` node and label each exit edge, for example `ok? -> next : yes`.

## Style rules, checked on the dark canvas

- Filled boxes use `gray` with no fill keyword. That draws a light fill, a border and dark text in both themes.
- Lanes use `outline, thick`. Lane fills must stay transparent, because a filled node hides the arrows under it.
- Never use `bold` on a box. It removes the border, and dark text becomes unreadable in dark mode.
- Never use `invisible` anchor nodes for lines. The live editor draws them as dark boxes.
- Never use black dots. They vanish on the dark canvas. The start and final dots use `gray`.
- The live editor draws text larger than `screenshot`. Keep the heights in the table above, or labels clip.

## Known gaps

- Lane borders are faint on the dark canvas.
- The frame keeps the size of its first draw. Draw a new frame when the old one is much too large.

## Verify and hand off

Check every generated frame against its behavior record. With OpenFlowKit, compile it using the available validator before saving.
Verify source and relationship coverage, unique identities, one System lane, one action per row, and resolving branch targets.
Inspect rendered diagrams for clipping, contrast, reachable endings and understandable continuation links.
For an HTML reader, inspect a rendered screenshot and assert its DOM against the behavior records.
Report uninspected frames explicitly. Compilation alone does not establish visual correctness.

Run `python3 "<this skill's base directory>/scripts/activity_diagram.py" check --package <folder> --report <file> --upstream use-cases=<copy>` on a fresh `behaviors.json`.
Then hand the folder to an independent reader that did not write the rows. For each behavior it asks four tests:

1. `one_obligation`: each step holds one action.
2. `observer_check`: each system step states an outcome that an observer can run or read.
3. `no_promise_away`: no step promises what the source leaves open, such as external delivery.
4. `faithful`: each step says what its source says, no more and no less.

Check each finding against the source yourself, apply the ones that hold, and record the read in `verification.json` as `reviews: [{kind: "independent", row_ids, tests}]`. `row_ids` lists every behavior the reader read, changed or not. `UCB.P3` fails on a behavior that no such review covers, so an unread behavior stays a gap.

Use the shared [evidence checker](../../scripts/check-evidence.py) with `source-manifest.json` and `evidence.json`.
It checks source hashes and exact references. It does not judge behavior or rendering.

Hand `behaviors.json`, coverage, unresolved questions and source evidence to [requirements](../requirements/SKILL.md).
Leave formal requirement ID allocation to that skill. Preserve any existing IDs during a redraw.
Report generated, reviewed, approved and runtime-tested states separately.

## Stage script

`scripts/activity_diagram.py` owns the use-case-behavior stage. `change` calls it through `apply` and `check`, in the form of [the stage contract](../change/references/stage-contract.md). `draw` is not built.
Run `check` with `--upstream use-cases=<copy>`. [The check list](references/checks.md) names each rule. [The sources](references/sources.md) pin the c1v schemas the rules read.
