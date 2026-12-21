#!/usr/bin/env python3
"""prd:test-strategy, the owning script of the test-strategy stage. Python 3 standard library and jsonschema.

  test_strategy.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>... [--tooling <file>] [--markdown <file>]
  test_strategy.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  test_strategy.py build --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]

draw is not built. The rules are in ../references/checks.md. Exit codes: 0 pass, 1 fail, 2 bad input.
"""
import argparse
import datetime
import fnmatch
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(SKILL.parent / 'change' / 'scripts'))
import links as L  # noqa: E402
import stage_contract as SC  # noqa: E402

STAGE = 'test-strategy'
SCHEMA_PATH = SKILL / 'references' / 'test-strategy.schema.json'
SOURCE_NAME = 'skills/test-strategy/references/test-strategy.schema.json'
AUTHORED = 'test-strategy-v1-[0-9]*.json'
REQUIRED = ('requirements', 'use-cases', 'fmea', 'decision-network', 'n2')
OPTIONAL = ('interface-matrix', 'coding-guidelines', 'api-design')
INPUT_NAMES = ('tooling',)
ID_KEYS = {'interface-matrix': ('id', 'interface_id')}
ID_PATTERN = r'^(TG-\d+|TL-\d+|TF-\d+|TD-\d+|TP-\d+|EFF\.test-strategy\..+)$'
LISTS = (('gates', 'gate'), ('levels', 'level'), ('flows', 'flow'), ('dispositions', 'disposition'), ('placements', 'placement'))
KINDS = {'TG': 'gate', 'TL': 'level', 'TF': 'flow', 'TD': 'disposition', 'TP': 'placement'}
SECONDS = {'ms': 0.001, 's': 1, 'min': 60}
STAMP = re.compile(r'^\d{8}T\d{6}Z$')


class Absent(str):
    """A cite or value whose upstream copy or project input was not given. The text is the stage or input name."""


def short(text, size=300):
    text = str(text)
    return text if len(text) <= size else text[:size] + '...'


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def blank(v):
    return not (isinstance(v, str) and v.strip())


def schema():
    return SC.zod_view(json.loads(SCHEMA_PATH.read_text()))


def records(doc):
    """(kind, ID, element) for each record of the file, in the order of LISTS. An element with no ID is named by its JSON pointer."""
    out = []
    for key, kind in LISTS:
        items = doc.get(key) if isinstance(doc, dict) else None
        for i, e in enumerate(items if isinstance(items, list) else []):
            if isinstance(e, dict):
                rid = e.get('id')
                out.append((kind, rid if isinstance(rid, str) and rid else f'/{key}/{i}', e))
    return out


def cites_of(e):
    return [c for c in e.get('cites') or [] if isinstance(c, dict)] if isinstance(e.get('cites'), list) else []


def enforces_of(e):
    return [c for c in e.get('enforces') or [] if isinstance(c, dict)] if isinstance(e.get('enforces'), list) else []


def budget_of(e):
    return e.get('time_budget') if isinstance(e.get('time_budget'), dict) else None


# Upstream copies and project inputs.

def at_pointer(doc, pointer):
    cur = doc
    for part in pointer.split('/')[1:]:
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise KeyError(pointer)
    return cur


def pointer_hits(docs, pointer):
    hits = []
    for d in docs.values():
        try:
            hits.append(at_pointer(d, pointer))
        except KeyError:
            pass
    return hits


def walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for x in value.values():
            yield from walk_dicts(x)
    elif isinstance(value, list):
        for x in value:
            yield from walk_dicts(x)


def copy_ids(docs, keys=('id',)):
    """Record IDs of a copy: each value under one of the ID keys, and each map key shaped like an ID.
    A value under another key such as legacy_id is not a record ID."""
    out = set()
    for d in walk_dicts(docs):
        for k, x in d.items():
            if k in keys and isinstance(x, (str, int)) and not isinstance(x, bool):
                out.add(str(x))
            if L.ID_KEY.match(k):
                out.add(k)
    return out


def listed(docs, pattern, keys, id_keys=('id',)):
    """The IDs of the list elements under the keys of each file that matches the pattern, in file order.
    A file that is itself a list counts as the list."""
    out = []
    for name in sorted(docs):
        d = docs[name]
        if not fnmatch.fnmatch(name, pattern):
            continue
        lists = [d] if isinstance(d, list) else [d.get(k) for k in keys] if isinstance(d, dict) else []
        for items in lists:
            for x in items if isinstance(items, list) else []:
                rid = next((x[k] for k in id_keys if isinstance(x, dict) and isinstance(x.get(k), str)), None)
                if rid:
                    out.append(rid)
    return list(dict.fromkeys(out))


