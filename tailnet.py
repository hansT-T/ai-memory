"""Opt-in, owner-only Tailscale Serve ingress for the native web service."""
import argparse
import contextlib
import hashlib
from http.server import ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from runtime_paths import data_dir

CONFIG = data_dir() / 'tailscale.owner'
SIGNATURE = b'\r\n\r\n\0\r\nQUIT\n'


def executable():
    app = Path('/Applications/Tailscale.app/Contents/MacOS/Tailscale')
    if sys.platform == 'darwin' and app.is_file():
        return str(app)
    cli = shutil.which('tailscale', path=os.pathsep.join(
        [os.environ.get('PATH', ''), '/usr/local/bin', '/opt/homebrew/bin', '/usr/bin']))
    if not cli:
        raise ValueError('未找到 Tailscale CLI')
    return cli


def cli_env():
    # With no terminal (e.g. launchd), the macOS app otherwise opens its GUI.
    return dict(os.environ, TAILSCALE_BE_CLI='1')


def read_cli(*args):
    data = subprocess.check_output([executable(), *args, '--json'], stdin=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=cli_env(), timeout=5)
    return json.loads(data)


def network(status):
    node = status['Self']
    owner = node['UserID']
    if (status['BackendState'] != 'Running' or not node.get('Online') or not node.get('ID')
            or not owner or node.get('Tags') or node.get('Expired')):
        raise ValueError('请先在本机登录 Tailscale，并使用未打标签的个人设备')
    pin = hashlib.sha256(f"{node['ID']}:{owner}".encode()).hexdigest()
    addresses = {ipaddress.ip_address(ip) for ip in node['TailscaleIPs']}
    hosts = {str(ip) if ip.version == 4 else f'[{ip}]' for ip in addresses}
    name = node.get('DNSName', '').rstrip('.').lower()
    if re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', name):
        hosts.update([name, name.partition('.')[0]])
    allowed = addresses.copy()
    for peer in (status.get('Peer') or {}).values():
        if (peer.get('UserID') == owner and not peer.get('Tags')
                and not peer.get('Expired') and not peer.get('ShareeNode')):
            # Never authorize advertised subnet routes or a whole CGNAT prefix.
            allowed.update(ipaddress.ip_address(ip) for ip in peer.get('TailscaleIPs') or [])
    return pin, hosts, allowed


def configured():
    try:
        pin = CONFIG.read_text(encoding='ascii').strip()
        return pin if re.fullmatch('[0-9a-f]{64}', pin) else ''
    except (OSError, UnicodeError):
        return ''


def source(stream):
    # Tailscale Serve prepends a PROXY v2 header. Only the separate loopback
    # listener accepts this protocol. HTTP headers never supply the client IP.
    header = stream.read(16)
    if len(header) != 16 or header[:12] != SIGNATURE or header[12] != 0x21:
        return None
    width = {0x11: 4, 0x21: 16}.get(header[13])
    size = int.from_bytes(header[14:], 'big')
    if not width or not 2 * width + 4 <= size <= 1024:
        return None
    body = stream.read(size)
    if len(body) != size:
        return None
    return ipaddress.ip_address(body[:width])


class Access:
    def __init__(self, pin, port):
        self.pin = pin
        self.port = port
        self.lock = threading.Lock()
        self.until = 0

    def hosts(self, stream):
        ip = source(stream)
        if not ip or configured() != self.pin:
            return set()
        with self.lock:
            if time.monotonic() >= self.until:
                self.allowed = self.names = set()
                try:
                    pin, hosts, allowed = network(read_cli('status'))
                    if pin == self.pin:
                        self.allowed = allowed
                        self.names = {f'{h}:{self.port}' for h in hosts}
                except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
                    pass
                self.until = time.monotonic() + 3
            return self.names if ip in self.allowed else set()


def busy(config, port):
    if str(port) in (config.get('TCP') or {}):
        return True
    return any(busy(v, port) for v in (config.get('Foreground') or {}).values())


def relay(handler, port, pin, stop):
    if network(read_cli('status'))[0] != pin:
        raise ValueError('设备或账号已变更')
    if busy(read_cli('serve', 'status'), port):
        raise ValueError('Tailscale 端口已被使用')
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        server.tailnet = Access(pin, port)
        server.timeout = 1
        cmd = [executable(), 'serve', f'--tcp={port}', '--proxy-protocol=2',
               f'tcp://127.0.0.1:{server.server_port}']
        # Foreground config belongs to this process and is removed on exit.
        # Never reset other Serve routes or enable public Funnel.
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=cli_env())
        try:
            while proc.poll() is None and not stop.is_set() and configured() == pin:
                server.handle_request()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def watch(handler, port, stop):
    warned = False
    while not stop.is_set():
        pin = configured()
        if pin:
            try:
                relay(handler, port, pin, stop)
                warned = False
            except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
                if not warned:
                    print('Tailscale 入口未启动，请检查账号、网络和端口占用', file=sys.stderr, flush=True)
                    warned = True
        stop.wait(10 if pin else 2)


@contextlib.contextmanager
def monitor(handler, port):
    stop = threading.Event()
    worker = threading.Thread(target=watch, args=(handler, port, stop), daemon=True)
    # On service shutdown, close our foreground Serve session too.
    def terminate(*_):
        raise SystemExit(0)
    manage_signal = (threading.current_thread() is threading.main_thread()
                     and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL)
    if manage_signal:
        signal.signal(signal.SIGTERM, terminate)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=6)
        if manage_signal:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)


def main():
    parser = argparse.ArgumentParser(description='ai-memory Tailscale access')
    parser.add_argument('action', choices=('enable', 'disable', 'status'))
    args = parser.parse_args()
    if args.action == 'disable':
        CONFIG.unlink(missing_ok=True)
        print('已关闭 ai-memory 的 Tailscale 访问')
        return
    status = read_cli('status')
    pin, _, _ = network(status)
    if args.action == 'enable':
        if configured() and configured() != pin:
            raise ValueError('已绑定其他设备或账号，请先 disable')
        CONFIG.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not CONFIG.exists():
            with CONFIG.open('x', encoding='ascii') as out:
                out.write(pin)
        if configured() != pin:
            raise ValueError('配置不可用，请先 disable 后再启用')
    if configured() != pin:
        print('本设备未启用 ai-memory 的 Tailscale 访问')
        return
    addr = next(ip for ip in status['Self']['TailscaleIPs'] if ':' not in ip)
    print(f'已配置仅同账号设备可访问。默认地址 http://{addr}:17863/chat')
    print('需保持原生服务运行。用 tailscale serve status --json 检查 Foreground 下的转发。')


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc) if isinstance(exc, ValueError) else '无法连接 Tailscale，请核对客户端状态和配置目录')
