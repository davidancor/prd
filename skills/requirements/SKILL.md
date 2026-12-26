---
name: requirements
description: Extract or revise functional and nonfunctional requirements from use-case behavior, FMEA and data flows, then define their constants and budgets. Use for traceable shall statements, acceptance checks, numeric targets, or applying approved choices to an existing requirements package. Architecture allocation and implementation are later work.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Requirements, constants and budgets

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

Turn behavior into testable obligations, then define the values those obligations need.
Use the same skill to update the package when its sources or approved decisions change.
The model authors the obligations and explanations. Source checks do not decide their meaning.

## Inputs and authority

Read the project's authoritative scope, vocabulary, rulings and selected source versions first.
Inputs are UCBD behavior records, data flows, available N² and FMEA evidence, and any separate build checklist.
For a revision, also read the earlier requirements, ID registry, constants, budgets and unresolved decisions.
Use [activity-diagram](../activity-diagram/SKILL.md) when the behavior itself still needs authoring.

Work from the requested sources. Keep absent inputs and source conflicts explicit.
Do not replace missing UCBD behavior with FMEA hypotheses or implementation guesses.
A missing risk source limits quality derivation. It need not prevent extracting available functional behavior.

Use the requested output directory. Otherwise create a new timestamped folder under `plans/system-design/`.
Preserve the previous package and source files.

## Workflow

1. Pin sources and inventory their system steps, alternatives, outcomes, open questions, risks and controls.
2. Read [the extraction contract](references/extraction.md). Author atomic obligations with exact sources and observable acceptance checks.
3. Derive quality constraints and trace every risk and build control to requirements or an explicit scope disposition.
4. Read [constants and budgets](references/constants-budgets.md). Define required parameters and calculations without inventing accepted values.
5. On a revision, read [applying decisions and source changes](references/updates.md). Preserve identities and record scoped changes.
6. Validate source references, coverage, ID continuity, dependencies, arithmetic and consistency across all output tables. For a fresh package, run `python3 "<this skill's base directory>/scripts/requirements.py" check --package <folder>` as [the extraction contract](references/extraction.md) describes.
7. Hand the package to an independent reader, as the same file describes. Record the read in `verification.json`. Rows that no reader covered stay a gap.

Do not require a new approval merely to perform an update already authorized by the user.
An authorization to update documents does not supply an undecided business value.

## Output contract

| Artifact | Purpose |
|---|---|
| `requirements.json` | Functional and nonfunctional rows, source references, acceptance checks, dependencies and evidence roles. |
| `functional-requirements.md`, `nonfunctional-requirements.md` | Readable tables generated from those same rows. |
| `constants.json`, `budgets.json`, `constants-and-budgets.md` | Parameter definitions, evidence, calculations, missing inputs and owners. `interface-matrix` reads `parameters` of `constants.json`, each with `id`, `value` and `requirement_ids`, and reads `requirements.json`. |
| `decisions.json` | Named unresolved choices, recommendations and scoped approval records. |
| `id-registry.json`, `coverage.json` | Identity history and dispositions for source units, risks and controls. |
| `source-manifest.json`, `evidence.json`, `verification.json` | Source pins, exact references, performed checks and limits. |
| `changes.json` | Revision-only before/after values, reasons and authorizing evidence. |

If an existing package separates these fields across more files, preserve its contract and identifiers.
Generate JSON and readable tables from one authored dataset. Avoid independent copies that drift.
Use the project's existing HTML workflow when a reader is requested.

Run [the shared source checker](../../scripts/check-evidence.py):

```sh
python3 "<this skill's base directory>/../../scripts/check-evidence.py" source-manifest.json evidence.json
```

The manifest uses `sources: [{path, sha256}]`.
Evidence uses `{references: [{owner, artifact, pointer, expected?, quote?}]}`.
Paths resolve relative to the manifest. JSON pointers identify exact records, fields, steps or branches.
Pin binary originals alongside extracted text when citing PDFs or spreadsheets. Reference the pinned extraction for exact text.
The checker verifies pins and references. Semantic coverage, numeric reasoning and acceptance quality still require review.

## Completion

Report requirement counts, unresolved choices, source gaps and which checks actually ran.
Keep behavior status, policy approval, evidence quality and implementation verification separate.
A settled obligation can remain unimplemented. An approved target can remain unmeasured.
Source or planning checks never establish runtime effectiveness.
Do not proceed to form-function mapping or implementation unless the task includes that work.


## In a change

The contract is `../change/references/stage-contract.md`. The owning script is `scripts/requirements.py`. It has `apply`, `check` and `draw`.

```sh
python3 "<this skill's base directory>/scripts/requirements.py" apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
python3 "<this skill's base directory>/scripts/requirements.py" check --copy <merged copy> --report <report.json> --upstream data-flows=<copy> --upstream use-case-behavior=<copy>
python3 "<this skill's base directory>/scripts/requirements.py" draw  --copy <merged copy> --out requirements-<stamp>.openflow.json
```

- A fresh package uses the rows of `references/extraction.md` (`id`, `statement`, `acceptance_check`) and `check --package` judges them. A record added to an existing design in a change is written in the c1v module-2 shape: `req_id`, `text`, `requirement_class` and the fields of `references/sources.md`. `apply` refuses a change record in the fresh-package shape and names each missing c1v field. Each record also has its up-links to behavior, failure mode or interface records.
- Decisions such as `DEC-100` sit in this stage and are not requirements.
- `check` runs one rule for each G-1 row of the `requirements` section, under the row id, such as `REQ.R012`. It judges the c1v module-2 shape: `req_id`, `text`, `requirement_class`, `constant_name`. A field the package names differently is a missing field.
- `REQ.S1`, `REQ.S2` and `REQ.S3` validate the requirement rows, the NFR rows and the constant rows against pinned c1v schemas. `references/sources.md` lists each pinned file with its commit and hash.
- A rule does not run when the copy lacks the artifact it reads, such as the final review or the engine evaluation. It is then a counted failure marked `not_run`.
- `draw` writes one page, one frame per requirement class (or per use case when no row has a class) and one node per functional requirement, labeled with its ID.
