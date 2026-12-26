"""DBML parsing, markdown/DBML/ER DSL exports, and export ID inspection for prd:data-schema."""
import collections
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile

from ds_upstream import DBML_PACKAGE, ID, PARSER, PERSONAL, SQL_ENGINES, dct, lst


def parse_dbml(text, timeout=300):
    """{'ok': True, 'model': ...}, {'ok': False, 'loaded': True, 'errors': [...]}, or {'ok': False, 'loaded': False, 'reason': ...}."""
    npx = shutil.which('npx')
    if not npx:
        return {'ok': False, 'loaded': False, 'reason': 'npx is not installed, so the DBML parser cannot run'}
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'schema.dbml')
        with open(src, 'w') as f:
            f.write(text)
        command = 'node ' + shlex.quote(str(PARSER)) + ' ' + shlex.quote(src)
        try:
            r = subprocess.run([npx, '-y', '-p', DBML_PACKAGE, '-c', command], capture_output=True, text=True, timeout=timeout, cwd=tmp)
        except (OSError, subprocess.TimeoutExpired) as e:
            return {'ok': False, 'loaded': False, 'reason': f'the DBML parser did not run: {e}'}
    return _decode_dbml_output(r)


def _decode_dbml_output(r):
    line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith('{')), None)
    try:
        doc = json.loads(line) if line else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        return {'ok': False, 'loaded': False, 'reason': f'the DBML parser {DBML_PACKAGE} gave no result: ' + (r.stderr.strip()[-300:] or 'no output')}
    if doc.get('loaded') is False:
        doc['reason'] = f'the DBML parser {DBML_PACKAGE} did not load'
    return doc


def cell(value):
    if value is None or value == '':
        return ''
    if isinstance(value, list):
        value = ', '.join(str(v) for v in value)
    return str(value).replace('|', '\\|').replace('\n', ' ')


def table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    return out + ['| ' + ' | '.join(cell(c) for c in r) + ' |' for r in rows]


def column_cites(c):
    return c.get('attribute_ref') or c.get('association_ref') or c.get('standard_rule') or ''


def _md_counts(m):
    tables = m['tables']
    lines = [
        '# Data schema', '',
        f"Built by `data_schema.py build` at {m['produced_at']} from this JSON. "
        f"Requested by: {m.get('requested_by') or 'not stated'}.", '',
        'SQL comes from the JSON, never from the DBML. A value with no source is empty and shows Estimate.', '', '## Counts', '',
    ]
    return lines + table(['Item', 'Count'], [
        ['tables', len(tables)], ['columns', sum(len(t['columns']) for t in tables)],
        ['foreign keys', sum(len(t['foreign_keys']) for t in tables)], ['indexes', sum(len(t['indexes']) for t in tables)],
        ['table checks', sum(len(t['checks']) for t in tables)], ['cross-store links', len(m['cross_store_links'])],
        ['enums', len(m['enums'])], ['defaults', sum(1 for t in tables for c in t['columns'] if c.get('default'))],
    ])


def _md_header_and_inputs(m):
    inv = m.get('built_inventory')
    lines = _md_counts(m) + ['', '## Inputs', '']
    lines += table(['Stage', 'Copy sha256'], [[s, f'`{h}`'] for s, h in m['upstream'].items()])
    lines += ['', f"Built inventory: {'`' + inv['sha256'] + '`' if inv else 'none given, so no table is marked built'}. Tooling: `{m['tooling']['sha256']}`.", '', '## Databases', '']
    return lines + table(['Database', 'Engine', 'Personal data', 'Note', 'Cites'], [
        [d['id'], d['engine'] or 'Estimate', 'yes' if d['personal_data'] else 'no', d.get('note') or '',
         d['tooling'] + d['decisions'] + d['forms']] for d in m['databases']
    ])


def _md_rules_and_tables(m):
    lines = ['', '## Standard rules', '', f"Money columns end in `{m.get('money_minor_suffix') or 'no suffix set'}`.", '']
    lines += table(['Rule', 'Name', 'Role', 'Text', 'Cites'], [
        [r['id'], r['name'], r.get('role') or '', r['rule'],
         r['requirements'] + r['decisions'] + r['forms'] + r['failure_modes'] + r['built'] or 'Estimate']
        for r in m['standard_rules']
    ])
    lines += ['', '## Tables', '']
    return lines + table(['ID', 'Table', 'Database', 'Status', 'Cites', 'Primary key', 'Columns', 'Additions', 'Keys out'], [
        [t['id'], t['name'], t['db'], t['status'], t['class_refs'] or t['junction_of'] or t['serves'], t['primary_key'],
         len(t['columns']), sum(1 for c in t['columns'] if c['status'] == 'addition'), len(t['foreign_keys'])]
        for t in m['tables']
    ])


