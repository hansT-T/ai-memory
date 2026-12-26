"""Persistent, single-flight incremental queue. Only the local service can schedule work."""
import json
import os
import secrets
import sys
import threading
import time
import uuid

import ai_store as store
import intelligence
import model_runner as runner
import storage
import memory_layers

wake=threading.Event()
FAIL='模型结果不可用，原记忆未改动'
LEASE_SECONDS=runner.TIMEOUT+90


def schedule(db,tid,manual):
    t=store.source(db,tid)
    if not manual and not t['eligible']:
        return
    db.execute("""INSERT INTO ai_jobs VALUES(?, 'queued', ?, ?, ?, NULL, '')
        ON CONFLICT(tid) DO UPDATE SET status='queued',manual=excluded.manual,upto=excluded.upto,
        stamp=excluded.stamp,lease=NULL,error='' WHERE ai_jobs.status NOT IN ('running','queued')""",
        (tid,int(manual),t['count'],time.time()))


def enqueue_due(db):
    cfg=store.settings(db)
    if cfg['paused'] or not cfg['auto'] or not storage.options(db)['learn']:
        return
    rows=db.execute("""SELECT s.tid FROM ai_scope s JOIN threads t ON t.id=s.tid JOIN prefs p USING(id)
        LEFT JOIN ai_jobs j ON j.tid=s.tid WHERE s.eligible=1 AND p.shared=1 AND t.updated<=?
        AND s.cursor<t.count AND (j.status IS NULL OR j.status='done' OR
        (j.status='cancelled' AND j.upto<t.count))""",(time.time()-60*cfg['idle'],)).fetchall()
    for row in rows:
        schedule(db,row['tid'],False)


def provider(db,t):
    if store.settings(db)['organizer']=='antigravity':
        return 'antigravity'
    return original_source(db,t)


def original_source(db,t):
    if t['source']!='web':
        return t['source']
    row=db.execute("""SELECT source FROM web_entries WHERE tid=? AND seq<=?
                      ORDER BY seq DESC LIMIT 1""",(t['id'],t['cursor'])).fetchone()
    if not row or row[0] not in storage.SOURCES:
        raise ValueError('网页会话缺少模型来源')
    return row[0]


def prepare(db,t,end):
    # Process prior turns only once. Split long conversations into bounded chunks.
    if end>t['count'] or any(intelligence.OPTOUT.search(m[0]) or runner.MARKER in m[0] for m in db.execute(
            "SELECT text FROM messages WHERE tid=? AND role='user'",(t['id'],))):
        raise ValueError('来源已变化、要求跳过记忆或来自内部任务')
    start=t['cursor']
    prior=t['summary']
    unified=store.settings(db)['organizer']=='antigravity'
    if t['source']=='web' and not unified:
        # Do not pass one provider's turns or summaries to another background worker.
        src=provider(db,t)
        boundary=db.execute("""SELECT min(seq) FROM web_entries
            WHERE tid=? AND seq>? AND source<>?""",(t['id'],start,src)).fetchone()[0]
        if boundary is not None:
            end=min(end,boundary)
        summary=db.execute('SELECT summary FROM web_summaries WHERE tid=? AND source=?',
                           (t['id'],src)).fetchone()
        prior=summary[0] if summary else ''
    if db.execute('SELECT 1 FROM retired_evidence WHERE tid=? LIMIT 1',(t['id'],)).fetchone():
        prior=''
    history=[]
    used=0
    cursor=start
    for msg in db.execute('SELECT seq,role,text FROM messages WHERE tid=? AND seq>=? AND seq<? ORDER BY seq',
                          (t['id'],start,end)):
        text=msg['text']
        if not intelligence.safe(text):
            cursor=msg['seq']+1
            continue
        text=text[:1800]
        if used+len(text)>12000 or len(history)>=36:
            break
        cursor=msg['seq']+1
        history.append(dict(seq=msg['seq'],role=msg['role'],text=text))
        used+=len(text)
    notes={} if t['source']=='web' and not unified else store.old_notes(db,t,unified)
    old=[dict(id='M'+str(i),title=v['title'],body=v['body'],layer=v['layer'],state=v['state']) for i,v in enumerate(notes.values())]
    packet=dict(prior=prior[:1200],messages=history,old=old)
    return packet,notes,cursor


def usage(db):
    return db.execute("SELECT count(*) FROM ai_calls WHERE date(stamp,'unixepoch','localtime')=date('now','localtime')").fetchone()[0]


