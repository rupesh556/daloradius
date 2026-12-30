import { useEffect, useRef, useState, type FormEvent } from "react";
import { del, download, post, put, type Device, type Session, type User, type UserDetail } from "../api";
import { Bars, DrawerHead, Empty, Field, Load, Secret, Table, Tag, Who, day, getLayout, since, size, useData, useLate, useSave, useShell, useWide, when, PasswordField } from "../ui";

const SIZE = 50;

export function Search({ v, set, label }: { v: string; set: (s: string) => void; label: string }) {
  return <input className="in" type="search" aria-label={label} placeholder={label} value={v} onChange={(e) => set(e.target.value)} />;
}
const Pager = ({ page, total, set }: { page: number; total: number; set: (n: number) => void }) => total <= SIZE ? null : (
  <div className="pg"><span className="s">{(page - 1) * SIZE + 1} to {Math.min(total, page * SIZE)} of {total}</span>
    <button className="btn" disabled={page < 2} onClick={() => set(page - 1)}>Previous</button><button className="btn" disabled={page * SIZE >= total} onClick={() => set(page + 1)}>Next</button></div>
);

/** Block, make active, or renew. The warning says when a phone could not be disconnected. */
function useStatus() {
  const { ask, toast, refresh, drawer } = useShell();
  const set = async (u: User, status: string) => {
    const r = await post<User>(`/users/${u.id}/status`, { status });
    refresh();
    toast(r.warning ? `${u.full_name} is blocked, but is still connected. ${r.warning}.` : status === "blocked" ? `${u.full_name} blocked` : `${u.full_name} is active`);
  };
  return (u: User) => {
    if (u.status === "expired") return drawer(<Renew u={u} />);
    if (u.status === "blocked") return void set(u, "active").catch((e) => toast(e.message));
    ask({ title: `Block ${u.full_name}?`, text: "Their Wi-Fi stops now and they cannot log in until you make them active again.", button: "Block user", run: () => set(u, "blocked") });
  };
}

