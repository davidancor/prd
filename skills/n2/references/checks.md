# N² checks

## Verdicts

`BLOCKED` means missing, malformed or inconsistent inputs, or an unsafe overwrite request. Fix these before building.
`ISSUES` means the model was built but at least one data check failed or has a gap.
`PASS` means all data checks passed. Drawing verification remains separate until R1, R2 and R3 pass.

Exit codes are 0 for data `PASS`, 1 for `ISSUES`, and 2 for `BLOCKED`.
Do not weaken a check to obtain a green result. Preserve unresolved facts and describe their effect.

## Data checks

| Id | Check |
|---|---|
| S1 | Shape matches the pinned N2 schema. A missing or broken validator reports `GAP`. |
| K1 | Subsystems and complete function coverage match upstream, including isolated functions. |
| K2 | Directed cells and evidence match source derivation. Missing, duplicate, invented or reversed cells fail. |
| K3 | External boundary and full flow ledger match source evidence. |
| K4 | Full arrow ledger matches native FFBD edges and gate paths. |
| K5 | Four input hashes, combined hash and schema provenance match. |
| K6 | Fan counts use distinct evidenced neighbours with the stated hub threshold. |
| K7 | Hops exist, connect and match routes. Feedback closes. Every hop has direct or leaf evidence. |
| K8 | At least one named system flow exists. |
| K9 | Closed loops exist, or the spec gives a no-loop reason and the FFBD arrows hold no cycle. |
| K10 | Cut approval includes a quote, alignment reaches 0.5, and the plane is not in progress. |
| K11 | No contradictory external/direct source assignments remain. |
| K12 | No candidate-only cells remain unresolved. |
| K13 | No listed open decisions remain. |
| K14 | Explicit arrow witnesses are continuous leaf-level walks, match their routes, and close at the same leaf for loops. |
| K15 | No unresolved flow placement or unmapped non-boundary arrows remain. |
| K16 | `ready` is false, `status` is `provisional` or `data_checked`, and the project id and name match the spec and handoff. |

The checker re-derives source evidence rather than trusting generated coverage counters.
Pinned source hashes reject unreviewed upstream changes. Output mutations are checked against the pinned inputs.
Updating a pin after review does not prove the source model itself is correct.
K1 through K6 compare complete evidence fields. Independently tested mutations exercise missing cells, paths, ownership and external direction.

Shared-record evidence inside a direct/control cell remains candidate evidence. Passing K12 does not validate those storage hypotheses.
S1 validates the base shape. The Python checks enforce boundary rules that JSON Schema cannot express.

## Contract form

`check --copy <copy> --report <report.json> --upstream <stage>=<copy>` runs every check above on a merged copy.
The copy holds `n2-chart-*.json` and `n2-spec-*.json`. Pass the `decomposition`, `ffbd` and `data-flows` copies with `--upstream`.
The check never reads the input paths inside the spec.

Each rule ID is `N2.` plus the check ID. A pin is the sha256 of the upstream copy file, not of the original file.
A chart pins the original files. A copy of a changed design fails K5 until someone builds the chart again.

| Rule ID | Class | Meaning |
|---|---|---|
| `N2.S1`, `N2.S1.baseline` | record, stage | Schema errors inside one `IF-` or `EXT-` element. The ID is the element ID. |
| `N2.S1.root` | stage | Schema errors outside those elements. Each item is a JSON pointer and a message. |
| `N2.K2`, `N2.K3` and `.baseline` | record, stage | A chart cell or boundary row that differs from the source derivation. |
| `N2.K2.other`, `N2.K3.other` | stage | A derived cell or row the chart lacks, a changed order, or a changed ledger. |
| `N2.K1`, `K4` to `K16` | stage | One rule for the whole chart. Evidence names the items that differ. |
| `N2.BLOCKED` | stage | The derivation refused the inputs. The evidence is the reason. |
| `N2.BLOCKED.snapshot` | stage | The spec pins hashes that differ from the upstream copies. |

The older `BLOCKED` verdict is not an exit code in this form. `N2.BLOCKED` fails like any other rule.
When the derivation is refused, K1 to K6, K11 and K16 cannot run. The report marks each one `not_run` with the reason `not evaluated: <reason>`.
K7 is `not_run` too, unless its hop checks already found a problem. The other checks still run.

