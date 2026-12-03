# Sources

The use case behavior file follows the c1v schemas of phases 3, 4 and 5 of the UCBD method. The check reads the local copies and never a c1v checkout.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local schemas

The copies come from c1v commit `cfa37cd79d778854d2f3af6edaef6958569cffed` (`cfa37cd7`).

| Local schema | SHA-256 | Used by the check |
|---|---|---|
| `phase-3-ucbd-setup.schema.json` | `528260d77fae1f99db75985df7c8d492701c2e89d424548d072c0c077f195a39` | rows `R10` to `R16` |
| `phase-4-start-end-conditions.schema.json` | `e4760e4761d874df1f120ce12fd4c3dbc755d698c644a3bb7a675f05aacd7963` | rows `R17` to `R20` |
| `phase-5-ucbd-step-flow.schema.json` | `069af4ae772b7fa440606201e2fb015256dfebf4d9114a707dbd098b89740ef6` | the envelope rows, the step rows and `UCB.S1` |
| `phase-10-sysml-activity.schema.json` | `483f0cbd05ba64c0f22e9d663d060cf06c99f29d8023e72443ebd0e49c819dbd` | not read, because the drawing rows report `not_run` |

prd copy. It departs from c1v cfa37cd7 by the edits of 2026-11-17.

The report `sources` lists the first three copies, which are the ones the check reads, with the commit and the hash. The phase 5 item holds every field of the phase 3 and phase 4 items, and `test_activity_diagram.py` asserts that.

## What the JSON files omit

The generated schemas refuse unknown fields, and the Zod source strips them. The check validates through `stage_contract.zod_view`, which drops that refusal. The Zod `refine` on the step list is not in the JSON file, and rule `UCB.R28` covers it.

## Updating the copies

Copy the new generated files into this folder, record the commit and the hashes here, set `SCHEMA_COMMIT` in `scripts/activity_diagram.py`, and rerun `scripts/test_activity_diagram.py`.
