# API design checks

`api_design.py check --copy <copy>` runs every rule below on the API design of a merged copy. It reads the design, the nine upstream copies and the project inputs. It never reads the spec.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every rule passed. |
| 1 | At least one rule failed, or did not run. The report is written. |
| 2 | Bad input: a missing upstream copy, a copy with no `api-design-v1*.json` file, an unreadable flag file, a built-handlers route with no path, a report that exists, a changed OpenAPI schema copy, or no `jsonschema` module. No report is written. |

## Inputs

| Flag | Needed | Rules that read it |
|---|---|---|
| `--upstream <stage>=<copy>` for the nine stages | yes | every rule that cites upstream |
| `--openapi <file>` | no | `API.R23`, `API.R24`, `API.R42` |
| `--markdown <file>` | no | `API.R41` |
| `--built-handlers <file>` | when an operation is built | `API.R30` |
| `--tooling <file>` | when a record cites tooling | `API.R44` |

A rule whose input is missing is `not_run`. It counts one failure and never passes.

## Classes of rules

- A `record` rule judges one operation, schema, error, auth scheme, adapter call, exclusion or non-API record. Its evidence starts with the record ID. A record with no ID is named by its place, such as `exclusions/1`.
- An item of a record that `merge-provenance.json` lists in `change_records` fails `<rule>`. Every other item counts under `<rule>.baseline`, a stage rule.
- A `stage` rule judges the whole design. Its evidence is a use case, a flow, a class, an interface, a word or a line of an export.
- A rule that cannot read a record fails that record. A request or response body in a shape this stage does not hold cannot be read. The other rules still run.
- The `guide_row` of each rule is its rule ID.

## Rules

`R1` to `R30` split the checks of an earlier API design built by hand into one predicate each. A gap of that build is a failing rule here. `R31` to `R45` are new. A rule that a missing root key blocks is `not_run`, and `API.S1.root` names the key.

| Rule | Class | Passes when |
|---|---|---|
| `API.S1` | record | Each operation, schema, error, auth scheme, adapter call, exclusion and non-API record meets `api-design.schema.json`, read through `zod_view`. |
| `API.S1.root` | stage | The design meets the schema outside those records, including `paths`, `resource_names` and `max_static_depth`. |
| `API.R1` | record | Each operation cites at least one use case in `trace.use_cases`. |
| `API.R2` | record | Each operation cites at least one data flow in `trace.flows`. |
| `API.R3` | record | An operation that carries a flow from or to a process other than the service cites an internal interface, `IF-<n>`. |
| `API.R4` | stage | Each use case that a request or read flow of the service cites has an operation. `not_run` when the file holds no `people` list or service process, or the use-cases copy names no use case. |
| `API.R5` | stage | Each use case is cited by a data flow. `not_run` when the use-cases copy names no use case. |
| `API.R6` | stage | Each data flow maps to an operation, an adapter call or an exclusion. |
| `API.R7` | record | No exclusion holds a request or read flow of the service. `not_run` when the file holds no `people` list or service process. |
| `API.R8` | record | Each `operation_id` is camelCase: a lower case letter, then letters and digits. |
| `API.R9` | stage | Each `operation_id` is used once. |
| `API.R10` | stage | Each method and path, with every parameter made alike, is used once. |
| `API.R11` | stage | No two paths of one method match one URL. A static segment and a parameter at one place match. |
| `API.R12` | record | The `{name}` parameters of the path equal the declared path parameters, and each has a type. |
| `API.R13` | record | A POST, PUT or PATCH has a request with at least one field. |
| `API.R14` | record | Each response names a schema with at least one field, or holds fields, or is a 204 with a reason. |
| `API.R15` | record | A success status follows the method: GET 200, POST 200 or 201, PUT and PATCH 200, DELETE 204. |
| `API.R16` | record | A create answers 201. |
| `API.R17` | record | Each error the operation returns is in the `errors` list. |
| `API.R18` | record | An operation with an auth scheme returns an error of status 401. |
| `API.R19` | record | An operation with an auth scheme returns an error of status 403. |
| `API.R20` | record | An operation names auth schemes that `auth_schemes` holds, or names none and gives `auth_reason`. |
| `API.R21` | record | A collection read states its pagination: a cursor with its parameters, or `bounded` with a reason. A collection read is a GET with a list answer or no path parameter. |
| `API.R22` | record | The static segments of the path after the base path are at or under `max_static_depth`. `not_run` when the file holds no such number. |
| `API.R23` | stage | The OpenAPI file given with `--openapi` validates against the pinned OpenAPI 3.1 schema with `jsonschema`. |
| `API.R24` | stage | The OpenAPI file holds each method and path, each schema name and each error code of the JSON, as often as the JSON does. |
| `API.R25` | record | The resource of an operation is a class of the class model that holds a record or a built table. |
| `API.R26` | stage | Each class that writes or reads a request or read flow of the service is reached by an operation that carries one of those flows. `not_run` when the file holds no `people` list or service process. |
| `API.R27` | record | A GET for a process other than the service returns no field whose attribute holds direct or sensitive personal data. |
| `API.R28` | record | No flow of an operation to a process other than the service is marked direct or sensitive personal data. |
| `API.R29` | record | A GET carries no flow that writes a record. |
| `API.R30` | record | Each built operation names a route of the built-handlers input with its method and path, and no route serves two operations. |
| `API.R31` | stage | Each interface and external interface of the matrix is cited by an operation, or named by a non-API record with a transport and a reason. |
| `API.R32` | record | Each operation cites an interface, or gives `no_interface_reason`. A reason holds only when neither the matrix nor the N2 flow ledger maps one of its flows to an interface. |
| `API.R33` | record | Each use case an operation cites exists in the use-cases copy, matched by its number. |
| `API.R34` | record | Each data flow an operation cites exists in the data flows. |
| `API.R35` | record | Every other cite exists upstream: the resource class, functions, interfaces, class operations, failure modes, and each `{stage, id}` source of the service, an auth scheme or an operation. |
| `API.R36` | record | Each request and response field, and each field of a schema, cites an attribute or an association of the class model that exists, or gives a transport reason. |
| `API.R37` | record | Each error of the `errors` list is returned by an operation. |
| `API.R38` | record | A write states its idempotency: a key or a natural key with its fields, which the request holds, or `none` with a reason. |
| `API.R39` | stage | No two classes share a word in `resource_names`. `not_run` when the file holds no `resource_names` map. |
| `API.R40` | record | An operation names its class by the one word of `resource_names`: the first static segment after the base path. Under the tenant prefix it is the segment after the prefix, unless the class is the tenant class. Hook paths are exempt. `not_run` when the file holds no `resource_names` map. |
| `API.R41` | stage | The markdown given with `--markdown` holds each operation, schema and error ID of the JSON as often as the JSON does, as the first cell of a row of its table. |
| `API.R42` | stage | Every `$ref` of the OpenAPI file resolves inside the file. The OpenAPI 3.1 schema does not check this. |
| `API.R43` | record | The transport of an operation has a source, or is empty and marked Estimate. |
| `API.R44` | record | Each cite of the tooling input names a row of `--tooling`. |
| `API.R45` | record | Each error cites a failure mode or a source, and each auth scheme cites a source. A record with no cite holds `cite` in its `estimate` list. |

