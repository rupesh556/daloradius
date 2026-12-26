"""Site control service, in one of two modes (SITE_MODE).

gateway: on the Linux machine that office Wi-Fi traffic passes through.
dns: on the main server. Aruba sends it only the name lookups, and all other traffic goes its usual way,
so data on each site is unknown and time is counted from the minutes with a lookup.

It answers DNS for Wi-Fi clients, refuses sites blocked for that user, and reads the
kernel's connection counters. It never sees page contents, searches or messages.
"""
import asyncio
import ipaddress
import logging
import time
from datetime import datetime, timezone

from dnslib import DNSRecord, QTYPE, RCODE
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..catalog import DNS_ONLY, site_of
from ..config import settings
from ..db import engine
from ..models import ServiceStatus, SiteBlock, SiteUsage, WifiSession
from ..util import local_day, utcnow
from .core import Meter, Names, State

logger = logging.getLogger("gateway")
MAX_TTL = 60  # short, so a new block takes effect within about a minute


def refresh(state: State) -> None:
    with Session(engine()) as db:
        users = {ip: uid for ip, uid in db.execute(
            select(WifiSession.ip, WifiSession.user_id).where(
                WifiSession.ended_at.is_(None), WifiSession.ip != "", WifiSession.user_id.is_not(None))
            .order_by(WifiSession.updated_at))}
        state.load(users, [tuple(r) for r in db.execute(select(SiteBlock.user_id, SiteBlock.site))])


def store(rows: list[tuple[int, str, int, bool]], minute: datetime, ok: bool = True,
          detail: str = "Site names, time and blocking") -> None:
    day = local_day(minute)
    with Session(engine()) as db:
        for uid, site, n, active in rows:
            q = insert(SiteUsage).values(user_id=uid, day=day, site=site, bytes=n, active_minutes=int(active),
                                         last_minute=minute if active else None, last_seen_at=minute)
            up = {"bytes": SiteUsage.bytes + n, "last_seen_at": minute}
            if active:
                up |= {"active_minutes": SiteUsage.active_minutes + 1, "last_minute": minute}
            db.execute(q.on_conflict_do_update(index_elements=["user_id", "day", "site"], set_=up))
        s = db.get(ServiceStatus, "Site control") or ServiceStatus(name="Site control")
        s.status, s.checked_at = "healthy" if ok else "degraded", utcnow()
        s.detail = detail if ok else "Blocking works, but connection counters cannot be read"
        db.add(s)
        db.commit()


