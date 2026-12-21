"""Per-device legacy SSH exceptions.

The SSH library no longer ships SHA-1 key exchange or ssh-rsa signatures. Older
network devices often offer nothing else, so an administrator may approve a
named, expiring exception for a single device. Only the algorithms listed in
that exception are added, after every modern algorithm, and only for the
target device connection. Jump servers and every other device keep the default.
"""

from hashlib import sha1

from cryptography.hazmat.primitives import hashes
from paramiko import Transport
from paramiko.kex_gex import KexGexSHA256
from paramiko.kex_group14 import KexGroup14SHA256
from paramiko.rsakey import RSAKey


class KexGroup14SHA1(KexGroup14SHA256):
    name = "diffie-hellman-group14-sha1"
    hash_algo = sha1


class KexGroup1SHA1(KexGroup14SHA1):
    # RFC 2409 Oakley group 2 (1024-bit MODP).
    P = 0xFFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE65381FFFFFFFFFFFFFFFF  # noqa
    name = "diffie-hellman-group1-sha1"


class KexGexSHA1(KexGexSHA256):
    name = "diffie-hellman-group-exchange-sha1"
    hash_algo = sha1
    min_bits = 1024


class LegacyRSAKey(RSAKey):
    """RSA key that also accepts SHA-1 ("ssh-rsa") signatures."""

    HASHES = {**RSAKey.HASHES, "ssh-rsa": hashes.SHA1}


KEX = {k.name: k for k in (KexGroup14SHA1, KexGexSHA1, KexGroup1SHA1)}
KEYS = ("ssh-rsa",)
CIPHERS = ("aes128-cbc", "aes192-cbc", "aes256-cbc", "3des-cbc")
MACS = ("hmac-sha1", "hmac-sha1-96", "hmac-md5", "hmac-md5-96")
SUPPORTED = (*KEX, *KEYS, *CIPHERS, *MACS)
# Listed so that a request for them is rejected with a clear message.
UNSUPPORTED = ("ssh-dss",)

# Always removed from the default transport, even if the library still offers them.
DEFAULT_DISABLED = dict(
    kex=list(KEX),
    keys=["ssh-rsa", "ssh-dss"],
    pubkeys=["ssh-rsa", "ssh-dss"],
    ciphers=list(CIPHERS),
    macs=list(MACS),
)


def transport(allowed=()):
    """Return (Transport class, disabled_algorithms) for a set of approved algorithms."""
    allowed = tuple(dict.fromkeys(allowed))
    unknown = set(allowed) - set(SUPPORTED)
    if unknown:
        raise ValueError("Unsupported legacy algorithm: " + ",".join(sorted(unknown)))
    disabled = {k: [a for a in v if a not in allowed] for k, v in DEFAULT_DISABLED.items()}
    if not allowed:
        return Transport, disabled
    kex = tuple(a for a in KEX if a in allowed)
    rsa = "ssh-rsa" in allowed

    class LegacyTransport(Transport):
        _kex_info = {**Transport._kex_info, **{name: KEX[name] for name in kex}}
        _preferred_kex = Transport._preferred_kex + kex
        _key_info = {**Transport._key_info, **({"ssh-rsa": LegacyRSAKey} if rsa else {})}
        _preferred_keys = Transport._preferred_keys + (("ssh-rsa",) if rsa else ())
        _preferred_pubkeys = Transport._preferred_pubkeys + (("ssh-rsa",) if rsa else ())

        @property
        def preferred_pubkeys(self):
            # Servers that predate RFC 8308 do not announce server-sig-algs and only verify ssh-rsa.
            algos = super().preferred_pubkeys
            if "ssh-rsa" in algos and not self.server_extensions.get("server-sig-algs"):
                return ("ssh-rsa",) + tuple(a for a in algos if a != "ssh-rsa")
            return algos

    return LegacyTransport, disabled
