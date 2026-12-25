#!/usr/bin/env python3
"""Simulated read-only CLIs for the seven supported platforms.

tests/test_platforms.py drives it over real SSH, and the installation test VM uses it as a
login shell. It reproduces what the driver depends on: login banners, prompts (including
read-only and context prompts), paging, vendor error messages, VRF / VDOM / security context /
vsys switching and per-protocol sample output. Every received line is recorded so tests can
prove that nothing outside the registered catalogue reached the device.

It is a test double: it does not prove that a command exists on a given OS release.
"""

import importlib.util
import os
import re
import sys
from pathlib import Path

# Load the catalogue file alone: a login shell on a plain host has no paramiko or backend deps.
_spec = importlib.util.spec_from_file_location(
    "jasmine_catalog", Path(__file__).resolve().parents[1] / "backend" / "drivers" / "catalog.py")
catalog = importlib.util.module_from_spec(_spec)
sys.modules["jasmine_catalog"] = catalog  # dataclasses resolve the module by name
_spec.loader.exec_module(catalog)

PAGE = 20
XR_TIME = "Thu Dec 25 10:00:00.123 JST"

PROFILES = {
    "IOS": dict(
        host="BR-RTR1", prompt="{host}#", pager="terminal length 0", more=" --More-- ",
        error="% Invalid input detected at '^' marker.",
        banner="\r\n**********\r\nAuthorized access only. Access denied to unauthorized users.\r\n**********\r\n\r\n",
        contexts=("CUST-A", "MGMT"),
    ),
    "IOS-XE": dict(
        host="CORE-SW1", prompt="{host}#", pager="terminal length 0", more=" --More-- ",
        error="% Invalid input detected at '^' marker.",
        banner="\r\nUnauthorized access is prohibited.\r\n\r\n",
        contexts=("CUST-A", "MGMT"),
    ),
    "IOS-XR": dict(
        host="RP/0/RSP0/CPU0:PE1", prompt="{host}#", pager="terminal length 0", more=" --More-- ",
        error="% Invalid input detected at '^' marker.",
        banner="\r\n\r\nIMPORTANT: authorised use only.\r\n\r\n",
        contexts=("CUST-A", "MGMT"),
    ),
    "NX-OS": dict(
        host="DC-LEAF1", prompt="{host}#", pager="terminal length 0", more="--More--",
        error="% Invalid command at '^' marker.",
        banner="\r\nCisco Nexus Operating System (NX-OS) Software\r\nTAC support: http://www.cisco.com/tac\r\n\r\n",
        contexts=("CUST-A", "MGMT"),
    ),
    "ASA": dict(
        host="EDGE-FW", prompt="{host}{ctx}#", pager="terminal pager 0", more="<--- More --->",
        error="ERROR: % Invalid input detected at '^' marker.",
        banner="\r\nType help or '?' for a list of available commands.\r\n",
        contexts=("admin", "CUST-A"),
    ),
    "FortiOS": dict(
        host="FGT60F", prompt="{host} $ ", pager=None, more="--More-- ",
        error="Command fail. Return code -61",
        banner="\r\nWARNING: only authorised administrators may log in.\r\n\r\n",
        contexts=("root", "CUST-A"),
    ),
    "PAN-OS": dict(
        host="admin@PA-3220(active)", prompt="{host}> ", pager="set cli pager off", more="---(more 30%)---",
        error="Unknown command: {word}",
        banner="\r\nLast login: Wed Dec 24 09:12:44 2026 from 192.0.2.10\r\n\r\n"
        "Number of failed attempts since last successful login: 0\r\n\r\n\x1b[?1h\x1b=",
        contexts=("vsys1", "vsys2"),
    ),
}


def _vrf_pattern(template):
    return re.compile(re.escape(template).replace(re.escape("{vrf}"), r"(?P<ctx>\S+)") + r"\Z")


