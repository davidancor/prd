# FMEA checks

## Verdicts

`BLOCKED` means an input is missing, is the wrong kind of file, or a command would overwrite a file. Exit code 2.
`ISSUES` means the register was built and at least one check failed or has a gap. Exit code 1.
`PASS` means every data check passed. Exit code 0. Drawing checks R1 to R3 stay separate.

Fix the rows or the inputs. Never weaken a check or delete a target to reach `PASS`. An honest `ISSUES` with its reasons is a finished run.

## Data checks

| Id | Check | Why it exists |
|---|---|---|
| S1 | The register matches the pinned `fmea-early.v1` schema. No validator installed reports `GAP`. | The register feeds requirements synthesis in that shape. |
| K1 | Inputs match the hashes pinned at `init` or `add`. | A register built on an older N² pointed 41 of 41 interface rows at the wrong cell. |
| K2 | Every target and exchange resolves in the pinned N² and FFBD. | A row cited an exchange its cell did not carry. |
| K3 | Every leaf function, cell exchange, external exchange and loop has a rated active row, a build checklist item, or a `no_credible_failure` entry whose sentence is part of the baseline. | Two cells and four control labels had no row and nobody saw it. |
| K4 | No target is parked in `gaps`. Reports `GAP`. | A parked target stays visible until it has a row. |
| K5 | Severity is 1 to 4, likelihood 1 to 5, detectability 1 to 5 on every active row. | |
| K6 | The five text fields are filled, each score has a basis of six words or more, and detection by an outside report scores 4 or 5. | A row scored D3 while its own effect said the client would be the first to notice. |
| K7 | The baseline is stated. | Likelihood was rated for a worst case, not for the product as it ships. |
| K8 | No two rows on one target share a cause. | A new row repeated three existing ones. |
| K9 | No block scoring: under half the rows share one S, L, D set, no likelihood basis repeats more than twice, most rows do not rest one likelihood on four or fewer assumed shares, and no adjusted basis sits on every row. | Six new rows all came out at RPN 6. |
| K10 | Owner words on a row are verbatim and also in the rulings file. | His ruling is the authority for the changed score. |
| K11 | An independent reader has judged every active row. Reports `GAP`. | A fresh reader found faults in five of six rows their author had passed. |
| K12 | RPN is severity times likelihood and the band follows the scales file. | |
| K13 | With `check --register`: the register holds exactly the rated active rows of the spec. | |
| K14 | Every rated active row has a corrective action, the risk after it, and its effort. The adjusted severity and likelihood stay at or under the current ones, and `adjusted_basis` has six words or more. | The FMEA sheet reads these columns. A corrective action cannot raise the risk. |
| K15 | Every active row names its cause source: `Man`, `Machine`, `Method`, `Material` or `Environment`. A `controllability`, when set, is `preventable`, `recoverable` or `operator_owned`. | A register whose causes are all `Method` shows the walk of the five sources was skipped. |
| K16 | Every build checklist item has a corrective action and a detection method. | The action says what the code must do and the method is its test. |

K6 reads the detection method and the detectability basis for these words: customer report, client report, complain, dispute, client asks, customer asks, sender asks, recipient asks, external party, incident. Any of them with a detectability under 4 fails.

The script derives coverage, counts, sources and bands. It never trusts a number typed into the spec.

## What the checks cannot see

K3 proves a row exists for each exchange. It does not prove the row describes a failure of that exchange. That judgment belongs to the independent reader, and K11 only records that it happened.

## Contract form

`check --copy <copy> --report <report.json> --upstream n2=<copy> --upstream ffbd=<copy> --upstream data-flows=<copy> [--scales <file>] [--rulings <file>]` runs every data check on the merged copy and writes one report. The rule ID is `FMEA.<check id>`. The `guide_row` of each rule is its rule ID. The G-1 rules are `FMEA.R<nnn>`, and the c1v source line of each row stays in private files.

The three inputs come from the upstream copies. The script opens no path pinned in the spec. A project file in neither copy comes from a flag.

