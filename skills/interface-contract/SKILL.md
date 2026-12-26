---
name: interface-contract
description: Build, check, or export a four-section interface-contract.json (routes, schemas, grants_and_standins, ui_hooks) for a feature bundle before blind builder and held-back test panes start. Use to pin exact HTTP routes, request and response field names, strictness and nullability, principal grants, consumed platform operations, stand-in endpoint shapes, event types, plain data-testid tokens, and required UI labels without leaking behavioral assertions. Supports standalone --spec builds and optional --upstream api-design alignment.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Interface contract

An interface contract pins the exact wire names of one feature bundle before any builder pane or held-back test pane starts. Both sides read the same four-section `interface-contract.json`, while behavioral assertions stay strictly out of the file.

The agent writes one spec (`prd.interface-contract-spec.v1`). The script emits `interface-contract.json`, builds a markdown view from that JSON alone, and checks both against eight deterministic rules (`IC.R1` through `IC.R8`).

## Rules of the file

- Keep the contract to four flat sections: `routes`, `schemas`, `grants_and_standins`, and `ui_hooks`, alongside `contract_version: "1"` and `story_ids`.
- Name every request and response property explicitly in `schemas`, declare `required` and `nullable`, and set `strict` on every request schema.
- Mark reused platform operations with `"existing": true` on a route entry or list their IDs in `grants_and_standins.consumed_operations`, so Stories do not duplicate old route definitions just to satisfy `IC.R4`.
- Give every `standin_endpoints` entry the exact shape `{name, method, path, content_type, request_fields, response_fields}`, or `{name, kind: "file", path, schema}` for a file.
- Give a command line script a route with `kind: "script"`, `command`, `arguments`, `exit_codes` and `output`. `IC.R1` fails a script route with no `exit_codes`.
- Keep every `ui_hooks.test_ids` value as a plain token matching `^[a-z][a-z0-9-]*$`. Never write CSS selectors, brackets, dots, hashes, or DOM paths, so builders keep full layout freedom.
- Never put behavioral assertions, `expected_behavior`, or `given_when_then` clauses inside the contract.

## Inputs

- The hand-written feature spec (`--spec <spec.json>`). See `references/spec-format.md`.
- Optional `--upstream api-design=<copy>` (`prd.api-design.v1` folder or JSON file). When supplied, `build` pulls missing route metadata from `api-design` and fails on method, path, or field contradictions, and `check` enforces `IC.R7`.
- `--markdown <file>` for `check`, built by `export` from the contract JSON.

Read `references/checks.md` before reading a check report.

## Steps

Script paths are relative to this skill folder.

1. Write the feature spec in your project repo (never inside the `prd` plugin repo).
2. Build `interface-contract.json` and its markdown view into a new or clean output path. The script refuses to overwrite existing files.
3. Run `check` with `--markdown` (and `--upstream api-design=<copy>` when an API design exists). Fix any failing rule in the spec, never in the generated output, and rebuild with a new stamp.

```sh
python3 "<this skill's base directory>/scripts/interface_contract.py" build --spec <spec.json> [--upstream api-design=<copy>] --out-dir <folder> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/interface_contract.py" export --copy <interface-contract.json> --out-dir <folder> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/interface_contract.py" check --copy <interface-contract.json> --report <report.json> --markdown <markdown.md> [--upstream api-design=<copy>]
python3 "<this skill's base directory>/scripts/interface_contract.py" import-bundle --bundle <bundle.zip-or-folder> --report <bundle-report.json>
```

Run every script with `python3`, without `-I`. It needs `jsonschema`.

## Imported module-7c contracts and bundles

Locally authored specs keep native `contract_version: "1"` without `_schema`. Exported design bundles that carry `_schema: "module-7c.interface-contract.v1"` and `contract_version: "2"` are checked read-only against their versioned route-to-operation bijection, bodyless HTTP 204 semantics, authentication grants, event declarations, and bidirectional OpenAPI 3.1 alignment (`--upstream openapi=<openapi.json>`). Legacy `contract_version: "1"` exports fail verification unless `--allow-legacy-inspection` is set for read-only inspection. `import-bundle` verifies archive path safety and `manifest.json` digests offline, reporting `format_validity`, `cross_file_agreement`, and `outstanding_evidence` separately without executing any imported command string.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`:

```sh
python3 "<this skill's base directory>/scripts/interface_contract.py" check --copy <merged copy> --report <report.json> [--upstream api-design=<copy>] --markdown <markdown.md>
python3 "<this skill's base directory>/scripts/interface_contract.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

- `draw` is not built and exits 2. The markdown view is the human-readable view of this stage.
- This stage is registered in `skills/change/stages.json` (with `references/stage-row-proposed.json` kept as its stage row reference).

## Outputs

| File | Contents |
|---|---|
| `interface-contract-<stamp>.json` | The four-section wire contract (`contract_version: "1"`) |
| `interface-contract-<stamp>.md` | Counts line and section tables built from the JSON alone |
| `<report>.json` | The check report (`prd.stage-report.v1`) |

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

All fixtures in `scripts/fixtures/` use a synthetic ticketing domain (`clean/` passes all eight rules; each file in `negative/` breaks one rule). A dedicated test scans the skill directory to ensure zero private project or client strings enter the plugin.
