# Coding guidelines checks

`check --copy <copy> --report <report.json>` runs every rule below on a merged copy. The copy holds one `coding-guidelines-v1-<stamp>.json` and, when the file has linter rules, one `lint-config-<tool>-<stamp>.json`.

Exit codes are 0 for pass, 1 for any failing rule, and 2 for bad input. Bad input is a missing required upstream copy, a copy with no authored file, an input file that cannot be read, a report that already exists, or a missing `jsonschema` module. No report is written on bad input.

The `guide_row` of each entry is the rule ID, such as `CG.R5`. The trace of each rule stays in the private files of the maintainer.

## Inputs

| Flag | Required | Read by |
|---|---|---|
| `--upstream requirements=<copy>` | yes | R1, R5 constants, R6 NFRs |
| `--upstream fmea=<copy>` | yes | R1, R6 failure modes |
| `--upstream decision-network=<copy>`, `data-flows`, `form-function`, `n2` | yes | R1 |
| `--upstream class-model=<copy>`, `data-schema`, `api-design` | no | R1, R5 pointer values, R12 |
| `--tooling <file>` | no | R1 input cites, R8 |
| `--rule-catalog <file>` | no | R3 |

A project input file is a JSON object. `tooling` holds `rows`, each with `id`, `category`, `product` and `version`. `rule-catalog` holds `tool` and `rules`, a list of rule names.

## Record and stage rules

Records are the elements of `tooling`, `rules` and `dispositions`. A record rule reports two entries, as `Report.per_record` writes them. `<ID>` judges the records of the open change, which `merge-provenance.json` lists. `<ID>.baseline` counts every other failing record. Its evidence is record IDs. `check` prints one line per failing record with the reason, such as `CG.R5 CG-3: max_complexity: 15 differs from 12 at the source`.

| Rule | Class | Passes when |
|---|---|---|
| `CG.S1` | record | The file validates against `coding-guidelines.schema.json` through `stage_contract.zod_view`. An error inside a record is named by its ID. An error outside the records is named by its JSON pointer and counts under `.baseline`. |
| `CG.R1` | record | Every cite resolves. A stage cite names one of the nine upstream stages. Its `id` is a record ID of that copy, and its `pointer` resolves in a file of that copy. With both, the element at the pointer holds that `id`, or the last pointer part is the ID. A convention cite names a `CV-n` of `conventions.md`. An input cite names a row of the project input. |
| `CG.R2` | record | Each record has one cite or more. Each rule has an enforcement. |
| `CG.R3` | record | The `rule_name` of each linter rule of the tooling linter is in the rule catalog. |
| `CG.R4` | record | A grep pattern compiles as a Python regex, matches its `positive_fixture` and misses its `negative_fixture`. |
| `CG.R5` | record | Each number in the text and in the linter options is a `value` of the rule. Each value equals the number at its source. No two rules give one source two values. |
| `CG.R6` | stage | Each NFR of the requirements copy and each failure mode of the FMEA copy is cited by a rule, or by a disposition with a reason. Evidence is the uncovered IDs. |
| `CG.R7` | record | Record IDs are unique in the file. No ID that a folded change retired is added again. The second part reads `applied` in `merge-provenance.json`. |
| `CG.R8` | record | A linter or formatter rule names the tool of `TOOL.linter` or `TOOL.formatter`. A tooling record names the product and category of the input row it cites. |
| `CG.R9` | stage | Always passes. `check` prints the count and share of review rules, such as `CG.R9 review rules: 2 of 13, 15 percent`. The markdown export holds the same line. |
| `CG.R10` | record | A counted rule has a `limit`, a measured `breaks.count`, and a count at or under the limit. |
| `CG.R11` | stage | The lint config in the copy holds exactly the linter rules of the file. Evidence is text, one item per difference. |
| `CG.R12` | record | No rule text restates a name that an upstream naming rule sets. The rule cites the naming rule instead. |
| `CG.R13` | record | Every rule citing a non-`standard` `Strictness` convention in `conventions.md` uses mechanical enforcement (`linter`, `compiler`, `test`, or `grep`), carries zero `exceptions`, uses a non-trivial test runner with `expect_exit: 0` when `kind` is `test`, and for `mechanical-burndown` conventions holds zero-slack measured counts that never rise across baseline rules or `initial_limit`. |

