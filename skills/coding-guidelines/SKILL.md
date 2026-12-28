---
name: coding-guidelines
description: Write, check or build the coding guidelines of a design after requirements, FMEA, the decision network, data flows, form-function and N². Use for naming conventions, a linting strategy, forbidden patterns, boundary and test rules, counted lint limits and a generated linter config. Each rule CG-n is one obligation that cites the design and names how it is enforced. Produces coding-guidelines-v1 JSON, a markdown table and the linter config.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# Coding guidelines

A guideline is one rule for the code, with `shall` or `shall not`. Each rule cites the design record it comes from and names the tool or the step that enforces it. The skill writes the linter config from the linter rules, so no linter rule is on without a rule ID.

The agent writes one JSON file per run, `coding-guidelines-v1-<stamp>.json`. The script builds the markdown and the linter config from it and checks all three. It never edits an upstream file.

## Inputs

Upstream copies, all read in full:

- `requirements`: NFRs, constants and decisions. A number in a rule comes from a constant.
- `fmea`: failure modes. A guard rule cites the failure mode it prevents.
- `decision-network`: decisions. A stack or pattern rule cites the decision that picked it.
- `data-flows`: flows that cross a boundary. A validation rule cites the flow.
- `form-function`: forms. A rule for one folder cites its form.
- `n2`: interfaces. A contract rule cites the interface.
- `class-model`, `data-schema` and `api-design`, when they exist: their naming rules. A guideline cites them and never restates them.

Project inputs:

- `tooling`: the linter, formatter and test framework, one row each with `id`, `category`, `product` and `version`. prd has no tech stack stage yet. The tooling records of the file cite rows of this input in its place. When a tech stack stage exists, they cite it.
- `rule-catalog`: the rule names of the linter, with `tool` and `rules`. Rule `CG.R3` fails a linter rule whose name is not in it.

Read `references/checks.md` before you write the file. It states each rule and the exact forms the check reads.

## The file

| Key | Holds |
|---|---|
| `tooling` | `TOOL.linter`, `TOOL.formatter` and `TOOL.test_framework`, each with `tool`, `version`, `cites`, and for the linter `config_path` and `base_config` |
| `rules` | `CG-n` records |
| `dispositions` | `CGD-n` records: an NFR or failure mode that gets no rule, with the reason |

Each rule has these fields.

| Field | Holds |
|---|---|
| `id` | `CG-n`. An ID is never reused after it is retired. |
| `area` | `naming`, `structure`, `boundary`, `forbidden`, `testing`, `documentation`, `vcs`, `dependency` or `security` |
| `text` | One obligation with `shall` or `shall not` |
| `cites` | One or more upstream records: `{stage, id}`, `{stage, pointer}`, `{convention}` or `{input, id}` |
| `values` | One entry per number in the text or in the linter options, each with its source and the number |
| `enforcement` | `linter`, `formatter`, `compiler`, `test`, `grep`, or `review` with `why_not_mechanical` |
| `applies_to`, `exceptions` | Path globs, and each exception with its reason |
| `breaks`, `tracking`, `limit`, `initial_limit` | Optional. The breaks the code holds today, `fixed` or `counted`, the current limit, and an optional starting cap for burn-down |

A rule with no project source cites one convention, `CV-n`, from `references/conventions.md`. Conventions with a `Strictness` other than `standard` (`CV-11` through `CV-13`) require mechanical enforcement, zero path exceptions, non-trivial test runners, and monotonic zero-slack burn-down under `CG.R13`. Copy-ready language-neutral templates for `CV-11` through `CV-13` live in `references/rule-templates.json`. A value with no source number stays `null` and is marked `Estimate`. A break count with no source is `null` and marked `Estimate`. Nothing is invented to fill a field.

A linter rule names `tool`, `rule_name`, `config_path` and `level`, and may hold `options`. The level and options go into the generated config as they are.

A rule that is red on its first day hides every later break. So a rule with breaks today is either `fixed` when it starts, or `counted` with a limit at or over today's count. The limit only goes down. The code repo holds the count and lowers the limit.

## Steps

Script paths are relative to this skill folder.

1. Read every upstream copy in full. List the NFRs, the failure modes, the decisions, the boundary flows and the naming rules.
2. Write the tooling records. Each one cites its row of the `tooling` input.
3. Write one rule per obligation. Cite the design record first. Use a convention only when the design holds no record. Take every number from a constant, and record it under `values`.
4. Pick the enforcement. Prefer a linter, formatter, compiler, test or grep rule. Use `review` only when no tool can decide it, and say why.
5. Give every NFR and failure mode that gets no rule a disposition with its reason.
6. Build the markdown and the linter config into a new folder. Read each failure. Fix the JSON, never the outputs, and build into another folder.
7. Run the check with every upstream copy and both inputs. Fix each failing record, then build and check again.

```sh
python3 "<this skill's base directory>/scripts/coding_guidelines.py" build --copy <coding-guidelines-v1-stamp.json> --out-dir <new folder>
python3 "<this skill's base directory>/scripts/coding_guidelines.py" check --copy <copy> --report <report.json> --upstream requirements=<copy> --upstream fmea=<copy> --upstream decision-network=<copy> --upstream data-flows=<copy> --upstream form-function=<copy> --upstream n2=<copy> [--upstream class-model=<copy>] [--upstream data-schema=<copy>] [--upstream api-design=<copy>] --tooling <tooling.json> --rule-catalog <catalog.json>
```

The copy of `check` is a folder that holds the JSON file and the linter config that `build` wrote, or a merged copy from `change`.

Run the scripts with the one Python that has `jsonschema`. Do not use `python3 -I` when `jsonschema` is a user-site install.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/coding_guidelines.py" check --copy <merged copy> --report <report.json> --upstream <stage>=<copy>... --tooling <file> --rule-catalog <file>
python3 "<this skill's base directory>/scripts/coding_guidelines.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

`references/stage-row-proposed.json` holds the stage row, the edges and the merge targets this stage needs in `stages.json`. Lane P adds them. Until then, `apply` refuses a bad record with exit 1, and stops on a good one with exit 2 and `unknown stage coding-guidelines`.

`draw` is not built. It exits 2.

## Outputs

| File | Contents |
|---|---|
| `coding-guidelines-v1-<stamp>.json` | The authored file |
| `coding-guidelines-<stamp>.md` | One table row per tooling record, rule and disposition, and the count of review rules |
| `lint-config-<tool>-<stamp>.json` | The linter config, the rule names with their CG rules, and the config path in the code repo |
| `<report>.json` | The check report, in the stage report schema |

Copy the `config` object of the lint config file to its `config_path` in the code repo. Do not edit it there. Change the rule, then build again.

## Report

- Give the check verdict, then the counts of rules, linter rules, review rules and dispositions.
- List each failing rule with its record IDs and the printed reason.
- List each rule that did not run and the missing input.
- Link the JSON, the markdown, the linter config and the report with absolute paths.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures in `scripts/fixtures/` are made by hand, for a made-up bakery app. `clean/` passes every rule. Each file in `negative/` changes the clean copy and fails one rule:

| Fixture | Fails |
|---|---|
| `unknown-lint-rule.json` | `CG.R3`, a linter rule name that is not in the rule catalog |
| `no-cite.json` | `CG.R2`, a rule with no cite |
| `number-differs.json` | `CG.R5`, a number that differs from its constant |
| `config-extra-rule.json` | `CG.R11`, a config rule that no CG rule names |
| `second-linter.json` | `CG.R8`, a rule for a linter that is not the tooling linter |
