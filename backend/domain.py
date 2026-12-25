import re, time, os, ipaddress, json
from . import drivers, services
from .db import (
    Device,
    Resource,
    Record,
    Artifact,
    LOG,
    resource,
    select,
    reveal,
    seal,
    uid,
    audit,
    digest,
)
from .auth import admin, access, require, allowed_server

KINDS = {
    "device-groups",
    "address-groups",
    "credentials",
    "jump-servers",
    "commands",
    "command-profiles",
    "settings",
}
CIDRS = os.getenv("JASMINE_CIDRS", "").split(",")
ACTIVE = ("PENDING", "RUNNING", "SENDING", "CANCEL_REQUESTED")


def invalid(test):
    require(test, 422, "INVALID_INPUT")


def item(db, cls, id, kind=None):
    obj = db.get(cls, id) if id else None
    require(obj and (not kind or obj.kind == kind), 404, "NOT_FOUND")
    return obj


def target(db, u, id, enabled=True):
    d = item(db, Device, id)
    require(access(u, d), 404, "NOT_FOUND")
    if enabled:
        require(d.data["enabled"], 409, "DISABLED")
    return d


def lookup(db, u, id):
    a = item(db, Artifact, id)
    require(not a.deleted, 404, "NOT_FOUND")
    target(db, u, a.device, False)
    return a


def endpoint(db, p, cred=None):
    r = item(db, Resource, cred or p.get("credential_id"), "credentials")
    return drivers.Endpoint(
        host=p["host"],
        port=p["port"],
        fingerprint=p.get("fingerprint", ""),
        username=r.data["username"],
        **reveal(r.secret),
    )


def connection(db, d, ping=False):
    p = d.data
    jump = (
        endpoint(db, item(db, Resource, p["jump_id"], "jump-servers").data)
        if p.get("jump_id") and (not ping or p.get("ping_via_jump"))
        else None
    )
    if ping:
        return drivers.Device(p["os"], drivers.Endpoint(p["host"], "", ""), jump)
    exception = p.get("legacy_ssh")
    if exception and exception["expires"] <= time.time():
        raise drivers.DriverError("LEGACY_SSH_EXPIRED")
    return drivers.Device(
        p["os"],
        endpoint(db, p),
        jump,
        tuple(p.get("contexts", [])),
        {k: endpoint(db, p, v) for k, v in p.get("context_credentials", {}).items()},
        monitor_polling=p.get("monitor_polling", False),
        legacy=tuple(exception["algorithms"]) if exception else (),
    )


def legacy_ssh(value):
    """Validate a per-device legacy SSH exception: algorithms, reason, approver, expiry."""
    if value is None:
        return None
    invalid(isinstance(value, dict) and set(value) == {"algorithms", "reason", "approver", "expires"})
    algorithms = value["algorithms"]
    invalid(
        isinstance(algorithms, list)
        and algorithms
        and len(algorithms) == len(set(algorithms))
        and set(algorithms) <= set(drivers.legacy.SUPPORTED)
    )
    for key, limit in (("reason", 200), ("approver", 100)):
        text = value[key]
        invalid(isinstance(text, str) and 0 < len(text.strip()) <= limit and not re.search(r"[\x00-\x1f\x7f]", text))
    expires = value["expires"]
    invalid(type(expires) in (int, float) and time.time() < expires <= time.time() + 366 * 86400)
    return dict(
        algorithms=[a for a in drivers.legacy.SUPPORTED if a in algorithms],
        reason=value["reason"].strip(),
        approver=value["approver"].strip(),
        expires=float(expires),
    )


def names(arr):
    invalid(
        isinstance(arr, list)
        and len(arr) <= 32
        and all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,62}", v) for v in arr)
        and len(arr) == len(set(arr))
    )


