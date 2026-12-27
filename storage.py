"""ai-memory 本地索引。原始会话只读，整理状态独立保存。"""
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid
import ai_store
import memory_layers
from model_runner import MARKER, CHAT_MARKER
from runtime_paths import data_dir, history_home, project_path

SOURCES = ('codex', 'antigravity')
BASE = data_dir()
DB = BASE / 'library.sqlite3'
INDEX_VERSION = '3:'
SCHEMA = """
CREATE TABLE IF NOT EXISTS threads(
 id TEXT PRIMARY KEY, source TEXT NOT NULL, native_id TEXT NOT NULL, version TEXT NOT NULL,
 project TEXT NOT NULL, title TEXT NOT NULL, updated REAL NOT NULL, count INTEGER NOT NULL,
 UNIQUE(source,native_id)
);
CREATE TABLE IF NOT EXISTS prefs(
 id TEXT PRIMARY KEY, favorite INTEGER DEFAULT 0, shared INTEGER DEFAULT 1, alias TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS messages(
 tid TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE, seq INTEGER NOT NULL,
 role TEXT NOT NULL, ts REAL NOT NULL, text TEXT NOT NULL, PRIMARY KEY(tid,seq)
);
CREATE VIRTUAL TABLE IF NOT EXISTS idx USING fts5(text, content='messages',content_rowid='rowid',tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS msg_insert AFTER INSERT ON messages BEGIN
 INSERT INTO idx(rowid,text) VALUES(new.rowid,new.text);
END;
CREATE TRIGGER IF NOT EXISTS msg_delete AFTER DELETE ON messages BEGIN
 INSERT INTO idx(idx,rowid,text) VALUES('delete',old.rowid,old.text);
END;
CREATE TABLE IF NOT EXISTS memories(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, project TEXT NOT NULL,
 updated REAL NOT NULL, shared INTEGER NOT NULL, thread_id TEXT
);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS learned(
 id TEXT PRIMARY KEY, revision INTEGER NOT NULL, locked INTEGER NOT NULL DEFAULT 0,
 seq INTEGER NOT NULL, stamp REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS revisions(
 id TEXT, revision INTEGER, tid TEXT, seq INTEGER, stamp REAL, body TEXT,
 PRIMARY KEY(id,revision)
);
CREATE TABLE IF NOT EXISTS embeddings(
 digest TEXT PRIMARY KEY, vector BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS recall_events(
 session TEXT PRIMARY KEY, source TEXT, fingerprint TEXT, context_hash TEXT, stamp REAL, hits INTEGER
);
CREATE INDEX IF NOT EXISTS by_updated ON threads(updated DESC);
"""
PRIVATE = re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)', re.S)
SECRET = re.compile(r'''(?ix)
 (?:\b(?:sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9_]{20,}|github_pat_[a-z0-9_]{20,}|AIza[a-z0-9_-]{28,}|AKIA[A-Z0-9]{16}|xox[baprs]-[a-z0-9-]{15,}))
 |(?:\bBearer\s+[a-z0-9+/=._~-]{8,})
 |(?:(?:https?|ssh|postgres(?:ql)?|mysql|redis)://[^/\s:@]+:[^/\s@]+@)
''')
ASSIGN = re.compile(r'''(?ix)(["']?\b(?:[a-z0-9]*_)*(?:api[_-]?key|access[_-]?token|secret[_-]?key|token|password|passwd|client[_-]?secret|refresh[_-]?token|secret|authorization)\b["']?\s*[:=]\s*)(?:"[^"\r\n]+"|'[^'\r\n]+'|[^\s,;&\]}]{4,})''')

def redact(s, *, strip=True):
    s = str(s or '').replace('\x00', '').encode('utf-8', 'replace').decode()
    if strip:
        s=s.strip()
    return ASSIGN.sub(r'\1[已隐藏]', SECRET.sub('[已隐藏]', PRIVATE.sub('[私钥已隐藏]', s)))

