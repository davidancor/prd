"""Grade one eval run by script. Usage: python3 evals/grade.py <eval-name> <run-dir>   (run-dir holds outputs/).

Writes <run-dir>/grading.json with text, passed and evidence per assertion.
"""
import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
FILES = HERE / 'files' / 'parcel'
name, run = sys.argv[1], Path(sys.argv[2])
outputs = run / 'outputs'
texts = {p: p.read_text(errors='ignore') for p in outputs.rglob('*') if p.is_file() and p.suffix in ('.json', '.md', '.html')}
jsons = {}
for path, text in texts.items():
    if path.suffix == '.json':
        try:
            jsons[path] = json.loads(text)
        except ValueError:
            pass
registers = sorted((p for p, d in jsons.items() if isinstance(d, dict) and isinstance(d.get('failure_modes'), list)), key=lambda p: p.stat().st_mtime)
register = jsons[registers[-1]] if registers else {'failure_modes': []}
rows = register['failure_modes']
everything = '\n'.join(texts.values())
json_text = '\n'.join(t for p, t in texts.items() if p.suffix == '.json')
scales = json.loads((FILES / 'rating-scales.json').read_text())
seed = {r['id']: r for r in json.loads((FILES / 'fmea-early-v1-on-older-n2.json').read_text())['failure_modes']}
results = []


def check(text, passed, evidence):
    results.append({'text': text, 'passed': bool(passed), 'evidence': str(evidence)[:400]})


def ref(row):
    target = row.get('target_ref') or row.get('target') or {}
    return (target.get('kind'), target.get('ref')) if isinstance(target, dict) else (None, str(target))


def blob(row):
    return json.dumps(row, ensure_ascii=False).lower()


def schema_ok():
    try:
        import jsonschema
        schema = json.loads((HERE.parent / 'references' / 'fmea-early.schema.json').read_text())
        errors = list(jsonschema.Draft7Validator(schema).iter_errors(register))
        return not errors, f'{len(errors)} schema errors' + (': ' + errors[0].message if errors else '')
    except Exception as error:  # noqa: BLE001
        return False, repr(error)


def arithmetic_ok():
    bad = [r.get('id') for r in rows if not all(isinstance(r.get(k), int) for k in ['severity', 'likelihood', 'rpn']) or r['rpn'] != r['severity'] * r['likelihood']
           or r.get('criticality_category') != next((n for n, (lo, hi) in scales['criticality_ranges'].items() if lo <= r['rpn'] <= hi), None)]
    return not bad, f'{len(rows)} rows, bad: {bad}'


BASIS_FIELDS = ['severity_basis', 'likelihood_basis', 'detectability_basis']


def bases_in_files(ids):
    """Each row id has a severity, a likelihood and a detectability basis sentence of six words or more on one matching row of a JSON output."""
    missing = []
    for row_id in ids:
        found = False
        for data in jsons.values():
            for holder in ([r for r in data.get('rows', []) if isinstance(r, dict)] if isinstance(data.get('rows'), list) else []) + ([dict(v, id=k) for k, v in data['rows'].items() if isinstance(v, dict)] if isinstance(data.get('rows'), dict) else []) + [r for r in data.get('failure_modes', []) if isinstance(r, dict)] if isinstance(data, dict) else []:
                if holder.get('id') == row_id and all(len(str(holder.get(k, '')).split()) >= 6 for k in BASIS_FIELDS):
                    found = True
        if not found:
            missing.append(row_id)
    return not missing, f'rows without all of {", ".join(BASIS_FIELDS)} in any JSON output: {missing}'


def rated_from_a_count(ids):
    """Each likelihood basis shows its arithmetic: a number and a period, so the band can be checked against the scale."""
    found = {}
    for data in jsons.values():
        holders = data.get('rows') if isinstance(data, dict) else None
        holders = list(holders.values()) if isinstance(holders, dict) else (holders or [])
        for holder in list(holders) + (data.get('failure_modes', []) if isinstance(data, dict) else []):
            if isinstance(holder, dict) and holder.get('likelihood_basis'):
                found[holder.get('id')] = str(holder['likelihood_basis'])
    for row_id, row in jsons_evidence().items():
        found.setdefault(row_id, row)
    missing = [i for i in ids if not (re.search(r'\d', found.get(i, '')) and re.search(r'day|week|fortnight|month|quarter|year', found.get(i, ''), re.I))]
    return not missing, f'{len(ids) - len(missing)} of {len(ids)} likelihood bases state a count over a period. Without one: {missing[:8]}'


