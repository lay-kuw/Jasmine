"""Read-only device sessions. Only pass server-authorized inventory records."""

import codecs
from . import catalog, legacy, poll
from paramiko import SSHException
import io
import ipaddress
import re
import socket
import subprocess
import time
import threading
from contextlib import ExitStack
from dataclasses import dataclass, field


class DriverError(Exception):
    def __init__(self, code, partial=""):
        self.code = code
        self.partial = partial
        super().__init__(code)


@dataclass(frozen=True)
class Endpoint:
    host: str
    username: str
    fingerprint: str
    password: str | None = field(default=None, repr=False)
    private_key: str | None = field(default=None, repr=False)
    passphrase: str | None = field(default=None, repr=False)
    port: int = 22


@dataclass(frozen=True)
class Device:
    os: str
    target: Endpoint
    jump: Endpoint | None = None
    contexts: tuple[str, ...] = ()
    context_targets: dict[str, Endpoint] = field(default_factory=dict)
    monitor_polling: bool = False
    # Approved, unexpired legacy algorithms for this target only (never the jump server).
    legacy: tuple[str, ...] = ()


COMMANDS = {
    os: {code: spec.cli for code, spec in specs.items()}
    for os, specs in catalog.SPECS.items()
}
_PREP = {os: "terminal length 0" for os in ("IOS", "IOS-XE", "IOS-XR", "NX-OS")}
_PREP.update({"ASA": "terminal pager 0", "PAN-OS": "set cli pager off"})
# The login lands in a global/system scope that cannot run per-VDOM or per-context commands.
_NO_DEFAULT_CONTEXT = ("FortiOS", "ASA")


def plan(device, codes, selected=()):
    """Order of (context, code) steps for one device.

    Every command runs once in the login context. Commands that support VRF, VDOM, context or
    vsys scoping run again in each selected context. On a FortiOS device with VDOMs or an ASA
    with contexts there is no usable default for those commands, so they run in the selected
    contexts, or in every registered one when none is selected.
    """
    specs = catalog.SPECS[device.os]
    codes = [c for c in codes if c in specs]
    selected = tuple(selected)
    split = device.os in _NO_DEFAULT_CONTEXT and device.contexts
    if split and not selected:
        selected = device.contexts
    steps = [
        (None, c) for c in codes if not (split and catalog.contextual(device.os, c))
    ]
    for ctx in selected:
        steps += [(ctx, c) for c in codes if catalog.contextual(device.os, c)]
    return steps


def resolve(host, cidrs):
    """Resolve once and pin the numerical destination for the entire connection."""
    try:
        networks = [ipaddress.ip_network(n) for n in cidrs]
    except ValueError:
        raise DriverError("DESTINATION") from None
    if (
        not networks
        or not isinstance(host, str)
        or not re.fullmatch(r"[A-Za-z0-9:][A-Za-z0-9:.-]{0,252}", host)
    ):
        raise DriverError("DESTINATION")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [
                ipaddress.ip_address(addr[4][0])
                for addr in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            ]
        except (OSError, UnicodeError, ValueError):
            raise DriverError("DNS") from None
    for addr in addresses:
        if (
            addr.is_loopback
            or addr.is_link_local
            or addr.is_multicast
            or addr.is_unspecified
            or addr.is_reserved
            or getattr(addr, "ipv4_mapped", None)
            or not any(addr in n for n in networks)
            or any(
                addr.version == 4
                and n.prefixlen < 31
                and addr in (n.network_address, n.broadcast_address)
                for n in networks
                if n.version == 4
            )
        ):
            raise DriverError("DESTINATION")
    if not addresses:
        raise DriverError("DNS")
    return str(addresses[0])


def _check_endpoint(e):
    if not e or not re.fullmatch(r"SHA256:[a-zA-Z0-9+/]{43}", e.fingerprint or ""):
        raise DriverError("HOST_KEY_MISSING")
    if (
        not e.username
        or not 1 <= e.port <= 65535
        or bool(e.password) == bool(e.private_key)
    ):
        raise DriverError("CREDENTIAL")


