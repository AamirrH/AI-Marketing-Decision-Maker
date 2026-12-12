"""Bounded decision batches and qualitative explanations with separate audit state."""
import json
import os
from media import ask, require
from planning import allocate, rules
from allocate import decide
from tools import Tools
from verify import check, sources
from judge import numbers
from grounding import ground, template
from context_view import package, observation
from feasibility import feasibility

DECIDE = """Choose actions from the supplied request and historical evidence.
Return {"actions":[{"tool":"allocate","args":{}}]} for default objective order.
For independent reads return multiple {tool,args} in actions. Python allocates last
by default. Set "investigate":true to see observations before deciding in an extra
round. Never fund excluded scopes or peers. Check identity, windows and language.
Media excerpts may be clipped. Opening is original time, not necessarily served.
Use get_media for full segments and get_evidence for delivery-specific segment metrics.
Available: get_scopes(), get_evidence(scope_ids?,delivery_ids?,include_ineligible?),
get_ads(ad_ids), get_media(ad_ids), inspect_media(ad_id,question), get_peer_evidence(),
get_ab_tests(), analyze_ab_test(comparison_id), compare_candidates(scope_ids?),
compute_metrics(delivery_ids), calculate(expression), review_creative(delivery_ids)
for gated assets and any approval condition in the request before booking, calculate_test_feasibility() after allocation,
check_plan(allocations), allocate(constraints?,ranked_options?).
Omit rankings unless needed. An ordered list of {scope_id,ad_id} restricts funding
exclusively. [] holds all. Never repeat built-in limits. Additional constraints
require an exact quote and kind: exclude(id), minimum(value for confirmed count),
unit_value(id,value), shared_cap(ad_ids,value), block. No narrative yet."""
EXPLAIN = """Return a JSON object with rationale (qualitative explanation including
what would change the decision), evidence_refs_json (list of {source_id,detail}),
creative_recommendations_json (list of {ad_variant_id,element,proposed_change,
reference,reason,source_id}), comparisons_json (list of {status,comparison_id,
arms,varied,held_fixed,finding or decision_rule}). Use [] for unused arrays.
Address every request, disputed claims, language, suitability and limitations.
Cite actual delivery IDs for measured details. Python supplies numbers, citations
and allocation totals. No literal figures or placeholders in rationale, details,
findings or reasons. Reference exact copy or timestamps for edits. Include visible
tests as analyzed with every arm ID and qualitative finding, no unsupported causality.
Rankings are not experiments. For a proposed test use null comparison_id, two arms,
varied and held_fixed lists and a decision_rule covering both metrics. Python adds
recognized price and timing. Do not send new allocations."""


def submit(t, x, locked, args, context):
    fields = {'rationale','evidence_refs_json','creative_recommendations_json','comparisons_json'}
    require(set(args)==fields and isinstance(args['rationale'],str) and args['rationale'].strip(),
            'submit exactly the four narrative fields')
    for field in fields-{'rationale'}:
        require(isinstance(args[field],list) and all(isinstance(a,dict) for a in args[field]),field)
    t.tests()
    refs = args['evidence_refs_json']
    require(refs and all(a['detail'] and a['source_id'] in sources(t.e) for a in refs),'visible citations')
    for a in args['creative_recommendations_json']:
        require(all(a[k] for k in ('element','proposed_change','reference','reason','source_id'))
                and (a['ad_variant_id'] is None or t.ads([a['ad_variant_id']])), 'creative fields')
    for a in args['comparisons_json']:
        if a['status']=='analyzed':
            require(a.get('comparison_id'),
                    'No test ID. For regional rankings use comparisons_json: [], qualitative rationale and no digits in evidence details.')
            t.tests(a['comparison_id'])
        for k in ('arms','varied','held_fixed'):
            require(isinstance(a[k],list) and all(isinstance(v,str) for v in a[k]),k)
        require((a['status']=='analyzed' and a['finding'] and a['comparison_id'] in
                 {b['comparison_id'] for d in t.rows for b in d['ab_tests']}) or
                (a['status']=='proposed' and a['comparison_id'] is None and a['decision_rule']),
                'invalid comparison')
    require(numbers(args)<=numbers([locked,context['request'],context['brief'],context['evidence'],
                                    context['observations'],context.get('test_terms')]),
            'unsupported numbers: calculate first')
    plan = {**locked, **ground(t.e,x,args,locked)}
    errors = check(t.e,x,plan)
    require(not errors,str(errors))
    return plan


