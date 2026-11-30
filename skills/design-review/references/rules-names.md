# Review rules: names

These rules judge the names of functions, class operations and API operations. Each rule needs a reader. `design_review.py prepare` lists the records each rule reads, from the `Reads` line.

The examples are about a made-up tool library, where members borrow tools.

## Form of a rule

- `Test` is the one test the reader applies to each record of the rule.
- `Break` and `Fix` are one made-up example.
- `Reads` names each `<stage>:<kind>` the rule judges. A filter in braces keeps only the records whose field holds one of the values. `@nonempty`, `@empty` and `@sql-reserved` are the named filters of `checks.md`.
- `Context` names an input the reader needs beside the rows, such as `data-flows`. Without it the rule does not run.

## DR.N1 One word for one act

- Test: Two names use two words for one act or one thing. The rule fails both names.
- Break: `Join at the desk` and `Sign up in the app` name one act.
- Fix: One word for both names: `Join at the desk` and `Join in the app`.
- Reads: `class-model:operations`, `decomposition:functions`, `api-design:operations`

## DR.N2 One meaning for one word

- Test: One word means two acts or two things in two names. A word the project defines keeps its defined meaning.
- Break: `Check the returned drill` inspects a tool. `Check out a drill` lends it.
- Fix: `Inspect the returned drill` and `Check out a drill`.
- Reads: `class-model:operations`, `decomposition:functions`, `api-design:operations`

## DR.N3 The verb says what happens

- Test: The verb of a name says what the call does. `Manage`, `Handle`, `Process` and `Analyze` fail, unless the name covers one record and its flows show each act.
- Break: `Process late fees`.
- Fix: `Charge each late fee`.
- Reads: `class-model:operations`, `decomposition:functions`, `api-design:operations`

## DR.N4 The name names the job, not the way

- Test: A name holds no tool, vendor, adapter or path of the job. Two ways of one job joined by "or" fail. A place the caller picks may stay.
- Break: `Print the tool label with the label printer app`. `Lend a tool from the desk or from the locker`.
- Fix: `Print the tool label`. `Lend a tool`.
- Reads: `class-model:operations`, `decomposition:functions`, `api-design:operations`

## DR.N5 The name shows each side effect

- Test: Each write to an outside system or to a second record that the flows show is in the name. Otherwise the flow moves to the function that owns it. A second record is another row: a new row of another kind counts. An update of the operation's own row does not.
- Break: `Order a spare part` also books the repair slot at the workshop, as its flow shows.
- Fix: `Order a spare part and book the repair slot`. Or move the flow to `Book a repair slot`.
- Reads: `class-model:operations`, `decomposition:functions`
- Context: `data-flows`

## DR.N6 One job per name

- Test: A name holds one job. Two actors, two triggers, or a decision between two acts make two jobs. One verb over a list of objects is one job, and so are inverse acts on one record.
- Break: `Inspect the returned tool and charge the damage fee`. Staff inspect, and the member pays days later.
- Fix: Split into `Inspect the returned tool` and `Charge the damage fee`. Or keep one name that fits one job and record why.
- Reads: `class-model:operations`, `decomposition:functions`
- Context: `data-flows`

## DR.N7 The project word

- Test: A name uses the word the project gives for its thing. A class name, a vocabulary word or a decision record is a project word. The resource word of an API operation says what its class holds.
- Break: The vocabulary holds `Loan`, and a function is named `Check out a rental`.
- Fix: `Check out a Loan`.
- Reads: `class-model:classes`, `class-model:operations`, `class-model:vocabulary`, `decomposition:functions`, `api-design:operations`

## DR.N8 No noise and no aside

- Test: A name holds no word that repeats another word of the name or a project word. A name holds no aside, such as "including".
- Break: `Count and tally the stock count`. `Send the reminder, which goes out by text`.
- Fix: `Count the stock`. `Send the reminder`.
- Reads: `class-model:operations`, `decomposition:functions`

## DR.N9 The name reads one way

- Test: A name has one reading. A word that reads as a noun or a verb fails. A phrase that can attach to two words fails.
- Break: `Log repair and order`. `order` reads as a noun or a verb.
- Fix: `Log the repair and the parts order`.
- Reads: `class-model:operations`, `decomposition:functions`

## DR.N10 The operation name says what it does to its class

- Test: A class operation name and an API `operation_id` say the effect on the class that owns them. A function name copied onto several classes fails on each class where it says another effect.
- Break: The class `Deposit hold` has the operation `Check out a Loan`. The API names a tool return `postLoanWrite`.
- Fix: `Place the deposit hold`, and `recordToolReturn`.
- Reads: `class-model:operations`, `api-design:operations`

## DR.N11 The summary speaks the use case

- Test: The summary of an API operation says what the call does in the words of the use case it cites. A count of merged flows is not a summary.
- Break: `Loan write, merged from 3 flows`.
- Fix: `Record the return of a borrowed tool`.
- Reads: `api-design:operations`

## DR.N12 An error says what to do next

- Test: The meaning of each API error tells the caller what went wrong and what to do next.
- Break: `The request failed.`
- Fix: `The deposit hold is already released. Read the Loan again, then retry.`
- Reads: `api-design:errors`

## Moved to a stage check

A script judges these. The review does not repeat them.

| What a review asked | Stage rule that owns it |
|---|---|
| An `operation_id` is camelCase | `API.R8` |
| One owner class for each function | `CM.R15` |
| Each function that writes a record has an operation | `CM.R16` |
