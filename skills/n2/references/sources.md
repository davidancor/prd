# Sources

The reusable contract comes from the c1v standard. The older `run2` artifact is not an input or an authority.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `n2-chart.schema.json` | `1c88b0e40f2880e9d69bf12cfe2d78fd33cdc17a2fabd4abaeb9b2a6756e3fc2` |
| `n2-matrix.schema.json` | `1490d299dd0db272fd7af55dae22c56d8e66bc28909a0072aa216a2671f220f8` |

`n2-chart.schema.json` is a prd copy of the schema that the rules `S1` and `K1` to `K16` read. It departs from c1v 1f8088524671d8ca2f049e28d72a332907cec4a3 by the edits of 2026-11-17. It was generated from `n2ChartV1Schema` with TypeScript 5.9.3, Zod 3.25.76 and `zod-to-json-schema` 3.25.1. It allows evidence extensions, as Zod accepts and strips unknown keys.

`n2-matrix.schema.json` is the generated c1v schema at commit `cfa37cd79d778854d2f3af6edaef6958569cffed`, byte for byte. The G-1 rules judge this contract, which is the one on the c1v main branch, and not the unmerged `n2_chart.v1`. `R01` to `R19` take their patterns, enums and required fields from it.

The check reads both copies and never reads c1v. The report lists each under `sources` with its commit. The n2 chart contract is not merged into the c1v main branch, and `cfa37cd7` holds no chart source for it.

To upgrade the chart schema, compare the contract changes, generate the schema again and rerun the regression tests. Never switch a shared checkout to load a schema. Read a revision with `git show`.

## Method notes

Method notes of the c1v standard inform the skill: the named diagonal, the provider rows and consumer columns, paths and loops, the external boundary, distinct fan counts, the hub threshold and the evidence for interface targets. The notes are not part of the pinned schema revision.

## Checks stronger than the historical code

- The c1v validator checks loop continuity and FFBD edge coverage, and the skill keeps both requirements.
- The skill also checks system-flow continuity, isolated functions, duplicate directed cells and the external boundary.
- Native FFBD uses `functions`, `arrows` and `logic_gates`, and the viewer adapter of that branch uses another shape. Default-empty viewer fields can discard coverage evidence, so the skill reads the native shape directly.
- The historical scorer counts `2 * interfaces`, which is not a measured API endpoint count. The skill does not use it.
- Subsystem counts in the prompt are not a method rule. The builder uses the approved or provisional decomposition groups.

This skill conversion makes no production policy write, and no LLM repair call.

## What the rules read

`contract_apply` checks an `IF.NN` record against `n2-matrix.schema.json`. It checks the older kinds against `n2-chart.schema.json`, and then against the fields that the G-1 record rules read. `references/checks.md` lists the kinds.
