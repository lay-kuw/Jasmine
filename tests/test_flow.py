"""Run as a separate process with a new DB, key and data directory."""

import os, secrets, tempfile, time
from unittest.mock import patch


class Fixture:
    def __init__(self, *a):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def execute_registered(self, code, ctx, **kw):
        return f"{code} {ctx} password private-value"

    def start_monitor(self, stop):
        yield "hello"
        stop.wait(5)


def run():
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(
            JASMINE_DATA=root,
            JASMINE_KEY=root + "/key",
            JASMINE_ORIGIN="https://testserver",
            JASMINE_ADMIN_IPS="testclient",
            DATABASE_URL="sqlite:///" + root + "/test.db",
        )
        from backend import db, terminal, worker
        from backend.api import app
        from fastapi.testclient import TestClient

        db.Base.metadata.create_all(db.engine)
        password = secrets.token_urlsafe(20)
        db.init(password)
        prefix = "/api/v1/"
        with (
            TestClient(
                app,
                base_url="https://testserver",
                headers={"Origin": "https://testserver"},
            ) as client,
            patch("backend.drivers.Driver", Fixture),
        ):

            def post(path, **p):
                r = client.post(prefix + path, json=p)
                assert r.is_success, (r.status_code, r.text)
                return r.json()

            client.headers["X-CSRF-Token"] = post(
                "auth/login", username="admin", provider="local", password=password
            )["csrf"]
            cred = post("credentials", name="test", username="test", password=password)
            assert password not in str(cred)
            ds = [
                post(
                    "devices",
                    name="r" + str(i),
                    host="192.0.2." + str(i),
                    os="IOS",
                    credential_id=cred["id"],
                    contexts=["blue"],
                )["id"]
                for i in (1, 2)
            ]
            cmd = next(
                c["id"]
                for c in client.get(prefix + "commands?page_size=300").json()["items"]
                if c["name"] == "IOS/routing"
            )
            j = post(
                "jobs",
                device_ids=ds,
                include_command_version_ids=[cmd],
                contexts={d: ["blue"] for d in ds},
            )
            with db.DB() as session:
                tasks = [r.id for r in session.query(db.Record).filter_by(kind="task")]
            for task in tasks:
                worker.execute.run(task)
                worker.execute.run(task)
            job = client.get(prefix + "jobs/" + j["id"]).json()
            assert job["status"] == "SUCCESS", job
            ids = [a["id"] for a in client.get(prefix + "captures").json()["items"]]
            assert len(ids) == 2
            log = client.get(prefix + "artifacts/" + ids[0]).json()["text"]
            assert "private-value" not in log and "blue" in log
            assert (
                post("diffs", artifact_ids=ids, command="blue / show ip route")["text"]
                == ""
            )
            assert client.post(
                prefix + "archives", json={"artifact_ids": ids}
            ).content.startswith(b"PK")
            from backend import services, scheduler

            diff = post("diffs", artifact_ids=ids, **{"async": True})
            worker.execute.run(diff["id"])
            saved = client.get(prefix + "diffs/" + diff["id"]).json()
            assert (
                saved["status"] == "SUCCESS"
                and "sealed" not in saved
                and "private-value" not in saved["text"]
            ), saved
            group = post(
                "address-groups",
                name="Test recipients",
                addresses=["user@example.invalid"],
            )
            mail = post("mail-jobs", artifact_ids=ids, address_group_ids=[group["id"]])
            assert mail["recipients"] == ["user@example.invalid"]
            archive = post("archives", artifact_ids=ids, **{"async": True})
            worker.execute.run(archive["id"])
            link = prefix + "archives/" + archive["id"]
            assert client.get(link).json()["status"] == "SUCCESS"
            assert client.get(link + "/download").content.startswith(b"PK")
            with patch.dict(os.environ, {"JASMINE_SERVERS": "mail.example.invalid"}):
                smtp = dict(
                    host="mail.example.invalid",
                    port=587,
                    tls="starttls",
                    allowed=["example.invalid"],
                    sender="hub@example.invalid",
                )
                assert client.put(prefix + "settings/smtp", json=smtp).is_success
                attachment = post(
                    "mail-jobs", diff_id=diff["id"], address_group_ids=[group["id"]]
                )
                with patch(
                    "backend.services.mail._send", return_value="ACCEPTED"
                ) as transport:
                    worker.execute.run(attachment["id"])
                    assert (
                        client.get(prefix + "mail-jobs/" + attachment["id"]).json()[
                            "status"
                        ]
                        == "ACCEPTED"
                    )
                    body = transport.call_args.args[-1]
                    assert b"jasmine-diff.txt" in body and b"jasmine.zip" not in body
            raw = prefix + "artifacts/" + ids[0] + "/raw"
            assert client.get(raw).status_code == 403
            user = client.get(prefix + "auth/me").json()
            assert user["provider"] == "local" and user["permissions"] == []

            def grant(permissions):
                assert client.patch(
                    prefix + "users/" + user["id"], json={"permissions": permissions}
                ).is_success

            grant(["raw"])
            assert "private-value" in client.get(raw).json()["text"]
            with db.DB.begin() as session:
                session.get(db.Artifact, ids[0]).sensitive = True
            assert (
                client.post(prefix + "archives", json={"artifact_ids": ids}).status_code
                == 403
            )
            assert client.get(link + "/download").status_code == 403
            grant(["export_sensitive"])
            assert client.get(raw).status_code == 403
            assert (
                client.post(prefix + "archives", json={"artifact_ids": ids}).status_code
                == 200
            )
            assert (
                client.post(
                    prefix + "mail-jobs",
                    json={"artifact_ids": ids, "address_group_ids": [group["id"]]},
                ).status_code
                == 403
            )
            grant([])
            schedule = post(
                "schedules",
                device_groups=["default"],
                device_ids=[],
                interval=60,
                include_command_version_ids=[cmd],
            )
            third = post(
                "devices",
                name="later",
                host="192.0.2.3",
                os="IOS",
                credential_id=cred["id"],
            )
            with (
                patch("backend.scheduler.execute.apply_async"),
                patch("backend.scheduler.probe.apply_async"),
            ):
                scheduler.tick(schedule["next_run"] + 1)
            events = client.get(prefix + "jobs").json()["items"]
            event = next(
                (e for e in events if e.get("schedule_id") == schedule["id"]), None
            )
            assert event and third["id"] in event["device_ids"], events
            with db.DB.begin() as session:
                viewer = db.User(
                    username="second",
                    password=session.get(db.User, user["id"]).password,
                    roles=["Operator"],
                    groups=["default"],
                )
                session.add(viewer)
                session.flush()
                viewer_id = viewer.id
            streams = [
                post("terminal-sessions", device_id=d, save=bool(i))["id"]
                for i, d in enumerate(ds)
            ]
            other = TestClient(
                app,
                base_url="https://testserver",
                headers={"Origin": "https://testserver"},
            )
            other.headers["X-CSRF-Token"] = other.post(
                prefix + "auth/login",
                json=dict(provider="local", username="second", password=password),
            ).json()["csrf"]
            assert not other.get(prefix + "terminal-sessions").json()["items"]
            path = "terminal-sessions/" + streams[0]
            post(path + "/share", user_ids=[viewer_id])
            assert other.get(prefix + "terminal-sessions").json()["items"][0]["shared"]
            assert other.post(prefix + path + "/stop", json={}).status_code == 403
            with other.websocket_connect(
                "wss://testserver/ws/terminal/" + streams[0],
                headers={"Origin": "https://testserver"},
            ) as ws:
                assert ws.receive_json()["text"] == "hello"
            post(path + "/share", user_ids=[])
            assert not other.get(prefix + "terminal-sessions").json()["items"]
            other.close()
            for id in streams:
                with client.websocket_connect(
                    "wss://testserver/ws/terminal/" + id,
                    headers={"Origin": "https://testserver"},
                ) as ws:
                    msg = ws.receive_json()
                    assert msg["text"] == "hello", msg
                post("terminal-sessions/" + id + "/stop")
            for _ in range(100):
                if not terminal.active:
                    break
                time.sleep(0.05)
            assert not terminal.active
            assert client.get(prefix + "captures").json()["total"] == 3
            with db.DB() as session:
                meta = session.get(db.Artifact, ids[0]).meta
            with services.hold(db.LOG, [meta]):
                assert (
                    client.delete(prefix + "artifacts/" + ids[0] + "?defer=1").json()[
                        "status"
                    ]
                    == "PENDING"
                )
            with (
                patch("backend.scheduler.execute.apply_async"),
                patch("backend.scheduler.probe.apply_async"),
            ):
                scheduler.tick(time.time())
            assert client.get(prefix + "diffs/" + diff["id"]).status_code == 404
            assert client.get(prefix + "artifacts/" + ids[0]).status_code == 404
            from backend import recovery

            with db.DB.begin() as session:
                interrupted = db.Record(
                    kind="jobs",
                    owner=user["id"],
                    data={"device_ids": ds},
                    status="RUNNING",
                )
                session.add(interrupted)
                session.flush()
                interrupted_id = interrupted.id
            with db.DB() as session:
                d = session.get(db.Device, ds[0])
                pending = recovery.persist(
                    session,
                    d.data | dict(id=d.id),
                    interrupted_id,
                    {"version": "sample"},
                )
                session.rollback()
            assert recovery.recover_files(0) == 1
            assert recovery.recover_files(0) == 0
            assert (
                "sample"
                in client.get(prefix + "artifacts/" + pending["id"]).json()["text"]
            )
            with patch(
                "backend.drivers.probe",
                return_value=dict(sent=2, received=2, rtt=1, loss=0, time=time.time()),
            ):
                with db.DB.begin() as session:
                    d = session.get(db.Device, ds[0])
                    worker.ping(session, d)
                    worker.ping(session, d)
            assert (
                client.get(prefix + "devices/" + ds[0] + "/events").json()["total"] == 1
            )
            assert client.put(
                prefix + "settings/ping", json=dict(enabled=False)
            ).is_success
            assert client.get(prefix + "system/health").json()["ping_enabled"] is False
            assert client.get(prefix + "auth/me").is_success
            post("auth/activity")
            post("auth/logout")
            assert client.get(prefix + "devices").status_code == 401
            print(
                "Two captures, redaction, replay, diff, ZIP, two WS streams, save/no-save, delete, logout OK"
            )



def test_flow_in_subprocess():
    # Needs its own process: environment variables and the DB engine are read at import time.
    import subprocess, sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("JASMINE_")}
    env["PYTHONPATH"] = str(root)
    proc = subprocess.run([sys.executable, __file__], cwd=root, env=env, capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-4000:]


if __name__ == "__main__":
    run()
