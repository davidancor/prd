# Review rules: classes

These rules judge the classes and attributes of the class model, and the API operations each class answers. Each rule needs a reader. `design_review.py prepare` lists the records each rule reads, from the `Reads` line. The form of a rule is in `rules-names.md`.

The examples are about a made-up tool library, where members borrow tools.

## DR.C1 The class name says what it holds

- Test: The class name covers its definition, its records and its flows. A name for one part of what the class holds fails. A class that holds the fields of its parent fails too.
- Break: `Tool repair` holds each repair and each inspection after it. `Basket line` holds the basket-level `pickup_day`.
- Fix: Rename to `Tool service`. Add a `Basket` class that holds `pickup_day`, and keep one line in `Basket line`.
- Reads: `class-model:classes`

## DR.C2 A new class name was searched first

- Test: The `name_source` of a proposed class names a project word, a built table, a record name or a search of the code and the decision records. A proposed name with no such source fails.
- Break: `Tool custody` is proposed with no name source. The code already says `Loan`.
- Fix: Use `Loan`. Or record the search that found no word.
- Reads: `class-model:classes{status=proposed|partly built}`

## DR.C3 One fact has one owner class

- Test: No two classes hold one fact. A kind of one class that repeats another class fails. A field set that repeats the fields of another class fails.
- Break: `Tool` holds `last_inspection_result`, and `Inspection` holds the same result.
- Fix: Keep the result on `Inspection`. `Tool` reaches it through its association.
- Reads: `class-model:classes`

## DR.C4 No fields that serve one kind each

- Test: A class whose optional fields each serve one kind, one channel or one adapter is two or more classes. The finding names the kind each field serves.
- Break: `Notice` holds `sms_number` for text notices and `mail_address` for letters.
- Fix: Split into `Text notice` and `Letter notice`. Or move each field to a value object of its kind.
- Reads: `class-model:classes`

## DR.C5 Each kind is a kind of the class

- Test: Each kind value of a class is a kind of the thing the class names. A kind that another actor writes fails. A kind that never does what the class does fails.
- Break: `Loan` has the kinds `borrow`, `renew` and `reserve`. A reserve lends nothing.
- Fix: Move `reserve` to its own class, `Reservation`.
- Reads: `class-model:classes`

## DR.C6 A decision lives in the decision class

- Test: An attribute that holds an approval or a decision outcome sits on the class that owns decisions. Another class reaches the outcome through an association.
- Break: `Fee rule` holds `approval_state`, and the class `Decision` also holds the outcome.
- Fix: Drop `approval_state`. Decide the fee rule through a `Decision` record.
- Reads: `class-model:attributes`

## DR.C7 One word for one concept across attributes

- Test: One concept takes one attribute name across the model, such as who did a thing. A built column may keep its own name in `built_column`.
- Break: `checked_by`, `handled_by` and `staff_id` all name the staff member who acted.
- Fix: Name each one `actor`, and keep each built column in `built_column`.
- Reads: `class-model:attributes`

## DR.C8 An attribute does not repeat the class word

- Test: An attribute name does not repeat the name of its class. A built column may keep the repeat in `built_column`.
- Break: `Tool` has `tool_condition`.
- Fix: `condition`.
- Reads: `class-model:attributes`

## DR.C9 An amount names its unit

- Test: An attribute that holds an amount of money names its currency or minor unit, in the name or the type. A length of time names its unit.
- Break: `Deposit hold` has `amount: Integer` and no currency.
- Fix: `deposit_minor: Money`, with a `currency` attribute.
- Reads: `class-model:attributes{domain_type=Integer|Number|Money}`

## DR.C10 A moment is not typed as a date

- Test: An attribute that holds a moment, such as a reminder time, has a time type. A date holds a day only.
- Break: `Reminder.remind_at: Date`.
- Fix: `remind_at: Timestamp`. The fix lands in the flow that carries the field.
- Reads: `class-model:attributes{domain_type=Date}`

## DR.C11 A fixed set is not typed as text

- Test: A `Text` attribute whose values come from a fixed list is typed as an enum. `CM.R31` fails the case where the model or the built code holds the list. This rule judges the rest.
- Break: `Tool.size: Text` holds small, medium or large.
- Fix: `size: Enum:EN.tool_size`.
- Reads: `class-model:attributes{domain_type=Text}`

