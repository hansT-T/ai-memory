"""Private browser conversations. Native IDs and authorization stay on the server."""
import json
import re
import time
import uuid

import storage
import attachments
import quota
import chat_runner as runner

SCHEMA=quota.SCHEMA+attachments.SCHEMA+"""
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
CREATE TABLE IF NOT EXISTS web_lookup(
 turn TEXT PRIMARY KEY REFERENCES web_turns(id) ON DELETE CASCADE,
 query TEXT NOT NULL, result TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS web_exclusions(tid TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS web_effort(
 turn TEXT PRIMARY KEY REFERENCES web_turns(id) ON DELETE CASCADE, effort TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS web_levels(source TEXT PRIMARY KEY, levels TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS web_entries(
 tid TEXT REFERENCES threads(id) ON DELETE CASCADE, seq INTEGER, turn TEXT UNIQUE,
 source TEXT NOT NULL, PRIMARY KEY(tid,seq));
CREATE TABLE IF NOT EXISTS web_summaries(
 tid TEXT REFERENCES threads(id) ON DELETE CASCADE, source TEXT, summary TEXT, PRIMARY KEY(tid,source));
CREATE INDEX IF NOT EXISTS by_web_origin ON web_chats(tid,parent);
CREATE INDEX IF NOT EXISTS by_web_status ON web_turns(status,stamp);
"""
TURN_FIELDS='id,seq,source,model,question,answer,status,error,stamp,mode,notes'
ACTIVE=('queued','running')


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


def index_turn(db,c,t,legacy=False):
    """Append each genuine exchange once. Never index copied context or CLI prompts."""
    if t['mode']=='copy' or t['status']!='done' or not t['answer']:
        return
    tid=storage.identity('web',c['id'])
    db.execute("INSERT OR IGNORE INTO prefs(id,shared) VALUES(?,?)",(tid,int(not legacy)))
    db.execute("INSERT OR IGNORE INTO threads VALUES(?,'web',?,?,?,?,?,0)",
               (tid,c['id'],t['id'],c['project'],c['title'],t['stamp']))
    seq=db.execute('SELECT count FROM threads WHERE id=?',(tid,)).fetchone()[0]
    if not db.execute("INSERT OR IGNORE INTO web_entries VALUES(?,?,?,?)",
                      (tid,seq,t['id'],t['source'])).rowcount:
        return
    db.executemany('INSERT INTO messages VALUES(?,?,?,?,?)',[
        (tid,seq,'user',t['stamp'],t['question']),(tid,seq+1,'assistant',t['heartbeat'],t['answer'])])
    db.execute("UPDATE threads SET count=?,version=?,updated=?,title=? WHERE id=?",
               (seq+2,t['id'],t['heartbeat'],c['title'],tid))
    db.execute("""INSERT OR IGNORE INTO ai_scope(tid,eligible)
                  SELECT id,shared FROM prefs WHERE id=?""",(tid,))


