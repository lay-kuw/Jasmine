"""Use isolated in-memory terminals and SSH socket pairs only."""

from contextlib import ExitStack
from dataclasses import replace
import io
import socket
import threading
from unittest.mock import Mock, patch

import paramiko
import pytest

from backend import drivers as d

NET = ("192.0.2.0/24",)
PIN = "SHA256:" + "a" * 43
TARGET = d.Endpoint("192.0.2.30", "reader", PIN, password="fixture")
POLL = ("ASA", "FortiOS", "PAN-OS", "IOS-XR", "NX-OS")


@pytest.fixture
def channel():
    with patch("backend.drivers._open") as opened:
        yield opened.return_value.open_session.return_value


@pytest.mark.parametrize("platform", POLL)
def test_polling(channel, platform):
    assert d.monitor_mode(platform) == "UNSUPPORTED"
    assert d.monitor_mode(platform, "true") == "UNSUPPORTED"
    device = d.Device(platform, TARGET, monitor_polling=True)
    stop = Mock()
    stop.is_set.return_value = False
    stop.wait.side_effect = [False, False, True]
    channel.recv.side_effect = [b"r#"] * (1 + int(platform in d._PREP)) + [
        b"entry1\nentry2\nr#",
        b"entry2\nentry3\nr#",
        b"entry2\nentry3\nentry3\nr#",
    ]
    with d.Driver(device, NET) as driver:
        assert driver.get_capabilities()["monitor"] == "POLLING"
        assert list(driver.start_monitor(stop)) == ["entry3\n", "entry3\n"]
        assert stop.wait.call_count == 3
    assert all(
        c.args == (d.poll.COMMANDS[platform].encode() + b"\n",)
        for c in channel.sendall.call_args_list[-3:]
    )
    channel.close.assert_called_once()


def test_fortios_renumbering():
    w = d.poll.Window("FortiOS")
    assert w.update("1: date=A\n2: date=B") == ""
    assert w.update("1: date=X\n2: date=A") == "1: date=X\n"
    assert w.update("1: date=X\n2: date=A") == ""


def test_cancelled_monitor(channel):
    channel.recv.side_effect = [b"r#"]
    stop = threading.Event()
    stop.set()
    with d.Driver(d.Device("FortiOS", TARGET, monitor_polling=True), NET) as drv:
        assert not list(drv.start_monitor(stop))
    channel.sendall.assert_not_called()


@pytest.mark.parametrize("platform", ("IOS-XR", "NX-OS", "IOS-XE", "IOS"))
def test_vrf_readonly(channel, platform):
    channel.recv.side_effect = [b"r#", b"r#", b"route\nr#"]
    with d.Driver(d.Device(platform, TARGET, contexts=("vrf-blue",)), NET) as drv:
        assert drv.execute_registered("routing", "vrf-blue") == "route"
        channel.sendall.assert_called_with(
            (d.COMMANDS[platform]["routing"] + " vrf vrf-blue\n").encode()
        )
        with pytest.raises(d.DriverError, match="CONTEXT_COMMAND_UNSUPPORTED"):
            drv.execute_registered("config", "vrf-blue")


@pytest.mark.parametrize("platform", ("ASA", "PAN-OS", "FortiOS"))
def test_scoped_account(channel, platform):
    endpoint = replace(TARGET, username="scope")
    dev = d.Device(
        platform, TARGET, contexts=("blue",), context_targets={"blue": endpoint}
    )
    channel.recv.side_effect = [b"r#"] * (2 * (1 + int(platform in d._PREP))) + [
        b"good\nr#"
    ]
    # PAN-OS routing is global (virtual routers are not per vsys); policies are per vsys.
    code = "security_policy" if platform == "PAN-OS" else "routing"
    with d.Driver(dev, NET) as drv:
        assert drv.execute_registered(code, "blue") == "good"
        dev.context_targets["blue"] = replace(endpoint, fingerprint="unrelated")
        with pytest.raises(d.DriverError, match="CONTEXT_ACCOUNT_REQUIRED"):
            drv.execute_registered(code, "blue")
    assert channel.close.call_count == 2


@pytest.mark.parametrize(
    "marker", [b"--More--", b"---(more 30%)---", b"<--- More --->"]
)
def test_paging_cleanup(channel, marker):
    channel.recv.side_effect = [
        b"r#",
        b"r#",
        b"show version\r\nstart\r\n" + marker[:3],
        marker[3:] + b"\x1b[0m",
        b"last\r\nr#",
    ]
    with d.Driver(d.Device("IOS", TARGET), NET) as drv:
        assert drv.get_device_info() == "start\nlast"
        channel.sendall.assert_called_with(b" ")


