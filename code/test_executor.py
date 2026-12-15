import unittest
from executor import execute_plan
from evidence import Store, read
from tools import Tools
from verify import check
from grounding import template


from benchmark import default_plan


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.e = self.store.start(read('sample_marketing_requests')[1])
        self.t = Tools(self.e,{},[])
        self.plan = default_plan()

    def test_claim(self):
        self.plan['parameters'] = [dict(id='claim',unit='count',value=30,source='question',quote='30')]
        self.plan['steps'][1:1] = [
            {'id':'audit','op':'compute_metrics','from':'history','level':'delivery'},
            {'id':'matches','op':'filter','from':'audit',
             'where':[['region','eq','Chicago'],['qualifying_outcomes','eq','$parameters.claim']]}]
        x,locked,view = execute_plan(self.t,self.plan,[])
        self.assertEqual([m['eligible'] for m in view['matches']],[0])
        narrative = template(self.e,locked,x)
        self.assertIn('Chicago (ineligible',narrative['rationale'])
        self.assertIn('30 confirmed',narrative['rationale'])
        self.assertIn(view['matches'][0]['delivery_id'],
                      {ref['source_id'] for ref in narrative['evidence_refs_json']})
        self.assertTrue(locked['allocations_json'])
        self.assertFalse(check(self.e,x,dict(locked,**template(self.e,locked))))

    def test_restrictions(self):
        self.plan['steps'].insert(-1,{'id':'pool','op':'filter','from':'options',
                                     'where':[['region','eq','missing']]})
        self.plan['steps'][-1]['from']='pool'
        self.assertFalse(execute_plan(self.t,self.plan,[])[1]['allocations_json'])
        self.plan['steps'][0]['source']='peers'
        with self.assertRaisesRegex(ValueError,'campaign placement'):
            execute_plan(self.t,self.plan,[])

    def test_no_unquoted_threshold(self):
        self.plan['steps'].insert(-1,{'id':'pool','op':'filter','from':'options',
            'where':'[["qualifying_outcomes","gte",999]]'})
        with self.assertRaisesRegex(ValueError,'quoted'):
            execute_plan(self.t,self.plan,[])
        self.assertFalse(self.e['queries'])

    def test_material_unknown(self):
        self.plan['unresolved_requirements'].append(dict(requirement='approval',reason='missing',
            required_evidence=['signature'],resolution='review',affects_funding=True))
        self.assertFalse(execute_plan(self.t,self.plan,[])[1]['allocations_json'])
