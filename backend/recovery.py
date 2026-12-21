"""Reconcile persisted state after a single API process restarts."""

from contextlib import asynccontextmanager
from sqlalchemy import select
from .db import DB, Record, Artifact, LOG, audit
from . import services


@asynccontextmanager
async def lifespan(app):
    with DB.begin() as db:
        for row in db.scalars(
            select(Record).filter_by(kind="terminal-sessions", status="RUNNING")
        ):
            row.status = "INTERRUPTED"
            audit(db, "system", "terminal:interrupted", row.id)
    yield
    from .terminal import active, lock

    with lock:
        for s in active.values():
            s.cancel.set()
    import asyncio

    for _ in range(100):
        if not active:
            break
        await asyncio.sleep(0.1)


def stale_task(db, row):
    log = db.scalar(
        select(Artifact).filter_by(
            job=row.data["parent"], device=row.data["device_ids"][0]
        )
    )
    if log and not log.deleted:
        try:
            services.read(LOG, log.meta)
            row.result = {"artifact_id": log.id}
            row.status = log.meta["status"]
            return
        except (OSError, ValueError):
            pass
    row.status = "INTERRUPTED"
    audit(db, "system", "task:interrupted", row.id)


def persist(db, device, job, outputs, *, sensitive=False, **kw):
    """Write a sealed manifest before the atomic link, remove it only after commit."""
    import os
    from sqlalchemy import event
    from .db import seal
    from .services.storage import _fsync_dir

    directory = LOG / "pending"
    directory.mkdir(mode=0o700, exist_ok=True)

    def prepare(meta):
        marker = directory / (meta["id"] + ".pending")
        with os.fdopen(
            os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as out:
            out.write(seal({"meta": meta, "sensitive": sensitive}))
            out.flush()
            os.fsync(out.fileno())
        _fsync_dir(directory)

        def cleanup(session):
            try:
                marker.unlink(missing_ok=True)
            except OSError:
                pass

        event.listen(db, "after_commit", cleanup, once=True)

    meta = services.save(LOG, device, job, outputs, before_publish=prepare, **kw)
    db.add(
        Artifact(
            id=meta["id"],
            device=meta["device_id"],
            job=meta["job"],
            meta=meta,
            sensitive=sensitive,
        )
    )
    return meta


def recover_files(min_age=120):
    """Only reattach complete, authenticated files belonging to known operations."""
    import time, logging
    from .db import reveal
    from cryptography.fernet import InvalidToken
    from .services.storage import _location

    count = 0
    for marker in (LOG / "pending").glob("*.pending"):
        try:
            if marker.is_symlink() or time.time() - marker.stat().st_mtime < min_age:
                continue
            data = reveal(marker.read_text())
            meta = data["meta"]
            if meta["id"] != marker.stem:
                raise ValueError
            with DB.begin() as db:
                job = db.get(Record, meta["job"], with_for_update=True)
                if not job or meta["device_id"] not in job.data["device_ids"]:
                    raise ValueError
                if not db.get(Artifact, meta["id"]):
                    if not _location(LOG, meta["path"]).is_file():
                        audit(db, "system", "recovery:unpublished", meta["id"])
                    else:
                        services.read(LOG, meta)
                        db.add(
                            Artifact(
                                id=meta["id"],
                                device=meta["device_id"],
                                job=job.id,
                                meta=meta,
                                sensitive=data["sensitive"],
                            )
                        )
                        if job.kind == "terminal-sessions":
                            job.status = "INTERRUPTED"
                            job.result = {"artifact_id": meta["id"]}
                        audit(db, "system", "recovery:reattached", meta["id"])
                        count += 1
            marker.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
        except (KeyError, InvalidToken, OSError, ValueError):
            logging.error("Unverified capture manifest %s", marker.name)
    return count
