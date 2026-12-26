#!/usr/bin/env python3
"""prd:design-review. A reader judges stage files on the review rules. The script lists the records and checks the findings.

  design_review.py prepare --stage <stage>=<file or copy>... [--author-session <stage>=<session>]...
                           [--context data-flows=<file or copy>] --out <packet.json>
  design_review.py check   --findings <findings.json> --packet <packet.json> --report <report.json> [--markdown <file>]
  design_review.py build   --findings <findings.json> --packet <packet.json> --out <design-review-<stamp>.md>

The review is not a stage. It has no apply and no draw, and it changes no stage file.
Exit codes: 0 pass, 1 fail, 2 bad input. Run with python3 and install jsonschema in that environment.
"""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
sys.path.insert(0, str(SKILLS / 'change' / 'scripts'))
sys.path.insert(0, str(HERE))
import stage_contract as SC  # noqa: E402
from dr_packet import (  # noqa: E402, F401
    CHECK_RULES, CONTEXTS, COUNTS, FINDINGS_SCHEMA, FIX_FORMS, KINDS, LINK_STAGE, LINKS, MISSING,
    NAMED_FILTERS, NAME_KEYS, PACKET_SCHEMA, PREFIX, RECORD_RULES, REFS, RULE_FILES, SCHEMA,
    SQL_RESERVED, STAGE, STAGES, UPSTREAM, extract, field_value, flat, flow_context, keep,
    load_rules, packet_sha256, prepare, read_context, read_stage, stamp,
)


@dataclass(frozen=True)
class _EvalBundle:
    findings: dict
    packet: dict
    rules: list
    records: dict
    markdown: str | None = None


@dataclass(frozen=True)
class _EvalState:
    findings: dict
    packet: dict
    rules: list
    items: list
    by_rule: dict
    packet_rules: dict
    index: dict
    markdown: str | None


def _load(path, what):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except OSError as exc:
        raise SC.BadInput(f'{what} {path}: {exc}') from exc
    except ValueError as exc:
        raise SC.BadInput(f'{what} {path} is not JSON: {exc}') from exc


def known_stages():
    """The stages a fix may land upstream in: every row of stages.json and every stage with a proposed row."""
    names = set()
    stages_file = SKILLS / 'change' / 'stages.json'
    if stages_file.is_file():
        try:
            with open(stages_file, encoding='utf-8') as fh:
                doc = json.load(fh)
            names |= {s['id'] for s in doc.get('stages', []) if isinstance(s, dict) and s.get('id')}
        except (OSError, ValueError):
            names = set()
    names |= {p.parent.parent.name for p in SKILLS.glob('*/references/stage-row-proposed.json')}
    return names


def target(finding):
    return f'{finding.get("stage")}:{finding.get("fix_lands")}'


def _num(fid):
    match = re.search(r'(\d+)$', str(fid))
    return int(match.group(1)) if match else 0


def _verify_stage_files(packet):
    records = {}
    for sf in packet.get('stage_files', []):
        doc = read_stage(sf['stage'], sf['path'])
        if SC.sha256_canonical(doc) != sf['sha256']:
            raise SC.BadInput(f'the {sf["stage"]} file {sf["path"]} changed after prepare. Run prepare again')
        records[sf['stage']] = extract(sf['stage'], doc)
    for name, ctx in (packet.get('context') or {}).items():
        if SC.sha256_canonical(read_context(name, ctx['path'])) != ctx['sha256']:
            raise SC.BadInput(f'the {name} context file {ctx["path"]} changed after prepare. Run prepare again')
    return records


def load_inputs(findings_path, packet_path):
    """The findings, the packet, the rules and the records of each stage file. Bad input when any pin fails."""
    findings = _load(findings_path, 'findings file')
    packet = _load(packet_path, 'packet')
    if not isinstance(packet, dict) or packet.get('_schema') != PACKET_SCHEMA:
        raise SC.BadInput(f'{packet_path} is not a {PACKET_SCHEMA} packet')
    if not isinstance(findings, dict):
        raise SC.BadInput(f'{findings_path} is not an object')
    if findings.get('packet_sha256') != packet_sha256(packet):
        raise SC.BadInput(
            f'{findings_path} pins packet {findings.get("packet_sha256")}, and {packet_path} '
            f'hashes to {packet_sha256(packet)}. Judge the packet you were given'
        )
    rules = load_rules()
    if SC.sha256_canonical(rules) != packet.get('rules_sha256'):
        raise SC.BadInput('the rule files changed after prepare. Run prepare again')
    return findings, packet, rules, _verify_stage_files(packet)


