"""Reports, audit log, alerts, access points, health."""
import csv
import io
import ipaddress
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import selectinload

from .. import policy
from ..config import settings
from ..deps import ROLES, Actor, need
from ..models import (Alert, AuditLog, LoginEvent, Nas, ServiceStatus, UsageDaily, User,
                      WifiSession)
from ..security import encrypt
from ..util import Day, day_start, local_day, printable, utcnow

router = APIRouter()
MAX_ROWS = 100_000


# ---- Audit log and alerts ----

@router.get("/audit", tags=["audit"])
def audit_list(actor: Actor = Depends(need("audit.view")), q: str = "", before: int = 0,
               size: int = Query(100, ge=1, le=500)):
    s = select(AuditLog).order_by(AuditLog.id.desc()).limit(size)
    if before:
        s = s.where(AuditLog.id < before)
    if q:
        s = s.where(func.lower(AuditLog.actor + " " + AuditLog.action + " " + AuditLog.target).contains(
            q.lower(), autoescape=True))
    return [{"id": a.id, "at": a.at, "actor": a.actor, "role": a.role, "action": a.action, "target": a.target,
             "ok": a.ok, "ip": a.ip, "detail": a.detail} for a in actor.db.scalars(s)]


@router.get("/logins", tags=["audit"])
def login_list(actor: Actor = Depends(need("users.view")), q: str = "", before: int = 0,
               size: int = Query(100, ge=1, le=500)):
    s = select(LoginEvent, User.full_name).outerjoin(User, User.id == LoginEvent.user_id).where(
        LoginEvent.removed_at.is_(None)).order_by(LoginEvent.id.desc()).limit(size)
    if before:
        s = s.where(LoginEvent.id < before)
    if q := q.strip().lower():
        result = case((LoginEvent.ok, "accepted"), else_=func.lower(LoginEvent.reason))
        s = s.where(or_(*(func.lower(c).contains(q, autoescape=True) for c in (
            LoginEvent.username, User.full_name, LoginEvent.mac)), result.contains(q, autoescape=True),
            func.lower(func.replace(LoginEvent.mac, ":", "")).contains(q.replace(":", "").replace("-", "") or q,
                                                                    autoescape=True)))
    return [{"id": e.id, "at": e.at, "username": e.username, "name": name or "", "mac": e.mac, "ok": e.ok,
             "reason": e.reason} for e, name in actor.db.execute(s)]


@router.get("/alerts", tags=["alerts"])
def alerts(actor: Actor = Depends(need("alerts.view"))):
    unread = actor.db.scalar(select(func.count()).select_from(Alert).where(
        Alert.read_at.is_(None), Alert.removed_at.is_(None)))
    return {"unread": unread, "items": [
        {"id": a.id, "at": a.at, "severity": a.severity, "message": a.message, "read": bool(a.read_at)}
        for a in actor.db.scalars(select(Alert).where(Alert.removed_at.is_(None)).order_by(Alert.id.desc()).limit(100))]}


@router.post("/alerts/read", tags=["alerts"])
def alerts_read(actor: Actor = Depends(need("alerts.edit"))):
    actor.db.query(Alert).filter(Alert.read_at.is_(None)).update({"read_at": utcnow()})
    actor.db.commit()
    return {"ok": True}


# Only the Admin role may remove alerts and Wi-Fi logins. They leave the page, the record stays, and the audit
# log, which cannot be removed, says who removed what.

def _remove(actor: Actor, table, upto: int, what: str) -> dict:
    """Everything up to the newest line the Admin saw, not a line that came after it."""
    n = actor.db.execute(update(table).where(table.id <= upto, table.removed_at.is_(None)).values(
        removed_at=utcnow())).rowcount
    if n:
        actor.log(f"Removed all {what}", f"{n} lines")
    actor.db.commit()
    return {"removed": n}


def _shown(actor: Actor, table, i: int):
    x = actor.db.get(table, i, with_for_update=True)
    if not x or x.removed_at:
        raise HTTPException(404, "This line is already gone.")
    return x


@router.delete("/alerts/{aid}", tags=["alerts"])
def alert_remove(aid: int, actor: Actor = Depends(need("logs.remove"))):
    a = _shown(actor, Alert, aid)
    a.removed_at = utcnow()
    actor.log("Removed alert", a.message[:200], at=a.at.isoformat())
    actor.db.commit()
    return {"ok": True}


@router.delete("/alerts", tags=["alerts"])
def alerts_remove(upto: int, actor: Actor = Depends(need("logs.remove"))):
    return _remove(actor, Alert, upto, "alerts")


