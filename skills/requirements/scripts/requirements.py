#!/usr/bin/env python3
"""Requirements stage script, in the stage contract form. Python 3 standard library plus jsonschema.

  requirements.py apply --manifest M --cr ID --records R.json --out-dir DIR
  requirements.py check --copy COPY --report R.json [--upstream data-flows=COPY] [--upstream use-case-behavior=COPY]
  requirements.py draw  --copy COPY --out requirements-<stamp>.openflow.json
"""

import argparse
from dataclasses import dataclass
import json
import pathlib
import re
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if _CHANGE_SCRIPTS not in sys.path:
    sys.path.insert(0, _CHANGE_SCRIPTS)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
from req_core import (  # noqa: E402
    C1V_COMMIT, GENERATED_SCHEMA, P, PINNED_ENGINES, PINNED_SCHEMAS, POP,
    PRD_COMMIT, PREFIX, RECORD_IDS, REF, REQ_FILE, STAGE, UCB_FILE, Ctx, NotRun,
    as_list, behavior_system_steps, con_row, dicts, fr_row, nfr_row, pinned,
    problem, problems, rid_of, text_ok,
)
from req_rules_core import build_core_rules  # noqa: E402
from req_rules_ext import build_ext_rules  # noqa: E402


def _assemble_rules():
    r1, p1 = build_core_rules()
    r2, p2 = build_ext_rules()
    return types.MappingProxyType({**r1, **r2}), types.MappingProxyType({**p1, **p2})


RULES, PER = _assemble_rules()

_STAGE_ROWS = frozenset({
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 31, 43, 52, 57, 60, 61, 62, 63, 64, 65, 66, 67, 68,
    79, 80, 91, 92, 93, 100, 101, 102, 103, 104, 105, 106, 119, 120, 130, 135, 136, 137,
    138, 139, 140, 147, 148, 158, 163, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174,
    178, 179, 182, 183, 184, 185,
})
ROWS = tuple((f"REQ.R{n:03d}", "stage" if n in _STAGE_ROWS else "record") for n in range(1, 186))
SPLIT_OF = types.MappingProxyType({PREFIX + ".R162.reverse": PREFIX + ".R162"})
NO_RULE = types.MappingProxyType({
    P + "008": "no rule: spreadsheet column layout for a marshaller, not a design file",
    P + "030": "no rule: contradicts the contract's schema rule. The row says the schema rejects keys it does not name, and the contract ignores unknown keys in every stage",
    P + "113": "no rule: the source line says 'material risk' and gives no threshold, so a rule would invent one",
    P + "142": "no rule: atomicity needs a reader to tell two behaviors from two noun phrases. The source says so in its exception",
    P + "145": "no rule: the c1v module-2 row has no field that holds a pass or fail test, and the audit rule 6 is a judgment",
    P + "146": "no rule: the source names no technology list, only the three examples of function names. A technology name screen needs a judgment about Module 1 constraints",
    P + "164": "no rule: the delving report records gaps only, so it cannot show that all 15 lenses ran on each requirement",
    P + "165": "no rule: the delving report records gaps only, so it cannot show that all 24 categories were audited for each use case",
    P + "173": "no rule: a refusal to proceed leaves no artifact, and an invented actor cannot be told from a real one without the Module 1 files",
    P + "176": "no rule: no c1v FMEA field links a failure mode to a requirement, so the link would be invented",
    P + "183": "no rule: spreadsheet marshalling and template quirks, not a design file",
    P + "184": "no rule: spreadsheet cell positions, not a design file",
    P + "185": "no rule: checks the method notes, not a design artifact",
    **{f"{P}{n:03d}": "no rule: flat shape, the module shape rule" for n in range(79, 101)},
})
PLAIN_DISPOSITIONS = ("requirement", "traced")
SCHEMA_FILES = tuple(str(REF / "schemas" / f"{n}.schema.json") for n in PINNED_SCHEMAS) + tuple(
    str(REF / "engines" / f"{n}.json") for n in PINNED_ENGINES
)

