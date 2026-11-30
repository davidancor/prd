# Data flows spec format

The spec is the one file the agent writes by judgment. `scripts/data_flows.py build` turns it into the `data_flows.v1` JSON, a Markdown page and a level 0 drawing. Name it `plans/system-design/data-flows-spec-<YYYYMMDD>.json`. The worked example is the `data-flows-spec.json` file in the dated folder under `examples/`.

Write one flow on each line, as the example does. A diff then shows one changed line for each changed flow.

## Top-level keys

| Key | Required | Holds |
|---|---|---|
| `system_name` | yes | The system under design. |
| `produced_by` | yes | Session or person that wrote the spec. |
| `upstream` | yes | `scope_tree` and `context_diagram`. Each is a path, a frame id or the words `pending`. |
| `processes` | yes | The things inside the system that move data. Ids are `P.N`. |
| `externals` | yes | The things outside the system. Ids are `EXT.NN`. |
| `use_cases` | yes | `expected`, the use case ids every flow set must cover. |
| `flows` | yes | One row for each data flow. |
| `output_path` | no | Value for `_output_path`. It defaults to the built file's path. |
| `store_process` | no | The one process that fronts the data store. Omit it when no process does. |
| `sync_chains` | no | Named lists of p95 steps. Needed when any flow is `user_facing_sync`. |
| `records` | no | `required`, `reference` and `outside_gateway` record names. |
| `traces` | no | Record traces. Check D12 requires two. |
| `notes` | no | Reviewer notes copied into `coverage_notes`. |
| `drawing` | no | Stores, store edges and fan-in edges for the level 0 drawing. |

## `processes[]` and `externals[]`

```json
{"id": "P.2", "name": "Sorting", "group": "Depot"}
{"id": "EXT.01", "name": "Sender", "kind": "person"}
```

- A process id is `P.N`. The FFBD schema owns `F.N` for functions, so a process is never `F.N`.
- An external id is `EXT.NN` with two digits or more.
- A data store is never an endpoint. A flow records its store in the `store` field.
- `group` is optional. Processes with the same group draw inside one box on the level 0 diagram.
- `kind` is `person` or `system`. A person draws in the PEOPLE box. The default is `system`.

Take the externals from the context diagram. Split a box into its parts when use cases need them. Record the parent box in `notes`.

## `flows[]`

```json
{"id": "DE.07", "name": "Routed parcel", "description": "The parcel with the delivery route it is assigned to",
 "source": "P.2", "sink": "P.3", "payload": "Route", "fields": ["stops:json", "parcel_id:ref<parcels>"],
 "criticality": "high", "pii_class": "none", "flow_class": "user_facing_sync", "use_cases": ["1"],
 "store": "Postgres", "reads": ["parcels"], "writes": ["routes"], "chain": "write"}
```

| Field | Rule |
|---|---|
| `id` | Written by hand as `DE.NN` with two digits or more. Ids must rise down the list. |
| `name` | Unique. Traces refer to a flow by this name. |
| `description` | One line on what moves across the edge. Use the user's nouns. |
| `source`, `sink` | A declared process or external. Never a store. |
| `payload`, `fields` | The payload type name and its fields as `name:type`. Write `name?:type` for an optional field. |
| `criticality` | `low`, `medium`, `high` or `critical`. The N² chart reads it. |
| `pii_class` | `none`, `indirect`, `direct` or `sensitive`. Keys and tokens are `sensitive`. |
| `flow_class` | `user_facing_sync`, `background_async` or `batch`. See the bands below. |
| `use_cases` | Required. One id or more. It is how the next skill traces a flow to a use case. |
| `store` | Where the data rests, as free text. |
| `reads`, `writes` | Record names the flow reads or writes. Both default to an empty list. |
| `chain` | The `sync_chains` name. Required for a `user_facing_sync` flow. |

- Append new flows at the end and never reorder. The decomposition and the FFBD hold `DE.NN` ids.
- Retire a flow by leaving a gap in the numbers. Never reuse an id.
- Write a use case id as the use case model writes it, as a string. A JSON number also works.
- The check compares use case ids as text. The build copies them as written.