def migrate(db):
    if not db.execute("SELECT 1 FROM meta WHERE key='native_chat_v5'").fetchone():
        db.execute("UPDATE web_models SET stamp=0")
        db.execute("INSERT INTO meta VALUES('native_chat_v5','1')")
    if db.execute("SELECT 1 FROM meta WHERE key='web_index_v1'").fetchone():
        return
    for src,native in db.execute("SELECT source,native FROM web_sessions"):
        exclude(db,src,native)
    db.execute("UPDATE web_models SET stamp=0")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_work'").fetchone():
        db.execute("""UPDATE web_turns SET status='stopped',error='',lease=NULL
                      WHERE status IN ('approval','queued','running') AND id IN (SELECT turn FROM web_work)""")
    for t in db.execute("SELECT * FROM web_turns WHERE status='done' ORDER BY chat,seq").fetchall():
        index_turn(db,get(db,t['chat']),t,legacy=True)
    db.execute("INSERT OR IGNORE INTO meta VALUES('web_index_v1','1')")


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
        if tid:
            web=db.execute("SELECT native_id FROM threads WHERE source='web' AND id=?",(tid,)).fetchone()
            if web:
                return get(db,web[0])['id']
        seed=origin(db,tid)
        if seed:
            # action() serializes concurrent clicks. Preserve explicit branches.
            existing=db.execute("""SELECT id FROM web_chats c WHERE tid=? AND parent=''
                ORDER BY EXISTS(SELECT 1 FROM web_turns WHERE chat=c.id) DESC,updated DESC,id LIMIT 1""",
                (tid,)).fetchone()
            if existing:
                db.execute("""UPDATE web_chats SET seed_end=?,seed_version=?,project=?
                    WHERE id=? AND NOT EXISTS(SELECT 1 FROM web_turns WHERE chat=?)""",
                    (seed['count'],seed['version'],seed['project'],existing[0],existing[0]))
                return existing[0]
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
        # A branch copies real questions. Inherit a private parent's opt-out.
        db.execute('''INSERT INTO prefs(id,shared)
                      SELECT ?,0 FROM prefs WHERE id=? AND shared=0''',
                   (storage.identity('web',cid),storage.identity('web',parent)))
        turns=db.execute("""SELECT * FROM web_turns WHERE chat=? AND seq<=? AND status='done'
                            ORDER BY seq""",(parent,end)).fetchall()
        for seq,t in enumerate(turns,1):
            copy_id=uid()
            db.execute("""INSERT INTO web_turns VALUES (?,?,?,?,?,?,?,'done','',?,'copy',?,NULL,0)""",
                       (copy_id,cid,seq,t['source'],t['model'],t['question'],t['answer'],t['stamp'],t['notes']))
            db.execute("INSERT INTO web_attachments SELECT ?,pos,file FROM web_attachments WHERE turn=?",
                       (copy_id,t['id']))
    return cid


def download(chat,key):
    with storage.connect() as db:
        row=db.execute("""SELECT content FROM web_files f JOIN web_attachments a ON a.file=f.id
            JOIN web_turns t ON t.id=a.turn WHERE f.id=? AND t.chat=?""",
            (storage.string(key,32),storage.string(chat,32))).fetchone()
        if not row:
            raise ValueError('附件已移除或不属于此对话')
        return row['content']


def detail(cid):
    with storage.connect() as db:
        db.execute('BEGIN')
        c=dict(get(db,cid))
        if c['parent'] and not db.execute("SELECT 1 FROM web_chats WHERE id=?",(c['parent'],)).fetchone():
            c['parent']=''
        c['turns']=[dict(t) for t in db.execute('SELECT '+TURN_FIELDS+' FROM web_turns WHERE chat=? ORDER BY seq',(cid,))]
        levels=dict(db.execute("SELECT turn,effort FROM web_effort JOIN web_turns ON turn=id WHERE chat=?",(cid,)))
        lookups={row['turn']:row for row in db.execute(
            "SELECT turn,query,result FROM web_lookup JOIN web_turns ON turn=id WHERE chat=?",(cid,))}
        files={}
        for r in db.execute('''SELECT a.turn,f.id,f.name,length(f.content) AS size FROM web_attachments a
                JOIN web_turns t ON t.id=a.turn JOIN web_files f ON f.id=a.file
                WHERE t.chat=? ORDER BY a.turn,a.pos''',(cid,)):
            files.setdefault(r['turn'],[]).append(dict(id=r['id'],name=r['name'],size=r['size']))
        for t in c['turns']:
            t['files']=files.get(t['id'],[])
            lookup=lookups.get(t['id'])
            if lookup:
                t.update(query=lookup['query'],web=json.loads(lookup['result']))
            t['effort']=levels.get(t['id'],'')
        tid=storage.identity('web',cid)
        pref=db.execute('SELECT shared FROM prefs WHERE id=?',(tid,)).fetchone()
        c['shared']=bool(pref[0]) if pref else True
        c['indexed']=tid if db.execute("SELECT 1 FROM threads WHERE id=?",(tid,)).fetchone() else ''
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
    db.execute("""UPDATE web_turns SET status='failed',error='服务中断或宿主机未连接，请重试',
                   lease=NULL WHERE (status='running' AND heartbeat<?)
                   OR (status='queued' AND heartbeat<?)""",(now-100,now-600))
    db.execute("""UPDATE web_models SET status='failed',error='获取超时，请检查宿主机进程'
                   WHERE status IN ('queued','running') AND stamp<?""",(now-100,))


