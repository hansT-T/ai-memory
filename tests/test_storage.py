"""Integration tests use only synthetic sessions inside a temporary directory."""
from pathlib import Path
import tempfile
import unittest
import json
from unittest.mock import patch
import storage as db
from memory_mcp import call,handle

class SharedMemoryTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root=Path(directory.name)
        override=patch.multiple(db,BASE=root,DB=root/'index.db')
        override.start()
        self.addCleanup(override.stop)
        db.init()
        self.v='1'
        self.providers={s:lambda home,s=s:[{'id':'same','version':self.v,'project':'/code/'+s,
             'title':'标题 '+s,'load':lambda:[
              {'ts':1,'role':'user','text':'设备初始化失败 "alpha"'},
              {'ts':2,'role':'assistant','text':'v'+self.v+' 修复测试 API_KEY=abc1234'},
              {'ts':3,'role':'tool','text':'工具输出'}]}] for s in db.SOURCES}
        self.assertEqual(db.sync(providers=self.providers)['changed'],2)
        self.sid=db.identity('codex','same')

    def test_search_literal_project_and_privacy(self):
        for q in ('初始化','始','设备','"alpha"','Alpha','v1 修复'):
            self.assertEqual(db.threads(dict(q=q))['total'],2)
        self.assertEqual(db.threads(dict(q='工具输出'))['total'],0)
        self.assertEqual(db.threads(dict(q='abc1234'))['total'],0)
        self.assertEqual(db.threads(dict(q='* OR ""'))['total'],0)
        self.assertEqual(db.threads(dict(q='修复',source='codex'))['items'][0]['match'],1)
        self.assertEqual(call('search_history',dict(q='设备',project='*'))['total'],2)
        self.assertEqual(call('search_history',dict(project='/code/codex'))['total'],1)
        self.assertRaises(KeyError,call,'read_conversation',dict(project='/code/antigravity',id=self.sid))
        self.assertRaises(ValueError,call,'search_history',{})
        self.assertEqual(len(call('list_projects',{})['projects']),2)

    def test_history_pages_and_search(self):
        def fixture(home):
            yield dict(id='long',version=1,title='history',load=lambda:[
                dict(role='user',ts=i,text=f"{i} "+('Needle' if i in (2,19) else 'body'))
                for i in range(23)])
        db.sync(providers={'codex':fixture})
        sid=db.identity('codex','long')
        def page(**args):
            return db.thread_page(dict(id=sid,limit='10',**args))
        def seqs(data):
            return [m['seq'] for m in data['messages']]
        latest=page()
        self.assertEqual(latest['thread']['count'],23)
        self.assertEqual(seqs(latest),list(range(13,23)))
        self.assertEqual(seqs(page(before='13')),list(range(3,13)))
        self.assertEqual(seqs(page(before='3')),[0,1,2])
        self.assertEqual(seqs(page(before='0')),[])
        self.assertEqual(seqs(page(offset='19')),list(range(19,23)))
        hit=page(q='needle')
        self.assertEqual(hit['matches'],[2,19])
        self.assertIn(2,seqs(hit))
        self.assertEqual(page(q='Ne')['matches'],[2,19])
        self.assertEqual(seqs(page(q='history')),seqs(latest))
        self.assertEqual(len(db.thread(sid)['messages']),23)
        self.assertEqual(seqs(db.thread(sid,offset=7,limit=2)),[7,8])
        self.assertRaises(KeyError,db.thread_page,dict(id='missing'))

    def test_sync_preferences_and_hidden_index(self):
        self.assertEqual(db.sync(providers=self.providers)['changed'],0)
        db.update_thread(dict(id=self.sid,favorite=True,title='我的会话',shared=False))
        self.v='2'
        self.assertEqual(db.sync(providers=self.providers)['changed'],2)
        self.assertEqual(db.threads(dict(q='v1 修复'))['total'],0)
        self.assertEqual(db.threads(dict(q='v2 修复'))['total'],2)
        self.assertEqual(db.threads(dict(favorite='1'))['items'][0]['title'],'我的会话')
        self.assertEqual(call('search_history',dict(project='*',q='设备'))['total'],1)
        self.assertEqual(call('search_history',dict(project='*',source='codex'))['total'],0)
        self.assertRaises(KeyError,call,'read_conversation',dict(id=self.sid,project='/code/codex'))
        self.assertEqual(len(db.thread(self.sid)['messages']),2)
        self.assertEqual(len(call('list_projects',{})['projects']),1)

    def test_derived_memory_respects_both_switches(self):
        data=dict(body='记录内容',title='经验',thread_id=self.sid,project='/code/codex')
        mid=db.edit_memory(data)['id']
        self.assertEqual(call('search_memory',dict(q='经验',project='*'))['total'],1)
        db.update_thread(dict(id=self.sid,shared=False))
        self.assertEqual(call('search_memory',dict(project='*'))['total'],0)
        self.assertRaises(ValueError,call,'read_memory',dict(project='/code/codex',id=mid))
        self.assertEqual(db.memories({})['total'],1)
        db.edit_memory(dict(data,id=mid,shared=False))
        db.update_thread(dict(id=self.sid,shared=True))
        self.assertEqual(call('search_memory',dict(project='*'))['total'],0)
        db.edit_memory(dict(id=mid,delete=True))
        self.assertEqual(db.memories({})['total'],0)

    def test_mcp_writes_and_protocol(self):
        def rpc(method,params,ident=2):
            return handle(dict(jsonrpc='2.0',id=ident,method=method,params=params))['result']
        self.assertEqual(rpc('initialize',dict(protocolVersion='2024-11-05'))['protocolVersion'],'2024-11-05')
        self.assertEqual(len(rpc('tools/list',{})['tools']),13)
        self.assertIsNone(handle(dict(jsonrpc='2.0',method='notifications/initialized')))
        req=dict(name='save_memory',arguments=dict(title='决策',body='默认禁用 HTTP',project='/code/codex'))
        mid=json.loads(rpc('tools/call',req)['content'][0]['text'])['id']
        self.assertEqual(db.memories({})['items'][0]['id'],mid)
        self.assertEqual(call('read_memory',dict(id=mid,project='/code/codex'))['body'],'默认禁用 HTTP')
        self.assertTrue(rpc('tools/call',dict(name='save_memory',arguments={'delete':True}))['isError'])
        self.assertEqual(db.stats()['memories'],1)

    def test_redact(self):
        for text in ['api_key=example_secret1', 'Bearer example_secret1', 'password: "example_secret1"',
                     'https://user:example_secret1@example.invalid','-----BEGIN PRIVATE KEY-----\nexample_secret1\n-----END PRIVATE KEY-----']:
            self.assertNotIn('example_secret1',db.redact(text))

    def test_non_destructive_on_unreadable_source(self):
        def fail(home):
            raise PermissionError()
        self.assertTrue(db.sync(providers={'codex':fail})['errors'])
        self.assertEqual(db.stats()['count'],2)

if __name__=='__main__':
    unittest.main()
