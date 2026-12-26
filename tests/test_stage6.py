"""Unified analysis, scoped project progress and non-destructive lifecycle."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import ai_jobs as jobs
import ai_store
import chat_store
import intelligence
import memory_layers
import memory_mcp
import model_runner
import storage


class Stage6(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        p=patch.multiple(storage,BASE=root,DB=root/'db')
        p.start()
        self.addCleanup(p.stop)
        storage.init()
        self.inputs={}
        with storage.connect() as db:
            db.execute("UPDATE meta SET value=? WHERE key='ai_start'",(time.time()-10000,))

    def add(self,key,text,source='codex',age=1800):
        messages=[dict(role='user',ts=time.time()-age,text=text)]
        self.inputs.setdefault(source,{})[key]=dict(id=key,version='v1',project='/src',load=lambda:messages)
        storage.sync(providers={s:lambda home,items=v:items.values() for s,v in self.inputs.items()})
        return storage.identity(source,key)

    def queue(self,tid):
        jobs.action(dict(op='queue',ids=[tid]))
        return jobs.claim()

    def analyze(self,key,body,kind='决策',source='codex',age=1800,replace=False):
        task=self.queue(self.add(key,body,source,age))
        item=dict(kind=kind,subject='Orchid 配色',body=body,confirmed=True,evidence=0,reason='已明确',
                  action='replace' if replace else 'add',target='M0' if replace else '')
        jobs.finish(task,dict(items=[item],summary=body))
        self.assertEqual(next(x['status'] for x in jobs.dashboard()['jobs'] if x['id']==task['tid']),'done')
        return task

    def test_install_and_upgrade_policy(self):
        self.assertEqual(jobs.dashboard()['settings']['organizer'],'antigravity')
        with storage.connect() as db:
            db.execute("INSERT INTO meta VALUES('ai_policy',?)",(json.dumps(dict(auto=True,limit=6)),))
        storage.init()
        self.assertEqual(jobs.dashboard()['settings']['organizer'],'original')
        jobs.action(dict(op='settings',values=dict(organizer='antigravity',model='gemini-4-neon-low')))
        cfg=jobs.dashboard()['settings']
        self.assertTrue(cfg['auto'])
        self.assertEqual(cfg['limit'],6)
        self.assertEqual(cfg['model'],'gemini-4-neon-low')
        for bad in [dict(organizer='bad'),dict(model='--flag'),dict(model='gemini-x arg')]:
            self.assertRaises(ValueError,jobs.action,dict(op='settings',values=bad))

    def test_cross_source_correction_and_revoke(self):
        a=self.analyze('prior','Orchid 配色采用浅蓝色',age=3600)
        self.assertEqual(a['source'],'antigravity')
        b=self.analyze('new','Orchid 配色改为深蓝色',source='antigravity',replace=True)
        self.assertIn('浅蓝色',str(b['packet']['old']))
        row=storage.memories({})['items'][0]
        self.assertEqual((row['layer'],row['revision']),('决策',2))
        hits=str(intelligence.recall('Orchid 配色','/src','codex'))
        self.assertIn('深蓝色',hits)
        self.assertNotIn('浅蓝色',hits)
        storage.update_thread(dict(id=a['tid'],shared=False))
        self.assertFalse(storage.memories({},True)['items'])
        self.assertNotIn('深蓝色',str(memory_mcp.context('/src',False)))

    def test_mixed_web_turns_in_one_job(self):
        cid=chat_store.action(dict(op='create'))['chat']
        chat_store.action(dict(op='models'))
        for i in range(2):
            src=chat_store.claim()['source']
            chat_store.report(dict(source=src,catalog={'one':'Test'}))
        for i,src in enumerate(storage.SOURCES):
            chat_store.action(dict(op='send',source=src,chat=cid,model='one',after=i,question=src,confirm=True))
            t=chat_store.claim()
            chat_store.report(dict(turn=t['turn'],lease=t['lease'],answer='ok',native=''))
        task=self.queue(chat_store.detail(cid)['indexed'])
        self.assertEqual(task['source'],'antigravity')
        self.assertEqual([m['text'] for m in task['packet']['messages']],['codex','ok','antigravity','ok'])
        jobs.finish(task,dict(items=[],summary='共同摘要'))
        self.assertFalse(jobs.claim())

    def test_model_failure_blocks_only_actual_provider(self):
        tid=self.add('one','整理这条消息')
        jobs.action(dict(op='queue',ids=[tid]))
        with patch('model_runner.run',side_effect=model_runner.RunnerError('模型额度不足或限流')) as run:
            jobs.cycle()
            self.assertEqual(run.call_args.args[0],'antigravity')
            self.assertEqual(run.call_args.args[2],ai_store.DEFAULTS['model'])
        self.assertIn('antigravity',jobs.dashboard()['blocks'])
        self.assertFalse(self.queue(tid))
        jobs.action(dict(op='settings',values=dict(organizer='original')))
        self.assertEqual(jobs.claim()['source'],'codex')

    def test_profile_lifecycle_and_private_filter(self):
        mid=storage.edit_memory(dict(body='ProjectOak 使用深色主题',project='/src',layer='临时'))['id']
        row=storage.memories({})['items'][0]
        self.assertAlmostEqual(row['expires']-time.time(),604800,delta=5)
        with storage.connect() as db:
            db.execute('UPDATE memory_profile SET expires=1')
        self.assertEqual(storage.memories({})['items'][0]['state'],'expired')
        self.assertFalse(intelligence.recall('ProjectOak','/src','codex'))
        self.assertFalse(storage.memories({},True)['items'])
        jobs.action(dict(op='lifecycle',id=mid,state='active',layer='全局'))
        self.assertTrue(intelligence.recall('ProjectOak','/other','codex'))
        storage.configure(dict(cross=False))
        self.assertFalse(intelligence.recall('ProjectOak','/other','codex'))
        self.assertRaises(ValueError,jobs.action,dict(op='lifecycle',id=mid,state='done'))
        jobs.action(dict(op='lifecycle',id=mid,state='archived'))
        self.assertFalse(storage.memories({},True)['items'])
        storage.init()
        self.assertEqual(storage.memories({})['items'][0]['state'],'archived')

    def test_tasks_recall_completion_and_reopen(self):
        self.analyze('a','验证 Orchid 配色方案',kind='待办',age=3600)
        mid=storage.memories({})['items'][0]['id']
        jobs.action(dict(op='lifecycle',id=mid,state='doing'))
        self.assertIn('进行中',str(intelligence.recall('继续之前的工作','/src','codex')))
        self.assertEqual(memory_mcp.call('list_pending_tasks',dict(project='/src'))['memories'][0]['id'],mid)
        self.analyze('b','Orchid 配色验证已完成',kind='进展',source='antigravity',replace=True)
        self.assertFalse(memory_mcp.context('/src',True)['memories'])
        info=memory_mcp.context('/src',False)['progress']
        self.assertEqual(info['completed'][0]['id'],mid)
        self.assertFalse(memory_mcp.context('/else',False)['progress']['completed'])
        jobs.action(dict(op='lifecycle',id=mid,state='active'))
        self.assertEqual(len(memory_mcp.context('/src',True)['memories']),1)
        jobs.action(dict(op='lifecycle',id=mid,state='archived'))
        self.assertFalse(intelligence.recall('Orchid','/src','codex'))

    def test_inflight_mode_change_and_inactive_old_notes(self):
        self.analyze('a','Orchid 配色采用浅蓝色')
        mid=storage.memories({})['items'][0]['id']
        jobs.action(dict(op='lifecycle',id=mid,state='archived'))
        task=self.queue(self.add('b','Orchid 配色改为深蓝色'))
        self.assertEqual(task['packet']['old'],[])
        jobs.action(dict(op='settings',values=dict(organizer='original')))
        jobs.finish(task,dict(items=[],summary='不得保存'))
        self.assertNotIn('不得保存',str(jobs.dashboard()))

    def test_model_flag_and_schema(self):
        with patch('model_runner.logged_in',return_value=['fake']),patch('model_runner.communicate') as run:
            run.return_value=json.dumps(dict(event='result',result=dict(status='SUCCESS',
                structured_output=dict(items=[],summary='完成')))).encode()
            model_runner.run('antigravity',dict(messages=[]),'gemini-4-neon-low')
            args=run.call_args.args[0]
            self.assertEqual(args[args.index('--model')+1],'gemini-4-neon-low')
            self.assertIn('--sandbox',args)
