"""HTML, checklist, Excel workbook, and OpenFlowKit frame renderers for prd:fmea."""
import collections
from dataclasses import dataclass
import html
import json
import math
import types
import warnings

from fmea_model import LIMITS, SKILL, SOURCES, band, in_range

STOPLIGHT = types.MappingProxyType({
    'HIGH': '#FF0000', 'MEDIUM HIGH': '#FFC000', 'MEDIUM': '#FFFF00', 'MEDIUM LOW': '#92D050', 'LOW': '#00B050',
})
HEADERS = (
    'ID', 'Subsystem', 'What fails', 'Effect', 'Cause', 'Severity', 'Likelihood',
    'RPN, severity times likelihood', 'Risk band', 'Planned fix', 'Severity after the fix',
    'Likelihood after the fix', 'RPN after the fix', 'Risk band after the fix', 'Fix effort', 'How to find it',
)
FRAME_COLOURS = types.MappingProxyType({
    'HIGH': '#f8d9d5', 'MEDIUM HIGH': '#ffedc9', 'MEDIUM': '#dcebf5', 'MEDIUM LOW': '#e2efdf', 'LOW': '#e2efdf',
})
WRAP_COLS = frozenset({2, 3, 4, 5, 11, 12, 17})
NUM_COLS = frozenset({6, 7, 8, 10, 13, 14, 15})
FRAME_HEADERS = ('Failure and score', 'Cause', 'Effect', 'How to detect it', 'Proposed mitigation')


@dataclass(frozen=True)
class BuildBundle:
    spec: dict
    model: object
    register: dict
    evidence: dict


def _sheet_line(reg, row, bundle):
    source = bundle.evidence[reg['id']]['source']
    adjusted = None
    if in_range(row.get('adjusted_severity'), 1, LIMITS['severity']) and in_range(row.get('adjusted_likelihood'), 1, LIMITS['likelihood']):
        rpn = row['adjusted_severity'] * row['adjusted_likelihood']
        adjusted = (row['adjusted_severity'], row['adjusted_likelihood'], rpn, band(bundle.model.scales, rpn))
    group = source.get('group', '')
    return {
        'id': reg['id'], 'group': group, 'subsystem': f'{group} {bundle.model.groups.get(group, "")}'.strip(),
        'target': row['target']['ref'], 'kind': row['target']['kind'], 'mode': reg['failure_mode'],
        'effects': (row['local_effect'] + ' ' + reg['potential_effect']).strip(), 'cause': reg['potential_cause'],
        's': reg['severity'], 'l': reg['likelihood'], 'd': reg['detectability'], 'rpn': reg['rpn'], 'band': reg['criticality_category'],
        'cause_source': row.get('cause_source') or '', 'action': ' '.join(m['summary'] for m in reg['candidate_mitigation']),
        'adjusted': adjusted, 'effort': row.get('corrective_action_effort', ''),
        'troubleshooting': row.get('troubleshooting') or row['detection_method'], 'source': source['text'], 'row': row,
    }


def sheet_rows(bundle):
    """One line per rated row in the FMEA sheet's columns, grouped by subsystem and ranked by RPN inside each."""
    spec_rows, order = {r['id']: r for r in bundle.spec['rows']}, list(bundle.model.groups)
    lines = [_sheet_line(reg, spec_rows[reg['id']], bundle) for reg in bundle.register['failure_modes']]
    lines.sort(key=lambda x: (order.index(x['group']) if x['group'] in order else 99, -x['rpn'], x['id']))
    return lines


def _stoplight_table(lines, model, title_adj):
    title, use_adjusted = title_adj
    counts = collections.Counter((x['adjusted'][0], x['adjusted'][1]) if use_adjusted and x['adjusted'] else (x['s'], x['l']) for x in lines)
    cells = ''.join(
        '<tr><th>' + str(lk) + '</th>' + ''.join(
            f'<td style="background:{STOPLIGHT[band(model.scales, sv * lk)]}">{"<b>" + str(counts[(sv, lk)]) + "</b>" if counts[(sv, lk)] else 0}</td>'
            for sv in range(1, 5)
        ) + '</tr>'
        for lk in range(5, 0, -1)
    )
    return f'<table class="stoplight"><caption><b>Likelihood</b> <i>{html.escape(title)}</i></caption>{cells}<tr><th></th><th>1</th><th>2</th><th>3</th><th>4</th></tr><tr><th></th><th colspan="4">Severity</th></tr></table>'


