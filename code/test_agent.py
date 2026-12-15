from benchmark import scripted
import json
import unittest
from agent import run_agent

from tools import Tools, calculate
from samples import Store, read, signature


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
            _,plan,trace = run_agent(e,{},scripted)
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
        def choose(ctx):
            result = dict(scripted(ctx),rationale='Revisit after updated evidence.')
            if 'correction' not in ctx:
                result['comparisons_json'] = [dict(status='analyzed',comparison_id=None)]
            return result
        _,plan,trace = run_agent(e,{},choose)
        self.assertFalse(trace['fallback'])
        self.assertIn('comparisons_json: []',trace['rounds'][0]['error'])
        self.assertIn('US Pacific ad_58',plan['rationale'])
        self.assertIn('20/25',plan['rationale'])
        self.assertEqual(plan['rationale'].count('USD 3 remaining'),1)
        self.assertIn('Revisit after updated evidence.',plan['rationale'])
        self.assertIn('delivery_227',{v['source_id'] for v in plan['evidence_refs_json']})

    def test_first_request_contains_evidence(self):
        e = self.store.start(self.requests[1])
        def choose(ctx):
            self.assertTrue(e['queries'])
            self.assertNotIn('history',ctx)
            self.assertTrue(ctx['evidence']['delivery_details'])
            self.assertTrue(any(not s['eligible'] for s in ctx['evidence']['scopes']))
            self.assertEqual(ctx['brief'],e['brief'])
            return scripted(ctx)
        _,_,trace = run_agent(e,{},choose)
        self.assertEqual(len(trace['rounds']),1)
        self.assertFalse(trace['fallback'] or trace['prose_fallback'])

    def test_partial_spend(self):
        def choose(ctx):
            row = dict(ctx['reference_allocation'][0],allocation_usd=1.25)
            return dict(scripted(ctx),allocations_json=[row])
        e = self.store.start(self.requests[1])
        _,p,trace = run_agent(e,{},choose)
        self.assertFalse(trace['fallback'])
        self.assertEqual(p['unallocated_budget_usd'],float(e['request']['budget_usd'])-1.25)

    def test_budget_and_text_outage(self):
        from unittest.mock import patch
        with patch.dict('os.environ',PLANNING_TOKEN_BUDGET='1'):
            _,_,trace = run_agent(self.e,{},lambda ctx:self.fail('budget exceeded'))
            self.assertTrue(trace['fallback'])
            from live_samples import usage
            self.assertEqual(usage(trace)['skipped_rounds'],['decision'])
            self.assertEqual(usage(trace)['total_tokens'],0)
        def outage(calls,stage,prompt,ctx,validate):
            if 'correction' in ctx:
                raise SystemExit('provider error')
            return dict(scripted(ctx),rationale='')
        with patch('agent.ask',side_effect=outage):
            _,plan,trace = run_agent(self.e,{})
            self.assertTrue(trace['prose_fallback'])
            self.assertEqual(plan['allocations_json'],trace['rounds'][0]['reply']['allocations_json'])

    def test_template_replays_all_worked_decisions(self):
        from grounding import template
        from verify import check
        for r in self.requests:
            with self.subTest(case=r['case_id']):
                e = self.store.start(r)
                x,p,trace = run_agent(e,{},lambda ctx:dict(scripted(ctx),rationale='Invented 999999 outcomes.'))
                self.assertTrue(trace['prose_fallback'])
                self.assertFalse(trace['fallback'])
                self.assertNotIn('Invented',p['rationale'])
                self.assertEqual(len(trace['rounds']),2)
                self.assertEqual(p['allocations_json'],trace['rounds'][0]['reply']['allocations_json'])
                for k,v in template(e,p,x).items():
                    self.assertEqual(p[k],v)
                self.assertFalse(check(e,x,p))
                self.assertEqual(e,self.store.replay(r,e))

    def test_feedback(self):
        def choose(ctx):
            reply = scripted(ctx)
            if 'correction' not in ctx:
                reply['evidence_refs_json'] = [dict(source_id='unknown',detail='invalid')]
            return reply
        _,_,trace = run_agent(self.e,{},choose)
        self.assertIn('visible citations',trace['rounds'][1]['context']['correction'])
        self.assertFalse(trace['fallback'] or trace['prose_fallback'])

    def test_amount_correction(self):
        def choose(ctx):
            if 'correction' not in ctx:
                row = dict(ctx['reference_allocation'][0],allocation_usd=999999)
                return dict(scripted(ctx),allocations_json=[row])
            self.assertIn('previous_answer',ctx)
            return scripted(ctx)
        _,_,trace = run_agent(self.store.start(self.requests[1]),{},choose)
        self.assertFalse(trace['fallback'])
        self.assertIn('over-cap',trace['rounds'][0]['error'])

    def test_boundaries(self):
        _,_,trace = run_agent(self.e,{},lambda ctx:dict(tool='get_evidence',args={'as_of':'future'}))
        self.assertEqual(len(trace['rounds']),2)
        self.assertTrue(all('error' in a for a in trace['rounds']))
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