| Rule | Class | Notes |
|---|---|---|
| `FMEA.PINS` | stage | Replaces K1. Evidence is the name of each input whose pinned hash differs from the upstream copy: `n2`, `ffbd`, `flows`, `scales`. The pins of a spec are old after any upstream change, so this rule fails then by design. The `scales` pin is compared only when `--scales` is given. |
| `FMEA.K2` `K5` `K6` `K6B` `K8` `K10` `K14` `K15` `K16` | record | Evidence is the full list of failing row IDs. Rows of the open change fail the record rule. Every other row fails `<rule>.baseline`. |
| `FMEA.K3` `K4` `K7` `K9` | stage | Evidence is the old problem list. |
| `FMEA.K11` | stage | An old `GAP`. Evidence is the old problem text, one item, so a new unreviewed row does not raise the count. |
| `FMEA.K13` | record | In the contract form the register is built in memory from the spec. Evidence is each rated active row the register cannot hold, such as a mitigation with no `summary`. |
| `FMEA.S1` | record | The in-memory register against the pinned schema. Evidence is each row ID with a schema error. `FMEA.S1.root` is a stage rule for errors that belong to no row. |
| `FMEA.K12` | record | RPN and band of the in-memory register. One function builds and rates that register, so this rule always passes. A scales file with a hole fails `FMEA.S1` instead. |
| `FMEA.K6B` | record | An active rated row has a basis sentence of six words or more for each of its three scores. K6 is the nearest older check. K6B is the basis part of K6 and nothing else. It was `FMEA.R1` until the G-1 rules took the `FMEA.R<nnn>` IDs. It is a data rule and not the drawing check R1 below. |

A rule that could not be judged is reported with `not_run` and the reason as its one evidence item. The rule IDs stay the same as in a run that judged them.
- Without `--scales`, `FMEA.S1`, `FMEA.S1.root` and `FMEA.K12` are not run. The register has no bands.
- Without `--rulings`, `FMEA.K10` is not run when a row holds owner words and the spec names a rulings file.

`FMEA.K4` and `FMEA.K11` are old `GAP` results. They are not `not_run`. The script judged them and found the gap. K4 lists targets the author parked. K11 lists rows no independent review names. A rule that ran and failed never carries `not_run`. A missing `jsonschema` module exits 2.

`fmea-residual-risks-*.json` is read by the G-1 rules below. `stages.json` has no merge target for it yet. `scripts/fixtures/fmea-merge-targets.json` proposes one.

## G-1 rules

49 rules, `FMEA.R001` to `FMEA.R103`, each under the ID of its row in the fmea section of the G-1 table and with the rule ID as its `guide_row`. The source is a c1v schema, the c1v rating scales file, or a c1v method note. The rule tests the c1v field names and shapes where the source line states them. A project that uses other names fails the rule. No rule reads a field name of an older design shape.

Where the source line is prose and names no field, the rule takes the c1v name from the nearest c1v file that states it. `R092`, `R094` and `R096` take the names of the c1v rating scales file. `R088` and `R090` take `failure_effects` and `mmmme` from the c1v sample register, which the c1v cell map repeats. `R099`, `R100` and `R103` take `adjusted_severity`, `adjusted_likelihood`, `corrective_action_effort` and `troubleshooting` from the c1v cell map, and those equal the spec names. A spec that keeps `local_effect`, `potential_effect` and `cause_source` alone fails `R088` and `R090`.

Three groups judge three things.

- Register rules judge the register the spec yields, one entry for each active row. Active means `status` is `active` or absent. A checklist row or a retired row is not a register row, so these rules never judge it. A field the row cannot supply is empty, so its rule fails and nothing raises.
- Residual rules judge `fmea-residual-risks-*.json`. Their evidence IDs are record IDs, `RES.FM.<n>`. The prefix keeps them from the early rows, whose `FM.<n>` numbers the residual rows repeat. A residual row of the open change fails the record rule, and every other residual row fails `<rule>.baseline`.
- Scales rules judge the `--scales` file. It must have the shape of the c1v rating scales file, see `sources.md`. The older flat shape of `rating-scales.json` in the dated `examples/` folder still bands rows, and it fails `R092`, `R094` and `R096`.

