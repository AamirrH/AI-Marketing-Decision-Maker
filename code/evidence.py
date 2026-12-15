"""Read-only campaign data. Only visible rows leave the store."""
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'dataset'


def read(name):
    with (DATA / (name + '.csv')).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


class Store:
    def __init__(self):
        self.db = sqlite3.connect('file:campaign?mode=memory', uri=True)
        self.db.row_factory = sqlite3.Row
        for path in DATA.glob('*.sqlite'):
            self.db.execute('ATTACH ? AS ' + path.stem + '_db',
                            (path.as_uri() + '?mode=ro',))
        self.briefs = {}
        for path in DATA.glob('campaign_briefs/*.md'):
            text = path.read_text(encoding='utf8')
            self.briefs[re.search(r'campaign_\d+', text)[0]] = text

    def query(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, args)]

    def start(self, r):
        return Snapshot(self,r)

    def replay(self, r, saved):
        if 'queries' not in saved:
            return self.collect(r)
        fresh = self.start(r)
        for query in saved['queries']:
            fresh.fetch(**query)
        return fresh

    def collect(self, r):
        date = r['as_of']
        scopes = self.query('select * from case_scopes where case_id=?', r['case_id'])
        deliveries = []
        for scope in scopes + self.query('select * from case_scopes where case_id is null'):
            for row in self.query("""select * from delivery_report join ads using(ad_id)
                where scope_id=? and campaign_id=? and delivery_date<=?""",
                                  scope['scope_id'], r['campaign_id'], date):
                if (scope['case_id'] is None) != (row['ad_source'] == 'peer'):
                    continue
                row['scope'] = scope
                for table in ('outcome_reports', 'secondary_reports', 'ab_tests',
                              'video_segment_metrics'):
                    row[table] = self.query(f"""select * from {table}
                        where delivery_id=? and reported_on<=? order by reported_on""",
                                            row['delivery_id'], date)
                row['limits'] = self.query("""select * from ad_limits where scope_id=?
                    and ad_id=? and reported_on<=? order by effective_on,reported_on""",
                                           row['scope_id'], row['ad_id'], date)
                deliveries.append(row)
        return dict(request=r, brief=self.briefs[r['campaign_id']], scopes=scopes,
                    deliveries=deliveries)


class Snapshot(dict):
    """JSON-safe trace with a private read-only store and per-case delivery cache."""
    def __init__(self, store, r):
        super().__init__(request=r, brief=store.briefs[r['campaign_id']],
                         scopes=[], deliveries=[], queries=[])
        self.store = store
        self.loaded = {}

    def fetch(self, scope_ids=None, delivery_ids=None, include_ineligible=False,
              peer=False, scopes_only=False, experiments=False, comparison_id=None):
        r = self['request']
        q = dict(scope_ids=scope_ids, delivery_ids=delivery_ids,
                 include_ineligible=include_ineligible,peer=peer,scopes_only=scopes_only)
        if experiments:
            q.update(experiments=True,comparison_id=comparison_id)
        if scopes_only:
            self['scopes'] = self.store.query('select * from case_scopes where case_id=?',r['case_id'])
            self['queries'].append(q)
            return self['scopes']
        sql = """select d.*,a.* from delivery_report d join ads a using(ad_id)
                 join case_scopes s using(scope_id)
                 where a.campaign_id=? and d.delivery_date<=?"""
        args = [r['campaign_id'],r['as_of']]
        if peer:
            sql += " and s.case_id is null and a.ad_source='peer'"
        else:
            sql += " and s.case_id=? and a.ad_source='campaign'"
            args.append(r['case_id'])
            if not include_ineligible:
                sql += ' and s.eligible=1'
        if experiments:
            sql += """ and d.delivery_id in (select t.delivery_id from ab_tests t where t.reported_on<=? and (? is null or t.comparison_id=?))"""
            args.extend([r['as_of'],comparison_id,comparison_id])
        for key, ids in [('scope_id',scope_ids),('delivery_id',delivery_ids)]:
            if ids is not None:
                if not isinstance(ids,list) or not all(isinstance(v,str) for v in ids):
                    raise ValueError(key)
                sql += ' and d.'+key+' in ('+','.join('?' for _ in ids)+')'
                args.extend(ids)
        rows = self.store.query(sql+' order by d.delivery_id',*args)
        for key, ids in [('scope_id',scope_ids),('delivery_id',delivery_ids)]:
            if ids is not None and not set(ids)<={d[key] for d in rows}:
                raise ValueError('unknown or excluded '+key)
        new = {d['delivery_id']:d for d in rows if d['delivery_id'] not in self.loaded}
        if new:
            scopes = sorted({d['scope_id'] for d in new.values()})
            marks = ','.join('?' for _ in scopes)
            by_scope = {s['scope_id']:s for s in self.store.query(
                f'select * from case_scopes where scope_id in ({marks})',*scopes)}
            limits = groups(self.store.query(f"""select * from ad_limits where scope_id in ({marks})
                and reported_on<=? order by effective_on,reported_on""",*scopes,r['as_of']),
                'scope_id','ad_id')
            marks = ','.join('?' for _ in new)
            for d in new.values():
                d['scope'] = by_scope[d['scope_id']]
                d['limits'] = limits[d['scope_id'],d['ad_id']]
            for table in ('outcome_reports','secondary_reports','ab_tests','video_segment_metrics'):
                for d in new.values():
                    d[table] = []
                for row in self.store.query(f"""select * from {table} where delivery_id in ({marks})
                        and reported_on<=? order by reported_on""",*new,r['as_of']):
                    new[row['delivery_id']][table].append(row)
            self.loaded.update(new)
            self['deliveries'].extend(new.values())
            if not peer:
                known = {s['scope_id'] for s in self['scopes']}
                self['scopes'].extend(s for k,s in by_scope.items() if k not in known)
        self['queries'].append(q)
        return [self.loaded[d['delivery_id']] for d in rows]


def groups(rows, *keys):
    result = defaultdict(list)
    for row in rows:
        result[tuple(row[k] for k in keys)].append(row)
    return result
