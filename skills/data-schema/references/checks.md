# Data schema checks

`data_schema.py check --copy <copy>` runs every rule below on the data schema of a merged copy. It reads the file, the five upstream copies and the project inputs. It never reads the spec.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every rule passed. |
| 1 | At least one rule failed, or did not run. The report is written. |
| 2 | Bad input: a missing upstream copy, a copy with no `data-schema-v1*.json` file, an unreadable flag file, a report that exists, or no `jsonschema` module. No report is written. |

## Classes of rules

- A `record` rule judges one table, or one record of a root list. A column, key, index or check names its table.
- An item of a record that `merge-provenance.json` lists in `change_records` fails `<rule>`. Every other item counts under `<rule>.baseline`, a stage rule.
- A `stage` rule judges the whole file. Its evidence is an association, a table name, an ID or a count.
- A rule that lacks its input is `not_run`. It counts one failure and never passes.
- A rule that cannot read a malformed record fails itself. The other rules still run.
- The `guide_row` of each rule is its rule ID.
- A record with no `id` field is named by its table and its columns, so the evidence still points at it.

## Inputs of the check

| Flag | Needed by |
|---|---|
| `--upstream class-model=<copy>`, `requirements`, `fmea`, `decision-network`, `form-function` | Every rule. All five are required. |
| `--built-inventory <file>` | `DS.R20`, `DS.R38`, and the built cites of `DS.R36`. The first two do not run without it when the file marks a table built. |
| `--tooling <file>` | The tooling cites of `DS.R36`. |
| `--dbml <file>` | `DS.R15`, `DS.R16`, `DS.R18` and `DS.R29`. |
| `--markdown <file>` | `DS.R30`. |
| `--drawing <file>` | `DS.R31`. |

## The DBML parser

`DS.R18` parses the DBML with the DBML parser package `@dbml/core` 12.1.0, run as `npx -y -p @dbml/core@12.1.0 -c "node dbml_parse.js <file>"`. The package is the reference parser of the DBML language. No regular expression stands in for it.

- When `npx` is missing, the package does not load, or the run times out, `DS.R18` is `not_run` with the reason.
- When the parser refuses the text, `DS.R18` fails with one item per error: `line <n>: <message>`.
- `DS.R15`, `DS.R16` and `DS.R29` read the model the parser exports. They do not run when the DBML does not parse.

## Rules

| Rule | Class | Passes when |
|---|---|---|
| `DS.S1` | record | Each database, standard rule, key alias, enum, table, cross-store link, derived link and not-stored record meets `data-schema.schema.json`, read through `zod_view`. |
| `DS.S1.root` | stage | The file meets the schema outside those records. |
| `DS.R1` | record | Every record cites an upstream ID in a cite field. A database cites a tooling row, a decision or a form. A standard rule cites a requirement, decision, form, failure mode or built code, or is marked Estimate with no cite. A table cites classes, associations or the classes it serves. A column cites an attribute, an association or a standard rule. A key cites an association. An index names what it serves. A check cites a standard rule, attributes or requirements, or is built with its file and line. A link, alias, enum or not-stored record cites its association, enum or class. |
| `DS.R2` | record | Each class a table cites exists in the class model. A junction table cites two associations, or one association with a many end on both sides, that exist. |
| `DS.R3` | record | A junction table has two keys. A cross-store link counts as a key. |
| `DS.R4` | record | Each column cites an attribute that exists in the class model, or a standard rule of the file. A cited association exists too. A column that cites only an association fails. |
| `DS.R5` | record | Every attribute of each class a table holds has a column that cites it, in `attribute_ref` or `also_attribute_refs`, unless the class model marks it derived. One column that two attributes name hides the second. |
| `DS.R6` | record | Each foreign key has `on_delete`, and its `on_delete_reason` is a standard rule of the file. |
| `DS.R7` | stage | Each association of the class model yields a foreign key, a junction table, a cross-store link or a derived link. An association whose end has no table fails. |
| `DS.R8` | record | Each index serves a flow that the class model names, a requirement, or a standard rule of the file. |
| `DS.R9` | stage | No two enums of the file hold one value list. |
| `DS.R10` | record | Each `json` or `jsonb` column names a value object of the class model. |
| `DS.R11` | record | A foreign key whose columns are unique is one to one. |
| `DS.R12` | record | Each SQL type is a type of the engine of its database. A table of a database whose engine has no type list fails, because its types cannot be checked. `not_run` only when no database names an engine. Postgres has a type list. |
| `DS.R13` | record | No column with direct or sensitive personal data sits in a database marked `personal_data: false`. |
| `DS.R14` | record | Each foreign key column set leads an index or the primary key. |
| `DS.R15` | stage | The DBML holds the tables of the JSON, by name. A table of a database whose engine DBML does not hold, such as a warehouse, is left out of both sides. |
| `DS.R16` | stage | Each table sits in the DBML TableGroup of its database. |
| `DS.R17` | record | The check list of a built column equals the values of the design enum of its attribute. |
| `DS.R18` | stage | The DBML parses with the real parser. |
| `DS.R19` | record | No column is added to a built table as not null with no default. Postgres refuses such a column when the table holds rows. |
| `DS.R20` | record | Every constraint of each built table is kept: every built column, its not null, each unique column, unique constraint and unique index, the primary key, each check, and each foreign key. |
| `DS.R21` | record | Every column that a primary key, a foreign key, a key target or an index names exists on its table. A key has column lists of equal length, and an index orders only columns it lists. |
| `DS.R22` | record | A key column is the target table in the singular plus `_id`, or a stem the key column rule names. A key to a natural key column keeps that column's name. A role name is allowed when one table holds two keys to one target, or points at itself. Any other name needs a key alias. |
| `DS.R23` | record | No two tables hold keys to each other. |
| `DS.R24` | record | No table holds a key that its parent table already holds. A key to its own table, and a key made only of columns that a standard rule puts on every table, are no copy. |
| `DS.R25` | stage | No attribute is stored in columns of two tables. |
| `DS.R26` | record | A table with a write path in the class model has a duplicate guard. A primary key the database makes, by identity, sequence, serial type or random UUID, guards nothing. A unique index or a unique column does. |
| `DS.R27` | record | No foreign key references a table of another database. |
| `DS.R28` | record | Each cross-store link joins two tables of two databases as it names them, its columns exist, and it names the check that replaces the key or is marked Estimate. |
| `DS.R29` | stage | The DBML holds the table, column, Ref, index and default counts of the JSON, and the same Ref ends. |
| `DS.R30` | stage | The markdown holds each table, column, key, index, check and link ID as often as the JSON does, as the first cell of a table row, and shows the same number of defaults. |
| `DS.R31` | stage | The drawing holds each table, column, key and link ID as often as the JSON does, and its `source_sha256` is the copy hash. |
| `DS.R32` | record | Each retention mark and personal-data mark cites a requirement or a failure mode that exists, or is empty and marked Estimate. A mark marked Estimate is empty. |
| `DS.R33` | record | A table with a column of personal data has a personal-data mark, or marks it Estimate. |
| `DS.R34` | record | The personal-data class of a column equals that of its attribute, or the column gives `pii_reason`. |
| `DS.R35` | stage | Every ID is used once. No table declares a column twice, and no two tables share a name. |
| `DS.R36` | record | Every other cite resolves: tooling rows, decisions, forms, requirements, failure modes and built code of databases and standard rules, the association and rule of a key alias, the enum of an enum, the database of a table, the cites of checks and indexes, and the association or class of links and not-stored records. |
| `DS.R37` | record | `fk_alias` equals the map that the key aliases give, and each alias column is the key of its association on its table. |
| `DS.R38` | record | A table marked built is in the built inventory, a proposed table is not, and each built column is a built column. A class with a built table keeps that table. |
| `DS.R39` | record | Each column of a money attribute ends in `money_minor_suffix`, and the file sets the suffix. |

