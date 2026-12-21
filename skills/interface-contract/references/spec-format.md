# Spec format

The spec is the single JSON file authored for one feature bundle before any builder or held-back test pane starts. `_schema` is `prd.interface-contract-spec.v1`. Keys starting with `_` are notes and are ignored by the builder.

## Two build modes

1. **Standalone mode** (`build --spec <spec.json> --out-dir <dir>`): The spec supplies all four sections directly (`routes`, `schemas`, `grants_and_standins`, `ui_hooks`). Use this mode when a repo has not run the upstream `prd` API design stage.
2. **Upstream-aligned mode** (`build --spec <spec.json> --upstream api-design=<copy> --out-dir <dir>`): The builder reads the `prd.api-design.v1` copy alongside the spec.
   - If a route entry in `routes` gives only `operation_id` (plus optional `query_params`, `success_status`, `error_statuses`, or `existing`), the builder fills `method`, `path`, `success_status`, and `error_statuses` from the matching operation in `api-design`.
   - If the spec also specifies `method` or `path`, the builder verifies that they match `api-design` exactly and exits 2 on any mismatch.
   - If `grants_and_standins.consumed_operations` names an operation ID, the builder verifies that the ID exists in `api-design`.

## Top-level keys

| Key | Required | Holds |
|---|---|---|
| `_schema` | yes | `"prd.interface-contract-spec.v1"` |
| `story_ids` | yes | Non-empty list of Story IDs covered by this bundle (for example `["S1.1"]`). |
| `routes` | yes | List of route objects: `operation_id`, `method`, `path`, `query_params`, `success_status`, `error_statuses`, and optional `"existing": true` when reusing an already-built platform route. A command line script is a route with `"kind": "script"` and `command`, `arguments` (`name`, `required`), `exit_codes` (`code`, `meaning`) and `output` in place of the HTTP fields. A file is a route with `"kind": "file"`, `path` and `schema`. |
| `schemas` | yes | Map from `<operation_id>.request`, `<operation_id>.response.<status>`, or a named payload key to `{strict, required, nullable, properties}`. |
| `grants_and_standins` | yes | Object holding `principals`, optional `consumed_operations`, `standin_endpoints`, and `event_types`. |
| `ui_hooks` | yes | `null` for headless features, one `{page, test_ids, required_labels}` object, or a list of page hook objects when a feature spans multiple pages. |

## Strictness and nullability rules

- Every `*.request` schema must set `"strict": true` or `"strict": false`.
- Every key listed in `required` or `nullable` must appear in `properties`.
- Every key listed in `nullable` must carry `|null` in its string type (for example `"iso8601|null"`) or include `null` in its enum array.
- Every non-existing route in `routes` must have at least one response schema (`<operation_id>.response.<success_status>`) in `schemas`, and every `POST`, `PUT`, or `PATCH` non-existing route must also have `<operation_id>.request` in `schemas`.

## Principals, consumed operations, and stand-ins

- Each entry in `grants_and_standins.principals` holds `{"principal": "<kind>:<name>", "operations": [...], "admission": "<rule>"}`.
- Every operation ID listed in `principals[].operations` must appear either in `routes[].operation_id` or in `grants_and_standins.consumed_operations`.
- Each entry in `grants_and_standins.standin_endpoints` holds:
  `{"name": "...", "method": "POST", "path": "/...", "content_type": "application/json", "request_fields": {...}, "response_fields": {...}}`.
- A stand-in that is a file holds `{"name": "...", "kind": "file", "path": "...", "schema": "..."}`. Its path need not start with `/`.

## UI hooks and blind-test hygiene

- Every value in `ui_hooks.test_ids` must be a plain `data-testid` token matching `^[a-z][a-z0-9-]*$`. Never write CSS selectors, brackets, dots, hashes, combinators, or element paths.
- Never place behavioral assertions, `given_when_then` clauses, or `expected_behavior` descriptions anywhere in the spec or contract. The contract carries wire names only.
