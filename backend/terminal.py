import time, threading, collections
from .db import DB, Record, User, LOG, audit
from .domain import create, target, view, connection, CIDRS, visible
from .auth import require, refresh, operate, session
from . import drivers, services
from .limits import slots
from .recovery import persist

lock = threading.RLock()
active = {}


class Stream:
    def __init__(self, id, device):
        self.id = id
        self.device = device
        self.buffer = collections.deque(maxlen=10000)
        self.bytes = 0
        self.seq = 0
        self.cancel = threading.Event()
        self.last = time.monotonic()

    def write(self, text):
        with lock:
            if len(self.buffer) == self.buffer.maxlen:
                self.bytes -= len(self.buffer.popleft()["text"])
            self.bytes += len(text)
            self.seq += 1
            self.buffer.append(dict(seq=self.seq, text=text, status="RUNNING"))
            while self.bytes > 2000000:
                self.bytes -= len(self.buffer.popleft()["text"])


def start(db, u, p):
    d = target(db, u, p["device_id"])
    mode = drivers.monitor_mode(d.data["os"], d.data.get("monitor_polling", False))
    require(mode != "UNSUPPORTED", 422, "UNSUPPORTED")
    require(type(p["save"]) is bool, 422)
    if p["save"]:
        require(services.capacity(LOG)["level"] != "BLOCKED", 409, "STORAGE_FULL")
    conn = connection(db, d)
    # Lock inventory before checking for a session started by a concurrent request.
    from sqlalchemy import select
    from .db import Device

    db.scalar(select(Device).where(Device.id == d.id).with_for_update())
    pending = list(
        db.scalars(select(Record).filter_by(kind="terminal-sessions", status="RUNNING"))
    )
    require(
        len(pending) < 20 and all(r.data["device_id"] != d.id for r in pending),
        409,
        "BUSY",
    )
    with lock:
        require(
            len(active) < 20 and all(x.device != d.id for x in active.values()),
            409,
            "BUSY",
        )
        r = create(
            db,
            u,
            "terminal-sessions",
            dict(
                device_ids=[d.id],
                device_id=d.id,
                save=p["save"],
                monitor_mode=mode,
                viewers=[],
            ),
        )
        r.status = "RUNNING"
        db.flush()
        return view(r), (conn, d.data.get("jump_id"))


def launch(data, conn):
    with lock:
        s = Stream(data["id"], data["device_id"])
        active[s.id] = s
        threading.Thread(target=run, args=(s, data, conn), daemon=True).start()


def stop(id):
    with lock:
        if id in active:
            active[id].cancel.set()


def watch(s):
    while not s.cancel.wait(3):
        try:
            with DB.begin() as db:
                r = db.get(Record, s.id)
                u = db.get(User, r.owner)
                refresh(db, u)
                require(
                    operate(u)
                    and r.status == "RUNNING"
                    and time.monotonic() - s.last < 60
                )
                target(db, u, s.device)
        except Exception:
            s.cancel.set()


def run(s, data, conn):
    threading.Thread(target=watch, args=(s,), daemon=True).start()
    chunks = []
    status = "STOPPED"
    size = 0
    try:
        conn, jump = conn
        with slots("terminal", s.device, jump), drivers.Driver(conn, CIDRS) as driver:
            for chunk in driver.start_monitor(s.cancel):
                if s.cancel.is_set():
                    break
                s.write(services.mask(chunk))
                if data["save"]:
                    size += len(chunk.encode())
                    if (
                        size > 100 * 1024**2
                        or services.capacity(LOG)["level"] == "BLOCKED"
                    ):
                        status = "PARTIAL"
                        break
                    chunks.append(chunk)
    except Exception:
        status = "FAILED"
    finally:
        s.cancel.set()
        try:
            with DB.begin() as db:
                r = db.get(Record, s.id, with_for_update=True)
                r.status = status
                if chunks:
                    try:
                        d = target(db, db.get(User, r.owner), s.device, False)
                        meta = persist(
                            db,
                            d.data | {"id": d.id},
                            r.id,
                            {"Termon": "".join(chunks)},
                            termon=True,
                            status="SUCCESS" if status == "STOPPED" else "PARTIAL",
                        )
                        r.result = {"artifact_id": meta["id"]}
                    except Exception:
                        r.status = "FAILED"
                audit(db, db.get(User, r.owner), "terminal:" + r.status, s.id)
        finally:
            with lock:
                active.pop(s.id, None)


def poll(ws, kind, id, seq):
    with DB.begin() as db:
        _, u = session(db, ws)
        if kind == "notifications":
            return [dict(seq=seq + 1, status=services.capacity(LOG)["level"])], False
        r = db.get(Record, id)
        if kind == "terminal" and r and u.id in r.data.get("viewers", []):
            target(db, u, r.data["device_id"])
        else:
            require(visible(db, u, r))
        if kind == "jobs":
            require(r.kind == "jobs")
            return [view(r) | dict(seq=seq + 1)], r.status not in (
                "PENDING",
                "RUNNING",
                "CANCEL_REQUESTED",
            )
        require(kind == "terminal" and r.kind == "terminal-sessions" and operate(u))
        with lock:
            s = active.get(id)
            if not s:
                return [dict(seq=seq + 1, status=r.status)], True
            s.last = time.monotonic()
            return [m for m in s.buffer if m["seq"] > seq][:100], False
