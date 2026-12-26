"""Offline account snapshots and worker transport with synthetic data."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock,patch

import chat_runner
import chat_store
import chat_worker
import model_runner
import quota
import storage


class Limits(unittest.TestCase):
    def setUp(self):
        self.enter(patch.object(model_runner,'executable',return_value=['mock']))
        self.enter(patch('desktop_bridge.online',return_value=False))

    def enter(self,mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def codex(self,*answers):
        rpc=Mock(side_effect=answers)
        server=self.enter(patch.object(chat_runner,'server'))
        server.return_value.__enter__.return_value=(rpc,)
        return rpc

    def test_codex_reads_only_account_and_limits_once(self):
        group=dict(limitId='codex',primary=dict(windowDurationMins=300,usedPercent=100,resetsAt=1950000000),
                   secondary=dict(windowDurationMins=10080,usedPercent=34),credits=dict(balance='123private'))
        rpc=self.codex(dict(account=dict(type='chatgpt',email='private@example.test')),
                       dict(ordinaryUsageAllowed=False,rateLimits=group,rateLimitsByLimitId={'codex':group}))
        r=quota.read('codex')
        self.assertEqual([c.args[0] for c in rpc.call_args_list],['account/read','account/rateLimits/read'])
        self.assertEqual(r['login'],'in')
        self.assertTrue(r['blocked'])
        self.assertEqual([(w['period'],w['remaining'],w['reset']) for w in r['windows']],
                         [('5 小时',0,1950000000),('每周',66,None)])
        self.assertNotIn('private',str(r))

    def test_codex_out_no_usage(self):
        rpc=self.codex(dict(account=None))
        self.assertEqual(quota.read('codex')['login'],'out')
        rpc.assert_called_once()

    def test_no_estimates_when_usage_fails(self):
        self.codex(dict(account=dict(type='chatgpt')),chat_runner.Stopped())
        self.assertEqual(quota.read('codex'),dict(login='in',windows=[]))
        self.assertFalse(quota.codex_limits(dict(rateLimits=dict(primary=dict(usedPercent=-5),
                                                              secondary=dict(usedPercent=None)))))

    def test_agy_group_and_missing_reset(self):
        buckets=[dict(id='gemini-5h',window='5h',remaining_fraction=.125,reset_time='2030-01-01T00:00:00Z'),
                 dict(id='gemini-weekly',window='weekly',remaining_fraction=0),
                 dict(remaining_fraction=None),dict(remaining_fraction=True),dict(remaining_fraction=1.2)]
        data=dict(status='SUCCESS',response='private',command=dict(name='usage',data=dict(groups=[
            dict(name='Gemini Models',description='private',buckets=buckets),
            dict(name='Other models',buckets=[dict(remaining_fraction=1,window='daily')])])))
        with patch.object(model_runner,'communicate',side_effect=[b'Google OAuth',json.dumps(data).encode()]) as run:
            r=quota.read('antigravity')
        self.assertEqual([c.args[0][1:] for c in run.call_args_list],[['login','--status'],['usage','--json']])
        self.assertEqual(r['login'],'in')
        self.assertFalse(r['desktop'])
        self.assertNotIn('private',str(r))
        self.assertEqual([(w['primary'],w['remaining'],w['reset']) for w in r['windows']],
                         [(True,12.5,1893456000),(True,0,None),(False,100,None)])

    def test_missing_login_and_unknown_errors(self):
        for exc,status in [(model_runner.LoginRequired,'out'),(model_runner.UnsupportedLogin,'other'),
                           (model_runner.RunnerError,'unknown')]:
            with patch.object(model_runner,'logged_in',side_effect=exc('secret')):
                r=quota.read('antigravity')
                self.assertEqual(r['login'],status)
                self.assertNotIn('secret',str(r))
        with patch.object(model_runner,'executable',return_value=[]):
            self.assertEqual(quota.read('codex')['login'],'missing')


class Cache(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)
        store=patch.multiple(storage,BASE=folder,DB=folder/'local.sqlite')
        store.start()
        self.addCleanup(store.stop)
        storage.init()

    def test_one_query_per_service_and_no_model_calls(self):
        quota.refresh()
        quota.refresh(force=True)
        def query(source):
            return dict(login='in',windows=[])
        with patch.object(quota,'read',side_effect=query) as read,patch.object(chat_runner,'run') as run:
            for _ in range(2):
                self.assertTrue(chat_worker.cycle(chat_worker.local))
            quota.refresh(force=True)
            self.assertFalse(chat_worker.cycle(chat_worker.local))
            run.assert_not_called()
            self.assertEqual(read.call_count,2)
        data=quota.overview()['sources']
        self.assertEqual(set(data),set(storage.SOURCES))
        self.assertFalse(any(item['pending'] for item in data.values()))
        with storage.connect() as db:
            for table in ('web_turns','ai_calls','web_chats'):
                self.assertFalse(db.execute('SELECT 1 FROM '+table).fetchone())

    def test_native_limits_run_outside_chat_queue(self):
        jobs=quota.refresh(local=True)
        self.assertEqual(len(jobs),2)
        self.assertFalse(quota.refresh(local=True,force=True))
        self.assertIsNone(chat_store.claim())
        with patch.object(quota,'read',return_value=dict(login='in',windows=[])):
            for job in jobs:
                chat_worker.check_limits(chat_worker.local,job)
        self.assertEqual(quota.overview()['sources']['codex']['login'],'in')

    def test_invalid_request(self):
        self.assertRaises(ValueError,quota.refresh,'unknown')
        self.assertRaises(ValueError,quota.refresh,'codex','true')

    def test_late_results_and_expired_windows(self):
        start=time.time()
        quota.refresh('codex')
        old=chat_store.claim()
        with patch('time.time',return_value=start+120):
            self.assertTrue(quota.overview()['sources']['codex']['timeout'])
            quota.refresh('codex')
            new=chat_store.claim()
            result=dict(login='in',windows=[dict(reset=start+135,remaining=0)])
            self.assertFalse(chat_store.report(dict(old,result=result)))
            self.assertTrue(chat_store.report(dict(new,result=result)))
        with patch('time.time',return_value=start+136):
            quota.refresh('codex')
            self.assertTrue(quota.overview()['sources']['codex']['pending'])
        with patch('time.time',return_value=start+400):
            self.assertEqual(quota.overview()['sources']['codex']['windows'],[])
