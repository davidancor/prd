---
name: use-case-qa
description: Use when asked to QA, review, audit or check the coverage of a context diagram, actors, use cases, or include and extend relationships, before they feed a PRD, a design export or a regeneration.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Use-case QA

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

This skill checks the disjoint stage 1 and stage 2 JSON models in `plans/system-design/context-model.json` (`prd.context-model.v1`) and `plans/system-design/use-case-model.json` (`prd.use-case-model.v1`), their generated drawings, and the repo they came from. During QA it reads only and changes nothing except its own report.

All `plans/` paths are relative to the target repo root, the folder that holds `plans/system-design/`. If the user names another folder, use that one. Model `source` paths are relative to the same root unless the user names a different source root.

## Inputs

- `plans/system-design/context-model.json` and `plans/system-design/use-case-model.json`, plus any generated `.openflow.json` or `.dsl` drawings under `plans/system-design/`.
- The sources the models cite: design exports, user stories, routes and code.
- Any rulings the user stated in this conversation, quoted verbatim.

## Reading a `source` entry

A `source` value carries provenance (`path:line`, doc path, or user quote with date), while optional origin classes live in `derivation`. Open every `path:line` part. An entry with no path is ungrounded unless its status is `no-code`. A cell that cites several files counts as one entry, and every file in it gets opened.

## Status values

Use the definitions in `<this skill's base directory>/../../references/use-case-model.md`. A test file or spec counts as a doc.

- `built`: code or a running process exists. Check 5 opens it.
- `proposed`: a doc names it, but no code exists.
- `no-code`: nothing exists, not even a doc. Check that its note names the gap it closes.

## Checks, in order

1. **Scripts.** Run both the model check and the stage contract check:

```bash
python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json check
python3 "<this skill's base directory>/scripts/use_cases.py" check --copy plans/system-design/use-case-model.json --report plans/system-design/report.json --upstream context-diagram=plans/system-design/context-model.json [--drawing <drawing.openflow.json>]
```

Each non-`ok` line from `model-to-ofk.py` and each failing rule in the `use_cases.py` report is a finding. Passing `--drawing` runs visual rules `UC.R42` and `UC.R43`; omitting `--drawing` reports them `not_run`.

2. **Coverage.** Every source use case or user story maps to one model use case. Find user stories in the files the model cites, then search the whole source root for test titles and acceptance criteria. Every human or organization in `context-model.json` that starts a goal appears as an actor with `external_id` linked to `externals[].id`. External systems that only send events or replies stay externals, not actors. Every actor links to `context-model.json` via `external_id` or is internal to the system.
3. **Conflicts.** Two actors that own the same outcome, such as both approver and agent publishing one post. An actor with no goal of its own. Two context diagrams that disagree. `context-model.json`'s `externals` and `interactions` are the stage 1 source, so compare them with every text context diagram in the source root, such as `.md`, `.mmd` or `.json`. List binary copies such as `.pptx` under "Not checked". When the model and a source disagree, report both and quote both. Do not pick a winner. The user rules.
4. **Grounding.** Spot-check at least 10 `source` entries of any kind. Take every High candidate first, then one per actor, then fill from extends. Open each file at the cited line and confirm it says what the model claims.
5. **Status.** Spot-check each `built` item in code. A `built` item with no code is a finding. If the source root holds no application code, check that no item is `built`, and say so under "Not checked".
6. **Include versus extend.** An include that runs only sometimes is an extend. An extend with no named condition is wrong. An earlier, separately scheduled job drawn as an include is a precondition. An extend that starts after its base use case has finished is a separate use case, not an extend. Confirm `I*` and `E*` IDs are never used where a base use-case citation is required.
7. **Sweeps.** For each base use case, list one realistic operating condition and one realistic user condition the model misses, if any.
8. **Drawings.** Every generated `.openflow.json` scene has a `source_sha256` matching `copy_sha256` of `use-case-model.json` and matches the model with no extra or missing actors, use cases, or arrows. If no drawings exist, list check 8 under "Not checked".

## Severity

- **High**: an outcome has two owners or no owner, or a core actor goal is missing. A PRD built on it would be wrong.
- **Medium**: a missing producer, a contradiction between conditions, or a citation that does not support its claim.
- **Medium** also covers an extend that hides a whole actor goal.
- **Low**: wording, a sweep gap, a single missing extend, or a misclassified extend that hides no goal.

## Output contract

Write `plans/qa-use-cases-<YYYY-MM-DD-HHMM>.md`:

```
# Use-case QA, <date>
Verdict: <one sentence>
Script: <output of check 1>
Grounding checked: <the source entries opened, and how many matched>
## High | ## Medium | ## Low
<n>. <claim>. Evidence: <file:line or frame name>. Fix: <one sentence>.
## Sweeps
<n>. <use case>: <missed operating condition or "none">, <missed user condition or "none">. Fix: <one sentence>.
## Rulings needed
- <question only the user can decide, with the options found>
## Not checked
- <what, and why>
```

In chat, print the report path, the verdict, the counts per severity, and the rulings needed. Print nothing else.

## Greenfield vs in a change

This stage's owning script is `<this skill's base directory>/scripts/use_cases.py`. `use-case-brainstorm`, `use-case-relationships` and `use-case-swarm` use it too. The contract is `../change/references/stage-contract.md`.

### Greenfield (no change manifest)

- QA itself is read-only. Once the user rules on findings, apply fixes directly to `plans/system-design/use-case-model.json` (and `context-model.json` if stage 1 changed), then re-run `use_cases.py check` and (when drawing) `use_cases.py draw`:

```bash
python3 "<this skill's base directory>/scripts/use_cases.py" draw --copy plans/system-design/use-case-model.json --out plans/system-design/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/scripts/use_cases.py" check --copy plans/system-design/use-case-model.json --report plans/system-design/report.json --upstream context-diagram=plans/system-design/context-model.json --drawing plans/system-design/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

### In a change (manifest exists)

- `use-case-model.json` is the source of truth. Never edit the baseline file in place and never add a `canvas` field to records.
- Apply changes as records (`ACT.<id>`, `uc-<nn>`, `I*`, `E*`, `FACT.<slug>`) through the stage contract:

```bash
python3 "<this skill's base directory>/scripts/use_cases.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/../change/scripts/merge.py" --manifest <manifest> --stage use-cases --cr <CR-id> --out-dir <scratch>
python3 "<this skill's base directory>/scripts/use_cases.py" draw --copy <merged-copy> --out <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/scripts/use_cases.py" check --copy <merged-copy> --report <scratch>/report.json --upstream context-diagram=<context-copy> --drawing <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

- `draw` stamps `source_sha256` from `stage_contract.copy_sha256(copy)` onto the `.openflow.json` scene (and writes the native viewer file beside it when `--viewer` is set to another viewer). During `seed.py` and `fold.py`, `Gate.measure` binds the copy-matched drawing automatically so `UC.R42` and `UC.R43` run whenever a drawing exists and report `not_run` cleanly under `--no-draw`.

## Common mistakes

| Mistake | Fix |
|---|---|
| Fixing the model during QA | Report the finding. The user rules first. |
| Trusting a cited line without opening it | Open it. Quote it in the evidence. |
| A finding with no fix | Every finding ends with one fix sentence |
| Choosing between two disagreeing sources | Quote both, add a ruling |
| Treating a canvas file as the source of truth | Validate and update `use-case-model.json`, then redraw |
