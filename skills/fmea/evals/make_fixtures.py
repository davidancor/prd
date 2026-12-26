"""Write the parcel eval inputs: flows, functions, FFBD, an older and a newer N² chart, scales, and seed registers.

Run: python3 evals/make_fixtures.py   (from the skill directory). It rewrites evals/files/parcel/.
"""
import json
from pathlib import Path
import types

OUT = Path(__file__).parent / 'files' / 'parcel'

GROUPS = (('F.1', 'Accept'), ('F.2', 'Sort'), ('F.3', 'Deliver'), ('F.4', 'Bill'))
FUNCTIONS = (
    ('F.1.1', 'Take the parcel and print its label'), ('F.1.2', 'Check the address'),
    ('F.2.1', 'Route the parcel'), ('F.2.2', 'Hold a damaged parcel'),
    ('F.3.1', 'Deliver the parcel'), ('F.3.2', 'Record proof of delivery'),
    ('F.4.1', 'Invoice the sender'),
)
FLOWS = (
    ('DE.01', 'Parcel and address', 'The sender hands over a parcel and the delivery address', 'EXT.01', 'F.1.1'),
    ('DE.02', 'Delivery notice', 'The recipient is told the delivery window', 'F.3.1', 'EXT.02'),
    ('DE.03', 'Signature', 'The recipient signs for the parcel', 'EXT.02', 'F.3.2'),
    ('DE.04', 'Labelled parcel', 'The labelled parcel with its checked address', 'F.1.2', 'F.2.1'),
    ('DE.05', 'Invoice', 'The sender receives the invoice', 'F.4.1', 'EXT.01'),
    ('DE.06', 'Proof of delivery', 'Signature, time and place of delivery', 'F.3.2', 'F.4.1'),
)
ARROWS = (
    ('A001', 'F.1.1', 'F.1.2', 'label printed'),
    ('A002', 'F.1.2', 'F.2.1', 'address valid'),
    ('A003', 'F.2.1', 'F.1.2', 'address rejected, ask sender'),
    ('A004', 'F.2.1', 'F.3.1', 'route assigned'),
    ('A005', 'F.2.2', 'F.3.1', 'damaged, return to sender'),
    ('A006', 'F.3.1', 'F.2.1', 'delivery failed, re-route'),
    ('A007', 'F.3.1', 'F.3.2', 'delivered'),
    ('A008', 'F.3.2', 'F.4.1', 'proof recorded'),
)
NEW_ARROWS = (
    ('A009', 'F.1.1', 'F.4.1', 'parcel accepted, open account'),
    ('A010', 'F.3.2', 'F.2.1', 'signature refused'),
)
EXTERNALS = (
    ('F.1', 'Sender', 'inbound', 'Parcel and address', 'F.1.1', 'DE.01'),
    ('F.3', 'Recipient', 'outbound', 'Delivery notice', 'F.3.1', 'DE.02'),
    ('F.3', 'Recipient', 'inbound', 'Signature', 'F.3.2', 'DE.03'),
    ('F.4', 'Sender', 'outbound', 'Invoice', 'F.4.1', 'DE.05'),
)
DIRECT = types.MappingProxyType({('F.1', 'F.2'): 'DE.04', ('F.3', 'F.4'): 'DE.06'})
ROWS = (
    ('function', 'F.1.1', "The label is printed with another parcel's tracking code.", 'Two intake stations share one print queue.', 'Two parcels carry one code and one of them cannot be traced.', 3, 2, 3),
    ('function', 'F.1.2', 'The address check accepts an address with no street number.', 'The check validates the postcode only.', 'The driver cannot find the door and the parcel returns to the depot.', 2, 3, 3),
    ('function', 'F.2.1', 'A parcel is routed to the wrong depot zone.', 'The zone table is out of date after a boundary change.', 'The parcel arrives a day late.', 2, 2, 3),
    ('function', 'F.2.2', 'A damaged parcel is released for delivery.', 'The hold flag is cleared when the parcel is rescanned.', 'The recipient receives broken goods.', 3, 2, 4),
    ('function', 'F.3.1', 'The driver marks a parcel delivered at the wrong address.', 'The handheld accepts a scan away from the delivery point.', 'The parcel is lost and the sender disputes it.', 4, 2, 4),
    ('function', 'F.3.2', 'Proof of delivery is saved against the wrong parcel.', 'The signature screen keeps the previous parcel selected.', 'The sender cannot prove who received the parcel.', 3, 2, 4),
    ('function', 'F.4.1', 'The sender is invoiced twice for one parcel.', 'A retry after a timeout creates a second invoice.', 'The sender pays twice and asks for a refund.', 3, 2, 3),
    ('interface', 'IF-01', 'Sort receives a labelled parcel whose address check has not finished.', 'The parcel leaves intake when the label prints, before the check returns.', 'Sort routes a parcel that may have a bad address.', 2, 3, 3),
    ('interface', 'IF-02', 'A rejected address never returns to intake.', 'The rejection is logged in Sort and no task is raised for intake.', 'The parcel sits unrouted and the sender is never asked.', 3, 2, 4),
    ('interface', 'IF-03', 'Deliver receives a route for a parcel that is not on the van.', 'The route is assigned before the loading scan.', 'The driver searches for a parcel that is still in the depot.', 2, 3, 2),
    ('interface', 'IF-04', 'A failed delivery is re-routed to the same closed address.', 'The re-route request carries no reason for the failure.', 'The parcel fails again and arrives days late.', 2, 3, 3),
    ('interface', 'IF-05', 'Billing receives proof of delivery for a parcel that was returned.', 'Proof is sent when the driver closes the stop, whatever the outcome.', 'The sender is billed for a delivery that did not happen.', 3, 2, 3),
    ('data_flow', 'DE.01', "The sender's address is stored against another sender's account.", 'Intake matches the sender by company name, not by account id.', 'A parcel and its invoice go to the wrong business.', 4, 1, 4),
    ('data_flow', 'DE.02', "The delivery notice goes to a previous recipient's phone number.", 'The notice reuses the last number held for that address.', 'A stranger learns when a parcel arrives.', 4, 4, 4),
    ('data_flow', 'DE.03', 'A signature is accepted from someone who is not the recipient.', 'The handheld takes any mark as a signature.', 'The parcel is handed to the wrong person.', 3, 3, 4),
    ('data_flow', 'DE.05', 'The invoice is sent before the parcel is delivered.', 'Invoicing runs on a nightly schedule, not on proof of delivery.', 'The sender is charged for work that is not done.', 2, 2, 2),
)
BANDS = ((15, 'HIGH'), (9, 'MEDIUM HIGH'), (5, 'MEDIUM'), (3, 'MEDIUM LOW'), (1, 'LOW'))


