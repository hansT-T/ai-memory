"""Project access and one-time approvals, without vendor accounts or user files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import chat_store as chat
import chat_worker as worker
import storage
import workspace as w


def operation(kind,**kwargs):
    return dict(dict(kind=kind,path='demo.txt',start=1,old='',new='',argv=[],message='test'),**kwargs)


class Workspace(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name).resolve()
        self.root=root/'demo'
        self.root.mkdir()
        self.file=self.root/'demo.txt'
        self.file.write_bytes(b'sky=blue\r\n')
        data=root/'data'
        for p in (patch.multiple(storage,BASE=data,DB=data/'local.sqlite'),
                  patch.object(w,'REGISTRY',data/'workspaces.json'),
                  patch.dict(os.environ,AI_MEMORY_EXTERNAL_WORKER='0')):
            p.start()
            self.addCleanup(p.stop)
        self.key=w.register(self.root)
        storage.init()
        self.cid=chat.action(dict(op='create'))['chat']
        chat.action(dict(op='models'))
        for _ in range(2):
            chat.report(dict(source=chat.claim()['source'],catalog={'demo':'Demo'}))
        self.args=dict(op='send',chat=self.cid,source='codex',model='demo',workspace=self.key,
                       question='change the sky',after=0)

    def start(self):
        self.assertTrue(chat.action(self.args)['confirm'])
        self.turn=chat.action(dict(self.args,confirm=True))['turn']

    def current(self):
        return chat.detail(self.cid)['turns'][-1]

    def propose(self,kind,**kwargs):
        def model(job,*args):
            self.assertEqual(job['mode'],'start')
            return w.plan(job['work']['key'],operation(kind,**kwargs),job['work']['steps'])
        with patch('chat_runner.run',side_effect=model):
            self.assertTrue(worker.cycle(worker.local))
        t=self.current()
        self.assertEqual(t['status'],'approval',t)
        self.assertIsNone(chat.claim())
        step=t['steps'][-1]
        self.decision=dict(op='decision',turn=self.turn,step=step['id'],allow=True)
        return step

    def read(self):
        self.start()
        self.propose('read')
        chat.action(self.decision)
        worker.cycle(worker.local)
        step=self.current()['steps'][0]
        self.assertEqual(step['result'],dict(output='sky=blue\r\n',total=1,truncated=False))

    def test_edit_once_and_handoff(self):
        self.read()
        step=self.propose('edit',old='blue',new='green')
        self.assertIn('+sky=green',step['preview'])
        self.assertNotIn('expected',step)
        self.assertEqual(self.file.read_bytes(),b'sky=blue\r\n')
        chat.action(dict(self.decision,new='red'))
        with self.assertRaises(ValueError):
            chat.action(self.decision)
        worker.cycle(worker.local)
        self.assertEqual(self.file.read_bytes(),b'sky=green\r\n')
        job=chat.claim()
        self.assertEqual(len(job['work']['steps']),2)
        chat.report(dict(turn=self.turn,lease=job['lease'],answer='done',native=''))
        chat.action(dict(self.args,source='antigravity',confirm=True,after=1))
        second=chat.claim()
        self.assertEqual(second['work']['steps'],[])
        self.assertNotIn('sky=blue',json.dumps(second['context']))

    def test_stale_edit(self):
        self.read()
        self.propose('edit',old='blue',new='green')
        chat.action(self.decision)
        self.file.write_bytes(b'sky=other')
        worker.cycle(worker.local)
        self.assertEqual(self.current()['status'],'failed')
        self.assertEqual(self.file.read_bytes(),b'sky=other')

    def test_reject_and_invalid_approval(self):
        self.start()
        self.propose('create',path='new.txt',new='demo')
        for invalid in (dict(step='bad'),dict(turn='bad'),dict(allow='false')):
            with self.assertRaises(ValueError):
                chat.action(dict(self.decision,**invalid))
        chat.action(dict(self.decision,allow=False))
        self.assertEqual(self.current()['steps'][0]['state'],'denied')
        self.assertIsNone(chat.claim())
        self.assertFalse((self.root/'new.txt').exists())

    def test_stop_after_approval(self):
        self.start()
        self.propose('command',argv=['git','status'])
        chat.action(self.decision)
        chat.action(dict(op='stop',turn=self.turn))
        self.assertIsNone(chat.claim())
        self.assertEqual(self.current()['steps'][0]['state'],'cancelled')

    def test_expiration(self):
        self.start()
        self.propose('list',path='')
        with storage.connect() as db:
            db.execute("UPDATE web_steps SET expires=0")
        with self.assertRaises(ValueError):
            chat.action(self.decision)
        self.assertEqual(self.current()['status'],'stopped')

    def test_removed_directory(self):
        self.start()
        self.propose('read')
        chat.action(self.decision)
        w.register(self.root,remove=True)
        self.assertIsNone(chat.claim())
        self.assertEqual(self.current()['status'],'failed')

    def test_scoped_paths(self):
        for rel in ('../data','/etc','.env','nest/.git/config','token.json','k.pem',
                    'a\\b','C:/test','test:foo','../../demo.txt','a//test'):
            with self.subTest(rel=rel),self.assertRaises(ValueError):
                w.target(self.root,rel)
        with self.assertRaises(ValueError):
            chat.action(dict(self.args,workspace=str(self.root),confirm=True))
        for data in (b'\x00',b'\xff',b'x'*(w.MAX_FILE+1)):
            self.file.write_bytes(data)
            with self.assertRaises(ValueError):
                w.file_text(self.file)
        os.link(self.file,self.root/'hard')
        self.file.write_bytes(b'test')
        with self.assertRaises(ValueError):
            w.file_text(self.file)
        if os.name!='nt':
            (self.root/'link').symlink_to(self.root.parent)
            with self.assertRaises(ValueError):
                w.target(self.root,'link/test')

    def test_limits_and_allow_list(self):
        custom=['python3','-B','-m','unittest']
        for op,steps in [(operation('command',argv=custom),[]),
                         (operation('command',argv=['git','status',';']),[]),
                         (operation('edit',old='blue',new='green'),[]),
                         (operation('read'),[{}]*w.MAX_STEPS)]:
            with self.assertRaises(ValueError):
                w.plan(self.key,op,steps)
        w.register(self.root,command=custom)
        item=w.plan(self.key,operation('command',argv=custom),[])['proposal']
        self.assertEqual(item['argv'],custom)
        with self.assertRaises(ValueError):
            w.execute(self.key,dict(item,argv=custom+['foo']),lambda:True)

    def test_exclusive_create(self):
        item=w.plan(self.key,operation('create',path='fresh',new='one'),[])['proposal']
        w.execute(self.key,item,lambda:True)
        with self.assertRaises(ValueError):
            w.execute(self.key,item,lambda:True)
        self.assertEqual((self.root/'fresh').read_bytes(),b'one')

    def test_external_worker_registry(self):
        with patch.dict(os.environ,AI_MEMORY_EXTERNAL_WORKER='1'):
            self.assertFalse(chat.overview()['workspaces'])
            chat.report(dict(workspaces=w.public()))
            self.assertEqual(chat.overview()['workspaces'],w.public())
            self.start()
            self.propose('read')
            chat.action(self.decision)
            worker.cycle(worker.local)
            self.assertEqual(self.current()['steps'][0]['state'],'done')

    @unittest.skipUnless(shutil.which('git'),'requires git')
    def test_git_diff_and_command(self):
        for args in (['init','-q'],['config','core.autocrlf','false'],['add','demo.txt']):
            subprocess.run(['git',*args],cwd=self.root,check=True)
        self.file.write_bytes(b'sky=green\n')
        token=chat.action(dict(op='diff',workspace=self.key))['diff']
        worker.cycle(worker.local)
        req=dict(op='read_diff',diff=token)
        result=chat.action(req)
        self.assertIn('+sky=green',result['text'])
        self.assertIn('+sky=blue',result['text'])
        with self.assertRaises(ValueError):
            chat.action(req)
        self.start()
        self.propose('command',argv=['git','status','--short'])
        chat.action(self.decision)
        worker.cycle(worker.local)
        result=self.current()['steps'][0]['result']
        self.assertEqual(result['code'],0)
        self.assertIn('demo.txt',result['output'])
