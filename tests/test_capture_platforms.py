"""API -> job -> worker -> stored log for all seven platforms, with VRF / VDOM / context / vsys.

The production driver talks SSH to tests/simulator.py (see tests/test_platforms.py). It runs in a
separate process with its own DB, key and data directory.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run():
    from contextlib import ExitStack
    from unittest.mock import patch
    import secrets

    with tempfile.TemporaryDirectory() as root:
        os.environ.update(
            JASMINE_DATA=root,
            JASMINE_KEY=root + "/key",
            JASMINE_ORIGIN="https://testserver",
            JASMINE_ADMIN_IPS="testclient",
            JASMINE_CIDRS="192.0.2.0/24",
            DATABASE_URL="sqlite:///" + root + "/test.db",
        )
        from backend import db, worker
        from backend.api import app
        from backend.drivers import catalog
        from fastapi.testclient import TestClient
        from tests.simulator import PROFILES
        from tests import test_platforms as lab

        db.Base.metadata.create_all(db.engine)
        password = secrets.token_urlsafe(20)
        db.init(password)
        with db.DB.begin() as session:
            # Configuration backups need explicit approval; approve them for this run.
            for r in session.query(db.Resource).filter_by(kind="commands"):
                if r.data["code"] in ("config", "config_context"):
                    r.data = r.data | {"approved": True}
        prefix = "/api/v1/"
        hosts = {"192.0.2.%d" % (10 + i): os_ for i, os_ in enumerate(catalog.PLATFORMS)}
        hosts["192.0.2.30"] = "NX-OS"  # HSRP feature disabled on this one

        with ExitStack() as stack:
            client = stack.enter_context(TestClient(
                app, base_url="https://testserver", headers={"Origin": "https://testserver"}))
            sessions = []

            def connect(address, *a, **kw):
                platform = hosts[address[0]]
                env = lab.Lab(platform, True, ("redundancy",) if address[0] == "192.0.2.30" else (), stack)
                env.sessions = sessions
                return env.connect()

            stack.enter_context(patch("socket.create_connection", side_effect=connect))

            def post(path, **p):
                r = client.post(prefix + path, json=p)
                assert r.is_success, (path, r.status_code, r.text)
                return r.json()

            client.headers["X-CSRF-Token"] = post(
                "auth/login", username="admin", provider="local", password=password)["csrf"]
            cred = post("credentials", name="reader", username="netops", password="read-only-pw")
            commands = []
            for page in range(1, 10):
                items = client.get(prefix + "commands?page_size=300&page=%d" % page).json()["items"]
                commands += items
                if len(items) < 300:
                    break
            assert all(c.get("category") for c in commands), "every seeded command is labelled"
            devices = {}
            for host, platform in hosts.items():
                devices[host] = post(
                    "devices", name=platform.replace("-", "") + host.split(".")[-1], host=host,
                    os=platform, credential_id=cred["id"], fingerprint=lab.HOST_KEY.fingerprint,
                    contexts=list(PROFILES[platform]["contexts"]))
            for host, dev in devices.items():
                platform = hosts[host]
                chosen = [c for c in commands if c["os"] == platform and c["approved"]]
                contexts = list(PROFILES[platform]["contexts"])
                job = post("jobs", device_ids=[dev["id"]],
                           include_command_version_ids=[c["id"] for c in chosen],
                           contexts={dev["id"]: contexts})
                with db.DB() as s:
                    tasks = [r.id for r in s.query(db.Record).filter_by(kind="task")
                             if r.data["parent"] == job["id"]]
                for task in tasks:
                    worker.execute.run(task)
                result = client.get(prefix + "jobs/" + job["id"]).json()
                expected = "PARTIAL" if host == "192.0.2.30" else "SUCCESS"
                assert result["status"] == expected, (platform, result)
                capture = next(a for a in client.get(prefix + "captures").json()["items"]
                               if a["job_id"] == job["id"])
                text = client.get(prefix + "artifacts/" + capture["id"]).json()["text"]
                for c in chosen:
                    assert "--- COMMAND: " + c["command"] + " ---" in text or catalog.SPECS[platform][c["code"]].scope == "context", (platform, c["command"])
                    if c["contextual"]:
                        for ctx in contexts:
                            assert "--- COMMAND: " + ctx + " / " + c["command"] + " ---" in text, (platform, ctx, c["command"])
                # Secrets in configuration output are masked in the normal view.
                assert "read-only-pw" not in text
                if expected == "PARTIAL":
                    i = text.index("--- COMMAND: show hsrp brief ---")
                    assert "show ip bgp summary" in text, "later commands still ran"
                    assert "Invalid command" in text[i:i + 400], text[i:i + 400]
                print(platform, host, result["status"], len(chosen), "commands", len(text), "bytes")
        print("CAPTURE_PLATFORMS_OK")


def test_capture_all_platforms():
    env = {k: v for k, v in os.environ.items() if not k.startswith("JASMINE_")}
    proc = subprocess.run([sys.executable, __file__], cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0 and "CAPTURE_PLATFORMS_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-6000:]


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    run()
