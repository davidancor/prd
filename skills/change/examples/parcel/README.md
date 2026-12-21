# Parcel service, a worked change through every stage

This folder holds a small public design and one change to it. The design is a parcel delivery pilot in one city. It has one depot, about 300 parcels a day and 40 business senders. All names in it are made up.

The design covers all 24 stages of `skills/change/stages.json`, from the context diagram down to the slice plans. The change is CR-1. The owner asked for it in these words:

> Let a recipient collect the parcel at a pickup point when nobody is home.

CR-1 enters at the context diagram and the use cases and leaves records through slice planning. The interface-contract record traces the pickup-point exchange through the API design, interface matrix and data schema into the handoff. The exchange uses the delivery flow, so the Parcel HTTP routes and payloads stay as designed.

## The one command

```
python3 skills/change/examples/parcel/run_example.py [--work DIR] [--no-draw]
```

The command copies `design/`, `change/` and `links-spec.json` into a new work folder. A temp folder is the default. A `--work` folder must be new or empty. The shipped folder is never written to.

The runner uses the Python standard library only. The stage checks run under the Python named by `interpreter` in `stages.json`. That Python needs the `jsonschema` module. With viewer `openflowkit` and `npx` found, the drawings run `npx -y openflowkit`, so they need Node and a network. Otherwise they build the scenes in Python and need neither. Use `--no-draw` to skip them.

The command exits 0 only when four things hold. The fold passes. No `record` rule fails. `check.py` passes on the new manifest. Each drawing stage has a drawing in that manifest, unless you pass `--no-draw`.

## What is in the folder

| Path | What it holds |
|---|---|
| `design/` | The baseline files of every stage. |
| `design/inputs/` | The build specs and project inputs for stage checks, including the interface-contract build spec, FFBD page, rating scales, rulings, subsystem map, tooling rows and lint rule catalog. |
| `design/interface-contract-20260110T090000Z.md` | The interface-contract export used for the Markdown parity check before and after CR-1. |
| `design/slices/` | The three slice plans S1, S2 and S3. |
| `links-spec.json` | The binding of each file to its stage, and of each stage graph edge to the pin that records it. |
| `change/change-request-CR-1-20260112T090000Z.json` | The change request: the owner words, the design calls and the entry stages. |
| `change/records-<stage>.json` | The CR-1 records of one stage, 99 records in all. |
| `change/regenerated/` | Four files that a generator wrote again from the merged copies. They replace a baseline file each. |
| `change/parcel-change-CR-1-2026-01-12.openflow.json` | The canvas that draws the new external and the new use case UC04. |
| `change/slice-2-addendum-CR-1.md` | The pickup point work of slice 2. Slice 2 itself is not edited. |
| `change/change-report-CR-1.md`, `change/design-index-CR-1.md` | The change report and the design index. The fold pins both. |

## What each step does

Every step runs with the work folder as the working directory. Records name the canvases and the slice addendum by paths relative to it.

| Step | Script | What it does |
|---|---|---|
| 1 | `baseline.py` | Reads `links-spec.json`, hashes every stage file and verifies each sha256 pin. Writes the baseline manifest. |
| 2 | `check.py` | Checks the baseline manifest. No file is edited and every link is verified or inferred. |
| 3 | `impact.py` | Lists the stages that CR-1 makes stale, in stage order. Writes one brief per stage. |
| 4 | stage `apply`, or `delta.py` | Writes one delta per stage, in stage order. Each delta pins the current hash of every upstream file. |
| 5 | `merge.py`, then stage `draw` | Merges each drawing stage with CR-1 and draws the merged copy. `--no-draw` skips this step. |
| 6 | `check.py --cr` | Proves the trace. Each record cites up to CR-1 and reaches a slice plan through the records that cite it. |
| 7 | `fold.py` | Runs each stage check before and after CR-1 and applies the gate. Writes the new manifest. |
| 8 | `check.py` | Checks the new manifest. |

