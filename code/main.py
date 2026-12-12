import argparse
import gemini as google
from agent import run_agent
from media import describe
import csv
import json
from evidence import ROOT, DATA, Store, read
from allocate import decide
from extract import extract
from explain import explain
from verify import check

CODE = ROOT / 'code'


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def run(gemini=False):
    store = Store()
    requests = read('marketing_requests')
    fields = (DATA/'output.csv').read_text(encoding='utf-8-sig').strip().split(',')
    traces = CODE/'traces'
    traces.mkdir(exist_ok=True)
    media_calls = []
    cache = describe(store, media_calls) if gemini else {}
    (traces/'media.json').write_text(compact(media_calls), encoding='utf8')
    rows = []
    for r in requests:
        e = store.start(r)
        if not gemini:
            e.fetch()
        if gemini and google.client:
            e,x,plan,details = google.client.run_case(store,r,cache,run_agent)
        elif gemini:
            x, plan, details = run_agent(e, cache)
        else:
            x = dict(extract(e),eligible_only=True)
            e.fetch(include_ineligible=True,experiments=True)
            plan = decide(e, x)
            explain(e, x, plan)
            details = dict(calls=[],fallback=True)
        errors = check(e, x, plan)
        if errors:
            raise ValueError(r['case_id'], errors)
        trace = dict(evidence=e, extraction=x, calculations=plan, **details)
        (traces/(r['case_id']+'.json')).write_text(compact(trace), encoding='utf8')
        row = dict(case_id=r['case_id'])
        for k,v in plan.items():
            if k.endswith('_json'):
                if not isinstance(v,list) or not all(isinstance(z,dict) for z in v):
                    raise ValueError(k)
                v = compact(v)
            row[k] = v
        rows.append(row)
    if len(rows)!=500 or len({a['case_id'] for a in rows})!=500:
        raise ValueError('case coverage')
    with (ROOT/'output.csv').open('w', newline='', encoding='utf8') as f:
        writer = csv.DictWriter(f, fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), 'plans written')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--gemini', action='store_true')
    mode.add_argument('--openrouter', action='store_true')
    mode.add_argument('--bedrock', action='store_true')
    parser.add_argument('--allow-paid', action='store_true',help='allow paid models')
    args = parser.parse_args()
    if args.gemini:
        google.configure(args.allow_paid)
    if args.bedrock:
        import bedrock
        bedrock.configure(args.allow_paid)
    if args.openrouter:
        import router
        router.configure()
    google.cli(lambda:run(args.gemini or args.openrouter or args.bedrock))
