"""Exercise a real HTTP process or the published container with synthetic data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

client=build_opener(ProxyHandler({}))
port=17863 if '--docker' in sys.argv else 18793
url='http://127.0.0.1:%s/api/' % port


def get(path,body=None):
    req=Request(url+path)
    if body is not None:
        req.add_header('X-Requested-With','local-memory')
        req.add_header('Content-Type','application/json')
        req.data=json.dumps(body).encode()
    with client.open(req,timeout=4) as res:
        return json.load(res)


def fixture(home):
    logs=home/'.gemini/antigravity/brain/test/.system_generated/logs'
    logs.mkdir(parents=True,exist_ok=True)
    (logs/'transcript.jsonl').write_text(json.dumps(dict(type='USER_INPUT',content='OrionQueue smoke test'))+'\n',encoding='utf-8')
    source=home/'.codex/sessions'
    source.mkdir(parents=True,exist_ok=True)
    items=[dict(type='session_meta',payload=dict(id='codex-smoke',cwd='C:/dev/test')),
           dict(type='event_msg',payload=dict(type='user_message',message='数据库改用 PostgreSQL'))]
    (source/'sample.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in items),encoding='utf-8')


def docker_project():
    # Exercise the actual host-worker bridge without a CLI login or project mount.
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()/'demo'
        root.mkdir()
        env=dict(os.environ,SHIYI_HOME=str(root.parent/'state'))
        subprocess.run(['git','init','-q'],cwd=root,check=True)
        (root/'host-only.txt').write_text('demo')
        def worker():
            subprocess.run([sys.executable,'-B','host_worker.py','--once'],env=env,check=True)
        subprocess.run([sys.executable,'-B','workspace.py','add',str(root)],env=env,check=True)
        worker()
        projects=get('chat')['workspaces']
        assert list(projects.values())==[str(root)]
        token=get('chat',dict(op='diff',workspace=next(iter(projects))))['diff']
        worker()
        result=get('chat',dict(op='read_diff',diff=token))
        assert result['status']=='done' and 'host-only.txt' in result['text'],result
        subprocess.run([sys.executable,'-B','workspace.py','remove',str(root)],env=env,check=True)
        worker()
        assert not get('chat')['workspaces']


def verify():
    for _ in range(80):
        try:
            data=get('status')
            if data['synced_at'] and not data['syncing']:
                break
        except OSError:
            pass
        time.sleep(.25)
    else:
        raise AssertionError('service did not finish initial sync')
    assert not data['errors'] and data['count']==2, data
    assert data['automatic']==1,data
    assert get('threads?q=OrionQueue')['total']==1
    assert get('threads?q=PostgreSQL')['items'][0]['project']==r'c:\dev\test'
    for asset in ('ai','ai.js','ai.css','chat','chat.js','chat.css','markdown.js'):
        with client.open(url[:-4]+asset,timeout=4) as res:
            assert res.status==200 and res.read()
    panel=get('ai')
    cid=get('chat',dict(op='create',tid=panel['jobs'][0]['id']))['chat']
    assert get('chat?id='+cid)['seed']['source']==panel['jobs'][0]['source']
    assert get('chat')['items'][0]['id']==cid
    get('chat',dict(op='delete',chat=cid))
    assert not get('chat')['items']
    assert not panel['settings']['auto'] and panel['used']==0 and len(panel['jobs'])==2
    assert panel['external']==('--docker' in sys.argv)
    get('ai',dict(op='settings',values=dict(paused=True)))
    tid=panel['jobs'][0]['id']
    get('ai',dict(op='queue',ids=[tid]))
    assert any(j['id']==tid and j['status']=='queued' for j in get('ai')['jobs'])
    get('ai',dict(op='cancel',id=tid))
    assert get('ai')['used']==0
    if '--docker' in sys.argv:
        docker_project()
    try:
        client.open(Request(url+'status',headers={'Origin':'https://untrusted.invalid'}))
        raise AssertionError('foreign origin accepted')
    except HTTPError as err:
        assert err.code==403
    print('HTTP, SQLite, history import, memory, AI queue and origin checks passed')


if __name__=='__main__':
    if '--prepare' in sys.argv:
        fixture(Path('imports'))
    elif '--docker' in sys.argv:
        verify()
        if '--persisted' in sys.argv:
            assert get('memories?q=PersistentProbe')['total']==1
        else:
            get('memory',dict(title='PersistentProbe',body='saved in volume',project=''))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)/'history home'
            fixture(home)
            proc=subprocess.Popen([sys.executable,'-B','main.py','--port',str(port),
                '--data-dir',str(Path(tmp)/'database'),'--history-home',str(home)])
            try:
                verify()
            finally:
                proc.terminate()
                proc.wait(timeout=8)
