# Applying decisions and source changes

This is the update mode of the requirements skill, not a separate decision-making skill.
Use it when the user changes a source, approves a recommendation, or asks to apply a recorded ruling.

## Establish the exact change

Read the previous package and its pinned sources before modifying any derived document.
Record the user's actual words or the authoritative ruling, its date and its cited scope.
Keep a model's interpretation of broad approval separate from the user's words.
Resolve material scope ambiguity before treating additional choices as approved.

For each decision, identify the affected requirement, parameter, budget, control and interface IDs.
List exclusions and still-open dependencies explicitly.
An accepted recommendation does not automatically accept unrelated scope, risk scores, effort estimates or implementation claims.

## Apply and preserve

Write a new dated revision. Keep the old package and its identity history.
Update only the fields supported by the source change or approved choice.
Record before, after, reason, source reference and authorizing decision for each changed field.

An approved expiry value updates its named constant and its dependent acceptance conditions.
The affected requirements become settled only when their other behavior dependencies are also resolved.
They remain unimplemented and untested unless separate execution evidence establishes those states.

Keep stable IDs for unchanged obligations. Never recycle an old ID for a different obligation.
Retire removed obligations with a reason. Give genuinely new obligations new IDs.
A source rename or risk/checklist reclassification does not alone justify changing the requirement identity or wording.
Preserve legacy crosswalks when source row IDs change.

When an upstream N² changes, verify interface meaning, endpoint pair and exchange, not just its numeric cell ID.
Report missing coverage and changed meaning. Do not copy stale references into the new package.
Preserve controls and tests when a risk moves to the build checklist.

## Rebuild and verify

Recompute derived constants and budgets whose inputs changed.
Retain an unresolved result when any required input remains unknown.
Update the source manifest, evidence, readable tables, decision links and coverage ledger together.

Check the full old/new identity sets and inspect every changed statement and accepted value.
Verify that unrelated decisions, requirement text and approval states remain unchanged.
Check all remaining blockers before reporting a requirement settled.
Run the source checker against the newly pinned evidence.

Do not rewrite a source model merely because a downstream recommendation mentions it.
If the task authorizes source correction, update it explicitly and record the resulting downstream changes.
Otherwise list that correction as outstanding rather than claiming it happened.

Report what changed, which choices remain open, and whether the package is ready for the requested next stage.
This process keeps the documents consistent with decisions. It does not make product decisions on the owner's behalf.