An old `GAP` is a failing stage rule. K12, K13 and K15 are gaps that ran and found unresolved facts, so they are never `not_run`.
A check that raises on bad data fails its own rule and is never `not_run`.

`record` rules judge only the IDs that `merge-provenance.json` lists in `change_records`.
Exit codes are 0 for pass, 1 for any failing rule, and 2 for bad input. A missing `jsonschema` module is bad input.

`apply` knows these record kinds. A retire record needs no body. `EFF.n2.<CR>` records get the shape check only. Extra fields pass.

| ID | Lands in | Checked against |
|---|---|---|
| `IF.<nn>` | `/rows` | The row of `n2-matrix.schema.json`. |
| `IF-<n>` | `/interfaces` | The older element schema, then R44, R45, R53 and R37: `endpoints_count`, a label of 1 to 25 characters, two different ends. |
| `EXT-<n>` | `/external_interfaces` | The older element schema, then R47: `from`, `to` and `data`. |
| `SUB.<id>` | `/subsystems` | The older element schema, then R51. The element ID drops the prefix. |
| `SF-<n>`, `CL-<n>` | `/system_flows`, `/control_loops` | The older element schema, then R41 and R42: a `path` that has 2 nodes, or 3 and closes. |
| `PROJECT.interface_type`, `PROJECT.qfd_target_endpoints` | `/project` | R39 and R44: `value` is `operational` or `design`, or a number above 0. |
| `AXIS.F.<n>` | `/functions_axis` | The shape only, for an add or a retire. The merge adds or removes the plain value `F.<n>`. A revise is refused. |

The targets for these kinds are live in `skills/change/stages.json`. `scripts/fixtures/n2-merge-targets.json` holds the same list with an example record for each.
The class `FoldPath` of `scripts/test_n2_contract.py` merges one record of each kind into the clean fixture, runs `check`, and asserts no record failure and no rise in stage failures.
It also folds an `AXIS.F.5` record with the row `IF.06` that uses it. The row alone fails R37 and raises R46.
An `IF-` record folds only into a chart that also holds `rows`. Without `rows`, the module-7 rules judge the `interfaces` elements, and every `IF-` ID fails R01.
`draw --copy <copy> --out n2-<YYYYMMDDTHHMMSSZ>.openflow.json` writes the matrix drawing from `n2.ofk`.

## G-1 rules

`check --copy` also runs 36 rules, one for each row of the G-1 recon of the pinned standard in `sources.md`.
Each reports under its row ID, `N2.R01` to `N2.R53`. A record rule also reports `<ID>.baseline`, as above. The `guide_row` is the rule ID. The c1v source line of the row stays in private files.
The older rules stay and keep their IDs. The G-1 rules judge the n2-matrix standard, so a chart in the older `n2_chart.v1` shape fails most of them.

### The names a rule reads

A rule reads the field names of its own source line and no others.

- R01 to R22, R24 and R25 read the module 7 matrix schema: `rows`, `producer`, `consumer`, `payload_name`, `data_flow_ref`, `sync_style`.
- Their records are the elements of `rows`. A chart with no `rows` gets its `interfaces` elements judged, because `stages.json` merges `IF-` records there.
- R36 to R53 read the c1v chart template and its converter script: `interfaces` with `from`, `to`, `name`, `data`, `endpoints_count`, then `subsystems`, `external_interfaces`, `system_flows` and `control_loops` with `path`, and `project`.
- A chart with `rows` and no `interfaces` is read through the module-7 names of the same concepts: `producer`, `consumer`, `payload_name`.
- A field the source names and the chart lacks fails the rule. Only a guard in the source excuses it.

R09, R10 and R22 skip a row with no `data_flow_ref`, because the c1v agent guards on it.
R05 fails that row, because the pinned schema requires the key.

### What each rule passes

Evidence of a record rule is the element ID. Evidence of a stage rule is a JSON pointer or an ID.
R01 to R08 and R11 to R19 test each field against its property in `n2-matrix.schema.json`. The schema is read through `zod_view`, so unknown keys inside a property are ignored. R09 and R10 name one predicate under two IDs, as the c1v agent does.

