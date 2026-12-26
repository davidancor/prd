# Stage contract

Every stage of the design has one owning script. `prd:change` calls that script and never looks inside the stage. This file is the whole contract between them.

The shared code is `scripts/stage_contract.py`. A stage script imports it and hands it the command line.

## Calling form

    <stage-script> apply --manifest <m> --cr <id> --records <r.json> --out-dir <plans>
    <stage-script> check --copy <merged copy> --report <report.json> [--upstream <stage>=<copy>]...
    <stage-script> draw  --copy <merged copy> --out <stage>-<stamp>.openflow.json [--upstream <stage>=<copy>]...

| Command | Does | Writes |
|---|---|---|
| `apply` | Validates the records against the stage schema, then writes the delta file with every upstream pin. | `change-delta-<stage>-<CR>-<stamp>.json`, the file `delta.py` writes. Nothing when a record fails. |
| `check` | Runs every rule of the stage on the merged copy. | One report, in the schema below. |
| `draw` | Draws the merged copy. | One `.openflow.json` with `source_sha256` at the top level. |

`--cr` is the change request ID. `apply` reads the newest `change-request-<id>-*.json` in `--out-dir`.

A stage may add flags of its own, such as `--spec`. A project value for such a flag comes from the manifest, never from `stages.json`. See "Project inputs".

The older commands of a script, such as `build`, `init` and `review`, keep their own flags and exit codes. A `check` without `--copy` is the older command.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Pass. |
| 1 | Fail. `check` wrote a report with at least one failing rule. `apply` found a bad record and wrote nothing. |
| 2 | Bad input. A file is missing, is the wrong kind, or would be overwritten. A required module such as `jsonschema` is missing. No report is written. |

The older commands use 0 PASS, 1 ISSUES, 2 BLOCKED and 3 refused. In the contract form, ISSUES is 1. BLOCKED and refused are 2.

No command overwrites a file.

## The merged copy

`--copy` is the folder that `scripts/merge.py` writes, or one JSON file.

- The data of a copy is every `*.json` file in the folder. `merge-provenance.json`, `out-of-scope.json` and `*.openflow.json` files are not data.
- A stage with merge targets gets one file per targeted artifact, under the artifact's own file name.
- An artifact name matches with or without a stamp. A script that builds `ffbd-v1.json` and a copy that holds `ffbd-v1-<stamp>.json` both match the pattern `ffbd-v1-*.json` in `stage_contract.one_doc`, and the merge targets in `stages.json` use `ffbd-v1*.json`. Two files of one artifact in a copy are bad input, and the message names both.
- A stage with no merge target gets `stage-files.json`. It lists each artifact of the stage with its path and hash, and every folded and open change record. Canvas stages and the slice plans work this way. No canvas is ever merged. The check opens each canvas the list names.
- A file the open change registered with `delta.py --regenerated` takes the place of the files it replaces. The copy is what the fold would leave, so the check, the count and the drawing all judge the regenerated file.
- `--upstream <stage>=<copy>` gives the copy of a stage this one reads. `fold.py` passes one for every upstream edge in `stages.json`.

### One hash

`copy_sha256(copy)` is the sha256 of the RFC 8785 canonical JSON of the map from file name to file content. Key order, spacing and number spelling do not change it. `1.0` and `1` hash the same, as they do in JavaScript.

That form equals c1v `canonicalStringify` and `sha256Of` for JSON data. The Python side is `stage_contract.canonical`. Never use `json.dumps` for a hash.

`draw` and `fold.py` both call `copy_sha256`. No other function may compute `source_sha256`.

Exception: `links.sha256_pages` and `links.sha256_file` keep their own form. They pin artifacts in every manifest written so far, and a new form would break each pin.

### Records of the open change

`merge-provenance.json` lists `change_records`: the IDs the open change adds, revises or retires in this stage. A baseline copy has none.

## The check report

Schema: `references/stage-report.schema.json`, `prd.stage-report.v1`. One entry per rule:

| Field | Meaning |
|---|---|
| `rule_id` | Stable ID, such as `FMEA.R12`. |
| `guide_row` | The rule ID, the same text as `rule_id`. The c1v source line of a rule stays in the maintainer's private files, so a report names no c1v path. |
| `class` | `record` or `stage`. |
| `status` | `pass`, `fail` or `out_of_scope`. |
| `out_of_scope` | Only on a rule with status `out_of_scope`: the `section`, `reason` and `owner` the copy gave. |
| `evidence` | Record IDs or JSON pointers that prove the status. |