class Simulator:
    """One CLI session. feed() returns output for one line; prompt() the current prompt."""

    def __init__(self, platform, multi=True, disabled=(), username="netops"):
        if platform not in PROFILES:
            raise ValueError(platform)
        self.os = platform
        self.profile = PROFILES[platform]
        # multi: VRFs exist, FortiOS runs multi-VDOM, ASA multiple-context, PAN-OS multi-vsys.
        self.multi = multi
        self.contexts = self.profile["contexts"] if multi else ()
        self.disabled = set(disabled)
        self.paged = True
        self.ctx = None  # ASA: current security context; PAN-OS: target vsys
        self.history = []
        self.closed = False
        self.username = username
        self.specs = catalog.SPECS[platform]

    # --- presentation ----------------------------------------------------------------------
    def prompt(self):
        p = self.profile
        if self.os == "ASA":
            return p["prompt"].format(host=p["host"], ctx="/" + self.ctx if self.ctx else "")
        return p["prompt"].format(host=p["host"])

    def banner(self):
        return self.profile["banner"]

    def error(self, line):
        word = (line.split() or [""])[0]
        return self.profile["error"].format(word=word)

    # --- command handling ------------------------------------------------------------------
    def feed(self, line):
        line = line.strip()
        self.history.append(line)
        if not line:
            return ""
        if line in ("exit", "quit", "logout"):
            self.closed = True
            return ""
        if line == self.profile["pager"]:
            self.paged = False
            return ""
        if re.match(r"(conf(igure)?|config)\b", line) or line.startswith(("set ", "delete ", "edit ")):
            if not line.startswith("set system setting target-vsys ") and line != "set cli pager off":
                return "% Configuration commands are not allowed for this read-only account"
        if self.os == "FortiOS":
            return self.forti(line)
        if self.os == "ASA":
            return self.asa(line)
        if self.os == "PAN-OS":
            return self.panos(line)
        return self.cisco(line)

    def lookup(self, line, scope=None):
        """The registered code for a line; one string may serve two scopes (config)."""
        codes = [c for c, spec in self.specs.items() if spec.cli == line]
        for code in codes:
            if scope is None or self.specs[code].scope == scope:
                return code
        return codes[0] if codes else None

    def cisco(self, line):
        code = self.lookup(line)
        if code:
            return self.output(code, None)
        for code, spec in self.specs.items():
            if spec.vrf:
                m = _vrf_pattern(spec.vrf).match(line)
                if m:
                    if m["ctx"] not in self.contexts:
                        return "% VRF " + m["ctx"] + " does not exist"
                    return self.output(code, m["ctx"])
        return self.error(line)

    def forti(self, line):
        scope = None
        if line.startswith("sudo "):
            if not self.multi:
                return "Unknown action 0"
            parts = line.split(" ", 2)
            if len(parts) < 3:
                return "Command fail. Return code -1"
            scope, line = parts[1], parts[2]
            if scope != "global" and scope not in self.contexts:
                return "Command fail. Return code -3"
        wanted_scope = {None: "top", "global": "global"}.get(scope, "context")
        code = self.lookup(line, wanted_scope if self.multi else None)
        if not code:
            return self.error(line)
        spec = self.specs[code]
        if self.multi:
            # Multi-VDOM: only the top-level full configuration works without a scope.
            wanted = {"top": None, "global": "global"}.get(spec.scope, "vdom")
            actual = None if scope is None else ("global" if scope == "global" else "vdom")
            if wanted != actual:
                return "Command fail. Return code -61"
        elif scope is not None:
            return "Unknown action 0"
        return self.output(code, scope if scope not in (None, "global") else None)

    def asa(self, line):
        if line == "changeto system":
            self.ctx = None
            return ""
        m = re.fullmatch(r"changeto context (\S+)", line)
        if m:
            if not self.multi:
                return "ERROR: % Invalid input detected at '^' marker."
            if m[1] not in self.contexts:
                return "ERROR: Context " + m[1] + " does not exist"
            self.ctx = m[1]
            self.paged = True  # The pager setting follows the context configuration.
            return ""
        code = self.lookup(line, ("context" if self.ctx else "global") if self.multi else None)
        if not code:
            return self.error(line)
        if self.multi:
            scope = self.specs[code].scope
            if scope == "context" and self.ctx is None:
                return "ERROR: Command not valid in system context"
            if scope != "context" and self.ctx is not None:
                return "ERROR: Command not valid in a user context"
        return self.output(code, self.ctx)

    def panos(self, line):
        m = re.fullmatch(r"set system setting target-vsys (\S+)", line)
        if m:
            if m[1] == "none":
                self.ctx = None
                return "Session target vsys changed to none"
            if m[1] not in self.contexts:
                return "Server error : " + m[1] + " is not a valid vsys"
            self.ctx = m[1]
            return "Session target vsys changed to " + m[1]
        code = self.lookup(line)
        if not code:
            return "Invalid syntax." if line.startswith("show ") else self.error(line)
        scope = self.specs[code].scope
        return self.output(code, self.ctx if scope == "context" else None)

    # --- sample output ---------------------------------------------------------------------
    def output(self, code, ctx):
        info = catalog.INFO[code]
        if info["category"] in self.disabled or code in self.disabled:
            return self.error(self.specs[code].cli)
        text = SAMPLES.get(code, _generic)(self, code, ctx)
        if self.os == "IOS-XR":
            text = XR_TIME + "\n" + text
        return text

    def where(self, ctx):
        return {"FortiOS": "VDOM", "ASA": "context", "PAN-OS": "vsys"}.get(self.os, "VRF") + " " + (ctx or "default")