In step 4, 20 stages run their own `apply`, which validates the records first. Decomposition, N2 and FMEA take `delta.py --regenerated`. Their files hold upstream hashes and derived measures, and no record can change those fields. The architecture handoff has no stage script yet, so `delta.py` writes its delta.

In step 7 the data flows check and the ffbd check read the specs that end in `-cr1`. Those specs expect UC04 and F.3.3. With the baseline specs, `DF.D7`, `FFBD.K1` and `FFBD.K2` would rise, and gate G3 would refuse the fold.

## Counts per stage

A count is the number of failing `stage` rules, one per evidence item. A rule that could not run counts one, and the "not run" columns show how many of those there are. Each drawing stage also counts one `NOT_DRAWN` failure until a drawing of its data exists. The baseline has no drawings, so its eleven drawing stages each hold that one. A run with `--no-draw` keeps it after the change too.

The baseline counts come from `seed.py` on the baseline manifest, with the same stage inputs as the fold. The runner does not call `seed.py`, because a seed manifest beside the baseline makes `fold.py` refuse with C2. The `-cr1` specs expect UC04 and F.3.3, so the baseline counts one `DF.D7` and two `FFBD.K3` failures that CR-1 clears. The after counts are the `stage_failures` of the new manifest. Every stage has zero `record` failures after CR-1.

| Stage | Baseline | Not run | After CR-1 with drawings | Not run |
|---|---|---|---|---|
| context-diagram | 17 | 3 | 14 | 0 |
| use-cases | 72 | 1 | 71 | 0 |
| data-flows | 2 | 0 | 0 | 0 |
| decomposition | 2 | 0 | 1 | 0 |
| ffbd | 75 | 62 | 71 | 62 |
| n2 | 7 | 0 | 6 | 0 |
| use-case-behavior | 27 | 27 | 27 | 27 |
| fmea | 21 | 19 | 20 | 19 |
| requirements | 24 | 23 | 23 | 23 |
| form-function | 29 | 26 | 28 | 26 |
| decision-network | 10 | 1 | 8 | 1 |
| decision-triage | 0 | 0 | 0 | 0 |
| house-of-quality | 5 | 3 | 4 | 3 |
| class-model | 3 | 2 | 2 | 2 |
| interface-matrix | 10 | 2 | 8 | 2 |
| data-schema | 7 | 6 | 6 | 6 |
| api-design | 5 | 4 | 5 | 4 |
| interface-contract | 0 | 0 | 0 | 0 |
| coding-guidelines | 0 | 0 | 0 | 0 |
| test-strategy | 1 | 1 | 1 | 1 |
| acceptance-suite | 1 | 1 | 1 | 1 |
| verification-pack | 2 | 2 | 2 | 2 |
| architecture-handoff | 1 | 0 | 1 | 0 |
| slice-plans | 0 | 0 | 0 | 0 |

The decision network falls from 10 to 8 in part because `DN.R163` passes after CR-1. The rule looks for a decision in slot D-05, and DN.05 fills that slot. It does not judge the content of DN.05.

## Why some stage rules still fail

Each rule that still fails reads an input that this example does not hold. Many rules read a field of a data file, and a canvas node holds only a label. Other rules read the documents of a process run, such as an engine evaluation or a final review. A small example cannot hold those documents without a claim that the run took place. Some rules read the decisions and intake fields of the engine that the rule source was written for. A few size rules want a larger design than four function groups and three externals.

