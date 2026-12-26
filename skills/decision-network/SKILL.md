---
name: decision-network
description: Compare coherent system architectures using requirements, form-function allocations, constraints, dependency graphs, and sensitivity analysis. Produce a provisional architecture and a traceable House of Quality handoff. Use after candidate forms exist, before engineering targets or implementation slicing.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Decision network

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

Read the project authority record before treating any architecture choice as fixed.
Pin current requirements, constants, budgets, functions, candidate forms, interfaces, controls, and pending decisions.
An unapproved specification supplies proposal context only.

## Method

Inspect the available M4 schemas and their method sources before selecting an output contract.
Read the active pipeline ordering and downstream HoQ input contract.
Some older bridge comments call HoQ M5, although current pipelines call it M6.
Follow actual consumers and report this mismatch.

Model categorical decisions with genuine interchangeable implementations.
Coexisting delivery modes, interfaces, and services are collaborators, not rival alternatives.
Keep fixed rulings outside the optimization space.
Every missing alternative needs a substitute or an explicit constrained disposition.

Separate logical constraints, reasonable design preferences, and coupled performance measures.
Record both directional prerequisites and symmetric coupling.
Evaluate complete architecture combinations against constraints before scoring.
Do not infer architecture quality by independently selecting the highest-ranked product at each node.

Use scoped criterion weights with a stated basis and normalized totals.
Distinguish observed measures, documented capabilities, engineering estimates, and unknown values.
Keep hard security and authorization requirements as feasibility gates, regardless of their score weight.
Never substitute invented benchmark values for missing measurements.
For estimated scores, publish the rubric and per-cell rationale.
Calculate Pareto dominance and sensitivity over feasible candidates only.
State enumeration limits and conditions that reverse the recommendation.

## Allocation and handoff

Assign one accountable lead for each requirement and control, or state the unresolved disposition.
Preserve collaborators and original IDs, scope, authority, pending decisions, and execution state.
Ownership does not mean sole implementation or policy approval.
Retain before-and-after owner IDs when correcting upstream gaps.

Resolve technical details within existing authority and cite the ruling or evidence supporting each answer.
Scope deferred product choices to affected capabilities, with explicit revisit triggers and safe current boundaries.
Treat unexecuted verification as acceptance work for the affected implementation, not a blanket design blocker.
Keep historical source statuses separate from effective dispositions. Do not imply new business approval or completed verification.

Hand off the recommended complete architecture, decision assignments, constraints, weights, evidence, and unresolved items.
Provide measurable properties with exact node pointers and links to source parameters and budgets.
Targets retain their approval state and units, including business calendars and elapsed time.
Downstream consumers must pin the released artifact hash before finalizing their output.

## Validation and delivery

Generate JSON and readable reports from one dataset.
Refuse output timestamp collisions and preserve earlier evidence.
Reuse [the shared evidence checker](../../scripts/check-evidence.py) for source hashes and exact references.
Verify identity sets, owner references, option completeness, constraints, dependencies, arithmetic, and unresolved-decision propagation separately.
Test meaningful failure cases when adding a producer or validator.

Use existing schema fragments where a full legacy envelope demands unavailable engine provenance.
Name validated fragments and every compatibility exception.
Never invent engine execution, empirical priors, reviewer consensus, or runtime evidence to satisfy a schema.
Return output paths, checks, hashes, and remaining choices.
Do not implement, deploy, or initiate review rounds unless the task authorizes them.

## Commands

```
python3 "<this skill's base directory>/scripts/decision_network.py" apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
python3 "<this skill's base directory>/scripts/decision_network.py" check --copy <merged copy> --report <report.json>
python3 "<this skill's base directory>/scripts/decision_network.py" draw  --copy <merged copy> --out decision-network-<YYYYMMDDTHHMMSSZ>.openflow.json
python3 "<this skill's base directory>/scripts/decision_triage.py" check  --copy <merged copy> --report <report.json> --upstream decision-network=<copy>
```

Run them with `python3`, without `-I`. The calling form and the exit codes are in `skills/change/references/stage-contract.md`.

The check covers the network only. Every decision needs at least one dependency edge, rule `DN.A1`. Every decision needs one triage row, rule `TRI.A1`.
`references/checks.md` says where each rule reads. `references/sources.md` pins the c1v files the check reads.
`draw` writes one page with one node per decision and one connector per dependency edge.

A first run writes the network file `decision-network-<stamp>.json` with `decisions`, `constraints`, `dependency_edges` and `decision_audit`, and the triage file `decision-triage-<stamp>.json`. The check also reads the documents tagged `decision_dsm.v1`, `architecture_vectors.v1`, `frontier_mining.v1`, `module-4.tradespace-pareto-sensitivity.v1` and `module-4.optimization-patterns.v1`, and six phase documents under `/phases` of the network file. A rule of a document the copy lacks does not run and counts as a failure. Record a section with no source yet in `out-of-scope.json` with `section`, `reason`, `owner` and its rule IDs, as `../change/references/stage-contract.md` says under "Sections out of scope". The check then reports those rules as `out_of_scope`.
