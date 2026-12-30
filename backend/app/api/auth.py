from datetime import timedelta
import secrets

import pyotp
import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..db import get_db
from ..deps import COOKIE, ROLES, Actor, client_ip, staff_full, staff_partial, web_session
from ..models import Staff, Throttle, User, WebSession
from ..security import (check_password, check_totp, decrypt, encrypt, hash_password, random_code, token_hash)
from ..util import utcnow

router = APIRouter(prefix="/auth", tags=["auth"])
MAX_FAILS, LOCK_MINUTES = 5, 15


class Login(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=200)


class Code(BaseModel):
    code: str = Field(max_length=20)


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=12, max_length=200)


def lock_keys(kind: str, name: str, ip: str) -> tuple[tuple[str, int], ...]:
    """Locks one address quickly. The account itself locks only after many more wrong attempts,
    so one person cannot keep an admin out by typing wrong passwords."""
    return (f"{kind}:{name}@{ip}", MAX_FAILS), (f"ip:{ip}", 20), (f"{kind}:{name}", 50)


def throttle_check(db: Session, *keys: str) -> None:
    now = utcnow()
    for k in keys:
        t = db.get(Throttle, k)
        if t and t.locked_until and t.locked_until > now:
            raise HTTPException(429, "Too many wrong attempts. Try again in 15 minutes.")


def throttle_fail(db: Session, *keys: tuple[str, int]) -> None:
    now = utcnow()
    for k, limit in keys:
        db.execute(insert(Throttle).values(key=k, fails=0, first_at=now).on_conflict_do_nothing())
        t = db.scalar(select(Throttle).where(Throttle.key == k).with_for_update())
        if t.first_at < now - timedelta(minutes=LOCK_MINUTES):
            t.fails, t.first_at, t.locked_until = 0, now, None
        t.fails += 1
        if t.fails >= limit:
            t.fails, t.first_at, t.locked_until = 0, now, now + timedelta(minutes=LOCK_MINUTES)
            audit.alert(db, "warning", f"lock:{k}", f"Panel sign-in locked for 15 minutes after repeated wrong "
                                                    f"attempts ({k.split(':', 1)[1]}).", 1)


def start_session(db: Session, response: Response, staff_id=None, user_id=None, mfa=False) -> None:
    now, t = utcnow(), secrets.token_urlsafe(32)
    db.execute(delete(WebSession).where(WebSession.expires_at < now))
    db.add(WebSession(token_hash=token_hash(t), staff_id=staff_id, user_id=user_id, mfa_ok=mfa, used_at=now,
                      expires_at=now + timedelta(hours=settings().session_hours if mfa else 0.25)))
    response.set_cookie(COOKIE, t, httponly=True, secure=settings().cookie_secure, samesite="strict", path="/",
                        max_age=settings().session_hours * 3600)


def confirm(actor: Actor, password: str, code: str) -> None:
    """Ask for password and 2FA again before a dangerous step."""
    s, db = actor.staff, actor.db
    keys = lock_keys("staff", s.username, actor.ip)
    db.refresh(s, with_for_update=True)  # one at a time, so a code really works only once
    throttle_check(db, *(k for k, _ in keys))
    step = check_totp(decrypt(s.totp_enc, "totp"), code, s.totp_last_step) if s.totp_enc else None
    if not check_password(s.password_hash, password) or not step:
        throttle_fail(db, *keys)
        db.commit()
        raise HTTPException(403, "Password or 2FA code is wrong")
    s.totp_last_step = step
    db.commit()


