---
name: n2
description: Build, check or redraw an N² interface chart after functional decomposition and FFBD. Use for N-squared matrices, named subsystem interfaces, directed cells, external boundaries, fan counts, system paths and closed feedback loops. Reads the PRD decomposition handoff and native FFBD, then produces n2_chart.v1, HTML and drawings.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# N²

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

An N² chart shows what each group sends to every other group. The row provides. The column consumes.

Use one source model for the JSON, HTML and drawing. Keep external actors outside the internal matrix.
This skill builds the operational chart over functional groups. Group names do not imply deployment units or software services.

The agent judges named paths, their explicit arrow walks and unresolved decisions. The script derives cells from source evidence.
Shared-record matches remain candidates. Summary FFBD paths remain labelled as summary evidence.

## Inputs

- Data flows from `data-flows`, with flow ids, external actors and record read/write notes.
- The decomposition plane and `prd.decomposition-functions.v1` handoff from `decomposition`.
- Native `module-3.ffbd.v1` from `ffbd`, including gates and function ports.
- The user's rulings, quoted verbatim when they approve the cut.

Stop with `BLOCKED` when an input is absent or inconsistent. Never reconstruct ownership by importing a previous build script.
Use current artifacts. An older run is not a substitute for current source evidence.

Read `references/spec-format.md` and `references/checks.md` before writing the spec.
Read `references/sources.md` for the pinned pinned stage contract and its known gaps.

## Steps

Script paths below are relative to this skill directory. Input paths are relative to the spec file.

1. Seed a spec with `init`. It verifies ownership and the four input files before writing.
2. Build the empty spec once. Read `interfaces` and `arrow_ledger` in its chart for the cells and arrow ids.
   Then write named routes and `witness_arrows`. Loop witnesses must return to the same leaf function.
   Arrow id `A###` is the 1-based position of the arrow in the FFBD `arrows` array.
3. Build into a new timestamped folder. Read every failed check and gap.
4. Correct source mistakes upstream. Rebuild into another folder. Preserve unresolved decisions as issues.
5. Inspect the HTML and draw the matrix. Complete R1, R2 and R3 before reporting drawing verification.

```sh
python3 "<this skill's base directory>/scripts/n2.py" init --functions <functions.json> --flows <flows.json> --ffbd <ffbd.json> --decomposition <plane.json> --project-id <project> --out <draft-spec.json>
python3 "<this skill's base directory>/scripts/n2.py" build --spec <draft-spec.json> --out <project>/plans/system-design/n2-<YYYYMMDDTHHMMSSZ>
python3 "<this skill's base directory>/scripts/n2.py" check --spec <output>/n2-spec.json --chart <output>/n2-chart-v1.json
```

`init` leaves paths empty for the agent to judge. A build without a named system flow returns `ISSUES`.
The script refuses to overwrite a spec or output folder. It never edits upstream files.
`init` pins source hashes. Review changed inputs before replacing those hashes, then rebuild.
Supply explicit `excluded_record_matches` when payload evidence rejects a shared-record hypothesis. Record the reason and both flow ids.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`. The older commands above stay as they are.

```sh
python3 "<this skill's base directory>/scripts/n2.py" check --copy <merged copy> --report <report.json> --upstream decomposition=<copy> --upstream ffbd=<copy> --upstream data-flows=<copy>
python3 "<this skill's base directory>/scripts/n2.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/scripts/n2.py" draw --copy <merged copy> --out n2-<YYYYMMDDTHHMMSSZ>.openflow.json
```

The check needs `jsonschema` and exits 2 without it. `references/checks.md` lists its rule IDs.
It also runs 36 G-1 rules, `N2.R01` to `N2.R53`, which judge the n2-matrix standard. A chart in the older `n2_chart.v1` shape fails most of them.

## Outputs

| File | Contents |
|---|---|
| `n2-spec.json` | Routes, decisions and resolved input paths. |
| `n2-chart-v1.json` | pinned stage chart with evidence, provenance, boundary and coverage ledgers. |
| `n2.html` | Clickable matrix, cell evidence, external boundary, named paths and fan counts. |
| `n2.ofk` | Pinned matrix cells with matching interface ids. |
| `check-report.json` | Numbered data checks, counts and pending render checks. |

Save the drawing, SVG and rendering evidence beside these files after drawing.
The script leaves `ready: false`. Data checks alone do not establish delivery readiness.

## Drawing and verification

Read `openflowkit-ops` before drawing. The OpenFlowKit path creates a separate file-mode document and passes its document id to every mutation.
Never replace the paired canvas without explicit authorization. Save to a new timestamped `.openflow.json` file.
With another viewer, run `n2.py draw` with `--viewer <v>`, then open the file it writes beside the `.openflow.json`.

Validate `n2.ofk`, then draw it as written. Never replace it with hand-written C4 `[Component]` boxes, and never put matrix rows in node labels.
Keep the same row and column order, diagonal names and cell ids. `n2.py draw` exits 2 when the drawing is not N rows by N columns of pinned cells.
The HTML contains full evidence and external exchanges. Keep canvas labels short enough to read without losing their cell ids.

- R1: Open the HTML in the user's Chrome. Capture the matrix and assert N rows, N² cells and matching evidence links.
- R2: Inspect every generated canvas frame or its exported SVG. Check clipping, labels, directions, colours and diagonal alignment.
- R3: Save and reopen the `.openflow.json` scene. Compare cell ids and counts with the chart.

Use `n2key` for the legend node. `legend` is reserved and can disappear despite successful DSL validation.
Use real Unicode characters. Escaped Unicode and embedded newlines have rendered incorrectly in file-mode exports.
The builder writes no `title:` line, so the frame title area stays empty and the legend starts below it.
The draw step fits the frame to its cells, because OpenFlowKit sizes a pinned frame past its last row.

Do not claim live-app import succeeded from a valid saved JSON file alone.

## Report

Give the data verdict, then the rendering status. `PASS`, `ISSUES` and `BLOCKED` have separate meanings in `checks.md`.

- State group, occupied-cell, candidate-only-cell, external-flow and ledger counts.
- List each failed check and gap, with its source evidence.
- State whether the cut is approved and quote its approval, when present.
- Link the spec, chart, HTML, saved canvas and check evidence with absolute paths.

Do not invent transport contracts, endpoint totals, QFD targets or reverse exchanges.
Distinct neighbour counts are fan counts. Twice the interface count is not an API endpoint count.
Report structural function walks separately from runtime feasibility. A continuous walk does not prove guard compatibility or AND synchronization.
The HTML uses the bundled house stylesheet, with dark colours, visible table borders and compact cells.

## Worked example and tests

The baseline N2 spec in `skills/change/examples/parcel/` reads the Parcel decomposition, data flows and FFBD. The change walkthrough lists its remaining check findings.

```sh
python3 "<this skill's base directory>/scripts/test_n2.py"
python3 "<this skill's base directory>/scripts/n2.py" build --spec "<this skill's base directory>/../change/examples/parcel/design/n2-spec-2026-01-10.json" --out <new-stamped-folder>
```

The tests include another domain and mutations for the historical missing-cell and disconnected-loop failures.
`jsonschema` provides S1 validation against the pinned generated schema. Without it, S1 reports `GAP`, never a fabricated pass.
A `GAP` on S1 makes `PASS` unreachable and fails three tests. Install it with `pip install jsonschema`.
Do not run `n2.py` with `python3 -I` when the working `jsonschema` is a user-site install.
