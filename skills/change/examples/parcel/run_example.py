"""Run the whole prd:change workflow on the parcel example, from a clean copy.

  python3 skills/change/examples/parcel/run_example.py [--work DIR] [--no-draw]

Copies design/, change/ and links-spec.json into a new work folder, a temp folder by default.
Runs the real scripts of skills/change/scripts and the stage scripts named in skills/change/stages.json,
with the work folder as the working directory: baseline, the baseline check, impact, one delta per
stage, a drawing of each drawing stage, the trace check and the fold. Prints one line per step with
its exit code, then the counts of the new manifest.

Exit 1 before the first step when a stage owner is missing, apart from the two stages that have none, or
when a drawing stage's owner has no draw command.
Exit 0 only when the fold passes, no record rule fails, check.py passes on the new manifest, and
every drawing stage has a drawing in it. --no-draw skips the drawings and that last condition.
"""
import argparse
from dataclasses import dataclass
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(os.path.dirname(HERE))
SCRIPTS = os.path.join(SKILL, "scripts")
PRD_ROOT = os.path.dirname(os.path.dirname(SKILL))
STAGES = os.path.join(SKILL, "stages.json")

CR_ID = "CR-1"
CR_FILE = "change/change-request-CR-1-20260112T090000Z.json"
PLANS = "change"
PINS = ("change/change-report-CR-1.md", "change/design-index-CR-1.md")
# Stages whose answer to CR-1 includes regenerated files: NEW=the baseline file it replaces.
REGENERATED = types.MappingProxyType({
    "decomposition": ("change/regenerated/decomposition-plane-v1-2026-01-20.json=design/decomposition-plane-v1-2026-01-10.json",),
    "n2": (
        "change/regenerated/n2-chart-2026-01-20.json=design/n2-chart-2026-01-10.json",
        "change/regenerated/n2-spec-2026-01-20.json=design/n2-spec-2026-01-10.json",
    ),
    "fmea": ("change/regenerated/fmea-spec-2026-01-20.json=design/fmea-spec-2026-01-10.json",),
})
# The project inputs of the stage checks, passed to fold.py. The specs are the ones that expect UC04 and F.3.3.
STAGE_INPUTS = types.MappingProxyType({
    "data-flows": types.MappingProxyType({"spec": "design/inputs/data-flows-spec-20260110-cr1.json"}),
    "ffbd": types.MappingProxyType({"spec": "design/inputs/ffbd-spec-20260110-cr1.json", "page": "design/inputs/ffbd-20260110.md"}),
    "fmea": types.MappingProxyType({"scales": "design/inputs/rating-scales-20260110.json", "rulings": "design/inputs/rulings-20260110.md"}),
    "interface-matrix": types.MappingProxyType({"subsystem-map": "design/inputs/subsystem-map-20260110.json"}),
    "data-schema": types.MappingProxyType({"tooling": "design/inputs/tooling-20260110.json"}),
    "api-design": types.MappingProxyType({"tooling": "design/inputs/tooling-20260110.json"}),
    "interface-contract": types.MappingProxyType({"markdown": "design/interface-contract-20260110T090000Z.md"}),
    "coding-guidelines": types.MappingProxyType({"tooling": "design/inputs/tooling-20260110.json", "rule-catalog": "design/inputs/rule-catalog-20260110.json"}),
    "test-strategy": types.MappingProxyType({"tooling": "design/inputs/tooling-20260110.json"}),
})
# The stages that have no owner script yet. Every other stage must have one.
NO_OWNER = ("architecture-handoff",)
# The project inputs that a stage's draw command takes.
DRAW_INPUTS = types.MappingProxyType({"data-flows": ("spec",), "fmea": ("scales",)})


class RunFailed(Exception):
    def __init__(self, code=1):
        super().__init__(f"run failed with exit {code}")
        self.code = code


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class Run:
    def __init__(self, work):
        self.work = work
        self.n = 0

    def step(self, label, cmd):
        """Run one command in the work folder. Print its exit code. Stop the run when it fails."""
        self.n += 1
        r = subprocess.run(cmd, cwd=self.work, capture_output=True, text=True)
        print(f"{self.n:>2}. {label:<58} exit {r.returncode}", flush=True)
        if r.returncode != 0:
            self.fail(f"step {self.n} failed: {label}", r.stdout + r.stderr)
        return r.stdout

    def fail(self, why, output=""):
        print(f"\nFAIL: {why}")
        if output.strip():
            print(output.rstrip())
        print(f"work folder: {self.work}")
        raise RunFailed(1)


