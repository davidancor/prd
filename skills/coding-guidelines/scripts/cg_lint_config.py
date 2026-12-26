"""Lint config writers/readers/validators and markdown rendering for coding-guidelines."""
import copy
import os
import re
import sys
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from cg_support import (  # noqa: E402
    LISTS,
    SC,
    cites_of,
    enforcement,
    records,
    tool_entry,
)


class Refused(Exception):
    """A build step that cannot go on. The message starts with the rule that refused it."""


def level(entry):
    return entry if isinstance(entry, str) else (entry.get('level') if isinstance(entry, dict) else None)


def _biome_rule_settings(rules):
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
    return setting


def _put_biome_rule(rules_map, name, entry):
    group, rule = name.split('/')
    rules_map.setdefault(group, {})[rule] = entry


def biome_config(linter, rules):
    setting = _biome_rule_settings(rules)
    top, scoped, off = {'recommended': False}, {}, {}
    for name, s in setting.items():
        applies, exceptions = s['key'][1], s['key'][2]
        _put_biome_rule(top if applies == ['**'] else scoped.setdefault(tuple(applies), {}), name, s['entry'])
        for path in exceptions:
            _put_biome_rule(off.setdefault((path,), {}), name, 'off')
    config = copy.deepcopy(linter.get('base_config') or {})
    config['linter'] = {**(config.get('linter') or {}), 'enabled': True, 'rules': top}
    overrides = [{'includes': list(k), 'linter': {'rules': v}} for k, v in list(scoped.items()) + list(off.items())]
    if overrides:
        config['overrides'] = overrides
    path = linter.get('config_path') or rules[0]['enforcement'].get('config_path', '')
    return {
        '_schema': 'prd.lint-config.v1', 'tool': 'biome', 'config_path': path,
        'rule_ids': {n: s['ids'] for n, s in setting.items()}, 'config': config,
    }


def biome_rules(config):
    """(rule name, setting, includes) for each rule a biome config names. includes is None for top level."""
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
    """A biome config turns on no rule that a CG rule does not name."""
    out = []
    lint = config.get('linter') or {}
    if lint.get('enabled') is not True:
        out.append('/config/linter/enabled: must be true')
    blocks = [('/config/linter/rules', lint.get('rules') or {})]
    blocks += [
        (f'/config/overrides/{i}/linter/rules', ((o.get('linter') or {}).get('rules') or {}))
        for i, o in enumerate(config.get('overrides') or []) if isinstance(o, dict)
    ]
    for where, rules in blocks:
        if where == '/config/linter/rules' and rules.get('recommended') is not False:
            out.append(f'{where}/recommended: must be false, so that no rule is on without a CG rule')
        elif where != '/config/linter/rules' and rules.get('recommended') is True:
            out.append(f'{where}/recommended: must not be true')
        for group, members in rules.items():
            if isinstance(members, dict) and members.get('recommended') is True:
                out.append(f'{where}/{group}/recommended: must not be true')
    return out


WRITERS = types.MappingProxyType({'biome': biome_config})
READERS = types.MappingProxyType({
    'biome': types.MappingProxyType({'rules': biome_rules, 'safety': biome_safety}),
})


def config_rules(config, tool='biome'):
    return READERS[tool]['rules'](config)


def lint_config(doc):
    """The lint config built from the linter rules of the tooling linter, or None when none."""
    linter = tool_entry(doc, 'linter')
    tool = linter.get('tool') if linter else None
    mine = [
        r for r in doc.get('rules') or []
        if isinstance(r, dict) and isinstance(r.get('enforcement'), dict)
        and r['enforcement'].get('kind') == 'linter' and r['enforcement'].get('tool') == tool
    ]
    if not mine:
        return None
    if tool not in WRITERS:
        raise Refused(f'CG.R11: no config writer for {tool}. The writers are {", ".join(sorted(WRITERS))}')
    base = linter.get('base_config') or {}
    if 'overrides' in base or 'rules' in (base.get('linter') or {}):
        raise Refused('CG.R11: TOOL.linter base_config holds rules. Only a CG rule turns a linter rule on')
    return WRITERS[tool](linter, mine)