def _md_table_detail(t):
    ret, pd = t['retention'], t.get('personal_data')
    lines = [
        f"### {t['id']} {t['name']}", '',
        f"- Database {t['db']}, status {t['status']}" + (f", built at `{t['at']}`" if t.get('at') else '') +
        (', write once' if t.get('write_once') else '') + (f", kind column `{t['discriminator']}`" if t.get('discriminator') else '') + '.',
        f"- Retention: {ret.get('rule') or 'Estimate'}" + (f" Cites {cell(ret['requirements'] + ret['failure_modes'])}." if ret['requirements'] + ret['failure_modes'] else ''),
        f"- Personal data: {'none' if pd is None else (pd.get('handling') or 'Estimate')}" +
        (f" Cites {cell(pd['requirements'] + pd['failure_modes'])}." if pd and pd['requirements'] + pd['failure_modes'] else ''), '',
    ]
    lines += table(['ID', 'Column', 'Type', 'Null', 'Default', 'Cites', 'Check or value object', 'PII', 'Status'], [
        [c['id'], c['name'], c['sql_type'], 'yes' if c['nullable'] else 'no', c.get('default') or '', column_cites(c),
         '; '.join(v for v in [('unique' if c.get('unique') else ''),
                               ('in (' + ', '.join(c['check']['values']) + ')') if c.get('check') else '',
                               ('check ' + c['check_expr']) if c.get('check_expr') else '', c.get('value_object_ref') or ''] if v),
         c.get('pii_class') or 'Estimate', c['status'] + (' backfill' if c.get('backfill') else '')] for c in t['columns']
    ])
    return lines + _md_table_extras(t)


def _md_table_extras(t):
    lines = []
    if t['checks']:
        lines += [''] + table(['ID', 'Table check', 'Status', 'Cites'], [
            [k['id'], k['expr'], k['status'], k.get('at') or k.get('standard_rule') or k['attribute_refs'] + k['requirements']]
            for k in t['checks']
        ])
    if t['foreign_keys']:
        lines += [''] + table(['ID', 'Key', 'References', 'On delete', 'Association', 'Status'], [
            [f['id'], f['columns'], f"{f['references']['table']} ({', '.join(f['references']['columns'])})",
             f"{f['on_delete']}, {f['on_delete_reason']}", f['association_ref'], f['status']] for f in t['foreign_keys']
        ])
    if t['indexes']:
        lines += [''] + table(['ID', 'Index', 'Columns', 'Unique', 'Where', 'Serves', 'Status'], [
            [i['id'], i['name'], i['columns'], 'yes' if i['unique'] else 'no', i.get('where') or '', i['serves'], i['status']]
            for i in t['indexes']
        ])
    return lines + ['']


def _md_footer(m):
    lines = ['## Links between two databases', '', 'No database can hold a key across two databases. Each link is a checked ID.', '']
    lines += table(['ID', 'Table', 'Columns', 'Points at', 'Association', 'Replaced by'], [
        [k['id'], f"{k['table']} ({k['database']})", k['columns'],
         f"{k['references']['table']} ({k['references']['database']}): {', '.join(k['references']['columns'])}",
         k['association_ref'], k.get('replaced_by') or 'Estimate'] for k in m['cross_store_links']
    ])
    lines += ['', '## Key aliases', '']
    lines += table(['Alias', 'Table', 'Role', 'Column', 'Association', 'Reason'],
                   [[k['id'], k['table'], k['role'], k['column'], k['association_ref'], k['reason']] for k in m['key_aliases']])
    lines += ['', '## Enums', '']
    lines += table(['Enum', 'Class model enum', 'Values', 'Rule'], [[e['id'], e['enum_ref'], e['values'], e['standard_rule']] for e in m['enums']])
    lines += ['', '## Associations with no column', '']
    lines += table(['Link', 'Association', 'Table', 'Why'], [[d['id'], d['association_ref'], d.get('table') or '', d['why']] for d in m['derived_links']])
    lines += ['', '## Classes with no table', '']
    return lines + table(['Record', 'Class', 'Why'], [[n['id'], n['class_ref'], n['why']] for n in m['not_stored']])


def render_markdown(m):
    lines = _md_header_and_inputs(m) + _md_rules_and_tables(m) + ['', '## Each table', '']
    for t in m['tables']:
        lines += _md_table_detail(t)
    lines += _md_footer(m)
    return '\n'.join(lines) + '\n'


def q(s):
    return str(s).replace('\\', '\\\\').replace("'", "\\'")


