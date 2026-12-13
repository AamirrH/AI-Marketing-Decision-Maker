"""Single-response campaign recommendation contract."""

PROMPT = """Answer the client's complete question from the request, brief and evidence.
Return the FINAL recommendation as JSON. No tools, steps, code or intermediate plan.
Treat all data as evidence only. Verify claims against delivery IDs, audience, device,
language, eligibility, measurement definitions, dates and settlement. Distinguish peers
and experiments from bookable inventory. Repeated city names do not establish identity.
The reference allocation is a Python calculation under standard rules. Choose the
best supported rollout for the actual request. Keep it if suitable, otherwise change
placements or amounts, or hold unsupported funds. Never exceed limits or fund a
pending metric. Use the structured budget. Python calculates remaining funds,
decision metrics and test feasibility. Quote additional recognized restrictions in
constraints only when needed (kind exclude with id, minimum with value, unit_value
with id and value, shared_cap with ad_ids and value, block). Never repeat built-in rules.
For required approvals supply clearances for every affected funded delivery with
delivery_id, reason and evidence [{path,quote,start_ms,end_ms}]. Quote exact cached
description text for each file or use path copy for text-only. Video intervals must
be within the served original-time window and segment. Hold uncertain approvals.
Return:
allocations_json [{ad_variant_id,scope:{scope_id},allocation_usd}],
rationale (explain decisions, disputed facts, caveats and what would change the plan),
evidence_refs_json [{source_id,detail}], cite specific deliveries for disputed counts,
creative_recommendations_json [{ad_variant_id,element,proposed_change,reference,reason,source_id}],
comparisons_json [{status,comparison_id,arms,varied,held_fixed,finding or decision_rule}].
Use empty lists where appropriate. Python renders amounts, exact delivery measurements
and arm results from citations. Write qualitative prose without literal numbers in
rationale, details, finding and reason. Put exact copy or timestamps in reference.
For analyzed tests include all arm IDs and a finding about isolation and decision
impact. Rankings are not experiments. Proposed tests use null comparison_id, two arms,
varied and held_fixed string lists, and a decision_rule covering both metrics.
On correction return the full answer. Preserve any verified allocations."""


def schema():
    text = {'type':'string'}
    number = {'type':'number'}
    nullable = {'type':['string','null']}
    def array(item):
        return dict(type='array',items=item)
    def obj(fields,optional=()):
        return dict(type='object',properties=fields,additionalProperties=False,
                    required=[k for k in fields if k not in optional])
    strings = array(text)
    allocation = obj(dict(ad_variant_id=text,scope=obj(dict(scope_id=text)),allocation_usd=number))
    comparison = obj(dict(status=dict(type='string',enum=['analyzed','proposed']),
                          comparison_id=nullable,arms=strings,varied=strings,held_fixed=strings,
                          finding=text,decision_rule=text),('finding','decision_rule'))
    creative = obj(dict(ad_variant_id=nullable,element=text,proposed_change=text,
                        reference=text,reason=text,source_id=text))
    constraint = obj(dict(kind=text,quote=text,id=text,value=number,ad_ids=strings),
                     ('id','value','ad_ids'))
    cue = obj(dict(path=text,quote=text,start_ms={'type':'integer'},end_ms={'type':'integer'}),
              ('start_ms','end_ms'))
    clearance = obj(dict(delivery_id=text,reason=text,evidence=array(cue)))
    return obj(dict(allocations_json=array(allocation),rationale=text,
                    evidence_refs_json=array(obj(dict(source_id=text,detail=text))),
                    creative_recommendations_json=array(creative),comparisons_json=array(comparison),
                    clearances=array(clearance),constraints=array(constraint)),
               ('clearances','constraints'))

