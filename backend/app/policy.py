"""One place that decides who may use the Wi-Fi. Login and running sessions both use it."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Device, SiteBlock, UsageDaily, User
from .util import local_day, utcnow

NOT_FOUND = "Username not found"
BLOCKED = "Account blocked"
EXPIRED = "Account expired"
NOT_STARTED = "Account not started yet"
REVOKED = "Voucher revoked"
NO_MAC = "MAC not registered"
OTHER_MAC = "MAC belongs to another user"
MAC_BLOCKED = "Device blocked"
DEVICE_LIMIT = "Device limit reached"
QUOTA = "Data limit reached"
WRONG_PASSWORD = "Wrong password"


@dataclass
class Decision:
    reason: str = ""
    user: User | None = None
    device: Device | None = None
    bind: bool = False  # a guest's first use of this phone

    @property
    def ok(self) -> bool:
        return not self.reason


def period_start(period: str, today: date | None = None) -> date:
    d = today or local_day()
    if period == "week":
        return d - timedelta(days=d.weekday())
    if period == "month":
        return d.replace(day=1)
    return date(2000, 1, 1) if period == "total" else d


def used_bytes(db: Session, user_id: int, since: date) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes), 0))
                         .where(UsageDaily.user_id == user_id, UsageDaily.day >= since)))


def quota_used(db: Session, u: User) -> int:
    start = period_start(u.quota_period)
    credit = u.quota_credit if u.quota_credit_from == start else 0
    return max(0, used_bytes(db, u.id, start) - credit)


def over_quota(db: Session, u: User) -> bool:
    return bool(u.quota_mb) and quota_used(db, u) >= u.quota_mb * 1_000_000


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
    if u.quota_action == "block" and over_quota(db, u):
        return Decision(QUOTA, u, dev)
    return Decision("", u, dev, bind)


def blocked_sites(db: Session, user_id: int) -> list[str]:
    return list(db.scalars(select(SiteBlock.site).where(SiteBlock.user_id == user_id).order_by(SiteBlock.site)))
