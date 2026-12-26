"""Rule loading, record extraction, filtering, and packet preparation for prd:design-review."""
from dataclasses import dataclass
import datetime
import json
import os
from pathlib import Path
import re
import types

import stage_contract as SC

HERE = Path(__file__).resolve().parent
REFS = HERE.parent / 'references'
SKILLS = HERE.parents[1]

STAGE = 'design-review'
FINDINGS_SCHEMA = 'prd.design-review.v1'
PACKET_SCHEMA = 'prd.design-review-packet.v1'
RULE_FILES = ('rules-names.md', 'rules-classes.md', 'rules-schema.md')
PREFIX = types.MappingProxyType({
    'rules-names.md': 'DR.N',
    'rules-classes.md': 'DR.C',
    'rules-schema.md': 'DR.S',
})
SCHEMA = REFS / 'design-review.schema.json'
CHECK_RULES = ('DR.K0', 'DR.K1', 'DR.K2', 'DR.K3', 'DR.K4', 'DR.K5', 'DR.K6', 'DR.K7', 'DR.K8')
RECORD_RULES = ('DR.K0', 'DR.K1', 'DR.K2', 'DR.K3', 'DR.K4')
FIX_FORMS = ('spec', 'build-rule')

STAGES = types.MappingProxyType({
    'class-model': ('class-model.v1', 'class-model-v1*.json'),
    'data-schema': ('data-schema.v1', 'data-schema-v1*.json'),
    'api-design': ('api-design.v1', 'api-design-v1*.json'),
    'decomposition': ('decomposition-functions.v1', 'decomposition-functions-v1*.json'),
})
KINDS = types.MappingProxyType({
    'class-model': ('classes', 'attributes', 'operations', 'associations', 'enums', 'value_objects', 'vocabulary'),
    'data-schema': ('tables', 'columns'),
    'api-design': ('operations', 'errors', 'auth_schemes', 'schemas', 'exclusions', 'adapter_calls', 'non_api_interfaces'),
    'decomposition': ('functions',),
})
LINKS = types.MappingProxyType({
    ('data-schema', 'tables'): ('class_refs',),
    ('data-schema', 'columns'): ('attribute_ref', 'association_ref', 'also_attribute_refs'),
    ('api-design', 'operations'): ('resource',),
    ('api-design', 'schemas'): ('class',),
})
LINK_STAGE = 'class-model'
NAME_KEYS = ('name', 'word', 'flow', 'code', 'interface', 'operation_id')

SQL_RESERVED = frozenset('''
all analyse analyze and any array as asc asymmetric authorization between binary both case cast check collate column
concurrently constraint create cross current_catalog current_date current_role current_schema current_time
current_timestamp current_user default deferrable delete desc distinct do drop else end except exists false fetch for
foreign freeze from full grant group having ilike in initially inner insert intersect into is isnull join lateral leading
left like limit localtime localtimestamp natural not notnull null offset on only or order outer overlaps placing primary
references returning right select session_user similar some symmetric table tablesample then to trailing true union
unique update user using values variadic verbose when where window with
'''.split())
NAMED_FILTERS = ('@nonempty', '@empty', '@sql-reserved')
CONTEXTS = types.MappingProxyType({'data-flows': (('data-flows.v1', 'data_flows.v1'), 'data-flows-v1*.json')})

MISSING = object()
HEAD = re.compile(r'^## (DR\.[A-Z]\d+) (.+)$')
ITEM = re.compile(r'^- (Test|Break|Fix|Reads|Context): (.+)$')
READ = re.compile(r'^([a-z][a-z0-9-]*):([a-z_]+)((?:\{[^{}]+\})*)$')
FILTER = re.compile(r'\{([a-z_][a-z0-9_.]*)=([^{}]+)\}')
COUNTS = re.compile(r'^Findings: (\d+)\. Collisions: (\d+)\.$', re.M)
UPSTREAM = re.compile(r'^upstream:([a-z][a-z0-9]*(?:-[a-z0-9]+)*)$')


@dataclass(frozen=True)
class _RecordSlot:
    stage: str
    kind: str
    raw: dict
    extra: dict


def _parse_rule_file(path, fname, seen):
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError as exc:
        raise SC.BadInput(f'rule file {path}: {exc}') from exc
    rules, rule = [], None
    for line in lines + ['## end']:
        if line.startswith('## '):
            if rule:
                rules.append(_finish(rule, fname))
            match = HEAD.match(line)
            rule = {'rule_id': match.group(1), 'title': match.group(2).strip(), 'file': fname} if match else None
            if rule:
                if rule['rule_id'] in seen:
                    raise SC.BadInput(f'{rule["rule_id"]} is in the rule files twice')
                seen.add(rule['rule_id'])
            continue
        match = ITEM.match(line)
        if rule and match:
            rule[match.group(1).lower()] = match.group(2).strip()
    return rules


