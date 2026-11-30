# Decision network checks

`scripts/decision_network.py check` runs one rule for each G-1 row of the decision-network section that can be a check. It also runs `DN.A1`, `DN.S1` and `DN.S1.root`. Each rule reports under its row ID, such as `DN.R038`, and carries the rule ID as `guide_row`.

`scripts/decision_triage.py check` runs `TRI.R01` to `TRI.R06` and `TRI.A1`.

The stage covers the network only. Scoring belongs to `prd:decision-matrix`. Rows `DN.R091` and `DN.R092` cite a phase 11 to 13 score file, so they have no rule here.

## Where a rule reads

A rule reads the c1v field names and the c1v places, as the source states them. It never reads the nearest field name of an older design shape.

| Place | What it holds | Pointer |
|---|---|---|
| Stage lists | Decisions, constraints and dependency edges. These are the merge targets of `stages.json`, so a change record lands here. | `/decisions`, `/constraints`, `/dependency_edges` |
| Foundations root | Envelope, metrics, DSM, network topology, task coverage, references, agent header, audit rows and the persisted payload. | the root of `decision-network-*.json` |
| Phase documents | Six documents that the c1v agent nests under `phases`. | `/phases/phase_14_decision_nodes`, `phase_15_decision_dependencies`, `phase_16_pareto_frontier`, `phase_17b_sensitivity`, `phase_19_empirical_prior_binding`, `phases_11_13_vector_scores` |
| Standalone documents | Five documents that c1v registers as artifacts of their own. The check finds each one in the copy by its own literal. | `schema_version` `decision_dsm.v1`, `architecture_vectors.v1`, `frontier_mining.v1`. `_schema` `module-4.tradespace-pareto-sensitivity.v1`, `module-4.optimization-patterns.v1` |

Decision nodes, DSM cells and graph edges are elements of the stage lists. A decision node is a decision. A DSM cell and a graph edge are a dependency edge.

## Fail and not run

- A rule over a document the copy lacks is `not_run`. The reason names the rule that fails for the absent document, such as `DN.R093`. That rule is the one that fails.
- A rule over a list that must hold elements is `not_run` when the list is absent or empty. It never passes without looking at an element.
- A conditional rule is `not_run` when the field that decides it is missing. It passes only when the condition is known to be false.
- An optional field passes when absent and fails when present and wrong. Fields with a default in the source are optional.
- A failing nested element reports the ID of its decision, edge or constraint. A rule over another place reports a JSON pointer or the element ID.

## Rule groups

| Rows | What they test |
|---|---|
| `DN.R001` to `DN.R004` | Envelope fields, the phase number, math derivation V2. |
| `DN.R005` to `DN.R037` | Foundations: decisions, alternatives, constraints by kind, metrics, DSM, network, task coverage, topology. |
| `DN.R038` to `DN.R057` | Phase 14 nodes: IDs, criteria, scores, priors, utility. `DN.R056` is the F7 sum. |
| `DN.R058` to `DN.R071` | The DSM and the dependency graph: cells, self-loops, pairs, acyclic, endpoints. |
| `DN.R072` to `DN.R090` | Phase 16 vectors and Pareto frontier. `DN.R089` and `DN.R090` recompute F8 and F9. |
| `DN.R093` to `DN.R111` | Tradespace: architectures, Pareto analysis, fuzzy set, mining, structure, sensitivity. |
| `DN.R112` to `DN.R118` | Frontier mining table. |
| `DN.R119` to `DN.R137` | Optimization patterns. |
| `DN.R138` to `DN.R150` | Phase 17b sensitivity and phase 19 prior binding. |
| `DN.R151` to `DN.R171` | Engine tree shape and the twelve engine decisions, found by `target_field`. |
| `DN.R172` to `DN.R187` | Agent header, phases holder, audit rows, six phase schemas, the persisted payload. |
| `DN.R196` to `DN.R202` | Method note text: architecture count, exclusion, utopia point, main effect, metric count. |

Rows with no rule are listed in `NO_RULE` in the script, with the reason for each.

## Rules the plan adds

- `DN.A1`. Every decision has at least one dependency edge, as `from` or as `to`. No pinned schema names a mark for an independent decision, so no mark exempts one.
- `DN.S1` and `DN.S1.root`. The copy against `references/decision-network-foundations.schema.json` through `zod_view`. Unknown keys are ignored. A decision or constraint failure reports its ID. Every other failure is a root problem.
- `TRI.A1`. Every decision of the upstream decision-network copy has a triage row whose `decision_id` is its ID. Its `guide_row` is its rule ID.

## Triage rows

No c1v schema defines a triage artifact. `TRI.R01` to `TRI.R04` take their fields from `decisionOrganizationEntrySchema`, `TRI.R05` from the order check, and `TRI.R06` from the method note text that names `decide_order`. `TRI.R07` to `TRI.R12` name no field, so they have no rule.

## Records of a change

`apply` accepts the IDs `DN.<n>`, `EDGE-<n>`, `C<nn>`, `DNRA.<CR>` and a stage effect. `C<nn>` needs two digits, as the baseline `C01` to `C11`, so it differs from the decomposition clusters `C1` to `C8`. The audit row `AUD.DN.<n>.<k>` is accepted too, and its target is live. So are `P15N.DN.<n>` and `DSMN.DN.<n>`, add or retire only, and their targets are live. The triage script accepts `TRI.DEC-<n>`, `TRI.<CODE>.<n>` with capital letters in `<CODE>`, and a revise or retire of a bare `DEC-<n>`. It refuses a bare new `DEC-<n>`, because the requirements stage owns that ID.

A change that adds one decision carries these records, and the test class `FoldPath` folds them:

- `DN.<n>` with scores, so `DN.R176` needs one audit row for each score. `AUD.DN.<n>.<k>` lands in `/decision_audit`.
- One edge `EDGE-<n>` that names the decision, or `DN.A1` fails.
- A revise of the decision the edge leaves, because `DN.R050` compares its `dependency_edges` list with the outbound edges. Without it the stage count rises by one.
- A triage row `TRI.DEC-<n>` with `decision_id` set to the new decision, or `TRI.A1` rises by one.

`DN.R064` and `DN.R071` judge an edge against the `nodes` lists of the DSM and phase-15 documents. A new decision joins both lists through `P15N.DN.<n>` and `DSMN.DN.<n>`, so the set above also carries those two records. The copy of the first design the skills ran on holds neither document, so both rules are not run there.
