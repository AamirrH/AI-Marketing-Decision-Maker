"""Case-local tool boundary. No model-supplied SQL, paths or cutoff."""
import ast
import math
import operator
from evidence import DATA
from media import ask, require
from metrics import measure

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

    def read(self, name, args):
        result = {
            'get_scopes': self.scopes, 'get_ads': self.ads,
            'get_evidence': self.evidence, 'get_peer_evidence': self.peers,
            'get_media': self.media, 'inspect_media': self.inspect,
            'compute_metrics': self.metrics, 'calculate': calculate
        }[name](**args)
        return result

    def scopes(self):
        if hasattr(self.e,'fetch'):
            return self.e.fetch(scopes_only=True)
        return self.e['scopes']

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

    def metrics(self, delivery_ids):
        rows = self.evidence(delivery_ids=delivery_ids,include_ineligible=True)
        require(rows and len(rows)==len(delivery_ids),'unique deliveries required')
        require(len({(d['ad_id'],d['scope_id']) for d in rows})==1,'one placement per call')
        return measure(self.r,rows,float(self.r['outcome_value_usd'] or 0) or None)
