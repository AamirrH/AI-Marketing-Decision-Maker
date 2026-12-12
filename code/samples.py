import json
from evidence import read, Store
from extract import extract
from allocate import decide


def signature(items):
    return sorted((a['scope']['scope_id'], a['ad_variant_id'], a['allocation_usd']) for a in items)


if __name__ == '__main__':
    store = Store()
    expected = {x['case_id']: x for x in read('sample_output')}
    failures = 0
    for i, r in enumerate(read('sample_marketing_requests')):
        e = store.collect(r)
        plan = decide(e, extract(e))
        actual = signature(plan['allocations_json'])
        metrics = {(m['scope']['scope_id'],m['ad_variant_id']):m for m in plan['decision_metrics_json']}
        for m in json.loads(expected[r['case_id']]['decision_metrics_json']):
            key = m['scope']['scope_id'],m['ad_variant_id']
            if key not in metrics or any(metrics[key][k]['value'] != m[k]['value']
                                         for k in ('primary','secondary')):
                raise ValueError('metric mismatch', i, key)
        wanted = signature(json.loads(expected[r['case_id']]['allocations_json']))
        if actual != wanted:
            failures += 1
            print(i, actual, wanted)
    print('Allocation matches:', len(expected)-failures, '/', len(expected))
    raise SystemExit(bool(failures))