## The OpenAPI schema

`references/oas-3.1-schema-2022-10-07.json` is the OpenAPI 3.1 schema of the OpenAPI Initiative. The check refuses with exit 2 when its hash is not the one `sources.md` pins. The schema checks the document structure: a response needs a description, a path parameter must be required, a security scheme needs its fields. It does not check a schema object inside a body, and it does not resolve a `$ref`. `API.R42` resolves each one.

## What build refuses

`build` writes nothing when a step cannot resolve what the spec names. It prints the rule the step serves.

| Rule | The step refused |
|---|---|
| `API.S1` | The spec has another `_schema`, an error `when` names an unknown key, or the design breaks the stage schema. |
| `API.R17` | An operation would return two errors of one status, which one OpenAPI answer cannot hold. |
| `API.R20` | `auth_by_source` names a scheme that `auth_schemes` lacks. |
| `API.R23` | The OpenAPI file built from the design breaks the OpenAPI 3.1 schema. |
| `API.R25` | `built_routes` names a class the class model lacks. |
| `API.R30` | `built_match` names a flow that no operation holds, or pairs two routes with one operation. |
| `API.R40` | An operation has a resource class with no word in `resource_names`. |

Every other rule is judged by `check`, so a design with gaps is written and its check fails.

## apply

`apply` knows these record kinds. A retire record and an `EFF.api-design.<CR>` record get the shape check only.

| ID | Lands in | Checked against |
|---|---|---|
| `API.<n>` | `/operations` | The operation schema, then `API.R8`, `R12`, `R13`, `R15`, `R16`, `R38` and `R43` |
| `SC.<n>` | `/schemas` | The schema record schema, and a cite or a transport reason on each field |
| `ERR.<n>` | `/errors` | The error schema |
| `AUTH.<n>` | `/auth_schemes` | The auth scheme schema |
| `AC.<n>` | `/adapter_calls` | The adapter call schema |
| `EX.<n>` | `/exclusions` | The exclusion schema |
| `NA.<n>` | `/non_api_interfaces` | The non-API record schema |
| `RN.CL.<n>` | `/resource_names`, key `CL.<n>` | The body field `word`, lower case words joined by hyphens |

The other rules read other records or the upstream copies. Run `check` on the merged copy right after `apply`.

## Rules that need a reader

These come from the same sources as the rules above, and no script can judge them. `prd:design-review` owns them.

- The operation name says what the call does to its class. `API.R8` checks only the case.
- The summary says what the call does in the words of its use case.
- The resource word says what the class holds and is a word of the project.
- A path or an operation name names no tool or mechanism, only the job.
- An error meaning tells the caller what to do next.
- The auth scheme fits the caller: a person, an agent run, a service or an outside system.
- The transport fits the decision or tooling row it cites.
- A non-API reason is true: the interface carries no call of this API.
- A read that also writes is split into its own command. `API.R29` finds the read. The reader picks the split.
- A built route with no design flow is adopted by the design or dropped from the code.
- The request fields of a built route match the fields its handler reads.
