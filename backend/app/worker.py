"""Background work: end sessions that are no longer allowed, alerts, health checks, backups, clean-up."""
import logging
import smtplib
import socket
import ssl
import time
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path

from cryptography import x509
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from . import backup, policy, sessions
from .audit import alert
from .config import settings
from .db import engine
from .models import (Alert, Backup, LoginEvent, Nas, ServiceStatus, Throttle, UsageDaily, User, WebSession,
                     WifiSession)
from .util import local_day, utcnow

logger = logging.getLogger("worker")


def enforce(db: Session) -> int:
    """Drop every running session that would be refused if it logged in now."""
    n = 0
    for s in sessions.open_sessions(db):
        d = policy.check(db, s.username, s.mac)
        if d.ok:
            continue
        r = sessions.drop(db, s, d.reason)
        if r.ok or r.gone:
            n += 1
        else:
            alert(db, "critical", f"drop:{s.id}",
                  f"{s.username} should be offline ({d.reason.lower()}) but could not be disconnected: {r.message}.", 1)
        db.commit()
    return n


def close_stale(db: Session) -> int:
    """No report for three intervals means we no longer know, so stop showing it as online."""
    cut = utcnow() - timedelta(seconds=max(900, settings().interim_seconds * 3))
    rows = list(db.scalars(select(WifiSession).where(WifiSession.ended_at.is_(None), WifiSession.updated_at < cut)))
    for s in rows:
        s.ended_at, s.end_reason = s.updated_at, "No more reports"
    db.commit()
    return len(rows)


def warn(db: Session) -> None:
    now = utcnow()
    soon = select(User).where(User.kind == "user", User.deleted_at.is_(None), User.expires_at.between(
        now, now + timedelta(days=7)))
    for u in db.scalars(soon):
        alert(db, "info", f"expiry:{u.id}:{local_day(u.expires_at)}",
              f"{u.full_name}'s account ends on {local_day(u.expires_at):%d %b %Y}.", 24 * 30)
    fails = select(LoginEvent.username, func.count()).where(
        LoginEvent.ok.is_(False), LoginEvent.at > now - timedelta(minutes=30)).group_by(LoginEvent.username).having(
        func.count() >= 10)
    for name, n in db.execute(fails).all():
        alert(db, "warning", f"fails:{name}", f"{name} failed to log in {n} times in 30 minutes.", 6)
    db.commit()


def _set(db: Session, name: str, status: str, detail: str = "") -> None:
    s = db.get(ServiceStatus, name) or ServiceStatus(name=name)
    if s.status and s.status != "down" and status == "down":
        alert(db, "critical", f"down:{name}", f"{name} is down. {detail}".strip(), 1)
    s.status, s.detail, s.checked_at = status, detail[:300], utcnow()
    db.add(s)


def certificate(db: Session) -> str | None:
    """When it ends, no phone can connect, so warn long before."""
    try:
        end = x509.load_pem_x509_certificate(Path(settings().radius_cert).read_bytes()).not_valid_after_utc
    except (OSError, ValueError):
        return None
    left, name = (end - utcnow()).days, "Wi-Fi certificate"
    if left < 60:
        alert(db, "critical" if left < 14 else "warning", f"cert:{end:%Y%m%d}:{left < 14}",
              f"The Wi-Fi certificate ends on {end:%d %b %Y}. After that no phone can connect. "
              "See Renew the Wi-Fi certificate in deploy/README.md.", 24 * 7)
    _set(db, name, "healthy" if left >= 60 else "degraded" if left >= 0 else "down", f"Valid until {end:%d %b %Y}")
    return name


def health(db: Session, radius: list[tuple[str, str, int, str]] = ()) -> None:
    db.execute(text("select 1"))
    names = {"Database", "Backup", "Background worker", certificate(db)} | {r[0] for r in radius}
    _set(db, "Database", "healthy", "Users, MACs and usage")
    for name, host, port, secret in radius:
        ok = radius_ping(host, port, secret)
        if not ok:  # it may only be starting
            time.sleep(5)
            ok = radius_ping(host, port, secret)
        _set(db, name, "healthy" if ok else "down", "Answers login requests" if ok else "Does not answer")
    now = utcnow()
    for n in db.scalars(select(Nas)):
        # Silence at night is normal when nobody is online, so quiet is "degraded", not "down".
        fresh = n.last_seen_at and n.last_seen_at > now - timedelta(minutes=20)
        names.add(f"Aruba: {n.name}"[:80])
        _set(db, f"Aruba: {n.name}"[:80], "healthy" if fresh else "degraded",
             "Sending session reports" if fresh else "No session reports in the last 20 minutes")
    b = db.scalar(select(Backup).order_by(Backup.id.desc()).limit(1))
    good = b and b.verified and b.at > now - timedelta(hours=26)
    _set(db, "Backup", "healthy" if good else "degraded", "Last backup restored and checked" if good else
         (b.detail if b else "No backup yet"))
    _set(db, "Background worker", "healthy", "Expiry, alerts and backups")
    db.execute(delete(ServiceStatus).where(ServiceStatus.name.not_in(names - {None})))  # an access point was removed
    db.commit()