def _row_html(x, previous):
    e, row = html.escape, x['row']
    owner = f'<p><b>Owner, {e(row["owner_review"].get("date", ""))}.</b> “{e(row["owner_review"]["words"])}”</p>' if row.get('owner_review') else ''
    history = ''.join(f'<li>{e(h["date"])} {e(h["kind"])}: {e(h["field"])} {e(json.dumps(h["before"], ensure_ascii=False))} → {e(json.dumps(h["after"], ensure_ascii=False))}. {e(h.get("note", ""))}</li>' for h in row.get('history', []))
    why = f'<details><summary>Source and basis</summary><p><b>Comes from.</b> {e(x["source"])}</p><p><b>Severity {x["s"]}.</b> {e(row.get("severity_basis", ""))}</p><p><b>Likelihood {x["l"]}.</b> {e(row.get("likelihood_basis", ""))}</p><p><b>Detectability {x["d"]}.</b> {e(row.get("detectability_basis", ""))}</p><p><b>After the corrective action.</b> {e(row.get("adjusted_basis", ""))}</p>{owner}{"<ul>" + history + "</ul>" if history else ""}</details>'
    adj = x['adjusted']
    adjusted = f'<td class="n">{adj[0]}</td><td class="n">{adj[1]}</td><td class="n">{adj[2]}</td><td class="band" style="background:{STOPLIGHT[adj[3]]}">{adj[3]}</td>' if adj else '<td></td><td></td><td></td><td></td>'
    subsystem = f'<td class="sub"><b>{e(x["subsystem"])}</b></td>' if x['group'] != previous else '<td class="sub"></td>'
    source_tag = ('<br><span class=tag>' + e(x['cause_source']) + ' · ' + SOURCES[x['cause_source']] + '</span>') if x['cause_source'] in SOURCES else ''
    return (
        f'<tr id="{x["id"]}" data-group="{e(x["group"])}" data-kind="{x["kind"]}" data-band="{x["band"]}" data-source="{e(x["cause_source"])}">'
        f'<td><b>{x["id"]}</b><br><small>{e(x["target"])}</small></td>{subsystem}<td>{e(x["mode"])}{why}</td><td>{e(x["effects"])}</td>'
        f'<td>{e(x["cause"])}{source_tag}</td><td class="n">{x["s"]}</td><td class="n">{x["l"]}</td><td class="n">{x["rpn"]}</td>'
        f'<td class="band" style="background:{STOPLIGHT[x["band"]]}">{x["band"]}</td><td>{e(x["action"])}</td>{adjusted}'
        f'<td>{e(str(x["effort"] or ""))}</td><td>{e(x["troubleshooting"])} <small>[detectability: {x["d"]}]</small></td></tr>'
    )


def _options(values):
    return ''.join(f'<option value="{html.escape(v)}">{html.escape(t)}</option>' for v, t in values)


def _page_sections(bundle, lines, report):
    body, previous = [], None
    for item in lines:
        body.append(_row_html(item, previous))
        previous = item['group']
    checks = ''.join(f'<tr><td>{c["id"]}</td><td>{html.escape(c["check"])}</td><td>{c["status"]}</td><td>{html.escape(" ".join(c["problems"][:6]))}</td></tr>' for c in report['checks'])
    quiet_items = ''.join(f'<li>{html.escape(q.get("kind"))} {html.escape(q.get("ref"))} {html.escape(q.get("exchange") or "")}: “{html.escape(q["baseline_sentence"])}”</li>' for q in report.get('no_credible_failure', []))
    quiet = f'<h2>Targets with no credible failure</h2><p>Each rests on a sentence of the baseline. The owner reads them.</p><ul>{quiet_items}</ul>' if quiet_items else ''
    after = _stoplight_table(lines, bundle.model, ('After the planned fixes', True)) if any(x['adjusted'] for x in lines) else '<p class="note">No row has adjusted ratings yet. The second risk grid appears once the planned fixes are rated.</p>'
    return ''.join(body), checks, quiet, after


