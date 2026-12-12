import re
from collections import defaultdict
from extract import active, number
from metrics import measure


def comparisons(e, x, plan):
    tests = defaultdict(lambda: defaultdict(list))
    for d in e['deliveries']:
        for t in d['ab_tests']:
            tests[t['comparison_id']][t['arm_id']].append((d,t))
    out = []
    for cid, arms in tests.items():
        findings, changed, fixed = [], set(), set()
        for arm, pairs in arms.items():
            ds = [d for d,t in pairs]
            for d,t in pairs:
                changed.add(t['changed_element'])
                fixed.add(t['held_fixed'])
            m = measure(e['request'], ds)
            s = m['secondary']
            findings.append(f"{arm} ({', '.join(d['delivery_id'] for d in ds)}) spent "
                            f"${m['spend_usd']} for {m['qualifying_outcomes']} outcomes. "
                            f"{m['primary']['name']} {m['primary']['value']} ({m['primary']['status']}). "
                            f"{s['name']} {s['numerator']}/{s['denominator']} "
                            f"({s['value']}%, pass={s['meets_limit']}).")
        out.append(dict(status='analyzed', comparison_id=cid, arms=list(arms),
                        varied=sorted(changed), held_fixed=sorted(fixed),
                        finding=' '.join(findings)+' Descriptive only. Assignment validity requires review.'))
    q = e['request']['question']
    if x['test']:
        test = dict(status='proposed', comparison_id=None,
                    arms=['current copy', 'qualifying action first'],
                    varied=['opening line'], held_fixed=['offer','placement','audience','spend','CTA'],
                    decision_rule='Switch only if settled '+e['request']['objective']+
                    ' improves and '+e['request']['secondary_metric']+' stays within the limit.')
        price = number(r'\$([\d.]+)(?: of media)?[ -](?:for each|per)[ -]arm',q)
        if price:
            fee = number(r'one-time \$([\d.]+)',q) or 0
            cost = 2*price+fee
            left = plan['unallocated_budget_usd']
            test.update(estimated_cost_usd=cost, available_for_test_usd=left,
                        fits_budget=cost<=left and (x['allowance'] is None or cost<=x['allowance']))
        out.append(test)
    return out


def explain(e, x, plan):
    r = e['request']
    refs = {}
    for m in plan['decision_metrics_json']:
        sid, aid = m['scope']['scope_id'], m['ad_variant_id']
        refs[sid] = 'Audience eligibility and shared spending cap.'
        for key in m['source_ids']:
            refs[key] = f"Measurement for {aid} in {sid}."
        for d in e['deliveries']:
            if (sid,aid)==(d['scope_id'],d['ad_id']):
                refs[d['delivery_id']] = f"Historical spend for {aid} in {sid}."
                limit = active(d,r)
                if limit:
                    refs[limit['limit_id']] = 'Effective placement terms.'
    tests = comparisons(e,x,plan)
    for t in tests:
        if t['comparison_id']:
            refs[t['comparison_id']] = 'Arm membership and comparison design.'
    lines = []
    for a in plan['allocations_json']:
        m = next(m for m in plan['decision_metrics_json'] if m['scope']==a['scope']
                 and m['ad_variant_id']==a['ad_variant_id'])
        lines.append(f"Book {a['ad_variant_id']} in {a['scope']['scope_id']} at "
                     f"${a['allocation_usd']}. {r['objective']} is {m['primary']['value']} "
                     f"({m['primary']['status']}) and {r['secondary_metric']} is "
                     f"{m['secondary']['value']}% against {r['secondary_operator']} {r['secondary_limit_pct']}%.")
    if x['manual'] and not x['cleared']:
        lines.append('Verify the served creative against the active placement requirements before booking.')
    if not lines:
        lines.append('Hold rollout. No supported booking fits the available budget and evidence.')
    lines.append('Reconsider after updated clearance or settled qualifying results within the limit.')
    plan.update(rationale=' '.join(lines), comparisons_json=tests, creative_recommendations_json=[],
                evidence_refs_json=[dict(source_id=k,detail=v) for k,v in refs.items()])
