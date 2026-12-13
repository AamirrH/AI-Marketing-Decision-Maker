"""Network-free reference replay. No scored files, cache or reports are written."""
import json
from contextlib import closing
from statistics import mean, median
from unittest.mock import patch

from agent import estimate, run_agent
from evidence import Store, read
from requirements_check import evaluate_plan
from samples import signature
from verify import check


def default_plan():
    return dict(intent='Apply request objective',parameters=[],answer_requirements=['Explain funding'],
                unresolved_requirements=[],steps=[
        dict(id='history',op='retrieve',source='deliveries'),
        {'id':'options','op':'compute_metrics','from':'history','level':'placement','eligible_only':True},
        {'id':'booking','op':'allocate','from':'options'}])


def scripted(context):
    view = context['evidence']
    refs = [dict(source_id=s['scope_id'],detail='Scope eligibility and capacity')
            for s in view['scopes']]
    tests = [dict(status='analyzed',comparison_id=cid,arms=list(t['assignment']),
                  varied=t['varied'],held_fixed=t['held_fixed'],
                  finding='Interpret differences in light of assignment limitations.')
             for cid,t in view['tests'].items()]
    return dict(allocations_json=context['reference_allocation'],
                rationale='Reassess as settled evidence or inventory changes.',
                evidence_refs_json=refs,comparisons_json=tests,creative_recommendations_json=[])


def provider_reply(store, request):
    """Mock a model accepting the calculated reference, without reading sample answers."""
    from context_view import package
    from planning import allocate
    from tools import Tools
    e = store.start(request)
    tools = Tools(e,{},[])
    tools.scopes()
    tools.evidence(include_ineligible=True)
    x,reference = allocate(tools)
    return scripted(dict(reference_allocation=reference['allocations_json'],evidence=package(e,{},x)))


def benchmark():
    expected = {r['case_id']:r for r in read('sample_output')}
    inputs, outputs, judge_inputs, failures = [], [], [], []
    store = Store()
    with closing(store.db):
        for r in read('sample_marketing_requests'):
            e = store.start(r)
            x,plan,trace = run_agent(e,{},scripted)
            rounds = trace['rounds']
            inputs.append(sum(a['estimated_input'] for a in rounds))
            outputs.append(sum(estimate('',a.get('reply'))-64 for a in rounds))
            with patch('requirements_check.ask') as judge:
                evaluate_plan(e,x,plan,{},[])
                judge.assert_called_once()
                _,stage,prompt,data,_ = judge.call_args.args
                judge_inputs.append(estimate(prompt,data))
            want = expected[r['case_id']]
            errors = check(e,x,plan)
            if store.replay(r,e)!=e:
                errors.append('source replay')
            if stage!='evaluate' or [a['stage'] for a in rounds]!=['decision']:
                errors.append('rounds')
            if trace['fallback'] or trace['prose_fallback']:
                errors.append('fallback')
            if (signature(plan['allocations_json'])!=signature(json.loads(want['allocations_json']))
                    or plan['unallocated_budget_usd']!=float(want['unallocated_budget_usd'])):
                errors.append('allocation')
            metrics = {(m['scope']['scope_id'],m['ad_variant_id']):m for m in plan['decision_metrics_json']}
            for m in json.loads(want['decision_metrics_json']):
                actual = metrics.get((m['scope']['scope_id'],m['ad_variant_id']))
                if not actual or any(actual[k]['value']!=m[k]['value'] for k in ('primary','secondary')):
                    errors.append('metric')
            if errors:
                failures.append((r['case_id'],errors))
    print('Scripted cases:',len(inputs),'Failures:',failures)
    print('Token estimates only, 3 UTF-8 bytes per token plus input overhead.')
    for name,values in [('planning inputs',inputs),('scripted outputs',outputs),
                        ('planning total',[i+o for i,o in zip(inputs,outputs)]),
                        ('judge input',judge_inputs)]:
        print(name,'mean',round(mean(values)),'median',median(values),'max',max(values))
    return bool(failures)


if __name__=='__main__':
    raise SystemExit(benchmark())
