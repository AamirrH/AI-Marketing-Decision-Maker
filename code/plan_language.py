"""Small, closed expression language for request plans."""
import json
import math
import operator
import re
import statistics
from media import require

OPS = {
    'retrieve': 'source include_ineligible', 'compute_metrics': 'level eligible_only',
    'filter': 'where', 'select': 'fields', 'aggregate': 'group_by field function as',
    'calculate': 'expression as', 'compare': 'against on field as',
    'rank': 'field direction', 'analyze_experiment': '',
    'inspect_creative': 'start_ms end_ms review', 'allocate': 'constraints',
    'simulate': 'mode expression as',
}
BINARY = dict(add=operator.add, subtract=operator.sub, multiply=operator.mul,
              divide=operator.truediv, minimum=min, maximum=max, round=round)
UNARY = dict(abs=abs, floor=math.floor, ceiling=math.ceil)
TEST = dict(eq=operator.eq, neq=operator.ne, gt=operator.gt, gte=operator.ge,
            lt=operator.lt, lte=operator.le, between=lambda v,b:b[0]<=v<=b[1],
            not_in=lambda v,b:v not in b)
TEST['in'] = lambda v,b:v in b
STATS = dict(count=len, sum=sum, min=min, max=max, avg=statistics.mean,
             median=statistics.median, distinct=lambda a:len(set(a)))


