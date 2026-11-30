# Decomposition spec format

The spec is the one file the agent writes by judgment. `scripts/decomposition.py build` turns it into the `module-3.decomposition-plane.v1` JSON, the functions file and the Markdown page. Name it `plans/system-design/decomposition-spec-<YYYYMMDD>.json`.

## Flow file contract

The script reads the data flow file `entries[]`. Each entry needs these fields. A missing field fails check P1.

| Field | Holds |
|---|---|
| `id` | `DE.NN`, two digits or more. |
| `source`, `sink` | A process such as `P.1`, or an outside party that starts with the external prefix, such as `EXT.01`. |
| `notes` | A JSON string or object with `use_cases`, `reads`, `writes` and `flow_class`. |

`use_cases` is a list of use case numbers. `reads` and `writes` are lists of record names. `flow_class` is one string. The file may also hold `externals`, a map from `EXT.NN` to a name. The page uses it.

## Top-level keys

| Key | Required | Holds |
|---|---|---|
| `system_name` | yes | The system under design. |
| `produced_by` | yes | Session or person that wrote the spec. |
| `date` | yes | `YYYY-MM-DD`. |
| `upstream` | no | Paths such as `data_flows`. Copied to the functions file. |
| `flow_rules` | no | `external_prefix`, default `EXT`. `hub_process`, such as `P.1`, adds a hub count to the page. |
| `cut_approved` | yes | `true` only when the user approved the cut in words. |
| `cut_approval_quote` | when approved | The user's words, verbatim. |
| `plane` | yes | One of the 13 planes below. |
| `plane_rationale` | yes | The reason for the plane, from the flow data. At least 20 words. |
| `performer_kinds` | yes | The kinds of performer. Their count is N2. |
| `people` | yes | The `EXT.NN` ids that are people. The computed plane rows need them. |
| `essential_complexity` | no | A whole number the user gave. Null means the actual value. |
| `target_organization` | no | The team structure for the Conway row. Adds `conway_law_alignment`. |
| `path_order` | yes | Group ids in the order the work moves. |
| `loop_back` | no | `{"from": "C7", "to": "C3"}`. Both ends must sit on the path. |
| `groups` | yes | One entry per level 1 group. |
| `functions` | yes | One entry per level 2 function. |
| `direct_flows` | no | Flows that run from one function straight to another. |
| `plane_alignment` | yes | One judgment row per plane, except the computed ones. |
| `open_decisions` | no | Extra open decisions for the page, as strings. |
| `next_step_facts` | no | Extra facts for the FFBD step, as strings. |

## The 13 planes

Choose one. Every other plane becomes a row in `plane_alignment`.

| Plane id | What it asks |
|---|---|
| `delivered_function_emergence` | Avoid spreading one delivered function across many elements. |
| `form_structure` | Cluster elements of form that connect closely. |
| `design_latitude` | Cluster designs that change together. |
| `changeability_evolution` | Place interfaces so modules form platforms that can evolve. |
| `integration_transparency` | Make interfaces easy to test and to see. |
| `suppliers` | Let each supplier work behind one interface. |
| `openness` | Balance innovation by third parties against sharing information. |
| `legacy_components` | Design around parts that must be reused. |
| `clockspeed_technology` | Isolate technologies that change at different speeds. |
| `marketing_sales` | Let what is sold change without changing the architecture. |
| `operations_interoperability` | Keep the touch points of operators in few elements. |
| `timing_of_investment` | Let the first modules deliver partial value. |
| `organization_conway` | Match the cut to the organization that builds it. |

## `groups[]` and `functions[]`

```json
{"id": "C1", "name": "Accept"}
```

```json
{
  "id": "C2.3",
  "name": "Check the form or the photo",
  "use_cases": ["12", "13"],
  "flows": ["DE.21", "DE.22"],
  "performers": ["Clerk", "Reviewer"],
  "one_job_reason": "Either item passes the same check, so the job is one.",
  "use_case_reason": "The function also owns a flow for use case 20."
}
```

- Group ids are `C<n>`. Function ids are `C<n>.<m>`. The group is the part before the dot.
- `name` is one verb and one object. A name with " or " fails P8 unless `one_job_reason` is set.
- `use_cases` are strings. Give the function the use cases of its flows. P5 compares them.
- `flows` lists flow ids. Every flow in the flow file belongs to exactly one function.
- `performers`, `one_job_reason` and `use_case_reason` are optional. Two performers fail P8 unless `one_job_reason` is set.

## `direct_flows[]`

```json
{"flow": "DE.37", "from": "C2.6", "to": "C7.3"}
```

The flow is an output of `from` and an input of `to`. Its owner, in `flows`, is one of the two. The script counts it as an interface when the two functions sit in different groups.

## `plane_alignment`

A map from plane id to `{"aligned": true or false, "reason": "..."}`. It covers the 12 planes other than the chosen one. The score is the count of `true` rows over 12.

The script computes two rows from the flow file when the spec omits them. If the spec gives them, the spec wins and the row is marked judgment.

| Row | Computed rule |
|---|---|
| `suppliers` | Aligned when at least half of the outside systems touch one group only. |
| `operations_interoperability` | Aligned when each person in `people` touches one group only. |

Write each judgment reason from the flow data, in one or two sentences. Say what the flow data shows, not how the cut feels.

## `decomposition-functions-v1.json`

The build writes this file. The FFBD skill reads it. It carries what the schema file drops.

```json
{
  "_schema": "prd.decomposition-functions.v1",
  "system_name": "Parcel service",
  "produced_by": "...",
  "date": "2026-01-10",
  "upstream": {"data_flows": "data-flows-v1-2026-01-10.json"},
  "flow_rules": {"external_prefix": "EXT", "hub_process": "P.1"},
  "plane": "delivered_function_emergence",
  "cut_approved": false,
  "cut_approval_quote": null,
  "path_order": ["C1", "C2", "C3", "C4"],
  "loop_back": {"from": "C3", "to": "C2"},
  "groups": [{"id": "C1", "name": "Accept"}],
  "functions": [
    {"id": "C1.1", "name": "Take the parcel and print its label", "group": "C1",
     "use_cases": ["1"], "flows": ["DE.01"]}
  ],
  "direct_flows": [{"flow": "DE.06", "from": "C3.1", "to": "C4.1"}],
  "plane_alignment": [
    {"plane": "form_structure", "aligned": false, "basis": "judgment", "reason": "..."}
  ]
}
```

- `functions[].id` and `name` give the entity text `<id> <name>` in the schema file. The two must match.
- `group` is `C<n>`. The FFBD maps `C<n>` to `F.<n>` and `C<n>.<m>` to `F.<n>.<m>`.
- `direct_flows` is here because the FFBD needs it to wire functions.
- `plane_alignment` rows carry `basis`, either `judgment` or `computed`.
- `performers`, `one_job_reason` and `use_case_reason` appear only when the spec sets them.

The schema file holds the cut approval nowhere. This file does. Check P13 and P14 read it from here.

## Cut approval

`cut_approved` is `true` only when the user approved the cut in words. Quote the words in `cut_approval_quote`. The script rejects `true` with an empty quote.

A reply about another topic is not approval. A reply to a question that holds a choice must settle the choice. If the answer leaves part of the cut open, ask again for that part.
