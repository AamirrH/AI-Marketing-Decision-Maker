"""Shared local admission ledger for one Gemini project per checkout."""
import json
import random
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class Paused(RuntimeError):
    """Never translate a provider pause into a campaign decision."""


def pacific_day(now):
    utc = datetime.fromtimestamp(now,timezone.utc)
    try:
        local = utc.astimezone(ZoneInfo('America/Los_Angeles'))
    except ZoneInfoNotFoundError:
        # Windows without IANA tzdata. US rules in effect since 2007.
        march = utc.replace(month=3,day=8,hour=10,minute=0,second=0,microsecond=0)
        nov = march.replace(month=11,day=1,hour=9)
        start = march+timedelta(days=(6-march.weekday())%7)
        end = nov+timedelta(days=(6-nov.weekday())%7)
        local = utc-timedelta(hours=7 if start<=utc<end else 8)
    return local.date().isoformat()


class Ledger:
    def __init__(self,path):
        path.parent.mkdir(parents=True,exist_ok=True)
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS attempts(
                id INTEGER PRIMARY KEY, model TEXT, stage TEXT, started REAL,
                day TEXT, reserved INTEGER, status INTEGER, input INTEGER, output INTEGER);
            CREATE INDEX IF NOT EXISTS by_model ON attempts(model,started);
            CREATE TABLE IF NOT EXISTS cooldown(model TEXT PRIMARY KEY, until_time REAL);
            """)

    def reserve(self,model,stage,tokens,limits):
        rpm,tpm,rpd = limits
        if tokens>tpm:
            raise Paused('Single Gemini request exceeds configured TPM. Reduce its payload.')
        while True:
            with closing(sqlite3.connect(self.path,timeout=30)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                now = time.time()
                day = pacific_day(now)
                used = db.execute('SELECT count(*) FROM attempts WHERE model=? AND day=?',
                                  (model,day)).fetchone()[0]
                if used>=rpd:
                    raise Paused(f'{model} daily limit reached. Resume after midnight Pacific.')
                rows = db.execute("""SELECT started,COALESCE(input,reserved) FROM attempts
                    WHERE model=? AND started>? ORDER BY started""",(model,now-60)).fetchall()
                cooldown = db.execute('SELECT until_time FROM cooldown WHERE model=?',(model,)).fetchone()
                wait = max(0,cooldown[0]-now) if cooldown else 0
                if rows:
                    wait = max(wait,rows[-1][0]+60/rpm-now)
                    if len(rows)>=rpm or sum(v for _,v in rows)+tokens>tpm:
                        wait = max(wait,rows[0][0]+60-now)
                if wait<=0:
                    return db.execute("""INSERT INTO attempts(model,stage,started,day,reserved)
                        VALUES (?,?,?,?,?)""",(model,stage,now,day,tokens)).lastrowid
            if wait>300:
                raise Paused(f'{model} provider cooldown active. Resume in {int(wait)+1}s.')
            time.sleep(wait+0.01)

    def finish(self,key,status,usage=None,wait=0):
        usage = usage or {}
        i,total = usage.get('promptTokenCount'),usage.get('totalTokenCount')
        o = total-i if total is not None and i is not None else None
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE attempts SET status=?,input=?,output=? WHERE id=?',(status,i,o,key))
            if wait:
                db.execute("""INSERT INTO cooldown SELECT model,? FROM attempts WHERE id=?
                    ON CONFLICT(model) DO UPDATE SET until_time=max(until_time,excluded.until_time)""",
                    (time.time()+wait,key))

    def totals(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT model,count(*),sum(input),sum(output)
                FROM attempts WHERE day=? GROUP BY model""",(pacific_day(time.time()),)).fetchall()

    def send(self,req,model,stage,tokens,limits):
        for retry in range(4):
            key = self.reserve(model,stage,tokens,limits)
            try:
                with urlopen(req,timeout=180) as response:
                    obj = json.load(response)
            except HTTPError as err:
                with err:
                    raw = err.read(65536) if err.fp else b''
                try:
                    details = json.loads(raw).get('error',{}).get('details',[])
                except (ValueError,AttributeError):
                    details = []
                daily = 'perday' in str(details).lower() or 'per day' in raw.decode(errors='ignore').lower()
                delays = [(err.headers or {}).get('Retry-After','')]
                delays.extend(str(v.get('retryDelay','')).rstrip('s') for v in details if isinstance(v,dict))
                wait = max([2**retry+random.random()]+[float(v) for v in delays
                           if v.replace('.','',1).isdigit()])
                transient = err.code in (429,500,502,503,504)
                if daily and err.code==429:
                    now = time.time()
                    end = (int(now)//3600+1)*3600
                    while pacific_day(end)==pacific_day(now):
                        end += 3600
                    wait = max(wait,end-now)
                self.finish(key,err.code,wait=wait if transient else 0)
                if not transient or retry==3 or daily or wait>300:
                    why = 'daily quota' if daily else 'check quota, credentials and model access'
                    raise Paused(f'Gemini {model} {stage} HTTP {err.code}: {why}.') from None
                print(f'Gemini HTTP {err.code}. Retry {retry+1}/3 after cooldown.',flush=True)
                continue
            except (URLError,OSError,ValueError):
                self.finish(key,0)
                raise Paused('Gemini transport failure. Rerun to resume.') from None
            self.finish(key,200,obj.get('usageMetadata'))
            return obj
