from benchmark import default_plan
import json
import unittest
from agent import run_agent

from explain import comparisons
from extract import extract

from tools import Tools, calculate
from samples import Store, read, signature


def script(e, bad=0):
    sid = next(s['scope_id'] for s in Tools(e,{},[]).scopes() if s['eligible'])
    t = Tools(e,{},[])
    t.evidence()
    t.tests()
    proposals = comparisons(e,extract(e),dict(unallocated_budget_usd=0))
    for a in proposals:
        if a['status']=='analyzed':
            a['finding'] = 'Check assignment integrity.'
    # Keep only design fields. The runner computes final costs after allocation.
    proposals = [a for a in proposals if a['status']=='analyzed']
    creatives = []
    def submit(source):
        return dict(tool='submit_plan', args=dict(rationale='Review settled results.',
            evidence_refs_json=[dict(source_id=source,detail='scope eligibility')],
            creative_recommendations_json=creatives,comparisons_json=proposals))
    return iter([default_plan()]
                + [submit('unknown') for _ in range(bad)] + [submit(sid)])


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.requests = read('sample_marketing_requests')
        self.e = self.store.collect(self.requests[0])

    def test_examples(self):
        expected = {r['case_id']:json.loads(r['allocations_json']) for r in read('sample_output')}
        for r in self.requests:
            e = self.store.start(r)
            actions = script(e)
            _,plan,trace = run_agent(e,{},lambda ctx:next(actions))
            self.assertFalse(trace['fallback'])
            self.assertEqual(signature(plan['allocations_json']),signature(expected[r['case_id']]))

    def test_selective_comparison(self):
        from planning import allocate
        e = self.store.start(self.requests[1])
        t = Tools(e,{},[])
        self.assertEqual(t.rows,[])
        scopes = t.scopes()
        eligible = [s['scope_id'] for s in scopes if s['eligible']]
        excluded = next(s['scope_id'] for s in scopes if not s['eligible'])
        one = t.read('compare_candidates',dict(scope_ids=eligible[:1]))
        self.assertEqual({d['scope_id'] for d in t.rows},set(eligible[:1]))
        self.assertTrue(any(m['reasons'] for m in one))
        all_rows = t.compare(eligible)
        self.assertTrue(all(d['scope']['eligible'] for d in t.rows))
        self.assertEqual(sum(m['preview_usd'] for m in all_rows),154)
        self.assertTrue(t.evidence([excluded],include_ineligible=True))
        plan = allocate(t)[1]
        self.assertEqual(len(plan['decision_metrics_json']),len(all_rows))
        self.assertEqual(self.store.replay(self.requests[1],e),e)

    def test_claim_binding(self):
        from grounding import ground
        from planning import rules
        e = self.store.start(self.requests[1])
        rows = e.fetch(include_ineligible=True)
        d = next(d for d in rows if not d['scope']['eligible'] and d['scope']['region']=='Chicago'
                 and any(v['count']==30 and v['stage']=='outcome' for v in d['outcome_reports']))
        x = rules(e,[],None)
        args = dict(rationale="Chicago's eligible audience received 30 confirmed requests.",
                    evidence_refs_json=[],comparisons_json=[],creative_recommendations_json=[])
        with self.assertRaises(ValueError):
            ground(e,x,args)
        args['rationale'] = '[['+d['delivery_id']+']]'
        narrative = ground(e,x,args)
        self.assertIn('Chicago (ineligible',narrative['rationale'])
        self.assertIn('30 confirmed',narrative['rationale'])
        ids = {a['source_id'] for a in narrative['evidence_refs_json']}
        self.assertIn(d['scope_id'],ids)
        self.assertIn(d['delivery_id'],ids)
        args['evidence_refs_json'] = [dict(source_id=next(s['scope_id'] for s in e['scopes']
            if s['eligible']),detail=args['rationale'])]
        with self.assertRaises(ValueError):
            ground(e,x,args)

    def test_regional_ranking_retry(self):
        e = self.store.start(self.requests[13])
        args = dict(rationale='Revisit after updated evidence.',
                    evidence_refs_json=[dict(source_id='scope_57',detail='Pacific inventory')],
                    creative_recommendations_json=[],comparisons_json=[])
        invalid = dict(args,comparisons_json=[dict(status='analyzed',comparison_id=None)])
        actions = iter([default_plan(),dict(tool='submit_plan',args=invalid),
                        dict(tool='submit_plan',args=args)])
        _,plan,trace = run_agent(e,{},lambda ctx:next(actions))
        self.assertFalse(trace['fallback'])
        self.assertIn('comparisons_json: []',trace['actions'][3]['error'])
        self.assertEqual(trace['actions'][2]['result']['allocated_usd'],157)
        self.assertIn('US Pacific ad_58',plan['rationale'])
        self.assertIn('20/25',plan['rationale'])
        self.assertEqual(plan['rationale'].count('USD 3 remaining'),1)
        self.assertIn('Revisit after updated evidence.',plan['rationale'])
        self.assertIn('delivery_227',{v['source_id'] for v in plan['evidence_refs_json']})

    def test_prose_recovery(self):
        e = self.store.start(self.requests[1])
        actions = list(script(e))
        draft = actions[-1]['args']
        draft['rationale'] = 'Invented 999999 outcomes.'
        draft['evidence_refs_json'][0]['detail'] = 'Invented 888888 outcomes.'
        actions = iter(actions + [actions[-1]])
        _,plan,trace = run_agent(e,{},lambda ctx:next(actions))
        self.assertTrue(trace['actions'][-1]['prose_fallback'])
        self.assertFalse(trace['fallback'])
        self.assertNotIn('Invented',json.dumps(plan))
        locked = trace['actions'][2]['result']['allocations_json']
        self.assertTrue(locked)
        self.assertEqual(plan['allocations_json'],locked)

    def test_batched_actions(self):
        def choose(ctx):
            self.assertNotIn('history',ctx)
            if 'bookings' in ctx:
                self.assertEqual(len(ctx['observations']),3)
                return dict(rationale='Use qualifying placements.',comparisons_json=[],
                            creative_recommendations_json=[],evidence_refs_json=[
                            dict(source_id=ctx['evidence']['scopes'][0]['scope_id'],detail='Scope')])
            self.assertNotIn('evidence',ctx)
            plan = default_plan()
            plan['steps'][1:1] = [
                {'id':'tests','op':'analyze_experiment','from':'history'},
                {'id':'media','op':'inspect_creative','from':'history'},
                {'id':'places','op':'select','from':'history','fields':['region']}]
            return plan
        _,plan,trace = run_agent(self.e,{},choose)
        self.assertEqual(len(trace['rounds']),2)
        self.assertFalse(trace['prose_fallback'] or trace['fallback'])
        self.assertEqual(trace['actions'][5]['action']['tool'],'allocate')

    def test_budget_and_text_outage(self):
        from unittest.mock import patch
        from agent import fit_context
        data,size = fit_context({'scopes':[1]}, {'large':'x'*30000}, {}, 'test',4000,'decision')
        self.assertEqual(data['omitted_observations'],['large'])
        self.assertLessEqual(size+data['output_token_limit'],4000)
        with patch.dict('os.environ',PLANNING_TOKEN_BUDGET='1'):
            _,_,trace = run_agent(self.e,{},lambda ctx:self.fail('budget exceeded'))
            self.assertTrue(trace['fallback'])
            self.assertIn('skipped',trace['rounds'][0])
            from live_samples import usage
            self.assertEqual(usage(trace)['skipped_rounds'],['decision'])
            self.assertEqual(usage(trace)['total_tokens'],0)
            self.assertEqual(usage(dict(trace,calls=[dict(input=40,output=2)]))['total_tokens'],42)
        with patch('agent.ask',side_effect=[default_plan(),
                                            SystemExit('provider error')]):
            _,plan,trace = run_agent(self.e,{})
            self.assertTrue(trace['prose_fallback'])
            self.assertEqual(plan['allocations_json'],trace['actions'][2]['result']['allocations_json'])

    def test_template_replays_all_worked_decisions(self):
        from grounding import template
        from verify import check
        for r in self.requests:
            with self.subTest(case=r['case_id']):
                e = self.store.start(r)
                replies = iter([default_plan(),
                                None,dict(rationale='unusable')])
                x,p,trace = run_agent(e,{},lambda ctx:next(replies))
                self.assertTrue(trace['prose_fallback'])
                self.assertFalse(trace['fallback'])
                self.assertEqual([v['stage'] for v in trace['rounds']],
                                 ['decision','explain','explain'])
                locked = trace['actions'][2]['result']
                for k in ('allocations_json','decision_metrics_json','unallocated_budget_usd'):
                    self.assertEqual(p[k],locked[k])
                for k,v in template(e,p).items():
                    self.assertEqual(p[k],v)
                self.assertFalse(check(e,x,p))
                self.assertEqual(e,self.store.replay(r,e))

    def test_request_precedes_retrieval(self):
        from benchmark import scripted
        e = self.store.start(self.requests[0])
        def choose(ctx):
            if 'bookings' not in ctx:
                self.assertEqual(e['queries'],[])
                self.assertNotIn('evidence',ctx)
            else:
                self.assertNotIn('history',ctx)
                self.assertTrue(ctx['evidence']['scopes'])
            return scripted(ctx)
        _,_,trace = run_agent(e,{},choose)
        self.assertEqual(len(trace['rounds']),2)
        self.assertTrue(trace['actions'][0]['result'])

    def test_feedback(self):
        for bad in [1,2]:
            actions = script(self.e,bad)
            _,plan,trace = run_agent(self.e,{},lambda ctx:next(actions))
            self.assertIn('error',trace['actions'][3])
            self.assertFalse(trace['fallback'])
            if bad==2:
                self.assertTrue(trace['prose_fallback'])
                self.assertNotIn('unknown',str(plan['evidence_refs_json']))
                self.assertEqual(plan['allocations_json'],trace['actions'][2]['result']['allocations_json'])

    def test_plan_correction(self):
        from benchmark import scripted
        def choose(ctx):
            if 'bookings' not in ctx and not ctx['observations']:
                return dict(allocations_json=[])
            return scripted(ctx)
        _,_,trace = run_agent(self.e,{},choose)
        self.assertFalse(trace['fallback'])
        self.assertIn('correction',trace['rounds'][1]['context']['observations'])

    def test_boundaries(self):
        _,_,trace = run_agent(self.e,{},lambda ctx:dict(tool='get_evidence',args={'as_of':'future'}))
        self.assertEqual(len(trace['actions']),2)
        self.assertTrue(all('error' in a for a in trace['actions']))
        with self.assertRaises(ValueError):
            calculate('eval(1)')
        t = Tools(self.e,{},[])
        with self.assertRaises(ValueError):
            t.evidence(delivery_ids=['foreign'])
        r = dict(self.requests[0],as_of='1900-01-01')
        self.assertEqual(self.store.collect(r)['deliveries'],[])
        for d in t.evidence():
            for table in ('limits','outcome_reports','secondary_reports','ab_tests','video_segment_metrics'):
                self.assertTrue(all(a['reported_on']<=t.r['as_of'] for a in d[table]))
