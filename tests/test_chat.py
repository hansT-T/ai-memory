"""Isolated web-chat tests. Never contact a vendor or read an actual transcript."""
import contextlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import chat_runner as runner
import chat_store as chat
import chat_worker as worker
import model_runner
import storage

CID='917bd111-2e6c-46e6-9000-ee3fde5c0796'
AID='564efa16-220a-4e66-bc63-c77188cdd124'


class Chats(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        store=patch.multiple(storage,BASE=base,DB=base/'local.sqlite')
        store.start()
        self.addCleanup(store.stop)
        storage.init()
        def sample(home):
            yield dict(id=CID,version='1',project='/project',load=lambda:[
                dict(role='user',ts=123,text='项目代号为白桦'),
                dict(role='assistant',ts=124,text='继续规划')])
        storage.sync(providers={'codex':sample})
        self.tid=storage.identity('codex',CID)
        self.cid=chat.action(dict(op='create'))['chat']
        chat.action(dict(op='models'))
        for _ in range(2):
            item=chat.claim()
            chat.report(dict(source=item['source'],catalog={'one':'Test','two':'Other'}))
        self.assertIsNone(chat.claim())

    def send(self,source='codex',question='开始',**kwargs):
        a=dict(op='send',chat=self.cid,after=len(chat.detail(self.cid)['turns']),
               source=source,model='one',question=question)
        return chat.action(dict(a,**kwargs))

    def finish(self,item,answer='完成'):
        return chat.report(dict(turn=item['turn'],lease=item['lease'],answer=answer,
                                native=CID if item['source']=='codex' else AID))

    def test_handoff_and_model_change(self):
        self.send(question='第一个要求')
        t=chat.claim()
        self.assertEqual(t['mode'],'start')
        self.finish(t,'第一轮')
        self.assertTrue(self.send('antigravity')['cross'])
        self.assertIsNone(chat.claim())
        self.send('antigravity','第二个要求',confirm=True)
        t=chat.claim()
        self.assertEqual(t['context']['recent'],[['user','第一个要求'],['codex','第一轮']])
        self.assertEqual(t['native'],'')
        self.finish(t,'第二轮')
        self.assertTrue(self.send()['cross'])
        self.send(model='two',confirm=True)
        t=chat.claim()
        self.assertEqual((t['mode'],t['native'],t['model']),('resume',CID,'two'))
        self.assertEqual(t['context']['recent'],[['user','第二个要求'],['antigravity','第二轮']])
        self.finish(t)
        self.send()
        self.assertEqual(chat.claim()['context'],{})
        self.assertNotIn(CID,str(chat.detail(self.cid)))
        self.assertEqual(chat.overview('第二轮')['items'][0]['id'],self.cid)

    def test_original_stays_intact_and_fork_requires_explicit_choice(self):
        before=storage.thread(self.tid)
        self.cid=chat.action(dict(op='create',tid=self.tid))['chat']
        self.assertTrue(chat.detail(self.cid)['seed']['canFork'])
        self.assertTrue(self.send(fork=True)['confirm'])
        self.assertFalse(chat.claim())
        self.send(fork=True,confirm=True)
        t=chat.claim()
        self.assertEqual((t['mode'],t['native']),('fork',CID))
        self.assertNotIn('白桦',str(t['context']))
        self.finish(t)
        self.assertEqual(before,storage.thread(self.tid))
        self.assertFalse(chat.detail(self.cid)['seed']['canFork'])
        self.assertRaises(ValueError,self.send,fork=True,confirm=True)

    def test_history_copy_summary_and_revocation(self):
        with storage.connect() as db:
            db.execute("UPDATE ai_scope SET summary='摘要样例'")
        self.cid=chat.action(dict(op='create',tid=self.tid))['chat']
        self.assertTrue(self.send('antigravity')['history'])
        self.send('antigravity',confirm=True)
        job=chat.claim()
        self.assertIn('白桦',str(job['context']))
        self.assertEqual(job['context']['summary'],'摘要样例')
        self.assertEqual(job['native'],'')
        storage.update_thread(dict(id=self.tid,shared=False))
        self.assertFalse(self.finish(job))
        self.assertTrue(chat.detail(self.cid)['blocked'])
        self.assertRaises(ValueError,self.send)
        self.assertRaises(ValueError,chat.action,dict(op='create',tid=self.tid))
        storage.update_thread(dict(id=self.tid,shared=True))
        self.assertTrue(self.send('antigravity')['confirm'])

    def test_no_hidden_or_other_project_notes(self):
        self.cid=chat.action(dict(op='create',project='/project'))['chat']
        for text,project,share in [('可用资料','/project',True),('私人资料','/project',False),
                                    ('另一个项目','/other',True),('password=synthetic','/project',True)]:
            storage.edit_memory(dict(project=project,body=text,shared=share))
        self.assertTrue(self.send(notes=True)['notes'])
        self.send(notes=True,confirm=True)
        job=chat.claim()
        self.assertEqual(job['context']['project_memory'],[['可用资料','可用资料']])
        self.finish(job)
        self.send(notes=False)
        job=chat.claim()
        self.assertEqual(job['mode'],'start')
        self.assertNotIn('可用资料',str(job))

    def test_new_branch_retains_only_requested_prefix(self):
        self.send(question='before')
        self.finish(chat.claim(),'first')
        self.send(question='after')
        self.finish(chat.claim(),'second')
        parent=self.cid
        self.cid=chat.action(dict(op='create',parent=parent,end=1))['chat']
        self.send()
        job=chat.claim()
        self.assertIn('first',str(job))
        self.assertNotIn('second',str(job))
        self.assertEqual(job['mode'],'start')
        self.assertEqual(len(chat.detail(parent)['turns']),2)
        chat.action(dict(op='delete',chat=parent))
        self.assertEqual(chat.detail(self.cid)['parent'],'')
        self.assertRaises(ValueError,chat.detail,parent)

    def test_cancel_stale_worker_and_concurrent_submission(self):
        turn=self.send(question='只在未完成消息中出现')['turn']
        self.assertRaises(ValueError,self.send)
        task=chat.claim()
        self.assertTrue(chat.report(dict(turn=turn,lease=task['lease'],answer='partial')))
        self.assertEqual(chat.progress(turn)['answer'],'partial')
        chat.action(dict(op='stop',turn=turn))
        self.assertFalse(self.finish(task))
        self.assertEqual(chat.progress(turn)['status'],'stopped')
        self.assertRaises(ValueError,self.send,after=0)
        self.send()
        self.assertEqual(chat.claim()['context'],{})

    def test_failure_does_not_expose_error_or_replay(self):
        key=self.send()['turn']
        with patch('chat_runner.run',side_effect=RuntimeError('private mock data')):
            worker.cycle(worker.local)
        p=chat.progress(key)
        self.assertEqual(p['status'],'failed')
        self.assertNotIn('private',p['error'])
        self.assertFalse(chat.claim())

    def test_transport_ids_and_model_allowlist(self):
        for value in ('--mode','not-listed','x y','../abc'):
            self.assertRaises(ValueError,self.send,model=value)
        self.assertRaises(ValueError,self.send,source='unknown')
        self.assertRaises(runner.RunnerError,runner.run,
            dict(source='antigravity',model='one',mode='resume',native='--last'),None,None)

    def test_compaction_and_masking(self):
        context=chat.compact(('user','决定保留选项'+str(i)+'x'*5000) for i in range(80))
        self.assertLessEqual(sum(len(x[1]) for x in context['recent']),16000)
        self.assertEqual(len(context['earlier']),12)
        self.send(question='token=synthetic_password')
        self.assertNotIn('synthetic_password',chat.claim()['question'])

    def test_chat_transcripts_do_not_loop_back_into_learning(self):
        def sample(home):
            yield dict(id='hidden',version='1',project='/project',load=lambda:[
                dict(role='user',ts=123,text=model_runner.CHAT_MARKER+'\nquestion')])
        storage.sync(providers={'antigravity':sample})
        self.assertEqual(storage.threads({'source':'antigravity'})['total'],0)


class Transports(unittest.TestCase):
    def test_model_visibility(self):
        raw=json.dumps(dict(models=[dict(slug='x',visibility='list'),dict(slug='h',visibility='hide')]))
        self.assertEqual(runner.parse_models('codex',raw),{'x':'x'})
        self.assertEqual(runner.parse_models('antigravity',b'gemini-demo\tDemo\n--flag\tInvalid\n'),
                         {'gemini-demo':'Demo'})

    def transport(self,source,events):
        commands=[]
        packets=[]
        @contextlib.contextmanager
        def channel(cmd,cwd,active):
            commands.extend(cmd)
            yield lambda p,*args:packets.append(p),iter(events)
        job=dict(source=source,mode='resume',native=CID,question='QUESTION',model='one',context={})
        updates=[]
        with patch.object(runner,'channel',channel),patch.object(model_runner,'logged_in',return_value=['CLI']):
            result=runner.run(job,updates.append,lambda:True)
        self.assertEqual(result,dict(native=CID,answer='abc'))
        self.assertIn('a',updates)
        self.assertNotIn('QUESTION',str(commands))
        self.assertIn('QUESTION',str(packets))
        return commands,packets

    def test_codex_stream_and_sandbox(self):
        events=[dict(id=1,result={}),dict(id=2,result={'config':{'mcp_servers':{'test':{}}}}),
                dict(id=3,result=dict(thread=dict(id=CID),sandbox={'type':'readOnly'},modelProvider='openai',model='one')),
                dict(id=4,result={}),
                dict(method='item/agentMessage/delta',params=dict(threadId=CID,delta='a')),
                dict(method='item/agentMessage/delta',params=dict(threadId=CID,delta='bc')),
                dict(method='turn/completed',params=dict(threadId=CID,turn={'status':'completed'}))]
        cmd,packets=self.transport('codex',events)
        self.assertIn('chatgpt',cmd)
        self.assertEqual(packets[-2]['method'],'thread/resume')
        self.assertFalse(packets[-2]['params']['config']['mcp_servers']['test']['enabled'])
        self.assertEqual(packets[-1]['params']['sandboxPolicy']['type'],'readOnly')

    def test_agy_stream(self):
        events=[dict(event='init',conversation_id=CID),
                dict(event='step_update',step_update=dict(step_type='agent_response',text_delta='a')),
                dict(event='result',result=dict(status='SUCCESS',response='abc'))]
        cmd,_=self.transport('antigravity',events)
        self.assertIn('--sandbox',cmd)
        self.assertIn('--conversation',cmd)
        self.assertIn(CID,cmd)
