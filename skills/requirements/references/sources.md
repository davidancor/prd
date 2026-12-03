# Sources

`scripts/requirements.py check` reads the local copies below and never reads c1v. The rules follow the c1v standard at commit `cfa37cd7`.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Schema copies

| Copy | SHA-256 |
|---|---|
| `schemas/phase-0-ingest.schema.json` | `35a69c64e34f884012bd239c53bf96743ab8ce81decef2879072afaf03939ca0` |
| `schemas/phase-6-requirements-table.schema.json` | `0da2d07cda04e55a01c3db1aeeff3170a2adcdb5b0457190fa5ae1df305aa758` |
| `schemas/phase-7-rules-audit.schema.json` | `fe530ce44fa4fbbeb6715c67d08c5b76853f8552119be38f4330659886b066b8` |
| `schemas/phase-8-constants-table.schema.json` | `40369aae9ca2adc867f61e9776411b66f91a2a8bd354ed36e33b60b6b61506b0` |
| `schemas/phase-9-delve-and-fix.schema.json` | `9e2bca97c738855f91a195fbac3535e15ee05f6774b2db7bd2797d00cadc7627` |
| `schemas/phase-12-final-review.schema.json` | `abb54c302000077feb6b07c15448c5ee4a9efe8c37f4a9e294d30355c6601256` |
| `schemas/phase-12-ffbd-handoff.schema.json` | `faca20ac6586257160aea18fad9200bd5bce7dc945bbdc1da2ea17d35f1b2bda` |
| `schemas/requirements-needs-goals.schema.json` | `1d5d762f1b24cc27522a360e358221950237694870e4dc1de103b5b207fec4f0` |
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
