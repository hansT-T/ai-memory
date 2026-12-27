"""Local-only web service and incremental indexing worker."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
from urllib.parse import parse_qs, urlsplit

import attachments
import storage
import intelligence
import ai_jobs
import memory_layers
import chat_store
import quota
import chat_worker
import time

PORT=17863
STATIC=Path(__file__).resolve().parent/'static'
ASSETS={'/quota.js':('quota.js','text/javascript'),'/quota.css':('quota.css','text/css'),
        '/chat':('chat.html','text/html'),'/chat.js':('chat.js','text/javascript'),
        '/chat.css':('chat.css','text/css'),'/markdown.js':('markdown.js','text/javascript'),
        '/ai':('ai.html','text/html'),'/ai.js':('ai.js','text/javascript'),'/ai.css':('ai.css','text/css'),
        '/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),
        '/style.css':('style.css','text/css'),'/mark.svg':('mark.svg','image/svg+xml')}
busy = threading.Lock()
failure = None

def index():
    global failure
    try:
        storage.sync()
        intelligence.maintain()
        with storage.connect() as db:
            ai_jobs.enqueue_due(db)
        ai_jobs.wake.set()
        failure = None
    except Exception as exc:
        failure = '同步失败 ('+type(exc).__name__+')'
        print(failure, file=sys.stderr, flush=True)
    finally:
        busy.release()

def start_index():
    if busy.acquire(blocking=False):
        threading.Thread(target=index,daemon=True).start()

def periodic():
    while True:
        start_index()
        threading.Event().wait(60)

class Handler(BaseHTTPRequestHandler):
    server_version='ai-memory'
    sys_version=''
    timeout=10

    def log_message(self,*args):
        # No URL, search term, project or conversation content in service logs.
        pass

    def reply(self,code,data,mime='application/json'):
        if not isinstance(data,bytes):
            data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Cache-Control','no-store')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; img-src 'self' blob:; connect-src 'self'")
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle(self):
        access = getattr(self.server, 'tailnet', None)
        try:
            self.remote_hosts = access.hosts(self.rfile) if access else None
            if access and not self.remote_hosts:
                return
            super().handle()
        except (ConnectionError, TimeoutError):
            return

    def dispatch(self):
        port=self.server.server_port
        host=self.headers.get('Host','')
        hosts = self.remote_hosts
        if hosts is None:
            hosts = ('127.0.0.1:'+str(port),'localhost:'+str(port))
        if len(self.headers.get_all('Host', [])) != 1 or host not in hosts:
            return self.reply(403,{'error':'访问地址未授权'})
        origin=self.headers.get('Origin')
        if (len(self.headers.get_all('Origin', [])) > 1
                or (origin is not None and origin!='http://'+host)
                or self.headers.get('Sec-Fetch-Site','') not in ('','none','same-origin')):
            return self.reply(403,{'error':'来源不受信任'})
        url=urlsplit(self.path)
        path=url.path
        if self.command=='POST':
            if self.headers.get('X-Requested-With')!='local-memory' or self.headers.get_content_type()!='application/json':
                return self.reply(403,{'error':'请求格式不受支持'})
            size=int(self.headers.get('Content-Length','0'))
            if size<1 or size>(attachments.MAX_BODY if path=='/api/chat/send' else 512000):
                return self.reply(413,{'error':'内容过长或为空'})
            body=json.loads(self.rfile.read(size))
            if not isinstance(body,dict):
                raise ValueError('请求内容错误')
            if path=='/api/quota':
                local=os.environ.get('AI_MEMORY_EXTERNAL_WORKER')!='1'
                for job in quota.refresh(body.get('source'),body.get('force',False),local=local):
                    chat_worker.start_limits(chat_worker.local,job)
                return self.reply(200,quota.overview())
            if path=='/api/chat/file':
                return self.reply(200,chat_store.download(body.get('chat'),body.get('id')),'application/octet-stream')
            if path=='/api/chat/send' and body.get('op')!='send':
                raise ValueError('此接口仅支持发送消息')
            if path in ('/api/chat','/api/chat/send'):
                result=chat_store.action(body)
                chat_worker.wake.set()
                return self.reply(200,result)
            if path=='/api/ai':
                return self.reply(200,ai_jobs.action(body))
            if path=='/api/thread':
                return self.reply(200,storage.update_thread(body))
            if path=='/api/memory':
                return self.reply(200,storage.edit_memory(body))
            if path=='/api/options':
                return self.reply(200,storage.configure(body))
            if path=='/api/sync':
                start_index()
                return self.reply(200,{'ok':True})
        elif path in ASSETS:
            name,mime=ASSETS[path]
            return self.reply(200,(STATIC/name).read_bytes(),mime)
        else:
            args={k:v[-1] for k,v in parse_qs(url.query,keep_blank_values=True,max_num_fields=16).items()}
            if path=='/api/quota':
                return self.reply(200,quota.overview())
            if path=='/api/chat':
                if args.get('id'):
                    return self.reply(200,chat_store.detail(args['id']))
                return self.reply(200,dict(chat_store.overview(args.get('q','')),
                    external=os.environ.get('AI_MEMORY_EXTERNAL_WORKER')=='1'))
            if path=='/api/chat/events':
                return self.events(args.get('turn',''))
            if path=='/api/progress':
                with storage.connect() as db:
                    project=storage.string(args.get('project',''),4096)
                    return self.reply(200,memory_layers.progress(db,project))
            if path=='/api/ai':
                return self.reply(200,ai_jobs.dashboard())
            if path=='/api/status':
                d=storage.stats()
                if failure:
                    d['errors'].append(failure)
                return self.reply(200,dict(d,syncing=busy.locked()))
            if path=='/api/threads':
                return self.reply(200,storage.threads(args,mcp=args.get('shared')=='1'))
            if path=='/api/thread':
                if 'limit' in args:
                    return self.reply(200,storage.thread_page(args))
                return self.reply(200,storage.thread(args.get('id','')))
            if path=='/api/memories':
                return self.reply(200,storage.memories(args))
        self.reply(404,{'error':'找不到页面'})

    def events(self,turn):
        row=chat_store.progress(turn)
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        before=last_state=None
        last=0
        while True:
            answer=row['answer']
            state=(row['status'],row['error'],row['mode'])
            if answer!=before or state!=last_state or row['status'] not in chat_store.ACTIVE or time.monotonic()-last>5:
                offset=len(before.encode('utf-16-le'))//2 if before and answer.startswith(before) else 0
                chunk=answer[len(before):] if offset else answer
                data=dict(status=row['status'],offset=offset,text=chunk,error=row['error'],mode=row['mode'])
                self.wfile.write(('data: '+json.dumps(data)+'\n\n').encode())
                self.wfile.flush()
                last_state=state
                before=answer
                last=time.monotonic()
            if row['status'] not in chat_store.ACTIVE:
                return
            time.sleep(.14)
            try:
                row=chat_store.progress(turn)
            except ValueError:
                return

    def do_GET(self):
        try:
            self.dispatch()
        except (ConnectionError, TimeoutError):
            return
        except KeyError as exc:
            self.reply(404,{'error':exc.args[0]})
        except (ValueError,TypeError,RecursionError) as exc:
            self.reply(400,{'error':str(exc)[:100] if isinstance(exc,ValueError) else '请求格式错误'})
        except (OSError,sqlite3.Error):
            self.reply(500,{'error':'本地数据访问失败，请重试'})

    do_POST=do_GET

def serve(host='127.0.0.1', port=PORT):
    os.umask(0o077)
    with ThreadingHTTPServer((host,port),Handler) as srv:
        storage.init()
        print('ai-memory http://127.0.0.1:%d/' % srv.server_port, flush=True)
        threading.Thread(target=periodic,daemon=True).start()
        if os.environ.get('AI_MEMORY_EXTERNAL_WORKER')!='1':
            threading.Thread(target=ai_jobs.worker,daemon=True).start()
            threading.Thread(target=chat_worker.worker,daemon=True).start()
        access = contextlib.nullcontext()
        if host == '127.0.0.1':
            import tailnet
            access = tailnet.monitor(Handler, srv.server_port)
        with access:
            srv.serve_forever()

if __name__=='__main__':
    serve()
