# UCBD contract

Use this contract when authoring behavior. The existing template and layout rules remain the drawing starting point.

## Sources and coverage

Read the project's authoritative context, use cases, relationships and rulings.
Inspect the matching live document when available. Otherwise identify and hash the selected saved source.
A newer filename alone does not establish authority.
Inventory detailed frames as well as overview pages. Exclude blank templates and inspiration with recorded reasons.

Keep source occurrence IDs separate from shared behavior definitions.
Two views may reference one definition. Similar names alone do not establish equivalence.
For each selected include and extend, preserve its edge identity, direction, condition and source references.
Record implicit relationships as proposals. Do not silently convert them into explicit source edges.

## Behavior record

`behaviors.json` contains a `records` array. Use the following fields.
Preserve an existing compatible format and add missing evidence without renumbering its identities.

| Field | Meaning |
|---|---|
| `id`, `definition_key` | Stable occurrence ID and shared definition identity. |
| `source` | Artifact and JSON pointer, exact source label, and page/frame/node identities when available. |
| `system_boundary`, `primary_actor` | What counts as the system and the actual initiating actor, or null for internal initiation. |
| `trigger` | The sourced event or condition starting this behavior. |
| `preconditions` | Verifiable states, each with `producer_or_external_fact` and its basis. |
| `steps` | Ordered `{id, actor, action, basis}` records. |
| `postconditions` | Observable successful states and handoffs. |
| `includes` | Included record ID, source edge, `call_step`, and placement basis. |
| `alternatives` | ID, source, `guard`, `branch_step`, steps, outcome, rejoin or terminal disposition, and issues. |
| `issues`, `notes`, `status` | Open questions, assumptions, proposals and the review state. |

Exactly one lane is named `The System`.
Assign internal agents and components to that lane while retaining their identities in notes.
Other subsystems can be external only when the chosen boundary places them outside this system.

Each row contains one action by one actor. Separate requests from external responses.
Every System action starts with `The system shall `. External actions use ordinary present tense.
Split separate behaviors. Several fields belonging to one record operation may remain one action.
Describe required behavior without choosing implementation components unless a ruling already fixes them.

A precondition names its producer, an external fact, or a recorded unresolved dependency.
A trigger is an event. It is not interchangeable with the precondition state.
Do not invent timeouts, numerical thresholds, schedules or actors to fill gaps.

## Includes and alternatives

An include references its shared behavior at the actual call step.
When the source gives no position, leave `call_step` null and record the unresolved placement.
A prerequisite completed earlier is a precondition. A later independent goal is a separate use case.

Each alternative retains its original identity and guard.
Name its branch step and either its rejoin step or its terminal outcome or handoff.
Distinguish a known terminal ending from an unknown rejoin. Null alone cannot express both.
Unresolved positions stay null with explicit issues. Proposed placements retain their proposed status.

Keep minor alternatives in notes when readable. Give complex alternatives linked variant frames.
Continue long flows across frames without adding actors or changing their responsibility.
Retain full statements and conditions in the grid when labels need abbreviation.
Do not let a truncated label become the only surviving source text.

## Deliverables and checks

Write behavior JSON and Markdown grids with source links, then the editable diagram document and frame manifest.
The manifest maps each frame to a record, variant and included step IDs.
A coverage ledger maps every selected source occurrence and relationship to an output or an explicit exclusion.
Count source occurrences, shared definitions and diagram frames separately.

Reject duplicate record or step IDs, missing actor/action fields, and references to nonexistent records or steps.
Flag missing conditions, unmarked placement gaps, compound behaviors and unsupported proposed steps.
Check both paths of every drawn guard and each continuation or ending.
Do not label the behavior approved merely because the checks pass.

Use `source-manifest.json` with `sources: [{path, sha256}]` and flattened references in `evidence.json`.
Each reference names `artifact`, `pointer`, and its `owner` record or relationship.
Add `expected` for exact JSON source values or `quote` for a cited text passage.
Pin binary originals alongside extracted text when citing PDFs or spreadsheets. Reference the pinned extraction for exact text.
Paths are relative to the manifest directory unless absolute. JSON pointers use RFC 6901 escaping.

Run with Python:

```sh
python3 <plugin>/scripts/check-evidence.py source-manifest.json evidence.json
```

Return `BLOCKED` when required source material is unavailable or changed against its pin.
Return `ISSUES` when behavior gaps remain. A source-integrity pass does not clear those issues.

## Where the method comes from

The method covers four stages:

- The phase 3 setup document defines the system column and participating actors.
- The phase 4 document defines conditions and prerequisite provenance.
- The phase 5 document defines rows, formal statements and variants.
- The phase 10 document defines the rendering stage.

The content above preserves the working rules when that checkout is unavailable.
These review artifacts are standalone design records.