__all__ = (
    "C1V_COMMIT", "GENERATED_SCHEMA", "NO_RULE", "NotRun", "PER", "PINNED_ENGINES",
    "PINNED_SCHEMAS", "PRD_COMMIT", "PREFIX", "REF", "ROWS", "RULES", "SC", "SPEC",
    "SPLIT_OF", "STAGE", "Ctx", "apply", "contract_check", "contract_draw",
    "draw_pages", "nfr_row", "other_commands", "package_check", "problem", "problems",
)


@dataclass(frozen=True)
class SchemaView:
    """One virtual artifact view validated by REQ.S1..REQ.S3."""

    rule_id: str
    schema_name: str
    doc: dict
    list_key: str
    records: list
    copy_key: str


def schema_errors(view: SchemaView):
    """Validate one virtual artifact; return (record_ids, root_errors)."""
    schema = pinned(view.schema_name)
    validator = SC.load_jsonschema().validators.validator_for(schema)(schema)
    ids, root = [], []
    for e in sorted(validator.iter_errors(view.doc), key=lambda e: ([str(p) for p in e.absolute_path], e.message)):
        where = list(e.absolute_path)
        if len(where) > 1 and where[0] == view.list_key and isinstance(where[1], int) and where[1] < len(view.records):
            rec = view.records[where[1]]
            ids.append(rid_of(rec, where[1]) if isinstance(rec, dict) else f"{view.copy_key}/{where[1]}")
        else:
            root.append(("/" + "/".join(str(w) for w in where) if where else "(root)") + ": " + e.message[:300])
    return SC.uniq(ids), root


def schema_views(c):
    fr = as_list(c.req.get("functional_requirements"))
    nfr = as_list(c.req.get("nonfunctional_requirements"))
    par = as_list(c.con.get("parameters"))
    nfr_doc = {"nfrs": nfr}
    if "system_name" in c.req:
        nfr_doc["system_name"] = c.req["system_name"]
    return (
        SchemaView(PREFIX + ".S1", "phase-6-requirements-table", {**c.req, "rows": fr}, "rows", fr, "functional_requirements"),
        SchemaView(PREFIX + ".S2", "nfrs-v21", nfr_doc, "nfrs", nfr, "nonfunctional_requirements"),
        SchemaView(PREFIX + ".S3", "phase-8-constants-table", {**c.con, "rows": par}, "rows", par, "parameters"),
    )


def _record_sources(report):
    for name in PINNED_SCHEMAS:
        copy = REF / "schemas" / f"{name}.schema.json"
        report.source(f"skills/requirements/references/schemas/{name}.schema.json",
                      C1V_COMMIT if name == GENERATED_SCHEMA else PRD_COMMIT, SC.sha256_bytes(copy))
    for name in PINNED_ENGINES:
        report.source(f"skills/requirements/references/engines/{name}.json", C1V_COMMIT, SC.sha256_bytes(REF / "engines" / f"{name}.json"))


def _wrap_rule(rid, fn):
    def run(ctx):
        try:
            return fn(ctx)
        except NotRun:
            raise
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, re.error) as e:
            raise SC.BadInput(f"rule {rid} cannot read the copy: {type(e).__name__} {e}")
    return run


def contract_check(args, report):
    SC.load_jsonschema()
    c = Ctx(args.docs, args.upstream)
    _record_sources(report)
    ledger = dict(ROWS)
    todo = list(ROWS) + [(rid, ledger[parent]) for rid, parent in SPLIT_OF.items()]
    specs = [RE.RuleSpec(rule_id=rid, scope=cls, guide_row=rid, check=_wrap_rule(rid, RULES[rid]))
             for rid, cls in todo if rid in RULES]
    RE.run_rules(report, specs, c)
    for view in schema_views(c):
        ids, root = schema_errors(view)
        report.per_record(view.rule_id, view.rule_id, ids)
        report.rule(view.rule_id + ".root", view.rule_id + ".root", "stage", root)


def kind_of(rid):
    return next((k for k, pattern in RECORD_IDS.items() if re.match(pattern, rid)), None)


