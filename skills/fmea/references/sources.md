# Sources

The register contract follows the c1v standard at commit `cfa37cd7`. No earlier hand-built register is an input or an authority.

The `guide_row` of each rule in a report is the rule ID. The c1v line that a rule came from stays in the private files of the maintainer.

## Local copies

| Copy | SHA-256 |
|---|---|
| `fmea-early.schema.json` | `9022d4c9cd523dee3229956f01c21956a4ffbaddd1e5285445c50b2b33b2ca55` |
| `fmea-residual.schema.json` | `3214c407ad0f4b1459ce25b44a22281f10b2ce8488217c859677e57a2f566a4d` |

Both are prd copies. They depart from c1v cfa37cd7 by the edits of 2026-11-17. The contract `check` writes the commit and the early schema hash into the report `sources`. After a change upstream, copy the new generated file, record its hash here and rerun `scripts/test_fmea.py`.

The schema refuses unknown fields, so the build writes two files. `fmea-early-v1.json` holds only schema fields. `fmea-evidence.json` holds the rest, keyed by row id: source, exchanges, basis sentences, owner words and revision history.

## Target kinds and the schema

The schema knows three target kinds: `function`, `interface` and `data_flow`.

- A `function` target has the target kind `function` and an ID of the form `F.N.N`.
- An `interface` target has the target kind `interface` and the cell ID of the pinned chart. The evidence file keeps the exchanges and the FFBD arrows.
- An `external` target becomes a `data_flow` target with the `DE.NN` that the exchange carries. The evidence file keeps the `EXT-NN` ID, the actor and the direction.
- A `loop` target becomes an `interface` target with the first cell of the loop. The evidence file keeps the loop ID, the route and every hop.

Each register row also carries its source in `notes`, so a reader of the strict file can see where the row comes from.

## The rating scales file

The scales file has the shape of the c1v `fmea_rating_scales.v1` document: severity 1 to 4, likelihood and detectability levels, and the RPN bands. Its severity wording describes the c1v product. Each project supplies its own scales file, with severity bands in its own consequences and a `baseline`. The likelihood and detectability wording carries over unchanged.

## Method notes

Method notes of the c1v standard shape the rows. They cover the cause, failure and effect chain of a row, the scales and the RPN product, and detectability as its own column outside the RPN.
