# Spec format

The spec is the one file the agent writes. `_schema` is `prd.api-design-spec.v1`. The build reads it with the nine upstream copies and derives every operation. Keys that start with `_` are notes and are not read.

## How the build derives the operations

The build takes the data flows in ID order and puts each in one of four groups by how it meets the service process.

| Group | The flow | Becomes |
|---|---|---|
| request | goes into the service from any other end | a POST operation |
| read | goes from the service to a process or a person in `people` | a GET operation with a list answer |
| adapter | goes from the service to an outside system | an adapter call, not an operation |
| outside | does not touch the service, or stays inside it | an exclusion |

A request or read groups with others that share the method, the class, the payload shape, the hook mark and the operator mark. One group is one operation.

- The class of a request is the first class that writes one of its records. A built route that serves the flow keeps its class. Otherwise the owner class of the class model operation of the flow's function comes first, so one function writes through one owner class.
- A request with no writing class takes the first reading class. A request with neither is an exclusion. So is a read with no reading class.
- A request from an outside system that `people` does not list is a hook.
- A request or read whose other end is `paths.operator_source` is an operator call.

## Keys

| Key | Holds |
|---|---|
| `requested_by` | The words of the person who asked for the design. |
| `service` | `name`, `process`, `base_path`, `version`, `definition`, and `transport`: a `value` and its `sources`. A source is `{"stage": <stage>, "id": <ID>}` or `{"input": "tooling", "id": <row ID>}`. With no source, each operation's transport stays empty and is marked Estimate. |
| `scope` | One paragraph on what the API covers. |
| `people` | The external IDs that are people. A read to one of them is an operation. |
| `auth_schemes` | One record per scheme: `id` `AUTH.<n>`, `name`, `type` `http` or `apiKey`, `scheme` for `http`, `header`, `who` and `sources`. A scheme with no source is marked Estimate. |
| `auth_by_source` | The scheme of each caller ID. `P.*` covers every process, `EXT.*` every external. |
| `errors` | One record per error: `id` `ERR.<n>`, `http_status`, `code`, `meaning`, `fm_words`, `when` and optional `sources`. An error with no failure mode and no source is marked Estimate. |
| `error_schema` | The error body: `name`, `description` and `fields`, each with `name`, `required` and the transport `reason`. |
| `row_id` | Optional. The `name` and transport `reason` of the ID field that each class schema starts with. |
| `paths` | `rule`, `hook_prefix`, and optional `tenant_prefix` and `operator_source`. All values are strings. |
| `resource_names` | One lower case word per class ID. One word names one class. |
| `pagination` | `rule`, `params` as `{name, type}` pairs, and `next`, the name of the cursor the answer returns. |
| `idempotency` | The default of a write: `kind` `key`, `natural_key` or `none`, `fields` and `reason`. |
| `idempotency_by_flow` | The idempotency of the write whose first flow is the key. |
| `max_static_depth` | The most static segments a path may hold after the base path. |
| `update_words` | Words of a flow name that make a create an update. An event class never updates. |
| `path_overrides` | A path for the operation whose first flow is the key. |
| `no_interface_reasons` | A reason for the operation whose first flow is the key, kept only when no interface carries its flows. |
| `built_routes` | The class of each built command, or null. |
| `built_match` | The design flow each built command serves, or null. |
| `non_api_interfaces` | One record per interface that no operation serves: `interface`, `transport` and `reason`. An optional `contract` holds `kind` `script` with `command`, `arguments` (`name`, `required`), `exit_codes` (`code`, `meaning`) and `output`, or `kind` `file` with `path` and `schema`. A contract with no `exit_codes` or no `schema` fails the schema check. |

## The when rule of an error

An operation returns every error whose `when` holds. Each key present must hold. An empty `when` holds for every operation.

| Key | Holds when |
|---|---|
| `methods` | the method is in the list |
| `auth` | the operation has an auth scheme, for `true` |
| `path_param` | the path holds a parameter, for `true` |
| `callers` | a caller is a process, for `process`, or an external, for `external` |
| `classes` | the resource class is in the list |
| `payloads` | the payload shape name is in the list |

`fm_words` finds the failure modes of an error: every FMEA row whose failure mode or cause holds one of the words.

## The fields of a body

- A request field comes from a payload field of a flow. It cites the attribute of the resource class, or of a class the flow writes, with that name and that flow. A field that is a reference cites the association whose `flows` hold `<flow>#<field>`.
- A field that cites neither stays in the design with both empty. `API.R36` fails it. Fix the class model or the flow, never the output.
- The idempotency key is a transport field. Its reason is the idempotency reason.
- A create answers 201 with the class schema, and 200 on a replay of the key. An update answers 200. A read answers a list of the fields its flows carry.

## Built routes

The project input `built-handlers` lists the built routes. Each route holds `command`, `method`, `path` in OpenAPI form, `route_at`, and the scan fields `route_auth`, `handler_checks` and `body_fields`. The input is a list, or an object with a `routes` list.

- A route that `built_match` pairs marks its operation built. The operation keeps the built path and method, and `designed_path` keeps the derived one.
- Every other route is a built operation with no trace, so its check fails until the design adopts it or the code drops it.
- Without the input, no operation is built.