class Resolver:
    def __init__(self, state: State, names: Names, upstream: str, port: int = 53):
        self.state, self.names, self.up = state, names, (upstream, port)
        self.asked: set[tuple[int, str]] = set()  # user and site looked up since the last take()

    def take(self) -> list[tuple[int, str, int, bool]]:
        rows, self.asked = [(u, s, 0, True) for u, s in self.asked], set()
        return rows

    async def answer(self, data: bytes, client: str, tcp: bool = False) -> bytes | None:
        try:
            q = DNSRecord.parse(data)
            host = str(q.q.qname).rstrip(".")
        except Exception:
            return None
        if not ipaddress.ip_address(client).is_private:  # never a public DNS server
            return None
        if self.state.refuse(client, host):
            r = q.reply()
            r.header.rcode = RCODE.NXDOMAIN
            return r.pack()
        try:
            raw = await asyncio.wait_for(self._tcp(data) if tcp else self._udp(data), 4)
            r = DNSRecord.parse(raw)
        except Exception:
            r = q.reply()
            r.header.rcode = RCODE.SERVFAIL
            return r.pack()
        if r.rr and (uid := self.state.users.get(client)) is not None:
            self.asked.add((uid, site_of(host)))
        for rr in r.rr:
            rr.ttl = min(rr.ttl, MAX_TTL)
            if rr.rtype in (QTYPE.A, QTYPE.AAAA):
                self.names.add(client, str(rr.rdata), host)
        return r.pack()

    async def _udp(self, data: bytes) -> bytes:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()

        class P(asyncio.DatagramProtocol):
            def datagram_received(self, d, _):
                if d[:2] == data[:2] and not fut.done():
                    fut.set_result(d)

            def error_received(self, e):
                if not fut.done():
                    fut.set_exception(e)
        t, _ = await loop.create_datagram_endpoint(P, remote_addr=self.up)
        try:
            t.sendto(data)
            return await fut
        finally:
            t.close()

    async def _tcp(self, data: bytes) -> bytes:
        r, w = await asyncio.open_connection(*self.up)
        try:
            w.write(len(data).to_bytes(2, "big") + data)
            return await r.readexactly(int.from_bytes(await r.readexactly(2), "big"))
        finally:
            w.close()

    async def serve(self, host: str, port: int):
        me, loop, tasks = self, asyncio.get_running_loop(), set()

        class P(asyncio.DatagramProtocol):
            def connection_made(self, t):
                self.t = t

            def datagram_received(self, d, addr):
                async def go():
                    if (out := await me.answer(d, addr[0])) is not None:
                        self.t.sendto(out, addr)
                if len(tasks) < 2000:
                    k = loop.create_task(go())
                    tasks.add(k)
                    k.add_done_callback(tasks.discard)

        async def tcp(r, w):
            try:
                n = int.from_bytes(await asyncio.wait_for(r.readexactly(2), 5), "big")
                d = await asyncio.wait_for(r.readexactly(n), 5)
                if (out := await me.answer(d, w.get_extra_info("peername")[0], True)) is not None:
                    w.write(len(out).to_bytes(2, "big") + out)
                    await w.drain()
            except (asyncio.IncompleteReadError, TimeoutError, OSError):
                pass
            finally:
                w.close()
        t, _ = await loop.create_datagram_endpoint(P, local_addr=(host, port))
        return t, await asyncio.start_server(tcp, host, port)


async def _poll(meter: Meter, status: dict) -> None:
    while True:
        p = await asyncio.create_subprocess_exec("conntrack", "-L", "-o", "extended,id", stdout=-1, stderr=-1)
        out, err = await p.communicate()
        status["ok"] = p.returncode == 0
        if status["ok"]:
            meter.snapshot(out.decode(errors="replace").splitlines())
        else:
            logger.error("conntrack: %s", err.decode(errors="replace").strip()[:200])
        await asyncio.sleep(10)


async def _closed(meter: Meter) -> None:
    """Connections that end between two polls still report their final size here."""
    while True:
        p = await asyncio.create_subprocess_exec("conntrack", "-E", "-e", "DESTROY", "-o", "extended,id", stdout=-1,
                                                 stderr=-3)
        async for line in p.stdout:
            meter.add(line.decode(errors="replace"), closed=True)
        await asyncio.sleep(10)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    s = settings()
    state, names, status = State(), Names(), {"ok": False}
    meter = Meter(state, names, s.active_minute_bytes)
    await asyncio.to_thread(refresh, state)
    resolver, dns = Resolver(state, names, s.dns_upstream), s.site_mode == "dns"
    keep = await resolver.serve(s.dns_listen, s.dns_port)
    jobs = [] if dns else [asyncio.create_task(_poll(meter, status)), asyncio.create_task(_closed(meter))]
    take, text = (resolver.take, (True, DNS_ONLY)) if dns else (meter.take, None)
    logger.info("Site control is running")
    waiting: list = []
    next_minute = (int(time.time()) // 60 + 1) * 60
    while keep and (jobs or dns):
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(refresh, state)
        except Exception as e:
            logger.warning("User list not refreshed: %s", type(e).__name__)  # keep using the last one
        if time.time() >= next_minute:
            waiting.append((take(), datetime.fromtimestamp(next_minute - 60, timezone.utc)))
            next_minute = (int(time.time()) // 60 + 1) * 60
            waiting = waiting[-1440:]
            try:
                while waiting:
                    await asyncio.to_thread(store, *waiting[0], *(text or (status["ok"],)))
                    waiting.pop(0)
            except Exception as e:
                logger.warning("Usage not saved yet: %s", type(e).__name__)


if __name__ == "__main__":
    asyncio.run(main())
