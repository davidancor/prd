# Class model checks

`class_model.py check --copy <copy>` runs every rule below on the class model of a merged copy. It reads the model and the five upstream copies. It never reads the spec.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every rule passed. |
| 1 | At least one rule failed, or did not run. The report is written. |
| 2 | Bad input: a missing upstream copy, a copy with no `class-model-v1*.json` file, an unreadable flag file, a report that exists, or no `jsonschema` module. No report is written. |

## Classes of rules

- A `record` rule judges one class, association, enum, value object, word or naming rule. Its evidence names the record, and an attribute or operation names its class.
- An item of a record that `merge-provenance.json` lists in `change_records` fails `<rule>`. Every other item counts under `<rule>.baseline`, a stage rule.
- A `stage` rule judges the whole model. Its evidence is a flow, a record name, a function or an ID.
- A rule that lacks its input is `not_run`. It counts one failure and never passes.
- A rule that cannot read a malformed record fails itself. The other rules still run.
- The `guide_row` of each rule is its rule ID.

## Rules

| Rule | Class | Passes when |
|---|---|---|
| `CM.S1` | record | Each class, association, enum, value object, word and naming rule meets `class-model.schema.json`, read through `zod_view`. |
| `CM.S1.root` | stage | The model meets the schema outside those records. |
| `CM.R1` | record | Every record cites an upstream ID in a cite field. A class cites a record, use case or flow. An attribute cites a flow or a built column. An operation cites a function. An association cites a flow field, a built column or a use case. An enum or a value object cites a flow or a built column. A word cites a use case or a flow. A naming rule cites a flow, a use case or a built column, or is marked Estimate with no cite. A naming rule marked Estimate holds no cite. A `source` text is not a cite. |
| `CM.R2` | record | Each cited flow exists in the data flows. A cite of the form `DE.04#booking_ref` names a field of that flow. |
| `CM.R3` | record | Each cited use case exists in the use-cases copy, matched by its number. `not_run` when the copy names no use case. |
| `CM.R4` | record | Each class cites at least one use case. |
| `CM.R5` | record | Each class holds at least one data flow record. |
| `CM.R6` | record | Each writer flow a class takes writes one of its records, and each reader flow reads one. |
| `CM.R7` | stage | Every writer and reader flow of a record is taken by a class that holds the record. |
| `CM.R8` | stage | Every record the data flows name belongs to a class: each name in `writes`, in `reads` and in a `ref<...>` field type. A ref name may instead map to a class in `ref_classes`. |
| `CM.R9` | record | A class that holds records has a writer flow. A `reference` class needs none. |
| `CM.R10` | record | A class that holds records has a reader flow. |
| `CM.R11` | record | Both ends of an association are classes, and both multiplicities parse as `*`, `n` or `n..m`. |
| `CM.R12` | record | No association is the inverse of an earlier one, unless one of the two gives a `distinct_reason`. |
| `CM.R13` | record | Every enum is used by an attribute and has values, and every `Enum:` type names an enum of the model. |
| `CM.R14` | record | Each operation cites a function that exists in the decomposition or the FFBD. |
| `CM.R15` | record | Each function has one operation, on one owner class. The operation writes at least one flow, and each flow it writes is taken by its class and held by its function. |
| `CM.R16` | stage | Every decomposition function that writes a record has an operation. |
| `CM.R17` | record | Every writer flow of a class belongs to a decomposition function. |
| `CM.R18` | record | Each operation cites a use case behavior that exists, and has a precondition and a postcondition. A condition marked Estimate holds no value. |
| `CM.R19` | record | Each attribute type is in the model's `domain_types`, or is `Enum:<id>` or `VO:<name>`. `not_run` when the model lists no domain types. |
| `CM.R20` | record | No attribute type is an SQL column type: an SQL type name in lower or upper case, or one with a size or an array suffix. `Text`, `Integer` and `Date` pass. `text`, `TIMESTAMPTZ`, `varchar(255)` and `text[]` fail. |
| `CM.R21` | stage | Every class, attribute, operation, association, enum, value object, word and naming rule ID is used once. |
| `CM.R22` | record | No two classes share a definition or a name, no word repeats or names a class, and no class has two operations of one name. |
| `CM.R23` | stage | No rule text sits on more than two attributes. |
| `CM.R24` | record | An attribute marked as personal data has a flow that says so, when flows carry it. An empty `pii_class` is marked Estimate, and a field marked Estimate is empty. |
| `CM.R25` | stage | Each flow that writes personal data reaches a class with a personal-data attribute: a class that takes it, the class of one of its `ref<...>` fields, or the other end of an association that cites it. |
| `CM.R26` | record | Each class is the end of an association or takes a flow. |
| `CM.R27` | record | Each value object has fields and no `open` note. |
| `CM.R28` | record | Each built table and column a record cites is in the built inventory, and a class marked built names a built table. `not_run` when the model cites built code and no `--built-inventory` is given. |
| `CM.R29` | record | No class has more content shapes behind its kind than `KIND_SHAPE_LIMIT`, which is 9. |
| `CM.R30` | record | The operations of a class write attribute sets that join up. The rule applies only to a class with two or more operations where every attribute cites a flow. An attribute belongs to an operation when one of its flows is a flow the operation writes. |
| `CM.R31` | record | No `Text` attribute names a fixed set. A set is fixed when the model holds the enum `EN.<attribute>` or `EN.<class>_<attribute>`, or when the built column of the attribute holds a `check (x in (...))` list. The evidence names the enum or the values. |
| `CM.R32` | stage | The markdown given with `--markdown` holds each class, attribute, operation and association ID as often as the JSON does, as the first cell of a table row. `not_run` without the flag. |
| `CM.R33` | stage | The drawing given with `--drawing` holds each of those IDs as often as the JSON does, in its class nodes, members and edge labels, and its `source_sha256` is the copy hash. `not_run` without the flag. |

