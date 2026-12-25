"""Ask an access point to drop one Wi-Fi session (RADIUS Disconnect-Request, RFC 5176).

Success is reported only when the access point answers with a valid Disconnect-ACK.
"""
import hashlib
import hmac
import os
import socket
import struct
from dataclasses import dataclass

DISCONNECT_REQUEST, DISCONNECT_ACK, DISCONNECT_NAK = 40, 41, 42
_ERRORS = {401: "unsupported attribute", 402: "missing attribute", 403: "wrong server identity",
           404: "invalid request", 406: "unsupported extension", 501: "not allowed by the access point",
           503: "session not found", 504: "session cannot be removed", 506: "access point is out of resources"}


@dataclass
class Result:
    ok: bool
    message: str
    gone: bool = False  # the access point says it has no such session


def _attr(kind: int, value: bytes) -> bytes:
    return struct.pack("!BB", kind, len(value) + 2) + value


def build(secret: bytes, username: str, mac: str, acct_id: str, ident: int) -> bytes:
    attrs = (_attr(1, username.encode()[:253]) + _attr(31, mac.replace(":", "").lower().encode())
             + _attr(44, acct_id.encode()[:253]))
    head = struct.pack("!BBH", DISCONNECT_REQUEST, ident, 20 + len(attrs))
    return head + hashlib.md5(head + bytes(16) + attrs + secret).digest() + attrs


def disconnect(ip: str, port: int, secret: str, username: str, mac: str, acct_id: str,
               timeout: float = 2.0, tries: int = 3) -> Result:
    key, ident = secret.encode(), os.urandom(1)[0]
    packet = build(key, username, mac, acct_id, ident)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        try:
            s.connect((ip, port))
        except OSError as e:
            return Result(False, f"Cannot reach the access point: {e.strerror}")
        for _ in range(tries):
            try:
                s.send(packet)
                data = s.recv(4096)
            except TimeoutError:
                continue
            except OSError as e:
                return Result(False, f"Access point refused the request: {e.strerror}")
            if len(data) < 20 or data[1] != ident:
                continue
            size = struct.unpack("!H", data[2:4])[0]
            data = data[:size]
            want = hashlib.md5(data[:4] + packet[4:20] + data[20:] + key).digest()
            if not hmac.compare_digest(want, data[4:20]):
                return Result(False, "The reply was not signed with our shared secret")
            if data[0] == DISCONNECT_ACK:
                return Result(True, "Disconnected")
            code, i = 0, 20
            while i + 2 <= len(data) and data[i + 1] >= 2:
                if data[i] == 101 and data[i + 1] == 6:
                    code = struct.unpack("!I", data[i + 2:i + 6])[0]
                i += data[i + 1]
            return Result(False, "Access point said no: " + _ERRORS.get(code, "no reason given"), code == 503)
    return Result(False, "The access point did not answer")
