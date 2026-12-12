"""Replay scored traces, compare with source data and report run usage."""
import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from evidence import ROOT, DATA, read, Store
from media import ask, require, CACHE
from verify import check
from clearance import replay_clearance
from requirements_check import omissions, validate_review
from grounding import ground, repair_prose
from main import compact

TRACES = HERE.parent/'traces'


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def report(calls, count, cached):
    lines = ['# Run usage', '', f'{count} requests. Cached media files reused: {cached}.',
             'OpenRouter costs use response usage. Direct Gemini estimates use configured token rates.',
             '', '|Provider / model / stage|Calls|Input|Output|Tokens|Estimated USD|',
             '|---|---:|---:|---:|---:|---:|']
    stats = defaultdict(list)
    for c in calls:
        stats[' / '.join(c[k] for k in ('provider','model','stage'))].append(c)
    stats['Total'] = calls
    for name, group in stats.items():
        i, o, cost = [sum(c[k] for c in group) for k in ('input','output','cost')]
        lines.append(f'|{name}|{len(group)}|{i}|{o}|{i+o}|{cost:.8f}|')
    lines += ['', f'Per request: {(i+o)/count:.2f} tokens, USD {cost/count:.8f}.']
    if not calls:
        lines.append('Offline run. No provider, model, media inference or model-based evaluation used.')
    (HERE/'usage_report.md').write_text('\n'.join(lines)+'\n',encoding='utf8',newline='\n')


def evaluate(gemini):
    store = Store()
    media = load(TRACES/'media.json')
    calls = list(media)
    cache = load(CACHE) if CACHE.exists() else {}
    source = {r['case_id']:r for r in read('marketing_requests')}
    output = ROOT/'output.csv'
    require(b'\r' not in output.read_bytes(), 'line endings')
    with output.open(encoding='utf8',newline='') as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames == (DATA/'output.csv').read_text(encoding='utf-8-sig').strip().split(','),'header')
        rows = list(reader)
    require(len(rows)==500 and {a['case_id'] for a in rows}==set(source),'coverage')
    lines = ['# Campaign review', '', 'REVIEW means deterministic checks passed but semantic validation remains open.', '']
    failures = 0
    with (TRACES/'reviews.jsonl').open('w',encoding='utf8',newline='\n') as reviews:
        for row in rows:
            cid = row.pop('case_id')
            trace = load(TRACES/(cid+'.json'))
            e = trace['evidence']
            calls.extend(trace['calls'])
            plan = {}
            for key,v in row.items():
                if key.endswith('_json'):
                    obj = json.loads(v)
                    require(isinstance(obj,list) and all(isinstance(a,dict) for a in obj)
                            and compact(obj)==v, key)
                    plan[key] = obj
                else:
                    plan[key] = float(v) if key=='unallocated_budget_usd' else v
            errors = check(e,trace['extraction'],plan)
            if store.replay(source[cid],e) != e:
                errors.append('source mismatch')
            if 'queries' in e and 'actions' in trace and not trace['fallback']:
                try:
                    replay_clearance(trace,cache)
                    errors.extend(omissions(e,plan))
                    review = trace['actions'][-1]['coverage']
                    validate_review(e,plan,review)
                    if not all(v['complete'] for v in review['checks']):
                        errors.append('incomplete request')
                    event = trace['actions'][-1]
                    args = event['action']['args']
                    if event.get('prose_fallback'):
                        args = repair_prose(args)
                    narrative = ground(e,trace['extraction'],args,plan)
                    if any(plan[k]!=v for k,v in narrative.items()):
                        errors.append('grounding mismatch')
                except (KeyError,TypeError,ValueError,IndexError):
                    errors.append('invalid claim sources')
            if trace['calculations'] != plan:
                errors.append('trace mismatch')
            for m in plan['decision_metrics_json']:
                s = m['secondary']
                if s['status']=='confirmed':
                    raw = 100*s['numerator']/s['denominator']
                    ok = raw<=s['limit'] if s['operator']=='<=' else raw>=s['limit']
                    if ok!=s['meets_limit'] or round(raw,2)!=s['value']:
                        errors.append('secondary arithmetic')
                elif s['meets_limit'] is not None:
                    errors.append('unsettled guardrail')
            verdict = 'REVIEW'
            comment = 'Offline. Check request-specific claims and comparisons.'
            if trace['extraction']['manual']:
                comment = 'Check placement clearance against original media.'
            audit = []
            if gemini:
                def validate(a):
                    require(a['verdict'] in ('PASS','FAIL','REVIEW') and isinstance(a['reason'],str),'verdict')
                paths = {p for d in e['deliveries'] for p in (d['media_path'] or '').splitlines() if p}
                result = ask(audit,'evaluate','Independently assess retrieved evidence, reasoning, calculations, comparison validity, creative claims, and decision against the request. Return verdict PASS, FAIL or REVIEW and reason.',
                             dict(trace=trace,media={p:cache[p] for p in paths}),validate)
                calls.extend(audit)
                if result:
                    verdict, comment = result['verdict'], result['reason']
                else:
                    comment = 'Judge validation failed.'
            if trace.get('fallback') and verdict=='PASS':
                verdict, comment = 'REVIEW', 'Fallback requires review. '+comment
            if errors:
                verdict, comment = 'FAIL', ', '.join(errors)
            failures += verdict=='FAIL'
            reviews.write(compact(dict(case_id=cid,calls=audit,verdict=verdict,reason=comment))+'\n')
            lines.append(f"- **{cid} {verdict}** | {len(e['deliveries'])} deliveries through {source[cid]['as_of']} | "
                         f"{len(plan['decision_metrics_json'])} {source[cid]['objective']} placements replayed | "
                         f"{len(plan['allocations_json'])} funded, USD {plan['unallocated_budget_usd']} held. {comment}")
    (HERE/'evaluation.md').write_text('\n'.join(lines)+'\n', encoding='utf8',newline='\n')
    report(calls,len(rows),max(0,len(cache)-len(media)))
    print(len(rows),'verdicts,',failures,'failures')
    return failures


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--gemini', action='store_true')
    mode.add_argument('--openrouter', action='store_true')
    args = parser.parse_args()
    if args.openrouter:
        import router
        router.configure()
    raise SystemExit(bool(evaluate(args.gemini or args.openrouter)))
