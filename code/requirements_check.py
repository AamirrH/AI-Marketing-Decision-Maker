"""One post-decision audit. Missing prose never rewrites a booking."""
from context_view import package
from media import ask, require


def evaluate_plan(e,x,plan,cache,calls):
    prompt = """Audit the plan against every request clause and the supplied evidence.
Return JSON verdict PASS, FAIL or REVIEW and a specific reason identifying missing
requirements or unsupported claims. Check audience identity, counting, ranking,
limits, time windows, any required creative or proposed test, both decision metrics,
comparison integrity and cited claims. Distinguish reported per-placement counts
from cross-placement uniqueness. Flag material uncertainty. Do not demand proof
of claims the plan does not make. Check what would change the decision."""
    def validate(a):
        require(a['verdict'] in ('PASS','FAIL','REVIEW') and isinstance(a['reason'],str)
                and a['reason'].strip(),'verdict and reason')
    view = package(e,cache,x)
    cited = {v['source_id'] for field in ('creative_recommendations_json','evidence_refs_json')
             for v in plan[field]}
    detail = []
    for d in e['deliveries']:
        if d['ad_source']=='peer':
            detail.append(d)
        else:
            for table in ('outcome_reports','secondary_reports','video_segment_metrics'):
                detail.extend(row for row in d[table] if d['delivery_id'] in cited
                              or cited.intersection(row.values()))
    paths = {p for d in e['deliveries'] for p in (d['media_path'] or '').splitlines() if p}
    return ask(calls,'evaluate',prompt,dict(request=e['request'],brief=e['brief'],
               evidence=view,cited_records=detail,plan=plan,clearance=x.get('reviews',{}),
               media={p:cache[p]['description'] for p in paths if p in cache}),validate)
