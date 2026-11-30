# Sources

## The rules

Each review rule comes from one of these:

- Three hand reviews of one client design, made on 2026-11-17: the function names, the class model and the data schema.
- One file of rulings on where the three reviews collide and where each fix lands.
- The lists of rules that the worker reports of `prd:class-model`, `prd:data-schema` and `prd:api-design` left to this skill. Each skill's `references/checks.md` holds its list.

The trace of each rule to its review finding is in a private file that does not ship. No rule text names a book, an author or a smell ID. Every example is made up, about a tool library.

A review finding that a stage script can judge is not a review rule. Each rule file lists such findings under "Moved to a stage check", with the stage rule that owns each one.

## The check rules

`DR.K1` to `DR.K8` come from the plan step that added this skill. `DR.K0`, the schema rule, is added so a broken file fails one rule, not every rule.

## The SQL reserved words

The `@sql-reserved` filter holds the words marked reserved in the SQL standard and in the key word list of the Postgres manual. The list in `scripts/design_review.py` was written by hand for this skill.

## Fixtures

All fixture files are made by hand. None is copied from a client design.

| File | Holds |
|---|---|
| `scripts/fixtures/tools/class-model-v1-tools.json` | 3 classes, 7 attributes, 5 operations |
| `scripts/fixtures/tools/data-schema-v1-tools.json` | 3 tables, 10 columns |
| `scripts/fixtures/tools/api-design-v1-tools.json` | 3 operations, 2 errors, 1 auth scheme, 1 exclusion |
| `scripts/fixtures/tools/decomposition-functions-v1-tools.json` | 5 functions |
| `scripts/fixtures/tools/data-flows-v1-tools.json` | 5 flows, 2 processes, 2 externals, the context input |
| `scripts/fixtures/tools/design-review-v1-tools.json` | The findings: 12 findings, 2 collisions, one verdict for each rule |
| `scripts/fixtures/negative/unknown-rule.json` | A finding that cites `DR.N99`. Fails `DR.K1` |
| `scripts/fixtures/negative/quote-not-in-record.json` | A quote that the record does not hold. Fails `DR.K3` |
| `scripts/fixtures/negative/fix-in-output-file.json` | A fix that lands in the output file `schema.dbml`. Fails `DR.K4` |
| `scripts/fixtures/negative/collision-not-listed.json` | Two findings on one operation with two fix targets and no row. Fails `DR.K5` |
| `scripts/fixtures/negative/rule-with-no-verdict.json` | `DR.S2` has no verdict. Fails `DR.K6` |
| `scripts/fixtures/negative/reviewer-is-author.json` | The reviewer session wrote the stage files. Fails `DR.K7` |

When a rule text or a fixture file changes, the packet hash changes, and most tests fail. To refresh the fixtures:

1. Run `prepare` on the five files of `scripts/fixtures/tools/`, with the flags that `stage_args` in `test_design_review.py` passes.
2. Copy the `packet_sha256` it prints into the good findings file and the six negatives.
3. Set each `records_judged` to the row count of its rule in the new packet.

The tests build temp names such as `design-review-packet-<stamp>.json`, `design-review-report-<stamp>.json`, `design-review-findings-<stamp>.json` and `design-review-markdown-<stamp>.md` from one stamp.
