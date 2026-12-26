from datetime import date, datetime

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer,
                        LargeBinary, String, Text, UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

TS = DateTime(timezone=True)


class Plan(Base):
    """A speed plan. Aruba enforces it through the role with the same name."""
    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    down_kbps: Mapped[int] = mapped_column(Integer, default=0)  # 0 = no limit
    up_kbps: Mapped[int] = mapped_column(Integer, default=0)
    aruba_role: Mapped[str] = mapped_column(String(60), default="")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10), default="user", index=True)  # user, guest
    full_name: Mapped[str] = mapped_column(String(120))
    team: Mapped[str] = mapped_column(String(80), default="")
    department: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(10), default="active", index=True)  # active, blocked
    password_enc: Mapped[bytes] = mapped_column(LargeBinary)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"))
    quota_mb: Mapped[int] = mapped_column(Integer, default=0)  # 0 = no limit
    quota_period: Mapped[str] = mapped_column(String(6), default="day")  # day, week, month, total
    quota_action: Mapped[str] = mapped_column(String(6), default="block")  # block, notify
    quota_credit: Mapped[int] = mapped_column(BigInteger, default=0)  # bytes forgiven in one period
    quota_credit_from: Mapped[date | None] = mapped_column(Date)
    device_limit: Mapped[int] = mapped_column(Integer, default=1)
    starts_at: Mapped[datetime | None] = mapped_column(TS)
    expires_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(TS)
    plan: Mapped[Plan | None] = relationship(lazy="joined")
    devices: Mapped[list["Device"]] = relationship(back_populates="user", order_by="Device.id")
    voucher: Mapped["Voucher | None"] = relationship(back_populates="user", uselist=False)


class Voucher(Base):
    __tablename__ = "vouchers"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    valid_minutes: Mapped[int] = mapped_column(Integer)
    guest_name: Mapped[str] = mapped_column(String(120), default="")
    sponsor: Mapped[str] = mapped_column(String(120), default="")
    first_used_at: Mapped[datetime | None] = mapped_column(TS)
    revoked_at: Mapped[datetime | None] = mapped_column(TS)
    user: Mapped[User] = relationship(back_populates="voucher")


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    mac: Mapped[str] = mapped_column(String(17), index=True)
    label: Mapped[str] = mapped_column(String(80), default="")
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    guest: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    user: Mapped[User] = relationship(back_populates="devices")
    # One MAC belongs to one ordinary user. A guest's phone may use a new voucher later.
    __table_args__ = (Index("uq_devices_mac", "mac", unique=True, postgresql_where=text("NOT guest")),
                      UniqueConstraint("user_id", "mac"))


class WifiSession(Base):
    __tablename__ = "wifi_sessions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    acct_id: Mapped[str] = mapped_column(String(128))
    nas_ip: Mapped[str] = mapped_column(String(45))
    mac: Mapped[str] = mapped_column(String(17), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    username: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str] = mapped_column(String(45), default="")
    ap: Mapped[str] = mapped_column(String(80), default="")
    ssid: Mapped[str] = mapped_column(String(64), default="")
    started_at: Mapped[datetime] = mapped_column(TS, index=True)
    updated_at: Mapped[datetime] = mapped_column(TS)
    ended_at: Mapped[datetime | None] = mapped_column(TS, index=True)
    end_reason: Mapped[str] = mapped_column(String(60), default="")
    up_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    down_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    __table_args__ = (UniqueConstraint("acct_id", "nas_ip", "mac"),)


class UsageDaily(Base):
    __tablename__ = "usage_daily"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    mac: Mapped[str] = mapped_column(String(17), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    up_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    down_bytes: Mapped[int] = mapped_column(BigInteger, default=0)


class LoginEvent(Base):
    __tablename__ = "login_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    mac: Mapped[str] = mapped_column(String(17), default="")
    nas_ip: Mapped[str] = mapped_column(String(45), default="")
    ok: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(String(60), default="")


class SiteBlock(Base):
    __tablename__ = "site_blocks"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    site: Mapped[str] = mapped_column(String(253), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class SiteUsage(Base):
    __tablename__ = "site_usage"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    site: Mapped[str] = mapped_column(String(253), primary_key=True)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    active_minutes: Mapped[int] = mapped_column(Integer, default=0)
    last_minute: Mapped[datetime | None] = mapped_column(TS)  # last minute counted as active
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)


class Staff(Base):
    __tablename__ = "staff"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(10))  # admin, operator, readonly
    password_hash: Mapped[str] = mapped_column(String(255))
    must_change: Mapped[bool] = mapped_column(Boolean, default=True)
    totp_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_on: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0)
    recovery: Mapped[list] = mapped_column(JSONB, default=list)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class WebSession(Base):
    __tablename__ = "web_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    mfa_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(TS)
    used_at: Mapped[datetime] = mapped_column(TS)


class Throttle(Base):
    """Failed web logins, by account and by address."""
    __tablename__ = "throttles"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    fails: Mapped[int] = mapped_column(Integer, default=0)
    first_at: Mapped[datetime] = mapped_column(TS)
    locked_until: Mapped[datetime | None] = mapped_column(TS)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(10), default="")
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(253), default="")
    ip: Mapped[str] = mapped_column(String(45), default="")
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    severity: Mapped[str] = mapped_column(String(8))  # info, warning, critical
    key: Mapped[str] = mapped_column(String(200), index=True)
    message: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(TS)
    emailed: Mapped[bool] = mapped_column(Boolean, default=False)


class Nas(Base):
    """Something that sends RADIUS: the Instant virtual controller or a single access point."""
    __tablename__ = "nas"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    ip: Mapped[str] = mapped_column(String(45), unique=True)
    secret_enc: Mapped[bytes] = mapped_column(LargeBinary)
    coa_port: Mapped[int] = mapped_column(Integer, default=3799)
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)


class ServiceStatus(Base):
    __tablename__ = "service_status"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    status: Mapped[str] = mapped_column(String(10))  # healthy, degraded, down
    detail: Mapped[str] = mapped_column(String(300), default="")
    checked_at: Mapped[datetime] = mapped_column(TS)


class Backup(Base):
    __tablename__ = "backups"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    file: Mapped[str] = mapped_column(String(200), default="")
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    detail: Mapped[str] = mapped_column(String(300), default="")


class HelpNote(Base):
    """A help desk note: a problem and what to do about it."""
    __tablename__ = "help_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