def digest(packet,notes,cursor,cfg):
    return storage.identity('batch',json.dumps([cfg["organizer"],cfg["model"],packet,[store.snapshot(n) for n in notes.values()],cursor],sort_keys=True))


def claim():
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        now=time.time()
        db.execute("DELETE FROM ai_calls WHERE stamp<?",(now-32*86400,))
        db.execute("""UPDATE ai_jobs SET status='failed',lease=NULL,error='上次运行中断，请重试'
                      WHERE status='running' AND stamp<?""",(now-LEASE_SECONDS,))
        cfg=store.settings(db)
        if cfg['paused'] or not storage.options(db)['learn'] or usage(db)>=cfg['limit']:
            return
        if db.execute("SELECT 1 FROM ai_jobs WHERE status='running'").fetchone():
            return
        rows=db.execute("""SELECT j.* FROM ai_jobs j WHERE j.status='queued'
            ORDER BY j.manual DESC,j.stamp""").fetchall()
        for job in rows:
            tid=job['tid']
            try:
                t=store.source(db,tid)
                if not job['manual']:
                    if not cfg['auto'] or not t['eligible']:
                        raise ValueError('不在自动整理范围')
                    if t['updated']>now-60*cfg['idle']:
                        continue
                src=provider(db,t)
                if db.execute("SELECT 1 FROM ai_blocks WHERE source=?",(src,)).fetchone():
                    continue
                packet,notes,cursor=prepare(db,t,job['upto'])
            except ValueError as exc:
                db.execute("UPDATE ai_jobs SET status='skipped',error=?,stamp=? WHERE tid=?",(str(exc),now,tid))
                continue
            if not packet['messages']:
                db.execute("UPDATE ai_scope SET cursor=? WHERE tid=?",(cursor,tid))
                db.execute("UPDATE ai_jobs SET status=?,stamp=? WHERE tid=?",
                           ('queued' if cursor<job['upto'] else 'done',now,tid))
                continue
            lease=uuid.uuid4().hex+digest(packet,notes,cursor,cfg)
            db.execute("UPDATE ai_jobs SET status='running',stamp=?,lease=? WHERE tid=?",(now,lease,tid))
            db.execute('INSERT INTO ai_calls VALUES(?,?)',(now,src))
            model=cfg['model'] if cfg['organizer']=='antigravity' else ''
            return dict(tid=tid,source=src,lease=lease,packet=packet,model=model)


def finish(task,result=None,error=''):
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        tid=task['tid']
        job=db.execute("SELECT * FROM ai_jobs WHERE tid=? AND status='running'",(tid,)).fetchone()
        if not job or not secrets.compare_digest(job['lease'],task['lease']):
            return
        now=time.time()
        db.execute('SAVEPOINT analysis')
        try:
            t=store.source(db,tid)
            cfg=store.settings(db)
            if cfg['paused'] or not storage.options(db)['learn'] or (
                    not job['manual'] and (not cfg['auto'] or not t['eligible'])):
                raise ValueError('paused')
            packet,notes,cursor=prepare(db,t,job['upto'])
            if not job['lease'].endswith(digest(packet,notes,cursor,cfg)):
                raise ValueError('stale')
            if error:
                raise runner.RunnerError(error)
            if not isinstance(result,dict) or set(result)!=set(runner.SCHEMA['required']):
                raise ValueError('schema')
            items=result['items']
            if not isinstance(items,list) or len(items)>8:
                raise ValueError('items')
            summary=store.clean(result['summary'],1200,True)
            allowed={m['seq'] for m in packet['messages'] if m['role']=='user'}
            ids={'M'+str(i):key for i,key in enumerate(notes)}
            for item in items:
                if not isinstance(item,dict) or not isinstance(item.get('target'),str):
                    raise ValueError('bad item')
                item=dict(item,target=ids[item['target']] if item['target'] else '')
                store.propose(db,t,item,allowed,'cli',notes)
            if t['source']=='web' and summary and cfg['organizer']=='original':
                db.execute('INSERT OR REPLACE INTO web_summaries VALUES(?,?,?)',(tid,provider(db,t),summary))
                summary='\n'.join(f'{src} · {text}' for src,text in db.execute(
                    'SELECT source,summary FROM web_summaries WHERE tid=? ORDER BY source',(tid,)))
            db.execute('UPDATE ai_scope SET cursor=?, summary=?,updated=? WHERE tid=?',
                       (cursor,summary or t['summary'],now,tid))
            state='queued' if cursor<job['upto'] else 'done'
            message=''
        except (runner.RunnerError,TypeError,KeyError,ValueError) as exc:
            db.execute('ROLLBACK TO analysis')
            state='failed'
            message=FAIL
            if isinstance(exc,runner.RunnerError):
                message=str(exc)
                db.execute('INSERT OR REPLACE INTO ai_blocks VALUES (?,?)',(provider(db,t),message))
        db.execute("UPDATE ai_jobs SET status=?,error=?,stamp=?,lease=NULL WHERE tid=?",
                   (state,message,now,tid))