## Rules that could not run

A rule that lacks an input is reported with `Report.not_run`. It is a failing `stage` entry marked `not_run`, so `fold.py` counts it and leaves it out of the before and after comparison.

| Entry | When | Evidence |
|---|---|---|
| `CG.R1.<stage>` | An optional copy is absent, and a rule cites it or reads a value from it | `no --upstream <stage>=<copy>, cited by <IDs>` |
| `CG.R1.tooling` | `--tooling` is absent, and a record cites it | `no --tooling input, cited by <IDs>` |
| `CG.R3.baseline` | `--rule-catalog` is absent, or the catalog is for another tool | `no --rule-catalog input`, or the two tool names |
| `CG.R12.<stage>` | An optional copy is absent | `no --upstream <stage>=<copy>, so the names it sets are not read` |
| `CG.R12.<stage>` | An optional copy is given and holds none of the naming fields below | `the <stage> copy holds none of its naming fields: <fields>` |

R1 still judges the cites to the copies that are given. R5 skips a value whose copy is absent.

## Numbers, rule CG.R5

A number is a run of digits, with an optional comma group such as `2,000` and an optional decimal part. Text in backticks is code and holds no number. A digit that touches a letter, a dot, a hyphen or a slash before it, or a letter, hyphen or slash after it, is part of a name. So `ERR.01`, `Q-5`, `CG-12`, `/v2/`, `md5`, `p95` and `UTF-8` hold no number.

A value entry names its source in one of three forms.

- `stage` and `id`, with an optional `key`. For `requirements`, the ID is the `id` or the `name` of a constant in `constants-*.json`. For another stage, it is an element with that `id`. A value that is a JSON string of an object is parsed, and `key` picks one member.
- `stage` and `pointer`. The pointer must resolve in exactly one file of the copy.
- `value: null` with `basis: "Estimate"`. The source holds no number yet. The text then states no number for it.

A source value that is not a number, such as `unresolved`, fails a value that states one.

## The lint config, rule CG.R11

The config is built from the file, never written by hand. `build` writes it, and the stage artifact list holds it, so the merged copy carries it. The tool's own config file cannot hold a rule ID, so the export wraps it:

| Field | Holds |
|---|---|
| `_schema` | `prd.lint-config.v1` |
| `tool`, `config_path` | The tooling linter and where its config goes in the code repo |
| `rule_ids` | Each linter rule name, with the CG rules that set it |
| `config` | The tool's config, to copy to `config_path` as it is |

R11 builds the expected config from the rules of the copy and parses the config in the copy. It fails each of these:

- The file has linter rules and the copy has no config, or the copy has two configs for the tool.
- The recommended set is not off, the linter is not on, or a group turns its recommended set on.
- A rule is on in the config, and no CG rule of the file names it.
- A linter rule of the file is not on in the config.
- `rule_ids` names other CG rules than the ones that set the rule.
- The setting or the file scope of a rule differs from the built one.
- Anything else in the config differs from the built config.

Two CG rules may set one linter rule when their level, options, `applies_to` and exceptions are equal. They share one entry, and `rule_ids` lists both. When they differ, the build is refused and R11 fails.

The only writer is for `biome`. A rule with `applies_to` of `**` goes in the top rules. Any other `applies_to` becomes an override with those `includes`. Each exception becomes a later override that turns the rule `off`. Another tool is refused with `no config writer for <tool>`.

## Names, rule CG.R12

A name of a text is one of these:

- the content of a code span in backticks,
- a path that starts with a slash, with a trailing dot left off,
- a word of letters, digits and underscores that holds an underscore, such as `_cents` or `vendor_id`.

The names of case styles are not names: `snake_case`, `camelCase`, `PascalCase`, `CONSTANT_CASE`, `kebab-case`.

