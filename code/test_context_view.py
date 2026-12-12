import unittest
from evidence import Store,read
from context_view import package


class ContextTests(unittest.TestCase):
    def test_scope_identity_and_unsettled_status(self):
        store = Store()
        self.addCleanup(store.db.close)
        excluded = pending = False
        for r in read('sample_marketing_requests'):
            e = store.start(r)
            e.fetch(scopes_only=True)
            e.fetch(include_ineligible=True)
            view = package(e,{})
            for raw,scope in zip(e['scopes'],view['scopes'],strict=True):
                self.assertEqual(raw,{k:v for k,v in scope.items() if k!='candidates'})
                for m in scope['candidates']:
                    excluded |= not scope['eligible']
                    if m['secondary_status']=='pending':
                        pending = True
                        self.assertIsNone(m['passes'])
                        self.assertIsNone(m['secondary_pct'])
                    self.assertTrue(m['deliveries'])
        self.assertTrue(excluded and pending)