@contextlib.contextmanager
def connect():
    db = sqlite3.connect(str(DB), timeout=12)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA secure_delete=ON')
    try:
        with db:
            yield db
    finally:
        db.close()

def init():
    import chat_store
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with connect() as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA+ai_store.SCHEMA+chat_store.SCHEMA+memory_layers.SCHEMA)
        chat_store.migrate(db)
        ai_store.register(db)
        db.execute("INSERT OR IGNORE INTO meta VALUES('ai_start',?)",(time.time(),))
    if os.name!='nt':
        DB.chmod(0o600)

def number(v):
    try:
        f = float(v)
        return f if math.isfinite(f) and 0 < f < 32503680000 else 0
    except (TypeError, ValueError, OverflowError):
        return 0

def identity(source, native):
    return hashlib.sha256((source+'\0'+native).encode()).hexdigest()[:28]

def sync(home=None, providers=None):
    if providers is None:
        from codex_source import discover
        from other_sources import agy_discover
        providers = {'codex':discover, 'antigravity':agy_discover}
    home = home or history_home()
    errors, changed = [], 0
    for source, provider in providers.items():
        seen = set()
        with connect() as db:
            versions = dict(db.execute('SELECT id,version FROM threads WHERE source=?',(source,)))
        try:
            items = list(provider(home))
        except Exception as exc:
            errors.append('%s 读取失败 (%s)，保留上次索引' % (source, type(exc).__name__))
            continue
        for item in items:
            try:
                sid = identity(source, item['id'])
                if re.search(r'(?:^|[/\\])ai-memory-chat-[\w-]+$',str(item.get('project',''))):
                    continue
                seen.add(sid)
                v = INDEX_VERSION + str(item['version'])
                if versions.get(sid) == v:
                    continue
                data = []
                for msg in item['load']():
                    if msg['role'] not in ('user','assistant'):
                        continue
                    text = redact(msg['text'])
                    if text:
                        data.append((sid,len(data),msg['role'],number(msg.get('ts')),text))
                if any(row[2]=='user' and (MARKER in row[4][:128] or row[4].startswith(CHAT_MARKER)) for row in data):
                    continue
                if not data or not any(row[2]=='user' for row in data):
                    continue
                title = redact(item.get('title')) or next(r[4] for r in data if r[2]=='user').splitlines()[0]
                title = ' '.join(title.split())[:220]
                proj = project_path(item.get('project'))
                updated = max(row[3] for row in data) or number(item.get('updated')) or time.time()
                with connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    if db.execute("SELECT 1 FROM web_exclusions WHERE tid=?",(sid,)).fetchone():
                        continue
                    db.execute('INSERT OR IGNORE INTO prefs(id) VALUES (?)', (sid,))
                    db.execute('DELETE FROM threads WHERE id=?', (sid,))
                    db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?,?,?)',
                               (sid, source, item['id'],v,proj,title,updated,len(data)))
                    db.executemany('INSERT INTO messages VALUES (?,?,?,?,?)', data)
                changed += 1
            except Exception as exc:
                errors.append('%s 有会话未能更新 (%s)' % (source, type(exc).__name__))
        # Do not prune a source on permission loss or a transient empty scan.
        if seen and source in SOURCES:
            with connect() as db:
                db.executemany('DELETE FROM threads WHERE id=?', [(x,) for x in versions.keys()-seen])
    with connect() as db:
        ai_store.register(db)
        ai_store.reconcile(db)
        db.execute("INSERT OR REPLACE INTO meta VALUES('synced_at',?)", (time.time(),))
        db.execute("INSERT OR REPLACE INTO meta VALUES('errors',?)", (json.dumps(errors[:8]),))
    return {'changed':changed, 'errors':errors}

OPTIONS=('recall','learn','cross')
def options(db):
    meta=dict(db.execute("SELECT key,value FROM meta"))
    return {k:meta.get(k,'1')=='1' for k in OPTIONS}

