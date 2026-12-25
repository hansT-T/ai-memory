from pathlib import Path
import tempfile
import unittest
import json
from unittest.mock import patch

import storage
import install
from intelligence import maintain,recall
from memory_mcp import call
from recall_hook import handle


class AutoMemory(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        db=patch.multiple(storage,BASE=self.root,DB=self.root/'test.db')
        db.start()
        self.addCleanup(db.stop)
        storage.init()
        self.sessions={}

    def add(self,client,session,items,project='/code',start=1):
        self.sessions.setdefault(client,{})[session]=dict(
            id=session,project=project,version=str(items),
            load=lambda:[dict(role=r,text=s,ts=start+n) for n,(r,s) in enumerate(items)])
        storage.sync(providers={k:lambda home,v=v:list(v.values()) for k,v in self.sessions.items()})
        return storage.identity(client,session)

    def items(self):
        return storage.memories({})['items']

    def test_update_cross_client_and_history(self):
        self.add('codex','a',[('user','数据库默认使用 SQLite。'),('user','以后用中文回答。')])
        maintain()
        self.assertEqual(len(self.items()),2)
        sid=self.add('antigravity','b',[('user','数据库改用 PostgreSQL。'),('user','以后改为英文回复。')],start=5)
        maintain()
        maintain()
        self.assertEqual(len(self.items()),2)
        for m in self.items():
            self.assertEqual(m['revision'],2)
            self.assertEqual(len(m['versions']),2)
            self.assertEqual(m['thread_id'],sid)
        result=call('recall_context',dict(q='数据库还需要迁移吗',project='/code',client='codex'))
        self.assertIn('PostgreSQL',str(result))
        self.assertNotIn('SQLite',str(result))
        self.assertNotIn('版本',str(result))
        self.assertNotIn('versions',str(call('search_memory',dict(project='*'))))
        storage.update_thread(dict(id=sid,shared=False))
        self.assertFalse(recall('数据库','/code'))
        self.assertEqual(call('search_memory',dict(project='*'))['total'],0)

    def test_manual_override_and_suppression(self):
        self.add('codex','a',[('user','以后用中文回复'),('user','数据库改用 SQLite')])
        maintain()
        a,b=self.items()
        storage.edit_memory(dict(a,body='手动记录'))
        storage.edit_memory(dict(id=b['id'],delete=True))
        self.add('antigravity','b',[('user','以后用英文回复'),('user','数据库改用 PostgreSQL')],start=10)
        maintain()
        self.assertEqual([x['body'] for x in self.items()],['手动记录'])
        self.assertTrue(self.items()[0]['locked'])

    def test_no_learning_from_question_example_secrets_and_hidden(self):
        self.add('codex','x',[('user','默认用中文回答吗？'),('user','比如以后用中文回答。'),
          ('user','以后用中文回答，账号密码 abcdefg'),('assistant','以后都用中文回答。'),
          ('user','不要记录。数据库改用 MySQL。'),('user','本次改用中文回复')])
        sid=self.add('antigravity','y',[('user','以后用英语回答')])
        storage.update_thread(dict(id=sid,shared=False))
        maintain()
        self.assertFalse(self.items())
        storage.update_thread(dict(id=sid,shared=True))
        storage.configure(dict(learn=False))
        maintain()
        self.assertFalse(self.items())

    def test_share_flag_survives_revision(self):
        self.add('codex','a',[('user','包管理器默认使用 pnpm')])
        maintain()
        mid=self.items()[0]['id']
        storage.edit_memory(dict(id=mid,share_only=True,shared=False))
        self.add('codex','b',[('user','包管理器改用 yarn')],start=4)
        maintain()
        self.assertEqual(self.items()[0]['revision'],2)
        self.assertFalse(self.items()[0]['shared'])
        self.assertFalse(recall('包管理器怎么选','/code'))

    def test_hooks_scope_and_deduplication(self):
        sid=self.add('codex','a',[('user','SymHost 在本机的启动顺序如何？'),('assistant','先载入配置。')])
        e=dict(hookEventName='PreInvocation',conversationId='b',lastUserInput='SymHost 如何更新？',workspacePaths=['file:///different'])
        response=handle('antigravity',e)
        self.assertIn('先载入配置',response['injectSteps'][0]['systemMessage']['systemMessage'])
        self.assertEqual(handle('antigravity',e),{})
        self.assertEqual(handle('antigravity',dict(e,rootConversationId='parent',conversationId='sub')), {})
        self.assertEqual(len(storage.stats()['events']),1)
        self.assertNotIn('SymHost',str(storage.stats()['events']))
        storage.configure(dict(cross=False))
        self.assertFalse(recall('SymHost','/different','antigravity','b'))
        self.assertTrue(recall('SymHost','/code','antigravity','b'))
        self.assertFalse(recall('SymHost','/code','codex','a'))
        self.assertFalse(recall('不要检索历史 SymHost','/code'))
        self.assertFalse(recall('清明节出去旅游','/code'))
        storage.update_thread(dict(id=sid,shared=False))
        self.assertFalse(recall('SymHost','/code','antigravity'))

    def test_identifier_in_answer_and_exact_scope(self):
        sid=self.add('codex','a',[('user','什么是本机服务？'),('assistant','应用通过 OrionQueue 实现调度。')])
        self.assertIn('OrionQueue',recall('OrionQueue','/code','antigravity')[0]['answer'])
        storage.configure(dict(cross=False))
        self.assertFalse(recall('OrionQueue','/code/other','antigravity'))
        storage.update_thread(dict(id=sid,shared=False))
        self.assertFalse(recall('OrionQueue','/code','antigravity'))

    def test_correction_same_key(self):
        self.add('codex','a',[('user','以后默认用pnpm'),('user','更正一下，包管理器改为yarn')])
        maintain()
        self.assertEqual(len(self.items()),1)
        self.assertEqual(self.items()[0]['revision'],2)
        self.assertIn('yarn',self.items()[0]['body'])

    def test_codex_follows_topic(self):
        self.add('antigravity','a',[('user','如何测试 OrionQueue 消息？'),('assistant','发送到测试环境。')])
        self.add('codex','b',[('user','OrionQueue 消息积压需要排查')])
        e=dict(hook_event_name='UserPromptSubmit',session_id='b',cwd='/code',prompt='继续')
        self.assertIn('测试环境',handle('codex',e)['hookSpecificOutput']['additionalContext'])
        storage.configure(dict(recall=False))
        self.assertEqual(handle('codex',e),{})
        self.assertFalse(call('recall_context',dict(project='/code',q='OrionQueue'))['items'])
        self.assertTrue(call('search_history',dict(project='/code',q='OrionQueue'))['total'])

    def test_installer_preserves_other_configs(self):
        codex=self.root/'.codex/config.toml'
        agy=self.root/'.gemini/config/mcp_config.json'
        for f in (codex,agy):
            f.parent.mkdir(parents=True)
            (f.parent/'hooks.json').write_text('{"existing":{}}')
        rules=codex.parent/'AGENTS.md'
        rules.write_text('user instructions')
        with patch.multiple(install,CODEX=codex,AGY=agy):
            for path,_,after in install.config_changes():
                path.write_bytes(after)
            self.assertFalse(list(install.config_changes()))
        self.assertTrue(rules.read_text(encoding='utf-8').startswith('user instructions'))
        for f in (codex,agy):
            self.assertIn('existing',json.loads((f.parent/'hooks.json').read_text(encoding='utf-8')))
