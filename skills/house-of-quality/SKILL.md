---
name: house-of-quality
description: Build a requirement-linked House of Quality from a verified architecture decision network, constants, budgets, and performance evidence. Produce engineering targets, signed relationships, tradeoffs, sensitivity, and an inspectable reader. This workflow does not implement the product.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# House of Quality

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

Translate customer performance criteria into measurable engineering characteristics for the selected or recommended architecture.
Keep the architecture's approval state and unresolved constraints visible throughout the output.

## Inputs and authority

Read project rulings, vocabulary, requirements, constants, budgets, and architecture decisions before authoring targets.
Use current function, interface, and risk allocations to explain engineering responsibility and verification scope.
Verify pinned source hashes and exact records with [the shared evidence checker](../../scripts/check-evidence.py).
Read [requirements](../requirements/SKILL.md) for its manifest and evidence contract.

When work has a coordinator release marker, verify that marker and the referenced output hash before finalizing architecture-dependent choices.
Prepare criteria and source inventories while waiting. An interim architecture file does not satisfy that dependency.
An unapproved spec supplies proposal context only. Accepted starting values are not measured performance.

## Analysis

Give every current nonfunctional requirement an inclusion or exclusion disposition with a reason.
Derive solution-independent performance criteria from included requirements. Preserve original requirement IDs and exact source pointers.
Normalize criterion weights to one. Record their basis and test plausible alternatives when weights are judgmental.

Derive each engineering characteristic from a specific architecture decision property or a named constant.
Define its measurement boundary, unit, direction, owner, and observable acceptance method.
Keep accepted targets, proposed design settings, external limits, and observed results in separate fields.
Preserve comparators and valid ranges. An at-most-one effect limit permits zero and does not require one successful effect.
Read complete parameter policies before declaring units unresolved. A legacy field name may conflict with its adopted definition.
Account for every parameter and budget, including settings that constrain testing rather than constitute engineering characteristics.

Use signed relationship marks from -2 through +2. Explain each nonzero mark relative to the characteristic's direction.
Represent the full criterion-by-characteristic grid. Zero means no asserted material effect, not measured independence.
Do not invent relationships to satisfy a density threshold.
Calculate positive importance, negative magnitude, and total absolute importance independently for every characteristic.
Check that positive plus negative equals total. Record net importance separately.

Record roof pairs once, with ordered IDs and a rationale. Preserve asymmetric influences explicitly where the schema permits.
Estimate difficulty and cost using a disclosed ordinal rubric. Those scores are not labor hours, prices, or benchmarks.
Reconsider relationships after estimating difficulty and cost. Record changes, or explain why no change was justified.
Discuss the highest-ranked targets and trace contingencies through affected characteristics, budgets, and pending decisions.

## Evidence limits

Benchmark only comparable units, workloads, boundaries, dates, and measurement methods.
Use current primary documentation for changing provider claims, with captured source identity and retrieval date.
Provider guarantees and documented capabilities are not observed application performance.
Use null plus a reason for unavailable observations. Do not invent competitors or satisfaction scores to fill a template.
If a legacy schema forbids honest unknowns, disclose the exception and validate a named local profile.
Never claim engine execution, database provenance, or full-schema conformance without running the corresponding process.

## Verification and delivery

Generate JSON, Markdown, and HTML from one dataset using the project's existing rendering workflow.
Refuse timestamp collisions. Preserve previous outputs and unrelated edits.
Validate IDs, links, matrix dimensions, coverage, normalized weights, signed arithmetic, target units, and dependency propagation.
Test missing denominators, unknown limits, inclusive boundaries, and dimensional conversions in new calculation code.
Business days and local calendar days require a calendar and timezone. Never replace them with fixed elapsed seconds silently.
Do not sum component percentiles or interpret mean concurrency as a safe peak admission limit.

Publish a candidate manifest with output hashes, validation commands, exceptions, and remaining unknowns.
Inspect rendered output and assert its DOM when authorized. Honor shared-browser ownership when another worker performs that check.
Report whether visual checks, independent review, and runtime measurements occurred.
Design completion does not close risks, approve product policy, or authorize implementation.

## Script

`scripts/house_of_quality.py` owns this stage. `change` calls it in the form of `skills/change/references/stage-contract.md`. It has no older commands. Run it with `python3`, without `-I`.

```
python3 "<this skill's base directory>/scripts/house_of_quality.py" apply --manifest M.json --cr CR-1 --records R.json --out-dir PLANS
python3 "<this skill's base directory>/scripts/house_of_quality.py" check --copy COPY --report REPORT.json --upstream decision-network=COPY
python3 "<this skill's base directory>/scripts/house_of_quality.py" draw --copy COPY --out house-of-quality-<YYYYMMDDTHHMMSSZ>.openflow.json
```

The standard is the c1v module shape `hoq.v1` (the module shape rule). The rules are in `references/checks.md` and the pins in `references/sources.md`. `draw` writes one page with four frames, the roof, the relationship matrix, the importance row and the target row. The matrix frame holds one node per nonzero cell, the roof frame one per pair, and each row frame one per engineering characteristic.
