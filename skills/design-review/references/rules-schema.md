# Review rules: schema

These rules judge the tables and columns of the data schema. Each rule needs a reader. `design_review.py prepare` lists the records each rule reads, from the `Reads` line. The form of a rule is in `rules-names.md`.

The examples are about a made-up tool library, where members borrow tools.

## DR.S1 One decision in one table

- Test: An approval or decision outcome is stored in the table that holds decisions. A copy of the outcome in another table fails.
- Break: `fee_rules.approval_state` sits beside the `approvals` table.
- Fix: Drop the column. Approve the fee rule through an `approvals` row.
- Reads: `data-schema:tables`, `data-schema:columns`

## DR.S2 One event in one table

- Test: No two tables record one event, each with its own status list.
- Break: `loan_events` and `loan_audit` both record each return, with two status lists.
- Fix: Keep one ledger, and drop the other table.
- Reads: `data-schema:tables`

## DR.S3 One state column per table

- Test: A table holds one state column at most. Two state columns with different value lists hold two things.
- Break: `tools` has `state` and `phase`, with two lists.
- Fix: Split the table. Or merge the two lists into one column.
- Reads: `data-schema:tables`

## DR.S4 One column name for one concept

- Test: One concept takes one column name across the tables, such as who did a thing. A built column keeps its name until a build row changes it.
- Break: `checked_by`, `handled_by` and `staff_email` all name the staff member who acted.
- Fix: One actor column, in one format, on each table.
- Reads: `data-schema:columns`

## DR.S5 A moment is a timestamp

- Test: A column that holds a moment has a timestamp type. A date holds a day only.
- Break: `reminders.remind_at date`.
- Fix: `remind_at timestamptz`.
- Reads: `data-schema:columns{sql_type=date}`

## DR.S6 A period or a time of day is typed

- Test: A period is two dates or a range type, not free text. A time of day has the type `time`.
- Break: `loans.term text` holds "two weeks from pickup". `desk_hours.open_time text`.
- Fix: `starts_on date` and `ends_on date`. `open_time time`.
- Reads: `data-schema:columns{sql_type=text|varchar*|char*}`

## DR.S7 A table of several kinds has a kind column

- Test: A table that holds rows of several kinds has a kind column, so that each kind can require its own fields. A table where every field is optional for that reason fails.
- Break: `events` holds loans, repairs and reviews, and each column is null.
- Fix: Add `event_kind`, with a check for each kind. Or split the table.
- Reads: `data-schema:tables`

## DR.S8 No SQL reserved word as a name

- Test: No table or column name is an SQL reserved word.
- Break: `labels.user`.
- Fix: `printed_by`.
- Reads: `data-schema:tables{name=@sql-reserved}`, `data-schema:columns{name=@sql-reserved}`

## DR.S9 A list is rows, not a JSON column

- Test: A JSON or array column holds one value or one value object. A list of items that the design reads or counts one at a time is a child table.
- Break: `loans.items jsonb` holds each tool of the loan.
- Fix: A `loan_items` table, one row for each tool.
- Reads: `data-schema:columns{sql_type=json|jsonb|*[]}`

## DR.S10 An event names its subject

- Test: An event table holds a key to the record that the event is about.
- Break: `repair_events` has no tool key.
- Fix: Add `tool_id`.
- Reads: `data-schema:tables`

## DR.S11 A natural key is unique

- Test: A column that names one real thing, such as an outside ID, a URL or a slug, has a unique index or constraint. The reader decides which column is natural.
- Break: `tools.serial_number` has no unique index.
- Fix: Unique on `(shop_id, serial_number)`.
- Reads: `data-schema:tables`

## DR.S12 Each table is needed

- Test: A proposed table holds rows that no other table, record or issued token already holds. `CM.R10` fails a class that no flow reads. This rule judges whether the rows need a table at all.
- Break: A proposed `label_prints` table, while each print is a line of the printer log the shop already keeps.
- Fix: Drop the table, and read the printer log.
- Reads: `data-schema:tables{status=proposed}`
- Context: `data-flows`

## DR.S13 A column does not copy its parent by name

- Test: A column does not copy a column of a table it references, under the same name. `DS.R24` and `DS.R25` find copies by key and by attribute only.
- Break: `loans.member_name` copies `members.member_name`.
- Fix: Drop the copy, and join on the key.
- Reads: `data-schema:columns`

## DR.S14 A write path has a duplicate guard

- Test: A table that an outside caller or a retry can write twice has a unique guard: an outside ID, a request key or a natural key. `DS.R26` judges the writes the class model gives. This rule judges the rest.
- Break: `stock_scans` from a barcode scanner has no unique scan ID.
- Fix: Unique on `(shop_id, scan_id)`.
- Reads: `data-schema:tables`
- Context: `data-flows`

## DR.S15 A key is required only when every row has its target

- Test: A key column is not null only when every valid row has a target. `DS.R19` fails a not-null addition with no default. This rule reads the meaning.
- Break: `loans.deposit_hold_id` is not null, and a free loan holds no deposit.
- Fix: Make the key nullable. Or give free loans their own table.
- Reads: `data-schema:columns{nullable=false}{association_ref=@nonempty}`

## DR.S16 A personal-data tag fits what the column holds

- Test: A column tagged as personal data holds data about a person. A secret name, a key or a code tagged so fails.
- Break: `printers.api_key_name` is tagged sensitive personal data.
- Fix: Tag it `none`. It names a secret. It holds no data about a person.
- Reads: `data-schema:columns{pii_class=direct|indirect|sensitive}`

## Moved to a stage check

A script judges these. The review does not repeat them.

| What a review asked | Stage rule that owns it |
|---|---|
| The DBML parses with the real parser | `DS.R18` |
| Every column a key, a Ref or an index names exists on its table | `DS.R21` |
| No not-null addition to a built table without a default | `DS.R19` |
| Every built constraint is kept: unique, check, not null, keys | `DS.R20` |
| A key column is the target table in the singular plus `_id` | `DS.R22` |
| No two tables hold keys to each other | `DS.R23` |
| No table holds a key that its parent table already holds | `DS.R24` |
| A table with a write path in the class model has a duplicate guard | `DS.R26` |
| No foreign key crosses two databases | `DS.R27` |
| Each link across two stores names the check that replaces the key | `DS.R28` |
| Each table sits in the table group of its database | `DS.R16` |
| The DBML holds the counts and defaults of the JSON, identity included | `DS.R29` |
| A built check list equals the design enum | `DS.R17` |
| A table that no flow reads | `CM.R10`, which fails the class of the table |

## Not taken

| What a review asked | Why |
|---|---|
| The row policy a table names exists in the built database | The prd data schema holds no row policy field. A later security stage owns it |
| A key column has the type of the column it references | A script can judge it, and no stage rule does yet. It is proposed as a data schema check |
| A partial unique index shows in the DBML, not only as a note | The DBML form holds no partial index. The JSON holds it, and the review asked for a note in the header |
