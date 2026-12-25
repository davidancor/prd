# prd

Version 0.15.0 provides 28 systems-engineering skills for Claude Code, Cursor, Codex and Gemini CLI.
Start with a system boundary and use cases, then build requirements, architecture, interfaces and verification artifacts.
Each stage writes files in your project and checks their trace links.

The stage graph has 24 entries, with 23 implemented owning scripts.
`architecture-handoff` is planned and has no owning script yet.
Its `NOT_BUILT` result remains visible in change reports.
The `change` skill checks records, upstream hashes and stage failures before folding a change.

## Using this? Tell us

prd is free and open source under the MIT license, so you do not have to ask before you use it or fork it.
If you do, [tell us what you are building](https://github.com/davidancor/prd/issues/new?title=We%20use%20prd%3A%20&body=Who%20or%20what%20team%20is%20this%20for%3A%0A%0AWhat%20you%20are%20building%3A%0A%0AWhich%20skills%20you%20use%20%28or%20a%20link%20to%20your%20fork%29%3A%0A). It opens a short public GitHub issue.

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
Set `PRD_PYTHON` when stage checks need a different Python executable.

### Claude Code

Run these commands inside Claude Code:

```text
/plugin marketplace add davidancor/prd
/plugin install prd@prd
```

The plugin retains the complete bundle.
Then run the onboarding command once, in a terminal and not inside Claude Code.
Run it from your project folder, and replace `prd-skills` with the path to the checkout from the install step:

```sh
python3 prd-skills/scripts/onboard.py
```

It asks which diagram viewer you want and whether you are building a new project or learning an existing one.
It writes `plans/system-design/prd-settings.json` in the project folder and prints your first skill.
Add `--project <folder>` to run it from another folder.

Invoke a skill through the plugin, for example `/prd:context-diagram`.
Skill instructions refer to sibling skills by their plain names.

### Cursor and Codex

Both clients discover project skills under `.agents/skills/`.
For a project without an existing `.agents/` folder, clone the complete bundle there:

```sh
git clone https://github.com/davidancor/prd.git .agents
python3 -m pip install ./.agents
python3 .agents/scripts/onboard.py
```

The last command asks the two onboarding questions and writes `plans/system-design/prd-settings.json` in the project folder.
Restart the client and inspect its discovered skills.
In Codex, invoke `$context-diagram`. In Cursor, select `context-diagram` from the available skills.
For an existing `.agents/` folder, use the scoped installer below instead of replacing that folder.

### Gemini CLI

Install the repository as an extension:

```sh
gemini extensions install https://github.com/davidancor/prd.git
```

Then run the onboarding command once.
Run it from your project folder, and replace `prd-skills` with the path to the checkout from the install step:

```sh
python3 prd-skills/scripts/onboard.py
```

It asks the two onboarding questions and writes `plans/system-design/prd-settings.json` in the project folder.
Add `--project <folder>` to run it from another folder.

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
python3 .agents/scripts/onboard.py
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
