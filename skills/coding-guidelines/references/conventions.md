# Conventions

A guideline rule cites an upstream record when the design holds one: an NFR, a constant, a failure mode, a decision, a data flow, a form, an interface or a naming rule of the class model, data schema or API design.

A rule with no project source cites one convention from this list. The convention gives the reason for the rule. It gives no number. A number in a rule still comes from a constant, as rule `CG.R5` checks.

Rule `CG.R1` reads the IDs from the table below. An ID is never reused for another convention.

| ID | Convention | Fits a rule that |
|---|---|---|
| CV-1 | Each kind of name has one case style, and the style is the one that the language and its tools expect. | sets the case of file names, variables, types or environment variables |
| CV-2 | One fact has one name, from the place that stores it to the place that shows it. A layer does not rename it. | keeps a field name the same across the store, the payload and the page |
| CV-3 | Code that nothing uses is deleted, not kept. An unused import is the smallest case. | forbids unused imports, bindings or functions |
| CV-4 | A binding that never changes is declared as a constant, so the reader knows that it does not change. | requires a constant declaration for a binding that is never reassigned |
| CV-5 | A value has a stated or inferred type. An escape type that turns the type check off is not used. | forbids an explicit escape type or an implied one |
| CV-6 | A choice over a closed set names every member, so a new member is a compile or lint error and not a silent default. | requires an exhaustive switch or match |
| CV-7 | Each asynchronous operation that the code starts is awaited, or it is handed off on purpose with a visible mark. | forbids a promise or task that nothing awaits |
| CV-8 | Debug output does not ship in product code. Logs go through the named log levels. | forbids a debug print in product folders |
| CV-9 | A comment that turns a check off names the check and the reason. | forbids a bare suppression comment |
| CV-10 | The name of a test file tells the test runner and the reader that it holds tests. A helper file does not carry the test marker. | sets the name and folder of test files |
