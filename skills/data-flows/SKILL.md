---
name: data-flows
description: Use when settled use cases need M1 data flows with DE.NN ids and a level 0 data flow diagram. Also use when decomposition or an FFBD needs flow ids that do not exist yet.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Data flows

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

This skill is step 1 of a chain. Data flows come first, then `decomposition`, then `ffbd`. The agent reads the upstream stage 1 and stage 2 JSON models and writes one spec file by judgment. A script builds the `data_flows.v1` file, a Markdown page and a level 0 drawing, then checks them.

All `plans/` paths are relative to the target repo root, the folder that holds `plans/system-design/`. If the user names another folder, use that one. Shared files sit at `<this skill's base directory>/<path>`.

## Inputs

Read the upstream JSON files directly, never canvas `.openflow.json` drawings:

- Stage 1 context model: `plans/system-design/context-model.json` (`prd.context-model.v1`), providing `system`, `externals`, and `interactions`. Its externals become the `EXT.NN` endpoints.
- Stage 2 use-case model: `plans/system-design/use-case-model.json` (`prd.use-case-model.v1`), providing `actors`, `use_cases` (with `pre` and `post`), `external_facts`, `includes`, and `extends`. Both schemas are documented in `<this skill's base directory>/../../references/use-case-model.md`. Use the source the user names only when no model JSON exists yet.
- The domain model or rulings that name the records, and say which code may open the data store.
- The schema root, the pinned stage app that holds the module 1 data flows schema source. Without it, check S1 is a `GAP`.
- The user's words about gaps, quoted verbatim.

In `skills/change/stages.json`, `data-flows` has both upstream edges `context-diagram -> data-flows` and `use-cases -> data-flows`. Changes to either stage mark `data-flows` stale, and `fold.py` passes both `--upstream context-diagram=<copy>` and `--upstream use-cases=<copy>`.

The method page is the diagrams math page of the pinned stage app, M1 section. It sets the three flow classes. The schema file is the shape to build to. The page cites a schema file for the data flows, which does not exist.

## Output contract

The agent writes `plans/system-design/data-flows-spec-<YYYYMMDD>.json`. Its format is in `<this skill's base directory>/references/spec-format.md`. The build writes a folder named `plans/system-design/data-flows-<YYYYMMDDTHHMMZ>/`.

| File | Holds |
|---|---|
| `data-flows-v1.json` | The `module-1.phase-2-5-data-flows.v1` file. |
| `data-flows.md` | The same rows as tables, the check results and the coverage notes. |
| `ofk/level0.ofk` | The level 0 diagram as OpenFlow DSL. |

The JSON holds the schema's keys. It also holds `flow_classifications`, `data_element_assignments`, `processes` and `externals`. The Zod schema ignores those four keys, and later skills read them.

| Next reader | Reads |
|---|---|
| `decomposition` | `id`, `source`, `sink`, `externals`, and from `notes` the keys `use_cases`, `reads`, `writes` and `flow_class`. |
| `ffbd` | `entries[].id`, `source` and `sink`. Its `flow_rules` name the `store_process` and the `EXT` prefix. |
| N² chart | `id` and `criticality`. |
| M2 requirements | `flow_classifications`, and `p95_steps_ms` from `notes`. |
| FMEA-early | `id`, `pii_class`, `criticality` and the two encryption flags. |

Other skills hold `DE.NN` ids. Never renumber a flow once the decomposition exists. Cite base use cases in `notes.use_cases` using their canonical IDs from `use-case-model.json` (such as `"uc-01"`); `I*`, `E*`, and actor IDs never satisfy a base use-case citation.

## Steps

### 1. Collect the inputs

- Read `plans/system-design/context-model.json` and `plans/system-design/use-case-model.json` in full (not their `.openflow.json` drawings). Read every use case, include, and extend, because they move data too.
- Read the domain model and any open owner rulings.
- Write the user's sentences about gaps into `notes`, word for word.
- Keep the user's nouns. Do not swap "lead - sales pipeline" for a neighbor concept.
- Give a vague "etc" one open flow row, so the gap is visible.