## The limit of CM.R29

A `kind` that selects content shapes is a type switch: each new kind adds a shape to the same class. `KIND_SHAPE_LIMIT` is 9. It is the upper bound prd sets for the parts one parent holds, the subsystems of one N2 chart in `N2.R49`. No ruling sets a limit for classes, so the value is an Estimate. The rule counts the entries of `content_kinds`, one per writer flow payload.

## What build refuses

`build` writes nothing when a step cannot resolve what the spec names. It prints the rule the step serves.

| Rule | The step refused |
|---|---|
| `CM.S1` | The spec has another `_schema`, or the model breaks the stage schema. |
| `CM.R6` | A class takes a writer or reader flow that does not write or read the record. |
| `CM.R11` | A `ref<...>` field has no single class: several classes hold the record whole, or only part takes. `ref_classes` settles it. |
| `CM.R13` | A derived enum names a class with no content kinds, or a shared enum names no owner. |
| `CM.R14` | `operations` names a function the decomposition lacks. |
| `CM.R15` | `operations` names an owner that is no class, or that takes none of the function's flows. |
| `CM.R28` | The spec cites built code and no inventory is given, or the inventory lacks the table or column. |
| `CM.R32` | The markdown built from the JSON lost an ID. |

Every other rule is judged by `check`, so a model with gaps is written and its check fails.

## apply

`apply` knows these record kinds. A retire record and an `EFF.class-model.<CR>` record get the shape check only.

| ID | Checked against |
|---|---|
| `CL.<n>` | The class schema, then `CM.R1`, `CM.R20`, `CM.R29` and `CM.R30`. |
| `AS.<n>` | The association schema, then `CM.R1` and the multiplicities of `CM.R11`. |
| `EN.<name>` | The enum schema, then `CM.R1`. |
| `VO.<n>` | The value object schema, then `CM.R1` and `CM.R27`. |
| `WD.<n>` | The word schema, then `CM.R1`. |
| `NR.<n>` | The naming rule schema, then `CM.R1`. |

The other rules read other records or the upstream copies. Run `check` on the merged copy right after `apply`.

## Rules that need a reader

These come from the same sources as the rules above, and no script can judge them. `prd:design-review` owns them.

- The class name says what the class holds.
- The operation name says what it does to its class. `CM.R15` checks only that one class owns the function.
- A new class name was searched for in the code, the project words and the decision register first.
- One word stands for one concept across attribute names, such as the names for who did a thing.
- An attribute does not repeat the class word.
- A unit of money or time is in the name or the type.
- A time of day is not typed as a date.
- A fixed set typed as text when the model holds no enum and the built code holds no check list.
- A class mixes fields that serve one kind each.
- A decision is held outside the class that owns decisions.
