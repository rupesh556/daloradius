import { useEffect, useRef, useState, type FormEvent, type PointerEvent } from "react";
import { del, post, put, type Plan, type Session } from "../api";
import { Bars, DrawerHead, Field, Load, Meter, PERIOD, SiteName, Table, Tag, Who, clock, mins, since, size, speed, useData, useSave, useShell } from "../ui";
import { Details, Search } from "./Users";

interface Point { at: string; online: number }
interface Over {
  at: string; online: number; users: number; points: Point[]; used_today: number; devices: number; blocked_or_expired: number; guests_active: number;
  days: { day: string; bytes: number }[]; top: { id: number; full_name: string; bytes: number }[];
  refused: { username: string; reason: string; at: string }[]; services: { name: string; status: string }[];
}

function Plot({ pts }: { pts: Point[] }) {
  const box = useRef<HTMLDivElement>(null), [w, setW] = useState(0), [h, setH] = useState(0), [i, setI] = useState<number | null>(null);
  useEffect(() => { const o = new ResizeObserver(([e]) => { setW(e.contentRect.width); setH(e.contentRect.height); }); o.observe(box.current!); return () => o.disconnect(); }, []);
  const top = Math.max(4, Math.ceil(Math.max(...pts.map((p) => p.online)) * 1.15 / 4) * 4), t0 = +new Date(pts[0].at), t1 = Math.max(+new Date(pts[pts.length - 1].at), t0 + 1);
  const x = (p: Point) => ((+new Date(p.at) - t0) / (t1 - t0)) * (w - 34), y = (v: number) => h - 34 - (v / top) * (h - 70);
  const line = pts.map((p) => `${x(p)} ${y(p.online)}`).join("L"), last = pts.length - 1, c = pts[i ?? last];
  const move = (e: PointerEvent) => { const px = e.clientX - box.current!.getBoundingClientRect().left; setI(pts.reduce((b, p, k) => Math.abs(x(p) - px) < Math.abs(x(pts[b]) - px) ? k : b, 0)); };
  const n = Math.min(last, w < 500 ? 3 : 5);
  return <div className="plot" ref={box} onPointerMove={move} onPointerLeave={() => setI(null)}>{w > 0 && <><svg role="img" aria-label={`People online today, now ${pts[last].online}`}>
    {[1, 2, 3].map((k) => <g key={k}><path d={`M0 ${y(top * k / 4)}H${w}`} stroke="#ffffff22" /><text x={w - 8} y={y(top * k / 4) - 5} textAnchor="end" fill="#cdd3f7" fontSize="13">{top * k / 4}</text></g>)}
    <path d={`M${line}L${x(pts[last])} ${h}L0 ${h}Z`} fill="#4c63ea" /><path d={`M${line}`} fill="none" stroke="#fff" strokeWidth="2.5" strokeLinejoin="round" />
    {last > 1 && Array.from({ length: n }, (_, k) => (k + .5) / n).map((f) => <text key={f} x={f * (w - 34)} y={h - 11} textAnchor="middle" fill="#fff" fontSize="13">{clock(new Date(t0 + f * (t1 - t0)).toISOString())}</text>)}
    {i !== null && <path d={`M${x(c)} ${y(c.online)}V${h}`} stroke="#fff" />}<circle r="6" fill="#fff" stroke="#17237a" strokeWidth="3" cx={x(c)} cy={y(c.online)} /></svg>
    {i !== null && <div className="tip" style={{ display: "block", left: Math.max(76, Math.min(w - 76, x(c))), top: y(c.online) }}>{c.online} online, {clock(c.at)}</div>}</>}</div>;
}

