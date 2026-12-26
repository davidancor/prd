"""G-1 rules (DEC.R01..DEC.R38) and contract apply validation for decomposition.py."""
from __future__ import annotations

import json
import pathlib
import re
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
_CHANGE_SCRIPTS = str(HERE.parents[1] / "change" / "scripts")
for _p in (_CHANGE_SCRIPTS, str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import rule_engine as RE  # noqa: E402
import stage_contract as SC  # noqa: E402
import decomp_checks as DC  # noqa: E402

NotRun = RE.NotRun

PLANE_FIELDS = (
    "_phase_status", "decomposition_plane", "plane_alignment_score", "plane_rationale", "complexity_measures",
    "complexity_derivations", "essential_complexity", "delta_above_essential", "gratuitous_complexity_flag",
    "conway_law_alignment", "method_refs",
)
RECORD_ID = (
    r"^(C\d+(\.\d+)?|CR\d+-plane-measures|EFF\.decomposition\.CR-\d+|GROUP\.C\d+|DIRECT\.DE\.\d+|PLANE\.("
    + "|".join(PLANE_FIELDS) + r"))$"
)
FUNCTION_RECORD = re.compile(r"^C\d+\.\d+$")
CLUSTER_RECORD = re.compile(r"^C\d+$")
KB_LITERALS = types.MappingProxyType({
    "sum": ("C = N1 + N2 + N3 + N4", "inline", "sum of N1 to N4"),
    "boothroyd_dewhurst": ("C = (N1 * N2 * N3)^(1/3)", "inline", "Boothroyd-Dewhurst cube root"),
})
NOT_NUMBERS = "C_sum or essential_complexity is missing or not a number, see DEC.R07 and DEC.R12"
CM = ("complexity_measures",)
CD = ("complexity_derivations",)


def isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def at(node, path):
    for k in path:
        node = node.get(k) if isinstance(node, dict) else None
    return node


class G1:
    """What a G-1 rule reads: the plane file, the functions file, the pinned schema and the analysis of the flows."""

    def __init__(self, docs_tuple, m):
        self.js, self.D, self.X = docs_tuple
        self.m = m
        self.schema = json.loads(DC.SCHEMA_FILE.read_text())
        self.ready = not m.blocked

    def clusters(self):
        raw = self.D.get("level_1_clusters")
        out = []
        for i, c in enumerate(raw if isinstance(raw, list) else []):
            cid = c.get("cluster_id") if isinstance(c, dict) else None
            out.append((cid if isinstance(cid, str) and cid else f"/level_1_clusters/{i}", c))
        return out

    def _validate_fields(self, target, keys_where, strip_items):
        parent, obj = target
        keys, where = keys_where
        out = []
        for k in keys:
            sub = parent["properties"][k]
            if strip_items:
                sub = {a: b for a, b in sub.items() if a != "items"}
            if not isinstance(obj, dict) or k not in obj:
                if k in parent.get("required", []):
                    out.append(f"{where}/{k} is missing")
                continue
            sub = SC.zod_view(sub)
            errs = sorted(self.js.Draft7Validator(sub).iter_errors(obj[k]),
                          key=lambda e: ([str(p) for p in e.absolute_path], e.message))
            out += [f"{where}/{k}: {e.message[:200]}" for e in errs]
        return out

    def field_items(self, target, keys, where):
        return self._validate_fields(target, (keys, where), False)

    def shallow_field_items(self, target, keys, where):
        return self._validate_fields(target, (keys, where), True)


def _schema_parent(root, path):
    parent = root
    for k in path:
        parent = parent["properties"][k]
    return parent


def fields(path, *keys):
    """Stage evaluator: the named fields of the object at path, judged by the pinned schema."""
    where = "/" + "/".join(path) if path else ""
    return lambda g: g.field_items((_schema_parent(g.schema, path), at(g.D, path)), keys, where)


def shallow_fields(path, *keys):
    """Stage evaluator for container fields without validating array item subschemas."""
    where = "/" + "/".join(path) if path else ""
    return lambda g: g.shallow_field_items((_schema_parent(g.schema, path), at(g.D, path)), keys, where)


def cluster_fields(*keys):
    """Record evaluator: the IDs of the clusters with a problem in one of the named fields."""
    def run(g):
        parent = g.schema["properties"]["level_1_clusters"]["items"]
        return [cid for cid, c in g.clusters() if g.field_items((parent, c), keys, "")]
    return run


def total_is_the_sum(g):
    cm = g.D.get("complexity_measures")
    cm = cm if isinstance(cm, dict) else {}
    ns = [cm.get(k) for k in ("N1", "N2", "N3", "N4")]
    if not (all(isnum(n) for n in ns) and isnum(cm.get("C_sum"))):
        return []
    return [] if cm["C_sum"] == sum(ns) else [f"/complexity_measures/C_sum is {cm['C_sum']}, N1 + N2 + N3 + N4 is {sum(ns)}"]


def total_is_the_cube_root(g):
    cm = g.D.get("complexity_measures")
    cm = cm if isinstance(cm, dict) else {}
    ns, c = [cm.get(k) for k in ("N1", "N2", "N3")], cm.get("C_boothroyd_dewhurst")
    if not (all(isnum(n) and n >= 0 for n in ns) and isnum(c)):
        return []
    want = (ns[0] * ns[1] * ns[2]) ** (1 / 3)
    return [] if abs(c - want) <= 0.005 + 1e-9 else [f"/complexity_measures/C_boothroyd_dewhurst is {c}, the cube root of N1 x N2 x N3 is {round(want, 2)}"]


def complete_needs_level2(g):
    if g.D.get("_phase_status") != "complete":
        return []
    return [f"{cid} level_2_detail_populated is not true" for cid, c in g.clusters()
            if not (isinstance(c, dict) and c.get("level_2_detail_populated") is True)]


def cap_of_nine(g):
    return [cid for cid, c in g.clusters() if isinstance(c, dict) and isinstance(c.get("entities"), list) and len(c["entities"]) > 9]


def complete_needs_elegance(g):
    if g.D.get("_phase_status") != "complete":
        return []
    score = g.D.get("plane_alignment_score")
    if not isnum(score):
        raise NotRun("plane_alignment_score is missing or not a number, see DEC.R04")
    return [f"plane_alignment_score {score} is under 0.5 on a complete file"] if score < 0.5 else []


def measures_are_current(g):
    cm = g.D.get("complexity_measures")
    if not isinstance(cm, dict):
        raise NotRun("complexity_measures is missing, see DEC.R06")
    fns, out = g.X.get("functions"), []
    if isinstance(fns, list) and cm.get("N1") != len(fns):
        out.append(f"N1 is {cm.get('N1')}, the functions file holds {len(fns)} functions")
    if g.ready:
        a = g.m.a
        out += [f"{k} is {cm.get(k)}, recomputed from the flows {a[k]}" for k in ("N3", "N4") if cm.get(k) != a[k]]
    elif not out:
        raise NotRun("P1 to P4 failed, so N3 and N4 are not recomputed")
    return out


def numbers_of_the_delta(g):
    c, e = at(g.D, ("complexity_measures", "C_sum")), g.D.get("essential_complexity")
    if not (isnum(c) and isnum(e)):
        raise NotRun(NOT_NUMBERS)
    return c, e


def delta_is_actual_minus_essential(g):
    c, e = numbers_of_the_delta(g)
    out = []
    if g.D.get("delta_above_essential") != c - e:
        out.append(f"delta_above_essential is {g.D.get('delta_above_essential')}, C_sum minus essential_complexity is {c - e}")
    if g.D.get("gratuitous_complexity_flag") is not (c - e > 0):
        out.append(f"gratuitous_complexity_flag is {g.D.get('gratuitous_complexity_flag')}, the delta is {c - e}")
    return out


def actual_exceeds_essential(g):
    c, e = numbers_of_the_delta(g)
    return [] if c > e else [f"essential_complexity {e} is not below C_sum {c}, and the actual complexity must exceed it"]


def level_1_holds_seven_plus_or_minus_two(g):
    raw = g.D.get("level_1_clusters")
    if not isinstance(raw, list):
        return ["level_1_clusters is missing or not a list"]
    return [] if 5 <= len(raw) <= 9 else [f"{len(raw)} level 1 clusters, the range is 5 to 9"]


def flags_follow_the_counts(g):
    out = []
    for cid, c in g.clusters():
        if isinstance(c, dict) and isinstance(c.get("entities"), list):
            n = len(c["entities"])
            if (n > 9 and c.get("needs_subdivision") is not True) or (n < 5 and c.get("consider_merging_level") is not True):
                out.append(cid)
    return out


def coupling_follows_the_formulas(g):
    if not g.ready:
        raise NotRun("P1 to P4 failed, so the scores are not recomputed")
    out = []
    for cid, c in g.clusters():
        r = g.m.a["clusters"].get(cid)
        if r is None or not isinstance(c, dict):
            continue
        for key, want in (("internal_coupling_score", r["internal"]), ("external_coupling_score", r["external"])):
            if not (isnum(c.get(key)) and abs(c[key] - want) <= 0.0005 + 1e-9):
                out.append(cid)
    return out


def advisory_for_misalignment(g):
    cw = g.D.get("conway_law_alignment")
    if not (isinstance(cw, dict) and cw.get("target_organizational_structure") and cw.get("aligned") is False):
        return []
    notes = cw.get("misalignment_notes")
    if isinstance(notes, str) and "high_severity_advisory" in notes:
        return []
    return ["/conway_law_alignment/misalignment_notes does not hold high_severity_advisory, and aligned is false"]


def derivations_hold_the_literals(g):
    der = g.D.get("complexity_derivations")
    der = der if isinstance(der, dict) else {}
    out = []
    for name, want in KB_LITERALS.items():
        if name not in der:
            if name == "sum":
                out.append("/complexity_derivations/sum is missing")
            continue
        d = der[name] if isinstance(der[name], dict) else {}
        out += [f"/complexity_derivations/{name}/{k} is {d.get(k)!r}, the knowledge file fixes {w!r}"
                for k, w in zip(("formula", "kb_source", "kb_section"), want) if d.get(k) != w]
    return out


def score_is_the_aligned_share(g):
    rows, score = g.X.get("plane_alignment"), g.D.get("plane_alignment_score")
    if not isinstance(rows, list):
        raise NotRun("the functions file has no plane_alignment rows")
    if not isnum(score):
        raise NotRun("plane_alignment_score is missing or not a number, see DEC.R04")
    chosen = g.D.get("decomposition_plane")
    aligned = {r.get("plane") for r in rows if isinstance(r, dict) and r.get("aligned") is True
               and r.get("plane") in DC.PLANES13 and r.get("plane") != chosen}
    want = len(aligned) / (len(DC.PLANES13) - 1)
    return [] if abs(score - want) <= 0.005 + 1e-9 else [f"plane_alignment_score is {score}, {len(aligned)} of {len(DC.PLANES13) - 1} other planes align, {round(want, 2)}"]


def two_levels_hold_81(g):
    out = []
    n = sum(len(c["entities"]) for _, c in g.clusters() if isinstance(c, dict) and isinstance(c.get("entities"), list))
    if n > 81:
        out.append(f"the clusters list {n} entities, the limit is 81")
    fns = g.X.get("functions")
    if isinstance(fns, list) and len(fns) > 81:
        out.append(f"the functions file holds {len(fns)} functions, the limit is 81")
    return out


G1_RULES = (
    ("DEC.R01", "stage", (fields((), "_schema"),)),
    ("DEC.R02", "stage", (fields((), "_phase_status"),)),
    ("DEC.R03", "stage", (fields((), "decomposition_plane"),)),
    ("DEC.R04", "stage", (fields((), "plane_alignment_score"),)),
    ("DEC.R05", "stage", (fields((), "plane_rationale"),)),
    ("DEC.R06", "stage", (fields(CM, "N1", "N2", "N3", "N4"),)),
    ("DEC.R07", "stage", (fields(CM, "C_sum"), total_is_the_sum)),
    ("DEC.R08", "stage", (fields(CM, "C_boothroyd_dewhurst"), total_is_the_cube_root)),
    ("DEC.R09", "stage", (fields(CM, "complexity_source"),)),
    ("DEC.R10", "stage", (fields(CD, "sum"),)),
    ("DEC.R11", "stage", (fields(CD, "boothroyd_dewhurst"),)),
    ("DEC.R12", "stage", (fields((), "essential_complexity"),)),
    ("DEC.R13", "stage", (fields((), "delta_above_essential"),)),
    ("DEC.R14", "stage", (fields((), "gratuitous_complexity_flag"),)),
    ("DEC.R15", "stage", (shallow_fields((), "level_1_clusters"),)),
    ("DEC.R16", "record", (cluster_fields("cluster_id", "name"),)),
    ("DEC.R17", "record", (cluster_fields("entities"),)),
    ("DEC.R18", "record", (cluster_fields("internal_coupling_score", "external_coupling_score"),)),
    ("DEC.R19", "record", (cluster_fields("level_2_detail_populated"),)),
    ("DEC.R20", "record", (cluster_fields("level_2_relationship_evidence"),)),
    ("DEC.R21", "record", (cluster_fields("needs_subdivision", "consider_merging_level"),)),
    ("DEC.R22", "stage", (fields((), "conway_law_alignment"),)),
    ("DEC.R23", "stage", (fields((), "method_refs"),)),
    ("DEC.R24", "stage", (complete_needs_level2,)),
    ("DEC.R25", "record", (cap_of_nine,)),
    ("DEC.R26", "stage", (complete_needs_elegance,)),
    ("DEC.R28", "stage", (measures_are_current,)),
    ("DEC.R29", "stage", (delta_is_actual_minus_essential,)),
    ("DEC.R30", "stage", (actual_exceeds_essential,)),
    ("DEC.R31", "stage", (level_1_holds_seven_plus_or_minus_two,)),
    ("DEC.R32", "record", (flags_follow_the_counts,)),
    ("DEC.R33", "record", (coupling_follows_the_formulas,)),
    ("DEC.R34", "stage", (advisory_for_misalignment,)),
    ("DEC.R35", "stage", (derivations_hold_the_literals,)),
    ("DEC.R36", "stage", (score_is_the_aligned_share,)),
    ("DEC.R38", "stage", (two_levels_hold_81,)),
)


def _wrap_evaluators(rid, evaluators):
    def _run(g):
        try:
            items = []
            for ev in evaluators:
                items += ev(g)
        except NotRun:
            raise
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
            raise NotRun(f"{rid} could not read the copy: {type(exc).__name__} {exc}") from exc
        return SC.uniq(items)
    return _run


G1_RULE_SPECS = tuple(
    RE.RuleSpec(rule_id=rid, scope=scope, guide_row=rid, check=_wrap_evaluators(rid, evaluators))
    for rid, scope, evaluators in G1_RULES
)


def g1_rules(report, g):
    RE.run_rules(report, G1_RULE_SPECS, g)


def list_of_strings(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _func_required_problems(rid, body):
    out = [f"{rid}: required field {k} is missing" for k in ("name", "group", "use_cases", "flows") if k not in body]
    out += [f"{rid}: field {k} must be a non-empty string" for k in ("name", "group")
            if k in body and not (isinstance(body[k], str) and body[k].strip())]
    out += [f"{rid}: field {k} must be a non-empty list of strings" for k in ("use_cases", "flows")
            if k in body and not (list_of_strings(body[k]) and body[k])]
    return out


def function_problems(rid, body):
    """The function element of decomposition-functions-v1.json."""
    out = _func_required_problems(rid, body)
    if "performers" in body and not list_of_strings(body["performers"]):
        out.append(f"{rid}: field performers must be a list of strings")
    out += [f"{rid}: field {k} must be a string" for k in ("one_job_reason", "use_case_reason")
            if k in body and not isinstance(body[k], str)]
    if isinstance(body.get("group"), str) and body["group"] != rid.split(".")[0]:
        out.append(f"{rid}: field group is {body['group']}, the ID says {rid.split('.')[0]}")
    if body.get("id", rid) != rid:
        out.append(f"{rid}: field id is {body['id']}, the record ID differs")
    return out


def cluster_problems(rid, body, jsonschema):
    item = json.loads(DC.SCHEMA_FILE.read_text())["properties"]["level_1_clusters"]["items"]
    item = {k: v for k, v in item.items() if k != "additionalProperties"}
    elem = {**body, "cluster_id": rid}
    out = [f"{rid}: required field {k} is missing" for k in item["required"] if k not in elem]
    if body.get("cluster_id", rid) != rid:
        out.append(f"{rid}: field cluster_id is {body['cluster_id']}, the record ID differs")
    for e in DC.schema_errors(jsonschema, item, elem):
        if e.validator != "required":
            out.append(f"{rid}: field {'.'.join(str(p) for p in e.absolute_path) or '(body)'} {e.message[:200]}")
    return out


def one_job_problems(rid, body):
    return list(DC.p8(types.SimpleNamespace(fns=[{**body, "id": rid}]))["items"])


def cluster_rule_problems(rid, body):
    elem = {**body, "cluster_id": rid}
    items = list(DC.p6(types.SimpleNamespace(clusters=[elem]))["items"])
    if not elem["level_2_detail_populated"]:
        items.append(f"{rid} level_2_detail_populated is false")
    if not str(elem["level_2_relationship_evidence"]).strip():
        items.append(f"{rid} has no level 2 relationship evidence")
    return items


def plane_field_problems(rid, r, jsonschema):
    root = json.loads(DC.SCHEMA_FILE.read_text())
    field = rid.split(".", 1)[1]
    if r.get("action", "add") == "retire":
        return [f"{rid}: the schema requires {field}, so it cannot be retired"] if field in root["required"] else []
    if "value" not in r["body"]:
        return [f"{rid}: field value is missing"]
    validator = jsonschema.Draft7Validator(SC.zod_view(root["properties"][field]))
    return [f"{rid}: value {e.message[:200]}" for e in sorted(validator.iter_errors(r["body"]["value"]), key=lambda e: e.message)]


def group_problems(rid, body):
    return [] if isinstance(body.get("name"), str) and body["name"].strip() else [f"{rid}: field name must be a non-empty string"]


def direct_flow_problems(rid, body):
    ends = [body.get(k) for k in ("from", "to")]
    out = [f"{rid}: field {k} must be a function ID such as C1.1" for k, v in zip(("from", "to"), ends)
           if not (isinstance(v, str) and FUNCTION_RECORD.match(v))]
    if not out and ends[0] == ends[1]:
        out.append(f"{rid}: the flow starts and ends at {ends[0]}")
    return out


def _apply_body(rid, r, body):
    if FUNCTION_RECORD.match(rid):
        return function_problems(rid, body) or one_job_problems(rid, body)
    if CLUSTER_RECORD.match(rid):
        return cluster_problems(rid, body, SC.load_jsonschema()) or cluster_rule_problems(rid, body)
    if rid.startswith("PLANE.") and re.match(RECORD_ID, rid):
        return plane_field_problems(rid, r, SC.load_jsonschema())
    if rid.startswith("GROUP.") and re.match(RECORD_ID, rid):
        return group_problems(rid, body)
    if rid.startswith("DIRECT.") and re.match(RECORD_ID, rid):
        return direct_flow_problems(rid, body)
    return []


def _apply_one(r):
    if not isinstance(r, dict) or not isinstance(r.get("id"), str):
        return []
    rid, action = r["id"], r.get("action", "add")
    if action == "retire":
        return plane_field_problems(rid, r, None) if (rid.startswith("PLANE.") and re.match(RECORD_ID, rid)) else []
    return _apply_body(rid, r, r["body"]) if isinstance(r.get("body"), dict) else []


def apply(records, args):
    """Validate function, cluster, PLANE, GROUP, DIRECT, and stage-effect records."""
    out = SC.record_shape_problems(records, RECORD_ID)
    for r in records:
        out += _apply_one(r)
    return out
