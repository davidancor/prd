# Sources

The checks of `scripts/decision_network.py` read the local copies below and never read a c1v checkout. The rules follow the c1v standard at commit `cfa37cd7`.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `decision-network-foundations.schema.json` | `6de084c890cd352db8b1fcbb9deb6dbe7cad29d9afcacfb14bb97f62e5a6d9db` |
| `phase-14-decision-nodes.schema.json` | `5a35777915d5d0ae5b3ea24dd3b82bdc347af31c4c199020dde26d9489870244` |
| `phase-15-decision-dependencies.schema.json` | `99de7c18d03bb843873ce11146980d51ab9044709da9d09643d81e040d185900` |
| `phase-16-pareto-frontier.schema.json` | `9183f68a655a0114da4f21ddc6dd31d453d424d287ecb3b1db108f05a82e3e30` |
| `phase-17b-sensitivity-analysis.schema.json` | `f68f0e4f5eca2790a79f54a8842bc1e8000bb86a397ea6985beb793be4f7afd0` |
| `phase-19-empirical-prior-binding.schema.json` | `12cf8a7f78303438676cedf5bf4b27c8d3c5b852de2758a4af8f44f340c8413f` |
| `phases-11-13-vector-scores.schema.json` | `b6b7e94fe88d20528946592e9a0094ba666a39743e8710ca4007985e467eb475` |
| `m4-decision-network.json` | `6882280727ae690cd2b470b716f361e827f9ad7af3246beee22d95afeb787fd3` |

The seven schemas are prd copies. They depart from c1v cfa37cd7 by the edits of 2026-11-17. `m4-decision-network.json` is an unedited c1v engine file.

- `decision-network-foundations.schema.json` is the schema of `DN.S1` and `DN.S1.root`. The check validates the copy through `stage_contract.zod_view`, so unknown keys are ignored, as the Zod source ignores them. `apply` runs the same self-contained rules on a record.
- The six phase schemas are the six parsers that `DN.R182` names.
- `m4-decision-network.json` gives the twelve `target_field` values that `DN.R159` to `DN.R171` look for, and the tree shape that `DN.R151` to `DN.R156` and `DN.R168` check.

## Updating the copies

Copy the new files, record the commit and the hashes here, set `SCHEMA_COMMIT` in `scripts/decision_network.py`, and rerun `scripts/test_decision_network.py`. The test of this file fails when a hash here differs from the file beside it.
