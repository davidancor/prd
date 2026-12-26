"""OpenFlow DSL and HTML rendering for N² matrices."""
from __future__ import annotations

from dataclasses import dataclass
import html
import json
from pathlib import Path
import types

SCHEMA = Path(__file__).resolve().parents[1] / 'references/n2-chart.schema.json'
_COLORS = types.MappingProxyType({
    'direct': '#d7eee7', 'control': '#dce9f7', 'candidate': '#fff0ce', 'blank': '#f3f5f8', 'diagonal': '#ccd6e5',
})
_EXTRA_CSS = (
    'body{font-family:system-ui}#matrix th,#matrix td{min-width:130px;white-space:normal}'
    'a:focus{outline:2px solid #7cb7ff}.scroll{overflow:auto}section:target{outline:2px solid #7cb7ff}'
    'aside{border:1px solid #a77d31;padding:8px}.direct{background:#173e35!important;color:#b8ead9}'
    '.control{background:#1c334d!important;color:#c4ddff}.candidate{background:#493c1e!important;color:#ffe3a1}'
    '.diagonal{background:#303a4d!important}.blank{background:#191c24!important}'
    '.key span{display:inline-block;border:1px solid #596474;padding:3px 7px}details{margin:8px 0}summary{cursor:pointer}h3{font-size:1em}'
)


@dataclass(frozen=True)
class DslBox:
    """Position and size of one pinned rectangle in the matrix OpenFlow DSL."""

    x: int
    y: int
    w: int
    h: int
    kind: str


def _dsl_node(key, text, box: DslBox):
    return f'{key} = {json.dumps(text, ensure_ascii=False)} [rect, {_COLORS[box.kind]}, pin: {box.x},{box.y}, width: {box.w}, height: {box.h}]'


def _cell_info(chart, lookup, pair):
    a, b = pair
    item = lookup.get((a['id'], b['id']))
    kind = 'diagonal' if a == b else item['evidence_kind'] if item else 'blank'
    summary_only = item and not item['direct'] and item['control'] and all(x['level'] == 'summary' for x in item['control'])
    scope = 'summary control' if summary_only else kind
    rejected = any(x['from'] == a['id'] and x['to'] == b['id'] for x in chart['rejected_record_matches'])
    label = (a['id'] + ' ' + a['name'] if a == b else item['id'] + ' | ' + item['name'][:70] + ' | ' + scope if item
             else 'Rejected record match' if rejected else 'No exchange recorded')
    content = f'<a href="#{item["id"]}">{html.escape(label)}</a>' if item and a != b else html.escape(label)
    return kind, label, f'<td class="{kind}">{content}</td>'


def matrix_dsl(chart):
    """The OpenFlow DSL of the matrix, and the HTML table rows of the same cells."""
    esc, groups = html.escape, chart['subsystems']
    lookup = {(x['from'], x['to']): x for x in chart['interfaces']}
    key_text = chart['status'].upper() + ', ready false. Row sends → column receives. Green direct, blue control, amber candidate. Evidence in HTML.'
    dsl = ['flowchart right', 'icons: off', 'appearance: paper', _dsl_node('n2key', key_text, DslBox(0, 60, 650, 90, 'blank'))]
    rows = ['<tr><th scope="col">Provider ↓ / consumer →</th>' + ''.join('<th scope="col">' + esc(s['id'] + ' ' + s['name']) + '</th>' for s in groups) + '</tr>']
    dsl.extend(_dsl_node(f'col{c}', s['id'] + ' ' + s['name'], DslBox((c + 1) * 245, 170, 239, 80, 'diagonal')) for c, s in enumerate(groups))
    for r, a in enumerate(groups):
        dsl.append(_dsl_node(f'row{r}', a['id'] + ' ' + a['name'], DslBox(0, 260 + r * 165, 239, 159, 'diagonal')))
        cells = []
        for c, b in enumerate(groups):
            kind, label, td = _cell_info(chart, lookup, (a, b))
            cells.append(td)
            dsl.append(_dsl_node(f'cell{r}x{c}', label, DslBox((c + 1) * 245, 260 + r * 165, 239, 159, kind)))
        rows.append('<tr><th scope="row">' + esc(a['id'] + ' ' + a['name']) + '</th>' + ''.join(cells) + '</tr>')
    return '\n'.join(dsl) + '\n', rows


