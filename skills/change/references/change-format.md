# Change formats

Three files carry a change. The change request is written once. The impact report and the delta files are written by scripts.

## Change request, `prd.change-request.v1`

File: `change-request-<CR-n>-<YYYYMMDDTHHMMSSZ>.json` in the project plans folder.

```json
{
  "_schema": "prd.change-request.v1",
  "id": "CR-1",
  "title": "Parcel runs the depot intake, routing and billing services",
  "date": "2026-11-14",
  "words": [
    {"quote": "the owner's words, verbatim", "date": "2026-11-14", "source": "where they were said"}
  ],
  "design_calls": [
    {"id": "CR-1.a", "call": "one technical call the session made", "basis": "why, with a source"}
  ],
  "entry_stages": ["context-diagram"],
  "manifest": "/abs/path/change-links-<project>-<stamp>.json",
  "status": "open"
}
```

- `words` holds only the owner's verbatim words. A paraphrase goes in `design_calls`.
- `design_calls` are session calls. They are not rulings. Only the owner's words enter the Register.
- `entry_stages` is the most upstream stage the change touches. Add a second entry only when the change touches two stages that do not feed each other.

## Delta brief

`impact.py --write-briefs <dir>` writes `change-impact-<CR-n>-<stamp>.md`. It has one section per stale stage, in stage order. Each section names:

- the stage skill,
- why the stage is stale,
- the upstream files to read, baseline and delta,
- the stage's baseline files, which stay read only,
- the upstream change records to carry down.

Hand that section to the stage skill as its brief.

## Delta file, `prd.change-delta.v1`

File: `change-delta-<stage>-<CR-n>-<stamp>.json`, written by `scripts/delta.py`. Never write one by hand. The script pins the current hash of every upstream artifact.

```json
{
  "_schema": "prd.change-delta.v1",
  "cr": "CR-1",
  "stage": "data-flows",
  "upstream": [{"stage": "context-diagram", "path": "...", "sha256": "...", "pages": ["page-1"]}],
  "records": [
    {
      "id": "DE.158",
      "action": "add",
      "kind": "data_flow",
      "up": ["EXT.01", "CR-1"],
      "body": {"name": "Campaign send", "source": "P.6", "sink": "EXT.12"}
    }
  ]
}
```

The newest delta of a stage is that stage's answer to the change. To fix a delta, write a new one with every record, then rerun each stage below it.

## Records

| Field | Rule |
|---|---|
| `id` | The stage's own ID scheme, continued from the highest baseline ID. FR-0562 after FR-0561. A revised or retired record keeps its baseline ID. Each ID has one home stage in a change. A downstream record about an upstream ID gets its own ID, such as `ASG.FR-0562` for the handoff slice assignment of FR-0562. |
| `action` | `add`, `revise` or `retire`. A `revise` record holds the whole revised record in `body`, not a patch. Start the body from the newest version of that ID, not from the baseline file. `merge.py --stage <id>` without `--cr` writes that version. `check.py` T8 fails a body that drops a key. |
| `kind` | A short noun for the record, such as `use_case`, `data_flow`, `function`, `interface`, `failure_mode`, `requirement`, `form`, `decision`, `engineering_characteristic`, `slice_assignment`, `slice_plan`. |
| `up` | IDs this record comes from. Each is the change request ID, or an ID in a stage upstream of this one, baseline or delta. An ID in the same stage does not count. Upstream means an ancestor in `stages.json`, not an earlier number. Data flows is not upstream of use-case-behavior. |
| `body` | The record's content in the stage's own field names. A requirement has a `statement` and an `acceptance_check`. A failure mode has its ratings and their basis. |
| `slice`, `plan_path` | Slice plan records only. The slice must exist in the handoff. The plan file must exist before `delta.py` runs. `delta.py` adds `plan_sha256`. |

Use-case records also carry `canvas`: the saved `.openflow.json` path and the frame and node IDs drawn there. The canvas rule makes the saved canvas the only source of the use cases.

## What `check.py` proves

| Check | Fails when |
|---|---|
| P1 | A baseline artifact's bytes changed, or a file pinned by `fold.py` changed. Never edit a stage file in place. |
| P2 | A delta pins an upstream hash that is no longer current. |
| P3 | A stage is still stale, or an entry stage has no delta. |
| T1 | A record has no up-link, or an up-link names an ID in no upstream stage. |
| T2 | A record cannot reach the change request by its up-links. |
| T3 | A record reaches no slice plan through the records that cite it. |
| T4 | A slice plan record names a slice the handoff lacks, its plan file is missing, it has no `plan_sha256`, or the plan file changed after the delta. |
| T5 | An added ID already exists in its stage, or a revised or retired ID does not. A revise or retire whose merge target sets `strip_prefix` is judged by the element it lands on, in the list of that target. |
| T6 | One ID appears twice in the change. |
| T7 | A record added at a stage named in `must_be_cited_by` in `stages.json` is cited by no record of the named stage. Today: every new FR or NFR record needs a form-function record. Decisions are left out by the `ids` pattern. |
| T8 | A `revise` record, or an `add` that replaces an element under an upsert target, drops a key of the element it replaces. Only stages with `merge_targets` are checked. |
| C1 | The change request is already folded into the manifest. |
| C2 | A newer manifest of the project exists than the one given. Another change was folded from this base. Checked by `check.py --cr`, `fold.py` and `seed.py`. The `produced_at` inside each file decides. |
| B1, B2 | The baseline manifest has an unverified link or a baseline error. |

