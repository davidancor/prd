---
name: use-case-qa
description: Use when asked to QA, review, audit or check the coverage of a context diagram, actors, use cases, or include and extend relationships, before they feed a PRD, a design export or a regeneration.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.14.0"
---

# Use-case QA

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

This skill checks the model in `plans/system-design/use-case-model.json`, its drawings, and the repo it came from. It reads only. It changes nothing except its own report.

All `plans/` paths are relative to the target repo root, the folder that holds `plans/system-design/`. If the user names another folder, use that one. Model `source` paths are relative to the same root unless the user names a different source root.

## Inputs

- The model file, and every `.openflow.json` or `.dsl` file under `plans/system-design/`.
- The sources the model cites: design exports, user stories, routes and code.
- Any rulings the user stated in this conversation, quoted verbatim.

## Reading a `source` entry

A `source` value can mix ids, notes and paths, such as `uc-01, sys-design/x.md:386` or `proposed, closes the missing producer for 8`. Open only the `path:line` parts. Ids and notes are labels. An entry with no path is ungrounded unless its status is `no-code`. A cell that cites several files counts as one entry, and every file in it gets opened.

## Status values

Use the definitions in `<this skill's base directory>/../../references/use-case-model.md`. A test file or spec counts as a doc.

- `built`: code or a running process exists. Check 5 opens it.
- `proposed`: a doc names it, but no code exists.
- `no-code`: nothing exists, not even a doc. Check that its note names the gap it closes.

## Checks, in order

1. **Script.** Run `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json check`. Each line it prints other than `ok` is a finding. `ok` means check 1 has no findings.
2. **Coverage.** Every source use case or user story maps to one model use case. Find user stories in the files the model cites, then search the whole source root for test titles and acceptance criteria. Every human or organization on the context diagram that starts a goal appears as an actor. External systems that only send events or replies stay externals, not actors. Every actor appears on the context diagram or is internal to the system.
3. **Conflicts.** Two actors that own the same outcome, such as both approver and agent publishing one post. An actor with no goal of its own. Two context diagrams that disagree. The model's `externals` list is its context diagram, so compare it with every text context diagram in the source root, such as `.md`, `.mmd` or `.json`. List binary copies such as `.pptx` under "Not checked". When the model and a source disagree, report both and quote both. Do not pick a winner. The user rules.
4. **Grounding.** Spot-check at least 10 `source` entries of any kind. Take every High candidate first, then one per actor, then fill from extends. Open each file at the cited line and confirm it says what the model claims.
5. **Status.** Spot-check each `built` item in code. A `built` item with no code is a finding. If the source root holds no application code, check that no item is `built`, and say so under "Not checked".
6. **Include versus extend.** An include that runs only sometimes is an extend. An extend with no named condition is wrong. An earlier, separately scheduled job drawn as an include is a precondition. An extend that starts after its base use case has finished is a separate use case, not an extend.
7. **Sweeps.** For each base use case, list one realistic operating condition and one realistic user condition the model misses, if any.
8. **Drawings.** Every frame matches the model. No frame shows a use case, actor or arrow the model lacks. If no drawings exist, list check 8 under "Not checked".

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

## Common mistakes

| Mistake | Fix |
|---|---|
| Fixing the model during QA | Report the finding. The user rules first. |
| Trusting a cited line without opening it | Open it. Quote it in the evidence. |
| A finding with no fix | Every finding ends with one fix sentence |
| Choosing between two disagreeing sources | Quote both, add a ruling |

## In a change

This stage's owning script is `scripts/use_cases.py`. `use-case-brainstorm`, `use-case-relationships` and `use-case-swarm` use it too. The contract is `../change/references/stage-contract.md`.

- OpenFlowKit path: the frames are the use case source. Draw the new use cases on a canvas. Save it to disk under a new timestamped name.
- OpenFlowKit file mode has no add-page tool. Put the change frames on page 1 of the new canvas and name each frame after its use case.
- With another viewer, run `model-to-ofk.py ... --viewer <v> --out-dir <dir>` for the model views, then open the file it writes.
- Each use case record carries `canvas`: the saved path, the page ID, and the frame and node IDs.
- `use_cases.py apply` refuses a record whose canvas, page or node is not drawn. `use_cases.py check` reads every canvas the records name. No canvas is merged.
