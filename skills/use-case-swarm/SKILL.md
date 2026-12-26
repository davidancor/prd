---
name: use-case-swarm
description: Use when reviewing a Use Case Diagram frame against how the system really runs. Also use to swarm a use-case review by function or redraw a system frame per business function.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Use-case swarm

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

This skill reviews the use cases in `plans/system-design/use-case-model.json` (`prd.use-case-model.v1`) and any existing Use Case Diagram frames with N parallel workers, one per business function. The parent splits the work and writes one shared brief. Workers read code and run records, then return a report and a DSL slice. The parent reconciles the slices into `use-case-model.json` (or a stage 2 change delta when a change manifest exists), renders per-function views, and writes one report.

All `plans/` paths are relative to the target repo root, the folder that holds `plans/system-design/`. If the user names another folder, use that one. Only the parent edits `use-case-model.json`, runs `use_cases.py`, or draws on a live canvas.

## Inputs

- `plans/system-design/use-case-model.json` (`prd.use-case-model.v1`) and `plans/system-design/context-model.json` (`prd.context-model.v1`).
- Any existing overview or base frames to review, by title or id, on a paired canvas or saved `.openflow.json`.
- The words the user wrote about the problem, verbatim, with every numbered example.
- The repos where the system runs, and any usage or audit documents.
- Rulings the user stated in this conversation, quoted verbatim.

## References

Each file sits at `<this skill's base directory>/references/<file>`.

- `brief-template.md`: the one shared brief and its slice assignments.
- `worker-contract.md`: what each worker returns, and the scope rule.
- `merge-and-draw.md`: frame layout, styling, wording and snapshot names.
- `report-template.md`: the report, the HTML render and the chat summary.

## Phases

### 1. Frame

- Read `plans/system-design/use-case-model.json` and `plans/system-design/context-model.json`.
- If reviewing a live OpenFlowKit canvas, run `whoami` (expecting `mode: live-editor`; otherwise follow `openflowkit-ops`), read existing frames with `list_diagrams` and `get_diagram`, and snapshot the canvas under `plans/system-design/` with a timestamped name as `merge-and-draw.md` says.
- List the business functions the user names, then the functions already tagged in `use_cases[].function` or modeled in base frames.

### 2. Brief

Split the work into N slices, one per business function. Give each step to exactly one slice. Split a function that is too large for one worker. Write one brief that every worker reads, from `brief-template.md`. Keep the brief, reports and slices in one scratch folder outside the repo. Open every path, skill and slug before naming it in the brief.

Unless the user rules otherwise, treat the model as a target state. Missing code is `"no-code"` or `"proposed"`, never "wrong".

### 3. Fan out

Spawn all N workers in one message, as background runs. Each prompt gives the brief path, the worker number and the slice name. Each worker returns the two files that `worker-contract.md` defines. Do not poll, and wait for the completion notices. If the user adds a function after fan-out, spawn one more worker on the same brief. Do not restart the others.

### 4. Merge into JSON

- Merge from the `.ofk` slices and worker reports, never from DSL pasted into prose.
- Read each report. Confirm the validator line says valid and the verdict is `PASS`, `ISSUES` or `BLOCKED`.
- Open at least two cited `path:line` entries per report, as `use-case-qa` check 4 does.
- List the scratch folder and the repo for files no worker was assigned. Report them. Delete none unasked.
- Give a step that two slices claim to one slice. Record the choice as a decision.
- Collect every open question. Record a default in the decisions table and store the open ruling reference in `use_cases[].pending_ruling`.
- Update each use case's optional swarm fields in `use-case-model.json` (format in `../../references/use-case-model.md`):
  - `function`: business function name for per-function views.
  - `receivers`: optional array of non-initiating receiver actor IDs.
  - `pending_ruling`: optional short note or ruling ID when an owner decision is still open.

### 5. Draw per-function views

Generate per-function views and the overview scene from the JSON model rather than treating the canvas as the source of truth:

- **Scripted view generation (all viewers):** run `use_cases.py draw` for the stamped `.openflow.json` scene (plus native viewer files when `--viewer` is set) and `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json actors --out plans/system-design/dsl` (or per-function views via `prd_scope_model.py` / `model-to-ofk.py` with `--viewer <v> --out-dir plans/system-design`).
- **Live OpenFlowKit canvas (when paired):** rewrite the overview frame and draw one frame per function titled "Use Case Diagram, <function>", carrying the `includes` and `extends` ovals from `use-case-model.json`. Follow layout, styling and approval wording in `merge-and-draw.md`, inspect each frame with `screenshot`, and snapshot the canvas under a new timestamped name.

### 6. Report

Write the report from `report-template.md` to `plans/<slug>-ucd-review-<YYYY-MM-DD>.md`, then render the HTML sibling. The parent owns every error in the brief. List each one in the report, with the worker finding that exposed it. Every default drawn for an open question goes in the decisions table so the user can flip it. Print the chat summary the template defines.

## Greenfield vs in a change

Check whether `plans/` holds an active `change-links-<project>-*.json` manifest and open change request before writing JSON.

### Greenfield (no change manifest)

Write settled per-function updates (`function`, `receivers`, `pending_ruling`, and any ruled `actors`, `use_cases`, `includes`, `extends`, or `external_facts` updates) directly to `plans/system-design/use-case-model.json`, then check and draw:

```bash
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" check --copy plans/system-design/use-case-model.json --report plans/system-design/report.json --upstream context-diagram=plans/system-design/context-model.json
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" draw --copy plans/system-design/use-case-model.json --out plans/system-design/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

### In a change (manifest exists)

Stage 2's owning script is `<this skill's base directory>/../use-case-qa/scripts/use_cases.py`. The contract is `../change/references/stage-contract.md`.

- Never edit baseline `use-case-model.json` in place and never add a `canvas` field to records.
- Emit stage 2 records (`ACT.<id>`, `uc-<nn>`, `I*`, `E*`, `FACT.<slug>`) carrying updated `function`, `receivers`, and `pending_ruling` fields, then run:

```bash
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/../change/scripts/merge.py" --manifest <manifest> --stage use-cases --cr <CR-id> --out-dir <scratch>
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" draw --copy <merged-copy> --out <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" check --copy <merged-copy> --report <scratch>/report.json --upstream context-diagram=<context-copy> --drawing <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

## Output contract

- Updated `plans/system-design/use-case-model.json` (or stage 2 change delta when a manifest exists) with `function`, `receivers`, and `pending_ruling` populated.
- Generated `.openflow.json` (and per-function views, plus before/after canvas snapshots when using a paired live canvas).
- One report and its HTML sibling.

Run `use-case-qa` after the user rules on the decisions table.

## The first run

Examples dated 2026-11-08 come from the first run, a review of the agent system frame. That run is one instance, not the method. Its frame ids, rulings and decisions do not carry over.

## Common mistakes

| Mistake | Fix |
|---|---|
| A worker writes a file outside its assigned two | State the scope rule in the brief and the prompt. List strays in the report. |
| Naming a skill, slug or path in the brief from memory | Open it first. If it is wrong anyway, own it in the report. |
| Dropping a step the user named because no code exists | Keep it, mark it `"no-code"` or `"proposed"`, and draw it. |
| Picking a default for an open question and saying nothing | Put every default in the decisions table and `pending_ruling`. |
| Changing a canvas frame without updating `use-case-model.json` | Update the JSON (or change delta) first, then render views. |
| Styling lost after a redraw | Restyle after each redraw. `openflowkit-ops` names the cause. |
