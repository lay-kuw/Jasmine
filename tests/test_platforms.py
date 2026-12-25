"""Every registered command on all seven platforms, over real SSH, against tests/simulator.py.

Each connection is a socketpair to an in-process paramiko server whose shell is the simulator,
so host key pinning, password authentication, PTY, banners, prompts, paging, error detection and
VRF / VDOM / security context / vsys switching all run through the production driver code.
"""

from contextlib import ExitStack, contextmanager
import socket
import threading
from unittest.mock import patch

import paramiko
import pytest

from backend import drivers as d
from backend.drivers import catalog
from tests.simulator import PROFILES, SAMPLES, Simulator, serve

NET = ("192.0.2.0/24",)
HOST_KEY = paramiko.RSAKey.generate(2048)
PLATFORMS = catalog.PLATFORMS


class Server(paramiko.ServerInterface):
    def __init__(self, lab):
        self.lab = lab
        self.user = None

    def check_auth_password(self, username, password):
        if password == "read-only-pw":
            self.user = username
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_pty_request(self, *args):
        return True

    def check_channel_shell_request(self, channel):
        sim = Simulator(self.lab.os, self.lab.multi, self.lab.disabled, self.user)
        self.lab.sessions.append(sim)

        def run():
            try:
                serve(sim, channel.recv, channel.sendall)
            except (OSError, EOFError):
                pass
            finally:
                channel.close()

        threading.Thread(target=run, daemon=True).start()
        return True


class Lab:
    def __init__(self, platform, multi, disabled, stack):
        self.os, self.multi, self.disabled = platform, multi, disabled
        self.sessions = []
        self.stack = stack

    def connect(self, *args, **kwargs):
        client, server = socket.socketpair()
        self.stack.callback(client.close)
        self.stack.callback(server.close)
        transport = paramiko.Transport(server)
        self.stack.callback(transport.close)
        transport.add_server_key(HOST_KEY)
        transport.start_server(event=threading.Event(), server=Server(self))
        return client


@contextmanager
def lab(platform, multi=True, disabled=()):
    with ExitStack() as stack:
        env = Lab(platform, multi, disabled, stack)
        stack.enter_context(patch("socket.create_connection", side_effect=env.connect))
        yield env


def device(platform, contexts=None, multi=True, **kw):
    target = d.Endpoint("192.0.2.10", "netops", HOST_KEY.fingerprint, password="read-only-pw")
    if contexts is None:
        contexts = PROFILES[platform]["contexts"] if multi else ()
    return d.Device(platform, target, contexts=tuple(contexts), **kw)


def allowed_lines(platform, contexts):
    """Everything the driver may legitimately send: registered commands and scope switches."""
    lines = {"", d._PREP.get(platform, "")}
    for spec in catalog.SPECS[platform].values():
        lines.add(spec.cli)
        lines.add("sudo global " + spec.cli)
        for ctx in contexts:
            if spec.vrf:
                lines.add(spec.vrf.replace("{vrf}", ctx))
            lines.add("sudo " + ctx + " " + spec.cli)
    for ctx in contexts:
        lines |= {"changeto context " + ctx, "set system setting target-vsys " + ctx}
    return lines | {"changeto system", "set system setting target-vsys none"}


@pytest.mark.parametrize("multi", (True, False), ids=("contexts", "single"))
@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_registered_command(platform, multi):
    dev = device(platform, multi=multi)
    codes = list(catalog.SPECS[platform])
    steps = d.plan(dev, codes, dev.contexts)
    with lab(platform, multi) as env, d.Driver(dev, NET) as driver:
        results = {}
        for ctx, code in steps:
            results[ctx, code] = driver.execute_registered(code, ctx)
    sim = env.sessions[0]
    assert len(env.sessions) == 1, "one SSH session for the whole plan"
    # Every command ran, context-aware ones once per context.
    assert {code for _, code in steps} == set(codes)
    for ctx in dev.contexts:
        ran = {code for c, code in steps if c == ctx}
        assert ran == {c for c in codes if catalog.contextual(platform, c)}
    for (ctx, code), text in results.items():
        assert text.strip(), (ctx, code)
        assert sim.prompt().strip() not in text and "--More--" not in text, (ctx, code)
        if code not in SAMPLES or code == "routing":
            # Output came from the intended VRF / VDOM / context / vsys.
            assert sim.where(ctx) in text, (ctx, code, text)
    # Paging was handled (FortiOS cannot disable it), and nothing outside the catalogue was sent.
    routing = results[next(k for k in results if k[1] == "routing")]
    assert len([line for line in routing.splitlines() if line.startswith("O ")]) == 45
    assert set(sim.history) <= allowed_lines(platform, dev.contexts), set(sim.history) - allowed_lines(platform, dev.contexts)
    assert not any(line.split()[:1] in (["configure"], ["config"], ["conf"], ["edit"]) for line in sim.history)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_context_switching(platform):
    dev = device(platform)
    first, second = dev.contexts
    with lab(platform) as env, d.Driver(dev, NET) as driver:
        a = driver.execute_registered("arp" if platform != "PAN-OS" else "security_policy", first)
        b = driver.execute_registered("arp" if platform != "PAN-OS" else "security_policy", second)
        after = driver.get_device_info()
    sim = env.sessions[0]
    assert sim.where(first) in a and sim.where(second) in b
    assert after.strip()
    if platform == "ASA":
        i = sim.history.index("changeto context " + second)
        assert sim.history[i:i + 4] == ["changeto context " + second, "terminal pager 0", "show arp", "changeto system"]
        assert sim.ctx is None
    if platform == "PAN-OS":
        assert sim.ctx is None and "set system setting target-vsys none" in sim.history
    if platform == "FortiOS":
        assert "sudo " + first + " get system arp" in sim.history
        assert "sudo global get system status" in sim.history