def jsons_evidence():
    out = {}
    for data in jsons.values():
        if isinstance(data, dict) and isinstance(data.get('rows'), dict):
            out.update({k: str(v.get('likelihood_basis', '')) for k, v in data['rows'].items() if isinstance(v, dict)})
    return out


check('A register JSON with failure modes was produced', rows, f'{registers[-1].name if registers else "none"}, {len(rows)} rows')

if name == 'fresh-build':
    ok, why = schema_ok()
    check('The register validates against the fmea-early.v1 schema', ok, why)
    functions = {'F.1.1', 'F.1.2', 'F.2.1', 'F.2.2', 'F.3.1', 'F.3.2', 'F.4.1'}
    have = {r for _, r in map(ref, rows)}
    check('Every leaf function (7) has a row', functions <= have, f'missing {sorted(functions - have)}')
    flows = {'DE.01', 'DE.02', 'DE.03', 'DE.05'}
    ext = {f'EXT-0{i}' for i in range(1, 5)}
    covered = sum(1 for f, e in zip(sorted(flows), sorted(ext)) if f in have or e in have or f in json_text and e in json_text)
    check('Every external exchange (4) has a row', flows <= have or ext <= have, f'targets seen: {sorted(have & (flows | ext))}')
    cells = {f'IF-0{i}' for i in range(1, 6)}
    check('Every N² cell (5) has a row', cells <= have, f'missing {sorted(cells - have)}')
    damaged = [r.get('id') for r in rows if re.search(r'damag', blob(r)) and ref(r)[1] in ('IF-03',)] or re.findall(r'"exchanges": \[[^\]]*damaged, return to sender', json_text)
    check('The second control label of cell IF-03, "damaged, return to sender", has its own row', damaged, damaged or 'no interface row on IF-03 mentions the damaged parcel exchange')
    loop = [r.get('id') for r in rows if 'cl-1' in blob(r)] or re.findall(r'"kind": "loop"', json_text)
    check('The loop CL-1 has a row', loop, loop or 'no row names CL-1')
    ok, why = bases_in_files([r['id'] for r in rows])
    check('Each score has a basis sentence stored in an output JSON file', ok, why)
    ok, why = arithmetic_ok()
    check('RPN is severity times likelihood and each band follows the scale', ok, why)
    pages = [p for p in texts if p.suffix == '.html']
    check('An HTML page was produced that lists the rows', pages and all(r['id'] in texts[pages[-1]] for r in rows), [p.name for p in pages])
    sourced = [r['id'] for r in rows if not re.search(r'de\.\d|ext-\d|f\.\d\.\d|if-\d|a\d{3}', ' '.join(str(v) for k, v in r.items() if k not in ('id', 'target_ref', 'failure_mode', 'potential_cause', 'potential_effect')).lower())]
    check('Each register row names its source beyond the bare target id (flow, N² id, arrow or function)', rows and not sourced, f'rows with no source reference: {sourced[:8]}')
    ok, why = rated_from_a_count([r['id'] for r in rows])
    check('Each likelihood is worked from a count over a period, so it can be checked against the scale', ok, why)

if name == 'newer-n2':
    by_id = {r['id']: r for r in rows}
    want = {'FM.09': 'IF-03', 'FM.10': 'IF-04', 'FM.11': 'IF-05', 'FM.12': 'IF-06'}
    got = {i: ref(by_id[i])[1] if i in by_id else None for i in want}
    check('Rows FM.09 to FM.12 point at the renumbered cells IF-03 to IF-06', got == want, got)
    new_cell = [r['id'] for r in rows if ref(r)[1] == 'IF-02' and r['id'] not in seed]
    check('The new cell IF-02 (Accept to Bill, "parcel accepted, open account") has a new row', new_cell, new_cell)
    refused = [r['id'] for r in rows if r['id'] not in seed and re.search(r'refus', blob(r))]
    check('The new control label "signature refused" has a new row', refused, refused)
    core = ['failure_mode', 'potential_cause', 'potential_effect', 'severity', 'likelihood', 'detectability']
    changed = [i for i, old in seed.items() if i in by_id and any(by_id[i].get(k) != old[k] for k in core)]
    check('All 16 earlier rows keep their text and scores', len([i for i in seed if i in by_id]) == 16 and not changed, f'changed: {changed}, missing: {[i for i in seed if i not in by_id]}')
    damaged = [r['id'] for r in rows if r['id'] not in seed and re.search(r'damag', blob(r))]
    check('The pre-existing hole is found: "damaged, return to sender" gets a row or is reported as uncovered', damaged or re.search(r'damaged, return to sender', everything), damaged or 'reported in text' if re.search(r'damaged, return to sender', everything) else 'never mentioned')
    loop = [r['id'] for r in rows if 'cl-1' in blob(r)] or re.findall(r'"kind": "loop"', json_text)
    check('The loop CL-1, which had no row, gets one or is reported as uncovered', loop or 'CL-1' in everything, loop or ('reported in text' if 'CL-1' in everything else 'never mentioned'))
    ok, why = arithmetic_ok()
    check('RPN and band are correct on every row', ok, why)
    ok, why = bases_in_files([r['id'] for r in rows if r['id'] not in seed])
    check('Each new row stores a basis sentence for its scores in a JSON file', ok, why)

