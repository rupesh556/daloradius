"""RADIUS packets: reading, checking signatures and building replies (RFC 2865, 2866, 2869, 2548)."""
import hashlib
import hmac
import os
import socket
import struct
from dataclasses import dataclass

ACCESS_REQUEST, ACCESS_ACCEPT, ACCESS_REJECT, ACCESS_CHALLENGE = 1, 2, 3, 11
ACCOUNTING_REQUEST, ACCOUNTING_RESPONSE, STATUS_SERVER = 4, 5, 12
USER_NAME, STATE, VENDOR, SESSION_TIMEOUT, CALLING_STATION, PROXY_STATE = 1, 24, 26, 27, 31, 33
EAP_MESSAGE, MESSAGE_AUTHENTICATOR, INTERIM_INTERVAL = 79, 80, 85
MICROSOFT, ARUBA = 311, 14823

_TEXT = {1: "User-Name", 31: "Calling-Station-Id", 44: "Acct-Session-Id"}
_IP = {4: "NAS-IP-Address", 8: "Framed-IP-Address"}
_INT = {42: "Acct-Input-Octets", 43: "Acct-Output-Octets", 46: "Acct-Session-Time", 52: "Acct-Input-Gigawords",
        53: "Acct-Output-Gigawords"}
_ARUBA = {5: "Aruba-Essid-Name", 6: "Aruba-Location-Id", 10: "Aruba-AP-Group"}
_STATUS = {1: "Start", 2: "Stop", 3: "Interim-Update", 7: "Accounting-On", 8: "Accounting-Off"}
_CAUSE = {1: "User-Request", 2: "Lost-Carrier", 3: "Lost-Service", 4: "Idle-Timeout", 5: "Session-Timeout",
          6: "Admin-Reset", 7: "Admin-Reboot", 9: "NAS-Error", 10: "NAS-Request", 11: "NAS-Reboot",
          15: "Service-Unavailable", 19: "Supplicant-Restart", 20: "Reauthentication-Failure"}


@dataclass
class Packet:
    code: int
    ident: int
    auth: bytes
    attrs: list[tuple[int, bytes]]
    raw: bytes

    def all(self, kind: int) -> list[bytes]:
        return [v for k, v in self.attrs if k == kind]

    def first(self, kind: int) -> bytes:
        return next(iter(self.all(kind)), b"")

    def text(self, kind: int) -> str:
        return _clean(self.first(kind))


def _clean(v: bytes) -> str:
    return v.decode(errors="replace").replace("\0", "")


def parse(data: bytes) -> Packet:
    """Raises ValueError for anything that is not a complete, well-formed packet."""
    if len(data) < 20:
        raise ValueError("too short")
    code, ident, size = struct.unpack("!BBH", data[:4])
    if not 20 <= size <= min(len(data), 4096):
        raise ValueError("wrong length")
    data, attrs, i = data[:size], [], 20
    while i < size:
        if i + 2 > size or data[i + 1] < 2 or i + data[i + 1] > size:
            raise ValueError("broken attribute")
        attrs.append((data[i], data[i + 2:i + data[i + 1]]))
        i += data[i + 1]
    return Packet(code, ident, data[4:20], attrs, data)


def signed(p: Packet, secret: bytes) -> bool:
    """The Message-Authenticator must be there exactly once and be right."""
    got = p.all(MESSAGE_AUTHENTICATOR)
    if len(got) != 1 or len(got[0]) != 16:
        return False
    body, i = bytearray(p.raw), 20
    while body[i] != MESSAGE_AUTHENTICATOR:
        i += body[i + 1]
    body[i + 2:i + 18] = bytes(16)
    return hmac.compare_digest(hmac.new(secret, body, "md5").digest(), got[0])


def accounting_signed(p: Packet, secret: bytes) -> bool:
    want = hashlib.md5(p.raw[:4] + bytes(16) + p.raw[20:] + secret).digest()
    return hmac.compare_digest(want, p.auth)


def attr(kind: int, value: bytes | str | int) -> bytes:
    v = value.encode() if isinstance(value, str) else struct.pack("!I", value) if isinstance(value, int) else value
    if len(v) > 253:
        raise ValueError("attribute too long")
    return bytes([kind, len(v) + 2]) + v


def vendor(who: int, kind: int, value: bytes | str) -> bytes:
    v = value.encode() if isinstance(value, str) else value
    return attr(VENDOR, struct.pack("!IBB", who, kind, len(v) + 2) + v)


def eap(message: bytes) -> bytes:
    return b"".join(attr(EAP_MESSAGE, message[i:i + 253]) for i in range(0, len(message), 253))


def reply(code: int, to: Packet, secret: bytes, body: bytes = b"") -> bytes:
    """Message-Authenticator comes first, which is what protects against forged replies (BlastRADIUS)."""
    body += b"".join(attr(PROXY_STATE, v) for v in to.all(PROXY_STATE))
    if code != ACCOUNTING_RESPONSE:
        blank = attr(MESSAGE_AUTHENTICATOR, bytes(16)) + body
        head = struct.pack("!BBH", code, to.ident, 20 + len(blank))
        body = attr(MESSAGE_AUTHENTICATOR, hmac.new(secret, head + to.auth + blank, "md5").digest()) + body
    head = struct.pack("!BBH", code, to.ident, 20 + len(body))
    return head + hashlib.md5(head + to.auth + body + secret).digest() + body


def wifi_keys(msk: bytes, to: Packet, secret: bytes) -> bytes:
    """The keys that encrypt this phone's Wi-Fi, hidden with the shared secret (RFC 2548)."""
    salt, out = bytearray(os.urandom(2)), b""
    salt[0] |= 0x80
    for kind, key in ((17, msk[:32]), (16, msk[32:64])):  # MS-MPPE-Recv-Key, MS-MPPE-Send-Key
        salt[1] ^= 1
        plain = bytes([len(key)]) + key
        plain += bytes(-len(plain) % 16)
        last, hidden = to.auth + bytes(salt), b""
        for i in range(0, len(plain), 16):
            last = bytes(a ^ b for a, b in zip(plain[i:i + 16], hashlib.md5(secret + last).digest()))
            hidden += last
        out += vendor(MICROSOFT, kind, bytes(salt) + hidden)
    return out


def accounting(p: Packet, source: str) -> dict:
    """Only the parts of a usage report that we keep."""
    out: dict = {"Packet-Src-IP-Address": source}
    for k, v in p.attrs:
        if k in _TEXT:
            out[_TEXT[k]] = _clean(v)
        elif k in _IP and len(v) == 4:
            out[_IP[k]] = socket.inet_ntoa(v)
        elif len(v) == 4 and (k in _INT or k in (40, 49)):
            n = int.from_bytes(v, "big")
            if k in _INT:
                out[_INT[k]] = n
            elif k == 40:
                out["Acct-Status-Type"] = _STATUS.get(n, str(n))
            else:
                out["Acct-Terminate-Cause"] = _CAUSE.get(n, f"Code {n}")
        elif k == VENDOR and len(v) > 6 and int.from_bytes(v[:4], "big") == ARUBA:
            i = 4
            while i + 2 <= len(v) and v[i + 1] >= 2:
                if v[i] in _ARUBA:
                    out[_ARUBA[v[i]]] = _clean(v[i + 2:i + v[i + 1]])
                i += v[i + 1]
    return out
