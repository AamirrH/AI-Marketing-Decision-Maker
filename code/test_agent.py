import json
import unittest
from agent import run_agent
from tools import Tools, calculate
from samples import Store, read, signature


def script(e, bad=0):
    sid = e['scopes'][0]['scope_id']
    def submit(source):
        return dict(tool='submit_plan', args=dict(rationale='Review settled results.',
            evidence_refs_json=[dict(source_id=source,detail='scope eligibility')],
            creative_recommendations_json=[],comparisons_json=[]))
    return iter([dict(tool='get_evidence',args={}), dict(tool='allocate',args={})]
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
            e = self.store.collect(r)
            actions = script(e)
            _,plan,trace = run_agent(e,{},lambda ctx:next(actions))
            self.assertFalse(trace['fallback'])
            self.assertEqual(signature(plan['allocations_json']),signature(expected[r['case_id']]))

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
