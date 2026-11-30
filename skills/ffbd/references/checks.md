# FFBD checks

`scripts/ffbd.py check` runs every check below and prints one line per check. Each line is `PASS`, `FAIL` with the items, or `GAP` with the reason. A `GAP` never counts as a pass.

## Verdict rule

- `BLOCKED`: K1 to K4 fail. The inputs or ids are broken, so later checks mean nothing.
- `ISSUES`: any other check fails, or the schema check is a `GAP`.
- `PASS`: every check passes.

## Checks

| Id | Check | Source of the rule |
|---|---|---|
| K1 | Every decomposition leaf maps to exactly one function, and the names match. Missing flow assignment is `BLOCKED`. | The decomposition schema copy and the id rule of the ffbd schema copy. |
| K2 | Every flow in the data flow file belongs to exactly one function, or to one `direct_flows` pair. | The schema copy. |
| K3 | Every flow id a function names exists in the data flow file. | The schema copy. |
| K4 | Every arrow end is a group, a function, or a gate node `X.N` or `X.N.close`. | The schema copy, for arrows. |
| K5 | Every function has an arrow in and an arrow out, unless it sets `entry` or `exit`. | Method note on validation and common mistakes |
| K6 | Every gate is drawn, opens and closes, or sets `router_reason`. | Method note on logic gates, step 5.2 |
| K7 | `OR` and `AND` gates have `guard`. `IT` gates have `termination`. | Method note on logic gates. The Zod refine is weaker. |
| K8 | Remove every `IT` gate node. No cycle is left. | Method note on logic gates |
| K9 | Level balance both ways. Each group link in a group diagram has an `F.0` path, and each `F.0` arrow has a lower arrow. | Method note on hierarchical FFBDs |
| K10 | Every flow with a function at both ends has an arrow path from its source function to its sink function. | Replaces the coverage count, which passes by construction. |
| K11 | A function with more than one exit sets `multi_exit_reason`. Gate nodes are exempt. | Method note on logic gates |
| K12 | A function with two `performers`, or " or " in its name, names a `split_gate` with an arrow into it, or is split. | Method note on functional blocks, one verb and one object |
| K13 | Every `precedes` arrow has `kind_reason`. | Method note on arrows and flow, step 4.2 |
| K14 | Every cross-cutting item attaches to at least one function, by explicit list. | Spec rule |
| K15 | The cut is approved, or `ffbd.md` holds the line `Cut approved: no`. | The `_phase_status` of the decomposition schema copy. |
| S1 | The JSON passes the pinned schema `references/ffbd-v1.schema.json`. A missing `jsonschema` module is a `GAP`. | The schema copy. |

## Checks the agent runs by hand

| Id | Check |
|---|---|
| R1 | The HTML page shows one SVG per diagram and no `Syntax error` text. Check again after every layout change. |
| R2 | The `.openflow.json` scene has one frame per diagram. Node and connector counts per frame match the build output. |
| R3 | Every frame was viewed as a picture with `theme: dark`. List each frame id with its result. |

## Contract form

`scripts/ffbd.py check --copy` runs every check above on a merged copy. It writes one rule per check. The report follows `change/references/stage-report.schema.json`.

- The rule ID is `FFBD.` plus the check ID, such as `FFBD.K7`. The guide row is the rule ID.
- K5, K11 and K12 start every item with a function ID. Each gives a record rule, `FFBD.K5`, and a stage rule, `FFBD.K5.baseline`.
- The record rule holds the functions of the open change. The baseline rule holds every other failing function.
- Every other check is one stage rule. Its evidence is the full item list of the old command.
- S1 validates the copy against `references/ffbd-v1.schema.json`. Failing functions go to `FFBD.S1` and `FFBD.S1.baseline`. Other errors go to `FFBD.S1.root` as pointers.

S1 ignores a key the schema does not name, as the Zod source and `apply` do. A missing required field, a wrong type and a wrong enum value still fail.