@router.post("/login")
def login(b: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    name, ip = b.username.strip().lower(), client_ip(request)
    keys = lock_keys("staff", name, ip)
    throttle_check(db, *(k for k, _ in keys))
    s = db.scalar(select(Staff).where(Staff.username == name))
    if not check_password(s.password_hash if s else None, b.password) or s.disabled:
        throttle_fail(db, *keys)
        audit.log(db, name, "", "Panel sign-in failed", ip=ip, ok=False)
        db.commit()
        raise HTTPException(401, "Username or password is wrong")
    start_session(db, response, staff_id=s.id)
    db.commit()
    return {"next": "code" if s.totp_on else "enrol"}


@router.post("/totp/start")
def totp_start(actor: Actor = Depends(staff_partial)):
    s = actor.staff
    if s.totp_on:
        raise HTTPException(409, "2FA is already on")
    secret = pyotp.random_base32()
    s.totp_enc = encrypt(secret, "totp")
    actor.db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(s.username, issuer_name="Wi-Fi Manager")
    return {"secret": secret, "qr": segno.make(uri).svg_data_uri(scale=5, border=3)}


@router.post("/totp")
def totp(b: Code, response: Response, actor: Actor = Depends(staff_partial), ws: WebSession = Depends(web_session)):
    s, db = actor.staff, actor.db
    key = f"totp:{s.username}"
    db.refresh(s, with_for_update=True)  # one at a time, so a code really works only once
    throttle_check(db, key)
    if not s.totp_enc:
        raise HTTPException(409, "Set up 2FA first")
    step = check_totp(decrypt(s.totp_enc, "totp"), b.code, s.totp_last_step)
    recovery = token_hash(b.code.strip().lower())
    if step:
        s.totp_last_step = step
    elif s.totp_on and recovery in s.recovery:
        s.recovery = [r for r in s.recovery if r != recovery]
        actor.log("Used a 2FA recovery code", s.username)
    else:
        throttle_fail(db, (key, MAX_FAILS))
        actor.log("Wrong 2FA code", s.username, ok=False)
        db.commit()
        raise HTTPException(401, "That code is not right. Check the phone's time and try again.")
    codes = []
    if not s.totp_on:
        s.totp_on = True
        codes = [random_code(10) for _ in range(8)]
        s.recovery = [token_hash(c) for c in codes]
        actor.log("Turned on 2FA", s.username)
    db.delete(ws)
    start_session(db, response, staff_id=s.id, mfa=True)
    actor.log("Signed in to the panel", s.username)
    db.commit()
    return {"recovery_codes": codes}


@router.post("/password")
def change_password(b: NewPassword, actor: Actor = Depends(staff_partial), ws: WebSession = Depends(web_session)):
    s, db = actor.staff, actor.db
    if not ws.mfa_ok:
        raise HTTPException(401, "Enter your 2FA code")
    keys = lock_keys("staff", s.username, actor.ip)
    throttle_check(db, *(k for k, _ in keys))
    if not check_password(s.password_hash, b.current):
        throttle_fail(db, *keys)
        db.commit()
        raise HTTPException(422, {"current": "This is not your current password."})
    if b.new == b.current:
        raise HTTPException(422, {"new": "Choose a different password."})
    s.password_hash, s.must_change = hash_password(b.new), False
    db.execute(delete(WebSession).where(WebSession.staff_id == s.id, WebSession.token_hash != ws.token_hash))
    actor.log("Changed own panel password", s.username)
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(request: Request, ws: WebSession = Depends(web_session), db: Session = Depends(get_db)):
    if ws.user_id:
        u = db.get(User, ws.user_id)
        return {"kind": "user", "name": u.full_name, "username": u.username, "role": "user", "permissions": []}
    s = db.get(Staff, ws.staff_id)
    if not s or s.disabled:
        raise HTTPException(401, "Sign in again")
    return {"kind": "staff", "name": s.full_name, "username": s.username, "role": s.role,
            "step": "enrol" if not s.totp_on else "code" if not ws.mfa_ok else "password" if s.must_change else "",
            "permissions": sorted(ROLES[s.role]) if ws.mfa_ok and not s.must_change else []}


@router.post("/logout")
def logout(response: Response, ws: WebSession = Depends(web_session), db: Session = Depends(get_db)):
    db.delete(ws)
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


# ---- Admin accounts (Admin only) ----

class StaffIn(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9._-]{3,32}$")
    full_name: str = Field(min_length=1, max_length=120)
    role: str = Field(pattern="^(admin|operator|readonly)$")
    password: str = Field(min_length=12, max_length=200)


class StaffEdit(BaseModel):
    username: str | None = Field(None, pattern=r"^[a-z0-9._-]{3,32}$")
    full_name: str | None = Field(None, min_length=1, max_length=120)
    role: str | None = Field(None, pattern="^(admin|operator|readonly)$")
    disabled: bool | None = None
    new_password: str | None = Field(None, min_length=12, max_length=200)
    reset_2fa: bool = False
    my_password: str = Field(max_length=200)
    my_code: str = Field(max_length=20)


def staff_admin(actor: Actor = Depends(staff_full)) -> Actor:
    if "staff.manage" not in ROLES[actor.staff.role]:
        raise HTTPException(403, "Your role does not allow this")
    return actor


def _staff(s: Staff) -> dict:
    return {"id": s.id, "username": s.username, "full_name": s.full_name, "role": s.role, "disabled": s.disabled,
            "totp_on": s.totp_on}


@router.get("/staff")
def staff_list(actor: Actor = Depends(staff_admin)):
    return [_staff(s) for s in actor.db.scalars(select(Staff).order_by(Staff.username))]


@router.post("/staff", status_code=201)
def staff_add(b: StaffIn, actor: Actor = Depends(staff_admin)):
    if actor.db.scalar(select(Staff.id).where(Staff.username == b.username)):
        raise HTTPException(422, {"username": "This username is already taken."})
    s = Staff(username=b.username, full_name=b.full_name, role=b.role, password_hash=hash_password(b.password))
    actor.db.add(s)
    actor.log("Added admin account", b.username, role=b.role)
    actor.db.commit()
    return _staff(s)


@router.patch("/staff/{sid}")
def staff_edit(sid: int, b: StaffEdit, actor: Actor = Depends(staff_admin)):
    db = actor.db
    confirm(actor, b.my_password, b.my_code)
    # Lock every admin row, so two admins cannot remove each other at the same moment.
    admins = list(db.scalars(select(Staff).where(Staff.role == "admin", Staff.disabled.is_(False))
                             .order_by(Staff.id).with_for_update()))
    s = db.get(Staff, sid)
    if not s:
        raise HTTPException(404, "Account not found")
    loses = s in admins and (b.disabled or (b.role and b.role != "admin"))
    if loses and len(admins) == 1:
        raise HTTPException(409, "This is the last Admin. Add another Admin first.")
    if b.username and db.scalar(select(Staff.id).where(Staff.username == b.username, Staff.id != sid)):
        raise HTTPException(422, {"username": "This username is already taken."})
    before = _staff(s)
    s.username, s.full_name = b.username or s.username, b.full_name or s.full_name
    if b.role:
        s.role = b.role
    if b.disabled is not None:
        s.disabled = b.disabled
    if b.new_password:
        s.password_hash, s.must_change = hash_password(b.new_password), True
    if b.reset_2fa:
        s.totp_on, s.totp_enc, s.recovery, s.totp_last_step = False, None, [], 0
    after = _staff(s)
    if b.new_password or b.reset_2fa or any(before[k] != after[k] for k in ("role", "disabled")):
        db.execute(delete(WebSession).where(WebSession.staff_id == s.id))  # a corrected name signs nobody out
    actor.log("Changed admin account", s.username, before=before, after=after,
              password_reset=bool(b.new_password), reset_2fa=b.reset_2fa)
    db.commit()
    return _staff(s)
