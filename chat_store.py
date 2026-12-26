"""Private browser conversations. Native IDs and authorization stay on the server."""
import json
import re
import time
import uuid

import storage
import chat_runner as runner
import coding_store as coding

SCHEMA="""
CREATE TABLE IF NOT EXISTS web_chats(
 id TEXT PRIMARY KEY,title TEXT,project TEXT,tid TEXT,seed_end INTEGER,seed_version TEXT,
 parent TEXT,updated REAL);
CREATE TABLE IF NOT EXISTS web_turns(
 id TEXT PRIMARY KEY,chat TEXT REFERENCES web_chats(id) ON DELETE CASCADE,
 seq INTEGER,source TEXT,model TEXT,question TEXT,answer TEXT,status TEXT,
 error TEXT,stamp REAL,mode TEXT,notes INTEGER,lease TEXT,heartbeat REAL,UNIQUE(chat,seq));
CREATE TABLE IF NOT EXISTS web_sessions(
 chat TEXT REFERENCES web_chats(id) ON DELETE CASCADE,source TEXT,native TEXT,
 cursor INTEGER,notes_hash TEXT,PRIMARY KEY(chat,source));
CREATE TABLE IF NOT EXISTS web_grants(
 chat TEXT REFERENCES web_chats(id) ON DELETE CASCADE,source TEXT,scope TEXT,
 PRIMARY KEY(chat,source,scope));
CREATE TABLE IF NOT EXISTS web_models(
 source TEXT PRIMARY KEY,models TEXT,error TEXT,stamp REAL,status TEXT);
CREATE INDEX IF NOT EXISTS by_web_status ON web_turns(status,stamp);
"""
SCHEMA+=coding.SCHEMA
TURN_FIELDS='id,seq,source,model,question,answer,status,error,stamp,mode,notes'
ACTIVE=('queued','running','approval')


def uid():
    return uuid.uuid4().hex


def get(db,cid):
    chat=db.execute("SELECT * FROM web_chats WHERE id=?",(storage.string(cid,64),)).fetchone()
    if not chat:
        raise ValueError('找不到网页对话')
    return chat


def origin(db,tid):
    if not tid:
        return None
    row=db.execute("""SELECT t.*,s.summary FROM threads t JOIN prefs p USING(id)
        LEFT JOIN ai_scope s ON s.tid=t.id WHERE t.id=? AND p.shared=1""",(tid,)).fetchone()
    if not row:
        raise ValueError('原会话已取消共享或不可用，不能继续传递历史')
    return row


def create(db,a):
    cid=uid()
    parent=storage.string(a.get('parent',''),64)
    if parent:
        old=get(db,parent)
        end=a['end']
        if type(end)!=int or not 0<=end<=1000000:
            raise ValueError('请选择分支位置')
        project,tid,count,version,title=[old[k] for k in ('project','tid','seed_end','seed_version','title')]
        title='分支 · '+title[:90]
        origin(db,tid)
    else:
        tid=storage.string(a.get('tid',''),64)
        seed=origin(db,tid)
        if seed:
            project,count,version,title=[seed[k] for k in ('project','count','version','title')]
        else:
            project=storage.string(a.get('project',''),4096)
            if project and not db.execute("""SELECT project FROM threads WHERE project=? UNION
                 SELECT project FROM shared_memories WHERE project=?""",(project,project)).fetchone():
                raise ValueError('项目不可用')
            count,version,title=0,'','新对话'
    db.execute('INSERT INTO web_chats VALUES (?,?,?,?,?,?,?,?)',
               (cid,title,project,tid,count,version,parent,time.time()))
    if parent:
        turns=db.execute("""SELECT * FROM web_turns WHERE chat=? AND seq<=? AND status='done'
                            ORDER BY seq""",(parent,end)).fetchall()
        for seq,t in enumerate(turns,1):
            db.execute("""INSERT INTO web_turns VALUES (?,?,?,?,?,?,?,'done','',?,'copy',?,NULL,0)""",
                       (uid(),cid,seq,t['source'],t['model'],t['question'],t['answer'],t['stamp'],t['notes']))
    return cid


