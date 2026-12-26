"""Isolated web-chat tests. Never contact a vendor or read an actual transcript."""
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
        self.assertEqual((t['mode'],t['native'],t['model']),('resume',CID,'two'))
        self.assertEqual(t['context']['recent'],[['user','第二个要求'],['antigravity','第二轮']])
        self.assertEqual(t['copy_context']['recent'],[['user','第一个要求'],['codex','第一轮'],
                                                       ['user','第二个要求'],['antigravity','第二轮']])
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

    def test_links_pass_through_without_host_fetch(self):
        question='查看 https://github.com/example/test 的默认分支'
        self.assertIn('turn',self.send(question=question))
        job=chat.claim()
        self.assertEqual(job['question'],question)
        self.assertNotIn('query',job)
        web=dict(searched=True)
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
        ai_jobs.action(dict(op='settings',values=dict(organizer='original')))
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
        levels=runner.desktop_levels(variants)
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


    def test_history_resumes_original_only_after_user_choice(self):
        self.cid=chat.action(dict(op='create',tid=self.tid))['chat']
        self.assertTrue(self.send()['direct'])
        self.send(confirm=True)
        t=chat.claim()
        self.assertEqual((t['mode'],t['native'],t['project']),('resume',CID,'/project'))
        self.finish(t)
        with storage.connect() as db:
            self.assertFalse(db.execute("SELECT 1 FROM web_exclusions WHERE tid=?",(self.tid,)).fetchone())

    def test_legacy_session_is_not_reused(self):
        self.send()
        self.finish(chat.claim(),'saved')
        with storage.connect() as db:
            db.execute("UPDATE web_sessions SET notes_hash='v4'")
        self.send()
        t=chat.claim()
        self.assertEqual(t['mode'],'start')
        self.assertIn('saved',str(t['context']))

    def test_default_effort_keeps_native_thread(self):
        chat.report(dict(source='codex',catalog={'one':'Test'},efforts={'one':['low']}))
        self.send(effort='low')
        self.finish(chat.claim())
        for _ in range(2):
            self.send(effort='')
            t=chat.claim()
            self.assertEqual((t['mode'],t['native'],t['effort']),('resume',CID,''))
            self.finish(t)

    def test_cancel_removes_expired_client_command(self):
        key=self.send()['turn']
        t=chat.claim()
        chat.report(dict(turn=key,lease=t['lease'],notice='pending'))
        chat.action(dict(op='stop',turn=key))
        self.assertFalse(chat.progress(key)['error'])
        self.assertFalse(self.finish(t))

    def test_client_notice_is_transient(self):
        key=self.send()['turn']
        t=chat.claim()
        self.assertTrue(chat.report(dict(turn=key,lease=t['lease'],notice='pending')))
        self.assertTrue(chat.report(dict(turn=key,lease=t['lease'])))
        self.assertEqual(chat.progress(key)['error'],'pending')
        self.finish(t)
        self.assertFalse(chat.progress(key)['error'])

    def test_busy_writer_preserves_binding_until_explicit_copy(self):
        self.cid=chat.action(dict(op='create',tid=self.tid))['chat']
        self.send(confirm=True)
        for i in range(3):
            t=chat.claim()
            self.assertEqual((t['mode'],t['native']),('resume',CID))
            if i==1:
                self.finish(t)
            else:
                chat.report(dict(turn=t['turn'],lease=t['lease'],error=runner.BUSY))
            self.send(confirm=True,fresh=i==2)
        self.assertEqual(chat.claim()['mode'],'start')

    def test_auto_copy_keeps_web_chat_and_new_binding(self):
        self.cid=chat.action(dict(op='create',tid=self.tid))['chat']
        key=self.send(confirm=True)['turn']
        job=chat.claim()
        self.assertNotIn('白桦',str(job['context']))
        self.assertIn('白桦',str(job['copy_context']))
        args=dict(turn=key,lease=job['lease'])
        self.assertTrue(chat.report(dict(args,notice='pending')))
        self.assertTrue(chat.report(dict(args,session=AID,via='auto_copy')))
        self.assertEqual(chat.progress(key)['error'],'')
        self.assertEqual(chat.progress(key)['mode'],'auto_copy')
        self.assertTrue(chat.report(dict(args,answer='完成',native=AID)))
        self.assertEqual(chat.detail(self.cid)['turns'][0]['mode'],'auto_copy')
        with storage.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM web_entries').fetchone()[0],1)
        self.send()
        next_job=chat.claim()
        self.assertEqual((next_job['mode'],next_job['native']),('resume',AID))
        self.assertNotIn('白桦',str(next_job['context']))
