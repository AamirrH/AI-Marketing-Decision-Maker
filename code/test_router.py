import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import router
from evidence import DATA
from media import ask


class RouterTests(unittest.TestCase):
    @patch('time.monotonic')
    @patch('time.sleep')
    def test_batches(self, sleep, clock):
        now = [0]
        clock.side_effect = lambda: now[0]
        sleep.side_effect = lambda seconds: now.__setitem__(0, now[0]+seconds)
        queue = router.BatchPacer(2, 10, 15)
        for _ in range(4):
            queue.wait()
        self.assertEqual(list(queue.starts), [0,4,14,18])
        queue.cooldown('25', 0)
        queue.wait()
        self.assertEqual(queue.starts[-1],43)

    @patch.dict(router.config, {}, clear=True)
    @patch.dict('os.environ', {'LLM_MODEL':'override'}, clear=True)
    @patch('router.ROOT')
    @patch('time.sleep')
    @patch('urllib.request.urlopen')
    def test_routes(self, send, sleep, root):
        path = root.__truediv__.return_value
        path.read_text.return_value = ('OPENROUTER_API_KEY="placeholder"\nVLM_MODEL=video\n'
                                       'LLM_MODEL=text\nEVALUATOR_MODEL=judge\nMAX_RETRIES=1')
        router.configure()
        root.__truediv__.assert_called_with('.env')
        def reply():
            return io.BytesIO(json.dumps(dict(usage=dict(prompt_tokens=3,completion_tokens=2,cost=0.001),
                choices=[dict(message=dict(content='{}'))])).encode())
        send.side_effect = [HTTPError('mock',429,'slow',{'Retry-After':'4'},None),
                            reply(),reply(),reply(),reply()]
        calls = []
        for stage,ext in [('media','mp4'),('media','jpg'),('extract',None),('evaluate',None)]:
            media = next((DATA/'media').rglob('*.'+ext)) if ext else None
            ask(calls,stage,'test',{},lambda obj: None,media)
        self.assertEqual(sleep.call_count,4)
        self.assertEqual(router.config["pacer"].count,5)
        self.assertEqual([c['model'] for c in calls], ['video','video','override','judge'])
        self.assertNotIn('placeholder',json.dumps(calls))
        self.assertEqual(sum(c['cost'] for c in calls),0.004)
        for i, kind in [(1,'video_url'),(2,'image_url')]:
            part = json.loads(send.call_args_list[i].args[0].data)['messages'][1]['content'][1]
            self.assertEqual(part['type'],kind)

    @patch.dict(router.config,dict(LLM_MODEL='test',OPENROUTER_API_KEY='placeholder',
                                  pacer=router.BatchPacer(5,10,15)),clear=True)
    @patch('urllib.request.urlopen')
    def test_bounded_response(self,send):
        send.return_value = io.BytesIO(json.dumps(dict(usage=dict(prompt_tokens=4,
            completion_tokens=2,cost=0),choices=[dict(message=dict(content='invalid'))])).encode())
        calls = []
        self.assertIsNone(ask(calls,'explain','test',dict(output_token_limit=500),lambda x:None))
        send.assert_called_once()
        self.assertEqual(json.loads(send.call_args.args[0].data)['max_tokens'],500)
        self.assertIn('invalid',calls[0])

    @patch.dict(router.config,dict(LLM_MODEL='test',OPENROUTER_API_KEY='placeholder',
                                  pacer=router.BatchPacer(5,10,15)),clear=True)
    @patch('urllib.request.urlopen')
    def test_reasoning_exhaustion(self,send):
        from live_samples import usage
        send.return_value = io.BytesIO(json.dumps(dict(usage=dict(prompt_tokens=4,
            completion_tokens=2048,completion_tokens_details=dict(reasoning_tokens=2048),cost=0),
            choices=[dict(finish_reason='length',native_finish_reason='MAX_TOKENS',
                          message=dict(content=None,reasoning='private'))])).encode())
        calls = []
        self.assertIsNone(ask(calls,'explain','test',dict(output_token_limit=2048),lambda x:None))
        report = usage(dict(calls=calls,planning_token_budget=16000,rounds=[]))
        self.assertEqual(report['total_tokens'],2052)
        event = report['explanations'][0]
        self.assertEqual(event['finish_reason'],'length')
        self.assertEqual(event['reasoning_tokens'],2048)
        self.assertEqual(event['invalid'],'EmptyContent')
        self.assertNotIn('private',json.dumps(calls))

    @patch.dict(router.config,dict(LLM_MODEL='planner:free',VLM_MODEL='video:free',
                EXPLANATION_MODEL='writer',OPENROUTER_API_KEY='placeholder',
                pacer=router.BatchPacer(5,10,15)),clear=True)
    @patch('urllib.request.urlopen')
    def test_writer_isolation(self,send):
        from live_samples import run
        with patch('router.configure'), self.assertRaisesRegex(SystemExit,'free'):
            run(None,[],True)
        send.assert_not_called()
        calls = []
        for stage in ('decision','explain','evaluate'):
            send.return_value = io.BytesIO(json.dumps(dict(usage=dict(prompt_tokens=1,
                completion_tokens=2,cost=0),choices=[dict(message=dict(content='{}'))])).encode())
            with patch('time.sleep'):
                ask(calls,stage,'test',dict(output_token_limit=500),lambda x:None)
            body = json.loads(send.call_args.args[0].data)
            self.assertEqual(body.get('reasoning'),{'effort':'low'} if stage=='explain' else None)
        self.assertEqual([c['model'] for c in calls],['planner:free','writer','planner:free'])
        self.assertIsNone(calls[1]['reasoning_tokens'])
