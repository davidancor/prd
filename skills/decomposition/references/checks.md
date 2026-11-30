# Decomposition checks

`scripts/decomposition.py check` runs every check below and prints one line per check. Each line is `PASS`, `FAIL` with the items, or `GAP` with the reason. A `GAP` never counts as a pass.

The check reads three files. They are the schema file, the functions file and the flow file. It reads no spec, so everything a check needs sits in those three.

## Verdict rule

- `BLOCKED`: P1 to P4 fail. The inputs or ids are broken, so later checks mean nothing. P5 and P9 report `GAP`.
- `ISSUES`: any other check fails, or the schema check is a `GAP`.
- `PASS`: every check passes.

Exit codes are 0 for `PASS`, 1 for `ISSUES` and 2 for `BLOCKED`. `build` also exits 3 for a bad spec or a folder that already holds output.

## Checks

| Id | Check | Source of the rule |
|---|---|---|
| P1 | Every flow has `id`, `source`, `sink` and a `notes` JSON with `use_cases`, `reads`, `writes`, `flow_class`. Ids do not repeat. | Skill input contract. The data flows schema copy for the id. |
| P2 | Every flow in the flow file is assigned to exactly one function. | Skill rule. Peer `build-decomposition-20261112.py` lines 117 to 125. |
| P3 | Every flow id a function or direct pair names exists. Direct pairs name real functions and the owner is one end. | Peer `build-decomposition-20261112.py` lines 122 to 125. FFBD K3. |
| P4 | The two output files agree. Same plane, same group ids and names, and each cluster's entities equal `<id> <name>` of its functions. | Skill rule. FFBD K1 matches names to entity text. |
| P5 | Each function shares a use case with every flow it owns, or sets `use_case_reason`. | Peer `build-decomposition-20261112.py` lines 130 to 133. |
| P6 | A group has at most 9 functions. `needs_subdivision` and `consider_merging_level` match the counts. | The schema copy. |
| P7 | Each group has function rows, level 2 evidence text and `level_2_detail_populated` true. Each function owns a flow. | The schema copy. |
| P8 | A function name has no " or " and the function has fewer than 2 performers, or it sets `one_job_reason`. | Method note, step 3.2 of the functional blocks method. User ruling 2026-11-12. |
| P9 | N1, N3, N4, C, both formulas, delta, coupling scores and evidence text recompute from the flow file and the cut. | The two complexity formulas of the schema. |
| P10 | The plane is one of the 13. The rationale has at least 20 words. Path groups exist and the loop back ends sit on the path. | The plane list of the schema and the M3 decomposition rules. |
| P11 | The alignment rows cover exactly the 12 other planes, each with a reason. The score is the count of `true` rows over 12. | The schema alignment method. |
| P12 | `plane_alignment_score` is at least 0.5. | The schema copy. |
| P13 | `cut_approved` is true and `cut_approval_quote` is not empty. | User ruling 2026-11-12. |
| P14 | `_phase_status` is `complete` when the score is at least 0.5 and the cut is approved. Otherwise it is not `complete`. | The schema copy and a skill rule. |
| S1 | The plane file passes the pinned JSON Schema `references/decomposition-plane.schema.json`. A missing `jsonschema` module is a `GAP`. The contract form reads the same file, see below. | The schema copy. |

## Notes on single checks

- P5 keeps the peer rule, one shared use case. A direct flow notes when its other end shares one.
- P8 cannot tell a name with two outcomes from a name with two jobs. Read each item.
- P9 takes N2 from the file and checks that C uses it.
- P11 checks the score against the rows. P12 checks the score against 0.5.
- P6, P7 and P12 repeat Zod rules for `complete` files. P6 and P12 also fail `in_progress` files.

P8 misses two verbs joined by "and" or a comma, so R4 covers them. S1 does not see the cut approval. Only P13 and P14 do.

## Checks the agent runs by hand

| Id | Check |
|---|---|
| R1 | Each judgment row cites the flow data, with a number or a record name. List any row that does not. |
| R2 | Each failing check was classified as real or not real, with the reason. |
| R3 | The page lists the essential complexity number and the cut approval as open decisions when they are open. |
| R4 | Every function name was read for two verbs joined by "and" or a comma. List each one and split it or give a reason. |

## Contract form