def qi(s):
    return '"' + str(s) + '"'


def _dbml_column_note(c):
    note = [c['id']]
    if c.get('check'):
        note.append('in (' + ', '.join(c['check']['values']) + ')')
    if c.get('check_expr'):
        note.append('check ' + c['check_expr'])
    if c.get('value_object_ref'):
        note.append(f"value object {c['value_object_ref']}")
    if c.get('pii_class') in PERSONAL:
        note.append(f"pii {c['pii_class']}")
    note.append(c['status'] + (', nullable until the rows are backfilled' if c.get('backfill') else ''))
    return f"note: '{q('; '.join(note))}'"


def _dbml_column_line(t, c):
    opts = []
    if c['name'] in t['primary_key'] and len(t['primary_key']) == 1:
        opts.append('pk')
    for flag, key in (('increment', 'identity'), ('unique', 'unique')):
        if c.get(key):
            opts.append(flag)
    if not c['nullable']:
        opts.append('not null')
    if c.get('default'):
        opts.append(f"default: `{c['default']}`")
    opts.append(_dbml_column_note(c))
    return f"  {qi(c['name'])} {qi(c['sql_type'])} [{', '.join(opts)}]"


def _dbml_table_block(t):
    lines = [f"Table {qi(t['name'])} {{"] + [_dbml_column_line(t, c) for c in t['columns']]
    entries = [f"    ({', '.join(qi(c) for c in t['primary_key'])}) [pk]"] if len(t['primary_key']) > 1 else []
    for i in t['indexes']:
        if i.get('inline'):
            continue
        items = [f'`{c}`' if c in i.get('expressions', []) else qi(c) for c in i['columns']]
        opts = (['unique'] if i['unique'] else []) + [f"name: '{q(i['name'])}'"]
        note = ([f"where {i['where']}"] if i.get('where') else []) + [f'{c} descending' for c, o in i.get('order', {}).items() if o == 'desc']
        if note:
            opts.append(f"note: '{q('; '.join(note))}'")
        entries.append(f"    {items[0] if len(items) == 1 else '(' + ', '.join(items) + ')'} [{', '.join(opts)}]")
    if entries:
        lines += ['  indexes {'] + entries + ['  }']
    note = f"{t['id']}. {t['db']} database, {t['status']}."
    if t['checks']:
        note += ' Checks: ' + '; '.join(f"{k['id']} {k['expr']}" for k in t['checks']) + '.'
    return lines + [f"  Note: '{q(note)}'", '}', '']


def _dbml_side(tn, cols):
    return f'{qi(tn)}.{qi(cols[0])}' if len(cols) == 1 else f"{qi(tn)}.({', '.join(qi(c) for c in cols)})"


def _dbml_groups_and_refs(m, drawn):
    lines, by_db = [], collections.OrderedDict()
    for t in drawn:
        by_db.setdefault(t['db'], []).append(t['name'])
    notes = {d['name']: d.get('note') or '' for d in m['databases']}
    for db, names in by_db.items():
        lines.append(f"TableGroup {qi(db)} [note: '{q(notes.get(db, ''))}'] {{")
        lines += [f'  {qi(n)}' for n in names] + ['}', '']
    lines += [f"// Cross-store link {k['id']}: {k['table']} ({', '.join(k['columns'])}) to {k['references']['table']} "
              f"({', '.join(k['references']['columns'])}), {k['database']} to {k['references']['database']}" for k in m['cross_store_links']]
    lines.append('')
    names = {t['name']: t['db'] for t in drawn}
    for t in drawn:
        for f in t['foreign_keys']:
            ref = f['references']
            if names.get(ref['table']) == t['db'] and f['columns'] and ref['columns']:
                lines.append(f"Ref: {_dbml_side(t['name'], f['columns'])} > {_dbml_side(ref['table'], ref['columns'])} [delete: {f['on_delete']}]")
    return lines


def _drawn_in_dbml(m, t):
    dbs = {d.get('name'): d for d in lst(m.get('databases')) if isinstance(d, dict)}
    d = dbs.get(t.get('db'))
    return not (d and d.get('engine') and str(d['engine']).lower() not in SQL_ENGINES)


def render_dbml(m):
    drawn = [t for t in lst(m.get('tables')) if isinstance(t, dict) and _drawn_in_dbml(m, t)]
    lines = [
        '// Data schema. Built by data_schema.py from the data schema JSON. Never edited by hand.',
        '// SQL comes from the JSON, never from this file. A partial index and a check constraint are notes here.',
        '// A link between two databases is not a Ref. Each one is listed below the TableGroups and in cross_store_links.', '',
    ]
    for t in drawn:
        lines += _dbml_table_block(t)
    return '\n'.join(lines + _dbml_groups_and_refs(m, drawn)) + '\n'


