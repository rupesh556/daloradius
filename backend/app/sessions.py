"""Wi-Fi sessions: usage reports from the access points, and disconnecting."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .integrations.aruba import coa
from .models import Device, Nas, UsageDaily, UsagePart, User, WifiSession
from .security import decrypt
from .util import local_day, norm_mac, utcnow


def record(db: Session, a: dict, at: datetime) -> None:
    """Apply one accounting report. Safe to repeat: counters only move forward."""
    kind = str(a.get("Acct-Status-Type", ""))
    nas_ip = str(a.get("NAS-IP-Address") or a.get("Packet-Src-IP-Address") or "")
    if kind in ("Accounting-On", "Accounting-Off", "7", "8"):  # the access point restarted
        for s in db.scalars(select(WifiSession).where(WifiSession.nas_ip == nas_ip,
                                                      WifiSession.ended_at.is_(None),
                                                      WifiSession.started_at <= at)):
            s.ended_at, s.end_reason = at, "Access point restarted"
        return
    acct_id = str(a.get("Acct-Session-Id", ""))[:128]
    if not acct_id:
        return
    try:
        mac = norm_mac(str(a.get("Calling-Station-Id", "")))
    except ValueError:
        return
    username = str(a.get("User-Name", "")).lower()[:64]
    uid = db.scalar(select(User.id).where(User.username == username))
    up = int(a.get("Acct-Input-Octets") or 0) + (int(a.get("Acct-Input-Gigawords") or 0) << 32)
    down = int(a.get("Acct-Output-Octets") or 0) + (int(a.get("Acct-Output-Gigawords") or 0) << 32)

    db.execute(insert(WifiSession).values(
        acct_id=acct_id, nas_ip=nas_ip, mac=mac, user_id=uid, username=username, updated_at=at,
        started_at=at - timedelta(seconds=int(a.get("Acct-Session-Time") or 0)), ip="", ap="", ssid="",
        end_reason="", up_bytes=0, down_bytes=0).on_conflict_do_nothing())
    s = db.scalar(select(WifiSession).where(WifiSession.acct_id == acct_id, WifiSession.nas_ip == nas_ip,
                                            WifiSession.mac == mac).with_for_update())
    d_up, d_down = max(0, up - s.up_bytes), max(0, down - s.down_bytes)
    s.up_bytes, s.down_bytes = max(up, s.up_bytes), max(down, s.down_bytes)
    if at >= s.updated_at:
        s.updated_at = at
        s.ip = str(a.get("Framed-IP-Address") or s.ip)
        s.ap = str(a.get("Aruba-Location-Id") or a.get("Aruba-AP-Group") or s.ap)[:80]
        s.ssid = str(a.get("Aruba-Essid-Name") or s.ssid)[:64]
        if kind in ("Stop", "2"):
            s.ended_at, s.end_reason = at, str(a.get("Acct-Terminate-Cause") or "Ended")[:60]
        elif s.ended_at and at > s.ended_at:  # still reporting, so it never really ended
            s.ended_at, s.end_reason = None, ""
    if s.user_id:
        if dev := db.scalar(select(Device).where(Device.user_id == s.user_id, Device.mac == mac)):
            dev.last_seen_at = max(at, dev.last_seen_at or at)
        if d_up or d_down:
            q = insert(UsageDaily).values(user_id=s.user_id, mac=mac, day=local_day(at), up_bytes=d_up,
                                          down_bytes=d_down)
            db.execute(q.on_conflict_do_update(index_elements=["user_id", "mac", "day"], set_={
                "up_bytes": UsageDaily.up_bytes + d_up, "down_bytes": UsageDaily.down_bytes + d_down}))
            q = insert(UsagePart).values(user_id=s.user_id, at=at.replace(minute=at.minute // 10 * 10, second=0, microsecond=0),
                                         up_bytes=d_up, down_bytes=d_down)
            db.execute(q.on_conflict_do_update(index_elements=["user_id", "at"], set_={
                "up_bytes": UsagePart.up_bytes + d_up, "down_bytes": UsagePart.down_bytes + d_down}))
    if nas := db.scalar(select(Nas).where(Nas.ip == nas_ip)):
        nas.last_seen_at = at


def drop(db: Session, s: WifiSession, why: str) -> coa.Result:
    """Closes our record only after the access point confirms."""
    nas = db.scalar(select(Nas).where(Nas.ip == s.nas_ip)) or db.scalar(select(Nas).order_by(Nas.id).limit(1))
    if not nas:
        return coa.Result(False, "No access point is added in Settings yet")
    r = coa.disconnect(nas.ip, nas.coa_port, decrypt(nas.secret_enc, "nas"), s.username, s.mac, s.acct_id)
    if r.ok or r.gone:
        s.ended_at, s.end_reason = utcnow(), why[:60]
    return r


def open_sessions(db: Session, user_id: int | None = None) -> list[WifiSession]:
    q = select(WifiSession).where(WifiSession.ended_at.is_(None))
    if user_id:
        q = q.where(WifiSession.user_id == user_id)
    return list(db.scalars(q.order_by(WifiSession.started_at.desc())))


def drop_user(db: Session, user_id: int, why: str) -> dict:
    results = [drop(db, s, why) for s in open_sessions(db, user_id)]
    bad = [r.message for r in results if not (r.ok or r.gone)]
    return {"sessions": len(results), "disconnected": len(results) - len(bad), "error": bad[0] if bad else ""}