def schema_for(kind):
    return {"FR": fr_row, "NFR": nfr_row, "PAR": con_row}[kind]()


def apply(records, args):
    """FR, NFR and PAR records get the c1v row schema and every intrinsic record rule."""
    out = SC.record_shape_problems(records)
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or r.get("kind") == "stage_effect":
            continue
        rid, kind = r["id"], kind_of(r["id"])
        if kind is None:
            out.append(f"{rid}: the ID matches none of FR-n, NFR-n, PAR-n, BUD-n, DEC-n")
            continue
        if r.get("action", "add") == "retire" or not isinstance(r.get("body"), dict) or kind not in POP:
            continue
        rec = {**r["body"], "id": rid}
        if r["body"].get("id", rid) != rid:
            out.append(f"{rid}: field id is {r['body']['id']}, the record ID differs")
        out += [f"{rid}: breaks the c1v row schema: {why}" for why in problems(schema_for(kind), rec)]
        out += [f"{rid}: breaks {row_id}" for row_id, (kinds, test, intrinsic) in PER.items()
                if intrinsic and kind in kinds and not test(rec, None)]
    return out


def group_label(fr, mode):
    """The frame of one requirement: c1v class when mode == 'class', else first cited use case."""
    if mode == "class":
        return fr["requirement_class"] if isinstance(fr.get("requirement_class"), str) else "no class"
    first = next((s for s in as_list(fr.get("source")) if isinstance(s, dict) and text_ok(s.get("record_id"))), None)
    return first["record_id"] if first else "no use case"


def draw_pages(doc):
    """One page: a frame per class or use case, and one node per functional requirement."""
    frs = dicts(doc.get("functional_requirements"))
    if not frs:
        raise SC.BadInput("the copy holds no functional requirement to draw")
    mode = "class" if any("requirement_class" in f for f in frs) else "use_case"
    groups = {}
    for i, f in enumerate(frs):
        groups.setdefault(group_label(f, mode), []).append(rid_of(f, i))
    title = f"Functional requirements, {len(frs)} in {len(groups)} frames"
    out = ["flowchart down", f"title: {title}", "icons: off"]
    for g, (label, ids) in enumerate(groups.items(), 1):
        out.append(f'group g{g} = "{str(label).replace(chr(34), chr(39))}" [outline] {{')
        out += [f'  g{g}n{n} = "{str(i).replace(chr(34), chr(39))}"' for n, i in enumerate(ids)]
        out.append("}")
    return [("Functional requirements", "\n".join(out) + "\n")]


def contract_draw(args):
    doc = SC.one_doc(args.docs, REQ_FILE)
    return SC.scene_from_ofk(draw_pages(doc), "Functional requirements")


@dataclass(frozen=True)
class TraceQuery:
    """Inputs for checking coverage traceability of one upstream source."""

    entries: object
    key: str
    wanted: list
    known: set[str]


def untraced(query: TraceQuery):
    """Wanted names missing from entries, referencing unknown reqs, or lacking a documented disposition."""
    by_name = {e.get(query.key): e for e in dicts(query.entries)}
    out = []
    for name in query.wanted:
        e = by_name.get(name)
        ids = [i for i in as_list(e.get("requirement_ids")) if isinstance(i, str)] if e else []
        documented = e is not None and text_ok(e.get("disposition")) and e["disposition"] not in PLAIN_DISPOSITIONS
        if e is None or any(i not in query.known for i in ids) or not (ids or documented):
            out.append(name)
    return out


