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
