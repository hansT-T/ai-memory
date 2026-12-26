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
import ai_jobs
import intelligence
import memory_mcp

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
        self.assertEqual((t['mode'],t['native'],t['model']),('start','','two'))
        self.assertEqual(t['context']['recent'],[['user','第一个要求'],['codex','第一轮'],['user','第二个要求'],['antigravity','第二轮']])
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
        question='可用资料有哪些？'
        self.assertIn('turn',self.send(question=question))
        job=chat.claim()
        self.assertEqual([r['memory'] for r in job['context']['related']],['可用资料'])
        self.assertNotIn('project_memory',job['context'])
        self.finish(job)
        storage.configure({'recall':False})
        self.send(question=question)
        job=chat.claim()
        self.assertEqual(job['mode'],'start')
        self.assertNotIn('related',job['context'])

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


    def test_reopen_history_and_web_index_without_duplicates(self):
        a=dict(op='create',tid=self.tid)
        self.cid=chat.action(a)['chat']
        self.assertEqual(chat.action(a)['chat'],self.cid)
        self.send(question='WinterHarbor 城镇叫什么？',confirm=True)
        self.finish(chat.claim(),'银桦镇')
        tid=chat.detail(self.cid)['indexed']
        self.assertEqual(chat.action(dict(a,tid=tid))['chat'],self.cid)
        self.assertEqual(chat.action(a)['chat'],self.cid)
        branch=chat.action(dict(op='create',parent=self.cid,end=1))['chat']
        self.assertNotEqual(branch,self.cid)
        self.assertFalse(chat.detail(branch)['indexed'])
        self.assertEqual(storage.threads(dict(source='web'))['total'],1)
        self.assertEqual(len(storage.thread(tid)['messages']),2)
        storage.update_thread(dict(id=self.tid,shared=False))
        self.assertFalse(storage.thread(tid)['thread']['shared'])
        with self.assertRaises(ValueError):
            storage.update_thread(dict(id=tid,shared=True))

    def test_web_lookup_consent_and_status(self):
        question='查看 https://github.com/example/test 的默认分支'
        consent=self.send(question=question)
        self.assertEqual(consent['urls'],['https://api.github.com/repos/example/test'])
        self.assertNotIn('query',consent)
        self.assertIsNone(chat.claim())
        self.send(question=question,confirm=True)
        job=chat.claim()
        self.assertEqual(job['question'],question)
        self.assertNotIn('query',job)
        web=dict(searched=False,pages=[dict(url=consent['urls'][0],ok=True)])
        chat.report(dict(turn=job['turn'],lease=job['lease'],answer='main',native=CID,web=web))
        conversation=chat.detail(self.cid)
        self.assertEqual(conversation['turns'][0]['web'],web)
        self.assertEqual([m['text'] for m in storage.thread(conversation['indexed'])['messages']],[question,'main'])
        self.assertRaises(ValueError,self.send,query='token=synthetic_sample',confirm=True)

    def test_web_search_and_recall_and_revocation(self):
        self.send(question='WinterHarbor 想取个地名')
        self.finish(chat.claim(),'银桦镇')
        parent=self.cid
        tid=chat.detail(self.cid)['indexed']
        hit=memory_mcp.call('search_history',dict(project='',source='web',q='银桦镇'))
        self.assertEqual(hit['items'][0]['id'],tid)
        self.cid=chat.action(dict(op='create'))['chat']
        for expected in (True,False):
            self.assertIn('turn',self.send('antigravity','WinterHarbor 地名是什么？'))
            task=chat.claim()
            self.assertEqual('银桦镇' in str(task['context'].get('related',[])),expected)
            self.finish(task,'ok')
            storage.update_thread(dict(id=tid,shared=False))
        self.assertEqual(task['mode'],'start')
        self.assertFalse(memory_mcp.call('search_history',dict(project='',q='银桦镇'))['total'])
        chat.action(dict(op='delete',chat=parent))
        self.assertFalse(storage.threads(dict(q='银桦镇'))['total'])

    def test_web_background_splits_providers(self):
        self.send(question='WinterHarbor')
        self.finish(chat.claim(),'银桦镇')
        self.send('antigravity','SpringLake',confirm=True)
        self.finish(chat.claim(),'夏湖')
        tid=chat.detail(self.cid)['indexed']
        ai_jobs.action(dict(op='queue',ids=[tid]))
        for src,word,other in [('codex','银桦镇','夏湖'),('antigravity','夏湖','银桦镇')]:
            task=ai_jobs.claim()
            self.assertEqual(task['source'],src)
            self.assertIn(word,str(task['packet']))
            self.assertNotIn(other,str(task['packet']))
            ai_jobs.finish(task,dict(items=[],summary=word))
        self.assertIsNone(ai_jobs.claim())
        job=next(j for j in ai_jobs.dashboard()['jobs'] if j['id']==tid)
        self.assertEqual(job['cursor'],4)
        self.assertIn('银桦镇',job['summary'])
        self.assertIn('夏湖',job['summary'])

    def test_no_execution_and_effort_validation(self):
        with self.assertRaises(ValueError):
            self.send(workspace='old-id')
        self.assertRaises(ValueError,chat.action,dict(op='decision'))
        chat.report(dict(source='codex',catalog={'one':'Test'},efforts={'one':['low','ultra']}))
        self.assertRaises(ValueError,self.send,effort='max')
        self.send(effort='ultra')
        task=chat.claim()
        self.assertEqual(task['effort'],'ultra')
        self.finish(task)
        self.assertEqual(chat.detail(self.cid)['turns'][0]['effort'],'ultra')
        variants={'gemini-foo-low':'Foo (Low)','gemini-foo-high':'Foo (High)'}
        levels=runner.effort_options('antigravity',None,variants)
        chat.report(dict(source='antigravity',catalog=variants,efforts=levels))
        self.assertRaises(ValueError,self.send,'antigravity',model='gemini-foo-high',effort='ultra')
        self.send('antigravity',model='gemini-foo-high',effort='low',confirm=True)
        self.assertEqual(chat.claim()['model'],'gemini-foo-low')

    def test_private_and_failed_turns(self):
        self.send(question='PrivateTopic',share=False)
        self.finish(chat.claim())
        self.send(question='failed')
        task=chat.claim()
        chat.report(dict(turn=task['turn'],lease=task['lease'],error='failed'))
        self.assertEqual(storage.threads(dict(source='web'))['total'],1)
        self.assertEqual(storage.threads(dict(source='web'),True)['total'],0)
        self.assertEqual(len(storage.thread(chat.detail(self.cid)['indexed'])['messages']),2)
        self.assertFalse(intelligence.recall('PrivateTopic','','codex'))

    def test_private_stays_private_on_continue_and_branch(self):
        self.send(share=False)
        self.finish(chat.claim())
        self.send(question='续聊')
        self.finish(chat.claim())
        self.assertFalse(chat.detail(self.cid)['shared'])
        self.cid=chat.action(dict(op='create',parent=self.cid,end=1))['chat']
        self.send(question='分支')
        self.finish(chat.claim())
        self.assertFalse(chat.detail(self.cid)['shared'])
        self.assertFalse(storage.threads(dict(source='web'),True)['total'])

    def test_preserve_turn_whitespace(self):
        question='\n    print("OK")  \n'
        answer='    OK\n'
        self.send(question=question)
        job=chat.claim()
        self.assertEqual(job['question'],question)
        self.finish(job,answer)
        chat_info=chat.detail(self.cid)
        self.assertEqual(chat_info['turns'][0]['answer'],answer)
        self.assertEqual(chat_info['title'],'print("OK")')

    def test_plain_chat_composer(self):
        folder=Path(__file__).resolve().parents[1]/'static'
        html=(folder/'chat.html').read_text(encoding='utf8')
        js=(folder/'chat.js').read_text(encoding='utf8')
        for key in ('online','terms','share','notes'):
            self.assertNotIn('id="'+key+'"',html)
            self.assertNotIn("$('"+key+"')",js)
        self.assertNotIn('args.query',js)
        self.assertNotIn('联网搜索',js)

    def test_pending_decision_and_long_term(self):
        self.send(question='数据库默认使用 SQLite。')
        self.finish(chat.claim())
        self.assertIn('SQLite',str(intelligence.recall('数据库','','antigravity')))
        intelligence.maintain()
        self.assertIn('SQLite',str(storage.memories({},True)))
        self.assertIn('SQLite',str(intelligence.recall('数据库','','codex')))

    def test_legacy_private_migration_and_native_exclusion(self):
        self.send(question='Legacy example')
        self.finish(chat.claim())
        with storage.connect() as db:
            db.execute("DELETE FROM meta WHERE key='web_index_v1'")
            db.execute("DELETE FROM prefs WHERE id IN (SELECT id FROM threads WHERE source='web')")
            db.execute("DELETE FROM threads WHERE source='web'")
            db.execute("DELETE FROM ai_scope")
        storage.init()
        storage.init()
        self.assertEqual(storage.threads(dict(source='web'))['total'],1)
        self.assertEqual(storage.threads(dict(source='web'),True)['total'],0)
        def sample(home):
            yield dict(id=AID,version='1',project='/test',load=lambda:[
                dict(role='user',ts=123,text='should not be imported')])
        with storage.connect() as db:
            chat.exclude(db,'antigravity',AID)
        storage.sync(providers={'antigravity':sample})
        self.assertFalse(storage.threads(dict(source='antigravity'))['total'])


