# N² spec format

The agent writes routes and open decisions. The builder derives cells and ownership from upstream evidence.

```json
{
  "_schema": "prd.n2-spec.v1",
  "project_id": "parcel-service",
  "inputs": {
    "functions": "decomposition-functions-v1.json",
    "flows": "data-flows-v1.json",
    "ffbd": "ffbd-v1.json",
    "decomposition": "decomposition-plane-v1.json"
  },
  "system_flows": [
    {"id": "SF-1", "name": "Accept and dispatch a parcel", "route": ["F.1", "F.2"], "witness_arrows": ["A001", "A002"]}
  ],
  "control_loops": [
    {"id": "CL-1", "name": "Correct a rejected parcel", "route": ["F.1", "F.2", "F.1"], "witness_arrows": ["A001", "A002", "A003"]}
  ],
  "no_loops_reason": null,
  "open_points": []
}
```

Paths resolve relative to the spec. The saved build spec records absolute paths for reliable rechecking.
`source_hashes` pins the four input hashes, keyed like `inputs`. `init` supplies them. A mismatch blocks generation until reviewed.
`excluded_record_matches` lists rejected hypotheses with `record`, `writer_flow`, `reader_flow` and a source-grounded `reason`.
Each exclusion must match an actual writer-reader pair. Exclusions remain visible in the generated report.
Use `init` instead of retyping input paths. It verifies inputs before creating the draft.

## Input requirements

| Input | Required structure |
|---|---|
| Functions | `prd.decomposition-functions.v1`, groups, functions, ownership, direct flows, cut approval and quote. |
| Flows | `module-1.phase-2-5-data-flows.v1`, entries and external actor names. |
| FFBD | `module-3.ffbd.v1`, functions, ports, arrows and logic gates. |
| Plane | `module-3.decomposition-plane.v1`, clusters, membership, score and phase status. |

Each flow has `id`, `name`, `description`, `source`, `sink`, `criticality` and `notes`.
Notes may be an object or JSON string. `reads` and `writes` are arrays of record names.
Each flow belongs to exactly one decomposition function, including external flows.

Handoff ids map `C1` to `F.1` and `C1.1` to `F.1.1`.
Every function must match the FFBD, including isolated functions. Names and decomposition membership must agree.
Each owner's flow must appear in that function's FFBD ports.
Direct flow declarations must appear in the provider's outputs and consumer's inputs.

## Derivation rules

External source or sink takes precedence over a conflicting direct assignment. Keep the external exchange and report the conflict.
Use the unique FFBD input for an inbound exchange, or output for an outbound exchange, to place its internal endpoint.
Keep the decomposition owner separately. Ambiguous direction endpoints remain a conflict.
An exchange with two external endpoints blocks this internal-system chart.

For an internal direct flow, map its functions to groups. Different groups create a directed cell.
Same-group flows remain in the ledger without adding diagonal interfaces.

Traverse native FFBD arrows through gates until reaching the next function. Keep the complete arrow-id path and gate conditions.
Traverse both summary and leaf levels. Label summary evidence explicitly, including summary-only cells.
Gate entry and exit links remain in the arrow ledger even when they have no function-to-function path.
Do not collapse a gate path into an unconditional execution claim.

For shared records, join writers to readers across groups. Record both function ids and both flow ids.
This creates candidate evidence, because shared storage does not prove a particular payload exchange.
Direct or control evidence can occupy the same cell. Record evidence remains candidate evidence within that cell.

Merge evidence into one cell per directed group pair. The reverse direction requires its own source evidence.
Assign `IF-NN` ids in sorted pair order. Treat ids as run-local because new pairs can change numbering.

## Routes and readiness

`system_flows` contains at least one named, connected end-to-end route.
`control_loops` contains real feedback routes whose final group equals the first group.
Use `no_loops_reason` only when the source model has no feedback loop, with a concrete explanation.
Every route hop needs direct or leaf-level control evidence. Candidate-only or summary-only hops cannot prove that route.

These paths describe group connectivity. They do not prove branch feasibility, timing or runtime reachability.
`witness_arrows` lists actual FFBD arrow ids in order. K14 checks continuity, compressed group order and same-leaf loop closure.
The output includes selected branch labels and conditions. An AND-branch walk does not prove completion of every parallel input.
The agent must compare gate conditions before naming a path as a system scenario.

`open_points` lists unresolved product or source decisions. An empty array does not approve the cut.
Cut approval comes from the upstream handoff, with the user's verbatim words.
Below-threshold alignment remains an issue even if the cut was accepted.

## Generated chart extensions

The chart follows `n2_chart.v1`. Evidence extensions preserve facts the base contract does not hold.

| Field | Meaning |
|---|---|
| `source_hashes` | SHA-256 of all four input files. |
| `schema_source_sha256` | SHA-256 of the generated pinned schema. Method note context remains null because no retrieved context was supplied. |
| `direct`, `control`, `records` | Per-cell source evidence with function, arrow and flow ids. |
| `evidence_kind` | Direct, control or candidate-only cell. |
| `flow_ledger` | Every original flow, its owner and its classification. |
| `arrow_ledger` | Every original arrow, its class and function-path references. |
| `source_conflicts` | Contradictions retained for correction upstream. |
| `fan_counts` | Distinct incoming and outgoing neighbours, excluding candidate-only cells. |

Hub detection uses at least half the other groups in either direction.
Fan counts include evidenced summary relationships. They are coupling indicators, not API endpoint counts.
Criticality takes the maximum direct-flow value. Other cells use an explicitly unassessed medium placeholder required by the base schema.
Candidate-source maxima are separate. They never raise an evidenced interface's assessed criticality.
The output declares absent QFD and transport inputs. It never invents engineering-characteristic references.

## Worked example

The converted example keeps the provisional cut and all functions of its decomposition.
Cell derivation keeps both levels, so top-level summary paths count as cells.
Rejected record matches remain in the report.
The skill does not approve the cut or settle the pending use-case wording.
