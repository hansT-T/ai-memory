"""Read-only checks of both installed MCP transports. Prints counts, never messages."""
import json
from pathlib import Path
import subprocess
import shutil
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError

from install import AGY, URL, ARGS, PY, CODEX, config_changes

def check(config,source):
    assert config['command']==PY and config['args']==ARGS and not config.get('disabled')
    proc=subprocess.Popen([PY,*ARGS],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf-8')
    def rpc(method,params,req_id=1):
        message={'jsonrpc':'2.0','method':method,'params':params}
        if req_id is not None:
            message['id']=req_id
        proc.stdin.write(json.dumps(message)+'\n')
        proc.stdin.flush()
        if req_id is not None:
            data=json.loads(proc.stdout.readline())
            assert data['id']==req_id and 'result' in data
            return data['result']
    def call(name,**args):
        content=rpc('tools/call',{'name':name,'arguments':args})
        assert not content['isError'],name
        return json.loads(content['content'][0]['text'])
    try:
        hello=rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='check',version='1')))
        assert 'tools' in hello['capabilities']
        rpc('notifications/initialized',{},None)
        listed=rpc('tools/list',{})['tools']
        assert len(listed)==13
        projects=call('list_projects')['projects']
        rows=call('search_history',source=source,project='*',limit=1)
        if not rows['total']:
            print('MCP ok: 13 tools,',source,'no shared history yet, skipping conversation check')
            return
        assert projects
        r=rows['items'][0]
        assert r['source']==source
        result=call('read_conversation',project=r['project'],id=r['id'],limit=1)
        assert result['messages'] and result['messages'][0]['role']=='user'
        assert 'total' in call('search_memory',project=r['project'])
        assert 'summaries' in call('get_project_context',project=r['project'])
        assert 'memories' in call('list_pending_tasks',project=r['project'])
        assert 'items' in call('recall_context',project=r['project'],q='本地记忆检索')
        print('MCP ok: 13 tools,',source,'shared threads',rows['total'])
    finally:
        proc.stdin.close()
        proc.wait(timeout=5)
        proc.stdout.close()

def main():
    if shutil.which('codex'):
        codex=json.loads(subprocess.check_output(['codex','mcp','get','shiyi','--json']))
        assert codex['enabled']
        check(codex['transport'],'antigravity')
    else:
        assert CODEX.exists() and not any(path==CODEX for path,_,_ in config_changes())
        print('Codex CLI unavailable. Checking the installed config and stdio script only.')
        check(dict(command=PY,args=ARGS),'antigravity')
    check(json.loads(AGY.read_text(encoding='utf-8'))['mcpServers']['shiyi'],'codex')
    client=build_opener(ProxyHandler({}))
    with client.open(URL+'/api/status',timeout=4) as res:
        data=json.load(res)
        assert not data['errors']
        print('Web ok:',data['count'],'threads')
    for req in (Request(URL+'/api/status',headers={'Origin':'https://untrusted.invalid'}),
                Request(URL+'/api/status',headers={'Host':'untrusted.invalid'}),
                Request(URL+'/api/sync',data=b'{}',headers={'Content-Type':'application/json'})):
        try:
            client.open(req,timeout=4)
            raise AssertionError('request not rejected')
        except HTTPError as exc:
            assert exc.code==403
    print('Origin, Host and POST checks ok')

if __name__=='__main__':
    main()