def radius_ping(host: str, port: int, secret: str) -> bool:
    """RADIUS Status-Server (RFC 5997), signed with a Message-Authenticator."""
    import hashlib
    import hmac
    import os
    import struct
    ident, auth = os.urandom(1)[0], os.urandom(16)
    head = struct.pack("!BBH", 12, ident, 38) + auth
    mac = hmac.new(secret.encode(), head + b"\x50\x12" + bytes(16), "md5").digest()
    pkt = head + b"\x50\x12" + mac
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(2)
            s.connect((host, port))
            s.send(pkt)
            d = s.recv(4096)
        return (len(d) >= 20 and d[1] == ident and
                hashlib.md5(d[:4] + auth + d[20:] + secret.encode()).digest() == d[4:20])
    except OSError:
        return False


def email(db: Session) -> None:
    s = settings()
    if not (s.smtp_host and s.alert_email_to):
        return
    rows = list(db.scalars(select(Alert).where(Alert.emailed.is_(False), Alert.severity != "info",
                                               Alert.at > utcnow() - timedelta(days=1)).limit(50)))
    if not rows:
        return
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = f"Wi-Fi Manager: {len(rows)} alert(s)", s.smtp_from or s.smtp_user, s.alert_email_to
    m.set_content("\n".join(f"[{a.severity}] {a.message}" for a in rows))
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as c:
        c.starttls(context=ssl.create_default_context())  # checks who the mail server is
        if s.smtp_user:
            c.login(s.smtp_user, s.smtp_password)
        c.send_message(m)
    for a in rows:
        a.emailed = True
    db.commit()


def clean(db: Session) -> None:
    now = utcnow()
    db.execute(delete(LoginEvent).where(LoginEvent.at < now - timedelta(days=settings().usage_keep_days)))
    db.execute(delete(WifiSession).where(WifiSession.ended_at < now - timedelta(days=settings().usage_keep_days)))
    db.execute(delete(UsageDaily).where(UsageDaily.day < local_day() - timedelta(days=800)))
    db.execute(delete(Alert).where(Alert.at < now - timedelta(days=settings().usage_keep_days)))
    db.execute(delete(WebSession).where(WebSession.expires_at < now))
    db.execute(delete(Throttle).where(Throttle.first_at < now - timedelta(days=1)))
    db.commit()


def due_backup(db: Session) -> bool:
    now = utcnow().astimezone(settings().tz)
    last = db.scalar(select(func.max(Backup.at)))
    return (bool(settings().backup_passphrase) and now.hour >= settings().backup_hour  # later too, if the server was off then
            and (not last or last.astimezone(settings().tz).date() < now.date()))


def radius_servers() -> list[tuple[str, str, int, str]]:
    """RADIUS_SERVERS="RADIUS server 1=10.0.0.5:1812,RADIUS server 2=10.0.0.6:1812" """
    import os
    out = []
    for part in filter(None, os.environ.get("RADIUS_SERVERS", "").split(",")):
        name, _, addr = part.partition("=")
        host, _, port = addr.partition(":")
        out.append((name.strip(), host.strip(), int(port or 1812), os.environ.get("RADIUS_STATUS_SECRET", "")))
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    servers, tick = radius_servers(), 0
    while True:
        jobs = [enforce, close_stale]
        if tick % 2 == 0:
            jobs += [warn, lambda db: health(db, servers), email]
        if tick % 720 == 0:
            jobs.append(clean)
        for job in jobs:
            try:
                with Session(engine()) as db:
                    job(db)
            except Exception:
                logger.exception("A background job failed")
        try:
            with Session(engine()) as db:
                due = due_backup(db)
            if due:
                logger.info("Backup %s", "done" if backup.run() else "failed")
        except Exception:
            logger.exception("Backup check failed")
        tick += 1
        time.sleep(30)


if __name__ == "__main__":
    main()