def _eval_k0(state):
    jsonschema = SC.load_jsonschema()
    errors = jsonschema.Draft7Validator(json.loads(SCHEMA.read_text(encoding='utf-8'))).iter_errors(state.findings)
    return [f'{"/".join(map(str, err.absolute_path)) or "root"}: {err.message}' for err in errors]


def _eval_k1(state):
    return [f'{item.get("id")}: {item.get("rule_id")} is in no rule file' for item in state.items if item.get('rule_id') not in state.by_rule]


def _eval_k2(state):
    bad = []
    for item in state.items:
        stage, fid = item.get('stage'), item.get('id')
        if stage not in state.index:
            bad.append(f'{fid}: stage {stage} is not under review')
            continue
        prow = state.packet_rules.get(item.get('rule_id'))
        allowed = {(row['stage'], row['record']) for row in prow['rows']} if prow else None
        for ref in item.get('records', []) if isinstance(item.get('records'), list) else []:
            if ref not in state.index[stage]:
                bad.append(f'{fid}: {ref} is not in the {stage} file')
            elif allowed is not None and (stage, ref) not in allowed:
                bad.append(f'{fid}: {ref} is not a row of {item.get("rule_id")}')
    return bad


def _check_evidence_item(item, ev, index):
    stage, fid = item.get('stage'), item.get('id')
    named = item.get('records') if isinstance(item.get('records'), list) else []
    ref, field, quote = ev.get('record'), ev.get('field'), ev.get('quote')
    if ref not in named:
        return f'{fid}: evidence names {ref}, which the finding does not name'
    hit = index.get(stage, {}).get(ref)
    if not hit:
        return f'{fid}: {ref} is not in the {stage} file'
    val = field_value(hit[1]['raw'], str(field))
    if val is MISSING:
        return f'{fid}: {ref} has no field {field}'
    text = val if isinstance(val, str) else SC.canonical(val)
    if not isinstance(quote, str) or not quote or quote not in text:
        return f'{fid}: {ref} {field} does not hold {quote!r}'
    return None


def _eval_k3(state):
    bad = []
    for item in state.items:
        for ev in item.get('evidence', []) if isinstance(item.get('evidence'), list) else []:
            if isinstance(ev, dict):
                problem = _check_evidence_item(item, ev, state.index)
                if problem:
                    bad.append(problem)
    return bad


def _eval_k4(state):
    stages, bad = known_stages(), []
    for item in state.items:
        lands = item.get('fix_lands')
        if lands in FIX_FORMS:
            continue
        match = UPSTREAM.match(lands) if isinstance(lands, str) else None
        if not match:
            bad.append(f'{item.get("id")}: fix lands in {lands!r}, which is not spec, build-rule or upstream:<stage>')
        elif match.group(1) not in stages:
            bad.append(f'{item.get("id")}: fix lands upstream in {match.group(1)}, which is no stage')
        elif match.group(1) == item.get('stage'):
            bad.append(f'{item.get("id")}: fix lands upstream in its own stage {match.group(1)}')
    return bad


def _eval_k7(state):
    bad = []
    reviewer = state.findings.get('reviewer_session')
    if not isinstance(reviewer, str) or not reviewer:
        bad.append('the findings file names no reviewer session')
    for sf in state.packet.get('stage_files', []):
        author = sf.get('author_session')
        if not author:
            bad.append(f'{sf["stage"]}: no author session')
        elif author == reviewer:
            bad.append(f'{sf["stage"]}: the reviewer session {reviewer} wrote this stage file')
    return bad


def subjects(finding, index):
    """The records a finding names, and the class model records those records cite, each as <stage>:<name>."""
    own, links = set(), set()
    stage = finding.get('stage')
    for ref in finding.get('records', []) if isinstance(finding.get('records'), list) else []:
        own.add(f'{stage}:{ref}')
        hit = index.get(stage, {}).get(ref)
        if hit:
            links |= {f'{LINK_STAGE}:{target_id}' for target_id in hit[1]['links']}
    return own, links


