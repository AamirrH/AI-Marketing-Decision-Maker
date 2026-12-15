import io
import json
import os
import unittest
from unittest.mock import patch

from evidence import DATA, Store, read
from media import ask, require
from extract import extract
from judge import interpret, review
from allocate import decide
from explain import explain
from verify import check


def response(obj):
    return io.BytesIO(json.dumps(dict(usageMetadata=dict(promptTokenCount=4,totalTokenCount=6),
        candidates=[dict(content=dict(parts=[dict(text=json.dumps(obj))]))])).encode())


@patch.dict(os.environ, GEMINI_MODEL='test', GEMINI_VIDEO_MODEL='test-video',
            GEMINI_API_KEY='placeholder', GEMINI_INPUT_USD_PER_MILLION='1',
            GEMINI_OUTPUT_USD_PER_MILLION='2')
class OfflineModelTest(unittest.TestCase):
    @patch.dict(os.environ,GEMINI_EXPLANATION_MODEL='writer',GEMINI_EXPLANATION_THINKING_BUDGET='0')
    @patch('urllib.request.urlopen')
    def test_writer_thinking(self,send):
        calls = []
        for stage in ('decision','explain'):
            send.return_value = response({'ok':True})
            ask(calls,stage,'test',dict(output_token_limit=500),lambda a:None)
            settings = json.loads(send.call_args.args[0].data)['generationConfig']
            self.assertEqual(settings.get('thinkingConfig'),{'thinkingBudget':0} if stage=='explain' else None)
        self.assertEqual([c['model'] for c in calls],['test','writer'])

    @patch('urllib.request.urlopen')
    def test_media_retry(self, send):
        send.side_effect = [response({}),response({'ok':True})]
        calls = []
        path = next((DATA/'media').rglob('*.mp4'))
        obj = ask(calls,'media','test',{},lambda a: require(a['ok'],'ok'),path)
        self.assertTrue(obj['ok'])
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0]['cost'],8e-6)
        part = json.loads(send.call_args.args[0].data)['contents'][0]['parts'][1]
        self.assertEqual(part['inlineData']['mimeType'],'video/mp4')

    @patch('urllib.request.urlopen')
    def test_review(self, send):
        e = Store().collect(read('sample_marketing_requests')[0])
        x = extract(e)
        cache = {p:dict(description={}) for d in e['deliveries']
                 for p in (d['media_path'] or '').splitlines()}
        calls = []
        send.return_value = response(dict(markets=[],cleared=[],excluded=[],comparisons=[],
            languages=[],windows=[],conflicts=[],deductions=[],contributions=[],
            forecast=False,uncertainty=False,test=False,creative=False,
            counting_rule='qualified event',test_terms={}))
        self.assertTrue(interpret(e,x,calls,cache))
        plan = decide(e,x)
        explain(e,x,plan)
        findings = {t['comparison_id']:'Descriptive only.' for t in plan['comparisons_json']}
        send.side_effect = [response(dict(findings=findings,creative=[],proposal={})),
                            response(dict(rationale='Unsupported 987654321.')),
                            response(dict(rationale='Use the supported placements.'))]
        self.assertTrue(review(e,plan,cache,calls))
        self.assertEqual(len(calls),4)
        self.assertFalse(check(e,x,plan))
