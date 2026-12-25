"""Site control logic, kept apart from the network code so it can be tested on its own."""
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field

from ..catalog import OTHER, domains_of, is_blocked, site_of

# Turning these off makes browsers and iPhones use the office DNS instead of a private one.
PRIVATE_DNS = {"use-application-dns.net", "mask.icloud.com", "mask-h2.icloud.com", "dns.google", "cloudflare-dns.com",
               "one.one.one.one", "dns.quad9.net", "dns.nextdns.io", "doh.opendns.com", "dns.adguard-dns.com"}


@dataclass
class State:
    """Who is on which address, and what each person may not open."""
    users: dict[str, int] = field(default_factory=dict)  # client ip -> user id
    blocks: dict[int, set[str]] = field(default_factory=dict)  # user id -> blocked domains

    def load(self, users: dict[str, int], sites: list[tuple[int, str]]) -> None:
        b: dict[int, set[str]] = defaultdict(set)
        for uid, site in sites:
            b[uid].update(domains_of(site))
        self.users, self.blocks = users, dict(b)

    def refuse(self, ip: str, host: str) -> bool:
        if is_blocked(host, PRIVATE_DNS):
            return True
        uid = self.users.get(ip)
        return uid is not None and is_blocked(host, self.blocks.get(uid, set()))


class Names:
    """Remembers which name each client looked up, so a connection can be given a site."""

    def __init__(self, keep: int = 6 * 3600, limit: int = 200_000):
        self.keep, self.limit, self.d = keep, limit, {}

    def add(self, client: str, addr: str, host: str) -> None:
        if len(self.d) >= self.limit:
            cut = time.time() - self.keep
            self.d = {k: v for k, v in self.d.items() if v[1] > cut} if self.d else {}
            if len(self.d) >= self.limit:
                self.d.clear()
        self.d[client, addr] = (site_of(host), time.time())

    def site(self, client: str, addr: str) -> str:
        hit = self.d.get((client, addr))
        return hit[0] if hit and hit[1] > time.time() - self.keep else OTHER


_KV = re.compile(r"(\w+)=(\S+)")


def parse(line: str) -> tuple[tuple, str, str, int] | None:
    """One conntrack line as (key, client, server, total bytes)."""
    kv = _KV.findall(line)
    src = [v for k, v in kv if k == "src"]
    dst = [v for k, v in kv if k == "dst"]
    size = [int(v) for k, v in kv if k == "bytes"]
    ports = [v for k, v in kv if k in ("sport", "dport")]
    if not src or not dst or not size:
        return None
    ident = next((v for k, v in kv if k == "id"), "")
    return (src[0], dst[0], *ports[:2], ident), src[0], dst[0], sum(size)


class Meter:
    """Turns connection counters into bytes per user, site and minute."""

    def __init__(self, state: State, names: Names, active_bytes: int):
        self.state, self.names, self.active = state, names, active_bytes
        self.last: dict[tuple, int] = {}
        self.minute: dict[tuple[int, str], int] = defaultdict(int)
        self.primed = False

    def add(self, line: str, closed: bool = False) -> tuple | None:
        p = parse(line)
        if not p:
            return None
        key, client, server, total = p
        uid = self.state.users.get(client)
        old = self.last.get(key)
        if closed:
            self.last.pop(key, None)
        else:
            self.last[key] = total
        if old is None:
            # Connections older than this process have unknown history, so count only from now on.
            old = 0 if self.primed else total
        if uid is not None and total > old:
            self.minute[uid, self.names.site(client, server)] += total - old
        return key

    def snapshot(self, lines: list[str]) -> None:
        keys = {self.add(x) for x in lines}
        self.last = {k: v for k, v in self.last.items() if k in keys}
        self.primed = True

    def take(self) -> list[tuple[int, str, int, bool]]:
        """This minute's rows: user, site, bytes, and whether the minute counts as active."""
        rows = [(u, s, b, b >= self.active) for (u, s), b in self.minute.items()]
        self.minute = defaultdict(int)
        return rows
