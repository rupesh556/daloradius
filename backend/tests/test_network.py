import asyncio
import hashlib
import socket
import struct
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import policy, run, sessions, sites, worker
from app.integrations.aruba import coa
from app.models import Alert, Device, LoginEvent, ServiceStatus, SiteBlock, SiteUse, UsageDaily, UsagePart, User, Voucher, WifiSession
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
    parts = db.scalars(select(UsagePart)).all()  # one, or two if the clock passed ten minutes just now
    assert sum(p.down_bytes for p in parts) == 2**32 + 5 and len(parts) < 3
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


# ---- Site blocking ----

def query(host, ident=b"\x12\x34"):
    return ident + b"\1\0\0\1" + bytes(6) + b"".join(bytes([len(p)]) + p.encode() for p in host.split(".")) + b"\0\0\1\0\1"


def reply(q):
    """One address, which the phone may keep for an hour."""
    return q[:2] + b"\x81\x80\0\1\0\1" + bytes(4) + q[12:] + b"\xc0\x0c\0\1\0\1" + (3600).to_bytes(4, "big") + b"\0\4\1\2\3\4"


def block(db, uid, *names):
    db.add_all(SiteBlock(user_id=uid, site=x) for x in names)
    db.commit()


def test_dns_blocks_one_user_only(db, make):
    a, b = make(), make("neha.verma", MAC2)
    block(db, a.id, "youtube.com", "example.org")
    acct("Start")
    acct("Start", User_Name="neha.verma", Calling_Station_Id=MAC2, Acct_Session_Id="S2", Framed_IP_Address="10.0.0.8")
    st = sites.State()
    st.refresh()

    class Up(asyncio.DatagramProtocol):
        def connection_made(self, t):
            self.t = t

        def datagram_received(self, d, addr):
            self.t.sendto(reply(d), addr)

    async def go():
        up, _ = await asyncio.get_running_loop().create_datagram_endpoint(Up, local_addr=("127.0.0.1", 15353))
        s = sites.Server(st, [("127.0.0.1", 15399), ("127.0.0.1", 15353)])  # the first one is down

        async def code(host, ip):
            r = await s.answer(query(host), ip)
            assert r[:2] == b"\x12\x34" and r[2] & 0x80
            return r[3] & 15
        for host in ("youtube.com", "WWW.YouTube.com", "rr3---sn-x.googlevideo.com", "youtubei.googleapis.com", "a.example.org"):
            assert await code(host, "10.0.0.7") == 3, host
            assert await code(host, "10.0.0.8") == 0, host
        for host in ("google.com", "notyoutube.com", "youtube.com.example.net"):
            assert await code(host, "10.0.0.7") == 0, host
        assert await code("dns.google", "10.0.0.8") == 3  # nobody may use a private DNS
        r = await s.answer(query("google.com"), "10.0.0.7")
        assert r[-10:-6] == (60).to_bytes(4, "big") and r[-4:] == b"\1\2\3\4"
        assert await s.answer(query("google.com"), "8.8.4.4") is None  # not a public DNS server
        for bad in (b"", b"\0" * 12, query("a.b")[:-3], reply(query("a.b")), bytes(12) + b"\xff" * 9):
            assert await s.answer(bad, "10.0.0.7") is None
        up.close()
        assert (await sites.Server(st, [("127.0.0.1", 15399)]).answer(query("google.com"), "10.0.0.7"))[3] & 15 == 2
    asyncio.run(go())


def test_dns_answer_cut_short_is_passed_on():
    whole = reply(query("google.com"))
    for n in range(len(whole)):
        assert sites.short_lived(whole[:n]) == whole[:n]


def test_address_of_a_new_connection(db, make):
    """Aruba sends the address some minutes after a phone connects. A block must not wait for it."""
    u = make()
    acct("Start")
    acct("Stop")
    acct("Start", Acct_Session_Id="S2", Framed_IP_Address="")
    st = sites.State()
    st.refresh()
    assert st.users == {"10.0.0.7": u.id}
    make("neha.verma", MAC2)
    acct("Start", User_Name="neha.verma", Calling_Station_Id=MAC2, Acct_Session_Id="S3")  # the address is someone else's now
    st.refresh()
    assert st.users != {"10.0.0.7": u.id} and len(st.users) == 1


def test_which_name_means_a_site_was_opened():
    for host, site in {"www.youtube.com": "youtube.com", "rr3---sn-x.googlevideo.com": "youtube.com", "e1.whatsapp.net": "whatsapp.com",
                       "mail.google.com": "mail.google.com", "www.example.com": "example.com", "example.co.in": "example.co.in",
                       "www.google.com": "", "graph.facebook.com": "", "api.example.com": "", "connectivitycheck.gstatic.com": "",
                       "localhost": "", "7.0.0.10.in-addr.arpa": "", "": ""}.items():
        assert sites.used(host) == site, host