PAGE_CSS_EXTRA = (
    '\ntable.fmea th{background:#d9d9d9;color:#111;vertical-align:top;text-align:left} table.fmea td{vertical-align:top} td.n{text-align:center;font-weight:600}\n'
    'td.band{color:#111;font-weight:700;text-align:center} td.sub{white-space:nowrap} th.block{background:#bfbfbf;color:#111;text-align:center}\n'
    'table.stoplight{width:auto;display:inline-table;margin-right:40px} table.stoplight td{color:#111;text-align:center;min-width:64px} table.stoplight th{background:none;color:#e4e6eb;border:none} table.stoplight caption{text-align:left;padding-bottom:4px}\n'
    'span.tag{display:inline-block;margin-top:6px;padding:1px 6px;border:1px solid #4a5263;border-radius:3px;font-size:12px;color:#aab2c0} small,.note{color:#aab2c0} details{margin-top:6px} select,input{background:#1d212b;color:#e4e6eb;border:1px solid #4a5263;padding:4px}'
)
PAGE_SCRIPT = (
    '<script>const rows=[...document.querySelectorAll(\'#rows tr\')],f=[\'group\',\'band\',\'source\',\'search\'].map(i=>document.getElementById(i));\n'
    'function go(){const [g,b,c,q]=f.map(x=>x.value.toLowerCase());let n=0;for(const r of rows){r.hidden=!!((g&&r.dataset.group.toLowerCase()!==g)||(b&&r.dataset.band.toLowerCase()!==b)||(c&&r.dataset.source.toLowerCase()!==c)||(q&&!r.textContent.toLowerCase().includes(q)));if(!r.hidden)n++}document.getElementById(\'count\').textContent=n+\' of \'+rows.length+\' failure modes\'}\n'
    'f.forEach(x=>x.addEventListener(\'input\',go));go();</script></html>'
)


def _page_filters(model):
    return (
        f'<p><label>Subsystem <select id="group"><option value="">All</option>{_options((g, g + " " + n) for g, n in model.groups.items())}</select></label>\n'
        f'<label>Criticality <select id="band"><option value="">All</option>{_options((k, k) for k in STOPLIGHT)}</select></label>\n'
        f'<label>Cause source <select id="source"><option value="">All</option>{_options((k, k + " · " + v) for k, v in SOURCES.items())}</select></label>\n'
        f'<label>Search <input id="search" type="search"></label> <span id="count"></span></p>'
    )


def render_page(bundle, report, xlsx_mode='with_xlsx'):
    """The FMEA sheet as a page: the same columns, the risk grid, and each row's source behind its failure mode."""
    e, css = html.escape, (SKILL / 'references' / 'report.css').read_text(encoding='utf-8')
    lines = sheet_rows(bundle)
    body, checks, quiet, after = _page_sections(bundle, lines, report)
    head = ''.join(f'<th>{e(h)}</th>' for h in HEADERS)
    source_counts = ' · '.join(f'<b>{n}</b> {k} ({SOURCES[k]})' for k, n in collections.Counter(x['cause_source'] for x in lines if x['cause_source'] in SOURCES).most_common())
    xlsx_note = ' The same table is in fmea.xlsx, on the workbook template.' if xlsx_mode == 'with_xlsx' else ''
    spec, model, register = bundle.spec, bundle.model, bundle.register
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(spec["system_name"])} FMEA</title><style>{css}{PAGE_CSS_EXTRA}</style>\n'
        f'<h1>{e(spec["system_name"])} FMEA</h1>\n'
        f'<p><b>{len(lines)} failure modes.</b> RPN = severity × occurrence likelihood. Colours follow the risk grid. Scores are judgment, not measurement.</p>\n'
        f'<p><b>Rated for.</b> {e(spec.get("baseline", ""))}</p>\n'
        f'<div>{_stoplight_table(lines, model, ("Before any fix", False))}{after}</div>\n{_page_filters(model)}\n<p>{source_counts}</p>\n'
        f'<table class="fmea"><thead><tr><th class="block" colspan="9">Failure mode and current risk</th><th class="block" colspan="6">Corrective action and adjusted risk</th><th class="block"></th></tr><tr>{head}</tr></thead><tbody id="rows">{body}</tbody></table>\n'
        f'{quiet}<h2>Checks, verdict {report["verdict"]}</h2><table><thead><tr><th>Id</th><th>Check</th><th>Status</th><th>Problems</th></tr></thead><tbody>{checks}</tbody></table>\n'
        f'<p class="note">Built {register["produced_at"]} from {e(spec["inputs"]["n2"])} and {e(spec["inputs"]["ffbd"])}.{xlsx_note}</p>\n{PAGE_SCRIPT}'
    )