def cycle():
    task=claim()
    if not task:
        return False
    try:
        result=runner.run(task['source'],task['packet'],task['model'])
    except runner.RunnerError as exc:
        finish(task,error=str(exc))
    except Exception:
        finish(task,error=FAIL)
    else:
        finish(task,result)
    return True


def worker():
    while True:
        try:
            delay=2 if cycle() else 15
        except Exception:
            print('ai-memory: worker unavailable',file=sys.stderr,flush=True)
            delay=30
        wake.wait(delay)
        wake.clear()


def dashboard():
    with storage.connect() as db:
        cfg=store.settings(db)
        jobs=[dict(r) for r in db.execute("""SELECT t.id,t.title,t.source,t.project,t.updated,t.count,s.cursor,
            s.eligible,s.summary,s.updated AS summarized,j.status,j.stamp,j.error,j.manual
            FROM threads t JOIN prefs p USING(id) JOIN ai_scope s ON s.tid=t.id
            LEFT JOIN ai_jobs j ON j.tid=t.id WHERE p.shared=1
            ORDER BY coalesce(j.stamp,t.updated) DESC""")]
        decisions="""SELECT a.id,a.tid,a.seq,a.kind,a.subject,a.body,a.reason,a.project,a.state,
            a.action,a.origin,a.stamp,a.target,t.title,t.source,m.body old,l.locked
            FROM proposals a JOIN threads t ON t.id=a.tid JOIN prefs p ON p.id=t.id
            LEFT JOIN active_memories m ON m.id=a.target LEFT JOIN learned l ON l.id=a.target
            WHERE p.shared=1 AND t.project=a.project AND (a.target='' OR m.id IS NOT NULL) """
        pending=[dict(r) for r in db.execute(decisions+"AND a.state='pending' ORDER BY a.stamp DESC")]
        history=[dict(r) for r in db.execute(decisions+"AND a.state<>'pending' ORDER BY a.stamp DESC LIMIT 100")]
        return dict(settings=cfg,used=usage(db),jobs=jobs,pending=pending,history=history,learn=storage.options(db)['learn'],
                    blocks=dict(db.execute('SELECT source,reason FROM ai_blocks')),
                    external=os.environ.get('AI_MEMORY_EXTERNAL_WORKER')=='1',
                    cli={s:bool(runner.executable(s)) for s in storage.SOURCES})


def action(a):
    op=a.get('op')
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if op=='lifecycle':
            memory_layers.update(db,storage.string(a['id'],80),a)
        elif op=='settings':
            store.configure(db,a['values'])
        elif op=='queue':
            ids=a.get('ids')
            if not isinstance(ids,list) or not 1<=len(ids)<=100:
                raise ValueError('请选择 1–100 条会话')
            for tid in ids:
                tid=storage.string(tid)
                t=store.source(db,tid)
                if t['cursor']>=t['count']:
                    raise ValueError('所选会话已完成整理')
                schedule(db,tid,True)
        elif op=='resume':
            db.execute('DELETE FROM ai_blocks WHERE source=?',(storage.string(a['source']),))
        elif op=='cancel':
            db.execute("""UPDATE ai_jobs SET status='cancelled',lease=NULL WHERE tid=?
                          AND status IN ('queued','running')""",(storage.string(a['id']),))
        elif op in ('accept','reject'):
            store.decide(db,storage.string(a['id']),op=='accept')
        elif op=='rollback':
            store.rollback(db,storage.string(a['id']),int(a['revision']))
        else:
            raise ValueError('未知操作')
    wake.set()
    return {'ok':True}


if __name__=='__main__':
    # Docker transport. No job endpoints or login material are exposed over HTTP.
    if sys.argv[1:] == ['claim']:
        print(json.dumps(claim()))
    elif sys.argv[1:] == ['finish']:
        data=json.load(sys.stdin.buffer)
        finish(data['task'],data.get('result'),data.get('error',''))
