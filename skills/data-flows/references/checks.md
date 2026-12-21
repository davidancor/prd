# Data flows checks

`scripts/data_flows.py check` runs every check below and prints one line for each. A line is `PASS`, `FAIL` with the items, or `GAP` with the reason. A `GAP` never counts as a pass. `build` runs the same checks on the file it writes.

`check` reads the flows file. It parses each flow's `notes` for use cases, store, class, reads and writes. The spec adds only what the file cannot hold. Without `--spec`, the checks that need it are a `GAP`.

## Verdict rule

- `BLOCKED`: D1 to D5 fail. Ids, endpoints or notes are broken, so later checks mean nothing.
- `ISSUES`: any other check fails, or any check is a `GAP`, including S1.
- `PASS`: every check passes.

Exit codes are 0 for `PASS`, 1 for `ISSUES` and 2 for `BLOCKED`. Exit 3 means `build` refused a folder that holds output, or the spec was bad.

## Checks

| Id | Check | Source of the rule |
|---|---|---|
| D1 | Every flow id matches `DE.NN`, is unique, and rises down the list. Flow names are unique. | The schema copy, for the id pattern and the list order. Names are a skill rule, because traces use them. |
| D2 | Every process id is `P.N` and never `F.N`. Every external id is `EXT.NN`. No id is both. | The ffbd stage owns `F.N`. The first design the skills ran on renamed `F.N` to `P.N` for that reason. |
| D3 | The file has the schema's required keys, enum values and types. | The schema copy. D3 mirrors what the standard library can read. S1 is the full schema. |
| D4 | Every source and sink is a declared process or external. | The schema copy. Every `DE.NN` must resolve to a node or an actor. |
| D5 | Every flow's `notes` is a JSON object with a non-empty `use_cases` list, `store`, `flow_class`, `reads` and `writes`. | Skill rule. The next skill reads these keys. |
| D6 | Every `flow_class` is one of the three classes. `flow_classifications` and `data_element_assignments` agree with the flows. | The M1 data-flows schema rejects an unset class. |
| D7 | Every expected use case is named by at least one flow. No flow names a use case outside the expected list. Needs `--spec`. | Build script rule 4 of the first design the skills ran on. Plan end state item 4. |
| D8 | Every record has a writer flow, unless it is a `reference` record. Needs `--spec`. | Build script rule 5 of the first design the skills ran on. Plan end state item 5. |
| D9 | Every record has a reader flow. Needs `--spec`. | Build script rule 5 of the first design the skills ran on. |
| D10 | Every process has one inbound flow and one outbound flow. | Build script rule 6 of the first design the skills ran on. |
| D11 | A flow that reads or writes a record has the `store_process` at one end, unless the record is `outside_gateway`. Needs `--spec`. | Build script rule 7 of the first design the skills ran on. The rule is the domain model's, "`tenant-api` is the only code that opens the database". |
| D12 | The spec holds two traces or more. Every hop names a flow. Every hop starts where the last one ended, unless it starts with `~`. Needs `--spec`. | Build script rule 8 of the first design the skills ran on. Plan phase 6, "trace two records". |
| D13 | Every sync flow has p95 steps. Each step has a name, `ms` and a tag. The chain is not all `ESTIMATE`. `p95_chain_ms` is the sum. | Build script timing rule of the first design the skills ran on. Critique issue 5, a latency check that cannot fail. |
| D14 | Every sync chain is 1000 ms or less. | The M1 latency rule: sync chains up to 1s. |
| S1 | The JSON passes the pinned schema `references/phase-2-5-data-flows.schema.json`. A missing `jsonschema` module is a `GAP`. | The schema copy. |

D11 says nothing when the spec names no `store_process`. The check then passes with a note.

## Contract rules

`scripts/data_flows.py check --copy <merged copy> --report <report.json>` runs D1 to D14 on the flows file of a `prd:change` merged copy. It adds the pinned schema as `S1`. The report format is in `../../change/references/stage-contract.md`. Add `--spec` for D7, D8, D9, D11 and D12. Without it, each of those is reported with `not_run`: a failing `stage` rule that quotes its reason, which the fold gate leaves out of its count comparison. A check that cannot read the copy is reported the same way, as is a check with nothing declared to judge, such as D2, D4 and D10 on a file with no `processes` and no `externals`.

| Rule | Class | Fails on |
|---|---|---|
| `DF.D1`, `DF.D2`, `DF.D4`, `DF.D5`, `DF.D11`, `DF.D13`, `DF.D14` | `record`, plus `.baseline` | The flows or endpoints that break the check. `.baseline` holds the ones outside the open change. |
| `DF.D3`, `DF.D6` | `record`, `.baseline`, and `.root` | As above. `.root` is a `stage` rule for a missing key or a wrong value on the file as a whole. |
| `DF.D7`, `DF.D8`, `DF.D9`, `DF.D10`, `DF.D12` | `stage` | The use cases, records, processes or traces that break the check. |
| `DF.S1` | `record`, `.baseline`, and `.root` | The pinned schema in `phase-2-5-data-flows.schema.json`. It ignores unknown keys, as Zod does. |

`DF.S1` reports the same errors as the older `S1`, split into `record`, `.baseline` and `.root` rules.

`check --copy ... --drawing <scene.openflow.json>` adds the `stage` rule `DF.DRAW`. It reads the scene that `draw` wrote and fails, with the node label, the arrow id or both node ids, on a process that is not an ellipse, an external that is not a rectangle, a declared store (`drawing.stores` of `--spec`) that is missing or not a cylinder, an external with no arrow, an arrow label over 60 characters, overlapping or out-of-bounds nodes, two arrows whose label boxes overlap (the evidence names both arrow ids), and an ellipse or cylinder whose label is wider than its shape (the evidence names the node label). A label box is estimated from the arrow path in the scene and the label text. Without the flag the rule is absent.

