"""The whole Wi-Fi login with real software: a phone's 802.1X client (eapol_test), FreeRADIUS and our service.

Skipped where freeradius or eapol_test is not installed. It does not involve an Aruba access point.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import worker
from app.models import LoginEvent, Plan, UsageDaily, User, Voucher, WifiSession
from app.util import utcnow
from tests.conftest import MAC1, MAC2, MAC3, URL

ROOT = Path(__file__).parents[2]
SRC = Path("/etc/freeradius/3.0")
SECRET = "nas-secret-nas-secret"
AUTH, ACCT, API = 21812, 21813, 28001
pytestmark = pytest.mark.skipif(not (shutil.which("freeradius") and shutil.which("eapol_test") and SRC.exists()),
                                reason="freeradius or eapol_test is not installed")


@pytest.fixture(scope="module")
def radius(tmp_path_factory, schema):
    d = tmp_path_factory.mktemp("radius")
    r = d / "raddb"
    shutil.copytree(SRC, r, symlinks=True)
    conf = (r / "radiusd.conf").read_text()
    for k, v in {"confdir": r, "raddbdir": r, "logdir": d, "run_dir": d, "db_dir": d}.items():
        conf = re.sub(rf"(?m)^{k} = .*", f"{k} = {v}", conf)
    (r / "radiusd.conf").write_text(re.sub(r"(?m)^\s*(user|group) = .*", "", conf))
    (r / "clients.wifi.conf").write_text(
        f'client t {{\n ipaddr = 127.0.0.1\n secret = "{SECRET}"\n require_message_authenticator = auto\n}}\n')
    subprocess.run([ROOT / "radius/install-config.sh", r], check=True)
    subprocess.run([ROOT / "radius/make-certs.sh", r / "certs", "wifi.office.local"], check=True)
    f = r / "sites-enabled/wifi"
    f.write_text(f.read_text().replace("port = 1812", f"port = {AUTH}").replace("port = 1813", f"port = {ACCT}"))
    f = r / "mods-enabled/rest"
    f.write_text(f.read_text().replace(":8001", f":{API}"))
    env = os.environ | {"DATABASE_URL": URL, "SPOOL_DIR": str(d)}
    log = open(d / "radius.log", "w")
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.radius_api:app", "--port", str(API)], env=env,
                           cwd=ROOT / "backend", stdout=log, stderr=log)
    fr = subprocess.Popen(["freeradius", "-X", "-d", r], env=env, stdout=log, stderr=log)
    for _ in range(60):
        time.sleep(0.25)
        if worker.radius_ping("127.0.0.1", AUTH, SECRET) and "running" in (d / "radius.log").read_text():
            break
    else:
        fr.kill(), api.kill()
        print((d / "radius.log").read_text()[-3000:])
        pytest.fail("FreeRADIUS did not start")
    yield d
    for p in (fr, api):
        p.terminate()
        p.wait(10)


def phone(d, user, password, mac, eap="PEAP", phase2='phase2="auth=MSCHAPV2"', outer=""):
    c = d / "wpa.conf"
    anon = f'anonymous_identity="{outer}"\n' if outer else ""
    c.write_text(f'network={{\nkey_mgmt=WPA-EAP\neap={eap}\nidentity="{user}"\npassword="{password}"\n{anon}'
                 f'ca_cert="{d}/raddb/certs/wifi-ca.pem"\ndomain_match="wifi.office.local"\n{phase2}\n}}\n')
    p = subprocess.run(["eapol_test", "-c", c, "-p", str(AUTH), "-s", SECRET, "-M", mac, "-t", "8", "-r", "0", "-N",
                        "32:s:nas1"], capture_output=True, text=True)
    return p.stdout.rstrip().endswith("SUCCESS"), p.stdout


def reasons(db):
    db.expire_all()
    return [(e.ok, e.reason) for e in db.scalars(select(LoginEvent).order_by(LoginEvent.id))]


def test_login_rules(db, make, radius):
    u = make(plan_id=db.scalar(select(Plan.id).where(Plan.name == "10 Mbps")))
    make("priya.nair", MAC2, 'Pa"ss\\ w0rd')
    ok, out = phone(radius, "rahul.sharma", "Wifi@1234", MAC1)
    assert ok, out[-1500:] + (radius / "radius.log").read_text()[-3000:]
    final = out[out.rindex("code=2 (Access-Accept)"):]
    assert "wifi-10m".encode().hex() in final and "Session-Timeout" in final and "Acct-Interim-Interval" in final
    assert not phone(radius, "rahul.sharma", "wrong-password", MAC1)[0]
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC3)[0]  # right password, unknown phone
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC2)[0]  # someone else's phone
    assert not phone(radius, "nobody", "Wifi@1234", MAC1)[0]
    u.status = "blocked"
    db.commit()
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1)[0]
    u.status, u.expires_at = "active", utcnow() - timedelta(minutes=1)
    db.commit()
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1)[0]
    assert reasons(db) == [(True, ""), (False, "Wrong password"), (False, "MAC not registered"),
                           (False, "MAC belongs to another user"), (False, "Username not found"),
                           (False, "Account blocked"), (False, "Account expired")]


def test_hidden_outer_name_does_not_help(db, make, radius):
    make(), make("vikas.yadav", MAC2, status="blocked")
    assert not phone(radius, "vikas.yadav", "Wifi@1234", MAC2, outer="rahul.sharma")[0]
    ok, out = phone(radius, "rahul.sharma", "Wifi@1234", MAC1, outer="anonymous")
    final = out[out.rindex("code=2 (Access-Accept)"):]
    assert ok and "Value: 'rahul.sharma'" in final  # so usage is counted for the real person


def test_other_methods_refused(db, make, radius):
    make()
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, "TTLS", 'phase2="auth=PAP"')[0]
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, "MD5", "")[0]
    p = subprocess.run(["radclient", "-x", "-r", "1", "-t", "2", f"127.0.0.1:{AUTH}", "auth", SECRET], text=True,
                       input=f"User-Name=rahul.sharma,User-Password=Wifi@1234,Calling-Station-Id={MAC1}",
                       capture_output=True)
    assert "Access-Accept" not in p.stdout  # the password alone, without the Wi-Fi login


def test_guest_voucher(db, make, radius):
    u = make("guest-abcde", None, kind="guest")
    db.add(Voucher(user_id=u.id, valid_minutes=60))
    db.commit()
    assert not phone(radius, "guest-abcde", "wrong", MAC2)[0]
    db.expire_all()
    assert db.get(User, u.id).devices == []  # a wrong password ties nothing
    assert phone(radius, "guest-abcde", "Wifi@1234", MAC1)[0]
    assert not phone(radius, "guest-abcde", "Wifi@1234", MAC2)[0]
    assert reasons(db)[-1] == (False, "Device limit reached")


def test_accounting(db, make, radius):
    make()
    for kind, down in (("Start", 0), ("Interim-Update", 5_000_000), ("Stop", 7_000_000)):
        r = subprocess.run(["radclient", "-x", f"127.0.0.1:{ACCT}", "acct", SECRET], text=True, capture_output=True,
                           input=f'User-Name=rahul.sharma,Calling-Station-Id=3c22fbc0c18a,Acct-Session-Id="a\\"b",'
                                 f"Acct-Status-Type={kind},Acct-Output-Octets={down},NAS-IP-Address=10.1.1.1,"
                                 f"Framed-IP-Address=10.0.0.7,Aruba-Location-Id=Reception,Aruba-Essid-Name=Office")
        assert "Accounting-Response" in r.stdout, r.stdout + r.stderr
    assert db.scalar(select(UsageDaily)).down_bytes == 7_000_000
    s = db.scalar(select(WifiSession))
    assert (s.ap, s.ssid, s.ip, bool(s.ended_at)) == ("Reception", "Office", "10.0.0.7", True)


def test_our_service_down_means_no_entry(db, make, radius):
    make()
    assert phone(radius, "rahul.sharma", "Wifi@1234", MAC1)[0]
    subprocess.run(["pkill", "-STOP", "-f", f"uvicorn app.radius_api:app --port {API}"], check=True)
    try:
        assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1)[0]
    finally:
        subprocess.run(["pkill", "-CONT", "-f", f"uvicorn app.radius_api:app --port {API}"], check=True)