function Renew({ u }: { u: User }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  return <><DrawerHead><h2>Renew {u.full_name}</h2></DrawerHead>
    <form onSubmit={(e) => { e.preventDefault(); const d = new FormData(e.currentTarget).get("d"); void save(async () => { await post(`/users/${u.id}/status`, { status: "active", expires_on: d || null }); refresh(); drawer(null); toast(`${u.full_name} is active`); }); }}>
      {err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="New expiry date (leave empty for no expiry)" err={err.expires_on}><input className="in" type="date" name="d" /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>Renew</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}

const STATUS = [["", "All"], ["online", "Online"], ["offline", "Offline"], ["blocked", "Blocked"], ["expired", "Expired"]];
interface Counts { total: number; status: Record<string, number>; departments: { name: string; count: number }[] }
const Shown = ({ u }: { u: User }) => <Tag s={u.status !== "active" ? u.status : u.online ? "online" : "offline"} />;

export function Users() {
  const [q, setQ] = useState(() => { try { return decodeURIComponent(location.hash.split("/").slice(1).join("/")); } catch { return ""; } });
  const [st, setSt] = useState(""), [dep, setDep] = useState(""), [page, setPage] = useState(1), [sel, setSel] = useState<number | null>(null), late = useLate(q);
  const { can, drawer, version } = useShell(), table = getLayout() === "table", wide = useWide(1100), roomy = useWide(1500);
  const d = useData<{ total: number; items: User[] }>(`/users?${new URLSearchParams({ q: late, status: st, department: dep, page: String(page), size: String(SIZE) })}`, 60_000);
  const n = useData<Counts>("/users/counts", 60_000);
  useEffect(() => { if (version) { void d.reload(); void n.reload(); } }, [version]);
  const pass = can("users.password"), side = table && wide, split = !table && wide;
  const filter = (set: (v: string) => void) => (v: string) => { set(v); setPage(1); };
  const empty = late || st || dep ? "Nothing matches. Clear the search or change the filter." : "No users yet. Add the first one, or import a list from Excel.";
  const open = (u: User) => split ? setSel(u.id) : drawer(<Details id={u.id} />);
  const count = (id: string) => (id ? n.data?.status[id] : n.data?.total) ?? "";
  const bar = <div className="bar"><Search v={q} set={filter(setQ)} label="Search name, MAC, department or team" />
    {!side && <><select className="in" aria-label="Status" value={st} onChange={(e) => filter(setSt)(e.target.value)}>{STATUS.map(([v, t]) => <option key={v} value={v}>{v ? t : "All statuses"}</option>)}</select>
      <select className="in" aria-label="Department" value={dep} onChange={(e) => filter(setDep)(e.target.value)}><option value="">All departments</option>{n.data?.departments.map((x) => <option key={x.name}>{x.name}</option>)}</select></>}
    {can("reports.export") && <button className="btn" onClick={() => drawer(<Excel />)}>{can("users.import") ? "Import / Export Excel" : "Export to Excel"}</button>}</div>;
  if (table) return <div className={side ? "w fl" : "w"}>
    {side && <div className="fs" role="group" aria-label="Filters"><h3>Status</h3>{STATUS.map(([v, t]) => <button key={v} aria-pressed={st === v} onClick={() => filter(setSt)(v)}><span>{t}</span>{count(v)}</button>)}
      <h3>Department</h3>{n.data?.departments.map((x) => <button key={x.name} aria-pressed={dep === x.name} onClick={() => filter(setDep)(dep === x.name ? "" : x.name)}><span>{x.name}</span>{x.count}</button>)}</div>}
    <div>{bar}<Load q={d}>{(x) => <><div className="tight"><Table head={["Full name", "Team", "Department", "MAC address", "Used today", "Status", ...(pass ? ["Password"] : []), ...(roomy ? ["Expiry"] : []), ""]} empty={empty}
      rows={x.items.map((u) => ({ key: u.id, cells: [<button className="lk" onClick={() => open(u)}><b>{u.full_name}</b><small className="s" style={{ display: "block" }}>{u.username}</small></button>, u.team || "Not set", u.department,
        <span className="mac">{u.devices[0]?.mac ?? "None"}{u.devices.length > 1 && ` +${u.devices.length - 1}`}</span>, <span className="mac">{size(u.used_today)}</span>,
        <Shown u={u} />, ...(pass ? [<Secret id={u.id} name={u.full_name} />] : []), ...(roomy ? [<span className="mac">{u.expires_on ? day(u.expires_on) : "None"}</span>] : []),
        <button className="btn" onClick={() => open(u)}>{can("users.edit") ? "Manage" : "View"}</button>] }))} /></div>
      <Pager page={page} total={x.total} set={setPage} /></>}</Load></div></div>;
  return <div className="w">{bar}<Load q={d}>{(x) => {
    if (!x.items.length) return <Empty>{empty}</Empty>;
    const on = x.items.find((u) => u.id === sel) ?? x.items[0];
    return <div className={split ? "sp" : ""}><div className="ls"><div>{x.items.map((u) => <button key={u.id} aria-current={split && u.id === on.id ? true : undefined} onClick={() => open(u)}>
      <Who name={u.full_name} sub={[u.department, u.team].filter(Boolean).join(", ")} /><Shown u={u} /></button>)}</div><Pager page={page} total={x.total} set={setPage} /></div>
      {split && <section className="pn" aria-label="Details"><Details key={on.id} id={on.id} pane /></section>}</div>;
  }}</Load></div>;
}

const macHint = (v: string) => {
  const h = v.replace(/[^0-9a-f]/gi, "");
  return h.length === 12 && parseInt(h.slice(0, 2), 16) & 2 ? 'This looks like a private MAC that can change. Ask the user to choose "Use device MAC" on the phone.' : undefined;
};

function DeviceForm({ d, owner }: { d?: Device; owner: User }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save, clear } = useSave(), [mac, setMac] = useState(d?.mac ?? "");
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const b = { mac, label: new FormData(e.currentTarget).get("l") };
    void save(async () => { const r = await (d ? put<{ warning?: string }>(`/devices/${d.id}`, b) : post<{ warning?: string }>(`/users/${owner.id}/devices`, b)); refresh(); drawer(<Details id={owner.id} />); toast(r.warning || "Saved"); });
  };
  return <><DrawerHead><h2>{d ? "Change MAC" : "Add device"}</h2></DrawerHead><p style={{ marginBottom: 18 }}>For {owner.full_name}</p>
    <form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="MAC address" err={err.mac} hint={macHint(mac)}><input className="in mac" value={mac} onChange={(e) => { setMac(e.target.value); clear("mac"); }} placeholder="A4:5E:60:12:8B:3F" autoFocus /></Field>
      <Field label="Device name (optional)"><input className="in" name="l" defaultValue={d?.label} placeholder="Android phone" maxLength={80} /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => drawer(<Details id={owner.id} />)}>Cancel</button></div></form></>;
}