ERRORS = (KeyError,ValueError,TypeError,ArithmeticError,SyntaxError,AttributeError,IndexError)
MAX_DECISIONS = 3
MAX_ACTIONS = 12


def execute(t,name,args):
    if name=='get_media' and 'ad_ids' in args:
        require(isinstance(args['ad_ids'],list),'ad_ids')
        return {aid:t.media(aid) for aid in args['ad_ids']}
    if name=='check_plan':
        settings, base = allocate(t,args.get('constraints'),args.get('ranked_options'))
        draft = dict(base,allocations_json=args['allocations'],evidence_refs_json=[],
                     comparisons_json=[],creative_recommendations_json=[])
        try:
            errors = check(t.e,settings,draft)
        except StopIteration:
            errors = ['unknown client placement']
        return dict(valid=not errors,violations=errors,expected=base['allocations_json'])
    return t.read(name,args)


def batch(reply,remaining):
    require(isinstance(reply,dict),'expected object')
    actions = reply.get('actions',[reply])
    require(isinstance(actions,list) and 0<len(actions)<=remaining,'invalid action count')
    for a in actions:
        require(isinstance(a,dict) and isinstance(a.get('tool'),str)
                and isinstance(a.get('args'),dict),'expected tool and args')
    locks = [a for a in actions if a['tool']=='allocate']
    require(len(locks)<=1,'one allocation per batch')
    investigate = reply.get('investigate','actions' not in reply and not locks)
    require(type(investigate) is bool and not (investigate and locks),'choose investigation or allocation')
    reads = [a for a in actions if a['tool'] not in ('allocate','calculate_test_feasibility')]
    timing = [a for a in actions if a['tool']=='calculate_test_feasibility']
    require(not timing or not investigate,'allocate before timing')
    if not investigate:
        reads.extend(locks or [dict(tool='allocate',args={})])
    require(len(reads)+len(timing)<=remaining,'action budget')
    return reads+timing


def estimate(prompt, data):
    # Approximation only. Providers report actual usage after the call.
    wire = json.dumps(data,ensure_ascii=False,separators=(',',':'))
    return 64 + (len((prompt+wire).encode('utf8'))+2)//3


def fit_context(base,memory,state,prompt,remaining,stage):
    cap = min(remaining,6500)
    context = dict(base,**state,observations={},output_token_limit=2048)
    omitted = []
    # Prefer recent observations. Never cut a record or drop a scope for space.
    for key,value in reversed(list(memory.items())):
        context['observations'][key] = value
        if estimate(prompt,context)>cap-512:
            del context['observations'][key]
            omitted.append(key)
    if omitted:
        context['omitted_observations'] = omitted
    size = estimate(prompt,context)
    limit = min(1536 if stage=='decision' else 2048,cap-size)
    context['output_token_limit'] = max(0,limit)
    return context,size


