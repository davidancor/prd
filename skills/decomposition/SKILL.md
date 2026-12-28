---
name: decomposition
description: Use when a data flow file needs a cut into level 1 groups and level 2 functions before an FFBD. Also use to score a cut for complexity and coupling or to write the pinned stage decomposition plane file.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Decomposition

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

This skill cuts a system into level 1 groups and level 2 functions from its data flows. It scores the cut for complexity and coupling. It writes the pinned stage `module-3.decomposition-plane.v1` file.

It is step 2 of a chain. Data flows come first, then decomposition, then FFBD. The FFBD skill reads the second output file of this skill.

All `plans/` paths are relative to the target repo root, the folder that holds `plans/system-design/`. Script and reference paths are relative to this skill's base directory.

## Inputs

- A data flow file with `DE.NN` flows. Each flow needs `id`, `source`, `sink` and a `notes` JSON string.
- The `notes` JSON holds `use_cases`, `reads`, `writes` and `flow_class`. Check P1 returns BLOCKED when any is missing.
- The words the user wrote about how to cut the system, quoted verbatim.
- Rulings the user stated in this conversation, quoted verbatim.
- The bundled schema copy `references/decomposition-plane.schema.json`, validated with `jsonschema`. Without `jsonschema` the schema check is a `GAP`.

## Output contract

`scripts/decomposition.py build` writes three files into a fresh folder, such as `plans/system-design/decomposition-<YYYYMMDD>/`.

- `decomposition-plane-v1.json` is the `module-3.decomposition-plane.v1` file.
- `decomposition-functions-v1.json` has one row per function with its use cases and flow ids. The FFBD skill reads it.
- `decomposition-plane.md` is the page the user reads. It reports both alignment scores and every open decision.

The schema file drops each function's use cases and flow ids. The second file closes that gap, so no one copies flow lists by hand.

`_phase_status` is `complete` only when the alignment score is at least 0.5 and the cut is approved. Otherwise it is `in_progress`.

The agent writes one input by judgment, the spec in `references/spec-format.md`. The script computes everything else from the flow file.

## Steps

### 1. Read the flows

Print every flow with its source, sink, use cases, reads and writes. Count the flows that pass through one process, such as `tenant-api`. Count the groups each outside system and each person would touch. These counts are the evidence for the plane.

### 2. Choose a plane

Choose one of the 13 planes in `references/spec-format.md`. Write the reason from the flow data, with numbers. Say what the plane you rejected would have given.

The reason is at least 20 words, because the plane is a choice the architect makes. A cut by agent that gives 15 groups against a limit of 9 is a rejected plane worth naming.

### 3. Cut

Cut the system into groups at level 1 and functions at level 2.

- Put at most 9 functions in a group. A group under 5 gets a merge flag on the page.
- Name each function with one verb and one object. Split a name that holds two jobs.
- Give each function one performer. Two performers need a split.
- Order the groups on the path and name the loop back. A group that serves every step stays off it.
- Give each function the use cases of its flows.

### 4. Assign every flow

Give every flow to exactly one function. A flow that runs from one function straight to another goes in `direct_flows`. The owner of a direct flow is one of its two ends.

The flow file may grow after the cut. `build` then stops on the unassigned flows. Assign them and build again.

### 5. Write the spec and build

Write the spec to `plans/system-design/decomposition-spec-<YYYYMMDD>.json`. Run `build`. It refuses a folder that already holds output. It writes nothing when P1 to P4 fail.

### 6. Read the scores

Build computes N1 to N4, both complexity formulas, the coupling scores and the interfaces between groups. It computes two plane rows from the flow file. The other ten rows are your judgment, so write each reason from the flow data.

Two alignment definitions exist. The schema method counts the share of the other 12 planes that line up. The method page counts the share of group interfaces that follow the path. The file stores the schema method value. The page reports both.

The essential complexity number is the user's call. Leave `essential_complexity` null. The file then holds the actual value, and the page lists the number as an open decision.

### 7. Validate

Run `check`. S1 validates the plane file against the pinned schema copy. Read every `FAIL` and every `GAP`. Say whether each one is real. Do not edit a number by hand to make a check pass.

### 8. Get approval

Show the user the page. Ask for approval of the cut in words. Put the quote in `cut_approval_quote` and set `cut_approved` to `true`. Build again into a fresh folder.

An "ok" or "go" said about something else is not approval. If the user approves and alignment is under 0.5, the status stays `in_progress`. Tell the user the cut needs work.

## Checks

`scripts/decomposition.py check` runs P1 to P14 and S1. Each line is `PASS`, `FAIL` with the items, or `GAP` with the reason. The rules and their sources are in `references/checks.md`.

The verdict is `PASS`, `ISSUES` or `BLOCKED`. The exit codes are 0, 1 and 2. `BLOCKED` means a flow or an id is broken, so later checks mean nothing.

```
python3 "<this skill's base directory>/scripts/decomposition.py" build --spec S.json --flows F.json --out DIR
python3 "<this skill's base directory>/scripts/decomposition.py" check --decomposition D.json --functions X.json --flows F.json
```

## Contract commands

`change` calls the script in the form of `skills/change/references/stage-contract.md`. The rules are in `references/checks.md`, under "Contract form".

```
python3 "<this skill's base directory>/scripts/decomposition.py" check --copy COPY --report REPORT.json --upstream data-flows=FLOWS_COPY
python3 "<this skill's base directory>/scripts/decomposition.py" apply --manifest M.json --cr CR-1 --records R.json --out-dir PLANS
python3 "<this skill's base directory>/scripts/decomposition.py" draw --copy COPY --out decomposition-<YYYYMMDDTHHMMSSZ>.openflow.json
```

Run these without `-I`. The `jsonschema` module of `python3` does not import under `-I`, and the command then exits 2. `check` runs the rules P1 to P14 and S1, and the G-1 rules `DEC.R01` to `DEC.R38`, which are in `references/checks.md` under "G-1 rules". `draw` needs Node only for the OpenFlowKit CLI path. With another viewer, add `--viewer <v>` to `draw`, then open the file it writes beside the `.openflow.json`.

## Worked example

The worked example in `skills/change/examples/parcel/` divides the Parcel delivery pilot into four function groups.

- Spec: `design/inputs/decomposition-spec-20260110.json`.
- Flow file: `design/data-flows-v1-2026-01-10.json`.

## Common mistakes

| Mistake | Fix |
|---|---|
| Treating the cut as approved because the user said "go" | Ask in words. Quote the answer in `cut_approval_quote`. |
| Storing the method page score in the schema field | Store the schema method score. Put the page score on the page only. |
| Writing an essential complexity estimate of your own | Leave it null. List it as the user's open decision. |
| Copying flow lists from the page into the FFBD spec | Read `decomposition-functions-v1.json`. |
| A function name with " or " passes because it reads well | Split it, or set `one_job_reason` and say why. |
| Letting a shared service own flows from many use cases | List those use cases on the function, or set `use_case_reason`. |
| Tuning a plane row until the score reaches 0.5 | Write each reason from the flow data. A low score is a finding. |
| Building into a folder that holds an earlier run | Use a fresh timestamped folder. `build` refuses otherwise. |