def group(function):
    return '.'.join(function.split('.')[:2])


def _build_interfaces(arrows):
    cells = {}
    for arrow_id, source, target, label in arrows:
        pair = (group(source), group(target))
        if pair[0] != pair[1]:
            cells.setdefault(pair, []).append({'from_function': source, 'to_function': target, 'arrow_ids': [arrow_id], 'labels': [label], 'level': 'leaf', 'gate_conditions': []})
    interfaces, order = [], [g for g, _ in GROUPS]
    for pair in sorted(cells, key=lambda p: (order.index(p[0]), order.index(p[1]))):
        flow = DIRECT.get(pair)
        name = next(f[1] for f in FLOWS if f[0] == flow) if flow else cells[pair][0]['labels'][0]
        interfaces.append({
            'id': f'IF-{len(interfaces) + 1:02}', 'from': pair[0], 'to': pair[1], 'name': name, 'data': name,
            'protocol': 'Functional exchange. Transport not specified.', 'evidence_kind': 'direct' if flow else 'control',
            'source_flow_ids': [flow] if flow else [], 'control': cells[pair], 'records': [],
            'direct': [{'id': flow, 'name': name, 'from_function': next(f[3] for f in FLOWS if f[0] == flow), 'to_function': next(f[4] for f in FLOWS if f[0] == flow)}] if flow else [],
        })
    return interfaces


def chart(arrows, stamp):
    interfaces = _build_interfaces(arrows)
    by_pair = {(i['from'], i['to']): i['id'] for i in interfaces}
    return {
        '_schema': 'n2_chart.v1', 'project_id': 'parcel', 'project_name': 'Parcel service', 'synthesized_at': stamp,
        'subsystems': [{'id': g, 'name': n} for g, n in GROUPS], 'interfaces': interfaces,
        'external_interfaces': [{'id': f'EXT-{k + 1:02}', 'subsystem': s, 'external_actor': actor, 'direction': d, 'name': name, 'function': fn, 'source_flow_id': flow, 'data': next(f[2] for f in FLOWS if f[0] == flow)} for k, (s, actor, d, name, fn, flow) in enumerate(EXTERNALS)],
        'control_loops': [{'id': 'CL-1', 'name': 'Re-route after a failed delivery', 'route': ['F.2', 'F.3', 'F.2'], 'hops': [by_pair[('F.2', 'F.3')], by_pair[('F.3', 'F.2')]], 'witness_arrows': ['A004', 'A006']}],
        'system_flows': [{'id': 'SF-1', 'name': 'Accept, sort, deliver and bill', 'route': ['F.1', 'F.2', 'F.3', 'F.4'], 'hops': [by_pair[('F.1', 'F.2')], by_pair[('F.2', 'F.3')], by_pair[('F.3', 'F.4')]]}],
        'arrow_ledger': [{'id': a, 'from': s, 'to': t, 'label': label, 'cells': [by_pair[(group(s), group(t))]] if group(s) != group(t) else []} for a, s, t, label in arrows],
        'flow_ledger': [{'flow_id': f[0], 'name': f[1]} for f in FLOWS], 'status': 'data_checked', 'ready': False,
    }


