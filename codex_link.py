"""Per-run local Codex App Server. A native TUI can join its private Unix socket."""
import base64
import contextlib
import hashlib
import json
import os
import queue
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import model_runner
from model_runner import RunnerError

TIMEOUT=900
FAILED='Codex 连接中断，请先在客户端核对本轮状态'


class Stopped(Exception):
    pass


def frame(sock,data,opcode=1):
    # RFC 6455 client frames are masked, including on Unix sockets.
    n=len(data)
    size=bytes([n|128]) if n<126 else (struct.pack('!BH',254,n) if n<65536 else struct.pack('!BQ',255,n))
    mask=os.urandom(4)
    sock.sendall(bytes([128|opcode])+size+mask+bytes(b^mask[i%4] for i,b in enumerate(data)))


def upgrade(sock,fp):
    key=base64.b64encode(os.urandom(16))
    sock.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                 b'Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: '+key+b'\r\n\r\n')
    if not fp.readline(4096).startswith(b'HTTP/1.1 101 '):
        raise RunnerError(FAILED)
    accept=base64.b64encode(hashlib.sha1(key+b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
    verified=False
    for _ in range(64):
        line=fp.readline(4096)
        if line==b'\r\n' and verified:
            return
        if line.lower().startswith(b'sec-websocket-accept:'):
            verified=line.partition(b':')[2].strip()==accept
    raise RunnerError(FAILED)


def frames(sock,fp,lock):
    chunks=bytearray()
    while True:
        header=fp.read(2)
        if len(header)!=2:
            return
        flag,n=header
        opcode=flag&15
        if opcode==8 or n&128 or flag&112:
            return
        if n>=126:
            n=int.from_bytes(fp.read(2 if n==126 else 8),'big')
        if n+len(chunks)>16*1024*1024:
            return
        data=fp.read(n)
        if len(data)!=n:
            return
        if opcode==9:
            with lock:
                frame(sock,data,10)
        elif opcode in (0,1):
            chunks.extend(data)
            if flag&128:
                yield bytes(chunks)
                chunks.clear()


@contextlib.contextmanager
def channel(cli,cwd,active):
    with contextlib.ExitStack() as stack:
        unix=os.name!='nt'
        path=''
        if unix:
            folder=stack.enter_context(tempfile.TemporaryDirectory(prefix='ai-memory-',dir='/tmp'))
            path=folder+'/codex.sock'
        cmd=cli+['app-server','--forced-login-method','chatgpt','-c','web_search="live"']
        cmd+=['--listen','unix://'+path] if unix else ['--stdio']
        proc=subprocess.Popen(cmd,cwd=cwd,env=model_runner.environment(),start_new_session=unix,
                              stdin=subprocess.DEVNULL if unix else subprocess.PIPE,
                              stdout=subprocess.DEVNULL if unix else subprocess.PIPE,stderr=subprocess.DEVNULL)
        def stop():
            if proc.poll() is None:
                with contextlib.suppress(OSError):
                    proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    if unix:
                        os.killpg(proc.pid,signal.SIGKILL)
                    else:
                        proc.kill()
                    proc.wait(timeout=4)
        stack.callback(stop)
        lock=threading.Lock()
        if unix:
            sock=stack.enter_context(socket.socket(socket.AF_UNIX,socket.SOCK_STREAM))
            sock.settimeout(10)
            for _ in range(200):
                if not active():
                    raise Stopped()
                if proc.poll() is not None:
                    raise RunnerError(FAILED)
                if Path(path).exists():
                    break
                time.sleep(.05)
            sock.connect(path)
            fp=stack.enter_context(sock.makefile('rb'))
            upgrade(sock,fp)
            sock.settimeout(None)
            stream=frames(sock,fp,lock)
        else:
            stream=stack.enter_context(proc.stdout)
            stack.enter_context(proc.stdin)
        inbox=queue.Queue()
        def pump():
            try:
                for raw in stream:
                    if raw.startswith(b'{'):
                        inbox.put(raw)
            except (OSError,ValueError):
                pass
            finally:
                inbox.put(None)
        reader=threading.Thread(target=pump,daemon=True)
        reader.start()
        def send(packet):
            data=json.dumps(packet).encode()
            with lock:
                if unix:
                    frame(sock,data)
                else:
                    proc.stdin.write(data+b'\n')
                    proc.stdin.flush()
        def events():
            deadline=time.monotonic()+TIMEOUT
            check=0
            while time.monotonic()<deadline:
                if time.monotonic()>=check:
                    if not active():
                        raise Stopped()
                    check=time.monotonic()+.4
                try:
                    raw=inbox.get(timeout=.25)
                except queue.Empty:
                    continue
                if raw is None:
                    raise RunnerError(FAILED)
                yield json.loads(raw)
            raise RunnerError('等待客户端超时，请在客户端核对进度')
        try:
            yield send,events(),path
        finally:
            if unix:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
            stop()
            reader.join(timeout=2)
