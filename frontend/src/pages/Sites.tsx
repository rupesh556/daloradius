import { useEffect, useRef, useState, type FormEvent } from "react";
import { post, type Site, type SiteReport } from "../api";
import { Field, Load, SiteName, Switch, Tag, Who, clock, mins, size, useData, useLate, useSave, useShell, when } from "../ui";
import { Search } from "./Users";

interface Row { id: number; full_name: string; team: string; department: string; blocked: number }
const pickId = () => Number(location.hash.split("/")[1]) || 0;

export function Sites() {
  const [q, setQ] = useState(""), late = useLate(q), [id, setId] = useState(pickId());
  const list = useData<Row[]>(`/sites/users?q=${encodeURIComponent(late)}`);
  useEffect(() => { const f = () => { if (pickId()) setId(pickId()); }; addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const cur = id || list.data?.[0]?.id || 0;
  return <div className="w sc"><section><Search v={q} set={setQ} label="Search user or site" /><div className="us"><Load q={list}>{(l) => l.length ? <>{l.map((u) => (
    <button key={u.id} className="ul" aria-pressed={u.id === cur} onClick={() => setId(u.id)}><Who name={u.full_name} sub={[u.team, u.department].filter(Boolean).join(", ")} />{u.blocked > 0 && <em>{u.blocked} blocked</em>}</button>))}</> : <p className="em">{late ? "No user or site matches." : "No users yet."}</p>}</Load></div></section>
    {cur > 0 ? <One key={cur} id={cur} changed={list.reload} /> : <section />}</div>;
}

function One({ id, changed }: { id: number; changed: () => void }) {
  const [days, setDays] = useState(1), d = useData<SiteReport>(`/sites/users/${id}?days=${days}`, 30_000), { can, toast } = useShell(), { err, save, clear } = useSave(), [typed, setTyped] = useState(""), [saving, setSaving] = useState(false);
  // Rows keep their place while the page is open, so a refresh never moves another site under the pointer.
  const seen = useRef<{ days: number; order: string[] }>({ days, order: [] });
  const steady = (list: Site[]) => {
    if (seen.current.days !== days) seen.current = { days, order: [] };
    const o = seen.current.order;
    for (const s of list) if (!o.includes(s.site)) o.push(s.site);
    return [...list].sort((a, b) => o.indexOf(a.site) - o.indexOf(b.site));
  };
  const flip = async (s: Site) => { setSaving(true); try { await set(s.site, !s.blocked); } catch (e) { toast((e as Error).message); } setSaving(false); };
  const edit = can("sites.edit");
  const set = async (site: string, blocked: boolean) => {
    const r = await post<Site>(`/sites/users/${id}`, { site, blocked });
    await d.reload(); changed(); toast(`${r.name} ${blocked ? "blocked" : "allowed"} for ${d.data?.full_name}`);
  };
  const add = (e: FormEvent) => { e.preventDefault(); void save(async () => { await set(typed, true); setTyped(""); }); };
  const span = days === 1 ? "today" : `in ${days} days`;
  return <section><Load q={d}>{(x) => {
    const mx = Math.max(1, ...x.used.map((s) => s.minutes)), n = [...x.used, ...x.not_used].filter((s) => s.blocked).length;
    const line = (s: Site, used: boolean) => <div className="li sr" key={s.site}><SiteName {...s} />
      {used && <div className="tm"><b>{mins(s.minutes)}</b>{x.sizes && <b>{size(s.bytes)}</b>}<u><i style={{ width: (s.minutes / mx) * 100 + "%" }} /></u><span className="s">{s.active_now ? <b className="now">Active now</b> : s.last_seen_at && `Last seen ${days === 1 ? clock(s.last_seen_at) : when(s.last_seen_at)}`}</span></div>}
      <Tag s={s.blocked ? "blocked" : "allowed"} />{edit && <Switch on={!s.blocked} label={`Allow ${s.name} for ${x.full_name}`} disabled={saving} onChange={() => void flip(s)} />}</div>;
    return <>{!x.collecting && <div className="nt">Site control is not running on the network yet, so nothing is recorded and blocks do not take effect. See System health.</div>}
      <div className="hd" style={{ alignItems: "center" }}><Who name={x.full_name} sub={n ? `${n} blocked` : "All sites allowed"} />
        <select className="in" style={{ width: "auto" }} aria-label="Period" value={days} onChange={(e) => setDays(+e.target.value)}><option value={1}>Today</option><option value={7}>7 days</option><option value={30}>30 days</option></select></div>
      <div className="fig"><div><b>{mins(x.minutes)}</b><span>Active time {span}</span></div>{x.sizes && <div><b>{size(x.total_bytes)}</b><span>Internet used {span}</span></div>}<div><b>{x.used.length}</b><span>Sites and apps opened</span></div></div>
      <h2 style={{ margin: "26px 0 4px" }}>{x.sizes ? "Time and internet used" : "Time"} on each site {span}</h2>
      <p className="s" style={{ marginBottom: 8 }}>{x.sizes ? "Counts only the minutes when the app was really using data. An app left open but idle is not counted. Chats use little data, so their time is less exact." : "Time is a rough estimate: it counts the minutes when the phone looked up the site, also in the background. Data on each site is not measured."}{x.other_bytes > 0 && ` Other traffic used ${size(x.other_bytes)}.`}</p>
      {steady(x.used).map((s) => line(s, true))}{!x.used.length && <p className="s">Nothing recorded {span}.</p>}
      {edit && <form className="bar" style={{ marginTop: 28 }} onSubmit={add} noValidate><div style={{ flex: "1 1 220px" }}><Field label="Block another site for this user" err={err.site ?? err._}><input className="in" style={{ width: "100%" }} placeholder="example.com" autoCapitalize="none" value={typed} onChange={(e) => { setTyped(e.target.value); clear("site"); }} /></Field></div><button className="btn" style={{ marginTop: 28, alignSelf: "flex-start" }}>Block site</button></form>}
      <h2 style={{ margin: "30px 0 8px" }}>Not opened {span}</h2>{x.not_used.map((s) => line(s, false))}
      <p className="s" style={{ marginTop: 20 }}>Shows site names only, never messages, searches or videos. Mobile data and VPN traffic cannot be seen. Users must be told that visits are recorded.</p></>;
  }}</Load></section>;
}