def overlap(first, second):
    """Two findings are on one thing when one names a record that the other names or cites."""
    return bool(first[0] & (second[0] | second[1]) or second[0] & first[1])


def _collision_table_problems(rows, known):
    bad, listed, ids = [], [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get('id') in ids:
            bad.append(f'{row.get("id")} is used twice')
        ids.add(row.get('id'))
        members = [x for x in row.get('findings', []) if isinstance(x, str)] if isinstance(row.get('findings'), list) else []
        for member in members:
            if member not in known:
                bad.append(f'{row.get("id")} names {member}, which is no finding')
        if not isinstance(row.get('ruling'), str) or not row['ruling'].strip():
            bad.append(f'{row.get("id")} has no ruling and no mark open')
        listed.append(set(members))
    return bad, listed


def _collisions(findings, items, index):
    rows = findings.get('collisions')
    if not isinstance(rows, list):
        return ['the findings file holds no collision table']
    bad, listed = _collision_table_problems(rows, {item.get('id') for item in items})
    subs = {item.get('id'): subjects(item, index) for item in items}
    order = sorted(items, key=lambda item: _num(item.get('id')))
    for idx, first in enumerate(order):
        for second in order[idx + 1:]:
            if target(first) == target(second) or not overlap(subs[first.get('id')], subs[second.get('id')]):
                continue
            if not any({first.get('id'), second.get('id')} <= grp for grp in listed):
                bad.append(f'{first.get("id")} and {second.get("id")}: {", ".join(sorted([target(first), target(second)]))}')
    return bad


def _index_verdicts(findings, known):
    bad, by = [], {}
    verdicts = findings.get('verdicts') if isinstance(findings.get('verdicts'), list) else []
    for item in verdicts:
        if isinstance(item, dict):
            if item.get('rule_id') in by:
                bad.append(f'{item.get("rule_id")}: two verdicts')
            by[item.get('rule_id')] = item
    for rid in by:
        if rid not in known:
            bad.append(f'{rid}: a verdict for no rule')
    return bad, by


def _verdict_problems_for_rule(rule_id, state, verdict_map):
    prow, verdict = state.packet_rules.get(rule_id), verdict_map.get(rule_id)
    if prow is None:
        return [f'{rule_id}: the packet holds no rows for it'], None
    if 'not_run' in prow:
        extra = [f'{rule_id}: a verdict on a rule that read no stage file'] if verdict else []
        return extra, f'{rule_id}, {prow["not_run"]}'
    if not verdict:
        return [f'{rule_id}: no verdict'], None
    bad, expected = [], len(prow['rows'])
    if verdict.get('records_judged') != expected:
        bad.append(f'{rule_id}: {verdict.get("records_judged")} judged, and the packet lists {expected}')
    cited = [item.get('id') for item in state.items if item.get('rule_id') == rule_id]
    if verdict.get('verdict') == 'findings' and not cited:
        bad.append(f'{rule_id}: verdict findings, and no finding cites it')
    if verdict.get('verdict') == 'no_finding' and cited:
        bad.append(f'{rule_id}: verdict no finding, and {", ".join(cited)} cite it')
    return bad, None


def _verdicts(state):
    bad, by = _index_verdicts(state.findings, {rule['rule_id'] for rule in state.rules})
    not_run = []
    for rule in state.rules:
        errs, skipped = _verdict_problems_for_rule(rule['rule_id'], state, by)
        bad.extend(errs)
        if skipped:
            not_run.append(skipped)
    return bad, not_run


def _build_eval_state(bundle):
    raw_items = bundle.findings.get('findings')
    items = [item for item in raw_items if isinstance(item, dict)] if isinstance(raw_items, list) else []
    return _EvalState(
        findings=bundle.findings,
        packet=bundle.packet,
        rules=bundle.rules,
        items=items,
        by_rule={rule['rule_id']: rule for rule in bundle.rules},
        packet_rules={rule['rule_id']: rule for rule in bundle.packet.get('rules', [])},
        index={stage: flat(recs) for stage, recs in bundle.records.items()},
        markdown=bundle.markdown,
    )


def evaluate(bundle):
    """Each check rule in order: (rule_id, failures). failures is a list, or ('not_run', reason)."""
    SC.load_jsonschema()
    state = _build_eval_state(bundle)
    k6, not_run = _verdicts(state)
    k8 = ('not_run', 'no --markdown given') if state.markdown is None else markdown_problems(state.markdown, state.items, state.findings)
    return [
        ('DR.K0', _eval_k0(state)), ('DR.K1', _eval_k1(state)), ('DR.K2', _eval_k2(state)),
        ('DR.K3', _eval_k3(state)), ('DR.K4', _eval_k4(state)), ('DR.K5', _collisions(state.findings, state.items, state.index)),
        ('DR.K6', k6),
        ('DR.K6.not_run', ('not_run', 'review rules that read no stage file: ' + '; '.join(not_run)) if not_run else []),
        ('DR.K7', _eval_k7(state)), ('DR.K8', k8),
    ]


def _cells(line):
    return [cell.strip().replace('\\|', '|') for cell in re.split(r'(?<!\\)\|', line.strip().strip('|'))]


def first_cells(text):
    """The first cell of each table row of a markdown text, separator rows left out."""
    return [_cells(line)[0] for line in text.splitlines() if line.startswith('|') and not re.match(r'^\|[\s|:-]+\|?$', line)]


def markdown_problems(path, items, findings):
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError as exc:
        return [f'the markdown {path} cannot be read: {exc}']
    return markdown_text_problems(text, items, findings)


def markdown_text_problems(text, items, findings):
    bad = []
    rows = findings.get('collisions') if isinstance(findings.get('collisions'), list) else []
    match = COUNTS.search(text)
    if not match:
        bad.append('the markdown holds no line "Findings: n. Collisions: m."')
    elif (int(match.group(1)), int(match.group(2))) != (len(items), len(rows)):
        bad.append(
            f'the markdown counts {match.group(1)} findings and {match.group(2)} collisions, '
            f'and the JSON holds {len(items)} and {len(rows)}'
        )
    firsts = first_cells(text)
    want = [item.get('id') for item in items] + [row.get('id') for row in rows if isinstance(row, dict)]
    for item_id in want:
        if firsts.count(item_id) != 1:
            bad.append(f'{item_id} is the first cell of {firsts.count(item_id)} rows of the markdown')
    extra = sorted({cell for cell in firsts if re.match(r'^D[FC]-\d+$', cell)} - set(want), key=_num)
    return bad + [f'{cell} is in the markdown and not in the JSON' for cell in extra]


def _md(val):
    return str(val).replace('|', '\\|').replace('\n', ' ')


def _render_verdicts(rules, packet, findings):
    prules = {r['rule_id']: r for r in packet['rules']}
    verdicts = {v['rule_id']: v for v in findings['verdicts']}
    items = findings['findings']
    lines = ['', '## Verdicts', '', '| Rule | Title | Verdict | Judged | Findings |', '|---|---|---|---|---|']
    for rule in rules:
        rid, prow = rule['rule_id'], prules[rule['rule_id']]
        if 'not_run' in prow:
            lines.append(f'| {rid} | {_md(rule["title"])} | not run | 0 | {_md(prow["not_run"])} |')
            continue
        verdict = verdicts[rid]
        cited = ', '.join(item['id'] for item in items if item['rule_id'] == rid) or 'none'
        word = 'findings' if verdict['verdict'] == 'findings' else 'no finding'
        lines.append(f'| {rid} | {_md(rule["title"])} | {word} | {verdict["records_judged"]} | {cited} |')
    return lines


def _render_findings(findings):
    items, rows = findings['findings'], findings['collisions']
    held = {fid for row in rows if row['ruling'].strip() == 'open' for fid in row['findings']}
    lines = [
        '', '## Findings', '', f'Findings: {len(items)}. Collisions: {len(rows)}.', '',
        'A finding in an open collision is not final.', '',
        '| ID | Rule | Stage | Records | Severity | Evidence | Fix lands | Fix | Final |',
        '|---|---|---|---|---|---|---|---|---|',
    ]
    for item in sorted(items, key=lambda x: _num(x['id'])):
        ev = '. '.join(f'`{e["record"]}` {e["field"]}: "{e["quote"]}"' for e in item['evidence'])
        lines.append(
            f'| {item["id"]} | {item["rule_id"]} | {item["stage"]} | {_md(", ".join(item["records"]))} | '
            f'{item["severity"]} | {_md(ev)} | {_md(item["fix_lands"])} | {_md(item["fix"])} | '
            f'{"no" if item["id"] in held else "yes"} |'
        )
    return lines


def _render_collisions(findings):
    by_id = {item['id']: item for item in findings['findings']}
    lines = ['', '## Collisions', '', '| ID | Findings | Fix targets | Ruling |', '|---|---|---|---|']
    for row in sorted(findings['collisions'], key=lambda x: _num(x['id'])):
        targets = ', '.join(sorted({target(by_id[x]) for x in row['findings'] if x in by_id}))
        lines.append(f'| {row["id"]} | {", ".join(row["findings"])} | {_md(targets)} | {_md(row["ruling"])} |')
    return lines


def render(bundle, results):
    findings, packet, rules = bundle.findings, bundle.packet, bundle.rules
    lines = [
        '# Design review', '',
        f'Reviewer session: `{findings["reviewer_session"]}`. Packet sha256: `{findings["packet_sha256"]}`.',
        f'Rules: {len(rules)}, from {", ".join(f"`{name}`" for name in RULE_FILES)}.', '',
        '## Stage files', '', '| Stage | File | sha256 | Author session |', '|---|---|---|---|',
    ]
    for sf in packet['stage_files']:
        lines.append(f'| {sf["stage"]} | `{os.path.basename(sf["path"])}` | `{sf["sha256"]}` | `{sf["author_session"]}` |')
    lines.extend(_render_verdicts(rules, packet, findings))
    lines.extend(_render_findings(findings))
    lines.extend(_render_collisions(findings))
    not_run = [row for row in results if row[0] == 'DR.K6.not_run' and isinstance(row[1], tuple)]
    if not_run:
        lines += ['', '## Rules that did not run', '', _md(not_run[0][1][1])]
    return '\n'.join(lines) + '\n'


def check(args):
    if os.path.exists(args.report):
        raise SC.BadInput(f'refusing to overwrite {args.report}')
    findings, packet, rules, records = load_inputs(args.findings, args.packet)
    results = evaluate(_EvalBundle(findings, packet, rules, records, args.markdown))
    report = SC.Report(STAGE, __file__, args.findings)
    for fname in (*RULE_FILES, SCHEMA.name):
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
    bundle = _EvalBundle(findings, packet, rules, records)
    results = evaluate(bundle)
    failed = [(rid, errs) for rid, errs in results if rid not in ('DR.K8', 'DR.K6.not_run') and errs]
    if failed:
        for rid, errs in failed:
            print(f'build: {rid} fails: {"; ".join(errs[:5])}', file=sys.stderr)
        print('build: nothing written', file=sys.stderr)
        return SC.FAIL
    text = render(bundle, results)
    problems = markdown_text_problems(text, findings['findings'], findings)
    if problems:
        print(f'build: DR.K8 fails on the built markdown: {"; ".join(problems)}. Nothing written', file=sys.stderr)
        return SC.FAIL
    SC.write_new(args.out, text)
    print(f'build: {len(findings["findings"])} findings, {len(findings["collisions"])} collisions. Markdown {args.out}')
    return SC.PASS


def _build_parser():
    ap = argparse.ArgumentParser(prog='design_review.py')
    sub = ap.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare')
    prep.add_argument('--stage', action='append', default=[], help='<stage>=<file or copy folder>, once for each stage file')
    prep.add_argument('--author-session', action='append', default=[], help='<stage>=<session that wrote the stage file>')
    prep.add_argument('--context', action='append', default=[], help='data-flows=<file or copy folder>, the flows the records cite')
    prep.add_argument('--out', required=True)
    chk = sub.add_parser('check')
    chk.add_argument('--findings', required=True)
    chk.add_argument('--packet', required=True)
    chk.add_argument('--report', required=True)
    chk.add_argument('--markdown')
    bld = sub.add_parser('build')
    bld.add_argument('--findings', required=True)
    bld.add_argument('--packet', required=True)
    bld.add_argument('--out', required=True)
    return ap


def main(argv):
    args = _build_parser().parse_args(argv)
    try:
        return {'prepare': prepare, 'check': check, 'build': build}[args.command](args)
    except SC.BadInput as exc:
        print(f'{args.command}: {exc}', file=sys.stderr)
        return SC.BAD_INPUT


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