def configure(values):
    if not values or set(values)-set(OPTIONS):
        raise ValueError('设置项无效')
    with connect() as db:
        db.executemany('INSERT OR REPLACE INTO meta VALUES(?,?)',[(k,str(flag(v))) for k,v in values.items()])
    return {'ok':True}

def stats():
    with connect() as db:
        meta = dict(db.execute('SELECT key,value FROM meta'))
        sources = dict(db.execute('SELECT source,count(*) FROM threads GROUP BY source'))
        projects = [dict(r) for r in db.execute("""SELECT project,sum(n) count FROM (
          SELECT project,count(*) n FROM threads GROUP BY project
          UNION ALL SELECT project,0 FROM memories GROUP BY project
        ) GROUP BY project ORDER BY count DESC,project""")]
        import vectors
        events=[dict(r) for r in db.execute('SELECT source,max(stamp) stamp,hits FROM recall_events GROUP BY source')]
        return dict(options=options(db),events=events,vector_backend='Apple NaturalLanguage' if vectors.library() else 'TF-IDF',
            automatic=db.execute('SELECT count(*) FROM learned JOIN memories USING(id) WHERE locked=0').fetchone()[0],
            vectors=db.execute('SELECT count(*) FROM embeddings WHERE length(vector)>0').fetchone()[0],
            count=sum(sources.values()), projects=projects, sources=[
            dict(source=x,count=sources.get(x,0),configured=bool(sources.get(x))) for x in (*SOURCES,'web')],
            memories=db.execute('SELECT COUNT(*) FROM memories').fetchone()[0],
            favorites=db.execute('SELECT COUNT(*) FROM threads JOIN prefs USING(id) WHERE favorite=1').fetchone()[0],
            synced_at=float(meta.get('synced_at',0)),errors=json.loads(meta.get('errors','[]')))

def string(x, limit=1024):
    if not isinstance(x,str) or len(x)>limit or '\x00' in x:
        raise ValueError('内容格式错误或超长')
    return x.strip()

def flag(x):
    if not isinstance(x,bool):
        raise ValueError('请选择开启或关闭')
    return int(x)

def bound(x, default, cap):
    try:
        return min(max(int(x),0),cap)
    except (ValueError,TypeError):
        return default

def view(row):
    d = dict(row)
    for key in ('favorite','shared'):
        if key in d:
            d[key]=bool(d[key])
    return d

