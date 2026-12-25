"""Exercise installed hook entry points on isolated synthetic history only."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from unittest.mock import patch

import storage
from install import APP,AGY,CODEX,PY,command_line


def main():
    codex=json.loads((CODEX.parent/'hooks.json').read_text(encoding='utf-8'))
    agy=json.loads((AGY.parent/'hooks.json').read_text(encoding='utf-8'))
    cmds=[h['command'] for g in codex['hooks']['UserPromptSubmit'] for h in g['hooks'] if 'command' in h]
    commands={'codex':cmds,'antigravity':[agy['shiyi-recall']['PreInvocation'][0]['command']]}
    with tempfile.TemporaryDirectory() as folder,patch.multiple(storage,BASE=Path(folder),DB=Path(folder)/'library.sqlite3'):
        env=dict(os.environ,SHIYI_HOME=folder)
        storage.init()
        def sample(source,n):
            def items(home):
                for index in range(10):
                    key=source+'_'+str(index)
                    value='OrionQueue' if index==0 else 'ExampleTask'+str(index)
                    yield dict(id=key,version='1',project='/test',load=lambda key=key,value=value:[
                        dict(role='user',ts=n,text=value+' 使用哪种队列清理方式？'),
                        dict(role='assistant',ts=n+1,text='测试消息来自 '+key)])
            return items
        storage.sync(providers={'codex':sample('codex',10),'antigravity':sample('antigravity',20)})
        code="""import os,sys
sys.path.insert(0,sys.argv[1])
import intelligence,storage
assert storage.BASE==storage.Path(os.environ['SHIYI_HOME'])
intelligence.maintain()
print(storage.stats()['vectors'])"""
        count=subprocess.check_output([PY,'-E','-s','-B','-c',code,str(APP)],text=True,env=env)
        if not int(count):
            print('No local Chinese sentence vectors available, testing keyword fallback.')
        for source,other in [('codex','antigravity'),('antigravity','codex')]:
            cmd=[PY,'-E','-s','-B',str(APP/'recall_hook.py'),source]
            assert commands[source].count(command_line(cmd))==1
            query='如何优化 OrionQueue 的延迟？'
            event=(dict(hook_event_name='UserPromptSubmit',prompt=query,cwd='/test',session_id=source+'_0')
                   if source=='codex' else dict(hookEventName='PreInvocation',lastUserInput=query,
                         workspacePaths=['/test'],conversationId=source+'_0',invocationNum=0))
            def send():
                return json.loads(subprocess.check_output(cmd,env=env,input=json.dumps(event),encoding="utf-8",timeout=4))
            start=time.monotonic()
            reply=send()
            assert other+'_0' in str(reply) and source+'_0' not in str(reply)
            print(source,'received',other,'in',round(time.monotonic()-start,3),'s')
            if source=='antigravity':
                assert not send()
            storage.update_thread(dict(id=storage.identity(other,other+'_0'),shared=False))
            assert not send()
            storage.update_thread(dict(id=storage.identity(other,other+'_0'),shared=True))

if __name__=='__main__':
    main()
