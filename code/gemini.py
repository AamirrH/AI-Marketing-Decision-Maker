"""Gemini configuration and resumable GenerateContent requests."""
import hashlib
import json
import math
import os
import re
from urllib.request import Request

from evidence import ROOT, DATA
from pathlib import Path
from gemini_quota import Ledger, Paused

BASE = ROOT/'tmp'/'gemini'
DEFAULT = 'gemini-3.5-flash-lite'
ROUTES = ('MODEL','VIDEO_MODEL','EXPLANATION_MODEL','EVALUATOR_MODEL','ESCALATION_MODEL')
KEYS = {'MODEL_PROVIDER'} | {'GEMINI_'+k for k in ROUTES+(
    'API_KEY','RPM','TPM','RPD','INPUT_USD_PER_MILLION','OUTPUT_USD_PER_MILLION',
    'ESCALATION_RPM','ESCALATION_TPM','ESCALATION_RPD','THINKING_LEVEL',
    'EXPLANATION_THINKING_BUDGET','RUN_ID')}
client = None


def settings():
    values = {}
    path = ROOT/'.env'
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key,sep,value = line.strip().removeprefix('export ').partition('=')
            if sep and key.strip() in KEYS:
                values[key.strip()] = value.split(' #',1)[0].strip().strip(chr(34)+chr(39))
    values.update({k:os.environ[k] for k in KEYS if os.getenv(k)})
    return values


def configure(allow_paid=False,group='scored'):
    global client
    client = None
    client = Gemini(settings(),allow_paid,group)
    print('Gemini models:',sorted(set(client.models.values())))
    print('Local usage today (model, attempts, input, output):',client.ledger.totals())
    return client


