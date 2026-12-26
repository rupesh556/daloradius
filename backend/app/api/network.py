"""Live sessions, speed plans, site control, vouchers and the overview."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from .. import policy, sessions
from ..catalog import APPS, DNS_ONLY, OTHER, name_of, site_of
from ..deps import ROLES, Actor, need
from ..models import (Device, LoginEvent, Plan, ServiceStatus, SiteBlock, SiteUsage, UsageDaily, User, Voucher,
                      WifiSession)
from ..security import decrypt, encrypt, random_code
from ..util import day_start, local_day, norm_domain, utcnow
from .users import get_user, today_usage

router = APIRouter()
STALE = timedelta(minutes=15)
NOW = timedelta(minutes=2)


# ---- Live sessions ----

@router.get("/sessions", tags=["sessions"])
def live(actor: Actor = Depends(need("sessions.view")), q: str = ""):
    db, now = actor.db, utcnow()
    rows = sessions.open_sessions(db)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({s.user_id for s in rows})))}
    used, today = today_usage(db), local_day()
    sites: dict[int, SiteUsage] = {}
    for x in db.scalars(select(SiteUsage).where(SiteUsage.day == today, SiteUsage.site != OTHER,
                                                SiteUsage.last_minute > now - NOW).order_by(SiteUsage.last_minute,
                                                                                            SiteUsage.bytes)):
        sites[x.user_id] = x
    out = []
    for s in rows:
        u, x = users.get(s.user_id), sites.get(s.user_id)
        if q and q.lower() not in f"{s.username} {u.full_name if u else ''} {s.mac} {s.mac.replace(':', '')}".lower():
            continue
        out.append({"id": s.id, "user_id": s.user_id, "username": s.username, "full_name": u.full_name if u else s.username,
                    "guest": bool(u and u.kind == "guest"), "mac": s.mac, "ip": s.ip, "ap": s.ap, "ssid": s.ssid,
                    "started_at": s.started_at, "updated_at": s.updated_at, "stale": s.updated_at < now - STALE,
                    "session_bytes": s.up_bytes + s.down_bytes, "used_today": int(used.get(s.user_id, 0)),
                    "app": {"site": x.site, "name": name_of(x.site), "minutes": x.active_minutes} if x else None})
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


# ---- Speed plans and data limits ----

class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    down_kbps: int = Field(0, ge=0, le=10_000_000)
    up_kbps: int = Field(0, ge=0, le=10_000_000)
    aruba_role: str = Field("", max_length=60, pattern=r"^[A-Za-z0-9_-]*$")


@router.get("/plans", tags=["plans"])
def plans(actor: Actor = Depends(need("users.view"))):
    n = dict(actor.db.execute(select(User.plan_id, func.count()).where(User.deleted_at.is_(None), User.kind == "user")
                              .group_by(User.plan_id)).all())
    return [{"id": p.id, "name": p.name, "down_kbps": p.down_kbps, "up_kbps": p.up_kbps, "aruba_role": p.aruba_role,
             "users": n.get(p.id, 0)} for p in actor.db.scalars(select(Plan).order_by(Plan.id))]


def _plan(db: Session, b: PlanIn, pid: int = 0) -> None:
    if db.scalar(select(Plan.id).where(func.lower(Plan.name) == b.name.lower(), Plan.id != pid)):
        raise HTTPException(422, {"name": "A plan with this name exists."})
    if (b.down_kbps or b.up_kbps) and not b.aruba_role:
        raise HTTPException(422, {"aruba_role": "Aruba needs a role name to apply the speed, such as wifi-10m."})


@router.post("/plans", status_code=201, tags=["plans"])
def plan_add(b: PlanIn, actor: Actor = Depends(need("plans.edit"))):
    _plan(actor.db, b)
    p = Plan(**b.model_dump())
    actor.db.add(p)
    actor.log("Added speed plan", b.name, **b.model_dump())
    actor.db.commit()
    return {"id": p.id}


@router.put("/plans/{pid}", tags=["plans"])
def plan_edit(pid: int, b: PlanIn, actor: Actor = Depends(need("plans.edit"))):
    p = actor.db.get(Plan, pid)
    if not p:
        raise HTTPException(404, "Plan not found")
    _plan(actor.db, b, pid)
    before = {k: getattr(p, k) for k in b.model_dump()}
    for k, v in b.model_dump().items():
        setattr(p, k, v)
    actor.log("Changed speed plan", b.name, before=before, after=b.model_dump())
    actor.db.commit()
    return {"id": p.id}


@router.delete("/plans/{pid}", tags=["plans"])
def plan_delete(pid: int, actor: Actor = Depends(need("plans.edit"))):
    p = actor.db.get(Plan, pid)
    if not p:
        raise HTTPException(404, "Plan not found")
    for u in actor.db.scalars(select(User).where(User.plan_id == pid)):
        if u.deleted_at or (u.kind == "guest" and policy.state(u) in ("expired", "revoked")):
            u.plan_id = None  # finished accounts must not hold a plan for ever
    actor.db.flush()
    if actor.db.scalar(select(func.count()).select_from(User).where(User.plan_id == pid)):
        raise HTTPException(409, "Users still have this plan. Move them to another plan first.")
    actor.log("Removed speed plan", p.name)
    actor.db.delete(p)
    actor.db.commit()
    return {"ok": True}


@router.get("/limits", tags=["plans"])
def limits(actor: Actor = Depends(need("usage.view"))):
    rows = []
    for u in actor.db.scalars(select(User).where(User.quota_mb > 0, User.deleted_at.is_(None))):
        used = policy.quota_used(actor.db, u)
        rows.append({"id": u.id, "full_name": u.full_name, "used": used, "limit": u.quota_mb * 1_000_000,
                     "period": u.quota_period, "action": u.quota_action})
    return sorted(rows, key=lambda r: -r["used"] / r["limit"])[:50]


# ---- Site control ----

@router.get("/sites/users", tags=["sites"])
def site_users(actor: Actor = Depends(need("sites.view")), q: str = ""):
    db, today = actor.db, local_day()
    blocks = dict(db.execute(select(SiteBlock.user_id, func.count()).group_by(SiteBlock.user_id)).all())
    seen: dict[int, list[str]] = {}
    for uid, site in db.execute(select(SiteUsage.user_id, SiteUsage.site).where(SiteUsage.day == today)):
        seen.setdefault(uid, []).append(f"{name_of(site)} {site}")
    out = []
    for u in db.scalars(select(User).where(User.kind == "user", User.deleted_at.is_(None))
                        .order_by(func.lower(User.full_name))):
        hay = f"{u.full_name} {u.username} {u.team} {u.department} {' '.join(seen.get(u.id, []))}".lower()
        if q.lower() in hay:
            out.append({"id": u.id, "full_name": u.full_name, "team": u.team, "department": u.department,
                        "blocked": blocks.get(u.id, 0)})
    return out


def site_report(db: Session, uid: int, days: int = 1) -> dict:
    today = local_day()
    since, now = today - timedelta(days=days - 1), utcnow()
    blocked = set(policy.blocked_sites(db, uid))
    rows = db.execute(select(SiteUsage.site, func.sum(SiteUsage.bytes), func.sum(SiteUsage.active_minutes),
                             func.max(SiteUsage.last_seen_at), func.max(SiteUsage.last_minute))
                      .where(SiteUsage.user_id == uid, SiteUsage.day >= since).group_by(SiteUsage.site)).all()
    total = int(db.scalar(select(func.coalesce(func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes), 0))
                          .where(UsageDaily.user_id == uid, UsageDaily.day >= since)))
    used = [{"site": s, "name": name_of(s), "bytes": int(b), "minutes": int(m), "last_seen_at": seen,
             "active_now": bool(last and last > now - NOW and s not in blocked), "blocked": s in blocked}
            for s, b, m, seen, last in rows if s != OTHER]
    used.sort(key=lambda r: (-r["minutes"], -r["bytes"]))
    other = sum(int(b) for s, b, *_ in rows if s == OTHER)
    known = {r["site"] for r in used}
    # The order must not depend on what is blocked: a row that moves puts another app under the finger.
    rest = [s for s in [*APPS, *sorted(blocked - set(APPS))] if s not in known]
    return {"total_bytes": total, "other_bytes": other, "minutes": sum(r["minutes"] for r in used), "used": used,
            "not_used": [{"site": s, "name": name_of(s), "blocked": s in blocked} for s in rest]}


@router.get("/sites/users/{uid}", tags=["sites"])
def site_user(uid: int, days: int = Query(1, ge=1, le=90), actor: Actor = Depends(need("sites.view"))):
    u = get_user(actor.db, uid)
    st = actor.db.get(ServiceStatus, "Site control")
    live_ = bool(st and st.status == "healthy" and st.checked_at > utcnow() - timedelta(minutes=5))
    return {"id": u.id, "full_name": u.full_name, "collecting": live_,
            "sizes": not (st and st.detail == DNS_ONLY)} | site_report(actor.db, uid, days)


class SiteIn(BaseModel):
    site: str
    blocked: bool

    @field_validator("site")
    @classmethod
    def d(cls, v):
        v = norm_domain(v)
        key = site_of(v)
        return key if key in APPS and v in APPS[key][1] else v


@router.post("/sites/users/{uid}", tags=["sites"])
def site_set(uid: int, b: SiteIn, actor: Actor = Depends(need("sites.edit"))):
    u = get_user(actor.db, uid)
    if b.blocked:
        actor.db.execute(insert(SiteBlock).values(user_id=uid, site=b.site).on_conflict_do_nothing())
    else:
        actor.db.query(SiteBlock).filter_by(user_id=uid, site=b.site).delete()
    actor.log(("Blocked " if b.blocked else "Allowed ") + name_of(b.site)[:60], u.username, site=b.site)
    actor.db.commit()
    return {"site": b.site, "name": name_of(b.site), "blocked": b.blocked}


# ---- Guest vouchers ----

class VoucherIn(BaseModel):
    count: int = Field(1, ge=1, le=100)
    valid_minutes: int = Field(1440, ge=30, le=43200)
    guest_name: str = Field("", max_length=120)
    sponsor: str = Field("", max_length=120)
    plan_id: int | None = None
    quota_mb: int = Field(0, ge=0, le=1_000_000)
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
    us = actor.db.scalars(select(User).where(User.kind == "guest").order_by(User.id.desc()).limit(200)
                          .options(selectinload(User.voucher), selectinload(User.devices)))
    return [voucher_out(u, decrypt(u.password_enc, "wifi") if show else None) for u in us]


@router.post("/vouchers", status_code=201, tags=["vouchers"])
def voucher_add(b: VoucherIn, actor: Actor = Depends(need("vouchers.edit"))):
    if b.plan_id and not actor.db.get(Plan, b.plan_id):
        raise HTTPException(422, {"plan_id": "Choose a plan from the list."})
    out = []
    for _ in range(b.count):
        pw = random_code(8)
        while actor.db.scalar(select(User.id).where(User.username == (name := "guest-" + random_code(5)))):
            pass
        u = User(kind="guest", username=name, full_name=b.guest_name or "Guest", status="active",
                 password_enc=encrypt(pw, "wifi"), plan_id=b.plan_id, quota_mb=b.quota_mb, quota_period="total",
                 quota_action="block", device_limit=b.device_limit)
        u.voucher = Voucher(valid_minutes=b.valid_minutes, guest_name=b.guest_name, sponsor=b.sponsor)
        actor.db.add(u)
        actor.db.flush()
        out.append(voucher_out(u, pw))
    actor.log(f"Created {b.count} voucher{'s' if b.count > 1 else ''}", "Guest Wi-Fi",
              usernames=[o["username"] for o in out], valid_minutes=b.valid_minutes)
    actor.db.commit()
    return out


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
    fails = db.scalars(select(LoginEvent).where(LoginEvent.ok.is_(False), LoginEvent.at >= start)
                       .order_by(LoginEvent.id.desc()).limit(5))
    return {"at": now, "online": online, "users": sum(k == "user" for k, _ in st), "points": points,
            "used_today": int(per.get(today, 0)),
            "devices": db.scalar(select(func.count()).select_from(Device).where(Device.guest.is_(False),
                                                                                Device.blocked.is_(False))),
            "blocked_or_expired": sum(k == "user" and s != "active" for k, s in st),
            "guests_active": sum(k == "guest" and s == "active" for k, s in st),
            "days": [{"day": d, "bytes": int(per.get(d, 0))} for d in (since + timedelta(days=i) for i in range(7))],
            "top": [{"id": u.id, "full_name": u.full_name, "bytes": int(b)} for u, b in top],
            "refused": [{"username": f.username, "reason": f.reason, "at": f.at} for f in fails],
            "services": [{"name": x.name, "status": x.status} for x in
                         db.scalars(select(ServiceStatus).order_by(ServiceStatus.name))]}
