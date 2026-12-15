"""Evidence-first campaign recommendations with deterministic financial checks."""
import json
import os
from media import ask, require
from planning import rules
from allocate import decide
from tools import Tools
from verify import check, sources
from judge import numbers
from grounding import ground, template
from context_view import decision_view
from feasibility import feasibility

from recommendation import PROMPT
from clearance import apply, material, descriptions_for, validate_evidence
import math


def submit(t, x, locked, args, context):
    fields = {'rationale','evidence_refs_json','creative_recommendations_json','comparisons_json'}
    require(set(args)==fields and isinstance(args['rationale'],str) and args['rationale'].strip(),
            'submit exactly the four narrative fields')
    for field in fields-{'rationale'}:
        require(isinstance(args[field],list) and all(isinstance(a,dict) for a in args[field]),field)
    refs = args['evidence_refs_json']
    require(refs and all(a['detail'] and a['source_id'] in sources(t.e) for a in refs),'visible citations')
    for a in args['creative_recommendations_json']:
        require(all(a[k] for k in ('element','proposed_change','reference','reason','source_id'))
                and (a['ad_variant_id'] is None or t.ads([a['ad_variant_id']])), 'creative fields')
    for a in args['comparisons_json']:
        if a['status']=='analyzed':
            require(a.get('comparison_id'),
                    'No test ID. For regional rankings use comparisons_json: [], qualitative rationale and no digits in evidence details.')
            require(a['comparison_id'] in context['evidence']['tests'],'unknown comparison')
        for k in ('arms','varied','held_fixed'):
            require(isinstance(a[k],list) and all(isinstance(v,str) for v in a[k]),k)
        require((a['status']=='analyzed' and a['finding'] and a['comparison_id'] in
                 {b['comparison_id'] for d in t.rows for b in d['ab_tests']}) or
                (a['status']=='proposed' and a['comparison_id'] is None and a['decision_rule']),
                'invalid comparison')
    require(numbers(args)<=numbers([locked,context['request'],context['brief'],context['evidence'],
                                    context['observations'],context.get('reference_test_terms')]),
            'unsupported numbers: calculate first')
    plan = {**locked, **ground(t.e,x,args,locked)}
    errors = check(t.e,x,plan)
    require(not errors,str(errors))
    return plan


ERRORS = (KeyError,ValueError,TypeError,ArithmeticError,SyntaxError,AttributeError,IndexError)
MAX_DECISIONS = 2


def estimate(prompt, data):
    # Approximation only. Providers report actual usage after the call.
    wire = json.dumps(data,ensure_ascii=False,separators=(',',':'))
    return 64 + (len((prompt+wire).encode('utf8'))+2)//3


def lock(t,reply):
    require(isinstance(reply,dict),'return a final recommendation object')
    rows = reply['allocations_json']
    require(isinstance(rows,list),'allocations_json must be a list')
    order = []
    for row in rows:
        amount = row['allocation_usd']
        require(type(amount) in (int,float) and math.isfinite(amount) and amount>0
                and round(amount,2)==amount,'positive dollar amounts with at most two decimals')
        order.append(dict(scope_id=row['scope']['scope_id'],ad_id=row['ad_variant_id']))
    constraints = reply.get('constraints',[])
    require(isinstance(constraints,list),'constraints must be an array')
    x = rules(t.e,constraints,order)
    x.update(eligible_only=True,requested_allocations=rows)
    reviews = {}
    deliveries = {d['delivery_id']:d for d in t.rows if d['ad_source']=='campaign' and d['scope']['eligible']}
    for review in reply.get('clearances',[]):
        did = review['delivery_id']
        require(did not in reviews and did in deliveries,'invalid delivery for clearance')
        source = material(deliveries[did],t.r)
        validate_evidence(source,descriptions_for(source,t.cache),review['evidence'])
        reviews[did] = dict(source=source,approved=True,evidence=review['evidence'],reason=review['reason'])
    apply(x,reviews)
    booked = decide(t.e,x)
    require(booked['allocations_json']==rows,
            'Ineligible, uncleared or over-cap placement. Permitted subset: '+
            json.dumps(booked['allocations_json']))
    errors = check(t.e,x,dict(booked,**template(t.e,booked,x)))
    require(not errors,str(errors))
    return x,booked


