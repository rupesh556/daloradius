"""Our own RADIUS server: Aruba asks it about every Wi-Fi login and sends it usage reports.

Runs on every RADIUS server, apart from the web panel. When it cannot decide (the database is down and
there is no copy), it stays silent, so Aruba asks the other server. It never lets anyone in by default.
"""
import asyncio
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..config import settings
from . import decide, packet as px, peap

logger = logging.getLogger("radius")
LOGIN_SECONDS, REPEAT_SECONDS, MOST_LOGINS, MOST_WAITING = 60, 30, 5000, 2000


@dataclass
class Open:
    login: peap.Login
    nas: str
    mac: str
    answer: list = field(default_factory=lambda: [decide.Answer("no username")])
    broken: bool = False  # the database could not be asked, so nothing more is said about this login
    started: float = field(default_factory=time.monotonic)
    lock: threading.Lock = field(default_factory=threading.Lock)


class Server:
    def __init__(self):
        s = settings()
        self.ctx = peap.context(s.radius_cert, s.radius_key)
        self.nas: dict[str, bytes] = {}
        self.logins: dict[bytes, Open] = {}
        self.seen: dict[tuple, tuple[float, bytes | None]] = {}  # replies kept for repeated requests
        self.lock = threading.Lock()
        self.warned = 0.0

    # ---- Housekeeping ----

    def refresh(self) -> None:
        s, new = settings(), decide.access_points()
        if s.radius_status_secret:
            new.setdefault(s.radius_status_from, s.radius_status_secret.encode())
        self.nas = new

    def tidy(self) -> None:
        now = time.monotonic()
        with self.lock:
            self.logins = {k: v for k, v in self.logins.items() if now - v.started < LOGIN_SECONDS}
            self.seen = {k: v for k, v in self.seen.items() if now - v[0] < REPEAT_SECONDS}

    # ---- One request ----

    def handle(self, data: bytes, ip: str, port: int, accounting: bool) -> bytes | None:
        """The reply to send, or None to stay silent."""
        secret = self.nas.get(ip)
        if secret is None:
            if time.monotonic() - self.warned > 60 or not self.warned:
                self.warned = time.monotonic()
                logger.warning("Request from %s, which is not in the access point list", ip)
                decide.unknown_access_point(ip)
            return None
        try:
            p = px.parse(data)
        except ValueError as e:
            logger.warning("Broken packet from %s: %s", ip, e)
            return None
        ok = px.accounting_signed(p, secret) if accounting else px.signed(p, secret)
        if p.code not in ((px.ACCOUNTING_REQUEST,) if accounting else (px.ACCESS_REQUEST, px.STATUS_SERVER)) or not ok:
            logger.warning("Request from %s is not signed with the shared secret", ip)
            return None
        key = (ip, port, accounting, p.ident, p.auth)
        with self.lock:
            if key in self.seen:  # Aruba repeated itself: same answer, or still working on it
                return self.seen[key][1]
            self.seen[key] = (time.monotonic(), None)
        out = None
        try:
            out = self._accounting(p, ip, secret) if accounting else self._access(p, ip, secret)
        finally:
            with self.lock:
                if out is None:
                    self.seen.pop(key, None)
                else:
                    self.seen[key] = (time.monotonic(), out)
        return out

    def _accounting(self, p: px.Packet, ip: str, secret: bytes) -> bytes:
        decide.account(px.accounting(p, ip))  # answered only after it is saved
        return px.reply(px.ACCOUNTING_RESPONSE, p, secret)

    def _access(self, p: px.Packet, ip: str, secret: bytes) -> bytes | None:
        if p.code == px.STATUS_SERVER:
            return px.reply(px.ACCESS_ACCEPT, p, secret)
        message, state, mac = b"".join(p.all(px.EAP_MESSAGE)), p.first(px.STATE), p.text(px.CALLING_STATION)
        if not message:  # a bare password without the Wi-Fi login
            return px.reply(px.ACCESS_REJECT, p, secret)
        if state:
            with self.lock:
                o = self.logins.get(state)
            if not o or (o.nas, o.mac) != (ip, mac):
                return px.reply(px.ACCESS_REJECT, p, secret)
        else:
            state, o = os.urandom(16), self._open(ip, mac)
            with self.lock:
                if len(self.logins) >= MOST_LOGINS:
                    self.logins.pop(next(iter(self.logins)))
                self.logins[state] = o
        with o.lock:
            if o.broken:
                return None
            try:
                r = o.login.step(message)
            except Exception:
                o.broken = True
                raise
            if r is None:
                return None
            if r.done is None:
                return px.reply(px.ACCESS_CHALLENGE, p, secret, px.attr(px.STATE, state) + px.eap(r.message))
            with self.lock:
                if self.logins.pop(state, None) is None:
                    return None
            a = o.answer[0]
            if not r.done or a.reason or decide.accept(a.username, mac, ip):
                fail = bytes([peap.FAILURE]) + r.message[1:]
                return px.reply(px.ACCESS_REJECT, p, secret, px.eap(fail))
        body = (px.eap(r.message) + px.attr(px.USER_NAME, a.username) + px.attr(px.SESSION_TIMEOUT, a.seconds)
                + px.attr(px.INTERIM_INTERVAL, settings().interim_seconds) + px.wifi_keys(r.msk, p, secret))
        return px.reply(px.ACCESS_ACCEPT, p, secret, body)

    def _open(self, ip: str, mac: str) -> Open:
        def look_up(username: str) -> peap.Account:
            o.answer[0] = a = decide.look_up(username, mac)
            return peap.Account(a.reason, a.nt_hash)
        o = Open(peap.Login(self.ctx, look_up, lambda name, why: decide.refuse(name, mac, ip, why)), ip, mac)
        return o


