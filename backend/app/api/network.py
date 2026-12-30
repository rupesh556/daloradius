"""Live sessions, vouchers and the overview."""
from collections import Counter
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Date, case, cast, func, select, text, union_all
from sqlalchemy.orm import selectinload

from .. import policy, sessions, sites
from ..deps import ROLES, Actor, need
from ..models import Device, LoginEvent, SiteUse, UsageDaily, UsagePart, User, Voucher, WifiSession
from ..config import settings
from ..security import decrypt, encrypt, random_code
from ..util import day_end, day_start, local_day, utcnow
from .users import get_user, today_usage

router = APIRouter()
STALE = timedelta(minutes=15)


# ---- Live sessions ----

@router.get("/sessions", tags=["sessions"])
def live(actor: Actor = Depends(need("sessions.view")), q: str = ""):
    db, now = actor.db, utcnow()
    rows = sessions.open_sessions(db)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({s.user_id for s in rows})))}
    used = today_usage(db)
    out = []
    for s in rows:
        u = users.get(s.user_id)
        if q and q.lower() not in f"{s.username} {u.full_name if u else ''} {s.mac} {s.mac.replace(':', '')}".lower():
            continue
        out.append({"id": s.id, "user_id": s.user_id, "username": s.username, "full_name": u.full_name if u else s.username,
                    "guest": bool(u and u.kind == "guest"), "mac": s.mac, "ip": s.ip, "ap": s.ap, "ssid": s.ssid,
                    "started_at": s.started_at, "updated_at": s.updated_at, "stale": s.updated_at < now - STALE,
                    "session_bytes": s.up_bytes + s.down_bytes, "used_today": int(used.get(s.user_id, 0))})
    return {"items": out, "at": now}


@router.post("/sessions/{sid}/disconnect", tags=["sessions"])
def disconnect(sid: int, actor: Actor = Depends(need("sessions.disconnect"))):
    s = actor.db.get(WifiSession, sid)
    if not s or s.ended_at:
        raise HTTPException(404, "This session has already ended")
    r = sessions.drop(actor.db, s, "Disconnected by " + actor.staff.username)
    actor.log("Disconnected session", s.username, ok=r.ok, mac=s.mac, result=r.message)
    actor.db.commit()
    if not (r.ok or r.gone):
        raise HTTPException(502, r.message)
    return {"message": r.message}


# ---- Guest vouchers ----

class VoucherIn(BaseModel):
    count: int = Field(1, ge=1, le=100)
    valid_minutes: int = Field(1440, ge=30, le=43200)
    guest_name: str = Field("", max_length=120)
    sponsor: str = Field("", max_length=120)
    device_limit: int = Field(1, ge=1, le=5)


def voucher_out(u: User, password: str | None) -> dict:
    v = u.voucher
    return {"id": u.id, "username": u.username, "password": password, "status": policy.state(u),
            "valid_minutes": v.valid_minutes, "guest_name": v.guest_name, "sponsor": v.sponsor,
            "first_used_at": v.first_used_at, "expires_at": u.expires_at, "device_limit": u.device_limit,
            "macs": [d.mac for d in u.devices]}


@router.get("/vouchers", tags=["vouchers"])
def vouchers(actor: Actor = Depends(need("vouchers.view"))):
    show = "vouchers.edit" in ROLES[actor.staff.role]
    # A revoked voucher is finished, so it is only in the reports.
    us = actor.db.scalars(select(User).where(User.kind == "guest", User.voucher.has(Voucher.revoked_at.is_(None))).order_by(User.id.desc()).limit(200)
                          .options(selectinload(User.voucher), selectinload(User.devices)))
    return [voucher_out(u, decrypt(u.password_enc, "wifi") if show else None) for u in us]


@router.post("/vouchers", status_code=201, tags=["vouchers"])
def voucher_add(b: VoucherIn, actor: Actor = Depends(need("vouchers.edit"))):
    out = []
    for _ in range(b.count):
        pw = random_code(8)
        while actor.db.scalar(select(User.id).where(User.username == (name := "guest-" + random_code(5)))):
            pass
        u = User(kind="guest", username=name, full_name=b.guest_name or "Guest", status="active",
                 password_enc=encrypt(pw, "wifi"), device_limit=b.device_limit)
        u.voucher = Voucher(valid_minutes=b.valid_minutes, guest_name=b.guest_name, sponsor=b.sponsor)
        actor.db.add(u)
        actor.db.flush()
        out.append(voucher_out(u, pw))
    actor.log(f"Created {b.count} voucher{'s' if b.count > 1 else ''}", "Guest Wi-Fi",
              usernames=[o["username"] for o in out], valid_minutes=b.valid_minutes)
    actor.db.commit()
    return out


class RenewIn(BaseModel):
    valid_minutes: int = Field(ge=30, le=43200)


