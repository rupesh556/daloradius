import hashlib
import socket
import struct
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import policy, sessions, worker
from app.integrations.aruba import coa
from app.models import Alert, Device, LoginEvent, UsageDaily, User, Voucher, WifiSession
from app.radius import decide
from app.util import utcnow
from tests.conftest import MAC1, MAC2, MAC3


def ask(user, mac):
    return bool(decide.look_up(user, mac).nt_hash)


def acct(kind, up=0, down=0, **kw):
    decide.account({"Acct-Status-Type": kind, "Acct-Session-Id": "S1", "NAS-IP-Address": "127.0.0.1",
                    "User-Name": "rahul.sharma", "Calling-Station-Id": "3c22fbc0c18a", "Framed-IP-Address": "10.0.0.7",
                    "Acct-Input-Octets": up, "Acct-Output-Octets": down}
                   | {k.replace("_", "-"): v for k, v in kw.items()})


class FakeAp(threading.Thread):
    """Answers Disconnect-Requests the way RFC 5176 says, checking our signature."""

    def __init__(self, code=41, secret=b"nas-secret-nas-secret", error=0):
        super().__init__(daemon=True)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("127.0.0.1", 13799))
        self.s.settimeout(0.05)
        self.done = False
        self.code, self.secret, self.error, self.seen = code, secret, error, []
        self.start()

    def run(self):
        while not self.done:
            try:
                d, a = self.s.recvfrom(4096)
            except TimeoutError:
                continue
            assert hashlib.md5(d[:4] + bytes(16) + d[20:] + b"nas-secret-nas-secret").digest() == d[4:20]
            self.seen.append(d)
            at = struct.pack("!BBI", 101, 6, self.error) if self.error else b""
            h = struct.pack("!BBH", self.code, d[1], 20 + len(at))
            self.s.sendto(h + hashlib.md5(h + d[4:20] + at + self.secret).digest() + at, a)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.done = True
        self.join()
        self.s.close()


# ---- Who may connect ----

def test_rules(db, make):
    u, _ = make(), make("priya.nair", MAC2)
    assert ask("rahul.sharma", "3C-22-FB-C0-C1-8A") and ask("RAHUL.sharma", MAC1)
    for user, mac, why in (("nobody", MAC1, policy.NOT_FOUND), ("rahul.sharma", MAC3, policy.NO_MAC),
                           ("rahul.sharma", MAC2, policy.OTHER_MAC), ("rahul.sharma", "", policy.NO_MAC)):
        assert not ask(user, mac)
        assert policy.check(db, user, mac).reason == why
    for change, why in (({"status": "blocked"}, policy.BLOCKED), ({"expires_at": utcnow()}, policy.EXPIRED),
                        ({"starts_at": utcnow() + timedelta(days=1)}, policy.NOT_STARTED)):
        old = {k: getattr(u, k) for k in change}
        for k, v in change.items():
            setattr(u, k, v)
        db.commit()
        assert not ask("rahul.sharma", MAC1) and policy.check(db, "rahul.sharma", MAC1).reason == why
        for k, v in old.items():
            setattr(u, k, v)
        db.commit()
    db.scalar(select(Device).where(Device.mac == MAC1)).blocked = True
    db.commit()
    assert not ask("rahul.sharma", MAC1)


def test_refused_reason_is_saved(db, make):
    make()
    for mac in (MAC1, MAC3):
        decide.refuse("rahul.sharma", mac, "")
    assert [e.reason for e in db.scalars(select(LoginEvent).order_by(LoginEvent.id))] == [policy.WRONG_PASSWORD,
                                                                                         policy.NO_MAC]
    assert "not registered" in db.scalar(select(Alert.message))


def test_voucher_binds_first_phone(db, make):
    u = make("guest-abcde", None, kind="guest")
    db.add(Voucher(user_id=u.id, valid_minutes=120))
    db.commit()
    assert ask("guest-abcde", MAC1) and ask("guest-abcde", MAC2)  # nothing tied yet
    assert decide.accept("guest-abcde", MAC1, "") == ""
    assert decide.accept("guest-abcde", MAC2, "") == policy.DEVICE_LIMIT
    assert not ask("guest-abcde", MAC2) and ask("guest-abcde", MAC1)
    db.expire_all()
    left = db.get(User, u.id).expires_at - utcnow()
    assert timedelta(minutes=118) < left <= timedelta(minutes=120)