A rule that needs a missing input is not run. `R011`, `R018`, `R092`, `R094`, `R096`, `R098` and `R102` need `--scales`. The 19 residual rules `R021` to `R039` need a residual file. When the copy has none, all 19 are not run. A file in that slot whose `_schema` is not `module-8.fmea-residual.v1` fails `R035`, and the field rules still judge its rows by the field names of the residual schema.

| Rule | Class | Fails when | Pairs with |
|---|---|---|---|
| `R001` | record | The ID of an active row is not `FM.` and two or more digits. | `K2` |
| `R002` | record | The target kind does not map to `function`, `interface` or `data_flow`. The spec kinds `external` and `loop` map, as `sources.md` says. | `K2` |
| `R003` | record | The register `target_ref.ref` does not resolve in its upstream copy. A function is an FFBD function, an interface is an N² cell, a data flow is a flow of the data-flows copy. An external uses its `source_flow_id`, a loop its first cell. | `K2` |
| `R004` `R005` `R006` | record | `failure_mode`, `potential_cause` or `potential_effect` is empty. | `K6` |
| `R007` `R008` `R009` | record | Severity is not an integer from 1 to 4, likelihood from 1 to 5, detectability from 1 to 5. A row that is not rated fails all three. | `K5` |
| `R010` | record | RPN is not an integer from 1 to 20, or a stored `rpn` is not severity times likelihood. | `K12` |
| `R011` | record | The band of the RPN is not one of the five names, or a stored `criticality_category` is another band. | `K12`, `S1` |
| `R012` | record | A mitigation has no string `summary`, or a `kb_refs` that is not a list of strings, or an `id` that is not a string. The register fills `id` and `kb_refs` when the spec leaves them out. | `S1`, `K13` |
| `R016` | stage | The spec has no `system_name`. `_output_path`, `produced_at` and `produced_by` are written by the script, so they cannot fail. | |
| `R018` | stage | The scales file has no `version`, so `rating_scales_version` would read `unversioned`. | |
| `R019` | stage | The register holds no row. | `S1.root` |
| `R021` to `R034` | record | One residual row breaks the field rule of its row. The rule follows the Zod source line, in code. A test proves the code and `fmea-residual.schema.json` agree on a valid file. The check itself does not read that file. | |
| `R035` | stage | `_schema` is not `module-8.fmea-residual.v1`, or `_upstream_refs` lacks one of the five paths. | |
| `R036` `R037` `R038` | stage | `selected_architecture_id` is not `AV.` and digits, the threshold is not an integer of 1 or more, or `failure_modes` is empty. | |
| `R039` | stage | `summary` lacks a count, or a count by criticality, or holds a negative one. | |
| `R087` | stage | A target has no rated row. Same list as `K3`. | `K3` |
| `R088` | record | An active row has no `failure_effects`, or it is not a list of non-empty strings. Several effects are allowed. | `K6` |
| `R089` | record | `potential_cause` is not one non-empty string. A list of causes is several causes on one row. | `K8` |
| `R090` | record | `mmmme` is not one of `Man`, `Machine`, `Method`, `Material` or `Environment`. `K15` reads the spec name `cause_source` for the same fact. | `K15` |
| `R092` | stage | `severity` has no `assignment_rule`, or no `scale_range` of `[1, 4]`, or a rating from 1 to 4 with no `conditions`. | |
| `R094` | stage | `rpn_matrix.cells` lacks a cell that equals severity times likelihood, or `criticality_ranges` is not a list that holds each of the five bands once and covers the RPN values 1 to 20. | `S1` |
| `R095` | record | The row shares one score set with more than half of the rated rows, or shares a likelihood basis word for word with two other rows. | `K9` |
| `R096` | stage | `detectability_scale` has no `scale_range` of `[1, 5]`, no `direction`, or a rating with no `conditions`. | |
| `R097` | record | Detectability is not an integer from 1 to 5, or a stored `rpn` is not severity times likelihood, so detectability was multiplied into it. | `K5`, `K12` |
| `R098` | record | A row in the HIGH band has no corrective action. The Phase 5 doc says MEDIUM HIGH rows should almost all have one, which is not a count, so only HIGH is judged. | `K14` |
| `R099` | record | A row with a corrective action has no `adjusted_severity` from 1 to 4 or no `adjusted_likelihood` from 1 to 5. The adjusted RPN and band are derived. | `K14` |
| `R100` | record | A row with a corrective action has an effort with no time estimate. The text needs a number and hours, days or weeks, such as `15 hrs`. | `K14` |
| `R101` | stage | A row has no cell in the before risk grid or in the after grid. A row with a corrective action takes its adjusted pair for the after grid, and a row with none keeps its own pair. | `K14` |
| `R102` | stage | The before or after RPN of a row falls in no band, so the risk migration table cannot count it. | `K14` |
| `R103` | record | An active row has no `troubleshooting` text. | |

