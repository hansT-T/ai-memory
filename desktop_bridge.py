"""Local mailbox between the host worker, Antigravity Sidecar and desktop hooks."""
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid

from runtime_paths import data_dir
from other_sources import _messages
from model_runner import RunnerError

ROOT=data_dir()/'desktop'
BRAIN=Path.home()/'.gemini/antigravity/brain'
ID=re.compile(r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}')
OFFLINE='请打开 Antigravity 桌面版，在 Automations 中启用 ai-memory，再刷新模型'
FAILED='桌面 AgentAPI 未确认投递，请先在客户端核对对话，避免重复发送'
SCHEMA="""
CREATE TABLE IF NOT EXISTS pulse(id INTEGER PRIMARY KEY, stamp REAL);
CREATE TABLE IF NOT EXISTS requests(
 token TEXT PRIMARY KEY, state TEXT, native TEXT, model TEXT, question TEXT, context TEXT,
 created REAL, expires REAL, injected INTEGER DEFAULT 0, stopped INTEGER DEFAULT 0,
 actual TEXT DEFAULT '', error TEXT DEFAULT '');
"""

@contextlib.contextmanager
def mailbox(create=False):
    if create:
        ROOT.mkdir(parents=True,mode=0o700,exist_ok=True)
    with contextlib.closing(sqlite3.connect(str(ROOT/'bridge.sqlite'),timeout=1)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA secure_delete=ON')
        if create:
            db.executescript(SCHEMA)
        with db:
            yield db


def online():
    if not (ROOT/'bridge.sqlite').is_file():
        return False
    with mailbox() as db:
        return bool(db.execute('SELECT 1 FROM pulse WHERE stamp>?',(time.time()-12,)).fetchone())


def valid_model(model):
    return model in ('pro','flash','flash_lite') or bool(re.fullmatch(r'gemini-[A-Za-z0-9_.-]{1,100}',model))


def invoke(api,row):
    native=row['native']
    model=row['model']
    if not valid_model(model) or native and not ID.fullmatch(native):
        raise ValueError()
    if native:
        cmd=[api,'send-message','--as-user','--model='+model,'--',native,row['question']]
    else:
        cmd=[api,'new-conversation','--model='+model,'--',row['question']]
    proc=subprocess.run(cmd,stdin=subprocess.DEVNULL,capture_output=True,timeout=24)
    if proc.returncode:
        raise ValueError()
    if native:
        return native
    ids=set(ID.findall(proc.stdout.decode('utf-8','replace')))
    if len(ids)!=1:
        raise ValueError()
    return ids.pop()


def dispatch(api):
    with mailbox() as db:
        now=time.time()
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM requests WHERE expires<?",(now,))
        row=db.execute("SELECT * FROM requests WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
        if not row:
            return
        db.execute("UPDATE requests SET state='sending' WHERE token=?",(row['token'],))
    try:
        native=invoke(api,row)
    except (OSError,ValueError,subprocess.SubprocessError):
        with mailbox() as db:
            db.execute("UPDATE requests SET error=? WHERE token=?",(FAILED,row['token']))
        return
    with mailbox() as db:
        db.execute("UPDATE requests SET native=?,state='sent' WHERE token=?",(native,row['token']))


def serve():
    # Antigravity supplies the AgentAPI environment to this process only.
    api=shutil.which('agentapi')
    if not api:
        raise RuntimeError('AgentAPI unavailable')
    with mailbox(True):
        pass
    version=Path(__file__).stat().st_mtime_ns
    last=0
    while True:
        if time.monotonic()-last>2:
            if Path(__file__).stat().st_mtime_ns!=version:
                # Let Antigravity's restart policy load the upgraded bridge.
                return
            with mailbox() as db:
                db.execute('INSERT OR REPLACE INTO pulse VALUES(1,?)',(time.time(),))
            last=time.monotonic()
        dispatch(api)
        time.sleep(.3)


def hook(event):
    native=event.get('conversationId','')
    phase=event.get('hookEventName')
    if (phase not in ('PreInvocation','Stop') or not ID.fullmatch(native)
            or event.get('rootConversationId') not in (None,'',native)
            or not (ROOT/'bridge.sqlite').is_file()):
        return {}
    # The first hook may race AgentAPI's new-conversation response. Match only
    # the returned native ID and this exact user input, never the latest chat.
    question=(event.get('lastUserInput') or '').strip()
    for _ in range(30):
        with mailbox() as db:
            row=db.execute("""SELECT * FROM requests WHERE native=? AND expires>? AND
                           state IN ('sending','sent')""",(native,time.time())).fetchone()
            if row:
                if question!=row['question'].strip():
                    return {}
                if phase=='Stop':
                    db.execute('UPDATE requests SET stopped=1 WHERE token=?',(row['token'],))
                    return {}
                if not db.execute('UPDATE requests SET injected=1,actual=? WHERE token=? AND injected=0',
                                  (event.get('modelName',''),row['token'])).rowcount:
                    return {}
                if row['context']:
                    return dict(injectSteps=[dict(systemMessage=dict(systemMessage=row['context'],
                                                             metadata=dict(source='ai-memory')))])
                return {}
            if not db.execute("SELECT 1 FROM requests WHERE native='' AND state='sending' AND expires>?",
                              (time.time(),)).fetchone():
                return {}
        time.sleep(.05)
    return {}


def transcript(native):
    if not ID.fullmatch(native):
        raise ValueError()
    folder=BRAIN/native/'.system_generated/logs'
    for name in ('transcript_full.jsonl','transcript.jsonl'):
        path=folder/name
        if path.is_file():
            return list(_messages(path,0))
    return []


def request(job,context,emit,active):
    if not online():
        raise RunnerError(OFFLINE)
    native=job['native'] if job['mode']=='resume' else ''
    old=len(transcript(native)) if native else 0
    token=uuid.uuid4().hex
    now=time.time()
    with mailbox() as db:
        db.execute("""INSERT INTO requests(token,state,native,model,question,context,created,expires)
                      VALUES(?,'queued',?,?,?,?,?,?)""",
                   (token,native,job['model'],job['question'],context,now,now+15))
    try:
        return receive(job,token,old,emit,active)
    finally:
        with mailbox() as db:
            db.execute('DELETE FROM requests WHERE token=?',(token,))


def receive(job,token,old,emit,active):
    registered=False
    waiting=False
    deadline=time.monotonic()+900
    last=''
    while active() and time.monotonic()<deadline:
        time.sleep(.4)
        with mailbox() as db:
            row=db.execute('SELECT * FROM requests WHERE token=?',(token,)).fetchone()
            if not row or row['error']:
                raise RunnerError(FAILED)
            db.execute('UPDATE requests SET expires=? WHERE token=?',(time.time()+15,token))
        if row['state']!='sent':
            if time.time()-row['created']>30:
                raise RunnerError(FAILED)
            continue
        native=row['native']
        if not registered:
            if job.get('register'):
                job['register'](native)
            registered=True
        if not online():
            raise RunnerError('Antigravity 桌面版已断开，请在客户端核对进度')
        elapsed=time.time()-row['created']
        if elapsed>45 and not row['injected']:
            raise RunnerError('未收到 Antigravity 桌面钩子确认，请检查原生对话和 ai-memory-desktop 配置')
        if elapsed>20 and not waiting and job.get('notice'):
            waiting=True
            job['notice']('等待 Antigravity 回复，如需审批或补充信息，请在桌面客户端处理。')
        messages=transcript(native)[old:]
        if not messages:
            continue
        if (messages[0]['role']!='user' or messages[0]['text']!=job['question'].strip()
                or any(m['role']=='user' for m in messages[1:])):
            raise RunnerError('桌面会话出现其他消息，请回到客户端核对')
        if len(messages)>1:
            text=messages[-1]['text']
            if last!=text:
                emit(text)
                last=text
            if row['stopped'] and row['injected']:
                if row['actual'] and row['actual'].startswith('gemini-'):
                    job['actual']=row['actual']
                return native,text
    raise RunnerError('已停止等待，桌面任务可能仍在执行，请在客户端查看')


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['serve']:
        serve()
    elif sys.argv[1:]==['hook']:
        try:
            result=hook(json.loads(sys.stdin.buffer.read(2**20)))
        except Exception:
            result={}
        print(json.dumps(result))
