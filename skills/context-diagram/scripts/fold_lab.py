"""Test helper for the two canvas stages. It lays a small design on disk, and it runs a change through the real
`apply`, the real `merge.write_copy` and the real `check`, the way fold.py does. It is not part of a stage script.

A stage here is one canvas with its pages, plus the records of a folded change. The records of the open change go
through the stage's own `apply`, which writes the delta file that merge.py then reads.
"""
import glob
import json
import os
import re
import subprocess
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
CHANGE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "change", "scripts")
sys.path.insert(0, CHANGE)
import links as L  # noqa: E402
import merge as MG  # noqa: E402

CR_ID = "CR-9"
SCRIPTS = {"context-diagram": os.path.join(HERE, "context_diagram.py"),
           "use-cases": os.path.join(os.path.dirname(os.path.dirname(HERE)), "use-case-qa", "scripts", "use_cases.py")}


class Lab:
    def __init__(self, root, entry):
        warnings.simplefilter("ignore", ResourceWarning)  # merge.py and links.py leave their files to the garbage collector
        self.root, self.entry, self.stages, self.copies = root, entry, [], 0
        self.manifest_path = os.path.join(root, "change-links-test-20261115T000000Z.json")

    def canvas(self, name, pages):
        path = os.path.join(self.root, name + ".openflow.json")
        with open(path, "w") as f:
            json.dump({"pages": [{"id": p, **body} for p, body in pages.items()]}, f)
        return path

    def stage(self, stage, canvas_path, pages, folded=()):
        """The stage's baseline canvas, and the records a folded change left in it."""
        art = {"path": canvas_path, "pages": list(pages)}
        art["sha256"] = L.artifact_hash(art)
        arts = [art]
        if folded:
            records = [{**r, "canvas": {**r["canvas"], "path": r["canvas"].get("path") or canvas_path}} if "canvas" in r else r
                       for r in folded]
            path = os.path.join(self.root, f"change-delta-{stage}-CR-0-20261101T000000Z.json")
            with open(path, "w") as f:
                json.dump({"_schema": L.DELTA_SCHEMA, "cr": "CR-0", "stage": stage, "produced_at": "20261101T000000Z",
                           "produced_by": "test", "upstream": [], "note": "", "records": records}, f)
            arts.append({"path": path, "sha256": L.sha256_file(path), "kind": "delta", "cr": "CR-0"})
        self.stages.append({"id": stage, "n": len(self.stages) + 1, "skill": "x", "artifacts": arts})

    def write(self):
        self.manifest = {"_schema": L.MANIFEST_SCHEMA, "root": self.root, "stages": self.stages, "links": [],
                         "exceptions": [], "errors": []}
        with open(self.manifest_path, "w") as f:
            json.dump(self.manifest, f)
        self.cr = {"_schema": L.CR_SCHEMA, "id": CR_ID, "entry_stages": [self.entry]}
        with open(os.path.join(self.root, f"change-request-{CR_ID}-20261115T000000Z.json"), "w") as f:
            json.dump(self.cr, f)

    def apply(self, stage, records):
        """Run the stage's own apply. Returns (exit code, output). A pass writes the delta file into the root."""
        path = os.path.join(self.root, f"records-{stage}-{self.copies}.json")
        self.copies += 1
        with open(path, "w") as f:
            json.dump(records, f)
        r = subprocess.run([sys.executable, SCRIPTS[stage], "apply", "--manifest", self.manifest_path, "--cr", CR_ID,
                            "--records", path, "--out-dir", self.root], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def deltas(self, stage):
        """The delta files of the open change for a stage. apply writes one on a pass and none on a refusal."""
        return sorted(glob.glob(os.path.join(self.root, f"change-delta-{stage}-{CR_ID}-*.json")))

    def force(self, stage, records):
        """Write the delta without the stage's apply, so check can judge a record that apply refuses."""
        from delta import build_delta
        doc = build_delta(self.manifest, self.cr, stage, records, produced_by="test")
        path = os.path.join(self.root, f"change-delta-{stage}-{CR_ID}-{doc['produced_at']}.json")
        L.write_new(path, json.dumps(doc) + "\n")
        return path

    @staticmethod
    def refusals(output):
        """The (record ID, rule ID) pairs of an apply refusal. A line reads '  <id>: <rule id> (<guide row>)'."""
        return {(m.group(1), m.group(2)) for m in re.finditer(r"^\s+(.+?): ((?:CTX|UC)\.R\d+) \(", output, re.M)}

    def copy(self, stage, with_change):
        """The merged copy of a stage, with the open change or without it, as the gate measures both."""
        self.copies += 1
        folder = os.path.join(self.root, f"copy-{stage}-{self.copies}")
        MG.write_copy(self.manifest, stage, self.cr if with_change else None, folder)
        return folder

    def check(self, stage, copy, upstream=None):
        """Run the stage's contract check on a copy. Returns (exit code, report)."""
        self.copies += 1
        out = os.path.join(self.root, f"report-{stage}-{self.copies}.json")
        cmd = [sys.executable, SCRIPTS[stage], "check", "--copy", copy, "--report", out]
        for u, c in (upstream or {}).items():
            cmd += ["--upstream", f"{u}={c}"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        with open(out) as f:
            return r.returncode, json.load(f), r.stdout + r.stderr

    def measure(self, stage, with_change, upstream_stages=()):
        """One run of the gate for a stage: the merged copy, the upstream copies, the check."""
        copy = self.copy(stage, with_change)
        ups = {u: self.copy(u, with_change) for u in upstream_stages}
        code, report, out = self.check(stage, copy, ups)
        with open(os.path.join(copy, "merge-provenance.json")) as f:
            prov = json.load(f)
        return {"copy": copy, "report": report, "code": code, "out": out, "prov": prov,
                "not_run": {r["rule_id"] for r in report["rules"] if r.get("not_run")},
                "failing": {r["rule_id"]: r["evidence"] for r in report["rules"] if r["status"] == "fail"}}
