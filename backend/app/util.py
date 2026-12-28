import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated

from pydantic import Field

from .config import settings


# A year typed wrong, such as 0001, must never be saved: the database could not give it back.
Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2099, 12, 31))]


def printable(v: str) -> str:
    """Without control characters, which Excel files cannot hold. Line breaks stay."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", v)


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
