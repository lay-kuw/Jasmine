import io
import socket
import threading
import unittest
from contextlib import ExitStack
from dataclasses import replace
from unittest.mock import Mock, patch

import paramiko
from backend import drivers as d

NET = ('192.0.2.0/24','2001:db8::/64')
PIN = 'SHA256:'+'a'*43
DEVICE = d.Device('IOS-XE',d.Endpoint('192.0.2.1','user',PIN,password='test-only'),contexts=('blue',))


class DriverTests(unittest.TestCase):
    def test_dns_rebinding(self):
        with patch('socket.getaddrinfo', return_value=[(0,0,0,0,(a,0)) for a in ('192.0.2.9','127.0.0.1')]):
            with self.assertRaisesRegex(d.DriverError,'DESTINATION'):
                d.resolve('host.example', NET)
        for h in ('192.0.2.255','0.0.0.0','::1','fe80::1','ff02::1','224.0.0.1','--help','192.0.2.1; id'):
            with self.assertRaises(d.DriverError):
                d.resolve(h, NET)
        self.assertEqual(d.resolve('2001:db8::1', NET),'2001:db8::1')

    @patch('socket.create_connection')
    @patch('paramiko.Transport')
    def test_bad_pin_closes_without_auth(self, transport, connect):
        with self.assertRaisesRegex(d.DriverError,'TARGET_HOST_KEY_MISMATCH'):
            with d.Driver(DEVICE, NET):
                self.fail()
        transport.return_value.auth_password.assert_not_called()
        transport.return_value.close.assert_called_once()
        connect.return_value.close.assert_called_once()
        self.assertNotIn('test-only',repr(DEVICE))

    @patch('socket.create_connection')
    @patch('paramiko.Transport')
    def test_jump(self,transport,connect):
        jump,target=Mock(), Mock()
        transport.side_effect=[jump,target]
        jump.get_remote_server_key.return_value.fingerprint=PIN
        target.get_remote_server_key.return_value.fingerprint=PIN
        channel=target.open_session.return_value
        channel.recv.side_effect=[b'router#',b'router#',b'hello\nrouter#']
        with d.Driver(replace(DEVICE,jump=replace(DEVICE.target,host='192.0.2.3')),NET) as dev:
            self.assertEqual(dev.get_device_info(),'hello')
        jump.open_channel.assert_called_once_with('direct-tcpip',('192.0.2.1',22),('127.0.0.1',0),timeout=15)
        jump.close.assert_called_once()
        target.close.assert_called_once()
        channel.close.assert_called_once()

    @patch('backend.drivers._open')
    def test_platforms(self,opened):
        for os,cmd in d.COMMANDS.items():
            channel=opened.return_value.open_session.return_value
            channel.recv.side_effect=[b'r#']*(1+int(os in d._PREP))+[b'test\nr#']
            with d.Driver(replace(DEVICE,os=os),NET) as dev:
                self.assertEqual(dev.get_device_info(),'test')
                # A FortiOS device with registered VDOMs runs global commands via "sudo global".
                prefix='sudo global ' if os=='FortiOS' else ''
                channel.sendall.assert_called_with((prefix+cmd['version']+'\n').encode())
                with self.assertRaisesRegex(d.DriverError,'UNREGISTERED'):
                    dev.execute_registered('show version')
                with self.assertRaisesRegex(d.DriverError,'CONTEXT'):
                    dev.execute_registered('routing','not-registered')
                with self.assertRaisesRegex(d.DriverError,'CONTEXT_COMMAND_UNSUPPORTED'):
                    dev.execute_registered('version','blue')

    @patch('backend.drivers._open')
    def test_vrf_paging_and_cli_error(self,opened):
        channel=opened.return_value.open_session.return_value
        channel.recv.side_effect=[b'r#',b'r#',b'prefix --More--',b'end\nr#',b'% Invalid input\nr#']
        with d.Driver(DEVICE,NET) as dev:
            self.assertIn('end',dev.execute_registered('routing','blue'))
            self.assertEqual(channel.sendall.call_args_list[-2].args[0],b'show ip route vrf blue\n')
            channel.sendall.assert_called_with(b' ')
            with self.assertRaisesRegex(d.DriverError,'CLI_ERROR'):
                dev.get_device_info()
            # The prompt returned, so the session stays open for the next command.
            channel.close.assert_not_called()
        channel.close.assert_called_once()

    @patch('backend.drivers._open')
    def test_vendor_prompts(self,opened):
        cases=[('FortiOS',b'FGT60F # ',b'Version: FortiGate\n\nFGT60F # '),
               ('FortiOS',b'FGT (root) # ',b'Version: FortiGate\nFGT (root) # '),
               ('PAN-OS',b'admin@PA-3220(active)> ',b'sw-version: 11.1\nadmin@PA-3220(active)> '),
               ('IOS-XR',b'RP/0/RP0/CPU0:xr#',b'Cisco IOS XR\nRP/0/RP0/CPU0:xr#'),
               ('ASA',b'fw/admin# ',b'Cisco Adaptive Security Appliance\nfw/admin# ')]
        for os,prompt,reply in cases:
            channel=opened.return_value.open_session.return_value
            channel.recv.side_effect=[prompt]*(1+int(os in d._PREP))+[reply]
            with d.Driver(replace(DEVICE,os=os),NET) as dev:
                self.assertEqual(dev.get_device_info().split('\n')[0],reply.decode().split('\n')[0])

    def test_cli_error_patterns(self):
        for line in ('% VRF GHOST does not exist','% This command is not authorized','Unknown action 0',
                     'Server error : vsys9 is not a valid vsys','Command authorization failed'):
            self.assertTrue(d._ERROR.search('out\n'+line),line)
        # Syslog messages in "show logging" are output, not CLI errors.
        for line in ('%IPSEC-3-NOT_FOUND: peer 192.0.2.1 does not exist','%BGP-5-ADJCHANGE: neighbor 192.0.2.2 Up'):
            self.assertIsNone(d._ERROR.search('out\n'+line),line)

    @patch('backend.drivers._open')
    def test_banner_is_not_cli_error(self,opened):
        channel=opened.return_value.open_session.return_value
        channel.recv.side_effect=[b'Access denied to unauthorized users.\nr#',b'r#',b'ok\nr#']
        with d.Driver(DEVICE,NET) as dev:
            self.assertEqual(dev.get_device_info(),'ok')

    @patch('backend.drivers._open')
    def test_limits(self,opened):
        for code,chunk in [('TRUNCATED',b'abcdef'),('DISCONNECTED',b''),('ENCODING',b'\xff\nr#')]:
            channel=opened.return_value.open_session.return_value
            channel.recv.side_effect=[b'r#',b'r#',chunk]
            with d.Driver(DEVICE,NET) as dev:
                dev.remaining=5
                with self.assertRaisesRegex(d.DriverError,code):
                    dev.get_device_info()

    @patch('backend.drivers._open')
    def test_termon(self,opened):
        channel=opened.return_value.open_session.return_value
        channel.recv.side_effect=[b'r#',b'r#',b'r#',b'\x1b[31ma\x00\n']
        stop=threading.Event()
        with d.Driver(DEVICE,NET) as dev:
            monitor=dev.start_monitor(stop)
            self.assertEqual(next(monitor),'a\n')
            stop.set()
            self.assertEqual(list(monitor),[])

    @patch('subprocess.run')
    def test_ping(self,run):
        run.return_value=Mock(returncode=1,stderr=b'',stdout=b'2 packets transmitted, 1 received, 50% packet loss\nrtt min/avg/max/mdev = 1/1.2/2/0 ms')
        result=d.probe(DEVICE,NET)
        self.assertEqual(result['rtt'],1.2)
        self.assertEqual(result['loss'],50)
        self.assertEqual(d.health(2,0),('DOWN',3))
        self.assertEqual(d.health(3,1),('DEGRADED',0))
        self.assertEqual(d.health(1,None),('PROBE_ERROR',1))

    def test_encrypted_key(self):
        key=paramiko.RSAKey.generate(2048)
        pem=io.StringIO()
        key.write_private_key(pem,password='test')
        e=replace(DEVICE.target,password=None,private_key=pem.getvalue(),passphrase='test')
        self.assertEqual(d._key(paramiko,e).fingerprint,key.fingerprint)

    def test_transport_over_socketpair(self):
        # Host verification and password authentication run without any network traffic.
        class Server(paramiko.ServerInterface):
            def check_auth_password(self, username, password):
                if (username,password)==('user','test-only'):
                    return paramiko.AUTH_SUCCESSFUL
                return paramiko.AUTH_FAILED
        with ExitStack() as resources:
            client,server=socket.socketpair()
            resources.callback(client.close)
            resources.callback(server.close)
            transport=paramiko.Transport(server)
            resources.callback(transport.close)
            key=paramiko.RSAKey.generate(2048)
            transport.add_server_key(key)
            transport.start_server(event=threading.Event(),server=Server())
            e=replace(DEVICE.target,fingerprint=key.fingerprint)
            with patch('socket.create_connection',return_value=client):
                session=d._connect(resources,e,e.host)
                self.assertTrue(session.is_authenticated())
                self.assertNotIn('sha1', session.local_mac)


