# House of quality checks

`scripts/house_of_quality.py check` runs one rule per G-1 row of the `house-of-quality` section, under the row ID, `HOQ.R001` to `HOQ.R119`. The standard is the c1v module shape `hoq.v1` (the module shape rule). `sources.md` lists the pins.

## How the check reads the copy

A rule tests the c1v field names. A record rule judges the rows of the c1v container. When the copy has none, it judges the container that `merge.py` fills for that record kind. The field names stay c1v's, so a field the design names differently fails.

| Element | c1v container | Container merge.py fills |
|---|---|---|
| PC | `customer_requirements.rows` | `/performance_criteria` |
| EC | `engineering_characteristics.rows` | `/engineering_characteristics` |
| Matrix cell | `relationship_matrix.rows[].cells` | `/relationship_matrix/nonzero_cells` |
| Roof pair | `roof_correlations.pairs` | the same |
| Target row | `target_values.rows` | `/architecture_targets` |
| Back porch row | `competitive_benchmarks.back_porch` | `/benchmarks/performance_rows` |
| Basement row | `competitive_benchmarks.basement_competitors` | `/benchmarks/engineering_rows` |

A failing element is named by the ID of its change record: `PC.18`, `EC.27` or `27`, `REL.PC.18.EC.29`, `TGT.DN.19.EC.28`. A back porch, basement or roof element has no record kind, so it is always old.

The wrapper rules (`_phase`, `rows`, `stats`) read only the c1v names. A bare list fails them.

## Rules that did not run

A refinement compares fields. When no element holds them, or the declared figure is absent, the rule is `not_run` and counts one stage failure. `fold.py` leaves such a rule out of the G3 comparison. A fix that lets it run is never refused for what it then shows.

## Method note rules and the engine rules

The method notes name no field. `HOQ.R095`, `R096`, `R097`, `R098`, `R103`, `R104`, `R108`, `R111` and `R112` read the fields the design already holds: `weighted_performance_score` (under `competitive_benchmarks` or `benchmarks`), `importance` on an EC, `reevaluation` and `contingencies`. `HOQ.R090` to `HOQ.R093` read `customer_priorities` and `engine_inputs`. `hoq.v1` has no place for these fields. See the report of the lane.

## Rules

