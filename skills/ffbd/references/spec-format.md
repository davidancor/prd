# FFBD spec format

The spec is the one file the agent writes by judgment. `scripts/ffbd.py build` turns it into the `module-3.ffbd.v1` JSON, the Markdown page and one `.ofk` file per diagram. Name it `plans/system-design/ffbd-spec-<YYYYMMDD>.json`.

## Top-level keys

| Key | Required | Holds |
|---|---|---|
| `system_name` | yes | The system under design. |
| `produced_by` | yes | Session or person that wrote the spec. |
| `cut_approved` | yes | `true` only when the user approved the decomposition cut in words. Quote the words in `cut_approval_quote`. |
| `upstream` | yes | Paths for `scope_tree`, `context_diagram`, `data_flows`, `decomposition`. |
| `flow_rules` | yes | How a flow becomes an input or an output. See below. |
| `status_legend` | yes | One line each for `green`, `yellow`, `red`. Say what the colour means in this project. |
| `top` | yes | `{"id": "F.0", "title": "..."}`. |
| `groups` | yes | One entry per decomposition cluster. |
| `functions` | yes | One entry per decomposition leaf. |
| `direct_flows` | no | Flows that run from one function straight to another. |
| `gates` | yes | Every AND, OR and IT gate. |
| `arrows` | yes | Every arrow in every diagram. |
| `cross_cutting` | no | Pervasive functions and the functions each one attaches to. |
| `data_blocks` | no | EFFBD data blocks, schema shape. |
| `mermaid_paths` | no | Copied into the schema field of the same name. |

## `flow_rules`

```json
{
  "source_field": "source",
  "sink_field": "sink",
  "store_process": "P.1",
  "external_prefix": "EXT"
}
```

A flow is an input of its owning function when its source starts with `external_prefix`, or when the store process sends it to that function. Otherwise it is an output.

## `direct_flows[]`

```json
{"flow": "DE.37", "from": "F.2.6", "to": "F.7.3"}
```

The flow is an output of `from` and an input of `to`. Check K10 needs an arrow path between them.

## `groups[]` and `functions[]`

```json
{"id": "F.1", "name": "Accept", "decomp_ref": "C1", "entry": true}
```

Groups take `entry` and `exit` like functions do.

```json
{
  "id": "F.1.1",
  "name": "Take the parcel and print its label",
  "decomp_ref": "C1.1",
  "use_cases": ["1"],
  "flows": ["DE.01"],
  "status": "yellow",
  "status_reason": "The label format is not approved.",
  "performers": ["Depot worker"],
  "entry": false,
  "exit": false
}
```

- `decomp_ref` names exactly one decomposition entity. The name must match the entity text after its id.
- `flows` lists the flow ids the decomposition assigns to this function. Copy them from the assignment table.
- `status_reason` is required for `yellow` and `red`.
- `performers` lists who does the job. Two performers need a gate between their paths, or a split.
- `entry: true` marks a function with no incoming arrow on purpose. `exit: true` marks one with no outgoing arrow.
- `split_gate` names the OR or AND gate that sends work to each performer. It is required when `performers` has two names or the name holds " or ".
- `multi_exit_reason` says why a function has more than one exit and no gate.

## `gates[]`

```json
{
  "id": "OR.3",
  "kind": "OR",
  "diagram": "F.3",
  "guard": "recipient at home or not at home",
  "purpose": "Split the two ways a parcel is handed over."
}
```

- `OR` and `AND` gates need `guard`. `IT` gates need `termination`.
- In arrows, the gate opens at node `OR.3` and closes at node `OR.3.close`.
- A gate that sends work into other diagrams and never merges sets `router_reason`. Every other gate must close.
- `open_pos` and `close_pos` are optional. The default is `node OR.3` and `node OR.3.close`.

## `arrows[]`

```json
{"from": "F.3.1", "to": "OR.3", "kind": "trigger", "label": "parcel at the door"}
{"from": "F.3", "to": "F.4", "kind": "precedes", "label": "proof of delivery filed", "kind_reason": "billing runs once a day"}
```

- `trigger` means the next block starts at once. It is the default.
- `precedes` means the next block starts some time later. Each `precedes` arrow needs `kind_reason`.
- Draw a link between two groups on `F.0` as an arrow between the group ids.

## `cross_cutting[]`

```json
{"id": "CC.1", "name": "Audit log", "applies_to": "every parcel event", "attaches": ["F.2.1", "F.3.1"]}
```

`attaches` is an explicit list. Never attach by group.
