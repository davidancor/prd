# Sources

The G-1 rules `CTX.R01` to `CTX.R34` come from the c1v standard at commit `cfa37cd7`. The check never opens a c1v checkout, and this folder holds no copy of a c1v file.

The `guide_row` of each rule in a report is the rule ID. The line of the c1v file that a rule came from stays in the private files of the maintainer.

## What the rules read

A design holds no context diagram data file. The copy has `stage-files.json`, and `scripts/scope_model.py` opens the canvases that it lists.

- A presence rule looks for a c1v field name in the body of a record. A box on the canvas holds only its label, so a box with no record fails `CTX.R09` to `CTX.R13`.
- A content rule judges what the canvas shows: the label of a box or a connector, the frame, the shape, the colours and the counts.
- A rule about a field that a canvas cannot hold fails with the evidence `no data file: the canvas holds no <field>`. These rules are `CTX.R01`, `CTX.R02`, `CTX.R03`, `CTX.R27`, `CTX.R29` and `CTX.R31`.
- `CTX.R04`, `CTX.R05`, `CTX.R06`, `CTX.R14`, `CTX.R28`, `CTX.R32`, `CTX.R33` and `CTX.R34` have no rule, because the c1v field is optional. `CTX.R30` has none, because a script cannot tell an adjective from a thing.
