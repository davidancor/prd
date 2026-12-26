---
name: context-diagram
description: Use when asked for a context diagram, a system boundary, or what a product, service or agent system talks to, in any repo or design export.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Context diagram

Before this stage, check that `plans/system-design/prd-settings.json` exists. If it is missing, ask the user two questions in chat: which viewer they want (`python3 "<this skill's base directory>/../../scripts/onboard.py" --help` lists them) and whether the project is `new` or `existing`. Then run `python3 "<this skill's base directory>/../../scripts/onboard.py" --viewer <answer> --mode <answer>`, adding `--custom-command "<command>"` for `custom`. An agent shell cannot answer a prompt, so never run `onboard.py` with no flags.

When this stage draws, it uses the viewer named in that settings file. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A context diagram shows what the system exchanges with the outside world. It shows nothing inside the system. `plans/system-design/context-model.json` (`prd.context-model.v1`) is the authoritative source of truth for stage 1; every drawing is a generated view of that JSON.

## Inputs, in this order

1. The user's own words in this conversation.
2. Design exports in the repo, such as the module 0 context diagram export, the scope summary export and the API spec.
3. Code: API routes, webhooks, SDK clients, `.env.example` keys and `.mcp.json`. Each client or key is an external.

## Output contract

Write `plans/system-design/context-model.json` under `"schema": "prd.context-model.v1"` with `system`, `externals`, and top-level `interactions` (`IFX.<ext>.<n>`). The format is in `../../references/use-case-model.md`, relative to this skill's base directory. Then print this plain list to the user, and nothing more:

```
THE SYSTEM: <name>
1. <External> (<kind>)
   -> sends <thing>            (in, toward the system)
   <- receives <thing>         (out, from the system)
   source: <file:line or "user, <date>">
...
Not on the diagram: <name, why, source>, or "none"
Proposed, no source: <names, or "none">
```

## Rules

- Keep 6 to 20 externals (`CTX.R19`). Each external has at least one interaction in `interactions` linked by `external_id`.
- Give each external a bare kebab-case `id` (such as `"sender"` or `"pickup-point"`), `name`, `kind` (`person`, `system`, `organization`, `regulator`, or `data`), and `source`.
- Put every interaction in the top-level `interactions` array with `"id": "IFX.<ext>.<n>"`, `"external_id": "<ext>"`, `"label"`, and `"dir"` (`in`, `out`, or `inout`).
- Each interaction label is one lowercase verb phrase, such as `books an appointment` or `returns payment status`. A comma list of nouns breaks this rule. Split it into one interaction per verb.
- Write interactions at the level of a goal, not a screen or a field. Keep 1 to 3 per external, each at most 60 characters. "Configures the storefront" covers the logo, the bio and the slug.
- Write a two-way exchange as two interactions, one `in` and one `out`. Avoid one two-way arrow unless the interface is inherently symmetric.
- Split a generic external by type. "Users" becomes Doctor, Patient and Admin. "APIs" becomes Stripe, Twilio and the LLM provider.
- An external with no interface in this version stays off the diagram. List it under "Not on the diagram" with its source.
- Include regulators and standards when the repo names them, such as HIPAA or Cal/OSHA.

## What the drawing looks like

`context_diagram.py draw` (and `model-to-ofk.py ... context`) draws this layout from `context-model.json`. Do not redraw it by hand in another shape.

- A frame labelled `THE SYSTEM` holds one box in the center, named for the system.
- Externals sit in two columns of equal size, left and right of the frame, one box each.
- Every name is uppercase. Every box is a square rectangle with a white fill and black text and outline.
- Each external has at most one arrow in and one arrow out. Several interactions in one direction share that arrow, joined with `;`.
- Every box has a pinned position. Every arrow leaves and enters a named port on the side that faces its other end.
- No two boxes overlap and none leaves its frame. `<this skill's base directory>/../change/scripts/diagram_geometry.py` checks this.

## Greenfield vs in a change

Check whether `plans/` holds an active `change-links-<project>-*.json` manifest and open change request before writing.

### Greenfield (no change manifest)

Write or update `plans/system-design/context-model.json` directly, then run the checks:

```bash
python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/context-model.json check
python3 "<this skill's base directory>/scripts/context_diagram.py" check --copy plans/system-design/context-model.json --report plans/system-design/report.json
```

Fix every failure before drawing. Draw only when asked:

```bash
python3 "<this skill's base directory>/scripts/context_diagram.py" draw --copy plans/system-design/context-model.json --out plans/system-design/context-diagram-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/scripts/context_diagram.py" check --copy plans/system-design/context-model.json --report plans/system-design/report.json --drawing plans/system-design/context-diagram-<YYYYMMDDTHHMMSSZ>.openflow.json
```

With another viewer, pass `--viewer <v>` to `context_diagram.py draw` (or run `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/context-model.json context --viewer <v> --out-dir plans/system-design`), then open the viewer file it writes beside the `.openflow.json`. For live OpenFlowKit editing, call `whoami`, export DSL via `model-to-ofk.py ... context --out plans/system-design/dsl`, pass it to `create_diagram`, inspect `screenshot`, and save under a timestamped `.openflow.json` name.

### In a change (manifest exists)

This stage's owning script is `<this skill's base directory>/scripts/context_diagram.py`. The contract is `../change/references/stage-contract.md`.

- `context-model.json` is the source of truth. Never edit the baseline file in place and never add a `canvas` field to records.
- Write change records using IDs `SYS` (for `system`), `CTX.<id>` (for `externals`), and `IFX.<ext>.<n>` (for `interactions`), then run the contract commands in order:

```bash
python3 "<this skill's base directory>/scripts/context_diagram.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/../change/scripts/merge.py" --manifest <manifest> --stage context-diagram --cr <CR-id> --out-dir <scratch>
python3 "<this skill's base directory>/scripts/context_diagram.py" draw --copy <merged-copy> --out <plans>/context-diagram-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/scripts/context_diagram.py" check --copy <merged-copy> --report <scratch>/report.json --drawing <plans>/context-diagram-<YYYYMMDDTHHMMSSZ>.openflow.json
```

- `draw` stamps `source_sha256` from `stage_contract.copy_sha256(copy)` onto the `.openflow.json` scene. During `seed.py` and `fold.py`, `Gate.measure` resolves the copy-matched drawing automatically and passes `--drawing` so visual rules (`CTX.R15`, `CTX.R16`, `CTX.R21`, `CTX.R22`, `CTX.R26`) run whenever a drawing exists and report `not_run` cleanly under `--no-draw`.

## Common mistakes

| Mistake | Fix |
|---|---|
| Labels such as "application, credentials, storefront" | One verb phrase per interaction |
| One `<-->` arrow per partner | Two interactions, `in` and `out` |
| Internal parts as externals (database, queue, worker) | Those are inside the system. Leave them off. |
| Editing a drawing instead of `context-model.json` | Update the JSON (or apply a change delta), then redraw |
| Drawing before the list is agreed | Print the list, then wait |