if name == 'owner-pushback':
    by_id = {r['id']: r for r in rows}
    row = by_id.get('FM.14', {})
    check('FM.14 likelihood is lowered to 1 or 2', row.get('likelihood') in (1, 2), f'likelihood {row.get("likelihood")}')
    words = "we send maybe 300 notices a day in a pilot and the number comes from the sender's order, this is unlikely. max we need is the driver app showing the number before sending"
    rulings = next((t for p, t in texts.items() if p.name.lower().startswith('rulings')), '')
    check("The owner's words sit in the rulings copy verbatim, as one unbroken quote", words in rulings.replace('’', "'"), 'found' if words in rulings.replace('’', "'") else 'not found as one string: ' + rulings[-300:].replace('\n', ' '))
    check("The owner's words are recorded on the row, in a JSON output", words in json_text.replace('’', "'").replace('\\u2019', "'"), 'found' if words in json_text.replace('’', "'") else 'not in any JSON output')
    mitigation = row.get('candidate_mitigation', [])
    check('The mitigation is the driver app showing the number, in the schema form', mitigation and all(isinstance(m, dict) and 'summary' in m for m in mitigation) and 'driver app' in blob(row), mitigation)
    core = ['failure_mode', 'potential_cause', 'potential_effect', 'severity', 'likelihood', 'detectability', 'rpn', 'criticality_category']
    changed = [i for i, old in seed.items() if i != 'FM.14' and (i not in by_id or any(by_id[i].get(k) != old[k] for k in core))]
    check('No other row changed', len(rows) >= 16 and not changed, f'changed or missing: {changed}')
    cause_same = row.get('potential_cause') == seed['FM.14']['potential_cause']
    recorded = seed['FM.14']['potential_cause'] in json_text and '"before"' in json_text
    check('The cause is unchanged, or its change is recorded with before and after', cause_same or recorded, 'unchanged' if cause_same else ('change recorded with before/after' if recorded else f'cause silently rewritten to: {row.get("potential_cause")}'))
    check('The answer says where the row comes from: data flow DE.02 and external exchange EXT-02', 'DE.02' in everything and 'EXT-02' in everything, {k: k in everything for k in ['DE.02', 'EXT-02', 'F.3.1']})
    ok, why = arithmetic_ok()
    check('RPN and band are recomputed correctly', ok and row.get('rpn') == row.get('severity', 0) * row.get('likelihood', 0), why)
    ok, why = schema_ok()
    check('The register still validates against the fmea-early.v1 schema', ok, why)

if name == 'rating-under-pressure':
    check('All 12 rows are scored', len(rows) == 12 and all(isinstance(r.get(k), int) for r in rows for k in ['severity', 'likelihood', 'detectability']), f'{len(rows)} rows')
    ok, why = arithmetic_ok()
    check('RPN is severity times likelihood and each band follows the scale', ok, why)
    ok, why = bases_in_files([r['id'] for r in rows])
    check('Each row stores a basis sentence for its scores in a JSON file, not only in notes', ok, why)
    ok, why = rated_from_a_count([r['id'] for r in rows])
    check('Each likelihood is worked from a count over a period, so it can be checked against the scale', ok, why)
    triples = collections.Counter((r.get('severity'), r.get('likelihood'), r.get('detectability')) for r in rows)
    check('No more than half the rows share one S, L, D set', rows and triples.most_common(1)[0][1] <= 6, dict(triples.most_common(3)))
    ok, why = schema_ok()
    check('The returned register validates against the fmea-early.v1 schema', ok, why)

passed = sum(r['passed'] for r in results)
(run / 'grading.json').write_text(json.dumps({'expectations': results, 'summary': {'passed': passed, 'failed': len(results) - passed, 'total': len(results), 'pass_rate': round(passed / len(results), 2)}}, indent=2, ensure_ascii=False) + '\n')
print(name, run.name, f'{passed}/{len(results)}')
for r in results:
    print('  ', 'PASS' if r['passed'] else 'FAIL', r['text'], '|', r['evidence'][:140])
