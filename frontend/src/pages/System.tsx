import { useEffect, useState, type FormEvent } from "react";
import { del, download, get, patch, post, put } from "../api";
import { DrawerHead, Empty, Field, Load, Table, Tag, useData, useLate, useSave, useShell, when, PasswordField } from "../ui";
import { Search } from "./Users";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const REPORTS = [["master", "Master report", "Everything in one file: one line for each user, then all the reports below. CSV has only the user lines"], ["users", "Users and status", "Active, blocked and expired accounts"], ["usage", "Data by user", "Download and upload totals"], ["devices", "Data by device", "Totals for each MAC address"],
  ["logins", "Login history", "Accepted and refused, with the reason"], ["guests", "Guest vouchers", "Who used them and for how long"], ["audit", "Admin activity", "Every change and who made it"]];

export function Reports() {
  const { toast, can } = useShell(), now = new Date(), [a, setA] = useState(iso(new Date(now.getTime() - 6 * 864e5))), [b, setB] = useState(iso(now)), [busy, setBusy] = useState("");
  const quick = (n: number) => { setA(iso(new Date(Date.now() - (n - 1) * 864e5))); setB(iso(new Date())); };
  const go = async (r: string, f: string) => { setBusy(r + f); try { await download(`/reports/${r}?fmt=${f}&start=${a}&end=${b}`); } catch (e) { toast((e as Error).message); } setBusy(""); };
  return <div className="w"><div className="bar" style={{ alignItems: "end", marginBottom: 22 }}><div style={{ flex: "0 1 190px" }}><Field label="From"><input className="in" type="date" value={a} max={b} onChange={(e) => setA(e.target.value)} /></Field></div><div style={{ flex: "0 1 190px" }}><Field label="To"><input className="in" type="date" value={b} min={a} onChange={(e) => setB(e.target.value)} /></Field></div>
    {[[1, "Today"], [7, "7 days"], [30, "30 days"]].map(([n, t]) => <button key={t} className="btn" style={{ marginBottom: 15 }} onClick={() => quick(n as number)}>{t}</button>)}</div>
    <div className="cd">{REPORTS.filter((r) => r[0] !== "audit" || can("audit.view")).map(([id, t, s]) => <div className="c" key={id}><h3>{t}</h3><p className="s" style={{ margin: "4px 0 16px" }}>{s}</p><div className="ft" style={{ margin: 0 }}>{[["csv", "CSV"], ["xlsx", "Excel"], ["pdf", "PDF"]].map(([f, n]) => <button key={f} className="btn" disabled={!!busy} onClick={() => void go(id, f)}>{n}</button>)}</div></div>)}</div></div>;
}

const TABS: [string, string, string][] = [["alerts", "Alerts", "alerts.view"], ["logins", "Wi-Fi logins", "users.view"], ["audit", "Audit log", "audit.view"]];
const tabNow = () => { const [a, b] = location.hash.slice(1).split("/"); return a === "audit" ? a : b; };

