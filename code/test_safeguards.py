import unittest
from evidence import Store, read
from planning import rules
from allocate import decide
from verify import check


class Safeguards(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.requests = read('marketing_requests')

    def case(self, phrase):
        r = next(r for r in self.requests if phrase in r['question'])
        e = self.store.start(r)
        e.fetch()
        return e

    def test_price_swap(self):
        e = self.case('$18 per qualifying unit for ad_123 and $25 for ad_124')
        quote = next(s for s in e['request']['question'].split('. ') if '$18 per' in s)
        term = dict(kind='unit_value',id='ad_123',value=18,quote=quote)
        x = rules(e,[term],None)
        self.assertEqual(decide(e,x)['allocations_json'][0]['ad_variant_id'],'ad_124')
        with self.assertRaises(ValueError):
            rules(e,[dict(term,value=25)],None)
        x['values'].update(ad_123=25,ad_124=18)
        plan = dict(decide(e,x),comparisons_json=[],creative_recommendations_json=[],evidence_refs_json=[])
        self.assertIn('source mismatch: values',check(e,x,plan))

    def test_shared_cap_membership(self):
        e = self.case('shared cap covers')
        x = rules(e,[],None)
        with self.assertRaises(ValueError):
            rules(e,[dict(kind='shared_cap',ad_ids=x['shared_ads'][:1],
                          value=x['shared_cap'],quote=e['request']['question'])],None)

    def test_pricing(self):
        from feasibility import feasibility, validate_test
        e = self.case('$24 of media per arm')
        f = feasibility(e,47)
        self.assertEqual(f['estimated_cost_usd'],48)
        self.assertFalse(f['fits_budget'])
        self.assertNotIn('fits_deadline',f)
        plan = dict(unallocated_budget_usd=47)
        proposal = dict(arms=[],varied=[],held_fixed=[],decision_rule='Switch.')
        with self.assertRaises(ValueError):
            validate_test(e,plan,proposal)
        r = e['request']
        proposal.update(arms=['current','edit'],varied=['opening'],held_fixed=['offer'],
            decision_rule=f"Improve {r['objective']} while {r['secondary_metric']} stays within the limit.")
        with self.assertRaises(ValueError):
            validate_test(e,plan,proposal)
        proposal.update(f)
        validate_test(e,plan,proposal)
        with self.assertRaises(ValueError):
            validate_test(e,plan,dict(proposal,fits_budget=True))

    def test_timing(self):
        from feasibility import feasibility
        ikea = feasibility(self.case('report by January 31'),50)
        self.assertEqual(ikea['estimated_cost_usd'],50)
        self.assertTrue(ikea['fits_deadline'])
        self.assertFalse(feasibility(self.case('Secret Santa review is on'),80)['fits_deadline'])
        self.assertIsNone(feasibility(self.case('February 25 readout'),80)['selected_slot'])
        self.assertEqual(feasibility(self.case('settled result by February 25'),80)['selected_slot'],'Accelerated')

    def test_clearance(self):
        from tools import Tools
        from planning import allocate
        from clearance import required, material
        from unittest.mock import patch
        e = self.case('served playback windows')
        t = Tools(e,{},[])
        x,p = allocate(t)
        self.assertTrue(x['manual'])
        self.assertFalse(p['allocations_json'])
        d = next(d for d in t.rows if required(d,t.r) and d['video_segment_metrics'])
        key = d['delivery_id']
        with self.assertRaises(ValueError):
            t.review_creative([key])
        source = material(d,t.r)
        name,digest = next(iter(source['assets'].items()))
        start,end = source['window_ms']
        t.cache[name] = dict(sha256=digest,description=dict(duration=end/1000,
            segments=[dict(start=0,end=end/1000,visual='clear product cue',audio='',text='')]))
        item = dict(path=name,quote='clear product cue',start_ms=start,end_ms=end+1)
        def fake(calls,stage,prompt,data,validate):
            verdict = dict(approved=True,reason='Cue verified',evidence=[item])
            validate(verdict)
            return verdict
        with patch('clearance.ask',side_effect=fake):
            with self.assertRaises(ValueError):
                t.review_creative([key])
            item['end_ms'] = end
            t.review_creative([key])
            approved = allocate(t)[0]
            self.assertEqual(approved['cleared'],[key])
            from clearance import replay_clearance
            trace = dict(evidence=e,extraction=approved,actions=[
                dict(action=dict(tool='review_creative'),result=t.reviews)])
            replay_clearance(trace,t.cache)
            t.cache[name]['sha256'] = 'changed'
            with self.assertRaises(ValueError):
                replay_clearance(trace,t.cache)

    def test_missing_deliverables(self):
        from requirements_check import omissions
        e = self.store.collect(read('sample_marketing_requests')[0])
        empty = dict(comparisons_json=[],creative_recommendations_json=[],unallocated_budget_usd=0)
        errors = omissions(e,empty)
        self.assertTrue(any('completed' in v for v in errors))
        self.assertTrue(any('proposed' in v for v in errors))
        self.assertTrue(any('creative' in v for v in errors))

    def test_independent_coverage(self):
        from requirements_check import clauses,validate_review
        from unittest.mock import patch
        from agent import run_agent
        e = self.store.start(read('sample_marketing_requests')[1])
        with self.assertRaises(ValueError):
            validate_review(e,{},dict(checks=[]))
        def choose(ctx):
            if not ctx['history']:
                return dict(tool='allocate',args={})
            return dict(tool='submit_plan',args=dict(rationale='Book these placements.',
                comparisons_json=[],creative_recommendations_json=[],
                evidence_refs_json=[dict(source_id=e['scopes'][0]['scope_id'],detail='scope')]))
        def audit(calls,stage,prompt,data,validate):
            answer = dict(checks=[dict(index=i,complete=i!=0,fields=['rationale'],
                reason='Explain the disputed Chicago audience' if not i else 'covered')
                for i,_ in enumerate(clauses(e['request']['question']))])
            validate(answer)
            return answer
        with patch('requirements_check.ask',side_effect=audit):
            _,plan,trace = run_agent(e,{},choose)
        self.assertTrue(trace['fallback'])
        self.assertIn('disputed Chicago',trace['actions'][1]['error'])
        self.assertEqual(len(trace['actions']),3)
        self.assertFalse(plan['allocations_json'])

    def test_structured_rate_is_not_a_count(self):
        from tools import Tools
        from planning import allocate
        r = read('sample_marketing_requests')[13]
        t = Tools(self.store.start(r),{},[])
        duplicate = dict(kind='minimum',metric=r['secondary_metric'],value=0.89)
        self.assertEqual(t.compare(constraints=[duplicate]),t.compare())
        with self.assertRaises(ValueError):
            t.compare(constraints=[dict(duplicate,value=0.5)])
        with self.assertRaisesRegex(ValueError,'empty args'):
            allocate(t,[dict(kind='minimum',value=160,quote='Total budget USD 160.0')])
        self.assertEqual(allocate(t)[1]['unallocated_budget_usd'],3)
