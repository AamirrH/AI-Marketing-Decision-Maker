from feasibility import feasibility
from experiments import analyze, experiments, summary
from extract import active


def comparisons(e, x, plan):
    out = []
    for cid, arms in experiments(e['deliveries']).items():
        test = analyze(e['request'],cid,arms,x)
        out.append(dict(status='analyzed', comparison_id=cid, arms=sorted(arms),
                        varied=test['changed_element'], held_fixed=test['held_fixed'],
                        finding=summary(test)))
    if x['test'] or feasibility(e,plan['unallocated_budget_usd']):
        test = dict(status='proposed', comparison_id=None,
                    arms=['current copy', 'qualifying action first'],
                    varied=['opening line'], held_fixed=['offer','placement','audience','spend','CTA'],
                    decision_rule='Switch only if settled '+e['request']['objective']+
                    ' improves and '+e['request']['secondary_metric']+' stays within the limit.')
        test.update(feasibility(e,plan['unallocated_budget_usd']))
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