/** Everything about one user, in the side drawer or, with `pane`, beside the list. */
export function Details({ id, pane }: { id: number; pane?: boolean }) {
  const { can, drawer, ask, toast, refresh, version } = useShell(), pick = useStatus();
  const d = useData<UserDetail>(`/users/${id}`, 60_000), live = useData<{ items: Session[] }>(can("sessions.view") ? "/sessions" : null, 30_000);
  useEffect(() => { if (version) { void d.reload(); void live.reload(); } }, [version]);
  const mine = live.data?.items.filter((s) => s.user_id === id) ?? [];
  const drop = (name: string) => ask({ title: `Disconnect ${name}?`, text: "Their Wi-Fi stops now. They can connect again unless you block the account.", button: "Disconnect", run: async () => { for (const s of mine) await post(`/sessions/${s.id}/disconnect`); refresh(); toast(`${name} disconnected`); } });
  const act = (p: Promise<{ warning?: string }>, ok: string) => p.then((r) => { refresh(); toast(r.warning || ok); });
  const block = (x: Device) => act(post<{ warning?: string }>(`/devices/${x.id}/block`, { blocked: !x.blocked }), x.blocked ? "Device allowed" : "Device blocked");
  return <Load q={d}>{(u) => <>{pane ? <div className="ph"><Who name={u.full_name} sub={u.username} /></div> : <DrawerHead><Who name={u.full_name} sub={u.username} /></DrawerHead>}
    <Tag s={u.status} /> <Tag s={u.online ? "online" : "offline"} />
    <div className="nu"><div><b>{mine[0] ? since(mine[0].started_at) : "Offline"}</b><span>{mine[0] ? "Connected now" : "Not on Wi-Fi"}</span></div><div><b>{size(u.used_today)}</b><span>Used today</span></div><div><b>{size(u.history.reduce((a, h) => a + h.bytes, 0))}</b><span>Last 7 days</span></div></div>
    <dl>{can("users.password") && <><dt>Password</dt><dd><Secret id={u.id} name={u.full_name} /></dd></>}
      <dt>Team</dt><dd>{u.team || "Not set"}</dd><dt>Department</dt><dd>{u.department}</dd><dt>Description</dt><dd>{u.description || "None"}</dd>
      <dt>Starts</dt><dd>{u.starts_on ? day(u.starts_on) : "Now"}</dd><dt>Expiry</dt><dd>{u.expires_on ? day(u.expires_on) : "None"}</dd></dl>
    <div className="ft" style={{ marginTop: 0 }}>{can("users.edit") && <button className="btn p" onClick={() => drawer(<UserForm u={u} />)}>Edit user</button>}
      {can("sessions.disconnect") && mine.length > 0 && <button className="btn" onClick={() => drop(u.full_name)}>Disconnect</button>}
      {can("users.block") && <button className={`btn ${u.status === "active" ? "d" : ""}`} onClick={() => pick(u)}>{u.status === "active" ? "Block user" : u.status === "expired" ? "Renew" : "Make active"}</button>}</div>
    <h2 style={{ margin: "28px 0 4px" }}>Devices</h2>
    {u.devices.map((v) => <div className="li" key={v.id}><div><b className="mac">{v.mac}</b><small>{v.label || "Not named"}, last seen {when(v.last_seen_at).toLowerCase()}</small></div>
      {v.blocked && <Tag s="blocked" />}{can("devices.edit") && <><button className="btn" onClick={() => drawer(<DeviceForm d={v} owner={u} />)}>Change</button>
        <button className={`btn ${v.blocked ? "" : "d"}`} aria-label={`${v.blocked ? "Allow" : "Block"} ${v.mac}`} onClick={() => v.blocked ? void block(v).catch((e) => toast(e.message)) : ask({ title: "Block this device?", text: `${u.full_name}'s ${v.label || v.mac} stops working on the Wi-Fi now. Their other devices keep working.`, button: "Block device", run: () => block(v) })}>{v.blocked ? "Allow" : "Block"}</button>
        <button className="x" aria-label={`Remove ${v.mac}`} onClick={() => ask({ title: "Remove this device?", text: `${v.mac} can no longer connect.`, button: "Remove device", run: () => act(del(`/devices/${v.id}`), "Device removed") })}>×</button></>}</div>)}
    {!u.devices.length && <p className="s">No device, so this user cannot connect.</p>}
    {can("devices.edit") && u.devices.length < u.device_limit && <button className="btn" style={{ marginTop: 10 }} onClick={() => drawer(<DeviceForm owner={u} />)}>Add device</button>}
    <h2 style={{ margin: "28px 0 8px" }}>Blocked sites</h2>
    {u.blocked_sites?.length ? <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>{u.blocked_sites.map((x) => <span className="tag no" key={x}>{x}</span>)}</div> : <p className="s">None. This user can open every site.</p>}
    {can("users.block") && <button className="btn" style={{ marginTop: 10 }} onClick={() => drawer(<Sites u={u} />)}>Change blocked sites</button>}
    <h2 style={{ margin: "28px 0 12px" }}>Last 7 days (GB)</h2><Bars days={u.history} />
    <h2 style={{ margin: "28px 0 4px" }}>Last logins</h2>
    {u.logins.map((l, i) => <div className="li" key={i}><div>{when(l.at)}<small className="mac">{l.mac}</small></div><Tag s={l.ok ? "accepted" : l.reason} tone={l.ok ? "ok" : "no"} /></div>)}
    {!u.logins.length && <p className="s">Never logged in.</p>}
    {can("users.delete") && <div className="ft" style={{ marginTop: 32 }}><button className="btn d" onClick={() => ask({ title: `Remove ${u.full_name}?`, text: "Their Wi-Fi stops now and the account goes away. Past usage and logs stay in reports.", button: "Remove user", run: async () => { const r = await del<{ warning: string }>(`/users/${id}`); drawer(null); refresh(); toast(r.warning || `${u.full_name} removed`); } })}>Remove user</button></div>}
  </>}</Load>;
}

