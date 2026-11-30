# Sources

The G-1 rules `UC.R01` to `UC.R47` come from the c1v standard at commit `cfa37cd7`. The check never opens a c1v checkout.

The `guide_row` of each rule in a report is the rule ID. The line of the c1v file that a rule came from stays in the private files of the maintainer.

## Local copies

Both copies are the generated c1v schemas, unedited. The report `sources` carries the path, the commit and the hash of each copy. `UC.R01` to `UC.R14` take one property each from the first copy. `UC.R16` takes the required list of the second.

| Copy | SHA-256 |
|---|---|
| `references/enhanced-use-case.schema.json` | `f4692b675792acca7d3b64f5bbbe360b048a7663f71d7909823c696a3d324af8` |
| `references/use-case.schema.json` | `929dcf7d3528af73fe65a5c2576d0fe324cefe1fd60b790e9f52356169e148ec` |

`stage_contract.zod_view` drops the unknown-key rule before it validates one property. The constants of the other rules are in `scripts/use_cases.py`.

## What the rules read

- A use case is a numbered process box in an actor frame of a listed page, or a non-retired `use_case` record. A revise record replaces the fields of the box with the same ID, and a retire record removes the use case.
- An actor is the architecture box of such a frame, or a non-retired `actor` record.
- A presence rule looks for a c1v field name in a record body. A box holds only its label, so a use case with no record fails `UC.R02` to `UC.R14`.
- `UC.R42` judges the connectors between two use case boxes. An ellipse, or a box whose label starts with its number, is a use case box. A gate or a note is not.
- `UC.R20` and `UC.R28` ask for a data file that a canvas cannot hold, so they fail with `no data file: the canvas holds no <field>`.
- `UC.R44` and `UC.R45` need `--upstream context-diagram=<copy>`. Without it they report not run.
- Rows with no rule are `UC.R15`, `UC.R23` to `UC.R27` and `UC.R33`. `UC.R15` asks for a closed object, which the contract's schema rule does not allow. The others read optional fields, or fields with a default.
