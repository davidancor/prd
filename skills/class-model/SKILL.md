---
name: class-model
description: Build, check or redraw domain classes from data flows, functions and use cases. Use for attributes, operations, associations, enums, value objects, vocabulary and naming rules before the data schema.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Class model

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A class model names the domain classes of a design, what each holds, and which function changes it. It is not the table schema. No attribute holds an SQL type. `data-schema` reads the class model later and adds the physical form.

The agent judges the classes, the owner of each function and the names. The script derives everything the upstream stages already hold, and checks the result.

## Inputs

- Data flows from `data-flows`: flow IDs, payload fields, `ref<...>` types, `pii_class`, and the `reads` and `writes` records of each flow note.
- Functions from `decomposition` and `ffbd`.
- Use cases from the use case skills, and use case behaviors from `activity-diagram`.
- The built code, as the optional project input `built-inventory`. Without it no class is marked built.
- The user's words on names and owners, quoted in the spec.

The stage plan has the class model read CRC cards. No CRC card skill exists yet. The spec stands in for the cards until one does.

Read `references/spec-format.md` before writing the spec and `references/checks.md` before reading a report.

## Steps

Script paths are relative to this skill folder. Each `<copy>` is the folder `merge.py` writes for that stage, or one JSON file.

1. Write the spec. One class per data flow record, unless the user splits a record. For each function that writes a record, name one owner class and an operation name for its effect on that class.
2. Search the code, the project words and the decision register before a new class name enters the spec. Record where the name comes from in `name_source`.
3. Build into the plans folder. The build writes the JSON, then the markdown from that JSON.
4. Check the JSON with its markdown. Read every failing rule. Fix the spec or the upstream stage, never the output files. Build again into a new file.
5. Draw the JSON, then check again with the drawing.

```sh
python3 "<this skill's base directory>/scripts/class_model.py" build --spec <spec.json> --upstream data-flows=<copy> --upstream decomposition=<copy> --upstream ffbd=<copy> --upstream use-cases=<copy> --upstream use-case-behavior=<copy> [--built-inventory <inventory.json>] --out-dir <plans>
python3 "<this skill's base directory>/scripts/class_model.py" check --copy <plans>/class-model-v1-<stamp>.json --report <report.json> --upstream <stage>=<copy>... [--built-inventory <inventory.json>] --markdown <plans>/class-model-<stamp>.md [--drawing <drawing>]
python3 "<this skill's base directory>/scripts/class_model.py" draw --copy <plans>/class-model-v1-<stamp>.json --out <plans>/class-model-<YYYYMMDDTHHMMSSZ>.openflow.json
```

When a build step cannot resolve what the spec names, the build writes nothing and prints the rule it serves. It never saves a default. A value with no source stays empty and is marked Estimate.

Run the scripts with `python3`, never with `-I`. The check needs `jsonschema` and exits 2 without it.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/class_model.py" check --copy <merged copy> --report <report.json> --upstream data-flows=<copy> --upstream decomposition=<copy> --upstream ffbd=<copy> --upstream use-cases=<copy> --upstream use-case-behavior=<copy>
python3 "<this skill's base directory>/scripts/class_model.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
python3 "<this skill's base directory>/scripts/class_model.py" draw --copy <merged copy> --out class-model-<YYYYMMDDTHHMMSSZ>.openflow.json
```

The project inputs of the check are `built-inventory`, `markdown` and `drawing`. `CM.R32` and `CM.R33` do not run without the markdown and the drawing.

`apply` writes a delta only for a stage that `skills/change/stages.json` lists. The proposed row of this stage is `references/stage-row-proposed.json`. Until the row is in `stages.json`, `apply` validates records and stops with bad input on good ones.

## Outputs

| File | Holds |
|---|---|
| `class-model-v1-<stamp>.json` | The class model, `prd.class-model.v1`, with the hash of the spec and of each upstream copy. |
| `class-model-<stamp>.md` | The same records as tables, built from the JSON. |
| `class-model-<stamp>.openflow.json` | One class drawing scene: a node per class with its attributes and operations, an edge per association, and `source_sha256`. |

Each record has an ID in a field and cites the upstream IDs it came from in fields. `CM.R1` fails a record with no cite.

## Drawing

`draw` writes OpenFlow class DSL and converts it with `stage_contract.scene_from_ofk`. With viewer `openflowkit` and `npx` found, `scene_from_ofk` runs the OpenFlowKit CLI. Otherwise it builds the scene in Python. It needs no paired canvas. It refuses to write a drawing that lost a class, attribute, operation or association ID. With another viewer, add `--viewer <v>` to `draw`, then open the file it writes beside the `.openflow.json`.

Read `openflowkit-ops` before opening the drawing on a canvas. Save an edited drawing under a new name. A valid saved file is not a visual check: open it and look before you report it drawn.

## Report

- Give the verdict and the counts of the report.
- List each failing rule with its evidence, and say whether the fix lands in the spec, an upstream stage or the built code.
- Say which rules did not run, and the input each needs.
- Link the spec, the JSON, the markdown, the drawing and the report with absolute paths.

Rules that need a reader, such as whether a class name says what it holds, are not in this check. `design-review` owns them. `references/checks.md` lists them.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures are a made-up bike repair shop: five upstream copies, a built inventory, a spec and the model it builds. `scripts/fixtures/negative/` holds four hand-made models that each fail one rule.