def _write(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def _ffbd_doc(arrows):
    return {
        '_schema': 'module-3.ffbd.v1', 'system_name': 'Parcel service',
        'functions': [{'id': g, 'name': n, 'delves_to': g + '.0'} for g, n in GROUPS] + [{'id': i, 'name': n} for i, n in FUNCTIONS],
        'arrows': [{'from': s, 'to': t, 'kind': 'precedes', 'label': label} for _, s, t, label in arrows],
    }


def _scales_doc():
    return {
        '_schema': 'fmea_rating_scales.v1', 'version': 'parcel-2026-01',
        'baseline': 'Pilot in one city. About 300 parcels a day, 40 business senders, one depot. Label printing, address check and signature capture are built and tested. Nothing else is assumed.',
        'severity': {'1': 'Minor inconvenience, fixed the same day.', '2': 'A parcel is late or a sender is asked twice. Recoverable within days.', '3': 'A parcel goes to the wrong place, a sender is billed wrongly, or a core step is blocked.', '4': 'A parcel is lost, personal data reaches the wrong person, or money is taken that cannot be returned.'},
        'likelihood': {'1': 'Less than once a quarter.', '2': 'Between once a fortnight and once a quarter.', '3': 'Up to once a week.', '4': 'More than once a week.', '5': 'Several times a day.'},
        'detectability': {'1': 'The operator sees an error within one second.', '2': 'A dashboard alert fires within one minute.', '3': 'Visible in logs or a routine review within one day.', '4': 'Needs a targeted audit or a customer report.', '5': 'Silent. Found only by an outside party or an incident.'},
        'rpn': 'severity times likelihood', 'criticality_ranges': {'HIGH': [15, 20], 'MEDIUM HIGH': [9, 14], 'MEDIUM': [5, 8], 'MEDIUM LOW': [3, 4], 'LOW': [1, 2]},
    }


def _seed_register():
    return {
        '_schema': 'module-8.fmea-early.v1', '_output_path': 'fmea-early-v1.json',
        '_upstream_refs': {'ffbd': 'ffbd-v1.json', 'n2_matrix': 'n2-chart-v1.json', 'data_flows': 'data-flows-v1.json', 'rating_scales': 'rating-scales.json'},
        'produced_at': '2026-01-11T09:00:00Z', 'produced_by': 'parcel team', 'system_name': 'Parcel service', 'rating_scales_version': 'parcel-2026-01',
        'failure_modes': [{'id': f'FM.{k + 1:02}', 'target_ref': {'kind': kind, 'ref': ref}, 'failure_mode': mode, 'potential_cause': cause, 'potential_effect': effect, 'severity': s, 'likelihood': l, 'detectability': d, 'rpn': s * l, 'criticality_category': next(name for low, name in BANDS if s * l >= low), 'candidate_mitigation': []} for k, (kind, ref, mode, cause, effect, s, l, d) in enumerate(ROWS)],
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    _write('data-flows-v1.json', {'_schema': 'module-1.phase-2-5-data-flows.v1', 'entries': [{'id': i, 'name': n, 'description': d, 'source': s, 'sink': t, 'criticality': 'high'} for i, n, d, s, t in FLOWS], 'externals': {'EXT.01': 'Sender', 'EXT.02': 'Recipient'}})
    _write('decomposition-functions-v1.json', {'_schema': 'prd.decomposition-functions.v1', 'system_name': 'Parcel service', 'cut_approved': True, 'cut_approval_quote': 'Use these four groups.', 'groups': [{'id': g, 'name': n} for g, n in GROUPS], 'functions': [{'id': i, 'name': n, 'group': group(i)} for i, n in FUNCTIONS]})
    _write('ffbd-v1.json', _ffbd_doc(ARROWS))
    _write('ffbd-v1-newer.json', _ffbd_doc(ARROWS + NEW_ARROWS))
    older, newer = chart(ARROWS, '2026-01-10T09:00:00Z'), chart(ARROWS + NEW_ARROWS, '2026-01-17T09:00:00Z')
    _write('n2-chart-v1.json', older)
    _write('n2-chart-v1-newer.json', newer)
    _write('rating-scales.json', _scales_doc())
    register = _seed_register()
    _write('fmea-early-v1-on-older-n2.json', register)
    unrated = json.loads(json.dumps(register))
    for row in unrated['failure_modes'][:12]:
        for key in ('severity', 'likelihood', 'detectability', 'rpn', 'criticality_category'):
            row[key] = None
    unrated['failure_modes'] = unrated['failure_modes'][:12]
    _write('fmea-unrated-12-rows.json', unrated)
    (OUT / 'RULINGS.md').write_text('# Rulings\n\n| ID | Question | State | Provenance |\n|---|---|---|---|\n| D-1 | Depot count for the pilot | RULED | 2026-01-05: "one depot, we add the second after the pilot" |\n', encoding='utf-8')
    print(json.dumps({'older_cells': [(i['id'], i['from'], i['to'], [c['labels'][0] for c in i['control']]) for i in older['interfaces']], 'newer_cells': [(i['id'], i['from'], i['to'], [c['labels'][0] for c in i['control']]) for i in newer['interfaces']]}, indent=1))


if __name__ == '__main__':
    main()
