"""Answers FreeRADIUS. Runs on every RADIUS server, on 127.0.0.1 only, apart from the web panel."""
import hmac
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from . import policy, sessions
from .audit import alert
from .config import settings
from .db import engine, read_engine
from .models import Device, LoginEvent, User
from .security import decrypt, nt_hash
from .util import norm_mac, utcnow

logger = logging.getLogger("radius")
_lock = threading.Lock()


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


def _replay_loop(stop: threading.Event) -> None:
    while not stop.wait(20):
        try:
            if n := replay():
                logger.info("Saved %d waiting events", n)
        except Exception as e:
            logger.warning("Waiting events not saved yet: %s", type(e).__name__)


@asynccontextmanager
async def _life(_: FastAPI):
    stop = threading.Event()
    threading.Thread(target=_replay_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


def token(authorization: str = Header("")) -> None:
    if not hmac.compare_digest(authorization.encode(), f"Bearer {settings().radius_api_token}".encode()):
        raise HTTPException(401)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=_life)


async def attrs(request: Request) -> dict:
    """FreeRADIUS sends {"User-Name": {"type": "string", "value": ["x"]}}."""
    body = await request.json()
    return {k: (v["value"][0] if isinstance(v, dict) and v.get("value") else v) for k, v in body.items()}


def _who(a: dict) -> tuple[str, str, str]:
    try:
        mac = norm_mac(str(a.get("Calling-Station-Id", "")))
    except ValueError:
        mac = ""
    return str(a.get("User-Name", "")).strip().lower()[:64], mac, str(a.get("NAS-IP-Address", ""))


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


@app.post("/authorize", dependencies=[Depends(token)])
def authorize(a: dict = Depends(attrs)):
    """Gives FreeRADIUS what it needs to check the password, or tells it to refuse."""
    username, mac, _ = _who(a)

    def run(db: Session):
        d = policy.check(db, username, mac)
        if not d.ok:
            return {"control:Auth-Type": {"op": ":=", "value": ["Reject"]}}
        u, s = d.user, settings()
        limit = s.reauth_hours * 3600
        if u.expires_at:
            limit = max(1, min(limit, int((u.expires_at - utcnow()).total_seconds())))
        out = {"control:NT-Password": {"op": ":=", "value": ["0x" + nt_hash(decrypt(u.password_enc, "wifi"))]},
               "reply:User-Name": {"op": ":=", "value": [u.username]},
               "reply:Session-Timeout": {"op": ":=", "value": [str(limit)]},
               "reply:Acct-Interim-Interval": {"op": ":=", "value": [str(s.interim_seconds)]}}
        if u.plan and u.plan.aruba_role:
            out["reply:Aruba-User-Role"] = {"op": ":=", "value": [u.plan.aruba_role]}
        return out
    return _read(run)


@app.post("/accepted", dependencies=[Depends(token)])
def accepted(a: dict = Depends(attrs)):
    """Password was right. Last check, then the guest's first phone is tied to the voucher."""
    username, mac, nas = _who(a)
    d = _read(lambda db: (lambda x: (x.reason, x.user.id if x.user else None, x.bind))(
        policy.check(db, username, mac)))
    reason, uid, bind = d
    if not reason and bind:
        reason = _bind_guest(uid, mac)
    if reason:
        raise HTTPException(403)
    _save("login", {"username": username, "user_id": uid, "mac": mac, "nas_ip": nas, "ok": True, "reason": ""})
    return Response(status_code=204)


def _bind_guest(uid: int, mac: str) -> str:
    from datetime import timedelta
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


@app.post("/refused", dependencies=[Depends(token)])
def refused(a: dict = Depends(attrs)):
    username, mac, nas = _who(a)
    reason, uid = _read(lambda db: (lambda x: (x.reason or policy.WRONG_PASSWORD, x.user.id if x.user else None))(
        policy.check(db, username, mac)))
    _save("login", {"username": username, "user_id": uid, "mac": mac, "nas_ip": nas, "ok": False,
                    "reason": reason})
    if reason in (policy.NO_MAC, policy.OTHER_MAC):
        try:
            with Session(engine()) as db:
                alert(db, "warning", f"mac:{username}:{mac}",
                      f"{username} tried to log in from a device that is not registered to them ({mac}).")
                db.commit()
        except DBAPIError:
            pass
    return Response(status_code=204)


@app.post("/accounting", dependencies=[Depends(token)])
def accounting(a: dict = Depends(attrs)):
    keep = ("Acct-Status-Type", "NAS-IP-Address", "Packet-Src-IP-Address", "Acct-Session-Id", "Calling-Station-Id",
            "User-Name", "Acct-Input-Octets", "Acct-Input-Gigawords", "Acct-Output-Octets",
            "Acct-Output-Gigawords", "Acct-Session-Time", "Framed-IP-Address", "Aruba-Location-Id",
            "Aruba-AP-Group", "Aruba-Essid-Name", "Acct-Terminate-Cause")
    _save("acct", {k: a[k] for k in keep if k in a})
    return Response(status_code=204)


@app.get("/health")
def health():
    t = time.monotonic()
    _read(lambda db: db.execute(text("select 1")))
    return {"status": "ok", "ms": round((time.monotonic() - t) * 1000)}
