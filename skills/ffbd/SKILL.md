---
name: ffbd
description: Use when building, checking or redrawing a Functional Flow Block Diagram (FFBD) from a functional decomposition and data flows. Also use for the M3 FFBD step, module-3.ffbd.v1 files, AND, OR and IT gates, or an FFBD that must pass the pinned stage schema.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# FFBD

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

An FFBD shows the order in which a system's functions run. `F.0` holds the level 1 groups. Each group gets its own diagram of its level 2 functions. Gates show branches, parallel work and loops.

The agent writes one spec file by judgment. `scripts/ffbd.py` builds the schema file, the page and the drawings from it, then runs the checks. The method follows the pinned stage schema `module-3.ffbd.v1`. It does not put operands on arrows. Flow ids sit on each function's inputs and outputs instead.

All paths are relative to the target repo root, the folder that holds `plans/system-design/`. Script paths are `<this skill's base directory>/scripts/`.

## Inputs

- `data-flows-v1-<date>.json`, from the `data-flows` skill. Each flow has a `DE.NN` id.
- `decomposition-plane-v1-<date>.json`, from the `decomposition` skill.
- `decomposition-functions-v1-<date>.json`, from the `decomposition` skill. It holds each function's use cases and flow ids.
- The bundled schema copy `references/ffbd-v1.schema.json`, validated with `jsonschema`.
- Rulings the user stated in this conversation, quoted verbatim.

If the functions file is missing, stop and report `BLOCKED`. Run the `decomposition` skill first. Never guess which flows belong to which function.

## References

Each file sits at `<this skill's base directory>/references/<file>`.

- `spec-format.md`: every key of the spec file.
- `checks.md`: checks K1 to K15, S1 and R1 to R3, the verdict rule, the rule IDs of the contract form, and the G-1 rules `FFBD.R01` to `FFBD.R134` with the rows that have no rule.
- `sources.md`: the pinned `ffbd-v1.schema.json`, the three phase schemas and `m3-ffbd.json`, with their pinned commit and hashes.

The worked example in `skills/change/examples/parcel/` ships the baseline FFBD, its specs and the change records. The walkthrough lists the FFBD checks the small example exercises and the inputs it omits.

## Output contract

Write into a new folder `plans/system-design/ffbd-<YYYYMMDDTHHMMZ>/`. The script refuses a folder that already holds output.

| File | Holds |
|---|---|
| `ffbd-spec.json` | The spec you wrote. Copy it in from where you drafted it. |
| `ffbd-v1.json` | The `module-3.ffbd.v1` file. The N² step reads it. |
| `ffbd.md` | Legend, check table, one Mermaid block per diagram, gate table, function table. |
| `ofk/<diagram>.ofk` | One OpenFlow DSL file per diagram. |
| `check-report.json` | The check results. |
| `<System>-ffbd-<YYYYMMDD>.openflow.json` | The drawing scene, saved after drawing. |

## Steps

1. Seed the spec from the decomposition.
   `python3 -I "<this skill's base directory>/scripts/ffbd.py" init --functions <functions.json> --decomposition <decomp.json> --out <draft>/ffbd-spec.json`
   It fills `groups`, `functions`, `use_cases`, `flows` and `cut_approved`. Do not retype these by hand.
2. Write the judgment parts of the spec. Use `spec-format.md`.
   - `top`, and one `F.0` arrow per link between groups.
   - The arrows inside each group diagram.
   - Gates. Each OR and AND gate has a `guard`. Each IT gate has a `termination`. Close every gate, or give `router_reason`.
   - Every loop runs through an IT gate pair.
   - Arrow kinds. `trigger` is the default. A `precedes` arrow needs `kind_reason`.
   - `status` per function, with `status_reason` for yellow and red. Put the meaning of each colour in `status_legend`.
   - `performers`. Two performers need a `split_gate`, or split the function.
   - `cross_cutting`, each with an explicit `attaches` list.
3. Build and check.
   `python3 "<this skill's base directory>/scripts/ffbd.py" build --spec <draft>/ffbd-spec.json --flows <flows.json> --decomposition <decomp.json> --out plans/system-design/ffbd-<stamp>/ --report plans/system-design/ffbd-<stamp>/check-report.json`
   S1 validates `ffbd-v1.json` against the pinned schema copy. It needs the `jsonschema` module, which `-I` can hide.
4. Fix every `FAIL` in the spec, then build into a new stamped folder. A `FAIL` you choose to keep goes in the report with its reason.
5. Render the Markdown page with a tool available in the project. Run check R1.
6. Draw. See Drawing below. Run checks R2 and R3.
7. Report. See Report below.

To check an FFBD someone else built, run `check` alone.
`python3 "<this skill's base directory>/scripts/ffbd.py" check --ffbd <file> --flows <flows.json> --decomposition <decomp.json>`

## Contract commands

`change` runs three more commands. Its `references/stage-contract.md` defines them. Run them without `-I`, so the `jsonschema` module loads.

- `python3 "<this skill's base directory>/scripts/ffbd.py" check --copy <copy> --report <new file> --upstream data-flows=<copy> --upstream decomposition=<copy>`, plus `--spec <spec>` and `--page <ffbd.md>` when the project has them.
- `python3 "<this skill's base directory>/scripts/ffbd.py" apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>`
- `python3 "<this skill's base directory>/scripts/ffbd.py" draw --copy <copy> --out ffbd-<YYYYMMDDTHHMMSSZ>.openflow.json`

None of them overwrites a file. Exit code 0 is pass, 1 is fail and 2 is bad input.

## Drawing

- The steps below are the OpenFlowKit path. With another viewer, run `ffbd.py draw` with `--viewer <v>`, then open the file it writes beside the `.openflow.json`. See `openflowkit-ops` for the viewers.
- Draw the FFBD in its own document. Use file import for large drawings.
- Call `openflow_create` for a file-mode document. Give it a new `doc-` id, so no edit reaches a live canvas.
- Call `create_diagram` once per `ofk/<diagram>.ofk` file. Keep each `title:` line.
- Save with `openflow_save` into the output folder. Tell the user to drag that file onto the OpenFlowKit home page to open it.
- Look at every frame with `screenshot` and `theme: dark`. List each frame id with what you saw. One frame checked is not nine.

## Report

Lead with the verdict word. Then give these parts, in this order.

1. Counts from the `COUNTS` line: diagrams, groups, leaves, arrows by kind, gates by kind, flows used.
2. Each check that is not `PASS`, with its items.
3. Whether the cut is approved, with the user's quote or the words "not approved".
4. Open decisions for the user, one line each.
5. Every output path, as absolute paths.

## Common mistakes

| Mistake | Fix |
|---|---|
| Inventing a JSON shape | Write `module-3.ffbd.v1`. Check S1 must say `VALID`. |
| Guessing the flow for each function | Read `decomposition-functions-v1`. Stop if it is missing. |
| A loop drawn as a plain arrow back | Put the loop between an IT gate and its `.close` node. |
| Gates that open and never close | Close each gate, or set `router_reason`. |
| Every arrow `precedes` | `trigger` is the default. Give a reason for each `precedes`. |
| Gate circles that show only "OR" | The builder writes the gate id. Keep it. |
| One function that does two jobs | Split it in the decomposition, then rebuild. |
| Checking one frame | Screenshot every frame on the dark theme. |
| Writing over an earlier run | Build into a new stamped folder. |