def _key(ssh, e, sha1_rsa=False):
    for cls in (ssh.Ed25519Key, ssh.ECDSAKey, legacy.LegacyRSAKey if sha1_rsa else ssh.RSAKey):
        try:
            return cls.from_private_key(
                io.StringIO(e.private_key), password=e.passphrase
            )
        except (ssh.SSHException, ValueError, TypeError):
            continue
    raise DriverError("CREDENTIAL")


def _connect(stack, e, addr, jump=None, role="TARGET", allowed=()):
    import paramiko as ssh

    _check_endpoint(e)
    try:
        transport, disabled = legacy.transport(allowed)
    except ValueError:
        raise DriverError("LEGACY_SSH_UNSUPPORTED") from None
    try:
        if jump is None:
            sock = socket.create_connection((addr, e.port), timeout=15)
        else:
            sock = jump.open_channel(
                "direct-tcpip", (addr, e.port), ("127.0.0.1", 0), timeout=15
            )
        stack.callback(sock.close)
        if transport is legacy.Transport:
            transport = ssh.Transport
        client = transport(sock, disabled_algorithms=disabled)
        stack.callback(client.close)
        client.auth_timeout = 20
        client.banner_timeout = 15
        client.start_client(timeout=15)
        if client.get_remote_server_key().fingerprint != e.fingerprint:
            raise DriverError(role + "_HOST_KEY_MISMATCH")
        if e.private_key:
            client.auth_publickey(e.username, _key(ssh, e, "ssh-rsa" in allowed))
        else:
            client.auth_password(e.username, e.password, fallback=False)
        if not client.is_authenticated():
            raise DriverError(role + "_AUTH")
        client.set_keepalive(30)
        return client
    except ssh.AuthenticationException:
        raise DriverError(role + "_AUTH") from None
    except ssh.ChannelException:
        raise DriverError("JUMP_FORWARD") from None
    except (OSError, ssh.SSHException, EOFError):
        raise DriverError(role + "_CONNECTION") from None


def _bounded_call(channel, fn):
    # Channel request acknowledgements do not obey socket read timeouts.
    watchdog = threading.Timer(15, channel.close)
    watchdog.daemon = True
    watchdog.start()
    try:
        fn()
    finally:
        watchdog.cancel()


def _open(stack, device, cidrs):
    _check_endpoint(device.target)
    addr = resolve(device.target.host, cidrs)
    jump = None
    if device.jump:
        jump = _connect(
            stack, device.jump, resolve(device.jump.host, cidrs), role="JUMP"
        )
    return _connect(stack, device.target, addr, jump, allowed=device.legacy)


# CSI and OSC sequences, character set selection and two-byte escapes such as the keypad mode
# switch "ESC =" that PAN-OS sends right before its first prompt.
_ESCAPE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[()][0-9A-Za-z]|[=>78DEHMc])"
)


def _clean(text):
    text = _ESCAPE.sub("", text)
    return re.sub(
        r"[\x00-\x08\x0b-\x1f\x7f-\x9f]",
        "",
        text.replace("\r\n", "\n").replace("\r", "\n"),
    )


_ERROR = re.compile(
    r"(?im)^[ \t]*(?:%[ \t]*(?:invalid|incomplete|ambiguous|error|authorization|permission|access denied|insufficient privileges)|"
    r"%[ \t]*this command is not authorized|%[ \t]+[^\n]*\bdoes not exist|command fail|command parse error|syntax error|invalid syntax|"
    r"unknown command|unknown action|server error|permission denied|access denied|error:|command authorization failed|"
    r"insufficient privileges|not authorized|authorization failed|invalid input detected)"
)
_PAGE = re.compile(
    r"(?i)(?:--[ \t]*more[ \t]*--|---\(more(?: \d+%)?\)---|<--- more --->)[ \t]*$"
)
# FortiOS prints "host # " and "host (vdom) # "; Cisco and PAN-OS omit the space.
# FortiOS shows "$" instead of "#" to administrators without write access.
_PROMPT = re.compile(r"[\w./:@~-]+(?:\s*\([\w./:@ -]+\))?\s?[>#]")
_PROMPT_FORTI = re.compile(r"[\w./:@~-]+(?:\s*\([\w./:@ -]+\))?\s?[#$]")