| Rule | Class | What it tests |
|---|---|---|
| HOQ.R001 | stage | `_schema` is `module-6.hoq.v1`. |
| HOQ.R002 | stage | `_output_path` is a string. |
| HOQ.R003 | stage | `_upstream_refs` holds the strings `nfrs`, `constants`, `decision_network`, `kb_8_atlas_root`. |
| HOQ.R004 | stage | `_winning_concept` is a string of 1 or more characters. |
| HOQ.R005 | stage | `produced_at`, `produced_by`, `system_name` are strings. |
| HOQ.R006 | stage | `metadata` holds the strings `project_title`, `developed_by`, `last_updated`. |
| HOQ.R007 | stage | The six phase keys are objects. |
| HOQ.R008 | stage | `competitor_pain_fulfillment` is absent, or each row fits the m0b row (pain_id S<n>, weight 0 to 10, scores 1 to 10, advantage 20 to 500 characters). |
| HOQ.R009 | stage | `customer_requirements` has the phase 1 `_phase` and at least 1 row. |
| HOQ.R010 | record | `pc_id` matches `PC.N`. |
| HOQ.R011 | record | `full_attribute` is a string of 10 or more characters. |
| HOQ.R012 | record | `short_name` is 2 to 40 characters. |
| HOQ.R013 | record | `relative_importance` is a number from 0 to 1. |
| HOQ.R014 | record | `direction_of_change` is `↑`, `↓` or `target`. |
| HOQ.R015 | record | `nfr_refs` has 1 or more entries, each `NFR.NN`. |
| HOQ.R016 | record | `derivation_note` is 10 or more characters. |
| HOQ.R017 | stage | `weights_check` has `sum`, `passes`, and optional `tolerance` and `note`. |
| HOQ.R018 | stage | Every row has a weight and the weights sum to 1.0 within `weights_check.tolerance`, default 0.001. |
| HOQ.R019 | stage | `weights_check.sum` equals the computed sum within 1e-9. Not run when `sum` is absent. |
| HOQ.R020 | record | `pc_id` values are unique. |
| HOQ.R021 | stage | `engineering_characteristics` has the phase 2 `_phase` and at least 1 row. |
| HOQ.R022 | record | `ec_id` is an integer from 1 to 99. |
| HOQ.R023 | record | `name` is 2 to 60 characters. |
| HOQ.R024 | record | `unit` is a non-empty string. |
| HOQ.R025 | record | `direction_of_change` is `↑`, `↓` or `target`. |
| HOQ.R026 | record | `derivation` is a `decision-node` source (`decision_node_id`, `property_path`) or a `constant` source. |
| HOQ.R027 | record | A `constant` derivation names `constant_name` in UPPER_SNAKE. |
| HOQ.R028 | record | `ec_id` values are unique. |
| HOQ.R029 | stage | `relationship_matrix` has the phase 3 `_phase`. |
| HOQ.R030 | record | Each cell is an integer in -2, -1, 0, 1, 2. |
| HOQ.R031 | record | `rows` is a non-empty list of `{pc_id, cells}`, with cell keys `EC<n>`. |
| HOQ.R032 | stage | `pc_order` and `ec_order` are non-empty lists of valid IDs. |
| HOQ.R033 | stage | `sparsity_floor_pct` is a number from 0 to 100. Absent means 25. |
| HOQ.R034 | stage | `flagged_ec_no_pc` entries have `ec_id` and a `rationale` of 10 or more characters. Absent means none. |
| HOQ.R035 | stage | `stats` holds the six fields with the right types. |
| HOQ.R036 | stage | `rows` has as many entries as `pc_order`, and each row's `pc_id` is in it. Not run without `rows` or `pc_order`. |
| HOQ.R037 | record | Each `ec_order` column has a nonzero cell or is in `flagged_ec_no_pc`. |
| HOQ.R038 | record | Each matrix row has a nonzero cell. |
| HOQ.R039 | stage | Declared `total_cells`, `nonzero_cells`, `sparsity_pct` (0.5 apart at most) equal the computed ones. Not run without `stats`. |
| HOQ.R040 | stage | `meets_sparsity_threshold` equals nonzero over total at or above the floor. It checks consistency, not that the floor is met. |
| HOQ.R041 | stage | `roof_correlations` has the phase 4 `_phase`. |
| HOQ.R042 | stage | `ec_axis` has 2 or more integers from 1 to 99. |
| HOQ.R043 | record | `pair_key` matches `EC<i>_EC<j>`. |
| HOQ.R044 | record | `i` and `j` are integers from 1 to 99. |
| HOQ.R045 | record | `symbol` is `++`, `+`, `0`, `-` or `--`. |
| HOQ.R046 | record | `integer_value` is an integer from -2 to 2. |
| HOQ.R047 | record | `rationale` is 10 or more characters. |
| HOQ.R048 | record | `i` is below `j`. |
| HOQ.R049 | record | `pair_key` equals `EC<i>_EC<j>` and `integer_value` maps to `symbol`. A pair judges the parts it holds. |
| HOQ.R050 | stage | `stats` holds the roof counts with the right types. |
| HOQ.R051 | record | `i` and `j` are on `ec_axis`. |
| HOQ.R052 | record | `pair_key` values are unique. Not run when no pair has one. |
| HOQ.R053 | stage | Declared roof counts equal n(n-1)/2, the nonzero count and the percent (0.5 apart at most). `integer_value` counts. |
| HOQ.R054 | stage | `target_values` has the phase 5 `_phase` and at least 1 row. |
| HOQ.R055 | record | A target row has `ec_id` (integer 1 to 99), `unit` and `target` (number or string). |
| HOQ.R056 | record | `external_threshold` is a non-empty string. |
| HOQ.R057 | record | `technical_difficulty` is an integer from 1 to 5. |
| HOQ.R058 | record | `estimated_cost` is an integer from 1 to 5. |
| HOQ.R059 | record | `constant_ref` is present, and is null or UPPER_SNAKE. |
| HOQ.R060 | record | `derivation_note` is 5 or more characters. |
| HOQ.R061 | record | `ec_id` values of target rows are unique. |
| HOQ.R062 | stage | `competitors` has 2 or more entries with `competitor_id` `C.N`, `name`, and `atlas_entry_ref` (string or null). |
| HOQ.R063 | record | A back porch row has `pc_id`, `a_low`, `a_high`, `a_target` (1 to 5), `competitor_ratings` and a `rationale` of 10 or more characters. |
| HOQ.R064 | record | `a_low` is at most `a_high`, and `a_target` lies between them. Not run when no row holds the three. |
| HOQ.R065 | record | A basement row has `ec_id` and `competitor_values` that map `C.N` to non-empty strings. |
| HOQ.R066 | stage | `competitive_benchmarks` has the phase 6 `_phase`, 1 or more back porch rows and 1 or more basement rows. |
| HOQ.R067 | stage | `competitor_id` values are unique, and each rating and value cites a known competitor. Not run without `competitors`. |
| HOQ.R068 | stage | Every PC and EC the matrix, roof, targets, basement and back porch name is a row of phase 1 or phase 2. |
| HOQ.R069 | stage | Every EC has a target row. |
| HOQ.R070 | stage | Every EC has a basement row. |
| HOQ.R071 | stage | `hoqV1Schema.parse` and the cross-phase check. Fails when any of R001 to R070 fails or does not run, and when a cell sits outside `ec_order`. |
| HOQ.R073 | stage | All four `_upstream_refs` are non-empty, with no soft fallback. |
| HOQ.R083 | record | Every PC row and every EC row has a nonzero cell, also a row outside `pc_order` or `ec_order`. |
| HOQ.R084 | record | Each competitor has a rating from 1 to 5 on the back porch row of every PC. |
| HOQ.R085 | stage | Every PC has a weight and the weights sum to 1.0 within 0.001, whatever `weights_check.tolerance` declares. |
| HOQ.R088 | record | One entry per merge key: `pc_id`, `ec_id`, matrix row `pc_id`, cell (`pc_id`, `ec_id`), sorted roof pair (`i`, `j`) and competitor `name`. |
| HOQ.R090 | stage | `customer_priorities` holds `PC.LATENCY`, `PC.SECURITY`, `PC.COST`, each an integer in the engine scale 1 to 5. |
| HOQ.R091 | record | The latency priority equals the engine tree for `engine_inputs` `user_type` and `flow_class`. |
| HOQ.R092 | record | The security priority equals the engine tree for `data_sensitivity` and `regulatory_refs`. |
| HOQ.R093 | record | The cost priority equals the engine tree for `scale_tier` and `user_type`. |
| HOQ.R095 | stage | `weighted_performance_score` has a number for `a_low`, `a_high`, `a_target` and each competitor. |
| HOQ.R096 | stage | Each competitor is rated on every PC, and at least 2 competitors are. |
| HOQ.R097 | stage | Some back porch row has a competitor rating above `a_target`. |
| HOQ.R098 | stage | 3 or more back porch rows hold `a_low` and `a_high`, so the 3 largest gaps exist. |
| HOQ.R099 | record | Each EC has a `derivation` and its name differs from every PC `short_name` and `full_attribute`. |
| HOQ.R100 | stage | More than half of the matrix cells are zero. |
| HOQ.R101 | record | Each nonzero cell has a non-empty `rationale`, on the cell's `nonzero_cells` record. |
| HOQ.R102 | stage | 10 to 15 percent of roof pairs have a nonzero `integer_value`, and each has a `rationale`. |
| HOQ.R103 | record | Each EC has `importance` with numbers `positive`, `negative`, `total`. |
| HOQ.R104 | record | `positive` plus `negative` equals `total` for each EC. A row judges the fields it holds. |
| HOQ.R106 | record | Each basement row has a value or N/A for every competitor, never blank or `0`. |
| HOQ.R108 | stage | `reevaluation` has a `reason` or `changes`. Each change has `old_value`, `new_value` and `reason`. |
| HOQ.R111 | stage | At least 2 scenarios in `contingencies` name `ec_ids`, and the 3 hardest ECs (ties kept) are named. |
| HOQ.R112 | stage | `weighted_performance_score` has `a_target` and at least 1 competitor score. |
| HOQ.R114 | stage | Each PC `nfr_refs` entry is a requirement ID of the `decision-network` copy. |

