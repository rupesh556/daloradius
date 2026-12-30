"""Users in and out as an Excel file."""
import io

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .. import policy
from ..deps import ROLES, Actor, need
from ..models import User
from ..security import decrypt
from ..util import local_day, printable
from .users import UserIn, create, save, taken

router = APIRouter(tags=["users"])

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
        bad += taken(db, b).values()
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
