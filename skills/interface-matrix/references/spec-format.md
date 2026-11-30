# Spec and subsystem map

Both files are written by hand, once per project. The build pins each one by `stage_contract.sha256_canonical` under `inputs` in the authored file.

## The spec, `prd.interface-matrix-spec.v1`

The spec binds fields of the formal spec to design constants of the requirements copy. It holds no value of its own.

| Key | Meaning |
|---|---|
| `system_name` | The name on the workbook and the markdown. The N2 project name when absent. |
| `external_tab` | `id` and `name` of the tab for outside parties. It comes last in the workbook. |
| `sync_style_of_flow_class` | Map from a data flow class to a sync style: `sync`, `async`, `batch` or `streaming`. A class with no entry stays as written, and `IM.S1` fails it. |
| `latency_target` | The constant of the user-facing p95 target. Each chain compares its sum with it. |
| `values` | A list of bindings, below. |
| `system_budgets` | The rows of the System tab, below. |

A binding names one constant and the path to a number in its value.

| Key | Meaning |
|---|---|
| `field` | One of `sla.availability_pct`, `sla.throughput_ceiling_rps`, `retry.max_attempts`, `retry.backoff_ms`, `timeout_ms` and the three `circuit_breaker` fields. |
| `constant` | The ID of the constant, such as `PAR-004`. A constant that does not exist is bad input. |
| `key`, `index`, `scale` | Read one key of an object value, then one item of a list, then multiply. |
| `applies_to` | `all`, or `{"sync_style_in": [...]}` for interfaces whose flows hold one of those styles. |
| `estimate` | `true` marks the value Estimate though it has a source. |

A constant value that is JSON text is read as JSON. A value that gives no number leaves the field empty and marked Estimate.

The SLA derivation sources are the NFRs of the latency target constant and of each bound `sla.` constant. The build reads them from the `requirement_ids` of those constants.

A row of `system_budgets` has an `id` of the form `BA.<n>`, a `name`, a `constant` with `key` or `index`, and `units`. With `"allocate": "max_p95"` the row gets one value per subsystem: the largest p95 time of the interfaces that subsystem provides. A subsystem value is not known when one of its interfaces has no p95 time. The true total is the largest subsystem value, and it is not known when one subsystem value is not known.

## The subsystem map, `prd.subsystem-map.v1`

```json
{"_schema": "prd.subsystem-map.v1",
 "subsystems": [{"id": "SS.1", "name": "Members", "groups": ["F.1"]}]}
```

- Each N2 function group sits in exactly one subsystem. A group in none or in two is bad input.
- The tab name is the ID, a space and the name, cut to 31 characters. Two tabs with one name are bad input.
- An interface between two groups of one subsystem gets a group row on that tab, provides to no other tab and gets no Received row.

## Where each value comes from

| Field | Source |
|---|---|
| `producer`, `consumer`, `payload_name`, `evidence_kind`, `payload`, `criticality` | The N2 interface |
| `protocol` | The N2 interface, unless it holds one of the two texts the n2 builder writes for no transport |
| `sync_style`, `sync_styles` | The flow classes of the interface's flows, through the spec map. One style, or empty when the flows hold several |
| `sla.p95_latency_ms`, `sla.math_derivation` | The largest `p95_chain_ms` of the interface's flows |
| `form_pairs` | The internal interface or external exchange of form-function with the same ID |
| `failure_modes` | The form-function controls whose target is the interface |
| A bound field | The constant of its binding |
| `auth`, `error_handling`, `timeout_ms`, `circuit_breaker`, `retry.strategy`, `retry.retry_on`, `sla.throughput_ceiling_rps` | Empty, unless a binding gives a number |
| `champion`, `due_dates` | Empty. A change can set them with a cite |
| Chain sums | The p95 times of the hops. Not known when one hop has none |
