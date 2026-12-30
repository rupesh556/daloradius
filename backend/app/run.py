"""The one service, wifi-manager. It starts every part of the software and keeps each one running.

The parts are separate processes on purpose: if one fails, only that one is started again, and Wi-Fi login
goes on while the panel is down.
"""
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

from .config import settings

logger = logging.getLogger("wifi-manager")
AGAIN, PATIENCE = 3, 10  # seconds before a failed part starts again, and given to a part to stop

PY = [sys.executable, "-m"]
PARTS = {
    "panel": [*PY, "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--workers", "2",
              "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"],
    "worker": [*PY, "app.worker"],
    "radius": [*PY, "app.radius.server"],
    "dns": [*PY, "app.sites"],
}


def chosen() -> dict[str, list[str]]:
    s = settings()
    names = [x.strip() for x in s.parts.split(",") if x.strip()] or list(PARTS)
    if not (s.dns_listen and s.dns_upstream):
        names = [x for x in names if x != "dns"]
    # Only DNS needs the right to open a port below 1024. The other parts give it up.
    drop = [shutil.which("setpriv"), "--inh-caps=-all", "--ambient-caps=-all"] if shutil.which("setpriv") else []
    return {x: PARTS[x] if x == "dns" else drop + PARTS[x] for x in names}


def _sweep(p: subprocess.Popen) -> None:
    """End what a stopped part left behind, or its helpers would keep the network port and it could not start again."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run(parts: dict[str, list[str]], stop: threading.Event) -> None:
    live: dict[str, subprocess.Popen] = {}
    due = dict.fromkeys(parts, 0.0)
    try:
        while not stop.is_set():
            for name, cmd in parts.items():
                p = live.get(name)
                if p and p.poll() is not None:
                    logger.error("The %s part stopped (code %s). Starting it again", name, p.returncode)
                    _sweep(p)
                    del live[name]
                    due[name] = time.monotonic() + AGAIN
                if name not in live and time.monotonic() >= due[name]:
                    live[name] = subprocess.Popen(cmd, start_new_session=True)  # its own group, for _sweep
            stop.wait(0.5)
    finally:
        for p in live.values():
            p.terminate()
        end = time.monotonic() + PATIENCE
        for p in live.values():
            try:
                p.wait(max(0.1, end - time.monotonic()))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            _sweep(p)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    stop, parts = threading.Event(), chosen()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    logger.info("Starting: %s", ", ".join(parts))
    run(parts, stop)


if __name__ == "__main__":
    main()
