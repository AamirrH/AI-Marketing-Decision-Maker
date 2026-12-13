import unittest
from executor import execute_plan
from evidence import Store, read
from tools import Tools
from verify import check
from grounding import template


def default_plan():
    return dict(intent='Apply request objective',parameters=[],answer_requirements=['Explain funding'],
                unresolved_requirements=[],steps=[
        dict(id='history',op='retrieve',source='deliveries'),
        {'id':'options','op':'compute_metrics','from':'history','level':'placement','eligible_only':True},
        {'id':'booking','op':'allocate','from':'options'}])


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

    def test_material_unknown(self):
        self.plan['unresolved_requirements'].append(dict(requirement='approval',reason='missing',
            required_evidence=['signature'],resolution='review',affects_funding=True))
        self.assertFalse(execute_plan(self.t,self.plan,[])[1]['allocations_json'])