def detail(cid):
    with storage.connect() as db:
        recover(db)
        db.commit()
        db.execute('BEGIN')
        c=dict(get(db,cid))
        if c['parent'] and not db.execute("SELECT 1 FROM web_chats WHERE id=?",(c['parent'],)).fetchone():
            c['parent']=''
        c['turns']=[dict(t) for t in db.execute('SELECT '+TURN_FIELDS+' FROM web_turns WHERE chat=? ORDER BY seq',(cid,))]
        for t in c['turns']:
            coding.details(db,t)
        c['seed']=None
        if c['tid']:
            try:
                seed=origin(db,c['tid'])
                c['seed']=dict(title=seed['title'],source=seed['source'],summary=seed['summary'] if
                               seed['version']==c['seed_version'] else '',
                               canFork=bool(seed['source']=='codex' and seed['version']==c['seed_version']
                                            and runner.SESSION.fullmatch(seed['native_id'])
                                            and not any(t['status']=='done' for t in c['turns'])))
            except ValueError:
                c['blocked']=True
        c.pop('seed_version')
        return c


def recover(db):
    now=time.time()
    coding.recover(db,now)
    db.execute("""UPDATE web_turns SET status='failed',error='服务中断或宿主机未连接，请重试',
                   lease=NULL WHERE (status='running' AND heartbeat<?)
                   OR (status='queued' AND heartbeat<?)""",(now-100,now-600))
    db.execute("""UPDATE web_models SET status='failed',error='获取超时，请检查宿主机进程'
                   WHERE status IN ('queued','running') AND stamp<?""",(now-100,))


def overview(q=''):
    with storage.connect() as db:
        models={r['source']:dict(models=json.loads(r['models']),error=r['error'],status=r['status'])
                for r in db.execute('SELECT * FROM web_models')}
        items=[dict(c) for c in db.execute("""SELECT c.id,c.title,c.project,c.updated,c.parent,
                   (SELECT status FROM web_turns WHERE chat=c.id ORDER BY seq DESC LIMIT 1) status
                   FROM web_chats c WHERE instr(lower(title||project),lower(?)) OR EXISTS(
                   SELECT 1 FROM web_turns WHERE chat=c.id AND instr(lower(question||answer),lower(?)))
                   ORDER BY c.updated DESC""",(storage.string(q,200),q))]
        return dict(items=items,sources=models,workspaces=coding.roots(db))


def refresh_models(db,force):
    for source in storage.SOURCES:
        db.execute("""INSERT INTO web_models VALUES(?,'{}','',?,'queued')
            ON CONFLICT(source) DO UPDATE SET stamp=excluded.stamp,status='queued',error=''
            WHERE status IN ('ready','failed') AND (? OR stamp<?)""",
            (source,time.time(),force,time.time()-1800))


def project_notes(db,c):
    if not c['project']:
        return []
    import intelligence
    notes=[]
    for row in db.execute("""SELECT title,body FROM shared_memories WHERE project=?
                             ORDER BY updated DESC LIMIT 24""",(c['project'],)):
        if intelligence.safe(row['title']+row['body']):
            notes.append([row['title'][:100],row['body'][:400]])
            if len(notes)==8:
                break
    return notes


def submit(db,a):
    cid=storage.string(a['chat'],64)
    c=get(db,cid)
    seed=origin(db,c['tid'])
    source=storage.string(a['source'],20)
    model=storage.string(a['model'],120)
    question=storage.redact(storage.string(a['question'],24000))
    if not question or not runner.MODEL.fullmatch(model) or source not in storage.SOURCES:
        raise ValueError('请检查模型和消息内容')
    catalog=db.execute("SELECT models FROM web_models WHERE source=?",(source,)).fetchone()
    if not catalog or model not in json.loads(catalog[0]):
        raise ValueError('所选模型已不可用，请刷新列表')
    last=db.execute("SELECT seq,status FROM web_turns WHERE chat=? ORDER BY seq DESC LIMIT 1",(cid,)).fetchone()
    seq=last['seq'] if last else 0
    if seq!=a['after'] or (last and last['status'] in ACTIVE):
        raise ValueError('会话已更新或正在回复，请刷新')
    if seed and seed['project']!=c['project']:
        raise ValueError('来源项目已变更，请从历史重新创建分支')
    use_notes=bool(c['project'] and storage.flag(a.get('notes',False)))
    fork=storage.flag(a.get('fork',False))
    key=storage.string(a.get('workspace',''),64)
    if key:
        path=coding.project(db,key)
        if fork:
            raise ValueError('项目操作请使用上下文副本')
    if fork and (source!='codex' or not seed or seed['source']!='codex'
            or seed['version']!=c['seed_version'] or not runner.SESSION.fullmatch(seed['native_id'])
            or db.execute("SELECT 1 FROM web_turns WHERE chat=? AND status='done'",(cid,)).fetchone()):
        raise ValueError('无法创建原生分支，请使用上下文副本')
    cross=bool((seed and seed['source']!=source) or db.execute(
        "SELECT 1 FROM web_turns WHERE chat=? AND status='done' AND source<>?",(cid,source)).fetchone())
    scopes=[]
    if key:
        scopes.append('work:'+key)
    if seed:
        scopes.append('history')
    if cross:
        scopes.append('cross')
    if use_notes:
        scopes.append('notes')
    granted={s[0] for s in db.execute('SELECT scope FROM web_grants WHERE chat=? AND source=?',(cid,source))}
    if (fork or set(scopes)-granted) and a.get('confirm') is not True:
        return dict(confirm=True,source=source,cross=cross,history=bool(seed),notes=use_notes,
                    fork=bool(fork),folder=path if key else '')
    db.executemany('INSERT OR IGNORE INTO web_grants VALUES(?,?,?)',[(cid,source,s) for s in scopes])
    if a.get('fresh') is True:
        db.execute('DELETE FROM web_sessions WHERE chat=? AND source=?',(cid,source))
    token=uid()
    now=time.time()
    db.execute("""INSERT INTO web_turns VALUES (?,?,?,?,?,?,'','queued','',?,?,?,NULL,?)""",
               (token,cid,seq+1,source,model,question,now,'fork' if fork else 'start',int(use_notes),now))
    if key:
        db.execute('INSERT INTO web_work VALUES(?,?,?)',(token,key,path))
    title=question.splitlines()[0][:80] if not seq and c['title']=='新对话' else c['title']
    db.execute('UPDATE web_chats SET title=?,updated=? WHERE id=?',(title,now,cid))
    return dict(turn=token,chat=cid)


