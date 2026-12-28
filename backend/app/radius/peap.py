"""One phone's login: EAP, PEAP version 0 and MSCHAPv2, the username and password screen in Wi-Fi settings.

All encryption is done by OpenSSL. This file only carries its messages and follows the steps:
  outer name -> TLS tunnel -> real username -> password proof -> both sides confirm -> Wi-Fi keys
"""
import os
import struct
from collections.abc import Callable
from dataclasses import dataclass

from OpenSSL import SSL

from . import mschap

REQUEST, RESPONSE, SUCCESS, FAILURE = 1, 2, 3, 4
IDENTITY, NAK, PEAP, MSCHAPV2, RESULT = 1, 3, 25, 26, 33
START, MORE, LENGTH = 0x20, 0x40, 0x80
FRAGMENT, LARGEST = 1000, 16_000  # bytes in one message, and in one flight from a phone
NOT_TRUSTED = "Phone did not accept the certificate"


def context(cert: str, key: str) -> SSL.Context:
    c = SSL.Context(SSL.TLS_SERVER_METHOD)
    # TLS 1.2 only: version 1.3 changes the PEAP steps, and phones then use 1.2 by themselves.
    c.set_min_proto_version(SSL.TLS1_2_VERSION)
    c.set_max_proto_version(SSL.TLS1_2_VERSION)
    c.set_cipher_list(b"ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:ECDHE+AES:AES256-GCM-SHA384:AES128-GCM-SHA256:!aNULL:!MD5")
    # No resumed logins: they would skip the account and MAC checks.
    c.set_session_cache_mode(SSL.SESS_CACHE_OFF)
    c.set_options(SSL.OP_NO_TICKET | SSL.OP_NO_RENEGOTIATION | SSL.OP_CIPHER_SERVER_PREFERENCE | SSL.OP_NO_COMPRESSION)
    c.use_certificate_chain_file(cert)
    c.use_privatekey_file(key)
    c.check_privatekey()
    return c


@dataclass
class Account:
    """What the rules said about this username and MAC."""
    reason: str = ""  # why it is refused, or nothing
    nt_hash: bytes = b""


@dataclass
class Step:
    done: bool | None  # None while the login goes on
    message: bytes
    msk: bytes = b""


def plain_name(v: bytes) -> str:
    """Windows may put a computer or domain name first: OFFICE\\rahul.sharma"""
    return v.rpartition(b"\\")[2].decode(errors="replace").replace("\0", "").strip().lower()[:64]