def load_rules(folder=REFS):
    """Every rule of the three rule files, in file order. Bad input names the rule that cannot be read."""
    rules, seen = [], set()
    for fname in RULE_FILES:
        rules.extend(_parse_rule_file(Path(folder) / fname, fname, seen))
    return rules


def _parse_filters(rid, raw_filters):
    filters = []
    for field, values in FILTER.findall(raw_filters):
        vals = values.split('|')
        bad = [val for val in vals if val.startswith('@') and val not in NAMED_FILTERS]
        if bad:
            raise SC.BadInput(f'{rid} names the filter {bad[0]}, which is not one of {", ".join(NAMED_FILTERS)}')
        filters.append([field, vals])
    return filters


def _parse_reads(rid, raw_reads):
    reads = []
    for text in re.findall(r'`([^`]+)`', raw_reads):
        match = READ.match(text)
        if not match or match.group(1) not in KINDS or match.group(2) not in KINDS[match.group(1)]:
            raise SC.BadInput(f'{rid} reads {text}, which is no <stage>:<kind> of this skill')
        filters = _parse_filters(rid, match.group(3))
        reads.append({'stage': match.group(1), 'kind': match.group(2), 'filters': filters, 'text': text})
    if not reads:
        raise SC.BadInput(f'{rid} has a Reads line with no <stage>:<kind>')
    return reads


def _finish(rule, fname):
    rid = rule['rule_id']
    if not rid.startswith(PREFIX[fname]):
        raise SC.BadInput(f'{rid} sits in {fname}, whose rules start {PREFIX[fname]}')
    for key in ('test', 'break', 'fix', 'reads'):
        if not rule.get(key):
            raise SC.BadInput(f'{rid} has no {key.capitalize()} line')
    rule['reads'] = _parse_reads(rid, rule['reads'])
    context = re.findall(r'`([^`]+)`', rule.get('context', ''))
    bad = [item for item in context if item not in CONTEXTS]
    if bad or (rule.get('context') and not context):
        label = bad[0] if bad else rule['context']
        raise SC.BadInput(f'{rid} names the context {label}, which is not one of {", ".join(CONTEXTS)}')
    rule['context'] = context
    return rule


def _list(obj, key):
    val = obj.get(key) if isinstance(obj, dict) else None
    return [item for item in val if isinstance(item, dict)] if isinstance(val, list) else []


def _key(rec, idx):
    for key in NAME_KEYS:
        if isinstance(rec.get(key), str) and rec[key]:
            return rec[key]
    return f'[{idx}]'


def _names(items):
    return [item.get('name') if isinstance(item, dict) else item for item in items] if isinstance(items, list) else items


def _summary(kind, item):
    if kind == 'foreign_keys':
        ref = item.get('references') if isinstance(item.get('references'), dict) else {}
        return f'{item.get("columns")} -> {ref.get("table")} {ref.get("columns")}'
    return f'{"unique " if item.get("unique") else ""}{item.get("name")} {item.get("columns")}'


def _shrink_class(view):
    for key in ('attributes', 'operations'):
        if key in view:
            view[key] = _names(view[key])
    if isinstance(view.get('content_kinds'), list):
        view['content_kinds'] = [
            {'kind': item.get('kind'), 'from_flow': item.get('from_flow'), 'fields': _names(item.get('fields'))}
            if isinstance(item, dict) else item
            for item in view['content_kinds']
        ]


def _shrink_table(view):
    if isinstance(view.get('columns'), list):
        view['columns'] = [
            f'{col.get("name")} {col.get("sql_type")}{"" if col.get("nullable", True) else " not null"}'
            for col in view['columns'] if isinstance(col, dict)
        ]
    for key in ('foreign_keys', 'indexes'):
        if isinstance(view.get(key), list):
            view[key] = [_summary(key, item) for item in view[key] if isinstance(item, dict)]


def _shrink_operation(view):
    for key in ('request', 'designed_request'):
        if isinstance(view.get(key), dict):
            body = view[key]
            view[key] = _names(body['fields']) if isinstance(body.get('fields'), list) else sorted(body.get('properties') or {})
    if isinstance(view.get('responses'), list):
        view['responses'] = [
            {'status': item.get('status'), 'schema': item.get('schema')} if isinstance(item, dict) else item
            for item in view['responses']
        ]


def _view(slot):
    """What the packet shows the reader. Nested lists shrink to their names."""
    view = dict(slot.raw)
    if slot.kind == 'classes':
        _shrink_class(view)
    elif slot.kind == 'tables':
        _shrink_table(view)
    elif slot.stage == 'api-design' and slot.kind == 'operations':
        _shrink_operation(view)
    view.update(slot.extra)
    return view


