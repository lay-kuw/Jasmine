"""Loopback-only TLS fixtures. No external directory, mail relay or real credentials."""

import base64
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
import ipaddress
import secrets
import socket
import socketserver
import ssl
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from ldap3.core.exceptions import LDAPInvalidCredentialsResult
from ldap3.protocol.rfc4511 import LDAPMessage
from pyasn1.codec.ber import decoder
from pyasn1.error import SubstrateUnderrunError

from backend import auth, services

HOST = "127.0.0.1"
BASE = "dc=invalid"
USER = "uid=reader," + BASE
SERVICE = "cn=lookup," + BASE
GROUP = "cn=ops," + BASE


@pytest.fixture
def tls(tmp_path, monkeypatch):
    def cert(cn, parent=None):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, cn)])
        now = datetime.now(timezone.utc)
        signer, issuer = parent or (key, name)
        b = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(
                x509.BasicConstraints(ca=not parent, path_length=None), critical=True
            )
        )
        if parent:
            b = b.add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.IPAddress(ipaddress.ip_address(HOST)),
                        x509.DNSName("localhost"),
                    ]
                ),
                critical=False,
            )
        f = tmp_path / (cn + ".pem")
        f.write_bytes(
            b.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
        )
        return key, name, str(f)

    k, n, ca = cert("fixture")
    key, _, leaf = cert("local", (k, n))
    _, _, wrong = cert("unrelated")
    path = tmp_path / "server.key"
    path.touch(mode=0o600)
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(leaf, path)
    monkeypatch.setenv("LDAP_CA", ca)
    monkeypatch.setenv("JASMINE_SERVERS", "localhost")
    lookup = socket.getaddrinfo

    def resolve(host, *args, **kw):
        assert host in ("localhost", HOST)
        return lookup(HOST, *args, **kw)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "getfqdn", lambda *_: "loopback.invalid")
    return SimpleNamespace(
        ctx=ctx,
        ca=ca,
        wrong=wrong,
        secret=secrets.token_urlsafe(20),
        messages=[],
        binds=[],
        mode="normal",
    )


