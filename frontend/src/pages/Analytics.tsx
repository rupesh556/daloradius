import { useEffect, useState, type ReactNode } from "react";
import type { User } from "../api";
import { Load, Meter, Who, clock, mins, size, useData, useLate, useShell, when } from "../ui";
import { UsedSites, useTime } from "./Sites";
import { Search } from "./Users";

interface Data {
  up: number; down: number; before: number; people: number; step: "part" | "hour" | "day"; points: { at: string; bytes: number }[]; hours: number[];
  users: { id: number; guest: boolean; name: string; bytes: number }[]; departments: { name: string; bytes: number }[]; sites: { name: string; users: number; minutes: number }[] | null;
}
const hour = (h: number) => `${h % 12 || 12} ${h < 12 ? "am" : "pm"}`;

/** Upright bars of one measure. The value shows when a bar is pointed at or touched. */
function Columns({ of, label }: { of: { name: string; tip: string; n: number }[]; label: string }) {
  const [i, set] = useState<number | null>(null), max = Math.max(...of.map((x) => x.n)) || 1, every = Math.ceil(of.length / 6);
  return <div className="co" role="img" aria-label={`${label}. ${of.length > 31 ? "" : of.map((x) => x.tip).join("; ")}`} onPointerLeave={() => set(null)}>
    <div className="cb">{of.map((x, k) => <div key={k} className={k === i ? "on" : ""} onPointerEnter={() => set(k)} onPointerDown={() => set(k)}><i style={{ blockSize: `${x.n / max * 100}%` }} /></div>)}</div>
    <div className="cx">{of.map((x, k) => k % every === 0 && <span key={k} style={{ left: `${(k + .5) / of.length * 100}%` }}>{x.name}</span>)}</div>
    {i !== null && of[i] && <div className="tip" style={{ display: "block", top: `${(1 - of[i].n / max) * 170}px`, left: `clamp(80px, ${(i + .5) / of.length * 100}%, calc(100% - 80px))` }}>{of[i].tip}</div>}</div>;
}

const Ranked = ({ of, empty }: { of: { key: string | number; name: ReactNode; text: string; n: number }[]; empty: string }) => of.length
  ? <>{of.map((x) => <div className="row" key={x.key}><b>{x.name}</b><span>{x.text}</span><Meter part={x.n / Math.max(1, of[0].n)} /></div>)}</> : <p className="s">{empty}</p>;

/** Finds one user by name, username or MAC. */
function PickUser({ u, set }: { u: User | null; set: (id: number | null) => void }) {
  const [q, setQ] = useState(""), late = useLate(q.trim()), d = useData<{ items: User[] }>(late ? `/users?${new URLSearchParams({ q: late, size: "8" })}` : null);
  if (u) return <div className="pu"><Who name={u.full_name} sub={u.username} /><button className="btn" onClick={() => set(null)}>Show everyone</button></div>;
  return <div className="pick"><Search v={q} set={setQ} label="Everyone. Type a name to see one user" />
    {late && d.data && <div className="opts">{d.data.items.map((x) => <button key={x.id} onClick={() => { setQ(""); set(x.id); }}><Who name={x.full_name} sub={[x.username, x.department].join(", ")} /></button>)}{!d.data.items.length && <p className="s">No user matches.</p>}</div>}</div>;
}

const CHART = { part: "Data used every 10 minutes", hour: "Data used each hour", day: "Data used each day" };

/** How much internet was used: by everyone or by one user, in any time. */
export function Analytics() {
  const part = () => Number(location.hash.split("/")[1]) || null, [id, setId] = useState(part), t = useTime("7d"), { can } = useShell();
  useEffect(() => { const f = () => setId(part()); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const pick = (n: number | null) => { location.hash = n ? `analytics/${n}` : "analytics"; };
  const one = useData<User>(id ? `/users/${id}` : null), u = id && one.data?.id === id ? one.data : null;
  const d = useData<Data>(t.q ? `/analytics?${t.q}${id ? `&user=${id}` : ""}` : null);
  const name = (at: string, step: string) => step === "day" ? new Date(at).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : clock(at);
  const tip = (at: string, step: string) => step === "day" ? new Date(at).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }) : when(at);
  return <div className="w"><div className="bar"><PickUser u={u} set={pick} />{t.choice}</div>{t.own}
    {!t.q ? t.bad : <Load q={d}>{(x) => { const all = x.up + x.down, dif = x.before ? Math.round((all / x.before - 1) * 100) : null, busy = x.hours.indexOf(Math.max(...x.hours));
      return <><div className={`kp ${id ? "k3" : "k4"}`}><div><b>{size(all)}</b><span>Total internet used</span>{dif !== null && <small className="s">{dif === 0 ? "The same as" : `${Math.abs(dif)}% ${dif > 0 ? "more" : "less"} than`} the same length of time before</small>}</div><div><b>{size(x.down)}</b><span>Downloaded</span></div><div><b>{size(x.up)}</b><span>Uploaded</span></div>{!id && <div><b>{x.people}</b><span>People who used data</span></div>}</div>
        <div className="an"><section className="c wide"><div className="hd"><h2>{CHART[x.step]}</h2></div>{all ? <Columns label={CHART[x.step]} of={x.points.map((k) => ({ name: name(k.at, x.step), n: k.bytes, tip: `${tip(k.at, x.step)}: ${size(k.bytes)}` }))} /> : <p className="s">No data was used in this time.</p>}</section>
          {u && can("users.block") && <section className="c wide"><div className="hd"><h2>Where it was used</h2></div><UsedSites u={u} q={t.q} /></section>}
          {!id && <><section className="c"><div className="hd"><h2>Data by user</h2></div><Ranked empty="No data was used." of={x.users.map((k) => ({ key: k.id, name: k.guest ? `${k.name} (guest)` : <button className="lk" onClick={() => pick(k.id)}><b>{k.name}</b></button>, text: size(k.bytes), n: k.bytes }))} /></section>
            <section className="c"><div className="hd"><h2>Data by department</h2></div><Ranked empty="No data was used." of={x.departments.map((k) => ({ key: k.name, name: k.name, text: size(k.bytes), n: k.bytes }))} /></section>
            {x.sites && <section className="c"><div className="hd"><h2>Most used sites and apps</h2><a href="#sites">Site block</a></div><Ranked empty="No site or app was seen in this time." of={x.sites.map((k) => ({ key: k.name, name: k.name, text: `About ${mins(k.minutes)}, ${k.users} ${k.users === 1 ? "person" : "people"}`, n: k.minutes }))} /></section>}
            {x.hours.length > 0 && <section className="c"><div className="hd"><h2>Busiest hours</h2>{x.hours[busy] > 0 && <span className="s">Most people at {hour(busy)}</span>}</div><Columns label="People online by hour of the day" of={x.hours.map((v, h) => ({ name: hour(h), n: v, tip: `${hour(h)}: ${v} ${v === 1 ? "person" : "people"} on average` }))} /></section>}</>}</div></>; }}</Load>}</div>;
}
