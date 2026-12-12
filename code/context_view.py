"""Small model-facing views. The snapshot and tool events remain intact."""
from experiments import analyze, experiments, summary
from extract import active, unit
from metrics import placements, measure
from planning import rules


def metric(m):
    p, s = m['primary'], m['secondary']
    return dict(ad=m['ad_variant_id'], spend=m['spend_usd'], outcomes=m['qualifying_outcomes'],
                primary=p['value'], status=p['status'], secondary_pct=s['value'],
                secondary_status=s['status'], passes=s['meets_limit'],
                counts=[s['numerator'],s['denominator']], sources=m['source_ids'])


def excerpt(text):
    return text if len(text)<=160 else text[:157]+'...'


def media_view(description):
    if 'segments' in description:
        first = description['segments'][0]
        return dict(duration=description['duration'],opening={
            key:excerpt(value) if isinstance(value,str) else value for key,value in first.items()})
    return {k:excerpt(description[k]) for k in ('summary','text')}


def package(e, cache, x=None):
    r = e['request']
    x = x or rules(e,[],None)
    scopes = {s['scope_id']:dict(s,candidates=[]) for s in e['scopes']}
    ads = {}
    for (sid,aid),ds in placements(e).items():
        d = ds[0]
        limit = active(d,r)
        m = metric(measure(r,ds,unit(d,r,x)))
        m['deliveries'] = {v['delivery_id']:v['delivery_date'] for v in ds}
        segments = [seg for row in ds for seg in row['video_segment_metrics']]
        if segments:
            m['served_ms'] = {row['delivery_id']:[min(v['segment_start_ms'] for v in row['video_segment_metrics']),
                max(v['segment_end_ms'] for v in row['video_segment_metrics'])]
                for row in ds if row['video_segment_metrics']}
        if limit:
            m['limit'] = {k:v for k,v in limit.items() if k not in ('scope_id','ad_id')}
        gates = [k for k in m['deliveries'] if k in x['manual'] and k not in x['cleared']]
        if gates:
            m['needs_clearance'] = gates
        scopes[sid]['candidates'].append(m)
        if aid not in ads:
            paths = (d['media_path'] or '').splitlines()
            ads[aid] = dict(copy=d['ad_copy'],cta=d['cta'],
                            media=[media_view(cache[p]['description']) if p in cache
                                   else 'uncached' for p in paths if p])
    tests = {}
    for cid,arms in experiments(e['deliveries']).items():
        a = analyze(r,cid,arms,x)
        tests[cid] = dict(varied=a['changed_element'],held_fixed=a['held_fixed'],
                          findings=summary(a),assignment={v['arm_id']:v['assignment_method']
                                                         for v in a['arms']})
    return dict(scopes=list(scopes.values()),ads=ads,tests=tests)


def observation(name,result):
    if name=='compare_candidates':
        return [dict(metric(m),scope=m['scope']['scope_id'],reasons=m['reasons'],
                     preview=m['preview_usd']) for m in result]
    if name=='analyze_ab_test':
        return summary(result)
    if name=='get_ab_tests':
        return {cid:sorted({a['arm_id'] for a in rows}) for cid,rows in result.items()}
    if name in ('get_evidence','get_peer_evidence'):
        return [{k:v for k,v in d.items() if k not in ('campaign_id','brand','media_path')
                 and (name=='get_peer_evidence' or k not in ('scope','ad_copy','cta','limits','ab_tests'))}
                for d in result]
    if name=='review_creative':
        return {key:{k:v for k,v in item.items() if k!='source'} for key,item in result.items()}
    return result
