"""Immutable per-device captures. The caller owns authorization and DB commits."""

import csv
import errno
import fcntl
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

MAX_SIZE = 100 * 1024**2
MAX_ARCHIVE_INPUT = 512 * 1024**2


def capacity(root):
    base = Path(root)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    total, used, free = shutil.disk_usage(base)
    percent = 100 * used / (used + free)
    level = (
        "BLOCKED"
        if percent >= 95
        else "WARNING"
        if percent >= 85
        else "NOTICE"
        if percent >= 70
        else "OK"
    )
    return dict(total=total, free=free, percent=percent, level=level)


def _id(value):
    value = str(value)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Invalid ID")
    return value


def _location(root, relative):
    base = Path(root).resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base) or not path.name.endswith(".log.gz"):
        raise ValueError("Invalid log path")
    return path


def _line(value):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:1024]


def _fsync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(
    root,
    device,
    job,
    outputs,
    *,
    termon=False,
    profile="",
    status=None,
    before_publish=None,
):
    disk = capacity(root)
    if disk["level"] == "BLOCKED":
        raise OSError(errno.ENOSPC, "Storage limit reached")
    now = time.time()
    started = datetime.fromtimestamp(now, timezone.utc)
    did, job = _id(device["id"]), _id(job)
    prefix = f"termon/{did}" if termon else f"captures/{did}/{started:%Y/%m}"
    relative = f"{prefix}/{job}.log.gz"
    path = _location(root, relative)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    temp = Path(root) / "tmp"
    temp.mkdir(mode=0o700, parents=True, exist_ok=True)
    label = "Termon" if termon else "Device Capture"
    name, platform = _line(device["name"]), _line(device["os"])
    raw = bytearray(
        (
            f"Jasmine Hub | {label}\nHostname: {name}\nDevice ID: {did}\n"
            f"Job ID: {job}\nPlatform: {platform}\nStarted: {started.isoformat()}\n"
            f"Profile version: {_line(profile)}\n"
        ).encode()
    )
    offsets, commands = {}, []
    if isinstance(outputs, dict):
        outputs = (dict(key=k, text=v) for k, v in outputs.items())
    truncated = False
    for item in outputs:
        key = _line(item["key"])
        if not key or key in offsets:
            raise ValueError("Duplicate or blank command key")
        record = {
            k: item[k]
            for k in ("id", "version", "started", "ended", "error", "status", "context")
            if k in item
        }
        record.setdefault("status", "SUCCESS")
        data = item["text"]
        if isinstance(data, bytes):
            try:
                data = data.decode()
            except UnicodeDecodeError:
                data = data.decode(errors="replace")
                record.update(status="PARTIAL", error="DECODE_ERROR")
        raw.extend(f"--- COMMAND: {key} ---\n".encode())
        free = capacity(root)["free"]
        available = max(0, min(MAX_SIZE, free - 65536) - len(raw) - 128)
        body = data[:available].encode()
        if len(body) > available or len(data) > available:
            truncated = True
            body = body[:available].decode(errors="ignore").encode()
            record.update(status="PARTIAL", error="TRUNCATED")
        offsets[key] = [len(raw), len(body)]
        commands.append(dict(key=key, offset=len(raw), length=len(body), **record))
        raw.extend(body)
        if not body.endswith(b"\n"):
            raw.extend(b"\n")
        if truncated:
            break
    if not commands:
        raise ValueError("Empty capture")
    results = {item["status"] for item in commands}
    if status in (None, "SUCCESS"):
        status = (
            "SUCCESS"
            if results == {"SUCCESS"}
            else "PARTIAL"
            if results & {"SUCCESS", "PARTIAL"}
            else "FAILED"
        )
    raw.extend(f"--- RESULT: {_line(status)} ---\n".encode())
    ident = uuid.uuid4().hex
    with tempfile.NamedTemporaryFile(
        dir=temp, prefix=ident, suffix=".tmp", delete=False
    ) as f:
        try:
            with gzip.GzipFile(fileobj=f, mode="wb", filename="", mtime=0) as gz:
                gz.write(raw)
            f.flush()
            os.fsync(f.fileno())
            f.seek(0)
            stored = hashlib.file_digest(f, "sha256").hexdigest()
            metadata = dict(
                id=ident,
                device_id=did,
                name=name,
                job=job,
                path=relative,
                size=len(raw),
                stored_size=os.fstat(f.fileno()).st_size,
                sha256=hashlib.sha256(raw).hexdigest(),
                stored_sha256=stored,
                status=status,
                time=now,
                offsets=offsets,
                commands=commands,
                truncated=truncated,
                termon=termon,
                os=platform,
            )
            if before_publish:
                before_publish(metadata)
            # Link on the same filesystem atomically without replacing a prior delivery.
            os.link(f.name, path)
            _fsync_dir(path.parent)
        finally:
            Path(f.name).unlink(missing_ok=True)
    return metadata