def _links(stage, kind, raw):
    out = []
    for field in LINKS.get((stage, kind), ()):
        val = raw.get(field)
        for item in (val if isinstance(val, list) else [val]):
            if isinstance(item, str) and item and item not in out:
                out.append(item)
    return out


class _Extractor:
    def __init__(self, stage):
        self.stage = stage
        self.out = {kind: {} for kind in KINDS[stage]}
        self.seen = {}

    def add(self, kind, raw, fallback_extra):
        fallback, extra = fallback_extra
        rid = raw.get('id')
        ref = rid if isinstance(rid, str) and rid else fallback
        self.seen[ref] = self.seen.get(ref, 0) + 1
        if self.seen[ref] > 1:
            ref = f'{ref}~{self.seen[ref]}'
        slot = _RecordSlot(self.stage, kind, raw, extra)
        self.out[kind][ref] = {'raw': raw, 'view': _view(slot), 'links': _links(self.stage, kind, raw)}
        return ref

    def extract_class_model(self, doc):
        for idx, cls_rec in enumerate(_list(doc, 'classes')):
            cref = self.add('classes', cls_rec, (f'classes#{_key(cls_rec, idx)}', {}))
            label = f'{cref} {cls_rec.get("name", "")}'.strip()
            for attr_idx, attr in enumerate(_list(cls_rec, 'attributes')):
                self.add('attributes', attr, (f'{cref}#{_key(attr, attr_idx)}', {'class': label}))
            for op_idx, oper in enumerate(_list(cls_rec, 'operations')):
                self.add('operations', oper, (f'{cref}#{_key(oper, op_idx)}', {'class': label}))
        for kind in ('associations', 'enums', 'value_objects', 'vocabulary'):
            for idx, rec in enumerate(_list(doc, kind)):
                self.add(kind, rec, (f'{kind}#{_key(rec, idx)}', {}))

    def extract_data_schema(self, doc):
        for idx, tbl in enumerate(_list(doc, 'tables')):
            tref = self.add('tables', tbl, (f'tables#{_key(tbl, idx)}', {}))
            extra = {'table': f'{tref} {tbl.get("name", "")}'.strip(), 'table_class_refs': tbl.get('class_refs')}
            for col_idx, col in enumerate(_list(tbl, 'columns')):
                self.add('columns', col, (f'{tref}#{_key(col, col_idx)}', extra))

    def extract_flat(self, doc):
        for kind in KINDS[self.stage]:
            for idx, rec in enumerate(_list(doc, kind)):
                self.add(kind, rec, (f'{kind}#{_key(rec, idx)}', {}))


def extract(stage, doc):
    """Map of kind to {name: {raw, view, links}} for every record of one stage file."""
    worker = _Extractor(stage)
    if stage == 'class-model':
        worker.extract_class_model(doc)
    elif stage == 'data-schema':
        worker.extract_data_schema(doc)
    else:
        worker.extract_flat(doc)
    return worker.out


def flat(records):
    """Map of record name to (kind, record) across the kinds of one stage."""
    return {ref: (kind, rec) for kind, recs in records.items() for ref, rec in recs.items()}


def field_value(raw, path):
    """The value at a dotted path of a record. A digit part indexes a list. MISSING when absent."""
    val = raw
    for part in path.split('.'):
        if isinstance(val, dict) and part in val:
            val = val[part]
        elif isinstance(val, list) and part.isdigit() and int(part) < len(val):
            val = val[int(part)]
        else:
            return MISSING
    return val


def _empty(val):
    return val is MISSING or val is None or val == '' or val == [] or val == {}


def _match_text(val, want):
    if not isinstance(val, (str, int, float)):
        return False
    text, target_val = str(val).lower(), want.lower()
    if target_val.startswith('*'):
        return text.endswith(target_val[1:])
    if target_val.endswith('*'):
        return text.startswith(target_val[:-1])
    return text == target_val


def _match(val, want):
    if want in ('@nonempty', '@empty'):
        return _empty(val) if want == '@empty' else not _empty(val)
    if want == '@sql-reserved':
        return isinstance(val, str) and val.lower() in SQL_RESERVED
    if val is MISSING:
        return False
    if isinstance(val, bool) or val is None:
        return want == ('null' if val is None else ('true' if val else 'false'))
    return _match_text(val, want)


