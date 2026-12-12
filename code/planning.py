"""Translate evidence-backed tool arguments into allocator inputs."""
import math
import re
from allocate import decide
from extract import active, number
from media import require
from metrics import placements


def rules(e, constraints, ranking):
    r = e['request']
    options = placements(e)
    if ranking is not None:
        require(isinstance(ranking,list),'ranked_options list')
        pairs = [(v['scope_id'],v['ad_id']) for v in ranking]
        require(len(set(pairs))==len(pairs) and set(pairs)<=options.keys(),'invalid ranking')
    x = dict(values={}, minimum=0, shared_ads=[], shared_cap=None, excluded=[],
             manual=[], cleared=[], block=False, ranked_options=ranking,
             brief_budget=number(r'Total budget.*?USD ([\d,]+)', e['brief']))
    texts = [r['question'],e['brief']]
    texts.extend(active(d,r).get('reason','') for d in e['deliveries'] if d['ad_source']=='campaign')
    for c in constraints:
        quote, kind = c['quote'],c['kind']
        require(len(quote.strip())>=8 and any(quote in text for text in texts),'quote exact source sentence')
        require(all(date<=r['as_of'] for date in re.findall(r'\d{4}-\d\d-\d\d',quote)),
                'future terms')
        if kind=='exclude':
            require(c['id'] in {v for pair in options for v in pair},'unknown exclusion')
            x['excluded'].append(c['id'])
        elif kind=='block':
            x['block'] = True
        else:
            v = c['value']
            require(type(v) in (int,float) and math.isfinite(v) and v>=0 and
                    v in [float(n) for n in re.findall(r'(?<![\w-])\d+(?:\.\d+)?',quote.replace(',',''))],
                    'numeric value must appear in quote')
            if kind=='minimum':
                x['minimum'] = max(v,x['minimum'])
            elif kind=='shared_cap':
                require(x['shared_cap'] is None and c['ad_ids'] and
                        set(c['ad_ids'])<={a for _,a in options},'one shared cap group')
                x.update(shared_cap=v,shared_ads=c['ad_ids'])
            elif kind=='unit_value':
                require(c['id'] in {a for _,a in options} and c['id'] in quote,'quote ad and value')
                x['values'][c['id']] = v
            else:
                raise ValueError('unsupported rule: calculate separately and explain')
    return x


def allocate(tools, constraints=None, ranked_options=None):
    require(all(d['delivery_id'] in tools.seen for d in tools.rows if d['ad_source']=='campaign'),
            'retrieve all client evidence before allocating')
    x = rules(tools.e, constraints or [], ranked_options)
    return x, decide(tools.e,x)
