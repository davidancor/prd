#!/usr/bin/env python3
"""prd:coding-guidelines, the owning script of the coding-guidelines stage. Python 3 standard library and jsonschema.

  coding_guidelines.py check --copy <copy> --report <report.json> --upstream <stage>=<copy>... [--tooling <file>] [--rule-catalog <file>]
  coding_guidelines.py apply --manifest <m> --cr <id> --records <records.json> --out-dir <plans>
  coding_guidelines.py build --copy <file or copy> --out-dir <dir> [--stamp <YYYYMMDDTHHMMSSZ>]

draw is not built. The rules are in ../references/checks.md. Exit codes: 0 pass, 1 fail, 2 bad input.
"""
import argparse
import copy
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

STAGE = 'coding-guidelines'
SCHEMA_PATH = SKILL / 'references' / 'coding-guidelines.schema.json'
CONVENTIONS_PATH = SKILL / 'references' / 'conventions.md'
SOURCE_NAMES = ('skills/coding-guidelines/references/coding-guidelines.schema.json', 'skills/coding-guidelines/references/conventions.md')
AUTHORED = 'coding-guidelines-v1-[0-9]*.json'
REQUIRED = ('requirements', 'fmea', 'decision-network', 'data-flows', 'form-function', 'n2')
OPTIONAL = ('class-model', 'data-schema', 'api-design')
INPUT_NAMES = ('tooling',)
NAMING_FIELDS = {'class-model': ('naming_rules',), 'data-schema': ('standard_rules', 'money_minor_suffix', 'fk_alias'),
                 'api-design': ('paths', 'resource_names', 'errors')}
ID_PATTERN = r'^(CG-\d+|CGD-\d+|TOOL\.(linter|formatter|test_framework)|EFF\.coding-guidelines\..+)$'
LISTS = (('tooling', 'tool'), ('rules', 'rule'), ('dispositions', 'disposition'))
STAMP = re.compile(r'^\d{8}T\d{6}Z$')


class Refused(Exception):
    """A build step that cannot go on. The message starts with the rule that refused it."""


class Absent(str):
    """A cite or value whose upstream copy or project input was not given. The text is the stage or input name."""


def short(text, size=300):
    text = str(text)
    return text if len(text) <= size else text[:size] + '...'


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def number(text):
    return float(text) if '.' in text else int(text)


def schema():
    return SC.zod_view(json.loads(SCHEMA_PATH.read_text()))


def records(doc):
    """(kind, ID, element) for each record of the file: tooling, then rules, then dispositions.
    An element with no ID is named by its JSON pointer."""
    out = []
    for key, kind in LISTS:
        items = doc.get(key) if isinstance(doc, dict) else None
        for i, e in enumerate(items if isinstance(items, list) else []):
            if isinstance(e, dict):
                rid = e.get('id')
                out.append((kind, rid if isinstance(rid, str) and rid else f'/{key}/{i}', e))
    return out


def cites_of(e):
    return [c for c in e.get('cites', []) if isinstance(c, dict)] if isinstance(e.get('cites'), list) else []


def enforcement(e):
    return e.get('enforcement') if isinstance(e.get('enforcement'), dict) else {}


def tool_entry(doc, slot):
    return next((t for t in doc.get('tooling') or [] if isinstance(t, dict) and t.get('id') == f'TOOL.{slot}'), None)


# Tokens of a rule text.

CODE = re.compile(r'`[^`]*`')
NUMBER = re.compile(r'(?<![\w.\-/,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w\-/]|[.,]\d)')
WORD = re.compile(r'[A-Za-z0-9_]+')
PATH = re.compile(r'(?<![\w.])/[\w{}<>.~-]+(?:/[\w{}<>.~-]*)*')
CASE_WORDS = {'snake_case', 'camelcase', 'pascalcase', 'constant_case', 'screaming_snake_case', 'kebab-case'}


def number_tokens(text):
    """The numbers of a text outside code spans. A digit that is part of an ID, a word or a path is not a number."""
    return [number(m.group(1).replace(',', '') + (m.group(2) or '')) for m in NUMBER.finditer(CODE.sub(' ', str(text)))]


def option_numbers(value):
    """Every number in a linter options value, in order. Booleans are not numbers."""
    if is_number(value):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [n for v in value for n in option_numbers(v)] if isinstance(value, list) else []


def name_tokens(text):
    """The names a text holds: each code span, each path that starts with a slash, each word with an underscore.
    The names of case styles, such as snake_case, are not names."""
    text = str(text)
    out = {s[1:-1].strip() for s in CODE.findall(text)}
    rest = CODE.sub(' ', text)
    out |= {m.group(0).rstrip('.') for m in PATH.finditer(rest)}
    out |= {w for w in WORD.findall(PATH.sub(' ', rest)) if '_' in w and w.strip('_')}
    return {t for t in out if t and t.lower() not in CASE_WORDS}