class Login:
    def __init__(self, ctx: SSL.Context, look_up: Callable[[str], Account], refused: Callable[[str, str], None]):
        self.tls = SSL.Connection(ctx, None)
        self.tls.set_accept_state()
        self.look_up, self.refused = look_up, refused
        self.outer, self.username = "", ""
        self.account = Account()
        self.ident, self.stage = 0, "identity"
        self.incoming, self.outgoing = b"", b""
        self.challenge, self.good = b"", False

    # ---- Outer messages ----

    def step(self, m: bytes) -> Step | None:
        """Takes one EAP message from the phone. None means it should be ignored."""
        if len(m) < 5 or m[0] != RESPONSE:
            return None
        size = struct.unpack("!H", m[2:4])[0]
        if not 5 <= size <= len(m):
            return None
        kind, data = m[4], m[5:size]
        if self.stage == "identity":
            if kind != IDENTITY:
                return self._end(False)
            self.outer, self.stage, self.ident = plain_name(data), "tls", m[1]
            return self._ask(bytes([START]))
        if m[1] != self.ident:
            return None
        if kind != PEAP or not data:  # the phone wants another method, and there is none
            return self._end(False)
        return self._peap(data)

    def _ask(self, data: bytes) -> Step:
        self.ident = (self.ident + 1) % 256
        return Step(None, struct.pack("!BBHB", REQUEST, self.ident, 5 + len(data), PEAP) + data)

    def _end(self, ok: bool, msk: bytes = b"") -> Step:
        return Step(ok, struct.pack("!BBH", SUCCESS if ok else FAILURE, self.ident, 4), msk)

    def _peap(self, d: bytes) -> Step:
        flags, d = d[0], d[1:]
        if flags & LENGTH:
            if len(d) < 4 or int.from_bytes(d[:4], "big") > LARGEST:
                return self._end(False)
            d = d[4:]
        if self.outgoing:  # an empty message asks for our next part
            return self._send() if not d else self._end(False)
        self.incoming += d
        if len(self.incoming) > LARGEST:
            return self._end(False)
        if flags & MORE:
            return self._ask(b"\0")
        d, self.incoming = self.incoming, b""
        return self._tunnel(d)

    def _send(self, first: bool = False) -> Step:
        part, total = self.outgoing[:FRAGMENT], len(self.outgoing)
        self.outgoing = self.outgoing[FRAGMENT:]
        flags = MORE if self.outgoing else 0
        if first and self.outgoing:
            return self._ask(bytes([flags | LENGTH]) + struct.pack("!I", total) + part)
        return self._ask(bytes([flags]) + part)

    def _flush(self) -> Step:
        while True:
            try:
                self.outgoing += self.tls.bio_read(65536)
            except SSL.WantReadError:
                return self._send(first=True)

    # ---- TLS tunnel ----

    def _tunnel(self, d: bytes) -> Step:
        if self.stage == "tls":
            try:
                if d:
                    self.tls.bio_write(d)
                self.tls.do_handshake()
                self.stage = "tunnel"
            except SSL.WantReadError:
                pass
            except SSL.Error as e:
                return self._tls_failed(e)
            return self._flush()
        if self.stage == "tunnel" and not d:
            self.stage = "name"
            return self._say(bytes([IDENTITY]))
        inner = b""
        try:
            if d:
                self.tls.bio_write(d)
            while True:
                inner += self.tls.recv(65536)
        except SSL.WantReadError:
            pass
        except SSL.Error as e:
            return self._tls_failed(e)
        return self._inside(inner) if inner else self._end(False)

    def _tls_failed(self, e: SSL.Error) -> Step:
        words = str(e).lower()
        if any(w in words for w in ("unknown ca", "bad certificate", "certificate unknown", "certificate expired")):
            self.refused(self.username or self.outer, NOT_TRUSTED)
        return self._end(False)

    def _say(self, inner: bytes) -> Step:
        self.tls.sendall(inner)
        return self._flush()

    # ---- Inside the tunnel ----

    def _inside(self, d: bytes) -> Step:
        # Version 0 leaves out the inner header, except for the result message. Some phones send it anyway.
        if len(d) >= 5 and d[0] == RESPONSE and int.from_bytes(d[2:4], "big") == len(d):
            d = d[4:]
        kind, d = d[0], d[1:]
        if self.stage == "name" and kind == IDENTITY:
            return self._name(d)
        if self.stage == "password" and kind == MSCHAPV2:
            return self._password(d)
        if self.stage == "told" and kind == MSCHAPV2 and d[:1] == (b"\x03" if self.good else b"\x04"):
            self.stage = "result"
            return self._say(struct.pack("!BBHBHHH", REQUEST, self.ident + 1 & 255, 11, RESULT, 0x8003, 2,
                                         1 if self.good else 2))
        if self.stage == "result" and kind == RESULT:
            if self.good and d[:6] == struct.pack("!HHH", 0x8003, 2, 1):
                return self._end(True, self.tls.export_keying_material(b"client EAP encryption", 64))
        return self._end(False)

    def _name(self, d: bytes) -> Step:
        self.username = plain_name(d)
        self.account = self.look_up(self.username)
        self.stage, self.challenge = "password", os.urandom(16)
        # The same question whether or not the account exists, so names cannot be guessed.
        body = bytes([16]) + self.challenge + b"wifi"
        return self._say(struct.pack("!BBBH", MSCHAPV2, 1, self.ident, 4 + len(body)) + body)

    def _password(self, d: bytes) -> Step:
        if len(d) < 54 or d[0] != 2 or d[4] != 49:
            return self._end(False)
        ms_id, theirs, answer, name = d[1], d[5:21], d[29:53], d[54:int.from_bytes(d[2:4], "big")]
        proof = ""
        if plain_name(name) == self.username:
            proof = mschap.check(self.account.nt_hash or os.urandom(16), self.challenge, theirs,
                                 name.rpartition(b"\\")[2], answer)
        self.stage, self.good = "told", bool(proof) and not self.account.reason
        if self.good:
            text = f"{proof} M=OK"
        else:
            self.refused(self.username, self.account.reason)
            text = f"E=691 R=0 C={os.urandom(16).hex().upper()} V=3 M=Login refused"
        return self._say(struct.pack("!BBBH", MSCHAPV2, 3 if self.good else 4, ms_id, 4 + len(text)) + text.encode())
