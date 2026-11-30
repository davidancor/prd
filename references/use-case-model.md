# The use-case model file

Every `prd` skill reads and writes one file in the target repo: `plans/system-design/use-case-model.json`. Create the folder if it is missing. A skill adds its own keys and leaves the other keys as they are.

```json
{
  "system": { "name": "Parcel service", "source": "pilot-brief-2026-01-05.md:3" },
  "externals": [
    { "id": "carrier", "name": "Partner carrier", "kind": "system",
      "interactions": [ { "label": "sends tracking events", "dir": "in" },
                        { "label": "books long-haul pickups", "dir": "out" } ],
      "source": "docs/carrier-api.md:40" }
  ],
  "actors": [
    { "id": "sender", "name": "Business sender", "kind": "human", "status": "built",
      "source": "pilot-brief-2026-01-05.md:12" }
  ],
  "use_cases": [
    { "id": "1", "actor": "sender", "goal": "hands over a parcel for delivery",
      "pre": [], "post": ["The parcel is labelled"],
      "source": "the owner, 2026-01-05", "status": "built" }
  ],
  "external_facts": [ "The recipient address exists" ],
  "includes": [
    { "id": "I1", "name": "Look up the address", "included_by": ["1", "3"], "source": "..." },
    { "id": "I6", "name": "Log the parcel event", "included_by": ["*"], "scope": "every parcel handover" }
  ],
  "extends": [
    { "id": "E1", "condition": "The address check fails", "extends": ["1"],
      "behavior": "Shows which part of the address failed and asks for a fix", "kind": "operating", "source": "..." }
  ]
}
```

## Field rules

- `kind` on an external: `person`, `system`, `organization`, `regulator` or `data`.
- `dir` on an interaction: `in` means toward the system, `out` means from it. Write the label lowercase, as a verb phrase.
- `kind` on an actor: `human`, `agent` or `external-system`. An architecture layer such as persistence, interface or compute is never an actor.
- `status`: `built` when code or a running process exists, `proposed` when a doc names it with no code, `no-code` when nothing exists.
- `source`: a `file:line`, a doc path, or the user's words with a date. An item with no source is a proposal. Say so in the list. A proposal with a source sets `status: proposed` and keeps its source.
- `pre` and `post`: short sentences. Every `pre` must equal some use case's `post` word for word, or appear in `external_facts`. `check` compares them ignoring case only.
- `included_by: ["*"]` marks an include that every use case in `scope` runs. The drawing lists it once and draws no arrows for it.
- `kind` on an extend: `operating` for a system or environment condition, `user` for a person's condition or choice.

## Check and draw

```bash
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/use-case-model.json check
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/use-case-model.json actors --out plans/system-design/dsl
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/use-case-model.json actors --viewer <v> --out-dir plans/system-design
```

`<plugin>` is the folder that holds this file's parent. The views are `context`, `actors`, `include` and `extend`. A view over 40 nodes splits into parts. To open a view in OpenFlowKit, pass each `.dsl` file to its `create_diagram` tool. With another viewer, use the third command and open the file it writes.