Rules `R101` and `R102` judge the data of the two charts and the migration table. They do not read `fmea.html`.

### Records of a change

`apply` and the record rules agree. `apply` refuses a row body that a record rule refuses and that needs no upstream copy, no scales file and no other row. `R003`, `R011`, `R095` and `R098` need one of those, so only `check` judges them.

| Record ID | Lands in | Target |
|---|---|---|
| `FM.<n>` | `fmea-spec-*.json` `/rows` | In `stages.json`. |
| `REV.<n>` | `fmea-spec-*.json` `/reviews` | Proposed. A new row raises `FMEA.K11` by one when every row has an independent review. A `REV.<n>` record that names it takes the rise away. The reviewer is not the author of the row. |
| `RES.FM.<n>` | `fmea-residual-risks-*.json` `/failure_modes`, as element `FM.<n>` | Proposed, with `strip_prefix` `RES.`. The bare ID would land in the early rows. |
| `EFF.fmea.CR-<n>` | `stage-effects.json` | Built into `merge.py`. |

Retiring the only row of a target raises `FMEA.K3` and `FMEA.R087` by one. The test `FoldPath` in `scripts/test_fmea_g1.py` folds one record of each kind. A residual row of the open change also marks the early row with the same `FM.<n>` as changed, because `merge.py` lists the element ID. An early row that fails a record rule then blocks the fold.

### Rows of the fmea section that have no rule

| Rows | Reason |
|---|---|
| `R013` | Whether a mitigation commits to anything needs a reading of its wording. |
| `R014` | It describes the consumer, `nfr-resynth`, and no field of this artifact. |
| `R015` `R017` | The script writes `_schema` and `_upstream_refs`. No change to the copy can fail them. |
| `R020` `R040` `R074` | Each says a generated schema rejects unknown keys. They contradict the schema rule of `stage-contract.md`, which ignores unknown keys in every stage, as the Zod source does. No rule. `R074` also belongs to the ai-architecture stage. |
| `R041` to `R073`, `R082` to `R084`, `R105` to `R108` | They judge the AI-FMEA artifact, `ai_fmea_v1`. They belong to the ai-architecture stage. |
| `R075` to `R080` | They depend on intake discriminators and form choices no copy of this stage holds. The engine ids `FM-AUTH-001`, `FM-DATA-001` and `FM-LLM-001` break the pinned `FM.NN` pattern, and the engine RPN values 60 to 432 are outside the schema range of 1 to 20. The schema wins. |
| `R081` | It describes the architecture handoff, which reads this register. It belongs to that stage. |
| `R085` | The system context summary is a chat output of Phase 0. No c1v field holds it. |
| `R086` | Whether a failure mode names a loss of function and not a cause needs a reading of its wording. |
| `R091` `R093` | They need a reading of the wording of the conditions. The c1v scales file itself holds no harm to equipment or people condition. |
| `R104` | Not a design rule. It judges a spreadsheet layout, not a field. |

## Drawing checks

| Id | Required observation |
|---|---|
| R1 | Open `fmea.html` in the user's Chrome. Capture it and assert the row count shown equals the rated rows. |
| R2 | Inspect each drawn frame or its SVG. One label per row id, no clipped text, frames do not overlap. |
| R3 | Save and reopen the `.openflow.json` scene. Row ids and counts match the register. |
