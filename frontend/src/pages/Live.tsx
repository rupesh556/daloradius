import { useEffect, useRef, useState, type PointerEvent } from "react";
import { post, type Session } from "../api";
import { Bars, Load, Meter, Table, Tag, Who, clock, since, size, useData, useShell } from "../ui";
import { Details } from "./Users";

interface Point { at: string; online: number }
interface Over {
  at: string; online: number; users: number; points: Point[]; used_today: number; devices: number; blocked_or_expired: number; guests_active: number;
  days: { day: string; bytes: number }[]; top: { id: number; full_name: string; bytes: number }[];
  refused: { username: string; reason: string; at: string }[];
}

function Plot({ pts }: { pts: Point[] }) {
  const box = useRef<HTMLDivElement>(null), [w, setW] = useState(0), [h, setH] = useState(0), [i, setI] = useState<number | null>(null);
  useEffect(() => { const o = new ResizeObserver(([e]) => { setW(e.contentRect.width); setH(e.contentRect.height); }); o.observe(box.current!); return () => o.disconnect(); }, []);
  const top = Math.max(4, Math.ceil(Math.max(...pts.map((p) => p.online)) * 1.15 / 4) * 4), t0 = +new Date(pts[0].at), t1 = Math.max(+new Date(pts[pts.length - 1].at), t0 + 1);
  const x = (p: Point) => ((+new Date(p.at) - t0) / (t1 - t0)) * (w - 34), y = (v: number) => h - 34 - (v / top) * (h - 50);
  const line = pts.map((p) => `${x(p)} ${y(p.online)}`).join("L"), last = pts.length - 1, c = pts[i ?? last];
  const move = (e: PointerEvent) => { const px = e.clientX - box.current!.getBoundingClientRect().left; setI(pts.reduce((b, p, k) => Math.abs(x(p) - px) < Math.abs(x(pts[b]) - px) ? k : b, 0)); };
  const n = Math.min(last, w < 340 ? 3 : 5);
  return <div className="plot" ref={box} onPointerMove={move} onPointerLeave={() => setI(null)}>{w > 0 && <><svg role="img" aria-label={`People online today, now ${pts[last].online}`}>
    {[1, 2, 3].map((k) => <g key={k}><path d={`M0 ${y(top * k / 4)}H${w}`} stroke="var(--ln)" /><text x={w - 8} y={y(top * k / 4) - 5} textAnchor="end" fill="var(--mut)" fontSize="13">{top * k / 4}</text></g>)}
    <path d={`M${line}L${x(pts[last])} ${h}L0 ${h}Z`} fill="var(--pri)" opacity=".13" /><path d={`M${line}`} fill="none" stroke="var(--pri)" strokeWidth="2.5" strokeLinejoin="round" />
    {last > 1 && Array.from({ length: n }, (_, k) => (k + .5) / n).map((f) => <text key={f} x={f * (w - 34)} y={h - 11} textAnchor="middle" fill="var(--mut)" fontSize="13">{clock(new Date(t0 + f * (t1 - t0)).toISOString())}</text>)}
    {i !== null && <path d={`M${x(c)} ${y(c.online)}V${h}`} stroke="var(--pri)" />}<circle r="6" fill="var(--pri)" stroke="var(--bg)" strokeWidth="3" cx={x(c)} cy={y(c.online)} /></svg>
    {i !== null && <div className="tip" style={{ display: "block", left: Math.max(76, Math.min(w - 76, x(c))), top: y(c.online) }}>{c.online} online, {clock(c.at)}</div>}</>}</div>;
}

export function Overview() {
  const q = useData<Over>("/overview", 30_000), { can, version } = useShell();
  useEffect(() => { if (version) void q.reload(); }, [version]);
  return <Load q={q}>{(o) => <div className="w">
    <div className="kp"><div><b>{o.online}</b><span>Online now, of {o.users} users</span></div><a href="#reports"><b>{size(o.used_today)}</b><span>Data used today</span></a><a href="#users"><b>{o.devices}</b><span>Devices allowed</span></a><a href="#users"><b>{o.blocked_or_expired}</b><span>Blocked or expired</span></a><a href="#vouchers"><b>{o.guests_active}</b><span>Guests active</span></a></div>
    <div className="g"><div>
      {can("sessions.view") && <section className="c"><div className="hd"><h2>On Wi-Fi now</h2></div><div className="now"><Online /></div></section>}
      <section className="c"><div className="hd"><h2>Data used in the last 7 days (GB)</h2></div><Bars days={o.days} /></section></div>
      <div><section className="c"><div className="hd"><h2>People online today</h2></div><Plot pts={o.points} /></section>
      <section className="c"><div className="hd"><h2>Refused logins today</h2></div>{o.refused.map((f, i) => <div className="li" key={i}><div><b>{f.username || "No username"}</b><small>{clock(f.at)}</small></div><Tag s={f.reason} tone="no" /></div>)}{!o.refused.length && <p className="s">None today.</p>}</section>
      <section className="c"><div className="hd"><h2>Most data today</h2></div>{o.top.map((t) => <div className="row" key={t.id}><b>{t.full_name}</b><span>{size(t.bytes)}</span><Meter part={t.bytes / Math.max(1, o.top[0].bytes)} /></div>)}{!o.top.length && <p className="s">No data used yet today.</p>}</section></div></div>
  </div>}</Load>;
}

/** Everyone on the Wi-Fi now, guests too. The list refreshes by itself. */
function Online() {
  const { can, ask, toast, drawer, refresh, version } = useShell();
  const d = useData<{ items: Session[]; at: string }>("/sessions", 10_000);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const drop = (s: Session) => ask({ title: `Disconnect ${s.full_name}?`, text: "Their Wi-Fi stops now. They can connect again unless you block the account.", button: "Disconnect", run: async () => { await post(`/sessions/${s.id}/disconnect`); refresh(); toast(`${s.full_name} disconnected`); } });
  return <Load q={d}>{(x) => <Table head={["User", "Connected for", "Used today", ""]} empty="Nobody is on the Wi-Fi right now."
    rows={x.items.map((s) => ({ key: s.id, cells: [<Who name={s.full_name} sub={`${s.guest ? "Guest" : s.username}, ${s.mac}`} onClick={s.guest || !s.user_id ? undefined : () => drawer(<Details id={s.user_id} />)} />,
      <div><span className="mac">{since(s.started_at)}</span><small className="s" style={{ display: "block" }}>{s.stale ? `No report since ${clock(s.updated_at)}` : s.ap || s.ip}</small></div>, <span className="mac">{size(s.used_today)}</span>,
      can("sessions.disconnect") ? <button className="btn d" onClick={() => drop(s)}>Disconnect</button> : null] }))} />}</Load>;
}
