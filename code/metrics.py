"""Reconstruct cumulative snapshots before pooling comparable deliveries."""
from math import floor
from evidence import groups


def latest(rows):
    if not rows:
        return {}
    last = rows[-1]
    if len(rows) > 1 and rows[-2]['reported_on'] == last['reported_on']:
        return {}
    return last


def status(rows, fields, date):
    if not rows or not all(rows):
        return 'unavailable'
    if any((x['settles_on'] or date) > date or any(x[k] is None for k in fields)
           for x in rows):
        return 'pending'
    return 'confirmed'


def measure(r, ds, unit_value=None, projection=None):
    outcomes = [latest([x for x in d['outcome_reports'] if x['stage'] == 'outcome'
                        and x['event'] == r['success_event']]) for d in ds]
    reviews = [latest([x for x in d['secondary_reports']
                       if x['metric'] == r['secondary_metric']]) for d in ds]
    ps = status(outcomes, ['count'], r['as_of'])
    ss = status(reviews, ['numerator', 'denominator'], r['as_of'])
    if len({x.get('measurement_definition') for x in outcomes} - {None}) > 1:
        ps = 'unavailable'
    if len({x.get('window_days') for x in reviews}) > 1:
        ss = 'partial_window'
    n = sum(x['count'] for x in outcomes) if ps == 'confirmed' else None
    num = den = rate = passes = None
    limit, op = float(r['secondary_limit_pct']), r['secondary_operator']
    if ss == 'confirmed':
        num = sum(x['numerator'] for x in reviews)
        den = sum(x['denominator'] for x in reviews)
        if den:
            rate = 100 * num / den
            passes = rate <= limit if op == '<=' else rate >= limit
        else:
            ss = 'unavailable'
    spend = round(sum(d['spend_usd'] for d in ds), 2)
    obj = r['objective']
    value = None
    extra = {}
    if n is not None:
        if obj == 'cost_per_outcome':
            value = spend / n if n else None
        elif obj == 'max_confirmed_outcomes':
            value = n
        elif unit_value is not None:
            amount, count = spend, n
            if projection is not None and spend:
                amount, count = projection, floor(projection * n / spend)
                extra['projected_outcomes'] = count
                ps = 'projected'
            value = count * (unit_value - float(r['incentive_cost_usd'] or 0)) - amount
        if value is None:
            ps = 'unavailable'
    return dict(ad_variant_id=ds[0]['ad_id'], scope=dict(scope_id=ds[0]['scope_id']),
                spend_usd=spend, qualifying_outcomes=n,
                primary=dict(name=obj, value=None if value is None else round(value, 2),
                             unit='count' if obj.startswith('max') else 'USD', status=ps),
                secondary=dict(name=r['secondary_metric'], value=None if rate is None else round(rate, 2),
                               unit='percent', status=ss, limit=limit, operator=op,
                               meets_limit=passes, numerator=num, denominator=den),
                source_ids=[x['report_id'] for x in outcomes + reviews if x], **extra)


def placements(e):
    return groups([d for d in e['deliveries'] if d['ad_source'] == 'campaign'],
                  'scope_id', 'ad_id')
