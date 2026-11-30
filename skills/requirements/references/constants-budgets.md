# Constants and budgets

A constant defines a value or rule used by an actual requirement.
A budget expresses an equation, allocation or constraint that relates those parameters.
Keep unrelated project context outside the requirements constants table.

## Parameter record

Record a stable ID, name, definition, units, scope, linked requirement IDs, owner and decision dependencies.
Use names based on meaning, usually `UPPER_SNAKE_CASE`.
Two identical numbers with different scopes or meanings need separate definitions.

Separate `value`, the adopted value, from `candidate_value`, the proposed value.
Store supplied measurements or estimates in `evidence_value` with their source and evidence classification.
An evidence value alone does not populate either policy field.
Unknown values remain null with their missing input and resolution owner named.
A named policy can be a parameter without pretending it is numeric.
Preserve evidence classification: measured, contractual, calculated, estimated, owner-specified policy, proposed or unknown.
Record approval independently. Measured evidence does not automatically define an accepted service target.

Carry authoritative existing choices without reopening them.
When no value is supplied, propose a reasoned candidate only when the task calls for recommendations.
Do not invent spending allowances, retention periods, timeouts or source freshness limits merely to fill cells.
Use project-specific workload and operating assumptions. Worked-example values are never universal defaults.

## Derivation and budget record

Record each formula, operand, unit, source, assumption, dependency and resulting value.
Identify rounding, inclusive boundaries and invalid-input behavior when they affect acceptance.
Link calculations back to their requirements and parameter IDs.
Leave the result null when essential inputs are missing. State what would make it computable.

Check dimensions before arithmetic. Normalize percentages, durations and currencies explicitly.
Do not sum component percentile latencies and claim an end-to-end percentile.
Do not multiply availability figures without stating the dependence assumptions.
Do not turn summed, overlapping FMEA effort guesses into a project schedule or independent-work estimate.
Calculated evidence retains the uncertainty and approval status of its inputs.

For an allocated budget, record the total, allocations, overhead and remaining margin.
Check the chosen aggregation rule and capacity boundary against the modeled path.
For policy constraints, record scope binding, invalidation and recheck conditions alongside the numerical limit.

## Review and output

Every parameter must identify the requirements using it.
Every numerical requirement must identify its parameters or explain why it needs no separate constant.
Every budget reference must resolve. Recompute results using a script or calculator, not prose arithmetic.
Test the normal case, exact boundary, just-over boundary and missing-input case where applicable.
Classify those checks as planning examples until an implementation actually executes them.

Generate the readable review from `constants.json` and `budgets.json`.
Show adopted values, candidates, evidence and pending decisions without conflating them.
Keep decisions on values in the same requirements package.

The source method is the phase 8 constants table specification.
Its older instruction to fill every blank with an estimate does not authorize inventing an accepted target.
An export requiring Estimate/Final fields needs an explicit mapping from this richer review state.