def path_prefix(path):
    """The literal start of a path pattern: /v2/<resource> gives /v2."""
    return re.split(r'[<{]', path, 1)[0].rstrip('/')


def conventions(path=CONVENTIONS_PATH):
    return set(re.findall(r'^\| (CV-\d+) \|', Path(path).read_text(), re.M))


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


def copy_ids(docs):
    """Record IDs of a copy: each value under an 'id' key, and each map key shaped like an ID.
    A value under another key such as legacy_id is not a record ID."""
    out = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k == 'id' and isinstance(x, (str, int)) and not isinstance(x, bool):
                    out.add(str(x))
                if L.ID_KEY.match(k):
                    out.add(k)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(docs)
    return out


def read_input(path, name):
    if path is None:
        return None
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SC.BadInput(f'--{name} {path} cannot be read: {e}')
    if not isinstance(doc, dict):
        raise SC.BadInput(f'--{name} {path} is not a JSON object')
    return doc


class Ctx:
    """What one check reads: the file, the upstream copies, the project inputs and the convention list."""

    def __init__(self, args, doc):
        self.doc = doc
        self.copy = args.copy
        self.docs = args.docs
        self.ups = {}
        for stage in REQUIRED:
            if not args.upstream.get(stage):
                raise SC.BadInput(f'check needs --upstream {stage}=<copy>')
            self.ups[stage] = SC.copy_docs(args.upstream[stage])
        for stage in OPTIONAL:
            self.ups[stage] = SC.copy_docs(args.upstream[stage]) if args.upstream.get(stage) else None
        tooling = read_input(args.tooling, 'tooling')
        if tooling is not None and not isinstance(tooling.get('rows'), list):
            raise SC.BadInput(f'--tooling {args.tooling} holds no rows list')
        self.inputs = {'tooling': [r for r in tooling['rows'] if isinstance(r, dict)] if tooling else None}
        self.catalog = read_input(args.rule_catalog, 'rule-catalog')
        self.conventions = conventions()
        self.recs = records(doc)
        self.rules = [(rid, e) for kind, rid, e in self.recs if kind == 'rule']
        self.details = []
        self._ids = {}

    def ids(self, stage):
        if stage not in self._ids:
            self._ids[stage] = copy_ids(self.ups[stage])
        return self._ids[stage]

    def tool(self, slot):
        entry = tool_entry(self.doc, slot)
        return entry.get('tool') if entry else None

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
        ctx.note('CG.S1', name, message)
        failing.append(name)
    report.per_record('CG.S1', 'CG.S1', list(dict.fromkeys(failing)))


def cite_problem(cite, ctx):
    """None when a cite resolves. An Absent when its copy or input was not given. Otherwise the reason it fails."""
    if 'convention' in cite:
        return None if cite['convention'] in ctx.conventions else f"convention {cite['convention']} is not in the list"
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
        if cid is not None and not any((isinstance(h, dict) and str(h.get('id')) == str(cid)) or last == str(cid) for h in hits):
            return f'{stage} {pointer} is not {cid}'
        return None
    return None if str(cid) in ctx.ids(stage) else f'{stage} has no record {cid}'


def rule_r1(ctx, report):
    failing, absent = [], {}
    for _, rid, e in ctx.recs:
        bad = False
        sources = list(cites_of(e))
        sources += [v for v in (e.get('values') or {}).values() if isinstance(v, dict) and v.get('stage') in OPTIONAL] if isinstance(e.get('values'), dict) else []
        for i, cite in enumerate(sources):
            problem = cite_problem(cite, ctx)
            if isinstance(problem, Absent):
                absent.setdefault(str(problem), [])
                if rid not in absent[str(problem)]:
                    absent[str(problem)].append(rid)
            elif problem and i < len(cites_of(e)):
                ctx.note('CG.R1', rid, problem)
                bad = True
        if bad:
            failing.append(rid)
    report.per_record('CG.R1', 'CG.R1', failing)
    for stage in OPTIONAL:
        if stage in absent:
            report.not_run(f'CG.R1.{stage}', 'CG.R1', 'stage', f"no --upstream {stage}=<copy>, cited by {', '.join(absent[stage])}")
    for name in INPUT_NAMES:
        if name in absent:
            report.not_run(f'CG.R1.{name}', 'CG.R1', 'stage', f"no --{name} input, cited by {', '.join(absent[name])}")


def rule_r2(ctx, report):
    failing = []
    for kind, rid, e in ctx.recs:
        if not cites_of(e):
            ctx.note('CG.R2', rid, 'the record has no cite')
            failing.append(rid)
        elif kind == 'rule' and not enforcement(e):
            ctx.note('CG.R2', rid, 'the rule has no enforcement')
            failing.append(rid)
    report.per_record('CG.R2', 'CG.R2', failing)


def linter_rules(ctx, tool):
    return [(rid, e) for rid, e in ctx.rules if enforcement(e).get('kind') == 'linter' and enforcement(e).get('tool') == tool]


