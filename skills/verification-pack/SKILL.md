---
name: verification-pack
description: Build, export, and check a design-time verification skill seed (verify-<app>/SKILL.md + features/ map) that binds interface-contract wire names to acceptance-suite TR-n rows without inventing unexecuted runtime commands. Use after interface-contract and acceptance-suite and before slice-plans and handoff.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle, including shared scripts.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Verification pack

A verification pack bridges the design plane, the `pstack` runtime verification loop, and `front-end-agent` signed-in UX reviews. It reads `interface-contract` (exact wire names and plain `data-testid` hooks), `acceptance-suite` (binary `TR-n` pass conditions), `test-strategy`, `use-cases`, and `fmea`, checks that every API, CLI, or UI test row binds to a declared wire handle, and exports a project-local `verify-<app>/` skill directory following the six-section `SKILL.md` and four-H2 `features/*.md` format plus `funnels/<app>-app.json`, four-state `experiences/*-{empty,loading,populated,recoverable-error}.json`, and `signed-in-review.md` for every UI feature.

At design time the app does not run yet, so the pack always ships with `status: design-seed`, `NOT_YET_VERIFIED` sub-features, and explicit `BIND_ON_FIRST_BOOT` markers for live startup, doctor, and cleanup commands. Once the app boots in Slice 0, the agent runs the live proof on one feature, fills in the runtime commands, flips `status: design-seed` to `status: proven`, and hands ongoing drift checks to `maintain-verification-skill`.

## Inputs

- `--spec <spec.json>`: the authored `prd.verification-pack.v1` JSON file.
- `--upstream use-cases=<copy>`: base use cases for validating feature `use_case_ids` in `VP.R3` (omitting it reports `VP.R3.baseline` as `not_run`).
- `--upstream interface-contract=<copy>`: pinned wire names (`routes`, `schemas`, `grants_and_standins`, `ui_hooks`, optional `cli_commands`).
- `--upstream acceptance-suite=<copy>`: binary `TR-n` rows.
- `--upstream fmea=<copy>`: optional FMEA copy for resolving `Gotchas` and `Formal verification candidates`.
- `--skill-dir <dir>`: rendered `verify-<app>/` folder checked by `VP.R5` and `VP.R6`.

Read `references/checks.md` for all nine deterministic rules (`VP.R1` through `VP.R9`).

## Steps

Script paths are relative to this skill folder.

1. Write the `prd.verification-pack.v1` JSON file in your project plans folder.
2. Run `build` to write the stamped JSON and render the `verify-<app>/` skill directory into a clean output folder.
3. Run `check` with `--skill-dir` and upstream `use-cases`, `interface-contract`, `acceptance-suite`, and optional `fmea` copies. Fix every failing rule in the JSON, never in the rendered markdown.

```sh
python3 "<this skill's base directory>/scripts/verification_pack.py" build --spec <spec.json> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/verification_pack.py" export --copy <verification-pack.json> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/verification_pack.py" check --copy <copy> --report <report.json> --skill-dir <verify-app-dir> --upstream use-cases=<copy> --upstream interface-contract=<copy> --upstream acceptance-suite=<copy> [--upstream fmea=<copy>]
```

## Contract form

```sh
python3 "<this skill's base directory>/scripts/verification_pack.py" check --copy <merged copy> --report <report.json> [--upstream <stage>=<copy>...] [--skill-dir <dir>]
python3 "<this skill's base directory>/scripts/verification_pack.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

- `draw` is not built and exits 2.
- Record IDs for `apply` use `VP.FT.<slug>`, `VP.FV.<id>`, or `EFF.verification-pack.<CR>`.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```
