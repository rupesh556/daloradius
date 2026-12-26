"""Settings come from the environment only. Nothing secret has a usable default."""
import base64
from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    # Optional local read copy, so Wi-Fi login keeps working if the main database is down.
    radius_read_database_url: str = ""
    # 32 random bytes, base64. Protects Wi-Fi passwords, 2FA secrets and RADIUS secrets.
    data_key: str

    # Our RADIUS server.
    radius_listen: str = "0.0.0.0"
    radius_auth_port: int = 1812
    radius_acct_port: int = 1813
    radius_cert: str = "/etc/wifi-manager/radius/wifi-server.pem"
    radius_key: str = "/etc/wifi-manager/radius/wifi-server.key"
    # Lets the panel check that a RADIUS server answers, and the address it checks from.
    radius_status_secret: str = ""
    radius_status_from: str = "127.0.0.1"

    org_timezone: str = "Asia/Kolkata"
    cookie_secure: bool = True
    session_hours: int = 10
    session_idle_minutes: int = 30

    # How often access points report usage, and how long before login is asked again.
    interim_seconds: int = 300
    reauth_hours: int = 12
    spool_dir: str = "/var/lib/wifi-manager/spool"

    backup_dir: str = "/var/lib/wifi-manager/backups"
    backup_passphrase: str = ""
    backup_hour: int = 2
    backup_keep: int = 14
    usage_keep_days: int = 180

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    alert_email_to: str = ""

    site_mode: str = "gateway"  # or "dns": answer name lookups only, while the traffic itself goes elsewhere
    dns_listen: str = "0.0.0.0"
    dns_port: int = 53
    dns_upstream: str = "1.1.1.1"
    # A minute counts as active only above this many bytes.
    active_minute_bytes: int = 20000

    @field_validator("data_key")
    @classmethod
    def _key(cls, v: str) -> str:
        if len(base64.b64decode(v, validate=True)) != 32:
            raise ValueError("DATA_KEY must be 32 bytes in base64")
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.org_timezone)


@lru_cache
def settings() -> Settings:
    return Settings()
