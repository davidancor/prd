"""Markdown and OpenFlow DSL exports plus export ID inspection for prd:class-model."""
import collections
import re
import types

ARROWS = types.MappingProxyType({
    'association': '-->',
    'composition': '*--',
    'aggregation': 'o--',
    'generalization': '<|--',
})
MD_ROW = re.compile(r'^\|\s*((?:CL|AT|OP|AS)\.[0-9.]*[0-9])\s*\|')


def cell(value):
    if value is None or value == '':
        return ''
    if isinstance(value, list):
        value = ', '.join(str(v) for v in value)
    return str(value).replace('|', '\\|').replace('\n', ' ')


def table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    return out + ['| ' + ' | '.join(cell(c) for c in r) + ' |' for r in rows]


def _md_counts_and_inputs(m):
    classes = m['classes']
    n_attr = sum(len(c['attributes']) for c in classes)
    n_ops = sum(len(c['operations']) for c in classes)
    lines = [
        '# Class model', '',
        f"Built by `class_model.py build` at {m['produced_at']} from this JSON. "
        f"Requested by: {m.get('requested_by') or 'not stated'}.", '',
        'A value with no source is empty and shows Estimate. The physical data model is not here.', '', '## Counts', '',
    ]
    lines += table(['Item', 'Count'], [
        ['classes', len(classes)], ['attributes', n_attr], ['operations', n_ops],
        ['associations', len(m['associations'])], ['enums', len(m['enums'])],
        ['value objects', len(m['value_objects'])], ['words', len(m['vocabulary'])],
    ])
    lines += ['', '## Inputs', '']
    return lines + table(['Stage', 'Copy sha256'], [[s, f'`{h}`'] for s, h in m['upstream'].items()])


def _md_header(m):
    inv = m.get('built_inventory')
    lines = _md_counts_and_inputs(m)
    lines += ['', f"Built inventory: {'`' + inv['sha256'] + '`' if inv else 'none given, so no class is marked built'}.", '', '## Classes', '']
    return lines + table(
        ['ID', 'Class', 'Kind', 'Status', 'Records', 'Use cases', 'Operations'],
        [[c['id'], c['name'], c['kind'], c['status'], c['records'] or 'none', c['use_cases'] or 'none', len(c['operations'])]
         for c in m['classes']],
    )


def _md_class_extra_tables(c):
    lines = []
    if c['content_kinds']:
        lines += ['', 'Content shapes the kind selects, one per writer flow:', '']
        lines += table(['Kind', 'Flow', 'Fields'], [[k['kind'], k['from_flow'], [f['name'] for f in k['fields']]] for k in c['content_kinds']])
    if c['operations']:
        lines.append('')
        lines += table(
            ['ID', 'Operation', 'Function', 'Writes', 'Use cases', 'Precondition', 'Postcondition', 'Behavior'],
            [[o['id'], o['name'], o['function'], o['writes'], o['use_cases'], o['precondition'] or 'Estimate',
              o['postcondition'] or 'Estimate', o['behavior'] or 'Estimate'] for o in c['operations']],
        )
    return lines + ['']


def _md_class_detail(c):
    lines = [
        f"### {c['id']} {c['name']}", '', c.get('definition') or '', '',
        f"- Kind {c['kind']}, status {c['status']}. Name from {c.get('name_source') or 'not stated'}.",
        f"- Identity: {c.get('identity') or 'not stated'} Lifecycle: {c.get('lifecycle') or 'not stated'}",
        f"- Writer flows: {cell(c['flows']['writes']) or 'none'}. Reader flows: {cell(c['flows']['reads']) or 'none'}.",
    ]
    if c.get('design_gap'):
        lines.append(f"- Design gap: {c['design_gap']}")
    lines.append('')
    lines += table(
        ['ID', 'Attribute', 'Domain type', 'Mult', 'PII', 'Flow fields', 'Built column', 'Rule or source'],
        [[a['id'], a['name'], a['domain_type'], a['multiplicity'], a['pii_class'] or 'Estimate', a['de_ids'] or 'none',
          a['built_column'] or 'none', a.get('rule') or a.get('source') or ''] for a in c['attributes']],
    )
    return lines + _md_class_extra_tables(c)


def _md_associations_and_enums(m):
    names = {c['id']: c['name'] for c in m['classes']}
    lines = ['## Associations', '']
    lines += table(
        ['ID', 'From', 'To', 'Mult', 'Kind', 'Roles', 'Cites'],
        [[a['id'], f"{a['from']} {names.get(a['from'], '')}", f"{a['to']} {names.get(a['to'], '')}",
          f"{a['from_mult']} to {a['to_mult']}", a['kind'], a['roles'],
          a['flows'] + a['built_columns'] + a['use_cases'] or a.get('source') or ''] for a in m['associations']],
    )
    lines += ['', '## Enums', '']
    return lines + table(
        ['ID', 'Owner', 'Values', 'Cites'],
        [[e['id'], e['owner'] or 'none', e['values'], e['flows'] + ([e['built_column']] if e['built_column'] else [])]
         for e in m['enums']],
    )


