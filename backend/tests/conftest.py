"""Tests need a real PostgreSQL. Set TEST_DATABASE_URL to an empty database that may be wiped."""
import base64
import os
import time

import pytest

URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://wifi:devonly@127.0.0.1:5432/wifi_test")
assert URL.rsplit("/", 1)[1].split("?")[0].endswith("_test"), "The test database name must end in _test"
os.environ |= {"DATABASE_URL": URL, "DATA_KEY": base64.b64encode(b"k" * 32).decode(), "COOKIE_SECURE": "false",
               "RADIUS_API_TOKEN": "test-token-test-token-test-token", "RADIUS_READ_DATABASE_URL": "",
               "BACKUP_PASSPHRASE": "test-pass", "ORG_TIMEZONE": "Asia/Kolkata"}

import pyotp  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Device, Nas, Staff, User  # noqa: E402
from app.security import encrypt, hash_password  # noqa: E402

HDR = {"X-Requested-With": "wifi-manager"}
PW = "correct horse battery"
RHASH = hash_password(PW)
MAC1, MAC2, MAC3 = "3C:22:FB:C0:C1:8A", "A4:5E:60:0D:AF:77", "DC:A6:32:93:E9:E8"


@pytest.fixture(scope="session", autouse=True)
def schema(tmp_path_factory):
    settings().spool_dir = str(tmp_path_factory.mktemp("spool"))
    settings().backup_dir = str(tmp_path_factory.mktemp("backups"))
    with engine().begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def clean(schema):
    with engine().begin() as c:
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_keep"))
        names = c.execute(text("select string_agg(quote_ident(tablename), ',') from pg_tables where "
                               "schemaname='public' and tablename not in ('alembic_version', 'plans')")).scalar()
        c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_keep"))


@pytest.fixture
def db():
    with Session(engine(), expire_on_commit=False) as s:
        yield s


def sign_in(db, role="admin", name=None) -> TestClient:
    """A client signed in the real way: password, 2FA set-up, code."""
    name = name or role
    db.add(Staff(username=name, full_name=name.title(), role=role, password_hash=RHASH, must_change=False))
    db.commit()
    c = TestClient(app, headers=HDR)
    assert c.post("/api/v1/auth/login", json={"username": name, "password": PW}).json() == {"next": "enrol"}
    c.secret = c.post("/api/v1/auth/totp/start").json()["secret"]
    r = c.post("/api/v1/auth/totp", json={"code": pyotp.TOTP(c.secret).at(time.time() - 30)})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 8
    return c


@pytest.fixture
def admin(db):
    return sign_in(db)


@pytest.fixture
def make(db):
    def go(username="rahul.sharma", mac=MAC1, password="Wifi@1234", **kw):
        u = User(username=username, full_name=username.replace(".", " ").title(), department="Accounts",
                 password_enc=encrypt(password, "wifi"), **kw)
        if mac:
            u.devices.append(Device(mac=mac, label="Phone"))
        db.add(u)
        db.commit()
        return u
    return go


@pytest.fixture
def nas(db):
    n = Nas(name="Instant", ip="127.0.0.1", secret_enc=encrypt("nas-secret-nas-secret", "nas"), coa_port=13799)
    db.add(n)
    db.commit()
    return n


def user_json(**kw):
    return {"full_name": "Fatima Ansari", "username": "fatima.ansari", "password": "Fatima@123", "team": "Facilities",
            "department": "Operations", "description": "", "mac": MAC2} | kw
