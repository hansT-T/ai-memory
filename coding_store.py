"""Server-side approvals. Only host workers receive immutable operation payloads."""
import json
import os
import time
import uuid

import storage
import workspace

SCHEMA="""
CREATE TABLE IF NOT EXISTS web_work(
 turn TEXT PRIMARY KEY REFERENCES web_turns(id) ON DELETE CASCADE, root TEXT, path TEXT);
CREATE TABLE IF NOT EXISTS web_steps(
 id TEXT PRIMARY KEY,turn TEXT REFERENCES web_work(turn) ON DELETE CASCADE,
 seq INTEGER,action TEXT,state TEXT,result TEXT,expires REAL,UNIQUE(turn,seq));
CREATE TABLE IF NOT EXISTS web_diffs(
 id TEXT PRIMARY KEY, root TEXT, state TEXT, result TEXT, stamp REAL);
CREATE TRIGGER IF NOT EXISTS stop_steps AFTER UPDATE OF status ON web_turns
 WHEN NEW.status IN ('failed','stopped') BEGIN
 UPDATE web_steps SET state=CASE WHEN state='executing' THEN 'interrupted' ELSE 'cancelled' END
 WHERE turn=NEW.id AND state IN ('pending','approved','executing');
 END;
"""
TTL=900


def roots(db):
    if os.environ.get('AI_MEMORY_EXTERNAL_WORKER')=='1':
        row=db.execute("SELECT value FROM meta WHERE key='web_projects'").fetchone()
        return json.loads(row[0]) if row else {}
    return workspace.public()


def project(db,key):
    path=roots(db).get(storage.string(key,64))
    if not path:
        raise ValueError('此工作目录尚未在宿主机登记')
    return path


def history(db,turn,private=False):
    steps=[]
    for row in db.execute('SELECT * FROM web_steps WHERE turn=? ORDER BY seq',(turn,)):
        item=json.loads(row['action'])
        result=json.loads(row['result'])
        if private:
            if row['state'] in ('done','error'):
                steps.append(dict({k:item[k] for k in ('kind','path','argv','start') if k in item},**result))
        else:
            result.pop('hash',None)
            for k in ('old','new','expected','after'):
                item.pop(k,None)
            steps.append(dict(item,id=row['id'],state=row['state'],expires=row['expires'],result=result))
    return steps


def details(db,t):
    w=db.execute('SELECT * FROM web_work WHERE turn=?',(t['id'],)).fetchone()
    if w:
        t.update(workspace=w['root'],folder=w['path'],steps=history(db,t['id']))


def recover(db,now):
    db.execute("""UPDATE web_turns SET status='stopped',lease=NULL WHERE status IN ('approval','queued')
          AND id IN (SELECT turn FROM web_steps WHERE state IN ('pending','approved') AND expires<?)""",(now,))
    db.execute("DELETE FROM web_diffs WHERE stamp<?",(now-180,))


def decide(db,a):
    turn=storage.string(a['turn'],64)
    step=storage.string(a['step'],64)
    allow=storage.flag(a['allow'])
    t=db.execute("""SELECT s.id,w.root,w.path FROM web_steps s JOIN web_work w ON w.turn=s.turn
        JOIN web_turns t ON t.id=s.turn WHERE s.turn=? AND s.id=? AND s.state='pending'
        AND t.status='approval' AND s.expires>?""",(turn,step,time.time())).fetchone()
    if not t:
        raise ValueError('审批已过期或已处理，请刷新')
    if allow and project(db,t['root'])!=t['path']:
        raise ValueError('工作目录已变更')
    db.execute('UPDATE web_steps SET state=? WHERE id=?',('approved' if allow else 'denied',step))
    db.execute('UPDATE web_turns SET status=?,heartbeat=? WHERE id=?',
               ('queued' if allow else 'stopped',time.time(),turn))


def claim(db,tid):
    work=db.execute('SELECT * FROM web_work WHERE turn=?',(tid,)).fetchone()
    if not work:
        return None
    if project(db,work['root'])!=work['path']:
        raise ValueError('工作目录已变更')
    row=db.execute("SELECT * FROM web_steps WHERE turn=? AND state='approved'",(tid,)).fetchone()
    if row:
        if row['expires']<time.time():
            raise ValueError('批准已失效')
        db.execute("UPDATE web_steps SET state='executing' WHERE id=?",(row['id'],))
        return dict(key=work['root'],step=row['id'],action=json.loads(row['action']))
    return dict(key=work['root'],steps=history(db,tid,True))


def record(db,tid,a):
    now=time.time()
    if 'proposal' in a:
        item=a['proposal']
        item['message']=storage.redact(item['message'])
        if item.get('preview') and clean(item['preview'])!=item['preview']:
            raise ValueError('差异疑似含有凭据，拒绝自动写入')
        count=db.execute('SELECT count(*) FROM web_steps WHERE turn=?',(tid,)).fetchone()[0]
        if count>=workspace.MAX_STEPS:
            raise ValueError('已达操作上限')
        db.execute("INSERT INTO web_steps VALUES(?,?,?,?,'pending','{}',?)",
                   (uuid.uuid4().hex,tid,count+1,json.dumps(item),now+TTL))
        return 'approval'
    if 'effect' in a:
        result=a['effect']
        result['output']=clean(result['output'])
        state='error' if result.get('error') or result.get('code') else 'done'
        if not db.execute("""UPDATE web_steps SET state=?,result=? WHERE id=? AND turn=?
            AND state='executing'""",(state,json.dumps(result),a['step'],tid)).rowcount:
            raise ValueError('操作已失效')
        return 'failed' if result.get('error') else 'queued'


def clean(s):
    # Redact credentials while preserving whitespace needed for exact edits.
    if not s.strip():
        return s
    return s[:len(s)-len(s.lstrip())]+storage.redact(s)+s[len(s.rstrip()):]


def request_diff(db,key):
    project(db,key)
    token=uuid.uuid4().hex
    db.execute("INSERT INTO web_diffs VALUES(?,?,'queued','',?)",(token,key,time.time()))
    return dict(diff=token)


def claim_diff(db):
    row=db.execute("SELECT * FROM web_diffs WHERE state='queued' ORDER BY stamp LIMIT 1").fetchone()
    if row:
        db.execute("UPDATE web_diffs SET state='running' WHERE id=?",(row['id'],))
        return dict(diff=row['id'],key=row['root'])


def read_diff(db,token):
    row=db.execute('SELECT * FROM web_diffs WHERE id=?',(storage.string(token,64),)).fetchone()
    if not row:
        raise ValueError('差异已过期，请刷新')
    project(db,row['root'])
    if row['state']=='done':
        db.execute('DELETE FROM web_diffs WHERE id=?',(token,))
    return dict(status=row['state'],text=row['result'])
