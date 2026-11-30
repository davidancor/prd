# Sources

The check reads the local copies below and never reads a c1v checkout. The rules follow the c1v standard at commit `cfa37cd7`.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `form-function-map-v1.schema.json` | `99db901ac73f83d39ebc2d1cf0b7f46b09aab37d7416e848cb8709452e1faaf9` |
| `engines/m5-form-function.json` | `17b2a35719471900e5c2dadb6d68e18ed41b7c216ea8934d1cb0d900a54ee2f4` |
| `engines/m5-form-function-morphological.json` | `8acd9dbd8123a8a0aca46418ab39267c6ae36952bcd592a35090d188d1bf5dfd` |
| `engines/templates/m5-form-classes.json` | `208afe97a1130b395f4928dca8dbcfeef360a93b3414ef3a04444407e3d9d9dc` |

The schema copy is a prd copy. It departs from c1v cfa37cd7 by the edits of 2026-11-17. The three engine files are unedited c1v files.

- The schema is the generated JSON Schema of `module-5.form-function-map.v1`. `FF.S1` and `FF.S1.root` run the map against it through `zod_view`, which ignores unknown keys as the Zod source does. `apply` validates a form body and a concept cell body against the item schemas inside it.
- `FF.R063` has no rule. That row asks for `additionalProperties` false, and the contract says every stage ignores unknown keys.
- The engine files hold the rule trees against which `FF.R150` through `FF.R179` compare an evaluation. The class templates in `templates/m5-form-classes.json` are the trees behind the derived decisions. The static catalog and the morphological file hold the three role decisions and the count decisions.

## Documents the rules read

Each document is found by its `_schema` value, never by its file name.

- Map rules `FF.R001` to `FF.R062` read `form-function-map-v1-*.json` with `_schema` `module-5.form-function-map.v1`.
- Allocation rules `FF.A1` and `FF.A2` read `requirement-allocation-*.json`.
- The form taxonomy rules `FF.R064` to `FF.R084` and `FF.R180` to `FF.R188` read `module-5.phase-1-form-taxonomy.v1`.
- Function taxonomy rules `FF.R085` to `FF.R097` and `FF.R190` to `FF.R194` read `module-5.phase-2-function-taxonomy.v1`.
- Concept rules `FF.R098` to `FF.R119` and `FF.R198` to `FF.R201` read `module-5.phase-3-form-function-concept.v1`.
- Solution-neutral rules `FF.R120` to `FF.R133` and `FF.R204` read `module-5.phase-4-solution-neutral-concept.v1`.
- Expansion rules `FF.R134` to `FF.R149` and `FF.R208` to `FF.R211` read `module-5.phase-5-concept-expansion.v1`.
- Runtime rules from `FF.R150` through `FF.R179` read `form_function_map.runtime-envelope.v1`, the `engine_evaluation` and `payload` of the runtime node.
- `FF.R169` and `FF.R179` also read a class template document, which is a copy file holding `version` and `classes`.

A rule whose document is missing from the copy reports `not_run`. The tag rules fail instead, because they require the document and its tag to exist. They are `FF.R064`, `FF.R085`, `FF.R098`, `FF.R120`, `FF.R134`, `FF.R169` and `FF.R170`. Upstream copies come from `--upstream`: `ffbd` for `ffbd-v1-*.json`, `fmea` for `fmea-spec-*.json` and `requirements` for `requirements-[0-9]*.json`. A rule that reads one reports `not_run` when it is absent.

## IDs that the map records use

A rule on a keyed element reports it under the record ID that names it. A cell is `MAP.<function_id>.<form_id>`, a scored cell is `SCORE.<function_id>.<form_id>`, an operand entry is `OP.<function_id>.<operand>.<process>` and a decomposition is `ALT.<function_id>`. An inventory function record is `INV.F.<n>`, because the bare ID `F.<n>` belongs to the ffbd stage in the same change, and its element keeps the ID `F.<n>`. `apply` refuses a record whose ID differs from the one its body gives. The proposed merge targets for these records are in `scripts/fixtures/form-function-merge-targets.json`.

## Forms in two places

The c1v map keeps its forms in `/phase_1_form_inventory/forms`. A form record of a change merges into `/forms` of the allocation file. `FF.R002`, `FF.R003`, `FF.R025` to `FF.R028` and `FF.R054` judge the inventory forms, then each allocation form whose ID the inventory lacks, so they can only add failures. `FF.R029`, `FF.R051`, `FF.R053`, `FF.R056` and `FF.R062` read the inventory alone, as the Zod refine does, so an allocation form never satisfies them. A cell that names a form missing from the inventory fails `FF.R056`.

## Updating

Copy the new generated schema and engine files, record the commit and the hashes here, set `C1V_COMMIT` in `scripts/form_function.py`, and rerun `scripts/test_form_function.py`.
