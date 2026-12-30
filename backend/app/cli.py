"""Server commands: python -m app.cli <command>"""
import argparse
import getpass
import sys
import time
import urllib.request

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import settings
from .db import engine
from .models import Staff
from .security import hash_password
from .worker import radius_ping, radius_servers


def create_admin(a) -> None:
    pw = getpass.getpass("New panel password (12 or more characters): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    if len(pw) < 12:
        sys.exit("The password needs 12 or more characters")
    if sys.stdin.isatty() and getpass.getpass("Type it again: ") != pw:
        sys.exit("The two passwords are different")
    with Session(engine()) as db:
        if db.scalar(select(Staff).where(Staff.username == a.username.lower())):
            sys.exit("This username exists")
        db.add(Staff(username=a.username.lower(), full_name=a.name, role="admin", password_hash=hash_password(pw),
                     must_change=False))
        audit.log(db, "server", "", "Added panel account", a.username.lower(), detail={"role": "admin"})
        db.commit()
    print("Admin added. Sign in to the panel to set up 2FA.")


def reset_2fa(a) -> None:
    with Session(engine()) as db:
        s = db.scalar(select(Staff).where(Staff.username == a.username.lower()))
        if not s:
            sys.exit("Account not found")
        s.totp_on, s.totp_enc, s.recovery, s.totp_last_step = False, None, [], 0
        audit.log(db, "server", "", "Reset 2FA", s.username)
        db.commit()
    print("2FA is off for this account. It must be set up again at the next sign-in.")


def _panel_ok() -> bool:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:8000/health/ready", timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


def check(a) -> None:
    """Does the application that was just started answer: the panel with its database, and Wi-Fi login?"""
    parts = [x.strip() for x in settings().parts.split(",") if x.strip()] or ["panel", "radius"]
    tests = {"The panel": _panel_ok} if "panel" in parts else {}
    here = [s for s in radius_servers() if s[1] == "127.0.0.1"]
    if "radius" in parts and here:
        tests["Wi-Fi login"] = lambda: radius_ping(*here[0][1:])
    end = time.monotonic() + a.wait
    while bad := [n for n, ok in tests.items() if not ok()]:
        if time.monotonic() > end:
            sys.exit(f"{' and '.join(bad)} did not answer in {a.wait} seconds. See: journalctl -u wifi-manager -n 50")
        time.sleep(1)
    print("Checked: " + " and ".join(tests) + " answer.")


def main() -> None:
    p = argparse.ArgumentParser(prog="app.cli")
    s = p.add_subparsers(required=True)
    c = s.add_parser("create-admin")
    c.add_argument("username")
    c.add_argument("--name", required=True)
    c.set_defaults(fn=create_admin)
    c = s.add_parser("reset-2fa")
    c.add_argument("username")
    c.set_defaults(fn=reset_2fa)
    c = s.add_parser("check")
    c.add_argument("--wait", type=int, default=40)
    c.set_defaults(fn=check)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
