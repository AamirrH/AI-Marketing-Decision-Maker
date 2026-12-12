"""Recompute test costs independently of rollout funds and model prose."""
import calendar
import re
from datetime import date, timedelta
from math import ceil
from extract import active, number
from media import require

MONTH = r'(?:'+'|'.join(calendar.month_name[1:])+r') \d{1,2}'
DAY = r'(?:\d{4}-\d{2}-\d{2}|'+MONTH+r')'
PRICE = r'\$(\d+(?:\.\d+)?)(?: of media)?[ -](?:for each|per)[ -]arm'


def day(text, year):
    if '-' in text:
        return date.fromisoformat(text)
    month, n = text.split()
    return date(year,list(calendar.month_name).index(month.title()),int(n))


def feasibility(e, balance):
    r = e['request']
    q = r['question']
    terms = sorted({active(d,r).get('reason','') for d in e['deliveries']
                    if d['ad_source']=='campaign' and d['scope']['eligible']})
    text = q+' '+' '.join(terms)
    price = number(PRICE,text)
    slots = re.findall(r'(\w+) costs \$(\d+(?:\.\d+)?) total, ([^.]+)',text)
    if price is None and not slots:
        return {}
    allowance = number(r'Testing allowance.*?USD ([\d,]+)',e['brief'])
    fee = number(r'(?:one-time |setup is |setup fee of )\$(\d+(?:\.\d+)?)', text) or 0
    start = re.search(r'(?:test slot is|begins|start) ('+DAY+')',text,re.I)
    end = re.search(r'(?:by |review is on |the )('+DAY+r')(?= result deadline| readout|[.,? ]|$)',q,re.I)
    year = int(r['as_of'][:4])
    lag = re.search(r'allow (\d+|one|two|three|four|five|six|seven)(?: more)? days? after delivery',text,re.I)
    alternatives = []
    for label,total,details in slots or [('standard',2*price,text)]:
        cost = round(float(total)+fee,2)
        data = dict(estimated_cost_usd=cost,available_for_test_usd=balance,
                    fits_budget=cost<=balance and (allowance is None or cost<=allowance),
                    one_time_fee_usd=fee,shortfall_usd=round(max(0,cost-balance),2))
        if price is not None:
            data.update(media_per_arm_usd=price, affordable_per_arm_usd=round(max(0,balance-fee)/2,2))
        size = number(r'(?:book|takes|needs) (\d+)',details)
        capacity = number(r'(\d+) (?:available|approved unique users) per arm',details)
        daily = number(r'(\d+) (?:assigned )?per arm (?:per|each) day',details)
        if size:
            data['sample_size_per_arm'] = int(size)
            if capacity is not None:
                data.update(available_per_arm=int(capacity),fits_inventory=size<=capacity)
        if end:
            require(start and lag and daily and size,'missing test timing inputs')
            delay = lag[1].lower()
            days = int(delay) if delay.isdigit() else 'zero one two three four five six seven'.split().index(delay)
            deadline = day(end[1],year)
            result = day(start[1],year)+timedelta(days=ceil(size/daily)+days)
            data.update(delivery_days=ceil(size/daily),reporting_days=days,result_date=result.isoformat(),
                        result_deadline=deadline.isoformat(),fits_deadline=result<=deadline)
        if slots:
            data['slot'] = label
        alternatives.append(data)
    def rank(d):
        fits = all(v for k,v in d.items() if k.startswith('fits_'))
        return fits,d.get('sample_size_per_arm',0)
    best = max(alternatives,key=rank).copy()
    if slots:
        best.update(options=alternatives,selected_slot=best['slot'] if rank(best)[0] else None)
    return best


def validate_test(e,plan,test):
    for key in ('arms','varied','held_fixed'):
        items = test.get(key)
        require(isinstance(items,list) and items and all(isinstance(v,str) and v.strip() for v in items),
                'provide nonempty '+key)
    require(len(test['arms'])==2 and len({v.strip().lower() for v in test['arms']})==2,
            'two distinct arms required')
    require(not {v.strip().lower() for v in test['varied']}.intersection(
        v.strip().lower() for v in test['held_fixed']),'cannot vary and hold the same element fixed')
    rule = test.get('decision_rule')
    r = e['request']
    require(isinstance(rule,str) and r['objective'] in rule and r['secondary_metric'] in rule
            and re.search(r'improv|lower|higher|reduce|increase|decrease|exceed|better',rule,re.I)
            and re.search(r'limit|threshold|ceiling|floor|<=|>=',rule,re.I),
            'decision_rule must specify improvement on exact objective and guardrail on exact secondary metric')
    expected = feasibility(e,plan['unallocated_budget_usd'])
    for k in ('estimated_cost_usd','available_for_test_usd','fits_budget','fits_deadline',
              'result_date','sample_size_per_arm','options','selected_slot'):
        require((k in test)==(k in expected),'unexpected or missing '+k)
    for k,v in expected.items():
        require(k in test and test[k]==v and type(test[k]) is type(v),'incorrect '+k)
