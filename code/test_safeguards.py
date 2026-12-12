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
