"""The phones and computers of a user, known by their MAC address."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import sessions
from ..deps import Actor, need
from ..models import Device
from ..util import norm_mac
from .users import device_out, get_user, save

router = APIRouter(tags=["users"])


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
