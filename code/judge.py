"""Optional bounded model stages. Numerical decisions remain in Python."""
import json
import re
from media import ask, require
from verify import sources


def interpret(e, x, calls, cache):
    prompt = """Read the request and brief. Return an object with arrays markets, excluded
    (only explicit closed scope or ad IDs), comparisons, languages, windows, conflicts,
    deductions, contributions (objects ad_id, value, published_on, effective_on),
    cleared (list of delivery IDs in manual whose active creative requirements are
    demonstrably satisfied by the supplied assets and exact playback window, omit uncertain ones),
    counting_rule string, booleans forecast, uncertainty, test, creative, and test_terms
    object (prices, fees, result date). Check claims against visible evidence. Flag conflicts
    with structured fields, which take precedence. Never compute or infer missing prices."""
    ids = sources(e)
    def validate(a):
        for k in 'markets cleared excluded comparisons languages windows conflicts deductions contributions'.split():
            require(isinstance(a[k],list),k)
        require(set(a['cleared'])<=set(x['manual']), 'creative clearance')
        require(set(a['excluded'])<=ids, 'excluded')
        for k in ('forecast','uncertainty','test','creative'):
            require(type(a[k]) is bool,k)
        require(isinstance(a['counting_rule'],str) and isinstance(a['test_terms'],dict),'terms')
        for term in a['contributions']:
            require(term['ad_id'] in ids and isinstance(term['value'],(int,float))
                    and all(re.fullmatch(r'\d{4}-\d\d-\d\d',term[k]) for k in
                            ('published_on','effective_on')), 'dated terms')
    paths = {p for d in e['deliveries'] for p in (d['media_path'] or '').splitlines() if p}
    obj = ask(calls,'extract',prompt,dict(evidence=e, manual=x['manual'],
              media={p:cache[p]['description'] for p in paths}),validate)
    if obj:
        for term in obj['contributions']:
            if max(term['published_on'],term['effective_on'])<=e['request']['as_of']:
                x['values'].setdefault(term['ad_id'],term['value'])
        x.update(obj)
    return bool(obj)


def numbers(obj):
    return {float(n) for n in re.findall(r'(?<![\w.])\d+(?:\.\d+)?',json.dumps(obj))}


def review(e, plan, cache, calls):
    paths = {p for d in e['deliveries'] for p in (d['media_path'] or '').splitlines()}
    data = dict(evidence=e, decisions=plan, media={p:cache[p]['description'] for p in paths if p})
    ids = sources(e)
    prompt = """Judge comparisons using assignment method, changed element, held fixed,
    catalog, delivery dimensions and media. Reject overlap, replacement, unresolved checks
    and unjoinable subjects. Only credit isolated changes. Compare language to audience.
    Peer benchmarks require compatible goals, audience and windows. Return object with
    findings (object keyed by comparison ID, string verdicts), creative (array of
    ad_variant_id, element, proposed_change, reference, reason, source_id, citing exact
    copy, image detail or original video timestamp, scene/headline/CTA for new briefs),
    and proposal (object with arms, varied, held_fixed string arrays and decision_rule
    covering both metrics when test requested). Do not invent numbers or evidence."""
    def validate(a):
        require(isinstance(a['creative'],list) and isinstance(a['proposal'],dict),'proposal')
        for item in a['creative']:
            require(item['source_id'] in ids and (item['ad_variant_id'] is None or
                    item['ad_variant_id'] in ids) and all(item[k] for k in
                    ['element','proposed_change','reference','reason']), 'creative citation')
        for t in plan['comparisons_json']:
            if t['status']=='analyzed':
                require(isinstance(a['findings'][t['comparison_id']],str),'finding')
            else:
                for k in ['arms','varied','held_fixed']:
                    require(isinstance(a['proposal'][k],list) and a['proposal'][k]
                            and all(isinstance(v,str) for v in a['proposal'][k]),k)
                require(isinstance(a['proposal']['decision_rule'],str),'decision_rule')
        require(numbers(a)<=numbers(data),'unsupported numbers')
    result = ask(calls,'judge',prompt,data,validate)
    if result is None:
        return False
    for t in plan['comparisons_json']:
        if t['status']=='analyzed':
            t['finding'] += ' '+result['findings'][t['comparison_id']]
        else:
            t.update({k:result['proposal'][k] for k in ('arms','varied','held_fixed','decision_rule')})
    plan['creative_recommendations_json'] = result['creative']
    for item in result['creative']:
        plan['evidence_refs_json'].append(dict(source_id=item['source_id'],detail=item['reference']))
    def prose(a):
        require(isinstance(a['rationale'],str) and a['rationale'].strip()
                and numbers(a['rationale'])<=numbers(plan),'unsupported rationale')
    result = ask(calls,'explain','Return {rationale: short explanation of the decision, limits and what would change it}. Preserve computed amounts.',plan,prose)
    if result:
        plan['rationale'] = result['rationale']
    return bool(result)
