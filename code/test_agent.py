import json
import unittest
from agent import run_agent
from unittest.mock import patch
from explain import comparisons
from extract import extract
from requirements_check import omissions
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
    design = {k:v for k,v in dict(status='proposed',comparison_id=None,
              arms=['current','edit'],varied=['opening'],held_fixed=['audience'],
              decision_rule='Improve '+t.r['objective']+' within '+t.r['secondary_metric']+' limit.').items()}
    proposals = [a for a in proposals if a['status']=='analyzed']
    draft = dict(comparisons_json=proposals,creative_recommendations_json=[],unallocated_budget_usd=0)
    needs = omissions(e,draft)
    if any('proposed' in why for why in needs):
        proposals.append(design)
    creatives = []
    if any('creative' in why for why in needs):
        creatives.append(dict(ad_variant_id=None,element='opening',reference='copy',
            proposed_change='Lead with the offer',reason='Match audience',source_id=sid))
    def submit(source):
        return dict(tool='submit_plan', args=dict(rationale='Review settled results.',
            evidence_refs_json=[dict(source_id=source,detail='scope eligibility')],
            creative_recommendations_json=creatives,comparisons_json=proposals))
    return iter([dict(tool='get_evidence',args={}), dict(tool='allocate',args={})]
                + [submit('unknown') for _ in range(bad)] + [submit(sid)])


class AgentTests(unittest.TestCase):
    def setUp(self):
        mock = patch('agent.review',return_value={'checks':[{'complete':True}]})
        mock.start()
        self.addCleanup(mock.stop)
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
        actions = iter([dict(tool='allocate',args={}),dict(tool='submit_plan',args=invalid),
                        dict(tool='submit_plan',args=args)])
        _,plan,trace = run_agent(e,{},lambda ctx:next(actions))
        self.assertFalse(trace['fallback'])
        self.assertIn('comparisons_json: []',trace['actions'][1]['error'])
        self.assertEqual(trace['actions'][0]['result']['allocated_usd'],157)
        self.assertIn('US Pacific ad_58',plan['rationale'])
        self.assertIn('20/25',plan['rationale'])
        self.assertEqual(plan['rationale'].count('USD 3 remaining'),1)
        self.assertIn('Revisit after updated evidence.',plan['rationale'])
        self.assertIn('delivery_227',{v['source_id'] for v in plan['evidence_refs_json']})

    def test_prose_recovery(self):
        for accepted in (True,False):
            e = self.store.start(self.requests[1])
            actions = list(script(e))
            draft = actions[-1]['args']
            draft['rationale'] = 'Invented 999999 outcomes.'
            draft['evidence_refs_json'][0]['detail'] = 'Invented 888888 outcomes.'
            actions = iter(actions + [actions[-1]])
            audit = dict(checks=[dict(complete=accepted,reason='coverage')])
            with patch('agent.review',return_value=audit) as review:
                _,plan,trace = run_agent(e,{},lambda ctx:next(actions))
                review.assert_called_once()
            self.assertTrue(trace['actions'][-1]['prose_fallback'])
            self.assertEqual(trace['fallback'],not accepted)
            self.assertNotIn('Invented',json.dumps(plan))
            locked = trace['actions'][1]['result']['allocations_json']
            self.assertTrue(locked)
            self.assertEqual(plan['allocations_json'],locked if accepted else [])

    def test_feedback(self):
        for bad in [1,2]:
            actions = script(self.e,bad)
            _,plan,trace = run_agent(self.e,{},lambda ctx:next(actions))
            self.assertIn('error',trace['actions'][2])
            self.assertEqual(trace['fallback'],bad==2)
            if bad==2:
                self.assertEqual(plan['allocations_json'],[])

    def test_candidate_check(self):
        actions = iter([dict(tool='get_evidence',args={}),
                        dict(tool='check_plan',args=dict(allocations=[])),*script(self.e)])
        _,_,trace = run_agent(self.e,{},lambda ctx:next(actions))
        result = trace['actions'][1]['result']
        self.assertFalse(result['valid'])
        self.assertIn('budget',result['violations'])

    def test_boundaries(self):
        _,_,trace = run_agent(self.e,{},lambda ctx:dict(tool='get_evidence',args={'as_of':'future'}))
        self.assertEqual(len(trace['actions']),12)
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