def package_rules(pkg, upstream_items, report):
    steps, fmea_rows = upstream_items
    rows = pkg["requirements.json"]["requirements"]
    ids = [r.get("id") for r in rows]
    counts = {i: ids.count(i) for i in ids if text_ok(i)}
    report.rule(PREFIX + ".P1", PREFIX + ".P1", "stage",
                [f"requirements/{n} has no id" for n, i in enumerate(ids) if not text_ok(i)] + [i for i, n in counts.items() if n > 1])
    coverage, known = pkg.get("coverage.json", {}), set(counts)
    for rid, what, wanted, entries, key in ((".P2", "system step", steps, coverage.get("system_steps"), "step"),
                                            (".P3", "FMEA row", fmea_rows, coverage.get("fmea_ledger"), "fm")):
        if wanted is None:
            report.not_run(PREFIX + rid, PREFIX + rid, "stage", f"no upstream copy gives the {what}s")
        else:
            report.rule(PREFIX + rid, PREFIX + rid, "stage", untraced(TraceQuery(entries, key, wanted, known)))
    report.rule(PREFIX + ".P4", PREFIX + ".P4", "stage", [str(r.get("id")) for r in rows if not text_ok(r.get("acceptance_check"))])
    report.rule(PREFIX + ".P5", PREFIX + ".P5", "stage", SC.unread_rows(pkg.get("verification.json", {}).get("reviews"), [i for i in ids if text_ok(i)]))


def _parse_package_args(argv):
    ap = argparse.ArgumentParser(prog="requirements.py check")
    ap.add_argument("command")
    ap.add_argument("--package", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--upstream", action="append", default=[])
    try:
        return ap.parse_args(argv)
    except SystemExit:
        return None


def _load_package(package_dir):
    docs = SC.copy_docs(package_dir)
    if not isinstance(docs.get("requirements.json"), dict) or not isinstance(docs["requirements.json"].get("requirements"), list):
        raise SC.BadInput(f"{package_dir} needs a requirements.json that holds a requirements list")
    for name in ("coverage.json", "verification.json"):
        if name in docs and not isinstance(docs[name], dict):
            raise SC.BadInput(f"{name} is not a JSON object")
    for n, r in enumerate(docs["requirements.json"]["requirements"]):
        if not isinstance(r, dict):
            raise SC.BadInput(f"requirements.json requirements/{n} is not an object")
    return docs


def _load_package_upstreams(upstream):
    steps = fmea_rows = None
    if "use-case-behavior" in upstream:
        steps = [f"{rec}/{st}" for rec, st, _ in behavior_system_steps(SC.one_doc(SC.copy_docs(upstream["use-case-behavior"]), UCB_FILE))]
    if "fmea" in upstream:
        fmea_rows = [r.get("id") for r in dicts(SC.one_doc(SC.copy_docs(upstream["fmea"]), "fmea-spec-*.json").get("rows"))]
    return steps, fmea_rows


def package_check(argv):
    """check --package DIR --report R.json [--upstream use-case-behavior=DIR] [--upstream fmea=DIR]."""
    args = _parse_package_args(argv)
    if args is None:
        return SC.BAD_INPUT
    try:
        docs = _load_package(args.package)
        upstream_items = _load_package_upstreams(SC.upstream_paths(args.upstream))
        report = SC.Report(STAGE, __file__, args.package)
        package_rules(docs, upstream_items, report)
        doc = report.doc()
        if (bad := SC.report_problems(doc)):
            raise SC.BadInput("the report breaks its schema: " + "; ".join(bad))
        SC.write_new(args.report, json.dumps(doc, indent=1) + "\n")
        print(f"{doc['verdict'].upper()} {STAGE}: {len(doc['rules'])} rules, stage failures {doc['counts']['stage_failures']}. {args.report}")
        return SC.FAIL if doc["verdict"] == "fail" else SC.PASS
    except SC.BadInput as e:
        print(f"BAD INPUT {STAGE} check: {e}", file=sys.stderr)
        return SC.BAD_INPUT


def other_commands(argv):
    if argv[:1] == ["check"] and "--package" in argv:
        return package_check(argv)
    print("requirements has only the stage contract commands: apply, check and draw", file=sys.stderr)
    return SC.BAD_INPUT


SPEC = SC.StageSpec(
    stage=STAGE,
    script=__file__,
    apply=apply,
    check=contract_check,
    draw=contract_draw,
    other_commands=other_commands,
    schema_files=SCHEMA_FILES,
)


if __name__ == "__main__":
    sys.exit(SC.run(SPEC, sys.argv[1:]))