def render_checklist(spec, model, evidence):
    """Causes that are our own code. They leave the FMEA and become things the code must do, each with its test."""
    e, css, order = html.escape, (SKILL / 'references' / 'report.css').read_text(encoding='utf-8'), list(model.groups)
    items = sorted(
        (r for r in spec['rows'] if r.get('status') == 'checklist'),
        key=lambda r: (order.index(evidence[r['id']]['source'].get('group')) if evidence[r['id']]['source'].get('group') in order else 99, -(r.get('severity') or 0), r['id']),
    )
    body, previous = [], None
    for row in items:
        group = evidence[row['id']]['source'].get('group', '')
        name = f'<td><b>{e(group)} {e(model.groups.get(group, ""))}</b></td>' if group != previous else '<td></td>'
        previous = group
        must = ' '.join(m['summary'] for m in row.get('candidate_mitigation', []))
        body.append(f'<tr><td><b>{row["id"]}</b><br><small>{e(row["target"]["ref"])}</small></td>{name}<td>{e(must)}</td><td>{e(row.get("detection_method", ""))}</td><td>{e(row["failure_mode"])} <small>{e(row["potential_cause"])}</small></td><td style="text-align:center">{row.get("severity") or ""}</td><td>{e(str(row.get("corrective_action_effort") or ""))}</td></tr>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>{e(spec['system_name'])} build checklist</title><style>{css} small{{color:#aab2c0;display:block;margin-top:4px}} td{{vertical-align:top}}</style>
<h1>{e(spec['system_name'])} build checklist</h1>
<p><b>{len(items)} items.</b> Each one came off the FMEA because its cause is our own code or the product alone can prevent it. The code must do the thing in column three, and the test in column four proves it. Severity is the harm if the code gets it wrong.</p>
<table><thead><tr><th>Item</th><th>Subsystem</th><th>The code must</th><th>Test that proves it</th><th>Failure it prevents</th><th>Severity if wrong</th><th>Effort</th></tr></thead><tbody>{''.join(body)}</tbody></table></html>"""


def _xlsx_row_values(r, x, previous):
    adj = x['adjusted']
    return {
        1: x['id'], 2: x['subsystem'] if x['group'] != previous else None, 3: x['mode'], 4: x['effects'],
        5: x['cause'] + (f' [{x["cause_source"]}]' if x['cause_source'] else ''), 6: x['s'], 7: x['l'],
        8: f'=IF(COUNT(F{r}:G{r})=2,F{r}*G{r},"")', 9: x['band'], 10: x['d'], 11: x['troubleshooting'], 12: x['action'],
        13: adj[0] if adj else None, 14: adj[1] if adj else None,
        15: f'=IF(COUNT(M{r}:N{r})=2,M{r}*N{r},"")' if adj else None, 16: adj[3] if adj else None, 17: x['effort'] or None,
    }


def _write_xlsx_row(sheet, row_info, openpyxl):
    r, x, previous = row_info
    body_font = openpyxl.styles.Font(name='Calibri', size=11, color='FF111827')
    for column, value in _xlsx_row_values(r, x, previous).items():
        cell = sheet.cell(row=r, column=column, value=value)
        cell.font = body_font
        if column in NUM_COLS:
            cell.number_format = '0'
            cell.alignment = openpyxl.styles.Alignment(horizontal='center', vertical='top')
        elif column in WRAP_COLS:
            cell.alignment = openpyxl.styles.Alignment(horizontal='left', vertical='top', wrap_text=True)
        else:
            cell.alignment = openpyxl.styles.Alignment(horizontal='center', vertical='top')
    adj = x['adjusted']
    for column, name in ((9, x['band']), (16, adj[3] if adj else None)):
        if name:
            sheet.cell(row=r, column=column).fill = openpyxl.styles.PatternFill('solid', fgColor='FF' + STOPLIGHT[name][1:])


def render_xlsx(bundle, path, template):
    """Fill the clean-room workbook template (columns A:Q). Returns False when openpyxl or template is missing."""
    try:
        import openpyxl
    except ImportError:
        return False
    if not template.exists():
        return False
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        book = openpyxl.load_workbook(template)
    if 'Sample' in book.sheetnames:
        del book['Sample']
    sheet, previous = book['Template'], None
    for r, x in enumerate(sheet_rows(bundle), 2):
        _write_xlsx_row(sheet, (r, x, previous), openpyxl)
        previous = x['group']
    book.properties.creator = ''
    book.properties.lastModifiedBy = ''
    book.save(path)
    return True


def _frame_dsl(gid_name, subset, spec_rows):
    gid, name = gid_name
    lines = ['flowchart right', f'title: FMEA | {gid} {name} | {len(subset)} rows', 'icons: off', 'appearance: paper']
    for col, title in enumerate(FRAME_HEADERS):
        lines.append(f'h{col} = {json.dumps(title, ensure_ascii=False)} [rect, #d7e0eb, pin: {col * 370 + 16},60, width: 350, height: 65]')
    y = 85
    for idx, reg in enumerate(sorted(subset, key=lambda r: -r['rpn'])):
        row = spec_rows[reg['id']]
        cells = (
            f'{reg["id"]} | {row["target"]["ref"]} | S{reg["severity"]} L{reg["likelihood"]} D{reg["detectability"]} RPN{reg["rpn"]} {reg["criticality_category"]} | {reg["failure_mode"]}',
            reg['potential_cause'], row['local_effect'] + ' ' + reg['potential_effect'], row['detection_method'],
            ' '.join(m['summary'] for m in reg['candidate_mitigation']) or 'None proposed.',
        )
        height = max(210, max(math.ceil(len(v) / 32) * 23 + 48 for v in cells))
        for col, value in enumerate(cells):
            colour = FRAME_COLOURS.get(reg['criticality_category']) if col == 0 else '#f3f5f8'
            lines.append(f'r{idx}c{col} = {json.dumps(value, ensure_ascii=False)} [rect, {colour}, pin: {col * 370 + 16},{y + 60}, width: 350, height: {height}]')
        y += height + 18
    return {'title': gid, 'dsl': '\n'.join(lines), 'height': y + 70}


def render_frames(bundle):
    """One OpenFlowKit frame per group plus loops, pinned cells, one row of five cells per failure mode."""
    spec_rows = {r['id']: r for r in bundle.spec['rows']}
    frames = []
    for gid, name in list(bundle.model.groups.items()) + [('loops', 'Feedback loops')]:
        subset = [
            r for r in bundle.register['failure_modes']
            if (spec_rows[r['id']]['target']['kind'] == 'loop') == (gid == 'loops')
            and (gid == 'loops' or bundle.evidence[r['id']]['source'].get('group') == gid)
        ]
        frames.append(_frame_dsl((gid, name), subset, spec_rows))
    stride = max(f['height'] for f in frames) + 400
    for idx, frame in enumerate(frames):
        frame['at'] = {'x': (idx % 3) * 2000, 'y': (idx // 3) * stride}
    return frames
