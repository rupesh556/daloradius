"""The whole Wi-Fi login: a real phone-side 802.1X client (eapol_test) against our RADIUS server.

eapol_test is wpa_supplicant, the Wi-Fi software in Android and Linux, so it checks our server independently.
The login tests are skipped where it is not installed. No Aruba access point is involved.
"""
import hashlib
import hmac
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import worker
from app.models import Alert, LoginEvent, Nas, Plan, UsageDaily, User, Voucher, WifiSession
from app.radius import mschap, packet as px
from app.security import encrypt
from app.util import utcnow
from tests.conftest import MAC1, MAC2, MAC3, URL

ROOT = Path(__file__).parents[2]
SECRET = "nas-secret-nas-secret"
AUTH, ACCT = 21812, 21813
needs_phone = pytest.mark.skipif(not shutil.which("eapol_test"), reason="eapol_test is not installed")


class Radius:
    def __init__(self, folder):
        self.dir, self.log = folder, folder / "radius.log"

    def start(self, secret=SECRET, **env):
        self.p = subprocess.Popen([sys.executable, "-m", "app.radius.server"], cwd=ROOT / "backend",
                                  stdout=open(self.log, "a"), stderr=subprocess.STDOUT, env=os.environ | {
            "DATABASE_URL": URL, "SPOOL_DIR": str(self.dir), "RADIUS_AUTH_PORT": str(AUTH),
            "RADIUS_ACCT_PORT": str(ACCT), "RADIUS_CERT": f"{self.dir}/wifi-server.pem",
            "RADIUS_KEY": f"{self.dir}/wifi-server.key", "RADIUS_STATUS_SECRET": SECRET} | env)
        for _ in range(60):
            time.sleep(0.2)
            if worker.radius_ping("127.0.0.1", AUTH, secret):
                return self
        pytest.fail("The RADIUS server did not start\n" + self.log.read_text()[-3000:])

    def stop(self):
        self.p.terminate()
        self.p.wait(10)


@pytest.fixture(scope="module")
def radius(tmp_path_factory, schema):
    d = tmp_path_factory.mktemp("radius")
    subprocess.run([ROOT / "deploy/make-certs.sh", d, "wifi.office.local"], check=True)
    r = Radius(d).start()
    yield r
    r.stop()


def conf(d, user, password, eap="PEAP", phase2='phase2="auth=MSCHAPV2"', outer="", extra=""):
    c = d / f"wpa-{time.monotonic_ns()}.conf"
    anon = f'anonymous_identity="{outer}"\n' if outer else ""
    c.write_text(f'network={{\nkey_mgmt=WPA-EAP\neap={eap}\nidentity="{user}"\npassword="{password}"\n{anon}'
                 f'ca_cert="{d}/wifi-ca.pem"\ndomain_match="wifi.office.local"\n{phase2}\n{extra}\n}}\n')
    return c


def phone(r, user, password, mac, *a, secret=SECRET, wait="8", **kw):
    p = subprocess.run(["eapol_test", "-c", conf(r.dir, user, password, *a, **kw), "-p", str(AUTH), "-s", secret,
                        "-M", mac, "-t", wait, "-r", "0"], capture_output=True, text=True)
    return p.stdout.rstrip().endswith("SUCCESS"), p.stdout


def reasons(db):
    db.expire_all()
    return [(e.ok, e.reason) for e in db.scalars(select(LoginEvent).order_by(LoginEvent.id))]


def send(port, code, attrs, secret=SECRET, sign=True, auth=None):
    """One hand-made packet. Returns the reply, or None."""
    auth = auth or os.urandom(16)
    if code == px.ACCOUNTING_REQUEST:
        head = struct.pack("!BBH", code, 7, 20 + len(attrs))
        auth = hashlib.md5(head + bytes(16) + attrs + secret.encode()).digest()
    elif sign:
        blank = attrs + px.attr(80, bytes(16))
        head = struct.pack("!BBH", code, 7, 20 + len(blank))
        attrs += px.attr(80, hmac.new(secret.encode(), head + auth + blank, "md5").digest())
    return raw(port, struct.pack("!BBH", code, 7, 20 + len(attrs)) + auth + attrs)


def raw(port, data):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.7)
        s.sendto(data, ("127.0.0.1", port))
        try:
            return px.parse(s.recv(4096))
        except TimeoutError:
            return None


def test_password_proof_matches_the_standard():
    """The worked example in RFC 2759, section 9.2."""
    nt = bytes.fromhex("44EBBA8D5312B8D611474411F56989AE")
    ours, theirs = bytes.fromhex("5B5D7C7D7B3F2F3E3C2C602132262628"), bytes.fromhex("21402324255E262A28295F2B3A337C7E")
    answer = mschap.response(nt, ours, theirs, b"User")
    assert answer.hex().upper() == "82309ECD8D708B5EA08FAA3981CD83544233114A3D85D6DF"
    assert mschap.check(nt, ours, theirs, b"User", answer) == "S=407A5589115FD0D6209F510FE9C04566932CDA56"
    assert mschap.check(nt, ours, theirs, b"User", answer[:-1] + b"\0") == ""