@pytest.mark.parametrize("platform", PLATFORMS)
def test_unknown_context_is_an_error(platform):
    dev = device(platform, contexts=("GHOST",))
    code = "security_policy" if platform == "PAN-OS" else "arp"
    with lab(platform) as env, d.Driver(dev, NET) as driver:
        with pytest.raises(d.DriverError, match="CLI_ERROR"):
            driver.execute_registered(code, "GHOST")
        # The session survives and returns to the login scope.
        assert driver.get_device_info().strip()
    assert len(env.sessions) == 1
    assert env.sessions[0].ctx is None


@pytest.mark.parametrize("platform", PLATFORMS)
def test_disabled_feature_does_not_end_session(platform):
    feature = {"FortiOS": "bgp", "PAN-OS": "bgp", "ASA": "ospf"}.get(platform, "redundancy")
    code = next(c for c in catalog.SPECS[platform] if catalog.INFO[c]["category"] == feature)
    with lab(platform, multi=False, disabled=(feature,)) as env, d.Driver(device(platform, multi=False), NET) as driver:
        with pytest.raises(d.DriverError, match="CLI_ERROR") as err:
            driver.execute_registered(code)
        assert err.value.partial  # the vendor message is kept for the log
        assert driver.get_device_info().strip()
    assert len(env.sessions) == 1


def test_fortios_scoped_vdom_account():
    # Older FortiOS without "sudo": a VDOM-restricted read-only account on the same appliance.
    scoped = d.Endpoint("192.0.2.10", "vdom-reader", HOST_KEY.fingerprint, password="read-only-pw")
    dev = device("FortiOS", contexts=("CUST-A",), context_targets={"CUST-A": scoped})
    with lab("FortiOS", multi=False) as env, d.Driver(dev, NET) as driver:
        assert "VDOM default" in driver.execute_registered("arp", "CUST-A")
    assert [s.username for s in env.sessions] == ["netops", "vdom-reader"]
    assert "get system arp" in env.sessions[1].history


def test_read_only_prompts():
    # FortiOS read-only administrators get "$"; PAN-OS adds the HA state; XR has a node path.
    for platform in ("FortiOS", "PAN-OS", "IOS-XR", "ASA"):
        with lab(platform, multi=False), d.Driver(device(platform, multi=False), NET) as driver:
            assert driver.get_device_info().strip()
            assert driver.prompt == Simulator(platform, multi=False).prompt().strip()


def test_plan_semantics():
    codes = ["version", "routing", "bgp_summary", "hsrp"]
    ios = device("IOS-XE", contexts=("A", "B"))
    assert d.plan(ios, codes) == [(None, c) for c in codes]
    assert d.plan(ios, codes, ("A",)) == [(None, c) for c in codes] + [("A", "routing"), ("A", "bgp_summary")]
    fgt = device("FortiOS", contexts=("root", "DMZ"))
    # No default VDOM exists for per-VDOM commands: they run in every registered VDOM.
    assert d.plan(fgt, codes) == [(None, "version"), ("root", "routing"), ("root", "bgp_summary"), ("DMZ", "routing"), ("DMZ", "bgp_summary")]
    assert d.plan(device("FortiOS", contexts=()), codes) == [(None, "version"), (None, "routing"), (None, "bgp_summary")]
    pan = device("PAN-OS", contexts=("vsys2",))
    assert d.plan(pan, ["version", "security_policy"], ("vsys2",)) == [(None, "version"), (None, "security_policy"), ("vsys2", "security_policy")]


def test_catalogue_is_read_only_and_covers_protocols():
    words = ("show ", "get ", "diagnose ", "execute sensor", "execute dhcp lease-list", "request license info")
    for platform, specs in catalog.SPECS.items():
        for code, spec in specs.items():
            for cli in filter(None, (spec.cli, spec.vrf)):
                assert cli.startswith(words), (platform, cli)
                assert not any(w in cli.split() for w in ("configure", "clear", "reload", "delete", "write", "copy", "edit")), cli
            assert spec.vrf is None or platform in catalog.VRF_OS
    covered = {cat for code in catalog.SPECS["IOS-XE"] for cat in [catalog.INFO[code]["category"]]}
    assert {"bgp", "ospf", "eigrp", "isis", "bfd", "redundancy", "multicast", "mpls", "vpn"} <= covered
    for platform in PLATFORMS:
        assert {"version", "routing", "bgp_summary", "ospf_neighbors", "bfd", "ha"} <= set(catalog.SPECS[platform]), platform
    for platform in catalog.VRF_OS:
        assert {"hsrp", "vrrp", "bgp_neighbors", "ospf_database", "pim_neighbors"} <= set(catalog.SPECS[platform])


def test_command_document_is_current():
    from pathlib import Path
    doc = Path(__file__).resolve().parents[1] / "docs" / "commands.md"
    assert doc.read_text() == catalog.markdown() + "\n", "python -m backend.drivers.catalog > docs/commands.md"
