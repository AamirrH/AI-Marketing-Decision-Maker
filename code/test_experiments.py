import unittest
from collections import Counter
from evidence import Store, read
from tools import Tools
from planning import allocate
from experiments import summary


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)

    def test_all_scored_assignments(self):
        counts = Counter()
        for r in read('marketing_requests'):
            e = self.store.start(r)
            tools = Tools(e,{},[])
            for cid, assignments in tools.read('get_ab_tests',{}).items():
                counts['tests'] += 1
                result = tools.read('analyze_ab_test',dict(comparison_id=cid))
                self.assertEqual(len(result['arms']),2)
                self.assertTrue(summary(result))
                observed = []
                for arm in result['arms']:
                    parts = arm['deliveries']
                    observed.extend((p['delivery_id'],arm['arm_id']) for p in parts)
                    if len(parts)>1:
                        counts['multiple'] += 1
                        if arm['pooled']:
                            counts['pooled'] += 1
                            for field in ('numerator','denominator'):
                                self.assertEqual(arm['metrics']['secondary'][field],
                                    sum(p['metrics']['secondary'][field] for p in parts))
                        else:
                            self.assertIsNone(arm['metrics'])
                            self.assertTrue(arm['warnings'])
                self.assertCountEqual(observed,[(a['delivery_id'],a['arm_id']) for a in assignments])
                counts['assignments'] += len(observed)
                if any(not a['scope_eligible'] for a in assignments):
                    counts['mixed'] += 1
                    excluded = {a['scope_id'] for a in assignments if not a['scope_eligible']}
                    self.assertFalse(any(m['scope']['scope_id'] in excluded
                        for m in allocate(tools)[1]['decision_metrics_json']))
                self.assertEqual(self.store.replay(r,e),e)
        self.assertEqual([counts[k] for k in ('tests','assignments','multiple','mixed')],[96,206,14,4])
        self.assertGreater(counts['pooled'],0)
        self.assertLess(counts['pooled'],14)

    def test_submit_requires_both_arms(self):
        from agent import run_agent
        from unittest.mock import patch
        e = self.store.start(read('sample_marketing_requests')[0])
        def choose(ctx):
            history = ctx['history']
            if not history:
                return dict(tool='get_ab_tests',args={})
            cid = next(iter(history[0]['result']))
            if len(history)==1:
                return dict(tool='analyze_ab_test',args=dict(comparison_id=cid))
            if len(history)==2:
                return dict(tool='allocate',args={})
            test = history[1]['result']
            arms = [a['arm_id'] for a in test['arms']]
            return dict(tool='submit_plan',args=dict(rationale='Respect the secondary ceiling.',
                evidence_refs_json=[dict(source_id=cid,detail='Assignment records')],
                creative_recommendations_json=[],comparisons_json=[dict(status='analyzed',
                    comparison_id=cid,arms=arms[:1] if len(history)==3 else arms,
                    varied=test['changed_element'],held_fixed=test['held_fixed'],
                    finding='The cheaper variant missed the ceiling.')]))
        e['request'] = dict(e['request'],question='Analyze the completed comparison.')
        with patch('agent.review',return_value={'checks':[{'complete':True}]}):
            _,plan,trace = run_agent(e,{},choose)
        self.assertFalse(trace['fallback'])
        self.assertIn('each visible experimental arm',trace['actions'][3]['error'])
        finding = plan['comparisons_json'][0]['finding']
        self.assertIn('12.0%',finding)
        self.assertIn('4.0%',finding)

    def test_cutoff_and_case(self):
        rows = read('sample_marketing_requests')
        t = Tools(self.store.start(rows[0]),{},[])
        cid = next(iter(t.tests()))
        test = t.analyze_test(cid)
        self.assertEqual(sorted(a['metrics']['primary']['value'] for a in test['arms']),[6,9])
        for r in (dict(rows[0],as_of='1900-01-01'),rows[1]):
            with self.assertRaises(ValueError):
                Tools(self.store.start(r),{},[]).analyze_test(cid)
