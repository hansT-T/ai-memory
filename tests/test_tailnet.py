"""No live Tailscale or user configuration required."""
from io import BytesIO
from ipaddress import ip_address
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tailnet


def fixture():
    return dict(BackendState='Running',
                Self=dict(ID='machine', UserID=10, Online=True, DNSName='mini.example.ts.net.',
                          TailscaleIPs=['100.70.4.1', 'fd7a:115c:a1e0::9']),
                Peer=dict(phone=dict(UserID=10, TailscaleIPs=['100.71.1.2', 'fd7a:115c:a1e0::1'],
                                     AllowedIPs=['0.0.0.0/0']),
                          other=dict(UserID=20, TailscaleIPs=['100.72.1.3']),
                          expired=dict(UserID=10, Expired=True, TailscaleIPs=['100.73.1.4']),
                          tagged=dict(UserID=10, Tags=['tag:server'], TailscaleIPs=['100.74.1.5'])))


def packet(addr):
    ip = ip_address(addr)
    family = 0x11 if ip.version == 4 else 0x21
    body = ip.packed * 2 + b'\xff\x01\xcc\x02'
    return tailnet.SIGNATURE + bytes([0x21, family, 0, len(body)]) + body


class TailnetTests(unittest.TestCase):
    def test_only_personal_addresses_of_owner(self):
        pin, hosts, allowed = tailnet.network(fixture())
        self.assertEqual({str(ip) for ip in allowed}, {
            '100.70.4.1', '100.71.1.2', 'fd7a:115c:a1e0::9', 'fd7a:115c:a1e0::1'})
        self.assertEqual(hosts, {'mini', 'mini.example.ts.net', '100.70.4.1', '[fd7a:115c:a1e0::9]'})
        for change in [dict(UserID=23), dict(ID='different')]:
            info = fixture()
            info['Self'].update(change)
            self.assertNotEqual(tailnet.network(info)[0], pin)
        for change in [dict(Online=False), dict(Tags=['tag:node']), dict(Expired=True)]:
            info = fixture()
            info['Self'].update(change)
            self.assertRaises(ValueError, tailnet.network, info)

    def test_requires_proxy_v2_before_http(self):
        for ip in ('100.71.1.2', 'fd7a:115c:a1e0::1'):
            stream = BytesIO(packet(ip) + b'GET / HTTP/1.1\r\n')
            self.assertEqual(tailnet.source(stream), ip_address(ip))
            self.assertTrue(stream.read().startswith(b'GET'))
        for spoof in (b'GET / HTTP/1.1\r\nX-Forwarded-For: 100.71.1.2\r\n',
                      b'PROXY TCP4 100.71.1.2 100.70.4.1 45 17863\r\n',
                      packet('100.71.1.2')[:-1], tailnet.SIGNATURE + b'\x20\x11\x00\x00',
                      tailnet.SIGNATURE + b'\x21\x11\xff\xff'):
            self.assertIsNone(tailnet.source(BytesIO(spoof)))

    def test_access_default_off_owner_only_and_immediate_disable(self):
        pin = tailnet.network(fixture())[0]
        access = tailnet.Access(pin, 17863)
        def hosts(ip='100.71.1.2'):
            return access.hosts(BytesIO(packet(ip)))
        with tempfile.TemporaryDirectory() as tmp, patch.object(tailnet, 'CONFIG', Path(tmp)/'owner'), \
                patch.object(tailnet, 'read_cli', return_value=fixture()) as cli:
            self.assertFalse(hosts())
            cli.assert_not_called()
            tailnet.CONFIG.write_text(pin)
            self.assertIn('100.70.4.1:17863', hosts())
            self.assertNotIn('127.0.0.1:17863', hosts())
            self.assertFalse(hosts('100.72.1.3'))
            self.assertFalse(hosts('100.99.2.3'))
            self.assertFalse(hosts('192.168.0.1'))
            cli.assert_called_once()
            tailnet.CONFIG.unlink()
            self.assertFalse(hosts())
            tailnet.CONFIG.write_text(pin)
            access.until = 0
            cli.side_effect = OSError()
            self.assertFalse(hosts())

    def test_macos_background_cli(self):
        with patch.object(tailnet, 'executable', return_value='fake'), \
                patch.object(tailnet.subprocess, 'check_output', return_value=b'{}') as call:
            tailnet.read_cli('status')
            self.assertEqual(call.call_args.kwargs['env']['TAILSCALE_BE_CLI'], '1')

    def test_leave_existing_routes_alone(self):
        self.assertTrue(tailnet.busy({'TCP': {'17863': {}}}, 17863))
        self.assertTrue(tailnet.busy({'Foreground': {'abc': {'TCP': {'17863': {}}}}}, 17863))
        self.assertFalse(tailnet.busy({'TCP': {'443': {}}}, 17863))