def action(a):
    op=a.get('op')
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        recover(db)
        if op=='models':
            refresh_models(db,a.get('force') is True)
        elif op=='create':
            return dict(chat=create(db,a))
        elif op=='send':
            return submit(db,a)
        elif op=='decision':
            coding.decide(db,a)
        elif op=='diff':
            return coding.request_diff(db,a['workspace'])
        elif op=='read_diff':
            return coding.read_diff(db,a['diff'])
        elif op=='stop':
            db.execute("""UPDATE web_turns SET status='stopped',lease=NULL WHERE id=?
                          AND status IN ('running','queued','approval')""",(storage.string(a['turn'],64),))
        elif op=='rename':
            title=storage.redact(storage.string(a['title'],120))
            if not title:
                raise ValueError('标题不能为空')
            db.execute('UPDATE web_chats SET title=? WHERE id=?',(title,get(db,a['chat'])['id']))
        elif op=='delete':
            db.execute('DELETE FROM web_chats WHERE id=?',(get(db,a['chat'])['id'],))
        else:
            raise ValueError('未知操作')
    return dict(ok=True)


def compact(rows):
    """Keep recent messages and a bounded extract of earlier decisions, no extra calls."""
    keep=[]
    digest=[]
    left=16000
    for role,text in rows:
        if '[已隐藏]' in text or '[私钥已隐藏]' in text:
            continue
        if len(keep)<24 and left>0:
            text=text[:min(4000,left)]
            keep.append([role,text])
            left-=len(text)
        elif len(digest)<12:
            sentence=next((s for s in re.split('[。！？\\n]',text) if re.search(
                r'决定|必须|偏好|改用|要求|待办|完成|选择|默认|decision|TODO|prefer',s,re.I)),text[:100])
            digest.append([role,sentence[:120]])
        else:
            break
    return dict(recent=keep[::-1],earlier=digest[::-1])


def prepare(db,t):
    c=get(db,t['chat'])
    seed=origin(db,c['tid'])
    work=coding.claim(db,t['id'])
    if seed and seed['project']!=c['project']:
        raise ValueError('来源项目已变更')
    notes=project_notes(db,c) if t['notes'] else []
    fingerprint=storage.identity('context',json.dumps([notes,seed['version'] if seed else '']))
    prev=db.execute('SELECT * FROM web_sessions WHERE chat=? AND source=?',(c['id'],t['source'])).fetchone()
    mode,native,cursor='start','',0
    if t['mode']=='fork':
        if not seed or seed['version']!=c['seed_version']:
            raise ValueError('历史已更新，无法使用原生分支')
        mode,native='fork',seed['native_id']
    elif not work and prev and prev['notes_hash']==fingerprint:
        mode,native,cursor='resume',prev['native'],prev['cursor']
    def messages():
        for r in db.execute("""SELECT source,question,answer FROM web_turns WHERE chat=? AND seq>?
               AND seq<? AND status='done' ORDER BY seq DESC LIMIT 36""",(c['id'],cursor,t['seq'])):
            yield r['source'],r['answer']
            yield 'user',r['question']
        if seed and mode=='start':
            for r in db.execute("""SELECT role,text FROM messages WHERE tid=? AND seq<? ORDER BY seq DESC LIMIT 72""",
                                (c['tid'],c['seed_end'])):
                yield (r['role'] if r['role']=='user' else seed['source']),r['text']
    context=compact(messages())
    if mode!='resume':
        if notes:
            context['project_memory']=notes
        if c['project']:
            context['project']=re.split(r'[/\\]',c['project'])[-1][:160]
        if seed and seed['summary'] and seed['version']==c['seed_version']:
            context['summary']=seed['summary'][:1200]
    job=dict(source=t['source'],model=t['model'],mode=mode,native=native,
             context={k:v for k,v in context.items() if v},question=t['question'])
    if work:
        job['work']=work
    return job,fingerprint