def overview(q=''):
    with storage.connect() as db:
        models={r['source']:dict(models=json.loads(r['models']),error=r['error'],status=r['status'])
                for r in db.execute('SELECT * FROM web_models')}
        for src,levels in db.execute("SELECT source,levels FROM web_levels"):
            if src in models:
                models[src]['efforts']=json.loads(levels)
        items=[dict(c) for c in db.execute("""SELECT c.id,c.title,c.project,c.updated,c.parent,c.tid,
                   (SELECT status FROM web_turns WHERE chat=c.id ORDER BY seq DESC LIMIT 1) status
                   FROM web_chats c WHERE instr(lower(title||project),lower(?)) OR EXISTS(
                   SELECT 1 FROM web_turns WHERE chat=c.id AND instr(lower(question||answer),lower(?)))
                   ORDER BY EXISTS(SELECT 1 FROM web_turns WHERE chat=c.id) DESC,c.updated DESC,c.id""",(storage.string(q,200),q))]
        # Hide redundant empty legacy continuations without deleting any records.
        seen=set()
        visible=[]
        for item in items:
            tid=item.pop('tid')
            if tid and not item['parent']:
                if tid in seen and not item['status']:
                    continue
                seen.add(tid)
            visible.append(item)
        return dict(items=visible,sources=models)


def refresh_models(db,force):
    for source in storage.SOURCES:
        db.execute("""INSERT INTO web_models VALUES(?,'{}','',?,'queued')
            ON CONFLICT(source) DO UPDATE SET stamp=excluded.stamp,status='queued',error=''
            WHERE status IN ('ready','failed') AND (? OR stamp<?)""",
            (source,time.time(),force,time.time()-1800))


