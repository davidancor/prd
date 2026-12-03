# Contributing

Keep changes within one stage or shared contract when possible.
Read its `SKILL.md`, schema, checks and tests before editing.
Preserve record IDs, source hashes and existing artifact formats.
Canonical JSON is the source. Drawings and exports are derived views.

## Set up

Use Python 3.10 or later and install development dependencies:

```sh
python3 -m pip install '.[dev]'
```

Stage runtime dependencies are `jsonschema` and `openpyxl`.
The development extra includes pytest and parsers for skill frontmatter and package metadata.
Built-in diagram tests also need Node, `npx` and package access.
No live canvas connector is needed for data checks.

## Verify changes

Run a changed stage's public test file, then the release checker:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider scripts/test_release_check.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/release-check.py --tests --example
```

The release checker runs pytest files separately to avoid duplicate module names.
Stage entrypoints declared in `skills/change/stages.json` are excluded from pytest discovery.
Never run private fixtures in the public test suite.
The private source README keeps a repository token that export replaces.
A public candidate must contain the actual repository name. In the source checkout, the static checks apply the export allowlist and preview the public install lines.

## Skill entrypoints

Keep each `SKILL.md` below 200 lines.
Use a folder-matching lowercase hyphenated name and a concise routing description.
Include `license`, one-line `compatibility`, and string-valued `metadata.author` and `metadata.version` fields.
Keep descriptions within 1024 characters and bodies within 500 lines.
Use plain sibling skill names and portable executable names.

## Pull requests

Explain the changed behavior and list the checks you ran.
Add a focused regression test for changed validation or stage behavior.
Report missing inputs and unexecuted checks explicitly.
Run the Parcel example before reporting a passing fold.
Retain notices and describe the origin and license of new templates or reference material.