def rule_r3(ctx, report):
    linter = ctx.tool('linter')
    if ctx.catalog is None:
        report.not_run('CG.R3', 'CG.R3', 'record', 'no --rule-catalog input')
        return
    if ctx.catalog.get('tool') != linter:
        report.not_run('CG.R3', 'CG.R3', 'record', f"the rule catalog is for {ctx.catalog.get('tool')}, and "
                       + (f'the tooling linter is {linter}' if linter else 'tooling names no linter'))
        return
    names = {str(n) for n in ctx.catalog.get('rules') or []}
    failing = []
    for rid, e in linter_rules(ctx, linter):
        if enforcement(e).get('rule_name') not in names:
            ctx.note('CG.R3', rid, f"{enforcement(e).get('rule_name')} is not in the rule catalog of {linter}")
            failing.append(rid)
    report.per_record('CG.R3', 'CG.R3', failing)


def grep_problem(enf):
    try:
        rx = re.compile(str(enf.get('pattern', '')))
    except re.error as e:
        return f'the pattern does not compile: {e}'
    if not rx.search(str(enf.get('positive_fixture', ''))):
        return 'the pattern misses its positive fixture'
    if rx.search(str(enf.get('negative_fixture', ''))):
        return 'the pattern matches its negative fixture'
    return None


