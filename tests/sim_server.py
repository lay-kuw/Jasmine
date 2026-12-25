#!/usr/bin/env python3
"""Seven simulated appliances (tests/simulator.py) as real SSH servers for a test install.

    python tests/sim_server.py --listen 0.0.0.0 --password 'secret' [--key-dir DIR]

Ports 2201-2207 answer as IOS, IOS-XE, IOS-XR, NX-OS, ASA, FortiOS and PAN-OS with VRFs, VDOMs,
security contexts and vsys. Any user name is accepted with the given password. The host key is
kept in --key-dir so the fingerprint registered in Jasmine Hub stays valid across restarts.
Only for test environments: it answers every registered command with sample output.
"""

import argparse
import socket
import sys
import threading
from pathlib import Path

import paramiko

sys.path.insert(0, str(Path(__file__).resolve().parent))
from simulator import Simulator, serve  # noqa: E402

PORTS = {2201: "IOS", 2202: "IOS-XE", 2203: "IOS-XR", 2204: "NX-OS", 2205: "ASA", 2206: "FortiOS", 2207: "PAN-OS"}


class Server(paramiko.ServerInterface):
    def __init__(self, platform, password):
        self.platform, self.password, self.user = platform, password, None

    def check_auth_password(self, username, password):
        if password == self.password:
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
        sim = Simulator(self.platform, username=self.user)

        def run():
            try:
                serve(sim, channel.recv, channel.sendall)
            except (OSError, EOFError):
                pass
            finally:
                channel.close()

        threading.Thread(target=run, daemon=True).start()
        return True


def handle(conn, platform, key, password):
    transport = paramiko.Transport(conn)
    transport.add_server_key(key)
    try:
        transport.start_server(server=Server(platform, password))
        while transport.is_active():
            transport.join(30)
    except (paramiko.SSHException, OSError, EOFError):
        pass
    finally:
        transport.close()


def listen(address, port, platform, key, password):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((address, port))
    sock.listen(32)
    while True:
        conn, _ = sock.accept()
        threading.Thread(target=handle, args=(conn, platform, key, password), daemon=True).start()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--listen", default="127.0.0.1")
    ap.add_argument("--password", required=True)
    ap.add_argument("--key-dir", default=str(Path.home() / ".jasmine-sim"))
    args = ap.parse_args()
    folder = Path(args.key_dir)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "host_rsa"
    if not path.exists():
        paramiko.RSAKey.generate(3072).write_private_key_file(str(path))
        path.chmod(0o600)
    key = paramiko.RSAKey.from_private_key_file(str(path))
    print("host key fingerprint", key.fingerprint, flush=True)
    for port, platform in PORTS.items():
        threading.Thread(target=listen, args=(args.listen, port, platform, key, args.password), daemon=True).start()
        print("listening", args.listen, port, platform, flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