@needs_phone
def test_login_rules(db, make, radius):
    u = make(plan_id=db.scalar(select(Plan.id).where(Plan.name == "10 Mbps")))
    make("priya.nair", MAC2, 'Pa"ss\\ w0rd')
    make("asha.rao", MAC3, "पासवर्ड१२३")
    ok, out = phone(radius, "rahul.sharma", "Wifi@1234", MAC1)
    assert ok, out[-1500:] + radius.log.read_text()[-3000:]
    assert "MPPE keys OK: 1  mismatch: 0" in out  # the phone and Aruba hold the same Wi-Fi keys
    final = out[out.rindex("code=2 (Access-Accept)"):]
    assert "wifi-10m".encode().hex() in final and "Session-Timeout" in final and "Acct-Interim-Interval" in final
    assert not phone(radius, "rahul.sharma", "wrong-password", MAC1)[0]
    assert not phone(radius, "rahul.sharma", "Wifi@1234", "DC:A6:32:93:E9:E0")[0]  # right password, unknown phone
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
    assert phone(radius, "Rahul.Sharma", "x", MAC1)[0] is False
    assert phone(radius, "asha.rao", "पासवर्ड१२३", MAC3)[0]


@needs_phone
def test_capitals_windows_names_and_small_messages(db, make, radius):
    make()
    assert phone(radius, "Rahul.Sharma", "Wifi@1234", MAC1)[0]
    assert phone(radius, "OFFICE\\rahul.sharma", "Wifi@1234", MAC1)[0]
    assert phone(radius, "rahul.sharma", "Wifi@1234", MAC1, extra="fragment_size=100")[0]
    assert phone(radius, "rahul.sharma", "Wifi@1234", MAC1, phase2='phase1="peapver=0"\nphase2="auth=MSCHAPV2"')[0]


@needs_phone
def test_hidden_outer_name_does_not_help(db, make, radius):
    make(), make("vikas.yadav", MAC2, status="blocked")
    assert not phone(radius, "vikas.yadav", "Wifi@1234", MAC2, outer="rahul.sharma")[0]
    ok, out = phone(radius, "rahul.sharma", "Wifi@1234", MAC1, outer="anonymous")
    final = out[out.rindex("code=2 (Access-Accept)"):]
    assert ok and "Value: 'rahul.sharma'" in final  # so usage is counted for the real person


@needs_phone
def test_other_methods_refused(db, make, radius):
    make()
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, "TTLS", 'phase2="auth=PAP"')[0]
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, "MD5", "")[0]
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, phase2='phase2="auth=GTC"')[0]
    old = 'phase1="tls_disable_tlsv1_2=1 tls_disable_tlsv1_1=0 tls_disable_tlsv1_0=0"\nphase2="auth=MSCHAPV2"'
    assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, phase2=old)[0]
    password = px.attr(1, "rahul.sharma") + px.attr(2, bytes(16)) + px.attr(31, MAC1)
    assert send(AUTH, 1, password).code == px.ACCESS_REJECT  # a password without the Wi-Fi login


@needs_phone
def test_phone_that_does_not_trust_us(db, make, radius, tmp_path):
    make()
    subprocess.run([ROOT / "deploy/make-certs.sh", tmp_path, "wifi.office.local"], check=True)  # another office's
    other = Radius(tmp_path)
    assert not phone(other, "rahul.sharma", "Wifi@1234", MAC1)[0]
    assert reasons(db) == [(False, "Phone did not accept the certificate")]


@needs_phone
def test_no_resumed_logins(db, make, radius):
    make()
    p = subprocess.run(["eapol_test", "-c", conf(radius.dir, "rahul.sharma", "Wifi@1234"), "-p", str(AUTH), "-s",
                        SECRET, "-M", MAC1, "-t", "8", "-r", "2"], capture_output=True, text=True)
    assert p.stdout.rstrip().endswith("SUCCESS") and reasons(db) == [(True, "")] * 3
    assert p.stdout.count("EAP-MSCHAPV2: Authentication succeeded") == 3  # the password was checked each time


@needs_phone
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


@needs_phone
def test_many_phones_at_once(db, make, radius):
    macs = [f"3C:22:FB:00:00:{i:02X}" for i in range(40)]
    for i, m in enumerate(macs):
        make(f"user.{i}", m)
    ps = [subprocess.Popen(["eapol_test", "-c", conf(radius.dir, f"user.{i}", "Wifi@1234" if i % 4 else "wrong"), "-p",
                            str(AUTH), "-s", SECRET, "-M", m, "-t", "15", "-r", "0"], stdout=subprocess.PIPE, text=True)
          for i, m in enumerate(macs)]
    assert [p.communicate()[0].rstrip().endswith("SUCCESS") for p in ps] == [bool(i % 4) for i in range(40)]


