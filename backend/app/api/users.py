import io
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .. import policy, sessions, sites
from ..deps import ROLES, Actor, need
from ..models import Device, LoginEvent, SiteBlock, SiteUse, UsageDaily, User, WebSession, WifiSession
from ..security import decrypt, encrypt
from ..util import Day, day_end, day_start, local_day, norm_mac, printable, private_mac, utcnow

router = APIRouter(tags=["users"])
USERNAME = r"^[a-z0-9._-]{3,32}$"


class UserIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    username: str = Field(pattern=USERNAME)
    password: str | None = Field(None, min_length=8, max_length=64)
    team: str = Field("", max_length=80)
    department: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=300)
    mac: str | None = None
    device_label: str = Field("", max_length=80)
    device_limit: int = Field(1, ge=1, le=10)
    starts_on: Day | None = None
    expires_on: Day | None = None

    @field_validator("full_name", "team", "department", "description", mode="before")
    @classmethod
    def strip(cls, v):
        return printable(v).strip() if isinstance(v, str) else v

    @field_validator("username", mode="before")
    @classmethod
    def lower(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("password")
    @classmethod
    def printable(cls, v):
        if v is not None and not v.isprintable():
            raise ValueError("Use ordinary letters, numbers and signs.")
        return v

    @field_validator("mac")
    @classmethod
    def macs(cls, v):
        return norm_mac(v) if v else None


class UserNew(UserIn):
    password: str = Field(min_length=8, max_length=64)
    mac: str

    @field_validator("password", mode="before")
    @classmethod
    def given(cls, v):
        return v or ""

    @field_validator("mac", mode="before")
    @classmethod
    def mac_given(cls, v):
        if not v:
            raise ValueError("Enter the MAC address.")
        return v


def get_user(db: Session, uid: int, lock: bool = False) -> User:
    q = select(User).where(User.id == uid, User.kind == "user", User.deleted_at.is_(None))
    u = db.scalar(q.with_for_update(of=User) if lock else q)
    if not u:
        raise HTTPException(404, "User not found")
    return u


def today_usage(db: Session) -> dict[int, int]:
    return dict(db.execute(select(UsageDaily.user_id, func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes))
                           .where(UsageDaily.day == local_day()).group_by(UsageDaily.user_id)).all())


def user_out(u: User, used: int = 0, online: bool = False) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "team": u.team,
            "department": u.department, "description": u.description, "status": policy.state(u),
            "device_limit": u.device_limit,
            "starts_on": local_day(u.starts_at) if u.starts_at else None,
            "expires_on": local_day(u.expires_at) if u.expires_at else None, "used_today": int(used),
            "online": online, "devices": [device_out(d) for d in u.devices]}


def device_out(d: Device) -> dict:
    return {"id": d.id, "mac": d.mac, "label": d.label, "blocked": d.blocked, "private_mac": private_mac(d.mac),
            "last_seen_at": d.last_seen_at}


def _taken(db: Session, b: UserIn, uid: int | None = None, device_id: int | None = None) -> dict:
    err = {}
    if db.scalar(select(User.id).where(User.username == b.username, User.id != (uid or 0))):
        err["username"] = "This username is already taken."
    if b.mac and (o := db.scalar(select(Device).where(Device.mac == b.mac, Device.guest.is_(False),
                                                      Device.id != (device_id or 0)))):
        if o.user_id != uid or device_id:
            err["mac"] = f"This MAC already belongs to {o.user.full_name}."
    if b.starts_on and b.expires_on and b.starts_on > b.expires_on:
        err["expires_on"] = "The expiry date is before the start date."
    return err


FIELDS = ("full_name", "username", "team", "department", "description", "device_limit")


def _apply(u: User, b: UserIn) -> None:
    for f in FIELDS:
        setattr(u, f, getattr(b, f))
    u.starts_at = day_start(b.starts_on) if b.starts_on else None
    u.expires_at = day_end(b.expires_on) if b.expires_on else None


def create(db: Session, b: UserIn) -> User:
    u = User(kind="user", status="active", password_enc=encrypt(b.password, "wifi"))
    _apply(u, b)
    if b.mac:
        u.devices.append(Device(mac=b.mac, label=b.device_label))
    db.add(u)
    db.flush()
    return u