def parsed(value):
    if isinstance(value, str) and value.strip()[:1] in ('{', '['):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def source_number(v, stage, docs):
    """The number at the source of a value entry, or the reason there is none.

    stage and id: for requirements, a constant by id or name first, else the one element with that id. The number is the
    element's value, or with key, the member at that slash path of its value, or of the element when it has no value.
    stage and pointer: the one value at the pointer, and key walks into it the same way."""
    if 'pointer' in v:
        hits = pointer_hits(docs, v['pointer'])
        if len(hits) != 1:
            return f"{stage} holds {len(hits)} values at {v['pointer']}, and one is needed"
        name, value = f"{stage} {v['pointer']}", hits[0]
    else:
        name = str(v.get('id'))
        found = []
        if stage == 'requirements':
            found = [p for n, d in docs.items() if fnmatch.fnmatch(n, 'constants-*.json') and isinstance(d, dict)
                     for p in d.get('parameters') or [] if isinstance(p, dict) and name in (str(p.get('id')), str(p.get('name')))]
        if not found:
            keys = ID_KEYS.get(stage, ('id',))
            found = [x for x in walk_dicts(docs) if any(str(x.get(k)) == name for k in keys if k in x)]
        if len(found) != 1:
            return f'{stage} holds {len(found)} records {name}, and one is needed'
        value = found[0]['value'] if 'value' in found[0] else found[0]
    value = parsed(value)
    if 'key' in v:
        for part in str(v['key']).split('/'):
            value = parsed(value)
            if not isinstance(value, dict) or part not in value:
                return f"{name} has no key {v['key']}"
            value = value[part]
    return value if is_number(value) else f'{name} holds no number'


def read_input(path, name):
    if path is None:
        return None
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f'--{name} {path} cannot be read: {e}')
    if not isinstance(doc, dict) or not isinstance(doc.get('rows'), list):
        raise SC.BadInput(f'--{name} {path} holds no rows list')
    return [r for r in doc['rows'] if isinstance(r, dict)]


class Ctx:
    """What one check reads: the file, the upstream copies, the project inputs and the markdown."""

    def __init__(self, args, doc):
        self.doc = doc
        self.copy = args.copy
        self.ups = {}
        for stage in REQUIRED:
            if not args.upstream.get(stage):
                raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
            self.ups[stage] = SC.copy_docs(args.upstream[stage])
        for stage in OPTIONAL:
            self.ups[stage] = SC.copy_docs(args.upstream[stage]) if args.upstream.get(stage) else None
        self.inputs = {'tooling': read_input(args.tooling, 'tooling')}
        self.markdown = None
        if args.markdown is not None:
            try:
                self.markdown = Path(args.markdown).read_text()
            except (OSError, UnicodeDecodeError) as e:
                raise SC.BadInput(f'--markdown {args.markdown} cannot be read: {e}')
        self.recs = records(doc)
        self.levels = {rid for kind, rid, _ in self.recs if kind == 'level'}
        self.details = []
        self._ids = {}
        req = self.ups['requirements']
        self.frs = listed(req, 'requirements-[0-9]*.json', ('functional_requirements', 'rows'))
        self.nfrs = listed(req, 'requirements-[0-9]*.json', ('nonfunctional_requirements', 'nfrs'))
        self.budgets = set(listed(req, 'constants-*.json', ('parameters',)) + listed(req, 'budgets-*.json', ('budgets',)))
        self.decisions = set(listed(req, 'decisions-*.json', ('decisions',))) | set(
            listed(self.ups['decision-network'], 'decision-network-*.json', ('decisions',)))

    def of(self, kind):
        return [(rid, e) for k, rid, e in self.recs if k == kind]

    def ids(self, stage):
        if stage not in self._ids:
            self._ids[stage] = copy_ids(self.ups[stage], ID_KEYS.get(stage, ('id',)))
        return self._ids[stage]

    def note(self, rule_id, rid, text):
        self.details.append(f'{rule_id} {rid}: {short(text)}')


