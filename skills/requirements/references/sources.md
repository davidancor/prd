# Sources

`scripts/requirements.py check` reads the local copies below and never reads c1v. The rules follow the c1v standard at commit `cfa37cd7`.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Schema copies

| Copy | SHA-256 |
|---|---|
| `schemas/phase-0-ingest.schema.json` | `3221036a345070e8615ed0ffa9bd3d198de0803c5688fe4fc6ec64a38cb755f2` |
| `schemas/phase-6-requirements-table.schema.json` | `74ec35cb8ae6516683e591fe357f0b6f584df66db7bf13fece7cfd9a8fe64767` |
| `schemas/phase-7-rules-audit.schema.json` | `8fd3e515d0ab66b91691a0b078753c2acfceac47dc064065e813802b44a22cb3` |
| `schemas/phase-8-constants-table.schema.json` | `b3f0e1ff4285628a2f08aaeb705099cf31c2c54818e32325fbf87890c91dc51d` |
| `schemas/phase-9-delve-and-fix.schema.json` | `dcaff92e8ab34a7a3451c1532147d3769e3694ffcc5477a8f06779ac76614c90` |
| `schemas/phase-12-final-review.schema.json` | `e59b2f85eaa288c25599d089c3ac79fe2394ed722861f263855214fced142239` |
| `schemas/phase-12-ffbd-handoff.schema.json` | `aaa81ed68d3e4acc0808b07eb63236d24cd7013c7a3f85b2ffbc78f8ef37f777` |
| `schemas/requirements-needs-goals.schema.json` | `8910ca6b564a85b3f690873372ebadefa61eb05df4aef1b3be7da5b87d04dbaa` |
| `schemas/nfrs-v21.schema.json` | `8dcae60a9cd40ae79c33e4793f7ab0387852f5bc5335619f54994ec96dbac2e5` |

Eight copies come from the generated c1v schemas. They are prd copies and depart from c1v cfa37cd7 by the edits of 2026-11-17. `schemas/nfrs-v21.schema.json` is generated here from the Zod source with the c1v strict converter, because c1v holds no generated file for it. The exact command stays in the private files of the maintainer.

## Engine copies

| Copy | SHA-256 |
|---|---|
| `engines/m2-nfr.json` | `dd582cbe30905b30496c1b2d250b3751fab927414c400d503ecc1c68163ae3d0` |
| `engines/m2-constants.json` | `0ea64f8feedbdba4919a59ce7a184690c015c57064aa53cee1aacfc1c1a9682f` |

Both are unedited copies of the c1v engine files. `REQ` rules that read decisions take them from these two files.

## Rules the schema cannot hold

Some rules cite c1v TypeScript sources that JSON Schema cannot express, such as the numeric math gate, the engine numeric gate and the `superRefine` of the needs and goals schema. The script encodes them by hand, and the row ID of each rule names the row of the recon that it came from.

## Two patterns the script reads wider than the copies

The `derived_from` branches of type `data_flow` and `fmea` take `^DE\.[0-9]{2}$` and `^FM\.[0-9]{2}$`. The data-flows stage writes `^DE\.\d{2,}$` and the fmea stage writes `^FM\.\d{2,}$`. With the narrow patterns, no requirement could cite a flow past `DE.99` or a failure mode past `FM.99`, and `REQ.R114` could not clear for such a flow. `widen_refs` in `scripts/requirements.py` reads both patterns with two digits or more when it loads a schema. The files in `schemas/` keep their own patterns and hashes.
