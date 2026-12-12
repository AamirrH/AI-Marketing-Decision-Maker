"""Bind clearance to delivered assets and effective instructions, never a model-supplied ID alone."""
from hashlib import sha256
import json
import re
from evidence import DATA
from extract import active
from media import ask, require


def required(d,r):
    if d['ad_source']!='campaign' or not d['scope']['eligible']:
        return False
    reason = active(d,r).get('reason','')
    return bool(re.search(
        r'trafficking handoff|video clearance|placement sign-off|artwork|pickup card|served cup|one image|'
        r'swipe inventory|silent graphic|talent window|consideration page|direct-booking|cleared render|'
        r'caption-only|participating shops can|provider-monitoring|must (?:show|display|include)|'
        r'requires? (?:a |the )?(?:visible|readable|image|video)',reason,re.I)
        or re.search(r'what can go live|inspect the served|inventory-approved|which .{0,30}can go live',
                     r['question'],re.I))


def material(d,r):
    paths = (d['media_path'] or '').splitlines()
    hashes = {}
    for name in paths:
        path = (DATA/name).resolve()
        require(path.is_relative_to(DATA/'media'),'invalid asset')
        hashes[name] = sha256(path.read_bytes()).hexdigest()
    segments = d['video_segment_metrics']
    window = [min(v['segment_start_ms'] for v in segments),
              max(v['segment_end_ms'] for v in segments)] if segments else None
    return dict(delivery_id=d['delivery_id'],ad_id=d['ad_id'],scope_id=d['scope_id'],
                limit=active(d,r),assets=hashes,copy=d['ad_copy'],cta=d['cta'],window_ms=window)


def descriptions_for(source,cache):
    descriptions = {}
    for path,digest in source['assets'].items():
        entry = cache.get(path,{})
        require(entry.get('sha256')==digest and entry.get('description'),'missing or stale media')
        descriptions[path] = entry['description']
    return descriptions


def replay_clearance(trace,cache):
    x = trace['extraction']
    records = {d['delivery_id']:d for d in trace['evidence']['deliveries']}
    for key in x['cleared']:
        verdict = x['reviews'][key]
        require(any(event['action']['tool']=='review_creative' and
                    event.get('result',{}).get(key)==verdict for event in trace['actions']),
                'missing clearance action')
        source = material(records[key],trace['evidence']['request'])
        require(source==verdict['source'] and verdict['approved'] is True,'clearance mismatch')
        validate_evidence(source,descriptions_for(source,cache),verdict['evidence'])


def resolve(d,r,cache,calls):
    source = material(d,r)
    descriptions = descriptions_for(source,cache)
    prompt = """Review only this delivered package against the effective clearance and request.
    Return JSON approved (boolean), reason (specific explanation), evidence (list of
    {path,quote,start_ms,end_ms}). Cite each file using an exact excerpt of its description.
    For video give the original-time interval in integer milliseconds inside the served
    window and matching segment. For text-only use path "copy" and cite ad copy or CTA.
    Reject missing cues, wrong crops, uncertain timing or unsupported requirements."""
    def validate(a):
        require(type(a['approved']) is bool and isinstance(a['reason'],str) and
                a['reason'].strip() and isinstance(a['evidence'],list),'clearance fields')
        if a['approved']:
            validate_evidence(source,descriptions,a['evidence'])
    verdict = ask(calls,'clearance',prompt,dict(source=source,question=r['question'],
                  descriptions=descriptions),validate)
    require(verdict is not None,'creative clearance not established')
    return dict(source=source,**{k:verdict[k] for k in ('approved','reason','evidence')})


def validate_evidence(source,descriptions,items):
    require({a['path'] for a in items}==(set(source['assets']) or {'copy'}),'cite every delivered asset')
    for a in items:
        path, quote = a['path'],a['quote']
        require(isinstance(quote,str) and quote.strip(),'missing creative quote')
        if path=='copy':
            require(any(quote in (source[k] or '') for k in ('copy','cta')),'wrong copy')
        elif path.lower().endswith('.mp4'):
            lo,hi = a['start_ms'],a['end_ms']
            desc = descriptions[path]
            start,end = source['window_ms'] or [0,desc['duration']*1000]
            require(type(lo) is int and type(hi) is int and start<=lo<hi<=end,'outside served window')
            require(any(seg['start']*1000<=lo<hi<=seg['end']*1000 and
                        any(quote in seg[k] for k in ('visual','audio','text'))
                        for seg in desc['segments']),'unverified video cue')
        else:
            require(quote in json.dumps(descriptions[path],ensure_ascii=False),'unverified image cue')


def apply(x, reviews):
    x['reviews'] = {k:v for k,v in reviews.items() if k in x['manual']}
    x['cleared'] = [k for k,v in x['reviews'].items() if v['approved']]
