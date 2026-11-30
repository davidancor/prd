---
name: use-case-swarm
description: Use when reviewing a Use Case Diagram frame against how the system really runs. Also use to swarm a use-case review by function or redraw a system frame per business function.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.14.0"
---

# Use-case swarm

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

This skill reviews one Use Case Diagram frame with N parallel workers, one per business function. The parent splits the work and writes one shared brief. Workers read code and run records, then return a report and a DSL slice. The parent merges the slices into frames on the live canvas and writes one report.

All `plans/` paths are relative to the target repo root, the folder that holds `plans/system-design/`. If the user names another folder, use that one. Only the parent draws on the canvas.

This review reads and redraws frames on a paired OpenFlowKit canvas, so its steps are the OpenFlowKit path. With another viewer, run `model-to-ofk.py ... --viewer <v> --out-dir <dir>` for the model views, then open the file it writes.

## Inputs

- The frame to review, by title or id, on a canvas paired as `openflowkit-ops` describes.
- The words the user wrote about the problem, verbatim, with every numbered example.
- The repos where the system runs, and any usage or audit documents.
- The base frames the user says are already right.
- Rulings the user stated in this conversation, quoted verbatim.

## References

Each file sits at `<this skill's base directory>/references/<file>`.

- `brief-template.md`: the one shared brief and its slice assignments.
- `worker-contract.md`: what each worker returns, and the scope rule.
- `merge-and-draw.md`: frame layout, styling, wording and snapshot names.
- `report-template.md`: the report, the HTML render and the chat summary.

## Phases

### 1. Frame

- Run `whoami`. It must say `mode: live-editor`. If not, follow `openflowkit-ops`.
- Read the DSL of the frame to review and of each base frame, with `list_diagrams` and `get_diagram`.
- Snapshot the canvas under `plans/system-design/` with a timestamped name, as `merge-and-draw.md` says.
- List the business functions the user names, then the functions the base frames model.

### 2. Brief

Split the work into N slices, one per business function. Give each step to exactly one slice. Split a function that is too large for one worker. Write one brief that every worker reads, from `brief-template.md`. Keep the brief, reports and slices in one scratch folder outside the repo. Open every path, skill and slug before naming it in the brief.

Unless the user rules otherwise, treat the diagram as a target state. Missing code is "not built", never "wrong".

### 3. Fan out

Spawn all N workers in one message, as background runs. Each prompt gives the brief path, the worker number and the slice name. Each worker returns the two files that `worker-contract.md` defines. Do not poll, and wait for the completion notices. If the user adds a function after fan-out, spawn one more worker on the same brief. Do not restart the others.

### 4. Merge

- Merge from the `.ofk` slices only, never from DSL pasted into a report.
- Read each report. Confirm the validator line says valid and the verdict is `PASS`, `ISSUES` or `BLOCKED`.
- Open at least two cited `path:line` entries per report, as `use-case-qa` check 4 does.
- List the scratch folder and the repo for files no worker was assigned. Report them. Delete none unasked.
- Give a step that two slices claim to one slice. Record the choice as a decision.
- Collect every open question. Draw a default for each and add it to the decisions table.

### 5. Draw

Rewrite the frame the user named as the overview. Draw one frame per function, titled "Use Case Diagram, <function>". Each function frame carries the include and extend ovals from the base frames. Layout, styling and approval wording are in `merge-and-draw.md`. Look at each frame with `screenshot`. Snapshot the canvas again under a new timestamped name.

### 6. Report

Write the report from `report-template.md` to `plans/<slug>-ucd-review-<YYYY-MM-DD>.md`, then render the HTML sibling. The parent owns every error in the brief. List each one in the report, with the worker finding that exposed it. Every default drawn for an open question goes in the decisions table, so the user can flip it. Print the chat summary the template defines.

## Output contract

- One overview frame and one frame per function on the canvas.
- A before snapshot and an after snapshot of the canvas.
- One report and its HTML sibling.

The swarm changes the canvas and writes the report. It does not edit `plans/system-design/use-case-model.json`. Run `use-case-qa` after the user rules on the decisions.

## The first run

Examples dated 2026-11-08 come from the first run, a review of the agent system frame. That run is one instance, not the method. Its frame ids, rulings and decisions do not carry over.

## Common mistakes

| Mistake | Fix |
|---|---|
| A worker writes a file outside its assigned two | State the scope rule in the brief and the prompt. List strays in the report. |
| Naming a skill, slug or path in the brief from memory | Open it first. If it is wrong anyway, own it in the report. |
| Dropping a step the user named because no code exists | Keep it, mark it "not built", and draw it. |
| Picking a default for an open question and saying nothing | Put every default in the decisions table. |
| Styling lost after a redraw | Restyle after each redraw. `openflowkit-ops` names the cause. |