@dataclass
class _RunCtx:
    run: Run
    python: str
    sdoc: dict
    stages: list
    manifest: str
    no_draw: bool


def _require_owners(stages, python, draw):
    """Raise RunFailed before the first step when a stage owner is missing, or a drawing stage has no draw."""
    problems = []
    for stage in stages:
        script = os.path.join(PRD_ROOT, stage["script"])
        if not os.path.exists(script):
            if stage["id"] not in NO_OWNER:
                problems.append(f"{stage['script']}: the owner of {stage['id']} is missing")
        elif draw and stage.get("drawing"):
            r = subprocess.run([python, script, "draw", "--help"], capture_output=True, text=True)
            if f"{os.path.basename(script)} draw" not in r.stdout:
                problems.append(f"{stage['script']}: {stage['id']} has no draw command")
    if problems:
        print("FAIL: the example needs every stage owner\n" + "\n".join(problems))
        raise RunFailed(1)


def change(name):
    return [sys.executable, os.path.join(SCRIPTS, name)]


def _prepare_work(work_arg):
    if work_arg:
        work = os.path.realpath(work_arg)
        if os.path.exists(work) and (not os.path.isdir(work) or os.listdir(work)):
            print(f"refusing {work}: --work must be a new or empty folder")
            raise RunFailed(2)
        os.makedirs(work, exist_ok=True)
    else:
        work = os.path.realpath(tempfile.mkdtemp(prefix="parcel-example-"))
    shutil.copytree(os.path.join(HERE, "design"), os.path.join(work, "design"))
    shutil.copytree(os.path.join(HERE, "change"), os.path.join(work, "change"))
    shutil.copy2(os.path.join(HERE, "links-spec.json"), os.path.join(work, "links-spec.json"))
    os.makedirs(os.path.join(work, "merged"))
    print(f"work folder: {work}")
    return work


def _run_deltas(ctx):
    for stage in ctx.stages:
        sid, script = stage["id"], os.path.join(PRD_ROOT, stage["script"])
        records = f"change/records-{sid}.json"
        if sid in REGENERATED:
            regen = [x for g in REGENERATED[sid] for x in ("--regenerated", g)]
            ctx.run.step(f"{sid}: delta.py --regenerated", change("delta.py") + [
                "--manifest", ctx.manifest, "--cr", CR_FILE, "--stage", sid, "--records", records, "--out-dir", PLANS] + regen)
        elif os.path.exists(script):
            ctx.run.step(f"{sid}: {os.path.basename(script)} apply", [
                ctx.python, script, "apply", "--manifest", ctx.manifest, "--cr", CR_ID, "--records", records, "--out-dir", PLANS])
        else:
            ctx.run.step(f"{sid}: delta.py, no stage script", change("delta.py") + [
                "--manifest", ctx.manifest, "--cr", CR_FILE, "--stage", sid, "--records", records, "--out-dir", PLANS])


def _merged_copy(ctx, copies, sid):
    if sid not in copies:
        out = ctx.run.step(f"{sid}: merge.py", change("merge.py") + [
            "--manifest", ctx.manifest, "--stage", sid, "--cr", CR_FILE, "--out-dir", "merged"])
        copies[sid] = out.splitlines()[0].strip()
    return copies[sid]


def _run_drawings(ctx, drawing_stages):
    if ctx.no_draw:
        return
    copies = {}
    for stage in drawing_stages:
        sid = stage["id"]
        ups = [e["from"] for e in ctx.sdoc["edges"] if e["to"] == sid]
        flags = [x for u in ups for x in ("--upstream", f"{u}={_merged_copy(ctx, copies, u)}")]
        flags += [x for name in DRAW_INPUTS.get(sid, ()) for x in (f"--{name}", STAGE_INPUTS[sid][name])]
        script = os.path.join(PRD_ROOT, stage["script"])
        ctx.run.step(f"{sid}: {os.path.basename(script)} draw", [
            ctx.python, script, "draw", "--copy", _merged_copy(ctx, copies, sid),
            "--out", f"{PLANS}/{sid}-{stamp()}.openflow.json"] + flags)