| Stage | Rules that fail | The input they read |
|---|---|---|
| context-diagram | `CTX.R01` to `R03`, `R27`, `R29`, `R31` | Fields of a context data file, such as the boundary lists. |
| context-diagram | `CTX.R09` to `R11` on the baseline, `R19`, `R24` | Record bodies of the two baseline externals, and 6 or more externals in 3 categories. |
| use-cases | the `.baseline` rules, `UC.R20`, `R28`, `R34`, `R47` | Record bodies of the baseline use cases and actors, a priority table and overlap math. |
| decomposition | `DEC.R31` | Five or more level 1 clusters. The design has four. |
| ffbd | 62 rules not run, `R40`, `R62`, `R72` | The phase documents of a process run. |
| ffbd | `R105`, `R107`, `R108`, `R111` | An authentication function, an AI function, five top-level functions and three children each. |
| n2 | `N2.K5` | The hash of the current `skills/n2/scripts/n2.py`. The two n2 files pin the hash of an older version of the script. |
| n2 | `N2.R12`, `R24` on 3 interfaces, `R44` | A schema tag that another rule forbids, loop cells joined across gate nodes, and endpoint counts. |
| use-case-behavior | 27 rules not run | An activity canvas as a stage file, and the context diagram as an upstream copy. |
| fmea | 19 rules not run, `FMEA.K4` | A residual risks file, and a rated row for the re-route loop CL-1. |
| requirements | 23 rules not run | An engine evaluation, two final reviews and a delving report. |
| form-function | 26 rules not run, `FF.R169`, `R170` | A runtime envelope and a class template document. |
| decision-network | `DN.R164` to `R171` | Seven engine decisions of the rule source, such as agent topology and memory. |
| house-of-quality | `HOQ.R090` to `R093` | Customer priorities and engine intake fields. |
| class-model | `CM.R32`, `CM.R33` | The markdown and the drawing of the merged copy. The runner passes neither to the check. |
| interface-matrix | `IM.R8`, 6 items | The form pairs of IF-01 to IF-05. The form-function allocation lists one pair for each, and the interface specs hold an empty `form_pairs` for each. |
| interface-matrix | `IM.R12`, `IM.R14` | The workbook and the markdown that `export` builds from the merged copy. The runner passes neither. |
| data-schema | `DS.R15`, `R16`, `R18`, `R29` to `R31` | The DBML, the markdown and the drawing of the merged copy. The runner passes none of them. |
| api-design | `API.R23`, `R24`, `R41`, `R42`, `API.R36` | The OpenAPI file and the markdown of the merged copy. `API.R36` fails the read API.002, because its flow DE.04 carries fields that no class attribute holds. |
| test-strategy, acceptance-suite | `TS.R10`, `AS.R7` | The markdown that `build` writes. The runner passes none. |
| verification-pack | `VP.R5`, `VP.R6` | The rendered `verify-<app>/` folder, with its `SKILL.md` and `features/` map. The runner passes no `--skill-dir`. |
| architecture-handoff | `NOT_BUILT` | A stage script. The stage has none yet. |

## Changing the example

The files pin each other by sha256. A byte change in one file makes the pins of the files downstream of it old, and `baseline.py` then fails. Pin a changed file again in this order.

1. The two n2 charts pin `skills/n2/scripts/n2.py`, its schema and its style sheet.
2. The fmea specs pin their n2 chart.
3. The requirements file pins the canvas, the behaviors, the fmea spec, the n2 chart and the data flows.
4. The decision network pins ten files of six stages. The triage and the house of quality pin the decision network.
5. The class model, the interface specs, the data schema and the API design pin the copy hash of each upstream stage. Build them again with `build` from their specs in `design/inputs/`, in that order, against the merged copies of the stages above them. The coding guidelines, the test strategy and the acceptance suite cite record IDs.
6. Rebuild the interface contract and its Markdown from `design/inputs/interface-contract-spec-20260110.json` against the API design. The baseline contract's `_upstream` fields pin the file hashes of the API design, interface specs and data schema for `links-spec.json`. Update these fields after a rebuild.
7. The handoff pins the decision network, house of quality, triage and interface contract.

The CR-1 records of the seven last stages were taken from a build of the same spec against the merged copies of CR-1, and the elements that differ from the baseline file became the records. The class model reads behaviors at `/ucbds` of the behaviors file, as the activity diagram writes them.

The files in `change/regenerated/` were built from the merged copies of their upstream stages. The n2 and fmea files pin those copies. Build them again when an upstream file or a record changes.
