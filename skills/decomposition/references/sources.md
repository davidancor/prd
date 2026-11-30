# Sources

The decomposition plane file follows a c1v schema at commit `cfa37cd7`. The check reads the local copy below and never a c1v checkout.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copy

| Copy | SHA-256 |
|---|---|
| `references/decomposition-plane.schema.json` | `523b76e51d44b0fc6b04fb568e61901d9cd6de226930dc17b7a9463643637f66` |

prd copy. It departs from c1v cfa37cd7 by the edits of 2026-11-17.

- `check` validates the plane file against the copy with `jsonschema`, as rule `DEC.S1`. The report `sources` carries the path, the commit and the hash.
- `apply` validates a cluster record body against the `level_1_clusters` item of the same copy.
- The generated schema refuses unknown fields, and the Zod source strips them. Every rule that reads the copy goes through `zod_view`, which ignores unknown keys. `DEC.R27` has no rule for that reason.
- The Zod `superRefine` rules are not in the JSON file. Checks P6, P7 and P12 cover them.
- The older `check` and `build` commands read the same copy and need no checkout. No command runs `scripts/zod-check.ts`.
- To take a new upstream schema, copy the generated file, record its commit and hash here, set `SCHEMA_COMMIT` in `scripts/decomposition.py`, and rerun `scripts/test_decomposition_contract.py`.

## The functions file

`decomposition-functions-v1.json` carries `_schema` `prd.decomposition-functions.v1`. It belongs to this skill and has no c1v schema. Its fields are in `references/spec-format.md`. `apply` checks a function record against that list, and checks P1 to P14 cover the rest.

## G-1 rules

The rules `DEC.R01` to `DEC.R38` read the copy above. The literals they need are in the table of `scripts/decomposition.py`. `DEC.R35` checks the `formula`, `kb_source` and `kb_section` of the sum derivation and the Boothroyd-Dewhurst derivation. The Zod source does not enforce those fields, and the method note does.
