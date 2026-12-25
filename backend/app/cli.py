"""Server commands: python -m app.cli <command>"""
import argparse
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy import make_url, select, text
from sqlalchemy.orm import Session

from . import audit, backup
from .config import settings
from .db import engine
from .models import Nas, Staff
from .security import decrypt, hash_password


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


def radius_clients(a) -> None:
    """Prints the FreeRADIUS client list from the access points saved in the panel."""
    if secret := os.environ.get("RADIUS_STATUS_SECRET"):  # lets the panel check that this server answers
        print(f"client panel {{\n\tipaddr = {os.environ.get('RADIUS_STATUS_FROM') or '127.0.0.1'}\n"
              f"\tsecret = \"{secret}\"\n\tshortname = panel\n}}\n")
    with Session(engine()) as db:
        for n in db.scalars(select(Nas).order_by(Nas.id)):
            print(f"client nas-{n.id} {{\n\tipaddr = {n.ip}\n\tsecret = \"{decrypt(n.secret_enc, 'nas')}\"\n"
                  f"\tshortname = nas-{n.id}\n\trequire_message_authenticator = {a.message_authenticator}\n}}\n")


def restore(a) -> None:
    db = make_url(settings().database_url).database
    if a.into == db and input(f'This replaces everything in "{db}". Type the database name to go on: ') != db:
        sys.exit("Nothing was changed")
    if a.into == db:
        with engine().connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text("DROP SCHEMA public CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
    backup.restore(Path(a.file), a.into)
    print("Restored into", a.into)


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
    c = s.add_parser("radius-clients")
    c.add_argument("--message-authenticator", default="auto", choices=["yes", "no", "auto"])
    c.set_defaults(fn=radius_clients)
    c = s.add_parser("backup")
    c.set_defaults(fn=lambda a: sys.exit(0 if backup.run() else 1))
    c = s.add_parser("restore")
    c.add_argument("file")
    c.add_argument("--into", required=True, help="database to restore into")
    c.set_defaults(fn=restore)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
