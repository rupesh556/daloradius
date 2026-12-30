import hashlib
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Alert, AlertMute, AuditLog
from .util import utcnow


def log(db: Session, actor: str, role: str, action: str, target: str = "", ip: str = "",
        ok: bool = True, detail: dict | None = None) -> None:
    """Added to the caller's transaction, so a change and its record are saved together."""
    db.add(AuditLog(actor=actor, role=role, action=action, target=target[:253], ip=ip, ok=ok,
                    detail=detail or {}))


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def alert(db: Session, severity: str, key: str, message: str, cooldown_hours: float = 24) -> bool:
    since = utcnow() - timedelta(hours=cooldown_hours)
    if db.scalar(select(Alert.id).where(Alert.key == key, Alert.at > since).limit(1)):
        return False
    if db.scalar(select(AlertMute.at).where(AlertMute.key_hash == key_hash(key), AlertMute.at > since)):
        return False
    db.add(Alert(severity=severity, key=key, message=message))
    db.flush()
    return True
