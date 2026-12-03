#!/usr/bin/env python3
"""prd:design-review. A reader judges stage files on the review rules. The script lists the records and checks the findings.

  design_review.py prepare --stage <stage>=<file or copy>... [--author-session <stage>=<session>]...
                           [--context data-flows=<file or copy>] --out <packet.json>
  design_review.py check   --findings <findings.json> --packet <packet.json> --report <report.json> [--markdown <file>]
  design_review.py build   --findings <findings.json> --packet <packet.json> --out <design-review-<stamp>.md>

The review is not a stage. It has no apply and no draw, and it changes no stage file.
prepare writes one packet: for each rule of the three rule files, the records the reader judges.
The reader writes one findings file from the packet. check judges that file, and build writes the markdown from it.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with python3 and install jsonschema in that environment. The rules are in ../references/checks.md.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
REFS = HERE.parent / 'references'
SKILLS = HERE.parents[1]
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
import stage_contract as SC  # noqa: E402

STAGE = 'design-review'
FINDINGS_SCHEMA = 'prd.design-review.v1'
PACKET_SCHEMA = 'prd.design-review-packet.v1'
RULE_FILES = ['rules-names.md', 'rules-classes.md', 'rules-schema.md']
PREFIX = {'rules-names.md': 'DR.N', 'rules-classes.md': 'DR.C', 'rules-schema.md': 'DR.S'}
SCHEMA = REFS / 'design-review.schema.json'
CHECK_RULES = ('DR.K0', 'DR.K1', 'DR.K2', 'DR.K3', 'DR.K4', 'DR.K5', 'DR.K6', 'DR.K7', 'DR.K8')
RECORD_RULES = ('DR.K0', 'DR.K1', 'DR.K2', 'DR.K3', 'DR.K4')
FIX_FORMS = ('spec', 'build-rule')

# Each stage a review reads: the end of the _schema its file names, the file of a copy folder, and the kinds of record.
STAGES = {
    'class-model': ('class-model.v1', 'class-model-v1*.json'),
    'data-schema': ('data-schema.v1', 'data-schema-v1*.json'),
    'api-design': ('api-design.v1', 'api-design-v1*.json'),
    'decomposition': ('decomposition-functions.v1', 'decomposition-functions-v1*.json'),
}
KINDS = {
    'class-model': ('classes', 'attributes', 'operations', 'associations', 'enums', 'value_objects', 'vocabulary'),
    'data-schema': ('tables', 'columns'),
    'api-design': ('operations', 'errors', 'auth_schemes', 'schemas', 'exclusions', 'adapter_calls', 'non_api_interfaces'),
    'decomposition': ('functions',),
}
# The fields by which a record cites a class model record. Two findings on linked records are on one thing, DR.K5.
LINKS = {('data-schema', 'tables'): ('class_refs',),
         ('data-schema', 'columns'): ('attribute_ref', 'association_ref', 'also_attribute_refs'),
         ('api-design', 'operations'): ('resource',),
         ('api-design', 'schemas'): ('class',)}
LINK_STAGE = 'class-model'
NAME_KEYS = ('name', 'word', 'flow', 'code', 'interface', 'operation_id')

# Reserved words of the SQL standard and of Postgres. A name in this list needs quotes in every statement.
SQL_RESERVED = set('''
all analyse analyze and any array as asc asymmetric authorization between binary both case cast check collate column
concurrently constraint create cross current_catalog current_date current_role current_schema current_time
current_timestamp current_user default deferrable delete desc distinct do drop else end except exists false fetch for
foreign freeze from full grant group having ilike in initially inner insert intersect into is isnull join lateral leading
left like limit localtime localtimestamp natural not notnull null offset on only or order outer overlaps placing primary
references returning right select session_user similar some symmetric table tablesample then to trailing true union
unique update user using values variadic verbose when where window with
'''.split())
NAMED_FILTERS = ('@nonempty', '@empty', '@sql-reserved')
# An input the reader needs beside the rows: the ends its _schema may take, and the file of a copy folder.
CONTEXTS = {'data-flows': (('data-flows.v1', 'data_flows.v1'), 'data-flows-v1*.json')}

MISSING = object()
HEAD = re.compile(r'^## (DR\.[A-Z]\d+) (.+)$')
ITEM = re.compile(r'^- (Test|Break|Fix|Reads|Context): (.+)$')
READ = re.compile(r'^([a-z][a-z0-9-]*):([a-z_]+)((?:\{[^{}]+\})*)$')
FILTER = re.compile(r'\{([a-z_][a-z0-9_.]*)=([^{}]+)\}')
COUNTS = re.compile(r'^Findings: (\d+)\. Collisions: (\d+)\.$', re.M)
UPSTREAM = re.compile(r'^upstream:([a-z][a-z0-9]*(?:-[a-z0-9]+)*)$')


# The rule files.

def load_rules(folder=REFS):
    """Every rule of the three rule files, in file order. Bad input names the rule that cannot be read."""
    rules, seen = [], set()
    for fname in RULE_FILES:
        path = Path(folder) / fname
        try:
            lines = path.read_text().splitlines()
        except OSError as e:
            raise SC.BadInput(f'rule file {path}: {e}')
        rule = None
        for line in lines + ['## end']:
            if line.startswith('## '):
                if rule:
                    rules.append(_finish(rule, fname))
                m = HEAD.match(line)
                rule = {'rule_id': m.group(1), 'title': m.group(2).strip(), 'file': fname} if m else None
                if rule:
                    if rule['rule_id'] in seen:
                        raise SC.BadInput(f'{rule["rule_id"]} is in the rule files twice')
                    seen.add(rule['rule_id'])
                continue
            m = ITEM.match(line)
            if rule and m:
                rule[m.group(1).lower()] = m.group(2).strip()
    return rules


def _finish(rule, fname):
    rid = rule['rule_id']
    if not rid.startswith(PREFIX[fname]):
        raise SC.BadInput(f'{rid} sits in {fname}, whose rules start {PREFIX[fname]}')
    for key in ('test', 'break', 'fix', 'reads'):
        if not rule.get(key):
            raise SC.BadInput(f'{rid} has no {key.capitalize()} line')
    reads = []
    for text in re.findall(r'`([^`]+)`', rule['reads']):
        m = READ.match(text)
        if not m or m.group(1) not in KINDS or m.group(2) not in KINDS[m.group(1)]:
            raise SC.BadInput(f'{rid} reads {text}, which is no <stage>:<kind> of this skill')
        filters = []
        for field, values in FILTER.findall(m.group(3)):
            vals = values.split('|')
            bad = [v for v in vals if v.startswith('@') and v not in NAMED_FILTERS]
            if bad:
                raise SC.BadInput(f'{rid} names the filter {bad[0]}, which is not one of {", ".join(NAMED_FILTERS)}')
            filters.append([field, vals])
        reads.append({'stage': m.group(1), 'kind': m.group(2), 'filters': filters, 'text': text})
    if not reads:
        raise SC.BadInput(f'{rid} has a Reads line with no <stage>:<kind>')
    rule['reads'] = reads
    context = re.findall(r'`([^`]+)`', rule.get('context', ''))
    bad = [c for c in context if c not in CONTEXTS]
    if bad or (rule.get('context') and not context):
        raise SC.BadInput(f'{rid} names the context {bad[0] if bad else rule["context"]}, which is not one of {", ".join(CONTEXTS)}')
    rule['context'] = context
    return rule


# The records of a stage file. Each record is named by its id, or by its parent and its name when it has none.

def _list(obj, key):
    v = obj.get(key) if isinstance(obj, dict) else None
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _key(rec, i):
    for k in NAME_KEYS:
        if isinstance(rec.get(k), str) and rec[k]:
            return rec[k]
    return f'[{i}]'


def _names(items):
    return [x.get('name') if isinstance(x, dict) else x for x in items] if isinstance(items, list) else items


def _view(stage, kind, raw, extra):
    """What the packet shows the reader. Nested lists shrink to their names. The quote check reads the raw record."""
    v = dict(raw)
    if kind == 'classes':
        for k in ('attributes', 'operations'):
            if k in v:
                v[k] = _names(v[k])
        if isinstance(v.get('content_kinds'), list):
            v['content_kinds'] = [{'kind': c.get('kind'), 'from_flow': c.get('from_flow'), 'fields': _names(c.get('fields'))}
                                  if isinstance(c, dict) else c for c in v['content_kinds']]
    elif kind == 'tables':
        if isinstance(v.get('columns'), list):
            v['columns'] = [f'{c.get("name")} {c.get("sql_type")}{"" if c.get("nullable", True) else " not null"}'
                            for c in v['columns'] if isinstance(c, dict)]
        for k in ('foreign_keys', 'indexes'):
            if isinstance(v.get(k), list):
                v[k] = [_summary(k, x) for x in v[k] if isinstance(x, dict)]
    elif stage == 'api-design' and kind == 'operations':
        for k in ('request', 'designed_request'):
            if isinstance(v.get(k), dict):
                body = v[k]
                v[k] = _names(body['fields']) if isinstance(body.get('fields'), list) else sorted(body.get('properties') or {})
        if isinstance(v.get('responses'), list):
            v['responses'] = [{'status': r.get('status'), 'schema': r.get('schema')} if isinstance(r, dict) else r
                              for r in v['responses']]
    v.update(extra)
    return v


def _summary(kind, x):
    if kind == 'foreign_keys':
        ref = x.get('references') if isinstance(x.get('references'), dict) else {}
        return f'{x.get("columns")} -> {ref.get("table")} {ref.get("columns")}'
    return f'{"unique " if x.get("unique") else ""}{x.get("name")} {x.get("columns")}'


def _links(stage, kind, raw):
    out = []
    for field in LINKS.get((stage, kind), ()):
        v = raw.get(field)
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, str) and x and x not in out:
                out.append(x)
    return out


def extract(stage, doc):
    """Map of kind to {name: {raw, view, links}} for every record of one stage file."""
    out = {k: {} for k in KINDS[stage]}
    seen = {}

    def add(kind, raw, fallback, extra=None):
        rid = raw.get('id')
        ref = rid if isinstance(rid, str) and rid else fallback
        seen[ref] = seen.get(ref, 0) + 1
        if seen[ref] > 1:
            ref = f'{ref}~{seen[ref]}'
        out[kind][ref] = {'raw': raw, 'view': _view(stage, kind, raw, extra or {}), 'links': _links(stage, kind, raw)}
        return ref

    if stage == 'class-model':
        for i, c in enumerate(_list(doc, 'classes')):
            cref = add('classes', c, f'classes#{_key(c, i)}')
            label = f'{cref} {c.get("name", "")}'.strip()
            for j, a in enumerate(_list(c, 'attributes')):
                add('attributes', a, f'{cref}#{_key(a, j)}', {'class': label})
            for j, o in enumerate(_list(c, 'operations')):
                add('operations', o, f'{cref}#{_key(o, j)}', {'class': label})
        for kind in ('associations', 'enums', 'value_objects', 'vocabulary'):
            for i, r in enumerate(_list(doc, kind)):
                add(kind, r, f'{kind}#{_key(r, i)}')
    elif stage == 'data-schema':
        for i, t in enumerate(_list(doc, 'tables')):
            tref = add('tables', t, f'tables#{_key(t, i)}')
            extra = {'table': f'{tref} {t.get("name", "")}'.strip(), 'table_class_refs': t.get('class_refs')}
            for j, c in enumerate(_list(t, 'columns')):
                add('columns', c, f'{tref}#{_key(c, j)}', extra)
    else:
        for kind in KINDS[stage]:
            for i, r in enumerate(_list(doc, kind)):
                add(kind, r, f'{kind}#{_key(r, i)}')
    return out


def flat(records):
    """Map of record name to (kind, record) across the kinds of one stage."""
    return {ref: (kind, rec) for kind, recs in records.items() for ref, rec in recs.items()}


def field_value(raw, path):
    """The value at a dotted path of a record. A digit part indexes a list. MISSING when the path is absent."""
    v = raw
    for part in path.split('.'):
        if isinstance(v, dict) and part in v:
            v = v[part]
        elif isinstance(v, list) and part.isdigit() and int(part) < len(v):
            v = v[int(part)]
        else:
            return MISSING
    return v


def _empty(v):
    return v is MISSING or v is None or v == '' or v == [] or v == {}


def _match(v, want):
    if want == '@nonempty':
        return not _empty(v)
    if want == '@empty':
        return _empty(v)
    if want == '@sql-reserved':
        return isinstance(v, str) and v.lower() in SQL_RESERVED
    if v is MISSING:
        return False
    if isinstance(v, bool):
        return want == ('true' if v else 'false')
    if v is None:
        return want == 'null'
    if not isinstance(v, (str, int, float)):
        return False
    text, want = str(v).lower(), want.lower()
    if want.startswith('*'):
        return text.endswith(want[1:])
    if want.endswith('*'):
        return text.startswith(want[:-1])
    return text == want


def keep(raw, filters):
    return all(any(_match(field_value(raw, field), w) for w in values) for field, values in filters)


def _read(path, pattern):
    if os.path.isdir(path):
        return SC.one_doc(SC.copy_docs(path), pattern)
    return SC.copy_docs(path)[os.path.basename(path)]


def read_context(name, path):
    """The parsed context file. Bad input for another _schema."""
    if name not in CONTEXTS:
        raise SC.BadInput(f'context {name} is not one this review reads: {", ".join(CONTEXTS)}')
    ends, pattern = CONTEXTS[name]
    doc = _read(path, pattern)
    schema = doc.get('_schema') if isinstance(doc, dict) else None
    if not isinstance(schema, str) or not schema.endswith(ends):
        raise SC.BadInput(f'{path} names _schema {schema!r}, and a {name} file names one that ends in {" or ".join(ends)}')
    return doc


def _notes(entry):
    notes = entry.get('notes')
    if isinstance(notes, str):
        try:
            notes = json.loads(notes)
        except ValueError:
            notes = {}
    return notes if isinstance(notes, dict) else {}


def flow_context(doc):
    """Each flow by its id: name, description, source, sink, payload field names, and the records it reads and writes.
    The process and external names come with them when the file holds them."""
    flows = {}
    for e in _list(doc, 'entries'):
        if not isinstance(e.get('id'), str):
            continue
        shape = e.get('payload_shape') if isinstance(e.get('payload_shape'), dict) else {}
        notes = _notes(e)
        flows[e['id']] = {'name': e.get('name'), 'description': e.get('description'), 'source': e.get('source'),
                          'sink': e.get('sink'), 'payload': shape.get('name'), 'fields': _names(shape.get('fields') or []),
                          'reads': notes.get('reads', e.get('reads', [])), 'writes': notes.get('writes', e.get('writes', []))}
    actors = {}
    for key in ('processes', 'externals'):
        if isinstance(doc.get(key), dict):
            actors.update({k: v for k, v in doc[key].items() if isinstance(v, str)})
    return {'flows': flows, 'actors': actors}


def read_stage(stage, path):
    """The parsed stage file. A copy folder gives the one file of its stage. Bad input for another _schema."""
    if stage not in STAGES:
        raise SC.BadInput(f'stage {stage} is not one this review reads: {", ".join(STAGES)}')
    suffix, pattern = STAGES[stage]
    doc = _read(path, pattern)
    schema = doc.get('_schema') if isinstance(doc, dict) else None
    if not isinstance(schema, str) or not schema.endswith('.' + suffix):
        raise SC.BadInput(f'{path} names _schema {schema!r}, and a {stage} file names one that ends in .{suffix}')
    return doc


# The packet.

def packet_sha256(packet):
    """The hash a findings file pins. It leaves out the file paths and the stamp, so a moved folder keeps its findings."""
    body = {k: v for k, v in packet.items() if k != 'produced_at'}
    body['stage_files'] = [{k: v for k, v in s.items() if k != 'path'} for s in packet.get('stage_files', [])]
    if isinstance(packet.get('context'), dict):
        body['context'] = {n: {k: v for k, v in c.items() if k != 'path'} for n, c in packet['context'].items()}
    return SC.sha256_canonical(body)


def _pairs(values, flag):
    out = {}
    for v in values:
        k, sep, rest = v.partition('=')
        if not sep or not k or not rest:
            raise SC.BadInput(f'{flag} {v} is not <stage>=<value>')
        if k in out:
            raise SC.BadInput(f'{flag} names {k} twice')
        out[k] = rest
    return out


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def prepare(args):
    rules = load_rules()
    paths = _pairs(args.stage, '--stage')
    sessions = _pairs(args.author_session, '--author-session')
    if not paths:
        raise SC.BadInput('prepare needs at least one --stage')
    for stage in list(paths) + list(sessions):
        if stage not in STAGES:
            raise SC.BadInput(f'stage {stage} is not one this review reads: {", ".join(STAGES)}')
    for stage in sessions:
        if stage not in paths:
            raise SC.BadInput(f'--author-session names {stage}, and no --stage gives its file')
    contexts = _pairs(args.context, '--context')
    for name in contexts:
        if name not in CONTEXTS:
            raise SC.BadInput(f'context {name} is not one this review reads: {", ".join(CONTEXTS)}')
    if os.path.exists(args.out):
        raise SC.BadInput(f'refusing to overwrite {args.out}')
    context = {}
    for name, path in contexts.items():
        doc = read_context(name, path)
        context[name] = {'path': os.path.abspath(path), 'sha256': SC.sha256_canonical(doc), **flow_context(doc)}
    records, stage_files = {}, []
    for stage, path in paths.items():
        doc = read_stage(stage, path)
        records[stage] = extract(stage, doc)
        session = sessions.get(stage, '')
        stage_files.append({'stage': stage, 'path': os.path.abspath(path), 'sha256': SC.sha256_canonical(doc),
                            'author_session': session, 'estimate': [] if session else ['author_session']})
    out_rules = []
    for rule in rules:
        rows, missing = [], []
        for read in rule['reads']:
            if read['stage'] not in records:
                missing.append(f'{read["stage"]}:{read["kind"]}')
                continue
            for ref, rec in records[read['stage']][read['kind']].items():
                if keep(rec['raw'], read['filters']):
                    rows.append({'stage': read['stage'], 'record': ref})
        entry = {'rule_id': rule['rule_id'], 'title': rule['title'], 'file': rule['file'], 'test': rule['test'],
                 'reads': [r['text'] for r in rule['reads']], 'rows': rows, 'missing': missing}
        lacking = [c for c in rule['context'] if c not in context]
        if len(missing) == len(rule['reads']):
            entry['not_run'] = 'stage file not given for ' + ', '.join(missing)
        elif lacking:
            entry['not_run'] = 'context ' + ', '.join(lacking) + ' not given'
        out_rules.append(entry)
    packet = {'_schema': PACKET_SCHEMA, 'produced_by': 'skills/design-review/scripts/design_review.py prepare',
              'produced_at': stamp(), 'rules_sha256': SC.sha256_canonical(rules), 'stage_files': stage_files,
              'rules': out_rules,
              'records': {s: {k: {ref: {'view': r['view'], 'links': r['links']} for ref, r in recs.items()}
                              for k, recs in kinds.items()} for s, kinds in records.items()}}
    if context:
        packet['context'] = context
    SC.write_new(args.out, json.dumps(packet, indent=1, ensure_ascii=False) + '\n')
    counted = sum(len(r['rows']) for r in out_rules)
    not_run = [r['rule_id'] for r in out_rules if 'not_run' in r]
    print(f'prepare: {len(out_rules)} rules, {counted} rows to judge, {len(not_run)} not run. Packet {args.out}')
    print(f'packet_sha256 {packet_sha256(packet)}')
    return SC.PASS


# The checks.

def _load(path, what):
    try:
        with open(path) as f:
            return json.load(f)
    except OSError as e:
        raise SC.BadInput(f'{what} {path}: {e}')
    except ValueError as e:
        raise SC.BadInput(f'{what} {path} is not JSON: {e}')


def known_stages():
    """The stages a fix may land upstream in: every row of stages.json and every stage with a proposed row."""
    names = set()
    try:
        with open(SKILLS / 'change' / 'stages.json') as f:
            names |= {s['id'] for s in json.load(f).get('stages', []) if isinstance(s, dict) and s.get('id')}
    except (OSError, ValueError):
        pass
    names |= {p.parent.parent.name for p in SKILLS.glob('*/references/stage-row-proposed.json')}
    return names


def target(f):
    return f'{f.get("stage")}:{f.get("fix_lands")}'


def _num(fid):
    m = re.search(r'(\d+)$', str(fid))
    return int(m.group(1)) if m else 0


def load_inputs(findings_path, packet_path):
    """The findings, the packet, the rules and the records of each stage file. Bad input when any pin fails."""
    findings = _load(findings_path, 'findings file')
    packet = _load(packet_path, 'packet')
    if not isinstance(packet, dict) or packet.get('_schema') != PACKET_SCHEMA:
        raise SC.BadInput(f'{packet_path} is not a {PACKET_SCHEMA} packet')
    if not isinstance(findings, dict):
        raise SC.BadInput(f'{findings_path} is not an object')
    if findings.get('packet_sha256') != packet_sha256(packet):
        raise SC.BadInput(f'{findings_path} pins packet {findings.get("packet_sha256")}, and {packet_path} '
                          f'hashes to {packet_sha256(packet)}. Judge the packet you were given')
    rules = load_rules()
    if SC.sha256_canonical(rules) != packet.get('rules_sha256'):
        raise SC.BadInput('the rule files changed after prepare. Run prepare again')
    records = {}
    for sf in packet.get('stage_files', []):
        doc = read_stage(sf['stage'], sf['path'])
        if SC.sha256_canonical(doc) != sf['sha256']:
            raise SC.BadInput(f'the {sf["stage"]} file {sf["path"]} changed after prepare. Run prepare again')
        records[sf['stage']] = extract(sf['stage'], doc)
    for name, c in (packet.get('context') or {}).items():
        if SC.sha256_canonical(read_context(name, c['path'])) != c['sha256']:
            raise SC.BadInput(f'the {name} context file {c["path"]} changed after prepare. Run prepare again')
    return findings, packet, rules, records


def evaluate(findings, packet, rules, records, markdown=None):
    """Each check rule in order: (rule_id, class, failures). failures is a list, or ('not_run', reason)."""
    try:
        import jsonschema
    except ImportError:
        raise SC.BadInput('check needs the jsonschema module. Run with python3')
    out = []
    errors = jsonschema.Draft7Validator(json.loads(SCHEMA.read_text())).iter_errors(findings)
    out.append(('DR.K0', [f'{"/".join(map(str, e.absolute_path)) or "root"}: {e.message}' for e in errors]))
    fs = [f for f in findings.get('findings', []) if isinstance(f, dict)] if isinstance(findings.get('findings'), list) else []
    by_rule = {r['rule_id']: r for r in rules}
    packet_rules = {r['rule_id']: r for r in packet.get('rules', [])}
    index = {s: flat(recs) for s, recs in records.items()}

    k1 = [f'{f.get("id")}: {f.get("rule_id")} is in no rule file' for f in fs if f.get('rule_id') not in by_rule]
    out.append(('DR.K1', k1))

    k2 = []
    for f in fs:
        stage, fid = f.get('stage'), f.get('id')
        if stage not in index:
            k2.append(f'{fid}: stage {stage} is not under review')
            continue
        prow = packet_rules.get(f.get('rule_id'))
        allowed = {(r['stage'], r['record']) for r in prow['rows']} if prow else None
        for ref in f.get('records', []) if isinstance(f.get('records'), list) else []:
            if ref not in index[stage]:
                k2.append(f'{fid}: {ref} is not in the {stage} file')
            elif allowed is not None and (stage, ref) not in allowed:
                k2.append(f'{fid}: {ref} is not a row of {f.get("rule_id")}')
    out.append(('DR.K2', k2))

    k3 = []
    for f in fs:
        stage, fid = f.get('stage'), f.get('id')
        named = f.get('records') if isinstance(f.get('records'), list) else []
        for ev in f.get('evidence', []) if isinstance(f.get('evidence'), list) else []:
            if not isinstance(ev, dict):
                continue
            ref, field, quote = ev.get('record'), ev.get('field'), ev.get('quote')
            if ref not in named:
                k3.append(f'{fid}: evidence names {ref}, which the finding does not name')
                continue
            hit = index.get(stage, {}).get(ref)
            if not hit:
                k3.append(f'{fid}: {ref} is not in the {stage} file')
                continue
            v = field_value(hit[1]['raw'], str(field))
            if v is MISSING:
                k3.append(f'{fid}: {ref} has no field {field}')
                continue
            text = v if isinstance(v, str) else SC.canonical(v)
            if not isinstance(quote, str) or not quote or quote not in text:
                k3.append(f'{fid}: {ref} {field} does not hold {quote!r}')
    out.append(('DR.K3', k3))

    stages = known_stages()
    k4 = []
    for f in fs:
        lands = f.get('fix_lands')
        m = UPSTREAM.match(lands) if isinstance(lands, str) else None
        if lands in FIX_FORMS:
            continue
        if not m:
            k4.append(f'{f.get("id")}: fix lands in {lands!r}, which is not spec, build-rule or upstream:<stage>')
        elif m.group(1) not in stages:
            k4.append(f'{f.get("id")}: fix lands upstream in {m.group(1)}, which is no stage')
        elif m.group(1) == f.get('stage'):
            k4.append(f'{f.get("id")}: fix lands upstream in its own stage {m.group(1)}')
    out.append(('DR.K4', k4))

    out.append(('DR.K5', _collisions(findings, fs, index)))

    k6, not_run = _verdicts(findings, fs, rules, packet_rules)
    out.append(('DR.K6', k6))
    out.append(('DR.K6.not_run', ('not_run', 'review rules that read no stage file: ' + '; '.join(not_run)) if not_run else []))

    k7 = []
    reviewer = findings.get('reviewer_session')
    if not isinstance(reviewer, str) or not reviewer:
        k7.append('the findings file names no reviewer session')
    for sf in packet.get('stage_files', []):
        author = sf.get('author_session')
        if not author:
            k7.append(f'{sf["stage"]}: no author session')
        elif author == reviewer:
            k7.append(f'{sf["stage"]}: the reviewer session {reviewer} wrote this stage file')
    out.append(('DR.K7', k7))

    if markdown is None:
        out.append(('DR.K8', ('not_run', 'no --markdown given')))
    else:
        out.append(('DR.K8', markdown_problems(markdown, fs, findings)))
    return out


def subjects(f, index):
    """The records a finding names, and the class model records those records cite, each as <stage>:<name>."""
    own, links = set(), set()
    stage = f.get('stage')
    for ref in f.get('records', []) if isinstance(f.get('records'), list) else []:
        own.add(f'{stage}:{ref}')
        hit = index.get(stage, {}).get(ref)
        if hit:
            links |= {f'{LINK_STAGE}:{x}' for x in hit[1]['links']}
    return own, links


def overlap(a, b):
    """Two findings are on one thing when one names a record that the other names or cites.
    Two records that only cite one class are not one thing: two operations of one class are two operations."""
    return bool(a[0] & (b[0] | b[1]) or b[0] & a[1])


def _collisions(findings, fs, index):
    rows = findings.get('collisions')
    if not isinstance(rows, list):
        return ['the findings file holds no collision table']
    bad, listed, ids = [], [], set()
    known = {f.get('id') for f in fs}
    for c in rows:
        if not isinstance(c, dict):
            continue
        if c.get('id') in ids:
            bad.append(f'{c.get("id")} is used twice')
        ids.add(c.get('id'))
        members = [x for x in c.get('findings', []) if isinstance(x, str)] if isinstance(c.get('findings'), list) else []
        for x in members:
            if x not in known:
                bad.append(f'{c.get("id")} names {x}, which is no finding')
        if not isinstance(c.get('ruling'), str) or not c['ruling'].strip():
            bad.append(f'{c.get("id")} has no ruling and no mark open')
        listed.append(set(members))
    subs = {f.get('id'): subjects(f, index) for f in fs}
    order = sorted(fs, key=lambda f: _num(f.get('id')))
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if target(a) == target(b) or not overlap(subs[a.get('id')], subs[b.get('id')]):
                continue
            if not any({a.get('id'), b.get('id')} <= s for s in listed):
                bad.append(f'{a.get("id")} and {b.get("id")}: {", ".join(sorted([target(a), target(b)]))}')
    return bad


def _verdicts(findings, fs, rules, packet_rules):
    bad, not_run = [], []
    vs = findings.get('verdicts') if isinstance(findings.get('verdicts'), list) else []
    by = {}
    for v in vs:
        if isinstance(v, dict):
            if v.get('rule_id') in by:
                bad.append(f'{v.get("rule_id")}: two verdicts')
            by[v.get('rule_id')] = v
    known = {r['rule_id'] for r in rules}
    for rid in by:
        if rid not in known:
            bad.append(f'{rid}: a verdict for no rule')
    for rule in rules:
        rid = rule['rule_id']
        prow = packet_rules.get(rid)
        if prow is None:
            bad.append(f'{rid}: the packet holds no rows for it')
            continue
        v = by.get(rid)
        if 'not_run' in prow:
            not_run.append(f'{rid}, {prow["not_run"]}')
            if v:
                bad.append(f'{rid}: a verdict on a rule that read no stage file')
            continue
        if not v:
            bad.append(f'{rid}: no verdict')
            continue
        n = len(prow['rows'])
        if v.get('records_judged') != n:
            bad.append(f'{rid}: {v.get("records_judged")} judged, and the packet lists {n}')
        cited = [f.get('id') for f in fs if f.get('rule_id') == rid]
        if v.get('verdict') == 'findings' and not cited:
            bad.append(f'{rid}: verdict findings, and no finding cites it')
        if v.get('verdict') == 'no_finding' and cited:
            bad.append(f'{rid}: verdict no finding, and {", ".join(cited)} cite it')
    return bad, not_run


# The markdown.

def _cells(line):
    return [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', line.strip().strip('|'))]


def first_cells(text):
    """The first cell of each table row of a markdown text, separator rows left out."""
    out = []
    for line in text.splitlines():
        if line.startswith('|') and not re.match(r'^\|[\s|:-]+\|?$', line):
            out.append(_cells(line)[0])
    return out


def markdown_problems(path, fs, findings):
    try:
        text = Path(path).read_text()
    except OSError as e:
        return [f'the markdown {path} cannot be read: {e}']
    return markdown_text_problems(text, fs, findings)


def markdown_text_problems(text, fs, findings):
    bad = []
    rows = findings.get('collisions') if isinstance(findings.get('collisions'), list) else []
    m = COUNTS.search(text)
    if not m:
        bad.append('the markdown holds no line "Findings: n. Collisions: m."')
    elif (int(m.group(1)), int(m.group(2))) != (len(fs), len(rows)):
        bad.append(f'the markdown counts {m.group(1)} findings and {m.group(2)} collisions, '
                   f'and the JSON holds {len(fs)} and {len(rows)}')
    firsts = first_cells(text)
    want = [f.get('id') for f in fs] + [c.get('id') for c in rows if isinstance(c, dict)]
    for i in want:
        if firsts.count(i) != 1:
            bad.append(f'{i} is the first cell of {firsts.count(i)} rows of the markdown')
    extra = sorted({c for c in firsts if re.match(r'^D[FC]-\d+$', c)} - set(want), key=_num)
    bad += [f'{c} is in the markdown and not in the JSON' for c in extra]
    return bad


def _md(v):
    return str(v).replace('|', '\\|').replace('\n', ' ')


def render(findings, packet, rules, results):
    fs = [f for f in findings['findings']]
    rows = findings['collisions']
    held = {x for c in rows if c['ruling'].strip() == 'open' for x in c['findings']}
    prules = {r['rule_id']: r for r in packet['rules']}
    verdicts = {v['rule_id']: v for v in findings['verdicts']}
    lines = ['# Design review', '',
             f'Reviewer session: `{findings["reviewer_session"]}`. Packet sha256: `{findings["packet_sha256"]}`.',
             f'Rules: {len(rules)}, from {", ".join(f"`{x}`" for x in RULE_FILES)}.', '',
             '## Stage files', '', '| Stage | File | sha256 | Author session |', '|---|---|---|---|']
    for sf in packet['stage_files']:
        lines.append(f'| {sf["stage"]} | `{os.path.basename(sf["path"])}` | `{sf["sha256"]}` | `{sf["author_session"]}` |')
    lines += ['', '## Verdicts', '', '| Rule | Title | Verdict | Judged | Findings |', '|---|---|---|---|---|']
    for rule in rules:
        rid, p = rule['rule_id'], prules[rule['rule_id']]
        if 'not_run' in p:
            lines.append(f'| {rid} | {_md(rule["title"])} | not run | 0 | {_md(p["not_run"])} |')
            continue
        v = verdicts[rid]
        cited = ', '.join(f['id'] for f in fs if f['rule_id'] == rid) or 'none'
        word = 'findings' if v['verdict'] == 'findings' else 'no finding'
        lines.append(f'| {rid} | {_md(rule["title"])} | {word} | {v["records_judged"]} | {cited} |')
    lines += ['', '## Findings', '', f'Findings: {len(fs)}. Collisions: {len(rows)}.', '',
              'A finding in an open collision is not final.', '',
              '| ID | Rule | Stage | Records | Severity | Evidence | Fix lands | Fix | Final |',
              '|---|---|---|---|---|---|---|---|---|']
    for f in sorted(fs, key=lambda x: _num(x['id'])):
        ev = '. '.join(f'`{e["record"]}` {e["field"]}: "{e["quote"]}"' for e in f['evidence'])
        lines.append(f'| {f["id"]} | {f["rule_id"]} | {f["stage"]} | {_md(", ".join(f["records"]))} | {f["severity"]} | '
                     f'{_md(ev)} | {_md(f["fix_lands"])} | {_md(f["fix"])} | {"no" if f["id"] in held else "yes"} |')
    by_id = {f['id']: f for f in fs}
    lines += ['', '## Collisions', '', '| ID | Findings | Fix targets | Ruling |', '|---|---|---|---|']
    for c in sorted(rows, key=lambda x: _num(x['id'])):
        targets = ', '.join(sorted({target(by_id[x]) for x in c['findings'] if x in by_id}))
        lines.append(f'| {c["id"]} | {", ".join(c["findings"])} | {_md(targets)} | {_md(c["ruling"])} |')
    not_run = [r for r in results if r[0] == 'DR.K6.not_run' and isinstance(r[1], tuple)]
    if not_run:
        lines += ['', '## Rules that did not run', '', _md(not_run[0][1][1])]
    return '\n'.join(lines) + '\n'


# The commands.

def check(args):
    if os.path.exists(args.report):
        raise SC.BadInput(f'refusing to overwrite {args.report}')
    findings, packet, rules, records = load_inputs(args.findings, args.packet)
    results = evaluate(findings, packet, rules, records, args.markdown)
    report = SC.Report(STAGE, __file__, args.findings)
    for fname in RULE_FILES + [SCHEMA.name]:
        report.source(f'skills/design-review/references/{fname}', sha256=SC.sha256_bytes(REFS / fname))
    for rid, failures in results:
        rclass = 'record' if rid in RECORD_RULES else 'stage'
        if isinstance(failures, tuple):
            report.not_run(rid, rid, rclass, failures[1])
        else:
            report.rule(rid, rid, rclass, failures)
    doc = report.doc()
    SC.write_new(args.report, json.dumps(doc, indent=1, ensure_ascii=False) + '\n')
    failed = [r['rule_id'] for r in doc['rules'] if r['status'] == 'fail']
    print(f'check: {doc["verdict"]}. Failing rules: {", ".join(failed) or "none"}. Report {args.report}')
    return SC.FAIL if failed else SC.PASS


def build(args):
    if os.path.exists(args.out):
        raise SC.BadInput(f'refusing to overwrite {args.out}')
    findings, packet, rules, records = load_inputs(args.findings, args.packet)
    results = evaluate(findings, packet, rules, records)
    failed = [(rid, f) for rid, f in results if rid not in ('DR.K8', 'DR.K6.not_run') and f]
    if failed:
        for rid, f in failed:
            print(f'build: {rid} fails: {"; ".join(f[:5])}', file=sys.stderr)
        print('build: nothing written', file=sys.stderr)
        return SC.FAIL
    text = render(findings, packet, rules, results)
    fs = findings['findings']
    problems = markdown_text_problems(text, fs, findings)
    if problems:
        print(f'build: DR.K8 fails on the built markdown: {"; ".join(problems)}. Nothing written', file=sys.stderr)
        return SC.FAIL
    SC.write_new(args.out, text)
    print(f'build: {len(fs)} findings, {len(findings["collisions"])} collisions. Markdown {args.out}')
    return SC.PASS


def main(argv):
    ap = argparse.ArgumentParser(prog='design_review.py')
    sub = ap.add_subparsers(dest='command', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--stage', action='append', default=[], help='<stage>=<file or copy folder>, once for each stage file')
    p.add_argument('--author-session', action='append', default=[], help='<stage>=<session that wrote the stage file>')
    p.add_argument('--context', action='append', default=[], help='data-flows=<file or copy folder>, the flows the records cite')
    p.add_argument('--out', required=True)
    c = sub.add_parser('check')
    c.add_argument('--findings', required=True)
    c.add_argument('--packet', required=True)
    c.add_argument('--report', required=True)
    c.add_argument('--markdown')
    b = sub.add_parser('build')
    b.add_argument('--findings', required=True)
    b.add_argument('--packet', required=True)
    b.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    try:
        return {'prepare': prepare, 'check': check, 'build': build}[args.command](args)
    except SC.BadInput as e:
        print(f'{args.command}: {e}', file=sys.stderr)
        return SC.BAD_INPUT


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
