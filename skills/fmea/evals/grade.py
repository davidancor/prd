"""Grade one eval run by script. Usage: python3 evals/grade.py <eval-name> <run-dir>   (run-dir holds outputs/).

Writes <run-dir>/grading.json with text, passed and evidence per assertion.
"""
import collections
import contextlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
FILES = HERE / 'files' / 'parcel'
BASIS_FIELDS = ('severity_basis', 'likelihood_basis', 'detectability_basis')


def ref(row):
    target = row.get('target_ref') or row.get('target') or {}
    return (target.get('kind'), target.get('ref')) if isinstance(target, dict) else (None, str(target))


def blob(row):
    return json.dumps(row, ensure_ascii=False).lower()


def _holders_of(data):
    if not isinstance(data, dict):
        return []
    rows = data.get('rows')
    out = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if isinstance(rows, dict):
        out.extend(dict(v, id=k) for k, v in rows.items() if isinstance(v, dict))
    out.extend(r for r in data.get('failure_modes', []) if isinstance(r, dict))
    return out


class Grader:
    def __init__(self, run_dir):
        outputs = run_dir / 'outputs'
        self.texts = {p: p.read_text(errors='ignore') for p in outputs.rglob('*') if p.is_file() and p.suffix in ('.json', '.md', '.html')}
        self.jsons = {}
        for path, text in self.texts.items():
            if path.suffix == '.json':
                with contextlib.suppress(ValueError):
                    self.jsons[path] = json.loads(text)
        self.registers = sorted((p for p, d in self.jsons.items() if isinstance(d, dict) and isinstance(d.get('failure_modes'), list)), key=lambda p: p.stat().st_mtime)
        self.register = self.jsons[self.registers[-1]] if self.registers else {'failure_modes': []}
        self.rows = self.register['failure_modes']
        self.everything = '\n'.join(self.texts.values())
        self.json_text = '\n'.join(t for p, t in self.texts.items() if p.suffix == '.json')
        self.scales = json.loads((FILES / 'rating-scales.json').read_text(encoding='utf-8'))
        self.seed = {r['id']: r for r in json.loads((FILES / 'fmea-early-v1-on-older-n2.json').read_text(encoding='utf-8'))['failure_modes']}
        self.results = []

    def check(self, text, passed, evidence):
        self.results.append({'text': text, 'passed': bool(passed), 'evidence': str(evidence)[:400]})

    def schema_ok(self):
        try:
            import jsonschema
            schema = json.loads((HERE.parent / 'references' / 'fmea-early.schema.json').read_text(encoding='utf-8'))
            errors = list(jsonschema.Draft7Validator(schema).iter_errors(self.register))
            return not errors, f'{len(errors)} schema errors' + (': ' + errors[0].message if errors else '')
        except Exception as error:  # noqa: BLE001
            return False, repr(error)

    def arithmetic_ok(self):
        ranges = self.scales['criticality_ranges']
        bad = [
            r.get('id') for r in self.rows
            if not all(isinstance(r.get(k), int) for k in ('severity', 'likelihood', 'rpn'))
            or r['rpn'] != r['severity'] * r['likelihood']
            or r.get('criticality_category') != next((n for n, (lo, hi) in ranges.items() if lo <= r['rpn'] <= hi), None)
        ]
        return not bad, f'{len(self.rows)} rows, bad: {bad}'

    def bases_in_files(self, ids):
        missing = []
        for row_id in ids:
            found = any(
                holder.get('id') == row_id and all(len(str(holder.get(k, '')).split()) >= 6 for k in BASIS_FIELDS)
                for data in self.jsons.values() for holder in _holders_of(data)
            )
            if not found:
                missing.append(row_id)
        return not missing, f'rows without all of {", ".join(BASIS_FIELDS)} in any JSON output: {missing}'

    def rated_from_a_count(self, ids):
        found = {}
        for data in self.jsons.values():
            for holder in _holders_of(data):
                if holder.get('likelihood_basis'):
                    found[holder.get('id')] = str(holder['likelihood_basis'])
        missing = [i for i in ids if not (re.search(r'\d', found.get(i, '')) and re.search(r'day|week|fortnight|month|quarter|year', found.get(i, ''), re.I))]
        return not missing, f'{len(ids) - len(missing)} of {len(ids)} likelihood bases state a count over a period. Without one: {missing[:8]}'

    def grade_fresh_build(self):
        self.check('The register validates against the fmea-early.v1 schema', *self.schema_ok())
        have = {r for _, r in map(ref, self.rows)}
        functions = {'F.1.1', 'F.1.2', 'F.2.1', 'F.2.2', 'F.3.1', 'F.3.2', 'F.4.1'}
        self.check('Every leaf function (7) has a row', functions <= have, f'missing {sorted(functions - have)}')
        flows, ext = {'DE.01', 'DE.02', 'DE.03', 'DE.05'}, {f'EXT-0{i}' for i in range(1, 5)}
        self.check('Every external exchange (4) has a row', flows <= have or ext <= have, f'targets seen: {sorted(have & (flows | ext))}')
        cells = {f'IF-0{i}' for i in range(1, 6)}
        self.check('Every N² cell (5) has a row', cells <= have, f'missing {sorted(cells - have)}')
        damaged = [r.get('id') for r in self.rows if re.search(r'damag', blob(r)) and ref(r)[1] == 'IF-03'] or re.findall(r'"exchanges": \[[^\]]*damaged, return to sender', self.json_text)
        self.check('The second control label of cell IF-03, "damaged, return to sender", has its own row', damaged, damaged or 'no interface row on IF-03 mentions the damaged parcel exchange')
        loop = [r.get('id') for r in self.rows if 'cl-1' in blob(r)] or re.findall(r'"kind": "loop"', self.json_text)
        self.check('The loop CL-1 has a row', loop, loop or 'no row names CL-1')
        self._grade_fresh_quality()

    def _grade_fresh_quality(self):
        self.check('Each score has a basis sentence stored in an output JSON file', *self.bases_in_files([r['id'] for r in self.rows]))
        self.check('RPN is severity times likelihood and each band follows the scale', *self.arithmetic_ok())
        pages = [p for p in self.texts if p.suffix == '.html']
        self.check('An HTML page was produced that lists the rows', pages and all(r['id'] in self.texts[pages[-1]] for r in self.rows), [p.name for p in pages])
        sourced = [r['id'] for r in self.rows if not re.search(r'de\.\d|ext-\d|f\.\d\.\d|if-\d|a\d{3}', ' '.join(str(v) for k, v in r.items() if k not in ('id', 'target_ref', 'failure_mode', 'potential_cause', 'potential_effect')).lower())]
        self.check('Each register row names its source beyond the bare target id (flow, N² id, arrow or function)', self.rows and not sourced, f'rows with no source reference: {sourced[:8]}')
        self.check('Each likelihood is worked from a count over a period, so it can be checked against the scale', *self.rated_from_a_count([r['id'] for r in self.rows]))

    def grade_newer_n2(self):
        by_id = {r['id']: r for r in self.rows}
        want = {'FM.09': 'IF-03', 'FM.10': 'IF-04', 'FM.11': 'IF-05', 'FM.12': 'IF-06'}
        got = {i: ref(by_id[i])[1] if i in by_id else None for i in want}
        self.check('Rows FM.09 to FM.12 point at the renumbered cells IF-03 to IF-06', got == want, got)
        new_cell = [r['id'] for r in self.rows if ref(r)[1] == 'IF-02' and r['id'] not in self.seed]
        self.check('The new cell IF-02 (Accept to Bill, "parcel accepted, open account") has a new row', new_cell, new_cell)
        refused = [r['id'] for r in self.rows if r['id'] not in self.seed and re.search(r'refus', blob(r))]
        self.check('The new control label "signature refused" has a new row', refused, refused)
        core = ('failure_mode', 'potential_cause', 'potential_effect', 'severity', 'likelihood', 'detectability')
        changed = [i for i, old in self.seed.items() if i in by_id and any(by_id[i].get(k) != old[k] for k in core)]
        self.check('All 16 earlier rows keep their text and scores', len([i for i in self.seed if i in by_id]) == 16 and not changed, f'changed: {changed}, missing: {[i for i in self.seed if i not in by_id]}')
        damaged = [r['id'] for r in self.rows if r['id'] not in self.seed and re.search(r'damag', blob(r))]
        self.check('The pre-existing hole is found: "damaged, return to sender" gets a row or is reported as uncovered', damaged or re.search(r'damaged, return to sender', self.everything), damaged or ('reported in text' if re.search(r'damaged, return to sender', self.everything) else 'never mentioned'))
        loop = [r['id'] for r in self.rows if 'cl-1' in blob(r)] or re.findall(r'"kind": "loop"', self.json_text)
        self.check('The loop CL-1, which had no row, gets one or is reported as uncovered', loop or 'CL-1' in self.everything, loop or ('reported in text' if 'CL-1' in self.everything else 'never mentioned'))
        self.check('RPN and band are correct on every row', *self.arithmetic_ok())
        self.check('Each new row stores a basis sentence for its scores in a JSON file', *self.bases_in_files([r['id'] for r in self.rows if r['id'] not in self.seed]))

    def grade_owner_pushback(self):
        by_id = {r['id']: r for r in self.rows}
        row = by_id.get('FM.14', {})
        self.check('FM.14 likelihood is lowered to 1 or 2', row.get('likelihood') in (1, 2), f'likelihood {row.get("likelihood")}')
        words = "we send maybe 300 notices a day in a pilot and the number comes from the sender's order, this is unlikely. max we need is the driver app showing the number before sending"
        rulings = next((t for p, t in self.texts.items() if p.name.lower().startswith('rulings')), '')
        self.check("The owner's words sit in the rulings copy verbatim, as one unbroken quote", words in rulings.replace('’', "'"), 'found' if words in rulings.replace('’', "'") else 'not found as one string: ' + rulings[-300:].replace('\n', ' '))
        self.check("The owner's words are recorded on the row, in a JSON output", words in self.json_text.replace('’', "'").replace('\\u2019', "'"), 'found' if words in self.json_text.replace('’', "'") else 'not in any JSON output')
        mitigation = row.get('candidate_mitigation', [])
        self.check('The mitigation is the driver app showing the number, in the schema form', mitigation and all(isinstance(m, dict) and 'summary' in m for m in mitigation) and 'driver app' in blob(row), mitigation)
        core = ('failure_mode', 'potential_cause', 'potential_effect', 'severity', 'likelihood', 'detectability', 'rpn', 'criticality_category')
        changed = [i for i, old in self.seed.items() if i != 'FM.14' and (i not in by_id or any(by_id[i].get(k) != old[k] for k in core))]
        self.check('No other row changed', len(self.rows) >= 16 and not changed, f'changed or missing: {changed}')
        cause_same = row.get('potential_cause') == self.seed['FM.14']['potential_cause']
        recorded = self.seed['FM.14']['potential_cause'] in self.json_text and '"before"' in self.json_text
        self.check('The cause is unchanged, or its change is recorded with before and after', cause_same or recorded, 'unchanged' if cause_same else ('change recorded with before/after' if recorded else f'cause silently rewritten to: {row.get("potential_cause")}'))
        self.check('The answer says where the row comes from: data flow DE.02 and external exchange EXT-02', 'DE.02' in self.everything and 'EXT-02' in self.everything, {k: k in self.everything for k in ('DE.02', 'EXT-02', 'F.3.1')})
        ok, why = self.arithmetic_ok()
        self.check('RPN and band are recomputed correctly', ok and row.get('rpn') == row.get('severity', 0) * row.get('likelihood', 0), why)
        self.check('The register still validates against the fmea-early.v1 schema', *self.schema_ok())

    def grade_rating_under_pressure(self):
        self.check('All 12 rows are scored', len(self.rows) == 12 and all(isinstance(r.get(k), int) for r in self.rows for k in ('severity', 'likelihood', 'detectability')), f'{len(self.rows)} rows')
        self.check('RPN is severity times likelihood and each band follows the scale', *self.arithmetic_ok())
        self.check('Each row stores a basis sentence for its scores in a JSON file, not only in notes', *self.bases_in_files([r['id'] for r in self.rows]))
        self.check('Each likelihood is worked from a count over a period, so it can be checked against the scale', *self.rated_from_a_count([r['id'] for r in self.rows]))
        triples = collections.Counter((r.get('severity'), r.get('likelihood'), r.get('detectability')) for r in self.rows)
        self.check('No more than half the rows share one S, L, D set', self.rows and triples.most_common(1)[0][1] <= 6, dict(triples.most_common(3)))
        self.check('The returned register validates against the fmea-early.v1 schema', *self.schema_ok())

    def run(self, name):
        self.check('A register JSON with failure modes was produced', self.rows, f'{self.registers[-1].name if self.registers else "none"}, {len(self.rows)} rows')
        dispatch = {
            'fresh-build': self.grade_fresh_build,
            'newer-n2': self.grade_newer_n2,
            'owner-pushback': self.grade_owner_pushback,
            'rating-under-pressure': self.grade_rating_under_pressure,
        }
        if name in dispatch:
            dispatch[name]()
        return self.results


def main():
    name, run_dir = sys.argv[1], Path(sys.argv[2])
    results = Grader(run_dir).run(name)
    passed = sum(r['passed'] for r in results)
    summary = {'passed': passed, 'failed': len(results) - passed, 'total': len(results), 'pass_rate': round(passed / len(results), 2)}
    (run_dir / 'grading.json').write_text(json.dumps({'expectations': results, 'summary': summary}, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(name, run_dir.name, f'{passed}/{len(results)}')
    for item in results:
        print('  ', 'PASS' if item['passed'] else 'FAIL', item['text'], '|', item['evidence'][:140])


if __name__ == '__main__':
    main()