def run_agent(e,cache,choose=None):
    history,calls,rounds = [],[],[]
    budget = int(os.getenv('PLANNING_TOKEN_BUDGET','16000'))
    require(budget>0,'positive planning budget required')
    trace = dict(actions=history,calls=calls,rounds=rounds,fallback=False,prose_fallback=False,
                 architecture='evidence_first',planning_token_budget=budget)
    t = Tools(e,cache,calls)
    t.scopes()
    t.evidence(include_ineligible=True)
    t.peers()
    baseline = rules(e,[],None)
    baseline['eligible_only'] = True
    reference = decide(e,baseline)
    view,details = decision_view(e,cache,baseline)
    base = dict(request=t.r,brief=e['brief'],evidence=view,
                reference_allocation=reference['allocations_json'],
                reference_balance=reference['unallocated_budget_usd'],
                limits={k:baseline[k] for k in ('brief_budget','shared_cap','shared_ads','minimum','block','values')})
    try:
        base['reference_test_terms'] = feasibility(e,base['reference_balance'])
    except ERRORS as error:
        base['timing_error'] = str(error)[:160]
    history.append(dict(action=dict(tool='prepare_evidence',args={}),result=reference))
    locked = None
    correction = {}
    for turn in range(MAX_DECISIONS):
        spent = sum(c['input']+c['output'] for c in calls)
        if choose:
            spent = sum(v['estimated_input']+estimate('',v.get('reply')) for v in rounds)
        remaining = budget-spent
        context = dict(base,**correction,observations={},decision_rounds_remaining=MAX_DECISIONS-turn,
                       output_token_limit=2048)
        omitted = []
        for key,detail in reversed(list(details.items())):
            context['observations'][key] = detail
            if estimate(PROMPT,context)>min(remaining-1536,9000):
                del context['observations'][key]
                omitted.append(key)
        if omitted:
            context['omitted_observations'] = omitted
        size = estimate(PROMPT,context)
        context['output_token_limit'] = max(0,min(2048,remaining-size))
        event = dict(stage='decision',context=context,estimated_input=size)
        rounds.append(event)
        if context['output_token_limit']<256:
            event['skipped'] = 'insufficient planning budget'
            break
        try:
            reply = choose(context) if choose else ask(calls,'decision',PROMPT,context,
                lambda a:require(isinstance(a,dict),'expected object'))
        except (SystemExit,OSError,ValueError,KeyError,TypeError) as error:
            if locked is None:
                raise
            event['transport_error'] = type(error).__name__
            break
        event['reply'] = reply
        action = dict(action=dict(tool='recommend',args=reply))
        history.append(action)
        try:
            if locked is None:
                x,locked = lock(t,reply)
                refs = reply.get('evidence_refs_json')
                if isinstance(refs,list):
                    cited = [r.get('source_id') for r in refs if isinstance(r,dict)]
                    x['audit_deliveries'] = sorted(d['delivery_id'] for d in t.rows
                                                  if d['delivery_id'] in cited)
                if x['reviews']:
                    history.append(dict(action=dict(tool='review_creative',args={}),result=x['reviews']))
                history.append(dict(action=dict(tool='allocate',args={}),result=locked))
            require(reply['allocations_json']==locked['allocations_json'],'keep verified amounts unchanged')
            args = {k:reply[k] for k in ('rationale','comparisons_json','creative_recommendations_json','evidence_refs_json')}
            plan = submit(t,x,locked,args,context)
        except ERRORS + (StopIteration,) as error:
            reason = str(error)[:600]
            if isinstance(error,KeyError):
                reason = 'Missing or unknown field or ID: '+reason
            action['error'] = event['error'] = reason
            correction = dict(correction=reason,previous_answer=reply)
            if locked is not None:
                correction['verified_allocations'] = locked['allocations_json']
            continue
        history.append(dict(action=dict(tool='submit_plan',args=args),result='accepted'))
        return x,plan,trace

    if locked is None:
        x = rules(e,[],[])
        x['eligible_only'] = True
        locked = decide(e,x)
        trace['fallback'] = True
    else:
        trace['prose_fallback'] = True
    plan = dict(locked,**template(e,locked,x))
    history.append(dict(action=dict(tool='template',args={}),result='accepted',
                        prose_fallback=trace['prose_fallback']))
    return x,plan,trace