def submit(db,a):
    cid=storage.string(a['chat'],64)
    c=get(db,cid)
    seed=origin(db,c['tid'])
    source=storage.string(a['source'],20)
    model=storage.string(a['model'],120)
    files=attachments.decode(a.get('files',[]))
    if not storage.string(a['question'],24000):
        raise ValueError('消息不能为空')
    question=storage.redact(a['question'],strip=False)
    if not runner.MODEL.fullmatch(model) or source not in storage.SOURCES:
        raise ValueError('请检查模型和消息内容')
    catalog=db.execute("SELECT models FROM web_models WHERE source=?",(source,)).fetchone()
    if not catalog or model not in json.loads(catalog[0]):
        raise ValueError('所选模型已不可用，请刷新列表')
    effort=storage.string(a.get('effort',''),32)
    levels=db.execute("SELECT levels FROM web_levels WHERE source=?",(source,)).fetchone()
    allowed=json.loads(levels[0]).get(model,[]) if levels else []
    if effort and (effort not in runner.EFFORTS or effort not in allowed):
        raise ValueError('此模型不支持所选思考强度，请刷新模型列表')
    if source=='antigravity' and effort:
        model=model.rpartition('-')[0]+'-'+effort
        if model not in json.loads(catalog[0]):
            raise ValueError('此强度对应的模型不可用')
    last=db.execute("SELECT seq,status,error,mode FROM web_turns WHERE chat=? ORDER BY seq DESC LIMIT 1",(cid,)).fetchone()
    seq=last['seq'] if last else 0
    if seq!=a['after'] or (last and last['status'] in ACTIVE):
        raise ValueError('会话已更新或正在回复，请刷新')
    if seed and seed['project']!=c['project']:
        raise ValueError('来源项目已变更，请从历史重新创建分支')
    if a.get('workspace'):
        raise ValueError('网页仅支持聊天，请刷新页面')
    if a.get('query'):
        raise ValueError('搜索已由客户端按需发起，请刷新页面')
    # Older tabs may opt out, but cannot override the global preference.
    use_notes=bool(storage.flag(a.get('notes',True)) and storage.options(db)['recall'])
    fork=storage.flag(a.get('fork',False))
    if fork and (source!='codex' or not seed or seed['source']!='codex'
            or seed['version']!=c['seed_version'] or not runner.SESSION.fullmatch(seed['native_id'])
            or db.execute("SELECT 1 FROM web_turns WHERE chat=? AND status='done'",(cid,)).fetchone()):
        raise ValueError('无法创建原生分支，请使用上下文副本')
    cross=bool((seed and seed['source']!=source) or db.execute(
        "SELECT 1 FROM web_turns WHERE chat=? AND status='done' AND source<>?",(cid,source)).fetchone())
    scopes=[]
    if seed:
        scopes.append('history')
    if cross:
        scopes.append('cross')
    granted={s[0] for s in db.execute('SELECT scope FROM web_grants WHERE chat=? AND source=?',(cid,source))}
    # A previously failed first resume (including the v5 generic error)
    # never delivered the question. Retry the same native session unless the
    # user explicitly chose a copy. A changed seed needs fresh confirmation.
    retry_original=bool(last and last['mode']=='resume' and last['error'] in (runner.BUSY,runner.LOST)
                        and not db.execute("SELECT 1 FROM web_turns WHERE chat=? AND status='done'",(cid,)).fetchone())
    direct=bool(seed and not fork and not c['parent'] and (not seq or retry_original) and not a.get('fresh')
                and seed['source']==source and runner.SESSION.fullmatch(seed['native_id'])
                and (retry_original or seed['version']==c['seed_version']))
    if (fork or direct or set(scopes)-granted) and a.get('confirm') is not True:
        return dict(confirm=True,source=source,cross=cross,history=bool(seed),fork=bool(fork),direct=direct)
    if direct and retry_original:
        db.execute("UPDATE web_chats SET seed_version=?,seed_end=? WHERE id=?",
                   (seed['version'],seed['count'],cid))
    db.executemany('INSERT OR IGNORE INTO web_grants VALUES(?,?,?)',[(cid,source,s) for s in scopes])
    # Each App Server process reads the client default when no effort is
    # supplied. An earlier explicit effort must not discard the native thread.
    if a.get('fresh') is True:
        db.execute('DELETE FROM web_sessions WHERE chat=? AND source=?',(cid,source))
    token=uid()
    now=time.time()
    db.execute("""INSERT INTO web_turns VALUES (?,?,?,?,?,?,'','queued','',?,?,?,NULL,?)""",
               (token,cid,seq+1,source,model,question,now,'fork' if fork else 'direct' if direct else 'start',int(use_notes),now))
    attachments.save(db,token,files)
    if effort:
        db.execute("INSERT INTO web_effort VALUES(?,?)",(token,effort))
    if 'share' in a and not storage.flag(a['share']):
        db.execute("INSERT OR IGNORE INTO prefs(id,shared) VALUES(?,0)",(storage.identity('web',cid),))
    title=question.strip().splitlines()[0][:80] if not seq and c['title']=='新对话' else c['title']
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
            # Invalid files must not leave an empty chat behind.
            if 'chat' not in a and 'project' in a:
                a=dict(a,chat=create(db,dict(project=a['project'])))
            return submit(db,a)
        elif op=='stop':
            db.execute("""UPDATE web_turns SET status='stopped',error='',lease=NULL WHERE id=?
                          AND status IN ('running','queued')""",(storage.string(a['turn'],64),))
        elif op=='rename':
            title=storage.redact(storage.string(a['title'],120))
            if not title:
                raise ValueError('标题不能为空')
            db.execute('UPDATE web_chats SET title=? WHERE id=?',(title,get(db,a['chat'])['id']))
            db.execute("UPDATE threads SET title=? WHERE source='web' AND native_id=?",(title,a['chat']))
        elif op=='delete':
            cid=get(db,a['chat'])['id']
            tid=storage.identity('web',cid)
            for table in ('ai_jobs','ai_live','ai_scope'):
                db.execute('DELETE FROM '+table+' WHERE tid=?',(tid,))
            db.execute("DELETE FROM threads WHERE id=? AND source='web'",(tid,))
            db.execute('DELETE FROM prefs WHERE id=?',(tid,))
            db.execute('DELETE FROM web_chats WHERE id=?',(cid,))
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
    if seed and seed['project']!=c['project']:
        raise ValueError('来源项目已变更')
    import intelligence
    related=[]
    if t['notes'] and storage.options(db)['recall'] and intelligence.safe(t['question']):
        related=intelligence.recall(t['question'],c['project'],'web',c['id'],connection=db,exclude=c['tid'])
    # Keep a per-provider delivery cursor across switches, never resume a v4
    # isolated CLI session. A privacy change invalidates previously sent context.
    private=[r[0] for r in db.execute("SELECT id FROM prefs WHERE shared=0 ORDER BY id")]
    private.extend(r[0] for r in db.execute("SELECT id FROM memory_status WHERE shared=0 OR state NOT IN ('active','doing') ORDER BY id"))
    fingerprint='v5-'+storage.identity('native-chat',json.dumps([private,storage.options(db),t['notes']]))
    prev=db.execute('SELECT * FROM web_sessions WHERE chat=? AND source=?',(c['id'],t['source'])).fetchone()
    mode,native,cursor='start','',0
    if t['mode'] in ('direct','fork'):
        if not seed or seed['version']!=c['seed_version']:
            raise ValueError('历史已更新，无法使用原生分支')
        mode,native=('fork' if t['mode']=='fork' else 'resume'),seed['native_id']
    elif prev and prev['notes_hash']==fingerprint and prev['cursor']<t['seq']:
        mode,native,cursor='resume',prev['native'],prev['cursor']
    def messages(since,include_seed):
        for r in db.execute("""SELECT source,question,answer FROM web_turns WHERE chat=? AND seq>?
               AND seq<? AND status='done' ORDER BY seq DESC LIMIT 36""",(c['id'],since,t['seq'])):
            yield r['source'],r['answer']
            yield 'user',r['question']
        if seed and include_seed:
            for r in db.execute("""SELECT role,text FROM messages WHERE tid=? AND seq<? ORDER BY seq DESC LIMIT 72""",
                                (c['tid'],c['seed_end'])):
                yield (r['role'] if r['role']=='user' else seed['source']),r['text']
    def build_context(since,include_seed,with_metadata):
        context=compact(messages(since,include_seed))
        if related:
            context['related']=related
        if with_metadata:
            if c['project']:
                context['project']=re.split(r'[/\\]',c['project'])[-1][:160]
            if seed and seed['summary'] and seed['version']==c['seed_version']:
                context['summary']=seed['summary'][:1200]
        return {k:v for k,v in context.items() if v}
    job=dict(source=t['source'],model=t['model'],mode=mode,native=native,project=c['project'],
             context=build_context(cursor,mode=='start',mode!='resume'),question=t['question'])
    if mode=='resume' and t['source']=='codex':
        # Only a fresh thread needs the full bounded history. A fork inherits
        # the parent's context and receives the same delta as a normal resume.
        job['copy_context']=build_context(0,True,True)
    level=db.execute("SELECT effort FROM web_effort WHERE turn=?",(t['id'],)).fetchone()
    job['effort']=level[0] if level else ''
    job['files']=attachments.transfer(db,t['id'])
    return job,fingerprint


