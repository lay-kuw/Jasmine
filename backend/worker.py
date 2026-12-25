import os, time
from .limits import slots, Busy
from .recovery import persist
from celery import Celery
from sqlalchemy import select
from .db import (
    PingEvent,
    ping_enabled,
    cipher,
    ORIGIN,
    DB,
    User,
    Record,
    Device,
    Artifact,
    Resource,
    LOG,
    resource,
    reveal,
    audit,
)
from .auth import require, refresh, operate, allowed_server
from .domain import binding, create, target, item, connection, CIDRS, lookup, ACTIVE
from . import services, drivers
from .compare_worker import isolated
from .db import seal

celery = Celery("jasmine", broker=os.environ.get("REDIS_URL", "redis://localhost:6379"))
celery.conf.update(
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_transport_options={
        "visibility_timeout": 1200,
        "socket_connect_timeout": 2,
        "socket_timeout": 3,
    },
    task_time_limit=1000,
    broker_connection_retry_on_startup=True,
)


def ping(db, d):
    try:
        info = drivers.probe(
            connection(db, d, True), CIDRS, via_jump=d.data.get("ping_via_jump", False)
        )
        n = info["received"]
        miss = 0 if n else d.state.get("miss", 0) + 1
        info.update(
            status="UP" if n == 2 else "DOWN" if miss >= 3 else "DEGRADED", miss=miss
        )
    except Exception:
        info = {"status": "PROBE_ERROR", "miss": 0, "time": time.time()}
    if d.state.get("status") != info["status"]:
        db.add(PingEvent(device=d.id, observed=info["time"], data=info))
        audit(db, "system", "ping:" + info["status"], d.id)
    d.state = {k: v for k, v in d.state.items() if k.startswith("last_ssh_")} | info
    return info


@celery.task
def probe(id, expected, actor=None):
    with DB.begin() as db:
        d = db.get(Device, id, with_for_update=True)
        if (
            d
            and d.data["enabled"]
            and (actor or (ping_enabled(db) and d.data["ping_enabled"]))
            and abs(d.next_ping - expected) < 0.01
        ):
            if actor:
                u = db.get(User, actor)
                refresh(db, u)
                require(operate(u))
                target(db, u, id)
            try:
                with slots(
                    "ping",
                    d.id,
                    d.data.get("jump_id") if d.data.get("ping_via_jump") else None,
                ):
                    ping(db, d)
            except Busy:
                d.next_ping = time.time() + 3


def aggregate(db, id):
    parent = db.get(Record, id, with_for_update=True)
    db.flush()
    tasks = list(db.scalars(select(Record).where(Record.key.startswith(id + "/"))))
    finished = [t for t in tasks if t.status not in ACTIVE]
    parent.result = {
        "done": len(finished),
        "total": len(tasks),
        "results": [
            dict(device_id=t.data["device_ids"][0], status=t.status, **t.result)
            for t in finished
        ],
    }
    if len(finished) == len(tasks):
        states = {t.status for t in tasks}
        parent.status = (
            "CANCELLED"
            if parent.status == "CANCEL_REQUESTED"
            else states.pop()
            if len(states) == 1
            else "PARTIAL"
            if states & {"SUCCESS", "PARTIAL"}
            else "FAILED"
        )
        notify = parent.data.get("notification")
        if notify and notify["when"] in (
            "always",
            "success" if parent.status == "SUCCESS" else "failure",
        ):
            files = list(db.scalars(select(Artifact).filter_by(job=id, deleted=False)))
            mode = (
                notify.get("mode", "")
                if files and not any(f.sensitive for f in files)
                else "summary"
            )
            data = dict(
                device_ids=parent.data["device_ids"],
                artifact_ids=[f.id for f in files if not f.sensitive],
                mode=mode,
                recipients=notify["recipients"],
                subject="Jasmine Hub " + parent.status,
                body="Job " + id + " " + parent.status,
            )
            create(
                db, db.get(User, parent.owner), "mail-jobs", data, "notification:" + id
            )
    elif parent.status != "CANCEL_REQUESTED":
        parent.status = "RUNNING"


def cancelled(job):
    with DB() as db:
        return db.get(Record, job).status == "CANCEL_REQUESTED"


def capture(db, u, r):
    j = db.get(Record, r.data["parent"])
    if j.status == "CANCEL_REQUESTED":
        return "CANCELLED", {}
    d = target(db, u, r.data["device_ids"][0])
    require(j.data["bindings"][d.id] == binding(d))
    commands = [c for c in j.data["commands"] if c["os"] == d.data["os"]]
    require(
        commands
        and all(
            drivers.COMMANDS[c["os"]][c["code"]] == c["command"]
            and item(db, Resource, c["id"], "commands").data
            == {k: v for k, v in c.items() if k != "id"}
            for c in commands
        )
    )
    outputs = []
    device = connection(db, d)
    by_code = {c["code"]: c for c in commands}
    steps = drivers.plan(
        device, list(by_code), j.data.get("contexts", {}).get(d.id) or ()
    )
    with (
        slots("capture", d.id, d.data.get("jump_id")),
        drivers.Driver(device, CIDRS) as driver,
    ):
        for context, code in steps:
            c = by_code[code]
            if cancelled(j.id):
                break
            key = (context + " / " if context else "") + c["command"]
            row = dict(
                key=key,
                context=context,
                id=c["id"],
                version=c["version"],
                started=time.time(),
            )
            try:
                row.update(
                    text=driver.execute_registered(
                        c["code"],
                        context,
                        cancelled=lambda: cancelled(j.id),
                        **({"timeout": c["timeout"]} if "timeout" in c else {}),
                    ),
                    status="SUCCESS",
                )
            except drivers.DriverError as e:
                row.update(text=e.partial, status="FAILED", error=e.code)
            outputs.append(row | dict(ended=time.time()))
            # A CLI error (feature not enabled, no privilege) leaves the session usable.
            if row["status"] == "FAILED" and row["error"] != "CLI_ERROR":
                break
    if not outputs:
        return "CANCELLED", {}
    meta = persist(
        db,
        d.data | {"id": d.id},
        j.id,
        outputs,
        sensitive=any(c["sensitive"] for c in commands),
    )
    return meta["status"], dict(artifact_id=meta["id"])