The names an upstream copy sets come from these fields. They are the fields the hand specs of the class model, the data schema and the API design use.

| Copy | Fields | Names |
|---|---|---|
| `class-model` | `naming_rules`, a list of strings or of objects with `rule` or `text` | The names of each text |
| `data-schema` | `standard_rules[].rule`, `money_minor_suffix`, `fk_alias` | The names of each rule text, the suffix, each column of the alias map |
| `api-design` | `paths`, `resource_names`, `errors[].code` | The literal start of each path pattern, each resource name, each error code |

A copy that holds none of the fields of its row gives no names, so R12 reports `CG.R12.<stage>` as not run. A copy that holds some of them is read for those.

A rule fails when one of its names equals an upstream name. A path fails when it equals an upstream path start or begins with it and a slash. A plain word such as `suppliers` is not a name, so it passes. The same word in backticks fails.

The check compares names only. It does not judge whether a rule repeats a naming rule in other words. That stays with the reader.

## Strict conventions, rule CG.R13

`conventions.md` carries a `Strictness` column. Rows marked `standard` (`CV-1` through `CV-10`) carry no extra restriction beyond the earlier rules. Rows marked with any other value are read dynamically by `CG.R13` in both `check` and `apply`:

- `mechanical-zero-waiver` (`CV-11`, `CV-13`): `enforcement.kind` must be `linter`, `compiler`, `test`, or `grep` (never `review` or `formatter`), and `exceptions` must be `[]`. When `kind` is `test`, `expect_exit` must be `0` and `command` must invoke a real test runner rather than an empty command or a standalone no-op (`true`, `/usr/bin/true`, `:`, `echo`, `printf`, `exit`, `noop`).
- `mechanical-burndown` (`CV-12`): enforces everything in `mechanical-zero-waiver`, requires measured `breaks.count >= 0`, requires `tracking: "fixed"` with `breaks.count == 0` and no `limit > 0`, or `tracking: "counted"` with `breaks.count >= 1`, `limit == breaks.count`, and `limit <= initial_limit` when `initial_limit` is set.
- Monotonicity across changes: `check` replays baseline `coding-guidelines-v1-*.json` plus folded deltas from `merge-provenance.json` before the open change, and `apply` loads the baseline copy from `--manifest`. Any `fixed -> counted` regression, any rise in `limit` or `breaks.count`, or any rise in `initial_limit` fails `CG.R13`.

Copy-ready, language-neutral rule templates for `CV-11` through `CV-13` live in `references/rule-templates.json`.

## apply

`apply` checks each record's shape and its schema, and then the rules that read no other stage: R2, R4, R10 and R13 (including baseline burn-down monotonicity when `--manifest` is supplied). A record that `apply` accepts can still fail a record rule that reads another stage, so run `check` on the merged copy next.

| ID | Lands in | Checked against |
|---|---|---|
| `CG-<n>` | `/rules` | `definitions/rule`, then R2, R4, R10 and R13 |
| `CGD-<n>` | `/dispositions` | `definitions/disposition`, then R2 |
| `TOOL.linter`, `TOOL.formatter`, `TOOL.test_framework` | `/tooling` | `definitions/tool`, then R2 |
| `EFF.coding-guidelines.<CR>` | `stage-effects.json` | The shape only |

`stage-row-proposed.json` holds these targets. Until lane P adds the stage row to `stages.json`, `apply` refuses a bad record with exit 1 and stops on a good one with exit 2, `unknown stage coding-guidelines`.

## build

`build --copy <file or copy> --out-dir <dir> [--stamp <stamp>]` writes `coding-guidelines-<stamp>.md` and `lint-config-<tool>-<stamp>.json`. It refuses with exit 1 and writes nothing when the file breaks the schema, a rule names another linter, or two rules set one linter rule differently. It reads each export back before it writes: one markdown row per record in file order, each rule row with its text, the review line, and a config that turns on exactly the rules of `rule_ids`. It never overwrites a file.

## draw

Not built. `draw` exits 2 with `coding_guidelines.py draw is not built`.