/** Tick the apps this user may not open, or type any other site. Nothing changes until Save. */
function Sites({ u }: { u: User }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save, clear } = useSave();
  const d = useData<{ apps: { site: string; name: string }[]; blocked: string[] }>(`/users/${u.id}/sites`);
  const [picked, setPicked] = useState<string[] | null>(null), [more, setMore] = useState("");
  const on = picked ?? d.data?.blocked ?? [], apps = d.data?.apps ?? [], others = on.filter((x) => !apps.some((a) => a.site === x));
  const flip = (x: string) => setPicked(on.includes(x) ? on.filter((y) => y !== x) : [...on, x]);
  const back = () => drawer(<Details id={u.id} />);
  const typed = more.split(/[\s,]+/).filter(Boolean);
  const go = (e: FormEvent) => { e.preventDefault(); void save(async () => { await put(`/users/${u.id}/sites`, { sites: [...on, ...typed] }); refresh(); back(); toast("Saved. It works in about a minute. Close the app on the phone and open it again."); }); };
  return <><DrawerHead><h2>Blocked sites</h2></DrawerHead><p style={{ marginBottom: 14 }}>Ticked apps do not open for {u.full_name} on the office Wi-Fi. Other users are not affected.</p>
    <Load q={d}>{() => <form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
      {[...apps, ...others.map((x) => ({ site: x, name: x }))].map((a) => <label key={a.site} className="ck"><input type="checkbox" checked={on.includes(a.site)} onChange={() => flip(a.site)} />{a.name}</label>)}
      <div style={{ height: 16 }} /><Field label="Other sites (optional)" err={err.sites}><input className="in" value={more} onChange={(e) => { setMore(e.target.value); clear("sites"); }} placeholder="example.com" autoCapitalize="none" autoCorrect="off" spellCheck={false} /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>Save</button><button type="button" className="btn" onClick={back}>Cancel</button></div></form>}</Load></>;
}

