---
name: data-schema
description: Build or check relational schemas and DBML from the class model and upstream design. Use for tables, keys, indexes, constraints, retention, cross-store links and safe changes to built databases.
license: MIT
compatibility: Python >=3.10 with jsonschema. Node and npx for DBML parsing. A diagram viewer is optional.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Data schema

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A data schema names the tables of a design, their columns, keys, indexes and constraints, and the database each lives in. It is the physical form of the class model. Every table cites a class or the associations it joins. Every column cites an attribute or a standard rule of the file.

The agent judges the physical choices: the table of each class, the keys, the store of each table and the standard rules. The script derives the rest from the class model and the built code, and checks the result.

## Inputs

- The class model from `class-model`: classes, attributes with domain types, associations with multiplicities, enums, value objects and the flows of each class.
- Requirements from `requirements`, failure modes from `fmea`, decisions from `decision-network` and forms from `form-function`. Standard rules, indexes and marks cite them.
- The store engine, from the project input `tooling`. The stage plan has this stage read a tech stack stage. No tech stack skill exists yet, so a `database` row of the tooling input names the engine, as it does for `coding-guidelines`.
- The built code, as the optional project input `built-inventory`, the same input the class model reads. Without it no table is marked built, and the rules on built tables do not run.
- The user's words on stores and keys, quoted in the spec.

Read `references/spec-format.md` before writing the spec and `references/checks.md` before reading a report.

## Steps

Script paths are relative to this skill folder. Each `<copy>` is the folder `merge.py` writes for that stage, or one JSON file.

1. Write the spec. One table entry per class. A class with a built table keeps that table. Name the database of each table.
2. Write the standard rules: the key column rule, the money unit, the key alias rule, the delete action, the key index, and each column or index that every table of a kind carries. Cite the requirement, decision or built code each one comes from.
3. Build into the plans folder. The build writes the JSON, then the markdown and the DBML from that JSON.
4. Check the JSON with its markdown and DBML. Read every failing rule. Fix the spec, the class model or the built code, never the output files. Build again into a new file.
5. Draw the JSON, then check again with the drawing.

```sh
python3 "<this skill's base directory>/scripts/data_schema.py" build --spec <spec.json> --upstream class-model=<copy> --upstream requirements=<copy> --upstream fmea=<copy> --upstream decision-network=<copy> --upstream form-function=<copy> --tooling <tooling.json> [--built-inventory <inventory.json>] --out-dir <plans>
python3 "<this skill's base directory>/scripts/data_schema.py" check --copy <plans>/data-schema-v1-<stamp>.json --report <report.json> --upstream <stage>=<copy>... --tooling <tooling.json> [--built-inventory <inventory.json>] --dbml <plans>/data-schema-<stamp>.dbml --markdown <plans>/data-schema-<stamp>.md [--drawing <drawing>]
python3 "<this skill's base directory>/scripts/data_schema.py" draw --copy <plans>/data-schema-v1-<stamp>.json --out <plans>/data-schema-<YYYYMMDDTHHMMSSZ>.openflow.json
```

When a build step cannot resolve what the spec names, the build writes nothing and prints the rule it serves. It never saves a default. A value with no source stays empty and is marked Estimate.

Run the scripts with `python3`, never with `-I`. The check needs `jsonschema` and exits 2 without it. The DBML parse needs Node and `npx`. Without them `DS.R18` is reported as not run, never as a pass.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/data_schema.py" check --copy <merged copy> --report <report.json> --upstream class-model=<copy> --upstream requirements=<copy> --upstream fmea=<copy> --upstream decision-network=<copy> --upstream form-function=<copy>
python3 "<this skill's base directory>/scripts/data_schema.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/scripts/data_schema.py" draw --copy <merged copy> --out data-schema-<YYYYMMDDTHHMMSSZ>.openflow.json
```

The project inputs of the check are `built-inventory`, `tooling`, `dbml`, `markdown` and `drawing`. The export rules do not run without the export files.

`apply` writes a delta only for a stage that `skills/change/stages.json` lists. `references/stage-row-proposed.json` holds the row, the edges and the merge targets this stage needs there.

The change record of a database carries the prefix `DS.`, as in `DS.DB.main`. The element in the file keeps `DB.main`. `ffbd` holds `DB.<name>` records too, and `change` allows a record ID once in a change. `apply` refuses the bare form and names the prefixed one.

## Outputs

| File | Holds |
|---|---|
| `data-schema-v1-<stamp>.json` | The data schema, `prd.data-schema.v1`, with the hash of the spec, of each upstream copy and of each project input. |
| `data-schema-<stamp>.md` | The same records as tables, built from the JSON. |
| `data-schema-<stamp>.dbml` | The tables, keys and indexes in DBML, built from the JSON. SQL comes from the JSON, never from this file. |
| `data-schema-<stamp>.openflow.json` | One ER drawing scene: a group per database, an entity per table, an edge per key and a dotted edge per link between two databases, and `source_sha256`. |

Each record has an ID in a field and cites the upstream IDs it came from in fields. `DS.R1` fails a record with no cite.

The root keys `standard_rules`, `money_minor_suffix` and `fk_alias` keep their shape. `coding-guidelines` reads the names they set.

## Drawing

`draw` writes OpenFlow ER DSL and converts it with `stage_contract.scene_from_ofk`. With viewer `openflowkit` and `npx` found, `scene_from_ofk` runs the OpenFlowKit CLI. Otherwise it builds the scene in Python. It needs no paired canvas. It refuses to write a drawing that lost a table, column, key or link ID. With another viewer, add `--viewer <v>` to `draw`, then open the file it writes beside the `.openflow.json`.

Read `openflowkit-ops` before opening the drawing on a canvas. Save an edited drawing under a new name. A valid saved file is not a visual check: open it and look before you report it drawn.

## Report

- Give the verdict and the counts of the report.
- List each failing rule with its evidence, and say whether the fix lands in the spec, the class model, an upstream stage or the built code.
- Say which rules did not run, and the input each needs.
- Link the spec, the JSON, the markdown, the DBML, the drawing and the report with absolute paths.

Rules that need a reader, such as whether two tables record one event, are not in this check. `design-review` owns them. `references/checks.md` lists them.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures are a made-up bike repair shop: five upstream copies, a built inventory, a tooling input, a spec and the schema it builds. `scripts/fixtures/negative/` holds six hand-made negatives that each fail one rule.
