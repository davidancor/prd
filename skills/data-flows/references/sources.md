# Sources

The data flows contract comes from the c1v standard at commit `cfa37cd7`. No earlier hand-built flows file is an input or an authority.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `references/phase-2-5-data-flows.schema.json` | `844c10b0e80303ede7b969090f4227f76c875d91e705bab205f6ef085765e923` |
| `references/m1-data-flows.json` | `dd0f7f37aa961eee2cf4210e0ec7810c5d8e704f7a2fa7969673069011c6b6a8` |
| `references/m1-flow-classes.json` | `734c7260343a6f6b2779e36e6e480b2a32e1a40f4b9c180ee17f0c544fada007` |

The schema copy is a prd copy. It departs from c1v cfa37cd7 by the edits of 2026-11-17. The two engine files are unedited.

## How the contract commands read them

- `check --copy` validates the merged copy against the schema copy with `jsonschema`. It never reads a c1v checkout.
- `apply` checks the body and the ID of each `add` and `revise` record against the `entries` item of the same copy.
- Both commands drop every `additionalProperties: false`, because the Zod source is not strict and strips unknown keys. The generated file closes every object, and the built file carries `flow_classifications`, `data_element_assignments`, `processes` and `externals` on purpose.
- The older `check` and `build` validate against the same copy. They need `jsonschema`.
- No command runs `scripts/zod-check.ts`.
- To take a new upstream schema, copy the generated file, record its hash and commit here, and rerun `scripts/test_data_flows_contract.py`.

## Engine files

`m1-data-flows.json` supplies the values of `DF.R25` to `DF.R27`. `m1-flow-classes.json` supplies those of `DF.R28` and `DF.R29`. The check never reads a c1v checkout for them.

The two files give different payment and telemetry values. Only the older one lists `DF.PAY.STRIPE_DELEGATED`, `DF.PAY.NONE` and `DF.TELEMETRY.SENTRY`. Only the template lists `DF.PAY.PROVIDER_DELEGATED` and `DF.PAY.EXTERNAL_PROVIDER`. The rules keep both sets apart. After a new copy of either file, run `scripts/test_data_flows_g1.py`.

## Where the rules come from

Checks D1 to D14 come from the rows of `references/checks.md`. The G-1 rules `DF.R01` and up come from rows of the c1v recon, and `references/checks.md` lists the rows that have no rule.
