"""Site blocking: which names each app uses, and the DNS server that refuses them for one user.

Aruba sends only the question "what is the address of this site?" here. No page, video or message passes
through, and the names people look up are never saved.
"""
import asyncio
import ipaddress
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import engine
from .models import ServiceStatus, SiteBlock, WifiSession
from .util import utcnow

logger = logging.getLogger("dns")
SERVICE = "Site blocking"
MAX_TTL = 60  # short, so a new block takes effect within about a minute

# Domains shared by several apps (fbcdn.net, for example) are left out: blocking Facebook must not break Instagram.
APPS: dict[str, tuple[str, list[str]]] = {
    "youtube.com": ("YouTube", ["youtube.com", "googlevideo.com", "ytimg.com", "youtu.be", "youtubei.googleapis.com",
                                "youtube.googleapis.com", "youtube-nocookie.com", "youtubekids.com"]),
    "facebook.com": ("Facebook", ["facebook.com", "fb.com", "fb.watch", "messenger.com"]),
    "instagram.com": ("Instagram", ["instagram.com", "cdninstagram.com"]),
    "whatsapp.com": ("WhatsApp", ["whatsapp.com", "whatsapp.net", "wa.me"]),
    "snapchat.com": ("Snapchat", ["snapchat.com", "snap.com", "sc-cdn.net", "snapkit.com"]),
    "x.com": ("X (Twitter)", ["x.com", "twitter.com", "twimg.com", "t.co"]),
    "telegram.org": ("Telegram", ["telegram.org", "t.me", "telegram.me"]),
    "netflix.com": ("Netflix", ["netflix.com", "nflxvideo.net", "nflximg.net", "nflxext.com", "nflxso.net"]),
}
# Refused for everyone on this Wi-Fi, so that browsers and iPhones ask us and not a private DNS.
PRIVATE_DNS = {"use-application-dns.net", "mask.icloud.com", "mask-h2.icloud.com", "dns.google", "cloudflare-dns.com",
               "one.one.one.one", "dns.quad9.net", "dns.nextdns.io", "doh.opendns.com", "dns.adguard-dns.com"}
_SECOND = {"co", "com", "net", "org", "gov", "ac", "edu", "nic", "res"}


def clean(v: str) -> str:
    """A typed site or link as a plain domain. Raises ValueError."""
    h = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v.strip().lower()).split("/")[0].split(":")[0].strip(".").removeprefix("www.").removeprefix("m.")
    try:
        h = h.encode("idna").decode()
    except UnicodeError:
        h = ""
    p = h.split(".")
    if not re.fullmatch(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]", h) or len(h) > 253:
        raise ValueError("Enter a site such as example.com")
    if len(p) == 2 and len(p[1]) == 2 and p[0] in _SECOND:  # co.in would block every company site in India
        raise ValueError(f"{h} is not one site. Enter the full name, such as example.{h}")
    return next((k for k, (_, ds) in APPS.items() if h in ds), h)


def name_of(site: str) -> str:
    return APPS[site][0] if site in APPS else site


def covers(domains: set[str], host: str) -> bool:
    """True if `host` is one of these domains or below one of them."""
    p = host.split(".")
    return any(".".join(p[i:]) in domains for i in range(len(p)))


# ---- DNS packets ----

def _skip_name(d: bytes, i: int) -> int:
    while True:
        n = d[i]
        if n >= 0xC0:
            return i + 2
        i += 1 + n
        if not n:
            return i


def question(d: bytes) -> tuple[str, int]:
    """The name asked for, and where the question ends. Raises ValueError if this is not a plain question."""
    try:
        if d[2] & 0xF8 or d[4:6] != b"\0\1":  # an answer, another kind of request, or not one question
            raise ValueError
        i, parts = 12, []
        while n := d[i]:
            if n > 63:
                raise ValueError
            parts.append(d[i + 1:i + 1 + n].decode("ascii", "replace").lower())
            i += 1 + n
        if len(d) < i + 5:
            raise ValueError
        return ".".join(parts), i + 5
    except IndexError:
        raise ValueError from None


def refusal(d: bytes, end: int, code: int) -> bytes:
    """The question sent back with an error: 3 is "no such name", 2 is "cannot answer now"."""
    return d[:2] + bytes([0x80 | d[2] & 1, 0x80 | code]) + b"\0\1" + bytes(6) + d[12:end]


def short_lived(d: bytes) -> bytes:
    """The same answer, which the phone may keep for MAX_TTL seconds at most."""
    out = bytearray(d)
    try:
        i, n = 12, sum(int.from_bytes(d[k:k + 2], "big") for k in (6, 8, 10))
        for _ in range(int.from_bytes(d[4:6], "big")):
            i = _skip_name(d, i) + 4
        for _ in range(n):
            i = _skip_name(d, i)
            if d[i:i + 2] != b"\0\x29":  # an OPT record keeps other things in this place
                out[i + 4:i + 8] = min(MAX_TTL, int.from_bytes(d[i + 4:i + 8], "big")).to_bytes(4, "big")
            i += 10 + int.from_bytes(d[i + 8:i + 10], "big")
        return bytes(out) if len(out) == len(d) and i <= len(d) else d
    except IndexError:
        return d


def blocked(db: Session, uid: int) -> list[str]:
    return list(db.scalars(select(SiteBlock.site).where(SiteBlock.user_id == uid).order_by(SiteBlock.site)))


# ---- Who is asking ----

