# The row test

Ask of each row: what can the product or a person do about this failure? The answer places the row.

| Answer | Disposition | Where the row goes |
|---|---|---|
| The product alone can stop it. | `controllability: preventable` | `triage` moves it to the build checklist. It also becomes a functional or interface requirement with an acceptance test. |
| The product cannot stop it and can resume or repair. | `controllability: recoverable` | It stays on the FMEA. It needs a defined resume path and a test of that path. |
| A person decides it, after the screen removes ambiguity. | `controllability: operator_owned` | It stays on the FMEA as a documented operator decision. Confirm first that no clearer screen or fresh input check removes the choice. |
| Another row has the same cause and the same control. | none | Keep one row and retire the other with `retired_reason`. |
| No failure is credible under the baseline. | none | Add a `no_credible_failure` entry. Write no row. |

Rows with cause `Method` move to the build checklist whatever their `controllability`.

## No credible failure

A target that no failure of the stated baseline can reach needs no row. Record it in the spec:

```json
{"kind": "loop", "ref": "CL-1", "exchange": null, "baseline_sentence": "Label printing, address check and signature capture are built and tested."}
```

- `baseline_sentence` is copied from `baseline`, character for character. When it is not part of the baseline, K3 keeps the target uncovered and says so.
- A covered entry counts as the target's row in K3. `check` and the check report list every entry, so the owner can read each one.
- Never write a row only to cover a target.

## Scores that K9 reads as a block

- More than half of the rated rows share one likelihood, and each of those rows rests it on an assumed percentage share, with at most four different shares between them.
- One `adjusted_basis` sentence sits on every rated row.

Rate each row from its own count of the trigger, and write the corrective action's effect for that row.
