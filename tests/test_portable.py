import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import docker_sources
import install
import services
import portable_vectors
import intelligence
from runtime_paths import data_dir, project_path
from other_sources import _workspace
import storage
from memory_mcp import call


class Portable(unittest.TestCase):
    def test_data_locations(self):
        home=Path.home()
        self.assertEqual(data_dir(home,'darwin',{}),home/'Library/Application Support/Shiyi')
        self.assertEqual(data_dir(home,'linux',{}),home/'.local/share/ai-memory')
        self.assertEqual(data_dir(home,'win32',{}),home/'AppData/Local/ai-memory')
        for platform,key in [('linux','XDG_DATA_HOME'),('win32','LOCALAPPDATA')]:
            self.assertEqual(data_dir(home,platform,{key:str(home)}),home/'ai-memory')
        self.assertEqual(data_dir(home,'linux',{'SHIYI_HOME':str(home/'custom')}),home/'custom')

    def test_project_paths(self):
        expected=r'c:\users\张 三\proj'
        for path in [r'C:\Users\张 三\Proj',r'\\?\C:\Users\张 三\Proj', 'file:///c%3A/Users/张%20三/Proj/', 'C:/Users/张 三/proj']:
            self.assertEqual(project_path(path),expected)
            self.assertEqual(_workspace(path),expected)
        self.assertEqual(project_path(r'\\NAS\Share\repo'),r'\\nas\share\repo')
        self.assertEqual(project_path('file:///work/Ab%20C/'),'/work/Ab C')
        for path in ['ssh://other/x','file://remote/work','relative','file:///abc%00']:
            self.assertEqual(project_path(path),'')
        with tempfile.TemporaryDirectory() as d,patch.multiple(storage,BASE=Path(d),DB=Path(d)/'db'):
            storage.init()
            call('save_memory',dict(project=r'C:\Users\张 三\Proj',title='题',body='内容'))
            self.assertEqual(call('search_memory',dict(project='c:/users/张 三/proj'))['total'],1)

    def test_generated_commands(self):
        exe=r'C:\Program Files\Python\python.exe'
        self.assertEqual(install.command_line([exe,'-B','a & b.py'],True),'"'+exe+'" -B "a & b.py"')
        self.assertIn('%%',services.unit_text(['/usr/bin/python3','/a%/web.py']))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch.multiple(install,CODEX=root/'.codex/config.toml',AGY=root/'.gemini/config/mcp_config.json'):
                files={p:blob for p,_,blob in install.config_changes(docker=exe)}
                self.assertIn(json.dumps(exe).encode(),files[install.CODEX])
                self.assertIn(b'\nargs = ',files[install.CODEX])
                args=json.loads(files[install.AGY])['mcpServers']['shiyi']['args']
                self.assertEqual(args[:3],['exec','-i','ai-memory'])
                self.assertEqual(args[-1],'/app/memory_mcp.py')

    def test_sparse_vectors(self):
        encode=portable_vectors.encode
        scores=portable_vectors.cosine(encode('database backup'),{
            'match':encode('请检查数据库备份'),'unrelated':encode('Windows 更新失败'),
            'old':b'\x00legacy'})
        self.assertGreater(scores['match'],0.2)
        self.assertNotIn('unrelated',scores)
        self.assertNotIn('old',scores)

    def test_portable_recall_retains_sharing(self):
        with tempfile.TemporaryDirectory() as d,patch.multiple(storage,BASE=Path(d),DB=Path(d)/'db'),patch('vectors.library',return_value=None):
            storage.init()
            item=dict(id='q',project='/code',version='1',
                load=lambda:[dict(role='user',text='如何进行数据库备份？',ts=100)])
            storage.sync(providers={'codex':lambda home:[item]})
            intelligence.maintain()
            self.assertEqual(storage.stats()['vectors'],1)
            self.assertTrue(intelligence.recall('database backup','/code'))
            storage.update_thread(dict(id=storage.identity('codex','q'),shared=False))
            self.assertFalse(intelligence.recall('database backup','/code'))
            intelligence.maintain()
            self.assertEqual(storage.stats()['vectors'],0)

    def test_read_only_allowlist(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'.codex/sessions').mkdir(parents=True)
            for name in ['auth.json','config.toml','state_5.sqlite','session_index.jsonl']:
                (root/'.codex'/name).touch()
            mounts=list(docker_sources.mounts(root))
            self.assertEqual(len(mounts),3)
            self.assertTrue(all(x['read_only'] for x in mounts))
            self.assertNotIn('auth.json',str(mounts))

    def test_isolated_installer_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,HOME=d,USERPROFILE=d,LOCALAPPDATA=d,XDG_DATA_HOME=d,PYTHONUTF8='1')
            for k in ('SHIYI_HOME','AI_MEMORY_HISTORY_HOME'):
                env.pop(k,None)
            if hasattr(os,'geteuid') and os.geteuid()==0:
                self.skipTest('user install requires a non-root account')
            def run(*argv):
                result=subprocess.run([sys.executable,'-B',*argv],env=env,capture_output=True,timeout=25)
                self.assertEqual(result.returncode,0,result.stderr)
            run('install.py','--no-autostart','--check')
            self.assertFalse((Path(d)/'.codex').exists())
            run('install.py','--no-autostart')
            config=Path(d)/'.codex/config.toml'
            before=config.read_bytes()
            run('install.py','--no-autostart')
            self.assertEqual(config.read_bytes(),before)
            run('verify_hooks.py')
