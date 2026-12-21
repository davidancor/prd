# The FMEA spec

`init` writes `prd.fmea-spec.v1` with one empty row per target. You fill the rows. The script derives everything else.

## Top level

| Field | Who writes it | Contents |
|---|---|---|
| `inputs` | `init` | Paths to the N² chart, FFBD, data flows and rating scales, relative to the spec. |
| `source_hashes` | `init`, `add` | SHA-256 of each input. A changed input fails K1 until `add` moves the spec. |
| `rulings_file` | `init --rulings` | The project file that holds the owner's rulings in his words. |
| `baseline` | you, before any score | Stage, volume, client count and the controls that exist today. Copied from the scales file when it has one. |
| `rows` | you | One failure mode each. |
| `gaps` | you | `{kind, ref, exchange, reason}` for a target you cannot write a row for yet. A gap is reported and never passes. |
| `no_credible_failure` | you | `{kind, ref, exchange, baseline_sentence}` for a target with no credible failure. The sentence is copied from `baseline`. See `row-test.md`. |
| `reviews` | `review` | One entry per applied review file. |

## A row

```json
{
  "id": "FM.09",
  "target": {"kind": "interface", "ref": "IF-03"},
  "exchanges": ["damaged, return to sender"],
  "failure_mode": "A damaged parcel is sent out for delivery, not back to the sender.",
  "potential_cause": "The hold flag is read when the route is assigned and not when the parcel is loaded.",
  "local_effect": "Deliver receives a parcel that Sort had marked for return.",
  "potential_effect": "The recipient receives broken goods and the sender pays for a second shipment.",
  "detection_method": "Compare parcels with a hold flag against the day's loading scans.",
  "candidate_mitigation": [{"summary": "Check the hold flag at the loading scan and refuse the load."}],
  "severity": 3, "likelihood": 2, "detectability": 3,
  "severity_basis": "S3: the parcel goes to the wrong place, which the scale puts in band 3.",
  "likelihood_basis": "L2: about 1 parcel in 300 is damaged, and the failure also needs a rescan between hold and load.",
  "detectability_basis": "D3: the mismatch sits in the loading log and shows in the next day's review."
}
```

`target.kind` is `function`, `interface`, `external` or `loop`. `ref` is the id in the pinned inputs: `F.2.1`, `IF-03`, `EXT-02`, `CL-1`.

`exchanges` exists only on interface rows. One cell can carry several exchanges: each control label and each direct data flow. `init` gives each its own row. A row may list two exchanges of one cell only when one failure breaks both.

Corrective action columns of the FMEA sheet: `candidate_mitigation` fills Planned fix. Once a corrective action is chosen, set `adjusted_severity` and `adjusted_likelihood` to the risk after it, and `corrective_action_effort`. The page then draws the second risk grid. `troubleshooting` overrides the detection method in the last column. The contract `check` requires it on every active row, rule `FMEA.R103`. It also reads `failure_effects`, a list of the effects, and `mmmme`, the cause source, which are the c1v names for what `local_effect`, `potential_effect` and `cause_source` hold. Rules `FMEA.R088` and `FMEA.R090` need them.

Optional fields: `controllability` (`preventable`, `recoverable` or `operator_owned`, read by `triage` and K15), `status` (`active`, `retired` with `retired_reason`, `checklist`, or `unresolved`).

`add` sets `status` to `unresolved` on a row whose cell pair left the chart. An unresolved row covers no target and fails K2 until you re-target it and set `active`, or retire it.

## The three basis sentences

A basis sentence names the score, then the fact that puts the failure in that band of the scale.

- Severity basis: the effect, matched to a band in the scales file.
- Likelihood basis: how often the failure happens under the stated baseline. Count the trigger, then the share of triggers where the defect bites. "Notices go out 300 times a day" is the trigger. The failure is the wrong number on a notice.
- Detectability basis: who or what sees it, and how soon. When the first signal is a customer, the scale says 4 or 5.

## The review file

`review` applies one file and records before, after and the words on each changed row.

```json
{
  "kind": "owner",
  "reviewer": "Business owner",
  "date": "2026-01-12",
  "changes": [
    {"id": "FM.14",
     "words": "this is unlikely. max we need is the driver app showing the number before sending.",
     "ruling_ref": "D-2",
     "set": {"likelihood": 1, "likelihood_basis": "L1: the number comes from the sender's order, so a wrong one needs a wrong order.",
             "candidate_mitigation": [{"summary": "The driver app shows the number before the notice is sent."}]}}
  ]
}
```

An independent review uses `note` in place of `words`:

```json
{
  "kind": "independent", "reviewer": "fresh reader", "date": "2026-01-12",
  "summary": "Read 21 rows against the chart. Four changed.",
  "row_ids": ["FM.01", "FM.02", "FM.03"],
  "changes": [{"id": "FM.02", "note": "The basis describes a customer report, which the scale rates 4.", "set": {"detectability": 4}}]
}
```

- `kind` is `owner` or `independent`.
- An owner change needs `words`, copied character for character. Put the same words in the rulings file before the build, or K10 fails. A spec started without `--rulings` takes the file from `review --rulings <file>`.
- A review that lowers `severity` or `likelihood` below its adjusted value lowers the adjusted value with it, and records that in the row history.
- `triage` records its words as the `owner_review` of each row it moves, so K10 compares them with the rulings file.
- An independent review lists every row it read in `row_ids`, including rows it did not change. K11 reads that list.
- A review cannot change `id` or `target`. Re-target a row with `add`, or retire it and write a new one.
