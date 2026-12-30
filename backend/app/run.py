"""Wi-Fi Manager: one application, one process. The panel, Wi-Fi login (RADIUS), site blocking (DNS) and the
background work all run in here and share the same database connections.

Each has its own thread. If one fails with an error, it starts again by itself and the others go on.
"""
import asyncio
import logging
import os
import signal
import threading
from collections.abc import Callable

import uvicorn

from . import sites, worker
from .config import settings
from .radius import server as radius

logger = logging.getLogger("wifi-manager")
AGAIN, PATIENCE = 3, 10  # seconds before a failed part starts again, and given to open panel requests at the end


class Panel:
    """The web panel. Apache2 passes requests to it, so it listens on this machine only."""
    server: uvicorn.Server | None = None

    def __call__(self) -> None:
        self.server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=8000, proxy_headers=True,
                                                    forwarded_allow_ips="127.0.0.1"))
        self.server.run()

    def stop(self) -> None:
        if self.server:
            self.server.should_exit = True


panel = Panel()
PARTS: dict[str, Callable[[], object]] = {
    "panel": panel, "worker": worker.main, "radius": lambda: asyncio.run(radius.main()),
    "dns": lambda: asyncio.run(sites.main())}


def chosen() -> dict[str, Callable[[], object]]:
    s = settings()
    names = [x.strip() for x in s.parts.split(",") if x.strip()] or list(PARTS)
    if not (s.dns_listen and s.dns_upstream):
        names = [x for x in names if x != "dns"]
    return {x: PARTS[x] for x in names}


def keep(name: str, part: Callable[[], object], stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            part()
            why = "it ended"
        except (Exception, SystemExit) as e:  # uvicorn ends with SystemExit if its port is taken
            why = f"{type(e).__name__}: {e}"
        if not stop.is_set():
            logger.error("The %s part stopped (%s). Starting it again", name, why)
            stop.wait(AGAIN)


def start(parts: dict[str, Callable[[], object]], stop: threading.Event) -> dict[str, threading.Thread]:
    threads = {n: threading.Thread(target=keep, args=(n, p, stop), name=n, daemon=True) for n, p in parts.items()}
    for t in threads.values():
        t.start()
    return threads


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("fontTools").setLevel(logging.WARNING)  # it reports every step of every PDF
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    threads = start(chosen(), stop)
    logger.info("Wi-Fi Manager is running")
    stop.wait()
    panel.stop()
    if "panel" in threads:
        threads["panel"].join(PATIENCE)
    logger.info("Wi-Fi Manager stopped")
    logging.shutdown()
    os._exit(0)  # nothing else needs saving: Aruba sends a report again until it is confirmed


if __name__ == "__main__":
    main()
