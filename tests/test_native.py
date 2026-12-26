"""Test only local fixtures, never a real account or desktop."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch,Mock

import chat_runner as runner
import codex_link
import desktop_bridge as bridge
import model_runner
import install

SID='917bd111-2e6c-46e6-9000-ee3fde5c0796'
OTHER='564efa16-220a-4e66-bc63-c77188cdd124'


class Native(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.enter(patch.object(runner,'data_dir',return_value=self.base))
        self.enter(patch.multiple(bridge,ROOT=self.base/'desktop',BRAIN=self.base/'brain'))
        self.enter(patch.object(model_runner,'logged_in',return_value=['fake']))
        self.job=dict(mode='start',source='codex',model='sample',question='  QUESTION\n',native='',
                      context={'recent':[['antigravity','old answer']]})
        self.sent=[]
        self.notices=[]
        self.updates=[]

    def enter(self,mock):
        mock.start()
        self.addCleanup(mock.stop)

    def play(self,events,path='/tmp/fake/test.sock'):
        @contextlib.contextmanager
        def channel(cmd,cwd,active):
            yield self.sent.append,iter(events),path
        self.enter(patch.object(runner,'channel',channel))

    def turn(self,extra=(),path='/tmp/fake/test.sock'):
        info=dict(thread=dict(id=SID),model='sample',modelProvider='openai')
        self.play([dict(id=1,result={}),dict(id=2,result=info),dict(id=3,result={'turn':{'id':'one'}}),
            *extra,dict(method='item/agentMessage/delta',params=dict(threadId=SID,turnId='one',delta='OK')),
            dict(method='turn/completed',params=dict(threadId=SID,turn=dict(id='one',status='completed')))],path)
        return runner.run(dict(self.job,notice=self.notices.append),self.updates.append,lambda:True)

    def test_native_policy_and_context(self):
        self.assertEqual(self.turn(),dict(native=SID,answer='OK'))
        self.assertEqual(self.sent[2]['method'],'thread/start')
        for packet in self.sent[2:]:
            for opt in ['ephemeral','isolatedDynamicTools','dynamicTools','baseInstructions','developerInstructions',
                        'sandboxPolicy','sandbox','approvalPolicy','config']:
                self.assertNotIn(opt,packet['params'])
        args=self.sent[3]['params']
        self.assertEqual(args['input'][0]['text'],self.job['question'])
        self.assertIn('old answer',args['additionalContext']['ai_memory']['value'])

    def test_resume_native_model_and_stream(self):
        self.job.update(mode='resume',native=SID,effort='high')
        reply=self.turn([dict(method='item/started',params=dict(threadId=SID,item={'type':'webSearch'})),
                         dict(method='item/agentMessage/delta',params=dict(threadId=OTHER,delta='foreign')),
                         dict(method='item/agentMessage/delta',params=dict(threadId=SID,turnId='other',delta='foreign'))])
        self.assertEqual(self.sent[2]['method'],'thread/resume')
        self.assertEqual(self.sent[2]['params']['threadId'],SID)
        self.assertEqual(self.sent[3]['params']['effort'],'high')
        self.assertTrue(reply['web']['searched'])
        self.assertEqual(self.updates,['OK'])

    def test_approval_only_resolved_by_native_client(self):
        self.turn([dict(id=17,method='item/fileChange/requestApproval',params=dict(threadId=SID,turnId='one')),
                   dict(method='serverRequest/resolved',params=dict(threadId=SID,requestId=17))])
        self.assertIn('codex --remote unix://',self.notices[0])
        self.assertEqual(self.notices[1],'')
        self.assertFalse(any(p.get('id')==17 for p in self.sent))

    def test_no_approval_channel_no_grant(self):
        with self.assertRaises(runner.RunnerError):
            self.turn([dict(id=11,method='item/commandExecution/requestApproval',params=dict(threadId=SID))],path='')
        self.assertFalse(any(p.get('id')==11 for p in self.sent))

    def test_models(self):
        self.play([dict(id=1,result={}),dict(id=2,result=dict(data=[
             dict(model='one',displayName='Visible',supportedReasoningEfforts=[{'reasoningEffort':'low'}]),
             dict(model='two',hidden=True)]))])
        self.assertEqual(runner.catalog('codex'),({'one':'Visible'},{'one':['low']}))
        self.assertEqual(self.sent[2]['method'],'model/list')
        models,levels=runner.catalog('antigravity',{'gemini-foo-high':'Test','--bad':'Test'})
        self.assertIn('pro',models)
        self.assertNotIn('--bad',models)
        self.assertEqual(levels['gemini-foo-high'],['high'])

    def test_agentapi_only(self):
        self.job.update(source='antigravity',model='gemini-4-neon-low')
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,stdout=SID.encode())) as run:
            self.assertEqual(bridge.invoke('agentapi',self.job),SID)
            args=run.call_args.args[0]
            self.assertEqual(args[1],'new-conversation')
            self.assertEqual(args[-1],self.job['question'])
            self.assertNotIn('old answer',str(args))
            self.job.update(native=SID,model='flash')
            self.assertEqual(bridge.invoke('agentapi',self.job),SID)
            args=run.call_args.args[0]
            self.assertIn('--as-user',args)
            self.assertIn('send-message',args)
            self.assertIn('--model=flash',args)
            self.assertEqual(args[-2:], [SID,self.job['question']])
            self.job.update(native='--bad')
            self.assertRaises(ValueError,bridge.invoke,'agentapi',self.job)

    def test_offline_never_runs_agy(self):
        self.job.update(source='antigravity')
        with patch('subprocess.run') as run:
            self.assertRaisesRegex(runner.RunnerError,'Antigravity',runner.run,self.job,print,lambda:True)
            run.assert_not_called()

    def test_hook_only_exact_match_once(self):
        with bridge.mailbox(True) as db:
            db.execute("""INSERT INTO requests(token,state,native,question,context,expires)
                       VALUES('token','sent',?,'test','history',?)""",(SID,time.time()+5))
        e=dict(conversationId=SID,hookEventName='PreInvocation',lastUserInput='test')
        self.assertFalse(bridge.hook(dict(e,conversationId=OTHER)))
        self.assertFalse(bridge.hook(dict(e,lastUserInput='other')))
        self.assertFalse(bridge.hook(dict(e,rootConversationId=OTHER)))
        self.assertIn('history',str(bridge.hook(e)))
        self.assertFalse(bridge.hook(e))
        self.assertFalse(bridge.hook(dict(e,hookEventName='Stop')))
        with bridge.mailbox() as db:
            self.assertEqual(db.execute('SELECT stopped FROM requests').fetchone()[0],1)

    def test_whole_sidecar_delivery(self):
        self.job.update(source='antigravity',model='pro')
        with bridge.mailbox(True) as db:
            db.execute('INSERT INTO pulse VALUES(1,?)',(time.time(),))
        def active():
            with patch.object(bridge,'invoke',return_value=SID) as call:
                bridge.dispatch('api')
                bridge.dispatch('api')
                call.assert_called_once()
            event=dict(conversationId=SID,hookEventName='PreInvocation',modelName='gemini-test',
                       lastUserInput='QUESTION')
            self.assertIn('old answer',str(bridge.hook(event)))
            logs=bridge.BRAIN/SID/'.system_generated/logs'
            logs.mkdir(parents=True)
            rows=[dict(type='USER_INPUT',content='QUESTION'),dict(type='SYSTEM_MESSAGE',content='private'),
                  dict(type='PLANNER_RESPONSE',content='Visible',thinking='hidden')]
            (logs/'transcript_full.jsonl').write_text('\n'.join(map(json.dumps,rows)),encoding='utf8')
            bridge.hook(dict(event,hookEventName='Stop'))
            return True
        answer=bridge.request(self.job,runner.references(self.job),self.updates.append,active)
        self.assertEqual(answer,(SID,'Visible'))
        self.assertEqual(self.job['actual'],'gemini-test')
        with bridge.mailbox() as db:
            self.assertFalse(db.execute('SELECT 1 FROM requests').fetchone())

    def test_unix_transport(self):
        sock=Mock()
        data=b'\x01\x02ab\x89\x01?\x80\x02cd\x88\x00'
        self.assertEqual(list(codex_link.frames(sock,io.BytesIO(data),threading.Lock())),[b'abcd'])
        self.assertEqual(sock.sendall.call_args.args[0][0],138)
        for n in (3,200,70000):
            codex_link.frame(sock,b'x'*n)
            raw=sock.sendall.call_args.args[0]
            mask=raw[-n-4:-n]
            self.assertEqual(bytes(x^mask[i%4] for i,x in enumerate(raw[-n:])),b'x'*n)

    def test_installer_preserves_desktop_preferences(self):
        cfg=self.base/'config.json'
        cfg.write_text('{"sidecars":{"existing":{"enabled":true}},"plugins":{"sample":true}}')
        with patch.object(install,'AGY',self.base/'mcp_config.json'):
            for path,old,new in install.desktop_changes():
                install.put(path,new,previous=old)
            self.assertFalse(list(install.desktop_changes()))
            payload=json.loads((self.base/'sidecars/ai-memory/sidecar.json').read_bytes())
            self.assertNotIn('agent_permissions',payload)
            current=json.loads(cfg.read_bytes())
            self.assertTrue(current['plugins']['sample'])
            self.assertTrue(current['sidecars']['existing']['enabled'])

    def conflict(self,*events,resume=None):
        self.job.update(mode='resume',native=SID,register=Mock(),notice=self.notices.append,
                        copy_context={'recent':[['user','full history']]})
        busy=dict(id=2,error={'code':-32600,'message':f'thread {SID} already has an active writer'})
        self.play([dict(id=1,result={}),resume or busy,*events])

    def opened(self,number,tid=OTHER,**thread):
        return dict(id=number,result=dict(thread=dict(id=tid,**thread),model='sample',modelProvider='openai'))

    def complete(self):
        return [dict(id=3,result={'turn':{'id':'one'}}),
                dict(method='item/agentMessage/delta',params=dict(threadId=OTHER,turnId='one',delta='OK')),
                dict(method='turn/completed',params=dict(threadId=OTHER,turn=dict(id='one',status='completed')))]

    def test_busy_writer_forks_once_with_delta(self):
        self.conflict(self.opened(5,forkedFromId=SID),*self.complete())
        result=runner.run(self.job,self.updates.append,lambda:True)
        self.assertEqual(result,dict(answer='OK',native=OTHER))
        self.assertEqual([r['method'] for r in self.sent[2:]],['thread/resume','thread/fork','turn/start'])
        self.assertTrue(self.sent[3]['params']['deferGoalContinuation'])
        self.assertEqual(self.sent[3]['params']['threadId'],SID)
        self.job['register'].assert_called_once_with(OTHER,'auto_fork')
        args=self.sent[-1]['params']
        self.assertEqual(args['threadId'],OTHER)
        self.assertEqual(args['input'][0]['text'],self.job['question'])
        self.assertIn('old answer',str(args['additionalContext']))
        self.assertNotIn('full history',str(args))
        self.assertNotIn(SID,str(self.notices))

    def test_active_thread_fork_unavailable_uses_copy(self):
        self.conflict(dict(id=5,error={'code':-32601,'message':'method not found'}),
                      self.opened(6),*self.complete(),resume=self.opened(2,SID,status=dict(type='active')))
        runner.run(self.job,self.updates.append,lambda:True)
        self.assertEqual([r['method'] for r in self.sent[2:]],
                         ['thread/resume','thread/fork','thread/start','turn/start'])
        self.job['register'].assert_called_once_with(OTHER,'auto_copy')
        self.assertNotIn('threadId',self.sent[4]['params'])
        self.assertNotIn('excludeTurns',self.sent[4]['params'])
        args=self.sent[-1]['params']
        self.assertEqual(args['input'][0]['text'],self.job['question'])
        self.assertIn('full history',str(args['additionalContext']))

    def test_cancel_before_fork(self):
        self.conflict()
        with self.assertRaises(runner.Stopped):
            runner.run(self.job,self.updates.append,Mock(side_effect=[True,False]))
        self.assertEqual(self.sent[-1]['method'],'thread/resume')

    def test_other_resume_failure_does_not_fork(self):
        self.conflict(resume=dict(id=2,error={'message':'unknown thread'}))
        with self.assertRaisesRegex(runner.RunnerError,'无法恢复'):
            runner.run(self.job,self.updates.append,lambda:True)
        self.assertEqual(self.sent[-1]['method'],'thread/resume')

    def test_ambiguous_or_denied_fork_never_copies(self):
        for events in [[],[dict(id=5,error={'message':'permission denied'})],
                       [self.opened(5,forkedFromId=OTHER)],[self.opened(5,SID)],
                       [dict(method='item/fileChange/requestApproval',id=55)]]:
            with self.subTest(events=events):
                self.sent.clear()
                self.conflict(*events)
                with self.assertRaises(runner.RunnerError):
                    runner.run(self.job,self.updates.append,lambda:True)
                self.assertEqual(self.sent[-1]['method'],'thread/fork')
                self.job['register'].assert_not_called()

    def test_manual_fork_never_switches_to_copy(self):
        self.conflict(resume=dict(id=2,error={'message':'unsupported'}))
        self.job['mode']='fork'
        with self.assertRaises(runner.RunnerError):
            runner.run(self.job,self.updates.append,lambda:True)
        self.assertEqual(self.sent[-1]['method'],'thread/fork')

    def test_no_retry_after_turn_start(self):
        self.conflict(self.opened(5),dict(id=3,error={'message':'already has an active writer'}))
        with self.assertRaises(runner.RunnerError):
            runner.run(self.job,self.updates.append,lambda:True)
        self.assertEqual([r['method'] for r in self.sent[2:]],['thread/resume','thread/fork','turn/start'])