@router.delete("/logins/{eid}", tags=["audit"])
def login_remove(eid: int, actor: Actor = Depends(need("logs.remove"))):
    e = _shown(actor, LoginEvent, eid)
    e.removed_at = utcnow()
    actor.log("Removed Wi-Fi login", e.username, at=e.at.isoformat(), mac=e.mac, result=e.reason or "Accepted")
    actor.db.commit()
    return {"ok": True}


@router.delete("/logins", tags=["audit"])
def logins_remove(upto: int, actor: Actor = Depends(need("logs.remove"))):
    return _remove(actor, LoginEvent, upto, "Wi-Fi logins")


# ---- Reports ----

def _t(x: datetime | None) -> str:
    return x.astimezone(settings().tz).strftime("%Y-%m-%d %H:%M") if x else ""


def _mb(b) -> float:
    return round(int(b or 0) / 1_000_000, 1)


def _users(db, a, b):
    rows = db.scalars(select(User).where(User.kind == "user", User.deleted_at.is_(None))
                      .order_by(User.full_name).options(selectinload(User.devices)))
    return ["Full name", "Username", "Team", "Department", "Status", "MAC addresses", "Expiry"], [
        [u.full_name, u.username, u.team, u.department, policy.state(u).title(), ", ".join(d.mac for d in u.devices),
         _t(u.expires_at)[:10]] for u in rows]


def _usage(db, a, b, device=False):
    keys = [User.full_name, User.username] + ([UsageDaily.mac] if device else [])
    rows = db.execute(select(*keys, func.sum(UsageDaily.down_bytes), func.sum(UsageDaily.up_bytes))
                      .join(User, User.id == UsageDaily.user_id).where(UsageDaily.day.between(a, b)).group_by(*keys)
                      .order_by(func.sum(UsageDaily.down_bytes + UsageDaily.up_bytes).desc()).limit(MAX_ROWS))
    return ["Full name", "Username"] + (["MAC address"] if device else []) + ["Download MB", "Upload MB", "Total MB"], [
        [*r[:-2], _mb(r[-2]), _mb(r[-1]), _mb(r[-2] + r[-1])] for r in rows]


def _between(col, a, b):
    return (col >= day_start(a)) & (col < day_start(b + timedelta(days=1)))


def _logins(db, a, b):
    rows = db.scalars(select(LoginEvent).where(_between(LoginEvent.at, a, b)).order_by(LoginEvent.id.desc())
                      .limit(MAX_ROWS))
    return ["Time", "Username", "MAC address", "Result", "Reason"], [
        [_t(e.at), e.username, e.mac, "Accepted" if e.ok else "Refused", e.reason] for e in rows]


def _guests(db, a, b):
    rows = db.scalars(select(User).where(User.kind == "guest", _between(User.created_at, a, b)).order_by(User.id.desc())
                      .options(selectinload(User.voucher), selectinload(User.devices)).limit(MAX_ROWS))
    used = dict(db.execute(select(UsageDaily.user_id, func.sum(UsageDaily.up_bytes + UsageDaily.down_bytes))
                           .group_by(UsageDaily.user_id)).all())
    return ["Voucher", "Guest", "Sponsor", "Status", "First used", "Ends", "MAC addresses", "Total MB"], [
        [u.username, u.voucher.guest_name, u.voucher.sponsor, policy.state(u).title(), _t(u.voucher.first_used_at),
         _t(u.expires_at), ", ".join(d.mac for d in u.devices), _mb(used.get(u.id))] for u in rows]


def _audit(db, a, b):
    rows = db.scalars(select(AuditLog).where(_between(AuditLog.at, a, b)).order_by(AuditLog.id.desc()).limit(MAX_ROWS))
    return ["Time", "Who", "Role", "Action", "On", "Result", "Address"], [
        [_t(e.at), e.actor, e.role, e.action, e.target, "Done" if e.ok else "Failed", e.ip] for e in rows]


def _summary(db, a, b):
    """One line for each user, with everything about them in these days."""
    use = {r[0]: r[1:] for r in db.execute(
        select(UsageDaily.user_id, func.sum(UsageDaily.down_bytes), func.sum(UsageDaily.up_bytes))
        .where(UsageDaily.day.between(a, b)).group_by(UsageDaily.user_id))}
    tries = {(u, ok): n for u, ok, n in db.execute(
        select(LoginEvent.user_id, LoginEvent.ok, func.count()).where(_between(LoginEvent.at, a, b))
        .group_by(LoginEvent.user_id, LoginEvent.ok))}
    rows = []
    for u in db.scalars(select(User).where(User.kind == "user", User.deleted_at.is_(None))
                        .order_by(User.full_name).options(selectinload(User.devices))):
        down, up = use.get(u.id, (0, 0))
        rows.append([u.full_name, u.username, u.team, u.department, policy.state(u).title(),
                     ", ".join(d.mac for d in u.devices),
                     _mb(down), _mb(up), _mb(down + up), tries.get((u.id, True), 0), tries.get((u.id, False), 0),
                     _t(max((d.last_seen_at for d in u.devices if d.last_seen_at), default=None)),
                     _t(u.expires_at)[:10]])
    return ["Full name", "Username", "Team", "Department", "Status", "MAC addresses", "Download MB",
            "Upload MB", "Total MB", "Logins", "Refused", "Last seen", "Expiry"], rows