### G-1 rules

`check --copy` also reports one rule for each row of the data-flows section of the G-1 recon that a check can judge. A rule has the row ID, such as `DF.R21`, and the rule ID as `guide_row`. The c1v line that states the rule stays in private files. The rows with no rule are `DF.R05`, `DF.R13`, `DF.R22` to `DF.R24`, `DF.R31`, `DF.R34` and `DF.R41` to `DF.R46`.

| Rules | Class | Reads | Fails on |
|---|---|---|---|
| `DF.R01` to `DF.R04`, `DF.R06` to `DF.R08`, `DF.R36`, `DF.R37` | `stage` | The flows file. | The root key, value or pointer named in the evidence. |
| `DF.R09` to `DF.R12`, `DF.R14` to `DF.R21` | `record`, plus `.baseline` | One flow at a time. | The flows that break the rule. `.baseline` holds the ones outside the open change. |
| `DF.R25` to `DF.R30`, `DF.R32`, `DF.R35`, `DF.R39` | `record`, plus `.baseline` | The classification map. | The decision keys that break the rule. |
| `DF.R33`, `DF.R38`, `DF.R40` | `stage` | The classification map. | The missing or malformed keys, or the map itself. |

- `DF.R22` to `DF.R24` forbid unknown keys. They have no rule, because the stage contract says every stage ignores unknown keys, as the Zod source does. `DF.R03` likewise ignores a third key of `_upstream_refs`.
- The classification map is `payload.flow_classifications` of the file whose `_schema` is `data_flows.runtime-envelope.v1`. The copy finds it by that value. c1v keeps the map there and not in the flows file.
- A copy with no such file leaves the 12 rules of the map `not_run`, with the reason "the copy holds no data_flows.runtime-envelope.v1 file". The root `flow_classifications` key of the flows file is never read.
- A rule with no decision to judge is `not_run` too, such as `DF.R26` on a map with no payment decision.
- `DF.R25` to `DF.R29` take the value set from the pinned engine file their row cites. See `sources.md`.
- `DF.R36` pairs with `DF.S1`, `DF.R09` with `DF.D1`, and `DF.R18` to `DF.R20` with `DF.D3`. `DF.R03` and `DF.R37` share one test of the upstream refs.

`apply` checks each `add` and `revise` body of a `DE.NN` record against the same schema. An `EXT.NN` record needs a `name`. An `EFF.data-flows.<CR>` record gets the shape check only. A flow that passes the schema then runs `DF.R10`, `DF.R11` and `DF.R16`, the record rules of one flow that the schema does not cover. `DF.R14` needs the whole file, so only the check can refuse it. A `CLS.data_flows[<entity id>].classification` record holds a `decision` object. `apply` runs `DF.R25` to `DF.R30`, `DF.R32`, `DF.R35` and `DF.R39` on it.

`draw --copy <copy> --out data-flows-<YYYYMMDDTHHMMSSZ>.openflow.json` draws level 0 from the copy. `--spec` adds the groups, people and stores of the spec.

The contract commands need `jsonschema` and fail with exit 2 without it. Run them without `-I` unless `jsonschema` imports under it. On this machine `-I` hides the user site, and `jsonschema` then fails to import.

### Fold path

`scripts/test_data_flows_g1.py`, class `FoldPath`, folds one record of each kind through `apply`, the merge targets and the check.

- `DE.<n>`, `EXT.<nn>` and `EFF.data-flows.<CR>` land with the live targets of `stages.json`, except an `EFF` record with no `kind` of `stage_effect`.
- The live `DE.<n>` target splits `flow_classification` and `data_element_assignment` into the root maps `/flow_classifications` and `/data_element_assignments`. `merge.py` reads both pointers for every flow, so the flows file must hold both, even empty.
- A classification decision is the record `CLS.data_flows[<entity id>].classification`. It lands in `/payload/flow_classifications` of the envelope file under the key that follows `CLS.`. The proposed targets are in `scripts/fixtures/data-flows-merge-targets.json`.
- `merge.py` takes data files only from the artifacts the manifest lists for the stage. With no envelope file in the copy, a decision record matches no target and the fold is refused (G5). The envelope file must exist, with `payload.flow_classifications` as an object, even an empty one.
- A change that adds a payment decision of an entity must add `CLS.data_flows[system_payment_flow].classification` in the same change, or `DF.R33` gains a failure.
- A change that retires the last decision of a class stops that class rule from running, and the gate refuses it.

## Reading a failure

- D1 and D3 mirror schema rules, so S1 fails on the same file. Fix D1 or D3 first.
- A flow whose `notes` cannot be read loses its reads and writes. D8 and D9 then report orphaned records.
- D7 reports a use case with no flow. Add the flow, or take the use case out of `expected` and say why. D8 on a record that a migration fills means the record belongs in `reference`.
- D11 means an agent touches a record without the gateway. Route the flow through the `store_process`, or add the record to `outside_gateway` with a reason.
- D13 and D14 are about the numbers. Never change a tag to make a chain pass. Measure a step, or find a source.

## Checks the agent runs by hand

| Id | Check |
|---|---|
| R1 | `validate_openflow_dsl` accepts `ofk/level0.ofk` with no error. |
| R2 | The drawn frame has the node and edge counts that `build` printed. |
| R3 | The frame was viewed as a picture with `theme: dark`. Every label sits inside its box. |
