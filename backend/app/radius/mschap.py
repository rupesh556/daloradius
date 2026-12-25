"""MSCHAPv2 (RFC 2759): how a phone proves it knows the password without sending it.

It is weak by itself, so it is only ever used inside the TLS tunnel (see peap.py).
"""
import hashlib
import hmac

from Crypto.Cipher import DES
from Crypto.Hash import MD4

_MAGIC1 = b"Magic server to client signing constant"
_MAGIC2 = b"Pad to make it do more than one iteration"


def _des(key7: bytes, data: bytes) -> bytes:
    n = int.from_bytes(key7, "big")
    return DES.new(bytes((n >> (49 - 7 * i) & 0x7F) << 1 for i in range(8)), DES.MODE_ECB).encrypt(data)


def _hash(ours: bytes, theirs: bytes, username: bytes) -> bytes:
    return hashlib.sha1(theirs + ours + username).digest()[:8]


def response(nt_hash: bytes, ours: bytes, theirs: bytes, username: bytes) -> bytes:
    c, k = _hash(ours, theirs, username), nt_hash + bytes(5)
    return b"".join(_des(k[i:i + 7], c) for i in (0, 7, 14))


def check(nt_hash: bytes, ours: bytes, theirs: bytes, username: bytes, answer: bytes) -> str:
    """The text that proves to the phone that we know the password too, or nothing if the password was wrong."""
    if not hmac.compare_digest(response(nt_hash, ours, theirs, username), answer):
        return ""
    d = hashlib.sha1(MD4.new(nt_hash).digest() + answer + _MAGIC1).digest()
    return "S=" + hashlib.sha1(d + _hash(ours, theirs, username) + _MAGIC2).hexdigest().upper()
