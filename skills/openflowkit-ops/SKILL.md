---
name: openflowkit-ops
description: Choose and operate the diagram viewer for stage JSON. OpenFlowKit is the default. The other choices are Mermaid, PlantUML, Draw.io, Excalidraw, a custom command or none. Preserve record IDs, source hashes and canvas ownership.
license: MIT
compatibility: A diagram viewer is optional. Only OpenFlowKit uses Node and npx, or its MCP server for live editing.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Diagram viewers

OpenFlowKit is the default diagram viewer.
Before creating a drawing, read `plans/system-design/prd-settings.json`. If it is missing, ask the user which viewer they use, or tell them to run `python3 "<this skill's base directory>/../../scripts/onboard.py"`.
Design JSON, record checks and traceability do not require a diagram viewer.
The Parcel runner accepts `--no-draw` to skip its rendering commands.

## JSON-first rule across all 13 drawing stages

Every stage in `prd` is JSON-first. All 13 built drawing stages, including stage 1 (`context-diagram`, owning `plans/system-design/context-model.json`) and stage 2 (`use-cases`, owning `plans/system-design/use-case-model.json`), store their authoritative data in stage JSON and emit `<stage>-<stamp>.openflow.json` stamped with `source_sha256` from that JSON.

Diagrams are generated views, never the source of truth. Never read a canvas or `.openflow.json` file as upstream design data, and never infer a design change from an edited visual without recording that change in the stage JSON (or a change delta) first.

## The seven viewers

| `viewer` value | File the user opens | Needs |
|---|---|---|
| `openflowkit` | The `.openflow.json` scene | Python. Node and `npx` for the OpenFlowKit CLI path. An MCP server for live editing. |
| `mermaid` | `.mmd` beside the scene | Python |
| `plantuml` | `.puml` beside the scene | Python |
| `drawio` | `.drawio` beside the scene | Python |
| `excalidraw` | `.excalidraw` beside the scene | Python |
| `custom` | `.out` beside the scene | The command in `custom_command` |
| `none` | No viewer file | Python |

With `none`, the user skips `draw`. If `draw` runs anyway, it builds the scene and writes no viewer file, so the gate still passes.

## Set the choice

The first one that is set is used.

1. The `draw` flag `--viewer <name>`.
2. The environment variable `PRD_VIEWER`.
3. `plans/system-design/prd-settings.json`, found in the current folder or the nearest parent folder that holds it. `<this skill's base directory>/../../scripts/onboard.py` writes it.
4. `openflowkit`.

The file looks like this:

```json
{"version": 1, "viewer": "openflowkit", "mode": "new", "custom_command": null}
```

`viewer` is one of the seven values above. `mode` is `new` or `existing`, the answer to the second onboarding question.

## Custom command

`custom_command` is read only when `viewer` is `custom`. The command reads the neutral graph JSON on stdin and writes the file named by its first argument. The file name ends in `.out`.

## Contract drawings

Read `../change/references/stage-contract.md` before registering a drawing with a change.
Keep canonical stage JSON as the data source and preserve its record IDs.
Never infer a design change from an edited visual without recording that change in the stage data.

Every one of the 13 drawing stages runs `<stage-script> draw --copy <copy> --out <stage>-<stamp>.openflow.json` and stamps `source_sha256` at the top level using `stage_contract.copy_sha256` computed from the stage JSON copy (never a renderer-specific serialization).
During `seed.py` and `fold.py`, `Gate.measure` materializes the stage JSON copy first, resolves `<stage>-*.openflow.json` with a matching `source_sha256`, and passes `--drawing <matched_path>` automatically to visual-checked stages (`context-diagram`, `use-cases`, `class-model`, `data-schema`). The gate never reads the viewer-specific file, and when `--no-draw` is used or no matching scene exists, visual rules report `not_run` cleanly.
With viewer `openflowkit` and `npx` found, `scene_from_ofk` runs the OpenFlowKit CLI. Otherwise `diagram_adapters.py` builds the scene in Python.
Any other viewer works with no Node. `draw` writes its native file beside the scene, and the user opens that file.
An SVG or other view that is not the `.openflow.json` scene is not a registered gate drawing.

## Other viewers in a stage

The stage skills keep their OpenFlowKit steps (`whoami`, `create_diagram`, `openflow_save`) as the OpenFlowKit live-canvas path.
With another viewer, run the stage script `draw` with `--viewer <name>` (including `context_diagram.py draw` for stage 1 and `use_cases.py draw` for stage 2). For standalone model views of stages 1 and 2 (`context`, `actors`, `include`, `extend`, `diagram`), you can also run `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/context-model.json context --viewer <name> --out-dir <dir>` or `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json actors --viewer <name> --out-dir <dir>`. Then open the written file.

## OpenFlowKit file mode

Use file mode when no live editor is needed.
With viewer `openflowkit` and `npx` found, the built-in `draw` commands run `npx -y openflowkit validate` and `convert` without a paired browser.
With MCP, call `openflow_create` or `openflow_open` and pass its `documentId` on each drawing call.
Save with `openflow_save` under a new timestamped name.
A call without `documentId` can target the paired live canvas, so always specify the intended document.

## OpenFlowKit live mode

Configure the MCP server using the selected client's supported configuration.
The server reads `OPENFLOWKIT_BRIDGE_PORT` and `OPENFLOWKIT_BRIDGE_TOKEN` at startup.
The browser and server must use the same port and token.
Keep real tokens in local secret configuration, never in diagrams, reports or shared commands.

| `whoami` state | Next step |
|---|---|
| `live-editor` with the expected editor | Confirm the document identity, then draw |
| `shared` with `editorPaired: true` | Confirm shared canvas ownership before changing it |
| `listening` without an editor | Pair an editor or use file mode |
| `port-in-use` with a token refusal | Correct the local token configuration, then restart the server |
| `port-in-use` without an expected server | Select a free port using the operating system's port inspection tool |

One browser profile holds one paired canvas.
For a second live canvas, use another browser profile and port.
Do not select "Use this tab" in a profile that holds another worker's canvas.
After pairing, draw one test shape and verify that the other canvas did not change.

## One document for every stage

`create_diagram` draws on the active page and has no tool that adds a page. To keep every stage's pages in one document:

1. After each stage `draw`, run `python3 "<this skill's base directory>/scripts/merge_pages.py" <project>.openflow.json <scene>.openflow.json`. It adds the scene's pages after the pages already in the project. A page with the same id is replaced, so a redraw leaves one copy.
2. Serve the project file with `python3 "<this skill's base directory>/scripts/serve_one.py" <absolute path of the project file> 43977`.
3. Run `<this skill's base directory>/scripts/load-in-page.js` in the OpenFlowKit home tab with `NAME` set to the project file name.
4. Call `list_pages` to confirm the open document shows every merged page.

A page created in the live tab by browser automation is not built. It needs a client that clicks the editor's add-page control, reads the new page id with `list_pages`, and selects that page before each draw.

## Imports and verification

Use the viewer's native file import for large diagrams.
Browser automation upload limits belong to the selected client and are separate from the stage artifact format.
Inspect the rendered labels, relationships and frame bounds before reporting a drawing complete.
Save edits under a new timestamped name and verify `source_sha256` matches the stage JSON before folding a change.
An edited drawing must not silently replace an earlier artifact or substitute for updating the stage JSON.