def rule_r4(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        if enforcement(e).get('kind') == 'grep':
            problem = grep_problem(enforcement(e))
            if problem:
                ctx.note('CG.R4', rid, problem)
                failing.append(rid)
    report.per_record('CG.R4', 'CG.R4', failing)


def source_number(v, ctx):
    """The number at the source of a values entry, an Absent, or the reason there is none."""
    stage = v.get('stage')
    if stage not in REQUIRED + OPTIONAL:
        return f'{stage} is not an upstream stage of {STAGE}'
    docs = ctx.ups[stage]
    if docs is None:
        return Absent(stage)
    if 'pointer' in v:
        hits = pointer_hits(docs, v['pointer'])
        if len(hits) != 1:
            return f"{stage} holds {len(hits)} values at {v['pointer']}, and one is needed"
        value, name = hits[0], f"{stage} {v['pointer']}"
    else:
        name = str(v.get('id'))
        if stage == 'requirements':
            params = [p for n, d in docs.items() if fnmatch.fnmatch(n, 'constants-*.json') and isinstance(d, dict)
                      for p in d.get('parameters') or [] if isinstance(p, dict)]
            found = [p for p in params if name in (str(p.get('id')), str(p.get('name')))]
        else:
            found = []

            def walk(x):
                if isinstance(x, dict):
                    if str(x.get('id')) == name:
                        found.append(x)
                    for y in x.values():
                        walk(y)
                elif isinstance(x, list):
                    for y in x:
                        walk(y)
            walk(docs)
        if len(found) != 1:
            return f'{stage} holds {len(found)} constants named {name}, and one is needed'
        value = found[0].get('value')
    if isinstance(value, str) and value.strip()[:1] in ('{', '['):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if 'key' in v:
        if not isinstance(value, dict) or v['key'] not in value:
            return f"{name} has no key {v['key']}"
        value = value[v['key']]
    return value if is_number(value) else f'{name} holds no number'


def rule_r5(ctx, report):
    failing, stated = {}, {}
    for rid, e in ctx.rules:
        values = e.get('values') if isinstance(e.get('values'), dict) else {}
        numbers = [v['value'] for v in values.values() if isinstance(v, dict) and is_number(v.get('value'))]
        problems = [f'the text number {n} has no value' for n in number_tokens(e.get('text', '')) if not any(n == s for s in numbers)]
        problems += [f'the option number {n} has no value' for n in option_numbers(enforcement(e).get('options')) if not any(n == s for s in numbers)]
        for name, v in values.items():
            if not isinstance(v, dict) or not is_number(v.get('value')):
                continue
            key = (v.get('stage'), v.get('id'), v.get('pointer'), v.get('key'))
            stated.setdefault(key, {}).setdefault(v['value'], []).append(rid)
            source = source_number(v, ctx)
            if isinstance(source, Absent):
                continue
            if isinstance(source, str):
                problems.append(f'{name}: {source}')
            elif source != v['value']:
                problems.append(f"{name}: {v['value']} differs from {source} at the source")
        if problems:
            failing[rid] = problems
    for key, by_value in stated.items():
        if len(by_value) > 1:
            for ids in by_value.values():
                for rid in ids:
                    failing.setdefault(rid, []).append(f'two rules set {key[1] or key[2]} to different values')
    for rid, problems in failing.items():
        for p in problems:
            ctx.note('CG.R5', rid, p)
    report.per_record('CG.R5', 'CG.R5', [rid for rid, _ in ctx.rules if rid in failing])


def listed_ids(docs, pattern, keys):
    out = []
    for n, d in docs.items():
        if fnmatch.fnmatch(n, pattern) and isinstance(d, dict):
            for key in keys:
                out += [str(x['id']) for x in d.get(key) or [] if isinstance(x, dict) and 'id' in x]
    return list(dict.fromkeys(out))


def rule_r6(ctx, report):
    covered = set()
    for kind, _, e in ctx.recs:
        if kind == 'rule' or (kind == 'disposition' and str(e.get('reason', '')).strip()):
            covered |= {(c.get('stage'), str(c.get('id'))) for c in cites_of(e) if 'stage' in c}
    nfrs = listed_ids(ctx.ups['requirements'], 'requirements-[0-9]*.json', ('nonfunctional_requirements', 'nfrs'))
    fms = listed_ids(ctx.ups['fmea'], 'fmea-spec-*.json', ('rows',))
    report.rule('CG.R6', 'CG.R6', 'stage', [i for i in nfrs if ('requirements', i) not in covered]
                + [i for i in fms if ('fmea', i) not in covered])


def rule_r7(ctx, report):
    seen, failing = set(), []
    for _, rid, _ in ctx.recs:
        if rid in seen and rid not in failing:
            ctx.note('CG.R7', rid, 'the ID is used twice')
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
                ctx.note('CG.R7', a.get('id'), 'the ID was retired and then added again')
                failing.append(str(a.get('id')))
    report.per_record('CG.R7', 'CG.R7', failing)


def rule_r8(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        enf = enforcement(e)
        if enf.get('kind') in ('linter', 'formatter'):
            tool = ctx.tool(enf['kind'])
            if enf.get('tool') != tool:
                ctx.note('CG.R8', rid, f"names {enf['kind']} {enf.get('tool')}, and tooling names " + (tool or f"no {enf['kind']}"))
                failing.append(rid)
    rows = {str(r.get('id')): r for r in ctx.inputs['tooling'] or []}
    for kind, rid, e in ctx.recs:
        if kind != 'tool' or ctx.inputs['tooling'] is None:
            continue
        slot = rid.split('.', 1)[-1]
        for cite in cites_of(e):
            row = rows.get(str(cite.get('id'))) if cite.get('input') == 'tooling' else None
            if row and (row.get('product') != e.get('tool') or row.get('category', slot) != slot):
                ctx.note('CG.R8', rid, f"names {e.get('tool')}, and tooling row {cite.get('id')} is {row.get('category')} {row.get('product')}")
                failing.append(rid)
                break
    report.per_record('CG.R8', 'CG.R8', failing)


def review_count(rules):
    n = sum(1 for _, e in rules if enforcement(e).get('kind') == 'review')
    return n, len(rules), round(100 * n / len(rules)) if rules else 0


def rule_r9(ctx, report):
    n, total, share = review_count(ctx.rules)
    print(f'CG.R9 review rules: {n} of {total}, {share} percent')
    report.rule('CG.R9', 'CG.R9', 'stage', [])


def rule_r10(ctx, report):
    failing = []
    for rid, e in ctx.rules:
        if e.get('tracking') != 'counted':
            continue
        limit, b = e.get('limit'), e.get('breaks') if isinstance(e.get('breaks'), dict) else {}
        if not (isinstance(limit, int) and not isinstance(limit, bool) and limit >= 0):
            ctx.note('CG.R10', rid, 'a counted rule has no limit')
        elif not (b.get('basis') == 'measured' and isinstance(b.get('count'), int)):
            ctx.note('CG.R10', rid, 'a counted rule has no measured count')
        elif b['count'] > limit:
            ctx.note('CG.R10', rid, f"the count {b['count']} is above the limit {limit}")
        else:
            continue
        failing.append(rid)
    report.per_record('CG.R10', 'CG.R10', failing)


def rule_r11(ctx, report):
    tool = ctx.tool('linter')
    mine = linter_rules(ctx, tool) if tool else []
    names = sorted(n for n in ctx.docs if tool and fnmatch.fnmatch(n, f'lint-config-{tool}-*.json'))
    evidence = config_problems(ctx.doc, mine, tool, [ctx.docs[n] for n in names], names)
    report.rule('CG.R11', 'CG.R11', 'stage', evidence)


def config_problems(doc, mine, tool, wrappers, names):
    if not mine and not wrappers:
        return []
    if not wrappers:
        return [f"no lint-config-{tool}-*.json in the copy, and {', '.join(rid for rid, _ in mine)} are linter rules"]
    if len(wrappers) > 1:
        return [f'the copy holds {len(wrappers)} lint-config-{tool}-*.json files, and one is allowed']
    try:
        expected = lint_config(doc)
    except Refused as e:
        return [str(e)]
    wrapper = wrappers[0]
    config = wrapper.get('config') if isinstance(wrapper, dict) else None
    if not isinstance(config, dict):
        return [f'{names[0]} holds no config object']
    if expected is None:
        return [f'{names[0]} turns rules on, and the file holds no linter rule of {tool}']
    out = READERS[tool]['safety'](config)
    found, built = READERS[tool]['rules'](config), READERS[tool]['rules'](expected['config'])
    on = list(dict.fromkeys(n for n, entry, _ in found if level(entry) != 'off'))
    ids = expected['rule_ids']
    out += [f'{n}: on in the config, and no CG rule of the file names it' for n in on if n not in ids]
    out += [f'{rid} {enforcement(e)["rule_name"]}: not on in the config' for rid, e in mine if enforcement(e)['rule_name'] not in on]
    given = wrapper.get('rule_ids') if isinstance(wrapper.get('rule_ids'), dict) else {}
    for n in on:
        if n in ids and list(given.get(n) or []) != ids[n]:
            out.append(f"{n}: rule_ids names {', '.join(given.get(n) or []) or 'no rule'}, and the linter rules of the file that set it are {', '.join(ids[n])}")
    for n in on:
        if n in ids and [(SC.canonical(x), y) for m, x, y in found if m == n] != [(SC.canonical(x), y) for m, x, y in built if m == n]:
            out.append(f"{', '.join(ids[n])} {n}: the config differs from the config built from the rules")
    if not out and SC.canonical(config) != SC.canonical(expected['config']):
        out.append('/config: differs from the config built from the rules')
    return out


# The lint config. One writer and one reader per linter.

def level(entry):
    return entry if isinstance(entry, str) else entry.get('level') if isinstance(entry, dict) else None


def lint_config(doc):
    """The lint config built from the linter rules of the tooling linter, or None when there is no such rule.
    A rule of another linter is left out here. CG.R8 fails it, and build refuses it."""
    linter = tool_entry(doc, 'linter')
    tool = linter.get('tool') if linter else None
    mine = [r for r in doc.get('rules') or [] if isinstance(r, dict) and isinstance(r.get('enforcement'), dict)
            and r['enforcement'].get('kind') == 'linter' and r['enforcement'].get('tool') == tool]
    if not mine:
        return None
    if tool not in WRITERS:
        raise Refused(f'CG.R11: no config writer for {tool}. The writers are {", ".join(sorted(WRITERS))}')
    base = linter.get('base_config') or {}
    if 'overrides' in base or 'rules' in (base.get('linter') or {}):
        raise Refused('CG.R11: TOOL.linter base_config holds rules. Only a CG rule turns a linter rule on')
    return WRITERS[tool](linter, mine)


def biome_config(linter, rules):
    setting = {}
    for r in rules:
        e = r['enforcement']
        name = str(e.get('rule_name'))
        if name.count('/') != 1:
            raise Refused(f"CG.R11: {r['id']} names {name}, and a biome rule name is group/rule")
        entry = {'level': e.get('level'), 'options': e['options']} if e.get('options') else e.get('level')
        key = (SC.canonical(entry), list(r.get('applies_to') or ['**']), [x.get('path') for x in r.get('exceptions') or []])
        if name in setting and setting[name]['key'] != key:
            raise Refused(f"CG.R11: {setting[name]['ids'][0]} and {r['id']} set {name} differently")
        setting.setdefault(name, {'key': key, 'entry': entry, 'ids': []})['ids'].append(r['id'])

    def put(rules_map, name, entry):
        group, rule = name.split('/')
        rules_map.setdefault(group, {})[rule] = entry

    top, scoped, off = {'recommended': False}, {}, {}
    for name, s in setting.items():
        applies, exceptions = s['key'][1], s['key'][2]
        put(top if applies == ['**'] else scoped.setdefault(tuple(applies), {}), name, s['entry'])
        for path in exceptions:
            put(off.setdefault((path,), {}), name, 'off')
    config = copy.deepcopy(linter.get('base_config') or {})
    config['linter'] = {**(config.get('linter') or {}), 'enabled': True, 'rules': top}
    overrides = [{'includes': list(k), 'linter': {'rules': v}} for k, v in list(scoped.items()) + list(off.items())]
    if overrides:
        config['overrides'] = overrides
    path = linter.get('config_path') or rules[0]['enforcement'].get('config_path', '')
    return {'_schema': 'prd.lint-config.v1', 'tool': 'biome', 'config_path': path,
            'rule_ids': {n: s['ids'] for n, s in setting.items()}, 'config': config}


def biome_rules(config):
    """(rule name, setting, includes) for each rule a biome config names. includes is None for the top level."""
    out = []

    def walk(rules, includes):
        for group, members in (rules or {}).items():
            if isinstance(members, dict):
                out.extend((f'{group}/{rule}', entry, includes) for rule, entry in members.items() if rule != 'recommended')

    walk(((config.get('linter') or {}).get('rules')), None)
    for o in config.get('overrides') or []:
        if isinstance(o, dict):
            walk(((o.get('linter') or {}).get('rules')), list(o.get('includes') or []))
    return out


def biome_safety(config):
    """A biome config turns on no rule that a CG rule does not name: the recommended set is off, and the linter is on."""
    out = []
    lint = config.get('linter') or {}
    if lint.get('enabled') is not True:
        out.append('/config/linter/enabled: must be true')
    blocks = [('/config/linter/rules', lint.get('rules') or {})]
    blocks += [(f'/config/overrides/{i}/linter/rules', ((o.get('linter') or {}).get('rules') or {}))
               for i, o in enumerate(config.get('overrides') or []) if isinstance(o, dict)]
    for where, rules in blocks:
        if where == '/config/linter/rules' and rules.get('recommended') is not False:
            out.append(f'{where}/recommended: must be false, so that no rule is on without a CG rule')
        elif where != '/config/linter/rules' and rules.get('recommended') is True:
            out.append(f'{where}/recommended: must not be true')
        for group, members in rules.items():
            if isinstance(members, dict) and members.get('recommended') is True:
                out.append(f'{where}/{group}/recommended: must not be true')
    return out


WRITERS = {'biome': biome_config}
READERS = {'biome': {'rules': biome_rules, 'safety': biome_safety}}


def config_rules(config, tool='biome'):
    return READERS[tool]['rules'](config)


def rule_r12(ctx, report):
    names = {}
    for stage in OPTIONAL:
        docs = ctx.ups[stage]
        if docs is None:
            report.not_run(f'CG.R12.{stage}', 'CG.R12', 'stage', f'no --upstream {stage}=<copy>, so the names it sets are not read')
            continue
        if not any(isinstance(d, dict) and f in d for d in docs.values() for f in NAMING_FIELDS[stage]):
            report.not_run(f'CG.R12.{stage}', 'CG.R12', 'stage',
                           f"the {stage} copy holds none of its naming fields: {', '.join(NAMING_FIELDS[stage])}")
            continue
        for name, where in upstream_names(stage, docs).items():
            names.setdefault(name, f'{stage} {where}')
    paths = {n: w for n, w in names.items() if n.startswith('/')}
    failing = []
    for rid, e in ctx.rules:
        hits = []
        for t in sorted(name_tokens(e.get('text', ''))):
            if t in names and not t.startswith('/'):
                hits.append(f'{t}, set by {names[t]}')
            elif t.startswith('/'):
                hits += [f'{t}, under {p} set by {w}' for p, w in paths.items() if t == p or t.startswith(p + '/')][:1]
        if hits:
            ctx.note('CG.R12', rid, 'restates ' + '; '.join(hits) + '. Cite the rule instead')
            failing.append(rid)
    report.per_record('CG.R12', 'CG.R12', failing)


def upstream_names(stage, docs):
    """{name: where} for the names that the naming rules of one optional upstream copy set."""
    names = {}

    def add(tokens, where):
        for t in tokens:
            names.setdefault(t, where)
    for doc in docs.values():
        if not isinstance(doc, dict):
            continue
        if stage == 'class-model':
            for i, rule in enumerate(doc.get('naming_rules') or []):
                text = rule if isinstance(rule, str) else (rule.get('rule') or rule.get('text') or '') if isinstance(rule, dict) else ''
                add(name_tokens(text), f'/naming_rules/{i}')
        elif stage == 'data-schema':
            for i, rule in enumerate(doc.get('standard_rules') or []):
                if isinstance(rule, dict):
                    add(name_tokens(str(rule.get('rule', ''))), f"standard rule {rule.get('id', i)}")
            if isinstance(doc.get('money_minor_suffix'), str):
                add({doc['money_minor_suffix']}, '/money_minor_suffix')
            for table, roles in (doc.get('fk_alias') or {}).items():
                if not table.startswith('_') and isinstance(roles, dict):
                    add({c for c in roles.values() if isinstance(c, str)}, f'/fk_alias/{table}')
        elif stage == 'api-design':
            for key, value in (doc.get('paths') or {}).items():
                if isinstance(value, str):
                    add({path_prefix(m.group(0)) for m in PATH.finditer(value)} - {''}, f'/paths/{key}')
            for key, value in (doc.get('resource_names') or {}).items():
                if isinstance(value, str):
                    add({value}, f'/resource_names/{key}')
            for e in doc.get('errors') or []:
                if isinstance(e, dict) and isinstance(e.get('code'), str):
                    add({e['code']}, f"error {e.get('id')}")
    return names


def contract_check(args, report):
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    doc = SC.one_doc(args.docs, AUTHORED)
    if not isinstance(doc, dict):
        raise SC.BadInput('the coding guidelines file must be a JSON object')
    ctx = Ctx(args, doc)
    report.source(SOURCE_NAMES[0], '', SC.sha256_bytes(SCHEMA_PATH))
    report.source(SOURCE_NAMES[1], '', SC.sha256_bytes(CONVENTIONS_PATH))
    rule_s1(ctx, report, jsonschema)
    for run in (rule_r1, rule_r2, rule_r3, rule_r4, rule_r5, rule_r6, rule_r7, rule_r8, rule_r9, rule_r10, rule_r11, rule_r12):
        run(ctx, report)
    for line in ctx.details:
        print(line)


# apply: the shape, the schema and the rules that read no other stage.

def local_problems(kind, rid, element):
    out = []
    if not cites_of(element):
        out.append(f'{rid}: CG.R2 the record has no cite')
    if kind != 'rule':
        return out
    enf = enforcement(element)
    if not enf:
        out.append(f'{rid}: CG.R2 the rule has no enforcement')
    if enf.get('kind') == 'grep' and grep_problem(enf):
        out.append(f'{rid}: CG.R4 {grep_problem(enf)}')
    if element.get('tracking') == 'counted':
        limit, b = element.get('limit'), element.get('breaks') if isinstance(element.get('breaks'), dict) else {}
        if not (isinstance(limit, int) and not isinstance(limit, bool) and b.get('basis') == 'measured'
                and isinstance(b.get('count'), int) and b['count'] <= limit):
            out.append(f'{rid}: CG.R10 a counted rule needs a limit and a measured count at or under it')
    return out


def contract_apply(records_in, args):
    problems = SC.record_shape_problems(records_in, ID_PATTERN)
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('the jsonschema module is missing')
    root = schema()
    for r in records_in:
        if not isinstance(r, dict) or not isinstance(r.get('id'), str):
            continue
        rid, body = r['id'], r.get('body')
        kind = 'rule' if rid.startswith('CG-') else 'disposition' if rid.startswith('CGD-') else 'tool' if rid.startswith('TOOL.') else None
        if kind is None or r.get('action', 'add') == 'retire' or not isinstance(body, dict):
            continue
        element = {**body, 'id': rid}
        errors = sorted(jsonschema.Draft7Validator({**root['definitions'][kind], 'definitions': root['definitions']}).iter_errors(element),
                        key=lambda e: [str(p) for p in e.absolute_path])
        problems += [f"{rid}: CG.S1 field {'/'.join(str(p) for p in e.absolute_path) or '(record)'}: {short(e.message)}" for e in errors]
        if not errors:
            problems += local_problems(kind, rid, element)
    return problems


# build: the markdown and the lint config, from the one authored file.

def cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def cite_text(c):
    if 'convention' in c:
        return str(c['convention'])
    if 'input' in c:
        return f"{c['input']} {c.get('id', '')}"
    return ' '.join(str(x) for x in (c.get('stage'), c.get('id'), c.get('pointer')) if x)


def enforcement_text(enf):
    kind = enf.get('kind')
    text = {'linter': lambda: f"linter {enf.get('tool')} {enf.get('rule_name')}, {enf.get('level')}",
            'formatter': lambda: f"formatter {enf.get('tool')} {enf.get('rule_name')}",
            'compiler': lambda: f"compiler option {enf.get('option')} in {enf.get('config_path')}",
            'test': lambda: f"test: {enf.get('command')}, exit {enf.get('expect_exit')}",
            'grep': lambda: f"grep {enf.get('pattern')} in {', '.join(enf.get('paths') or [])}",
            'review': lambda: f"review: {enf.get('why_not_mechanical')}"}.get(kind)
    return text() if text else 'none'


def breaks_text(b):
    if not isinstance(b, dict):
        return ''
    return 'Estimate' if b.get('basis') == 'Estimate' else f"{b.get('count')}, measured"


def markdown(doc):
    rules = [e for kind, _, e in records(doc) if kind == 'rule']
    n, total, share = review_count([(None, e) for e in rules])
    out = [f"# Coding guidelines, {doc.get('project', '')}", '',
           'Built from the authored JSON file by `coding_guidelines.py build`. Edit the JSON and build again.', '',
           '## Tooling', '', '| ID | Tool | Version | Config | Cites |', '|---|---|---|---|---|']
    for kind, rid, e in records(doc):
        if kind == 'tool':
            out.append(f"| {rid} | {cell(e.get('tool'))} | {cell(e.get('version'))} | {cell(e.get('config_path', ''))} | "
                       f"{cell(', '.join(cite_text(c) for c in cites_of(e)))} |")
    out += ['', '## Rules', '',
            '| Rule | Area | Obligation | Cites | Values | Enforcement | Applies to | Exceptions | Breaks today | Tracking |',
            '|---|---|---|---|---|---|---|---|---|---|']
    for kind, rid, e in records(doc):
        if kind != 'rule':
            continue
        values = ', '.join(f"{k} {v.get('value') if v.get('value') is not None else 'Estimate'} from {cite_text(v)}"
                           for k, v in (e.get('values') or {}).items() if isinstance(v, dict))
        exceptions = ', '.join(f"`{x.get('path')}`: {x.get('reason')}" for x in e.get('exceptions') or [] if isinstance(x, dict))
        tracking = str(e.get('tracking', '')) + (f", limit {e.get('limit')}" if e.get('tracking') == 'counted' else '')
        out.append(f"| {rid} | {cell(e.get('area'))} | {cell(e.get('text'))} | {cell(', '.join(cite_text(c) for c in cites_of(e)))} | "
                   f"{cell(values)} | {cell(enforcement_text(enforcement(e)))} | {cell(', '.join(f'`{g}`' for g in e.get('applies_to') or []))} | "
                   f"{cell(exceptions)} | {cell(breaks_text(e.get('breaks')))} | {cell(tracking)} |")
    out += ['', f'Review rules: {n} of {total}, {share} percent.', '', '## Dispositions', '', '| ID | Cites | Reason |', '|---|---|---|']
    for kind, rid, e in records(doc):
        if kind == 'disposition':
            out.append(f"| {rid} | {cell(', '.join(cite_text(c) for c in cites_of(e)))} | {cell(e.get('reason'))} |")
    return '\n'.join(out) + '\n'


def markdown_problems(text, doc):
    """Read the built markdown back: one row per record in file order, each rule row with its text, and the review line."""
    rows = {}
    for line in text.splitlines():
        if line.startswith('| '):
            rows.setdefault(line.split('|')[1].strip(), line)
    out = []
    want = {kind: [rid for k, rid, _ in records(doc) if k == kind] for _, kind in LISTS}
    for kind, rid, e in records(doc):
        if kind == 'rule' and rid in rows and cell(e.get('text')) not in rows[rid]:
            out.append(f'{rid}: the row does not hold the rule text')
    found = [line.split('|')[1].strip() for line in text.splitlines() if line.startswith('| ')]
    for kind, label, pattern in (('rule', 'rule', r'^CG-\d+$'), ('disposition', 'disposition', r'^CGD-\d+$'), ('tool', 'tooling', r'^TOOL\.')):
        got = [i for i in found if re.match(pattern, i)]
        if got != want[kind]:
            out.append(f"the {label} rows are {', '.join(got)}, not the {len(want[kind])} {label}s of the file in order"
                       if kind != 'tool' else f"the tooling rows are {', '.join(got)}, not the {len(want[kind])} tools of the file in order")
    n, total, share = review_count([(None, e) for k, _, e in records(doc) if k == 'rule'])
    if f'Review rules: {n} of {total}, {share} percent.' not in text:
        out.append('the review count line is missing or wrong')
    return out


def build_main(argv):
    if not argv or argv[0] != 'build':
        print('coding_guidelines.py has the commands apply, check and build. draw is not built.', file=sys.stderr)
        return SC.BAD_INPUT
    ap = argparse.ArgumentParser(prog='coding_guidelines.py build')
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
            raise SC.BadInput('the coding guidelines file must be a JSON object')
        failures = [f'CG.S1 {name}: {message}' for name, message in schema_problems(doc, jsonschema)]
        for kind, rid, e in records(doc):
            enf = enforcement(e)
            if kind == 'rule' and enf.get('kind') in ('linter', 'formatter') and enf.get('tool') != (tool_entry(doc, enf['kind']) or {}).get('tool'):
                failures.append(f"CG.R8 {rid}: names {enf['kind']} {enf.get('tool')}, which is not the {enf['kind']} of tooling")
        if not failures:
            try:
                built = lint_config(doc)
            except Refused as e:
                failures.append(str(e))
        if not failures:
            text = markdown(doc)
            failures += [f'markdown export: {p}' for p in markdown_problems(text, doc)]
            outputs = [(Path(args.out_dir) / f'coding-guidelines-{stamp}.md', text)]
            if built:
                config_text = json.dumps(built, indent=1) + '\n'
                parsed = json.loads(config_text)
                on = {n for n, entry, _ in READERS[built['tool']]['rules'](parsed['config']) if level(entry) != 'off'}
                if on != set(parsed['rule_ids']):
                    failures.append(f"lint config export: the config turns on {sorted(on)}, and rule_ids holds {sorted(parsed['rule_ids'])}")
                outputs.append((Path(args.out_dir) / f"lint-config-{built['tool']}-{stamp}.json", config_text))
        if failures:
            print(f'FAIL {STAGE} build: {len(failures)} problems. Nothing written.')
            for f in failures:
                print(' ', f)
            return SC.FAIL
        for path, _ in outputs:
            if path.exists():
                raise SC.BadInput(f'refusing to overwrite {path}')
        for path, body in outputs:
            SC.write_new(str(path), body)
        print(f'PASS {STAGE} build: ' + ', '.join(str(p) for p, _ in outputs))
        return SC.PASS
    except SC.BadInput as e:
        print(f'BAD INPUT {STAGE} build: {e}', file=sys.stderr)
        return SC.BAD_INPUT


if __name__ == '__main__':
    raise SystemExit(SC.main(STAGE, sys.argv[1:], build_main, apply=contract_apply, check=contract_check,
                             check_flags=(('--tooling', {'default': None}), ('--rule-catalog', {'default': None}))))