def _compare_config_entries(wrapper, expected, tool_mine):
    tool, mine = tool_mine
    config = wrapper['config']
    out = READERS[tool]['safety'](config)
    found, built = READERS[tool]['rules'](config), READERS[tool]['rules'](expected['config'])
    on = list(dict.fromkeys(n for n, entry, _ in found if level(entry) != 'off'))
    ids = expected['rule_ids']
    out += [f'{n}: on in the config, and no CG rule of the file names it' for n in on if n not in ids]
    out += [f'{rid} {enforcement(e)["rule_name"]}: not on in the config' for rid, e in mine if enforcement(e)['rule_name'] not in on]
    given = wrapper.get('rule_ids') if isinstance(wrapper.get('rule_ids'), dict) else {}
    for n in on:
        if n in ids and list(given.get(n) or []) != ids[n]:
            got = ', '.join(given.get(n) or []) or 'no rule'
            out.append(f"{n}: rule_ids names {got}, and the linter rules of the file that set it are {', '.join(ids[n])}")
        if n in ids and [(SC.canonical(x), y) for m, x, y in found if m == n] != [(SC.canonical(x), y) for m, x, y in built if m == n]:
            out.append(f"{', '.join(ids[n])} {n}: the config differs from the config built from the rules")
    if not out and SC.canonical(config) != SC.canonical(expected['config']):
        out.append('/config: differs from the config built from the rules')
    return out


def _wrapper_precheck(tool_mine, names, wrappers):
    tool, mine = tool_mine
    if not mine and not wrappers:
        return []
    if not wrappers:
        return [f"no lint-config-{tool}-*.json in the copy, and {', '.join(rid for rid, _ in mine)} are linter rules"]
    if len(wrappers) > 1:
        return [f'the copy holds {len(wrappers)} lint-config-{tool}-*.json files, and one is allowed']
    wrapper = wrappers[0]
    if not isinstance(wrapper, dict) or not isinstance(wrapper.get('config'), dict):
        return [f'{names[0]} holds no config object']
    return None


def config_problems(doc, tool_mine, wrapper_pairs):
    tool = tool_mine[0]
    names, wrappers = [n for n, _ in wrapper_pairs], [w for _, w in wrapper_pairs]
    early = _wrapper_precheck(tool_mine, names, wrappers)
    if early is not None:
        return early
    try:
        expected = lint_config(doc)
    except Refused as e:
        return [str(e)]
    if expected is None:
        return [f'{names[0]} turns rules on, and the file holds no linter rule of {tool}']
    return _compare_config_entries(wrappers[0], expected, tool_mine)


def review_count(rules):
    n = sum(1 for _, e in rules if enforcement(e).get('kind') == 'review')
    return n, len(rules), round(100 * n / len(rules)) if rules else 0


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
    text = {
        'linter': lambda: f"linter {enf.get('tool')} {enf.get('rule_name')}, {enf.get('level')}",
        'formatter': lambda: f"formatter {enf.get('tool')} {enf.get('rule_name')}",
        'compiler': lambda: f"compiler option {enf.get('option')} in {enf.get('config_path')}",
        'test': lambda: f"test: {enf.get('command')}, exit {enf.get('expect_exit')}",
        'grep': lambda: f"grep {enf.get('pattern')} in {', '.join(enf.get('paths') or [])}",
        'review': lambda: f"review: {enf.get('why_not_mechanical')}",
    }.get(kind)
    return text() if text else 'none'


def breaks_text(b):
    if not isinstance(b, dict):
        return ''
    return 'Estimate' if b.get('basis') == 'Estimate' else f"{b.get('count')}, measured"