class _Port(asyncio.DatagramProtocol):
    def __init__(self, server: Server, pool: ThreadPoolExecutor, accounting: bool):
        self.server, self.pool, self.accounting, self.waiting = server, pool, accounting, 0

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if self.waiting < MOST_WAITING:
            self.waiting += 1
            asyncio.get_running_loop().create_task(self._go(data, addr))

    async def _go(self, data, addr):
        try:
            out = await asyncio.get_running_loop().run_in_executor(
                self.pool, self.server.handle, data, addr[0], addr[1], self.accounting)
            if out:
                self.transport.sendto(out, addr)
        except Exception as e:
            logger.error("No answer sent: %s", type(e).__name__, exc_info=not isinstance(e, decide.OperationalError))
        finally:
            self.waiting -= 1


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    s, loop, server = settings(), asyncio.get_running_loop(), Server()
    ports, pools, stop = [], [], threading.Event()

    async def refresh():
        try:
            await asyncio.to_thread(server.refresh)
        except Exception as e:
            logger.warning("Access point list not refreshed: %s", type(e).__name__)  # keep using the last one
    await refresh()  # before the ports open, or the first requests would look like strangers
    # Separate workers, so a rush of usage reports cannot hold up logins.
    try:
        for port, accounting in ((s.radius_auth_port, False), (s.radius_acct_port, True)):
            pools.append(ThreadPoolExecutor(12 if not accounting else 6))
            ports.append((await loop.create_datagram_endpoint(
                lambda pool=pools[-1], accounting=accounting: _Port(server, pool, accounting),
                local_addr=(s.radius_listen, port)))[0])
        threading.Thread(target=decide.replay_loop, args=(stop,), daemon=True).start()
        logger.info("Wi-Fi login is running")
        while True:
            server.tidy()
            await asyncio.sleep(5)
            await refresh()
    finally:  # free the ports, so that it can start again
        stop.set()
        for p in ports:
            p.close()
        for p in pools:
            p.shutdown(wait=False)
        await asyncio.sleep(0)


if __name__ == "__main__":
    asyncio.run(main())
