---
name: change
description: Run a design change through the stage graph. Use for new actors, adapters, owner rulings, scope changes, impact analysis, stale artifacts and traced deltas. Check the fold before creating a new baseline.
license: MIT
compatibility: Python >=3.10 with jsonschema and the full skill bundle. Node and OpenFlowKit are optional. Any other viewer draws with Python alone.
metadata:
  author: David Ancor
  version: "0.16.0"
---

# Change

Before this stage, check that `plans/system-design/prd-settings.json` exists. If it is missing, ask the user two questions in chat: which viewer they want (`python3 "<this skill's base directory>/../../scripts/onboard.py" --help` lists them) and whether the project is `new` or `existing`. Then run `python3 "<this skill's base directory>/../../scripts/onboard.py" --viewer <answer> --mode <answer>`, adding `--custom-command "<command>"` for `custom`. An agent shell cannot answer a prompt, so never run `onboard.py` with no flags.

When this stage draws, it uses the viewer named in `plans/system-design/prd-settings.json`, which `<this skill's base directory>/../../scripts/onboard.py` writes. The environment variable `PRD_VIEWER` or the `draw` flag `--viewer` overrides that file. OpenFlowKit is the default.
Every other viewer works with no Node, and `draw` writes its native file beside the `.openflow.json`. The `openflowkit-ops` skill lists the viewers.
Keep stage JSON and the stage contract unchanged.

A change enters once, at the most upstream stage it touches. It leaves as records in every stage below that one. Each record cites where it came from and is cited by a record below it, down to a slice plan.

This skill owns four things: the manifest, the impact list, the trace check and the fold. It owns no stage content. Each stage has one owning script that applies, checks and draws its own records. The contract between the two is `references/stage-contract.md`.

The scripts own the hashes, the stale list, the trace check and the gate. You own the records. Never type a hash.

This follows configuration management. A change request gets an impact analysis over the trace links. Each affected baseline item gets a revision. Nothing is rewritten in place.

## Files

- `stages.json`. The stage graph, one place: each stage, its owning script, its check command, its edges and where its records merge.
- `references/stage-contract.md`. The calling form of every stage script, the check report, the copy hash and the fold gate. Read it before you run a stage script.
- `references/stage-report.schema.json`. The schema of a check report.
- `references/change-format.md`. The change request, delta brief, delta file and record format. Read it before you write a record.
- `scripts/baseline.py`, `impact.py`, `delta.py`, `merge.py`, `check.py`, `fold.py`, `seed.py`. Run them with `python3` from this skill folder.
- `scripts/stage_contract.py`. The shared code every stage script imports.
- `scripts/test_change.py`, `test_gate.py`, `test_stage_contract.py`. The tests.

## Steps

1. **Baseline.** Find the newest `change-links-<project>-*.json` in the plans folder. Run `check.py --manifest <it>`. PASS means the baseline is clean. With no manifest, write a links spec for the project. Copy the shape of `examples/parcel/links-spec.json`. Each link names the field inside the downstream file that records it. Then run `baseline.py --spec <spec> --out-dir <plans>`. A mismatch either becomes a declared `exception` with the reason, or the stage gets fixed by a change. Never hide it.
2. **Change request.** Write `change-request-<CR-n>-<stamp>.json`. Quote the owner word for word in `words`. Put each session call in `design_calls`. Set `entry_stages`.
3. **Impact.** `impact.py --manifest <m> --cr <cr> --write-briefs <plans>`. It lists the stale stages in order and writes one delta brief per stage.
4. **Each stale stage, in order.** Hand the stage's brief to the stage skill named in `stages.json`. That skill writes the records by its own method. Then run the stage's own script, named under `script` in `stages.json`:
   1. `<stage-script> apply --manifest <m> --cr <CR-n> --records <records.json> --out-dir <plans>`. It validates the records and writes the delta file. It refuses a stage whose upstream is still stale.
   2. `merge.py --manifest <m> --stage <id> --cr <cr> --out-dir <scratch>`. It writes the merged copy of the stage.
   3. `<stage-script> check --copy <merged copy> --report <scratch>/report.json`. Add `--upstream <stage>=<copy>` for each stage this one reads. Fix every failing `record` rule now, with a new delta.
   4. `<stage-script> draw --copy <merged copy> --out <plans>/<stage>-<stamp>.openflow.json`, when `stages.json` says the stage draws.

   A stage the project has no file of yet takes one of two paths. When the change gives it content, run the stage's `build` command and register the file with `delta.py --regenerated <file>`. When it does not, write one record of the kind `stage_effect` that says so.

   A stage whose script is not built yet takes `delta.py --manifest <m> --cr <cr> --stage <id> --records <records.json> --out-dir <plans>` in place of sub-step 1, and skips the other three.
5. **Trace check.** `check.py --manifest <m> --cr <cr>`. A T1, T2, T5 or T6 issue is fixed at the stage it names. A T3 issue is fixed one stage lower, where a record must cite the orphan. Write a new delta there, then rerun every stage below it, because their pins are now old. `check.py` proves trace and freshness. The stage checks prove content.
6. **Close.** Write the change report. List the stages, record counts, the check verdict, each stage's failure counts and open questions. New owner rulings go to the project Register with his verbatim words. Write a new timestamped design index. Never edit the old one.
7. **Fold.** `fold.py --manifest <m> --cr <cr> --out-dir <plans> --pin <change report> --pin <new index>`. It first refuses a stale base, C2: when a newer manifest of the project exists, another change was folded from this base. Start again from the newest manifest at step 3 and write the deltas against it. Then it runs `check.py`, then the check of every stage the change touched, and applies the gate:
   - G1: a stage check cannot run. Fix the input it names.
   - G2: a `record` rule fails. Fix the record with a new delta.
   - G3: a stage has more `stage` failures than before the change. Fix what the change broke.
   - G4: a drawn stage's data changed and no drawing matches. Run the stage's `draw` on the merged copy.
   - G5: a record matches no merge target, so no check can read it. A new record kind needs a target in `stages.json` first.

   It writes a new manifest. The manifest lists each stage's newest delta, the stage reports, the new failure counts and the drawings. It pins the change request, the report and the index. The next change starts from that manifest at step 1. A later edit to any pinned file fails P1.

## Stage failure counts

`fold.py` never needs a seed. It measures each stage before and after the change in the same run. To see the count of every stage with no change open, run `seed.py --manifest <m> --out-dir <plans>`. A stage whose script is not built counts one failure. The re-audit of a design requires zero.

A stage check that needs a project file takes it from the manifest. Set it once with `--stage-input <stage>.<name>=<path>` on `fold.py` or `seed.py`. `stages.json` lists the names under `inputs`.

## Rules

- Never overwrite, never delete, never edit a baseline artifact. Every output has a new timestamped name.
- A fix pass writes a new timestamped file and a new delta. It never edits a file it wrote before. This holds for hand-written files too: the change report, the index and the slice addenda. `delta.py` stores each addendum's hash, so T4 fails an edited addendum.
- One change request per change. Never a dated side plan that the stages cannot see.
- Stage content rules live in the stage skill and its script, never here. This skill and `stages.json` are the only places that know the stage graph.
- Business words come from the project vocabulary. Use the words the project already uses, not words this skill invents.
- Stop with `BLOCKED` when the manifest is missing and no links spec can be written, or when an upstream stage is stale.