def host(p):
    h = p["host"].lower().rstrip(".")
    try:
        h = str(ipaddress.ip_address(h))
    except ValueError:
        invalid(re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", h))
    p.update(host=h, port=int(p.get("port", 22)))
    invalid(0 < p["port"] <= 65535)


def device(db, p, d=None):
    invalid(
        not set(p)
        - set(
            "name host port os site group credential_id jump_id fingerprint ping_enabled ping_via_jump monitor_polling enabled contexts context_credentials tags notes model serial version legacy_ssh".split()
        )
    )
    data = (
        dict(
            enabled=True,
            ping_enabled=False,
            site="",
            group="default",
            contexts=[],
            context_credentials={},
        )
        | (d.data if d else {})
        | p
    )
    host(data)
    invalid(
        type(data.get("monitor_polling", False)) is bool
        and type(data.get("ping_via_jump", False)) is bool
    )
    invalid(
        data["os"] in drivers.COMMANDS
        and re.fullmatch(r"[\w][\w .-]{0,79}", data["name"])
    )
    invalid(all(isinstance(data[k], bool) for k in ("enabled", "ping_enabled")))
    invalid(resource(db, "device-groups", data["group"]))
    names(data["contexts"])
    if "legacy_ssh" in p:
        # Re-validated on every change; an unchanged, expired exception may stay on record.
        data["legacy_ssh"] = legacy_ssh(p["legacy_ssh"])
    if not data.get("legacy_ssh"):
        data.pop("legacy_ssh", None)
    invalid(
        isinstance(data["context_credentials"], dict)
        and set(data["context_credentials"]) <= set(data["contexts"])
    )
    for cid in [*data["context_credentials"].values(), data.get("credential_id")]:
        if cid:
            item(db, Resource, cid, "credentials")
    if data.get("jump_id"):
        item(db, Resource, data["jump_id"], "jump-servers")
    invalid(not data.get("ping_via_jump") or data.get("jump_id"))
    route = (
        str(data.get("jump_id") or "") + "/" + data["host"] + "/" + str(data["port"])
    )
    if d is None:
        d = Device(id=uid(), state={})
    if route != d.route:
        d.state = {}
    d.route, d.group, d.data = route, data["group"], data
    return d


def device_view(d):
    data = d.data | d.state
    if data.get("legacy_ssh"):
        data["legacy_ssh_active"] = data["legacy_ssh"]["expires"] > time.time()
    data["monitor_mode"] = drivers.monitor_mode(
        data["os"], data.get("monitor_polling", False)
    )
    if not data["enabled"] or not data["ping_enabled"]:
        data["status"] = "DISABLED"
    elif time.time() - data.get("time", time.time()) > 180:
        data["status"] = "STALE"
    return {"status": "UNKNOWN", **data, "id": d.id}


def edit(db, kind, p, r=None):
    if kind == "commands":
        if "timeout" in p:
            invalid(
                set(p) == {"id", "timeout"}
                and type(p["timeout"]) is int
                and 1 <= p["timeout"] <= 900
            )
            base = item(db, Resource, p["id"], kind)
            version = base.data["version"] + 1
            name = base.data["os"] + "/" + base.data["code"] + "@" + str(version)
            revised = Resource(
                id=uid(),
                kind=kind,
                name=name,
                data=base.data
                | dict(timeout=p["timeout"], approved=False, version=version),
            )
            db.add(revised)
            return revised
        invalid(set(p) == {"id", "approved"} and type(p["approved"]) is bool)
        r = item(db, Resource, p["id"], kind)
        r.data = r.data | {"approved": p["approved"]}
        return r
    data = (r.data if r else {}) | p
    name = data.pop("name", r.name if r else "")
    invalid(re.fullmatch(r"[\w][\w .@-]{0,79}", name))
    secret = reveal(r.secret) if r and r.secret else {}
    for key in ("password", "passphrase", "private_key"):
        if key in data:
            secret[key] = data.pop(key) or None
    if kind == "device-groups":
        invalid(not data and (not r or r.name == name))
    elif kind == "address-groups":
        invalid(set(data) == {"addresses"})
        data["addresses"] = addresses(data["addresses"])
    elif kind == "credentials":
        invalid(
            set(data) == {"username"}
            and data["username"]
            and bool(secret.get("password")) != bool(secret.get("private_key"))
        )
    elif kind == "jump-servers":
        invalid(set(data) == {"host", "port", "credential_id", "fingerprint"})
        host(data)
        item(db, Resource, data["credential_id"], "credentials")
    elif kind == "command-profiles":
        invalid(
            isinstance(data["command_ids"], list)
            and data["command_ids"]
            and not set(p) - {"name", "command_ids"}
        )
        version = r.data["version"] + 1 if r else 1
        if r:
            name = name.split("@")[0] + "@" + str(version)
            r = None
        data["version"] = version
        for id in data["command_ids"]:
            item(db, Resource, id, "commands")
    elif kind == "settings":
        invalid(not data.get("secondary") or allowed_server(data["secondary"]))
        invalid(allowed_server(data["host"]) and 0 < int(data["port"]) < 65536)
        if name == "ldap":
            invalid(data["tls"] in ("ldaps", "starttls") and secret.get("password"))
            for m in data["mappings"]:
                invalid(
                    m["role"] in ("Admin", "Operator", "Viewer", "Auditor")
                    and isinstance(m["groups"], list)
                )
        else:
            invalid(
                name == "smtp"
                and data["tls"] in ("starttls", "implicit")
                and isinstance(data["allowed"], list)
            )
        invalid(
            not set(data)
            - set(
                "host secondary port tls username sender allowed max_bytes bind_dn base_dn attribute mappings enabled".split()
            )
        )
    if not r:
        r = Resource(id=uid(), kind=kind)
    r.name, r.data, r.secret = name, data, seal(secret)
    db.add(r)
    return r


def binding(d):
    keys = (
        "host",
        "port",
        "os",
        "group",
        "jump_id",
        "fingerprint",
        "credential_id",
        "contexts",
        "context_credentials",
    )
    values = {k: d.data.get(k) for k in keys}
    if d.data.get("legacy_ssh"):
        # Added only when present so that existing schedules keep their bindings.
        values["legacy_ssh"] = d.data["legacy_ssh"]
    return digest(json.dumps(values, sort_keys=True))


def addresses(values):
    invalid(isinstance(values, list) and 1 <= len(values) <= 100)
    invalid(
        all(
            isinstance(v, str)
            and re.fullmatch(r"[a-zA-Z0-9_+.-]{1,64}@[a-zA-Z0-9.-]{1,253}", v)
            and ".." not in v
            for v in values
        )
    )
    return list(dict.fromkeys(values))


def recipients(db, p):
    groups = p.get("address_group_ids", [])
    invalid(isinstance(groups, list) and len(groups) <= 100)
    direct = p.get("recipients", [])
    invalid(isinstance(direct, list))
    return addresses(
        direct
        + [
            v
            for id in groups
            for v in item(db, Resource, id, "address-groups").data["addresses"]
        ]
    )


def expand_devices(db, u, p):
    groups = p.get("device_groups")
    if not groups:
        return p
    invalid(isinstance(groups, list) and len(groups) <= 300 and not p.get("device_ids"))
    for name in groups:
        require(
            ("*" in u.groups or name in u.groups)
            and resource(db, "device-groups", name)
        )
    ids = [
        d.id
        for d in db.scalars(
            select(Device).where(Device.group.in_(groups)).order_by(Device.id)
        )
        if d.data["enabled"]
    ]
    return p | dict(
        device_ids=ids,
        contexts={i: v for i, v in p.get("contexts", {}).items() if i in ids},
    )


def plan(db, u, p):
    p = expand_devices(db, u, p)
    invalid(
        not set(p)
        - set(
            "device_ids device_groups include_command_version_ids exclude_command_version_ids profile_version_id contexts interval cron timezone name enabled frequency day time weekday notification".split()
        )
    )
    if "notification" in p:
        invalid(isinstance(p["notification"], dict) and bool(p["notification"]))
        n = p["notification"].copy()
        n["recipients"] = recipients(db, n)
        n.pop("address_group_ids", None)
        p = p | {"notification": n}
        invalid(
            isinstance(n, dict)
            and set(n) <= {"when", "recipients", "mode"}
            and n["when"] in ("always", "failure", "success")
            and n.get("mode", "") in ("", "summary", "split", "url", "cancel")
        )
        invalid(
            isinstance(n["recipients"], list)
            and 0 < len(n["recipients"]) <= 100
            and all(
                re.fullmatch(r"[a-zA-Z0-9_+.-]+@[a-zA-Z0-9.-]+", a)
                for a in n["recipients"]
            )
        )
    ids = p["device_ids"]
    invalid(isinstance(ids, list) and 0 < len(ids) <= 300 and len(set(ids)) == len(ids))
    ctx = p.get("contexts", {})
    invalid(isinstance(ctx, dict) and set(ctx) <= set(ids))
    profile = p.get("profile_version_id")
    base = (
        item(db, Resource, profile, "command-profiles").data["command_ids"]
        if profile
        else []
    )
    codes = list(dict.fromkeys(base + p.get("include_command_version_ids", [])))
    cmds = []
    for k in codes:
        if k not in p.get("exclude_command_version_ids", []):
            r = item(db, Resource, k, "commands")
            invalid(
                r.data["approved"]
                and drivers.COMMANDS[r.data["os"]][r.data["code"]] == r.data["command"]
            )
            cmds.append(dict(id=k, **r.data))
    invalid(len(set((c["os"], c["code"]) for c in cmds)) == len(cmds))
    fingerprints = {}
    for id in ids:
        d = target(db, u, id)
        fingerprints[id] = binding(d)
        scopes = ctx.get(id, [])
        names(scopes)
        invalid(set(scopes) <= set(d.data["contexts"]))
        wanted = [c for c in cmds if c["os"] == d.data["os"]]
        invalid(wanted)
        # Every selected context must receive at least one context-aware command.
        steps = drivers.plan(
            drivers.Device(d.data["os"], None, contexts=tuple(d.data["contexts"])),
            [c["code"] for c in wanted],
            scopes,
        )
        invalid(steps and all(any(s[0] == k for s in steps) for k in scopes))
    require(services.capacity(LOG)["level"] != "BLOCKED", 409, "STORAGE_FULL")
    return p | dict(
        commands=cmds,
        bindings=fingerprints,
        profile_version_id=None,
        include_command_version_ids=[c["id"] for c in cmds],
    )


def create(db, u, kind, data, key=None, when=None):
    if key:
        key = digest(u.id + kind + key)
        existing = db.scalar(select(Record).filter_by(key=key))
        if existing:
            require(existing.data == data, 409, "CONFLICT")
            return existing
    r = Record(
        id=uid(),
        kind=kind,
        owner=u.id,
        data=data,
        key=key,
        status="PENDING",
        due=when or time.time(),
        result={},
    )
    db.add(r)
    if kind == "schedules":
        r.status = "ACTIVE" if data.get("enabled", True) else "PAUSED"
    if kind == "jobs":
        r.result = {"done": 0, "total": len(data["device_ids"])}
        for id in data["device_ids"]:
            db.add(
                Record(
                    kind="task",
                    owner=u.id,
                    status="PENDING",
                    due=time.time(),
                    key=r.id + "/" + id,
                    data={"parent": r.id, "device_ids": [id]},
                )
            )
    audit(db, u, "create:" + kind, r.id)
    return r


def visible(db, u, r):
    if not r or (r.owner != u.id and not admin(u)):
        return False
    return all(access(u, db.get(Device, k)) for k in r.data.get("device_ids", []))


def view(r):
    return (
        {k: v for k, v in r.data.items() if k != "bindings"}
        | r.result
        | dict(
            id=r.id,
            created_at=r.created,
            status=r.status,
            next_run=r.due,
            enabled=r.status == "ACTIVE",
        )
    )
