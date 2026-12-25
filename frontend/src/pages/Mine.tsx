import type { FormEvent } from "react";
import { post } from "../api";
import { DrawerHead, Field, Load, Meter, PERIOD, Tag, day, size, useData, useSave, useShell, when } from "../ui";
import { Logo } from "../App";

interface Home {
  full_name: string; username: string; status: string; expires_on: string | null; plan: string; device_limit: number;
  devices: { mac: string; label: string; blocked: boolean }[]; quota: { limit: number; used: number; period: string } | null; blocked_sites: string[];
  history: { day: string; down: number; up: number }[]; sessions: { started_at: string; ended_at: string | null; bytes: number; ap: string }[]; logins: { at: string; ok: boolean; reason: string }[];
}

function Password() {
  const { drawer, toast } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = new FormData(e.currentTarget); void save(async () => { await post("/me/password", { current: f.get("a"), new: f.get("b") }); drawer(null); toast("Password changed. Now type the new one in your phone's Wi-Fi settings."); }); };
  return <><DrawerHead><h2>Change Wi-Fi password</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Current password" err={err.current}><input className="in" name="a" type="password" autoComplete="current-password" required /></Field><Field label="New password, 8 characters or more" err={err.new}><input className="in" name="b" type="password" autoComplete="new-password" minLength={8} required /></Field>
    <p className="s">Your phone disconnects until you type the new password in its Wi-Fi settings.</p><div className="ft"><button className="btn p" disabled={busy}>Change password</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}

export function Mine({ signOut }: { signOut: () => void }) {
  const d = useData<Home>("/me", 60_000), { drawer } = useShell();
  return <><div style={{ background: "var(--deep)", color: "#fff" }}><div style={{ maxWidth: 900, margin: "auto", padding: "18px 20px 0", display: "flex", justifyContent: "space-between", alignItems: "start" }}><Logo /><button className="btn" style={{ background: "transparent", color: "#fff", borderColor: "#ffffff80" }} onClick={signOut}>Sign out</button></div>
    {d.data && <div style={{ maxWidth: 900, margin: "auto", padding: "10px 20px 34px" }}><h1>{d.data.full_name}</h1><div className="fig" style={{ padding: "22px 0 0" }}><div><b>{size(d.data.history.at(-1)!.down + d.data.history.at(-1)!.up)}</b><span>Used today</span></div><div><b>{size(d.data.history.reduce((a, h) => a + h.down + h.up, 0))}</b><span>Used in 30 days</span></div><div><b>{d.data.plan}</b><span>Speed plan</span></div></div></div>}</div>
    <main style={{ maxWidth: 900, margin: "auto", padding: "28px 20px 56px" }}><Load q={d}>{(x) => <><Tag s={x.status} />
      {x.quota && <div className="row" style={{ marginTop: 14 }}><b>Data limit</b><span>{size(x.quota.used)} of {size(x.quota.limit)} {PERIOD[x.quota.period]}</span><Meter part={x.quota.used / x.quota.limit} /></div>}
      <dl><dt>Username</dt><dd>{x.username}</dd><dt>Expiry</dt><dd>{x.expires_on ? day(x.expires_on) : "None"}</dd><dt>My devices</dt><dd>{x.devices.map((v) => <div className="mac" key={v.mac}>{v.mac} {v.label && `(${v.label})`} {v.blocked && <Tag s="blocked" />}</div>)}{!x.devices.length && "None"}</dd><dt>Blocked sites</dt><dd>{x.blocked_sites.join(", ") || "None"}</dd></dl>
      <button className="btn" onClick={() => drawer(<Password />)}>Change Wi-Fi password</button>
      <h2 className="sec">Last 30 days (GB)</h2><Days h={x.history} />
      <h2 className="sec">My connections</h2>{x.sessions.map((s, i) => <div className="li" key={i}><div><b>{when(s.started_at)}</b><small>{s.ended_at ? `Ended ${when(s.ended_at).toLowerCase()}` : "Connected now"}{s.ap && `, ${s.ap}`}</small></div>{size(s.bytes)}</div>)}{!x.sessions.length && <p className="s">None yet.</p>}
      <h2 className="sec">My logins</h2>{x.logins.map((l, i) => <div className="li" key={i}><div>{when(l.at)}</div><Tag s={l.ok ? "accepted" : l.reason} tone={l.ok ? "ok" : "no"} /></div>)}{!x.logins.length && <p className="s">None yet.</p>}
      <p className="s" style={{ marginTop: 30 }}>The office records how much internet you use, and the names and times of sites you open on this Wi-Fi. It does not record messages, searches or page contents.</p></>}</Load></main></>;
}

function Days({ h }: { h: Home["history"] }) {
  const mx = Math.max(...h.map((d) => d.down + d.up), 1e8);
  return <><div className="bars" style={{ gap: 3, height: 130 }} role="img" aria-label="Data used on each of the last 30 days">{h.map((d) => <div key={d.day} className={d === h.at(-1) ? "t" : ""} title={`${day(d.day)}: ${size(d.down + d.up)}`}><i style={{ height: Math.max(2, ((d.down + d.up) / mx) * 115), marginBottom: 0 }} /></div>)}</div>
    <div className="hd s" style={{ marginTop: 6 }}><span>{day(h[0].day)}</span><span>Highest day {size(Math.max(...h.map((d) => d.down + d.up)))}</span><span>Today</span></div></>;
}