@router.post("/vouchers/{uid}/renew", tags=["vouchers"])
def voucher_renew(uid: int, b: RenewIn, actor: Actor = Depends(need("vouchers.edit"))):
    """More time on the same username, password and phone: from now if it has ended, else after the time that is left."""
    u = actor.db.scalar(select(User).where(User.id == uid, User.kind == "guest").with_for_update(of=User))
    if not u:
        raise HTTPException(404, "Voucher not found")
    if u.voucher.revoked_at:
        raise HTTPException(409, "This voucher was revoked. Create a new one.")
    if not u.voucher.first_used_at:
        raise HTTPException(409, "This voucher is not used yet. Its time starts when the guest first connects.")
    u.expires_at = max(utcnow(), u.expires_at) + timedelta(minutes=b.valid_minutes)
    u.voucher.valid_minutes = b.valid_minutes
    actor.log("Renewed voucher", u.username, valid_minutes=b.valid_minutes)
    actor.db.commit()
    return voucher_out(u, None)


@router.post("/vouchers/{uid}/revoke", tags=["vouchers"])
def voucher_revoke(uid: int, actor: Actor = Depends(need("vouchers.edit"))):
    u = actor.db.scalar(select(User).where(User.id == uid, User.kind == "guest"))
    if not u:
        raise HTTPException(404, "Voucher not found")
    u.voucher.revoked_at = u.voucher.revoked_at or utcnow()
    actor.log("Revoked voucher", u.username)
    actor.db.commit()
    drop = sessions.drop_user(actor.db, uid, "Voucher revoked")
    actor.db.commit()
    return voucher_out(u, None) | {"warning": drop["error"]}


# ---- Overview ----

@router.get("/overview", tags=["overview"])
def overview(actor: Actor = Depends(need("usage.view"))):
    db, now, today = actor.db, utcnow(), local_day()
    start = day_start(today)
    spans = db.execute(select(WifiSession.started_at, WifiSession.ended_at).where(
        (WifiSession.ended_at.is_(None)) | (WifiSession.ended_at > start))).all()
    step, points, t = timedelta(minutes=30), [], start
    while t < now:
        points.append({"at": t, "online": sum(a <= t and (e is None or e > t) for a, e in spans)})
        t += step
    online = sum(e is None for _, e in spans)
    points.append({"at": now, "online": online})
    since = today - timedelta(days=6)
    per = dict(db.execute(select(UsageDaily.day, func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes))
                          .where(UsageDaily.day >= since).group_by(UsageDaily.day)).all())
    users = list(db.scalars(select(User).where(User.deleted_at.is_(None)).options(selectinload(User.voucher))))
    st = [(u.kind, policy.state(u, now)) for u in users]
    by_id, used = {u.id: u for u in users}, today_usage(db)
    top = sorted(((by_id[i], b) for i, b in used.items() if i in by_id), key=lambda x: -x[1])[:5]
    fails = db.scalars(select(LoginEvent).where(LoginEvent.ok.is_(False), LoginEvent.at >= start,
                                                LoginEvent.removed_at.is_(None))
                       .order_by(LoginEvent.id.desc()).limit(5))
    return {"at": now, "online": online, "users": sum(k == "user" for k, _ in st), "points": points,
            "used_today": int(per.get(today, 0)),
            "devices": db.scalar(select(func.count()).select_from(Device).where(Device.guest.is_(False),
                                                                                Device.blocked.is_(False))),
            "blocked_or_expired": sum(k == "user" and s != "active" for k, s in st),
            "guests_active": sum(k == "guest" and s == "active" for k, s in st),
            "days": [{"day": d, "bytes": int(per.get(d, 0))} for d in (since + timedelta(days=i) for i in range(7))],
            "top": [{"id": u.id, "full_name": u.full_name, "bytes": int(b)} for u, b in top],
            "refused": [{"username": f.username, "reason": f.reason, "at": f.at} for f in fails]}


# ---- Data analytics ----