def run_agent(e, cache, choose=None):
    calls, history, rounds = [], [], []
    trace = dict(actions=history,calls=calls,rounds=rounds,fallback=False,prose_fallback=False)
    t = Tools(e,cache,calls)
    t.scopes()
    t.evidence(include_ineligible=True)
    base = dict(request=t.r,brief=e['brief'],evidence=package(e,cache))
    budget = int(os.getenv('PLANNING_TOKEN_BUDGET','16000'))
    require(budget>0,'positive planning budget required')
    trace['planning_token_budget'] = budget
    memory = {}
    locked = None

    def request(stage,prompt,**state):
        spent = sum(c['input']+c['output'] for c in calls)
        if choose:
            spent += sum(v['estimated_input']+estimate('',v.get('reply')) for v in rounds)
        context,size = fit_context(base,memory,state,prompt,budget-spent,stage)
        event = dict(stage=stage,context=context,estimated_input=size)
        rounds.append(event)
        if context['output_token_limit']<256:
            event['skipped'] = 'insufficient planning budget'
            return None
        try:
            reply = choose(context) if choose else ask(calls,stage,prompt,context,
                                                      lambda a:require(isinstance(a,dict),'object'))
        except (SystemExit,OSError,ValueError,KeyError,TypeError) as error:
            if stage!='explain':
                raise
            event['transport_error'] = type(error).__name__
            return None
        event['reply'] = reply
        return reply

    for turn in range(MAX_DECISIONS):
        if len(history)>=MAX_ACTIONS:
            break
        reply = request('decision',DECIDE,decision_rounds_remaining=MAX_DECISIONS-turn,
                        actions_remaining=MAX_ACTIONS-len(history))
        if rounds[-1].get('skipped'):
            break
        try:
            actions = batch(reply,MAX_ACTIONS-len(history))
        except ERRORS as err:
            memory['error'] = str(err)[:160]
            history.append(dict(action=dict(tool='invalid',args={}),error=memory['error']))
            continue
        memory.pop('error',None)
        failed = False
        for action in actions:
            name,args = action['tool'],action['args']
            event = dict(action=action)
            history.append(event)
            try:
                if name=='allocate':
                    require(not failed,'correct failed operations before allocation')
                    x, candidate = allocate(t,**args)
                    draft = dict(candidate,**template(e,candidate))
                    errors = check(e,x,draft)
                    require(not errors,str(errors))
                    locked = candidate
                    event['result'] = dict(locked,allocated_usd=round(sum(
                        v['allocation_usd'] for v in locked['allocations_json']),2))
                elif name=='calculate_test_feasibility':
                    require(locked is not None and not args,'allocate first')
                    event['result'] = memory[name] = feasibility(e,locked['unallocated_budget_usd'])
                else:
                    if name in ('review_creative','inspect_media'):
                        count = len(args.get('delivery_ids',[])) if name=='review_creative' else len(
                            (t.ads([args['ad_id']])[0]['media_path'] or '').splitlines())
                        require(count+trace.get('auxiliary_requests',0)<=4,'auxiliary request limit')
                        trace['auxiliary_requests'] = trace.get('auxiliary_requests',0)+count
                    result = execute(t,name,args)
                    event['result'] = result
                    memory[str(len(history))+' '+name] = observation(name,result)
            except ERRORS as err:
                failed = True
                event['error'] = str(err)[:200]
                memory['error'] = name+' '+event['error']
        if locked is not None:
            break

    if locked is not None:
        # Rebuild the view so signed overrides and clearance decisions are current.
        base['evidence'] = package(e,cache,x)
        state = dict(bookings=locked['allocations_json'],balance=locked['unallocated_budget_usd'],
                     constraints=x['constraints'])
        try:
            state['test_terms'] = feasibility(e,state['balance'])
        except ERRORS as err:
            state['timing_error'] = str(err)[:160]
        for _ in range(2):
            reply = request('explain',EXPLAIN,**state)
            if rounds[-1].get('skipped') or rounds[-1].get('transport_error'):
                break
            args = reply.get('args') if isinstance(reply,dict) and reply.get('tool')=='submit_plan' else reply
            event = dict(action=dict(tool='submit_plan',args=args))
            history.append(event)
            try:
                require(isinstance(args,dict),'expected explanation object')
                plan = submit(t,x,locked,args,rounds[-1]['context'])
            except ERRORS as err:
                event['error'] = state['correction'] = str(err)[:200]
                continue
            event['result'] = 'accepted'
            return x,plan,trace
        plan = dict(locked,**template(e,locked))
        errors = check(e,x,plan)
        if not errors:
            history.append(dict(action=dict(tool='template',args={}),prose_fallback=True,
                                result='accepted'))
            trace['prose_fallback'] = True
            return x,plan,trace
        trace['lock_errors'] = errors
    x = rules(e,[],[])
    plan = decide(e,x)
    plan.update(creative_recommendations_json=[],comparisons_json=[],evidence_refs_json=[],
                rationale='Hold all funds until the evidence and plan can be verified.')
    trace['fallback'] = True
    return x,plan,trace