@contextmanager
def listener(tls, handler, mode):
    errors = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(4)
            try:
                handler(self.request, tls, mode)
            except (ssl.SSLError, BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                errors.append(exc)

    with socketserver.ThreadingTCPServer((HOST, 0), Handler) as server:
        thread = threading.Thread(
            target=server.serve_forever, args=(0.02,), daemon=True
        )
        thread.start()
        try:
            yield dict(
                host=HOST,
                port=server.server_address[1],
                tls=mode,
                password=tls.secret,
                ca_file=tls.ca,
            )
        finally:
            server.shutdown()
            thread.join(2)
    assert not errors, errors


def smtp(sock, tls, mode):
    secure = mode == "implicit"
    if secure:
        sock = tls.ctx.wrap_socket(sock, server_side=True)
    auth_ok = False
    file = sock.makefile("rb")
    try:
        sock.sendall(b"220 fixture ESMTP\r\n")
        while line := file.readline(8192):
            command = line.split()[0].upper()
            response = b"250 OK"
            if command == b"EHLO":
                response = b"250-fixture\r\n250 " + (
                    b"AUTH PLAIN" if secure else b"STARTTLS"
                )
            elif command == b"STARTTLS":
                sock.sendall(b"220 go ahead\r\n")
                file.close()
                sock = tls.ctx.wrap_socket(sock, server_side=True)
                file = sock.makefile("rb")
                secure = True
                continue
            elif command == b"AUTH":
                assert secure
                auth_ok = (
                    base64.b64decode(line.split()[2])
                    == b"\x00local\x00" + tls.secret.encode()
                )
                response = b"235 OK" if auth_ok else b"535 denied"
            elif command == b"RCPT" and b"refused@" in line:
                response = b"550 recipient refused"
            elif command == b"DATA":
                assert secure and auth_ok
                sock.sendall(b"354 send\r\n")
                chunks = []
                while True:
                    chunk = file.readline(8192)
                    if chunk == b".\r\n":
                        break
                    assert chunk
                    chunks.append(chunk)
                tls.messages.append(b"".join(chunks))
                if tls.mode == "drop":
                    return
            elif command == b"QUIT":
                sock.sendall(b"221 bye\r\n")
                return
            sock.sendall(response + b"\r\n")
    finally:
        file.close()
        sock.close()


@pytest.mark.parametrize("mode", ["implicit", "starttls"])
def test_mail_tls(tls, tmp_path, mode):
    with listener(tls, smtp, mode) as cfg:
        cfg.update(
            username="local",
            allowed=["example.invalid"],
            sender="report@example.invalid",
            timeout=3,
        )
        assert services.test_smtp(cfg)["status"] == "OK"
        assert not tls.messages
        for bad in (dict(ca_file=tls.wrong), dict(password=secrets.token_urlsafe())):
            with pytest.raises(ValueError):
                services.test_smtp(cfg | bad)
        meta = services.save(
            tmp_path, dict(id="r", name="r", os="IOS"), "job", {"version": "simulated"}
        )

        def send(*recipients):
            return services.send_mail(cfg, tmp_path, [meta], list(recipients))["status"]

        assert send("refused@example.invalid") == "FAILED"
        assert not tls.messages
        assert send("read@example.invalid", "refused@example.invalid") == "PARTIAL"
        assert send("read@example.invalid") == "ACCEPTED"
        msg = message_from_bytes(tls.messages[-1], policy=policy.default)
        assert next(msg.iter_attachments()).get_content_type() == "application/zip"
        tls.mode = "drop"
        assert send("read@example.invalid") == "UNKNOWN"
        assert len(tls.messages) == 3


def tlv(tag, body=b""):
    length = len(body)
    return (
        bytes([tag])
        + (bytes([length]) if length < 128 else b"\x82" + length.to_bytes(2, "big"))
        + body
    )


def directory(sock, tls, mode):
    secure = mode == "ldaps"
    if secure:
        sock = tls.ctx.wrap_socket(sock, server_side=True)
    data = b""
    bound = False
    try:
        while chunk := sock.recv(8192):
            data += chunk
            try:
                packet, data = decoder.decode(data, asn1Spec=LDAPMessage())
            except SubstrateUnderrunError:
                continue
            mid = int(packet["messageID"])
            op = packet["protocolOp"]

            def answer(tag, body):
                sock.sendall(tlv(0x30, tlv(2, mid.to_bytes(4, "big")) + tlv(tag, body)))

            def done(tag, status=0):
                answer(tag, tlv(10, bytes([status])) + tlv(4) + tlv(4))

            def entry(dn, key=None, value=None):
                attr = tlv(0x30, tlv(4, key) + tlv(0x31, tlv(4, value))) if key else b""
                answer(0x64, tlv(4, dn.encode()) + tlv(0x30, attr))

            name = op.getName()
            req = op.getComponent()
            if name == "unbindRequest":
                return
            if name == "extendedReq":
                assert (
                    not secure and str(req["requestName"]) == "1.3.6.1.4.1.1466.20037"
                )
                done(0x78)
                sock = tls.ctx.wrap_socket(sock, server_side=True)
                secure = True
            elif name == "bindRequest":
                assert secure
                user = str(req["name"])
                tls.binds.append(user)
                bound = (
                    user in (SERVICE, USER)
                    and bytes(req["authentication"]["simple"]) == tls.secret.encode()
                )
                done(0x61, 0 if bound else 49)
            elif name == "searchRequest":
                base = str(req["baseObject"])
                if base:
                    assert secure and bound
                    if base == BASE:
                        if int(req["scope"]) == 0:
                            entry(BASE)
                        elif "reader" in req["filter"].prettyPrint():
                            entry(USER, b"entryUUID", b"test-user-id")
                    elif (
                        base == GROUP
                        and tls.mode != "revoked"
                        and USER in req["filter"].prettyPrint()
                    ):
                        entry(GROUP)
                done(0x65)
            else:
                raise AssertionError(name)
    finally:
        sock.close()


@pytest.mark.parametrize("mode", ["ldaps", "starttls"])
def test_directory_tls(tls, monkeypatch, mode):
    with listener(tls, directory, mode) as cfg:
        cfg.update(
            host="localhost",
            bind_dn=SERVICE,
            base_dn=BASE,
            attribute="uid",
            mappings=[dict(dn=GROUP, role="Viewer", groups=["demo"])],
        )
        assert services.test_ldap(cfg)["status"] == "OK"
        assert auth.directory(cfg, "reader", tls.secret) == (
            b"test-user-id".hex(),
            ["Viewer"],
            ["demo"],
        )
        assert tls.binds == [SERVICE, SERVICE, USER]
        with pytest.raises(LDAPInvalidCredentialsResult):
            auth.directory(cfg, "reader", "invalid")
        tls.mode = "revoked"
        with pytest.raises(HTTPException) as e:
            auth.directory(cfg, "reader")
        assert e.value.status_code == 403
        before = len(tls.binds)
        monkeypatch.setenv("LDAP_CA", tls.wrong)
        with pytest.raises(ValueError):
            services.test_ldap(cfg)
        assert len(tls.binds) == before