## Change records

The change record of a database carries the prefix `DS.`, as in `DS.DB.main`. `ffbd` holds `DB.<name>` records for its data blocks, and rule `T6` of `prd:change` allows a record ID once in a change. The element in the file keeps `DB.main`. `apply` refuses the bare form and names the prefixed one. A problem line of `apply` names the record ID. A rule of `check` names the element. Every other kind keeps its ID, such as `TB.<n>`, `SR.<n>` and `EV.<name>`.

## Build refusals

`build` writes nothing and names the rule when a step cannot resolve what the spec names.

| Rule | The build stops when |
|---|---|
| `DS.S1` | The spec `_schema` is not `prd.data-schema-spec.v1`, or the built file breaks the stage schema. |
| `DS.B1` | A spec entry matches nothing: an optional column or key, a column name, a shared column, a personal-data override, a derived link, a cross-store link that is no link between two databases, a key alias, a key stem or an extra column. |
| `DS.R2` | A spec table names a class that the class model lacks. |
| `DS.R4` | A built column with no attribute, an enum attribute or a kind column needs a standard rule of its role, and the spec has none. An extra column cites no standard rule of the spec. |
| `DS.R5` | Two attributes name one column or one built column, and no shared column entry allows it. |
| `DS.R6`, `DS.R14`, `DS.R22`, `DS.R37`, `DS.R39`, `DS.R10` | A foreign key, a key index, a key column, a key alias, a money column or a value object column needs one standard rule of its role, and the spec has none. |
| `DS.R12` | A domain type, or a value object, has no SQL type in `sql_types`. A value object takes the type under `VO`. |
| `DS.R18`, `DS.R29`, `DS.R30` | The DBML the build made does not parse, or its counts or the markdown IDs differ from the JSON. When the parser cannot run, the build writes the DBML and says so. |
| `DS.R21` | A table key, an index or a key alias names a column that the table lacks. |
| `DS.R36` | A spec table names a database that the spec lacks, or an enum attribute names an enum that the class model lacks. |
| `DS.R38` | A built-only table is not in the built inventory. |

## Rules left to `prd:design-review`

These need a reader. No script here judges them.

- One decision held in several tables by meaning, such as an approval outcome stored beside an approvals table.
- Two tables that record one event, each with its own status list.
- One table with two state columns of different value lists.
- One word for one concept: who did a thing, kept under many column names.
- A date where a timestamp belongs, a period kept as free text, and a time of day kept as text.
- A table with no kind column, so that every field of every kind is optional. A column named with an SQL reserved word.
- A list kept in a JSON column where one row per item belongs.
- An event table with no subject key, so no one can show whose event it is.
- A natural key column with no unique index. Which column is natural is a reading call.
- Whether a table is needed at all.
- A column that copies a column of its parent table by name. `DS.R24` and `DS.R25` find copies by key and by attribute only.
- Whether a write path the class model does not give needs a duplicate guard. `DS.R26` judges only the writes the class model gives.