/** Easy to read out and type on a phone: small letters and numbers, without look-alikes such as l and 1. */
function newPassword(): string {
  const set = "abcdefghjkmnpqrstuvwxyz23456789", c = [...crypto.getRandomValues(new Uint32Array(12))].map((n) => set[n % set.length]).join("");
  return `${c.slice(0, 4)}-${c.slice(4, 8)}-${c.slice(8)}`;
}

export function UserForm({ u }: { u?: UserDetail }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save, clear } = useSave();
  const opt = useData<{ teams: string[]; departments: string[] }>("/users/options");
  const [mac, setMac] = useState(""), [made, setMade] = useState(0), pw = useRef<HTMLInputElement>(null);
  const generate = () => { pw.current!.value = newPassword(); setMade(made + 1); clear("password"); };
  const copy = () => { const v = pw.current!.value; if (!v) return toast("There is no password to copy yet"); navigator.clipboard.writeText(v).then(() => toast("Password copied"), () => { pw.current!.select(); toast("Press Ctrl and C to copy"); }); };
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget), s = (k: string) => String(f.get(k) ?? "").trim();
    const b = { full_name: s("full_name"), username: s("username"), password: String(f.get("password") || "") || null, team: s("team"), department: s("department"), description: s("description"),
      mac: u ? null : mac, device_label: s("device_label"),
      device_limit: Number(s("device_limit")) || 1, starts_on: s("starts_on") || null, expires_on: s("expires_on") || null };
    void save(async () => {
      const r = await (u ? put<User>(`/users/${u.id}`, b) : post<User>("/users", b));
      refresh(); drawer(null); toast(r.warning ? `Saved, but the phone is still connected with the old settings. ${r.warning}.` : u ? "Changes saved" : `${b.full_name} added`);
      if (!u && location.hash !== "#users") location.hash = "users";
    });
  };
  return <><DrawerHead><h2>{u ? `Edit ${u.full_name}` : "Add user"}</h2></DrawerHead>
    <form onSubmit={go} noValidate onChange={(e) => clear((e.target as unknown as HTMLInputElement).name)}>{err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="Full name" err={err.full_name}><input className="in" name="full_name" defaultValue={u?.full_name} maxLength={120} /></Field>
      <Field label="Wi-Fi username" err={err.username}><input className="in" name="username" autoCapitalize="none" autoComplete="off" defaultValue={u?.username} maxLength={32} /></Field>
      <PasswordField label={u ? "New Wi-Fi password (leave empty to keep the current one)" : "Wi-Fi password"} err={err.password} ref={pw} name="password" open={made} autoComplete="new-password" maxLength={64} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", margin: "-4px 0 15px" }}>
        <button type="button" className="btn" onClick={generate}>Generate password</button><button type="button" className="btn" onClick={copy}>Copy</button></div>
      <div className="two"><Field label="Team" err={err.team}><input className="in" name="team" list="lt" defaultValue={u?.team} /></Field><Field label="Department" err={err.department}><input className="in" name="department" list="ld" defaultValue={u?.department} /></Field></div>
      <datalist id="lt">{opt.data?.teams.map((t) => <option key={t} value={t} />)}</datalist><datalist id="ld">{opt.data?.departments.map((t) => <option key={t} value={t} />)}</datalist>
      <Field label="Description (optional)" err={err.description}><textarea className="in" name="description" rows={3} maxLength={300} defaultValue={u?.description} /></Field>
      {!u && <><Field label="MAC address" err={err.mac} hint={macHint(mac)}><input className="in mac" name="mac" placeholder="A4:5E:60:12:8B:3F" value={mac} onChange={(e) => setMac(e.target.value)} /></Field>
        <Field label="Device name (optional)"><input className="in" name="device_label" placeholder="Android phone" maxLength={80} /></Field></>}
      <div className="two"><Field label="Start date (optional)" err={err.starts_on}><input className="in" name="starts_on" type="date" defaultValue={u?.starts_on ?? ""} /></Field><Field label="Expiry date (optional)" err={err.expires_on}><input className="in" name="expires_on" type="date" defaultValue={u?.expires_on ?? ""} /></Field></div>
      <Field label="How many devices" err={err.device_limit}><input className="in" name="device_limit" type="number" min="1" max="10" defaultValue={u?.device_limit ?? 1} /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>{u ? "Save changes" : "Add user"}</button><button type="button" className="btn" onClick={() => u ? drawer(<Details id={u.id} />) : drawer(null)}>Cancel</button></div></form></>;
}