def monitor_mode(os, monitor_polling=False):
    if os in ("IOS", "IOS-XE"):
        return "STREAM"
    if os in poll.COMMANDS and monitor_polling is True:
        return "POLLING"
    return "UNSUPPORTED"


class Driver:
    def __init__(self, device, cidrs):
        if device.os not in COMMANDS:
            raise DriverError("UNSUPPORTED")
        self.device = device
        self.cidrs = tuple(cidrs)
        self.stack = None
        self.prompt = None
        self.remaining = 100 * 1024 * 1024
        self.stopped = False

    def get_capabilities(self):
        return dict(
            commands=tuple(COMMANDS[self.device.os]),
            verified=False,
            monitor=monitor_mode(self.device.os, self.device.monitor_polling),
        )

    def connect(self):
        if self.stack:
            raise DriverError("ALREADY_CONNECTED")
        self.stopped = False
        self.stack = ExitStack()
        self.deadline = time.monotonic() + 900
        try:
            transport = _open(self.stack, self.device, self.cidrs)
            self.channel = transport.open_session(timeout=15)
            self.stack.callback(self.channel.close)
            self.channel.settimeout(1)
            _bounded_call(
                self.channel,
                lambda: self.channel.get_pty(term="vt100", width=200, height=48),
            )
            _bounded_call(self.channel, self.channel.invoke_shell)
            self.prompt = None
            # A login banner is not command output; legal notices often say "access denied".
            self._read(20, errors=False)
            self.prepare_session()
            return self
        except (OSError, EOFError, SSHException):
            self.disconnect()
            raise DriverError("SESSION") from None
        except BaseException:
            self.disconnect()
            raise

    __enter__ = connect

    def disconnect(self):
        if self.stack:
            self.stack.close()
            self.stack = None

    def __exit__(self, *exc):
        self.disconnect()

    def _read(self, timeout, cancelled=None, errors=True):
        end = min(self.deadline, time.monotonic() + timeout)
        data = bytearray()
        pages = 0

        def fail(code):
            raise DriverError(code, _clean(data.decode("utf8", "replace")))

        while time.monotonic() < end:
            if cancelled and cancelled():
                fail("CANCELLED")
            try:
                chunk = self.channel.recv(32768)
            except TimeoutError:
                continue
            except (OSError, EOFError, SSHException):
                fail("DISCONNECTED")
            if not chunk:
                fail("DISCONNECTED")
            data.extend(chunk[: self.remaining])
            self.remaining -= min(self.remaining, len(chunk))
            if not self.remaining:
                fail("TRUNCATED")
            tail = _clean(data[-1024:].decode("utf8", "replace")).rstrip()
            if _PAGE.search(tail):
                # Remove only a pager token at the end of a live read.
                marker = re.search(
                    rb"(?i)(?:--[ \t]*more[ \t]*--|---\(more(?: \d+%)?\)---|<--- more --->)(?:[ \t\r\n]|\x1b\[[0-?]*[ -/]*[@-~])*$",
                    data[-1024:],
                )
                if marker:
                    del data[-(len(data[-1024:]) - marker.start()) :]
                pages += 1
                if pages > 2000:
                    fail("PAGING")
                try:
                    self.channel.sendall(b" ")
                except (OSError, EOFError, SSHException):
                    fail("DISCONNECTED")
                continue
            last = tail.split("\n")[-1]
            pattern = _PROMPT_FORTI if self.device.os == "FortiOS" else _PROMPT
            if last == self.prompt if self.prompt else pattern.fullmatch(last):
                self.prompt = last
                try:
                    text = _clean(data.decode("utf8"))
                except UnicodeDecodeError:
                    fail("ENCODING")
                text = text.rstrip()[: -len(last)].rstrip()
                if errors and _ERROR.search(text):
                    fail("CLI_ERROR")
                return text
        fail("TIMEOUT")

    def _run(self, cmd, timeout=60, cancelled=None):
        if not self.stack or time.monotonic() >= self.deadline:
            raise DriverError("INACTIVE")
        if cancelled and cancelled():
            raise DriverError("CANCELLED")
        try:
            self.channel.sendall((cmd + "\n").encode())
            result = self._read(timeout, cancelled)
            return "" if result == cmd else result.removeprefix(cmd + "\n")
        except (OSError, EOFError, SSHException):
            self.disconnect()
            raise DriverError("DISCONNECTED") from None
        except DriverError as exc:
            # The prompt came back after a CLI error (feature not enabled, no privilege):
            # the session is intact and the next registered command can still run.
            if exc.code != "CLI_ERROR":
                self.disconnect()
            raise
        except BaseException:
            self.disconnect()
            raise

    def _switch(self, cmd):
        # Changing scope may change the prompt (ASA "fw/ctx1#"), so learn it again.
        self.prompt = None
        self._run(cmd, 20)

    def prepare_session(self):
        cmd = _PREP.get(self.device.os)
        if cmd:
            self._run(cmd, 20)

    def get_device_info(self):
        return self.execute_registered("version")

    def execute_registered(self, command_id, context=None, timeout=60, cancelled=None):
        device = self.device
        spec = catalog.SPECS[device.os].get(command_id)
        if not spec:
            raise DriverError("UNREGISTERED")
        if not self.stack or time.monotonic() >= self.deadline:
            raise DriverError("INACTIVE")
        if cancelled and cancelled():
            raise DriverError("CANCELLED")
        cmd = spec.cli
        split = device.os in _NO_DEFAULT_CONTEXT and device.contexts
        if context is None:
            if split and spec.scope == "context":
                raise DriverError("CONTEXT_REQUIRED")
            if split and device.os == "FortiOS" and spec.scope == "global":
                cmd = "sudo global " + cmd
            return self._run(cmd, timeout, cancelled)
        if context not in device.contexts or not re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,62}", context
        ):
            raise DriverError("CONTEXT")
        if not catalog.contextual(device.os, command_id):
            raise DriverError("CONTEXT_COMMAND_UNSUPPORTED")
        if device.os in catalog.VRF_OS:
            return self._run(spec.vrf.replace("{vrf}", context), timeout, cancelled)
        target = device.context_targets.get(context)
        if target:
            # A separate read-only account already scoped to this context on the same device.
            if (target.host, target.port, target.fingerprint) != (
                device.target.host,
                device.target.port,
                device.target.fingerprint,
            ):
                raise DriverError("CONTEXT_ACCOUNT_REQUIRED")
            with Driver(
                Device(device.os, target, device.jump, legacy=device.legacy),
                self.cidrs,
            ) as scoped:
                scoped.remaining = self.remaining
                scoped.deadline = min(scoped.deadline, self.deadline)
                try:
                    return scoped._run(cmd, timeout, cancelled)
                finally:
                    self.remaining = scoped.remaining
        if device.os == "FortiOS":
            # FortiOS 7.0+: run one command in a VDOM without entering "config vdom".
            return self._run("sudo " + context + " " + cmd, timeout, cancelled)
        enter, leave = {
            "PAN-OS": (
                "set system setting target-vsys " + context,
                "set system setting target-vsys none",
            ),
            "ASA": ("changeto context " + context, "changeto system"),
        }[device.os]
        self._switch(enter)
        try:
            if device.os == "ASA":
                self.prepare_session()
            return self._run(cmd, timeout, cancelled)
        finally:
            if self.stack:
                self._switch(leave)

    def _poll(self, stop, end):
        window = poll.Window(self.device.os)
        self.deadline = end
        while not self.stopped and not stop.is_set() and time.monotonic() < end:
            self.remaining = poll.LIMIT
            try:
                snapshot = self._run(poll.COMMANDS[self.device.os], 30, stop.is_set)
            except DriverError as exc:
                if exc.code == "CANCELLED" and stop.is_set():
                    break
                raise
            delta = window.update(snapshot)
            if stop.is_set() or self.stopped:
                break
            if delta:
                yield delta
            if stop.wait(min(15, max(0, end - time.monotonic()))):
                break

    def start_monitor(self, stop):
        mode = self.get_capabilities()["monitor"]
        if mode == "UNSUPPORTED":
            raise DriverError("UNSUPPORTED")
        end = time.monotonic() + 8 * 3600
        try:
            if mode == "POLLING":
                yield from self._poll(stop, end)
                return
            if stop.is_set():
                return
            self._run("terminal monitor", 20)
            decoder = codecs.getincrementaldecoder("utf8")("replace")
            while not self.stopped and not stop.is_set() and time.monotonic() < end:
                try:
                    chunk = self.channel.recv(32768)
                except TimeoutError:
                    continue
                except (OSError, EOFError, SSHException):
                    if stop.is_set() or self.stopped:
                        break
                    raise DriverError("DISCONNECTED") from None
                if not chunk:
                    if stop.is_set() or self.stopped:
                        break
                    raise DriverError("DISCONNECTED")
                text = _clean(decoder.decode(chunk))
                if text:
                    yield text
        finally:
            self.disconnect()

    def stop_monitor(self):
        self.stopped = True
        self.disconnect()


