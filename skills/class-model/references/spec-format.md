# Spec format

The agent writes one spec, `prd.class-model-spec.v1`. It holds the judgment calls of the class model. `build` adds everything the upstream copies already say, so the spec never repeats a flow field, a function name or a use case condition.

The spec stands in for the CRC cards of the stage plan. No CRC card skill exists yet. When it exists, its cards feed `classes` and `operations`.

The shop fixture `scripts/fixtures/shop/class-model-spec-shop.json` is a full example.

## Top level

| Field | Required | Holds |
|---|---|---|
| `_schema` | yes | `prd.class-model-spec.v1` |
| `requested_by` | no | Who asked for the model, in their words. |
| `domain_types` | yes | The domain types attributes may use, such as `Text`, `Money`, `Timestamp`. Never SQL types. |
| `classes` | yes | One entry per class, below. |
| `operations` | yes | Map from decomposition function ID to `{owner, name}`, below. |
| `associations` | no | Associations no `ref<...>` field gives, below. |
| `enums` | no | Fixed sets, below. |
| `value_objects` | no | Named small classes with fields, below. |
| `vocabulary` | no | Words with one meaning, below. |
| `naming_rules` | no | The naming rules of the model, below. Without it the model holds none. |
| `reads_takes` | no | Map from record to `{class ID: "all" or [reader flow IDs]}`. Without it each class that holds a record takes every reader flow of it. |
| `content_kind_by_flow` | no | Map from flow ID to a kind name. Without it the kind is the payload name in snake case. |
| `ref_classes` | no | Map from a `ref<name>` that is not a record to the class it points at. |
| `role_names` | no | Map from a ref field name to its role name. |
| `optional_refs` | no | List of `{from, to}` class pairs whose ref is optional. |
| `self_ref_roles` | no | Map from a class ID to the role of its reference to itself. Without it a self reference makes no association. |
| `ref_skip_classes` | no | Class IDs whose ref fields make no association. |

## A class

| Field | Required | Holds |
|---|---|---|
| `id` | yes | `CL.<n>`. Never renumber an ID. |
| `name`, `definition` | yes | The class name and one definition. |
| `name_source` | yes | Where the name comes from: a record, a built table or a project word. |
| `kind` | yes | `entity`, `event` or `reference`. |
| `identity`, `lifecycle` | yes | How one instance is told apart, and how it is created and ends. |
| `records` | yes | The data flow records the class holds. |
| `takes` | no | Map from record to the writer flows this class takes, when several classes split one record. |
| `takes_except` | no | Map from record to the writer flows this class leaves out. |
| `built` | no | Built tables of the class. They need the built inventory. |
| `attrs` | yes | The attributes, below. |
| `content_from_payloads` | no | `true` when each writer flow payload is one content shape behind a kind. |
| `design_gap` | no | A known gap, in words. |

## An attribute

| Field | Required | Holds |
|---|---|---|
| `n` | yes | The name. `build` finds the writer flows whose payload holds this name or an alias. |
| `t` | yes | A domain type of `domain_types`, `Enum:<id>` or `VO:<name>`. |
| `req`, `mult` | no | Required, and a multiplicity. Without `mult` a required attribute is `1` and any other is `0..1`. |
| `alias` | no | Other payload field names of the same attribute. |
| `built` | no | The built column, `table.column`. It needs the built inventory. |
| `pii` | no | `none`, `indirect`, `direct` or `sensitive`. Without it `build` takes the highest class of the carrying flows. With no flow either, it stays empty and is marked Estimate. |
| `derived`, `rule`, `source` | no | A derived flag, one rule, and a named source in words. A `source` is not a cite. |

## An operation

`operations` maps a decomposition function ID to `{owner, name}`. The owner is the one class that holds the operation. Name the operation for its effect on that class. `build` gives the owner one operation with the flows of the function that the owner takes. Every other class the function writes is listed under `other_classes`.

The precondition and the postcondition come from the first use case behavior, in use case order, that has both. When none has both, they come from the first that has one. A condition with no source stays empty and is marked Estimate.

## Associations, enums, value objects and words

- An association has `from`, `to`, `from_mult`, `to_mult`, `kind` and `roles`. Its cites are `flows` such as `DE.04#booking_ref`, `built_columns` and `use_cases`. `distinct_reason` says why a pair linked both ways is not one association twice.
- `build` adds one association for each `ref<...>` field of a writer flow, unless a spec association already links the two classes.
- An enum has `id` `EN.<name>` and `values`. `values: "derived"` with `derived_from: <class ID>` takes the content kinds of that class. Cites are `flows` and `built_column`. A shared enum names its `owner`.
- A value object has `name`, `owner`, `fields`, `flows`, `built_column`, `open` and `rule`. `build` adds one value object for each content kind, and an open one for a `VO:` type the spec does not describe.
- A word has `id` `WD.<n>`, `word`, `meaning`, `rejected_meanings`, `basis`, `use_cases` and `flows`. A word must not be a class name.
- A naming rule is a string, or an object with `id` `NR.<n>`, `rule`, and the cites `flows`, `use_cases` and `built_columns`, plus `source` in words. `build` copies each rule as written and gives a string the ID `NR.<n>` by its place. A rule with no cite is marked Estimate, `estimate: ["cite"]`. `build` adds no rule the spec does not hold. Other stages cite a rule by its place under `/naming_rules`.

## The built inventory

`--built-inventory` is the project input `built-inventory`, a JSON file of the built code:

    {"head": "<commit>", "tables": {"<table>": {"columns": [{"name": "...", "rest": "..."}], "constraints": [{"text": "..."}]}}}

The checks read table names, column names, and `check (<column> in (...))` lists in `rest` or in `constraints`. Without the inventory no class is marked built.
