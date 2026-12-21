---
name: use-case-brainstorm
description: Use when asked for stakeholders, actors, use cases, or who uses a system and what each one does with it, in any repo or design export.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.15.0"
---

# Use-case brainstorm

Before this stage, check that `plans/system-design/prd-settings.json` exists. If it is missing, ask the user two questions in chat: which viewer they want (`python3 scripts/onboard.py --help` lists them) and whether the project is `new` or `existing`. Then run `python3 scripts/onboard.py --viewer <answer> --mode <answer>`, adding `--custom-command "<command>"` for `custom`. An agent shell cannot answer a prompt, so never run `onboard.py` with no flags.

When this stage draws, it uses the viewer named in that settings file. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A use case is one goal an actor reaches through the system, written as "Actor verbs the system". This skill finds the actors and their use cases, and proves that every precondition has a producer.

## Inputs

Read the context diagram in `plans/system-design/use-case-model.json` if it exists. Run `context-diagram` first if it does not. Then read the repo's existing use cases, user stories, FFBD and routes, and the user's words.

## Output contract

Add `actors`, `use_cases` and `external_facts` to the model file. The format is in `../../references/use-case-model.md`, relative to this skill's base directory. Then print this plain list, and nothing more:

```
<Actor> (<human | agent | external system>)
1. <Actor> <verbs> <object>.          [source]
2. <Actor> <verbs> <object>.          [proposed, source]
...

Missing producers found: <n>
- <use case id>: needs "<precondition>". Added <id>, or "none needed: external fact".
Ideas, not added:
- <idea>, <source>
Proposed, no source: <ids, or "none">
```

Number the use cases 1 to N across all actors. Keep the repo's own ids in `source`, such as `uc-07`.

## Rules

- **Actors are who acts:** people, agents and external systems. An architecture layer is never an actor. Persistence, interface, compute and database are layers.
- **Split a role by what it does.** "Admin" becomes Platform Admin and Compliance Officer when their goals differ.
- **Precondition check.** Every precondition must equal some use case's postcondition, or be an external fact. If neither holds, add the producing use case and say so. "Knowledge assets ingested" with no upload use case is the classic gap. Copy the producer's postcondition text into the precondition word for word, so `check` can match them.
- **A proposal with a source** gets `status: proposed` and its `source`. It still counts as a proposal in the list.
- **Cycle lens.** If the product runs in periods, such as campaigns, sprints or 30-day plans, check for five things: goal setting, planning, the parallel work loops, approval, and period review.
- **Proposals stay few.** Add a proposed use case only to close a missing producer, or when the user asks to widen scope. List any other idea under "Ideas, not added".
- **One use case, one goal.** "Cancel or reschedule" is two use cases.

## Check, then draw only if asked

Run `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json check`. It fails an actor with no use case, an unknown actor, and a precondition with no producer. Fix every line.

Draw only when asked: the `actors` view, then the OpenFlowKit steps of `context-diagram`: `whoami`, `create_diagram`, `screenshot` and `openflow_save`. With another viewer, run `model-to-ofk.py ... actors --viewer <v> --out-dir plans/system-design`, then open the file it writes.

## Common mistakes

| Mistake | Fix |
|---|---|
| 5,000 words of graded tables | The plain list above. Evidence goes in `source`. |
| 30 or more new use cases at once | Only missing producers. Put the rest under "Ideas, not added". |
| An actor who only relays work between other actors | Give the relay to the system. Keep the actor for the goal they own. |