def _generic(sim, code, ctx):
    info = catalog.INFO[code]
    return "{} {} ({})\n{}".format(sim.os, info["en"], sim.where(ctx), "\n".join(
        "  entry {:02d} {} {}".format(i, code, ctx or "default") for i in range(1, 4)))


def _version(sim, code, ctx):
    return {
        "IOS": "Cisco IOS Software, ISR Software (X86_64_LINUX_IOSD-UNIVERSALK9-M), Version 15.9(3)M9\nBR-RTR1 uptime is 12 weeks, 2 days",
        "IOS-XE": "Cisco IOS XE Software, Version 17.09.04a\nCORE-SW1 uptime is 3 weeks, 1 day",
        "IOS-XR": "Cisco IOS XR Software, Version 7.9.2\nPE1 uptime is 40 weeks",
        "NX-OS": "Cisco Nexus Operating System (NX-OS) Software\n  NXOS: version 10.3(4a)",
        "ASA": "Cisco Adaptive Security Appliance Software Version 9.18(4)\nEDGE-FW up 30 days",
        "FortiOS": "Version: FortiGate-60F v7.4.5,build2702,240719 (GA.M)\nVirtual domain configuration: "
        + ("multiple" if sim.multi else "disable"),
        "PAN-OS": "hostname: PA-3220\nsw-version: 11.1.4-h7\nmulti-vsys: " + ("on" if sim.multi else "off"),
    }[sim.os]


def _config(sim, code, ctx):
    secret = {
        "FortiOS": "    set password ENC SH2nR0Q3Zb2y",
        "PAN-OS": "  phash $5$abcdefgh$xyz;",
        "ASA": "enable password 8Ry2YjIyt7RRXU24 encrypted",
    }.get(sim.os, "username netops secret 9 $9$abcdefghijkl")
    return "! {} configuration ({})\nhostname {}\n{}\nend".format(
        sim.os, sim.where(ctx), PROFILES[sim.os]["host"], secret)