def label(text):
    return re.sub(r'\s+', ' ', str(text)).replace('"', "'").replace('{', '(').replace('}', ')').strip()


def node(tid):
    return re.sub(r'[^0-9a-z]+', '_', str(tid).lower()).strip('_')


def _er_table_lines(t, cross_links):
    keyed = {c for f in t['foreign_keys'] for c in f['columns']} | {c for k in cross_links if k['table'] == t['name'] for c in k['columns']}
    lines = [f"{node(t['id'])} = \"{label(t['id'] + ' ' + t['name'])}\" {{"]
    for c in t['columns']:
        flags = (['pk'] if c['name'] in t['primary_key'] else []) + (['fk'] if c['name'] in keyed else []) + \
                (['unique'] if c.get('unique') else []) + (['null'] if c['nullable'] else ['not-null'])
        lines.append(f"  \"{label(c['id'] + ' ' + c['name'])}\" \"{label(c['sql_type'])}\" {' '.join(flags)}")
    return lines + ['}']


def er_dsl(m):
    """OpenFlow ER family DSL: one entity per table inside one group per database, one edge per key and per link."""
    lines, by_db = ['%% ofk 1', 'erd', 'title: Data schema'], collections.OrderedDict()
    for t in m['tables']:
        by_db.setdefault(t['db'], []).append(t)
    for db, tables in by_db.items():
        lines.append(f'group "{label("DB." + db)}" {{')
        for t in tables:
            lines += _er_table_lines(t, m['cross_store_links'])
        lines.append('}')
    ids = {t['name']: node(t['id']) for t in m['tables']}
    for t in m['tables']:
        for f in t['foreign_keys']:
            if f['references']['table'] in ids:
                end = 'o|' if any(c['nullable'] for c in t['columns'] if c['name'] in f['columns']) else '||'
                lines.append(f"{node(t['id'])} }}o--{end} {ids[f['references']['table']]} : \"{label(f['id'] + ' ' + ', '.join(f['columns']))}\"")
    for k in m['cross_store_links']:
        if k['table'] in ids and k['references']['table'] in ids:
            lines.append(f"{ids[k['table']]} }}o..o| {ids[k['references']['table']]} : \"{label(k['id'] + ' ' + ', '.join(k['columns']) + ' across databases')}\"")
    return '\n'.join(lines) + '\n'


def model_ids(model):
    """Table, column, key, index, check and link IDs of the JSON, in order, with repeats."""
    ids = []
    for t in lst(model.get('tables')):
        ids.append(t.get('id'))
        for key in ('columns', 'foreign_keys', 'indexes', 'checks'):
            ids += [r.get('id') for r in lst(t.get(key)) if isinstance(r, dict)]
    ids += [k.get('id') for k in lst(model.get('cross_store_links')) if isinstance(k, dict)]
    return [str(i) for i in ids if i]


def compare_ids(want_ids, found, where):
    want, have = collections.Counter(want_ids), collections.Counter(found)
    order = list(dict.fromkeys(list(want_ids) + list(found)))
    return [f'{i} is in the JSON {want[i]} times and in the {where} {have[i]} times' for i in order if want[i] != have[i]]


def md_rows(text):
    for line in text.splitlines():
        if line.startswith('|'):
            cells = [c.strip() for c in re.split(r'(?<!\\)\|', line)[1:-1]]
            if cells and ID.fullmatch(cells[0]):
                yield cells


def markdown_ids(text):
    return [cells[0] for cells in md_rows(text)]


def drawn_ids(model):
    """Table, column, key and link IDs that the drawing must hold."""
    ids = []
    for t in lst(model.get('tables')):
        ids += [t.get('id')] + [c.get('id') for c in lst(t.get('columns'))] + [f.get('id') for f in lst(t.get('foreign_keys'))]
    return [str(i) for i in ids + [k.get('id') for k in lst(model.get('cross_store_links'))] if i]


def scene_ids(scene):
    ids = []
    for page in lst(dct(scene).get('pages')):
        for n in lst(page.get('nodes')):
            if n.get('kind') != 'er_entity':
                continue
            content = dct(n.get('content'))
            ids.append(str(content.get('label', '')).split(' ')[0])
            ids += [str(dct(f).get('name', '')).split(' ')[0] for f in lst(content.get('erFields'))]
        for e in lst(page.get('connectors')):
            labels = lst(e.get('labels'))
            if labels:
                ids.append(str(dct(labels[0]).get('text', '')).split(' ')[0])
    return [i for i in ids if ID.fullmatch(i)]
