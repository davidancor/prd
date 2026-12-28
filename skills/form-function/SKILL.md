---
name: form-function
description: Map system functions and requirements to implementation forms, interfaces and verification owners using FFBD, N² and risk evidence. Use after requirements extraction to prepare architecture choices or slice planning. Preserve unresolved ownership and approval dependencies. This skill does not implement the product.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Form-function mapping

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

Produce an inspectable allocation between required behavior and the components proposed to perform it.
Use the project's existing identifiers, artifact contracts and approved architecture constraints.

## Inputs and authority

Read the project's rulings, vocabulary and selected requirements package before mapping.
Use its FFBD or equivalent function inventory, data flows, N² interfaces, FMEA and separate build controls when available.
Include constants and budgets that constrain candidate forms.
Read the existing schema and generator before writing another implementation.
Use [requirements](../requirements/SKILL.md) when the request includes missing extraction or an authorized decision update.

Separate accepted decisions, documented technical proposals, existing implementation and unsupported candidates.
A contextual quotation does not approve an implementation. Verify fixed choices against the project's actual authority record.
An unapproved spec supplies labeled proposal context only.
Missing inputs limit allocation confidence. Keep gaps explicit instead of inventing behavior or ownership.

## Workflow

1. Pin consumed sources and inventory forms with authority evidence, functions and their source identities.
2. Author mapping judgments separately from deterministic joins. Name primary, collaborating and fallback roles explicitly.
3. Allocate requirements and interfaces using their source links, then carry every unresolved dependency into the result.
4. Assign verification responsibility from each control's actual scope. Compare genuine substitutes for provisional implementation choices.
5. Validate the package, generate readable tables from the same records, and report unresolved choices before downstream slicing.

Read [the allocation contract](references/allocation.md) when authoring or reviewing the map.
A person performing a function is an actor. Name the form they use separately.
Required delivery modes can coexist. A screen and its service are collaborators, not mutually exclusive architectures.
Only interchangeable implementations count as alternatives. Record missing alternatives without creating false rivals.

## Evidence and validation

Preserve requirement and control identities, statements, acceptance checks, scope restrictions and open decisions.
An allocation does not authorize scope, settle a policy or demonstrate control effectiveness.
Pin every consumed source plus the producer and validation schema. Record exact validation commands and output hashes.
Use the project's schema when available. Preserve sidecar fields that its schema does not represent.
For a limited allocation, validate applicable fragments and identify omitted sections. Do not report a full-schema pass.
If a legacy field conflicts with actual provenance, disclose the exception beside the data and in the verification result.
Never describe an interpreter or external service as executed unless it ran.
Local rubric scores are estimates. State the rubric, missing evidence and any unverified citations explicitly.

Reuse [the shared evidence checker](../../scripts/check-evidence.py) for source pins and exact references.
Its manifest and reference contract are documented in [requirements](../requirements/SKILL.md).
Check semantic coverage separately. Matching record counts alone cannot prove correct ownership or complete provider paths.
For new allocation logic, test a scoped exchange, an ambiguous owner, aggregate endpoints and a restricted control.
Validate before publication and refuse an existing output timestamp. Repeated execution must preserve prior evidence.
Use the project's existing HTML workflow when requested. Verify a rendered changed region and DOM assertions.

## Completion

Return links to the map, allocation reader, source evidence and check results.
Report unresolved requirement owners, control owners, alternative gaps and open policy dependencies separately.
State whether independent review ran and which findings remain.
The output supports a later architecture decision or slice plan. It does not approve either one automatically.


## In a change

The contract is `../change/references/stage-contract.md`. This stage's owning script is `scripts/form_function.py`. It has `apply`, `check` and `draw` and no older command. Its rules and their sources are in `references/sources.md`.

- Every new requirement gets its own allocation record that cites it, such as `ALC.FR-0562`. `FF.A1` fails a requirement that has none.
- `../change/scripts/check.py` T7 fails a requirement that no form-function record cites. The rule is `must_be_cited_by` in `../change/stages.json`.
- A new concept cell is a record with the ID prefix `MAP.` and the fields `function_id`, `form_id`, `relation` and `basis`. Its ID is `MAP.<function_id>.<form_id>`.
- A new form is a record `FR.<n>` with the fields of the map form: `name`, `kind`, `description` and `realizes_functions`. `FF.A2` fails a form that no concept cell uses.
- A scored cell is `SCORE.<function_id>.<form_id>`, an operand entry `OP.<function_id>.<operand>.<process>`, a decomposition `ALT.<function_id>`, an inventory function `INV.F.<n>` (its element keeps the ID `F.<n>`, which is the ffbd record ID) and a decision audit row `M5-D<nn>`. A collaborating path is `CPATH.<function>.<form>`, a cell basis `CELL.<function_id>.<form_id>` and a form part `PART.<form>.<name>`. `references/checks.md` lists the IDs.
- `draw` writes one page, a frame for each form and a node for each concept cell.
- A first run writes the map `form-function-map-v1-<stamp>.json` and the allocation file `requirement-allocation-<stamp>.json`. The check also reads the documents tagged `module-5.phase-1-form-taxonomy.v1` to `module-5.phase-5-concept-expansion.v1`, `form_function_map.runtime-envelope.v1` and a class template. A rule of a document the copy lacks does not run and counts as a failure.
- A section with no source yet is recorded in `out-of-scope.json` with `section`, `reason`, `owner` and its rule IDs, as `../change/references/stage-contract.md` says under "Sections out of scope". The check reports those rules as `out_of_scope` and the verdict covers the sections present.
- The allocation file holds two lists besides `requirements` and `forms`: `internal_interfaces` and `external_exchanges`. Each item has an `id` and `form_pairs`, the provider form and consumer form of each exchange. The author writes both lists into the file, because `apply` has no record kind for them. The `interface-matrix` build refuses an allocation that lacks either list.