/** Everything that happened: alerts, Wi-Fi logins, and what the staff changed. */
export function Activity() {
  const { can } = useShell(), [t, set] = useState(tabNow), tabs = TABS.filter((x) => can(x[2])), on = tabs.find((x) => x[0] === t) ?? tabs[0];
  useEffect(() => { const f = () => set(tabNow()); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  return <><div className="w"><nav className="tabs" aria-label="Activity">{tabs.map(([id, name]) => <a key={id} href={`#activity/${id}`} aria-current={id === on[0] ? "page" : undefined}>{name}</a>)}</nav></div>
    {on[0] === "alerts" ? <Alerts /> : on[0] === "logins" ? <Logins /> : <Audit />}</>;
}

/** The Remove buttons, for the Admin role only. */
function useRemove(path: string, done: (id: number | null) => void) {
  const { ask, can, refresh, toast } = useShell(), kept = "It leaves this page. The audit log keeps who removed it.";
  const run = (url: string, id: number | null) => async () => { await del(url); done(id); refresh(); toast("Removed"); };
  return can("logs.remove") ? { one: (what: string, text: string, id: number) => ask({ title: `Remove ${what}?`, text: `${text} ${kept}`, button: "Remove", run: run(`${path}/${id}`, id) }),
    all: (what: string, newest: number) => ask({ title: `Remove all ${what}?`, text: "All of them leave this page, older ones too. The audit log keeps who removed them.", button: "Remove all", run: run(`${path}?upto=${newest}`, null) }) } : null;
}

/** A list that is searched on the server and read 100 lines at a time. */
function useLines<T extends { id: number }>(path: string) {
  const [q, setQ] = useState(""), late = useLate(q), url = `${path}?q=${encodeURIComponent(late)}`, d = useData<T[]>(url), [more, setMore] = useState<T[]>([]), [end, setEnd] = useState(false), { toast } = useShell();
  useEffect(() => { setMore([]); setEnd(false); }, [late]);
  const older = (all: T[]) => void get<T[]>(`${url}&before=${all[all.length - 1].id}`).then((r) => { setMore([...more, ...r]); setEnd(r.length < 100); }, (e) => toast(e.message));
  const join = (l: T[]) => [...l, ...more.filter((m) => !l.length || m.id < l[l.length - 1].id)], gone = (id: number | null) => { setMore(id === null ? [] : more.filter((m) => m.id !== id)); void d.reload(); };
  return { d, join, gone, searching: !!late, search: (label: string) => <div className="bar"><Search v={q} set={setQ} label={label} /></div>, empty: (t: string) => late ? "Nothing matches. Clear the search." : t,
    next: (all: T[]) => all.length >= 100 && !end && <div className="pg"><button className="btn" onClick={() => older(all)}>Show older</button></div> };
}

interface Login { id: number; at: string; username: string; name: string; mac: string; ok: boolean; reason: string }
function Logins() {
  const x = useLines<Login>("/logins"), rm = useRemove("/logins", x.gone);
  return <div className="w"><div className="hd" style={{ alignItems: "center", marginBottom: 14 }}><p className="s">Every time a phone tried to connect, and why it was refused.</p>{rm && !x.searching && !!x.d.data?.length && <button className="btn d" onClick={() => rm.all("Wi-Fi logins", x.d.data![0].id)}>Remove all</button>}</div>{x.search("Search name, username, MAC or reason")}
    <Load q={x.d}>{(l) => { const all = x.join(l); return <><Table head={["User", "MAC address", "Result", "Time", ...(rm ? [""] : [])]} empty={x.empty("No Wi-Fi logins yet.")}
      rows={all.map((e) => ({ key: e.id, cells: [<div><b>{e.name || e.username || "No username"}</b>{e.name && <small className="s" style={{ display: "block" }}>{e.username}</small>}</div>, <span className="mac">{e.mac || "None"}</span>, <Tag s={e.ok ? "Accepted" : e.reason} tone={e.ok ? "ok" : "no"} />, when(e.at), ...(rm ? [<button className="btn d" aria-label={`Remove login of ${e.name || e.username || "no username"}, ${when(e.at)}`} onClick={() => rm.one("this login", `${e.name || e.username || "No username"}, ${when(e.at)}.`, e.id)}>Remove</button>] : [])] }))} />{x.next(all)}</>; }}</Load></div>;
}

interface Entry { id: number; at: string; actor: string; role: string; action: string; target: string; ok: boolean; ip: string }
function Audit() {
  const x = useLines<Entry>("/audit");
  return <div className="w"><p className="s" style={{ marginBottom: 14 }}>What the staff did in the panel. Nobody can change or delete these lines from here.</p>{x.search("Search person, action or username")}
    <Load q={x.d}>{(l) => { const all = x.join(l); return <><Table head={["Who", "Action", "On", "Result", "Time"]} empty={x.empty("No activity yet.")}
      rows={all.map((e) => ({ key: e.id, cells: [<div><b>{e.actor || "Unknown"}</b><small className="s" style={{ display: "block" }}>{e.ip}</small></div>, e.action, e.target, <Tag s={e.ok ? "Done" : "Failed"} tone={e.ok ? "" : "no"} />, when(e.at)] }))} />{x.next(all)}</>; }}</Load></div>;
}

function Alerts() {
  const d = useData<{ unread: number; items: { id: number; at: string; severity: string; message: string; read: boolean }[] }>("/alerts", 30_000), { can, refresh, toast } = useShell();
  const rm = useRemove("/alerts", () => void d.reload());
  return <div className="w"><Load q={d}>{(x) => x.items.length ? <>{(x.unread > 0 && can("alerts.edit") || rm) && <div className="hd" style={{ alignItems: "center" }}><p>{x.unread ? `${x.unread} new` : "Nothing new"}</p><div className="rm">{x.unread > 0 && can("alerts.edit") && <button className="btn" onClick={() => void post("/alerts/read").then(() => { void d.reload(); refresh(); }, (e) => toast(e.message))}>Mark all as read</button>}{rm && <button className="btn d" onClick={() => rm.all("alerts", x.items[0].id)}>Remove all</button>}</div></div>}
    {x.items.map((a) => <div className="li" key={a.id}><div><b style={{ fontWeight: a.read ? 400 : 600 }}>{a.message}</b><small>{when(a.at)}</small></div><div className="rm"><Tag s={a.severity} />{rm && <button className="btn d" aria-label={`Remove: ${a.message}`} onClick={() => rm.one("this alert", a.message, a.id)}>Remove</button>}</div></div>)}</> : <Empty>No alerts. You will see unknown devices, repeated wrong logins and service problems here.</Empty>}</Load></div>;
}

interface Nas { id: number; name: string; ip: string; coa_port: number; last_seen_at: string | null }
interface Sys { services: { name: string; status: string; detail: string; checked_at: string }[]; timezone: string; }
/** The Settings page: who may open the panel, how the system is doing, and the Aruba access points. */
export function Settings() {
  const d = useData<Sys>("/system", 20_000), nas = useData<Nas[]>("/nas"), { can, drawer, toast, version, ask, refresh } = useShell();
  useEffect(() => { if (version) { void nas.reload(); void d.reload(); } }, [version]);
  return <div className="w">{can("staff.manage") && <Accounts />}<h2 className={can("staff.manage") ? "sec" : ""} style={{ marginBottom: 14 }}>System health</h2><Load q={d}>{(x) => <>{!x.services.length && <div className="nt">Nothing has been checked yet. It checks everything every minute.</div>}
    <div className="cd">{x.services.map((s) => <div className="c" key={s.name}><div className="hd" style={{ margin: 0 }}><h3>{s.name}</h3>{s.status && <Tag s={s.status} />}</div><p className="s">{s.detail}</p><p className="s">Checked {when(s.checked_at).toLowerCase()}</p></div>)}</div>
    <div className="hd sec" style={{ alignItems: "center" }}><h2>Aruba access points</h2>{can("settings.manage") && <button className="btn" onClick={() => drawer(<NasForm />)}>Add access point</button>}</div>
    <Load q={nas}>{(l) => <Table head={["Name", "Address", "Disconnect port", "Last report", ""]} empty="None yet. Add the Instant virtual controller here, and logins from it are answered a few seconds later."
      rows={l.map((n) => ({ key: n.id, cells: [<b>{n.name}</b>, <span className="mac">{n.ip}</span>, n.coa_port, when(n.last_seen_at), can("settings.manage") ? <span style={{ display: "inline-flex", gap: 8 }}><button className="btn" onClick={() => drawer(<NasForm n={n} />)}>Edit</button>
        <button className="btn d" onClick={() => ask({ title: `Remove ${n.name}?`, text: "Logins from this access point stop working within a few seconds.", button: "Remove", run: async () => { await del(`/nas/${n.id}`); refresh(); toast("Removed"); } })}>Remove</button></span> : null] }))} />}</Load></>}</Load></div>;
}

function NasForm({ n }: { n?: Nas }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = new FormData(e.currentTarget), b = { name: f.get("name"), ip: f.get("ip"), secret: f.get("secret") || null, coa_port: Number(f.get("port")) };
    void save(async () => { await (n ? put(`/nas/${n.id}`, b) : post("/nas", b)); refresh(); drawer(null); toast("Saved. The Wi-Fi login uses it within a few seconds."); }); };
  return <><DrawerHead><h2>{n ? "Edit access point" : "Add access point"}</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Name" err={err.name}><input className="in" name="name" defaultValue={n?.name} placeholder="Instant virtual controller" required maxLength={80} /></Field>
    <Field label="IP address" err={err.ip}><input className="in" name="ip" defaultValue={n?.ip} placeholder="192.168.1.10" required /></Field>
    <PasswordField label={n ? "New shared secret (leave empty to keep it)" : "Shared secret"} err={err.secret} name="secret" autoComplete="new-password" />
    <Field label="Disconnect port" err={err.coa_port}><input className="in" name="port" type="number" defaultValue={n?.coa_port ?? 3799} /></Field>
    <p className="s">Use the same shared secret here and in the RADIUS server settings on Aruba.</p><div className="ft"><button className="btn p" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}

interface Acc { id: number; username: string; full_name: string; role: string; disabled: boolean; totp_on: boolean }
const ROLES = [["admin", "Admin", "Everything, including admin accounts"], ["operator", "Operator", "Users, devices, passwords, sessions and vouchers"], ["readonly", "Read-only", "Can look and download reports, but change nothing"]];
function Accounts() {
  const d = useData<Acc[]>("/auth/staff"), { drawer, version } = useShell();
  useEffect(() => { if (version) void d.reload(); }, [version]);
  return <div><div className="hd" style={{ alignItems: "center" }}><div><h2>Admin accounts</h2><p className="s">Give each person their own account, so the audit log shows who did what.</p></div><button className="btn" onClick={() => drawer(<StaffForm />)}>Add admin account</button></div>
    <Load q={d}>{(l) => <Table head={["Name", "Role", "2FA", "Status", ""]} empty="" rows={l.map((a) => ({ key: a.id, cells: [<div><b>{a.full_name}</b><small className="s" style={{ display: "block" }}>{a.username}</small></div>, ROLES.find((r) => r[0] === a.role)?.[1], a.totp_on ? "On" : "Set up at next sign-in", <Tag s={a.disabled ? "Disabled" : "Active"} />, <button className="btn" onClick={() => drawer(<StaffForm a={a} />)}>Manage</button>] }))} />}</Load></div>;
}

function StaffForm({ a }: { a?: Acc }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget), s = (k: string) => String(f.get(k) ?? "");
    void save(async () => {
      if (a) await patch(`/auth/staff/${a.id}`, { ...(s("username").trim().toLowerCase() !== a.username && { username: s("username").trim().toLowerCase() }), full_name: s("full_name").trim(), role: s("role"), disabled: s("disabled") === "1", new_password: s("password") || null, reset_2fa: f.has("r2fa"), my_password: s("mine"), my_code: s("code") });
      else await post("/auth/staff", { username: s("username").trim().toLowerCase(), full_name: s("full_name").trim(), role: s("role"), password: s("password") });
      refresh(); drawer(null); dispatchEvent(new Event("me")); toast(a ? "Changes saved" : "Account added. They choose their own password at first sign-in.");
    });
  };
  return <><DrawerHead><h2>{a ? a.full_name : "Add admin account"}</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Full name" err={err.full_name}><input className="in" name="full_name" defaultValue={a?.full_name} maxLength={120} required /></Field><Field label="Username" err={err.username}><input className="in" name="username" defaultValue={a?.username} autoCapitalize="none" autoComplete="off" required />{a && <small className="s">If you change it, they sign in with the new username.</small>}</Field>
    <Field label="Role"><select className="in" name="role" defaultValue={a?.role ?? "operator"}>{ROLES.map(([k, n, t]) => <option key={k} value={k}>{n}: {t}</option>)}</select></Field>
    {a && <Field label="Status"><select className="in" name="disabled" defaultValue={a.disabled ? "1" : "0"}><option value="0">Active</option><option value="1">Disabled</option></select></Field>}
    <PasswordField label={a ? "New password for them (leave empty to keep it)" : "First password, 12 characters or more"} err={err.new_password ?? err.password} name="password" autoComplete="new-password" minLength={12} required={!a} />
    {a && <><label style={{ display: "flex", gap: 10, alignItems: "center", fontWeight: 500 }}><input type="checkbox" name="r2fa" style={{ width: 18, height: 18 }} />They lost their phone: set up 2FA again</label>
      <h2 style={{ margin: "24px 0 10px" }}>Confirm it is you</h2><div className="two"><PasswordField label="Your password" name="mine" autoComplete="current-password" required /><Field label="Your 2FA code"><input className="in" name="code" autoComplete="one-time-code" inputMode="numeric" required /></Field></div></>}
    <div className="ft"><button className="btn p" disabled={busy}>{a ? "Save changes" : "Add account"}</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}
