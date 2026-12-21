#!/usr/bin/env python3
"""prd:acceptance-suite, the owning script of the acceptance-suite stage. Python 3 standard library and jsonschema.

  acceptance_suite.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>... [--markdown <file>]
  acceptance_suite.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  acceptance_suite.py build --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]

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

STAGE = 'acceptance-suite'
SCHEMA_PATH = SKILL / 'references' / 'acceptance-suite.schema.json'
SOURCE_NAME = 'skills/acceptance-suite/references/acceptance-suite.schema.json'
AUTHORED = 'acceptance-suite-v1-[0-9]*.json'
REQUIRED = ('requirements', 'n2', 'test-strategy')
OPTIONAL = ('interface-matrix', 'api-design')
ID_KEYS = {'interface-matrix': ('id', 'interface_id')}
# The test strategy holds TD-<n> too, and check.py T6 allows a record ID once in a change. So the change record of a disposition
# carries PREFIX, as ACC.TD-5. The element in the file keeps TD-5. A test row keeps TR-<n>.
PREFIX = 'ACC.'
SHARED_ID = re.compile(r'^TD-\d+$')
PREFIXED_ID = re.compile(r'^(TD|RV)-\d+$')
ID_PATTERN = r'^(TR-\d+|ACC\.(TD|RV)-\d+|EFF\.acceptance-suite\..+)$'
LISTS = (('test_rows', 'test_row'), ('dispositions', 'disposition'))
KINDS = {'TR': 'test_row', 'TD': 'disposition', 'RV': 'review'}
STAMP = re.compile(r'^\d{8}T\d{6}Z$')


class Absent(str):
    """A cite or value whose upstream copy was not given. The text is the stage name."""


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


def pass_values(e):
    pc = e.get('pass_condition') if isinstance(e.get('pass_condition'), dict) else {}
    values = pc.get('values') if isinstance(pc.get('values'), dict) else {}
    return {k: v for k, v in values.items() if isinstance(v, dict)}


def pass_text(e):
    pc = e.get('pass_condition') if isinstance(e.get('pass_condition'), dict) else {}
    return str(pc.get('text', ''))


# Numbers of a text. A digit that is part of an ID, a word or a path is not a number. Text in backticks is code.

CODE = re.compile(r'`[^`]*`')
NUMBER = re.compile(r'(?<![\w.\-/,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w\-/]|[.,]\d)')


def number_tokens(text):
    out = []
    for m in NUMBER.finditer(CODE.sub(' ', str(text))):
        digits = m.group(1).replace(',', '') + (m.group(2) or '')
        out.append(float(digits) if '.' in digits else int(digits))
    return out


# Upstream copies.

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
    """The IDs of the list elements under the keys of each file that matches the pattern, in file order."""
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


class Ctx:
    """What one check reads: the file, the upstream copies and the markdown."""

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
        self.markdown = None
        if args.markdown is not None:
            try:
                self.markdown = Path(args.markdown).read_text()
            except (OSError, UnicodeDecodeError) as e:
                raise SC.BadInput(f'--markdown {args.markdown} cannot be read: {e}')
        self.recs = records(doc)
        self.details = []
        self._ids = {}
        req = self.ups['requirements']
        self.frs = listed(req, 'requirements-[0-9]*.json', ('functional_requirements', 'rows'))
        self.nfrs = listed(req, 'requirements-[0-9]*.json', ('nonfunctional_requirements', 'nfrs'))
        self.levels = set(listed(self.ups['test-strategy'], 'test-strategy-v1-[0-9]*.json', ('levels',)))
        im = self.ups['interface-matrix']
        self.interfaces = None if im is None else listed(im, '*.json', ('interfaces',), ('interface_id', 'id')) + listed(
            im, '*.json', ('external_interfaces',))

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
        ctx.note('AS.S1', name, message)
        failing.append(name)
    report.per_record('AS.S1', 'AS.S1', list(dict.fromkeys(failing)))


def cite_problem(cite, ctx):
    """None when a cite resolves. An Absent when its copy was not given. Otherwise the reason it fails."""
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


def rule_r1(ctx, report):
    failing, absent = [], {}
    for kind, rid, e in ctx.recs:
        bad = False
        for cite in cites_of(e):
            problem = cite_problem(cite, ctx)
            if isinstance(problem, Absent):
                absent.setdefault(str(problem), [])
                if rid not in absent[str(problem)]:
                    absent[str(problem)].append(rid)
            elif problem:
                ctx.note('AS.R1', rid, problem)
                bad = True
        for v in pass_values(e).values():
            if v.get('stage') in OPTIONAL and ctx.ups[v['stage']] is None:
                absent.setdefault(v['stage'], [])
                if rid not in absent[v['stage']]:
                    absent[v['stage']].append(rid)
        if bad:
            failing.append(rid)
    report.per_record('AS.R1', 'AS.R1', failing)
    for stage in OPTIONAL:
        if stage in absent:
            report.not_run(f'AS.R1.{stage}', 'AS.R1', 'stage', f"no --upstream {stage}=<copy>, cited by {', '.join(absent[stage])}")


def rule_r2(ctx, report):
    failing = []
    for rid, e in ctx.of('test_row'):
        if str(e.get('level')) not in ctx.levels:
            ctx.note('AS.R2', rid, f"names level {e.get('level')}, and the test-strategy copy holds no such level")
            failing.append(rid)
    report.per_record('AS.R2', 'AS.R2', failing)


def rule_r3(ctx, report):
    rows, disposed = {}, set()
    for _, e in ctx.of('test_row'):
        for c in cites_of(e):
            key = (c.get('stage'), str(c.get('id')))
            rows[key] = rows.get(key, 0) + 1
    for _, e in ctx.of('disposition'):
        if not blank(e.get('reason')):
            disposed |= {(c.get('stage'), str(c.get('id'))) for c in cites_of(e)}
    targets = [('requirements', i) for i in ctx.frs + ctx.nfrs]
    targets += [('interface-matrix', i) for i in ctx.interfaces or []]
    failing = []
    for key in targets:
        n = rows.get(key, 0)
        if n > 1:
            ctx.note('AS.R3', key[1], f'{n} test rows cite it, and one is allowed')
            failing.append(key[1])
        elif n == 0 and key not in disposed:
            ctx.note('AS.R3', key[1], 'no test row cites it, and no disposition with a reason')
            failing.append(key[1])
    report.rule('AS.R3', 'AS.R3', 'stage', failing)
    if ctx.interfaces is None:
        report.not_run('AS.R3.interface-matrix', 'AS.R3', 'stage', 'no --upstream interface-matrix=<copy>, so no interface is judged')


def row_problems(e):
    """The local problems of a test row: the cite count and the value count."""
    out = []
    if len(cites_of(e)) != 1:
        out.append(f'the row cites {len(cites_of(e))} records, and a test row cites exactly one')
    if len(pass_values(e)) > 1:
        out.append(f'the pass condition holds {len(pass_values(e))} values, and one condition compares one value')
    return out


def target_problem(cite, ctx, what):
    """Why one cite is not a requirement, an NFR or an interface. None when it is, or when the cite rule owns it."""
    if cite_problem(cite, ctx) is not None:
        return None
    if 'id' not in cite:
        return f'the {what} cite names no record ID'
    stage, cid = cite['stage'], str(cite['id'])
    if stage == 'requirements' and cid in ctx.frs + ctx.nfrs:
        return None
    if stage == 'interface-matrix' and cid in (ctx.interfaces or []):
        return None
    return f'the {what} cites {stage} {cid}, which is not a requirement, an NFR or an interface'


def rule_r4(ctx, report):
    failing = []
    for rid, e in ctx.of('test_row'):
        problems = row_problems(e)
        if len(cites_of(e)) == 1:
            target = target_problem(cites_of(e)[0], ctx, 'row')
            problems += [target] if target else []
        for p in problems:
            ctx.note('AS.R4', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('AS.R4', 'AS.R4', failing)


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


def rule_r5(ctx, report):
    failing = []
    for rid, e in ctx.of('test_row'):
        values = pass_values(e)
        numbers = [v['value'] for v in values.values() if is_number(v.get('value'))]
        problems = [f'the text number {n:g} has no value' for n in number_tokens(pass_text(e)) if n not in numbers]
        for name, v in values.items():
            if is_number(v.get('value')):
                problem = value_problem(v, ctx)
                if problem:
                    problems.append(f'{name}: {problem}')
        for p in problems:
            ctx.note('AS.R5', rid, p)
        if problems:
            failing.append(rid)
    report.per_record('AS.R5', 'AS.R5', failing)


def rule_r6(ctx, report):
    seen, failing = set(), []
    for _, rid, _ in ctx.recs:
        if rid in seen and rid not in failing:
            ctx.note('AS.R6', rid, 'the ID is used twice')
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
            eid = element_id(str(a.get('id')))
            if a.get('action') == 'retire':
                retired.add(eid)
            elif a.get('action') == 'add' and eid in retired and eid not in failing:
                ctx.note('AS.R6', eid, 'the ID was retired and then added again')
                failing.append(eid)
    report.per_record('AS.R6', 'AS.R6', failing)


def rule_r7(ctx, report):
    if ctx.markdown is None:
        report.not_run('AS.R7', 'AS.R7', 'stage', 'no --markdown input, so the markdown is not read')
        return
    report.rule('AS.R7', 'AS.R7', 'stage', markdown_problems(ctx.markdown, ctx.doc))


def disposition_problem(e):
    n = len(cites_of(e))
    return None if n == 1 else f'the disposition cites {n} records, and a disposition cites exactly one'


def rule_r8(ctx, report):
    failing = []
    for rid, e in ctx.of('disposition'):
        problem = disposition_problem(e) or target_problem(cites_of(e)[0], ctx, 'disposition')
        if problem:
            ctx.note('AS.R8', rid, problem)
            failing.append(rid)
    report.per_record('AS.R8', 'AS.R8', failing)


def rule_r9(ctx, report):
    failing = SC.unread_rows(ctx.doc.get('reviews'), [rid for rid, _ in ctx.of('test_row')])
    for rid in failing:
        ctx.note('AS.R9', rid, 'no independent read covers the pass condition with all four tests')
    report.per_record('AS.R9', 'AS.R9', failing)


def contract_check(args, report):
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    doc = SC.one_doc(args.docs, AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the acceptance suite file must be a JSON object')
    ctx = Ctx(args, doc)
    report.source(SOURCE_NAME, '', SC.sha256_bytes(SCHEMA_PATH))
    rule_s1(ctx, report, jsonschema)
    for run in (rule_r1, rule_r2, rule_r3, rule_r4, rule_r5, rule_r6, rule_r7, rule_r8, rule_r9):
        run(ctx, report)
    for line in ctx.details:
        print(line)


# apply: the shape, the schema and the rules that read no other stage.

def local_problems(kind, rid, e):
    if kind == 'test_row':
        return [f'{rid}: AS.R4 {p}' for p in row_problems(e)]
    if kind == 'review':
        return []
    problem = disposition_problem(e)
    return [f'{rid}: AS.R8 {problem}'] if problem else []


def element_id(rid):
    """The ID of the element a change record lands on: the record ID without PREFIX. Only a disposition and a review carry it."""
    return rid[len(PREFIX):] if rid.startswith(PREFIX) and PREFIXED_ID.match(rid[len(PREFIX):]) else rid


def bare_id_problems(records_in, problems):
    """The ID pattern line of a bare TD-<n> record, as a line that names the prefixed ID to write."""
    for r in records_in:
        rid = r.get('id') if isinstance(r, dict) else None
        if isinstance(rid, str) and SHARED_ID.match(rid):
            line = f'{rid}: the ID does not match {ID_PATTERN}'
            say = f'{rid}: write the record ID as {PREFIX}{rid}. The prefix keeps it apart from the test strategy record {rid} in check T6'
            problems = [say if p == line else p for p in problems]
    return problems


def contract_apply(records_in, args):
    """A problem line names the record ID as the delta holds it. The element is built and judged under its own ID."""
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    problems = bare_id_problems(records_in, SC.record_shape_problems(records_in, ID_PATTERN))
    root = schema()
    for r in records_in:
        if not isinstance(r, dict) or not isinstance(r.get('id'), str):
            continue
        rid, body = r['id'], r.get('body')
        eid = element_id(rid)
        kind = KINDS.get(eid.split('-', 1)[0])
        if kind is None or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
            continue
        element = {**body, 'id': eid}
        errors = sorted(jsonschema.Draft7Validator({**root['definitions'][kind], 'definitions': root['definitions']}).iter_errors(element),
                        key=lambda e: [str(p) for p in e.absolute_path])
        problems += [f"{rid}: AS.S1 field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {short(e.message)}" for e in errors]
        if not errors:
            problems += local_problems(kind, rid, element)
    return problems


# build: the markdown, from the one authored file.

SECTIONS = (('test_row', 'Test rows', 'test rows', ('ID', 'Cites', 'Level', 'Pass condition', 'Values')),
            ('disposition', 'Dispositions', 'dispositions', ('ID', 'Cites', 'Reason')))
LABEL = {'test_row': 'test row', 'disposition': 'disposition'}
# The field each row must hold, read back by markdown_problems.
HELD = {'test_row': (None, 'pass condition'), 'disposition': ('reason', 'reason')}


def cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def cite_text(c):
    return ' '.join(str(x) for x in (c.get('stage'), c.get('id'), c.get('pointer')) if x)


def value_text(v):
    if v.get('value') is None:
        return 'Estimate'
    key = f" {v['key']}" if v.get('key') else ''
    return f"{v['value']:g} from {cite_text(v)}{key}" if is_number(v['value']) else str(v['value'])


def counts(doc):
    n = {kind: sum(1 for k, _, _ in records(doc) if k == kind) for _, kind in LISTS}
    return ', '.join(f'{n[kind]} {LABEL[kind] if n[kind] == 1 else plural}' for kind, _, plural, _ in SECTIONS)


def row_cells(kind, e):
    cites = ', '.join(cite_text(c) for c in cites_of(e))
    if kind == 'test_row':
        values = ', '.join(f'{k} {value_text(v)}' for k, v in pass_values(e).items())
        return [cites, e.get('level', ''), pass_text(e), values]
    return [cites, e.get('reason', '')]


def markdown(doc):
    out = [f"# Acceptance suite, {doc.get('project', '') if isinstance(doc, dict) else ''}", '',
           'Built from the authored JSON file by `acceptance_suite.py build`. Edit the JSON and build again.', '',
           f'Counts: {counts(doc)}.']
    for kind, title, _, header in SECTIONS:
        out += ['', f'## {title}', '', '| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
        for k, rid, e in records(doc):
            if k == kind:
                out.append('| ' + ' | '.join(cell(x) for x in [rid] + row_cells(kind, e)) + ' |')
    return '\n'.join(out) + '\n'


def markdown_problems(text, doc):
    """Read the markdown back: the counts line, then per section the record rows in file order, each holding its field."""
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
        field, name = HELD[kind]
        for (rid, e), (_, line) in zip(want, got):
            value = pass_text(e) if field is None else e.get(field, '')
            if cell(value) not in line:
                out.append(f'{rid}: the row does not hold the {name}')
    return out


def build_main(argv):
    if not argv or argv[0] != 'build':
        print('acceptance_suite.py has the commands apply, check and build. draw is not built.', file=sys.stderr)
        return SC.BAD_INPUT
    ap = argparse.ArgumentParser(prog='acceptance_suite.py build')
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
            raise SC.BadInput('the acceptance suite file must be a JSON object')
        failures = [f'AS.S1 {name}: {message}' for name, message in schema_problems(doc, jsonschema)]
        if not failures:
            text = markdown(doc)
            failures += [f'markdown export: {p}' for p in markdown_problems(text, doc)]
        if failures:
            print(f'FAIL {STAGE} build: {len(failures)} problems. Nothing written.')
            for f in failures:
                print(' ', f)
            return SC.FAIL
        path = Path(args.out_dir) / f'acceptance-suite-{stamp}.md'
        SC.write_new(str(path), text)
        print(f'PASS {STAGE} build: {path}')
        return SC.PASS
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT


if __name__ == '__main__':
    raise SystemExit(SC.main(STAGE, sys.argv[1:], build_main, apply=contract_apply, check=contract_check,
                             check_flags=(('--markdown', {'default': None}),)))
