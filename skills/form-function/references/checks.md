# Rule list

The rules are in `scripts/form_function.py`. Each G-1 row of the form-function section has the rule ID `FF.R<nnn>`, which is also its `guide_row`. The c1v `file:line` of each row stays in private files. `FF.A1` and `FF.A2` are the two allocation rules of `references/allocation.md`. `FF.S1` and `FF.S1.root` run the map against the pinned schema, with unknown keys ignored. Sources and the document each rule reads are in `sources.md`.

## Rows with no rule

The table below gives the reason of each row.

| Rows | Reason |
|---|---|
| `FF.R063` | No rule: contradicts the contract's schema rule. The row asks for `additionalProperties: false`. `stage-contract.md` says unknown keys are ignored in every stage. |
| `FF.R004`, `FF.R189` | No field to judge. `nfrIdRegex` has no use site, and the Phase 1 doc names keys that `mathDerivationSchema` lacks. |
| `FF.R167`, `FF.R168` | The signal or the atlas data is in no copy file. |
| `FF.R182`, `FF.R191`, `FF.R207` | They need grammar or a judgment. |
| `FF.R184`, `FF.R187`, `FF.R193`, `FF.R195`, `FF.R196`, `FF.R202`, `FF.R203`, `FF.R205`, `FF.R206`, `FF.R210`, `FF.R212`, `FF.R213` | The source names no field, no shape or no threshold. |
| `FF.R214` to `FF.R238` | Design practices of a Decision Framework list. No field or shape states them. |
| `FF.R239` to `FF.R249` | Not a design rule. |

## Record IDs

A failing element is reported under the ID of the change record that holds it.

| Element | Record ID |
|---|---|
| Form | `FR.<n>` |
| Inventory function | `INV.F.<n>` or `INV.F.<n>.<m>`, the element ID is `F.<n>` or `F.<n>.<m>` |
| Concept cell | `MAP.<function_id>.<form_id>` |
| Scored cell | `SCORE.<function_id>.<form_id>` |
| Operand entry | `OP.<function_id>.<operand>.<process>` |
| Decomposition | `ALT.<function_id>` |
| Decision audit row | `M5-D<nn>` |
| Requirement allocation | `ALC.<requirement id>` |
| Collaborating path | `CPATH.<function>.<form>`, in the allocation file only. No rule reads it. |
| Cell basis | `CELL.<function_id>.<form_id>`, in `/cell_basis` of the allocation file only. No rule reads it. |
| Form part | `PART.<form>.<name>`, in `stage-effects.json`. No rule reads it. |

The merge targets that land these records are proposed in `scripts/fixtures/form-function-merge-targets.json`.
