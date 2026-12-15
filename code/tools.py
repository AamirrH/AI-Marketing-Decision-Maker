"""Case-local tool boundary. No model-supplied SQL, paths or cutoff."""
import ast
from clearance import resolve, apply
import math
import operator
from evidence import DATA
from media import ask, require
from metrics import measure, placements
from experiments import analyze, experiments
from extract import active
from planning import rules
from allocate import decide

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv}


def calculate(expression):
    require(isinstance(expression,str) and len(expression)<=200,'short expression required')
    def visit(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            value = node.value
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub):
            value = -visit(node.operand)
        elif isinstance(node,ast.BinOp) and type(node.op) in OPS:
            value = OPS[type(node.op)](visit(node.left),visit(node.right))
        else:
            raise ValueError('use numbers and + - * / // only')
        require(abs(value)<=1e15 and math.isfinite(value),'numeric range')
        return value
    return visit(ast.parse(expression, mode='eval').body)


class Tools:
    def __init__(self, evidence, cache, calls):
        self.e, self.cache, self.calls = evidence, cache, calls
        self.r = evidence['request']
        self.rows = evidence['deliveries']
        self.seen = set()
        self.reviews = {}

    def read(self, name, args):
        result = {
            'get_ab_tests': self.tests, 'analyze_ab_test': self.analyze_test,
            'get_scopes': self.scopes, 'get_ads': self.ads,
            'get_evidence': self.evidence, 'get_peer_evidence': self.peers,
            'review_creative': self.review_creative, 'get_media': self.media, 'inspect_media': self.inspect,
            'compare_candidates': self.compare, 'compute_metrics': self.metrics, 'calculate': calculate
        }[name](**args)
        return result

    def scopes(self):
        if hasattr(self.e,'fetch'):
            return self.e.fetch(scopes_only=True)
        return self.e['scopes']

    def tests(self, comparison_id=None):
        require(comparison_id is None or isinstance(comparison_id,str),'comparison_id')
        rows = self.e.fetch(include_ineligible=True,experiments=True,comparison_id=comparison_id) \
            if hasattr(self.e,'fetch') else self.rows
        tests = {}
        for d in rows:
            if d['ad_source']!='campaign':
                continue
            for t in d['ab_tests']:
                cid = t['comparison_id']
                if comparison_id is not None and comparison_id!=cid:
                    continue
                tests.setdefault(cid,[]).append(dict(**t,ad_id=d['ad_id'],scope_id=d['scope_id'],
                    scope_eligible=bool(d['scope']['eligible'])))
        require(comparison_id is None or comparison_id in tests,'unknown or unavailable comparison')
        return tests

    def analyze_test(self, comparison_id, constraints=None):
        require(isinstance(comparison_id,str),'comparison_id')
        self.tests(comparison_id)
        return analyze(self.r,comparison_id,experiments(self.rows)[comparison_id],
                       rules(self.e,constraints or [],None))

    def peers(self):
        if hasattr(self.e,'fetch'):
            return self.e.fetch(peer=True)
        return [d for d in self.rows if d['ad_source']=='peer']

    def evidence(self, scope_ids=None, delivery_ids=None, include_ineligible=False):
        require(type(include_ineligible) is bool,'include_ineligible')
        if hasattr(self.e,'fetch'):
            rows = self.e.fetch(scope_ids,delivery_ids,include_ineligible)
            self.seen.update(d['delivery_id'] for d in rows)
            return rows
        rows = [d for d in self.rows if d['ad_source']=='campaign' and (include_ineligible or d['scope']['eligible'])]
        for key, ids in [('scope_id',scope_ids),('delivery_id',delivery_ids)]:
            if ids is not None:
                require(isinstance(ids,list) and set(ids)<={d[key] for d in rows},key)
                rows = [d for d in rows if d[key] in ids]
        self.seen.update(d['delivery_id'] for d in rows)
        return rows

    def ads(self, ad_ids):
        ads = {d['ad_id']:{k:d[k] for k in ('ad_id','ad_copy','cta','media_path','brand','ad_source')}
               for d in self.rows}
        return [ads[key] for key in ad_ids]

    def media(self, ad_id):
        paths = (self.ads([ad_id])[0]['media_path'] or '').splitlines()
        return {p:self.cache[p]['description'] for p in paths if p in self.cache}

    def inspect(self, ad_id, question):
        paths = (self.ads([ad_id])[0]['media_path'] or '').splitlines()
        require(paths,'text only')
        def validate(obj):
            require(isinstance(obj['answer'],str),'answer')
        results = {}
        for p in paths:
            path = (DATA/p).resolve()
            require(path.is_relative_to(DATA/'media'),'media path')
            results[p] = ask(self.calls,'media','Answer the evidence question in JSON field answer. Cite exact text or timestamps.',
                             dict(question=question),validate,path)
        return results

    def review_creative(self, delivery_ids):
        rows = self.evidence(delivery_ids=delivery_ids)
        require(rows and all(d['scope']['eligible'] for d in rows),'select eligible deliveries')
        for d in rows:
            key = d['delivery_id']
            if key not in self.reviews or 'source' not in self.reviews[key]:
                try:
                    self.reviews[key] = resolve(d,self.r,self.cache,self.calls)
                except ValueError as err:
                    self.reviews[key] = dict(approved=False,reason=str(err),evidence=[])
                    raise
        return {key:self.reviews[key] for key in delivery_ids}

    def compare(self, scope_ids=None, constraints=None):
        rows = self.evidence(scope_ids=scope_ids)
        subset = dict(self.e, deliveries=rows)
        x = rules(subset,constraints or [],None)
        apply(x,self.reviews)
        plan = decide(subset,x)
        funded = {(a['scope']['scope_id'],a['ad_variant_id']):a['allocation_usd']
                  for a in plan['allocations_json']}
        options = placements(subset)
        result = []
        for m in plan['decision_metrics_json']:
            key = (m['scope']['scope_id'],m['ad_variant_id'])
            ds = options[key]
            d = ds[0]
            limit = active(d,self.r)
            s,p = m['secondary'],m['primary']
            reasons = []
            if any(v['delivery_id'] in x['manual'] and v['delivery_id'] not in x['cleared'] for v in ds):
                reasons.append('creative clearance required')
            if s['status']!='confirmed':
                reasons.append('secondary '+s['status'])
            elif not s['meets_limit']:
                reasons.append('secondary limit failed')
            if p['value'] is None:
                reasons.append('primary '+p['status'])
            elif p['value']<=0 or not m['qualifying_outcomes'] or not m['spend_usd']:
                reasons.append('no positive supported return')
            if (m['qualifying_outcomes'] or 0)<x['minimum']:
                reasons.append('below minimum outcomes')
            if set(key).intersection(x['excluded']):
                reasons.append('explicit exclusion')
            if 0 in (limit.get('max_spend_usd'),limit.get('remaining_capacity'),d['scope']['max_spend_usd']):
                reasons.append('no capacity')
            if not reasons and key not in funded:
                reasons.append('lower priority or insufficient remaining budget or cap')
            result.append(dict(**m,region=d['scope']['region'],
                               delivery_ids=[v['delivery_id'] for v in ds],
                               scope_cap=d['scope']['max_spend_usd'], ad_cap=limit.get('max_spend_usd'),
                               preview_usd=funded.get(key,0),reasons=reasons))
        return result

    def metrics(self, delivery_ids):
        rows = self.evidence(delivery_ids=delivery_ids,include_ineligible=True)
        require(rows and len(rows)==len(delivery_ids),'unique deliveries required')
        require(len({(d['ad_id'],d['scope_id']) for d in rows})==1,'one placement per call')
        return measure(self.r,rows,float(self.r['outcome_value_usd'] or 0) or None)
