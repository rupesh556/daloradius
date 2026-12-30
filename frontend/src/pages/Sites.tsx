import { useEffect, useState } from "react";
import { post, type User } from "../api";
import { Empty, Field, Load, Table, Tag, Who, mins, useData, useLate, useShell, when } from "../ui";
import { Pager, SIZE, Search } from "./Users";

interface Used { online_minutes: number; blocked: { site: string; name: string }[]; sites: { site: string; name: string; minutes: number; last_at: string }[] }
interface Block { user_id: number; full_name: string; username: string; site: string; name: string }

/** Which sites each user opened on the Wi-Fi, and blocking them for that user. */
export function Sites() {
  const part = () => location.hash.split("/")[1] ?? "", [at, setAt] = useState(part);
  useEffect(() => { const f = () => setAt(part()); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const all = at === "blocked", tab = (href: string, name: string, on: boolean) => <a href={href} aria-current={on ? "page" : undefined}>{name}</a>;
  return <div className="w"><nav className="tabs" aria-label="Site block">{tab("#sites", "Sites used", !all)}{tab("#sites/blocked", "Blocked sites", all)}</nav>
    {all ? <Blocked /> : <People first={Number(at) || null} />}</div>;
}

function useBlock() {
  const { ask, refresh, toast } = useShell();
  const set = async (id: number, site: string, name: string, blocked: boolean) => { await post(`/users/${id}/sites`, { site, blocked }); refresh(); toast(blocked ? `${name} blocked. It stops in about a minute, once the app is closed and opened again` : `${name} allowed`); };
  return { block: (id: number, who: string, x: { site: string; name: string }) => ask({ title: `Block ${x.name} for ${who}?`, text: "Only this user is affected. Everyone else can still open it.", button: "Block", run: () => set(id, x.site, x.name, true) }),
    allow: (id: number, x: { site: string; name: string }) => void set(id, x.site, x.name, false).catch((e) => toast(e.message)) };
}

function People({ first }: { first: number | null }) {
  const [q, setQ] = useState(""), [page, setPage] = useState(1), [sel, setSel] = useState(first), late = useLate(q), { version } = useShell();
  const d = useData<{ total: number; items: User[] }>(`/users?${new URLSearchParams({ q: late, page: String(page), size: String(SIZE) })}`, 60_000);
  const one = useData<User>(first ? `/users/${first}` : null);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  useEffect(() => { if (first) setSel(first); }, [first]);
  return <><div className="bar"><Search v={q} set={(v) => { setQ(v); setPage(1); }} label="Search name, MAC, department or team" /></div>
    <Load q={d}>{(x) => { if (!x.items.length) return <Empty>{late ? "Nothing matches. Clear the search." : "No users yet."}</Empty>;
      const on = x.items.find((u) => u.id === sel) ?? (one.data?.id === sel && !late ? one.data : x.items[0]);
      return <div className="sp st"><div className="ls"><div>{x.items.map((u) => <button key={u.id} aria-current={u.id === on.id ? true : undefined} onClick={() => setSel(u.id)}><Who name={u.full_name} sub={[u.department, u.team].filter(Boolean).join(", ")} />{u.online && <Tag s="online" />}</button>)}</div><Pager page={page} total={x.total} set={setPage} /></div>
        <section className="pn" aria-label={`Sites used by ${on.full_name}`}><One key={on.id} u={on} /></section></div>; }}</Load></>;
}

const TIMES: [string, string][] = [["1", "Last hour"], ["7", "Last 7 hours"], ["today", "Today"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["own", "Choose the time"]];
const local = (d: Date) => new Date(+d - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);

/** A time to look at, such as the last hour or from one moment to another. It moves on by itself every minute. */
export function useTime(first: string) {
  const { version } = useShell(), [t, setT] = useState(first);
  const [a, setA] = useState(() => local(new Date(new Date().setHours(0, 0, 0, 0)))), [b, setB] = useState(() => local(new Date())), [now, setNow] = useState(Date.now);
  useEffect(() => { setNow(Date.now()); const i = setInterval(() => setNow(Date.now()), 60_000); return () => clearInterval(i); }, [version, t]);
  const midnight = (back: number) => { const d = new Date(now); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - back); return d; };
  const from = t === "own" ? new Date(a) : t === "today" ? midnight(0) : t.endsWith("d") ? midnight(parseInt(t) - 1) : new Date(now - Number(t) * 3_600_000), to = t === "own" ? new Date(b) : new Date(now);
  const q = +from < +to ? new URLSearchParams({ start: from.toISOString(), end: to.toISOString() }).toString() : "";
  return { q, choice: <select className="in" aria-label="Time" value={t} onChange={(e) => setT(e.target.value)}>{TIMES.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select>,
    own: t === "own" && <div className="two own"><Field label="From"><input className="in" type="datetime-local" value={a} onChange={(e) => setA(e.target.value)} /></Field><Field label="To"><input className="in" type="datetime-local" value={b} onChange={(e) => setB(e.target.value)} /></Field></div>,
    bad: <Empty>Choose a "From" time that is before the "To" time.</Empty> };
}

/** What one user opened in this time, with a button to block it for them. */
export function UsedSites({ u, q }: { u: { id: number; full_name: string }; q: string }) {
  const { block, allow } = useBlock(), { version } = useShell(), d = useData<Used>(`/users/${u.id}/sites?${q}`);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  return <Load q={d}>{(x) => { const off = new Set(x.blocked.map((k) => k.site)), rest = x.blocked.filter((k) => !x.sites.some((s) => s.site === k.site)); return <>
    <div className="nu" style={{ marginTop: 0 }}><div><b>{mins(x.online_minutes)}</b><span>On Wi-Fi in this time</span></div><div><b>{x.sites.length}</b><span>Sites and apps used</span></div><div><b>{x.blocked.length}</b><span>Blocked</span></div></div>
    <Table head={["Site or app", "Used for", "Last used", ""]} empty="No site or app was seen in this time." rows={x.sites.map((s) => ({ key: s.site, cells: [<b>{s.name}</b>, `About ${mins(s.minutes)}`, when(s.last_at),
      off.has(s.site) ? <button className="btn" onClick={() => allow(u.id, s)}>Allow</button> : <button className="btn d" onClick={() => block(u.id, u.full_name, s)}>Block</button>] }))} />
    {rest.length > 0 && <><h2 style={{ margin: "28px 0 4px" }}>Also blocked</h2>{rest.map((s) => <div className="li" key={s.site}><div><b>{s.name}</b></div><button className="btn" onClick={() => allow(u.id, s)}>Allow</button></div>)}</>}
    <p className="s" style={{ marginTop: 18 }}>Times are close, not exact: they show when the phone asked for a site, and an app in the background asks too. A new site appears after about a minute. These lines are kept for 30 days.</p></>; }}</Load>;
}

function One({ u }: { u: User }) {
  const t = useTime("today");
  return <><div className="hd" style={{ alignItems: "center" }}><Who name={u.full_name} sub={u.username} /><div>{t.choice}</div></div>{t.own}{t.q ? <UsedSites u={u} q={t.q} /> : t.bad}</>;
}

function Blocked() {
  const d = useData<Block[]>("/blocked-sites"), { version } = useShell(), { allow } = useBlock();
  useEffect(() => { if (version) void d.reload(); }, [version]);
  return <Load q={d}>{(l) => <Table head={["User", "Blocked site", ""]} empty="Nothing is blocked. Open Sites used, choose a user, and press Block beside a site."
    rows={l.map((x) => ({ key: `${x.user_id} ${x.site}`, cells: [<Who name={x.full_name} sub={x.username} />, <b>{x.name}</b>, <button className="btn" onClick={() => allow(x.user_id, x)}>Allow</button>] }))} />}</Load>;
}