| Rule | Class | Passes when |
|---|---|---|
| R01 to R08 | record | The row has the field, and the value fits the pinned property: `id` is `IF.NN`, `sync_style` and `criticality` are in their enums. |
| R09, R10 | record | A row whose `data_flow_ref` resolves has the criticality of that flow, or a non-blank `criticality_override_rationale`. |
| R11 to R19 | stage | The root field is present and fits its property. `mermaid_path` may be absent. `rows` needs one element. |
| R21 | record | `producer` and `consumer` are function IDs of the FFBD. |
| R22 | record | A set `data_flow_ref` is the ID of an entry of the data flows. |
| R24 | stage | The top-level pair of each row is one the FFBD edges join. An edge with a gate end is not an adjacency. |
| R25 | stage | The FFBD has a top-level function and a cross-function edge, and the matrix has a row. A missing list counts as empty. |
| R36 | record | No `(from, to)` pair appears twice. Every member of a repeated pair fails. |
| R37 | record | Interface IDs are unique. `from` and `to` are listed subsystems and differ. |
| R39 | stage | `project.interface_type` is `operational` or `design`. |
| R40 | stage | `system_flows` holds one flow. |
| R41, R42 | record | Each step of a `path` has an interface. A flow path has at least two nodes. A loop path has at least three and ends where it starts. |
| R44 | stage | `project.qfd_target_endpoints` is set, each interface has `endpoints_count`, and the total is within 25 percent of the target. |
| R45 | record | A label is at most 25 characters. |
| R46 | stage | `external_interfaces` is a list, and no matrix interface ends outside the listed subsystems. |
| R47 | record | An external interface has `id`, `from`, `to` and `data`, each non-blank. |
| R49 | stage | The chart has 4 to 9 subsystems. |
| R51 | record | A subsystem has a non-blank description of at most two sentences. |
| R53 | record | An interface has a non-blank label. |

Pairs with an older rule. R40 and K8 say the same thing, and both stay.
R41 and R42 overlap K7 on hops and loop closure. R36 and R37 overlap K2 on duplicate cells. R46 and R47 overlap K3 on the boundary rows.
R01 to R19 and S1 both judge the shape of the chart, against two different schemas.
R43 would pair with K6, and has no rule.

R24 follows the c1v engine as written.
The engine keeps an edge only when both ends project to a top-level `F.N` function. An edge into or out of a gate such as `OR.7` is dropped.
R25 combines two refusals of the c1v engine: the refusal for no top-level function and the refusal for no cross-function edge. A comment of the engine adds that it ships no empty matrix.
R37 lists three checks of the c1v converter script that its row text names. The script also checks duplicate subsystem IDs. That check has no row, so it has no rule.

### Rows with no rule

| Row | Reason |
|---|---|
| R20 | No rule: it contradicts the contract's schema rule. The row asks for `additionalProperties: false`. `stage-contract.md` says every stage ignores unknown keys, as the Zod source does. |
| R23, R26 to R34 | They need the M5 form class of each function and the intake discriminators. No copy holds them. The engine writes `interface_id`, a field the module 7 matrix schema lacks. |
| R35 | It is a reading convention for the drawn matrix. R02, R03 and R37 judge the stored sender and receiver. |
| R38 | No field marks a row as a request or a response. A rule that asked for a mirror of every row would forbid one-way flows. |
| R43 | The hub flag is computed at render time by the c1v converter script, and c1v stores no flag. K6 compares the `fan_counts` of the design to the derivation. |
| R48 | It describes what the Excel fill pass does with a bad interface. The chart property is R37. |
| R50 | Whether a subsystem is a function or an attribute needs judgment. A word list would be an invented rule. |
| R52 | The requirements are downstream of this stage, and no field of an N2 row holds an allocation. |

## Drawing checks

| Id | Required observation |
|---|---|
| R1 | HTML screenshot and DOM assertion show correct dimensions, evidence links and external boundary. |
| R2 | Every canvas frame or exported SVG shows readable, unclipped labels and the correct orientation. |
| R3 | Saved file reopens with the same matrix cells and interface ids. |

Write observations and evidence paths to a timestamped verification file beside the output.
State unchecked rendering explicitly. Schema success, DSL validation and file save are not visual verification.

## Source review

The agent checks scenario meaning, operands, gate feasibility, actual feedback and the stated absence of loops.
Automation proves structural coverage and consistency. It does not approve product decisions or prove runtime execution.
K14 does not simulate AND joins or evaluate branch predicates. The report lists selected branches for review.
Endpoint counts and QFD targets require their own supplied evidence before claiming downstream interface-spec readiness.
