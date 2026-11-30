# Sources

The `guide_row` of each rule in a report is the rule ID. The line each rule came from stays in the private files of the maintainer.

## Local copies

| Copy | sha256 |
|---|---|
| `api-design.schema.json` | `3263195335e098b3c4e1581c5b24e22996a976d8357e650ff75c38b6c35f6c3e` |
| `oas-3.1-schema-2022-10-07.json` | `da01ba28852cac0de53893797cb8d1942bc3b05084f526dcc216717dec314ed0` |

`api-design.schema.json` is new to prd. The operation schema includes a path, method, operation ID, auth, tags and optional use case IDs. This stage adds data flow, interface, function and class attribute traces. The check reads it through `stage_contract.zod_view`, so unknown keys pass.

`oas-3.1-schema-2022-10-07.json` is the OpenAPI 3.1 schema of the OpenAPI Initiative, fetched on 2026-11-18 from `https://spec.openapis.org/oas/3.1/schema/2022-10-07`. It is published under the Apache License 2.0. The bytes are unchanged. `api_design.py` pins the hash above and refuses to run the check on another copy. To upgrade it, fetch the new date, compare the two, change `OAS_SHA256` and rerun the tests.

## The earlier generator

The earlier API generator is the source of the defects these rules fail. It is read for field layout and rule text only. Its endpoints:

- answer with an empty response body on every endpoint,
- carry a filler request body with no field,
- cite a use case on half the endpoints and no flow, interface or function on any,
- declare a 403 and never return it,
- page no collection,
- answer 200 for every method,
- let two read routes match one URL.

`API.R14`, `API.R13`, `API.R1` to `API.R3`, `API.R19`, `API.R37`, `API.R21`, `API.R15` and `API.R11` fail each one.

## What this stage replaces

An earlier API design was built by hand from one spec and one build script. This stage keeps its spec keys and its derivation. Its 21 checks become `API.R1` to `API.R30`, and two of them fold into `API.R36` and `API.R40`. The code is new. It holds no fixed path. Every input comes from a flag. The record hashes use `stage_contract.canonical`, never file bytes.

## Stages this stage reads

- `prd:interface-matrix` and `prd:class-model`, both proposed stages. The design cites their records by ID.
- `use-cases`, `data-flows`, `decomposition`, `n2`, `fmea`, `requirements` and `decision-network`.
- Plan 3 also lists `prd:tech-stack`. No such skill exists. Framework facts come from the project input `tooling`, as `prd:coding-guidelines` does.

## The order of this stage and the interface matrix

The interface matrix now builds with no API input. It leaves transport, auth, error codes, the error schema and idempotency empty and marked Estimate. Those values live here. Each operation holds them and cites the interface it serves. This stage never edits the interface matrix file.
