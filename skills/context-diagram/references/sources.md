# Sources

The G-1 rules `CTX.R01` to `CTX.R34` come from the c1v standard at commit `cfa37cd7`. The check never opens a c1v checkout, and this folder holds no copy of a c1v file.

The `guide_row` of each rule in a report is the rule ID. The line of the c1v file that a rule came from stays in the private files of the maintainer.

## What the rules read

Stage 1 is JSON-first. The authoritative data file is `plans/system-design/context-model.json` under schema `prd.context-model.v1` (with `system`, `externals`, and top-level `interactions`). `scripts/context_diagram.py` reads the JSON copy through `skills/change/scripts/prd_scope_model.py`, normalizing legacy `category` and `direction` keys to `kind` and `dir` at the read boundary.

Drawings (`context-diagram-<stamp>.openflow.json` stamped with `source_sha256`) are optional generated views built from `context-model.json` by `context_diagram.py draw`, never the source of truth.

- **JSON rules** (`CTX.R07` to `CTX.R13`, `CTX.R17` to `CTX.R20`, `CTX.R23` to `CTX.R25`) validate `system`, `externals` (including `CTX.R19`'s 6 to 20 external count), and `interactions` directly from `context-model.json`.
- **Visual rules** (`CTX.R15`, `CTX.R16`, `CTX.R21`, `CTX.R22`, `CTX.R26`) inspect the OpenFlowKit scene passed via `--drawing <drawing.openflow.json>` (or bound automatically by `Gate.measure` when a drawing with a matching `source_sha256` exists). When no drawing is passed (for example under `--no-draw`), each visual rule reports `not_run` cleanly instead of failing.
- **No-rule rows (`NO_RULE`)**:
  - `CTX.R01`, `CTX.R02`, `CTX.R03`, `CTX.R27`, `CTX.R29`, and `CTX.R31` target hosted-only metadata fields that `prd.context-model.v1` does not carry.
  - `CTX.R04`, `CTX.R05`, `CTX.R06`, `CTX.R14`, `CTX.R28`, `CTX.R32`, `CTX.R33`, and `CTX.R34` cover optional fields in the source schema.
  - `CTX.R30` requires a human reader to distinguish an adjective from a thing.