def _rule_md_row(rid, e):
    values = ', '.join(
        f"{k} {v.get('value') if v.get('value') is not None else 'Estimate'} from {cite_text(v)}"
        for k, v in (e.get('values') or {}).items() if isinstance(v, dict)
    )
    exceptions = ', '.join(
        f"`{x.get('path')}`: {x.get('reason')}" for x in e.get('exceptions') or [] if isinstance(x, dict)
    )
    tracking = str(e.get('tracking', '')) + (f", limit {e.get('limit')}" if e.get('tracking') == 'counted' else '')
    cites = ', '.join(cite_text(c) for c in cites_of(e))
    applies = ', '.join(f'`{g}`' for g in e.get('applies_to') or [])
    return (
        f"| {rid} | {cell(e.get('area'))} | {cell(e.get('text'))} | {cell(cites)} | "
        f"{cell(values)} | {cell(enforcement_text(enforcement(e)))} | {cell(applies)} | "
        f"{cell(exceptions)} | {cell(breaks_text(e.get('breaks')))} | {cell(tracking)} |"
    )


def _tool_md_rows(recs):
    return [
        f"| {rid} | {cell(e.get('tool'))} | {cell(e.get('version'))} | {cell(e.get('config_path', ''))} | "
        f"{cell(', '.join(cite_text(c) for c in cites_of(e)))} |"
        for kind, rid, e in recs if kind == 'tool'
    ]


def markdown(doc):
    recs = records(doc)
    n, total, share = review_count([(None, e) for kind, _, e in recs if kind == 'rule'])
    out = [
        f"# Coding guidelines, {doc.get('project', '')}", '',
        'Built from the authored JSON file by `coding_guidelines.py build`. Edit the JSON and build again.', '',
        '## Tooling', '', '| ID | Tool | Version | Config | Cites |', '|---|---|---|---|---|',
        *_tool_md_rows(recs), '', '## Rules', '',
        '| Rule | Area | Obligation | Cites | Values | Enforcement | Applies to | Exceptions | Breaks today | Tracking |',
        '|---|---|---|---|---|---|---|---|---|---|',
        *[_rule_md_row(rid, e) for kind, rid, e in recs if kind == 'rule'],
        '', f'Review rules: {n} of {total}, {share} percent.', '',
        '## Dispositions', '', '| ID | Cites | Reason |', '|---|---|---|',
        *[f"| {rid} | {cell(', '.join(cite_text(c) for c in cites_of(e)))} | {cell(e.get('reason'))} |"
          for kind, rid, e in recs if kind == 'disposition'],
    ]
    return '\n'.join(out) + '\n'


def markdown_problems(text, doc):
    """Read the built markdown back: one row per record in file order, rule texts, and review line."""
    rows, found = {}, []
    for line in text.splitlines():
        if line.startswith('| '):
            key = line.split('|')[1].strip()
            rows.setdefault(key, line)
            found.append(key)
    recs = records(doc)
    out = [f'{rid}: the row does not hold the rule text' for kind, rid, e in recs if kind == 'rule' and rid in rows and cell(e.get('text')) not in rows[rid]]
    want = {kind: [rid for k, rid, _ in recs if k == kind] for _, kind in LISTS}
    for kind, label, pattern in (('rule', 'rule', r'^CG-\d+$'), ('disposition', 'disposition', r'^CGD-\d+$'), ('tool', 'tooling', r'^TOOL\.')):
        got = [i for i in found if re.match(pattern, i)]
        if got != want[kind]:
            noun = 'tools' if kind == 'tool' else f'{label}s'
            out.append(f"the {label} rows are {', '.join(got)}, not the {len(want[kind])} {noun} of the file in order")
    n, total, share = review_count([(None, e) for k, _, e in recs if k == 'rule'])
    if f'Review rules: {n} of {total}, {share} percent.' not in text:
        out.append('the review count line is missing or wrong')
    return out