The check needs `--upstream data-flows=<copy>` and `--upstream decomposition=<copy>`. A missing copy exits 2. The flags `--spec` and `--page` are optional.

- K13 does not run when the copy holds a `precedes` arrow and no spec is given. Only the spec holds `kind_reason`.
- K15 does not run without `--spec` or `--page`, unless the decomposition `_phase_status` is `complete`.
- K5, K6 and K11 run on the JSON alone. The spec only removes items, such as a declared `entry` or `router_reason`.
- K2 and K3 run on the JSON alone. The spec only adds items, from its function and flow lists.
- K1, K9, K10, K12 and K14 run on the JSON alone. The spec can add items and can remove items.
- K4, K7, K8 and S1 never read the spec or the page.

A malformed record never stops the check. The record that the checks cannot read fails S1. A check that cannot read the copy does not run.

A rule that does not run is a failing stage rule marked `not_run`. Its one evidence item is the reason. A rule that ran and failed is never marked. The old GAP result maps to `not_run` too. No check of this stage blocks another, so none is skipped for that cause.

## G-1 rules

The guide recon of 2026-11-15 audited this stage against the c1v standard. Its section `ffbd` has 137 rows, `FFBD.R01` to `FFBD.R137`. Each row with a rule is one rule of `scripts/ffbd.py check --copy`. The rule ID is the row ID and the guide row is the rule ID. The c1v `file:line` of each row stays in private files. The table `G1_ROWS` in the script holds the class of each rule.

| Rows | What the rule judges |
|---|---|
| `R01` to `R28` | One part of the pinned `ffbd-v1.schema.json` per row, such as one field of a function. |
| `R40` to `R61` | The M2 handoff document, from the pinned phase 0a schema. |
| `R62` to `R71` | The shortcuts and reference blocks document, from the pinned phase 6 schema. |
| `R72` to `R104` | The decision matrix handoff, from the pinned phase 11 schema. |
| `R105` to `R107` | A function with a `box_kind` from the engine decision. |
| `R108` to `R119` | The agent rules, written against `functions`, `arrows` and `logic_gates`. |
| `R120` to `R134` | Arrow kinds, gates, sub-diagram size, use case coverage and the plane. |

### How a row becomes a rule

- A row of a schema takes its pattern, enum and required fields from the pinned file. The rule keeps only the properties the row names, so a row about one field never fails on another. A field with a Zod default passes when absent.
- A record rule reports through `per_record`. Its IDs are function IDs, gate IDs, or the owner of an arrow. A gate ID is its record ID, so a bad gate in the change is a record failure. A phase document element has no record, so it always counts under the `.baseline` rule.
- The owner of an arrow is the first of these that the change names: the `id` its record body carries, the function at its from end, the function at its to end. With none named, it is the from end function. So a bad arrow carried by a revised function fails that function, and a bad arrow of another function counts under the baseline rule.
- A rule never reads `--spec`. The spec holds `entry`, `exit`, `router_reason` and `kind_reason`, which c1v does not have.
- A gate has an open node, which is the gate ID or `<id>.open`, and a close node `<id>.close`. The schema names no node. The one c1v instance uses `.open` and `.close`.
- A rule that lacks an input is `not_run` with the reason.

### Phase documents

A phase document is the file of the copy whose `_schema` is `module-3.<slug>`, with or without `.v1`. The slugs are `phase-0a-ingest-m2-handoff`, `phase-6-shortcuts-reference-blocks` and `phase-11-ffbd-to-decision-matrix`. A phase document enters the copy only when the manifest lists it as an artifact of the `ffbd` stage. The manifest of the first design lists none. The first rule of each document, `R40`, `R62` and `R72`, fails as a stage rule when the copy holds no such document. Every other rule of the document is `not_run` with the reason `the copy holds no module-3.<slug> document`.

### Use cases

