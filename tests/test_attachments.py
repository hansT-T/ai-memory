"""Attachment boundaries, lifecycle and client transport with synthetic files."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import attachments
import chat_runner
import chat_store as chat
import storage


def upload(name='memo.txt',raw=b'PrivateFixture'):
    return dict(name=name,data=base64.b64encode(raw).decode())


class Files(unittest.TestCase):
    def test_bad_names_types_and_limits(self):
        for item in [upload('../test'),upload(r'c:\test'),upload('bad\nname'),upload('x.pdf'),
                     upload('x.png'),upload('a.webp',b'RIFFbad'),upload('x.bin',b'\0\1'),
                     upload('x',b''),dict(name='x',data='!!!!'),dict(path='/etc/passwd')]:
            with self.subTest(name=item.get('name')):
                self.assertRaises(ValueError,attachments.decode,[item])
        self.assertRaises(ValueError,attachments.decode,[upload()]*6)
        with patch.object(attachments,'MAX_BYTES',3):
            self.assertRaises(ValueError,attachments.decode,[upload('one',b'ab'),upload('two',b'cd')])
            self.assertEqual(attachments.decode([upload('a',b'abc')]),[('a',b'abc')])

    def test_native_images_and_temporary_paths(self):
        data=b'\x89PNG\r\n\x1a\nfixture'
        job=dict(source='codex',files=[upload('photo.png',data),upload()],question='describe',context={})
        with attachments.stage(job) as staged:
            self.assertEqual(staged['question'],'describe')
            self.assertIn('PrivateFixture',chat_runner.references(staged))
            self.assertEqual(staged['images'][0]['type'],'localImage')
            path=Path(staged['images'][0]['path'])
            self.assertEqual(path.read_bytes(),data)
            self.assertEqual(path.name,'1.png')
        self.assertFalse(path.exists())
        with attachments.stage(dict(job,source='antigravity')) as staged:
            self.assertFalse(staged['images'])
            self.assertIn('1.png',chat_runner.references(staged))
        self.assertNotIn('images',job)

    def test_clean_up_on_failure(self):
        with self.assertRaises(RuntimeError):
            with attachments.stage(dict(source='codex',files=[upload('photo.jpg',b'\xff\xd8\xffabc')])) as staged:
                path=Path(staged['images'][0]['path'])
                raise RuntimeError()
        self.assertFalse(path.parent.exists())


class StoredFiles(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path=Path(tmp.name)
        store=patch.multiple(storage,BASE=path,DB=path/'db')
        store.start()
        self.addCleanup(store.stop)
        storage.init()
        chat.action(dict(op='models'))
        for source in storage.SOURCES:
            chat.report(dict(source=source,catalog={'one':'Test'}))
        self.cid=chat.action(dict(op='create'))['chat']
        self.args=dict(op='send',source='codex',chat=self.cid,question='Read this',model='one',
                       files=[upload(),upload('memo.txt',b'Different')],after=0)

    def send(self):
        chat.action(self.args)
        t=chat.claim()
        self.assertEqual(t['files'],self.args['files'])
        self.assertEqual(t['question'],'Read this')
        chat.report(dict(turn=t['turn'],lease=t['lease'],answer='ok',native=''))
        return chat.detail(self.cid)['turns'][0]['files']

    def test_file_scope_and_history(self):
        files=self.send()
        self.assertEqual([f['size'] for f in files],[14,9])
        self.assertNotIn('data',files[0])
        self.assertEqual(chat.download(self.cid,files[0]['id']),b'PrivateFixture')
        self.assertEqual(chat.download(self.cid,files[1]['id']),b'Different')
        other=chat.action(dict(op='create'))['chat']
        self.assertRaises(ValueError,chat.download,other,files[0]['id'])
        with storage.connect() as db:
            self.assertEqual([r[0] for r in db.execute('SELECT text FROM messages ORDER BY seq')],['Read this','ok'])
        chat.action(dict(self.args,source='antigravity',files=[],after=1,confirm=True))
        job=chat.claim()
        self.assertFalse(job['files'])
        self.assertNotIn('PrivateFixture',json.dumps(job))

    def test_new_chat_and_files_commit_together(self):
        args=dict(self.args,project='')
        del args['chat']
        self.assertRaises(ValueError,chat.action,dict(args,files=[upload('bad.pdf')]))
        with storage.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM web_chats').fetchone()[0],1)
        key=chat.action(args)['chat']
        self.assertEqual(len(chat.detail(key)['turns'][0]['files']),2)

    def test_atomicity_and_branch_retention(self):
        self.assertRaises(ValueError,chat.action,dict(self.args,files=[upload(),upload('bad.pdf')]))
        self.assertEqual(chat.detail(self.cid)['turns'],[])
        files=self.send()
        branch=chat.action(dict(op='create',parent=self.cid,end=1))['chat']
        empty=chat.action(dict(op='create',parent=self.cid,end=0))['chat']
        chat.action(dict(op='delete',chat=self.cid))
        self.assertEqual(chat.detail(branch)['turns'][0]['files'],files)
        self.assertEqual(chat.download(branch,files[0]['id']),b'PrivateFixture')
        self.assertRaises(ValueError,chat.download,empty,files[0]['id'])
        chat.action(dict(op='delete',chat=branch))
        with storage.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM web_files').fetchone()[0],0)
