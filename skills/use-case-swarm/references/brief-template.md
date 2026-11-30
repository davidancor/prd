# Brief template

Every worker reads one brief. Write it once as `BRIEF.md` in the session scratchpad. Copy the template at the end of this file, fill each `<placeholder>`, and send no worker a half-filled copy.

## How to fill it

### Quote the user, never paraphrase

- Copy the user's message into "The job" word for word. Keep typos, slang and run-ons.
- Copy each example into its own numbered quote. Keep the user's numbering. Number unnumbered examples in order and say so.
- If the user called the examples samples, quote that. Workers then also cover every step the base frames model.
- Quote what the user said about the base frames, such as which frames to treat as the base.
- If the user names a document loosely, such as "the audit", list every file that term could mean. Do not pick one.

### Pull rulings with citations

- Search the user's memory index and the repo's plan, wargame and decision files for rulings on this topic.
- Open each file before you cite it. A line in `MEMORY.md` is an index entry, not a source.
- Write each ruling as the user's own sentence plus `path:line`. For a ruling given in this conversation, cite the date.
- A ruling beats analysis. Workers follow it and do not reopen it.
- If a base frame breaks a ruling, add a line that says so. Workers then do not copy the frame's wording.

### Cut the slices

- Cut one slice per function the user named. One worker owns one slice. Number workers from 1.
- Place every user example in at least one slice. If an example spans two slices, name each worker's half.
- Give each base use case one owner. List the numbers in the table.
- Name a late addition from the user as its own slice with a new worker number. Do not fold it into a running slice.
- For a late slice, add the row and quote the user's sentence under the table. Tell running workers which use cases moved.

### Verify before you send

- Run `ls` on every path in the brief. A missing path is an error in the brief.
- Check every skill name against the skills folder of the plugin that ships it.
- Open every `path:line` you cite. Never copy a line number from a memory note.
- Never cite a memory-file slug as fact. A row id or name in a memory note is a lead. Confirm it on disk or label it "unverified".
- Check each use case list and extend list in the brief against the base frame text at the bottom.

The 2026-11-08 brief shipped five errors of these kinds.

### Canvas and files

- Save the canvas to a timestamped snapshot before any worker starts, as `merge-and-draw.md` describes. Put that path in the brief.
- Append the base frame DSL last. Read each frame with `get_diagram` and paste the `dsl` field unedited.
- Give every worker absolute output paths in the scratchpad. Workers write nowhere else.
- Name the temp root that holds the scratchpad, such as `/private/tmp/claude-501`. The stray-file check in `worker-contract.md` needs it.

## Template

````markdown
# Swarm brief: <frame title>, <date>

Read this whole file before any other file. Then read the files in "Read next". Then do your slice.

## The job, in <user>'s words

<user>, <date>, on the "<frame title>" frame `<frame id>`:

> <the user's message, verbatim>

<Quote any scope words the user gave, such as "these examples are not conclusive".>

<user>'s examples, verbatim:

> 1) <example 1, verbatim>
> 2) <example 2, verbatim>
> <continue to the last example>

Then: "<what the user said about the base frames, verbatim>". Those frames are the base. Their DSL is at the bottom of this file.

## Rulings that bind every worker

- <Ruling in the user's own words>. Source: `<path>:<line>`.
- <Ruling given in this conversation>. Source: <user>, <date>.
- <Base frame conflict, if any. The frame says X, the ruling says Y. Use Y.>
- If the user names a function, model it. Do not cut scope.
- Code that is missing is a build gap. Say "not built", never "wrong".

## Read next, in this order

1. `<absolute path>`. <What it holds. When written, from `ls -l`.>
2. `<absolute path>`. <What it holds. When written.>
3. `<absolute path>`. <What it holds. When written.>
4. The repo files named in your slice.

<The user's term "<term>" means one or more of items <a> to <b>. Cite whichever you use by path.>

## Slices

| Worker | Slug | Function | Examples covered | Base use cases owned | Report path | DSL path |
|---|---|---|---|---|---|---|
| 1 | `<slug>` | <function> | <example numbers> | <use case numbers> | `<scratchpad>/worker-1-<slug>.md` | `<scratchpad>/worker-1.ofk` |
| 2 | `<slug>` | <function> | <example numbers> | <use case numbers> | `<scratchpad>/worker-2-<slug>.md` | `<scratchpad>/worker-2.ofk` |
| <n> | `<slug>` | <function> | <example numbers> | <use case numbers> | `<scratchpad>/worker-<n>-<slug>.md` | `<scratchpad>/worker-<n>.ofk` |

<Boundary notes. Example <k> splits. Worker <a> owns <first half>. Worker <b> owns <second half>.>

<Late addition, if any. Worker <n> was added after the others started. <user> said: "<verbatim>". Worker <n> owns <use case numbers>, which moved from worker <m>.>

Write only the two paths in your row. Read the target repo and never write to it.

## What every worker returns

Follow `<this skill's base directory>/references/worker-contract.md`. It sets the step table, the DSL slice format, the verdict word and the scope rule.

## Writing rules

- Every sentence and every list item has 20 words or fewer. A paragraph has 6 sentences or fewer.
- A list has 5 items or fewer. Split a longer list or use a table.
- No semicolons, no contractions, no em dashes, no en dashes. Use periods or commas.
- Wrap every path, filename, command, frame id and DSL keyword in backticks.
- No AI or Claude attribution. No metaphors. Name the literal thing. Use active voice.

## The base frames, DSL

Saved before the swarm at `<snapshot path>`. The text below is what the frames say.

### Frame `<frame id>`, <title>

```
<DSL from get_diagram, unedited>
```

### Frame `<frame id>`, <title>

```
<DSL from get_diagram, unedited>
```
````
