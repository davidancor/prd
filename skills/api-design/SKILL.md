---
name: api-design
description: Build or check traceable API operations and OpenAPI 3.1 exports from the interface matrix, class model and upstream design. Use for request and response schemas, auth, errors, pagination, idempotency and versioning.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.1"
---

# API design

An API design lists the operations of one service: the process of the data flows that opens the database. Each operation states how a caller reaches one class, what it sends, what it gets back and what can fail.

The agent judges the scope, the auth schemes, the errors and the resource word of each class. The script derives every operation from the data flows that enter or leave the service, and checks the result.

## Rules of the file

- Every record has an ID in a field: `API.<n>`, `SC.<n>`, `ERR.<n>`, `AUTH.<n>`, `AC.<n>`, `EX.<n>` and `NA.<n>`.
- Every operation cites, in `trace`, the use cases, data flows, functions, interfaces, class operations and failure modes it came from.
- Every request and response field cites a class attribute or association by ID, or is a transport field with a reason.
- Each operation holds its transport, auth, errors, error schema and idempotency. These are the values the interface matrix leaves empty.
- A value with no source stays empty and is marked Estimate. No decision of most designs picks the transport, so it often stays empty.
- The naming records `paths`, `resource_names`, `errors` and `max_static_depth` keep these keys. `coding-guidelines` reads the names they set.

## Inputs

- The merged copies of `interface-matrix`, `class-model`, `use-cases`, `data-flows`, `decomposition`, `n2`, `fmea`, `requirements` and `decision-network`, each given with `--upstream <stage>=<copy>`.
- The spec. See `references/spec-format.md`.
- The project input `built-handlers`: the built routes, each with its path. Without it no operation is built.
- The project input `tooling`: the framework rows a transport may cite. Plan 3 has this stage read a tech stack stage. No such skill exists, so framework facts come from `tooling`, as `coding-guidelines` does.

Read `references/checks.md` before reading a report.

## Steps

Script paths are relative to this skill folder. Each `<copy>` is the folder `merge.py` writes for that stage, or one JSON file.

1. Write the spec. Name the service process, the people, the auth schemes, the errors with their `when` rules, and one resource word per class.
2. Name each interface of the matrix that no operation serves in `non_api_interfaces`, with its transport and the reason. Give a command line script or a file its `contract`, as `references/spec-format.md` lists.
3. Build into the plans folder. The build writes the JSON, then the OpenAPI file and the markdown from that JSON alone.
4. Check the JSON with both exports and every project input. Read every failing rule. Fix the spec or the upstream stage, never the output files. Build again with a new stamp.

```sh
python3 "<this skill's base directory>/scripts/api_design.py" build --spec <spec.json> --upstream <stage>=<copy>... [--built-handlers <file>] [--tooling <file>] --out-dir <plans> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/api_design.py" check --copy <plans>/api-design-v1-<stamp>.json --report <report.json> --upstream <stage>=<copy>... --openapi <plans>/openapi-<stamp>.json --markdown <plans>/api-design-<stamp>.md [--built-handlers <file>] [--tooling <file>]
python3 "<this skill's base directory>/scripts/api_design.py" export --copy <copy> --out-dir <plans> [--stamp <YYYYMMDDTHHMMSSZ>]
```

When a build step cannot resolve what the spec names, the build writes nothing and prints the rule it serves. It never saves a default.

Run the scripts with `python3`, never with `-I`. The check needs `jsonschema` and exits 2 without it.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/api_design.py" check --copy <merged copy> --report <report.json> --upstream <stage>=<copy>...
python3 "<this skill's base directory>/scripts/api_design.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

- `draw` is not built and exits 2. The OpenAPI file and the markdown are the views of this stage.
- The project inputs of the check are `openapi`, `markdown`, `built-handlers` and `tooling`. A rule whose input is missing does not run, and counts one failure.
- After a change, run `export` on the merged copy. Then set the `openapi` and `markdown` inputs to the new files.
- `apply` writes a delta only for a stage that `skills/change/stages.json` lists. The proposed row is `references/stage-row-proposed.json`. Until the row is in `stages.json`, `apply` validates records and stops with bad input on good ones.

## Outputs

| File | Holds |
|---|---|
| `api-design-v1-<stamp>.json` | The design, `prd.api-design.v1`, with the hash of the spec, of each upstream copy and of each project input. |
| `openapi-<stamp>.json` | The OpenAPI 3.1 document of the design. Each operation, schema and error response carries its prd ID in `x-prd-id`. |
| `api-design-<stamp>.md` | Counts, then one table row per operation, schema, error, auth scheme, non-API interface, adapter call and exclusion. |

## Report

- Give the verdict and the counts of the report.
- List each failing rule with its evidence, and say whether the fix lands in the spec, an upstream stage or the built code.
- Say which rules did not run, and the input each needs.
- Count, for each of the five fields transport, auth, error status codes, error schema and idempotency, the interfaces of the matrix that get a value through an operation that cites them.
- Link the spec, the JSON, both exports and the report with absolute paths.

Rules that need a reader, such as whether a summary says what the call does, are not in this check. `design-review` owns them. `references/checks.md` lists them.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures are a made-up plant nursery: nine upstream copies, a spec, one built route, one tooling row and the design they build. `scripts/fixtures/negative/` holds seven hand-made patches. Each names the rule and the record it must fail.
