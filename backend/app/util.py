import re
from datetime import date, datetime, time, timedelta, timezone

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_day(at: datetime | None = None) -> date:
    return (at or utcnow()).astimezone(settings().tz).date()


def day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, settings().tz)


def day_end(d: date) -> datetime:
    """The last moment of a local day, so an account works through its expiry date."""
    return day_start(d + timedelta(days=1)) - timedelta(seconds=1)


def norm_mac(v: str) -> str:
    """Any common way of writing a MAC, as AA:BB:CC:DD:EE:FF. Raises ValueError."""
    v = v.strip()
    h = re.sub(r"[:.\-\s]", "", v).upper()
    if not re.fullmatch(r"[0-9A-F]{12}", h):
        raise ValueError("Enter 12 characters, 0 to 9 and A to F. Example: A4:5E:60:12:8B:3F")
    if int(h[:2], 16) & 1 or h == "0" * 12:
        raise ValueError("This is not a device MAC. Check the address again.")
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


def private_mac(mac: str) -> bool:
    return bool(int(mac[:2], 16) & 2)


def norm_domain(v: str) -> str:
    v = re.sub(r"^https?://", "", v.strip().lower()).split("/")[0].removeprefix("www.").rstrip(".")
    if len(v) > 253 or not re.fullmatch(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", v):
        raise ValueError("Enter a site name, such as example.com")
    return v
