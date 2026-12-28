"""What our RADIUS server asks the database, and what it saves there."""
import json
import logging
import os
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from .. import policy, sessions
from ..audit import alert
from ..config import settings
from ..db import engine, read_engine
from ..models import Device, LoginEvent, Nas, User
from ..security import decrypt, nt_hash
from ..util import norm_mac, utcnow

logger = logging.getLogger("radius")
_lock = threading.Lock()
MOST_WRONG = 20


def _spool_file() -> Path:
    return Path(settings().spool_dir) / "events.jsonl"


def spool(kind: str, data: dict, at: datetime) -> None:
    """The main database is down: keep the event on disk until it is back."""
    f = _spool_file()
    with _lock:
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", opener=lambda p, fl: os.open(p, fl, 0o600)) as h:
            h.write(json.dumps({"kind": kind, "at": at.isoformat(), "data": data}) + "\n")
            h.flush()
            os.fsync(h.fileno())


def replay() -> int:
    f, work = _spool_file(), _spool_file().with_suffix(".work")
    if not f.exists() and not work.exists():
        return 0
    with engine().connect() as c:
        c.execute(text("select 1"))
    with _lock:
        if not work.exists():
            f.rename(work)
    n = 0
    with Session(engine()) as db:
        for line in work.read_text().splitlines():
            try:
                e = json.loads(line)
                with db.begin_nested():
                    _apply(db, e["kind"], e["data"], datetime.fromisoformat(e["at"]))
                n += 1
            except (OperationalError, OSError):
                raise
            except Exception:
                logger.exception("Skipped one saved event")
        db.commit()
    work.unlink()
    return n


def _apply(db: Session, kind: str, data: dict, at: datetime) -> None:
    if kind == "acct":
        sessions.record(db, data, at)
    else:
        db.add(LoginEvent(at=at, **data))


def _save(kind: str, data: dict) -> None:
    at = utcnow()
    try:
        with Session(engine()) as db:
            _apply(db, kind, data, at)
            db.commit()
    except DBAPIError:
        logger.warning("Main database not writable, saving the event to disk")
        spool(kind, data, at)


def replay_loop(stop: threading.Event) -> None:
    while not stop.wait(20):
        try:
            if n := replay():
                logger.info("Saved %d waiting events", n)
        except Exception as e:
            logger.warning("Waiting events not saved yet: %s", type(e).__name__)


def _read(fn):
    """Use the local copy first; if it is down, the main database."""
    try:
        with Session(read_engine()) as db:
            return fn(db)
    except OperationalError:
        if read_engine() is engine():
            raise
        with Session(engine()) as db:
            return fn(db)


def _mac(v: str) -> str:
    try:
        return norm_mac(v)
    except ValueError:
        return ""


@dataclass
class Answer:
    reason: str = ""
    username: str = ""
    nt_hash: bytes = b""
    seconds: int = 0


def look_up(username: str, mac: str) -> Answer:
    """May this account and phone connect, and what is needed to check the password."""
    def run(db: Session) -> Answer:
        d = policy.check(db, username, _mac(mac))
        if not d.ok:
            return Answer(d.reason)
        u, limit = d.user, settings().reauth_hours * 3600
        wrong = select(func.count()).select_from(LoginEvent).where(
            LoginEvent.username == u.username, LoginEvent.mac == _mac(mac), LoginEvent.reason == policy.WRONG_PASSWORD,
            LoginEvent.at > utcnow() - timedelta(minutes=10))
        if db.scalar(wrong) >= MOST_WRONG:  # someone is guessing from a copied MAC address
            return Answer(policy.TOO_MANY)
        if u.voucher and not u.voucher.first_used_at:  # its time starts with this login
            limit = min(limit, u.voucher.valid_minutes * 60)
        if u.expires_at:
            limit = max(1, min(limit, int((u.expires_at - utcnow()).total_seconds())))
        return Answer("", u.username, bytes.fromhex(nt_hash(decrypt(u.password_enc, "wifi"))), limit)
    return _read(run)


def accept(username: str, mac: str, nas: str) -> str:
    """Password was right. Last check, then the guest's first phone is tied to the voucher. Returns a refusal reason."""
    mac = _mac(mac)
    reason, uid, bind = _read(lambda db: (lambda x: (x.reason, x.user.id if x.user else None, x.bind))(
        policy.check(db, username, mac)))
    if not reason and bind:
        reason = _bind_guest(uid, mac)
    if reason:
        refuse(username, mac, nas, reason)
        return reason
    _save("login", {"username": username, "user_id": uid, "mac": mac, "nas_ip": nas, "ok": True, "reason": ""})
    return ""


def _bind_guest(uid: int, mac: str) -> str:
    with Session(engine()) as db:
        u = db.scalar(select(User).where(User.id == uid).with_for_update(of=User))
        db.refresh(u, ["devices"])
        if any(x.mac == mac for x in u.devices):
            return ""
        if len(u.devices) >= u.device_limit:
            return policy.DEVICE_LIMIT
        now = utcnow()
        db.execute(insert(Device).values(user_id=uid, mac=mac, label="Guest phone", guest=True, blocked=False,
                                         last_seen_at=now).on_conflict_do_nothing())
        if u.voucher and not u.voucher.first_used_at:
            u.voucher.first_used_at = now
            u.expires_at = now + timedelta(minutes=u.voucher.valid_minutes)
        db.commit()
    return ""


def refuse(username: str, mac: str, nas: str, why: str = "") -> None:
    mac = _mac(mac)
    reason, uid = _read(lambda db: (lambda x: (x.reason or policy.WRONG_PASSWORD, x.user.id if x.user else None))(
        policy.check(db, username, mac)))
    reason = why or reason
    _save("login", {"username": username, "user_id": uid, "mac": mac, "nas_ip": nas, "ok": False,
                    "reason": reason})
    if reason in (policy.NO_MAC, policy.OTHER_MAC):
        _alert(f"mac:{username}:{mac}",
               f"{username} tried to log in from a device that is not registered to them ({mac}).")


def unknown_access_point(ip: str) -> None:
    _alert("unknown-nas", f"A login request came from {ip}, which is not in the access point list. "
                          "If it is yours, add it in System health.")


def _alert(key: str, message: str) -> None:
    try:
        with Session(engine()) as db:
            alert(db, "warning", key, message)
            db.commit()
    except DBAPIError:
        pass


def account(a: dict) -> None:
    _save("acct", a)


def access_points() -> dict[str, bytes]:
    """Address and shared secret of every access point in the panel."""
    return _read(lambda db: {n.ip: decrypt(n.secret_enc, "nas").encode() for n in db.scalars(select(Nas))})