def test_sites_used_are_saved(db, make):
    u, g = make(), make("guest-abcde", MAC2, kind="guest")
    st = sites.State(users={"10.0.0.7": u.id, "10.0.0.8": g.id})
    for ip in ("10.0.0.7", "10.0.0.8", "10.0.0.9"):
        for host in ("www.youtube.com", "i.ytimg.com", "ads.example.com"):
            st.note(ip, host)
    assert len(st.seen) in (2, 4)  # the clock may pass an hour
    sites.save_seen(st.seen)
    sites.save_seen(st.seen)
    sites.save_seen({k: 1 for k in st.seen})
    rows = db.scalars(select(SiteUse)).all()
    assert {(r.user_id, r.site) for r in rows} == {(u.id, "youtube.com")}  # nothing about guests or unknown phones
    assert rows[0].parts & 1 and 1 <= rows[0].parts.bit_count() <= 3


def test_health_shows_where_lookups_come_from(db, make):
    make()
    acct("Start")
    st = sites.State()
    st.refresh()
    assert "No lookups" in st.report()[1]
    st.asked[-1].update({"10.0.0.99": 4})
    assert st.report() == ("degraded", "Lookups in 5 minutes: 0 from connected users, 4 from unknown addresses (10.0.0.99)")
    st.asked[-1].update({"10.0.0.7": 2})
    sites.save_report(st)
    sites.save_report(st)
    worker.health(db)
    s = db.get(ServiceStatus, sites.SERVICE)
    assert s.shown == "healthy" and s.detail.startswith("Lookups in 5 minutes: 2 from connected users, 4")


def test_the_application_is_one_line(db, monkeypatch):
    monkeypatch.setattr(worker.time, "sleep", lambda _: None)
    one = [("RADIUS server 1", "127.0.0.1", 1812, "s")]

    def shown(ok, servers=one):
        monkeypatch.setattr(worker, "radius_ping", lambda *a: ok)
        worker.health(db, servers)
        return {s.name: s.status for s in db.scalars(select(ServiceStatus)) if s.name not in ("Database", "Wi-Fi certificate")}
    for old in ("RADIUS server 1", "Background worker"):  # from an earlier version
        db.add(ServiceStatus(name=old, status="healthy", checked_at=utcnow()))
    db.commit()
    assert shown(True) == {"Wi-Fi Manager": "healthy"}
    assert shown(False) == {"Wi-Fi Manager": "down"} == shown(False)
    assert len(list(db.scalars(select(Alert).where(Alert.message.like("Wi-Fi Manager is down. Wi-Fi login%"))))) == 1
    assert shown(True) == {"Wi-Fi Manager": "healthy"}
    assert shown(True, one + [("RADIUS server 2", "127.0.0.1", 1813, "s")])["RADIUS server 2"] == "healthy"


def test_quiet_aruba_has_no_label(db, make, nas):
    def shown():
        worker.health(db)
        db.expire_all()
        return db.get(ServiceStatus, "Aruba: Instant").shown
    make()
    assert shown() == ""
    acct("Start")
    assert shown() == "healthy"
    db.expire_all()
    nas.last_seen_at = utcnow() - timedelta(minutes=30)
    db.add(LoginEvent(username="rahul.sharma", nas_ip="127.0.0.1", ok=True, at=utcnow() - timedelta(hours=1)))
    db.commit()
    assert shown() == ""
    db.add(LoginEvent(username="rahul.sharma", nas_ip="127.0.0.1", ok=True, at=utcnow() - timedelta(minutes=10)))
    db.commit()
    assert shown() == "degraded"  # someone is on, but Aruba does not report them


# ---- The one service ----

def test_only_the_failed_part_starts_again(monkeypatch):
    monkeypatch.setattr(run, "AGAIN", 0.05)
    n, stop = {"good": 0, "bad": 0, "exits": 0}, threading.Event()

    def good():
        n["good"] += 1
        stop.wait(10)

    def bad():
        n["bad"] += 1
        raise RuntimeError("x")

    def exits():
        n["exits"] += 1
        raise SystemExit(1)
    threads = run.start({"good": good, "bad": bad, "exits": exits}, stop)
    time.sleep(0.6)
    stop.set()
    for t in threads.values():
        t.join(2)
        assert not t.is_alive()
    assert n["good"] == 1 and n["bad"] > 2 and n["exits"] > 2


def test_parts_of_this_machine(monkeypatch):
    s = run.settings()
    assert list(run.chosen()) == ["panel", "worker", "radius"]  # no DNS address set
    monkeypatch.setattr(s, "dns_listen", "10.0.0.1")
    monkeypatch.setattr(s, "dns_upstream", "10.0.0.2")
    assert list(run.chosen()) == ["panel", "worker", "radius", "dns"]
    monkeypatch.setattr(s, "parts", "radius")
    assert list(run.chosen()) == ["radius"]
