"""Descriptive arm comparisons from visible campaign deliveries."""
import re
from collections import defaultdict
from extract import unit
from metrics import latest, measure

RISKS = {
    'subject overlap': r'cannot clear .*overlap|already exposed|repeat shoppers',
    'unlinked subjects': r'unlinked|cannot be joined|no cross-list',
    'post-assignment changes': r'refill|replenish|audience expansion|replacements? (?:were )?added',
    'open checks': r'still open|unresolved|pending reconciliation',
}


def experiments(rows):
    tests = defaultdict(lambda: defaultdict(list))
    for d in rows:
        if d['ad_source']=='campaign':
            for t in d['ab_tests']:
                tests[t['comparison_id']][t['arm_id']].append((d,t))
    return tests


def analyze(r, cid, arms, x):
    result, warnings, fixed, changed = [], set(), set(), set()
    if len(arms)<2:
        warnings.add('incomplete comparison')
    for aid, pairs in sorted(arms.items()):
        parts, keys, methods = [], set(), []
        for d,t in pairs:
            methods.append(t['assignment_method'])
            fixed.add(t['held_fixed'])
            changed.add(t['changed_element'])
            price = unit(d,r,x)
            outcome = latest([v for v in d['outcome_reports'] if v['stage']=='outcome'
                              and v['event']==r['success_event']])
            review = latest([v for v in d['secondary_reports'] if v['metric']==r['secondary_metric']])
            keys.add((d['scope_id'],d['ad_id'],price,outcome.get('measurement_definition'),
                      review.get('window_days')))
            parts.append(dict(delivery_id=d['delivery_id'],scope=d['scope'],reported_on=t['reported_on'],
                              delivery_date=d['delivery_date'],metrics=measure(r,[d],price)))
        risks = [label for label,pattern in RISKS.items()
                 if any(re.search(pattern,m,re.I) for m in methods)]
        if len(keys)>1:
            risks.append('incompatible placement, value or measurement')
        if len({p['delivery_id'] for p in parts})!=len(parts):
            risks.append('duplicate assignment')
        if len(parts)>1 and not all(re.search(
                r'disjoint subjects|passed deduplication|randomized share|preassigned',m,re.I)
                for m in methods):
            risks.append('pooling not established')
        warnings.update(risks)
        metrics = parts[0]['metrics'] if len(parts)==1 else None
        if len(parts)>1 and not risks:
            metrics = measure(r,[d for d,_ in pairs],price)
        if any(p['metrics'][k]['status']!='confirmed' for p in parts for k in ('primary','secondary')):
            warnings.add('unconfirmed metrics')
        result.append(dict(arm_id=aid,assignment_method=methods,deliveries=parts,
                           metrics=metrics,pooled=len(parts)>1 and metrics is not None,
                           warnings=risks))
    return dict(comparison_id=cid,arms=result,changed_element=sorted(changed),
                held_fixed=sorted(fixed),warnings=sorted(warnings),
                interpretation='descriptive only' if warnings else 'review isolation before attribution')


def summary(test):
    lines = []
    for arm in test['arms']:
        parts = arm['deliveries']
        rows = [(', '.join(p['delivery_id'] for p in parts),arm['metrics'])] if arm['metrics'] else [
            (p['delivery_id'],p['metrics']) for p in parts]
        for ids,m in rows:
            p,s = m['primary'],m['secondary']
            value = p['status'] if p['value'] is None else str(p['value'])
            rate = s['status'] if s['value'] is None else (
                f"{s['numerator']}/{s['denominator']} ({s['value']}%, "
                f"{'passes' if s['meets_limit'] else 'fails'})")
            n = m['qualifying_outcomes']
            lines.append(f"{arm['arm_id']} ({ids}) spent USD {m['spend_usd']} with "
                         f"{n if n is not None else 'unconfirmed'} outcomes, "
                         f"{p['name']} {value}, {s['name']} {rate}.")
    if test['warnings']:
        lines.append('Descriptive only due to '+', '.join(test['warnings'])+'.')
    return ' '.join(lines)
