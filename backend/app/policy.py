"""One place that decides who may use the Wi-Fi. Login and running sessions both use it."""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Device, User
from .util import utcnow

NOT_FOUND = "Username not found"
BLOCKED = "Account blocked"
EXPIRED = "Account expired"
NOT_STARTED = "Account not started yet"
REVOKED = "Voucher revoked"
NO_MAC = "MAC not registered"
OTHER_MAC = "MAC belongs to another user"
MAC_BLOCKED = "Device blocked"
DEVICE_LIMIT = "Device limit reached"
WRONG_PASSWORD = "Wrong password"
TOO_MANY = "Too many wrong passwords, wait 10 minutes"


@dataclass
class Decision:
    reason: str = ""
    user: User | None = None
    device: Device | None = None
    bind: bool = False  # a guest's first use of this phone

    @property
    def ok(self) -> bool:
        return not self.reason


def state(u: User, now: datetime | None = None) -> str:
    """active, blocked, expired, unused or revoked, for the panel."""
    now = now or utcnow()
    if u.voucher and u.voucher.revoked_at:
        return "revoked"
    if u.status == "blocked":
        return "blocked"
    if u.expires_at and u.expires_at <= now:
        return "expired"
    if u.voucher and not u.voucher.first_used_at:
        return "unused"
    return "active"


def check(db: Session, username: str, mac: str, now: datetime | None = None) -> Decision:
    now = now or utcnow()
    u = db.scalar(select(User).where(User.username == username.strip().lower(), User.deleted_at.is_(None)))
    if not u:
        return Decision(NOT_FOUND)
    if u.voucher and u.voucher.revoked_at:
        return Decision(REVOKED, u)
    if u.status != "active":
        return Decision(BLOCKED, u)
    if u.starts_at and u.starts_at > now:
        return Decision(NOT_STARTED, u)
    if u.expires_at and u.expires_at <= now:
        return Decision(EXPIRED, u)

    bind = False
    dev = db.scalar(select(Device).where(Device.user_id == u.id, Device.mac == mac)) if mac else None
    if not dev:
        other = db.scalar(select(Device).where(Device.mac == mac, Device.guest.is_(False))) if mac else None
        if u.kind == "guest" and mac:
            if other and other.blocked:
                return Decision(MAC_BLOCKED, u)
            n = db.scalar(select(func.count()).select_from(Device).where(Device.user_id == u.id))
            if n >= u.device_limit:
                return Decision(DEVICE_LIMIT, u)
            bind = True
        else:
            return Decision(OTHER_MAC if other else NO_MAC, u)
    elif dev.blocked:
        return Decision(MAC_BLOCKED, u, dev)
    return Decision("", u, dev, bind)
