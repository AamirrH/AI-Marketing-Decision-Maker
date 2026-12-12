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


def groups(rows, *keys):
    result = defaultdict(list)
    for row in rows:
        result[tuple(row[k] for k in keys)].append(row)
    return result
