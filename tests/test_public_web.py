"""Offline tests for the public-only reader and separate context transport."""
import contextlib
import ipaddress
import socket
import unittest
from unittest.mock import patch

import chat_runner
import public_web as web


def address(ip):
    return socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)


class PublicWeb(unittest.TestCase):
    def test_explicit_links_only(self):
        question='查看 https://github.com/example/project 默认分支，以及 https://example.org/。'
        self.assertEqual(web.links(question),['https://api.github.com/repos/example/project','https://example.org/'])
        self.assertFalse(web.links('file:///demo http://localhost/ https://sample.local/a'))
        self.assertFalse(web.links('https://user:pass@example.net https://example.net/?token=private'))
        self.assertFalse(web.links('http://127.0.0.1/ https://example.org:4443/ http://[::1]/'))
        self.assertEqual(web.links('https://example.com/one https://example.com/two https://example.com/three'),
                         ['https://example.com/one','https://example.com/two'])

    def test_no_local_or_mixed_dns(self):
        for ip in ('127.0.0.1','192.168.0.1','10.0.0.1','169.254.1.1','::1','fe80::1','fc00::1',
                   '::ffff:127.0.0.1','224.0.0.1','0.0.0.0','100.64.0.1','198.18.0.1'):
            self.assertFalse(web.public(ipaddress.ip_address(ip)))
        with patch('socket.getaddrinfo',return_value=[address('1.1.1.1'),address('10.0.0.1')]):
            with self.assertRaises(ValueError):
                web.request('https://example.com/')
        with patch('socket.getaddrinfo',return_value=[address('1.1.1.1')]) as dns:
            with patch('socket.socket') as sock,patch('http.client.HTTPSConnection.request') as req:
                def connect(*args,**kwargs):
                    raise OSError()
                req.side_effect=connect
                with self.assertRaises(OSError):
                    web.request('https://example.com/')
                dns.assert_called_once()
                sock.assert_not_called()

    def test_redirect_checked_before_connection(self):
        request=web.request
        calls=[]
        def redirect(url):
            calls.append(url)
            if len(calls)==1:
                return 'https://127.0.0.1/',None
            return request(url)
        with patch.object(web,'request',side_effect=redirect),patch('socket.getaddrinfo') as dns:
            with self.assertRaises(ValueError):
                web.read('https://example.com/',lambda:True)
            dns.assert_not_called()
        with patch.object(web,'request',return_value=('http://example.com/',None)) as fetch:
            with self.assertRaises(ValueError):
                web.read('https://example.com/',lambda:True)
            fetch.assert_called_once()

    def test_safe_text_and_search_results(self):
        parser=web.Text(True)
        parser.feed('<a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2F">Title</a><script>secret</script>'
                    '<style>hidden</style><p>Visible</p><iframe>ignore</iframe>')
        self.assertEqual(parser.parts,['来源 https://example.org/','Title','Visible'])
        with patch.object(web,'read',return_value=('https://example.com/','sample')) as read:
            self.assertEqual(web.pages('question',lambda:True,'open data'),[('https://example.com/','sample')])
            self.assertEqual(read.call_args.args[0],'https://lite.duckduckgo.com/lite/?q=open+data')
        for query in ('key@example.org','api_key=private','https://example.org','x'*161):
            self.assertRaises(ValueError,web.search_query,query)

    def test_reference_data_never_enters_question(self):
        job=dict(source='codex',model='test',mode='start',question='原始问题',
                 context=dict(recent=[['user','上次的问题']],related=[dict(memory='隐私记录')]))
        def transport(cli,cwd,task,prompt,emit,active):
            self.assertEqual(prompt,'原始问题')
            context=chat_runner.instructions(task)
            for value in ['上次的问题','隐私记录','页面文本']:
                self.assertIn(value,context)
            return '','test'
        with patch.object(web,'pages',return_value=[('https://example.org','页面文本')]) as reader,\
             patch('model_runner.logged_in',return_value=['cli']),patch.object(chat_runner,'codex',transport):
            result=chat_runner.run(job,lambda _:None,lambda:True)
            self.assertEqual(reader.call_args.args[0],job['question'])
            self.assertEqual(len(reader.call_args.args),2)
            self.assertNotIn('页面文本',str(result))
            self.assertTrue(result['web']['pages'][0]['ok'])

    def test_queries_are_scoped_to_current_user_input(self):
        self.assertEqual(web.keywords('Python latest release','Python 最新版本？'),'Python latest release')
        for q in ('我的私人代号','https://example.net','Python secret','',None,'x'*200):
            self.assertRaises(ValueError,web.keywords,q,'Python 最新版本？')
        for q in ('不要联网，Python 版本','Python 密码','Python user@example.org','Python /Users/secret'):
            self.assertRaises(ValueError,web.keywords,'Python',q)
        self.assertFalse(web.links('不要联网，解释 https://example.org'))
        self.assertTrue(web.relevant('Python latest release','来源 https://python.org/'))
        self.assertFalse(web.relevant('Python latest release','来源 https://example.org/ 其他主题'))

    def test_search_limits_and_failed_reads(self):
        job=dict(question='Python 版本',pages=[])
        with patch.object(web,'pages',return_value=[('https://example.org','')]) as pages:
            for _ in range(5):
                self.assertFalse(chat_runner.search_call(job,{'query':'Python'},lambda:True)['success'])
            self.assertEqual(pages.call_count,3)
            self.assertEqual(len(job['pages']),3)

    def codex_turn(self,tool=None,isolated=True):
        question='Python 目前的版本？'
        sent=[]
        @contextlib.contextmanager
        def channel(cmd,cwd,active):
            info=dict(thread=dict(id='thread'),sandbox={'type':'readOnly'},modelProvider='openai',
                      model='sample',isolatedDynamicTools=isolated)
            events=[dict(id=1,result={}),dict(id=3,result=info),dict(id=4,result={})]
            if tool:
                events.append(dict(id=12,method='item/tool/call',params=dict(
                    threadId='thread',tool=tool,arguments={'query':'Python latest release'})))
            events.extend([dict(method='item/completed',params=dict(threadId='thread',
                                  item=dict(type='agentMessage',text='原始回复'))),
                           dict(method='turn/completed',params=dict(threadId='thread',turn={'status':'completed'}))])
            yield sent.append,iter(events)
        job=dict(source='codex',mode='start',model='sample',question=question,
                 context=dict(related=[dict(memory='私人代号')]))
        with patch.object(chat_runner,'channel',channel),patch('model_runner.logged_in',return_value=['cli']),\
             patch.object(web,'read',return_value=('https://example.org','公开摘要')) as fetch:
            output=chat_runner.run(job,lambda _:None,lambda:True)
        self.assertEqual(output['answer'],'原始回复')
        self.assertFalse(output['native'])
        self.assertNotIn('公开摘要',str(output))
        start=sent[2]['params']
        self.assertTrue(start['ephemeral'] and start['isolatedDynamicTools'])
        self.assertEqual(start['environments'],[])
        self.assertEqual([x['name'] for x in start['dynamicTools']],['search_public_web'])
        self.assertEqual(sent[3]['params']['input'][0]['text'],question)
        if tool:
            fetch.assert_called_once()
            self.assertNotIn('私人代号',str(fetch.call_args))
            self.assertEqual(sent[-1]['result']['contentItems'][0]['text'],'公开摘要')
            self.assertTrue(output['web']['pages'][0]['ok'])
        else:
            fetch.assert_not_called()
            self.assertNotIn('web',output)

    def test_model_controls_search(self):
        self.codex_turn()
        self.codex_turn('search_public_web')

    def test_fail_closed_on_unknown_tool_or_missing_isolation(self):
        self.assertRaises(chat_runner.RunnerError,self.codex_turn,'run_command')
        self.assertRaises(chat_runner.RunnerError,self.codex_turn,None,False)
