# Allocation contract

Preserve the project's schema when one exists. Otherwise use the following fields as a minimal data contract.
Keep additional evidence in a sidecar instead of silently discarding it during schema validation.

| Record | Required information |
|---|---|
| Form | Stable ID, name, responsibility, source and authority status for each material choice |
| Function | Stable source ID, behavior and source pointer |
| Mapping | Function, form, primary/collaborating/fallback relationship and judgment basis |
| Requirement | Source ID, selected functions, proposed owner or candidates, participants, acceptance references and open decisions |
| Interface | Source ID, explicit exchanges, all supported endpoint pairs, evidence and ambiguity |
| Interface list | `internal_interfaces` and `external_exchanges` of the allocation file. Each item holds `id` and `form_pairs`. |
| Control | Source ID, exact test, scoped exchanges, owner or candidates, participants, source scope and decision dependencies |
| Alternative | Function, interchangeable candidate, rationale and evidence. Collaborators belong in mapping records. |
| Verification | Source and output hashes, commands, observed results, unresolved gaps and runtime limits |

## Requirement allocation

Use explicit behavior, use-case and function references before text heuristics.
Retain the original source candidates when a heuristic narrows them. Label the selection unverified until reviewed.
One accountable owner may coexist with several participating forms.
If evidence does not select an owner, use an explicit unresolved record with candidates and a reason.
Function-level participants are possible participants until requirement-specific evidence confirms them.
Cross-cutting requirements need a lead owner or an explicit unresolved disposition, not an arbitrary majority vote presented as fact.

## Interface and control allocation

Read a control's explicit exchange IDs and labels before considering its broader interface.
Match all named exchanges. Partial matches do not justify discarding unmatched scope.
A deployment test on a mixed prospect-and-deployment interface follows the deployment exchange.
A multi-provider flow retains every supported provider path unless evidence excludes one.
Never select the first endpoint merely to make a count complete.

A unique receiving form can be a proposed owner when the test fits its responsibility.
A function's primary form does not automatically own every control. Distinguish the initiating interface from the enforcing service.
Multiple receivers leave ownership unresolved unless separate evidence selects accountability.
Retain other relevant endpoints as participants regardless of which form owns the test.
Preserve source scope, source pointers and pending decisions in JSON and readable tables.
Separate policy dependencies from review dependencies and runtime execution status.
A resolved policy can still leave an unreviewed or unexecuted control.

## Quality and alternatives

Record the actual score producer, formula and inputs beside each score or through an explicit shared provenance reference.
Missing flow evidence does not establish low coupling. A rubric estimate does not establish runtime quality.
Keep provider capability claims unverified unless supported by appropriate current sources.
Avoid precise citation locators without checking the cited source.

Approved fixed choices require source evidence. Do not invent alternatives that contradict those choices.
Provisional forms need actual substitutes or an unresolved gap.
A Managed path, a Self-serve path and the connector they configure can all be required simultaneously.

## Acceptance checks

Validate source and output identity sets, unique mappings, valid references and preservation of restricted scope.
Check every covered endpoint against the retained owner and participant set.
Verify aggregate provider paths and controls narrowed to individual exchanges.
Ensure new publication refuses collisions before writing any output.
Render tables from the same allocation records. Check important rows and complete counts in the browser.
Record planning checks separately from runtime evidence and approval.