Every record rule reports two entries, `<id>` for rows of the open change and `<id>.baseline` for the others.

## Rows with no rule

| Row | Reason |
|---|---|
| HOQ.R072 | The agent run is runtime behavior. hoq.v1 and the engine name no field that holds a confidence or an open question. |
| HOQ.R074 | no rule: hoq.v1 has no field for a decision matrix criterion or for an actor goal or pain point. A PC traces to NFRs through nfr_refs, tested by HOQ.R015 and HOQ.R114. |
| HOQ.R075 | no rule: flat shape, the module shape rule |
| HOQ.R076 | no rule: flat shape, the module shape rule |
| HOQ.R077 | no rule: flat shape, the module shape rule |
| HOQ.R078 | no rule: flat shape, the module shape rule |
| HOQ.R079 | no rule: flat shape, the module shape rule |
| HOQ.R080 | no rule: flat shape, the module shape rule |
| HOQ.R081 | no rule: flat shape, the module shape rule |
| HOQ.R082 | no rule: flat shape, the module shape rule |
| HOQ.R086 | no rule: hoq.v1 requires relative_importance as a number from 0 to 1. It has no null weight and no field for a clarifying question. |
| HOQ.R087 | no rule: hoq.v1 requires at least 2 competitors, so an empty list contradicts the module shape. HOQ.R062 tests the minimum. |
| HOQ.R089 | no rule: flat shape, the module shape rule |
| HOQ.R094 | The engine file describes auto-fill at run time. Neither the engine nor hoq.v1 names an artifact field that records a confidence or a user hand-off. |
| HOQ.R105 | The method note asks for a ranked top 5 and a flag list. hoq.v1 has no field for either, and the source names none. |
| HOQ.R107 | external_threshold is free text in hoq.v1. Minimum versus maximum is typography in the method note. HOQ.R056 tests that the threshold is written. |
| HOQ.R109 | external_threshold is free text with no operator, unit or direction field, so a target cannot be compared with it by a program. |
| HOQ.R110 | needs human judgment: whether a trade-off justification is documented and handled with care. hoq.v1 names no field for it. |
| HOQ.R113 | the cross-section consistency check is the cross-phase check of the c1v agent. HOQ.R068, HOQ.R069, HOQ.R070 and HOQ.R071 report it. |
| HOQ.R115 | needs human judgment: whether a value is invented. The mechanical half, gaps marked N/A and not blank, is HOQ.R106. |
| HOQ.R116 | the source line is an introduction. It names no field in which a numeric cell holds its atlas citation. The only atlas field of hoq.v1 is competitors[].atlas_entry_ref, tested by HOQ.R062. |
| HOQ.R117 | NOT-A-DESIGN-RULE |
| HOQ.R118 | NOT-A-DESIGN-RULE |
| HOQ.R119 | NOT-A-DESIGN-RULE |

