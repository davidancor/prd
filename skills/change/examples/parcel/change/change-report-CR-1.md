# Change report, CR-1

CR-1 lets a recipient collect a parcel at a pickup point. The owner words are in `change/change-request-CR-1-20260112T090000Z.json`:

> Let a recipient collect the parcel at a pickup point when nobody is home.

The entry stages are the context diagram and the use cases. CR-1 has 100 records in 24 stages and 4 regenerated files.

## Stages and records

| Stage | Records | What CR-1 adds or revises |
|---|---|---|
| context-diagram | 3 | The external PICKUP POINT and its two interactions. |
| use-cases | 2 | Actor ACT.pickup-point and uc-04, Collect a parcel at a pickup point. |
| data-flows | 3 | EXT.03 Pickup point, DE.20 Parcel for pickup and DE.21 Collection record. |
| decomposition | 2, and a regenerated plane | C3.3 Divert the parcel to a pickup point. C3.2 takes DE.21. |
| ffbd | 2 | F.3.3 after a failed attempt of F.3.1. F.3.2 takes DE.21. |
| n2 | 1, and a regenerated chart and spec | The effect record EFF.n2.CR-1. The chart gains the boundary rows EXT-05 and EXT-06. |
| use-case-behavior | 1 | The steps of UC04. |
| fmea | 4, and a regenerated spec | FM.17, FM.18, FM.19 and the review REV.02. |
| requirements | 5 | FR-0008, NFR-010, NFR-011 and the constants PAR-012 and PAR-013. |
| form-function | 11 | F.3.3 on the courier handheld app FR.04 and the parcel database FR.06, with the allocations. |
| decision-network | 9 | DN.05 Pickup point network, its edge, audit rows and nodes. |
| decision-triage | 1 | TRI.DEC-005, quadrant q4. |
| house-of-quality | 18 | PC.05 and its matrix row, the new weights and the importance of each characteristic. |
| class-model | 3 | CL.04 takes the flow DE.21 and CL.05 takes the flow DE.20. AS.02 cites DE.21. |
| interface-matrix | 7 | EXT-05 and EXT-06 for the two pickup point flows. IF-01 to IF-05 name the regenerated N2 chart, and IF-03 gains DE.20. |
| data-schema | 1 | TB.05, the routes table. Its parcel index also serves DE.20. |
| api-design | 4 | EX.07 and EX.08 keep DE.20 and DE.21 outside the API. NA.08 and NA.09 name EXT-05 and EXT-06 as non-API interfaces. |
| interface-contract | 1 | EFF.interface-contract.CR-1 records the pickup point exchange's scope and traces it to the handoff. |
| coding-guidelines | 2 | CGD-5 and CGD-6, the dispositions of NFR-010, NFR-011 and FM.17 to FM.19. |
| test-strategy | 1 | TF-4, the flow that proves UC04. |
| acceptance-suite | 6 | TR-17 to TR-19 for FR-0008, NFR-010 and NFR-011. ACC.RV-2 reads those three rows. ACC.TD-11 and ACC.TD-12 for EXT-05 and EXT-06. |
| verification-pack | 4 | VP.TB.TR-17 to TR-19 give the surface of the three new test rows. VP.FT.pickup-diversion is the feature that diverts a parcel to a pickup point. |
| architecture-handoff | 8 | Slice S2 takes FR-0008, NFR-010, NFR-011, FM.17, FM.18, FM.19, the House of Quality records and the records of the eight design stages above. |
| slice-plans | 1 | SL.4, Pickup-point diversion and collection, and the addendum `change/slice-2-addendum-CR-1.md`. |

## Trace check

`check.py --cr` passes on CR-1. Each record cites up to CR-1 and reaches the slice 2 addendum. Each new FR and NFR has a form-function record.

## Stage failure counts

Every stage has zero `record` failures. No stage count rises. The counts and the reason for each failing rule are in `README.md` of the example folder.

The after counts are those of a run with drawings. A run with `--no-draw` keeps the `NOT_DRAWN` failure in each of the thirteen drawing stages and leaves the visual checks (`context-diagram`, `use-cases`, `CM.R33`, `DS.R31`) unrun.

| Stage | Before | After, with drawings |
|---|---|---|
| context-diagram | 6 | 0 |
| use-cases | 3 | 0 |
| data-flows | 2 | 0 |
| decomposition | 2 | 1 |
| ffbd | 75 | 71 |
| n2 | 7 | 6 |
| use-case-behavior | 27 | 27 |
| fmea | 21 | 20 |
| requirements | 24 | 23 |
| form-function | 29 | 28 |
| decision-network | 10 | 8 |
| decision-triage | 0 | 0 |
| house-of-quality | 5 | 4 |
| class-model | 3 | 1 |
| interface-matrix | 10 | 8 |
| data-schema | 7 | 5 |
| api-design | 5 | 5 |
| interface-contract | 0 | 0 |
| coding-guidelines | 0 | 0 |
| test-strategy | 1 | 1 |
| acceptance-suite | 1 | 1 |
| verification-pack | 3 | 3 |
| architecture-handoff | 1 | 1 |
| slice-plans | 0 | 0 |

## Open questions

- DN.05 has no chosen alternative. Own lockers score 0.72 and partner shops 0.64. The owner has not ruled.
- The five House of Quality weights are the team's judgment. No customer survey was run.
- The fmea residual risks file does not exist, so 19 fmea rules do not run.
- The phase documents of requirements and form-function still describe the baseline. No merge target reaches them.
- The coverage fields of the requirements file still count three use cases. No merge target reaches them.

## Rulings

CR-1 brings no new owner ruling beyond the sentence quoted above. This example has no Register.