def save(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Someone else just used the same username or MAC. Reload and try again.") from None


@router.get("/users")
def user_list(actor: Actor = Depends(need("users.view")), q: str = "", status: str = "", department: str = "",
              sort: str = Query("name", pattern="^(name|used|created)$"), page: int = Query(1, ge=1),
              size: int = Query(50, ge=1, le=200)):
    db, now = actor.db, utcnow()
    used = (select(UsageDaily.user_id, func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes).label("b"))
            .where(UsageDaily.day == local_day()).group_by(UsageDaily.user_id).subquery())
    s = (select(User, func.coalesce(used.c.b, 0)).outerjoin(used, used.c.user_id == User.id)
         .where(User.kind == "user", User.deleted_at.is_(None)))
    if q.strip():
        like = "%" + q.strip().lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        bare = like.replace(":", "").replace("-", "").upper()
        cols = (User.full_name, User.username, User.team, User.department, User.description)
        s = s.where(or_(*(func.lower(c).like(like) for c in cols), User.devices.any(or_(
            func.lower(Device.mac).like(like), func.replace(Device.mac, ":", "").like(bare)))))
    expired = User.expires_at.is_not(None) & (User.expires_at <= now)
    if status == "blocked":
        s = s.where(User.status == "blocked")
    elif status == "expired":
        s = s.where(User.status == "active", expired)
    elif status == "active":
        s = s.where(User.status == "active", or_(User.expires_at.is_(None), User.expires_at > now))
    elif status in ("online", "offline"):
        on = select(WifiSession.user_id).where(WifiSession.ended_at.is_(None), WifiSession.user_id.is_not(None))
        s = s.where(User.status == "active", or_(User.expires_at.is_(None), User.expires_at > now),
                    User.id.in_(on) if status == "online" else User.id.not_in(on))
    if department:
        s = s.where(User.department == department)
    total = db.scalar(select(func.count()).select_from(s.subquery()))
    order = {"name": func.lower(User.full_name), "used": func.coalesce(used.c.b, 0).desc(),
             "created": User.created_at.desc()}[sort]
    rows = db.execute(s.options(selectinload(User.devices), selectinload(User.voucher)).order_by(order, User.id)
                      .limit(size).offset((page - 1) * size)).all()
    on = set(db.scalars(select(WifiSession.user_id).where(WifiSession.ended_at.is_(None))))
    return {"total": total, "items": [user_out(u, b, u.id in on) for u, b in rows]}


@router.get("/users/options")
def options(actor: Actor = Depends(need("users.view"))):
    base = select(User).where(User.kind == "user", User.deleted_at.is_(None)).subquery()
    get = lambda c: list(actor.db.scalars(select(c).distinct().where(c != "").order_by(c)))
    return {"teams": get(base.c.team), "departments": get(base.c.department)}


@router.get("/users/counts")
def counts(actor: Actor = Depends(need("users.view"))):
    """How many users there are of each kind, for the filters beside the table."""
    db, now = actor.db, utcnow()
    on = set(db.scalars(select(WifiSession.user_id).where(WifiSession.ended_at.is_(None))))
    status, departments = dict.fromkeys(("online", "offline", "blocked", "expired"), 0), {}
    for uid, st, end, dep in db.execute(select(User.id, User.status, User.expires_at, User.department)
                                        .where(User.kind == "user", User.deleted_at.is_(None))):
        kind = "blocked" if st == "blocked" else "expired" if end and end <= now else "online" if uid in on else "offline"
        status[kind] += 1
        departments[dep] = departments.get(dep, 0) + 1
    return {"total": sum(status.values()), "status": status,
            "departments": [{"name": d, "count": departments[d]} for d in sorted(departments, key=str.lower)]}


@router.post("/users", status_code=201)
def user_add(b: UserNew, actor: Actor = Depends(need("users.edit"))):
    if err := _taken(actor.db, b):
        raise HTTPException(422, err)
    u = create(actor.db, b)
    actor.log("Added user", u.username, mac=b.mac)
    save(actor.db)
    return user_out(u)


