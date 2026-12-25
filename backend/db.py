import os, re, time, uuid, hashlib, json
from pathlib import Path
from sqlalchemy import (
    Column,
    String,
    Float,
    JSON,
    Boolean,
    ForeignKey,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.orm import declarative_base, sessionmaker
from cryptography.fernet import Fernet
from argon2 import PasswordHasher

ROOT = Path(os.getenv("JASMINE_DATA", ".runtime")).resolve()
ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
LOG = ROOT / "artifacts"
LOG.mkdir(exist_ok=True, mode=0o700)
# Browsers omit the default port in the Origin header.
ORIGIN = re.sub(r":443$", "", os.getenv("JASMINE_ORIGIN", "https://localhost").rstrip("/"))
KEY = Path(os.getenv("JASMINE_KEY", ROOT / "key"))
engine = create_engine(
    os.getenv("DATABASE_URL", "sqlite:///" + str(ROOT / "hub.db")),
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=35,
    pool_timeout=10,
)
DB = sessionmaker(engine, expire_on_commit=False)
Base = declarative_base()


def uid():
    return str(uuid.uuid4())


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def cipher():
    if KEY.stat().st_mode & 0o077:
        raise PermissionError("Key must be private")
    return Fernet(KEY.read_bytes().strip())


def seal(data):
    return cipher().encrypt(json.dumps(data).encode()).decode()


def reveal(value):
    return json.loads(cipher().decrypt(value.encode()))


def pk():
    return Column(String, primary_key=True, default=uid)


def stamp():
    return Column(Float, default=time.time, index=True)


class User(Base):
    __tablename__ = "users"
    id = pk()
    username = Column(String, unique=True)
    external = Column(String, unique=True)
    password = Column(String)
    roles = Column(JSON, default=list)
    groups = Column(JSON, default=list)
    enabled = Column(Boolean, default=True)
    checked = stamp()
    prefs = Column(JSON, default=dict)
    permissions = Column(JSON, default=list, nullable=False, server_default="[]")


class Session(Base):
    __tablename__ = "sessions"
    id = pk()
    user = Column(ForeignKey("users.id"), index=True)
    created = stamp()
    seen = stamp()
    csrf = Column(String)


class Resource(Base):
    __tablename__ = "resources"
    id = pk()
    kind = Column(String, index=True)
    name = Column(String)
    data = Column(JSON, default=dict)
    secret = Column(String)
    __table_args__ = (UniqueConstraint("kind", "name"),)


class Device(Base):
    __tablename__ = "devices"
    id = pk()
    route = Column(String, unique=True)
    group = Column(String, index=True)
    data = Column(JSON)
    state = Column(JSON, default=dict)
    next_ping = Column(Float, index=True, default=0)


class PingEvent(Base):
    __tablename__ = "ping_events"
    id = pk()
    device = Column(ForeignKey("devices.id"), index=True)
    observed = stamp()
    data = Column(JSON)


def ping_enabled(db):
    setting = resource(db, "settings", "ping")
    return setting is None or setting.data["enabled"]


class Record(Base):
    __tablename__ = "operations"
    id = pk()
    kind = Column(String, index=True)
    owner = Column(ForeignKey("users.id"), index=True)
    status = Column(String, index=True)
    created = stamp()
    updated = Column(Float, default=time.time, onupdate=time.time)
    due = Column(Float, index=True)
    key = Column(String, unique=True)
    data = Column(JSON)
    result = Column(JSON, default=dict)


class Artifact(Base):
    __tablename__ = "artifacts"
    id = pk()
    device = Column(ForeignKey("devices.id"), index=True)
    job = Column(ForeignKey("operations.id"), index=True)
    created = stamp()
    meta = Column(JSON)
    sensitive = Column(Boolean, default=False)
    deleted = Column(Boolean, default=False)
    delete_requested_by = Column(String)


class Audit(Base):
    __tablename__ = "audit_logs"
    id = pk()
    actor = Column(String, index=True)
    action = Column(String)
    resource = Column(String)
    created = stamp()


def audit(db, u, action, resource=""):
    db.add(
        Audit(
            actor=u.username if isinstance(u, User) else u,
            action=action,
            resource=resource,
        )
    )


def resource(db, kind, name):
    return db.scalar(select(Resource).filter_by(kind=kind, name=name))


def init(password=None):
    from .drivers import COMMANDS, catalog

    if not KEY.exists():
        with os.fdopen(
            os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as f:
            f.write(Fernet.generate_key())
    cipher()
    with DB.begin() as db:
        if not db.scalar(select(User).filter_by(username="admin")):
            if not password or len(password) < 16:
                raise ValueError("Admin password must be at least 16 characters")
            db.add(
                User(
                    username="admin",
                    roles=["Admin"],
                    groups=["*"],
                    password=PasswordHasher().hash(password),
                )
            )
        if not resource(db, "device-groups", "default"):
            db.add(Resource(kind="device-groups", name="default"))
        for platform, cmds in COMMANDS.items():
            for code, cli in cmds.items():
                name = platform + "/" + code
                if not resource(db, "commands", name):
                    db.add(
                        Resource(
                            kind="commands",
                            name=name,
                            # Existing rows are never rewritten: versions stay immutable.
                            data=dict(
                                os=platform,
                                code=code,
                                command=cli,
                                version=1,
                                approved=catalog.INFO[code]["approved"],
                                sensitive=catalog.INFO[code]["sensitive"],
                            )
                            | (
                                {"timeout": catalog.INFO[code]["timeout"]}
                                if catalog.INFO[code]["timeout"]
                                else {}
                            ),
                        )
                    )


if __name__ == "__main__":
    import getpass, sys

    init(
        sys.stdin.readline().strip()
        if not sys.stdin.isatty()
        else getpass.getpass("Emergency Admin password: ")
    )
