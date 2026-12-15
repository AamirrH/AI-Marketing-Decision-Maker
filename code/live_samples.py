"""Isolated sample-only provider run. Default to a network-free preview."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from contextlib import closing

import router
import bedrock
import gemini
from agent import run_agent
from evidence import ROOT, Store, read
from media import describe
from samples import signature
from verify import check

BASE = ROOT/'tmp'/'live-samples'


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def usage(trace):
    calls = trace['calls']
    tokens = {k:sum(c[k] for c in calls) for k in ('input','output')}
    explanations = [{k:c.get(k) for k in ('model','finish_reason','native_finish_reason',
                    'requested_reasoning','reasoning_tokens','output','output_limit','empty_content','invalid')}
                    for c in calls if c.get('stage')=='explain' or
                    (trace.get('architecture')=='evidence_first' and c.get('stage')=='decision')]
    return dict(architecture=trace.get('architecture'),
                decision_errors=[r['error'] for r in trace['rounds'] if 'error' in r],
                resumed_calls=sum(bool(c.get('resumed')) for c in calls),
                new_model_calls=sum(not c.get('resumed') for c in calls),
                estimated_case_usd=round(sum(c.get('cost',0) for c in calls),8),
                explanations=explanations,model_calls=len(calls),input_tokens=tokens['input'],output_tokens=tokens['output'],
                total_tokens=sum(tokens.values()),planning_token_budget=trace['planning_token_budget'],
                skipped_rounds=[v['stage'] for v in trace['rounds'] if v.get('skipped')])


def run(store, requests, live, allow_paid=False, use_bedrock=False, use_gemini=False):
    catalog = {}
    for r in requests:
        e = store.start(r)
        rows = e.fetch(include_ineligible=True)+e.fetch(peer=True)
        catalog[r['case_id']] = rows
    names = {p for rows in catalog.values() for d in rows
             for p in (d['media_path'] or '').splitlines() if p}
    print(f'{len(requests)} sample(s), {len(names)} unique media files before caching.')
    if not live:
        print('Preview only. Use --gemini, --openrouter or --bedrock --allow-paid to call the models.')
        return 0
    if use_gemini:
        gemini.configure(allow_paid,'samples')
    elif use_bedrock:
        bedrock.configure(allow_paid)
    else:
        router.configure()
    if not use_gemini and not use_bedrock and not allow_paid and any(not model.endswith(':free') for model in (
            router.config['LLM_MODEL'],router.config['VLM_MODEL'],
            router.config.get('EXPLANATION_MODEL') or router.config['LLM_MODEL'])):
        raise SystemExit('Select :free models or explicitly opt in with --allow-paid.')
    folder = BASE/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    folder.mkdir(parents=True)
    print('Results:',folder,flush=True)
    summary, media_calls = [], []
    expected = {r['case_id']:r for r in read('sample_output')}
    for r in requests:
        cid = r['case_id']
        print('Running',cid,flush=True)
        try:
            cache = describe(store,media_calls,rows=catalog[cid],
                             destination=BASE/'media_descriptions.json')
        finally:
            save(folder/'media_calls.json',media_calls)
        if use_gemini:
            e,x,plan,trace = gemini.client.run_case(store,r,cache,run_agent)
        else:
            e = store.start(r)
            x,plan,trace = run_agent(e,cache)
        errors = check(e,x,plan)
        save(folder/(cid+'.json'),dict(evidence=e,extraction=x,calculations=plan,**trace))
        wanted = expected[cid]
        matches = signature(plan['allocations_json'])==signature(json.loads(wanted['allocations_json']))
        matches &= plan['unallocated_budget_usd']==float(wanted['unallocated_budget_usd'])
        actual = {(m['scope']['scope_id'],m['ad_variant_id']):m for m in plan['decision_metrics_json']}
        mismatches, missing = [], []
        for m in json.loads(wanted['decision_metrics_json']):
            key = (m['scope']['scope_id'],m['ad_variant_id'])
            if key not in actual:
                missing.append(key)
            elif any(m[k]['value']!=actual[key][k]['value'] for k in ('primary','secondary')):
                mismatches.append(key)
        row = dict(case_id=cid,allocation_match=matches,metric_differences=mismatches,
                   omitted_metrics=missing,fallback=trace['fallback'],verification_errors=errors,
                   prose_fallback=trace.get('prose_fallback',False),**usage(trace))
        summary.append(row)
        save(folder/'summary.json',summary)
        print(row,flush=True)
    return int(any(not a['allocation_match'] or a['fallback'] or a['verification_errors']
                   or a['metric_differences'] or a['omitted_metrics'] for a in summary))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--case', help='one sample case ID (defaults to the first sample)')
    group.add_argument('--all', action='store_true',help='all worked examples')
    providers = parser.add_mutually_exclusive_group()
    providers.add_argument('--gemini',action='store_true',help='use Google AI Studio')
    providers.add_argument('--bedrock',action='store_true',help='use Amazon Bedrock')
    providers.add_argument('--openrouter',action='store_true',help='enable live requests')
    parser.add_argument('--allow-paid',action='store_true',help='opt into potentially paid inference')
    parser.add_argument('--check-config',action='store_true',help='validate Gemini locally without inference')
    args = parser.parse_args()
    if args.check_config:
        if not args.gemini or args.allow_paid:
            parser.error('use --gemini --check-config without --allow-paid')
        gemini.configure(False,'samples')
        print('Local Gemini settings accepted. No request sent. Account billing and key validity unverified.')
        raise SystemExit(0)
    rows = read('sample_marketing_requests')
    selected = rows if args.all else [r for r in rows if r['case_id']==(args.case or rows[0]['case_id'])]
    if not selected:
        parser.error('Unknown sample ID')
    store = Store()
    with closing(store.db):
        raise SystemExit(gemini.cli(lambda:run(store,selected,args.openrouter or args.bedrock or args.gemini,
                                               args.allow_paid,args.bedrock,args.gemini)))
