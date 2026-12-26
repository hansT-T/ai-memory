"""AI proposal ledger. No model output has write access to arbitrary rows."""
import json
import re
import time
import uuid

import model_runner as runner
import storage
import memory_layers

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_scope(
 tid TEXT PRIMARY KEY, eligible INTEGER NOT NULL, cursor INTEGER DEFAULT 0,
 summary TEXT DEFAULT '', updated REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ai_live(
 ticket TEXT PRIMARY KEY, tid TEXT, expires REAL, payload TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ai_jobs(
 tid TEXT PRIMARY KEY, status TEXT NOT NULL, manual INTEGER, upto INTEGER,
 stamp REAL, lease TEXT, error TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ai_calls(stamp REAL, source TEXT);
CREATE TABLE IF NOT EXISTS ai_blocks(source TEXT PRIMARY KEY, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_links(mid TEXT, tid TEXT, PRIMARY KEY(mid,tid));
CREATE TABLE IF NOT EXISTS proposals(
 id TEXT PRIMARY KEY, tid TEXT, project TEXT, seq INTEGER, kind TEXT, subject TEXT,
 body TEXT, action TEXT, target TEXT, snapshot TEXT, reason TEXT,
 state TEXT, stamp REAL, origin TEXT, evidence_hash TEXT
);
CREATE INDEX IF NOT EXISTS ai_state ON proposals(state,stamp);
CREATE VIEW IF NOT EXISTS shared_memories AS
 SELECT m.* FROM memories m WHERE m.shared=1 AND
 (m.thread_id IS NULL OR EXISTS(SELECT 1 FROM threads t JOIN prefs p USING(id)
    WHERE t.id=m.thread_id AND p.shared=1))
 AND NOT EXISTS(SELECT 1 FROM ai_links l LEFT JOIN threads t ON t.id=l.tid
     LEFT JOIN prefs p ON p.id=t.id WHERE l.mid=m.id AND
     (t.id IS NULL OR p.shared<>1 OR t.project<>m.project));
"""
DEFAULTS=dict(auto=False,paused=False,live=True,limit=20,idle=15,merge=True,organizer='antigravity',model='gemini-4-neon-low')


def settings(db):
    row=db.execute("SELECT value FROM meta WHERE key='ai_policy'").fetchone()
    if not row:
        return DEFAULTS.copy()
    # Do not send an existing installation's Codex queue to another account
    # without choosing unified processing on that installation.
    return {**DEFAULTS,'organizer':'original',**json.loads(row[0])}


def configure(db, values):
    cfg=settings(db)
    if not isinstance(values,dict) or not values or set(values)-DEFAULTS.keys():
        raise ValueError('无效的 AI 设置')
    for k,v in values.items():
        if type(v)!=type(DEFAULTS[k]):
            raise ValueError('设置类型错误')
    if not 1<=values.get('limit',cfg['limit'])<=100 or not 1<=values.get('idle',cfg['idle'])<=1440:
        raise ValueError('每天 1–100 次，空闲 1–1440 分钟')
    if values.get('auto') and not cfg['auto']:
        db.execute("INSERT OR IGNORE INTO meta VALUES ('ai_start',?)",(time.time(),))
        register(db)
    if values.get('organizer',cfg['organizer']) not in ('antigravity','original') or not runner.valid_model(values.get('model',cfg['model'])):
        raise ValueError('请选择有效的整理方式和 Gemini 模型')
    cfg.update(values)
    db.execute("INSERT OR REPLACE INTO meta VALUES ('ai_policy',?)",(json.dumps(cfg),))
    if not cfg['auto']:
        db.execute("UPDATE ai_jobs SET status='cancelled',lease=NULL WHERE manual=0 AND status IN ('queued','running')")
    return cfg


def register(db):
    start=db.execute("SELECT value FROM meta WHERE key='ai_start'").fetchone()
    cutoff=float(start[0]) if start else 1e15
    # A later sync may backfill earlier turns. Old threads can never be promoted.
    db.execute("""UPDATE ai_scope SET eligible=0 WHERE eligible=1 AND EXISTS(
        SELECT 1 FROM messages m WHERE m.tid=ai_scope.tid AND m.role='user' AND m.ts<=?)""",(cutoff,))
    # Mark the first observed version of every thread exactly once. Missing dates fail closed.
    db.execute("""INSERT OR IGNORE INTO ai_scope(tid,eligible)
       SELECT t.id, CASE WHEN min(m.ts)>? AND p.shared=1 THEN 1 ELSE 0 END
       FROM threads t JOIN prefs p USING(id) JOIN messages m ON m.tid=t.id
       WHERE m.role='user' AND NOT EXISTS(SELECT 1 FROM ai_scope s WHERE s.tid=t.id)
       GROUP BY t.id""",(cutoff,))


def source(db,tid):
    row=db.execute("""SELECT t.*,s.eligible,s.cursor,s.summary FROM threads t JOIN prefs p USING(id)
        JOIN ai_scope s ON s.tid=t.id WHERE t.id=? AND p.shared=1""",(tid,)).fetchone()
    if not row:
        raise ValueError('来源不存在或未共享')
    return row


def clean(value,limit,optional=False):
    import intelligence
    text=storage.string(value,limit)
    if (not text and not optional) or storage.redact(text)!=text or not intelligence.safe(text) or runner.MARKER in text:
        raise ValueError('结果为空或含有敏感信息')
    return text


def snapshot(row):
    # Retain the v5 fingerprint until a user explicitly edits a profile.
    keys=('title','body','updated','project','thread_id')
    if row['changed']!=row['updated'] or row['expires'] or row['state']!='active':
        keys+=('layer','state','changed','expires')
    return storage.identity(row['id'],json.dumps([row[k] for k in keys]))


def old_notes(db, thread, unified=False):
    """Keep unlinked manual notes, private sources and unrelated legacy data out."""
    rows=db.execute("""SELECT m.*,l.locked,e.ts AS evidence_ts FROM active_memories m
      JOIN threads t ON t.id=m.thread_id JOIN ai_scope s ON s.tid=t.id
      JOIN learned l ON m.id=l.id AND l.locked=0
      LEFT JOIN messages e ON e.tid=t.id AND e.seq=l.seq AND e.role='user'
      WHERE m.project=? AND t.project=m.project AND (? OR t.source=?) AND (s.eligible=1 OR m.thread_id=?)
      AND NOT EXISTS(SELECT 1 FROM ai_links a JOIN threads ot ON a.tid=ot.id
          JOIN ai_scope os ON os.tid=ot.id WHERE a.mid=m.id AND
          ((?=0 AND ot.source<>t.source) OR (os.eligible=0 AND os.tid<>?)))
      ORDER BY m.updated DESC LIMIT 60""",(thread['project'],unified,thread['source'],thread['id'],unified,thread['id']))
    result={}
    for row in rows:
        try:
            clean(row['body'],600)
            clean(row['title'],220)
        except ValueError:
            continue
        result[row['id']]=row
        if len(result)>=20:
            break
    return result


def normalized(s):
    return re.sub(r'\s+','',s.casefold()).rstrip('。.!！')


def supported(body,evidence):
    # Match a complete assertion, never a positive substring inside a negation.
    value=normalized(body)
    if len(value)<4 or re.search(r'[?？]|假设|例如|比如|也许|可能|如果|能否|暂时|这次|should we|example',evidence,re.I):
        return False
    for sentence in re.split(r'[。\n！!；;]',evidence):
        full=normalized(sentence)
        if full==value or re.sub(r'^(?:更正一下|更正|纠正|还要)[，,:：]?', '', full)==value:
            return True
    return False


def propose(db,thread,item,allowed,origin,notes):
    """A proposed edit is bound to a user message and to one exact version of its target."""
    if not isinstance(item,dict) or set(item)!=set(runner.ITEM['required']):
        raise ValueError('记忆字段不完整')
    action,kind,seq=item['action'],item['kind'],item['evidence']
    if action not in runner.ACTIONS or kind not in runner.KINDS or type(seq)!=int or seq not in allowed or type(item['confirmed'])!=bool:
        raise ValueError('缺少有效用户证据')
    body=clean(item['body'],500)
    subject=clean(item['subject'],100)
    reason=clean(item['reason'],240,True)
    target=storage.string(item['target'],80)
    if (action=='add' and target) or (action!='add' and target not in notes):
        raise ValueError('目标记忆不可用')
    tid,project=thread['id'],thread['project']
    msg=db.execute("SELECT text,ts FROM messages WHERE tid=? AND seq=? AND role='user'",(tid,seq)).fetchone()
    if not msg:
        raise ValueError('找不到用户原文')
    evidence=clean(msg['text'],16000)
    mid='auto-'+storage.identity(project,kind+':'+normalized(subject))
    prior=db.execute('SELECT locked FROM learned WHERE id=?',(mid,)).fetchone()
    if not target and prior:
        if prior['locked']:
            return 'protected'
        if mid not in notes:
            # Compare other existing same-topic memories locally, never in the CLI prompt.
            match=db.execute('SELECT * FROM active_memories WHERE id=? AND project=?',(mid,project)).fetchone()
            if not match:
                return 'protected'
            notes={**notes,mid:match}
        target,action=mid,'conflict'
    for key,row in notes.items():
        if normalized(row['body'])==normalized(body):
            target,action=key,'duplicate'
            break
    current=notes.get(target)
    if current and (current['project']!=project or not current['shared']):
        raise ValueError('不可跨项目更新')
    stamp=snapshot(current) if current else ''
    pid=storage.identity(tid,json.dumps([seq,kind,normalized(subject),normalized(body),target]))
    state='duplicate' if action=='duplicate' else 'pending'
    inserted=db.execute("""INSERT OR IGNORE INTO proposals VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (pid,tid,project,seq,kind,subject,body,action,target,stamp,reason,state,time.time(),origin,
         storage.identity('message',evidence)))
    if not inserted.rowcount:
        return 'duplicate'
    if state=='duplicate':
        return state
    # An exact supporting quote is required for unattended writes. Inferences await review.
    explicit=item['confirmed'] and supported(body,evidence)
    if explicit and origin=='cli' and action=='add' and not target:
        return decide(db,pid,True)
    if (action=='merge' and settings(db)['merge'] and origin=='cli' and item['confirmed']
            and current and current['locked']==0 and current['thread_id'] and normalized(body).startswith(normalized(current['body']))):
        extra=normalized(body)[len(normalized(current['body'])):].strip('。；，,.;')
        if supported(extra,evidence):
            return decide(db,pid,True)
    if (action=='replace' and explicit and origin=='cli' and current and current['layer']=='待办'
            and normalized(current['title'].partition(' · ')[2])==normalized(subject)
            and kind=='进展' and re.search(r'已完成|已解决|已验收|已上线|已部署',body)
            and not re.search(r'未|没|否|不|尚|计划|预计|如果|假设|取消',evidence)
            and msg['ts']>(current['evidence_ts'] or current['updated'])):
        return decide(db,pid,True)
    if (action=='replace' and explicit and origin=='cli' and current and current['locked']==0
            and not (current['layer']=='待办' and kind=='进展')
            and msg['ts']>(current['evidence_ts'] or current['updated'])
            and re.search('更正|纠正|改为|改用|改成|替换|instead',evidence,re.I)):
        return decide(db,pid,True)
    return state


def write_revision(db,mid,title,body,thread,seq,previous=None,lock=False):
    tid=thread['id']
    now=time.time()
    old=db.execute('SELECT * FROM learned WHERE id=?',(mid,)).fetchone()
    if old and old['locked'] and not lock:
        raise ValueError('手动接管的记忆不可自动覆盖')
    if previous and previous['thread_id']:
        db.execute('INSERT OR IGNORE INTO ai_links VALUES(?,?)',(mid,previous['thread_id']))
    db.execute('INSERT OR IGNORE INTO ai_links VALUES(?,?)',(mid,tid))
    rev=old['revision']+1 if old else 1
    db.execute("""INSERT INTO memories VALUES(?,?,?,?,?,1,?) ON CONFLICT(id) DO UPDATE SET
        body=excluded.body,updated=excluded.updated,thread_id=excluded.thread_id""",
        (mid,title,body,thread['project'],now,tid))
    db.execute('INSERT OR REPLACE INTO learned VALUES(?,?,?,?,?)',(mid,rev,int(lock),seq,now))
    db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?)',(mid,rev,tid,seq,now,body))


def decide(db,pid,accept):
    row=db.execute("SELECT * FROM proposals WHERE id=? AND state='pending'",(pid,)).fetchone()
    if not row:
        raise ValueError('候选已处理')
    if accept:
        thread=source(db,row['tid'])
        msg=db.execute("SELECT text FROM messages WHERE tid=? AND seq=? AND role='user'",(row['tid'],row['seq'])).fetchone()
        if not msg or storage.identity('message',msg[0])!=row['evidence_hash'] or row['project']!=thread['project']:
            raise ValueError('来源已变化，请重新整理')
        previous=None
        if row['target']:
            mid=row['target']
            previous=db.execute("""SELECT m.* FROM active_memories m JOIN learned l USING(id)
                WHERE m.id=? AND m.project=? AND l.locked=0""",(mid,row['project'])).fetchone()
            if not previous or snapshot(previous)!=row['snapshot']:
                raise ValueError('目标已变化、隐藏或被手动接管，请重新核对')
        else:
            mid='auto-'+storage.identity(row['project'],row['kind']+':'+normalized(row['subject']))
            if db.execute('SELECT 1 FROM learned WHERE id=?',(mid,)).fetchone():
                raise ValueError('该主题已存在或已被删除')
        write_revision(db,mid,row['kind']+' · '+row['subject'],row['body'],thread,row['seq'],previous)
        if previous and previous['layer']=='待办' and row['kind']=='进展' and row['action']=='replace':
            memory_layers.update(db,mid,dict(state='done'))
        db.execute('UPDATE proposals SET target=? WHERE id=?',(mid,pid))
    state='accepted' if accept else 'rejected'
    db.execute('UPDATE proposals SET state=? WHERE id=?',(state,pid))
    return state


def rollback(db,mid,revision):
    old=db.execute('SELECT * FROM active_memories WHERE id=?',(mid,)).fetchone()
    row=db.execute('SELECT * FROM revisions WHERE id=? AND revision=?',(mid,revision)).fetchone()
    if not old or not row:
        raise ValueError('记忆或来源未共享')
    thread=source(db,row['tid'])
    if thread['project']!=old['project']:
        raise ValueError('项目已变化')
    write_revision(db,mid,old['title'],row['body'],thread,row['seq'],old,True)


def ticket(db,tid):
    cfg=settings(db)
    if not cfg['live'] or not storage.options(db)['learn']:
        return ''
    row=db.execute("""SELECT 1 FROM ai_scope s JOIN prefs p ON s.tid=p.id
         WHERE tid=? AND eligible=1 AND shared=1""",(tid,)).fetchone()
    if not row and db.execute('SELECT 1 FROM prefs WHERE id=?',(tid,)).fetchone():
        return ''
    token=uuid.uuid4().hex
    db.execute('INSERT INTO ai_live(ticket,tid,expires) VALUES(?,?,?)',(token,tid,time.time()+3600))
    return token


def live(db,name,args,defer=True):
    cfg=settings(db)
    row=db.execute('SELECT tid FROM ai_live WHERE ticket=? AND expires>?',
                   (args['ticket'],time.time())).fetchone()
    if not row or not cfg['live'] or not storage.options(db)['learn']:
        raise ValueError('当前会话未授权或凭证已过期')
    tid=row['tid']
    known=db.execute('SELECT 1 FROM ai_scope WHERE tid=?',(tid,)).fetchone()
    t=source(db,tid) if known else None
    if t and not t['eligible']:
        raise ValueError('旧会话请在网页手动选择')
    evidence=clean(args['quote'],200)
    if len(evidence)<4:
        raise ValueError('请提供至少四个字符的用户原文')
    msg=db.execute("""SELECT seq,text FROM messages WHERE tid=? AND role='user' AND instr(text,?)>0
        ORDER BY seq DESC LIMIT 1""",(tid,evidence)).fetchone()
    if not msg or not t:
        if not defer:
            raise LookupError()
        for key,value in args.items():
            if key not in ('ticket','target'):
                clean(value,1200,True)
        saved=db.execute('SELECT payload FROM ai_live WHERE ticket=?',(args['ticket'],)).fetchone()[0]
        batch=json.loads(saved or '[]')
        if len(batch)>=8:
            raise ValueError('本轮候选已达上限')
        batch.append([name,args])
        db.execute('UPDATE ai_live SET payload=? WHERE ticket=?',(json.dumps(batch),args['ticket']))
        return {'state':'awaiting_sync'}
    clean(msg['text'],16000)
    if name=='summarize_session':
        db.execute('UPDATE ai_scope SET summary=?,updated=? WHERE tid=?',
                   (clean(args['summary'],1200),time.time(),t['id']))
        return {'state':'summarized'}
    action={'propose_memory':'add','propose_merge':'merge','report_conflict':'conflict'}[name]
    item=dict(kind=args['kind'],subject=args['subject'],body=args['body'],action=action,
              target=args.get('target',''),evidence=msg['seq'],reason=args.get('reason',''),confirmed=False)
    return {'state':propose(db,t,item,{msg['seq']},'live',old_notes(db,t))}

def reconcile(db):
    """Only release a staged suggestion after matching the synced shared user message."""
    db.execute('DELETE FROM ai_live WHERE expires<?',(time.time(),))
    for row in db.execute("SELECT * FROM ai_live WHERE payload<>''").fetchall():
        waiting=[]
        for name,args in json.loads(row['payload']):
            try:
                live(db,name,args,False)
            except LookupError:
                waiting.append([name,args])
            except (ValueError,KeyError,TypeError):
                pass
        db.execute('UPDATE ai_live SET payload=? WHERE ticket=?',
                   (json.dumps(waiting) if waiting else '',row['ticket']))