class Transports(unittest.TestCase):
    def test_model_visibility(self):
        raw=json.dumps(dict(models=[dict(slug='x',visibility='list'),dict(slug='h',visibility='hide')]))
        self.assertEqual(runner.parse_models('codex',raw),{'x':'x'})
        self.assertEqual(runner.parse_models('antigravity',b'gemini-demo\tDemo\n--flag\tInvalid\n'),
                         {'gemini-demo':'Demo'})

    def transport(self,source,events):
        commands=[]
        packets=[]
        rules=[]
        @contextlib.contextmanager
        def channel(cmd,cwd,active):
            if source=='antigravity':
                rules.append((Path(cwd)/'AGENTS.md').read_text(encoding='utf8'))
            commands.extend(cmd)
            yield lambda p,*args:packets.append(p),iter(events)
        job=dict(source=source,mode='resume',native=CID,question='QUESTION',model='one',effort='high',
                 context=dict(recent=[['user','OLD QUESTION']],related=[dict(memory='Example memory')]))
        updates=[]
        with patch.object(runner,'channel',channel),patch.object(model_runner,'logged_in',return_value=['CLI']):
            result=runner.run(job,updates.append,lambda:True)
        self.assertEqual(result,dict(native=CID,answer='abc'))
        self.assertIn('a',updates)
        self.assertNotIn('QUESTION',str(commands))
        self.assertNotIn('Example memory',str(commands))
        context=rules[0] if rules else packets[-2]['params']['developerInstructions']
        self.assertIn('OLD QUESTION',context)
        self.assertIn('Example memory',context)
        if source=='codex':
            self.assertEqual(packets[-1]['params']['input'][0]['text'],'QUESTION')
            self.assertEqual(packets[-1]['params']['effort'],'high')
        else:
            self.assertEqual(packets[-1]['message']['content'],'QUESTION')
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
        self.assertIn('web_search="live"',cmd)
        for name in ('shell_tool','unified_exec','computer_use','code_mode_host','hooks'):
            self.assertEqual(cmd[cmd.index(name)-1],'--disable')
        self.assertEqual(packets[-2]['method'],'thread/resume')
        self.assertFalse(packets[-2]['params']['config']['mcp_servers']['test']['enabled'])
        self.assertEqual(packets[-1]['params']['sandboxPolicy']['type'],'readOnly')

    def test_agy_stream(self):
        events=[dict(event='init',conversation_id=CID),
                dict(event='step_update',step_update=dict(step_type='agent_response',text_delta='a')),
                dict(event='result',result=dict(status='SUCCESS',response='abc'))]
        cmd,_=self.transport('antigravity',events)
        self.assertIn('--sandbox',cmd)
        denied=json.loads(cmd[cmd.index('--settings')+1])['permissions']['deny']
        for name in ('command','read_file','write_file','mcp','read_url','execute_url','download_url'):
            self.assertIn(name+'(*)',denied)
        self.assertIn('--conversation',cmd)
        self.assertIn(CID,cmd)