def test_pager_disconnect(channel):
    channel.recv.side_effect = [b"r#", b"r#", b"record\n--More--"]
    channel.sendall.side_effect = [None, None, EOFError()]
    with d.Driver(d.Device("IOS", TARGET), NET) as drv:
        with pytest.raises(d.DriverError, match="DISCONNECTED") as error:
            drv.get_device_info()
        assert "record" in error.value.partial


def test_timeout_and_cancel(channel):
    channel.recv.side_effect = [b"r#", b"r#"]
    with d.Driver(d.Device("IOS", TARGET), NET) as drv:
        with pytest.raises(d.DriverError, match="CANCELLED"):
            drv.execute_registered("routing", cancelled=lambda: True)
        with pytest.raises(d.DriverError, match="TIMEOUT"):
            drv.execute_registered("routing", timeout=0)


def test_ssh_readonly_loop():
    """Authenticate with a passphrase-protected test key, then use the actual PTY API."""
    identity = paramiko.RSAKey.generate(2048)
    hostkey = paramiko.RSAKey.generate(2048)
    pem = io.StringIO()
    identity.write_private_key(pem, password="fixture")
    target = replace(
        TARGET,
        password=None,
        fingerprint=hostkey.fingerprint,
        private_key=pem.getvalue(),
        passphrase="fixture",
    )
    ready = threading.Event()

    class Appliance(paramiko.ServerInterface):
        def check_auth_publickey(self, user, key):
            if user == "reader" and key == identity:
                return paramiko.AUTH_SUCCESSFUL
            return paramiko.AUTH_FAILED

        def check_channel_request(self, kind, chanid):
            return (
                paramiko.OPEN_SUCCEEDED
                if kind == "session"
                else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
            )

        def check_channel_pty_request(self, channel, *args):
            return True

        def check_channel_shell_request(self, channel):
            ready.set()
            return True

    commands = []

    def emulate():
        ch = server.accept(5)
        if not ch or not ready.wait(5):
            return
        ch.settimeout(5)
        ch.sendall(b"edge#")
        for answer in (b"edge#", b"show version\r\nsample\r\nedge#"):
            req = bytearray()
            while not req.endswith(b"\n"):
                data = ch.recv(128)
                if not data:
                    return
                req.extend(data)
            commands.append(bytes(req))
            ch.sendall(answer)

    with ExitStack() as stack:
        client, remote = socket.socketpair()
        stack.callback(client.close)
        stack.callback(remote.close)
        server = paramiko.Transport(remote)
        stack.callback(server.close)
        server.add_server_key(hostkey)
        server.start_server(event=threading.Event(), server=Appliance())
        thread = threading.Thread(target=emulate, daemon=True)
        thread.start()
        with (
            patch("socket.create_connection", return_value=client),
            d.Driver(d.Device("IOS", target), NET) as drv,
        ):
            assert drv.get_device_info() == "sample"
        thread.join(5)
        assert commands == [b"terminal length 0\n", b"show version\n"]


@pytest.mark.parametrize(
    "message",
    [
        b"% Insufficient privileges",
        b"Command parse error before...",
        b"Syntax error",
        b"Permission denied",
    ],
)
def test_cli_failure(channel, message):
    channel.recv.side_effect = [b"host#", b"host#", message + b"\n host text\nhost#"]
    with d.Driver(d.Device("IOS", TARGET), NET) as drv:
        with pytest.raises(d.DriverError, match="CLI_ERROR") as err:
            drv.get_device_info()
        assert message.decode() in err.value.partial


def test_stream_unicode_and_disconnect(channel):
    channel.recv.side_effect = [b"r#", b"r#", b"r#", b"\xe6", b"\x97\xa5\n", EOFError()]
    with d.Driver(d.Device("IOS", TARGET), NET) as drv:
        stream = drv.start_monitor(threading.Event())
        assert next(stream) == "日\n"
        with pytest.raises(d.DriverError, match="DISCONNECTED"):
            next(stream)


def test_monitor_disabled(channel):
    channel.recv.side_effect = [b"r#"]
    with d.Driver(d.Device("FortiOS", TARGET), NET) as drv:
        with pytest.raises(d.DriverError, match="UNSUPPORTED"):
            next(drv.start_monitor(threading.Event()))
        channel.sendall.assert_not_called()