@router.get("/users/{uid}")
def user_get(uid: int, actor: Actor = Depends(need("users.view"))):
    db, u = actor.db, get_user(actor.db, uid)
    since = local_day() - timedelta(days=6)
    per = dict(db.execute(select(UsageDaily.day, func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes))
                          .where(UsageDaily.user_id == uid, UsageDaily.day >= since).group_by(UsageDaily.day)).all())
    days = [since + timedelta(days=i) for i in range(7)]
    logins = db.scalars(select(LoginEvent).where(LoginEvent.user_id == uid, LoginEvent.removed_at.is_(None)).order_by(LoginEvent.id.desc()).limit(10))
    return user_out(u, per.get(local_day(), 0), bool(sessions.open_sessions(db, uid))) | {
        "blocked_sites": [x["name"] for x in _blocked(db, uid)],
        "history": [{"day": d, "bytes": int(per.get(d, 0))} for d in days],
        "logins": [{"at": e.at, "ok": e.ok, "reason": e.reason, "mac": e.mac} for e in logins]}


@router.put("/users/{uid}")
def user_edit(uid: int, b: UserIn, actor: Actor = Depends(need("users.edit"))):
    db, u = actor.db, get_user(actor.db, uid, lock=True)
    if err := _taken(db, b, uid):
        raise HTTPException(422, err)
    if b.device_limit < len(u.devices):
        raise HTTPException(422, {"device_limit": f"This user already has {len(u.devices)} devices. Remove one first."})
    before = {f: getattr(u, f) for f in FIELDS} | {"expires_at": str(u.expires_at)}
    _apply(u, b)
    after = {f: getattr(u, f) for f in FIELDS} | {"expires_at": str(u.expires_at)}
    changed = {k: [before[k], after[k]] for k in after if before[k] != after[k]}
    if b.password:
        u.password_enc = encrypt(b.password, "wifi")
        db.query(WebSession).filter(WebSession.user_id == uid).delete()
        actor.log("Changed Wi-Fi password", u.username)
    if changed:
        actor.log("Edited user", u.username, changed=changed)
    save(db)
    # A new password or username must reach a phone that is already online.
    drop = sessions.drop_user(db, uid, "Settings changed") if (
        b.password or "username" in changed) else {"error": ""}
    db.commit()
    return user_out(u) | {"warning": drop["error"]}


@router.get("/users/{uid}/password")
def user_password(uid: int, response: Response, actor: Actor = Depends(need("users.password"))):
    u = get_user(actor.db, uid)
    actor.log("Viewed Wi-Fi password", u.username)
    actor.db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"password": decrypt(u.password_enc, "wifi")}


class StatusIn(BaseModel):
    status: str = Field(pattern="^(active|blocked)$")
    expires_on: Day | None = None


@router.post("/users/{uid}/status")
def user_status(uid: int, b: StatusIn, actor: Actor = Depends(need("users.block"))):
    db, u = actor.db, get_user(actor.db, uid, lock=True)
    was = policy.state(u)
    u.status = b.status
    if b.status == "active" and was == "expired":  # renewing: use the new date, or no expiry
        if b.expires_on and b.expires_on < local_day():
            raise HTTPException(422, {"expires_on": "Choose today or a later date."})
        u.expires_at = day_end(b.expires_on) if b.expires_on else None
    actor.log("Blocked user" if b.status == "blocked" else "Made user active", u.username, was=was)
    if b.status == "blocked":
        db.query(WebSession).filter(WebSession.user_id == uid).delete()
    db.commit()
    drop = sessions.drop_user(db, uid, "Account blocked") if b.status == "blocked" else {"error": ""}
    db.commit()
    return user_out(u) | {"warning": drop["error"]}


@router.delete("/users/{uid}")
def user_delete(uid: int, actor: Actor = Depends(need("users.delete"))):
    """The name and MAC become free again; past usage and logs stay."""
    db, u = actor.db, get_user(actor.db, uid, lock=True)
    name = u.username
    drop = sessions.drop_user(db, uid, "User removed")
    u.deleted_at, u.status, u.username = utcnow(), "blocked", f"{name[:40]}~{u.id}"
    macs = [d.mac for d in u.devices]
    for d in list(u.devices):
        db.delete(d)
    db.query(WebSession).filter(WebSession.user_id == uid).delete()
    db.query(SiteBlock).filter(SiteBlock.user_id == uid).delete()
    db.query(SiteUse).filter(SiteUse.user_id == uid).delete()
    actor.log("Removed user", name, macs=macs)
    db.commit()
    return {"ok": True, "warning": drop["error"]}