def _run_fold(ctx):
    ctx.run.step("check.py, the trace of CR-1", change("check.py") + ["--manifest", ctx.manifest, "--cr", CR_FILE])
    fold = change("fold.py") + ["--manifest", ctx.manifest, "--cr", CR_FILE, "--out-dir", PLANS]
    fold += [x for pin in PINS for x in ("--pin", pin)]
    fold += [x for sid, values in STAGE_INPUTS.items() for name, value in values.items()
             for x in ("--stage-input", f"{sid}.{name}={value}")]
    out = ctx.run.step("fold.py, the gate and the new manifest", fold)
    new_path = out.splitlines()[0].strip()
    ctx.run.step("check.py, the new manifest", change("check.py") + ["--manifest", new_path])
    return new_path


def _print_summary_header(new_path):
    print(f"\nnew manifest: {new_path}")
    print("Legend: stage failures = rules the sample design leaves open; not run = checks skipped for missing inputs.")
    print("        record failures = broken change-trace records (must be 0); drawing = viewer scene recorded in manifest.")
    print(f"{'stage':<22} {'stage failures':>14} {'not run':>8} {'record failures':>16}  drawing")


def _print_summary_footer(ctx, new_path, reports):
    manifest_abs = os.path.join(ctx.run.work, new_path)
    reports_dir = os.path.dirname(next(iter(reports.values()))["path"]) if reports else os.path.join(ctx.run.work, PLANS)
    print(f"\nwork folder: {ctx.run.work}")
    print(f"manifest:    {manifest_abs}")
    print(f"reports:     {reports_dir}")
    print("\nPASS: CR-1 folded, zero record failures, the new manifest passes check.py"
          + ("." if ctx.no_draw else ", every drawing stage has a drawing."))


def _print_summary(ctx, new_path, drawing_stages):
    new = _read_json(os.path.join(ctx.run.work, new_path))
    reports, drawings = new["closed_changes"][-1].get("stage_reports", {}), new.get("drawings", {})
    _print_summary_header(new_path)
    record_failures, missing = 0, []
    for stage in ctx.stages:
        sid, sf = stage["id"], new["stage_failures"].get(stage["id"], {})
        rec = _read_json(reports[sid]["path"])["counts"]["record_failures"] if sid in reports else "-"
        record_failures += rec if isinstance(rec, int) else 0
        drawn = "yes" if sid in drawings else ("no" if stage in drawing_stages else "-")
        if stage in drawing_stages and sid not in drawings:
            missing.append(sid)
        note = ", not built" if sf.get("check_id") == "not-built" else ""
        print(f"{sid:<22} {sf.get('count', '-'):>14} {sf.get('not_run', '-'):>8} {rec:>16}  {drawn}{note}")
    if record_failures:
        ctx.run.fail(f"{record_failures} record failures in the stage reports")
    if missing and not ctx.no_draw:
        ctx.run.fail("no drawing in the new manifest for: " + ", ".join(missing))
    _print_summary_footer(ctx, new_path, reports)


def _execute(args):
    sys.path.insert(0, SCRIPTS)
    from gate import interpreter  # the Python that fold.py runs the stage checks with
    sdoc = _read_json(STAGES)
    python = interpreter(sdoc)
    stages = sorted(sdoc["stages"], key=lambda s: s["n"])
    _require_owners(stages, python, not args.no_draw)
    run = Run(_prepare_work(args.work))
    out = run.step("baseline.py, the link manifest", change("baseline.py") + ["--spec", "links-spec.json", "--out-dir", PLANS])
    manifest = out.splitlines()[0].strip()
    run.step("check.py, the baseline", change("check.py") + ["--manifest", manifest])
    run.step("impact.py, the stale stages and their briefs",
             change("impact.py") + ["--manifest", manifest, "--cr", CR_FILE, "--write-briefs", PLANS])
    ctx = _RunCtx(run, python, sdoc, stages, manifest, args.no_draw)
    drawing_stages = [s for s in stages if s.get("drawing")]
    _run_deltas(ctx)
    _run_drawings(ctx, drawing_stages)
    new_path = _run_fold(ctx)
    _print_summary(ctx, new_path, drawing_stages)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", help="an empty or new folder for the run. Default: a new temp folder")
    ap.add_argument("--no-draw", action="store_true", help="skip the drawings")
    try:
        _execute(ap.parse_args())
    except RunFailed as exc:
        sys.exit(exc.code)


if __name__ == "__main__":
    main()
