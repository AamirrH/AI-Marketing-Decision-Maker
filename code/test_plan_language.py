import unittest
from plan_language import predicate, transform, validate, value


class LanguageTests(unittest.TestCase):
    def test_relative_threshold(self):
        rows = [dict(region='west',n=n) for n in (2,4,6)]
        med = transform(dict(op='aggregate',group_by=['region'],field='n',function='median',
                             **{'as':'median'}),rows,{}, {})
        joined = transform(dict(op='compare',against='m',on=['region'],field='median',
                                **{'as':'baseline'}),rows,{'m':med},{})
        keep = transform(dict(op='filter',where=[['n','gte',['multiply','$row.baseline',1.15]]]),
                         joined,{}, {})
        self.assertEqual([r['n'] for r in keep],[6])

    def test_unknown(self):
        self.assertIsNone(predicate(['not',['x','gt',0]],{'x':None},{}))
        self.assertIsNone(value(['divide',1,0],{},{}))
        with self.assertRaises(ValueError):
            value(['eval','x'],{},{})

    def test_scope_and_dates(self):
        p = dict(intent='check',parameters=[dict(id='n',value=30,unit='count',source='question',
                 quote='30 on 2026-02-01')],steps=[],answer_requirements=[],unresolved_requirements=[])
        with self.assertRaisesRegex(ValueError,'future'):
            validate(p,dict(question='30 on 2026-02-01',as_of='2026-01-01'),'')
        p['parameters'][0]['quote'] = '30'
        with self.assertRaisesRegex(ValueError,'future'):
            validate(p,dict(question='30 on 2026-02-01',as_of='2026-01-01'),'')
        p.update(parameters=[],steps=[{'id':'a','op':'allocate','from':'a'}])
        with self.assertRaisesRegex(ValueError,'earlier'):
            validate(p,{},'')
