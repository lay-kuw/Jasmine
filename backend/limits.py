"""Limit concurrent sessions across processes sharing the local data volume."""

import fcntl
from contextlib import contextmanager, ExitStack
from .db import ROOT, digest


class Busy(Exception):
    pass


def claim(stack, name, count):
    path = ROOT / "locks"
    path.mkdir(mode=0o700, exist_ok=True)
    for idx in range(count):
        handle = (path / (digest(name) + "-" + str(idx))).open("ab")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
        else:
            stack.enter_context(handle)
            return
    raise Busy(name.split("/")[0])


@contextmanager
def slots(kind, device_id, jump_id=None):
    with ExitStack() as stack:
        claim(stack, kind, 20)
        claim(stack, kind + "/" + device_id, 1)
        if kind != "ping" or jump_id:
            claim(stack, "ssh", 40)
        if jump_id:
            claim(stack, "bastion/" + jump_id, 20)
            claim(
                stack,
                kind + "-jump/" + jump_id,
                5 if kind == "ping" else 10 if kind == "capture" else 20,
            )
        yield