interface Result { ready: number; added: number; errors: { row: number; errors: string[] }[]; preview: { full_name: string; username: string; department: string; mac: string }[] }
function Excel() {
  const { can, toast } = useShell(), [busy, setBusy] = useState(false), [pw, setPw] = useState(false);
  const go = async () => { setBusy(true); try { await download(`/users-export?passwords=${pw}`); } catch (e) { toast((e as Error).message); } setBusy(false); };
  return <><DrawerHead><h2>{can("users.import") ? "Import / Export Excel" : "Export to Excel"}</h2></DrawerHead>
    <h3>Export</h3><p style={{ margin: "4px 0 12px" }}>All users in one Excel file: name, team, department, status, MAC addresses and expiry.</p>
    {can("users.export_passwords") && <><label style={{ display: "flex", gap: 10, alignItems: "center", minHeight: 44, cursor: "pointer" }}><input type="checkbox" checked={pw} onChange={(e) => setPw(e.target.checked)} />Include Wi-Fi passwords</label>
      {pw && <p className="s" style={{ margin: "0 0 12px" }}>Anyone who opens this file can read every password. Keep it safe and delete it after use. The download is written to the audit log.</p>}</>}
    <button className="btn p" disabled={busy} onClick={() => void go()}>Export all users</button>
    {can("users.import") && <><h3 style={{ marginTop: 30, paddingTop: 24, borderTop: "1px solid var(--ln)" }}>Import</h3><Import /></>}</>;
}

function Import() {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave(), [r, setR] = useState<Result | null>(null), file = useRef<File | null>(null);
  const send = (commit: boolean) => save(async () => {
    const f = new FormData(); f.append("file", file.current!);
    const x = await post<Result>(`/users-import?commit=${commit}`, f);
    if (x.added) { refresh(); drawer(null); toast(`${x.added} users added`); } else setR(x);
  });
  return <>
    <p style={{ margin: "4px 0 12px" }}>Fill the template, one user on each row, then choose the file here. Nothing is added until you confirm.</p>
    <div className="ft"><button className="btn" onClick={() => void download("/users-import/template").catch((e) => toast(e.message))}>Download template</button></div>
    <div style={{ height: 22 }} />{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Excel file (.xlsx)"><input className="in" style={{ padding: 9 }} type="file" accept=".xlsx" onChange={(e) => { file.current = e.target.files?.[0] ?? null; setR(null); if (file.current) void send(false); }} /></Field>
    {r && (r.errors.length ? <><div className="er2" role="alert">{r.errors.length} rows have mistakes. Correct them in Excel and choose the file again. Nothing was added.</div>
      {r.errors.slice(0, 100).map((x) => <div className="li" key={x.row} style={{ alignItems: "flex-start" }}><b>Row {x.row}</b><div>{x.errors.map((m) => <small key={m} style={{ display: "block" }}>{m}</small>)}</div></div>)}</>
      : <><h2>{r.ready} users are ready</h2>{r.preview.map((p) => <div className="li" key={p.username}><div><b>{p.full_name}</b><small>{p.username}, {p.department}</small></div><span className="mac">{p.mac}</span></div>)}
        {r.ready > r.preview.length && <p className="s">and {r.ready - r.preview.length} more</p>}<div className="ft"><button className="btn p" disabled={busy || !r.ready} onClick={() => void send(true)}>Add {r.ready} users</button></div></>)}</>;
}