### Flow class bands

| Class | Band | Use |
|---|---|---|
| `user_facing_sync` | p95 up to 1 second | A person waits on screen for a read or a click. |
| `background_async` | seconds to minutes | An agent task. Any call that runs a model returns a status reply. |
| `batch` | hours and more | Scheduled pulls and exports. |

M1 records the class and the steps. M2 sets the budget from them. Do not write a budget in this file.

### What the build derives

- `encryption_at_rest_required` is true when `pii_class` is not `none` or `criticality` is `critical`.
- `encryption_in_transit_required` is always true.
- `flow_classifications` maps each flow id to its class.
- `data_element_assignments` maps each flow id to its store, its writer (the source) and its reader (the sink).
- `notes` on each entry holds one JSON object with the keys `use_cases`, `store`, `flow_class`, `reads` and `writes`. A flow with a chain also gets `p95_steps_ms` and `p95_chain_ms`.

## `sync_chains`

```json
{"read": [
  {"step": "client to the gateway", "ms": 225, "tag": "MEASURED proxy: static page, p95 of 20 requests"},
  {"step": "handler and serialization", "ms": 50, "tag": "ESTIMATE: one in-memory check"}
]}
```

- Each step holds `step`, `ms` and `tag`. The tag starts with `MEASURED`, `SOURCED` or `ESTIMATE`.
- `MEASURED` names a log, a trace or a command. `SOURCED` names a link. `ESTIMATE` names a reason.
- A chain of only `ESTIMATE` steps fails D13. Write a number that you cannot source as `ESTIMATE`, never as another tag.
- The chain sum must stay within 1000 ms. The sum follows the method page, where chain p95 is about the sum of the step p95 values.

## `use_cases`

```json
{"expected": ["1-52", "54-71"],
 "coverage_text": "Use cases covered: {covered} of {total}. Cases 59 to 71 are proposed."}
```

- `expected` lists every use case id the flows must cover. A string such as `1-52` is a range.
- Leave out an id that is an include or a note. Say why in `coverage_text`.
- `coverage_text` is optional. It becomes the second line of `coverage_notes`. `{covered}` and `{total}` are filled in.
- Take the ids from `plans/system-design/use-case-model.json`, or from the use case frames when no model file exists.

## `records`

```json
{"required": ["parcels", "routes"], "reference": ["rate_card"], "outside_gateway": ["carrier_feed"]}
```

- `required` lists records the domain model names. Each one needs a writer flow and a reader flow, even if no flow names it.
- `reference` lists tables that migrations fill. They need no writer flow.
- `outside_gateway` lists records that live in a store the `store_process` does not front.

Every record a flow names in `reads` or `writes` also needs a writer and a reader.

## `traces`

```json
{"name": "one parcel from intake to its invoice",
 "hops": ["Parcel and address", "Labelled parcel", "Routed parcel", "~Signature", "Proof of delivery", "Invoice"]}
```

- A hop is a flow name. Each hop starts where the one before it ended.
- A hop that starts with `~` begins after time passes outside the system. It need not start where the last one ended.
- Write two traces that follow two different records from the first input to a result the user reads.

## `drawing`

```json
{"title": "Data flow diagram, level 0",
 "stores": [{"id": "st_pg", "name": "Postgres, depot schema"}],
 "store_edges": [{"from": "P.1", "to": "st_pg", "dir": "both", "label": "every parcel row"}],
 "fan_in": [{"group": "Depot", "to": "P.4", "label": "every proof of delivery"}]}
```

- `stores` draw as cylinders. Store ids are short names such as `st_pg`.
- A `store_edge` joins a process, an external or a store. `dir` is `both` for a two-way edge. Any other value draws one arrow.
- `fan_in` merges the edges from every process of one group into one edge. Use it when ten processes call one gateway.
- The build draws one edge for each source and sink pair. The label lists the `DE` ids.
