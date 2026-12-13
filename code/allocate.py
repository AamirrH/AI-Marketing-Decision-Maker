from math import floor
from extract import active, unit
from metrics import measure, placements


def decide(e, x):
    r = e['request']
    funds = float(r['budget_usd'])
    remaining = min(funds, x['brief_budget'] if x['brief_budget'] is not None else funds)
    caps = {s['scope_id']: s['max_spend_usd'] if s['max_spend_usd'] is not None else funds
            for s in e['scopes']}
    shared = x['shared_cap'] if x['shared_cap'] is not None else funds
    candidates, metrics, allocations = [], [], []
    ranking = x.get('ranked_options')
    requested = {(a['scope']['scope_id'],a['ad_variant_id']):a['allocation_usd']
                 for a in x.get('requested_allocations',[])}
    block = x['block'] if 'block' in x else any(t in r['question'].lower() for t in ('no partial blocks', 'full-budget alternatives'))
    pool = e
    if x.get('eligible_only'):
        pool = dict(e, deliveries=[d for d in e['deliveries'] if d['scope']['eligible']])
    for (sid, aid), ds in placements(pool).items():
        d = ds[0]
        limit = active(d, r)
        cap = limit.get('max_spend_usd')
        cap = funds if cap is None else cap
        m = measure(r, ds, unit(d, r, x), cap if block else None)
        metrics.append(m)
        if 'allowed' in x and dict(scope_id=sid,ad_id=aid) not in x['allowed']:
            continue
        p = m['primary']
        n, spend = m['qualifying_outcomes'], m['spend_usd']
        if block and n and spend and r['objective'] == 'max_confirmed_outcomes':
            p.update(value=floor(cap*n/spend), status='projected')
        if any(a['delivery_id'] in x['manual'] and a['delivery_id'] not in x['cleared'] for a in ds):
            continue
        if (not d['scope']['eligible'] or sid in x['excluded'] or aid in x['excluded']
                or not m['secondary']['meets_limit'] or not n or n < x['minimum'] or not spend
                or not p['value'] or p['value'] < 0 or limit.get('remaining_capacity') == 0):
            continue
        if block and (not limit or cap > min(remaining, caps[sid])):
            continue
        score = n / spend
        if r['objective'] == 'net_value':
            score = p['value'] / (cap if block else spend)
        elif r['objective'] == 'max_confirmed_outcomes':
            score = floor(min(remaining, cap, caps[sid])*score)
        if ranking is not None:
            option = dict(scope_id=sid, ad_id=aid)
            if option not in ranking:
                continue
            score = -ranking.index(option)
        candidates.append((-score, sid, aid, cap))
    for _, sid, aid, cap in sorted(candidates):
        amount = min(remaining, caps[sid], cap, shared if aid in x['shared_ads'] else funds)
        if 'requested_allocations' in x:
            amount = min(amount, requested.get((sid,aid),0))
        if block and amount < cap:
            continue
        if amount > 0:
            allocations.append(dict(ad_variant_id=aid, scope=dict(scope_id=sid), allocation_usd=amount))
            remaining = round(remaining - amount, 2)
            caps[sid] = round(caps[sid]-amount,2)
            if aid in x['shared_ads']:
                shared = round(shared-amount,2)
            if block:
                break
    return dict(allocations_json=allocations, decision_metrics_json=metrics,
                unallocated_budget_usd=round(funds-sum(a['allocation_usd'] for a in allocations), 2))
