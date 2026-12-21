"""Run stage checks for fold.py and seed.py, and apply the gate rule of references/stage-contract.md.

A stage is checked through its 'check_command' in stages.json. This module never looks inside a stage.
"""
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


def has_pages(path):
    """True when the drawing file holds a scene with a nonempty list of pages."""
    try:
        with open(path) as f:
            pages = json.load(f).get("pages")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(pages, list) and bool(pages)


def interpreter(sdoc):
    """The one Python that runs every check. PRD_PYTHON overrides stages.json.
    A stages.json interpreter that does not exist on this machine falls back to sys.executable."""
    override = os.environ.get("PRD_PYTHON")
    py = override or sdoc.get("interpreter") or sys.executable
    found = py if os.path.isabs(py) and os.path.exists(py) else shutil.which(py)
    if not found and not override:
        return sys.executable
    if not found:
        raise SystemExit(f"interpreter {py} from PRD_PYTHON does not exist.")
    return found


def merged_inputs(manifest, sdoc, stage_inputs):
    """The manifest's stage_inputs with new values on top. Refuses a name the stage does not declare."""
    out = {k: dict(v) for k, v in manifest.get("stage_inputs", {}).items()}
    declared = {s["id"]: s.get("inputs", []) for s in sdoc["stages"]}
    for sid, values in (stage_inputs or {}).items():
        for name, value in values.items():
            if name not in declared.get(sid, []):
                raise SystemExit(f"stage {sid} declares no input named {name}. Declared: {declared.get(sid, [])}")
            out.setdefault(sid, {})[name] = value
    return out


