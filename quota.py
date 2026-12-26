"""Read native account limits. Retain only window data, never account identities."""
from datetime import datetime
import json
import math
import re
import sqlite3
import tempfile
import time
import uuid

import chat_runner
import desktop_bridge
import model_runner
import storage

TTL=120
TIMEOUT=100
SCHEMA="""CREATE TABLE IF NOT EXISTS account_limits(
 source TEXT PRIMARY KEY, requested REAL, lease TEXT, checked REAL, snapshot TEXT);"""


def number(value,maximum):
    return type(value) in (int,float) and math.isfinite(value) and 0<=value<=maximum


def reset(value):
    if isinstance(value,str):
        try:
            dt=datetime.fromisoformat(value.replace('Z','+00:00'))
            value=dt.timestamp() if dt.tzinfo else None
        except (ValueError,OverflowError,OSError):
            return None
    return int(value) if number(value,253402300799) and value else None


def label(value,default):
    if isinstance(value,str) and re.fullmatch(r'[\w .()+/-]{1,64}',value) and value.strip():
        return value.strip()
    return default


def codex_limits(data):
    default=data.get('rateLimits') or {}
    groups=dict(data.get('rateLimitsByLimitId') or {})
    if default:
        groups.setdefault(default.get('limitId') or 'codex',default)
    windows=[]
    for key,group in groups.items():
        if not isinstance(group,dict):
            continue
        name=label(group.get('limitName'),label(key,'Codex'))
        if name.lower()=='codex':
            name='Codex'
        for slot in ('primary','secondary'):
            item=group.get(slot)
            if not isinstance(item,dict):
                continue
            used=item.get('usedPercent')
            mins=item.get('windowDurationMins')
            if not number(used,100):
                continue
            period={300:'5 小时',10080:'每周',1440:'每日'}.get(mins)
            if not period:
                period=str(mins)+' 分钟' if type(mins) is int and mins>0 else ('主窗口' if slot=='primary' else '次窗口')
            windows.append(dict(group=name,period=period,remaining=100-used,reset=reset(item.get('resetsAt')),
                                primary=key==(default.get('limitId') or 'codex')))
    return windows


def agy_limits(data):
    command=data.get('command') or {}
    if data.get('status')!='SUCCESS' or command.get('name')!='usage':
        return []
    windows=[]
    for group in command['data']['groups']:
        name=label(group.get('name'),'模型组')
        for item in group['buckets']:
            fraction=item.get('remaining_fraction')
            if not number(fraction,1):
                continue
            key=item.get('window')
            period={'5h':'5 小时','weekly':'每周','daily':'每日'}.get(key,label(key,'配额'))
            windows.append(dict(group=name,period=period,remaining=100*fraction,reset=reset(item.get('reset_time')),
                                primary=str(item.get('id','')).startswith('gemini-') or 'gemini' in name.lower()))
    return windows


def read(source):
    result=dict(login='unknown',windows=[])
    if source=='antigravity':
        try:
            result['desktop']=desktop_bridge.online()
        except sqlite3.Error:
            result['desktop']=None
    if not model_runner.executable(source):
        return dict(result,login='missing')
    try:
        with tempfile.TemporaryDirectory(prefix='ai-memory-limits-') as cwd:
            if source=='codex':
                deadline=time.monotonic()+35
                with chat_runner.server(cwd,lambda:time.monotonic()<deadline) as (rpc,*_):
                    account=rpc('account/read',dict(refreshToken=False),2)['account']
                    if account is None:
                        return dict(result,login='out')
                    if account.get('type') not in ('chatgpt','chatgptAuthTokens'):
                        return dict(result,login='other')
                    result['login']='in'
                    data=rpc('account/rateLimits/read',{},3)
                    result['blocked']=data.get('ordinaryUsageAllowed') is False
                    result['windows']=codex_limits(data)
            else:
                cli=model_runner.logged_in(source,cwd)
                result['login']='in'
                raw=model_runner.communicate(cli+['usage','--json'],b'',cwd,60)
                result['windows']=agy_limits(json.loads(raw))
    except model_runner.LoginRequired:
        return dict(result,login='out')
    except model_runner.UnsupportedLogin:
        return dict(result,login='other')
    except (model_runner.RunnerError,chat_runner.Stopped,OSError,KeyError,TypeError,ValueError,AttributeError,OverflowError):
        pass
    return result


def refresh(source=None,force=False,*,local=False):
    if (source is not None and source not in storage.SOURCES) or type(force) is not bool:
        raise ValueError('无效的额度查询')
    now=time.time()
    jobs=[]
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for src in ([source] if source else storage.SOURCES):
            row=db.execute('SELECT * FROM account_limits WHERE source=?',(src,)).fetchone()
            if row:
                if row['requested'] and now-row['requested']<TIMEOUT:
                    continue
                expired=any(row['checked']<w['reset']<=now for w in json.loads(row['snapshot'])['windows'] if w['reset'])
                if now-row['checked']<(10 if force or expired else TTL):
                    continue
                db.execute("UPDATE account_limits SET requested=?,lease='' WHERE source=?",(now,src))
            else:
                db.execute("""INSERT INTO account_limits VALUES(?,?,'',0,'{"login":"unknown","windows":[]}')""",(src,now))
        if local:
            # Reserve before commit so a long chat cannot delay account reads.
            while True:
                job=claim(db)
                if not job:
                    break
                jobs.append(job)
    return jobs


def claim(db):
    row=db.execute("SELECT source FROM account_limits WHERE requested>? AND lease=''",(time.time()-TIMEOUT,)).fetchone()
    if row:
        lease=uuid.uuid4().hex
        db.execute('UPDATE account_limits SET lease=? WHERE source=?',(lease,row[0]))
        return dict(source=row[0],quota=True,lease=lease)


def finish(db,job):
    return bool(db.execute("""UPDATE account_limits SET snapshot=?,checked=?,requested=0,lease=''
        WHERE source=? AND lease=? AND lease<>''""",
        (json.dumps(job['result'],allow_nan=False),time.time(),job['source'],job['lease'])).rowcount)


def overview():
    now=time.time()
    with storage.connect() as db:
        rows=db.execute('SELECT * FROM account_limits').fetchall()
    sources={}
    for r in rows:
        pending=r['requested']>now-TIMEOUT
        current=json.loads(r['snapshot']) if now-r['checked']<TTL*2 else dict(login='unknown',windows=[])
        sources[r['source']]=dict(current,checked=r['checked'],pending=pending,
                                  timeout=bool(r['requested'] and not pending))
    return dict(sources=sources,now=now)