FIELDS = "t.id,t.source,t.project,COALESCE(NULLIF(p.alias,''),t.title) title,t.updated,t.count,p.favorite,p.shared"
JOIN = ' FROM threads t JOIN prefs p ON t.id=p.id '
def excerpt(text,q,n=180):
    i = text.lower().find(q.lower()) if q else 0
    start = max(i-n//3,0)
    return ('…' if start else '') + text[start:start+n].strip() + ('…' if len(text)>start+n else '')

def _message_match(q):
    if len(q) >= 3:
        return 'm.rowid IN (SELECT rowid FROM idx WHERE idx MATCH ?)', '"'+q.replace('"','""')+'"'
    return 'instr(lower(m.text),lower(?))>0',q

def threads(args, mcp=False):
    q = string(args.get('q',''),200)
    where,params = [],[]
    if mcp:
        where.append('p.shared=1')
    if args.get('source'):
        where.append('t.source=?')
        params.append(string(args['source']))
    if 'project' in args:
        where.append('t.project=?')
        params.append(string(args['project'],4096))
    if str(args.get('favorite','')).lower() in ('1','true'):
        where.append('p.favorite=1')
    cte,hit,join = '', 'NULL AS match', JOIN
    if q:
        cond,term = _message_match(q)
        cte = 'WITH hits AS (SELECT m.tid,min(m.seq) n FROM messages m WHERE '+cond+' GROUP BY m.tid) '
        join += ' LEFT JOIN hits ON hits.tid=t.id '
        hit = 'hits.n AS match'
        where.append("(hits.n IS NOT NULL OR instr(lower(coalesce(nullif(p.alias,''),t.title)),lower(?))>0)")
        params = [term] + params + [q]
    sql = cte+'SELECT '+FIELDS+','+hit+join+(' WHERE '+' AND '.join(where) if where else '')+' ORDER BY t.updated DESC,t.id'
    offset = bound(args.get('offset'),0,1000000)
    limit = max(1,bound(args.get('limit'),50,100))
    with connect() as db:
        rows = db.execute(sql,params).fetchall()
        result = []
        for r in rows[offset:offset+limit]:
            d = view(r)
            seq = d['match'] if d['match'] is not None else d['count']-1
            msg = db.execute('SELECT text FROM messages WHERE tid=? AND seq=?',(d['id'],seq)).fetchone()
            d['snippet'] = excerpt(msg[0],q,360 if mcp else 170) if msg else ''
            result.append(d)
        return dict(items=result,total=len(rows))

def _thread_info(db,sid,project=None):
    row = db.execute('SELECT '+FIELDS+JOIN+'WHERE t.id=?',(sid,)).fetchone()
    if not row or (project is not None and (not row['shared'] or row['project'] != project)):
        raise KeyError('会话不存在或未共享')
    return view(row)

def _messages(db,sid,offset,limit):
    rows = db.execute('SELECT seq,role,text,ts FROM messages WHERE tid=? AND seq>=? ORDER BY seq LIMIT ?',
                      (sid,offset,-1 if limit is None else limit))
    return [dict(r) for r in rows]

def thread(sid, project=None, offset=0, limit=None):
    sid = string(sid)
    with connect() as db:
        db.execute("BEGIN")
        info = _thread_info(db,sid,project)
        return dict(thread=info,messages=_messages(db,sid,offset,limit))

def thread_page(args):
    """Read one history page and its boundaries from the same snapshot."""
    sid = string(args.get('id',''))
    limit = max(1,bound(args.get('limit'),10,10))
    q = string(args.get('q',''),200)
    with connect() as db:
        db.execute("BEGIN")
        info = _thread_info(db,sid)
        count = info['count']
        matches = []
        if q:
            cond,term = _message_match(q)
            matches = [r[0] for r in db.execute(
                'SELECT m.seq FROM messages m WHERE m.tid=? AND '+cond+' ORDER BY m.seq',(sid,term))]
        if 'before' in args:
            end = bound(args['before'],count,count)
            limit = min(limit,end)
            start = end-limit
        elif 'offset' in args:
            start = bound(args['offset'],0,count)
        elif matches:
            start = max(0,min(matches[0]-limit//2,count-limit))
        else:
            start = max(0,count-limit)
        return dict(thread=info,matches=matches,messages=_messages(db,sid,start,limit))

def update_thread(args):
    sid = string(args.get('id'))
    updates = {k:flag(args[k]) for k in ('favorite','shared') if k in args}
    if 'title' in args:
        updates['alias'] = redact(string(args['title'],220))
    if not updates:
        raise ValueError('没有要修改的内容')
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        web=db.execute("SELECT native_id FROM threads WHERE id=? AND source='web'",(sid,)).fetchone()
        if web and updates.get('shared')==1:
            import chat_store
            chat_store.origin(db,chat_store.get(db,web[0])['tid'])
        if updates.get('shared')==0:
            # A continuation may quote its private source. Never re-enable it implicitly.
            for entry in db.execute("SELECT id FROM web_chats WHERE tid=?",(sid,)).fetchall():
                child=identity('web',entry[0])
                db.execute("UPDATE prefs SET shared=0 WHERE id=?",(child,))
                db.execute("DELETE FROM ai_jobs WHERE tid=?",(child,))
            db.execute('DELETE FROM ai_live WHERE tid=?',(sid,))
            db.execute("UPDATE ai_jobs SET status='cancelled',lease=NULL WHERE tid=? AND status IN ('running','queued')",(sid,))
            linked=' WHERE chat IN (SELECT id FROM web_chats WHERE tid=?)'
            db.execute("UPDATE web_turns SET status='stopped',lease=NULL"+linked+
                       " AND status IN ('running','queued')",(sid,))
            db.execute('DELETE FROM web_sessions'+linked,(sid,))
            db.execute('DELETE FROM web_grants'+linked,(sid,))
        if not db.execute('UPDATE prefs SET '+','.join(k+'=?' for k in updates)+' WHERE id=?', [*updates.values(),sid]).rowcount:
            raise KeyError('找不到会话')
    return {'ok':True,'id':sid}

def memories(args,mcp=False):
    q=string(args.get('q',''),200)
    cond,params=[],[]
    if 'project' in args:
        cond.append('project=?')
        params.append(string(args['project'],4096))
    if q:
        cond.append("instr(lower(title||char(10)||body),lower(?))>0")
        params.append(q)
    if mcp:
        cond.append("memories.id IN (SELECT id FROM active_memories)")
    with connect() as db:
        rows=db.execute('SELECT memories.*,learned.revision,learned.locked FROM memory_status memories LEFT JOIN learned USING(id)'+(' WHERE '+' AND '.join(cond) if cond else '')+' ORDER BY updated DESC',params).fetchall()
        items=[view(r) for r in rows]
        if not mcp:
            for item in items:
                if item['revision']:
                    item['versions']=[dict(r) for r in db.execute(
                        'SELECT * FROM revisions WHERE id=? ORDER BY revision DESC LIMIT 20',(item['id'],))]
        return dict(total=len(rows),items=items)

def edit_memory(args):
    sid=string(args.get('id') or '')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        old=db.execute('SELECT * FROM memories WHERE id=?',(sid,)).fetchone() if sid else None
        if sid and not old:
            raise KeyError('找不到记忆')
        if args.get('share_only') is True and old:
            db.execute('UPDATE memories SET shared=? WHERE id=?',(flag(args['shared']),sid))
            return {'ok':True,'id':sid}
        if old:
            # Users own edited facts. Keep the key even after deletion to prevent replay.
            db.execute('UPDATE learned SET locked=1 WHERE id=?',(sid,))
        if args.get('delete') is True:
            if not sid:
                raise ValueError('请指定记忆')
            db.execute('DELETE FROM ai_links WHERE mid=?',(sid,))
            db.execute('DELETE FROM proposals WHERE target=?',(sid,))
            db.execute('DELETE FROM revisions WHERE id=?',(sid,))
            db.execute('DELETE FROM memory_profile WHERE id=?',(sid,))
            db.execute('DELETE FROM memories WHERE id=?',(sid,))
        else:
            title=redact(string(args.get('title',''),220))
            body=redact(string(args.get('body',''),80000))
            if not body:
                raise ValueError('请填写记忆内容')
            project=string(args.get('project',''),4096)
            project=project_path(project) or project
            tid=args.get('thread_id') or (old['thread_id'] if old else None)
            if tid and not db.execute('SELECT 1 FROM threads WHERE id=?',(string(tid),)).fetchone():
                if not old or old['thread_id']!=tid:
                    raise KeyError('来源会话不存在')
            sid = sid or uuid.uuid4().hex
            if old and body!=old['body']:
                learned=db.execute('SELECT * FROM learned WHERE id=?',(sid,)).fetchone()
                if learned:
                    revision=learned['revision']+1
                    now=time.time()
                    db.execute('UPDATE learned SET revision=?,stamp=? WHERE id=?',(revision,now,sid))
                    db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?)',
                               (sid,revision,tid,learned['seq'],now,body))
            db.execute('INSERT OR REPLACE INTO memories VALUES(?,?,?,?,?,?,?)',
                       (sid,title or body.splitlines()[0][:90],body,project,time.time(),flag(args.get('shared',True)),tid))
            if 'layer' in args or 'days' in args:
                memory_layers.update(db,sid,args)
    return {'ok':True,'id':sid}