def identifier(v):
    require(isinstance(v,str) and re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',v),'invalid name')
    return v


def numeric(v):
    require(type(v) in (int,float) and abs(v)<1e20,'expected finite bounded number')
    return v


def validate(plan,r,brief):
    require(set(plan)=={'intent','parameters','steps','answer_requirements','unresolved_requirements'},
            'return exactly the five plan fields')
    require(isinstance(plan['intent'],str) and plan['intent'].strip(),'intent')
    for k in ('parameters','steps','answer_requirements','unresolved_requirements'):
        require(isinstance(plan[k],list) and len(plan[k])<=24,k)
    require(all(isinstance(v,str) and v.strip() for v in plan['answer_requirements']),'requirements')
    for u in plan['unresolved_requirements']:
        require(type(u['affects_funding']) is bool and u['requirement'] and u['reason']
                and isinstance(u['required_evidence'],list) and u['resolution'],'unresolved details')
    params = {}
    for p in plan['parameters']:
        key = identifier(p['id'])
        q = p['quote']
        text = {'question':r['question'],'brief':brief}[p['source']]
        require(key not in params and q.strip() and q in text,'duplicate or ungrounded parameter')
        sentences = re.split(r'(?<=[.!?])\s+|\n+',text)
        contexts = [sentence for sentence in sentences if q in sentence] or [q]
        require(all(d<=r['as_of'] for sentence in contexts
                    for d in re.findall(r'\d{4}-\d\d-\d\d',sentence)),'future terms')
        v = numeric(p['value'])
        require(p['unit'] in ('USD','count','percent','ratio','ms','days'),'unit')
        require(v in [float(n) for n in re.findall(r'(?<![\w.-])-?\d+(?:\.\d+)?(?!\w)',q.replace(',',''))],
                'parameter must match exact quoted number')
        params[key] = v
    seen = set()
    reviews = 0
    locked = False
    for s in plan['steps']:
        key,op = identifier(s['id']),s['op']
        require(key not in seen and op in OPS,'duplicate id or unknown operation')
        allowed = set(OPS[op].split()) | {'id','op'}
        if op!='retrieve':
            allowed.add('from')
            require(s['from'] in seen,'reference an earlier step')
        require(set(s)<=allowed,'unexpected arguments for '+op)
        if s.get('review'):
            reviews += 1
            require(reviews<=1,'combine clearance into one step')
        for arg in ('expression','where'):
            if arg in s:
                tree = json.loads(s[arg]) if isinstance(s[arg],str) else s[arg]
                require(isinstance(tree,list) and tree,'expected nonempty '+arg+' array')
                validate_literals(tree)
        if op=='compare':
            require(s['against'] in seen,'unknown comparison')
        for k in ('eligible_only','include_ineligible','review'):
            require(type(s.get(k,False)) is bool,k)
        require(not locked or op=='simulate','only simulations after allocation')
        locked |= op=='allocate'
        seen.add(key)
    require(locked,'one allocation required')
    return {'parameters':params,'request':r}


def validate_literals(tree,depth=0):
    require(depth<=10,'expression too deep')
    for v in tree:
        if isinstance(v,list):
            validate_literals(v,depth+1)
        elif type(v) in (int,float):
            require(v in (0,1,100,1000),'use a quoted $parameters reference for numeric terms')
        else:
            require(v is None or type(v) in (bool,str),'invalid expression literal')


def value(v,row,env,depth=0):
    require(depth<=8,'expression too deep')
    if isinstance(v,str) and v.startswith('$'):
        src,key = v[1:].split('.')
        out = row[key] if src=='row' else env[src][key]
        if src=='request' and key in ('budget_usd','secondary_limit_pct','outcome_value_usd','incentive_cost_usd'):
            return float(out) if out not in ('',None) else None
        return out
    if not isinstance(v,list):
        require(v is None or type(v) in (str,bool) or numeric(v)==v,'literal')
        return v
    op,*args = v
    require((op in BINARY and len(args)==2) or (op in UNARY and len(args)==1),'invalid expression')
    a = [value(x,row,env,depth+1) for x in args]
    if None in a or (op=='divide' and a[1]==0):
        return None
    return numeric((BINARY.get(op) or UNARY[op])(*(numeric(x) for x in a)))


def predicate(p,row,env,depth=0):
    require(depth<=8 and isinstance(p,list) and p,'predicate')
    if isinstance(p[0],list):
        p = ['and',*p]
    if p[0] in ('and','or','not'):
        require(len(p)>1 and (p[0]!='not' or len(p)==2),'logical operands')
        a = [predicate(x,row,env,depth+1) for x in p[1:]]
        if p[0]=='not':
            return None if a[0] is None else not a[0]
        decisive = p[0]=='or'
        return decisive if decisive in a else None if None in a else not decisive
    field,op,*args = p
    left = row[field]
    if op in ('is_null','is_confirmed'):
        require(not args,'unary test')
        return left is None if op=='is_null' else left=='confirmed'
    require(op in TEST and len(args)==1,'comparison operator')
    if op in ('in','not_in','between'):
        require(isinstance(args[0],list) and (op!='between' or len(args[0])==2),'bounds')
        right = [value(x,row,env) for x in args[0]]
        if None in right:
            return None
    else:
        right = value(args[0],row,env)
    return None if left is None or right is None else TEST[op](left,right)


def transform(s,rows,tables,env):
    op = s['op']
    if op=='filter':
        return [r for r in rows if predicate(s['where'],r,env) is True]
    if op=='select':
        require(isinstance(s['fields'],list) and s['fields'],'fields')
        return [{k:r[k] for k in s['fields']} for r in rows]
    if op=='rank':
        require(s['direction'] in ('asc','desc'),'direction')
        return sorted((r for r in rows if r[s['field']] is not None),
                      key=lambda r:r[s['field']],reverse=s['direction']=='desc')
    alias = identifier(s['as'])
    require(all(alias not in r for r in rows),'cannot overwrite a field')
    if op in ('calculate','simulate'):
        return [dict(r,**{alias:value(s['expression'],r,env)}) for r in rows]
    keys = s['on' if op=='compare' else 'group_by']
    require(isinstance(keys,list),'join/group keys')
    def key(r):
        return tuple(r[k] for k in keys)
    if op=='compare':
        lookup = {}
        for r in tables[s['against']]:
            require(key(r) not in lookup,'ambiguous comparison')
            lookup[key(r)] = r[s['field']]
        return [dict(r,**{alias:lookup.get(key(r)) if None not in key(r) else None}) for r in rows]
    groups = {}
    fn = STATS[s['function']]
    for r in rows:
        groups.setdefault(key(r),[]).append(r[s['field']])
    return [dict(zip(keys,k),**{alias:fn(a) if None not in a else None}) for k,a in groups.items()]
