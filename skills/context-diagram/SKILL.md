---
name: context-diagram
description: Use when asked for a context diagram, a system boundary, or what a product, service or agent system talks to, in any repo or design export.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.15.0"
---

# Context diagram

Before this stage, check that `plans/system-design/prd-settings.json` exists. If it is missing, ask the user two questions in chat: which viewer they want (`python3 scripts/onboard.py --help` lists them) and whether the project is `new` or `existing`. Then run `python3 scripts/onboard.py --viewer <answer> --mode <answer>`, adding `--custom-command "<command>"` for `custom`. An agent shell cannot answer a prompt, so never run `onboard.py` with no flags.

When this stage draws, it uses the viewer named in that settings file. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A context diagram shows what the system exchanges with the outside world. It shows nothing inside the system.

## Inputs, in this order

1. The user's own words in this conversation.
2. Design exports in the repo, such as the module 0 context diagram export, the scope summary export and the API spec.
3. Code: API routes, webhooks, SDK clients, `.env.example` keys and `.mcp.json`. Each client or key is an external.

## Output contract

Write `plans/system-design/use-case-model.json` with `system` and `externals`. The format is in `../../references/use-case-model.md`, relative to this skill's base directory. Then print this plain list to the user, and nothing more:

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

- Keep 8 to 20 externals. Each external has at least one interaction.
- Each interaction is one lowercase verb phrase, such as `books an appointment` or `returns payment status`. A comma list of nouns breaks this rule. Split it into one interaction per verb.
- Write interactions at the level of a goal, not a screen or a field. Keep 1 to 3 per external, each at most 60 characters. "Configures the storefront" covers the logo, the bio and the slug.
- Write a two-way exchange as two interactions, one `in` and one `out`. Never use one two-way arrow.
- Split a generic external by type. "Users" becomes Doctor, Patient and Admin. "APIs" becomes Stripe, Twilio and the LLM provider.
- An external with no interface in this version stays off the diagram. List it under "Not on the diagram" with its source.
- Include regulators and standards when the repo names them, such as HIPAA or Cal/OSHA.

## What the drawing looks like

`model-to-ofk.py ... context` draws this layout. Do not redraw it by hand in another shape.

- A frame labelled `THE SYSTEM` holds one box in the center, named for the system.
- Externals sit in two columns of equal size, left and right of the frame, one box each.
- Every name is uppercase. Every box is a square rectangle with a white fill and black text and outline.
- Each external has at most one arrow in and one arrow out. Several interactions in one direction share that arrow, joined with `;`.
- Every box has a pinned position. Every arrow leaves and enters a named port on the side that faces its other end.
- No two boxes overlap and none leaves its frame. `skills/change/scripts/diagram_geometry.py` checks this.

## Check, then draw only if asked

Run `python3 "<this skill's base directory>/../../scripts/model-to-ofk.py" plans/system-design/use-case-model.json check`. Fix every line it prints.

Draw only when the user asks. This is the OpenFlowKit path. Call `whoami` first. When it is paired, draw on the open canvas. When it is not, use file mode and tell the user. Generate the view with `model-to-ofk.py ... context --out plans/system-design/dsl`. Pass the file to `create_diagram`, call `screenshot`, read the frame, then `openflow_save` to `plans/system-design/context-<YYYYMMDD>.openflow.json`.

With another viewer, run `model-to-ofk.py ... context --viewer <v> --out-dir plans/system-design`, then open the file it writes.

## Common mistakes

| Mistake | Fix |
|---|---|
| Labels such as "application, credentials, storefront" | One verb phrase per interaction |
| One `<-->` arrow per partner | Two interactions, in and out |
| Internal parts as externals (database, queue, worker) | Those are inside the system. Leave them off. |
| Drawing before the list is agreed | Print the list, then wait |


## In a change

This stage's owning script is `scripts/context_diagram.py`. The contract is `../change/references/stage-contract.md`.

- The canvas is the source. Draw the change on a new canvas and save it under a new timestamped name.
- Each context record carries `canvas`: the saved path, the page ID, and the frame plus the node or edge ID.
- `context_diagram.py apply` refuses a record whose canvas, page, node or edge is not drawn. `context_diagram.py check` reads every canvas the records name.