def _html_text(value):
    return html.escape(', '.join(map(str, value)) if isinstance(value, list) else str(value))


def _html_table(headers, data):
    head = ''.join('<th scope="col">' + html.escape(h) + '</th>' for h in headers)
    body = ''.join('<tr>' + ''.join('<td>' + _html_text(v) + '</td>' for v in row) + '</tr>' for row in data)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _evidence_section(x):
    esc = html.escape
    direct_rows = [[d['id'], d['from_function'], d['to_function'], d['name']] for d in x['direct']]
    control_rows = [[c['level'], c['from_function'], c['to_function'], c['arrow_ids'], c['labels'], c['gate_conditions']] for c in x['control']]
    record_rows = [[r['record'], p['writer'], p['reader'], p['flow_ids'], 'Candidate only'] for r in x['records'] for p in r['evidence']]
    parts = [
        f'<section id="{x["id"]}"><h2>{x["id"]} {esc(x["from"])} → {esc(x["to"])}</h2><p>{esc(x["name"])}</p>',
        '<p>Criticality: ' + esc(x['criticality']) + ' · ' + esc(x['criticality_basis']['status'])
        + '. Candidate-source maximum: ' + esc(str(x['candidate_criticality_max'])) + '.</p>',
    ]
    if direct_rows:
        parts.append(_html_table(['Flow', 'Provider function', 'Consumer function', 'Operand'], direct_rows))
    if control_rows:
        parts.append(_html_table(['Level', 'From', 'To', 'Arrows', 'Labels', 'Conditions'], control_rows))
    if record_rows:
        parts.append(f'<details><summary>Record hypotheses, {len(record_rows)} writer-reader matches</summary>'
                     + _html_table(['Record', 'Writer', 'Reader', 'Flows', 'Status'], record_rows) + '</details>')
    parts.append('</section>')
    return ''.join(parts)


def _paths_section(chart):
    esc = html.escape
    parts = ['<h2 id="paths">System paths and feedback walks</h2><p>Structural walks only. Guard feasibility, AND synchronization and runtime execution remain unproved.</p>']
    for p in chart['system_flows'] + chart['control_loops']:
        w = p['function_walk']
        branches = [[b['arrow'], b['gate'], b['branch'], b['condition']] for b in w.get('branches', [])]
        parts.append(
            '<h3>' + esc(p['id'] + ' ' + p['name']) + '</h3><p>' + esc(' → '.join(p['route'])) + '</p><p>Function-walk check: '
            + esc(w['status']) + '</p><details><summary>Function walk, arrow evidence and branch conditions</summary><p>'
            + esc(' → '.join(w.get('nodes', []))) + '</p>'
            + _html_table(['Arrow', 'Gate', 'Selected branch', 'Condition'], branches)
            + '<p>' + esc(' → '.join(w['arrow_ids'])) + '</p></details>'
        )
    return ''.join(parts)


def _ledgers_and_rejected(chart):
    ledgers = ('<h2 id="ledgers">Source accounting</h2><p>Every source id is listed. Cell placement and unresolved items are explicit below.</p>'
               '<details><summary>Flow ledger</summary>' + _html_table(
                   ['Flow', 'Owner', 'Classification', 'Direct cells', 'Candidate cells', 'Boundary rows'],
                   [[f[k] for k in ['id', 'owner', 'classification', 'direct_cells', 'candidate_cells', 'boundary_rows']] for f in chart['flow_ledger']],
               ) + '</details><details><summary>Arrow ledger</summary>' + _html_table(
                   ['Arrow', 'From', 'To', 'Placement', 'Cells', 'Function pairs'],
                   [[a['id'], a['from'], a['to'], a['placement'], a['cells'], [' → '.join(p) for p in a['path_refs']]] for a in chart['arrow_ledger']],
               ) + '</details>')
    rejected = '<h2 id="rejected">Rejected record matches</h2>' + _html_table(
        ['Record', 'Writer flow', 'Reader flow', 'Reason'],
        [[x[k] for k in ['record', 'writer_flow', 'reader_flow', 'reason']] for x in chart['rejected_record_matches']],
    )
    return ledgers, rejected