def claim():
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        recover(db)
        t=db.execute("SELECT * FROM web_turns WHERE status='queued' ORDER BY stamp LIMIT 1").fetchone()
        if t:
            try:
                job,fingerprint=prepare(db,t)
            except ValueError as e:
                db.execute("UPDATE web_turns SET status='failed',error=? WHERE id=?",(str(e),t['id']))
                return
            lease=uid()+fingerprint
            # A writer conflict happens before register(). Keep a Codex
            # binding until the server has actually accepted the resume.
            if job['source']!='codex' or job['mode']!='resume':
                db.execute('DELETE FROM web_sessions WHERE chat=? AND source=?',(t['chat'],t['source']))
            db.execute("""UPDATE web_turns SET status='running',lease=?,mode=?,heartbeat=? WHERE id=?""",
                       (lease,job['mode'],time.time(),t['id']))
            return dict(job,turn=t['id'],lease=lease)
        limits=quota.claim(db)
        if limits:
            return limits
        row=db.execute("SELECT source,models FROM web_models WHERE status='queued' LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE web_models SET status='running',stamp=? WHERE source=?",(time.time(),row[0]))
            return dict(source=row[0],catalog=True,previous=json.loads(row[1]))


def exclude(db,source,native):
    if runner.SESSION.fullmatch(native):
        tid=storage.identity(source,native)
        # Continue indexing a pre-existing desktop source. Only suppress new
        # native mirrors whose canonical history is the web conversation.
        db.execute('INSERT OR IGNORE INTO web_exclusions SELECT ? WHERE NOT EXISTS (SELECT 1 FROM threads WHERE id=?)',(tid,tid))


