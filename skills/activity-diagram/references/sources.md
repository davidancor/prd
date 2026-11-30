# Sources

The use case behavior file follows the c1v schemas of phases 3, 4 and 5 of the UCBD method. The check reads the local copies and never a c1v checkout.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local schemas

The copies come from c1v commit `cfa37cd79d778854d2f3af6edaef6958569cffed` (`cfa37cd7`).

| Local schema | SHA-256 | Used by the check |
|---|---|---|
| `phase-3-ucbd-setup.schema.json` | `221c8a9994046a751fed093c18de32dcaa56640e946bcb820222e2e1a0331342` | rows `R10` to `R16` |
| `phase-4-start-end-conditions.schema.json` | `90b839751cb2d602fe20ad8b8ac5bd03051fe4d998621d9461b7b63eef3616f5` | rows `R17` to `R20` |
| `phase-5-ucbd-step-flow.schema.json` | `bec5413904c7138a04505251352f2c7a0f3acee3d21c0cae9000a8476595d8b7` | the envelope rows, the step rows and `UCB.S1` |
| `phase-10-sysml-activity.schema.json` | `b17cf610affea89db804ba6e83c5c2c502850010109957cf40f67983c0d87406` | not read, because the drawing rows report `not_run` |

prd copy. It departs from c1v cfa37cd7 by the edits of 2026-11-17.

The report `sources` lists the first three copies, which are the ones the check reads, with the commit and the hash. The phase 5 item holds every field of the phase 3 and phase 4 items, and `test_activity_diagram.py` asserts that.

## What the JSON files omit

The generated schemas refuse unknown fields, and the Zod source strips them. The check validates through `stage_contract.zod_view`, which drops that refusal. The Zod `refine` on the step list is not in the JSON file, and rule `UCB.R28` covers it.

## Updating the copies

Copy the new generated files into this folder, record the commit and the hashes here, set `SCHEMA_COMMIT` in `scripts/activity_diagram.py`, and rerun `scripts/test_activity_diagram.py`.
