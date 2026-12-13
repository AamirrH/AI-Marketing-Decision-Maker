import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from evidence import ROOT
from gemini_quota import Ledger, Paused, pacific_day


class QuotaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'quota.sqlite'
        self.q = Ledger(self.path)

    @patch('gemini_quota.time.sleep')
    @patch('gemini_quota.time.time')
    def test_persistent_limits(self,clock,sleep):
        clock.return_value = 1770000000
        def advance(seconds):
            clock.return_value += seconds
        sleep.side_effect = advance
        def reserve():
            return Ledger(self.path).reserve('model','decision',60,(12,100,2))
        self.q.finish(reserve(),200,dict(promptTokenCount=55,totalTokenCount=61))
        reserve()
        self.assertGreaterEqual(sleep.call_args.args[0],60)
        with self.assertRaises(Paused):
            reserve()
        self.assertEqual(self.q.totals(),[('model',2,55,6)])
        advance(86400)
        reserve()

    @patch('gemini_quota.urlopen')
    @patch('gemini_quota.time.sleep')
    @patch('gemini_quota.time.time')
    def test_retry(self,clock,sleep,send):
        clock.return_value = 1770000000
        sleep.side_effect = lambda n:setattr(clock,'return_value',clock.return_value+n)
        send.side_effect = [HTTPError('test',429,'limit',{},io.BytesIO(
            b'{"error":{"details":[{"retryDelay":"9s"}]}}')),io.BytesIO(b'{}')]
        self.q.send(None,'model','decision',5,(12,100,5))
        self.assertGreaterEqual(sleep.call_args.args[0],9)
        self.assertEqual(self.q.totals()[0][1],2)

    def test_pacific_midnight(self):
        from datetime import datetime
        for month,hour in [(1,8),(7,7)]:
            now = datetime.fromisoformat(f'2026-{month:02d}-15T0{hour}:00:00+00:00').timestamp()
            self.assertNotEqual(pacific_day(now),pacific_day(now-1))

    @patch('gemini_quota.urlopen')
    def test_pilot(self,send):
        import gemini
        import live_samples
        from benchmark import scripted
        from evidence import Store,read
        from context_view import package
        from contextlib import closing
        root = self.path.parent
        r = read('sample_marketing_requests')[13]
        store = Store()
        def response(obj):
            return io.BytesIO(json.dumps(dict(usageMetadata=dict(promptTokenCount=30,totalTokenCount=60),
                candidates=[dict(finishReason='STOP',content=dict(parts=[
                dict(thought=True,text='hidden'),dict(text=json.dumps(obj))]))])).encode())
        with closing(store.db),patch.object(gemini,'ROOT',root),patch.object(gemini,'BASE',root/'state'),patch.object(
                live_samples,'BASE',root/'results'),patch.object(gemini,'client',None),patch.dict(
                'os.environ',dict(MODEL_PROVIDER='gemini',GEMINI_API_KEY='fake-key',
                                  GEMINI_RPM='60000'),clear=True),patch('builtins.print'):
            e = store.start(r)
            e.fetch(scopes_only=True)
            e.fetch(include_ineligible=True)
            draft = scripted(dict(reference_allocation=[],evidence=package(e,{})))
            send.side_effect = [response({}),HTTPError('mock',429,'limit',{},
                io.BytesIO(b'{"error":{"details":[{"quotaId":"PerDay"}]}}')),response(draft)]
            with self.assertRaises(Paused):
                live_samples.run(store,[r],True,use_gemini=True)
            # Move beyond the server cooldown while preserving the local ledger.
            self.assertEqual(send.call_count,2)
            with patch('gemini_quota.time.time',return_value=2000000000):
                self.assertEqual(live_samples.run(store,[r],True,use_gemini=True),0)
            self.assertEqual(gemini.client.hits,1)
            with patch('live_samples.run_agent',side_effect=AssertionError('replanned')):
                self.assertEqual(live_samples.run(store,[r],True,use_gemini=True),0)
            self.assertEqual(send.call_count,3)
            self.assertEqual(gemini.client.hits,2)
            for path in root.rglob('*.json'):
                self.assertNotIn('fake-key',path.read_text(encoding='utf8'))
                self.assertNotIn('hidden',path.read_text(encoding='utf8'))

    def test_config_routing(self):
        import gemini
        root = self.path.parent
        values = dict(GEMINI_API_KEY='test',GEMINI_MODEL=gemini.DEFAULT,
                      GEMINI_ESCALATION_MODEL='gemini-3.8-flash',GEMINI_EVALUATOR_MODEL='gemini-3.8-flash',
                      GEMINI_THINKING_LEVEL='minimal')
        with patch.object(gemini,'BASE',root):
            g = gemini.Gemini(values,False,'samples')
            self.assertEqual(g.route('evaluate',{},None),'gemini-3.8-flash')
            self.assertEqual(g.route('decision',dict(decision_rounds_remaining=1),None),'gemini-3.8-flash')
            self.assertEqual(g.route('decision',dict(decision_rounds_remaining=3),None),gemini.DEFAULT)
            self.assertEqual(g.limits[gemini.DEFAULT],(12,200000,450))
            self.assertEqual(g.limits['gemini-3.8-flash'],(4,200000,18))
            for bad in (dict(GEMINI_OUTPUT_USD_PER_MILLION='1'),dict(GEMINI_RPD='0'),
                        dict(GEMINI_VIDEO_MODEL='gemini-unknown')):
                with self.assertRaises(SystemExit):
                    gemini.Gemini(dict(values,**bad),False,'samples')

    def test_local_daily_exhaustion(self):
        self.q.finish(self.q.reserve('example','media',10,(12,100,1)),200)
        with patch('gemini_quota.urlopen') as send,self.assertRaises(Paused):
            Ledger(self.path).send(None,'example','media',10,(12,100,1))
        send.assert_not_called()

    @patch.dict('os.environ',{'GEMINI_MODEL':'gemini-stale'},clear=True)
    def test_guard_identifies_only_explicit_settings(self):
        import gemini
        with self.assertRaises(SystemExit) as error:
            gemini.Gemini(dict(GEMINI_MODEL='gemini-stale',GEMINI_API_KEY='sensitive',
                GEMINI_OUTPUT_USD_PER_MILLION='2',GEMINI_VIDEO_MODEL='gemini-old'),False,'samples')
        message = str(error.exception)
        self.assertIn('GEMINI_MODEL (process environment',message)
        self.assertIn('GEMINI_OUTPUT_USD_PER_MILLION (root .env)',message)
        self.assertIn('GEMINI_VIDEO_MODEL (root .env)',message)
        self.assertNotIn('GEMINI_EVALUATOR_MODEL',message)
        self.assertNotIn('gemini-stale',message)
        self.assertNotIn('sensitive',message)
