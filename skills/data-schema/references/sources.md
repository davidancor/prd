# Sources

The `guide_row` of each rule in a report is the rule ID. The source each rule came from stays in the private files of the maintainer.

## Local copies

| Copy | Kind |
|---|---|
| `data-schema.schema.json` | The prd stage schema, `prd.data-schema.v1`. This schema is new and has no external pin. |
| `../scripts/dbml_parse.js` | A short Node file, written new. It loads the DBML parser package and prints what it parsed. |

The check reads the schema through `stage_contract.zod_view`, as every stage does, so unknown keys pass. The report lists the schema under `sources` with its sha256 and an empty commit.

## The DBML parser

`DS.R18` runs the DBML parser package `@dbml/core`, pinned at 12.1.0, through `npx`. Nothing of the package is copied into this skill. The check needs Node and network access the first time `npx` fetches the package.

## What the rules come from

- The first rules carry over the sixteen checks of a hand-built data schema of a client design. Each check was split into rules of one predicate. One of them, that a spec entry matches something, reads the spec, so it is a build refusal.
- More rules come from a review of that schema and from two rulings on its build. One ruling sets one key column rule. The other adds four checks: a real DBML parse, no not-null addition to a built table, every built constraint kept, and every key and index column present.
- The review groups on one fact in one place, on writes with no duplicate guard and on links between two databases each give a rule. The parts that need a reader are listed in `checks.md`.
- The six negative fixtures are made by hand for a made-up bike repair shop. They reproduce six defects of a hand-built schema: a DBML text the parser refuses, a not-null addition, a dropped built constraint, a key to a column that does not exist, a key column that breaks the rule, and a column with no cite.
- No client data is in this skill.

## Inputs of the stage

| Upstream | File of the copy | Read for |
|---|---|---|
| `class-model` | `class-model-v1*.json` | Class, attribute, association, enum and value object IDs. Attribute domain types, multiplicities, personal-data classes and built columns. The writer and reader flows of each class. |
| `requirements` | `requirements-[0-9]*.json` | Requirement IDs, for the cites of standard rules, indexes, checks and marks. |
| `fmea` | `fmea-spec-*.json` | Failure mode IDs, for the cites of standard rules and marks. |
| `decision-network` | `decision-network-[0-9]*.json` | Decision IDs, such as the store decision. |
| `form-function` | any file with `forms`, or `phase_1_form_inventory.forms` | Form IDs, such as the store form. |

The project input `tooling` names the store engine. The stage plan has this stage read a tech stack stage for the store. No tech stack skill exists yet, so the tooling input stands in for it.

The project input `built-inventory` is optional. Its format is in `spec-format.md`.