def mail(db, u, r):
    p = r.data
    logs = [lookup(db, u, i) for i in p["artifact_ids"]]
    require(not any(a.sensitive for a in logs))
    setting = resource(db, "settings", "smtp")
    require(setting and allowed_server(setting.data["host"]))
    url = (
        services.issue_link(cipher(), ORIGIN, p["artifact_ids"])
        if p.get("mode") == "url"
        else ""
    )
    config = setting.data | reveal(setting.secret) | dict(ca_file=os.getenv("SMTP_CA"))
    difference = None
    if p.get("diff_id"):
        diff = item(db, Record, p["diff_id"], "diffs")
        require(
            diff.owner == r.owner
            and diff.status == "SUCCESS"
            and diff.data["artifact_ids"] == p["artifact_ids"]
        )
        difference = reveal(diff.result["sealed"])["text"]
    result = services.send_mail(
        config,
        LOG,
        [a.meta for a in logs],
        p["recipients"],
        cc=p.get("cc", []),
        subject=p.get("subject", "Jasmine Hub"),
        body=p.get("body", ""),
        policy=p.get("mode", ""),
        url=url,
        difference=difference,
    )
    return result.pop("status"), result


def compare(db, u, r):
    logs = [lookup(db, u, i).meta for i in r.data["artifact_ids"]]
    rules = r.data["rules"].copy()
    command = rules.pop("command", None)
    if isinstance(rules.get("exclude"), list):
        rules["exclude"] = "|".join(rules["exclude"])
    with services.hold(LOG, logs):
        a, b = [services.mask(services.read(LOG, meta, command)) for meta in logs]
        result = isolated(a, b, rules, True)
    return "SUCCESS", {"sealed": seal(result)}


def build_archive(db, u, r):
    import tempfile

    logs = [lookup(db, u, i) for i in r.data["artifact_ids"]]
    require(not any(a.sensitive for a in logs) or "export_sensitive" in u.permissions)
    require(services.capacity(LOG)["level"] != "BLOCKED")
    directory = LOG / "tmp"
    directory.mkdir(exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as f:
        try:
            services.archive(LOG, [a.meta for a in logs], f)
            f.flush()
            os.fsync(f.fileno())
            size = f.tell()
            os.replace(f.name, directory / (r.id + ".zip"))
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)
    return "SUCCESS", {"size": size}


@celery.task
def execute(id):
    with DB.begin() as db:
        r = db.get(Record, id, with_for_update=True)
        if (
            not r
            or r.status != "PENDING"
            or r.kind not in ("task", "mail-jobs", "diffs", "archives")
        ):
            return
        if r.kind == "task":
            device = r.data["device_ids"][0]
            db.get(Device, device, with_for_update=True)
            others = db.scalars(select(Record).filter_by(kind="task", status="RUNNING"))
            if any(device in other.data["device_ids"] for other in others):
                r.due = time.time() + 2
                return
        r.status = "SENDING" if r.kind == "mail-jobs" else "RUNNING"
    try:
        with DB.begin() as db:
            r = db.get(Record, id)
            u = db.get(User, r.owner)
            refresh(db, u)
            require(operate(u) or r.kind == "diffs")
            for device_id in r.data.get("device_ids", []):
                target(db, u, device_id, False)
            status, result = {
                "task": capture,
                "mail-jobs": mail,
                "diffs": compare,
                "archives": build_archive,
            }[r.kind](db, u, r)
    except Busy:
        with DB.begin() as db:
            r = db.get(Record, id, with_for_update=True)
            r.status = "PENDING"
            r.due = time.time() + 3
        return
    except Exception as exc:
        if isinstance(exc, drivers.DriverError) and exc.code in (
            "TARGET_CONNECTION",
            "JUMP_CONNECTION",
        ):
            with DB.begin() as db:
                rec = db.get(Record, id, with_for_update=True)
                if not rec.result.get("attempt"):
                    rec.result = {"attempt": 1}
                    rec.status = "PENDING"
                    rec.due = time.time() + 5
                    return
        status = "FAILED"
        result = {
            "error": exc.code
            if isinstance(exc, drivers.DriverError)
            else type(exc).__name__
        }
    with DB.begin() as db:
        r = db.get(Record, id, with_for_update=True)
        r.status, r.result = status, result
        audit(db, db.get(User, r.owner), r.kind + ":" + status, r.id)
        if r.kind == "task":
            d = db.get(Device, r.data["device_ids"][0], with_for_update=True)
            if status != "CANCELLED":
                d.state = d.state | dict(
                    last_ssh_status=status, last_ssh_at=time.time()
                )
            aggregate(db, r.data["parent"])