`scripts/decomposition.py check --copy <copy> --report <file> --upstream data-flows=<copy>` runs P1 to P14 on a merged copy and writes one rule per check. The rule ID is `DEC.<check id>`. The `guide_row` of each rule is its rule ID. The calling form is in `skills/change/references/stage-contract.md`.

- The copy holds `decomposition-plane-v1-*.json` and `decomposition-functions-v1-*.json`. The flows come from the data-flows copy, file `data-flows-v1-*.json`. No other file of the copy is read, such as `stage-effects.json`. A missing `--upstream data-flows` copy is bad input.
- A check that cannot run is reported with `Report.not_run`: a failing `stage` rule with `"not_run": true` and the reason as its one evidence item. Every older `GAP` is such a rule. A rule that ran and failed carries no mark.
- P5, P6, P7 and P8 name functions or groups. Each is a `record` rule `DEC.P5` with a `stage` twin `DEC.P5.baseline`. When one cannot run, the twin carries the `not_run` mark. Every other check is a `stage` rule and lists the items the older command prints.
- S1 validates the plane file against `references/decomposition-plane.schema.json` with `jsonschema`. A failing cluster goes through its `cluster_id` as `DEC.S1` and `DEC.S1.baseline`. Any other error is `DEC.S1.root`. The report names the pinned commit and hash. See `references/sources.md`.
- Exit codes are 0 pass, 1 any failing rule, 2 bad input. A missing `jsonschema` module is bad input.
- The older S1 reads the same pinned schema and prints one line per error.

`apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>` checks each `add` and `revise` record before it writes the delta.

| Record ID | Kind | Check |
|---|---|---|
| `C<n>.<m>` | `function` | `name`, `group`, `use_cases` and `flows` exist. `group` is the ID prefix. The lists hold strings and are not empty. P8 holds: no `or` in the name and one performer, or `one_job_reason`. |
| `C<n>` | `cluster` | The body, with the ID as `cluster_id`, fits the `level_1_clusters` item of the pinned schema. Unknown fields are ignored. P6, R25 and R32 hold: at most 9 entities and both flags match the count. P7 holds: `level_2_detail_populated` is true and the evidence is not empty. |
| `CR<n>-plane-measures` | `plane_measures` | Shape only. It lands in `stage-effects.json`, which no rule reads. |
| `EFF.decomposition.CR-<n>` | `stage_effect` | Shape only. |
| `PLANE.<field>` | `plane_field` | `body.value` fits the pinned schema for that field of the plane file root. A retire is refused for a field the schema requires. Needs a merge target, see below. |
| `GROUP.C<n>` | `group` | `body.name` is a non-empty string. Needs a merge target. |
| `DIRECT.DE.<nn>` | `direct_flow` | `body.from` and `body.to` are different function IDs. Needs a merge target. |

The three new record kinds are proposed in `scripts/fixtures/decomposition-merge-targets.json`, with an example record for each entry. Until `stages.json` holds them, a change that moves a plane number, adds a cluster or adds a direct flow cannot fold.

A function change alone raises the stage count. A change of one function needs the whole cluster revised, because the entities, the internal score and the evidence text change. It needs `PLANE.complexity_measures`, `PLANE.complexity_derivations` and `PLANE.delta_above_essential`, because N1 and C change. A function whose flow adds or removes an interface between clusters also moves the external score of every cluster, so every cluster is revised.

## G-1 rules

The contract `check` also runs one rule per row of section `decomposition` in the G-1 recon, `g1-dataflows-decomposition-ffbd.md`. The rule ID is the row ID, such as `DEC.R16`. The `guide_row` is the rule ID. The c1v `file:line` of the row stays in private files. The recon status is a hint and never the rule. A rule reads the c1v field names and shapes. A field the design names differently fails its rule.

The type, range and enum rules judge a field against the pinned schema in `references/decomposition-plane.schema.json`. The cluster rules are `record` rules named by `cluster_id`, so a bad old cluster counts under `<id>.baseline` and a bad cluster of the open change refuses the fold. A rule that cannot run is a `not_run` rule.

