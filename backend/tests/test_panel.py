import io
import subprocess
import time
from datetime import timedelta
from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app import audit, deps, policy
from app.config import settings
from app.main import app
from app.models import Alert, AuditLog, LoginEvent, SiteUse, Staff, UsageDaily, UsagePart, User, WifiSession
from app.security import encrypt
from app.util import day_start, local_day, utcnow
from tests.conftest import HDR, MAC1, MAC2, MAC3, PW, sign_in, user_json

V = "/api/v1"


# ---- Signing in ----

def test_password_alone_opens_nothing(db, admin):
    c = TestClient(app, headers=HDR)
    assert c.post(f"{V}/auth/login", json={"username": "admin", "password": PW}).json() == {"next": "code"}
    assert c.get(f"{V}/users").status_code == 401
    code = pyotp.TOTP(admin.secret).now()
    assert c.post(f"{V}/auth/totp", json={"code": code}).status_code == 200
    assert c.get(f"{V}/users").status_code == 200
    again = TestClient(app, headers=HDR)
    again.post(f"{V}/auth/login", json={"username": "admin", "password": PW})
    assert again.post(f"{V}/auth/totp", json={"code": code}).status_code == 401  # a code works once


def test_lockout_after_five(admin):
    c = TestClient(app, headers=HDR)
    codes = [c.post(f"{V}/auth/login", json={"username": "admin", "password": "wrong"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert c.post(f"{V}/auth/login", json={"username": "admin", "password": PW}).status_code == 429


def test_half_signed_in_cannot_replace_2fa(admin):
    c = TestClient(app, headers=HDR)
    c.post(f"{V}/auth/login", json={"username": "admin", "password": PW})
    assert c.post(f"{V}/auth/totp/start").status_code == 409


def test_other_websites_cannot_act(admin):
    r = admin.post(f"{V}/alerts/read", headers={"X-Requested-With": ""})
    assert r.status_code == 403


def test_logout_and_idle(db, admin):
    db.execute(text("update web_sessions set used_at = now() - interval '2 hours'"))
    db.commit()
    assert admin.get(f"{V}/users").status_code == 401


# ---- Roles ----

def _routes():
    for m in ("auth", "me", "network", "system", "users"):
        mod = __import__(f"app.api.{m}", fromlist=["router"])
        for r in mod.router.routes:
            for method in r.methods:
                yield method, V + r.path


PUBLIC = {("POST", f"{V}/auth/login"), ("POST", f"{V}/me/login")}


def test_every_route_needs_sign_in(db):
    c, n = TestClient(app, headers=HDR), 0
    for method, path in _routes():
        if (method, path) in PUBLIC:
            continue
        r = c.request(method, path.replace("{uid}", "1").replace("{did}", "1").replace("{sid}", "1")
                      .replace("{pid}", "1").replace("{nid}", "1").replace("{name}", "users"), json={})
        assert r.status_code == 401, (method, path, r.status_code)
        n += 1
    assert n > 35


def test_role_limits(db, make):
    u = make()
    ro, op = sign_in(db, "readonly"), sign_in(db, "operator")
    assert ro.get(f"{V}/users").status_code == 200
    for c, bad in ((ro, [("GET", f"/users/{u.id}/password"), ("POST", f"/users/{u.id}/status"), ("POST", "/vouchers"),
                         ("GET", "/audit"), ("GET", "/reports/audit"), ("GET", "/auth/staff"),
                         ("DELETE", f"/users/{u.id}")]),
                   (op, [("DELETE", f"/users/{u.id}"), ("GET", "/audit"), ("GET", "/auth/staff"),
                         ("POST", "/nas"), ("GET", "/users-import/template")])):
        for method, path in bad:
            body = {"status": "blocked"} if path.endswith("status") else {}
            assert c.request(method, V + path, json=body).status_code == 403, path
    assert op.get(f"{V}/users/{u.id}/password").json() == {"password": "Wifi@1234"}
    assert "super" not in " ".join(deps.ROLES)


def test_readonly_never_gets_voucher_passwords(db):
    ad, ro = sign_in(db), sign_in(db, "readonly")
    ad.post(f"{V}/vouchers", json={"count": 1})
    assert ad.get(f"{V}/vouchers").json()[0]["password"]
    assert ro.get(f"{V}/vouchers").json()[0]["password"] is None


def test_last_admin_stays_and_change_needs_password_and_code(db, admin):
    body = {"disabled": True, "my_password": PW, "my_code": pyotp.TOTP(admin.secret).now()}
    assert admin.patch(f"{V}/auth/staff/1", json=body | {"my_code": "000000"}).status_code == 403
    r = admin.patch(f"{V}/auth/staff/1", json=body)
    assert r.status_code == 409 and "last Admin" in r.json()["detail"]


# ---- Users and devices ----

def test_add_edit_view_remove(db, admin):
    r = admin.post(f"{V}/users", json=user_json(mac="a45e.600d.af77", expires_on="2099-01-01"))
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["devices"][0]["mac"] == MAC2 and u["expires_on"] == "2099-01-01" and "password" not in u
    r = admin.put(f"{V}/users/{u['id']}", json=user_json(password=None, mac=None, team="Logistics"))
    assert r.json()["team"] == "Logistics"
    assert admin.get(f"{V}/users/{u['id']}/password").json()["password"] == "Fatima@123"
    for q in ("fatima", "logistics", "A4:5E", "a45e60"):
        assert admin.get(f"{V}/users", params={"q": q}).json()["total"] == 1, q
    assert admin.get(f"{V}/users", params={"q": "%"}).json()["total"] == 0
    assert admin.delete(f"{V}/users/{u['id']}").status_code == 200
    assert admin.post(f"{V}/users", json=user_json()).status_code == 201  # name and MAC are free again
    actions = [a["action"] for a in admin.get(f"{V}/audit").json()]
    assert {"Added user", "Edited user", "Viewed Wi-Fi password", "Removed user"} <= set(actions)
    assert "Fatima@123" not in str(admin.get(f"{V}/audit").json())


def test_bad_input(admin, make):
    make()
    r = admin.post(f"{V}/users", json=user_json(username="rahul.sharma", mac=MAC1))
    assert r.status_code == 422 and set(r.json()["detail"]) == {"username", "mac"}
    for bad, field in (({"mac": "zz"}, "mac"), ({"mac": "FF:FF:FF:FF:FF:FF"}, "mac"), ({"password": "short"}, "password"),
                       ({"department": " "}, "department"), ({"username": "a b"}, "username")):
        r = admin.post(f"{V}/users", json=user_json(**bad))
        assert r.status_code == 422 and field in r.json()["detail"], bad
        assert "short" not in r.text.replace("too short", "")


def test_password_is_not_readable_in_database(db, admin):
    admin.post(f"{V}/users", json=user_json())
    assert b"Fatima@123" not in db.scalar(select(User.password_enc))


def test_device_limit_and_move(db, admin, make):
    a, b = make(), make("priya.nair", MAC2)
    assert "Raise the limit" in admin.post(f"{V}/users/{a.id}/devices", json={"mac": MAC3}).text
    did = admin.get(f"{V}/users/{a.id}").json()["devices"][0]["id"]
    assert "belongs to Priya" in admin.put(f"{V}/devices/{did}", json={"mac": MAC2}).text
    assert admin.put(f"{V}/devices/{did}", json={"mac": MAC3}).json()["mac"] == MAC3


def test_block_and_renew(admin, make):
    u = make(expires_at=utcnow() - timedelta(days=1))
    assert admin.get(f"{V}/users", params={"status": "expired"}).json()["total"] == 1
    r = admin.post(f"{V}/users/{u.id}/status", json={"status": "active", "expires_on": "2099-12-31"})
    assert r.json()["status"] == "active" and r.json()["expires_on"] == "2099-12-31"
    assert admin.post(f"{V}/users/{u.id}/status", json={"status": "blocked"}).json()["status"] == "blocked"


def _xlsx(admin, rows):
    wb = load_workbook(io.BytesIO(admin.get(f"{V}/users-import/template").content))
    for i, r in enumerate(rows, 2):
        for j, v in enumerate(r, 1):
            wb.active.cell(i, j, v)
    o = io.BytesIO()
    wb.save(o)
    return {"file": ("u.xlsx", o.getvalue())}


def test_excel_import(db, admin, make):
    make()
    ok = ["Asha Rao", "asha.rao", "Asha@12345", "Billing", "Accounts", "", MAC2, "2099-01-31"]
    bad = [ok, ["Bad", "asha.rao", "Asha@12345", "", "HR", "", MAC1, ""],
           ["", "x", "1", "", "", "", "zz", "soon"]]
    r = admin.post(f"{V}/users-import", params={"commit": True}, files=_xlsx(admin, bad)).json()
    assert r["added"] == 0 and [e["row"] for e in r["errors"]] == [3, 4] and len(r["errors"][0]["errors"]) == 2
    r = admin.post(f"{V}/users-import", files=_xlsx(admin, [ok])).json()
    assert r["ready"] == 1 and r["added"] == 0 and db.query(User).count() == 1
    assert admin.post(f"{V}/users-import", params={"commit": True}, files=_xlsx(admin, [ok])).json()["added"] == 1
    u = admin.get(f"{V}/users", params={"q": "asha"}).json()["items"][0]
    assert u["expires_on"] == "2099-01-31"
    assert admin.post(f"{V}/users-import", files={"file": ("a.xlsx", b"junk")}).status_code == 422


def test_excel_export(db, admin, make):
    u = make()
    u.password_enc = encrypt("=1+1abcd", "wifi")
    db.commit()

    def sheet(c, **q):
        r = c.get(f"{V}/users-export", params=q)
        assert r.status_code == 200
        return load_workbook(io.BytesIO(r.content)).active
    ws = sheet(admin, passwords=True)
    cell = ws.cell(2, 3)
    assert ws.cell(1, 3).value == "Password" and cell.value == "=1+1abcd" and cell.data_type == "s"
    for role in ("admin", "operator", "readonly"):
        c = admin if role == "admin" else sign_in(db, role)
        ws = sheet(c)
        assert "Password" not in [x.value for x in ws[1]] and "=1+1abcd" not in [x.value for x in ws[2]]
        assert role == "admin" or c.get(f"{V}/users-export", params={"passwords": True}).status_code == 403
    assert admin.get(f"{V}/audit", params={"q": "with Wi-Fi passwords"}).text.count("Exported users with") == 1


# ---- Reports ----

@pytest.mark.parametrize("name", ["master", "users", "usage", "devices", "logins", "guests", "audit"])
def test_reports(admin, make, db, name):
    u = make("asha.rao")
    u.full_name, u.team = "=HYPERLINK(1)", "लेखा विभाग"
    db.add_all([LoginEvent(username="x", ok=False, reason="Wrong password"),
                UsageDaily(user_id=u.id, mac=MAC1, day=local_day(), up_bytes=1, down_bytes=2_000_000)])
    db.commit()
    admin.post(f"{V}/vouchers", json={"guest_name": "Visitor"})
    for fmt, head in (("csv", b"\xef\xbb\xbf"), ("xlsx", b"PK"), ("pdf", b"%PDF")):
        r = admin.get(f"{V}/reports/{name}", params={"fmt": fmt})
        assert r.status_code == 200 and r.content.startswith(head), r.text[:200]
        if fmt == "csv":
            assert len(r.text.splitlines()) >= 2 and "\n=HYPER" not in r.text
        if fmt == "xlsx":
            assert load_workbook(io.BytesIO(r.content)).active["A1"].value


def test_master_report(admin, make, db):
    u = make("asha.rao")
    make("no.use", MAC2)
    db.add_all([LoginEvent(username="asha.rao", user_id=u.id, ok=True), LoginEvent(username="asha.rao", user_id=u.id, ok=False),
                UsageDaily(user_id=u.id, mac=MAC1, day=local_day(), up_bytes=1_000_000, down_bytes=2_000_000),
                UsageDaily(user_id=u.id, mac=MAC1, day=local_day() - timedelta(days=30), up_bytes=0, down_bytes=9_000_000)])
    db.commit()
    get = lambda c, fmt: c.get(f"{V}/reports/master", params={"fmt": fmt})
    wb = load_workbook(io.BytesIO(get(admin, "xlsx").content))
    assert wb.sheetnames == ["Summary", "Users and status", "Data by user", "Data by device", "Login history",
                             "Guest vouchers", "Admin activity"]
    head, one, two = list(wb["Summary"].values)
    row = dict(zip(head, one))
    assert (row["Total MB"], row["Logins"], row["Refused"]) == (3, 1, 1)
    assert dict(zip(head, two))["Total MB"] == 0 and len(get(admin, "csv").text.splitlines()) == 3
    assert "Wifi@1234" not in str([list(w.values) for w in wb])
    look = sign_in(db, "readonly")
    if (r := get(look, "xlsx")).status_code == 200:  # a role without the audit log does not get it here either
        assert ("Admin activity" in load_workbook(io.BytesIO(r.content)).sheetnames) == \
            (look.get(f"{V}/audit").status_code == 200)


def test_phone_certificate(admin, tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "radius_cert", str(tmp_path / "wifi-server.pem"))
    c = admin
    assert c.get(f"{V}/wifi-ca.crt").status_code == 404
    subprocess.run([Path(__file__).parents[2] / "deploy/make-certs.sh", tmp_path, "wifi.office.local"], check=True)
    r = c.get(f"{V}/wifi-ca.crt")
    assert r.text == (tmp_path / "wifi-ca.pem").read_text() and "wifi-ca.crt" in r.headers["content-disposition"]
    (tmp_path / "wifi-ca.pem").write_bytes((tmp_path / "wifi-ca.key").read_bytes())  # a mix-up must not leak the key
    assert "PRIVATE" not in c.get(f"{V}/wifi-ca.crt").text


def test_help_notes(admin, db):
    n = admin.post(f"{V}/help", json={"title": " Printer ", "body": "<b>1.</b> इसे बंद करें"}).json()["id"]
    assert admin.post(f"{V}/help", json={"title": " ", "body": "x"}).status_code == 422
    assert admin.put(f"{V}/help/{n}", json={"title": "Printer 2", "body": "b"}).status_code == 200
    look = sign_in(db, "readonly")
    assert [x["title"] for x in look.get(f"{V}/help").json()["notes"]] == ["Printer 2"]
    for c, code in ((look, 403), (admin, 200), (admin, 404)):
        assert c.delete(f"{V}/help/{n}").status_code == code


def test_audit_log_cannot_be_changed(db, admin):
    for q in ("update audit_log set actor='x'", "delete from audit_log", "truncate audit_log"):
        with pytest.raises(DBAPIError, match="cannot be changed"):
            db.execute(text(q))
        db.rollback()
    assert db.query(AuditLog).count() > 0


def test_overview_and_system(admin, make):
    make()
    o = admin.get(f"{V}/overview").json()
    assert o["users"] == 1 and o["online"] == 0 and len(o["days"]) == 7
    assert admin.get(f"{V}/system").status_code == 200


# ---- The user's own page ----

def test_user_sees_only_self(db, make):
    make(), make("priya.nair", MAC2)
    c = TestClient(app, headers=HDR)
    assert c.post(f"{V}/me/login", json={"username": "rahul.sharma", "password": "nope"}).status_code == 401
    assert c.post(f"{V}/me/login", json={"username": "Rahul.Sharma", "password": "Wifi@1234"}).status_code == 200
    assert c.get(f"{V}/me").json()["username"] == "rahul.sharma"
    for p in ("/users", "/users/2", "/overview", "/audit", "/auth/staff"):
        assert c.get(V + p).status_code == 401, p
    assert c.post(f"{V}/me/password", json={"current": "bad", "new": "NewPass@1"}).status_code == 422
    assert c.post(f"{V}/me/password", json={"current": "Wifi@1234", "new": "NewPass@1"}).status_code == 200
    db.execute(text("update users set status='blocked' where id=1"))
    db.commit()
    assert c.get(f"{V}/me").status_code == 401


def test_vouchers(admin, db):
    v = admin.post(f"{V}/vouchers", json={"count": 3, "valid_minutes": 120, "guest_name": "Visitor"}).json()
    assert len({x["username"] for x in v}) == 3 and v[0]["status"] == "unused"
    assert admin.post(f"{V}/vouchers/{v[0]['id']}/revoke").json()["status"] == "revoked"
    assert admin.get(f"{V}/users").json()["total"] == 0  # guests are not in the Users list


def test_access_points_and_accounts(admin):
    b = {"name": "Instant", "ip": "192.168.1.10", "secret": "0123456789abcdef"}
    nid = admin.post(f"{V}/nas", json=b).json()["id"]
    assert admin.post(f"{V}/nas", json=b).status_code == 422
    assert admin.put(f"{V}/nas/{nid}", json=b | {"ip": "192.168.1.11", "secret": None}).status_code == 200
    assert "0123456789abcdef" not in admin.get(f"{V}/nas").text + admin.get(f"{V}/audit").text
    assert admin.delete(f"{V}/nas/{nid}").status_code == 200
    r = admin.post(f"{V}/auth/staff", json={"username": "op.one", "full_name": "Op", "role": "operator",
                                            "password": "first-password"})
    assert r.status_code == 201
    c = TestClient(app, headers=HDR)
    c.post(f"{V}/auth/login", json={"username": "op.one", "password": "first-password"})
    key = c.post(f"{V}/auth/totp/start").json()["secret"]
    c.post(f"{V}/auth/totp", json={"code": pyotp.TOTP(key).now()})
    assert c.get(f"{V}/users").status_code == 403  # own password first
    assert c.post(f"{V}/auth/password", json={"current": "first-password", "new": "my-own-password"}).status_code == 200
    assert c.get(f"{V}/users").status_code == 200
    body = {"disabled": True, "my_password": PW, "my_code": pyotp.TOTP(admin.secret).now()}
    assert admin.patch(f"{V}/auth/staff/{r.json()['id']}", json=body).status_code == 200
    assert c.get(f"{V}/users").status_code == 401  # signed out at once


def test_sign_in_lock_is_per_address(admin, monkeypatch):
    from app.api import auth
    ip = ["10.9.9.9"]
    monkeypatch.setattr(auth, "client_ip", lambda r: ip[0])
    c = TestClient(app, headers=HDR)
    name = admin.get(f"{V}/auth/me").json()["username"]
    bad = lambda: c.post(f"{V}/auth/login", json={"username": name, "password": "wrong"}).status_code
    assert [bad() for _ in range(6)] == [401] * 5 + [429]
    ip[0] = "10.9.9.10"  # the real admin, on another computer, can still sign in
    assert c.post(f"{V}/auth/login", json={"username": name, "password": PW}).status_code == 200


def test_odd_text_is_refused_cleanly():
    c = TestClient(app, headers=HDR, raise_server_exceptions=False)
    for p in ("auth/login", "me/login"):
        assert c.post(f"{V}/{p}", json={"username": "a\x00b", "password": "x"}).status_code in (401, 422)


def test_large_requests_are_refused_before_sign_in():
    c = TestClient(app, headers=HDR)
    assert c.post(f"{V}/auth/login", content=b"0" * 70_000).status_code == 413
    assert c.post(f"{V}/auth/login", content=(b"0" * 9_000 for _ in range(9))).status_code == 413
    assert c.post(f"{V}/users-import", files={"file": b"0" * 1_000_000}).status_code == 401
    assert c.post(f"{V}/users-import", files={"file": b"0" * 6_100_000}).status_code == 413


# ---- Found in the check of 2026-12-28 ----

def test_control_characters_do_not_break_excel(db, admin, make):
    from app.radius import decide
    make().full_name = "Ra\x02hul"
    db.commit()
    decide.refuse("bad\x01name", MAC1, "")  # anyone near the Wi-Fi can send this
    for p in ("reports/logins?fmt=xlsx", "reports/master?fmt=xlsx", "reports/master?fmt=pdf", "users-export"):
        assert admin.get(f"{V}/{p}").status_code == 200, p
    assert admin.post(f"{V}/users", json=user_json(full_name="Fa\x01tima")).json()["full_name"] == "Fatima"


def test_impossible_dates_are_refused(admin):
    for d in ({"starts_on": "0001-01-01"}, {"expires_on": "9999-12-31"}):
        assert "2000 to 2099" in str(admin.post(f"{V}/users", json=user_json(**d)).json()["detail"])
    assert admin.get(f"{V}/reports/logins", params={"start": "0001-01-01"}).status_code == 422
    assert admin.get(f"{V}/users").json()["total"] == 0


def test_2fa_code_works_once_even_at_the_same_moment(admin):
    import threading
    cs = [TestClient(app, headers=HDR) for _ in range(4)]
    for c in cs:
        c.post(f"{V}/auth/login", json={"username": "admin", "password": PW})
    code, out, b = pyotp.TOTP(admin.secret).at(time.time() + 30), [], threading.Barrier(4)

    def go(c):
        b.wait()
        out.append(c.post(f"{V}/auth/totp", json={"code": code}).status_code)
    ts = [threading.Thread(target=go, args=(c,)) for c in cs]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(out) == [200, 401, 401, 401]


def test_old_health_is_not_shown_as_healthy(db, admin):
    from app import worker
    from app.models import ServiceStatus
    nid = admin.post(f"{V}/nas", json={"name": "Old", "ip": "10.1.1.1", "secret": "0123456789abcdef"}).json()["id"]
    worker.health(db)
    admin.delete(f"{V}/nas/{nid}")
    worker.health(db)
    names = lambda: {s["name"]: s["status"] for s in admin.get(f"{V}/system").json()["services"]}
    assert "Aruba: Old" not in names() and names()["Database"] == "healthy"
    db.query(ServiceStatus).update({"checked_at": utcnow() - timedelta(hours=1)})
    db.commit()
    assert set(names().values()) == {"unknown"}


def test_certificate_warning_and_renewal(db, tmp_path, monkeypatch):
    from app import worker
    from app.models import Alert, ServiceStatus
    monkeypatch.setattr(settings(), "radius_cert", str(tmp_path / "wifi-server.pem"))
    make = lambda *a: subprocess.run([Path(__file__).parents[2] / "deploy/make-certs.sh", tmp_path, "wifi.office.local", *a],
                                     check=True)
    make()
    old, ca = (tmp_path / "wifi-server.pem").read_bytes(), (tmp_path / "wifi-ca.pem").read_bytes()
    worker.health(db)
    assert db.get(ServiceStatus, "Wi-Fi certificate").status == "healthy"
    now = utcnow()
    monkeypatch.setattr(worker, "utcnow", lambda: now + timedelta(days=790))
    worker.health(db)
    assert "no phone can connect" in db.scalar(select(Alert.message).where(Alert.key.like("cert:%")))
    make("renew")
    assert (tmp_path / "wifi-ca.pem").read_bytes() == ca and (tmp_path / "wifi-server.pem").read_bytes() != old
    subprocess.run(["openssl", "verify", "-CAfile", tmp_path / "wifi-ca.pem", tmp_path / "wifi-server.pem"], check=True)


def test_user_filters_and_counts(db, make):
    a, b = make(), make("vikas.yadav", "A4:5E:60:12:8B:40", status="blocked")
    c = make("ritu.das", "A4:5E:60:12:8B:41", expires_at=utcnow() - timedelta(days=1))
    c.department = "Design"
    db.commit()
    ro = sign_in(db, "readonly")
    get = lambda **q: {u["username"] for u in ro.get(f"{V}/users", params=q).json()["items"]}
    n = ro.get(f"{V}/users/counts").json()
    assert n["total"] == 3 and n["status"] == {"online": 0, "offline": 1, "blocked": 1, "expired": 1}
    assert get(status="offline") == {a.username} and get(status="online") == set()
    assert get(status="blocked") == {b.username} and get(department="Design") == {c.username}
    assert {"name": "Design", "count": 1} in n["departments"]


def test_blocked_sites_are_per_user(admin, make, db):
    a, b = make(), make("neha.verma", "A4:5E:60:0D:AF:77")
    put = lambda site, on=True: admin.post(f"{V}/users/{a.id}/sites", json={"site": site, "blocked": on})
    assert put("https://m.youtube.com/watch?v=1").json() == {"blocked": [{"site": "youtube.com", "name": "YouTube"}]}
    assert put("WWW.Example.com").status_code == 200 and put("googlevideo.com").status_code == 200
    assert admin.get(f"{V}/users/{a.id}").json()["blocked_sites"] == ["example.com", "YouTube"]
    assert admin.get(f"{V}/users/{b.id}").json()["blocked_sites"] == []
    assert [(x["username"], x["name"]) for x in admin.get(f"{V}/blocked-sites").json()] == [
        (a.username, "example.com"), (a.username, "YouTube")]
    for bad in ("not a site", "com", "co.in", "10.0.0.1", "a..b", "x" * 290 + ".com"):
        r = put(bad)
        assert r.status_code == 422 and "site" in r.json()["detail"], bad
    assert put("example.com", False).json()["blocked"] == [{"site": "youtube.com", "name": "YouTube"}]
    log = db.scalars(select(AuditLog).where(AuditLog.action.in_(["Blocked site", "Allowed site"]))).all()
    assert len(log) == 3  # googlevideo.com was already blocked as YouTube
    ro = sign_in(db, "readonly")
    assert ro.post(f"{V}/users/{a.id}/sites", json={"site": "x.com", "blocked": True}).status_code == 403
    assert ro.get(f"{V}/blocked-sites").status_code == 403 and ro.get(f"{V}/users/{a.id}/sites").status_code == 403
    assert admin.delete(f"{V}/users/{a.id}").status_code == 200
    assert admin.get(f"{V}/blocked-sites").json() == []


def test_sites_used_and_analytics(admin, make, db):
    a, b = make(), make("neha.verma", "A4:5E:60:0D:AF:77")
    now = utcnow()
    top = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
    db.add_all([SiteUse(user_id=a.id, hour=top, site="youtube.com", parts=0b111111111001),  # a short pause counts as use
                SiteUse(user_id=a.id, hour=top + timedelta(hours=1), site="youtube.com", parts=0b11),
                SiteUse(user_id=a.id, hour=top, site="example.com", parts=0b1),
                SiteUse(user_id=b.id, hour=top, site="youtube.com", parts=0b1),
                UsageDaily(user_id=a.id, mac=MAC1, day=local_day() - timedelta(days=3), up_bytes=1, down_bytes=9),
                UsagePart(user_id=a.id, at=top, up_bytes=100, down_bytes=200),
                UsagePart(user_id=b.id, at=top + timedelta(minutes=10), up_bytes=0, down_bytes=50),
                UsagePart(user_id=a.id, at=top + timedelta(hours=1), up_bytes=0, down_bytes=7000),
                WifiSession(acct_id="s", nas_ip="1.1.1.1", mac=MAC1, user_id=a.id, username=a.username, started_at=top,
                            ended_at=top + timedelta(hours=2), updated_at=now)])
    db.commit()
    span = lambda s, e: {"start": s.isoformat(), "end": e.isoformat()}
    x = admin.get(f"{V}/users/{a.id}/sites", params=span(top, now)).json()
    assert [(s["name"], s["minutes"]) for s in x["sites"]] == [("YouTube", 70), ("example.com", 5)]
    assert x["online_minutes"] == 120
    x = admin.get(f"{V}/users/{a.id}/sites", params=span(top + timedelta(hours=1), now)).json()
    assert [(s["name"], s["minutes"]) for s in x["sites"]] == [("YouTube", 10)] and x["online_minutes"] == 60
    get = lambda s, e, **kw: admin.get(f"{V}/analytics", params=span(s, e) | kw)
    y = get(top, top + timedelta(hours=1)).json()
    assert (y["up"], y["down"], y["people"], y["step"]) == (100, 250, 2, "part")
    assert [p["bytes"] for p in y["points"]] == [300, 50, 0, 0, 0, 0]
    assert [u["bytes"] for u in y["users"]] == [300, 50] and y["sites"][0] == {"name": "YouTube", "users": 2, "minutes": 65}
    y = get(top, top + timedelta(hours=1), user=b.id).json()
    assert y["down"] == 50 and not y["users"] and y["sites"] is None
    y = get(day_start(local_day() - timedelta(days=5)), day_start(local_day() - timedelta(days=1))).json()  # whole days
    assert y["down"] == 9 and y["step"] == "day" and [p["bytes"] for p in y["points"]].count(10) == 1
    assert get(now, top).status_code == 422 and get(top - timedelta(days=300), now).status_code == 422
    assert get(top, now, user=99999).status_code == 404
    assert admin.get(f"{V}/analytics", params={"start": "2026-01-01T00:00", "end": "2026-01-02T00:00"}).status_code == 422
    assert sign_in(db, "readonly").get(f"{V}/analytics", params=span(top, now)).json()["sites"] is None


def test_login_list(db, make):
    u = make()
    for i in range(3):
        db.add(LoginEvent(username=u.username, user_id=u.id, mac="A4:5E:60:12:8B:3F", ok=True))
    db.add(LoginEvent(username="stranger", mac="A4:5E:60:00:00:01", ok=False, reason="Username not found"))
    db.commit()
    look = sign_in(db, "readonly")
    get = lambda **p: look.get(f"{V}/logins", params=p).json()
    assert len(get()) == 4 and get()[0]["reason"] == "Username not found" and get()[1]["name"] == u.full_name
    assert len(get(q="accepted")) == 3 and len(get(q="not found")) == 1 and len(get(q="a45e6012")) == 3
    assert len(get(size=2)) == 2 and len(get(before=get(size=2)[-1]["id"])) == 2 and get(q="%") == []


def test_admin_account_names_can_be_corrected(admin, db):
    op = sign_in(db, "operator")
    sid = next(x["id"] for x in admin.get(f"{V}/auth/staff").json() if x["username"] == "operator")
    code = pyotp.TOTP(admin.secret)
    def edit(**kw):
        db.execute(update(Staff).values(totp_last_step=0))
        db.commit()
        return admin.patch(f"{V}/auth/staff/{sid}", json=kw | {"my_password": PW, "my_code": code.at(time.time())})
    r = edit(username="neha.v", full_name="Neha Verma")
    assert r.status_code == 200 and (r.json()["username"], r.json()["full_name"]) == ("neha.v", "Neha Verma")
    me = op.get(f"{V}/auth/me").json()  # still signed in, with the new name
    assert (me["name"], me["username"], me["role"]) == ("Neha Verma", "neha.v", "operator")
    assert "username" in edit(username="admin").json()["detail"] and edit(username="A b").status_code == 422
    log = db.scalar(select(AuditLog).where(AuditLog.action == "Changed admin account").order_by(AuditLog.id.desc()))
    assert log.detail["before"]["username"] == "operator" and log.detail["after"]["username"] == "neha.v"
    login = lambda name: TestClient(app, headers=HDR).post(f"{V}/auth/login", json={"username": name, "password": PW})
    assert login("neha.v").status_code == 200 and login("operator").status_code != 200
    assert edit(role="readonly").status_code == 200 and op.get(f"{V}/auth/me").status_code == 401


def test_only_admin_removes_alerts_and_logins(admin, make, db):
    u = make()
    a = [Alert(severity="info", key=f"k{i}", message=f"Alert {i}") for i in range(3)]
    e = [LoginEvent(username=u.username, user_id=u.id, mac=MAC1, ok=False, reason="Wrong password") for _ in range(3)]
    db.add_all(a + e)
    db.commit()
    for role in ("operator", "readonly"):
        c = sign_in(db, role)
        for path in (f"alerts/{a[0].id}", f"alerts?upto={a[2].id}", f"logins/{e[0].id}", f"logins?upto={e[2].id}"):
            assert c.delete(f"{V}/{path}").status_code == 403, (role, path)
    for path, rows in (("alerts", a), ("logins", e)):
        def shown():
            x = admin.get(f"{V}/{path}").json()
            return [i["id"] for i in (x["items"] if path == "alerts" else x)]
        assert admin.delete(f"{V}/{path}/{rows[0].id}").status_code == 200
        assert admin.delete(f"{V}/{path}/{rows[0].id}").status_code == 404
        assert shown() == [rows[2].id, rows[1].id]
        assert admin.delete(f"{V}/{path}?upto={rows[1].id}").json() == {"removed": 1}  # the newer line stays
        assert shown() == [rows[2].id]
    assert admin.get(f"{V}/alerts").json()["unread"] == 1
    assert len(admin.get(f"{V}/users/{u.id}").json()["logins"]) == 1
    assert audit.alert(db, "info", "k0", "Alert 0") is False  # a removed alert does not come straight back
    assert admin.get(f"{V}/reports/logins?fmt=csv").text.count("Wrong password") == 3  # the record stays
    log = db.scalars(select(AuditLog.action).where(AuditLog.action.like("Removed%")).order_by(AuditLog.id)).all()
    assert log == ["Removed alert", "Removed all alerts", "Removed Wi-Fi login", "Removed all Wi-Fi logins"]
    assert admin.delete(f"{V}/audit/1").status_code in (404, 405)


def test_renew_voucher(admin, db):
    v = admin.post(f"{V}/vouchers", json={"count": 2, "valid_minutes": 120}).json()
    renew = lambda i, m=1440: admin.post(f"{V}/vouchers/{i}/renew", json={"valid_minutes": m})
    one, two = v[0]["id"], v[1]["id"]
    assert renew(one).status_code == 409  # not used yet
    u = db.get(User, one)
    left = lambda: (db.scalar(select(User.expires_at).where(User.id == one)) - utcnow()).total_seconds() / 60
    u.voucher.first_used_at, u.expires_at = utcnow(), utcnow() - timedelta(hours=5)
    db.commit()
    assert [x["status"] for x in admin.get(f"{V}/vouchers").json()] == ["unused", "expired"]
    assert not policy.check(db, u.username, MAC1).ok
    r = renew(one).json()
    assert r["status"] == "active" and abs(left() - 1440) < 1  # ended, so from now
    db.expire_all()
    assert policy.check(db, u.username, MAC1).ok
    renew(one, 120)
    db.commit()
    assert abs(left() - 1560) < 1  # running, so after the time that is left
    assert renew(one, 5).status_code == 422 and renew(99999).status_code == 404
    assert sign_in(db, "readonly").post(f"{V}/vouchers/{one}/renew", json={"valid_minutes": 120}).status_code == 403
    admin.post(f"{V}/vouchers/{one}/revoke")
    assert renew(one).status_code == 409
    assert [x["id"] for x in admin.get(f"{V}/vouchers").json()] == [two]  # a revoked one leaves the page
