from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest
from fastapi import HTTPException
from backend import auth
from backend.limits import slots, Busy


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("JASMINE_SERVERS", "directory.invalid")
    return dict(
        host="directory.invalid",
        tls="starttls",
        port=389,
        attribute="sAMAccountName",
        base_dn="dc=invalid",
        bind_dn="cn=reader",
        password="fixture",
        mappings=[
            dict(dn="cn=read", role="Viewer", groups=["lab"]),
            dict(dn="cn=ops", role="Operator", groups=["lab", "other"]),
        ],
    )


def test_groups(settings):
    service = MagicMock()
    account = MagicMock()
    entry = MagicMock(entry_dn="cn=member")
    entry.__getitem__.return_value.raw_values = [b"identifier"]
    service.entries = [entry]
    with (
        patch.object(auth, "Server"),
        patch.object(auth, "Connection", side_effect=[service, account]) as factory,
    ):
        external, roles, groups = auth.directory(settings, "member", "fixture")
        assert roles == ["Operator", "Viewer"] and groups == ["lab", "other"]
        assert external == b"identifier".hex()
        assert "member:1.2.840.113556.1.4.1941:=" in service.search.call_args.args[1]
        assert not factory.call_args.kwargs["auto_referrals"]
        for c in (service, account):
            assert c.start_tls.called and c.bind.called and c.unbind.called


def test_unmapped_and_plain_forbidden(settings):
    with patch.object(auth, "Server"), patch.object(auth, "Connection") as factory:
        with pytest.raises(HTTPException):
            auth.directory(settings | dict(tls="plain"), "member")
        assert not factory.called
        with pytest.raises(HTTPException):
            auth.directory(settings, "unassigned")


def test_access_expired():
    u = SimpleNamespace(
        id="id", username="member", enabled=True, password=None, checked=1
    )
    db = MagicMock()
    with (
        patch.object(auth, "resource", return_value=None),
        pytest.raises(HTTPException) as e,
    ):
        auth.refresh(db, u)
    assert e.value.status_code == 401
    assert db.query.return_value.filter_by.return_value.delete.called


def test_limits(tmp_path, monkeypatch):
    import contextlib

    monkeypatch.setattr("backend.limits.ROOT", tmp_path)
    with slots("capture", "device"), slots("terminal", "device"):
        with pytest.raises(Busy), slots("capture", "device"):
            pass
    with contextlib.ExitStack() as stack:
        for i in range(5):
            stack.enter_context(slots("ping", str(i), "one"))
        with pytest.raises(Busy), slots("ping", "6", "one"):
            pass
        with slots("ping", "6", "two"):
            pass


def test_admin_source_accepts_ips_and_cidrs(monkeypatch):
    from types import SimpleNamespace
    from backend.auth import local_ok

    def req(host):
        return SimpleNamespace(client=SimpleNamespace(host=host))

    monkeypatch.setenv("JASMINE_ADMIN_IPS", "192.0.2.10,198.51.100.0/24")
    assert local_ok(req("192.0.2.10")) and local_ok(req("198.51.100.77"))
    assert not local_ok(req("192.0.2.11")) and not local_ok(req("2001:db8::1"))
    monkeypatch.setenv("JASMINE_ADMIN_IPS", "testclient")
    assert local_ok(req("testclient"))  # non-IP test client names keep working
