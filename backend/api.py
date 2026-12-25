from starlette.background import BackgroundTask
import time, threading, collections
from fastapi import FastAPI, Request, Response, HTTPException, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm.exc import StaleDataError
from .db import (
    ping_enabled,
    PingEvent,
    cipher,
    reveal,
    DB,
    User,
    Record,
    Audit,
    Device,
    Resource,
    Artifact,
    LOG,
    ORIGIN,
    uid,
    resource,
    audit,
)
from .auth import allowed_server, require, session, me, login, admin, operate, access
from . import services, drivers
from .limits import slots, Busy
from .domain import (
    KINDS,
    recipients,
    addresses,
    ACTIVE,
    invalid,
    item,
    lookup,
    target,
    device,
    device_view,
    edit,
    plan,
    create,
    visible,
    view,
    connection,
    CIDRS,
)

from .recovery import lifespan
from .compare_worker import isolated

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
attempts = collections.defaultdict(collections.deque)
guard = threading.Lock()


@app.middleware("http")
async def limit(req, call_next):
    if req.method != "GET":
        if req.headers.get("origin") != ORIGIN:
            return JSONResponse({"code": "ORIGIN"}, 403)
        n = req.headers.get(
            "content-length",
            "0"
            if req.method == "DELETE" and "transfer-encoding" not in req.headers
            else "",
        )
        if not n.isdigit() or len(n) > 8 or int(n) > 3145728:
            return JSONResponse({"code": "SIZE"}, 413)
        if (
            int(n)
            and req.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            return JSONResponse({"code": "JSON"}, 415)
    res = await call_next(req)
    res.headers["Cache-Control"] = "no-store"
    res.headers["X-Content-Type-Options"] = "nosniff"
    return res


@app.get("/health")
def health():
    with DB() as db:
        db.execute(text("select 1"))
    return {"status": "ok"}


def failure(code, msg):
    return JSONResponse(dict(code=msg, message=msg, details={}, request_id=uid()), code)


def command_resource(r):
    return r.data | dict(id=r.id, name=r.name)


def listing(db, u, k):
    if k == "users":
        require(admin(u))
        return select(User).order_by(User.username), lambda a: dict(
            id=a.id,
            username=a.username,
            roles=a.roles,
            permissions=a.permissions,
            groups=a.groups,
            enabled=a.enabled,
            provider="local" if a.password else "ldap",
        )
    if k == "terminal-viewers":
        require(operate(u))
        return select(User).where(User.enabled == True, User.id != u.id).order_by(
            User.username
        ), lambda a: dict(id=a.id, username=a.username)
    if k == "device-groups":
        q = select(Resource).filter_by(kind=k).order_by(Resource.name)
        if "*" not in u.groups:
            q = q.where(Resource.name.in_(u.groups))
        return q, command_resource
    if k == "devices":
        q = select(Device).order_by(Device.id)
        if "*" not in u.groups:
            q = q.where(Device.group.in_(u.groups))
        if not ping_enabled(db):
            return q, lambda d: device_view(d) | {"status": "DISABLED"}
        return q, device_view
    if k in KINDS - {"settings"}:
        require(
            k in ("commands", "command-profiles")
            or admin(u)
            or (k == "address-groups" and operate(u))
        )
        return select(Resource).filter_by(kind=k).order_by(Resource.name), (
            (lambda r: command_resource(r) | drivers.catalog.describe(r.data["os"], r.data["code"]))
            if k == "commands"
            else command_resource
        )
    if k == "audit-logs":
        require(admin(u) or "Auditor" in u.roles)
        return select(Audit).order_by(Audit.created.desc()), lambda a: dict(
            id=a.id,
            actor=a.actor,
            action=a.action,
            resource=a.resource,
            created_at=a.created,
        )
    if k == "captures":
        q = (
            select(Artifact)
            .join(Device)
            .where(Artifact.deleted == False)
            .order_by(Artifact.created.desc())
        )
        if "*" not in u.groups:
            q = q.where(Device.group.in_(u.groups))
        return q, lambda a: dict(
            id=a.id,
            device_id=a.device,
            job_id=a.job,
            created_at=a.created,
            name=a.meta["name"],
            size=a.meta["size"],
            status=a.meta["status"],
            commands=list(a.meta["offsets"]),
            sensitive=a.sensitive,
            pending_delete=bool(a.delete_requested_by),
            termon=a.meta["termon"],
        )
    require(k in ("jobs", "mail-jobs", "schedules", "terminal-sessions"), 404)
    q = select(Record).filter_by(kind=k).order_by(Record.created.desc())
    if not admin(u):
        q = q.where(Record.owner == u.id)
    return q, view


def handle(db, req, res, path, p):
    bits = path.strip("/").split("/")
    invalid(len(bits) <= 3)
    k, id, action = (bits + ["", ""])[:3]
    method = req.method
    post = method == "POST"
    if path == "auth/login" and post:
        with guard:
            q = attempts[req.client.host]
            while q and q[0] < time.time() - 60:
                q.popleft()
            require(len(q) < 10, 429, "RATE_LIMIT")
            q.append(time.time())
        result = login(db, req, p, res)
        with guard:
            q.clear()
        return result
    row, u = session(db, req)
    if path == "auth/me":
        if method == "PATCH":
            invalid(
                not set(p) - {"dark", "lang"}
                and p.get("lang", "ja") in ("ja", "en")
                and type(p.get("dark", False)) is bool
            )
            u.prefs = p
        return me(row, u)
    if path == "auth/logout" and post:
        db.delete(row)
        res.delete_cookie("jasmine")
        audit(db, u, "logout")
        return {}
    if path == "auth/activity" and post:
        return {"status": "OK"}
    if path == "settings/ping":
        require(admin(u))
        if method == "GET":
            return {"enabled": ping_enabled(db)}
        invalid(method == "PUT" and type(p["enabled"]) is bool)
        setting = resource(db, "settings", "ping") or Resource(
            kind="settings", name="ping"
        )
        setting.data = {"enabled": p["enabled"]}
        db.add(setting)
        audit(db, u, "ping:enabled:" + str(p["enabled"]))
        return setting.data
    if path == "system/health":
        return services.capacity(LOG) | dict(ping_enabled=ping_enabled(db))
    if method == "GET" and not id:
        from sqlalchemy import func

        page = int(req.query_params.get("page", 1))
        size = int(req.query_params.get("page_size", 50))
        invalid(1 <= page <= 1000000 and 1 <= size <= 300)
        if k == "terminal-sessions":
            require(operate(u))
            result = []
            for r in db.scalars(
                select(Record).filter_by(kind=k).order_by(Record.created.desc())
            ):
                shared = u.id in r.data.get("viewers", [])
                if visible(db, u, r) or (
                    shared and access(u, db.get(Device, r.data["device_id"]))
                ):
                    data = view(r) | dict(shared=r.owner != u.id)
                    if data["shared"]:
                        data.pop("viewers", None)
                    result.append(data)
            return dict(
                items=result[(page - 1) * size : page * size],
                page=page,
                total=len(result),
            )
        q, serialize = listing(db, u, k)
        if serialize == view and "*" not in u.groups:
            rows = [r for r in db.scalars(q) if visible(db, u, r)]
            return dict(
                page=page,
                total=len(rows),
                items=[view(r) for r in rows[(page - 1) * size : page * size]],
            )
        total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
        return dict(
            page=page,
            total=total,
            items=[
                serialize(r)
                for r in db.scalars(q.offset((page - 1) * size).limit(size))
            ],
        )
    if k == "system" and id == "storage" and method == "GET":
        require(admin(u))
        return services.inspect_storage(
            LOG,
            [a.meta for a in db.scalars(select(Artifact).filter_by(deleted=False))],
            verify=req.query_params.get("verify") == "1",
        )
    if k == "users" and method == "PATCH":
        from .db import Session

        require(admin(u))
        edited = item(db, User, id)
        if "permissions" in p:
            require(u.password and set(p) == {"permissions"})
            values = p["permissions"]
            invalid(
                isinstance(values, list) and set(values) <= {"raw", "export_sensitive"}
            )
            edited.permissions = sorted(set(values))
            audit(db, u, "permissions:" + ",".join(edited.permissions), id)
            return {"permissions": edited.permissions}
        require(not edited.password and edited.id != u.id)
        invalid(type(p["enabled"]) is bool)
        edited.enabled = p["enabled"]
        db.query(Session).filter_by(user=id).delete()
        audit(db, u, "enabled:" + str(edited.enabled), id)
        return {"enabled": edited.enabled}
    if k == "downloads":
        require(method == "GET" and operate(u))
        files = [lookup(db, u, i) for i in services.verify_link(cipher(), id)]
        require(files and not any(a.sensitive for a in files))
        audit(db, u, "download:link", ",".join(a.id for a in files))
        return Response(
            services.archive(LOG, [a.meta for a in files]),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="jasmine.zip"'},
        )
    if k == "artifacts":
        a = lookup(db, u, id)
        audit(db, u, method + ":artifact:" + action, id)
        if method == "DELETE":
            require(admin(u))
            db.refresh(a, with_for_update=True)
            require(not a.deleted, 404)
            if not services.delete(LOG, a.meta):
                require(req.query_params.get("defer") == "1", 409, "BUSY")
                a.delete_requested_by = u.id
                audit(db, u, "delete:pending", a.id)
                return {"status": "PENDING"}
            a.deleted = True
            a.delete_requested_by = None
            return {"status": "DELETED"}
        require(method == "GET")
        if action == "raw":
            require("raw" in u.permissions)
            return {"text": services.read(LOG, a.meta)}
        content = services.mask(services.read(LOG, a.meta))
        if action == "download":
            require(operate(u))
            return PlainTextResponse(
                content,
                headers={"Content-Disposition": f'attachment; filename="{id}.log"'},
            )
        return dict(text=content)
    if k in ("archives", "diffs", "mail-jobs") and post and not id:
        if k == "mail-jobs" and p.get("diff_id"):
            source = item(db, Record, p["diff_id"], "diffs")
            require(source.owner == u.id and source.status == "SUCCESS")
            p["artifact_ids"] = source.data["artifact_ids"]
        ids = p.get("artifact_ids", [])
        invalid(isinstance(ids, list) and len(ids) <= 300 and len(ids) == len(set(ids)))
        files = [lookup(db, u, i) for i in ids]
        audit(db, u, k, ",".join(ids))
        if k == "diffs":
            inputs = p.get("files", [])
            invalid(
                (len(files) == 2 and not inputs) or (not files and len(inputs) == 2)
            )
            if p.get("async"):
                invalid(len(files) == 2)
                res.status_code = 202
                rules = {
                    key: p[key]
                    for key in (
                        "command",
                        "spaces",
                        "timestamps",
                        "counters",
                        "exclude",
                    )
                    if key in p
                }
                data = dict(
                    artifact_ids=ids, device_ids=[a.device for a in files], rules=rules
                )
                return view(
                    create(db, u, "diffs", data, req.headers.get("Idempotency-Key"))
                )
            a, b = [
                services.mask(services.read(LOG, x.meta, p.get("command") or None))
                for x in files
            ] or inputs
            exclude = p.get("exclude", "")
            if isinstance(exclude, list):
                exclude = "|".join(exclude)
            return isolated(
                a,
                b,
                dict(
                    spaces=p.get("spaces", False),
                    timestamps=p.get("timestamps", False),
                    counters=p.get("counters", False),
                    exclude=exclude,
                ),
            )
        require(operate(u) and files)
        if any(a.sensitive for a in files):
            require(k == "archives" and "export_sensitive" in u.permissions)
        if k == "archives":
            if p.get("async"):
                res.status_code = 202
                data = dict(
                    artifact_ids=ids,
                    device_ids=list(dict.fromkeys(a.device for a in files)),
                )
                return view(create(db, u, k, data, req.headers.get("Idempotency-Key")))
            return Response(
                services.archive(LOG, [a.meta for a in files]),
                media_type="application/zip",
            )
        p["recipients"] = recipients(db, p)
        if p.get("cc"):
            p["cc"] = addresses(p["cc"])
        invalid(
            p["recipients"]
            and isinstance(p["recipients"], list)
            and p.get("mode", "") in ("", "split", "summary", "url", "cancel")
        )
        p = {
            key: p[key]
            for key in (
                "artifact_ids",
                "recipients",
                "mode",
                "subject",
                "body",
                "cc",
                "diff_id",
            )
            if key in p
        }
        p["device_ids"] = list(set(a.device for a in files))
    if k == "archives" and method == "GET":
        r = item(db, Record, id, k)
        require(operate(u) and visible(db, u, r))
        logs = [lookup(db, u, i) for i in r.data["artifact_ids"]]
        require(
            not any(a.sensitive for a in logs) or "export_sensitive" in u.permissions
        )
        if not action:
            return view(r)
        require(
            action == "download"
            and r.status == "SUCCESS"
            and time.time() < r.created + 86400,
            409,
        )
        path = LOG / "tmp" / (r.id + ".zip")
        require(path.is_file(), 404)
        audit(db, u, "archive:download", r.id)
        return FileResponse(path, filename="jasmine.zip", media_type="application/zip")
    if k == "diffs" and method == "GET":
        r = item(db, Record, id, k)
        require(visible(db, u, r))
        for key in r.data["artifact_ids"]:
            lookup(db, u, key)
        data = view(r)
        if "sealed" in data:
            data.update(reveal(data.pop("sealed")))
        return data
    if k == "devices":
        if action == "events" and method == "GET":
            target(db, u, id, False)
            page = int(req.query_params.get("page", 1))
            size = int(req.query_params.get("page_size", 50))
            invalid(1 <= page <= 1000000 and 1 <= size <= 300)
            events = db.query(PingEvent).filter_by(device=id)
            return dict(
                page=page,
                total=events.count(),
                items=[
                    e.data | {"id": e.id}
                    for e in events.order_by(PingEvent.observed.desc())
                    .offset((page - 1) * size)
                    .limit(size)
                ],
            )
        if action in ("ping", "test") and post:
            require(operate(u))
            d = target(db, u, id)
            audit(db, u, action, id)
            if action == "ping":
                d.next_ping = time.time() + 60
                from .worker import probe

                res.status_code = 202
                res.background = BackgroundTask(
                    probe.apply_async,
                    args=[d.id, d.next_ping, u.id],
                    queue="ping",
                    retry=False,
                )
                return dict(status="PENDING")
            with (
                slots("capture", d.id, d.data.get("jump_id")),
                drivers.Driver(connection(db, d), CIDRS) as driver,
            ):
                driver.get_device_info()
            d.state = d.state | dict(last_ssh_status="SUCCESS", last_ssh_at=time.time())
            return {"status": "SUCCESS"}
        if method == "GET":
            return device_view(target(db, u, id, False))
        require(admin(u))
        if id == "import" and post:
            invalid(0 < len(p["rows"]) <= 300)
            rows = [device(db, x) for x in p["rows"]]
            require(all(access(u, d) for d in rows))
            routes = [d.route for d in rows]
            require(
                len(set(routes)) == len(rows)
                and not db.scalar(select(Device).where(Device.route.in_(routes))),
                409,
                "DUPLICATE",
            )
            if not p.get("preview", True):
                db.add_all(rows)
                audit(db, u, "import", str(len(rows)))
            return {"total": len(rows)}
        invalid((not id and post) or (id and method in ("DELETE", "PATCH")))
        d = device(
            db,
            {"enabled": False} if method == "DELETE" else p,
            target(db, u, id, False) if id else None,
        )
        require(access(u, d))
        db.add(d)
        audit(db, u, method + ":devices", d.id)
        return device_view(d)
    if k in KINDS:
        require(admin(u))
        if k == "settings":
            invalid(id in ("ldap", "smtp"))
            r = resource(db, k, id)
            if method == "GET":
                return r.data if r else {}
            if post and action == "test":
                require(r and allowed_server(r.data["host"]))
                audit(db, u, "test:" + id)
                try:
                    return (services.test_ldap if id == "ldap" else services.test_smtp)(
                        r.data | reveal(r.secret)
                    )
                except Exception:
                    raise HTTPException(503, "CONNECTION_FAILED") from None
            invalid(method == "PUT")
            p["name"] = id
        else:
            invalid((post and not id) or (method == "PATCH" and id))
            r = item(db, Resource, id, k) if id else None
        r = edit(db, k, p, r)
        audit(db, u, "edit:" + k, r.id)
        return command_resource(r)
    require(k in ("jobs", "schedules", "mail-jobs", "terminal-sessions"), 404)
    key = req.headers.get("Idempotency-Key")
    if id:
        r = item(db, Record, id, k)
        require(visible(db, u, r))
        if k == "terminal-sessions" and post and action == "share":
            require(operate(u) and r.status == "RUNNING")
            users = p["user_ids"]
            invalid(isinstance(users, list) and len(users) <= 20)
            for user_id in users:
                viewer = item(db, User, user_id)
                require(viewer.enabled and operate(viewer))
                target(db, viewer, r.data["device_id"])
            r.data = r.data | dict(viewers=users)
            audit(db, u, "terminal:share", id)
            return view(r)
        if method == "GET":
            return view(r)
        require(operate(u))
        audit(db, u, method + ":" + k + ":" + action, id)
        if k == "schedules":
            if method == "DELETE":
                db.delete(r)
                return {}
            invalid(
                method == "PATCH"
                and set(p) == {"enabled"}
                and type(p["enabled"]) is bool
            )
            r.status = "ACTIVE" if p["enabled"] else "PAUSED"
            r.due = services.next_run(r.data, time.time())
        elif post and (
            (action == "cancel" and k == "jobs")
            or (action == "stop" and k == "terminal-sessions")
        ):
            if r.status in ACTIVE and k == "jobs":
                r.status = "CANCEL_REQUESTED"
            if k == "terminal-sessions":
                from .terminal import stop

                stop(id)
        elif post and action in ("retry", "resolve") and k in ("jobs", "mail-jobs"):
            require(r.status not in ACTIVE, 409)
            data = r.data.copy()
            if action == "resolve":
                require(k == "mail-jobs" and r.status == "NEEDS_ACTION", 409)
                invalid(
                    set(p) == {"mode"}
                    and p["mode"] in ("cancel", "summary", "url", "split")
                )
                r.data = data | p
                r.status = "CANCELLED" if p["mode"] == "cancel" else "PENDING"
                r.due = time.time()
                return view(r)
            if k == "mail-jobs":
                invalid(p.get("mode", "") in ("", "split", "summary", "url", "cancel"))
                if r.status == "UNKNOWN":
                    require(p.get("confirm_duplicate") is True, 409)
                data.update(p)
                invalid(not set(p) - {"mode", "confirm_duplicate"})
            else:
                data = plan(
                    db,
                    u,
                    {
                        a: b
                        for a, b in data.items()
                        if a
                        not in (
                            "commands",
                            "bindings",
                            "schedule_id",
                            "retry_of",
                            "device_groups",
                        )
                    },
                )
            r = create(db, u, k, data | {"retry_of": id}, key)
        else:
            invalid(False)
        return view(r)
    require(post and operate(u))
    res.status_code = 202
    if k == "terminal-sessions":
        from .terminal import start, launch

        data, conn = start(db, u, p)
        res.background = BackgroundTask(launch, data, conn)
        return data
    if k in ("jobs", "schedules"):
        invalid(k == "schedules" or not p.get("device_groups"))
        p = plan(db, u, p)
    return view(
        create(
            db,
            u,
            k,
            p,
            key,
            services.next_run(p, time.time()) if k == "schedules" else None,
        )
    )


@app.api_route("/api/v1/{path:path}", methods=["GET", "POST", "PATCH", "DELETE", "PUT"])
def endpoint(req: Request, res: Response, path: str, p: dict | None = None):
    try:
        with DB.begin() as db:
            result = handle(db, req, res, path, p or {})
        if res.background:
            return JSONResponse(
                result, status_code=res.status_code or 200, background=res.background
            )
        return result
    except HTTPException as e:
        if e.status_code == 401:
            from .db import Session, digest

            with DB.begin() as db:
                db.query(Session).filter_by(
                    id=digest(req.cookies.get("jasmine", ""))
                ).delete()
                audit(db, "anonymous", "denied")
        return failure(e.status_code, e.detail)
    except Busy:
        return failure(409, "BUSY")
    except IntegrityError:
        return failure(409, "CONFLICT")
    except StaleDataError:
        # The session row was deleted (logout, expiry) while this request updated it.
        return failure(401, "LOGIN_REQUIRED")
    except drivers.DriverError as e:
        return failure(422, e.code)
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        return failure(422, "INVALID_INPUT")
    except (OSError, SQLAlchemyError):
        return failure(503, "UNAVAILABLE")


@app.websocket("/ws/{kind}/{id}")
@app.websocket("/ws/notifications")
async def websocket(ws: WebSocket, kind: str = "notifications", id: str = ""):
    import asyncio
    from .terminal import poll

    if ws.headers.get("origin") != ORIGIN:
        await ws.close(code=1008)
        return
    try:
        seq = max(0, int(ws.query_params.get("after", 0)))
        accepted = False
        while True:
            messages, done = await asyncio.to_thread(poll, ws, kind, id, seq)
            if not accepted:
                await ws.accept()
                accepted = True
            for msg in messages:
                await asyncio.wait_for(ws.send_json(msg), 5)
                seq = msg["seq"]
            if done:
                await ws.close()
                break
            try:
                event = await asyncio.wait_for(
                    ws.receive(), 0.5 if kind == "terminal" else 2
                )
                if event["type"] == "websocket.receive":
                    await ws.close(code=1008)
                break
            except asyncio.TimeoutError:
                pass
    except Exception:
        try:
            await ws.close(code=1008)
        except RuntimeError:
            pass