## Record kinds that `apply` accepts

| Record ID | Lands in (proposed targets) | Rules of its element |
|---|---|---|
| `PC.<n>` | `/customer_requirements/rows` | `HOQ.R010` to `R016` |
| `EC.<n>` or `<n>` | `/engineering_characteristics/rows` | `HOQ.R022` to `R027`, `R103`, `R104` |
| `REL.PC.<n>.EC.<n>` | `/relationship_matrix/nonzero_cells` | `HOQ.R030`, `R101` |
| `TGT.EC.<n>` | `/target_values/rows` | `HOQ.R055` to `R060` |
| `TGT.DN.<n>.EC.<n>` | `/architecture_targets`, a container of an older design shape that no rule reads | `HOQ.R055` to `R060` |
| `BASE.EC.<n>` | `/competitive_benchmarks/basement_competitors` | `HOQ.R065` |
| `BP.PC.<n>` | `/competitive_benchmarks/back_porch` | `HOQ.R063`, `R064` |
| `WGT.sum`, `WGT.passes`, `WGT.tolerance` | `/customer_requirements/weights_check`, action `revise`, body `value` | type of the field |
| `MSTAT.<stats field>` | `/relationship_matrix/stats`, action `revise`, body `value` | type of the field |
| `ORDER.EC.<n>` | `/relationship_matrix/ec_order`, `list_item`, add or retire | shape only |
| `ORDER.PC.<n>` | `/relationship_matrix/pc_order`, `list_item`, add or retire | shape only |
| `ROW.PC.<n>` | `/relationship_matrix/rows`, add, revise or retire, body `{"cells": {"EC1": v}}` | `HOQ.R031`, and `HOQ.R030` for each cell |
| `RAXIS.EC.<n>` | `/roof_correlations/ec_axis`, `list_item`, add or retire | shape only |
| `ROOF.EC<i>_EC<j>` | `/roof_correlations/pairs`, `pair_key` from the ID | `HOQ.R043` to `R049` |
| `RSTAT.<roof stats field>` | `/roof_correlations/stats`, action `revise`, body `value` | type of the field |
| `INT-<n>` | `/interpretations`, no rule reads it | shape only |

