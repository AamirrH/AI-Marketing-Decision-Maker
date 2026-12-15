"""Provider-independent instructions and Gemini structured output contract."""
from plan_language import OPS

PROMPT = """Interpret the request and brief. Return one declarative JSON plan only:
{"intent":"...","parameters":[],"steps":[{"id":"history","op":"retrieve","source":"deliveries"},
{"id":"options","op":"compute_metrics","from":"history","level":"placement","eligible_only":true},
{"id":"booking","op":"allocate","from":"options"}],"answer_requirements":["Explain choices"],
"unresolved_requirements":[]}
Adapt this baseline. Use up to 24 steps, unique names, from an earlier id. No invented IDs.
Python enforces case, cutoff, latest reports, eligibility, request objective, budget, limits,
settlement and clearance. Never repeat these. Python supplies scope, ad, cached media,
experiment and placement summaries to the writer. List all requested answers. Add branches
for disputed delivery counts, special constraints, comparisons or original video windows.
Use parameters {id,value,unit:USD|percent|ratio|count|ms|days,source:question|brief,quote}
for extra numbers with exact current source text. Claims are for auditing only.
Unresolved items {requirement,reason,required_evidence:[strings],resolution,affects_funding}
hold all funds when material. Do not mark ordinary evidence lookups unresolved.
Operations:
retrieve source deliveries (include_ineligible default true), scopes or peers. Fields scope_id,
region,country,audience,platform,channel,age_band,device,os,language,eligible,max_spend_usd.
Deliveries also delivery_id,delivery_date,ad_id,ad_copy,cta,spend_usd,clicks,impressions.
compute_metrics from deliveries level delivery or placement, eligible_only optional.
Adds qualifying_outcomes,primary,primary_status,secondary_pct,secondary_status,passes,
numerator,denominator,source_ids. Use delivery level for attribution.
filter where [["field","eq","literal"],...] or ["or",test,test], ["not",test].
Operators eq neq gt gte lt lte between in not_in is_null is_confirmed. Null never passes.
calculate expression ["divide","$row.qualifying_outcomes","$row.spend_usd"], as new field.
Nested add subtract multiply divide minimum maximum abs floor ceiling round. References
$row.field $parameters.id $request.budget_usd. For wire format encode where and expression
as JSON array strings. aggregate group_by [fields],field,function count sum min max avg
median distinct,as. compare against earlier table on [keys],field,as copies unique match.
select fields [names] for final evidence only. Terminal results go to writer.
rank field direction asc|desc overrides objective only if explicitly requested.
analyze_experiment from deliveries expands all arms. inspect_creative from deliveries,
optional start_ms/end_ms in original time, review true only for mandatory clearance
on up to four eligible deliveries. simulate mode forecast expression and as, or mode test
from booking for test feasibility. Exactly one allocate from campaign placement metrics
or filtered/calculated/compared/ranked placement rows. Only simulate may follow it.
"""


def schema():
    text = {'type':'string'}
    flag = {'type':'boolean'}
    def array(item):
        return dict(type='array',items=item)
    def obj(fields,required=None):
        return dict(type='object',properties=fields,required=required or list(fields),
                    additionalProperties=False)
    strings = array(text)
    parameter = obj(dict(id=text,value={'type':'number'},unit=text,source=text,quote=text))
    unknown = obj(dict(requirement=text,reason=text,required_evidence=strings,
                       resolution=text,affects_funding=flag))
    fields = {k:text for k in 'id from source level where expression field function as against direction mode'.split()}
    fields.update(op=dict(type='string',enum=list(OPS)),include_ineligible=flag,eligible_only=flag,
                  review=flag,fields=strings,group_by=strings,on=strings,
                  start_ms={'type':'integer'},end_ms={'type':'integer'})
    return obj(dict(intent=text,parameters=array(parameter),steps=array(obj(fields,['id','op'])),
                    answer_requirements=strings,unresolved_requirements=array(unknown)))