def _routes(sim, code, ctx):
    # Long enough to exercise paging when the pager is still on (FortiOS cannot disable it).
    net = {"CUST-A": 10, "MGMT": 172, "DMZ": 192, "CUST-B": 11}.get(ctx, 198)
    lines = ["Routing table: " + sim.where(ctx)]
    lines += ["O    {}.{}.{}.0/24 [110/{}] via 192.0.2.{}, 00:12:{:02d}".format(
        net, i // 250, i % 250, 10 + i, 1 + i % 2, i % 60) for i in range(45)]
    return "\n".join(lines)


def _bgp(sim, code, ctx):
    asn = "65001"
    if sim.os == "PAN-OS":
        return "  virtual router: default\n  router id: 192.0.2.1\n  local AS: {}\n  peer 192.0.2.2 AS 65002 Established".format(asn)
    if sim.os == "FortiOS":
        return "VRF 0 BGP router identifier 192.0.2.1, local AS number {} ({})\nNeighbor        V    AS MsgRcvd MsgSent   TblVer  InQ OutQ Up/Down  State/PfxRcd\n192.0.2.2       4 65002    1201    1199       12    0    0 1d02h           12".format(asn, sim.where(ctx))
    return "BGP router identifier 192.0.2.1, local AS number {} ({})\nNeighbor        V    AS MsgRcvd MsgSent   TblVer  InQ OutQ Up/Down  State/PfxRcd\n192.0.2.2       4 65002    1201    1199       12    0    0 1d02h           12\n192.0.2.6       4 65003     812     810       12    0    0 3d01h            8".format(asn, sim.where(ctx))


def _ospf(sim, code, ctx):
    if sim.os == "PAN-OS":
        return "  virtual router: default\n  neighbor address 192.0.2.5 area 0.0.0.0 status full"
    return "OSPF neighbors ({})\nNeighbor ID     Pri   State           Dead Time   Address         Interface\n192.0.2.21        1   FULL/DR         00:00:35    192.0.2.21      Gi0/0/1\n192.0.2.22        1   FULL/BDR        00:00:33    192.0.2.22      Gi0/0/2".format(sim.where(ctx))


def _hsrp(sim, code, ctx):
    return "                     P indicates configured to preempt.\nInterface   Grp  Pri P State   Active          Standby         Virtual IP\nVl10        10   110 P Active  local           192.0.2.3       192.0.2.1\nVl20        20   100 P Standby 192.0.2.67      local           192.0.2.65"


def _bfd(sim, code, ctx):
    if sim.os == "FortiOS":
        return "OurAddress       NeighAddress     State      Interface    LDesc/RDesc\n192.0.2.1        192.0.2.2        UP         port1        1/1"
    return "IPv4 Sessions ({})\nNeighAddr        LD/RD         RH/RS     State     Int\n192.0.2.2        4097/4097     Up        Up        Gi0/0/1\n192.0.2.6        4098/4100     Up        Up        Gi0/0/2".format(sim.where(ctx))


def _ha(sim, code, ctx):
    return {
        "ASA": "Failover On\nThis host: Primary - Active\nOther host: Secondary - Standby Ready",
        "FortiOS": "HA Health Status: OK\nMode: HA A-P\nPrimary: FGT60F, FGT60FTK2209XXXX",
        "PAN-OS": "Group 1:\n  Mode: Active-Passive\n  Local Information:\n    State: active",
    }.get(sim.os, "Redundant System Information :\n       Current Software state = ACTIVE\n  Peer Processor Information :\n       Current Software state = STANDBY HOT")


SAMPLES = dict(
    version=_version, config=_config, config_context=_config, routing=_routes,
    bgp_summary=_bgp, ospf_neighbors=_ospf, hsrp=_hsrp, bfd=_bfd, ha=_ha,
)


def serve(sim, read, write):
    """Run one interactive session. read(n) returns bytes ('' when closed); write(bytes)."""
    def out(text):
        write(text.replace("\r\n", "\n").replace("\n", "\r\n").encode())

    out(sim.banner())
    out(sim.prompt())
    buffer = b""
    while not sim.closed:
        chunk = read(1024)
        if not chunk:
            return
        buffer += chunk
        while b"\n" in buffer or b"\r" in buffer:
            line, _, buffer = re.split(rb"(\r\n|\r|\n)", buffer, maxsplit=1)
            text = line.decode("utf8", "replace")
            out(text + "\n")  # terminal echo
            result = sim.feed(text)
            if sim.closed:
                return
            lines = result.split("\n") if result else []
            while sim.paged and len(lines) > PAGE:
                out("\n".join(lines[:PAGE]) + "\n" + sim.profile["more"])
                lines = lines[PAGE:]
                key = buffer[:1] or read(1)
                buffer = buffer[1:]
                if not key or key in (b"q", b"Q"):
                    lines = []
                    break
            if lines:
                out("\n".join(lines) + "\n")
            out(sim.prompt())


USERS = {
    "ios": "IOS", "iosxe": "IOS-XE", "iosxr": "IOS-XR", "nxos": "NX-OS",
    "asa": "ASA", "fortios": "FortiOS", "panos": "PAN-OS",
}


def main():
    """Login shell: the OS comes from the user name suffix (netops-nxos) or JASMINE_SIM_OS."""
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    platform = os.environ.get("JASMINE_SIM_OS") or USERS.get(user.rsplit("-", 1)[-1], "IOS-XE")
    sim = Simulator(platform, username=user)
    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
    if os.isatty(stdin):
        import tty
        tty.setraw(stdin)

    def write(data):
        os.write(stdout, data)

    serve(sim, lambda n: os.read(stdin, n), write)


if __name__ == "__main__":
    main()