The report also holds `check_id`, the closure sha256 computed by `stage_contract.compute_check_id` over the owning script, its non-test sibling `.py` files, the change-kernel `.py` modules, and any pinned schema files declared on `StageSpec.schema_files`, and `sources`, the files of the standard the check read with their pinned commit and hash.

### Sections out of scope

A copy may hold `out-of-scope.json`, the file a project writes when a section of the standard has no source yet:

    {"_schema": "prd.out-of-scope.v1",
     "sections": [{"section": "synthesis documents", "rules": ["FMEA.K5"],
                   "reason": "the first run has no synthesis source", "owner": "design lead"}]}

- Each section needs `section`, `reason`, `owner` and a list of rule IDs. A section without one of them is bad input, exit 2, and no report is written.
- A rule named in a section is reported with status `out_of_scope`, no evidence and the section's `section`, `reason` and `owner`. A `per_record` rule is named by its base ID, and both entries get the status.
- An `out_of_scope` rule counts as no failure, in `counts` and in the verdict. The verdict covers the sections present. The `check` line ends its counts with `out of scope <n>`.
- Any other rule still counts, so a rule that is not named in a section keeps failing.

### The schema rule

Every stage validates its copy against a pinned copy of the c1v generated JSON Schema, through `stage_contract.zod_view`. The view ignores unknown keys, as the Zod source does. A missing field, a wrong type and a value outside an enum fail. `check` and `apply` use the same view, so the schema rule gives one answer in both.

`apply` runs the shape rules and the schema rule on each record. It does not run every `record` rule of `check`, because many of them read other stages. So a record that `apply` accepts can still fail a `record` rule. Run `check` on the merged copy right after `apply`, before the next stage, as step 4 of the change skill says. `fold.py` refuses the fold on any such failure.

### The two classes

- A `stage` rule covers the whole artifact, such as "the interface list exists".
- A `record` rule covers one record at a time, such as "a failure mode has adjusted ratings". It judges only the records of the open change.

Write a rule about single records with `Report.per_record(rule_id, guide_row, failing_ids)`. It reports two entries:

- `<rule_id>`, class `record`, with the failing records of the open change.
- `<rule_id>.baseline`, class `stage`, with every other failing record.

So an old row that breaks the rule is counted and never blocks a fold. A new row that breaks it refuses the fold.

### Counts

`counts.record_failures` and `counts.stage_failures` add one per evidence item of each failing rule, and one for a failing rule with no evidence.

## Not built

A stage whose `script` in `stages.json` does not exist is not built. `fold.py` gives it a report with one failing `stage` rule, `<STAGE>.NOT_BUILT`, and `check_id` `not-built`. The gap is counted. It never passes silently and it never blocks a fold.

## No file

A stage can be built while a project has no file of it. A design that was written before the stage existed is the common case. `fold.py` does not run the script on an empty copy. It gives the stage a report with one failing `stage` rule, `<STAGE>.NO_FILE`, and `check_id` `no-file`. The gap is counted and it never blocks a fold.

- A change that does not change such a stage states so with one record of the kind `stage_effect`.
- The first file of the stage comes from the stage's `build` command. Register it with `delta.py --regenerated <file>`, with nothing after the file name.
- A data record at a stage with no file refuses the fold, because no file can take it.
- A stage that reads a stage with no file gets no `--upstream` for it. Each rule that needs that copy reports `not_run`.

`fold.py` also adds one rule of its own to every report, `<STAGE>.MERGE`: the records of folded changes that no longer apply to the stage's files.

A script that exists but lacks a command exits 2 for that command.

## `stages.json` fields

Each stage carries:

| Field | Meaning |
|---|---|
| `script` | Path of the owning script from the prd root. |
| `check_command` | The argument list `fold.py` runs. Placeholders: `{python}`, `{script}`, `{copy}`, `{report}`. `fold.py` adds `--upstream` and the project inputs. |
| `drawing` | `true` when the stage draws. |
| `inputs` | Names of the project inputs the stage's check takes, each a flag without the dashes. |

`interpreter` at the top of `stages.json` is the one Python that runs every check. It must have `jsonschema`. A check exits 2 when the module is missing. When the path does not exist on this machine, the checks run under `sys.executable`, the Python that runs `fold.py` or `seed.py`. A wrong `PRD_PYTHON` still stops the run.

## Project inputs

A manifest may hold `stage_inputs`, a map from stage to flag values, such as `{"data-flows": {"spec": "/abs/data-flows-spec.json"}}`. `fold.py` adds `--spec <path>` to that stage's check. `fold.py --stage-input data-flows.spec=<path>` sets a value, and each new manifest carries the map forward.

## The gate, in `fold.py`