def report(a):
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if a.get('quota'):
            return quota.finish(db,a)
        if 'catalog' in a:
            db.execute("INSERT OR REPLACE INTO web_levels VALUES(?,?)",
                       (a['source'],json.dumps(a.get('efforts',{}))))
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
        answer=storage.redact(a['answer'],strip=False) if 'answer' in a and not error else t['answer']
        if state=='running':
            error=a.get('notice',t['error'])
        if a.get('session'):
            if (t['mode']=='resume' and t['source']=='codex'
                    and a.get('via') in ('auto_fork','auto_copy')):
                db.execute('UPDATE web_turns SET mode=? WHERE id=?',(a['via'],t['id']))
                error='' if state=='running' else error
            db.execute('DELETE FROM web_sessions WHERE chat=? AND source=?',(t['chat'],t['source']))
            exclude(db,t['source'],a['session'])
        if state=='done' and a['native']:
            exclude(db,t['source'],a['native'])
            db.execute("INSERT OR REPLACE INTO web_sessions VALUES(?,?,?,?,?)",
                       (c['id'],t['source'],a['native'],t['seq'],a['lease'][32:]))
        db.execute('UPDATE web_turns SET status=?,answer=?,error=?,heartbeat=?,lease=? WHERE id=?',
                   (state,answer,error,now,a['lease'] if state=='running' else None,t['id']))
        if state=='done':
            if t['source']=='antigravity' and a.get('actual') and runner.MODEL.fullmatch(a['actual']):
                db.execute('UPDATE web_turns SET model=? WHERE id=?',(a['actual'],t['id']))
            if 'web' in a:
                db.execute("""INSERT INTO web_lookup VALUES(?,'',?)
                           ON CONFLICT(turn) DO UPDATE SET result=excluded.result""",
                           (t['id'],json.dumps(a['web'])))
            index_turn(db,c,db.execute("SELECT * FROM web_turns WHERE id=?",(t['id'],)).fetchone())
        if state!='running':
            db.execute('UPDATE web_chats SET updated=? WHERE id=?',(now,c['id']))
        return state!='failed'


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
