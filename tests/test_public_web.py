"""Offline tests for the public-only reader and separate context transport."""
import base64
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
        url=base64.urlsafe_b64encode(b'https://example.org/').decode()
        parser.feed('<h2><a href="/ck/a?u=a1'+url+'">Title</a></h2><script>secret</script>'
                    '<style>hidden</style><p>Visible</p><iframe>ignore</iframe>')
        self.assertEqual(parser.parts,['来源 https://example.org/','Title','Visible'])
        with patch.object(web,'read',return_value=('https://example.com/','sample')) as read:
            self.assertEqual(web.pages('question',lambda:True,'open data'),[('https://example.com/','sample')])
            self.assertEqual(read.call_args.args[0],'https://www.bing.com/search?q=open+data')
        for query in ('key@example.org','api_key=private','https://example.org','x'*161):
            self.assertRaises(ValueError,web.search_query,query)

    def test_reference_data_never_enters_question(self):
        job=dict(source='codex',model='test',mode='start',question='原始问题',query='公开词',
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
            self.assertEqual(reader.call_args.args[2],job['query'])
            self.assertNotIn('页面文本',str(result))
            self.assertTrue(result['web']['pages'][0]['ok'])