`check.py` proves trace and freshness only. It does not judge content. Each stage's own script judges content on a merged copy, and `fold.py` runs those checks as its gate. See `stage-contract.md`.

## Folded manifest

`fold.py` writes a new `prd.change-links.v1` manifest. Each changed stage gains its newest delta file as an artifact with `"kind": "delta"`. `pinned_files` lists the change request and each `--pin` file with its hash. `closed_changes` lists the change, its deltas and the superseded ones. `folded_from` names the manifest it came from. A folded delta's IDs are its record IDs, so the next change can cite them and cannot reuse them.

## Regenerated artifact

A delta can carry `regenerated`: a list of `{"path", "sha256", "kind": "regenerated", "replaces": [baseline paths]}`. `delta.py --regenerated NEW=OLD` writes it. During the change, the regenerated file stands in for the files it replaces. Downstream deltas pin it. Its IDs count for up-links. After `fold.py`, it is a stage artifact with `"kind": "regenerated"`.

Add `delta.py --absorbs-folded` when the generator read the stage's own folded deltas through `merge.py`. The entry then carries `"absorbs_folded": true`, and later merges skip every delta folded before it, and the delta of the same change that `fold.py` lists after it. Without the flag, folded deltas apply again on top of the regenerated file.

## Merged copy, `prd.change-merge.v1`

`merge.py` writes `merged-<stage>-<CR-n>-<stamp>/`. It is the `--copy` of the stage contract and a generator input. Never register it as a stage artifact. It holds:

- one file per JSON artifact of the stage, under the artifact's own name, with every record applied,
- `stage-effects.json`, when the stage has records that state an effect and hold no data,
- `stage-files.json`, for a stage with no merge target: its files with their hashes, and every record,
- `merge-provenance.json`: each source hash, each applied record, each record not merged, `change_records`, `errors` and `folded_errors`.

A record of the open change that cannot be applied stops the merge. A record of a folded change that cannot be applied goes under `folded_errors`, and `fold.py` counts it as a stage failure.

A merge target can set `strip_prefix`, so `ALC.FR-0515` lands on element `FR-0515`, and `mode: "upsert"`, so an add replaces an element that exists. A stage that holds rows under the IDs of another stage uses a prefix, because T6 allows a record ID once in a change. So an interface added in `n2` is `IF-43`, and its specification in `interface-matrix` is `IM.IF-43`. The other prefixed kinds are `IM.EXT-`, `IM.SF-`, `IM.CL-`, `DS.DB.` in `data-schema` and `ACC.TD-` in `acceptance-suite`. A record of a later stage that reads the specification cites `IM.IF-43` in `up`, the record ID as the delta holds it. T3 follows that cite to a slice. The other target forms are listed at the top of `scripts/merge.py`. The provenance lists absorbed deltas under `absorbed`.

## Writing records

- **Revise from the newest body.** A `revise` replaces the whole element. Run `merge.py --stage <id>` without `--cr`, copy the element, then edit it. Never start from the baseline file when a folded change touched the ID. T8 fails a body that drops a key.
- **Regenerate instead of hand-writing.** When a change moves many records, or fixes a generator, rerun the generator. Run `merge.py` on each upstream stage the generator reads. Point the generator at the merged copies. Write its output under a new timestamped name. Register it with `delta.py --stage <id> --regenerated <new file>=<baseline file it replaces> --records <records.json>`. Records stay optional, but each new ID still needs a record so T1 to T3 can trace it. `check.py` fails a regenerated file that changes after its delta. `fold.py` puts it in the stage in place of the file it replaces. Add `--absorbs-folded` when the generator read the stage's folded deltas, so they are not applied twice.
- **Records with no baseline ID.** Plane clusters, matrix cells and targets have no IDs in the baseline. Give the new record an ID with a stage prefix, such as `MAP.`, `REL.` or `TGT.`, and cite the IDs it joins. `merge_targets` in `stages.json` finds the element by its key fields.
- **FFBD arrows.** A function record carries its new arrows under `arrows` and the arrows it takes the place of under `replaces_arrows`. `merge.py` moves both into the top-level arrow list.
- **A stage the change does not alter** still gets one record of kind `stage_effect`, such as `EFF.n2.CR-12`, that says so and cites what it read. It keeps the trace whole.

## Stages with no owning skill yet

Plan 3 gives these two a skill. Until then:

- **Handoff.** Each new requirement and control gets a `slice_assignment` record with a slice ID from the handoff. The handoff merge target covers `requirements`, `controls` and `slices`.
- **Slice plans.** Write a new timestamped addendum per affected slice in the code repo plans folder. Do not edit the slice plan. Its record names the slice and the addendum path.