class Gate:
    def __init__(self, manifest, stages_path=L.STAGES_PATH, prd_root=None, stage_inputs=None):
        self.manifest = manifest
        self.stages_path = stages_path
        self.prd_root = prd_root or L.PRD_ROOT
        self.sdoc, self.order, self.edges = L.load_stages(stages_path)
        self.table = {s["id"]: s for s in self.sdoc["stages"]}
        self.inputs = merged_inputs(manifest, self.sdoc, stage_inputs)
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
        return any(os.path.basename(p) not in (SC.PROVENANCE, EFFECTS) and not p.endswith(".openflow.json")
                   for p in glob.glob(os.path.join(copy, "*.json")))

    def add_merge_rule(self, sid, copy, doc):
        """Records of folded changes that no longer apply are one stage rule, <STAGE>.MERGE. The stage script cannot see them."""
        with open(os.path.join(copy, SC.PROVENANCE)) as f:
            errors = json.load(f).get("folded_errors", [])
        rid = sid.upper().replace("-", "_") + ".MERGE"
        doc["rules"].append({"rule_id": rid, "guide_row": rid,
                             "class": "stage", "status": "fail" if errors else "pass", "evidence": errors})
        doc["counts"]["stage_failures"] += len(errors)
        if errors:
            doc["verdict"] = "fail"

    def check(self, sid, cr):
        """Return (report, error). A stage with no script gets the not-built report, a stage with no file the no-file report.

        An upstream stage with no file is left out of --upstream, so a rule that reads it reports not run.
        """
        rel, path = self.script(sid)
        if not path:
            return SC.not_built_report(sid, rel or "no script is named in stages.json"), None
        entry = self.table[sid]
        try:
            copy = self.copy(sid, cr)
            ups = [(u, self.copy(u, cr)) for u in [a for a, b in self.edges if b == sid]]
        except SystemExit as e:
            return None, str(e)
        if not self.has_file(copy):
            doc = SC.no_file_report(sid, rel)
            self.add_merge_rule(sid, copy, doc)
            return doc, None
        ups = [(u, p) for u, p in ups if self.has_file(p)]
        report = os.path.join(self.work, f"report-{sid}-{cr['id'] if cr else 'baseline'}.json")
        fill = {"{python}": interpreter(self.sdoc), "{script}": path, "{copy}": copy, "{report}": report}
        cmd = [fill.get(x, x) for x in entry.get("check_command") or
               ["{python}", "{script}", "check", "--copy", "{copy}", "--report", "{report}"]]
        for u, path in ups:
            cmd += ["--upstream", f"{u}={path}"]
        for name, value in sorted(self.inputs.get(sid, {}).items()):
            cmd += [f"--{name}", str(value)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, f"{sid} check did not run: {e}"
        if r.returncode not in (SC.PASS, SC.FAIL):
            last = (r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or ["no output"])[-1]
            return None, f"{sid} check exited {r.returncode}: {last}"
        try:
            with open(report) as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            return None, f"{sid} check wrote no readable report: {e}"
        problems = SC.report_problems(doc)
        if problems:
            return None, f"{sid} report breaks its schema: " + "; ".join(problems[:5])
        self.add_merge_rule(sid, copy, doc)
        return doc, None

    def find_drawing(self, sid, copy, folders):
        """The newest <stage>-*.openflow.json whose source_sha256 equals the hash of the copy."""
        want = SC.copy_sha256(copy)
        for folder in folders:
            for p in sorted(glob.glob(os.path.join(folder, f"{sid}-*.openflow.json")), reverse=True):
                if SC.drawing_source(p) == want and has_pages(p):
                    return {"path": os.path.abspath(p), "sha256": L.sha256_file(p), "source_sha256": want}
        return None

    def draws(self, sid):
        return bool(self.table[sid].get("drawing")) and self.script(sid)[1] is not None

    def measure(self, sid, cr, folders):
        """One stage, with or without the open change. Returns (measure, error).

        A measure holds the report, the weight of each failing stage rule, the rules that did not run, and the drawing.
        A drawn stage with no drawing for this copy and none in the manifest counts one more failure, <STAGE>.NOT_DRAWN.
        """
        doc, err = self.check(sid, cr)
        if err:
            return None, err
        weights = {r["rule_id"]: max(1, len(r["evidence"])) for r in doc["rules"]
                   if r["class"] == "stage" and r["status"] == "fail"}
        drawing, stale = None, False
        if self.draws(sid) and doc["check_id"] != "no-file":
            drawing = self.find_drawing(sid, self.copy(sid, cr), folders)
            if not drawing:
                if self.manifest.get("drawings", {}).get(sid):
                    stale = True
                else:
                    weights[sid.upper().replace("-", "_") + ".NOT_DRAWN"] = 1
        return {"doc": doc, "weights": weights, "drawing": drawing, "stale_drawing": stale,
                "not_run": {r["rule_id"] for r in doc["rules"] if r.get("not_run")},
                "stored": {"count": sum(weights.values()), "check_id": doc["check_id"],
                           "not_run": sum(1 for r in doc["rules"] if r.get("not_run"))}}, None

    def run(self, cr, touched, folders):
        """Apply the gate to the stages a change touched. Returns (issues, counts, drawings, reports).

        The count before the change is measured here, in the same run, with the same script, project inputs and
        merge targets. A stored count is never the yardstick, so a new input or an edited check cannot read as a rise.
        """
        issues, counts, drawings, reports = [], {}, {}, {}
        for sid in [s for s in self.order if s in touched]:
            new, err = self.measure(sid, cr, folders)
            if err:
                issues.append(("G1", err))
                continue
            doc = new["doc"]
            if doc["check_id"] != "not-built":
                with open(os.path.join(self.copy(sid, cr), SC.PROVENANCE)) as f:
                    unread = json.load(f).get("unread_change_records", [])
                if unread:
                    issues.append(("G5", f"{sid} " + ", ".join(unread[:8]) + (" ..." if len(unread) > 8 else "")
                                   + ": no merge target in stages.json takes this record, so no check can read it. "
                                     "Ask lane P for a target, or give a record that holds no stage data the kind stage_effect."))
            for r in doc["rules"]:
                if r["class"] == "record" and r["status"] == "fail":
                    ev = r["evidence"]
                    issues.append(("G2", f"{sid} {r['rule_id']}: " + ", ".join(ev[:8]) + (" ..." if len(ev) > 8 else "")
                                   + f" ({r['guide_row']})"))
            if new["drawing"]:
                drawings[sid] = new["drawing"]
            elif new["stale_drawing"]:
                prior = self.manifest["drawings"][sid]
                issues.append(("G4", f"{sid} data changed and no drawing matches. Run the stage's draw command on the "
                                     f"merged copy. Last drawing: {os.path.basename(prior['path'])}"))
            old, err = self.measure(sid, None, folders)
            if err:
                issues.append(("G1", "baseline, " + err))
                continue
            # A rule that did not run on one side has nothing to compare. A rule the change stops from running does.
            skip = old["not_run"] | new["not_run"]
            before = sum(w for r, w in old["weights"].items() if r not in skip)
            after = sum(w for r, w in new["weights"].items() if r not in skip)
            worse = sorted(r for r, w in new["weights"].items() if r not in skip and w > old["weights"].get(r, 0))
            blocked = sorted(new["not_run"] - old["not_run"])
            # The first file of a stage has no earlier count. Its record failures refuse the fold, its stage failures are stored.
            first_file = old["doc"]["check_id"] == "no-file" and doc["check_id"] != "no-file"
            if (after > before or blocked) and not first_file:
                text = f"{sid} stage failures rose from {before} to {after}"
                if worse:
                    text += ". Rules with more failures: " + ", ".join(worse[:12])
                if blocked:
                    text += ". Rules the change stops from running: " + ", ".join(blocked[:12])
                issues.append(("G3", text))
            counts[sid] = new["stored"]
            if doc["check_id"] not in SC.NO_CHECK:
                reports[sid] = doc
        return issues, counts, drawings, reports


def save_reports(reports, out_dir, label, stamp):
    """Write each report under a new stamped name. Returns stage -> {path, sha256}."""
    out = {}
    for sid, doc in reports.items():
        path = os.path.join(out_dir, f"stage-report-{sid}-{label}-{stamp}.json")
        L.write_new(path, json.dumps(doc, indent=1) + "\n")
        out[sid] = {"path": os.path.abspath(path), "sha256": L.sha256_file(path)}
    return out