def _jump_ping(device, cidrs, argv):
    if not device.jump:
        raise DriverError("JUMP_REQUIRED")
    with ExitStack() as stack:
        client = _connect(
            stack, device.jump, resolve(device.jump.host, cidrs), role="JUMP"
        )
        channel = client.open_session(timeout=15)
        stack.callback(channel.close)
        channel.settimeout(5)
        _bounded_call(
            channel, lambda: channel.exec_command("LC_ALL=C " + " ".join(argv))
        )
        output = bytearray()
        end = time.monotonic() + 6
        while time.monotonic() < end:
            chunk = channel.recv(4096)
            if not chunk:
                break
            output.extend(chunk)
            if len(output) > 16384:
                raise DriverError("JUMP_PROBE")
        while not channel.exit_status_ready() and time.monotonic() < end:
            time.sleep(0.05)
        if not channel.exit_status_ready() or channel.recv_stderr_ready():
            raise DriverError("JUMP_PROBE")
        return channel.recv_exit_status(), bytes(output)


def probe(device, cidrs, via_jump=False):
    cidrs = tuple(cidrs)
    addr = resolve(device.target.host, cidrs)
    argv = ["/usr/bin/ping", "-n", "-c", "2", "-W", "1", "-w", "4", addr]
    try:
        if via_jump:
            rc, output = _jump_ping(device, cidrs, argv)
        else:
            p = subprocess.run(
                argv, env={"LC_ALL": "C"}, capture_output=True, timeout=6
            )
            if p.stderr:
                raise DriverError("PROBE_ERROR")
            rc, output = p.returncode, p.stdout
    except DriverError:
        raise
    except (OSError, EOFError, SSHException, subprocess.TimeoutExpired):
        raise DriverError("JUMP_PROBE" if via_jump else "PROBE_ERROR") from None
    summary = re.search(rb"(?m)^2 packets transmitted, ([012]) received,", output)
    times = re.search(rb"min/avg/max/\w+ = [\d.]+/([\d.]+)/", output)
    if not summary or rc not in (0, 1):
        raise DriverError("PROBE_ERROR")
    received = int(summary.group(1))
    if received and not times:
        raise DriverError("PROBE_ERROR")
    return dict(
        sent=2,
        received=received,
        loss=(2 - received) * 50,
        rtt=float(times.group(1)) if received else None,
        origin="jump" if via_jump else "direct",
        time=time.time(),
    )


def health(previous_misses, received):
    if received not in (0, 1, 2):
        return "PROBE_ERROR", previous_misses
    if received:
        return ("UP" if received == 2 else "DEGRADED"), 0
    misses = previous_misses + 1
    return ("DOWN" if misses >= 3 else "DEGRADED"), misses