class Gemini:
    def __init__(self,values,allow_paid,group):
        if values.get('MODEL_PROVIDER','gemini').lower()!='gemini':
            raise SystemExit('Expected MODEL_PROVIDER=gemini')
        self.key = values.get('GEMINI_API_KEY','')
        if not re.fullmatch('[!-~]+',self.key):
            raise SystemExit('Set GEMINI_API_KEY in the root configuration or process environment.')
        primary = values.get('GEMINI_MODEL') or DEFAULT
        self.models = {k:values.get('GEMINI_'+k) or primary for k in ROUTES[:-1]}
        if values.get('GEMINI_ESCALATION_MODEL'):
            self.models['ESCALATION_MODEL'] = values['GEMINI_ESCALATION_MODEL']
        if any(not re.fullmatch('gemini-[A-Za-z0-9._-]+',m) for m in self.models.values()):
            raise SystemExit('Use Gemini model identifiers without a path.')
        self.level = values.get('GEMINI_THINKING_LEVEL','').lower()
        if self.level not in ('','minimal','low','medium','high'):
            raise SystemExit('Invalid GEMINI_THINKING_LEVEL')
        try:
            self.rates = [float(values.get('GEMINI_'+k+'_USD_PER_MILLION','0'))
                          for k in ('INPUT','OUTPUT')]
            if not all(math.isfinite(n) and n>=0 for n in self.rates):
                raise ValueError
            self.limits = {}
            for model in self.models.values():
                alt = model!=primary
                prefix = 'GEMINI_ESCALATION_' if alt else 'GEMINI_'
                defaults = (4,200000,18) if alt else (12,200000,450)
                limits = tuple(int(values.get(prefix+k,v)) for k,v in zip(('RPM','TPM','RPD'),defaults))
                if min(limits)<1:
                    raise ValueError
                self.limits[model] = limits
        except ValueError:
            raise SystemExit('Invalid Gemini limits or token rates') from None
        if not allow_paid:
            problems = {}
            for route,model in self.models.items():
                if model not in (DEFAULT,'gemini-3.8-flash'):
                    name = 'GEMINI_'+route
                    if not values.get(name):
                        name = 'GEMINI_MODEL'
                    problems[name] = 'model outside the local free-tier list'
            for direction,price in zip(('INPUT','OUTPUT'),self.rates):
                if price:
                    problems['GEMINI_'+direction+'_USD_PER_MILLION'] = 'nonzero rate'
            if problems:
                lines = ['Gemini configuration blocked locally. No request sent.']
                for name,reason in problems.items():
                    source = 'process environment overrides root .env' if os.getenv(name) else 'root .env'
                    lines.append(f'- {name} ({source}): {reason}')
                lines.append('Check AI Studio billing. Free pilot model: '+DEFAULT+
                             '. Zero rates only describe an already free project.')
                raise SystemExit(chr(10).join(lines))
        self.ledger = Ledger(BASE/'usage.sqlite')
        self.namespace = (group,values.get('GEMINI_RUN_ID','default'))
        self.hits = 0
        self.thinking_budget = values.get('GEMINI_EXPLANATION_THINKING_BUDGET')
        stamp = hashlib.sha256()
        for path in sorted(Path(__file__).parent.glob('*.py'))+sorted(DATA.glob('*.sqlite')):
            stamp.update(path.read_bytes())
        self.revision = stamp.hexdigest()

    def run_case(self,store,r,cache,planner):
        from verify import check
        e = store.start(r)
        identity = [self.namespace,self.revision,self.models,self.rates,self.level,
                    self.thinking_budget,os.getenv('PLANNING_TOKEN_BUDGET'),r,e['brief']]
        digest = hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
        path = BASE/'cases'/(digest+'.json')
        def media_hash(snapshot):
            names = {p for d in snapshot['deliveries'] for p in (d['media_path'] or '').splitlines() if p}
            public = {p:cache.get(p,{}).get('description') for p in names}
            return hashlib.sha256(json.dumps(public,sort_keys=True).encode()).hexdigest()
        if path.exists():
            saved = json.loads(path.read_text(encoding='utf8'))
            old,x,plan,trace = saved['case']
            if (media_hash(old)==saved['media'] and store.replay(r,old)==old
                    and not check(old,x,plan)):
                for c in trace['calls']:
                    c['resumed'] = True
                self.hits += len(trace['calls'])
                print('Resuming verified case',r['case_id'],flush=True)
                return old,x,plan,trace
        x,plan,trace = planner(e,cache)
        if not check(e,x,plan):
            path.parent.mkdir(parents=True,exist_ok=True)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(case=[e,x,plan,trace],media=media_hash(e)),
                                      ensure_ascii=False,allow_nan=False),encoding='utf8')
            tmp.replace(path)
        return e,x,plan,trace

    def route(self,stage,data,media):
        if media:
            return self.models['VIDEO_MODEL']
        if stage=='evaluate':
            return self.models['EVALUATOR_MODEL']
        if stage=='explain':
            return self.models['EXPLANATION_MODEL']
        if stage=='decision' and data.get('decision_rounds_remaining')==1:
            return self.models.get('ESCALATION_MODEL',self.models['MODEL'])
        return self.models['MODEL']

    def generate(self,model,stage,body,media):
        if self.level:
            body['generationConfig']['thinkingConfig'] = dict(thinkingLevel=self.level.upper())
        raw = json.dumps(body,ensure_ascii=False,separators=(',',':')).encode()
        digest = hashlib.sha256(json.dumps([self.namespace,model,stage]).encode()+raw).hexdigest()
        path = BASE/'responses'/(digest+'.json')
        if path.exists():
            self.hits += 1
            return json.loads(path.read_text(encoding='utf8')),True
        req = Request('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',
                      raw,headers={'Content-Type':'application/json','x-goog-api-key':self.key})
        text = body['systemInstruction']['parts'][0]['text']+body['contents'][0]['parts'][0]['text']
        estimate = 128+len(text.encode('utf8'))
        if media:
            estimate += 64000 if media.suffix.lower()=='.mp4' else 8192
        result = self.ledger.send(req,model,stage,estimate,self.limits[model])
        if 'usageMetadata' not in result:
            raise Paused('Gemini usage missing. Check the project and model before resuming.')
        # Save only public generated content and usage. No headers or thought fields.
        candidate = (result.get('candidates') or [{}])[0] or {}
        parts = (candidate.get('content') or {}).get('parts',[])
        clean = dict(usageMetadata=result['usageMetadata'],candidates=[dict(
            finishReason=candidate.get('finishReason'),content=dict(parts=[
                dict(text=p['text']) for p in parts if 'text' in p and not p.get('thought')]))])
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(clean,ensure_ascii=False),encoding='utf8')
        tmp.replace(path)
        return clean,False


def cli(fn):
    try:
        return fn()
    except Paused as err:
        raise SystemExit(str(err)+' Rerun the same command to resume.') from None