`scripts/fixtures/house-of-quality-merge-targets.json` equals the 20 entries of the live `stages.json` list, with a record ID and an example for each entry. The hoq.v1 targets carry `if_present`, so the older targets after them serve a file in the older shape.

## What a change must carry to fold

The count of stage failures after the change must not exceed the count before it.
- **Add one PC:** `PC.<n>`, `BP.PC.<n>` (`HOQ.R084` and `R096` need every competitor to rate every PC), one `REL` cell (`HOQ.R083`), a `revise` of every other PC with weights that sum to 1.0 within 0.001 (`HOQ.R085`), and `WGT.sum` when the sum is not exactly the declared one (`HOQ.R019`).
- **Add one EC:** `EC.<n>` with `derivation` and `importance`, `TGT.EC.<n>` (`HOQ.R069`), `BASE.EC.<n>` (`HOQ.R070`), one `REL` cell (`HOQ.R083`), and a difficulty below the third highest or a scenario in `contingencies` (`HOQ.R111`). Also `ORDER.EC.<n>`, because `HOQ.R071` refuses a cell outside `ec_order`, and `MSTAT.total_cells`, `MSTAT.nonzero_cells` and `MSTAT.sparsity_pct`, because the matrix is then wider (`HOQ.R039`).
- **Put a PC in the matrix axes:** `ORDER.PC.<n>`, a `ROW.PC.<n>` record that holds its cells, and the `MSTAT` records. `HOQ.R036` fails a `pc_order` longer than `rows`.
- **Put an EC on the roof axis:** `RAXIS.EC.<n>`, a `ROOF.EC<i>_EC<j>` pair and the `RSTAT` records. `HOQ.R053` compares the roof stats with the computed ones and `HOQ.R102` needs 10 to 15 percent of the pairs nonzero. An EC need not be on the axis.
- **Revise a PC, an EC, a cell or a target:** the whole body, as `change-format.md` says. A cell value that changes between zero and nonzero inside the axes needs the `MSTAT` records.
