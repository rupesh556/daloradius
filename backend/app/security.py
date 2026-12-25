import base64
import hashlib
import hmac
import secrets
import threading
import time

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from Crypto.Cipher import AES
from Crypto.Hash import MD4

from .config import settings

_ph = PasswordHasher()
_DUMMY = _ph.hash("not-a-real-password")
_slots = threading.BoundedSemaphore(4)  # each check uses 64 MB, so a flood of sign-ins must not fill the memory
CODE_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"


def hash_password(p: str) -> str:
    return _ph.hash(p)


def check_password(stored: str | None, p: str) -> bool:
    """Takes the same time whether or not the account exists."""
    try:
        with _slots:
            return _ph.verify(stored or _DUMMY, p) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def _key() -> bytes:
    return base64.b64decode(settings().data_key)


def encrypt(value: str, purpose: str) -> bytes:
    c = AES.new(_key(), AES.MODE_GCM, nonce=secrets.token_bytes(12))
    c.update(purpose.encode())
    data, tag = c.encrypt_and_digest(value.encode())
    return c.nonce + tag + data


def decrypt(blob: bytes, purpose: str) -> str:
    c = AES.new(_key(), AES.MODE_GCM, nonce=blob[:12])
    c.update(purpose.encode())
    return c.decrypt_and_verify(blob[28:], blob[12:28]).decode()


def nt_hash(password: str) -> str:
    """The form MSCHAPv2 needs. As good as the password itself, so it never leaves this server."""
    return MD4.new(password.encode("utf-16-le")).hexdigest()


def token_hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def random_code(n: int) -> str:
    return "".join(secrets.choice(CODE_CHARS) for _ in range(n))


def check_totp(secret: str, code: str, last_step: int) -> int | None:
    """Returns the time step used, or None. A code works once only."""
    code = code.replace(" ", "")
    now = int(time.time()) // 30
    totp = pyotp.TOTP(secret)
    for step in (now - 1, now, now + 1):
        if step > last_step and hmac.compare_digest(totp.at(step * 30).encode(), code.encode()):
            return step
    return None