def claim():
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        recover(db)
        diff=coding.claim_diff(db)
        if diff:
            return diff
        t=db.execute("SELECT * FROM web_turns WHERE status='queued' ORDER BY stamp LIMIT 1").fetchone()
        if t:
            try:
                job,fingerprint=prepare(db,t)
            except ValueError as e:
                db.execute("UPDATE web_turns SET status='failed',error=? WHERE id=?",(str(e),t['id']))
                return
            lease=uid()+fingerprint
            # Only return a saved session to the pool if the whole turn succeeds.
            db.execute('DELETE FROM web_sessions WHERE chat=? AND source=?',(t['chat'],t['source']))
            db.execute("""UPDATE web_turns SET status='running',lease=?,mode=?,heartbeat=? WHERE id=?""",
                       (lease,job['mode'],time.time(),t['id']))
            return dict(job,turn=t['id'],lease=lease)
        row=db.execute("SELECT source FROM web_models WHERE status='queued' LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE web_models SET status='running',stamp=? WHERE source=?",(time.time(),row[0]))
            return dict(source=row[0],catalog=True)


def report(a):
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if 'diff' in a:
            db.execute("UPDATE web_diffs SET state='done',result=? WHERE id=? AND state='running'",
                       (coding.clean(a['text']),a['diff']))
            return True
        if 'workspaces' in a:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('web_projects',?)",(json.dumps(a['workspaces']),))
            return True
        if 'catalog' in a:
            error=a.get('error','')
            db.execute("""UPDATE web_models SET models=?,error=?,stamp=?,status=? WHERE source=?""",
                       (json.dumps(a['catalog']),error,time.time(),'failed' if error else 'ready',a['source']))
            return True
        t=db.execute("SELECT * FROM web_turns WHERE id=? AND lease=? AND status='running'",
                     (a['turn'],a['lease'])).fetchone()
        if not t:
            return False
        now=time.time()
        c=get(db,t['chat'])
        error=a.get('error','')
        if c['tid'] and not db.execute("""SELECT 1 FROM threads JOIN prefs USING(id)
                   WHERE id=? AND project=? AND shared=1""",(c['tid'],c['project'])).fetchone():
            error='原始对话已关闭共享或不可用'
        state='failed' if error else 'done' if 'native' in a else 'running'
        if not error and ('proposal' in a or 'effect' in a):
            try:
                state=coding.record(db,t['id'],a)
                if state=='failed':
                    error='操作未完成，请核对操作记录'
            except ValueError as exc:
                state,error='failed',str(exc)
        answer=storage.redact(a['answer']) if 'answer' in a and not error else t['answer']
        if state=='done' and a['native']:
            db.execute("INSERT OR REPLACE INTO web_sessions VALUES(?,?,?,?,?)",
                       (c['id'],t['source'],a['native'],t['seq'],a['lease'][32:]))
        db.execute('UPDATE web_turns SET status=?,answer=?,error=?,heartbeat=?,lease=? WHERE id=?',
                   (state,answer,error,now,a['lease'] if state=='running' else None,t['id']))
        if state!='running':
            db.execute('UPDATE web_chats SET updated=? WHERE id=?',(now,c['id']))
        return not error


def progress(turn):
    with storage.connect() as db:
        row=db.execute('SELECT status,answer,error,mode,heartbeat FROM web_turns WHERE id=?',
                       (storage.string(turn,64),)).fetchone()
        if not row:
            raise ValueError('回复已移除')
        if row['status'] in ACTIVE and row['heartbeat']<time.time()-(600 if row['status']=='queued' else 100):
            recover(db)
            row=db.execute('SELECT status,answer,error,mode,heartbeat FROM web_turns WHERE id=?',(turn,)).fetchone()
        return dict(row)


if __name__=='__main__':
    import sys
    if sys.argv[1:]==['claim']:
        print(json.dumps(claim()))
    elif sys.argv[1:]==['report']:
        print(json.dumps(report(json.load(sys.stdin.buffer))))
