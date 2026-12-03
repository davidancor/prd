# Merge and draw

This file covers the snapshots, the merge and the drawing for `use-case-swarm`. The parent does all three. Workers never touch the canvas.

Every step in this file is the OpenFlowKit path, because the review reads a paired OpenFlowKit canvas. Pair the canvas first, as `openflowkit-ops` describes. `whoami` must report `mode: live-editor`. Every call below omits `documentId`, so it draws on the live canvas.

## Snapshots

Take two snapshots with `openflow_save`. Never reuse a name. Stamp each name with the date and time.

- Before: `plans/system-design/<slug>-pre-<YYYYMMDD-HHMM>.openflow.json`. Take it in phase 1, before the brief.
- If no before snapshot exists at merge time, take one before the first draw.
- After: `plans/system-design/<slug>-post-<YYYYMMDD-HHMM>.openflow.json`, with `svg: true`, so the tool writes an `.svg` beside it.
- `openflow_save` resolves `path` against the working directory of the MCP server. Launch the session at the repo root.
- Run `ls -l` on each file and confirm a size above zero.

## Pass 1, merge the slices

Write one merged `.ofk` file per frame in `<scratch folder>/merged/`, beside the worker slices. The slice format is in `<this skill's base directory>/references/worker-contract.md`. Compare the slices with each other and with the base frames, then apply these changes. The right column shows what the 2026-11-08 run did.

| Change | The 2026-11-08 run |
|---|---|
| One box per actor in a frame | The data slice had two Operator boxes, `op` and `op_r`. The merge removed `op_r`. |
| Give each step to its owning actor | Social lost `agent -- scrape` and gained the Data Agent as `data -- scrape`. |
| Mark each default you chose | `desc:` holds `(default, pending owner review)`, so the report can cite it. |
| Draw a shared oval once | Data `c11` repeated finance `uc11`. Data dropped `c11` and its two arrows. |
| Strip the base number from labels | `E29 Market data is stale` became `Market data is stale`. 11 labels in social, 17 in conversion. |
| One wording for the approval oval | Three variants became `Approve, reject or request changes`. |
| Draw only actor links, `<<include>>` and `<<extend>>` | Finance lost two `<<precondition>>` and four `<<feeds>>` arrows. |

A precondition is its own use case. See `use-case-relationships`.

Keep the base number in the id, such as `e29` or `i1`, so each oval traces to its base frame. Compare each include and extend label with its base-frame oval. Only the number prefix may differ. Workers copy these ovals from the base frames in the brief. The merge checks them and does not redraw them.

A slice id needs to be unique only inside its own text. The canvas adds the frame id as a prefix to a repeated id, such as `dsl-f89ymv-draft`. Calls to `style` need the canvas id.

Build the overview text from the current overview DSL, never from memory. Call `get_diagram` with the overview `frameId`. It returns `dsl` and `canvasEdits`. Merge each `carry` value into the `[ ... ]` list of its node. Show each agent once, beside its use cases. Show each shared oval once, in its own column.

## Pass 2, draw and fix the layout

Do these steps in order. The first draw is never final. Expect to repeat validate, draw and style for each frame after you look at it.

### Validate and draw

- Call `validate_openflow_dsl` with the full text of each frame. It must return `ok: true`. A passing worker check does not cover merged text.
- Read every warning. A warning names a guess that still draws.
- Overview: call `update_diagram` with the overview `frameId`. Check `discarded` for edits you meant to keep.
- Each function: call `create_diagram` with no `at`, so the frame goes right of the last. Record the `frameId`.
- Title each function frame `Use Case Diagram, <function>`. Validate again before every redraw.

### Style the ovals

Every oval is white with black text and a 2px black outline. Draw ovals as `[ellipse, outline]` under `appearance: paper`. Then call `style` on every oval, so no oval depends on the palette.

- Call `get_document`. Collect the id of each node inside the frame whose label matches a DSL `ellipse` label.
- Never pass DSL ids. Use the canvas ids.
- Call `style` once per frame with those `ids`, `fill` `#ffffff`, `stroke` `#000000`, `textColor` `#000000` and `strokeWidth` 2.
- Skip actors and groups.
- In OpenFlowKit, `update_diagram` drops `style` edits, as `openflowkit-ops` notes. Restyle after every redraw.

### Look and fix

- Call `screenshot` with the `frameId` and `scale` 2 for each frame. Read every label and arrow.
- Fix a problem in the merged `.ofk` file, never by dragging on the canvas. The next redraw discards the move.
- Redraw from the edited file, so the file stays the source of truth. Repeat validate, draw and style.

These three layout facts come from the 2026-11-08 run.

| Fact | Fix |
|---|---|
| `queue` is a reserved shape word, so never use it as a node id | Rename the id. The run used `aq`. |
| Inner group pins carry an offset | Pin a right-side actor about 400 past the last oval |
| A same-column include arrow `[from: right, to: left]` crosses the label | Use `[from: top, to: bottom]` or give the shared oval its own column |

Count past the right edge of an oval, which is its pin x plus its width. In that run the first try put right-side actors 120 to 140 past the last oval. Moving them 400 right fixed the overview and the data frame.

The run also made these layout changes after the first draw:

- Ovals widened from 320 to between 340 and 440, and their pins shifted.
- Four include arrows changed sides, to `top` and `bottom` or to `right` and `right`.
- In the conversion frame, `i1` and `approve` moved to their own column at x 800.
- One include was added, `suggest --> approve`. Give every step that needs approval an include to the approval oval.

### Snapshot after drawing

- Call `openflow_save` with `svg: true` and the after path from the Snapshots section.
- Call `list_diagrams`. Copy each `frameId` and `title` into the report, per `report-template.md`.

## Checks before the report

| Check | Expect |
|---|---|
| `list_diagrams` titles | One `Use Case Diagram, <function>` frame per function, plus the overview |
| Approval ovals | Every label equals `Approve, reject or request changes`. The count matches the merged texts. |
| Oval style, read with `python3 -I` | In the after snapshot, each `ellipse` node under the overview and function frames has `appearance` `fill` `#ffffff`, `stroke` `#000000`, `textColor` `#000000`, `strokeWidth` 2 |
| Number prefixes | `grep -nE '"[EI][0-9]+[a-z]? ' <scratch folder>/merged/*.ofk` prints nothing |
| Banned words | `grep -rniE '<word>' <scratch folder>/merged/*.ofk` prints nothing for each word that a binding ruling in the brief bans |

If a check fails, fix the DSL, redraw, restyle and save a new after snapshot under a new name.

## Common mistakes

| Mistake | Fix |
|---|---|
| Rebuilding the overview from memory | Read it with `get_diagram`. Merge each `carry` value. |
| Passing DSL ids to `style` | Use the ids from `get_document` |
| Dragging a node to fix layout | Edit the DSL and redraw |
| Skipping `style` after `update_diagram` | Style every oval in that frame again |
| Saving over an earlier snapshot | Stamp every name with the date and time |
| Treating the `merged/` files as final | They hold the first draft. Read the final text with `get_diagram`, or under `metadata.dsl.source` of each frame node in the after snapshot. |