def keep(raw, filters):
    return all(any(_match(field_value(raw, field), wanted) for wanted in values) for field, values in filters)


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
    """Each flow by its id: name, description, source, sink, payload field names, and read/write records."""
    flows = {}
    for entry in _list(doc, 'entries'):
        if not isinstance(entry.get('id'), str):
            continue
        shape = entry.get('payload_shape') if isinstance(entry.get('payload_shape'), dict) else {}
        notes = _notes(entry)
        flows[entry['id']] = {
            'name': entry.get('name'), 'description': entry.get('description'),
            'source': entry.get('source'), 'sink': entry.get('sink'),
            'payload': shape.get('name'), 'fields': _names(shape.get('fields') or []),
            'reads': notes.get('reads', entry.get('reads', [])),
            'writes': notes.get('writes', entry.get('writes', [])),
        }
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


def packet_sha256(packet):
    """The hash a findings file pins. Leaves out file paths and stamp so a moved folder keeps its findings."""
    body = {k: v for k, v in packet.items() if k != 'produced_at'}
    body['stage_files'] = [{k: v for k, v in sf.items() if k != 'path'} for sf in packet.get('stage_files', [])]
    if isinstance(packet.get('context'), dict):
        body['context'] = {name: {k: v for k, v in ctx.items() if k != 'path'} for name, ctx in packet['context'].items()}
    return SC.sha256_canonical(body)


def _pairs(values, flag):
    out = {}
    for item in values:
        key, sep, rest = item.partition('=')
        if not sep or not key or not rest:
            raise SC.BadInput(f'{flag} {item} is not <stage>=<value>')
        if key in out:
            raise SC.BadInput(f'{flag} names {key} twice')
        out[key] = rest
    return out


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _validate_prepare_args(args):
    paths = _pairs(args.stage, '--stage')
    sessions = _pairs(args.author_session, '--author-session')
    if not paths:
        raise SC.BadInput('prepare needs at least one --stage')
    for stage in (*paths, *sessions):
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
    return paths, sessions, contexts


def _load_prepare_sources(paths, sessions, contexts):
    context = {}
    for name, path in contexts.items():
        doc = read_context(name, path)
        context[name] = {'path': os.path.abspath(path), 'sha256': SC.sha256_canonical(doc), **flow_context(doc)}
    records, stage_files = {}, []
    for stage, path in paths.items():
        doc = read_stage(stage, path)
        records[stage] = extract(stage, doc)
        session = sessions.get(stage, '')
        stage_files.append({
            'stage': stage, 'path': os.path.abspath(path), 'sha256': SC.sha256_canonical(doc),
            'author_session': session, 'estimate': [] if session else ['author_session'],
        })
    return context, records, stage_files


def _packet_rule_entry(rule, records, context):
    rows, missing = [], []
    for read in rule['reads']:
        if read['stage'] not in records:
            missing.append(f'{read["stage"]}:{read["kind"]}')
            continue
        for ref, rec in records[read['stage']][read['kind']].items():
            if keep(rec['raw'], read['filters']):
                rows.append({'stage': read['stage'], 'record': ref})
    entry = {
        'rule_id': rule['rule_id'], 'title': rule['title'], 'file': rule['file'], 'test': rule['test'],
        'reads': [r['text'] for r in rule['reads']], 'rows': rows, 'missing': missing,
    }
    lacking = [ctx for ctx in rule['context'] if ctx not in context]
    if len(missing) == len(rule['reads']):
        entry['not_run'] = 'stage file not given for ' + ', '.join(missing)
    elif lacking:
        entry['not_run'] = 'context ' + ', '.join(lacking) + ' not given'
    return entry


def _build_packet(rules, sources, out_rules):
    context, records, stage_files = sources
    packet = {
        '_schema': PACKET_SCHEMA,
        'produced_by': 'skills/design-review/scripts/design_review.py prepare',
        'produced_at': stamp(),
        'rules_sha256': SC.sha256_canonical(rules),
        'stage_files': stage_files,
        'rules': out_rules,
        'records': {
            stg: {
                kind: {ref: {'view': rec['view'], 'links': rec['links']} for ref, rec in recs.items()}
                for kind, recs in kinds.items()
            }
            for stg, kinds in records.items()
        },
    }
    if context:
        packet['context'] = context
    return packet


def prepare(args):
    rules = load_rules()
    paths, sessions, contexts = _validate_prepare_args(args)
    sources = _load_prepare_sources(paths, sessions, contexts)
    context, records, _ = sources
    out_rules = [_packet_rule_entry(rule, records, context) for rule in rules]
    packet = _build_packet(rules, sources, out_rules)
    SC.write_new(args.out, json.dumps(packet, indent=1, ensure_ascii=False) + '\n')
    counted = sum(len(item['rows']) for item in out_rules)
    not_run = [item['rule_id'] for item in out_rules if 'not_run' in item]
    print(f'prepare: {len(out_rules)} rules, {counted} rows to judge, {len(not_run)} not run. Packet {args.out}')
    print(f'packet_sha256 {packet_sha256(packet)}')
    return SC.PASS