## DR.C12 A link is held once

- Test: An attribute does not hold a reference that an association of its class already holds.
- Break: `Return check` has an association to `Loan` and also `loan_number: Text`.
- Fix: Drop `loan_number`.
- Reads: `class-model:attributes`

## DR.C13 The attribute name says what it holds

- Test: An attribute name says what its value holds. A bare generic word, such as `flag`, `data`, `info` or `value`, fails. A whole collection named on the class of one member fails.
- Break: `Inspection.flag: Boolean`. `Shelf slot.shelf_map` holds the map of every slot.
- Fix: `passed: Boolean`. `position` on the slot.
- Reads: `class-model:attributes`

## DR.C14 No attribute from a generic store write

- Test: An attribute does not come from a generic store write: one flow that carries rows of several kinds, such as a `collection` and its `rows`. `DR.C4` judges fields that serve one kind each.
- Break: `Repair event` holds `bucket` and `payload` from a generic store write.
- Fix: Cite the flow that carries the repair, with `tool`, `fault` and `fixed_at`. The fix lands upstream in the data flows.
- Reads: `class-model:attributes`
- Context: `data-flows`

## DR.C20 An association role names a role

- Test: Each role of an association names the part the other class plays. A role that is a key column name, ending in `_id` or `_ids`, fails.
- Break: `Loan` to `Member` has the role `member_id`.
- Fix: `member`. The data schema names the key column.
- Reads: `class-model:associations`

## API operations of a class

The API resource of an operation is a class of the class model, so these rules sit with the classes.

## DR.C15 The auth scheme fits the caller

- Test: Each auth scheme of an operation fits each of its callers: a person, an agent run, a service or an outside system.
- Break: The supplier webhook uses the member session scheme.
- Fix: Give the webhook a signed request scheme.
- Reads: `api-design:operations`, `api-design:auth_schemes`

## DR.C16 The transport fits its cite

- Test: The transport of an operation is the one that its cited decision or tooling row gives.
- Break: Transport `gRPC`, with a cite of a decision that picks HTTPS and JSON.
- Fix: `HTTPS and JSON`. Or cite the decision that picks gRPC.
- Reads: `api-design:operations{transport=@nonempty}`

## DR.C17 A reason for no operation is true

- Test: Each exclusion, adapter call and non-API record gives a reason that its flow or interface bears out. That flow or interface carries no call of this API.
- Break: An exclusion says the return flow does not pass the API. The flow goes from the counter into the API.
- Fix: Give the flow an operation.
- Reads: `api-design:exclusions`, `api-design:adapter_calls`, `api-design:non_api_interfaces`
- Context: `data-flows`

## DR.C18 A built route has a design flow, or goes

- Test: Each built route with no design flow is adopted by the design through a flow, or marked for removal from the code.
- Break: The built route `GET /v1/debug/loans` has no flow.
- Fix: Mark it for removal. Or add the flow it serves.
- Reads: `api-design:operations{built_at=@nonempty}{trace.flows=@empty}`

## DR.C19 A built route takes the fields its handler reads

- Test: The request fields of a built operation equal the fields its handler reads. A field on one side only fails.
- Break: The design sends `fee`, and the handler reads `fee_minor`.
- Fix: Rename the design field to `fee_minor`. Or change the handler under its own build row.
- Reads: `api-design:operations{built_at=@nonempty}`

## Moved to a stage check

A script judges these. The review does not repeat them.

| What a review asked | Stage rule that owns it |
|---|---|
| The operations of a class write attribute sets that join up | `CM.R30` |
| A kind does not select more content shapes than the limit | `CM.R29` |
| A `Text` attribute is not a set that an enum or a built check list holds | `CM.R31` |
| An association is not the inverse of another | `CM.R12` |
| A value object has fields | `CM.R27` |
| A new class name does not repeat another class name | `CM.R22` |
| A GET does not write a record. The fix of an `API.R29` failure names the split | `API.R29` |
| Each operation cites an interface, or gives a reason | `API.R32` |
| Each response has a schema with fields | `API.R14` |
| One resource word for one class | `API.R39`, `API.R40` |