# The rules. Each one adds its entries to the report. references/checks.md states them.

def schema_problems(doc, jsonschema):
    """(record ID or JSON pointer, message) for each schema error. An error inside a record is named by the record ID."""
    out = []
    for e in sorted(jsonschema.Draft7Validator(schema()).iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path]):
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] in dict(LISTS) and isinstance(path[1], int):
            element = doc[path[0]][path[1]]
            rid = element.get('id') if isinstance(element, dict) else None
            name = rid if isinstance(rid, str) and rid else f'/{path[0]}/{path[1]}'
            out.append((name, f"field {'/'.join(str(p) for p in path[2:]) or '(record)'}: {short(e.message)}"))
        else:
            out.append(('/' + '/'.join(str(p) for p in path), short(e.message)))
    return out


def rule_s1(ctx, report, jsonschema):
    failing = []
    for name, message in schema_problems(ctx.doc, jsonschema):
        ctx.note('TS.S1', name, message)
        failing.append(name)
    report.per_record('TS.S1', 'TS.S1', list(dict.fromkeys(failing)))


def cite_problem(cite, ctx):
    """None when a cite resolves. An Absent when its copy or input was not given. Otherwise the reason it fails."""
    if 'level' in cite:
        return None if cite['level'] in ctx.levels else f"the file holds no level {cite['level']}"
    if 'input' in cite:
        name = cite['input']
        if name not in INPUT_NAMES:
            return f'{name} is not a project input of this stage'
        rows = ctx.inputs.get(name)
        if rows is None:
            return Absent(name)
        return None if str(cite.get('id')) in {str(r.get('id')) for r in rows} else f"{name} has no row {cite.get('id')}"
    stage = cite.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    docs = ctx.ups[stage]
    if docs is None:
        return Absent(stage)
    pointer, cid = cite.get('pointer'), cite.get('id')
    if pointer:
        hits = pointer_hits(docs, pointer)
        if not hits:
            return f'{stage} holds nothing at {pointer}'
        last = pointer.rsplit('/', 1)[-1].replace('~1', '/').replace('~0', '~')
        keys = ID_KEYS.get(stage, ('id',))
        if cid is not None and not any((isinstance(h, dict) and any(str(h.get(k)) == str(cid) for k in keys)) or last == str(cid) for h in hits):
            return f'{stage} {pointer} is not {cid}'
        return None
    return None if str(cid) in ctx.ids(stage) else f'{stage} has no record {cid}'


def value_entries(kind, e):
    return [budget_of(e)] if kind == 'gate' and budget_of(e) else []


def rule_r1(ctx, report):
    failing, absent = [], {}
    for kind, rid, e in ctx.recs:
        bad = False
        for cite in cites_of(e) + enforces_of(e):
            problem = cite_problem(cite, ctx)
            if isinstance(problem, Absent):
                absent.setdefault(str(problem), [])
                if rid not in absent[str(problem)]:
                    absent[str(problem)].append(rid)
            elif problem:
                ctx.note('TS.R1', rid, problem)
                bad = True
        for v in value_entries(kind, e):
            if v.get('stage') in OPTIONAL and ctx.ups[v['stage']] is None:
                absent.setdefault(v['stage'], [])
                if rid not in absent[v['stage']]:
                    absent[v['stage']].append(rid)
        if bad:
            failing.append(rid)
    report.per_record('TS.R1', 'TS.R1', failing)
    for stage in OPTIONAL:
        if stage in absent:
            report.not_run(f'TS.R1.{stage}', 'TS.R1', 'stage', f"no --upstream {stage}=<copy>, cited by {', '.join(absent[stage])}")
    for name in INPUT_NAMES:
        if name in absent:
            report.not_run(f'TS.R1.{name}', 'TS.R1', 'stage', f"no --{name} input, cited by {', '.join(absent[name])}")


def budget_form(tb):
    """The local problem of a gate time budget: absent, a number with no unit or no source, or a null with no Estimate mark."""
    if tb is None:
        return 'the gate has no time budget'
    if tb.get('value') is None:
        return None if tb.get('basis') == 'Estimate' else 'a time budget with no number must be marked Estimate'
    if not is_number(tb.get('value')):
        return 'the time budget is not a number'
    if tb.get('unit') not in SECONDS:
        return f"the time budget has no unit of {', '.join(SECONDS)}"
    if tb.get('basis') != 'Measured' and (not tb.get('stage') or not (tb.get('id') or tb.get('pointer'))):
        return 'the time budget number has no source'
    return None


