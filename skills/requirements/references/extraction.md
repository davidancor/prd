# Extracting obligations

## Functional requirements

Extract every System step from the main flow and alternative flows.
A row expresses one specific `The system shall ` obligation and its observable acceptance check.
Human and provider steps remain external dependencies. Do not turn them into guarantees by our system.
For external calls, acceptance checks observe the system boundary and treat provider responses as inputs.
Guaranteed external delivery requires supporting contract evidence.

Preserve outcomes as acceptance assertions.
If an outcome implies missing System behavior, identify that derivation and its source explicitly.
Do not promote every precondition, note or external outcome into a new requirement.
When the user requests outcome-derived obligations, include them with that origin recorded.

Split independent verbs. One operation with several fields or destinations may remain one obligation.
Keep conditions from the source branch attached to the applicable requirement.
Do not discard a useful obligation because its branch position remains unresolved.
Track that placement question separately unless it changes the obligation's actual meaning.

Repeated occurrences of the same proven behavior may share an ID with all source references retained.
Similar wording with different actors, guards, objects or scopes stays separate until equivalence is established.
Shared includes reference the shared requirements. They do not produce unrelated duplicate definitions.

## Requirement row

| Field | Required meaning |
|---|---|
| `id` | Stable requirement identity. Preserve the project's existing namespace. |
| `statement`, `abstract_function_name` | One formal obligation and a technology-neutral verb-object function name. |
| `scope`, `origin` | Applicable actor, object, condition and whether extracted or derived. |
| `source` | Exact artifact and pointer per source occurrence, with verbatim source text when useful. |
| `acceptance_check` | Observable input, action and expected outcome or invariant. |
| `status`, `pending_decisions` | Settled behavior or dependencies on named unresolved choices. |
| `review_state`, `implementation_state` | Approval and execution evidence, recorded separately. |

For a new local review, FR and NFR namespaces are acceptable.
When a requested importer requires `UCxx.Rxx`, validate an explicit export mapping without changing established IDs.
The richer review package is a standalone review artifact.

## Quality requirements and risk evidence

Derive nonfunctional constraints from obligations, data flows, interfaces, failure consequences and required controls.
Each derived row identifies its supported functional requirements and the exact evidence that motivates it.
Classify performance, reliability, capacity, security and other quality concerns by their actual acceptance condition.

A mitigation that adds new behavior is a functional candidate, not automatically a nonfunctional requirement.
Additional behavior outside the selected use cases needs an explicit scope disposition.
Keep residual risks and build-checklist controls as different evidence kinds, even when their IDs share a prefix.
A Method cause moved to a checklist still retains its control and proposed test.
Risk ratings, adjusted ratings and effort estimates cannot substitute for acceptance criteria or measured service targets.

Preserve original detection text as source evidence. Judge whether it can actually prove the linked requirement.
One narrow control test may support only part of a broader quality obligation.
Record the remaining verification gap instead of claiming complete coverage.

## Coverage ledger

Map every main and alternative System step to requirement IDs or a documented disposition.
Retain every outcome assertion, include occurrence and original open question.
Every risk and build control receives linked requirements or an explicit unresolved scope disposition.
An excluded or retired source remains visible with its reason and previous identity.
Do not silently create use cases to close coverage gaps.

Map unanswered questions to named decisions with owners and source references.
Only dependencies affecting the obligation block its settled status. Related questions remain visible separately.
Do not clear a blocker because another decision on the same source row was accepted.

## Validation

Check exact source pointers and hashes, unique IDs, resolving decision links and complete source coverage.
Check that every active requirement has an observable acceptance condition.
Review atomicity and semantic equivalence manually. A conjunction count cannot decide either.
Run negative cases for stale inputs, missing references, reused IDs and unsupported external guarantees.
Compare a revision with the prior ID registry before publishing it.

The method follows phases 6 and 7.
Phase 6 extracts the requirements table, and phase 7 audits the requirements rules.
Their runtime schemas are narrower than this review format. Inspect the requested importer before exporting.