export function Overview() {
  const q = useData<Over>("/overview", 30_000), { version } = useShell();
  useEffect(() => { if (version) void q.reload(); }, [version]);
  return <Load q={q}>{(o) => <>
    <section className="hero"><div><div className="big">{o.online}</div><p className="lead">{o.online === 1 ? "person" : "people"} online now</p><p>out of {o.users} users, at {clock(o.at)}</p></div><Plot pts={o.points} /></section>
    <div className="kp"><a href="#limits"><b>{size(o.used_today)}</b><span>Data used today</span></a><a href="#devices"><b>{o.devices}</b><span>Devices allowed</span></a><a href="#users"><b>{o.blocked_or_expired}</b><span>Blocked or expired</span></a><a href="#vouchers"><b>{o.guests_active}</b><span>Guests active</span></a></div>
    <div className="g"><section><div className="hd"><h2>Data used in the last 7 days (GB)</h2></div><Bars days={o.days} /></section>
      <section><div className="hd"><h2>Most data today</h2><a href="#users">All users</a></div>{o.top.map((t) => <div className="row" key={t.id}><b>{t.full_name}</b><span>{size(t.bytes)}</span><Meter part={t.bytes / Math.max(1, o.top[0].bytes)} /></div>)}{!o.top.length && <p className="s">No data used yet today.</p>}</section>
      <section><div className="hd"><h2>Refused logins today</h2></div>{o.refused.map((f, i) => <div className="li" key={i}><div><b>{f.username || "No username"}</b><small>{clock(f.at)}</small></div><Tag s={f.reason} tone="no" /></div>)}{!o.refused.length && <p className="s">None today.</p>}</section>
      <section><div className="hd"><h2>Services</h2><a href="#system">Details</a></div>{o.services.map((s) => <div className="li" key={s.name}><div style={{ paddingBlock: 10 }}>{s.name}</div><Tag s={s.status} /></div>)}{!o.services.length && <p className="s">The background worker has not reported yet.</p>}</section></div>
  </>}</Load>;
}

export function Sessions() {
  const [q, setQ] = useState(""), { can, ask, toast, drawer, refresh, version } = useShell();
  const d = useData<{ items: Session[]; at: string }>("/sessions", 10_000);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const hit = (s: Session) => `${s.full_name} ${s.username} ${s.mac} ${s.mac.replaceAll(":", "")}`.toLowerCase().includes(q.trim().toLowerCase());
  const drop = (s: Session) => ask({ title: `Disconnect ${s.full_name}?`, text: "Their Wi-Fi stops now. They can connect again unless you block the account.", button: "Disconnect", run: async () => { await post(`/sessions/${s.id}/disconnect`); refresh(); toast(`${s.full_name} disconnected`); } });
  return <div className="w"><p className="s" style={{ marginBottom: 14 }}>Who is on the office Wi-Fi now, and which app each person is using.{d.data && ` Updated ${clock(d.data.at)}.`}</p>
    <div className="bar"><Search v={q} set={setQ} label="Search user or MAC" /></div>
    <Load q={d}>{(x) => <Table head={["User", "Using now", "On this app today", "MAC address", "Connected for", "Used today", ""]} empty={q ? "Nothing matches. Clear the search." : "Nobody is on the Wi-Fi right now."}
      rows={x.items.filter(hit).map((s) => ({ key: s.id, cells: [<Who name={s.full_name} sub={s.guest ? `${s.username}, guest` : s.username} onClick={s.guest || !s.user_id ? undefined : () => drawer(<Details id={s.user_id} />)} />,
        s.app ? <SiteName {...s.app} /> : <span className="s">Nothing active</span>, s.app ? <span className="mac">{mins(s.app.minutes)}</span> : "", <span className="mac">{s.mac}</span>,
        <div><span className="mac">{since(s.started_at)}</span><small className="s" style={{ display: "block" }}>{s.stale ? `No report since ${clock(s.updated_at)}` : s.ap || s.ip}</small></div>, <span className="mac">{size(s.used_today)}</span>,
        can("sessions.disconnect") ? <button className="btn d" onClick={() => drop(s)}>Disconnect</button> : null] }))} />}</Load></div>;
}

