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

    def test_sydney_requires_explicit_global_routing(self):
        settings = dict(self.settings,AWS_REGION='ap-southeast-2')
        for override in ({},dict(BEDROCK_MODEL=bedrock.MODEL)):
            with self.assertRaisesRegex(SystemExit,'outside Australia'):
                bedrock.Converse(dict(settings,**override))
        client = bedrock.Converse(dict(settings,BEDROCK_MODEL=bedrock.GLOBAL_MODEL))
        self.assertEqual(client.url,'https://bedrock-runtime.ap-southeast-2.amazonaws.com/'
                         'model/global.amazon.nova-2-lite-v1:0/converse')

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

    def test_sample_pipeline(self):
        import tempfile
        from pathlib import Path
        from contextlib import closing
        from evidence import Store,read
        import live_samples
        from benchmark import scripted
        from context_view import package
        store = Store()
        with closing(store.db),tempfile.TemporaryDirectory(dir=live_samples.ROOT) as folder:
            r = read('sample_marketing_requests')[13]
            e = store.start(r)
            e.fetch(scopes_only=True)
            e.fetch(include_ineligible=True)
            draft = scripted(dict(bookings=[],evidence=package(e,{})))
            replies = [response(json.dumps(scripted({}))),response(json.dumps(draft))]
            with patch.object(bedrock,'ROOT',Path(folder)),patch.dict('os.environ',
                    dict(self.settings,AWS_REGION='ap-southeast-2',BEDROCK_MODEL=bedrock.GLOBAL_MODEL),clear=True),patch.object(live_samples,'BASE',Path(folder)),patch.object(
                    bedrock,'client',None),patch('bedrock.build_opener') as opener,patch('builtins.print'):
                send = opener.return_value.open
                send.side_effect = replies
                self.assertEqual(live_samples.run(store,[r],True,True,True),0)
                self.assertEqual(send.call_count,2)
                summary = json.loads(next(Path(folder).glob('*/summary.json')).read_text())[0]
                self.assertFalse(summary['prose_fallback'])
                self.assertAlmostEqual(summary['estimated_case_usd'],0.00011)
