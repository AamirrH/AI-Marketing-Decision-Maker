"""Render numerical performance statements from actual delivery records."""
import re
from copy import deepcopy
from extract import unit
from metrics import measure
from feasibility import feasibility
from experiments import analyze, experiments, summary

TOKEN = re.compile(r'\[\[(delivery_\d+)\]\]')
NUMBER = re.compile(r'(?<![\w])\d')
IDS = re.compile(r'\b(?:delivery|ad|scope|arm|ab-test|outcome-report|secondary-report)_\d+\b')


def fact(e, x, d):
    r = e['request']
    m = measure(r,[d],unit(d,r,x))
    scope = d['scope']
    label = 'peer' if d['ad_source']=='peer' else ('eligible' if scope['eligible'] else 'ineligible')
    p,s = m['primary'],m['secondary']
    count = m['qualifying_outcomes']
    result = 'unconfirmed' if count is None else str(count)
    primary = f"{p['value']} {p['unit']}" if p['value'] is not None else p['status']
    secondary = (f"{s['numerator']}/{s['denominator']} ({s['value']}%)"
                 if s['status']=='confirmed' else s['status'])
    text = (f"{scope['region']} ({label}, {d['scope_id']}, {d['ad_id']}, {d['delivery_id']}) "
            f"spent USD {m['spend_usd']} with {result} {r['success_event']} outcomes, "
            f"{p['name']} {primary} and {s['name']} {secondary}.")
    return text, [d['scope_id'],d['delivery_id'],*m['source_ids']]


def rollout(e, locked):
    """Construct a cited summary from locked amounts and scope-level volume leaders."""
    from collections import defaultdict
    metrics = defaultdict(list)
    for m in locked['decision_metrics_json']:
        metrics[m['scope']['scope_id']].append(m)
    amounts = {(a['scope']['scope_id'],a['ad_variant_id']):a['allocation_usd']
               for a in locked['allocations_json']}
    scopes = {s['scope_id']:s for s in e['scopes']}
    lines, ids = [], set()
    for sid, group in metrics.items():
        if not scopes[sid]['eligible']:
            continue
        top = max((m['qualifying_outcomes'] for m in group if m['qualifying_outcomes'] is not None),default=None)
        for m in group:
            aid = m['ad_variant_id']
            amount = amounts.get((sid,aid))
            n = m['qualifying_outcomes']
            s = m['secondary']
            leader = bool(top and n==top)
            if amount is None and not (leader and s['meets_limit'] is not True):
                continue
            status = 'passes' if s['meets_limit'] else 'fails'
            rate = (f"{s['numerator']}/{s['denominator']} ({s['value']}%) {status}"
                    if s['status']=='confirmed' and s['value'] is not None else s['status'])
            action = f"Book USD {amount:g}" if amount else 'Do not book'
            label = ' (most confirmed outcomes)' if leader else ''
            count = f'{n} confirmed outcomes' if n is not None else 'unconfirmed outcomes'
            lines.append(f"{scopes[sid]['region']} {aid}{label} had {count}. "
                         f"{s['name']} {rate} against {s['operator']} {s['limit']:g}%. {action}.")
            ids.update([sid,*m['source_ids']])
            ids.update(d['delivery_id'] for d in e['deliveries']
                       if (d['scope_id'],d['ad_id'])==(sid,aid))
    total = round(sum(amounts.values()),2)
    lines.append(f"USD {total:g} allocated, USD {locked['unallocated_budget_usd']:g} remaining.")
    return ' '.join(lines), sorted(ids)


def template(e, locked, x=None):
    """Only verified facts survive an unusable narrative."""
    text, keys = rollout(e,locked)
    if x and x.get('audit_deliveries'):
        by_id = {d['delivery_id']:d for d in e['deliveries']}
        keys = set(keys)
        for delivery_id in x['audit_deliveries']:
            sentence,ids = fact(e,x,by_id[delivery_id])
            text += ' '+sentence
            keys.update(ids)
        keys = sorted(keys)
    if not keys:
        keys = sorted({m['scope']['scope_id'] for m in locked['decision_metrics_json']})
    return dict(rationale=text+' Reassess when confirmed performance, eligibility or capacity changes.',
                evidence_refs_json=[dict(source_id=k,detail='Rollout evidence') for k in keys],
                creative_recommendations_json=[],comparisons_json=[])


def ground(e,x,args,locked=None):
    out = deepcopy(args)
    rows = {d['delivery_id']:d for d in e['deliveries']}
    refs = out['evidence_refs_json']
    cited = {a['source_id'] for a in refs}
    def render(text, source=None, comparison=None):
        if not isinstance(text,str):
            raise ValueError('expected prose')
        pieces = []
        for part in re.split(r'(?<=[.!?])\s+|\n+',text.strip()):
            token = TOKEN.fullmatch(part.rstrip('.'))
            if token:
                d = rows[token[1]]
                sentence, ids = fact(e,x,d)
                if source and source not in ids:
                    raise ValueError('citation belongs to another measurement')
                if comparison and not any(t['comparison_id']==comparison for t in d['ab_tests']):
                    raise ValueError('delivery outside comparison')
                for key in ids:
                    if key not in cited:
                        refs.append(dict(source_id=key,detail='Source for '+d['delivery_id']))
                        cited.add(key)
                pieces.append(sentence)
            else:
                if '[[' in part or NUMBER.search(IDS.sub('',part)):
                    raise ValueError('Use qualitative prose only. Cite the delivery via source_id.')
                pieces.append(part)
        return ' '.join(pieces)
    for ref in list(refs):
        ref['detail'] = render(ref['detail'],source=ref['source_id'])
    prose = render(out['rationale'])
    if locked is not None:
        sentence, keys = rollout(e,locked)
        # Only explicitly cited deliveries receive a detailed measurement sentence.
        details = []
        for key in sorted(cited.intersection(rows).union(x.get('audit_deliveries',[]))):
            text, ids = fact(e,x,rows[key])
            if text not in prose:
                details.append(text)
                keys.extend(ids)
        out['rationale'] = ' '.join([sentence,*details,prose])
        for key in sorted(set(keys)-cited):
            refs.append(dict(source_id=key,detail='Rollout evidence for '+key))
            cited.add(key)
    else:
        out['rationale'] = prose
    for a in out['comparisons_json']:
        if a['status']=='proposed':
            for key,value in feasibility(e,locked['unallocated_budget_usd']).items():
                if key in a and a[key]!=value:
                    raise ValueError('incorrect '+key)
                a[key] = value
        if a['status']=='analyzed':
            cid = a['comparison_id']
            arms = experiments(e['deliveries']).get(cid)
            if not arms or len(arms)<2 or sorted(a['arms'])!=sorted(arms):
                raise ValueError('include each visible experimental arm exactly once')
            test = analyze(e['request'],cid,arms,x)
            a['finding'] = summary(test)+' '+render(a['finding'],comparison=cid)
            for arm in test['arms']:
                for part in arm['deliveries']:
                    for key in [cid,part['delivery_id'],*part['metrics']['source_ids']]:
                        if key not in cited:
                            refs.append(dict(source_id=key,detail='Evidence for '+cid))
                            cited.add(key)
    for a in out['creative_recommendations_json']:
        a['reason'] = render(a['reason'])
    return out
