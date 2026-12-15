"""Execute a validated request plan against a case-bound evidence snapshot."""
import json
from extract import unit, active
from metrics import measure
from media import require
from planning import allocate, rules
from allocate import decide
from feasibility import feasibility
from plan_language import validate, transform, value


def flat(d):
    return {**d['scope'], **{k:v for k,v in d.items() if k!='scope' and not isinstance(v,list)}}


def measured(t,rows,level,eligible):
    require(level in ('placement','delivery'),'metric level')
    grouped = {}
    ids = {r['delivery_id'] for r in rows}
    for d in t.rows:
        if d['delivery_id'] in ids and (not eligible or d['scope']['eligible']):
            key = (d['scope_id'],d['ad_id']) if level=='placement' else d['delivery_id']
            grouped.setdefault(key,[]).append(d)
    x = rules(t.e,[],None)
    output = []
    for ds in grouped.values():
        d = ds[0]
        m = measure(t.r,ds,unit(d,t.r,x))
        p,b = m['primary'],m['secondary']
        base = flat(d) if level=='delivery' else dict(d['scope'],ad_id=d['ad_id'],ad_source=d['ad_source'])
        output.append(dict(base,delivery_ids=[v['delivery_id'] for v in ds],
            spend_usd=m['spend_usd'],qualifying_outcomes=m['qualifying_outcomes'],
            primary=p['value'],primary_status=p['status'],secondary_pct=b['value'],
            secondary_status=b['status'],passes=b['meets_limit'],source_ids=m['source_ids'],
            numerator=b['numerator'],denominator=b['denominator'],limit=active(d,t.r)))
    return output


def inspect(t,rows,s,env,history):
    lo,hi = [value(s.get(k),{},env) for k in ('start_ms','end_ms')]
    require((lo is hi is None) or (type(lo) in (int,float) and type(hi) in (int,float)
            and 0<=lo<hi),'original time interval')
    ids = {k for r in rows for k in r.get('delivery_ids',[r.get('delivery_id')])}
    ds = [d for d in t.rows if d['delivery_id'] in ids]
    if s.get('review'):
        review = [d['delivery_id'] for d in ds if d['scope']['eligible'] and d['ad_source']=='campaign']
        require(len(set(review).union(t.reviews))<=4,'narrow clearance to four deliveries')
        if review:
            result = t.review_creative(review)
            history.append(dict(action=dict(tool='review_creative',args=dict(delivery_ids=review)),result=result))
    out = []
    for d in ds:
        media = t.media(d['ad_id'])
        if lo is not None:
            media = {path:dict(desc,segments=[a for a in desc['segments']
                     if a['start']*1000<hi and a['end']*1000>lo])
                     for path,desc in media.items() if 'segments' in desc}
        out.append(dict(ad_id=d['ad_id'],delivery_id=d['delivery_id'],copy=d['ad_copy'],
            cta=d['cta'],media=media,review=t.reviews.get(d['delivery_id']),
            segments=[v for v in d['video_segment_metrics'] if lo is None or
                      (v['segment_start_ms']<hi and v['segment_end_ms']>lo)]))
    return out


def execute_plan(t,plan,history):
    env = validate(plan,t.r,t.e['brief'])
    tables,kinds,ordered = {},{},set()
    locked = None
    consumed = {s.get('from') for s in plan['steps']}
    memory = {}
    audit_ids = set()
    for step in plan['steps']:
        s = dict(step)
        for k in ('where','expression','constraints'):
            if isinstance(s.get(k),str) and s[k].lstrip().startswith('['):
                s[k] = json.loads(s[k])
        op,key,src = s['op'],s['id'],s.get('from')
        rows,kind = tables.get(src),kinds.get(src)
        event = dict(action=dict(tool=op,args=step))
        if op=='retrieve':
            kind = s['source']
            if kind=='scopes':
                result = t.scopes()
            elif kind in ('deliveries','peers'):
                ds = t.peers() if kind=='peers' else t.evidence(include_ineligible=s.get('include_ineligible',True))
                result = [flat(d) for d in ds]
            else:
                raise ValueError('source must be scopes, deliveries or peers')
        elif op=='compute_metrics':
            require(kind in ('deliveries','peers'),'measure delivery rows')
            result = measured(t,rows,s['level'],s.get('eligible_only',False))
            kind = 'peer_metrics' if kind=='peers' else s['level']
        elif op=='inspect_creative':
            require(kind in ('deliveries','peers','delivery','placement','peer_metrics'),'creative source')
            result = inspect(t,rows,s,env,history)
            kind = 'analysis'
        elif op=='analyze_experiment':
            require(kind in ('deliveries','delivery','placement'),'experiment source')
            ids = {k for r in rows for k in r.get('delivery_ids',[r.get('delivery_id')])}
            result = [t.analyze_test(cid) for cid,arms in t.tests().items()
                      if any(a['delivery_id'] in ids for a in arms)]
            kind = 'analysis'
        elif op=='allocate':
            require(kind=='placement','allocate from campaign placement metrics only')
            t.scopes()
            t.evidence(include_ineligible=True)
            choices = [dict(scope_id=r['scope_id'],ad_id=r['ad_id']) for r in rows]
            if any(u['affects_funding'] for u in plan['unresolved_requirements']):
                choices = []
            x,_ = allocate(t,s.get('constraints'),choices if src in ordered else None)
            if audit_ids:
                x['audit_deliveries'] = sorted(audit_ids)
            x['allowed'] = choices
            locked = decide(t.e,x)
            result = [locked]
            kind = 'booking'
        elif op=='simulate':
            if s['mode']=='test':
                require(kind=='booking','test after allocation')
                result = [feasibility(t.e,locked['unallocated_budget_usd'])]
            else:
                require(s['mode']=='forecast' and kind in ('placement','delivery'),'forecast source')
                result = [dict(r,status='projected') for r in transform(s,rows,tables,env)]
            kind = 'analysis'
        else:
            result = transform(s,rows,tables,env)
            if op in ('select','aggregate'):
                kind = 'analysis'
            elif op=='rank' or src in ordered:
                ordered.add(key)
        require(len(result)<=1000,'too many result rows')
        tables[key],kinds[key] = result,kind
        event['result'] = result if op!='allocate' else dict(locked,allocated_usd=round(sum(
            a['allocation_usd'] for a in locked['allocations_json']),2))
        history.append(event)
        if kind=='delivery' and key not in consumed and op=='filter':
            audit_ids.update(row['delivery_id'] for row in result)
        if op!='allocate' and (key not in consumed or op in ('inspect_creative','analyze_experiment','simulate')):
            memory[key] = result
    return x,locked,memory
