# The stage 1 and stage 2 JSON model files

Stages 1 and 2 store their authoritative design data in two disjoint JSON files under `plans/system-design/`:

- Stage 1 (`context-diagram`): `plans/system-design/context-model.json` (`"schema": "prd.context-model.v1"`)
- Stage 2 (`use-cases`): `plans/system-design/use-case-model.json` (`"schema": "prd.use-case-model.v1"`)

Create `plans/system-design/` if it is missing. Keeping the two files separate prevents stage 2 edits or regeneration from changing stage 1's SHA-256 hash, lets `skills/change/scripts/merge.py` patch every record with static JSON pointers, and keeps baseline pins valid. Drawings (`*.openflow.json`, `.dsl`, `.mmd`, `.puml`, `.drawio`, `.excalidraw`) are generated views of these JSON files, never the source of truth.

## Stage 1: `plans/system-design/context-model.json`

Schema: `"prd.context-model.v1"`.

```json
{
  "schema": "prd.context-model.v1",
  "system": {
    "name": "Parcel service",
    "source": "pilot-brief-2026-01-05.md:3"
  },
  "externals": [
    {
      "id": "sender",
      "name": "Business sender",
      "kind": "person",
      "source": "pilot-brief-2026-01-05.md:12"
    },
    {
      "id": "carrier",
      "name": "Partner carrier",
      "kind": "system",
      "source": "docs/carrier-api.md:40"
    }
  ],
  "interactions": [
    {
      "id": "IFX.carrier.1",
      "external_id": "carrier",
      "label": "sends tracking events",
      "dir": "in",
      "source": "docs/carrier-api.md:42"
    },
    {
      "id": "IFX.carrier.2",
      "external_id": "carrier",
      "label": "books long-haul pickups",
      "dir": "out",
      "source": "docs/carrier-api.md:55"
    }
  ]
}
```

### Stage 1 field rules

- `system`: object with `name` (string) and `source` (string). In a change delta, its record ID is `SYS`.
- `externals`: array of 6 to 20 external entities (`CTX.R19`). Each object has:
  - `id`: bare kebab-case slug such as `"sender"` or `"pickup-point"` (max 40 chars). In a change delta, its record ID is `CTX.<id>`.
  - `name`: human-readable name.
  - `kind`: one of `person`, `system`, `organization`, `regulator`, or `data`. (Legacy `category` values are normalized at the read boundary by `prd_scope_model.py`; always write `kind`.)
  - `source`: provenance (`file:line`, doc path, or user quote with date).
- `interactions`: flattened top-level array so `merge.py` addresses every interaction directly. Each object has:
  - `id`: `"IFX.<ext>.<n>"`, where `<ext>` is the external's `id` and `<n>` is a positive integer.
  - `external_id`: must match an `id` in `externals`.
  - `label`: lowercase verb phrase, at most 60 characters.
  - `dir`: one of `in` (toward the system), `out` (from the system), or `inout`. Prefer two interactions (`in` and `out`) for two-way exchanges. (Legacy `direction` values are normalized at the read boundary; always write `dir`.)
  - `source`: optional provenance string.

## Stage 2: `plans/system-design/use-case-model.json`

Schema: `"prd.use-case-model.v1"`.

```json
{
  "schema": "prd.use-case-model.v1",
  "actors": [
    {
      "id": "sender",
      "name": "Business sender",
      "kind": "human",
      "status": "built",
      "source": "pilot-brief-2026-01-05.md:12",
      "external_id": "sender"
    }
  ],
  "use_cases": [
    {
      "id": "uc-01",
      "actor": "sender",
      "goal": "hands over a parcel for delivery",
      "name": "Hand over parcel",
      "pre": ["The recipient address exists"],
      "post": ["The parcel is labelled"],
      "source": "the owner, 2026-01-05",
      "status": "built",
      "derivation": "context_diagram_derived",
      "function": "Intake",
      "receivers": ["carrier"],
      "pending_ruling": ""
    }
  ],
  "external_facts": [
    {
      "id": "FACT.recipient-address-exists",
      "text": "The recipient address exists",
      "source": "pilot-brief-2026-01-05.md:15"
    }
  ],
  "includes": [
    {
      "id": "I1",
      "name": "Look up the address",
      "included_by": ["uc-01", "uc-03"],
      "source": "pilot-brief-2026-01-05.md:19"
    },
    {
      "id": "I6",
      "name": "Log the parcel event",
      "included_by": ["*"],
      "scope": "every parcel handover",
      "source": "pilot-brief-2026-01-05.md:24"
    }
  ],
  "extends": [
    {
      "id": "E1",
      "condition": "The address check fails",
      "extends": ["uc-01"],
      "behavior": "Shows which part of the address failed and asks for a fix",
      "kind": "operating",
      "source": "pilot-brief-2026-01-05.md:21"
    }
  ]
}
```

