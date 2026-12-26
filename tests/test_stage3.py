"""No network, real client logins or personal history required."""
import json
import os
from pathlib import Path
import re
import tempfile
import time
import unittest
from unittest.mock import patch

import ai_jobs as jobs
import ai_store as store
import host_worker
import intelligence
import memory_mcp
import model_runner as runner
import recall_hook
import storage


def fact(text,act='add',target='',seq=0,confirmed=True):
    return dict(kind='决策',subject='界面主题',body=text,action=act,target=target,
                evidence=seq,reason='用户明确提出',confirmed=confirmed)


def output(*items):
    return dict(summary='界面颜色已确定。',items=list(items))


class Stage3(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        override=patch.multiple(storage,BASE=root,DB=root/'db.sqlite')
        override.start()
        self.addCleanup(override.stop)
        storage.init()
        self.sources={}
        with storage.connect() as db:
            db.execute("UPDATE meta SET value=? WHERE key='ai_start'",(time.time()-7200,))
        jobs.action(dict(op='settings',values=dict(auto=True,organizer='original')))

    def add(self,name,*texts,agent='codex',age=1800,project='/src'):
        current=time.time()-age
        data=[dict(role='user',ts=current+i,text=t) for i,t in enumerate(texts)]
        self.sources.setdefault(agent,{})[name]=dict(id=name,project=project,version=str(data),load=lambda:data)
        res=storage.sync(providers={k:lambda home,d=v:list(d.values()) for k,v in self.sources.items()})
        self.assertEqual(res['errors'],[])
        return storage.identity(agent,name)

    def next(self):
        with storage.connect() as db:
            jobs.enqueue_due(db)
        return jobs.claim()

    def memories(self):
        return storage.memories({},True)['items']

    def test_only_new_idle_shared_and_no_repeat(self):
        old=self.add('old','很久以前的对话',age=9000)
        self.add('old','已有会话增加了新的用户消息')
        self.add('busy','正在交谈中',age=1)
        private=self.add('private','私有内容不应发送')
        storage.update_thread(dict(id=private,shared=False))
        new=self.add('new','新会话需要总结')
        task=self.next()
        self.assertEqual(task['tid'],new)
        self.assertIsNone(jobs.claim())
        jobs.finish(task,output())
        self.assertIsNone(self.next())
        jobs.action(dict(op='queue',ids=[old]))
        task=jobs.claim()
        self.assertEqual(task['tid'],old)
        jobs.finish(task,output())
        self.add('new','新会话需要总结','后续进度已经完成')
        self.assertEqual([m['seq'] for m in self.next()['packet']['messages']],[1])

    def test_merges_conflicts_rollback_and_source_revocation(self):
        a=self.add('theme','界面默认浅蓝色')
        jobs.finish(self.next(),output(fact('界面默认浅蓝色')))
        b=self.add('dark','还要支持暗色')
        t=self.next()
        self.assertEqual(t['packet']['old'][0]['id'],'M0')
        jobs.finish(t,output(fact('界面默认浅蓝色，支持暗色','merge','M0')))
        self.assertEqual(self.memories()[0]['revision'],2)
        self.add('orange','可能应该用橙色')
        jobs.finish(self.next(),output(fact('考虑改为橙色','conflict','M0',confirmed=False)))
        self.assertEqual(self.memories()[0]['revision'],2)
        candidate=jobs.dashboard()['pending'][0]
        jobs.action(dict(op='accept',id=candidate['id']))
        note=self.memories()[0]
        self.assertEqual(note['revision'],3)
        jobs.action(dict(op='rollback',id=note['id'],revision=1))
        self.assertEqual(self.memories()[0]['body'],'界面默认浅蓝色')
        self.assertTrue(self.memories()[0]['locked'])
        storage.update_thread(dict(id=b,shared=False))
        self.assertFalse(self.memories())
        self.assertFalse(memory_mcp.call('get_project_context',{'project':'/src'})['memories'])
        self.assertNotIn('界面默认浅蓝色',str(intelligence.recall('界面默认浅蓝色','/src')))

    def test_same_source_only_and_local_conflict(self):
        self.add('codex','默认界面浅蓝色')
        jobs.finish(self.next(),output(fact('默认界面浅蓝色')))
        self.add('agy','默认界面黑白色',agent='antigravity')
        task=self.next()
        self.assertEqual(task['source'],'antigravity')
        self.assertNotIn('浅蓝色',str(task))
        jobs.finish(task,output(fact('默认界面黑白色')))
        self.assertEqual(jobs.dashboard()['pending'][0]['action'],'conflict')
        self.assertEqual(len(self.memories()),1)

    def test_failure_block_retry_limit_and_no_provider_switch(self):
        tid=self.add('one','这是一段合成的对话')
        with storage.connect() as db:
            jobs.enqueue_due(db)
        with patch('model_runner.run',side_effect=runner.RunnerError('模型额度不足或限流')) as run:
            jobs.cycle()
            self.assertEqual(run.call_count,1)
            self.assertEqual(run.call_args.args[0],'codex')
        self.assertIn('codex',jobs.dashboard()['blocks'])
        jobs.action(dict(op='queue',ids=[tid]))
        self.assertFalse(jobs.claim())
        jobs.action(dict(op='resume',source='codex'))
        jobs.action(dict(op='settings',values=dict(limit=1)))
        self.assertFalse(jobs.claim())
        jobs.action(dict(op='settings',values=dict(limit=2)))
        self.assertTrue(jobs.claim())

    def test_invalid_batch_atomic(self):
        self.add('one','默认颜色深绿色')
        jobs.finish(self.next(),output(fact('默认颜色深绿色'),fact('伪造的依据',seq=98)))
        self.assertEqual(jobs.dashboard()['jobs'][0]['status'],'failed')
        self.assertFalse(self.memories())
        self.assertFalse(jobs.dashboard()['pending'])

    def test_cancel_and_revoke_during_execution(self):
        tid=self.add('one','默认颜色深绿色')
        t=self.next()
        jobs.action(dict(op='cancel',id=tid))
        jobs.finish(t,output(fact('默认颜色深绿色')))
        self.assertFalse(self.memories())
        jobs.action(dict(op='queue',ids=[tid]))
        task=jobs.claim()
        storage.update_thread(dict(id=tid,shared=False))
        jobs.finish(task,output(fact('默认颜色深绿色')))
        self.assertFalse(jobs.dashboard()['jobs'])
        self.assertFalse(storage.memories({})['items'])

    def test_live_mcp_deferred_before_sync(self):
        prompt='从下次开始保留浅色主题'
        event=dict(hook_event_name='UserPromptSubmit',session_id='fresh',cwd='/src',prompt=prompt)
        extra=recall_hook.handle('codex',event)['hookSpecificOutput']['additionalContext']
        token=re.search('ticket=([a-f0-9]+)',extra)[1]
        data=dict(ticket=token,quote=prompt,kind='偏好',body='浅色主题',subject='界面颜色',reason='用户偏好')
        result=memory_mcp.call('propose_memory',data)
        self.assertEqual(result['state'],'awaiting_sync')
        self.assertFalse(self.memories())
        tid=self.add('fresh',prompt)
        row=jobs.dashboard()['pending'][0]
        self.assertEqual(row['tid'],tid)
        jobs.action(dict(op='accept',id=row['id']))
        self.assertEqual(self.memories()[0]['body'],'浅色主题')
        memory_mcp.call('summarize_session',dict(ticket=token,quote=prompt,summary='用户喜欢浅色主题'))
        self.assertIn('用户喜欢浅色主题',str(memory_mcp.call('get_project_context',dict(project='/src'))))
        storage.update_thread(dict(id=tid,shared=False))
        self.assertRaises(ValueError,memory_mcp.call,'propose_memory',data)
        self.assertFalse(memory_mcp.call('get_project_context',dict(project='/src'))['summaries'])

    def test_optout_internal_and_secrets(self):
        self.add('internal',runner.MARKER+' self generated')
        self.add('sensitive','password=not_a_real_secret')
        self.add('skip','请不要记录记忆')
        self.assertIsNone(self.next())
        self.assertEqual(len(jobs.dashboard()['jobs']),2)
        with patch.dict(os.environ,AI_MEMORY_WORKER='1'):
            self.assertRaises(ValueError,memory_mcp.call,'list_projects',{})
            self.assertEqual(recall_hook.handle('antigravity',dict(hookEventName='PreInvocation',
                conversationId='x',lastUserInput='测试输入')),{})

    def test_protected_manual_override_and_duplicate(self):
        self.add('one','默认颜色深绿色')
        jobs.finish(self.next(),output(fact('默认颜色深绿色')))
        self.add('again','默认颜色深绿色')
        jobs.finish(self.next(),output(fact('默认颜色深绿色','duplicate','M0')))
        self.assertEqual({d['state'] for d in jobs.dashboard()['history']},{'accepted','duplicate'})
        self.assertEqual(self.memories()[0]['revision'],1)
        self.add('new','更正一下，改成白色')
        jobs.finish(self.next(),output(fact('白色主题','replace','M0',confirmed=False)))
        row=jobs.dashboard()['pending'][0]
        storage.edit_memory(dict(self.memories()[0],body='人工修改'))
        self.assertRaises(ValueError,jobs.action,dict(op='accept',id=row['id']))
        self.assertEqual(self.memories()[0]['body'],'人工修改')
        note=self.memories()[0]
        self.assertEqual(note['revision'],2)
        jobs.action(dict(op='rollback',id=note['id'],revision=1))
        jobs.action(dict(op='rollback',id=note['id'],revision=2))
        self.assertEqual(self.memories()[0]['body'],'人工修改')
        storage.edit_memory(dict(id=note['id'],delete=True))
        self.assertFalse(jobs.dashboard()['history'])

    def test_legacy_stays_manual_and_optout_while_busy(self):
        old=self.add('legacy','数据库改用 SQLite',age=15000)
        self.add('legacy','数据库改用 SQLite','以后用英文回答')
        intelligence.maintain()
        self.assertFalse(self.memories())
        self.assertFalse(self.next())
        with storage.connect() as db:
            self.assertFalse(store.ticket(db,old))
        self.add('new','默认颜色深绿色')
        job=self.next()
        self.add('new','默认颜色深绿色','不要记录此会话')
        jobs.finish(job,output(fact('默认颜色深绿色')))
        self.assertFalse(self.memories())

    def test_explicit_corrections_and_negation(self):
        self.add('prior','界面默认浅蓝色',age=2400)
        jobs.finish(self.next(),output(fact('界面默认浅蓝色')))
        self.add('update','更正一下，界面改用浅绿色')
        jobs.finish(self.next(),output(fact('界面改用浅绿色','replace','M0')))
        self.assertEqual(self.memories()[0]['body'],'界面改用浅绿色')
        self.add('later','不要把界面改用浅黄色',age=1200)
        jobs.finish(self.next(),output(fact('界面改用浅黄色','replace','M0')))
        self.assertEqual(self.memories()[0]['body'],'界面改用浅绿色')
        self.assertEqual(len(jobs.dashboard()['pending']),1)

    def test_defaults_and_missing_timestamp(self):
        with storage.connect() as db:
            db.execute("DELETE FROM meta WHERE key='ai_policy'")
            self.assertFalse(store.settings(db)['auto'])
        self.add('undated','没有有效时间的消息',age=time.time()+100)
        jobs.action(dict(op='settings',values={'auto':True}))
        self.assertIsNone(self.next())
        self.assertFalse(jobs.dashboard()['jobs'][0]['eligible'])

    def test_unrecognized_credentials_never_launch_model(self):
        for provider in storage.SOURCES:
            with patch.object(runner,'executable',return_value=['fake']),patch.object(
                runner,'communicate',return_value=b'API key') as transport:
                self.assertRaises(runner.RunnerError,runner.run,provider,dict())
                self.assertEqual(transport.call_count,1)

    def test_backfilled_history_is_demoted_permanently(self):
        self.add('partial','先有近期的一条消息')
        job=self.next()
        self.add('partial','补回的历史消息','先有近期的一条消息',age=20000)
        jobs.finish(job,output())
        self.assertFalse(jobs.dashboard()['jobs'][0]['summary'])
        self.add('partial','再次只显示近期的消息')
        self.assertFalse(jobs.dashboard()['jobs'][0]['eligible'])

    def test_cli_protocol_no_keys_or_prompt_in_argv(self):
        with patch.dict(os.environ,OPENAI_API_KEY='private',GEMINI_API_KEY='private'):
            self.assertNotIn('OPENAI_API_KEY',runner.environment())
            self.assertNotIn('GEMINI_API_KEY',runner.environment())
        for provider in storage.SOURCES:
            def communicate(args,payload,cwd,timeout,**kwargs):
                if 'login' in args:
                    return b'Logged in using ChatGPT' if provider=='codex' else b'Google OAuth'
                self.assertNotIn('SAMPLE_TEXT',str(args))
                self.assertIn(b'SAMPLE_TEXT',payload)
                if provider=='codex':
                    self.assertIn('--ephemeral',args)
                    return json.dumps(output()).encode()
                self.assertIn('--no-server',args)
                return json.dumps(dict(event='result',result=dict(status='SUCCESS',structured_output=output()))).encode()
            with patch.object(runner,'executable',return_value=['fake']),patch.object(runner,'communicate',communicate):
                self.assertEqual(runner.run(provider,{'data':'SAMPLE_TEXT'}),output())

    def test_container_worker_returns_only_result_and_lease(self):
        task=dict(source='codex',tid='id',lease='lease',packet={'messages':['sensitive']})
        with patch('host_worker.bridge',side_effect=[json.dumps(task),b'']) as bridge,patch('model_runner.run',return_value=output()):
            host_worker.cycle()
            self.assertNotIn('sensitive',str(bridge.call_args))
