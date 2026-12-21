import time, logging, random
from sqlalchemy import select
from .db import ping_enabled, DB, Artifact, Device, Record, User, Session, LOG, audit
from .domain import create, plan, ACTIVE
from .auth import admin, access, refresh, operate, require
from .worker import execute, probe, aggregate
from . import services
from .recovery import stale_task, recover_files


def tick(now):
    deliveries = []
    with DB.begin() as db:
        for record in db.scalars(
            select(Record)
            .filter(Record.kind == "archives", Record.created < now - 86400)
            .limit(100)
        ):
            (LOG / "tmp" / (record.id + ".zip")).unlink(missing_ok=True)
            db.delete(record)
        db.query(Record).filter(
            Record.kind == "diffs", Record.created < now - 86400
        ).delete()
        for a in db.scalars(
            select(Artifact)
            .where(Artifact.delete_requested_by.is_not(None), Artifact.deleted == False)
            .limit(100)
            .with_for_update(skip_locked=True)
        ):
            u = db.get(User, a.delete_requested_by)
            try:
                refresh(db, u)
                require(admin(u) and access(u, db.get(Device, a.device)))
            except Exception:
                audit(db, "scheduler", "delete:revoked", a.id)
                a.delete_requested_by = None
                continue
            try:
                if not services.delete(LOG, a.meta):
                    continue
            except OSError:
                audit(db, "scheduler", "delete:failed", a.id)
                a.delete_requested_by = None
                continue
            a.deleted = True
            a.delete_requested_by = None
            audit(db, u, "delete:complete", a.id)
        db.query(Session).filter(
            (Session.seen < now - 1800) | (Session.created < now - 28800)
        ).delete()
        for r in db.scalars(
            select(Record)
            .filter_by(kind="schedules", status="ACTIVE")
            .where(Record.due <= now)
            .with_for_update(skip_locked=True)
        ):
            due = r.due
            r.due = services.next_run(r.data, now)
            if now - due > 60:
                continue
            try:
                u = db.get(User, r.owner)
                refresh(db, u)
                require(operate(u))
                if any(
                    j.data.get("schedule_id") == r.id
                    for j in db.scalars(
                        select(Record).filter(
                            Record.kind == "jobs", Record.status.in_(ACTIVE)
                        )
                    )
                ):
                    continue
                source = r.data.copy()
                if source.get("device_groups"):
                    source["device_ids"] = []
                p = plan(
                    db,
                    u,
                    {
                        k: v
                        for k, v in source.items()
                        if k not in ("commands", "bindings")
                    },
                )
                require(
                    p["commands"] == r.data["commands"]
                    and (
                        source.get("device_groups")
                        or p["bindings"] == r.data.get("bindings")
                    )
                )
                create(db, u, "jobs", p | dict(schedule_id=r.id), r.id + str(due))
            except Exception:
                r.status = "PAUSED"
                audit(db, "scheduler", "schedule:blocked", r.id)
        for r in db.scalars(
            select(Record)
            .where(
                Record.kind.in_(["task", "mail-jobs", "diffs", "archives"]),
                Record.status.in_(["SENDING", "RUNNING"]),
                Record.updated < now - 1050,
            )
            .with_for_update(skip_locked=True)
        ):
            r.status = "UNKNOWN" if r.kind == "mail-jobs" else "INTERRUPTED"
            if r.kind == "task":
                stale_task(db, r)
                aggregate(db, r.data["parent"])
        for r in db.scalars(
            select(Record)
            .where(
                Record.kind.in_(["task", "mail-jobs", "diffs", "archives"]),
                Record.status == "PENDING",
                Record.due <= now,
            )
            .order_by(Record.due)
            .limit(100)
            .with_for_update(skip_locked=True)
        ):
            r.due = now + 15
            deliveries.append(
                (execute, [r.id], "mail" if r.kind == "mail-jobs" else "capture")
            )
        enabled = ping_enabled(db)
        for d in db.scalars(
            select(Device)
            .where(Device.next_ping <= now)
            .with_for_update(skip_locked=True)
        ):
            initial = d.next_ping == 0
            d.next_ping = now + (random.uniform(1, 60) if initial else 60)
            if enabled and not initial and d.data["enabled"] and d.data["ping_enabled"]:
                deliveries.append((probe, [d.id, d.next_ping], "ping"))
    for task, args, q in deliveries:
        task.apply_async(
            args=args, queue=q, retry=False, expires=60 if q == "ping" else 120
        )


if __name__ == "__main__":
    last_check = 0
    while True:
        try:
            if time.time() - last_check > 60:
                services.cleanup_tmp(LOG)
                recover_files()
                last_check = time.time()
            tick(time.time())
        except Exception as e:
            # The message names the failing dependency; connection URLs carry no password here.
            logging.warning("scheduler: %s: %s", type(e).__name__, str(e).splitlines()[0][:200] if str(e) else "")
        time.sleep(1)
