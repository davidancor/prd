# Sources

The FFBD file contract follows the c1v standard at commit `cfa37cd7`. No earlier hand-built FFBD is an input or an authority.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `ffbd-v1.schema.json` | `8fe5fca5c59638ae93f34d1c208fa6e14ffed043fd6dd58f8f36f3327683ebe9` |
| `phase-0a-ingest-m2-handoff.schema.json` | `f9fea0d20fbb5d1fe003be13b35482f551fc58ba083f76c51a218468b8e3fdd5` |
| `phase-6-shortcuts-reference-blocks.schema.json` | `1456f8c88c34a0322af141ea64c9a83719c784faade5931a80898c9f8856c59a` |
| `phase-11-ffbd-to-decision-matrix.schema.json` | `52defd83d6f8b50fb088692903a9ed1c7592e9716d38e7a4b6c8d3bdbcc93862` |
| `m3-ffbd.json` | `f56063f8658972128f4a5a14eddb7411b2b2217d1a95a0133ca0370196c8e9b3` |

`ffbd-v1.schema.json` and `m3-ffbd.json` are unedited c1v files. The three phase schemas are prd copies. They depart from c1v cfa37cd7 by the edits of 2026-11-17.

The three phase schemas hold the rules of `FFBD.R40` to `FFBD.R104`. `m3-ffbd.json` holds the values of `FFBD.R105` to `FFBD.R107`.

## How the check uses them

- The contract `check` validates the merged copy against `ffbd-v1.schema.json` with `jsonschema`. It never opens a c1v checkout. The report `sources` lists each copy it read with its commit and hash.
- The generated schema sets `additionalProperties: false` on a function, an arrow, a gate and the file root, and the Zod source strips unknown keys. The copy keeps that setting. Rule `FFBD.S1` and the rules of rows `R01` to `R28` read it through `zod_view`, which ignores unknown keys.
- The older `check` and `build` commands use the same copy in the same view. No command runs `scripts/zod-check.ts`.
- To take a new upstream schema, copy the generated file, record its commit and hash here, and rerun `scripts/test_ffbd_contract.py`.

## Phase document files

A phase document of this stage has no `_schema` literal in c1v, because the phase envelope types `_schema` as a plain string. The check takes the literal from the registry slug, so the document is the one whose `_schema` is `module-3.<slug>`, with or without a trailing `.v1`. The slugs are `phase-0a-ingest-m2-handoff`, `phase-6-shortcuts-reference-blocks` and `phase-11-ffbd-to-decision-matrix`.

## Gate nodes

The schema gives a gate only an `id`, `open_pos` and `close_pos` as free text. The one c1v design that holds a gate names its ends in `arrows` as `<id>.open` and `<id>.close`, and this stage does the same.
