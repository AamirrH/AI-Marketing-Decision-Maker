import re
from collections import Counter
from extract import active, safeguards
from allocate import decide
from clearance import required, material
from experiments import experiments
from feasibility import validate_test


def sources(e):
    ids = {s['scope_id'] for s in e['scopes']}
    for d in e['deliveries']:
        ids.update([d['scope_id'], d['ad_id'], d['delivery_id']])
        for table, key in [('limits','limit_id'), ('outcome_reports','report_id'),
                           ('secondary_reports','report_id'), ('ab_tests','comparison_id'),
                           ('video_segment_metrics','segment_report_id')]:
            ids.update(x[key] for x in d[table])
    return ids


def check(e, x, plan):
    errors = []
    r = e['request']
    for field,expected in safeguards(r).items():
        if x.get(field)!=expected:
            errors.append('source mismatch: '+field)
    for k, v in decide(e, x).items():
        if plan[k] != v:
            errors.append('replay '+k)
    used = Counter()
    for a in plan['allocations_json']:
        sid, aid = a['scope']['scope_id'], a['ad_variant_id']
        d = next(d for d in e['deliveries'] if d['scope_id']==sid and d['ad_id']==aid)
        m = next(m for m in plan['decision_metrics_json'] if m['scope']==a['scope']
                 and m['ad_variant_id']==aid)
        for row in e['deliveries']:
            if (row['scope_id'],row['ad_id'])!=(sid,aid) or not (required(row,r) or row['delivery_id'] in x['manual']):
                continue
            review = x.get('reviews',{}).get(row['delivery_id'],{})
            if (review.get('approved') is not True or not review.get('evidence')
                    or review.get('source')!=material(row,r)):
                errors.append('missing verified creative clearance '+row['delivery_id'])
        v = a['allocation_usd']
        used[sid] += v
        cap = active(d,r).get('max_spend_usd')
        total = d['scope']['max_spend_usd']
        if (not d['scope']['eligible'] or v <= 0 or (cap is not None and v>cap)
                or (total is not None and used[sid]>total) or not m['secondary']['meets_limit']
                or m['secondary']['status']!='confirmed' or m['primary']['value'] is None):
            errors.append('invalid placement '+sid)
    if plan['unallocated_budget_usd']<0 or round(sum(used.values())+plan['unallocated_budget_usd'],2)!=float(r['budget_usd']):
        errors.append('budget')
    ids = sources(e)
    for row in plan['evidence_refs_json'] + plan['creative_recommendations_json']:
        if row['source_id'] not in ids:
            errors.append('unknown citation')
    for row in plan['comparisons_json']:
        if row['status']=='proposed':
            try:
                validate_test(e,plan,row)
            except ValueError as err:
                errors.append(str(err))
        if row['status']=='analyzed':
            arms = experiments(e['deliveries']).get(row['comparison_id'],{})
            if len(arms)<2 or sorted(row['arms'])!=sorted(arms):
                errors.append('unknown comparison or missing arms')
    return errors
