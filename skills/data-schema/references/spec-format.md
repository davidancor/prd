# Data schema spec format

The agent writes one spec, `prd.data-schema-spec.v1`. `build` reads it with the class model, four more upstream copies, the tooling input and the built inventory. Every other part of the file comes from those inputs.

The spec holds physical choices only. A class, an attribute, an association or an enum comes from the class model, never from the spec.

## The root

| Key | Holds |
|---|---|
| `_schema` | `prd.data-schema-spec.v1`. |
| `requested_by` | Who asked for the schema, in the user's words. |
| `databases` | One entry per database. See below. |
| `money_minor_suffix` | The suffix of every money column, such as `_minor`. A `Money` attribute gets it on its column name. |
| `sql_types` | A map from domain type to SQL type, such as `{"Timestamp": "timestamptz"}`. An `Enum:` type is `text`, a `VO:` type takes the type under the key `VO`, such as `jsonb` on Postgres or `JSON` on BigQuery, and a list attribute adds `[]`. The build refuses a value object when `VO` is missing. |
| `standard_rules` | The rules of the file. See below. |
| `tables` | One entry per class that a table holds. See below. |
| `key_aliases` | Built columns that hold the key of an association under another name. |
| `cross_store_links` | For a link between two databases, the check that replaces the key. |
| `derived_links` | Associations that need no column, with the reason. |
| `not_stored` | Classes with no table, with the reason. |
| `built_only_tables` | Built tables that hold no class of their own: `{"<table>": {"serves": ["CL.n"], "why": "..."}}`. |
| `optional_columns`, `optional_keys` | A column or key that the data flows leave out of some writer: `{"table", "column" or "association", "why"}`. The column is nullable and keeps the reason. |
| `column_names` | `{"CL.n": {"<attribute>": "<column>"}}`, for an attribute whose name is already a built column with another meaning. |
| `shared_columns` | `{"table", "column", "why"}`, for two attributes that hold one fact in one column. |
| `pii_by_domain_type` | `{"<domain type>": {"pii_class", "why"}}`, for a type whose personal-data class differs from the class model. The column keeps the reason in `pii_reason`. |
| `extra_columns` | `{"CL.n": [{"name", "sql_type", "nullable", "default", "standard_rule", "why"}]}`, for a column with no attribute. It cites a standard rule of the spec. |

A spec entry that matches nothing stops the build on `DS.B1`.

## A database

`{"name", "tooling", "personal_data", "note", "decisions", "forms"}`.

- `tooling` lists rows of the tooling input. The engine of the database is the `product` of its `database` row. With no row, the engine stays empty and is marked Estimate.
- `personal_data: false` marks a database that must hold no direct or sensitive personal data. `DS.R13` judges it.
- `decisions` and `forms` cite the decision network and the form-function stage.

`build` gives each database the ID `DB.<name>`.

## A standard rule

`{"id": "SR.<n>", "name", "rule", "role", "requirements", "decisions", "forms", "failure_modes", "built"}`, plus the mechanics below.

- `rule` is the text of the rule. Other stages read it, so write the names it sets in it, such as the key suffix.
- The cite lists hold upstream IDs. `built` holds built tables and columns, as `table` or `table.column`. A rule with no cite is marked Estimate, `estimate: ["cite"]`.
- `column` adds one column to the tables it applies to: `{"name", "sql_type", "nullable", "default", "identity", "applies"}`. `applies` is `all`, `key` when the table key names the column, `scoped`, `changes`, `command` or `soft_delete`, each read from the spec table entry.
- `index` adds one index to the tables it applies to: `{"columns", "unique", "applies", "where"}`.
- `role` names the part of the build the rule states. The build needs one rule for each role it uses, and stops on the rule of that part when it is missing.

| Role | The rule states |
|---|---|
| `key_column` | The key column rule. `stems` maps a table to the word its keys use, when the table name in the singular is not that word. |
| `fk_alias` | A built column that holds a key keeps its name. Each key alias cites this rule. |
| `money_unit` | Money columns end in the suffix and hold whole minor units. |
| `on_delete` | The delete action of every foreign key, in `on_delete`. |
| `fk_index` | Every foreign key leads an index. |
| `built_column` | A built column with no attribute stays as built. |
| `enum_check` | An enum is a column with a check list. |
| `value_object` | A value object is one JSON column. |
| `discriminator` | The kind column of a table that holds several classes. |

The file keeps `standard_rules`, `money_minor_suffix` and `fk_alias` at the root. The coding guidelines stage reads the names they set.

## A table entry

`{"class", "table", "db", "key", "changes", "command", "soft_delete", "scoped", "discriminator", "unique", "index", "retention", "personal_data"}`.

- One entry per class. Two classes with one `table` share it, and each names `discriminator: {"column", "value"}`.
- A class with a built table names that table. A missing column is an addition to it, never a new table.
- `key` lists the primary key columns. A built table may leave it out and keep its built key. Every key column must come from an attribute, a standard rule or the built table.
- `unique` and `index` add indexes: `{"columns", "where", "serves", "why"}`. `serves` is a flow, a requirement or a standard rule.
- `retention` is `{"rule", "requirements", "failure_modes"}`. `personal_data` is `{"handling", "requirements", "failure_modes"}`. A mark with no source stays empty and is marked Estimate.

## A key alias

`{"table", "role", "column", "reason"}`. `role` is the association role, without `_id`. `build` gives each alias the ID `KA.<n>`, the association it serves and the `fk_alias` rule, and writes the root map `fk_alias` from the aliases.

## What build derives

- A built table keeps every built column, its not null, its default, its unique, its checks and its indexes. A column whose name a class attribute cites as its built column takes that attribute.
- An attribute column is not null when the attribute is required and the table holds one class. A column added to a built table is nullable with a backfill step, unless it has a default.
- An association with a many end on both sides becomes a junction table. Any other association becomes a key on the table of its to-one end.
- A key column is named by the key column rule, or by the alias of its role. A key between two databases becomes a cross-store link with no foreign key.
- Each foreign key gets the delete action of the `on_delete` rule and an index of the `fk_index` rule, unless an index already leads with its columns.

## The built inventory

`--built-inventory` is the project input `built-inventory`, the file the class model also reads:

    {"head": "<commit>", "tables": {"<table>": {"db", "file", "line",
      "columns": [{"name", "sql_type", "rest", "line"}], "constraints": [{"text", "line"}],
      "alters": [{"text", "at"}], "indexes": [{"name", "def", "unique", "at"}]}}}

`alters` and `indexes` are optional. The reader takes not null, defaults, unique, checks, primary keys and foreign keys from `rest`, `constraints` and `alters`, with brackets and quotes counted. Without the inventory no table is marked built.

## The tooling input

`--tooling` is the project input `tooling`: `{"rows": [{"id", "category", "product", "version"}]}`. A row of category `database` names the engine. prd has no tech stack stage yet, so this input stands in for it.