def test_first_voucher_login_ends_with_the_voucher(db, make):
    u = make("guest-abcde", None, kind="guest")
    db.add(Voucher(user_id=u.id, valid_minutes=60))
    db.commit()
    assert decide.look_up("guest-abcde", MAC1).seconds == 3600


def test_password_guessing_is_stopped(db, make):
    make()
    for _ in range(decide.MOST_WRONG):
        assert ask("rahul.sharma", MAC1)
        decide.refuse("rahul.sharma", MAC1, "")
    assert decide.look_up("rahul.sharma", MAC1).reason == policy.TOO_MANY
    db.query(LoginEvent).update({"at": utcnow() - timedelta(minutes=11)})
    db.commit()
    assert ask("rahul.sharma", MAC1)


# ---- Usage ----

def test_accounting_counts_once(db, make):
    make()
    acct("Start")
    acct("Interim-Update", 100, 1000)
    acct("Interim-Update", 100, 1000)  # repeated packet
    acct("Interim-Update", 50, 500)  # late packet
    acct("Stop", 200, 5, Acct_Output_Gigawords=1, Acct_Terminate_Cause="User-Request")
    d = db.scalar(select(UsageDaily))
    assert (d.up_bytes, d.down_bytes) == (200, 2**32 + 5)
    s = db.scalar(select(WifiSession))
    assert s.ended_at and s.end_reason == "User-Request" and s.ip == "10.0.0.7"


def test_ap_restart_ends_sessions(db, make):
    make()
    acct("Start")
    decide.account({"Acct-Status-Type": "Accounting-On", "NAS-IP-Address": "127.0.0.1"})
    assert db.scalar(select(WifiSession)).end_reason == "Access point restarted"


def test_database_down_keeps_events(db, make, monkeypatch):
    make()
    from sqlalchemy import create_engine
    good, dead = decide.engine(), create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")
    monkeypatch.setattr(decide, "read_engine", lambda: good)
    monkeypatch.setattr(decide, "engine", lambda: dead)
    assert ask("rahul.sharma", MAC1) and not ask("rahul.sharma", MAC3)
    assert decide.accept("rahul.sharma", MAC1, "") == ""
    acct("Interim-Update", 7, 9)
    assert db.scalar(select(WifiSession)) is None
    with pytest.raises(Exception):
        decide.replay()
    monkeypatch.setattr(decide, "engine", lambda: good)
    assert decide.replay() == 2 and decide.replay() == 0
    assert db.scalar(select(UsageDaily)).down_bytes == 9 and db.scalar(select(LoginEvent)).ok


# ---- Disconnect ----

def test_disconnect_reports_the_truth(db, make, nas):
    make()
    acct("Start")
    s = db.scalar(select(WifiSession))
    assert "did not answer" in coa.disconnect("127.0.0.1", 13799, "x", "u", MAC1, "S1", 0.1, 1).message \
        or "refused" in coa.disconnect("127.0.0.1", 13799, "x", "u", MAC1, "S1", 0.1, 1).message
    with FakeAp(42, error=501):
        assert not sessions.drop(db, s, "x").ok and not s.ended_at
    with FakeAp(secret=b"someone-else"):
        assert "signed" in sessions.drop(db, s, "x").message and not s.ended_at
    with FakeAp():
        assert sessions.drop(db, s, "Test").ok and s.ended_at


def test_expired_user_goes_offline(db, make, nas):
    u = make(expires_at=utcnow() + timedelta(days=2))
    acct("Interim-Update", 0, 900_000)
    worker.warn(db), worker.warn(db)
    assert [a.message.split(" on ")[0] for a in db.scalars(select(Alert))] == ["Rahul Sharma's account ends"]
    assert worker.enforce(db) == 0
    u.expires_at = utcnow()
    db.commit()
    with FakeAp() as ap:
        assert worker.enforce(db) == 1 and len(ap.seen) == 1
    assert not ask("rahul.sharma", MAC1)
    acct("Start", Acct_Session_Id="S2")
    assert worker.enforce(db) == 0  # no access point answers now
    assert any("could not be disconnected" in a.message for a in db.scalars(select(Alert)))


def test_silent_session_is_not_shown_online(db, make):
    make()
    acct("Start")
    db.scalar(select(WifiSession)).updated_at = utcnow() - timedelta(hours=1)
    db.commit()
    assert worker.close_stale(db) == 1