REPORTS = {"users": ("Users and status", _users), "usage": ("Data by user", _usage),
           "devices": ("Data by device", lambda d, a, b: _usage(d, a, b, True)), "logins": ("Login history", _logins),
           "guests": ("Guest vouchers", _guests),
           "audit": ("Admin activity", _audit)}


PDF_PART = 500  # lines of each part in the PDF master report
SHORT = {"Status", "Download MB", "Upload MB", "Total MB", "MB", "Logins", "Refused", "Expiry", "Role", "Result"}


def _bold(ws, v):
    c = WriteOnlyCell(ws, v)
    c.font = Font(bold=True)
    return c


def _safe(v):
    """A cell that starts like a formula would run in Excel, so make it plain text."""
    if not isinstance(v, str):
        return v
    v = printable(v)
    return "'" + v if v[:1] and v[:1] in "=+-@\t\r" else v


def _pdf(title: str, sub: str, parts: list) -> bytes:
    pdf = FPDF("L", format="A4")
    pdf.set_auto_page_break(True, 12)
    fonts = [("main", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
             ("hi", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf")]
    have = [n for n, p in fonts if Path(p).exists() and (pdf.add_font(n, "", p) or True)]
    if have:
        family = have[0]
        pdf.set_fallback_fonts(have[1:])
        pdf.set_text_shaping(True)
        clean = str
    else:
        family = "Helvetica"
        clean = lambda v: str(v).encode("latin-1", "replace").decode("latin-1")
    pdf.add_page()
    pdf.set_font(family, size=16)
    pdf.cell(0, 9, clean(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=9)
    pdf.cell(0, 7, clean(sub), new_x="LMARGIN", new_y="NEXT")
    from fpdf.fonts import FontFace
    for name, head, rows, note in parts:
        size = 6 if len(head) > 10 else 8
        if len(parts) > 1:
            pdf.ln(4)
            if pdf.will_page_break(30):
                pdf.add_page()
            pdf.set_font(family, size=12)
            pdf.cell(0, 8, clean(name), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(family, size=8)
        if note or not rows:
            pdf.cell(0, 6, clean(note or "Nothing in these days."), new_x="LMARGIN", new_y="NEXT")
        if not rows and len(parts) > 1:
            continue
        pdf.set_font(family, size=size)
        wide = [16 if c == "MAC addresses" else 7 if c in SHORT else 10 for c in head] if size == 6 else None
        with pdf.table(first_row_as_headings=True, line_height=size * 0.69, col_widths=wide,
                       headings_style=FontFace(emphasis="", fill_color=(233, 236, 253))) as t:
            for r in [head, *rows]:
                line = t.row()
                for c in r:
                    line.cell(clean(c))
    return bytes(pdf.output())


@router.get("/reports/{name}", tags=["reports"])
def report(name: str, fmt: str = Query("csv", pattern="^(csv|xlsx|pdf)$"), start: Day | None = None,
           end: Day | None = None, actor: Actor = Depends(need("reports.export"))):
    if name != "master" and name not in REPORTS:
        raise HTTPException(404, "Report not found")
    if name == "audit" and "audit.view" not in ROLES[actor.staff.role]:
        raise HTTPException(403, "Your role does not allow this")
    b = end or local_day()
    a = start or b - timedelta(days=6)
    if a > b:
        raise HTTPException(422, {"start": "The start date is after the end date."})
    if name == "master":  # the summary, then every report this person may see
        title, parts = "Master report", [("Summary", *_summary(actor.db, a, b), "")]
        if fmt != "csv":  # a CSV file holds one table only
            parts += [(t, *fn(actor.db, a, b), "") for k, (t, fn) in REPORTS.items()
                      if k != "audit" or "audit.view" in ROLES[actor.staff.role]]
        if fmt == "pdf":
            parts = [(t, h, r[:PDF_PART], f"First {PDF_PART} of {len(r)} lines. Excel has them all."
                      if len(r) > PDF_PART else "") for t, h, r, _ in parts]
    else:
        title, fn = REPORTS[name]
        parts = [(title, *fn(actor.db, a, b), "")]
    head, rows = parts[0][1:3]
    if name != "master" and fmt == "pdf" and len(rows) > 3000:
        raise HTTPException(422, "This report is too long for PDF. Choose fewer days, or use Excel.")
    actor.log("Downloaded report", title, format=fmt, start=str(a), end=str(b), rows=sum(len(p[2]) for p in parts))
    actor.db.commit()
    if fmt == "csv":
        s = io.StringIO()
        w = csv.writer(s)
        w.writerow(head)
        w.writerows([[_safe(c) for c in r] for r in rows])
        data, mime = ("\ufeff" + s.getvalue()).encode(), "text/csv; charset=utf-8"
    elif fmt == "xlsx":
        wb = Workbook(write_only=True)
        for t, h, r, _ in parts:
            ws = wb.create_sheet(t[:31])
            ws.freeze_panes = "A2"
            for i, c in enumerate(h, 1):
                ws.column_dimensions[get_column_letter(i)].width = 22 if c not in SHORT else 13
            ws.append([_bold(ws, c) for c in h])
            for line in r:
                ws.append([_safe(c) for c in line])
        o = io.BytesIO()
        wb.save(o)
        data, mime = o.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        data, mime = _pdf(title, f"{a} to {b}. Made {_t(utcnow())} ({settings().org_timezone}).", parts), \
            "application/pdf"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename={name}-{a}-to-{b}.{fmt}", "Cache-Control": "no-store"})


# ---- Access points (RADIUS clients) ----

class NasIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    ip: str
    secret: str | None = Field(None, min_length=16, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    coa_port: int = Field(3799, ge=1, le=65535)

    @field_validator("ip")
    @classmethod
    def v4(cls, v):
        try:
            return str(ipaddress.IPv4Address(v.strip()))
        except ValueError:
            raise ValueError("Enter an address such as 192.168.1.10") from None


def _nas_free(db, b: NasIn, nid: int = 0) -> None:
    for f in ("name", "ip"):
        if db.scalar(select(Nas.id).where(getattr(Nas, f) == getattr(b, f), Nas.id != nid)):
            raise HTTPException(422, {f: "Already in the list."})


@router.get("/nas", tags=["system"])
def nas_list(actor: Actor = Depends(need("system.view"))):
    return [{"id": n.id, "name": n.name, "ip": n.ip, "coa_port": n.coa_port, "last_seen_at": n.last_seen_at}
            for n in actor.db.scalars(select(Nas).order_by(Nas.name))]


@router.post("/nas", status_code=201, tags=["system"])
def nas_add(b: NasIn, actor: Actor = Depends(need("settings.manage"))):
    if not b.secret:
        raise HTTPException(422, {"secret": "Enter the shared secret, 16 characters or more."})
    _nas_free(actor.db, b)
    n = Nas(name=b.name, ip=b.ip, coa_port=b.coa_port, secret_enc=encrypt(b.secret, "nas"))
    actor.db.add(n)
    actor.log("Added access point", b.name, ip=b.ip)
    actor.db.commit()
    return {"id": n.id}


@router.put("/nas/{nid}", tags=["system"])
def nas_edit(nid: int, b: NasIn, actor: Actor = Depends(need("settings.manage"))):
    n = actor.db.get(Nas, nid)
    if not n:
        raise HTTPException(404, "Access point not found")
    _nas_free(actor.db, b, nid)
    actor.log("Changed access point", b.name, before=n.ip, after=b.ip, secret_changed=bool(b.secret))
    n.name, n.ip, n.coa_port = b.name, b.ip, b.coa_port
    if b.secret:
        n.secret_enc = encrypt(b.secret, "nas")
    actor.db.commit()
    return {"id": n.id}


@router.delete("/nas/{nid}", tags=["system"])
def nas_delete(nid: int, actor: Actor = Depends(need("settings.manage"))):
    n = actor.db.get(Nas, nid)
    if not n:
        raise HTTPException(404, "Access point not found")
    actor.log("Removed access point", n.name, ip=n.ip)
    actor.db.delete(n)
    actor.db.commit()
    return {"ok": True}


# ---- Health ----

@router.get("/system", tags=["system"])
def system(actor: Actor = Depends(need("system.view"))):
    sv = [{"name": s.name, "detail": s.detail, "checked_at": s.checked_at,
           "status": s.shown}
          for s in actor.db.scalars(select(ServiceStatus).order_by(ServiceStatus.name))]
    return {"services": sv, "timezone": settings().org_timezone,
            "open_sessions": actor.db.scalar(select(func.count()).select_from(WifiSession)
                                             .where(WifiSession.ended_at.is_(None)))}