def _tables_sections(chart):
    boundary = '<h2 id="boundary">External boundary</h2>' + _html_table(
        ['Id', 'Flow', 'Actor', 'Direction', 'Group / function', 'Owner', 'Criticality', 'Payload'],
        [[e['id'], e['source_flow_id'], e['external_actor'], e['direction'], e['subsystem'] + ' / ' + e['function'],
          e['decomposition_owner'], e['criticality'], json.dumps(e['payload_shape'], ensure_ascii=False)]
         for e in chart['external_interfaces']],
    )
    fan = '<h2>Coupling counts</h2><p>Distinct neighbours. Main counts exclude candidate-only cells. The second view includes them as a sensitivity check.</p>' + _html_table(
        ['Group', 'In', 'Out', 'Hub', 'In with candidates', 'Out with candidates', 'Hub with candidates'],
        [[f[k] for k in ['id', 'in', 'out', 'hub', 'including_candidates_in', 'including_candidates_out', 'including_candidates_hub']]
         for f in chart['fan_counts']],
    )
    ledgers, rejected = _ledgers_and_rejected(chart)
    return fan, boundary, ledgers, rejected


def render(chart, out):
    esc = html.escape
    dsl, rows = matrix_dsl(chart)
    (out / 'n2.ofk').write_text(dsl)
    candidates = sum(i['evidence_kind'] == 'candidate' for i in chart['interfaces'])
    counts = f'{len(chart["subsystems"])} groups · {len(chart["interfaces"])} occupied cells · {candidates} candidate-only cells · {len(chart["external_interfaces"])} external flows'
    issues = '<aside><h2>Open evidence and decisions</h2>' + ''.join('<p>' + esc(x) + '</p>' for x in chart['source_conflicts'] + chart['open_points']) + '</aside>'
    legend = '<p class="key">' + ''.join(f'<span class="{kind}">{label}</span> ' for kind, label in
                                         (('direct', 'Direct flow'), ('control', 'Control, leaf or summary'), ('candidate', 'Unconfirmed record match'))) + '</p>'
    evidence = ''.join(_evidence_section(x) for x in chart['interfaces'])
    paths = _paths_section(chart)
    fan, boundary, ledgers, rejected = _tables_sections(chart)
    css = (SCHEMA.parent / 'report.css').read_text() + _EXTRA_CSS
    nav = '<p><a href="#paths">Paths</a> · <a href="#boundary">External boundary</a> · <a href="#ledgers">Ledgers</a> · <a href="#rejected">Rejected matches</a> · <a href="n2-chart-v1.json">Full JSON</a></p>'
    page = (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>N² {esc(chart["project_name"])}</title><style>{css}</style><h1>N² {esc(chart["project_name"])}</h1>'
            f'<p><strong>{esc(chart["status"])} · ready: false</strong></p><p>{counts}</p>'
            f'<p>Row sends → column receives. Functional groups, not deployment units.</p>{legend}{issues}{nav}'
            f'<div class="scroll"><table id="matrix">{"".join(rows)}</table></div>{paths}{fan}{evidence}{boundary}{ledgers}{rejected}</html>')
    (out / 'n2.html').write_text(page)


def matrix_problems(scene, n):
    """What is wrong with the first page as an n by n matrix: a missing or stray header or cell, or a cell off its row or column."""
    at = {x['id']: x['transform']['translation'] for x in scene['pages'][0]['nodes']}
    heads = [f'{kind}{i}' for kind in ('row', 'col') for i in range(n)]
    cells = [f'cell{r}x{c}' for r in range(n) for c in range(n)]
    problems = [f'{x} is missing' for x in heads + cells if x not in at]
    problems += [f'{x} is not part of a {n} by {n} matrix' for x in at if x.startswith('cell') and x not in cells]
    for r in range(n):
        for c in range(n):
            cell, row, col = at.get(f'cell{r}x{c}'), at.get(f'row{r}'), at.get(f'col{c}')
            if cell and row and col and (cell['x'] != col['x'] or cell['y'] != row['y']):
                problems.append(f'cell{r}x{c} is not at the position of row {r} and column {c}')
    return problems
