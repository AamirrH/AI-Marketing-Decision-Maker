"""Translate evidence-backed tool arguments into allocator inputs."""
import math
from clearance import required, apply
import re
from allocate import decide
from extract import active, number, safeguards, signed_terms
from media import require
from metrics import placements


def rules(e, constraints, ranking):
    r = e['request']
    options = placements(e)
    if ranking is not None:
        require(isinstance(ranking,list),'ranked_options list')
        pairs = [(v['scope_id'],v['ad_id']) for v in ranking]
        require(len(set(pairs))==len(pairs) and set(pairs)<=options.keys(),'invalid ranking')
    x = dict(**safeguards(r), excluded=[],
             manual=[d['delivery_id'] for d in e['deliveries'] if required(d,r)], cleared=[], ranked_options=ranking, constraints=constraints,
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
            require(c['id'] in re.findall(r'\b(?:scope|ad)_\d+\b',quote)
                    and re.search(r'exclud|closed|ineligible|do not (?:fund|book)|unavailable',quote,re.I),
                    'exclusion must name the excluded entity')
            x['excluded'].append(c['id'])
        elif kind=='block':
            require(x['block'] and re.search('no partial blocks|full-budget alternatives',quote,re.I),'indivisible booking required')
        else:
            v = c['value']
            require(type(v) in (int,float) and math.isfinite(v) and v>=0 and
                    v in [float(n) for n in re.findall(r'(?<![\w-])\d+(?:\.\d+)?',quote.replace(',',''))],
                    'numeric value must appear in quote')
            if kind=='minimum':
                require(v==x['minimum']==number(r'at least (\d+) confirmed outcomes',quote),
                        'minimum must match the evidence threshold')
            elif kind=='shared_cap':
                require(x['shared_cap']==v and set(c['ad_ids'])==set(x['shared_ads'])
                        and 'shared cap' in quote.lower() and '$'+format(v,'g') in quote,
                        'shared cap amount and membership must match current terms')
            elif kind=='unit_value':
                require(c['id'] in {a for _,a in options} and c['id'] in quote,'quote ad and value')
                require(x['values'].get(c['id'])==v and
                        signed_terms(dict(r,question=quote)).get(c['id'])==v,
                        'price must be paired with this ad in current contribution terms')
            else:
                raise ValueError('unsupported rule: calculate separately and explain')
    return x


def allocate(tools, constraints=None, ranked_options=None):
    tools.evidence()
    x = rules(tools.e, constraints or [], ranked_options)
    apply(x,tools.reviews)
    x['eligible_only'] = True
    return x, decide(tools.e,x)