class LegacySSHTests(unittest.TestCase):
    """Old devices: SHA-1 key exchange and ssh-rsa host keys, approved per device only."""

    def handshake(self, allowed, server_algorithms):
        from backend.drivers import legacy

        class Server(paramiko.ServerInterface):
            def check_auth_password(self, username, password):
                return paramiko.AUTH_SUCCESSFUL if password == 'test-only' else paramiko.AUTH_FAILED

        with ExitStack() as resources:
            client, server = socket.socketpair()
            resources.callback(client.close)
            resources.callback(server.close)
            cls, _ = legacy.transport(server_algorithms)
            modern = dict(kex=list(paramiko.Transport._preferred_kex),
                          keys=list(paramiko.Transport._preferred_keys))
            transport = cls(server, disabled_algorithms=modern)
            if any('group-exchange' in a for a in server_algorithms) and not transport.load_server_moduli():
                self.skipTest('Group exchange needs /etc/ssh/moduli on the test host')
            resources.callback(transport.close)
            key = legacy.LegacyRSAKey(key=paramiko.RSAKey.generate(2048).key)
            transport.add_server_key(key)
            transport.start_server(event=threading.Event(), server=Server())
            e = replace(DEVICE.target, fingerprint=key.fingerprint)
            with patch('socket.create_connection', return_value=client):
                session = d._connect(resources, e, e.host, allowed=allowed)
                # The server offers exactly one key exchange, so success means it was agreed.
                return session.is_authenticated(), session.host_key_type

    def test_legacy_device_needs_exception(self):
        old = ['diffie-hellman-group14-sha1', 'ssh-rsa']
        with self.assertRaisesRegex(d.DriverError, 'TARGET_CONNECTION'):
            self.handshake((), old)
        self.assertEqual(self.handshake(tuple(old), old), (True, 'ssh-rsa'))

    def test_group1_and_gex(self):
        for kex in ('diffie-hellman-group1-sha1', 'diffie-hellman-group-exchange-sha1'):
            self.assertEqual(self.handshake((kex, 'ssh-rsa'), [kex, 'ssh-rsa']), (True, 'ssh-rsa'))
            with self.assertRaisesRegex(d.DriverError, 'TARGET_CONNECTION'):
                self.handshake(('diffie-hellman-group14-sha1', 'ssh-rsa'), [kex, 'ssh-rsa']) if kex != 'diffie-hellman-group14-sha1' else None

    def test_exception_is_scoped(self):
        from backend.drivers import legacy
        cls, disabled = legacy.transport(())
        self.assertIs(cls, paramiko.Transport)
        self.assertIn('diffie-hellman-group14-sha1', disabled['kex'])
        cls, disabled = legacy.transport(['aes128-cbc'])
        self.assertNotIn('aes128-cbc', disabled['ciphers'])
        self.assertIn('3des-cbc', disabled['ciphers'])
        self.assertNotIn('ssh-rsa', cls._preferred_keys)
        self.assertNotIn('ssh-rsa', paramiko.Transport._preferred_keys)
        self.assertEqual(legacy.KexGroup1SHA1.P.bit_length(), 1024)
        with self.assertRaisesRegex(d.DriverError, 'LEGACY_SSH_UNSUPPORTED'):
            d._connect(ExitStack(), DEVICE.target, '192.0.2.1', allowed=('ssh-dss',))

    @patch('backend.drivers._open')
    def test_context_session_keeps_exception(self, opened):
        channel = opened.return_value.open_session.return_value
        channel.recv.side_effect = [b'fw#', b'fw#', b'fw#', b'fw#', b'ok\nfw#']
        target = DEVICE.target
        dev = replace(DEVICE, os='ASA', contexts=('ctx1',), context_targets={'ctx1': target}, legacy=('aes128-cbc',))
        with d.Driver(dev, NET) as driver:
            self.assertEqual(driver.execute_registered('routing', 'ctx1'), 'ok')
        self.assertTrue(all(c.args[1].legacy == ('aes128-cbc',) for c in opened.call_args_list))
