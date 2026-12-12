import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import router
from evidence import DATA
from media import ask


class RouterTests(unittest.TestCase):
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
        sleep.assert_called_once_with(4)
        self.assertEqual([c['model'] for c in calls], ['video','video','override','judge'])
        self.assertNotIn('placeholder',json.dumps(calls))
        self.assertEqual(sum(c['cost'] for c in calls),0.004)
        for i, kind in [(1,'video_url'),(2,'image_url')]:
            part = json.loads(send.call_args_list[i].args[0].data)['messages'][1]['content'][1]
            self.assertEqual(part['type'],kind)