| Rule | Class | Tests | Older rule |
|---|---|---|---|
| R01 to R05 | stage | `_schema` literal, `_phase_status` enum, `decomposition_plane` enum, `plane_alignment_score` 0 to 1, `plane_rationale` string. | S1 |
| R06 | stage | N1 to N4 are whole numbers, 0 or more. | S1 |
| R07, R08 | stage | `C_sum` equals N1+N2+N3+N4. `C_boothroyd_dewhurst` equals the cube root of N1\*N2\*N3, to two places. Both stored values. | S1, P9 |
| R09 | stage | `complexity_source` enum. | S1 |
| R10, R11 | stage | `complexity_derivations.sum` has `formula` and `kb_source`. `inputs` may be absent. `boothroyd_dewhurst` is optional. | S1 |
| R12 to R14 | stage | `essential_complexity` whole number 0 or more, `delta_above_essential` whole number, `gratuitous_complexity_flag` boolean. | S1 |
| R15 | stage | `level_1_clusters` is a list with at least one cluster. | S1 |
| R16 to R20 | record | A cluster has string `cluster_id` and `name`, non-empty string list `entities`, two scores from 0 to 1, boolean `level_2_detail_populated`, string `level_2_relationship_evidence`. | S1 |
| R21 | record | `needs_subdivision` and `consider_merging_level` are booleans when present. Absent means false. | S1 |
| R22, R23 | stage | `conway_law_alignment` holds its three nullable keys when present. `method_refs` holds source refs when present. | S1 |
| R24 | stage | A `complete` file has `level_2_detail_populated` true on every cluster. | P7, P14 |
| R25 | record | No cluster lists more than 9 entities. | P6 |
| R26 | stage | A `complete` file has `plane_alignment_score` of at least 0.5. | P12 |
| R28 | stage | N1 equals the function count. N3 and N4 equal the recomputed interfaces and flow classes. N1 is judged even when P1 to P4 fail. | P9 |
| R29 | stage | `delta_above_essential` equals `C_sum` minus `essential_complexity`. The flag is true when the delta is above 0. | P9 |
| R30 | stage | `C_sum` is above `essential_complexity`. | none |
| R31 | stage | The file holds 5 to 9 level 1 clusters. | none |
| R32 | record | A cluster over 9 entities has `needs_subdivision` true. A cluster under 5 has `consider_merging_level` true. | P6 |
| R33 | record | Both coupling scores follow the formulas, recomputed from the flows. | P9 |
| R34 | stage | When a structure is stated and `aligned` is false, `misalignment_notes` holds `high_severity_advisory`. | none |
| R35 | stage | `formula`, `kb_source` and `kb_section` of each derivation equal the literals of the knowledge file. | none |
| R36 | stage | `plane_alignment_score` equals the share of the 12 other planes that the `plane_alignment` rows of the functions file mark aligned. | P11 |
| R27, R37 | none | See below. | none |
| R38 | stage | The clusters list at most 81 entities, and the functions file at most 81 functions. | none |

- R28 and R33 are `not_run` when P1 to P4 fail, as P9 is. R28 still reports a wrong N1.
- R29 and R30 are `not_run` when `C_sum` or `essential_complexity` is not a number. R26 is `not_run` for a `complete` file without a score. R36 is `not_run` without `plane_alignment` rows.
- R33 compares the scores to three places. It leaves the evidence text alone, because the source calls it a "short description" and fixes no text. The older P9 compares the whole text.
- R30 tests the second sentence of its row, that the actual complexity exceeds the essential one. Whether the estimate is independent needs a human.
- R34 puts the advisory in `misalignment_notes`, because the schema has no other field for a note.
- R27 has no rule. The row says the schema rejects unknown keys. The stage contract says every stage ignores them, as the Zod source does.
- R37 has no rule. Whether a function name names a product or a part is a judgment, and the source says "where possible".
- The older `build` command writes `essential_complexity` equal to C and a shorter `kb_section`, so a file it writes fails R30 and R35. The older commands keep their behavior.

## Draw

`scripts/decomposition.py draw --copy <copy> --out decomposition-<YYYYMMDDTHHMMSSZ>.openflow.json` writes one page named `Decomposition`. It draws one frame for each cluster of the plane file, one node for each function of the functions file inside the frame of its `group`, and one connector for each entry of `direct_flows`, labeled with its flow ID. The converter wraps the page in one root frame that carries the title, so the page holds that frame plus the clusters plus the functions. `source_sha256` is `copy_sha256` of the copy. A function in a group with no cluster, or a direct flow that names a function that is not there, is bad input and exit 2.
