"""A Wi-Fi user's own page. Every query is tied to the signed-in user, never to an id from the browser."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, policy, sessions
from ..db import get_db
from ..deps import client_ip, web_session, wifi_user
from ..models import LoginEvent, UsageDaily, User, WebSession, WifiSession
from ..security import decrypt, encrypt
from ..util import local_day
from .auth import Login, lock_keys, start_session, throttle_check, throttle_fail
import hmac

router = APIRouter(prefix="/me", tags=["me"])


@router.post("/login")
def login(b: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    name, ip = b.username.strip().lower(), client_ip(request)
    keys = lock_keys("user", name, ip)
    throttle_check(db, *(k for k, _ in keys))
    u = db.scalar(select(User).where(User.username == name, User.kind == "user", User.deleted_at.is_(None)))
    stored = decrypt(u.password_enc, "wifi") if u else ""
    if not hmac.compare_digest(stored.encode(), b.password.encode()) or not u or u.status != "active":
        throttle_fail(db, *keys)
        db.commit()
        raise HTTPException(401, "Username or password is wrong")
    start_session(db, response, user_id=u.id, mfa=True)
    db.commit()
    return {"ok": True}


@router.get("")
def home(u: User = Depends(wifi_user), db: Session = Depends(get_db)):
    since = local_day() - timedelta(days=29)
    per = {d: (int(x), int(y)) for d, x, y in db.execute(
        select(UsageDaily.day, func.sum(UsageDaily.down_bytes), func.sum(UsageDaily.up_bytes))
        .where(UsageDaily.user_id == u.id, UsageDaily.day >= since).group_by(UsageDaily.day))}
    days = [since + timedelta(days=i) for i in range(30)]
    ses = db.scalars(select(WifiSession).where(WifiSession.user_id == u.id).order_by(WifiSession.id.desc()).limit(10))
    logins = db.scalars(select(LoginEvent).where(LoginEvent.user_id == u.id).order_by(LoginEvent.id.desc()).limit(10))
    return {"full_name": u.full_name, "username": u.username, "status": policy.state(u),
            "expires_on": local_day(u.expires_at) if u.expires_at else None,
            "plan": u.plan.name if u.plan else "No limit", "device_limit": u.device_limit,
            "devices": [{"mac": d.mac, "label": d.label, "blocked": d.blocked} for d in u.devices],
            "quota": {"limit": u.quota_mb * 1_000_000, "used": policy.quota_used(db, u), "period": u.quota_period}
            if u.quota_mb else None,
            "blocked_sites": policy.blocked_sites(db, u.id),
            "history": [{"day": d, "down": per.get(d, (0, 0))[0], "up": per.get(d, (0, 0))[1]} for d in days],
            "sessions": [{"started_at": s.started_at, "ended_at": s.ended_at, "bytes": s.up_bytes + s.down_bytes,
                          "ap": s.ap} for s in ses],
            "logins": [{"at": e.at, "ok": e.ok, "reason": e.reason} for e in logins]}


class NewPassword(BaseModel):
    current: str = Field(max_length=64)
    new: str = Field(min_length=8, max_length=64)


@router.post("/password")
def password(b: NewPassword, request: Request, u: User = Depends(wifi_user), ws: WebSession = Depends(web_session),
             db: Session = Depends(get_db)):
    keys = lock_keys("user", u.username, client_ip(request))
    throttle_check(db, *(k for k, _ in keys))
    if not hmac.compare_digest(decrypt(u.password_enc, "wifi").encode(), b.current.encode()):
        throttle_fail(db, *keys)
        db.commit()
        raise HTTPException(422, {"current": "This is not your current password."})
    if not b.new.isprintable():
        raise HTTPException(422, {"new": "Use ordinary letters, numbers and signs."})
    u.password_enc = encrypt(b.new, "wifi")
    db.query(WebSession).filter(WebSession.user_id == u.id, WebSession.token_hash != ws.token_hash).delete()
    audit.log(db, u.username, "user", "Changed own Wi-Fi password", u.username, client_ip(request))
    db.commit()
    sessions.drop_user(db, u.id, "Password changed")
    db.commit()
    return {"ok": True}