### Stage 2 field rules

- `actors`: array of actors. Each object has:
  - `id`: lowercase slug (`^[a-z][a-z0-9_-]*$`). In a change delta, its record ID is `ACT.<id>`.
  - `name`: actor display name.
  - `kind`: `human`, `agent`, or `external-system`. An architecture layer such as persistence, interface, or compute is never an actor.
  - `status`: `built` (code or a running process exists), `proposed` (named in a doc with no code), or `no-code` (nothing exists yet).
  - `source`: provenance string (`file:line`, doc path, or user quote with date).
  - `external_id`: optional slug referencing an `externals[].id` in `context-model.json`. Stage 2 checks (`UC.R44`, `UC.R45`) join actors to stage 1 externals through `external_id`.
- `use_cases`: array of base use cases. Each object has:
  - `id`: canonical base ID such as `"uc-01"`.
  - `actor`: must match an `id` in `actors`.
  - `goal`: short verb phrase describing the actor's goal.
  - `name`: optional short title.
  - `pre` and `post`: arrays of short sentences. Every `pre` string must match some use case's `post` string or an `external_facts[].text` value (case-insensitive).
  - `source`: strictly provenance (`file:line`, doc path, or user quote with date).
  - `status`: `built`, `proposed`, or `no-code`.
  - `derivation`: optional origin class (`context_diagram_derived`, `stakeholder_request`, `internal`, or `delving`). Never overload `source` with origin classes.
  - `function`, `receivers`, `pending_ruling`: optional fields used by `use-case-swarm` to group use cases by business function, list non-initiating receiver actors, and track open owner rulings.
- `external_facts`: array of keyed objects so `merge.py` can add, revise, and retire facts directly:
  - `id`: `"FACT.<slug>"`.
  - `text`: fact statement matched against `use_cases[].pre`.
  - `source`: optional provenance string.
- `includes`: array of included sub use cases with `id` (`"I1"`, `"I2"`, ...), `name`, `included_by` (array of base use case IDs, or `["*"]` with `scope`), optional `scope`, and optional `source` (or `status: "proposed"`).
- `extends`: array of extending use cases with `id` (`"E1"`, `"E2"`, ...), `condition`, `extends` (array of base use case IDs), `behavior`, `kind` (`"operating"` or `"user"`), and optional `source` (or `status: "proposed"`).

## Canonical `UcRef` citation spellings

Downstream stages (`data-flows`, `activity-diagram`, `class-model`, `api-design`, `test-strategy`, `verification-pack`, and `change`) parse use-case citations through `UcRef` in `skills/change/scripts/prd_scope_model.py`:

- **Base use-case spellings (all resolve to the same numbered base use case):** `"uc-01"`, `"UC01"`, `"UC1"`, `"UC-1"`, `"uc01"`, and `"1"`.
- **Non-base and special spellings:** `"I1"` (include), `"E1"` (extend), and `"CC"` (cross-cutting).
- **Strict boundary:** `"I1"`, `"E1"`, and actor IDs never satisfy a base use-case citation. Always cite base use cases by their canonical `"uc-01"` form in new artifacts.

## Check and draw with `model-to-ofk.py` and stage scripts

`scripts/model-to-ofk.py` reads the disjoint `context-model.json` and `use-case-model.json` pair (passing either file loads its sibling in the same folder when present) and keeps a legacy single-file reader for backwards compatibility with older combined JSON files. Its external count check enforces `CTX.R19` (6 to 20 externals).

```bash
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/context-model.json check
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/use-case-model.json check
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/context-model.json context --out plans/system-design/dsl
python3 <plugin>/scripts/model-to-ofk.py plans/system-design/use-case-model.json actors --viewer <v> --out-dir plans/system-design
```

`<plugin>` is the folder that holds this file's parent. The views are `context`, `actors`, `include`, `extend`, `diagram`, and per-function views. A view over 40 nodes splits into parts.

For contract-grade checking and drawing (producing `<stage>-<stamp>.openflow.json` stamped with `source_sha256`), use the stage scripts directly:

- Stage 1: `skills/context-diagram/scripts/context_diagram.py` (`apply`, `check [--drawing <file>]`, `draw`)
- Stage 2: `skills/use-case-qa/scripts/use_cases.py` (`apply`, `check --upstream context-diagram=<copy> [--drawing <file>]`, `draw`)
