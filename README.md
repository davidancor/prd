# prd

<p align="center">
  <a href="https://c1v.ai?utm_source=github&utm_medium=readme&utm_campaign=prd_skills">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/img/hero-dark.png">
      <img src="docs/img/hero-light.png" width="920" alt="Turn your mess into system design diagrams. A GitHub repo, a folder or an idea becomes an activity diagram, an FFBD and a use case diagram, then goes to PPTX, Excel, a download, Claude or Codex.">
    </picture>
  </a>
</p>

**prd is 28 free, open-source skills that design your system before your coding agent builds it.**
Start from an idea or from a codebase you already have. Your agent writes the use cases, requirements, architecture, APIs and test plan into your project as files, and Python scripts check that they agree with each other.

[Quickstart](#60-second-quickstart) · [Install](#install) · [Choose a viewer](#choose-a-diagram-viewer) · [Stage overview](#stage-overview) · [All 28 skills](#skills) · [Worked example](#parcel-worked-example) · MIT license · Version 0.16.0

## Works with

**Your coding agent**

<table>
  <tr>
    <td align="center" width="110"><a href="#claude-code"><img src="docs/img/icons/claude.svg" width="36" height="36" alt="Claude"><br>Claude Code</a></td>
    <td align="center" width="110"><a href="#cursor-and-codex"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/icons/codex-dark.svg"><img src="docs/img/icons/codex-light.svg" width="36" height="36" alt="OpenAI Codex"></picture><br>Codex</a></td>
    <td align="center" width="110"><a href="#cursor-and-codex"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/icons/cursor-dark.svg"><img src="docs/img/icons/cursor-light.svg" width="36" height="36" alt="Cursor"></picture><br>Cursor</a></td>
    <td align="center" width="110"><a href="#gemini-cli"><img src="docs/img/icons/gemini.svg" width="36" height="36" alt="Gemini"><br>Gemini CLI</a></td>
  </tr>
</table>

**Your diagram tool**

<table>
  <tr>
    <td align="center" width="110"><a href="https://app.openflowkit.com"><img src="docs/img/icons/openflowkit.svg" width="36" height="36" alt="OpenFlowKit"><br>OpenFlowKit</a></td>
    <td align="center" width="110"><a href="https://github.com/mermaid-js/mermaid"><img src="docs/img/icons/mermaid.svg" width="36" height="36" alt="Mermaid"><br>Mermaid</a></td>
    <td align="center" width="110"><a href="https://plantuml.com"><img src="docs/img/icons/plantuml.png" width="36" height="36" alt="PlantUML"><br>PlantUML</a></td>
    <td align="center" width="110"><a href="https://www.drawio.com"><img src="docs/img/icons/drawio.svg" width="36" height="36" alt="Draw.io"><br>Draw.io</a></td>
    <td align="center" width="110"><a href="https://excalidraw.com"><img src="docs/img/icons/excalidraw.svg" width="36" height="36" alt="Excalidraw"><br>Excalidraw</a></td>
  </tr>
</table>

OpenFlowKit is the default. You can also plug in your own command, or skip drawings, because every diagram is a view of a JSON file that stays in your project.

<p align="center">
  <a href="https://c1v.ai?utm_source=github&utm_medium=readme&utm_campaign=prd_skills">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/img/diagrams-dark.png">
      <img src="docs/img/diagrams-light.png" width="920" alt="Use case diagram of a gluten-free store finder with 5 actors and 6 use cases, and tabs for the activity diagram, data flow diagram, dependencies, APIs and schemas.">
    </picture>
  </a>
</p>

## Why use it

- **Free and open source.** The MIT license covers all 28 skills, and they need no c1v account. You pay only for the coding agent you already use.
- **One change reaches every file it affects.** The `change` skill pins each design file by its sha256 hash, so it can list what a new requirement makes stale. In the [Parcel example](#parcel-worked-example), one pickup-point request updates 24 stages with 99 traced records.
- **Scripts check the design, not only the model.** 23 stages have a Python checker that names each failing rule, so a missing link shows up as a failure instead of a confident paragraph.
- **Your agent gets files it can build from.** The outputs include an OpenAPI 3.1 document, a DBML schema, an Excel interface matrix, acceptance tests and ranked slice plans.
- **It covers the engineering that a prompt skips.** That includes failure modes (FMEA), functional flow (FFBD), N2 interface charts, House of Quality and architecture trade-offs.

## Skills or hosted app

The two images above show [c1v.ai](https://c1v.ai?utm_source=github&utm_medium=readme&utm_campaign=prd_skills), the hosted app from the same author. This repository is the open-source skills, which run inside your own agent.

| | prd skills (this repository) | c1v.ai |
|---|---|---|
| Where it runs | Your coding agent, in your project | Your browser |
| Diagrams | Drawn in the viewer you choose | Drawn for you |
| Excel | The interface matrix and an FMEA template | Yes |
| PowerPoint | No | Yes |
| License | MIT | Hosted product |

## Using this? Tell us

prd is free and open source under the MIT license, so you do not have to ask before you use it or fork it.
If you do, [tell us what you are building](https://github.com/davidancor/prd/issues/new?title=We%20use%20prd%3A%20&body=Who%20or%20what%20team%20is%20this%20for%3A%0A%0AWhat%20you%20are%20building%3A%0A%0AWhich%20skills%20you%20use%20%28or%20a%20link%20to%20your%20fork%29%3A%0A). It opens a short public GitHub issue.

## 60-second quickstart

From a new or existing project directory:

```sh
git clone https://github.com/davidancor/prd.git ../prd-skills
python3 -m venv .venv && .venv/bin/python -m pip install ../prd-skills
export PRD_PYTHON="$PWD/.venv/bin/python"
.venv/bin/python ../prd-skills/scripts/onboard.py --project .
.venv/bin/python ../prd-skills/scripts/onboard.py --doctor --project .
```

Then register the skills in your agent below and start with your first skill:

- Claude Code: `/prd:context-diagram`
- Codex: `$context-diagram`
- Cursor and Gemini CLI: ask for `context-diagram`

## Install

Use Python 3.10 or later for stage scripts.
Install runtime dependencies from a complete checkout:

```sh
git clone https://github.com/davidancor/prd.git prd-skills
python3 -m pip install ./prd-skills
```

This installs `jsonschema` and `openpyxl`.
Keep the checkout because the skills read sibling stages, shared `scripts/` and root `references/`.
Installing the Python dependencies alone does not register skills with an agent.
Set `PRD_PYTHON` when stage checks need a different Python executable, or run `scripts/onboard.py --doctor` to verify your setup.

### Claude Code

Run these commands inside Claude Code:

```text
/plugin marketplace add davidancor/prd
/plugin install prd@prd
```

The plugin retains the complete bundle.
Then run the onboarding command once in a terminal from your project folder, pointing at your `prd-skills` checkout (replace `/path/to/prd-skills` with where you cloned it):

```sh
python3 /path/to/prd-skills/scripts/onboard.py --project .
python3 /path/to/prd-skills/scripts/onboard.py --doctor --project .
```

`onboard.py` asks which diagram viewer you want and whether you are building a new project or learning an existing one.
It writes `plans/system-design/prd-settings.json` in your project folder (or reuses an existing settings file found in a parent directory up to `.git`) and prints your first skill.
Use `--project <folder>` to target another directory from anywhere.

Invoke a skill through the plugin, for example `/prd:context-diagram`.
Skill instructions refer to sibling skills by their plain names.

### Cursor and Codex

Both clients discover project skills under `.agents/skills/`.
For a project without an existing `.agents/` folder, clone the complete bundle there:

```sh
git clone https://github.com/davidancor/prd.git .agents
python3 -m pip install ./.agents
python3 .agents/scripts/onboard.py --project .
python3 .agents/scripts/onboard.py --doctor --project .
```

The onboarding command asks the two setup questions and writes `plans/system-design/prd-settings.json` in the project folder.
Restart the client and inspect its discovered skills.
In Codex, invoke `$context-diagram`. In Cursor, select `context-diagram` from the available skills.
For an existing `.agents/` folder, use the scoped installer below instead of replacing that folder.

### Gemini CLI

Install the repository as an extension:

```sh
gemini extensions install https://github.com/davidancor/prd.git
```

Then run onboarding and the environment check once from your project folder (use `~/.gemini/extensions/prd` for the installed extension, or your `prd-skills` checkout path):

```sh
python3 ~/.gemini/extensions/prd/scripts/onboard.py --project .
python3 ~/.gemini/extensions/prd/scripts/onboard.py --doctor --project .
```

It asks the two onboarding questions, writes `plans/system-design/prd-settings.json` in the project folder (or reuses a parent monorepo settings file up to `.git`), and checks Python and viewer prerequisites.
Use `--project <folder>` to target another directory from anywhere.

The root `gemini-extension.json` identifies this extension.
Gemini automatically discovers its 28 skills in `skills/`, without a separate manifest field.
Use `/skills list` to check discovery, then request a skill by name.
See the [Gemini extension reference](https://geminicli.com/docs/extensions/reference/).

### npx skills add

The [skills installer](https://github.com/vercel-labs/skills) can target specific agents.
Use the complete `prd-skills` checkout from the first installation step:

```sh
npx skills add ./prd-skills --skill '*' -a codex -a cursor
cp -R prd-skills/scripts prd-skills/references .agents/
python3 .agents/scripts/onboard.py --project .
```

Select the desired skills and project scope.
The installer copies skill folders, so the second command supplies their shared runtime files.
The third command asks the two onboarding questions and writes `plans/system-design/prd-settings.json`.
Keep those shared folders synchronized when updating skills.
Review existing matching skill or shared folders before copying over local customizations.
On PowerShell, use `Copy-Item -Recurse prd-skills/scripts,prd-skills/references .agents/` for the second command.

## Choose a diagram viewer

Every stage produces canonical JSON first. A drawing is a view of that JSON.
The onboarding command asks which viewer you want and saves the answer in `plans/system-design/prd-settings.json`:

```json
{"version": 1, "viewer": "openflowkit", "mode": "new", "custom_command": null}
```

`mode` is `new` or `existing`. `custom_command` is set only when `viewer` is `custom`.
Each `draw` command writes the viewer file named below, next to its `<stage>-<stamp>.openflow.json` scene file.

| Viewer | File you open |
|---|---|
| `openflowkit` (default) | The `.openflow.json` canvas, loaded at app.openflowkit.com |
| `mermaid` | `<stage>-<stamp>.mmd` |
| `plantuml` | `<stage>-<stamp>.puml` |
| `drawio` | `<stage>-<stamp>.drawio` |
| `excalidraw` | `<stage>-<stamp>.excalidraw` |
| `custom` | `<stage>-<stamp>.out`, written by your own command |
| `none` | No viewer file |

A `custom` command reads the neutral graph JSON on stdin and writes the file named by its first argument.
With `none`, `draw` builds the scene file and writes no viewer file.

A `draw` command picks the viewer in this order:

1. The `--viewer` flag of the `draw` command.
2. The `PRD_VIEWER` environment variable.
3. The settings file, found by walking up from the current folder.
4. `openflowkit`.

With `openflowkit` and `npx` present, `draw` runs the OpenFlowKit command line.
With any other viewer, or with no `npx`, a built-in Python converter builds the scene file, so no Node is needed.
The gate and the fold look for `<stage>-*.openflow.json` with a top-level `source_sha256`, whichever viewer you pick.
A previously drawn stage must still satisfy drawing freshness checks after changes.
Data checks and change operations run without a diagram tool.
The Parcel runner's `--no-draw` flag skips all diagram calls.
See `skills/change/references/stage-contract.md` for the connector and hash contract.

## Stage overview

All 24 stages from `skills/change/stages.json` organized across four phases (23 implemented stage scripts plus the planned `architecture-handoff` stage):

```mermaid
flowchart TD
  subgraph P1["Phase 1: Scope and Behavior"]
    context_diagram["1. context-diagram"]
    use_cases["2. use-cases"]
    use_case_behavior["7. use-case-behavior"]
    requirements["9. requirements"]
    context_diagram --> use_cases --> use_case_behavior --> requirements
  end

  subgraph P2["Phase 2: Functional Architecture and Risk"]
    data_flows["3. data-flows"]
    decomposition["4. decomposition"]
    ffbd["5. ffbd"]
    n2["6. n2"]
    fmea["8. fmea"]
    form_function["10. form-function"]
    data_flows --> decomposition --> ffbd --> n2 --> fmea --> form_function
  end

  subgraph P3["Phase 3: Decisions, Models and Interfaces"]
    decision_network["11. decision-network"]
    decision_triage["12. decision-triage"]
    house_of_quality["13. house-of-quality"]
    class_model["14. class-model"]
    interface_matrix["15. interface-matrix"]
    data_schema["16. data-schema"]
    api_design["17. api-design"]
    interface_contract["18. interface-contract"]
    decision_network --> decision_triage
    decision_network --> house_of_quality
    class_model --> data_schema
    interface_matrix --> api_design --> interface_contract
    class_model --> api_design
  end

  subgraph P4["Phase 4: Verification and Delivery"]
    coding_guidelines["19. coding-guidelines"]
    test_strategy["20. test-strategy"]
    acceptance_suite["21. acceptance-suite"]
    verification_pack["22. verification-pack"]
    architecture_handoff["23. architecture-handoff (planned)"]
    slice_plans["24. slice-plans"]
    test_strategy --> acceptance_suite --> verification_pack
    architecture_handoff --> slice_plans
  end

  P1 --> P2 --> P3 --> P4
```

## Skills

| Skill | What it does |
|---|---|
| `context-diagram` | Defines the system boundary and external interactions |
| `use-case-brainstorm` | Identifies stakeholders, actors and use cases |
| `use-case-relationships` | Maps include, extend, exception and edge paths |
| `use-case-qa` | Checks context, actors and use cases before downstream design |
| `use-case-swarm` | Coordinates a functional review of use cases |
| `activity-diagram` | Models use case behavior and activity flows |
| `requirements` | Defines requirements, constants, budgets and decisions |
| `data-flows` | Assigns data element IDs and models data movement |
| `decomposition` | Groups flows into functions and measures coupling |
| `ffbd` | Builds functional flow block diagrams |
| `n2` | Checks function interfaces in an N2 chart |
| `fmea` | Rates failure modes and tracks residual risks |
| `form-function` | Allocates functions and requirements to forms and owners |
| `decision-network` | Compares architectures and triages decisions |
| `house-of-quality` | Connects requirements to engineering targets |
| `class-model` | Defines classes, attributes, operations and associations |
| `interface-matrix` | Defines interface contracts and verification responsibilities |
| `data-schema` | Derives storage models and schema exports |
| `api-design` | Derives API operations and OpenAPI exports |
| `interface-contract` | Pins per-feature wire routes, schemas, grants, stand-ins and UI test hooks |
| `coding-guidelines` | Derives project coding rules from design decisions |
| `test-strategy` | Defines verification methods and test ownership |
| `acceptance-suite` | Builds traceable acceptance criteria and test cases |
| `verification-pack` | Builds a verification skill seed that binds wire names to acceptance test rows |
| `slice-plans` | Builds vertical-path slice plans ranked by scaffold, core path and parallel paths |
| `design-review` | Reviews design decisions and unresolved evidence |
| `change` | Propagates changes through the stage graph and checks the fold |
| `openflowkit-ops` | Chooses and operates the diagram viewer for stage JSON. OpenFlowKit is the default |

### Stage coverage

The stage graph has 24 entries, with 23 implemented owning scripts.
`architecture-handoff` is planned and has no owning script yet.
Its `NOT_BUILT` result remains visible in change reports.
The `change` skill checks records, upstream hashes and stage failures before folding a change.

Implemented stages are `context-diagram`, `use-cases`, `data-flows`, `decomposition`, `ffbd`, `n2`, `use-case-behavior`, and `fmea`.
They also include `requirements`, `form-function`, `decision-network`, `decision-triage`, `house-of-quality`, `class-model`, and `interface-matrix`.
The remaining implemented stages are `data-schema`, `api-design`, `interface-contract`, `coding-guidelines`, `test-strategy`, `acceptance-suite`, `verification-pack`, and `slice-plans`.
Several skills share a stage. `design-review` is a review workflow, while `change` and `openflowkit-ops` provide supporting workflows.
The complete graph and owning scripts are recorded in `skills/change/stages.json`.

## Parcel worked example

Parcel is a fictional delivery pilot with one depot and about 300 parcels daily.
Its worked change lets recipients collect parcels at pickup points after a missed delivery.
Read the design, records and walkthrough in `skills/change/examples/parcel/README.md`.

The example covers all 24 stages in the graph, including the interface contract and the stage without an owning script.
The runner verifies the baseline, traces CR-1 to the slice 2 addendum, and folds it with zero record failures.
Run it without diagram tooling:

```sh
python3 skills/change/examples/parcel/run_example.py --no-draw
```

Omit `--no-draw` to generate and verify the drawings as part of the fold.

## Development and release checks

From a complete checkout:

```sh
python3 -m pip install '.[dev]'
PYTHONDONTWRITEBYTECODE=1 python3 scripts/release-check.py --tests --example
```

The release checker validates metadata for all 28 skills and runs each public pytest file separately.
Separate processes avoid collisions between stage test module names.
Stage entrypoints declared in `skills/change/stages.json` are excluded from pytest discovery.
It also checks licensing, notices, installation text and private-content exclusions.
The private source README retains a repository token until export fills it.
The CI workflow checks the filled public repository.
See `CONTRIBUTING.md` for contribution and verification instructions.

## License

MIT. See `LICENSE` and `NOTICE` for licensing and attribution.
Product names and logos belong to their owners and show compatibility only.
