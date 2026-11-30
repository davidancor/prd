# Design review checks

The review is not a stage. `stages.json` has no row for it, and it has no `apply` and no `draw`. It reads stage files and writes findings. It changes no stage file.

## Commands and exit codes

| Command | Does | Exit codes |
|---|---|---|
| `prepare` | Reads each stage file once and writes one packet: for each rule, the records the reader judges | 0 written. 2 bad input, nothing written |
| `check` | Judges one findings file against its packet and the stage files, and writes one report | 0 pass. 1 a rule fails or did not run. 2 bad input, no report |
| `build` | Writes the markdown from the findings file | 0 written. 1 a check rule fails, nothing written. 2 bad input |

Bad input, exit 2:

- A file is missing or is not JSON, or an output file exists. No command overwrites a file.
- `--stage` names a stage this review does not read, or its file names another `_schema`. The `_schema` of a stage file ends in `.class-model.v1`, `.data-schema.v1`, `.api-design.v1` or `.decomposition-functions.v1`.
- A rule file has a rule with no `Test`, `Break`, `Fix` or `Reads` line, reads a `<stage>:<kind>` this skill does not know, or names an unknown context.
- `--context` names an input other than `data-flows`, or its file names another `_schema`. A data flows `_schema` ends in `data-flows.v1` or `data_flows.v1`.
- The findings file pins another packet hash than the packet given.
- A rule file, a stage file or a context file changed after `prepare`. Run `prepare` again, then judge the new packet.
- `check` or `build` runs with no `jsonschema` module.

## The packet

`prepare --stage <stage>=<file or copy folder>... [--author-session <stage>=<session>]... [--context data-flows=<file or copy folder>] --out <packet.json>`

| Field | Holds |
|---|---|
| `stage_files` | For each stage: its path, its `sha256` in the `stage_contract.canonical` form, and `author_session` |
| `rules_sha256` | The canonical hash of the rules that `prepare` read from the three rule files |
| `rules` | For each rule: its title, its test, its reads, its `rows`, and `missing`, the reads whose stage file was not given |
| `records` | For each stage and kind: each record by name, with the fields the reader judges and the class model records it cites |
| `context` | For `data-flows`: its path and `sha256`, each flow by ID with its name, description, source, sink, payload fields and the records it reads and writes, and the names of the processes and externals |

- The packet hash leaves out each `path`, of a stage file or a context file, and `produced_at`. A findings file pins that hash in `packet_sha256`. A moved folder keeps its findings.
- An author session with no `--author-session` stays empty and is marked `estimate`. `DR.K7` then fails. No stage file holds a session, so the reader gives it.
- A rule whose every read lacks its stage file is `not_run`. A rule that lacks one read of several runs, and names the missing read.
- A rule with a `Context` line is `not_run` when that context is not given. Six rules need the data flows: `DR.N5`, `DR.N6`, `DR.C14`, `DR.C17`, `DR.S12` and `DR.S14`.

### Record names

- A record with an `id` field is named by it, such as `CO.02.04`.
- A column, attribute or operation with no `id` is named by its parent and its name, such as `TB.01#email`.
- Any other record with no `id` is named by its kind and its name, word or flow, such as `exclusions#DE.05`.
- A second record of one name takes `~2`, a third `~3`, in file order.
- `check` names records the same way, so a name in the findings file finds its record in the stage file.

### Reads and filters

A `Reads` line names one or more `` `<stage>:<kind>` ``. Each brace filter keeps the records whose field holds one of its values, in any case. A value that starts with `*` matches the end of the field, and a value that ends with `*` matches its start, so `varchar*` keeps `varchar(255)`. A dotted field reads a nested value, such as `trace.flows`.

| Stage | Kinds |
|---|---|
| `class-model` | `classes`, `attributes`, `operations`, `associations`, `enums`, `value_objects`, `vocabulary` |
| `data-schema` | `tables`, `columns` |
| `api-design` | `operations`, `errors`, `auth_schemes`, `schemas`, `exclusions`, `adapter_calls`, `non_api_interfaces` |
| `decomposition` | `functions` |

| Named filter | Keeps a record when the field |
|---|---|
| `@nonempty` | holds a value that is not null, empty text, an empty list or an empty object |
| `@empty` | is absent, or holds one of those empty values |
| `@sql-reserved` | holds a reserved word of the SQL standard or of Postgres, in any case |

## The findings file

The reader writes it. Schema: `design-review.schema.json`, `prd.design-review.v1`.

| Field | Holds |
|---|---|
| `packet_sha256` | The hash of the packet the reader judged |
| `reviewer_session` | The session that wrote the findings |
| `verdicts` | One per rule: `findings` or `no_finding`, and `records_judged` |
| `findings` | `DF-n`: the rule, the stage, the records by name, the evidence, a severity, where the fix lands and the fix |
| `collisions` | `DC-n`: two or more findings, and a ruling or the mark `open` |

A finding is final when no open collision holds it.

## Rules

`guide_row` is the rule ID. A `record` rule judges single findings. A `stage` rule judges the whole file.

| Rule | Class | Passes when |
|---|---|---|
| `DR.K0` | record | The findings file meets `design-review.schema.json`. |
| `DR.K1` | record | Every finding cites a rule ID that one of the three rule files holds. |
| `DR.K2` | record | Every record a finding names exists in the stage file of the finding, and is a row of the finding's rule in the packet. |
| `DR.K3` | record | Every evidence item names a record of its finding, and a field of that record. The field text holds the quote. A field that is not text is read as its canonical JSON. The record is the one named, never its parent. |
| `DR.K4` | record | Every finding says where the fix lands: `spec`, `build-rule` or `upstream:<stage>`. The stage is a row of `stages.json` or has a `stage-row-proposed.json`, and it is not the finding's own stage. An output file is never a place for a fix. |
| `DR.K5` | stage | The collision table exists. Each pair of findings on one thing with two fix targets is in one of its rows. Each row names findings that exist and has a ruling or the mark `open`. |
| `DR.K6` | stage | Every rule that ran has one verdict. Its `records_judged` equals the rows of the rule in the packet. A `findings` verdict has a finding of the rule, and a `no_finding` verdict has none. No verdict names a rule that is not in the files, or a rule that did not run. |
| `DR.K6.not_run` | stage | Every rule read a stage file and had its context. Otherwise it is `not_run` and names each rule that could not run. |
| `DR.K7` | stage | The findings file names a reviewer session, each stage file has an author session, and no author session equals the reviewer session. A build session does not score its own work. |
| `DR.K8` | stage | The markdown given with `--markdown` holds the line `Findings: n. Collisions: m.` with the counts of the JSON. Each finding and collision ID is the first cell of one table row, and no other ID is. `not_run` without the flag. |

### One thing, for DR.K5

- The fix target of a finding is `<stage>:<fix_lands>`, such as `data-schema:spec` or `class-model:upstream:data-flows`.
- Two findings are on one thing when one names a record that the other names or cites.
- A record cites a class model record through these fields: a table's `class_refs`, a column's `attribute_ref`, `association_ref` and `also_attribute_refs`, an API operation's `resource`, and an API schema's `class`.
- Two records that only cite one class are two things. Two operations of one class are two operations.
- Two findings that land in one stage by two routes still need a row. The ruling says which one carries the change.
- The reader may add rows for conflicts the script cannot see.

## What build refuses

`build` runs `DR.K0` to `DR.K7` first. When any of them fails, it writes nothing and prints each failing rule with its first evidence. A rule that did not run does not stop the build. The markdown lists it under "Rules that did not run". `build` then reads its own markdown back with the `DR.K8` parse before it writes the file.
