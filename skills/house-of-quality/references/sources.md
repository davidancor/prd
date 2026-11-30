# Sources

The standard is the c1v module shape `hoq.v1` (the module shape rule, David, 2026-11-15). The flat `qfdSchema` and its generated mirrors get no rule. The rules follow the c1v standard at commit `cfa37cd7`. The check never reads a c1v checkout.

The `guide_row` of each rule in a report is the rule ID. The c1v file and line that a rule came from stay in the private files of the maintainer.

## Local copy

| Copy | SHA-256 |
|---|---|
| `m6-qfd.json` | `2a4abfe3dc125c7d75271b6e629688fd45d9fb144cde7303d302f6d101d81c66` |

`m6-qfd.json` is an unedited c1v engine file. Rules `HOQ.R090` to `HOQ.R093` read it, and the report lists it under `sources` with the hash of the copy at check time.

## Rules written by hand

c1v has no generated JSON Schema for `hoq.v1`. Only the flat `qfd` schemas have one. So each field rule is written by hand from the c1v Zod files, and the whole-copy rule `HOQ.R071` reports the cross-phase check. The Zod files, the c1v agent and the competitive analysis schema are not copied here and the check does not read them. They were hashed at `cfa37cd7`, and the maintainer keeps those hashes.

## Rules from the method notes

The method notes of the c1v standard give rules `HOQ.R095` to `HOQ.R116`. They name no field, so those rules read the fields that the design already holds. `checks.md` lists them.