def _used(start: datetime, end: datetime, uid: int | None):
    """Data used between two times. Whole days come from the daily totals, the rest from the 10-minute parts."""
    now, tz = utcnow(), settings().tz
    a = local_day(start) if start <= day_start(local_day(start)) else local_day(start) + timedelta(days=1)
    b = local_day(end) if end >= min(day_end(local_day(end)), now - timedelta(minutes=2)) else local_day(end) - timedelta(days=1)
    parts = [UsagePart.at >= start.astimezone(tz).replace(minute=start.astimezone(tz).minute // 10 * 10, second=0, microsecond=0),
             UsagePart.at < end]
    if a <= b:
        parts.append((UsagePart.at < day_start(a)) | (UsagePart.at > day_end(b)))
    one, two = (([t.user_id == uid] if uid else []) for t in (UsageDaily, UsagePart))
    return union_all(
        select(UsageDaily.user_id, UsageDaily.day, UsageDaily.up_bytes, UsageDaily.down_bytes).where(
            UsageDaily.day.between(a, b), *one),
        select(UsagePart.user_id, cast(func.timezone(str(tz), UsagePart.at), Date), UsagePart.up_bytes,
               UsagePart.down_bytes).where(*parts, *two)).subquery()


def _points(db, start: datetime, end: datetime, uid: int | None, used) -> tuple[str, list[dict]]:
    """The chart: every 10 minutes, every hour or every day, whichever suits the length."""
    long, tz = end - start, settings().tz
    if long > timedelta(hours=49):
        per = dict(db.execute(select(used.c.day, func.sum(used.c.up_bytes + used.c.down_bytes)).group_by(used.c.day)).all())
        first = local_day(start)
        return "day", [{"at": day_start(d), "bytes": int(per.get(d, 0))}
                       for d in (first + timedelta(days=i) for i in range((local_day(end) - first).days + 1))]
    kind, step = ("part", timedelta(minutes=10)) if long <= timedelta(hours=3) else ("hour", timedelta(hours=1))
    floor = lambda t: (t := t.astimezone(tz)).replace(minute=t.minute // 10 * 10 if kind == "part" else 0, second=0, microsecond=0)
    q = select(UsagePart.at, UsagePart.up_bytes + UsagePart.down_bytes).where(UsagePart.at >= floor(start), UsagePart.at < end)
    per = Counter()
    for at, n in db.execute(q.where(UsagePart.user_id == uid) if uid else q):
        per[floor(at)] += n
    out, t = [], floor(start)
    while t < end:
        out.append({"at": t, "bytes": int(per[t])})
        t += step
    return kind, out


def _busy_hours(db, start, end) -> list[float]:
    """How many different people were online in each hour of the day, as an average of the days with anyone online."""
    tz, seen = settings().tz, set()
    for uid, a, b in db.execute(select(WifiSession.user_id, WifiSession.started_at, WifiSession.ended_at).where(
            WifiSession.user_id.is_not(None), WifiSession.started_at < end,
            (WifiSession.ended_at.is_(None)) | (WifiSession.ended_at > start))):
        t, stop = max(a, start).astimezone(tz).replace(minute=0, second=0, microsecond=0), min(b or end, end)
        while t < stop:
            seen.add((uid, t.date(), t.hour))
            t += timedelta(hours=1)
    days = len({d for _, d, _ in seen}) or 1
    out = [0] * 24
    for _, _, h in seen:
        out[h] += 1
    return [round(n / days, 1) for n in out]


def _top_sites(db, start, end) -> list[dict]:
    since = SiteUse.hour > start - timedelta(hours=1), SiteUse.hour <= end
    parts = func.sum(func.bit_count(SiteUse.parts.op("::")(text("bit(32)"))))
    top = list(db.scalars(select(SiteUse.site).where(*since).group_by(SiteUse.site).order_by(parts.desc()).limit(10)))
    per: dict[str, dict[int, list]] = {x: {} for x in top}
    for site, uid, hour, p in db.execute(select(SiteUse.site, SiteUse.user_id, SiteUse.hour, SiteUse.parts).where(
            *since, SiteUse.site.in_(top))):
        per[site].setdefault(uid, []).append((hour, p))
    out = [{"name": sites.name_of(x), "users": len(us), "minutes": sum(sites.minutes(r, start, end)[0] for r in us.values())}
           for x, us in per.items()]
    return sorted(out, key=lambda x: -x["minutes"])


@router.get("/analytics", tags=["usage"])
def analytics(start: datetime, end: datetime, user: int | None = None, actor: Actor = Depends(need("usage.view"))):
    db, end = actor.db, min(end, utcnow()) if end.tzinfo else end
    if not (start.tzinfo and end.tzinfo) or not timedelta() < end - start <= timedelta(days=181):
        raise HTTPException(422, {"start": "Choose a time of up to 180 days, from the earlier to the later."})
    if user:
        get_user(db, user)
    used, old = _used(start, end, user), _used(start - (end - start), start, user)
    both = used.c.up_bytes + used.c.down_bytes
    up, down, people = db.execute(select(func.sum(used.c.up_bytes), func.sum(used.c.down_bytes),
                                         func.count(used.c.user_id.distinct()).filter(both > 0))).one()
    kind, points = _points(db, start, end, user, used)
    out = {"up": int(up or 0), "down": int(down or 0), "people": people, "step": kind, "points": points,
           "before": int(db.scalar(select(func.sum(old.c.up_bytes + old.c.down_bytes))) or 0),
           "users": [], "departments": [], "hours": [], "sites": None}
    if user:
        return out
    group = case((User.kind == "guest", "Guests"), else_=User.department)
    by = lambda *c: db.execute(select(*c, func.sum(both)).join(used, User.id == used.c.user_id).group_by(*c).having(
        func.sum(both) > 0).order_by(func.sum(both).desc()).limit(10)).all()
    out["users"] = [{"id": i, "guest": k == "guest", "name": name, "bytes": int(b)} for i, k, name, b in by(
        User.id, User.kind, User.full_name)]
    out["departments"] = [{"name": name or "No department", "bytes": int(b)} for name, b in by(group)]
    if kind == "day":
        out["hours"] = _busy_hours(db, start, end)
    if "users.block" in ROLES[actor.staff.role]:  # the same people who may see the sites of one user
        out["sites"] = _top_sites(db, start, end)
    return out
