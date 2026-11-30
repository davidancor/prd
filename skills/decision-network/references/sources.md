# Sources

The checks of `scripts/decision_network.py` read the local copies below and never read a c1v checkout. The rules follow the c1v standard at commit `cfa37cd7`.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `decision-network-foundations.schema.json` | `e0d2236aaba1ac1e22554f4cd63634a61a749737c058e46983eb0d91a083a6e2` |
| `phase-14-decision-nodes.schema.json` | `374d1e8807862ec5ac8495f6891afc467bdb84892153b3e5078be38c7550865d` |
| `phase-15-decision-dependencies.schema.json` | `78e86a21829a0d6b3efbd40e1f8d68221ad530bb453d69931b53d6ba22ec32b2` |
| `phase-16-pareto-frontier.schema.json` | `52181fd17281d9802b7583dac1d5c6bd622ba394608be8ba5c1277701d3ade2d` |
| `phase-17b-sensitivity-analysis.schema.json` | `133c3abbf47e4520eb3f4980718211402e381b356d19e383665449f427f7cb86` |
| `phase-19-empirical-prior-binding.schema.json` | `513eab36145679aca71fdb287d5bddde561a62a830c9310ab15863a5d6c9d959` |
| `phases-11-13-vector-scores.schema.json` | `8655a105cf5491852b34f5e4a53e41acb4923534f586d4bd2a88e3ab21a196fb` |
| `m4-decision-network.json` | `6882280727ae690cd2b470b716f361e827f9ad7af3246beee22d95afeb787fd3` |

The seven schemas are prd copies. They depart from c1v cfa37cd7 by the edits of 2026-11-17. `m4-decision-network.json` is an unedited c1v engine file.

- `decision-network-foundations.schema.json` is the schema of `DN.S1` and `DN.S1.root`. The check validates the copy through `stage_contract.zod_view`, so unknown keys are ignored, as the Zod source ignores them. `apply` runs the same self-contained rules on a record.
- The six phase schemas are the six parsers that `DN.R182` names.
- `m4-decision-network.json` gives the twelve `target_field` values that `DN.R159` to `DN.R171` look for, and the tree shape that `DN.R151` to `DN.R156` and `DN.R168` check.

## Updating the copies

Copy the new files, record the commit and the hashes here, set `SCHEMA_COMMIT` in `scripts/decision_network.py`, and rerun `scripts/test_decision_network.py`. The test of this file fails when a hash here differs from the file beside it.
