# Check rules

`scripts/interface_contract.py check` runs all eight rules below on an `interface-contract.json` copy and writes a `prd.stage-report.v1` report.

| Rule | Class | Guide row | What it checks | Failure evidence |
|---|---|---|---|---|
| `IC.R1` | `stage` | `IC.R1` | The contract JSON validates against `references/interface-contract.schema.json` through `stage_contract.zod_view`. | JSON pointer and schema error message for each violation. |
| `IC.R2` | `record` | `IC.R2` | Every non-existing HTTP route (`existing != true`, `kind` absent or `http`) has `<operation_id>.response.<success_status>` in `schemas` with non-empty `properties`, and every non-existing `POST`, `PUT`, or `PATCH` route also has `<operation_id>.request` in `schemas` with non-empty `properties`. | `<operation_id>` of each incomplete route. |
| `IC.R3` | `record` | `IC.R3` | Every schema in `schemas` has non-empty `properties`; every key in `required` and `nullable` exists in `properties`; every key in `nullable` includes `\|null` in its type string or `null` in its enum; every `*.request` schema explicitly sets boolean `strict`. | `<schema_key>` of each invalid schema. |
| `IC.R4` | `record` | `IC.R4` | Every operation in `grants_and_standins.principals[].operations` exists in `routes` or `grants_and_standins.consumed_operations`; every `principal` matches `^[a-z][a-z0-9_-]*:[a-z0-9][a-z0-9._-]*$`; every entry in `standin_endpoints` carries `{name, method, path, content_type, request_fields, response_fields}` with valid HTTP method, leading `/`, non-empty `content_type`, and dict field maps, or, with `kind` `file`, a non-empty `path` and `schema`. | `principal:<name>` or `standin:<name>` of each failing entry. |
| `IC.R5` | `record` | `IC.R5` | Every value in `ui_hooks.test_ids` matches `^[a-z][a-z0-9-]*$`, banning CSS combinators, brackets, dots, hashes, and spaces. Every `required_labels` value is a non-empty string. | `<page>#<hook_key>` of each bad UI hook. |
| `IC.R6` | `stage` | `IC.R6` | No banned behavioral assertion keys (`expected_behavior`, `assert`, `assertions`, `given_when_then`, `must_return_when`, `test_case`, `test_cases`, `verification_steps`) or assertion phrasing (`must return when`, `should fail when`, `assert that`, `given ... when ... then`) appear anywhere in the contract. | JSON pointer of each leaked behavioral assertion. |
| `IC.R7` | `stage` | `IC.R7` | When `--upstream api-design=<copy>` is passed, every HTTP route's `operation_id` exists in `api-design`, its `method` and `path` match upstream, every ID in `consumed_operations` exists in `api-design`, and no property type contradicts an upstream field of the same name. When `--upstream api-design` is omitted, reports `not_run` only if `--require-upstream` is set; otherwise passes with empty evidence when standalone. | `<operation_id>` or `<schema_key>.<field>` of each upstream mismatch. |
| `IC.R8` | `stage` | `IC.R8` | When `--markdown <file>` is passed, the exported markdown counts line matches the JSON counts of routes, schemas, principals, stand-in endpoints, event types, and UI hook pages. When `--markdown` is omitted, reports `not_run`. | Count mismatch string or missing input reason. |

## Record vs stage rules

`IC.R2`, `IC.R3`, `IC.R4`, and `IC.R5` use `Report.per_record(...)`. In a standalone check (no `merge-provenance.json`), failing records are counted under `<RULE>.baseline` as `stage` failures, matching every other `prd` stage script. Under `prd:change`, changed record IDs fail the `record` class and block `fold.py`.