@contextmanager
def hold(root, metas):
    handles = []
    try:
        for meta in metas:
            path = _location(root, meta["path"])
            f = path.open("rb")
            handles.append(f)
            fcntl.flock(f, fcntl.LOCK_SH)
            if not os.path.samestat(os.fstat(f.fileno()), path.stat()):
                raise FileNotFoundError
        yield
    finally:
        for f in handles:
            f.close()


def delete(root, meta):
    path = _location(root, meta["path"])
    with path.open("rb") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        path.unlink()
        _fsync_dir(path.parent)
        return True


def read(root, meta, command=None):
    path = _location(root, meta["path"])
    with hold(root, [meta]), path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != meta["stored_sha256"]:
            raise ValueError("Corrupted file")
        f.seek(0)
        with gzip.GzipFile(fileobj=f) as gz:
            data = gz.read(meta["size"] + 1)
    if len(data) != meta["size"] or hashlib.sha256(data).hexdigest() != meta["sha256"]:
        raise ValueError("Corrupted content")
    if command:
        if command not in meta["offsets"]:
            return "[NOT CAPTURED]"
        offset, length = meta["offsets"][command]
        info = next(x for x in meta["commands"] if x["key"] == command)
        text = data[offset : offset + length].decode()
        return text if info["status"] == "SUCCESS" else f"[{info['status']}]\n{text}"
    return data.decode()


def archive(root, metas, destination=None):
    if not metas or len({m["id"] for m in metas}) != len(metas):
        raise ValueError("Missing or duplicate logs")
    if sum(m["size"] for m in metas) > MAX_ARCHIVE_INPUT:
        raise ValueError("Archive input exceeds limit")
    data, summary = (
        destination if destination is not None else io.BytesIO(),
        io.StringIO(newline=""),
    )
    writer = csv.writer(summary)
    writer.writerow(["device", "id", "status", "bytes", "sha256"])
    manifest = []
    with hold(root, metas), zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for m in metas:
            safe = re.sub(r"[^a-zA-Z0-9_-]", "_", m["name"])[:60]
            filename = f"log-{safe}-{_id(m['id'])}.log"
            z.writestr(filename, read(root, m))
            writer.writerow([safe, m["id"], _id(m["status"]), m["size"], m["sha256"]])
            manifest.append(
                dict(
                    filename=filename,
                    **{
                        k: m[k]
                        for k in (
                            "device_id",
                            "job",
                            "sha256",
                            "time",
                            "status",
                            "offsets",
                        )
                    },
                )
            )
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        z.writestr("summary.csv", summary.getvalue())
    if destination is None:
        return data.getvalue()


def inspect_storage(root, metas, verify=False):
    """Report discrepancies; never remove or attach orphaned capture files automatically."""
    base = Path(root).resolve()
    known = {}
    missing, corrupt = [], []
    for meta in metas:
        path = _location(base, meta["path"])
        known[path] = meta["id"]
        try:
            if verify:
                read(base, meta)
            elif path.stat().st_size != meta["stored_size"]:
                corrupt.append(meta["id"])
        except FileNotFoundError:
            missing.append(meta["id"])
        except (ValueError, gzip.BadGzipFile, EOFError):
            corrupt.append(meta["id"])
    orphan = sorted(
        str(path.relative_to(base))
        for folder in ("captures", "termon")
        for path in (base / folder).rglob("*.log.gz")
        if path not in known
    )
    return dict(missing=missing, corrupt=corrupt, orphan=orphan)


def cleanup_tmp(root):
    """Only private working files older than 24 hours are eligible."""
    tmp = Path(root) / "tmp"
    if tmp.is_symlink():
        raise ValueError("Invalid temporary directory")
    count = 0
    for file in tmp.glob("*.tmp"):
        if (
            not file.is_symlink()
            and file.is_file()
            and file.stat().st_mtime < time.time() - 86400
        ):
            file.unlink()
            count += 1
    return count