### 2. Write the endpoints

- Make one process `P.N` for each agent or service that the use cases name. Add the processes that sit between them, such as a model gateway or a scheduler.
- Make one external `EXT.NN` for each external in `context-model.json` (and any actor that initiates flows). Split a box into its parts when the use cases need them.
- Never make a data store an endpoint. A store is a field on a flow.
- If one process is the only door to the store, set `store_process` to it. Route every read and write through that process.

### 3. Write the flows, one use case at a time

- Walk each use case from its first step to its post condition. Write one flow for each data movement.
- A flow moves one payload between two endpoints in one direction. Write the return flow when the actor reads data back.
- Write the approval pair for each draft. The draft goes out, and the decision comes back.
- List every base use case that needs the flow. A flow with no use case is an error.
- Write flows for use cases with unapproved wording. Say so in `use_cases.coverage_text`.

### 4. Set classes and p95 steps

- Set `flow_class` from the bands in the spec format. A person waits on screen for `user_facing_sync`. Any model call is `background_async`. A schedule drives `batch`.
- Give each sync flow a chain from `sync_chains`. Tag every step `MEASURED`, `SOURCED` or `ESTIMATE`.
- Measure or source at least one step in each chain. Write every guess as `ESTIMATE` with its reason.
- Set no budget. M2 sets budgets from the class and the steps.

### 5. Declare records, the gateway rule and traces

- Name the records each flow reads and writes. List the records the domain model requires. Mark migration-filled tables as `reference`.
- Mark records that live outside the gateway's store as `outside_gateway`.
- Write two traces. Follow two different records from an outside input to a result the user reads.
- Mark a hop with `~` when time passes outside the system between two flows.
- Write a conflict between two of the user's rulings into `notes`. Tell the user. Do not resolve it.

### 6. Build and check

Run the build from the repo root. Use a new timestamped folder each time, because `build` refuses a folder that holds output.

```bash
python3 -B "<this skill's base directory>/scripts/data_flows.py" build --spec plans/system-design/data-flows-spec-<YYYYMMDD>.json --out plans/system-design/data-flows-<YYYYMMDDTHHMMZ>
```

Fix the spec for every `FAIL` and rebuild. Edit the spec, never the built JSON. Do not delete an old folder unless the user says so. `check` runs the same checks on any file.

```bash
python3 -B "<this skill's base directory>/scripts/data_flows.py" check --flows <data-flows-v1.json> --spec <spec.json>
```

In a change, `change` passes both upstream JSON copies (`context-diagram -> data-flows` and `use-cases -> data-flows`):

```bash
python3 "<this skill's base directory>/scripts/data_flows.py" check --copy <merged copy> --report <report.json> --upstream context-diagram=<context-copy> --upstream use-cases=<use-cases-copy> [--spec <spec.json>] [--drawing <drawing.openflow.json>]
```

### 7. Hand off

- Report the verdict, the folder path and the counts. Name each open decision.
- Draw the diagram as the Drawing section says.
- Start the decomposition only when the user asks.

## Checks

The script runs checks D1 to D14 and the schema check S1. The full list, each rule source and the verdict rule are in `<this skill's base directory>/references/checks.md`.

- `BLOCKED` means D1 to D5 failed. Ids, endpoints or notes are broken. Exit code 2.
- `ISSUES` means another check failed, or a check is a `GAP`. Exit code 1.
- `PASS` means every check passed. Exit code 0.
- A refused folder or a bad spec exits with code 3.

A `GAP` is never a pass. Without `--spec`, checks D7, D8, D9, D11 and D12 are a `GAP`. S1 checks the file against the pinned schema copy and needs the `jsonschema` module. Without that module, S1 is a `GAP`, and `-I` can hide it. Report each `GAP` and its reason. Never call the work done on `ISSUES` without saying why.

