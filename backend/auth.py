import ipaddress, os, time, ssl, hmac, secrets, re
from fastapi import HTTPException, Request
from ldap3 import Server, Connection, Tls, BASE, SUBTREE
from ldap3.utils.conv import escape_filter_chars
from ldap3.core.exceptions import LDAPSocketOpenError, LDAPCommunicationError
from .db import User, Session, resource, reveal, digest, select, PasswordHasher, audit


def require(ok, code=403, msg="DENIED"):
    if not ok:
        raise HTTPException(code, msg)


def admin(u):
    return "Admin" in u.roles


def operate(u):
    return admin(u) or "Operator" in u.roles


def access(u, d):
    return d and ("*" in u.groups or d.group in u.groups)


def allowed_server(host):
    return host in os.getenv("JASMINE_SERVERS", "").split(",") and bool(host)


def directory(config, name, password=None):
    try:
        return query_directory(config, name, password)
    except (LDAPSocketOpenError, LDAPCommunicationError, OSError):
        if not config.get("secondary"):
            raise
        return query_directory(config | dict(host=config["secondary"]), name, password)


def query_directory(config, name, password=None):
    c = config
    require(allowed_server(c["host"]) and c["tls"] in ("ldaps", "starttls"))
    require(c["attribute"] in ("uid", "sAMAccountName", "userPrincipalName"))
    tls = Tls(
        validate=ssl.CERT_REQUIRED,
        ca_certs_file=os.getenv("LDAP_CA"),
        valid_names=[c["host"]],
    )
    server = Server(
        c["host"],
        port=int(c["port"]),
        use_ssl=c["tls"] == "ldaps",
        tls=tls,
        connect_timeout=5,
    )

    def bind(dn, pw):
        require(dn and pw, 401)
        conn = Connection(
            server,
            user=dn,
            password=pw,
            auto_referrals=False,
            receive_timeout=8,
            raise_exceptions=True,
        )
        try:
            conn.open()
            if c["tls"] == "starttls":
                require(conn.start_tls())
            require(conn.bind(), 401)
            return conn
        except Exception:
            conn.unbind()
            raise

    conn = bind(c["bind_dn"], c["password"])
    try:
        ad = c["attribute"] != "uid"
        key = "objectGUID" if ad else "entryUUID"
        conn.search(
            c["base_dn"],
            "(" + c["attribute"] + "=" + escape_filter_chars(name) + ")",
            SUBTREE,
            attributes=[key],
            size_limit=2,
        )
        require(len(conn.entries) == 1, 401)
        entry = conn.entries[0]
        external = entry[key].raw_values[0].hex()
        dn = entry.entry_dn
        if password is not None:
            bind(dn, password).unbind()
        roles, groups = set(), set()
        rule = "member:1.2.840.113556.1.4.1941:" if ad else "member"
        for mapping in c["mappings"]:
            conn.search(
                mapping["dn"],
                "(" + rule + "=" + escape_filter_chars(dn) + ")",
                BASE,
                attributes=["1.1"],
            )
            if conn.entries:
                roles.add(mapping["role"])
                groups.update(mapping["groups"])
        require(roles and groups, 403)
        return external, sorted(roles), sorted(groups)
    finally:
        conn.unbind()


def refresh(db, u, password=None):
    require(u and u.enabled, 401)
    if u.password or (password is None and time.time() - u.checked < 300):
        return
    try:
        setting = resource(db, "settings", "ldap")
        require(setting and setting.data.get("enabled", True), 401)
        external, roles, groups = directory(
            setting.data | reveal(setting.secret), u.username, password
        )
        require(not u.external or u.external == external, 401)
        u.external, u.roles, u.groups, u.checked = external, roles, groups, time.time()
    except Exception:
        db.query(Session).filter_by(user=u.id).delete()
        raise HTTPException(401, "DIRECTORY_DENIED") from None


def session(db, req):
    cookie = req.cookies.get("jasmine", "")
    row = db.get(Session, digest(cookie))
    now = time.time()
    require(
        row and now - row.created < 28800 and now - row.seen < 1800,
        401,
        "LOGIN_REQUIRED",
    )
    u = db.get(User, row.user)
    if u and u.password:
        require(local_ok(req))
    refresh(db, u)
    if isinstance(req, Request) and req.method != "GET":
        require(hmac.compare_digest(req.headers.get("x-csrf-token", ""), row.csrf))
        row.seen = now
    return row, u


def local_ok(req):
    """Emergency local login source check. Entries are IP addresses or CIDRs."""
    if not req.client:
        return False
    try:
        addr = ipaddress.ip_address(req.client.host)
    except ValueError:
        return req.client.host in os.getenv("JASMINE_ADMIN_IPS", "").split(",")
    for entry in os.getenv("JASMINE_ADMIN_IPS", "127.0.0.1,::1").split(","):
        try:
            if addr in ipaddress.ip_network(entry.strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def me(row, u):
    return dict(
        id=u.id,
        username=u.username,
        roles=u.roles,
        groups=u.groups,
        csrf=row.csrf,
        prefs=u.prefs,
        permissions=u.permissions,
        provider="local" if u.password else "ldap",
    )


def login(db, req, p, res):
    name = p["username"]
    require(
        isinstance(name, str)
        and re.fullmatch(r"[\w.@-]{1,128}", name)
        and isinstance(p["password"], str)
        and 0 < len(p["password"]) <= 1024,
        401,
    )
    u = db.scalar(select(User).filter_by(username=name))
    if p.get("provider") == "local":
        require(local_ok(req) and u and u.enabled and u.password, 401)
        try:
            PasswordHasher().verify(u.password, p["password"])
        except Exception:
            raise HTTPException(401, "LOGIN_FAILED") from None
    else:
        require(p.get("provider", "ldap") == "ldap" and not (u and u.password), 401)
        if not u:
            u = User(username=name, enabled=True)
        refresh(db, u, p["password"])
        db.add(u)
        db.flush()
    token = secrets.token_urlsafe(48)
    row = Session(id=digest(token), csrf=secrets.token_urlsafe(), user=u.id)
    db.add(row)
    audit(db, u, "login")
    res.set_cookie(
        "jasmine", token, secure=True, httponly=True, samesite="strict", max_age=28800
    )
    return me(row, u)