def _md_vos_and_rules(m):
    lines = ['', '## Value objects', '']
    lines += table(
        ['ID', 'Value object', 'Owner', 'Fields', 'Cites', 'Open'],
        [[v['id'], v['name'], v['owner'], v['fields'] or 'none', v['flows'] + ([v['built_column']] if v['built_column'] else []),
          v.get('open') or ''] for v in m['value_objects']],
    )
    lines += ['', '## Words with one meaning', '']
    lines += table(
        ['ID', 'Word', 'Meaning', 'Not', 'Basis'],
        [[w['id'], w['word'], w['meaning'], w['rejected_meanings'], w['basis']] for w in m['vocabulary']],
    )
    lines += ['', '## Naming rules', '']
    return lines + table(
        ['ID', 'Rule', 'Cites', 'Source'],
        [[r['id'], r['rule'], r['flows'] + r['use_cases'] + r['built_columns'] or 'Estimate', r.get('source') or '']
         for r in m.get('naming_rules', [])],
    )


def render_markdown(m):
    lines = _md_header(m) + ['', '## Each class', '']
    for c in m['classes']:
        lines += _md_class_detail(c)
    lines += _md_associations_and_enums(m) + _md_vos_and_rules(m)
    return '\n'.join(lines) + '\n'


def model_ids(model):
    """Class, attribute, operation and association IDs of the JSON, in order, with repeats."""
    ids = []
    for c in model.get('classes') or []:
        ids += [c.get('id')] + [a.get('id') for a in c.get('attributes') or []] + [o.get('id') for o in c.get('operations') or []]
    return [i for i in ids + [a.get('id') for a in model.get('associations') or []] if i]


def compare_ids(model, found, where):
    want, have = collections.Counter(model_ids(model)), collections.Counter(found)
    order = list(dict.fromkeys(model_ids(model) + list(found)))
    return [f'{i} is in the JSON {want[i]} times and in the {where} {have[i]} times' for i in order if want[i] != have[i]]


def markdown_ids(text):
    return [m.group(1) for line in text.splitlines() for m in [MD_ROW.match(line)] if m]


def scene_ids(scene):
    ids = []
    for page in scene.get('pages', []) or []:
        for n in page.get('nodes', []) or []:
            if n.get('kind') != 'class':
                continue
            content = n.get('content') or {}
            ids += [str(content.get('label', '')).split(' ')[0]]
            for line in (content.get('classAttributes') or []) + (content.get('classMethods') or []):
                ids.append(str(line).lstrip('+-#~ ').split(' ')[0])
        for e in page.get('connectors', []) or []:
            labels = e.get('labels') or []
            if labels:
                ids.append(str(labels[0].get('text', '')).split(' ')[0])
    return [i for i in ids if re.fullmatch(r'(CL|AT|OP|AS)\.[0-9.]*[0-9]', i)]


def label(text):
    return re.sub(r'\s+', ' ', str(text)).replace('{', '(').replace('}', ')').replace('"', "'").strip()


def node(cid):
    return re.sub(r'[^0-9a-z]+', '_', str(cid).lower()).strip('_')


def _quoted(val):
    return f' "{label(val)}"' if val else ''


def class_dsl(m):
    """OpenFlow class family DSL: one class node per class, its attributes and operations, one edge per association."""
    lines = ['%% ofk 1', 'class', 'title: Class model']
    for c in m['classes']:
        lines.append(f"{node(c['id'])} = {label(c['id'] + ' ' + c['name'])} {{")
        lines += [f"  +{label(a['id'] + ' ' + a['name'] + ': ' + a['domain_type'])}" for a in c['attributes']]
        if c['operations']:
            lines.append('  ---')
            lines += [f"  +{label(o['id'] + ' ' + o['name'])}(): {label(o['function'])}" for o in c['operations']]
        lines.append('}')
    for a in m['associations']:
        role = label(a['id'] + (' ' + a['roles'][-1] if a.get('roles') else ''))
        if a['kind'] in ('composition', 'aggregation', 'generalization'):
            lines.append(f"{node(a['to'])}{_quoted(a['to_mult'])} {ARROWS[a['kind']]}{_quoted(a['from_mult'])} {node(a['from'])} : {role}")
        else:
            lines.append(f"{node(a['from'])}{_quoted(a['from_mult'])} -->{_quoted(a['to_mult'])} {node(a['to'])} : {role}")
    return '\n'.join(lines) + '\n'
