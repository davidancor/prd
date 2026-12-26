"""Run stage checks for fold.py and seed.py, and apply the gate rule of references/stage-contract.md.

A stage is checked through its 'check_command' in stages.json. This module never looks inside a stage.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import links as L  # noqa: E402
import stage_contract as SC  # noqa: E402
from merge import write_copy, EFFECTS  # noqa: E402

_DRAWING_INPUT_ERR = (
    "stage {sid}: input 'drawing' is resolved per copy by Gate.measure() "
    "and cannot be persisted in stage_inputs"
)
_GATE_INIT_KEYS = ("stages_path", "prd_root", "stage_inputs")


def has_pages(path):
    """True when the drawing file holds a scene with a nonempty list of pages."""
    try:
        with open(path, encoding="utf-8") as fh:
            pages = json.load(fh).get("pages")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(pages, list) and bool(pages)


def interpreter(sdoc):
    """The one Python that runs every check. PRD_PYTHON overrides stages.json."""
    override = os.environ.get("PRD_PYTHON")
    py = override or sdoc.get("interpreter") or sys.executable
    found = py if os.path.isabs(py) and os.path.exists(py) else shutil.which(py)
    if not found and not override:
        return sys.executable
    if not found:
        raise L.ChangeError(f"interpreter {py} from PRD_PYTHON does not exist.")
    return found


def _valid_pinned_drawing(prior, want):
    """Return prior when it matches copy hash, live file bytes, and points to a readable non-empty scene."""
    if not isinstance(prior, dict) or prior.get("source_sha256") != want:
        return None
    path, pinned_sha = prior.get("path"), prior.get("sha256")
    if not path or not os.path.isfile(path) or not isinstance(pinned_sha, str):
        return None
    try:
        live_sha = L.sha256_file(path)
    except OSError:
        return None
    if live_sha != pinned_sha or SC.drawing_source(path) != want or not has_pages(path):
        return None
    return prior


def _run_check_cmd(sid, cmd, report):
    """Run one stage check subprocess, load its report JSON, and validate its schema."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"{sid} check did not run: {exc}"
    if done.returncode not in (SC.PASS, SC.FAIL):
        last = (done.stderr.strip().splitlines() or done.stdout.strip().splitlines() or ["no output"])[-1]
        return None, f"{sid} check exited {done.returncode}: {last}"
    try:
        with open(report, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as exc:
        return None, f"{sid} check wrote no readable report: {exc}"
    problems = SC.report_problems(doc)
    if problems:
        return None, f"{sid} report breaks its schema: " + "; ".join(problems[:5])
    return doc, None


def merged_inputs(manifest, sdoc, stage_inputs):
    """The manifest's stage_inputs with new values on top. Refuses undeclared names and 'drawing'."""
    declared = {s["id"]: s.get("inputs", []) for s in sdoc["stages"]}
    out = {}
    for source in (manifest.get("stage_inputs") or {}, stage_inputs or {}):
        for sid, values in source.items():
            for name, value in values.items():
                if name == "drawing":
                    raise L.ChangeError(_DRAWING_INPUT_ERR.format(sid=sid))
                if name not in declared.get(sid, []):
                    raise L.ChangeError(f"stage {sid} declares no input named {name}. Declared: {declared.get(sid, [])}")
                out.setdefault(sid, {})[name] = value
    return out


def _unpack_gate_args(args, options):
    opts = {"stages_path": L.STAGES_PATH, "prd_root": None, "stage_inputs": None}
    if len(args) > len(_GATE_INIT_KEYS):
        raise TypeError("Gate() takes at most 4 positional arguments")
    for key, val in zip(_GATE_INIT_KEYS, args):
        opts[key] = val
    for key, val in options.items():
        if key not in _GATE_INIT_KEYS:
            raise TypeError(f"Gate() got an unexpected keyword argument {key!r}")
        opts[key] = val
    return opts


def _g5_issue(sid, copy_dir):
    with open(os.path.join(copy_dir, SC.PROVENANCE), encoding="utf-8") as fh:
        unread = json.load(fh).get("unread_change_records", [])
    if not unread:
        return None
    shown = ", ".join(unread[:8]) + (" ..." if len(unread) > 8 else "")
    return (
        "G5",
        f"{sid} {shown}: no merge target in stages.json takes this record, so no check can read it. "
        "Ask lane P for a target, or give a record that holds no stage data the kind stage_effect.",
    )


def _g2_issues(sid, doc):
    out = []
    for rule in doc["rules"]:
        if rule["class"] == "record" and rule["status"] == "fail":
            ev = rule["evidence"]
            shown = ", ".join(ev[:8]) + (" ..." if len(ev) > 8 else "")
            out.append(("G2", f"{sid} {rule['rule_id']}: {shown} ({rule['guide_row']})"))
    return out


def _g3_issue(sid, old, new):
    skip = old["not_run"] | new["not_run"]
    before = sum(w for r, w in old["weights"].items() if r not in skip)
    after = sum(w for r, w in new["weights"].items() if r not in skip)
    worse = sorted(r for r, w in new["weights"].items() if r not in skip and w > old["weights"].get(r, 0))
    blocked = sorted(new["not_run"] - old["not_run"])
    first_file = old["doc"]["check_id"] == "no-file" and new["doc"]["check_id"] != "no-file"
    if not ((after > before or blocked) and not first_file):
        return None
    text = f"{sid} stage failures rose from {before} to {after}"
    if worse:
        text += ". Rules with more failures: " + ", ".join(worse[:12])
    if blocked:
        text += ". Rules the change stops from running: " + ", ".join(blocked[:12])
    return ("G3", text)


class Gate:
    def __init__(self, manifest, *args, **options):
        opts = _unpack_gate_args(args, options)
        self.manifest = manifest
        self.stages_path = opts["stages_path"]
        self.prd_root = opts["prd_root"] or L.PRD_ROOT
        self.sdoc, self.order, self.edges = L.load_stages(self.stages_path)
        self.table = {s["id"]: s for s in self.sdoc["stages"]}
        self.inputs = merged_inputs(manifest, self.sdoc, opts["stage_inputs"])
        self.work = tempfile.mkdtemp(prefix="prd-gate-")
        self.copies = {}

    def close(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def script(self, sid):
        rel = self.table[sid].get("script")
        path = os.path.join(self.prd_root, rel) if rel else None
        return rel, path if path and os.path.exists(path) else None

    def copy(self, sid, cr):
        key = (sid, cr["id"] if cr else None)
        if key not in self.copies:
            folder = os.path.join(self.work, f"merged-{sid}-{key[1] or 'baseline'}")
            self.copies[key] = write_copy(self.manifest, sid, cr, folder, stages_path=self.stages_path)
        return self.copies[key]

    @staticmethod
    def has_file(copy):
        """True when the copy holds stage data. A copy with only effect records holds none."""
        return any(
            os.path.basename(p) not in (SC.PROVENANCE, EFFECTS) and not p.endswith(".openflow.json")
            for p in glob.glob(os.path.join(copy, "*.json"))
        )

    def add_merge_rule(self, sid, copy, doc):
        """Records of folded changes that no longer apply are one stage rule, <STAGE>.MERGE."""
        with open(os.path.join(copy, SC.PROVENANCE), encoding="utf-8") as fh:
            errors = json.load(fh).get("folded_errors", [])
        rid = sid.upper().replace("-", "_") + ".MERGE"
        doc["rules"].append({
            "rule_id": rid, "guide_row": rid, "class": "stage",
            "status": "fail" if errors else "pass", "evidence": errors,
        })
        doc["counts"]["stage_failures"] += len(errors)
        if errors:
            doc["verdict"] = "fail"

    def _check_cmd(self, sid, spec, resolved_drawing=None):
        """Assemble the check command line, binding --drawing when resolved and enabled."""
        path, copy, ups, report = spec
        entry = self.table[sid]
        fill = {"{python}": interpreter(self.sdoc), "{script}": path, "{copy}": copy, "{report}": report}
        template = entry.get("check_command") or ["{python}", "{script}", "check", "--copy", "{copy}", "--report", "{report}"]
        cmd = [fill.get(x, x) for x in template]
        for up, up_path in ups:
            cmd += ["--upstream", f"{up}={up_path}"]
        for name, value in sorted(self.inputs.get(sid, {}).items()):
            cmd += [f"--{name}", str(value)]
        if resolved_drawing is not None and (entry.get("drawing_check") or "drawing" in entry.get("inputs", [])):
            cmd += ["--drawing", resolved_drawing]
        return cmd

    def check(self, sid, cr, resolved_drawing=None):
        """Return (report, error) for one stage copy."""
        rel, path = self.script(sid)
        if not path:
            return SC.not_built_report(sid, rel or "no script is named in stages.json"), None
        try:
            copy = self.copy(sid, cr)
            ups = [(u, self.copy(u, cr)) for u in (a for a, b in self.edges if b == sid)]
        except (L.ChangeError, SystemExit) as exc:
            return None, str(exc)
        if not self.has_file(copy):
            doc = SC.no_file_report(sid, rel)
            self.add_merge_rule(sid, copy, doc)
            return doc, None
        live_ups = [(u, p) for u, p in ups if self.has_file(p)]
        report = os.path.join(self.work, f"report-{sid}-{cr['id'] if cr else 'baseline'}.json")
        doc, err = _run_check_cmd(sid, self._check_cmd(sid, (path, copy, live_ups, report), resolved_drawing), report)
        if err:
            return None, err
        self.add_merge_rule(sid, copy, doc)
        return doc, None

    def find_drawing(self, sid, copy, folders):
        """The newest <stage>-*.openflow.json whose source_sha256 equals the hash of the copy."""
        want = SC.copy_sha256(copy)
        for folder in folders:
            for path in sorted(glob.glob(os.path.join(folder, f"{sid}-*.openflow.json")), reverse=True):
                if SC.drawing_source(path) == want and has_pages(path):
                    return {"path": os.path.abspath(path), "sha256": L.sha256_file(path), "source_sha256": want}
        return None

    def bind_drawing(self, sid, *args):
        """Resolve copy-matched drawing: bind_drawing(sid, copy, cr, folders)."""
        copy, cr, folders = args
        want = SC.copy_sha256(copy)
        prior = _valid_pinned_drawing(self.manifest.get("drawings", {}).get(sid), want)
        if cr is None:
            return prior or self.find_drawing(sid, copy, folders)
        return self.find_drawing(sid, copy, folders) or prior

    def draws(self, sid):
        return bool(self.table[sid].get("drawing")) and self.script(sid)[1] is not None

    def _resolve_stage_drawing(self, sid, cr, folders):
        """Materialize copy and bind its matching drawing before running check()."""
        if not self.draws(sid):
            return None, None
        try:
            copy = self.copy(sid, cr)
        except (L.ChangeError, SystemExit) as exc:
            return None, str(exc)
        if not self.has_file(copy):
            return None, None
        return self.bind_drawing(sid, copy, cr, folders), None

    def _summarize_measure(self, sid, doc, drawing):
        weights = {r["rule_id"]: max(1, len(r["evidence"])) for r in doc["rules"] if r["class"] == "stage" and r["status"] == "fail"}
        stale = False
        if self.draws(sid) and doc["check_id"] != "no-file" and not drawing:
            if self.manifest.get("drawings", {}).get(sid):
                stale = True
            else:
                weights[sid.upper().replace("-", "_") + ".NOT_DRAWN"] = 1
        not_run_ids = {r["rule_id"] for r in doc["rules"] if r.get("not_run")}
        return {
            "doc": doc, "weights": weights, "drawing": drawing, "stale_drawing": stale, "not_run": not_run_ids,
            "stored": {"count": sum(weights.values()), "check_id": doc["check_id"], "not_run": len(not_run_ids)},
        }

    def measure(self, sid, cr, folders):
        """One stage, with or without the open change. Returns (measure, error)."""
        drawing, err = self._resolve_stage_drawing(sid, cr, folders)
        if err:
            return None, err
        doc, err = self.check(sid, cr, resolved_drawing=drawing["path"] if drawing else None)
        if err:
            return None, err
        return self._summarize_measure(sid, doc, drawing), None

    def _stage_new_issues(self, sid, cr, new):
        doc, issues = new["doc"], []
        if doc["check_id"] != "not-built":
            g5 = _g5_issue(sid, self.copy(sid, cr))
            if g5:
                issues.append(g5)
        issues.extend(_g2_issues(sid, doc))
        if not new["drawing"] and new["stale_drawing"]:
            prior = self.manifest["drawings"][sid]
            issues.append(("G4", f"{sid} data changed and no drawing matches. Run the stage's draw command on the merged copy. Last drawing: {os.path.basename(prior['path'])}"))
        return issues

    def _evaluate_stage(self, sid, cr, folders):
        new, err = self.measure(sid, cr, folders)
        if err:
            return [("G1", err)], None, None, None
        issues = self._stage_new_issues(sid, cr, new)
        old, err = self.measure(sid, None, folders)
        if err:
            issues.append(("G1", "baseline, " + err))
            return issues, None, new["drawing"], None
        g3 = _g3_issue(sid, old, new)
        if g3:
            issues.append(g3)
        report = new["doc"] if new["doc"]["check_id"] not in SC.NO_CHECK else None
        return issues, new["stored"], new["drawing"], report

    def run(self, cr, touched, folders):
        """Apply the gate to the stages a change touched. Returns (issues, counts, drawings, reports)."""
        issues, counts, drawings, reports = [], {}, {}, {}
        for sid in (s for s in self.order if s in touched):
            stage_issues, stored, drawing, report = self._evaluate_stage(sid, cr, folders)
            issues.extend(stage_issues)
            if drawing:
                drawings[sid] = drawing
            if stored is not None:
                counts[sid] = stored
            if report is not None:
                reports[sid] = report
        return issues, counts, drawings, reports


def save_reports(reports, out_dir, *args):
    """Write each report under a new stamped name: save_reports(reports, out_dir, label, stamp)."""
    label, stamp = args
    out = {}
    for sid, doc in reports.items():
        path = os.path.join(out_dir, f"stage-report-{sid}-{label}-{stamp}.json")
        L.write_new(path, json.dumps(doc, indent=1) + "\n")
        out[sid] = {"path": os.path.abspath(path), "sha256": L.sha256_file(path)}
    return out