def test_usage_reports(db, make, radius):
    make()

    def acct(kind, down):
        body = (px.attr(1, "rahul.sharma") + px.attr(31, "3c22fbc0c18a") + px.attr(44, 'a"b') + px.attr(40, kind)
                + px.attr(43, down) + px.attr(4, bytes([10, 1, 1, 1])) + px.attr(8, bytes([10, 0, 0, 7]))
                + px.vendor(px.ARUBA, 6, "Reception") + px.vendor(px.ARUBA, 5, "Office") + px.attr(33, b"proxy"))
        return send(ACCT, 4, body)
    for kind, down in ((1, 0), (3, 5_000_000), (2, 7_000_000)):
        r = acct(kind, down)
        assert r.code == 5 and r.all(33) == [b"proxy"]
    assert db.scalar(select(UsageDaily)).down_bytes == 7_000_000
    s = db.scalar(select(WifiSession))
    assert (s.ap, s.ssid, s.ip, bool(s.ended_at)) == ("Reception", "Office", "10.0.0.7", True)
    assert send(ACCT, 4, px.attr(1, "x"), secret="someone-elses-secret") is None


def test_junk_and_forged_packets(db, make, radius):
    make()
    name = px.attr(79, struct.pack("!BBHB", 2, 1, 17, 1) + b"rahul.sharma") + px.attr(31, MAC1)
    assert send(AUTH, 1, name).code == px.ACCESS_CHALLENGE
    assert send(AUTH, 1, name, sign=False) is None  # no signature (BlastRADIUS)
    assert send(AUTH, 1, name, secret="someone-elses-secret") is None
    assert send(AUTH, 1, name + px.attr(24, os.urandom(16))).code == px.ACCESS_REJECT  # a login we never began
    a = send(AUTH, 1, name)  # one phone cannot carry on another's login
    body = px.attr(79, struct.pack("!BBHB", 2, a.first(79)[1], 6, 25) + b"\0")
    assert send(AUTH, 1, body + px.attr(24, a.first(24)) + px.attr(31, MAC2)).code == px.ACCESS_REJECT
    for n in range(300):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(os.urandom(n * 7 % 900), ("127.0.0.1", AUTH if n % 2 else ACCT))
    for junk in (b"\x01", b"\xff" * 5, b"\xa5" + b"\xff" * 40, b"\x80\xff\xff\xff\xff", b"\x00" + b"\x16\x03\x01" + bytes(50)):
        first = send(AUTH, 1, name)
        body = px.attr(79, struct.pack("!BBHB", 2, first.first(79)[1], 5 + len(junk), 25) + junk)
        r = send(AUTH, 1, body + px.attr(24, first.first(24)) + px.attr(31, MAC1))
        assert r.code in (px.ACCESS_CHALLENGE, px.ACCESS_REJECT)
    assert worker.radius_ping("127.0.0.1", AUTH, SECRET)
    assert not any(ok for ok, _ in reasons(db))
    assert "Traceback" not in radius.log.read_text()


@needs_phone
def test_access_point_list_is_followed(db, make, tmp_path):
    """No status secret here, so only the list in the panel counts, and a change needs no restart."""
    global AUTH, ACCT
    make()
    subprocess.run([ROOT / "deploy/make-certs.sh", tmp_path, "wifi.office.local"], check=True)
    keep, AUTH, ACCT = (AUTH, ACCT), 21822, 21823
    r = Radius(tmp_path)
    n = Nas(name="AP", ip="127.0.0.1", secret_enc=encrypt("first-secret-1234", "nas"), coa_port=3799)
    try:
        db.add(n)
        db.commit()
        r.start("first-secret-1234", RADIUS_STATUS_SECRET="")
        assert phone(r, "rahul.sharma", "Wifi@1234", MAC1, secret="first-secret-1234")[0]
        n.secret_enc = encrypt("second-secret-1234", "nas")
        db.commit()
        time.sleep(6)
        assert phone(r, "rahul.sharma", "Wifi@1234", MAC1, secret="second-secret-1234")[0]
        db.delete(n)
        db.commit()
        time.sleep(6)
        assert not phone(r, "rahul.sharma", "Wifi@1234", MAC1, secret="second-secret-1234", wait="2")[0]
        assert "not in the access point list" in db.scalar(select(Alert.message))
    finally:
        r.stop()
        AUTH, ACCT = keep


@needs_phone
def test_stopped_server_or_no_database_means_no_entry(db, make, radius):
    make()
    assert phone(radius, "rahul.sharma", "Wifi@1234", MAC1)[0]
    radius.p.send_signal(signal.SIGSTOP)
    try:
        assert not phone(radius, "rahul.sharma", "Wifi@1234", MAC1, wait="2")[0]
    finally:
        radius.p.send_signal(signal.SIGCONT)
