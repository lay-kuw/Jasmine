import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend import domain, drivers


def exception(**kw):
    return dict(algorithms=["ssh-rsa", "diffie-hellman-group14-sha1"], reason="IOS 12.2 end of life",
                approver="network-lead", expires=time.time() + 86400) | kw


def test_valid_exception_is_normalized():
    value = domain.legacy_ssh(exception(reason="  old router  "))
    assert value["reason"] == "old router"
    # Stored in the catalogue order regardless of input order.
    assert value["algorithms"] == ["diffie-hellman-group14-sha1", "ssh-rsa"]
    assert domain.legacy_ssh(None) is None


@pytest.mark.parametrize("bad", [
    exception(algorithms=[]),
    exception(algorithms=["ssh-dss"]),
    exception(algorithms=["none"]),
    exception(algorithms=["ssh-rsa", "ssh-rsa"]),
    exception(reason=""),
    exception(approver="a\nb"),
    exception(expires=time.time() - 1),
    exception(expires=time.time() + 400 * 86400),
    exception(expires="tomorrow"),
    exception(extra=True),
])
def test_invalid_exception_rejected(bad):
    with pytest.raises(HTTPException):
        domain.legacy_ssh(bad)


def test_expired_exception_blocks_connection():
    expired = exception(expires=time.time() - 1)
    d = SimpleNamespace(data=dict(os="IOS", host="192.0.2.1", legacy_ssh=expired))
    with pytest.raises(drivers.DriverError, match="LEGACY_SSH_EXPIRED"):
        domain.connection(None, d)


def test_binding_unchanged_without_exception():
    base = dict(host="192.0.2.1", port=22, os="IOS", group="default")
    plain = domain.binding(SimpleNamespace(data=base))
    assert plain == domain.binding(SimpleNamespace(data=base | {"notes": "x"}))
    assert plain != domain.binding(SimpleNamespace(data=base | {"legacy_ssh": exception()}))