For each stage the change has a delta for, `fold.py` merges the copy with the change and runs the stage's `check_command`. It then merges the copy without the change and runs the same check again. Both runs use the same script, the same project inputs and the same merge targets.

Before any of this, `fold.py` refuses a stale base, C2. A newer `change-links-<project>-*.json` beside the manifest, in its root or in the out folder, means another change was folded from this base. A fold from it would fork the chain. `fold.py` exits 1 and names the newest manifest. `seed.py` refuses the same way.

1. G1. Exit code 2, or a report that breaks the schema, refuses the fold.
2. G2. Any failing `record` rule refuses the fold.
3. G3. `stage` rules are compared by count, before the change against after it.
   - The fold is refused when the count after the change is higher.
   - A rule marked `not_run` on either side is left out of both counts. So a fix that lets a blocked rule run is never refused for the failures that rule then shows.
   - The fold is refused when the change stops a rule from running that ran before.
   - A stored count is never the yardstick. A new project input, an edited check or a new merge target changes both runs alike.
   - The change that brings the first file of a stage has no count before it. Its `stage` failures are stored and not compared. G2 still holds for its records.
4. G4. See "Drawings".
5. G5. A record of the change that holds a body and matches no merge target of the stage refuses the fold. Nothing merges it, so no check can read it. A record that states an effect and holds no stage data takes the kind `stage_effect`. Any other new record kind needs a merge target in `stages.json` first. A stage that is not built is not judged.

The new manifest stores `stage_failures`, one entry per checked stage: `{"count": n, "check_id": "...", "not_run": k}`. The numbers are a record for the reader and the re-audit. `scripts/seed.py --manifest <m> --out-dir <plans>` writes a new manifest with an entry for every stage, with no change open.

The re-audit of a design requires zero `stage` failures and zero rules that did not run.

### A rule that could not run

A rule that another rule blocks, or that lacks a project input, is reported with `Report.not_run(rule_id, guide_row, class, reason)`. It is a failing `stage` rule with `"not_run": true` and the reason as evidence. It counts one failure. Never report such a rule as a pass, and never leave it out. A rule of a section the copy records as out of scope is the one exception. See "Sections out of scope".

## Pluggable diagram viewers

Every stage produces canonical JSON first. Drawings are optional views of that data.
The Parcel example runner's `--no-draw` skips all diagram calls while retaining the full change pipeline.
This flag does not skip data validation.
Record checks, trace checks and the fold still run. Missing drawings remain visible in the stage counts.
A previously drawn stage still requires a fresh drawing when its data changes, under G4.

OpenFlowKit is the default viewer. The user's choice sits in `plans/system-design/prd-settings.json`, and `PRD_VIEWER` or the `draw` flag `--viewer` overrides it. Mermaid, PlantUML, Draw.io, Excalidraw and a custom command are the other viewers, and `none` skips `draw`.
Every viewer shows the same stage data. Keep record IDs and compute `source_sha256` with `stage_contract.copy_sha256`.

`draw` always writes the `.openflow.json` scene. For a viewer other than OpenFlowKit it also writes the viewer's native file beside the scene. Both files are built in a hidden folder beside the scene and moved to their names last, the scene after the viewer file. A run that fails leaves neither file, so the same command can run again.
The gate discovers `<stage>-*.openflow.json` scenes with a matching top-level `source_sha256`. It does not discover the native files.
No viewer is required for a design that runs without drawings.

## Drawings

`draw` writes `source_sha256` at the top level of the `.openflow.json`. The value is `copy_sha256` of the copy it read.

For each changed stage with `"drawing": true`, `fold.py` computes `copy_sha256` of the merged copy and looks in the plans folder for `<stage>-*.openflow.json` with that `source_sha256`.

- Found: the new manifest lists it under `drawings`, with its path, file hash and `source_sha256`.
- Not found, and the manifest lists an earlier drawing of the stage: the fold is refused. The data changed and nobody redrew it.
- Not found, and the stage was never drawn under the contract: the stage gets one more `stage` failure, `<STAGE>.NOT_DRAWN`. The first drawing clears it.

File times are never read.

A script draws by writing OpenFlow DSL and calling `stage_contract.scene_from_ofk`. When the viewer is `openflowkit` and `npx` is found, that runs `npx -y openflowkit validate` and `convert`. Otherwise it builds the scene in Python with `diagram_adapters.py`. It never needs a paired canvas.

`source_sha256` survives an OpenFlowKit file-mode open and save, checked on 2026-11-15 with OpenFlowKit 0.3.0. A save from a paired browser canvas is not checked. Save an edited drawing under a new name, and let `fold.py` find it by its `source_sha256`.
