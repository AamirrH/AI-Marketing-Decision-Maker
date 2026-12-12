import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import bedrock


def response(content='{}',stop='end_turn'):
    return io.BytesIO(json.dumps(dict(usage=dict(inputTokens=100,outputTokens=10),
        stopReason=stop,output=dict(message=dict(content=[dict(text=content)])))).encode())


class BedrockTests(unittest.TestCase):
    def setUp(self):
        self.settings = dict(MODEL_PROVIDER='bedrock',AWS_BEARER_TOKEN_BEDROCK='dummy-only')
        self.client = bedrock.Converse(self.settings)
        self.calls = []

    def send(self):
        return self.client.ask(self.calls,'decision','test',dict(output_token_limit=500),lambda a:None,None)

    def test_guard(self):
        with patch.object(bedrock,'ROOT') as root, self.assertRaises(SystemExit):
            bedrock.configure(False)
        root.__truediv__.assert_not_called()
        for setting in [dict(AWS_REGION='bad.host'),dict(AWS_BEARER_TOKEN_BEDROCK=''),
                        dict(BEDROCK_MAX_USD='nan')]:
            with self.assertRaises(SystemExit):
                bedrock.Converse(dict(self.settings,**setting))

    def test_request_and_limit(self):
        with patch.object(self.client.opener,'open',return_value=response()) as send:
            self.client.limit=0.00001
            self.assertEqual(self.send(),{})
            req = send.call_args.args[0]
            self.assertEqual(req.get_header('Authorization'),'Bearer dummy-only')
            self.assertEqual(json.loads(req.data)['inferenceConfig']['maxTokens'],500)
            self.assertAlmostEqual(self.client.spent,0.000055)
            self.assertNotIn('dummy-only',str(self.calls))
            with self.assertRaises(SystemExit):
                self.send()
            send.assert_called_once()

    @patch('bedrock.time.sleep')
    def test_retry_and_partial(self,sleep):
        with patch.object(self.client.opener,'open',side_effect=[
                HTTPError('mock',429,'slow',{},None),response('{}','max_tokens')]):
            self.assertIsNone(self.send())
        sleep.assert_called_once()
        self.assertEqual(self.calls[0]['invalid'],'IncompleteResponse')
