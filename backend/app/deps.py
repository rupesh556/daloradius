from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from . import audit
from .config import settings
from .db import get_db
from .models import Staff, User, WebSession
from .security import token_hash
from .util import utcnow

COOKIE = "wm_session"

_VIEW = {"users.view", "devices.view", "sessions.view", "usage.view", "sites.view", "vouchers.view",
         "alerts.view", "system.view", "reports.export", "help.view"}
_OPERATE = _VIEW | {"users.edit", "users.password", "users.block", "devices.edit", "sessions.disconnect",
                    "sites.edit", "vouchers.edit", "alerts.edit", "help.edit"}
ROLES: dict[str, set[str]] = {
    "readonly": _VIEW,
    "operator": _OPERATE,
    "admin": _OPERATE | {"users.delete", "users.import", "users.export_passwords", "plans.edit", "audit.view", "staff.manage",
                         "settings.manage", "backup.run"},
}


@dataclass
class Actor:
    staff: Staff
    ip: str
    db: Session

    def log(self, action: str, target: str = "", /, ok: bool = True, **detail) -> None:
        audit.log(self.db, self.staff.username, self.staff.role, action, target, self.ip, ok, detail)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def web_session(request: Request, db: Session = Depends(get_db)) -> WebSession:
    s = db.get(WebSession, token_hash(request.cookies.get(COOKIE, "")))
    now = utcnow()
    if not s or s.expires_at < now or s.used_at < now - timedelta(minutes=settings().session_idle_minutes):
        raise HTTPException(401, "Sign in again")
    if s.used_at < now - timedelta(seconds=60):
        s.used_at = now
        db.commit()
    return s


def staff_partial(request: Request, s: WebSession = Depends(web_session), db: Session = Depends(get_db)) -> Actor:
    """Password checked, 2FA maybe not yet. Only for the sign-in steps."""
    st = db.get(Staff, s.staff_id) if s.staff_id else None
    if not st or st.disabled:
        raise HTTPException(401, "Sign in again")
    return Actor(st, client_ip(request), db)


def staff_full(actor: Actor = Depends(staff_partial), s: WebSession = Depends(web_session)) -> Actor:
    if not s.mfa_ok:
        raise HTTPException(401, "Enter your 2FA code")
    if actor.staff.must_change:
        raise HTTPException(403, "Choose your own password first")
    return actor


def need(perm: str):
    def dep(actor: Actor = Depends(staff_full)) -> Actor:
        if perm not in ROLES.get(actor.staff.role, set()):
            raise HTTPException(403, "Your role does not allow this")
        return actor
    return dep


def wifi_user(s: WebSession = Depends(web_session), db: Session = Depends(get_db)) -> User:
    u = db.get(User, s.user_id) if s.user_id else None
    if not u or u.deleted_at or u.status != "active":
        raise HTTPException(401, "Sign in again")
    return u