# ---- Blocked sites ----

class SiteIn(BaseModel):
    site: str = Field(max_length=300)
    blocked: bool

    @field_validator("site")
    @classmethod
    def name(cls, v):
        return sites.clean(v)


def _blocked(db: Session, uid: int) -> list[dict]:
    return [{"site": x, "name": sites.name_of(x)} for x in db.scalars(
        select(SiteBlock.site).where(SiteBlock.user_id == uid).order_by(SiteBlock.site))]


@router.get("/users/{uid}/sites")
def sites_used(uid: int, start: datetime, end: datetime, actor: Actor = Depends(need("users.block"))):
    """What this user opened on the Wi-Fi between two times, and about how long."""
    if not (start.tzinfo and end.tzinfo):
        raise HTTPException(422, {"start": "Give the time zone too."})
    db, u, now = actor.db, get_user(actor.db, uid), utcnow()
    start, end = max(start, now - timedelta(days=sites.KEEP_DAYS)), min(end, now)
    if start >= end:
        raise HTTPException(422, {"end": f"Choose a time in the last {sites.KEEP_DAYS} days, from the earlier to the later."})
    hours: dict[str, list] = {}
    for site, hour, parts in db.execute(select(SiteUse.site, SiteUse.hour, SiteUse.parts).where(
            SiteUse.user_id == u.id, SiteUse.hour > start - timedelta(hours=1), SiteUse.hour <= end)):
        hours.setdefault(site, []).append((hour, parts))
    out = []
    for site, rows in hours.items():
        m, last = sites.minutes(rows, start, end)
        if m:
            out.append({"site": site, "name": sites.name_of(site), "minutes": m, "last_at": last})
    spans = db.execute(select(WifiSession.started_at, WifiSession.ended_at).where(
        WifiSession.user_id == uid, WifiSession.started_at < end,
        or_(WifiSession.ended_at.is_(None), WifiSession.ended_at > start)).order_by(WifiSession.started_at)).all()
    online, upto = timedelta(), start  # two phones at the same time count once
    for a, b in spans:
        a, b = max(a, upto), min(b or now, end)
        if b > a:
            online, upto = online + (b - a), b
    return {"online_minutes": int(online.total_seconds() // 60), "blocked": _blocked(db, uid), "sites": sorted(out, key=lambda x: (-x["minutes"], x["name"]))}


@router.get("/blocked-sites")
def blocked_sites(actor: Actor = Depends(need("users.block"))):
    """Every block, of all users."""
    q = select(User.id, User.full_name, User.username, SiteBlock.site).join(User, User.id == SiteBlock.user_id).where(
        User.deleted_at.is_(None)).order_by(func.lower(User.full_name), User.id, SiteBlock.site)
    return [{"user_id": i, "full_name": f, "username": n, "site": s, "name": sites.name_of(s)}
            for i, f, n, s in actor.db.execute(q)]


@router.post("/users/{uid}/sites")
def site_block(uid: int, b: SiteIn, actor: Actor = Depends(need("users.block"))):
    db, u = actor.db, get_user(actor.db, uid, lock=True)
    was = db.get(SiteBlock, (uid, b.site))
    if b.blocked and not was:
        db.add(SiteBlock(user_id=uid, site=b.site))
    elif was and not b.blocked:
        db.delete(was)
    if bool(was) != b.blocked:
        actor.log("Blocked site" if b.blocked else "Allowed site", u.username, site=sites.name_of(b.site))
    db.commit()
    return {"blocked": _blocked(db, uid)}


# ---- Devices ----

class DeviceIn(BaseModel):
    mac: str
    label: str = Field("", max_length=80)

    @field_validator("mac")
    @classmethod
    def m(cls, v):
        return norm_mac(v)


def _mac_free(db: Session, mac: str, device_id: int = 0) -> None:
    if o := db.scalar(select(Device).where(Device.mac == mac, Device.guest.is_(False), Device.id != device_id)):
        raise HTTPException(422, {"mac": f"This MAC already belongs to {o.user.full_name}."})


def _device(db: Session, did: int) -> Device:
    d = db.scalar(select(Device).where(Device.id == did, Device.guest.is_(False)))
    if not d:
        raise HTTPException(404, "Device not found")
    return d


def _drop_mac(db: Session, mac: str, why: str) -> str:
    bad = ""
    for s in sessions.open_sessions(db):
        if s.mac == mac and not (r := sessions.drop(db, s, why)).ok and not r.gone:
            bad = r.message
    return bad


@router.post("/users/{uid}/devices", status_code=201)
def device_add(uid: int, b: DeviceIn, actor: Actor = Depends(need("devices.edit"))):
    u = get_user(actor.db, uid, lock=True)
    if len(u.devices) >= u.device_limit:
        raise HTTPException(422, {"mac": f"This user may have {u.device_limit} device(s). Raise the limit first."})
    _mac_free(actor.db, b.mac)
    d = Device(user_id=uid, mac=b.mac, label=b.label.strip())
    actor.db.add(d)
    actor.log("Added device", u.username, mac=b.mac)
    save(actor.db)
    return device_out(d)


@router.put("/devices/{did}")
def device_edit(did: int, b: DeviceIn, actor: Actor = Depends(need("devices.edit"))):
    db, d = actor.db, _device(actor.db, did)
    old = d.mac
    _mac_free(db, b.mac, did)
    d.mac, d.label = b.mac, b.label.strip()
    actor.log("Changed MAC address" if old != b.mac else "Renamed device", d.user.username, before=old, after=b.mac)
    save(db)
    warn = _drop_mac(db, old, "MAC address changed") if old != b.mac else ""
    db.commit()
    return device_out(d) | {"warning": warn}


class BlockIn(BaseModel):
    blocked: bool


@router.post("/devices/{did}/block")
def device_block(did: int, b: BlockIn, actor: Actor = Depends(need("devices.edit"))):
    db, d = actor.db, _device(actor.db, did)
    d.blocked = b.blocked
    actor.log("Blocked device" if b.blocked else "Allowed device", d.user.username, mac=d.mac)
    db.commit()
    warn = _drop_mac(db, d.mac, "Device blocked") if b.blocked else ""
    db.commit()
    return device_out(d) | {"warning": warn}


@router.delete("/devices/{did}")
def device_delete(did: int, actor: Actor = Depends(need("devices.edit"))):
    db, d = actor.db, _device(actor.db, did)
    mac = d.mac
    actor.log("Removed device", d.user.username, mac=mac)
    db.delete(d)
    db.commit()
    warn = _drop_mac(db, mac, "Device removed")
    db.commit()
    return {"ok": True, "warning": warn}


# ---- Excel import ----

COLUMNS = ["Full name", "Username", "Password", "Team", "Department", "Description", "MAC address",
           "Expiry date"]


@router.get("/users-import/template")
def template(actor: Actor = Depends(need("users.import"))):
    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    ws.append(COLUMNS)
    for i, w in enumerate([24, 20, 18, 18, 18, 30, 20, 14]):
        ws.column_dimensions[chr(65 + i)].width = w
    for row in ws.iter_rows(min_row=2, max_row=1001):  # text, so Excel does not reshape MACs and passwords
        for c in (row[1], row[2], row[6]):
            c.number_format = "@"
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=wifi-users-template.xlsx"})


@router.get("/users-export")
def export(passwords: bool = False, actor: Actor = Depends(need("reports.export"))):
    """Every user, in the columns of the import template. Passwords are for Admin only, and always audited."""
    if passwords and "users.export_passwords" not in ROLES[actor.staff.role]:
        raise HTTPException(403, "Your role does not allow this")
    rows = actor.db.scalars(select(User).where(User.kind == "user", User.deleted_at.is_(None))
                            .order_by(User.full_name).options(selectinload(User.devices))).all()
    head = [c for c in COLUMNS if passwords or c != "Password"] + ["Status"]
    wb = Workbook()
    ws = wb.active
    ws.title, ws.freeze_panes = "Users", "A2"
    ws.append(head)
    for i, c in enumerate(head, 1):
        ws.cell(1, i).font = Font(bold=True)
        ws.column_dimensions[get_column_letter(i)].width = 22
    for n, u in enumerate(rows, 2):
        line = {"Full name": u.full_name, "Username": u.username, "Team": u.team, "Department": u.department,
                "Description": u.description, "MAC address": ", ".join(d.mac for d in u.devices),
                "Expiry date": local_day(u.expires_at).isoformat() if u.expires_at else "",
                "Status": policy.state(u).title()}
        if passwords:
            line["Password"] = decrypt(u.password_enc, "wifi")
        for i, c in enumerate(head, 1):
            cell = ws.cell(n, i, printable(line[c]) if isinstance(line[c], str) else line[c])
            if isinstance(line[c], str):  # plain text, so a value starting with = never runs as a formula
                cell.data_type, cell.number_format = "s", "@"
    out = io.BytesIO()
    wb.save(out)
    actor.log("Exported users with Wi-Fi passwords" if passwords else "Exported users", rows=len(rows))
    actor.db.commit()
    name = "wifi-users-with-passwords" if passwords else "wifi-users"
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={name}-{local_day()}.xlsx"})


def _text(v) -> str:
    if v is None:
        return ""
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v).strip()


MESSAGES = {"full_name": "Full name is missing", "username": "Username needs 3 to 32 letters, numbers, dots or dashes",
            "password": "Password needs 8 to 64 ordinary characters", "department": "Department is missing",
            "mac": "MAC address is not right", "expires_on": "Expiry date is not right"}


@router.post("/users-import")
def user_import(file: UploadFile, commit: bool = False, actor: Actor = Depends(need("users.import"))):
    """All or nothing: with any wrong row, nothing is added."""
    db, data = actor.db, file.file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "The file is larger than 5 MB")
    try:
        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        rows = list(ws.iter_rows(values_only=True, max_row=5002, max_col=len(COLUMNS)))
    except Exception:  # openpyxl raises many kinds for a broken file
        raise HTTPException(422, "This is not an Excel (.xlsx) file") from None
    if len(rows) > 5001:
        raise HTTPException(422, "The file has more than 5000 users. Split it into smaller files.")
    if not rows or [_text(c).lower() for c in rows[0]] != [c.lower() for c in COLUMNS]:
        raise HTTPException(422, "The first row does not match the template. Download the template and use it.")
    seen: dict[str, dict[str, int]] = {"username": {}, "mac": {}}
    good, errors = [], []
    for n, row in enumerate(rows[1:], 2):
        r = list(row) + [None] * (len(COLUMNS) - len(row))
        if not any(_text(c) for c in r):
            continue
        bad = []
        exp = r[7].date() if hasattr(r[7], "date") else (_text(r[7]) or None)
        try:
            b = UserIn(full_name=_text(r[0]), username=_text(r[1]), password=_text(r[2]), team=_text(r[3]),
                       department=_text(r[4]), description=_text(r[5]), mac=_text(r[6]) or None, expires_on=exp)
        except ValidationError as e:
            errors.append({"row": n, "errors": sorted({MESSAGES.get(str(x["loc"][0]), "Value is not right")
                                                       for x in e.errors()})})
            continue
        if not b.mac:
            bad.append("MAC address is missing")
        for k, name in (("username", "Username"), ("mac", "MAC address")):
            v = getattr(b, k)
            if v and v in seen[k]:
                bad.append(f"{name} is also in row {seen[k][v]}")
            elif v:
                seen[k][v] = n
        bad += _taken(db, b).values()
        if bad:
            errors.append({"row": n, "errors": bad})
        else:
            good.append(b)
    done = 0
    if commit and good and not errors:
        for b in good:
            create(db, b)
            actor.log("Added user", b.username, mac=b.mac, source="Excel")
        done = len(good)
        save(db)
    return {"ready": len(good), "errors": errors, "added": done,
            "preview": [{"full_name": b.full_name, "username": b.username, "department": b.department, "mac": b.mac}
                        for b in good[:20]]}