`R118` and `R132` take the use case list from `use_cases` of the functions in the `decomposition-functions-v1-*.json` file of the decomposition copy. They are `not_run` when that file lists none. `ffbd` has no edge from `use-cases` in `stages.json`.

### Pairs with the older rules

| G-1 rule | Older rule | Difference |
|---|---|---|
| `R28` | `K3` | `K3` also checks outputs and the spec. `R28` follows the schema copy, which names inputs. |
| `R115` | `K4` | The same endpoints. `R115` also fails a copy with no arrows. |
| `R116` | `K6` | `K6` lets the spec excuse a missing close. `R116` does not. |
| `R24`, `R117` | `K7` | `R24` takes a guard or a termination, as the Zod refine does. `K7` asks a guard on OR and AND and a termination on IT. `R117` asks a termination on IT. |
| `R01` to `R28` | `S1` | `S1` validates the whole file. A schema fault counts under `S1` and under its own row. |
| `R134` | `K1` | `R134` matches names to the plane. `K1` matches the IDs `F.x` to `C.x`. |
| `R120`, `R122` | `K13` | `K13` asks for a reason on each `precedes` arrow. The spec holds it. |

### Rows with no rule

| Rows | Why |
|---|---|
| `R29`, `R30`, `R31` | They say the schema rejects extra keys. The stage contract says every stage ignores unknown keys. |
| `R32`, `R33`, `R34`, `R35`, `R36`, `R37`, `R38`, `R39` | No rule: flat shape, barred by the module shape rule. They cite the flat ffbd schema of c1v. |
| `R109` | No rule: flat shape, barred by the module shape rule. The row needs `isCoreValue`, and the module shape has no field for a core value function. |
| `R113`, `R127`, `R131` | They need a human to judge a verb phrase, a runtime choice or a significant input. `R114` holds the one test the source gives for names. |
| `R123` | The system entry and exit are marked only in the spec. `K5` holds the rule. |
| `R130`, `R133` | The module shape has no field for where a reference block sits or for how a concern was classified. |
| `R135`, `R136`, `R137` | Not a design rule. |

### Rules reported in another class than the recon column

`R105`, `R106` and `R107` say the FFBD holds a function of a kind. `R122` says trigger is the common arrow type, and the rule asks for more than half. None has one element to blame, so each is a `stage` rule.

## Records of a change

`apply` takes six record shapes, and each lands in the place the live targets in `skills/change/stages.json` give it.

| Record ID | Lands in | `apply` checks |
|---|---|---|
| `F.N`, `F.N.M` | `/functions` | The function schema, `source_uc` that names a use case (`R118`), a name that is no noun phrase (`R114`), and each carried arrow in `arrows` and `replaces_arrows` against the arrow schema. |
| `OR.N`, `AND.N`, `IT.N` | `/logic_gates` | The gate schema, a guard or a termination (`R24`), a termination on an IT gate (`R117`). |
| `CC.N` | `/cross_cutting_pervasive` | The schema of the row. |
| `DB.<name>` | `/data_blocks`, found by `name` | The schema of the block. A retire names the block in its body. |
| `ARW.<name>` | `/arrows`, found by `from`, `to` and `kind` | The arrow schema. A retire names the arrow in its body. A body may carry `id` equal to the record ID. |
| `EFF.ffbd.<CR>` | `stage-effects.json` | The shape only. |

A rule that reads the copy, such as `R111`, `R28` or `R134`, is left to `check`.

### Companions

A new function raises `K1`, `K3`, `R28` and `R134` unless the other stages add its parts in the same change. The data-flows stage adds the flow it reads, `DE.NN`. The decomposition stage adds its entity `C<g>.<n>`, and a use case in the functions file for `R118`. A new cross-cutting row raises `K14` until a function record cites it in `source_cc`. A copy that holds a phase 11 document raises `R75` for each new function, because the flat list names it. No stage target takes a phase document.