def measured_seconds(level):
    m = level.get('measured')
    return m['value'] * SECONDS[m['unit']] if isinstance(m, dict) and is_number(m.get('value')) and m.get('unit') in SECONDS else None


def measured_problem(tb, gate, levels):
    """None when a Measured budget is at least the sum of the measured times of the levels of its gate. Otherwise the reason."""
    ids = [str(x) for x in gate.get('levels')] if isinstance(gate.get('levels'), list) else []
    unmeasured = [i for i in ids if i in levels and measured_seconds(levels[i]) is None]
    if unmeasured:
        return f"a measured budget needs a measured time on {', '.join(unmeasured)}"
    total = sum(measured_seconds(levels[i]) for i in ids if i in levels)
    seconds = tb['value'] * SECONDS[tb['unit']]
    return f"{budget_text(tb)} is under the measured {total:g} s of the levels" if seconds < total else None


def value_problem(v, ctx):
    """None when a value with a number equals its source or its copy is absent. Otherwise the reason."""
    stage = v.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    if ctx.ups[stage] is None:
        return None
    source = source_number(v, stage, ctx.ups[stage])
    if isinstance(source, str):
        return source
    return None if source == v['value'] else f"{v['value']:g} differs from {source:g} at the source"


def rule_r2(ctx, report):
    failing = []
    allowed = set(ctx.nfrs) | ctx.budgets
    for rid, e in ctx.of('gate'):
        problems = []
        if not any(c.get('stage') == 'requirements' and str(c.get('id')) in allowed for c in cites_of(e)):
            problems.append('the gate cites no budget, constant or NFR of the requirements copy')
        tb = budget_of(e)
        form = budget_form(tb)
        if form:
            problems.append(form)
        elif is_number(tb.get('value')):
            problem = measured_problem(tb, e, dict(ctx.of('level'))) if tb.get('basis') == 'Measured' else value_problem(tb, ctx)
            if problem:
                problems.append(f'time budget: {problem}')
        for p in problems:
            ctx.note('TS.R2', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('TS.R2', 'TS.R2', failing)


def level_covered(ctx):
    covered = set()
    for _, e in ctx.of('gate'):
        covered |= {str(x) for x in e.get('levels') or [] if isinstance(e.get('levels'), list)}
    for _, e in ctx.of('disposition'):
        if not blank(e.get('reason')):
            covered |= {c['level'] for c in cites_of(e) if 'level' in c}
    return covered


def placement_problem(e, ctx):
    gate = dict(ctx.of('gate')).get(str(e.get('gate')))
    if gate is None:
        return f"the file holds no gate {e.get('gate')}"
    if str(e.get('level')) not in ctx.levels:
        return f"the file holds no level {e.get('level')}"
    if str(e.get('level')) not in (gate.get('levels') if isinstance(gate.get('levels'), list) else []):
        return f"the gate {e.get('gate')} does not run level {e.get('level')}"
    return None


def rule_r3(ctx, report):
    failing = []
    covered = level_covered(ctx)
    for kind, rid, e in ctx.recs:
        if kind == 'gate':
            missing = [str(x) for x in e.get('levels') or [] if str(x) not in ctx.levels] if isinstance(e.get('levels'), list) else []
            if missing:
                ctx.note('TS.R3', rid, f"lists {', '.join(missing)}, and the file holds no such level")
                failing.append(rid)
        elif kind == 'level' and rid not in covered:
            ctx.note('TS.R3', rid, 'the level is in no gate and has no disposition with a reason')
            failing.append(rid)
        elif kind == 'placement' and placement_problem(e, ctx):
            ctx.note('TS.R3', rid, placement_problem(e, ctx))
            failing.append(rid)
    report.per_record('TS.R3', 'TS.R3', failing)


def flow_problem(e):
    if blank(e.get('command')):
        return 'the flow names no command'
    if blank(e.get('expect')):
        return 'the flow names no expected result'
    return None


def rule_r4(ctx, report):
    failing = []
    for rid, e in ctx.of('flow'):
        problem = flow_problem(e)
        if not problem and e.get('level') is not None and str(e['level']) not in ctx.levels:
            problem = f"the flow names level {e['level']}, and the file holds no such level"
        if problem:
            ctx.note('TS.R4', rid, problem)
            failing.append(rid)
    report.per_record('TS.R4', 'TS.R4', failing)


def budget_text(tb):
    return f"{tb['value']:g} {tb['unit']}"


def rule_r8(ctx, report):
    failing, before = [], None
    for rid, e in ctx.of('gate'):
        tb = budget_of(e)
        if tb and tb.get('value') is None and tb.get('basis') == 'Estimate':
            ctx.note('TS.R8', rid, 'skipped, its time budget is Estimate')
            continue
        if not (tb and is_number(tb.get('value')) and tb.get('unit') in SECONDS):
            ctx.note('TS.R8', rid, 'skipped, it has no time budget with a number and a unit')
            continue
        seconds = tb['value'] * SECONDS[tb['unit']]
        if before and seconds < before[0]:
            failing.append(f'{rid}: {budget_text(tb)} is under {budget_text(before[2])} of {before[1]}')
        before = (seconds, rid, tb)
    report.rule('TS.R8', 'TS.R8', 'stage', failing)


def rule_r9(ctx, report):
    seen, failing = set(), []
    for _, rid, _ in ctx.recs:
        if rid in seen and rid not in failing:
            ctx.note('TS.R9', rid, 'the ID is used twice')
            failing.append(rid)
        seen.add(rid)
    prov = os.path.join(ctx.copy, SC.PROVENANCE) if os.path.isdir(ctx.copy) else None
    if prov and os.path.exists(prov):
        with open(prov) as f:
            applied = json.load(f).get('applied') or []
        retired = set()
        for a in applied:
            if not isinstance(a, dict):
                continue
            if a.get('action') == 'retire':
                retired.add(str(a.get('id')))
            elif a.get('action') == 'add' and str(a.get('id')) in retired and str(a.get('id')) not in failing:
                ctx.note('TS.R9', a.get('id'), 'the ID was retired and then added again')
                failing.append(str(a.get('id')))
    report.per_record('TS.R9', 'TS.R9', failing)


def rule_r10(ctx, report):
    if ctx.markdown is None:
        report.not_run('TS.R10', 'TS.R10', 'stage', 'no --markdown input, so the markdown is not read')
        return
    report.rule('TS.R10', 'TS.R10', 'stage', markdown_problems(ctx.markdown, ctx.doc))


def cite_kind(cite, ctx):
    """use case, requirement or decision, for a cite that resolves to one. None otherwise."""
    stage, cid = cite.get('stage'), str(cite.get('id'))
    if 'id' not in cite or cite_problem(cite, ctx) is not None:
        return None
    if stage == 'use-cases':
        return 'use case'
    if stage == 'requirements' and cid in ctx.frs + ctx.nfrs:
        return 'requirement'
    if stage in ('requirements', 'decision-network') and cid in ctx.decisions:
        return 'decision'
    return None


def disposition_problem(e):
    """A disposition of this stage cites exactly one level. Dispositions of requirements, NFRs and interfaces are in the acceptance suite."""
    cites = cites_of(e)
    if len(cites) != 1:
        return f'the disposition cites {len(cites)} records, and a disposition cites exactly one level'
    if 'level' not in cites[0]:
        return f'the disposition cites {cite_text(cites[0])}, and a disposition of this stage cites a level'
    return None


def rule_r11(ctx, report):
    failing = []
    for kind, rid, e in ctx.recs:
        cites, problem = cites_of(e), None
        if kind in ('level', 'flow') and not cites:
            problem = f'the {kind} has no cite'
        elif kind == 'flow' and not any(cite_kind(c, ctx) for c in cites) and all(cite_problem(c, ctx) is None for c in cites):
            problem = 'the flow cites no use case, requirement or decision'
        elif kind == 'disposition' and disposition_problem(e):
            problem = disposition_problem(e)
        if problem:
            ctx.note('TS.R11', rid, problem)
            failing.append(rid)
    report.per_record('TS.R11', 'TS.R11', failing)


def contract_check(args, report):
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    doc = SC.one_doc(args.docs, AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the test strategy file must be a JSON object')
    ctx = Ctx(args, doc)
    report.source(SOURCE_NAME, '', SC.sha256_bytes(SCHEMA_PATH))
    rule_s1(ctx, report, jsonschema)
    for run in (rule_r1, rule_r2, rule_r3, rule_r4, rule_r8, rule_r9, rule_r10, rule_r11):
        run(ctx, report)
    for line in ctx.details:
        print(line)


# apply: the shape, the schema and the rules that read no other stage.

def local_problems(kind, rid, e):
    out = []
    if kind == 'gate':
        if not any(c.get('stage') == 'requirements' for c in cites_of(e)):
            out.append(f'{rid}: TS.R2 the gate cites no record of the requirements copy')
        if budget_form(budget_of(e)):
            out.append(f'{rid}: TS.R2 {budget_form(budget_of(e))}')
    elif kind == 'flow' and flow_problem(e):
        out.append(f'{rid}: TS.R4 {flow_problem(e)}')
    if kind in ('level', 'flow') and not cites_of(e):
        out.append(f'{rid}: TS.R11 the {kind} has no cite')
    elif kind == 'disposition' and disposition_problem(e):
        out.append(f'{rid}: TS.R11 {disposition_problem(e)}')
    return out


def contract_apply(records_in, args):
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    problems = SC.record_shape_problems(records_in, ID_PATTERN)
    root = schema()
    for r in records_in:
        if not isinstance(r, dict) or not isinstance(r.get('id'), str):
            continue
        rid, body = r['id'], r.get('body')
        kind = KINDS.get(rid.split('-', 1)[0])
        if kind is None or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
            continue
        element = {**body, 'id': rid}
        errors = sorted(jsonschema.Draft7Validator({**root['definitions'][kind], 'definitions': root['definitions']}).iter_errors(element),
                        key=lambda e: [str(p) for p in e.absolute_path])
        problems += [f"{rid}: TS.S1 field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {short(e.message)}" for e in errors]
        if not errors:
            problems += local_problems(kind, rid, element)
    return problems


# build: the markdown, from the one authored file.

SECTIONS = (('gate', 'Gates', 'gates', ('ID', 'Moment', 'Levels', 'Time budget', 'Cites', 'Enforces')),
            ('level', 'Levels', 'levels', ('ID', 'Name', 'Command', 'Needs a stack', 'Measured', 'Cites')),
            ('flow', 'Acceptance flows', 'flows', ('ID', 'Command', 'Expected result', 'Level', 'Cites')),
            ('disposition', 'Dispositions', 'dispositions', ('ID', 'Cites', 'Reason')),
            ('placement', 'Placements', 'placements', ('ID', 'Test', 'Level', 'Gate')))
LABEL = {'gate': 'gate', 'level': 'level', 'flow': 'flow', 'disposition': 'disposition', 'placement': 'placement'}
# The fields each row must hold, read back by markdown_problems.
HELD = {'gate': (('moment', 'moment'),), 'level': (('command', 'command'),), 'flow': (('command', 'command'), ('expect', 'expected result')),
        'disposition': (('reason', 'reason'),), 'placement': (('test', 'test'),)}


def cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def cite_text(c):
    if 'level' in c:
        return f"level {c['level']}"
    if 'input' in c:
        return f"{c['input']} {c.get('id', '')}"
    return ' '.join(str(x) for x in (c.get('stage'), c.get('id'), c.get('pointer')) if x)


def value_text(v):
    if v.get('value') is None:
        return 'Estimate'
    if v.get('basis') == 'Measured':
        return f"{v['value']:g} {v.get('unit', '')} measured"
    unit = f" {v['unit']}" if v.get('unit') else ''
    key = f" {v['key']}" if v.get('key') else ''
    return f"{v['value']:g}{unit} from {cite_text(v)}{key}" if is_number(v['value']) else str(v['value'])


def counts(doc):
    n = {kind: sum(1 for k, _, _ in records(doc) if k == kind) for _, kind in LISTS}
    return ', '.join(f'{n[kind]} {LABEL[kind] if n[kind] == 1 else plural}' for kind, _, plural, _ in SECTIONS if n[kind] or kind != 'placement')


def row_cells(kind, e):
    cites = ', '.join(cite_text(c) for c in cites_of(e))
    if kind == 'gate':
        levels = e.get('levels') if isinstance(e.get('levels'), list) else []
        return [e.get('moment', ''), ', '.join(str(x) for x in levels), value_text(budget_of(e)) if budget_of(e) else '', cites,
                ', '.join(cite_text(c) for c in enforces_of(e))]
    if kind == 'level':
        m = e.get('measured') if isinstance(e.get('measured'), dict) else None
        return [e.get('name', ''), e.get('command', ''), 'yes' if e.get('needs_stack') is True else 'no',
                f"{m.get('value'):g} {m.get('unit')} on {m.get('machine')}, {m.get('date')}" if m and is_number(m.get('value')) else '', cites]
    if kind == 'flow':
        return [e.get('command', ''), e.get('expect', ''), e.get('level', ''), cites]
    if kind == 'placement':
        return [e.get('test', ''), e.get('level', ''), e.get('gate', '')]
    return [cites, e.get('reason', '')]


def markdown(doc):
    out = [f"# Test strategy, {doc.get('project', '') if isinstance(doc, dict) else ''}", '',
           'Built from the authored JSON file by `test_strategy.py build`. Edit the JSON and build again.', '',
           f'Counts: {counts(doc)}.']
    for kind, title, _, header in SECTIONS:
        if kind == 'placement' and not any(k == kind for k, _, _ in records(doc)):
            continue
        out += ['', f'## {title}', '', '| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
        for k, rid, e in records(doc):
            if k == kind:
                out.append('| ' + ' | '.join(cell(x) for x in [rid] + row_cells(kind, e)) + ' |')
    return '\n'.join(out) + '\n'


def markdown_problems(text, doc):
    """Read the markdown back: the counts line, then per section the record rows in file order, each holding its fields."""
    titles = {title: kind for kind, title, _, _ in SECTIONS}
    found, section = {kind: [] for _, kind in LISTS}, None
    for line in text.splitlines():
        if line.startswith('## '):
            section = titles.get(line[3:].strip())
        elif section and line.startswith('| ') and not line.startswith('| ID |'):
            found[section].append((line.split('|')[1].strip(), line))
    out = []
    if f'Counts: {counts(doc)}.' not in text.splitlines():
        out.append(f'the counts line is missing or differs from {counts(doc)}')
    for kind, _, plural, _ in SECTIONS:
        want = [(rid, e) for k, rid, e in records(doc) if k == kind]
        got = found[kind]
        if [g for g, _ in got] != [rid for rid, _ in want]:
            out.append(f"the {LABEL[kind]} rows are {', '.join(g for g, _ in got) or 'none'}, not the {len(want)} {plural} of the file in order")
            continue
        for (rid, e), (_, line) in zip(want, got):
            for field, name in HELD[kind]:
                value = e.get(field, '')
                if cell(value) not in line:
                    out.append(f'{rid}: the row does not hold the {name}')
    return out


def build_main(argv):
    if not argv or argv[0] != 'build':
        print('test_strategy.py has the commands apply, check and build. draw is not built.', file=sys.stderr)
        return SC.BAD_INPUT
    ap = argparse.ArgumentParser(prog='test_strategy.py build')
    ap.add_argument('--copy', required=True, help='the authored file, or a copy folder that holds it')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--stamp', default=None)
    try:
        args = ap.parse_args(argv[1:])
    except SystemExit:
        return SC.BAD_INPUT
    try:
        try:
            import jsonschema
        except ImportError:
            raise SC.BadInput('the jsonschema module is missing')
        stamp = args.stamp or datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        if not STAMP.match(stamp):
            raise SC.BadInput(f'--stamp must be YYYYMMDDTHHMMSSZ, got {stamp}')
        doc = SC.one_doc(SC.copy_docs(args.copy), AUTHORED)
        if not isinstance(doc, dict):
            raise SC.BadInput('the test strategy file must be a JSON object')
        failures = [f'TS.S1 {name}: {message}' for name, message in schema_problems(doc, jsonschema)]
        if not failures:
            text = markdown(doc)
            failures += [f'markdown export: {p}' for p in markdown_problems(text, doc)]
        if failures:
            print(f'FAIL {STAGE} build: {len(failures)} problems. Nothing written.')
            for f in failures:
                print(' ', f)
            return SC.FAIL
        path = Path(args.out_dir) / f'test-strategy-{stamp}.md'
        SC.write_new(str(path), text)
        print(f'PASS {STAGE} build: {path}')
        return SC.PASS
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT


if __name__ == '__main__':
    raise SystemExit(SC.main(STAGE, sys.argv[1:], build_main, apply=contract_apply, check=contract_check,
                             check_flags=(('--tooling', {'default': None}), ('--markdown', {'default': None}))))
