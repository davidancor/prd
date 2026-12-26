---
name: use-case-relationships
description: Use when asked for include or extend use cases, sub use cases, special conditions, edge cases or exception paths on an existing set of use cases.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Include and extend

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

- **Include.** The base use case ALWAYS runs this sub use case. Delivering a parcel includes scanning it. The arrow goes from the base to the included use case.
- **Extend.** This use case runs only under a named condition, and changes how the base runs. Leaving the parcel at a pickup point when nobody is home extends delivering it. The arrow goes from the extension to the base.

Three things are neither:
- A sub use case that runs on its own schedule before the base is a precondition. Check it with `use-case-brainstorm`.
- An event after the base finishes, such as a cancellation, a no-show or an erasure request, has its own trigger and goal. It is a separate use case. List it under "New use cases, not extends".
- An outcome already in the base's `post`, such as "approved or rejected", is the base's normal end. It is not an extend.

## Inputs

The use cases in `plans/system-design/use-case-model.json` (`prd.use-case-model.v1`). Run `use-case-brainstorm` first if they are missing. Read `plans/system-design/context-model.json` when checking external failure conditions.

## Includes

Find each step that two or more use cases always share, such as get approval, pass the gate, resolve identity or measure results. Write one include (`I1`, `I2`, ...) per step with `included_by` listing every base use case ID (such as `"uc-01"`, `"uc-03"`). A step that every use case of one kind runs, such as recording the action in the audit log, gets `included_by: ["*"]` and a `scope`.

## Extends: run both sweeps for every base use case

**Operating conditions**, the system or its environment:
- An external is down, slow or rate-limited: payment, video, LLM, email, a scraper or an API.
- A quota, budget or cap is reached.
- Data is missing, stale, insufficient or conflicting.
- A timeout, retry exhaustion or partial failure.
- A permission, lease or credential expires.
- Regulation applies, such as health, finance or minors, or the rules change.

**User conditions**, a person's state or choice:
- They reject, cancel, change their mind or change priorities.
- They are absent, late, unreachable or a no-show.
- They withdraw consent or ask for deletion.
- They are new, with no history, or they are a power user.
- They make an error, or act in bad faith.

Keep a condition only if a stakeholder would plan for it: it changes the path to the goal, its cost, its risk or who acts. Leave out form validation and generic error messages, such as a wrong file type or a taken slug. Give each include and extend a `source`, or set `status: "proposed"`. `check` fails one that has neither. Name what changes in `behavior`, and set `kind` to `"operating"` or `"user"`.

Aim for 1 to 3 extends (`E1`, `E2`, ...) per base use case. A condition that guards many bases, such as "account suspended", is one extend listing all of them in `extends`. Relationship IDs (`I*` and `E*`) never satisfy a downstream base use-case citation.

## Output contract

Update `includes` (`I*`) and `extends` (`E*`) in `plans/system-design/use-case-model.json` (format in `../../references/use-case-model.md`, relative to this skill's base directory). Then print:

```
INCLUDE
I1. <sub use case>. Included by <ids>.
EXTEND, operating conditions
E1. <condition>. Extends <ids>. <what changes>.
EXTEND, user conditions
E9. ...
New use cases, not extends: <idea, source>, or "none"
```

Mark a proposed item with "Proposed." at the end of its line.

## Greenfield vs in a change

Check whether `plans/` holds an active `change-links-<project>-*.json` manifest and open change request before writing.

### Greenfield (no change manifest)

Update `includes` and `extends` directly in `plans/system-design/use-case-model.json`, then check:

```bash
python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json check
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" check --copy plans/system-design/use-case-model.json --report plans/system-design/report.json --upstream context-diagram=plans/system-design/context-model.json
```

Draw only when asked. Use `use_cases.py draw` for the contract scene, or `model-to-ofk.py` for the clustered `include` and `extend` views (one box per include and one box per base so arrows never cross between boxes):

```bash
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" draw --copy plans/system-design/use-case-model.json --out plans/system-design/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json include --out plans/system-design/dsl
python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json extend --out plans/system-design/dsl
```

With another viewer, add `--viewer <v> --out-dir plans/system-design` to `model-to-ofk.py` or `--viewer <v>` to `use_cases.py draw`. Screenshot every frame before reporting.

### In a change (manifest exists)

Stage 2's owning script is `<this skill's base directory>/../use-case-qa/scripts/use_cases.py`. The contract is `../change/references/stage-contract.md`.

- Never edit baseline `use-case-model.json` in place and never add a `canvas` field to records.
- Write `I*` (`include`) and `E*` (`extend`) records, then run:

```bash
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/../change/scripts/merge.py" --manifest <manifest> --stage use-cases --cr <CR-id> --out-dir <scratch>
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" draw --copy <merged-copy> --out <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/../use-case-qa/scripts/use_cases.py" check --copy <merged-copy> --report <scratch>/report.json --upstream context-diagram=<context-copy> --drawing <plans>/use-cases-<YYYYMMDDTHHMMSSZ>.openflow.json
```

## Common mistakes

| Mistake | Fix |
|---|---|
| Extends taken only from the docs' business paths | Run both sweeps on every base |
| An include that runs only sometimes | It is an extend |
| Field validation drawn as extends | Leave it out. It belongs to the screen spec. |
| A separate earlier job drawn as an include | It is a precondition with its own use case |
| All arrows on one canvas | Use the clustered views from `model-to-ofk.py` |