@dataclass
class State:
    users: dict[str, int] = field(default_factory=dict)  # phone's address -> user id
    blocks: dict[int, set[str]] = field(default_factory=dict)  # user id -> blocked domains
    asked: list[Counter] = field(default_factory=lambda: [Counter()])  # lookups by address, newest minute last

    def refresh(self) -> None:
        with Session(engine()) as db:
            rows = db.execute(select(WifiSession.user_id, WifiSession.mac, WifiSession.ip).where(
                WifiSession.ended_at.is_(None), WifiSession.user_id.is_not(None)).order_by(WifiSession.updated_at)).all()
            users = {ip: uid for uid, _, ip in rows if ip}
            # Aruba tells a new connection's address only later. Until then, use the one this phone had last time.
            if new := {mac: uid for uid, mac, ip in rows if not ip}:
                for mac, ip in db.execute(select(WifiSession.mac, WifiSession.ip).where(
                        WifiSession.mac.in_(new), WifiSession.ip != "").distinct(WifiSession.mac)
                        .order_by(WifiSession.mac, WifiSession.updated_at.desc())):
                    users.setdefault(ip, new[mac])
            blocks: dict[int, set[str]] = {}
            for uid, site in db.execute(select(SiteBlock.user_id, SiteBlock.site)):
                blocks.setdefault(uid, set()).update(APPS[site][1] if site in APPS else [site])
        self.users, self.blocks = users, blocks

    def refuses(self, ip: str, host: str) -> bool:
        return covers(PRIVATE_DNS, host) or covers(self.blocks.get(self.users.get(ip, 0), set()), host)

    def report(self) -> tuple[str, str]:
        """For System health: do lookups arrive, and from people we know? This is what shows a wrong Aruba rule."""
        n = sum(self.asked, Counter())
        known = sum(c for ip, c in n.items() if ip in self.users)
        others = [ip for ip, _ in n.most_common() if ip not in self.users]
        if not n:
            return "healthy", "Ready. No lookups from the Wi-Fi in the last 5 minutes"
        text = f"Lookups in 5 minutes: {known} from connected users"
        if others:
            text += f", {n.total() - known} from unknown addresses ({', '.join(others[:3])})"
        return ("healthy" if known else "degraded"), text


def save_report(state: State) -> None:
    status, detail = state.report()
    with Session(engine()) as db:
        db.merge(ServiceStatus(name=SERVICE, status=status, detail=detail, checked_at=utcnow()))
        db.commit()


# ---- The server ----

class Server:
    def __init__(self, state: State, upstream: list[tuple[str, int]]):
        self.state, self.upstream = state, upstream

    async def answer(self, d: bytes, client: str, tcp: bool = False) -> bytes | None:
        try:
            host, end = question(d)
        except ValueError:
            return None
        if not ipaddress.ip_address(client).is_private:  # never a public DNS server
            return None
        if len(self.state.asked[-1]) < 10_000:
            self.state.asked[-1][client] += 1
        if self.state.refuses(client, host):
            return refusal(d, end, 3)
        for up in self.upstream:
            try:
                return short_lived(await asyncio.wait_for((self._tcp if tcp else self._udp)(d, up), 2))
            except (OSError, TimeoutError, asyncio.IncompleteReadError):
                continue
        return refusal(d, end, 2)

    async def _udp(self, d: bytes, up: tuple[str, int]) -> bytes:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()

        class P(asyncio.DatagramProtocol):
            def datagram_received(self, r, _):
                if r[:2] == d[:2] and not fut.done():
                    fut.set_result(r)

            def error_received(self, e):
                if not fut.done():
                    fut.set_exception(e)
        t, _ = await loop.create_datagram_endpoint(P, remote_addr=up)
        try:
            t.sendto(d)
            return await fut
        finally:
            t.close()

    async def _tcp(self, d: bytes, up: tuple[str, int]) -> bytes:
        r, w = await asyncio.open_connection(*up)
        try:
            w.write(len(d).to_bytes(2, "big") + d)
            return await r.readexactly(int.from_bytes(await r.readexactly(2), "big"))
        finally:
            w.close()

    async def serve(self, host: str, port: int):
        me, loop, tasks, open_tcp = self, asyncio.get_running_loop(), set(), 0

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
            nonlocal open_tcp
            open_tcp += 1
            try:
                if open_tcp > 500:
                    return
                n = int.from_bytes(await asyncio.wait_for(r.readexactly(2), 5), "big")
                d = await asyncio.wait_for(r.readexactly(n), 5)
                if (out := await me.answer(d, w.get_extra_info("peername")[0], True)) is not None:
                    w.write(len(out).to_bytes(2, "big") + out)
                    await asyncio.wait_for(w.drain(), 5)
            except (asyncio.IncompleteReadError, TimeoutError, OSError):
                pass
            finally:
                open_tcp -= 1
                w.close()
        t, _ = await loop.create_datagram_endpoint(P, local_addr=(host, port))
        try:
            return t, await asyncio.start_server(tcp, host, port)
        except OSError:
            t.close()
            await asyncio.sleep(0)
            raise


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    s, state = settings(), State()
    server = Server(state, [(ip.strip(), 53) for ip in s.dns_upstream.split(",") if ip.strip()])
    if not s.dns_listen or not server.upstream:
        raise SystemExit("DNS_LISTEN and DNS_UPSTREAM are not set")
    try:
        await asyncio.to_thread(state.refresh)  # before the port opens, or a blocked site would open for a moment
    except Exception as e:
        logger.warning("Starting without the block list: %s", type(e).__name__)  # no DNS at all would be worse
    keep, due = await server.serve(s.dns_listen, s.dns_port), 0.0
    logger.info("Site blocking is running")
    while keep:
        try:
            await asyncio.to_thread(state.refresh)
            if time.monotonic() >= due:
                due = time.monotonic() + 60
                await asyncio.to_thread(save_report, state)
                state.asked = [*state.asked[-4:], Counter()]
        except Exception as e:
            logger.warning("Block list not refreshed: %s", type(e).__name__)  # keep using the last one
        await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
