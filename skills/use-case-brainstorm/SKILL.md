---
name: use-case-brainstorm
description: Use when asked for stakeholders, actors, use cases, or who uses a system and what each one does with it, in any repo or design export.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Use-case brainstorm

Before this stage, check that `plans/system-design/prd-settings.json` exists. If it is missing, ask the user two questions in chat: which viewer they want (`python3 "<this skill's base directory>/../../scripts/onboard.py" --help` lists them) and whether the project is `new` or `existing`. Then run `python3 "<this skill's base directory>/../../scripts/onboard.py" --viewer <answer> --mode <answer>`, adding `--custom-command "<command>"` for `custom`. An agent shell cannot answer a prompt, so never run `onboard.py` with no flags.

When this stage draws, it uses the viewer named in that settings file. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A use case is one goal an actor reaches through the system, written as "Actor verbs the system". This skill finds the actors and their use cases, writes `plans/system-design/use-case-model.json` (`prd.use-case-model.v1`), and proves that every precondition has a producer.

## Inputs

Read stage 1's `plans/system-design/context-model.json` (`prd.context-model.v1`) first. Run `context-diagram` first if it does not exist. Read existing `plans/system-design/use-case-model.json` if present, then read the repo's existing use cases, user stories, FFBD and routes, and the user's words.

## Output contract

Write or update `plans/system-design/use-case-model.json` under `"schema": "prd.use-case-model.v1"` with `actors`, `use_cases`, and keyed `external_facts` (`FACT.<slug>`). Link each actor that corresponds to a stage 1 external with `"external_id"` matching `context-model.json`'s `externals[].id`. The format is in `../../references/use-case-model.md`, relative to this skill's base directory. Then print this plain list, and nothing more:

```
<Actor> (<human | agent | external system>)
uc-01. <Actor> <verbs> <object>.          [source]
uc-02. <Actor> <verbs> <object>.          [proposed, source]
...

Missing producers found: <n>
- <use case id>: needs "<precondition>". Added <id>, or "none needed: external fact".
Ideas, not added:
- <idea>, <source>
Proposed, no source: <ids, or "none">
```

Assign canonical base IDs `uc-01`, `uc-02`, ... across all actors. Put provenance strictly in `source` (`file:line`, doc path, or user quote with date); put optional origin classes (`context_diagram_derived`, `stakeholder_request`, `internal`, `delving`) in `derivation`.

## Rules

- **Actors are who acts:** people, agents and external systems. An architecture layer is never an actor. Persistence, interface, compute and database are layers.
- **Link externals explicitly.** Set `external_id` on every actor that maps to an external in `plans/system-design/context-model.json`, so stage 2 checks `UC.R44` and `UC.R45` resolve actor coverage without fragile name guessing.
- **Split a role by what it does.** "Admin" becomes Platform Admin and Compliance Officer when their goals differ.
- **Precondition check.** Store `pre` and `post` as string arrays. Every `pre` string must equal some use case's `post` string or an `external_facts[].text` value (ignoring case). If neither holds, add the producing use case and say so. Copy the producer's postcondition text into the precondition word for word so `check` matches them.
- **Keyed external facts.** Write each external fact as `{"id": "FACT.<slug>", "text": "...", "source": "..."}` so `merge.py` can address it in changes.
- **A proposal with a source** gets `status: "proposed"` and its `source`. It still counts as a proposal in the list.
- **Cycle lens.** If the product runs in periods, such as campaigns, sprints or 30-day plans, check for five things: goal setting, planning, the parallel work loops, approval, and period review.
- **Proposals stay few.** Add a proposed use case only to close a missing producer, or when the user asks to widen scope. List any other idea under "Ideas, not added".
- **One use case, one goal.** "Cancel or reschedule" is two use cases.

## Greenfield vs in a change

Check whether `plans/` holds an active `change-links-<project>-*.json` manifest and open change request before writing.

### Greenfield (no change manifest)

Write or update `plans/system-design/use-case-model.json` directly, then run the checks:

```bash
python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json check
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" check --copy plans/system-design/use-case-model.json --report plans/system-design/report.json --upstream context-diagram=plans/system-design/context-model.json
```

It fails an actor with no use case, an unknown actor, an unlinked external, and a precondition with no producer. Fix every line.

Draw only when asked:

```bash
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" draw --copy plans/system-design/use-case-model.json --out plans/system-design/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

With another viewer, pass `--viewer <v>` to `use_cases.py draw` (or run `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json actors --viewer <v> --out-dir plans/system-design`), then open the viewer file it writes beside the `.openflow.json`.

### In a change (manifest exists)

Stage 2's owning script is `<this skill's base directory>/../use-case-qa/scripts/use_cases.py`. The contract is `../change/references/stage-contract.md`.

- `use-case-model.json` is the source of truth. Never edit the baseline file in place and never add a `canvas` field to records.
- Write change records using IDs `ACT.<id>` (for `actors`), `uc-<nn>` (for `use_cases`), and `FACT.<slug>` (for `external_facts`), then run:

```bash
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/../change/scripts/merge.py" --manifest <manifest> --stage use-cases --cr <CR-id> --out-dir <scratch>
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" draw --copy <merged-copy> --out <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" check --copy <merged-copy> --report <scratch>/report.json --upstream context-diagram=<context-copy> --drawing <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

## Common mistakes

| Mistake | Fix |
|---|---|
| 5,000 words of graded tables | The plain list above. Evidence goes in `source`. |
| 30 or more new use cases at once | Only missing producers. Put the rest under "Ideas, not added". |
| An actor who only relays work between other actors | Give the relay to the system. Keep the actor for the goal they own. |
| Omitting `external_id` on an actor drawn from `context-model.json` | Set `external_id` to match `externals[].id` |
