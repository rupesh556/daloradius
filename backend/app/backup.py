"""Encrypted database backups. A backup counts only after it has been restored into a scratch database."""
import os
import secrets
import subprocess
import sys
from pathlib import Path

from sqlalchemy import make_url, text
from sqlalchemy.orm import Session

from .audit import alert
from .config import settings
from .db import engine
from .models import Backup
from .util import utcnow


def _pg(url: str, db: str | None = None) -> tuple[list[str], dict]:
    u = make_url(url)
    args = ["-h", u.host or "localhost", "-p", str(u.port or 5432), "-U", u.username or "", "-d", db or u.database]
    return args, os.environ | {"PGPASSWORD": u.password or ""}


def _gpg(extra: list[str]) -> list[str]:
    return ["gpg", "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback", "--passphrase-fd", "FD", *extra]


def _pipe(first: list[str], second: list[str], pass_to: int, env: dict) -> None:
    """Run first | second, giving the passphrase through a pipe so it never shows in the process list."""
    r, w = os.pipe()
    os.write(w, settings().backup_passphrase.encode() + b"\n")
    os.close(w)
    wrap = lambda i, c: [str(r) if x == "FD" else x for x in c] if i == pass_to else c
    fds = lambda i: (r,) if i == pass_to else ()
    try:
        a = subprocess.Popen(wrap(0, first), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, pass_fds=fds(0))
        b = subprocess.Popen(wrap(1, second), stdin=a.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             env=env, pass_fds=fds(1))
        a.stdout.close()
        eb, ea = b.communicate()[1], a.stderr.read()
        if a.wait() or b.returncode:
            raise RuntimeError((ea + eb).decode(errors="replace").strip()[-250:] or "backup command failed")
    finally:
        os.close(r)


def dump(path: Path) -> None:
    args, env = _pg(settings().database_url)
    old = os.umask(0o077)
    try:
        _pipe(["pg_dump", "-Fc", "--no-owner", "--no-privileges", *args],
              _gpg(["--symmetric", "--cipher-algo", "AES256", "-o", str(path)]), 1, env)
    finally:
        os.umask(old)


def restore(path: Path, database: str) -> None:
    args, env = _pg(settings().database_url, database)
    _pipe(_gpg(["--decrypt", str(path)]),
          ["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", *args], 0, env)


def verify(path: Path) -> int:
    """Restore into a scratch database, count the users, then remove it."""
    name = "wm_verify_" + secrets.token_hex(4)
    with engine().connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'CREATE DATABASE "{name}" TEMPLATE template0'))
        try:
            restore(path, name)
            args, env = _pg(settings().database_url, name)
            out = subprocess.run(["psql", "-At", "-c", "select count(*) from users", *args], env=env, check=True,
                                 capture_output=True, text=True)
            return int(out.stdout)
        finally:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def run() -> bool:
    folder = Path(settings().backup_dir)
    path = folder / f"wifi-{utcnow():%Y%m%d-%H%M%S}.dump.gpg"
    row = Backup(file=path.name)
    try:
        if not settings().backup_passphrase:
            raise RuntimeError("BACKUP_PASSPHRASE is not set")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        dump(path)
        row.size, row.ok = path.stat().st_size, True
        n = verify(path)
        row.verified, row.detail = True, f"Restored and checked, {n} users"
        for old in sorted(folder.glob("wifi-*.dump.gpg"))[:-settings().backup_keep]:
            old.unlink()
    except Exception as e:
        row.detail = str(e)[:300]
        print("Backup failed:", row.detail or type(e).__name__, file=sys.stderr)
        if not row.ok:
            path.unlink(missing_ok=True)  # half a file must not push out a good backup
    with Session(engine()) as db:
        db.add(row)
        if not row.verified:
            alert(db, "critical", "backup", f"Backup failed: {row.detail}", 12)
        db.commit()
        return row.verified
