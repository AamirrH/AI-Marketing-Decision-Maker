"""Request-first planning and qualitative explanations with separate audit state."""
import json
import os
from media import ask, require
from planning import rules
from allocate import decide
from tools import Tools
from verify import check, sources
from judge import numbers
from grounding import ground, template
from context_view import package
from feasibility import feasibility

from executor import execute_plan
from planner import PROMPT as DECIDE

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
MAX_DECISIONS = 2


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
    base = dict(request=t.r,brief=e['brief'])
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
        reply = request('decision',DECIDE,decision_rounds_remaining=MAX_DECISIONS-turn)
        if rounds[-1].get('skipped'):
            break
        try:
            require(isinstance(reply,dict),'expected plan object')
            x,candidate,observations = execute_plan(t,reply,history)
            errors = check(e,x,dict(candidate,**template(e,candidate,x)))
            require(not errors,str(errors))
            trace['execution_plan'] = reply
            memory = observations
            locked = candidate
            break
        except ERRORS + (RecursionError,) as err:
            memory = dict(correction=str(err)[:200])
            history.append(dict(action=dict(tool='invalid',args={}),error=memory['correction']))

    if locked is not None:
        # Rebuild the view so signed overrides and clearance decisions are current.
        base['evidence'] = package(e,cache,x)
        state = dict(bookings=locked['allocations_json'],balance=locked['unallocated_budget_usd'],
                     constraints=x['constraints'],answer_requirements=reply['answer_requirements'],
                     unresolved_requirements=reply['unresolved_requirements'])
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
        plan = dict(locked,**template(e,locked,x))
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
