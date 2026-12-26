---
name: interface-matrix
description: Build, check or export the interface matrix after N2, form-function, data flows, requirements and the decision network. Use for one formal spec per N2 interface, transport, payload, values with units, criticality, the interface champion, due dates, Estimate marks, the budget allocation per subsystem, latency chain sums and the interface matrix workbook. Reads no API design. Writes interface-specs-v1 JSON, then a workbook and a markdown view built from that file.
license: MIT
compatibility: Python >=3.10 with jsonschema and openpyxl for workbook export. A diagram viewer is optional.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Interface matrix

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

The interface matrix holds one formal spec per interface of the N2 chart. Each spec uses the field layout of the module 7 interface specs schema. The file adds the payload, the form pairs, the failure modes, the criticality, a champion and two due dates.

The skill authors one JSON file per run. The workbook and the markdown are built from that file alone. A check opens both and compares their counts with the file.

## Rules of the file

- Every record has an ID in a field. Every value cites the upstream records it came from, in the `sources` field of its record.
- A value with no source in the five upstream stages stays empty. The `estimate` list of its record names the field. Nothing is invented.
- A value can carry a source and the Estimate mark both, when it is not final. The spec sets that mark per binding.
- IDs in the file and in cites stay as the upstream stages write them, such as `IF-01` and `NFR-030`.
- No absolute path goes into the file. A cite names a stage and an ID. Each upstream copy is pinned by `stage_contract.copy_sha256`.
- The skill never reads an API design. Transport, auth and error codes stay empty until a requirement or a decision gives them.

## Inputs

- The merged copies of `n2`, `form-function`, `data-flows`, `requirements` and `decision-network`, each given with `--upstream <stage>=<copy>`.
- The spec, a hand-written file that binds spec fields to design constants by ID. See `references/spec-format.md`.
- The subsystem map, a project input named `subsystem-map`. It puts each N2 function group in one subsystem. One workbook tab holds one subsystem.

- The build reads `requirement-allocation-*.json` of `form-function` with the lists `internal_interfaces` and `external_exchanges`, each item holding `id` and `form_pairs`. It reads `data-flows-v1.json` or `data-flows-v1-<stamp>.json`, `constants.json` or `constants-<stamp>.json`, and `requirements.json` or `requirements-<number>.json`.

Stop with exit code 2 when an input is missing, an allocation lacks either list, a binding index is not a whole number from 0, or a binding names a constant that does not exist. The build then writes nothing.

## Steps

Script paths are relative to this skill folder.

1. Write the spec and the subsystem map. Quote the owner's ruling on the subsystem set in the map `_note`, or name it a session call.
2. Build into a new folder. The build refuses to overwrite.
3. Check the build with every input. Read each failing rule.
4. Correct an upstream stage when a value is wrong there. Build again into a new folder.

```sh
python3 "<this skill's base directory>/scripts/interface_matrix.py" build --upstream n2=<copy> --upstream form-function=<copy> --upstream data-flows=<copy> --upstream requirements=<copy> --upstream decision-network=<copy> --spec <spec.json> --subsystem-map <map.json> --out-dir <folder> [--stamp <YYYYMMDDTHHMMSSZ>]
python3 "<this skill's base directory>/scripts/interface_matrix.py" export --copy <interface-specs file or copy> --out-dir <folder> [--stamp <YYYYMMDDTHHMMSSZ>]
```

Run every script with `python3`, without `-I`. It needs `jsonschema` and `openpyxl`.

## Contract form

`change` calls the script in the form of `skills/change/references/stage-contract.md`.

```sh
python3 "<this skill's base directory>/scripts/interface_matrix.py" check --copy <merged copy> --report <report.json> --upstream <stage>=<copy>... --subsystem-map <map.json> --workbook <xlsx> --markdown <md>
python3 "<this skill's base directory>/scripts/interface_matrix.py" apply --manifest <manifest> --cr <CR-id> --records <records.json> --out-dir <plans>
```

The change record of an interface, an external interface or a chain carries the prefix `IM.`, as in `IM.IF-43`. The element in the file keeps `IF-43`. `n2` holds the same IDs, and `change` allows a record ID once in a change. `apply` refuses the bare form and names the prefixed one.

- `draw` is not built and exits 2. The workbook and the markdown are the views of this stage.
- A missing `--workbook`, `--markdown`, `--subsystem-map` or `--upstream` copy makes the rules that read it `not_run`. Each one counts as a failure.
- After a change, run `export` on the merged copy. Then set the `workbook` and `markdown` inputs to the new files.
- `references/checks.md` lists every rule. The `guide_row` of each rule is its rule ID.

## Outputs

| File | Contents |
|---|---|
| `interface-specs-v1-<stamp>.json` | The authored file: subsystems, interfaces, external interfaces, chains and the budget allocation |
| `interface-matrix-<stamp>.xlsx` | Instructions and System tabs, one tab per subsystem, and the external tab last |
| `interface-matrix-<stamp>.md` | Counts, values per field, one line per interface, external interface and chain, and the budget table |

## Report

- Give the check verdict and the failing rules with their evidence.
- State the interface, external interface and chain counts, and the chains that read not known.
- State the champion and due date counts from the markdown. Empty is allowed, and it is counted there.
- Link the JSON, the workbook, the markdown and the check report with absolute paths.

A chain with a hop that has no p95 time reads not known. Never write a number for it.

## Tests

```sh
python3 -m pytest "<this skill's base directory>/scripts" -q -p no:cacheprovider
```

The fixtures describe a made-up tool library. `scripts/fixtures/negative/` holds four hand-made patches. Each names the rule it must fail.