function PlanForm({ p }: { p?: Plan }) {
  const { drawer, refresh, toast, ask } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget), k = (n: string) => Math.round((Number(f.get(n)) || 0) * 1000);
    const b = { name: String(f.get("name")).trim(), down_kbps: k("down"), up_kbps: k("up"), aruba_role: String(f.get("role")).trim() };
    void save(async () => { await (p ? put(`/plans/${p.id}`, b) : post("/plans", b)); refresh(); drawer(null); toast("Speed plan saved"); });
  };
  return <><DrawerHead><h2>{p ? "Edit speed plan" : "New speed plan"}</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Name" err={err.name}><input className="in" name="name" defaultValue={p?.name} required maxLength={60} /></Field>
    <div className="two"><Field label="Download Mbps (0 for no limit)" err={err.down_kbps}><input className="in" name="down" type="number" min="0" step="0.5" defaultValue={(p?.down_kbps ?? 0) / 1000} /></Field><Field label="Upload Mbps (0 for no limit)" err={err.up_kbps}><input className="in" name="up" type="number" min="0" step="0.5" defaultValue={(p?.up_kbps ?? 0) / 1000} /></Field></div>
    <Field label="Role name on Aruba" err={err.aruba_role}><input className="in" name="role" defaultValue={p?.aruba_role} placeholder="wifi-10m" /></Field>
    <p className="s">Make a role with this exact name and speed in Aruba Instant. Aruba applies the speed; this panel only sends the role name. If you change the speed here, change it on Aruba too.</p>
    <div className="ft"><button className="btn p" disabled={busy}>Save plan</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button>
      {p && <button type="button" className="btn d" onClick={() => ask({ title: `Remove ${p.name}?`, text: "You can remove a plan only when no user has it.", button: "Remove plan", run: async () => { await del(`/plans/${p.id}`); refresh(); drawer(null); toast("Speed plan removed"); } })}>Remove</button>}</div></form></>;
}

export function Limits() {
  const plans = useData<Plan[]>("/plans"), lim = useData<{ id: number; full_name: string; used: number; limit: number; period: string }[]>("/limits", 60_000), { can, drawer, version } = useShell();
  useEffect(() => { if (version) { void plans.reload(); void lim.reload(); } }, [version]);
  return <div className="w"><div className="nt">Speed limits work only after the matching role is made on Aruba and tested there.</div>
    <Load q={plans}>{(ps) => <div className="cd">{ps.map((p) => <div className="c" key={p.id}><h3 className="s">{p.aruba_role ? `Aruba role ${p.aruba_role}` : "Default Aruba role"}</h3><div className="n">{p.name}</div>
      <p>{p.down_kbps || p.up_kbps ? `${speed(p.down_kbps)} down, ${speed(p.up_kbps)} up` : "No speed limit"}</p><p>{p.users} {p.users === 1 ? "user" : "users"}</p>{can("plans.edit") && <div className="ft"><button className="btn" onClick={() => drawer(<PlanForm p={p} />)}>Edit</button></div>}</div>)}
      {can("plans.edit") && <div className="c" style={{ display: "grid", placeItems: "center", borderStyle: "dashed" }}><button className="btn" onClick={() => drawer(<PlanForm />)}>New speed plan</button></div>}</div>}</Load>
    <h2 className="sec">Closest to their data limit</h2>
    <Load q={lim}>{(l) => l.length ? <>{l.map((x) => { const p = x.used / x.limit; return <div className="row" key={x.id}><b>{x.full_name}</b><span>{size(x.used)} of {size(x.limit)} {PERIOD[x.period]} {p >= 1 ? <Tag s="Limit reached" tone="no" /> : p >= .8 ? <Tag s="Over 80%" tone="wa" /> : null}</span><Meter part={p} /></div>; })}</>
      : <p className="s">No user has a data limit. Set one in the user's form.</p>}</Load></div>;
}
