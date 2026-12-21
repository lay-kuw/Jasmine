"""Links identify files only. Every download still requires session and group checks."""
import os
import re
import ssl
import time
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
from ldap3 import BASE, NONE, Connection, Server, Tls

from .mail import _send

_PURPOSE = b'jasmine/download/v1\x00'
_WEEK = 7*24*60*60


def issue_link(cipher,origin,artifact_ids,ttl=86400):
    parsed = urlsplit(origin)
    if (parsed.scheme!='https' or not parsed.hostname or parsed.username is not None
            or parsed.path not in ('','/') or parsed.query or parsed.fragment
            or re.search(r'[\s\\]',origin)):
        raise ValueError('HTTPS origin required')
    if not isinstance(ttl,int) or not 1<=ttl<=_WEEK:
        raise ValueError('Invalid lifetime')
    if not isinstance(artifact_ids,(list,tuple)) or not 1<=len(artifact_ids)<=300:
        raise ValueError('Invalid artifact count')
    if any(not re.fullmatch('[a-f0-9]{32}',key) for key in artifact_ids) or len(set(artifact_ids))!=len(artifact_ids):
        raise ValueError('Invalid artifact IDs')
    # Binary IDs keep even the largest supported batch in a single HTTP request line.
    payload = _PURPOSE+int(time.time()+ttl).to_bytes(8,'big')+bytes.fromhex(''.join(artifact_ids))
    token = cipher.encrypt(payload).decode('ascii')
    return origin.rstrip('/')+'/api/v1/downloads/'+token


def verify_link(cipher,token):
    if not isinstance(token,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,7000}={0,2}',token):
        raise ValueError('Invalid link')
    try:
        payload = cipher.decrypt(token.encode('ascii'),ttl=_WEEK)
    except InvalidToken:
        raise ValueError('Invalid or expired link') from None
    if not payload.startswith(_PURPOSE):
        raise ValueError('Invalid link purpose')
    expires = int.from_bytes(payload[len(_PURPOSE):len(_PURPOSE)+8],'big')
    ids = payload[len(_PURPOSE)+8:]
    if expires<=time.time() or not 16<=len(ids)<=4800 or len(ids)%16:
        raise ValueError('Invalid or expired link')
    return [ids[i:i+16].hex() for i in range(0,len(ids),16)]


def test_smtp(config):
    if config['tls'] not in ('implicit','starttls') or bool(config.get('username'))!=bool(config.get('password')):
        raise ValueError('Invalid SMTP settings')
    if _send(config,(),None)!='OK':
        raise ValueError('SMTP connection failed')
    return dict(status='OK')


def test_ldap(config):
    c=config
    if c['tls'] not in ('ldaps','starttls') or not all(c.get(k) for k in ('bind_dn','password','base_dn')):
        raise ValueError('Invalid LDAP settings')
    try:
        tls = Tls(validate=ssl.CERT_REQUIRED,ca_certs_file=os.getenv('LDAP_CA'),valid_names=[c['host']])
        server = Server(c['host'],port=int(c['port']),use_ssl=c['tls']=='ldaps',
                        tls=tls,connect_timeout=5,get_info=NONE)
        conn = Connection(server,user=c['bind_dn'],password=c['password'],auto_referrals=False,
                          receive_timeout=8,raise_exceptions=True)
        try:
            conn.open()
            if c['tls']=='starttls' and not conn.start_tls():
                raise ValueError
            if not conn.bind():
                raise ValueError
            if not conn.search(c['base_dn'],'(objectClass=*)',BASE,attributes=['1.1']) or len(conn.entries)!=1:
                raise ValueError
            return dict(status='OK')
        finally:
            conn.unbind()
    except Exception:
        raise ValueError('LDAP connection failed') from None
