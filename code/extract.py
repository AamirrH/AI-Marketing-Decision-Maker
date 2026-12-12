import re


def active(d, r):
    return next((x for x in reversed(d['limits']) if x['effective_on'] <= r['as_of']), {})


def number(pattern, text):
    m = re.search(pattern, text, re.I)
    return float(m[1].replace(',', '')) if m else None


def extract(e):
    r = e['request']
    q = r['question']
    values = {}
    for sentence in re.split(r'(?<=\.)\s+', q):
        if any(x > r['as_of'] for x in re.findall(r'\d{4}-\d\d-\d\d', sentence)):
            continue
        for price, ad in re.findall(r'\$([\d.]+) (?:per [^$]*? )?for (ad_\d+)', sentence):
            values[ad] = float(price)
    shared = re.search(r'shared cap covers (ad_\d+) and (ad_\d+)', q, re.I)
    terms = [(date,float(v)) for date,v in re.findall(
        r'shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)',q,re.I)
             if date <= r['as_of']]
    return dict(shared_ads=list(shared.groups()) if shared else [],
                shared_cap=max(terms)[1] if terms else None,
                minimum=number(r'at least (\d+) confirmed outcomes',q) or 0,
                values=values, excluded=[], counting_rule=r['success_event'],
                forecast=bool(re.search('forecast|project whole|round down|rounding down', q, re.I)),
                test=bool(re.search('experiment|propose|test next|test slot|recommend a comparison|how would you test|test the|follow-up|per.arm', q, re.I)),
                creative=bool(re.search('creative|headline|opening|copy|video', q, re.I)),
                brief_budget=number(r'Total budget.*?USD ([\d,]+)', e['brief']),
                allowance=number(r'Testing allowance.*?USD ([\d,]+)', e['brief']),
                conflicts=[], comparisons=[], languages=[], windows=[])


def unit(d, r, x):
    signed = number(r'contribution (?:is |of )?\$([\d.]+)', active(d, r).get('reason', ''))
    if signed is not None:
        return signed
    return x['values'].get(d['ad_id'], float(r['outcome_value_usd']) if r['outcome_value_usd'] else None)