`change` calls the stage through `check --copy`, `apply` and `draw` along both upstream edges (`context-diagram -> data-flows` and `use-cases -> data-flows`). They are in `<this skill's base directory>/references/checks.md`, under "Contract rules".

## Drawing

`ofk/level0.ofk` draws processes as ellipses, externals as rectangles and stores as cylinders. It draws one edge for each source and sink pair. The label lists the `DE` ids, with a run of three or more written as `first-last`. Every node has a `pin:`, every edge names its `from:` and `to:` sides, and an ellipse or a cylinder is as wide as its label. `draw` also writes the path of each arrow and the place of its label into the scene, so no two arrows share a line and no two labels overlap.

Draw from `ofk/level0.ofk`. Never write C4 syntax (`[Component]`, `[External system]`) by hand, and never replace the shapes or the short `DE` labels with prose. After drawing, run `python3 "<this skill's base directory>/scripts/data_flows.py" check --copy <copy> --report <report.json> --spec <spec.json> --drawing <file>.openflow.json`. Rule `DF.DRAW` fails on a wrong shape, a missing store, an external with no arrow, a label over 60 characters, overlapping or out-of-bounds nodes, two arrows whose labels overlap, and an ellipse or cylinder with a label wider than its shape.

The diagram is level 0 only. This skill does not draw a level 1 frame for each process.

Steps 1 to 5 and the limits below are the OpenFlowKit path. With another viewer, run `draw` of this stage with `--viewer <v>`, then open the file it writes beside the `.openflow.json`.

1. Call `whoami`, as the `openflowkit-ops` skill says. A paired editor takes `create_diagram` with the DSL text.
2. With no paired editor, call `openflow_create`. Pass its `documentId` on every call, and save with `openflow_save` under a timestamped name.
3. Give a working copy of a canvas file its own `doc-` id before you edit it. A copy with the live id can route edits to the live canvas.
4. Call `validate_openflow_dsl` on the file before drawing. Check R1 to R3 in the checks file after drawing.
5. Save an `.openflow.json` under `plans/system-design/` at the end of the session. The browser store can be wiped.

### OpenFlowKit limits

- For large drawings, use the viewer's file import instead of a browser upload tool. See `openflowkit-ops` for the viewers.
- To add the pages to one project document, run `python3 "<this skill's base directory>/../openflowkit-ops/scripts/merge_pages.py" <project>.openflow.json <scene>.openflow.json` after `draw`. Ask the user to import the project file from the OpenFlowKit home page.
- `update_diagram` drops hand styling. Restyle after each redraw.
- Draw once, look at the picture, then fix the layout. The first layout of a large diagram rarely reads well.

## Common mistakes

| Mistake | Fix |
|---|---|
| Reading `.openflow.json` canvases instead of stage 1 and 2 JSON | Read `context-model.json` and `use-case-model.json` directly |
| Flow ids `DF.NN` or `DE.BRANDKIT` | Use `DE.NN`. The schema regex is `^DE\.\d{2,}$`. |
| Process ids `F.N` | Use `P.N`. The FFBD schema owns `F.N`. |
| A store such as Postgres as a source or sink | Put the store in the `store` field. Make the door process the endpoint. |
| An agent that reads the database in the drawing | Route the flow through the `store_process`. Check D11 fails it. |
| A flow with no use case id | Add the base use case IDs. The next skill traces from them. |
| Budgets written in M1 | Record the class and tagged steps. M2 sets the budget. |
| Step numbers chosen so a chain passes | Tag the step `ESTIMATE`. Measure or source one step in each chain. |
| The user's nouns swapped for a neighbor concept | Quote the user. Use the same noun in `description`. |
| A flow inserted in the middle of the list | Append at the end. Later skills hold the old ids. |
| Editing the built JSON by hand | Edit the spec and build again. |
| Treating a `GAP` as a pass | Report the `GAP`. Give the `--spec` it needs, or install `jsonschema`. |
| Resolving a clash between two rulings | Write it in `notes`. Tell the user. |
