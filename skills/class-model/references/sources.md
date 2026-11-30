# Sources

The `guide_row` of each rule in a report is the rule ID. The source each rule came from stays in the private files of the maintainer.

## Local copies

| Copy | Kind |
|---|---|
| `class-model.schema.json` | The prd stage schema, `prd.class-model.v1`. This schema is new and has no external pin. |

The check reads the schema through `stage_contract.zod_view`, as every stage does, so unknown keys pass. The report lists the schema under `sources` with its sha256 and an empty commit.

## What the rules come from

- The first rules carry over the twelve checks of a hand-built class model of a client design. Each check was split into rules of one predicate.
- More rules come from a review of that model and from two rulings on its build. One ruling gives each function one owner class. The other asks for a search before a new class name.
- The four negative fixtures are made by hand for a made-up bike repair shop. They reproduce four defects of hand-built models: SQL column types with no operations, one function copied onto three classes, a kind over the limit, and an operation on a function that does not exist.
- No client data is in this skill.

## Inputs of the stage

| Upstream | File of the copy | Read for |
|---|---|---|
| `data-flows` | `data-flows-v1-*.json` | Flow IDs, payload fields, `ref<...>` types, `pii_class`, and the `use_cases`, `reads` and `writes` of each flow note. |
| `decomposition` | `decomposition-functions-v1-*.json` | Function IDs, names, flows and use cases. |
| `ffbd` | `ffbd-v1-*.json` | Function IDs, and the data flows of their inputs and outputs. |
| `use-cases` | `stage-files.json`, and any file with a `use_cases` list | Use case IDs: canvas nodes `uc<N>` on the listed pages, `use_case` records, and listed use cases. |
| `use-case-behavior` | `use-case-behaviors-*.json` | Behavior IDs, use case IDs and the first precondition and postcondition. |

The project input `built-inventory` is optional. Its format is in `spec-format.md`.

The stage plan has the class model read CRC cards. No CRC card skill exists yet, so the spec stands in for them.

The physical data model is not part of this stage. No attribute holds an SQL type. `prd:data-schema` reads the class model later.
